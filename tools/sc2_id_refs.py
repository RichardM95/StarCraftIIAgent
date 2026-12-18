"""Collect exact, typed source spans for catalog ID analysis and lossless editing."""
from collections import Counter
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat

from sc2_migrate import ComponentLoader, GUI_CATALOG_LITERAL_TYPES
from sc2_migrate_catalog import encode_node, family, FAMILIES
from sc2_migrate_links import actor_catalog_references, DATA_REF, links
from sc2_migrate_package import lookup_node


def _xml(raw):
    # ElementTree supplies the semantic tree. Expat supplies byte offsets so
    # edits never reserialize comments, whitespace, quotes or unrelated values.
    if re.search(br"<!DOCTYPE", raw, re.I):
        raise ValueError("DTD not supported for source edits")
    raw.decode("utf-8-sig")
    root = ET.fromstring(raw)
    parser = expat.ParserCreate()
    starts = []
    parser.StartElementHandler = lambda *_: starts.append(parser.CurrentByteIndex)
    parser.Parse(raw, True)
    return root, dict(zip(root.iter(), starts, strict=True))


ATTR = re.compile(rb"""\s+([:\w.-]+)\s*=\s*(["'])(.*?)\2""", re.S)
KEY = re.compile(r"([A-Za-z0-9_]+)/[^/\s=]+/([A-Za-z0-9_]+)$")
PRELOAD = re.compile(r"""(?i)\b(id|type|catalog|table)\s*=\s*["']?([A-Za-z0-9_]+)""")


