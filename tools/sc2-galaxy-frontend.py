#!/usr/bin/env python3
"""Verify or rebuild the pinned Galaxy frontend using the workspace recovery path."""
import json
import sys

from sc2_environment import STATE, frontend, local, options, process_lock


def main():
    args = options().parse_args()
    args.repair = True
    with process_lock(local(STATE / "environment.lock"), timeout=120):
        result = frontend(args)
    print(json.dumps({"status": "frontend built", **result}))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
