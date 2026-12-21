"""SC2Compiler may reuse proofs, never project or GUI acceptance decisions."""
import hashlib
import shutil
import sys
from collections import OrderedDict

import pytest

from sc2_mcp import sc2_compiler_adapter as adapter, sc2_compiler_cache as cache
from sc2_mcp.agent_bridge import root


@pytest.fixture
def unit(tmp_path, monkeypatch):
    shutil.copytree(root / adapter.CORE, tmp_path / adapter.CORE)
    monkeypatch.setenv("SC2_COMPILER_CACHE", "memory")
    monkeypatch.setattr(cache, "_memory", OrderedDict())
    calls = []
    original = adapter.subprocess.run

    def run(argv, **kwargs):
        calls.append(argv[-1])
        return original(argv, **kwargs)

    monkeypatch.setattr(adapter.subprocess, "run", run)
    request = {"entry": "m.galaxy", "files": {
        "m.galaxy": 'include "Dep"\nint f(){return value();}',
        "dep.galaxy": "int value(){return 1;}",
        "unused.galaxy": "int spare;",
    }}
    return tmp_path, request, calls


def test_incremental_rechecks_content_and_returns_independent_reports(unit, monkeypatch):
    workspace, request, calls = unit
    expected = adapter.analyze(workspace, request)
    assert expected["compile_verified"] and expected["verified"]
    hit = adapter.analyze(workspace, request)
    hit["diagnostics"].append({"gui": "stale"})
    hit["loaded"].clear()
    request["files"]["unused.galaxy"] = "this is unrelated"
    assert adapter.analyze(workspace, request) == expected
    assert calls == ["check"]
    request["files"]["dep.galaxy"] = "int value(){return 2;}"
    changed = adapter.analyze(workspace, request)
    assert changed["loaded"] != expected["loaded"]
    monkeypatch.setenv("SC2_COMPILER_CACHE", "off")
    assert adapter.analyze(workspace, request) == changed
    assert calls == ["check"] * 3
    assert not (workspace / ".runtime").exists()


def test_binding_and_context_invalidation(unit):
    workspace, request, calls = unit
    hashes = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in request["files"].items()}
    doc = request["document"] = dict(context="one", hashes=hashes, libraries={}, editor_sha256=None)
    expected = adapter.analyze(workspace, request)
    assert adapter.analyze(workspace, request) == expected and len(calls) == 1
    for key, value in [("libraries", {"dep.galaxy": "other"}), ("context", "two"),
                       ("editor_sha256", "other"), ("hashes", dict(hashes, **{"dep.galaxy": "bad"}))]:
        doc[key] = value
        adapter.analyze(workspace, request)
    assert len(calls) == 5


def test_new_namespace_flags_and_failures_do_not_reuse(unit):
    workspace, request, calls = unit
    adapter.analyze(workspace, request)
    assert adapter.analyze(workspace, dict(request, symbols=True))["rows"]
    request["files"]["DEP.galaxy"] = ""
    assert adapter.analyze(workspace, request)["status"] == "unavailable"
    del request["files"]["DEP.galaxy"]
    del request["files"]["dep.galaxy"]
    for _ in range(2):
        assert not adapter.analyze(workspace, request)["compile_verified"]
    assert len(calls) == 5


def test_core_damage_blocks_a_warm_hit(unit):
    workspace, request, calls = unit
    assert adapter.analyze(workspace, request)["ok"]
    (workspace / adapter.CORE / adapter.PACKAGE / "bindings.sha256").write_bytes(b"changed")
    assert adapter.analyze(workspace, request)["status"] == "unavailable"
    assert len(calls) == 2


def test_memory_bound_and_invalid_receipts(unit, monkeypatch):
    workspace, request, calls = unit
    monkeypatch.setattr(cache, "_SLOTS", 2)
    expected = adapter.analyze(workspace, request)
    key = next(iter(cache._memory))
    cache._memory[key] = cache._memory[key].replace(b'"ok":true', b'"ok":false')
    assert adapter.analyze(workspace, request) == expected and len(calls) == 2
    incomplete = adapter.analyze(workspace, dict(request, explicit_natives=True))
    assert incomplete["gaps"] and len(cache._memory) == 1
    adapter.analyze(workspace, dict(request, symbols=True))
    adapter.analyze(workspace, dict(request, entry="dep.galaxy"))
    assert len(cache._memory) == 2 and key not in cache._memory


@pytest.mark.skipif(sys.platform != "win32", reason="Windows protected storage")
def test_persistent_hit_and_corruption_fallback(unit, monkeypatch):
    workspace, request, calls = unit
    monkeypatch.setenv("SC2_COMPILER_CACHE", "disk")
    expected = adapter.analyze(workspace, request)
    cache._memory.clear()
    path, = (workspace / ".runtime/sc2-compiler-cache").glob("*.bin")
    assert adapter.analyze(workspace, request) == expected and len(calls) == 1
    path.write_bytes(b"bad cache entry")
    cache._memory.clear()
    assert adapter.analyze(workspace, request) == expected and len(calls) == 2


def test_streaming_include_scan_matches_full_symbol_pass(unit):
    workspace, request, _ = unit
    request["files"]["m.galaxy"] = (
        '// include "missing"\r\ninclude "DEP"\r\n'
        'string label = "include";\nint f(){return value();}')
    basic = adapter.analyze(workspace, request)
    full = adapter.analyze(workspace, dict(request, symbols=True))
    assert basic["verified"] and set(basic["loaded"]) == {"m.galaxy", "dep.galaxy"}
    assert full.pop("rows")
    basic.pop("rows")
    assert basic == full
