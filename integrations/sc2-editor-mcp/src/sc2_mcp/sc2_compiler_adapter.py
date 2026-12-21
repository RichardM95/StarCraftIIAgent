"""Pinned offline Galaxy analysis. The worker runs in isolated Python without site packages."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REVISION = "b8aa80080df844ef1330e45a4458ffcb8e78e298"
CORE_HASH = "a30c31090cb158df658a4047aa7395557d1d7405fb0fa0e8ebb9249ea0e60822"
DISPLAY_NAME = "SC2Compiler"
CORE = Path("integrations/sc2-compiler/core")
PACKAGE = "galaxy_script_compiler"


def _large_unit(request):
    return sum(map(len, request.get("files", {}).values())) >= 3 * 1024 * 1024


def verify(root):
    directory = root / PACKAGE
    if root.resolve() != root.absolute() or not directory.is_dir() or directory.resolve() != directory.absolute():
        raise ValueError("missing or redirected SC2Compiler core")
    if set(root.iterdir()) != {directory}:
        raise ValueError("unexpected SC2Compiler module")
    h = hashlib.sha256()
    for p in sorted(directory.iterdir(), key=lambda p: p.as_posix()):
        if not p.is_file() or p.is_symlink() or (p.suffix != ".py" and p.name not in ("tables.json", "bindings.sha256")):
            raise ValueError("unexpected compiler file")
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    if h.hexdigest() != CORE_HASH:
        raise ValueError("missing or modified SC2Compiler core")


def restore(workspace, candidate):
    """Rebuild a verified candidate from the checkout's own Git objects."""
    import io
    import tarfile

    if not (workspace / ".git").exists():
        raise ValueError("SC2Compiler repair requires a Git checkout or a fresh copy of the bundled core")
    try:
        proc = subprocess.run(["git", "archive", "--format=tar", "HEAD", "--", CORE.as_posix()],
                              cwd=workspace, env=dict(os.environ), capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Timed out recovering SC2Compiler from local Git HEAD") from exc
    if proc.returncode:
        raise ValueError("Cannot recover SC2Compiler from local Git HEAD")
    directory = candidate / PACKAGE
    directory.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:") as tree:
        for member in tree:
            if member.isdir():
                continue
            path = Path(member.name)
            if not member.isfile() or path.parent != CORE / PACKAGE or ":" in member.name:
                raise ValueError("unexpected SC2Compiler source path")
            (directory / path.name).write_bytes(tree.extractfile(member).read())
    verify(candidate)


def binding_key(name, digest):
    return hashlib.sha256((name + "\0" + digest).encode("utf8")).hexdigest()


class BoundLibraries:
    """Upstream library protocol backed by the host's resolved component graph.

    Created only after the host has checked all dependency inputs. No disk
    fallback is permitted. The host revalidates the physical graph afterwards.
    """
    script_prefixes = ()
    unavailable_mods = frozenset()

    @classmethod
    def bind(cls, document, core):
        """Bind a document only to a matching local editor and source catalog."""
        from galaxy_script_compiler.official import EDITOR_SHA256, CATALOG_BUILD
        if document.get("editor_sha256") != EDITOR_SHA256 or not document["libraries"]:
            return None
        proofs = (core / PACKAGE / "bindings.sha256").read_text("ascii").splitlines()
        signatures = set(proofs)
        if any(binding_key(k, v) not in signatures for k, v in document["libraries"].items()):
            return None
        return cls(document, CATALOG_BUILD)

    def __init__(self, document, build):
        self.hashes = document["hashes"]
        self.unresolved_mods = {}
        self.report = {"provider": "StarCraftIIAgent", "context": document["context"],
                       "build": build, "editor_sha256": document["editor_sha256"],
                       "unknown_parents": [], "local_packages": []}

    def check_script_origin(self, origin, path, sha256):
        if self.hashes.get(path) != sha256:
            raise ValueError("unbound script in dependency graph: " + path)

    def find(self, include):
        return None


def _compile_with_locations(config, entry, files, semantic=None):
    """Observe the pinned parser's sequence reductions in the isolated worker.

    The core emits one warning at function completion. Keep its decision and
    collect the first discarded statement of each terminated sequence.
    """
    from unittest.mock import patch
    from galaxy_script_compiler import backend, compiler
    from sc2_compiler_bindings import scan

    anchors = {}

    class LocatedCompilation(compiler._Compilation):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            if semantic is not None:
                semantic.attach(self)

        def _seq_stmt(self, left, right):
            node = super()._seq_stmt(left, right)
            if not node.terminates or self.current_func_sym is None:
                return node
            if getattr(self, '_observed_body', None) is not self._body_start:
                self._observed_body = self._body_start
                self._ends = {}
                self._discarded = []
            # Hold the node with the token so Python cannot reuse its identity.
            if isinstance(left, compiler.StmtNode) and left.terminates:
                end = self._ends.pop(id(left), None)
                if end and isinstance(right, compiler.StmtNode):
                    self._discarded.append(end[1])
            else:
                self._ends[id(node)] = (node, self.lexer.last_token)
            return node

        def _report_code(self, code, *args, **kwargs):
            super()._report_code(code, *args, **kwargs)
            if (code == 'e_unreachableCode' and self.warnings
                    and getattr(self, '_observed_body', None) is self._body_start
                    and self._discarded):
                anchors[id(self.warnings[-1])] = (self.current_func_sym.name, self._discarded)

    # Both initial parse and optional late-binding replay use the same observer.
    with patch.object(backend, '_Compilation', LocatedCompilation), \
            patch.object(compiler, '_Compilation', LocatedCompilation):
        result = config.compile(entry, files[entry])

    pending, sites = {}, {}
    for warning in result.warnings:
        key = id(warning)
        if warning.code != 'e_unreachableCode' or key not in anchors:
            continue
        function, tokens = anchors[key]
        for token in tokens:
            if token and token.file in files and token.text in (';', '}'):
                pending.setdefault(token.file, {})[token.line, token.col] = (key, function)
    # Use the core lexer again only for files with findings. Comments, quoted
    # delimiters and blank lines must not become diagnostic destinations.
    for path, ends in pending.items():
        previous = None
        for token in scan(path, files[path]):
            if previous and token.text not in (';', '}'):
                key, function = previous
                sites.setdefault(key, []).append(dict(file=path, line=token.line,
                                                       column=token.col, function=function))
            previous = ends.pop((token.line, token.col), None)
            if not ends and not previous:
                break
    return result, sites


def compile_request(root, request, semantic=None):
    verify(root)
    sys.path.insert(0, str(root))
    from galaxy_script_compiler.compiler import GalaxyCompiler

    files = request["files"]
    names = {key.lower(): key for key in files}
    if len(names) != len(files):
        raise ValueError("ambiguous case-insensitive paths")
    loaded = [request["entry"]]

    def resolve(path):
        name = names.get(path.replace("\\", "/").lower())
        if name is None:
            return None
        loaded.append(name)
        return name, files[name]

    sys.path.insert(0, str(Path(__file__).parent))
    from sc2_compiler_bindings import index
    cycles, rows, reachable = index(files, loaded[0], request.get("symbols"))
    document = request.get("document")
    if document:
        # Standalone AI companions do not participate in the main translation unit.
        document = dict(document, libraries={k: v for k, v in document["libraries"].items()
                                            if k in reachable})
    libraries = BoundLibraries.bind(document, root) if document else None
    if libraries and _large_unit(request):
        # The pinned worker processes one request. These are intermediate
        # record budgets, independent of the engine's 0x800000 image limit.
        from galaxy_script_compiler import record_emit
        record_emit.CAPTURE_LIMIT = 4_000_000
        record_emit.RECORD_LIMIT = 4_000_000
    compiler = GalaxyCompiler(include_resolver=resolve, official=libraries, strict_includes=True,
                              allow_unknown_externs=False, include_digests=True)
    if request.get("explicit_natives"):
        compiler.load_builtin_natives = False
    result, sites = _compile_with_locations(compiler, loaded[0], files, semantic)
    if libraries and not set(loaded).issubset(reachable):
        raise ValueError("compiler loaded a script outside the indexed include closure")
    diagnostics = [
        {key: getattr(d, key) for key in ("severity", "code", "message", "file", "line",
                                         "column", "category", "detail", "hint_zh")}
        for d in result.errors + result.warnings
    ]
    for item, warning in zip(diagnostics[len(result.errors):], result.warnings):
        if warning.code != 'e_unreachableCode':
            continue
        item['editor_reported'] = warning.editor_reported
        item['origin'] = 'control_flow'
        if warning.editor_reported is False:
            item['severity'] = 'info'
            item['hint_zh'] = '控制流分析提示：终止语句之后存在不可达代码。'
        if locations := sites.get(id(warning)):
            item['compiler_location'] = {k: item[k] for k in ('file', 'line', 'column')}
            item.update(locations[0])
            if len(locations) > 1:
                item['additional_locations'] = locations[1:]
    verification = result.verification
    return dict(_closure_complete=reachable == set(loaded), revision=REVISION, ok=result.ok and not cycles, verified=result.verified and not cycles,
                status="failed" if cycles else result.status, rows=rows,
                compile_verified=result.compile_verified and not cycles, coverage=result.coverage,
                dependencies_complete=result.dependencies["complete"], diagnostics=cycles + diagnostics,
                gaps=[gap["id"] for gap in verification["gaps"]], stages=verification["stages"],
                loaded={key: hashlib.sha256(files[key].encode()).hexdigest() for key in loaded},
                bytecode=result.stats.get("bytecode"), jumps=result.stats.get("jump_offsets_checked"),
                layout=result.stats.get("backend", {}).get("name", "layout"),
                layout_details=result.stats.get("backend", {}),
                context=document["context"] if document else None, catalog_bound=libraries is not None)


class ResidentWorker:
    """One isolated child per serial coverage server. Always bound waits and retry locally."""
    def __init__(self):
        self.process = None
        self.loaded_key = None
        self.snapshot = None
        self.stats = {}

    def close(self):
        if self.process:
            child, self.process = self.process, None
            self.loaded_key = None
            if child.poll() is None:
                child.kill()
            child.wait()
            child.stdin.close()
            child.stdout.close()

    def run(self, workspace, request, disk_key=None):
        import threading
        if self.process is None:
            self.process = subprocess.Popen(
                [sys.executable, '-I', '-B', '-S', str(Path(__file__).resolve()), str(workspace), 'resident'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.snapshot = None
        envelope = dict(request=request, persist=disk_key is not None)
        if disk_key is not None and self.loaded_key != disk_key:
            from .sc2_compiler_cache import function_cache
            data = function_cache(workspace, disk_key)
            if data:
                envelope['snapshot'] = base64.b64encode(data).decode()
        child = self.process
        timer = threading.Timer(360 if _large_unit(request) else 120, child.kill)
        timer.daemon = True
        timer.start()
        try:
            child.stdin.write(json.dumps(envelope, ensure_ascii=False).encode() + b'\n')
            child.stdin.flush()
            reply = json.loads(child.stdout.readline(192 << 20))
            self.stats = reply['stats']
            if reply.get('snapshot'):
                self.snapshot = base64.b64decode(reply['snapshot'], validate=True)
                self.loaded_key = disk_key
            else:
                self.loaded_key = None
            return reply['report']
        except (OSError, ValueError, TypeError, KeyError):
            self.close()
            self.stats = {'fallback': True}
            return None
        finally:
            timer.cancel()


# Assigned only by the single-threaded authenticated service, never by callers.
worker = None


def _resident(workspace):
    root = workspace / CORE
    verify(root)
    sys.path[:0] = [str(root), str(Path(__file__).parent)]
    from galaxy_script_compiler import record_emit
    import gc
    import zlib
    from sc2_compiler_functions import FunctionCompiler
    limits = record_emit.CAPTURE_LIMIT, record_emit.RECORD_LIMIT
    compiler = FunctionCompiler()
    for raw in sys.stdin.buffer:
        envelope = json.loads(raw)
        request = envelope['request']
        paths = sys.path.copy()
        # The isolated worker processes one unit at a time. Reclaim cycles
        # between requests instead of repeatedly scanning live parser graphs.
        gc.disable()
        try:
            restored = False
            if envelope.get('snapshot'):
                try:
                    compiler.restore(envelope['snapshot'])
                    restored = True
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, zlib.error):
                    compiler = FunctionCompiler()
            record_emit.CAPTURE_LIMIT, record_emit.RECORD_LIMIT = limits
            report, stats = compiler.compile(lambda semantic: compile_request(root, request, semantic))
            result = dict(report=report, stats=stats)
            if envelope['persist']:
                stats['disk_restored'] = restored
                if (report['ok'] and report['verified'] and report['compile_verified']
                        and report['_closure_complete'] and report['dependencies_complete']
                        and report['coverage'].get('input_integrity') and not report['gaps']):
                    result['snapshot'] = compiler.export()
        finally:
            compiler.frames.clear()
            sys.path[:] = paths
            gc.enable()
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode() + b'\n')
        sys.stdout.buffer.flush()
        del request, raw, envelope, result, report, paths
        gc.collect()


def analyze(workspace, request, *, recover=False):
    """One bounded retry from local Git HEAD, without changing the checkout."""
    from . import sc2_compiler_cache as cache

    mode = os.environ.get("SC2_COMPILER_CACHE", "memory")
    persistent = mode == "disk"
    if worker:
        worker.stats = {'unit_hit': True}
    key = None
    if mode in ("memory", "disk") and request.get("files"):
        try:
            verify(workspace / CORE)
            key = cache.identity(workspace, request, CORE_HASH, _large_unit(request))
            hit = cache.lookup(workspace, key, request, persistent)
            if hit is not None:
                verify(workspace / CORE)
                if key == cache.identity(workspace, request, CORE_HASH, _large_unit(request)):
                    return hit
                key = None
        except (OSError, ValueError, RuntimeError):
            # A missing or changed core must go through the normal worker
            # check and, only when requested, its isolated Git retry.
            key = None
    attempts = []
    for retry in range(2 if recover else 1):
        try:
            report = worker.run(workspace, request, key if persistent else None) if worker and key and not retry else None
            if report is None:
                proc = subprocess.run([sys.executable, "-I", "-B", "-S", str(Path(__file__).resolve()),
                                       str(workspace), "restore" if retry else "check"],
                                      input=json.dumps(request, ensure_ascii=False).encode(),
                                      capture_output=True, timeout=360 if _large_unit(request) else 120)
                if proc.returncode:
                    raise ValueError(proc.stderr.decode("utf-8", "replace")[-500:])
                report = json.loads(proc.stdout)
            if (not isinstance(report, dict) or report.get("revision") != REVISION
                    or not all(isinstance(report.get(k), dict) for k in ("coverage", "loaded", "stages"))
                    or not all(type(report.get(k)) is bool for k in
                               ("ok", "verified", "compile_verified", "dependencies_complete", "catalog_bound"))
                    or not isinstance(report.get("diagnostics"), list)
                    or not all(isinstance(d, dict) and isinstance(d.get("line"), int)
                               and all(isinstance(d.get(k), str) for k in ("file", "code", "severity", "message"))
                               for d in report["diagnostics"])):
                raise ValueError("invalid compiler response")
            report["recovery"] = attempts
            exact = report.pop("_closure_complete", False)
            if exact and key is not None and not retry:
                verify(workspace / CORE)
                if key != cache.identity(workspace, request, CORE_HASH, _large_unit(request)):
                    raise ValueError("compiler identity changed during verification")
                cache.remember(workspace, key, request, report, persistent)
                if worker and persistent and worker.snapshot:
                    blocks = cache.function_cache(workspace, key, worker.snapshot)
                    if blocks:
                        worker.stats['blocks_written'], worker.stats['blocks_reused'] = blocks
                    worker.stats['disk_bytes'] = len(worker.snapshot)
                    worker.snapshot = None
            return report
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            attempts.append(str(exc)[:500])
    return dict(status="unavailable", revision=REVISION, recovery=attempts)


if __name__ == "__main__":
    workspace = Path(sys.argv[1]).resolve()
    if sys.argv[2] == 'resident':
        _resident(workspace)
        sys.exit(0)
    request = json.load(sys.stdin.buffer)
    if sys.argv[2] == "restore":
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp).resolve()
            restore(workspace, candidate)
            report = compile_request(candidate, request)
    else:
        report = compile_request(workspace / CORE, request)
    sys.stdout.buffer.write(json.dumps(report, ensure_ascii=False).encode())
