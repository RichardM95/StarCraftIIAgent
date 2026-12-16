"""Module-level tests for the devkit port.

Every test here was inline in the Rust crate (`#[cfg(test)] mod tests`) and is
ported with the same fixture and the same assertion, so the port can be diffed
against the original module by module.
"""

import os

os.environ["SC2AGENT_UI_LANGUAGE"] = "en"

import struct
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from devkit import (DevkitError, catalog, closure, deps, doctor, drift, edit, galaxy, locale,
                    map as sc2map, mpq, rename, renamemap, triggers)


def write(directory, name, body):
    """Write an exact-bytes file inside a fixture tree, creating parent directories.

    `write_bytes` keeps the fixture byte-exact on Windows, where `write_text` would
    turn every `\\n` into `\\r\\n`.
    """
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    return path


class FixtureMixin:
    def tmp(self, tag):
        """A fresh temp directory per test, hermetic across runs and platforms."""
        handle = tempfile.TemporaryDirectory(prefix=f"sc2cat-test-{tag}-")
        self.addCleanup(handle.cleanup)
        return Path(handle.name)


class CatalogTests(FixtureMixin, unittest.TestCase):
    def test_top_level_rows_carry_type_and_id(self):
        d = self.tmp("basic")
        write(d, "UnitData.xml", '<Catalog>\n'
                                 '    <CUnit id="Marine"><LifeMax value="45"/></CUnit>\n'
                                 '    <CUnit id="Zealot"/>\n'
                                 '</Catalog>')
        entries = catalog.scan(d)
        self.assertEqual(len(entries), 2)
        self.assertEqual((entries[0].kind, entries[0].id), ("CUnit", "Marine"))
        self.assertEqual(entries[1].id, "Zealot")
        # Nested child elements must not be taken for top-level rows
        self.assertTrue(all(entry.kind == "CUnit" for entry in entries))

    def test_non_catalog_root_returns_nothing(self):
        d = self.tmp("trigger")
        write(d, "Triggers", '<TriggerData><Item id="X"/></TriggerData>')
        write(d, "Triggers.xml", '<TriggerData><Item Type="Trigger" id="Y"/></TriggerData>')
        self.assertEqual(catalog.scan(d), [])

    def test_empty_catalog_and_comments_produce_no_hits(self):
        d = self.tmp("empty")
        write(d, "A.xml", "<Catalog/>")
        write(d, "B.xml", '<Catalog>\n<!-- <CUnit id="Ghost"/> -->\n</Catalog>')
        self.assertEqual(catalog.scan(d), [])

    def test_scan_is_by_content_not_file_name(self):
        d = self.tmp("arbitrary")
        # The shape measured in a third-party mod: CUnit is not in UnitData.xml
        write(d, "commanders/commanderzeratul_zealot.xml",
              '<Catalog><CUnit id="ZeratulZealot"><LifeMax value="100"/></CUnit></Catalog>')
        entries = catalog.scan(d)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].id, "ZeratulZealot")
        self.assertTrue(str(entries[0].file).endswith("commanderzeratul_zealot.xml"))

    def test_top_level_elements_without_id_are_skipped(self):
        d = self.tmp("noid")
        write(d, "A.xml", '<Catalog><const id="K" path="CUnit.X"/><CUnit/>'
                          '<CEditorComment id="C"/></Catalog>')
        entries = catalog.scan(d)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].kind, "const")
        self.assertEqual(entries[1].kind, "CEditorComment")


class EditTests(unittest.TestCase):
    def test_single_replacement(self):
        self.assertEqual(edit.splice("abcdef", [(2, 4, "XY")]), "abXYef")

    def test_multiple_replacements_leave_other_text_alone(self):
        text = "<Value>Zealot</Value>\n<Value>Zergling</Value>\n"
        a = text.index("Zealot")
        b = text.index("Zergling")
        out = edit.splice(text, [(a, a + 6, "ZeratulZealot"), (b, b + 8, "Roach")])
        self.assertEqual(out, "<Value>ZeratulZealot</Value>\n<Value>Roach</Value>\n")
        # Newlines and punctuation untouched
        self.assertEqual(out.count("\n"), 2)

    def test_empty_edits_return_the_original(self):
        text = "abc\n中文\n"
        self.assertEqual(edit.splice(text, []), text)

    def test_out_of_bounds_raises(self):
        with self.assertRaises(DevkitError):
            edit.splice("abc", [(0, 99, "x")])

    def test_descending_or_overlapping_raises(self):
        with self.assertRaises(DevkitError):
            edit.splice("abcdef", [(3, 5, "x"), (1, 2, "y")])
        with self.assertRaises(DevkitError):
            edit.splice("abcdef", [(1, 4, "x"), (3, 5, "y")])

    def test_zero_width_insertion_is_allowed(self):
        self.assertEqual(edit.splice("ab", [(1, 1, "X"), (1, 1, "Y")]), "aXYb")

    def test_mid_character_range_is_rejected_by_bounds(self):
        # Character offsets cannot land mid-character; a negative offset is still caught.
        with self.assertRaises(DevkitError):
            edit.splice("中", [(-1, 1, "x")])


