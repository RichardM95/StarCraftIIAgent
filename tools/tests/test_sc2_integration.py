"""Registration must preserve user settings and be reversible without overwrites."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location('integration_setup', TOOLS / 'sc2-integration.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


@unittest.skipUnless(importlib.util.find_spec('tomlkit'), 'Run in the integration environment for TOML registration tests')
class Registration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / 'codex'
        self.home.mkdir()
        self.settings = self.root / 'settings.json'
        self.settings.write_text(json.dumps({'workspace': str(setup.WORKSPACE)}), encoding='utf-8')
        self.dsh = self.root / 'dsh'
        (self.dsh / 'skill-mcp-manager').mkdir(parents=True)
        self.registry = self.dsh / 'skill-mcp-manager/registry.json'
        self.registry.write_text(json.dumps({'version': 1, 'entries': []}, indent=2) + '\n', encoding='utf-8')
        self.env = patch.dict(os.environ, {'CODEX_HOME': str(self.home), 'DSH_HOME': str(self.dsh),
            'SC2_AGENT_INTEGRATION_CONFIG': str(self.settings)})
        self.env.start()
        self.config = self.home / 'config.toml'
        self.original = 'model = "user-model"\n[mcp_servers.other]\ncommand = "user-tool"\n'
        self.config.write_text(self.original, encoding='utf-8')

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_register_repeat_unregister_preserves_unrelated_configuration(self):
        import tomlkit
        self.assertTrue(setup.register()['changed'])
        registered = self.config.read_bytes()
        self.assertFalse(setup.register()['changed'])
        self.assertEqual(self.config.read_bytes(), registered)
        self.assertEqual((self.home / 'skills/sc2-agent-tools/SKILL.md').read_bytes(), setup.global_skill().encode('utf-8'))
        current = tomlkit.parse(registered.decode()).unwrap()
        self.assertEqual(current['model'], 'user-model')
        self.assertEqual(current['mcp_servers']['other'], {'command': 'user-tool'})
        self.assertEqual(len(list(self.home.glob('config.toml.sc2-agent-*.bak'))), 1)
        setup.register(True)
        self.assertEqual(tomlkit.parse(self.config.read_text()).unwrap(), tomlkit.parse(self.original).unwrap())
        self.assertFalse((self.home / 'skills/sc2-agent-tools/SKILL.md').exists())

    def test_conflicting_server_is_never_overwritten(self):
        self.config.write_text(self.original + '[mcp_servers.sc2-editor]\ncommand = "someone-else"\n')
        before = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already in use'):
            setup.register()
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse((self.home / 'skills/sc2-agent-tools/SKILL.md').exists())

    def test_preexisting_identical_server_is_not_claimed_by_registration(self):
        import tomlkit
        parsed = tomlkit.parse(self.original)
        value = setup.expected_servers()['sc2-editor']
        parsed['mcp_servers']['sc2-editor'] = value
        self.config.write_text(tomlkit.dumps(parsed))
        setup.register()
        setup.register(True)
        after = tomlkit.parse(self.config.read_text()).unwrap()
        self.assertEqual(after['mcp_servers']['sc2-editor'], value)

    def test_unregister_refuses_changed_owned_entry(self):
        import tomlkit
        setup.register()
        parsed = tomlkit.parse(self.config.read_text())
        parsed['mcp_servers']['sc2-editor']['tool_timeout_sec'] = 999
        self.config.write_text(tomlkit.dumps(parsed))
        before = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, 'changed'):
            setup.register(True)
        self.assertEqual(self.config.read_bytes(), before)

    def test_dsh_registration_is_idempotent_and_reversible(self):
        self.assertTrue(setup.register()['clients']['dsh']['changed'])
        registered = self.registry.read_bytes()
        entries = {entry['id']: entry for entry in json.loads(registered)['entries']}
        self.assertEqual(set(entries), {'sc2-editor', 'deepseek-supervisor'})
        self.assertEqual(entries['sc2-editor']['systemEntryId'], 'mcp-sc2-editor')
        self.assertEqual(entries['sc2-editor']['tier'], 'on-demand')
        self.assertEqual(entries['sc2-editor']['cwd'], str(setup.WORKSPACE))
        self.assertEqual(json.loads(registered)['version'], 1)
        self.assertFalse(setup.register()['clients']['dsh']['changed'])
        self.assertEqual(self.registry.read_bytes(), registered)
        self.assertEqual(len(list((self.dsh / 'skill-mcp-manager').glob('registry.json.sc2-agent-*.bak'))), 1)
        setup.register(True)
        self.assertEqual(json.loads(self.registry.read_text())['entries'], [])
        settings = json.loads(self.settings.read_text())
        self.assertNotIn('registration', settings)

    def test_dsh_conflicting_entry_is_never_overwritten(self):
        self.registry.write_text(json.dumps({'version': 4, 'entries': [
            {'id': 'sc2-editor', 'name': 'sc2-editor', 'transport': 'stdio', 'command': 'someone-else'}]},
            indent=2) + '\n', encoding='utf-8')
        before = self.registry.read_bytes()
        with self.assertRaisesRegex(ValueError, 'DSH MCP name is already in use'):
            setup.register(clients=('dsh',))
        self.assertEqual(self.registry.read_bytes(), before)

    def test_dsh_registration_skips_missing_install(self):
        before = self.registry.read_bytes()
        with patch.dict(os.environ, {'DSH_HOME': str(self.root / 'absent')}):
            result = setup.register(clients=('dsh',))
        self.assertEqual(result['clients']['dsh'], {'state': 'skipped', 'reason': 'dsh_not_found',
            'registry': str(self.root / 'absent/skill-mcp-manager/registry.json')})
        self.assertFalse((self.root / 'absent').exists())
        self.assertEqual(self.registry.read_bytes(), before)

    def test_dsh_unregister_refuses_changed_owned_entry(self):
        setup.register(clients=('dsh',))
        data = json.loads(self.registry.read_text())
        data['entries'][0]['command'] = 'changed-by-user'
        self.registry.write_text(json.dumps(data), encoding='utf-8')
        before = self.registry.read_bytes()
        with self.assertRaisesRegex(ValueError, 'changed'):
            setup.register(True, clients=('dsh',))
        self.assertEqual(self.registry.read_bytes(), before)

    def test_clients_are_registered_independently(self):
        before = self.registry.read_bytes()
        self.assertEqual(set(setup.register(clients=('codex',))['clients']), {'codex'})
        self.assertEqual(self.registry.read_bytes(), before)
        after_codex = self.config.read_bytes()
        result = setup.register(clients=('dsh',))
        self.assertNotIn('config', result)
        self.assertEqual(self.config.read_bytes(), after_codex)
        self.assertEqual(json.loads(self.registry.read_text())['entries'][0]['id'], 'sc2-editor')
        registration = json.loads(self.settings.read_text())['registration']
        self.assertEqual({'servers', 'skill_sha256', 'skill_owned', 'dsh_servers'}, set(registration))

    def test_user_skill_conflict_reports_diff_without_mutation(self):
        setup.register()
        skill = self.home / 'skills/sc2-agent-tools/SKILL.md'
        skill.write_text(skill.read_text() + '\nUser authored note\n', encoding='utf-8')
        before = skill.read_bytes()
        config_before = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, 'generated/sc2-agent-tools/SKILL.md') as error:
            setup.register()
        self.assertIn('-User authored note', str(error.exception))
        self.assertEqual(skill.read_bytes(), before)
        self.assertEqual(self.config.read_bytes(), config_before)


if __name__ == '__main__':
    unittest.main()
