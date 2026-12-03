from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from sc2_mcp.catalog import CatalogSession
from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_runtime_libraries import apply_to_assembly, plan, verify


def fixture(tmp_path):
    roots = [tmp_path / n for n in ['Core.SC2Mod', 'Dependency.SC2Mod', 'Test.SC2Map']]
    for root in roots:
        (root/'Base.SC2Data/GameData').mkdir(parents=True)
    (roots[0]/'Base.SC2Data/GameData/GameData.xml').write_text(
        '<Catalog><CGame id="Dflt"><TriggerLibs Id="Lbty" IncludePath="TriggerLibs/LibertyLib"/></CGame></Catalog>')
    (roots[1]/'Base.SC2Data/GameData/GameData.xml').write_text(
        '<Catalog><CGame id="Dflt"><TriggerLibs Id="F1233B6F"/>'
        '<TriggerLibs Id="Uncompiled" IncludePath="KeepThis"/><WorldBottom value="-50"/></CGame></Catalog>')
    (roots[2]/'ComponentList.SC2Components').write_text('<Components><DataComponent Type="trig">Triggers</DataComponent></Components>')
    target = SimpleNamespace(path=roots[-1], graph={'loading_order': {'components': [str(p) for p in roots]}})
    libraries = [{'id': 'F1233B6F', 'source': str(roots[1]/'Triggers'), 'component': str(roots[1])}]
    return roots, target, libraries


def test_only_compiled_auto_libraries_removed_and_other_data_preserved(tmp_path):
    roots, target, libraries = fixture(tmp_path)
    root = roots[-1]
    # A last manifest include may add registrations after typed GameData files.
    (root/'Base.SC2Data/GameData/Scenario.xml').write_text(
        '<Catalog><CGame id="Dflt"><TriggerLibs Id="LastLibrary"/><WorldBottom value="-80"/></CGame></Catalog>')
    (root/'Base.SC2Data/GameData.xml').write_text('<Includes><Catalog path="GameData/Scenario.xml"/></Includes>')
    before = {p: p.read_bytes() for r in roots[:-1] for p in r.rglob('*') if p.is_file()}
    registry = plan(target, libraries)
    assert [(e['index'], e['id']) for e in registry['entries']] == [(1, 'F1233B6F')]
    apply_to_assembly(root, registry)
    fields = CatalogSession(roots, catalogs=['Game']).inspect('Game', 'Dflt')['fields']
    assert 'TriggerLibs[1].Id' not in fields
    assert fields['TriggerLibs[0].Id']['value'] == 'Lbty'
    assert fields['TriggerLibs[2].Id']['value'] == 'Uncompiled'
    assert fields['TriggerLibs[2].IncludePath']['value'] == 'KeepThis'
    assert fields['TriggerLibs[3].Id']['value'] == 'LastLibrary'
    assert fields['WorldBottom']['value'] == '-80'
    assert all(p.read_bytes() == raw for p, raw in before.items())
    assert ET.parse(root/'ComponentList.SC2Components').find("DataComponent[@Type='gada']").text == 'GameData'


def test_catalog_only_without_compiled_libraries_keeps_autoload_and_bytes(tmp_path):
    roots, target, libraries = fixture(tmp_path)
    before = {p: p.read_bytes() for r in roots for p in r.rglob('*') if p.is_file()}
    registry = plan(target, [])
    assert registry['entries'] == []
    assert apply_to_assembly(roots[-1], registry) == []
    assert all(p.read_bytes() == raw for p, raw in before.items())


@pytest.mark.parametrize('mutation', ['change', 'add_file'])
def test_registry_changes_after_generation_invalidate_build(tmp_path, mutation):
    roots, target, libraries = fixture(tmp_path)
    registry = plan(target, libraries)
    verify(target, libraries, registry)
    if mutation == 'change':
        p = roots[1]/'Base.SC2Data/GameData/GameData.xml'
        p.write_text(p.read_text().replace('F1233B6F', 'ChangedID'))
    else:
        (roots[2]/'Base.SC2Data/GameData/GameData.xml').write_text(
            '<Catalog><CGame id="Dflt"><TriggerLibs Id="NewLibrary"/></CGame></Catalog>')
    with pytest.raises(SC2Error, match='registration changed'):
        verify(target, libraries, registry)


