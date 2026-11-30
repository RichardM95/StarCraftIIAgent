"""Check a source download and run a read-only attack-wave preview."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from sc2_i18n import UIArgumentParser, current_language, run_cli, tr


ROOT = Path(__file__).resolve().parents[1]
WAVE_SCRIPTS = "skills/sc2-attack-wave-scaling/scripts"
WAVE_SAMPLE = "tools/examples/attack-wave-preview/Triggers"
RELEASE_FILES = {
    "Boss skill": ("skills/sc2-boss-encounters/SKILL.md",),
    "Attack-wave skill": (
        f"{WAVE_SCRIPTS}/wrap_attack_wave_counts.py",
        f"{WAVE_SCRIPTS}/scale_attack_wave_modifier_inputs.py",
        f"{WAVE_SCRIPTS}/convert_custom_ai_to_gui.py",
        WAVE_SAMPLE,
    ),
    "Harness2 sc2-judgment": (
        "tools/harness2_sc2_judgment.py",
        "docs/agents/sc2-routing-cases.json",
        "docs/agents/sc2-planning-blind-cases.json",
        "docs/agents/sc2-planning-transfer-cases.json",
        "docs/agents/sc2-recovery-cases.json",
        "docs/agents/sc2-judgment.en.json",
        "tools/tests/test_harness2_sc2_judgment.py",
    ),
    "Effective command-card audit": (
        "tools/sc2_command_cards.py",
        "tools/tests/test_command_card_audit.py",
    ),
}


def invoke(*args, language="en"):
    result = subprocess.run(
        [sys.executable, "-E", "-s", args[0], "--ui-language", language, *args[1:]],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode:
        raise ValueError(f"{args[0]} failed ({result.returncode})\n{result.stdout}{result.stderr}")
    return result.stdout


def check_release_commands(language):
    for path in RELEASE_FILES["Harness2 sc2-judgment"]:
        if path.endswith(".json"):
            fixture = json.loads((ROOT / path).read_text(encoding="utf-8-sig"))
            if not fixture:
                raise ValueError(f"Harness2 fixture is empty: {path}")
    for name in ("scale_attack_wave_modifier_inputs.py", "convert_custom_ai_to_gui.py"):
        invoke(f"{WAVE_SCRIPTS}/{name}", "--help")
    judgment = ("tools/harness2.py", "sc2-judgment")
    packet = json.loads(invoke(*judgment, language=language))
    if not any(case.startswith("planning_") for case in packet["cases"]):
        raise ValueError("Harness2 did not load the bundled planning cases.")
    with TemporaryDirectory(prefix="sc2-release-") as scratch:
        directory = Path(scratch)
        for mode in ("route", "recovery"):
            baseline = directory / f"{mode}.json"
            invoke(*judgment, f"--{mode}-baseline", str(baseline), language=language)
            if not all(json.loads(baseline.read_text(encoding="utf-8")).values()):
                raise ValueError(f"Harness2 did not load the {mode} rules.")

        component = directory / "Example.SC2Mod"
        data = component / "Base.SC2Data" / "GameData"
        data.mkdir(parents=True)
        (component / "ComponentList.SC2Components").write_text(
            '<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>',
            encoding="utf-8",
        )
        (component / "DocumentInfo").write_text("<DocInfo><Dependencies/></DocInfo>", encoding="utf-8")
        (data / "UnitData.xml").write_text(
            '<Catalog><CUnit id="Example"><CardLayouts index="0">'
            '<LayoutButtons index="0" Face="Example" Type="Passive" Row="2" Column="4"/>'
            '</CardLayouts></CUnit></Catalog>', encoding="utf-8",
        )
        audit = json.loads(invoke(
            "tools/audit-actor-and-card-integrity.py", "--mode", "effective", "--mod-dir",
            str(component), "--mods-dir", str(directory), "--unit", "Example", "--json",
            language=language,
        ))
        card = audit["targets"][0]["units"][0]["buttons"][0]
        if (card["row"], card["column"]) != ("2", "4"):
            raise ValueError("Effective command-card audit did not read the sample slot.")


def main():
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="Also check release files and exercise feature commands.")
    args = parser.parse_args()
    try:
        if args.release:
            missing = [f"{entry}: missing {path}" for entry, paths in RELEASE_FILES.items()
                       for path in paths if not (ROOT / path).is_file()]
            if missing:
                raise ValueError("\n".join(missing))
        language = current_language()
        print(invoke("tools/test-suite.py", "--scope", "docs", language=language), end="")
        sample = ROOT / WAVE_SAMPLE
        before = sample.read_bytes()
        preview = invoke(f"{WAVE_SCRIPTS}/wrap_attack_wave_counts.py", WAVE_SAMPLE, language=language)
        if any(tr(line, p0=1) not in preview
               for line in ("Target quantity parameters: {p0}", "Pending: {p0}")):
            raise ValueError(f"Unexpected attack-wave preview\n{preview}")
        if sample.read_bytes() != before:
            raise ValueError(f"Preview modified {WAVE_SAMPLE}.")
        print(preview, end="")
        if args.release:
            check_release_commands(language)
            print(tr("Harness2 and effective command-card release checks passed."))
    except (OSError, ValueError, KeyError, IndexError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run_cli(main))
