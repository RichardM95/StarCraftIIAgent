"""Pin evidence is advisory. Only explicit unpin can end protection."""
from pathlib import Path
import json
import time
import zipfile

import runtime_storage as rs
import runtime_archives as archives
from runtime_inventory import guard

STALE = 30 * 86400
SCRIPTS = {'.py', '.ps1', '.cmd', '.bat', '.sh', '.js', '.mjs', '.ts', '.psm1'}


def registry(store, project):
    # Keep mutable evidence outside immutable archive and rollback inventories.
    home = archives.archive_home(store, project)
    return guard(home.parent.parent / 'archive-pins' / (home.name + '.json'))


def state(store, project):
    data = rs.read(registry(store, project), {})
    if not isinstance(data, dict) or not all(
            isinstance(v, dict) and type(v.get('pinned', False)) is bool
            and ('pinned_at' not in v or 'pinned' in v) for v in data.values()):
        raise ValueError('invalid_pin_registry')
    return data


def details(old, purpose, reason, refs):
    reason = (reason or '').strip() or old.get('reason') or 'manual_pin:' + purpose
    if old.get('unpinned_at'):
        old = {k: v for k, v in old.items() if k not in ('pinned_at', 'unpinned_at')}
    return dict(old, reason=reason, pinned_at=old.get('pinned_at') or time.time(),
                declared=sorted(set(old.get('declared', []) + list(refs))))


def renew_pin(entry):
    if entry.pop('unpinned_at', None) is not None:
        entry.update(reason='reuse_after_unpin', pinned_at=time.time())
        return True
    return False


def touch(item, action, reference=None):
    event = dict(at=time.time(), action=action)
    if reference:
        event['reference'] = str(reference)
    item['last_use'] = event
    if reference:
        item['last_reference'] = event


def archive_use(store, project, key, action, target):
    data = state(store, project)
    entry = data.setdefault(key, {})
    if action == 'restore' and renew_pin(entry):
        entry['pinned'] = True
    touch(entry, action, target)
    rs.write(registry(store, project), data)


def original(row):
    if row['kind'] != 'historical':
        return rs.read(row['receipt'])['item']
    with zipfile.ZipFile(guard(row['archive'])) as bundle:
        item = json.loads(bundle.read('task.json'))['record']
    if item['id'] != row['id']:
        raise ValueError('archive_identity_changed')
    return item


def archive_pin(store, project, key, value, reason=None, refs=()):
    with store.lock():
        row = archives.select(archives.inventory(store, project), key)
        with store.lease(row['id']):
            item = original(row)
            data = state(store, project)
            entry = data.setdefault(key, {})
            if value:
                entry = details(entry, item['purpose'], reason, refs)
                entry['pinned'] = True
                data[key] = entry
            else:
                if item['pinned']:
                    raise ValueError('immutable_snapshot_pin')
                if not entry.get('pinned'):
                    raise ValueError('not_pinned')
                ensure_unused(store, project, item, row)
                entry.update(pinned=False, unpinned_at=time.time(), declared=[])
            rs.write(registry(store, project), data)
            return entry


def sources(store, project):
    """Bound the routine scan to entry scripts and live routing, not logs or copies."""
    for path in (store.base / 'integrations/sc2/routing.json', store.base.parent / 'agent-config.json'):
        if guard(path).is_file():
            yield path
    for root in (store.base.parent, store.base, Path(project)):
        if not guard(root).is_dir():
            raise ValueError('missing_reference_root')
        for child in root.iterdir():
            if child.suffix.lower() in SCRIPTS and guard(child).is_file():
                yield child
            if root == store.base and child.name not in ('projects', '.storage') and child.is_dir():
                for path in guard(child).iterdir():
                    if path.suffix.lower() in SCRIPTS and guard(path).is_file():
                        yield path


def historical_sources(store, project, rows):
    """Bind evidence by kind and key. A live task can share its ID with a ZIP."""
    from sc2_paths import project_data_dir
    path = registry(store, project).with_suffix('.history.json')
    history = rs.read(path)
    if history is None and not path.exists():
        return {}
    if (not isinstance(history, dict) or history.get('version') != 1
            or history.get('project') != Path(project).name
            or not isinstance(history.get('entries'), dict)):
        raise ValueError('invalid_pin_history')
    workspace = store.base.parent
    roots = {'workspace': workspace,
             'project': project_data_dir(workspace, primary=Path(project))}
    files = {}
    for row in rows:
        key = row['kind'] + ':' + row['key']
        if key not in history['entries']:
            continue
        entry = history['entries'][key]
        if (not isinstance(entry, dict) or entry.get('id') != row['id']
                or entry.get('name') != Path(row['path']).name
                or not isinstance(entry.get('sources'), list)):
            raise ValueError('pin_history_mismatch')
        row['history'] = entry
        for ref in entry['sources']:
            if not isinstance(ref, str):
                raise ValueError('invalid_pin_reference')
            scope, _, name = ref.partition(':')
            root = roots.get(scope)
            relative = Path(name)
            if (not root or relative.anchor or '..' in relative.parts or ':' in name
                    or relative.suffix.lower() not in SCRIPTS | {'.md', '.json'}):
                raise ValueError('invalid_pin_reference')
            source = guard(root / relative)
            try:
                source.stat()
            except FileNotFoundError:
                row['blockers'].append('missing_reference_source')
            else:
                files.setdefault(source, set()).add(key)
    return files


