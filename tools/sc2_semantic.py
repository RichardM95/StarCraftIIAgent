"""Identity-aware comparisons inspired by SuperQuail/SC2Diff. No working tree required."""
from collections import Counter
from difflib import unified_diff
import hashlib
from pathlib import Path
import xml.etree.ElementTree as ET

from sc2_archive import scan
from sc2_mpq import INTERNAL
from sc2_components import component_path, component_session, source_for, verify_archives


def _fields(root):
    fields = {}

    def walk(node, path):
        fields[path] = node.tag
        for key, value in node.attrib.items():
            fields[path + "/@" + key] = value
        if node.text and node.text.strip():
            fields[path + "/#text"] = node.text
        # Only named declarations can be reordered. References, actions, array
        # elements and dependencies keep their position even when they have IDs.
        labels = []
        for child in node:
            label = None
            if node.tag == "Catalog" and child.get("id"):
                label = f"{child.tag}[{child.get('id')}]"
            elif node.tag == "Objects" and child.get("Id"):
                label = f"{child.tag}[{child.get('Id')}]"
            elif node.tag in {"TriggerData", "Library"} and child.tag in {"Library", "Element"} and child.get("Id"):
                label = f"{child.tag}[{child.get('Type', '')}:{child.get('Id')}]"
            labels.append(label)
        totals = Counter(labels)
        position = 0
        for label, child in zip(labels, node):
            if not label or totals[label] > 1:
                label = f"{child.tag}[#{position}]"
                position += 1
            key = path + "/" + label
            walk(child, key)
            if child.tail and child.tail.strip():
                fields[key + "/#tail"] = child.tail

    walk(root, root.tag)
    return fields


def _strings(raw):
    result = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith(("//", "#")):
            continue
        key, sep, value = line.partition("=")
        if not sep or not key or key in result:
            raise ValueError("duplicate or malformed localization key: " + key[:80])
        result[key] = value
    return result


def compare(name, before, after, limit=20):
    """Compare two versions of a single changed member, including a bounded preview."""
    path = Path(name.lower())
    if path.suffix == ".galaxy" or path.name == "preloadassetdb.txt":
        lines = [raw.decode("utf-8-sig").splitlines() for raw in (before, after)]
        delta = list(unified_diff(*lines, lineterm="", n=1))
        return dict(kind="galaxy" if path.suffix == ".galaxy" else "preload", lines=delta[:limit], truncated=len(delta) > limit, changed=bool(delta))
    if path.name.endswith("strings.txt") or (path.suffix == ".txt" and "localizeddata" in path.parts):
        kind = "strings"
        old, new = _strings(before), _strings(after)
    elif path.suffix in {".xml", ".sc2components", ".sc2layout", ".sc2style", ".sc2lib"} or path.name in {
            "objects", "triggers", "documentinfo"}:
        kind = "xml"
        old, new = (_fields(ET.fromstring(raw)) for raw in (before, after))
    else:
        return dict(kind="binary", changed=True)
    changes = [dict(field=k, before=old.get(k), after=new.get(k))
               for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k)]
    return dict(kind=kind, fields=changes[:limit], total=len(changes),
                truncated=len(changes) > limit, changed=bool(changes))


def _inventory(root):
    archive = source_for(root)
    if archive is None:
        snapshot = scan(root)
        if snapshot["kind"] != "directory":
            raise ValueError("Expected Components or a supported SC2 archive")
        return {k: v for k, v in snapshot["entries"].items() if v["kind"] == "file"}
    entries = {}
    for member in archive.members.values():
        key = member["name"].replace("\\", "/")
        if key.casefold() in INTERNAL:
            continue
        with (component_path(root) / key).open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        entries[key] = dict(size=member["size"], sha256=checksum)
    return entries


@component_session
def difference(before, after, limit=20):
    a, b = _inventory(before), _inventory(after)
    rows, problems = [], []
    for name in sorted(a.keys() | b.keys()):
        old, new = a.get(name, {}), b.get(name, {})
        if old.get("sha256") == new.get("sha256"):
            continue
        row = dict(path=name, change="added" if not old else "removed" if not new else "modified",
                   before=old.get("sha256"), after=new.get("sha256"),
                   size_before=old.get("size"), size_after=new.get("size"))
        if old and new:
            try:
                if max(old["size"], new["size"]) > 16 * 1024 * 1024:
                    row["kind"] = "hash-only"
                    if (Path(name.lower()).name in {"triggers", "objects", "documentinfo"} or
                            name.lower().endswith((".xml", ".txt", ".sc2lib", ".sc2layout", ".sc2components",
                                                   ".sc2style", ".galaxy"))):
                        problems.append(f"{name}: semantic size limit exceeded")
                else:
                    data = [(component_path(root) / name).read_bytes() for root in (before, after)]
                    if any(hashlib.sha256(raw).hexdigest() != info["sha256"]
                           for raw, info in zip(data, (old, new))):
                        raise ValueError("input changed during comparison")
                    detail = compare(name, *data, limit)
                    if not detail.pop("changed"):
                        continue
                    row.update(detail)
            except (ET.ParseError, ValueError, LookupError, RecursionError) as exc:
                problems.append(f"{name}: {exc}")
                row["kind"] = "unparsed"
        rows.append(row)
    verify_archives()
    return rows, problems
