"""Independent verification fixture: exact observed Unit/Weapon global gamelinks and Ntve null."""
import xml.etree.ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from sc2_mcp.galaxy_frontend import check_files
from test_trigger_pipeline import gui_target

LIB = 'A431EF10'
# Exact editor sample shape: gamelink Unit and Weapon globals of 21 slots, both initialised
# from their type's Ntve null preset Param.
GAMELINKS = {
    'UnitArray': ('C0A10501', 'C0A10502', 'Unit'),
    'WeaponArray': ('C0A10511', 'C0A10512', 'Weapon'),
}


def null_preset(lib, param_id):
    p = E.SubElement(lib, 'Element', Type='Param', Id=param_id)
    E.SubElement(p, 'Preset', Type='PresetValue', Library='Ntve', Id='C9DCA6C0')


def fixture(tmp_path, mutate=None):
    root, mods = gui_target(tmp_path)
    native = mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.TriggerLib'
    ntree = E.parse(native)
    if not any(e.get('Id') == 'C9DCA6C0' for e in ntree.getroot().iter('Element')):
        preset = E.SubElement(ntree.getroot(), 'Element', Type='PresetValue', Id='C9DCA6C0')
        E.SubElement(preset, 'Identifier').text = 'None'
        E.SubElement(preset, 'Value').text = 'null'
        ntree.write(native, encoding='utf-8')
    tree = E.parse(root / 'Triggers')
    lib = E.SubElement(tree.getroot(), 'Library', Id=LIB)
    tree.getroot().remove(lib)
    tree.getroot().insert(0, lib)
    registry = E.SubElement(lib, 'Root')
    for name, (ident, param, catalog) in GAMELINKS.items():
        node = E.SubElement(lib, 'Element', Type='Variable', Id=ident)
        E.SubElement(node, 'Identifier').text = name
        vt = E.SubElement(node, 'VariableType')
        E.SubElement(vt, 'Type', Value='gamelink')
        E.SubElement(vt, 'GameType', Value=catalog)
        E.SubElement(vt, 'ArraySize', Dim='0', Value='20')
        E.SubElement(node, 'Value', Type='Param', Library=LIB, Id=param)
        null_preset(lib, param)
        E.SubElement(registry, 'Item', Type='Variable', Library=LIB, Id=ident)
    if mutate:
        mutate(lib)
    # Write and read both boundary slots of the Unit array; no substitute default initialization.
    tree.getroot().find("Element[@Id='10000003']/ScriptCode").text = (
        'lib'+LIB+'_gv_UnitArray[0] = lib'+LIB+'_gv_UnitArray[20];')
    tree.write(root / 'Triggers', encoding='utf-8')
    return root, mods, lib


