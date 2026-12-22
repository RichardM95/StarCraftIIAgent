"""Ownership and retention for disposable SC2 tasks and integration outputs."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time
import uuid
import warnings

from runtime_inventory import guard, linked, measure
from sc2_integration_runtime import WORKSPACE, process_lock, runtime_base
from sc2_paths import load_project_config, project_identity_path, resolve_configured_path

PURPOSES = ('development', 'validation', 'offline-test', 'diagnostics')
OUTPUTS = {'galaxy-builds': 32, 'galaxy-runtime': 12, 'trigger-author': 32, 'test-runs': 32}
SERVICE_OUTPUTS = {'trigger-author', 'test-runs'}
LIMIT = 32 * 1024**3
WEEK = 7 * 86400
OWNER = '.sc2-task-owner'
PROTECTED = {'.git', 'publish', 'backup', 'backups', '_backup', '_backups',
             '_codex_backups', '.workspace-recovery', 'active-change.json', 'changes'}


def read(path, default=None):
    try:
        return json.loads(guard(path).read_text('utf8'))
    except FileNotFoundError:
        return default


def write(path, value):
    guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    with temporary.open('x', encoding='utf8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def slug(name):
    clean = re.sub(r'[^\w.-]+', '-', name).strip('.- ')[:40].rstrip('.')
    if not clean or clean in ('.', '..') or re.fullmatch(r'(?i)(con|nul|prn|aux|com\d|lpt\d)(\..*)?', clean):
        raise ValueError('Invalid project or task name')
    return clean


def check_available(path, *, tests=False):
    """Fail before removing any files if a Windows reader denies delete sharing."""
    aliases, readonly = [], []
    if os.name != 'nt':
        return aliases, readonly
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    for directory, dirs, names in os.walk(path, onerror=_raise):
        for name in dirs[:]:
            entry = Path(directory) / name
            if linked(entry.lstat()):
                dirs.remove(name)
                if not tests or not (entry.is_symlink() or os.path.isjunction(entry)):
                    raise ValueError('linked_member')
                aliases.append(entry)
        for name in names:
            member = Path(directory) / name
            info = member.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                if not tests or linked(info) or info.st_nlink != 1:
                    raise ValueError('protected_readonly_member')
                readonly.append(member)
            handle = create(str(member), 0x10000, 7, None, 3, 0x00200000, None)
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            kernel.CloseHandle(wintypes.HANDLE(handle))
    return aliases, readonly


def _raise(error):
    raise error


def fingerprint(path, *, tests=False, activity=None):
    """Compare identities, tree membership and file metadata before reclamation."""
    h = hashlib.sha256()
    stack = [guard(path)]
    size = 0
    while stack:
        directory = stack.pop()
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                # On Windows DirEntry.stat() omits file IDs and hard link counts.
                info = os.stat(entry.path, follow_symlinks=False)
                if activity is not None:
                    activity['latest'] = max(activity['latest'], info.st_mtime, info.st_ctime)
                # pytest creates test_namecurrent links and a junction fixture.
                # Only disposable test runs may own these leaves. Never descend.
                if tests and (stat.S_ISLNK(info.st_mode) or
                              (linked(info) and getattr(os.path, 'isjunction', lambda _: False)(entry.path))):
                    h.update(repr((entry.name, info.st_ino, os.readlink(entry.path))).encode('utf8'))
                    continue
                if linked(info):
                    raise ValueError('linked_member')
                if not tests and (entry.name.casefold() in PROTECTED or '.sc2-previous' in entry.name.casefold()
                                  or '.sc2-backup-' in entry.name.casefold()):
                    raise ValueError('protected_member')
                if stat.S_ISDIR(info.st_mode):
                    stack.append(Path(entry.path))
                elif stat.S_ISREG(info.st_mode):
                    if info.st_nlink > 1 and not tests:
                        raise ValueError('hardlinked_member')
                    size += info.st_size
                    if not tests and directory.name == 'jobs' and entry.name.endswith('.json'):
                        if read(Path(entry.path))['state'] in ('queued', 'running', 'cancelling'):
                            raise ValueError('active_job')
                    if not tests and directory.parent.name == 'probes' and entry.name == 'manifest.json':
                        if read(Path(entry.path))['state'] not in ('finished', 'recovered_finished', 'failed',
                                                                 'cancelled', 'timed_out', 'interrupted'):
                            raise ValueError('pending_probe')
                else:
                    raise ValueError('special_member')
                # NTFS can report either 0 or 4096 for an unchanged directory.
                # Its identity, timestamps and the entries below it are stable.
                length = info.st_size if stat.S_ISREG(info.st_mode) else 0
                h.update(repr((str(Path(entry.path).relative_to(path)), info.st_mode,
                               length, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)).encode('utf8'))
    return size, h.hexdigest()


def decide(rows, limit=LIMIT, now=None):
    now = time.time() if now is None else now
    grouped = {}
    for item in rows:
        grouped.setdefault(item['project'], []).append(item)
    totals = {}
    for project, group in grouped.items():
        remaining = sum(r.get('quota_bytes', r['bytes']) for r in group)
        counts = {}
        candidates = []
        for row in sorted(group, key=lambda r: r['finished'], reverse=True):
            if row.get('reason'):
                continue
            if row['status'] == 'failed':
                if now - row['finished'] < WEEK:
                    row['reason'] = 'failed_under_7_days'
                    continue
                row['reason'] = 'expired_failure'
            elif row['purpose'] == 'integration-tests':
                row['reason'] = 'completed_tests'
            else:
                key = row['purpose']
                counts[key] = counts.get(key, 0) + 1
                if counts[key] <= 3:
                    row['reason'] = 'latest_success' if counts[key] == 1 else 'recent'
                    if counts[key] > 1:
                        candidates.append(row)
                    continue
                row['reason'] = 'older_than_last_three'
            row['remove'] = True
            remaining -= row.get('quota_bytes', row['bytes'])
        for row in reversed(candidates):
            if remaining <= limit:
                break
            row.update(remove=True, reason='quota')
            remaining -= row.get('quota_bytes', row['bytes'])
        recorded = sum(r['bytes'] for r in group if not r['remove'])
        totals[project] = dict(projected_bytes=recorded, over_limit=recorded > limit,
                               quota_after_bytes=remaining)
    return totals


def task_parent(target, base):
    """A registered task owns the state for all its nested Components copies."""
    projects = base / 'projects'
    if not target.is_relative_to(projects):
        return None
    parts = target.relative_to(projects).parts
    if len(parts) < 4 or parts[1] not in (*PURPOSES, 'integration-tests'):
        return None
    area = projects.joinpath(*parts[:3])
    marker = read(area / OWNER)
    if marker and isinstance(marker, str):
        item = read(base / '.storage/records.json', {}).get(marker)
        if item and item['path'] == str(area) and item['kind'] == 'task':
            return area
    return None


class Store:
    def __init__(self, base=None, *, limit=LIMIT):
        self.base = guard(base or WORKSPACE / '.runtime')
        self.meta = self.base / '.storage'
        self.index = self.meta / 'records.json'
        self.limit = limit

    def lock(self):
        return process_lock(guard(self.meta / 'storage.lock'), timeout=30)

    def records(self):
        return read(self.index, {})

    def start(self, name, purpose, source=None):
        if purpose not in (*PURPOSES, 'integration-tests'):
            raise ValueError('Unknown task purpose')
        if source is None and purpose != 'integration-tests':
            source = project_identity_path(WORKSPACE, load_project_config(WORKSPACE))
        if source is None and purpose != 'integration-tests':
            raise ValueError('Select a project or supply --source')
        project = str(guard(source)) if source else '_suite'
        parent = self.base / 'projects' / (slug(Path(project).stem) if source else '_suite') / purpose
        date = time.strftime('%Y%m%d')
        name = slug(name)
        with self.lock():
            records = self.records()
            cleanup = self._sweep(records, project, monitor=purpose in PURPOSES)
            guard(parent).mkdir(parents=True, exist_ok=True)
            seq = max([int(m[1]) for p in parent.iterdir()
                       if (m := re.match(date + r'-(\d+)-', p.name))] or [0]) + 1
            area = parent / f'{date}-{seq:03d}-{name}'
            area.mkdir()
            item = self._register(records, area, project, purpose, 'task', project)
            if purpose in PURPOSES:
                if project not in cleanup['projects']:
                    from runtime_archives import summary
                    cleanup['projects'][project] = dict(projected_bytes=0, over_limit=False,
                        quota_bytes=0, quota_incomplete=False, pressure='ok', excess_bytes=0,
                        idle_review=[], archive_usage=summary(self, project))
                return dict(item, cleanup=cleanup)
            return item

    def _register(self, records, area, project, purpose, kind, source):
        token = uuid.uuid4().hex
        item = dict(id=token, project=project, source=str(source), purpose=purpose, kind=kind,
                    path=str(area), created=time.time(), status='active', finished=0, pinned=False, bytes=0)
        write(area / OWNER, token)
        records[token] = item
        write(self.index, records)
        return item

    def _verify(self, item):
        path = guard(item['path'])
        config = load_project_config(WORKSPACE)
        project = config.get('project', {})
        originals = [project_identity_path(WORKSPACE, config)]
        for key in ('source_mod', 'data_dir'):
            if project.get(key):
                originals.append(resolve_configured_path(WORKSPACE, project[key]))
        if any(p and p.is_relative_to(path) for p in originals):
            raise ValueError('configured_project')
        if item['kind'] == 'task':
            project = slug(Path(item['project']).stem)
            if item['purpose'] not in (*PURPOSES, 'integration-tests') or \
                    path.parent != self.base / 'projects' / project / item['purpose'] or \
                    not re.fullmatch(r'\d{8}-\d{3,}-[\w.-]+', path.name):
                raise ValueError('invalid_task_path')
        elif item['kind'] == 'output' and item['purpose'] in OUTPUTS:
            from sc2_integration_runtime import runtime_location
            runtime = runtime_location(Path(item['source']))
            allowed = {runtime}
            if item['purpose'] in SERVICE_OUTPUTS:
                allowed = {runtime / 'sc2', runtime_base() / 'sc2'}
            if path.parent.parent not in allowed or path.parent.name != item['purpose'] or \
                    not re.fullmatch('[0-9a-f]{%d}' % OUTPUTS[item['purpose']], path.name):
                raise ValueError('invalid_output_path')
        else:
            raise ValueError('unknown_owner')
        if read(path / OWNER) != item['id']:
            raise ValueError('ownership_changed')
        return path

    def _snapshot(self, item):
        path = self._verify(item)
        size, signature = fingerprint(path, tests=item['purpose'] == 'integration-tests')
        return dict(bytes=size, signature=signature)

    def pin(self, token, value, reason=None, refs=()):
        with self.lock():
            records = self.records()
            item = records[token]
            self._verify(item)
            from runtime_pins import details, ensure_unused
            if value:
                item['pin_info'] = details(item.get('pin_info', {}), item['purpose'], reason, refs)
            elif item['pinned']:
                with self.lease(token):
                    ensure_unused(self, item['project'], item)
                item.setdefault('pin_info', {}).update(unpinned_at=time.time(), declared=[])
            item['pinned'] = value
            if item['status'] == 'active':
                item.pop('release', None)
                item['heartbeat'] = time.time()
            write(self.index, records)
            return item

    def finish(self, token, failed=False):
        with self.lock():
            records = self.records()
            item = records[token]
            if item['status'] != 'active':
                raise ValueError('Task already finished')
            from runtime_pins import touch
            touch(item, 'finish')
            item.update(status='failed' if failed else 'success', finished=time.time())
            try:
                item.update(self._snapshot(item))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                item['protected'] = str(exc)
                try:
                    item['bytes'] = measure(self._verify(item))['bytes']
                except (OSError, ValueError, KeyError, TypeError):
                    pass  # Never walk an unverified directory to estimate its size.
            write(self.index, records)
            return dict(task=item, cleanup=self._sweep(
                records, item['project'], monitor=item['purpose'] in PURPOSES))

    def review(self, records=None, project=None, *, inspect=True, monitor=True, measured=None):
        rows = []
        for item in (self.records() if records is None else records).values():
            if project and item['project'] != project:
                continue
            row = dict(item, remove=False)
            rows.append(row)
            if item['status'] not in ('success', 'failed'):
                row['reason'] = 'active'
            elif item['pinned']:
                row['reason'] = 'pinned'
            elif 'protected' in item:
                row['reason'] = item['protected']
            elif inspect or item.get('pin_info', {}).get('unpinned_at'):
                try:
                    if item.get('pin_info', {}).get('unpinned_at'):
                        from runtime_pins import ensure_unused
                        ensure_unused(self, item['project'], item)
                    if inspect and self._snapshot(item)['signature'] != item.get('signature'):
                        row['reason'] = 'changed'
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    row['reason'] = str(exc)
        # Resumable probes and retained packages need their exact build manifest.
        referenced = {r.get('build_id') for r in rows if r['purpose'] == 'galaxy-runtime'}
        for row in rows:
            if row['purpose'] == 'galaxy-builds' and Path(row['path']).name in referenced:
                row['reason'] = 'package_dependency'
        if monitor:
            from runtime_idle import monitor_rows
            monitor_rows(self, rows, measured)
        projects = decide(rows, self.limit)
        if monitor:
            from runtime_idle import pressure
            pressure(rows, projects, self.limit, set())
        automatic = []
        if monitor and inspect:
            from runtime_idle import automatic_plan
            automatic = automatic_plan(self, rows, projects, {r['id'] for r in rows if r['remove']})
        return dict(rows=rows, projects=projects, limit_bytes=self.limit, automatic=automatic,
                    eligible_bytes=sum(r['bytes'] for r in rows if r['remove']))

    def usage(self, records, inventory_rows):
        """Report current logical bytes separately from the retention plan."""
        measured = {Path(r['path']): r for r in inventory_rows if r['category'] == 'managed'}
        report = self.review(records, measured=measured)
        from runtime_archives import summary
        for project, totals in report['projects'].items():
            if project != '_suite':
                totals['archive_usage'] = summary(self, project)
        for totals in report['projects'].values():
            totals.update(measured_bytes=0, measurement_incomplete=False)
        for item in records.values():
            totals = report['projects'][item['project']]
            row = measured.get(Path(item['path']))
            if row is not None:
                totals['measured_bytes'] += row['bytes']
            if row is None or row['skipped'] or row.get('skipped_links'):
                totals['measurement_incomplete'] = True
        for totals in report['projects'].values():
            over = totals['measured_bytes'] > self.limit
            totals['measured_over_limit'] = None if totals['measurement_incomplete'] and not over else over
        return report

    def cleanup(self):
        with self.lock():
            return self._sweep(self.records(), None, monitor=True)

    def _sweep(self, records, project, *, monitor=False):
        plan = self.review(records, project, inspect=False, monitor=monitor)
        removed, skipped = [], []
        for row in plan['rows']:
            if not row['remove']:
                continue
            try:
                with self.lease(row['id']):
                    if self._snapshot(row)['signature'] != row.get('signature'):
                        raise ValueError('changed')
                    path = self._verify(row)
                    if row.get('pin_info', {}).get('unpinned_at'):
                        from runtime_pins import ensure_unused
                        self._retire(path, tests=row['purpose'] == 'integration-tests',
                                     recheck=lambda item=row: ensure_unused(self, item['project'], item))
                    else:
                        self._retire(path, tests=row['purpose'] == 'integration-tests')
                del records[row['id']]
                removed.append(row['id'])
            except (OSError, ValueError, TypeError, KeyError) as exc:
                skipped.append(dict(id=row['id'], reason=str(exc)))
        if removed:
            write(self.index, records)
        # A new dry run would assume skipped candidates were removed.
        # Count all retained records, including those skipped under lease.
        projects = {}
        for item in records.values():
            if project and item['project'] != project:
                continue
            totals = projects.setdefault(item['project'], dict(projected_bytes=0))
            totals['projected_bytes'] += item['bytes']
        for totals in projects.values():
            totals['over_limit'] = totals['projected_bytes'] > self.limit
        if monitor:
            from runtime_idle import pressure
            pressure(plan['rows'], projects, self.limit, set(removed))
            from runtime_idle import automatic_plan, maintain_locked
            actions = automatic_plan(self, plan['rows'], projects, set(removed))
            archives = maintain_locked(self, records, actions, removed, skipped)
            for archive in archives:
                if archive['removed']:
                    row = next(r for r in plan['rows'] if r['id'] == archive['id'])
                    totals = projects[row['project']]
                    totals['projected_bytes'] -= row['bytes']
                    totals['over_limit'] = totals['projected_bytes'] > self.limit
            pressure(plan['rows'], projects, self.limit, set(removed))
            from runtime_archives import summary
            for name, totals in projects.items():
                if name != '_suite':
                    totals['archive_usage'] = summary(self, name)
                    from runtime_pins import review_locked
                    try:
                        totals['pin_review'] = review_locked(self, name, records, periodic=True)
                    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                        totals['pin_review'] = dict(errors=[str(exc)])
        return dict(removed=removed, skipped=skipped, projects=projects,
                    archives=archives if monitor else [])

    def lease(self, token, *, timeout=0):
        if not re.fullmatch('[0-9a-f]{32}', token):
            raise ValueError('Invalid owner ID')
        return process_lock(guard(self.meta / 'locks' / (token[:2] + '.lock')), timeout=timeout)

    def _retire(self, path, *, tests=False, recheck=None):
        # Keep a closed task out of future project routing. Never follow a linked tree.
        aliases, readonly = check_available(path, tests=tests)
        for member in readonly:
            if guard(member).lstat().st_nlink != 1:
                raise ValueError('changed_fixture_file')
            member.chmod(stat.S_IWRITE | stat.S_IREAD)
        for alias in aliases:
            # Remove only the fixture link itself, before recursive cleanup.
            guard(alias.parent)
            if alias.is_symlink():
                alias.unlink()
            elif os.path.isjunction(alias):
                alias.rmdir()
            else:
                raise ValueError('changed_fixture_link')
        routing = runtime_base() / 'sc2/routing.json'
        if not routing.exists() or not path.is_relative_to(self.base / 'projects'):
            if recheck:
                recheck()
            shutil.rmtree(guard(path))
            return
        with process_lock(guard(routing.with_name('routing.lock')), timeout=2):
            index = read(routing)
            keep = {key: value for key, value in index.items() if not Path(value).is_relative_to(path)}
            if recheck:
                recheck()
            shutil.rmtree(guard(path))
            if keep != index:
                write(routing, keep)


def output_store(source, runtime):
    """Nested outputs share the enclosing task's quota and lifetime."""
    from sc2_integration_runtime import runtime_location
    if task_parent(source, WORKSPACE / '.runtime'):
        return None
    if runtime != runtime_location(source):
        return None  # caller-supplied service storage has its own lifetime
    if os.environ.get('SC2_AGENT_RUNTIME_ROOT'):
        return Store(runtime_base())
    primary = project_identity_path(WORKSPACE, load_project_config(WORKSPACE))
    if source == primary or source.is_relative_to(WORKSPACE):
        return Store()
    return Store(runtime.parent)


