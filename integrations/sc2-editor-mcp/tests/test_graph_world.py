"""Actor world integration boundaries, using small in-memory catalogs."""
import io
import wave
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_audio import mix
from sc2_mcp.graph_events import Machine
from sc2_mcp.graph_world import SceneCatalog, World


def make_scene(events=(), *, tag='CActorUnit', scope=None, **options):
    actor = ET.Element(tag, id='Root')
    for terms, send in events:
        ET.SubElement(actor, 'On', Terms=terms, Send=send)
    peer = ET.Element('CActorDoodad', id='Peer')
    ET.SubElement(peer, 'Aliases', value='_Doodad')
    ET.SubElement(actor, 'Supporter', Subject='Peer', Scope='Target')
    m = Machine({'Root': actor, 'Peer': peer}, 'Root')
    m.attach(scope or {})
    catalog = SimpleNamespace(validators={}, references={}, units={}, ref_units=set(),
                              conditions={}, assets=lambda _: ['sample.wav'], ref_sounds=set())
    World(m, catalog, options)
    return m


def placed():
    return dict(instances={'near': 'Peer', 'far': 'Peer'}, roles={'Target': 'near'},
                initial={'near': {'position': [1, 0, 1]}, 'far': {'position': [8, 0, 0]},
                         'self': {'position': [0, 0, 0]}})


def test_role_resolves_ambiguous_request_without_explicit_binding():
    m = make_scene([('ActorCreation', 'RefSetFromRequest ::actor.Site Peer Target Find Gun')],
                   scope=placed())
    m.run([dict(event='ActorCreation')], 1)
    assert m.target('0', 'Peer') is None
    assert m.target('0', '::Supporter') == m.target('0', '::actor.Site') == '1'


def test_radius_and_signal_sender():
    m = make_scene([('ActorCreation', 'QueryRadius 1.0 Crush')], scope=placed(), spatial=True)
    response = ET.Element('CActorQueryResponse')
    ET.SubElement(response, 'Subject', Filters='Doodad')
    ET.SubElement(response, 'OnResponse', Target='_Doodad', Send='Signal Contact')
    m.defs['Crush'] = response
    result = m.run([dict(event='ActorCreation')], 1)
    assert result['world']['queries'][0]['hits'] == ['1']
    assert result['trace'][-1]['event'] == 'Signal.*.Contact'
    assert m.sender == '0'


def test_no_spatial_fallback_without_authorized_scene():
    m = make_scene([('ActorCreation', 'QueryRadius 1.0 Crush')], scope=placed())
    assert m.run([dict(event='ActorCreation')], 0)['external'][0]['reason'] == 'query_requires_world'


def test_persistent_region_enters_once_and_exits_on_motion():
    m = make_scene([('ActorCreation', 'QueryPersistent Add Remove AgainstRadiusGame')],
                   scope=placed(), spatial=True)
    ET.SubElement(m.defs['Root'], 'Radius', value='1')
    m.actors['1']['class'] = 'CActorUnit'
    for name, state in [('Add', '1'), ('Remove', '0')]:
        response = ET.Element('CActorQueryResponse', id=name)
        ET.SubElement(response, 'Subject', Filters='Snapshot,Unit,Missile')
        ET.SubElement(response, 'OnResponse', Send='StatusSet Highlight ' + state)
        m.defs[name] = response
    result = m.run([dict(event='ActorCreation'), dict(event='Idle', ms=1),
                    dict(event='Move', ms=10, instance='near', position=[3, 0, 0])], 20)
    assert [x['response'] for x in result['world']['queries']] == ['Add', 'Remove']
    assert result['instances']['1']['status']['Highlight'] == 0


