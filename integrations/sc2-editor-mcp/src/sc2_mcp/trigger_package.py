"""Compile-output packaging into NEW runtime artifacts, never project sources."""
from __future__ import annotations
import json
from pathlib import Path
import re
import uuid
from . import archives
from .agent_bridge import project_runtime
from .errors import SC2Error
from .storage import digest, guard_absolute_path, write_json
from .trigger_pipeline import _check_manifest, controlled_files, target_for
from runtime_storage import discard_stage, output_directory, use_build


def merge_bank_preloads(path, requested):
    import xml.etree.ElementTree as ET
    try:
        banks=ET.fromstring(path.read_bytes()) if path.is_file() else ET.Element('BankList')
    except ET.ParseError as exc:
        raise SC2Error('offline_bank_list_invalid','invalid BankList XML',path=str(path)) from exc
    if banks.tag!='BankList':
        raise SC2Error('offline_bank_list_invalid','expected BankList root',path=str(path))
    existing={(b.get('Name'),b.get('Player')) for b in banks.findall('Bank')}
    for name,player in requested:
        if (name,player) not in existing:
            ET.SubElement(banks,'Bank',Name=name,Player=player)
            existing.add((name,player))
    path.write_bytes(ET.tostring(banks,encoding='utf-8',xml_declaration=True))


def package_build(service,project_id,build_id,installation=None,product="s2_cn"):
    record,root=service.record(project_id)
    from .dependencies import decode_declarations
    from .shell import header_dependencies
    info=decode_declarations((root/'DocumentInfo').read_bytes())
    header=root/'DocumentHeader'
    if not header.is_file() or header_dependencies(header.read_bytes())['values']!=info:
        raise SC2Error('offline_shell_mismatch','DocumentInfo and DocumentHeader dependencies differ; synchronize via dependency tools before packaging')
    if not re.fullmatch('[0-9a-f]{32}',build_id):raise SC2Error('galaxy_build_invalid','invalid build ID')
    runtime=getattr(service,'runtime_root',None) or project_runtime(root)
    folder=guard_absolute_path(runtime/'galaxy-builds'/build_id)
    with use_build(root, folder):
        return _package(service, project_id, build_id, installation, product, record, root, folder)


def _package(service, project_id, build_id, installation, product, record, root, folder):
    runtime = folder.parent.parent
    manifest=json.loads((folder/'manifest.json').read_text('utf-8'))
    marker=manifest.get('runtime_marker')
    if not marker or not re.fullmatch('GUI_OFFLINE_EXEC_[0-9a-f]{12}',marker):
        raise SC2Error('offline_runtime_proof_required','generate with runtime_probe=true before packaging')
    if manifest.get('native_supplements') and not manifest.get('compile_only_files'):
        raise SC2Error('offline_legacy_native_context','regenerate: legacy build emits GUI-derived native declarations at runtime')
    from .sc2_compiler_validation import PASSED, RESTRICTED
    checked=_check_manifest(service, project_id, record, root, folder/'manifest.json',recover=True)
    validation=checked['validation']
    restricted=(checked['status']==RESTRICTED and validation['restricted']
                and validation['baseline']==PASSED and validation['missing'] and not validation['blocking'])
    if checked['status']!=PASSED and not restricted:
        raise SC2Error('offline_compile_failed','build has compiler errors',diagnostics=checked['diagnostics'])
    if root.suffix.lower()!='.sc2map':raise SC2Error('offline_map_required','runtime artifact requires an explicit map shell')
    output=guard_absolute_path(runtime/'galaxy-runtime'/uuid.uuid4().hex[:12])
    if output.is_relative_to(root):raise SC2Error('unsafe_build_root','runtime package must be outside source')
    deferred = bool(manifest.get('runtime_smoke'))
    with output_directory(root, output, build_id=build_id, defer=deferred):
        result = _assemble(service, project_id, build_id, installation, product, root, output, manifest, marker, checked)
        if not deferred:
            discard_stage(output/'assembly')
        return result


