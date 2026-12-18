"""Synthetic MD34 sections. Real-project coverage is checked separately."""
from pathlib import Path
import struct

import numpy as np
import pytest

from sc2_mcp.assets_model import inspect_model
from sc2_mcp.graph_m3 import flattened
from sc2_mcp.graph_rig import Rig, sample, transforms
from sc2_mcp.graph_model import model_record
from sc2_mcp.graph_render import select_clip, texture_candidates, texture_provider, validate_border
from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_rig import Reader


def test_selection_preserves_duplicate_sequences():
    clips=[dict(name='Fidget Superior',index=i) for i in (9,10)]
    assert select_clip(clips,'#10') is clips[1]
    with pytest.raises(SC2Error,match='Select one'):
        select_clip(clips,'Fidget Superior')


def test_corrupt_readback_cannot_be_cached():
    rgb=np.full((8,12,3),[18,23,34],dtype=np.uint8)
    rgb[2:6,3:9]=255
    validate_border(rgb.tobytes(),(12,8))
    rgb[3,-1]=0
    with pytest.raises(ValueError,match='frame border'):
        validate_border(rgb.tobytes(),(12,8))


def test_preview_texture_tiers_and_locale():
    base=dict(active=True,origin='official',component='liberty',locale='base')
    zh=dict(base,locale='zhcn')
    dep=dict(base,origin='dependency',component='a')
    assert texture_provider([base,zh],'zhCN') is zh
    assert texture_provider([base,dep]) is dep
    assert texture_provider([base,dep,dict(dep,component='b')]) is None
    assert texture_provider([dict(zh,active=False)]) is None
    assert list(texture_candidates('unit.dds'))==['unit.dds','assets/textures/unit.dds']
    assert list(texture_candidates('assets/textures/a.dds.dds'))[-1]=='assets/textures/a.dds'
    assert list(texture_candidates('assets/textures/plasassets/textures/a.dds'))[-1]=='assets/textures/a.dds'


def test_legacy_group_label_requires_collection_evidence(monkeypatch):
    r=object.__new__(Reader)
    r.m=0
    monkeypatch.setattr(r,'ref',lambda p,tag,size:(100,1,0) if tag==b'STG_' else (400,1,4))
    monkeypatch.setattr(r,'array',lambda p,*args:[0] if p==112 else [])
    names={100:'Attack',400:'Spell_full'}
    monkeypatch.setattr(r,'name',names.get)
    assert r.tracks(dict(index=0,name='Spell'))=={}
    names[400]='Attack_full'
    with pytest.raises(ValueError,match='group name'):
        r.tracks(dict(index=0,name='Spell'))


def test_missing_opengl_is_recoverable(monkeypatch):
    import sys
    from types import SimpleNamespace
    from sc2_mcp.graph_render import frames

    def unavailable(require):
        raise Exception('driver missing')

    monkeypatch.setitem(sys.modules, 'moderngl', SimpleNamespace(create_standalone_context=unavailable))
    with pytest.raises(ValueError, match='OpenGL 3.3 context unavailable'):
        next(frames(None, [], {}, [], '3d83ff', 64))


