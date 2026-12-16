"""End-to-end tests for the `sc2cat` CLI.

Each test builds a hermetic fixture tree (a `.SC2Mod` with local GameData and a
`.SC2Map` with Triggers / MapScript.galaxy / DocumentHeader) and drives the real
command line, asserting the printed report and exit status.
"""

import os

os.environ["SC2AGENT_UI_LANGUAGE"] = "en"

import ast
import contextlib
import importlib.util
import io
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

spec = importlib.util.spec_from_file_location("sc2cat_cli", TOOLS / "sc2cat.py")
sc2cat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc2cat)

import sc2_i18n  # noqa: E402


def header(dependencies):
    """A minimal DocumentHeader: 44 filler bytes, u32 count, NUL-terminated strings."""
    out = bytearray(b"\0" * 44)
    out += struct.pack("<I", len(dependencies))
    for dep in dependencies:
        out += dep.encode("utf-8") + b"\0"
    return bytes(out)


TRIGGERS = """<TriggerData>
  <Element Type="Trigger" Id="AAAA0001">
    <Action Type="FunctionCall" Id="CCCC0001"/>
  </Element>
  <Element Type="Trigger" Id="AAAA0002">
    <Action Type="FunctionCall" Id="CCCC0002"/>
  </Element>
  <Element Type="FunctionCall" Id="CCCC0001">
    <Parameter Type="Param" Id="PPPP0001"/>
  </Element>
  <Element Type="FunctionCall" Id="CCCC0002">
    <Parameter Type="Param" Id="PPPP0002"/>
  </Element>
  <Element Type="Param" Id="PPPP0001">
    <Value>Marine</Value>
    <ValueType Type="gamelink"/>
    <ValueGameType Type="Unit"/>
  </Element>
  <Element Type="Param" Id="PPPP0002">
    <Value>Marine</Value>
    <ValueType Type="gamelink"/>
    <ValueGameType Type="Unit"/>
  </Element>
</TriggerData>
"""

GALAXY = """bool gt_IntroCinematic_Func (bool testConds, bool runActions) {
    // Automatic Variable Declarations
    // Actions
    if (!runActions) {
        return true;
    }

    libNtve_gf_CreateUnitsAtPoint2(1, "Marine", 0, gv_P, PointFromId(1));
    return true;
}

bool gt_BriefingScene00_Func (bool testConds, bool runActions) {
    if (!runActions) {
        return true;
    }

    UnitCargoCreate(gv_ship, "Marine", 5);
    return true;
}
"""


