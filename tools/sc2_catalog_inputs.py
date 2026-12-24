"""Input inventory for the SC2 catalog index and its freshness checks."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
import hashlib
import json
import os
import re
import stat as filemode
from pathlib import Path

from sc2_dependencies import find_info_component
from sc2_official import catalog_paths, cache_manifest, component_file, safe_path
from sc2_components import component_path, archive_of, provenance, verify_archives, source_for


MANIFEST_SUFFIX = ".inputs.json"
MANIFEST_VERSION = 8
LOCALIZATION_NAMES = ("GameStrings.txt", "ObjectStrings.txt", "TriggerStrings.txt")


def _path_batches(items, operation):
    """Overlap filesystem calls without creating a Future for each path."""
    if len(items) < 128:
        return list(map(operation, items))

    def batch(start):
        return [operation(item) for item in items[start:start + 32]]

    with ThreadPoolExecutor(max_workers=8) as pool:
        return [value for chunk in pool.map(batch, range(0, len(items), 32)) for value in chunk]


def _map_files(paths, operation):
    # Only ordinary filesystem paths may go to workers. Logical members
    # depend on the calling thread's component session and native handles.
    native = type(Path())
    if any(type(item) is not native for item in paths):
        return list(map(operation, paths))
    return _path_batches(paths, operation)


def catalog_xml_inputs(root: Path, mods: tuple[Path, ...] | list[Path], *, official_research=False, manifests=None, inventory_only=False, known=None) -> list[Path]:
    files: list[Path] = []
    manifests = {} if manifests is None else manifests
    registrations = {}
    for directory in (root / "DataEditorXML", root / "XMLFromDependenciesWeDontUse"):
        if directory.is_dir():
            files.extend(sorted(directory.glob("*.txt")))
    # Component exports are reference evidence, never active dependencies.
    exports = root / "DataEditorXML" / "SC2GameDataComponents"
    if exports.is_dir():
        # Walk the whole export tree on every request, including new subtrees.
        # Test the parent once per directory instead of splitting every path.
        def fail(error):
            raise error

        exported = []
        for directory, _, names in os.walk(exports, onerror=fail):
            parent = Path(directory)
            if "gamedata" in (part.lower() for part in parent.relative_to(exports).parts):
                exported.extend(parent / name for name in names if Path(name).suffix.lower() == ".xml")
        files.extend(sorted(exported))
    for mod in mods:
        manifest = cache_manifest(mod)
        if manifest and manifest not in manifests:
            manifests[manifest] = json.loads(manifest.read_text(encoding='utf-8'))
        if manifest and official_research and inventory_only:
            # The complete cache inventory below includes every research XML.
            # Preserve catalog_paths' component containment check as well.
            mod.resolve().relative_to(manifest.parent.resolve())
            continue
        if manifest and not official_research and manifest not in registrations:
            from sc2_engine_dependencies import catalog_registration
            data = manifests[manifest]
            registrations[manifest] = (catalog_registration(Path(data['identity']['install']), data['identity'], data['engine'])
                                       if data.get('engine') else False)
        files.extend(catalog_paths(mod, research=official_research, manifest_data=manifests.get(manifest),
                                   registration=registrations.get(manifest, False)))
    # Only same-request canonical files qualify. changed_input still performs
    # an independent stat and detects a removal between discovery and use.
    native = type(Path())
    present = _map_files(files, lambda path: (known and type(path) is native
                                             and path.as_posix() in known) or path.is_file())
    return list(dict.fromkeys(path for path, exists in zip(files, present) if exists))


def index_inputs(root: Path, mods: tuple[Path, ...] | list[Path], *, official_research=False, known=None) -> list[Path]:
    data_by_manifest = {}
    files = catalog_xml_inputs(root, mods, official_research=official_research, manifests=data_by_manifest, inventory_only=True, known=known)
    manifests = set(data_by_manifest)
    config = root / "agent-config.json"
    if config.is_file():
        files.append(config)

    def localized(mod):
        return [path for language in ("enUS", "zhCN") for name in LOCALIZATION_NAMES
                if (path := component_file(mod, language + ".SC2Data/LocalizedData/" + name)).is_file()]

    # Packed components use thread-local native handles. Keep those lookups
    # on the caller and parallelize only independent directory components.
    components = list(map(component_path, mods))
    native = type(Path())
    if len(components) >= 4 and all(type(mod) is native for mod in components):
        with ThreadPoolExecutor(max_workers=6) as pool:
            strings = list(pool.map(localized, components))
    else:
        strings = list(map(localized, components))
    for mod, localizations in zip(components, strings):
        for name in ("ComponentList.SC2Components", "DocumentInfo"):
            path = mod / name
            if path.is_file():
                files.append(path)
        info, _errors = find_info_component(mod)
        if info is not None:
            files.append(info)
        files.extend(localizations)
        official = cache_manifest(mod)
        if official:
            manifests.add(official)
        archive = archive_of(mod)
        if archive:
            files.append(archive)
            files.extend(Path(__file__).with_name(name) for name in ('sc2_components.py', 'sc2_mpq.py', 'sc2_casc.py'))
            files.append(Path(__file__).parent / 'vendor/stormlib/StormLib.dll')
    for official in sorted(manifests):
        data = data_by_manifest.get(official)
        if data is None:
            data = json.loads(official.read_text(encoding="utf-8"))
        files.extend((official, Path(data["identity"]["install"]) / ".build.info"))
        if data.get('engine') and data['engine'].get('path'):
            files.append(Path(data['engine']['path']))
        # Include each cache inventory once: registries, includes and available locales.
        prefix = official.parent.as_posix() + "/"
        direct = known and official.parent.resolve(strict=True).as_posix() == official.parent.as_posix()

        def checked_file(name):
            # Only an exact canonical path, confirmed in this request, can
            # bypass duplicate resolution. All other names use safe_path.
            path = known.get(prefix + name) if direct and ":" not in name else None
            if path is not None:
                return path
            path = safe_path(official.parent, name)
            return path if path.is_file() else None

        files.extend(path for path in _path_batches(list(data["files"]), checked_file) if path is not None)
    if manifests:
        files.extend(Path(__file__).with_name(name) for name in ('sc2_official.py', 'sc2_engine_dependencies.py', 'sc2_dependencies.py'))
    return sorted(set(files), key=lambda path: str(path).casefold())


def manifest_path(index_path: Path) -> Path:
    return index_path.with_name(index_path.name + MANIFEST_SUFFIX)


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        if type(path) is type(Path()) and hasattr(hashlib, "file_digest"):
            return hashlib.file_digest(handle, "sha256").hexdigest()
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inventory(paths: list[Path]) -> dict[str, dict[str, int | str]]:
    verify_archives()
    result = {}
    for path in paths:
        stat = path.stat()
        result[path.resolve(strict=False).as_posix()] = {
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "sha256": file_digest(path),
        }
        if archive_of(path) and Path(path) != archive_of(path):
            entry = result[path.resolve(strict=False).as_posix()]
            entry['source'] = provenance(path, member_sha256=entry['sha256'])
    verify_archives()
    return result


def save_manifest(index_path: Path, files: dict[str, dict[str, int | str]], *,
                  dependencies: dict | None = None, build_id: str | None = None,
                  selection: dict | None = None) -> None:
    path = manifest_path(index_path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({"version": MANIFEST_VERSION, "files": files,
                                "dependencies": dependencies or {"status": "complete", "problems": []},
                                "build_id": build_id, "selection": selection},
                               indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


# The serialized worker shares only the most recent parsed manifest. Re-read
# bytes even on hits, including the post-validation generation check.
manifest_context = ContextVar("sc2_manifest_context", default=None)


def read_manifest(index_path: Path) -> dict:
    path = manifest_path(index_path)
    try:
        raw = path.read_bytes()
        context = manifest_context.get()
        if context is not None and context.get("path") == path and context["raw"] == raw:
            return context["manifest"]
        data = json.loads(raw.decode("utf-8"))
        state = data.setdefault("dependencies", {"status": "complete", "problems": []})
        if (data.get("version") not in {1, 2, 3, 4, 5, 6, 7, MANIFEST_VERSION} or not isinstance(data.get("files"), dict)
                or state.get("status") not in {"complete", "partial"}
                or not isinstance(state.get("problems"), list)
                or not all(isinstance(item, str) for item in state["problems"])
                or bool(state["problems"]) != (state["status"] == "partial")):
            raise ValueError("Unsupported input/dependency manifest")
        if context is not None:
            context.update(path=path, raw=raw, manifest=data)
        return data
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"Catalog manifest requires rebuild: {path} ({exc})") from exc


def changed_input(
    index_path: Path, paths: list[Path], *, verify_hashes: bool = False, expected_manifest: dict | None = None, known=None
) -> Path | None:
    """Return the first changed input; metadata is fast, optional hashes are exact."""
    path = manifest_path(index_path)
    if expected_manifest is None and not path.is_file():
        return None
    try:
        manifest = expected_manifest if expected_manifest is not None else read_manifest(index_path)
        old = manifest["files"]
        if manifest["version"] != MANIFEST_VERSION or not isinstance(old, dict):
            return path
    except (OSError, ValueError, KeyError, TypeError):
        return path

    def inspect(item):
        if known and type(item) is type(path):
            key = item.as_posix()
            if key in known and item.name.casefold() != ".build.info":
                previous = old[key]
                try:
                    info = item.stat(follow_symlinks=False)
                    if (filemode.S_ISREG(info.st_mode)
                            and not getattr(info, "st_file_attributes", 0) & filemode.FILE_ATTRIBUTE_REPARSE_POINT
                            and info.st_size == previous.get("size")
                            and info.st_mtime_ns == previous.get("mtime_ns")):
                        if verify_hashes:
                            # The parent and exact directory entry were confirmed
                            # during this request. Still hash every regular file.
                            changed = file_digest(item) != previous.get("sha256")
                            return key, (item, changed, None if changed else archive_of(item))
                        return key, (item, False, None)
                except OSError:
                    return key, (item, True, None)
        key = item.resolve(strict=False).as_posix()
        previous = old.get(key)
        if not isinstance(previous, dict):
            return key, (Path(key), True, None)
        try:
            stat = item.stat()
            # Launchers can touch the marker without changing its contents.
            marker = item.name.casefold() == ".build.info"
            changed = (stat.st_size != previous.get("size") or
                       (not marker and stat.st_mtime_ns != previous.get("mtime_ns")))
            if not changed and (verify_hashes or marker):
                changed = file_digest(item) != previous.get("sha256")
            archive = None if changed else archive_of(item)
            return key, (item, changed, archive)
        except OSError:
            return key, (item, True, None)

    # Pick the first mismatch by canonical name, independent of worker order.
    current = dict(_map_files(paths, inspect))
    for key in sorted(set(old) | set(current)):
        if key not in current:
            return Path(key)
        item, changed, archive = current[key]
        if changed:
            return item
        if archive:
            previous = old[key]
            recorded = (previous.get("source") or {}).get("archive_sha256") if Path(item) != archive else previous.get("sha256")
            try:
                if source_for(item).sha256 != recorded:
                    return item
            except OSError:
                return item
    # The caller may have an open SQLite snapshot from before a concurrent
    # directory publication. Never certify it against a different manifest.
    if expected_manifest is not None:
        try:
            if read_manifest(index_path) != expected_manifest:
                return path
        except ValueError:
            return path
    return None


def base_path(workspace):
    """A workspace shares official declarations, never project bindings."""
    import os
    override = os.environ.get("SC2_AGENT_RUNTIME_ROOT")
    root = Path(override) if override else workspace.with_name(workspace.name + "-data")
    return root / "reference" / "sc2graph" / "base.sqlite"


def split_official(db, workspace, sources):
    """Deduplicate immutable CASC rows by source digest and parser output.

    The staged project stores the exact revision set it can see. Adding another
    project or cancelling publication cannot change previously bound results.
    """
    if not sources:
        return
    import sqlite3
    from contextlib import closing
    path = base_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    db.execute("CREATE TABLE base_sources(file TEXT PRIMARY KEY, revision TEXT NOT NULL)")
    with closing(sqlite3.connect(path, timeout=60)) as base, base:
        base.executescript("""
        CREATE TABLE IF NOT EXISTS revisions(revision TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS declarations(
            revision TEXT, node_id TEXT, catalog_family TEXT, object_id TEXT,
            source_class TEXT, source_name TEXT, file TEXT, tag TEXT, parent TEXT);
        CREATE TABLE IF NOT EXISTS relations(
            revision TEXT, source TEXT, target TEXT, type TEXT, evidence TEXT,
            source_file TEXT, source_class TEXT);
        CREATE INDEX IF NOT EXISTS by_node ON declarations(node_id,revision);
        CREATE INDEX IF NOT EXISTS by_from ON relations(source,revision);
        CREATE INDEX IF NOT EXISTS by_to ON relations(target,revision);
        CREATE INDEX IF NOT EXISTS decl_rev ON declarations(revision);
        CREATE INDEX IF NOT EXISTS rel_rev ON relations(revision);
        """)
        db.execute("CREATE INDEX by_definition_file ON definitions(file)")
        base.execute("BEGIN IMMEDIATE")
        for file, identity in sorted(sources.items()):
            definitions = db.execute("SELECT * FROM definitions WHERE file=?", (file,)).fetchall()
            edges = db.execute("SELECT source,target,type,evidence,source_file,source_class "
                               "FROM edges WHERE source_file=?", (file,)).fetchall()
            revision = hashlib.sha256(json.dumps(
                [identity, file, sorted(definitions, key=repr), sorted(edges)],
                sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            if base.execute("INSERT OR IGNORE INTO revisions VALUES(?)", (revision,)).rowcount:
                base.executemany("INSERT INTO declarations VALUES(?,?,?,?,?,?,?,?,?)",
                                 ((revision, *row) for row in definitions))
                base.executemany("INSERT INTO relations VALUES(?,?,?,?,?,?,?)",
                                 ((revision, *row) for row in edges))
            db.execute("INSERT INTO base_sources VALUES(?,?)", (file, revision))
            db.execute("DELETE FROM definitions WHERE file=?", (file,))
            db.execute("DELETE FROM edges WHERE source_file=?", (file,))
    db.execute("DROP INDEX by_definition_file")
    db.commit()
    db.execute("VACUUM")


class MissingOfficialBase(ValueError):
    """A verified project generation may be rebuilt when its shared rows are absent."""


def attach_official(db, workspace, *, snapshot=True):
    """Expose only the immutable revisions selected by this project."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='base_sources'").fetchone():
        return
    path = base_path(workspace)
    if not path.is_file():
        raise MissingOfficialBase("Official graph base missing. Rebuild the project index.")
    db.execute("ATTACH DATABASE ? AS officialbase", (path.resolve().as_uri() + "?mode=ro",))
    if db.execute("SELECT revision FROM main.base_sources EXCEPT "
                  "SELECT revision FROM officialbase.revisions LIMIT 1").fetchone():
        raise MissingOfficialBase("Official graph revision missing. Rebuild the project index.")
    db.executescript("""
    CREATE TEMP VIEW definitions AS
      SELECT * FROM main.definitions UNION ALL
      SELECT d.node_id,d.catalog_family,d.object_id,d.source_class,d.source_name,d.file,d.tag,d.parent
      FROM officialbase.declarations d JOIN main.base_sources s ON d.file=s.file AND d.revision=s.revision;
    CREATE TEMP VIEW edges AS
      SELECT * FROM main.edges UNION ALL
      SELECT CAST(-r.rowid AS INTEGER),r.source,r.target,r.type,r.evidence,r.source_file,r.source_class
      FROM officialbase.relations r JOIN main.base_sources s ON r.source_file=s.file AND r.revision=s.revision;
    """)
    # Keep both read-only files on one snapshot for the lifetime of this query.
    # The incremental builder uses a writable connection and owns its transaction.
    if snapshot and not db.in_transaction:
        db.execute("BEGIN")

