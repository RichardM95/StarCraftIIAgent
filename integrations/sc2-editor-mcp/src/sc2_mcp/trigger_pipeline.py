"""Shared CLI/MCP orchestration; generated artifacts never enter source transactions."""
from __future__ import annotations
import json
from pathlib import Path
import re
import uuid
from .agent_bridge import root as workspace, project_runtime
from runtime_storage import matching_build, output_directory, use_build
from .errors import SC2Error
from .storage import safe_path, digest, write_json, guard_absolute_path
from .trigger_writer import plan_write, validate_editor_library_layout
from .trigger_codegen import Generator
from .sc2_compiler import check_files
from .generation_context import resolve_context, fingerprint as context_fingerprint, capability_fingerprint


def target_for(root, mods_dir=None, *, record=None, generation_context=None, _native_only=False,
               _native_inputs_only=False, _documents=None, _inventory_only=False):
    from sc2_triggers import Target
    resolved=resolve_context(root,mods_dir,record=record,overrides=generation_context)
    target=Target(root,Path(resolved['mods_dir']),Path(resolved['campaigns_dir']) if resolved.get('campaigns_dir') else None,
                  official_cache=Path(resolved['official_cache']) if resolved.get('official_cache') else None,
                  installation=Path(resolved['installation']) if resolved.get('installation') else None,
                  _native_only=_native_only, _native_inputs_only=_native_inputs_only, _documents=_documents, _inventory_only=_inventory_only)
    target.generation_context=resolved
    target.context_fingerprint=context_fingerprint(resolved)
    return target


def audit_candidate(root, changes, locale, gui_mode, gui_reason, documents=None):
    from xml.etree import ElementTree as ET
    from sc2_gui_audit import audit, localized_names
    try:
        if documents is None:
            original = ET.parse(safe_path(root, 'Triggers')).getroot()
            candidate = ET.fromstring(changes['Triggers']) if 'Triggers' in changes else original
        else:
            original, candidate = documents
        safe_path(root, f'{locale}.SC2Data/LocalizedData/TriggerStrings.txt')
        report = audit(candidate, original, names=localized_names(root, locale, changes),
                       mode=gui_mode, reason=gui_reason)
    except (ValueError, ET.ParseError) as exc:
        raise SC2Error('trigger_gui_invalid', str(exc)) from exc
    if report['blocked']:
        raise SC2Error('trigger_gui_policy', 'GUI policy rejected custom script', gui_audit=report)
    return report


def write(service,project_id,operations,expected_sha256=None,locale='zhCN',mods_dir=None,
          gui_mode='prefer',gui_reason=None):
    report_data = {}
    def plan(root,roots,context):
        from sc2_triggers import Document, check
        changes=plan_write(root,operations,expected_sha256,locale)
        if not changes:
            report_data.update(audit_candidate(root, changes, locale, gui_mode, gui_reason))
            return {}
        target=target_for(root,mods_dir,record=service.record(project_id)[0])
        # Overlay the candidate in the same dependency-aware checker, without disk writes.
        old=next((d for d in target.documents if d.path==root/'Triggers'),None)
        if old is None:raise SC2Error('trigger_source_missing','registered Triggers source required')
        new=Document(old.path,raw=changes.get('Triggers',old.path.read_bytes()))
        validate_editor_library_layout(new.root)
        report_data.update(audit_candidate(root, changes, locale, gui_mode, gui_reason, (old.root, new.root)))
        target.documents=[new if d is old else d for d in target.documents]
        for key,providers in list(target.providers.items()):
            target.providers[key]=[(d,e) for d,e in providers if d is not old]
        for key,e in new.elements.items():
            target.providers[('' if key[0] else str(new.path),*key)].append((new,e))
        report=check(target)
        if report['errors']:raise SC2Error('trigger_validation_failed','candidate GUI validation failed',diagnostics=report['errors'])
        return changes
    result = service.prepare_domain(project_id,'trigger_write',plan)
    return {**result, 'gui_audit': report_data}


