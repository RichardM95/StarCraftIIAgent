"""Editor shapes for one-dimensional global arrays and their defaults."""
import xml.etree.ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from sc2_mcp.galaxy_frontend import check_files
from test_trigger_pipeline import gui_target


def fixture(tmp_path, mutate=None):
    root, mods = gui_target(tmp_path)
    tree = E.parse(root/'Triggers')
    lib = E.SubElement(tree.getroot(),'Library',Id='A431EF10')
    tree.getroot().remove(lib)
    tree.getroot().insert(0,lib)
    registry = E.SubElement(lib,'Root')
    elements = [E.fromstring(x) for x in ['<Element Type="Variable" Id="35A83956">\n            <VariableType>\n                <Type Value="int" />\n                <ArraySize Dim="0" Value="10" />\n            </VariableType>\n            <Value Type="Param" Library="A431EF10" Id="7B6C6E32" />\n        </Element>\n        ', '<Element Type="Variable" Id="7959C8A9">\n            <VariableType>\n                <Type Value="int" />\n                <ArraySize Dim="0" Type="Variable" Library="A431EF10" Id="03F18ABA" />\n            </VariableType>\n            <Value Type="Param" Library="A431EF10" Id="BA2A88F0" />\n        </Element>\n        ']]
    elements += list(E.fromstring('<X><Element Type="Variable" Id="03F18ABA">\n            <VariableType>\n                <Type Value="int" />\n                <Constant />\n            </VariableType>\n            <Value Type="Param" Library="A431EF10" Id="26589CCC" />\n        </Element>\n        \n<Element Type="Param" Id="26589CCC">\n            <Value>10</Value>\n            <ValueType Type="int" />\n        </Element>\n        \n<Element Type="Param" Id="7B6C6E32">\n            <Value>0</Value>\n            <ValueType Type="int" />\n        </Element>\n        \n<Element Type="Param" Id="BA2A88F0">\n            <Value>0</Value>\n            <ValueType Type="int" />\n        </Element>\n        </X>'))
    names = {'35A83956':'Offered','7959C8A9':'Shop','03F18ABA':'Slots'}
    for node in elements:
        lib.append(node)
        if node.get('Type') == 'Variable':
            E.SubElement(node,'Identifier').text = names[node.get('Id')]
            E.SubElement(registry,'Item',Type='Variable',Library='A431EF10',Id=node.get('Id'))
    if mutate:
        mutate(lib)
    # Read/write both boundary slots; no substitute default initialization.
    tree.getroot().find("Element[@Id='10000003']/ScriptCode").text = 'libA431EF10_gv_Offered[0] = 23;\nlibA431EF10_gv_Shop[10] = libA431EF10_gv_Offered[0];'
    tree.write(root/'Triggers',encoding='utf-8')
    return root, mods, lib

