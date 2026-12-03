"""Global int Constants accept plain signed 32-bit literals; only 0..8191 supply array bounds.

Variable A431EF10/1C71FE0D with Param A431EF10/889554C7 is the plain int -1 Constant that the full
Kerrigan Main could not generate. A valid constant declaration and the bounded array registry are
different facts: every int Constant becomes `const int ... = literal;`, but only the 0..8191 subset
is a candidate array dimension. Static generator checks only, not Editor/game acceptance.
"""
import xml.etree.ElementTree as E

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_pipeline import gui_target


def int_target(tmp_path, literal='-1', mutate=None):
    """Minimal GUI target with one global int Constant plus one literals scalar reference."""
    root, mods = gui_target(tmp_path)
    tree = E.parse(root/'Triggers')
    lib = E.Element('Library', Id='A431EF10')
    tree.getroot().insert(0, lib)
    registry = E.SubElement(lib, 'Root')
    node = E.SubElement(lib, 'Element', Type='Variable', Id='1C71FE0D')
    E.SubElement(node, 'Identifier').text = 'NegativeOffset'
    vt = E.SubElement(node, 'VariableType')
    E.SubElement(vt, 'Type', Value='int')
    E.SubElement(vt, 'Constant')
    E.SubElement(node, 'Value', Type='Param', Library='A431EF10', Id='889554C7')
    value = E.SubElement(lib, 'Element', Type='Param', Id='889554C7')
    E.SubElement(value, 'Value').text = literal
    E.SubElement(value, 'ValueType', Type='int')
    E.SubElement(registry, 'Item', Type='Variable', Library='A431EF10', Id='1C71FE0D')
    if mutate:
        mutate(lib, node, value)
    tree.write(root/'Triggers', encoding='utf-8')
    return target_for(root, str(mods))


def add_array(lib, bound_id):
    """Declare an int array whose bound references the int Constant bound_id."""
    array = E.SubElement(lib, 'Element', Type='Variable', Id='E1360001')
    E.SubElement(array, 'Identifier').text = 'Boundaries'
    vt = E.SubElement(array, 'VariableType')
    E.SubElement(vt, 'Type', Value='int')
    E.SubElement(vt, 'ArraySize', Dim='0', Type='Variable', Library='A431EF10', Id=bound_id)
    E.SubElement(lib.find('Root'), 'Item', Type='Variable', Library='A431EF10', Id='E1360001')


def test_actual_kerrigan_minus_one_constant_declares_once_and_never_initializes(tmp_path):
    gen = Generator(int_target(tmp_path))
    result = gen.generate()
    source = result['source']
    declaration = 'const int libA431EF10_gv_NegativeOffset = -1;'
    assert source.count(declaration) == 1
    assert 'libA431EF10_gv_NegativeOffset =' not in source.replace(declaration, '')
    assert source.index(declaration) < source.index('void InitMap()')
    assert 'libA431EF10_gv_NegativeOffset' not in source[source.index('void InitMap()'):]
    # Declaration is valid, but a negative literal is not array-eligible.
    assert gen.global_constants == {}
    assert all(1 <= row['start'] <= row['end'] <= len(source.splitlines()) for row in result['source_map'])


@pytest.mark.parametrize('literal', ['-2147483648', '-1', '0', '8191', '8192', '2147483647'])
def test_signed_int_constant_boundaries_declare_and_register_eligibility(tmp_path, literal):
    gen = Generator(int_target(tmp_path, literal))
    source = gen.generate()['source']
    declaration = f'const int libA431EF10_gv_NegativeOffset = {literal};'
    assert source.count(declaration) == 1
    assert source.index(declaration) < source.index('void InitMap()')
    assert 'libA431EF10_gv_NegativeOffset =' not in source.replace(declaration, '')
    number = int(literal)
    registered = [value for value in gen.global_constants.values()]
    assert registered == ([number] if 0 <= number <= 8191 else [])


