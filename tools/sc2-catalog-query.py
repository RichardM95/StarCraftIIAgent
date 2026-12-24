#!/usr/bin/env python3
"""Token-efficient lookup over the generated SC2 catalog graph."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from copy import copy
from collections import Counter, defaultdict, deque
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterable

from sc2_dependencies import build_dependency_graph, resolve_dependency_root, dependency_state, IncompleteDependenciesError, RECURSION_DISABLED, official_research_allowed
from sc2_catalog_inputs import preserve_edge_order, changed_input, index_inputs, manifest_path, read_manifest, MANIFEST_VERSION
from sc2_paths import catalog_output_dir, find_project_mods, load_project_config, resolve_configured_path, ensure_project_data
from sc2_components import component_exists, component_session
from sc2_catalog_inputs import MissingOfficialBase
from sc2_paths import project_data_dir

from sc2_i18n import UIArgumentParser, tr, child_env, run_cli


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GRAPH = ROOT / "sc2-catalog-graph-out" / "graph.json"
DEFAULT_DB = ROOT / "sc2-catalog-graph-out" / "catalog.sqlite"
BUILDER = Path(__file__).with_name("build-sc2-catalog-graph.py")
REFRESH_WAIT = 30
BUILD_TIMEOUT = 300


class RefreshRequired(Exception):
    def __init__(self, reason: str, manifest: dict | None = None):
        super().__init__(reason)
        self.manifest = manifest


def auto_context(args: argparse.Namespace) -> dict | None:
    if args.db or args.graph or args.allow_stale or getattr(args, "no_auto_rebuild", False):
        return None
    config = load_project_config(ROOT)
    project = config.get("project", {})
    if not isinstance(project, dict):
        raise ValueError("Invalid project configuration")
    if not project.get("primary_mod"):
        return None
    sources = find_project_mods(ROOT, config=config)
    if not sources:
        raise ValueError("Configured project source is missing; automatic refresh cannot select another copy")
    primary = sources[0].resolve()
    out = catalog_output_dir(ROOT, config, primary)
    standard = project_data_dir(ROOT, config, primary) / "runtime/catalog"
    return {"primary": primary, "mods_dir": resolve_dependency_root(ROOT, primary, config),
            "out": out, "origin": standard if standard != out else None, "config": config,
            "recursive": config["project"].get("resolve_dependencies_recursive", True)}


def check_refresh_scope(context: dict, manifest: dict, *, relocated=False) -> None:
    selection = manifest.get("selection")
    if (manifest["version"] not in {3, 4, 5, 6, 7, MANIFEST_VERSION} or not isinstance(selection, dict)
            or not isinstance(manifest.get("build_id"), str) or not manifest["build_id"]
            or not isinstance(selection.get("workspace_root"), str)
            or not isinstance(selection.get("primary"), str)
            or not isinstance(selection.get("mods_dir"), str)
            or not isinstance(selection.get("recursive"), bool)
            or selection.get("locale") not in {"enUS", "zhCN"}
            or (selection.get("official_cache") is not None and not isinstance(selection["official_cache"], str))
            or not isinstance(selection.get("allow_partial_official_cache", False), bool)
            or not isinstance(manifest["dependencies"].get("official_cache") or {}, dict)
            or (manifest["version"] in {6, 7, MANIFEST_VERSION} and not isinstance(selection.get("campaigns_dir"), str))):
        raise ValueError("Index selection is damaged or cannot be verified for automatic refresh")
    if relocated:
        workspace, primary = Path(selection["workspace_root"]), Path(selection["primary"])
        if (not workspace.is_absolute() or not primary.is_absolute()
                or primary.name.casefold() != context["primary"].name.casefold()
                or str(primary).casefold() != str(manifest["dependencies"].get("primary")).casefold()
                or (workspace / "agent-config.json").as_posix() not in manifest["files"]):
            raise ValueError("Cannot verify original workspace and project identity")
        return
    if (Path(selection["workspace_root"]).resolve() != ROOT.resolve()
            or Path(selection["primary"]).resolve() != context["primary"]):
        raise ValueError("Default index belongs to another workspace/project; automatic overwrite refused")


def recovery_manifest(args, context, path, *, relocated=False):
    """Verify ownership without attaching the former workspace's official database."""
    manifest = read_manifest(path)
    check_refresh_scope(context, manifest, relocated=relocated)
    check_partial_permissions(args, manifest)
    if path.is_file():
        if path.suffix == ".sqlite":
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                row = db.execute("SELECT value FROM metadata WHERE key='build_id'").fetchone()
                generation = row[0] if row else None
        else:
            generation = JsonCatalogStore(path).build_id
        if generation != manifest["build_id"]:
            raise ValueError("Index/manifest build_id mismatch; automatic refresh refused")
    if relocated:
        # Only the game locale is portable. Never pass former installation paths
        # (including custom cache or campaign overrides) to the new builder.
        return {"selection": {"locale": manifest["selection"]["locale"]}}
    return manifest


def check_partial_permissions(args: argparse.Namespace, manifest: dict) -> None:
    selection = manifest.get("selection") or {}
    if (manifest['version'] in {6, 7, MANIFEST_VERSION} and isinstance(selection, dict)
            and selection.get('official_research') is True and official_research_allowed(manifest['dependencies'])):
        return  # Only verified official uncertainty; live sources are rechecked below.
    partial_official = isinstance(selection, dict) and selection.get("allow_partial_official_cache", False)
    if partial_official:
        if (not getattr(args, "allow_partial_official_cache", False) or not getattr(args, "official_cache", None)
                or not getattr(args, "allow_incomplete_dependencies", False)):
            raise ValueError("Partial official index requires --official-cache, --allow-partial-official-cache and --allow-incomplete-dependencies; --allow-stale cannot waive this")
        if str(args.official_cache.resolve()) != selection.get("official_cache"):
            raise ValueError("Partial official cache path differs from indexed selection; rebuild required")
    if manifest["dependencies"]["status"] == "partial" and not getattr(args, "allow_incomplete_dependencies", False):
        raise ValueError("Partial dependency index requires --allow-incomplete-dependencies: " + "; ".join(manifest["dependencies"]["problems"]))


def rebuild_command(args: argparse.Namespace, context: dict, manifest: dict | None = None) -> list[str]:
    selection = (manifest or {}).get("selection") or {}
    same_install = selection.get("mods_dir") == str(context["mods_dir"])
    campaigns = getattr(args, "campaigns_dir", None) or (selection.get("campaigns_dir") if same_install else None)
    campaigns = resolve_configured_path(ROOT, str(campaigns)) if campaigns else context["mods_dir"].parent / "Campaigns"
    command = [sys.executable, str(BUILDER), "--mod-dir", str(context["primary"]),
               "--mods-dir", str(context["mods_dir"]), "--campaigns-dir", str(campaigns),
               "--locale", getattr(args, "locale", None) or selection.get("locale", "enUS"),
               "--out", str(context["out"]), "--sqlite-only", "--shared-base", '--official-research']
    cache = getattr(args, "official_cache", None)
    if cache is None and same_install and selection.get("official_cache"):
        from sc2_official import identity, managed_cache_path
        recorded = ((manifest or {}).get("dependencies", {}).get("official_cache") or {}).get("identity")
        try:
            if not managed_cache_path(selection["official_cache"]) and identity(context["mods_dir"].parent) == recorded:
                cache = selection["official_cache"]
        except (OSError, ValueError):
            pass  # Only the current installation's default cache may be discovered.
    if cache is not None:
        command.extend(("--official-cache", str(resolve_configured_path(ROOT, str(cache)))))
    for option, attribute in (("--allow-incomplete-dependencies", "allow_incomplete_dependencies"),
                              ("--allow-partial-official-cache", "allow_partial_official_cache")):
        if getattr(args, attribute, False):
            command.append(option)
    return command


