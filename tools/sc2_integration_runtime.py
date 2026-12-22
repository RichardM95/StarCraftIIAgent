"""Shared paths, process locks and source boundaries for SC2 integration adapters."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
import subprocess
import sys

WORKSPACE = Path(__file__).resolve().parents[1]


def user_config_path():
    base = Path(os.environ.get('LOCALAPPDATA', Path.home() / '.config'))
    return Path(os.environ.get('SC2_AGENT_INTEGRATION_CONFIG', base / 'StarCraftIIAgent/integrations.json'))


def user_config():
    path = user_config_path()
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}


def runtime_base():
    override = os.environ.get('SC2_AGENT_RUNTIME_ROOT')
    # Keep neutral routing/slot metadata with the tool installation. Windows
    # packaged Python may redirect LOCALAPPDATA writes into a protected cache.
    return Path(override).resolve() if override else WORKSPACE / '.runtime/integrations'


def runtime_location(target):
    """Resolve the integration state without initializing a project directory."""
    target = Path(target).resolve()
    key = hashlib.sha256(str(target).casefold().encode()).hexdigest()[:20]
    if os.environ.get('SC2_AGENT_RUNTIME_ROOT'):
        return runtime_base() / 'projects' / key
    from sc2_paths import project_data_dir, load_project_config
    if target.is_relative_to(WORKSPACE):
        from runtime_storage import task_parent
        task = task_parent(target, WORKSPACE / '.runtime')
        if task:
            return task / '_state' / key / 'runtime/integrations'
        data = WORKSPACE.with_name(WORKSPACE.name + '-data') / 'projects' / key
    else:
        data = project_data_dir(WORKSPACE, load_project_config(WORKSPACE), primary=target)
    if data is None:
        raise ValueError('An explicit Components project is required')
    return data / 'runtime/integrations'


def renew_task(target):
    """Renew only a registered Components task, never adopt an arbitrary path."""
    base = WORKSPACE / '.runtime'
    path = Path(target).absolute()
    if not path.is_relative_to(base / 'projects'):
        return
    from runtime_storage import OWNER, PURPOSES, Store, read, task_parent
    area = task_parent(path.resolve() / OWNER, base)
    if area is None:
        return
    store = Store(base)
    token = read(area / OWNER)
    item = store.records().get(token)
    if not item or item['purpose'] not in PURPOSES:
        return
    tracked = item['pinned'] or item.get('pin_info', {}).get('unpinned_at')
    if item['status'] != 'active' and not tracked:
        return
    # Explicit release or a new reader after unpin always bypasses coalescing.
    if 'release' not in item and not item.get('pin_info', {}).get('unpinned_at'):
        if tracked:
            last = item.get('last_reference', {})
            if last.get('reference') == str(path) and 0 <= time.time() - last['at'] < 300:
                return
        elif 0 <= time.time() - item.get('heartbeat', 0) < 300:
            return
    from runtime_idle import heartbeat
    heartbeat(store, token, path)


def renew_arguments(arguments):
    for arg in arguments:
        value = arg.split('=', 1)[-1] if arg.startswith('--') else arg
        if '.runtime/projects/' in value.lower().replace('\\', '/'):
            renew_task(value)


def project_runtime(target):
    renew_task(target)
    runtime = runtime_location(target)
    if not os.environ.get('SC2_AGENT_RUNTIME_ROOT') and not runtime.is_relative_to(WORKSPACE):
        from sc2_paths import ensure_project_data
        ensure_project_data(runtime.parents[1])
    return runtime


def guard_source_changes(root, paths):
    """One policy for transactions, imported candidates and worker integration."""
    root = Path(root).absolute()
    if any(p.casefold() == 'publish' for p in root.parts):
        raise ValueError('publish/ is not an editing target')
    for name in paths:
        relative = str(name).replace('\\', '/')
        parts = relative.split('/')
        if any(p.casefold() == 'publish' for p in parts):
            raise ValueError('publish/ is not an editing target')
        leaf = parts[-1]
        if leaf.casefold() == 'mapscript.galaxy' or re.fullmatch(r'Lib.*\.galaxy', leaf, flags=re.I):
            raise ValueError('Generated Galaxy is read-only; edit the hand-authored source referenced by Triggers: ' + relative)


def run_module(package, module, arguments):
    python = WORKSPACE / 'integrations' / package / '.venv/Scripts/python.exe'
    if not python.is_file():
        print(json.dumps({'ok': False, 'error': {'code': 'runtime_missing',
            'message': 'Run the workspace integration installer first', 'path': str(python)}}))
        return 2
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8',
           'SC2_AGENT_WORKSPACE': str(WORKSPACE)}
    return subprocess.call(runtime_command(package, module, arguments), env=env)


def venv_base(environment, *, strict_io=False):
    # Resolve the actual interpreter paired with this venv, even when a
    # different checkout was the last one registered with the desktop host.
    try:
        for line in (environment / 'pyvenv.cfg').read_text(encoding='utf-8-sig').splitlines():
            key, _, value = line.partition('=')
            if key.strip() == 'home':
                python = Path(value.strip()) / 'python.exe'
                if python.is_absolute() and stat.S_ISREG(python.stat().st_mode):
                    return str(python)
    except (FileNotFoundError, ValueError):
        pass
    except OSError:
        if strict_io:
            raise
    return None


def runtime_command(package, module, arguments):
    environment = WORKSPACE / 'integrations' / package / '.venv'
    python = venv_base(environment)
    if not python:
        python = user_config().get('base_python') or getattr(sys, '_base_executable', sys.executable)
        if not Path(python).is_file():
            python = getattr(sys, '_base_executable', sys.executable)
    return [str(python), '-E', '-S', '-X', 'utf8', str(WORKSPACE / 'tools/sc2_integration_bootstrap.py'),
            '--environment', str(environment), '-m', module, *arguments]


@contextmanager
def process_lock(path, *, timeout=0):
    """OS-owned lock: released on crash, with no stale PID file deletion."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        if stream.seek(0, 2) == 0:
            stream.write(b'\0')
            stream.flush()
        deadline = time.monotonic() + timeout
        while True:
            stream.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if os.name == 'nt':
                    winerror = getattr(exc, 'winerror', None)
                    # The CRT reports a held byte-range lock as EACCES when
                    # msvcrt.locking does not expose a native error code.
                    contended = winerror == 33 if winerror is not None else exc.errno == errno.EACCES
                else:
                    contended = exc.errno in {errno.EAGAIN, errno.EWOULDBLOCK}
                if not contended:
                    raise
                if time.monotonic() >= deadline:
                    raise BlockingIOError('Integration resource is busy: ' + str(path)) from exc
                time.sleep(0.025)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
