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
    assert second['frontend']['reused_calls'] > 0
    assert second['syntax']['reused'] == 2
    assert second['syntax']['reused_nodes'] > 0
    bad, result = run('void h() { int i; i = false; }')
    assert not result['ok'] and result['diagnostics']
    file, = (tmp_path / '.runtime/sc2-compiler-cache').glob('functions-*.bin')
    raw = file.read_bytes()
    file.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    cold, result = run('void h() { int i; i = 3; }')
    assert result['verified'] and not cold['disk_restored'] and cold['reused'] == 0


def test_persistent_gui_index_exact_edit_invalid_and_corrupt(tmp_path, monkeypatch):
    from sc2_mcp import trigger_node_index as index
    from sc2_mcp.trigger_coverage import resident

    target, mods = gui_target(tmp_path)
    context = dict(mods_dir=str(mods))
    source = target / 'Triggers'
    original = source.read_text()
    slots = {}

    def disk(root, key, data=None, *, xml):
        assert xml
        if data is not None:
            slots[key] = data
        return slots.get(key)

    monkeypatch.setattr(index, '_disk', disk)
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'disk')

    def restart():
        session = CoverageSession()
        output = resident(target, context, session)
        with monkeypatch.context() as fresh:
            fresh.setenv('SC2_COMPILER_CACHE', 'off')
            expected = analyze(target_for(target, str(mods)), True)
        assert json.dumps(output, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
        return output['complete'], session.stats

    assert restart()[0]
    key, = slots
    initial = slots[key]
    ok, stats = restart()
    assert ok and stats['xml_index'] == 'restored'
    assert stats['functions']['scanned'] == 0
    slots[key] = initial[:-1] + bytes([initial[-1] ^ 1])
    ok, stats = restart()
    assert ok and stats['gui_check'] == 'fresh'
    source.write_text(original.replace('// test', '// edit'))
    ok, stats = restart()
    assert ok and stats['gui_check'] == 'incremental'
    assert stats['references']['changed'] == 1
    assert stats['references']['deferred']
    valid = slots[key]
    source.write_text(original.replace('Id="10000003"/>', 'Id="99999999"/>'))
    ok, stats = restart()
    assert not ok and stats['gui_check'] == 'fresh'
    source.write_text(original.replace('// test', 'bad !!!'))
    assert not restart()[0]
    assert slots[key] == valid
    source.write_text(original.replace('// test', '// edit'))
    # The file's mtime changed, so first recheck the node index.
    assert restart()[0]
    assert restart()[1]['xml_index'] == 'restored'


def test_function_tree_rebinds_identifiers_and_preserves_diagnostics(monkeypatch):
    from sc2_mcp import sc2_compiler_adapter as adapter
    from sc2_mcp.agent_bridge import root
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'off')
    worker = adapter.ResidentWorker()

    def compare(text):
        request = dict(entry='a.galaxy', files={'a.galaxy': text})
        result = worker.run(root, request)
        fresh = adapter.analyze(root, request)
        fresh.pop('recovery')
        result.pop('_closure_complete')
        assert result == fresh
        return result['ok']

    source = 'int value = 1;\nint f(int p) { return value + p; }\n'
    try:
        assert compare(source)
        assert compare('\n\n' + source.replace('= 1', '= 2'))
        assert worker.stats['syntax']['reused'] == 1
        assert not compare(source.replace('value =', 'other ='))
        assert not compare(source.replace('int value = 1', 'bool value = true'))
        assert not compare(source.replace('p;', 'p + ;'))
        assert compare(source)
        assert worker.stats['syntax']['reused'] == 1
        call = 'void take(int i) {} void use() { take(1); }'
        assert compare(call)
        assert compare('\n' + call)
        assert worker.stats['frontend']['reused_calls'] == 1
        assert not compare(call.replace('int i', 'bool i'))
        assert not compare(call.replace('int i', 'int i, int j'))
        assert compare(call)
    finally:
        worker.close()


