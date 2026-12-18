"""Read-only SC2Graph evidence must not weaken explicit context checks."""
import os
from contextvars import ContextVar
from threading import Barrier, get_ident

import pytest

from sc2_mcp import graph_changes as changes, source_context as sources
from sc2_mcp.errors import SC2Error
from sc2_mcp.service import Service


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv('SC2_AGENT_RUNTIME_ROOT', str(tmp_path / 'runtime'))
    root = tmp_path / 'Map.SC2Map'
    root.mkdir()
    (root / 'DocumentInfo').write_text('<DocInfo/>')
    (root / 'MapScript.galaxy').write_text('void A() {}')
    (root / 'Extra.txt').write_bytes(b'ABCD')
    service = Service(tmp_path / 'state')
    pid = service.projects.open(str(root), False, 'auto', [], None)['project_id']
    context = service.prepare_dependencies(pid, _graph_scan=True)
    hashes = []
    original = sources._hash_guarded

    def track(path, **kwargs):
        if path.is_relative_to(root):
            hashes.append(path.name)
        return original(path, **kwargs)

    monkeypatch.setattr(sources, '_hash_guarded', track)
    return service, pid, root, context, hashes


def test_incremental_restart_touch_and_strict_context(project):
    service, pid, root, ctx, hashes = project
    if not changes._ntfs(ctx):
        pytest.skip('requires fixed NTFS')
    service = Service(service.state)
    key = ctx['source_context_id']
    service.source_context(pid, key, _graph_scan=True)
    assert hashes == []
    path = root / 'Extra.txt'
    stamp = path.stat()
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2000000000))
    service.source_context(pid, key, _graph_scan=True)
    assert hashes == ['Extra.txt']
    hashes.clear()
    service.source_context(pid, key, _graph_scan=True)
    assert hashes == []
    service.source_context(pid, key)
    assert sorted(hashes) == ['DocumentInfo', 'Extra.txt', 'MapScript.galaxy']


@pytest.mark.parametrize('mutation', ['edit', 'replace', 'add', 'delete', 'rename'])
def test_inventory_changes_are_stale(project, mutation):
    service, pid, root, ctx, hashes = project
    path = root / 'Extra.txt'
    stamp = path.stat()
    if mutation in ('edit', 'replace'):
        if mutation == 'replace':
            fresh = root / 'fresh.txt'
            fresh.write_bytes(b'DCBA')
            fresh.replace(path)
        else:
            path.write_bytes(b'DCBA')
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    elif mutation == 'add':
        (root / 'new.txt').write_text('new')
    elif mutation == 'rename':
        path.rename(root / 'renamed.txt')
    else:
        path.unlink()
    with pytest.raises(SC2Error) as exc:
        service.source_context(pid, ctx['source_context_id'], _graph_scan=True)
    assert exc.value.code == 'source_context_stale'


def test_unclosed_writer_is_not_accepted(project):
    service, pid, root, ctx, hashes = project
    with (root / 'Extra.txt').open('r+b', buffering=0) as writer:
        writer.write(b'DCBA')
        with pytest.raises(SC2Error) as exc:
            service.source_context(pid, ctx['source_context_id'], _graph_scan=True)
        assert exc.value.code == 'source_context_stale'


@pytest.fixture
def retained(project, monkeypatch):
    from sc2_mcp import graph_oplocks
    service, pid, root, ctx, _ = project
    if not changes._ntfs(ctx):
        pytest.skip('requires fixed NTFS')
    monkeypatch.setattr(changes, '_by_name_query', lambda: None)
    api = changes.ct.WinDLL('kernel32', use_last_error=True)
    leases = graph_oplocks._Pool(api)
    monkeypatch.setattr(graph_oplocks, 'pool', lambda api: leases)

    def recheck():
        service.source_context(pid, ctx['source_context_id'], _graph_scan=True)

    try:
        recheck()
        assert str(root / 'Extra.txt') in leases.live
        yield leases, recheck, root / 'Extra.txt'
    finally:
        leases.stop()
        assert not leases.live and not leases.pending


