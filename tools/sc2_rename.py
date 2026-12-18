"""Scoped rename plans, source-level conservation checks and reversible publication."""
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from sc2_archive import allowed_target, scan, validate_component
from sc2_components import component_path, component_session, require_editable, verify_archives
from sc2_dependencies import build_dependency_graph
from sc2_id_refs import analyze
from sc2_migrate_catalog import digest, family, FAMILIES
from sc2_paths import load_project_config, resolve_configured_path
from sc2_publication import staged_directory, publish_component
from sc2_semantic import compare

COLUMNS = ("old_id", "new_id", "table", "dependency", "status")


def _validate(rows, *, grouped=False):
    sources, targets = set(), set()
    for row in rows:
        kind = row.get("table") or ""
        if kind not in FAMILIES:
            kind = family(kind)
        row["family"] = kind
        if kind not in FAMILIES or not all(re.fullmatch(r"[A-Za-z0-9_]+", row.get(k) or "")
                                           for k in ("old_id", "new_id")):
            raise ValueError(f"Missing/unknown catalog or invalid ID: {row}")
        if row["status"] not in {"todo", "done"}:
            raise ValueError("Expected todo or done")
        old, new = (kind + ":" + row[k] for k in ("old_id", "new_id"))
        source = row["dependency"] if grouped else None
        if (source, old) in sources or (source, new) in targets:
            raise ValueError(f"Conflicting mapping: {old} -> {new}")
        sources.add((source, old))
        targets.add((source, new))
    return rows


