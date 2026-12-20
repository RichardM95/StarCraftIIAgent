"""Start a short-lived SC2Graph index owner, returning the job before it exits."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys

from sc2_integration_runtime import WORKSPACE, runtime_command


def prepare(target):
    command = runtime_command("sc2-editor-mcp", "sc2_mcp.graph_prepare", [str(target.resolve())])
    child = subprocess.Popen(command, cwd=WORKSPACE, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             start_new_session=os.name != "nt",
                             env={**os.environ, "SC2_AGENT_WORKSPACE": str(WORKSPACE)})
    with child.stdout:
        line = child.stdout.readline()
    if not line:
        raise RuntimeError(f"SC2Graph initializer exited ({child.wait()}); check the integration environment")
    return json.loads(line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--ui-language", choices=["zh-CN","en"])
    try:
        target = parser.parse_args().target
        from sc2_environment import ensure_start
        ensure_start()
        result = prepare(target)
    except (OSError, RuntimeError, ValueError) as exc:
        result = {"ok": False, "error": {"message": str(exc)}}
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result["ok"] else 1)
