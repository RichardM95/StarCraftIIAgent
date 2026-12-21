"""Read-only, process-local SC2Graph query sessions. No network listener."""
from __future__ import annotations

from collections import defaultdict
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import stat
from pathlib import Path
import sys
import time

from sc2_catalog_inputs import _path_batches
from sc2_components import SUFFIXES
from sc2_i18n import current_language


class DirectoryWatch:
    """Windows change signals remain armed between requests, including while idle."""

    def __init__(self):
        self.handles = {}
        if os.name != "nt":
            return
        import ctypes as c
        from ctypes import wintypes as w
        kernel = c.WinDLL("kernel32", use_last_error=True)
        self.open = kernel.FindFirstChangeNotificationW
        self.open.argtypes = [w.LPCWSTR, w.BOOL, w.DWORD]
        self.open.restype = w.HANDLE
        self.invalid = w.HANDLE(-1).value
        self.wait = kernel.WaitForSingleObject
        self.wait.argtypes = [w.HANDLE, w.DWORD]
        self.wait.restype = w.DWORD
        self.rearm = kernel.FindNextChangeNotification
        self.release = kernel.FindCloseChangeNotification
        for fn in (self.rearm, self.release):
            fn.argtypes = [w.HANDLE]
            fn.restype = w.BOOL

    def bind(self, directories):
        self.close()
        if os.name != "nt" or len(directories) > 256:
            return
        for directory in directories:
            # Names, attributes, size, writes, creation and security changes.
            handle = self.open(str(directory), False, 0x15F)
            if not handle or handle == self.invalid:
                self.close()
                return
            self.handles[directory] = handle

    def poll(self):
        dirty = set()
        for directory, handle in self.handles.items():
            status = self.wait(handle, 0)
            if status == 258:  # WAIT_TIMEOUT
                continue
            if status != 0 or not self.rearm(handle):
                self.close()
                return None
            dirty.add(directory)
        return dirty

    def close(self):
        for handle in self.handles.values():
            self.release(handle)
        self.handles.clear()


class Inputs:
    """Reuse only canonical path proofs, never a previous freshness verdict."""

    def __init__(self, watch=None):
        self.watch = watch or DirectoryWatch()
        self.reset()

    def reset(self):
        self.watch.close()
        self.identity = None
        self.groups = {}
        self.owners = {}
        self.components = {}
        self.dirty = set()
        self.metrics = {}
        self.stats_cache = None

    def poll(self):
        dirty = self.watch.poll()
        if dirty is None:
            self.reset()
            return False
        if dirty:
            self.stats_cache = None
        self.dirty.update(dirty)
        return not dirty

    def prepare(self, store, manifest, mods, strict, graph=None):
        identity = (str(store.path), manifest, tuple(map(str, mods)))
        # Resolution and official content verification run on every request.
        # Compare each provider and its ordered outgoing edges independently.
        dependencies = defaultdict(list)
        if graph:
            for edge in graph["edges"]:
                dependencies[edge["source"]].append(edge)
        components = {Path(node["path"]): (node, dependencies[key])
                      for key, node in (graph or {}).get("nodes", {}).items()}
        if self.identity != identity or not self.watch.handles:
            self.reset()
            self.identity = identity
            groups = defaultdict(list)
            for key in manifest["files"]:
                item = Path(key)
                if (item.is_absolute() and item.as_posix() == key and ".." not in item.parts
                        and item.suffix.casefold() not in SUFFIXES):
                    groups[item.parent].append((key, item))
            self.groups = groups
            roots = set(mods)
            for directory in groups:
                self.owners[directory] = next(
                    (p for p in (directory, *directory.parents) if p in roots), None)
            self.watch.bind(set(groups) | {store.path.parent} | roots)
            mode = "full"
        else:
            mode = "incremental"
        affected = {p for p, value in components.items() if self.components.get(p) != value}
        affected.update(self.owners.get(p, p) for p in self.dirty)
        affected.discard(None)
        self.components = components
        if strict:
            mode = "strict"
        self.metrics = dict(mode=mode, watched=len(self.watch.handles),
                            invalidated=len(self.dirty), affected_components=len(affected), reusable_paths=0)
        # A fresh session can also prove canonical names in bulk. It must
        # establish its watches first and must not trust any prior listing.
        if not self.watch.handles:
            self.dirty.clear()
            return {}

        def confirm(group):
            directory, items = group
            if directory in self.dirty or (mode == "incremental" and self.owners.get(directory) in affected):
                return {}
            try:
                # Check current spelling and reject junctions/links even if a
                # notification was delayed or coalesced. Never trust mtime alone.
                if directory.resolve(strict=True).as_posix() != directory.as_posix():
                    return {}
                with os.scandir(directory) as entries:
                    names = {e.name for e in entries
                             if e.is_file(follow_symlinks=False)
                             and not (getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0)
                                      & stat.FILE_ATTRIBUTE_REPARSE_POINT)}
                return {key: item for key, item in items if item.name in names}
            except (OSError, RuntimeError):
                return {}

        known = {}
        for confirmed in _path_batches(list(self.groups.items()), confirm):
            known.update(confirmed)
        self.dirty.clear()
        # Strict mode uses only this invocation's directory evidence for
        # inventory discovery. No previous file digest or stat is reusable.
        if strict:
            self.metrics["confirmed_paths"] = len(known)
        else:
            self.metrics["reusable_paths"] = len(known)
        return known


