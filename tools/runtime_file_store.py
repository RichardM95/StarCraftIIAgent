"""Immutable compressed file objects and complete, independently readable snapshots."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from runtime_inventory import guard
import runtime_storage as rs
from runtime_archives import require, safe_name, sha, RESERVE

FORMAT = 'files-v1'


def blob(root, key):
    require(re.fullmatch('[0-9a-f]{64}', key), 'invalid_file_digest')
    return root / 'blobs' / key[:2] / (key + '.blob')


def read_blob(path, key, size, target=None):
    with zipfile.ZipFile(guard(path)) as packed:
        require(packed.namelist() == ['data'] and packed.getinfo('data').file_size == size,
                'file_size_mismatch')
        with packed.open('data') as src:
            if target is None:
                checksum = hashlib.file_digest(src, 'sha256').hexdigest()
            else:
                with target.open('xb') as out:
                    shutil.copyfileobj(src, out, 1024**2)
                checksum = sha(target)
    require(checksum == key, 'file_checksum_mismatch')


def add_file(root, key, size, stream):
    path = guard(blob(root, key))
    path.parent.mkdir(parents=True, exist_ok=True)
    method = getattr(zipfile, 'ZIP_ZSTANDARD', zipfile.ZIP_DEFLATED)
    if shutil.disk_usage(path.parent).free < RESERVE + size:
        raise OSError('insufficient_archive_space')
    with path.open('xb') as out:
        with zipfile.ZipFile(out, 'w', method, compresslevel=3) as packed:
            with packed.open('data', 'w', force_zip64=True) as dest:
                shutil.copyfileobj(stream, dest, 1024**2)
        out.flush()
        os.fsync(out.fileno())
    read_blob(path, key, size)
    return path.stat().st_size


def manifest(path, checksum, historical):
    with guard(path).open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == checksum, 'archive_checksum_changed')
        stream.seek(0)
        with zipfile.ZipFile(stream) as bundle:
            name = 'task.json' if historical else 'files.json'
            for info in bundle.infolist():
                safe_name(info)
            require(bundle.namelist() == [name], 'invalid_manifest')
            raw = bundle.read(name)
    data = json.loads(raw)
    if historical:
        require(hashlib.sha256(raw).hexdigest() == historical['metadata_sha256'] and
                data['record']['id'] == historical['id'], 'metadata_mismatch')
    entries = data['entries']
    require(isinstance(entries, dict), 'invalid_file_list')
    seen = set()
    for rel, meta in entries.items():
        if rel == '.' and historical:
            continue
        require(safe_name(zipfile.ZipInfo(rel)) == rel and rel.casefold() not in seen,
                'unsafe_member')
        seen.add(rel.casefold())
        if not meta['directory']:
            require(isinstance(meta['size'], int) and meta['size'] >= 0 and
                    re.fullmatch('[a-f0-9]{64}', meta['sha256']), 'invalid_file_entry')
    return entries


def entries_for(row):
    saved = rs.read(Path(row['receipt']))
    return manifest(row['archive'], row['sha256'], saved if row['kind'] == 'historical' else None)


def references(row):
    if row.get('format') != FORMAT:
        return Counter()
    return Counter(v['sha256'] for v in entries_for(row).values() if not v['directory'])


def check(row, target=None):
    entries = entries_for(row)
    root = Path(row['object_root'])
    saved = rs.read(Path(row['receipt']))
    if target:
        size = sum(e['size'] for e in entries.values() if not e['directory'])
        require(shutil.disk_usage(target).free >= size + RESERVE, 'insufficient_restore_space')
    h = hashlib.sha256()
    for name, meta in entries.items():
        if name == '.':
            continue
        dest = guard(target / name) if target else None
        h.update((name + ('/' if meta['directory'] else '')).encode('utf8') + b'\0')
        if meta['directory']:
            if dest:
                dest.mkdir(parents=True, exist_ok=True)
            continue
        if dest:
            dest.parent.mkdir(parents=True, exist_ok=True)
        key = meta['sha256']
        h.update(key.encode('ascii'))
        read_blob(blob(root, key), key, meta['size'], dest)
    if row['kind'] == 'shared':
        require(h.hexdigest() == saved['payload'] and rs.OWNER not in entries, 'payload_mismatch')
        if target:
            rs.write(target / rs.OWNER, row['id'])
    else:
        require(entries[rs.OWNER]['sha256'] == hashlib.sha256(json.dumps(row['id']).encode()).hexdigest(),
                'owner_mismatch')
    if target:
        for name, meta in sorted(entries.items(), key=lambda pair: -len(Path(pair[0]).parts)):
            if 'mtime' in meta:
                t = saved.get('times', {}).get(name, meta['mtime'])
                os.utime(guard(target / name), ns=(t, t))


def write_manifest(path, raw, historical=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as out:
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as packed:
            packed.writestr('task.json' if historical else 'files.json', raw)
        out.flush()
        os.fsync(out.fileno())


def encode(path, root, candidate, budget):
    from runtime_idle import members
    entries = {}
    pending = {}
    stage = candidate.parent
    for member, name in members(path):
        if name == rs.OWNER:
            continue
        info = member.stat()
        if name.endswith('/'):
            entries[name[:-1]] = dict(directory=True, mtime=info.st_mtime_ns)
            continue
        key = sha(member)
        entries[name] = dict(directory=False, mtime=info.st_mtime_ns, size=info.st_size, sha256=key)
        if key in pending:
            continue
        dest = guard(blob(root, key))
        if dest.exists():
            read_blob(dest, key, info.st_size)
        else:
            with member.open('rb') as src:
                budget -= add_file(stage, key, info.st_size, src)
            require(budget >= 0, 'archive_quota_exceeded')
            pending[key] = dest
    write_manifest(candidate, json.dumps(dict(entries=entries), separators=(',', ':')).encode())
    require(manifest(candidate, sha(candidate), None) == entries, 'manifest_mismatch')
    require(candidate.stat().st_size <= budget, 'archive_quota_exceeded')
    return pending


def track_new(rollback, path):
    def identity():
        info = guard(path).stat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)

    created = identity()

    def undo():
        if created[1] and created[-1] == 1 and path.exists() and identity() == created:
            path.unlink()

    rollback.callback(undo)


def publish(candidate, archive, pending, rollback):
    for key, dest in pending.items():
        guard(dest.parent).mkdir(parents=True, exist_ok=True)
        require(not dest.exists(), 'object_conflict')
        blob(candidate.parent, key).rename(dest)
        track_new(rollback, dest)
    require(not archive.exists(), 'payload_conflict')
    candidate.rename(archive)
    track_new(rollback, archive)


def convert(row, origin, stage):
    from runtime_archives import check_bundle
    path = Path(row['archive'])
    receipt = Path(row['receipt'])
    saved = rs.read(receipt)
    dest = guard(stage / path.relative_to(origin))
    result = guard(stage / receipt.relative_to(origin))
    result.parent.mkdir(parents=True, exist_ok=True)
    check_bundle(row)
    historical = row['kind'] == 'historical'
    if row.get('format') == FORMAT:
        for key in references(row):
            obj = blob(stage, key)
            if not obj.exists():
                obj.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(guard(blob(origin, key)), obj)
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
    elif not dest.exists():
        with zipfile.ZipFile(path) as bundle:
            if historical:
                raw = bundle.read('task.json')
                entries = json.loads(raw)['entries']
            else:
                entries = {}
                for info in bundle.infolist():
                    name = safe_name(info)
                    item = entries[name] = dict(directory=info.is_dir())
                    if not info.is_dir():
                        with bundle.open(info) as source:
                            item.update(sha256=hashlib.file_digest(source, 'sha256').hexdigest(),
                                        size=info.file_size)
                raw = json.dumps(dict(entries=entries), separators=(',', ':')).encode()
            for name, item in entries.items():
                if item['directory'] or blob(stage, item['sha256']).exists():
                    continue
                with bundle.open(('files/' if historical else '') + name) as source:
                    add_file(stage, item['sha256'], item['size'], source)
            write_manifest(dest, raw, historical)
    field = 'archive_sha256' if historical else 'sha256'
    saved.update(format=FORMAT, original_sha256=saved[field])
    saved[field] = sha(dest)
    if historical:
        saved['archive_bytes'] = dest.stat().st_size
        retired = rs.read(path.with_suffix('.retired.json'))
        if retired and retired['id'] == row['id'] and retired[field] == row['sha256']:
            rs.write(dest.with_suffix('.retired.json'), dict(retired, archive_sha256=saved[field]))
    rs.write(result, saved)


def compact(store, project, destination):
    """Build a new library. Keep every original in place until separately reviewed."""
    from runtime_archives import destination_guard, inventory, publish_directory
    target = destination_guard(store, project, destination)
    before = inventory(store, project)
    require(before['rows'] and not before['errors'] and not before['untracked'], 'incomplete_inventory')
    origin = Path(before['root'])
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / 'library'
        for row in before['rows']:
            with store.lease(row['id']):
                convert(row, origin, stage)
        after = inventory(store, project, verify=True, library=stage)
        require(not after['errors'] and not after['untracked'] and
                [r['key'] for r in after['rows']] == [r['key'] for r in before['rows']],
                'conversion_verification_failed')
        with store.lock():
            require(inventory(store, project) == before, 'archive_inventory_changed')
            publish_directory(stage, target)
    return dict(library=str(target), count=after['count'], before_bytes=before['bytes'],
                after_bytes=after['bytes'], saved_bytes=before['bytes'] - after['bytes'],
                unique_files=after['unique_files'], file_instances=after['file_instances'])
