"""Source-backed trigger lookup. Reference membership never grants target access."""
from __future__ import annotations

import json
import hashlib
import os
import secrets
import sqlite3
import tempfile
import zlib
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from sc2_catalog_inputs import file_digest, inventory
from sc2_dependencies import build_dependency_graph, dependency_problems, dependency_state, official_research_allowed
from sc2_components import component_path, component_exists, parse_xml, archive_of, verify_archives, provenance, source_for

VERSION = 2
SEARCH_TYPES = {"FunctionDef", "Trigger", "Preset", "PresetValue", "ParamDef", "SubFuncType", "Variable"}
RESOURCE_TAGS = {"ValueUnit", "ValuePoint", "ValueRegion", "ValueDoodad", "ValueCamera", "ValueObject", "ValueId"}


def child_path(root: Path, relative: str) -> Path:
    """Resolve extract casing portably; reject references outside the component."""
    root = component_path(root)
    relative = relative.replace("\\", "/")
    candidate = root.joinpath(*relative.split("/")).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes component: {relative}")
    current = root
    for part in Path(relative).parts:
        if current.is_dir():
            folded = part.casefold()
            if type(current) is type(Path()):
                # Inspect all entries for ambiguous casing, but materialize
                # only matches. Virtual components keep their own iterator.
                with os.scandir(current) as entries:
                    matches = [current / e.name for e in entries if e.name.casefold() == folded]
            else:
                matches = [p for p in current.iterdir() if p.name.casefold() == folded]
            if len(matches) > 1:
                raise ValueError(f"Ambiguous casing: {current / part}")
            current = matches[0] if matches else current / part
        else:
            current = current / part
    return current


def component_of(path: Path) -> Path:
    for p in (path.parent, *path.parents):
        if p.suffix.casefold() in {".sc2map", ".sc2mod", ".sc2campaign"}:
            return p
    raise ValueError(f"No SC2 component owns {path}")


def source_inputs(roots: list[Path]) -> list[Path]:
    files = set()
    for root in roots:
        if archive_of(root):
            component = component_path(root)
            files.update(p for p in component.rglob('*') if p.name.casefold() in {
                'triggers', 'librarylist.xml', 'triggerstrings.txt', 'gamestrings.txt', 'documentinfo',
                'documentheader', 'componentlist.sc2components', 'mapscript.galaxy'}
                or p.suffix.casefold() in {'.sc2lib', '.triggerlib'})
            files.add(archive_of(root))
            continue
        if not root.is_dir():
            raise ValueError(f"Reference root missing: {root}")
        for directory, dirs, names in os.walk(root):
            dirs[:] = [n for n in dirs if not n.casefold().endswith(".sc2assets")
                       and not Path(n).suffix.casefold().startswith(".storm")
                       and n.casefold() not in {"gamedata", "assets", "ui", ".git"}]
            for name in names:
                p = Path(directory) / name
                if any(x.suffix.casefold().startswith(".storm") for x in p.parents):
                    continue
                if (p.name.casefold() in {"triggers", "librarylist.xml", "triggerstrings.txt", "gamestrings.txt", "documentinfo",
                                     "documentheader", "componentlist.sc2components", "mapscript.galaxy"}
                    or p.suffix.casefold() in {".sc2lib", ".triggerlib"}):
                    try:
                        component_of(p)
                    except ValueError:
                        continue
                    files.add(p.resolve())
    return sorted(files, key=lambda p: str(p).casefold())


def localized_strings(component: Path) -> dict[str, dict[str, str]]:
    result = {}
    for locale in ("zhCN.SC2Data", "enUS.SC2Data"):
        p = child_path(component, locale + "/LocalizedData/TriggerStrings.txt")
        if p.is_file():
            values = result.setdefault(locale.split('.')[0], {})
            for line in p.read_text(encoding="utf-8-sig").splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    values[key] = value
    return result


def trigger_strings(component: Path) -> dict[str, str]:
    names = localized_strings(component)
    return names.get('zhCN', {}) | names.get('enUS', {})


