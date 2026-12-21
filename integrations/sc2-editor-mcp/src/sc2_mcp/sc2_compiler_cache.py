"""Reuse only fully verified translation units. Never cache GUI decisions."""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading

# Store immutable JSON, not the dictionaries decorated by the GUI layer.
_LIMIT = 2 * 1024 * 1024
_SLOTS = 16
_memory = OrderedDict()
_lock = threading.Lock()


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).digest()


def identity(workspace, request, core_hash, large):
    """Bind search order, flags, context and implementation before looking up an entry."""
    module = Path(__file__).resolve().parent
    sources = [hashlib.sha256((module / name).read_bytes()).hexdigest() for name in
               ("sc2_compiler_adapter.py", "sc2_compiler_bindings.py", "sc2_compiler_cache.py", "sc2_compiler_functions.py")]
    doc = request.get("document")
    context = None if doc is None else {k: v for k, v in doc.items() if k not in ("hashes", "libraries")}
    flags = {k: v for k, v in request.items() if k not in ("files", "document")}
    return _hash([str(workspace.resolve()), sys.executable, sys.version, core_hash, sources,
                  large, flags, context, list(request["files"])])


def _proof(key, request, report, payload):
    """The worker certifies that the lexical closure equals the loaded set."""
    loaded = report["loaded"]
    if not loaded or request["entry"] not in loaded:
        return None
    for name, expected in loaded.items():
        if hashlib.sha256(request["files"][name].encode()).hexdigest() != expected:
            return None
    doc = request.get("document")
    evidence = None
    if doc is not None:
        evidence = [[(k, v) for k, v in doc[field].items() if k in loaded]
                    for field in ("hashes", "libraries")]
    return _hash([key.hex(), hashlib.sha256(payload).hexdigest(), evidence])


def _path(workspace, key, functions=False, xml=False, *, official=False):
    directory = workspace / ".runtime" / "sc2-compiler-cache"
    path = directory / (f"functions-{key[0] % 4}.bin" if functions else f"{key[0] % _SLOTS:02d}.bin")
    if xml:
        path = directory / f"xml-{key[0] % 4}.bin"
    if official:
        path = directory / "official-xml.bin"
    if path.resolve() != path.absolute():
        raise ValueError("redirected cache path")
    return path



# Store changed blocks in one transaction, then atomically publish the manifest.
# A race or interrupted publish is a miss. Callers check the whole digest.
_FRAME = b'\x00SC2\xab\xda\x07\x00'


def _blocks(path, key, data, limit, crypt, manifest=None):
    import sqlite3
    import os
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    from contextlib import closing

    # DPAPI protects one random key and the ordered digest list together.
    # A fresh nonce per write allows clean blocks to keep their ciphertext.
    if data is not None:
        import pywintypes
        try:
            with path.open('rb') as stream:
                previous = crypt.CryptUnprotectData(stream.read(65536), key, None, None, 1)[1]
            if previous.startswith(_FRAME):
                manifest = previous[len(_FRAME):]
        except (OSError, ValueError, pywintypes.error):
            pass
    if data is None and (not manifest or len(manifest) < 64):
        return
    secret = manifest[:32] if manifest else AESGCM.generate_key(bit_length=256)
    cipher = AESGCM(secret)
    path = path.with_suffix('.sqlite3')
    if path.resolve() != path.absolute():
        raise ValueError('redirected cache blocks')
    if data is None and not path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, limit + 4096)
        if data is None:
            db.execute("BEGIN")
            if not manifest or len(manifest) % 32:
                return
            result = bytearray()
            for i in range(32, len(manifest), 32):
                digest = manifest[i:i+32]
                row = db.execute("SELECT payload FROM blocks WHERE digest=?", (digest,)).fetchone()
                if not row or not isinstance(row[0], bytes):
                    return
                try:
                    part = cipher.decrypt(row[0][:12], row[0][12:], digest)
                except InvalidTag:
                    return
                if len(result) + len(part) > limit or hashlib.sha256(part).digest() != digest:
                    return
                result.extend(part)
            return bytes(result)

        # Bound physical block sizes even for a single large compressed section.
        parts = {}
        order = bytearray(secret)
        for i, part in enumerate(data.split(_FRAME)):
            if i:
                part = _FRAME + part
            for start in range(0, len(part), 512 << 10):
                block = part[start:start + (512 << 10)]
                digest = hashlib.sha256(block).digest()
                parts[digest] = block
                order.extend(digest)
        if len(order) > 60000:
            return
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS blocks(digest BLOB PRIMARY KEY, payload BLOB)")
        old = set()
        stale = []
        for digest, payload in db.execute("SELECT digest,payload FROM blocks"):
            if digest in parts:
                try:
                    if cipher.decrypt(payload[:12], payload[12:], digest) == parts[digest]:
                        old.add(digest)
                except (ValueError, TypeError, InvalidTag):
                    pass
            else:
                stale.append((digest,))
        db.executemany("DELETE FROM blocks WHERE digest=?", stale)
        for digest in parts.keys() - old:
            nonce = os.urandom(12)
            blob = nonce + cipher.encrypt(nonce, parts[digest], digest)
            db.execute("INSERT OR REPLACE INTO blocks VALUES(?,?)", (digest, blob))
        return bytes(order), (len(parts) - len(old), len(old))


