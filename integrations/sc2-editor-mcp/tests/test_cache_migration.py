"""Managed cache selection follows the active installation without changing explicit inputs."""
import pytest

from sc2_mcp import agent_bridge, graph_fresh
from sc2_mcp.errors import SC2Error
from sc2_mcp.generation_context import resolve_context
from sc2_mcp.service import Service
from sc2_mcp.storage import write_json
import sc2_official


def build(game, key):
    (game / '.build.info').write_text(
        'Active!DEC:1|Build Key!HEX:16|Version!STRING:0|Branch!STRING:0\n'
        f'1|{key * 32}|5.0|cn\n', encoding='utf8')
    current = sc2_official.default_cache(game)
    current.mkdir(parents=True)
    return current


def test_migration_and_update(tmp_path, monkeypatch):
    game = tmp_path / 'Game'
    root = game / 'Mods/Example.SC2Mod'
    root.mkdir(parents=True)
    monkeypatch.setattr(sc2_official, 'ROOT', tmp_path / 'new')
    current = build(game, 'a')
    old = tmp_path / 'gone'
    stale = tmp_path / 'old-data/reference/casc' / ('1' * 16) / ('a' * 32)
    saved = dict(installation=str(old), mods_dir=str(old / 'Mods'), official_cache=str(stale))
    record = dict(project_id='test', root=str(root), generation_context=saved, search_roots=[])
    service = Service.__new__(Service)
    service.state = tmp_path / 'state'
    write_json(service.state / 'source-selections/test.json', dict(installation=str(old),
               official_cache=str(stale), branch='cn'))
    assert resolve_context(root, record=record, config={})['official_cache'] == str(current)
    opts = service._source_options(record, {'locale': 'enUS'})[1]
    assert opts == dict(installation=str(game), official_cache=str(current), locale='enUS', branch='cn')
    # Changing only the locale must not promote the persisted stale path to an explicit override.
    monkeypatch.setattr(service, 'record', lambda key: (record, root))
    monkeypatch.setattr(service, '_source_cache', lambda record: tmp_path / 'source-cache')

    def capture(root, search, cache, installation, locale, product, branch, **kwargs):
        assert installation == game and locale == 'enUS' and branch == 'cn'
        assert kwargs['official_cache'] == str(current)
        return {'source_context_id': 'c' * 64}

    monkeypatch.setattr('sc2_mcp.source_context.prepare_source_context', capture)
    service.prepare_dependencies('test', locale='enUS')
    first = graph_fresh.selection(service, 'test', record)
    updated = build(game, 'b')
    assert graph_fresh.selection(service, 'test', record) != first
    assert service._source_options(record)[1]['official_cache'] == str(updated)
    assert saved['official_cache'] == str(stale)
    with pytest.raises(SC2Error, match='directory does not exist'):
        resolve_context(root, record=record, config={}, overrides={'official_cache': str(stale)})
    assert service._source_options(record, {'official_cache': str(current)})[1]['official_cache'] == str(current)
    record.pop('generation_context')
    assert service._source_options(record)[1]['official_cache'] == str(updated)
    (game / '.build.info').write_text('invalid')
    with pytest.raises(SC2Error) as exc:
        service._source_options(record)
    assert exc.value.code == 'official_cache_invalid'


def test_custom_and_rollback_locations_are_never_rebound(tmp_path):
    from sc2_mcp.generation_context import refresh_saved_context
    parent = tmp_path / 'agent-data/reference/casc' / ('a' * 16)
    for path in (parent / ('.' + 'b' * 32 + '.sc2-previous'), tmp_path / 'custom', parent / 'partial'):
        saved = dict(installation=str(tmp_path), official_cache=str(path))
        assert refresh_saved_context(tmp_path, saved) == saved


def test_index_rebuild_after_workspace_move_with_same_installation(tmp_path, monkeypatch):
    from argparse import Namespace
    from runpy import run_path

    query = run_path(str(agent_bridge.root / 'tools/sc2-catalog-query.py'))
    game = tmp_path / 'Game'
    mods = game / 'Mods'
    mods.mkdir(parents=True)
    monkeypatch.setattr(sc2_official, 'ROOT', tmp_path / 'previous')
    previous = build(game, 'c')
    manifest = dict(selection=dict(mods_dir=str(mods), official_cache=str(previous)),
                    dependencies=dict(official_cache=dict(identity=sc2_official.identity(game))))
    context = dict(mods_dir=mods, primary=mods / 'Example.SC2Mod', out=tmp_path / 'catalog')
    monkeypatch.setattr(sc2_official, 'ROOT', tmp_path / 'current')
    current = build(game, 'c')
    assert previous != current and previous.is_dir()
    record = dict(generation_context=dict(installation=str(game), official_cache=str(previous)))
    assert resolve_context(context['primary'], record=record, config={})['official_cache'] == str(current)
    rebuild = query['rebuild_command']
    assert '--official-cache' not in rebuild(Namespace(), context, manifest)
    explicit = rebuild(Namespace(official_cache=previous), context, manifest)
    assert explicit[explicit.index('--official-cache') + 1] == str(previous)
    custom = tmp_path / 'custom'
    manifest['selection']['official_cache'] = str(custom)
    command = rebuild(Namespace(), context, manifest)
    assert command[command.index('--official-cache') + 1] == str(custom)