def test_xml_index_preserves_layout_and_ignores_only_flag_indentation():
    from types import SimpleNamespace
    from xml.etree import ElementTree as ET
    from sc2_mcp.trigger_node_index import index

    key = ('', 'Trigger', 'a')
    xml = '<TriggerData><Element Type="Trigger" Id="a"><Identifier>T</Identifier>\n <InitOff/>\n <Event Id="b"/></Element></TriggerData>'

    def document(text):
        root = ET.fromstring(text)
        return SimpleNamespace(root=root, elements={key: root[0]})

    original = document(xml)
    index(original)
    prior = original._coverage_index
    neutral = set()
    assert index(document(xml.replace('<InitOff/>', '')), prior, 'file', neutral) == {('file', key)}
    assert neutral == {('file', key)}
    neutral.clear()
    assert index(document(xml.replace('"b"', '"c"')), prior, 'file', neutral) == {('file', key)}
    assert not neutral
    assert index(document(xml.replace('<TriggerData>', '<TriggerData><Root/>')), prior, 'file', neutral) is None


def test_cross_task_fragment_promotion_rebase_and_invalidation(tmp_path, monkeypatch):
    from sc2_mcp import trigger_node_index as index
    from sc2_mcp.trigger_coverage import resident
    root, mods = gui_target(tmp_path)
    context = dict(mods_dir=str(mods))
    source = root / 'Triggers'
    xml = source.read_text().replace('</Root>', '<Item Type="Trigger" Id="20000001"/></Root>')
    xml = xml.replace('</TriggerData>', """
      <Element Type="Trigger" Id="20000001"><Identifier>End</Identifier>
        <Action Type="FunctionCall" Id="20000003"/></Element>
      <Element Type="FunctionCall" Id="20000003"><FunctionDef Type="FunctionDef" Library="Ntve" Id="00000123"/>
        <ScriptCode>// unaffected</ScriptCode></Element></TriggerData>""")
    slots = {}

    def disk(workspace, key, data=None, *, xml):
        assert xml
        if data is not None:
            slots[key] = data
        return slots.get(key)

    monkeypatch.setattr(index, '_disk', disk)
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'memory')
    source.write_text(xml)
    live = CoverageSession()
    assert resident(root, context, live)['complete'] and not slots
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'disk')
    assert resident(root, context, live)['complete']
    assert live.stats['xml_index'] == 'promoted'
    resumed = CoverageSession()
    short = compact(resident(root, context, resumed, compact_output=True))
    assert resumed.stats['xml_index'] == 'restored'
    assert resumed.stats['mappings_deferred']
    assert isinstance(resumed.snapshot[4]['used_mappings'], index.DeferredMappings)
    full = resident(root, context, resumed)
    assert full['complete'] and compact(full) == short
    assert isinstance(full['used_mappings'], list)
    assert full == resident(root, context, CoverageSession())

    def compare(text, session):
        source.write_text(text)
        actual = resident(root, context, session)
        with monkeypatch.context() as m:
            m.setenv('SC2_COMPILER_CACHE', 'off')
            expected = analyze(target_for(root, str(mods)), True)
        assert json.dumps(actual, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
        return actual['complete']

    assert compare(xml.replace('// test', '// longer\n// text'), resumed)
    assert resumed.stats['disk_fragments']
    assert resumed.stats['triggers'] == {'generated': 1, 'reused': 1}
    before = slots.copy()
    assert not compare(xml.replace('// test', 'oops !!!'), CoverageSession())
    assert not compare(xml.replace('Id="10000003"/>', 'Id="99999999"/>'), CoverageSession())
    assert slots == before
    state = CoverageSession()
    assert compare(xml.replace('10000001"/><Item Type="Trigger" Id="20000001"',
                               '20000001"/><Item Type="Trigger" Id="10000001"'), state)
    assert state.stats['triggers']['reused'] == 0


def test_fragment_data_codec_fails_closed():
    from sc2_mcp.trigger_node_index import pack_fragments, unpack_fragments
    data = ({('lib', ('a', 'b')): {'state': (b'abc', frozenset({'x'})), 'reads': {1, 2}}},
            {1: ('file', 'id')}, ({'$': 'key'}, {}))
    payload = pack_fragments(data)
    assert unpack_fragments(payload) == data
    for invalid in (b'', b'wrong', payload[:-3], payload + b'extra'):
        assert unpack_fragments(invalid) == ({}, {}, None)


def test_formatted_report_preserves_bytes_and_escaping():
    from sc2_compiler_service import _formatted_json
    report = {'path': 'C:\\folder\\中文\n\t"✓"', 'items': [True, False, None, -1, 2.5, {}, []],
              'keys': [('a', 'b', 'x' * 1200)] * 120, 'large': [{'number': i} for i in range(8000)]}
    for sample in (report, {1: 'integer key'}, {'nested': [report, report]}):
        assert _formatted_json(sample) == json.dumps(sample, ensure_ascii=False, indent=2).encode()


def test_composite_type_proofs_recheck_dimensions_and_incomplete_types():
    from types import SimpleNamespace as Row
    from sc2_mcp.sc2_compiler_functions import SemanticProofs

    def shape(kind, name, inner=None, count=0):
        t = Row(kind=kind, mangled=name, inner=inner, size=4, array_len=count)
        t.strip_const = lambda: t
        return t

    base = shape('prim', '4')
    arr = shape('array', 'A', base, 2)
    ref = shape('arrayref', 'R', arr)
    unit = Row(current_func_sym=Row(defined_file='test', name='f', gtype=Row(mangled='f')))
    calls = []

    def convert(src, dst):
        calls.append(src.array_len)
        return (True, None) if src.array_len == 2 else (False, 'bad')

    proof = SemanticProofs({}, {})
    first = proof._check(unit, convert, 'check_assign_convert')
    assert first(arr, ref)[0] and first(arr, ref)[0] and proof.local_hits == 1
    next_proof = SemanticProofs(proof.current, {})
    again = next_proof._check(unit, convert, 'check_assign_convert')
    assert again(arr, ref)[0] and next_proof.composite_hits == 1
    for length in (3, None):
        arr.array_len = length
        assert not again(arr, ref)[0]
    assert calls == [2, 3, None]


def test_projection_requires_single_neutral_edit_and_preserves_order(tmp_path):
    from sc2_mcp import trigger_node_index as nodes, trigger_projection as projection
    from sc2_triggers import Document
    root, _ = gui_target(tmp_path)
    path = root / 'Triggers'
    raw = (b'<?xml version="1.0" encoding="utf-8"?>\n<TriggerData><Library Id="ABCD">'
           b'<Root/>' + b' ' * (1 << 20) +
           b'<Element Type="Trigger" Id="AAA"><InitOff/><Action Type="FunctionCall" Id="BBB"/></Element>\n'
           b'<Element Type="FunctionCall" Id="BBB"><ScriptCode>abc</ScriptCode></Element>\n'
           b'<Element Type="Param" Id="CCC"><Value>123</Value></Element></Library></TriggerData>')
    doc = Document(path, raw)
    nodes.index(doc)
    for before, after in ((b'<InitOff/>', b''), (b'abc', b'def')):
        image = projection.snapshot(doc, raw)
        read = projection.reader(doc.sha256, doc._coverage_index, image)
        raw = raw.replace(before, after)
        doc = Document(path, raw, _parsed=read)
        full = Document(path, raw)
        nodes.index(full)
        assert doc._coverage_index == full._coverage_index
        assert list(projection.features(doc)) == list(projection.features(full))
        assert list(doc.elements) == list(full.elements)
        for key, node in full.elements.items():
            assert nodes._shape(doc.elements[key]) == nodes._shape(node)
    read = projection.reader(doc.sha256, doc._coverage_index, projection.snapshot(doc, raw))
    for changed in (raw.replace(b'123', b'456'), raw.replace(b'BBB', b'ZZZ', 1),
                    raw.replace(b'def', b'xyz').replace(b'123', b'456'),
                    raw.replace(b'def', b'<![CDATA[xyz]]>')):
        assert not hasattr(Document(path, changed, _parsed=read), '_local_change')
    from xml.etree.ElementTree import ParseError
    with pytest.raises(ParseError):
        Document(path, raw.replace(b'def', b'<broken>'), _parsed=read)


def test_protected_blocks_reuse_and_corruption(tmp_path):
    pytest.importorskip('win32crypt')
    pytest.importorskip('cryptography')
    import sqlite3
    from contextlib import closing
    from sc2_mcp import sc2_compiler_cache as cache
    key = b'k' * 32
    data = cache._FRAME.join([x * 160000 for x in (b'a', b'b', b'c')])
    changed = data.replace(b'b', b'd')
    assert cache._disk(tmp_path, key, data, functions=True) == (3, 0)
    assert cache._disk(tmp_path, key, changed, functions=True) == (1, 2)
    assert cache._disk(tmp_path, key, functions=True) == changed
    path = cache._path(tmp_path, key, functions=True).with_suffix('.sqlite3')
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute('SELECT COUNT(*) FROM blocks').fetchone() == (3,)
        db.execute('UPDATE blocks SET payload=zeroblob(50) WHERE rowid=(SELECT min(rowid) FROM blocks)')
    assert cache._disk(tmp_path, key, functions=True) is None
    assert cache._disk(tmp_path, key, changed, functions=True) == (1, 2)
    assert cache._disk(tmp_path, key, functions=True) == changed


def test_lazy_function_directory_only_decodes_requested_groups():
    import base64
    from sc2_mcp.sc2_compiler_functions import FunctionCompiler

    compiler = FunctionCompiler()
    names = [('a.galaxy', f'f{i}', '4') for i in range(260)]
    compiler.proofs = {name: {('test',): 'ok'} for name in names}
    payload = compiler.export()
    restored = FunctionCompiler()
    restored.restore(payload)
    assert restored.proofs.loaded == 0
    assert restored.proofs.get(('missing',)) is None
    assert restored.proofs.get(names[129]) == compiler.proofs[names[129]]
    assert restored.proofs.get(names[130]) == compiler.proofs[names[130]]
    assert restored.proofs.loaded == 1 and len(restored.proofs.groups) == 132
    raw = base64.b64decode(payload)
    with pytest.raises(ValueError):
        restored.restore(base64.b64encode(raw[:-1]))
    restored.restore(base64.b64encode(raw[:-1] + bytes([raw[-1] ^ 1])))
    assert restored.proofs.get(names[259]) is None
    assert restored.proofs.failed == 1
    assert restored.proofs.get(names[1]) == compiler.proofs[names[1]]


def test_reference_frame_survives_neutral_edit_and_reopens_for_validation():
    from sc2_mcp import trigger_node_index as index
    data = ({}, {('doc', ('lib', 'FunctionCall', 'id')): (('doc', 'param'),)}, ())
    packed = index.pack_fragments(data)
    deferred = index.unpack_fragments(packed, defer_calls=True)
    assert deferred[1][0] == 1
    assert index._call_table(deferred[1]) == data[1]
    assert index.unpack_fragments(index.pack_fragments(deferred)) == data


def test_target_inventory_checks_every_file_and_rejects_concurrent_change(tmp_path, monkeypatch):
    import sc2_triggers as triggers
    paths = [tmp_path / str(i) for i in range(12)]
    for path in paths:
        path.write_bytes(b'first')
    before = triggers.inventory(paths)
    assert list(triggers._target_inventory(paths).items()) == list(before.items())
    stamp = paths[0].stat().st_mtime_ns
    paths[0].write_bytes(b'other')
    os.utime(paths[0], ns=(stamp, stamp))
    assert triggers._target_inventory(paths) != before
    digest = triggers.file_digest

    def changed(path):
        result = digest(path)
        if path == paths[3]:
            path.write_bytes(b'longer')
        return result

    monkeypatch.setattr(triggers, 'file_digest', changed)
    with pytest.raises(ValueError, match='changed while loading'):
        triggers._target_inventory(paths)


def test_inventory_expansion_once_and_rejects_changed_input(tmp_path, monkeypatch):
    import sc2_triggers as triggers
    root, mods = gui_target(tmp_path)
    build = triggers.build_dependency_graph
    seen = []

    def count(*args, **kwargs):
        seen.append(args[0])
        return build(*args, **kwargs)

    monkeypatch.setattr(triggers, 'build_dependency_graph', count)
    target = target_for(root, str(mods), _inventory_only=True)
    target.load_registered({})
    assert len(seen) == 1 and target.documents and not target.problems
    full = target_for(root, str(mods))
    assert target.inputs == full.inputs and list(target.providers) == list(full.providers)
    changed = target_for(root, str(mods), _inventory_only=True)
    path = root / 'Triggers'
    path.write_bytes(path.read_bytes() + b'\n')
    changed.load_registered({})
    assert 'Target inputs changed; rerun the query' in changed.problems


def test_official_summary_restart_still_checks_every_byte(tmp_path, monkeypatch):
    import hashlib
    import sc2_compiler_service as service
    import sc2_official as official
    from sc2_mcp import sc2_compiler_cache as cache
    slots = {}

    def disk(workspace, key, data=None, *, official):
        assert official
        if data is not None:
            slots[key] = data
        return slots.get(key)

    monkeypatch.setattr(cache, '_disk', disk)
    name = 'mods/core.sc2mod/base.sc2data/gamedata/unitdata.xml'
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    raw = b'<Catalog><Unit/></Catalog>'
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    files = {name: dict(sha256=digest, size=len(raw), casc_path=name)}
    first = CoverageSession()
    summaries = service._official_summaries(first, True)
    token = official.graph_summaries.set(summaries)
    try:
        official._verified_tree(raw, name, digest)
    finally:
        official.graph_summaries.reset(token)
    service._publish_summaries(first, summaries, True)
    assert service._official_summaries(CoverageSession(), False) == {}
    loaded = service._official_summaries(CoverageSession(), True)
    assert loaded == {'catalog:' + digest: ['Catalog', '1']}
    token = official.graph_summaries.set(loaded)
    try:
        assert len(list(official._verified_files(tmp_path, files))) == 1
        stamp = path.stat().st_mtime_ns
        path.write_bytes(raw.replace(b'Unit', b'Abil'))
        os.utime(path, ns=(stamp, stamp))
        with pytest.raises(ValueError):
            list(official._verified_files(tmp_path, files))
    finally:
        official.graph_summaries.reset(token)
    slots[first.official_key] = slots[first.official_key][:-1]
    assert service._official_summaries(CoverageSession(), True) == {}


def test_verified_call_vectors_check_const_and_array_extent(monkeypatch):
    from sc2_mcp import sc2_compiler_adapter as adapter
    from sc2_mcp.agent_bridge import root
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'off')
    worker = adapter.ResidentWorker()

    def compare(source):
        req = dict(entry='t.galaxy', files={'t.galaxy': source})
        live = worker.run(root, req)
        live.pop('_closure_complete')
        cold = adapter.analyze(root, req)
        cold.pop('recovery')
        assert live == cold
        return live

    try:
        scalar = 'const int v=2; void f(int i) {} void g(){f(v);}'
        array = 'typedef int[4] T; void f(arrayref<T> i) {} void g(){int[4] a; f(a);}'
        for source in scalar, array:
            assert compare(source)['verified']
            assert compare('\n' + source)['verified']
            assert worker.stats['frontend']['structured_calls'] == 1
        bad = compare(array.replace('int[4] T', 'int[3] T'))
        assert not bad['ok'] and bad['diagnostics'][0]['code'] == 'e_paramTypeMismatch'
        assert worker.stats['frontend']['structured_calls'] == 0
    finally:
        worker.close()


