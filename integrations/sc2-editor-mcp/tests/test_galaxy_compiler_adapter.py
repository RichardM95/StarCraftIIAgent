from types import SimpleNamespace
import subprocess
import sys

import pytest

from sc2_mcp import galaxy_compiler_adapter as adapter
from sc2_mcp.agent_bridge import root

runtime = root / ".runtime"
core = runtime / adapter.NAME
installed = pytest.mark.skipif(not core.is_dir(), reason="optional pinned Galaxy compiler not installed")


@pytest.mark.parametrize("failure", ["timeout", "broken", "wrong-version"])
def test_bounded_local_recovery(monkeypatch, tmp_path, failure):
    calls = []
    def run(args, **kwargs):
        calls.append(args[-1])
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, 1)
        data = b"{" if failure == "broken" else b'{"revision":"bad"}'
        return SimpleNamespace(returncode=0, stdout=data)
    monkeypatch.setattr(adapter.subprocess, "run", run)
    assert adapter.analyze(tmp_path, {}, recover=True)["status"] == "unavailable"
    assert calls == ["check", "restore"]


def test_invalid_archive_never_installed(tmp_path):
    archive = tmp_path / "compiler.zip"
    archive.write_bytes(b"not a pinned archive")
    with pytest.raises(ValueError, match="digest"):
        adapter.unpack(archive, tmp_path / "core")
    assert not (tmp_path / "core").exists()


@installed
def test_dead_code_uses_statement_locations_and_keeps_editor_prediction():
    source = """void live(bool b) { int i; if (b) { return; } i = 0; }
void loop(bool b) {
    int i;
    while (b) { break; // return; }
        i = 1;
    }
    while (b) { continue; i = 2; }
    i = 3;
}
void dead(bool b) {
    int i;
    if (b) { return; } else { return; }

    // } return;
    i = 4;
}
"""
    report = adapter.analyze(runtime, dict(entry='m.galaxy', files={
        'm.galaxy': 'include "dep"\nvoid tail() { int j; return; j = 0; }',
        'dep.galaxy': source.replace('\n', '\r\n')}))
    assert report['ok']
    loop, dead, tail = report['diagnostics']
    assert loop['severity'] == 'info' and loop['editor_reported'] is False
    assert (loop['file'], loop['line'], loop['column']) == ('dep.galaxy', 5, 9)
    assert [p['line'] for p in loop['additional_locations']] == [7]
    assert (dead['function'], dead['line'], dead['column']) == ('dead', 15, 5)
    assert dead['compiler_location']['line'] == 16
    assert tail['severity'] == 'warning' and tail['editor_reported'] is True
    assert (tail['file'], tail['line'], tail['column']) == ('m.galaxy', 2, 30)


@installed
def test_pinned_compiler_include_link_and_unrelated_script():
    request = dict(entry="main.galaxy", files={
        "main.galaxy": 'include "Utils"\nint G(){return F();}',
        "utils.galaxy": "int F(){return 1;}",
        "mapscript.galaxy": "invalid unrelated file!",
    })
    result = adapter.analyze(runtime, request)
    assert result["compile_verified"], result
    assert list(result["loaded"]) == ["main.galaxy", "utils.galaxy"]
    request["files"]["utils.galaxy"] = "int F();"
    result = adapter.analyze(runtime, request)
    assert result["diagnostics"][0]["code"] == "e_undefFunction"
    del request["files"]["utils.galaxy"]
    result = adapter.analyze(runtime, request)
    assert not result["dependencies_complete"]
    assert not result["compile_verified"]


@installed
def test_editor_binding_requires_real_catalog_evidence():
    from sc2_mcp.galaxy_validation import check_files
    files = {"main.galaxy": 'include "dep"\nint a;', "dep.galaxy": "int b;"}
    result = check_files(files, "main.galaxy", context=("test", {}, {"dep.galaxy": {"sha256": "unknown"}}))
    assert result["validation"]["comparable"]
    assert not result["validation"]["compiler"]["catalog_bound"]


