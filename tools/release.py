#!/usr/bin/env python3
"""Build source release archives into a git-ignored output directory."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sc2_i18n import UIArgumentParser, current_language, run_cli, tr

ROOT = Path(__file__).resolve().parents[1]
NAME = "StarCraftIIAgent"
DEFAULT_OUT = Path("publish") / "release"
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
RELEASE_JSON = "sc2agent-release.json"
EXAMPLES = (".example", ".template")
MACHINE_FILES = {"agent-config.json"}
MACHINE_PREFIXES = (".env",)


class ReleaseError(ValueError):
    pass


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(root), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )


def _git_ok(root: Path, *args: str) -> str:
    result = _git(root, *args)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ReleaseError(tr("Git command failed: {p0}", p0=f"git {' '.join(args)}: {detail}"))
    return result.stdout


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_state(root: Path) -> dict:
    """Identify the work tree, current commit and dirty state."""
    top = _git(root, "rev-parse", "--show-toplevel")
    if top.returncode or not top.stdout.strip():
        raise ReleaseError(tr("Not a git work tree: {p0}", p0=str(root)))
    try:
        if not os.path.samefile(top.stdout.strip(), str(root)):
            raise ReleaseError(tr("Not a git work tree: {p0}", p0=str(root)))
    except OSError as error:
        raise ReleaseError(tr("Not a git work tree: {p0}", p0=str(root))) from error
    commit_result = _git(root, "rev-parse", "HEAD")
    commit = commit_result.stdout.strip() if commit_result.returncode == 0 else None
    branch_result = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None
    dirty = bool(_git(root, "status", "--porcelain").stdout.strip())
    return {"commit": commit, "branch": branch, "dirty": dirty}


def _refuse_machine_files(names: list[str]) -> None:
    bad = []
    for name in names:
        base = PurePosixPath(name).name
        if base in MACHINE_FILES:
            bad.append(name)
        elif any(base.startswith(prefix) for prefix in MACHINE_PREFIXES) and not base.endswith(EXAMPLES):
            bad.append(name)
    if bad:
        raise ReleaseError(tr("Refusing to ship machine-specific file: {p0}", p0=", ".join(bad)))


def collect_sources(root: Path) -> list[str]:
    """List exactly what git would distribute: tracked plus untracked non-ignored files."""
    raw = _git_ok(root, "ls-files", "-z", "-c", "-o", "--exclude-standard")
    names = sorted({part for part in raw.split("\0") if part})
    _refuse_machine_files(names)
    missing = [name for name in names if not (root / name).is_file()]
    if missing:
        raise ReleaseError(tr("Source file is missing or not a regular file: {p0}", p0=", ".join(missing[:5])))
    return names


def normalize_tag(tag: str) -> str:
    tag = re.sub(r"[^A-Za-z0-9._-]+", "-", tag).strip("-")
    if not tag:
        raise ReleaseError(tr("Release tag is empty."))
    return tag


def default_tag(root: Path, state: dict) -> str:
    described = _git(root, "describe", "--tags", "--always", "--dirty")
    tag = described.stdout.strip() if described.returncode == 0 and described.stdout.strip() else ""
    if not tag:
        short = (state.get("commit") or "")[:7] or _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
        tag = short + ("-dirty" if state.get("dirty") else "")
    return normalize_tag(tag)


def resolve_output(root: Path, out: str | Path) -> Path:
    candidate = Path(out)
    path = (candidate if candidate.is_absolute() else Path(root) / candidate).resolve()
    try:
        relative = path.relative_to(Path(root).resolve())
    except ValueError:
        raise ReleaseError(tr("Output directory must stay inside the repository: {p0}", p0=str(path))) from None
    posix = relative.as_posix()
    if posix == ".":
        raise ReleaseError(tr("Output directory must stay inside the repository: {p0}", p0=str(path)))
    if _git(root, "check-ignore", "-q", "--", posix).returncode != 0:
        raise ReleaseError(tr("Output directory is not git-ignored: {p0}", p0=posix))
    return path


def skills_of(names: list[str]) -> list[dict]:
    found = []
    for name in names:
        relative = PurePosixPath(name)
        if relative.parts[0] != "skills" or relative.name != "SKILL.md" or len(relative.parts) < 3:
            continue
        # skills/<name>/SKILL.md is flat; skills/<group>/<name>/SKILL.md nests under a group.
        group = relative.parts[1] if len(relative.parts) > 3 else None
        found.append({"name": relative.parts[-2], "source": name, "group": group})
    return sorted(found, key=lambda item: item["name"])


def plan(root: Path, out: str | Path, tag: str | None) -> dict:
    root = Path(root)
    state = git_state(root)
    tag = default_tag(root, state) if not tag else normalize_tag(tag)
    out_dir = resolve_output(root, out)
    names = collect_sources(root)
    if not names:
        raise ReleaseError(tr("No files to release."))
    version_dir = out_dir / tag
    return {
        "root": root, "out_dir": out_dir, "version_dir": version_dir, "tag": tag,
        "state": state, "files": names,
        "archive": version_dir / f"{NAME}-{tag}.zip",
        "uncompressed_bytes": sum((root / name).stat().st_size for name in names),
        "manifest": version_dir / f"{NAME}-{tag}-manifest.json",
    }


def _write_zip(target: Path, root: Path, names: list[str], extra: dict) -> None:
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in names:
            info = zipfile.ZipInfo(filename=name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with (root / name).open("rb") as source, archive.open(info, "w") as destination:
                shutil.copyfileobj(source, destination, 1 << 20)
        info = zipfile.ZipInfo(filename=RELEASE_JSON, date_time=FIXED_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        archive.writestr(info, json.dumps(extra, ensure_ascii=False, indent=1) + "\n")


def write_artifacts(build: dict) -> dict:
    root, version_dir = build["root"], build["version_dir"]
    version_dir.mkdir(parents=True, exist_ok=True)
    tag, state = build["tag"], build["state"]
    skills = skills_of(build["files"])
    inner = {"name": NAME, "tag": tag, "commit": state["commit"], "dirty": state["dirty"], "skills": skills}
    _write_zip(build["archive"], root, build["files"], extra=inner)

    manifest = {
        "name": NAME,
        "tag": tag,
        "commit": state["commit"],
        "branch": state["branch"],
        "dirty": state["dirty"],
        "generated_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "artifact": {
            "file": build["archive"].name,
            "bytes": build["archive"].stat().st_size,
            "sha256": sha256_file(build["archive"]),
            "file_count": len(build["files"]),
            "uncompressed_bytes": build["uncompressed_bytes"],
        },
        "files": {name: sha256_file(root / name) for name in build["files"]},
        "skills": skills,
    }
    build["manifest"].write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                 encoding="utf-8", newline="\n")
    return manifest


def verify_archive(archive_path: Path, language: str) -> None:
    """Extract the release to a temporary directory and run the source-download release check."""
    with tempfile.TemporaryDirectory(prefix="sc2-release-verify-") as scratch:
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(scratch)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        result = subprocess.run(
            [sys.executable, "tools/check-source-download.py", "--ui-language", language, "--release"],
            cwd=scratch, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        if result.returncode:
            lines = (result.stderr.strip() or result.stdout.strip()).splitlines()
            raise ReleaseError(tr("Release verification failed: {p0}", p0=lines[-1] if lines else ""))


def _mb(size: int) -> str:
    return f"{size / 1048576:.2f}"


def main(argv=None) -> int:
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Write the release artifacts (default: preview only)")
    parser.add_argument("--tag", default=None,
                        help="Release tag used in file and directory names (default: git describe --tags --always --dirty)")
    parser.add_argument("--out", default=str(DEFAULT_OUT),
                        help="Output directory inside the repository; must be git-ignored (default: publish/release)")
    parser.add_argument("--verify", action="store_true",
                        help="Extract the release archive and run check-source-download.py --release")
    args = parser.parse_args(argv)
    try:
        build = plan(ROOT, args.out, args.tag)
        print(tr("Release tag: {p0}", p0=build["tag"]))
        print(tr("Source: {p0} files, {p1} MB", p0=len(build["files"]), p1=_mb(build["uncompressed_bytes"])))
        print(tr("Output directory: {p0}", p0=str(build["version_dir"])))
        if not args.apply:
            print(tr("Preview only; pass --apply to build the release."))
            return 0
        manifest = write_artifacts(build)
        print(tr("Wrote {p0} ({p1} MB)", p0=str(build["archive"]), p1=_mb(manifest["artifact"]["bytes"])))
        print(tr("Wrote {p0} ({p1} file hashes)", p0=str(build["manifest"]), p1=len(manifest["files"])))
        if args.verify:
            verify_archive(build["archive"], current_language())
            print(tr("Release verification passed."))
        return 0
    except (ReleaseError, OSError, KeyError, zipfile.BadZipFile) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run_cli(main))
