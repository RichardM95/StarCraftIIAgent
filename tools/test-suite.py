#!/usr/bin/env python3
"""Unified test suite runner for StarCraft II Custom Campaign projects.

Executes fast static linters, schema validators, integrity checks, and link audits.
Designed for AI coding agents and developers to run before committing any changes.
"""
from __future__ import annotations

import argparse
import os
import re
import sc2_test_process
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from sc2_dependencies import build_dependency_graph, resolve_dependency_root, dependency_problems
from sc2_paths import (
    config_path,
    find_project_mods,
    load_project_config,
    is_project_source,
    resolve_configured_path,
)

from sc2_i18n import UIArgumentParser, tr, child_env, run_cli, render

REPO_ROOT = Path(__file__).resolve().parent.parent


def validation_settings(config: Mapping[str, object]) -> tuple[bool, set[str]]:
    """Return dependency-scan defaults from agent-config.json."""
    raw = config.get("validation", {})
    if not isinstance(raw, Mapping):
        return False, set()
    include_dependencies = raw.get("include_dependencies", False) is True
    raw_exclusions = raw.get("exclude_mods", [])
    if not isinstance(raw_exclusions, list):
        return include_dependencies, set()
    exclusions = {
        name.strip().casefold()
        for name in raw_exclusions
        if isinstance(name, str) and name.strip()
    }
    return include_dependencies, exclusions


def dependency_validation_targets(
    primary_mod: Path,
    config: Mapping[str, object],
    exclusions: set[str],
    explicit_mods: str | None = None,
    official_cache: Path | None = None,
    campaigns_dir: Path | None = None,
) -> tuple[list[Path], list[str]]:
    """Resolve active component dependencies selected for static validation."""
    try:
        mods_dir = resolve_dependency_root(REPO_ROOT, primary_mod, config, explicit_mods)
    except ValueError as exc:
        return [], [str(exc)]
    overrides = {}
    if official_cache is not None:
        overrides['official_cache'] = official_cache
    if campaigns_dir is not None:
        overrides['campaigns_dir'] = campaigns_dir
    graph = build_dependency_graph(primary_mod, mods_dir, **overrides)
    problems = dependency_problems(graph)
    primary_key = str(primary_mod.resolve(strict=False)).casefold()
    targets: list[Path] = []
    for key, node in graph["nodes"].items():
        if key == primary_key or node.get("origin") == "casc":
            continue
        path = Path(node["path"])
        if path.name.casefold() in exclusions:
            continue
        targets.append(path)
    return targets, problems


def test_summary(cmd, output):
    if "unittest" in cmd:
        ran = re.search(r"^Ran (\d+) tests? in (\d+(?:\.\d+)?)s$", output, re.MULTILINE)
        if ran:
            status = re.search(r"^(?:OK|FAILED)(?: \(([^\n]+)\))?$", output, re.MULTILINE)
            counts = dict(re.findall(r"(\w+)=(\d+)", status[1] or "")) if status else {}
            counts.setdefault("skipped", "0")
            fields = ", ".join(f"{key}={value}" for key, value in counts.items())
            return f"unittest: {ran[1]} run, {fields} in {ran[2]}s"
    if "pytest" in cmd:
        if "--collect-only" in cmd:
            match = re.search(r"^((?:\d+(?:/\d+)?|no) tests? collected(?:, [^\n]+)? in \d+(?:\.\d+)?s)$",
                              output, re.MULTILINE)
        else:
            match = re.search(
                r"^=* *((?:\d+ (?:passed|failed|skipped|errors?|xfailed|xpassed|deselected|warnings?),? )+"
                r"in \d+(?:\.\d+)?s)(?: \([^\n]+\))? *=*$", output, re.MULTILINE)
        if match:
            return f"pytest: {match[1]}"
    return None


def run_step(name: str, cmd: list[str], verbose: bool, *, extra_env=None) -> bool:
    name = render(name)
    print(tr('--> Running {p0}...', p0=name))
    start = time.monotonic()
    res = sc2_test_process.run(
        cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**child_env(language="en" if "unittest" in cmd else None), **(extra_env or {})})
    elapsed = time.monotonic() - start
    passed = res.returncode == 0
    print(f"    [{'PASS' if passed else 'FAIL'}] {name} ({elapsed:.2f}s)")
    output = res.stdout + "\n" + res.stderr
    summary = test_summary(cmd, output)
    if summary:
        print(f"      {summary}")
    if passed and not verbose:
        for line in res.stderr.splitlines():
            if sc2_test_process.DIAGNOSTIC in line:
                print(f"      {line}")
    if verbose or not passed:
        for stream in (res.stdout, res.stderr):
            for line in stream.strip().splitlines():
                print(f"      {line}")
    elif "pytest" in cmd:
        for line in output.splitlines():
            if line.startswith("SKIPPED "):
                print(f"      {line}")
    return passed


