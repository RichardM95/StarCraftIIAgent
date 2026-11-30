from pathlib import Path

import pytest

from sc2_mcp import editor
from sc2_mcp.agent_bridge import sc2_activity as gate
from sc2_mcp.errors import SC2Error


def fixture(tmp_path):
    root = tmp_path / "StarCraft II"
    root.mkdir()
    key = "a" * 32
    (root / ".build.info").write_text(f"Branch|Active|Build Key|CDN Key|Version|Product\ncn|1|{key}|{'b'*32}|5.0.17.98370|\n")
    config = root / "SC2Data" / "config" / "aa" / "aa" / key
    config.parent.mkdir(parents=True)
    config.write_text("build-uid = s2c\n")
    for name in ("Support64/SC2Editor_x64.exe", "Support64/SC2Switcher_x64.exe", "Versions/Base98370/SC2_x64.exe"):
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"not executed")
    map_path = tmp_path / "地图 with spaces.SC2Map"
    map_path.mkdir()
    (map_path / "DocumentInfo").write_text("<DocInfo/>")
    (map_path / "ComponentList.SC2Components").write_text("<?xml version=\"1.0\"?><Components/>")
    return root, map_path


def test_editor_argv_is_structured_and_preserves_spaces(tmp_path):
    root, map_path = fixture(tmp_path)
    plan = editor.build_launch_command(map_path, root)
    descriptor = map_path / "ComponentList.SC2Components"
    assert plan["argv"] == [str(root / "Support64/SC2Editor_x64.exe"), "-loadfile", str(descriptor), "-product", "SC2", "-uid", "s2_cn"]
    assert plan["map"] == str(map_path)
    assert plan["map_load_verified"] is False


def test_editor_mod_directory_uses_component_list(tmp_path):
    root, _ = fixture(tmp_path)
    mod = tmp_path / "Mod 目录.SC2Mod"
    mod.mkdir()
    (mod / "DocumentInfo").write_text("<DocInfo/>")
    (mod / "ComponentList.SC2Components").write_text("<?xml version=\"1.0\"?><Components/>")
    plan = editor.build_launch_command(mod, root)
    assert plan["argv"][2] == str(mod / "ComponentList.SC2Components")
    assert plan["map"] == str(mod)


def test_editor_components_directory_without_descriptor_rejected(tmp_path):
    root, _ = fixture(tmp_path)
    mod = tmp_path / "未知.SC2Mod"
    mod.mkdir()
    (mod / "DocumentInfo").write_text("<DocInfo/>")
    with pytest.raises(SC2Error) as err:
        editor.build_launch_command(mod, root)
    assert err.value.code == "COMPONENTS_DESCRIPTOR_MISSING"


def test_editor_file_archive_target_unchanged(tmp_path):
    map_path = tmp_path / "打包.SC2Map"
    map_path.write_bytes(b"not a real archive")
    root, _ = fixture(tmp_path)
    plan = editor.build_launch_command(map_path, root)
    assert plan["argv"][2] == str(map_path)
    assert plan["map"] == str(map_path)


def test_test_launch_matches_product_build(tmp_path):
    root, map_path = fixture(tmp_path)
    plan = editor.build_launch_command(map_path, root, "test")
    assert plan["argv"][1:3] == ["-run", str(map_path)]
    assert plan["argv"][plan["argv"].index("-displaymode")+1] == "0"
    assert plan["selected_client"].endswith("Base98370\\SC2_x64.exe") or plan["selected_client"].endswith("Base98370/SC2_x64.exe")
    (root / "Versions/Base98370/SC2_x64.exe").unlink()
    with pytest.raises(SC2Error) as err:
        editor.build_launch_command(map_path, root, "test")
    assert err.value.code == "CLIENT_BUILD_MISSING"


def test_region_diagnose_confirms_cn_build_without_launching(tmp_path, monkeypatch):
    root, map_path = fixture(tmp_path)
    (map_path / "zhCN.SC2Data").mkdir()
    monkeypatch.setattr(editor, "_registry_editor_commands", lambda: {"available": True, "entries": [
        {"class": "SC2.Map", "key": "SC2.Map\\shell\\open\\command", "command": "x",
         "executable": str(root / "Support64/SC2Editor_x64.exe"), "status": "present"}
    ]})
    monkeypatch.setattr(editor, "_region_log_evidence", lambda: [])

    result = editor.diagnose_editor_region(root, product="s2_cn", branch="cn", map_path=map_path)

    assert result["schema"] == "editor-region-diagnostics/1"
    assert result["selected_build"]["product"] == "s2_cn"
    assert result["selected_build"]["branch"] == "cn"
    assert result["verdict"] == "no_static_region_conflict_found"
    assert result["editor"]["exists"] is True
    assert result["map"]["locale_component"]["exists"] is True
    assert result["launch_performed"] is False


def test_region_diagnose_reports_product_branch_conflict(tmp_path, monkeypatch):
    root, _ = fixture(tmp_path)
    monkeypatch.setattr(editor, "_registry_editor_commands", lambda: {"available": False, "reason": "test", "entries": []})
    monkeypatch.setattr(editor, "_region_log_evidence", lambda: [])

    result = editor.diagnose_editor_region(root, product="s2", branch="cn")

    codes = {item["code"] for item in result["checks"] if item["status"] == "fail"}
    assert result["verdict"] == "blocked"
    assert "BUILD_SELECTION" in codes
    assert "REGION_PRODUCT_MISMATCH" in codes
    assert any("product" in item for item in result["recommendations"])


