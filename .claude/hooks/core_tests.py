#!/usr/bin/env python3
"""PostToolUse hook: after any edit inside colony_core/, re-run its unit tests.

The genetics engine is where a silent mistake does the most damage (wrong pups
inferred, bad breeding plans), so it gets checked on every edit. Exit code 2
sends the failure back to Claude so it fixes the problem before moving on.
"""
import json
import os
import subprocess
import sys

try:
    payload = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
path = str((payload.get("tool_input") or {}).get("file_path", ""))
if "colony_core" not in path.replace("\\", "/").split("/"):
    sys.exit(0)

root = os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())
result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "colony_core", "-t", "."],
                        cwd=root, capture_output=True, text=True, timeout=120)
if result.returncode != 0:
    sys.stderr.write("colony_core tests failed after this edit:\n" + result.stderr[-4000:])
    sys.exit(2)
