"""Derive isolated boundary probes from local, explicit branch evidence."""
import hashlib
import re
from decimal import Decimal
from itertools import product


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def single(rows):
    rows = list(rows)
    require(len(rows) == 1, "missing_or_ambiguous_link")
    return rows[0]


def activation(root, upgrades, hashes):
    def read(path):
        require(path.resolve().is_relative_to(root), "external_trigger")
        raw = path.read_bytes()
        hashes[str(path.relative_to(root))] = hashlib.sha256(raw).hexdigest()
        return raw.decode("utf-8-sig")

    gui = read(root / "Triggers")
    term = re.compile(r'\(TechTreeUpgradeCount\(1, "(\w+)", c_techCountCompleteOnly\) == ([01])\)')
    switch = re.compile(r'^\s*if \((.+)\) \{\s*(\w+)\("(\w+)", 1\);\s*'
                        r'\}\s*else \{\s*\2\("\3", 0\);\s*\}', re.M)
    setter = re.compile(r'^void (\w+) \(string (\w+), int (\w+)\) \{[^{}]*'
                        r'if \(\(TechTreeUpgradeCount\(1, \2, c_techCountCompleteOnly\) != \3\)\) \{\s*'
                        r'libNtve_gf_SetUpgradeLevelForPlayer\(1, \2, \3\);\s*\}\s*\}', re.M)
    found = {}
    for path in sorted((root / "Base.SC2Data").glob("Lib*.galaxy")):
        code = read(path)
        helpers = {m[1] for m in setter.finditer(code)}
        for expr, fn, name in switch.findall(code):
            if name not in upgrades:
                continue
            require(fn in helpers and name not in found, "ambiguous_upgrade_setter")
            tests = {}
            for part in expr.split(" && "):
                match = term.fullmatch(part)
                require(match and match[1] not in tests, "unsupported_activation")
                tests[match[1]] = int(match[2])
            require(all(f"<Value>{key}</Value>" in gui for key in [*tests, name]), "missing_gui_ids")
            found[name] = tests
    require(set(found) == upgrades, "incomplete_activation")
    return found


def derive(root, objects, obj, graph, scenarios, validators, base, desired, hashes):
    def children(node):
        return [e["target"] for e in node["links"]]

    def predicates(key, trail=()):
        require(key not in trail and len(trail) < 48, "cyclic_condition")
        node = graph[key]
        kind = node["type"]
        if kind == "CRequirementCountUpgrade":
            require(node["upgrade"]["State"] == "CompleteOnly", "unsupported_count")
            return {node["upgrade"]["Link"]: 1}
        require(kind in ("CValidatorPlayerRequirement", "CRequirement", "CRequirementNot",
                         "CValidatorCombine"), "unsupported_predicate")
        require(node.get("Find", "1") == "1" and node.get("Type", "And") == "And", "unsupported_logic")
        result = predicates(single(children(node)), trail + (key,))
        if kind == "CRequirementNot" or node.get("Negate") == "1":
            return {k: 1-v for k, v in result.items()}
        return result

    def targets(key, trail=()):
        if key in trail or len(trail) > 32:
            return
        node = graph.get(key, {})
        if node.get("Negate") == "1":
            return
        if node.get("type") == "CValidatorUnitType":
            yield node["Value"]
        if node.get("type") == "CValidatorCombine":
            for child in children(node):
                yield from targets(child, trail + (key,))

    try:
        require(scenarios and validators, "no_range_branches")
        top = graph["Validator:" + single(obj.findall("AutoCastValidatorArray")).attrib["value"]]
        require(top.get("Type") == "Or" and not top.get("Negate"), "expected_or")
        upgrades = {s["upgrade"]: s for s in scenarios}
        require(len(upgrades) == len(scenarios), "duplicate_upgrade")
        gates = activation(root, set(upgrades), hashes)
        branches, cases, types = [], [], []
        for key in children(top):
            group = graph[key]
            require(group.get("Type") == "And" and not group.get("Negate"), "expected_and")
            conditions, areas = {}, []
            for child in children(group):
                if graph[child]["type"] == "CValidatorLocationEnumArea":
                    areas.append(child)
                else:
                    pred = predicates(child)
                    require(not conditions.keys() & pred.keys(), "duplicate_condition")
                    conditions.update(pred)
            area = single(areas)
            vid = area.split(":", 1)[1]
            entry = single(graph[area]["areas"])
            require(entry.get("Compare") == "GE" and entry.get("Count") == "1", "unsupported_area")
            types.extend(targets(single(children(graph[area]))))
            branches.append(dict(validator=vid, conditions=conditions, slot=entry.get("index")))
        keys = sorted({k for item in branches for k in item["conditions"]})
        require(len(keys) <= 10 and set(validators) == {b["validator"] for b in branches},
                "incomplete_branch_coverage")
        for bits in product((0, 1), repeat=len(keys)):
            state = dict(zip(keys, bits))
            def active(test):
                return all(state[k] == v for k, v in test.items())
            branch = single(b for b in branches if active(b["conditions"]))
            matches = [u for u, gate in gates.items() if active(gate)]
            upgrade = single(matches) if matches else None
            if "upgrade" in branch:
                require(branch["upgrade"] == upgrade, "mixed_branch")
            branch["upgrade"] = upgrade
        require({b["upgrade"] for b in branches} >= set(upgrades), "uncovered_upgrade")
        for b in branches:
            case = upgrades.get(b["upgrade"], {})
            before = list(map(Decimal, case.get("current", base)))
            after = list(map(Decimal, case.get("predicted", desired)))
            require(before[0] == before[1] == Decimal(single(validators[b["validator"]]))
                    and after[0] == after[1], "divergent_radii")
            b["radius"] = str(after[1])
            enabled = [k for k, v in b["conditions"].items() if v]
            if case:
                enabled.append(b["upgrade"])
            cases.append(dict(upgrades=enabled, radius=float(after[1])))
        ability = obj.attrib["id"]
        caster = single(o.attrib["id"] for rows in objects.values() for o in rows
                        if o.tag == "CUnit" and any(a.get("Link") == ability for a in o.findall("AbilArray")))
        behavior = single({n["Behavior"] for n in graph.values() if n.get("type") == "CEffectApplyBehavior"})
        require(types, "no_local_target")
        spec = dict(caster=caster, target=types[0], behavior=behavior, ability=ability,
                    effect=single(obj.findall("Effect")).attrib["value"],
                    cooldown=single(obj.findall("Cost/Cooldown")).attrib["Link"], cases=cases)
        return dict(template="range_boundary", spec=spec, branches=branches,
                    assumptions=["binary_player_one_upgrades", "generated_switches_with_gui_ids",
                                 "first_local_target_requires_runtime_check"])
    except (ValueError, KeyError, OSError) as exc:
        return {"blocked": str(exc)}
