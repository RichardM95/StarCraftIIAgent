"""Full-file hashing and compact symbol transport equivalence."""
from contextlib import closing
import hashlib
import sqlite3

import pytest

from sc2_mcp import graph_symbols as graph, source_context
from sc2_mcp.galaxy_frontend import check_files


def test_hash_reused_buffer_short_tail_and_empty(tmp_path):
    path = tmp_path / 'payload'
    for data in (b'A' * (2**20 + 3), b'', b'xyz', b'B' * 2**20):
        path.write_bytes(data)
        assert source_context._hash_guarded(path) == hashlib.sha256(data).hexdigest()


def records(result, build=None):
    info = {}
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        graph._write_symbols(db, result, info, {'lib.galaxy': 'local/lib.galaxy'}, build)
        return [graph._symbol_record(r, info) for r in db.execute('select * from symbols order by rowid')]


@pytest.mark.parametrize('body', [
    'void Demo() { int x; x = 1; x += 2; Helper(); }',
    'void Demo() { UnresolvedCall(); }',
])
def test_compact_matches_object_protocol(body):
    files = {'lib.galaxy': 'int x;\nvoid Helper();\nvoid Helper() { x = 4; }',
             'mapscript.galaxy': 'include "lib"\n' + body}
    standard = check_files(files, 'mapscript.galaxy', symbols=True)
    packed = check_files(files, 'mapscript.galaxy', symbols=True, symbol_rows=True)
    assert 'symbolRowsV1' in packed
    assert standard['diagnostics'] == packed['diagnostics']
    assert records(standard) == records(packed)
    mapped = check_files(files, 'mapscript.galaxy', [dict(start=2, end=2, id='demo')],
                         symbols=True, symbol_rows=True)
    assert any(row.get('gui', {}).get('id') == 'demo' for row in records(mapped, 'build'))


def test_corrupt_manifest_rebuild_and_failed_publication(tmp_path, monkeypatch):
    runtime = tmp_path / 'runtime'
    monkeypatch.setattr(graph, 'runtime_location', lambda _: runtime)
    root = tmp_path / 'Map.SC2Map'
    root.mkdir()
    script = root / 'MapScript.galaxy'
    script.write_text('void A() {}')
    def query():
        return graph.query_symbols(None, None, root, dict(roots=[], source_context_id='ctx'),
                                   'A', False, 10, 0, 1, None, None)
    original = query()
    db = runtime / 'sc2graph' / 'symbols.sqlite'
    db.write_bytes(b'corrupt index')
    assert query() == original
    before = db.read_bytes()
    script.write_text('void A() {} void B() {}')
    def fail(*args):
        raise sqlite3.OperationalError('simulated write failure')
    monkeypatch.setattr(graph, '_write_symbols', fail)
    with pytest.raises(sqlite3.OperationalError):
        query()
    assert db.read_bytes() == before
    assert not list(db.parent.glob('*.tmp'))
