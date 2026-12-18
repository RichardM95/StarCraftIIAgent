"""Per-project change stamps for implicit, read-only SC2Graph lookups only."""
import ctypes as ct
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from pathlib import Path

from . import source_context as sources
from .storage import atomic_write, inventory_batches, _inventory_directory


class _BasicInfo(ct.Structure):
    _fields_ = [('created', ct.c_int64), ('accessed', ct.c_int64), ('written', ct.c_int64),
                ('changed', ct.c_int64), ('attributes', ct.c_uint32)]


class _FileInfo(ct.Structure):
    # BY_HANDLE_FILE_INFORMATION uses DWORD-aligned FILETIMEs.
    _fields_ = [('attributes', ct.c_uint32), ('times', ct.c_uint32 * 6),
                ('volume', ct.c_uint32), ('size_hi', ct.c_uint32), ('size_lo', ct.c_uint32),
                ('links', ct.c_uint32), ('id_hi', ct.c_uint32), ('id_lo', ct.c_uint32)]


class _StatBasic(ct.Structure):
    # FILE_STAT_BASIC_INFORMATION (FileStatBasicByNameInfo).
    _fields_ = [(name, ct.c_uint64) for name in
                ('file_id', 'created', 'accessed', 'written', 'changed', 'allocated', 'size')] + [
        (name, ct.c_uint32) for name in
        ('attributes', 'tag', 'links', 'device', 'characteristics', 'reserved')
    ] + [('volume', ct.c_uint64), ('file_id128', ct.c_byte * 16)]


def _by_name_query():
    try:
        query = ct.WinDLL('kernelbase', use_last_error=True).GetFileInformationByName
        query.argtypes = (ct.c_wchar_p, ct.c_int, ct.POINTER(_StatBasic), ct.c_uint32)
        query.restype = ct.c_int
        return query
    except (AttributeError, OSError):
        return None


def _matches(query, key, previous):
    info = _StatBasic()
    if not query(key, 3, ct.byref(info), ct.sizeof(info)):
        return None
    # Match the DWORD volume serial and split 64-bit values from the handle
    # API. Never publish a new stamp without hashing under a read handle.
    if not info.changed or info.links != 1 or info.attributes & 0x410 or info.tag:
        return False
    return previous == [info.volume & 0xffffffff, info.file_id >> 32, info.file_id & 0xffffffff,
                        info.size >> 32, info.size & 0xffffffff, info.created, info.written, info.changed]


def _ntfs(context):
    if os.name != 'nt':
        return False
    api = ct.WinDLL('kernel32', use_last_error=True)
    for drive in {Path(p).anchor for p in context['inventories']}:
        fs = ct.create_unicode_buffer(32)
        if (not drive or api.GetDriveTypeW(drive) != 3 or
                not api.GetVolumeInformationW(drive, None, 0, None, None, None, fs, len(fs))
                or fs.value != 'NTFS'):
            return False
    return True


def _read_stamp(api, handle):
    basic, info = _BasicInfo(), _FileInfo()
    if (not api.GetFileInformationByHandleEx(handle, 0, ct.byref(basic), ct.sizeof(basic))
            or not api.GetFileInformationByHandle(handle, ct.byref(info))):
        raise ct.WinError(ct.get_last_error())
    if not basic.changed or info.links != 1 or info.attributes & 0x400:
        raise OSError('Unreliable file identity')
    return [info.volume, info.id_hi, info.id_lo, info.size_hi, info.size_lo,
            basic.created, basic.written, basic.changed]


def _recheck(api, root, read, restricted):
    # Retain only the current chain. Deny rename/deletion while a directory
    # is in use, and still check attributes before and after each batch.
    chain = []
    basic = _BasicInfo()

    def release(depth):
        while len(chain) > depth:
            api.CloseHandle(chain.pop()[1])

    def check(directory):
        if not restricted():
            return _inventory_directory(directory)
        paths = (*reversed(directory.parents), directory)
        for index, path in enumerate(paths):
            if index < len(chain) and chain[index][0] != path:
                release(index)
            if index == len(chain):
                # Include LIST_DIRECTORY: attributes alone do not block rename.
                # SHARE_READ, BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
                handle = ct.c_void_p(api.CreateFileW(str(path), 0x81, 1, None, 3, 0x2200000, None))
                if handle.value == ct.c_void_p(-1).value:
                    raise ct.WinError(ct.get_last_error())
                chain.append((path, handle))
            if (not api.GetFileInformationByHandleEx(chain[index][1], 0, ct.byref(basic), ct.sizeof(basic))
                    or basic.attributes & 0x410 != 0x10):
                raise OSError('Cannot verify directory chain')
        release(len(paths))

    try:
        return {name: read(name, path) for batch in inventory_batches(root, check_directory=check, native_paths=True)
                for name, path in batch}
    finally:
        release(0)


_WORKERS = 6
_SETUP_WORKERS = 3


