import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from sc2_mcp.trigger_coverage import analyze, compact
from sc2_mcp.trigger_incremental import CoverageSession, FunctionIndex
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_coverage import gui_target


def test_function_body_change_reuses_shifted_callers_and_tracks_old_edges():
    index = FunctionIndex()
    code = 'int f() { return 1; }\nint g() { return f(); }\nvoid h() { g(); /* } */ }\n'
    assert index.update({'a': code})['scanned'] == 3
    changed = index.update({'a': code.replace('1;', '100;')})
    assert changed['scanned'] == 1 and changed['reused'] == 2
    assert changed['sample'] == ['f', 'g', 'h']
    assert index.update({'a': code[code.index('int g'):]})['sample'] == ['f', 'g', 'h']


def test_coverage_rechecks_gui_and_script_bytes(tmp_path):
    root, mods = gui_target(tmp_path)
    session = CoverageSession()

    def run():
        target = target_for(root, str(mods), _documents=session.documents)
        return analyze(target, check_static=True, session=session)

    before = run()
    assert before['complete'], before['diagnostics']
    assert run() == before
    assert session.stats['gui_generation'] == 'reused'
    assert session.stats['documents_reused'] > 0
    small = compact(before)
    assert small['validation'] == before['validation']
    assert 'used_mappings' not in small
    path = mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.galaxy'
    stamp = path.stat()
    path.write_bytes(path.read_bytes().replace(b'{}', b'{!'))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    bad = run()
    assert not bad['complete']
    assert session.stats['gui_check'] == 'reused'
    assert session.stats['gui_generation'] == 'fresh'
    assert bad == analyze(target_for(root, str(mods)), check_static=True)
    assert compact(bad)['diagnostics'] == bad['diagnostics']
    path = root / 'Triggers'
    stamp = path.stat()
    path.write_bytes(path.read_bytes().replace(b'// test', b'bad !!!'))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert not run()['complete']
    assert session.stats['gui_check'] == 'fresh'


@pytest.mark.skipif(os.name != 'nt', reason='Windows named pipes')
def test_resident_cli_lifetime_and_fallback(tmp_path):
    target, mods = gui_target(tmp_path)
    root = Path(__file__).resolve().parents[3]
    env = dict(os.environ, SC2_COMPILER_IDLE_SECONDS='3', SC2_COMPILER_SERVICE='1',
               SC2_COMPILER_TEST_SCOPE=str(tmp_path), PYTHONUTF8='1')
    env.pop('SC2_AGENT_RUNTIME_ROOT', None)

    def cli(*args):
        result = subprocess.run([sys.executable, 'tools/sc2.py', *args, '--ui-language', 'zh-CN'],
                                cwd=root, env=env, capture_output=True, timeout=45)
        assert result.returncode == 0, (result.stdout[-500:], result.stderr)
        return json.loads(result.stdout)

    args = ('coverage', '--target', str(target), '--mods-dir', str(mods),
            '--incremental', '--check-static', '--compact')
    assert not cli('compiler', '--status')['running']
    first = cli(*args)
    status = cli('compiler', '--status')
    assert status['running'] and status['calls'] == 1
    assert cli(*args) == first
    second = cli('compiler', '--status')
    assert second['pid'] == status['pid'] and second['calls'] == 2
    assert cli(*args, '--no-service') == first
    time.sleep(3.5)
    assert cli('compiler', '--status') == {'running': False}


def test_incremental_trigger_actions_rebase_evidence_and_locations(tmp_path):
    root, mods = gui_target(tmp_path)
    source = root / 'Triggers'
    xml = source.read_text().replace('</Root>', '<Item Type="Trigger" Id="20000001"/></Root>')
    xml = xml.replace('</TriggerData>', """
      <Element Type="Trigger" Id="20000001"><Identifier>End</Identifier>
        <Action Type="FunctionCall" Id="20000003"/></Element>
      <Element Type="FunctionCall" Id="20000003"><FunctionDef Type="FunctionDef" Library="Ntve" Id="00000123"/>
        <ScriptCode>// unaffected</ScriptCode></Element></TriggerData>""")
    state = CoverageSession()

    def check(text):
        source.write_text(text)
        current = target_for(root, str(mods), _documents=state.documents)
        report = analyze(current, check_static=True, session=state)
        assert report == analyze(target_for(root, str(mods)), check_static=True)
        return report

    assert check(xml)['complete']
    assert check(xml.replace('// test', '// edit\n// line'))['complete']
    assert state.stats['triggers'] == {'generated': 1, 'reused': 1}
    assert state.stats['gui_check'] == 'incremental'
    assert state.stats['references']['reused'] > 0
    assert not check(xml.replace('// test', 'bad !!!'))['complete']
    assert check(xml)['complete']
    # Registration order is observable even when the declarations are unchanged.
    reordered = xml.replace('10000001"/><Item Type="Trigger" Id="20000001"',
                            '20000001"/><Item Type="Trigger" Id="10000001"')
    assert check(reordered)['complete']
    assert state.stats['triggers']['reused'] == 0