@contextmanager
def output_directory(source, path, *, build_id=None, defer=False):
    """Claim only new outputs, never import old runs into the retention policy."""
    purpose = path.parent.name
    parent = path.parent.parent
    if purpose in SERVICE_OUTPUTS:
        from sc2_integration_runtime import runtime_location
        runtime = runtime_location(source)
        store = output_store(source, runtime) if parent in (runtime / 'sc2', runtime_base() / 'sc2') else None
    else:
        store = output_store(source, parent)
    project = str(source)
    if store is None:
        guard(path).mkdir(parents=True, exist_ok=False)
        yield
        return
    with store.lock():
        records = store.records()
        store._sweep(records, project)
        guard(path).mkdir(parents=True, exist_ok=False)
        item = store._register(records, path, project, purpose, 'output', source)
        if build_id:
            item['build_id'] = build_id
            write(store.index, records)
    try:
        yield
    except BaseException:
        store.finish(item['id'], failed=True)
        raise
    if not defer:
        store.finish(item['id'])


def discard_stage(path):
    """Only called on an exclusive staging directory created by this invocation."""
    try:
        fingerprint(path)
        shutil.rmtree(path)
    except (ValueError, OSError) as exc:
        warnings.warn(f'Retained staging directory {path}: {exc}', RuntimeWarning)