def header(mods):
    return (mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/natives.galaxy').read_text()


def generate(root, mods):
    return Generator(target_for(root, str(mods))).generate()


def test_actual_global_gamelink_arrays_declare_string_21_once(tmp_path):
    root, mods, _ = fixture(tmp_path)
    source = generate(root, mods)['source']
    for name in GAMELINKS:
        assert source.count('string[21] lib'+LIB+'_gv_'+name+';') == 1
        assert 'int[21] lib'+LIB+'_gv_'+name+';' not in source
        assert 'lib'+LIB+'_gv_'+name+' = ' not in source
        assert 'lib'+LIB+'_gv_'+name+' = ' not in source[source.index('void InitMap()'):]
    assert source.index('string[21] lib'+LIB+'_gv_UnitArray;') < source.index('bool gt_Start_Func')


def test_actual_global_gamelink_arrays_pass_frontend(tmp_path):
    root, mods, _ = fixture(tmp_path)
    out = generate(root, mods)
    checked = check_files({'test.galaxy': header(mods) + out['source']}, 'test.galaxy')
    assert checked['status'] == 'static validation passed', checked
    assert all(1 <= m['start'] <= m['end'] <= len(out['source'].splitlines()) for m in out['source_map'])


@pytest.mark.parametrize('slot', [0, 20])
def test_boundary_index_write_and_read_compile(tmp_path, slot):
    root, mods, _ = fixture(tmp_path)
    gen = Generator(target_for(root, str(mods)))
    gen.generate()
    d = next(d for d in gen.target.documents if (LIB, 'Variable', GAMELINKS['UnitArray'][0]) in d.elements)
    ie = E.fromstring(f'<Element Type="Param" Id="E0509021"><ValueType Type="int"/><Value>{slot}</Value></Element>')
    ik = (LIB, 'Param', 'E0509021')
    d.elements[ik] = ie
    gen.target.providers[('', *ik)] = [(d, ie)]
    param = E.fromstring('<Element><Variable Type="Variable" Library="'+LIB+'" Id="'+GAMELINKS['UnitArray'][0]
                         +'"/><Array Type="Param" Library="'+LIB+'" Id="E0509021"/></Element>')
    assert gen.expr(d, (LIB, 'Param', 'E0509022'), param) == 'lib'+LIB+'_gv_UnitArray['+str(slot)+']'
    assert (str(d.path), (LIB, 'Variable', GAMELINKS['UnitArray'][0])) in gen.global_variables


def test_existing_int_array_and_scalar_kept_unchanged(tmp_path):
    def add_int(lib):
        node = E.SubElement(lib, 'Element', Type='Variable', Id='C0A10521')
        E.SubElement(node, 'Identifier').text = 'Ints'
        vt = E.SubElement(node, 'VariableType')
        E.SubElement(vt, 'Type', Value='int')
        E.SubElement(vt, 'ArraySize', Dim='0', Value='10')
        scalar = E.SubElement(lib, 'Element', Type='Variable', Id='C0A10531')
        E.SubElement(scalar, 'Identifier').text = 'Counter'
        E.SubElement(E.SubElement(scalar, 'VariableType'), 'Type', Value='int')
        E.SubElement(scalar, 'Value', Type='Param', Library=LIB, Id='C0A10532')
        p = E.SubElement(lib, 'Element', Type='Param', Id='C0A10532')
        E.SubElement(p, 'ValueType', Type='int')
        E.SubElement(p, 'Value').text = '7'
        for ident in ('C0A10521', 'C0A10531'):
            E.SubElement(lib.find('Root'), 'Item', Type='Variable', Library=LIB, Id=ident)
    root, mods, _ = fixture(tmp_path, add_int)
    source = generate(root, mods)['source']
    assert source.count('int[11] lib'+LIB+'_gv_Ints;') == 1
    assert source.count('string[21] lib'+LIB+'_gv_UnitArray;') == 1
    assert source.count('int lib'+LIB+'_gv_Counter;') == 1
    init = source[source.index('void InitMap()'):]
    assert init.count('lib'+LIB+'_gv_Counter = 7;') == 1
    assert 'gv_Ints = ' not in source and 'gv_UnitArray = ' not in source


@pytest.mark.parametrize('corruption', ['missing-null', 'foreign-preset', 'expr-initializer',
                                        'literal-initializer', 'string', 'anygamelink', 'dimension',
                                        'oversize', 'constant', 'extra-type'])
def test_unsupported_gamelink_array_shapes_fail_closed(tmp_path, corruption):
    def corrupt(lib):
        node = lib.find("Element[@Id='"+GAMELINKS['UnitArray'][0]+"']")
        param = lib.find("Element[@Id='"+GAMELINKS['UnitArray'][1]+"']")
        vt = node.find('VariableType')
        if corruption == 'missing-null':
            node.remove(node.find('Value'))
        elif corruption == 'foreign-preset':
            param.find('Preset').set('Library', 'Other')
        elif corruption == 'expr-initializer':
            param.remove(param.find('Preset'))
            E.SubElement(param, 'ValueType', Type='gamelink')
            E.SubElement(param, 'Value').text = 'Marine'
        elif corruption == 'literal-initializer':
            param.remove(param.find('Preset'))
            E.SubElement(param, 'ValueType', Type='string')
            E.SubElement(param, 'Value').text = 'Marine'
        elif corruption == 'string':
            vt.find('Type').set('Value', 'string')
        elif corruption == 'anygamelink':
            vt.find('Type').set('Value', 'anygamelink')
        elif corruption == 'dimension':
            vt.find('ArraySize').set('Dim', '1')
        elif corruption == 'oversize':
            vt.find('ArraySize').set('Value', '8192')
        elif corruption == 'constant':
            E.SubElement(vt, 'Constant')
        elif corruption == 'extra-type':
            E.SubElement(vt, 'Type', Value='unit')
    root, mods, _ = fixture(tmp_path, corrupt)
    with pytest.raises(SC2Error):
        generate(root, mods)


@pytest.mark.parametrize('maximum', [0,8191])
def test_observed_gamelink_maximum_boundaries(tmp_path,maximum):
    def change(lib):
        for ident,_,_ in GAMELINKS.values():
            lib.find("Element[@Id='"+ident+"']/VariableType/ArraySize").set('Value',str(maximum))
    root,mods,_=fixture(tmp_path,change)
    tree=E.parse(root/'Triggers')
    tree.getroot().find("Element[@Id='10000003']/ScriptCode").text='// boundary declaration only'
    tree.write(root/'Triggers',encoding='utf-8')
    source=generate(root,mods)['source']
    for name in GAMELINKS:assert 'string['+str(maximum+1)+'] lib'+LIB+'_gv_'+name+';' in source

@pytest.mark.parametrize('bad', ['missing','duplicate','wrong','nested'])
def test_catalog_metadata_fail_closed(tmp_path,bad):
    def change(lib):
        vt=lib.find("Element[@Id='C0A10501']/VariableType")
        game=vt.find('GameType')
        if bad=='missing':vt.remove(game)
        elif bad=='duplicate':E.SubElement(vt,'GameType',Value='Weapon')
        elif bad=='wrong':game.set('Value','Effect')
        else:E.SubElement(game,'FutureMetadata')
    root,mods,_=fixture(tmp_path,change)
    with pytest.raises(SC2Error):generate(root,mods)


@pytest.mark.parametrize('bad',['changed-null-value','other-null-id','duplicate-preset','nested-preset'])
def test_verified_null_initializer_is_required(tmp_path,bad):
    root,mods,_=fixture(tmp_path)
    path=root/'Triggers';tree=E.parse(path);lib=tree.getroot().find("Library[@Id='A431EF10']")
    param=lib.find("Element[@Id='C0A10502']");preset=param.find('Preset')
    native=mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.TriggerLib'
    ntree=E.parse(native)
    if bad=='changed-null-value':
        next(e for e in ntree.getroot().iter('Element') if e.get('Id')=='C9DCA6C0').find('Value').text='0'
    elif bad=='other-null-id':
        p=E.SubElement(ntree.getroot(),'Element',Type='PresetValue',Id='C0A10999')
        E.SubElement(p,'Value').text='null';preset.set('Id','C0A10999')
    elif bad=='duplicate-preset':E.SubElement(param,'Preset',dict(preset.attrib))
    else:E.SubElement(preset,'FutureTemplate')
    ntree.write(native,encoding='utf-8');tree.write(path,encoding='utf-8')
    with pytest.raises(SC2Error):generate(root,mods)
