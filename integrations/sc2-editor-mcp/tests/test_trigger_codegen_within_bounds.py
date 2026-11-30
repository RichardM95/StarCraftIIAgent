"""Official Ntve WithinBounds remains an inclusive numeric GUI operator."""
from xml.etree import ElementTree as E

import pytest

from sc2_mcp.errors import SC2Error
from test_trigger_codegen_stop_looping import Tree


DEFINITION = '''<Element Type="FunctionDef" Id="1A5B44D4">
<Identifier>WithinBounds</Identifier><Label Type="Label" Library="Ntve" Id="00000016"/>
<FlagCondition/><FlagOperator/><ReturnType><Type Value="bool"/></ReturnType>
<Parameter Type="ParamDef" Library="Ntve" Id="6342B1C3"/>
<Parameter Type="ParamDef" Library="Ntve" Id="89A1388B"/>
<Parameter Type="ParamDef" Library="Ntve" Id="0C271B21"/>
<ScriptCode>((#PARAM(value) &gt;= #PARAM(min)) &amp;&amp; (#PARAM(value) &lt;= #PARAM(max)))</ScriptCode>
</Element>'''
SLOTS = [('6342B1C3', 'value'), ('89A1388B', 'min'), ('0C271B21', 'max')]


def fixture(values=('7', '1', '9'), order=(2, 0, 1), value_type='int'):
    t = Tree()
    definition = ('Ntve', 'FunctionDef', '1A5B44D4')
    t.nodes[definition] = E.fromstring(DEFINITION)
    args = []
    for (ident, name), value in zip(SLOTS, values):
        pd = t.put('ParamDef', 'Ntve', ident)
        E.SubElement(t.nodes[pd], 'Identifier').text = name
        E.SubElement(E.SubElement(t.nodes[pd], 'ParameterType'), 'Type', Value='anynumber')
        key = t.put('Param')
        t.ref(t.nodes[key], 'ParameterDef', pd)
        E.SubElement(t.nodes[key], 'Value').text = value
        E.SubElement(t.nodes[key], 'ValueType', Type=value_type)
        args.append(key)
    call = t.call(definition)
    for index in order:
        t.ref(t.nodes[call], 'Parameter', args[index])
    return t, definition, call, args


@pytest.mark.parametrize('values', [('1', '1', '9'), ('9', '1', '9'), ('0', '1', '9'), ('10', '1', '9'), ('-4', '-9', '-1'), ('5', '9', '1')])
def test_official_inclusive_range_and_formal_slot_order(values):
    t, definition, call, args = fixture(values)
    text = t.generator.call(t.doc, call, t.nodes[call], False)
    value, lower, upper = values
    assert text == '((' + value + ' >= ' + lower + ') && (' + value + ' <= ' + upper + '))'
    # Evaluate only numeric emitted operators to check both endpoints and reversed ranges.
    assert eval(text.replace('&&', 'and'), {'__builtins__': {}}, {}) == (int(lower) <= int(value) <= int(upper))


def test_fixed_point_operands_keep_fractional_bounds():
    t, definition, call, args = fixture(('1.25', '-0.5', '1.25'), value_type='fixed')
    assert t.generator.call(t.doc, call, t.nodes[call], False) == '((1.25 >= -0.5) && (1.25 <= 1.25))'


def test_official_optional_defaults_are_metadata_with_explicit_arguments():
    t, definition, call, args = fixture()
    for ident, default in [('89A1388B', '2704B907'), ('0C271B21', '16506488')]:
        t.ref(t.nodes['Ntve', 'ParamDef', ident], 'Default', ('Ntve', 'Param', default))
    assert t.generator.call(t.doc, call, t.nodes[call], False) == '((7 >= 1) && (7 <= 9))'


@pytest.mark.parametrize('slot', ['6342B1C3', '89A1388B', '0C271B21'])
def test_unverified_default_metadata_is_rejected(slot):
    t, definition, call, args = fixture()
    t.ref(t.nodes['Ntve', 'ParamDef', slot], 'Default', ('Ntve', 'Param', 'DEADBEEF'))
    with pytest.raises(SC2Error): t.generator.call(t.doc, call, t.nodes[call], False)


def test_variable_value_is_preserved_on_both_short_circuit_operands():
    t, definition, call, args = fixture()
    variable = t.put('Variable')
    E.SubElement(t.nodes[variable], 'Identifier').text = 'RangeValue'
    E.SubElement(E.SubElement(t.nodes[variable], 'VariableType'), 'Type', Value='int')
    for tag in ['Value', 'ValueType']: t.nodes[args[0]].remove(t.nodes[args[0]].find(tag))
    t.ref(t.nodes[args[0]], 'Variable', variable)
    assert t.generator.call(t.doc, call, t.nodes[call], False) == '((gv_RangeValue >= 1) && (gv_RangeValue <= 9))'


@pytest.mark.parametrize('corruption', ['identifier', 'template', 'return', 'parameter_type', 'parameter_identifier', 'label', 'extra_field'])
def test_definition_drift_is_rejected(corruption):
    t, definition, call, args = fixture()
    node = t.nodes[definition]
    if corruption == 'identifier': node.find('Identifier').text = 'OtherBounds'
    elif corruption == 'template': node.find('ScriptCode').text = '((#PARAM(value) > #PARAM(min)) && (#PARAM(value) <= #PARAM(max)))'
    elif corruption == 'return': node.find('ReturnType/Type').set('Value', 'int')
    elif corruption == 'parameter_type': t.nodes['Ntve', 'ParamDef', SLOTS[0][0]].find('ParameterType/Type').set('Value', 'string')
    elif corruption == 'parameter_identifier': t.nodes['Ntve', 'ParamDef', SLOTS[0][0]].find('Identifier').text = 'unverified'
    elif corruption == 'label': node.find('Label').set('Id', 'UNKNOWN')
    else: E.SubElement(node, 'Internal')
    with pytest.raises(SC2Error): t.generator.call(t.doc, call, t.nodes[call], False)


def test_statement_context_is_rejected():
    t, definition, call, args = fixture()
    with pytest.raises(SC2Error): t.generator.call(t.doc, call, t.nodes[call], True)


@pytest.mark.parametrize('change', ['library', 'id'])
def test_same_name_does_not_admit_an_unverified_definition(change):
    t, definition, call, args = fixture()
    foreign = ('Other' if change == 'library' else 'Ntve', 'FunctionDef', definition[2] if change == 'library' else 'DEADBEEF')
    t.nodes[foreign] = t.nodes.pop(definition)
    q = t.nodes[call].find('FunctionDef')
    q.set('Library', foreign[0]); q.set('Id', foreign[2])
    with pytest.raises(SC2Error): t.generator.call(t.doc, call, t.nodes[call], False)