def command_text(command: list[str]) -> str:
    return "& " + subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)


@contextmanager
def refresh_lock(out: Path):
    from sc2_publication import confined
    confined(out.parent, out.parent.parent)
    confined(out, out.parent)
    out.parent.mkdir(parents=True, exist_ok=True)
    lock = confined(out.with_name("." + out.name + ".sc2-refresh.lock"), out.parent)
    deadline = time.monotonic() + REFRESH_WAIT
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise ValueError(f"Timed out waiting for refresh lock: {lock}; retry or investigate the existing lock")
            time.sleep(0.1)
    try:
        yield
    finally:
        lock.rmdir()  # Only the process that created this lock removes it.


@component_session
def load_store(args: argparse.Namespace) -> CatalogStore:
    if hasattr(args, "_snapshot"):
        return args._snapshot
    from sc2_publication import staged_directory, publish_directory, PublicationRecoveryError
    try:
        context = auto_context(args)
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    if context is None:
        return read_store(args)
    manifest = None
    try:
        try:
            return read_store(args, context)
        except RefreshRequired as needed:
            manifest = needed.manifest
            print(tr('Catalog refresh required: {p0}', p0=str(needed)), file=sys.stderr)
        except (ValueError, OSError, sqlite3.Error, SystemExit):
            # A concurrent directory switch can briefly hide the SQLite/manifest
            # pair. Recheck under its refresh lock before diagnosing corruption.
            if not context["out"].with_name("." + context["out"].name + ".sc2-refresh.lock").exists():
                raise
            print(tr('Catalog refresh in progress; waiting to verify the index'), file=sys.stderr)
        with refresh_lock(context["out"]):
            if auto_context(args) != context:
                raise ValueError("Project configuration changed while waiting; rerun the query")
            try:
                return read_store(args, context)
            except RefreshRequired as needed:
                manifest = needed.manifest
            command = rebuild_command(args, context, manifest)
            ensure_project_data(context["out"].parent.parent)
            print(tr('Rebuilding query index: {p0}', p0=command_text(command)), file=sys.stderr)
            # The child publishes only inside our stage: killing it cannot interrupt
            # a switch of the real index. The parent validates and publishes last.
            with staged_directory(context["out"]) as stage:
                built = stage / "index"
                build_command = list(command)
                build_command[build_command.index("--out") + 1] = str(built)
                try:
                    result = subprocess.run(build_command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                            errors="replace", timeout=BUILD_TIMEOUT,
                                            env=child_env())
                except subprocess.TimeoutExpired as exc:
                    raise ValueError(f"Catalog build timed out after {BUILD_TIMEOUT}s; previous index preserved") from exc
                for output in (result.stdout, result.stderr):
                    if output:
                        print(output.rstrip(), file=sys.stderr)
                if result.returncode:
                    raise ValueError(f"Catalog rebuild failed (exit {result.returncode}); previous index preserved")
                if auto_context(args) != context:
                    raise ValueError("Project configuration changed during rebuild; rerun the query")
                staged_args = copy(args)
                staged_args.db, staged_args.graph = str(built / "catalog.sqlite"), None
                try:
                    checked = read_store(staged_args, context)
                    checked.close()
                except RefreshRequired as exc:
                    raise ValueError("Built index failed validation: " + str(exc)) from exc
                for artifact in built.iterdir():
                    artifact.rename(stage / artifact.name)
                built.rmdir()
                built = stage
                if context["out"].exists():
                    shutil.copytree(context["out"], built, dirs_exist_ok=True,
                                    ignore=lambda directory, names: ["catalog.sqlite", "catalog.sqlite.inputs.json"]
                                    if Path(directory) == context["out"] else [])
                publish_directory(built, context["out"], "catalog-index")
            print(tr('Catalog query index refreshed: {p0}', p0=str(context["out"])), file=sys.stderr)
            try:
                return read_store(args, context)
            except RefreshRequired as exc:
                raise ValueError("Rebuilt index still requires refresh: " + str(exc)) from exc
    except (ValueError, OSError, sqlite3.Error, SystemExit, PublicationRecoveryError) as exc:
        leftovers = sorted(context["out"].parent.glob("." + context["out"].name + ".stage-*"))
        details = "\nRetained staging directories: " + ", ".join(map(str, leftovers)) if leftovers else ""
        raise SystemExit(str(exc) + details + "\nManual rebuild: " + command_text(rebuild_command(args, context, manifest))) from exc


def label(node: dict | None, fallback: str) -> str:
    return str((node or {}).get("label") or fallback)


def compact_file(path: str) -> str:
    return path.replace("\\", "/")


def object_id_from_node_id(node_id: str) -> str:
    if node_id.startswith("object:") and ":" in node_id.removeprefix("object:"):
        return node_id.removeprefix("object:").split(":", 1)[1]
    return ""


def edge_sort_key(edge: dict) -> tuple[str, str, str, str]:
    return (
        edge.get("type", ""),
        edge.get("target", ""),
        edge.get("source", ""),
        edge.get("source_file", ""),
    )


def print_edge(edge: dict, store: "CatalogStore", direction: str) -> None:
    if direction == "out":
        other = edge["target"]
        prefix = "->"
    else:
        other = edge["source"]
        prefix = "<-"
    print(
        f"- {prefix} {edge.get('type')} `{label(store.get_node(other), other)}` "
        f"[{edge.get('source_class')}; {compact_file(edge.get('source_file', ''))}; {edge.get('evidence', '')}]"
    )


def node_family(store: "CatalogStore", node_id: str) -> str:
    return str((store.get_node(node_id) or {}).get("catalog_family") or "")


def edge_target_family(store: "CatalogStore", edge: dict) -> str:
    return node_family(store, edge.get("target", ""))


def edge_source_family(store: "CatalogStore", edge: dict) -> str:
    return node_family(store, edge.get("source", ""))


def emit_node_header(store: "CatalogStore", node_id: str) -> None:
    node = store.get_node(node_id) or {}
    print(f"# {label(node, node_id)}")
    print(tr('- id: `{p0}`', p0=node_id))
    if node.get("catalog_family"):
        print(tr('- family: `{p0}`', p0=node.get('catalog_family')))
    if node.get("source_classes"):
        print(tr('- sources: {p0}', p0=', '.join(node.get('source_classes', []))))
    definitions = node.get("definitions", [])
    if definitions:
        print(tr('- definitions:'))
        for definition in definitions[:4]:
            print(
                tr('  - {p0} `{p1}` parent `{p2}`', p0=compact_file(definition.get('file', '')), p1=definition.get('tag', ''), p2=definition.get('parent') or '')
            )
        if len(definitions) > 4:
            print(tr('  - ... {p0} more', p0=len(definitions) - 4))


