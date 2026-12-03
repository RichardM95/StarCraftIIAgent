"""B98370 Swarm portrait options retain legacy bool values in GUI XML."""
from types import SimpleNamespace
from xml.etree import ElementTree as E

import pytest

from sc2_mcp.errors import SC2Error
from test_trigger_codegen_stop_looping import Tree

MEMBERS = [('80F671C7', 'true', 'LeavePortraitVisibleAfter'),
           ('9529DDF9', 'false', 'HidePortraitAfter'),
           ('F07838AA', None, 'DontShowPortrait')]
PREFIX = 'libSwaC_ge_CampaignTransmissionPortraitOptioins_'


def fixture():
    t = Tree()
    t.doc.standard = 'SwaC'
    t.doc.sha256 = 'fixture'
    group = E.fromstring('<Element Type="Preset" Id="2EAA9E83"><PresetInteger/><BaseType Value="int"/></Element>')
    t.nodes[('SwaC', 'Preset', '2EAA9E83')] = group
    for ident, old, name in MEMBERS:
        E.SubElement(group, 'Item', Type='PresetValue', Library='SwaC', Id=ident)
        member = E.Element('Element', Type='PresetValue', Id=ident)
        if old is not None:
            E.SubElement(member, 'Value').text = old
        t.nodes[('SwaC', 'PresetValue', ident)] = member
    header = '\n'.join(f'const int {PREFIX}{name} = {i};' for i, (_, _, name) in enumerate(MEMBERS))
    t.generator.bindings = SimpleNamespace(active=['header.galaxy'], files={'header.galaxy': header}, used=[])
    return t, group


def value(t, index):
    key = t.put('Param')
    t.ref(t.nodes[key], 'Preset', ('SwaC', 'PresetValue', MEMBERS[index][0]))
    return t.generator.expr(t.doc, key, t.nodes[key])


@pytest.mark.parametrize('index', [0, 1, 2])
def test_legacy_values_bind_the_active_integer_constants(index):
    t, _ = fixture()
    assert value(t, index) == PREFIX + MEMBERS[index][2]
    assert t.generator.bindings.used[-1]['kind'] == 'legacy integer preset'


@pytest.mark.parametrize('mutation', ['missing_header', 'wrong_ordinal', 'duplicate_header', 'wrong_source', 'reordered', 'changed_member'])
def test_legacy_mapping_rejects_missing_or_changed_evidence(mutation):
    t, group = fixture()
    files = t.generator.bindings.files
    if mutation == 'missing_header':
        t.generator.bindings.active = []
    elif mutation == 'wrong_ordinal':
        files['header.galaxy'] = files['header.galaxy'].replace(' = 1;', ' = 0;')
    elif mutation == 'duplicate_header':
        files['other.galaxy'] = files['header.galaxy']
        t.generator.bindings.active.append('other.galaxy')
    elif mutation == 'wrong_source':
        t.doc.standard = None
    elif mutation == 'reordered':
        ref = group.findall('Item')[0]
        group.remove(ref)
        group.append(ref)
    else:
        t.nodes[('SwaC', 'PresetValue', '9529DDF9')].find('Value').text = 'true'
    with pytest.raises(SC2Error):
        value(t, 1)
