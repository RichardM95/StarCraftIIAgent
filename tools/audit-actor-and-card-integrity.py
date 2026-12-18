#!/usr/bin/env python3
"""Audit command card layouts for high-confidence slot collisions."""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from sc2_paths import find_project_mods
from sc2_components import map_without_local_gamedata, component_path, parse_xml, verify_archives, component_session

from sc2_i18n import UIArgumentParser, tr, run_cli

REPO_ROOT = Path(__file__).resolve().parent.parent

# Mutually exclusive pairs or state toggles allowed to share the same slot
KNOWN_TOGGLE_FACES = {
    ("EnableBuildingAttack", "DisableBuildingAttack"),
    ("GhostHoldFire", "GhostWeaponsFree"),
    ("BiomassPassive", "BiomassPassiveEmpty"),
    ("BiomassPassiveEnergy", "BiomassPassiveEmpty"),
    ("MorphBackToGateway", "MorphBackToGateway"),
    ("Cancel", "Cancel"),
    ("Attack", "AcquireMove"),
    ("Attack", "AttackBuilding"),
}


def is_intentional_overlap(
    buttons: list[ET.Element],
    command_requirements: dict[tuple[str, str], str],
    show_nodes: dict[str, str],
) -> bool:
    """Recognize only slot sharing with an explicit SC2 state distinction."""
    # A producer may share the cancel slot between its construction,
    # training queue, and in-progress morph. These commands are exposed in
    # different states, even when all three are declared on the same card.
    if len(buttons) >= 2 and all(
        button.get("Type") == "AbilCmd"
        and (
            (button.get("Face") == "CancelBuilding" and button.get("AbilCmd") == "BuildInProgress,Cancel")
            or (button.get("Face") == "Cancel" and (
                button.get("AbilCmd", "").endswith(",CancelLast")
                or button.get("AbilCmd", "").endswith(",Cancel")
            ))
        )
        for button in buttons
    ) and any(button.get("Face") == "CancelBuilding" for button in buttons):
        return True
    if len(buttons) != 2:
        return False
    first, second = buttons
    faces = {first.get("Face", ""), second.get("Face", "")}
    commands = [button.get("AbilCmd", "") for button in buttons]

    if faces == {"Cancel", "CancelBuilding"}:
        return any(cmd.startswith("BuildInProgress,Cancel") for cmd in commands) and any(
            cmd.endswith(",CancelLast")
            or cmd in {"StructureCancelI,Execute", "MorphBackToGatewayI,Cancel"}
            for cmd in commands
        )
    if first.get("Face") == second.get("Face") and {first.get("Type"), second.get("Type")} == {
        "AbilCmd", "Passive"
    }:
        return True
    if all("," in cmd for cmd in commands):
        first_ability, first_command = commands[0].split(",", 1)
        second_ability, second_command = commands[1].split(",", 1)
        if first_ability == second_ability and {first_command, second_command} == {"On", "Off"}:
            return True
        if first.get("Face") == second.get("Face") and first_ability == second_ability:
            if {first_command, second_command} == {"Rally1", "Rally2"}:
                return True
        first_req = command_requirements.get((first_ability, first_command), "")
        second_req = command_requirements.get((second_ability, second_command), "")
        first_show = show_nodes.get(first_req, "")
        second_show = show_nodes.get(second_req, "")
        if first_show and second_show and (
            first_show == "Not" + second_show or second_show == "Not" + first_show
        ):
            return True
    return False


def find_local_mods(explicit: str | None = None) -> list[Path]:
    return find_project_mods(REPO_ROOT, explicit)


@component_session
def read_effective_cards(component, args):
    from sc2_command_cards import audit_component

    target = audit_component(component, args.unit, args.mods_dir, basic=args.basic_policy)
    verify_archives()
    return target


