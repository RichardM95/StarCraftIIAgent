"""Predict the Build 98370 error panel without changing compiler results.

3BBD50 adds a locationless failure only if the callback queue is empty.
34AE70 and 50A600 clear previous rows on success. Neither path determines
which source edit is required. Physical locations stay on the diagnostics.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from .include_paths import galaxy_path

if TYPE_CHECKING:
    from .diagnostics import CheckResult, Diagnostic


# AA0FC0 (patcher) and AA1120 (writer) return these directly.
_RETURN_CODES = {"e_undefFunction", "e_jumpOutOfBounds", "e_scriptTooLarge"}


def _message(files: dict, key: str, index: int, d: Diagnostic) -> dict:
    from .diagnostics import ERROR_DESCRIPTIONS

    code = d.editor_code or d.code
    line = d.editor_line if d.editor_line is not None else d.line
    direct = code in _RETURN_CODES
    basis = "host_fallback" if direct else "before_recovery" if d.editor_code else "parser_callback"
    return dict(
        code=code, severity=d.severity, message=ERROR_DESCRIPTIONS.get(code, (code,))[0],
        file=None if direct else files.get(d.file, d.file),
        line=None if direct or line <= 0 else line, column=None,
        source_array=key, source_index=index, basis=basis,
    )


def project(result: CheckResult, warnings: list[Diagnostic], *, verified: bool, limit: int | None) -> dict:
    """Only publish references valid in this report, even when clipped."""
    generation = result.source.get("trigger_generation", {})
    products = generation.get("library_products", ())
    mode = result.source.get("compile_mode", "script")
    panel = dict(evidence="model", mode=mode, status="unknown", messages=[], truncated=False)
    if not result.coverage.get("parser_lalr1"):
        panel["status"] = "not_run"
        return panel
    if result.ok:
        gui = mode == "gui" and generation.get("status") == "generated" and not products
        if verified and (mode == "script" or gui):
            panel["status"] = "cleared"
        return panel

    # Library products are independent compilations. Prior warnings are
    # retained for the caller but cannot suppress the final unit's fallback.
    prior = sum(p.get("warnings", 0) for p in products[:-1])
    callbacks = []
    fallback = None
    panel["truncated"] = bool(result.stats.get("suppressed_errors"))
    for key, items, start in (("errors", result.errors, 0), ("warnings", warnings, prior)):
        for index, d in enumerate(items):
            if index < start or d.editor_reported is False:
                continue
            if d.code_id is None and not d.editor_code:
                continue
            elif d.code in _RETURN_CODES:
                if key == "errors" and fallback is None:
                    fallback = (key, index, d)
                continue
            elif d.category != "source" and not d.editor_code and not (d.code == "e_cantFindInclude" and key == "errors"):
                continue
            callbacks.append((key, index, d))

    if not fallback and not any(key == "errors" for key, _, _ in callbacks):
        return panel
    if callbacks:
        callbacks.sort(key=lambda item: item[2].editor_order if item[2].editor_order is not None else -1)
    elif fallback:
        callbacks.append(fallback)
    panel["status"] = "shown"
    # The panel names the virtual include. Keep the physical package/member
    # address on the original diagnostic, including when aliases disagree.
    files = {}
    for row in result.dependencies.get("loaded_includes", ()):
        path, name = row["resolved_path"], galaxy_path(row["include"])
        if files.setdefault(path, name) != name:
            files[path] = None
    files[result.file] = None
    for key, index, d in callbacks:
        if limit is not None and index >= limit:
            panel["truncated"] = True
        else:
            panel["messages"].append(_message(files, key, index, d))
        if d.editor_code:
            # Checker recovery can diagnose additional independent mistakes.
            # The original parser cannot shift an error token at this site.
            break
    return panel
