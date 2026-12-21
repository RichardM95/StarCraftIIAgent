"""Pinned offline Galaxy analysis. The worker runs in isolated Python without site packages."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

REVISION = "b8aa80080df844ef1330e45a4458ffcb8e78e298"
ARCHIVE_HASH = "7590b10e2ed546ddfa9ddcca7c9ad3cfe408e49ecaaaf1d07223c31535cafeaa"
CORE_HASH = "45915ca304d029b50b7c6f0eaef6c669d2ac9d3d970a451ac8ad2d314894b0c5"
DISPLAY_NAME = "SC2Compiler"
NAME = "sc2-compiler-" + REVISION[:8]
LEGACY_ARCHIVE = f"gsc-{REVISION[:8]}.zip"
PACKAGE = "galaxy_script_compiler"


def _large_unit(request):
    return sum(map(len, request.get("files", {}).values())) >= 3 * 1024 * 1024


def verify(root):
    directory = root / PACKAGE
    if root.resolve() != root.absolute() or not directory.is_dir() or directory.resolve() != directory.absolute():
        raise ValueError("missing or redirected SC2Compiler core")
    h = hashlib.sha256()
    for p in sorted(directory.iterdir(), key=lambda p: p.as_posix()):
        if not p.is_file() or p.is_symlink() or p.suffix not in (".py", ".json"):
            raise ValueError("unexpected compiler file")
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    if h.hexdigest() != CORE_HASH:
        raise ValueError("missing or modified SC2Compiler core")


def verify_archive(archive):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_HASH:
            raise ValueError("unexpected SC2Compiler archive digest")


def unpack(archive, root):
    """Only extract package code and parser tables, never library assets."""
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_HASH:
            raise ValueError("unexpected SC2Compiler archive digest")
        prefix = f"GalaxyScriptCompiler-{REVISION}/{PACKAGE}/"
        directory = root / PACKAGE
        directory.mkdir(parents=True)
        with zipfile.ZipFile(stream) as z:
            for member in z.namelist():
                if member.startswith(prefix):
                    name = member[len(prefix):]
                    if name and name == Path(name).name and (name.endswith(".py") or name == "tables.json"):
                        (directory / name).write_bytes(z.read(member))
    verify(root)


class BoundLibraries:
    """Upstream library protocol backed by the host's resolved component graph.

    Created only after the host has checked all dependency inputs. No disk
    fallback is permitted. The host revalidates the physical graph afterwards.
    """
    script_prefixes = ()
    unavailable_mods = frozenset()

    @classmethod
    def bind(cls, document, archive):
        """Bind a document only to a matching local editor and source catalog."""
        from galaxy_script_compiler.official import EDITOR_SHA256, CATALOG_BUILD
        if document.get("editor_sha256") != EDITOR_SHA256 or not archive.is_file():
            return None
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_HASH:
                raise ValueError("compiler catalog archive changed")
            with zipfile.ZipFile(stream) as z:
                catalog = json.loads(z.read(f"GalaxyScriptCompiler-{REVISION}/libraries/blizzard/98370/catalog.json"))
        if catalog["build"] != CATALOG_BUILD:
            return None
        signatures = {(name.lower().split("/base.sc2data/")[-1], item["sha256"])
                      for name, item in catalog["files"].items() if "sha256" in item}
        if not document["libraries"] or any((k, v) not in signatures for k, v in document["libraries"].items()):
            return None
        return cls(document, catalog["build"])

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


def _compile_with_locations(config, entry, files):
    """Observe the pinned parser's sequence reductions in the isolated worker.

    The core emits one warning at function completion. Keep its decision and
    collect the first discarded statement of each terminated sequence.
    """
    from unittest.mock import patch
    from galaxy_script_compiler import backend, compiler
    from sc2_compiler_bindings import scan

    anchors = {}

    class LocatedCompilation(compiler._Compilation):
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


def compile_request(root, request, archive):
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
    libraries = BoundLibraries.bind(document, archive) if document else None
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
    result, sites = _compile_with_locations(compiler, loaded[0], files)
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
    return dict(revision=REVISION, ok=result.ok and not cycles, verified=result.verified and not cycles,
                status="failed" if cycles else result.status, rows=rows,
                compile_verified=result.compile_verified and not cycles, coverage=result.coverage,
                dependencies_complete=result.dependencies["complete"], diagnostics=cycles + diagnostics,
                gaps=[gap["id"] for gap in verification["gaps"]], stages=verification["stages"],
                loaded={key: hashlib.sha256(files[key].encode()).hexdigest() for key in loaded},
                bytecode=result.stats.get("bytecode"), jumps=result.stats.get("jump_offsets_checked"),
                layout=result.stats.get("backend", {}).get("name", "layout"),
                layout_details=result.stats.get("backend", {}),
                context=document["context"] if document else None, catalog_bound=libraries is not None)


def analyze(runtime, request, *, recover=False):
    """One bounded retry from the verified local archive, never a network fetch."""
    attempts = []
    for retry in range(2 if recover else 1):
        try:
            proc = subprocess.run([sys.executable, "-I", "-B", "-S", str(Path(__file__).resolve()),
                                   str(runtime), "restore" if retry else "check"],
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
            return report
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            attempts.append(str(exc)[:500])
    return dict(status="unavailable", revision=REVISION, recovery=attempts)


if __name__ == "__main__":
    runtime = Path(sys.argv[1])
    request = json.load(sys.stdin.buffer)
    archive = runtime / (NAME + '.zip')
    if sys.argv[2] == "restore":
        with tempfile.TemporaryDirectory(dir=runtime) as tmp:
            unpack(archive, Path(tmp))
            report = compile_request(Path(tmp), request, archive)
    else:
        report = compile_request(runtime / NAME, request, archive)
    sys.stdout.buffer.write(json.dumps(report, ensure_ascii=False).encode())
