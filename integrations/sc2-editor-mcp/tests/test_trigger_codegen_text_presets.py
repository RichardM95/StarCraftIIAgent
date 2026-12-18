import xml.etree.ElementTree as E
import pytest
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from sc2_mcp.errors import SC2Error
from test_trigger_pipeline import gui_target


@pytest.mark.parametrize('value,accepted', [
    ('StringToText("<mintotal/>:<sec2/>")',True),
    ('StringToText("a\\\"b")',True),
    ('StringToText(Missing())',False),
    ('StringToText("a"); Missing()',False),
])
def test_official_literal_text_preset(tmp_path,value,accepted):
    root,mods=gui_target(tmp_path)
    library=mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.TriggerLib'
    tree=E.parse(library);doc=tree.getroot()
    node=E.SubElement(doc,'Element',Type='PresetValue',Id='ECAEB3D1')
    E.SubElement(node,'Identifier').text='TotalMinutesSeconds'
    E.SubElement(node,'Value').text=value
    tree.write(library,encoding='utf-8')
    native=library.parent/'natives.galaxy'
    native.write_text(native.read_text()+'\nnative text StringToText(string value);\n')
    gen=Generator(target_for(root,str(mods)))
    d=next(d for d in gen.target.documents if d.path==root/'Triggers')
    param=E.fromstring('<Element Type="Param" Id="30000001"><Preset Type="PresetValue" Library="Ntve" Id="ECAEB3D1"/></Element>')
    if accepted:
        assert gen.expr(d,('','Param','30000001'),param)==value
    else:
        with pytest.raises(SC2Error):gen.expr(d,('','Param','30000001'),param)


def test_layout_frame_is_a_literal_string_alias(tmp_path):
    root,mods=gui_target(tmp_path)
    gen=Generator(target_for(root,str(mods)))
    d=next(d for d in gen.target.documents if d.path==root/'Triggers')
    param=E.fromstring('<Element Type="Param" Id="30000001"><Value>HotS_SwarmTemplates/HotS_LargeOrangeButtonTemplate</Value><ValueType Type="layoutframe"/></Element>')
    gen.mapping().aliases['layoutframe']='string'
    assert gen.expr(d,('','Param','30000001'),param)=='"HotS_SwarmTemplates/HotS_LargeOrangeButtonTemplate"'
    gen.mapping().aliases['layoutframerel']='string'
    param.find('ValueType').set('Type','layoutframerel')
    param.find('Value').text='HotS_GameUnitFrame/LabGreenButtonTemplate/TerranSelectButton'
    assert gen.expr(d,('','Param','30000001'),param)=='"TerranSelectButton"'


@pytest.mark.parametrize('base',['fixed','int'])
def test_real_preset_conversion_requires_matching_type(base):
    from types import SimpleNamespace
    from test_trigger_codegen_stop_looping import Tree
    t=Tree();t.generator.mapping=lambda:SimpleNamespace(aliases={})
    f=t.definition('ConvertPresetToReal',ident='3152CF4A');node=t.nodes[f]
    node.remove(node.find('FlagAction'));E.SubElement(node,'FlagCall');E.SubElement(node,'FlagOperator')
    E.SubElement(E.SubElement(node,'ReturnType'),'Type',Value='fixed')
    p=t.put('ParamDef','Ntve','C9C278F2');pt=E.SubElement(t.nodes[p],'ParameterType')
    E.SubElement(pt,'Type',Value='anypreset');E.SubElement(pt,'VariableType',Value='fixed');t.ref(node,'Parameter',p)
    group=t.put('Preset','Ntve');E.SubElement(t.nodes[group],'BaseType',Value=base)
    preset=t.put('PresetValue','Ntve');E.SubElement(t.nodes[preset],'Value').text='1.0' if base=='fixed' else '1'
    t.ref(t.nodes[group],'Item',preset)
    call=t.call(f);param=t.put('Param');t.ref(t.nodes[param],'ParameterDef',p);t.ref(t.nodes[param],'Preset',preset);t.ref(t.nodes[call],'Parameter',param)
    if base=='fixed':assert t.generator.call(t.doc,call,t.nodes[call],False)=='(1.0)'
    else:
        with pytest.raises(SC2Error):t.generator.call(t.doc,call,t.nodes[call],False)