class MapTests(FixtureMixin, unittest.TestCase):
    def header(self, deps):
        """A minimal DocumentHeader: 44 bytes of filler, u32 count, NUL-terminated strings."""
        out = bytearray(b"\x01" * 44)
        out += struct.pack("<I", len(deps))
        for dep in deps:
            out += dep.encode("utf-8") + b"\0"
        return bytes(out)

    def test_read_dependencies_round_trip(self):
        header = self.header(["file:Mods\\A.SC2Mod", "file:Mods\\B.SC2Mod"])
        self.assertEqual(sc2map.read_dependencies(header),
                         ["file:Mods\\A.SC2Mod", "file:Mods\\B.SC2Mod"])

    def test_add_dependency_bumps_count_and_keeps_head(self):
        header = self.header(["file:Mods\\A.SC2Mod"])
        after = sc2map.add_dependency(header, "file:Mods\\B.SC2Mod")
        self.assertEqual(after[:44], header[:44])
        self.assertEqual(struct.unpack("<I", after[44:48])[0], 2)
        self.assertEqual(sc2map.read_dependencies(after),
                         ["file:Mods\\A.SC2Mod", "file:Mods\\B.SC2Mod"])

    def test_add_dependency_locates_count_at_fixed_offset(self):
        # A bnet prefix must not confuse the count lookup.
        header = self.header(["bnet:Liberty (Mod)/0.0/999,file:Mods/Liberty.SC2Mod"])
        after = sc2map.add_dependency(header, "file:Mods\\X.SC2Mod")
        deps = sc2map.read_dependencies(after)
        self.assertEqual(len(deps), 2)
        self.assertEqual(deps[1], "file:Mods\\X.SC2Mod")

    def test_set_dependencies_reorders(self):
        header = self.header(["file:Mods\\A.SC2Mod", "file:Mods\\B.SC2Mod"])
        after = sc2map.set_dependencies(header, ["file:Mods\\B.SC2Mod"])
        self.assertEqual(sc2map.read_dependencies(after), ["file:Mods\\B.SC2Mod"])

    def test_short_header_raises(self):
        with self.assertRaises(DevkitError):
            sc2map.read_dependencies(b"\0" * 10)

    def test_absurd_count_raises(self):
        header = bytearray(b"\0" * 44) + struct.pack("<I", 9999)
        with self.assertRaises(DevkitError):
            sc2map.read_dependencies(bytes(header))

    def test_unterminated_dependency_raises(self):
        header = bytearray(b"\0" * 44) + struct.pack("<I", 1) + b"file:Mods\\A.SC2Mod"
        with self.assertRaises(DevkitError):
            sc2map.read_dependencies(bytes(header))

    def test_layout_finds_key_files(self):
        d = self.tmp("layout")
        write(d, "Triggers", "<TriggerData/>")
        write(d, "MapScript.galaxy", "// empty\n")
        write(d, "ComponentList.SC2Components", "<Components/>")
        write(d, "Base.SC2Data/GameData/UnitData.xml", "<Catalog/>")
        write(d, "Base.SC2Data/GameData/AbilData.xml", "<Catalog/>")
        write(d, "Objects", '<PlacedUnits/>')
        found = sc2map.layout(d)
        self.assertIsNotNone(found.triggers)
        self.assertIsNotNone(found.mapscript)
        self.assertIsNotNone(found.component_list)
        self.assertIsNotNone(found.objects)
        self.assertEqual([p.name for p in found.gamedata], ["AbilData.xml", "UnitData.xml"])

    def test_layout_requires_a_directory(self):
        with self.assertRaises(DevkitError):
            sc2map.layout(Path(tempfile.gettempdir()) / "sc2cat-no-such-dir-xyz")

    def test_replace_placed_unit_matches_quoted_value_only(self):
        d = self.tmp("placed")
        write(d, "Objects", '<PlacedUnit UnitType="Marine"/>\n'
                            '<PlacedUnit UnitType="SMRaynorMarine"/>\n'
                            '<PlacedUnit UnitType="Marine"/>\n')
        count, path = sc2map.replace_placed_unit(d, "Marine", "ZeratulZealot")
        self.assertEqual(count, 2)
        body = Path(path).read_text(encoding="utf-8")
        self.assertIn('UnitType="ZeratulZealot"', body)
        self.assertIn('UnitType="SMRaynorMarine"', body, "a longer id must not be damaged")

    def test_replace_placed_unit_reports_missing_match(self):
        d = self.tmp("placed-missing")
        write(d, "Objects", '<PlacedUnit UnitType="Marine"/>')
        with self.assertRaises(DevkitError):
            sc2map.replace_placed_unit(d, "Zealot", "Marine")


