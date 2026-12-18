#!/usr/bin/env python3
"""Validate active issue-ledger lifecycle labels and required evidence fields."""
from __future__ import annotations

import argparse
from sc2_ledger import parse_issues
from sc2_paths import project_data_dir
from sc2_components import component_exists
import sys
from pathlib import Path

from sc2_i18n import UIArgumentParser, tr, run_cli


REPO_ROOT = Path(__file__).resolve().parent.parent
STAGES = (
    "reported",
    "root cause confirmed",
    "source fixed",
    "static validation passed",
    "Editor accepted",
    "packaged runtime passed",
)
BASE_FIELDS = ("Status", "Map / Context", "Reproduction", "Observed", "Expected")


def main() -> int:
    parser = UIArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--ledger", type=Path, help="Explicit issue ledger; missing explicit files fail")
    selection.add_argument("--target", type=Path, help="Components target whose project ledger is checked")
    parser.add_argument("--issue", help="Audit one exact issue ID")
    args = parser.parse_args()
    try:
        if args.target is not None and not component_exists(args.target):
            raise ValueError("Not a Components target: " + str(args.target))
        data = project_data_dir(REPO_ROOT, primary=args.target) if args.ledger is None else None
        ledger = args.ledger if args.ledger is not None else data / "docs/issues.md" if data else None
        if args.ledger is None and (ledger is None or not ledger.exists()):
            if args.issue:
                raise ValueError(f"{args.issue}: no active issue ledger")
            print(tr('SKIP Issue lifecycle audit: no active project or project ledger: {p0}', p0=str(ledger)))
            return 0
        text = ledger.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        print(tr('ERROR: {p0}', p0=str(exc)))
        return 1
    sections = parse_issues(text)
    if args.issue:
        sections = [section for section in sections if section.key == args.issue]
        if len(sections) != 1:
            print(tr("Expected one issue with ID {p0}, found {p1}.", p0=args.issue, p1=len(sections)))
            return 1
    failures: list[str] = []
    for section in sections:
        title = f"{section.key}: {section.title}"
        fields = section.fields
        for field in BASE_FIELDS:
            if not fields.get(field):
                failures.append(f"{title}: missing {field}")
        status = fields.get("Status")
        if status not in STAGES:
            failures.append(f"{title}: invalid lifecycle status {status!r}")
            continue
        stage = STAGES.index(status)
        if stage >= STAGES.index("root cause confirmed") and not fields.get("Root Cause"):
            failures.append(f"{title}: {status} requires Root Cause evidence")
        if stage >= STAGES.index("source fixed") and not fields.get("Fix"):
            failures.append(f"{title}: {status} requires Fix evidence")
        if stage >= STAGES.index("static validation passed"):
            if not fields.get("Validation"):
                failures.append(f"{title}: static validation status requires an explicit Validation field")
        route = fields.get("Validation Route", "editor")
        if route not in ("offline", "editor"):
            failures.append(f"{title}: invalid Validation Route {route!r}")
        if status == "Editor accepted" and route == "offline":
            failures.append(f"{title}: offline route cannot establish Editor accepted")
        if status == "packaged runtime passed" and route == "offline" and not fields.get("Offline Validation"):
            failures.append(f"{title}: offline runtime requires Offline Validation evidence")
        for gate, field in (("Editor accepted", "Editor Validation"),
                            ("packaged runtime passed", "Runtime Validation")):
            if gate == "Editor accepted" and route == "offline" and status == "packaged runtime passed":
                continue
            if stage >= STAGES.index(gate) and not fields.get(field):
                failures.append(f"{title}: {gate} requires {field} evidence")
    if not sections and "当前无活动问题。" not in text:
        failures.append("active ledger contains no ISSUE sections")
    if failures:
        print(tr('Issue lifecycle audit FAILED ({p0} issue(s)):', p0=len(failures)))
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(tr('Issue lifecycle audit passed ({p0} active issues).', p0=len(sections)))
    return 0


if __name__ == "__main__":
    sys.exit(run_cli(main))