def finish_package(source, archive, passed, *, snapshot_matches=False):
    """Close deferred package ownership. Preserve the assembly on unverified failures."""
    area = guard(Path(archive).parent)
    if area.parent.name != 'galaxy-runtime' or not re.fullmatch('[0-9a-f]{12}', area.name):
        return
    from sc2_integration_runtime import runtime_location
    if area.parent.parent != runtime_location(source):
        return
    store = output_store(source, area.parent.parent)
    token = read(area / OWNER)
    if store:
        item = store.records().get(token)
        if not item or item['path'] != str(area) or item['status'] != 'active':
            return
        store._verify(item)
    if snapshot_matches and (area / 'assembly').is_dir():
        discard_stage(area / 'assembly')
    if store:
        store.finish(token, failed=not passed)


@contextmanager
def use_build(source, folder):
    """Protect a build during validation, including its controlled check.json write."""
    token = read(folder / OWNER)
    store = output_store(source, folder.parent.parent) if token else None
    if not store:
        yield
        return
    with store.lease(token, timeout=30):
        item = store.records()[token]
        if store._verify(item) != folder:
            raise ValueError('Foreign build')
        clean = store._snapshot(item)['signature'] == item.get('signature')
        yield
        if clean:
            with store.lock():
                records = store.records()
                records[token].update(store._snapshot(item), finished=time.time())
                write(store.index, records)