class Document:
    def __init__(self, path: Path, raw: bytes | None = None, names: dict | None = None,
                 localized_names: dict | None = None, *, _parsed=None):
        path = component_path(path)
        self.path = path.resolve()
        self.component = component_of(path)
        raw = raw if raw is not None else path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        self.archive = provenance(path, member_sha256=self.sha256)
        self.localized_names = localized_strings(self.component) if localized_names is None else localized_names
        self.names = (self.localized_names.get('zhCN', {}) | self.localized_names.get('enUS', {})
                      if names is None else names)
        # Only the private read-only coverage worker shares parsed XML. Rebind
        # provenance and localized names on every load, even for unchanged XML.
        if callable(_parsed):
            if _parsed(self, raw):
                return
        elif _parsed is not None and _parsed.sha256 == self.sha256:
            self.root, self.elements = _parsed.root, _parsed.elements
            self.duplicates, self.libraries = _parsed.duplicates, _parsed.libraries
            self.standard = _parsed.standard
            return
        self.root = ET.fromstring(raw)
        self.elements = {}
        self.duplicates = []
        self.libraries = set()
        standard = self.root.find("Standard")
        self.standard = standard.get("Id", "") if standard is not None else ""
        containers = [(self.root, self.standard)] + [(e, e.get("Id", "")) for e in self.root.findall("Library")]
        for container, library in containers:
            if library:
                self.libraries.add(library)
            for e in container.findall("Element"):
                key = (library, e.get("Type", ""), e.get("Id", ""))
                if key in self.elements:
                    self.duplicates.append(key)
                self.elements[key] = e

    def name(self, key: tuple) -> str:
        library, typ, ident = key
        e = self.elements[key]
        string_key = f"{typ}/Name/" + (f"lib_{library}_" if library else "") + ident
        return e.findtext("Identifier") or self.names.get(string_key) or self.names.get(f"{typ}/Name/{ident}", "")

    def aliases(self, key: tuple) -> dict[str, str]:
        library, typ, ident = key
        result = {}
        identifier = self.elements[key].findtext('Identifier')
        if identifier:
            result['identifier'] = identifier
        for anchor in (f"{typ}/Name/{ident}", f"{typ}/Name/lib_{library}_{ident}"):
            for locale, values in self.localized_names.items():
                if anchor in values:
                    result[locale] = values[anchor]
        return result

    def matches(self, key: tuple, term: str) -> bool:
        return any(term.casefold() in value.casefold() for value in [self.name(key), *self.aliases(key).values()])


def ref_key(e: ET.Element, owner: tuple) -> tuple:
    return e.get("Library", owner[0]), e.get("Type", ""), e.get("Id", "")


def references(element: ET.Element, owner: tuple):
    for e in element.iter():
        if e is not element and e.tag != "Element" and e.get("Type") and e.get("Id"):
            yield ref_key(e, owner)


def xml(e: ET.Element) -> str:
    return ET.tostring(e, encoding="unicode")


def registered_files(component: Path, *, official_absence=False) -> tuple[list[Path], list[str]]:
    component = component_path(component)
    files, problems = [], []
    listing = child_path(component, "ComponentList.SC2Components")
    if listing.is_file():
        tree = parse_xml(listing).getroot()
        if any(e.get('Type') == 'trig' and not (e.text or '').strip() for e in tree.findall('DataComponent')):
            problems.append(f"{listing}: empty trigger component registration")
        files.extend(child_path(component, e.text.strip()) for e in tree.findall("DataComponent")
                     if e.get("Type") == "trig" and e.text)
    elif (component / "Triggers").is_file():
        files.append(component / "Triggers")
    liblist = child_path(component, "Base.SC2Data/TriggerLibs/LibraryList.xml")
    if not listing.is_file() and not files and not liblist.is_file() and not official_absence:
        problems.append(f"{component}: missing trigger registration metadata; absence cannot be confirmed")
    if liblist.is_file():
        for e in parse_xml(liblist).getroot():
            external = e.get("external")
            if external:
                stem = "Base.SC2Data/" + external
                options = [child_path(component, stem + ext) for ext in (".SC2Lib", ".TriggerLib")]
                found = [p for p in options if p.is_file()]
                if len(found) != 1:
                    problems.append(f"{liblist}: missing or ambiguous registered library {external}")
                else:
                    files.append(found[0])
            elif e.tag.casefold() == "library":
                problems.append(f"{liblist}: unsupported inline library registration {e.attrib}")
    for p in files:
        if not p.is_file():
            problems.append(f"{component}: missing registered trigger source {p}")
    return list(dict.fromkeys(p for p in files if p.is_file())), problems


class _NativeHeader:
    """Validate the whole XML and find every possible Ntve provider."""
    def __init__(self):
        self.depth = 0
        self.native = False

    def start(self, tag, attrs):
        if self.depth == 1 and tag in ('Standard', 'Library') and attrs.get('Id') == 'Ntve':
            self.native = True
        self.depth += 1

    def end(self, tag):
        self.depth -= 1

    def close(self):
        return self.native


def _target_inventory(paths):
    """Hash every leaf on each pass. Archive readers stay on the owner thread."""
    if len(paths) < 8 or any(type(p) is not type(Path()) or archive_of(p) for p in paths):
        return inventory(paths)
    from concurrent.futures import ThreadPoolExecutor

    def entry(path):
        stat = path.stat()
        key = path.resolve(strict=False).as_posix()
        digest = file_digest(path)
        after = path.stat()
        if ((stat.st_size, stat.st_mtime_ns, stat.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino)
                or path.resolve(strict=False).as_posix() != key or archive_of(path)):
            raise ValueError(f"Target source changed while loading: {path}")
        return key, dict(size=stat.st_size, mtime_ns=stat.st_mtime_ns, sha256=digest)

    verify_archives()
    with ThreadPoolExecutor(max_workers=4) as pool:
        result = dict(pool.map(entry, paths))
    verify_archives()
    return result


