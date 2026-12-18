"""Verify the bundled 75% ceiling transform on two Triggers snapshots."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

MARKER = "AttackWaveModifier unit quantities scaled by 75 percent with ceiling."
MODIFIER = ("67AA1763", "4F54E5A0")
DIFFICULTY = ("Lotv", "A6DBDC2B")
SLOTS = ("easy", "normal", "hard", "expert")
DIFF_IDS = ("68571483", "0A001767", "4BA3AD0F", "760D9F48")
ACTIONS = {
    ("Ntve", "253D7FAD"): ("24D9A2D7", "B52CD455", "AD14DE85", "A166DBF3"),
    ("67AA1763", "6EB258E9"): ("E7457FB6",),
}
SCRIPT_CALL = r"\blib67AA1763_gf_AttackWaveModifier\s*\("
SCRIPT = re.compile(SCRIPT_CALL + r"\s*(\d+|libLotv_gf_DifficultyValueInt2\s*\(\s*"
                    r"\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\))\s*\)")
IGNORED = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', re.S)


def definition(element, tag):
    nodes = element.findall(tag)
    if len(nodes) != 1:
        raise ValueError(f"{element.get('Id')}: expected one {tag}")
    return nodes[0].get("Library", ""), nodes[0].get("Id")


def quantities(root):
    """Replace each recognized number by a placeholder for the structural comparison."""
    values = {}
    index = {}
    if root.tag != "TriggerData":
        raise ValueError("expected TriggerData")
    if root.find("Library") is not None:
        raise ValueError("embedded libraries require a separate profile")
    for element in root.findall("Element"):
        ident = element.attrib["Id"]
        if ident in index:
            raise ValueError(f"duplicate Element ID {ident}")
        index[ident] = element

    def resolve(ref, kind):
        node = index.get(ref.get("Id"))
        if ref.get("Library") or ref.get("Type") != kind or node is None or node.get("Type") != kind:
            raise ValueError(f"invalid {kind} reference {ref.attrib}")
        return node

    def arguments(call, required, strict=False):
        params = {}
        library, _ = definition(call, "FunctionDef")
        for ref in call.findall("Parameter"):
            param = resolve(ref, "Param")
            scope, ident = definition(param, "ParameterDef")
            if ident not in required and not strict:
                continue
            if uses[param.get("Id")] != 1:
                raise ValueError(f"shared quantity parameter {param.get('Id')}")
            if ident in params or scope not in ("", library):
                raise ValueError(f"duplicate or wrong-library parameter {ident}")
            params[ident] = param
        if params.keys() != set(required):
            raise ValueError(f"{call.get('Id')}: expected parameter IDs {required}")
        return [params[k] for k in required]

    def nested(param):
        refs = param.findall("FunctionCall")
        if len(refs) != 1 or param.find("Value") is not None:
            raise ValueError(f"{param.get('Id')}: missing or ambiguous wrapper")
        if uses[refs[0].get("Id")] != 1:
            raise ValueError("shared quantity expression")
        return resolve(refs[0], "FunctionCall")

    def literal(param, slot):
        nodes = param.findall("Value")
        typed = param.find("ValueType")
        if (len(nodes) != 1 or typed is None or typed.get("Type") != "int"
                or not re.fullmatch(r"\d+", nodes[0].text or "") or param.find("FunctionCall") is not None):
            raise ValueError(f"{param.get('Id')}: unsupported or shared quantity")
        values[f"{param.get('Id')}/{slot}"] = int(nodes[0].text)
        nodes[0].text = "#quantity"

    calls = [e for e in index.values() if e.get("Type") == "FunctionCall" and e.find("FunctionDef") is not None]
    # A shared subtree would also scale a non-wave consumer.
    uses = Counter(ref.get("Id") for ref in root.iter()
                   if ref.tag in ("Parameter", "FunctionCall") and not ref.get("Library"))
    slots = {}
    for call in calls:
        key = definition(call, "FunctionDef")
        if key in ACTIONS:
            required = ACTIONS[key]
            for i, param in enumerate(arguments(call, required)):
                wrapper = nested(param)
                if definition(wrapper, "FunctionDef") != MODIFIER or wrapper in slots:
                    raise ValueError(f"{param.get('Id')}: wrong or shared modifier")
                slots[wrapper] = SLOTS[i] if len(required) == 4 else "flexible"
    for call in calls:
        if definition(call, "FunctionDef") != MODIFIER:
            continue
        param, = arguments(call, ("4D4D221F",), strict=True)
        if param.find("FunctionCall") is None:
            literal(param, slots.get(call, "modifier"))
        else:
            diff = nested(param)
            if definition(diff, "FunctionDef") != DIFFICULTY:
                raise ValueError(f"{param.get('Id')}: unsupported nested function")
            for slot, leaf in zip(SLOTS, arguments(diff, DIFF_IDS, strict=True)):
                literal(leaf, slot)

    for i, node in enumerate(root.iter()):
        if node.tag not in ("Script", "ScriptCode") or not node.text:
            continue
        code = IGNORED.sub(lambda m: " " * len(m[0]), node.text)
        matches = list(SCRIPT.finditer(code))
        if len(matches) != len(re.findall(SCRIPT_CALL, code)):
            raise ValueError("unsupported script modifier")
        for j, match in reversed(list(enumerate(matches))):
            inputs = re.findall(r"\b\d+\b", match[1])
            for slot, value in zip(SLOTS if len(inputs) == 4 else ["literal"], inputs):
                values[f"script/{i}/{j}/{slot}"] = int(value)
            node.text = node.text[:match.start()] + f"#modifier{len(inputs)}" + node.text[match.end():]
    return values


def snapshot(path, expected):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    root = ET.parse(path, parser).getroot()
    markers = [e for e in root if e.tag is ET.Comment and e.text.strip() == MARKER]
    if len(markers) != expected:
        raise ValueError(f"{path}: expected {expected} scaling marker(s)")
    for marker in markers:
        root.remove(marker)
    values = quantities(root)
    for node in root.iter():
        if node.text and not node.text.strip():
            node.text = None
        if node.tail and not node.tail.strip():
            node.tail = None
    return values, ET.tostring(root)


def verify(before, after):
    old, original = snapshot(before, 0)
    new, candidate = snapshot(after, 1)
    if not old or old.keys() != new.keys():
        raise ValueError("no quantities or changed quantity bindings")
    if original != candidate:
        raise ValueError("unrelated change or rewired expression")
    for key, value in old.items():
        expected = (value * 3 + 3) // 4
        if new[key] != expected:
            raise ValueError(f"{key}: {value} -> {new[key]}, expected {expected}")
    return old, new


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--ui-language", choices=["zh-CN", "en"], default="zh-CN")
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args(argv)
    try:
        old, new = verify(args.before, args.after)
    except (ValueError, KeyError, OSError, ET.ParseError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.details:
        for key in old:
            print(f"{key}: {old[key]} -> {new[key]}")
    changed = sum(v != new[k] for k, v in old.items())
    print("已验证数量" if args.ui_language == "zh-CN" else "Verified quantities", len(old),
          f"({changed} changed)", dict(Counter(k.split("/")[-1] for k in old)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