def test_record_reuse_relocates_jumps_and_invalidates_inline_dependencies(monkeypatch):
    from sc2_mcp import sc2_compiler_adapter as adapter
    from sc2_mcp.agent_bridge import root
    worker = adapter.ResidentWorker()
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'off')

    def run(source):
        request = dict(entry='a.galaxy', files={'a.galaxy': source})
        result = worker.run(root, request)
        direct = adapter.analyze(root, request)
        direct.pop('recovery')
        result.pop('_closure_complete')
        assert result == direct
        return result

    source = ('int f(int i) { return i+1; }\n'
              'int g(int j) { return f(j); }\n'
              'int h(int k) { while (k>0) { k=k-1; } return k; }\n')
    try:
        assert run(source)['ok']
        assert worker.stats['emitted'] == 3
        assert run(source.replace('i+1', 'i*i'))['ok']
        assert worker.stats['reused'] >= 1
        assert run(source)['ok']
        assert run(source)['ok']
        assert worker.stats['emitted'] == 0 and worker.stats['reused'] == 3
        assert worker.stats['frontend']['reused_functions'] > 0
        assert worker.stats['frontend']['reused_checks'] > 0
        assert not run(source.replace('i+1', 'false'))['ok']
    finally:
        worker.close()


@pytest.mark.skipif(os.name != 'nt', reason='Windows named pipes')
def test_default_cli_and_build_share_service(tmp_path, monkeypatch):
    from sc2_compiler_service import request
    from sc2_mcp.sc2_compiler import check_files
    root, mods = gui_target(tmp_path)
    monkeypatch.delenv('SC2_AGENT_RUNTIME_ROOT', raising=False)
    monkeypatch.setenv('SC2_COMPILER_SERVICE', '1')
    monkeypatch.setenv('SC2_COMPILER_TEST_SCOPE', str(tmp_path))
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'memory')
    script = Path(__file__).resolve().parents[3] / 'tools/sc2.py'
    args = [sys.executable, str(script), 'coverage', '--target', str(root), '--mods-dir', str(mods),
            '--check-static', '--ui-language', 'zh-CN']
    try:
        full = subprocess.check_output([*args, '--no-cache'], timeout=45)
        assert request(dict(op='status')) == {'running': False}
        assert subprocess.check_output(args, timeout=45) == full
        status = request(dict(op='status'))
        assert status['calls'] == 1
        from types import SimpleNamespace
        from sc2_mcp.operations import create_operations
        service = SimpleNamespace(record=lambda project_id: ({}, root))
        coverage = create_operations(service)['sc2_trigger_coverage'][0]
        assert coverage('test', str(mods), True) == json.loads(full)['targets'][0]['report']
        files = {'a.galaxy': 'void test() {}'}
        assert check_files(files, 'a.galaxy', resident=True) == check_files(files, 'a.galaxy')
        after = request(dict(op='status'))
        assert status['pid'] == after['pid'] and after['calls'] == 3
        assert request(dict(op='stop'))['running'] is False
        assert subprocess.check_output(args, timeout=45) == full
        assert request(dict(op='status'))['calls'] == 1
    finally:
        request(dict(op='stop'))


def test_resident_releases_xml_but_revalidates_changed_edges(tmp_path):
    from sc2_mcp.trigger_coverage import resident
    target, mods = gui_target(tmp_path)
    context = dict(mods_dir=str(mods))
    session = CoverageSession()
    source = target / 'Triggers'
    xml = source.read_text()
    first = resident(target, context, session)
    assert first['complete'] and session.fragments.packed
    assert not session.documents
    assert resident(target, context, session) == first
    assert session.stats['gui_check'] == 'reused'
    source.write_text(xml.replace('// test', '// edit'))
    assert resident(target, context, session) == analyze(target_for(target, str(mods)), True)
    assert session.stats['gui_check'] == 'incremental'
    source.write_text(xml.replace('Id="10000003"/>', 'Id="99999999"/>'))
    failure = resident(target, context, session)
    assert session.stats['gui_check'] == 'fresh'
    assert not failure['complete']
    assert failure == analyze(target_for(target, str(mods)), True)
    source.write_text(xml.replace('00000123', '00000120'))
    assert resident(target, context, session) == analyze(target_for(target, str(mods)), True)
    assert session.stats['references']['validated'] >= 1
    assert session.stats['references']['reused'] >= 1


def test_function_proofs_restart_corrupt_and_change_types(tmp_path, monkeypatch):
    pytest.importorskip('win32crypt')
    import shutil
    from sc2_mcp.agent_bridge import root
    from sc2_mcp import sc2_compiler_adapter as adapter
    shutil.copytree(root / adapter.CORE, tmp_path / adapter.CORE)
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'disk')
    monkeypatch.setattr(adapter, 'worker', None)

    def run(body):
        source = 'int f(int i) { if (i>0) { return i+1; } return 0; }\nvoid g() { int i; i = f(1); }\n' + body
        request = dict(entry='t.galaxy', files={'t.galaxy': source})
        worker = adapter.worker = adapter.ResidentWorker()
        try:
            report = adapter.analyze(tmp_path, request)
        finally:
            worker.close()
            adapter.worker = None
        with monkeypatch.context() as m:
            m.setenv('SC2_COMPILER_CACHE', 'off')
            assert report == adapter.analyze(tmp_path, request)
        return worker.stats, report

    first, result = run('void h() { int i; i = 1; }')
    assert result['verified'] and first['disk_bytes'] > 0
    second, result = run('void h() { int i; i = 2; }')
    assert result['verified'] and second['disk_restored'] and second['reused'] >= 2
    assert second['frontend']['reused_checks'] > 0
    bad, result = run('void h() { int i; i = false; }')
    assert not result['ok'] and result['diagnostics']
    file, = (tmp_path / '.runtime/sc2-compiler-cache').glob('functions-*.bin')
    raw = file.read_bytes()
    file.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    cold, result = run('void h() { int i; i = 3; }')
    assert result['verified'] and not cold['disk_restored'] and cold['reused'] == 0
