"""Red-capable contracts for cross-entry SC2 launch exclusion and the waitable heavy gate.

No real Editor/SC2 process is started: the gate always points at tmp_path and process
listings are substituted, so no process identity ever comes from the real session.

Baseline expectations (before any production fix):
  * The three cross-entry tests fail because ``_launch`` is reached (or the shared lock
    is ignored) instead of raising SC2Error.
  * The ``wait_for_activity`` tests target the future API
    ``gate.wait_for_activity(task, *, timeout, interval=0.05, include_editors=False)``
    which must be entered with ``with``; they fail on the missing attribute for now.
"""
import errno
import os
from pathlib import Path
import subprocess
import sys

import pytest
from sc2_mcp import editor
from sc2_mcp.errors import SC2Error
from sc2_mcp.agent_bridge import sc2_activity as gate


@pytest.fixture
def local_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "activity_dir", lambda: tmp_path)
    monkeypatch.setattr(gate, "running_games", lambda: [])
    # Older gate builds lack this; adding it must not become an import/attribute error.
    monkeypatch.setattr(gate, "running_editors", lambda: [], raising=False)
    return tmp_path


def _minimal_plan(mode):
    """Complete plan covering every boundary ``_launch`` and the gate handoff may read."""
    return {"mode": mode, "argv": ["fixture.exe", "-fixture"], "cwd": ".",
            "map": str(Path("fixture.sc2map").resolve()),
            "selected_client": str(Path("fixture.exe").resolve()),
            "build": {}, "map_load_verified": False, "runtime_verified": False}


def _forbid_launch(monkeypatch, mode="editor"):
    calls = []

    def launch(plan):
        calls.append(plan)
        raise AssertionError("_launch must not be reached while SC2 is busy")

    monkeypatch.setattr(editor, "_launch", launch)
    monkeypatch.setattr(editor, "build_launch_command", lambda *a, **k: _minimal_plan(mode))
    return calls


def test_open_editor_refuses_while_game_running(local_gate, monkeypatch):
    monkeypatch.setattr(gate, "running_games", lambda: ["SC2_x64.exe (PID 4242)"])
    calls = _forbid_launch(monkeypatch, "editor")
    with pytest.raises(SC2Error):
        editor.open_editor(Path("fixture.sc2map"), Path("fixture-install"))
    assert calls == []


def test_launch_test_refuses_while_editor_running(local_gate, monkeypatch):
    monkeypatch.setattr(gate, "running_editors",
                        lambda: ["SC2Editor_x64.exe (PID 4343)"], raising=False)
    calls = _forbid_launch(monkeypatch, "test")
    with pytest.raises(SC2Error):
        editor.launch_test(Path("fixture.sc2map"), Path("fixture-install"))
    assert calls == []