def test_following_region_updates_with_parent():
    m = make_scene([('ActorCreation', 'Create Circle')], tag='CActorSplat', scope=placed(), spatial=True)
    region = ET.Element('CActorRegionCircle', id='Circle')
    ET.SubElement(region, 'HostSiteOps', Ops='SOpBasicScopeFollow')
    ET.SubElement(region, 'Radius', value='1')
    ET.SubElement(region, 'On', Terms='ActorCreation', Send='QueryPersistent Add Remove AgainstRadiusGame')
    m.defs['Circle'] = region
    m.actors['1']['class'] = 'CActorUnit'
    for name in ('Add', 'Remove'):
        response = ET.Element('CActorQueryResponse', id=name)
        ET.SubElement(response, 'Subject', Filters='Snapshot,Unit,Missile')
        m.defs[name] = response
    result = m.run([dict(event='ActorCreation'), dict(event='Move', ms=10, position=[5, 0, 0])], 20)
    assert not result['external']
    assert [x['response'] for x in result['world']['queries']] == ['Add', 'Remove']


def test_body_impulse_and_resting_contact():
    m = make_scene([('Hit', 'ActionDamagePhysics')], scope=placed(),
                   bodies={'near': {'mass': 2, 'gravity': 9.81, 'bounce': 0}})
    hit = dict(event='Hit', impulse={'body': 'near', 'vector': [4, 0, 0]})
    result = m.run([dict(event='ActorCreation'), hit], 1000)
    assert result['instances']['1']['position'] == pytest.approx([3, 0, 0])
    assert len(result['world']['impacts']) == 2
    assert result['world']['bodies'][result['labels']['near']]['velocity'][2] == 0


def test_sound_done_stops_only_current_cue():
    m = make_scene([('ActorCreation', 'SoundSetPitch Linear 0@0,2@20'),
                    ('SoundDone; SoundIsFinalSound', 'Destroy')],
                   tag='CActorSound', sound_durations={'Root': 25})
    result = m.run([dict(event='ActorCreation')], 100)
    assert not result['state']['alive']
    cue = result['world']['audio'][0]
    assert cue['end_ms'] == 25
    assert cue['curves']['SoundSetPitch']['points'][-1] == [20, 2]


def test_audio_time_window(tmp_path):
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as wav:
        wav.setparams((1, 2, 24000, 0, 'NONE', ''))
        wav.writeframes(b'\x01\x20' * 2400)
    cue = dict(start_ms=25, end_ms=75, curves={}, assets=['a.wav'])
    result = mix(tmp_path, {'audio': [cue]}, 100, lambda _: stream.getvalue())
    with wave.open(result['path']) as wav:
        assert not any(wav.readframes(600))
        assert any(wav.readframes(1200))
        assert not any(wav.readframes(600))
    overlap = mix(tmp_path, {'audio': [cue] * 5}, 100, lambda _: stream.getvalue())
    assert overlap['input_peak'] > 32767
    assert overlap['output_gain'] < 1
    assert overlap['peak'] <= 32761


def test_upgrade_expression_and_cycle():
    catalog = SceneCatalog.__new__(SceneCatalog)
    req = ET.Element('CRequirement')
    ET.SubElement(req, 'NodeArray', index='Use', Link='test')
    count = ET.Element('CRequirementCountUpgrade')
    ET.SubElement(count, 'Count', Link='Fly', State='CompleteOnly')
    catalog.requirements = {'R': req}
    catalog.nodes = {'test': count}
    assert catalog.requirement('R', {}) is False
    assert catalog.requirement('R', {'Fly': 1}) is True
    loop = ET.Element('CRequirementNot')
    ET.SubElement(loop, 'OperandArray', value='test')
    catalog.nodes['test'] = loop
    assert catalog.requirement('R', {}) is None


@pytest.mark.parametrize('options', [{'spatial': 1}, {'bodies': {'bad': {}}},
                                     {'bodies': {'near': {'mass': 0}}},
                                     {'sound_durations': {'cue': -1}},
                                     {'unit_flags': {}}, {'upgrades': {'x': True}}])
def test_reject_invalid_scene(options):
    with pytest.raises(SC2Error):
        make_scene(scope=placed(), **options)
