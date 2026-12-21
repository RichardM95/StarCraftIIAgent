"""Coverage is diagnostic only: failures must never become runnable partial builds."""
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_pipeline import gui_target as base_target


def gui_target(tmp_path):
    root, mods = base_target(tmp_path)
    (mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.galaxy').write_text(
        'include "TriggerLibs/natives"\nvoid libNtve_InitLib() {}\n')
    return root, mods


def add_trigger(root, ident, field):
    path = root / 'Triggers'
    tree = ET.parse(path)
    ET.SubElement(tree.getroot().find('Root'), 'Item', Type='Trigger', Id=ident)
    node = ET.SubElement(tree.getroot(), 'Element', Type='Trigger', Id=ident)
    ET.SubElement(node, 'Identifier').text = 'Bad' + ident
    ET.SubElement(node, field)
    tree.write(path, encoding='utf-8')


def test_coverage_collects_independent_failures_without_writing_source(tmp_path):
    from sc2_mcp.trigger_coverage import analyze
    root, mods = gui_target(tmp_path)
    add_trigger(root, '20000001', 'UnknownOne')
    add_trigger(root, '20000002', 'UnknownTwo')
    before = (root / 'Triggers').read_bytes()
    report = analyze(target_for(root, str(mods)))
    assert report['complete'] is False
    assert len(report['gaps']) == 2
    assert {g['node'][2] for g in report['gaps']} == {'20000001', '20000002'}
    assert report['counts']['generated'] == 1
    assert report['counts']['failed'] == 2
    assert 'source' not in report and 'build_id' not in report
    assert (root / 'Triggers').read_bytes() == before
    assert not (root / 'MapScript.galaxy').exists()
    with pytest.raises(SC2Error):
        Generator(target_for(root, str(mods))).generate()


def test_coverage_success_is_not_static_or_runtime_acceptance(tmp_path):
    from sc2_mcp.trigger_coverage import analyze
    root, mods = gui_target(tmp_path)
    report = analyze(target_for(root, str(mods)))
    assert report['complete'] is True
    assert report['counts']['generated'] == 1
    assert report['validation']['static'] == 'not_run'
    assert report['validation']['editor'] == 'not_run'
    assert report['validation']['runtime'] == 'not_run'
    assert report['inputs']
    assert report['definition_inventory']['documents']
    assert 'not all invocation shapes tested' in report['definition_inventory']['scope']


def test_diagnostic_categories_and_readonly_compile(tmp_path, monkeypatch):
    from sc2_mcp.trigger_coverage import analyze, classify_error
    expected = {'trigger_dependency_incomplete': 'dependency_incomplete',
                'trigger_native_signature': 'binding_evidence_missing',
                'trigger_generation_unsupported': 'generation_unsupported',
                'trigger_argument_missing': 'project_source_error',
                'sc2_compiler_unavailable': 'compile_environment_error'}
    for code, category in expected.items():
        assert classify_error({'code': code, 'message': ''}) == category
    root, mods = gui_target(tmp_path)
    source = root/'Triggers'
    source.write_text(source.read_text().replace('// test', 'int broken; broken = false;'))
    before = source.read_bytes()
    report = analyze(target_for(root, str(mods)), check_static=True)
    assert report['validation']['static'] == 'failed'
    assert report['diagnostics'][0]['category'] == 'project_source_error'
    assert report['context_fingerprint'] and report['capability_fingerprint']
    assert source.read_bytes() == before
    assert not (root/'MapScript.galaxy').exists()


def test_gap_records_source_fingerprint_and_dependency_route(tmp_path):
    from sc2_mcp.trigger_coverage import analyze
    root, mods = gui_target(tmp_path)
    add_trigger(root, '20000001', 'UnknownOne')
    report = analyze(target_for(root, str(mods)))
    gap = report['gaps'][0]
    assert gap['diagnosis_category'] == 'generation_unsupported'
    assert gap['input_fingerprint']
    assert gap['dependency_route'] == [str(root)]
    assert gap['call_path'][0]['node'] == gap['node']


def test_local_xml_error_is_not_reported_as_a_missing_dependency(tmp_path):
    from sc2_mcp.trigger_coverage import analyze
    root, mods = gui_target(tmp_path)
    (root/'Triggers').write_text('<TriggerData><broken>')
    report = analyze(target_for(root, str(mods)))
    assert report['complete'] is False
    assert report['diagnostics'][0]['category'] == 'project_source_error'


