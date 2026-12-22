"""Idle detection, automatic archiving and verified retirement of released tasks."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import time
import uuid
import zipfile
import zlib

import runtime_storage as rs
from runtime_inventory import guard, linked, measure


def idle_snapshot(store, item, now):
    if (item['kind'] != 'task' or item['purpose'] not in rs.PURPOSES or
            item['status'] != 'active' or item['pinned'] or 'protected' in item):
        raise ValueError('protected_task')
    path = store._verify(item)
    info = path.stat()
    activity = dict(latest=max(item['created'], item.get('heartbeat', 0),
                               info.st_mtime, info.st_ctime))
    if now - activity['latest'] < rs.WEEK:
        raise ValueError('recent_activity')
    size, signature = rs.fingerprint(path, activity=activity)
    if now - activity['latest'] < rs.WEEK:
        raise ValueError('recent_activity')
    return dict(bytes=size, signature=signature, last_activity=activity['latest'])


def monitor_rows(store, rows, measured):
    now = time.time()
    for row in rows:
        if row['purpose'] == 'integration-tests':
            continue
        try:
            path = store._verify(row)
            size = measure(path) if measured is None else measured.get(path)
            if size is None or size['skipped'] or size.get('skipped_links'):
                row['quota_incomplete'] = True
            if size is not None:
                row['quota_bytes'] = size['bytes']
            if (row['status'] == 'active' and row['kind'] == 'task' and
                    not row['pinned'] and now - row['created'] >= rs.WEEK):
                with store.lease(row['id']):
                    snapshot = idle_snapshot(store, row, now)
                    row.update(idle_review=True, last_activity=snapshot['last_activity'],
                               idle_snapshot=dict(bytes=snapshot['bytes'], signature=snapshot['signature']))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            if 'quota_bytes' not in row:
                row['quota_incomplete'] = True
            row['review_blocked'] = str(exc)


def pressure(rows, projects, limit, removed):
    for project, totals in projects.items():
        group = [r for r in rows if r['project'] == project and r['id'] not in removed]
        size = sum(r.get('quota_bytes', r['bytes']) for r in group)
        incomplete = any(r.get('quota_incomplete') for r in group)
        status = ('over' if size > limit else 'warning' if size * 5 >= limit * 4
                  else 'unknown' if incomplete else 'ok')
        totals.update(quota_bytes=size, quota_incomplete=incomplete, pressure=status,
                      excess_bytes=max(0, size - limit),
                      idle_review=[r['id'] for r in group if r.get('idle_review')])


def heartbeat(store, token):
    with store.lock():
        records = store.records()
        item = records[token]
        if item['kind'] != 'task' or item['status'] != 'active':
            raise ValueError('not_active_task')
        store._verify(item)
        item.pop('release', None)
        item['heartbeat'] = time.time()
        rs.write(store.index, records)
        return item


def members(path):
    stack = [path]
    while stack:
        folder = stack.pop()
        for child in sorted(folder.iterdir()):
            info = child.lstat()
            if linked(info) or '\\' in child.name or ':' in child.name:
                raise ValueError('unsafe_member')
            name = child.relative_to(path).as_posix()
            if stat.S_ISDIR(info.st_mode):
                stack.append(child)
                yield child, name + '/'
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                yield child, name
            else:
                raise ValueError('unsafe_member')


def digest(stream):
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(path, archive):
    # Read every decompressed byte against its original, including the owner marker.
    with guard(archive).open('rb') as data:
        checksum = digest(data)
        data.seek(0)
        with zipfile.ZipFile(data) as bundle:
            names = set()
            for child, name in members(path):
                names.add(name)
                if name.endswith('/'):
                    if not bundle.getinfo(name).is_dir():
                        raise ValueError('missing_directory')
                else:
                    with child.open('rb') as original, bundle.open(name) as copy:
                        if digest(original) != digest(copy):
                            raise ValueError('archive_mismatch')
            if len(names) != len(bundle.infolist()):
                raise ValueError('archive_members_changed')
    return checksum


def release(store, token):
    """Record explicit end of use for one unchanged task, without deleting it."""
    with store.lock(), store.lease(token):
        records = store.records()
        item = records[token]
        if (item['id'] != token or item['kind'] != 'task' or item['purpose'] not in rs.PURPOSES
                or item['status'] != 'active' or item['pinned'] or 'protected' in item):
            raise ValueError('protected_task')
        path = store._verify(item)
        rs.check_available(path)
        snapshot = store._snapshot(item)
        checksum = content_digest(path)
        if store._snapshot(item) != snapshot:
            raise ValueError('source_changed')
        item['release'] = dict(snapshot=snapshot, sha256=checksum, confirmed=time.time())
        rs.write(store.index, records)
        return item


def content_digest(path):
    result = hashlib.sha256()
    for member, name in members(path):
        if not name.endswith('/'):
            with member.open('rb') as stream:
                result.update(name.encode('utf8') + b'\0' + digest(stream).encode('ascii'))
    return result.hexdigest()


def archive_folder(store, item):
    root = store.base.parent
    return guard(root.with_name(root.name + '-data') / 'archives' /
                 rs.slug(Path(item['project']).stem) / 'idle' / item['id'])


def automatic_plan(store, rows, projects, removed):
    """Preview at most one new archive per project after ordinary retention."""
    planned = []
    selected = set()
    for row in sorted(rows, key=lambda r: ('release' not in r, r.get('last_activity', 0))):
        project = row['project']
        if not row.get('idle_review') or row['id'] in removed or project in selected:
            continue
        totals = projects[project]
        if totals['quota_incomplete']:
            continue
        if 'release' in row:
            if row['release'].get('snapshot') != row['idle_snapshot']:
                continue
            action = 'archive_and_retire'
        elif totals.get('quota_after_bytes', totals['quota_bytes']) * 5 >= store.limit * 4:
            try:
                receipt = rs.read(archive_folder(store, row) / 'verified.json')
                if receipt and receipt['snapshot']['signature'] == row['idle_snapshot']['signature']:
                    continue
            except (ValueError, KeyError, TypeError, OSError):
                continue
            action = 'archive_only'
        else:
            continue
        selected.add(project)
        planned.append(dict(id=row['id'], action=action))
    return planned


def maintain_locked(store, records, actions, removed, skipped):
    """The caller holds the storage lock. Never infer release from age or size."""
    results = []
    for action in actions:
        token = action['id']
        try:
            with store.lease(token):
                item = records[token]
                path = store._verify(item)
                rs.check_available(path)
                if action['action'] == 'archive_and_retire':
                    if content_digest(path) != item['release']['sha256']:
                        raise ValueError('release_changed')
                result = _archive_locked(store, records, token, retire=False, apply=True)
                if action['action'] == 'archive_and_retire':
                    result = _archive_locked(store, records, token, retire=True, apply=True,
                                             expected=item['release']['sha256'])
                    removed.append(token)
                results.append(result)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, zipfile.BadZipFile,
                zipfile.LargeZipFile, EOFError, zlib.error) as exc:
            skipped.append(dict(id=token, reason=str(exc)))
    return results


def archive_task(store, token, *, retire=False, apply=False):
    # The ZIP and receipt live outside the disposable runtime and Git checkout.
    with store.lock(), store.lease(token):
        records = store.records()
        return _archive_locked(store, records, token, retire=retire, apply=apply)


def _archive_locked(store, records, token, *, retire, apply, expected=None):
    item = records[token]
    if item['id'] != token:
        raise ValueError('owner_mismatch')
    snapshot = idle_snapshot(store, item, time.time())
    path = store._verify(item)
    folder = archive_folder(store, item)
    receipt = folder / 'verified.json'
    result = dict(id=token, path=str(path), snapshot=snapshot, removed=False)
    saved = rs.read(receipt)
    # A release changes permission only. Reuse and verify the original archive.
    matches = (saved and dict(saved['item'], release=None) == dict(item, release=None)
               and saved['snapshot'] == snapshot)
    if retire and not matches:
        raise ValueError('verified_archive_required')
    if matches:
        archive = guard(folder / (uuid.UUID(saved['version']).hex + '.zip'))
        if verify(path, archive) != saved['sha256']:
            raise ValueError('archive_checksum_changed')
        result.update(archive=str(archive), sha256=saved['sha256'])
        if retire and apply:
            def recheck():
                if expected is not None and (
                        store._snapshot(item) != item['release']['snapshot'] or content_digest(path) != expected):
                    raise ValueError('release_changed')
                if idle_snapshot(store, item, time.time()) != snapshot:
                    raise ValueError('source_changed')
            store._retire(path, recheck=recheck)
            del records[token]
            rs.write(store.index, records)
            result['removed'] = True
    elif apply:
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < snapshot['bytes'] + 64 * 1024**2:
            raise OSError('insufficient_archive_space')
        version = uuid.uuid4().hex
        archive = guard(folder / (version + '.zip'))
        with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=1,
                             strict_timestamps=False) as bundle:
            for child, name in members(path):
                bundle.write(child, name)
        with archive.open('r+b') as stream:
            os.fsync(stream.fileno())
        checksum = verify(path, archive)
        if idle_snapshot(store, item, time.time()) != snapshot:
            raise ValueError('source_changed')
        rs.write(receipt, dict(item=item, snapshot=snapshot, version=version, sha256=checksum))
        result.update(archive=str(archive), sha256=checksum)
    else:
        result['destination'] = str(folder)
    return result