def _disk(workspace, key, data=None, *, functions=False, xml=False, official=False):
    # Optional Windows user-bound integrity protection. No plaintext fallback.
    try:
        import win32crypt
        import pywintypes
    except ImportError:
        return None
    import sqlite3
    try:
        path = _path(workspace, key, official=True) if official else _path(workspace, key, functions, xml)
        limit = (48 << 20) if xml else (12 << 20) if functions else _LIMIT
        if data is not None and len(data) > limit:
            return None
        stats = None
        if data is None:
            with path.open("rb") as stream:
                blob = stream.read(limit + 4097)
            if not blob or len(blob) > limit + 4096:
                return None
            decoded = win32crypt.CryptUnprotectData(blob, key, None, None, 1)[1]
            if (functions or xml) and decoded.startswith(_FRAME):
                return _blocks(path, key, None, limit, win32crypt, decoded[len(_FRAME):])
            return decoded
        if (functions or xml) and len(data) >= 256 << 10:
            try:
                result = _blocks(path, key, data, limit, win32crypt)
            except ImportError:
                result = None
            if result:
                order, stats = result
                data = _FRAME + order
        blob = win32crypt.CryptProtectData(data, "SC2Compiler", key, None, None, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        output = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        tmp = Path(output.name)
        try:
            with output:
                output.write(blob)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return stats
    except (ImportError, OSError, ValueError, TypeError, RuntimeError, pywintypes.error, sqlite3.Error):
        return None


def lookup(workspace, key, request, persistent):
    with _lock:
        data = _memory.get(key)
        if data is not None:
            _memory.move_to_end(key)
    promote = persistent and data is not None
    if data is None and persistent:
        data = _disk(workspace, key)
    if not data or not 32 < len(data) <= _LIMIT:
        return None
    try:
        report = json.loads(data[32:])
        if _proof(key, request, report, data[32:]) == data[:32]:
            if promote and _disk(workspace, key) != data:
                _disk(workspace, key, data)
            return report
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return None


def remember(workspace, key, request, report, persistent):
    if not (report["ok"] and report["verified"] and report["compile_verified"]
            and report["dependencies_complete"] and report["coverage"].get("input_integrity") is True
            and not report.get("gaps") and not report["recovery"]):
        return
    payload = json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode()
    if len(payload) + 32 > _LIMIT:
        return
    proof = _proof(key, request, report, payload)
    if proof is None:
        return
    data = proof + payload
    with _lock:
        _memory[key] = data
        _memory.move_to_end(key)
        while len(_memory) > _SLOTS:
            _memory.popitem(last=False)
    if persistent:
        _disk(workspace, key, data)


def function_cache(workspace, identity, payload=None):
    """Separate DPAPI namespace for bounded function records. Never load Python objects."""
    key = hashlib.sha256(b'function-records-v1' + identity).digest()
    if payload is not None:
        return _disk(workspace, key, hashlib.sha256(key + payload).digest() + payload, functions=True)
    data = _disk(workspace, key, functions=True)
    if data and len(data) > 32 and hashlib.sha256(key + data[32:]).digest() == data[:32]:
        return data[32:]
