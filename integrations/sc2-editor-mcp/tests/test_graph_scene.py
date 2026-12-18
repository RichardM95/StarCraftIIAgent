"""Regression tests for deterministic scene simulation and local event replay."""
from types import SimpleNamespace
import struct
import numpy as np
import pytest
from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_events import Machine, matches
from sc2_mcp.graph_sim import advance, scene_parts
from sc2_mcp.graph_fx import Effects
from sc2_mcp.graph_rig import Reader


class Definition(dict):
    def findall(self,key):
        return self.get(key,[])

    def find(self,key):
        return self.get(key)


def machine(*rules):
    defs={'Unit': Definition(On=[dict(Terms=k,Send=v) for k,v in rules])}
    return Machine(defs,'Unit',durations={'Egg':{'Birth':400}})


def test_animation_transition_and_replaced_timer():
    m=machine(('ActorCreation','ModelSwap Egg'),('ActorCreation','$Birth'),
              ('ActorCreation','TimerSet 0.2 End'),('ActorCreation','TimerSet 0.8 End'),
              ('AnimDone; AnimName Birth','ModelSwap Adult'),
              ('TimerExpired; TimerName End','Destroy'))
    r=m.run([{'event':'ActorCreation'}],900)
    assert [(x['ms'],x['model']) for x in r['trace']]==[(0,'Egg'),(400,'Adult'),(800,'Adult'),(800,'Adult')]
    assert not r['state']['alive']


def test_signal_facts_and_transition():
    m=machine(('ActorCreation','Signal Ready'),('Signal.*.Ready','StatusSet Charged 1'),
              ('Signal.*.Ready; HasStatus Charged','SetOpacity 0 1'),
              ('Signal.*.Ready; !ValidateUnit External','Destroy'))
    r=m.run([{'event':'ActorCreation'}],500)
    assert r['state']['opacity']==.5 and r['state']['alive']
    assert r['external'][0]['reason']=='requires_fact'
    assert not matches('Signal.*.Ready','Signal.*.Other')


def test_cancel_paused_animation_and_timer():
    m=machine(('ActorCreation','ModelSwap Egg'),('ActorCreation','$Birth'),
              ('ActorCreation','AnimSetPaused Birth'),('ActorCreation','TimerSet 0.1 Clear'),
              ('ActorCreation','TimerKill Clear'))
    state=m.run([{'event':'ActorCreation'}],750)
    assert len(state['trace'])==1 and 'Birth' in state['state']['anims']


def test_recursive_signal_budget():
    m=machine(('Signal.*.Loop','Signal Loop'))
    with pytest.raises(SC2Error,match='cycle'):
        m.run([{'event':'Signal.*.Loop'}],1)


def test_ground_bounce_and_friction():
    p,v,n=advance(np.array([0.,0.,1.]),np.array([2.,0.,-4.]),.5,0,(2,.5,.25),[])
    assert n==1 and v.tolist()==[1.5,0.,2.] and p[2]==pytest.approx(.5,abs=.00001)


def test_swept_box_prevents_tunneling():
    p,v,n=advance(np.array([-3.,0.,0.]),np.array([9.,0.,0.]),1.,0,(4,1.,0.),
                  [(np.zeros(3),np.ones(3))])
    assert n==1 and v[0]<0 and p[0]<-1


def test_scene_rejects_unknown_layout():
    r=SimpleNamespace(m=0,ref=lambda p,t,s:(0,1,29 if t==b'MODL' else 101))
    with pytest.raises(ValueError,match='Unsupported'):
        scene_parts(r)


def test_short_birth_and_death_history():
    buf=bytearray(160+1496)
    r=object.__new__(Reader)
    r.b=buf
    r.m=0
    r.ref=lambda *args:(0,1,1)
    r.clips=lambda:[dict(name='Stand',start=0,end=1000)]
    r.tracks=lambda *args,**kwargs:{}
    struct.pack_into('<h',buf,20,-1)
    struct.pack_into('<f',buf,80,1.)
    struct.pack_into('<3f',buf,112,1,1,1)
    struct.pack_into('<f',buf,160+132+8,.6)
    struct.pack_into('<If',buf,160+404+4,123,18.)
    struct.pack_into('<3f',buf,160+220+8,.5,.5,.5)
    for offset in [292,312,332]:
        struct.pack_into('<4B',buf,160+offset+8,0,0,255,255)
    slots=[dict(family='MAT_',layers={'diffuse':dict(path='a.dds')})]
    fx=Effects(r,slots,{},[0,16,32],[(160,24)],dict(name='Birth'))
    assert fx.first_emission and len(fx.sprites[0])==1
    fx=Effects(r,slots,{123:(np.array([0]),np.array([0.]))},[0,100,700],[(160,24)],dict(name='Death'))
    assert fx.carried and fx.sprites[0] and not fx.sprites[-1]
