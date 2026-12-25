import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
from sc2_test_process import run as run_test_process

SPEC = importlib.util.spec_from_file_location('command_card_audit', TOOLS / 'audit-actor-and-card-integrity.py')
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


class CommandCardAuditTests(unittest.TestCase):
    def test_basic_commands_are_opt_in_and_advisory(self):
        with tempfile.TemporaryDirectory() as folder:
            mod = Path(folder) / "Demo.SC2Mod"
            data = mod / "Base.SC2Data/GameData"
            data.mkdir(parents=True)
            (mod / "ComponentList.SC2Components").write_text("<Components/>")
            (mod / "DocumentInfo").write_text("<DocInfo/>")
            commands = ["move,Move", "stop,Stop", "move,HoldPos", "move,Patrol", "attack,Execute"]
            buttons = "".join(
                f'<LayoutButtons index="{i}" Face="F{i}" Type="AbilCmd" AbilCmd="{cmd}" Row="0" Column="{i}"/>'
                for i, cmd in enumerate(commands))
            (data / "UnitData.xml").write_text(f'''<Catalog>
              <CUnit id="Parent"><Speed value="0"/><AbilArray Link="move"/><AbilArray Link="stop"/>
                <AbilArray Link="attack"/><CardLayouts index="0">{buttons}</CardLayouts></CUnit>
              <CUnit id="Child" parent="Parent"><CardLayouts index="0">
                <LayoutButtons index="0" Requirements="Tech"/>
                <LayoutButtons index="1" removed="1"/>
                <LayoutButtons index="2" Type="Undefined" Face="F2" AbilCmd="move,HoldPos"/>
              </CardLayouts></CUnit>
              <CUnit id="DemoBurrowed"><AbilArray Link="burrowedStop"/>
                <AbilArray Link="BurrowDemoUp"/></CUnit>
              <CUnit id="Building"><AbilArray Link="TowerUproot"/></CUnit>
              <CUnit id="Walker"><AbilArray Link="move"/></CUnit></Catalog>''')
            policy = Path(folder) / "rules.json"
            policy.write_text('{"DemoBurrowed":{"ignore":["burrowedStop,Stop"],"require":["Custom,Execute"]}}')

            def run(*options):
                result = run_test_process([sys.executable, str(TOOLS / "audit-actor-and-card-integrity.py"),
                                         "--mode", "effective", "--mod-dir", str(mod), "--mods-dir",
                                         folder, "--json", *options], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout[:350])
                return json.loads(result.stdout)["targets"][0]["units"]

            self.assertNotIn("basic_commands", run()[0])
            reports = {u["unit"]: u["basic_commands"] for u in run("--basic-policy", str(policy))}
            states = {k: {c["command"]: c["status"] for c in v["checks"]} for k, v in reports.items()}
            self.assertEqual(states["Parent"], dict.fromkeys(commands, "present"))
            self.assertEqual(states["Child"]["move,Move"], "check_locked_and_unlocked")
            self.assertEqual(states["Child"]["stop,Stop"], "missing_main_button")
            self.assertEqual(states["Child"]["attack,Execute"], "missing_main_button")
            self.assertTrue(reports["Child"]["removed_buttons"])
            self.assertEqual(states["Child"]["move,HoldPos"], "hidden_or_inactive")
            self.assertEqual(reports["Child"]["main_index_gaps"], [[1, 1]])
            self.assertEqual(states["DemoBurrowed"], {"burrowedStop,Stop": "exception",
                             "BurrowDemoUp,Execute": "missing_main_button", "Custom,Execute": "missing_ability"})
            self.assertEqual(states["Building"]["TowerUproot,Execute"], "missing_main_button")
            self.assertEqual(states["Walker"]["move,AcquireMove"], "missing_main_button")
            self.assertEqual(states["Walker"]["stop,Stop"], "missing_ability")
            policy.write_text('{"DemoBurrowed":{"ignore":"stop,Stop"}}')
            invalid = run_test_process([sys.executable, str(TOOLS / "audit-actor-and-card-integrity.py"),
                                      "--basic-policy", str(policy), "--ui-language", "zh-CN"],
                                     capture_output=True)
            self.assertEqual(invalid.returncode, 2)
            self.assertIn(b"Ability,Command", invalid.stderr)

    def test_cleared_slots_require_explicit_local_face_and_type(self):
        local = {"root": "Demo.SC2Mod", "file": "UnitData.xml"}
        empty = dict(face="", type="Undefined", card_index="0", button_index="7",
                     sources={"Face": local, "Type": local})
        buttons = [empty, dict(empty, face="Passive"), dict(empty, type="AbilCmd"),
                   dict(empty, sources={"Type": local}),
                   dict(empty, sources={"Type": local, "Face": {"root": "Base.SC2Mod"}})]
        target = dict(component=local["root"], units=[dict(unit="Demo", buttons=buttons)])
        self.assertEqual([s["button_index"] for s in AUDIT.cleared_slots(target)], ["7"])

    def test_quick_morph_cancel_and_burrow(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            (data / 'AbilData.xml').write_text(
                '<Catalog><CAbilMorph id="Evolve"><CmdButtonArray index="Cancel"/></CAbilMorph>'
                '<CAbilMorph id="Up"><CmdButtonArray index="Execute" DefaultButtonFace="BurrowUp"/>'
                '</CAbilMorph></Catalog>')
            for col, face, expected in [('4', 'BurrowUp', 0), ('3', 'BurrowUp', 1), ('4', 'BurrowDown', 1)]:
                (data / 'UnitData.xml').write_text(
                    '<Catalog><CUnit id="Test"><CardLayouts index="0">'
                    f'<LayoutButtons Row="2" Column="{col}" Face="{face}" Type="AbilCmd" AbilCmd="Up,Execute"/>'
                    f'<LayoutButtons Row="2" Column="{col}" Face="Cancel" Type="AbilCmd" AbilCmd="Evolve,Cancel"/>'
                    '</CardLayouts></CUnit></Catalog>')
                errors, warnings = AUDIT.check_command_card_layouts(data)
                self.assertFalse(errors)
                self.assertEqual(len(warnings), expected)

    def test_invalid_entries_fail_default_audit_including_inherited_pages(self):
        with tempfile.TemporaryDirectory(dir=TOOLS) as folder:
            mod = Path(folder) / 'Cards.SC2Mod'
            data = mod / 'Base.SC2Data/GameData'
            data.mkdir(parents=True)
            path = data / 'UnitData.xml'
            valid = '''<LayoutButtons index="8" removed="1"/>
                <LayoutButtons index="9" Row="0" Column="0"/>
                <LayoutButtons><Face value="Attack"/><Type value="Passive"/>
                <Row value="0"/><Column value="0"/></LayoutButtons>'''
            template = '<Catalog><CUnit id="Scout"><CardLayouts index="1">{}</CardLayouts>{}</CUnit></Catalog>'
            path.write_text(template.format(valid, ''), encoding='utf-8')
            command = [sys.executable, str(SPEC.origin), '--mod-dir', str(mod), '--json', '--ui-language', 'en']
            result = run_test_process(command, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            suffixes = ['Requirements="" Row="0" Column="0"', 'AbilCmd="" Row="0"',
                        *(['AbilCmd="" Row="0" Column="0"'] * 3), 'AbilCmd="" Row="2" Column="2"']
            cleared = ''.join(f'<LayoutButtons index="{i}" Face="" Type="Undefined" {suffix}/>'
                              for i, suffix in enumerate(suffixes, 7))
            invalid = cleared + '<LayoutButtons Row="0" Column="0"/>'
            invalid += '<LayoutButtons index="14"><Face value=""/><Type value="Undefined"/></LayoutButtons>'
            path.write_text(template.format(invalid, '<CardLayouts/>'), encoding='utf-8')
            result = run_test_process(command, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 1, result.stderr)
            errors = json.loads(result.stdout)['errors']
            self.assertEqual(len(errors), 9, errors)
            self.assertTrue(all('UnitData.xml' in error and 'Scout/CardLayouts' in error for error in errors))
            for i in range(7, 13):
                self.assertTrue(any(f'index={i})' in error and 'removed="1"' in error for error in errors))
            self.assertTrue(any('coordinate-only' in error for error in errors))
            self.assertTrue(any('empty CardLayouts' in error for error in errors))

    def test_batch_maps_report_coverage_and_continue_after_failed_targets(self):
        with tempfile.TemporaryDirectory(dir=TOOLS) as folder:
            root = Path(folder)
            mods = root / 'Mods'

            def write_component(path, declaration, xml):
                data = path / 'Base.SC2Data/GameData'
                data.mkdir(parents=True)
                (path / 'ComponentList.SC2Components').write_text(
                    '<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>',
                    encoding='utf-8')
                (path / 'DocumentInfo').write_text(
                    f'<DocInfo><Dependencies>{declaration}</Dependencies></DocInfo>', encoding='utf-8')
                (data / 'UnitData.xml').write_text(xml, encoding='utf-8')
                return path

            patch = ('<Catalog><CUnit id="Scout"><CardLayouts index="0">'
                     '<LayoutButtons index="0" Face="Probe" Type="Passive" Row="2" Column="4"/>'
                     '</CardLayouts></CUnit></Catalog>')
            reference = '<Value>file:Mods/Common.SC2Mod</Value>'
            common = write_component(mods / 'Common.SC2Mod', '', patch.replace('Column="4"', 'Column="1"'))
            modified = write_component(root / 'Modified.SC2Map', reference, patch)
            inherited = write_component(root / 'Inherited.SC2Map', reference, '<Catalog/>')
            incomplete = write_component(root / 'Incomplete.SC2Map',
                                         '<Value>file:Mods/Missing.SC2Mod</Value>', patch)
            malformed = write_component(root / 'Malformed.SC2Map', reference, '<Catalog>')
            absent = root / 'Absent.SC2Map'
            command = [sys.executable, str(SPEC.origin), '--mode', 'effective', '--mods-dir', str(mods),
                       '--unit', 'Scout', '--ui-language', 'en']

            def invoke(targets, *flags):
                paths = [arg for target in targets for arg in ('--mod-dir', str(target))]
                return run_test_process([*command, *paths, *flags], capture_output=True, text=True, encoding='utf-8')

            paths = [modified, absent, malformed, incomplete, inherited]
            machine = invoke(paths, '--json')
            human = invoke(paths)
            self.assertEqual(machine.returncode, 1, machine.stderr)
            self.assertEqual(human.returncode, machine.returncode, human.stderr)
            targets = json.loads(machine.stdout)['targets']
            self.assertEqual([row['component'] for row in targets], list(map(str, paths)))
            self.assertTrue(targets[1]['error'])
            self.assertTrue(targets[2]['error'])
            self.assertFalse(targets[3]['dependencies_complete'])
            self.assertEqual(targets[0]['declared_dependencies'][0]['resolved_component'], str(common))
            for row, column, source in ((targets[0], '4', modified), (targets[4], '1', common)):
                card = row['units'][0]['buttons'][0]
                self.assertEqual(card['column'], column)
                self.assertEqual(card['sources']['Column']['root'], str(source))
                self.assertIn(f'Target: {row["component"]}', human.stdout)
            self.assertEqual(invoke([modified, incomplete], '--json').returncode, 0)
            self.assertEqual(invoke([modified, incomplete], '--strict', '--json').returncode, 1)

    def test_quick_mode_findings_and_exit_code_match_json(self):
        with tempfile.TemporaryDirectory(dir=TOOLS) as folder:
            mod = Path(folder) / 'Audit.SC2Mod'
            data = mod / 'Base.SC2Data' / 'GameData'
            data.mkdir(parents=True)
            (data / 'UnitData.xml').write_text('''<Catalog>
                <CUnit id="LocalUnit">
                  <CardLayouts index="0">
                    <LayoutButtons Face="A" Type="Passive" Row="1" Column="1"/>
                    <LayoutButtons Face="B" Type="Passive" Row="1" Column="1"/>
                  </CardLayouts>
                </CUnit>
            </Catalog>''', encoding='utf-8')
            command = [sys.executable, str(SPEC.origin), '--mod-dir', str(mod), '--strict', '--ui-language', 'en']
            plain = run_test_process([*command, '--mode', 'quick'], capture_output=True, text=True, encoding='utf-8')
            machine = run_test_process([*command, '--json'], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(plain.returncode, 1, plain.stderr)
            self.assertEqual(machine.returncode, plain.returncode, machine.stderr)
            report = json.loads(machine.stdout)
            self.assertEqual(report['mode'], 'quick')
            self.assertEqual(len(report['warnings']), 1)
            self.assertIn(report['warnings'][0], plain.stdout)

    def test_attack_slot_uses_main_card_and_coordinates(self):
        with tempfile.TemporaryDirectory(dir=TOOLS) as folder:
            game_data = Path(folder)
            (game_data / 'UnitData.xml').write_text('''<Catalog>
              <CUnit id="SubmenuPassive">
                <WeaponArray Link="Weapon"/>
                <CardLayouts index="1" CardId="P001">
                  <LayoutButtons index="4" Face="Talent" Type="Passive" Row="0" Column="4"/>
                </CardLayouts>
              </CUnit>
              <CUnit id="MainCardPassive">
                <WeaponArray Link="Weapon"/>
                <CardLayouts index="0">
                  <LayoutButtons index="4" Face="Talent" Type="Passive" Row="0" Column="2"/>
                </CardLayouts>
              </CUnit>
              <CUnit id="ReplacedAttack">
                <WeaponArray Link="Weapon"/>
                <CardLayouts index="0">
                  <LayoutButtons index="4" Face="Talent" Type="Passive" Row="0" Column="4"/>
                </CardLayouts>
              </CUnit>
            </Catalog>''', encoding='utf-8')

            errors, warnings = AUDIT.check_command_card_layouts(game_data)

        self.assertEqual(len(errors), 1, errors)
        self.assertIn("'ReplacedAttack'", errors[0])
        self.assertEqual(warnings, [])

    def test_effective_cli_resolves_dependencies_and_reports_removed_commands(self):
        with tempfile.TemporaryDirectory(dir=TOOLS) as folder:
            mods = Path(folder) / 'Mods'

            def write_mod(name, xml, dependency=''):
                root = mods / name
                data = root / 'Base.SC2Data' / 'GameData'
                data.mkdir(parents=True)
                (root / 'ComponentList.SC2Components').write_text(
                    '<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>',
                    encoding='utf-8')
                (root / 'DocumentInfo').write_text(
                    f'<DocInfo><Dependencies>{dependency}</Dependencies></DocInfo>', encoding='utf-8')
                (data / 'UnitData.xml').write_text(f'<Catalog>{xml}</Catalog>', encoding='utf-8')
                return root

            buttons = ''.join(
                f'<LayoutButtons index="{n}" Face="Skill{n}" Type="AbilCmd" AbilCmd="Skill,Execute" Row="0" Column="{n}"/>'
                for n in range(6))
            library = write_mod('Library.SC2Mod', f'''
                <CUnit id="Parent">
                  <AbilArray Link="Skill"/>
                  <CardLayouts index="0">{buttons}</CardLayouts>
                  <CardLayouts index="1" CardId="P001">
                    <LayoutButtons Face="Passive" Type="Passive" Row="0" Column="4"/>
                  </CardLayouts>
                </CUnit>''')
            (library / 'Base.SC2Data/GameData/AbilData.xml').write_text(
                '<Catalog><CAbilEffectInstant id="Skill"><InfoArray index="Execute"/></CAbilEffectInstant></Catalog>',
                encoding='utf-8')
            declaration = '<Value>file:Mods/Library.SC2Mod</Value>'
            before = write_mod('Before.SC2Mod', '<CUnit id="Child" parent="Parent"/>', declaration)
            after = write_mod('After.SC2Mod', '''
                <CUnit id="Child" parent="Parent"><CardLayouts index="0" removed="1"/></CUnit>''', declaration)
            command = [sys.executable, str(SPEC.origin), '--mod-dir', str(after), '--mods-dir', str(mods), '--baseline',
                       str(before), '--unit', 'Child', '--ui-language', 'en']
            result = run_test_process([*command, '--json'], capture_output=True, text=True, encoding='utf-8')
            plain = run_test_process([*command, '--mode', 'effective'], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(plain.returncode, result.returncode, plain.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['mode'], 'effective')
            records = [json.loads(line) for line in plain.stdout.splitlines() if line.startswith('{')]
            self.assertEqual([record for record in records if 'kind' in record], report['changes'])
            self.assertEqual(len(report['changes']), 6, report)
            self.assertEqual({change['kind'] for change in report['changes']}, {'removed'})
            unit = report['targets'][0]['units'][0]
            self.assertEqual(unit['inheritance'], ['Parent'])
            self.assertEqual([button['card_id'] for button in unit['buttons']], ['P001'])
            self.assertEqual(unit['buttons'][0]['sources']['Face']['object_id'], 'Parent')
            self.assertEqual(unit['collisions'], [])

    def test_effective_collision_reasons_and_show_use_distinction(self):
        from sc2_command_cards import audit_component

        with tempfile.TemporaryDirectory(dir=TOOLS) as folder:
            root = Path(folder) / 'Fixture.SC2Mod'
            data = root / 'Base.SC2Data' / 'GameData'
            data.mkdir(parents=True)
            (root / 'ComponentList.SC2Components').write_text(
                '<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>', encoding='utf-8')
            (root / 'DocumentInfo').write_text('<DocInfo/>', encoding='utf-8')
            for catalog, xml in {
                'Unit': '''
                    <CUnit id="Fixture">
                      <AbilArray Link="First"/><AbilArray Link="Second"/><AbilArray Link="Healing"/>
                      <CardLayouts>
                        <LayoutButtons Face="A" Type="AbilCmd" AbilCmd="First,Execute" Row="0" Column="0"/>
                        <LayoutButtons Face="B" Type="AbilCmd" AbilCmd="Second,Execute" Row="0" Column="0"/>
                        <LayoutButtons Face="C" Type="AbilCmd" AbilCmd="Healing,Execute" Row="0" Column="1"/>
                        <LayoutButtons Face="D" Type="Passive" Requirements="Hidden" Row="0" Column="1"/>
                        <LayoutButtons Face="E" Type="AbilCmd" AbilCmd="Missing,Execute" Row="0" Column="2"/>
                        <LayoutButtons Face="F" Type="Passive" Row="0" Column="2"/>
                        <LayoutButtons Face="G" Type="Passive" Row="0" Column="3"/>
                        <LayoutButtons Face="H" Type="Passive" Row="0" Column="3"/>
                      </CardLayouts>
                      <CardLayouts index="1" CardId="P001">
                        <LayoutButtons Face="Back" Type="CancelSubmenu" Row="2" Column="4"/>
                        <LayoutButtons Face="Back" Type="CancelSubmenu" Row="2" Column="4"/>
                      </CardLayouts>
                    </CUnit>''',
                'Abil': '''
                    <CAbilEffectInstant id="First"><InfoArray index="Execute"><Button Requirements="Usable"/></InfoArray></CAbilEffectInstant>
                    <CAbilEffectInstant id="Second"><InfoArray index="Execute"><Button DefaultButtonFace="B"/></InfoArray></CAbilEffectInstant>
                    <CAbilEffectInstant id="Healing"><CmdButtonArray index="Execute" Requirements="Shown"/></CAbilEffectInstant>''',
                'Requirement': '''
                    <CRequirement id="Usable"><NodeArray index="Use" Link="SomeGate"/></CRequirement>
                    <CRequirement id="Shown"><NodeArray index="Show" Link="SomeGate"/></CRequirement>
                    <CRequirement id="Hidden"><NodeArray index="Show" Link="Opposite"/></CRequirement>''',
                'RequirementNode': '''
                    <CRequirementCountUpgrade id="SomeGate"/>
                    <CRequirementNot id="Opposite"><OperandArray index="0" value="SomeGate"/></CRequirementNot>''',
            }.items():
                (data / f'{catalog}Data.xml').write_text(f'<Catalog>{xml}</Catalog>', encoding='utf-8')
            unit = audit_component(root, ['Fixture'])['units'][0]

        self.assertEqual([row['status'] for row in unit['collisions']],
                         ['confirmed_conflict', 'intentional_overlap', 'inactive',
                          'needs_runtime', 'intentional_overlap'])
        condition = unit['buttons'][0]['conditions']['command']
        self.assertEqual((condition['show'], condition['use']), (None, 'SomeGate'))