def mappings(path):
    text = path.read_text(encoding="utf-8-sig")
    rows = []
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        if not isinstance(data, dict) or not isinstance(data.get("id_mapping"), dict):
            raise ValueError("Expected an id_mapping object")
        for source, group in data["id_mapping"].items():
            if not isinstance(group, dict):
                raise ValueError("Invalid mapping group: " + source)
            for key, new in group.items():
                table, old = key.split(":", 1)
                rows.append(dict(table=table, old_id=old, new_id=new, dependency=source, status="done"))
    else:
        lines = (line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#"))
        reader = csv.DictReader(lines, delimiter="\t")
        if not set(COLUMNS[:3]).issubset(reader.fieldnames or []):
            raise ValueError("Expected TSV headers: table, old_id, new_id")
        for row in reader:
            if None in row:
                raise ValueError("Unexpected TSV fields")
            row.setdefault("dependency", "")
            row["status"] = row.get("status") or "todo"
            rows.append(row)
    return _validate(rows, grouped=path.suffix.lower() == ".json")


def manage(path, add, table, dependency, done):
    if not (add or done):
        return mappings(path), []
    path = allowed_target(path)
    if path.suffix.lower() != ".tsv" or not table or any(c in (dependency or "") for c in "\r\n\t"):
        raise ValueError("Expected a TSV path, --table and single-line dependency")
    if any(p.suffix.lower() in {".sc2mod", ".sc2map", ".sc2campaign"} for p in path.parents):
        raise ValueError("Keep mapping files outside game components")
    raw = path.read_bytes() if path.exists() else None
    rows = mappings(path) if raw is not None else []
    if any(set(row) - set(COLUMNS) - {"family"} for row in rows):
        raise ValueError("Custom TSV columns require manual maintenance")
    if add:
        old, _, new = add.partition("=")
        rows.append(dict(old_id=old, new_id=new, table=table, dependency=dependency or "", status="todo"))
    else:
        match = next((r for r in rows if r["old_id"] == done and r["family"] == (table if table in FAMILIES else family(table))), None)
        if not match:
            raise ValueError("Mapping not found")
        match["status"] = "done"
    _validate(rows)
    comments = [] if raw is None else [line for line in raw.decode("utf-8-sig").splitlines()
                                       if line.lstrip().startswith("#")]
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as fp:
            tmp = Path(fp.name)
            for line in comments:
                fp.write(line + "\n")
            writer = csv.DictWriter(fp, COLUMNS, delimiter="\t", extrasaction="ignore", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        if (path.read_bytes() if path.exists() else None) != raw:
            raise ValueError("Mapping changed; reload before editing")
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return rows, []


def _pairs(rows):
    return {r["family"] + ":" + r["old_id"]: r["new_id"] for r in rows}


def _identity(rows):
    return {r["family"] + ":" + r[k]: r[k] for r in rows for k in ("old_id", "new_id")}


def _verify(a, b, rows):
    report, problems = [], [*a.problems, *b.problems]
    for r in rows:
        kind, old, new = r["family"], r["old_id"], r["new_id"]
        x, y = f"{kind}:{old}", f"{kind}:{new}"
        needed = a.refs[x] + (a.refs[y] if x != y else 0)
        row = dict(old=x, new=y, dependency=r["dependency"], old_definitions=a.defs[x],
                   new_definitions=b.defs[y], missing_local_definition=not b.defs[y],
                   old_before=a.refs[x], old_remaining=b.refs[x] if x != y else 0,
                   new_before=a.refs[y], new_current=b.refs[y], expected_minimum=needed,
                   script_files_advisory=b.scripts[old])
        if not b.defs[y]:
            problems.append("verify dependency definition: " + y)
        if x != y and (b.refs[x] or b.defs[x]):
            problems.append("remaining references or definitions: " + x)
        if b.refs[y] < needed:
            problems.append(f"lost references: {y} expected >= {needed}, found {b.refs[y]}")
        report.append(row)
    return report, sorted(set(problems))


def references(before, after, mapping):
    rows = mappings(mapping)
    if not rows:
        raise ValueError("Missing mapping")
    ids = _identity(rows)
    return _verify(analyze(before, ids), analyze(after, ids), rows)


def _callers(config_root, installed, ids):
    config = load_project_config(config_root)
    maps = config.get("paths", {}).get("campaign_maps_dir")
    if not maps:
        return [], ["campaign_maps_dir unavailable"]
    root = resolve_configured_path(config_root, maps)
    if not root.is_dir():
        return [], [f"campaign_maps_dir unavailable: {root}"]
    mods = resolve_configured_path(config_root, config["paths"]["mods_dir"])
    hits, problems = [], []
    for path in sorted(root.rglob("*.SC2Map")):
        graph = build_dependency_graph(path, mods)
        if not any(Path(node["path"]).resolve() == installed for node in graph["nodes"].values()):
            if graph.get("errors") or graph.get("missing"):
                problems.append(f"{path}: unresolved map dependencies")
            continue
        if graph.get("errors") or graph.get("missing"):
            problems.append(f"{path}: incomplete dependency graph")
        result = analyze(component_path(path), ids)
        if result.hits or result.problems:
            hits.append(dict(map=str(path), references=result.hits, problems=result.problems))
            problems.append(f"{path}: cross-component references require review")
    verify_archives()
    return hits, problems


@component_session
def rename(root, target, mapping, apply=False, fingerprint=None, limit=20):
    from sc2_diagnostics import context, evidence, location
    require_editable(target)
    target = allowed_target(target).resolve()
    if not target.is_dir() or target.suffix.lower() != ".sc2mod":
        raise ValueError("Expected an editable .SC2Mod Components directory")
    if mapping.resolve().is_relative_to(target):
        raise ValueError("Keep mapping outside the component")
    info = location(root)
    if not info["ready"] or target != info["source"].resolve():
        raise ValueError("Select the configured editable source with 'where'")
    validate_component(target)
    snapshot = scan(target)
    map_hash = hashlib.sha256(mapping.read_bytes()).hexdigest()
    rows = [r for r in mappings(mapping) if r["status"] == "todo" or mapping.suffix.lower() == ".json"]
    rows = [r for r in rows if r["old_id"] != r["new_id"]]
    if not rows:
        raise ValueError("No pending renames")
    _validate(rows)  # Applying to one component requires unambiguous IDs across all groups.
    ids = _identity(rows)
    if len(ids) != 2 * len(rows):
        raise ValueError("Chained or cyclic renames must be split")
    ctx = context(target, info["installed"].parent)
    issues = list(evidence(ctx))
    for name in snapshot["entries"]:
        if Path(name).suffix.lower() in {".sc2mod", ".sc2map", ".sc2campaign"}:
            raise ValueError(f"Nested component requires separate review: {name}")
    edits = analyze(target, _pairs(rows), ctx.loader)
    original = analyze(target, ids, ctx.loader)
    issues.extend(original.problems + edits.problems)
    for row in rows:
        table, old, new = row["family"], row["old_id"], row["new_id"]
        if original.defs[f"{table}:{old}"] != 1 or (table, old) not in ctx.local_ids:
            issues.append("Expected one local definition: " + table + ":" + old)
        if (table, new) in ctx.catalog.objects or original.defs[f"{table}:{new}"] or original.refs[f"{table}:{new}"]:
            issues.append("Destination already in use: " + table + ":" + new)
    callers, risks = _callers(root, info["installed"], _pairs(rows))
    issues.extend(risks)
    changes = []
    for name, raw in edits.outputs.items():
        changes.append(dict(file=name, **compare(name, (target / name).read_bytes(), raw, limit)))
    token = digest(dict(target=str(target), source=snapshot, mapping=map_hash, dependencies=ctx.fingerprint,
                        output={name: digest(raw) for name, raw in edits.outputs.items()}))
    report = dict(applied=False, target=str(target), fingerprint=token, files=len(changes),
                  changes=changes[:limit], references=edits.hits[:limit], callers=callers[:limit],
                  truncated=max(len(changes), len(edits.hits), len(callers)) > limit)
    if any(item.get("truncated") for item in changes):
        report["truncated"] = True
    if not apply or issues:
        return [report], issues
    if token != fingerprint:
        raise ValueError("Preview missing or stale; repeat preview and supply --fingerprint")
    with staged_directory(target) as stage:
        payload = stage / target.name
        shutil.copytree(target, payload, symlinks=True)
        if scan(payload) != snapshot:
            raise ValueError("Source changed while staging")
        for name, raw in edits.outputs.items():
            (payload / name).write_bytes(raw)
        validate_component(payload)
        checks, problems = _verify(original, analyze(payload, ids), rows)
        if problems:
            return [dict(report, checks=checks)], problems
        if hashlib.sha256(mapping.read_bytes()).hexdigest() != map_hash or location(root) != info:
            raise ValueError("Mapping or selected project changed")
        if context(target, info["installed"].parent).fingerprint != ctx.fingerprint:
            raise ValueError("Dependencies changed while staging")
        _, risks = _callers(root, info["installed"], _pairs(rows))
        if risks:
            return [report], risks
        backup = publish_component(payload, target, expected=snapshot, fingerprint=scan)
    report.update(applied=True, backup=str(backup), checks=checks[:limit])
    return [report], []