@pytest.mark.parametrize('literal', ['-2147483649', '2147483648', '99999999999', '--1', '+-1', '- 1',
                                     ' 1', '1 ', '1\n', '+1', '-1.0', '1.5', '1e3', '-1e3',
                                     '-0x10', '1+2', '-1+2', '', '-', 'abc'])
def test_signed_int_constant_invalid_spelling_or_range_is_rejected(tmp_path, literal):
    with pytest.raises(SC2Error):
        Generator(int_target(tmp_path, literal)).generate()


@pytest.mark.parametrize('bound_id,literal', [('1C71FE0D', '-1'), ('1C71FE0D', '8192')])
def test_referenced_int_constant_outside_array_bounds_stays_rejected(tmp_path, bound_id, literal):
    def mutate(lib, node, value):
        add_array(lib, bound_id)
    with pytest.raises(SC2Error, match='registered global constant int'):
        Generator(int_target(tmp_path, literal, mutate=mutate)).generate()


@pytest.mark.parametrize('literal,expected', [('0', 'int[1] libA431EF10_gv_Boundaries;'),
                                              ('8191', 'int[8192] libA431EF10_gv_Boundaries;')])
def test_referenced_array_eligible_int_constant_still_supplies_dimension(tmp_path, literal, expected):
    def mutate(lib, node, value):
        add_array(lib, '1C71FE0D')
    source = Generator(int_target(tmp_path, literal, mutate=mutate)).generate()['source']
    assert source.count(expected) == 1
    assert source.count(f'const int libA431EF10_gv_NegativeOffset = {literal};') == 1
    assert 'libA431EF10_gv_Boundaries = ' not in source


def test_map_local_constant_supplies_array_bound(tmp_path):
    root, mods = gui_target(tmp_path)
    tree = E.parse(root/'Triggers')
    gui = tree.getroot()
    gui.find('Root').extend(E.fromstring('''<Root>
      <Item Type="Variable" Id="CA000002"/><Item Type="Variable" Id="CA000001"/>
    </Root>'''))
    gui.extend(E.fromstring('''<Root>
      <Element Type="Variable" Id="CA000001"><Identifier>CampLimit</Identifier>
        <VariableType><Type Value="int"/><Constant/></VariableType><Value Type="Param" Id="CA000003"/>
      </Element>
      <Element Type="Variable" Id="CA000002"><Identifier>CampGroups</Identifier>
        <VariableType><Type Value="unitgroup"/><ArraySize Dim="0" Type="Variable" Id="CA000001"/></VariableType>
      </Element>
      <Element Type="Param" Id="CA000003"><Value>3</Value><ValueType Type="int"/></Element>
    </Root>'''))
    tree.write(root/'Triggers',encoding='utf-8')
    source = Generator(target_for(root,str(mods))).generate()['source']
    assert 'unitgroup[4] gv_CampGroups;' in source


def test_map_point_grid_uses_local_bound_and_implicit_null(tmp_path):
    root, mods = gui_target(tmp_path)
    tree = E.parse(root/'Triggers')
    gui = tree.getroot()
    gui.find('Root').extend(E.fromstring('''<Root>
      <Item Type="Variable" Id="CA000001"/><Item Type="Variable" Id="CA000002"/>
    </Root>'''))
    gui.extend(E.fromstring('''<Root>
      <Element Type="Variable" Id="CA000001"><Identifier>CampLimit</Identifier>
        <VariableType><Type Value="int"/><Constant/></VariableType><Value Type="Param" Id="CA000003"/>
      </Element>
      <Element Type="Variable" Id="CA000002"><Identifier>GatherPoints</Identifier>
        <VariableType><Type Value="point"/><ArraySize Dim="0" Type="Variable" Id="CA000001"/><ArraySize Dim="1" Value="2"/></VariableType>
        <Value Type="Param" Id="CA000004"/>
      </Element>
      <Element Type="Param" Id="CA000003"><Value>15</Value><ValueType Type="int"/></Element>
      <Element Type="Param" Id="CA000004"><Preset Type="PresetValue" Library="Ntve" Id="568CBBF1"/></Element>
    </Root>'''))
    tree.write(root/'Triggers',encoding='utf-8')
    path=mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.TriggerLib'
    native=E.parse(path)
    native.getroot().append(E.fromstring('''<Element Type="PresetValue" Id="568CBBF1">
      <Identifier>NoPoint</Identifier><DefinesDefault/><Value>null</Value>
    </Element>'''))
    native.write(path,encoding='utf-8')
    source=Generator(target_for(root,str(mods))).generate()['source']
    assert 'point[16][3] gv_GatherPoints;' in source
    assert 'gv_GatherPoints_InitArray' not in source