def _scan(context, old):
    import msvcrt
    api = ct.WinDLL('kernel32', use_last_error=True)
    api.CreateFileW.restype = ct.c_void_p
    query = _by_name_query() if old else None
    leases = None
    if old:
        from . import graph_oplocks
    stamps_by_root = {}

    def inventory(root):
        expected = context['inventories'][str(root)]
        def read(name, path):
            nonlocal query, leases
            key = str(path)
            previous = old.get(key) if name in expected else None
            if previous and query:
                match = _matches(query, key, previous)
                if match:
                    return expected[name], previous, key
                if match is None:
                    # Some restricted tokens deny the API for all paths.
                    query = None
            if previous and query is None:
                if leases is None:
                    leases = graph_oplocks.pool(api)
                if leases.reuse(key, previous, _read_stamp):
                    return expected[name], previous, key
                # OVERLAPPED is required for oplocks. Changed files always
                # go through the synchronous guarded hash path below.
                candidate = ct.c_void_p(api.CreateFileW(key, 0x80000000, 1, None, 3, 0x40200000, None))
                if candidate.value != ct.c_void_p(-1).value:
                    try:
                        if _read_stamp(api, candidate) == previous:
                            if leases.retain(key, candidate):
                                candidate = None
                            return expected[name], previous, key
                    finally:
                        if candidate is not None:
                            api.CloseHandle(candidate)
            # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, OPEN_REPARSE_POINT.
            # Deny concurrent writers and replacements until hashing finishes.
            handle = ct.c_void_p(api.CreateFileW(key, 0x80000000, 1, None, 3, 0x200000, None))
            if handle.value == ct.c_void_p(-1).value:
                raise ct.WinError(ct.get_last_error())
            fd = None
            try:
                stamp = _read_stamp(api, handle)
                if previous == stamp:
                    digest = expected[name]
                else:
                    # The CRT owns the same handle until os.close. No second
                    # path lookup can substitute another file for the hash.
                    fd = msvcrt.open_osfhandle(handle.value, os.O_RDONLY | os.O_BINARY)
                    with open(fd, 'rb', buffering=0, closefd=False) as stream:
                        digest = sources._hash_guarded(Path(path), opened=stream)
                        if stamp != _read_stamp(api, handle):
                            raise OSError('File changed during scan')
                return digest, stamp, key
            finally:
                if fd is None:
                    api.CloseHandle(handle)
                else:
                    os.close(fd)
        # Each root owns its directory chain. Cold scans already parallelize
        # file hashing, so never fan them out across roots as well.
        rows = (sources._read_inventory(root, read) if not old else
                _recheck(api, root, read, lambda: query is None))
        stamps_by_root[str(root)] = {key: stamp for _, stamp, key in rows.values()}
        return {name: digest for name, (digest, _, _) in rows.items()}

    def map_roots(inspect, roots, external):
        if not old or len(roots) < 2:
            yield from map(inspect, roots)
            return
        # Probe by name on small components first. Only the handle fallback
        # benefits from parallel opens, especially across different directories.
        remaining = sorted(roots, key=lambda root: len(roots[root]), reverse=True)
        while remaining and query is not None:
            yield inspect(remaining.pop())
        if not remaining:
            return
        # Completion-port registration is serialized. Fewer submitters help
        # when populating the pool. This hint never decides cache validity.
        building = leases is None or len(leases.live) * 2 < len(old)
        workers = _SETUP_WORKERS if building else _WORKERS
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pending = [pool.submit(copy_context().run, inspect, root) for root in remaining]
            try:
                external()
                for future in pending:
                    yield future.result()
            finally:
                for future in pending:
                    future.cancel()

    sources._check_sources(context, inventory, map_roots=map_roots)
    return {key: stamp for root in context['inventories']
            for key, stamp in stamps_by_root[root].items()}


def _load(path, identity):
    try:
        checksum, payload = path.read_bytes().split(b'\n', 1)
        if checksum == hashlib.sha256(payload).hexdigest().encode():
            data = json.loads(payload)
            if data['identity'] == identity and isinstance(data['files'], dict):
                return data['files']
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return {}


def verify(context, state, project_id, *, seed=False):
    """Only publish observations after the entire source check succeeds."""
    path = state / 'sc2graph' / ('changes-' + project_id + '.cache')
    identity = [1, context['source_context_id']]
    try:
        if not _ntfs(context):
            raise OSError('No supported change stamps')
        old = {} if seed else _load(path, identity)
        files = _scan(context, old)
    except (OSError, AttributeError):
        sources.assert_source_context_current(context)
        return
    if files != old:
        payload = sources._canonical(dict(identity=identity, files=files))
        try:
            atomic_write(path, hashlib.sha256(payload).hexdigest().encode() + b'\n' + payload)
        except OSError:
            pass  # A read-only cache can miss the acceleration, not the validation.
