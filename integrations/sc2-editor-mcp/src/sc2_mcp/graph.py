"""Federated queries over local asset inventory and existing Catalog evidence."""
from collections import deque
from contextlib import closing
from pathlib import Path
import hashlib
import json
import re
from difflib import SequenceMatcher

from .assets import _files, _asset, _safe
from .agent_bridge import runtime_location, WORKSPACE
from .casc import _check_cancel, _progress
from .errors import SC2Error
from .graph_inspect import TERMS, gui_edges, image_preview, snapshot_paths
from .graph_store import (VERSION, INSERT, TYPES, connect, identity, logical,
                          meta, official, official_path, provider, publish)
from sc2_catalog_inputs import MissingOfficialBase, attach_official, changed_input, read_manifest


def inventory(root, context, verify=False):
    items = {}
    for node in context['dependency_report']['nodes']:
        folder = Path(node['materialized_root'])
        if node['source_kind']=='mpq':
            from . import archives
            archive = Path(node['path'])
            archives._assert_mpq_file(archive)
            stamp = archive.stat().st_mtime_ns
            with archives._managed_reader(archive) as reader:
                for member in reader.members():
                    rel = archives._validate_member_name(member).replace('\\','/')
                    if not _asset(rel) and Path(rel).suffix.lower()[1:] not in TYPES:
                        continue
                    data = reader.read(member) if verify else None
                    size = len(data) if verify else None
                    key = hashlib.sha256(data).hexdigest() if verify else None
                    items[str(archive)+'!'+rel] = (rel,size,key,0,str(archive),'dependency',stamp)
            continue
        if node['source_kind'] != 'component' and folder != root:
            continue
        origin = 'project' if folder == root else 'dependency'
        for rel, file in _files(folder):
            if not _asset(rel) and file.suffix.lower()[1:] not in TYPES:
                continue
            st = file.stat()
            key = None
            if verify:
                with file.open('rb') as stream:
                    key = hashlib.file_digest(stream,'sha256').hexdigest()
            items[str(file)] = (rel, st.st_size, key, 0, str(folder), origin, st.st_mtime_ns)
    return items


def preview_assets(path,root,ctx,verify,cancel):
    # A preview needs current asset providers, not the full GUI and link graph.
    # Publish a separate snapshot so unrelated edits cannot invalidate a long
    # link rebuild or turn a partial database into the main project index.
    for _ in range(2):
        items=inventory(root,ctx,verify)
        signature=hashlib.sha256(json.dumps(items,sort_keys=True).encode()).hexdigest()
        info=dict(signature=signature,root=str(root),verified=verify,scope='preview_assets')
        old=meta(path)
        if old.get('version')==VERSION and all(old.get(k)==v for k,v in info.items()):
            return old
        try:
            with publish(path,info,cancel) as db:
                db.executemany(INSERT,(provider(*v[:-1]) for v in items.values()))
                if items!=inventory(root,ctx,verify):
                    raise SC2Error('graph_changed','Assets changed during preview inventory')
        except SC2Error as exc:
            if exc.code!='graph_changed':
                raise
            continue
        return meta(path)
    raise SC2Error('graph_changed','Assets changed during preview inventory')


def trigger_digest(root):
    gui = _safe(root,'Triggers')
    if gui.is_file():
        with gui.open('rb') as stream:
            return hashlib.file_digest(stream,'sha256').hexdigest()


