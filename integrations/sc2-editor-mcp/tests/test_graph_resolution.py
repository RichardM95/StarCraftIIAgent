"""Scene participant and original sound binding regressions."""
import xml.etree.ElementTree as ET
from test_graph_inference import actor, machine, rule

def test_ambiguous_caster_is_not_picked_by_spelling():
    from sc2_mcp.graph_scene_links import SceneLinks
    root = actor('Beam', 'CActorBeamSimple')
    rule(root, 'ActorCreation', 'RefSetFromRequest ::actor.Source _Unit Caster Find')
    action = actor('BeamAction', 'CActorAction')
    ET.SubElement(action, 'Beam', value='Beam')
    rule(action, 'Effect.Fire.Start', 'Create')
    units = [actor(name, 'CActorUnit', unitName=name) for name in ('Alpha', 'Beta')]
    for unit in units:
        ET.SubElement(unit, 'Aliases', value='_Unit')
    def make(explicit):
        m = machine(root, action, *units, infer_scene=True)
        catalog = m.world.catalog
        catalog.units = {n.get('id'): n for n in units}
        catalog.links = SceneLinks(catalog, m.defs)
        catalog.links.owners['Effect', 'Fire'].update(['Alpha', 'Beta'])
        if explicit:
            m.world.options['participants'] = {'Caster': 'Beta'}
        return m.run([dict(event='ActorCreation')], 0)
    strict = make(False)
    assert len(strict['instances']) == 1
    assert strict['external'][0]['reason'] == 'missing_reference'
    resolved = make(True)
    assert resolved['instances']['1']['id'] == 'Beta'
    assert resolved['state']['refs']['::actor.Source'] == '1'


def test_group_destroy_does_not_touch_unrelated_alias():
    root = actor('Quad', 'CActorQuad')
    rule(root, 'ActorDestruction', 'Destroy', '_GuideQuadSegment')
    segments = []
    for tag in ('LaunchActor', 'CenterActor', 'ImpactActor'):
        segment = actor(tag)
        ET.SubElement(segment, 'Aliases', value='_GuideQuadSegment')
        ET.SubElement(root, tag, value=tag)
        segments.append(segment)
    m = machine(root, *segments, infer_scene=True, scope={'instances': {'outside': 'LaunchActor'}})
    result = m.run([dict(event='ActorCreation'), dict(event='ActorDestruction', ms=10)], 20)
    cleanup, = [x for x in result['world']['inference'] if x['reason'] == 'cleanup']
    assert len(cleanup['receivers']) == 3
    assert result['instances']['1']['alive']
    assert all(not result['instances'][k]['alive'] for k in cleanup['receivers'])


def test_cleanup_cannot_invent_prior_instance():
    root = actor('Death')
    rule(root, 'ActorCreation', 'Destroy', 'Selection')
    m = machine(root, actor('Selection'), infer_scene=True)
    result = m.run([dict(event='ActorCreation')], 0)
    assert len(result['instances']) == 1
    assert result['trace'][0]['messages'][0]['cleanup'] == 'no_prior_instance'


def test_nested_death_owner_and_no_runtime_guess():
    root = actor('Death')
    rule(root, 'ActorCreation', 'Destroy', 'Selection')
    unit = actor('Owner', 'CActorUnit', unitName='RealUnit')
    custom = ET.SubElement(unit, 'DeathCustoms')
    ET.SubElement(custom, 'ActorModel', value='Death')
    m = machine(root, unit, actor('Selection'), infer_scene=True)
    result = m.run([dict(event='ActorCreation')], 0)
    assert result['instances'][result['state']['death_owner']]['id'] == 'Owner'
    assert all(x['id'] != 'Selection' for x in result['instances'].values())


def test_audition_keeps_source_binding_and_real_clip():
    root = actor('Raptor_JumpW', 'CActorSound')
    cue, = machine(root, infer_scene=True, audition=True).run([dict(event='ActorCreation')], 0)['world']['audio']
    assert cue['binding']['template'] == '##id##'
    assert cue['binding']['requested'] == 'Raptor_JumpW'
    assert cue['binding']['status'] == 'missing_definition'
    assert cue['assets'] == ['Raptor_Jump.wav']


def test_sound_payload_expansion_with_nested_field():
    root = actor('Hit', 'CActorAction')
    launch = ET.SubElement(root, 'LaunchAssets')
    ET.SubElement(launch, 'Sound', value='##id##')
    ET.SubElement(root, 'LaunchSound', value='Voice')
    m = machine(root, actor('Voice', 'CActorSound'), infer_scene=True)
    cue, = m.run([dict(event='ActorCreation')], 0)['world']['audio']
    assert cue['binding']['status'] == 'indexed'
    assert cue['sound'] == 'Hit'