class Target:
    def __init__(self, path: Path, mods: Path, campaigns: Path | None, *, official_cache: Path | None = None,
                 allow_partial_official_cache=False, installation: Path | None = None,
                 _native_only=False, _native_inputs_only=False, _documents=None, _inventory_only=False):
        self.path = path.resolve()
        if not component_exists(self.path):
            raise ValueError(f"Not a Components target: {path}")
        self.graph = build_dependency_graph(self.path, mods, campaigns_dir=campaigns,
                                            allow_unpacked=True, strict_external=True, official_cache=official_cache,
                                             allow_partial_official_cache=allow_partial_official_cache,
                                             **({'installation': installation} if installation is not None else {}))
        self.problems = dependency_problems(self.graph)
        self.official_research = official_research_allowed(dependency_state(self.graph))
        self.documents = []
        self.native_inputs = []
        self.registered = []
        self.providers = defaultdict(list)
        self.routes = {str(self.path).casefold(): [str(self.path)]}
        pending = deque([self.graph["primary"]])
        while pending:
            source = pending.popleft()
            for e in self.graph["edges"]:
                if e["source"] == source and e.get("exists") and e["target"] not in self.routes:
                    self.routes[e["target"]] = self.routes[source] + [e["target_path"]]
                    pending.append(e["target"])
        self.source_nodes = {**self.graph['nodes'], **self.graph.get('research_nodes', {})}
        self._load_documents(_native_only, _native_inputs_only, _documents, _inventory_only)

    def load_registered(self, documents):
        """Expand a clean inventory within its request, never across requests."""
        if self.problems or self.documents or self.native_inputs or self.providers:
            raise ValueError('Expected a clean trigger inventory')
        previous, order = self.inputs, self.registered
        self.registered = []
        self._load_documents(False, False, documents, False)
        if self.inputs != previous or self.registered != order:
            self.problems.append('Target inputs changed; rerun the query')

    def _load_documents(self, _native_only, _native_inputs_only, _documents, _inventory_only):
        deferred = {}
        for node in self.source_nodes.values():
            component = component_path(node["path"])
            try:
                absence = (node.get('casc') or {}).get('trigger_registration') or {}
                files, errors = registered_files(component, official_absence=absence.get('status') == 'absent')
                self.problems.extend(errors)
                for p in files:
                    self.registered.append(p.resolve())
                    if _inventory_only:
                        continue
                    if _native_only:
                        self.native_inputs.append(p.resolve())
                        if _native_inputs_only:
                            continue
                        raw = p.read_bytes()
                        if not ET.fromstring(raw, parser=ET.XMLParser(target=_NativeHeader())):
                            deferred[p.resolve()] = hashlib.sha256(raw).hexdigest()
                            continue
                        d = Document(p, raw, localized_names={})
                    else:
                        d = Document(p, _parsed=_documents.get(str(p.resolve())) if _documents else None)
                    self.documents.append(d)
                    if "Ntve" in d.libraries and (d.component.name.casefold() != "core.sc2mod"
                            or d.path != child_path(d.component, "Base.SC2Data/TriggerLibs/NativeLib.TriggerLib")):
                        self.problems.append(f"{p}: Ntve requires the registered Core NativeLib source, not a local namespace substitute")
                    self.problems.extend(f"{p}: duplicate element {k}" for k in d.duplicates)
                    for key, element in d.elements.items():
                        # Map-local empty-library references are scoped to their document.
                        scope = str(d.path) if not key[0] else ""
                        self.providers[(scope, *key)].append((d, element))
            except (ValueError, OSError, ET.ParseError) as exc:
                self.problems.append(f"{component}: {exc}")
        for key, providers in self.providers.items():
            if len(providers) > 1:
                self.problems.append(f"Ambiguous definition {key}: " + ", ".join(str(d.path) for d, _ in providers))
        self.input_candidates = set(self.registered) | set(deferred) | set(self.native_inputs)
        for node in self.source_nodes.values():
            component = component_path(node["path"])
            for relative in ("ComponentList.SC2Components", node.get("info_component") or "DocumentInfo",
                             "Base.SC2Data/TriggerLibs/LibraryList.xml",
                             "enUS.SC2Data/LocalizedData/TriggerStrings.txt", "zhCN.SC2Data/LocalizedData/TriggerStrings.txt"):
                self.input_candidates.add(child_path(component, relative))
        official = self.graph.get("official_cache")
        if official:
            self.input_candidates.update((Path(official["manifest"]), Path(official["identity"]["install"]) / ".build.info"))
            if official.get('engine') and official['engine'].get('path'):
                self.input_candidates.add(Path(official['engine']['path']))
        self.inputs = _target_inventory(sorted(p for p in self.input_candidates if p.is_file()))
        for path, digest in deferred.items():
            if self.inputs.get(path.as_posix(), {}).get('sha256') != digest:
                raise ValueError(f"Target source changed while loading: {path}")
        for d in self.documents:
            if self.inputs[d.path.as_posix()]["sha256"] != d.sha256:
                self.problems.append(f"Target source changed while loading: {d.path}")

    def refresh(self):
        verify_archives()
        current = _target_inventory(sorted(p for p in self.input_candidates if p.is_file()))
        if current != self.inputs and "Target inputs changed; rerun the query" not in self.problems:
            self.problems.append("Target inputs changed; rerun the query")

    def resolve(self, key: tuple, document: Document) -> tuple[Document, ET.Element]:
        scope = str(document.path) if not key[0] else ""
        providers = self.providers.get((scope, *key), [])
        if len(providers) != 1:
            raise ValueError(f"{'ambiguous' if providers else 'missing/unloaded'} {':'.join(key)} from {document.path}")
        return providers[0]

    def libraries(self) -> dict:
        self.refresh()
        return {"target": str(self.path), "status": "unconfirmed" if self.problems else "confirmed",
                "problems": self.problems, 'dependency_status': dependency_state(self.graph),
                "libraries": [{"library": lib, "source": str(d.path), "sha256": d.sha256, "archive": d.archive,
                               "source_class": "target_local" if d.component == self.path else
                                    "official_reference" if self.source_nodes.get(str(d.component).casefold(), {}).get('scope') == 'research_only' else "active_dependency",
                               "origin": self.source_nodes.get(str(d.component).casefold(), {}).get("origin", "local"),
                               "casc": self.source_nodes.get(str(d.component).casefold(), {}).get("casc"),
                               "dependency_path": self.routes.get(str(d.component).casefold(), [])}
                              for d in self.documents for lib in sorted(d.libraries)]}


