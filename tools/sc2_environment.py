"""Workspace environment inspection and recovery. Requires only the standard library."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid

from sc2_integration_runtime import WORKSPACE as ROOT, process_lock, user_config, venv_base
from sc2_casc import BUNDLED_DLL, BUNDLED_SHA256, pe_bits
from sc2_mpq import DLL, DLL_SHA256

MCP = ROOT / "integrations/sc2-editor-mcp"
VENV = MCP / ".venv"
PYTHON = VENV / "Scripts/python.exe"
SITE = VENV / "Lib/site-packages"
LOCK = MCP / "requirements.agent.lock"
STATE = ROOT / ".runtime"


def run(argv, *, cwd=ROOT, timeout=60, data=None, env=None):
    proc = subprocess.run(argv, cwd=cwd, env=env, input=data, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode:
        # Avoid echoing private index URLs or pip configuration in reports.
        if "pip" in argv:
            raise ValueError(f"pip failed ({proc.returncode}). Check the wheelhouse, lock and package index.")
        raise ValueError((proc.stderr or proc.stdout or f"exit {proc.returncode}")[-700:].strip())
    return proc.stdout.strip()


def local(path):
    """Never replace a generated directory through a link to another checkout."""
    path.relative_to(ROOT)
    if ".." in path.parts or path.resolve() != path.absolute():
        raise ValueError(f"Refusing redirected path: {path}")
    return path


def file_op(operation, *args, **kwargs):
    """Retry only individual Windows file operations, never a probe or installer."""
    for attempt in range(8):
        try:
            return operation(*args, **kwargs)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33, 1224) or attempt == 7:
                raise
            time.sleep(0.01 * 2 ** attempt)


def stage(path, raw, previous=None):
    local(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".bak" if previous else ".tmp")
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if previous:
            file_op(os.utime, tmp, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        return tmp
    except BaseException as exc:
        discard(tmp, exc)
        raise


def discard(tmp, error=None):
    try:
        file_op(tmp.unlink, missing_ok=True)
    except OSError as exc:
        if error is None:
            raise
        error.add_note(f"Temporary file retained at {tmp}: {exc}")


def atomic(path, raw):
    tmp = stage(path, raw)
    try:
        file_op(tmp.replace, local(path))
    except BaseException as exc:
        discard(tmp, exc)
        raise


def base_python(explicit=None):
    candidates = [venv_base(VENV), getattr(sys, "_base_executable", sys.executable),
                  shutil.which("python3.12"), shutil.which("python")]
    try:
        candidates.append(user_config().get("base_python"))
    except (OSError, ValueError, AttributeError):
        pass
    if not explicit and shutil.which("py"):
        try:
            candidates.append(run(["py", "-3.12", "-I", "-c", "import sys;print(sys.executable)"]))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    candidates.append(Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe")
    for candidate in dict.fromkeys([explicit] if explicit else candidates):
        if not isinstance(candidate, (str, Path)) or not Path(candidate).is_file():
            continue
        try:
            result = run([str(candidate), "-I", "-S", "-X", "utf8", "-c",
                          "import sys,struct,venv; print(sys.version_info[:2]==(3,12) and struct.calcsize('P')==8)"])
            if result == "True":
                return str(Path(candidate).resolve())
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    raise ValueError("Python 3.12 x64 required for the Windows lock. Install it or pass --python PATH.")


# Run inside the candidate environment, without the caller's PYTHONPATH.
PROBE = """
import sys,json,importlib.metadata as meta
from pathlib import Path
root = Path(sys.argv[1])
if sys.version_info[:2] != (3,12) or sys.maxsize < 2**32:
    raise ValueError("Expected Python 3.12 x64")
bad = []
for line in (root/'requirements.agent.lock').read_text('utf8').splitlines():
    if not line.strip() or line.startswith('#'):
        continue
    name, version = line.split('==')
    try:
        if meta.version(name) != version:
            bad.append(name)
    except meta.PackageNotFoundError:
        bad.append(name)
if bad:
    raise ValueError("Missing or mismatched packages: " + ', '.join(bad))
import sc2_mcp, sc2_mcp.local_cli, mcp, numpy, PIL, pytest, psutil, tomlkit, lxml.etree
if Path(sc2_mcp.__file__).resolve().parent != root/'src/sc2_mcp':
    raise ValueError("MCP source belongs to another checkout")