def cleared_slots(target):
    """Surface local cleared slots separately from runtime overlap analysis."""
    for unit in target["units"]:
        for button in unit["buttons"]:
            sources = button.get("sources", {})
            if button.get("face") or button.get("type") != "Undefined":
                continue
            if not all(sources.get(key, {}).get("root") == target["component"]
                       for key in ("Face", "Type")):
                continue
            yield dict(unit=unit["unit"], card_index=button["card_index"],
                       button_index=button["button_index"], reason="cleared_undefined",
                       file=sources["Face"].get("file"))


def report_effective_cards(args, requests):
    from sc2_command_cards import SC2Error, compare_cards

    report = {"schema": 1, "mode": "effective", "targets": [], "baseline": None, "changes": [], "errors": []}
    batch = len(requests) > 1
    missing_single_target = False
    for requested in requests:
        components = []
        try:
            components = find_local_mods(requested)
            if not components and not batch:
                report["errors"].append("No SC2 component found to audit.")
                missing_single_target = True
                continue
            if not components:
                raise ValueError(f"SC2 component not found: {requested}")
            report["targets"].extend(read_effective_cards(component, args) for component in components)
        except (ValueError, OSError, ET.ParseError, SC2Error) as exc:
            error = exc.as_dict() if isinstance(exc, SC2Error) else str(exc)
            if batch:
                report["targets"].append({"component": str(components[0]) if components else requested,
                                          "error": error, "units": [], "dependency_problems": [],
                                          "dependencies_complete": False})
            else:
                report["errors"].append(error)
    if args.baseline and report["targets"] and not report["errors"]:
        try:
            baseline = find_local_mods(args.baseline)
            if not baseline:
                raise ValueError(f"Baseline component not found: {args.baseline}")
            report["baseline"] = read_effective_cards(baseline[0], args)
            report["changes"] = compare_cards(report["baseline"], report["targets"][0])
        except (ValueError, OSError, ET.ParseError, SC2Error) as exc:
            report["errors"].append(exc.as_dict() if isinstance(exc, SC2Error) else str(exc))

    targets = report["targets"]
    for target in targets:
        target["invalid_slots"] = list(cleared_slots(target))
    unit_errors = [unit for target in targets for unit in target["units"]
                   if not unit["found"] or unit.get("error")]
    collisions = [collision for target in targets for unit in target["units"] for collision in unit["collisions"]]
    if args.json:
        print(json.dumps(report, ensure_ascii=True))
    else:
        for target in targets:
            print(tr('Target: {p0}', p0=target["component"]))
            if target.get("error"):
                print(json.dumps(target["error"], ensure_ascii=True))
            if batch:
                print(json.dumps({key: target[key] for key in
                                 ("dependencies_complete", "declared_dependencies", "layers") if key in target},
                                 ensure_ascii=True))
            for problem in target["dependency_problems"]:
                print(problem)
            for slot in target["invalid_slots"]:
                print(json.dumps(slot, ensure_ascii=True))
            for unit in target["units"]:
                print(unit["unit"])
                if "basic_commands" in unit:
                    print(json.dumps(unit["basic_commands"], ensure_ascii=True))
                if not unit["found"] or unit.get("error"):
                    print(unit.get("error") or "Catalog unit not found")
                for button in unit["buttons"]:
                    print(json.dumps(button, ensure_ascii=True))
                for collision in unit["collisions"]:
                    if args.show_warnings or args.strict or collision["status"] == "confirmed_conflict":
                        print(json.dumps(collision, ensure_ascii=True))
        for item in [*report["changes"], *report["errors"]]:
            print(json.dumps(item, ensure_ascii=True))
    if missing_single_target:
        return 2
    if report["errors"] or any(target.get("error") or target["invalid_slots"] for target in targets) or unit_errors or any(
            c["status"] == "confirmed_conflict" for c in collisions):
        return 1
    if args.strict and (any(c["status"] == "needs_runtime" for c in collisions)
                        or (batch and any(not t["dependencies_complete"] for t in targets))):
        return 1
    return 0


