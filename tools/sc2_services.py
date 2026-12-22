"""Manage only authenticated SC2 workers launched from this checkout."""
import argparse
import json
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time

from sc2_integration_runtime import WORKSPACE as ROOT, process_lock


def marker(root):
    return root / ".runtime/services.paused"


def paused(root):
    try:
        marker(root).stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def receive(incoming, deadline, current):
    """Retire obsolete idle workers without interrupting a request or extending its TTL."""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise queue.Empty
        try:
            return incoming.get(timeout=min(remaining, 10))
        except queue.Empty:
            if time.monotonic() >= deadline or not current():
                raise


def identity(argv, root):
    """The absolute launch script, not a copied endpoint or PID file, defines ownership."""
    tools = root / "tools"
    if len(argv) == 4 and argv[1] == "-B" and Path(argv[2]) == tools / "sc2_compiler_service.py":
        if re.fullmatch("[a-f0-9]{64}", argv[3]):
            return "compiler", root / ".runtime/compiler-service" / argv[3]
    if len(argv) == 5 and argv[1] == "-B" and Path(argv[2]) == tools / "sc2_graph_auto.py":
        if re.fullmatch("[a-f0-9]{32}", argv[3]) and argv[4] in ("0", "1"):
            state = (root / ".runtime/queries" if argv[4] == "1" else
                     (Path(os.environ["LOCALAPPDATA"]) / "StarCraftIIAgent/queries").resolve())
            return "graph", state / argv[3]
    adapter = root / "integrations/sc2-editor-mcp/src/sc2_mcp/sc2_compiler_adapter.py"
    if (len(argv) == 7 and argv[1:4] == ["-I", "-B", "-S"] and Path(argv[4]) == adapter
            and Path(argv[5]) == root and argv[6] == "resident"):
        return "compiler-child", None


def workers(root):
    import psutil
    result = {}
    for proc in psutil.process_iter(["name"]):
        if not (proc.info["name"] or "").lower().startswith("python"):
            continue
        try:
            owner = identity(proc.cmdline(), root)
            if owner:
                result.setdefault(owner, []).append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return result


def control(kind, folder, processes, stop, deadline):
    """Authenticate the pipe and verify its live owner before requesting shutdown."""
    from multiprocessing.connection import Client
    from sc2_graph_auto import PIPE, _credential
    from sc2_compiler_service import PIPE as compiler_pipe
    endpoint = folder / "endpoint.json"
    if endpoint.resolve() != endpoint.absolute():
        raise ValueError("Redirected endpoint")
    info = json.loads(endpoint.read_bytes())
    key = (_credential(bytes.fromhex(info["protected"]), decrypt=True)
           if "protected" in info else bytes.fromhex(info["key"]))
    pipe = (PIPE if kind == "graph" else compiler_pipe) + bytes.fromhex(info["name"]).hex()

    def send(op):
        import ctypes
        from ctypes import wintypes

        with Client(pipe, family="AF_PIPE", authkey=key) as conn:
            # Check the actual pipe peer on both connections, including after a restart.
            server = wintypes.DWORD()
            if not ctypes.windll.kernel32.GetNamedPipeServerProcessId(
                    wintypes.HANDLE(conn.fileno()), ctypes.byref(server)):
                raise ctypes.WinError()
            if not any(p.pid == server.value and p.is_running() for p in processes):
                raise ValueError("Pipe owner changed")
            if time.monotonic() >= deadline:
                raise TimeoutError("Control deadline expired")
            conn.send_bytes(json.dumps({"op": op}).encode())
            return json.loads(conn.recv_bytes(65536))

    status = send("status")
    pid = status["pid"]
    if not any(p.pid == pid and p.is_running() for p in processes):
        raise ValueError("Live endpoint belongs to another process")
    if stop:
        reply = send("stop")
        if reply["pid"] != pid or reply["running"]:
            raise ValueError("Stop not acknowledged")
    return reply if stop else status


def manage(root, action, timeout):
    stop = action in ("pause", "stop")
    deadline = time.monotonic() + timeout
    found = workers(root)
    reports = []
    for (kind, folder), processes in found.items():
        if folder is None:
            continue
        row = dict(service=kind, scope=folder.name, pids=[p.pid for p in processes])
        reports.append(row)
        result = queue.Queue(1)

        def run(kind=kind, folder=folder, processes=processes, result=result):
            try:
                result.put(control(kind, folder, processes, stop, deadline))
            except Exception as exc:
                result.put({"error": type(exc).__name__, "detail": str(exc)[:200]})

        threading.Thread(target=run, daemon=True).start()
        try:
            row.update(result.get(timeout=max(0, deadline - time.monotonic())))
        except queue.Empty:
            row["error"] = "timeout"
    if stop:
        while True:
            remaining = workers(root)
            if not remaining or time.monotonic() >= deadline:
                break
            time.sleep(.1)
    else:
        remaining = found
    pids = sorted(p.pid for group in remaining.values() for p in group)
    return dict(workspace=str(root), paused=paused(root), services=reports,
                remaining_pids=pids, ok=not pids if stop else all("error" not in r for r in reports))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "stop", "pause", "resume"])
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--ui-language", choices=["zh-CN", "en", "auto"])
    args = parser.parse_args()
    if not 1 <= args.timeout <= 600:
        parser.error("timeout must be between 1 and 600 seconds")
    path = marker(ROOT)
    try:
        if args.action == "status":
            report = manage(ROOT, args.action, args.timeout)
        else:
            lock = path.with_suffix(".lock")
            if path.resolve() != path or lock.resolve() != lock:
                raise ValueError("Redirected service state")
            with process_lock(lock):
                if args.action == "pause":
                    path.touch()
                if args.action == "resume":
                    path.unlink(missing_ok=True)
                    report = dict(ok=True, paused=False, workspace=str(ROOT))
                else:
                    report = manage(ROOT, args.action, args.timeout)
    except (OSError, ValueError, ImportError, KeyError) as exc:
        report = dict(ok=False, error=str(exc))
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