class Analysis:
    def __init__(self, replacements):
        self.replacements = replacements
        self.ids = {key.split(":", 1)[1] for key in replacements}
        self.tokens = re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(map(re.escape, sorted(self.ids))) +
                                 r")(?![A-Za-z0-9_])")
        self.defs, self.refs, self.scripts = Counter(), Counter(), Counter()
        self.problems, self.hits, self.outputs = [], [], {}

    def _add(self, table, value, start, role):
        key = f"{table}:{value}"
        if key not in self.replacements:
            return
        end = start + len(value)
        if self.raw[start:end] != value.encode("ascii"):
            raise ValueError(f"ambiguous source span for {key}")
        if (start, end) in self.spans:
            if self.spans[start, end] != key:
                raise ValueError(f"ambiguous catalog type for {value}")
            return
        self.spans[start, end] = key
        counts = self.defs if role == "definition" else self.refs
        counts[key] += 1
        self.hits.append(dict(file=self.name, offset=start, role=role, old=key, new=self.replacements[key]))

    def _attribute(self, element, attr, value, index=0):
        start = self.offsets[element]
        # Match only this opening tag. A '>' inside quotes is legal.
        pos = re.compile(br"<[^\s/>]+").match(self.raw, start).end()
        while match := ATTR.match(self.raw, pos):
            if match[1].decode() == attr:
                if match[3] != element.get(attr).encode():
                    raise ValueError(f"escaped/normalized {attr} needs review")
                return match.start(3) + len(element.get(attr)[:index].encode())
            pos = match.end()
        raise ValueError(f"attribute not located: {attr}={value}")

    def _attr(self, element, attr, table, value, role, index=0):
        if value and f"{table}:{value}" in self.replacements:
            self._add(table, value, self._attribute(element, attr, value, index), role)

    def _catalog(self, obj):
        if not obj.tag.startswith("C"):
            return
        table, oid = family(obj.tag), obj.get("id", "")
        self._attr(obj, "id", table, oid, "definition")
        self._attr(obj, "parent", table, obj.get("parent"), "parent")
        tree = encode_node(obj)
        nodes = {}

        def bind(node, element):
            nodes[id(node)] = element
            for child, item in zip((c for c in node["children"] if "@tag" in c), element, strict=True):
                bind(child, item)

        bind(tree, obj)
        for element in obj.iter():
            for attr, value in element.attrib.items():
                if table == "Actor" and attr in {"Terms", "Send", "Target", "Subject"}:
                    for kind, token, role, start, _ in actor_catalog_references(attr, value):
                        self._attr(element, attr, kind, token, role, start)
                if attr == "Reference" and "," in value:
                    kind, token, *_ = value.split(",")
                    self._attr(element, attr, kind, token, "Reference", len(kind) + 1)
                if attr == "AbilCmd" or (element.tag == "AbilCommandArray" and attr == "value"):
                    self._attr(element, attr, "Abil", value.split(",")[0], "AbilCmd")
                if attr in {"value", "Link", "Value"} and (key := KEY.fullmatch(value)):
                    self._attr(element, attr, key[1], key[2], "text-key", key.start(2))
        edges, issues = links(tree, table, oid)
        for issue in issues:
            if issue.get("code") == "dynamic_reference":
                self.problems.append(f"{self.name}: {issue}")
        for edge in edges:
            if edge["target"] not in self.replacements or edge["role"] == "parent":
                continue
            node, attr = lookup_node(tree, edge.get("lookup", ""))
            element = nodes[id(node)]
            if not attr:
                attr = next((a for a in ("Link", "value", "Value") if a in element.attrib), None)
            if attr in {"Terms", "Send", "Target", "Subject"} and table == "Actor":
                continue
            kind, token = edge["target"].split(":", 1)
            value = element.get(attr, "")
            if value == token or value == token + ";":
                self._attr(element, attr, kind, token, edge["role"])
            elif element.tag in {"SiteOps", "SiteOpsArray", "Macros"}:
                for match in re.finditer(r"\S+", value):
                    if match[0] == token:
                        self._attr(element, attr, kind, token, edge["role"], match.start())
            elif attr not in {"AbilCmd", "Reference"} and element.tag != "AbilCommandArray":
                self.problems.append(f"{self.name}: unresolved {edge['target']} at {edge['field']}")

    def _gui(self, node):
        item = node.find("Value")
        if item is None or not item.text:
            return
        tag, kind = node.find("ValueType"), node.find("ValueGameType")
        typ = tag.get("Type", "").casefold() if tag is not None else ""
        if typ and typ not in GUI_CATALOG_LITERAL_TYPES:
            return
        table = (kind.get("Type") or kind.get("value") or kind.text) if kind is not None else ""
        token = item.text
        if typ == "abilcmd":
            table, token = "Abil", token.split(",")[0]
        if token not in self.ids:
            return
        if not table:
            self.problems.append(f"{self.name}: untyped GUI value {token}")
        elif f"{table}:{token}" in self.replacements:
            start = self.raw.index(b">", self.offsets[item]) + 1
            self._add(table, token, start, "gui")

    def _text(self, preload):
        start = 3 if self.raw.startswith(b"\xef\xbb\xbf") else 0
        for line in self.raw.decode("utf-8-sig").splitlines(keepends=True):
            if preload:
                fields = {m[1].lower(): m for m in PRELOAD.finditer(line)}
                kind = fields.get("type") or fields.get("catalog") or fields.get("table")
                for match in PRELOAD.finditer(line):
                    if match[1].lower() == "id" and match[2] in self.ids:
                        if not kind:
                            self.problems.append(f"{self.name}: untyped preload {match[2]}")
                        else:
                            self._add(kind[2] if kind[2] in FAMILIES else family(kind[2]), match[2], start + len(line[:match.start(2)].encode()), "preload")
            elif "=" in line and not line.lstrip().startswith(("//", "#")):
                key = KEY.fullmatch(line.partition("=")[0])
                if key:
                    self._add(key[1], key[2], start + key.start(2), "locale-key")
                for match in DATA_REF.finditer(line):
                    parts = match[1].split(",", 2)
                    if len(parts) >= 2:
                        at = match.start(1) + len(parts[0]) + 1
                        self._add(parts[0], parts[1], start + len(line[:at].encode()), "data-ref")
            start += len(line.encode())

    def read(self, name, raw):
        self.name, self.raw, self.spans = name, raw, {}
        base = name.split("/")[-1].lower()
        if not any(value.encode("ascii") in raw for value in self.ids):
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                self.problems.append(f"{name}: unsupported UTF-16 source")
            return
        if base.endswith((".galaxy", ".sc2layout")):
            for token in set(self.tokens.findall(raw.decode("utf-8-sig"))):
                self.scripts[token] += 1
                self.hits.append(dict(file=name, role="review", old=token))
                if not (base == "mapscript.galaxy" or (base.startswith("lib") and base.endswith(".galaxy"))):
                    self.problems.append(f"{name}: manual reference review {token}")
            return
        if base.endswith(".txt"):
            self._text(base == "preloadassetdb.txt")
        else:
            root, self.offsets = _xml(raw)
            if root.tag == "Catalog":
                for obj in root:
                    self._catalog(obj)
            elif base == "triggers" or base.endswith(".sc2lib"):
                for node in root.iter():
                    self._gui(node)
            elif base == "objects":
                for node in root.iter():
                    self._attr(node, "UnitType", "Unit", node.get("UnitType"), "placed-unit")
        chunks, pos = [], 0
        for (start, end), key in sorted(self.spans.items()):
            if start < pos:
                raise ValueError(f"{name}: overlapping edits")
            chunks.extend((raw[pos:start], self.replacements[key].encode("ascii")))
            pos = end
        if chunks:
            result = b"".join(chunks + [raw[pos:]])
            if result != raw:
                if not base.endswith(".txt"):
                    ET.fromstring(result)
                self.outputs[name] = result


def analyze(root, replacements, loader=None):
    result = Analysis(replacements)
    # Resolve includes exactly as the migration tool does. A Catalog-shaped
    # sample elsewhere in a project is not automatically editable source.
    loader = loader or ComponentLoader(allow_conflicting_text=True)
    _, records, _, _ = loader.read(root)
    catalogs = {record["path"].casefold() for record in records}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        base = path.name.lower()
        if (name.casefold() in catalogs or name.casefold() in {"objects", "triggers"} or
                base == "preloadassetdb.txt" or
                base.endswith((".sc2lib", ".galaxy", ".sc2layout", "strings.txt")) or
                (base.endswith(".txt") and "localizeddata/" in name.lower())):
            result.read(name, path.read_bytes())
    return result
