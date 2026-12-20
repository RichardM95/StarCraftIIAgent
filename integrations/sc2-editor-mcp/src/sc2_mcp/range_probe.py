"""Independent range observations in disposable test maps only."""
from .errors import SC2Error


def render(parameters, run_id):
    from .probes import _identifier, _number
    required = {"caster", "target", "cooldown", "behavior", "effect", "ability", "cases"}
    if set(parameters) != required:
        raise SC2Error("invalid_probe_parameter", "Expected fixed range fixture fields")
    names = {k: _identifier(parameters[k], k) for k in required - {"cases"}}
    cases = parameters["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= 8:
        raise SC2Error("invalid_probe_parameter", "Expected 1–8 upgrade cases")
    phases, assertions, calls = [], [], []
    groups = []
    for index, case in enumerate(cases):
        if (not isinstance(case, dict) or set(case) != {"upgrades", "radius"}
                or not isinstance(case["upgrades"], list) or len(case["upgrades"]) > 12):
            raise SC2Error("invalid_probe_parameter", "Invalid range condition")
        upgrades = [_identifier(u, "upgrade") for u in case["upgrades"]]
        radius = _number(case["radius"], "radius", 4, 24)
        if len(set(upgrades)) != len(upgrades):
            raise SC2Error("invalid_probe_parameter", "Duplicate upgrade")
        groups.append(upgrades)
    all_upgrades = sorted(set(u for group in groups for u in group))
    if len(all_upgrades) > 24:
        raise SC2Error("invalid_probe_parameter", "Too many upgrade conditions")
    for index, (case, upgrades) in enumerate(zip(cases, groups)):
        radius = float(case["radius"])
        calls.extend(f'TechTreeUpgradeAddLevel(1, "{u}", 1);' for u in upgrades)
        calls.append("Wait(0.5, c_timeGame);")
        for side, offset in (("Inside",-0.5), ("Outside",2)):
            phase = f"Case{index}{side}"
            phases.append(phase)
            calls.append(f'Sample("{phase}", {radius+offset:.4f});')
            for u in all_upgrades:
                calls.append(f'BankValueSetFromInt(results, "{phase}", "Upgrade{u}", TechTreeUpgradeCount(1, "{u}", c_techCountCompleteOnly));')
                assertions.append(dict(id=phase+"Upgrade"+u, section=phase, key="Upgrade"+u,
                                       operator="eq", expected=int(u in upgrades)))
            for key in ("AutoRange","SearchRadius"):
                for op, delta in (("gte",-0.01), ("lte",0.01)):
                    assertions.append(dict(id=phase+key+op, section=phase, key=key,
                                           operator=op, expected=round(radius+delta,5)))
            for key in ("Valid","Cast","Hit"):
                assertions.append(dict(id=phase+key, section=phase, key=key, operator="eq",
                                       expected=int(key=="Valid" or offset<0)))
        calls.extend(f'TechTreeUpgradeAddLevel(1, "{u}", -1);' for u in reversed(upgrades))
    from pathlib import Path
    text = (Path(__file__).parent/"templates"/"range_boundary.galaxy").read_text("utf8")
    for key, value in dict(names, run=run_id, calls="\n    ".join(calls)).items():
        text = text.replace("__"+key+"__", value)
    return text.encode(), phases, assertions