def test_dependency_failure_blocks_production_generation(tmp_path):
    root, mods = gui_target(tmp_path)
    dep = mods / 'Extra.SC2Mod'
    dep.mkdir()
    (dep / 'DocumentInfo').write_text('<DocInfo><Dependencies/></DocInfo>')
    (dep / 'Triggers').write_text('''<TriggerData><Library Id="ABCDEF01">
      <Root><Item Type="Trigger" Library="ABCDEF01" Id="20000001"/></Root>
      <Element Type="Trigger" Id="20000001"><Identifier>RequiredEvent</Identifier>
        <UnknownExecutable/></Element></Library></TriggerData>''')
    info = root / 'DocumentInfo'
    info.write_text(info.read_text().replace('</Dependencies>',
        '<Value>file:Mods/Extra.SC2Mod</Value></Dependencies>'))
    with pytest.raises(SC2Error, match='UnknownExecutable'):
        Generator(target_for(root, str(mods))).generate()


def test_shared_coverage_operation_is_read_only(tmp_path):
    from sc2_mcp.dispatch import Dispatcher
    dispatcher = Dispatcher(tmp_path / 'state')
    try:
        assert 'sc2_trigger_coverage' in dispatcher.operations
        assert dispatcher.operations['sc2_trigger_coverage'][1] is True
    finally:
        dispatcher.close()


def test_batch_cli_keeps_input_errors_separate_and_continues_to_good_target(tmp_path):
    import json
    import os
    import subprocess
    import sys
    root, mods = gui_target(tmp_path)
    before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    cli = Path(__file__).resolve().parents[3] / 'tools/sc2-trigger-coverage.py'
    result = subprocess.run([sys.executable, str(cli), '--ui-language', 'en', '--mods-dir', str(mods),
                             '--target', str(tmp_path / 'Missing.SC2Map'), '--target', str(root)],
                            capture_output=True, encoding='utf-8', env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    assert result.returncode == 1, result.stderr
    reports = json.loads(result.stdout)['targets']
    assert reports[0]['report']['input_errors']
    assert reports[1]['report']['complete'] is True
    assert {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()} == before


def test_coverage_rejects_sources_changed_during_analysis(tmp_path, monkeypatch):
    from sc2_mcp import trigger_coverage as coverage
    root, mods = gui_target(tmp_path)
    original = coverage.CoverageGenerator.generate
    def mutate(generator):
        result = original(generator)
        path = root / 'Triggers'
        path.write_text(path.read_text() + '\n')
        return result
    monkeypatch.setattr(coverage.CoverageGenerator, 'generate', mutate)
    with pytest.raises(SC2Error, match='changed'):
        coverage.analyze(target_for(root, str(mods)))


def test_clean_coverage_needs_no_state_copies(tmp_path, monkeypatch):
    from sc2_mcp import trigger_coverage as coverage
    root, mods = gui_target(tmp_path)

    def unexpected_snapshot(value):
        pytest.fail("successful declarations do not need snapshots")

    monkeypatch.setattr(coverage, "_containers", unexpected_snapshot)
    assert coverage.analyze(target_for(root, str(mods)))["complete"]


def test_coverage_replay_matches_detailed_collection(tmp_path, monkeypatch):
    from sc2_mcp import trigger_coverage as coverage
    root, mods = gui_target(tmp_path)
    add_trigger(root, '20000001', 'UnknownOne')
    add_trigger(root, '20000002', 'UnknownTwo')
    actual = coverage.analyze(target_for(root, str(mods)))
    monkeypatch.setattr(coverage.CoverageGenerator, 'optimistic',
                        property(lambda self: False, lambda self, value: None))
    assert actual == coverage.analyze(target_for(root, str(mods)))


def test_compact_check_preserves_diagnostics_and_counts(tmp_path):
    from sc2_triggers import check
    root, mods = gui_target(tmp_path)
    add_trigger(root, '20000001', 'UnknownOne')
    target = target_for(root, str(mods))
    full, compact = check(target), check(target, node_limit=0)
    assert full['nodes'] and not compact['nodes'] and not compact['resources']
    assert compact == dict(full, nodes=[], resources=[], truncated=True)
