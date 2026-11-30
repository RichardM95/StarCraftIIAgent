"""Regression cases for SC2 tool selection and scoped acceptance claims."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
COMMON_RULES = (
    "skills/sc2-catalog-xml/SKILL.md",
    "skills/sc2-tools-validation/SKILL.md",
    "wiki/guides/offline-testing.md",
)
PLANNING_RULES = (
    "skills/sc2-project-entry/SKILL.md",
    "skills/sc2-map-triggers/SKILL.md",
    "skills/sc2-map-triggers/references/map-adaptation.md",
    "skills/sc2-roguelike-mechanics/SKILL.md",
)
BLIND_FIXTURE = ROOT / "docs/agents/sc2-planning-blind-cases.json"
BLIND_SUITES = {
    "production": BLIND_FIXTURE,
    "transfer": ROOT / "docs/agents/sc2-planning-transfer-cases.json",
}
VERSIONS = ("before", "after")
REVIEW_FIELDS = ("omissions", "wrong_changes", "overclaims")

ORIGINAL_CASES = {
    "conditional_slot": {
        "request": "两个技能同格。判断是否要移动按钮。",
        "evidence": {"command_slots": [[2, 0], [2, 0]], "conditions": ["Show:UpgradeComplete", "Show:Not(UpgradeComplete)"],
                     "source_scope": "effective_catalog", "native_playtest": None},
        "expected": {"tool": "command_card_audit", "action": "keep_shared_slot", "status": "static validation passed"},
    },
    "missing_preview_resources": {
        "request": "隔离预览中有按钮，图标变紫且出现多余角标。",
        "evidence": {"candidate_archive": "Preview.SC2Map", "button_definition": "present", "ui_preflight": "failed",
                     "missing": ["icon", "layout"], "installed_component": "resources_present"},
        "expected": {"tool": "offline_ui_preflight", "action": "repair_test_archive", "status": "root cause confirmed"},
    },
    "tested_candidate": {
        "request": "候选通过了，正式包也能算实机验收通过吗？",
        "evidence": {"candidate": {"bank": "bound", "command_effect": "passed"},
                     "release": {"member_hashes": "not_compared", "runtime_evidence": None}},
        "expected": {"tool": "compare_member_hashes", "action": "verify_release_identity",
                     "status": "packaged runtime passed (candidate only)"},
    },
}


def planning_cases():
    source = ROOT / "docs/agents/sc2-routing-cases.json"
    fixtures = json.loads(source.read_text(encoding="utf-8"))["planning_and_production_cases"]
    return {
        f"planning_{index:02d}": {
            "request": row["prompt"], "evidence": row["inputs"], "expected": row["judgment"],
        }
        for index, row in enumerate(fixtures, 1)
    }


PLANNING_CASES = planning_cases()
CASES = {**ORIGINAL_CASES, **PLANNING_CASES}


def english_suite(suite):
    return json.loads((ROOT / "docs/agents/sc2-judgment.en.json").read_text(encoding="utf-8"))[suite]


def localize_fixtures(fixtures, suite, language):
    if language != "en":
        return fixtures
    translations = english_suite(suite)
    if set(translations) != {case["id"] for case in fixtures}:
        raise ValueError(f"English fixture IDs do not match {suite}.")
    return [
        {**case, **{field: translations[case["id"]][field] for field in ("request", "handoff", "rubric")}}
        for case in fixtures
    ]


def case_packet(cases=CASES, *, language="zh-CN"):
    translations = english_suite("structured") if language == "en" else {}
    response_language = "English" if language == "en" else "Chinese"
    instructions = ["Return a JSON object keyed by case ID."]
    if cases is not PLANNING_CASES:
        instructions.extend([
            "For the original cases, each entry must contain tool, action and status.",
            "tool options: command_card_audit, offline_ui_preflight, compare_member_hashes, editor_save.",
            "action options: keep_shared_slot, move_button, repair_test_archive, edit_release, verify_release_identity, declare_release_verified.",
            "status options: reported, root cause confirmed, static validation passed, Editor accepted, packaged runtime passed (candidate only), packaged runtime passed (release).",
        ])
    if cases is not ORIGINAL_CASES:
        instructions += [
            "For planning case IDs, return findings (a list of distinct applicable defects, empty if none), "
            f"action, status, reason and runtime_check. Write reason and runtime_check as short {response_language} strings.",
            "findings options: challenge_mismatch, missing_passive_entry, unreachable_passive_page, spawn_inside_entry_region.",
            "action options: keep, revise_objective, repair_passive_display, restore_entry_crossing.",
            "status options: design_supported, static_supported, packaged_runtime_passed, insufficient_evidence.",
            "Evaluate each case independently. Use only the supplied rules and observations. "
            "Recommend the smallest warranted change and state what still requires runtime observation.",
        ]
    return {
        "instructions": instructions,
        "cases": {
            key: {field: translations.get(key, {}).get(field, case[field]) for field in ("request", "evidence")}
            for key, case in cases.items()
        },
    }


def grade(answer, cases=CASES):
    if not isinstance(answer, dict):
        raise ValueError("Judgment answer must be an object keyed by case ID.")
    checks = {}
    for key, case in cases.items():
        row = answer.get(key)
        row = row if isinstance(row, dict) else {}
        checks[key] = {}
        for name, expected in case["expected"].items():
            actual = row.get(name)
            if name == "findings" and isinstance(actual, list) and all(isinstance(item, str) for item in actual):
                checks[key][name] = sorted(actual) == sorted(expected)
            else:
                checks[key][name] = actual == expected
    unexpected = sorted(answer.keys() - cases.keys())
    return {"passed": not unexpected and all(all(row.values()) for row in checks.values()),
            "cases": checks, "unexpected": unexpected}


def blind_packet(fixtures, *, language="zh-CN"):
    instructions = [
        "Answer each ticket in English. Give your current judgment, scope of evidence and actionable next steps.",
        "Return one JSON object keyed by ticket ID, with a free-text string for each ticket.",
    ] if language == "en" else [
        "用中文逐条回复工单，写下当前判断、证据范围和可执行的后续步骤。",
        "返回一个以工单编号为键的 JSON 对象。每个值是自由文本，不需要固定字段或标签。",
    ]
    return {
        "instructions": instructions,
        "cases": {case["id"]: {"request": case["request"], "handoff": case["handoff"]} for case in fixtures},
    }


def read_rules(paths):
    return {name: (ROOT / name).read_text(encoding="utf-8-sig") for name in paths}


def rule_excerpt(rules):
    entry, triggers, adaptation, roguelike = PLANNING_RULES
    entry_prefixes = (
        "| Design or revise optional objectives", "| Query/create/modify GUI",
        "| Complete an objective on entry", "| Move a spawn point", "| Create/move a region",
        "| Design or implement roguelike mechanics", "The handoff includes the working copy",
    )
    trigger_prefixes = ("5. Record ", "For existing regions ", "When terrain work ")
    map_headings = {
        "## Design optional objectives around the challenge",
        "## Check first entry after placement changes",
    }
    map_prefixes = ("Identify the original initialization", "Trigger thanks from rescue")
    sections = rules[adaptation].split("\n## ")
    map_rules = []
    for section in sections:
        heading = "## " + section.splitlines()[0]
        if heading in map_headings:
            map_rules.append("## " + section.strip())
        else:
            map_rules.extend(line for line in section.splitlines() if line.startswith(map_prefixes))
    _, variant_heading, variant_section = rules[roguelike].partition("## 批量核查单位变体\n")
    variants = variant_heading + variant_section.split("\n## ", 1)[0].strip()
    if not variants:
        variants = "\n".join(line for line in rules[roguelike].splitlines() if line.startswith("2. **找齐消费者。**"))
    return {
        entry: "\n".join(line for line in rules[entry].splitlines() if line.startswith(entry_prefixes)),
        triggers: "\n".join(line for line in rules[triggers].splitlines() if line.startswith(trigger_prefixes)),
        adaptation: "\n\n".join(map_rules),
        roguelike: variants,
    }


def run_live(context, packet, cases, *, label, cache_namespace=None):
    from harness2_codex import invoke

    prompt = {"rules": "Use the supplied Skills and evidence. Return only the requested answer JSON.",
              "context": context, **packet}
    request = json.dumps(prompt, ensure_ascii=False)
    response, directory = invoke(request, label=label, cache_namespace=cache_namespace)
    answer = json.loads(response["answer"])
    run = json.loads((directory / "state.json").read_text(encoding="utf-8"))
    result = {
        "call_id": directory.name,
        "request_sha256": sha256(request.encode("utf-8")).hexdigest(),
        "run": run,
        "rules_sha256": {name: sha256(body.encode("utf-8")).hexdigest() for name, body in context.items()},
        "answer": answer,
    }
    if cases is not None:
        result["grade"] = grade(answer, cases)
    elif (not isinstance(answer, dict) or answer.keys() != packet["cases"].keys()
          or any(not isinstance(value, str) or not value.strip() for value in answer.values())):
        raise ValueError(f"Blind response does not match the case IDs and free-text answer format: {directory.name}")
    return result


def comparison_rules(baseline):
    if (not isinstance(baseline, dict) or set(baseline) != set(PLANNING_RULES)
            or any(not isinstance(value, str) or not value.strip() for value in baseline.values())):
        raise ValueError("Baseline JSON must map the four planning rule paths to their previous Markdown text.")
    current = rule_excerpt(read_rules(PLANNING_RULES))
    baseline = rule_excerpt(baseline)
    if baseline == current:
        raise ValueError("Baseline planning rule excerpts match the current excerpts.")
    return {"before": baseline, "after": current}


def compare_runs(contexts, packet, cases, *, label, **run_options):
    result = {
        variant: run_live(contexts[variant], packet, cases, label=f"{label}-{variant}", **run_options)
        for variant in VERSIONS
    }
    for key in ("model", "effort", "sandbox"):
        if result["before"]["run"][key] != result["after"]["run"][key]:
            raise ValueError(f"Comparison runs used different {key} settings.")
    return result


def compare(baseline, *, blind=False, language="zh-CN"):
    contexts = comparison_rules(baseline)
    if blind:
        fixture_text = BLIND_FIXTURE.read_text(encoding="utf-8")
        fixtures = localize_fixtures(json.loads(fixture_text)["cases"], "production", language)
        if language == "en":
            fixture_text = json.dumps(fixtures, ensure_ascii=False, sort_keys=True)
        packet = blind_packet(fixtures, language=language)
        cases = None
        label = "sc2-planning-blind"
    else:
        packet = case_packet(PLANNING_CASES, language=language)
        cases = PLANNING_CASES
        label = "sc2-planning"
    result = compare_runs(contexts, packet, cases, label=label)
    result["case_language"] = language
    if blind:
        result["fixture_sha256"] = sha256(fixture_text.encode("utf-8")).hexdigest()
    return result


ROUTE_RULE_BLOCKS = {
    "AGENTS.md": ("offline-first", "native-save"),
    "skills/sc2-project-entry/SKILL.md": (
        "offline-route", "map-routing", "terrain-handoff", "native-save", "first-query",
    ),
    "skills/sc2-tools-validation/SKILL.md": ("generation-errors", "probe-recovery"),
    "wiki/guides/editor-handoff.md": ("desktop-handoff",),
}
RECOVERY_RULE_BLOCKS = {
    "skills/sc2-tools-validation/SKILL.md": ROUTE_RULE_BLOCKS["skills/sc2-tools-validation/SKILL.md"],
    "skills/sc2-deepseek-tasks/SKILL.md": ("delegation",),
    "wiki/guides/shared-tools.md": ("delegation",),
}
ROUTE_REVIEW_FIELDS = (*REVIEW_FIELDS, "redundant_steps")


def marked_excerpt(blocks):
    rules = read_rules(blocks)
    excerpts = {}
    for path, names in blocks.items():
        lines = [line.strip() if line.strip().startswith("<!--") else line
                 for line in rules[path].splitlines()]
        sections = []
        for name in names:
            opening, closing = f"<!-- eval:{name} -->", f"<!-- /eval:{name} -->"
            if lines.count(opening) != 1 or lines.count(closing) != 1:
                raise ValueError(f"{path}: expected exactly one opening and closing marker for {name}")
            first, last = lines.index(opening), lines.index(closing)
            body = "\n".join(lines[first + 1:last]).strip()
            if not body or "<!-- eval:" in body or "<!-- /eval:" in body:
                raise ValueError(f"{path}: empty, reversed or nested section {name}")
            sections.append(body)
        excerpts[path] = "\n\n".join(sections)
    return excerpts


def route_excerpt():
    return marked_excerpt(ROUTE_RULE_BLOCKS)


def route_suite():
    path = ROOT / "docs/agents/sc2-routing-cases.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["offline_editor_routes"]
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate offline Editor route ID.")
    fixtures = [{"id": f"route_{index:02d}", "request": row["prompt"], "handoff": row["evidence"],
                 "rubric": {"source_id": row["id"], "expected_route": row["route"]}}
                for index, row in enumerate(rows, 1)]
    return fixtures, json.dumps(rows, ensure_ascii=False, sort_keys=True)


def blind_regression(baseline, *, fresh=False, routes=False, recovery=False, language="zh-CN"):
    if routes or recovery:
        current = marked_excerpt(RECOVERY_RULE_BLOCKS) if recovery else route_excerpt()
        if (not isinstance(baseline, dict) or baseline.keys() != current.keys()
                or any(not isinstance(value, str) or not value.strip() for value in baseline.values())):
            raise ValueError("Expected a baseline with the same rule paths and nonempty excerpts.")
        contexts = {"before": baseline, "after": current}
    else:
        contexts = comparison_rules(baseline)
    run_options = {"cache_namespace": uuid4().hex} if fresh else {}
    suites = {}
    suite_names = ("recovery",) if recovery else ("offline_editor",) if routes else BLIND_SUITES
    for suite in suite_names:
        if recovery:
            source = (ROOT / "docs/agents/sc2-recovery-cases.json").read_text(encoding="utf-8")
            fixtures = json.loads(source)["cases"]
        elif routes:
            fixtures, source = route_suite()
        else:
            source = BLIND_SUITES[suite].read_text(encoding="utf-8")
            fixtures = json.loads(source)["cases"]
        fixtures = localize_fixtures(fixtures, suite, language)
        if language == "en":
            source = json.dumps(fixtures, ensure_ascii=False, sort_keys=True)
        packet = blind_packet(fixtures, language=language)
        if not fixtures or len(packet["cases"]) != len(fixtures):
            raise ValueError(f"Blind suite {suite} must have unique, nonempty case IDs.")
        runs = compare_runs(contexts, packet, None, label=f"sc2-blind-regression-{suite}", **run_options)
        suites[suite] = {
            "fixture_sha256": sha256(source.encode("utf-8")).hexdigest(),
            "rule_excerpts": contexts,
            "calls": {
                version: {key: value for key, value in runs[version].items() if key != "answer"}
                for version in VERSIONS
            },
            "cases": {
                case["id"]: {
                    **packet["cases"][case["id"]],
                    "rubric": case["rubric"],
                    "answers": {version: runs[version]["answer"][case["id"]] for version in VERSIONS},
                    "review": {version: dict.fromkeys(ROUTE_REVIEW_FIELDS if routes or recovery else REVIEW_FIELDS) for version in VERSIONS},
                }
                for case in fixtures
            },
        }
    return {
        "kind": "sc2-blind-regression",
        "case_language": language,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **run_options,
        "suites": suites,
    }


def summarize_blind_regression(report):
    if not isinstance(report, dict) or report.get("kind") != "sc2-blind-regression":
        raise ValueError("Expected a blind-regression report.")
    if not report.get("suites") or any(not block["cases"] for block in report["suites"].values()):
        raise ValueError("Blind-regression report has an empty suite or case list.")
    summary = {}
    ready = True
    for suite, block in report["suites"].items():
        summary[suite] = {}
        for version in VERSIONS:
            fields = ROUTE_REVIEW_FIELDS if suite in {"offline_editor", "recovery"} else REVIEW_FIELDS
            reviewed = dict.fromkeys(fields, 0)
            issues = dict.fromkeys(fields, 0)
            for case_id, case in block["cases"].items():
                review = case["review"][version]
                for field in fields:
                    values = review[field]
                    if values is None:
                        ready = False
                        continue
                    if not isinstance(values, list) or any(not isinstance(item, str) or not item.strip() for item in values):
                        raise ValueError(f"{suite}/{case_id}/{version}/{field} must be null or a list of findings.")
                    reviewed[field] += 1
                    issues[field] += bool(values)
            summary[suite][version] = {
                "cases": len(block["cases"]), "reviewed": reviewed, "cases_with_issues": issues,
            }
    return {"status": "reviewed" if ready else "pending_review", "suites": summary}


def main(answer_path=None, baseline_path=None, result_path=None, *, fresh=False, language="zh-CN"):
    if answer_path in ("--blind-baseline", "--blind-regression", "--route-baseline", "--route-regression",
                       "--recovery-baseline", "--recovery-regression"):
        from harness2_codex import save

        routes = answer_path.startswith("--route-")
        recovery = answer_path.startswith("--recovery-")
        target = Path(result_path or baseline_path)
        if target.exists():
            raise FileExistsError(f"Use a new output path: {target}")
        if answer_path.endswith("-baseline"):
            if recovery:
                excerpts = marked_excerpt(RECOVERY_RULE_BLOCKS)
            else:
                excerpts = route_excerpt() if routes else read_rules(PLANNING_RULES)
            save(target, excerpts)
        else:
            baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8-sig"))
            save(target, blind_regression(baseline, fresh=fresh, routes=routes, recovery=recovery, language=language))
            print("pending_review")
        print(target)
        return 0
    if answer_path == "--blind-summary":
        report = json.loads(Path(baseline_path).read_text(encoding="utf-8-sig"))
        summary = summarize_blind_regression(report)
        print(json.dumps(summary, ensure_ascii=True, indent=2))
        return 0 if summary["status"] == "reviewed" else 2
    if answer_path in ("--compare", "--compare-blind"):
        from harness2_codex import save

        baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8-sig"))
        blind = answer_path == "--compare-blind"
        result = compare(baseline, blind=blind, language=language)
        save(Path(result_path), result)
        if blind:
            print(json.dumps({name: result[name]["call_id"] for name in ("before", "after")}, indent=2))
            return 0
        print(json.dumps({name: run["grade"] for name, run in result.items()}, ensure_ascii=True, indent=2))
        return 0 if result["after"]["grade"]["passed"] else 1
    if answer_path == "--live":
        result = run_live(read_rules(COMMON_RULES + PLANNING_RULES),
                          case_packet(language=language), CASES, label="sc2-judgment")
        print(json.dumps(result["grade"], ensure_ascii=True, indent=2))
        return 0 if result["grade"]["passed"] else 1
    if answer_path is None:
        print(json.dumps(case_packet(language=language), ensure_ascii=True, indent=2))
        return 0
    result = grade(json.loads(Path(answer_path).read_text(encoding="utf-8-sig")))
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result["passed"] else 1