def dedupe_edges(edges: Iterable[dict]) -> list[dict]:
    seen: set[tuple[str, str, str, str]] = set()
    result = []
    for edge in sorted(edges, key=edge_sort_key):
        key = (
            edge.get("source", ""),
            edge.get("target", ""),
            edge.get("type", ""),
            edge.get("source_file", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(edge)
    return result


def filter_source_class(edges: Iterable[dict], source_class: str | None) -> list[dict]:
    if not source_class:
        return list(edges)
    return [edge for edge in edges if edge.get("source_class") == source_class]


def print_group(title: str, edges: Iterable[dict], store: "CatalogStore", direction: str, limit: int) -> None:
    rows = dedupe_edges(edges)
    print(tr("\n## {title} ({count})", title=tr(title), count=len(rows)))
    if not rows:
        print(tr('- None'))
        return
    for edge in rows[:limit]:
        print_edge(edge, store, direction)
    if len(rows) > limit:
        print(tr('- ... {p0} more', p0=len(rows) - limit))


class CatalogStore:
    def stats(self) -> tuple[int, int, Counter, Counter, Counter]:
        raise NotImplementedError

    def get_node(self, node_id: str) -> dict | None:
        raise NotImplementedError

    def find_candidates(self, text: str, family: str | None = None) -> list[str]:
        raise NotImplementedError

    def find_filtered(self, text: str, family: str | None, kind: str | None,
                      source_class: str | None) -> list[str]:
        candidates = self.find_candidates(text, family)
        if kind:
            candidates = [nid for nid in candidates if (self.get_node(nid) or {}).get("kind") == kind]
        if source_class:
            candidates = [nid for nid in candidates
                          if source_class in (self.get_node(nid) or {}).get("source_classes", [])]
        return candidates

    def edges_out(self, node_id: str) -> list[dict]:
        raise NotImplementedError

    def edges_in(self, node_id: str) -> list[dict]:
        raise NotImplementedError

    def unresolved_edges(self, source_class: str, contains: str | None) -> list[dict]:
        raise NotImplementedError

    def resolve_one(self, text: str, family: str | None = None) -> str:
        if self.get_node(text):
            return text
        if ":" in text and not text.startswith(("object:", "asset:", "loc:")):
            candidate = f"object:{text}"
            if self.get_node(candidate):
                return candidate
        candidates = self.find_candidates(text, family)
        if not candidates:
            raise SystemExit(f"no graph node found for `{text}`")
        return candidates[0]


class SqliteCatalogStore(CatalogStore):
    def __init__(self, path: Path):
        self.path = path
        self.conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        from sc2_catalog_inputs import attach_official
        try:
            # Map read-only pages on demand for scattered FTS rowid lookups.
            if sys.maxsize > 2**32:
                self.conn.execute("PRAGMA main.mmap_size=2147483648")
            attach_official(self.conn, ROOT)
            self.has_family_index = bool(self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_nodes_family'").fetchone())
            self.has_grams = bool(self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='node_grams'").fetchone())
        except Exception:
            self.conn.close()
            raise

    def close(self) -> None:
        self.conn.close()

    @staticmethod
    def _node_from_row(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        return json.loads(row["data"])

    @staticmethod
    def _edge_from_row(row: sqlite3.Row) -> dict:
        return {
            "source": row["source"],
            "target": row["target"],
            "type": row["type"],
            "evidence": row["evidence"],
            "source_file": row["source_file"],
            "source_class": row["source_class"],
        }

    def stats(self) -> tuple[int, int, Counter, Counter, Counter]:
        edges = self.conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
        # One table scan instead of three independent GROUP BY sorts. Count
        # metadata combinations, retaining the first occurrence of each source.
        cursor = self.conn.cursor()
        cursor.row_factory = None
        groups = Counter(cursor.execute("SELECT source_classes, kind, catalog_family FROM nodes ORDER BY rowid"))
        kinds, families, sources = Counter(), Counter(), Counter()
        for (raw, kind, family), count in groups.items():
            kinds[kind] += count
            if kind == "catalog_object":
                families[family] += count
            for source in json.loads(raw or "[]"):
                sources[source] += count

        def ordered(counts):
            # Preserve SQLite GROUP BY tie order (NULL before text).
            return Counter(dict(sorted(counts.items(), key=lambda item: (item[0] is not None, item[0]))))

        return sum(kinds.values()), edges, ordered(kinds), ordered(families), sources

    def get_node(self, node_id: str) -> dict | None:
        row = self.conn.execute("SELECT data FROM nodes WHERE id = ?", (node_id,)).fetchone()
        return self._node_from_row(row)

    def find_candidates(self, text: str, family: str | None = None) -> list[str]:
        return self.find_filtered(text, family, None, None)

    def find_filtered(self, text: str, family: str | None, kind: str | None,
                      source_class: str | None) -> list[str]:
        query = text.lower()
        # Separate equality from substring search so SQLite can use both
        # NOCASE indexes. Keep the old insertion order for ambiguous labels.
        restriction = " AND catalog_family = :family COLLATE NOCASE" if family else ""
        # ORDER BY rowid LIMIT 1 on the OR expression makes SQLite prefer a
        # table scan. Minimize across two independent index seeks instead.
        hit = self.conn.execute(f"""
            SELECT id FROM nodes WHERE rowid = (SELECT min(r) FROM (
                SELECT rowid AS r FROM nodes WHERE id = :text COLLATE NOCASE {restriction}
                UNION ALL
                SELECT rowid AS r FROM nodes WHERE label = :text COLLATE NOCASE {restriction}
            ))""", {"text":query, "family":family}).fetchone()
        if hit:
            # An excluded exact hit must not expose less specific matches.
            if kind or source_class:
                node = self.get_node(hit["id"]) or {}
                if ((kind and node.get("kind") != kind) or
                        (source_class and source_class not in node.get("source_classes", []))):
                    return []
            return [hit["id"]]

        from sc2_catalog_inputs import candidate_grams
        grams = candidate_grams(query) if self.has_grams else None
        columns = "n.id, n.label"
        if kind:
            columns += ", n.kind"
        if source_class:
            columns += ", n.source_classes"
        params = {"pattern": f"%{query}%", "family": family.lower() if family else None,
                  "grams": grams}
        like = "(n.id LIKE :pattern OR n.label LIKE :pattern)"
        scan = f"SELECT {columns} FROM nodes n WHERE {like}"
        if family and self.has_family_index and query.isascii() and family.isascii():
            # Seek to the next distinct spelling instead of lower() on every
            # node. Keep all case variants, including mixed-case custom IDs.
            scan += """ AND n.catalog_family IN (
                WITH RECURSIVE families(f) AS (
                    SELECT min(catalog_family) FROM nodes
                    UNION ALL
                    SELECT (SELECT min(catalog_family) FROM nodes WHERE catalog_family > f)
                    FROM families WHERE f IS NOT NULL
                )
                SELECT f FROM families WHERE lower(f) = :family)"""
            # A common wildcard fragment can otherwise fetch nearly the
            # entire graph by rowid before rejecting unrelated families.
            if "%" in query or "_" in query:
                grams = None
        elif family:
            scan += " AND lower(n.catalog_family) = :family"
        elif (kind or source_class) and len(query.replace("%", "").replace("_", "")) >= 2:
            # For short patterns without FTS hits, scan the narrow covering
            # index first. Keep filters after exact-match disambiguation.
            scan = (f"SELECT {columns} FROM nodes n WHERE n.rowid IN "
                    f"(SELECT n.rowid FROM nodes n WHERE {like})")
        cursor = self.conn.cursor()
        cursor.row_factory = None
        if grams:
            # Stream posting lists instead of materializing an IN subquery.
            sql = f"""SELECT {columns} FROM node_grams CROSS JOIN nodes n
                      ON n.rowid = node_grams.rowid
                      WHERE node_grams MATCH :grams AND {like}"""
            if family:
                sql += " AND lower(n.catalog_family) = :family"
            try:
                cursor.execute(sql, params)
            except sqlite3.OperationalError as exc:
                if not any(x in str(exc) for x in ("no such module", "no such tokenizer")):
                    raise
                self.has_grams = False
                cursor.execute(scan, params)
        else:
            cursor.execute(scan, params)

        candidates = []
        sources = {}
        for row in cursor:
            nid, label = row[0], row[1]
            # SQLite NOCASE above covers ASCII only. Preserve Python's
            # Unicode exact-match precedence before applying either filter.
            if nid.lower() == query or label.lower() == query:
                if kind or source_class:
                    # Projecting metadata can change the scan order. Resolve
                    # rare Unicode ties with the unfiltered projection first.
                    return super().find_filtered(text, family, kind, source_class)
                return [nid]
            keep = not kind or row[2] == kind
            if keep and source_class:
                raw = row[-1]
                if raw not in sources:
                    sources[raw] = source_class in json.loads(raw)
                keep = sources[raw]
            if keep:
                candidates.append(nid)
        # Stable passes avoid allocating a tuple per match on broad patterns.
        candidates.sort()
        candidates.sort(key=len)
        candidates.sort(key=lambda nid: not nid.lower().endswith(query))
        return candidates

    def edges_out(self, node_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT source, target, type, evidence, source_file, source_class FROM edges WHERE source = ?",
            (node_id,),
        ).fetchall()
        return [self._edge_from_row(row) for row in rows]

    def edges_in(self, node_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT source, target, type, evidence, source_file, source_class FROM edges WHERE target = ?",
            (node_id,),
        ).fetchall()
        return [self._edge_from_row(row) for row in rows]

    def unresolved_edges(self, source_class: str, contains: str | None) -> list[dict]:
        query = (contains or "").lower()
        rows = self.conn.execute(
            """
            SELECT e.source, e.target, e.type, e.evidence, e.source_file, e.source_class
            FROM edges e
            LEFT JOIN nodes n ON n.id = e.target
            WHERE e.source_class = ?
              AND e.target LIKE 'object:%'
              AND n.id IS NULL
            ORDER BY e.source_file, e.source, e.target
            """,
            (source_class,),
        ).fetchall()
        result = []
        for row in rows:
            edge = self._edge_from_row(row)
            haystack = " ".join([edge["source"], edge["target"], edge["type"], edge["source_file"]]).lower()
            if query and query not in haystack:
                continue
            result.append(edge)
        return result


class JsonCatalogStore(CatalogStore):
    def __init__(self, path: Path):
        if not path.exists():
            raise SystemExit(f"missing graph: {path}. Run `python tools/build-sc2-catalog-graph.py` first.")
        self.path = path
        data = json.loads(path.read_text(encoding="utf-8"))
        self.build_id = data.get("build_id")
        self.nodes = {node["id"]: node for node in data.get("nodes", [])}
        self.edges = data.get("edges", [])
        self.outgoing: dict[str, list[dict]] = defaultdict(list)
        self.incoming: dict[str, list[dict]] = defaultdict(list)
        for edge in self.edges:
            self.outgoing[edge["source"]].append(edge)
            self.incoming[edge["target"]].append(edge)

    def stats(self) -> tuple[int, int, Counter, Counter, Counter]:
        kinds = Counter(node.get("kind", "?") for node in self.nodes.values())
        families = Counter(node.get("catalog_family", "?") for node in self.nodes.values() if node.get("kind") == "catalog_object")
        sources = Counter()
        for node in self.nodes.values():
            for source in node.get("source_classes", []):
                sources[source] += 1
        return len(self.nodes), len(self.edges), kinds, families, sources

    def get_node(self, node_id: str) -> dict | None:
        return self.nodes.get(node_id)

    def find_candidates(self, text: str, family: str | None = None) -> list[str]:
        query = text.lower()
        candidates = []
        for node_id, node in self.nodes.items():
            if family and node.get("catalog_family", "").lower() != family.lower():
                continue
            node_label = label(node, node_id).lower()
            if query == node_id.lower() or query == node_label:
                return [node_id]
            if query in node_id.lower() or query in node_label:
                candidates.append(node_id)
        candidates.sort(key=lambda nid: (0 if label(self.nodes[nid], nid).lower().endswith(query) else 1, len(nid), nid))
        return candidates

    def edges_out(self, node_id: str) -> list[dict]:
        return list(self.outgoing.get(node_id, []))

    def edges_in(self, node_id: str) -> list[dict]:
        return list(self.incoming.get(node_id, []))

    def unresolved_edges(self, source_class: str, contains: str | None) -> list[dict]:
        rows = []
        query = (contains or "").lower()
        for edge in self.edges:
            if edge.get("source_class") != source_class:
                continue
            target = edge.get("target", "")
            if not target.startswith("object:") or target in self.nodes:
                continue
            haystack = " ".join([edge.get("source", ""), target, edge.get("type", ""), edge.get("source_file", "")]).lower()
            if query and query not in haystack:
                continue
            rows.append(edge)
        rows.sort(key=lambda e: (e.get("source_file", ""), e.get("source", ""), e.get("target", "")))
        return rows


def stale_default_index_input(store: CatalogStore, *, session=None, manifest: dict | None = None, verify_hashes: bool = False, allow_incomplete_dependencies: bool = False, official_cache: Path | None = None, allow_partial_official_cache: bool = False, campaigns_dir: Path | None = None) -> Path | None:
    """Find a changed default-index input, including added or removed files."""
    if not isinstance(store, (SqliteCatalogStore, JsonCatalogStore)):
        return None
    if manifest is None:
        manifest = read_manifest(store.path)
    if manifest.get("version") != MANIFEST_VERSION:
        return manifest_path(store.path)
    selection = manifest["selection"]
    workspace = Path(selection["workspace_root"])
    if not workspace.is_dir():
        raise ValueError("Recorded index workspace is missing: " + str(workspace))
    primary = Path(selection["primary"]) if selection.get("primary") else None
    mods = []
    graph = None
    if primary:
        if campaigns_dir is not None and str(resolve_configured_path(ROOT, str(campaigns_dir))) != selection.get("campaigns_dir"):
            return manifest_path(store.path)
        if not component_exists(primary):
            raise ValueError("Recorded index primary component is missing: " + str(primary))
        mods = [primary]
        if not selection.get("recursive", True):
            if not allow_incomplete_dependencies:
                raise IncompleteDependenciesError(RECURSION_DISABLED)
            print(tr('WARNING: PARTIAL current dependency investigation: {p0}', p0=RECURSION_DISABLED), file=sys.stderr)
        else:
            recorded_cache = selection.get("official_cache")
            if official_cache and str(official_cache.resolve()) != recorded_cache:
                return manifest_path(store.path)
            from sc2_official import default_cache, managed_cache_path
            if (not official_cache and managed_cache_path(recorded_cache)
                    and Path(recorded_cache) != default_cache(Path(selection['mods_dir']).parent)):
                return manifest_path(store.path)
            research = selection.get('official_research', False)
            if selection.get('allow_partial_official_cache') and not research and (not allow_partial_official_cache or not official_cache):
                raise IncompleteDependenciesError('Partial official index requires an explicit cache path and --allow-partial-official-cache')
            graph = build_dependency_graph(primary, Path(selection["mods_dir"]),
                                           campaigns_dir=Path(selection["campaigns_dir"]), official_cache=recorded_cache,
                                           allow_partial_official_cache=allow_partial_official_cache)
            state = dependency_state(graph)
            if state["status"] == "partial":
                if not allow_incomplete_dependencies and not (research and official_research_allowed(state)):
                    raise IncompleteDependenciesError("Incomplete active dependencies: " + "; ".join(state["problems"]))
                print(tr('WARNING: PARTIAL current dependency investigation: {p0}', p0="; ".join(state["problems"])), file=sys.stderr)
            mods = [Path(node["path"]) for node in {**graph['nodes'], **graph.get('research_nodes', {})}.values()]
    research = selection.get("official_research", False) or selection.get("allow_partial_official_cache", False)
    known = session.prepare(store, manifest, mods, verify_hashes, graph) if session is not None else None
    paths = index_inputs(workspace, mods, official_research=research, known=known)
    return changed_input(store.path, paths, verify_hashes=verify_hashes, expected_manifest=manifest, known=known)


@contextmanager
def query_summaries(args, store):
    """Reuse verified XML projections only for default graph queries."""
    src = ROOT / "integrations/sc2-editor-mcp/src"
    if (args.db or args.graph or getattr(args, "verify_input_hashes", False)
            or not isinstance(store, SqliteCatalogStore)
            or not (src / "sc2_mcp/graph_reuse.py").is_file()):
        yield
        return
    # CLI and MCP may have different Expat versions. Keep their caches separate.
    state = ROOT / ".runtime/catalog-query"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from sc2_mcp.graph_reuse import official_summaries
    with official_summaries(state):
        yield


def read_store(args: argparse.Namespace, context: dict | None = None) -> CatalogStore:
    if getattr(args, 'allow_partial_official_cache', False) and (not getattr(args, 'official_cache', None)
            or not getattr(args, 'allow_incomplete_dependencies', False)):
        raise SystemExit('--allow-partial-official-cache requires --official-cache and --allow-incomplete-dependencies')
    default_out = (context["out"] if context else catalog_output_dir(ROOT)) if not args.db and not args.graph else None
    db_path = Path(args.db) if args.db else (default_out / "catalog.sqlite" if default_out else None)
    graph_path = Path(args.graph) if args.graph else (db_path.with_name("graph.json") if db_path else default_out / "graph.json")
    manifest = None
    if context is not None and not db_path.exists():
        if context.get("origin") and not args.db and not args.graph and not context["out"].exists():
            previous = context["origin"] / "catalog.sqlite"
            if not manifest_path(previous).is_file():
                previous = previous.with_name("graph.json")
            manifest = recovery_manifest(args, context, previous, relocated=True)
            raise RefreshRequired(tr("Workspace path changed; rebuilding a separate local index"), manifest)
        candidate = db_path if manifest_path(db_path).exists() else graph_path
        if candidate.exists() or manifest_path(candidate).exists():
            manifest = read_manifest(candidate)
            check_refresh_scope(context, manifest)
            if manifest['version'] == MANIFEST_VERSION:
                check_partial_permissions(args, manifest)
            if candidate.exists() and JsonCatalogStore(candidate).build_id != manifest["build_id"]:
                raise ValueError("JSON index/manifest build_id mismatch; automatic refresh refused")
        raise RefreshRequired("Default SQLite index is missing", manifest)
    if db_path and db_path.exists():
        try:
            store: CatalogStore = SqliteCatalogStore(db_path)
        except MissingOfficialBase as exc:
            if context is None or args.db or args.graph:
                raise
            raise RefreshRequired(str(exc), recovery_manifest(args, context, db_path)) from exc
    else:
        sibling_db = graph_path.with_name("catalog.sqlite")
        if sibling_db.exists():
            store = SqliteCatalogStore(sibling_db)
        else:
            if not graph_path.is_file():
                raise SystemExit("Catalog index is missing: " + str(db_path or graph_path)
                                 + "\nManual rebuild: " + command_text([sys.executable, str(BUILDER), "--sqlite-only"]))
            store = JsonCatalogStore(graph_path)
    allow_partial = getattr(args, "allow_incomplete_dependencies", False)
    def reject(message, refreshable=False):
        if isinstance(store, SqliteCatalogStore):
            store.close()
        if context is not None and refreshable:
            raise RefreshRequired(message, manifest)
        raise SystemExit(message)
    if isinstance(store, SqliteCatalogStore):
        try:
            # Standalone SQLite indexes without an attached official base also
            # need a single read transaction for every command in a batch.
            if getattr(args, "_session", None) is not None and not store.conn.in_transaction:
                store.conn.execute("BEGIN")
            row = store.conn.execute("SELECT value FROM metadata WHERE key='build_id'").fetchone()
            artifact_id = row[0] if row else None
        except sqlite3.Error:
            artifact_id = None
    else:
        artifact_id = store.build_id
    try:
        manifest = read_manifest(store.path)
    except ValueError as exc:
        if artifact_id or not args.allow_stale:
            reject("Index/manifest integrity cannot be verified; rebuild required: " + str(exc))
        print(tr('WARNING: Historical legacy index only; no verified manifest: {p0}', p0=str(exc)), file=sys.stderr)
        return store
    state = manifest["dependencies"]
    try:
        if context is not None:
            check_refresh_scope(context, manifest)
            if artifact_id != manifest["build_id"]:
                raise ValueError("Index/manifest build_id mismatch; automatic refresh refused")
            if manifest['version'] in {3, 4, 5, 6, 7}:
                reject('Legacy default index requires rebuilding from current sources before research', True)
        check_partial_permissions(args, manifest)
    except ValueError as exc:
        reject(str(exc))
    if state["status"] == "partial":
        if not allow_partial and not (manifest['version'] in {6, 7, MANIFEST_VERSION}
                and manifest.get('selection', {}).get('official_research') and official_research_allowed(state)):
            reject("Partial dependency index requires --allow-incomplete-dependencies: " + "; ".join(state["problems"]))
        print(tr('WARNING: PARTIAL dependency index, investigation only: {p0}', p0="; ".join(state["problems"])), file=sys.stderr)
    if manifest["version"] != MANIFEST_VERSION:
        selection = manifest.get('selection')
        if (manifest['version'] in {3, 4, 5, 6, 7} and isinstance(artifact_id, str) and artifact_id
                and artifact_id == manifest.get('build_id') and isinstance(selection, dict)
                and isinstance(selection.get('workspace_root'), str)
                and (not selection.get('primary') or selection.get('mods_dir'))):
            if not args.allow_stale:
                reject(f"Catalog manifest version {manifest['version']} requires rebuild; --allow-stale permits historical inspection only", True)
            print(tr('WARNING: Historical version {p0} index; source scope/localization is unverified; rebuild required', p0=manifest['version']), file=sys.stderr)
            return store
        if artifact_id:
            reject("Bound index is paired with a legacy manifest; rebuild required")
        if not args.allow_stale:
            reject("Legacy manifest requires rebuild; --allow-stale permits historical inspection only")
        print(tr('WARNING: Historical legacy index only; build identity is unverified; rebuild required'), file=sys.stderr)
        return store
    selection = manifest.get("selection")
    if (not isinstance(artifact_id, str) or not artifact_id or artifact_id != manifest.get("build_id")
            or not isinstance(selection, dict) or not isinstance(selection.get("workspace_root"), str)
            or (selection.get("primary") and (not selection.get("mods_dir") or not selection.get("campaigns_dir")))):
        reject("Index/manifest build_id or input identity mismatch; rebuild required (cannot be waived by --allow-stale)")
    print(tr("Index scope: {scope} [build_id={build}]", scope=str(selection.get("primary") or "reference-only"), build=artifact_id), file=sys.stderr)
    if context is not None and (selection["mods_dir"] != str(context["mods_dir"])
                                or selection.get("recursive", True) != context["recursive"]):
        reject("Current project's dependency scope changed", True)
    if (context is not None and not selection.get('official_research', False)
            and (selection.get('official_cache') or (context['mods_dir'].parent / '.build.info').is_file())):
        reject('Default query requires the current official research source policy', True)
    if getattr(args, "locale", None) and args.locale != selection.get("locale"):
        if args.allow_stale:
            print(tr('WARNING: Historical index locale differs from --locale'), file=sys.stderr)
        else:
            reject("Index locale differs from --locale", True)
    stale_input = None
    try:
        with query_summaries(args, store):
            stale_input = stale_default_index_input(store, session=getattr(args, "_session", None),
                                                    manifest=manifest, verify_hashes=getattr(args, "verify_input_hashes", False),
                                                    allow_incomplete_dependencies=allow_partial, official_cache=getattr(args, "official_cache", None),
                                                    allow_partial_official_cache=getattr(args, 'allow_partial_official_cache', False),
                                                    campaigns_dir=getattr(args, 'campaigns_dir', None))
        message = f"Catalog index is stale; changed input: {stale_input}" if stale_input is not None else None
    except IncompleteDependenciesError as exc:
        reject(str(exc) + "; use --allow-incomplete-dependencies only for partial investigation")
    except (ValueError, OSError) as exc:
        message = f"Cannot verify current catalog index: {exc}"
    if message:
        if args.allow_stale:
            print(tr('WARNING: Historical inspection only. {p0}', p0=message), file=sys.stderr)
        else:
            reject(message + "\nRebuild the selected index, or pass --allow-stale only for historical inspection", stale_input is not None)

    return store


def _stats_revision(path):
    """Fingerprint a rollback-mode Windows database without keeping it open."""
    # Closing a second descriptor can release SQLite's POSIX process locks.
    if os.name != "nt":
        return None
    try:
        for suffix in ("-wal", "-journal"):
            try:
                os.stat(str(path) + suffix)
            except FileNotFoundError:
                continue
            return None
        with path.open("rb", buffering=0) as db:
            info = os.fstat(db.fileno())
            header = db.read(100)
        # Include SQLite's file change counter even for same-size, same-time writes.
        if (not info.st_ino or len(header) != 100 or header[:16] != b"SQLite format 3\x00"
                or header[18:20] != b"\x01\x01"):
            return None
        return (str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, header)
    except OSError:
        return None


def _session_stats(store, args):
    session = getattr(args, "_session", None)
    if (session is None or not session.identity or not isinstance(store, SqliteCatalogStore)
            or getattr(args, "verify_input_hashes", False)):
        return store.stats()
    before = _stats_revision(store.path)
    if before is None:
        session.stats_cache = None
        return store.stats()
    key = (session.identity[1]["build_id"], before)
    cached = session.stats_cache
    if cached and cached[0] == key:
        return cached[1]
    result = store.stats()
    session.stats_cache = (key, result) if before == _stats_revision(store.path) else None
    return result


def command_stats(args: argparse.Namespace) -> None:
    store = load_store(args)
    nodes, edges, kinds, families, sources = _session_stats(store, args)
    print(tr('Nodes: {p0}', p0=nodes))
    print(tr('Edges: {p0}', p0=edges))
    print(tr('Node kinds: {p0}', p0=", ".join(f"{k}={v}" for k, v in kinds.most_common(8))))
    print(tr('Catalog families: {p0}', p0=", ".join(f"{k}={v}" for k, v in families.most_common(12))))
    print(tr('Source classes: {p0}', p0=", ".join(f"{k}={v}" for k, v in sources.most_common())))


def command_find(args: argparse.Namespace) -> None:
    store = load_store(args)
    candidates = store.find_filtered(args.query, args.family, args.kind, args.source_class)
    for nid in candidates[: args.limit]:
        node = store.get_node(nid) or {}
        detail = []
        if node.get("catalog_family"):
            detail.append(node["catalog_family"])
        if node.get("source_classes"):
            detail.append(",".join(node["source_classes"]))
        print(tr('- `{p0}` id=`{p1}` {p2}', p0=label(node, nid), p1=nid, p2='; '.join(detail)))
    if len(candidates) > args.limit:
        print(tr('... {p0} more', p0=len(candidates) - args.limit))


def print_localization(node: dict, limit: int) -> None:
    print(tr('- value status: {p0}', p0=node.get('value_status', 'unverified')))
    if "value_preview" in node:
        print(tr('- value: {p0}', p0=json.dumps(node["value_preview"], ensure_ascii=False)))
    values = node.get("values", [])
    print(tr('- text providers ({p0}):', p0=len(values)))
    for entry in values[:limit]:
        text = json.dumps(entry["value"][:120], ensure_ascii=False)
        print(f"  - [{entry['source_class']}] {compact_file(entry['source_file'])}: {text}")
    if len(values) > limit:
        print(tr('  - ... {p0} more', p0=len(values) - limit))


def command_show(args: argparse.Namespace) -> None:
    store = load_store(args)
    nid = store.resolve_one(args.id, args.family)
    node = store.get_node(nid) or {}
    print(f"# {label(node, nid)}")
    print(tr('- id: `{p0}`', p0=nid))
    print(tr('- kind: `{p0}`', p0=node.get('kind', '')))
    if node.get("catalog_family"):
        print(tr('- family: `{p0}`', p0=node.get('catalog_family')))
    if node.get("source_classes"):
        print(tr('- sources: {p0}', p0=', '.join(node.get('source_classes', []))))
    if node.get("kind") == "localization":
        print_localization(node, args.definitions)
    definitions = node.get("definitions", [])
    if definitions:
        print(tr('- definitions:'))
        for definition in definitions[: args.definitions]:
            print(
                tr('  - {p0} `{p1}` parent `{p2}`', p0=compact_file(definition.get('file', '')), p1=definition.get('tag', ''), p2=definition.get('parent') or '')
            )
        if len(definitions) > args.definitions:
            print(tr('  - ... {p0} more', p0=len(definitions) - args.definitions))

    out_edges = sorted(store.edges_out(nid), key=edge_sort_key)
    in_edges = sorted(store.edges_in(nid), key=edge_sort_key)
    if args.source_class:
        out_edges = [edge for edge in out_edges if edge.get("source_class") == args.source_class]
        in_edges = [edge for edge in in_edges if edge.get("source_class") == args.source_class]
    print(tr('\n## Outgoing ({p0})', p0=len(out_edges)))
    for edge in out_edges[: args.limit]:
        print_edge(edge, store, "out")
    if len(out_edges) > args.limit:
        print(tr('- ... {p0} more', p0=len(out_edges) - args.limit))
    print(tr('\n## Incoming ({p0})', p0=len(in_edges)))
    for edge in in_edges[: args.limit]:
        print_edge(edge, store, "in")
    if len(in_edges) > args.limit:
        print(tr('- ... {p0} more', p0=len(in_edges) - args.limit))

    if args.depth > 1:
        print(tr('\n## Reachable depth {p0}', p0=args.depth))
        seen = {nid}
        queue = deque([(nid, 0)])
        emitted = 0
        while queue and emitted < args.limit:
            current, depth = queue.popleft()
            if depth >= args.depth:
                continue
            for edge in sorted(store.edges_out(current), key=edge_sort_key):
                target = edge["target"]
                if target in seen:
                    continue
                seen.add(target)
                queue.append((target, depth + 1))
                print(tr('- d{p0}: `{p1}` via {p2}', p0=depth + 1, p1=label(store.get_node(target), target), p2=edge.get('type')))
                emitted += 1
                if emitted >= args.limit:
                    break


def command_providers(args: argparse.Namespace) -> None:
    store = load_store(args)
    nid = store.resolve_one(args.id, args.family)
    node = store.get_node(nid) or {}
    print(tr('# Providers for {p0}', p0=label(node, nid)))
    if node.get("kind") == "localization":
        print_localization(node, len(node.get("values", [])))
        return
    definitions = node.get("definitions", [])
    if not definitions:
        print(tr('- No catalog definitions on this node.'))
        return
    for definition in definitions:
        print(
            tr('- {p0} `{p1}`: {p2} `{p3}` parent `{p4}`', p0=definition.get('source_class'), p1=definition.get('source_name'), p2=compact_file(definition.get('file', '')), p3=definition.get('tag', ''), p4=definition.get('parent') or '')
        )


def command_unresolved(args: argparse.Namespace) -> None:
    store = load_store(args)
    rows = store.unresolved_edges(args.source_class, args.contains)
    print(tr('Unresolved {p0} object refs: {p1}', p0=args.source_class, p1=len(rows)))
    for edge in rows[: args.limit]:
        print(
            f"- `{label(store.get_node(edge['source']), edge['source'])}` --{edge.get('type')}--> "
            f"`{edge['target']}` [{compact_file(edge.get('source_file', ''))}; {edge.get('evidence', '')}]"
        )
    if len(rows) > args.limit:
        print(tr('... {p0} more', p0=len(rows) - args.limit))


def iter_neighbors(store: CatalogStore, node_id: str, directed: bool) -> Iterable[tuple[str, dict]]:
    for edge in store.edges_out(node_id):
        yield edge["target"], edge
    if not directed:
        for edge in store.edges_in(node_id):
            yield edge["source"], edge


def command_path(args: argparse.Namespace) -> None:
    store = load_store(args)
    start = store.resolve_one(args.source, args.source_family)
    goal = store.resolve_one(args.target, args.target_family)
    queue = deque([(start, [])])
    seen = {start}
    found = None
    while queue:
        current, path = queue.popleft()
        if len(path) >= args.max_depth:
            continue
        for nxt, edge in iter_neighbors(store, current, args.directed):
            if nxt in seen:
                continue
            next_path = path + [(current, nxt, edge)]
            if nxt == goal:
                found = next_path
                queue.clear()
                break
            seen.add(nxt)
            queue.append((nxt, next_path))
    if not found:
        print(tr('No path within depth {p0}: `{p1}` -> `{p2}`', p0=args.max_depth, p1=label(store.get_node(start), start), p2=label(store.get_node(goal), goal)))
        return
    print(tr('Path length {p0}', p0=len(found)))
    for source, target, edge in found:
        arrow = "->" if edge["source"] == source else "<-"
        print(f"- `{label(store.get_node(source), source)}` {arrow} {edge.get('type')} `{label(store.get_node(target), target)}`")


def command_unit_chain(args: argparse.Namespace) -> None:
    store = load_store(args)
    unit_id = store.resolve_one(args.id, "Unit")
    emit_node_header(store, unit_id)

    out_edges = filter_source_class(store.edges_out(unit_id), args.source_class)
    in_edges = filter_source_class(store.edges_in(unit_id), args.source_class)
    print_group(
        "Abilities",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Abil"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Weapons",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Weapon"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Behaviors",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Behavior"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Command Buttons",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Button"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Production Abilities Targeting This Unit",
        (edge for edge in in_edges if edge_source_family(store, edge) == "Abil" and edge.get("type") == "references_unit"),
        store,
        "in",
        args.limit,
    )
    print_group(
        "Actors Listening To This Unit",
        (
            edge
            for edge in in_edges
            if edge_source_family(store, edge) == "Actor"
            and (edge.get("type", "").startswith("actor_event_") or edge.get("type") == "references_unit")
        ),
        store,
        "in",
        args.limit,
    )


def command_ability_chain(args: argparse.Namespace) -> None:
    store = load_store(args)
    abil_id = store.resolve_one(args.id, "Abil")
    emit_node_header(store, abil_id)

    out_edges = filter_source_class(store.edges_out(abil_id), args.source_class)
    in_edges = filter_source_class(store.edges_in(abil_id), args.source_class)
    print_group(
        "Units Using This Ability",
        (edge for edge in in_edges if edge_source_family(store, edge) == "Unit"),
        store,
        "in",
        args.limit,
    )
    print_group(
        "Produced Or Referenced Units",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Unit"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Buttons",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Button"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Requirements",
        (edge for edge in out_edges if edge_target_family(store, edge) in {"Requirement", "RequirementNode"}),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Effects",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Effect"),
        store,
        "out",
        args.limit,
    )
    print_group(
        "Validators",
        (edge for edge in out_edges if edge_target_family(store, edge) == "Validator"),
        store,
        "out",
        args.limit,
    )


def actor_seed_ids(store: CatalogStore, raw_id: str, source_class: str | None) -> list[str]:
    try:
        actor_id = store.resolve_one(raw_id, "Actor")
        if node_family(store, actor_id) == "Actor":
            return [actor_id]
    except SystemExit:
        pass
    unit_id = store.resolve_one(raw_id, "Unit")
    actors = [
        edge["source"]
        for edge in store.edges_in(unit_id)
        if edge_source_family(store, edge) == "Actor"
        and (not source_class or edge.get("source_class") == source_class)
        and (edge.get("type", "").startswith("actor_event_") or edge.get("type") == "references_unit")
    ]
    return sorted(set(actors))


def command_actor_chain(args: argparse.Namespace) -> None:
    store = load_store(args)
    actor_ids = actor_seed_ids(store, args.id, args.source_class)
    if not actor_ids:
        print(tr('No actors found for `{p0}`', p0=args.id))
        return
    print(tr('# Actor Chain: {p0}', p0=args.id))
    for actor_id in actor_ids[: args.actors]:
        emit_node_header(store, actor_id)
        out_edges = filter_source_class(store.edges_out(actor_id), args.source_class)
        print_group(
            "Unit/Ability/Effect/Weapon/Behavior Event Targets",
            (
                edge
                for edge in out_edges
                if edge_target_family(store, edge) in {"Unit", "Abil", "Effect", "Weapon", "Behavior", "Validator"}
            ),
            store,
            "out",
            args.limit,
        )
        print_group(
            "Models",
            (edge for edge in out_edges if edge_target_family(store, edge) == "Model"),
            store,
            "out",
            args.limit,
        )
        print_group(
            "Sounds",
            (edge for edge in out_edges if edge_target_family(store, edge) == "Sound"),
            store,
            "out",
            args.limit,
        )
        print_group(
            "Created Or Messaged Actors",
            (edge for edge in out_edges if edge_target_family(store, edge) == "Actor"),
            store,
            "out",
            args.limit,
        )
    if len(actor_ids) > args.actors:
        print(tr('\n... {p0} more actors omitted', p0=len(actor_ids) - args.actors))


def command_production_chain(args: argparse.Namespace) -> None:
    store = load_store(args)
    try:
        start = store.resolve_one(args.id, "Unit")
    except SystemExit:
        start = store.resolve_one(args.id, "Abil")
    family = node_family(store, start)
    emit_node_header(store, start)

    if family == "Unit":
        producer_edges = [
            edge
            for edge in filter_source_class(store.edges_in(start), args.source_class)
            if edge_source_family(store, edge) == "Abil" and edge.get("type") == "references_unit"
        ]
        print_group("Production Abilities", producer_edges, store, "in", args.limit)
        for edge in dedupe_edges(producer_edges)[: args.expand]:
            abil_id = edge["source"]
            print(tr('\n# Production Ability Detail: {p0}', p0=label(store.get_node(abil_id), abil_id)))
            abil_edges = filter_source_class(store.edges_out(abil_id), args.source_class)
            print_group(
                "Produced Units",
                (e for e in abil_edges if edge_target_family(store, e) == "Unit"),
                store,
                "out",
                args.limit,
            )
            print_group(
                "Buttons",
                (e for e in abil_edges if edge_target_family(store, e) == "Button"),
                store,
                "out",
                args.limit,
            )
            print_group(
                "Requirements",
                (e for e in abil_edges if edge_target_family(store, e) in {"Requirement", "RequirementNode"}),
                store,
                "out",
                args.limit,
            )
        return

    if family == "Abil":
        out_edges = filter_source_class(store.edges_out(start), args.source_class)
        in_edges = filter_source_class(store.edges_in(start), args.source_class)
        print_group(
            "Producer Units",
            (edge for edge in in_edges if edge_source_family(store, edge) == "Unit"),
            store,
            "in",
            args.limit,
        )
        print_group(
            "Produced Units",
            (edge for edge in out_edges if edge_target_family(store, edge) == "Unit"),
            store,
            "out",
            args.limit,
        )
        print_group(
            "Buttons",
            (edge for edge in out_edges if edge_target_family(store, edge) == "Button"),
            store,
            "out",
            args.limit,
        )
        print_group(
            "Requirements",
            (edge for edge in out_edges if edge_target_family(store, edge) in {"Requirement", "RequirementNode"}),
            store,
            "out",
            args.limit,
        )
        return

    raise SystemExit(f"`{args.id}` resolved to {family or 'unknown'}, expected Unit or Abil")


def build_parser() -> argparse.ArgumentParser:
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument("--no-service", action="store_true", help="Run this query without the shared process")
    parser.add_argument("--graph", default=None, help="Graph path; default: selected project catalog, or sibling of explicit --db")
    parser.add_argument("--official-cache", type=Path, help="Cache identity must match the indexed selection; otherwise rebuild")
    parser.add_argument("--campaigns-dir", type=Path, help="Must match indexed Campaigns root; defaults to the recorded selection")
    parser.add_argument('--allow-partial-official-cache', action='store_true', help='Explicit partial-cache investigation; requires matching --official-cache and --allow-incomplete-dependencies')
    parser.add_argument("--db", default=None, help="SQLite path; default: selected project catalog (explicit --graph keeps its own scope)")
    parser.add_argument("--allow-incomplete-dependencies", action="store_true", help="Explicitly permit marked partial dependency investigation; independent of --allow-stale")
    parser.add_argument("--allow-stale", action="store_true", help="Permit explicitly marked historical inspection when the default index is outdated or current project configuration cannot be verified")
    parser.add_argument("--verify-input-hashes", action="store_true", help="Hash indexed inputs to detect same-size edits with restored timestamps")
    parser.add_argument("--no-auto-rebuild", action="store_true", help="Strict read-only query; disable default-project index refresh")
    parser.add_argument("--locale", choices=("enUS", "zhCN"), help="Desired locale; otherwise reuse indexed locale, or enUS for a new index")
    sub = parser.add_subparsers(dest="command", required=True)

    service = sub.add_parser("serve", help="Read-only JSON Lines session over stdin/stdout")
    service.add_argument("--verify-input-hashes", action="store_true", default=argparse.SUPPRESS,
                         help="Require input hashes for every request")
    control = sub.add_parser("service", help="Inspect or stop the shared query process")
    control.add_argument("action", choices=("status", "stop", "batch"))
    sub.add_parser("stats")

    find = sub.add_parser("find", help="Find graph nodes by substring")
    find.add_argument("query")
    find.add_argument("--family")
    find.add_argument("--kind")
    find.add_argument("--source-class")
    find.add_argument("--limit", type=int, default=30)

    show = sub.add_parser("show", help="Show one object and bounded references")
    show.add_argument("id")
    show.add_argument("--family")
    show.add_argument("--source-class")
    show.add_argument("--limit", type=int, default=40)
    show.add_argument("--definitions", type=int, default=8)
    show.add_argument("--depth", type=int, default=1)

    providers = sub.add_parser("providers", help="Show which dumps define an object")
    providers.add_argument("id")
    providers.add_argument("--family")

    unresolved = sub.add_parser("unresolved", help="List unresolved object references")
    unresolved.add_argument("--contains")
    unresolved.add_argument("--source-class", default="local_mod")
    unresolved.add_argument("--limit", type=int, default=80)

    path = sub.add_parser("path", help="Shortest path between two graph nodes")
    path.add_argument("source")
    path.add_argument("target")
    path.add_argument("--source-family")
    path.add_argument("--target-family")
    path.add_argument("--max-depth", type=int, default=5)
    path.add_argument("--directed", action="store_true")

    unit_chain = sub.add_parser("unit-chain", help="Curated unit dependencies: production, abilities, weapons, actors")
    unit_chain.add_argument("id")
    unit_chain.add_argument("--source-class")
    unit_chain.add_argument("--limit", type=int, default=12)

    ability_chain = sub.add_parser("ability-chain", help="Curated ability dependencies: producer units, targets, buttons, requirements, effects")
    ability_chain.add_argument("id")
    ability_chain.add_argument("--source-class")
    ability_chain.add_argument("--limit", type=int, default=12)

    actor_chain = sub.add_parser("actor-chain", help="Curated actor presentation chain for an actor or unit")
    actor_chain.add_argument("id")
    actor_chain.add_argument("--source-class")
    actor_chain.add_argument("--limit", type=int, default=12)
    actor_chain.add_argument("--actors", type=int, default=6, help="Maximum actors to expand when the input is a unit")

    production_chain = sub.add_parser("production-chain", help="Curated production chain for a produced unit or train/build ability")
    production_chain.add_argument("id")
    production_chain.add_argument("--source-class")
    production_chain.add_argument("--limit", type=int, default=12)
    production_chain.add_argument("--expand", type=int, default=4, help="Production abilities to expand when the input is a unit")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "serve":
        from sc2_graph_session import serve
        if (args.db or args.graph or args.official_cache or args.campaigns_dir or args.locale
                or args.allow_stale or args.allow_incomplete_dependencies or args.allow_partial_official_cache):
            parser.error("serve requires the current default project and complete dependencies")
        return serve(parser, load_store, dispatch, force_strict=args.verify_input_hashes)
    if args.command == "service":
        from sc2_graph_auto import request
        if args.action == "batch":
            from sc2_i18n import current_language
            from sc2_graph_session import Inputs, execute
            if (args.db or args.graph or args.allow_stale or args.official_cache or args.campaigns_dir
                    or args.locale or args.allow_incomplete_dependencies or args.allow_partial_official_cache):
                parser.error("Batch requires the current complete default project")
            try:
                payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
                if not isinstance(payload, dict) or "batch" not in payload:
                    raise ValueError("Expected a JSON object with batch")
                if args.verify_input_hashes:
                    payload["strict"] = True
                language = current_language()
                reply = None if args.no_service else request(
                    dict(op="batch", language=language, auto=False, locale=None, payload=payload))
                if reply is None:
                    session = Inputs()
                    try:
                        reply = execute(payload, parser, load_store, dispatch, session, language)
                    finally:
                        session.reset()
            except (ValueError, OSError, sqlite3.Error, SystemExit) as exc:
                print(json.dumps(dict(ok=False, error=str(exc))))
                return 1
            print(json.dumps(reply))
            return 0
        reply = request(dict(op=args.action))
        print(json.dumps(reply or dict(ok=False, running=False)))
        return 0
    # Old standalone distributions and explicit scopes retain direct execution.
    if not args.no_service and Path(__file__).with_name("sc2_graph_auto.py").is_file():
        from sc2_graph_auto import query
        from sc2_i18n import current_language
        if query(args, sys.argv[1:], current_language()):
            return 0
    return dispatch(args)


def dispatch(args):
    commands = {
        "stats": command_stats,
        "find": command_find,
        "show": command_show,
        "providers": command_providers,
        "unresolved": command_unresolved,
        "path": command_path,
        "unit-chain": command_unit_chain,
        "ability-chain": command_ability_chain,
        "actor-chain": command_actor_chain,
        "production-chain": command_production_chain,
    }
    if args.command in {"show", "path", "unresolved", "actor-chain", "ability-chain", "unit-chain", "production-chain"}:
        print(tr("Explicit XML reference index only. Check inherited and ID-based links with sc2_graph_explain and sc2_graph_effective_references."), file=sys.stderr)
    commands[args.command](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