def check_card_entries(layout: ET.Element, location: str) -> list[str]:
    if not layout.attrib and not len(layout) and not (layout.text or "").strip():
        return [f"{location}: empty CardLayouts; check later page indices before deleting this page."]
    errors = []
    for ordinal, button in enumerate(layout.findall("LayoutButtons"), 1):
        if button.get("removed") == "1":
            continue
        fields = dict(button.attrib)
        for child in button:
            if set(child.attrib) == {"value"} and not len(child):
                fields[child.tag] = child.get("value")
        label = f"{location}/LayoutButtons (entry {ordinal}, index={button.get('index', 'implicit')})"
        if fields.get("Face") == "" and fields.get("Type") == "Undefined":
            errors.append(f'{label}: cleared Undefined button; verify its origin and use index with removed="1" for an inherited button.')
        elif (fields and set(fields) <= {"Row", "Column"} and not (button.text or "").strip()
              and all(child.tag in fields and set(child.attrib) == {"value"} and not len(child)
                      for child in button)):
            errors.append(f"{label}: coordinate-only button; supply the inherited button index to move it or remove the empty addition.")
    return errors


def check_command_card_layouts(game_data_dir: Path) -> tuple[list[str], list[str]]:
    game_data_dir = component_path(game_data_dir)
    errors: list[str] = []
    warnings: list[str] = []
    unit_xml = game_data_dir / "UnitData.xml"
    if not unit_xml.is_file():
        # Fall back to checking GameData.xml if UnitData.xml is absent
        unit_xml = game_data_dir / "GameData.xml"
        if not unit_xml.is_file():
            return errors, warnings

    try:
        tree = parse_xml(unit_xml)
        root = tree.getroot()
    except Exception as e:
        errors.append(f"Failed to parse {unit_xml.name}: {e}")
        return errors, warnings

    command_requirements: dict[tuple[str, str], str] = {}
    morph_faces: dict[tuple[str, str], str] = {}
    abil_xml = game_data_dir / "AbilData.xml"
    if abil_xml.is_file():
        try:
            for ability in parse_xml(abil_xml).getroot():
                ability_id = ability.get("id", "")
                if ability.tag == "CAbilMorph":
                    for command in ability.findall("CmdButtonArray"):
                        morph_faces[ability_id, command.get("index", "")] = command.get("DefaultButtonFace", "")
                for info in ability.findall("InfoArray"):
                    button = info.find("Button")
                    if button is not None and button.get("Requirements"):
                        command_requirements[(ability_id, info.get("index", ""))] = button.get(
                            "Requirements", ""
                        )
        except ET.ParseError as exc:
            errors.append(f"Failed to parse {abil_xml.name}: {exc}")
            return errors, warnings

    show_nodes: dict[str, str] = {}
    req_xml = game_data_dir / "RequirementData.xml"
    if req_xml.is_file():
        try:
            for requirement in parse_xml(req_xml).getroot().findall("CRequirement"):
                show = requirement.find("NodeArray[@index='Show']")
                if show is not None:
                    show_nodes[requirement.get("id", "")] = show.get("Link", "")
        except ET.ParseError as exc:
            errors.append(f"Failed to parse {req_xml.name}: {exc}")
            return errors, warnings

    for unit in root.findall("CUnit"):
        unit_id = unit.attrib.get("id", "")
        if not unit_id:
            continue

        weapons = unit.findall("WeaponArray")
        for ordinal, layout in enumerate(unit.findall("CardLayouts"), 1):
            layout_idx = layout.attrib.get("index", "0")
            card_id = layout.attrib.get("CardId", "")
            location = f"{unit_xml}: {unit_id}/CardLayouts (entry {ordinal}, index={layout.get('index', 'implicit')}, CardId={card_id!r})"
            errors.extend(check_card_entries(layout, location))
            if layout_idx != "0" and not card_id:
                continue
            layout_label = card_id or layout_idx

            for btn in layout.findall("LayoutButtons"):
                if btn.attrib.get("removed") == "1":
                    continue
                btn_idx = btn.attrib.get("index", "")
                face = btn.attrib.get("Face", "")
                btn_type = btn.attrib.get("Type", "")

                # Button indices are local to each card and do not determine its on-screen slot.
                position = (btn.get("Row", "0"), btn.get("Column"))
                if layout_idx == "0" and btn_idx == "4" and position == ("0", "4") and btn_type == "Passive" and weapons:
                    errors.append(
                        f"Unit '{unit_id}' has standard Attack slot index='4' replaced by passive button '{face}'."
                    )

            # Check for non-toggle button slot collisions
            slots: dict[tuple[str, str], list[ET.Element]] = {}
            for btn in layout.findall("LayoutButtons"):
                if btn.attrib.get("removed") == "1":
                    continue
                row = btn.attrib.get("Row", "")
                col = btn.attrib.get("Column", "")
                face = btn.attrib.get("Face", "")
                if row and col and face:
                    slots.setdefault((row, col), []).append(btn)

            for (r, c), buttons in slots.items():
                if len(buttons) > 1:
                    faces = [button.get("Face", "") for button in buttons]
                    if (layout_idx == "0" and not card_id and (r, c) == ("2", "4")
                            and len(buttons) == 2 and "Cancel" in faces
                            and all(b.get("Type") == "AbilCmd" for b in buttons)):
                        cancel, burrow = sorted(buttons, key=lambda b: b.get("Face") != "Cancel")
                        cancel_key = tuple(cancel.get("AbilCmd", "").split(","))
                        burrow_key = tuple(burrow.get("AbilCmd", "").split(","))
                        face = burrow.get("Face")
                        if (cancel_key in morph_faces and cancel_key[1] == "Cancel"
                                and burrow_key in morph_faces and burrow_key[1] == "Execute"
                                and face in ("BurrowDown", "BurrowMove", "BurrowUp")
                                and morph_faces[burrow_key] == ("BurrowUp" if face == "BurrowUp" else "BurrowDown")):
                            continue
                    if is_intentional_overlap(buttons, command_requirements, show_nodes):
                        continue
                    is_toggle = len(faces) == 2 and (
                        (faces[0], faces[1]) in KNOWN_TOGGLE_FACES
                        or (faces[1], faces[0]) in KNOWN_TOGGLE_FACES
                    )
                    if not is_toggle:
                        warnings.append(
                            f"Unit '{unit_id}' CardLayout[{layout_label}] has colliding buttons at (Row={r}, Col={c}): {faces}"
                        )

    return errors, warnings