class TriggerTests(FixtureMixin, unittest.TestCase):
    @staticmethod
    def fixture():
        return "\n".join([
            "<TriggerData>",
            '  <Element Type="Trigger" Id="AAAA0001">',
            '    <Action Type="FunctionCall" Id="CCCC0001"/>',
            "  </Element>",
            '  <Element Type="FunctionCall" Id="CCCC0001">',
            '    <FunctionDef Type="FunctionDef" Library="Ntve" Id="F20A0011"/>',
            '    <Parameter Type="Param" Id="PPPP0001"/>',
            '    <Parameter Type="Param" Id="PPPP0002"/>',
            "  </Element>",
            '  <Element Type="Param" Id="PPPP0001">',
            "    <Value>Marine</Value>",
            '    <ValueType Type="gamelink"/>',
            '    <ValueGameType Type="Unit"/>',
            "  </Element>",
            '  <Element Type="Param" Id="PPPP0002">',
            "    <Value>5</Value>",
            '    <ValueType Type="int"/>',
            "  </Element>",
            "</TriggerData>",
        ])

    def test_finds_the_unit_reference_and_its_trigger(self):
        xml = self.fixture()
        values = triggers.unit_values(xml)
        self.assertEqual(len(values), 1, "only a Unit typed Param counts")
        self.assertEqual(values[0].value, "Marine")
        self.assertEqual(values[0].trigger_id, "AAAA0001")
        # The recorded range slices out exactly the value
        self.assertEqual(xml[values[0].start:values[0].end], "Marine")

    def test_trigger_display_name_comes_from_trigger_strings(self):
        values = triggers.unit_values_named(self.fixture(), {"AAAA0001": "Intro Cinematic"})
        self.assertEqual(values[0].trigger_name, "Intro Cinematic")

    def test_reference_without_owner_has_no_trigger_id(self):
        xml = "\n".join([
            "<TriggerData>",
            '  <Element Type="Param" Id="PPPP0001">',
            "    <Value>Zealot</Value>",
            '    <ValueGameType Type="Unit"/>\n  </Element>',
            "</TriggerData>",
        ])
        values = triggers.unit_values(xml)
        self.assertEqual(len(values), 1)
        self.assertIsNone(values[0].trigger_id)

    def test_self_closing_value_produces_no_reference(self):
        xml = ('<TriggerData><Element Type="Param" Id="P1">'
               '<ValueGameType Type="Unit"/></Element></TriggerData>')
        self.assertEqual(triggers.unit_values(xml), [])

    def test_line_number_follows_the_value_start(self):
        xml = ('<TriggerData>\n\n\n<Element Type="Param" Id="P1">\n'
               '<Value>Marine</Value>\n<ValueGameType Type="Unit"/>\n'
               '</Element>\n</TriggerData>')
        values = triggers.unit_values(xml)
        self.assertEqual(values[0].line, 5)

    def test_parse_trigger_strings(self):
        text = ("Category/Name/AA=x\n"
                "Trigger/Name/CC2D6739=Intro Cinematic\n"
                "Trigger/Name/4a874697=Lower\n")
        names = triggers.trigger_names(text)
        self.assertEqual(names.get("CC2D6739"), "Intro Cinematic")
        # Keys are uppercased
        self.assertEqual(names.get("4A874697"), "Lower")


class GalaxyTests(FixtureMixin, unittest.TestCase):
    def tmp_galaxy(self, tag, body):
        d = self.tmp(f"galaxy-{tag}")
        write(d, "MapScript.galaxy", body)
        return d / "MapScript.galaxy"

    def test_single_line_call(self):
        path = self.tmp_galaxy("one",
                              '    UnitCreate(8, "Zergling", 0, gv_pLAYER_01, '
                              'RegionRandomPoint(RegionFromId(29)), 30.0);\n')
        found = galaxy.spawns(path)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].count, "8")
        self.assertEqual(found[0].unit, '"Zergling"')
        self.assertEqual(found[0].player, "gv_pLAYER_01")
        self.assertEqual(found[0].line, 1)
        self.assertTrue(found[0].text.startswith("UnitCreate(8"))

    def test_inject_lands_in_the_action_section(self):
        src = ('bool gt_Init01Technology_Func (bool testConds, bool runActions) {\n'
               "    // Automatic Variable Declarations\n"
               "    // Actions\n"
               "    if (!runActions) {\n"
               "        return true;\n"
               "    }\n"
               "\n"
               "    libCamp_gf_SetTechRestrictionsCallback(TriggerGetCurrent());\n"
               "    return true;\n"
               "}\n"
               "\n"
               "bool gt_Other_Func (bool a, bool b) {\n"
               '    UnitCreate(1, "Marine", 0, gv_P, Point(0,0), 0.0);\n'
               "}\n")
        out, ok = galaxy.inject_into_fn(
            src, "gt_Init01Technology_Func",
            ['TechTreeUpgradeAddLevel(gv_p1_USER, "X", 1);'])
        self.assertTrue(ok)
        lines = out.splitlines()
        at = next(i for i, line in enumerate(lines) if "TechTreeUpgradeAddLevel" in line)
        # Must be inside the action section (after the runActions guard) and not wander off
        self.assertTrue(any("runActions" in line for line in lines[:at]))
        self.assertTrue(any("SetTechRestrictionsCallback" in line for line in lines[at:]))
        self.assertEqual(out.count("gt_Other_Func"), 1)

    def test_missing_function_leaves_the_text_unchanged(self):
        src = "bool gt_A_Func (bool t, bool r) {\n    return true;\n}\n"
        out, ok = galaxy.inject_into_fn(src, "gt_NotThere_Func", ["x();"])
        self.assertFalse(ok)
        self.assertEqual(out, src, "a failed injection must return the text as it was")

    def test_nested_parentheses_are_not_argument_separators(self):
        path = self.tmp_galaxy("nest",
                              'UnitCreate(2, "Roach", 0, gv_P, '
                              'RegionRandomPoint(RegionFromId(29)), 30.0);\n')
        found = galaxy.spawns(path)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].count, "2")
        self.assertEqual(found[0].unit, '"Roach"')
        self.assertEqual(found[0].player, "gv_P")
        self.assertEqual(len(galaxy.split_args(
            "RegionRandomPoint(RegionFromId(29)), 30.0")), 2)

    def test_multi_line_call(self):
        src = ("void f () {\n"
               "    UnitCreate(lp_qty, lp_unitType, 0, lp_player,\n"
               "        UnitGetPosition(lp_nydus),\n"
               "        libNtve_gf_RandomAngle());\n"
               "}\n")
        found = galaxy.spawns(self.tmp_galaxy("multi", src))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].count, "lp_qty")
        self.assertEqual(found[0].unit, "lp_unitType")
        self.assertEqual(found[0].player, "lp_player")
        self.assertEqual(found[0].line, 2)
        self.assertEqual(found[0].text, "UnitCreate(lp_qty, lp_unitType, 0, lp_player,")

    def test_commented_out_unitcreate_is_not_a_call(self):
        src = ('// UnitCreate(1, "Ghost", 0, gv_P, Point(0,0), 0.0);\n'
               '/* UnitCreate(1, "Ghost", 0, gv_P, Point(0,0), 0.0); */\n'
               'UnitCreate(1, "Marine", 0, gv_P, Point(0,0), 0.0);\n')
        found = galaxy.spawns(self.tmp_galaxy("comment", src))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].unit, '"Marine"')
        self.assertEqual(found[0].line, 3)

    def test_longer_identifiers_are_not_mistaken_for_calls(self):
        src = ("    UnitCreated = 1;\n"
               '    libNtve_gf_UnitCreateFacingPoint(1, "ZeratulZealot", 0, gv_P, '
               'PointFromName("P"), UnitGetPosition(gv_c));\n')
        self.assertEqual(galaxy.spawns(self.tmp_galaxy("prefix", src)), [])

    def test_commas_and_parentheses_in_strings_do_not_split(self):
        path = self.tmp_galaxy(
            "str",
            'UnitCreate(1, "ZeratulStalker", 0, gv_P, '
            'PointFromName(("Victory Stalker " + IntToString(lv_i))), '
            "UnitGetPosition(gv_c));\n")
        found = galaxy.spawns(path)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].unit, '"ZeratulStalker"')
        self.assertEqual(found[0].player, "gv_P")

    def test_missing_file_raises(self):
        with self.assertRaises(DevkitError):
            galaxy.spawns(Path(tempfile.gettempdir()) / "sc2cat-no-such-file.galaxy")

    def test_only_create_calls_are_replaced(self):
        src = ("void x () {\n"
               '    libNtve_gf_CreateUnitsAtPoint2(1, "Marine", 0, gv_P, PointFromId(1));\n'
               '    if ((UnitGroupCount(UnitGroup("Marine", gv_P, RegionEntireMap(), '
               "UnitFilter(0,0,0,0), 0), c_unitCountAll) > 0)) {\n"
               "    }\n"
               '    UnitCargoCreate(gv_ship, "Marine", 5);\n'
               "}\n")
        out, count = galaxy.replace_created_unit(src, "Marine", "ZeratulZealot")
        self.assertEqual(count, 2, "two create calls")
        self.assertIn('CreateUnitsAtPoint2(1, "ZeratulZealot"', out)
        self.assertIn('UnitCargoCreate(gv_ship, "ZeratulZealot", 5)', out)
        self.assertIn('UnitGroup("Marine"', out, "the filter use must be left alone")

    def test_scope_limits_the_edit_to_one_function_body(self):
        src = ('bool gt_IntroCinematic_Func (bool a, bool b) {\n'
               '    libNtve_gf_CreateUnitsAtPoint2(1, "Marine", 0, gv_P, PointFromId(1));\n'
               "}\n"
               "\n"
               "bool gt_Other_Func (bool a, bool b) {\n"
               '    libNtve_gf_CreateUnitsAtPoint2(1, "Marine", 0, gv_P, PointFromId(2));\n'
               "}\n")
        out, count = galaxy.replace_created_unit(src, "Marine", "ZeratulZealot",
                                                "gt_IntroCinematic_Func")
        self.assertEqual(count, 1)
        self.assertEqual(out.count('"ZeratulZealot"'), 1)
        self.assertEqual(out.count('"Marine"'), 1, "the other function is untouched")

    def test_inject_after_line_follows_the_anchor_indent(self):
        src = ("void f () {\n"
               "    lv_planet = libCamp_gf_AddPlanet(lp_planetID);\n"
               "}\n")
        out, ok = galaxy.inject_after_line(src, "libCamp_gf_AddPlanet", ["PlanetSetX(lv);"])
        self.assertTrue(ok)
        self.assertIn("\n    PlanetSetX(lv);\n", out)

    def test_inject_after_line_reports_a_missing_anchor(self):
        out, ok = galaxy.inject_after_line("void f () {}\n", "nope", ["x();"])
        self.assertFalse(ok)
        self.assertEqual(out, "void f () {}\n")


