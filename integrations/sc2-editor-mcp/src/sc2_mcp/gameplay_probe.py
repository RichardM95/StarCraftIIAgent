"""Read integer observations from a map's own GUI and assert them in its run Bank."""
from __future__ import annotations

import re

from .errors import SC2Error


_CASES = {
    "catalog_unit_life": {
        "inputs": {"observed", "unit1_life", "unit2_life", "unit3_life", "unit4_life"},
        "metrics": {key: "{"+key+"}" for key in ("unit1_life","unit2_life","unit3_life","unit4_life")},
    },
    "automatic_morph": {
        "inputs": {"observed", "converted"},
        "metrics": {"converted": "{converted}"},
    },
    "reward_grant": {
        "inputs": {"observed", "units_before", "units_after"},
        "metrics": {"units_granted": "{units_after} - {units_before}"},
    },
    "coverage_mask": {
        "inputs": {"observed", "matched_mask"},
        "metrics": {"matched_mask": "{matched_mask}"},
    },
    "command_effect": {
        "inputs": {"observed", "submitted", "resource_before", "resource_after",
                   "charges_before", "charges_after", "effects_before", "effects_after"},
        "metrics": {"submitted": "{submitted}", "resource_spent": "{resource_before} - {resource_after}",
                    "charges_spent": "{charges_before} - {charges_after}",
                    "effects_applied": "{effects_after} - {effects_before}"},
    },
}


def prepare_gameplay_probe(spec):
    if spec is None:
        return None
    if (not isinstance(spec, dict) or set(spec) != {"kind", "globals", "expected"}
            or not isinstance(spec["kind"], str) or spec["kind"] not in _CASES):
        raise SC2Error("invalid_gameplay_probe", "Supply kind, globals and expected for a supported gameplay probe.")
    case = _CASES[spec["kind"]]
    names, expected = spec["globals"], spec["expected"]
    if (not isinstance(names, dict) or names.keys() != case["inputs"]
            or any(not isinstance(name, str) or not re.fullmatch(r"gv_[A-Za-z0-9_]{1,100}", name)
                   for name in names.values())):
        raise SC2Error("invalid_gameplay_probe", "Supply every required observation as a generated GUI global.",
                       required=sorted(case["inputs"]))
    coverage = spec["kind"] == "coverage_mask"
    if (not isinstance(expected, dict) or expected.keys() != case["metrics"].keys()
            or any(type(value) is not int or not int(coverage) <= value <= 2147483647 for value in expected.values())
            or ("submitted" in expected and expected["submitted"] != 1)):
        message = ("Supply a positive Galaxy integer as the expected matched_mask." if coverage
                   else "Supply expected counts for all metrics.")
        raise SC2Error("invalid_gameplay_probe", message,
                       required=sorted(case["metrics"]))
    return {"kind": spec["kind"], "globals": dict(names), "expected": dict(expected)}


def bank_assertions(spec):
    expected = {"observed": 1, **spec["expected"]}
    return [{"id": f"gameplay_{key}", "section": "Gameplay", "key": key, "operator": "eq",
             "expected": value} for key, value in expected.items()]


def bank_lines(spec, declarations):
    names = spec["globals"]
    for name in sorted(set(names.values())):
        if not any(re.fullmatch(rf"int\s+{re.escape(name)}\s*(?:=.*)?;", line.strip()) for line in declarations):
            raise SC2Error("gameplay_observation_missing", "Observation requires an emitted scalar integer global.",
                           symbol=name)
    metrics = {key: f"{{{key}}}" for key in sorted(names)}
    metrics.update(_CASES[spec["kind"]]["metrics"])
    return [f'BankValueSetFromInt(offlineBank, "Gameplay", "{key}", {expression.format_map(names)});'
            for key, expression in metrics.items()]