print(sys.version.split()[0])
"""


def binding():
    # glob suppresses directory access errors, making a locked site look empty.
    paths = [p for p in file_op(lambda: list(SITE.iterdir()))
             if p.match("__editable__.sc2_editor_mcp-*.pth")]
    if len(paths) != 1:
        raise ValueError("Missing or ambiguous editable MCP binding")
    return local(paths[0])


def has_python():
    local(VENV)
    try:
        return stat.S_ISREG(file_op(PYTHON.stat).st_mode) and file_op(venv_base, VENV, strict_io=True)
    except FileNotFoundError:
        return False


def check_python():
    if not has_python():
        raise ValueError("Missing virtual environment or its base Python")
    path = binding()
    raw = file_op(path.read_text, "utf-8-sig").strip()
    if (SITE / raw).resolve() != MCP / "src":
        raise ValueError("Stale MCP editable binding")
    version = run([str(PYTHON), "-I", "-B", "-X", "utf8", "-c", PROBE, str(MCP)])
    return {"version": version, "binding": "absolute" if Path(raw).is_absolute() else "relative"}


def rebind():
    path = binding()
    previous = file_op(path.stat)
    raw = file_op(path.read_bytes)
    line = raw.decode("utf-8-sig").strip()
    if not line or "\n" in line or line.startswith("import ") or Path(line).name != "src":
        raise ValueError("Unexpected editable binding format")
    if not Path(line).is_absolute() and (SITE / line).resolve() == MCP / "src":
        return check_python()
    backup = stage(path, raw, previous)
    try:
        atomic(path, b"../../../src\n")
    except BaseException as exc:
        discard(backup, exc)
        raise
    try:
        result = check_python()
    except BaseException as probe:
        try:
            file_op(backup.replace, local(path))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Probe failed ({probe}). Cannot restore {path} from {backup}: {exc}") from exc
        raise
    discard(backup)
    return result


def replace_generated(paths, operation):
    """Retain the old environment until the replacement passes its real probe."""
    saved = []
    prepared = []
    suffix = uuid.uuid4().hex[:12]
    backup = local(STATE / "recovery" / suffix)
    backup.mkdir(parents=True)
    for path in paths:
        local(path)
    try:
        for path in paths:
            if path.exists():
                file_op(path.rename, backup / path.name)
                saved.append(path)
            prepared.append(path)
        return operation()
    except BaseException as failure:
        errors = []
        for path in reversed(prepared):
            try:
                if local(path).exists():
                    file_op(path.rename, backup / ("failed-" + path.name))
                if path in saved:
                    file_op((backup / path.name).rename, path)
            except (OSError, ValueError) as exc:
                errors.append(f"{path}: {exc}")
        if errors:
            raise RuntimeError(f"Repair failed ({failure}). Incomplete rollback in {backup}: {errors}") from failure
        raise


def install_python(args):
    base = base_python(args.python)
    env = dict(os.environ, PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
               PIP_NO_INPUT="1", PIP_CACHE_DIR=str(local(STATE / "pip-cache")))
    def build():
        run([base, "-I", "-m", "venv", str(VENV)], env=env, timeout=180)
        pip = [str(PYTHON), "-I", "-m", "pip", "install"]
        if args.offline:
            pip.append("--no-index")
        if args.wheelhouse:
            pip.extend(["--find-links", str(Path(args.wheelhouse).resolve(strict=True))])
        if args.index_url and not args.offline:
            pip.extend(["--index-url", args.index_url])
        # Build source-only packages (mpyq) with the locked backend, also offline.
        pins = [line for line in LOCK.read_text("utf8").splitlines()
                if line.startswith(("setuptools==", "wheel==", "packaging=="))]
        run([*pip, *pins], env=env, timeout=240)
        run([*pip, "--no-build-isolation", "-r", str(LOCK)], env=env, timeout=900)
        run([*pip, "--no-build-isolation", "--no-deps", "--editable", "."], cwd=MCP, env=env, timeout=180)
        run([str(PYTHON), "-I", "-m", "pip", "check"], env=env, timeout=90)
        return rebind()
    return replace_generated([VENV], build)


def ensure_python(args):
    try:
        result = check_python()
        if result["binding"] == "relative":
            return result
    except (FileNotFoundError, ValueError, subprocess.SubprocessError):
        pass
    if has_python():
        try:
            return rebind()
        except (FileNotFoundError, ValueError, subprocess.SubprocessError):
            pass
    return install_python(args)


def sc2_compiler(args):
    """Validate the same Python compiler used by CLI, MCP and symbol indexing."""
    sys.path.insert(0, str(MCP / "src"))
    try:
        from sc2_mcp import sc2_compiler_adapter as compiler
    finally:
        sys.path.pop(0)
    core = local(ROOT / compiler.CORE)
    detail = dict(compiler=compiler.DISPLAY_NAME, revision=compiler.REVISION,
                  source=compiler.CORE.as_posix(), sha256=compiler.CORE_HASH)
    try:
        compiler.verify(core)
    except (FileNotFoundError, ValueError):
        if not args.repair:
            raise
        # This is tracked source. Keep the previous tree, including local edits,
        # until the pinned replacement has been checked in its final location.
        local(STATE).mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=STATE) as folder:
            candidate = Path(folder) / "core"
            compiler.restore(ROOT, candidate)

            def install():
                core.parent.mkdir(parents=True, exist_ok=True)
                file_op(candidate.rename, core)
                compiler.verify(core)

            replace_generated([core], install)
    return detail


def native(path, expected, repair):
    local(path)
    name = path.relative_to(ROOT).as_posix()
    if repair and not path.exists():
        # A checkout may restore an absent tracked binary, never overwrite an
        # unknown one or search the global DLL path for a substitute.
        raw = subprocess.check_output(["git", "show", "HEAD:" + name], cwd=ROOT,
                                      stderr=subprocess.PIPE, timeout=30)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"Bundled digest mismatch: {name}")
        atomic(path, raw)
    if hashlib.sha256(file_op(path.read_bytes)).hexdigest() != expected or file_op(pe_bits, path) != 64:
        raise ValueError(f"Bundled digest or architecture mismatch: {name}")
    return name


def official(args):
    """Restore missing project coverage only from the matching local install."""
    from sc2_paths import load_project_config, resolve_configured_path
    from sc2_diagnostics import location
    from sc2_official import MANIFEST, OfficialCache, default_cache
    if args.target:
        target = resolve_configured_path(ROOT, args.target)
        mods = resolve_configured_path(ROOT, args.mods_dir) if args.mods_dir else target.parent
        if not args.mods_dir:
            mods = next((p.parent / 'Mods' for p in target.parents
                         if p.name.casefold() in ('maps', 'mods') and (p.parent / '.build.info').is_file()), mods)
    else:
        info = location(ROOT)
        if not info["ready"]:
            return "unselected"
        target = info["source"]
        mods = resolve_configured_path(ROOT, load_project_config(ROOT)["paths"]["mods_dir"])
    if not target.is_dir():
        raise ValueError("Missing project target: " + str(target))
    install = mods.parent
    if not (install / ".build.info").is_file():
        if args.target:
            raise ValueError("Provide --mods-dir for the local SC2 installation")
        return "no local installation"
    from sc2_cache_sync import missing_coverage
    cache = default_cache(install)
    present = (cache / MANIFEST).is_file()
    missing = missing_coverage(target, mods, cache) if present else []
    if not present or missing:
        if missing and not args.repair:
            raise ValueError('Missing official components: ' + ', '.join(missing))
        if (not present and cache.exists()) or not args.repair:
            raise ValueError("Official cache missing or incomplete: " + str(cache))
        run([sys.executable, str(ROOT / "tools/sc2-official-cache.py"), "sync", "--apply",
             "--sc2-install-dir", str(install), "--mods-dir", str(mods), "--target", str(target),
             "--ui-language", args.ui_language], timeout=600)
    if not (cache / MANIFEST).is_file():
        raise ValueError("Official cache was not published")
    if not present or missing:
        remaining = missing_coverage(target, mods, cache)
        if remaining:
            raise ValueError('Official sync did not restore: ' + ', '.join(remaining))
    if not getattr(args, "startup", False):
        OfficialCache(cache, install)
    return {"build": cache.name, "validation": "presence" if getattr(args, "startup", False) else "verified"}


def options():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repair", action="store_true", help="Restore workspace-local generated dependencies")
    cli.add_argument("--offline", action="store_true", default=os.getenv("SC2_AGENT_OFFLINE") == "1")
    cli.add_argument("--wheelhouse", default=os.getenv("SC2_AGENT_WHEELHOUSE"))
    cli.add_argument("--python", default=os.getenv("SC2_AGENT_PYTHON"))
    cli.add_argument("--target", help="Verify or restore the official snapshot for this Components directory")
    cli.add_argument("--mods-dir", help="Installed SC2 Mods root for --target")
    cli.add_argument("--index-url")
    cli.add_argument("--ui-language", choices=["zh-CN", "en"], default="zh-CN")
    cli.add_argument("--json", action="store_true")
    return cli


def inspect(args):
    checks = {}
    def check(name, fn, required=True):
        try:
            value = fn()
            checks[name] = dict(ok=True, required=required, detail=value)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
            message = str(exc) if not isinstance(exc, subprocess.SubprocessError) else type(exc).__name__
            checks[name] = dict(ok=False, required=required, error=message)

    for path, expected in ((DLL, DLL_SHA256), (BUNDLED_DLL, BUNDLED_SHA256)):
        check(path.stem, lambda: native(path, expected, args.repair))
    def resources():
        files = ("tools/vendor/m3addon/m3.py", "tools/vendor/m3addon/structures.xml",
                 "tools/schemas/sc2-xsd/Catalog.xsd", "tools/schemas/sc2-xsd/GameData.xsd",
                 "tools/schemas/sc2-xsd/ComponentList.xsd")
        for name in files:
            if not local(ROOT / name).stat().st_size:
                raise ValueError("Empty resource: " + name)
        return len(files)

    def casc_helper():
        folder = MCP / "tools/casc/vendor"
        for item in json.loads((folder / "provenance.json").read_text("utf8"))["files"]:
            path = local(folder / item["name"])
            if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError("Managed helper hash mismatch: " + path.name)
        return {"dotnet_on_path": bool(shutil.which("dotnet"))}

    check("resources", resources)
    check("managed_casc", casc_helper, False)
    check("python", lambda: ensure_python(args) if args.repair else check_python())
    check("sc2compiler", lambda: sc2_compiler(args))

    def project():
        from sc2_diagnostics import location
        if not (ROOT / "agent-config.json").exists():
            return "unselected"
        if not location(ROOT)["ready"]:
            raise ValueError("Configured source unavailable. Select the intended project again.")
        return "ready"

    check("project", project, False)
    if checks["CascLib"]["ok"] and (args.target or checks["project"].get("detail") == "ready"):
        check("official_cache", lambda: official(args))

    def registration():
        saved = user_config()
        if not saved:
            return "unregistered"
        if not saved.get("workspace") or Path(saved["workspace"]).resolve() != ROOT:
            raise ValueError("Registration points to another workspace. Review integration stage-registration.")
        for field in ("base_python", "sc2_python"):
            if saved.get(field) and not Path(saved[field]).is_file():
                raise ValueError("Missing registered " + field + ". Review integration configure.")
        return "current"

    check("registration", registration, False)
    check("host_xsd", lambda: run([sys.executable, "-B", "-c", "import lxml.etree;print(lxml.etree.LXML_VERSION)"]), False)
    return {"ok": all(c["ok"] or not c["required"] for c in checks.values()),
            "checks": checks, "repair": args.repair, "offline": args.offline}


def execute(args):
    if not args.repair:
        return inspect(args)
    with process_lock(local(STATE / "environment.lock"), timeout=120):
        return inspect(args)


def ensure_start():
    if os.getenv("SC2_AGENT_AUTO_REPAIR") == "0":
        return None
    args = options().parse_args(["--repair"])
    args.startup = True
    result = execute(args)
    if not result["ok"]:
        failures = [f"{name}: {row['error']}" for name, row in result["checks"].items()
                    if row["required"] and not row["ok"]]
        raise RuntimeError("Environment recovery failed. " + " | ".join(failures))
    return result


def main(argv=None):
    args = options().parse_args(argv)
    try:
        report = execute(args)
    except (OSError, ValueError, RuntimeError) as exc:
        report = {"ok": False, "error": str(exc)}
    if not args.json:
        print(("环境自检" if args.ui_language == "zh-CN" else "Environment"), "OK" if report["ok"] else "FAILED")
    print(json.dumps(report, ensure_ascii=False, indent=None if args.json else 2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.exit(main())
