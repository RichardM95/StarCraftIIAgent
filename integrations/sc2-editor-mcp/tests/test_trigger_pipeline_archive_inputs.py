"""Real packed-component input stale checks for trigger_pipeline.check_build.

Import the parent's existing GUI target helper. Do not redefine it here.
"""
import json
from pathlib import Path
import pytest
from sc2_mcp import trigger_pipeline as pipeline
from sc2_mcp.errors import SC2Error
from sc2_mcp.storage import digest


GUI_TRIGGERS='''<TriggerData><Root><Item Type="Trigger" Id="10000001"/></Root>
<Element Type="Trigger" Id="10000001"><Identifier>Start</Identifier><Event Type="FunctionCall" Id="10000002"/><Action Type="FunctionCall" Id="10000003"/></Element>
<Element Type="FunctionCall" Id="10000003"><FunctionDef Type="FunctionDef" Library="Ntve" Id="00000123"/><ScriptCode>// test</ScriptCode></Element>
<Element Type="FunctionCall" Id="10000002"><FunctionDef Type="FunctionDef" Library="Ntve" Id="00000120"/></Element></TriggerData>'''

CORE_NATIVES='''native trigger TriggerCreate(string func);
native void TriggerAddEventMapInit(trigger t);
'''
CORE_SCRIPT='include "TriggerLibs/natives"\nvoid libNtve_InitLib() {}\n'


class Service:
    def record(self, pid):
        return {}, self.root


def packed_core(tmp_path, monkeypatch):
    """Real MPQ Core.SC2Mod exported next to the retained directory source."""
    from test_trigger_pipeline import gui_target
    from sc2_mcp.archives import export_archive
    from sc2_components import close_components
    close_components()
    root, mods = gui_target(tmp_path)
    lib = mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs'
    (lib / 'natives.galaxy').write_text(CORE_NATIVES)
    (lib / 'NativeLib.galaxy').write_text(CORE_SCRIPT)
    (root / 'Triggers').write_bytes(GUI_TRIGGERS.encode('utf-8'))
    retained = tmp_path / 'core-source'
    (mods / 'Core.SC2Mod').rename(retained)
    result = export_archive(retained, mods / 'Core.SC2Mod')
    assert result['verified'], result
    monkeypatch.setattr(pipeline, 'project_runtime', lambda root: tmp_path / 'runtime')
    service = Service()
    service.root = root
    return root, mods, retained, service


def reexport(retained, destination, tmp_path):
    """Export beside the live archive, close handles, then atomic replace."""
    from sc2_mcp.archives import export_archive
    from sc2_components import close_components
    staged = tmp_path / ('staged-' + destination.name + '.mpq')
    result = export_archive(retained, staged)
    assert result['verified'], result
    close_components()
    staged.replace(destination)


def test_check_build_reads_packed_gui_inputs_and_scripts(tmp_path, monkeypatch):
    root, mods, retained, service = packed_core(tmp_path, monkeypatch)
    generated = pipeline.generate(service, 'test', str(mods))
    manifest = json.loads(Path(generated['manifest']).read_text('utf-8'))
    # Manifest keys are forward-slash; compare by path relationship, not string prefix.
    assert any(Path(path).is_relative_to(mods / 'Core.SC2Mod') for path in manifest['inputs']), manifest['inputs']
    assert any('nativelib.galaxy' in str(record['path']).casefold()
               for record in manifest['scripts'].values()), manifest['scripts']
    assert pipeline.check_build(service, 'test', generated['build_id'])['status'] == 'static validation passed'
    # Changed native script member in a re-exported archive is a stale script input.
    (retained / 'Base.SC2Data/TriggerLibs/NativeLib.galaxy').write_text(CORE_SCRIPT + 'void Extra() {}\n')
    reexport(retained, mods / 'Core.SC2Mod', tmp_path)
    with pytest.raises(SC2Error, match='script input changed'):
        pipeline.check_build(service, 'test', generated['build_id'])


def test_check_build_rejects_added_packed_script_inventory(tmp_path, monkeypatch):
    root, mods, retained, service = packed_core(tmp_path, monkeypatch)
    generated = pipeline.generate(service, 'test', str(mods))
    (retained / 'Base.SC2Data/TriggerLibs/Added.galaxy').write_text('// new member\n')
    reexport(retained, mods / 'Core.SC2Mod', tmp_path)
    with pytest.raises(SC2Error, match='inventory changed'):
        pipeline.check_build(service, 'test', generated['build_id'])


def packed_resource(tmp_path, monkeypatch, member='Base.SC2Data/TriggerLibs/Resource.txt'):
    """Generate a build whose manifest records one real packed resource member."""
    root, mods, retained, service = packed_core(tmp_path, monkeypatch)
    (retained / member).write_text('resource-v1-AAA\n')
    reexport(retained, mods / 'Core.SC2Mod', tmp_path)
    resource = mods / 'Core.SC2Mod' / member
    generated = pipeline.generate(service, 'test', str(mods))
    path = Path(generated['manifest'])
    manifest = json.loads(path.read_text('utf-8'))
    from sc2_components import component_path
    manifest['resources'] = {str(resource): {'sha256': digest(component_path(resource).read_bytes())}}
    path.write_text(json.dumps(manifest), encoding='utf-8')
    return root, mods, retained, service, generated, resource, member


def test_check_build_rejects_changed_packed_resource(tmp_path, monkeypatch):
    root, mods, retained, service, generated, resource, member = packed_resource(tmp_path, monkeypatch)
    assert pipeline.check_build(service, 'test', generated['build_id'])['status'] == 'static validation passed'
    # Same packed resource member changes: digest must be re-read from the archive.
    (retained / member).write_text('resource-v2-BBB\n')
    reexport(retained, mods / 'Core.SC2Mod', tmp_path)
    with pytest.raises(SC2Error, match='resource input changed'):
        pipeline.check_build(service, 'test', generated['build_id'])


def test_check_build_rejects_packed_resource_changed_during_check(tmp_path, monkeypatch):
    """Post-refresh loop: mutate the packed resource while the real frontend runs."""
    root, mods, retained, service, generated, resource, member = packed_resource(
        tmp_path, monkeypatch, member='Base.SC2Data/TriggerLibs/Mid.txt')
    real = pipeline.check_files
    calls = []

    def mutate_during_check(*args, **kwargs):
        result = real(*args, **kwargs)
        assert result['status'] == 'static validation passed', result
        calls.append(1)
        # Change only the resource payload length-preservingly; archive identity/stat may change.
        (retained / member).write_text('resource-v3-CCC\n')
        reexport(retained, mods / 'Core.SC2Mod', tmp_path)
        return result

    monkeypatch.setattr(pipeline, 'check_files', mutate_during_check)
    with pytest.raises(SC2Error, match='resource input changed during check'):
        pipeline.check_build(service, 'test', generated['build_id'])
    assert calls == [1]
