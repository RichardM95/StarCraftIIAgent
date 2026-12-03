from xml.etree import ElementTree as E

from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_codegen_global_arrays import fixture


def test_nonzero_scalar_array_initializes_each_slot(tmp_path):
    def mutate(lib):
        lib.find("Element[@Id='7B6C6E32']/Value").text = '7'
    root, mods, _ = fixture(tmp_path, mutate)
    source = Generator(target_for(root, str(mods))).generate()['source']
    assert 'libA431EF10_gv_Offered[initIndex] = 7;' in source
    assert 'initIndex <= 10' in source
    assert source.index('libA431EF10_gv_Offered_InitArray();', source.index('void InitMap()')) < source.index('TriggerCreate(', source.index('void InitMap()'))


def test_local_integer_array_uses_maximum_index_plus_one(tmp_path):
    root, mods, _ = fixture(tmp_path)
    path = root / 'Triggers'
    tree = E.parse(path)
    t = tree.getroot()
    variable = E.SubElement(t, 'Element', Type='Variable', Id='20000001')
    E.SubElement(variable, 'Identifier').text = 'LocalArray'
    typ = E.SubElement(variable, 'VariableType')
    E.SubElement(typ, 'Type', Value='int')
    E.SubElement(typ, 'ArraySize', Dim='0', Value='3')
    E.SubElement(t.find("Element[@Id='10000001']"), 'Variable', Type='Variable', Id='20000001')
    tree.write(path, encoding='utf-8')
    source = Generator(target_for(root, str(mods))).generate()['source']
    assert 'int[4] lv_LocalArray;' in source


def test_local_constant_is_initialized_in_its_declaration(tmp_path):
    root, mods, _ = fixture(tmp_path)
    path = root / 'Triggers'
    tree = E.parse(path)
    top = tree.getroot()
    v = E.SubElement(top, 'Element', Type='Variable', Id='20000001')
    E.SubElement(v, 'Identifier').text = 'Delay'
    typ = E.SubElement(v, 'VariableType')
    E.SubElement(typ, 'Type', Value='fixed')
    E.SubElement(typ, 'Constant')
    E.SubElement(v, 'Value', Type='Param', Id='20000002')
    p = E.SubElement(top, 'Element', Type='Param', Id='20000002')
    E.SubElement(p, 'ValueType', Type='fixed')
    E.SubElement(p, 'Value').text = '1.5'
    E.SubElement(top.find("Element[@Id='10000001']"), 'Variable', Type='Variable', Id='20000001')
    tree.write(path, encoding='utf-8')
    source = Generator(target_for(root, str(mods))).generate()['source']
    assert 'const fixed lv_Delay = 1.5;' in source
    assert source.count('lv_Delay =') == 1
