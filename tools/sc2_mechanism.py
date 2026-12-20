"""Read-only range analysis for SC2 ability, search, upgrade and validator declarations."""
import argparse
from sc2_numeric import modify
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET


def _number(text):
    try:
        value = Decimal(text)
    except (TypeError, InvalidOperation) as exc:
        raise ValueError("Invalid number") from exc
    if not value.is_finite() or value < 0 or value > 100000:
        raise ValueError("Expected a finite non-negative range or multiplier")
    return value


def condition_graph(objects, obj, next_effect):
    """Keep branch order and negation. Resolve only explicit local links."""
    nodes = {}
    pending = [("Validator", v.get("value")) for v in obj.findall("AutoCastValidatorArray")]
    if next_effect:
        pending.append(("Effect", next_effect))
    while pending:
        kind, ident = pending.pop()
        key = f"{kind}:{ident}"
        if key in nodes:
            continue
        entries = [item for item in objects.get(ident, ()) if item.tag.startswith("C"+kind)]
        if len(entries) != 1:
            nodes[key] = {"unknown": "missing_or_ambiguous"}
            continue
        item = entries[0]
        node = nodes[key] = {"type": item.tag, "links": []}
        if item.get("parent"):
            node["parent"] = item.get("parent")
        def link(role, target_kind, target, **conditions):
            if target:
                node["links"].append(dict(role=role, target=f"{target_kind}:{target}", **conditions))
                pending.append((target_kind, target))
        for child in item:
            value = child.get("value")
            if child.tag == "Value" and item.tag == "CValidatorUnitType":
                node["Value"] = value
            elif child.tag in ("Negate", "Type", "Find", "Compare", "Filters", "SearchFilters", "Behavior"):
                node[child.tag] = value
            elif child.tag in ("CombineArray","ValidatorArray"):
                link(child.tag, "Validator", value)
            elif child.tag == "Value" and item.tag == "CValidatorPlayerRequirement":
                link("requires", "Requirement", value)
            elif child.tag == "NodeArray" and child.get("index") == "Use":
                link("use", "Requirement", child.get("Link"))
            elif child.tag == "OperandArray":
                link("operand", "Requirement", value)
            elif child.tag == "Count" and item.tag == "CRequirementCountUpgrade":
                node["upgrade"] = dict(child.attrib)
            elif child.tag == "CaseArray":
                link("case", "Effect", child.get("Effect"), validator=child.get("Validator"))
                link("condition", "Validator", child.get("Validator"))
            elif child.tag in ("CaseDefault","EffectArray"):
                link(child.tag, "Effect", value)
            elif child.tag == "AreaArray":
                node.setdefault("areas", []).append({**child.attrib, **{v.tag:v.get("value") for v in child}})
                link("eligible", "Validator", child.findtext("Validator") or
                     next((v.get("value") for v in child.findall("Validator")),None))
    return nodes


def range_changes(fields, base, desired, scenarios, validators, objects, seen):
    """Produce a reviewable change set. Equality alone never authorizes a write."""
    operations, review = [], []
    for name, before, after in zip(fields, base, desired):
        kind, ident, path = name.split(",")
        if before != after:
            operations.append(dict(operation="set", catalog=kind, object_id=ident, field_path=path,
                                   expected=str(before), value=str(after)))
    consumers = defaultdict(set)
    for ident, items in objects.items():
        for item in items:
            for child in item.iter():
                for ref in child.attrib.values():
                    if ref in seen and child is not item:
                        consumers[ref].add((item.tag,ident))
    for vid, radii in validators.items():
        matches = {Decimal(c["predicted"][1]) for c in scenarios
                   if len(radii)==1 and Decimal(c["current"][1]) == _number(radii[0])}
        if len(radii)==1 and _number(radii[0]) == base[1]:
            matches.add(desired[1])
        uses = set()
        stack = [vid]
        visited = set()
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            for tag, ident in consumers[node]:
                if tag.startswith("CValidator") and ident in seen:
                    stack.append(ident)
                else:
                    uses.add((tag,ident))
        review.append(dict(validator=vid, current=radii, possible=sorted(map(str,matches)),
                           upstream=sorted(visited), consumers=sorted(uses), status="shared" if len(uses)>1 else "requires_effective_references"))
    return {"operations":operations, "validator_review":review, "apply":False,
            "requires":["active_dependencies","effective_references","explicit_array_slots","source_context"]}