def controlled_files(target, skip_generated=False):
    """Resolve each virtual script once, from highest component priority to lowest."""
    paths = {}
    # nodes is discovery order, not precedence. Core loads first, the map
    # last. Keep original paths for case-sensitive and archive readers.
    loading = target.graph.get('loading_order', {})
    order = loading.get('components', []) if isinstance(loading, dict) else loading
    priority = {str(p).casefold(): i for i, p in enumerate(order)}
    dependencies = [Path(node['path']) for node in target.graph['nodes'].values()
                    if str(node['path']).casefold() != str(target.path).casefold()]
    dependencies.sort(key=lambda p: priority.get(str(p).casefold(), -1), reverse=True)
    components = [target.path, *dependencies]
    from sc2_components import component_path
    for component in components:
        component=component_path(component)
        for path in sorted(component.rglob('*.galaxy')):
            relative=path.relative_to(component).as_posix()
            if skip_generated and (path.name.casefold()=='mapscript.galaxy' or re.fullmatch(r'Lib[0-9A-Fa-f]{8}(?:_h)?\.galaxy',path.name,re.I)):
                continue
            if relative.casefold().startswith('base.sc2data/'):relative=relative[len('Base.SC2Data/'):]
            if any(p.casefold() in {'publish','_codex_backups','.git'} for p in Path(relative).parts):continue
            virtual=relative.lower()
            paths.setdefault(virtual, path)

    def read(path):
        raw = path.read_bytes()
        return raw.decode('utf-8-sig'), {'path': str(path), 'sha256': digest(raw)}

    # Select providers before scheduling reads. Consume in virtual path order
    # and keep virtual archive readers on their owner thread.
    native = type(Path())
    if skip_generated and len(paths) >= 32 and all(type(p) is native for p in paths.values()):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(read, paths.values()))
    else:
        rows = list(map(read, paths.values()))
    files, sources = {}, {}
    for virtual, (text, evidence) in zip(paths, rows):
        files[virtual], sources[virtual] = text, evidence
    return files, sources


def registered_include_headers(target, files, *, catalog_only=False):
    """Only registered, include-only GUI CustomScript declarations supply headers."""
    found=[]
    for document in target.documents:
        if catalog_only and document.component!=target.path:
            continue
        containers=[(document.root.find('Root'),'')]
        containers.extend((x.find('Root'),x.get('Id','')) for x in document.root.findall('Library'))
        seen=set()
        while containers:
            node,library=containers.pop()
            if node is None:continue
            for ref in node.findall('Item'):
                key=(ref.get('Library',library),ref.get('Type'),ref.get('Id'))
                if key in seen:continue
                seen.add(key);element=document.elements.get(key)
                if element is None or element.find('Disabled') is not None:continue
                if key[1]=='Category':containers.append((element,key[0]))
                elif key[1]=='CustomScript':
                    code=element.findtext('ScriptCode','')
                    lines=[s.strip() for s in code.splitlines() if s.strip()]
                    includes=[re.fullmatch(r'include\s+"([^"\r\n]+)"',s) for s in lines]
                    if not lines or not all(includes):continue
                    for match in includes:
                        path=match.group(1).replace('\\','/').lower().removesuffix('.galaxy')+'.galaxy'
                        if path not in files:raise SC2Error('trigger_include_missing','registered GUI include missing',path=path)
                        if path not in found:found.append(path)
    return found


def missing_natives(files):
    names={'DataTableInstanceSetInt','DataTableInstanceGetInt','UnitSetInfoButtonTooltip',
           'UnitClearInfoButtonTooltip','StringToDateTime','UnitLootDropPoint',
           'CutsceneShow','CutsceneFade','PlayerOptionOverride',
           'EventPlayerEffectUsedUnitImpact','EventUnitSpentVitalAmount','UnitAbilityAdd',
           'TriggerAddEventUnitSpendVital','TransmissionSendForPlayerSelect'}
    from .script import _strip_comments_strings
    declared=set()
    for text in files.values():
        # Masking only replaces characters with spaces. It cannot introduce
        # a native identifier absent from the original text.
        if not any(name in text for name in names):
            continue
        masked,_=_strip_comments_strings(text)
        declared.update(re.findall(r'(?m)^\s*(?!return\b)(?:native\s+)?\w+\s+(\w+)\s*\(',masked))
    return names - declared


