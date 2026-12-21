"""Offline tests for the SC2 router and component reports."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc2
import sc2_diagnostics as diag


class Reports(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def mod(self, name, xml):
        root = self.root / (name + ".SC2Mod")
        data = root / "Base.SC2Data/GameData"
        data.mkdir(parents=True)
        (data / "UnitData.xml").write_text("<Catalog>" + xml + "</Catalog>")
        (root / "DocumentInfo").write_text("<DocInfo><Dependencies/></DocInfo>")
        (root / "ComponentList.SC2Components").write_text(
            '<Components><DataComponent Type="info">DocumentInfo</DataComponent>'
            '<DataComponent Type="gada">GameData</DataComponent></Components>')
        return root

    def test_copy_does_not_fall_back(self):
        self.mod("Installed", "")
        config = dict(paths=dict(mods_dir=str(self.root)),
                      project=dict(primary_mod="Installed.SC2Mod", source_mode="workspace_copy"))
        with patch.object(diag, "load_project_config", return_value=config):
            self.assertFalse(diag.location(self.root / "suite")["ready"])

    def test_router(self):
        with patch.object(sc2.subprocess, "call", return_value=7) as call:
            self.assertEqual(sc2.main(["graph", "query", "--help"]), 7)
            self.assertEqual(call.call_args.args[0][-1], "--help")
            self.assertEqual(sc2.main(["check", "--change", "docs"]), 7)
            self.assertIn("docs", call.call_args.args[0])

    def test_lookup_before_ledger_exists(self):
        args = sc2.parser().parse_args(["start", "--query", "Galaxy 调用链"])
        with patch.object(diag, "location", return_value=dict(ready=True, data=self.root)):
            rows, problems = sc2.inspect(args)
        self.assertEqual(problems, ["issue ledger unavailable"])
        self.assertEqual(rows[0]["checks"], [dict(rule="sc2_graph_trace", skill="sc2-graph",
                                                command="python tools/sc2.py graph trace --help")])
        self.assertEqual(sc2.suggested_checks("GUI")[0]["rule"], "trigger.coverage")
        self.assertEqual(sc2.suggested_checks("command card")[0]["rule"], "cards.effective")
        self.assertEqual(sc2.suggested_checks("地形寻路")[0]["skill"], "sc2-terrain-editing")
        self.assertEqual(sc2.suggested_checks("攻击波")[0]["rule"], "wave.scaling")
        self.assertEqual(sc2.suggested_checks("skill frontmatter")[0]["rule"], "skills.metadata")
        self.assertEqual(sc2.suggested_checks("文档链接")[0]["rule"], "docs.links")
        self.assertEqual(sc2.suggested_checks("Actor 表现事件")[0]["skill"], "sc2-actor-system")
        self.assertEqual(sc2.suggested_checks("Bank 跨关恢复")[0]["skill"], "sc2-bank-system")
        self.assertEqual(sc2.suggested_checks("肉鸽商店刷新")[0]["skill"], "sc2-roguelike-mechanics")
        self.assertEqual(sc2.suggested_checks("单位迁移")[0]["skill"], "sc2-unit-migration")
        with self.assertRaises(SystemExit):
            sc2.parser().parse_args(["start", "--risk", "invalid_risk"])

    def test_intent_composition(self):
        for query, rules in [
            ("修改技能冷却时间", {"catalog.id"}),
            ("给技能换图标", {"sc2_graph_search"}),
            ("修改技能说明和命令卡", {"cards.effective", "text.anchors"}),
            ("检查 SKILL.md 元数据", {"skills.metadata"}),
            ("调整触发器并检查改动影响", {"trigger.coverage", "sc2_graph_impact"}),
        ]:
            self.assertEqual({x["rule"] for x in sc2.suggested_checks(query)}, rules)

    def test_registered_topics(self):
        registry = json.loads((sc2.ROOT / "integrations/CAPABILITIES.json").read_bytes())
        paths = {p.relative_to(sc2.ROOT).as_posix() for p in (sc2.ROOT / "skills").rglob("SKILL.md")}
        self.assertEqual(paths, set(registry["workflows"].values()))
        refs = set()
        for topic in registry["topics"].values():
            self.assertIn(topic["skill"], registry["workflows"])
            index = sc2.ROOT / topic["index"]
            self.assertTrue(index.is_file())
            self.assertEqual({p.relative_to(sc2.ROOT).as_posix() for p in (index.parent / "references").glob("*.md")},
                             set(topic["references"]))
            refs.update(topic["references"])
        self.assertGreaterEqual(len(refs), 77)

    def test_graph_commands_stay_distinct(self):
        with patch.object(sc2.subprocess, "call", return_value=7) as call:
            self.assertEqual(sc2.main(["graph", "impact", "--help"]), 7)
            self.assertEqual(call.call_args.args[0][1:], [str(sc2.TOOLS / "sc2-local.py"),
                                                        "graph", "impact", "--help"])
            self.assertEqual(sc2.main(["graph", "index", "--help"]), 7)
            self.assertEqual(Path(call.call_args.args[0][1]).name, "build-sc2-catalog-graph.py")

    def test_closure(self):
        path = self.mod("Example", '<CUnit id="A"><AbilArray Link="Build"/></CUnit>'
                        '<CUnit id="B" parent="A"/><CAbilBuild id="Build"/>')
        ctx = diag.context(path)
        rows, issues = diag.closure(ctx, "B", 20)
        self.assertIn("Abil:Build", [row["id"] for row in rows], issues)
        self.assertTrue(diag.closure(ctx, "Missing", 1)[1])
        self.assertTrue(diag.closure(ctx, "B", 1)[1])

    def test_layers(self):
        path = self.mod("Layers", '<CUnit id="A" parent="X"/><CUnit id="A" parent="Y"/>')
        self.assertEqual(next(diag.conflicts(diag.context(path)))["kind"], "redirected")

    def test_partial_parent_and_locale(self):
        path = self.mod("Orphan", '<CUnit id="B" parent="Missing"/>')
        _, issues = diag.closure(diag.context(path), "B", 10)
        self.assertIn("missing_parent", str(issues))
        (path / "ComponentList.SC2Components").write_text(
            '<Components><DataComponent Type="text" Locale="enUS">GameText</DataComponent>'
            '<DataComponent Type="text" Locale="Base">GameText</DataComponent></Components>')
        _, problems = diag.doctor(self.root, "deliverable", path, self.root, [])
        self.assertIn("missing locale: enUS", problems)
        self.assertNotIn("missing locale: Base", problems)

    def test_mapping_and_diff(self):
        base = self.mod("Base", '<CUnit id="Old"/>')
        now = self.mod("Current", '<CUnit id="New"/>')
        for root in [base, now]:
            (root / "Triggers").write_text('<Root><Param><ValueType Type="gamelink"/><ValueGameType Type="Unit"/>'
                                           '<Value>New</Value></Param></Root>')
        (now / "MapScript.galaxy").write_text('"Old"')
        path = self.root / "map.tsv"
        path.write_text("table\told_id\tnew_id\tdependency\nUnit\tOld\tNew\tBase\n")
        before = diag.inventory(now)
        rows, _ = diag.references(base, now, path)
        self.assertEqual(rows[0]["new_before"], 1)
        self.assertEqual(rows[0]["script_files_advisory"], 1)
        self.assertFalse(rows[0]["missing_local_definition"])
        self.assertEqual({r["change"] for r in diag.difference(base, now)}, {"modified", "added"})
        mapping = self.root / "map.json"
        mapping.write_text(json.dumps({"id_mapping": {"Base": {"Unit:Old": "Absent"}}}))
        self.assertTrue(diag.references(base, now, mapping)[0][0]["missing_local_definition"])
        self.assertEqual(diag.inventory(now), before)

    def test_find_id_layers_custom_catalog_and_case(self):
        self.mod("Base", '<CUnit id="Same"/><CButton id="Same"/>')
        target = self.mod("Current", '<CUnit id="Same" parent="Parent"/><CUnit id="same"/>')
        (target / "DocumentInfo").write_text(
            "<DocInfo><Dependencies><Value>file:Mods/Base.SC2Mod</Value></Dependencies></DocInfo>")
        base = target / "Base.SC2Data"
        (base / "GameData.xml").write_text('<Includes><Catalog path="Extras.xml"/></Includes>')
        (base / "Extras.xml").write_text('<Catalog><CUnit id="Extra"/></Catalog>')
        before = diag.inventory(target)
        rows, issues = diag.find_id(target, self.root, ["Same", "Extra"], "Unit")
        self.assertFalse(issues)
        self.assertEqual([(r["id"], r["local"]) for r in rows],
                         [("Same", False), ("Same", True), ("Extra", True)])
        self.assertEqual(rows[1]["parent"], "Parent")
        self.assertEqual(diag.inventory(target), before)
        (base / "Extras.xml").write_text("<Catalog>")
        rows, issues = diag.find_id(target, self.root, ["Same"])
        self.assertEqual(len(rows), 3)
        self.assertTrue(issues)

    def test_record_filter_and_fenced_examples(self):
        path = self.root / "issues.md"
        path.write_text("### ISSUE-001: Earlier\n- **Status:** reported\n"
                        "~~~\n### ISSUE-FAKE: Example\n- **Status:** source fixed\n~~~\n"
                        "### ISSUE-KRG-A：菜单\n- **Status:** static validation passed\n"
                        "- **Validation Route:** offline\n- **Observed:** PassiveBack\n"
                        "## Issue Template\n### ISSUE-999: Ignore", encoding="utf-8")
        self.assertEqual(len(sc2.records(path)), 2)
        row, = sc2.records(path, "passiveback", "static validation passed")
        self.assertEqual((row["line"], row["route"]), (7, "offline"))
        self.assertEqual(sc2.records(path, status="reported")[0]["id"], "ISSUE-001")
