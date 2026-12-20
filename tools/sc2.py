"""SC2 command router. Existing commands retain their own argument parsers."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import sc2_diagnostics as diag
from sc2_catalog_inputs import base_path, graph_health
from sc2_ledger import records
from sc2_route import route as route_task

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
COMMANDS = {
    "coverage": "sc2-trigger-coverage.py", "storage": "runtime-storage.py",
    "skill-check": "audit-skill-frontmatter.py", "translations": "audit-doc-translations.py",
    "trigger-ids": "repair_duplicate_trigger_ids.py",
    "wave-verify": "verify_attack_wave_modifier_scaling.py",
    "validate": "validate-mod.py", "issues": "audit-issue-lifecycle.py",
    "links": "check-doc-links.py",
    "bugreport": "extract-playtest-bugreport.py", "map-deps": "audit-map-dependencies.py",
    "reference": "sc2-reference-query.py",
    "deps": "inspect-mod-dependencies.py", "triggers": "sc2-trigger-query.py",
    "terrain": "sc2-terrain.py", "migrate": "sc2-migrate.py",
    "strings": "audit-gamestrings-anchors.py", "cards": "audit-actor-and-card-integrity.py",
    "tests": "test-suite.py", "init": "init-project.py", "deploy": "deploy-mod.py",
    "integration": "sc2-integration.py",
}
# Entries without a checker are deliberately unavailable to automated checks.
# The same argument templates drive both discovery and execution.
RULES = {
    "trigger.coverage": ("Components", "error", "coverage --target {target} --check-static", "Verify GUI generation and static compilation"),
    "docs.links": ("docs", "error", "links {target}", "Repair broken local links and anchors"),
    "docs.pairs": ("docs", "error", "translations {target}", "Synchronize translated pages and UI messages"),
    "skills.metadata": ("skills", "error", "skill-check", "Check skill frontmatter, routing reachability, and size"),
    "component.static": ("Components", "error", "validate --mod-dir {target}", "Run XML and Galaxy checks"),
    "cards.effective": ("Unit", "error", "cards --mode effective --mod-dir {target} --unit {id}", "Check inherited command cards"),
    "trigger.ids": ("Triggers", "error", "trigger-ids {target} --check", "Inspect collisions before exporting a candidate"),
    "wave.scaling": ("Triggers", "error", "wave-verify {baseline} {target}", "Compare 75% ceiling and difficulty bindings"),
    "issue.evidence": ("ledger", "error", "issues --ledger {target}", "Check status, route and evidence"),
    "catalog.id": ("Catalog", "review", "find-id {id} --target {target}", "Review local and inherited declarations"),
    "source.mode": ("project", "error", "where", "Resolve configured source before editing"),
    "source.generated": ("Galaxy", "manual", None, "Edit Triggers or handwritten includes"),
    "catalog.semantic": ("Components", "review", "diff-dep --semantic --baseline {baseline} --current {target}", "Inspect changed objects and ordered fields"),
    "catalog.rename": ("Catalog", "review", None, "Preview rename-id, review callers, verify ref-check"),
    "catalog.override": ("Catalog", "review", "dep-conflicts --target {target}", "Review declaration layers and verify effective fields"),
    "catalog.reference": ("Unit", "review", "unit-closure --target {target} --unit {id}", "Resolve missing typed links"),
    "scripts.callbacks": ("Galaxy", "partial", None, "Verify callback signatures with sc2-editor-mcp/script.py in project context"),
    "text.anchors": ("locale", "error", "strings --mod-dir {target}", "Repair missing localized keys"),
    "terrain.capabilities": ("map", "review", "terrain capabilities", "Check supported terrain drawing operations"),
    "runtime.acceptance": ("map", "manual", None, "Record actual gameplay evidence"),
}


def run_rule(cli, args):
    template = RULES[args.rule][2]
    if not template:
        cli.error(f"{args.rule}: no standalone checker")
    fields = {"target": args.target, "baseline": args.baseline, "id": args.id}
    for key, value in fields.items():
        if ("{" + key + "}" in template) != bool(value):
            cli.error(f"{args.rule}: expected {template}")
    command = [item.format(**fields) for item in template.split()]
    return main(command + ["--ui-language", args.ui_language])


def dispatch(command, args):
    return subprocess.call([sys.executable, str(TOOLS / COMMANDS[command]), *args])


def parser():
    cli = argparse.ArgumentParser(description="SC2 offline diagnostics / 离线诊断",
                                  epilog="Pass-through / 原工具参数: " + ", ".join([*COMMANDS, "graph"]))
    sub = cli.add_subparsers(dest="command", required=True)
    for name in ("where", "start", "record", "find-id", "doctor", "rules", "check", "dep-conflicts",
                 "unit-closure", "diff-dep", "ref-check", "rename-map", "rename-id"):
        p = sub.add_parser(name)
        p.add_argument("--ui-language", choices=("zh-CN", "en"), default="zh-CN")
        if name == "check":
            selector = p.add_mutually_exclusive_group(required=True)
            selector.add_argument("--change", choices=("mod", "docs", "tools"))
            selector.add_argument("--rule", choices=sorted(RULES))
            p.add_argument("--baseline", type=Path)
            p.add_argument("--id")
            p.add_argument("--target", type=Path)
            continue
        p.add_argument("--json", action="store_true")
        p.add_argument("--limit", type=int, default=20)
        if name in ("record", "start"):
            p.add_argument("--query", help="Search issue headings and body / 搜索账本标题和正文")
            p.add_argument("--status", help="Exact lifecycle status / 精确验收状态")
        if name == "start":
            p.add_argument("--task", action="append", help="Registered task ID, repeat for multiple intents")
            p.add_argument("--intent", choices=("read","change"), default="read")
            p.add_argument("--risk", action="append")
        if name == "record":
            p.add_argument("--ledger", type=Path)
        if name == "find-id":
            p.add_argument("ids", nargs="+", help="Case-sensitive ID / 区分大小写")
            p.add_argument("--family", help="Unit, Abil, Button, …")
            p.add_argument("--target", type=Path)
            p.add_argument("--mods-dir", type=Path)
        if name == "doctor":
            p.add_argument("--scope", choices=("workspace", "project", "deliverable"), default="workspace")
        if name in ("doctor", "dep-conflicts", "unit-closure"):
            p.add_argument("--target", type=Path, required=name != "doctor")
            p.add_argument("--mods-dir", type=Path)
        if name == "unit-closure":
            p.add_argument("--unit", required=True)
        if name in ("diff-dep", "ref-check"):
            p.add_argument("--baseline", type=Path, required=True)
            p.add_argument("--current", type=Path, required=True)
        if name == "diff-dep":
            p.add_argument("--semantic", action="store_true", help="Compare objects and fields / 比较对象与字段")
        if name in ("rename-map", "rename-id", "ref-check"):
            p.add_argument("--mapping", type=Path, required=True)
        if name == "rename-map":
            action = p.add_mutually_exclusive_group()
            action.add_argument("--add", metavar="OLD=NEW")
            action.add_argument("--done", metavar="OLD")
            p.add_argument("--table")
            p.add_argument("--dependency")
        if name == "rename-id":
            p.add_argument("--target", type=Path, required=True)
            p.add_argument("--apply", action="store_true", help="Apply reviewed preview / 应用已核对的预览")
            p.add_argument("--fingerprint", help="Required for --apply / 写入时必须提供预览校验值")
    return cli


def suggested_checks(query, tasks=None):
    text = query.casefold()
    registry = json.loads((ROOT / "integrations/CAPABILITIES.json").read_text("utf-8"))
    checks = []
    for route in registry["routes"]:
        if route['id'] not in (tasks or ()) and not any(term in text for term in route["match"]):
            continue
        skill = route["skill"]
        rule = route["rule"]
        if skill not in registry["workflows"]:
            raise ValueError(f"Unknown workflow: {skill}")
        command = route.get("command") or RULES[rule][2] or "rename-id --help"
        checks.append(dict(rule=rule, skill=skill, command="python tools/sc2.py " + command))
    return checks


def inspect(args):
    command = args.command
    if command == "rules":
        return [dict(id=k, scope=s, severity=v, checker=c.split()[0] if c else None,
                     invocation=c, action=a) for k, (s, v, c, a) in RULES.items()], []
    if command == "find-id":
        target, mods = args.target, args.mods_dir
        if not target:
            info = diag.location(ROOT)
            if not info["ready"]:
                raise ValueError("source unavailable")
            target, mods = info["source"], mods or info["installed"].parent
        return diag.find_id(target, mods, args.ids, args.family)
    if command == "record":
        path = args.ledger
        if not path:
            data = diag.location(ROOT)["data"]
            if not data:
                raise ValueError("no selected project")
            path = data / "docs/issues.md"
        return records(path, args.query, args.status), []
    if command in ("where", "start"):
        info = diag.location(ROOT)
        problems = [] if info["ready"] else ["source unavailable"]
        if command == "start" and (args.query or args.task or args.risk or args.intent == "change"):
            info["route"] = route_task(args.query or "", args.task, intent=args.intent, risks=args.risk)
            info["checks"] = suggested_checks(args.query or "", info["route"]["tasks"])
        if command == "start" and info.get("source") and info["ready"]:
            from sc2_prepare import prepare
            try:
                info["graph"] = prepare(info["source"])
                if not info["graph"].get("ok"):
                    problems.append("Graph preparation failed")
            except (OSError, RuntimeError, ValueError) as exc:
                problems.append(str(exc))
        if command == "start" and info["data"]:
            docs = info["data"] / "docs"
            info.update(docs=docs, issues=docs / "issues.md", routing=ROOT / "wiki/index.md")
            if info["issues"].is_file():
                matches = records(info["issues"], args.query, args.status, hints=bool(args.query))
                info.update(issue_count=len(matches), recent=matches[:min(args.limit, 5)])
            else:
                problems.append("issue ledger unavailable")
        return [info], problems
    if command == "doctor":
        if args.scope == "workspace" and args.target:
            raise ValueError("--target requires --scope project or deliverable")
        rows, problems = diag.doctor(ROOT, args.scope, args.target, args.mods_dir, COMMANDS.values())
        if args.scope == "project" and not args.target:
            data = diag.location(ROOT)["data"]
            if data:
                ledger = data / "docs/issues.md"
                index = data / "runtime/catalog/catalog.sqlite"
                health = graph_health(index, ROOT)
                rows.append(dict(graph=health, ledger=ledger, ledger_count=len(records(ledger)) if ledger.is_file() else 0,
                                 catalog_present=index.is_file(),
                                 official_base_present=base_path(ROOT).is_file(),
                                 assets_present="assets" in health.get("partitions", []) or (data / "runtime/integrations/sc2graph/project.sqlite").is_file(),
                                 catalog_inputs=index.with_suffix(".sqlite.inputs.json").is_file(),
                                 staging_count=sum(1 for _ in (data / "runtime").glob(".catalog.stage-*")),
                                 storage_command="python tools/sc2.py storage audit",
                                 evidence_command=f'python tools/sc2.py issues --ledger "{ledger}"'))
        return rows, problems
    if command == "rename-map":
        from sc2_rename import manage
        return manage(args.mapping, args.add, args.table, args.dependency, args.done)
    if command == "rename-id":
        from sc2_rename import rename
        return rename(ROOT, args.target, args.mapping, args.apply, args.fingerprint, args.limit)
    if command == "diff-dep" and args.semantic:
        from sc2_semantic import difference
        return difference(args.baseline, args.current, args.limit)
    if command == "diff-dep":
        return diag.difference(args.baseline, args.current), []
    if command == "ref-check":
        return diag.references(args.baseline, args.current, args.mapping)
    ctx = diag.context(args.target, args.mods_dir)
    if command == "unit-closure":
        return diag.closure(ctx, args.unit, args.limit)
    return list(diag.conflicts(ctx, args.limit)), diag.evidence(ctx)


def main(argv):
    if (argv[:2] == ["graph", "query"] and __name__ == "__main__"
            and not any(arg.split("=", 1)[0] == "--project-id" for arg in argv[2:])):
        # Reuse this CLI interpreter. The query entry point owns parsing and exit.
        import runpy
        sys.argv[1:] = argv[2:]
        runpy.run_path(str(TOOLS / "sc2-catalog-query.py"), run_name="__main__")
        return 0
    if argv[:2] in (["graph", "serve"], ["graph", "service"]):
        return subprocess.call([sys.executable, str(TOOLS / "sc2-catalog-query.py"), *argv[1:]])
    if argv and argv[0] == "graph":
        if len(argv) > 1 and argv[1] in ("index", "query", "solve", "mechanism", "prepare") and not any(
                arg.split("=", 1)[0] == "--project-id" for arg in argv[2:]):
            script = {"index": "build-sc2-catalog-graph.py", "query": "sc2-catalog-query.py",
                      "solve": "sc2_numeric.py", "mechanism": "sc2_mechanism.py", "prepare": "sc2_prepare.py"}[argv[1]]
            return subprocess.call([sys.executable, str(TOOLS / script), *argv[2:]])
        return subprocess.call([sys.executable, str(TOOLS / "sc2-local.py"), "graph", *argv[1:]])
    if argv and argv[0] in COMMANDS:
        return dispatch(argv[0], argv[1:])
    cli = parser()
    if not argv:
        cli.print_help()
        return 0
    args = cli.parse_args(argv)
    if args.command == "check":
        if args.rule:
            return run_rule(cli, args)
        if args.baseline or args.id:
            cli.error("--baseline and --id require --rule")
        options = ["--scope", args.change, "--ui-language", args.ui_language]
        if args.change == "mod":
            if not args.target or not args.target.is_dir():
                cli.error("mod requires --target DIR")
            options.extend(["--mod-dir", str(args.target.resolve())])
        elif args.target:
            cli.error("--target applies to mod only")
        return dispatch("tests", options)
    if not 1 <= args.limit <= 500:
        cli.error("--limit: 1..500")
    try:
        rows, problems = inspect(args)
        status = "partial" if problems else "ok"
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ET.ParseError) as exc:
        rows, problems, status = [], [str(exc)], "error"
    limit = args.limit
    result = dict(command=args.command, status=status, total=len(rows),
                  truncated=max(len(rows), len(problems)) > limit or
                  any(isinstance(row, dict) and row.get("truncated") for row in rows[:limit]),
                  items=rows[:limit], problems=problems[:limit])
    if args.command == "find-id" and status != "error":
        matches = {row["id"] for row in rows}
        result["unmatched"] = sorted(set(args.ids) - matches)[:limit]
        result["truncated"] |= len(set(args.ids) - matches) > limit
    if not args.json:
        label = {"partial": "证据不完整", "ok": "检查完成", "error": "检查失败"}[status]
        print(args.command, label if args.ui_language == "zh-CN" else status, len(rows))
    print(json.dumps(result, ensure_ascii=False, default=str, indent=None if args.json else 2))
    return 2 if status == "error" else int(status == "partial")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