def _matches(folder, manifest):
    if read(folder / 'manifest.json') != json.loads(json.dumps(manifest)):
        return False
    expected = manifest['files'][manifest['entry']].replace('\r\n', '\n')
    return guard(folder / 'AgentGenerated.galaxy').read_text('utf8') == expected


def matching_build(source, parent, manifest):
    """Only reuse identical generated files. Runtime proof tokens are single-use."""
    if manifest.get('runtime_marker'):
        return None
    store = output_store(source, parent.parent)
    if not store:
        task = task_parent(source, WORKSPACE / '.runtime')
        if task and parent.is_relative_to(task / '_state'):
            for folder in guard(parent).glob('*'):
                try:
                    if re.fullmatch('[0-9a-f]{32}', folder.name) and _matches(folder, manifest):
                        return folder
                except (OSError, ValueError):
                    continue
        return None
    for item in sorted(store.records().values(), key=lambda r: r['finished'], reverse=True):
        if item['purpose'] != 'galaxy-builds' or item['source'] != str(source) or item['status'] != 'success':
            continue
        try:
            with store.lease(item['id']):
                folder = store._verify(item)
                if folder.parent != parent or store._snapshot(item)['signature'] != item['signature']:
                    continue
                if not _matches(folder, manifest):
                    continue
                with store.lock():
                    records = store.records()
                    records[item['id']]['finished'] = time.time()
                    write(store.index, records)
                return folder
        except (ValueError, OSError, KeyError):
            continue
    return None
