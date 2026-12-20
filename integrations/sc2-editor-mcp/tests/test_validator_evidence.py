"""Decision evidence must be scoped, current and independent of the project names."""
from hashlib import sha256
import json
import sqlite3
import zlib
from contextlib import closing

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.validator_evidence import annotate, implicit_slots, scope_warnings


def test_ignored_entries_are_examined_and_diagnostics_are_retained(tmp_path):
    path = tmp_path / "AbilData.xml"
    path.write_text('<Catalog><const id="$Value" value="NearTarget"/><SCost>'
                    '<Charge Link="Abil/##id##"/></SCost></Catalog>')
    ctx = {"roots":[tmp_path], "fingerprints":{str(path):sha256(path.read_bytes()).hexdigest()}}
    global_warnings = [dict(code="unsupported_catalog_entry", file=str(path), tag=t)
                       for t in ("const","SCost")]
    traces = {name:dict(warnings=global_warnings[:], incoming=[]) for name in ("NearTarget","FarTarget")}
    traces["NearTarget"]["warnings"].append(dict(code="missing_catalog_parent"))
    annotate(traces, global_warnings, ctx, {})
    assert traces["FarTarget"]["warnings"] == global_warnings
    assert traces["FarTarget"]["blocking_warnings"] == []
    assert traces["NearTarget"]["blocking_warnings"] == [global_warnings[0],dict(code="missing_catalog_parent")]
    path.write_text('<Catalog><const id="$X" value="##id##"/></Catalog>')
    with pytest.raises(SC2Error) as exc:
        scope_warnings(global_warnings, {"FarTarget"}, ctx)
    assert exc.value.code == "source_context_stale"
    ctx["fingerprints"][str(path)] = sha256(path.read_bytes()).hexdigest()
    assert scope_warnings(global_warnings, {"FarTarget"}, ctx)["FarTarget"] == global_warnings


def test_unknowns_and_unexamined_locale_are_not_cleared(tmp_path):
    locale = tmp_path / "zhCN.SC2Data"
    locale.mkdir()
    warnings = [dict(code="no_base_catalog", root=str(tmp_path)),
                dict(code="locale_not_selected", root=str(tmp_path), locales=[locale.name]),
                dict(code="new_warning")]
    ctx = {"roots":[str(tmp_path)]}
    assert scope_warnings(warnings, {"V"}, ctx)["V"] == warnings[-1:]
    (locale/"GameData.xml").write_text("<Catalog/>")
    assert scope_warnings(warnings, {"V"}, ctx)["V"] == warnings


@pytest.mark.parametrize("default, parent, count, proven", [
    ("", "", 1, True), ("<AreaArray/>", "", 1, False),
    ("", ' parent="P"', 1, False), ("", "", 2, False)])
def test_singleton_append_requires_complete_declaration_evidence(tmp_path, default, parent, count, proven):
    file = tmp_path / "ValidatorData.xml"
    tag = "CValidatorLocationEnumArea"
    area = '<AreaArray><Radius value="10"/></AreaArray>'
    file.write_text(f'<Catalog><{tag} default="1">{default}</{tag}>'
                    f'<{tag} id="V"{parent}>{area*count}</{tag}></Catalog>')
    digest = sha256(file.read_bytes()).hexdigest()
    ctx = {"fingerprints":{str(file):digest}}
    header = ["Catalog", [], [[tag, {"default":"1"}, None], [tag, {"id":"V"}, None]]]
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("create table document(path,sha);create table document_summary(path,data);")
        db.execute("insert into document values(?,?)",(str(file),digest))
        db.execute("insert into document_summary values(?,?)",(str(file),zlib.compress(json.dumps(header).encode())))
        slots = implicit_slots(db, ctx, tmp_path, {"V"})
        assert ("V" in slots) == proven
        db.execute("delete from document_summary")
        assert not implicit_slots(db, ctx, tmp_path, {"V"})


def test_shared_typed_chain_and_slot_match_before_and_after_index(tmp_path):
    from sc2_mcp import reference_index
    from sc2_mcp.service import Service
    from sc2_decision import decide

    root = tmp_path / "Sharing.SC2Map"
    data = root / "Base.SC2Data/GameData"
    data.mkdir(parents=True)
    (root / "DocumentInfo").write_text("<DocInfo/>")
    (data / "ValidatorData.xml").write_text("""<Catalog>
        <CValidatorCombine id="Gate"><CombineArray value="Range"/></CValidatorCombine>
        <CValidatorLocationEnumArea id="Range">
            <AreaArray><Radius value="10"/></AreaArray>
        </CValidatorLocationEnumArea>
        </Catalog>""")
    (data / "AbilData.xml").write_text("""<Catalog>
        <CAbilEffectInstant id="A"><AutoCastValidatorArray value="Gate"/></CAbilEffectInstant>
        <CAbilEffectInstant id="B"><AutoCastValidatorArray value="Gate"/></CAbilEffectInstant>
        </Catalog>""")
    service = Service(tmp_path/"state")
    try:
        pid = service.projects.open(str(root))["project_id"]
        ctx = service.prepare_dependencies(pid)
        decisions = []
        for warm in (False, True):
            if warm:
                reference_index.warm_references(service, pid, ctx)
            traces = reference_index.validator_usages(service, pid, ctx, ["Range","Gate"], implicit=["Range"])
            assert traces["Range"]["slot_evidence"]["index"] == "0"
            row = dict(validator="Range",current=["10"],consumers=[("CAbilEffectInstant","A")])
            plan = dict(operations=[],validator_review=[row])
            branch = dict(validator="Range",slot=None,radius="12")
            decide(dict(ability="A",change_plan=plan,derived=dict(branches=[branch])),traces,True)
            assert row["decision"] == "confirm" and not plan["operations"]
            assert row["effective_owners"] == [("Abil","A"),("Abil","B")]
            assert [e["confidence"] for e in row["reference_paths"]] == ["typed_field"]*3
            decisions.append(row)
        assert decisions[0] == decisions[1]
    finally:
        service.jobs.shutdown()
