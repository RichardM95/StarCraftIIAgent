from threading import Event

from sc2_mcp import graph
from sc2_mcp.dispatch import Dispatcher
from sc2_mcp.gameplay_probe import bank_assertions


def test_warmup_and_isolated_probe(tmp_path, monkeypatch):
    root = tmp_path / "example.SC2Map"
    data = root / "Base.SC2Data/GameData"
    data.mkdir(parents=True)
    (root / "DocumentInfo").write_text("<DocInfo><Dependencies/></DocInfo>")
    (data / "AbilData.xml").write_text("""<Catalog>
    <CAbilEffectInstant id="Blink"><AutoCastRange value="10"/><Effect value="Area"/></CAbilEffectInstant>
    <CEffectEnumArea id="Area"><AreaArray Radius="10"/></CEffectEnumArea>
    <CUpgrade id="Range"><EffectArray Reference="Abil,Blink,AutoCastRange" Operation="Multiply" Value="1.3"/></CUpgrade>
    </Catalog>""")
    client = Dispatcher(tmp_path / "state")
    started, resume = Event(), Event()
    calls = []

    def execute(service, project_id, action, **kwargs):
        calls.append(action)
        started.set()
        assert resume.wait(10)
        return {"ready": False}

    monkeypatch.setattr(graph, "execute", execute)
    try:
        key = client.call("sc2_project_open", {"path": str(root)})["result"]["project_id"]
        first = client.call("sc2_graph_prepare", {"project_id": key})["result"]
        assert started.wait(5)
        second = client.call("sc2_graph_prepare", {"project_id": key})["result"]
        assert first["job_id"] == second["job_id"]
        resume.set()
        result = client.call("sc2_graph_mechanism", dict(
            project_id=key, ability="Blink", proposed="12",
            probe_globals=dict(observed="gv_Done", matched_mask="gv_Result")))["result"]
        assert result["runtime_verified"] is False
        assert result["scenarios"][0]["predicted"] == ["15.6", "12"]
        probe = result["probe_plan"][0]["gameplay_probe"]
        assert bank_assertions(probe)[1]["expected"] == 15
    finally:
        resume.set()
        client.close()
    assert calls == ["status", "build", "symbols"]
