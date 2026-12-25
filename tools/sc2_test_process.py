"""Bounded Windows launch recovery for automation only."""
from __future__ import annotations

import linecache
import os
import subprocess
import sys
import time


_DELAYS = (0.1, 0.4, 1.0)
_START_ERRORS = {5, 8, 32, 33, 1455}  # denied, memory, sharing, lock, commit limit
DIAGNOSTIC = "[test-spawn]"


def _failed_create_process(error):
    # subprocess.run also raises after launch. Only accept CPython's actual
    # CreateProcess call site. Unknown implementations fail closed.
    if sys.platform != "win32" or getattr(error, "winerror", None) not in _START_ERRORS:
        return False
    execute = getattr(getattr(subprocess.Popen, "_execute_child", None), "__code__", None)
    trace = error.__traceback__
    while trace:
        frame = trace.tb_frame
        if frame.f_code is execute:
            source = linecache.getline(execute.co_filename, trace.tb_lineno)
            return ("_winapi.CreateProcess(" in source and "hp" not in frame.f_locals
                    and not getattr(frame.f_locals.get("self"), "_child_created", True))
        trace = trace.tb_next
    return False


def run(command, **kwargs):
    """Run a test command once, retrying only failures before child creation."""
    for attempt in range(len(_DELAYS) + 1):
        try:
            return subprocess.run(command, **kwargs)
        except OSError as error:
            if not _failed_create_process(error):
                raise
            executable = os.path.basename(os.fsdecode(command[0]))
            delay = _DELAYS[attempt] if attempt < len(_DELAYS) else None
            action = f"retry in {delay}s" if delay is not None else "giving up"
            print(f"{DIAGNOSTIC} {executable} CreateProcess WinError {error.winerror} "
                  f"attempt {attempt + 1}/{len(_DELAYS) + 1}, {action}", file=sys.stderr, flush=True)
            if delay is None:
                raise
        time.sleep(delay)