def test_restart_copies_only_unchanged_verified_frames(tmp_path, monkeypatch):
    pytest.importorskip('win32crypt')
    import shutil
    from sc2_mcp.agent_bridge import root
    from sc2_mcp import sc2_compiler_adapter as adapter
    shutil.copytree(root / adapter.CORE, tmp_path / adapter.CORE)
    monkeypatch.setenv('SC2_COMPILER_CACHE', 'disk')
    monkeypatch.setattr(adapter, 'worker', None)
    prefix = ''.join(f'int f{i}(int x) {{ if(x>0) {{ return x+{i}; }} return 0; }}\n'
                     for i in range(128))
    for value in (1, 2, 3):
        req = dict(entry='t.galaxy', files={'t.galaxy': prefix + f'int last() {{return {value};}}'})
        worker = adapter.worker = adapter.ResidentWorker()
        try:
            live = adapter.analyze(tmp_path, req)
        finally:
            worker.close()
            adapter.worker = None
        with monkeypatch.context() as scoped:
            scoped.setenv('SC2_COMPILER_CACHE', 'off')
            assert live == adapter.analyze(tmp_path, req)
        assert live['verified']
        if value > 1:
            assert worker.stats['frames']['copied'] >= 3
            assert worker.stats['frames']['rejected'] == 0
            assert worker.stats['syntax']['reused'] == 128