def refresh(path, root, context, verify, cancel, force):
    old = {} if force else meta(path)
    verify = verify or old.get('verified',False)
    items = inventory(root,context,verify)
    signature = hashlib.sha256(json.dumps(items,sort_keys=True).encode()).hexdigest()
    gui_hash = trigger_digest(root)
    info = dict(signature=signature, context=context['source_context_id'], root=str(root),
                gui_schema=2,model_schema=3,gui_hash=gui_hash,verified=verify)
    if old.get('version') == VERSION and all(old.get(k)==v for k,v in info.items()):
        return old
    with publish(path,info,cancel) as db:
        db.execute('create table gui(source text,target text,field text,disabled integer,file text,source_class text)')
        db.execute('create table names(id text,label text,locale text,component text,source_class text)')
        for node in context['dependency_report']['nodes']:
            folder=Path(node['materialized_root'])
            if not folder.is_dir():
                continue
            origin='local_mod' if folder==root else 'active_component_dependency'
            owner='local' if folder==root else 'local@'+hashlib.sha256(str(folder).encode()).hexdigest()[:16]
            inputs=[folder/'Triggers']
            libs=folder/'Base.SC2Data/TriggerLibs'
            if libs.is_dir():
                inputs.extend(sorted(p for p in libs.iterdir() if p.suffix.lower() in ('.sc2lib','.triggerlib')))
            for file in inputs:
                if not file.is_file():
                    continue
                rel=file.relative_to(folder).as_posix()
                edges=gui_edges(folder,cancel,rel,owner)
                db.executemany('insert into gui values(?,?,?,?,?,?)',((*edge,str(file),origin) for edge in edges))
            for locale in ('zhCN','enUS'):
                for name in ('GameStrings','ObjectStrings'):
                    rel=f'{locale}.SC2Data/LocalizedData/{name}.txt'
                    if not (folder/rel).is_file():
                        continue
                    with _safe(folder,rel).open(encoding='utf-8-sig',errors='replace') as stream:
                        for line in stream:
                            key,_,label=line.rstrip().partition('=')
                            parts=key.split('/')
                            if len(parts)==3 and parts[1]=='Name' and label:
                                db.execute('insert into names values(?,?,?,?,?)',
                                           (f'object:{parts[0]}:{parts[2]}',label,locale,str(folder),origin))
        db.execute('create index names_id on names(id)')
        info['gui_edges']=db.execute('select count(*) from gui').fetchone()[0]
        db.execute('create index gui_src on gui(source)')
        db.execute('create index gui_dst on gui(target)')
        db.execute('create table models(path text primary key,stamp text,record text)')
        db.execute('create table links(source text,target text,type text,evidence text,file text,source_class text)')
        db.execute('create table files(path text primary key, value text)')
        pending = {k:json.dumps(v) for k,v in items.items()}
        if old.get('version')==VERSION and old.get('root')==str(root):
            with closing(connect(path)) as previous:
                if previous.execute("select 1 from sqlite_master where name='files'").fetchone():
                    db.execute('attach database ? as prev',(str(path),))
                    if old.get('model_schema')==info['model_schema']:
                        db.execute('insert into models select * from prev.models')
                    db.execute('insert into assets select * from prev.assets')
                    db.execute('insert into files select * from prev.files')
                    for key, value in previous.execute('select path,value from files'):
                        if pending.get(key)==value:
                            del pending[key]
                            continue
                        rel, _, _, _, folder, _, _ = json.loads(value)
                        db.execute('delete from assets where component=? and virtual_path=?',(folder,rel))
                        db.execute('delete from files where path=?',(key,))
        db.executemany('insert into files values(?,?)',pending.items())
        db.executemany(INSERT,(provider(*items[k][:-1]) for k in pending))
        from .graph_model import model_record,model_edges
        db.execute('delete from models where path not in (select path from files)')
        for key,(rel,size,_,_,folder,origin,_) in items.items():
            if not rel.lower().endswith(('.m3','.m3a')) or not Path(folder).is_dir():
                continue
            _check_cancel(cancel)
            stamp=json.dumps(items[key])
            cached=db.execute('select record from models where path=? and stamp=?',(key,stamp)).fetchone()
            if cached:
                record=json.loads(cached[0])
            else:
                record=model_record(Path(key)) if size<=128*1024**2 else dict(status='oversize')
                db.execute('insert or replace into models values(?,?,?)',(key,stamp,json.dumps(record)))
            source_class='local_mod' if origin=='project' else 'active_component_dependency'
            db.executemany('insert into links values(?,?,?,?,?,?)',
                           ((*row,source_class) for row in model_edges(record,rel)))
        db.execute('create index link_src on links(source)')
        db.execute('create index link_dst on links(target)')
        info['models']=db.execute('select count(*) from models').fetchone()[0]
        info['texture_edges']=db.execute('select count(*) from links').fetchone()[0]
        if (inventory(root,context,verify)!=items or
                trigger_digest(root)!=gui_hash):
            raise SC2Error('graph_changed','Project changed during inventory')
    return meta(path)