def inspect_range(target, ability, proposed=None):
    """Use explicit local declarations only. Never infer upgrade activation from ID spelling."""
    root = Path(target).resolve()
    data = root / "Base.SC2Data" / "GameData"
    objects = defaultdict(list)
    sources = {}
    area_sources = {}
    for path in sorted(data.rglob("*.xml")):
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"External XML source: {path}")
        raw = path.read_bytes()
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise ValueError("DTD and entity declarations are unsupported")
        sources[str(path.relative_to(root))] = hashlib.sha256(raw).hexdigest()
        for obj in ET.fromstring(raw):
            if obj.get("id"):
                objects[obj.get("id")].append(obj)
                if obj.tag in ("CEffectEnumArea", "CValidatorLocationEnumArea"):
                    kind = "Effect" if obj.tag == "CEffectEnumArea" else "Validator"
                    areas = obj.findall("AreaArray")
                    if len(areas) == 1:
                        area_sources[(kind, obj.get("id"))] = dict(
                            source_sha256=sources[str(path.relative_to(root))],
                            normalize=areas[0].get("index") is None)

    def one(ident, prefix):
        candidates = [obj for obj in objects.get(ident, ()) if obj.tag.startswith(prefix)]
        if len(candidates) != 1:
            raise ValueError(f"Expected one local {prefix} declaration for {ident}")
        return candidates[0]

    def field(obj, name):
        rows = obj.findall(name)
        if len(rows) != 1 or rows[0].get("value") is None:
            raise ValueError(f"Ambiguous or inherited {obj.get('id')}.{name}")
        return rows[0].get("value")

    obj = one(ability, "CAbil")
    effect = field(obj, "Effect")
    search = one(effect, "CEffectEnumArea")
    areas = search.findall("AreaArray")
    if len(areas) != 1 or areas[0].get("index", "0") != "0":
        raise ValueError("Expected one explicit search area at index 0")
    radius = areas[0].get("Radius")
    if radius is None:
        radius = field(areas[0], "Radius")
    base = [_number(field(obj, "AutoCastRange")), _number(radius)]
    desired = [_number(str(proposed))] * 2 if proposed is not None else base
    fields = [f"Abil,{ability},AutoCastRange", f"Effect,{effect},AreaArray[0].Radius"]
    scenarios = []
    unknown = []
    for ident, rows in sorted(objects.items()):
        for up in rows:
            if up.tag != "CUpgrade":
                continue
            modifiers = [m for m in up.findall("EffectArray") if m.get("Reference") in fields]
            if not modifiers:
                continue
            if (len({m.get("Reference") for m in modifiers}) != len(modifiers)
                    or any(m.get("Operation") != "Multiply" or m.get("Value") is None for m in modifiers)):
                unknown.append(ident)
                continue
            factors = {m.get("Reference"): _number(m.get("Value")) for m in modifiers}
            multipliers = [factors.get(f, Decimal(1)) for f in fields]
            scenarios.append(dict(upgrade=ident, multipliers=list(map(str, multipliers)),
                                  current=[str(modify(v,"Multiply",m)) for v, m in zip(base, multipliers)],
                                  predicted=[str(modify(v,"Multiply",m)) for v, m in zip(desired, multipliers)]))

    seen = set()
    validators = {}
    queue = [v.get("value") for v in obj.findall("AutoCastValidatorArray")]
    while queue:
        vid = queue.pop()
        if not vid or vid in seen:
            continue
        seen.add(vid)
        nodes = [v for v in objects.get(vid, ()) if v.tag.startswith("CValidator")]
        if len(nodes) != 1:
            unknown.append(vid)
            continue
        node = nodes[0]
        queue.extend(v.get("value") for v in node.findall("CombineArray"))
        values = [v.get("value") for v in node.findall("AreaArray/Radius")]
        if values:
            validators[vid] = values

    # Radius equality is a lead, never evidence that a validator belongs to
    # a particular upgrade. Mapping the condition still requires its branch.
    for case in scenarios:
        before, after = map(Decimal, (case["current"][1], case["predicted"][1]))
        case["review_validators"] = [
            key for key, values in sorted(validators.items())
            if before != after and any(_number(v) == before for v in values)
        ]
    probes = []
    for case in scenarios:
        for index, observation in enumerate(("auto_cast", "effect_hit")):
            radius = Decimal(case["predicted"][index])
            for side, expected in (("inside", True), ("outside", False)):
                probes.append(dict(upgrade=case["upgrade"], observation=observation,
                                   boundary=str(radius), side=side, expected=expected))
    batches = []
    for start in range(0, len(probes), 30):
        group = probes[start:start+30]
        batches.append(dict(kind="coverage_mask", expected={"matched_mask": (1 << len(group))-1},
                            cases=[dict(item, bit=1 << i) for i,item in enumerate(group)]))
    follow = areas[0].get("Effect")
    from sc2_scenarios import derive
    graph = condition_graph(objects, obj, follow)
    derived = ({"blocked":"unresolved_modifiers"} if unknown else
               derive(root, objects, obj, graph, scenarios, validators, base, desired, sources))
    bindings = {kind + ":" + name: area_sources[(kind, name)]
                for kind, name in [("Effect", effect), *(("Validator", v) for v in validators)]
                if (kind, name) in area_sources}
    return dict(condition_graph=graph, derived=derived, area_sources=bindings,
                change_plan=range_changes(fields, base, desired, scenarios, validators, objects, seen),
                ability=ability, probe_plan=batches, probe_state="requires_isolated_map",
                review_scope="validator candidates by matching local radius only",
                search=effect, next_effect=areas[0].get("Effect"),
                fields=fields, declared=list(map(str, base)), scenarios=scenarios,
                validator_radii=validators, unknown=unknown, source_hashes=sources,
                scope="local_declarations", assumption="one listed upgrade once, no other modifiers",
                runtime_verified=False, review_required=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--target", type=Path, required=True)
    cli.add_argument("--ability", required=True)
    cli.add_argument("--range", dest="proposed")
    cli.add_argument("--ui-language", choices=["zh-CN","en"], default="zh-CN")
    args = cli.parse_args()
    try:
        print(json.dumps(inspect_range(args.target, args.ability, args.proposed), ensure_ascii=False))
    except (OSError, ValueError, InvalidOperation, ET.ParseError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
