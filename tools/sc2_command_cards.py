"""Dependency-aware, read-only command card evidence."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import re
import sys

from sc2_components import component_path
from sc2_dependencies import build_dependency_graph, dependency_problems, resolve_dependency_root
from sc2_paths import load_project_config


INHERITANCE_WARNINGS = {"missing_catalog_parent", "catalog_class_changed", "unknown_removed_value"}
LAYOUT = re.compile(r"CardLayouts\[([^\]]+)\](?:\.LayoutButtons\[([^\]]+)\])?\.(.+)")
CATALOGS = ("Unit", "Abil", "Requirement", "RequirementNode")
REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_SOURCE = REPO_ROOT / "integrations/sc2-editor-mcp/src"
if str(CATALOG_SOURCE) not in sys.path:
    sys.path.insert(0, str(CATALOG_SOURCE))
from sc2_mcp.catalog import CatalogSession
from sc2_mcp.errors import SC2Error


def _values(fields):
    return {name: record["value"] for name, record in fields.items()}


def _position(button):
    return (button["card_id"], button["row"], button["column"])


def _identity(button):
    return (button["type"], button["command"] or button["face"], button["submenu"])


def _condition(identifier, inspect):
    if not identifier:
        return None
    requirement = inspect("Requirement", identifier)
    nodes = _values(requirement["fields"]) if requirement else {}
    return {
        "id": identifier, "resolved": _inheritance_known(requirement),
        "show": nodes.get("NodeArray[Show].Link") or nodes.get("NodeArray[Show]"),
        "use": nodes.get("NodeArray[Use].Link") or nodes.get("NodeArray[Use]"),
        "sources": {key: field["source"] for key, field in (requirement or {}).get("fields", {}).items()
                    if key.startswith(("NodeArray[Show]", "NodeArray[Use]"))},
    }


def _inheritance_known(obj):
    return bool(obj) and not any(warning["code"] == "missing_catalog_parent" for warning in obj["warnings"])


def _negated_operand(identifier, inspect):
    node = inspect("RequirementNode", identifier) if identifier else None
    if _inheritance_known(node) and node["class"] == "CRequirementNot":
        operands = [value for key, value in _values(node["fields"]).items()
                    if re.fullmatch(r"OperandArray\[\d+\](?:\.Link)?", key)]
        if len(operands) == 1:
            return operands[0]
    return None


def _native_overlap(left, right, inspect):
    """Recognize native command states only after mount and requirement checks."""
    if any(b["type"] != "AbilCmd" or b["card_index"] != "0" or b["card_id"]
           for b in (left, right)):
        return None
    abilities = [inspect("Abil", b["ability"]) for b in (left, right)]
    if any(w["code"] in INHERITANCE_WARNINGS for obj in abilities for w in obj["warnings"]):
        return "needs_runtime", "uncertain_ability_inheritance"
    signatures = {(obj["class"], b["command_index"], b["face"]): (b, obj)
                  for b, obj in zip((left, right), abilities)}
    slot = left["row"], left["column"]
    if slot == ("0", "4") and signatures.keys() == {
        ("CAbilAttack", "Execute", "Attack"), ("CAbilMove", "AcquireMove", "AcquireMove")
    }:
        return "intentional_overlap", "attack_and_acquire_move"
    if slot != ("2", "4"):
        return None
    if signatures.keys() == {
        ("CAbilQueue", "CancelLast", "Cancel"), ("CAbilBuildable", "Cancel", "CancelBuilding")
    }:
        return "intentional_overlap", "queue_and_construction_cancel"

    # An enabled progress flag is not proof that the command is visible
    # during this unit's merge. Check the transition in a running map.
    rally = signatures.get(("CAbilRally", "Rally1", "Rally"))
    merge = signatures.get(("CAbilMerge", "SelectedUnits", "AWrp"))
    if rally and merge:
        if (rally[1]["fields"].get("Flags[ShowWhileMerging]", {}).get("value") == "1"
                and merge[1]["fields"].get("CmdButtonArray[SelectedUnits].State", {}).get("value") == "Restricted"):
            return "needs_runtime", "progress_rally_during_merge"

    cast_cancel = ("CAbilEffectTarget", "Cancel", "Cancel")
    if cast_cancel in signatures and len(signatures) == 1:
        return "needs_runtime", "competing_active_cast_cancels"
    # A morph's Cancel is a progress command. Idle units use the same
    # bottom-right slot for Burrow or Unburrow. Verify the native face too.
    for face in ("BurrowDown", "BurrowMove", "BurrowUp"):
        morph = signatures.get(("CAbilMorph", "Execute", face))
        expected = "BurrowUp" if face == "BurrowUp" else "BurrowDown"
        if not morph or morph[1]["fields"].get(
                "CmdButtonArray[Execute].DefaultButtonFace", {}).get("value") != expected:
            continue
        if ("CAbilMorph", "Cancel", "Cancel") in signatures:
            return "intentional_overlap", "morph_cancel_and_burrow"
        if cast_cancel in signatures:
            return "needs_runtime", "cast_cancel_and_burrow_priority"
    return None


def _collision(left, right, inspect, complete):
    if complete and False in (left["mounted"], right["mounted"]):
        return "inactive", "ability_not_mounted"
    same_submenu = (left["type"] == right["type"] == "Submenu" and left["submenu"]
                    and left["submenu"] == right["submenu"] and left["submenu_state"] == right["submenu_state"])
    same_back = left["type"] == right["type"] == "CancelSubmenu" and left["face"] == right["face"]
    if same_submenu or same_back:
        return "intentional_overlap", "same_submenu"
    if (complete and left["mounted"] and right["mounted"] and left["ability"] == right["ability"]
            and {left["command_index"], right["command_index"]} == {"On", "Off"}):
        return "intentional_overlap", "opposite_ability_toggles"
    conditions = [[condition for condition in button["conditions"].values() if condition] for button in (left, right)]
    show_pairs = [(a["show"], b["show"]) for a in conditions[0] for b in conditions[1]
                  if a["resolved"] and b["resolved"] and a["show"] and b["show"]]
    if complete and show_pairs:
        has_nonmatching_negation = False
        for a, b in show_pairs:
            negated_a, negated_b = _negated_operand(a, inspect), _negated_operand(b, inspect)
            if negated_a == b or negated_b == a:
                return "intentional_overlap", "complementary_show_requirements"
            has_nonmatching_negation |= bool(negated_a or negated_b)
        if has_nonmatching_negation:
            return "needs_runtime", "different_show_nodes_under_negation"
    if (complete and all(button["mounted"] and button["command_declared"] for button in (left, right))
            and left["ability"] != right["ability"]
            and all(condition["resolved"] and not condition["show"] for group in conditions for condition in group)):
        if not any(conditions):
            native = _native_overlap(left, right, inspect)
            if native:
                return native
        return "confirmed_conflict", "distinct_mounted_commands_without_show_gates"
    return "needs_runtime", "insufficient_visibility_evidence"


def _button(layout, index, fields, mounted, inspect):
    values = _values(fields)
    command = values.get("AbilCmd", "")
    ability, _, cmd_index = command.partition(",")
    ability_data = inspect("Abil", ability) if ability else None
    ability_fields = ability_data["fields"] if ability_data else {}
    info = f"InfoArray[{cmd_index}]"
    cmd_button = f"CmdButtonArray[{cmd_index}]"
    requirement_fields = {
        "command": next((ability_fields[name] for name in (
            f"{info}.Button.Requirements", f"{info}.Requirements") if name in ability_fields), {}),
        "command_button": ability_fields.get(f"{cmd_button}.Requirements", {}),
    }
    conditions = {"card": _condition(values.get("Requirements"), inspect)}
    conditions.update({kind: _condition(field.get("value"), inspect)
                       for kind, field in requirement_fields.items()})
    return {
        "card_id": layout.get("CardId", ""), "card_index": layout["index"], "button_index": index,
        "row": values.get("Row"), "column": values.get("Column"), "face": values.get("Face"),
        "type": values.get("Type"), "submenu": values.get("SubmenuCardId"),
        "submenu_state": values.get("SubmenuAbilState"), "command": command,
        "ability": ability, "command_index": cmd_index, "mounted": ability in mounted if ability else None,
        "mount_source": mounted.get(ability),
        "command_declared": (_inheritance_known(ability_data) and bool(cmd_index)
                             and any(name.startswith((info + ".", cmd_button + ".")) for name in ability_fields)),
        "conditions": conditions,
        "sources": {name: record["source"] for name, record in fields.items()},
        "card_id_source": layout.get("source"),
        "command_requirement_source": (requirement_fields["command"].get("source")
                                       or requirement_fields["command_button"].get("source")),
        "command_button_requirement_source": requirement_fields["command_button"].get("source"),
    }


def basic_commands(unit, mounted, buttons, entries, inspect, policy, complete):
    """Advisory only. A declared command cannot prove runtime visibility."""
    expected = set(policy.get("require", []))
    roles = defaultdict(list)
    hidden = set()
    for ability in mounted:
        data = inspect("Abil", ability) or {}
        role = {"CAbilMove": "move", "CAbilAttack": "attack", "CAbilStop": "stop"}.get(
            data.get("class")) or {"move": "move", "attack": "attack", "stop": "stop",
                                   "burrowedStop": "stop"}.get(ability)
        if role:
            roles[role].append(ability)
        if re.search(r"Burrow.*Up$|Unburrow$|Uproot$", ability, re.I):
            expected.add(ability + ",Execute")
        for key, record in data.get("fields", {}).items():
            match = re.fullmatch(r"CmdButtonArray\[([^\]]+)\]\.Flags\[Hidden\]", key)
            if match and record["value"] in ("1", "true"):
                hidden.add(ability + "," + match[1])
    for ability in roles["move"]:
        for cmd in ("Move", "HoldPos", "Patrol"):
            expected.add(ability + "," + cmd)
        if not roles["attack"]:
            expected.add(ability + ",AcquireMove")
    for ability in roles["stop"] or (["stop"] if roles["move"] else []):
        expected.add(ability + ",Stop")
    for ability in roles["attack"]:
        expected.add(ability + ",Execute")

    required = expected.copy()
    # Inherited attack buttons can be intentionally inactive on immobile forms.
    for button in buttons:
        if button["card_index"] == "0" and button["face"] and button["ability"] in (
                "move", "attack", "stop", "burrowedStop") and not button["mounted"]:
            expected.add(button["command"])
    gaps = []
    previous = -1
    for i in sorted(int(idx) for page, idx in entries if page == "0" and idx.isdecimal()):
        if i > previous + 1:
            gaps.append([previous + 1, i - 1])
        previous = i
    checks = []
    for command in sorted(expected):
        ability = command.partition(",")[0]
        matches = [b for b in buttons if b["command"] == command and b["card_index"] == "0"]
        visible = []
        for b in matches:
            fields = _values(entries[("0", b["button_index"])])
            if (b["face"] and b["type"] in ("AbilCmd", "AbilCmdSlot")
                    and fields.get("Hidden") not in ("1", "true")
                    and fields.get("Flags[Hidden]") not in ("1", "true") and command not in hidden):
                visible.append(b)
        gates = sorted({c["id"] for b in visible for c in b["conditions"].values() if c})
        if command in policy.get("ignore", []):
            status = "exception"
        elif command not in required:
            status = "unmounted_button"
        elif ability not in mounted:
            status = "missing_ability"
        elif not matches:
            status = "missing_main_button"
        elif not visible:
            status = "hidden_or_inactive"
        elif gates and all(any(b["conditions"].values()) for b in visible):
            status = "check_locked_and_unlocked"
        else:
            status = "present"
        checks.append({"command": command, "status": status, "requirements": gates,
                       "mount_source": mounted.get(ability),
                       "indices": [b["button_index"] for b in matches]})
    # Custom return abilities may have arbitrary names. Do not guess their target.
    returns = []
    for form, pattern in (("Burrowed", r"Burrow.*Up|Unburrow"), ("Rooted", "Uproot")):
        if unit.endswith(form) and not any(re.search(pattern, c, re.I) for c in expected):
            returns.append(form)
    return {"advisory": True, "complete_inheritance": complete, "checks": checks,
            "main_index_gaps": gaps, "review_return_for": returns}


def audit_component(target, units, mods_dir=None, *, basic=None):
    config = load_project_config(REPO_ROOT)
    if mods_dir:
        mods = resolve_dependency_root(REPO_ROOT, target, config, mods_dir)
    else:
        try:
            mods = resolve_dependency_root(REPO_ROOT, target, config)
        except ValueError:
            mods = target.parent
    graph = build_dependency_graph(target, mods)
    roots = [component_path(Path(graph["nodes"][key]["path"])).resolve() for key in graph["traversal_order"]]
    problems = dependency_problems(graph)
    complete = not problems and graph["loading_order"]["status"] == "confirmed"
    declarations = [{"reference": edge["raw"], "kind": edge["kind"],
                     "resolved_component": graph["nodes"].get(edge.get("target"), {}).get("path")}
                    for edge in graph["edges"]
                    if edge["source"] == graph["primary"] and edge["relation"] == "declared"]
    session = CatalogSession(roots, catalogs=CATALOGS)
    ids = {catalog: set(session.object_ids(catalog)) for catalog in CATALOGS}

    @lru_cache(maxsize=512)
    def inspect(catalog, identifier):
        return session.inspect(catalog, identifier) if identifier in ids[catalog] else None

    unit_reports = []
    for unit in units or session.object_ids("Unit", root=component_path(target).resolve()):
        if unit not in ids["Unit"]:
            unit_reports.append({"unit": unit, "found": False, "buttons": [], "collisions": []})
            continue
        try:
            obj = inspect("Unit", unit)
            layouts, entries = {}, defaultdict(dict)
            mounted = {record["value"]: record["source"] for key, record in obj["fields"].items()
                       if re.fullmatch(r"AbilArray\[[^\]]+\]\.Link", key)}
            for key, record in obj["fields"].items():
                match = LAYOUT.fullmatch(key)
                if not match:
                    continue
                page, index, field = match.groups()
                layout = layouts.setdefault(page, {"index": page})
                if index is not None:
                    entries[(page, index)][field] = record
                elif field == "CardId":
                    layout.update(CardId=record["value"], source=record["source"])
            buttons = [_button(layouts[page], index, fields, mounted, inspect)
                       for (page, index), fields in entries.items()]
            if basic is not None:
                advice = basic_commands(unit, mounted, buttons, entries, inspect, basic.get(unit, {}),
                                        complete and _inheritance_known(obj))
                advice["removed_buttons"] = [r for r in obj["removed"]
                                             if r["path"].startswith("CardLayouts[0].LayoutButtons[")]
        except SC2Error as exc:
            unit_reports.append({"unit": unit, "found": True, "error": exc.as_dict(), "buttons": [], "collisions": []})
            continue
        slots = defaultdict(list)
        for button in buttons:
            if button["face"] and None not in (button["row"], button["column"]):
                slots[(button["card_index"], *_position(button))].append(button)
        unresolved = [warning for warning in obj["warnings"] if warning["code"] in INHERITANCE_WARNINGS]
        collisions = []
        for occupants in slots.values():
            for left, right in combinations(occupants, 2):
                status, reason = _collision(left, right, inspect, complete and not unresolved)
                collisions.append({"position": list(_position(left)), "status": status, "reason": reason,
                                   "card_index": left["card_index"], "button_indices": [
                                       left["button_index"], right["button_index"]]})
        unit_reports.append({"unit": unit, "found": True, "inheritance": obj["inheritance"],
                             "warnings": unresolved, "buttons": buttons, "collisions": collisions})
        if basic is not None:
            unit_reports[-1]["basic_commands"] = advice
    return {"component": str(target), "evidence_scope": "declared_catalog",
            "declared_dependencies": declarations,
            "dependencies_complete": complete, "dependency_problems": problems,
            "layers": [str(root) for root in roots], "units": unit_reports}


def compare_cards(before, after):
    changes = []
    current_units = {unit["unit"]: unit for unit in after["units"]}
    for previous in before["units"]:
        current = current_units.get(previous["unit"], {})
        if previous.get("error") or current.get("error"):
            continue
        available = defaultdict(list)
        for button in current.get("buttons", []):
            available[_identity(button)].append(button)
        pairs, unmatched = [], []
        for old in previous["buttons"]:
            candidates = available[_identity(old)]
            exact = next((button for button in candidates if _position(button) == _position(old)), None)
            if exact is None:
                unmatched.append(old)
            else:
                candidates.remove(exact)
                pairs.append((old, exact))
        for old in unmatched:
            candidates = available[_identity(old)]
            pairs.append((old, candidates.pop(0) if candidates else None))
        for old, new in pairs:
            kinds = ["removed"] if new is None else []
            if new is not None:
                if _position(old) != _position(new):
                    kinds.append("moved")
                if old["mounted"] and new["mounted"] is False:
                    kinds.append("unmounted")
            for kind in kinds:
                changes.append({"unit": previous["unit"], "kind": kind, "before": old, "after": new})
    return changes
