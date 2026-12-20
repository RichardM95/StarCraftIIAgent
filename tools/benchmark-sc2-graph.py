"""Compare the configured project's read-only CLI, worker and batch results."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui-language", choices=("zh-CN", "en"), default="zh-CN")
    parser.add_argument("--query", default="%marine%")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.repeat <= 30:
        parser.error("--repeat: 1..30")
    commands = [["find", args.query, "--limit", "10"], ["find", args.query, "--family", "Unit", "--limit", "5"]]
    ui = ["--ui-language", args.ui_language]
    options = [*ui, "--no-auto-rebuild"] + (["--verify-input-hashes"] if args.strict else [])
    times = {k: [] for k in ("direct", "cold", "warm", "batch")}

    def cli(*argv, payload=None):
        start = time.perf_counter()
        result = subprocess.run([sys.executable, "tools/sc2.py", "graph", *argv], cwd=ROOT, env=env,
                                capture_output=True, encoding="utf8", input=payload, check=True)
        return dict(stdout=result.stdout, stderr=result.stderr), round((time.perf_counter()-start)*1000, 2)

    def control(action):
        return json.loads(cli("service", action, *ui)[0]["stdout"])

    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, PYTHONUTF8="1", LOCALAPPDATA=temp, SC2_GRAPH_IDLE_SECONDS="120")
        if os.name != "nt" or env.get("SC2_AGENT_RUNTIME_ROOT") or env.get("SC2_GRAPH_SERVICE") == "0":
            parser.error("Requires the default Windows project worker")
        if control("status").get("running"):
            parser.error("A worker already exists in the benchmark scope")
        expected = None
        for _ in range(args.repeat):
            direct = []
            for command in commands:
                output, ms = cli("query", *options, "--no-service", *command)
                if not direct:
                    times["direct"].append(ms)
                direct.append(output)
            if expected is not None and direct != expected:
                raise RuntimeError("Project or generation changed during benchmark")
            expected = direct
            try:
                for phase in ("cold", "warm"):
                    output, ms = cli("query", *options, *commands[0])
                    if output != expected[0]:
                        raise RuntimeError(f"Output mismatch: {phase}")
                    times[phase].append(ms)
                payload = json.dumps(dict(batch=commands, strict=args.strict))
                output, ms = cli("service", "batch", *ui, payload=payload)
                response = json.loads(output["stdout"])
                if response.get("results") != expected:
                    raise RuntimeError("Batch output mismatch")
                status = control("status")
                if status.get("calls") != 3 or not status.get("watched"):
                    raise RuntimeError("Worker reuse could not be verified")
                times["batch"].append(ms)
            finally:
                control("stop")
                for attempt in range(50):
                    if not list(Path(temp).glob("StarCraftIIAgent/queries/*/endpoint.json")):
                        break
                    time.sleep(.02)
    digest = hashlib.sha256(json.dumps(expected).encode()).hexdigest()
    print(json.dumps(dict(samples_ms=times, median_ms={k: statistics.median(v) for k, v in times.items()},
                          output_sha256=digest, validation=response["validation"]), indent=2))


if __name__ == "__main__":
    main()
