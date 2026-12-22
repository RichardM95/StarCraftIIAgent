"""Authenticated per-user Windows coverage service. Only JSON crosses the pipe."""
import hashlib
import json
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading
import time
import zlib

from sc2_graph_auto import _credential, _running
from sc2_integration_runtime import process_lock
from sc2_services import paused, receive

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
SRC = ROOT / 'integrations/sc2-editor-mcp/src'
PIPE = r'\\.\pipe\sc2compiler-'
LIMIT = 192 << 20


def settings():
    if os.name != 'nt' or os.getenv('SC2_COMPILER_SERVICE') == '0' or os.getenv('SC2_AGENT_RUNTIME_ROOT'):
        return None
    import ctypes
    if paused(ROOT):
        return None
    idle = int(os.getenv('SC2_COMPILER_IDLE_SECONDS', '300'))
    if not 1 <= idle <= 3600:
        return None
    scope = (str(ROOT), sys.executable, sys.version, idle, ctypes.windll.shell32.IsUserAnAdmin(),
             sorted((k, v) for k, v in os.environ.items() if k.startswith(('SC2_', 'PYTHON'))
                    and k != 'SC2_COMPILER_CACHE'))
    digest = hashlib.sha256(json.dumps(scope).encode())
    for folder in (TOOLS, SRC / 'sc2_mcp'):
        with os.scandir(folder) as entries:
            paths = sorted(Path(e.path) for e in entries if e.name.lower().endswith('.py'))
        for path in paths:
            digest.update(path.name.encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    config = ROOT / 'agent-config.json'
    if config.exists():
        digest.update(hashlib.sha256(config.read_bytes()).digest())
    folder = ROOT / '.runtime/compiler-service' / digest.hexdigest()
    if folder.resolve() != folder:
        return None
    return folder, idle


def exchange(folder, message):
    endpoint = folder / 'endpoint.json'
    with process_lock(folder / 'start.lock', timeout=6):
        if not _running(folder):
            if message['op'] not in ('coverage', 'compile'):
                return {'running': False}
            if paused(ROOT):
                return None
            endpoint.unlink(missing_ok=True)
            subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()), folder.name],
                             cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True,
                             creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        deadline = time.monotonic() + 5
        while not endpoint.is_file():
            if time.monotonic() > deadline:
                return None
            time.sleep(.025)
        info = json.loads(endpoint.read_bytes())
        key = _credential(bytes.fromhex(info['protected']), decrypt=True)
    with Client(PIPE + bytes.fromhex(info['name']).hex(), family='AF_PIPE', authkey=key) as conn:
        conn.send_bytes(json.dumps(message, ensure_ascii=False).encode())
        payload = conn.recv_bytes(LIMIT)
        if message.get('formatted') and payload.startswith(b'CLI2 '):
            metadata, rendered = payload.split(b'\n', 1)
            decoder = zlib.decompressobj()
            raw = decoder.decompress(rendered, LIMIT)
            if not decoder.eof or decoder.unused_data:
                return None
            rendered = raw if message.get('binary_output') else raw.decode('utf-8')
            return dict(json.loads(metadata[5:]), rendered=rendered)
        reply = json.loads(payload)
    if message['op'] == 'stop' and reply and not reply.get('running'):
        # The acknowledgement precedes child shutdown and owner.lock release.
        # Do not let a subsequent auto-start contact the retiring listener.
        deadline = time.monotonic() + 5
        while _running(folder):
            if time.monotonic() >= deadline:
                return None
            time.sleep(.025)
    return reply


