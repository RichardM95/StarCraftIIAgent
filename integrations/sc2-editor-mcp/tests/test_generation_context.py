import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from sc2_mcp.errors import SC2Error
from test_trigger_coverage import gui_target


def test_context_infers_target_layout_without_global_config(tmp_path):
    from sc2_mcp.generation_context import resolve_context
    mods = tmp_path / 'Game/Mods'
    root = mods / 'New.SC2Mod'
    root.mkdir(parents=True)
    campaigns = tmp_path / 'Game/Campaigns'
    campaigns.mkdir()
    context = resolve_context(root, config={})
    assert context['mods_dir'] == str(mods.resolve())
    assert context['campaigns_dir'] == str(campaigns.resolve())


def test_context_ignores_unrelated_config_and_inherits_copy(tmp_path):
    from sc2_mcp.generation_context import resolve_context
    root = tmp_path / 'Copy.SC2Map'
    root.mkdir()
    mods = tmp_path / 'Other/Mods'
    mods.mkdir(parents=True)
    config = {'paths': {'mods_dir': str(mods)}}
    with pytest.raises(SC2Error, match='Mods'):
        resolve_context(root, config=config)
    assert resolve_context(root, record={'generation_context': {'mods_dir': str(mods)}},
                           config={})['mods_dir'] == str(mods)


def test_explicit_context_overrides_record_and_invalid_fields_fail(tmp_path):
    from sc2_mcp.generation_context import resolve_context, normalize_context
    first = tmp_path / 'a'; first.mkdir()
    second = tmp_path / 'b'; second.mkdir()
    assert resolve_context(tmp_path, mods_dir=str(second),
                           record={'generation_context': {'mods_dir': str(first)}}, config={})['mods_dir'] == str(second)
    for invalid in [{'unknown': str(first)}, {'mods_dir': False}, {'mods_dir': str(first/'absent')}, {'mods_dir': '.'}]:
        with pytest.raises(SC2Error):
            normalize_context(invalid)


def test_explicit_mods_does_not_borrow_target_installation(tmp_path):
    from sc2_mcp.generation_context import resolve_context
    root = tmp_path/'A/Mods/Main.SC2Mod'; root.mkdir(parents=True)
    other = tmp_path/'B/Mods'; other.mkdir(parents=True)
    context = resolve_context(root, str(other), config={})
    assert context['installation'] == str(other.parent)


def test_archive_context_uses_original_location(tmp_path):
    from sc2_mcp.generation_context import resolve_context
    mods = tmp_path/'Game/Mods'; mods.mkdir(parents=True)
    source = mods/'Packed.SC2Mod'; source.write_bytes(b'archive')
    extracted = tmp_path/'state/extracted.SC2Mod'; extracted.mkdir(parents=True)
    context = resolve_context(extracted, record={'source': str(source), 'archive_source': True}, config={})
    assert context['mods_dir'] == str(mods)


def test_installation_only_context_derives_mods_for_standalone_copy(tmp_path):
    from sc2_mcp.generation_context import resolve_context
    mods = tmp_path/'Game/Mods'; mods.mkdir(parents=True)
    root = tmp_path/'Copy.SC2Mod'; root.mkdir()
    context = resolve_context(root, overrides={'installation': str(mods.parent)}, config={})
    assert context['mods_dir'] == str(mods)


def test_candidate_source_resolution_uses_registered_context(tmp_path, monkeypatch):
    from sc2_mcp.service import Service
    from sc2_mcp import source_context
    root, mods = gui_target(tmp_path)
    installation = tmp_path/'Game'; installation.mkdir()
    cache = tmp_path/'Official'; cache.mkdir()
    service = Service(tmp_path/'state')
    record = service.projects.open(str(root), generation_context={
        'mods_dir': str(mods), 'installation': str(installation), 'official_cache': str(cache)})
    def observe(root, search, cache_root, install, *args, **kwargs):
        return {'search': search, 'installation': install, 'official_cache': kwargs['official_cache']}
    monkeypatch.setattr(source_context, 'prepare_source_context', observe)
    result = service._prepare_context(record)
    assert mods.parent in result['search']
    assert result['installation'] == installation
    assert result['official_cache'] == str(cache)


def test_author_candidate_inherits_context_without_global_configuration(tmp_path, monkeypatch):
    from sc2_mcp.service import Service
    from sc2_mcp.trigger_author import author
    from test_trigger_author import author_case, spec
    _, root, mods = author_case(tmp_path)
    service = Service(tmp_path/'state')
    monkeypatch.setattr(service, 'editor_conflict', lambda: False)
    record = service.projects.open(str(root), writable=True, generation_context={'mods_dir': str(mods)})
    result = author(service, record['project_id'], spec(root, mods), mode='candidate')
    assert result['validation']['status'] == 'static validation passed'
    assert result['state'] == 'prepared'
    assert result['validation']['generation_context']['mods_dir'] == str(mods)


def test_project_record_retains_context_on_reopen_and_copy(tmp_path):
    from sc2_mcp.projects import Projects
    root, mods = gui_target(tmp_path)
    projects = Projects(tmp_path/'state')
    record = projects.open(str(root), generation_context={'mods_dir': str(mods)})
    assert projects.open(str(root))['generation_context'] == record['generation_context']
    copied = projects.clone(record['project_id'], str(tmp_path/'Copy.SC2Map'))
    assert copied['generation_context']['mods_dir'] == str(mods)


