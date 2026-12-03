"""Observed SC2 loading/chat operations through agent-desktop, never raw input APIs."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import json
import re
from pathlib import Path
import subprocess
import time
import unicodedata
from urllib.parse import unquote, urlparse


def compact(text):
    return ''.join(unicodedata.normalize('NFKC', text).split()).casefold()


def loading_ready(text):
    value = compact(text)
    return '按任意键继续' in value or 'pressanykeytocontinue' in value


def chat_open(text):
    value = compact(text)
    return any(label in value for label in ('所有玩家', '盟友', '[all]', '[allies]'))


def chat_matches(observed, expected):
    parts = re.split(r'所有玩家|盟友|\[all\]|\[allies\]', compact(observed), maxsplit=1)
    return len(parts) == 2 and parts[1].lstrip(']:.·') == compact(expected)


class DesktopError(RuntimeError):
    pass


def process_instance(pid):
    """Read a Windows process creation stamp; no window or input operations."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4)]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        raise DesktopError(f'Cannot verify process {pid}: {ctypes.get_last_error()}')
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
            raise DesktopError(f'Cannot read process creation time: {ctypes.get_last_error()}')
        created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        # agent-desktop 2.6's Windows identity uses FILETIME seconds/remainder.
        return f'windows-proc-v1:{created // 10000000}:{created % 10000000}'
    finally:
        kernel.CloseHandle(handle)


def window_identity(window):
    if window is None:
        return None
    window = dict(window)
    if not window.get('process_instance'):
        window['process_instance'] = process_instance(window['pid'])
    return window