def native_supplement(target, files, *, missing=None):
    """GUI-derived typing for known gaps, ONLY for static analysis.

    DataTableInstance is int in the same build's generated NativeLib wrappers.
    GUI types do not establish engine ABI. Never emit these into a runtime entry.
    No unknown symbol or arbitrary GUI native is synthesized into a declaration.
    """
    names = missing_natives(files) if missing is None else missing
    lines=[];evidence=[]
    def typ(element,tag,document,key,default=None):
        child=element.find(tag+'/Type');value=child.get('Value') if child is not None else default
        if value=='preset':
            ref=element.find(tag+'/TypeElement')
            if ref is None or ref.get('Type')!='Preset':
                raise SC2Error('native_supplement_unsupported','official preset TypeElement is required')
            _,preset=target.resolve((ref.get('Library',key[0]),'Preset',ref.get('Id')),document)
            base=preset.find('BaseType');value=base.get('Value') if base is not None else None
        value={'gamelink':'string','datatable':'int','gameoption':'string','gameoptionvalue':'string',
               'transmission':'int','portrait':'int','modelanim':'string'}.get(value,value)
        if value not in {'void','int','string','text','unit','unitref','trigger','point','datetime','bool','fixed','color','playergroup','transmissionsource','soundlink'}:
            raise SC2Error('native_supplement_unsupported','unsupported official native signature',type=value)
        return value
    for d in target.documents:
        if d.standard!='Ntve':continue
        for key,e in d.elements.items():
            name=e.findtext('Identifier')
            if key[1]!='FunctionDef' or name not in names:continue
            if e.find('FlagNative') is None:raise SC2Error('native_supplement_unsupported','official binding is not native')
            args=[]
            for i,ref in enumerate(e.findall('Parameter')):
                pd,p=target.resolve((ref.get('Library',key[0]),ref.get('Type'),ref.get('Id')),d)
                parameter_type=typ(p,'ParameterType',pd,key)
                if parameter_type=='unit' and p.find('ParamFlagReference') is not None:
                    parameter_type='unitref'
                args.append(parameter_type+' p'+str(i))
            if e.find('FlagEvent') is not None:
                args.insert(0,'trigger t')
            lines.append('native '+typ(e,'ReturnType',d,key,'void')+' '+name+'('+', '.join(args)+');')
            evidence.append({'path':str(d.path),'sha256':d.sha256,'node':list(key),'name':name,
                             'scope':'GUI-derived static typing only; engine ABI unverified'})
    return '\n'.join(lines)+'\n',evidence


def generation_context(target, *, catalog_only=False, _controlled=None):
    """One source-bound script namespace for both coverage and production builds."""
    files,sources=_controlled or controlled_files(target,skip_generated=True)
    external=[];official_headers=[];official_init=[]
    loading=target.graph.get('loading_order',{})
    ordered=loading.get('components',[]) if isinstance(loading,dict) else loading
    order={str(p).casefold():i for i,p in enumerate(ordered)}
    for d in sorted(target.documents,key=lambda d:order.get(str(d.component).casefold(),0)):
        meta=target.graph['nodes'].get(str(d.component).casefold(),{})
        if not catalog_only and d.standard and d.standard!='Ntve' and meta.get('origin')=='casc':
            relative=d.path.relative_to(d.component).as_posix().lower()
            if relative.startswith('base.sc2data/'):relative=relative[len('base.sc2data/'):]
            script=str(Path(relative).with_suffix('.galaxy')).replace('\\','/')
            if script not in files:raise SC2Error('trigger_official_script_missing','official GUI library requires matching generated Galaxy',library=d.standard)
            external.append(d.standard);official_headers.append(script)
            official_init.append('lib'+d.standard+'_InitLib();')
    # Core natives are engine-provided declarations, not GUI-generated wrappers.
    headers=[p for p in ('triggerlibs/natives_missing.galaxy','triggerlibs/nativelib.galaxy') if p in files]+official_headers
    headers.extend(p for p in registered_include_headers(target,files,catalog_only=catalog_only) if p not in headers)
    from .trigger_bindings import Bindings
    supplement,evidence=native_supplement(target,files)
    # The same compile-only context must be available while binding GUI calls.
    # It is deliberately absent from runtime include headers.
    binding_files=dict(files)
    binding_headers=list(headers)
    if evidence:
        binding_files['agent_native_supplement.galaxy']=supplement
        binding_headers.append('agent_native_supplement.galaxy')
    bindings=Bindings(target,binding_files,binding_headers)
    return files,sources,external,headers,official_init,bindings


