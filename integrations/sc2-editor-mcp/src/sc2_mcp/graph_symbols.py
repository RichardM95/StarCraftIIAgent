"""Versioned Galaxy binding evidence from the shared static frontend."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from .agent_bridge import WORKSPACE, runtime_location
from .assets import _files
from .errors import SC2Error
from .galaxy_frontend import check_files
from .graph_store import connect, meta, publish


def collect(root, context):
    files, sources, entries = {}, {}, []
    for folder in [root, *(Path(x) for x in reversed(context['roots']) if Path(x)!=root)]:
        if folder.name.lower().endswith('.sc2data'):
            continue
        for rel,path in _files(folder, suffix='.galaxy'):
            name = re.sub('^base\\.sc2data/','',rel.lower())
            if name in files:
                continue
            files[name] = path.read_text('utf-8-sig')
            sources[name] = str(path)
            if folder==root:
                entries.append(name)
    if not entries:
        raise SC2Error('graph_no_scripts','No project Galaxy input')
    entry = 'mapscript.galaxy'
    if entry not in entries:
        entry = '__graph_scope__.galaxy'
        if entry in files:
            raise SC2Error('graph_collision','Reserved analysis entry already exists')
        files[entry] = ''.join('include '+json.dumps(n[:-7])+'\n'
                               for n in sorted(entries,key=lambda p:not p.endswith('_h.galaxy')))
    return files, sources, entry


def _symbol_record(row, info):
    """Restore the public evidence object only for rows on the requested page."""
    if 'symbol_sources' not in info:
        return json.loads(row['row'])
    name, role, owner, target, file, line, column, caller, dest, dl, dc, kind = row
    item = dict(file=file, line=line, column=column, name=name, role=role)
    if role != 'include':
        if caller is not None:
            item['caller'] = caller
        if owner is not None:
            item['owner'] = owner
        if target is not None:
            item.update(target=target, definition=dict(file=dest, line=dl, column=dc), kind=kind)
        item['bound'] = target is not None
    item['source'] = info['symbol_sources'].get(file)
    item['generated'] = bool(re.fullmatch(r'(MapScript|Lib[^/]+)\.galaxy', file, re.I))
    return item


def _write_symbols(db, result, info, sources, build_id):
    if not db.in_transaction:
        db.execute('BEGIN')
    if 'symbolRowsV1' in result and not build_id:
        info['symbol_sources'] = sources
        db.execute('''create table symbols(name text not null, role text not null, owner text, target text,
                      file text not null, line integer not null, col integer not null, caller text,
                      dest text, dest_line integer, dest_col integer, kind integer)''')
        rows = (r for r in result['symbolRowsV1'] if r[4] != '__graph_scope__.galaxy')
        db.executemany('insert into symbols values(?,?,?,?,?,?,?,?,?,?,?,?)', rows)
    else:
        # GUI build records include source maps. Older frontends also return objects.
        db.execute('create table symbols(name text,role text,owner text,target text,row text)')
        def objects():
            for item in result['symbols']:
                file = item['file']
                if file == '__graph_scope__.galaxy':
                    continue
                item['source'] = sources.get(file)
                item['generated'] = bool(build_id or re.fullmatch(r'(MapScript|Lib[^/]+)\.galaxy',file,re.I))
                yield item['name'],item['role'],item.get('owner'),item.get('target'),json.dumps(item)
        db.executemany('insert into symbols values(?,?,?,?,?)', objects())
    # Full edge indexes let SQLite combine both directions of the recursive OR.
    for column in ('name','owner','target'):
        db.execute(f'create index symbol_{column} on symbols({column})')


def query_symbols(service, project_id, root, ctx, query, trace, limit, offset, depth, build_id, role):
    if not 1<=depth<=10:
        raise SC2Error('invalid_graph','Depth must be 1–10')
    from .graph_project import core, symbol_writer
    runtime = runtime_location(root)
    unified = core(runtime, root)
    path = unified or runtime/'sc2graph'/'symbols.sqlite'
    try:
        info = meta(path, 'symbol_manifest') if unified else meta(path)
        if not isinstance(info, dict) or not isinstance(info.get('key'), str):
            info = {}
    except (sqlite3.DatabaseError, ValueError, TypeError):
        # The database is disposable. Publish only after a successful rebuild.
        info = {}
    binding = None
    if build_id:
        from .trigger_pipeline import check_build
        result = check_build(service,project_id,build_id,graph_symbols=True)
        signature = [build_id,result['inputs'],result['capability_fingerprint']]
        key = hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
        sources = {}
    else:
        bridge = WORKSPACE/'integrations/galaxy-frontend/dist/bridge.mjs'
        bridge_hash = hashlib.sha256(bridge.read_bytes()).hexdigest()
        # Only a full source context covers every Galaxy input. Lightweight
        # callers without inventories must still collect and hash their files.
        inventories = ctx.get('inventories', {})
        if str(root) in inventories and all(p in inventories for p in ctx['roots']
                                           if not p.lower().endswith('.sc2data')):
            binding = [2,ctx['source_context_id'],bridge_hash]
        if binding and info.get('binding') == binding:
            key = info['key']
        else:
            files,sources,entry = collect(root,ctx)
            signature = [2,ctx['source_context_id'],sources,files,bridge_hash]
            key = hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
    if info.get('key')!=key:
        if not build_id:
            from .graph_reuse import native_declarations
            declarations=[]
            if 'triggerlibs/natives.galaxy' in files:
                supplement = native_declarations(service, project_id, root, files)
                if supplement:
                    declarations.append('agent_native_supplement.galaxy')
                    files[declarations[0]]=supplement
            result = check_files(files,entry,declarations=declarations,symbols=True,symbol_rows=True)
        if 'symbols' not in result and (build_id or 'symbolRowsV1' not in result):
            raise SC2Error('graph_frontend_old','Rebuild Galaxy frontend')
        info = dict(key=key,binding=binding,diagnostics=result['diagnostics'][:10],status=result['status'],
                    files=result['files'],frontend=result['frontend'])
        with (symbol_writer(path, info) if unified else publish(path,info,None)) as db:
            _write_symbols(db, result, info, sources, build_id)
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        if unified:
            selected = db.execute("SELECT value FROM symbol_manifest").fetchone()
            if not selected or json.loads(selected[0]).get("key") != key:
                raise SC2Error("graph_changed", "Symbol generation changed while opening query")
        if trace:
            # Keep the small frontier outermost. Unary + excludes the broad
            # role index from SQLite's choices so both edge indexes can be used.
            sql = """with recursive reach(id,n) as (
                select target,0 from symbols where name=?1 and target is not null
                union select case when s.owner=r.id then s.target else s.owner end,r.n+1
                from reach r cross join symbols s on s.owner=r.id or s.target=r.id
                where +s.role='call' and r.n+1<?2 limit 10000)
                select distinct s.* from symbols s where +s.role='call' and
                (s.name=?1 or s.owner in (select id from reach) or s.target in (select id from reach))
                order by s.rowid"""
            args = [query,depth]
        else:
            sql = "select * from symbols where instr(name,?)>0 and (? is null or role=?)"
            args = [query,role,role]
        rows = [_symbol_record(r, info) for r in db.execute(sql+' limit ? offset ?',(*args,limit+1,offset))]
    return dict(items=rows[:limit],truncated=len(rows)>limit,coverage='static_galaxy',
                source_context_id=ctx['source_context_id'],status=info['status'],frontend=info['frontend'],
                diagnostics=info['diagnostics'],index_key=key,build_id=build_id,
                dynamic_calls_verified=False,engine_abi_verified=False)
