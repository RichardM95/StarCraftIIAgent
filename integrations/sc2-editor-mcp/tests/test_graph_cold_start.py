"""Cold graph construction must preserve every source hash and native binding."""
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from sc2_mcp import graph_symbols, progress, script, source_context, trigger_pipeline
from sc2_mcp.errors import SC2Error
from sc2_triggers import _NativeHeader


def test_batched_hashes_preserve_order_and_cancellation(tmp_path):
    expected = {}
    for i in reversed(range(73)):
        path = tmp_path / f'{i:03}.txt'
        payload = bytes([i]) * (1 + i * 101)
        path.write_bytes(payload)
        expected[path.name] = sha256(payload).hexdigest()
    actual = source_context._inventory(tmp_path)
    assert actual == expected
    assert list(actual) == sorted(expected)
    cancel = Event()
    cancel.set()
    token = progress.current.set(cancel)
    try:
        with pytest.raises(SC2Error) as exc:
            source_context._inventory(tmp_path)
        assert exc.value.code == 'cancelled'
    finally:
        progress.current.reset(token)


def test_native_headers_validate_entire_document():
    def parse(xml):
        return ET.fromstring(xml, parser=ET.XMLParser(target=_NativeHeader()))
    assert parse('<Root><Library Id="Ntve"/></Root>')
    assert parse('<Root><Standard Id="N&#116;ve"/></Root>')
    assert not parse('<Root><Library Id="Abcd"><Parameter Library="Ntve"/></Library></Root>')
    with pytest.raises(ET.ParseError):
        parse('<Root><Library Id="Abcd"/></Bad>')


def test_native_resolution_retries_other_libraries(monkeypatch, tmp_path):
    root = tmp_path / 'Test.SC2Map'
    root.mkdir()
    (root / 'MapScript.galaxy').write_text('void A() {}')
    libs = root / 'TriggerLibs'
    libs.mkdir()
    (libs / 'Natives.galaxy').write_text('')
    attempts = []
    def target(*args, **kwargs):
        attempts.append(kwargs.get('_native_only', False))
        return attempts[-1]
    def supplement(restricted, files, *, missing):
        if restricted:
            raise ValueError('missing external preset')
        return '', []
    monkeypatch.setattr(trigger_pipeline, 'target_for', target)
    monkeypatch.setattr(trigger_pipeline, 'native_supplement', supplement)
    monkeypatch.setattr(graph_symbols, 'runtime_location', lambda _: tmp_path / 'runtime')
    service = SimpleNamespace(record=lambda _: ({}, root), state=tmp_path / 'state')
    result = graph_symbols.query_symbols(service, 'p', root, dict(roots=[], source_context_id='x'),
                                         'A', False, 5, 0, 1, None, None)
    assert attempts == [True, False]
    assert result['items'][0]['name'] == 'A'


def test_lexical_skip_keeps_offsets_and_diagnostics():
    text = 'a / b; /* comment\n */ call("//"); // "x"\nlast /* unclosed'
    masked, errors = script._strip_comments_strings(text)
    assert len(text) == len(masked)
    assert masked.split() == ['a', '/', 'b;', 'call(', ');', 'last']
    assert masked.index('last') == text.index('last')
    assert [(e['code'], e['line']) for e in errors] == [('SCRIPT_UNTERMINATED_COMMENT', 3)]