def tactical_call_sites(files):
    """Type-check only the reviewed Core call sites, never put these in the map."""
    from hashlib import sha256
    expected = {
        'triggerlibs/tactical/tactterrai.galaxy': '6ac9d254b4d48aeaf9b421326c6c7ac193d6607647ae4d220b9d62f24b3e4e2f',
        'triggerlibs/tactical/tactprotai.galaxy': '77c03eac4bc41e6b76087b89f2f69e3b29ca673fb92b3c12176c3a9a1c9c8314',
    }
    for path, expected_hash in expected.items():
        raw = files.get(path, '').encode('utf-8')
        if not any(sha256(prefix + raw).hexdigest() == expected_hash for prefix in (b'', b'\xef\xbb\xbf')):
            return ''
    # Call-site types from build 98370. These are not an engine ABI declaration.
    groups = {
        'int p, string link': ('Ghost','NukeEffect','Cloak','NukeAbilLink','CloakAbilLink'),
        'int p, fixed value': ('CloakRegenRate','CloakCost'),
        'int p, int value': ('NukeCastTime',),
        'int p, fixed a, fixed b': ('Damage','RadiusClose','RadiusMedium','RadiusFar'),
    }
    names = {'AISetNuke'+name: args for args, suffixes in groups.items() for name in suffixes}
    names['AISetFilterEnergy'] = 'aifilter filter, int minimum, int maximum'
    # Don't let local code rely on missing globals from the tactical library.
    pattern = re.compile(r'\b('+'|'.join(names)+r')\s*\(')
    if any(pattern.search(text) for path, text in files.items() if path not in expected):
        return ''
    return ''.join(f'native void {name}({args});\n' for name,args in names.items())


def assemble_generated(target, generated, files, headers, official_init):
    """One in-memory entry assembly for coverage checks and production builds."""
    entry='agentgenerated.galaxy'
    supplement,evidence=native_supplement(target,files)
    if evidence:
        files['agent_native_supplement.galaxy']=supplement
    prefix=''.join('include '+json.dumps(p[:-7])+'\n' for p in headers)
    if 'triggerlibs/nativelib.galaxy' in headers:
        generated['source']=generated['source'].replace('void InitMap() {','void InitMap() {\n'+'\n'.join(['libNtve_InitLib();']+official_init),1)
    offset=len(headers)
    for m in generated['source_map']:m['start']+=offset;m['end']+=offset
    files[entry]=prefix+generated['source']
    if any(r.get('kind') == 'CustomAI' for r in generated.get('resource_inputs',{}).values()):
        tactical = tactical_call_sites(files)
        if tactical:
            files['agent_native_supplement.galaxy'] = supplement + '\n' + tactical
            evidence.append({'name':'Core tactical AI', 'scope':'98370 reviewed call sites; compile only'})
    return evidence


def external_probe_triggers(target, source):
    """Type explicitly referenced published dependency triggers, without re-emitting them.

    Catalog-only probes retain the game's dependency scripts. A GUI trigger handle
    therefore needs its published header for static typing, not a second runtime
    declaration or initialization. Missing/stale interfaces remain errors.
    """
    from sc2_components import component_path
    from sc2_triggers import ref_key
    from .script import _strip_comments_strings
    generator=Generator(target,catalog_only=True)
    masked,_=_strip_comments_strings(source)
    declarations={};evidence=[];resources={}
    for document in target.documents:
        if document.component!=target.path:continue
        for owner,element in document.elements.items():
            for ref in element.findall('ValueElement'):
                if ref.get('Type')!='Trigger':continue
                key=ref_key(ref,owner)
                foreign,trigger=target.resolve(key,document)
                if foreign.component==target.path:continue
                symbol=generator.symbol(foreign,key)
                if not re.search(r'\b'+re.escape(symbol)+r'\b',masked) or symbol in declarations:continue
                component=component_path(foreign.component)
                candidates=[p for p in component.rglob('*.galaxy')
                            if p.name.casefold()==('Lib'+key[0]+'_h.galaxy').casefold()]
                if len(candidates)!=1:
                    raise SC2Error('probe_external_trigger_unverified','published dependency trigger header is missing or ambiguous',node=list(key))
                header=candidates[0];raw=header.read_bytes()
                clean,_=_strip_comments_strings(raw.decode('utf-8-sig'))
                if not re.search(r'(?m)^\s*trigger\s+'+re.escape(symbol)+r'\s*;',clean):
                    raise SC2Error('probe_external_trigger_unverified','published dependency trigger does not match GUI identity',node=list(key),path=str(header))
                declarations[symbol]='trigger '+symbol+';'
                resources[str(header)]={'sha256':digest(raw)}
                evidence.append({'node':list(key),'symbol':symbol,'path':str(header),'sha256':digest(raw),
                                 'scope':'published dependency trigger; compile-only declaration'})
    return ('\n'.join(declarations.values())+'\n' if declarations else ''),evidence,resources


