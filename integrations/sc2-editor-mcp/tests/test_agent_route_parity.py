"""Check registered CLI and MCP routes against identical task inputs."""
import json
from pathlib import Path
from unittest.mock import Mock

from sc2_mcp.operations import create_operations


def test_cli_mcp_task_plan_parity(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    monkeypatch.syspath_prepend(str(root / "tools"))
    import sc2
    service = Mock()
    operation, readonly = create_operations(service)["sc2_graph_route"]
    assert readonly
    tasks = json.loads((root / "integrations/CAPABILITIES.json").read_bytes())["routes"]
    for row in tasks:
        task = row["id"]
        args = sc2.parser().parse_args(["start", "--route-only", "--task", task,
                                        "--intent", "change", "--risk", "shared"])
        result, problems = sc2.inspect(args)
        assert not problems
        expected = operation("fixture", intents=[task], intent="change", risks=["shared"])
        assert expected == result[0]["route"]
        assert expected["write_authorized"] is False
    assert service.record.call_count == len(tasks)
