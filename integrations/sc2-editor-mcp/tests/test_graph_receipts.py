import hashlib
import os
from pathlib import Path
import sys
from contextlib import nullcontext
from unittest.mock import patch

import pytest

from sc2_mcp.graph_capture import actor_markers, pair_markers, field_receipts, marker_sequences
from sc2_mcp import graph_store, casc
from sc2_mcp.errors import SC2Error


def test_field_receipts_require_completed_bank_and_controls():
    bank = b'''<Bank><Section name="Run">
    <Key name="State"><Value string="done"/></Key>
    <Key name="Control"><Value int="1"/></Key>
    <Key name="Main"><Value int="1"/></Key>
    <Key name="Type"><Value string="Fenrir"/></Key></Section></Bank>'''
    name = 'SG71012345678abcdef'
    line = 'USER 8 0.500 0.500 [   9    1] CActorUnit[Fenrir] SG22abcdef_'
    log = line + 'Control\n' + line + 'R5'
    rows = field_receipts(bank, log, name, {5:'Fenrir', 6:'Foo'})
    assert field_receipts(bank.replace(b'int="1"', b'int="0"'), log, name, {5:'Fenrir'})[5]
    assert rows[5][0]['instance'] == '9:1' and not rows[6]
    for data, text in [(bank.replace(b'done', b'started'), log),
                       (bank, log.replace('abcdef', '999999')),
                       (bank, log + '\n' + line + 'Negative')]:
        with pytest.raises(ValueError):
            field_receipts(data, text, name, {5:'Fenrir'})
    with pytest.raises(ValueError, match='actor'):
        field_receipts(bank, log, name, {5:'Foo'})


def test_lifecycle_requires_order_frame_and_instance():
    def tap(marker, frame=1, instance='1:2'):
        return dict(marker=marker, frame=frame, instance=instance, actor='Tentacle', kind='CActorModel')
    markers = ['Ready','Stop','End']
    events = [tap(m) for m in markers]
    assert marker_sequences(events + [tap('End')], markers) == [events]
    assert not marker_sequences([tap('Ready'), tap('Stop',2), tap('End')], markers)
    assert not marker_sequences([tap('Ready'), tap('Stop',instance='1:3'), tap('End')], markers)
    assert not marker_sequences([tap('Ready'), tap('End'), tap('Stop')], markers)


def test_markers_reject_wrong_source_or_probe():
    line='USER 8 0.500 0.500 [   9    1] CActorUnit[Fenrir] SG27abcdef_Control'
    log='\n'.join([line,line.replace('USER','WARN'),line.replace('abcdef','fedcba'),line+' bad'])
    assert actor_markers(log,'SG27abcdef_')==[
        dict(frame=8,time=.5,instance='9:1',kind='CActorUnit',actor='Fenrir',marker='Control')]
    assert actor_markers(line.replace('9    1','18    e'),'SG27abcdef_')[0]['instance']=='18:e'
    with pytest.raises(ValueError):
        actor_markers(log,'.*')


def test_shared_destroy_and_signal_receipts():
    def event(key,frame=4,instance='2:1'):
        return dict(marker=key,frame=frame,instance=instance,kind='CActorModel',actor='Test')
    rows=pair_markers([event('A'),event('B'),event('Dead'),event('C'),
                       event('Signal',instance='2:2'),event('Signal',5),event('Signal')],
                      {'A':'Dead','B':'Dead','C':'Signal'})
    assert rows[0]['outcome'] is rows[1]['outcome'] is None
    assert rows[0]['shared_outcome']==rows[1]['shared_outcome']==event('Dead')
    assert rows[2]['outcome']==event('Signal')


def test_error_two_read_fallback(tmp_path,monkeypatch):
    def extract(install,names,destination):
        assert install==tmp_path
        destination.mkdir()
        for name in names:
            (destination/name).write_bytes(b'data')
        return {'files':[dict(path=k,sha256=hashlib.sha256(b'data').hexdigest()) for k in names]}
    monkeypatch.setattr(casc,'extract_casc',extract)
    with patch.object(graph_store,'CascProcess',side_effect=ValueError('CascOpenStorage (ansi) failed: 2; ')):
        with graph_store.native_reader(tmp_path) as reader:
            reader.prefetch(['one','two'])
            assert reader.read('one')==reader.read('two')==b'data'
            with pytest.raises(SC2Error,match='enumeration'):
                reader.asset_batches()


@pytest.mark.skipif(os.name != 'nt', reason='Windows native worker')
def test_local_view_after_open_failure(tmp_path):
    (tmp_path / '.build.info').write_bytes(b'test')
    sentinel = nullcontext()
    def spawn(*args, _command):
        if _command[-1] == 'ansi':
            raise ValueError('CascOpenStorage (ansi) failed: 2')
        assert _command[0] == sys.executable
        assert Path(_command[-1]).is_dir()
        return sentinel
    with patch.object(graph_store, 'CascProcess', side_effect=spawn) as factory:
        with graph_store.native_reader(tmp_path) as reader:
            assert reader is sentinel
            folder = Path(factory.call_args.kwargs['_command'][-1])
        assert not folder.exists()


def test_no_fallback_for_other_failures(tmp_path):
    with patch.object(graph_store,'CascProcess',side_effect=ValueError('CascOpenStorage (ansi) failed: 20')):
        with pytest.raises(SC2Error,match='failed: 20'):
            with graph_store.native_reader(tmp_path):
                pytest.fail('unexpected reader')