def request(message):
    """Bound startup, authentication and reply waits. On failure run locally."""
    result = queue.Queue(1)

    def run():
        try:
            scope = settings()
            reply = exchange(scope[0], message) if scope else None
            result.put(reply if scope and settings() == scope else None)
        except (EOFError, OSError, zlib.error, AuthenticationError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
            result.put(None)

    threading.Thread(target=run, daemon=True).start()
    try:
        return result.get(timeout=600 if message['op'] in ('coverage', 'compile') else 6)
    except queue.Empty:
        return None


def _formatted_json(result):
    """Match json.dumps(..., ensure_ascii=False, indent=2) for report data.

    Mappings repeat long escaped paths, metadata strings and field names.
    Cache them only during this render. Flush chunks to bound the parts list.
    """
    from json.encoder import encode_basestring
    from functools import lru_cache

    quoted = lru_cache(maxsize=4096)(encode_basestring)
    chunks, parts = [], []
    newlines = ['\n' + '  ' * depth for depth in range(64)]
    separators = [',' + line for line in newlines]

    @lru_cache(maxsize=512)
    def field(name):
        return encode_basestring(name) + ': '

    def emit(value, depth):
        if len(parts) > 32768:
            chunks.append(''.join(parts).encode())
            parts.clear()
        kind = type(value)
        if kind is str:
            parts.append(quoted(value) if len(value) < 1024 else encode_basestring(value))
        elif kind is int:
            parts.append(str(value))
        elif value is None:
            parts.append('null')
        elif kind is bool:
            parts.append('true' if value else 'false')
        elif kind is dict:
            if not value:
                parts.append('{}')
                return
            parts.append('{')
            prefix = newlines[depth+1]
            for key, child in value.items():
                parts.append(prefix)
                parts.append(field(key))
                emit(child, depth+1)
                prefix = separators[depth+1]
            parts.append(newlines[depth])
            parts.append('}')
        elif kind is list or kind is tuple:
            if not value:
                parts.append('[]')
                return
            parts.append('[')
            prefix = newlines[depth+1]
            for child in value:
                parts.append(prefix)
                emit(child, depth+1)
                prefix = separators[depth+1]
            parts.append(newlines[depth])
            parts.append(']')
        else:
            parts.append(json.dumps(value, ensure_ascii=False))

    try:
        emit(result, 0)
        chunks.append(''.join(parts).encode())
        return b''.join(chunks)
    except (TypeError, IndexError):
        return json.dumps(result, ensure_ascii=False, indent=2).encode()


def _official_summaries(session, disk):
    # Only immutable projections of successfully parsed XML cross requests.
    # _verified_files validates containment and hashes the current bytes first.
    import pyexpat
    from sc2_mcp import sc2_compiler_cache as cache
    key = cache._hash(['official-xml-v1', str(ROOT), sys.version, pyexpat.EXPAT_VERSION,
                       hashlib.sha256((TOOLS / 'sc2_official.py').read_bytes()).hexdigest()])
    if getattr(session, 'official_key', None) != key:
        session.official_key = key
        session.official_xml = {}
        session.official_saved = None
        if disk:
            data = cache._disk(ROOT, key, official=True)
            if data and len(data) > 32 and hashlib.sha256(key + data[32:]).digest() == data[:32]:
                try:
                    rows = json.loads(data[32:])
                    if isinstance(rows, dict):
                        session.official_xml = rows
                        session.official_saved = data[:32]
                except (ValueError, RecursionError):
                    pass
    return dict(session.official_xml)


def _publish_summaries(session, summaries, disk):
    from sc2_mcp import sc2_compiler_cache as cache
    if not summaries or len(summaries) > 4096:
        return
    if session.official_xml == summaries and (not disk or session.official_saved):
        return
    session.official_xml = summaries
    session.official_saved = None
    if disk:
        raw = json.dumps(summaries, separators=(',', ':')).encode()
        key = session.official_key
        digest = hashlib.sha256(key + raw).digest()
        cache._disk(ROOT, key, digest + raw, official=True)
        session.official_saved = digest


def handle(message, session):
    from sc2_components import close_components
    from sc2_mcp.trigger_coverage import resident, compact
    from sc2_mcp import sc2_compiler_adapter as adapter
    # Requests are serialized. Explicit disk reuse never leaks to a memory-only job.
    os.environ['SC2_COMPILER_CACHE'] = 'disk' if message.get('disk') else 'memory'
    adapter.worker.stats = {}
    if message['op'] == 'compile':
        req = message['request']
        if (set(req) - {'entry', 'files', 'document', 'explicit_natives'}
                or not isinstance(req['files'], dict) or req['entry'] not in req['files']):
            return None
        result = adapter.analyze(ROOT, req)
        if result['status'] == 'unavailable':
            return None
        return dict(report=result, stats=dict(pid=os.getpid(), compiler=adapter.worker.stats))
    path = Path(message['path'])
    if not path.is_absolute():
        raise ValueError('absolute target required')
    session.stats = {}
    try:
        # Only this serial server suspends cycle scans during the large XML
        # allocation burst. Never change the calling MCP process's GC policy.
        import gc
        from sc2_official import graph_summaries
        disk = bool(message.get('disk'))
        summaries = _official_summaries(session, disk)
        token = graph_summaries.set(summaries)
        enabled = gc.isenabled()
        gc.disable()
        try:
            report = resident(path, message['context'], session, compact_output=bool(message.get('compact')))
            if report['complete']:
                _publish_summaries(session, summaries, disk)
        finally:
            graph_summaries.reset(token)
            if enabled:
                gc.enable()
            if session.stats.get('gui_generation') != 'reused':
                session.rendered = (None, None)
                gc.collect()
        stats = dict(pid=os.getpid(), compiler=adapter.worker.stats, **session.stats)
        if message.get('formatted') and report['complete'] and not message.get('compact'):
            # Only presentation is cached. Always compare the newly verified report.
            result = dict(schema=1, read_only=True, targets=[dict(target=str(path), report=report)], complete=True)
            previous, payload = getattr(session, 'rendered', (None, None))
            wire = (bool(message.get('binary_output')), result)
            if previous != wire:
                encoded = _formatted_json(result)
                if wire[0] and os.linesep != '\n':
                    encoded = encoded.replace(b'\n', os.linesep.encode())
                if len(encoded) > LIMIT:
                    return None
                payload = zlib.compress(encoded, level=1)
                session.rendered = wire, payload
            return b'CLI2 ' + json.dumps(dict(stats=stats)).encode() + b'\n' + payload
        return dict(report=compact(report) if message.get('compact') else report, stats=stats)
    finally:
        close_components()


def serve(folder, idle):
    sys.path.insert(0, str(SRC))
    from sc2_mcp.trigger_incremental import CoverageSession
    from sc2_mcp import sc2_compiler_adapter as adapter
    adapter.worker = adapter.ResidentWorker()
    session = CoverageSession()
    endpoint = folder / 'endpoint.json'
    name, key = secrets.token_hex(20), secrets.token_bytes(32)
    incoming = queue.Queue(8)
    calls = 0
    with Listener(PIPE + name, family='AF_PIPE', authkey=key) as listener:
        def accept():
            while True:
                try:
                    incoming.put(listener.accept())
                except (AuthenticationError, EOFError):
                    continue
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()
        temp = endpoint.with_suffix('.tmp')
        temp.write_text(json.dumps(dict(name=name, protected=_credential(key).hex())), encoding='ascii')
        temp.replace(endpoint)
        deadline = time.monotonic() + idle
        try:
            if paused(ROOT):
                return
            while time.monotonic() < deadline:
                try:
                    conn = receive(incoming, deadline, lambda: settings() == (folder, idle))
                except queue.Empty:
                    break
                with conn:
                    try:
                        if not conn.poll(3):
                            continue
                        message = json.loads(conn.recv_bytes(LIMIT))
                        op = message['op']
                        if op in ('status', 'stop'):
                            reply = dict(running=op != 'stop', pid=os.getpid(), calls=calls, idle_seconds=idle)
                        elif op in ('coverage', 'compile'):
                            if settings() != (folder, idle):
                                return
                            calls += 1
                            try:
                                reply = handle(message, session)
                            except Exception:
                                session = CoverageSession()
                                reply = None
                            if settings() != (folder, idle):
                                return
                            deadline = time.monotonic() + idle
                        else:
                            continue
                        data = (reply if isinstance(reply, bytes) else
                                json.dumps(reply, ensure_ascii=False, separators=(',', ':')).encode())
                        conn.send_bytes(data if len(data) <= LIMIT else b'null')
                        if op == 'stop':
                            break
                    except (EOFError, OSError, KeyError, TypeError, ValueError):
                        continue
        finally:
            adapter.worker.close()
            endpoint.unlink(missing_ok=True)


if __name__ == '__main__':
    scope = settings()
    if scope and scope[0].name == sys.argv[1]:
        folder, idle = scope
        with process_lock(folder / 'owner.lock'):
            serve(folder, idle)
