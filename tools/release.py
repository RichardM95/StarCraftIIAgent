#!/usr/bin/env python3
"""Export a fixed commit. Adapted from Tang-Tian-dev, PR #1 (acc61bec)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sc2_i18n import UIArgumentParser, current_language, run_cli, tr

ROOT = Path(__file__).resolve().parents[1]
NAME = "StarCraftIIAgent"
DEFAULT_OUT = Path(".runtime") / "release"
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


def normalize_tag(tag: str) -> str:
    tag = re.sub(r"[^A-Za-z0-9._-]+", "-", tag).strip("-")
    if not tag.strip(".") or tag.endswith("."):
        raise ReleaseError(tr("Release tag is empty."))
    return tag


def resolve_output(root: Path, out: str | Path) -> Path:
    candidate = Path(out)
    path = (candidate if candidate.is_absolute() else Path(root) / candidate).resolve()
    try:
        relative = path.relative_to(Path(root).resolve())
    except ValueError:
        raise ReleaseError(tr("Output directory must stay inside the repository: {p0}", p0=str(path))) from None
    posix = relative.as_posix()
    if posix == "." or not path.is_relative_to((Path(root).resolve() / ".runtime")):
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


def plan(root, tag=None):
    state = git_state(root)
    sha = state["commit"]
    if not sha:
        raise ReleaseError("No commit")
    names = _git_ok(root, "ls-tree", "-rz", "--name-only", sha).split("\0")
    names = [n for n in names if n]
    _refuse_machine_files(names)
    version = normalize_tag(tag or sha[:12])
    dest = resolve_output(root, DEFAULT_OUT) / version
    if dest.exists() or dest.is_symlink():
        raise ReleaseError(f"Output already exists: {dest}")
    return sha, names, dest


def write_artifacts(root, sha, names, dest):
    dest.mkdir(parents=True, exist_ok=False)
    target = dest / f"{NAME}-{dest.name}.zip"
    _git_ok(root, "archive", "--format=zip", f"--output={target}", sha)
    metadata = dict(commit=sha, skills=skills_of(names))
    with zipfile.ZipFile(target, "a") as bundle:
        if RELEASE_JSON in bundle.namelist():
            raise ReleaseError("Reserved release metadata already present")
        bundle.writestr(zipfile.ZipInfo(RELEASE_JSON, FIXED_TIME), json.dumps(metadata))
    metadata["sha256"] = sha256_file(target)
    (dest / "manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf8")
    return target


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


def main():
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument("--tag")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify and not args.apply:
        parser.error("--verify requires --apply")
    sha, names, dest = plan(ROOT, args.tag)
    print(sha, len(names), dest)
    if args.apply:
        target = write_artifacts(ROOT, sha, names, dest)
        if args.verify:
            verify_archive(target, current_language())
    return 0


if __name__ == "__main__":
    sys.exit(run_cli(main))
