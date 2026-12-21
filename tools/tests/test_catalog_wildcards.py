"""Regression checks for indexed LIKE, result order and post-match filters."""
import json
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from sc2_catalog_inputs import candidate_grams, index_substrings

QUERY = runpy.run_path(str(TOOLS / "sc2-catalog-query.py"))
Store = QUERY["SqliteCatalogStore"]


class CatalogWildcardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "catalog.sqlite"
        db = sqlite3.connect(path)
        try:
            db.executescript("""
                CREATE TABLE nodes(id TEXT PRIMARY KEY, label TEXT, catalog_family TEXT,
                                   kind TEXT, source_classes TEXT, data TEXT);
                CREATE INDEX idx_nodes_family ON nodes(catalog_family);
                CREATE INDEX idx_nodes_label ON nodes(label COLLATE NOCASE,id,catalog_family);
            """)
            for nid, label, family, kind, sources in [
                ("x:Marine", "Marine", "Unit", "object", ["base"]),
                ("z:marine", "Other", "UNIT", "object", ["local"]),
                ("short", "MarXne", "unit", "object", ["local_mod"]),
                ("a", "Mar海ne", "Unit", "asset", ["local"]),
                ("mar", "abc", "Effect", "object", []),
                ("quoted", 'a"b_xyz', None, "asset", []),
                ("cross:abc", "def", None, "asset", []),
                ("suffix%abc", "other", None, "asset", []),
                ("long:key", "Key", "Other", "object", []),
                ("z:key", "Key", "Other", "asset", []),
                ("literal", "m_r%", "Unit", "asset", []),
            ]:
                db.execute("INSERT INTO nodes VALUES (?,?,?,?,?,?)",
                           (nid, label, family, kind, json.dumps(sources),
                            json.dumps(dict(kind=kind, source_classes=sources))))
            index_substrings(db)
            db.commit()
        finally:
            db.close()
        self.store = Store(path)
        self.addCleanup(self.store.close)

    def test_literal_runs(self):
        self.assertEqual(candidate_grams('%abc_d%abc%def'), '"abc" AND "def"')
        self.assertEqual(candidate_grams('a"b_'), '"a""b"')
        for q in ('a_n', '%tr', 'abc\0', '海abc'):
            self.assertIsNone(candidate_grams(q))
        self.assertEqual(candidate_grams('%'.join(f'{n:03}' for n in range(100))).count(' AND '), 23)

    def test_like_recheck_and_order(self):
        s = self.store
        for indexed in (s.has_grams, False):
            s.has_grams = indexed
            self.assertEqual(s.find_candidates('mar_ne'), ['a', 'short', 'x:Marine', 'z:marine'])
            self.assertEqual(s.find_candidates('%abc'), ['suffix%abc', 'mar', 'cross:abc'])
            self.assertEqual(s.find_candidates('abc%def'), [])
            self.assertEqual(s.find_candidates('%a"b%xyz'), ['quoted'])
            self.assertEqual(s.find_candidates('海_'), ['a'])
            self.assertEqual(s.find_candidates('MARINE'), ['x:Marine'])
            self.assertEqual(s.find_filtered('m_r%', None, 'object', None), [])
            self.assertEqual(s.find_filtered('Marine', None, None, 'local'), [])

    def test_unicode_tie_filters_the_original_winner(self):
        winner, = self.store.find_candidates("key")
        kind = self.store.get_node(winner)["kind"]
        self.assertEqual(self.store.find_filtered("key", None, kind, None), [winner])
        other = "asset" if kind == "object" else "object"
        self.assertEqual(self.store.find_filtered("key", None, other, None), [])

    def test_family_and_metadata(self):
        s = self.store
        for indexed in (True, False):
            s.has_family_index = indexed
            with patch.object(s, 'get_node', side_effect=AssertionError('per-hit lookup')):
                self.assertEqual(s.find_filtered('mar_ne', 'uNit', 'object', 'local'), ['z:marine'])
                self.assertEqual(s.find_filtered('mar_ne', None, None, 'local'), ['a', 'z:marine'])
                self.assertEqual(s.find_candidates('a_i', 'unit'), ['x:Marine', 'z:marine'])
                self.assertEqual(s.find_candidates('%ar%', 'Effect'), ['mar'])
                self.assertEqual(s.find_candidates('%', 'absent'), [])

    def test_short_filtered_and_grouped_stats(self):
        s = self.store
        for kind, source in (("object", None), (None, "local"), ("object", "local")):
            expected = QUERY["CatalogStore"].find_filtered(s, "%ne", None, kind, source)
            self.assertEqual(s.find_filtered("%ne", None, kind, source), expected)
        s.conn.close()
        s.conn = sqlite3.connect(s.path)
        s.conn.row_factory = sqlite3.Row
        s.conn.execute("CREATE TABLE edges(id TEXT)")
        s.conn.execute("UPDATE nodes SET source_classes=? WHERE id=?", (json.dumps(["base", "local"]), "a"))
        self.assertEqual(list(s.stats()[-1].items()), [("base", 2), ("local", 2), ("local_mod", 1)])

    def test_stats_ties_preserve_sqlite_group_order(self):
        s = self.store
        s.conn.close()
        s.conn = sqlite3.connect(s.path)
        s.conn.execute("CREATE TABLE edges(id TEXT)")
        s.conn.execute("DELETE FROM nodes")
        for family in ("Z", None, "A"):
            s.conn.execute("INSERT INTO nodes(kind, catalog_family, source_classes) VALUES(?,?,?)",
                           ("catalog_object", family, json.dumps([str(family)])))
        nodes, edges, kinds, families, sources = s.stats()
        self.assertEqual((nodes, edges, kinds), (3, 0, {"catalog_object": 3}))
        self.assertEqual(list(families), [None, "A", "Z"])
        self.assertEqual(list(sources), ["Z", "None", "A"])

    def test_query_summary_scope(self):
        from types import SimpleNamespace
        from sc2_official import graph_summaries
        scope = QUERY["query_summaries"]
        args = SimpleNamespace(db=None, graph=None, verify_input_hashes=False)
        with scope(args, self.store):
            self.assertIsInstance(graph_summaries.get(), dict)
        self.assertIsNone(graph_summaries.get())
        for field in ("verify_input_hashes", "db", "graph"):
            with patch.object(args, field, True), scope(args, self.store):
                self.assertIsNone(graph_summaries.get())