def preserve_edge_order(db, previous: Path) -> bool:
    """Keep legacy evidence tie ordering only for an identical multiset of edges."""
    if not previous.is_file():
        return False
    db.execute("ATTACH DATABASE ? AS prior", (previous.resolve().as_uri() + "?mode=ro",))
    fields = "source,target,type,evidence,source_file,source_class"
    if not db.execute("SELECT 1 FROM prior.sqlite_master WHERE type='table' AND name='edges'").fetchone():
        return False
    for schema in ("main", "prior"):
        names = [row[1] for row in db.execute(f"PRAGMA {schema}.table_info(edges)")]
        if names != ["id", *fields.split(",")]:
            return False
    # Compare every field, including duplicates, before retaining any row IDs.
    # Each read is on the same transaction snapshot as the copy.
    ordered = f"SELECT {fields} FROM {{}}.edges ORDER BY 1,2,3,4,5,6"
    from itertools import zip_longest
    if any(a != b for a, b in zip_longest(db.execute(ordered.format("main")),
                                          db.execute(ordered.format("prior")))):
        return False
    db.execute("DELETE FROM main.edges")
    db.execute("INSERT INTO main.edges SELECT * FROM prior.edges ORDER BY id")
    return True


# Project extensions are disposable, separately validated by their owners.
# Copy data only, never execute SQL definitions supplied by a previous file.
_PARTITIONS = {
    "inventory": ("manifest", "assets", "gui", "names", "models", "links", "files"),
    "symbols": ("symbols", "symbol_manifest"),
    "documents": ("document", "document_summary", "meta"),
    "references": ("owner", "link"),
}
_PARTITION_SCHEMA = {
    "symbols": "(name text not null, role text not null, owner text, target text, file text not null,"
               " line integer not null, col integer not null, caller text, dest text, dest_line integer,"
               " dest_col integer, kind integer)",
    "document": "(path text primary key,sha text,data blob)",
    "document_summary": "(path text primary key,data blob)",
    "meta": "(k text primary key,v text)",
    "owner": "(id text primary key, ord integer,sig text,data blob,cycle integer)",
    "link": "(dest text,src text,primary key(src,dest)) without rowid",
}


