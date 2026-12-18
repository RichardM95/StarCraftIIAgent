import xml.etree.ElementTree as ET
import pytest
from test_graph_inference import actor, machine, rule
from sc2_mcp.errors import SC2Error


def test_subject_disambiguates_live_units_and_signal_has_cause():
    root = actor('Debuff')
    units = [actor(n, 'CActorUnit', unitName=n) for n in ('A','B')]
    for u in units:
        ET.SubElement(u,'Aliases',value='_Unit')
    rule(root,'ActorCreation','Signal Hit','_Unit')
    m = machine(root,*units,scope={'instances':{'a':'A','b':'B'}},replay_chain=True)
    m.world.catalog.folders=[]
    m.world.catalog.unit=lambda n: {}
    result = m.run([dict(event='ActorCreation',subject='b')],1)
    assert not result['external']
    first, second = result['trace']
    assert second['actor']==m.labels['b'] and second['cause']==first['event_id']


def test_replay_preserves_ambiguity():
    root = actor('Debuff')
    unit = actor('A','CActorUnit',unitName='A')
    ET.SubElement(unit,'Aliases',value='_Unit')
    rule(root,'ActorCreation','Signal Hit','_Unit')
    m = machine(root,unit,scope={'instances':{'a':'A','b':'A'}},replay_chain=True)
    m.world.catalog.folders=[]
    assert m.run([dict(event='ActorCreation')],0)['external']


def test_behavior_and_race_guard_follow_events():
    root = actor('Hive','CActorUnit',unitName='Hive')
    rule(root,'Behavior.B; ValidateUnit Buff; ValidateUnit IsZerg','StatusIncrement Hit')
    m = machine(root,replay_chain=True)
    catalog = m.world.catalog
    catalog.unit = lambda n: {}
    catalog.units['Hive']=ET.fromstring('<CUnit><Race value="Zerg"/></CUnit>')
    catalog.conditions['IsZerg']=ET.fromstring('<CValidatorUnitCompareField><Field value="Race"/><Value value="Zerg"/></CValidatorUnitCompareField>')
    catalog.conditions['Buff']=ET.fromstring('<CValidatorUnitCompareBehaviorCount><Behavior value="B"/><Value value="1"/></CValidatorUnitCompareBehaviorCount>')
    res = m.run([dict(event='ActorCreation'), dict(event='Behavior.B.On'),dict(event='Behavior.B.Off')],0)
    assert res['state']['status']['Hit']==1 and not res['external']


def test_runtime_sound_must_match_declared_slot_and_known_link():
    host = actor('Host')
    sound = actor('Voice','CActorSound')
    ET.SubElement(host,'PhysicsImpactDefault',ActorSound='Voice')
    m = machine(host,sound,replay_chain=True)
    event=dict(event='SoundPayload',sound_slot='PhysicsImpactDefault',sound_link='Hit')
    result=m.run([dict(event='ActorCreation'),event,dict(event,sound_slot='Bad')],0)
    assert result['external'][0]['reason']=='invalid_sound_payload'
    cue,=result['world']['audio']
    assert cue['assets']==['Hit.wav'] and cue['binding']['owner']['origin']=='event'
    with pytest.raises(SC2Error):
        m.run([dict(event='SoundPayload')],0)


def test_implicit_ref_resets_explicit_host():
    host = actor('Host')
    rule(host,'ActorCreation','RefSet ::Host Implicit')
    m = machine(host,replay_chain=True)
    m.actors['0']['refs']['::Host']='0'
    assert not m.run([dict(event='ActorCreation')],0)['external']
    assert '::Host' not in m.actors['0']['refs']
