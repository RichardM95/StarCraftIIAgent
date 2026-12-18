"""Crucible GUI records: inclusive array bounds, field paths and member defaults."""
import xml.etree.ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from sc2_mcp.galaxy_frontend import check_files
from test_trigger_pipeline import gui_target


def fixture(tmp_path):
    root, mods = gui_target(tmp_path)
    tree = E.parse(root/'Triggers')
    doc = tree.getroot()
    doc.find('Root').append(E.fromstring('<Item Type="Structure" Id="20000001"/>'))
    doc.find('Root').append(E.fromstring('<Item Type="Variable" Id="20000002"/>'))
    for node in E.fromstring('''<X>
      <Element Type="Structure" Id="20000001"><Identifier>Patroller</Identifier>
        <Variable Type="Variable" Id="20000003"/><Variable Type="Variable" Id="20000004"/>
      </Element>
      <Element Type="Variable" Id="20000002"><Identifier>Patrollers</Identifier>
        <VariableType><Type Value="struct"/><TypeElement Type="Structure" Id="20000001"/><ArraySize Dim="0" Value="15"/></VariableType>
      </Element>
      <Element Type="Variable" Id="20000003"><Identifier>Current</Identifier>
        <VariableType><Type Value="int"/></VariableType><Value Type="Param" Id="20000005"/>
      </Element>
      <Element Type="Variable" Id="20000004"><Identifier>Route</Identifier>
        <VariableType><Type Value="point"/><ArraySize Dim="0" Value="31"/></VariableType>
      </Element>
      <Element Type="Param" Id="20000005"><Value>1</Value><ValueType Type="int"/></Element>
      <Element Type="Param" Id="20000006"><Variable Type="Variable" Id="20000002"/>
        <StructMember Type="Param" Id="20000007"/><Array Type="Param" Id="20000008"/>
      </Element>
      <Element Type="Param" Id="20000007"><Variable Type="Variable" Id="20000004"/><Array Type="Param" Id="20000009"/></Element>
      <Element Type="Param" Id="20000008"><Value>15</Value><ValueType Type="int"/></Element>
      <Element Type="Param" Id="20000009"><Value>31</Value><ValueType Type="int"/></Element>
    </X>'''): doc.append(node)
    tree.write(root/'Triggers',encoding='utf-8')
    return root, mods


def test_independent_empty_groups_for_each_record(tmp_path):
    root, mods = fixture(tmp_path)
    tree = E.parse(root/'Triggers')
    doc = tree.getroot()
    libs = mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs'
    native = libs/'NativeLib.TriggerLib'
    defs = E.parse(native)
    defs.getroot().append(E.fromstring('<Element Type="FunctionDef" Id="00000104"><Identifier>UnitGroupEmpty</Identifier><FlagCall/><FlagNative/><ReturnType><Type Value="unitgroup"/></ReturnType></Element>'))
    defs.write(native, encoding='utf-8')
    with (libs/'natives.galaxy').open('a') as f:
        f.write('\nnative unitgroup UnitGroupEmpty();\n')
    doc.find('./Element[@Id="20000003"]/VariableType/Type').set('Value', 'unitgroup')
    param = doc.find('./Element[@Id="20000005"]')
    param[:] = [E.fromstring('<FunctionCall Type="FunctionCall" Id="CAFE4001"/>')]
    doc.append(E.fromstring('<Element Type="FunctionCall" Id="CAFE4001"><FunctionDef Type="FunctionDef" Library="Ntve" Id="00000104"/></Element>'))
    tree.write(root/'Triggers', encoding='utf-8')
    source = Generator(target_for(root, str(mods))).generate()['source']
    assert 'gv_Patrollers[initIndex].lv_Current = UnitGroupEmpty();' in source


