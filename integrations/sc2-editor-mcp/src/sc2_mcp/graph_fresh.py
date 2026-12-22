"""Cheap inventory guard for read-only index lookups. No authority for source modifications."""
import hashlib
import json
import os
from pathlib import Path
from .source_context import (_context_id, _find_install_component, _find_local_dependency,
                             PARSER_VERSION, RULES_VERSION)
from .storage import write_json
from .errors import SC2Error


def selection(service,project_id,record):
    file=service.state/'source-selections'/(project_id+'.json')
    h=hashlib.sha256(file.read_bytes() if file.exists() else b'')
    h.update(json.dumps(record,sort_keys=True,default=str).encode())
    # A copied pointer can have identical registration bytes but a different
    # workspace, active build or newly published default snapshot.
    from . import agent_bridge
    from sc2_official import default_cache
    _, options = service._source_options(record)
    h.update(json.dumps(options, sort_keys=True, default=str).encode())
    if options.get('installation'):
        install = Path(options['installation'])
        if (install / '.build.info').is_file():
            try:
                cache = Path(options['official_cache']) if options.get('official_cache') else default_cache(install)
                h.update(str(cache).encode())
                h.update((install / '.build.info').read_bytes())
                h.update(bytes([(cache / 'official-cache.json').is_file()]))
            except (ValueError, OSError) as exc:
                raise SC2Error('official_cache_invalid', str(exc), installation=str(install)) from exc
    return h.hexdigest()


def query_context(service, project_id, record, local):
    """Validate implicit graph reads independently of explicit, strict contexts."""
    key = selection(service, project_id, record)
    pointer = service.state / 'sc2graph' / ('source-' + project_id + '.json')
    try:
        saved = json.loads(pointer.read_bytes())
        if saved['selection'] == key:
            return service.source_context(project_id, saved['context'], _graph_scan=True)
    except (OSError, KeyError, TypeError, ValueError):
        pass
    except SC2Error as exc:
        if exc.code not in {'source_context_missing', 'source_context_stale',
                            'invalid_source_context', 'source_context_mismatch'}:
            raise
    # Existing resource indexes may predate the independent Galaxy pointer.
    prior = cached(service, project_id, record, local)
    if prior:
        try:
            ctx = service.source_context(project_id, prior['source_context_id'], _graph_scan=True)
        except SC2Error as exc:
            if exc.code != 'source_context_stale':
                raise
            ctx = None
    else:
        ctx = None
    if ctx is None:
        ctx = service.prepare_dependencies(project_id, _graph_scan=True)
    if key == selection(service, project_id, record):
        write_json(pointer, dict(selection=key, context=ctx['source_context_id']))
    return ctx


def fingerprint(ctx):
    records=[]
    for root in ctx['inventories']:
        def visit(folder):
            with os.scandir(folder) as entries:
                for item in entries:
                    if item.is_symlink() or getattr(item,'is_junction',lambda:False)():
                        raise ValueError('link in inventory')
                    if item.is_dir(follow_symlinks=False):
                        visit(item.path)
                    else:
                        st=item.stat(follow_symlinks=False)
                        records.append((item.path,st.st_size,st.st_mtime_ns))
        visit(root)
    covered={p for p,_,_ in records}
    for path in ctx['fingerprints']:
        if path not in covered:
            st=os.stat(path)
            records.append((path,st.st_size,st.st_mtime_ns))
    for check in ctx.get('resolution_checks',[]):
        found=_find_local_dependency(check['relative'],Path(check['origin']),[Path(p) for p in ctx['search_roots']])
        if found is None:
            found,_=_find_install_component(check['relative'],Path(ctx['build']['installation']) if ctx.get('build') else None)
        if (str(found) if found else None)!=check['selected']:
            raise ValueError('dependency changed')
    build=ctx.get('build')
    if build:
        for file,field in [(Path(build['installation'])/'.build.info','build_info_sha256'),
                           (Path(build['build_config']),'build_config_sha256')]:
            if hashlib.sha256(file.read_bytes()).hexdigest()!=build[field]:
                raise ValueError('build changed')
    return hashlib.sha256(json.dumps(sorted(records)).encode()).hexdigest()


def cached(service,project_id,record,local):
    try:
        ctx_id=local['context']
        if len(ctx_id)!=64 or any(ch not in '0123456789abcdef' for ch in ctx_id):
            return None
        token=json.loads((service.state/'sc2graph'/f'{ctx_id}.json').read_text('utf8'))
        if token['selection']!=selection(service,project_id,record) or token['generation']!=local['generation']:
            return None
        data=json.loads((service.state/'source-contexts'/f'{ctx_id}.json').read_text('utf8'))
        ctx=data['context']
        if (data['project_id']==project_id and ctx['root']==record['root'] and
                ctx_id==ctx['source_context_id']==_context_id(ctx) and
                ctx['parser_version']==PARSER_VERSION and ctx['rules_version']==RULES_VERSION and
                token['fingerprint']==fingerprint(ctx)):
            return ctx
    except (KeyError,TypeError,ValueError,OSError):
        pass
    return None


def remember(service,project_id,record,ctx,local,before):
    try:
        stamp=fingerprint(ctx)
    except (OSError,ValueError):
        return
    if stamp!=before:
        raise ValueError('Project changed during graph refresh')
    target=service.state/'sc2graph'/(ctx['source_context_id']+'.json')
    target.parent.mkdir(parents=True,exist_ok=True)
    write_json(target,dict(generation=local['generation'],selection=selection(service,project_id,record),
                           fingerprint=stamp))