def _current_inputs(path, manifest):
    from sc2_paths import catalog_output_dir
    import os
    if (not os.environ.get("SC2_AGENT_RUNTIME_ROOT") and (WORKSPACE / "agent-config.json").is_file()
            and (WORKSPACE / "tools/sc2_graph_auto.py").is_file()
            and os.environ.get("SC2_GRAPH_SERVICE") != "0"
            and path == catalog_output_dir(WORKSPACE) / "catalog.sqlite"):
        from sc2_graph_auto import request
        result = request(dict(op="catalog", path=str(path), build=manifest["build_id"],
                              digest=hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()))
        if result and result.get("ok"):
            return True
    return changed_input(path, [Path(p) for p in manifest["files"]], expected_manifest=manifest) is None


def catalog_file(root,allow_refresh=True):
    runtime = runtime_location(root)
    from sc2_paths import catalog_for_runtime
    folder = runtime.parent if runtime.name == 'integrations' else runtime
    path = catalog_for_runtime(WORKSPACE, folder, root) / 'catalog.sqlite'
    if allow_refresh:
        try:
            return catalog_file(root,False)
        except SC2Error:
            from sc2_paths import is_project_source,load_project_config
            import os,subprocess,sys
            cfg=load_project_config(WORKSPACE)
            if os.environ.get('SC2_AGENT_RUNTIME_ROOT') or not is_project_source(WORKSPACE,root,cfg):
                raise
            proc=subprocess.run([sys.executable,'-B',str(WORKSPACE/'tools/sc2-catalog-query.py'),
                                 '--ui-language','zh-CN','stats'],cwd=WORKSPACE,capture_output=True,timeout=600)
            if proc.returncode:
                raise SC2Error('catalog_refresh_failed',proc.stderr.decode('utf8','replace')[-800:])
            return catalog_file(root,False)
    if not path.is_file():
        raise SC2Error('catalog_required','Build the target Catalog index first')
    manifest = read_manifest(path)
    if (manifest['dependencies']['status']!='complete' or
            Path(manifest['selection'].get('workspace_root') or "") != WORKSPACE or
            Path(manifest['selection']['primary']).resolve()!=root or
            not _current_inputs(path, manifest)):
        raise SC2Error('catalog_stale','Refresh the target Catalog index')
    with closing(connect(path)) as db:
        if db.execute("select value from metadata where key='build_id'").fetchone()[0]!=manifest['build_id']:
            raise SC2Error('catalog_stale','Catalog manifest mismatch')
        try:
            attach_official(db, WORKSPACE)
        except MissingOfficialBase as exc:
            raise SC2Error('catalog_stale', str(exc)) from exc
    return path