def preset_alias(value_key: tuple, group_key: tuple, d: Document, resolve) -> bool:
    """Explicit custom presets can share a Galaxy value across GUI groups.

    Never infer integer-preset ordinals from their item position: a matching
    display name or absent Value is not evidence of runtime compatibility.
    """
    sd, group = resolve(group_key, d)
    vd, value = resolve(value_key, d)
    literal = value.findtext('Value')
    base = group.find('BaseType')
    # Editor B98370 passes these NativeLib constants to the campaign volume function in stock maps.
    if group_key == ('SwaC', 'Preset', '5D3A1C86') and value_key in {
        ('Ntve', 'PresetValue', '2533E455'), ('Ntve', 'PresetValue', '8D1C3764'),
    }:
        native_key = ('Ntve', 'Preset', 'CC07E877')
        native = vd.elements.get(native_key)
        return (base is not None and base.get('Value') == 'int' and group.find('PresetInteger') is not None
                and native is not None and native.find('PresetInteger') is not None
                and any(ref_key(r, native_key) == value_key for r in native.findall('Item')))
    if group.find('PresetCustom') is None or base is None or not base.get('Value') or not literal:
        return False
    parents = [e for k, e in vd.elements.items() if k[1] == 'Preset'
               and any(ref_key(r, k) == value_key for r in e.findall('Item'))]
    if not any(e.find('PresetCustom') is not None and e.find('BaseType') is not None
               and e.find('BaseType').get('Value') == base.get('Value') for e in parents):
        return False
    return any(resolve(ref_key(r, group_key), sd)[1].findtext('Value') == literal
               for r in group.findall('Item'))


