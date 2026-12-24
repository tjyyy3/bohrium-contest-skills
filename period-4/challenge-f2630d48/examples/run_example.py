#!/usr/bin/env python3
"""run_example.py -- offline end-to-end exercise of the G04 Skill scripts.

Runs the exact sequence an agent would follow on a real case, but against the
bundled synthetic example:

    plan -> verify -> result.json -> contract check

It never calls an image model: no network access is used and no image is
produced. The point is to prove that the deterministic parts of the Skill work
and that the produced ``result.json`` satisfies the contract shape.

Usage:
    python examples/run_example.py [--out DIR]

Exits 0 when every step passes.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")


def run(label, argv):
    print("\n--- %s\n$ %s" % (label, " ".join(argv)))
    proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0 and proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr)
    print("[exit %d]" % proc.returncode)
    return proc.returncode


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="working directory (default: a temp dir)")
    ap.add_argument("--keep", action="store_true",
                    help="keep the working directory and print its path")
    args = ap.parse_args(argv)

    tmp = args.out or tempfile.mkdtemp(prefix="g04-example-")
    os.makedirs(tmp, exist_ok=True)

    case = os.path.join(HERE, "demo_case.json")
    plan = os.path.join(tmp, "plan.json")
    ver = os.path.join(tmp, "verification.json")
    res = os.path.join(tmp, "result.json")
    py = sys.executable or "python"

    failures = []
    if run("1. plan the layout", [py, os.path.join(SCRIPTS, "plan_layout.py"),
                                  case, "-o", plan]) != 0:
        failures.append("plan_layout.py")

    if run("2. verify the plan against the supplied text",
           [py, os.path.join(SCRIPTS, "verify_labels.py"),
            "--request", case, "--plan", plan, "-o", ver]) != 0:
        failures.append("verify_labels.py")

    if run("3. build result.json",
           [py, os.path.join(SCRIPTS, "make_result.py"),
            "--case", case, "--plan", plan, "--verification", ver,
            "--image", "output/figure.png",
            "--model", "NOT-RUN (offline example)",
            "--out", res]) != 0:
        failures.append("make_result.py")

    if run("4. validate result.json against the contract",
           [py, os.path.join(SCRIPTS, "check_contract.py"),
            "--case", case, "--result", res]) != 0:
        failures.append("check_contract.py")

    print("\n================ example summary ================")
    if os.path.isfile(res):
        with open(res, "r", encoding="utf-8") as fh:
            print(fh.read().rstrip())
    print("\nworking directory: %s" % tmp)
    if failures:
        print("FAILED steps: %s" % ", ".join(failures))
        return 1
    print("ALL STEPS PASSED (layout, verification, result.json, contract)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