def generate(service,project_id,mods_dir=None,runtime_probe=False, sample_seconds=5, runtime_smoke=False,
             gameplay_probe=None, catalog_only=False):
    record,root=service.record(project_id)
    if catalog_only and root.suffix.casefold()!='.sc2map':
        raise SC2Error('catalog_probe_map_required','Catalog-only trigger generation requires an explicit map.')
    target=target_for(root,mods_dir,record=record)
    original_inputs=dict(target.inputs)
    capability=capability_fingerprint()
    files,sources,external,headers,official_init,bindings=generation_context(target,catalog_only=catalog_only)
    proof_token=uuid.uuid4().hex[:12] if runtime_probe else None
    entry='agentgenerated.galaxy'
    generator = Generator(target, external, bindings, catalog_only=catalog_only)
    # Keep executable generation local to the owning service. Always reconstruct
    # the registration schedule, declarations, runtime probes and manifest.
    import os
    fragments = None
    if (not catalog_only and hasattr(service, '__dict__')
            and os.getenv('SC2_COMPILER_CACHE') != 'off' and os.getenv('SC2_COMPILER_SERVICE') != '0'):
        from .trigger_fragments import Fragments
        fragments = Fragments(target, sources, capability, getattr(service, '_trigger_fragments', None))
        generator.fragments = fragments
    generated = generator.generate(proof_token=proof_token, sample_seconds=sample_seconds,
                                   runtime_smoke=runtime_smoke, gameplay_probe=gameplay_probe)
    evidence=assemble_generated(target,generated,files,headers,official_init)
    external_evidence=[]
    if catalog_only:
        declarations,external_evidence,interface_inputs=external_probe_triggers(target,generated['source'])
        if declarations:files['agent_external_probe_triggers.galaxy']=declarations
        generated['resource_inputs'].update(interface_inputs)
    from . import trigger_runtime_libraries
    compiled_libraries=generated['compiled_libraries']
    library_runtime=trigger_runtime_libraries.plan(target,compiled_libraries)
    generated['resource_inputs'].update({p:{'sha256':sha} for p,sha in library_runtime['inputs'].items()})
    verify_generation_inputs(target,original_inputs,sources,generated['resource_inputs'])
    trigger_runtime_libraries.verify(target,compiled_libraries,library_runtime)
    folder=guard_absolute_path((getattr(service,'runtime_root',None) or project_runtime(root))/'galaxy-builds'/uuid.uuid4().hex)
    if folder.is_relative_to(root):raise SC2Error('unsafe_build_root','build artifacts cannot be in source')
    manifest={'schema':2,'project_id':project_id,'root':str(root),'entry':entry,'complete':True,'mods_dir':str(target.graph['mods_dir']),
              'generation_context':target.generation_context,'context_fingerprint':target.context_fingerprint,
              'capability_fingerprint':capability,'context_overrides':{'mods_dir':str(Path(mods_dir).resolve())} if mods_dir is not None else {},
              'inputs':target.inputs,'scripts':sources,'source_map':generated['source_map'],'resources':generated['resource_inputs'],
              'files':files,'native_supplements':evidence,'script_collection':'gui_inputs',
              'used_mappings':generated['used_mappings'],
              'generation_scope':'catalog_only' if catalog_only else 'active_dependency_closure',
              'skipped_declarations':generated['skipped_declarations'],
              'bank_preloads':generated['bank_preloads'],
              'compiled_libraries':compiled_libraries,'library_runtime':library_runtime,
              'mapping_inventory':{'declared_names':len(bindings.index),'active_files':sorted(bindings.active),
                                   'aliases':bindings.aliases,'unresolved_definitions':bindings.unresolved},
              'compile_only_files':(['agent_native_supplement.galaxy'] if evidence else [])+
                                   (['agent_external_probe_triggers.galaxy'] if external_evidence else []),
              'external_probe_triggers':external_evidence,
              'runtime_marker':'GUI_OFFLINE_EXEC_'+proof_token if proof_token else None,
              'runtime_smoke':runtime_smoke,'status':'generated; compiler check pending'}
    if catalog_only:
        manifest['script_scope']='catalog_only'
    if capability_fingerprint()!=capability:
        raise SC2Error('galaxy_build_stale','generator capability changed during generation; regenerate')
    if context_fingerprint(resolve_context(root,mods_dir,record=service.record(project_id)[0]))!=target.context_fingerprint:
        raise SC2Error('galaxy_build_stale','project generation context changed during generation; regenerate')
    previous = matching_build(root, folder.parent, manifest)
    if previous:
        folder = previous
    else:
        with output_directory(root, folder):
            write_json(folder/'manifest.json',manifest)
            (folder/'AgentGenerated.galaxy').write_text(files[entry],encoding='utf-8')
    result={'build_id':folder.name,'manifest':str(folder/'manifest.json'),'complete':True,
            'generation_context':target.generation_context,'context_fingerprint':target.context_fingerprint,'capability_fingerprint':capability,
            'status':manifest['status'],'runtime_marker':manifest['runtime_marker']}
    if fragments and not generator.resource_inputs:
        service._trigger_fragments = fragments.finish()
    if catalog_only:
        result['script_scope']='catalog_only'
    return result


