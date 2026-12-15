#!/usr/bin/env python3
"""test_rendered.py -- prove the POST-RENDER verification step discriminates.

``verify_labels.py --rendered TRANSCRIPT`` judges what is actually visible in
the produced image instead of what the plan intended. That is the step that
turns "the plan was right" into "the delivered image was right", so it has to be
shown that it can fail.

The transcripts here are hand-written fixtures representing what a correct or
defective render shows. They are NOT OCR output from a real image model, and no
claim about real render quality is made by this script.

Cases:
  R1 a faithful transcript passes
  R2 a transcript with a dropped unit fails C2
  R3 a transcript that omits a label entirely fails C0 instead of passing
  R4 regression: a Chinese case with a pure-quantity label ("n = 24, ± 0.5 nm")
     must NOT fail C3 for "missing Chinese"
  R5 a Chinese case rendered in English fails C3

Run:  python examples/test_rendered.py     (exit 0 when every assertion holds)
"""

from __future__ import annotations

import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "scripts"))

from plan_layout import plan_label  # noqa: E402
from verify_labels import check_case  # noqa: E402

DEFAULTS = {
    "font_min": 7.0, "font_max": 13.0, "line_spacing": 1.15,
    "padding": 3.0, "align": "left", "margin": 8.0, "font_step": 0.5,
}
CANVAS = [1200.0, 800.0]
RESULTS = []


def expect(label, ok, detail=""):
    RESULTS.append((label, bool(ok), detail))


def make(request):
    """Plan every label of ``request`` so the plan matches it exactly."""
    lang = request["output_language"]
    labels = [plan_label(l, CANVAS, DEFAULTS, lang) for l in request["labels"]]
    return {"schema": "g04-layout-plan/v1", "case_id": request.get("case_id"),
            "canvas": CANVAS, "output_language": lang, "labels": labels,
            "protected_non_target": request.get("protected_non_target", []),
            "warnings": []}


def failed(record):
    return record["failed"]


def main():
    with open(os.path.join(HERE, "demo_case.json"), "r", encoding="utf-8") as fh:
        demo = json.load(fh)

    # ---- R1: faithful transcript passes -----------------------------------
    req = copy.deepcopy(demo)
    plan = make(req)
    transcript = {
        "panel-a-xaxis": "\u65f6\u95f4 (s)\nTime (s)",
        "panel-b-legend": "\u9000\u706b\u6e29\u5ea6 T = 300 K\n"
                          "Annealing temperature T = 300 K",
        "panel-c-note": "n = 24, \u00b1 0.5 nm",
    }
    rec = check_case(req, plan, transcript)
    expect("R1 faithful rendered transcript passes",
           rec["passed"] and rec["text_source"] == "rendered",
           "failed=%s" % failed(rec))
    c1 = [c for c in rec["checks"] if c["id"] == "C1:panel-c-note"][0]
    expect("R1 record states it judged the rendered text",
           c1["detail"].startswith("rendered="), c1["detail"])

    # ---- R2: dropped unit in the render -----------------------------------
    bad = dict(transcript)
    bad["panel-b-legend"] = "\u9000\u706b\u6e29\u5ea6 T\nAnnealing temperature T"
    rec = check_case(req, plan, bad)
    expect("R2 dropped unit in the render fails C2",
           "C2:panel-b-legend" in failed(rec) and "C1:panel-b-legend" in failed(rec),
           "failed=%s" % failed(rec))

    # ---- R3: a label that was never transcribed ---------------------------
    partial = {k: v for k, v in transcript.items() if k != "panel-c-note"}
    rec = check_case(req, plan, partial)
    expect("R3 untranscribed label fails C0 (not silently passed)",
           "C0:panel-c-note" in failed(rec), "failed=%s" % failed(rec))

    # ---- R4: regression -- zh case with a pure-quantity label -------------
    zh_req = {
        "case_id": "R4", "output_language": "zh",
        "labels": [
            {"id": "neutral", "box": [0, 0, 260, 60],
             "text": "n = 24, \u00b1 0.5 nm"},
            {"id": "temp", "box": [0, 80, 400, 80],
             "parts": {"zh": "\u9000\u706b\u6e29\u5ea6 T = 300 K",
                       "en": "Annealing temperature T = 300 K"}},
        ],
    }
    zh_plan = make(zh_req)
    zh_transcript = {"neutral": "n = 24, \u00b1 0.5 nm",
                     "temp": "\u9000\u706b\u6e29\u5ea6 T = 300 K"}
    rec = check_case(zh_req, zh_plan, zh_transcript)
    neutral_c3 = [c for c in rec["checks"] if c["id"] == "C3:neutral"][0]
    temp_c3 = [c for c in rec["checks"] if c["id"] == "C3:temp"][0]
    expect("R4 pure-quantity label is language-neutral, not 'missing Chinese'",
           neutral_c3["passed"] and "language-neutral" in neutral_c3["detail"],
           neutral_c3["detail"])
    expect("R4 zh label carrying the symbol T is not 'mixed language'",
           temp_c3["passed"], temp_c3["detail"])
    expect("R4 whole zh case passes", rec["passed"], "failed=%s" % failed(rec))

    # ---- R5: a zh case actually switched to English -----------------------
    switched = {"neutral": "n = 24, \u00b1 0.5 nm",
                "temp": "Annealing temperature T = 300 K"}
    rec = check_case(zh_req, zh_plan, switched)
    expect("R5 zh case rendered in English fails C3",
           "C3:temp" in failed(rec), "failed=%s" % failed(rec))

    print("post-render verification -- each assertion must hold\n")
    bad_count = 0
    for name, ok, detail in RESULTS:
        if ok:
            print("  OK   %s" % name)
        else:
            bad_count += 1
            print("  BAD  %-58s %s" % (name, detail))
    print("\n%d assertion(s), %d failed" % (len(RESULTS), bad_count))
    print("RESULT: %s" % ("rendered-text checks discriminate"
                          if not bad_count else "RENDER VERIFICATION BROKEN"))
    return 0 if not bad_count else 1


if __name__ == "__main__":
    sys.exit(main())