def run_integrations(args):
    suite = REPO_ROOT / "integrations/sc2-editor-mcp"
    python = suite / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.is_file():
        print("Install the sc2-editor-mcp isolated environment first", file=sys.stderr)
        return 2
    from sc2_integration_runtime import runtime_command
    command = runtime_command("sc2-editor-mcp", "pytest", ["-q", "-rs"])
    from runtime_storage import Store
    store = Store()
    task = store.start('pytest', 'integration-tests')
    result = 1
    try:
        result = _integration_groups(args, suite, command, Path(task['path']))
        return result
    finally:
        store.finish(task['id'], failed=result != 0)


def _integration_groups(args, suite, command, base):
    paths = [suite/'src', suite/'.venv/Lib/site-packages', REPO_ROOT/'tools']
    environment = {'PYTHONPATH':os.pathsep.join(map(str,paths))}
    counter = 0
    def integration_step(label, arguments, verbose):
        nonlocal counter
        counter += 1
        return run_step(label,[*arguments,'--basetemp',str(base/str(counter))],verbose,extra_env=environment)
    tests = suite / "tests"
    if not integration_step("Integration collection", [*command, "--collect-only", str(tests)], args.verbose):
        return 1
    core = sorted(tests.glob("test_catalog*.py")) + [tests / "test_agent_integration.py"]
    remaining = [str(tests), *("--ignore=" + str(path) for path in core)]
    groups = [("Catalog and routing", core), ("Other integrations", remaining)]
    if not args.retry_symlink_elevated:
        return 0 if all([integration_step(label, [*command, *map(str, group)], args.verbose)
                         for label, group in groups]) else 1
    from sc2_symlink_retry import finish_retry
    with tempfile.TemporaryDirectory(prefix="sc2-integration-") as directory:
        reports, results = [], []
        for index, (label, group) in enumerate(groups):
            report = Path(directory) / f"group-{index}.xml"
            reports.append(report)
            results.append(integration_step(label, [*command, "--junitxml", str(report), *map(str, group)], args.verbose))
        if not all(results):
            print(tr("Ordinary regression failed; elevation was not requested."))
            return 1
        return finish_retry(reports)


def main() -> int:
    parser = UIArgumentParser(
        description="Run fast static pre-flight checks and linters."
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show passing subtool output as well as the compact summary.",
    )
    parser.add_argument(
        "--mod-dir",
        help=(
            "Explicit .SC2Mod component directory. If omitted, discover the "
            "primary mod strictly from agent-config.json; environment/layout fallbacks apply only without a configured primary."
        ),
    )
    parser.add_argument(
        "--scope",
        choices=("all", "tools", "docs", "mod", "integration"),
        default="all",
        help="Select integration for shared CLI/MCP collection and grouped tests, or all/tools/docs/mod for workspace checks.",
    )
    parser.add_argument("--official-cache", type=Path, help="Read-only official cache; verifies hashes/XML without authoring lint")
    parser.add_argument('--gui-mode', choices=('report','prefer','pure'), default='prefer')
    parser.add_argument('--gui-baseline', help='Original Components directory or Triggers file')
    parser.add_argument('--gui-reason', help='Justification for a necessary script exception')
    parser.add_argument('--gui-owner', help='Scope the GUI audit to Library/Type/Id')
    parser.add_argument('--locale', default='enUS',
                        choices=('enUS', 'zhCN', 'zhTW', 'koKR', 'deDE', 'esES', 'esMX', 'frFR', 'itIT', 'plPL', 'ptBR', 'ruRU'),
                        help='Localization directory to audit (default: enUS)')
    parser.add_argument("--mods-dir", help="Explicit dependency Mods root for a one-off component")
    parser.add_argument("--campaigns-dir", type=Path, help="Explicit dependency Campaigns root for all dependency checks")
    dependency_group = parser.add_mutually_exclusive_group()
    dependency_group.add_argument(
        "--include-dependencies",
        dest="include_dependencies",
        action="store_true",
        default=None,
        help="Validate active local component dependencies as well as the primary mod.",
    )
    dependency_group.add_argument(
        "--primary-only",
        dest="include_dependencies",
        action="store_false",
        help="Validate only the primary mod, overriding agent-config.json.",
    )
    parser.add_argument(
        "--exclude-mod",
        action="append",
        default=[],
        help="Component mod folder name to exclude from dependency validation (repeatable).",
    )
    parser.add_argument("--retry-symlink-elevated", action="store_true",
                        help="Retry only the WinError 1314 directory symlink skip with Windows UAC.")
    args = parser.parse_args()
    # One-shot validation must not leave a service holding the checkout open.
    # Dedicated lifecycle tests explicitly opt in with an isolated identity.
    os.environ.setdefault("SC2_COMPILER_SERVICE", "0")
    os.environ.setdefault("SC2_GRAPH_SERVICE", "0")
    if args.retry_symlink_elevated and args.scope != "integration":
        parser.error(tr("--retry-symlink-elevated requires --scope integration"))

    if args.scope in {"integration","all"}:
        from sc2_activity import ActivityBusy, heavy_activity
        try:
            with heavy_activity("全量集成回归" if args.scope=="integration" else "完整工作区预检"):
                return run_integrations(args) if args.scope=="integration" else run_scoped(args)
        except ActivityBusy as exc:
            print(exc)
            return 2

    return run_scoped(args)