class ClosureTests(FixtureMixin, unittest.TestCase):
    def test_learned_reference_attributes_and_reachability(self):
        d = self.tmp("closure")
        rows = []
        # Five unit rows referencing each other through Actor/Weapon, plus noise fields.
        for index in range(6):
            rows.append(f'<CUnit id="U{index}">'
                        f'<AbilArray Link="U{(index + 1) % 6}"/>'
                        f'<LifeMax value="{100 + index}"/>'
                        f"</CUnit>")
        write(d, "UnitData.xml", "<Catalog>" + "".join(rows) + "</Catalog>")
        defined = closure.scan(d)
        self.assertIn("Link", defined.ref_attrs)
        self.assertNotIn("value", defined.ref_attrs)
        reach = closure.reachable(defined, ["U0"])
        self.assertEqual(reach, [f"U{index}" for index in range(6)])

    def test_same_id_in_two_tables_merges_its_chains(self):
        d = self.tmp("closure-merge")
        # `Link` needs REF_MIN_SAMPLES hits before it is learned as a reference attribute.
        fillers = "".join(f'<CUnit id="Fill{index}"><AbilArray Link="Whirl"/></CUnit>'
                          for index in range(4))
        write(d, "UnitData.xml",
              '<Catalog><CUnit id="ZeratulZealot"><AbilArray Link="Whirl"/></CUnit>'
              f'<CUnit id="Whirl"/>{fillers}</Catalog>')
        write(d, "ActorData.xml",
              '<Catalog><CActorUnit id="ZeratulZealot"><Model Link="ZealotModel"/></CActorUnit>'
              '<CActorUnit id="ZealotModel"/></Catalog>')
        defined = closure.scan(d)
        node = defined.by_id["ZeratulZealot"]
        self.assertIn("CUnit", node[0])
        self.assertIn("CActorUnit", node[0])
        self.assertEqual(set(node[2]), {"Whirl", "ZealotModel"})


