import os

import pytest

from sc2_mcp import graph, graph_symbols, source_context
from sc2_mcp.errors import SC2Error
from sc2_mcp.service import Service


def test_strict_restart_reuse_and_invalidation(tmp_path, monkeypatch):
    root = tmp_path / 'Example.SC2Map'
    root.mkdir()
    (root / 'DocumentInfo').write_text('<DocInfo/>')
    script = root / 'MapScript.galaxy'
    script.write_bytes(b'void C() {}\r\nvoid B() { C(); }\r\nvoid A() { B(); }')
    state = tmp_path / 'state'
    monkeypatch.setenv('SC2_AGENT_RUNTIME_ROOT', str(tmp_path / 'runtime'))
    service = Service(state)
    project = service.projects.open(str(root), False, 'auto', [], None)['project_id']
    calls = []
    for module, name in [(Service, 'prepare_dependencies'), (graph_symbols, 'collect'),
                         (graph_symbols, 'check_files')]:
        def count(*args, fn=getattr(module, name), label=name, **kwargs):
            calls.append(label)
            return fn(*args, **kwargs)
        monkeypatch.setattr(module, name, count)
    first = graph.execute(service, project, 'symbols', query='C')
    assert any(r['line'] == 2 and r['column'] == 12 and r['definition']['line'] == 1
               for r in first['items'] if r['role'] == 'call')
    assert calls == ['prepare_dependencies', 'collect', 'check_files']
    calls.clear()
    service = Service(state)
    trace = graph.execute(service, project, 'trace', query='C', depth=2)
    assert {r['caller'] for r in trace['items']} == {'A', 'B'}
    assert trace['index_key'] == first['index_key'] and not calls
    old = script.stat()
    script.write_bytes(script.read_bytes().replace(b'C', b'D'))
    os.utime(script, ns=(old.st_atime_ns, old.st_mtime_ns))
    with pytest.raises(SC2Error) as exc:
        graph.execute(service, project, 'trace', query='C', source_context_id=first['source_context_id'])
    assert exc.value.code == 'source_context_stale'
    changed = graph.execute(service, project, 'trace', query='C')
    assert changed['items'] == [] and changed['index_key'] != first['index_key']
    assert calls == ['prepare_dependencies', 'collect', 'check_files']


def test_inventory_rejects_hardlinks(tmp_path):
    root = tmp_path / 'Example.SC2Mod'
    root.mkdir()
    file = root / 'script.galaxy'
    file.write_text('void A() {}')
    os.link(file, tmp_path / 'alias')
    with pytest.raises(SC2Error) as exc:
        source_context._inventory(root)
    assert exc.value.code == 'hardlinked_file'
