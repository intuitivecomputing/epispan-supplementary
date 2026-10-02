#!/usr/bin/env python3
"""Run every test suite this project has. Stdlib only; Node is optional.

    python3 scripts/run_tests.py

Runs the Python unittests (transcript parsers, peak binning, empty-record
mirror) and, when `node` is on PATH, the JS suite that extracts the coding
logic out of the shipped source. The exit code is non-zero if anything that
ran failed.
"""
import os
import subprocess
import sys
from shutil import which

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

failed = False

print("== python: transcript parsers, peaks, empty-record mirror, episode model ==")
TESTS = os.path.join(ROOT, "tests")
mods = sorted("tests." + f[:-3] for f in os.listdir(TESTS)
              if f.startswith("test_") and f.endswith(".py"))
r = subprocess.run([sys.executable, "-m", "unittest", "-v"] + mods, cwd=ROOT)
failed |= r.returncode != 0

if which("node"):
    print("\n== node: coding-logic assertions extracted from the shipped source ==")
    r = subprocess.run(["node", os.path.join(TESTS, "test_coder_logic.js")], cwd=ROOT)
    failed |= r.returncode != 0
else:
    print("\n(node not found: skipping the JS suite -- install Node to run all "
          "assertions; the Python suite above still ran)")

sys.exit(1 if failed else 0)
