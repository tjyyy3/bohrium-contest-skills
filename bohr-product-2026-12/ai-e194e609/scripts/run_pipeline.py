"""Unified deterministic CLI pipeline for faithful academic rewriting.

Subcommands:
  extract   - Extract targets, highlights, comments, and read-only context from .docx or input.json
  diagnose  - Detect AI-style features and extract protection anchors per target
  audit     - Compare original vs. rewritten passages and emit validated result.json
  validate  - Validate result.json and/or Skill package hygiene
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from ai_pattern_detector import diagnose_case
from common import load_json_utf8, load_rules, write_json_utf8
from docx_extract import extract_input
from fidelity_auditor import build_audited_result
from validate_output import validate_package, validate_result


def _parse_csv_set(raw: str) -> set[str]:
    return {x.strip() for x in raw.split(",") if x.strip()}


def _parse_csv_list(raw: str) -> list[str] | None:
    items = [x.strip() for x in raw.split(",") if x.strip()]
    return items or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Faithful Academic Rewrite deterministic pipeline.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser("extract", help="Extract manuscript targets and context.")
    p_ext.add_argument("--input", required=True, help="Path to input.json, structured case JSON, or .docx.")
    p_ext.add_argument("--case-id", default=None, help="Optional case_id override.")
    p_ext.add_argument("--out", required=True, help="Path to write extracted_case.json.")

    p_diag = sub.add_parser("diagnose", help="Diagnose AI features and protection anchors.")
    p_diag.add_argument("--extracted", required=True, help="Path to extracted_case.json.")
    p_diag.add_argument("--out", required=True, help="Path to write diagnosis.json.")
    p_diag.add_argument("--rules", default=None, help="Optional custom rules JSON.")
    p_diag.add_argument("--genre", default="general_academic", help="Genre profile.")
    p_diag.add_argument("--language", default="auto", choices=["auto", "zh", "en"], help="Language override.")
    p_diag.add_argument("--no-op-ids", default="", help="Comma-separated target IDs eligible for verbatim keep.")
    p_diag.add_argument("--locked-ids", default="", help="Comma-separated target IDs locked against edits.")

    p_aud = sub.add_parser("audit", help="Audit rewrites and emit validated result.json.")
    p_aud.add_argument("--extracted", required=True, help="Path to extracted_case.json.")
    p_aud.add_argument("--rewrites", required=True, help="Path to rewrites JSON.")
    p_aud.add_argument("--out", required=True, help="Path to write result.json.")
    p_aud.add_argument("--rules", default=None, help="Optional custom rules JSON.")
    p_aud.add_argument("--language", default="auto", choices=["auto", "zh", "en"], help="Language override.")
    p_aud.add_argument("--locked-ids", default="", help="Comma-separated target IDs locked against edits.")
    p_aud.add_argument("--expected-targets", default="", help="Comma-separated expected target IDs.")

    p_val = sub.add_parser("validate", help="Validate result.json and/or package hygiene.")
    p_val.add_argument("--result", default=None, help="Path to result.json.")
    p_val.add_argument("--case-id", default=None, help="Expected case_id.")
    p_val.add_argument("--expected-targets", default="", help="Comma-separated expected target IDs.")
    p_val.add_argument("--check-package", default=None, help="Path to Skill package root.")

    args = parser.parse_args(argv)

    try:
        if args.command == "extract":
            extracted = extract_input(Path(args.input), case_id=args.case_id)
            write_json_utf8(Path(args.out), extracted)
            print(f"EXTRACTED: case_id={extracted['case_id']} targets={len(extracted['targets'])} status={extracted['extraction_status']}")
            return 0

        if args.command == "diagnose":
            extracted = load_json_utf8(Path(args.extracted))
            rules = load_rules(Path(args.rules) if args.rules else None)
            diag = diagnose_case(
                extracted=extracted,
                rules=rules,
                genre=args.genre,
                language=args.language,
                no_op_ids=_parse_csv_set(args.no_op_ids),
                locked_ids=_parse_csv_set(args.locked_ids),
            )
            write_json_utf8(Path(args.out), diag)
            print(f"DIAGNOSED: case_id={diag['case_id']} targets={diag['target_count']}")
            return 0

        if args.command == "audit":
            extracted = load_json_utf8(Path(args.extracted))
            rewrites = load_json_utf8(Path(args.rewrites))
            rules = load_rules(Path(args.rules) if args.rules else None)
            expected = _parse_csv_list(args.expected_targets)
            result = build_audited_result(
                extracted=extracted,
                rewrites_payload=rewrites,
                rules=rules,
                language=args.language,
                locked_ids=_parse_csv_set(args.locked_ids),
                expected_targets=expected,
            )
            write_json_utf8(Path(args.out), result)
            errs, warns = validate_result(
                result,
                expected_case_id=result["case_id"],
                expected_targets=expected,
                rules_path=Path(args.rules) if args.rules else None,
            )
            print(f"AUDITED: case_id={result['case_id']} status={result['status']} errors={len(errs)} warnings={len(warns)}")
            for e in errs:
                print(f"  ERROR: {e}")
            return 1 if errs else 0

        if args.command == "validate":
            rc = 0
            if args.result:
                payload = load_json_utf8(Path(args.result))
                errs, warns = validate_result(
                    payload,
                    expected_case_id=args.case_id,
                    expected_targets=_parse_csv_list(args.expected_targets),
                )
                print(f"RESULT_VALIDATION: {'VALID' if not errs else 'INVALID'} ({len(errs)} errors, {len(warns)} warnings)")
                for e in errs:
                    print(f"  ERROR: {e}")
                if errs:
                    rc = 1
            if args.check_package:
                errs, warns, stats = validate_package(Path(args.check_package))
                print(
                    f"PACKAGE_HYGIENE: {'VALID' if not errs else 'INVALID'} "
                    f"(files={stats.get('file_count', 0)}, bytes={stats.get('total_bytes', 0)}, "
                    f"{len(errs)} errors, {len(warns)} warnings)"
                )
                for e in errs:
                    print(f"  ERROR: {e}")
                if errs:
                    rc = 1
            return rc

    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
