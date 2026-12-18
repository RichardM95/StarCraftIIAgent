"""Inspect inference provenance and scene boundaries without external files."""
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_events import Machine
from sc2_mcp.graph_world import World


def actor(name, tag='CActorModel', **attributes):
    return ET.Element(tag, id=name, **attributes)


def rule(node, terms, send, target=''):
    ET.SubElement(node, 'On', Terms=terms, Send=send, Target=target)


def machine(root, *nodes, scope=None, **options):
    defs = {node.get('id'): node for node in (root, *nodes)}
    m = Machine(defs, root.get('id'))
    m.attach(scope or {})
    sounds = {'Hit': True, 'Raptor_Jump': True}
    catalog = SimpleNamespace(validators={}, references={}, units={}, ref_units=set(),
                              conditions={}, sounds=sounds, ref_sounds=set(),
                              assets=lambda name: [name + '.wav'] if name in sounds else [])
    World(m, catalog, options)
    return m


def test_inference_only_when_requested_and_preserves_existing_scope():
    root = actor('A')
    peer = actor('Barrel')
    rule(root, 'ActorCreation', 'RefSetFromRequest ::actor.Launch Barrel Target Find Socket')
    rule(root, 'ActorCreation; RefExists ::actor.Launch', 'SetBearingsFrom ::actor.Launch')
    event = [dict(event='ActorCreation')]
    strict = machine(root, peer).run(event, 0)
    assert strict['external'][0]['reason'] == 'missing_reference'
    auto = machine(root, peer, infer_scene=True).run(event, 0)
    assert auto['instances']['1']['inferred']
    assert auto['state']['rotation'] == [0, 0, 0]
    scope = dict(instances={'existing': 'Barrel'}, roles={'Target': 'existing'},
                 initial={'existing': dict(position=[1, 2, 3], rotation=[4, 5, 6])})
    bound = machine(root, peer, scope=scope, infer_scene=True).run(event, 0)
    assert len(bound['instances']) == 2
    assert bound['state']['rotation'] == [4, 5, 6]


def test_reference_handoff_across_action_and_launch_actor():
    root = actor('Impact')
    action = actor('Action', 'CActorAction')
    ET.SubElement(action, 'ImpactSite', value='Impact')
    ET.SubElement(action, 'LaunchSite', value='ArmLaunchSite')
    arm = actor('Arm')
    ET.SubElement(arm, 'Aliases', value='_Arm')
    rule(root, 'ActorCreation', 'Signal Made', '::Creator')
    rule(action, 'Signal.*.Made', 'RefSetFromMsg ::actor.Site ::Sender')
    rule(action, 'Signal.*.Made', 'RefSet ::actor.Site ::actor.Site', '_Arm')
    rule(action, 'Signal.*.Made', 'Signal Linked', '_Arm')
    rule(arm, 'Signal.*.Linked', 'Signal Ack', '::actor.Site')
    rule(root, 'Signal.*.Ack', 'RefSetFromMsg ::actor.Arm ::Sender')
    rule(root, 'ActorDestruction', 'Destroy', '::actor.Arm')
    result = machine(root, action, arm, infer_scene=True).run(
        [dict(event='ActorCreation'), dict(event='ActorDestruction', ms=5)], 10)
    assert not result['external']
    assert not result['instances']['2']['alive']
    assert 'Signal.*.Ack' in [e['event'] for e in result['trace']]


def test_nuclear_response_never_targets_an_unrelated_tree():
    root = actor('Query')
    rule(root, 'ActorCreation', 'QueryRadius 5 Response')
    response = actor('Response', 'CActorQueryResponse')
    ET.SubElement(response, 'Subject', Filters='Doodad', Terms='ScopeContains _Nukeable')
    ET.SubElement(response, 'OnResponse', Target='_Burnable', Send='DoodadPreserve')
    tower = actor('Tower', 'CActorDoodad')
    tree = actor('Tree', 'CActorDoodad')
    ET.SubElement(tower, 'Aliases', value='_Nukeable')
    ET.SubElement(tree, 'Aliases', value='_Burnable')
    positions = {name: dict(position=[0, 0, 0]) for name in ('self', 'tower', 'tree')}
    scope = dict(instances={'tower': 'Tower', 'tree': 'Tree'}, initial=positions)
    first = machine(root, response, tower, tree, scope=scope, spatial=True)
    first.run([dict(event='ActorCreation')], 0)
    assert first.external[0]['reason'] == 'missing_response_target'
    assert not first.actors['2']['properties']
    positions['tree']['parent'] = 'tower'
    second = machine(root, response, tower, tree, scope=scope, spatial=True)
    second.run([dict(event='ActorCreation')], 0)
    assert second.actors['2']['properties']['preserved']
    assert not second.external


def test_no_silent_sound_substitution():
    root = actor('Raptor_JumpW', 'CActorSound')
    events = [dict(event='ActorCreation')]
    strict = machine(root).run(events, 0)['world']['audio'][0]
    assert strict['source'] == 'unresolved'
    assert strict['evidence']['reason'] == 'implicit_id_missing'
    demo = machine(root, audition=True).run(events, 0)['world']['audio'][0]
    assert demo['requested'] == 'Raptor_JumpW'
    assert demo['source'] == 'audition'
    assert demo['sound'] == 'Raptor_Jump'
    with pytest.raises(SC2Error):
        machine(root, sound_bindings={'Raptor_JumpW': 'NoSuchSound'})


def test_action_passes_payload_to_template():
    root = actor('Attack', 'CActorAction')
    ET.SubElement(root, 'ImpactMap', index='None', Sound='Hit')
    ET.SubElement(root, 'ImpactSound', value='Template')
    rule(root, 'HitEvent', 'ActionImpact')
    m = machine(root, actor('Template', 'CActorSound'), infer_scene=True)
    result = m.run([dict(event='ActorCreation'), dict(event='HitEvent', ms=20)], 50)
    cue, = result['world']['audio']
    assert cue['sound'] == 'Hit' and cue['start_ms'] == 20
    assert cue['evidence']['owner'] == 'Attack'


def test_timed_roll_is_repeatable_and_explicit_inputs_win():
    root = actor('A')
    rule(root, 'ActorCreation', 'TimerSet 0.01 Later')
    rule(root, 'TimerExpired; PassChance 50', 'StatusSet Hit 1')
    def run():
        return machine(root, infer_scene=True, seed=23).run([dict(event='ActorCreation')], 20)
    assert run()['world']['inference'] == run()['world']['inference']
    assert run()['world']['inference'][-1]['reason'] == 'seeded roll'
    r = machine(root, infer_scene=True).run([dict(event='TimerExpired', roll=75)], 0)
    assert not r['state']['status']