def carry_partitions(previous, staged, selection, files, dependencies):
    """Transfer independently keyed partitions on complete, same-project rebuilds."""
    import sqlite3
    from contextlib import closing

    if not previous.is_file() or previous.is_symlink() or not selection.get("primary"):
        return []
    try:
        old = read_manifest(previous)
    except ValueError:
        return []
    if (old.get("selection") != selection or dependencies.get("status") != "complete"
            or old["dependencies"] != dependencies or not old.get("build_id")):
        return []
    same = old["files"].keys() == files.keys() and all(
        v.get("sha256") and old["files"][k].get("sha256") == v["sha256"] for k, v in files.items())
    retained, pending = [], []
    with closing(sqlite3.connect(staged.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("ATTACH DATABASE ? AS previous", (previous.resolve().as_uri() + "?mode=ro",))
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM previous.sqlite_master WHERE type='table'")}
        if "metadata" not in tables or db.execute(
                "SELECT value FROM previous.metadata WHERE key='build_id'").fetchone() != (old["build_id"],):
            return []
        outstanding = db.execute("SELECT value FROM previous.metadata WHERE key='pending_partitions'").fetchone()
        prior_pending = json.loads(outstanding[0]) if outstanding else []
        for group, names in _PARTITIONS.items():
            if not tables.intersection(names):
                if group in prior_pending:
                    pending.append(group)
                continue
            if not tables.issuperset(names) or not same:
                pending.append(group)
                continue
            for table in names:
                schema = _PARTITION_SCHEMA.get(table)
                if schema:
                    db.execute(f"CREATE TABLE main.{table}{schema}")
                    db.execute(f"INSERT INTO main.{table} SELECT * FROM previous.{table}")
                else:
                    db.execute(f"CREATE TABLE main.{table} AS SELECT * FROM previous.{table}")
                indexes = db.execute("SELECT name FROM previous.sqlite_master "
                                     "WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (table,))
                for index, in indexes:
                    cols = [r[2] for r in db.execute("SELECT * FROM pragma_index_info(?, 'previous')", (index,))]
                    if not all(isinstance(c, str) and re.fullmatch(r"[A-Za-z_]\w*", c) for c in [index, *cols]):
                        raise ValueError("Invalid partition index")
                    db.execute(f"CREATE INDEX main.{index} ON {table}({','.join(cols)})")
            retained.append(group)
        if pending:
            db.execute("INSERT OR REPLACE INTO metadata VALUES('pending_partitions', ?)", (json.dumps(pending),))
    return retained


def graph_health(path, workspace):
    """Report partition coverage without creating a database or refreshing sources."""
    from contextlib import closing
    import sqlite3
    if not path.is_file():
        return {"state":"missing"}
    try:
        manifest = read_manifest(path)
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            attach_official(db, workspace)
            tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            build = db.execute("select value from metadata where key='build_id'").fetchone()
            pending = db.execute("SELECT value FROM metadata WHERE key='pending_partitions'").fetchone()
            bound = db.execute("select count(*) from base_sources").fetchone()[0] if "base_sources" in tables else 0
            if not build or build[0] != manifest.get("build_id"):
                return {"state":"generation_mismatch"}
            state = "stale" if changed_input(path, [Path(f) for f in manifest["files"]], expected_manifest=manifest) else manifest["dependencies"]["status"]
            return {"state":state, "generation":build[0], "bound_official_files":bound, "pending_partitions":[g for g in json.loads(pending[0])
                        if not tables.issuperset(_PARTITIONS.get(g, ()))] if pending else [],
                    "partitions":sorted(tables & {"assets","gui","models","symbols","owner","edges","definitions"})}
    except (ValueError, sqlite3.Error, OSError) as exc:
        return {"state":"unavailable", "reason":str(exc)}


def logical_asset(path):
    path = path.replace(chr(92), "/").casefold()
    for token in (".sc2assets/", ".sc2data/"):
        if token in path:
            return path.split(token, 1)[1]
    return path


def index_aliases(db):
    # Keep the input row order for deterministic breadth-first pagination.
    db.execute("CREATE TABLE asset_aliases(logical TEXT, id TEXT)")
    db.executemany("INSERT INTO asset_aliases VALUES(?,?)", (
        (logical_asset(label), ident) for ident, label in
        db.execute("SELECT id,label FROM nodes WHERE kind='asset' ORDER BY rowid")))
    db.execute("CREATE INDEX asset_name ON asset_aliases(logical)")


def index_substrings(db):
    """Store row IDs and unique trigrams only. LIKE remains authoritative."""
    import sqlite3
    try:
        db.execute("""CREATE VIRTUAL TABLE node_grams USING fts5(
            id, label, content='', tokenize='trigram', detail=none)""")
    except sqlite3.OperationalError as exc:
        if "no such module" in str(exc) or "no such tokenizer" in str(exc):
            return False
        raise
    db.execute("INSERT INTO node_grams(rowid,id,label) SELECT rowid,id,label FROM nodes")
    return True


def candidate_grams(text):
    """Require only trigrams wholly inside literal LIKE segments."""
    if not text.isascii() or len(text) < 3 or "\0" in text:
        return None
    # Bound the MATCH expression even for patterns with many short segments.
    triples = {}
    for match in re.finditer(r"[^%_]{3}", text):
        triples[match.group()] = None
        if len(triples) == 24:
            break
    return " AND ".join('"' + tri.replace('"', '""') + '"' for tri in triples) or None
