"""Project graph partitions. The catalog generation owns the file lifetime."""
from contextlib import closing, contextmanager
from pathlib import Path
import json
import sqlite3

from .storage import guard_absolute_path
from .errors import SC2Error


def core(runtime, root):
    # Override runtimes are siblings keyed by project, not a shared parent.
    folder = runtime.parent if runtime.name == "integrations" else runtime
    from .agent_bridge import WORKSPACE
    from sc2_paths import catalog_for_runtime
    path = catalog_for_runtime(WORKSPACE, folder, root) / "catalog.sqlite"
    if not path.is_file():
        return None
    from sc2_catalog_inputs import read_manifest
    try:
        guard_absolute_path(path)
        manifest = read_manifest(path)
        primary = (manifest.get("selection") or {}).get("primary")
        if (not primary or Path(primary).resolve() != root.resolve()
                or Path(manifest["selection"].get("workspace_root") or "") != WORKSPACE):
            return None
        # SQLite must be able to replay a hot rollback journal after interruption.
        # Never create a new file or remove a journal manually.
        journal = path.with_name(path.name + "-journal")
        mode = "ro"
        if journal.is_file():
            guard_absolute_path(journal)
            mode = "rw"
        with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=30)) as db:
            version = db.execute("SELECT value FROM metadata WHERE key='build_id'").fetchone()
        if not version or version[0] != manifest.get("build_id"):
            return None
    except (ValueError, OSError):
        return None
    return path


@contextmanager
def writer(path):
    for suffix in ("", "-journal", "-wal", "-shm"):
        guard_absolute_path(path.with_name(path.name + suffix))
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=30)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT value FROM metadata WHERE key='build_id'").fetchone():
            raise SC2Error("catalog_stale", "Missing project generation")
        yield db


def install_inventory(path, stage, cancel):
    """Swap only the staged resources, preserving the other query domains."""
    from .casc import _check_cancel
    tables = ("manifest","assets","gui","names","models","links","files")
    with writer(path) as db:
        db.execute("ATTACH DATABASE ? AS staged", (stage.as_uri()+"?mode=ro",))
        for name in tables:
            _check_cancel(cancel)
            db.execute(f"DROP TABLE IF EXISTS main.{name}")
            db.execute(f"CREATE TABLE main.{name} AS SELECT * FROM staged.{name}")
        for table, column, index in (
            ("gui","source","gui_src"), ("gui","target","gui_dst"),
            ("names","id","names_id"), ("models","path","models_path"),
            ("files","path","files_path"), ("links","source","link_src"),
            ("links","target","link_dst"),
        ):
            db.execute(f"CREATE INDEX {index} ON {table}({column})")
        for col in ("logical_path","filename","component","kind","content_key"):
            db.execute(f"CREATE INDEX idx_{col} ON assets({col})")
        _check_cancel(cancel)


@contextmanager
def symbol_writer(path, info):
    with writer(path) as db:
        db.execute("DROP TABLE IF EXISTS symbols")
        db.execute("DROP TABLE IF EXISTS symbol_manifest")
        db.execute("CREATE TABLE symbol_manifest(value TEXT)")
        yield db
        db.execute("INSERT INTO symbol_manifest VALUES(?)", (json.dumps(info),))
