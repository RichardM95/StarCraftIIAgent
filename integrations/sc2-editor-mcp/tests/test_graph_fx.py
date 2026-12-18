"""Offline regression cases for SC2Graph FX and local Actor events."""
import struct
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from sc2_mcp import graph_actor as actor
from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_fx import curve, Effects, layer_state, emitters


def test_preview_inventory_retries_and_keeps_full_index_separate(monkeypatch,tmp_path):
    from sc2_mcp import graph
    row=('foo.dds',40,None,0,str(tmp_path),'project',100)
    current={'foo':row}
    snapshots=iter([{},current,current,current,current])
    monkeypatch.setattr(graph,'inventory',lambda *args:next(snapshots))
    path=tmp_path/'preview-assets.sqlite'
    result=graph.preview_assets(path,tmp_path,{},False,None)
    assert result['scope']=='preview_assets' and result['count']==1
    assert graph.preview_assets(path,tmp_path,{},False,None)==result
    assert not (tmp_path/'project.sqlite').exists()


def test_color_uses_linear_bgra_not_quaternion_interpolation():
    r=SimpleNamespace(b=struct.pack('<HHI4B',1,0,44,0,0,0,255))
    keys=np.array([[255,0,0,255],[0,0,255,255]],dtype=np.uint8)
    color=curve(r,0,'4B',{44:(np.array([0,100]),keys)})
    assert layer_state({'color':color},50)[2]==pytest.approx((.5,0,.5,1))
    assert layer_state({'color':color},100)[2]==pytest.approx((1,0,0,1))
    with pytest.raises(ValueError,match='dimension'):
        curve(r,0,'4B',{44:(np.array([0,100]),keys[:,:2])})


def test_flipbook_and_scroll():
    uv,angle,tint,add=layer_state({'frame':lambda t:[5],'grid':(2,4),
                                   'offset':lambda t:np.array([.25,0])},0)
    assert uv==pytest.approx((.25,.5,.5,.5))
    assert angle==0 and add==0 and tint==(1,1,1,1)


def test_unknown_particle_layout_rejected():
    r=SimpleNamespace(m=0,ref=lambda p,tag,size:(0,1,29 if tag==b'MODL' else 99))
    with pytest.raises(ValueError,match='Particle version'):
        emitters(r)


def test_particle_samples_change_and_remain_deterministic():
    from sc2_mcp.graph_rig import Reader
    buf=bytearray(160+1496)
    r=object.__new__(Reader)
    r.b=buf
    r.m=0
    r.ref=lambda *args:(0,1,1)
    struct.pack_into('<h',buf,20,-1)
    struct.pack_into('<4f',buf,68,0,0,0,1)
    struct.pack_into('<3f',buf,112,1,1,1)
    for offset,value in [(12,2.),(132,1.),(404,8.)]:
        struct.pack_into('<f',buf,160+offset+8,value)
    struct.pack_into('<3f',buf,160+220+8,.3,.3,.3)
    for offset in (292,312,332):
        struct.pack_into('<4B',buf,160+offset+8,0,0,255,255)
    slots=[dict(family='MAT_',layers={'diffuse':dict(path='a.dds')})]
    tex={'a.dds':Image.new('RGBA',(4,4),'white')}
    def sample():
        fx=Effects(r,slots,{},[0,250,500],[(160,24)])
        return [im.tobytes() for im in fx.standalone(tex,64)]
    frames=sample()
    assert len(set(frames))>1 and frames==sample()


def test_actor_exact_event_and_slot(monkeypatch):
    class Record(dict):
        def findall(self,key):
            return self.get(key,[])
        def find(self,key):
            return self.get(key)
    records={
        'Actor':Record(On=[dict(Terms='ActorCreation',Send='TextureSelectById Blue'),
                           dict(Terms='AnimDone; AnimName Birth',Send='ModelSwap Awake')]),
        'Texture':Record(Slot=dict(value='main.diffuse'),File=dict(value='Textures/Blue.dds')),
        'Model':Record(Model=dict(value='Unit.m3'),TextureDeclares=[
            Record(Prefix='Flare',Adaptions=[dict(Slot='main.diffuse')])])}
    monkeypatch.setattr(actor,'definition',lambda root,family,*args:records[family])
    with pytest.raises(SC2Error):
        actor.actor_event(None,'Unit','AnimDone')
    assert actor.actor_event(None,'Unit','AnimDone; AnimName Birth')['model']=='Awake'
    rule=actor.actor_event(None,'Unit','ActorCreation')['replace']
    layers={'diffuse':dict(path='Flare1.dds'),'normal':dict(path='Flare1.dds')}
    edits=actor.replace_layers([dict(layers=layers)],rule)
    assert len(edits)==1 and layers['diffuse']['path']=='textures/blue.dds'
    assert layers['normal']['path']=='Flare1.dds'
    with pytest.raises(SC2Error):
        actor.replace_layers([],rule)
