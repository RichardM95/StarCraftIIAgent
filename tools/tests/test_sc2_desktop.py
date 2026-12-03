import sys
import contextlib
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sc2_desktop import Desktop, DesktopError, loading_ready, chat_matches

def state(ready=False,chat=False,hud=False,text=''):
    return dict(loading_ready=ready,chat_open=chat,game_hud=hud,image='evidence.png',text={'chat':text})

class Fake(Desktop):
    def __init__(self,states):
        self.states=iter(states);self.keys=[];self.clip={'type':'text','text':'original'}
    def observe(self,**kwargs):return next(self.states)
    def identity(self,**kwargs):return {}
    def focus(self):pass
    @contextlib.contextmanager
    def input_focus(self):
        yield
    def press(self,key):self.keys.append(key)
    def cli(self,*args,stdin=None):
        if args[0]=='clipboard-get':return dict(self.clip)
        if args[0]=='clipboard-set':self.clip={'type':'text','text':stdin}

def test_exact_loading_phrase():
    assert loading_ready('按 任 意 键 继 续')
    assert loading_ready('Press any key to continue')
    assert not loading_ready('任过继续')

def test_chat_text_must_match_not_merely_contain_command():
    assert chat_matches('[所有玩家]: -krg-input-test', '-krg-input-test')
    assert not chat_matches('[所有玩家]: -krg-input-test-krg-input-test', '-krg-input-test')

def test_never_press_when_game_already_started():
    d=Fake([state(hud=True)])
    assert not d.continue_loading()['space_sent']
    assert d.keys==[]

def test_recheck_prevents_late_key(monkeypatch):
    monkeypatch.setattr('sc2_desktop.time.sleep',lambda _:None)
    d=Fake([state(ready=True),state(hud=True),state(hud=True)])
    assert d.continue_loading()['state']=='already_in_game'
    assert d.keys==[]

def test_loading_sends_space_once(monkeypatch):
    monkeypatch.setattr('sc2_desktop.time.sleep',lambda _:None)
    d=Fake([state(ready=True),state(ready=True),state(ready=True),state(hud=True)])
    assert d.continue_loading()['space_sent']
    assert d.keys==['space']

def test_unverified_text_never_submits_and_restores_clipboard():
    d=Fake([state(chat=True),*[state(chat=True,text='wrong')]*3])
    with pytest.raises(DesktopError,match='not verified'):d.paste_chat('-krg-test',submit=True)
    assert 'return' not in d.keys
    assert d.clip=={'type':'text','text':'original'}

def test_verified_text_submits_once():
    d=Fake([state(chat=True),state(chat=True,text='[所有玩家]: -krg-test'),state(hud=True)])
    assert d.paste_chat('-krg-test',submit=True)['state']=='submitted'
    assert d.keys==['ctrl+a','ctrl+v','return']
    assert d.clip=={'type':'text','text':'original'}

def test_does_not_clobber_concurrent_clipboard_change():
    d=Fake([state(chat=True),state(chat=True,text='[所有玩家]: -krg-test')])
    original=d.observe
    def changed(**kwargs):
        result=original(**kwargs)
        if result['text']['chat']:d.clip={'type':'text','text':'user changed clipboard'}
        return result
    d.observe=changed
    d.paste_chat('-krg-test')
    assert d.clip['text']=='user changed clipboard'

def test_late_focus_is_read_back_without_reactivation(monkeypatch):
    monkeypatch.setattr('sc2_desktop.time.sleep',lambda _:None)
    d=Fake([]); d.allow_focus=True; d.window_id='window'; states=iter([False,False,True]); calls=[]
    d.identity=lambda **kw:{'is_focused':next(states)}
    def cli(*args,**kwargs):
        calls.append(args)
        raise DesktopError('Focus verification expired')
    d.cli=cli
    Desktop.focus(d)
    assert len(calls)==1

def test_existing_focus_does_not_activate_again():
    d=Fake([]);d.identity=lambda **kw:{'is_focused':True}
    d.cli=lambda *a,**kw:pytest.fail('Unnecessary activation')
    Desktop.focus(d)

def test_background_mode_never_takes_focus():
    d=Fake([]);d.allow_focus=False;d.identity=lambda **kw:{'is_focused':False}
    d.cli=lambda *a,**kw:pytest.fail('Background mode tried to activate window')
    with pytest.raises(DesktopError,match='foreground required'):Desktop.focus(d)

def test_file_clipboard_restoration_preserves_all_paths():
    d=Fake([]);calls=[];d.cli=lambda *a,**kw:calls.append(a)
    d.restore_clipboard({'type':'file_urls','file_urls':['file:///C:/A%20B/test.txt','file:///E:/second.txt']})
    assert calls==[('clipboard-set','--file-url','C:/A B/test.txt','--file-url','E:/second.txt')]


def focus_desktop(tmp_path):
    d=Desktop('agent-desktop', 'game', 2, 'game-instance', tmp_path, allow_focus=True)
    windows=[dict(id='editor',pid=1,process_instance='editor-instance',is_focused=True,visible=True),
             dict(id='game',pid=2,process_instance='game-instance',is_focused=False,visible=True),
             dict(id='other',pid=3,process_instance='other-instance',is_focused=False,visible=True)]
    calls=[]
    def cli(*args,**kwargs):
        calls.append(args)
        if args[0]=='list-windows':return [dict(w) for w in windows]
        if 'focus-window' in args:
            for w in windows:w['is_focused']=w['id']==args[-1]
            return {}
        pytest.fail(str(args))
    d.cli=cli
    return d,windows,calls


