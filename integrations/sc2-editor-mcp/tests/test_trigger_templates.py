import pytest

from sc2_mcp.errors import SC2Error


def test_nested_macro_arguments_and_quoted_separators():
    from sc2_mcp.trigger_templates import expand
    calls = []
    def render(name, args):
        calls.append((name, args))
        return {'PARAM': 'a + b', 'SUBFUNCS': 'x();\ny();'}[name]
    result = expand('(#PARAM(val," " #PARAM(op) " ")); #SUBFUNCS(actions)', render)
    assert result == '(a + b); x();\ny();'
    assert calls == [('PARAM', ['val', '" " #PARAM(op) " "']), ('SUBFUNCS', ['actions'])]


def test_macros_inside_strings_and_comments_are_literal():
    from sc2_mcp.trigger_templates import expand
    source = '"#PARAM(a)" /* #PARAM(b) */ // #PARAM(c)\n#PARAM(d)'
    assert expand(source, lambda n, a: '42') == source.replace('#PARAM(d)', '42')


def test_unterminated_template_rejected():
    from sc2_mcp.trigger_templates import expand
    with pytest.raises(SC2Error, match='unterminated'):
        expand('#PARAM(a', lambda n, a: '')


def test_expression_placeholders_preserve_precedence_and_reject_missing():
    from sc2_mcp.trigger_templates import expression
    assert expression('~A~ * (~B~ + 1)', {'A': 'x + y', 'B': 'Next()'}) == '((x + y) * ((Next()) + 1))'
    with pytest.raises(SC2Error, match='placeholder'):
        expression('~Absent~ + 1', {'A': '1'})
    with pytest.raises(SC2Error, match='expression'):
        expression('~A~; Inject()', {'A': '1'})


def test_gui_expression_nodes_compile_from_expression_codes():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    key = t.put('Param')
    node = t.nodes[key]
    E.SubElement(node, 'ExpressionType', Type='fixed')
    E.SubElement(node, 'ExpressionText').text = '~A~ * ~B~'
    for code, value in [('A', '2.0'), ('B', '3.0')]:
        p = t.put('Param')
        E.SubElement(t.nodes[p], 'ExpressionCode', Value=code)
        E.SubElement(t.nodes[p], 'ValueType', Type='fixed')
        E.SubElement(t.nodes[p], 'Value').text = value
        t.ref(node, 'ExpressionParam', p)
    assert t.generator.expr(t.doc, key, node) == '((2.0) * (3.0))'


def test_string_expression_quotes_literal_segments_and_preserves_token_order():
    from sc2_mcp.trigger_templates import string_expression
    assert string_expression('SetScale ~A~ ~B~', {'A': 'Next()', 'B': '"x"'}) == '("SetScale " + (Next()) + " " + ("x"))'
    assert string_expression('"quoted"\\path', {}) == '"\\"quoted\\"\\\\path"'
    with pytest.raises(SC2Error, match='placeholder'):
        string_expression('~Missing~', {})


def test_local_variable_names_match_native_and_custom_script_references():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    function = t.put('FunctionDef')
    local = t.put('Variable')
    E.SubElement(t.nodes[local], 'Identifier').text = 'Counter'
    E.SubElement(E.SubElement(t.nodes[local], 'VariableType'), 'Type', Value='int')
    t.ref(t.nodes[function], 'Variable', local)
    assert t.generator.body(t.doc, function, t.nodes[function]) == 'int lv_Counter;'
    assert t.generator.symbol(t.doc, local) == 'lv_Counter'


def test_internal_trigger_metadata_is_nonexecuting():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    key = t.put('Trigger')
    E.SubElement(t.nodes[key], 'Internal')
    assert t.generator.body(t.doc, key, t.nodes[key]) == ''


def test_integer_switch_caches_selector_once_and_preserves_case_order():
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    case = t.case('3', [t.marker('Hit')])
    ref = t.nodes[case].find('Parameter')
    t.nodes[(ref.get('Library'), ref.get('Type'), ref.get('Id'))].find('ValueType').set('Type', 'int')
    switch = t.switch(selector=t.selector('FunctionCall', 'int'), cases=[case], defaults=[t.marker('Miss')])
    code = t.body(switch)
    assert code.count('Selector()') == 1
    assert 'int autoTemplate_' in code
    assert code.index('Selector()') < code.index('Hit();') < code.index('Miss();')
    assert 'else' in code