@pytest.mark.parametrize('action', ['write', 'replace', 'delete', 'rename', 'open_writer'])
def test_retained_handles_break_on_changes(retained, action):
    leases, recheck, path = retained
    stamp = path.stat()
    if action == 'replace':
        fresh = path.with_name('fresh')
        fresh.write_bytes(b'DCBA')
        fresh.replace(path)
    elif action == 'write':
        path.write_bytes(b'DCBA')
    elif action == 'delete':
        path.unlink()
    elif action == 'rename':
        path.rename(path.with_name('renamed'))
    else:
        with path.open('r+b', buffering=0) as writer:
            writer.write(b'DCBA')
            with pytest.raises(SC2Error) as exc:
                recheck()
            assert exc.value.code == 'source_context_stale'
        return
    if path.exists():
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with pytest.raises(SC2Error) as exc:
        recheck()
    assert exc.value.code == 'source_context_stale'


def test_retained_file_with_new_hardlink_is_rejected(retained):
    leases, recheck, path = retained
    os.link(path, path.parent.parent / 'outside-link')
    with pytest.raises(SC2Error) as error:
        recheck()
    assert error.value.code == 'hardlinked_file'


def test_retained_rechecks_stamps_and_releases_idle_handles(retained, project, monkeypatch):
    from sc2_mcp import graph_oplocks
    import time
    leases, recheck, path = retained
    hashes = project[-1]
    previous = leases.live.copy()
    recheck()
    assert previous == leases.live and not hashes
    stamp = path.stat()
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2000000000))
    recheck()
    assert hashes == ['Extra.txt']
    monkeypatch.setattr(graph_oplocks, '_IDLE', 0)
    deadline = time.monotonic() + 4
    while leases.pending and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not leases.pending and not leases.live
    monkeypatch.setattr(graph_oplocks, '_LIMIT', 0)
    recheck()
    assert not leases.live and hashes == ['Extra.txt']


@pytest.mark.parametrize('failure', [None, 'io', 'mutation', 'external'])
def test_parallel_handle_checks_are_atomic(project, monkeypatch, failure):
    service, pid, root, ctx, hashes = project
    if not changes._ntfs(ctx):
        pytest.skip('requires fixed NTFS')
    sibling = root.parent / 'Second.SC2Mod'
    sibling.mkdir()
    file = sibling / 'test.txt'
    file.write_bytes(b'ABCD')
    ctx['inventories'][str(sibling)] = sources._inventory(sibling)
    ctx['fingerprints'][str(file)] = ctx['inventories'][str(sibling)][file.name]
    external = root.parent / 'external.bin'
    external.write_bytes(b'ABCD')
    ctx['fingerprints'][str(external)] = sources._hash_file(external)
    ctx['source_context_id'] = sources._context_id(ctx)
    changes.verify(ctx, service.state, pid, seed=True)
    hashes.clear()
    cache = service.state / 'sc2graph' / ('changes-' + pid + '.cache')
    original = cache.read_bytes()
    if failure == 'mutation':
        file.write_bytes(b'DCBA')
    if failure == 'external':
        external.write_bytes(b'DCBA')

    caller = get_ident()
    marker = ContextVar('request')
    barrier = Barrier(2, timeout=5)
    visited = set()
    check = changes._recheck

    def watch(api, path, read, restricted):
        assert get_ident() != caller and marker.get() == pid
        visited.add(path)
        barrier.wait()
        if failure == 'io' and path == sibling:
            raise OSError('cannot verify file identity')
        return check(api, path, read, restricted)

    monkeypatch.setattr(changes, '_by_name_query', lambda: None)
    monkeypatch.setattr(changes, '_recheck', watch)
    token = marker.set(pid)
    try:
        if failure in ('mutation', 'external'):
            with pytest.raises(SC2Error, match='来源') as error:
                changes.verify(ctx, service.state, pid)
            assert error.value.code == 'source_context_stale'
        else:
            changes.verify(ctx, service.state, pid)
    finally:
        marker.reset(token)
    assert visited == {root, sibling}
    assert sorted(hashes) == (['DocumentInfo', 'Extra.txt', 'MapScript.galaxy'] if failure == 'io' else [])
    assert cache.read_bytes() == original


