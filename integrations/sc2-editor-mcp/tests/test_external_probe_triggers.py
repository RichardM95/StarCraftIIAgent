from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET
import pytest
from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_pipeline import external_probe_triggers


def fixture(tmp_path, header=True, declaration='trigger lib1234ABCD_gt_OldConsumer;'):
    root=tmp_path/'Probe.SC2Map';root.mkdir()
    dependency=tmp_path/'Dependency.SC2Mod';dependency.mkdir()
    key=('1234ABCD','Trigger','11111111')
    trigger=ET.fromstring('<Element><Identifier>OldConsumer</Identifier></Element>')
    foreign=SimpleNamespace(component=dependency,path=dependency/'Triggers',elements={key:trigger})
    param=ET.fromstring('<Element><ValueElement Type="Trigger" Library="1234ABCD" Id="11111111"/></Element>')
    own=SimpleNamespace(component=root,path=root/'Triggers',elements={('', 'Param','22222222'):param})
    target=SimpleNamespace(path=root,documents=[own,foreign],resolve=lambda k,d:(foreign,trigger))
    path=dependency/'Base.SC2Data/Lib1234ABCD_h.galaxy'
    if header:
        path.parent.mkdir();path.write_text(declaration,encoding='utf-8')
    return target,path


def test_external_trigger_is_typed_only_from_matching_published_header(tmp_path):
    target,path=fixture(tmp_path)
    source='TriggerEnable(lib1234ABCD_gt_OldConsumer, false);'
    text,evidence,resources=external_probe_triggers(target,source)
    assert text=='trigger lib1234ABCD_gt_OldConsumer;\n'
    assert evidence[0]['node']==['1234ABCD','Trigger','11111111']
    assert str(path) in resources
    assert 'Init' not in text and 'include' not in text
    path.write_text('trigger lib1234ABCD_gt_OldConsumer;\n',encoding='utf-8')
    assert external_probe_triggers(target,source)[2]!=resources


@pytest.mark.parametrize('header,declaration',[(False,''),(True,'trigger lib1234ABCD_gt_Renamed;'),(True,'// trigger lib1234ABCD_gt_OldConsumer;')])
def test_missing_or_mismatched_dependency_interface_fails_closed(tmp_path,header,declaration):
    target,_=fixture(tmp_path,header,declaration)
    with pytest.raises(SC2Error,match='published dependency trigger'):
        external_probe_triggers(target,'TriggerEnable(lib1234ABCD_gt_OldConsumer, false);')


def test_unused_external_reference_needs_no_compiled_header(tmp_path):
    target,_=fixture(tmp_path,False)
    assert external_probe_triggers(target,'void InitMap() {}')==('',[],{})
