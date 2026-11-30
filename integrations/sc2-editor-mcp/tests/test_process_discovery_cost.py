"""Unrelated processes must not incur SC2 detail probes or delay exclusion."""
import time

import psutil
import pytest

from sc2_mcp import editor
from sc2_mcp.agent_bridge import sc2_activity as gate


class Process:
    def __init__(self, pid, name, gone=False):
        self.pid, self.gone = pid, gone
        self.data = {"pid": pid, "name": name, "exe": "SC2Editor_x64.exe",
                     "cmdline": ["SC2Editor_x64.exe"], "create_time": time.time(),
                     "status": "running", "num_threads": 2}
        self.detail_reads = 0

    def as_dict(self, attrs):
        if set(attrs) - {"name"}:
            self.detail_reads += 1
            if self.data["name"] == "unrelated.exe":
                raise AssertionError("Unrelated process details may block indefinitely")
            if self.gone:
                raise psutil.NoSuchProcess(self.pid)
        return {key: self.data[key] for key in attrs}


@pytest.mark.parametrize("discovery", ["editor", "gate"])
@pytest.mark.parametrize("gone", [False, True])
def test_details_only_for_matching_processes(monkeypatch, discovery, gone):
    unrelated = Process(1, "unrelated.exe")
    matching = Process(2, "SC2Editor_x64.exe", gone=gone)

    def iterate(attrs):
        for process in (unrelated, matching):
            process.info = process.as_dict(attrs)
            yield process

    monkeypatch.setattr(psutil, "process_iter", iterate)
    monkeypatch.setattr(editor, "_OWNED", {})
    monkeypatch.setattr(editor, "_ISSUED_TESTS", [])
    result = editor.processes() if discovery == "editor" else gate.running_editors()
    assert unrelated.detail_reads == 0
    assert bool(result) is (not gone)
    if not gone:
        assert result[0]["pid"] == 2 if discovery == "editor" else "PID 2" in result[0]


@pytest.mark.parametrize("discovery", ["editor", "gate"])
def test_process_name_change_does_not_admit_unrelated_process(monkeypatch, discovery):
    process = Process(2, "SC2Editor_x64.exe")

    def details(attrs):
        return {key: "unrelated.exe" if key == "name" else process.data[key] for key in attrs}

    process.info = {"name": "SC2Editor_x64.exe"}
    process.as_dict = details
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter([process]))
    monkeypatch.setattr(editor, "_OWNED", {})
    monkeypatch.setattr(editor, "_ISSUED_TESTS", [])
    assert (editor.processes() if discovery == "editor" else gate.running_editors()) == []