@pytest.mark.parametrize('fail', [False, True])
def test_restricted_scan_pins_and_releases_directories(project, monkeypatch, fail):
    service, pid, root, ctx, hashes = project
    if not changes._ntfs(ctx):
        pytest.skip('requires fixed NTFS')
    child = root / 'sub'
    child.mkdir()
    (child / 'item.txt').write_bytes(b'data')
    ctx = service.prepare_dependencies(pid, _graph_scan=True)
    hashes.clear()
    monkeypatch.setattr(changes, '_by_name_query', lambda: None)
    original = changes._read_stamp
    moved = root.with_name('Moved.SC2Map')
    attempts = []

    def probe(api, handle):
        if not attempts:
            with pytest.raises(PermissionError) as error:
                root.rename(moved)
            attempts.append(error.value.winerror)
            if fail:
                raise OSError('interrupted scan')
        return original(api, handle)

    monkeypatch.setattr(changes, '_read_stamp', probe)
    service.source_context(pid, ctx['source_context_id'], _graph_scan=True)
    assert attempts == [32]
    assert sorted(hashes) == (['DocumentInfo', 'Extra.txt', 'MapScript.galaxy', 'item.txt'] if fail else [])
    root.rename(moved)
    moved.rename(root)


@pytest.mark.parametrize('reason', ['unsupported', 'corrupt', 'missing', 'io'])
def test_fallback_rehashes_every_file(project, reason, monkeypatch):
    service, pid, root, ctx, hashes = project
    cache = service.state / 'sc2graph' / ('changes-' + pid + '.cache')
    if reason == 'unsupported':
        monkeypatch.setattr(changes, '_ntfs', lambda _: False)
    elif reason == 'io':
        def unavailable(*args):
            raise OSError('no change information')
        monkeypatch.setattr(changes, '_scan', unavailable)
    elif reason == 'missing':
        cache.unlink(missing_ok=True)
    else:
        cache.parent.mkdir(exist_ok=True)
        cache.write_bytes(b'corrupt')
    service.source_context(pid, ctx['source_context_id'], _graph_scan=True)
    assert sorted(hashes) == ['DocumentInfo', 'Extra.txt', 'MapScript.galaxy']


@pytest.mark.parametrize('denied', [False, True])
def test_name_query_reuses_only_verified_stamps(project, monkeypatch, denied):
    service, pid, root, ctx, hashes = project
    if not changes._ntfs(ctx):
        pytest.skip('requires fixed NTFS')
    cache = service.state / 'sc2graph' / ('changes-' + pid + '.cache')
    old = changes._load(cache, [1, ctx['source_context_id']])
    calls, handles = [], []
    original = changes._read_stamp

    def track(*args):
        handles.append(original(*args))
        return handles[-1]

    def query(key, kind, ptr, size):
        calls.append(key)
        if denied:
            return 0
        assert kind == 3 and size == 104
        info = ptr._obj
        volume, hi, lo, sh, sl, created, written, changed = old[key]
        info.volume, info.file_id, info.size = volume | (1 << 40), hi << 32 | lo, sh << 32 | sl
        info.created, info.written, info.changed, info.links = created, written, changed, 1
        return 1

    monkeypatch.setattr(changes, '_read_stamp', track)
    monkeypatch.setattr(changes, '_by_name_query', lambda: query)
    service.source_context(pid, ctx['source_context_id'], _graph_scan=True)
    assert len(calls) == (1 if denied else len(old))
    assert len(handles) == (len(old) if denied else 0)
    assert not hashes


@pytest.mark.parametrize('field', ['links', 'tag', 'attributes', 'changed', 'file_id', 'volume', 'size'])
def test_name_query_rejects_unsafe_or_changed_metadata(field):
    def query(key, kind, ptr, size):
        info = ptr._obj
        info.volume, info.file_id, info.size = 1, 2, 3
        info.created, info.written, info.changed, info.links = 4, 5, 6, 1
        setattr(info, field, 0x400)
        return 1

    assert changes._matches(query, 'sample', [1, 0, 2, 0, 3, 4, 5, 6]) is False