def validate_call(element: ET.Element, key: tuple, d: Document, resolve, *, _facts=None) -> list[str]:
    problems = []
    definition_refs = element.findall("FunctionDef")
    if not definition_refs:
        return ["FunctionCall has no FunctionDef"]
    if len(definition_refs) != 1:
        return [f"FunctionCall has {len(definition_refs)} FunctionDef bindings in {d.path}"]
    definition_ref = definition_refs[0]
    definition_key = ref_key(definition_ref, key)
    fd, definition = resolve(definition_key, d)
    # Editor definitions may place annotations beside their formal parameters.
    # They remain references to validate, but are not callable argument slots.
    expected = [ref_key(e, definition_key) for e in definition.findall("Parameter")
                if e.get("Type") != "Comment"]
    actual = []
    for p in element.findall("Parameter"):
        parameter_key = ref_key(p, key)
        pd, param = resolve(parameter_key, d)
        binding = param.find("ParameterDef")
        if binding is None:
            problems.append(f"Param {p.get('Id')} has no ParameterDef")
        else:
            bound_key = ref_key(binding, parameter_key)
            actual.append(bound_key)
            bd, bound = resolve(bound_key, pd)
            fields = _facts.get(bound) if _facts is not None else None
            if fields is None:
                fields = bound.find("ParameterType/Type"), bound.find("ParameterType/TypeElement")
                if _facts is not None:
                    _facts[bound] = fields
            declared, preset_type = fields
            literal = param.find("ValueType")
            expected_type = declared.get("Value") if declared is not None else None
            if literal is not None and literal.get("Type") == "difficulty" and param.find("ValueId") is None:
                problems.append(f"Param {p.get('Id')} difficulty literal requires ValueId")
            if (literal is not None and expected_type in {"byte", "int", "fixed", "bool", "string", "text", "gamelink", "difficulty", "filepath", "abilcmd"}
                    and literal.get("Type") != expected_type
                    and not (expected_type == "int" and literal.get("Type") == "byte")
                    and not (expected_type == "fixed" and literal.get("Type") == "int")
                    and not (expected_type == "string" and literal.get("Type") == "gamelink")):
                problems.append(f"Param {p.get('Id')} type: expected {expected_type}, got {literal.get('Type')}")
            if literal is not None and literal.get("Type") == "gamelink":
                game_type = param.find("ValueGameType")
                expected_game = bound.find("ParameterType/GameType")
                if game_type is None or not game_type.get('Type') or (expected_game is not None and game_type.get("Type") != expected_game.get("Value")):
                    problems.append(f"Param {p.get('Id')} missing/mismatched ValueGameType")
            preset_value = param.find("Preset")
            if preset_type is not None and preset_value is not None and preset_type.get("Type") == "Preset":
                group_key = ref_key(preset_type, bound_key)
                sd, group = resolve(group_key, bd)
                cache_key = group, group_key
                allowed_values = _facts.get(cache_key) if _facts is not None else None
                if allowed_values is None:
                    allowed_values = frozenset(ref_key(r, group_key) for r in group.findall("Item"))
                    if _facts is not None:
                        _facts[cache_key] = allowed_values
                value_key = ref_key(preset_value, parameter_key)
                if value_key not in allowed_values and not preset_alias(value_key, ref_key(preset_type, bound_key), pd, resolve):
                    problems.append(f"Param {p.get('Id')} preset is not in its declared preset type")
            # Explicit values still required even when ParamDef has a Default.
            if not any(c.tag not in {"ParameterDef", "Comment"} for c in param):
                problems.append(f"Param {p.get('Id')} has no value")
    # GUI calls bind by ParameterDef, not XML sibling order. Official maps
    # routinely serialize these references in a different order than the signature.
    if expected != actual and Counter(expected) != Counter(actual):
        # Repeated parameters are explicitly flagged by their definition.
        counts = []
        for k in expected:
            _, paramdef = resolve(k, fd)
            counts.append(paramdef.find("ParamFlagMultiple") is not None)
        if not any(counts):
            problems.append(f"parameter ownership/coverage: expected {expected}, got {actual}")
        elif (any(k not in expected for k in actual) or any(k not in actual for k in expected)
              or any(not multiple and actual.count(k) != expected.count(k) for k, multiple in zip(expected, counts))):
            problems.append(f"variadic parameter ownership: expected {expected}, got {actual}")
    allowed = [ref_key(e, definition_key) for e in definition.findall("SubFunctionType")]
    for c in element.findall("FunctionCall"):
        cd, child = resolve(ref_key(c, key), d)
        if c.get('Type') == 'Comment':
            continue  # Editor annotations have no executable branch ownership.
        subtypes = child.findall("SubFunctionType")
        if len(subtypes) != 1 or ref_key(subtypes[0], ref_key(c, key)) not in allowed:
            problems.append(f"child {c.get('Id')} has an invalid SubFunctionType")
    return problems


def walk(start: list[tuple[Document, tuple]], resolve, *, validate: bool = True,
         node_limit: int | None = None, _call_cache=None) -> dict:
    """Follow referenced GUI bodies, parameter defaults and variables with cycle protection."""
    # Keep parent links instead of copying and formatting every path eagerly.
    def describe(chain):
        parts = []
        while isinstance(chain, tuple):
            chain, ref = chain
            parts.append(": ".join(ref))
        return " -> ".join([chain, *reversed(parts)])

    pending = deque((d, k, f"{d.path.name}:{':'.join(k)}", "active") for d, k in start)
    seen, recorded, errors, nodes, resources = set(), set(), [], [], []
    active_calls, inactive_calls = set(), {}
    resource_count, libraries, external_libraries = 0, set(), set()
    start_paths = {d.path for d, _ in start}
    from functools import partial
    # Projection facts are scoped to this walk. Always resolve every edge.
    check_call = partial(validate_call, _facts={})
    resolve = lru_cache(maxsize=4096)(resolve)
    while pending:
        d, key, chain, mode = pending.popleft()
        marker = (str(d.path), key, mode)
        if marker in seen:
            continue
        seen.add(marker)
        try:
            owner, element = resolve(key, d)
            if mode == "active" and element.find("Disabled") is not None:
                mode = "inactive"
            if validate and key[1] == "Trigger" and element.find("Event") is not None and element.find("Action") is None:
                errors.append(describe(chain) + ": event trigger has no action")
            if validate and mode != "default" and key[1] == "FunctionCall":
                call_key = (str(owner.path), key)
                problems = []
                issues = (_call_cache.validate(check_call, element, key, owner, resolve)
                          if _call_cache else check_call(element, key, owner, resolve))
                for problem in issues:
                    message = describe(chain) + ": " + problem
                    if (problem.startswith(("FunctionCall has ", "child "))
                            or problem.endswith("has no ParameterDef")):
                        errors.append(message)  # Malformed GUI structure stays fatal, even in drafts.
                    else:
                        problems.append(message)
                if mode == "active":
                    active_calls.add(call_key)
                    errors.extend(problems)
                else:
                    inactive_calls.setdefault(call_key, problems)
        except ValueError as exc:
            errors.append(describe(chain) + ": " + str(exc))
            continue
        unique = (str(owner.path), key)
        if unique not in recorded:
            recorded.add(unique)
            if key[0]:
                libraries.add(key[0])
                if owner.path not in start_paths:
                    external_libraries.add(key[0])
            if node_limit is None or len(nodes) < node_limit:
                nodes.append({"source": str(owner.path), "component": str(owner.component),
                          "library": key[0], "type": key[1], "id": key[2],
                          "name": owner.name(key), "references": [list(r) for r in references(element, key)]})
            for e in element.iter():
                if e.tag in RESOURCE_TAGS or e.tag in {"ValueGameType", "Value", "ValueType"}:
                    resource_count += 1
                    if node_limit is None or len(resources) < node_limit:
                        resources.append({"source": str(owner.path), "owner": list(key), "xml": xml(e)})
        for ref in element.iter():
            if ref is element or ref.tag == "Element" or not ref.get("Type") or not ref.get("Id"):
                continue
            r = ref_key(ref, key)
            # Labels only control editor grouping, not callable definitions.
            if r[1] == "Label":
                continue
            # Defaults are definition metadata, not implicitly executed GUI calls.
            # Resolve their references, but lint the caller's explicit argument tree.
            pending.append((owner, r, (chain, r), "default" if ref.tag == "Default" else mode))
    inactive = [p for key, problems in inactive_calls.items() if key not in active_calls for p in problems]
    return {"errors": list(dict.fromkeys(errors)), "inactive_diagnostics": list(dict.fromkeys(inactive)),
            "nodes": nodes, "resources": resources,
            "total_nodes": len(recorded), "total_resources": resource_count,
            "required_libraries": sorted(libraries), "external_libraries": sorted(external_libraries),
            "truncated": len(nodes) < len(recorded) or len(resources) < resource_count}