class RenameTests(FixtureMixin, unittest.TestCase):
    def test_boundary_rule_covers_three_real_spellings(self):
        text = ('id="ZeratulZealot" AbilCmd="ZeratulZealot,Execute" '
                'Terms="Abil.ZeratulZealot.TargetOn" '
                'DefaultButtonFace="ResearchZeratulZealot"')
        out, count = rename.replace_id(text, "ZeratulZealot", "ZeratulZealotII")
        self.assertEqual(count, 3)
        self.assertIn('id="ZeratulZealotII"', out)
        self.assertIn('AbilCmd="ZeratulZealotII,Execute"', out)
        self.assertIn('Terms="Abil.ZeratulZealotII.TargetOn"', out)
        self.assertIn('DefaultButtonFace="ResearchZeratulZealot"', out,
                      "a letter before it means another id")

    def test_rename_walks_the_tree_and_counts(self):
        d = self.tmp("rename")
        write(d, "a.xml", '<Catalog><CUnit id="Old"/></Catalog>')
        write(d, "sub/b.xml", '<Catalog><CUnit id="Old"><Link Link="Old"/></CUnit></Catalog>')
        write(d, "note.txt", "Unit/Name/Old=旧\n")
        files, hits = rename.rename([d], [rename.Pair("Old", "New")])
        self.assertEqual(files, 3)
        self.assertEqual(hits, 4)
        self.assertEqual((d / "a.xml").read_text(encoding="utf-8"),
                         '<Catalog><CUnit id="New"/></Catalog>')
        self.assertIn("Unit/Name/New=旧", (d / "note.txt").read_text(encoding="utf-8"))

    def test_rename_skips_files_that_are_not_utf8(self):
        d = self.tmp("rename-bin")
        (d / "blob.bin").write_bytes(b"\xff\xfe\x00Old")
        files, hits = rename.rename([d], [rename.Pair("Old", "New")])
        self.assertEqual((files, hits), (0, 0))
        self.assertEqual((d / "blob.bin").read_bytes(), b"\xff\xfe\x00Old")


class RenameMapTests(FixtureMixin, unittest.TestCase):
    def test_missing_map_file_loads_empty(self):
        mapping = renamemap.Map.load(self.tmp("map") / "nope.tsv")
        self.assertEqual(mapping.rows, [])

    def test_save_and_load_round_trip(self):
        path = self.tmp("map") / "m.tsv"
        mapping = renamemap.Map(path=path)
        self.assertTrue(mapping.upsert(renamemap.Row("Old", "New", "CUnit", "StarCoop", "todo")))
        mapping.save()
        again = renamemap.Map.load(path)
        self.assertEqual(len(again.rows), 1)
        row = again.rows[0]
        self.assertEqual((row.old_id, row.new_id, row.table, row.dependency, row.status),
                         ("Old", "New", "CUnit", "StarCoop", "todo"))
        self.assertEqual(len(again.todo()), 1)
        self.assertEqual(again.done(), [])

    def test_upsert_updates_an_existing_old_id(self):
        mapping = renamemap.Map(path=self.tmp("map") / "m.tsv")
        mapping.upsert(renamemap.Row("Old", "New"))
        self.assertFalse(mapping.upsert(renamemap.Row("Old", "Other")))
        self.assertEqual([row.new_id for row in mapping.rows], ["Other"])

    def test_comments_and_header_rows_are_skipped(self):
        path = self.tmp("map") / "m.tsv"
        path.write_text("# comment\nold_id\tnew_id\ttable\tdependency\tstatus\n"
                        "A\tB\tCUnit\t\t done \n", encoding="utf-8")
        mapping = renamemap.Map.load(path)
        self.assertEqual(len(mapping.rows), 1)
        # Rust trims trailing whitespace per line, so a leading blank survives.
        self.assertEqual(mapping.rows[0].status, " done")

    def test_conservation_verdict(self):
        self.assertTrue(renamemap.Verdict("X", 3, 0, 3).ok())
        self.assertFalse(renamemap.Verdict("X", 3, 1, 5).ok(), "an old id left over")
        self.assertFalse(renamemap.Verdict("X", 3, 0, 2).ok(), "too few new ids")

    def test_count_id_uses_identifier_boundaries(self):
        d = self.tmp("count")
        write(d, "a.xml", 'id="ZeratulZealot" ResearchZeratulZealotBlinkHeal')
        self.assertEqual(renamemap.count_id([d], "ZeratulZealot"), 1)


class DriftTests(FixtureMixin, unittest.TestCase):
    def test_compare_reports_lost_added_changed(self):
        original = self.tmp("drift-a")
        ours = self.tmp("drift-b")
        write(original, "keep.xml", "<Catalog/>")
        write(ours, "keep.xml", "<Catalog/>")
        write(original, "lost.xml", "<Catalog/>")
        write(ours, "added.xml", "<Catalog/>")
        write(original, "changed.xml", "<Catalog/>")
        write(ours, "changed.xml", "<Catalog><CUnit id=\"X\"/></Catalog>")
        difference = drift.compare(original, ours)
        self.assertEqual(difference.lost, ["lost.xml"])
        self.assertEqual(difference.added, ["added.xml"])
        self.assertEqual([item[0] for item in difference.changed], ["changed.xml"])
        self.assertFalse(difference.clean())

    def test_identical_trees_are_clean(self):
        a, b = self.tmp("drift-cleana"), self.tmp("drift-cleanb")
        write(a, "sub/x.xml", "<Catalog/>")
        write(b, "sub/x.xml", "<Catalog/>")
        self.assertTrue(drift.compare(a, b).clean())

    def test_compare_requires_directories(self):
        with self.assertRaises(DevkitError):
            drift.compare(Path(tempfile.gettempdir()) / "sc2cat-nope-a", self.tmp("drift-only"))


