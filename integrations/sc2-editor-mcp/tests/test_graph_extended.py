from pathlib import Path
from types import SimpleNamespace
import json
import sqlite3
import struct
import wave

import pytest
from PIL import Image

from sc2_mcp import graph, graph_features as features, graph_symbols
from sc2_mcp.graph_inspect import image_preview
from sc2_mcp.graph_model import shape, model_edges
from sc2_mcp.graph_fresh import fingerprint
from sc2_mcp.galaxy_frontend import check_files


def test_bindings_shadowing_and_include():
    result=check_files({'a.galaxy':'int sharedValue;\nvoid Foo() { sharedValue = 4; }',
                        'b.galaxy':'include "a"\nvoid Bar() { int sharedValue; sharedValue = 3; Foo(); }'},
                       'b.galaxy',[dict(start=2,end=2,id='Demo')],symbols=True)
    writes=[item for item in result['symbols'] if item['role']=='write']
    assert len({w['target'] for w in writes})==2
    call=next(item for item in result['symbols'] if item['role']=='call')
    assert call['caller']=='Bar' and call['definition']['file']=='a.galaxy'
    assert call['gui']['id']=='Demo'


def test_symbol_database_and_invalidation(tmp_path,monkeypatch):
    monkeypatch.setattr(graph_symbols,'runtime_location',lambda _:tmp_path/'state')
    root=tmp_path/'Map.SC2Map'
    root.mkdir()
    source=root/'MapScript.galaxy'
    source.write_text('void C() {} void B() { C(); } void A() { B(); }')
    def trace():
        return graph_symbols.query_symbols(None,None,root,dict(roots=[],source_context_id='x'),
                                           'C',True,10,0,2,None,None)
    result=trace()
    assert {r['caller'] for r in result['items']}=={'A','B'}
    assert all(r['generated'] for r in result['items'])
    source.write_text('void C() {}')
    assert trace()['items']==[]


def test_feature_version_and_similarity(tmp_path,monkeypatch):
    path=tmp_path/'features.sqlite'
    rows=[]
    for i,color in enumerate(['red','red','blue']):
        row=dict(filename=f't{i}.dds',logical_path=f't{i}.dds',virtual_path=f't{i}.dds',
                 component='D',size=16,index_id='abc')
        rows.append(row)
        features.record(path,row,features.features(Image.new('RGBA',(16,16),color)))
    monkeypatch.delenv('SC2_GRAPH_MODEL',raising=False)
    assert features.nearest(path,rows,'t0.dds',3,0,True)['items'][0]['filename']=='t1.dds'
    assert features.nearest(path,rows,'蓝色',3,0)['total']==1
    rows[-1]['index_id']='new'
    assert features.nearest(path,rows,'蓝色',3,0)['total']==0
    model=tmp_path/'model.json'
    model.write_text(json.dumps(dict(tokens=['alien','t1','t2'],vectors=[[1,0],[1,0],[0,1]])))
    monkeypatch.setenv('SC2_GRAPH_MODEL',str(model))
    result=features.nearest(path,rows,'alien',3,0)
    assert result['items'][0]['filename']=='t1.dds' and result['model_sha256']
    model.write_text(json.dumps(dict(tokens=['alien','t0'],vectors=[[1,0],[1,0]])))
    updated=features.nearest(path,rows,'alien',3,0)
    assert updated['model_sha256']!=result['model_sha256'] and updated['items'][0]['filename']=='t0.dds'


def test_audio_and_ui_preview(tmp_path):
    def preview(src,kind):
        row=dict(kind=kind,size=src.stat().st_size,extension=src.suffix[1:],virtual_path=src.name,
                 origin='project',component=str(tmp_path))
        return image_preview(tmp_path,tmp_path,None,None,row)
    src=tmp_path/'sound.wav'
    with wave.open(str(src),'wb') as w:
        w.setparams((1,2,8000,0,'NONE','not compressed'))
        w.writeframes(bytes(16000))
    result=preview(src,'audio')
    assert result['sample_rate']==8000 and result['seconds']==1
    assert Path(result['path']).stat().st_size>0 and preview(src,'audio')['cache_hit']
    xml=tmp_path/'layout.sc2layout'
    xml.write_text('<Desc><Frame name="Sample" type="Image" texture="sample.dds"/></Desc>')
    assert preview(xml,'ui')['references']==['sample.dds']


def test_only_structural_links():
    rows=list(model_edges(dict(textures=['Assets\\UI.DDS'],literal_resource_references=['fake.m3a']),'A.m3'))
    assert len(rows)==1 and rows[0][1]=='asset:assets/ui.dds'
    with pytest.raises(ValueError):
        shape(b'43DM'+struct.pack('<II',255,200))


def test_inventory_guard(tmp_path):
    ctx=dict(inventories={str(tmp_path):{}},fingerprints={},resolution_checks=[])
    first=fingerprint(ctx)
    p=tmp_path/'new.dds'
    p.write_bytes(b'x')
    second=fingerprint(ctx)
    p.write_bytes(b'longer')
    assert len({first,second,fingerprint(ctx)})==3
    p.unlink()
    assert first==fingerprint(ctx)


def test_gui_reference_and_chains():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.executescript("""
        create table definitions(node_id,tag,source_class,file);
        create table edges(source,target,type,source_class,source_file);
        insert into definitions values('S','CEffectEnumArea','reference_export','sample'),
            ('D','CEffectDamage','reference_export','sample');
        insert into edges values('S','D','references_effect','reference_export','sample');
    """)
    assert graph.examples(db,'范围伤害',10,0)['items'][0]['node']=='D'
    assert graph.examples(db,'攻击波',10,0)['items'][0]['mechanism']=='waves'
    db.close()
