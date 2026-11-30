import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.gameplay_probe import bank_assertions, bank_lines, prepare_gameplay_probe
from sc2_mcp.offline_test import proof_lines
from sc2_mcp.probe_bank import parse_probe_bank


@pytest.mark.parametrize(("kind", "expected", "observations", "verdict"), [
    ("reward_grant", {"units_granted": 2}, {"observed": 1, "units_granted": 2}, "complete"),
    ("reward_grant", {"units_granted": 0}, {"observed": 0, "units_granted": 0}, "failed"),
    ("command_effect", {"submitted": 1, "resource_spent": 25, "charges_spent": 1, "effects_applied": 2},
     {"observed": 1, "submitted": 1, "resource_spent": 25, "charges_spent": 1, "effects_applied": 2}, "complete"),
    ("command_effect", {"submitted": 1, "resource_spent": 25, "charges_spent": 1, "effects_applied": 2},
     {"observed": 1, "submitted": 1, "resource_spent": 0, "charges_spent": 0, "effects_applied": 0}, "failed"),
])
def test_gameplay_observations_distinguish_missing_action_and_effects(kind, expected, observations, verdict):
    inputs = ["observed", "units_before", "units_after"] if kind == "reward_grant" else [
        "observed", "submitted", "resource_before", "resource_after", "charges_before", "charges_after",
        "effects_before", "effects_after"]
    names = {key: "gv_" + key for key in inputs}
    spec = prepare_gameplay_probe({"kind": kind, "globals": names, "expected": expected})
    sample = bank_lines(spec, [f"int {name};" for name in names.values()])
    proof = proof_lines("example", 5, sample)
    assert proof.index(sample[0]) > proof.index("Wait(5.0000, c_timeGame);")
    keys = "".join(f'<Key name="{key}"><Value int="{value}"/></Key>' for key, value in observations.items())
    bank = ('<Bank><Section name="Run"><Key name="Status"><Value string="FINISHED"/></Key></Section>'
            f'<Section name="Gameplay">{keys}</Section></Bank>').encode()
    result = parse_probe_bank(bank, assertions=bank_assertions(spec))
    assert result["verdict"] == verdict
    with pytest.raises(SC2Error, match="scalar integer"):
        bank_lines(spec, [f"int {name}[2];" for name in names.values()])


@pytest.mark.parametrize(("observed", "mask", "verdict"), [
    (1, 511, "complete"),
    (1, 255, "failed"),
    (1, 1023, "failed"),
    (0, 511, "failed"),
    (1, None, "partial"),
])
def test_coverage_mask_requires_exact_and_observed_coverage(observed, mask, verdict):
    spec = prepare_gameplay_probe({
        "kind": "coverage_mask",
        "globals": {"observed": "gv_Observed", "matched_mask": "gv_Matched"},
        "expected": {"matched_mask": 511},
    })
    lines = bank_lines(spec, ["int gv_Observed;", "int gv_Matched;"])
    assert 'BankValueSetFromInt(offlineBank, "Gameplay", "matched_mask", gv_Matched);' in lines
    keys = f'<Key name="observed"><Value int="{observed}"/></Key>'
    if mask is not None:
        keys += f'<Key name="matched_mask"><Value int="{mask}"/></Key>'
    bank = ('<Bank><Section name="Run"><Key name="Status"><Value string="FINISHED"/></Key></Section>'
            f'<Section name="Gameplay">{keys}</Section></Bank>').encode()
    assert parse_probe_bank(bank, assertions=bank_assertions(spec))["verdict"] == verdict


@pytest.mark.parametrize("mask", [0, -1, 2**31, True])
def test_coverage_mask_requires_positive_galaxy_int(mask):
    with pytest.raises(SC2Error, match="positive"):
        prepare_gameplay_probe({
            "kind": "coverage_mask",
            "globals": {"observed": "gv_Observed", "matched_mask": "gv_Matched"},
            "expected": {"matched_mask": mask},
        })
