import pytest

from sc2_mcp.graph_capture import observations, read_capture, concurrent_grabs


def test_concurrent_grabs_require_unique_round_trip():
    def pair(kind, sender, receiver):
        def tap(name, actor, uid):
            return dict(frame=17, marker=name, actor='P'+actor, instance=uid)
        return [tap('BornPTentacle','Tentacle',sender), tap('BornP'+kind,kind,receiver),
                tap('Paired'+kind,kind,receiver), tap('Back'+kind,'Tentacle',sender),
                tap('Assigned','Tentacle',sender)]
    ground=pair('GroundUnit','1:1','2:1')
    air=pair('AirUnit','1:2','2:2')
    assert concurrent_grabs(ground+air,'P',2)['passed']
    assert not concurrent_grabs(ground+air,'P',3)['passed']
    for change in (dict(frame=18),dict(instance='1:1'),dict(marker='BackGroundUnit')):
        assert not concurrent_grabs(ground+air[:3]+[{**air[3],**change}]+air[4:],'P',2)['passed']
    assert not concurrent_grabs(ground+air[:2]+ground[2:],'P',2)['passed']
    assert not concurrent_grabs(air[:3]+air[4:],'P',1)['passed']


def test_completed_capture_only():
    run=b'<Section name="Run"><Key name="State"><Value string="done"/></Key></Section>'
    assert read_capture(b'<Bank>'+run+b'</Bank>')['Run']['State']=='done'
    for fragment in (run+run,run.replace(b'done',b'started'),b'<!DOCTYPE Bank>'):
        with pytest.raises(ValueError):
            read_capture(b'<Bank>'+fragment+b'</Bank>')


def test_correlate_tags_and_effect_times():
    scene={'A':dict(Tag='1',Time='5',Effect='E'),'ATarget':dict(Tag='2'),
           'Fire1':dict(Tag='1',Target='2',Weapon='W',X='0',Y='0',Height='1',TX='3',TY='4',TH='6'),
           'Fire2':dict(Tag='2',Target='1',Weapon='W'),
           'Effect3':dict(Time='4',Effect='E'),'Effect4':dict(Time='6',Effect='E',Impact='3'),
           'Effect5':dict(Time='6',Effect='E')}
    assert observations(scene,'A')==[dict(section='Fire1',weapon='W',distance=5,elevation=45),
                                     dict(section='Effect5',effect='E',impact_verified=False)]
    scene['ATarget']['Tag']='0'
    assert len(observations(scene,'A'))==1