class MpQTests(FixtureMixin, unittest.TestCase):
    def test_pack_dir_reads_back(self):
        d = self.tmp("mpq")
        write(d, "mapscript.galaxy", "void x () {}")
        write(d, "zhCN.SC2Data/LocalizedData/GameStrings.txt", "Key=中文\n")
        archive = mpq.pack_dir(d)
        self.assertTrue(archive.startswith(b"MPQ\x1a"))
        path = self.tmp("mpq-file") / "out.SC2Map"
        path.write_bytes(archive)
        back = mpq.read_entries(path)
        # (listfile) is only for enumeration, it must not show up in the result
        self.assertEqual(len(back), 2, "only the two real files")
        found = dict(back)
        self.assertEqual(found["mapscript.galaxy"], b"void x () {}")
        strings = next(body for name, body in back if name.endswith("GameStrings.txt"))
        self.assertEqual(strings, "Key=中文\n".encode("utf-8"), "non-ASCII must survive")

    def test_a_non_mpq_file_is_rejected(self):
        path = self.tmp("mpq-bad") / "x.bin"
        path.write_bytes(b"not an mpq at all")
        with self.assertRaises(DevkitError):
            mpq.read_entries(path)

    def test_archive_has_a_v1_header(self):
        archive = mpq.build([("a.txt", b"hello")])
        self.assertEqual(archive[:4], b"MPQ\x1a")
        self.assertEqual(struct.unpack("<I", archive[4:8])[0], 32)
        self.assertEqual(struct.unpack("<I", archive[8:12])[0], len(archive))
        self.assertEqual(struct.unpack("<H", archive[12:14])[0], 0)
        self.assertEqual(struct.unpack("<H", archive[14:16])[0], mpq.SECTOR_SIZE_SHIFT)
        self.assertEqual(struct.unpack("<I", archive[28:32])[0], 1)

    def test_hash_values_match_mpyq(self):
        """Pinned to the independent implementation, so a wrong port cannot pass."""
        table = mpq.crypt_table()
        self.assertEqual(mpq.hash_string("BankList.xml", 1, table), 0xAE512863)
        self.assertEqual(mpq.hash_string("BankList.xml", 2, table), 0x65B79F97)
        self.assertEqual(mpq.hash_string("(listfile)", 1, table), 0xFD657910)
        self.assertEqual(mpq.hash_string("(listfile)", 2, table), 0x4E9B98A7)

    def test_hash_is_stable_and_case_and_slash_insensitive(self):
        table = mpq.crypt_table()
        self.assertEqual(mpq.hash_string("Ab\\Cd", 0, table), mpq.hash_string("ab/cd", 0, table))
        self.assertEqual(mpq.hash_string("Ab\\Cd", 1, table), mpq.hash_string("ab/cd", 1, table))
        self.assertNotEqual(mpq.hash_string("x", 0, table), mpq.hash_string("x", 1, table))

    def test_each_file_gets_a_block_entry(self):
        files = [(f"f{index}.txt", b"x" * (100 + index)) for index in range(5)]
        archive = mpq.build(files)
        block_off = struct.unpack("<I", archive[20:24])[0]
        block_n = struct.unpack("<I", archive[28:32])[0]
        self.assertEqual(block_n, 5)
        # The block table is stored encrypted: read it back with the same symmetric pass.
        table = mpq.crypt_table()
        key = mpq.hash_string("(block table)", 3, table)
        plain = mpq.encrypt_table(archive[block_off:block_off + 5 * 16], key, table)
        flags = struct.unpack("<I", plain[12:16])[0]
        self.assertEqual(flags & 0x80000000, 0x80000000)
        self.assertEqual(struct.unpack("<I", plain[0:4])[0], 32,
                         "the first file follows the 32 byte header")

    def test_encrypted_table_can_be_decrypted(self):
        """The keystream update must use the **recovered** plaintext when decrypting.

        The decryption loop is spelled out here (as in the Rust test) instead of calling
        `decrypt_table`, so the check cannot pass by both sides being wrong together.
        """
        table = mpq.crypt_table()
        plain = bytes(range(64))
        key = 0x12345678
        cipher = mpq.encrypt_table(plain, key, table)
        self.assertNotEqual(cipher, plain, "it really has to change")

        mask = 0xFFFFFFFF
        seed1 = key
        seed2 = 0xEEEEEEEE
        back = bytearray(cipher)
        for offset in range(0, len(back), 4):
            seed2 = (seed2 + table[0x400 + (seed1 & 0xFF)]) & mask
            value = int.from_bytes(back[offset:offset + 4], "little")
            recovered = value ^ ((seed1 + seed2) & mask)
            back[offset:offset + 4] = recovered.to_bytes(4, "little")
            seed1 = (((((~seed1) & mask) << 0x15) & mask) + 0x11111111) & mask | (seed1 >> 0x0B)
            seed2 = (recovered + seed2 + (seed2 << 5) + 3) & mask
        self.assertEqual(bytes(back), plain)
        self.assertEqual(mpq.decrypt_table(cipher, key, table), plain)

    def test_empty_input_raises(self):
        with self.assertRaises(DevkitError):
            mpq.build([])