def editable_structure_errors(d: Document) -> list[str]:
    """Check mutable GUI nodes and variable declarations without library metadata."""
    errors = []
    owners = defaultdict(list)
    locals_ = set()
    for key, element in d.elements.items():
        if key[1] in {"FunctionDef", "Trigger", "Structure"}:
            locals_.update(ref_key(r, key) for r in element.findall("Variable"))
        # ParamDef defaults are reusable definition templates, not call instances.
        if key[1] == "ParamDef":
            continue
        for r in references(element, key):
            if r in d.elements and r[1] in {"FunctionCall", "Param"}:
                owners[r].append(key)
    for key, parents in owners.items():
        if len(parents) > 1:
            errors.append(f"{d.path}: shared GUI node {key}: {parents}")

    containers = [(d.root, d.standard)] + [(e, e.get("Id", "")) for e in d.root.findall("Library")]
    for container, library in containers:
        root = container.find("Root")
        if root is None:
            continue  # Reference fragments need not contain an Editor tree.
        registered = set()
        pending = [ref_key(r, (library, "", "")) for r in root.findall("Item")]
        while pending:
            key = pending.pop()
            if key in registered:
                continue
            registered.add(key)
            element = d.elements.get(key)
            if element is not None and key[1] == "Category":
                pending.extend(ref_key(r, key) for r in element.findall("Item"))
        for key in d.elements:
            if key[0] == library and key[1] == "Variable" and key not in locals_ and key not in registered:
                errors.append(f"{d.path}: unregistered global variable {key}; add a Root/Category Item")
    return errors


def check(target: Target, *, node_limit: int | None = None, _call_cache=None) -> dict:
    """Always walk every reference. node_limit bounds only returned detail rows."""
    target.refresh()
    starts = []
    for d in target.documents:
        if d.component != target.path:
            continue
        # Owned calls inherit disabled/default state. Scan definitions first,
        # then any unreachable call components (including orphan cycles).
        roots = [k for k in d.elements if k[1] in {"Trigger", "FunctionDef", "Variable", "Preset"}]
        reached = set()
        for key in roots + [k for k in d.elements if k[1] == "FunctionCall"]:
            if key[1] == "FunctionCall" and key in reached:
                continue
            starts.append((d, key))
            pending = [key]
            while pending:
                k = pending.pop()
                if k in reached or k not in d.elements:
                    continue
                reached.add(k)
                pending.extend(references(d.elements[k], k))
    result = walk(starts, target.resolve, node_limit=node_limit, _call_cache=_call_cache)
    target.refresh()
    structure_errors = [error for d in target.documents if d.component == target.path
                        for error in editable_structure_errors(d)]
    result["errors"] = target.problems + structure_errors + result["errors"]
    result["status"] = "failed" if result["errors"] else ("not_applicable" if not starts else "static validation passed")
    if result["status"] == "not_applicable":
        result["note"] = "No checkable GUI definitions in the target; dependency registration and metadata confirmed"
    result["target"] = str(target.path)
    return result


