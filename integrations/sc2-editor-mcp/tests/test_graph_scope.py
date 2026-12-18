"""Offline Actor replay boundaries and scene inputs."""
import xml.etree.ElementTree as ET

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_events import Machine, rules
from sc2_mcp.graph_render import validate_activation


def actor(name, *events):
    node = ET.Element('CActorModel', id=name)
    for terms, send, target in events:
        ET.SubElement(node, 'On', Terms=terms, Send=send, Target=target)
    return node


def scene(*events):
    peer = actor('Peer', ('Signal.*.Check', 'RefSetFromMsg ::actor.Source ::Sender', ''))
    ET.SubElement(peer, 'Aliases', value='_Unit')
    return Machine({'A': actor('A', *events), 'Peer': peer}, 'A')


def test_partial_slot_merge_preserves_removed_position():
    base = actor('A', ('First', 'Destroy', ''), ('Second', 'Create', '_Unit'))
    patch = actor('A')
    ET.SubElement(patch, 'On', index='0', removed='1')
    ET.SubElement(patch, 'On', index='1', Terms='Changed')
    ET.SubElement(patch, 'On', Terms='Third', Send='Destroy')
    records = rules([base, patch])
    assert [r.get('Terms') for r in records] == ['Changed', 'Third']
    assert records[0].get('Send') == 'Create'
    assert records[0].get('Target') == '_Unit'


def test_live_alias_and_sender_are_distinct_from_catalog():
    m = scene(('ActorCreation', 'Signal Check', '_Unit'))
    assert m.target('0', 'Peer') is None
    m.attach({'instances': {'receiver': 'Peer'}})
    result = m.run([{'event': 'ActorCreation'}], 0)
    assert result['instances']['1']['refs']['::actor.Source'] == '0'
    assert not result['external']


def test_ambiguous_alias_exists_but_cannot_be_sent_to_without_binding():
    m = scene(('ActorCreation; ScopeContains _Unit', 'Destroy', '_Unit'))
    m.attach({'instances': {'one': 'Peer', 'two': 'Peer'}})
    result = m.run([{'event': 'ActorCreation'}], 0)
    assert result['external'][0]['reason'] == 'unresolved_target_or_action'
    assert all(v['alive'] for v in result['instances'].values())


def test_explicit_binding_dies_and_reference_is_cleared():
    m = scene(('ActorCreation', 'RefSet ::scope.Live ::Supporter', ''),
              ('Stop', 'Destroy', '::scope.Live'))
    m.attach({'instances': {'one': 'Peer', 'two': 'Peer'}, 'bindings': {'::Supporter': 'one'}})
    m.run([{'event': 'ActorCreation'}, {'event': 'Stop', 'ms': 1}], 2)
    assert m.target('0', '::scope.Live') is None
    assert m.target('0', '::Supporter') is None
    assert m.target('0', '_Unit') == '2'


def test_request_needs_context_and_copies_complete_transform():
    events = [('ActorCreation', 'RefSetFromRequest ::actor.Site Gun Target Find Anchor', ''),
              ('ActorCreation; RefExists ::actor.Site', 'SetBearingsFrom ::actor.Site', '')]
    m = scene(*events)
    result = m.run([{'event': 'ActorCreation', 'facts': {'RefExists ::actor.Site': True}}], 0)
    assert result['external'][0]['reason'] == 'missing_reference'
    assert 'position' not in result['state']
    m = scene(*events)
    m.attach({'instances': {'site': 'Peer'}, 'requests': {'Anchor': 'site'},
              'initial': {'site': {'position': [1, 2, 3], 'rotation': [4, 5, 6]}}})
    result = m.run([{'event': 'ActorCreation'}], 0)
    assert result['state']['position'] == [1, 2, 3]
    assert result['state']['rotation'] == [4, 5, 6]


def test_predicate_inputs_and_unknown_negation():
    m = scene(('Hit; At Target; PassChance 25; WeaponTargetDistance LE 1; !ValidateUnit Air',
               'StatusIncrement hits', ''), ('Hit; !Unknown', 'Destroy', ''))
    event = dict(event='Hit', At='Target', WeaponTargetDistance=1, roll=24, ValidateUnit={'Air': False})
    result = m.run([{'event': 'ActorCreation'}, event, dict(event, roll=25),
                    dict(event, ValidateUnit={}), dict(event, At='Caster')], 1)
    assert result['state']['status'] == {'hits': 1}
    assert result['state']['alive']
    assert result['external'][0]['reason'] == 'requires_fact'


def test_query_response_creates_follow_up_and_persistent_state():
    m = scene(('ActorCreation', 'QueryRadius 1.0 Response', ''),
              ('ActorCreation', 'QueryPersistent In Out AgainstRadiusGame', ''),
              ('Response', 'AnimBlendTimeApply', ''))
    result = m.run([dict(event='ActorCreation', query_results={'1.0 Response': ['Response']})], 1)
    assert result['state']['properties']['AnimBlendTimeApply']
    assert len(result['engine_commands']) == 3
    assert not result['external']


@pytest.mark.parametrize('mode', [[], 'actor', [{'ms': -1, 'active': False}],
                                  [{'ms': 0, 'active': 1}], [{'ms': 2, 'active': True}] * 2])
def test_invalid_activation(mode):
    with pytest.raises(SC2Error):
        validate_activation(mode)


def test_activation_sources():
    validate_activation('actor', {'class': 'CActorBeamSimple', 'alive': True})
    validate_activation([{'ms': 0, 'active': False}, {'ms': 5, 'active': True}])


def test_unit_fields_and_explicit_validator_results():
    m = scene(('Check; ValidateUnit High', 'StatusIncrement raised', ''),
              ('Check; !ValidateUnit High', 'StatusIncrement low', ''))
    m.validators = {'High': ('Height', 'GE', 1)}
    m.run([dict(event='Check', unit_fields={'Height': 1}),
           dict(event='Check', unit_fields={'Height': 0}),
           dict(event='Check', unit_fields={'Height': 1}, ValidateUnit={'High': False}),
           dict(event='Check')], 0)
    assert m.actors['0']['status'] == {'raised': 1, 'low': 2}
    assert len(m.external) == 2


def test_queued_create_cannot_fabricate_a_definition():
    m = scene(('ActorCreation', 'Create Missing', ''))
    result = m.run([dict(event='ActorCreation')], 1)
    assert len(m.actors) == 1
    assert result['engine_commands'][0]['pending'] == 'missing_definition'
    assert not result['trace'][0]['messages'][0]['applied']


def test_attachment_slot_and_tint():
    m = scene(('ActorCreation', 'Attach ::Supporter Center', ''),
              ('ActorCreation', 'TextureSelectByMatch main.normal main', ''),
              ('ActorCreation', 'SetLocalTintColor 0,0,255', ''))
    m.attach({'instances': {'host': 'Peer'}, 'bindings': {'::Supporter': 'host'}})
    state = m.run([dict(event='ActorCreation')], 0)['state']
    assert state['properties']['attachment'] == dict(host='1', site=['Center'])
    assert state['properties']['texture_selections']['main.normal']['arguments'] == ['main']
    assert state['tint'] == [0, 0, 1]