def test_focus_returns_on_input_error(tmp_path):
    d,windows,calls=focus_desktop(tmp_path)
    with pytest.raises(DesktopError,match='OCR failed'):
        with d.input_focus():
            assert windows[1]['is_focused']
            raise DesktopError('OCR failed')
    assert windows[0]['is_focused']
    assert len([c for c in calls if 'focus-window' in c])==2


def test_focus_return_does_not_override_user_switch(tmp_path):
    d,windows,calls=focus_desktop(tmp_path)
    with d.input_focus():
        windows[1]['is_focused']=False
        windows[2]['is_focused']=True
    assert windows[2]['is_focused']
    assert len([c for c in calls if 'focus-window' in c])==1


def test_focus_return_rejects_reused_window_identity(tmp_path):
    d,windows,calls=focus_desktop(tmp_path)
    with d.input_focus():
        windows[0]['process_instance']='replacement-instance'
    assert not windows[0]['is_focused']
    assert len([c for c in calls if 'focus-window' in c])==1


def test_input_subprocesses_share_short_deadline(tmp_path,monkeypatch):
    d,_,_=focus_desktop(tmp_path)
    now=[100.0]
    monkeypatch.setattr('sc2_desktop.time.monotonic',lambda:now[0])
    with d.input_focus():
        now[0]+=4.5
        assert 0 < d.command_timeout(25) <= .5
        now[0]+=1
        with pytest.raises(DesktopError,match='Focus time limit'):
            d.command_timeout(20)


def test_loading_verification_runs_after_returning_focus(monkeypatch):
    monkeypatch.setattr('sc2_desktop.time.sleep',lambda _:None)
    d=Fake([state(ready=True),state(ready=True),state(hud=True)])
    active=[False]; original=d.observe
    @contextlib.contextmanager
    def lease():
        active[0]=True
        try:yield
        finally:active[0]=False
    def observe(**kwargs):
        if d.keys:assert not active[0]
        return original(**kwargs)
    original_press=d.press
    def press(key):
        assert active[0]
        original_press(key)
    d.input_focus=lease;d.observe=observe
    d.press=press
    d.continue_loading()
    assert d.keys==['space']


def test_actual_cli_and_ocr_use_remaining_focus_budget(tmp_path,monkeypatch):
    import subprocess
    from types import SimpleNamespace
    d=Desktop('agent-desktop','game',2,'game-instance',tmp_path)
    d._focus_deadline=100.5
    monkeypatch.setattr('sc2_desktop.time.monotonic',lambda:100.0)
    timeouts=[]
    def run(args,**kwargs):
        timeouts.append(kwargs['timeout'])
        if args[0]=='agent-desktop':
            raise subprocess.TimeoutExpired(args,kwargs['timeout'])
        return SimpleNamespace(returncode=0,stdout='{"text":"loading"}')
    monkeypatch.setattr('sc2_desktop.subprocess.run',run)
    with pytest.raises(DesktopError,match='delivery unknown'):
        d.cli('press','space')
    assert d.ocr('test.png')=='loading'
    assert timeouts==[.5,.5]


def test_background_lease_never_activates(tmp_path):
    d,_,calls=focus_desktop(tmp_path);d.allow_focus=False
    with pytest.raises(DesktopError,match='foreground required'):
        with d.input_focus():pytest.fail('Unexpected foreground action')
    assert not any('focus-window' in c for c in calls)


def test_already_focused_game_does_not_switch_windows(tmp_path):
    d,windows,calls=focus_desktop(tmp_path)
    windows[0]['is_focused']=False;windows[1]['is_focused']=True
    with d.input_focus():pass
    assert windows[1]['is_focused']
    assert not any('focus-window' in c for c in calls)


def test_chat_submission_verifies_after_returning_focus():
    d=Fake([state(chat=True),state(chat=True,text='[所有玩家]: -krg-test'),state(hud=True)])
    active=[False];original=d.observe
    @contextlib.contextmanager
    def lease():
        active[0]=True
        try:yield
        finally:active[0]=False
    def observe(**kwargs):
        if 'return' in d.keys:assert not active[0]
        return original(**kwargs)
    d.input_focus=lease;d.observe=observe
    assert d.paste_chat('-krg-test',submit=True)['state']=='submitted'


def test_v26_windows_without_instance_bind_and_return_focus(tmp_path,monkeypatch):
    monkeypatch.setattr('sc2_desktop.process_instance',lambda pid:f'created-{pid}',raising=False)
    d,windows,calls=focus_desktop(tmp_path)
    d.instance='created-2'
    for w in windows:w.pop('process_instance')
    with d.input_focus():assert windows[1]['is_focused']
    assert windows[0]['is_focused']
    assert d.last_focus_return=='returned'


def test_v26_windows_detect_recycled_pid(tmp_path,monkeypatch):
    monkeypatch.setattr('sc2_desktop.process_instance',lambda pid:'new-process',raising=False)
    d,windows,calls=focus_desktop(tmp_path)
    for w in windows:w.pop('process_instance')
    with pytest.raises(DesktopError,match='identity changed'):
        d.identity()
    assert not any('focus-window' in c for c in calls)


def test_game_keys_request_physical_delivery_only_after_focus_check():
    d=Fake([]);d.window_id='game';calls=[]
    d.identity=lambda **kw:calls.append(('identity',kw))
    d.cli=lambda *args,**kw:calls.append(args)
    Desktop.press(d,'space')
    assert calls==[('identity',{'focused':True}),('--headed','press','space','--window-id','game')]


def test_focus_loss_prevents_physical_delivery():
    d=Fake([]);d.window_id='game'
    def lost(**kw):raise DesktopError('Focus changed; input stopped')
    d.identity=lost;d.cli=lambda *a,**kw:pytest.fail('Input after user focus switch')
    with pytest.raises(DesktopError,match='Focus changed'):Desktop.press(d,'space')