def build_index(db: Path, roots: list[Path]) -> dict:
    files = source_inputs(roots)
    before = inventory(files)
    db.parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(prefix=".trigger-index-", dir=db.parent, delete=False)
    stage = Path(temporary.name)
    temporary.close()
    counts = {"documents": 0, "Triggers": 0, "definitions": 0}
    try:
        with closing(sqlite3.connect(stage)) as connection, connection:
            connection.executescript("""
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE documents (path TEXT PRIMARY KEY, component TEXT, raw BLOB, names TEXT);
                CREATE TABLE elements (source TEXT, library TEXT, type TEXT, id TEXT, name TEXT, names TEXT, search_name TEXT);
                CREATE INDEX element_ref ON elements(library,type,id);
                CREATE INDEX element_name ON elements(type,name);
            """)
            for p in files:
                if p.name.casefold() != "triggers" and p.suffix.casefold() not in {".sc2lib", ".triggerlib"}:
                    continue
                raw = p.read_bytes()
                d = Document(p, raw)
                if d.duplicates:
                    raise ValueError(f"{p}: duplicate definitions: {d.duplicates[:5]}")
                connection.execute("INSERT INTO documents VALUES (?,?,?,?)",
                                   (str(p), str(d.component), zlib.compress(raw), json.dumps(d.localized_names, ensure_ascii=False)))
                connection.executemany("INSERT INTO elements VALUES (?,?,?,?,?,?,?)",
                                       [(str(p), *key, d.name(key), json.dumps(d.aliases(key), ensure_ascii=False),
                                         '\n'.join([d.name(key), *d.aliases(key).values()]).casefold())
                                        for key in d.elements if key[1] in SEARCH_TYPES])
                counts["documents"] += 1
                counts["Triggers"] += p.name.casefold() == "triggers"
                counts["definitions"] += sum(k[1] == "FunctionDef" for k in d.elements)
            if before != inventory(source_inputs(roots)):
                raise ValueError("Sources changed during build; previous index retained")
            metadata = {"version": VERSION, "roots": [str(p.resolve()) for p in roots], "inputs": before, "counts": counts}
            connection.executemany("INSERT INTO meta VALUES (?,?)", [(k, json.dumps(v)) for k, v in metadata.items()])
        stage.replace(db)
    finally:
        stage.unlink(missing_ok=True)
    return {"db": str(db), **counts}


class Index:
    def __init__(self, db: Path, verify_hashes: bool = False):
        if not db.is_file():
            raise ValueError(f"Trigger index missing: {db}; run build")
        self.connection = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row
        self.cache = {}
        self.provider_cache = {}
        self.parsed_documents = 0
        try:
            self.meta = {row["key"]: json.loads(row["value"]) for row in self.connection.execute("SELECT * FROM meta")}
            if self.meta.get("version") != VERSION:
                raise ValueError("Unsupported trigger index; rebuild")
            current = source_inputs([Path(r) for r in self.meta["roots"]])
            previous = self.meta["inputs"]
            if set(str(p.as_posix()) for p in current) != set(previous):
                raise ValueError("Trigger index stale: input membership changed; rebuild")
            for p in current:
                old = previous[p.as_posix()]
                stat = p.stat()
                if (stat.st_size != old["size"] or stat.st_mtime_ns != old["mtime_ns"]
                        or (archive_of(p) and source_for(p).sha256 !=
                            ((old.get('source') or {}).get('archive_sha256') if Path(p) != archive_of(p) else old['sha256']))
                        or (verify_hashes and file_digest(p) != old["sha256"])):
                    raise ValueError(f"Trigger index stale: {p}; rebuild")
        except Exception:
            self.connection.close()
            raise

    def close(self):
        self.connection.close()

    def document(self, source: str) -> Document:
        if source not in self.cache:
            row = self.connection.execute("SELECT * FROM documents WHERE path=?", (source,)).fetchone()
            if row is None:
                raise ValueError(f"Not indexed: {source}")
            # Bound parsed XML memory while querying the full official campaign.
            if len(self.cache) >= 8:
                self.cache.pop(next(iter(self.cache)))
            names = json.loads(row['names'])
            self.cache[source] = Document(Path(source), zlib.decompress(row["raw"]), localized_names=names)
            self.parsed_documents += 1
        return self.cache[source]

    def resolve(self, key: tuple, d: Document) -> tuple[Document, ET.Element]:
        if key in d.elements:
            return d, d.elements[key]
        if not key[0]:
            raise ValueError(f"Missing map-local {key} in {d.path}")
        if key in self.provider_cache:
            candidate = self.document(self.provider_cache[key])
            return candidate, candidate.elements[key]
        rows = self.connection.execute("SELECT DISTINCT source FROM elements WHERE library=? AND type=? AND id=?", key).fetchall()
        # Non-searchable references (Param/FunctionCall) belong to their GUI library file.
        if not rows:
            rows = self.connection.execute("SELECT DISTINCT source FROM elements WHERE library=? AND type='FunctionDef'", (key[0],)).fetchall()
        found = []
        for row in rows:
            candidate = self.document(row["source"])
            if key in candidate.elements:
                found.append((candidate, candidate.elements[key]))
        if len(found) != 1:
            raise ValueError(f"{'Ambiguous' if found else 'Missing'} reference {key}; provider component required")
        self.provider_cache[key] = str(found[0][0].path)
        return found[0]


