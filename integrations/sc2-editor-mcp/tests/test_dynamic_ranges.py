"""Range planning and script evidence are read-only and source-bound."""
import hashlib

import pytest

from sc2_mcp.catalog_patch import plan_catalog_patch
from sc2_mcp.errors import SC2Error
from sc2_mcp.script_references import galaxy, scan
from sc2_mcp.agent_bridge import WORKSPACE
from sc2_decision import decide


def fixture(tmp_path, fragment='<AreaArray><Radius value="10"/></AreaArray>', parent=""):
    file = tmp_path / "Base.SC2Data/GameData/ValidatorData.xml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(('<Catalog><!-- preserve --><CValidatorLocationEnumArea id="V"' + parent + '>'
                      + fragment + '</CValidatorLocationEnumArea></Catalog>').encode())
    op = dict(operation="set_area_radius", catalog="Validator", object_id="V",
              value="12", expected="10", field_path="AreaArray[0].Radius",
              normalize=True, source_sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    return file, op


def test_normalize_and_set_atomic(tmp_path):
    path, op = fixture(tmp_path)
    original = path.read_bytes()
    changes = plan_catalog_patch(tmp_path,[tmp_path],[op])
    assert list(changes.values()) == [original.replace(b"<AreaArray>",b'<AreaArray index="0">')
                                      .replace(b'value="10"',b'value="12"')]
    for bad in [dict(expected="8"),dict(normalize=False),dict(source_sha256="wrong"),
                dict(value="NaN"),dict(field_path="AreaArray[1].Radius")]:
        with pytest.raises(SC2Error):
            plan_catalog_patch(tmp_path,[tmp_path],[dict(op,**bad)])
    with pytest.raises(SC2Error):
        plan_catalog_patch(tmp_path,[tmp_path],[op,op])
    assert path.read_bytes()==original


@pytest.mark.parametrize("xml,parent", [
    ('<AreaArray Radius="10"/><AreaArray Radius="20"/>',""),
    ('<AreaArray Radius="10" removed="1"/>',""),
    ('<AreaArray Radius="10"/>',' parent="Parent"'),
    ('<AreaArray index="1" Radius="10"/>',""),
    ('<AreaArray Radius="10"><Radius value="10"/></AreaArray>',"")])
def test_refuse_ambiguous(tmp_path,xml,parent):
    path, op = fixture(tmp_path,xml,parent)
    with pytest.raises(SC2Error):
        plan_catalog_patch(tmp_path,[tmp_path],[op])


def test_default_occupies_slot(tmp_path):
    path, op = fixture(tmp_path/"local")
    other = tmp_path/"dependency"/path.relative_to(tmp_path/"local")
    other.parent.mkdir(parents=True)
    other.write_text('<Catalog><CValidatorLocationEnumArea default="1"><AreaArray index="0"/>'
                     '</CValidatorLocationEnumArea></Catalog>')
    with pytest.raises(SC2Error):
        plan_catalog_patch(tmp_path/"local",[tmp_path/"dependency",tmp_path/"local"],[op])


TARGETS = {"Validator":{"NearRange"}, "Abil":{"A"}, "Effect":{"Search"}}


def test_const_comments_unknown():
    rows=list(galaxy('''// CatalogFieldValueSet(c_gameCatalogValidator,"NearRange","Radius");
        const string k = "Near";
        CatalogFieldValueGet(c_gameCatalogValidator, k + "Range", "AreaArray[0].Radius", 0);
        CatalogFieldValueSet(c_gameCatalogValidator, name, "Radius", 0, "1");
        /* "NearRange" */
        ''',TARGETS))
    assert [r["status"] for r in rows] == ["resolved","dynamic"]
    assert rows[0]["object_id"]=="NearRange" and rows[0]["line"]==3
    assert rows[1]["access"]=="write"


def test_wrapper_and_stale(tmp_path):
    code=tmp_path/"Lib.galaxy"
    code.write_text('''void write (int c, string id) {
    CatalogFieldValueSet(c,id,"AreaArray[0].Radius",0,"1");
}
void relay (string id) {
    if (true) { write(c_gameCatalogValidator,id); }
    else if (false) { write(c_gameCatalogValidator,"Unrelated"); }
}
void run () { relay("Near"+"Range"); }
''')
    gui=tmp_path/"Triggers"
    gui.write_text("<Root><Value>NearRange</Value></Root>")
    ctx=dict(fingerprints={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (code,gui)})
    r=scan(ctx,TARGETS)["references"]
    assert any(e.get("status")=="resolved" and len(e["via"])==2 and
               e["object_id"]=="NearRange" and e["catalog"]=="Validator" for e in r)
    assert any(e["status"]=="gui_literal" for e in r)
    gui.write_text("<Root/>")
    with pytest.raises(SC2Error):
        scan(ctx,TARGETS)


@pytest.mark.parametrize("uses", [[],[dict(status="dynamic",catalog="Validator",object_id=None)]])
def test_script_blocks_auto_normalization(uses):
    row=dict(validator="V",current=["10"],consumers=[("CAbil","A")])
    plan=dict(operations=[],validator_review=[row])
    state=dict(ability="A",change_plan=plan,area_sources={"Validator:V":dict(normalize=True,source_sha256="sha")},
               derived=dict(branches=[dict(validator="V",slot=None,radius="12")]),
               script_evidence=dict(references=uses))
    traces={"V":dict(slot_evidence=dict(index="0",radius="10",sha256="sha"),
                     incoming=[{"from":dict(catalog="Abil",object_id="A"),"confidence":"typed_field"}])}
    decide(state,traces,True)
    if uses:
        assert row["decision"]=="hold" and not plan["operations"]
    else:
        assert row["decision"]=="include" and plan["operations"][0]["normalize"]

def test_cache_keeps_proposals_separate_and_rechecks_new_generation(tmp_path, monkeypatch):
    import sc2_mechanism
    from sc2_mcp.script_references import mechanism_inputs
    calls = []

    def inspect(root, ability, proposed):
        calls.append(proposed)
        return dict(search="Search", source_hashes={}, proposed=proposed,
                    change_plan=dict(validator_review=[dict(upstream=["NearRange"])]))

    monkeypatch.setattr(sc2_mechanism, "inspect_range", inspect)
    state = tmp_path/"state"
    ctx = dict(source_context_id="one",fingerprints={})
    def query(value):
        return mechanism_inputs(state, ctx, tmp_path, "A", value)

    assert not query("12")["script_evidence"]["references"]
    assert query("12")["proposed"] == "12"
    assert query("14")["proposed"] == "14"
    path = tmp_path/"Lib.galaxy"
    path.write_text('CatalogReferenceSet("Validator,NearRange,AreaArray[0].Radius",0,"10");')
    ctx.update(source_context_id="two",fingerprints={str(path):hashlib.sha256(path.read_bytes()).hexdigest()})
    assert query("14")["script_evidence"]["references"][0]["object_id"] == "NearRange"
    assert calls == ["12","14","14"]


def test_computed_reference_and_link_destination():
    code = ('CatalogReferenceSet("Validator," + id + ",Radius", 0, "10");'
            'CatalogLinkReplace(1, c_gameCatalogValidator, "Old", "Near" + "Range");')
    rows = list(galaxy(code,TARGETS))
    assert rows[0]["catalog"] == "Validator" and rows[0]["status"]=="dynamic"
    assert rows[1]["object_id"] == "NearRange"
