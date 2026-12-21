"""One validation decision. Keep uncalibrated compiler rules advisory."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .agent_bridge import root as workspace
from . import sc2_compiler_adapter as compiler

# Promote only with version-matched editor evidence and boundary fixtures.
RULES = {
    "link": ("linking", "e_undefFunction"),
    "jump": ("jump_offsets", "e_jumpOutOfBounds"),
    "capacity": ("bytecode_size", "e_scriptTooLarge"),
}
ENFORCED = frozenset({"jump", "capacity"})
# Calibration is for this editor binary and the pinned compiler only.
CALIBRATED_EDITOR = "ed6e2636af6dc4cd2dd67c1ed6f6f3d14188628749e1498693cb9f09098eee17"
PASSED = "static validation passed"
RESTRICTED = "validation incomplete"


def enforced_for(document):
    if document and document.get("editor_sha256") == CALIBRATED_EDITOR:
        return ENFORCED
    return frozenset()


def decide(result, report, source_map, enforced):
    """Use per-rule evidence, never infer coverage from a successful exit code."""
    loaded = report.get("loaded", {})
    declarations = result["static_context"]["declarations"]
    excluded = {"__agent_static_context__.galaxy", *declarations} if declarations else set()
    runtime_files = [name for name in result["files"] if name not in excluded]
    comparable = (bool(loaded) and list(loaded) == runtime_files
                  and all(result["inputs"].get(k) == v for k, v in loaded.items())
                  and report.get("dependencies_complete") is True
                  and report["coverage"].get("input_integrity") is True)
    rules = {}
    errors = {}
    for diagnostic in report.get("diagnostics", []):
        for site in (diagnostic, *diagnostic.get("additional_locations", ())):
            if site["file"] != result["static_context"]["entry"]:
                continue
            for mapping in source_map or ():
                if mapping["start"] <= site["line"] <= mapping["end"]:
                    gui = {k:v for k,v in mapping.items() if k not in ("action_offset","actions")}
                    relative = site["line"] - mapping["start"] - mapping.get("action_offset", 0)
                    for action in mapping.get("actions", ()):
                        if action["start"] <= relative <= action["end"]:
                            gui.update(action=action["node"], action_path=action["path"])
                            break
                    site["gui"] = gui
        if diagnostic["severity"] == "error":
            errors.setdefault(diagnostic["code"], []).append(diagnostic)
    for rule, (stage, code) in RULES.items():
        state = report.get("stages", {}).get(stage)
        if not comparable:
            rules[rule] = "incomplete"
        elif code in errors and state == "failed":
            rules[rule] = "failed"
        elif errors or not report.get("verified") or state not in ("passed", "not_applicable"):
            rules[rule] = "incomplete"
        else:
            rules[rule] = "passed"
    # Detached estimates cannot acquire the authority of a calibrated build.
    eligible = report.get("catalog_bound") is True
    blocking = sorted(k for k in enforced if eligible and rules[k] == "failed")
    missing = sorted(k for k in enforced if not eligible or rules[k] == "incomplete")
    original = result["status"]
    if original == PASSED:
        if blocking:
            result["status"] = "failed"
            for k in blocking:
                result["diagnostics"].extend(errors[RULES[k][1]])
        elif missing:
            result["status"] = RESTRICTED
            result["complete"] = False
    result["validation"] = dict(baseline=original, comparable=comparable, rules=rules,
                                disagreement=comparable and (original == PASSED) != report.get("ok"),
                                enforced=sorted(enforced), blocking=blocking, missing=missing,
                                restricted=result["status"] == RESTRICTED,
                                compiler=report)
    return result


def document_evidence(fingerprint, generation_context, scripts):
    """Use only physical dependency evidence checked by the caller."""
    installation = generation_context.get("installation")
    editor_hash = None
    if installation:
        try:
            with (Path(installation) / "Support64" / "SC2Editor_x64.exe").open("rb") as f:
                editor_hash = hashlib.file_digest(f, "sha256").hexdigest()
        except OSError:
            pass  # Detached analysis still works without a local editor.
    return dict(context=fingerprint, editor_sha256=editor_hash,
                libraries={k: v["sha256"] for k, v in scripts.items()})


def check_files(files, entry, source_map=None, declarations=(), *, symbols=False,
                symbol_rows=False, recover=False, context=None, resident=False):
    from .errors import SC2Error
    if entry not in files:
        raise SC2Error("galaxy_entry_missing", "entry is not in controlled file set")
    inputs = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
    if any(p not in files or not p.endswith(".galaxy") or p == entry for p in declarations):
        raise SC2Error("galaxy_static_context_invalid", "invalid compile-only declaration files")
    # The engine registry provides real native signatures. Other explicit
    # interfaces (including probe handles) belong only to the typing wrapper.
    actual = dict(files)
    extra = [p for p in declarations if p != "agent_native_supplement.galaxy"]
    if "agent_native_supplement.galaxy" in declarations:
        del actual["agent_native_supplement.galaxy"]
    checked = entry
    if extra:
        checked = "__agent_static_context__.galaxy"
        if checked in actual:
            raise SC2Error("galaxy_static_context_invalid", "reserved entry collision")
        actual[checked] = "".join("include " + json.dumps(p[:-7]) + "\n" for p in [*extra, entry])
        inputs[checked] = hashlib.sha256(actual[checked].encode()).hexdigest()
    request = {"entry": checked, "files": actual}
    if context is None and (extra or re.search(r"(?m)^\s*native\s+", files[entry])):
        request["explicit_natives"] = True
    if symbols:
        request["symbols"] = True
    if context:
        document = document_evidence(*context)
        document["hashes"] = {k: inputs[k] for k in actual}
        request["document"] = document
    report = None
    if resident and not symbols:
        import os
        from sc2_compiler_service import request as dispatch
        mode = os.environ.get('SC2_COMPILER_CACHE', 'memory')
        if mode in ('disk', 'memory'):
            reply = dispatch(dict(op='compile', request=request, disk=mode == 'disk'))
            if reply is not None:
                report = reply['report']
    if report is None:
        report = compiler.analyze(workspace, request, recover=recover)
    if report.get("status") == "unavailable":
        raise SC2Error("sc2_compiler_unavailable", "SC2Compiler unavailable", attempts=report["recovery"])
    rows = report.pop("rows", [])
    loaded = list(report["loaded"])
    if extra:
        report["loaded"] = {p: h for p,h in report["loaded"].items() if p not in [checked, *extra]}
    diagnostics = []
    deferred = {code for _,code in RULES.values()} - {"e_undefFunction"}
    for d in report["diagnostics"]:
        if d.get("detail"):
            d["message"] += ": " + d["detail"]
        if d["code"] not in deferred:
            diagnostics.append(d)
    failed = any(d["severity"] == "error" for d in diagnostics)
    result = dict(status="failed" if failed else PASSED, diagnostics=diagnostics, files=loaded,
                  complete=True, frontend={"name":compiler.DISPLAY_NAME,"revision":compiler.REVISION},
                  inputs=inputs, static_context=dict(entry=entry,declarations=list(declarations),engine_abi_verified=False),
                  editor_accepted=False, packaged_runtime_passed=False)
    if symbols:
        if symbol_rows and not source_map:
            result["symbolRowsV1"] = rows
        else:
            result["symbols"] = []
            for name, role, owner, target, file, line, column, caller, dest, dl, dc, kind in rows:
                item = dict(name=name, role=role, file=file, line=line, column=column)
                if role != "include":
                    item["bound"] = bool(target)
                    if owner:
                        item.update(owner=owner, caller=caller)
                    if target:
                        item.update(target=target, kind=kind, definition=dict(file=dest,line=dl,column=dc))
                if file == entry:
                    for mapping in source_map or ():
                        if mapping["start"] <= line <= mapping["end"]:
                            item["gui"] = mapping
                result["symbols"].append(item)
    return decide(result, report, source_map, enforced_for(request.get("document")))
