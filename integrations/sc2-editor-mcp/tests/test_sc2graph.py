import sqlite3
from pathlib import Path
import pytest

from sc2_mcp.graph import refresh, search, walk, examples, rank
from sc2_mcp.graph_store import publish, provider, INSERT, meta
from sc2_mcp.operations import create_operations


def context(root):
    return dict(complete=True,source_context_id='test',dependency_report=dict(nodes=[
        dict(source_kind='component',materialized_root=str(root)),
        dict(source_kind='casc',materialized_root='other',name='mods/base.sc2mod',
             build_identity='selected_casc_build')]))


def test_inventory_and_override(tmp_path):
    root = tmp_path/'Example.SC2Mod'
    item = root/'Base.SC2Assets'/'Assets'/'Test.DDS'
    item.parent.mkdir(parents=True)
    item.write_bytes(b'test')
    ctx = context(root)
    index = tmp_path/'project.sqlite'
    shared = tmp_path/'shared.sqlite'
    with publish(shared,{},None) as db:
        db.execute(INSERT,provider('mods/base.sc2mod/base.sc2assets/assets/test.dds',4,'a',0))
    initial = refresh(index,root,ctx,False,None,False)
    assert refresh(index,root,ctx,False,None,False)==initial
    def resolve():
        return search([index,shared],ctx,r'asset:Assets\Test.dds',None,None,'all',10,0,True)
    assert resolve()['total']==2
    assert resolve()['effective']['origin']=='project'
    item.unlink()
    assert refresh(index,root,ctx,False,None,False)['count']==0
    assert resolve()['effective']['origin']=='official'
    ctx['complete']=False
    assert resolve()['effective'] is None


def test_publish_rollback(tmp_path):
    path=tmp_path/'index.sqlite'
    with publish(path,{'tag':1},None):
        pass
    with pytest.raises(ValueError):
        with publish(path,{'tag':2},None):
            raise ValueError('interrupted')
    assert meta(path)['tag']==1


def test_cycle_and_pagination():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.executescript("""
        create table edges(id,source,target,source_class,type,evidence,source_file);
        insert into edges(id,source,target,source_class) values(1,'A','B','local_mod'),(2,'B','A','local_mod'),
          (3,'C','A','reference_export');
    """)
    r=walk(db,'A','both',3,'project',1,1)
    assert r['total']==2 and len(r['items'])==1
    assert walk(db,'A','incoming',1,'all',10,0)['total']==2


def test_gui_cross_reference(tmp_path):
    root=tmp_path/'Sample.SC2Mod'
    root.mkdir()
    (root/'Triggers').write_text("""<TriggerData><Library Id="Demo">
        <Element Type="FunctionCall" Id="F"><Parameter Type="Param" Id="P"/></Element>
        <Element Type="Param" Id="P"><Value>Marine</Value><ValueType Type="gamelink"/>
        <ValueGameType Type="Unit"/></Element></Library></TriggerData>""")
    path=tmp_path/'project.sqlite'
    refresh(path,root,context(root),False,None,False)
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.execute('create table edges(id,source,target,type,evidence,source_file,source_class)')
    db.execute('attach database ? as localgraph',(str(path),))
    result=walk(db,'object:Unit:Marine','incoming',2,'project',10,0,gui=True)
    assert [e['source'] for e in result['items']]==['gui:Demo:Param:P','gui:Demo:FunctionCall:F']
    db.close()


def test_operations(monkeypatch):
    from sc2_mcp import graph
    monkeypatch.setattr(graph,'execute',lambda service,project_id,action,*,cancel,source_context_id,force=False,verify=False:action)
    ops=create_operations(object())
    assert ops['sc2_graph_build'][0]('p',background=False)=='build'
    assert ops['sc2_graph_status'][0]('p')=='status'


@pytest.mark.parametrize('query,tag',[
    ('伤害','CEffectDamage'), ('区域搜索','CEffectEnumArea'),
    ('周期效果','CEffectCreatePersistent'), ('召唤','CEffectCreateUnit'),
    ('施加行为','CEffectApplyBehavior'), ('移除行为','CEffectRemoveBehavior'),
    ('发射导弹','CEffectLaunchMissile'), ('传送','CEffectTeleport'),
    ('效果组','CEffectSet'), ('变身','CAbilMorph'), ('运输','CAbilTransport'),
    ('训练','CAbilTrain'), ('研究','CAbilResearch'), ('升级','CUpgrade'),
    ('CBehaviorBuff','CBehaviorBuff')])
