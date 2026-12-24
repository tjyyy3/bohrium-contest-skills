#!/usr/bin/env python3
"""test_layout.py -- falsifiable assertions about the layout planner.

``plan_layout.py`` makes claims that matter for grading: it never shortens the
supplied text, never shrinks below ``font_min``, never invents a language part,
warns when two labels collide, and is deterministic. Those claims are only
worth something if they are tested, so this script builds small cases that try
to violate each one.

Run:  python examples/test_layout.py     (exit 0 when every assertion holds)
"""

from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "scripts"))

from plan_layout import plan_label, extract_qualifiers  # noqa: E402
from verify_labels import check_case  # noqa: E402

DEFAULTS = {
    "font_min": 7.0, "font_max": 13.0, "line_spacing": 1.15,
    "padding": 3.0, "align": "left", "margin": 8.0, "font_step": 0.5,
}
CANVAS = [1200.0, 800.0]

RESULTS = []


def expect(label, ok, detail=""):
    RESULTS.append((label, bool(ok), detail))


def plan_one(label, language):
    return plan_label(label, CANVAS, DEFAULTS, language)


def main():
    # ---- T1: a long label in a narrow box is NOT shortened -----------------
    long_text = "Annealing temperature T = 300 K, n = 24, \u00b1 0.5 nm"
    p = plan_one({"id": "t1", "box": [0, 0, 70, 24], "text": long_text}, "en")
    lines = "\n".join(o["text"] for o in p["lines"])
    expect("T1 long label keeps every character",
           p["full_text"] == long_text and lines.replace("\n", " ") == long_text,
           "full_text=%r" % p["full_text"])
    expect("T1 never emits an ellipsis",
           "\u2026" not in lines and "..." not in lines, "lines=%r" % lines)
    expect("T1 reports overflow instead of shrinking",
           p["fits"] is False and p["suggested_box"] is not None
           and p["suggested_box"][3] > 24,
           "fits=%r suggested=%r" % (p["fits"], p["suggested_box"]))

    # ---- T2: font size never goes below font_min --------------------------
    p = plan_one({"id": "t2", "box": [0, 0, 30, 12],
                  "text": "Annealing temperature T = 300 K"},
                 "en")
    expect("T2 font floor honoured (%g px)" % DEFAULTS["font_min"],
           p["font_size_px"] == DEFAULTS["font_min"] and p["fits"] is False,
           "font_size_px=%r fits=%r" % (p["font_size_px"], p["fits"]))

    # ---- T3: font size never exceeds font_max -----------------------------
    p = plan_one({"id": "t3", "box": [0, 0, 900, 300], "text": "Time (s)"}, "en")
    expect("T3 font ceiling honoured (%g px)" % DEFAULTS["font_max"],
           p["font_size_px"] <= DEFAULTS["font_max"],
           "font_size_px=%r" % p["font_size_px"])

    # ---- T4: 'en' renders English only and records the dropped Chinese ----
    parts = {"zh": "\u65f6\u95f4 (s)", "en": "Time (s)"}
    p = plan_one({"id": "t4", "box": [0, 0, 300, 90], "parts": parts}, "en")
    expect("T4 en mode renders only the English part",
           p["full_text"] == "Time (s)", "full_text=%r" % p["full_text"])
    expect("T4 unrequested zh part recorded as dropped",
           [d["part"] for d in p["dropped_parts"]] == ["zh"],
           "dropped=%r" % p["dropped_parts"])

    # ---- T5: bilingual stacks zh then en, both verbatim -------------------
    p = plan_one({"id": "t5", "box": [0, 0, 400, 120], "parts": parts},
                 "bilingual")
    expect("T5 bilingual keeps both parts in zh,en order",
           p["full_text"] == "\u65f6\u95f4 (s)\nTime (s)",
           "full_text=%r" % p["full_text"])

    # ---- T6: a missing language part is NOT invented ----------------------
    p = plan_one({"id": "t6", "box": [0, 0, 300, 90],
                  "parts": {"en": "Time (s)"}}, "zh")
    expect("T6 missing zh part is not invented",
           p["full_text"] == ""
           and any("NOT invented" in n for n in p["notes"]),
           "full_text=%r notes=%r" % (p["full_text"], p["notes"]))

    # ---- T7: language-neutral label imposes no language requirement -------
    neutral = "n = 24, \u00b1 0.5 nm"
    label = {"id": "t7", "text": neutral}
    p = plan_one(dict(label, box=[0, 0, 260, 60]), "bilingual")
    rec = check_case({"case_id": "T", "output_language": "bilingual",
                      "labels": [dict(label, box=[0, 0, 260, 60])]},
                     {"case_id": "T", "output_language": "bilingual",
                      "labels": [p]}, None)
    c3 = [c for c in rec["checks"] if c["id"] == "C3:t7"][0]
    expect("T7 language-neutral label passes C3 without a translation",
           c3["passed"] and "language-neutral" in c3["detail"],
           c3["detail"])

    # ---- T8: qualifier extraction sees the things that must survive -------
    got = extract_qualifiers(long_text)
    for token in ("300 K", "n = 24", "0.5 nm", "\u00b1 0.5"):
        expect("T8 qualifier %r extracted" % token, token in got, "got=%r" % got)
    expect("T8 bare unit letters are not mistaken for a qualifier",
           "nm" not in got, "got=%r" % got)

    # ---- T9: determinism ---------------------------------------------------
    a = plan_one({"id": "t9", "box": [10, 20, 300, 90], "parts": parts},
                 "bilingual")
    b = plan_one({"id": "t9", "box": [10, 20, 300, 90], "parts": parts},
                 "bilingual")
    expect("T9 plan is byte-identical across runs",
           json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))

    # ---- T10: overlapping boxes raise a warning ---------------------------
    sys.path.insert(0, os.path.join(PKG, "scripts"))
    from plan_layout import rendered_rect, rects_overlap
    e1 = plan_one({"id": "a", "box": [100, 100, 300, 90], "text": "Time (s)"},
                  "en")
    e2 = plan_one({"id": "b", "box": [130, 100, 300, 90], "text": "Time (s)"},
                  "en")
    expect("T10 overlapping labels are detectable",
           rects_overlap(rendered_rect(e1), rendered_rect(e2)))

    # ---- report -----------------------------------------------------------
    print("layout planner invariants -- each assertion must hold\n")
    bad = 0
    for name, ok, detail in RESULTS:
        if not ok:
            bad += 1
            print("  BAD  %-52s %s" % (name, detail))
        else:
            print("  OK   %s" % name)
    print("\n%d assertion(s), %d failed" % (len(RESULTS), bad))
    print("RESULT: %s" % ("planner invariants hold" if not bad else "INVARIANT VIOLATED"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