@installed
def test_migration_preserves_cycle_rejection_and_graph_binding():
    from sc2_mcp.galaxy_validation import check_files
    cycle = {"a.galaxy": 'include "b"', "b.galaxy": 'include "a"'}
    result = check_files(cycle, "a.galaxy")
    assert result["status"] == "failed"
    assert any(d.get("code") == "include_cycle" for d in result["diagnostics"])
    symbols = check_files({"a.galaxy": "int A(){return 1;} int B(){return A();}"},
                          "a.galaxy", symbols=True)
    assert any(s["name"] == "A" and s["role"] == "call" and s["bound"] for s in symbols["symbols"])


@installed
def test_catalog_binding_ignores_only_unreachable_companions(monkeypatch, tmp_path):
    import hashlib
    from sc2_mcp import galaxy_compiler_adapter as compiler
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.syspath_prepend(str(core))
    seen = []
    def bind(document, archive):
        seen.append(set(document["libraries"]))
    monkeypatch.setattr(compiler.BoundLibraries, "bind", staticmethod(bind))
    for use_ai in (False, True):
        files = {"main.galaxy": 'include "lib"\n' + ('include "AI"\n' if use_ai else ''),
                 "ai.galaxy": "int companion;\n", "lib.galaxy": "int x;\n"}
        hashes = {k: hashlib.sha256(v.encode()).hexdigest() for k,v in files.items()}
        doc = dict(context="fixture", hashes=hashes, libraries={"lib.galaxy":"known","ai.galaxy":"unknown"})
        compiler.compile_request(core, dict(files=files, entry="main.galaxy", document=doc), tmp_path)
    assert seen == [{"lib.galaxy"}, {"lib.galaxy", "ai.galaxy"}]


@installed
@pytest.mark.parametrize("offset,condition,tail", [
    (32767, "if (flag)", "g=g;g=-g;g=-g;"),
    (32768, "if (flag)", "g=-g;g=-g;g=-g;"),
    (-32768, "while (true)", "g=-g;g=-g;g=g+g;"),
    (-32769, "while (true)", "g=g;g=g;g=g;g=g;"),
])
def test_signed_branch_real_source(offset, condition, tail):
    code = "int g; void Probe(bool flag) {" + condition + "{" + "g=g+1;"*2728 + tail + "}}"
    result = adapter.analyze(runtime, {"entry": "x.galaxy", "files": {"x.galaxy": code}})
    if -32768 <= offset <= 32767:
        assert result["compile_verified"]
    else:
        assert result["diagnostics"][0]["code"] == "e_jumpOutOfBounds"
        assert f"offset {offset:+d} bytes" in result["diagnostics"][0]["detail"]


@installed
def test_pinned_boundary_models(monkeypatch):
    adapter.verify(core)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.syspath_prepend(str(core))
    from galaxy_script_compiler import bytecode, jump_bounds
    token = SimpleNamespace(file="input", line=1, col=1, text="if")
    for offset in (-32769, -32768, 32767, 32768):
        assert bool(jump_bounds._patch(token, offset).overflow) == (offset in {-32769, 32768})
    opcode = next(op for op, width in bytecode.WIDTH.items() if width > 1)
    for offset in (8388607, 8388608, 8388609):
        image = bytecode.ImageSize(global_bytes=offset + bytecode.WIDTH[opcode], last_opcode=opcode)
        assert image.exceeds_limit() == (offset >= 8388608)


@installed
def test_archive_recovery_when_core_missing(tmp_path):
    import shutil
    archive = runtime / (adapter.NAME + ".zip")
    if not archive.is_file():
        pytest.skip("no local recovery archive")
    shutil.copyfile(archive, tmp_path / archive.name)
    report = adapter.analyze(tmp_path, dict(entry="a.galaxy", files={"a.galaxy":"int a;"}), recover=True)
    assert report["compile_verified"] and len(report["recovery"]) == 1
    assert list(tmp_path.iterdir()) == [tmp_path / archive.name]