def test_open_editor_blocked_by_shared_gate_lock(local_gate, monkeypatch):
    """A real Python child holds heavy.lock (no SC2); release is pipe-synchronized."""
    code = """
import sys
from pathlib import Path
import sc2_activity as g
g.activity_dir=lambda:Path(sys.argv[1])
g.running_games=lambda:[]
g.running_editors=lambda:[]
with g.heavy_activity("fixture holder"):
 print("holding",flush=True)
 sys.stdin.read()
"""
    env = {**os.environ, "PYTHONPATH": str(Path(gate.__file__).parent)}
    child = subprocess.Popen([sys.executable, "-c", code, str(local_gate)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert child.stdout.readline().strip() == "holding"
        calls = _forbid_launch(monkeypatch, "editor")
        with pytest.raises(SC2Error):
            editor.open_editor(Path("fixture.sc2map"), Path("fixture-install"))
        assert calls == []
    finally:
        child.kill()
        child.communicate()
    # Holder gone: the same shared gate must be obtainable again.
    with gate.heavy_activity("after holder exit"):
        pass


def test_non_contention_lock_error_propagates_without_retry(local_gate, monkeypatch):
    problem = OSError(errno.EIO, "lock device I/O failure")
    attempts = []

    def fail(*args):
        attempts.append(args)
        raise problem

    if os.name == "nt":
        import msvcrt
        monkeypatch.setattr(msvcrt, "locking", fail)
    else:
        import fcntl
        monkeypatch.setattr(fcntl, "flock", fail)
    with pytest.raises(OSError) as error:
        with gate.process_lock(local_gate / "heavy.lock", timeout=1):
            pytest.fail("failed lock cannot run the protected body")
    assert error.value is problem
    assert len(attempts) == 1


# --- future waitable gate API -------------------------------------------------------

def _wait():
    wait = getattr(gate, "wait_for_activity", None)
    assert callable(wait), ("gate.wait_for_activity(task, *, timeout, interval=0.05, "
                            "include_editors=False) is required")
    return wait


def _scripted_probe(monkeypatch, busies):
    """Occupy the real heavy_activity for the first N probes, then free; count probes."""
    state = {"left": busies, "probes": 0}
    real = gate.heavy_activity

    def probe(task, **_kwargs):
        state["probes"] += 1
        if state["left"] > 0:
            state["left"] -= 1
            raise gate.ActivityBusy(f"{task}: scripted busy")
        return real(task)

    monkeypatch.setattr(gate, "heavy_activity", probe)
    return state


def _fake_clock(monkeypatch):
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds

    monkeypatch.setattr(gate.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(gate.time, "sleep", sleep)
    return clock


def test_wait_for_activity_enters_once_after_busy(local_gate, monkeypatch):
    state = _scripted_probe(monkeypatch, busies=2)
    _fake_clock(monkeypatch)
    seen = []
    with _wait()("queued launch", timeout=5.0, interval=0.05):
        seen.append("body")
    assert seen == ["body"]
    assert state["probes"] >= 3


def test_wait_for_activity_timeout_never_runs_body(local_gate, monkeypatch):
    _fake_clock(monkeypatch)
    monkeypatch.setattr(gate, "running_games", lambda: ["SC2_x64.exe (PID 4242)"])
    seen = []
    with pytest.raises(gate.ActivityBusy):
        with _wait()("queued launch", timeout=0.2, interval=0.05):
            seen.append("body")
    assert seen == []


def test_wait_for_activity_body_activity_busy_is_not_retried(local_gate, monkeypatch):
    state = _scripted_probe(monkeypatch, busies=0)
    _fake_clock(monkeypatch)
    with pytest.raises(gate.ActivityBusy, match="body"):
        with _wait()("queued launch", timeout=5.0, interval=0.05):
            raise gate.ActivityBusy("body itself busy")
    assert state["probes"] == 1


def test_wait_for_activity_include_editors_waits_without_closing(local_gate, monkeypatch):
    probes = {"n": 0}

    def editors():
        probes["n"] += 1
        return ["SC2Editor_x64.exe (PID 4343)"] if probes["n"] <= 2 else []

    monkeypatch.setattr(gate, "running_editors", editors, raising=False)
    _fake_clock(monkeypatch)
    seen = []
    with _wait()("queued launch", timeout=5.0, interval=0.05, include_editors=True):
        seen.append("body")
    assert seen == ["body"]
    assert probes["n"] >= 3


@pytest.mark.parametrize("timeout,interval", [(-1, 0.05), (float("nan"), 0.05), (float("inf"), 0.05),
                                              (1, 0), (1, float("nan")), (1, float("inf"))])
def test_wait_for_activity_rejects_unbounded_waits(local_gate, monkeypatch, timeout, interval):
    probes = _scripted_probe(monkeypatch, busies=0)
    _fake_clock(monkeypatch)
    seen = []
    with pytest.raises(ValueError):
        with _wait()("queued launch", timeout=timeout, interval=interval):
            seen.append("body")
    assert seen == [] and probes["probes"] == 0
