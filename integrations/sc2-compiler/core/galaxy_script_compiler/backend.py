"""Choose and commit one complete layout per translation unit."""
from __future__ import annotations

from . import bytecode
from .compiler import _Compilation


# Switched only after the independent stream and operand audits.
_MAP_RECORDS = True

# Eligibility comes from reductions. Broad reasons such as local_store,
# comparison_type and unknown_statement are deliberately excluded.
_CONTROL_GAPS = frozenset({
    "possible_shared_return", "prefixed_transfer", "empty_or_terminating_body",
    "jump_threading", "nested_exit_target", "unresolved_loop_target",
    "unresolved_arm_tails", "adjacent_loop_exit", "nested_shared_tail",
    "break_successor", "unknown_join", "nested_arm_join", "else_return_target",
    "break_step_layout", "nested_action_tail", "return_target", "nested_return_target",
    "adjacent_step", "shared_test_target", "shared_loop_body", "label_at_shared_arm",
    "loop_predecessor", "statement_boundary", "unknown_loop_suffix",
    "constant_loop_exit", "loop_transfer", "condition_encoding",
    "store_before_branch", "possible_return_fold", "nested_shared_breakpoint",
    "empty_short_circuit_statement", "short_circuit_layout",
})
_VALUE_GAPS = frozenset({"word_copy", "word_return", "unit_ordering"})


def compile_unit(config, filename, source):
    capture = None
    # A document host supplies both a physical library graph and an include
    # resolver. A detached script can have advisory (unbound) prototypes.
    document = (config.official is not None and config.include_resolver is not None
                and not config.standalone_script and config.load_builtin_natives)
    # Cheap prefilter only. Eligibility is decided by the actual reductions.
    strict_script = (config.strict_includes and config.allow_unknown_externs is False
                     and config.load_builtin_natives and not document
                     and any(token in source for token in ("if", "for", "while", "do", "include",
                                                           "struct", "[", "<", ">")))
    control = (not document and config.load_builtin_natives
               and any(token in source for token in ("include", "if", "for", "while")))
    if config.layout_backend == "records" or (config.layout_backend == "auto"
                                             and (_MAP_RECORDS and document or strict_script or control)):
        from .record_emit import RecordCapture
        capture = RecordCapture()
    return _Compilation(config, capture=capture).compile(filename, source)


def _conflict(report, definitions, previous):
    # Definition identity includes physical order. Same-named private
    # definitions cannot be associated using the spelling alone.
    if len(previous) != len(definitions):
        return "definition_count"
    for old, new in zip(previous, definitions):
        if any(old[k] != new[k] for k in ("function", "file", "line", "column")):
            return "definition_identity"
    if (report.bytes is None or report.last_instruction_offset is None
            or not 4 <= report.last_instruction_offset < report.bytes
            or report.last_instruction_offset >= bytecode.IMAGE_LIMIT and not report.error):
        return "invalid_image"
    if report.error is None and any(p.index is None for p in report.references):
        return "unresolved_patch"
    return None


def _interrupted(result, info, gaps):
    """No serialization or jump claim survives interruption of the selected path."""
    info["gaps"] = list(gaps)
    result.coverage.update(jump_offset_bounds=False, bytecode_size_limit_8mb=False, link_analysis=False)
    result.stats.pop("bytecode", None)
    result.stats.update(jump_sites=[], jump_offsets_checked=0, function_layouts=[],
                        unmeasured_functions=[], unmeasured_global_initializers=[])


def _repair_sites(compilation, capture, report, stream):
    """Additional live K4s are repair hints. AA0FC0 stops at the first one."""
    files = {domain: file for file, domain in capture.domains.items()}
    seen = set()
    sites = []
    i = report.error_record
    while i:
        if stream.kind[i] == 4:
            key = stream.arg[i]
            if key not in report.functions and key not in seen:
                name, domain = key
                symbol = (compilation.symbols.public.get(name) if domain == -1 else
                          compilation.symbols.private.get((files.get(domain), name)))
                if not symbol or symbol.has_body or not stream.source[i]:
                    return []
                file, line, column = stream.source[i]
                sites.append(dict(name=name, file=file, line=line, column=column, static=symbol.is_static,
                                  declaration_file=symbol.defined_file, declaration_line=symbol.defined_line))
                seen.add(key)
        i = stream.next[i]
    return sites


def _diagnose(compilation, result, report, sites):
    code = report.error
    loc = report.error_source or (result.file, 1, 1)
    if code == "e_undefFunction":
        result.dependencies["undefined_functions"] = sites
        first = sites[0]
        compilation._add_diag(code, *loc,
                              detail=f"{first['name']} (declared at {first['declaration_file']}:{first['declaration_line']})",
                              description="missing_static_function_body" if first["static"] else None)
    elif code == "e_jumpOutOfBounds":
        edge = report.jumps[-1]
        compilation._add_diag(code, *(edge["keyword_source"] or loc),
                              detail=f"{edge['keyword']} offset {edge['offset']:+d} bytes (allowed -32768..32767)")
    elif code == "e_scriptTooLarge":
        compilation._add_diag(code, *loc, detail=f"final instruction offset {report.last_instruction_offset} "
                                                f"bytes (must be below {bytecode.IMAGE_LIMIT})")
    elif code:
        return "unsupported_record_error"
    return None


