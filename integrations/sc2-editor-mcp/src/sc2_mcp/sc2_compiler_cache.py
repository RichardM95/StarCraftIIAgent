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
               ("sc2_compiler_adapter.py", "sc2_compiler_bindings.py", "sc2_compiler_cache.py")]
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


def _path(workspace, key):
    directory = workspace / ".runtime" / "sc2-compiler-cache"
    path = directory / f"{key[0] % _SLOTS:02d}.bin"
    if path.resolve() != path.absolute():
        raise ValueError("redirected cache path")
    return path


def _disk(workspace, key, data=None):
    # Optional Windows user-bound integrity protection. No plaintext fallback.
    try:
        import win32crypt
        import pywintypes
    except ImportError:
        return None
    try:
        path = _path(workspace, key)
        if data is None:
            with path.open("rb") as stream:
                blob = stream.read(_LIMIT + 4097)
            if not blob or len(blob) > _LIMIT + 4096:
                return None
            return win32crypt.CryptUnprotectData(blob, key, None, None, 1)[1]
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
    except (OSError, ValueError, RuntimeError, pywintypes.error):
        return None


def lookup(workspace, key, request, persistent):
    with _lock:
        data = _memory.get(key)
        if data is not None:
            _memory.move_to_end(key)
    if data is None and persistent:
        data = _disk(workspace, key)
    if not data or not 32 < len(data) <= _LIMIT:
        return None
    try:
        report = json.loads(data[32:])
        if _proof(key, request, report, data[32:]) == data[:32]:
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