def test_region_diagnose_reports_registry_and_locale_warnings(tmp_path, monkeypatch):
    root, map_path = fixture(tmp_path)
    monkeypatch.setattr(editor, "_registry_editor_commands", lambda: {"available": True, "entries": [
        {"class": "SC2.Map", "key": "SC2.Map\\shell\\open\\command", "command": "old",
         "executable": str(tmp_path / "old/SC2Editor_x64.exe"), "status": "present"}
    ]})
    monkeypatch.setattr(editor, "_region_log_evidence", lambda: [])

    result = editor.diagnose_editor_region(root, product="s2_cn", branch="cn", map_path=map_path)

    codes = {item["code"] for item in result["checks"] if item["status"] == "warning"}
    assert "REGISTRY_OPEN_COMMAND_PATH" in codes
    assert "MAP_LOCALE_COMPONENT" in codes
    assert result["verdict"] == "needs_review"


def test_does_not_reuse_existing_editor(tmp_path, monkeypatch):
    root, map_path = fixture(tmp_path)
    monkeypatch.setattr(editor, "_windows", lambda: None)
    monkeypatch.setattr(editor, "processes", lambda *a: [{"name": "SC2Editor_x64.exe", "pid": 22}])
    monkeypatch.setattr(gate, "activity_dir", lambda: tmp_path / "activity")
    monkeypatch.setattr(gate, "running_games", lambda: [])
    monkeypatch.setattr(gate, "running_editors", lambda: ["SC2Editor_x64.exe (PID 22)"])
    def no_launch(*a, **kw):
        pytest.fail("Existing editor must not receive a map open operation")
    monkeypatch.setattr(editor.subprocess, "Popen", no_launch)
    with pytest.raises(SC2Error) as err:
        editor.open_editor(map_path, root)
    assert err.value.code == "heavy_activity_busy"
    assert "PID 22" in str(err.value)


@pytest.mark.parametrize("mode,other", [("editor", "SC2_x64.exe"), ("test", "SC2Editor_x64.exe")])
def test_private_launch_rejects_other_heavy_process(tmp_path, monkeypatch, mode, other):
    monkeypatch.setattr(editor, "_windows", lambda: None)
    monkeypatch.setattr(editor, "processes", lambda *a: [{"name": other, "pid": 33}])
    def no_launch(*a, **kw):
        pytest.fail("Cross-type process must not be reused or launched")
    monkeypatch.setattr(editor.subprocess, "Popen", no_launch)
    plan = {"mode": mode, "argv": ["x"], "cwd": str(tmp_path), "map": str(tmp_path / "m.SC2Map"), "selected_client": "x"}
    with pytest.raises(SC2Error) as err:
        editor._launch(plan)
    assert err.value.code == "APPLICATION_ALREADY_RUNNING"


@pytest.mark.parametrize("entry", ["editor", "test"])
def test_public_entry_gate_rejects_switcher(tmp_path, monkeypatch, entry):
    root, map_path = fixture(tmp_path)
    monkeypatch.setattr(editor, "_windows", lambda: None)
    monkeypatch.setattr(editor, "_launch", lambda *a, **kw: pytest.fail("Switcher handoff must be gated"))
    monkeypatch.setattr(editor, "_owned_process", lambda _: False)
    monkeypatch.setattr(gate, "activity_dir", lambda: tmp_path / "activity")
    monkeypatch.setattr(gate, "running_games", lambda: ["SC2Switcher_x64.exe (PID 77)"])
    monkeypatch.setattr(gate, "running_editors", lambda: [])
    with pytest.raises(SC2Error) as err:
        (editor.open_editor if entry == "editor" else editor.launch_test)(map_path, root)
    assert err.value.code == "heavy_activity_busy"


def test_credentials_redacted_from_diagnostics():
    assert editor._redacted_args(["-uid", "s2_cn", "-accessToken=secret", "-password", "hidden", "-run", "a.SC2Map"]) == ["-uid", "s2_cn", "-accessToken=<redacted>", "-password", "<redacted>", "-run", "a.SC2Map"]


def test_log_read_restricted_and_bounded(tmp_path, monkeypatch):
    docs = tmp_path / "Documents"
    logs = docs / "EditorLogs"
    logs.mkdir(parents=True)
    monkeypatch.setattr(editor, "documents_root", lambda: docs)
    log = logs / "Alerts.txt"
    log.write_text("A" * 30 + "\ntoken=secret\n")
    result = editor.read_log(log, 20)
    assert "secret" not in result["tail"]
    assert result["truncated"]
    assert result["runtime_passed"] is None
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    with pytest.raises(SC2Error):
        editor.read_log(outside)


def test_capture_rejects_nonowned_process_before_creating_file(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "_windows", lambda: None)
    monkeypatch.setattr(editor, "_owned_process", lambda _: False)
    output = tmp_path / "screen.png"
    with pytest.raises(SC2Error) as err:
        editor.capture_window(1, output)
    assert err.value.code == "PROCESS_NOT_OWNED"
    assert not output.exists()


def test_visible_capture_never_touches_unowned_window(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "_windows", lambda: None)
    monkeypatch.setattr(editor, "_owned_process", lambda _: False)
    output = tmp_path / "visible.png"
    with pytest.raises(SC2Error) as err:
        editor.capture_visible_window(1, output)
    assert err.value.code == "PROCESS_NOT_OWNED"
    assert not output.exists()
