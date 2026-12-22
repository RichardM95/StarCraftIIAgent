"""On-demand, same-user Windows transport for read-only Catalog queries."""
from __future__ import annotations

import hashlib
import json
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from sc2_integration_runtime import process_lock
from sc2_services import paused, receive

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
PIPE = r"\\.\pipe\sc2graph-"
MAX_REPLY = 32 << 20


def settings(local=False):
    """Only share processes with the same runtime, sources and project config."""
    config = ROOT / "agent-config.json"
    if (os.name != "nt" or not config.is_file() or os.environ.get("SC2_AGENT_RUNTIME_ROOT")
            or os.environ.get("SC2_GRAPH_SERVICE") == "0"):
        return None
    if paused(ROOT):
        return None
    idle = int(os.environ.get("SC2_GRAPH_IDLE_SECONDS", "300"))
    if not 1 <= idle <= 3600:
        return None
    import ctypes
    key = [str(ROOT), sys.executable, sys.version, idle, os.environ.get("SC2_MODS_PATH"),
           ctypes.windll.shell32.IsUserAnAdmin(), os.environ.get("USERPROFILE"), local]
    digest = hashlib.sha256(json.dumps(key).encode())
    # Keep the same case-insensitive Windows selection and hash every byte.
    # scandir propagates enumeration errors instead of silently omitting tools.
    with os.scandir(TOOLS) as entries:
        scripts = sorted(Path(e.path) for e in entries
                         if e.name.lower().startswith("sc2") and e.name.lower().endswith(".py"))
    for path in [config, *scripts, TOOLS / "sc2_ui_messages.json",
                 ROOT / "integrations/sc2-editor-mcp/src/sc2_mcp/graph_reuse.py"]:
        digest.update(path.name.encode())
        with open(path, "rb", buffering=0) as source:
            digest.update(hashlib.sha256(source.read()).digest())
    state = (ROOT / ".runtime/queries" if local else
             Path(os.environ["LOCALAPPDATA"]) / "StarCraftIIAgent" / "queries")
    return state / digest.hexdigest()[:32], idle


def _credential(data, *, decrypt=False):
    """Use Windows user-bound DPAPI. Never publish a plaintext workspace key."""
    import ctypes as c

    class Blob(c.Structure):
        _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]

    source = Blob(len(data), c.cast(c.c_char_p(data), c.c_void_p))
    target = Blob()
    api = c.windll.crypt32
    transform = api.CryptUnprotectData if decrypt else api.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN keeps unattended clients noninteractive.
    if not transform(c.byref(source), None, None, None, None, 1, c.byref(target)):
        raise c.WinError()
    try:
        return c.string_at(target.data, target.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(target.data))


def _running(folder):
    try:
        with process_lock(folder / "owner.lock"):
            return False
    except BlockingIOError:
        return True


def _endpoint(folder, start, local=False):
    endpoint = folder / "endpoint.json"
    if not start and not endpoint.is_file():
        return None
    with process_lock(folder / "start.lock", timeout=6):
        if not _running(folder):
            if not start:
                return None
            if paused(ROOT):
                return None
            endpoint.unlink(missing_ok=True)
            # The child holds owner.lock until all its handles are closed.
            subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), folder.name, str(int(local))],
                             cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True,
                             creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        deadline = time.monotonic() + 5
        while not endpoint.is_file():
            if time.monotonic() >= deadline:
                return None
            time.sleep(.025)
        info = json.loads(endpoint.read_bytes())
        if local:
            info["key"] = _credential(bytes.fromhex(info["protected"]), decrypt=True).hex()
        return info


def _exchange(endpoint, message):
    # JSON only. Never unpickle a message received from another process.
    name = bytes.fromhex(endpoint["name"]).hex()
    with Client(PIPE + name, family="AF_PIPE", authkey=bytes.fromhex(endpoint["key"])) as conn:
        conn.send_bytes(json.dumps(message).encode())
        return json.loads(conn.recv_bytes(MAX_REPLY))


def request(message):
    """Any IPC failure falls back to the original in-process validation path."""
    control = message["op"] in ("status", "stop")
    try:
        scope = settings()
        if not scope:
            return None
        folder, _ = scope
        try:
            endpoint = _endpoint(folder, not control)
        except PermissionError:
            endpoint = None
        else:
            if endpoint is None and not control:
                return None
        if endpoint is None:
            # Some MCP hosts can write only to the selected workspace.
            alternate = settings(local=True)
            if not alternate:
                return None
            folder = alternate[0]
            endpoint = _endpoint(folder, not control, local=True)
        if not endpoint:
            return None
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
        return None
    result = queue.Queue(1)

    def exchange():
        try:
            reply = _exchange(endpoint, message)
            if message["op"] == "stop" and reply and not reply.get("running"):
                deadline = time.monotonic() + 4
                while _running(folder):
                    if time.monotonic() >= deadline:
                        result.put(None)
                        return
                    time.sleep(.025)
            result.put(reply)
        except (OSError, EOFError, KeyError, ValueError, TypeError, AuthenticationError):
            result.put(None)

    threading.Thread(target=exchange, daemon=True).start()
    try:
        return result.get(timeout=5 if control else 60)
    except queue.Empty:
        return None


def query(args, argv, language):
    if (args.no_service or args.db or args.graph or args.allow_stale or args.official_cache
            or args.campaigns_dir or args.allow_partial_official_cache or args.allow_incomplete_dependencies):
        return False
    return _send_query(argv[argv.index(args.command):], language, args.verify_input_hashes,
                       args.locale, not args.no_auto_rebuild)