def fixture(tmp_path, *, corrupt=False, label=b'one\0',flags=0):
    def link(index):
        return struct.pack('<III',1,index,flags)
    model=bytearray(808)
    model[300:312]=struct.pack('<III',4,2,0)
    for family,index in ((1,3),(2,4),(3,5),(5,6)):
        start=300+family*12
        model[start:start+12]=link(index)
    slots=b''.join(struct.pack('<II',family,0) for family in (1,2,3,5))
    name=struct.pack('<III',len(label),7,0)
    standard=bytearray(280)
    standard[:12]=name
    standard[52:64]=link(8)
    displacement=bytearray(68)
    displacement[:12]=name
    displacement[36:48]=link(8)
    composite=name+bytes(4)+link(9)
    volume=bytearray(84)
    volume[:12]=name
    volume[40:52]=link(8)
    texture=b'Assets/Textures/x.dds\0'
    layer=bytearray(468)
    layer[4:16]=struct.pack('<III',len(texture),10,0)
    part=struct.pack('<I8xf8x',99 if corrupt else 0,.75)
    rows=[
        ('MD34',11,1,bytes(24)), ('MODL',25,1,model), ('MATM',0,4,slots),
        ('MAT_',17,1,standard), ('DIS_',4,1,displacement), ('CMP_',2,1,composite),
        ('VOL_',0,1,volume), ('CHAR',0,len(label),label), ('LAYR',25,1,layer),
        ('CMS_',0,1,part), ('CHAR',0,len(texture),texture)]
    data=bytearray()
    table=bytearray()
    for tag,v,n,body in rows:
        table.extend(struct.pack('<4sIII',tag[::-1].encode(),len(data),n,v))
        data.extend(body)
    data[:24]=struct.pack('<4sII',b'43DM',len(data),len(rows))+link(1)
    f=tmp_path/'case.m3'
    f.write_bytes(data+table)
    return f


def test_material_families_and_slots(tmp_path):
    path=fixture(tmp_path)
    report=model_record(path)
    assert report['status']=='supported_metadata'
    slots=report['material_table']['slots']
    assert [s['family'] for s in slots]==['MAT_','DIS_','CMP_','VOL_']
    for i,key in [(0,'diffuse'),(1,'normal'),(3,'color')]:
        assert slots[i]['layers'][key]['path']=='Assets/Textures/x.dds'
    assert list(flattened(slots,2))==[(slots[0],.75)]
    assert inspect_model(path)['status']=='partial'


@pytest.mark.parametrize('label,reason',[(b'one\0old\0','embedded_nul_material_name'),(b'one\0\0','zero_padded_string')])
def test_metadata_observations_survive(tmp_path,label,reason):
    r=model_record(fixture(tmp_path,label=label,flags=2047))
    assert r['status']=='supported_metadata'
    assert {e['reason'] for e in r['observations']}=={'reference_flags',reason}
    assert r['material_table']['slots'][0]['name']=='one'


def test_bad_composite_and_cycle(tmp_path):
    assert model_record(fixture(tmp_path,corrupt=True))['status']=='unknown'
    with pytest.raises(ValueError):
        list(flattened([dict(family='CMP_',parts=[dict(slot=0,alpha=1)])],0))


def test_sampling_and_rotation():
    times=np.array([0,1000])
    track=times,np.array([[0.,0,0],[10.,20,30]])
    assert np.allclose(sample(track,500),[5,10,15])
    assert np.allclose(sample(track,500,True),[0,0,0])
    assert np.allclose(sample(track,1200),[10,20,30])
    q=sample((times,np.array([[0.,0,0,1],[0.,0,1,0]])),500)
    transform=transforms(np.zeros((1,3)),q[None,:],np.ones((1,3)))
    assert np.allclose(transform[0]@[1,0,0,1],[0,1,0,1])


def test_bind_pose_and_weighted_parent_motion():
    rig=Rig.__new__(Rig)
    rig.vertices=np.array([[1.,0,0]],'f4')
    rig.weights=np.array([[.25,.75]],'f4')
    rig.indices=np.array([[0,1]])
    rig.parents=[1,-1]
    rig.order=[1,0]
    rig.inverse=np.tile(np.eye(4),(2,1,1))
    rig.channels=[[(1,0,1),(1,0,2),(1,0,3)],[(1,0,4),(1,0,5),(1,0,6)]]
    rig.defaults=[[np.zeros(3),np.array([0,0,0,1]),np.ones(3)]]*2
    tracks={1:(np.array([0]),np.array([[0,4,0]])),4:(np.array([0]),np.array([[2,0,0]]))}
    assert np.allclose(rig.pose(tracks,0),[[3,1,0]])