def verify_generation_inputs(target, inputs, scripts, resources):
    """Reject concurrent source edits before publishing an otherwise complete build."""
    from sc2_components import component_path
    target.refresh()
    _, current_scripts=controlled_files(target,skip_generated=True)
    if target.problems or target.inputs!=inputs or current_scripts!=scripts:
        raise SC2Error('trigger_inputs_changed','GUI or script inputs changed during generation')
    for path,record in resources.items():
        file=component_path(path)
        if not file.is_file() or digest(file.read_bytes())!=record['sha256']:
            raise SC2Error('trigger_inputs_changed','resource input changed during generation',path=path)


def check_build(service,project_id,build_id,*,graph_symbols=False):
    record,root=service.record(project_id)
    if not re.fullmatch('[0-9a-f]{32}',build_id):raise SC2Error('galaxy_build_invalid','invalid build ID')
    p=guard_absolute_path((getattr(service,'runtime_root',None) or project_runtime(root))/'galaxy-builds'/build_id/'manifest.json')
    with use_build(root, p.parent):
        return _check_manifest(service, project_id, record, root, p,graph_symbols=graph_symbols)


def compiler_libraries(root, sources, graph=None):
    """Keep local scripts in the hashed input set, outside the Blizzard catalog."""
    local_data = {Path(node['path']) / 'Base.SC2Data'
                  for node in (graph or {}).get('nodes', {}).values()
                  if node.get('origin') == 'local' and Path(node['path']).suffix.lower() == '.sc2mod'}

    def local(key, path):
        if re.fullmatch(r'lib[0-9a-f]{8}(?:_h)?\.galaxy', key):
            return path.parent in local_data and path.name.lower() == key
        return (root.suffix.lower() == '.sc2map' and path == root / key
                and (key == 'mapscript.galaxy' or key.startswith('scripts/')
                     or re.fullmatch(r'ai[0-9a-f]{8}\.galaxy', key)))

    return {k: v for k, v in sources.items() if not local(k, Path(v['path']))}


