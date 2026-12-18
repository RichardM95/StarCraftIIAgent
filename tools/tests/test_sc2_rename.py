"""Exercise the public diagnostics and real staged publication in disposable projects."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc2
import sc2_diagnostics as diag
from sc2_archive import convert, restore, scan
from sc2_rename import manage, mappings, references, rename
from sc2_semantic import difference


class RenameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "suite"
        self.root.mkdir()
        self.maps = self.root.parent / "Maps"
        self.maps.mkdir()
        self.mod = self.root.parent / "Mods" / "Source.SC2Mod"
        self.data = self.mod / "Base.SC2Data/GameData/UnitData.xml"
        self.data.parent.mkdir(parents=True)
        self.data.write_bytes(b'<Catalog>\r\n<!-- Old -->\r\n<CUnit id="Old"/><CUnit id="OldSuffix"/>'
                              b'<CUnit id="Child" parent="Old"/><CAbilEffectInstant id="Old"/></Catalog>')
        (self.mod / "ComponentList.SC2Components").write_text(
            '<Components><DataComponent Type="info">DocumentInfo</DataComponent>'
            '<DataComponent Type="gada">GameData</DataComponent></Components>')
        (self.mod / "DocumentInfo").write_text("<DocInfo><Dependencies/></DocInfo>")
        self.config = dict(paths=dict(mods_dir=str(self.mod.parent), campaign_maps_dir=str(self.maps)),
                           project=dict(primary_mod=self.mod.name, source_mode="in_place"))
        self.config_path = self.root / "agent-config.json"
        self.config_path.write_text(json.dumps(self.config))
        self.mapping = self.root / "rename.tsv"
        manage(self.mapping, "Old=New", "CUnit", "Other.SC2Mod", None)

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sc2, "ROOT", self.root), redirect_stdout(out):
            code = sc2.main([*map(str, args), "--json"])
        return code, json.loads(out.getvalue())

    def test_map_formats(self):
        self.mapping.write_text("# comment\nold_id\tnew_id\ttable\tdependency\tstatus\n"
                                "Old\tNew\tCAbilEffectInstant\tOther\tdone\n")
        self.assertEqual(mappings(self.mapping)[0]["family"], "Abil")
        manage(self.mapping, "Shield=Guard", "CBehaviorBuff", None, None)
        manage(self.mapping, None, "Behavior", None, "Shield")
        self.assertEqual(mappings(self.mapping)[1]["status"], "done")
        self.assertTrue(self.mapping.read_text().startswith("# comment"))
        with self.assertRaises(ValueError):
            manage(self.mapping, "Old=Other", "Abil", None, None)
        self.mapping.write_text("table\told_id\tnew_id\nUnit\tOld\tNew\n")
        self.assertEqual(mappings(self.mapping)[0]["status"], "todo")

    def test_cli_preview_apply_restore(self):
        (self.mod / "Objects").write_text('<Objects><ObjectUnit Id="1" UnitType="Old"/></Objects>')
        (self.mod / "Triggers").write_text('<TriggerData><Param><ValueType Type="gamelink"/>'
                                          '<ValueGameType Type="Unit"/><Value>Old</Value></Param></TriggerData>')
        (self.mod / "MapScript.galaxy").write_text('"Old"')
        (self.mod / "PreloadAssetDB.txt").write_text('type="Unit" id="Old"\n')
        text = self.mod / "GameStrings.txt"
        text.write_bytes('Unit/Name/Old=文字<d ref="Unit,Old,LifeMax"/>\r\n'.encode())
        before = scan(self.mod)
        args = ["rename-id", "--mapping", self.mapping, "--target", self.mod]
        code, preview = self.cli(*args)
        self.assertEqual(code, 0, preview)
        self.assertEqual(scan(self.mod), before)
        token = preview["items"][0]["fingerprint"]
        code, result = self.cli(*args, "--apply", "--fingerprint", token)
        self.assertEqual(code, 0, result)
        report = result["items"][0]
        self.assertTrue(report["applied"])
        self.assertEqual(report["checks"][0]["new_current"], 6)
        self.assertIn(b'<!-- Old -->\r\n<CUnit id="New"/><CUnit id="OldSuffix"/>', self.data.read_bytes())
        self.assertIn('CAbilEffectInstant id="Old"', self.data.read_text())
        self.assertIn('Unit/Name/New=文字<d ref="Unit,New,LifeMax"/>', text.read_text(encoding="utf-8"))
        self.assertEqual((self.mod / "MapScript.galaxy").read_text(), '"Old"')
        restore(report["backup"], apply=True)
        self.assertEqual(scan(self.mod), before)

    def test_ability_and_actor(self):
        manage(self.mapping, "Old=Spell", "Abil", "", None)
        self.data.write_text('<Catalog><CUnit id="Old"><CardLayouts><LayoutButtons AbilCmd="Old,Execute"/>'
                             '</CardLayouts></CUnit><CAbilEffectInstant id="Old"/>'
                             '<CActorUnit id="X"><On Terms="Abil.Old.Start; UnitBirth.Old"/></CActorUnit>'
                             '<CUpgrade id="Up"><EffectArray Reference="Unit,Old,LifeMax"/></CUpgrade></Catalog>')
        preview, issues = rename(self.root, self.mod, self.mapping)
        self.assertFalse(issues, issues)
        report, issues = rename(self.root, self.mod, self.mapping, True, preview[0]["fingerprint"])
        self.assertFalse(issues, issues)
        self.assertTrue(report[0]["applied"])
        for part in ('Abil.Spell.Start; UnitBirth.New', 'AbilCmd="Spell,Execute"', 'Reference="Unit,New,LifeMax"'):
            self.assertIn(part, self.data.read_text())

    def test_guards(self):
        preview, issues = rename(self.root, self.mod, self.mapping)
        self.assertFalse(issues, issues)
        token = preview[0]["fingerprint"]
        self.data.write_bytes(self.data.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "stale"):
            rename(self.root, self.mod, self.mapping, True, token)
        self.data.write_text('<Catalog><CUnit id="Old"/><CUnit id="New"/></Catalog>')
        self.assertTrue(rename(self.root, self.mod, self.mapping)[1])
        self.config["project"].update(source_mode="workspace_copy", source_mod="Elsewhere.SC2Mod")
        self.config_path.write_text(json.dumps(self.config))
        with self.assertRaises(ValueError):
            rename(self.root, self.mod, self.mapping)

    def test_cross_component_and_scripts(self):
        other = self.maps / "Caller.SC2Map"
        other.mkdir()
        shutil.copy(self.mod / "ComponentList.SC2Components", other)
        (other / "DocumentInfo").write_text('<DocInfo><Dependencies><Value>file:Mods/Source.SC2Mod'
                                            '</Value></Dependencies></DocInfo>')
        (other / "Objects").write_text('<Objects><ObjectUnit UnitType="Old"/></Objects>')
        before = scan(self.mod)
        report, issues = rename(self.root, self.mod, self.mapping, True)
        self.assertTrue(issues)
        self.assertTrue(other.samefile(report[0]["callers"][0]["map"]))
        self.assertEqual(scan(self.mod), before)
        (self.mod / "Manual.galaxy").write_text('string id = "Old";')
        self.assertIn("manual reference", str(rename(self.root, self.mod, self.mapping)[1]))

    def test_missing_reference_despite_preexisting_new(self):
        other = self.root / "After.SC2Mod"
        (self.mod / "Objects").write_text('<Objects><ObjectUnit UnitType="New"/></Objects>')
        shutil.copytree(self.mod, other)
        (other / self.data.relative_to(self.mod)).write_text('<Catalog><CUnit id="New"/></Catalog>')
        rows, issues = references(self.mod, other, self.mapping)
        self.assertEqual(rows[0]["old_remaining"], 0)
        self.assertEqual(rows[0]["expected_minimum"], 2)
        self.assertIn("lost references", str(issues))

    def test_conflict_fields(self):
        self.data.write_text('<Catalog><CUnit id="A"><LifeMax value="1"/></CUnit>'
                             '<CUnit id="A"><LifeMax value="2"/></CUnit></Catalog>')
        row = next(diag.conflicts(diag.context(self.mod)))
        self.assertIn("LifeMax", row["changed_fields"])
        self.assertEqual(row["assessment"], "potential-conflict")

    def test_semantics(self):
        other = self.root / "After.SC2Mod"
        self.data.write_text('<Catalog><CUnit id="A"/><CUnit id="B"/></Catalog>')
        shutil.copytree(self.mod, other)
        (other / self.data.relative_to(self.mod)).write_text('<Catalog>\n<CUnit id="B"/> <CUnit id="A"/></Catalog>')
        self.assertTrue(diag.difference(self.mod, other))
        self.assertEqual(difference(self.mod, other), ([], []))
        for root, order in ((self.mod, ["1", "2"]), (other, ["2", "1"])):
            (root / "Triggers").write_text('<TriggerData><Element Id="F">' +
                "".join(f'<Action Id="{v}"/>' for v in order) + '</Element></TriggerData>')
            (root / "GameStrings.txt").write_text("\n".join(f"{v}={v}" for v in order))
            (root / "Manual.galaxy").write_text(order[0])
            (root / "asset.bin").write_bytes(bytes(map(int, order)))
        code, report = self.cli("diff-dep", "--semantic", "--baseline", self.mod, "--current", other)
        self.assertEqual(code, 0, report)
        self.assertEqual({i["kind"] for i in report["items"]}, {"xml", "galaxy", "binary"})
        (other / "Triggers").write_text("<broken")
        self.assertTrue(difference(self.mod, other)[1])

    def test_publication_failure_restores_original(self):
        before = scan(self.mod)
        plan, issues = rename(self.root, self.mod, self.mapping)
        self.assertFalse(issues, issues)
        move = Path.rename

        def fail_install(path, dest):
            if path.parent.name.startswith(".Source.SC2Mod.stage-") and dest == self.mod:
                raise OSError("simulated install failure")
            return move(path, dest)

        with patch.object(Path, "rename", fail_install):
            with self.assertRaisesRegex(OSError, "simulated"):
                rename(self.root, self.mod, self.mapping, True, plan[0]["fingerprint"])
        self.assertEqual(scan(self.mod), before)

    def test_unregistered_catalog_is_not_edited(self):
        sample = self.mod / "examples/example.xml"
        sample.parent.mkdir()
        sample.write_text('<Catalog><CUnit id="Sample" parent="Old"/></Catalog>')
        plan, issues = rename(self.root, self.mod, self.mapping)
        self.assertFalse(issues, issues)
        self.assertEqual(plan[0]["files"], 1)
        report, problems = rename(self.root, self.mod, self.mapping, True, plan[0]["fingerprint"])
        self.assertTrue(report[0]["applied"], problems)
        self.assertIn('parent="Old"', sample.read_text())

    def test_unconfirmed_dependency_and_cycles(self):
        info = self.mod / "DocumentInfo"
        for name in ("Absent", "Source"):
            info.write_text(f"<DocInfo><Dependencies><Value>file:Mods/{name}.SC2Mod</Value></Dependencies></DocInfo>")
            report, issues = rename(self.root, self.mod, self.mapping, True)
            self.assertTrue(issues, name)
            self.assertFalse(report[0]["applied"])

    def test_untyped_reference_and_mapping_change(self):
        manual = self.mod / "PreloadAssetDB.txt"
        manual.write_text("id=Old")
        self.assertIn("untyped preload", str(rename(self.root, self.mod, self.mapping)[1]))
        manual.write_text("id=Old type=Unit")
        plan, issues = rename(self.root, self.mod, self.mapping)
        self.assertFalse(issues, issues)
        self.mapping.write_text(self.mapping.read_text().replace("New", "Better"))
        with self.assertRaisesRegex(ValueError, "stale"):
            rename(self.root, self.mod, self.mapping, True, plan[0]["fingerprint"])

    def test_dependency_order_and_localized_values(self):
        other = self.root / "After.SC2Mod"
        shutil.copytree(self.mod, other)
        for root, values in ((self.mod, ["X", "Y"]), (other, ["Y", "X"])):
            (root / "DocumentInfo").write_text("<DocInfo><Dependencies>" +
                "".join(f"<Value>{v}</Value>" for v in values) + "</Dependencies></DocInfo>")
            (root / "GameStrings.txt").write_text("Unit/Name/Old=" + values[0])
        rows, problems = difference(self.mod, other)
        self.assertFalse(problems)
        self.assertEqual({r["kind"] for r in rows}, {"xml", "strings"})
        self.assertEqual(rows[1]["fields"][0]["field"], "Unit/Name/Old")

    def test_grouped_json_and_invalid_mapping(self):
        path = self.root / "mapping.json"
        path.write_text(json.dumps({"id_mapping": {"A": {"Unit:Old": "A1"}, "B": {"Unit:Old": "B1"}}}))
        self.assertEqual(len(mappings(path)), 2)
        with self.assertRaisesRegex(ValueError, "Conflicting mapping"):
            rename(self.root, self.mod, path)
        path.write_text('{"id_mapping":[]}')
        code, report = self.cli("rename-map", "--mapping", path)
        self.assertEqual((code, report["status"]), (2, "error"))

    def test_archive(self):
        output = self.root / "Packed.SC2Mod"
        convert("pack", self.mod, output=output, apply=True)
        self.assertEqual(difference(self.mod, output), ([], []))
        self.data.write_text('<Catalog><CUnit id="Changed"/></Catalog>')
        rows, problems = difference(output, self.mod)
        self.assertFalse(problems)
        self.assertEqual(rows[0]["kind"], "xml")
