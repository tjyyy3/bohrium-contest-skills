#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified single-command PRISMA 2020 systematic review runner (Command 1 of 2).

Executes:
  1. Deterministic deduplication (incl. preprint-vs-published), two-stage screening,
     multi-report study accounting, and PRISMA 2020 flow counts (screen_prisma).
  2. Extraction matrix, RoB2/ROBINS-I/NOS appraisal, meta-analysis (IV FE, Cochran Q,
     I^2, DL RE with strict non-pooling of incompatible outcomes) vs narrative synthesis,
     GRADE certainty calibration, and evidence-backlink audit (extract_synthesize).
  3. Dynamic output_contract alignment, verbatim evidence packaging, and calibrated
     honest status assembly (assemble_result).

Usage:
  python3 -B -X utf8 /skills/weekly-skill/scripts/run_review.py /app/work/review_input.json --case /input/case.json --out /app/output/result.json
"""

import argparse
import os
import sys

sys.dont_write_bytecode = True

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from assemble_result import assemble  # noqa: E402
from common import configure_stdio, is_non_empty_str, load_json, write_json  # noqa: E402
from extract_synthesize import run_extract_synthesize  # noqa: E402
from screen_prisma import run_screening  # noqa: E402


def _enrich_from_case(payload, case_data):
    """Schema-agnostically backfill case_id and research_question from case.json if omitted."""
    enriched = dict(payload)
    if not isinstance(case_data, dict):
        return enriched
    if not is_non_empty_str(enriched.get("case_id")):
        cid = case_data.get("case_id") or case_data.get("id")
        if is_non_empty_str(cid):
            enriched["case_id"] = cid.strip()
    if not is_non_empty_str(enriched.get("research_question")):
        for key in ("research_question", "question", "prompt", "objective", "title"):
            val = case_data.get(key)
            if is_non_empty_str(val):
                enriched["research_question"] = val.strip()
                break
    return enriched


def run_review(payload, case_data=None, auto_apply_rules=False):
    """Run the full systematic review pipeline end-to-end and return (screen, synthesis, result)."""
    if not isinstance(payload, dict):
        raise ValueError("Input review payload must be a JSON object")
    if case_data is not None and not isinstance(case_data, dict):
        raise ValueError("case.json must be a JSON object")

    enriched = _enrich_from_case(payload, case_data)
    screen_data = run_screening(enriched, auto_apply_rules=auto_apply_rules)
    synthesis_data = run_extract_synthesize(enriched, screen_data=screen_data)
    result = assemble(
        screen_data,
        synthesis_data,
        case_data=case_data,
        change_records=enriched.get("change_records"),
        extra_evidence=enriched.get("extra_evidence"),
        contract_fields=enriched.get("contract_fields") or enriched.get("extra_fields"),
    )
    return screen_data, synthesis_data, result


def main(argv=None):
    configure_stdio()
    ap = argparse.ArgumentParser(description="Run full PRISMA 2020 systematic review pipeline")
    ap.add_argument("input_json", help="Structured review_input.json path")
    ap.add_argument("--case", help="Optional /input/case.json path for case_id and output_contract alignment")
    ap.add_argument("--out", required=True, help="Final output /app/output/result.json path")
    ap.add_argument(
        "--auto-apply-rules",
        action="store_true",
        help="Evaluate declarative eligibility rules for records lacking explicit Stage 1 decisions",
    )
    ap.add_argument(
        "--save-intermediates",
        help="Optional directory to also write screen_result.json and synthesis_result.json",
    )
    args = ap.parse_args(argv)
    try:
        payload = load_json(args.input_json)
        case_data = load_json(args.case) if args.case else None
        scr, syn, res = run_review(payload, case_data=case_data, auto_apply_rules=args.auto_apply_rules)
        if args.save_intermediates:
            write_json(os.path.join(args.save_intermediates, "screen_result.json"), scr)
            write_json(os.path.join(args.save_intermediates, "synthesis_result.json"), syn)
        write_json(args.out, res)
    except (OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2

    pf = res["result"]["prisma_flow"]
    pooled = sum(1 for m in res["result"].get("meta_analysis", []) if m.get("pooling_decision") == "pooled")
    print(
        "REVIEW_OK: case_id=%s status=%s identified=%d dup=%d screened=%d not_retrieved=%d included=%d extracted=%d appraised=%d pooled=%d conflicts=%d claims=%d"
        % (
            res["case_id"],
            res["status"]["code"],
            pf["records_identified"],
            pf["duplicates_removed"],
            pf["records_screened"],
            pf["reports_not_retrieved"],
            pf["studies_included"],
            len(res["result"]["extraction_matrix"]),
            len(res["result"]["quality_appraisal"].get("studies", [])),
            pooled,
            len(res["result"]["conflict_matrix"]),
            len(res["result"]["synthesis"].get("claims", [])),
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
