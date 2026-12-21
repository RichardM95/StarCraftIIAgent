from __future__ import annotations

import os
os.environ["SC2AGENT_UI_LANGUAGE"] = "en"

import argparse
import json
import importlib.util
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from index_fixture import stamp
from sc2_catalog_inputs import (catalog_xml_inputs, changed_input, index_inputs, inventory,
                                manifest_path, read_manifest, save_manifest)

SPEC = importlib.util.spec_from_file_location("catalog_query_freshness_tool", TOOLS / "sc2-catalog-query.py")
assert SPEC and SPEC.loader
QUERY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(QUERY)


class CatalogFreshnessTests(unittest.TestCase):
    def test_only_equivalent_edges_keep_the_previous_order(self):
        from contextlib import closing
        schema = ("CREATE TABLE edges(id INTEGER PRIMARY KEY, source TEXT, target TEXT, type TEXT,"
                  " evidence TEXT, source_file TEXT, source_class TEXT)")
        insert = "INSERT INTO edges VALUES (?, 'A', 'B', 'event', ?, 'unit.xml', 'local')"
        with tempfile.TemporaryDirectory() as tmp:
            previous = Path(tmp) / "previous.sqlite"
            with closing(sqlite3.connect(previous)) as old, old:
                old.execute(schema)
                old.executemany(insert, [(1, "Stop"), (3, "Start"), (4, "Start")])
            for evidence, same in [(("Start", "Start", "Stop"), True),
                                   (("Stop", "Start", "Stop"), False),
                                   (("Start", "Stop"), False),
                                   (("Start", "Changed", "Stop"), False)]:
                with closing(sqlite3.connect(":memory:", uri=True)) as db, db:
                    db.execute(schema)
                    rows = list(enumerate(evidence, 1))
                    db.executemany(insert, rows)
                    self.assertEqual(QUERY.preserve_edge_order(db, previous), same)
                    self.assertEqual(db.execute("SELECT id,evidence FROM edges ORDER BY id").fetchall(),
                                     [(1, "Stop"), (3, "Start"), (4, "Start")] if same else rows)

    def test_export_tree_and_parallel_localizations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mods = [root / f"Test{i}.SC2Mod" for i in range(5)]
            for mod in mods:
                mod.mkdir()
            exports = root / "DataEditorXML/SC2GameDataComponents"
            nested = exports / "A/gAmEdAtA/sub/UnitData.XML"
            nested.parent.mkdir(parents=True)
            nested.touch()
            (exports / "other.xml").touch()
            (nested.parent / ".xml").touch()
            self.assertEqual(catalog_xml_inputs(root, mods), [nested])
            strings = mods[-1] / "enUS.SC2Data/LocalizedData/GameStrings.txt"
            strings.parent.mkdir(parents=True)
            strings.touch()
            self.assertIn(strings, index_inputs(root, mods))
            new = exports / "new/GameData/Effect.xml"
            new.parent.mkdir(parents=True)
            new.touch()
            nested.unlink()
            strings.unlink()
            self.assertEqual(catalog_xml_inputs(root, mods), [new])
            self.assertNotIn(strings, index_inputs(root, mods))

    def test_manifest_detects_added_and_removed_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mod = root / "Main.SC2Mod"
            game_data = mod / "Base.SC2Data" / "GameData"
            game_data.mkdir(parents=True)
            first = game_data / "UnitData.xml"
            first.write_text("<Catalog/>", encoding="utf-8")
            index = root / "catalog.sqlite"
            index.touch()
            files = index_inputs(root, [mod])
            save_manifest(index, inventory(files))
            self.assertIsNone(changed_input(index, files))
            added = game_data / "EffectData.xml"
            added.write_text("<Catalog/>", encoding="utf-8")
            self.assertEqual(added, changed_input(index, index_inputs(root, [mod])))
            added.unlink()
            first.unlink()
            self.assertEqual(first, changed_input(index, index_inputs(root, [mod])))

    def test_manifest_hash_detects_same_size_restored_timestamp_edit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "UnitData.xml"
            source.write_text("<Catalog/>", encoding="utf-8")
            index = root / "catalog.sqlite"
            index.touch()
            save_manifest(index, inventory([source]))
            before = source.stat()
            source.write_text("<Catxlog/>", encoding="utf-8")
            os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertIsNone(changed_input(index, [source]))
            self.assertEqual(source, changed_input(index, [source], verify_hashes=True))

    def test_batch_preserves_order_and_strict_content_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            index = root / "catalog.sqlite"
            files = [root / f"entry-{i:03}.xml" for i in range(160)]
            for item in files:
                item.write_bytes(b"ab")
            save_manifest(index, inventory(files))
            files.reverse()
            self.assertIsNone(changed_input(index, files, verify_hashes=True))
            for item in (files[0], files[-1]):
                before = item.stat()
                item.write_bytes(b"cd")
                os.utime(item, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertIsNone(changed_input(index, files))
            self.assertEqual(changed_input(index, files, verify_hashes=True), files[-1])
            files[-2].unlink()
            self.assertEqual(changed_input(index, files), files[-2])
            self.assertEqual(changed_input(index, files[:-2] + files[-1:]), files[-2])
            added = root / "000.xml"
            added.touch()
            self.assertEqual(changed_input(index, files + [added]), added)

    def test_manifest_replacement_during_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            index = root / "catalog.sqlite"
            item = root / "item"
            item.write_bytes(b"value")
            files = inventory([item])
            save_manifest(index, files, build_id="before")
            expected = read_manifest(index)
            self.assertIsNone(changed_input(index, [item], expected_manifest=expected))

            def publish(path):
                save_manifest(index, files, build_id="after")
                return files[path.resolve().as_posix()]["sha256"]

            with patch("sc2_catalog_inputs.file_digest", side_effect=publish):
                self.assertEqual(changed_input(index, [item], verify_hashes=True,
                                               expected_manifest=expected), manifest_path(index))
            manifest_path(index).unlink()
            self.assertEqual(changed_input(index, [item], expected_manifest=expected), manifest_path(index))

    def test_research_inventory_keeps_all_files_and_rejects_escape(self):
        from sc2_official import MANIFEST
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            cache = root / "official"
            mod = cache / "mods/core.sc2mod"
            xml = mod / "base.sc2data/gamedata/test.xml"
            xml.parent.mkdir(parents=True)
            xml.write_text("<Catalog/>", encoding="utf-8")
            other = cache / "extra.txt"
            other.touch()
            names = {f"unused/n{i}": {} for i in range(128)}
            names[xml.relative_to(cache).as_posix()] = {}
            names[other.name] = {}
            manifest = cache / MANIFEST
            data = {"files": names, "identity": {"install": str(root)}}
            manifest.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(catalog_xml_inputs(root, [mod], official_research=True), [xml])
            paths = index_inputs(root, [mod], official_research=True)
            self.assertEqual(paths.count(xml), 1)
            self.assertIn(other, paths)
            self.assertIn(manifest, paths)
            names["../outside"] = {}
            manifest.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unsafe cache path"):
                index_inputs(root, [mod], official_research=True)

    def test_changed_catalog_blocks_default_query_but_allows_historical_view(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / "catalog.sqlite"
            sqlite3.connect(database).close()
            mod = root / "Main.SC2Mod"
            game_data = mod / "Base.SC2Data" / "GameData"
            game_data.mkdir(parents=True)
            catalog = game_data / "UnitData.xml"
            catalog.write_text('<Catalog><CUnit id="Marine"/></Catalog>', encoding="utf-8")
            stamp(database, root, [mod], recursive=False)
            os.utime(database, (1000, 1000))
            os.utime(catalog, (2000, 2000))
            args = argparse.Namespace(db=str(database), graph=str(root / "graph.json"), allow_stale=False, allow_incomplete_dependencies=True)
            with (
                patch.object(QUERY, "ROOT", root),
                patch.object(QUERY, "DEFAULT_DB", database),
                patch.object(QUERY, "find_project_mods", return_value=[mod]),
                patch.object(QUERY, "load_project_config", return_value={"project": {"resolve_dependencies_recursive": False}}),
            ):
                initial_store = QUERY.SqliteCatalogStore(database)
                self.assertEqual(catalog, QUERY.stale_default_index_input(initial_store, allow_incomplete_dependencies=True))
                initial_store.close()
                with self.assertRaises(SystemExit):
                    QUERY.load_store(args)
                args.allow_stale = True
                store = QUERY.load_store(args)
                store.close()
                graph = root / "json" / "graph.json"
                graph.parent.mkdir()
                graph.write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
                os.utime(graph, (1000, 1000))
                args.db = str(root / "missing.sqlite")
                args.graph = str(graph)
                with patch.object(QUERY, "DEFAULT_GRAPH", graph):
                    args.allow_stale = False
                    with self.assertRaises(SystemExit):
                        QUERY.load_store(args)


if __name__ == "__main__":
    unittest.main()
