"""Event context regressions for partial scene replays."""
import xml.etree.ElementTree as ET

import pytest

from test_graph_inference import actor, machine, rule
from sc2_mcp.errors import SC2Error


def test_signal_listener_does_not_register_an_unwritten_global():
    root=actor('Source')
    rule(root,'ActorCreation','Signal Match','::global.AOEUnit')
    receiver=actor('GroundUnit')
    rule(receiver,'ActorCreation','RefSet ::global.Unit ::Self')
    rule(receiver,'Signal.*.Match','StatusSet Taken 1')
    m=machine(root,receiver,auto_context=True,preview_defaults=True)
    r=m.run([dict(event='ActorCreation')],0)
    assert '::global.AOEUnit' not in m.globals
    gap=next(x for x in r['world']['inference'] if x.get('reason')=='unbound global signal')
    assert gap['listeners']==[dict(actor='GroundUnit',registered='::global.Unit')]


def test_weapon_geometry_and_explicit_values_win_over_preview():
    root = actor('Weapon')
    rule(root,'WeaponStart; WeaponTargetDistance LE 5; WeaponTargetElevation GE 30','StatusIncrement Aim')
    m = machine(root,actor('Other'),auto_context=True,scope={
        'instances':{'foe':'Other'},'initial':{'foe':{'position':[3,4,5]}}})
    event = dict(event='WeaponStart',subject='foe')
    r = m.run([dict(event='ActorCreation'), event, dict(event,WeaponTargetDistance=9)],0)
    assert not r['external']
    assert r['state']['status']['Aim']==1
    assert any(x.get('evidence')=='live_positions' for x in r['world']['inference'])


def test_no_invented_unit_in_strict_mode_or_ambiguous_scene():
    root=actor('Cold')
    victim=actor('Victim','CActorUnit',unitName='Victim')
    ET.SubElement(victim,'Aliases',value='_Unit')
    rule(root,'ActorCreation','SetOpacity 0.3','_Unit')
    for preview,scope in [(False,{}),(True,{'instances':{'a':'Victim','b':'Victim'}}),(True,{})]:
        m=machine(root,victim,auto_context=True,preview_defaults=preview,scope=scope)
        m.world.catalog.units['Victim']=victim
        r=m.run([dict(event='ActorCreation')],0)
        if preview and not scope:
            assert not r['external'] and r['instances']['1']['preview_sample']
        else:
            assert r['external'] and not any(a.get('preview_sample') for a in m.actors.values())


def test_morph_key_from_live_start_beats_catalog_suffix():
    root=actor('Building')
    rule(root,'AbilMorph.*.Finish; AbilKey FromStart','StatusSet Confirmed 1')
    m=machine(root,auto_context=True)
    r=m.run([dict(event='AbilMorph.MorphRootUp.Start',AbilKey='FromStart'),
             dict(event='AbilMorph.MorphRootUp.Finish',ms=10)],10)
    assert r['state']['status']['Confirmed']==1


def test_global_destruction_records_missing_writer_and_respects_binding():
    root=actor('Root')
    marker=actor('Marker')
    rule(root,'Signal.Stop','Destroy','::global.Marker')
    for supplied in (False,True):
        scope={'instances':{'pin':'Marker'},'bindings':{'::global.Marker':'pin'}} if supplied else {}
        m=machine(root,marker,scope=scope,auto_context=True)
        r=m.run([dict(event='ActorCreation'),dict(event='Signal.Stop')],0)
        msg=r['trace'][1]['messages'][0]
        assert msg['applied'] is supplied
        if supplied:
            assert r['instances']['1']['destroyed']
            repeated=m.run([dict(event='Signal.Stop')],0)
            assert not repeated['external']
            assert repeated['trace'][-1]['messages'][0]['cleanup']=='already_destroyed'
        else:
            assert msg['cleanup']=='unbound_reference'
            assert any(x.get('status')=='no_creation_writer' for x in r['world']['inference'])


def test_impact_classification_and_missing_terrain_sound():
    body=actor('Body')
    ET.SubElement(body,'PhysicsImpactDefault',ActorSound='Player')
    ET.SubElement(body,'DamageTerrainSquibSound',value='Player')
    terrain=actor('TerrainMgr','CActorTerrain')
    rule(terrain,'PhysicsImpact; PhysicsImpactClassify OnLand Self Dirt SofterOrEqual Impulse 20 99',
         'PhysicsImpactCustomize Dust')
    ET.SubElement(terrain,'PhysicsImpacts',Name='Dust',SoundLink='Hit')
    m=machine(body,terrain,actor('Player','CActorSound'),auto_context=True)
    contact=dict(surface='OnLand',side='Self',material='Dirt',relation='SofterOrEqual',impulse=20)
    r=m.run([dict(event='ActorCreation'),dict(event='PhysicsImpact',contact=contact),
             dict(event='PhysicsImpact',contact=dict(contact,impulse=100)),
             dict(event='SoundPayload',sound_slot='DamageTerrainSquibSound')],0)
    cue,=r['world']['audio']
    assert cue['requested']=='Hit' and cue['binding']['owner']['origin']=='TerrainMgr'
    assert [x['reason'] for x in r['external']]==['impact_classification','missing_sound_payload']
    assert r['external'][1]['detail']['reason']=='no_terrain_sound_link'
    with pytest.raises(SC2Error):
        m.run([dict(event='PhysicsImpact',contact=dict(contact,impulse=float('nan')))],0)