class LocaleTests(FixtureMixin, unittest.TestCase):
    def test_normalize_camel_cases_and_expands_all_twelve(self):
        d = self.tmp("locale")
        write(d, "zhcn.sc2data/LocalizedData/GameStrings.txt", "Unit/Name/Marine=陆战队员\n")
        write(d, "ComponentList.SC2Components",
              '<Components>\n  <DataComponent Type="text" Locale="zhCN">GameText'
              "</DataComponent>\n</Components>\n")
        message = locale.normalize(d)
        self.assertIn("12 camel-case", message)
        names = sorted(path.name for path in d.iterdir() if path.is_dir())
        self.assertEqual(names, sorted(f"{name}.SC2Data" for name in locale.LOCALES))
        body = (d / "zhCN.SC2Data/LocalizedData/GameStrings.txt").read_bytes()
        self.assertEqual(body, "Unit/Name/Marine=陆战队员\n".encode("utf-8"))
        components = (d / "ComponentList.SC2Components").read_text(encoding="utf-8")
        self.assertEqual(components.count("Type=\"text\""), 12)

    def test_normalize_without_a_locale_directory_raises(self):
        d = self.tmp("locale-empty")
        with self.assertRaises(DevkitError):
            locale.normalize(d)

    def test_localize_replaces_in_place_and_keeps_the_bom(self):
        d = self.tmp("localize")
        target = write(d, "zhCN.SC2Data/LocalizedData/GameStrings.txt", b"")
        target.write_bytes(b"\xef\xbb\xbf" + "Unit/Name/Marine=陆战队员\nOther=值\n".encode("utf-8"))
        message = locale.set_keys(d, "zhCN", [("Unit/Name/Marine", "萨尔那加")])
        self.assertIn("replaced 1", message)
        body = target.read_bytes()
        self.assertTrue(body.startswith(b"\xef\xbb\xbf"), "the BOM must survive")
        self.assertIn("Unit/Name/Marine=萨尔那加".encode("utf-8"), body)
        self.assertIn(b"Other=", body)

    def test_localize_appends_a_missing_key(self):
        d = self.tmp("localize-append")
        locale.set_keys(d, "zhCN", [("New/Key", "值")])
        body = (d / "zhCN.SC2Data/LocalizedData/GameStrings.txt").read_text(encoding="utf-8")
        self.assertEqual(body, "New/Key=值\n")

    def test_prune_drops_only_key_lines_with_the_prefix(self):
        d = self.tmp("prune")
        path = d / "zhCN.SC2Data/LocalizedData/GameStrings.txt"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xef\xbb\xbfConversation/A=1\nButton/B=2\n# note\n")
        message = locale.prune(d, ["Conversation/"])
        self.assertIn("Dropped 1 keys (in 1 files)", message)
        body = path.read_text(encoding="utf-8")
        self.assertNotIn("Conversation/A", body)
        self.assertIn("Button/B=2", body)
        self.assertIn("# note", body)

    def test_prune_shadowing_drops_only_shared_keys(self):
        d = self.tmp("shadow")
        path = d / "zhCN.SC2Data/LocalizedData/GameStrings.txt"
        path.parent.mkdir(parents=True)
        path.write_bytes("Campaign/Key=英文\nMod/Only=自己的\n".encode("utf-8"))
        reference = self.tmp("reference") / "GameStrings.txt"
        reference.write_bytes(b"\xef\xbb\xbfCampaign/Key=\xe6\x88\x98\xe5\xbd\xb9\n")
        message = locale.prune_shadowing(d, reference)
        self.assertIn("Pruned 1 keys (in 1 files)", message)
        body = path.read_text(encoding="utf-8")
        self.assertNotIn("Campaign/Key", body)
        self.assertIn("Mod/Only", body, "a key only the mod defines must stay")

    def test_prune_ignores_the_base_data_directory(self):
        d = self.tmp("prune-base")
        path = d / "Base.SC2Data/LocalizedData/GameStrings.txt"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"Conversation/A=1\n")
        reference = self.tmp("reference") / "GameStrings.txt"
        reference.write_bytes(b"Conversation/A=1\n")
        self.assertIn("0 keys (in 0 files)", locale.prune_shadowing(d, reference))
        self.assertIn("Conversation/A=1", path.read_text(encoding="utf-8"),
                      "Base.SC2Data is not a locale, it must be left alone")


class DependencyTests(FixtureMixin, unittest.TestCase):
    @staticmethod
    def header(deps):
        out = bytearray(b"\0" * 44)
        out += struct.pack("<I", len(deps))
        for dep in deps:
            out += dep.encode("utf-8") + b"\0"
        return bytes(out)

    def test_path_of_extracts_the_file_path(self):
        self.assertEqual(deps.path_of("file:Mods\\X.SC2Mod"), "Mods/X.SC2Mod")
        self.assertEqual(deps.path_of('bnet:Liberty (Mod),file:Mods/Liberty.SC2Mod'),
                         "Mods/Liberty.SC2Mod")
        self.assertEqual(deps.path_of('file:"Mods\\X.SC2Mod"'), "Mods/X.SC2Mod")
        self.assertIsNone(deps.path_of("bnet:Something"))

    def test_closure_keeps_priority_order(self):
        root = self.tmp("deps")
        mods = root / "Mods"
        (mods / "A.SC2Mod").mkdir(parents=True)
        (mods / "B.SC2Mod").mkdir(parents=True)
        (mods / "A.SC2Mod" / "DocumentHeader").write_bytes(
            self.header(["file:Mods\\B.SC2Mod"]))
        mapdir = root / "map.SC2Map"
        mapdir.mkdir()
        (mapdir / "DocumentHeader").write_bytes(
            self.header(["file:Mods\\A.SC2Mod", "file:Mods\\Missing.SC2Mod"]))
        nodes, missing = deps.closure(mapdir, [root])
        self.assertEqual([node.dep for node in nodes],
                         ["file:Mods\\A.SC2Mod", "file:Mods\\B.SC2Mod"])
        self.assertEqual(missing, ["file:Mods\\Missing.SC2Mod"])

    def test_owners_records_every_defining_node_in_order(self):
        root = self.tmp("owners")
        mapdir = root / "m"
        mapdir.mkdir()
        (mapdir / "DocumentHeader").write_bytes(
            self.header(["file:Mods\\A.SC2Mod", "file:Mods\\B.SC2Mod"]))
        mods = root / "Mods"
        write(mods, "A.SC2Mod/Base.SC2Data/GameData/UnitData.xml",
              '<Catalog><CUnit id="Shared"/></Catalog>')
        write(mods, "B.SC2Mod/Base.SC2Data/GameData/UnitData.xml",
              '<Catalog><CUnit id="Shared"/><CUnit id="OnlyB"/></Catalog>')
        nodes, _missing = deps.closure(mapdir, [root])
        owned = deps.owners(nodes)
        self.assertEqual(owned[("CUnit", "Shared")], [0, 1])
        self.assertEqual(owned[("CUnit", "OnlyB")], [1])


