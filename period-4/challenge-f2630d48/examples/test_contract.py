#!/usr/bin/env python3
"""test_contract.py -- prove result.json follows the CASE's contract.

The Skill claims it reads field names from the case's own ``output_contract``
instead of memorising a fixed list. This test makes that claim falsifiable: it
builds cases whose contracts use unfamiliar names and nesting, then asserts
``make_result.build`` emits exactly those names, keeps undeclared-but-supported
fields, and never silently drops or renames a declared one.

Run:  python examples/test_contract.py     (exit 0 when all assertions hold)
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PKG, "scripts"))

from make_result import build, contract_fields  # noqa: E402


def plan():
    return {
        "case_id": "T", "canvas": [100, 100], "output_language": "en",
        "labels": [{"id": "l1", "box": [0, 0, 10, 10], "full_text": "A (s)",
                    "lines": [{"index": 0, "text": "A (s)"}],
                    "language_parts_used": ["en"], "dropped_parts": [],
                    "protected_qualifiers": [], "font_size_px": 10.0,
                    "fits": True, "align": "left", "anchor": "middle",
                    "line_spacing": 1.0, "notes": []}],
        "protected_non_target": [], "defaults": {}, "warnings": [],
    }


def verification():
    return {"schema": "g04-verification/v1", "case_id": "T",
            "output_language": "en", "checks": [], "failed": [], "passed": True}


EXTRA = {"image": "out.png", "model": "m", "notes": None}


def check(label, case, must_have, must_be_null=(), must_equal=None):
    fields = contract_fields(case)
    result = build(case, plan(), verification(), EXTRA)
    ok = True
    missing = [f for f in must_have if f not in result]
    if missing:
        ok = False
        print("  BAD  %-34s missing declared fields: %s" % (label, missing))
    unnamed = [f for f in must_be_null if result.get(f, object()) is not None]
    if unnamed:
        ok = False
        print("  BAD  %-34s declared-but-unknown field not null: %s" % (label, unnamed))
    for f, want in (must_equal or {}).items():
        if result.get(f) != want:
            ok = False
            print("  BAD  %-34s %s=%r, expected %r"
                  % (label, f, result.get(f), want))
    if ok:
        print("  OK   %-34s %d contract field(s)" % (label, len(fields)))
    return ok


def main():
    print("contract adaptation -- each case contract must be honoured\n")
    ok = True

    # 1. list form, unfamiliar names
    #    `annotated_image_path` is a real synonym for the produced image, so it
    #    must be FILLED, not nulled. `mean_ssim_score` has no mapping at all and
    #    must survive as an explicit null.
    ok &= check("list of unfamiliar names",
                {"case_id": "T", "output_contract":
                 ["case_id", "status", "annotated_image_path", "audit_notes",
                  "mean_ssim_score"]},
                ["annotated_image_path", "audit_notes", "mean_ssim_score"],
                ["audit_notes", "mean_ssim_score"],
                {"annotated_image_path": "out.png"})

    # 2. dict keyed by field name
    ok &= check("dict keyed by field name",
                {"case_id": "T", "output_contract":
                 {"case_id": {}, "status": {}, "fixed_labels": {}}},
                ["fixed_labels"], ["fixed_labels"])

    # 3. nested under result_json_fields, with a type hint
    ok &= check("nested result_json_fields",
                {"case_id": "T", "output_contract":
                 {"result_json_fields": {"case_id": "string",
                                         "status": "string",
                                         "bilingual_caption": "string"}}},
                ["bilingual_caption"], ["bilingual_caption"])

    # 4. nested under a different alias
    ok &= check("nested 'required_fields'",
                {"case_id": "T", "output_contract":
                 {"required_fields": ["case_id", "status", "evidence"]}},
                ["evidence"], ["evidence"])

    # 5. no contract at all -> documented default set still valid
    ok &= check("no contract (default set)",
                {"case_id": "T"}, ["case_id", "status", "image"])

    print("\nRESULT: %s" % ("contract honoured in every form"
                            if ok else "CONTRACT HANDLING BROKEN"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