def walk(db,target,direction,depth,scope,limit,offset,gui=False,official_models=False):
    if direction not in ('incoming','outgoing','both') or not 1<=depth<=10:
        raise SC2Error('invalid_graph','Invalid direction or depth')
    seeds = [target]
    if target.startswith('asset:'):
        seeds = [r[0] for r in db.execute(
            "select id from nodes where kind='asset' and lower(label)=?",(logical(target[6:]),))]
        seeds = list(dict.fromkeys([*seeds,'asset:'+logical(target[6:])]))
    queue = deque((n,0) for n in seeds)
    seen = set(seeds)
    edges = set()
    page, sources = [], set()
    direct = 0
    aliases = None
    indexed = db.execute("select 1 from sqlite_master where name='asset_aliases'").fetchone()
    while queue:
        node,level = queue.popleft()
        if level>=depth:
            continue
        for col,other,mode in [('target','source','incoming'),('source','target','outgoing')]:
            if direction not in (mode,'both'):
                continue
            sql = f'select id,source,target,type,evidence,source_file,source_class from edges where {col}=?1'
            if gui:
                sql += f""" union all select 'gui:'||rowid,source,target,'gui_reference',
                    field||case when disabled then ' (disabled)' else '' end,
                    file,source_class from localgraph.gui where {col}=?1"""
                if node.startswith('asset:'):
                    sql += f""" union all select 'model:'||rowid,source,target,type,evidence,file,
                        source_class from localgraph.links where {col}=lower(?1)"""
                    if official_models:
                        sql += f""" union all select 'casc:'||rowid,source,target,type,evidence,file,
                            active_class(component) from modelgraph.official_links
                            where {col}=lower(?1) and generation=current_generation()"""
            for row in db.execute(sql+' order by id',(node,)):
                source = row['source_class']
                if scope=='project' and source!='local_mod' or scope=='active' and source=='reference_export':
                    continue
                if scope=='reference' and source!='reference_export':
                    continue
                if scope=='official' and not str(row['id']).startswith('casc:') and '/reference/casc/' not in row['source_file'].replace('\\','/'):
                    continue
                if row['id'] not in edges:
                    if offset <= len(edges) < offset + limit:
                        page.append(dict(row, depth=level+1))
                    edges.add(row['id'])
                    sources.add(row['source'])
                    direct += level == 0
                nxt = row[other]
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt,level+1))
                    if nxt.startswith('asset:') and level+1<depth:
                        key = logical(nxt[6:])
                        if indexed:
                            matches = (r[0] for r in db.execute(
                                "select id from asset_aliases where logical=? order by rowid", (key,)))
                        else:
                            if aliases is None:
                                aliases={}
                                for alias,label in db.execute("select id,label from nodes where kind='asset'"):
                                    aliases.setdefault(logical(label),[]).append(alias)
                            matches = aliases.get(key, [])
                        for alias in matches:
                            if alias not in seen:
                                seen.add(alias)
                                queue.append((alias,level+1))
                if len(edges)>=10000:
                    break
            if len(edges)>=10000:
                break
        if len(edges)>=10000:
            break
    return dict(items=page,total=len(edges),
                direct=direct, indirect=len(edges)-direct,
                potential_only=True,
                truncated=len(edges)>offset+limit or len(edges)>=10000,
                traversal_limit_reached=len(edges)>=10000,
                has_more_in_window=len(edges)>offset+limit,
                coverage='catalog_and_project_gui_declarations' if gui else 'catalog_declarations',
                distinct_sources=len(sources))


def active_components(context):
    result = set()
    for n in context['dependency_report']['nodes']:
        if n.get('build_identity') in ('selected_casc_build','verified_official_cache','official_install_component'):
            raw = n.get('install_relative') or n['name']
            raw = raw.replace('\\','/').casefold()
            if raw.startswith(('mods/','campaigns/')):
                result.add(raw)
            elif raw.endswith('.sc2mod'):
                result.add('mods/'+raw)
    return result


def search(paths, context, query, kind, component, scope, limit, offset, exact=False, locale=None):
    conditions, args = [], []
    aliases, partial = {}, False
    if exact:
        conditions.append('logical_path=?')
        args.append(logical(query.removeprefix('asset:')))
    elif query in TERMS:
        conditions.append('instr(filename,?)>0')
        args.append(TERMS[query])
    elif query and not query.isascii():
        aliases, partial = snapshot_paths(query,kind)
        conditions.append('(instr(logical_path,?)>0 or logical_path in ('+
                          ','.join('?' for _ in aliases)+'))')
        args.extend([logical(query),*aliases])
    elif query:
        conditions.append('instr(logical_path,?)>0')
        args.append(logical(query))
    if kind:
        conditions.append('(kind=? or extension=?)')
        args.extend([kind.lower()]*2)
    if component:
        conditions.append('instr(lower(component),?)>0')
        args.append(component.casefold())
    if locale:
        conditions.append("locale in ('base',?)")
        args.append(locale.lower())
    active = sorted(active_components(context))
    if scope in ('active','reference'):
        expr = "(origin!='official' or component in ("+','.join('?' for _ in active)+"))"
        conditions.append(('not ' if scope=='reference' else '')+expr)
        args.extend(active)
    if scope in ('project','official'):
        conditions.append('origin=?')
        args.append(scope)
    where = ' where '+' and '.join(conditions) if conditions else ''
    rows, total = [], 0
    for path in paths:
        if scope=='official' and path==paths[0] and len(paths)==2:
            continue
        if scope=='project' and path==paths[-1] and len(paths)==2:
            continue
        with closing(connect(path)) as db:
            count = db.execute('select count(*) from assets'+where,args).fetchone()[0]
            start = max(0,offset-total)
            total += count
            if count>start and len(rows)<limit:
                for r in db.execute('select * from assets'+where+' order by rowid limit ? offset ?',
                                    [*args,limit-len(rows),start]):
                    rows.append(dict(r,active=r['origin']!='official' or r['component'] in active,
                                     readability='unknown'))
    out = dict(items=rows,total=total,truncated=total>offset+limit)
    if query in TERMS:
        out['matched_alias'] = TERMS[query]
    if aliases or partial:
        out['snapshot_truncated'] = partial
        for row in rows:
            row['snapshot_object'] = aliases.get(row['logical_path'])
    if exact:
        local = [r for r in rows if r['origin']=='project']
        candidates = [r for r in rows if r['active']]
        selected = local or candidates
        certain = context['complete'] and scope=='all' and not offset and len(rows)==total and not component
        effective = selected[0] if certain and len(selected)==1 else None
        out.update(effective=effective,status='effective' if effective else
                   'ambiguous' if len(selected)>1 else 'unknown')
    return out