class Desktop:
    app_name = 'SC2_x64.exe'
    def __init__(self, executable, window_id, pid, instance, evidence, *, allow_focus=False):
        self.executable = str(executable)
        self.window_id, self.pid, self.instance = window_id, pid, instance or process_instance(pid)
        self.evidence = Path(evidence).resolve()
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.sequence = 0
        self.allow_focus = allow_focus
        self._focus_deadline = None
        self.last_focus_return = 'not_needed'

    def command_timeout(self, maximum):
        deadline = getattr(self, '_focus_deadline', None)
        if deadline is None:
            return maximum
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DesktopError('Focus time limit reached; input stopped')
        return min(maximum, remaining)

    @contextmanager
    def input_focus(self):
        """Borrow focus for at most five seconds; never retake it from the user."""
        target = self.identity()
        previous = None
        if not target.get('is_focused'):
            if not self.allow_focus:
                raise DesktopError('SC2 foreground required for keyboard input; background observation remains available')
            previous = window_identity(next((w for w in self.cli('list-windows') if w.get('is_focused')), None))
            if not previous or any(not previous.get(k) for k in ('id', 'pid', 'process_instance')):
                raise DesktopError('Cannot identify the window to return focus to; no input sent')
        self._focus_deadline = time.monotonic() + 5
        self.last_focus_return = 'not_needed'
        try:
            self.focus()
            yield
        finally:
            # Cleanup has its own short deadline, including identity readback.
            self._focus_deadline = time.monotonic() + 2
            try:
                if previous:
                    self.last_focus_return = 'return_unconfirmed'
                    windows = self.cli('list-windows')
                    current = window_identity(next((w for w in windows if w.get('is_focused')), None))
                    old = window_identity(next((w for w in windows if w.get('id') == previous['id']), None))
                    if old and any(old.get(k) != previous[k] for k in ('pid', 'process_instance')):
                        old = None
                    if not current or (current.get('id'), current.get('pid'), current.get('process_instance')) != (self.window_id, self.pid, self.instance):
                        self.last_focus_return = 'user_focus_preserved'
                    elif not old or old.get('minimized') or not old.get('visible'):
                        self.last_focus_return = 'original_window_unavailable'
                    else:
                        self.last_focus_return = 'return_unconfirmed'
                        self.cli('--headed', 'focus-window', '--window-id', old['id'])
                        returned = self.cli('list-windows')
                        focused = window_identity(next((w for w in returned if w.get('is_focused')), None))
                        if not focused or any(focused.get(k) != previous[k] for k in ('id', 'pid', 'process_instance')):
                            raise DesktopError('Focus return not confirmed; no activation repeated')
                        self.last_focus_return = 'returned'
            finally:
                self._focus_deadline = None

    def cli(self, *args, stdin=None):
        try:
            result = subprocess.run([self.executable, *map(str, args)], input=stdin,
                                    capture_output=True, encoding='utf-8', timeout=self.command_timeout(20))
        except subprocess.TimeoutExpired as exc:
            raise DesktopError('Desktop command timed out; delivery unknown, do not repeat input') from exc
        try:
            data = json.loads(result.stdout)
        except ValueError as exc:
            raise DesktopError('Desktop returned no valid JSON') from exc
        if not data.get('ok'):
            raise DesktopError(json.dumps(data.get('error', {}), ensure_ascii=False))
        return data['data']

    def identity(self, *, focused=False):
        windows = self.cli('list-windows', '--app', self.app_name)
        found = [w for w in windows if w['id'] == self.window_id]
        if len(found) != 1:
            raise DesktopError('Target window disappeared; do not reuse its ID')
        window = window_identity(found[0])
        if window['pid'] != self.pid or window['process_instance'] != self.instance:
            raise DesktopError('Target process identity changed')
        if window.get('minimized') or not window.get('visible'):
            raise DesktopError('Target is minimized or not visible')
        if focused and not window.get('is_focused'):
            raise DesktopError('Focus changed; input stopped')
        return window

    def focus(self):
        if self.identity().get('is_focused'):
            return
        if not self.allow_focus:
            raise DesktopError('SC2 foreground required for keyboard input; background observation remains available')
        error = None
        try:
            self.cli('--headed', 'focus-window', '--window-id', self.window_id)
        except DesktopError as exc:
            error = exc
        # Windows may grant focus after the CLI's short verification expires.
        # Poll the actual identity/focus; never retry the activation or type early.
        deadline = time.monotonic() + 5
        while True:
            window = self.identity()
            if window.get('is_focused'):
                return
            if time.monotonic() >= deadline:
                raise DesktopError('Focus not granted; no input sent' + (': ' + str(error) if error else ''))
            time.sleep(.1)

    def press(self, combo):
        self.identity(focused=True)
        # SC2 needs physical keys. Background/post-message delivery is not proof
        # of a game input even when the tool reports successful dispatch.
        return self.cli('--headed', 'press', combo, '--window-id', self.window_id)

    def ocr(self, image):
        command = [r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe',
                   '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                   str(Path(__file__).with_name('sc2_desktop_ocr.ps1')), '-ImagePath', str(image)]
        result = subprocess.run(command, capture_output=True, encoding='utf-8', timeout=self.command_timeout(25))
        if result.returncode:
            raise DesktopError('Local OCR unavailable: ' + result.stdout.strip())
        return json.loads(result.stdout)['text']

    def observe(self, *, focused=False, regions=None):
        from PIL import Image
        window = self.identity(focused=focused)
        self.sequence += 1
        stem = f'{time.time_ns()}-{self.sequence}'
        image = self.evidence / (stem + '.png')
        self.cli('screenshot', '--window-id', self.window_id, image)
        text = {}
        with Image.open(image) as picture:
            width, height = picture.size
            # Keep original text pixels: shrinking a whole 4K screen loses glyphs.
            for name, bounds in {'loading': (.25, .9, .75, 1),
                                 'chat': (.30, .68, .78, .75),
                                 'hud': (.88, .70, 1, .85)}.items():
                if regions is not None and name not in regions:
                    continue
                x1, y1, x2, y2 = bounds
                crop = picture.crop((int(x1*width), int(y1*height), int(x2*width), int(y2*height)))
                crop.thumbnail((2400, 2400))
                path = self.evidence / (stem + '-' + name + '.png')
                crop.save(path)
                text[name] = self.ocr(path)
        self.identity(focused=focused)
        result = {'image': str(image), 'window': window, 'text': text,
                  'loading_ready': loading_ready(text.get('loading', '')),
                  'chat_open': chat_open(text.get('chat', '')),
                  'game_hud': '菜单' in compact(text.get('hud', '')) or 'menu' in compact(text.get('hud', ''))}
        (self.evidence / (stem + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        return result

    def continue_loading(self, timeout=120):
        deadline = time.monotonic() + timeout
        sent = False
        while time.monotonic() < deadline:
            state = self.observe(regions={'loading', 'hud'})
            if sent:
                if not state['loading_ready']:
                    return {'state': 'loading_prompt_dismissed', 'space_sent': True, 'evidence': state['image']}
            elif state['game_hud'] or state['chat_open']:
                return {'state': 'already_in_game', 'space_sent': False, 'evidence': state['image']}
            elif state['loading_ready']:
                with self.input_focus():
                    # A late screenshot must not authorize input in a new scene.
                    fresh = self.observe(focused=True, regions={'loading'})
                    if not fresh['loading_ready']:
                        if fresh['game_hud'] or fresh['chat_open']:
                            return {'state': 'already_in_game', 'space_sent': False,
                                    'transition': 'after_focus', 'evidence': fresh['image']}
                        continue
                    self.press('space')
                    sent = True
            time.sleep(.25)
        raise DesktopError('Loading observation timed out; space_sent=' + str(sent) + '; no input repeated')

    def open_chat(self):
        state = self.observe(regions={'loading', 'chat', 'hud'})
        if state['loading_ready']:
            raise DesktopError('Still at loading prompt')
        if not state['chat_open'] and not state['game_hud']:
            raise DesktopError('Gameplay HUD not confirmed; Enter was not sent')
        with self.input_focus():
            state = self.observe(focused=True, regions={'chat'})
            if not state['chat_open']:
                self.press('return')
        state = self.observe(regions={'chat'})
        if not state['chat_open']:
            raise DesktopError('Chat field not observed after Enter; do not repeat')
        return {'state': 'chat_open', 'evidence': state['image']}

    def restore_clipboard(self, saved):
        kind = saved.get('type')
        if kind == 'image':
            self.cli('clipboard-set', '--image', saved['path'])
        elif kind == 'text':
            self.cli('clipboard-set', '--stdin', stdin=saved['text'])
        elif kind == 'empty':
            self.cli('clipboard-clear')
        elif kind == 'file_urls':
            args = ['clipboard-set']
            for value in saved['file_urls']:
                parsed = urlparse(value)
                if parsed.scheme == 'file':
                    value = ('//' + parsed.netloc if parsed.netloc else '') + unquote(parsed.path)
                    if not parsed.netloc and len(value) > 2 and value[2] == ':':
                        value = value[1:]
                args.extend(['--file-url', value])
            self.cli(*args)
        else:
            raise DesktopError('Unsupported clipboard format; clipboard was not changed')

    def paste_chat(self, text, *, submit=False):
        if not text or len(text) > 200 or any(c in text for c in '\r\n\0'):
            raise DesktopError('Use one nonempty chat line of at most 200 characters')
        saved = self.cli('clipboard-get', '--format', 'auto')
        if saved.get('type') not in {'text', 'image', 'empty', 'file_urls'}:
            raise DesktopError('Unsupported clipboard format; no text sent')
        try:
            with self.input_focus():
                state = self.observe(focused=True, regions={'chat'})
                if not state['chat_open']:
                    raise DesktopError('Chat field not confirmed; no text sent')
                self.cli('clipboard-set', '--stdin', stdin=text)
                self.press('ctrl+a')
                self.press('ctrl+v')
                verified = False
                for _ in range(3):
                    state = self.observe(focused=True, regions={'chat'})
                    if state['chat_open'] and chat_matches(state['text']['chat'], text):
                        verified = True
                        break
                if not verified:
                    raise DesktopError('Pasted text not verified; left unsubmitted for inspection: ' + state['image'])
                if submit:
                    self.press('return')
            if submit:
                state = self.observe(regions={'chat'})
                if state['chat_open']:
                    raise DesktopError('Submission not verified; Enter was not repeated')
            return {'state': 'submitted' if submit else 'text_verified', 'evidence': state['image'],
                    'gameplay_effect': 'not_verified'}
        finally:
            current = self.cli('clipboard-get', '--format', 'auto')
            if current.get('type') == 'text' and current.get('text') == text:
                self.restore_clipboard(saved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['observe', 'continue-load', 'open-chat', 'paste-chat'])
    parser.add_argument('--exe', type=Path, default=Path.home()/'AppData/Local/Programs/agent-desktop/agent-desktop.exe')
    parser.add_argument('--window-id', required=True)
    parser.add_argument('--pid', required=True, type=int)
    parser.add_argument('--process-instance', help='Expected process stamp; omitted binds the current PID creation time')
    parser.add_argument('--evidence-dir', required=True, type=Path)
    parser.add_argument('--timeout', type=float, default=120)
    parser.add_argument('--text')
    parser.add_argument('--submit', action='store_true')
    parser.add_argument('--allow-focus', action='store_true', help='Explicitly allow activating this SC2 window; default never takes focus')
    args = parser.parse_args()
    desktop = None
    try:
        desktop = Desktop(args.exe, args.window_id, args.pid, args.process_instance, args.evidence_dir, allow_focus=args.allow_focus)
        if args.action == 'observe': result = desktop.observe()
        elif args.action == 'continue-load': result = desktop.continue_loading(args.timeout)
        elif args.action == 'open-chat': result = desktop.open_chat()
        else: result = desktop.paste_chat(args.text, submit=args.submit)
        result['focus_return'] = desktop.last_focus_return
        print(json.dumps({'ok': True, 'result': result}, ensure_ascii=False))
        return 0
    except (DesktopError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'ok': False, 'error': str(exc), 'focus_return': desktop.last_focus_return if desktop else 'not_acquired'}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