@component_session
def report_quick_cards(args, mods):
    if not mods:
        error = tr('ERROR: No .SC2Mod directory found to audit.')
        if args.json:
            print(json.dumps({"schema": 1, "mode": "quick", "targets": [], "audited_mods": 0,
                              "errors": [error], "warnings": []}, ensure_ascii=True))
        else:
            print(error)
            print(tr('Pass --mod-dir or correct agent-config.json (SC2_MODS_PATH is a fallback).'))
        return 2

    all_errors: list[str] = []
    all_warnings: list[str] = []
    audited_mods = 0
    skipped_maps = []
    for mod in mods:
        game_data = mod / "Base.SC2Data" / "GameData"
        if not game_data.is_dir():
            if map_without_local_gamedata(mod):
                skipped_maps.append(mod)
                continue
            all_errors.append(f"[{mod.name}] Missing Base.SC2Data/GameData directory.")
            continue
        audited_mods += 1
        errors, warnings = check_command_card_layouts(game_data)
        all_errors.extend(errors)
        all_warnings.extend(warnings)

    verify_archives()
    status = int(bool(all_errors or (args.strict and all_warnings)))
    if args.json:
        print(json.dumps({"schema": 1, "mode": "quick", "targets": [str(mod) for mod in mods],
                          "audited_mods": audited_mods, "skipped_no_local_gamedata": [str(p) for p in skipped_maps],
                          "errors": all_errors, "warnings": all_warnings},
                         ensure_ascii=True))
        return status
    print("=" * 60)
    print(tr('COMMAND CARD INTEGRITY AUDIT'))
    print("=" * 60)
    print(tr('Target: {p0}', p0=mods[0]))
    print(tr('Audited mod directories: {p0}', p0=audited_mods))
    for mod in skipped_maps:
        print(tr('[{p0}] Local Catalog audit not applicable: map has no local GameData.', p0=mod.name))
    for issue in all_errors:
        print(tr('  [INTEGRITY ERROR] {p0}', p0=issue))
    if args.show_warnings or args.strict:
        for warning in all_warnings:
            print(tr('  [COLLISION CANDIDATE] {p0}', p0=warning))
    elif all_warnings:
        print(
            tr('Collision candidates requiring dependency/requirement review: {p0} (use --show-warnings or --strict for details)', p0=len(all_warnings))
        )

    if all_errors:
        print(tr('\nAudit failed with {p0} high-confidence error(s).', p0=len(all_errors)))
    elif status:
        print(tr('\nStrict audit failed with {p0} collision candidate(s).', p0=len(all_warnings)))
    elif audited_mods:
        print(tr('No high-confidence command-card errors found.'))
    return status