def test_example_sources(query,tag):
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.execute('create table definitions(node_id,tag,source_class,source_name,file,parent,object_id)')
    db.executemany('insert into definitions values(?,?,?,?,?,?,?)',[
        ('A',tag,'local_mod','Demo','local.xml',None,'A'),
        ('B',tag,'reference_export','Liberty','data.txt',None,'B'),
        ('C',tag,'active_component_dependency','Official','d/reference/casc/build/data.xml',None,'C')])
    result=examples(db,query,10,0)
    assert {r['node_id'] for r in result['items']}=={'B','C'}
    assert not result['behavior_verified']
    db.close()


@pytest.mark.parametrize('query,stem',[
    ('凯瑞甘','kerrigan'),('凯瑞根','kerrigan'),('吉姆·雷诺','raynor'),('雷诺','raynor'),
    ('陆战队员','marine'),('跳虫','zergling'),('刺蛇','hydralisk'),('狂热者','zealot'),
    ('虫族','zerg'),('异虫','zerg'),('星灵','protoss'),('神族','protoss'),
    ('人族','terran'),('Marine','marine'),('ZERGLING','zergling')])
def test_recommendation_sources(tmp_path,query,stem):
    ctx=context(tmp_path)
    shared=tmp_path/'shared.sqlite'
    with publish(shared,{},None) as db:
        for name in ('other','base'):
            db.execute(INSERT,provider(f'mods/{name}.sc2mod/base.sc2assets/assets/{stem}.m3',8,'b',0))
        db.execute(INSERT,provider(f'mods/base.sc2mod/base.sc2assets/assets/{stem}.dds',4,'c',0))
    result=rank([shared],ctx,query,'model',10,0,False)
    assert [r['priority'] for r in result['items']]==[1,2]
    assert result['items'][0]['filename']==stem+'.m3'


def test_gui_change_and_isolation(tmp_path):
    for i in range(2):
        folder=tmp_path/f'Demo{i}.SC2Mod'
        folder.mkdir()
        path=tmp_path/f'project{i}.sqlite'
        ctx=context(folder)
        a=refresh(path,folder,ctx,True,None,False)
        (folder/'Triggers').write_text('<TriggerData/>')
        b=refresh(path,folder,ctx,False,None,False)
        assert a['generation']!=b['generation'] and b['verified']
    assert meta(tmp_path/'project0.sqlite')['root']!=meta(tmp_path/'project1.sqlite')['root']


def test_archive_metadata_only(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from sc2_mcp import archives
    from sc2_mcp.graph import inventory
    archive=tmp_path/'dependency.SC2Mod'
    archive.write_bytes(b'fixture')
    class Reader:
        def members(self):
            return [r'Base.SC2Assets\Assets\Model.m3','DocumentInfo']
    monkeypatch.setattr(archives,'_assert_mpq_file',lambda path:None)
    monkeypatch.setattr(archives,'_managed_reader',lambda path:nullcontext(Reader()))
    ctx=context(tmp_path)
    ctx['dependency_report']['nodes']=[dict(source_kind='mpq',materialized_root='cache',path=str(archive))]
    rows=inventory(tmp_path,ctx)
    assert len(rows)==1 and next(iter(rows.values()))[:2]==('Base.SC2Assets/Assets/Model.m3',None)


def test_local_image(tmp_path):
    from PIL import Image
    from sc2_mcp.graph_inspect import image_preview
    image=tmp_path/'texture.png'
    Image.new('RGBA',(32,8),(255,0,0,255)).save(image)
    row=dict(virtual_path=image.name,origin='project',component=str(tmp_path),kind='texture',size=image.stat().st_size)
    preview=image_preview(tmp_path,tmp_path,None,None,row)
    assert Path(preview['path']).is_file() and preview['mean_rgba']==(255,0,0,255)


def test_cancelled_publish(tmp_path):
    from threading import Event
    from sc2_mcp.errors import SC2Error
    cancelled=Event()
    cancelled.set()
    path=tmp_path/'cancelled.sqlite'
    with pytest.raises(SC2Error):
        with publish(path,{},cancelled):
            pass
    assert not path.exists()


def test_generated_call_is_read_only(tmp_path):
    from sc2_mcp.graph_inspect import symbols
    script=tmp_path/'MapScript.galaxy'
    source=b'void TestFn() { }\nvoid Foo() { TestFn(); }\n'
    script.write_bytes(source)
    report=symbols(tmp_path,'TestFn',True,10,0)
    assert report['items'][0]['caller']=='Foo'
    assert report['items'][0]['line']==2
    assert not report['binding_verified'] and script.read_bytes()==source