class CliCase(unittest.TestCase):
    """Shared fixture: one mod tree, one map tree and one search root."""

    def setUp(self):
        handle = tempfile.TemporaryDirectory(prefix="sc2cat-cli-")
        self.addCleanup(handle.cleanup)
        self.root = Path(handle.name)

        self.mod = self.root / "kit.SC2Mod"
        self.write(self.mod / "Base.SC2Data" / "GameData" / "UnitData.xml",
                   '<Catalog>\n'
                   '    <CUnit id="Marine"><LifeMax value="45"/></CUnit>\n'
                   '    <CUnit id="ZeratulZealot"><LifeMax value="100"/></CUnit>\n'
                   '</Catalog>\n')
        self.write(self.mod / "ComponentList.SC2Components",
                   '<Components>\n'
                   '  <DataComponent Type="text" Locale="zhCN">GameText</DataComponent>\n'
                   '</Components>\n')
        self.write(self.mod / "zhcn.sc2data" / "LocalizedData" / "GameStrings.txt",
                   "Unit/Name/Marine=陆战队员\nUnit/Name/ZeratulZealot=萨尔那加狂热者\n")
        (self.mod / "DocumentHeader").write_bytes(header([]))

        self.map = self.root / "traynor01.SC2Map"
        self.write(self.map / "Triggers", TRIGGERS)
        self.write(self.map / "MapScript.galaxy", GALAXY)
        self.write(self.map / "Objects", '<PlacedUnits>\n'
                                        '  <PlacedUnit UnitType="Marine"/>\n'
                                        '</PlacedUnits>\n')
        self.write(self.map / "ComponentList.SC2Components", "<Components/>\n")
        self.write(self.map / "zhCN.SC2Data" / "LocalizedData" / "TriggerStrings.txt",
                   "Trigger/Name/AAAA0001=Intro Cinematic\n"
                   "Trigger/Name/AAAA0002=Briefing Scene 00\n")
        (self.map / "DocumentHeader").write_bytes(header(["file:Mods\\kit.SC2Mod"]))

    @staticmethod
    def write(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        return path

    def run_cli(self, *argv, cwd=None):
        """Run `sc2cat` in-process; returns (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        sc2_i18n.activate("en")
        self.addCleanup(sc2_i18n.activate, "en")
        cwd_before = Path.cwd()
        if cwd is not None:
            os.chdir(cwd)
            self.addCleanup(os.chdir, cwd_before)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sc2cat.main([str(item) for item in argv])
        return code, out.getvalue(), err.getvalue()

    def assert_ok(self, *argv, cwd=None):
        code, out, err = self.run_cli(*argv, cwd=cwd)
        self.assertEqual(code, 0, err)
        return out


class ParserTests(unittest.TestCase):
    def test_help_lists_every_subcommand(self):
        parser = sc2cat.build_parser()
        choices = next(action for action in parser._actions
                       if isinstance(action, argparse_action_type())).choices
        self.assertEqual(set(choices), set(sc2cat.HANDLERS))
        self.assertEqual(len(choices), 24, "all 24 subcommands are wired")

    def test_every_subcommand_has_its_own_help(self):
        for name in sc2cat.HANDLERS:
            with self.subTest(command=name):
                out = io.StringIO()
                sc2_i18n.activate("en")
                with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
                    sc2cat.main([name, "--help"])
                self.assertEqual(caught.exception.code, 0)
                self.assertIn("usage:", out.getvalue())

    def test_repeated_flags_accumulate_like_clap(self):
        parser = sc2cat.build_parser()
        args = parser.parse_args(["ref-check", "--baseline", "a", "--baseline", "b",
                                  "--current", "c"])
        self.assertEqual([str(path) for path in args.baseline], ["a", "b"])
        self.assertEqual([str(path) for path in args.current], ["c"])
        # clap accepted both forms: separate values and repeated flags.
        args = parser.parse_args(["ref-check", "--baseline", "a", "b", "--current", "c", "d"])
        self.assertEqual([str(path) for path in args.baseline], ["a", "b"])

    def test_unknown_flag_exits_two(self):
        with contextlib.redirect_stderr(io.StringIO()),                 self.assertRaises(SystemExit) as caught:
            sc2cat.main(["--invalid-i18n-option"])
        self.assertEqual(caught.exception.code, 2)

    def test_a_subcommand_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()),                 self.assertRaises(SystemExit) as caught:
            sc2cat.main([])
        self.assertEqual(caught.exception.code, 2)


def argparse_action_type():
    import argparse
    return argparse._SubParsersAction


class MessageRegistryTests(unittest.TestCase):
    """Every user-visible string must be registered in the shared message file."""

    @staticmethod
    def literals():
        """(source file, text) for tr() keys, help/description texts and subcommand summaries."""
        sources = [TOOLS / "sc2cat.py"] + sorted((TOOLS / "devkit").glob("*.py"))
        out = []
        for path in sources:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args:
                    if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        out.append((path.name, node.args[0].value, node.lineno))
                if isinstance(node.func, ast.Name) and node.func.id == "command":
                    for argument in node.args[1:]:
                        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                            out.append((path.name, argument.value, node.lineno))
                for keyword in node.keywords:
                    if keyword.arg in ("help", "description"):
                        if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                            out.append((path.name, keyword.value.value, node.lineno))
        return out

    def test_every_message_is_registered(self):
        messages = json.loads((TOOLS / "sc2_ui_messages.json").read_text(encoding="utf-8"))
        missing = [f"{name}:{line} {text!r}" for name, text, line in self.literals()
                   if text not in messages]
        self.assertEqual(missing, [])

    def test_registered_chinese_values_keep_the_placeholders(self):
        import string
        messages = json.loads((TOOLS / "sc2_ui_messages.json").read_text(encoding="utf-8"))
        formatter = string.Formatter()

        def fields(text):
            return sorted((name, spec, conversion)
                          for _, name, spec, conversion in formatter.parse(text)
                          if name is not None)

        for _name, text, _line in self.literals():
            with self.subTest(message=text):
                value = messages[text]
                self.assertTrue(value, "a translation must not be empty")
                self.assertEqual(fields(text), fields(value))


class LanguageTests(CliCase, unittest.TestCase):
    """--ui-language zh-CN must speak the language the Rust CLI used."""

    def run_in(self, language, *argv):
        out, err = io.StringIO(), io.StringIO()
        self.addCleanup(sc2_i18n.activate, "en")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sc2cat.main(["--ui-language", language, *[str(item) for item in argv]])
        return code, out.getvalue(), err.getvalue()

    def test_reports_switch_language(self):
        code, out, _err = self.run_in("zh-CN", "types", self.root)
        self.assertEqual(code, 0)
        self.assertIn("共 2 条，1 种类型", out)
        code, out, _err = self.run_in("en", "types", self.root)
        self.assertIn("2 rows in total, 1 types", out)

    def test_dry_run_line_matches_the_rust_wording(self):
        code, out, _err = self.run_in("zh-CN", "set-unit", self.map, "--from", "Marine",
                                      "--to", "ZeratulZealot", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("将替换 2 处 Marine -> ZeratulZealot，未写入：", out)
        # Rust printed `  :{:<6} 字节 {}..{}` - same padding, same word
        self.assertRegex(out, r"  :\d+ +字节 \d+\.\.\d+")

    def test_help_follows_the_language_flag(self):
        out = io.StringIO()
        self.addCleanup(sc2_i18n.activate, "en")
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            sc2cat.main(["--ui-language", "zh-CN", "--help"])
        self.assertIn("界面语言", out.getvalue())
        self.assertIn("开发套件 CLI", out.getvalue())


class CatalogCommandTests(CliCase, unittest.TestCase):
    def test_find_reports_rows_and_matches_both_type_spellings(self):
        out = self.assert_ok("find", self.root, "zeratul", "--type", "Unit")
        self.assertIn("Scanned 2 catalog rows, 1 hit", out)
        self.assertIn("CUnit", out)
        self.assertIn("ZeratulZealot", out)
        out = self.assert_ok("find", self.root, "zeratul", "--type", "CUnit")
        self.assertIn("1 hit", out)

    def test_find_honours_limit(self):
        out = self.assert_ok("find", self.root, "e", "--limit", "1")
        self.assertIn("2 hit", out)
        self.assertIn("... 1 more", out)

    def test_types_counts_each_kind(self):
        out = self.assert_ok("types", self.root)
        self.assertIn("2 rows in total, 1 types", out)
        self.assertIn("CUnit", out)

    def test_layout_lists_the_key_files(self):
        out = self.assert_ok("layout", self.map)
        self.assertIn("Triggers", out)
        self.assertIn("MapScript.galaxy", out)
        self.assertIn("ComponentList", out)

    def test_layout_of_a_map_without_gamedata_reports_zero(self):
        out = self.assert_ok("layout", self.map)
        self.assertIn("GameData", out)

    def test_set_placed_unit_rewrites_only_quoted_types(self):
        out = self.assert_ok("set-placed-unit", self.map, "--from", "Marine",
                             "--to", "ZeratulZealot")
        self.assertIn('1 x UnitType="Marine" -> "ZeratulZealot"', out)
        body = (self.map / "Objects").read_text(encoding="utf-8")
        self.assertIn('UnitType="ZeratulZealot"', body)


class TriggerCommandTests(CliCase, unittest.TestCase):
    def test_find_unit_lists_references_and_groups_them(self):
        out = self.assert_ok("find-unit", self.map, "Marine")
        self.assertIn("2 Unit references, 2 of them are Marine", out)
        self.assertIn("Intro Cinematic", out)
        self.assertIn("By trigger:", out)

    def test_set_unit_dry_run_writes_nothing(self):
        before = (self.map / "Triggers").read_bytes()
        out = self.assert_ok("set-unit", self.map, "--from", "Marine", "--to", "ZeratulZealot",
                             "--dry-run")
        self.assertIn("Would replace 2 occurrences", out)
        self.assertEqual((self.map / "Triggers").read_bytes(), before)

    def test_set_unit_updates_triggers_and_galaxy_together(self):
        out = self.assert_ok("set-unit", self.map, "--from", "Marine", "--to", "ZeratulZealot",
                             "--in-trigger", "Intro Cinematic")
        self.assertIn("1 x Marine -> ZeratulZealot", out)
        self.assertIn("1 x create call", out)
        triggers_body = (self.map / "Triggers").read_text(encoding="utf-8")
        self.assertEqual(triggers_body.count("<Value>ZeratulZealot</Value>"), 1)
        self.assertEqual(triggers_body.count("<Value>Marine</Value>"), 1, "only one trigger")
        galaxy_body = (self.map / "MapScript.galaxy").read_text(encoding="utf-8")
        # The create call inside Intro Cinematic changed, the cargo create in the other
        # function did not.
        self.assertIn('CreateUnitsAtPoint2(1, "ZeratulZealot"', galaxy_body)
        self.assertIn('UnitCargoCreate(gv_ship, "Marine", 5)', galaxy_body)

    def test_set_unit_reports_a_missing_value(self):
        code, _out, err = self.run_cli("set-unit", self.map, "--from", "Zealot", "--to", "Marine")
        self.assertEqual(code, 1)
        self.assertIn("Triggers has no <Value>Zealot</Value>", err)

    def test_galaxy_fn_requires_in_trigger(self):
        # clap declared `requires = "in_trigger"`; that is a usage error (exit 2).
        with contextlib.redirect_stderr(io.StringIO()) as err,                 self.assertRaises(SystemExit) as caught:
            sc2cat.main(["set-unit", str(self.map), "--from", "Marine", "--to", "ZeratulZealot",
                         "--galaxy-fn", "gt_IntroCinematic_Func"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--in-trigger", err.getvalue())

    def test_set_unit_accepts_the_trigger_element_id(self):
        out = self.assert_ok("set-unit", self.map, "--from", "Marine", "--to", "ZeratulZealot",
                             "--in-trigger", "AAAA0001", "--dry-run")
        self.assertIn("Would replace 1 occurrences", out)

    def test_set_unit_without_a_galaxy_only_edits_triggers(self):
        (self.map / "MapScript.galaxy").unlink()
        out = self.assert_ok("set-unit", self.map, "--from", "Marine", "--to", "ZeratulZealot")
        self.assertIn("2 x Marine -> ZeratulZealot", out)
        body = (self.map / "Triggers").read_text(encoding="utf-8")
        self.assertEqual(body.count("<Value>ZeratulZealot</Value>"), 2)

    def test_find_unit_requires_triggers(self):
        (self.map / "Triggers").unlink()
        code, _out, err = self.run_cli("find-unit", self.map, "Marine")
        self.assertEqual(code, 1)
        self.assertIn("has no Triggers", err)

    def test_inject_requires_a_galaxy_file(self):
        (self.map / "MapScript.galaxy").unlink()
        code, _out, err = self.run_cli("inject", self.map, "--fn", "gt_A_Func", "--code", "x();")
        self.assertEqual(code, 1)
        self.assertIn("MapScript.galaxy", err)

    def test_spawns_reads_the_generated_galaxy(self):
        out = self.assert_ok("spawns", self.map)
        self.assertIn("0 UnitCreate calls", out)
        # UnitCreate is the only counted call shape
        galaxy = (self.map / "MapScript.galaxy")
        galaxy.write_bytes(('bool gt_X_Func (bool t, bool r) {\n'
                            '    UnitCreate(3, "Zergling", 0, gv_pLAYER_01, '
                            'RegionRandomPoint(RegionFromId(29)), 30.0);\n'
                            '}\n').encode("utf-8"))
        out = self.assert_ok("spawns", self.map)
        self.assertIn("1 UnitCreate calls", out)
        self.assertIn('"Zergling"', out)

    def test_inject_into_a_function_adds_the_lines(self):
        out = self.assert_ok("inject", self.map, "--fn", "gt_BriefingScene00_Func",
                             "--code", 'TechTreeUpgradeAddLevel(gv_p1_USER, "X", 1);')
        self.assertIn("1 lines inserted", out)
        body = (self.map / "MapScript.galaxy").read_text(encoding="utf-8")
        self.assertIn("    TechTreeUpgradeAddLevel(gv_p1_USER, \"X\", 1);\n", body)

    def test_inject_after_an_anchor_line(self):
        out = self.assert_ok("inject", self.map, "--after", "libNtve_gf_CreateUnitsAtPoint2",
                             "--code", "PlanetSetX(lv);")
        self.assertIn("1 lines inserted", out)
        body = (self.map / "MapScript.galaxy").read_text(encoding="utf-8")
        self.assertIn("\n    PlanetSetX(lv);\n", body)

    def test_inject_requires_exactly_one_anchor(self):
        code, _out, err = self.run_cli("inject", self.map, "--code", "x();")
        self.assertEqual(code, 1)
        self.assertIn("--fn and --after", err)

    def test_inject_reports_a_missing_function(self):
        code, _out, err = self.run_cli("inject", self.map, "--fn", "gt_NotThere_Func",
                                       "--code", "x();")
        self.assertEqual(code, 1)
        self.assertIn("not changed", err)


class DependencyCommandTests(CliCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write(self.root / "Mods" / "kit.SC2Mod" / "Base.SC2Data" / "GameData"
                   / "UnitData.xml",
                   '<Catalog><CUnit id="Marine"/><CUnit id="KitOnly"/></Catalog>\n')
        self.write(self.root / "Mods" / "other.SC2Mod" / "Base.SC2Data" / "GameData"
                   / "UnitData.xml",
                   '<Catalog><CUnit id="Marine"/><CUnit id="OtherOnly"/></Catalog>\n')
        (self.root / "Mods" / "kit.SC2Mod" / "DocumentHeader").write_bytes(header([]))
        (self.root / "Mods" / "other.SC2Mod" / "DocumentHeader").write_bytes(header([]))

    def test_set_deps_prints_the_current_order_without_write(self):
        out = self.assert_ok("set-deps", self.map)
        self.assertIn("file:Mods\\kit.SC2Mod", out)

    def test_set_deps_rewrites_the_order(self):
        out = self.assert_ok("set-deps", self.map, "--dep", "file:Mods\\kit.SC2Mod",
                             "--dep", "file:Mods\\other.SC2Mod")
        self.assertIn("2 dependencies", out)
        self.assertIn("mods\\other", out.lower())

    def test_add_dep_grows_the_dependency_table(self):
        out = self.assert_ok("add-dep", self.mod, "file:Mods\\other.SC2Mod")
        self.assertIn("->", out)
        self.assertIn("+file:Mods\\other.SC2Mod", out)
        data = (self.mod / "DocumentHeader").read_bytes()
        self.assertEqual(struct.unpack("<I", data[44:48])[0], 1)

    def test_dep_conflicts_lists_the_duplicate_and_the_winner(self):
        (self.map / "DocumentHeader").write_bytes(
            header(["file:Mods\\kit.SC2Mod", "file:Mods\\other.SC2Mod"]))
        out = self.assert_ok("dep-conflicts", self.map, "--search", self.root)
        self.assertIn("Dependency closure of 2", out)
        self.assertIn("CUnit Marine", out)
        self.assertIn("winner is #2", out)
        self.assertIn("1 conflicts", out)

    def test_dep_conflicts_kind_filter(self):
        (self.map / "DocumentHeader").write_bytes(
            header(["file:Mods\\kit.SC2Mod", "file:Mods\\other.SC2Mod"]))
        out = self.assert_ok("dep-conflicts", self.map, "--search", self.root, "--kind", "CActor")
        self.assertIn("No duplicate id conflicts found", out)

    def test_unit_closure_walks_from_the_own_mod(self):
        (self.map / "DocumentHeader").write_bytes(
            header(["file:Mods\\kit.SC2Mod", "file:Mods\\other.SC2Mod"]))
        out = self.assert_ok("unit-closure", self.map, "--search", self.root,
                             "--unit", "Marine", "--within", "Mods/kit.SC2Mod")
        self.assertIn("Reachable from", out)
        self.assertIn("ids (inside Mods/kit.SC2Mod)", out)

    def test_unit_closure_reports_an_unknown_dependency(self):
        code, _out, err = self.run_cli("unit-closure", self.map, "--search", self.root,
                                       "--unit", "Marine", "--within", "Mods/nope.SC2Mod")
        self.assertEqual(code, 1)
        self.assertIn("The closure has no", err)

    def test_diff_dep_of_identical_copies_is_clean(self):
        copy = self.root / "copy.SC2Mod"
        for path in self.mod.rglob("*"):
            if path.is_file():
                target = copy / path.relative_to(self.mod)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        out = self.assert_ok("diff-dep", self.mod, copy)
        self.assertIn("The two copies are identical", out)

    def test_diff_dep_fails_when_a_file_was_lost(self):
        copy = self.root / "copy.SC2Mod"
        copy.mkdir()
        (copy / "DocumentHeader").write_bytes(header([]))
        code, out, err = self.run_cli("diff-dep", self.mod, copy)
        self.assertEqual(code, 1)
        self.assertIn("FAIL lost", out)
        self.assertIn("not shippable", err)


class RenameCommandTests(CliCase, unittest.TestCase):
    def test_rename_id_changes_ids_and_references(self):
        (self.mod / "Extra").write_text('<CUnit id="Legacy"/>\n', encoding="utf-8")
        out = self.assert_ok("rename-id", self.mod, "--pair", "Legacy=Reworked")
        self.assertIn("Changed 1 files, 1 occurrences", out)
        self.assertIn("Legacy -> Reworked", out)
        self.assertIn("Reworked", (self.mod / "Extra").read_text(encoding="utf-8"))

    def test_rename_id_requires_equals_pairs(self):
        code, _out, err = self.run_cli("rename-id", self.mod, "--pair", "Legacy")
        self.assertEqual(code, 1)
        self.assertIn("old_id=new_id", err)

    def test_rename_map_appends_a_row_in_the_working_directory(self):
        work = self.root / "work"
        work.mkdir()
        out = self.assert_ok("rename-map", "--add", "Legacy=Reworked", "--table", "CUnit",
                             "--why", "StarCoop", cwd=work)
        self.assertIn("added Legacy -> Reworked", out)
        table = work / "sc2cat-rename-map.tsv"
        self.assertTrue(table.is_file(), "the default map file lives in the working directory")
        body = table.read_text(encoding="utf-8")
        self.assertIn("Legacy\tReworked\tCUnit\tStarCoop\ttodo", body)

    def test_rename_map_lists_rows(self):
        work = self.root / "work"
        work.mkdir()
        self.assert_ok("rename-map", "--add", "Legacy=Reworked", cwd=work)
        out = self.assert_ok("rename-map", cwd=work)
        self.assertIn("1 rows (done 0 / todo 1)", out)
        self.assertIn("Legacy", out)

    def test_rename_map_updates_an_existing_row(self):
        work = self.root / "work"
        work.mkdir()
        self.assert_ok("rename-map", "--add", "Legacy=Reworked", cwd=work)
        out = self.assert_ok("rename-map", "--add", "Legacy=Other", cwd=work)
        self.assertIn("updated Legacy -> Other", out)

    def test_ref_check_conservation_passes_and_fails(self):
        work = self.root / "work"
        work.mkdir()
        baseline = self.root / "baseline"
        self.write(baseline / "a.xml", '<CUnit id="Legacy"/>\n')
        current = self.root / "current"
        self.write(current / "a.xml", '<CUnit id="Reworked"/>\n')
        table = work / "map.tsv"
        table.write_text("old_id\tnew_id\ttable\tdependency\tstatus\n"
                         "Legacy\tReworked\tCUnit\tStarCoop\tdone\n", encoding="utf-8")
        out = self.assert_ok("ref-check", "--baseline", baseline, "--current", current,
                             "--map", table)
        self.assertIn("Conservation: PASS (1 ids)", out)
        self.assertIn("OK", out)

        self.write(current / "b.xml", '<CUnit id="Legacy"/>\n')
        code, out, err = self.run_cli("ref-check", "--baseline", baseline,
                                      "--current", current, "--map", table)
        self.assertEqual(code, 1)
        self.assertIn("BROKEN", out)
        self.assertIn("Conservation: FAIL", err)


class LocaleCommandTests(CliCase, unittest.TestCase):
    def test_normalize_camel_cases_and_fills_twelve_locales(self):
        out = self.assert_ok("normalize", self.mod)
        self.assertIn("12 camel-case", out)
        dirs = sorted(path.name for path in self.mod.iterdir() if path.is_dir())
        self.assertIn("zhCN.SC2Data", dirs)
        self.assertNotIn("zhcn.sc2data", dirs)
        # Base.SC2Data is the local GameData, not a locale
        locales = [name for name in dirs if name.endswith(".SC2Data") and name != "Base.SC2Data"]
        self.assertEqual(len(locales), 12)

    def test_prune_locale_drops_the_prefix(self):
        (self.mod / "zhCN.SC2Data" / "LocalizedData" / "GameStrings.txt").write_bytes(
            b"Conversation/A=1\nButton/B=2\n")
        out = self.assert_ok("prune-locale", self.mod, "--drop-prefix", "Conversation/")
        self.assertIn("1 keys", out)
        body = (self.mod / "zhCN.SC2Data" / "LocalizedData" / "GameStrings.txt").read_text(
            encoding="utf-8")
        self.assertNotIn("Conversation/A", body)
        self.assertIn("Button/B=2", body)

    def test_prune_shadowing_uses_the_reference_keys(self):
        (self.mod / "zhCN.SC2Data" / "LocalizedData" / "GameStrings.txt").write_bytes(
            "Campaign/Key= english\nMod/Only=own\n".encode("utf-8"))
        reference = self.write(self.root / "reference.txt",
                               "Campaign/Key=战役\n".encode("utf-8"))
        out = self.assert_ok("prune-shadowing", self.mod, "--reference", reference)
        self.assertIn("1 keys", out)
        body = (self.mod / "zhCN.SC2Data" / "LocalizedData" / "GameStrings.txt").read_text(
            encoding="utf-8")
        self.assertNotIn("Campaign/Key", body)
        self.assertIn("Mod/Only", body)

    def test_localize_replaces_or_appends(self):
        out = self.assert_ok("localize", self.mod, "--locale", "zhCN",
                             "--set", "Unit/Name/Marine=陆战队员X",
                             "--set", "Unit/Name/New=新")
        self.assertIn("zhCN ->", out)
        self.assertIn("replaced 1", out)
        self.assertIn("added 1", out)
        body = (self.mod / "zhCN.SC2Data" / "LocalizedData" / "GameStrings.txt").read_text(
            encoding="utf-8")
        self.assertIn("Unit/Name/Marine=陆战队员X", body)
        self.assertIn("Unit/Name/New=新", body)

    def test_localize_requires_key_value(self):
        code, _out, err = self.run_cli("localize", self.mod, "--set", "NoEquals")
        self.assertEqual(code, 1)
        self.assertIn("key=value", err)


class PackagingCommandTests(CliCase, unittest.TestCase):
    def add_twelve_locales(self):
        """A shipped map carries all 12 camel-case locale directories."""
        for name in ("enUS", "koKR", "esES", "deDE", "frFR", "ruRU", "zhCN", "zhTW", "ptBR",
                     "plPL", "esMX", "itIT"):
            self.write(self.map / f"{name}.SC2Data" / "LocalizedData" / "GameStrings.txt",
                       "A=B\n")

    def build_package(self, pack=True):
        package = self.root / "pkg"
        (package / "Maps" / "Campaign").mkdir(parents=True, exist_ok=True)
        (package / "Mods").mkdir(parents=True, exist_ok=True)
        if pack:
            self.assert_ok("pack", self.map, "--out",
                           package / "Maps" / "Campaign" / "traynor01.SC2Map")
        for path in self.mod.rglob("*"):
            if path.is_file():
                target = package / "Mods" / "kit.SC2Mod" / path.relative_to(self.mod)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        return package

    def test_pack_and_unpack_round_trip(self):
        archive = self.root / "out.SC2Map"
        out = self.assert_ok("pack", self.map, "--out", archive)
        self.assertIn("bytes", out)
        self.assertEqual(archive.read_bytes()[:4], b"MPQ\x1a")
        target = self.root / "unpacked"
        out = self.assert_ok("unpack", archive, "--out", target)
        self.assertIn("files to", out)
        self.assertEqual((target / "Triggers").read_bytes(),
                         (self.map / "Triggers").read_bytes())
        self.assertEqual((target / "zhCN.SC2Data" / "LocalizedData"
                          / "TriggerStrings.txt").read_bytes(),
                         (self.map / "zhCN.SC2Data" / "LocalizedData"
                          / "TriggerStrings.txt").read_bytes())

    def test_pack_defaults_the_output_name(self):
        self.assert_ok("pack", self.map)
        self.assertTrue(Path(f"{self.map}.SC2Map").is_file())

    def test_package_writes_metadata_and_a_zip(self):
        package = self.build_package()
        out = self.assert_ok("package", package, "--name", "自由日 · 萨尔那加狂热者",
                             "--campaign", "wol", "--mod", "kit.SC2Mod")
        self.assertIn("metadata.json", out)
        meta = json.loads((package / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["name"], "自由日 · 萨尔那加狂热者")
        self.assertEqual(meta["campaign"], "wol")
        self.assertEqual(meta["miyin"]["mods"], ["kit.SC2Mod"])
        self.assertEqual(meta["miyin"]["id"], "devkit.自由日-·-萨尔那加狂热者")
        archive = package.with_suffix(".zip")
        self.assertTrue(archive.is_file())
        with zipfile.ZipFile(archive) as handle:
            names = handle.namelist()
        self.assertIn("metadata.json", names)
        self.assertTrue(any(name.startswith("Maps/") for name in names))
        self.assertTrue(any(name.startswith("Mods/") for name in names))

    def test_package_honours_an_explicit_output(self):
        package = self.build_package()
        out_zip = self.root / "custom.zip"
        self.assert_ok("package", package, "--name", "x", "--out", out_zip)
        self.assertTrue(out_zip.is_file())

    def test_doctor_accepts_a_complete_package(self):
        # 12 camel-case locale directories are what doctor expects from a shipped map.
        self.add_twelve_locales()
        package = self.build_package()
        self.assert_ok("package", package, "--name", "x")
        code, out, err = self.run_cli("doctor", package)
        self.assertEqual(code, 0, out + err)
        self.assertIn("All checks passed", out)
        self.assertIn("ok  trigger sync", out)

    def test_doctor_fails_a_package_without_metadata(self):
        package = self.build_package()
        package.mkdir(exist_ok=True)
        meta = package / "metadata.json"
        if meta.exists():
            meta.unlink()
        code, out, err = self.run_cli("doctor", package)
        self.assertEqual(code, 1)
        self.assertIn("FAIL metadata", out)

    def test_doctor_reads_a_zip_package(self):
        package = self.build_package()
        for name in ("enUS", "koKR", "esES", "deDE", "frFR", "ruRU", "zhCN", "zhTW", "ptBR",
                     "plPL", "esMX", "itIT"):
            self.write(self.map / f"{name}.SC2Data" / "LocalizedData" / "GameStrings.txt", "A=B\n")
        self.assert_ok("pack", self.map, "--out",
                       package / "Maps" / "Campaign" / "traynor01.SC2Map")
        self.assert_ok("package", package, "--name", "x")
        archive = package.with_suffix(".zip")
        code, out, err = self.run_cli("doctor", archive)
        self.assertEqual(code, 0, out + err)
        self.assertIn("All checks passed", out)


if __name__ == "__main__":
    unittest.main()