def test_record_arrays_and_member_defaults(tmp_path):
    root, mods = fixture(tmp_path)
    gen = Generator(target_for(root,str(mods)))
    source = gen.generate()['source']
    assert 'struct gs_Patroller {' in source
    assert 'point[32] lv_Route;' in source
    assert 'gs_Patroller[16] gv_Patrollers;' in source
    assert source.index('struct gs_Patroller') < source.index('gs_Patroller[16] gv_Patrollers')
    assert 'while (initIndex <= 15)' in source
    assert 'gv_Patrollers[initIndex].lv_Current = 1;' in source
    assert 'gv_Current' not in source
    document = next(d for d in gen.target.documents if d.path == root/'Triggers')
    key = ('','Param','20000006')
    expression = gen.expr(document,key,document.elements[key])
    assert expression == 'gv_Patrollers[15].lv_Route[31]'
    natives=(mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs/natives.galaxy').read_text()
    checked=check_files({'test.galaxy':natives+source+'\nvoid CheckRecord() { '+expression+' = null; }'},'test.galaxy')
    assert checked['status']=='static validation passed',checked


def test_map_root_literal_constant_has_no_library_attribute(tmp_path):
    root,mods=gui_target(tmp_path)
    tree=E.parse(root/'Triggers');doc=tree.getroot()
    doc.find('Root').append(E.fromstring('<Item Type="Variable" Id="30000001"/>'))
    doc.append(E.fromstring('''<Element Type="Variable" Id="30000001"><Identifier>Player</Identifier>
      <VariableType><Type Value="int"/><Constant/></VariableType><Value Type="Param" Id="30000002"/></Element>'''))
    doc.append(E.fromstring('<Element Type="Param" Id="30000002"><Value>1</Value><ValueType Type="int"/></Element>'))
    tree.write(root/'Triggers',encoding='utf-8')
    source=Generator(target_for(root,str(mods))).generate()['source']
    assert 'const int gv_Player = 1;' in source


def test_integer_member_can_index_an_array(tmp_path):
    root,mods=fixture(tmp_path)
    tree=E.parse(root/'Triggers');doc=tree.getroot()
    member=doc.find("Element[@Id='20000007']")
    member.find('Variable').set('Id','20000003')
    member.remove(member.find('Array'))
    tree.write(root/'Triggers',encoding='utf-8')
    gen=Generator(target_for(root,str(mods)));gen.generate()
    d=next(d for d in gen.target.documents if d.path==root/'Triggers')
    ref=E.fromstring('<Array Type="Param" Id="20000006"/>')
    assert gen.array_index(d,('','Param','20000010'),ref,32)=='gv_Patrollers[15].lv_Current'


def test_field_declarations_do_not_erase_same_named_function_locals(tmp_path):
    root,mods=fixture(tmp_path)
    tree=E.parse(root/'Triggers')
    tree.getroot().find("Element[@Id='10000003']/ScriptCode").text='int lv_Current;\nlv_Current = 2;'
    tree.write(root/'Triggers',encoding='utf-8')
    source=Generator(target_for(root,str(mods))).generate()['source']
    assert source.count('int lv_Current;')==2


@pytest.mark.parametrize('mutation', ['nested', 'rank', 'foreign_member', 'invalid_bound'])
def test_record_rejects_unverified_shapes(tmp_path,mutation):
    root,mods=fixture(tmp_path)
    tree=E.parse(root/'Triggers');doc=tree.getroot()
    if mutation=='nested':
        vt=doc.find("Element[@Id='20000003']/VariableType")
        vt.find('Type').set('Value','struct')
        E.SubElement(vt,'TypeElement',Type='Structure',Id='20000001')
    elif mutation=='rank':
        E.SubElement(doc.find("Element[@Id='20000002']/VariableType"),'ArraySize',Dim='1',Value='1')
    elif mutation=='invalid_bound':
        doc.find("Element[@Id='20000002']/VariableType/ArraySize").set('Value','8192')
    else:
        doc.find("Element[@Id='20000007']/Variable").set('Id','20000002')
    tree.write(root/'Triggers',encoding='utf-8')
    with pytest.raises(SC2Error):
        gen=Generator(target_for(root,str(mods)));gen.generate()
        d=next(d for d in gen.target.documents if d.path==root/'Triggers')
        gen.expr(d,('','Param','20000006'),d.elements[('','Param','20000006')])
