"""Read-only session, change signals and differential freshness tests."""
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from index_fixture import stamp
from sc2_graph_session import Inputs, DirectoryWatch, execute, serve

spec = importlib.util.spec_from_file_location("session_query", TOOLS / "sc2-catalog-query.py")
query = importlib.util.module_from_spec(spec)
spec.loader.exec_module(query)


class FakeWatch:
    """Allow deterministic missed, delayed and failed notifications."""
    def __init__(self):
        self.events = []

    def bind(self, directories):
        self.handles = set(directories)

    def close(self):
        self.handles = set()

    def poll(self):
        return self.events.pop(0) if self.events else set()


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "catalog.sqlite"
        self.mods = [self.root / "Mods" / name for name in ("Test.SC2Mod", "Shared.SC2Mod")]
        for n, mod in enumerate(self.mods):
            data = mod / "Base.SC2Data/GameData"
            data.mkdir(parents=True)
            (mod / "ComponentList.SC2Components").write_text(
                '<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>')
            ref = "<Value>file:Mods/Shared.SC2Mod</Value>" if not n else ""
            (mod / "DocumentInfo").write_text(f"<DocInfo><Dependencies>{ref}</Dependencies></DocInfo>")
            (data / "UnitData.xml").write_bytes(b"<Catalog/>")
        self.unit = data / "UnitData.xml"
        stamp(self.db, self.root, self.mods)
        db = sqlite3.connect(self.db)
        db.executescript("""CREATE TABLE nodes(id TEXT, label TEXT, catalog_family TEXT, data TEXT);
            INSERT INTO nodes VALUES('object:Unit:Marine','Marine','Unit','{"label":"Marine"}');""")
        db.close()
        context = patch.multiple(query, ROOT=self.root, catalog_output_dir=lambda _: self.root)
        context.start()
        self.addCleanup(context.stop)
        self.session = Inputs(FakeWatch())
        self.parser = query.build_parser()
        self.argv = ["find", "Mar_ne"]

    def ask(self, **request):
        return execute(request or {"argv": self.argv}, self.parser, query.load_store,
                       query.dispatch, self.session, "en")

    def test_stats_order_refresh_and_strict(self):
        with sqlite3.connect(self.db) as db:
            db.executescript("""
                ALTER TABLE nodes ADD COLUMN kind TEXT;
                ALTER TABLE nodes ADD COLUMN source_classes TEXT;
                UPDATE nodes SET kind='catalog_object', source_classes='["Z"]';
                INSERT INTO nodes VALUES('b','B','Abil','{}','catalog_object','["A"]');
                INSERT INTO nodes VALUES('c','C',NULL,'{}','misc','["Z","A"]');
                CREATE TABLE edges(id INTEGER);
            """)
        db.close()
        result = self.ask(argv=["stats"])["results"]
        self.assertIn("Z=2, A=2", result[0]["stdout"])
        self.assertIn("Abil=1, Unit=1", result[0]["stdout"])
        if os.name == "nt" and self.session.stats_cache:
            with patch.object(query.SqliteCatalogStore, "stats", side_effect=AssertionError):
                self.assertEqual(self.ask(argv=["stats"])["results"], result)
        before = self.db.stat()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE nodes SET source_classes='[\"Y\"]' WHERE id='b'")
        db.close()
        os.utime(self.db, ns=(before.st_atime_ns, before.st_mtime_ns))
        fresh = self.ask(argv=["stats"])["results"]
        self.assertIn("Y=1", fresh[0]["stdout"])
        self.assertNotEqual(fresh, result)
        with patch.object(query, "_stats_revision", side_effect=AssertionError):
            self.assertEqual(self.ask(argv=["stats"], strict=True)["results"], fresh)
        self.session.reset()
        self.assertIsNone(self.session.stats_cache)

    def test_automatic_worker_revalidates_and_honors_strict(self):
        from sc2_graph_auto import Handler
        worker = Handler()
        self.addCleanup(worker.close)
        message = dict(op="query", language="en", auto=False, strict=False, locale=None, argv=self.argv)
        with patch.dict(worker.module["read_store"].__globals__,
                        ROOT=self.root, catalog_output_dir=lambda _: self.root):
            first = worker.handle(message)
            batch = worker.handle(dict(message, op="batch", payload=dict(batch=[self.argv, self.argv])))
            self.assertEqual(batch["results"], first["results"] * 2)
            self.assertTrue(batch["validation"]["build_id"])
            self.assertEqual(first["results"], self.ask()["results"])
            self.assertEqual(worker.handle(dict(message, strict=True))["validation"]["mode"], "strict")
            old = self.unit.stat()
            self.unit.write_bytes(b"<Changed/>")
            os.utime(self.unit, ns=(old.st_atime_ns, old.st_mtime_ns))
            with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
                worker.handle(dict(message, strict=True))

    def test_automatic_worker_does_not_publish(self):
        from sc2_graph_auto import Handler
        worker = Handler()
        self.addCleanup(worker.close)
        request = dict(op="query", language="en", auto=True, strict=False, locale=None, argv=self.argv)
        with patch.dict(worker.module["read_store"].__globals__,
                        ROOT=self.root, catalog_output_dir=lambda _: self.root, auto_context=lambda _: None):
            self.unit.write_bytes(b"<Edited/>")
            with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
                worker.handle(request)

    def test_first_request_confirms_files_and_rejects_changes(self):
        metrics = self.ask()["validation"]
        self.assertEqual(metrics["mode"], "full")
        self.assertGreater(metrics["reusable_paths"], 0)
        self.session.reset()
        self.unit.write_bytes(b"modified")
        with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
            self.ask()

    def test_first_request_falls_back_on_missing_directory_evidence(self):
        from sc2_catalog_inputs import read_manifest
        from types import SimpleNamespace
        with patch("sc2_graph_session.os.scandir", side_effect=PermissionError):
            known = self.session.prepare(SimpleNamespace(path=self.db), read_manifest(self.db), self.mods, False)
        self.assertEqual(known, {})
        self.assertEqual(self.ask(argv=self.argv, strict=True)["validation"]["reusable_paths"], 0)

    def test_batch_is_one_snapshot_and_closes(self):
        with patch.object(query, 'read_store', wraps=query.read_store) as read:
            result = self.ask(batch=[self.argv, ["find", "Marine"]])
            self.assertEqual(read.call_count, 1)
        self.assertEqual(result["results"][0], result["results"][1])
        self.assertIn("Marine", result["results"][0]["stdout"])
        self.assertEqual(self.ask()["validation"]["mode"], "incremental")
        self.db.rename(self.root / "retired.sqlite")

    def test_missed_signals_do_not_hide_add_remove_or_edit(self):
        self.ask()
        added = self.unit.with_name("Added.xml")
        added.write_text("<Catalog/>")
        with self.assertRaisesRegex(SystemExit, "Added.xml"):
            self.ask()
        added.unlink()
        self.ask()
        self.unit.write_bytes(b"changed")
        with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
            self.ask()
        self.unit.unlink()
        with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
            self.ask()

    def test_denied_metadata_never_reuses_previous_success(self):
        from sc2_catalog_inputs import changed_input, read_manifest
        from types import SimpleNamespace
        manifest = read_manifest(self.db)
        store = SimpleNamespace(path=self.db)
        self.session.prepare(store, manifest, self.mods, False)
        known = self.session.prepare(store, manifest, self.mods, False)
        self.assertIn(self.unit.as_posix(), known)
        original = Path.stat

        def denied(item, *args, **kwargs):
            if item == self.unit:
                raise PermissionError(str(item))
            return original(item, *args, **kwargs)

        with patch.object(Path, "stat", denied):
            paths = [Path(name) for name in manifest["files"]]
            self.assertEqual(changed_input(self.db, paths, known=known), self.unit)

    def test_strict_cannot_be_downgraded(self):
        self.ask()
        old = self.unit.stat()
        self.unit.write_bytes(b"<Changed/>")
        os.utime(self.unit, ns=(old.st_atime_ns, old.st_mtime_ns))
        with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
            self.ask(argv=self.argv, strict=True)
        with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
            execute({"argv": self.argv, "strict": False}, self.parser, query.load_store,
                    query.dispatch, self.session, "en", force_strict=True)

    def test_dependency_change_even_without_event(self):
        self.ask()
        (self.mods[0] / "DocumentInfo").write_text(
            "<DocInfo><Dependencies><Value>file:Mods/Missing.SC2Mod</Value></Dependencies></DocInfo>")
        with self.assertRaises(SystemExit):
            self.ask()

    def test_dirty_component_and_lost_watch(self):
        self.ask()
        watch = self.session.watch
        watch.events = [{self.unit.parent}]
        metrics = self.ask()["validation"]
        self.assertEqual(metrics["affected_components"], 1)
        self.assertEqual(metrics["reusable_paths"], 3)
        watch.events = [None]
        self.assertEqual(self.ask()["validation"]["mode"], "full")

    def test_mid_query_invalidation_reopens_or_rejects(self):
        self.ask()
        watch = self.session.watch
        watch.events = [set(), {self.unit.parent}]
        self.assertEqual(self.ask()["validation"]["retries"], 1)
        watch.events = [set(), {self.unit.parent}, set(), {self.unit.parent}]
        with self.assertRaisesRegex(ValueError, "stable inputs"):
            self.ask()

    def test_protocol_recovers_and_never_rebuilds(self):
        lines = ["invalid", '{"argv":["--allow-stale","find","x"]}', '{"batch":[]}',
                 '{"argv":["serve"]}', '{"id":35,"argv":["find","Marine"]}', '{"op":"stop"}']
        output = io.StringIO()
        with patch.object(query, "rebuild_command", side_effect=AssertionError()):
            serve(self.parser, query.load_store, query.dispatch, io.StringIO("\n".join(lines)), output)
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([r["ok"] for r in rows], [False] * 4 + [True])
        self.assertEqual(rows[-1]["id"], 35)

    def test_generation_switch_and_unavailable_watch(self):
        self.ask()
        manifest = self.db.with_name(self.db.name + ".inputs.json")
        data = json.loads(manifest.read_text(encoding="utf8"))
        data["build_id"] = "updated"
        manifest.write_text(json.dumps(data), encoding="utf8")
        with self.assertRaisesRegex(SystemExit, "build_id"):
            self.ask()
        db = sqlite3.connect(self.db)
        db.execute("UPDATE metadata SET value='updated' WHERE key='build_id'")
        db.commit()
        db.close()
        self.assertEqual(self.ask()["validation"]["mode"], "full")
        self.session.reset()
        with patch.object(self.session.watch, "bind"):
            for _ in range(2):
                metrics = self.ask()["validation"]
                self.assertEqual((metrics["mode"], metrics["reusable_paths"]), ("full", 0))

    def test_batch_drops_partial_output_on_error(self):
        stream = io.StringIO(json.dumps({"batch": [self.argv, ["show", "NoSuchObject"]]}))
        output = io.StringIO()
        serve(self.parser, query.load_store, query.dispatch, stream, output)
        response = json.loads(output.getvalue())
        self.assertFalse(response["ok"])
        self.assertNotIn("results", response)
        self.assertNotIn("object:Unit:Marine", response["error"])

    @unittest.skipUnless(os.name == "nt", "Windows notifications")
    def test_real_session_rechecks_dirty_dependency(self):
        self.session = Inputs()
        self.addCleanup(self.session.reset)
        self.assertEqual(self.ask()["validation"]["mode"], "full")
        # Windows can report setup writes after the first snapshot. A retry
        # correctly does a full check. Wait for a clean interval before editing.
        deadline = time.monotonic() + 3
        while self.ask()["validation"]["mode"] != "incremental":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        self.unit.write_bytes(b"invalidated")
        deadline = time.monotonic() + 3
        while self.unit.parent not in self.session.dirty:
            self.session.poll()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        with self.assertRaisesRegex(SystemExit, "UnitData.xml"):
            self.ask()

    @unittest.skipUnless(os.name == "nt", "Windows notifications")
    def test_real_idle_change_and_rearm(self):
        watch = DirectoryWatch()
        self.addCleanup(watch.close)
        watch.bind({self.unit.parent})
        for change in (lambda: self.unit.write_bytes(b"changed"), self.unit.unlink):
            change()
            deadline = time.monotonic() + 3
            while not watch.poll():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)
        watch.close()
        self.assertFalse(watch.handles)
