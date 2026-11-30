from pathlib import Path
from types import SimpleNamespace

import pytest

from sc2_mcp import archives, trigger_package, trigger_pipeline, ui_preflight
from sc2_mcp.errors import SC2Error
from sc2_mcp.offline_test import run_test
from sc2_mcp.source_context import _context_id, PARSER_VERSION, RULES_VERSION
from sc2_mcp.storage import digest


ICON = "Assets/Textures/Green.dds"
LAYOUT = "UI/Layout/Passive.SC2Layout"
BUTTON = "PassiveList"


def put(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


@pytest.fixture
def scenario(tmp_path):
    source = tmp_path / "Fixture.SC2Map"
    dependency = tmp_path / "Visuals.SC2Mod"
    dependency.mkdir()
    put(source, "Base.SC2Data/GameData/ButtonData.xml",
        f'<Catalog><CButton id="{BUTTON}"><Icon value="{ICON}"/></CButton></Catalog>'.encode())
    node = {"path": str(dependency), "source_kind": "component", "materialized_root": str(dependency)}
    context = {"root": str(source), "complete": True, "locale": "enUS",
               "parser_version": PARSER_VERSION, "rules_version": RULES_VERSION,
               "dependency_report": {"complete": True, "load_order": [str(dependency), str(source)],
                                     "nodes": [node]}}
    context["source_context_id"] = _context_id(context)
    requirements = ui_preflight.validate_requirements({"buttons": {BUTTON: ICON}, "layouts": [LAYOUT]})
    return source, dependency, context, requirements


def pack(tmp_path, source):
    archive = tmp_path / "FixtureOut.SC2Map"
    archives.export_archive(source, archive)
    return {"archive": str(archive), "archive_sha256": digest(archive.read_bytes())}


def test_button_survives_but_missing_icon_and_layout_stop_before_launch(tmp_path, monkeypatch, scenario):
    source, dependency, context, requirements = scenario
    package = pack(tmp_path, source)
    # Files left beside the source after packaging cannot satisfy the check.
    put(source, ICON, b'green')
    put(source, LAYOUT, b'<Desc/>')
    monkeypatch.setattr(trigger_pipeline, "generate", lambda *a, **k: {"build_id": "test"})
    monkeypatch.setattr(trigger_package, "package_build", lambda *a, **k: package)
    service = SimpleNamespace(record=lambda _: ({}, source), prepare_dependencies=lambda *a, **k: context,
                              validate=lambda _: {"static": "passed"})
    with pytest.raises(SC2Error) as failure:
        run_test(service, "test", "unused", "s2", 5, 120, 120, None, requirements)
    assert failure.value.code == "offline_ui_resources_failed"
    assert failure.value.details["phase"] == "ui_preflight"
    report = failure.value.details["report"]
    assert report["buttons"][0]["status"] == "matched"
    assert {(row["path"], row["status"]) for row in report["resources"]} == {(ICON, "missing"), (LAYOUT, "missing")}


@pytest.mark.parametrize("override", [False, True])
def test_uses_active_dependency_and_prefers_packaged_override(tmp_path, scenario, override):
    source, dependency, context, requirements = scenario
    put(dependency, "Base.SC2Assets/" + ICON.lower(), b'dependency icon')
    put(source, "Base.SC2Data/" + LAYOUT, b'<Desc/>')
    if override:
        put(source, ICON, b'packaged icon')
    package = pack(tmp_path, source)
    report = ui_preflight.check_package(package, context, requirements)
    assert report["verdict"] == "passed"
    resources = {row["path"]: row for row in report["resources"]}
    icon = resources[ICON]
    assert icon["component"] == (package["archive"] if override else str(dependency))
    assert icon["sha256"] == digest(b'packaged icon' if override else b'dependency icon')
    assert resources[LAYOUT]["member"] == "Base.SC2Data/" + LAYOUT
    assert report["buttons"][0]["source"]["component"] == package["archive"]


def test_reports_icon_mismatch_and_incomplete_dependency_graph(tmp_path, scenario):
    source, _, context, requirements = scenario
    package = pack(tmp_path, source)
    requirements["buttons"][BUTTON] = "Assets/Textures/Other.dds"
    with pytest.raises(SC2Error) as mismatch:
        ui_preflight.check_package(package, context, requirements)
    button = mismatch.value.details["report"]["buttons"][0]
    assert (button["status"], button["actual_icon"]) == ("icon_mismatch", ICON)
    context["complete"] = False
    with pytest.raises(SC2Error) as unresolved:
        ui_preflight.check_package(package, context, requirements)
    assert unresolved.value.code == "offline_ui_dependency_unresolved"


@pytest.mark.parametrize("requirements", [{"layouts": ["../unsafe.SC2Layout"]}, {"buttons": ["Bad"]}])
def test_invalid_ui_requirements_are_rejected(requirements):
    with pytest.raises(SC2Error):
        ui_preflight.validate_requirements(requirements)
