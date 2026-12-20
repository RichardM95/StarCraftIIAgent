"""Input inventory for the SC2 catalog index and its freshness checks."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sc2_dependencies import find_info_component
from sc2_official import catalog_paths, cache_manifest, component_file, safe_path
from sc2_components import component_path, archive_of, provenance, verify_archives, source_for


MANIFEST_SUFFIX = ".inputs.json"
MANIFEST_VERSION = 8
LOCALIZATION_NAMES = ("GameStrings.txt", "ObjectStrings.txt", "TriggerStrings.txt")


def catalog_xml_inputs(root: Path, mods: tuple[Path, ...] | list[Path], *, official_research=False, manifests=None) -> list[Path]:
    files: list[Path] = []
    manifests = {} if manifests is None else manifests
    registrations = {}
    for directory in (root / "DataEditorXML", root / "XMLFromDependenciesWeDontUse"):
        if directory.is_dir():
            files.extend(sorted(directory.glob("*.txt")))
    # Component exports are reference evidence, never active dependencies.
    exports = root / "DataEditorXML" / "SC2GameDataComponents"
    if exports.is_dir():
        files.extend(sorted(
            path for path in exports.rglob("*")
            if path.suffix.lower() == ".xml"
            and "gamedata" in (part.lower() for part in path.relative_to(exports).parts[:-1])
        ))
    for mod in mods:
        manifest = cache_manifest(mod)
        if manifest and manifest not in manifests:
            manifests[manifest] = json.loads(manifest.read_text(encoding='utf-8'))
        if manifest and not official_research and manifest not in registrations:
            from sc2_engine_dependencies import catalog_registration
            data = manifests[manifest]
            registrations[manifest] = (catalog_registration(Path(data['identity']['install']), data['identity'], data['engine'])
                                       if data.get('engine') else False)
        files.extend(catalog_paths(mod, research=official_research, manifest_data=manifests.get(manifest),
                                   registration=registrations.get(manifest, False)))
    return list(dict.fromkeys(path for path in files if path.is_file()))


def index_inputs(root: Path, mods: tuple[Path, ...] | list[Path], *, official_research=False) -> list[Path]:
    data_by_manifest = {}
    files = catalog_xml_inputs(root, mods, official_research=official_research, manifests=data_by_manifest)
    manifests = set()
    config = root / "agent-config.json"
    if config.is_file():
        files.append(config)
    for mod in mods:
        mod = component_path(mod)
        for name in ("ComponentList.SC2Components", "DocumentInfo"):
            path = mod / name
            if path.is_file():
                files.append(path)
        info, _errors = find_info_component(mod)
        if info is not None:
            files.append(info)
        for language in ("enUS", "zhCN"):
            files.extend(path for name in LOCALIZATION_NAMES
                         if (path := component_file(mod, language + ".SC2Data/LocalizedData/" + name)).is_file())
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
        files.extend(path for k in data["files"] if (path := safe_path(official.parent, k)).is_file())
    if manifests:
        files.extend(Path(__file__).with_name(name) for name in ('sc2_official.py', 'sc2_engine_dependencies.py', 'sc2_dependencies.py'))
    return sorted(set(files), key=lambda path: str(path).casefold())


def manifest_path(index_path: Path) -> Path:
    return index_path.with_name(index_path.name + MANIFEST_SUFFIX)


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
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


def read_manifest(index_path: Path) -> dict:
    path = manifest_path(index_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        state = data.setdefault("dependencies", {"status": "complete", "problems": []})
        if (data.get("version") not in {1, 2, 3, 4, 5, 6, 7, MANIFEST_VERSION} or not isinstance(data.get("files"), dict)
                or state.get("status") not in {"complete", "partial"}
                or not isinstance(state.get("problems"), list)
                or not all(isinstance(item, str) for item in state["problems"])
                or bool(state["problems"]) != (state["status"] == "partial")):
            raise ValueError("Unsupported input/dependency manifest")
        return data
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"Catalog manifest requires rebuild: {path} ({exc})") from exc


def changed_input(
    index_path: Path, paths: list[Path], *, verify_hashes: bool = False
) -> Path | None:
    """Return the first changed input; metadata is fast, optional hashes are exact."""
    path = manifest_path(index_path)
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        old = manifest["files"]
        if manifest["version"] != MANIFEST_VERSION or not isinstance(old, dict):
            return path
    except (OSError, ValueError, KeyError, TypeError):
        return path
    current = {item.resolve(strict=False).as_posix(): item for item in paths}
    for key in sorted(set(old) | set(current)):
        item = current.get(key)
        previous = old.get(key)
        if item is None or not isinstance(previous, dict):
            return Path(key)
        try:
            stat = item.stat()
            if stat.st_size != previous.get("size"):
                return item
            # The launcher touches this small installation marker even when
            # the selected build is unchanged. Verify bytes on every lookup.
            build_marker = item.name.casefold() == ".build.info"
            if not build_marker and stat.st_mtime_ns != previous.get("mtime_ns"):
                return item
            if archive_of(item):
                current_archive = source_for(item).sha256
                recorded_archive = (previous.get('source') or {}).get('archive_sha256') if Path(item) != archive_of(item) else previous.get('sha256')
                if recorded_archive != current_archive:
                    return item
            if (verify_hashes or build_marker) and file_digest(item) != previous.get("sha256"):
                return item
        except OSError:
            return item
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


def attach_official(db, workspace, *, snapshot=True):
    """Expose only the immutable revisions selected by this project."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='base_sources'").fetchone():
        return
    path = base_path(workspace)
    if not path.is_file():
        raise ValueError("Official graph base missing. Rebuild the project index.")
    db.execute("ATTACH DATABASE ? AS officialbase", (path.resolve().as_uri() + "?mode=ro",))
    if db.execute("SELECT revision FROM main.base_sources EXCEPT "
                  "SELECT revision FROM officialbase.revisions LIMIT 1").fetchone():
        raise ValueError("Official graph revision missing. Rebuild the project index.")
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
            bound = db.execute("select count(*) from base_sources").fetchone()[0] if "base_sources" in tables else 0
            if not build or build[0] != manifest.get("build_id"):
                return {"state":"generation_mismatch"}
            state = "stale" if changed_input(path, [Path(f) for f in manifest["files"]]) else manifest["dependencies"]["status"]
            return {"state":state, "generation":build[0], "bound_official_files":bound,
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
    # Use non-overlapping triples to bound posting list intersections.
    # Avoid assumptions about Unicode case folding and SQL wildcards.
    if not text.isascii() or len(text) < 3 or any(x in text for x in ("%","_",chr(0))):
        return None
    triples = dict.fromkeys(text[i:i+3] for i in range(0,min(72,len(text)-2),3))
    return " AND ".join('"' + tri.replace('"', '""') + '"' for tri in triples)