def run_scoped(args):
    if args.scope in {"tools", "docs"}:
        scoped_steps = (
            [("Tool Unit Tests", [sys.executable, "-m", "unittest", "discover", "-s", "tools/tests", "-p", "test_*.py"])]
            if args.scope == "tools"
            else [
                ("Skill Frontmatter Validator", [sys.executable, "tools/audit-skill-frontmatter.py"]),
                ("Documentation Link Integrity Checker", [sys.executable, "tools/check-doc-links.py"]),
                ("Documentation Translation Audit", [sys.executable, "tools/audit-doc-translations.py"]),
            ]
        )
        print(tr('SC2 PRE-FLIGHT: {p0} scope', p0=args.scope))
        results = [run_step(name, command, args.verbose) for name, command in scoped_steps]
        return 0 if all(results) else 1

    try:
        config = load_project_config(REPO_ROOT)
        mods = find_project_mods(REPO_ROOT, args.mod_dir)
    except ValueError as exc:
        print(tr('ERROR: {p0}', p0=exc))
        print(tr('Repair agent-config.json or rerun tools/init-project.py with the primary Mod path.'))
        return 2
    if not mods:
        requested = args.mod_dir or "the configured primary project mod"
        print(tr('ERROR: Could not find {p0}.', p0=requested))
        print(
            tr('Pass --mod-dir or correct agent-config.json (SC2_MODS_PATH is only a fallback without a configured primary).')
        )
        return 2
    mod_dir = str(mods[0])
    args.mods_dir = str(resolve_configured_path(REPO_ROOT, args.mods_dir)) if args.mods_dir else None
    args.campaigns_dir = resolve_configured_path(REPO_ROOT, str(args.campaigns_dir)) if args.campaigns_dir is not None else None
    args.official_cache = resolve_configured_path(REPO_ROOT, str(args.official_cache)) if args.official_cache is not None else None
    selected_project = is_project_source(REPO_ROOT, mods[0], config)
    configured_include, configured_exclusions = validation_settings(config if selected_project else {})
    include_dependencies = (
        configured_include
        if args.include_dependencies is None
        else args.include_dependencies
    )
    exclusions = configured_exclusions | {
        name.strip().casefold() for name in args.exclude_mod if name.strip()
    }
    dependency_targets: list[Path] = []
    dependency_problems: list[str] = []
    if include_dependencies:
        dependency_targets, dependency_problems = dependency_validation_targets(
            mods[0], config, exclusions, args.mods_dir, args.official_cache, args.campaigns_dir
        )

    print("=" * 60)
    print(tr('SC2 CUSTOM CAMPAIGN PRE-FLIGHT TEST SUITE'))
    print("=" * 60)
    if config_path(REPO_ROOT).is_file():
        print(tr('Path config: {p0}', p0=config_path(REPO_ROOT)))
    print(tr('Target mod: {p0}', p0=mod_dir))
    if include_dependencies:
        print(tr('Dependency validation targets: {p0}', p0=len(dependency_targets)))
        if exclusions:
            print(tr('Excluded component mods: {p0}', p0=', '.join(sorted(exclusions))))
    print()

    dependency_options = []
    for option, value in (('--mods-dir', args.mods_dir), ('--campaigns-dir', args.campaigns_dir),
                          ('--official-cache', args.official_cache)):
        if value is not None:
            dependency_options.extend([option, str(value)])
    target_check = (
        ('Agent Path Configuration Validator', [sys.executable, 'tools/validate-agent-config.py', *dependency_options])
        if selected_project else
        ('Target Dependency Validator', [sys.executable, 'tools/inspect-mod-dependencies.py', '--mod-dir', mod_dir, *dependency_options])
    )
    steps = [
        (
            "Tool Unit Tests",
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "tools/tests",
                "-p",
                "test_*.py",
            ],
        ),
        target_check,
        (
            "Static XML & Galaxy Script Validator",
            [sys.executable, "tools/validate-mod.py", "--mod-dir", mod_dir],
        ),
        (
            "Command Card Integrity Linter",
            [sys.executable, "tools/audit-actor-and-card-integrity.py", "--mod-dir", mod_dir],
        ),
        (
            "GameStrings Anchor & Localization Audit",
            [sys.executable, "tools/audit-gamestrings-anchors.py", "--mod-dir", mod_dir,
             '--locale', args.locale, *dependency_options],
        ),
        ("Issue Lifecycle Ledger Audit", [sys.executable, "tools/audit-issue-lifecycle.py", "--target", mod_dir]),
        ("Skill Frontmatter Validator", [sys.executable, "tools/audit-skill-frontmatter.py"]),
        ("Documentation Link Integrity Checker", [sys.executable, "tools/check-doc-links.py"]),
    ]

    steps.append(("Documentation Translation Audit", [sys.executable, "tools/audit-doc-translations.py"]))

    trigger_command = [sys.executable, 'tools/sc2-trigger-query.py', '--target', mod_dir, *dependency_options]
    trigger_command.append('check')
    steps.insert(3, ('GUI Trigger Dependency Validator', trigger_command))
    audit_command = [sys.executable, 'tools/sc2_gui_audit.py', '--target', mod_dir,
                     '--locale', args.locale, '--gui-mode', args.gui_mode]
    for flag, value in [('--baseline', args.gui_baseline), ('--gui-reason', args.gui_reason),
                        ('--gui-owner', args.gui_owner)]:
        if value:
            audit_command.extend([flag, value])
    steps.insert(4, ('GUI Script Audit', audit_command))

    primary_static_index = next(
        index for index, (name, _) in enumerate(steps) if name == "Static XML & Galaxy Script Validator"
    )
    dependency_steps = [
        (
            tr("Dependency Static Validator [{name}]", name=target.name),
            [sys.executable, "tools/validate-mod.py", "--mod-dir", str(target)],
        )
        for target in dependency_targets
    ]
    steps[primary_static_index + 1:primary_static_index + 1] = dependency_steps
    if args.scope == "mod":
        steps = [
            (name, command)
            for name, command in steps
            if name not in {
                "Tool Unit Tests",
                "Skill Frontmatter Validator",
                "Documentation Link Integrity Checker",
                "Documentation Translation Audit",
            }
        ]

    all_passed = True
    start_total = time.time()
    passed_steps = 0
    if dependency_problems:
        all_passed = False
        print(tr('Dependency resolution failed:'))
        for problem in dependency_problems:
            print(f"  - {problem}")
        print()
    for name, cmd in steps:
        if run_step(name, cmd, args.verbose):
            passed_steps += 1
        else:
            all_passed = False
        print()

    total_elapsed = time.time() - start_total
    print("=" * 60)
    if all_passed:
        print(tr('ALL {p0} STATIC PRE-FLIGHT CHECKS PASSED in {p1:.2f}s.', p0=passed_steps, p1=total_elapsed))
        print("=" * 60)
        return 0
    else:
        print(tr('TEST SUITE FAILED in {p0:.2f}s. Please resolve issues above.', p0=total_elapsed))
        print("=" * 60)
        return 1


if __name__ == "__main__":
    sys.exit(run_cli(main))