PATTERNS = {
    '伤害':'CEffectDamage', '区域搜索':'CEffectEnumArea', '周期效果':'CEffectCreatePersistent',
    '召唤':'CEffectCreateUnit', '施加行为':'CEffectApplyBehavior', '移除行为':'CEffectRemoveBehavior',
    '发射导弹':'CEffectLaunchMissile', '传送':'CEffectTeleport', '效果组':'CEffectSet',
    '变身':'CAbilMorph', '运输':'CAbilTransport', '训练':'CAbilTrain', '研究':'CAbilResearch',
    '光环候选':'CBehaviorBuff', '升级':'CUpgrade',
}


def examples(db,query,limit,offset):
    from .graph_cases import cases
    candidates=cases(db,query,limit,offset)
    if candidates is not None:
        return candidates
    tag = PATTERNS.get(query,query)
    sql = """select node_id,tag,source_class,source_name,file,parent from definitions
             where tag=? and (source_class='reference_export' or file like '%/reference/casc/%')
             order by source_name,object_id,file limit ? offset ?"""
    rows = db.execute(sql,(tag,limit+1,offset)).fetchall()
    return dict(items=list(map(dict,rows[:limit])),matched_tag=tag,truncated=len(rows)>limit,
                coverage='catalog_class_candidates',behavior_verified=False)


def rank(paths,context,query,kind,limit,offset,similar,scope='all',component=None):
    name = logical(query.removeprefix('asset:')).rsplit('/',1)[-1]
    name = TERMS.get(name,name)
    if not name:
        raise SC2Error('invalid_graph','Search term required')
    words = sorted(set(re.findall(r'[a-z0-9]{3,}',name.rsplit('.',1)[0])),key=lambda s:(-len(s),s))
    token = next((word for word in words if word not in {'ability','upgrade','btn','icon'}),name) if similar else name
    if similar and not kind and '.' in name:
        kind = name.rsplit('.',1)[1]
    hits = search(paths,context,token,kind,component,scope,1500,0)
    if similar and len(hits['items'])<2 and len(token)>=6:
        hits = search(paths,context,token[:5],kind,component,scope,1500,0)
    for item in hits['items']:
        item['priority'] = 0 if item['origin']=='project' else 1 if item['active'] else 2
        item['filename_score'] = round(SequenceMatcher(None,name,item['filename']).ratio(),4)
    rows = sorted(hits['items'],key=lambda r:(0 if similar else r['priority'],
                  -r['filename_score'],r['virtual_path']))
    return dict(items=rows[offset:offset+limit],candidate_count=hits['total'],
                truncated=hits['truncated'] or offset+limit<len(rows),coverage='filename_and_source')


