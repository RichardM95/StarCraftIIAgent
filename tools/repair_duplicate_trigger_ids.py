"""Preview library-scoped Element ID collisions and emit a separate candidate."""
import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from xml.parsers import expat


def scan(raw):
    """Identify actual XML attributes without reserializing comments or script text."""
    raw.decode("utf-8-sig")
    if b"\x00" in raw:
        raise ValueError("expected UTF-8")
    if b"<!DOCTYPE" in raw:
        raise ValueError("unsupported DTD")
    root = ET.fromstring(raw)
    if root.tag != "TriggerData":
        raise ValueError("expected TriggerData")
    libraries = [e.get("Id") for e in root.findall("Library")]
    if None in libraries or len(libraries) != len(set(libraries)):
        raise ValueError("ambiguous library scope")
    standard = root.find("Standard")
    default = standard.get("Id", "") if standard is not None else ""
    declarations = defaultdict(list)
    refs = defaultdict(list)
    used = set()
    stack = []
    tags = []
    parser = expat.ParserCreate()

    def start(tag, attrs):
        scope = stack[-1] if stack else default
        if len(stack) == 1 and tag == "Library":
            scope = attrs["Id"]
        declaration = tag == "Element" and (len(stack) == 1 or
                      (len(stack) == 2 and tags[-1] == "Library"))
        stack.append(scope)
        tags.append(tag)
        if declaration and not (attrs.get('Type') and attrs.get('Id')):
            raise ValueError('incomplete Element identity')
        if "Id" not in attrs or tag in ("Library", "Standard"):
            return
        ident = attrs["Id"]
        used.add(ident.upper())
        library = attrs.get("Library", scope)
        kind = attrs.get("Type", "")
        if declaration:
            declarations[library, ident].append(kind)
        refs[library, ident].append((kind, parser.CurrentByteIndex, declaration))

    def end(tag):
        stack.pop()
        tags.pop()

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(raw, True)
    return declarations, refs, used


# Match entire quoted attributes so Id-like text inside another value stays intact.
ATTR = re.compile(rb"""([^\s=<>]+)\s*=\s*(['"])(.*?)\2""", re.S)


def id_span(raw, start, ident):
    for attr in ATTR.finditer(raw, start):
        if attr[1] == b"Id":
            if attr[3] != ident.encode():
                break
            return attr.span(3)
    raise ValueError(f"unsupported Id encoding: {ident}")


def repair(raw, selected=None, library=None):
    declarations, refs, used = scan(raw)
    changes, edits, blocked = [], [], []
    collisions = {key for key, kinds in declarations.items() if len(kinds) > 1}
    targets = {key for key in collisions if (selected is None or key[1] in selected)
               and (library is None or library == key[0])}
    if selected and set(selected) != {ident for _, ident in targets}:
        raise ValueError("selected ID is not duplicated in this scope")
    if selected and library is None and len(targets) != len(set(selected)):
        raise ValueError("select --library to disambiguate the ID")
    for key in sorted(targets):
        scope, ident = key
        kinds = declarations[key]
        label = f"{scope or 'map'}:{ident}"
        if len(set(kinds)) != len(kinds) or not re.fullmatch("[0-9A-Fa-f]{8}", ident):
            blocked.append(f"{label}: ambiguous declaration")
            continue
        if any(not kind for kind, _, _ in refs[key]):
            blocked.append(f"{label}: untyped reference")
            continue
        # Named definitions can also own TriggerStrings keys and generated symbols.
        named = [k for k in kinds if k not in ("Param", "FunctionCall")]
        if len(named) > 1:
            blocked.append(f"{label}: external name bindings require manual review")
            continue
        keep = (named or kinds)[0]
        for kind in kinds:
            if kind == keep:
                continue
            positions = [pos for typ, pos, _ in refs[key] if typ == kind]
            if len(positions) < 2:
                blocked.append(f"{label}: no typed reference for {kind}")
                continue
            nonce = 0
            while True:
                new = sha256(f"{scope}:{ident}:{kind}:{nonce}".encode()).hexdigest()[:8].upper()
                if new not in used:
                    break
                nonce += 1
            used.add(new)
            for pos in positions:
                edits.append((*id_span(raw, pos, ident), new.encode()))
            changes.append((label, kind, new, len(positions) - 1))
    if blocked:
        raise ValueError("; ".join(blocked))
    result = bytearray(raw)
    for a, b, replacement in edits:
        result[a:b] = replacement
    if edits:
        after, _, _ = scan(bytes(result))
        if {key for key, kinds in after.items() if len(kinds) > 1} != collisions - targets:
            raise ValueError("unexpected post-repair collisions")
    return bytes(result), changes, sorted(collisions - targets)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("triggers", type=Path)
    parser.add_argument("--id", action="append")
    parser.add_argument("--library")
    parser.add_argument("--ui-language", choices=["zh-CN", "en"], default="zh-CN")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.apply != bool(args.output):
        parser.error("--apply requires --output NEW_FILE")
    try:
        raw = args.triggers.read_bytes()
        updated, changes, remaining = repair(raw, args.id, args.library)
        print("修复项" if args.ui_language == "zh-CN" else "Repairs", len(changes))
        for label, kind, new, count in changes:
            print(f"{label} {kind} -> {new} ({count} references)")
        if remaining:
            print("Unselected collisions:", remaining)
        if args.apply and changes:
            path = args.output.resolve()
            if any(p.suffix.lower() in (".sc2map", ".sc2mod", ".sc2campaign")
                   for p in path.parents) or path.suffix.lower() == ".galaxy":
                raise ValueError("write a standalone candidate outside Components")
            with args.output.open("xb") as stream:
                stream.write(updated)
        return int(args.check and bool(changes))
    except (ValueError, KeyError, OSError, ET.ParseError, expat.ExpatError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