def finish_unit(compilation, capture, result, *, frontend_ok):
    """Use only complete document inputs. Explicit records mode is a probe."""
    if not frontend_ok:
        capture.cancel()
        return
    from .record_layout import measure_unit
    stats = result.stats
    probe = compilation._layout_backend == "records"
    document = (compilation.official is not None and compilation.include_resolver is not None
                and not compilation.standalone_script)
    if not probe and (not result.dependencies["complete"] or result.dependencies["inferred_externs"]
                      or not result.coverage["input_integrity"]
                      or not result.dependencies.get("official_libraries", {}).get("lock_matches", True)):
        capture.cancel()
        return
    # Multiple transfers can thread through a shared label. Even a complete
    # local summary loses the identity required by AA27ED and AA3546.
    # Two overflows can invalidate the local first-error order even when
    # the complete record chain is available. Do not absorb any unrelated
    # missing operand or interrupted request into this exception.
    competing_only = all(
        fn["reason"] == "nested_exit_overflows"
        and all(b["reason"] == fn["reason"] for b in fn["blockers"])
        for fn in stats["unmeasured_functions"]
    )
    chain = (capture.needs_control_chain and competing_only
             and not stats["unmeasured_global_initializers"] and not stats["uncertain_links"]
             and not compilation._uncertain_selection
             and all(w.code == "e_unreachableCode" for w in result.warnings))
    if chain and not probe:
        selection = "control_chain"
    elif not probe and (stats["uncertain_links"] or not (document and result.dependencies["loaded_includes"])):
        if not (compilation.strict_includes and compilation.allow_unknown_externs is False or document):
            capture.cancel()
            return
        reasons = {f["reason"] for f in stats["unmeasured_functions"]}
        # A control-flow body can prevent the summary linker from deciding
        # A9ED25 eligibility. Replay its complete pre-optimization scan and
        # all substituted call sites together. A lone template gap or a
        # resource interruption does not itself authorize another backend.
        inline = ("inline_eligibility" in reasons and bool(reasons & _CONTROL_GAPS)
                  and compilation._references.uncertain_reasons <= _CONTROL_GAPS)
        if inline:
            reasons.remove("inline_eligibility")
        if (not reasons or not reasons <= (_CONTROL_GAPS | _VALUE_GAPS) or stats["unmeasured_global_initializers"]
                or (stats["uncertain_links"] and not inline) or result.errors
                or any(w.code != "e_unreachableCode" for w in result.warnings)
                or any(b["reason"] != "empty_short_circuit_statement"
                       for f in stats["unmeasured_functions"] if f["reason"] == "empty_short_circuit_statement"
                       for b in f["blockers"])):
            capture.cancel()
            return
        selection = "scalar_and_control" if reasons & _VALUE_GAPS else "control_flow"
        if inline:
            selection = "control_flow_inline"
    else:
        selection = "document_with_includes"
    stream = capture.finish(compilation, frontend_ok=frontend_ok)
    info = dict(name="layout" if probe else "records",
                selection="comparison" if probe else selection,
                captured=capture.captured, records=len(stream.kind) - 1)
    stats["backend"] = info
    report = measure_unit(stream)
    definitions = report.function_layouts()
    gaps = report.gaps
    if not gaps:
        problem = _conflict(report, definitions, stats["function_layouts"])
        if problem:
            gaps = (dict(reason=problem, source=report.error_source),)
    if probe:
        info["candidate"] = dict(bytes=report.bytes, last_instruction_offset=report.last_instruction_offset,
                                 functions=len(definitions), jumps=len(report.jumps), gaps=list(gaps),
                                 references=len(report.references), error=report.error, error_source=report.error_source)
        return
    if gaps:
        _interrupted(result, info, gaps)
        return
    sites = []
    if report.error == "e_undefFunction":
        sites = _repair_sites(compilation, capture, report, stream)
        if not sites:
            _interrupted(result, info, [dict(reason="unmatched_function_reference", source=report.error_source)])
            return
    old_errors = list(result.errors)
    if old_errors:
        # For a control chain, provisional offsets (including competing K4
        # and K7 failures) must yield to the complete physical patch order.
        # Other error transitions still indicate a model conflict.
        old_code = old_errors[0].code
        reordered = (chain and
                     (old_code == "e_jumpOutOfBounds" or
                      old_code == "e_undefFunction" and report.error == "e_jumpOutOfBounds"))
        if report.error != old_code and not reordered:
            _interrupted(result, info, [dict(reason="conflicting_verdict", source=report.error_source)])
            return
        if report.error == old_code == "e_undefFunction":
            old = result.dependencies["undefined_functions"][0]
            if any(sites[0][k] != old[k] for k in ("name", "declaration_file")):
                _interrupted(result, info, [dict(reason="conflicting_reference", source=report.error_source)])
                return
        result.errors.clear()
    problem = _diagnose(compilation, result, report, sites)
    if problem:
        result.errors[:] = old_errors
        _interrupted(result, info, [dict(reason=problem, source=report.error_source)])
        return
    info.update(global_bytes=report.global_bytes, references=len(report.references))
    for index, (row, (key, pc)) in enumerate(zip(definitions, report.functions.items())):
        row.update(pc=pc, domain=key[1], definition_index=index, ordinal=report.ordinals[key])
    linked = report.error not in ("e_undefFunction", "e_jumpOutOfBounds")
    # As in _Compilation._result, coverage records whether missing bodies
    # were checked. A confirmed missing body is an error, not a coverage gap.
    result.coverage.update(link_analysis=True, referenced_functions_defined=True,
                           jump_offset_bounds=linked, bytecode_size_limit_8mb=linked)
    stats.update(jump_sites=report.jump_sites(stream), jump_offsets_checked=len(report.jumps),
                 function_layouts=definitions, unmeasured_functions=[], unmeasured_global_initializers=[],
                 uncertain_links=0, uncertain_link_sites=[])
    stats.pop("bytecode", None)
    if linked:
        stats["bytecode"] = dict(bytes=report.bytes, last_instruction_offset=report.last_instruction_offset,
                                 limit_bytes=bytecode.IMAGE_LIMIT)
