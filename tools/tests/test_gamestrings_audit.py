from __future__ import annotations

import os
os.environ["SC2AGENT_UI_LANGUAGE"] = "en"

import importlib.util
import io
import sys
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace


TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
from sc2_test_process import run as run_test_process

SPEC = importlib.util.spec_from_file_location(
    "gamestrings_audit_tool",
    TOOLS_DIR / "audit-gamestrings-anchors.py",
)
assert SPEC is not None and SPEC.loader is not None
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


class StringReferenceTests(unittest.TestCase):
    def test_unconfirmed_consumer_labels_do_not_claim_missing_strings(self):
        for surface in ("weapon name", "status text", "command-card tooltip"):
            self.assertTrue(AUDIT.unconfirmed_issue(f"[Example.SC2Mod] Unconfirmed {surface}: key"))
        self.assertFalse(AUDIT.unconfirmed_issue("[Example.SC2Mod] Missing GameStrings.txt weapon name: key"))
        self.assertFalse(AUDIT.unconfirmed_issue("[Example.SC2Mod] Missing localization anchor: Unconfirmed X"))

    def test_optional_map_catalogs_at_cli_entry_points(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for suffix, registration, entry, skipped in (
                (".SC2Map", "", False, True),
                (".SC2Map", '<DataComponent Type="gada">GameData</DataComponent>', False, True),
                (".SC2Map", '<DataComponent Type="gada">Missing.xml</DataComponent>', False, False),
                (".SC2Map", "", True, False),
                (".SC2Mod", "", False, False),
            ):
                with self.subTest(suffix=suffix, registration=registration, entry=entry):
                    target = root / (str(len(list(root.iterdir()))) + suffix)
                    target.mkdir()
                    (target / "ComponentList.SC2Components").write_text(
                        f"<Components>{registration}</Components>", encoding="utf-8")
                    if entry:
                        base = target / "Base.SC2Data"
                        base.mkdir()
                        (base / "GameData.xml").write_text('<Includes><Catalog path="Missing.xml"/></Includes>')
                    for tool in ("audit-gamestrings-anchors.py", "audit-actor-and-card-integrity.py"):
                        run = run_test_process([sys.executable, str(TOOLS_DIR / tool), "--ui-language", "en",
                                              "--mod-dir", str(target)], capture_output=True, text=True)
                        self.assertEqual(run.returncode, 0 if skipped else 1, run.stdout + run.stderr)
                        self.assertEqual("not applicable" in run.stdout, skipped)
                        self.assertNotIn("anchors verified", run.stdout)
                        self.assertFalse((target / "Base.SC2Data/GameData").exists())

    def test_packed_dependency_catalog_is_parsed_from_member_stream(self):
        from sc2_components import component_path
        with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as folder:
            root = Path(folder).resolve()
            self.assertTrue(root.is_relative_to(TOOLS_DIR.resolve()))
            packed = root / 'Dep.SC2Mod'
            packed.write_bytes(b'archive placeholder; member backend is controlled')
            members = {
                'Base.SC2Data/GameData/UnitData.xml': b'<Catalog><CUnit id="Parent"><Name value="Unit/Name/##id##"/></CUnit></Catalog>',
                'zhCN.SC2Data/LocalizedData/GameStrings.txt': b'Unit/Name/Child=Child\n',
            }
            contents = {name.casefold(): raw for name, raw in members.items()}
            source = SimpleNamespace(path=packed, members={name.casefold(): {'name': name, 'size': len(raw)} for name, raw in members.items()},
                                     open=lambda name: io.BytesIO(contents[name.casefold()]))
            dep = component_path(packed)
            target = root / 'Target.SC2Map'
            data = target / 'Base.SC2Data/GameData'
            data.mkdir(parents=True)
            (data / 'UnitData.xml').write_bytes(b'<Catalog><CUnit id="Child" parent="Parent"/></Catalog>')
            strings = target / 'zhCN.SC2Data/LocalizedData/GameStrings.txt'
            strings.parent.mkdir(parents=True)
            strings.write_bytes(b'')
            before = packed.read_bytes()
            with patch('sc2_components.source_for', return_value=source), patch.object(
                    AUDIT, 'localization_sources', return_value=[(dep, None), (target, None)]):
                self.assertEqual(AUDIT.audit_mod_localization(target, fill=True, locale='zhCN'), [])
                contents['base.sc2data/gamedata/unitdata.xml'] = b'<Catalog><broken'
                issues = AUDIT.audit_mod_localization(target, fill=True, locale='zhCN')
            self.assertIn('Localization audit unconfirmed:', str(issues))
            self.assertEqual(strings.read_bytes(), b'')
            self.assertEqual(packed.read_bytes(), before)

    def test_expands_defaults_and_parent_templates_for_each_object(self):
        text = '''<Catalog>
          <CArmyCategory default="1"><Description value="Button/Tooltip/##id##"/></CArmyCategory>
          <CArmyCategory id="Marine"/>
          <CArmyCategory id="Parent"><Description value="Unit/Tooltip/##id##"/></CArmyCategory>
          <CArmyCategory id="Child" parent="Parent"/>
          <CArmyCategory id="Override"><Description value="Button/Tooltip/Specific"/></CArmyCategory>
        </Catalog>'''
        self.assertEqual(AUDIT.extract_string_references(text), {
            'Button/Tooltip/Marine', 'Unit/Tooltip/Parent',
            'Unit/Tooltip/Child', 'Button/Tooltip/Specific'})
        self.assertEqual(AUDIT.extract_string_references('<Catalog><CButton default="1"><Tooltip value="Button/Tooltip/##id##"/></CButton></Catalog>'), set())

    def test_dependency_strings_and_cross_file_inheritance_do_not_need_fill(self):
        with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as folder:
            mods = Path(folder) / 'Mods'
            dep, target = mods / 'Dep.SC2Mod', mods / 'Main.SC2Mod'
            for mod in (dep, target):
                (mod / 'Base.SC2Data/GameData').mkdir(parents=True)
                (mod / 'ComponentList.SC2Components').write_text('<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>')
                (mod / 'DocumentInfo').write_text('<DocInfo/>')
                for locale in ('enUS', 'zhCN'):
                    strings = mod / f'{locale}.SC2Data/LocalizedData/GameStrings.txt'
                    strings.parent.mkdir(parents=True)
                    strings.write_text('')
            (target / 'DocumentInfo').write_text('<DocInfo><Dependencies><Value>file:Mods/Dep.SC2Mod</Value></Dependencies></DocInfo>')
            (dep / 'Base.SC2Data/GameData/ArmyCategoryData.xml').write_text('<Catalog><CArmyCategory id="Parent"><Description value="Button/Tooltip/##id##"/></CArmyCategory></Catalog>')
            (dep / 'Base.SC2Data/GameData/BehaviorData.xml').write_text('<Catalog><CBehaviorBuff default="1"><Name value="Behavior/Name/##id##"/></CBehaviorBuff><CBehaviorBuff id="Existing"><Name value="Behavior/Name/Existing"/></CBehaviorBuff></Catalog>')
            (target / 'Base.SC2Data/GameData/BehaviorData.xml').write_text('<Catalog><CBehaviorBuff id="Existing"/><CBehaviorBuff id="Internal"/></Catalog>')
            (target / 'Base.SC2Data/GameData/ArmyCategoryData.xml').write_text('<Catalog><CArmyCategory id="Marine" parent="Parent"/></Catalog>')
            (dep / 'zhCN.SC2Data/LocalizedData/GameStrings.txt').write_text('Button/Tooltip/Marine=Marine\n')
            self.assertEqual(AUDIT.audit_mod_localization(target, locale='zhCN'), [])
            self.assertEqual(AUDIT.audit_mod_localization(target, fill=True, locale='zhCN'), [])
            self.assertEqual((target / 'zhCN.SC2Data/LocalizedData/GameStrings.txt').read_bytes(), b'')
            self.assertIn('Button/Tooltip/Marine', str(AUDIT.audit_mod_localization(target, locale='enUS')))
            (target / 'Base.SC2Data/GameData/DefaultData.xml').write_text('<Catalog><CArmyCategory default="1"><Description value="Unit/Tooltip/##id##"/></CArmyCategory><CArmyCategory id="Missing"/></Catalog>')
            self.assertIn('Unit/Tooltip/Missing', str(AUDIT.audit_mod_localization(target, locale='zhCN')))

    def test_incomplete_dependency_evidence_is_not_ignored(self):
        with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as folder:
            mod = Path(folder) / 'Mods/Main.SC2Mod'
            (mod / 'Base.SC2Data/GameData').mkdir(parents=True)
            (mod / 'ComponentList.SC2Components').write_text('<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>')
            (mod / 'DocumentInfo').write_text('<DocInfo><Dependencies><Value>file:Mods/Missing.SC2Mod</Value></Dependencies></DocInfo>')
            strings = mod / 'zhCN.SC2Data/LocalizedData/GameStrings.txt'
            strings.parent.mkdir(parents=True)
            strings.write_text('')
            self.assertIn('missing dependency', str(AUDIT.audit_mod_localization(mod, locale='zhCN')))

    def test_unavailable_locale_evidence_blocks_fill_instead_of_claiming_missing(self):
        with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as folder:
            mod = Path(folder)
            data = mod / 'Base.SC2Data/GameData'
            data.mkdir(parents=True)
            (data / 'ButtonData.xml').write_text('<Catalog><CButton id="Marine"><Tooltip value="Button/Tooltip/##id##"/></CButton></Catalog>')
            strings = mod / 'enUS.SC2Data/LocalizedData/GameStrings.txt'
            strings.parent.mkdir(parents=True)
            strings.write_text('')
            (strings.parent / 'ObjectStrings.txt').write_text('Button/Tooltip/Marine=Text\n')
            metadata = (mod, {'enus.sc2data/localizeddata/gamestrings.txt',
                              'enus.sc2data/localizeddata/objectstrings.txt'}, {'enUS': False})
            with patch.object(AUDIT, 'localization_sources', return_value=[(mod, metadata)]):
                issues = AUDIT.audit_mod_localization(mod, fill=True)
            self.assertIn('Localization audit unconfirmed: enUS', str(issues))
            self.assertNotIn('Missing GameStrings', str(issues))
            self.assertEqual(strings.read_bytes(), b'')

    def test_inheritance_cycle_is_an_error_not_a_clean_audit(self):
        text = '<Catalog><CUnit id="A" parent="B"/><CUnit id="B" parent="A"/></Catalog>'
        with self.assertRaisesRegex(ValueError, 'inheritance cycle'):
            AUDIT.extract_string_references(text)

    def test_later_scalar_override_does_not_require_obsolete_anchor(self):
        text = '<Catalog><CButton id="A"><Tooltip value="Button/Tooltip/Old"/></CButton><CButton id="A"><Tooltip value="Button/Tooltip/Current"/></CButton></Catalog>'
        self.assertEqual(AUDIT.extract_string_references(text), {'Button/Tooltip/Current'})

    def test_chinese_locale_and_english_default_are_independent(self) -> None:
        with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as folder:
            mod = Path(folder)
            data = mod / "Base.SC2Data" / "GameData"
            data.mkdir(parents=True)
            (data / "UnitData.xml").write_text('<Catalog><CUnit id="Example"><Name value="Unit/Name/Example"/></CUnit></Catalog>', encoding="utf-8")
            for locale in ("enUS", "zhCN"):
                target = mod / f"{locale}.SC2Data" / "LocalizedData"
                target.mkdir(parents=True)
                (target / "GameStrings.txt").write_text("", encoding="utf-8")
                (target / "ObjectStrings.txt").write_text("Unit/Name/Example=示例\n", encoding="utf-8")
            self.assertEqual(len(AUDIT.audit_mod_localization(mod)), 1)
            self.assertEqual(AUDIT.audit_mod_localization(mod, fill=True, locale="zhCN"), [])
            self.assertEqual(len(AUDIT.audit_mod_localization(mod)), 1)
            self.assertEqual((mod / "enUS.SC2Data/LocalizedData/GameStrings.txt").read_text(), "")
    def test_extracts_description_keys(self) -> None:
        text = (
            '<Catalog><CButton id="Example">'
            '<Description value="Button/Description/Example"/>'
            "</CButton></Catalog>"
        )
        self.assertIn(
            "Button/Description/Example",
            AUDIT.extract_string_references(text),
        )

    def test_ignores_literal_description_text(self) -> None:
        text = (
            '<Catalog><CButton id="Example">'
            '<Description value="Literal text"/>'
            "</CButton></Catalog>"
        )
        self.assertEqual(AUDIT.extract_string_references(text), set())


MENU = "Button/Name/PassiveMenu"
OWNED = "Upgrade/Name/PassiveOwned"

class CardConsumerNameTests(unittest.TestCase):
    @staticmethod
    def put(root, name, body):
        path = root / "Base.SC2Data/GameData" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<Catalog>" + body + "</Catalog>", encoding="utf-8")

    @staticmethod
    def strings(root, kind, content):
        path = root / "zhCN.SC2Data/LocalizedData" / (kind + "Strings.txt")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def fixture(self, root):
        self.put(root, "UnitData.xml", '<CUnit id="Drone"><CardLayouts CardId="P001">'
                    '<LayoutButtons Face="PassiveMenu" Type="Submenu" Row="1" Column="4"/>'
                    '<LayoutButtons Face="Talent" Type="Passive" Requirements="NeedsOwned" Row="2" Column="0"/>'
                    '<LayoutButtons Face="NeverMounted" Type="AbilCmd" AbilCmd="Unused,Execute" Row="0" Column="4"/>'
                    '</CardLayouts></CUnit>')
        self.put(root, "ButtonData.xml", '<CButton id="PassiveMenu"/><CButton id="Talent">'
                    '<Name value="UserData/RogueTalents/MyTalent_NameStr"/></CButton>'
                    '<CButton id="EditorOnly"/><CButton id="NeverMounted"/>')
        self.put(root, "RequirementData.xml", '<CRequirement id="NeedsOwned">'
                    '<NodeArray index="Use" Link="Nested"/><NodeArray index="Show" Link="ShowOnly"/>'
                    '</CRequirement>')
        self.put(root, "RequirementNodeData.xml", '<CRequirementAnd id="Nested"><OperandArray Link="OwnedCount"/></CRequirementAnd>'
                    '<CRequirementCountUpgrade id="OwnedCount"><Count Link="PassiveOwned" State="CompleteOnly"/></CRequirementCountUpgrade>'
                    '<CRequirementCountUpgrade id="ShowOnly"><Count Link="Hidden" State="CompleteOnly"/></CRequirementCountUpgrade>')
        self.put(root, "UpgradeData.xml", '<CUpgrade id="PassiveOwned"/><CUpgrade id="Hidden"/>')
        game = self.strings(root, "Game", "UserData/RogueTalents/MyTalent_NameStr=Talent\n")
        self.strings(root, "Object", MENU + "=Editor label\n" + OWNED + "=Editor marker\n")
        return game

    def test_mounted_weapon_name_requires_game_table_but_hidden_and_unmounted_do_not(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.put(root, "UnitData.xml", '<CUnit id="Defender"><WeaponArray Link="Spines"/>'
                     '<WeaponArray Link="Hidden"/></CUnit>')
            self.put(root, "WeaponData.xml", '<CWeaponLegacy id="Spines"><Name value="Weapon/Name/EditorOnly"/>'
                     '<DisplayName value="Weapon/Name/Spines"/></CWeaponLegacy>'
                     '<CWeaponLegacy id="Hidden"><Options index="Hidden" value="1"/></CWeaponLegacy>'
                     '<CWeaponLegacy id="Unused"/>')
            self.strings(root, "Object", 'Weapon/Name/Spines=Spines\nWeapon/Name/Hidden=Hidden\nWeapon/Name/Unused=Unused\nWeapon/Name/EditorOnly=Editor\n')
            game = self.strings(root, "Game", '')
            issues = AUDIT.audit_mod_localization(root, locale="zhCN")
            self.assertEqual(len(issues), 1, issues)
            self.assertIn('Weapon/Name/Spines', issues[0])
            self.assertIn('Unit/Defender', issues[0])
            game.write_text('Weapon/Name/Spines=Spines\n', encoding='utf-8')
            self.assertEqual(AUDIT.audit_mod_localization(root, locale="zhCN"), [])

    def test_implicit_names_are_audited_and_editor_values_do_not_satisfy_them(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            game = self.fixture(root)
            before = game.read_bytes()
            issues = AUDIT.audit_mod_localization(root, fill=True, locale="zhCN")
            self.assertEqual(len(issues), 2)
            self.assertTrue(any(MENU in item and "Drone" in item and "P001" in item for item in issues), issues)
            self.assertTrue(any(OWNED in item and "OwnedCount" in item and "Talent" in item for item in issues), issues)
            self.assertEqual(game.read_bytes(), before)

    def test_use_names_include_hidden_behaviors_and_units_but_not_show_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root, dependency = base / "Target.SC2Mod", base / "Names.SC2Mod"
            game = self.fixture(root)
            self.put(root, "RequirementNodeData.xml",
                     '<CRequirementAnd id="Nested"><OperandArray value="Known"/><OperandArray value="Built"/></CRequirementAnd>'
                     '<CRequirementCountBehavior id="Known"><Count Link="Route" State="CompleteOnlyAtUnit"/></CRequirementCountBehavior>'
                     '<CRequirementCountUnit id="Built"><Count Link="Drone" State="CompleteOnly"/></CRequirementCountUnit>'
                     '<CRequirementCountBehavior id="ShowOnly"><Count Link="Internal"/></CRequirementCountBehavior>')
            self.put(root, "BehaviorData.xml",
                     '<CBehaviorBuff id="Route"><InfoFlags index="Hidden" value="1"/><Name value="Behavior/Name/Eligible"/></CBehaviorBuff>'
                     '<CBehaviorBuff id="Internal"><InfoFlags index="Hidden" value="1"/></CBehaviorBuff>')
            self.strings(root, "Object", "Behavior/Name/Eligible=Editor label\n")
            self.strings(dependency, "Game", MENU + "=Menu\n")
            before = game.read_bytes()
            with patch.object(AUDIT, "localization_sources", return_value=[(dependency, None), (root, None)]):
                issues = AUDIT.audit_mod_localization(root, fill=True, locale="zhCN")
                self.assertTrue(any("Behavior/Name/Eligible" in i and "Known" in i for i in issues), issues)
                self.assertTrue(any("Unit/Name/Drone" in i and "Built" in i for i in issues), issues)
                self.assertEqual(game.read_bytes(), before)
                self.strings(dependency, "Game", MENU + "=Menu\nBehavior/Name/Eligible=Eligible\nUnit/Name/Drone=Drone\n")
                self.assertEqual(AUDIT.audit_mod_localization(root, locale="zhCN"), [])

    def test_same_locale_dependency_names_and_intentional_editor_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "Target.SC2Mod"
            dependency = base / "Names.SC2Mod"
            self.fixture(root)
            self.strings(dependency, "Game", MENU + "=Menu\n" + OWNED + "=Owned\n")
            with patch.object(AUDIT, "localization_sources", return_value=[(dependency, None), (root, None)]):
                self.assertEqual(AUDIT.audit_mod_localization(root, locale="zhCN"), [])

    def test_generic_status_icon_and_implicit_name_still_require_game_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.put(root, "BehaviorData.xml", '<CBehaviorBuff id="Incubating"/>'
                     '<CBehaviorBuff id="Hidden"><InfoFlags index="Hidden" value="1"/></CBehaviorBuff>')
            game = self.strings(root, "Game", "Behavior/Tooltip/Incubating=Can spawn locusts\n")
            self.strings(root, "Object", "Behavior/Name/Incubating=Incubation\nBehavior/Name/Hidden=Internal\n")
            before = game.read_bytes()
            issues = AUDIT.audit_mod_localization(root, fill=True, locale="zhCN")
            self.assertEqual(len(issues), 1, issues)
            self.assertIn("status text: Behavior/Name/Incubating", issues[0])
            self.assertEqual(game.read_bytes(), before)
            with game.open('a', encoding='utf-8') as output:
                output.write("Behavior/Name/Incubating=Incubation\n")
            self.assertEqual(AUDIT.audit_mod_localization(root, locale="zhCN"), [])

    def test_player_tooltip_and_visible_status_need_game_strings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.put(root, "UnitData.xml", '<CUnit id="Drone"><CardLayouts>'
                     '<LayoutButtons Face="Action" Type="Passive" Row="0" Column="0"/>'
                     '<LayoutButtons Face="MenuOnly" Type="Passive" Row="0" Column="1"/>'
                     '</CardLayouts></CUnit>')
            self.put(root, "ButtonData.xml", '<CButton default="1"><Tooltip value="Button/Tooltip/##id##"/></CButton>'
                     '<CButton id="Action"><Tooltip value="Button/Tooltip/Action"/></CButton>'
                     '<CButton id="MenuOnly"/><CButton id="Unmounted"><Tooltip value="Button/Tooltip/Unmounted"/></CButton>')
            self.put(root, "BehaviorData.xml", '<CBehaviorBuff id="Visible"><InfoIcon value="visible.dds"/>'
                     '<Name value="Behavior/Name/Visible"/><Tooltip value="Behavior/Tooltip/Visible"/></CBehaviorBuff>'
                     '<CBehaviorBuff id="Internal" parent="Visible"><InfoFlags index="Hidden" value="1"/>'
                     '<Name value="Behavior/Name/Internal"/><Tooltip value="Behavior/Tooltip/Internal"/></CBehaviorBuff>')
            self.put(root, "EffectData.xml", '<CEffectDamage id="Internal"><Name value="Effect/Name/Internal"/></CEffectDamage>'
                     '<CEffectDamage id="Broken"><Name value="Effect/Name/Broken"/></CEffectDamage>')
            game = self.strings(root, "Game", "Button/Name/Action=Action\nButton/Name/MenuOnly=Menu\n")
            self.strings(root, "Object", "Button/Tooltip/Action=Action tooltip\n"
                         "Button/Tooltip/Unmounted=Editor-only button\n"
                         "Behavior/Name/Visible=Status\nBehavior/Tooltip/Visible=Status tooltip\n"
                         "Behavior/Name/Internal=Hidden\nBehavior/Tooltip/Internal=Hidden tooltip\n"
                         "Effect/Name/Internal=Editor-only effect\n")
            before = game.read_bytes()
            problems = AUDIT.audit_mod_localization(root, fill=True, locale="zhCN")
            self.assertEqual(len(problems), 4, problems)
            self.assertTrue(any("command-card tooltip: Button/Tooltip/Action" in issue for issue in problems))
            self.assertTrue(any("status text: Behavior/Name/Visible" in issue for issue in problems))
            self.assertTrue(any("status text: Behavior/Tooltip/Visible" in issue for issue in problems))
            self.assertTrue(any("anchor: Effect/Name/Broken" in issue for issue in problems))
            self.assertEqual(game.read_bytes(), before)

            rejected = AUDIT.audit_mod_localization(
                root, locale="zhCN", confirmed_tooltip="Button/Tooltip/Unmounted",
            )
            self.assertIn("no confirmed command-card consumer", rejected[0])
            self.assertEqual(game.read_bytes(), before)

            action = "Button/Tooltip/Action"
            restored = AUDIT.audit_mod_localization(root, locale="zhCN", confirmed_tooltip=action)
            self.assertEqual(len(restored), 3, restored)
            self.assertTrue(all(action not in issue for issue in restored), restored)
            ending = b"\r\n" if before.endswith(b"\r\n") else b"\n"
            self.assertEqual(game.read_bytes(), before + b"Button/Tooltip/Action=Action tooltip" + ending)
            self.assertEqual(AUDIT.audit_mod_localization(root, locale="zhCN", confirmed_tooltip=action), restored)
            self.assertEqual(game.read_bytes(), before + b"Button/Tooltip/Action=Action tooltip" + ending)

    def test_confirmed_tooltip_rejects_duplicate_object_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.put(root, "UnitData.xml", '<CUnit id="Drone"><CardLayouts>'
                     '<LayoutButtons Face="Action" Type="Passive" Row="0" Column="0"/>'
                     '</CardLayouts></CUnit>')
            self.put(root, "ButtonData.xml", '<CButton id="Action">'
                     '<Tooltip value="Button/Tooltip/Action"/></CButton>')
            game = self.strings(root, "Game", "Button/Name/Action=Action\n")
            self.strings(root, "Object", "Button/Tooltip/Action=First\nButton/Tooltip/Action=Second\n")
            original = game.read_bytes()
            problems = AUDIT.audit_mod_localization(root, locale="zhCN", confirmed_tooltip="Button/Tooltip/Action")
            self.assertIn("Duplicate localization anchor", problems[0])
            self.assertEqual(game.read_bytes(), original)


    def test_command_card_name_template_keeps_inherited_button_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            dependency = base / "Names.SC2Mod"
            target = base / "Target.SC2Mod"
            self.put(dependency, "ButtonData.xml", """
                <CButton default="1"><Name value="Button/Name/##id##"/></CButton>
                <CButton id="BaseAttack"/>
                <CButton id="InheritAttack" parent="BaseAttack"/>
                <CButton id="SharedName"><Name value="Button/Name/Shared_##id##"/></CButton>
                <CButton id="LockedTemplate" default="1">
                    <Name value="Button/Name/Locked_##id##"/>
                </CButton>
                <CButton id="ConcreteLock" parent="LockedTemplate"/>
            """)
            self.put(target, "ButtonData.xml", """
                <CButton id="InheritAttackTwice" parent="InheritAttack"/>
                <CButton id="OverrideAttack" parent="BaseAttack">
                    <Name value="Button/Name/##id##"/>
                </CButton>
                <CButton id="InheritExplicitTemplate" parent="SharedName"/>
                <CButton id="InheritConcreteLock" parent="ConcreteLock"/>
            """)
            self.put(target, "UnitData.xml", """
                <CUnit id="Probe"><CardLayouts>
                    <LayoutButtons Face="InheritAttackTwice" Type="Passive" Row="0" Column="0"/>
                    <LayoutButtons Face="OverrideAttack" Type="Passive" Row="0" Column="1"/>
                    <LayoutButtons Face="InheritExplicitTemplate" Type="Passive" Row="0" Column="2"/>
                    <LayoutButtons Face="ConcreteLock" Type="Passive" Row="0" Column="3"/>
                    <LayoutButtons Face="InheritConcreteLock" Type="Passive" Row="0" Column="4"/>
                </CardLayouts></CUnit>
            """)
            self.strings(dependency, "Game", "Button/Name/BaseAttack=Attack\n"
                         "Button/Name/Shared_SharedName=Shared\n"
                         "Button/Name/Locked_ConcreteLock=Locked\n")
            game = self.strings(target, "Game", "")
            with patch.object(AUDIT, "localization_sources", return_value=[(dependency, None), (target, None)]):
                issues = AUDIT.audit_mod_localization(target, locale="zhCN")
            self.assertEqual(len(issues), 1, issues)
            self.assertIn("Missing GameStrings.txt command-card name: Button/Name/OverrideAttack", issues[0])
            self.assertEqual(game.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