def test_actual_two_globals_and_forward_constant_declare_once(tmp_path):
    root, mods, _ = fixture(tmp_path)
    out = Generator(target_for(root,str(mods))).generate()
    source = out['source']
    for symbol in ('Offered','Shop'):
        assert source.count('int[11] libA431EF10_gv_'+symbol+';') == 1
        assert 'libA431EF10_gv_'+symbol+' = ' not in source
    assert source.count('const int libA431EF10_gv_Slots = 10;') == 1
    assert source.index('const int libA431EF10_gv_Slots = 10;') < source.index('bool gt_Start_Func')
    assert 'libA431EF10_gv_Slots =' not in source[source.index('void InitMap()'):]
    header = (mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs/natives.galaxy').read_text()
    checked = check_files({'test.galaxy':header+source},'test.galaxy')
    assert checked['status'] == 'static validation passed', checked
    assert all(1 <= m['start'] <= m['end'] <= len(source.splitlines()) for m in out['source_map'])

def test_existing_scalar_initializer_keeps_original_initmap_order(tmp_path):
    def add_scalar(lib):
        n=E.SubElement(lib,'Element',Type='Variable',Id='E0509001')
        E.SubElement(n,'Identifier').text='ExistingScalar'
        E.SubElement(E.SubElement(n,'VariableType'),'Type',Value='int')
        E.SubElement(n,'Value',Type='Param',Library='A431EF10',Id='E0509002')
        p=E.SubElement(lib,'Element',Type='Param',Id='E0509002')
        E.SubElement(p,'ValueType',Type='int')
        E.SubElement(p,'Value').text='7'
        E.SubElement(lib.find('Root'),'Item',Type='Variable',Library='A431EF10',Id='E0509001')
    root,mods,_=fixture(tmp_path,add_scalar)
    source=Generator(target_for(root,str(mods))).generate()['source']
    init=source[source.index('void InitMap()'):]
    assert init.count('libA431EF10_gv_ExistingScalar = 7;')==1
    assert source.count('int libA431EF10_gv_ExistingScalar;')==1

def test_absent_array_defaults_remain_natural_zero(tmp_path):
    def remove_defaults(lib):
        for ident in ('35A83956','7959C8A9'):
            node=lib.find(f"Element[@Id='{ident}']")
            node.remove(node.find('Value'))
    root,mods,_=fixture(tmp_path,remove_defaults)
    source=Generator(target_for(root,str(mods))).generate()['source']
    assert 'int[11] libA431EF10_gv_Offered;' in source
    assert 'int[11] libA431EF10_gv_Shop;' in source
    assert 'gv_Offered = ' not in source and 'gv_Shop = ' not in source


def test_editor_uninitialized_global_string_array(tmp_path):
    def add_string_arrays(lib):
        for identity, name in (('A2850001', 'krStukovLifeApplied'), ('A2850003', 'krStukovLifeLoaded')):
            variable = E.SubElement(lib, 'Element', Type='Variable', Id=identity)
            E.SubElement(variable, 'Identifier').text = name
            variable_type = E.SubElement(variable, 'VariableType')
            E.SubElement(variable_type, 'Type', Value='string')
            E.SubElement(variable_type, 'ArraySize', Dim='0', Value='3')
            E.SubElement(lib.find('Root'), 'Item', Type='Variable', Library='A431EF10', Id=identity)

    root, mods, _ = fixture(tmp_path, add_string_arrays)
    source = Generator(target_for(root, str(mods))).generate()['source']
    for name in ('krStukovLifeApplied', 'krStukovLifeLoaded'):
        symbol = 'libA431EF10_gv_' + name
        assert source.count(f'string[4] {symbol};') == 1
        assert f'{symbol} =' not in source
        assert f'{symbol}[' not in source
    natives = mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs/natives.galaxy'
    checked = check_files({'test.galaxy': natives.read_text() + source}, 'test.galaxy')
    assert checked['status'] == 'static validation passed', checked


@pytest.mark.parametrize(('array_type', 'initializer_type', 'literal', 'accepted'), [
    ('fixed', 'fixed', '0', True),
    ('fixed', 'fixed', '1', True),
    ('fixed', 'int', '0', False),
    ('bool', 'bool', 'false', True),
    ('bool', 'bool', 'true', True),
    ('bool', 'fixed', '0', False),
])
def test_editor_scalar_array_default(tmp_path, array_type, initializer_type, literal, accepted):
    def add_fixed_array(lib):
        variable = E.SubElement(lib, 'Element', Type='Variable', Id='FD6BEC02')
        E.SubElement(variable, 'Identifier').text = 'offsets_default'
        variable_type = E.SubElement(variable, 'VariableType')
        E.SubElement(variable_type, 'Type', Value=array_type)
        E.SubElement(variable_type, 'ArraySize', Dim='0', Value='4')
        E.SubElement(variable, 'Value', Type='Param', Library='A431EF10', Id='5E885E16')
        initializer = E.SubElement(lib, 'Element', Type='Param', Id='5E885E16')
        E.SubElement(initializer, 'Value').text = literal
        E.SubElement(initializer, 'ValueType', Type=initializer_type)
        E.SubElement(lib.find('Root'), 'Item', Type='Variable', Library='A431EF10', Id='FD6BEC02')

    root, mods, _ = fixture(tmp_path, add_fixed_array)
    generator = Generator(target_for(root, str(mods)))
    if not accepted:
        with pytest.raises(SC2Error, match=f'unsupported global {array_type} array initializer'):
            generator.generate()
        return

    source = generator.generate()['source']
    symbol = 'libA431EF10_gv_offsets_default'
    assert source.count(f'{array_type}[5] {symbol};') == 1
    assert f'{symbol} =' not in source
    if literal in {'0','false'}:
        assert f'{symbol}[' not in source
    else:
        assert f'] = {literal};' in source


def handle_factory_fixture(tmp_path, factory_id, scalar_type='unitgroup'):
    def add_array(lib):
        lib.append(E.fromstring(f'''
            <Element Type="Variable" Id="D9C85FC3">
                <Identifier>WorkersUnitType2</Identifier>
                <VariableType><Type Value="{scalar_type}"/><ArraySize Dim="0" Value="15"/></VariableType>
                <Value Type="Param" Library="A431EF10" Id="7444C6AE"/>
            </Element>'''))
        lib.append(E.fromstring('''
            <Element Type="Param" Id="7444C6AE">
                <FunctionCall Type="FunctionCall" Library="A431EF10" Id="28CEA4CC"/>
            </Element>'''))
        call = E.SubElement(lib, 'Element', Type='FunctionCall', Id='28CEA4CC')
        E.SubElement(call, 'FunctionDef', Type='FunctionDef', Library='Ntve', Id=factory_id)
        registry = lib.find('Root')
        E.SubElement(registry, 'Item', Type='Variable', Library='A431EF10', Id='D9C85FC3')
        E.SubElement(registry, 'Item', Type='Trigger', Library='A431EF10', Id='FF020001')
        lib.append(E.fromstring('''
            <Element Type="Trigger" Id="FF020001">
                <Identifier>WorkersReady</Identifier>
                <Event Type="FunctionCall" Library="A431EF10" Id="FF020002"/>
                <Action Type="FunctionCall" Library="A431EF10" Id="FF020003"/>
            </Element>'''))
        lib.append(E.fromstring('''
            <Element Type="FunctionCall" Id="FF020002">
                <FunctionDef Type="FunctionDef" Library="Ntve" Id="00000120"/>
            </Element>'''))
        lib.append(E.fromstring('''
            <Element Type="FunctionCall" Id="FF020003">
                <FunctionDef Type="FunctionDef" Library="Ntve" Id="00000123"/>
                <ScriptCode>// This library's variables have been initialized.</ScriptCode>
            </Element>'''))

    root, mods, _ = fixture(tmp_path, add_array)
    core = mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs'
    native_lib = core/'NativeLib.TriggerLib'
    tree = E.parse(native_lib)
    function = E.SubElement(tree.getroot(), 'Element', Type='FunctionDef', Id=factory_id)
    name = {'00000104':'UnitGroupEmpty','00000193':'TimerCreate'}.get(factory_id,'OtherUnitGroup')
    E.SubElement(function, 'Identifier').text = name
    E.SubElement(function, 'FlagCall')
    E.SubElement(function, 'FlagNative')
    E.SubElement(E.SubElement(function, 'ReturnType'), 'Type', Value=scalar_type)
    tree.write(native_lib, encoding='utf-8')
    natives = core/'natives.galaxy'
    with natives.open('a', encoding='utf-8') as header:
        header.write(f'native {scalar_type} {name}();\n')
    return root, mods, natives


@pytest.mark.parametrize('scalar_type,factory_id,factory_name', [
    ('unitgroup','00000104','UnitGroupEmpty'),('timer','00000193','TimerCreate')])
def test_handle_array_allocates_each_slot_before_triggers(tmp_path,scalar_type,factory_id,factory_name):
    root, mods, natives = handle_factory_fixture(tmp_path,factory_id,scalar_type)
    source = Generator(target_for(root, str(mods))).generate()['source']
    symbol = 'libA431EF10_gv_WorkersUnitType2'
    assert source.count(f'{scalar_type}[16] {symbol};') == 1
    helper = f'{symbol}_InitArray'
    body = source.split(f'void {helper}() {{', 1)[1].split('void InitMap()', 1)[0]
    assert 'while (initIndex <= 15)' in body
    assert body.count(f'{symbol}[initIndex] = {factory_name}();') == 1
    assert 'initIndex = initIndex + 1;' in body
    init = source.split('void InitMap()', 1)[1]
    assert init.count(f'{helper}();') == 1
    assert init.index(f'{helper}();') < init.index('TriggerCreate("libA431EF10_gt_WorkersReady_Func")')
    checked = check_files({'test.galaxy': natives.read_text() + source}, 'test.galaxy')
    assert checked['status'] == 'static validation passed', checked


def test_unitgroup_array_rejects_other_factories(tmp_path):
    root, mods, _ = handle_factory_fixture(tmp_path, '0000FA01')
    with pytest.raises(SC2Error, match='unsupported unitgroup array initializer'):
        Generator(target_for(root, str(mods))).generate()


def two_dimension_fixture(tmp_path, duplicate_dimension=False):
    presets = (
        ('59F09C4D', 'WorkersUnitType3', 'abilcmd', 'C7E46DC5', 'NoAbilityCommand', 'null'),
        ('39625769', 'jimTrain', 'unit', 'D6EA4D09', 'none', 'null'),
        ('C0C13F09', 'krUiCardWidgets', 'control', 'FAC49C47', 'none', 'c_invalidDialogControlId'),
    )

    def add_arrays(lib):
        for ordinal, (identity, name, kind, preset_id, _, _) in enumerate(presets, 1):
            default = f'FF03000{ordinal}'
            lib.append(E.fromstring(f'''
                <Element Type="Variable" Id="{identity}">
                    <Identifier>{name}</Identifier>
                    <VariableType>
                        <Type Value="{kind}"/>
                        <ArraySize Dim="0" Value="15"/>
                        <ArraySize Dim="{'0' if duplicate_dimension else '1'}" Value="12"/>
                    </VariableType>
                    <Value Type="Param" Library="A431EF10" Id="{default}"/>
                </Element>'''))
            lib.append(E.fromstring(f'''
                <Element Type="Param" Id="{default}">
                    <Preset Type="PresetValue" Library="Ntve" Id="{preset_id}"/>
                </Element>'''))
            E.SubElement(lib.find('Root'), 'Item', Type='Variable', Library='A431EF10', Id=identity)
        lib.append(E.fromstring('''
            <Element Type="ParamDef" Id="FF030010">
                <Identifier>slot</Identifier><ParameterType><Type Value="int"/></ParameterType>
            </Element>'''))
        next_identity = 0xFF031000

        def node(kind):
            nonlocal next_identity
            next_identity += 1
            return E.SubElement(lib, 'Element', Type=kind, Id=f'{next_identity:08X}')

        def add_index(value):
            param = node('Param')
            if isinstance(value, int):
                E.SubElement(param, 'Value').text = str(value)
                E.SubElement(param, 'ValueType', Type='int')
            elif value == 'slot':
                E.SubElement(param, 'Parameter', Type='ParamDef', Library='A431EF10', Id='FF030010')
            elif value == 'event':
                call = node('FunctionCall')
                E.SubElement(call, 'FunctionDef', Type='FunctionDef', Library='Ntve', Id='00000053')
                E.SubElement(param, 'FunctionCall', Type='FunctionCall', Library='A431EF10', Id=call.get('Id'))
            else:
                E.SubElement(param, 'Variable', Type='Variable', Library='A431EF10', Id='35A83956')
                E.SubElement(param, 'Array', Type='Param', Library='A431EF10', Id=add_index(0))
            return param.get('Id')

        for i, (variable, indices) in enumerate((
            ('59F09C4D', ('slot', 12)),
            ('59F09C4D', ('slot', 13)),
            ('39625769', (13, 'event')),
            ('39625769', ('event', 'offered')),
            ('59F09C4D', ('slot',)),
        ), 20):
            row = E.SubElement(lib, 'Element', Type='Param', Id=f'FF03{i:04d}')
            E.SubElement(row, 'Variable', Type='Variable', Library='A431EF10', Id=variable)
            for index in indices:
                E.SubElement(row, 'Array', Type='Param', Library='A431EF10', Id=add_index(index))

    root, mods, _ = fixture(tmp_path, add_arrays)
    core = mods/'Core.SC2Mod/Base.SC2Data/TriggerLibs'
    native_lib = core/'NativeLib.TriggerLib'
    tree = E.parse(native_lib)
    for _, _, kind, identity, name, value in presets:
        preset = E.SubElement(tree.getroot(), 'Element', Type='PresetValue', Id=identity)
        E.SubElement(preset, 'Identifier').text = name
        if kind == 'abilcmd':
            E.SubElement(preset, 'DefinesDefault')
        E.SubElement(preset, 'Value').text = value
    tree.getroot().append(E.fromstring('''
        <Element Type="FunctionDef" Id="00000053">
            <Identifier>EventPlayer</Identifier><FlagCall/><FlagNative/>
            <ReturnType><Type Value="int"/></ReturnType>
        </Element>'''))
    tree.getroot().extend(E.fromstring('''<Root>
        <Element Type="FunctionDef" Id="6BA3F195">
            <Identifier>DialogControlDestroy</Identifier><FlagAction/><FlagNative/>
            <Parameter Type="ParamDef" Library="Ntve" Id="0B0FBDD2"/>
        </Element>
        <Element Type="ParamDef" Id="0B0FBDD2"><ParameterType><Type Value="control"/></ParameterType></Element>
    </Root>'''))
    tree.write(native_lib, encoding='utf-8')
    natives = core/'natives.galaxy'
    with natives.open('a', encoding='utf-8') as header:
        header.write('native int EventPlayer();\nnative void DialogControlDestroy(int control);\n'
                     'const int c_invalidDialogControlId = -1;\n')
    return root, mods, natives


def test_editor_two_dimensional_globals_preserve_types_defaults_and_indices(tmp_path):
    root, mods, natives = two_dimension_fixture(tmp_path)
    generator = Generator(target_for(root, str(mods)))
    source = generator.generate()['source']
    for kind, symbol in (('abilcmd', 'WorkersUnitType3'), ('unit', 'jimTrain'), ('int', 'krUiCardWidgets')):
        assert source.count(f'{kind}[16][13] libA431EF10_gv_{symbol};') == 1
    assert 'libA431EF10_gv_WorkersUnitType3_InitArray' not in source
    assert 'libA431EF10_gv_jimTrain_InitArray' not in source
    assert 'libA431EF10_gv_krUiCardWidgets[initIndex][initColumn] = c_invalidDialogControlId;' in source
    assert 'while (initIndex <= 15)' in source and 'while (initColumn <= 12)' in source
    assert source.split('void InitMap()', 1)[1].count('libA431EF10_gv_krUiCardWidgets_InitArray();') == 1
    checked = check_files({'test.galaxy': natives.read_text() + source}, 'test.galaxy')
    assert checked['status'] == 'static validation passed', checked

    document = next(d for d in generator.target.documents if d.path == root/'Triggers')

    def value(identity):
        key = ('A431EF10', 'Param', identity)
        return generator.expr(document, key, document.elements[key])

    assert value('FF030020') == 'libA431EF10_gv_WorkersUnitType3[lp_slot][12]'
    assert value('FF030022') == 'libA431EF10_gv_jimTrain[13][EventPlayer()]'
    assert value('FF030023') == 'libA431EF10_gv_jimTrain[EventPlayer()][libA431EF10_gv_Offered[0]]'
    with pytest.raises(SC2Error, match='array index out of range'):
        value('FF030021')
    with pytest.raises(SC2Error, match='one Array index per dimension'):
        value('FF030024')


def test_editor_two_dimensional_globals_reject_duplicate_axis(tmp_path):
    root, mods, _ = two_dimension_fixture(tmp_path, duplicate_dimension=True)
    with pytest.raises(SC2Error, match='duplicate ArraySize'):
        Generator(target_for(root, str(mods))).generate()

@pytest.mark.parametrize('maximum',[0,8191])
def test_global_literal_and_constant_maximum_boundaries(tmp_path,maximum):
    def change(lib):
        lib.find("Element[@Id='35A83956']/VariableType/ArraySize").set('Value',str(maximum))
        lib.find("Element[@Id='26589CCC']/Value").text=str(maximum)
    root,mods,_=fixture(tmp_path,change)
    source=Generator(target_for(root,str(mods))).generate()['source']
    assert 'int['+str(maximum+1)+'] libA431EF10_gv_Offered;' in source
    assert 'int['+str(maximum+1)+'] libA431EF10_gv_Shop;' in source

@pytest.mark.parametrize('bad',['-1','8192','1.5'])
def test_constant_maximum_must_be_bounded_integer_literal(tmp_path,bad):
    def change(lib):lib.find("Element[@Id='26589CCC']/Value").text=bad
    root,mods,_=fixture(tmp_path,change)
    with pytest.raises(SC2Error):Generator(target_for(root,str(mods))).generate()

def test_registered_arrays_keep_literal_and_dynamic_index_and_registration(tmp_path):
    root,mods,_=fixture(tmp_path)
    gen=Generator(target_for(root,str(mods)))
    gen.generate()
    d=next(d for d in gen.target.documents if ('A431EF10','Variable','35A83956') in d.elements)
    for index in ('0','10'):
        ik=('A431EF10','Param','E0509021')
        ie=E.fromstring(f'<Element Type="Param" Id="E0509021"><ValueType Type="int"/><Value>{index}</Value></Element>')
        d.elements[ik]=ie
        gen.target.providers[('',*ik)]=[(d,ie)]
        p=E.fromstring('<Element><Variable Type="Variable" Library="A431EF10" Id="35A83956"/><Array Type="Param" Library="A431EF10" Id="E0509021"/></Element>')
        assert gen.expr(d,('A431EF10','Param','E0509022'),p)==f'libA431EF10_gv_Offered[{index}]'
        assert (str(d.path),('A431EF10','Variable','35A83956')) in gen.global_variables
    vk=('A431EF10','Variable','E0509030')
    ve=E.fromstring('<Element Type="Variable" Id="E0509030"><Identifier>LoopIndex</Identifier><VariableType><Type Value="int"/></VariableType></Element>')
    d.elements[vk]=ve
    gen.target.providers[('',*vk)]=[(d,ve)]
    d.elements[ik]=E.fromstring('<Element Type="Param" Id="E0509021"><Variable Type="Variable" Library="A431EF10" Id="E0509030"/></Element>')
    gen.target.providers[('',*ik)]=[(d,d.elements[ik])]
    assert gen.expr(d,('A431EF10','Param','E0509022'),p)=='libA431EF10_gv_Offered[libA431EF10_gv_LoopIndex]'

@pytest.mark.parametrize('corruption',['expression','dynamic-bound','negative','oversize','dimension','global-string','const-nonliteral'])
def test_actual_global_array_unsupported_shapes_fail(tmp_path,corruption):
    def corrupt(lib):
        first=lib.find("Element[@Id='35A83956']")
        second=lib.find("Element[@Id='7959C8A9']")
        param=lib.find("Element[@Id='7B6C6E32']")
        bound=second.find('VariableType/ArraySize')
        if corruption=='expression':
            param.remove(param.find('Value'))
            E.SubElement(param,'Variable',Type='Variable',Library='A431EF10',Id='03F18ABA')
        elif corruption=='dynamic-bound':
            v=lib.find("Element[@Id='03F18ABA']/VariableType")
            v.remove(v.find('Constant'))
        elif corruption=='negative':first.find('VariableType/ArraySize').set('Value','-1')
        elif corruption=='oversize':first.find('VariableType/ArraySize').set('Value','8192')
        elif corruption=='dimension':bound.set('Dim','1')
        elif corruption=='global-string':first.find('VariableType/Type').set('Value','string')
        elif corruption=='const-nonliteral':lib.find("Element[@Id='26589CCC']/ValueType").set('Type','fixed')
    root,mods,_=fixture(tmp_path,corrupt)
    with pytest.raises(SC2Error):Generator(target_for(root,str(mods))).generate()
