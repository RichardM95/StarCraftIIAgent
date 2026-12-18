"""Equivalence, boundary checks and fallback for SC2Graph source scans."""
import hashlib
import os
from pathlib import Path

import pytest

from sc2_mcp import graph_changes, source_context, storage
from sc2_mcp.errors import SC2Error


def test_inventory_preserves_order_and_matches_guarded_walk(tmp_path):
    for name in ('z.txt', 'A.txt', 'a/b/file', 'a/one', 'b/two', '.git/ignored'):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(name.encode())
    expected = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                for name, path in storage.map_files(tmp_path)}
    assert list(source_context._inventory(tmp_path).items()) == list(expected.items())
    assert list(dict(storage.map_files(tmp_path, inventory=True))) == list(expected)


def test_mixed_case_seed_and_nested_catalog_are_read_once(tmp_path, monkeypatch):
    root = tmp_path / 'Demo.SC2Mod'
    base = root / 'BASE.SC2Data'
    base.mkdir(parents=True)
    (root / 'documentinfo').write_text('<DocInfo/>')
    seed = base / 'Gamedata.XML'
    seed.write_text('<Includes><Catalog path="Scripts/Nested.XML"/></Includes>')
    nested = base / 'scripts' / 'nested.xml'
    nested.parent.mkdir()
    nested.write_text('<Catalog/>')
    opened = []
    original = Path.open
    def track(path, *args, **kwargs):
        if path in (seed, nested):
            opened.append(path)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', track)
    context = source_context.prepare_source_context(root, [], tmp_path / 'cache')
    assert context['complete']
    # Initial inventory and independent final validation. Nested include
    # discovery still needs one extra read, checked against the first digest.
    assert opened.count(seed) == 2
    assert opened.count(nested) == 3
    assert context['fingerprints'][str(nested)] == hashlib.sha256(b'<Catalog/>').hexdigest()


def test_modified_nested_include_is_not_accepted(tmp_path, monkeypatch):
    root = tmp_path / 'Demo.SC2Mod'
    base = root / 'Base.SC2Data'
    base.mkdir(parents=True)
    (root / 'DocumentInfo').write_text('<DocInfo/>')
    (base / 'GameData.xml').write_text('<Includes><Catalog path="nested.xml"/></Includes>')
    nested = base / 'nested.xml'
    nested.write_text('<Catalog/>')
    original = source_context._catalog_closure
    def changed(*args):
        nested.write_text('<Catalog><Changed/></Catalog>')
        return original(*args)
    monkeypatch.setattr(source_context, '_catalog_closure', changed)
    with pytest.raises(SC2Error) as error:
        source_context.prepare_source_context(root, [], tmp_path / 'cache')
    assert error.value.code == 'source_changed'


@pytest.mark.skipif(os.name != 'nt', reason='Windows shared handle')
def test_seed_hashes_use_same_handle_and_failure_rechecks_all(tmp_path, monkeypatch):
    import msvcrt
    root = tmp_path / 'Example.SC2Mod'
    root.mkdir()
    (root / 'DocumentInfo').write_text('<DocInfo/>')
    (root / 'a.txt').write_bytes(b'abcdef')
    context = source_context.prepare_source_context(root, [], tmp_path / 'cache')
    if not graph_changes._ntfs(context):
        pytest.skip('requires NTFS')
    original = Path.open
    opens = []
    def track(path, *args, **kwargs):
        if path.parent == root:
            opens.append(path.name)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', track)
    graph_changes.verify(context, tmp_path, 'p', seed=True)
    assert not opens
    def unavailable(*args):
        raise OSError('no descriptor')
    monkeypatch.setattr(msvcrt, 'open_osfhandle', unavailable)
    graph_changes.verify(context, tmp_path, 'p', seed=True)
    assert sorted(opens) == ['DocumentInfo', 'a.txt']
    (root / 'a.txt').write_bytes(b'changed')
    with pytest.raises(SC2Error) as error:
        graph_changes.verify(context, tmp_path, 'p', seed=True)
    assert error.value.code == 'source_context_stale'