def execute(request, parser, load, dispatch, session, language, force_strict=False):
    """One validated snapshot per request. Only command-local options are accepted."""
    if not isinstance(request, dict) or set(request) - {"id", "argv", "batch", "strict"}:
        raise ValueError("Expected id, argv or batch, and optional strict")
    strict = request.get("strict", False)
    if type(strict) is not bool or ("argv" in request) == ("batch" in request):
        raise ValueError("Specify exactly one of argv and batch, with boolean strict")
    commands = request.get("batch", [request.get("argv")])
    if not isinstance(commands, list) or not 1 <= len(commands) <= 64:
        raise ValueError("Expected 1 to 64 commands")
    parsed = []
    for argv in commands:
        if (not isinstance(argv, list) or not argv or not all(isinstance(v, str) for v in argv)
                or argv[0].startswith("-")):
            raise ValueError("Expected command followed by string arguments")
        args = parser.parse_args(["--ui-language", language, "--no-auto-rebuild", *argv])
        if args.command in ("serve", "service"):
            raise ValueError("Nested sessions are not supported")
        args.verify_input_hashes = force_strict or strict
        parsed.append(args)
    for attempt in range(2):
        session.poll()
        warnings = io.StringIO()
        results = []
        with redirect_stderr(warnings):
            # A retry must not borrow the closed snapshot of its first attempt.
            vars(parsed[0]).pop("_snapshot", None)
            parsed[0]._session = session
            store = load(parsed[0])
            try:
                if not hasattr(store, "conn"):
                    raise ValueError("The session requires a bound SQLite project index")
                for args in parsed:
                    args._snapshot = store
                    args._session = session
                    output, diagnostics = io.StringIO(), io.StringIO()
                    with redirect_stdout(output), redirect_stderr(diagnostics):
                        dispatch(args)
                    results.append(dict(stdout=output.getvalue(), stderr=diagnostics.getvalue() + warnings.getvalue()))
            finally:
                if hasattr(store, "close"):
                    store.close()
        if session.poll():
            return dict(ok=True, results=results, validation=dict(session.metrics, retries=attempt,
                        build_id=session.identity[1].get("build_id") if session.identity else None))
        session.reset()
    raise ValueError("Inputs changed during both attempts. Retry with stable inputs.")


def serve(parser, load, dispatch, stream=None, output=None, *, force_strict=False):
    session = Inputs()
    language = current_language()
    if stream is None:
        stream = sys.stdin
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    output = output if output is not None else sys.stdout
    try:
        for line in stream:
            start = time.perf_counter()
            request_id = None
            errors = io.StringIO()
            try:
                request = json.loads(line)
                if isinstance(request, dict):
                    request_id = request.get("id")
                with redirect_stdout(errors), redirect_stderr(errors):
                    if request == {"op": "stop"}:
                        break
                    if request == {"op": "status"}:
                        session.poll()
                        reply = dict(ok=True, watched=len(session.watch.handles), dirty=len(session.dirty))
                    else:
                        reply = execute(request, parser, load, dispatch, session, language, force_strict)
            except (Exception, SystemExit) as exc:
                session.reset()
                reply = dict(ok=False, error=errors.getvalue() + str(exc))
            reply.update(id=request_id, elapsed_ms=round((time.perf_counter() - start) * 1000, 3))
            print(json.dumps(reply, ensure_ascii=True), file=output, flush=True)
    finally:
        session.reset()
    return 0
