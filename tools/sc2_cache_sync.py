"""Merge build-bound official requirements without sharing project activation."""
import json
import re

from sc2_official import MANIFEST, OfficialCache, default_cache, file_digest, identity, snapshot


def historical_components(install, destination):
    """Old builds supply logical requirements only, never bytes or dependency evidence."""
    if destination != default_cache(install) or not destination.parent.is_dir():
        return set()
    info = identity(install)
    required = set()
    for directory in destination.parent.iterdir():
        if directory == destination or not re.fullmatch('[0-9a-f]{32}', directory.name):
            continue
        path = directory / MANIFEST
        if not path.is_file() or path.resolve() != path.absolute():
            continue
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or not isinstance(data.get('identity'), dict):
            raise ValueError('Invalid previous official manifest: ' + str(path))
        source = data['identity']
        if (source.get('install_id') != info['install_id'] or source.get('install') != info['install']
                or source.get('build_key') != directory.name or data.get('status') != 'complete'
                or data.get('problems') or data.get('version') not in (1, 2, 3)):
            continue
        components = data.get('components')
        if not isinstance(components, dict) or not components:
            raise ValueError('Missing previous official coverage: ' + str(path))
        for name in components:
            if (not name.startswith(('campaigns/', 'mods/')) or not name.endswith(('.sc2mod', '.sc2campaign'))
                    or any(part in ('', '.', '..') for part in name.split('/')) or ':' in name or '\\' in name):
                raise ValueError('Invalid previous official component: ' + name)
        required.update(components)
    return required


def missing_coverage(target, mods, destination):
    """Read only the target's local dependency declarations and coverage headers."""
    from sc2_dependencies import build_dependency_graph
    data = json.loads((destination / MANIFEST).read_bytes())
    if (not isinstance(data, dict) or data.get('identity') != identity(mods.parent)
            or data.get('status') != 'complete' or not isinstance(data.get('components'), dict)
            or not data['components'] or data.get('problems')):
        raise ValueError('Official cache identity or completeness mismatch')
    required = historical_components(mods.parent, destination)
    graph = build_dependency_graph(target, mods, official_cache=False)
    for edge in graph['edges']:
        if edge.get('file_path') and not edge.get('exists'):
            required.add(edge['file_path'].replace('\\', '/').lower())
    return sorted(required.difference(data['components']))


class IncrementalReader:
    """Enumerate live CASC on every sync. Only verified same-build leaves can hit."""
    def __init__(self, reader, verified):
        self.reader = reader
        self.verified = verified
        self.reused = 0
        self.reads = 0

    def names(self):
        return self.reader.names()

    def read(self, name):
        if name in self.verified:
            self.reused += 1
            return self.verified[name]
        self.reads += 1
        return self.reader.read(name)


def collect(reader, targets, mods, destination, info, dll, *, allow_partial=False):
    install = mods.parent
    if identity(install) != info:
        raise ValueError('Installation changed before official sync')
    previous = None
    required = historical_components(install, destination)
    verified = {}
    if (destination / MANIFEST).is_file():
        header = json.loads((destination / MANIFEST).read_bytes())
        if not isinstance(header, dict):
            raise ValueError('Invalid official manifest')
        if header.get('status') != 'partial' or not allow_partial:
            cache = OfficialCache(destination, install, retain_payload=True)
            previous = cache.data
            required.update(previous['components'])
            if previous.get('dll', {}).get('sha256') == file_digest(dll):
                verified = {previous['files'][k]['casc_path']: raw for k, raw in cache.payload.items()}
    incremental = IncrementalReader(reader, verified)
    contents, files = snapshot(incremental, targets[0], mods, allow_partial=allow_partial,
                               additional_targets=targets[1:], retained=required)
    if identity(install) != info:
        raise ValueError('Installation changed during official sync')
    if previous and not contents['problems']:
        lost = previous['files'].keys() - files.keys()
        if lost:
            raise ValueError('Refusing to drop previously verified files: ' + ', '.join(sorted(lost)[:5]))
        # Keep source attribution stable when alternating between projects.
        contents['local_components'] = sorted(set(previous.get('local_components', ()))
                                               | set(contents['local_components']))
    unchanged = bool(previous and previous.get('version') == 3
                     and incremental.reused == len(files) == len(previous['files'])
                     and all(previous.get(k) == v for k, v in contents.items()))
    return contents, files, dict(reused_files=incremental.reused, casc_reads=incremental.reads,
                                 retained_components=sorted(required), unchanged=unchanged)
