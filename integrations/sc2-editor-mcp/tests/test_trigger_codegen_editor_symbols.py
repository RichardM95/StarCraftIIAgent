"""Focused regression for Generator.symbol against Editor B98370 declarations.

Only the symbol method is exercised: Generator is built with __new__ and handed a minimal Document
stand-in (elements plus a name() that reproduces sc2_triggers.Document.name), so no bindings, mapping,
compilation or other methods run here.
"""
from __future__ import annotations
import json
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from sc2_mcp.trigger_codegen import Generator

FIXTURE = Path(__file__).parent / 'fixtures' / 'trigger-pipeline' / 'editor-symbols-98370.json'


def _load():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


CASES = _load()['cases']


class _Document:
    """Minimal stand-in: same elements mapping and name() contract as sc2_triggers.Document.

    The real Document resolves non-Identifier names from its namespaced storage; tests supply the
    observed display name directly so the assertion stays on Generator.symbol alone.
    """

    def __init__(self, elements, names):
        self.elements = elements
        self.names = names
        self.path = 'Triggers'
        self.component = 'Fixture'

    def name(self, key):
        e = self.elements[key]
        return e.findtext('Identifier') or self.names.get(key, key[2])


def _generator(specs):
    """specs: list of (key, identifier_or_None, display_name) -> (Generator, Document)."""
    elements = {}
    names = {}
    for key, ident, display in specs:
        node = ET.Element(key[1])
        if ident is not None:
            ET.SubElement(node, 'Identifier').text = ident
        elements[key] = node
        if display is not None:
            names[key] = display
    generator = Generator.__new__(Generator)
    return generator, _Document(elements, names)


def _symbol(specs, key):
    generator, document = _generator(specs)
    return generator.symbol(document, key)


def _specs_for_case(case):
    fn = case['parent_function']
    specs = [(tuple(case['node']), case['Identifier'], case['display_name'])]
    if fn is not None:
        specs.append((tuple(fn), None, None))
    return specs


@pytest.mark.parametrize('case', CASES, ids=['-'.join(c['node']) for c in CASES])
def test_native_editor_symbol_matches_saved_declaration(case):
    generator, document = _generator(_specs_for_case(case))
    assert generator.symbol(document, tuple(case['node'])) == case['candidate_native_symbol']


def test_fixture_carries_twenty_native_cases():
    assert len(CASES) == 20
    assert all(c['candidate_native_symbol'] for c in CASES)


@pytest.mark.parametrize('kind,prefix', [('Variable', 'gv_'), ('ParamDef', 'lp_'),
                                         ('FunctionDef', 'gf_'), ('Trigger', 'gt_')])
def test_explicit_ascii_identifier_is_preserved_verbatim(kind, prefix):
    key = ('A431EF10', kind, 'DEADBEEF')
    expected = ('' if kind == 'ParamDef' else 'libA431EF10_') + prefix + 'ExactName42'
    # Explicit identifiers keep their casing and are never re-derived from the display name.
    assert _symbol([(key, 'ExactName42', '完全不同显示名称')], key) == expected


def test_explicit_identifier_filters_punctuation_and_keeps_leading_N_rule():
    key = ('A431EF10', 'Variable', 'DEADBEEF')
    assert _symbol([(key, '1 bad name!', 'ignored')], key) == 'libA431EF10_gv_N1badname'


@pytest.mark.parametrize('kind,expected', [('Variable', 'libA431EF10_gv_N036C9E58'),
                                           ('ParamDef', 'lp_N036C9E58')])
def test_missing_identifier_and_no_display_name_falls_back_to_key_tail(kind, expected):
    key = ('A431EF10', kind, '036C9E58')
    # Old behaviour: the raw key tail, with the leading digit guarded by N and no case change.
    assert _symbol([(key, None, None)], key) == expected


@pytest.mark.parametrize('kind,expected', [('Variable', 'libA431EF10_gv_CC551B9F'),
                                           ('ParamDef', 'lp_CC551B9F')])
def test_alpha_leading_key_tail_fallback_is_not_lowercased(kind, expected):
    # Document.name returns key[2] when nothing is stored; that is the missing-name case, so the
    # initial character must not be case-folded the way a real display name is.
    key = ('A431EF10', kind, 'CC551B9F')
    assert _symbol([(key, None, None)], key) == expected
    # Same answer whether the absence surfaces as None or as the key tail itself.
    assert _symbol([(key, None, 'CC551B9F')], key) == expected


def test_numeric_fallback_keeps_functiondef_prefix():
    key = ('A4E10CBB', 'FunctionDef', '01C894CC')
    assert _symbol([(key, None, None)], key) == 'libA4E10CBB_gf_N01C894CC'


@pytest.mark.parametrize('kind,expected', [('Variable', 'libA431EF10_gv_N'),
                                           ('ParamDef', 'lp_N'),
                                           ('FunctionDef', 'libA431EF10_gf_N')])
def test_punctuation_only_display_name_keeps_old_empty_N_behavior(kind, expected):
    # A display name with nothing nameable must not fall back to the raw key: the old shell is the
    # guard turning an empty name into N.
    key = ('A431EF10', kind, 'CC551B9F')
    assert _symbol([(key, None, ' !!! ')], key) == expected


def test_empty_identifier_falls_through_to_fallback():
    # An empty Identifier is absent as far as the symbol is concerned.
    key = ('A431EF10', 'Variable', '1E6BCB6A')
    assert _symbol([(key, '', '创建点')], key) == 'libA431EF10_gv_e5889BE5BBBAE782B9'


def test_two_distinct_chinese_names_do_not_collapse():
    first = ('A431EF10', 'Variable', '6EB3BB0F')
    second = ('A431EF10', 'Variable', '86C17EA6')   # 杀戮小队运输单位组
    specs = [(first, None, '当前精英单位补给量'), (second, None, '杀戮小队运输单位组')]
    a = _symbol(specs, first)
    b = _symbol(specs, second)
    assert a != b
    # Neither may degrade to the old empty-name shell.
    assert a != 'libA431EF10_gv_'
    assert b != 'libA431EF10_gv_'


def test_chinese_display_name_encodes_utf8_hex_uppercase():
    key = ('A431EF10', 'Variable', '1E6BCB6A')
    assert _symbol([(key, None, '创建点')], key) == 'libA431EF10_gv_e5889BE5BBBAE782B9'


def test_variable_display_fallback_lowercases_initial_character():
    key = ('A4E10CBB', 'Variable', 'EBC9949A')
    assert _symbol([(key, None, 'CM_Stukov_InfestedStructure')], key) == \
        'libA4E10CBB_gv_cM_Stukov_InfestedStructure'


def test_functiondef_display_fallback_keeps_initial_character():
    key = ('A431EF10', 'FunctionDef', '88FFE63F')
    assert _symbol([(key, None, 'Load Bank')], key) == 'libA431EF10_gf_LoadBank'


def test_paramdef_display_fallback_lowercases_and_drops_library_prefix():
    key = ('A4E10CBB', 'ParamDef', '51723A42')
    assert _symbol([(key, None, 'Percent')], key) == 'lp_percent'


def test_display_names_count_as_fallback_not_identifier():
    key = ('A431EF10', 'ParamDef', 'CC551B9F')
    # 'Talent' and 'talent' are different display labels that the Editor maps to one native symbol;
    # lower-casing the initial character is what makes them agree.
    assert _symbol([(key, None, 'Talent')], key) == 'lp_talent'
    assert _symbol([(key, None, 'talent')], key) == 'lp_talent'