def describe(d: Document, key: tuple, resolve) -> dict:
    element = d.elements[key]
    details = {"source": str(d.path), "component": str(d.component), "library": key[0],
               "type": key[1], "id": key[2], "name": d.name(key), "names": d.aliases(key), "xml": xml(element),
               "flags": [e.tag for e in element if e.tag.startswith("Flag")],
               "return_type": xml(element.find("ReturnType")) if element.find("ReturnType") is not None else None,
               "sha256": d.sha256, "archive": d.archive, "parameters": [], "subfunctions": [], "presets": [], "errors": []}
    for tag, output in (("Parameter", "parameters"), ("SubFunctionType", "subfunctions"), ("Item", "presets")):
        for ref in element.findall(tag):
            if not ref.get("Type"):
                continue
            try:
                owner, e = resolve(ref_key(ref, key), d)
                item = {"reference": list(ref_key(ref, key)), "source": str(owner.path), "xml": xml(e)}
                default = e.find("Default")
                if default is not None:
                    dd, value = resolve(ref_key(default, ref_key(ref, key)), owner)
                    item["default"] = {"source": str(dd.path), "xml": xml(value)}
                item["type_definitions"] = []
                for typed in e.findall("ParameterType/TypeElement"):
                    td, te = resolve(ref_key(typed, ref_key(ref, key)), owner)
                    type_item = {"reference": list(ref_key(typed, ref_key(ref, key))),
                                 "source": str(td.path), "xml": xml(te), "values": []}
                    for member in te.findall("Item"):
                        vd, ve = resolve(ref_key(member, ref_key(typed, ref_key(ref, key))), td)
                        type_item["values"].append({"source": str(vd.path), "xml": xml(ve)})
                    item["type_definitions"].append(type_item)
                details[output].append(item)
            except ValueError as exc:
                details["errors"].append(str(exc))
    return details


def remap_local_ids(raw: bytes, strings: dict[str, str], occupied: set[str]) -> tuple[bytes, dict[str, str]]:
    """Pure migration helper for map-local fragments; also remap localized text anchors."""
    root = ET.fromstring(raw)
    if root.find("Standard") is not None or root.find("Library") is not None:
        raise ValueError("This helper accepts map-local fragments; library migration requires explicit ownership")
    identifiers = {e.get("Id") for e in root.findall("Element")}
    anchors = {k.rsplit("/", 1)[-1] for k in strings}
    mapping = {}
    used = set(occupied) | identifiers | anchors
    for old in sorted(identifiers | anchors):
        while True:
            fresh = secrets.token_hex(4).upper()
            if fresh not in used:
                break
        mapping[old] = fresh
        used.add(fresh)
    for e in root.iter():
        if e.get("Id") in mapping and not e.get("Library"):
            e.set("Id", mapping[e.get("Id")])
        if e.tag == "Value" and e.text in strings:
            prefix, old = e.text.rsplit("/", 1)
            e.text = prefix + "/" + mapping[old]
    new_strings = {k.rsplit("/", 1)[0] + "/" + mapping[k.rsplit("/", 1)[-1]]: v for k, v in strings.items()}
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), new_strings


def validate_templates(index: Index, directory: Path, target: Target | None = None) -> dict:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    template = Document(directory / "GuiPatterns.SC2Map/Triggers")
    rows = index.connection.execute("SELECT DISTINCT source FROM elements WHERE library='Ntve' AND type='FunctionDef'").fetchall()
    native = [index.document(r["source"]) for r in rows
              if Path(r["source"]).as_posix().casefold().endswith(manifest["native_source"].casefold())]
    if len(native) != 1 or file_digest(native[0].path) != manifest["native_sha256"]:
        raise ValueError("Template native source changed/missing; revalidate definitions and templates")
    game = {}
    p = template.component / "enUS.SC2Data/LocalizedData/GameStrings.txt"
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            game[k] = v
    errors = [f"Duplicate template {key}" for key in template.duplicates]
    for key, e in template.elements.items():
        if key[1] in {"Trigger", "Variable", "ParamDef", "FunctionDef"} and not template.name(key):
            errors.append(f"Missing template display name: {key}")
        for value in e.findall("Value"):
            if value.text and value.text.startswith("Param/Value/") and value.text not in game:
                errors.append(f"Missing template GameStrings: {value.text}")
    def resolve(key, owner):
        if owner.path == template.path and key in template.elements:
            return template, template.elements[key]
        return index.resolve(key, owner)
    patterns = {}
    for name, record in manifest["patterns"].items():
        result = walk([(template, ("", "Trigger", ident)) for ident in record["triggers"]], resolve)
        patterns[name] = {"status": "failed" if result["errors"] else "static validation passed",
                          "errors": result["errors"], "elements": len(result["nodes"]),
                          "required_libraries": sorted({n["library"] for n in result["nodes"] if n["library"]})}
        errors.extend(result["errors"])
        if target is not None:
            def active(k, owner):
                if owner.path == template.path and k in template.elements:
                    return template, template.elements[k]
                return target.resolve(k, owner)
            compatibility = walk([(template, ("", "Trigger", ident)) for ident in record["triggers"]], active)
            target.refresh()
            patterns[name]["target_errors"] = target.problems + compatibility["errors"]
            errors.extend(patterns[name]["target_errors"])
    return {"status": "failed" if errors else "static validation passed", "errors": errors, "patterns": patterns,
            "purpose": "GUI fragment structure; map resources and Editor/runtime behavior remain unverified"}
