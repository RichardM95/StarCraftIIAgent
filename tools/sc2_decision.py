"""Classify changes against direct effective references from one generation."""


from decimal import Decimal


def decide(result, traces, complete):
    plan = result["change_plan"]
    branches = result["derived"].get("branches", [])
    owner = ("Abil", result["ability"])
    for row in plan["validator_review"]:
        start = row["validator"]
        risks, owners, visited = set(), set(), set()

        def walk(name, path):
            if name in path or len(path) > 64:
                risks.add("cycle_or_depth")
                return
            if name in visited:
                return
            visited.add(name)
            trace = traces.get(name, {})
            if trace.get("error") or not trace.get("incoming"):
                risks.add(trace.get("error") or "missing_references")
            if trace.get("warnings"):
                risks.add("reference_warnings")
            for edge in trace.get("incoming", []):
                source = edge["from"]
                kind, ident = source["catalog"], source["object_id"]
                if kind == "Validator":
                    walk(ident, path + (name,))
                else:
                    owners.add((kind, ident))

        walk(start, ())
        if not complete:
            risks.add("incomplete_dependencies")
        if owner not in owners:
            risks.add("unverified_owner")
        local = {(tag[1:] if not tag.startswith("CAbil") else "Abil", ident)
                 for tag, ident in row["consumers"]}
        if local != owners:
            risks.add("source_disagreement")
        matches = [b for b in branches if b["validator"] == start]
        if len(matches) != 1:
            risks.add("ambiguous_branch")
        elif matches[0]["slot"] != "0":
            risks.add("implicit_or_nonzero_slot")
        row.update(incoming=traces.get(start, {}).get("incoming", []),
                   effective_owners=sorted(owners), reasons=sorted(risks))
        if (owners | local) - {owner}:
            row.update(status="shared", decision="confirm",
                       alternatives={"isolate":"Clone the validator chain and rewire only this ability",
                                     "shared_change":sorted(owners | local)})
        elif risks:
            row.update(status="unknown", decision="hold")
        else:
            row.update(status="exclusive", decision="include")
            target = matches[0]["radius"]
            if Decimal(row["current"][0]) != Decimal(target):
                plan["operations"].append(dict(operation="set", catalog="Validator",
                    object_id=start, field_path="AreaArray[0].Radius",
                    expected=row["current"][0], value=target))
    plan["decision"] = ("candidate" if complete and branches and
                        all(r["decision"] == "include" for r in plan["validator_review"])
                        else "review")
