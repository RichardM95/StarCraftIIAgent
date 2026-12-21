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

from sc2_graph_auto import _credential, _running
from sc2_integration_runtime import process_lock

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
SRC = ROOT / 'integrations/sc2-editor-mcp/src'
PIPE = r'\\.\pipe\sc2compiler-'
LIMIT = 192 << 20


def settings():
    if os.name != 'nt' or os.getenv('SC2_COMPILER_SERVICE') == '0' or os.getenv('SC2_AGENT_RUNTIME_ROOT'):
        return None
    import ctypes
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
            if message['op'] != 'coverage':
                return {'running': False}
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
        conn.send_bytes(json.dumps(message).encode())
        return json.loads(conn.recv_bytes(LIMIT))


def request(message):
    """Bound startup, authentication and reply waits. On failure run locally."""
    result = queue.Queue(1)

    def run():
        try:
            scope = settings()
            reply = exchange(scope[0], message) if scope else None
            result.put(reply if scope and settings() == scope else None)
        except (EOFError, OSError, AuthenticationError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
            result.put(None)

    threading.Thread(target=run, daemon=True).start()
    try:
        return result.get(timeout=600 if message['op'] == 'coverage' else 6)
    except queue.Empty:
        return None


def handle(message, session):
    from sc2_components import close_components
    from sc2_mcp.trigger_pipeline import target_for
    from sc2_mcp.trigger_coverage import analyze, compact
    path = Path(message['path'])
    if not path.is_absolute():
        raise ValueError('absolute target required')
    session.stats = {}
    try:
        target = target_for(path, generation_context=message['context'], _documents=session.documents)
        report = analyze(target, check_static=True, session=session)
        return dict(report=compact(report) if message.get('compact') else report,
                    stats=dict(pid=os.getpid(), **session.stats))
    finally:
        close_components()


def serve(folder, idle):
    sys.path.insert(0, str(SRC))
    from sc2_mcp.trigger_incremental import CoverageSession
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
            while time.monotonic() < deadline:
                try:
                    conn = incoming.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    break
                with conn:
                    try:
                        if not conn.poll(3):
                            continue
                        message = json.loads(conn.recv_bytes(1 << 20))
                        op = message['op']
                        if op in ('status', 'stop'):
                            reply = dict(running=op != 'stop', pid=os.getpid(), calls=calls, idle_seconds=idle)
                        elif op == 'coverage':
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
                        data = json.dumps(reply, ensure_ascii=False, separators=(',', ':')).encode()
                        conn.send_bytes(data if len(data) <= LIMIT else b'null')
                        if op == 'stop':
                            break
                    except (EOFError, OSError, KeyError, TypeError, ValueError):
                        continue
        finally:
            endpoint.unlink(missing_ok=True)


if __name__ == '__main__':
    folder, idle = settings()
    if folder.name == sys.argv[1]:
        with process_lock(folder / 'owner.lock'):
            serve(folder, idle)