def test_explicit_installation_is_used_for_official_cache(tmp_path, monkeypatch):
    import sc2_official
    from sc2_mcp.trigger_pipeline import target_for
    root, mods = gui_target(tmp_path)
    installation = tmp_path/'SeparateGame'; installation.mkdir()
    observed = []
    def cache(mods, explicit=None, **kwargs):
        observed.append(kwargs.get('installation'))
        return None
    monkeypatch.setattr(sc2_official, 'cache_for_mods', cache)
    target_for(root, generation_context={'mods_dir': str(mods), 'installation': str(installation)})
    assert observed == [installation]


def test_cached_signatures_cannot_contaminate_another_project():
    from types import SimpleNamespace
    from sc2_mcp.trigger_bindings import Bindings
    target = SimpleNamespace(documents=[])
    files = {'header.galaxy': 'native int F(int value);'}
    first = Bindings(target, files, ['header.galaxy'])
    first.index['F'][0]['parameters'][0] = 'bool'
    second = Bindings(target, files, ['header.galaxy'])
    assert second.candidates('F')[0]['parameters'] == ['int']
    first.used.append({'only': 'A'})
    assert second.used == []


def service_for(root, mods, runtime):
    class Service:
        runtime_root = runtime
        context = {'mods_dir': str(mods)}
        def record(self, pid):
            return {'generation_context': self.context}, root
    return Service()


def test_interleaved_parallel_projects_and_build_invalidation(tmp_path, monkeypatch):
    from sc2_mcp import trigger_pipeline as pipeline
    services = []
    for name in ('A', 'B'):
        folder = tmp_path/name; folder.mkdir()
        root, mods = gui_target(folder)
        path = root/'Triggers'
        path.write_text(path.read_text().replace('Start', name))
        services.append(service_for(root, mods, tmp_path/'runtime'))
    def build(index):
        result = pipeline.generate(services[index], str(index))
        manifest = json.loads(Path(result['manifest']).read_text())
        assert manifest['generation_context']['mods_dir'] == services[index].context['mods_dir']
        assert result['capability_fingerprint'] == manifest['capability_fingerprint']
        assert pipeline.check_build(services[index], str(index), result['build_id'])['status'] == 'static validation passed'
        return result, manifest
    a, b, again = [build(i) for i in (0, 1, 0)]
    assert a[1]['files'] == again[1]['files']
    assert 'gt_A' in a[1]['files'][a[1]['entry']]
    assert 'gt_B' in b[1]['files'][b[1]['entry']]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(build, [0, 1]))
    with pytest.raises(SC2Error):
        pipeline.check_build(services[1], '1', a[0]['build_id'])
    with pytest.raises(SC2Error):
        pipeline.check_build(services[0], 'foreign', a[0]['build_id'])
    services[0].context = services[1].context
    with pytest.raises(SC2Error, match='context'):
        pipeline.check_build(services[0], '0', a[0]['build_id'])
    assert pipeline.check_build(services[1], '1', b[0]['build_id'])['status'] == 'static validation passed'
    monkeypatch.setattr(pipeline, 'capability_fingerprint', lambda: 'changed')
    with pytest.raises(SC2Error, match='capability'):
        pipeline.check_build(services[1], '1', b[0]['build_id'])


def test_legacy_manifest_requires_regeneration(tmp_path):
    from sc2_mcp import trigger_pipeline as pipeline
    root, mods = gui_target(tmp_path)
    service = service_for(root, mods, tmp_path/'runtime')
    result = pipeline.generate(service, 'p')
    path = Path(result['manifest'])
    manifest = json.loads(path.read_text())
    del manifest['capability_fingerprint']
    path.write_text(json.dumps(manifest))
    with pytest.raises(SC2Error, match='regenerate'):
        pipeline.check_build(service, 'p', result['build_id'])


def test_local_cli_registers_project_context_flags(tmp_path, capsys):
    from sc2_mcp.local_cli import main
    root, mods = gui_target(tmp_path)
    rc = main(['--state', str(tmp_path/'state'), 'call', 'sc2_project_open',
               '--arguments', json.dumps({'path': str(root)}), '--mods-dir', str(mods)])
    assert rc == 0
    result = json.loads(capsys.readouterr().out)
    assert result['result']['generation_context']['mods_dir'] == str(mods)


def test_dependency_edit_invalidates_only_own_project(tmp_path):
    from sc2_mcp import trigger_pipeline as pipeline
    services = []
    for name in ('A', 'B'):
        folder = tmp_path/name; folder.mkdir()
        root, mods = gui_target(folder)
        services.append(service_for(root, mods, folder/'runtime'))
    builds = [pipeline.generate(service, str(i)) for i, service in enumerate(services)]
    dependency = Path(services[0].context['mods_dir'])/'Core.SC2Mod/Base.SC2Data/TriggerLibs/natives.galaxy'
    dependency.write_text(dependency.read_text()+'\nnative int NewAPI();\n')
    with pytest.raises(SC2Error, match='changed'):
        pipeline.check_build(services[0], '0', builds[0]['build_id'])
    assert pipeline.check_build(services[1], '1', builds[1]['build_id'])['status'] == 'static validation passed'