def _assemble(service, project_id, build_id, installation, product, root, output, manifest, marker, checked):
    from .dependencies import decode_declarations
    from .shell import header_dependencies
    assembly=output/'assembly';assembly.mkdir(parents=True,exist_ok=False)
    entries,_=archives._collect_export_members(root)
    source_hashes={};excluded=[]
    for relative,path in entries:
        if path.name.casefold()=='mapscript.galaxy' or re.fullmatch(r'Lib[0-9A-Fa-f]{8}(?:_h)?\.galaxy',path.name,re.I):
            excluded.append(relative);continue
        raw=path.read_bytes();source_hashes[relative]=digest(raw)
        target=assembly/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
    code=manifest['files'][manifest['entry']].encode('utf-8')
    if header_dependencies((assembly/'DocumentHeader').read_bytes())['values']!=decode_declarations((assembly/'DocumentInfo').read_bytes()):
        raise SC2Error('offline_shell_mismatch','assembly DocumentHeader dependencies differ from DocumentInfo')
    # This is an automatically emitted build artifact. The original map's
    # generated file is neither opened for writing nor passed to transactions.
    (assembly/'MapScript.galaxy').write_bytes(code)
    for virtual,text in manifest['files'].items():
        if virtual==manifest['entry'] or virtual in manifest['scripts'] or virtual in manifest.get('compile_only_files',[]):continue
        relative=archives._validate_member_name(virtual)
        p=assembly/relative
        if p.exists() and p.read_bytes()!=text.encode('utf-8'):
            raise SC2Error('offline_virtual_collision','private compiler file collides with source',path=relative)
        p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8')
    if manifest.get('runtime_smoke') or manifest.get('bank_preloads'):
        from .offline_test import probe_identity
        bank_list=assembly/'BankList.xml'
        requested=[(item['name'],str(item['player'])) for item in manifest.get('bank_preloads',[])]
        if manifest.get('runtime_smoke'):
            requested.append(('SC2MCPProbe_'+probe_identity(marker.removeprefix('GUI_OFFLINE_EXEC_')),'1'))
        merge_bank_preloads(bank_list,requested)
    from . import trigger_runtime_libraries
    library_overrides=trigger_runtime_libraries.apply_to_assembly(assembly,manifest['library_runtime'])
    artifact=output/('GuiOffline_'+build_id[:12]+'.SC2Map')
    exported=archives.export_archive(assembly,artifact)
    verified=next((f for f in exported['files'] if f['path'].casefold()=='mapscript.galaxy'),None)
    if not verified or verified['sha256']!=digest(code):
        raise SC2Error('offline_entry_mismatch','MPQ entry differs from compiler output')
    for relative,expected in source_hashes.items():
        if digest((root/relative).read_bytes())!=expected:
            raise SC2Error('offline_source_changed','source changed during packaging',path=relative)
    current=target_for(root,record=service.record(project_id)[0],generation_context=manifest.get('context_overrides',{}))
    trigger_runtime_libraries.verify(current,manifest['compiled_libraries'],manifest['library_runtime'])
    _,scripts=controlled_files(current,skip_generated=True)
    from .generation_context import capability_fingerprint
    if (current.problems or current.inputs!=manifest['inputs'] or scripts!=manifest['scripts']
            or current.context_fingerprint!=manifest['context_fingerprint']
            or capability_fingerprint()!=manifest['capability_fingerprint']):
        raise SC2Error('offline_source_changed','dependency inputs changed during packaging')
    result={'schema':2,'status':checked['status'],'validation':checked['validation'],
            'project_id':project_id,'build_id':build_id,
            'generation_context':manifest['generation_context'],'context_fingerprint':manifest['context_fingerprint'],
            'capability_fingerprint':manifest['capability_fingerprint'],
            'archive':str(artifact),'archive_sha256':digest(artifact.read_bytes()),
            'entry_sha256':digest(code),'runtime_marker':marker,'verified_archive':exported,
            'source':str(root),'source_hashes':source_hashes,'excluded_editor_outputs':excluded,
            'library_autoload_overrides':library_overrides,'suppressed_library_registrations':manifest['library_runtime']['entries'],
            'compile_only_files':manifest.get('compile_only_files',[]),'engine_abi_verified':False,
            'source_generated_files_modified':False,'packaged_runtime_passed':False}
    if installation:
        from .editor import build_launch_command
        plan=build_launch_command(artifact,Path(installation),'test',product)
        # Fixed, validated local paths only. Refuse cmd expansion characters.
        if any(any(c in str(arg) for c in '%!\r\n&|<>^') for arg in [*plan['argv'],plan['cwd']]):
            raise SC2Error('unsafe_launcher_path','launcher paths contain cmd expansion characters')
        launcher=output/'RunOfflineTest.cmd'
        from .editor import write_test_launcher
        write_test_launcher(launcher, artifact, Path(installation), product)
        result['launcher']=str(launcher);result['launch_plan']=plan
    write_json(output/'runtime-package.json',result)
    return result
