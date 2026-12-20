#!/usr/bin/env python3
"""Validate SKILL.md frontmatter for all skills under skills/.

Checks each SKILL.md for:
  - YAML frontmatter block delimited by leading ``---`` ... ``---``
  - ``name:`` field present and matches the parent directory name
  - ``description:`` field present, non-empty, and single-line (folded/literal
    YAML scalars ``>`` / ``|`` are rejected — use plain or quoted single-line)
  - Non-empty body content after the frontmatter block

Exit code 0 when all skills pass, 1 otherwise.
"""
from __future__ import annotations

from collections import deque
import re
import sys
from pathlib import Path

from sc2_i18n import UIArgumentParser, tr, run_cli

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_ROOT = REPO_ROOT / "skills"
ENTRY_SKILL_NAME = "sc2-project-entry"
DEFAULT_WARN_BYTES = 12288

NAME_RE = re.compile(r"^name:[ \t]*(.+?)[ \t]*$", re.MULTILINE)
DESCRIPTION_RE = re.compile(r"^description:[ \t]*(.+?)[ \t]*$", re.MULTILINE)


def find_skill_files(root: Path) -> list[Path]:
    """Return every SKILL.md under root (skills/ + skills/galaxy/ + skills/sc2data/)."""
    if not root.exists():
        return []
    return sorted(root.rglob("SKILL.md"))


def parse_frontmatter(text: str) -> tuple[str | None, int]:
    """Return (frontmatter_text, end_line_index) where end_line_index is the
    zero-based line index of the closing ``---``. Returns (None, -1) if no
    well-formed frontmatter block exists at the top of the file.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, -1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return "\n".join(lines[1:idx]), idx
    return None, -1


def validate_skill(skill_file: Path, root: Path) -> list[str]:
    """Return a list of failure strings for this skill file (empty = pass)."""
    failures: list[str] = []
    rel = skill_file.relative_to(root)
    expected_name = skill_file.parent.name

    try:
        text = skill_file.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return [f"{rel}: cannot read file ({exc})"]

    fm_text, end_idx = parse_frontmatter(text)
    if fm_text is None:
        failures.append(f"{rel}:1: missing YAML frontmatter block (expected leading '---' ... '---')")
        return failures

    # Verify non-empty body content after frontmatter (end_idx is the closing --- line).
    body_text = "\n".join(text.splitlines()[end_idx + 1:]).strip()
    if not body_text:
        failures.append(f"{rel}:1: empty body — SKILL.md has frontmatter but no content after it")

    name_match = NAME_RE.search(fm_text)
    if not name_match:
        failures.append(f"{rel}:1: frontmatter missing 'name:' field")
    else:
        name_value = name_match.group(1).strip().strip("\"'")
        if not name_value:
            failures.append(f"{rel}:1: 'name:' field is empty")
        elif name_value != expected_name:
            failures.append(
                f"{rel}:1: 'name:' value '{name_value}' does not match directory name '{expected_name}'"
            )

    desc_match = DESCRIPTION_RE.search(fm_text)
    if not desc_match:
        failures.append(f"{rel}:1: frontmatter missing 'description:' field")
    else:
        desc_raw = desc_match.group(1).strip()
        desc_value = desc_raw.strip("\"'")
        if not desc_value:
            failures.append(f"{rel}:1: 'description:' field is empty")
        elif not (desc_raw.startswith('"') or desc_raw.startswith("'")) and desc_value in (">", "|", ">-", "|-", ">+", "|+"):
            failures.append(
                f"{rel}:1: multi-line YAML scalar ('{desc_value}') is not supported — use single-line description"
            )

    return failures


def check_routing(skills_root: Path, skill_files: list[Path]) -> list[str]:
    """Verify every skill under skills_root is reachable from sc2-project-entry."""
    name_to_file = {sf.parent.name: sf for sf in skill_files}
    if ENTRY_SKILL_NAME not in name_to_file:
        return []

    patterns = {
        name: re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])")
        for name in name_to_file
    }
    visited = {ENTRY_SKILL_NAME}
    queue: deque[str] = deque([ENTRY_SKILL_NAME])

    while queue:
        current = queue.popleft()
        skill_file = name_to_file[current]
        docs_to_scan = [skill_file]
        refs_dir = skill_file.parent / "references"
        if refs_dir.is_dir():
            docs_to_scan.extend(sorted(refs_dir.glob("*.md")))

        combined = "\n".join(
            doc.read_text(encoding="utf-8-sig")
            for doc in docs_to_scan
            if doc.is_file()
        )
        for candidate, pattern in patterns.items():
            if candidate not in visited and pattern.search(combined):
                visited.add(candidate)
                queue.append(candidate)

    failures: list[str] = []
    for unrouted in sorted(set(name_to_file) - visited):
        rel = name_to_file[unrouted].relative_to(skills_root)
        failures.append(
            f"{rel}: unrouted skill — not reachable from {ENTRY_SKILL_NAME} or any router skill"
        )
    return failures


def check_sizes(
    skill_files: list[Path],
    skills_root: Path,
    warn_bytes: int,
    max_bytes: int,
) -> tuple[list[str], list[str]]:
    """Check SKILL.md byte sizes against soft warning and hard max thresholds."""
    failures: list[str] = []
    warnings: list[str] = []
    for skill_file in skill_files:
        rel = skill_file.relative_to(skills_root)
        try:
            size = len(skill_file.read_bytes())
        except OSError:
            continue
        if max_bytes > 0 and size > max_bytes:
            failures.append(
                f"{rel}: size {size} bytes exceeds --max-bytes {max_bytes}; split detail into references/"
            )
        elif warn_bytes > 0 and size > warn_bytes:
            warnings.append(
                f"{rel}: size {size} bytes exceeds {warn_bytes} bytes; consider splitting detail into references/"
            )
    return failures, warnings


def main() -> int:
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument(
        "--skills-root",
        default=str(SKILLS_ROOT),
        help="skills/ directory to scan (default: <repo>/skills)",
    )
    parser.add_argument(
        "--skip-routing",
        action="store_true",
        help="Skip skill routing reachability check",
    )
    parser.add_argument(
        "--warn-bytes",
        type=int,
        default=DEFAULT_WARN_BYTES,
        help="Warn when a SKILL.md exceeds this UTF-8 byte size (0 disables)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=0,
        help="Fail when a SKILL.md exceeds this UTF-8 byte size (0 disables)",
    )
    args = parser.parse_args()

    skills_root = Path(args.skills_root).resolve()
    skill_files = find_skill_files(skills_root)

    if not skill_files:
        print(tr('No SKILL.md files found under {p0}', p0=skills_root))
        return 1

    all_failures: list[str] = []
    for skill_file in skill_files:
        all_failures.extend(validate_skill(skill_file, skills_root))

    if not args.skip_routing:
        all_failures.extend(check_routing(skills_root, skill_files))

    size_failures, size_warnings = check_sizes(
        skill_files, skills_root, args.warn_bytes, args.max_bytes
    )
    all_failures.extend(size_failures)

    if size_warnings:
        print(tr('Skill size warnings ({p0}):', p0=len(size_warnings)))
        for warning in size_warnings:
            print(f"  - {warning}")

    if all_failures:
        print(tr('Skill frontmatter issues ({p0}):', p0=len(all_failures)))
        for failure in all_failures:
            print(f"  - {failure}")
        return 1

    print(tr('Skill frontmatter OK ({p0} skills)', p0=len(skill_files)))
    return 0


if __name__ == "__main__":
    sys.exit(run_cli(main))
