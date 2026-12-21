"""Actionable views over compiler evidence. Nothing here decides acceptance."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .diagnostics import CheckResult


_PHASES = ("input", "generation", "dependencies", "include", "frontend", "context",
           "checker_resource", "record_layout", "linking", "jump_offsets", "bytecode_size")
_LATE_ERRORS = {"e_undefFunction": "linking", "e_jumpOutOfBounds": "jump_offsets",
                "e_scriptTooLarge": "bytecode_size"}
_ACTIONS = {"input": "check_entry", "include": "resolve_include",
            "context": "check_visible_declarations", "generation": "inspect_trigger_source",
            "dependencies": "resolve_required_packages", "linking": "check_function_definition",
            "jump_offsets": "reduce_jump_distance", "bytecode_size": "reduce_bytecode_size"}


def _phase(category: str, code: str, has_parser: bool) -> str:
    if code == "host_source_too_large":
        return "input"
    if code == "e_cantFindInclude":
        return "include" if has_parser else "input"
    if code in _LATE_ERRORS:
        return _LATE_ERRORS[code]
    return {"dependency": "dependencies", "context": "context",
            "generation": "generation"}.get(category, "frontend")


def _action(phase: str, code: str) -> str:
    if code == "no_checkable_source":
        return "check_consuming_map"
    if code == "host_source_too_large":
        return "reduce_source_size"
    if code == "e_expectedReturn":
        return "check_final_statement_and_return_paths"
    if code == "script_text_discarded":
        return "check_loaded_script_lines"
    return _ACTIONS.get(phase, "inspect_diagnostic")


def _location(row: dict) -> dict:
    return {key: row[key] for key in ("file", "line", "column", "trigger_object", "xml_path",
                                      "expression", "editor_line", "argument_origin") if key in row}


def _repair_site(result: CheckResult, first: dict, origin: dict | None) -> dict:
    """Suggest a starting point without treating generated Galaxy as editable XML."""
    if first.get("argument_origin"):
        return dict(basis="trigger_parameter", **first["argument_origin"])
    if first.get("declaration"):
        return dict(basis="missing_body_declaration", **first["declaration"])
    if first.get("trigger_object"):
        site = dict(basis="trigger_object", trigger_object=first["trigger_object"])
        if first.get("xml_path"):
            site["xml_path"] = first["xml_path"]
        return site
    generated_main = (first["file"] == result.file and
                      result.source.get("trigger_generation", {}).get("status") == "generated")
    if generated_main or (origin and origin.get("generated_from")):
        return {"basis": "generated_object_unmapped"}
    if first.get("expression"):
        return dict(basis="expression", **first["expression"])
    if first["line"] <= 0:
        return {"basis": "location_unavailable"}
    return dict(basis="diagnostic", file=first["file"], line=first["line"], column=first["column"])


def _origin(row: dict) -> dict:
    return {k: row[k] for k in ("include", "from_file", "line", "column", "generated_from",
                                "map_member", "local_package", "published_package",
                                "official_package", "sha256") if k in row}


def _include_context(deps: dict) -> dict:
    """Only suggest a lead when exactly one missing include precedes an inferred use.

    Never assert which symbol a missing file or an unmounted mod would provide.
    Multiple missing imports in the same file make attribution ambiguous.
    """
    by_file = {}
    for row in deps.get("missing_includes", ()):
        if "from_file" in row:
            file = row["from_file"]
            by_file[file] = row if file not in by_file else None
    leads = {}
    if by_file:
        for symbol in deps.get("inferred_externs", ()):
            inc = by_file.get(symbol["file"])
            if inc and (inc["line"], inc["column"]) < (symbol["line"], symbol["column"]):
                leads[symbol["file"], symbol["line"], symbol["column"], symbol["name"]] = inc
    return leads


def group_diagnostics(result: CheckResult, report: dict) -> list[dict]:
    """Indexes always refer to the visible rows in this particular report."""
    if not report["errors"] and not report["warnings"]:
        return []
    leads = _include_context(result.dependencies)
    sources = {row["resolved_path"]: row for row in result.dependencies.get("loaded_includes", ())}
    groups = {}
    for array in ("errors", "warnings"):
        for index, row in enumerate(report[array]):
            code = row["code"]
            phase = _phase(row["category"], code, result.coverage.get("parser_lalr1", False))
            inc = None
            if phase == "context" and code == "unresolved_function_declaration":
                inc = leads.get((row["file"], row["line"], row["column"], row.get("detail")))
            key = (phase, array, code, row.get("reason"), row["file"] if inc else None)
            if key not in groups:
                group = dict(id=phase, severity=row["severity"], code=code, count=0,
                             action=_action(phase, code), indexes=[], first=_location(row))
                source = sources.get(row["file"])
                if source:
                    group["first"]["origin"] = _origin(source)
                if code == "script_text_discarded" or row.get("argument_origin"):
                    group["first"]["repair"] = _repair_site(result, group["first"], source)
                if row.get("reason"):
                    group["reason"] = row["reason"]
                if inc:
                    group["action"] = "resolve_include_and_recheck_declaration"
                    group["possible_related"] = {
                        "basis": "inferred_call_after_missing_include",
                        **{k: inc[k] for k in ("include", "from_file", "line", "column")},
                    }
                groups[key] = group
            groups[key]["count"] += 1
            groups[key]["indexes"].append(index)
    return sorted(groups.values(), key=lambda g: _PHASES.index(g["id"]))


_GAP_ACTIONS = {
    "prior_compile_pass": ("generation", "inspect_prior_pass"),
    "prior_library_product": ("generation", "inspect_prior_product"),
    "record_layout": ("record_layout", "inspect_record_chain"),
    "empty_host_source": ("input", "check_entry"),
    "saved_fallback": ("generation", "repair_trigger_generation"),
    "custom_ai_saved_scripts": ("generation", "verify_ai_source"),
    "mod_library_generation_unconfirmed": ("generation", "verify_generated_mod_scripts"),
    "generated_mod_dependency_unconfirmed": ("generation", "verify_generated_dependency_scripts"),
    "missing_local_library_script": ("dependencies", "restore_physical_library_script"),
    "section_names": ("generation", "verify_trigger_names"),
    "session_generated_names": ("generation", "verify_trigger_names"),
    "function_outside_context": ("generation", "check_trigger_scope"),
    "unknown_dependency_parents": ("dependencies", "restore_parent_metadata"),
    "unmounted_dependencies": ("dependencies", "resolve_required_packages"),
    "incomplete_dependencies": ("dependencies", "inspect_dependency_graph"),
    "dependency_lock_mismatch": ("dependencies", "check_dependency_lock"),
    "inferred_externs": ("context", "check_visible_declarations"),
    "link_analysis": ("linking", "inspect_unresolved_references"),
    "jump_offset_bounds": ("jump_offsets", "verify_jump_layout"),
    "unmeasured_functions": ("bytecode_size", "verify_function_layout"),
    "unmeasured_global_initializers": ("bytecode_size", "verify_global_layout"),
    "script_shadowed": ("input", "check_include_precedence"),
    "script_not_loaded": ("input", "check_include_chain"),
    "source_mismatch": ("input", "check_compile_mode"),
    "requested_generation_unavailable": ("input", "check_trigger_document"),
    "inputs_changed_between_passes": ("input", "retry_with_stable_inputs"),
}


def record_blocker(gap: dict) -> dict:
    """Separate a checker interruption from a rejection by the modeled compiler."""
    reason = gap["reason"]
    first = {"reason": reason}
    if gap.get("source"):
        file, line, column = gap["source"]
        first.update(file=file, line=line, column=column)
    if reason in ("capture_budget", "capture_resources", "record_budget", "optimizer_rewrite_budget", "expression_depth",
                  "optimizer_record_budget", "record_layout_resources"):
        phase, action = "checker_resource", "inspect_checker_budget"
    elif reason in ("input_integrity", "incomplete_input", "different_include_sequence"):
        phase, action = "input", "inspect_input_evidence"
    elif reason == "constant_recovery":
        phase, action = "record_layout", "inspect_constant_evaluation"
    else:
        phase, action = _GAP_ACTIONS["record_layout"]
    return dict(id="record_layout", stage=phase, action=action, first=first)


def blockers(result: CheckResult, gaps: list[dict], stages: dict) -> list[dict]:
    """Prioritize remediation, independently of display clipping and diagnostic order."""
    rows = {}
    has_parser = result.coverage.get("parser_lalr1", False)
    sources = ({row["resolved_path"]: row for row in result.dependencies.get("loaded_includes", ())}
               if result.errors else {})
    for d in result.errors:
        phase = _phase(d.category, d.code, has_parser)
        key = (phase, d.code)
        if key not in rows:
            first = dict(file=d.file, line=d.line, column=d.column, code=d.code)
            for attribute in ("trigger_object", "xml_path", "expression", "reason", "editor_line", "argument_origin"):
                value = getattr(d, attribute)
                if value is not None:
                    first[attribute] = value
            if d.code == "e_undefFunction" and result.dependencies.get("undefined_functions"):
                target = result.dependencies["undefined_functions"][0]
                first["declaration"] = dict(name=target["name"], file=target["declaration_file"],
                                            line=target["declaration_line"])
            source = sources.get(d.file)
            if source:
                first["origin"] = _origin(source)
            first["repair"] = _repair_site(result, first, source)
            rows[key] = dict(id=d.code, stage=phase, count=0, first=first, action=_action(phase, d.code))
        rows[key]["count"] += 1
    if result.stats.get("suppressed_errors"):
        rows["suppressed_errors"] = dict(id="suppressed_errors", stage="frontend",
                                         count=result.stats["suppressed_errors"], action="rerun_with_higher_limit")
    missing = result.dependencies.get("missing_includes")
    if has_parser and missing:
        row = rows.setdefault(("include", "e_cantFindInclude"),
                              dict(id="missing_includes", stage="include", count=len(missing),
                                   action="resolve_include"))
        row["include"] = missing[0]["include"]
    for gap in gaps:
        code = gap["id"]
        if code == "record_layout":
            rows[code] = dict(record_blocker(gap["first"]), count=gap["count"])
            continue
        if code == "inferred_externs" and any(row["stage"] == "context" for row in rows.values()):
            continue
        if code == "unmounted_dependencies" and ("dependencies", "unresolved_mod_dependency") in rows:
            continue
        if code == "host_source_too_large" and ("input", code) in rows:
            continue
        if code == "incomplete_dependencies" and (not has_parser or missing or
                any(g["id"] in ("unmounted_dependencies", "unknown_dependency_parents") for g in gaps)):
            continue
        if code in ("missing_input_evidence", "unavailable") and not has_parser and result.errors:
            continue
        phase, action = _GAP_ACTIONS.get(code, ("input", "inspect_input_evidence"))
        row = {k: gap[k] for k in ("id", "count", "first", "kind", "reasons", "first_blocker",
                                   "pass_index", "product_index", "entry") if k in gap}
        if code == "missing_local_library_script":
            required = result.source.get("trigger_generation", {}).get("missing_library_scripts")
            if required:
                script = next(iter(required))
                row.update(count=len(required), include=script, first={"local_package": required[script]})
        rows[code, gap.get("product_index"), gap.get("pass_index")] = dict(row, stage=phase, action=action)
    # An unresolved value request can prevent both linking and addressing.
    # Surface the request before those consequences, without inventing an error.
    if not any(row["action"] == "inspect_constant_evaluation" for row in rows.values()):
        for item in result.stats.get("unmeasured_functions", ()):
            if item.get("reason") != "constant_recovery":
                continue
            first = {k: item[k] for k in ("file", "line", "column", "function", "reason") if k in item}
            for site in item.get("blockers", ()):
                if site.get("reason") == "constant_recovery":
                    first.update({k: site[k] for k in ("file", "line", "column") if k in site})
                    break
            rows["constant_recovery"] = dict(id="constant_recovery", stage="record_layout",
                                             action="inspect_constant_evaluation", first=first)
            break
    # A stage can lack coverage without a per-site record, e.g. an interrupted layout.
    if not rows:
        for phase, state in stages.items():
            if state not in ("passed", "not_applicable"):
                rows[phase] = dict(id=phase, stage=phase, action="inspect_stage")
                break
    return sorted(rows.values(), key=lambda b: _PHASES.index(b["stage"]))


def backend_summary(result: CheckResult, stages: dict) -> dict:
    stats = result.stats
    details = stats.get("backend", {})
    view = {k: details[k] for k in ("selection", "captured", "records", "gaps", "references", "global_bytes")
            if k in details}
    return dict(view, name=details.get("name", "layout"), linking=stages["linking"],
                jump_offsets=stages["jump_offsets"], bytecode_size=stages["bytecode_size"],
                functions=len(stats.get("function_layouts", ())),
                jump_offsets_checked=stats.get("jump_offsets_checked", 0))


def compact_dependencies(deps: dict) -> dict:
    """Keep the first unmet declarations actionable without copying the depot index."""
    needed = deps.get("required", [])
    rows = []
    for item in needed[:30]:
        row = {key: item[key] for key in ("name", "namespace", "requested", "region", "reference",
                                          "direct", "next_step") if key in item}
        row["required_by"] = item.get("required_by", [])[:5]
        row["reason"] = item.get("reason", "")[:512]
        row["candidate_count"] = len(item.get("candidates", ()))
        rows.append(row)
    recovery = {k: v for k, v in deps.get("recovery", {}).items()
                if k in ("replay_scope", "replay_root_sha256", "dependency_lock", "searched")}
    return dict(required=rows, required_count=len(needed), recovery=recovery,
                required_truncated=len(needed) > len(rows))


def compact_script_text(records: list[dict]) -> dict:
    """Prioritize lost text even when ordinary warnings were clipped upstream."""
    discarded = 0
    lost, ordinary = [], []
    for record in records:
        if record["discarded_nonempty"]:
            discarded += 1
            target, limit = lost, 10
        else:
            target, limit = ordinary, 2
        if len(target) < limit:
            target.append({k: v for k, v in record.items() if k != "source_lines"})
    return dict(script_text_count=len(records), script_text_discarded_count=discarded,
                script_text_truncated=len(records) > len(lost) + len(ordinary), script_text=lost + ordinary)