def fast_query(argv):
    """Recognize only the unambiguous default scope. Worker still parses the command."""
    if len(argv) < 3 or argv[0] != "--ui-language" or argv[1] not in ("zh-CN", "en"):
        return None
    options = set()
    pos = 2
    while pos < len(argv) and argv[pos] in ("--no-auto-rebuild", "--verify-input-hashes"):
        options.add(argv[pos])
        pos += 1
    if (pos == len(argv) or argv[pos] not in {"find", "show", "providers", "stats", "path",
            "unit-chain", "actor-chain", "production-chain", "ability-chain", "unresolved"}
            or any(arg.split("=", 1)[0] in {"--help", "-h", "--project-id", "--ui-language",
                                            "--no-service"} for arg in argv[pos:])):
        return None
    return _send_query(argv[pos:], argv[1], "--verify-input-hashes" in options, None,
                       "--no-auto-rebuild" not in options)


def _send_query(argv, language, strict, locale, auto):
    response = request(dict(op="query", argv=argv, language=language, strict=strict, locale=locale, auto=auto))
    if not isinstance(response, dict) or not response.get("ok"):
        return False
    row = response["results"][0]
    sys.stdout.write(row["stdout"])
    sys.stderr.write(row["stderr"])
    return True


class Handler:
    def __init__(self):
        import runpy
        from sc2_graph_session import Inputs
        self.module = runpy.run_path(str(TOOLS / "sc2-catalog-query.py"))
        self.parser = self.module["build_parser"]()
        self.session = Inputs()
        self.catalog = Inputs()
        self.calls = 0
        self.context = {}

    def close(self):
        self.context.clear()
        self.session.reset()
        self.catalog.reset()

    def check_catalog(self, message):
        # MCP already selected the project and checked dependency completeness.
        # Keep its original manifest-only contract and recheck the generation.
        from types import SimpleNamespace
        from sc2_catalog_inputs import changed_input, read_manifest
        from sc2_paths import catalog_output_dir
        path = catalog_output_dir(ROOT) / "catalog.sqlite"
        if str(path) != message["path"]:
            return None
        manifest = read_manifest(path)
        if (manifest["dependencies"]["status"] != "complete"
                or manifest["build_id"] != message["build"]
                or hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest() != message["digest"]):
            return None
        self.catalog.poll()
        known = self.catalog.prepare(SimpleNamespace(path=path), manifest, [], False)
        change = changed_input(path, [known.get(k) or Path(k) for k in manifest["files"]],
                               expected_manifest=manifest, known=known)
        if change or not self.catalog.poll():
            self.catalog.reset()
            return None
        return dict(ok=True, validation=self.catalog.metrics)

    def handle(self, message):
        from sc2_catalog_inputs import manifest_context
        token = manifest_context.set(self.context)
        try:
            return self._handle(message)
        finally:
            manifest_context.reset(token)

    def _handle(self, message):
        from sc2_graph_session import execute
        from sc2_components import component_session
        op = message["op"]
        if op == "catalog":
            return component_session(self.check_catalog)(message)
        if op not in ("query", "batch") or message["language"] not in ("en", "zh-CN"):
            return None

        @component_session
        def load(args):
            args.no_auto_rebuild = not message["auto"]
            args.locale = message["locale"]
            # Read with the same project/locale checks as load_store but
            # leave any rebuild and publication to the original CLI.
            return self.module["read_store"](args, self.module["auto_context"](args))

        payload = (message["payload"] if op == "batch"
                   else dict(argv=message["argv"], strict=message["strict"]))
        return execute(payload, self.parser,
                       load, self.module["dispatch"], self.session, message["language"])


def _run(folder, idle, local):
    import secrets
    endpoint = folder / "endpoint.json"
    name, key = secrets.token_hex(20), secrets.token_bytes(32)
    incoming = queue.Queue(32)
    handler = Handler()
    with Listener(PIPE + name, family="AF_PIPE", authkey=key) as listener:
        def accept():
            while True:
                try:
                    incoming.put(listener.accept())
                except (AuthenticationError, EOFError):
                    continue
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()
        temp = endpoint.with_suffix(".tmp")
        info = dict(name=name, protected=_credential(key).hex()) if local else dict(name=name, key=key.hex())
        temp.write_text(json.dumps(info), encoding="ascii")
        temp.replace(endpoint)
        deadline = time.monotonic() + idle
        try:
            if paused(ROOT):
                return
            while time.monotonic() < deadline:
                try:
                    conn = receive(incoming, deadline, lambda: settings(local) == (folder, idle))
                except queue.Empty:
                    break
                with conn:
                    try:
                        if not conn.poll(3):
                            continue
                        message = json.loads(conn.recv_bytes(1 << 20))
                        op = message["op"]
                        if op in ("status", "stop"):
                            reply = dict(ok=True, running=op != "stop", pid=os.getpid(), calls=handler.calls, idle_seconds=idle,
                                         watched=len(handler.session.watch.handles),
                                         catalog_watched=len(handler.catalog.watch.handles))
                        else:
                            handler.calls += 1
                            reply = None
                            try:
                                if settings(local) == (folder, idle):
                                    reply = handler.handle(message)
                                    if settings(local) != (folder, idle):
                                        reply = None
                            except (Exception, SystemExit):
                                handler.close()
                            deadline = time.monotonic() + idle
                        payload = json.dumps(reply).encode()
                        conn.send_bytes(payload if len(payload) <= MAX_REPLY else b"null")
                        if op == "stop":
                            break
                    except (EOFError, OSError, ValueError, KeyError, TypeError):
                        continue
        finally:
            handler.close()
            endpoint.unlink(missing_ok=True)


def main(scope, local):
    scope_settings = settings(local)
    if not scope_settings:
        return
    folder, idle = scope_settings
    if folder.name != scope:
        return
    try:
        with process_lock(folder / "owner.lock"):
            _run(folder, idle, local)
    except BlockingIOError:
        pass


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] == "1")
