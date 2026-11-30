"""Coordinate game launches and integration regressions across local projects."""
import contextlib
import datetime
import json
import math
import os
from pathlib import Path
import time
import threading

from sc2_integration_runtime import process_lock

_local = threading.local()


def activity_dir():
    return Path.home() / ".sc2-agent" / "activity"


def _running_named(names):
    import psutil
    found = []
    for process in psutil.process_iter(["name"]):
        try:
            info = process.info
            if (info.get("name") or "").lower() in names:
                info = process.as_dict(attrs=["name", "create_time", "num_threads"])
                if (info.get("name") or "").lower() not in names:
                    continue
                created = info["create_time"]
                if info["num_threads"] == 0 and created and time.time()-created > 90:
                    continue  # Windows may retain threadless process objects long after exit.
                start = datetime.datetime.fromtimestamp(created).astimezone().isoformat(timespec="seconds") if created else "未知"
                found.append(f"{info['name']} (PID {process.pid}，开始于 {start})")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found


def running_games():
    return _running_named({"sc2.exe", "sc2_x64.exe", "sc2switcher.exe", "sc2switcher_x64.exe"})


def running_editors():
    return _running_named({"sc2editor_x64.exe", "sc2editor.exe"})



class ActivityBusy(RuntimeError):
    def __init__(self, message, reason='active_task'):
        super().__init__(message)
        self.reason = reason


class ActivityAccess(PermissionError):
    """The shared gate could not be opened or its state could not be recorded."""


def metadata(path):
    try:
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return {}


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


@contextlib.contextmanager
def heavy_activity(task, *, include_editors=False):
    if getattr(_local,"task",None) in {"SC2 运行探针","归档并启动测试地图"} and task == "SC2 游戏启动":
        yield
        return
    directory = activity_dir()
    info = directory / "owner.json"
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(process_lock(directory / "heavy.lock"))
        except BlockingIOError as exc:
            owner = metadata(info)
            raise ActivityBusy(f"正在运行 {owner.get('task','其他重任务')}，开始于 {owner.get('started','启动中')}。结束后请重试。") from exc
        except PermissionError as exc:
            raise ActivityAccess(exc.errno, exc.strerror, exc.filename or str(directory / "heavy.lock")) from exc
        pending = directory / "launch.json"
        launch = metadata(pending)
        if launch.get("deadline", 0) > time.time():
            raise ActivityBusy(f"SC2 启动器正在向客户端交接，开始于 {launch.get('started','未知')}。游戏退出后请重试。", "launcher_handoff")
        games = running_games()
        if games:
            raise ActivityBusy("正在运行 " + ", ".join(games) + "。游戏退出后请重试。", "game_running")
        if include_editors:
            editors = running_editors()
            if editors:
                # Detected only; never closed or claimed by this gate.
                raise ActivityBusy("正在运行 " + ", ".join(editors) + "。编辑器退出后请重试。", "editor_running")
        try:
            save(info, {"task":task, "started":datetime.datetime.now().astimezone().isoformat(timespec="seconds"),"pid":os.getpid()})
        except PermissionError as exc:
            raise ActivityAccess(exc.errno, exc.strerror, exc.filename or str(info)) from exc
        _local.task = task
        try:
            yield
        finally:
            _local.task = None


def reserve_start():
    # Survives the launching Python process exiting before SC2Switcher hands off.
    path = activity_dir() / "launch.json"
    save(path, {"deadline":time.time()+90,"started":datetime.datetime.now().astimezone().isoformat(timespec="seconds")})
    return path


@contextlib.contextmanager
def wait_for_activity(task, *, timeout, interval=0.05, include_editors=False):
    """Bounded opt-in wait for the shared heavy gate; default callers still fail fast."""
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("timeout must be a finite non-negative number")
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("interval must be a finite positive number")
    deadline = time.monotonic() + timeout
    stack = contextlib.ExitStack()
    try:
        while True:
            try:
                stack.enter_context(heavy_activity(task, include_editors=include_editors))
            except ActivityBusy:
                stack.close()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(interval, remaining))
                continue
            break
    except BaseException:
        stack.close()
        raise
    # Only acquisition is retried; ActivityBusy raised by the body propagates unchanged.
    with stack:
        yield
