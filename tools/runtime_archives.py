"""Project archive accounting, verified extraction and explicit cold storage cleanup."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import uuid
import zipfile

from runtime_inventory import guard, linked
import runtime_storage as rs

LIMIT = 16 * 1024**3
RESERVE = 64 * 1024**2


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def project_folder(store, project):
    root = store.base.parent
    return guard(root.with_name(root.name + '-data') / 'archives' / rs.slug(Path(project).stem))


def sha(path):
    with guard(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def archive_path(folder, saved):
    if 'payload' in saved:
        key = saved['payload']
        require(re.fullmatch('[0-9a-f]{64}', key), 'bad_payload')
        return guard(folder.parent.parent / 'objects' / key / 'payload.zip')
    return guard(folder / (uuid.UUID(saved['version']).hex + '.zip'))


def read_entry(root, receipt):
    data = rs.read(receipt)
    parts = receipt.relative_to(root).parts
    if len(parts) == 2 and re.fullmatch(r'\d{8}-\d{4}', parts[0]):
        token = data['id']
        require(receipt.name == data['name'] + '.verified.json', 'legacy_receipt')
        archive = guard(receipt.with_suffix('').with_suffix('.zip'))
        checksum = data['archive_sha256']
        key = token
        kind = 'historical'
    else:
        require(len(parts) == 3 and parts[0] == 'idle', 'unknown_receipt')
        token = data['item']['id']
        require(token == parts[1] and data['item']['kind'] == 'task', 'wrong_task')
        version = uuid.UUID(data['version']).hex
        require(parts[2] in ('verified.json', version + '.verified.json'), 'bad_version')
        key = token + '-' + version
        archive = archive_path(receipt.parent, data)
        checksum = data['sha256']
        kind = 'shared' if 'payload' in data else 'idle'
    require(re.fullmatch('[a-f0-9]{32}', token) and re.fullmatch('[a-f0-9]{64}', checksum), 'bad_id')
    require(archive.is_relative_to(root) and archive.is_file(), 'missing_archive')
    return dict(key=key, id=token, kind=kind, archive=str(archive), receipt=str(receipt),
                sha256=checksum, bytes=archive.stat().st_size)


def inventory(store, project, *, verify=False):
    root = project_folder(store, project)
    rows, errors, files = [], [], {}
    stack = [root] if root.exists() else []
    seen = set()
    while stack:
        folder = stack.pop()
        try:
            entries = list(folder.iterdir())
        except OSError as exc:
            errors.append(str(exc))
            continue
        for path in entries:
            try:
                info = path.lstat()
                require(not linked(info), 'linked_entry')
                if stat.S_ISDIR(info.st_mode):
                    stack.append(path)
                    continue
                require(stat.S_ISREG(info.st_mode), 'special_entry')
                identity = (info.st_dev, info.st_ino) if info.st_ino else path
                files[path] = 0 if identity in seen else info.st_size
                seen.add(identity)
                if path.name == 'verified.json' or path.name.endswith('.verified.json'):
                    row = read_entry(root, path)
                    if verify:
                        check_bundle(row)
                        row['verified'] = True
                    rows.append(row)
            except (OSError, KeyError, TypeError, ValueError, AttributeError, zipfile.BadZipFile,
                    RuntimeError, EOFError) as exc:
                errors.append(f'{path}: {exc}')
    refs = Counter(Path(r['archive']) for r in rows)
    unknown = [str(p) for p in files if p.suffix.lower() == '.zip' and p not in refs]
    size = sum(files.values())
    status = ('over' if size > LIMIT else 'warning' if size * 5 >= LIMIT * 4
              else 'unknown' if errors or unknown else 'ok')
    return dict(root=str(root), bytes=size, limit_bytes=LIMIT, pressure=status,
                remaining_bytes=max(0, LIMIT - size), count=len(rows), payloads=len(refs),
                zip_bytes=sum(n for p, n in files.items() if p.suffix.lower() == '.zip'),
                shared_savings=sum(r['bytes'] for r in rows) - sum(files.get(p, 0) for p in refs),
                untracked=unknown, errors=errors, rows=sorted(rows, key=lambda r: r['key']))


def summary(store, project):
    try:
        report = inventory(store, project)
    except (ValueError, OSError) as exc:
        return dict(pressure='unknown', errors=[str(exc)])
    return {k: v for k, v in report.items() if k != 'rows'}


def payload_key(path):
    from runtime_idle import members
    h = hashlib.sha256()
    for member, name in members(path):
        if name == rs.OWNER:
            continue
        h.update(name.encode('utf8') + b'\0')
        if not name.endswith('/'):
            h.update(sha(member).encode('ascii'))
    return h.hexdigest()


def save(store, item, snapshot, path, folder, previous):
    from runtime_idle import members, verify, idle_snapshot
    require((path / rs.OWNER).read_bytes() == json.dumps(item['id']).encode(), 'invalid_marker')
    report = inventory(store, item['project'])
    require(not report['errors'], 'incomplete_archive_inventory')
    key = payload_key(path)
    data = dict(item=item, snapshot=snapshot, version=uuid.uuid4().hex, payload=key)
    archive = archive_path(folder, data)
    receipt = folder / 'verified.json'
    extra = len(json.dumps(data, ensure_ascii=False, indent=2).encode()) + 128
    require(report['remaining_bytes'] >= extra, 'archive_quota_exceeded')
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        checksum = verify(path, archive, shared=True)
        require(any(r['archive'] == str(archive) and r['sha256'] == checksum for r in report['rows']),
                'unverified_existing_payload')
    else:
        if shutil.disk_usage(folder).free < snapshot['bytes'] + RESERVE:
            raise OSError('insufficient_archive_space')
        with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
            candidate = Path(tmp) / 'candidate.zip'
            with zipfile.ZipFile(candidate, 'x', zipfile.ZIP_DEFLATED, compresslevel=1,
                                 strict_timestamps=False) as bundle:
                for child, name in members(path):
                    if name != rs.OWNER:
                        bundle.write(child, name)
            require(candidate.stat().st_size + extra <= report['remaining_bytes'], 'archive_quota_exceeded')
            with candidate.open('r+b') as stream:
                os.fsync(stream.fileno())
            checksum = verify(path, candidate, shared=True)
            require(idle_snapshot(store, item, time.time()) == snapshot, 'source_changed')
            require(payload_key(path) == key, 'source_changed')
            require(not archive.exists(), 'payload_conflict')
            candidate.rename(archive)
    require(idle_snapshot(store, item, time.time()) == snapshot, 'source_changed')
    data['sha256'] = checksum
    if previous:
        history = folder / (uuid.UUID(previous['version']).hex + '.verified.json')
        require(not history.exists() or rs.read(history) == previous, 'receipt_conflict')
        rs.write(history, previous)
    rs.write(receipt, data)
    return archive, checksum


def safe_name(info):
    name = info.filename.rstrip('/') if info.is_dir() else info.filename
    require(info.orig_filename == info.filename and name and '\\' not in name, 'unsafe_member')
    for part in name.split('/'):
        require(part and not part.endswith((' ', '.')) and not re.search(r'[<>:"|?*\x00-\x1f]', part)
                and not re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?', part),
                'unsafe_member')
    mode = stat.S_IFMT(info.external_attr >> 16)
    require(mode in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG), 'unsafe_type')
    return name


def check_bundle(row, target=None):
    receipt = rs.read(Path(row['receipt']))
    legacy = row['kind'] == 'historical'
    shared = row['kind'] == 'shared'
    with guard(row['archive']).open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == row['sha256'], 'archive_checksum_changed')
        stream.seek(0)
        with zipfile.ZipFile(stream) as bundle:
            entries = {}
            if legacy:
                raw = bundle.read('task.json')
                require(hashlib.sha256(raw).hexdigest() == receipt['metadata_sha256'], 'metadata_mismatch')
                meta = json.loads(raw)
                require(meta['record']['id'] == row['id'], 'owner_mismatch')
                entries = meta['entries']
                expected = {'files/' + k + ('/' if v['directory'] else '')
                            for k, v in entries.items() if k != '.'}
                require(set(bundle.namelist()) == expected | {'task.json'}, 'manifest_mismatch')
            seen = set()
            payload = hashlib.sha256()
            require(len(bundle.namelist()) == len(set(bundle.namelist())), 'duplicate_member')
            if target:
                require(sum(i.file_size for i in bundle.infolist()) + RESERVE <= shutil.disk_usage(target).free,
                        'insufficient_restore_space')
            for info in bundle.infolist():
                name = safe_name(info)
                if legacy and name == 'task.json':
                    continue
                rel = name.removeprefix('files/') if legacy else name
                require(rel.casefold() not in seen and not (shared and rel.casefold() == rs.OWNER),
                        'duplicate_member')
                seen.add(rel.casefold())
                dest = guard(target / rel) if target else None
                if shared:
                    payload.update(info.filename.encode('utf8') + b'\0')
                if info.is_dir():
                    if dest:
                        dest.mkdir(parents=True, exist_ok=True)
                    continue
                if not dest:
                    with bundle.open(info) as src:
                        checksum = hashlib.file_digest(src, 'sha256').hexdigest()
                    if legacy:
                        require(info.file_size == entries[rel]['size'] and checksum == entries[rel]['sha256'],
                                'archived_file_mismatch')
                    if shared:
                        payload.update(checksum.encode('ascii'))
                if dest:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(info) as src, dest.open('xb') as out:
                        shutil.copyfileobj(src, out, 1024**2)
                    if legacy:
                        require(dest.stat().st_size == entries[rel]['size'] and
                                sha(dest) == entries[rel]['sha256'], 'restored_file_mismatch')
            if shared and not target:
                require(payload.hexdigest() == receipt['payload'], 'payload_mismatch')
            if not shared:
                marker = ('files/' if legacy else '') + rs.OWNER
                require(json.loads(bundle.read(marker)) == row['id'], 'owner_mismatch')
            if target:
                if shared:
                    require(payload_key(target) == receipt['payload'], 'payload_mismatch')
                    rs.write(target / rs.OWNER, row['id'])
                elif legacy:
                    for name, item in sorted(entries.items(), key=lambda pair: -len(Path(pair[0]).parts)):
                        t = item['mtime']
                        os.utime(guard(target / name), ns=(t, t))
                else:
                    from runtime_idle import verify
                    require(verify(target, Path(row['archive'])) == row['sha256'], 'restored_file_mismatch')


def select(report, key):
    rows = [r for r in report['rows'] if r['key'] == key]
    require(len(rows) == 1, 'missing_or_ambiguous_archive')
    return rows[0]


def destination_guard(store, project, destination):
    target = guard(destination)
    require(target.parent.is_dir() and not target.exists(), 'new_destination_required')
    root = project_folder(store, project).parent
    require('publish' not in {part.casefold() for part in target.parts}
            and not any(target.is_relative_to(p) for p in (root, store.base, Path(project))),
            'protected_destination')
    return target


def export(store, project, key, destination):
    target = destination_guard(store, project, destination)
    with store.lock():
        row = select(inventory(store, project), key)
        with store.lease(row['id']):
            check_bundle(row)
            with tempfile.TemporaryDirectory(dir=target.parent) as stage:
                temp = Path(stage) / 'backup'
                temp.mkdir()
                for field in ('receipt', 'archive'):
                    source = guard(row[field])
                    shutil.copyfile(source, temp / source.name)
                rs.write(temp / 'index.json', dict(key=key, id=row['id'], kind=row['kind'],
                         receipt=Path(row['receipt']).name, archive=Path(row['archive']).name))
                copy = backup_row(temp, key)
                check_bundle(copy)
                require(copy['sha256'] == row['sha256'] and sha(copy['receipt']) == sha(row['receipt']),
                        'backup_mismatch')
                require(not target.exists(), 'destination_appeared')
                temp.rename(target)
    return dict(key=key, backup=str(target), verified=True)


def backup_row(folder, key):
    folder = guard(folder)
    index = rs.read(folder / 'index.json', {})
    require(index.get('key') == key and index.get('kind') in ('shared', 'idle', 'historical'),
            'missing_backup_index')
    for field in ('archive', 'receipt'):
        name = index[field]
        require(name and not any(c in name for c in '/\\:') and name not in ('.', '..'), 'unsafe_backup')
        index[field] = str(guard(folder / name))
    saved = rs.read(Path(index['receipt']))
    if index['kind'] == 'historical':
        require(saved['id'] == key == index['id'], 'backup_id_mismatch')
        index['sha256'] = saved['archive_sha256']
    else:
        require(saved['item']['id'] == index['id'] and
                key == index['id'] + '-' + uuid.UUID(saved['version']).hex, 'backup_id_mismatch')
        index['sha256'] = saved['sha256']
    return index


def restore(store, project, key, destination, backup=None):
    target = destination_guard(store, project, destination)
    with store.lock():
        row = backup_row(backup, key) if backup else select(inventory(store, project), key)
        with store.lease(row['id']):
            with tempfile.TemporaryDirectory(dir=target.parent) as stage:
                temp = Path(stage) / 'restored'
                temp.mkdir()
                check_bundle(row, temp)
                require(not target.exists(), 'destination_appeared')
                temp.rename(target)
    return dict(key=key, restored=str(target), verified=True)


def cleanup(store, project, key, backup=None, apply=False, confirmed=False):
    """Delete only the selected local copy after checking a separate complete backup."""
    with store.lock():
        report = inventory(store, project)
        require(not report['errors'] and not report['untracked'], 'incomplete_archive_inventory')
        row = select(report, key)
        token = row['id']
        with store.lease(token):
            path, receipt = Path(row['archive']), Path(row['receipt'])
            info = rs.read(receipt)
            require(token not in store.records(), 'registered_task')
            if row['kind'] == 'historical':
                require(sha(path) == row['sha256'], 'archive_checksum_changed')
                with zipfile.ZipFile(path) as bundle:
                    original = json.loads(bundle.read('task.json'))['record']
                retired = rs.read(path.with_suffix('.retired.json'))
                require(retired and retired['id'] == token and retired['archive_sha256'] == row['sha256'],
                        'retirement_unconfirmed')
            else:
                original = info['item']
            require(original['id'] == token and Path(original['project']) == Path(project)
                    and not original['pinned'] and not guard(original['path']).exists(),
                    'retirement_unconfirmed')
            shared = sum(r['archive'] == str(path) for r in report['rows']) > 1
            result = dict(key=key, shared=shared, removed=False,
                          reclaimable_bytes=receipt.stat().st_size + (0 if shared else row['bytes']))
            if not apply:
                return result
            require(confirmed and backup, 'confirmed_backup_required')
            backup = guard(backup)
            require(not backup.is_relative_to(Path(report['root']).parent)
                    and not backup.is_relative_to(store.base), 'managed_backup')
            check_bundle(row)
            exported = backup_row(backup, key)
            require(exported['kind'] == row['kind'] and Path(exported['archive']) == backup / path.name
                    and Path(exported['receipt']) == backup / receipt.name, 'backup_mismatch')
            for src in (receipt, path):
                copy = guard(backup / src.name)
                require(copy.is_file() and not copy.samefile(src) and src.stat().st_nlink == 1
                        and sha(copy) == sha(src), 'backup_mismatch')
            require(sha(path) == row['sha256'] and rs.read(receipt) == info, 'archive_changed')
            if not shared:
                guard(path).unlink()
            guard(receipt).unlink()
            result['removed'] = True
            return result
