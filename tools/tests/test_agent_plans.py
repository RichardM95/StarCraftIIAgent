"""Regression coverage for task plans and project-scoped cache reuse."""
from pathlib import Path
from unittest.mock import patch
import json
import sqlite3
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import sc2
from sc2_route import route
from sc2_catalog_inputs import carry_partitions, save_manifest, read_manifest, manifest_context


class TaskPlans(unittest.TestCase):
    def test_semantic_supplements(self):
        for query in ("factory", "refactor", "bankruptcy"):
            self.assertEqual(route(query)["tasks"], [])
        for query, task in [("修改陆战队员的生命值", "catalog.field"), ("修改按钮说明文字", "text.anchors"),
                            ("帮我检查智能体的规则技能", "agent.audit"), ("给单位换一个肖像", "portrait"),
                            ("跨关恢复", "bank"), ("Actor表现", "actor"), ("单位迁移", "unit.migration")]:
            self.assertIn(task, route(query)["tasks"])
        self.assertFalse(route("修改技能冷却", ["catalog.id"])["write_authorized"])

    def test_route_only_and_risk_checks(self):
        args = sc2.parser().parse_args(["start", "--route-only", "--intent", "change", "--risk",
                                         "irreversible", "--task", "bank", "--task", "boss"])
        with patch.object(sc2.diag, "location", side_effect=AssertionError):
            rows, problems = sc2.inspect(args)
        self.assertFalse(problems)
        plan = rows[0]["route"]
        self.assertEqual(plan, route("", ["bank", "boss"], intent="change", risks=["irreversible"]))
        self.assertTrue(plan["approval_required"])
        self.assertEqual(len(plan["required_checks"]), 6)
        self.assertEqual(plan["checks"], [i["rule"] for i in plan["required_checks"]])
        self.assertIn("coverage --target", plan["required_checks"][0]["command"])
        self.assertFalse(route("智能体审查", risks=["shared"])["prepare_graph"])
        self.assertTrue(route("数值推演")["prepare_graph"])

    def test_prerequisites_and_cycles(self):
        from sc2_route import expand_tasks
        self.assertEqual(route("", ["mechanism.validate"])["tasks"],
                         ["mechanism.solve", "mechanism.validate"])
        with self.assertRaisesRegex(ValueError, "cyclic"):
            expand_tasks({"a": {"requires": ["b"]}, "b": {"requires": ["a"]}}, {"a"})

    def test_registry_faults(self):
        import runpy
        api = runpy.run_path(str(TOOLS / "audit-skill-frontmatter.py"))
        root = TOOLS.parent / "skills"
        files = api["find_skill_files"](root)
        original = Path.read_text
        data = json.loads((TOOLS.parent / "integrations/CAPABILITIES.json").read_bytes())
        data["workflows"]["sc2-graph"] = data["workflows"]["sc2-bank-system"]
        data["routes"].append(data["routes"][0])
        data["routes"][1].update(depth="wrong", rule="missing", command="graph imaginary --help")
        def fixture(path, *args, **kwargs):
            if path.name == "CAPABILITIES.json":
                return json.dumps(data)
            return original(path, *args, **kwargs)
        with patch.object(Path, "read_text", fixture):
            errors = str(api["check_registry_consistency"](root, files))
        for expected in ("expected skills/sc2-graph", "duplicate task", "invalid depth",
                         "unknown rule", "unknown graph command"):
            self.assertIn(expected, errors)

    def test_pending_evidence_never_passes(self):
        args = sc2.parser().parse_args(["start", "--verify-plan", "--task", "impact"])
        rows, problems = sc2.inspect(args)
        self.assertTrue(problems)
        self.assertFalse(rows[0]["route"]["verified"])
        self.assertEqual(rows[0]["route"]["blocking_reasons"], ["sc2_graph_impact"])

    def test_fast_path_keeps_explicit_scope_local(self):
        import sc2_graph_auto as auto
        with patch.object(auto, "request", return_value=None) as call:
            for flag in ("--db", "--project-id", "--allow-stale", "--help", "--no-service"):
                self.assertIsNone(auto.fast_query(["--ui-language", "en", flag, "find", "X"]))
            call.assert_not_called()
            self.assertFalse(auto.fast_query(["--ui-language", "en", "--verify-input-hashes",
                                              "--no-auto-rebuild", "find", "X"]))
            self.assertTrue(call.call_args.args[0]["strict"])
            self.assertFalse(call.call_args.args[0]["auto"])


class PartitionTests(unittest.TestCase):
    def test_partition_ownership_and_manifest_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            old = root / "old.sqlite"
            sel = dict(primary="Main")
            dep = dict(status="complete", problems=[])
            files = {"unit": dict(sha256="a")}
            save_manifest(old, files, selection=sel, dependencies=dep, build_id="a")
            token = manifest_context.set({})
            try:
                first = read_manifest(old)
                self.assertIs(first, read_manifest(old))
                save_manifest(old, files, selection=sel, dependencies=dep, build_id="b")
                self.assertEqual(read_manifest(old)["build_id"], "b")
            finally:
                manifest_context.reset(token)
            db = sqlite3.connect(old)
            db.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO metadata VALUES('build_id','b');
                CREATE TABLE manifest(value TEXT);
                CREATE TABLE owner(id text primary key, ord integer,sig text,data blob,cycle integer);
                CREATE TABLE link(dest text,src text,primary key(src,dest)) without rowid;
                CREATE INDEX incoming ON link(dest,src);
                INSERT INTO link VALUES('target','source');
            """)
            db.close()
            for i, (scope, current, expected) in enumerate([
                    (sel, files, ["references"]), (dict(primary="Other"), files, []),
                    (sel, {"unit": dict(sha256="b")}, [])]):
                stage = root / f"{i}.sqlite"
                db = sqlite3.connect(stage)
                db.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT)")
                self.assertEqual(carry_partitions(old, stage, scope, current, dep), expected)
                if expected:
                    self.assertEqual(db.execute("select * from link").fetchall(), [("target", "source")])
                    self.assertEqual(json.loads(db.execute("select value from metadata").fetchone()[0]), ["inventory"])
                else:
                    self.assertIsNone(db.execute("select 1 from sqlite_master where name='link'").fetchone())
                db.close()
