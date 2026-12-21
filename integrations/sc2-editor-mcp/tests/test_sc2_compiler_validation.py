"""Promotion and recovery must never bypass ordinary static validation."""
from copy import deepcopy

import pytest

from sc2_mcp import sc2_compiler_validation as validation
from sc2_mcp.offline_test import finalize_runtime_result


def baseline():
    return dict(status=validation.PASSED, complete=True, files=["main.galaxy"],
                inputs={"main.galaxy": "sha"}, diagnostics=[],
                static_context={"entry": "main.galaxy", "declarations": []})


def test_native_promotion_scope():
    assert not validation.enforced_for(None)
    assert not validation.enforced_for({"editor_sha256": "different"})
    rules = validation.enforced_for({"editor_sha256": validation.CALIBRATED_EDITOR})
    assert rules == {"jump", "capacity"}
    partial = dict(report(), catalog_bound=False)
    assert validation.decide(baseline(), partial, [], rules)["status"] == validation.RESTRICTED


@pytest.mark.parametrize("offset", [8382322, 8382323, 8388607, 8388608])
def test_capacity_follows_measured_layout_without_library_correction(offset):
    candidate = report()
    overflow = offset >= 1 << 23
    candidate.update(compile_verified=not overflow, verified=not overflow, ok=not overflow,
                     bytecode={"last_instruction_offset": offset, "bytes": offset + 1, "limit_bytes": 1 << 23})
    if overflow:
        candidate["stages"]["bytecode_size"] = "failed"
        candidate["diagnostics"] = [dict(severity="error", code="e_scriptTooLarge",
                                         file="main.galaxy", line=1, column=1)]
    result = validation.decide(baseline(), candidate, [], validation.ENFORCED)
    assert result["status"] == ("failed" if overflow else validation.PASSED)
    assert result["validation"]["blocking"] == (["capacity"] if overflow else [])
    assert result["diagnostics"] == candidate["diagnostics"]


@pytest.mark.parametrize("discovery", [(0, 1, 2), (2, 0, 1), (1, 2, 0)])
def test_script_precedence_uses_order_not_discovery(tmp_path, discovery):
    from types import SimpleNamespace
    from pathlib import Path
    from sc2_mcp.trigger_pipeline import controlled_files
    roots = [tmp_path / (name + ".SC2Mod") for name in ("Core", "Liberty", "Swarm")]
    root = tmp_path / "Test.SC2Map"
    root.mkdir()
    for i, component in enumerate(roots):
        lib = component / "Base.SC2Data/TriggerLibs"
        lib.mkdir(parents=True)
        (lib / "Melee.galaxy").write_text(str(i))
        if i == 0:
            (lib / "Base.galaxy").write_text("base")
    graph = {"nodes": {str(roots[i]): {"path": str(roots[i])} for i in discovery},
             "loading_order": {"status": "confirmed", "components": [
                 str(p).casefold() for p in [*roots, root]]}}
    target = SimpleNamespace(path=root, graph=graph)
    key = "triggerlibs/melee.galaxy"
    files, sources = controlled_files(target)
    assert files == {key: "2", "triggerlibs/base.galaxy": "base"}
    assert sources[key]["sha256"] == validation.hashlib.sha256(b"2").hexdigest()
    assert roots[2] in Path(sources[key]["path"]).parents
    graph["loading_order"]["components"][1:3] = reversed(graph["loading_order"]["components"][1:3])
    assert controlled_files(target)[0][key] == "1"
    (root / "TriggerLibs").mkdir()
    (root / "TriggerLibs/Melee.galaxy").write_text("local")
    assert controlled_files(target, skip_generated=True)[0][key] == "local"


def test_only_local_mod_generated_libraries_are_project_inputs(tmp_path):
    from sc2_mcp.trigger_pipeline import compiler_libraries
    mod = tmp_path / "Rogue.SC2Mod"
    graph = {"nodes": {"m": {"path": str(mod), "origin": "local"}}}
    files = {k: {"path": str(mod / "Base.SC2Data" / k)} for k in (
        "liba431ef10.galaxy", "liba431ef10_h.galaxy", "triggerlibs/nativelib.galaxy",
        "libother.galaxy")}
    files["lib11111111.galaxy"] = {"path": str(tmp_path / "lib11111111.galaxy")}
    assert set(compiler_libraries(tmp_path / "Probe.SC2Map", files, graph)) == {
        "triggerlibs/nativelib.galaxy", "libother.galaxy", "lib11111111.galaxy"}
    graph["nodes"]["m"]["origin"] = "casc"
    assert compiler_libraries(mod, files, graph) == files


def test_local_map_inputs_do_not_mask_dependency_overrides(tmp_path):
    from sc2_mcp.trigger_pipeline import compiler_libraries
    root = tmp_path/"Map.SC2Map"
    files = {k: {"path":str(root / k)} for k in (
        "mapscript.galaxy", "scripts/x.galaxy", "ai01234567.galaxy", "triggerlibs/natives.galaxy")}
    files["scripts/foreign.galaxy"] = {"path":str(tmp_path/"dep.SC2Mod/scripts/foreign.galaxy")}
    assert set(compiler_libraries(root, files)) == {"triggerlibs/natives.galaxy", "scripts/foreign.galaxy"}


