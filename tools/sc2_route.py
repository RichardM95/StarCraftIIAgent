"""Validate agent-selected intents against the same registry on both transports."""
import json
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "integrations/CAPABILITIES.json"
LEVELS = ("quick", "local", "mechanism", "system", "audit")


def route(query="", intents=None, *, intent="read", risks=None):
    data = json.loads(REGISTRY.read_text("utf8"))
    rules = {r["id"]: r for r in data["routes"]}
    if intent not in ("read", "change") or not isinstance(query, str):
        raise ValueError("Invalid task intent")
    if intents is not None and (not isinstance(intents, list) or
                                any(not isinstance(i, str) or i not in rules for i in intents)):
        raise ValueError("Choose registered intents")
    if risks is not None and (not isinstance(risks, list) or any(
            r not in ("shared", "conflict", "incomplete", "cross_gameplay", "irreversible") for r in risks)):
        raise ValueError("Unknown risk")
    text = query.casefold()
    chosen = set(intents or ())
    # Keep secondary tasks even when the agent has supplied a primary intent.
    chosen.update(k for k, r in rules.items() if any(w in text for w in r["match"]))
    selected = [r for k,r in rules.items() if k in chosen]
    if any(r["skill"] not in data["workflows"] for r in selected):
        raise ValueError("Unregistered workflow")
    level = max((LEVELS.index(r["depth"]) for r in selected), default=0)
    if risks:
        level = max(level, 4 if "conflict" in risks else 3)
    checks = list(dict.fromkeys(r["rule"] for r in selected))
    if intent == "change":
        checks.extend(["source.mode","source.generated","issue.evidence"])
    if risks:
        checks.extend(["catalog.override","sc2_graph_impact"])
    return dict(tasks=[r["id"] for r in selected], depth=LEVELS[level],
                workflows=list(dict.fromkeys(r["skill"] for r in selected)),
                checks=list(dict.fromkeys(checks)), intent=intent,
                review_required=bool(intent=="change" and (risks or not selected)),
                write_authorized=False)