def test_runtime_overlay_rejects_duplicate_game_and_unknown_manifest(tmp_path):
    roots, target, libraries = fixture(tmp_path)
    registry = plan(target, libraries)
    root = roots[-1]
    collision = root/'Base.SC2Data/GameData/GameData.xml'
    collision.write_text('<Catalog><CGame id="Dflt"/><CGame id="Dflt"/></Catalog>')
    with pytest.raises(SC2Error, match='Duplicate local'):
        apply_to_assembly(root, registry)
    collision.unlink()
    (root/'Base.SC2Data/GameData.xml').write_text('<Catalog><CGame id="Dflt"/></Catalog>')
    with pytest.raises(SC2Error, match='Includes manifest'):
        apply_to_assembly(root, registry)


def test_existing_typed_game_is_patched_in_place_without_new_manifest(tmp_path):
    roots, target, libraries = fixture(tmp_path)
    root=roots[-1]
    typed=root/'Base.SC2Data/GameData/GameData.xml'
    typed.write_text('<Catalog><CGame id="Dflt"><VeterancySearchRadius value="0"/></CGame>'
                     '<CGame id="Other"><WorldBottom value="-5"/></CGame></Catalog>')
    changed=apply_to_assembly(root, plan(target, libraries))
    assert changed[0]['path']=='Base.SC2Data/GameData/GameData.xml'
    assert not (root/'Base.SC2Data/GameData.xml').exists()
    tree=ET.parse(typed)
    assert len(tree.findall("CGame[@id='Dflt']"))==1
    assert tree.find("CGame[@id='Dflt']/VeterancySearchRadius").get('value')=='0'
    assert tree.find("CGame[@id='Other']/WorldBottom").get('value')=='-5'
    assert tree.find("CGame[@id='Dflt']/TriggerLibs").attrib=={'index':'1','removed':'1'}


def test_generator_reports_complete_libraries_not_catalog_only_dependencies(tmp_path):
    from test_trigger_pipeline import gui_target
    from sc2_mcp.trigger_codegen import Generator
    from sc2_mcp.trigger_pipeline import target_for
    root, mods = gui_target(tmp_path)
    dep = mods/'Provider.SC2Mod'; dep.mkdir()
    (dep/'DocumentInfo').write_text('<DocInfo><Dependencies/></DocInfo>')
    (dep/'Triggers').write_text('<TriggerData><Library Id="F1233B6F"><Root/></Library></TriggerData>')
    info = root/'DocumentInfo'
    info.write_text(info.read_text().replace('</Dependencies>', '<Value>file:Mods/Provider.SC2Mod</Value></Dependencies>'))
    target = target_for(root, str(mods))
    assert {r['id'] for r in Generator(target).generate()['compiled_libraries']} == {'F1233B6F'}
    assert Generator(target, catalog_only=True).generate()['compiled_libraries'] == []


def test_packed_dependency_registration_is_bound_and_rechecked(tmp_path):
    from sc2_mcp.archives import export_archive
    from sc2_components import close_components
    from test_trigger_pipeline_archive_inputs import reexport
    roots, target, libraries = fixture(tmp_path)
    retained = roots[1]
    dependency = tmp_path/'Packed.SC2Mod'
    roots[1] = dependency
    target.graph['loading_order']['components'] = [str(p) for p in roots]
    libraries[0].update(source=str(dependency/'Triggers'), component=str(dependency))
    # Export accepts a normal Components declaration even without GUI scripts.
    (retained/'ComponentList.SC2Components').write_text(
        '<Components><DataComponent Type="gada">GameData</DataComponent></Components>')
    assert export_archive(retained, dependency)['verified']
    try:
        registry = plan(target, libraries)
        assert [(e['index'], e['id']) for e in registry['entries']] == [(1, 'F1233B6F')]
        assert any(Path(name).is_relative_to(dependency) for name in registry['inputs'])
        verify(target, libraries, registry)
        p=retained/'Base.SC2Data/GameData/GameData.xml'
        p.write_text(p.read_text().replace('F1233B6F', 'ChangedID'))
        reexport(retained, dependency, tmp_path)
        with pytest.raises(SC2Error, match='registration changed'):
            verify(target, libraries, registry)
    finally:
        close_components()
