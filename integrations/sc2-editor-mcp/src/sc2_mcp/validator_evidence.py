"""Read-only coverage evidence for validator decisions in a verified generation."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import zlib

from .catalog import _xml
from .errors import SC2Error


def _no_extra_data(warning, roots):
    root = Path(warning["root"])
    if root not in roots or not root.is_dir():
        return False
    if warning["code"] == "no_base_catalog":
        # An asset-only component is harmless only if there is no XML or
        # unexamined data directory. Do not follow links outside the root.
        for directory, dirs, files in root.walk(on_error=_raise):
            if any(name.lower().endswith(".xml") for name in files):
                return False
            for name in dirs + files:
                path = directory / name
                if path.is_symlink() or path.is_junction() or name.lower() == "base.sc2data":
                    return False
        return True
    for locale in warning["locales"]:
        path = root / locale
        if (Path(locale).name != locale or not locale.lower().endswith(".sc2data")
                or path.is_symlink() or path.is_junction() or not path.is_dir()):
            return False
        if any(p.name.lower() in ("gamedata", "gamedata.xml") for p in path.iterdir()):
            return False
    return bool(warning["locales"])


def _raise(error):
    raise error


def _skipped(node, names):
    """Detect literal mentions, including compound references, and unresolved tokens."""
    if not (node.tag in {"const", "CBundle", "CLight"} or
            (node.tag.startswith("S") and not node.attrib)):
        return names
    hits = set()
    for item in node.iter():
        for key, value in [*item.attrib.items(), ("#text", item.text or "")]:
            hits.update(n for n in names if n in value)
            # A const declaration names its own symbol. A literal SC2 list
            # can be checked member by member without expanding any symbol.
            if item.tag == "const" and (
                    (key == "id" and re.fullmatch(r"\$\w+", value))
                    or (key == "value" and re.fullmatch(r"\{[\w ]+\}", value))):
                continue
            if ("##" in value or "$" in value or "{" in value) and not (
                    item.tag in ("Link", "Charge", "Cooldown")
                    and re.fullmatch(r"(?:Abil|Behavior|TacticalAI|Item)/##id##", value)):
                return names
            if ("validator" in item.tag.lower() or "validator" in key.lower()) and value:
                return names
    return hits


def scope_warnings(warnings, names, ctx):
    """Keep all global diagnostics. Only exclude proven unrelated entries from blockers."""
    roots = {Path(p) for p in ctx["roots"]}
    blocked = {name: [] for name in names}
    files = defaultdict(list)
    for w in warnings:
        code = w.get("code")
        if code in ("unsupported_catalog_entry", "entry_without_id"):
            files[w["file"]].append(w)
            continue
        if code in ("no_base_catalog", "locale_not_selected"):
            try:
                if _no_extra_data(w, roots):
                    continue
            except OSError:
                pass
        for bucket in blocked.values():
            bucket.append(w)
    for path, group in files.items():
        expected = ctx["fingerprints"].get(path)
        if not expected:
            for bucket in blocked.values():
                bucket.extend(group)
            continue
        raw, document = _xml(Path(path))
        if hashlib.sha256(raw).hexdigest() != expected:
            raise SC2Error("source_context_stale", "引用证据已变化", path=path)
        by_tag = defaultdict(list)
        for node in document:
            by_tag[node.tag].append(node)
        for code, tag in dict.fromkeys((w["code"], w.get("tag", w.get("class"))) for w in group):
            entries = by_tag[tag]
            if code == "entry_without_id":
                entries = [e for e in entries if not e.get("id") and e.get("default") != "1"]
            records = [w for w in group if w["code"] == code and w.get("tag", w.get("class")) == tag]
            hits = set(names) if len(entries) != len(records) else set()
            for entry in entries:
                hits.update(_skipped(entry, names))
            for name in hits:
                blocked[name].extend(records)
    return blocked


def implicit_slots(db, ctx, root, names):
    """Prove a singleton append starts at zero. Never assume it is patchable by index."""
    if not names:
        return {}
    declarations = defaultdict(list)
    defaults = []
    for path, digest, header in db.execute(
            "select d.path,d.sha,s.data from document d left join document_summary s using(path)"):
        if not header or ctx["fingerprints"].get(path) != digest:
            return {}
        raw = zlib.decompress(header)
        if b"CValidator" not in raw:
            continue
        for ordinal, (tag, attrs, _) in enumerate(json.loads(raw)[2]):
            if not tag.startswith("CValidator"):
                continue
            ident = attrs.get("id")
            if ident in names:
                declarations[ident].append((path, ordinal))
            elif not ident and tag == "CValidatorLocationEnumArea":
                defaults.append((path, ordinal))

    documents = {}
    def get(path, ordinal):
        if path not in documents:
            raw, doc = _xml(Path(path))
            if hashlib.sha256(raw).hexdigest() != ctx["fingerprints"][path]:
                raise SC2Error("source_context_stale", "数组来源已变化", path=path)
            documents[path] = doc
        return documents[path][ordinal]

    return _prove_slots(ctx, root, defaults, declarations, get)


def library_slots(lib, ctx, root, names):
    """Use the same singleton proof before the persisted index is ready."""
    if not names:
        return {}
    defaults = [(str(p.file), p) for p in lib.defaults.get("CValidatorLocationEnumArea", ())]
    declarations = {name: [(str(p.file), p) for p in lib.objects.get(("Validator", name), ())]
                    for name in names}

    def get(path, patch):
        if ctx["fingerprints"].get(path) != patch.sha256:
            raise SC2Error("source_context_stale", "数组来源已变化", path=path)
        return lib.patch_contents(patch)

    return _prove_slots(ctx, root, defaults, declarations, get)


def _prove_slots(ctx, root, defaults, declarations, get):
    for entry in defaults:
        node = get(*entry)
        if node.get("parent") or node.find("AreaArray") is not None:
            return {}
    slots = {}
    for name, rows in declarations.items():
        if len(rows) != 1:
            continue
        path, locator = rows[0]
        node = get(path, locator)
        areas = node.findall("AreaArray")
        if (node.tag != "CValidatorLocationEnumArea" or node.get("id") != name
                or node.get("parent") or node.get("removed") or not Path(path).is_relative_to(root)
                or len(areas) != 1 or areas[0].attrib or len(areas[0].findall("Radius")) != 1):
            continue
        slots[name] = dict(index="0", mode="singleton_append", file=path,
                           sha256=ctx["fingerprints"][path], defaults_checked=len(defaults),
                           radius=areas[0].find("Radius").get("value"))
    return slots


def annotate(results, warnings, ctx, slots):
    blocked = scope_warnings(warnings, set(results), ctx)
    counts = dict(Counter(w["code"] for w in warnings))
    for name, trace in results.items():
        if "error" in trace:
            continue
        # The index always prefixes the object diagnostics with the library warnings.
        if trace["warnings"][:len(warnings)] != warnings:
            continue
        trace["blocking_warnings"] = blocked[name] + trace["warnings"][len(warnings):]
        trace["coverage"] = dict(global_counts=counts, excluded=len(warnings)-len(blocked[name]))
        if name in slots:
            trace["slot_evidence"] = slots[name]
        for edge in trace["incoming"]:
            source = edge["from"]["catalog"]
            cls = edge["source"]["class"]
            field = edge["field"]
            if ((source == "Validator" and cls == "CValidatorCombine"
                 and re.fullmatch(r"CombineArray\[\d+\]", field))
                    or (source == "Abil" and cls.startswith("CAbil")
                        and re.fullmatch(r"AutoCastValidatorArray\[\d+\]", field))):
                edge["confidence"] = "typed_field"
