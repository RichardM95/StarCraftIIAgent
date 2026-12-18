"""Keep skill routes, CLI shortcuts and the shared graph operations aligned."""
from pathlib import Path
import inspect
import json
import re

import pytest

from sc2_mcp import local_cli
from sc2_mcp.operations import create_operations


ROOT = Path(__file__).resolve().parents[3]
GRAPH = {k: fn for k, (fn, _) in create_operations(None).items() if k.startswith('sc2_graph_')}


def test_entry_links_and_operations():
    for name in ('AGENTS.md', 'AGENTS.en.md', 'skills/sc2-project-entry/references/task-routing.md',
                 *(f'skills/sc2-{name}/SKILL.md' for name in (
                     'project-entry', 'shared-tools', 'catalog-xml', 'map-triggers',
                     'galaxy-scripting', 'm3-modeling', 'official-assets'))):
        page = ROOT / name
        links = re.findall(r'\]\(([^)]+sc2-graph/SKILL.md)\)', page.read_text('utf-8'))
        assert any((page.parent / link).is_file() for link in links), name
    skill = (ROOT / 'skills/sc2-graph/SKILL.md').read_text('utf-8')
    assert set(re.findall(r'sc2_graph_\w+', skill)) == set(GRAPH)
    for intent, op in [('谁用了', 'references'), ('改动会影响谁', 'impact'),
                       ('调用者', 'trace'), ('找模型', 'search')]:
        assert any(intent in line and 'sc2_graph_' + op in line for line in skill.splitlines())


@pytest.mark.parametrize('name', GRAPH)
def test_graph_help_matches_mcp(name, capsys):
    with pytest.raises(SystemExit) as exit_info:
        local_cli.main(['graph', name.removeprefix('sc2_graph_'), '--help'])
    assert exit_info.value.code == 0
    help_text = capsys.readouterr().out
    assert inspect.getdoc(GRAPH[name]).split(' / ')[0] in help_text
    for key in inspect.signature(GRAPH[name]).parameters:
        assert '--' + key.replace('_', '-') in help_text


@pytest.mark.asyncio
async def test_mcp_publishes_graph_descriptions(tmp_path):
    from sc2_mcp.server import create_server
    server = create_server(tmp_path)
    published = {tool.name: tool.description for tool in await server.list_tools()}
    for name, fn in GRAPH.items():
        assert published[name] == inspect.getdoc(fn)


def test_graph_rejects_unsupported_flags():
    with pytest.raises(SystemExit) as error:
        local_cli.main(['graph', 'status', '--project-id', 'p', '--force'])
    assert error.value.code == 2


@pytest.mark.parametrize('action, flags, expected', [
    ('impact', ['--target', 'object:Abil:A', '--depth', '2'], {'target': 'object:Abil:A', 'depth': 2}),
    ('search', ['--query', '凯瑞甘', '--limit', '5'], {'query': '凯瑞甘', 'limit': 5}),
    ('build', ['--verify'], {'verify': True, 'background': False}),
    ('preview', ['--actor-timeline', '{}', '--target', 'actor:X', '--effect-activation', '[]'],
     {'actor_timeline': {}, 'target': 'actor:X', 'effect_activation': [], 'background': False}),
])
def test_shortcut_dispatch(tmp_path, monkeypatch, capsys, action, flags, expected):
    def capture(self, name, arguments):
        return {'ok': True, 'result': [name, arguments]}
    monkeypatch.setattr(local_cli.Dispatcher, 'call', capture)
    assert local_cli.main(['--state', str(tmp_path), 'graph', action, '--project-id', 'p', *flags]) == 0
    assert json.loads(capsys.readouterr().out)['result'] == [
        'sc2_graph_' + action, dict(project_id='p', **expected)]