def _check_manifest(service, project_id, record, root, p,*,graph_symbols=False,recover=False):
    manifest=json.loads(p.read_text('utf-8'))
    if manifest['root']!=str(root) or manifest.get('project_id')!=project_id or not manifest['complete']:raise SC2Error('galaxy_build_invalid','incomplete or foreign build')
    if not all(manifest.get(k) for k in ('generation_context','context_fingerprint','capability_fingerprint')):
        raise SC2Error('galaxy_build_stale','legacy build lacks identity evidence; regenerate')
    if manifest['capability_fingerprint']!=capability_fingerprint():
        raise SC2Error('galaxy_build_stale','generator capability changed; regenerate')
    current=target_for(root,record=record,generation_context=manifest.get('context_overrides',{}))
    from . import trigger_runtime_libraries
    trigger_runtime_libraries.verify(current,manifest['compiled_libraries'],manifest['library_runtime'])
    if current.context_fingerprint!=manifest['context_fingerprint']:
        raise SC2Error('galaxy_build_stale','project generation context changed; regenerate')
    from sc2_components import component_path
    for path,record in manifest.get('resources',{}).items():
        if not component_path(path).is_file() or digest(component_path(path).read_bytes())!=record['sha256']:
            raise SC2Error('galaxy_build_stale','resource input changed',path=path)
    for path,record in manifest['inputs'].items():
        if digest(component_path(path).read_bytes())!=record['sha256']:raise SC2Error('galaxy_build_stale','GUI input changed',path=path)
    for record in manifest['scripts'].values():
        if digest(component_path(record['path']).read_bytes())!=record['sha256']:raise SC2Error('galaxy_build_stale','script input changed',path=record['path'])
    _,sources=controlled_files(current,skip_generated=manifest.get('script_collection')=='gui_inputs')
    if current.problems or current.inputs!=manifest['inputs'] or sources!=manifest['scripts']:
        raise SC2Error('galaxy_build_stale','dependency or script inventory changed')
    libraries = compiler_libraries(root, sources, current.graph)
    result=check_files(manifest['files'],manifest['entry'],manifest['source_map'],
                       declarations=manifest.get('compile_only_files',()),symbols=graph_symbols,recover=recover,resident=True,
                       context=(current.context_fingerprint,current.generation_context,libraries)
                       if manifest.get('generation_scope')=='active_dependency_closure' else None)
    result.update(generation_context=current.generation_context,context_fingerprint=current.context_fingerprint,
                  capability_fingerprint=manifest['capability_fingerprint'])
    current.refresh()
    for path,record in manifest.get('resources',{}).items():
        if not component_path(path).is_file() or digest(component_path(path).read_bytes())!=record['sha256']:
            raise SC2Error('galaxy_build_stale','resource input changed during check',path=path)
    _,after=controlled_files(current,skip_generated=manifest.get('script_collection')=='gui_inputs')
    resolved=resolve_context(root,record=service.record(project_id)[0],overrides=manifest.get('context_overrides',{}))
    if context_fingerprint(resolved)!=manifest['context_fingerprint'] or capability_fingerprint()!=manifest['capability_fingerprint']:
        raise SC2Error('galaxy_build_stale','context or capability changed during check')
    if current.problems or current.inputs!=manifest['inputs'] or after!=manifest['scripts']:
        raise SC2Error('galaxy_build_stale','input changed during check')
    trigger_runtime_libraries.verify(current,manifest['compiled_libraries'],manifest['library_runtime'])
    write_json(p.parent/'check.json',result)
    return result


def check_source(service,project_id,entry,mods_dir=None):
    record,root=service.record(project_id)
    path=safe_path(root,entry)
    if path.suffix.lower()!='.galaxy' or not path.is_file():raise SC2Error('galaxy_entry_missing','entry must be a project Galaxy file')
    target=target_for(root,mods_dir,record=record)
    if target.problems:raise SC2Error('galaxy_dependencies_incomplete','dependency evidence incomplete',diagnostics=target.problems)
    files,sources=controlled_files(target)
    virtual=path.relative_to(root).as_posix().lower()
    if virtual.startswith('base.sc2data/'):virtual=virtual[len('base.sc2data/'):]
    context = None
    if virtual not in sources or Path(sources[virtual]['path']) != path:
        raise SC2Error('galaxy_entry_shadowed','resolved script differs from requested entry',entry=entry)
    if ((root.suffix.lower() == '.sc2map' and virtual == 'mapscript.galaxy')
            or (root.suffix.lower() == '.sc2mod' and path.parent == root / 'Base.SC2Data'
                and re.fullmatch(r'lib[0-9a-f]{8}\.galaxy', virtual))):
        context = (target.context_fingerprint, target.generation_context, compiler_libraries(root,sources,target.graph))
    result=check_files(files,virtual,context=context,resident=True)
    target.refresh()
    _,after=controlled_files(target)
    if target.problems or sources!=after:raise SC2Error('galaxy_build_stale','input changed during check')
    return result
