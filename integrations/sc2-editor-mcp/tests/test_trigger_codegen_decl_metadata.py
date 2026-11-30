"""GUI catalog selectors and declaration comments preserve runtime types/code."""
from types import SimpleNamespace
from xml.etree import ElementTree as E

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_bindings import Bindings
from test_trigger_codegen_stop_looping import Tree


def effect_parameter():
    t = Tree()
    t.generator.bindings = Bindings(SimpleNamespace(documents=[]), {}, [])
    key = t.put('ParamDef')
    typ = E.SubElement(t.nodes[key], 'ParameterType')
    E.SubElement(typ, 'Type', Value='gamelink')
    E.SubElement(typ, 'GameType', Value='Effect')
    E.SubElement(typ, 'EntryType', Value='CEffectDamage')
    return t, key, typ


def test_verified_damage_effect_selector_keeps_galaxy_string_type():
    t, key, typ = effect_parameter()
    original = E.tostring(t.nodes[key])
    assert t.generator.typ(t.nodes[key], t.doc, key, 'ParameterType') == 'string'
    assert E.tostring(t.nodes[key]) == original


@pytest.mark.parametrize('corruption', ['type', 'family', 'entry', 'missing_family', 'duplicate', 'attributes', 'children'])
def test_entry_type_metadata_drift_still_rejected(corruption):
    t, key, typ = effect_parameter()
    if corruption == 'type': typ.find('Type').set('Value', 'int')
    elif corruption == 'family': typ.find('GameType').set('Value', 'Unit')
    elif corruption == 'entry': typ.find('EntryType').set('Value', 'CUnit')
    elif corruption == 'missing_family': typ.remove(typ.find('GameType'))
    elif corruption == 'duplicate': E.SubElement(typ, 'EntryType', Value='CEffectDamage')
    elif corruption == 'attributes': typ.find('EntryType').set('Unknown', '1')
    else: E.SubElement(typ.find('EntryType'), 'Unknown')
    with pytest.raises(SC2Error): t.generator.typ(t.nodes[key], t.doc, key, 'ParameterType')


def test_variable_list_comments_are_not_local_declarations():
    t = Tree()
    fn = t.put('FunctionDef')
    comment = t.put('Comment')
    E.SubElement(t.nodes[comment], 'Comment').text = 'Visual Stuff'
    t.ref(t.nodes[fn], 'Variable', comment)
    original = E.tostring(t.nodes[fn])
    assert t.generator.body(t.doc, fn, t.nodes[fn]) == ''
    assert t.generator.body_decl_lens[(str(t.doc.path), fn)] == 0
    assert E.tostring(t.nodes[fn]) == original


def test_declaration_comment_preserves_next_real_action():
    t = Tree()
    fn = t.put('FunctionDef')
    comment = t.put('Comment')
    E.SubElement(t.nodes[comment], 'Comment').text = 'Base Damage'
    t.ref(t.nodes[fn], 'Variable', comment)
    definition = t.definition('Marker')
    E.SubElement(t.nodes[definition], 'FlagCustomScript')
    call = t.call(definition)
    E.SubElement(t.nodes[call], 'ScriptCode').text = 'Marker();'
    t.ref(t.nodes[fn], 'FunctionCall', call)
    assert t.generator.body(t.doc, fn, t.nodes[fn]).strip() == 'Marker();'


def test_other_node_kinds_in_variable_list_are_not_ignored():
    t = Tree()
    fn = t.put('FunctionDef')
    label = t.put('Label')
    t.ref(t.nodes[fn], 'Variable', label)
    with pytest.raises(SC2Error): t.generator.body(t.doc, fn, t.nodes[fn])
