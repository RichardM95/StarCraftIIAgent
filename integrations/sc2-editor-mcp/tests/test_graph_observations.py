"""Regression cases for strict scene replay and catalog provenance."""
import xml.etree.ElementTree as ET

import pytest
from test_graph_inference import machine, actor, rule
from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_scene_links import SceneLinks


def test_observed_weapon_needs_both_positions_and_respects_target_changes():
    root=actor('W')
    rule(root,'WeaponStart; WeaponTargetDistance LE 5; WeaponTargetElevation GE 30','StatusIncrement InRange')
    m=machine(root,actor('Enemy'),observed_only=True,scope={'instances':{'a':'Enemy','b':'Enemy'}})
    r=m.run([dict(event='ActorCreation'),dict(event='WeaponStart',observation={
        'targets':{'self':'a'},'positions':{'a':[3,4,5],'b':[10,0,0]}}),
        dict(event='WeaponStart',ms=1,position=[0,0,0]),
        dict(event='WeaponStart',ms=2,observation={'targets':{'self':'b'}})],2)
    assert r['state']['status']['InRange']==1
    assert [v['ms'] for v in r['external']]==[0]
    assert not any(v.get('reason')=='preview default' for v in r['world']['inference'])


def test_observed_instance_and_validator_use_same_subject():
    root=actor('Tinter')
    soldier=actor('Soldier','CActorUnit',unitName='Marine')
    ET.SubElement(soldier,'Aliases',value='_Unit')
    rule(root,'ActorCreation; ValidateUnit MarineOnly','SetOpacity 0.5','_Unit')
    m=machine(root,soldier,observed_only=True,scope={'instances':{'a':'Soldier','b':'Soldier'}})
    m.world.catalog.conditions['MarineOnly']=ET.fromstring('<CValidatorUnitType><Value value="Marine"/></CValidatorUnitType>')
    r=m.run([dict(event='ActorCreation',subject='b')],0)
    assert not r['external']
    assert m.actors['1']['opacity']==1 and m.actors['2']['opacity']==.5


def test_observed_morph_uses_inherited_actor_key_and_graphics_setting():
    root=actor('Morph')
    rule(root,'AbilMorph.*.Start; AbilKey Specific; FlyerHelper Selected','StatusIncrement Matched')
    m=machine(root,observed_only=True)
    links=m.world.catalog.links=SceneLinks(m.world.catalog,m.defs)
    links.ability_parents['ExampleRootUp']='Parent'
    links.actor_keys['Parent']='Specific'
    r=m.run([dict(event='AbilMorph.ExampleRootUp.Start',observation={'flyer_helper':'Selected'}),
             dict(event='AbilMorph.ExampleRootUp.Start',AbilKey='Override')],0)
    assert r['state']['status']['Matched']==1
    links.ability_parents['A']='B'
    links.ability_parents['B']='A'
    assert links.actor_key('A')[0] is None
    links.ability_classes['Original']='CAbilMorph'
    links.default_keys['CAbilMorph']='##id##'
    assert links.actor_key('Original')==('Original',['Original','CAbilMorph'])


@pytest.mark.parametrize('sound,playable',[('Hit',True),('OtherActor',False)])
def test_terrain_slot_uses_declared_sound_not_actor_of_same_name(sound,playable):
    root=actor('Attack','CActorAction')
    player=actor('Player','CActorSound')
    ET.SubElement(root,'DamageTerrainSquibSound',value='Player')
    ET.SubElement(player,'Sound',value=sound)
    m=machine(root,player,actor('OtherActor','CActorSound'),observed_only=True)
    r=m.run([dict(event='ActorCreation'),dict(event='SoundPayload',sound_slot='DamageTerrainSquibSound')],0)
    if playable:
        assert r['world']['audio'][0]['binding']['owner']['origin']=='actor_field'
        assert not r['external']
    else:
        assert not r['world']['audio']
        missing,=r['world']['dependencies']
        assert missing['id']==sound and missing['status']=='missing_definition'
        assert r['external'][0]['detail']['declared'][0]['sound']==sound


def test_observed_missing_definitions_have_source_keys():
    root=actor('Caster')
    rule(root,'ActorCreation; ValidateUnit Unknown','Hide')
    rule(root,'ActorCreation','Create Missing')
    m=machine(root,observed_only=True)
    result=m.run([dict(event='ActorCreation')],0)
    assert {(v['kind'],v['id']) for v in result['world']['dependencies']}=={
        ('Actor','Missing'),('Validator','Unknown')}
    assert len(result['instances'])==1 and len(result['external'])==2


def test_observed_rejects_unknown_instance_and_assumptions():
    with pytest.raises(SC2Error):
        machine(actor('Root'),observed_only=True,preview_defaults=True)
    m=machine(actor('Root'),observed_only=True)
    with pytest.raises(SC2Error):
        m.run([dict(event='ActorCreation',observation={'hosts':{'self':'Missing'}})],0)


def test_observed_effect_site_and_host_binding():
    root=actor('Action')
    rule(root,'Effect.Spell.Start; At Effect','StatusSet Signal 1','::Host')
    m=machine(root,actor('Host'),observed_only=True,scope={'instances':{'h':'Host'}})
    r=m.run([dict(event='Effect.Spell.Start',observation={'hosts':{'self':'h'},
           'effect_sites':{'self':'Effect'}})],0)
    assert not r['external'] and r['instances']['1']['status']['Signal']==1
