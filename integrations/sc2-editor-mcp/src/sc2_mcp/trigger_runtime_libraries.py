"""Prevent CGame auto-loading a second copy of a fully regenerated GUI library.

Only the new runtime assembly is changed. Catalog-only dependency libraries and
official libraries supplied as external Galaxy includes keep their registration.
"""
import re
import xml.etree.ElementTree as ET

from .catalog import CatalogSession, _case_path
from .errors import SC2Error
from .storage import digest
from . import agent_bridge  # Register the workspace-owned component reader.


def plan(target, compiled_libraries):
    ids = sorted({entry['id'] for entry in compiled_libraries})
    result = {'schema': 1, 'compiled_ids': ids, 'entries': [], 'inputs': {}}
    if not ids:
        return result
    from sc2_components import component_path
    order = target.graph['loading_order']
    paths = order.get('components', []) if isinstance(order, dict) else order
    roots = [component_path(p) for p in paths]
    session = CatalogSession(roots, catalogs=['Game'])
    result['inputs'] = session.file_fingerprints()
    if 'Dflt' not in session.object_ids('Game'):
        return result
    inspected = session.inspect('Game', 'Dflt')
    if any(w['code'] in {'missing_catalog_parent', 'catalog_class_changed'} for w in inspected['warnings']):
        raise SC2Error('trigger_library_registry_unsupported', 'CGame library inheritance is incomplete')
    rows = {}
    for field, value in inspected['fields'].items():
        if not field.startswith('TriggerLibs'):
            continue
        match = re.fullmatch(r'TriggerLibs\[(\d+)\]\.(Id|IncludePath)', field)
        if not match:
            raise SC2Error('trigger_library_registry_unsupported', 'Unsupported CGame TriggerLibs field', field=field)
        rows.setdefault(int(match[1]), {})[match[2]] = value
    for index, row in sorted(rows.items()):
        library = row.get('Id', {}).get('value')
        if library in ids:
            result['entries'].append({'index': index, 'id': library,
                                      'source': row['Id']['source'],
                                      'include_path': row.get('IncludePath', {}).get('value')})
    return result


def verify(target, compiled_libraries, expected):
    if plan(target, compiled_libraries) != expected:
        raise SC2Error('galaxy_build_stale', 'CGame library registration changed; regenerate')


def apply_to_assembly(assembly, registry):
    """Patch the native typed Game catalog; retain unrelated fields and indices.

    B98370 does not reliably apply a new manifest-only catalog alongside an
    existing typed GameData.xml. The same removals in that typed file are
    accepted; do not rely on a private appended include for this operation.
    """
    entries = registry['entries']
    if not entries:
        return []
    base = _case_path(assembly, 'Base.SC2Data') or assembly / 'Base.SC2Data'
    base.mkdir(parents=True, exist_ok=True)
    manifest = _case_path(base, 'GameData.xml') or base / 'GameData.xml'
    if manifest.is_file():
        if ET.parse(manifest).getroot().tag != 'Includes':
            raise SC2Error('trigger_library_manifest_unsupported', 'Runtime library overlay requires an Includes manifest', path=str(manifest))
    data = _case_path(base, 'GameData') or base / 'GameData'
    data.mkdir(parents=True, exist_ok=True)
    typed = _case_path(data, 'GameData.xml') or data / 'GameData.xml'
    if typed.is_file():
        tree = ET.parse(typed)
        if tree.getroot().tag != 'Catalog':
            raise SC2Error('trigger_library_manifest_unsupported', 'Typed GameData must be a Catalog', path=str(typed))
    else:
        tree = ET.ElementTree(ET.Element('Catalog'))
    games = tree.getroot().findall("CGame[@id='Dflt']")
    if len(games)>1:
        raise SC2Error('trigger_library_registry_unsupported', 'Duplicate local CGame Dflt definitions')
    game = games[0] if games else ET.SubElement(tree.getroot(), 'CGame', id='Dflt')
    for entry in entries:
        ET.SubElement(game, 'TriggerLibs', index=str(entry['index']), removed='1')
    tree.write(typed, encoding='utf-8', xml_declaration=True)
    changed = [typed]
    listing = assembly / 'ComponentList.SC2Components'
    components = ET.parse(listing)
    declared = components.getroot().findall("DataComponent[@Type='gada']")
    if len(declared) > 1 or any((e.text or '').strip() != 'GameData' for e in declared):
        raise SC2Error('trigger_library_manifest_unsupported', 'Unknown GameData component declaration')
    if not declared:
        ET.SubElement(components.getroot(), 'DataComponent', Type='gada').text = 'GameData'
        components.write(listing, encoding='utf-8', xml_declaration=True)
        changed.append(listing)
    return [{'path': p.relative_to(assembly).as_posix(), 'sha256': digest(p.read_bytes())} for p in changed]
