"""Match SC2 local crash reports to one test archive. Never submit reports."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import sys


def match(logs, archive, start, end, candidates=()):
    if not logs.is_dir() or start >= end or start.tzinfo or end.tzinfo:
        raise ValueError("Expected GameLogs and increasing local dates without a timezone")
    target = PureWindowsPath(archive)
    if target.suffix.lower() != ".sc2map":
        raise ValueError("Expected .SC2Map")
    result = dict(archive=str(target), start=start.isoformat(), end=end.isoformat(),
                  matches=[], unresolved=[], candidate_hashes_at_query={})
    for path in candidates:
        with path.open("rb") as stream:
            result["candidate_hashes_at_query"][str(path)] = hashlib.file_digest(stream, "sha256").hexdigest()
    for path in sorted(logs.glob("*Crash/*Crash.txt")):
        try:
            stamp = datetime.strptime(path.name[:19], "%Y-%m-%d %H.%M.%S")
        except ValueError:
            result["unresolved"].append(path.name)
            continue
        if not start <= stamp <= end:
            continue
        text = path.read_text("utf-8-sig", errors="replace")
        params = re.search(r'(?im)^<Parameters>.*?-run[ \t]+(?:"([^"]+)"|(\S+))', text)
        if not params:
            result["unresolved"].append(path.name)
            continue
        actual = PureWindowsPath(params[1] or params[2])
        if (actual if target.is_absolute() else PureWindowsPath(actual.name)) != target:
            continue
        kind = re.search(r"(?m)^<ErrorType>[ \t]+(.+)", text)
        result["matches"].append(dict(report=path.name, time=stamp.isoformat(),
                                      error=kind[1] if kind else None))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs", type=Path, default=Path.home() / "Documents/StarCraft II/GameLogs")
    parser.add_argument("--archive", required=True)
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--end", required=True, type=datetime.fromisoformat)
    parser.add_argument("--candidate", action="append", type=Path, default=[])
    parser.add_argument("--ui-language", choices=["zh-CN", "en"], default="zh-CN")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf8")
    try:
        print(json.dumps(match(args.logs, args.archive, args.start, args.end, args.candidate),
                         ensure_ascii=False))
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))
