"""Cache hit, invalidation and recovery at the SC2Graph read-only boundary."""
from collections import OrderedDict
from hashlib import sha256
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest
from sc2_mcp import graph_reuse as reuse, trigger_pipeline as pipeline
import sc2_official as official


def test_xml_reuse_across_memory_reset_and_corruption(tmp_path, monkeypatch):
    memory = OrderedDict()
    monkeypatch.setattr(official, '_xml_summaries', memory)
    calls = []
    parse = official.validation_tree
    def observed(raw, name):
        calls.append(name)
        return parse(raw, name)
    monkeypatch.setattr(official, 'validation_tree', observed)

    def read(raw, name='data.xml'):
        memory.clear()
        with reuse.official_summaries(tmp_path):
            return official._verified_tree(raw, name, sha256(raw).hexdigest())

    data = b'<Catalog><Unit/></Catalog>'
    assert read(data).get('_entry_count') == read(data).get('_entry_count') == '1'
    assert calls == ['data.xml']
    assert read(data, 'a.triggerlib').tag == 'Catalog'
    assert read(b'<Catalog/>').get('_entry_count') == '0'
    assert len(calls) == 3
    path = tmp_path / 'sc2graph' / 'official-xml.cache'
    path.write_bytes(b'torn')
    assert read(data).get('_entry_count') == '1'
    assert len(calls) == 4
    before = path.read_bytes()
    with pytest.raises(ET.ParseError):
        read(b'<Catalog>')
    assert path.read_bytes() == before and official.graph_summaries.get() is None


def test_parallel_verification_rejects_modified_bytes(tmp_path):
    raw = b'<Catalog/>'
    entries = {}
    for i in range(20):
        name = f'mods/test{i}.sc2mod/base.sc2data/gamedata/unitdata.xml'
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        entries[name] = {'sha256': sha256(raw).hexdigest(), 'size': len(raw), 'casc_path': name}
    with reuse.official_summaries(tmp_path):
        assert [r[0] for r in official._verified_files(tmp_path, entries)] == list(entries)
        path.write_bytes(b'<Changed/>')
        with pytest.raises(ValueError, match='damaged'):
            list(official._verified_files(tmp_path, entries))


def test_native_reuse_checks_providers_registration_and_declared_names(tmp_path, monkeypatch):
    source = tmp_path / 'NativeLib.triggerlib'
    source.write_bytes(b'original')
    service = SimpleNamespace(state=tmp_path, record=lambda _: ({}, tmp_path))
    calls = []
    graph = {'order': ['Core', 'Other']}
    def target(*args, **kwargs):
        calls.append('probe' if kwargs.get('_native_inputs_only') else 'full')
        return SimpleNamespace(graph=graph, native_inputs=[source], context_fingerprint='current',
                               inputs={source.as_posix(): sha256(source.read_bytes()).hexdigest()},
                               problems=[])
    def supplement(target, files, *, missing):
        return ('native void UnitAbilityAdd(unit p0);\n', [1]) if 'UnitAbilityAdd' in missing else ('', [])
    monkeypatch.setattr(pipeline, 'target_for', target)
    monkeypatch.setattr(pipeline, 'native_supplement', supplement)
    def query(text=''):
        return reuse.native_declarations(service, 'p', tmp_path, {'project': text})
    assert query() == query('void A() {}') != ''
    assert calls == ['full', 'probe']
    source.write_bytes(b'changed!')
    query()
    assert calls[-2:] == ['probe', 'full']
    graph['order'].reverse()
    query()
    assert calls[-2:] == ['probe', 'full']
    assert query('native void UnitAbilityAdd(unit p0);') == ''
    assert calls[-1] == 'full'
    (tmp_path / 'sc2graph' / 'native-p.cache').write_bytes(b'torn')
    assert query() and calls[-1] == 'full'