def test_preset_constants_count_only_active_exact_integer_declarations():
    from types import SimpleNamespace
    from sc2_mcp.trigger_bindings import Bindings
    target = SimpleNamespace(documents=[])
    files = {
        'a.galaxy': 'include "b"\nconst int libNtve_ge_X_A = -1;\nconst int libNtve_ge_X_B=0;\n',
        'b.galaxy': ' const int libNtve_ge_X_B = 2;\nconst int libNtve_ge_X_AA=1+2;\n',
        'unused.galaxy': 'const int libNtve_ge_X_A = 3;\n',
    }
    binding = Bindings(target, files, ['a.galaxy'])
    assert binding.preset_constants == {'libNtve_ge_X_A': 1, 'libNtve_ge_X_B': 2}
    other = Bindings(target, files, ['unused.galaxy'])
    assert other.preset_constants == {'libNtve_ge_X_A': 1}


def test_prepared_xml_sections_discarded_on_concurrent_script_edit(tmp_path, monkeypatch):
    from sc2_mcp import trigger_node_index as index
    from sc2_mcp.errors import SC2Error
    from sc2_mcp.trigger_coverage import resident
    root, mods = gui_target(tmp_path)
    script = mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.galaxy'
    writes = []
    prepared = []
    original = index.prepare

    def change(*args):
        sections = original(*args)
        assert sections
        prepared.append(True)
        stamp = script.stat()
        script.write_bytes(script.read_bytes().replace(b'{}', b'{!'))
        os.utime(script, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        return sections

    def storage(workspace, key, data=None, *, xml):
        if data is not None:
            writes.append(key)

    monkeypatch.setenv('SC2_COMPILER_CACHE', 'disk')
    monkeypatch.setattr(index, '_disk', storage)
    monkeypatch.setattr(index, 'prepare', change)
    live = CoverageSession()
    with pytest.raises(SC2Error, match='inputs changed'):
        resident(root, dict(mods_dir=str(mods)), live)
    assert prepared and not writes and not live.snapshot


def test_parallel_scripts_keep_provider_order_and_read_current_bytes(tmp_path):
    from types import SimpleNamespace
    from sc2_mcp.trigger_pipeline import controlled_files
    primary, dependency = tmp_path / 'test.SC2Map', tmp_path / 'test.SC2Mod'
    primary.mkdir()
    dependency.mkdir()
    for i in reversed(range(40)):
        (dependency / f'f{i:02}.galaxy').write_text(str(i))
    path = primary / 'f21.galaxy'
    path.write_text('aa')
    target = SimpleNamespace(path=primary, graph={'nodes': {'m': {'path': dependency}}})
    files, evidence = controlled_files(target, skip_generated=True)
    assert list(files) == list(evidence) == ['f21.galaxy', *sorted(set(files) - {'f21.galaxy'})]
    assert len(files) == 40 and files['f21.galaxy'] == 'aa'
    stamp = path.stat()
    path.write_text('bb')
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    updated, fresh = controlled_files(target, skip_generated=True)
    assert updated['f21.galaxy'] == 'bb' and fresh['f21.galaxy'] != evidence['f21.galaxy']


def test_parallel_official_checks_prioritize_engine_errors(tmp_path, monkeypatch):
    import sc2_official as official
    root = tmp_path / 'official'
    root.mkdir()
    manifest = dict(version=3, identity={}, status='complete', loading_status='confirmed', components={'a': {}},
                    engine={'version': '1'}, files={str(i): {} for i in range(16)})
    (root / official.MANIFEST).write_text(json.dumps(manifest))
    monkeypatch.setattr(official, 'identity', lambda install: {})
    seen = set()

    def engine(self, install):
        seen.add('engine')
        raise ValueError('engine rejected')

    def leaves(root, files):
        seen.add('leaves')
        raise ValueError('manifest rejected')

    monkeypatch.setattr(official.OfficialCache, '_verify_engine', engine)
    monkeypatch.setattr(official, '_verified_files', leaves)
    token = official.graph_summaries.set({})
    try:
        with pytest.raises(ValueError, match='engine rejected'):
            official.OfficialCache(root, tmp_path)
        assert seen == {'engine', 'leaves'}
        monkeypatch.setattr(official.OfficialCache, '_verify_engine', lambda self, install: {})
        with pytest.raises(ValueError, match='manifest rejected'):
            official.OfficialCache(root, tmp_path)
    finally:
        official.graph_summaries.reset(token)
