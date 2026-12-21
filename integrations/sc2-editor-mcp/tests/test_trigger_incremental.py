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