def execute(service,project_id,action,*,source_context_id=None,cancel=None,force=False,
            verify=False,query='',target='',scope='all',kind=None,component=None,build_id=None,role=None,
            limit=20,offset=0,depth=1,direction='incoming',locale=None,mode='filename',
            animation=None,fps=24,team_color='3d83ff',animation_source=None,actor_terms=None,actor_timeline=None,material_slot=None,effect_activation=None):
    if not 1<=limit<=500 or offset<0 or scope not in ('project','active','official','reference','all'):
        raise SC2Error('invalid_graph','Invalid scope or page')
    record, root = service.record(project_id)
    root = Path(root).resolve()
    from .graph_fresh import cached,remember,fingerprint,query_context
    from .graph_project import core
    runtime = runtime_location(root)
    path = core(runtime, root) or runtime/'sc2graph'/'project.sqlite'
    if mode not in ('filename','visual','semantic'):
        raise SC2Error('invalid_graph','Unknown matching mode')
    local = {} if force else meta(path)
    fast = None
    if local.get('gui_schema')==2 and local.get('model_schema')==3 and not source_context_id and not verify and action in (
            'status','search','resolve','references','explore','impact','examples','recommend','similar'):
        fast=cached(service,project_id,record,local)
    if fast:
        ctx = fast
    elif source_context_id:
        ctx = service.source_context(project_id,source_context_id)
    elif action in ('symbols','trace','status') and not build_id and not verify and not force:
        ctx = query_context(service,project_id,record,local)
    elif action not in ('build', 'refresh') and not (build_id or verify or force):
        from .graph_reuse import official_summaries
        with official_summaries(service.state):
            ctx = service.prepare_dependencies(project_id)
    else:
        ctx = service.prepare_dependencies(project_id)
    if action in ('trace','symbols'):
        from .graph_symbols import query_symbols
        return query_symbols(service,project_id,root,ctx,query,action=='trace',limit,offset,depth,build_id,role)
    install = (ctx.get('build') or {}).get('installation')
    if not install:
        config = WORKSPACE/'agent-config.json'
        if config.exists():
            install = json.loads(config.read_text('utf-8-sig'))['paths']['sc2_install_dir']
    if not install:
        raise SC2Error('installation_required','Select an SC2 installation')
    install = (WORKSPACE/install).resolve()
    info = identity(install)
    shared = official_path(info)
    base = dict(source_context_id=ctx['source_context_id'],build=info,complete=ctx['complete'],
                unknown=ctx.get('unknown',[]))
    base['storage'] = 'unified' if path.name == 'catalog.sqlite' else 'standalone'
    base['freshness']='metadata' if fast else 'source_context'
    if action=='status' and fast:
        remote=meta(shared)
        return dict(base,project=local,official=remote,ready=remote.get('identity')==info)
    if action=='status':
        local, remote = meta(path), meta(shared)
        ready = (local.get('context')==ctx['source_context_id'] and remote.get('identity')==info
                 and local.get('model_schema')==3 and local.get('gui_schema')==2 and local.get('gui_hash')==trigger_digest(root)
                 and local.get('version')==remote.get('version')==VERSION and
                 local.get('signature')==hashlib.sha256(json.dumps(inventory(root,ctx,local.get('verified',False)),sort_keys=True).encode()).hexdigest())
        return dict(base,project=local,official=remote,ready=ready)
    if action not in ('build','refresh') and not path.exists():
        raise SC2Error('graph_required','Run sc2_graph_build for this project first')
    shared = official(install,cancel,force)
    _progress(cancel,75,'Project inventory')
    if action=='preview':
        path=path.with_name('preview-assets.sqlite')
        local=preview_assets(path,root,ctx,verify or local.get('verified',False),cancel)
    elif not fast:
        before=None
        if not source_context_id:
            try:
                before=fingerprint(ctx)
            except (OSError,ValueError):
                pass
        local = refresh(path,root,ctx,verify,cancel,force)
        if before:
            remember(service,project_id,record,ctx,local,before)
    base.update(project=local,official=meta(shared))
    from .graph_model import remember_official
    models=path.with_name('official-models.sqlite')
    if action in ('build','refresh'):
        return base
    if action=='analyze' or mode in ('visual','semantic'):
        from .graph_features import nearest,record as save_feature
        from .graph_store import native_reader
        from contextlib import nullcontext
        feature_path=path.with_name('features.sqlite')
        batch=action=='analyze'
        rows=search([path,shared],ctx,query if batch else '',kind or 'texture',
                    component,scope,limit if batch else 100000,offset if batch else 0,False,locale)
        for row in rows['items']:
            row['index_id']=base['official']['generation'] if row['origin']=='official' else local['signature']
        if not batch:
            result=nearest(feature_path,rows['items'],query,limit,offset,mode=='visual')
            result['candidate_truncated']=rows['truncated']
        else:
            errors=[]
            need_casc=any(r['origin']=='official' for r in rows['items'])
            with native_reader(install) if need_casc else nullcontext() as reader:
                for i,row in enumerate(rows['items']):
                    _check_cancel(cancel)
                    _progress(cancel,75+24*i//len(rows['items']),row['filename'])
                    try:
                        feature=image_preview(service.state,root,install,info,row,reader)
                        remember_official(models,row,feature,base['official']['generation'])
                        if row['kind']=='texture':
                            save_feature(feature_path,row,feature)
                    except (OSError,ValueError,SC2Error) as exc:
                        errors.append(dict(file=row['virtual_path'],error=str(exc)))
            if identity(install)!=info:
                raise SC2Error('graph_changed','Installation changed')
            result=dict(analyzed=len(rows['items'])-len(errors),errors=errors[:20],
                        failed=len(errors),total=rows['total'],truncated=rows['truncated'])
    elif action in ('similar','recommend'):
        result = rank([path,shared],ctx,query,kind,limit,offset,action=='similar',scope,component)
    elif action=='preview':
        actor=None
        timeline=None
        state=None
        if target.startswith('actor:'):
            from .graph_actor import actor_event
            if component:
                raise SC2Error('invalid_graph','Actor events use the active project')
            dependencies={n['materialized_root'] for n in ctx['dependency_report']['nodes']
                          if n.get('materialized_root') and n.get('build_identity')=='verified_official_cache'}
            if actor_timeline is not None:
                from .graph_events import replay
                if actor_terms is not None:
                    raise SC2Error('invalid_actor','Use a timeline or a single explicit event')
                def durations(model_id):
                    from .graph_actor import definition,value
                    from .graph_inspect import read_asset
                    from .graph_rig import Reader
                    try:
                        obj=definition(root,'Model',model_id,dependencies)
                        name=value(obj,'Model')
                        if not name or not name.lower().endswith('.m3'):
                            return {}
                        match=search([path,shared],ctx,logical(name),None,None,'all',100,0,True,locale)
                        if not match['effective']:
                            return {}
                        raw=read_asset(root,install,info,match['effective'])
                        clips=Reader(raw).clips()
                        return {c['name'].replace(' ',','):c['end']-c['start'] for c in clips
                                if c['end']>c['start']}
                    except (OSError,SC2Error,ValueError):
                        return {}
                from .graph_actor_catalog import dependency_roots
                dependencies=dependency_roots(ctx,root)
                timeline=replay(root,target[6:],actor_timeline,durations,dependencies,install)
                if timeline['world'] and timeline['world']['options'].get('mix_audio'):
                    from .graph_audio import mix
                    from .graph_inspect import read_asset
                    def audio_lookup(asset):
                        match=search([path,shared],ctx,logical(asset),None,None,'all',100,0,True,locale or ctx.get('locale'))
                        source=match.get('effective')
                        if source and not match['truncated'] and source['size']<=16*1024**2:
                            return read_asset(root,install,info,source)
                    timeline['world']['mix']=mix(service.state/'previews'/'sc2graph',
                                                   timeline['world'],timeline['elapsed_ms'],audio_lookup)
                state=timeline['state']
                if (actor_timeline.get('trace_only') or not state['alive'] or not state['visible']
                        or timeline['world'] and state['class'].startswith(('CActorSound','CActorForce','CActorRegion'))):
                    return dict(base,view='actor_trace',actor_timeline=timeline,engine_rendered=False)
                if (animation or state['anims']) and effect_activation is None and state.get('class') in ('CActorBeamSimple','CActorBeamStandard','CActorSplat'):
                    effect_activation='actor'
                if not animation and state['anims']:
                    animation=list(state['anims'].values())[-1]['clip'].replace(',',' ')
            actor=actor_event(root,target[6:],actor_terms,dependencies,state)
            if timeline:
                actor.update(scope='local_timeline',timeline=timeline)
            target=actor['target']
        elif actor_terms is not None or actor_timeline is not None:
            raise SC2Error('invalid_graph','actor_terms requires actor:<ID>')
        found = search([path,shared],ctx,target,None,component,'all',100,0,True,locale)
        selected = found['effective']
        if component and found['total']==1:
            selected = found['items'][0]
        if not selected:
            raise SC2Error('ambiguous_asset','Choose a single indexed provider',matches=found['total'])
        texture_issues={}
        def lookup(name):
            from .graph_render import texture_candidates, texture_provider
            for candidate in texture_candidates(name):
                match=search([path,shared],ctx,candidate,None,None,'all',100,0,True,locale or ctx.get('locale'))
                if not ctx['complete'] or match['truncated']:
                    texture_issues[name]='incomplete_context'
                    return None
                if name.lower().endswith('.m3a'):
                    return match['effective']
                if any(item['active'] for item in match['items']):
                    provider=texture_provider(match['items'],locale or ctx.get('locale'))
                    if not provider:
                        texture_issues[name]='ambiguous_active'
                    return provider
                if match['items']:
                    texture_issues[name]='inactive_only'
            texture_issues.setdefault(name,'not_indexed_for_locale')
            return None
        result = image_preview(service.state,root,install,info,selected,lookup=lookup,
                               animation=animation,fps=fps,team_color=team_color,cancel=cancel,animation_source=animation_source,
                                replacement=actor.get('replace') if actor else None,material_slot=material_slot,actor_state=state,effect_activation=effect_activation)
        if actor:
            result['actor_preview']=actor
        remember_official(models,selected,result,base['official']['generation'])
        if result.get('view') in ('material_preview','skeletal_preview'):
            from collections import Counter
            result['manifest_path']=str(Path(result['path']).with_suffix('.json'))
            result['texture_issues']={k:v for k,v in texture_issues.items()
                                      if result['texture_sources'].get(k,{}).get('status')!='readable'}
            result['clip_options']=[dict(name=c['name'],selector='#'+str(c['index']))
                                    for c in result['sequence_list']]
            result['material_count']=len(result['material_table']['slots'])
            result['texture_count']=len(result['texture_sources'])
            result['bone_count']=len(result.get('bones',[]))
            result['observation_counts']=dict(Counter(i['reason'] for i in result.get('observations',[])))
            result['unresolved_textures']=[name for name,ev in result['texture_sources'].items()
                                           if ev['status']!='readable']
            for key in ('sections','observations','material_table','materials','bones',
                        'literal_resource_references','texture_sources','textures','attachments','sequence_list'):
                result.pop(key,None)
    elif action in ('search','resolve') and kind!='object':
        result = search([path,shared],ctx,query if action=='search' else target,kind,
                        component,scope,limit,offset,action=='resolve',locale)
    else:
        with closing(connect(catalog_file(root))) as db:
            attach_official(db, WORKSPACE)
            if action=='examples':
                result = examples(db,query,limit,offset)
            elif action=='search':
                db.execute('attach database ? as localgraph',(path.as_uri()+'?mode=ro',))
                filters = {'project':"source_class='local_mod'",'active':"source_class!='reference_export'",
                           'reference':"source_class='reference_export'",'official':"file like '%/reference/casc/%'",
                           'all':'1'}
                term = TERMS.get(query,query).lower()
                rows = db.execute(f"""select distinct node_id,source_class,source_name,tag from definitions
                        where {filters[scope]} and (instr(lower(node_id),?) or node_id in
                        (select id from localgraph.names where instr(lower(label),?) and (? is null or locale=?)))
                        and instr(lower(source_name),?) order by node_id,source_name limit ? offset ?""",
                        (term,query.lower(),locale,locale,(component or '').lower(),limit+1,offset)).fetchall()
                result = dict(items=list(map(dict,rows[:limit])),truncated=len(rows)>limit)
            else:
                db.execute('attach database ? as localgraph',(path.as_uri()+'?mode=ro',))
                if models.is_file():
                    active=active_components(ctx)
                    db.execute('attach database ? as modelgraph',(models.as_uri()+'?mode=ro',))
                    db.create_function('current_generation',0,lambda:base['official']['generation'])
                    db.create_function('active_class',1,lambda c:'active_component_dependency' if c in active else 'reference_export')
                result = walk(db,target,direction,depth,scope,limit,offset,gui=True,official_models=models.is_file())
    return dict(base,**result)