def test_thread_action_copies_parameters_before_body_and_dispatches_without_wait(tmp_path):
    from xml.etree import ElementTree as E
    from test_trigger_coverage import gui_target
    from sc2_mcp.trigger_pipeline import target_for
    from sc2_mcp.trigger_codegen import Generator
    root, mods = gui_target(tmp_path)
    path = root / 'Triggers'
    tree = E.parse(path)
    top = tree.getroot()
    E.SubElement(top.find('Root'), 'Item', Type='FunctionDef', Id='20000001')
    f = E.SubElement(top, 'Element', Type='FunctionDef', Id='20000001')
    E.SubElement(f, 'Identifier').text = 'Background'
    E.SubElement(f, 'FlagAction')
    E.SubElement(f, 'FlagCreateThread')
    E.SubElement(f, 'Parameter', Type='ParamDef', Id='20000002')
    p = E.SubElement(top, 'Element', Type='ParamDef', Id='20000002')
    E.SubElement(p, 'Identifier').text = 'Input'
    E.SubElement(E.SubElement(p, 'ParameterType'), 'Type', Value='int')
    tree.write(path, encoding='utf-8')
    result = Generator(target_for(root, str(mods))).generate()['source']
    assert 'void gf_Background(int lp_Input)' in result
    assert 'auto_gf_Background_lp_Input = lp_Input;' in result
    assert 'TriggerExecute(auto_gf_Background_Trigger, false, false);' in result
    assert 'bool auto_gf_Background_TriggerFunc(bool testConds, bool runActions)' in result
    callback = result[result.index('bool auto_gf_Background_TriggerFunc(bool testConds, bool runActions) {'):]
    assert 'int lp_Input;' in callback
    assert 'lp_Input = auto_gf_Background_lp_Input;' in callback
    assert 'return true;' in callback


def test_text_expression_uses_runtime_localization_and_does_not_hoist_token_side_effects():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    key = t.put('Param')
    E.SubElement(t.nodes[key], 'ExpressionType', Type='text')
    token = t.put('Param')
    E.SubElement(t.nodes[token], 'ExpressionCode', Value='Name')
    E.SubElement(t.nodes[token], 'Value',).text = 'NameKey'
    E.SubElement(t.nodes[token], 'ValueType', Type='text')
    t.ref(t.nodes[key], 'ExpressionParam', token)
    code = t.generator.expr(t.doc, key, t.nodes[key])
    assert 'StringExternal("NameKey")' in code
    helpers = '\n'.join(t.generator.expression_helpers.values())
    assert 'TextExpressionSetToken(' in helpers
    assert 'TextExpressionAssemble(' in helpers
    assert 'Param/Expression/' in helpers
    assert 'StringExternal("NameKey")' not in helpers


def test_custom_typed_parameter_is_expression_not_quoted_text():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    key = t.put('Param')
    E.SubElement(t.nodes[key], 'CustomType', Type='fixed')
    E.SubElement(t.nodes[key], 'ScriptCode').text = ' ComputeValue() '
    assert t.generator.expr(t.doc, key, t.nodes[key]) == '(ComputeValue())'


def test_preset_group_metadata_does_not_create_a_second_value():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    group = t.put('Preset')
    member = t.put('PresetValue')
    t.ref(t.nodes[group], 'Item', member)
    E.SubElement(t.nodes[member], 'Value').text = '7'
    key = t.put('Param')
    E.SubElement(t.nodes[key], 'ValueType', Type='preset')
    t.ref(t.nodes[key], 'ValueElement', group)
    t.ref(t.nodes[key], 'ValuePreset', member)
    assert t.generator.expr(t.doc, key, t.nodes[key]) == '7'


def test_generated_constant_preset_keeps_editor_ordinal():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_integer_presets import PresetTree
    t = PresetTree()
    E.SubElement(t.group, 'PresetGenConstVar')
    assert [t.value(i) for i in range(3)] == ['0', '1', '2']


def test_native_compatibility_local_is_unique_for_each_inline_call(tmp_path):
    from xml.etree import ElementTree as E
    from test_trigger_coverage import gui_target
    from sc2_mcp.trigger_pipeline import target_for
    from sc2_mcp.trigger_codegen import Generator
    root, mods = gui_target(tmp_path)
    lib = mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.TriggerLib'
    tree = E.parse(lib)
    top = tree.getroot()
    top.extend(E.fromstring('''<Elements>
      <Element Type="FunctionDef" Id="ABC00001"><Identifier>CompatibilityLocal</Identifier>
        <FlagNative/><FlagAction/><Variable Type="Variable" Library="Ntve" Id="ABC00002"/>
        <FunctionCall Type="FunctionCall" Library="Ntve" Id="ABC00003"/></Element>
      <Element Type="Variable" Id="ABC00002"><Identifier>Temporary</Identifier><VariableType><Type Value="int"/></VariableType></Element>
      <Element Type="FunctionCall" Id="ABC00003"><FunctionDef Type="FunctionDef" Library="Ntve" Id="00000123"/><ScriptCode>// local test</ScriptCode></Element>
    </Elements>'''))
    tree.write(lib, encoding='utf-8')
    tree = E.parse(root / 'Triggers')
    tree.getroot().find("Element[@Id='10000003']/FunctionDef").set('Id', 'ABC00001')
    tree.write(root / 'Triggers', encoding='utf-8')
    source = Generator(target_for(root, str(mods))).generate()['source']
    assert 'int autoCompat_10000003_gv_Temporary;' in source


