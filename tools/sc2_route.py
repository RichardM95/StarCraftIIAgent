"""Validate agent-selected intents against the same registry on both transports."""
import json
import re
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "integrations/CAPABILITIES.json"
LEVELS = ("quick", "local", "mechanism", "system", "audit")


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


RISKS = ("shared", "conflict", "incomplete", "cross_gameplay", "irreversible")


def matches(text, term):
    term = term.casefold()
    if term.isascii():
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text))
    return term in text


def expand_tasks(rules, chosen):
    """Order explicit prerequisites before consumers, rejecting broken plans."""
    active, done, ordered = set(), set(), []

    def visit(name):
        if name in active or name not in rules:
            raise ValueError(f"Invalid or cyclic task dependency: {name}")
        if name in done:
            return
        active.add(name)
        required = rules[name].get("requires", [])
        if not isinstance(required, list) or not all(isinstance(i, str) for i in required):
            raise ValueError(f"Invalid prerequisites: {name}")
        for dep in required:
            visit(dep)
        active.remove(name)
        done.add(name)
        ordered.append(rules[name])

    for name in rules:
        if name in chosen:
            visit(name)
    return ordered


def route(query="", intents=None, *, intent="read", risks=None):
    data = json.loads(REGISTRY.read_text("utf8"))
    rules = {r["id"]: r for r in data["routes"]}
    if len(rules) != len(data["routes"]):
        raise ValueError("Duplicate task ID")
    if intent not in ("read", "change") or not isinstance(query, str):
        raise ValueError("Invalid task intent")
    if intents is not None and (not isinstance(intents, list) or
                                any(not isinstance(i, str) or i not in rules for i in intents)):
        raise ValueError("Choose registered intents")
    if risks is not None and (not isinstance(risks, list) or any(
            r not in RISKS for r in risks)):
        raise ValueError("Unknown risk")
    text = query.casefold()
    chosen = set(intents or ())
    # Keep secondary tasks even when the agent has supplied a primary intent.
    chosen.update(k for k, r in rules.items() if any(matches(text, w) for w in r["match"]))
    selected = expand_tasks(rules, chosen)
    operations = {item["operation"] for item in data["operations"]}
    for item in selected:
        if item["rule"] not in RULES and item["rule"] not in operations:
            raise ValueError("Unregistered check")
        if any(topic not in data["topics"] for topic in item.get("topics", [])):
            raise ValueError("Unregistered topic")
    if any(r["skill"] not in data["workflows"] for r in selected):
        raise ValueError("Unregistered workflow")
    level = max((LEVELS.index(r["depth"]) for r in selected), default=0)
    if risks:
        level = max(level, 4 if "conflict" in risks else 3)
    checks = list(dict.fromkeys(r["rule"] for r in selected))
    maintenance = bool(selected) and all(r["id"].startswith(("agent.", "skills.", "docs.")) for r in selected)
    if maintenance and intent == "change":
        checks.extend(["skills.metadata", "docs.links", "docs.pairs"])
    elif intent == "change":
        checks.extend(["source.mode","source.generated","issue.evidence"])
    if risks and not maintenance:
        checks.extend(["catalog.override","sc2_graph_impact"])
    checks = list(dict.fromkeys(checks))
    required, suggestions = [], []
    for rule in checks:
        owners = [r for r in selected if r["rule"] == rule]
        template = RULES.get(rule, (None, None, None, None))[2]
        operation = rule if rule.startswith("sc2_graph_") else None
        action = "python tools/sc2.py " + template if template else None
        required.append(dict(rule=rule, command=action, operation=operation,
                             manual=RULES[rule][3] if not action and not operation else None,
                             status="pending"))
        hint = owners[0].get("command") if owners else None
        command = action or ("python tools/sc2.py " + hint if hint else operation or RULES[rule][3])
        suggestions.append(dict(rule=rule, skill=owners[0]["skill"] if owners else "sc2-tools-validation",
                                command=command))
    depth = LEVELS[level]
    prepare = not maintenance and (level >= 2 or any(
        r["id"] in {"trace", "symbols", "impact", "references", "resolve", "search", "icon"}
        or r["rule"] == "sc2_graph_search" for r in selected))
    blockers = ["unclassified"] if not selected else []
    blockers.extend(r for r in dict.fromkeys(risks or []) if r in ("conflict", "incomplete"))
    return dict(tasks=[r["id"] for r in selected], depth=depth,
                workflows=list(dict.fromkeys(r["skill"] for r in selected)),
                topics=list(dict.fromkeys(t for r in selected for t in r.get("topics", []))),
                checks=checks, required_checks=required, suggestions=suggestions,
                optional_checks=["sc2_graph_impact"] if selected and not maintenance and not risks
                                and "sc2_graph_impact" not in checks else [],
                evidence=[], blocking_reasons=blockers, prepare_graph=prepare, intent=intent,
                approval_required=intent == "change" and bool(set(risks or ()) & {"irreversible","cross_gameplay"}),
                review_required=bool(intent=="change" and (risks or not selected)),
                write_authorized=False)