class DoctorTests(FixtureMixin, unittest.TestCase):
    def build_package(self, locales=1, mods_field="array"):
        """A package directory with one map, one mod and a metadata.json."""
        package = self.tmp("doctor")
        mapdir = package / "Maps" / "Campaign" / "x.SC2Map"
        write(mapdir, "Triggers",
              '<?xml version="1.0"?>\n<TriggerData>\n'
              '  <Element Type="Trigger" Id="AAAA0001">\n'
              '    <Action Type="FunctionCall" Id="CCCC0001"/>\n'
              "  </Element>\n"
              '  <Element Type="FunctionCall" Id="CCCC0001">\n'
              '    <Parameter Type="Param" Id="PPPP0001"/>\n'
              "  </Element>\n"
              '  <Element Type="Param" Id="PPPP0001">\n'
              "    <Value>Marine</Value>\n"
              '    <ValueType Type="gamelink"/>\n'
              '    <ValueGameType Type="Unit"/>\n'
              "  </Element>\n"
              "</TriggerData>\n")
        write(mapdir, "MapScript.galaxy",
              "bool gt_A_Func (bool t, bool r) {\n"
              '    libNtve_gf_CreateUnitsAtPoint2(1, "Marine", 0, gv_P, PointFromId(1));\n'
              "}\n")
        write(mapdir, "DocumentHeader", self.header(["file:Mods\\kit.SC2Mod"]))
        for index in range(locales):
            name = locale.LOCALES[index]
            write(mapdir, f"{name}.SC2Data/LocalizedData/GameStrings.txt", "A=B\n")
        mods = "[{}]".format('"kit"' if mods_field == "array" else "")
        if mods_field == "array":
            meta = ('{\n  "name": "x",\n  "author": "devkit",\n  "version": "1.0",\n'
                    '  "campaign": "wol",\n  "miyin": {\n    "format": 2,\n'
                    '    "id": "devkit.x",\n    "mods": ["kit"]\n  }\n}\n')
        else:
            meta = ('{\n  "name": "x",\n  "campaign": "wol",\n  "miyin": {\n'
                    '    "format": 2,\n    "id": "devkit.x",\n    "mods": "kit"\n  }\n}\n')
        write(package, "metadata.json", meta)
        write(package, "Mods/kit.SC2Mod/DocumentHeader", self.header([]))
        return package

    @staticmethod
    def header(deps):
        out = bytearray(b"\0" * 44)
        out += struct.pack("<I", len(deps))
        for dep in deps:
            out += dep.encode("utf-8") + b"\0"
        return bytes(out)

    def levels(self, package):
        return {(finding.item, finding.level) for finding in doctor.check(package)}

    def test_a_complete_package_passes(self):
        package = self.build_package(locales=12)
        findings = doctor.check(package)
        self.assertTrue(all(finding.level is not doctor.Level.BAD for finding in findings),
                        [finding.detail for finding in findings])
        items = [finding.item for finding in findings]
        self.assertIn("trigger sync", items)
        self.assertIn("metadata", items)

    def test_too_few_locales_is_a_failure(self):
        findings = doctor.check(self.build_package(locales=1))
        bad = [finding for finding in findings if finding.level is doctor.Level.BAD]
        self.assertTrue(any(finding.item == "locales" for finding in bad))

    def test_mods_as_a_string_is_a_failure(self):
        findings = doctor.check(self.build_package(locales=12, mods_field="string"))
        bad = [finding for finding in findings if finding.level is doctor.Level.BAD]
        self.assertTrue(any("array" in finding.detail for finding in bad))

    def test_a_missing_metadata_file_is_a_failure(self):
        package = self.build_package(locales=12)
        (package / "metadata.json").unlink()
        bad = [finding for finding in doctor.check(package)
               if finding.level is doctor.Level.BAD]
        self.assertTrue(any(finding.item == "metadata" for finding in bad))

    def test_a_package_without_a_map_fails(self):
        package = self.tmp("doctor-empty")
        findings = doctor.check(package)
        self.assertEqual(len(findings), 1)
        self.assertIs(findings[0].level, doctor.Level.BAD)

    def test_value_kind_reads_the_first_value_character(self):
        self.assertEqual(doctor.value_kind('{"mods": ["a"]}', "mods"), "[")
        self.assertEqual(doctor.value_kind('{"mods": "a"}', "mods"), '"')
        self.assertIsNone(doctor.value_kind('{"campaign": "wol"}', "mods"))


if __name__ == "__main__":
    unittest.main()