def main() -> int:
    parser = UIArgumentParser(
        description="Audit command card layouts for high-confidence slot collisions."
    )
    parser.add_argument("--mod-dir", action="append",
                        help="Explicit SC2 component path. Repeat in effective mode.")
    parser.add_argument("--mode", choices=("quick", "effective"),
                        help="Choose local XML checks or effective Catalog analysis.")
    parser.add_argument("--unit", action="append", help="Inspect an effective Catalog unit ID; repeat for more units.")
    parser.add_argument("--baseline", help="Compare with an earlier SC2 component path.")
    parser.add_argument("--mods-dir", help="Resolve effective card dependencies from this Mods directory.")
    parser.add_argument("--json", action="store_true", help="Emit the selected command card audit as JSON.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat unresolved slot-collision candidates as failures.",
    )
    parser.add_argument(
        "--show-warnings",
        action="store_true",
        help="Print every slot-collision candidate instead of only the count.",
    )
    parser.add_argument("--basic-commands", action="store_true",
                        help="Review mounted abilities against main-card commands (advisory).")
    parser.add_argument("--basic-policy", type=Path,
                        help="JSON per unit with require/ignore command lists. Enables --basic-commands.")
    args = parser.parse_args()
    if args.basic_policy:
        try:
            policy = json.loads(args.basic_policy.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        if not isinstance(policy, dict) or any(
                not isinstance(rule, dict) or set(rule) - {"require", "ignore"}
                or any(not isinstance(items, list) or any(
                    not isinstance(item, str) or len(item.split(",")) != 2 or not all(item.split(","))
                    for item in items) for items in rule.values()) for rule in policy.values()):
            parser.error(tr("Expected policy format: {example}",
                            example='{"UnitID":{"require":["Ability,Command"],"ignore":[]}}'))
        args.basic_policy = policy
    elif args.basic_commands:
        args.basic_policy = {}
    effective_options = args.unit or args.baseline or args.mods_dir or args.basic_policy is not None
    if args.mode == "quick" and effective_options:
        parser.error(tr("Unit, baseline, dependency and basic command checks require effective mode."))
    mode = args.mode or ("effective" if effective_options else "quick")
    requests = args.mod_dir or [None]
    if len(requests) > 1 and (mode != "effective" or args.baseline):
        parser.error("Repeating --mod-dir requires effective mode. --baseline accepts one target.")
    if mode == "effective":
        return report_effective_cards(args, requests)
    return report_quick_cards(args, find_local_mods(requests[0]))


if __name__ == "__main__":
    sys.exit(run_cli(main))
