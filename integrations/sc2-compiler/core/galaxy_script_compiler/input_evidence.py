"""Identify the inputs actually seen by the compiler without reopening any files."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from .include_paths import galaxy_path
from .official import CATALOG_BUILD, EDITOR_SHA256

if TYPE_CHECKING:
    from .diagnostics import CheckResult


EXPECTED_SOURCES = ("generated", "saved", "file", "inline", "stdin")
LIBRARY_ISSUES = frozenset({"catalog_build_mismatch", "dependency_graph_mismatch", "catalog_hash_mismatch",
                            "missing_local_library_script",
                            "catalog_hash_unavailable", "dependency_lock_mismatch", "cached_script_unverified"})


def check_read_path(path: str | Path, roots: tuple[Path, ...] | None) -> None:
    """Constrain caller-controlled reads to pre-resolved local roots."""
    if roots is None:
        return
    candidate = Path(path)
    if os.name == "nt" and (candidate.drive.startswith("\\\\") or ":" in str(candidate)[len(candidate.drive):]):
        raise ValueError("Only local Galaxy paths are supported")
    actual = candidate.resolve()
    if not any(actual.is_relative_to(root) for root in roots):
        raise ValueError("Galaxy input outside configured read roots")


def _source(result: CheckResult) -> str:
    source = result.source
    kind = source.get("kind", "unavailable")
    if kind in ("component", "archive"):
        if not source.get("entry"):
            return "unavailable"
        return source.get("trigger_generation", {}).get("status", "saved")
    return kind


def _digest(rows) -> str:
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("ascii")).hexdigest()


def _logical_origin(row: dict):
    # A checkout or cache can move. Preserve package/member identity and
    # byte-level evidence without treating its absolute location as content.
    for key in ("map_member", "official_package", "published_package", "local_package"):
        if key in row:
            return key, row[key]
    return None


def summarize(result: CheckResult) -> dict:
    """Fingerprint the entry and the ordered first loads, including physical winners."""
    deps = result.dependencies
    source = _source(result)
    entry = deps.get("input_evidence", {})
    loaded = deps.get("loaded_includes", ())
    issues = list(entry.get("issues", ()))
    if not entry.get("raw_sha256") or not entry.get("sha256"):
        issues.append("missing_input_evidence")
    if source in ("saved_fallback", "unavailable"):
        issues.append(source)
    rows = []
    logical_rows = []
    libs = deps.get("official_libraries")
    if libs:
        if libs.get("build") != CATALOG_BUILD:
            issues.append("catalog_build_mismatch")
        if libs.get("editor_sha256") != EDITOR_SHA256:
            issues.append("dependency_graph_mismatch")
        if libs.get("lock_matches") is False:
            issues.append("dependency_lock_mismatch")
    for row in loaded:
        issues.extend(row.get("issues", ()))
        if row.get("unverified_overlays"):
            issues.append("cached_script_unverified")
        if "official_package" in row and row.get("catalog_check") != "matched":
            issues.append("catalog_hash_mismatch" if row.get("catalog_check") == "mismatch"
                          else "catalog_hash_unavailable")
        if libs:
            for kind in ("published_package", "local_package"):
                if kind in row and libs[kind + "s"][row[kind]].get("script_check") == "unavailable":
                    issues.append("cached_script_unverified")
        raw = row.get("sha256")
        text = row.get("text_sha256")
        if not raw or not text:
            issues.append("missing_input_evidence")
        rows.append((row["include"], row["resolved_path"], raw, text))
        logical_rows.append((row["include"], _logical_origin(row), raw, text))
    requirements = deps.get("input_requirements", {})
    issues.extend(requirements.get("issues", ()))
    if deps.get("unreached_scripts"):
        issues.append("script_not_loaded")
    include_digest = _digest(rows) if "missing_input_evidence" not in issues else None
    logical_digest = _digest(logical_rows) if include_digest else None
    components = deps.get("components")
    context = {}
    if components:
        context["components_sha256"] = _digest((
            components["manifest"],
            sorted((name, row["member"], row["state"], row.get("sha256"))
                   for name, row in components["reads"].items()),
        ))
    if libs and "document_info_sha256" in libs:
        context["document_info_sha256"] = libs["document_info_sha256"]
        # Locking an already selected release can change how we found it, not
        # what was mounted. Compare the effective graph independently of policy.
        def mount(package):
            meta = libs["published_packages"].get(package) or libs["local_packages"].get(package, {})
            return package, meta.get("namespace"), meta.get("version"), meta.get("sha256")

        context["mounts_sha256"] = _digest((
            libs["build"], libs["catalog_sha256"], libs["script_prefixes_high_to_low"],
            [mount(pkg) for pkg in libs["packages_low_to_high"]],
        ))
    if "compile_mode" in result.source:
        context["compile_mode"] = result.source["compile_mode"]
    products = result.source.get("trigger_generation", {}).get("library_products", ())
    if products:
        # A prior library can change without changing the last implementation.
        def product_identity(includes):
            return _digest([(row["library"], row["slot"], row["entry"], row["sha256"], row.get(includes))
                            for row in products])

        context["products_sha256"] = product_identity("includes_sha256")
        context["logical_products_sha256"] = product_identity("logical_includes_sha256")
    passes = result.source.get("compile_passes", ())
    common = (source, entry.get("raw_sha256"), entry.get("sha256"), entry.get("triggers_sha256"), context)
    physical_passes = [(p["kind"], p.get("sha256"), p.get("includes_sha256")) for p in passes]
    logical_passes = [(p["kind"], p.get("sha256"), p.get("logical_includes_sha256")) for p in passes]
    identity = (common, result.file, include_digest, physical_passes)
    logical_common = (*common[:-1], {k: v for k, v in context.items() if k != "products_sha256"})
    logical = (logical_common, result.source.get("entry"), logical_digest, logical_passes)
    return {
        "source": source,
        "raw_sha256": entry.get("raw_sha256"),
        "sha256": entry.get("sha256"),
        **({"triggers_sha256": entry["triggers_sha256"]} if "triggers_sha256" in entry else {}),
        "include_count": len(rows),
        "includes_sha256": include_digest,
        "fingerprint": _digest(identity) if include_digest else None,
        "logical_includes_sha256": logical_digest,
        "logical_fingerprint": _digest(logical) if logical_digest else None,
        **context,
        "complete": not issues,
        "issues": list(dict.fromkeys(issues)),
    }


def _path_key(value: str) -> str:
    # Lexical comparison only. A requested path is a claim, never a new read.
    return os.path.normcase(os.path.normpath(value.replace("\\", "/")))


def _script_requirements(result: CheckResult, requests: list[str], root) -> list[dict]:
    """Match exact paths before virtual names. Never infer a match from a basename."""
    winners = {}
    shadowed = {}
    virtual = {}
    mode = _source(result)
    source = result.source
    if mode in ("file", "generated", "saved", "saved_fallback"):
        winners[_path_key(result.file)] = result.file
    if mode in ("saved", "saved_fallback"):
        winners[_path_key(source["entry"])] = result.file
    elif mode == "generated":
        winners[_path_key("Triggers#" + source["entry"])] = result.file
        # A library batch may have stopped early. Only count the slots the
        # host actually compiled, including entries before the final one.
        generation = source.get("trigger_generation", {})
        for product in generation.get("library_products", ()):
            entry = product["entry"]
            path = product["source_file"]
            winners[_path_key(path)] = path
            winners[_path_key("Triggers#" + entry)] = path
    base = source.get("path", "")
    map_prefix = base + ("!" if source.get("kind") == "archive" else os.sep)
    for row in result.dependencies["loaded_includes"]:
        winner = row["resolved_path"]
        winners[_path_key(winner)] = winner
        if row.get("map_member"):
            winners[_path_key(row["map_member"])] = winner
        # Match the compiler's include deduplication key. Full Unicode casefold
        # can merge two distinct physical names, e.g. 'ss' and 'ß'.
        name = galaxy_path(row["include"]).lower()
        # A .galaxy path denotes an actual file or member, even on maps. A
        # same-named script from another mount cannot witness a local edit.
        virtual[name.removesuffix(".galaxy")] = winner
        for lower in row.get("shadowed", ()):
            path = lower["resolved_path"]
            shadowed[_path_key(path)] = winner
            if lower.get("package") == "map" and path.startswith(map_prefix):
                shadowed[_path_key(path[len(map_prefix):])] = winner
    matches = []
    for request in requests:
        path, local = _path_key(os.path.join(root, request)), _path_key(request)
        winner = winners.get(path) or winners.get(local)
        hidden = shadowed.get(path) or shadowed.get(local)
        if not winner and hidden:
            matches.append({"script": request, "status": "shadowed", "resolved_path": hidden})
            continue
        winner = winner or virtual.get(request.replace("\\", "/").lower())
        if winner:
            matches.append({"script": request, "status": "loaded", "resolved_path": winner})
        else:
            matches.append({"script": request, "status": "not_loaded"})
    return matches


def require_inputs(result: CheckResult, expected_source: str = "", required_scripts=(), *,
                   root: str | Path | None = None) -> CheckResult:
    """Apply optional caller requirements to an existing trace without changing the compiler verdict."""
    if not expected_source and not required_scripts:
        return result
    if expected_source and expected_source not in EXPECTED_SOURCES:
        raise ValueError(f"Expected source must be one of {', '.join(EXPECTED_SOURCES)}")
    if isinstance(required_scripts, (str, Path)):
        required_scripts = (required_scripts,)
    requests = list(dict.fromkeys(os.fspath(p) for p in required_scripts))
    if any(not p.strip() or "\0" in p for p in requests):
        raise ValueError("Expected a nonempty script path")
    actual = _source(result)
    matches = _script_requirements(result, requests, root or os.getcwd()) if requests else []
    issues = []
    if expected_source and actual != expected_source:
        issues.append("source_mismatch")
    for match in matches:
        if match["status"] != "loaded":
            issues.append("script_" + match["status"])
    result.dependencies["input_requirements"] = {
        "expected_source": expected_source, "actual_source": actual, "required_scripts": matches,
        "issues": list(dict.fromkeys(issues)),
    }
    result.coverage["input_requirements"] = not issues
    result.refresh_status()
    return result