def test_map_implicit_integer_preset_keeps_item_order(tmp_path):
    root, mods = gui_target(tmp_path)
    tree=E.parse(root/'Triggers')
    gui=tree.getroot()
    E.SubElement(gui.find('Root'),'Item',Type='Variable',Id='CA000005')
    gui.extend(E.fromstring('''<Root>
      <Element Type="Variable" Id="CA000005"><Identifier>FieldState</Identifier>
        <VariableType><Type Value="int"/></VariableType><Value Type="Param" Id="CA000006"/>
      </Element>
      <Element Type="Param" Id="CA000006"><Preset Type="PresetValue" Id="CA000009"/></Element>
      <Element Type="Preset" Id="CA000010"><PresetInteger/><BaseType Value="int"/>
        <Item Type="PresetValue" Id="CA000007"/><Item Type="PresetValue" Id="CA000008"/><Item Type="PresetValue" Id="CA000009"/>
      </Element>
      <Element Type="PresetValue" Id="CA000007"/><Element Type="PresetValue" Id="CA000008"/><Element Type="PresetValue" Id="CA000009"/>
    </Root>'''))
    tree.write(root/'Triggers',encoding='utf-8')
    source=Generator(target_for(root,str(mods))).generate()['source']
    assert 'gv_FieldState = 2;' in source


@pytest.mark.parametrize('value_category', ['Unit', 'Abil'])
def test_game_link_constant_uses_matching_catalog_category(tmp_path, value_category):
    def mutate(lib, node, value):
        vt = node.find('VariableType')
        vt.find('Type').set('Value','gamelink')
        vt.insert(1,E.Element('GameType',Value='Unit'))
        value.find('ValueType').set('Type','gamelink')
        E.SubElement(value,'ValueGameType',Type=value_category)
    gen = Generator(int_target(tmp_path,'PsiDisintegratorPowerLink',mutate=mutate))
    if value_category!='Unit':
        with pytest.raises(SC2Error,match='unsupported constant value'):
            gen.generate()
        return
    assert 'const string libA431EF10_gv_NegativeOffset = "PsiDisintegratorPowerLink";' in gen.generate()['source']
    assert gen.global_constants == {}


@pytest.mark.parametrize('case', ['type-mismatch', 'constant-attribute', 'array', 'dynamic'])
def test_signed_int_constant_keeps_existing_shape_validation(tmp_path, case):
    def mutate(lib, node, value):
        if case == 'type-mismatch':
            value.find('ValueType').set('Type', 'fixed')
        elif case == 'constant-attribute':
            node.find('VariableType/Constant').set('Id', 'bad')
        elif case == 'array':
            E.SubElement(node.find('VariableType'), 'ArraySize', Dim='0', Value='5')
        elif case == 'dynamic':
            value.remove(value.find('Value'))
            E.SubElement(value, 'Variable', Type='Variable', Library='A431EF10', Id='1C71FE0D')
    with pytest.raises(SC2Error):
        Generator(int_target(tmp_path, mutate=mutate)).generate()