@pytest.mark.parametrize('typ,metadata', [('filepath', [('AssetType', 'Image')]),
    ('gamelink', [('GameType', 'Behavior'), ('EntryType', 'CBehaviorResource')]),
    ('abilcmd', [('CmdTarget', 'Unit')])])
def test_selector_metadata_preserves_galaxy_type(typ, metadata):
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    t.generator.bindings.aliases = {'filepath': 'string', 'gamelink': 'string'}
    key = t.put('Variable')
    vt = E.SubElement(t.nodes[key], 'VariableType')
    E.SubElement(vt, 'Type', Value=typ)
    for tag, value in metadata:
        E.SubElement(vt, tag, Value=value)
    assert t.generator.typ(t.nodes[key], t.doc, key, 'VariableType') == ('abilcmd' if typ == 'abilcmd' else 'string')


@pytest.mark.parametrize('typ,value', [('convline', 'Conversation|Line'), ('charge', 'Abil/Charge'),
    ('catalogscope', 'CUnit'), ('fontstyle', 'Heading'), ('gameoptionvalue', '0'),
    ('gameoption','simplecommandcard'), ('catalogfieldname','LifeRegenRate')])
def test_string_backed_native_literals(typ, value):
    import json
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    t.generator.bindings.aliases = {typ: 'string'}
    key = t.put('Param')
    E.SubElement(t.nodes[key], 'ValueType', Type=typ)
    E.SubElement(t.nodes[key], 'Value').text = value
    assert t.generator.expr(t.doc, key, t.nodes[key]) == json.dumps(value)


@pytest.mark.parametrize('typ,identifier,expected', [('filepath',None,'""'),
    ('playercolor',None,'0'),('playercolor','12','12')])
def test_editor_empty_literal_and_color_index(typ, identifier, expected):
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t = SwitchTree()
    key = t.put('Param')
    E.SubElement(t.nodes[key], 'ValueType', Type=typ)
    if identifier is not None:
        E.SubElement(t.nodes[key], 'ValueId', Id=identifier)
    assert t.generator.expr(t.doc, key, t.nodes[key]) == expected


@pytest.mark.parametrize('typ,value',[('userinstance','Example'),('catalogfieldpath','FlagArray[1]')])
def test_string_reference_context_is_optional(typ,value):
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t=SwitchTree()
    t.generator.bindings.aliases={typ:'string'}
    key=t.put('Param')
    E.SubElement(t.nodes[key],'ValueType',Type=typ)
    E.SubElement(t.nodes[key],'Value').text=value
    assert t.generator.expr(t.doc,key,t.nodes[key])=='"'+value+'"'


def test_native_declaration_takes_precedence_over_compatibility_body():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t=SwitchTree()
    definition=t.definition('ExistingNative',library='Ntve')
    f=t.nodes[definition]
    E.SubElement(f,'FlagNative')
    E.SubElement(f,'FunctionCall',Type='FunctionCall',Library='Ntve',Id='ABSENT')
    t.generator.bindings.candidates=lambda name:[{'name':name}] if name=='ExistingNative' else []
    t.generator.bindings.bind=lambda *args:'ExistingNative()'
    key=t.call(definition)
    assert t.generator.call(t.doc,key,t.nodes[key])=='ExistingNative();'


def test_continue_preserves_counting_loop_update():
    from xml.etree import ElementTree as E
    from test_trigger_codegen_foreach_constant import loop_tree
    from test_trigger_codegen_string_switch import Mapping
    t,key,f=loop_tree()
    t.generator.bindings=Mapping()
    d=t.definition('Continue',library='Ntve',ident='268BBACB')
    E.SubElement(t.nodes[d],'ScriptCode').text='#SMARTCONTINUE'
    c=t.call(d)
    role=f.find('SubFunctionType')
    t.ref(t.nodes[c],'SubFunctionType',(role.get('Library'),role.get('Type'),role.get('Id')))
    t.ref(t.nodes[key],'FunctionCall',c)
    code=t.body(key)
    assert 'for(' in code and 'gv_Index+=autoTemplate_' in code and 'continue;' in code
    assert t.generator.loop_depth==0


@pytest.mark.parametrize('value',['Color(100,100,100)','ColorWithAlpha(0,0,0,0)',
    'Color(150*100/255,150*100/255,30*100/255)'])
def test_source_bound_color_preset_constructor(value):
    from xml.etree import ElementTree as E
    from test_trigger_codegen_string_switch import SwitchTree
    t=SwitchTree()
    preset=t.put('PresetValue','Ntve')
    E.SubElement(t.nodes[preset],'Value').text=value
    key=t.put('Param')
    t.ref(t.nodes[key],'Preset',preset)
    assert t.generator.expr(t.doc,key,t.nodes[key])==value