def report():
    return dict(loaded={"main.galaxy": "sha"}, verified=True, ok=True, dependencies_complete=True,
                catalog_bound=True, stages={s: "passed" for s, _ in validation.RULES.values()},
                diagnostics=[], coverage={name: True for name in
                ("input_integrity", "link_analysis", "referenced_functions_defined",
                 "jump_offset_bounds", "bytecode_size_limit_8mb")})


@pytest.mark.parametrize("rule", validation.RULES)
def test_observe_enforce_and_revert(rule):
    candidate = report()
    candidate["verified"] = False
    candidate["ok"] = False
    candidate["stages"][validation.RULES[rule][0]] = "failed"
    candidate["diagnostics"] = [dict(file="main.galaxy", line=2, severity="error",
                                      code=validation.RULES[rule][1])]
    mapping = [{"start": 2, "end": 4, "node": ["FunctionDef", "01"]}]
    for promoted in (False, True, False):
        result = validation.decide(baseline(), deepcopy(candidate), mapping, {rule} if promoted else set())
        assert result["validation"]["rules"][rule] == "failed"
        assert result["status"] == ("failed" if promoted else validation.PASSED)
        assert not result["validation"]["restricted"]
        if promoted:
            assert result["diagnostics"][0]["gui"] == mapping[0]
        else:
            assert not result["diagnostics"]


@pytest.mark.parametrize("fault", ["missing", "different_hash", "extra", "partial", "deps", "detached"])
def test_incomplete_never_overrides_original_failure(fault):
    candidate = report()
    if fault == "missing":
        candidate = {"status": "unavailable"}
    elif fault == "different_hash":
        candidate["loaded"]["main.galaxy"] = "stale"
    elif fault == "extra":
        candidate["loaded"]["extra.galaxy"] = "old"
    elif fault == "partial":
        candidate["stages"]["bytecode_size"] = "partial"
    elif fault == "detached":
        candidate["catalog_bound"] = False
    else:
        candidate["dependencies_complete"] = False
    result = validation.decide(baseline(), candidate, [], {"capacity"})
    assert result["status"] == validation.RESTRICTED
    assert result["validation"]["missing"] == ["capacity"]
    assert not result["complete"]
    failed = dict(baseline(), status="failed")
    result = validation.decide(failed, candidate, [], {"capacity"})
    assert result["status"] == "failed"
    assert not result["validation"]["restricted"]


def test_actual_package_entry_and_no_implicit_repair(monkeypatch):
    files = {"main.galaxy": "int x;", "agent_native_supplement.galaxy": "native void F();"}
    seen = []
    def analyze(runtime, request, *, recover):
        assert request == {"files": {"main.galaxy": "int x;"}, "entry": "main.galaxy"}
        seen.append(recover)
        result = report()
        result.update(status="frontend_ok", loaded={"main.galaxy": validation.hashlib.sha256(b"int x;").hexdigest()})
        return result

    monkeypatch.setattr(validation.compiler, "analyze", analyze)
    monkeypatch.setattr(validation, "enforced_for", lambda document: {"link"})
    for kwargs in ({}, {"recover": True}):
        result = validation.check_files(files, "main.galaxy", declarations=["agent_native_supplement.galaxy"], **kwargs)
        assert result["status"] == validation.PASSED
    assert seen == [False, True]


@pytest.mark.parametrize("state", ["finished", "recovered_finished"])
def test_restricted_runtime_cannot_be_promoted(state):
    manifest = dict(state=state, logs_collected=True, galaxy_validation={"restricted": True})
    result = dict(verdict="complete", logs={"errors": []}, bank="observed",
                  evidence_status="bound_runtime", freshness_validation=True)
    for _ in range(2):
        finalize_runtime_result(manifest, result)
        assert result["verdict"] == "partial"
        assert not result["packaged_runtime_passed"]
        assert result["bank"] == "observed"


def test_cli_and_mcp_use_one_decision_for_the_same_entry(tmp_path):
    import asyncio
    import json
    import subprocess
    import sys
    from sc2_mcp.server import create_server

    root = tmp_path / "Input.SC2Map"
    root.mkdir()
    (root / "DocumentInfo").write_text("<DocInfo><Dependencies/></DocInfo>")
    (root / "Triggers").write_text("<TriggerData/>")
    (root / "Main.galaxy").write_text("int F(){return 1;}")
    state = tmp_path / "state"
    server = create_server(state)

    async def call(name, args):
        response = await server.call_tool(name, args)
        blocks = response[0] if isinstance(response, tuple) else response
        return json.loads(next(b.text for b in blocks if hasattr(b, "text")))["result"]

    async def compare():
        project = await call("sc2_project_open", {"path": str(root)})
        mods = tmp_path / "Mods"
        mods.mkdir()
        args = {"project_id": project["project_id"], "entry": "Main.galaxy", "mods_dir": str(mods)}
        mcp = await call("sc2_galaxy_check", args)
        cli = subprocess.run([sys.executable, "-X", "utf8", "-m", "sc2_mcp.local_cli",
                              "--ui-language", "zh-CN", "--state", str(state), "call",
                              "sc2_galaxy_check", "--arguments", json.dumps(args)],
                             capture_output=True, encoding="utf-8", timeout=60)
        assert cli.returncode == 0, (cli.stdout, cli.stderr)
        assert json.loads(cli.stdout)["result"] == mcp
        assert mcp["status"] == validation.PASSED
        assert set(mcp["validation"]["rules"]) == set(validation.RULES)

    try:
        asyncio.run(compare())
    finally:
        server.sc2_dispatcher.close()
