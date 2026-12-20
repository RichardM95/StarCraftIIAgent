"""Classify changes against direct effective references from one generation."""


from decimal import Decimal


def decide(result, traces, complete):
    plan = result["change_plan"]
    branches = result["derived"].get("branches", [])
    owner = ("Abil", result["ability"])
    sources = result.get("area_sources", {})
    scripts = result.get("script_evidence", {}).get("references", [])
    for op in plan["operations"]:
        if op["catalog"] == "Effect" and "Effect:" + op["object_id"] in sources:
            op.update(operation="set_area_radius", **sources["Effect:" + op["object_id"]])
    def affects_range(ref):
        kind = ref.get("catalog")
        if kind == "Validator":
            return False  # Check these against the individual chains below.
        if ref["status"] == "no_static_caller":
            return False
        if ref.get("object_id") or ref["status"] == "unparsed":
            return True
        if ref.get("access") != "write":
            return False
        prefix = ref.get("field_root") or (ref.get("field") or "").split("[")[0].split(".")[0]
        return not prefix or prefix in ("AreaArray", "AutoCastRange", "AutoCastValidatorArray", "Effect")

    plan["script_review"] = [s for s in scripts if affects_range(s)]
    for row in plan["validator_review"]:
        start = row["validator"]
        evidence, links = [], []
        slot = traces.get(start, {}).get("slot_evidence")
        binding = sources.get("Validator:" + start, {})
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
            blockers = trace.get("blocking_warnings", trace.get("warnings", []))
            if blockers:
                risks.add("reference_warnings")
                evidence.append(dict(validator=name, warnings=blockers))
            if trace.get("missing"):
                risks.add("missing_links")
            for edge in trace.get("incoming", []):
                if edge.get("confidence") != "typed_field":
                    risks.add("untyped_reference")
                links.append(dict(validator=name, source=edge["from"], field=edge.get("field"),
                                  confidence=edge.get("confidence"), origin=edge.get("source")))
                source = edge["from"]
                kind, ident = source["catalog"], source["object_id"]
                if kind == "Validator":
                    walk(ident, path + (name,))
                else:
                    owners.add((kind, ident))

        walk(start, ())
        if row.get("upstream") and visited != set(row["upstream"]):
            risks.add("unverified_branch")
        row["script_references"] = [s for s in scripts if
            (s.get("catalog") in ("Validator", None) and s.get("object_id") in visited)
            or (s.get("catalog") == "Validator" and not s.get("object_id"))]
        if row["script_references"]:
            risks.add("script_reference")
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
            if (matches[0]["slot"] is None and slot and slot["index"] == "0"
                    and row["current"] == [slot["radius"]]):
                row["slot_evidence"] = slot
            else:
                risks.add("implicit_or_nonzero_slot")
        row.update(reference_paths=links, blocking_evidence=evidence,
                   coverage=traces.get(start, {}).get("coverage"))
        row.update(incoming=traces.get(start, {}).get("incoming", []),
                   effective_owners=sorted(owners), reasons=sorted(risks))
        if (owners | local) - {owner}:
            row.update(status="shared", decision="confirm",
                       alternatives={"isolate":"Clone the validator chain and rewire only this ability",
                                     "shared_change":sorted(owners | local)})
        elif risks:
            row.update(status="unknown", decision="hold")
        elif "slot_evidence" in row and (not binding or
                not binding["normalize"] or binding["source_sha256"] != slot["sha256"]
                or "script_evidence" not in result):
            # No automatic edit without the matching declaration and script scan.
            row.update(status="exclusive", decision="normalize_first",
                       proposed_radius=matches[0]["radius"],
                       required_action="Normalize the singleton array in an isolated copy and recheck")
        else:
            row.update(status="exclusive", decision="include")
            if "slot_evidence" in row:
                row["normalization"] = "verify_and_index_zero"
            target = matches[0]["radius"]
            if Decimal(row["current"][0]) != Decimal(target):
                plan["operations"].append(dict(operation="set_area_radius" if binding else "set",
                    **binding, catalog="Validator",
                    object_id=start, field_path="AreaArray[0].Radius",
                    expected=row["current"][0], value=target))
    plan["decision"] = ("candidate" if complete and branches and not plan["script_review"] and
                        all(r["decision"] == "include" for r in plan["validator_review"])
                        else "review")
