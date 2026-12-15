#!/usr/bin/env python3
"""test_negative.py -- prove the verifier rejects real violations.

A checker that always passes proves nothing. This script mutates a known-good
plan into each failure mode the G04 grading cares about and asserts that
``verify_labels.py`` reports a failure for it.

Cases covered:
  N1 dropped qualifier (unit removed)
  N2 dropped number / "n =" sample size removed
  N3 language switch (en case, Chinese text injected)
  N4 abbreviation (text truncated with an ellipsis)
  N5 unrequested language added (zh-only case rendered as bilingual)
  N6 undeclared target label edited
  N7 unconfirmed protected non-target element

Run:  python examples/test_negative.py [--case ...] [--plan ...]
Exits 0 when every mutation is correctly caught.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "scripts"))

from plan_layout import plan_label, build_request_from_case  # noqa: E402
from verify_labels import check_case  # noqa: E402

DEFAULTS = {
    "font_min": 7.0, "font_max": 13.0, "line_spacing": 1.15,
    "padding": 3.0, "align": "left", "margin": 8.0, "font_step": 0.5,
}


def fresh(case, language):
    req = build_request_from_case(case) if "labels" not in case else copy.deepcopy(case)
    req = copy.deepcopy(req)
    req["output_language"] = language
    canvas = req.get("image_size") or [1200, 800]
    plan = {
        "schema": "g04-layout-plan/v1",
        "case_id": req.get("case_id"),
        "canvas": canvas,
        "output_language": language,
        "labels": [plan_label(l, canvas, DEFAULTS, language) for l in req["labels"]],
        "protected_non_target": req.get("protected_non_target", []),
        "warnings": [],
    }
    return req, plan


def mutate_text(plan, lid, fn):
    for e in plan["labels"]:
        if e["id"] == lid:
            lines = e["lines"]
            joined = fn("\n".join(l["text"] for l in lines))
            parts = joined.split("\n")
            if len(parts) == len(lines):
                for ln, t in zip(lines, parts):
                    ln["text"] = t
            elif len(parts) < len(lines):
                for ln, t in zip(lines, parts):
                    ln["text"] = t
                for extra in lines[len(parts):]:
                    extra["text"] = ""
            else:
                # more lines than planned: keep every injected part visible so
                # the mutation is not silently swallowed
                for i, ln in enumerate(lines):
                    ln["text"] = parts[i]
                lines[-1]["text"] = "\n".join(parts[len(lines) - 1:])
            e["full_text"] = joined
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default=os.path.join(HERE, "demo_case.json"))
    args = ap.parse_args(argv)

    with open(args.case, "r", encoding="utf-8") as fh:
        case = json.load(fh)

    results = []

    def expect(name, req, plan):
        rec = check_case(req, plan)
        results.append((name, not rec["passed"], rec["failed"]))

    # ---- baseline sanity: the unmutated bilingual plan passes -------------
    req, plan = fresh(case, "bilingual")
    rec = check_case(req, plan)
    results.append(("N0 baseline (unmutated) must PASS", rec["passed"], rec["failed"]))

    # ---- N1 dropped qualifier --------------------------------------------
    req, plan = fresh(case, "bilingual")
    mutate_text(plan, "panel-b-legend",
                lambda s: s.replace("T = 300 K", "T"))
    expect("N1 dropped unit/qualifier", req, plan)

    # ---- N2 dropped number / n = -----------------------------------------
    req, plan = fresh(case, "bilingual")
    mutate_text(plan, "panel-c-note", lambda s: s.replace("n = 24", "n"))
    expect("N2 dropped sample size", req, plan)

    # ---- N3 language switch (en required, zh injected) -------------------
    req, plan = fresh(case, "en")
    mutate_text(plan, "panel-a-xaxis", lambda s: "\u65f6\u95f4 (s)")
    expect("N3 language switch en->zh", req, plan)

    # ---- N4 abbreviation --------------------------------------------------
    req, plan = fresh(case, "en")
    mutate_text(plan, "panel-b-legend",
                lambda s: s.replace("Annealing temperature T = 300 K",
                                    "Annealing temp\u2026"))
    expect("N4 abbreviation/ellipsis", req, plan)

    # ---- N5 unrequested language added -----------------------------------
    req, plan = fresh(case, "en")
    mutate_text(plan, "panel-a-xaxis", lambda s: "Time (s)\n\u65f6\u95f4")
    expect("N5 unrequested language added", req, plan)

    # ---- N6 undeclared target label --------------------------------------
    req, plan = fresh(case, "bilingual")
    canvas = plan["canvas"]
    plan["labels"].append(plan_label(
        {"id": "panel-z-extra", "text": "unrequested change",
         "box": [10, 10, 100, 40]}, canvas, DEFAULTS, "bilingual"))
    expect("N6 undeclared label edited", req, plan)

    # ---- N7 unconfirmed protected element ---------------------------------
    req, plan = fresh(case, "bilingual")
    plan["protected_non_target"] = []
    expect("N7 protected non-target unconfirmed", req, plan)

    print("negative tests -- each mutation must be CAUGHT\n")
    ok = True
    for name, caught, failed in results:
        baseline = name.startswith("N0")
        good = caught if baseline else caught
        mark = "OK  " if good else "BAD "
        if not good:
            ok = False
        print("  %s %-42s %s" % (mark, name, failed or "no failure reported"))
    print("\nRESULT: %s" % ("all mutations caught" if ok else "SOME MUTATIONS MISSED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