def scan(store, project, rows):
    if not rows:
        return
    needles = []
    for row in rows:
        tokens = {row['id'], Path(row['path']).name, row['path'], row['key']}
        if row.get('archive'):
            tokens.add(row['archive'])
            if row['kind'] == 'historical':
                tokens.add(Path(row['archive']).name)
        needles.append([s.lower().replace('\\', '/') for s in tokens if len(s) >= 8])
    extra = historical_sources(store, project, rows)
    common = set(sources(store, project))
    for path in sorted(common.union(extra)):
        if path.stat().st_size > 4 * 1024**2:
            raise ValueError('reference_too_large: ' + str(path))
        raw = path.read_bytes()
        encoding = 'utf16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
        text = raw.decode(encoding).lower().replace('\\\\', '/').replace('\\', '/')
        for row, terms in zip(rows, needles):
            if path not in common and row['kind'] + ':' + row['key'] not in extra[path]:
                continue
            if any(term in text for term in terms):
                row['references'].append(str(path))


def evidence(item, entry, archive=None):
    key = archive['key'] if archive else item['id']
    use = entry.get('last_use') or item.get('last_use') or {}
    if not use:
        for field in ('heartbeat', 'finished'):
            if item.get(field, 0) > use.get('at', 0):
                use = dict(at=item[field], action='legacy_' + field)
    latest = max(use.get('at', 0), item.get('heartbeat', 0), item.get('finished', 0), item['created'])
    return dict(key=key, id=item['id'], kind=archive['kind'] if archive else 'task',
                path=item['path'], archive=archive['archive'] if archive else None,
                reason=entry.get('reason') or 'legacy_unknown', declared=entry.get('declared', []),
                pinned_at=entry.get('pinned_at'), last_use=use, last_activity=latest,
                last_reference=entry.get('last_reference') or item.get('last_reference'),
                references=[], blockers=[], remove=False)


def ensure_unused(store, project, item, archive=None):
    row = evidence(item, {}, archive)
    scan(store, project, [row])
    if row['blockers']:
        raise ValueError('unresolved_pin_history')
    if row['references']:
        raise ValueError('pin_referenced')


def review_locked(store, project, records, *, periodic=False):
    now = time.time()
    cache = store.meta / 'pin-reviews' / (rs.slug(Path(project).stem) + '.json')
    if periodic:
        previous = rs.read(cache, {})
        if previous.get('project') == str(project) and 0 <= now - previous['checked'] < rs.WEEK:
            return dict(next_review=previous['checked'] + rs.WEEK, due=previous['due'])
    data = state(store, project)
    report = archives.inventory(store, project)
    rows, errors = [], list(report['errors']) + list(report['untracked'])
    for item in records.values():
        if item['project'] != str(project) or not item['pinned']:
            continue
        row = evidence(item, item.get('pin_info', {}))
        rows.append(row)
        if item.get('protected'):
            row['blockers'].append(item['protected'])
        try:
            with store.lease(item['id']):
                path = store._verify(item)
                activity = {'latest': max(row['last_activity'], path.stat().st_mtime)}
                _, signature = rs.fingerprint(path, activity=activity)
                row['last_activity'] = activity['latest']
                if item.get('signature') and signature != item['signature']:
                    row['blockers'].append('changed')
        except (OSError, ValueError, KeyError, TypeError) as exc:
            row['blockers'].append(str(exc))
    known = {entry['key'] for entry in report['rows']}
    errors.extend('missing_pinned_archive:' + key for key, entry in data.items()
                  if entry.get('pinned') and key not in known)
    for archive in report['rows']:
        try:
            item = original(archive)
            entry = data.get(archive['key'], {})
            if not (item['pinned'] or entry.get('pinned')):
                continue
            row = evidence(item, entry if entry.get('pinned') else
                           {**item.get('pin_info', {}), **entry}, archive)
            rows.append(row)
            if item['id'] in records or guard(item['path']).exists():
                row['blockers'].append('original_present')
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
            errors.append(str(exc))
    try:
        scan(store, project, rows)
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    for row in rows:
        row['blockers'] = list(dict.fromkeys(row['blockers']))
        row['idle_days'] = max(0, int((now - row['last_activity']) / 86400))
        row['review_due'] = now - max(row['last_activity'], row['pinned_at'] or 0) >= STALE
        if row['reason'] == 'legacy_unknown' or row['reason'].startswith('manual_pin:'):
            row['blockers'].append('unknown_reason')
        if row['references'] or row['declared']:
            row['blockers'].append('referenced')
        row['decision'] = 'keep' if errors or row['blockers'] or not row['review_due'] else 'review'
    result = dict(project=str(project), checked=now, next_review=now + rs.WEEK,
                  due=[r['key'] for r in rows if r['review_due']], rows=rows, errors=errors)
    if periodic:
        if not errors:
            rs.write(cache, result)
        return dict(next_review=result['next_review'], due=result['due'], errors=errors)
    return result
