#!/usr/bin/env python3
"""Validate /app/output/result.json against output_contract, finite JSON, abstention rules, and verbatim quotes."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    ABSTENTION_MARKERS,
    PLACEHOLDER_STRINGS,
    VALID_BIAS_LABELS,
    find_non_finite,
    load_json_safe,
    parse_output_contract,
    scan_for_secrets,
    verify_quote_in_text,
)


def _is_placeholder(val: Any) -> bool:
    if isinstance(val, str):
        low = val.strip().lower()
        if low in PLACEHOLDER_STRINGS or "待llm核验" in val:
            return True
    return False


def _scan_placeholders(obj: Any, path: str = "$") -> List[str]:
    hits: List[str] = []
    if _is_placeholder(obj):
        hits.append(f"{path}={obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(_scan_placeholders(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_scan_placeholders(v, f"{path}[{i}]"))
    return hits


def validate_result(
    result_path: Path,
    case_path: Optional[Path] = None,
    intake_path: Optional[Path] = None,
    strict_quotes: bool = True,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    quote_checks: Dict[str, Any] = {
        "checked": 0,
        "matched_exact": 0,
        "matched_normalized": 0,
        "unmatched": 0,
        "details": [],
    }

    if not result_path.exists():
        return {
            "ok": False,
            "errors": [f"Result file does not exist: {result_path}"],
            "warnings": warnings,
            "quote_checks": quote_checks,
        }

    result_data, err = load_json_safe(result_path)
    if err:
        return {
            "ok": False,
            "errors": [err],
            "warnings": warnings,
            "quote_checks": quote_checks,
        }

    if not isinstance(result_data, dict):
        return {
            "ok": False,
            "errors": ["Top-level result.json must be a JSON object."],
            "warnings": warnings,
            "quote_checks": quote_checks,
        }

    # 1. Finite JSON check
    non_finite = find_non_finite(result_data)
    if non_finite:
        errors.append(f"Non-finite numeric values (NaN/Inf) found at: {', '.join(non_finite)}")

    # 2. Secret scan
    secret_hits = scan_for_secrets(result_data)
    if secret_hits:
        errors.append("Potential credential/API key pattern detected in result.json.")

    # 3. Placeholder scan
    ph_hits = _scan_placeholders(result_data)
    if ph_hits:
        errors.append(f"Unresolved scaffold placeholders found: {', '.join(ph_hits[:5])}")

    # 4. Case contract & case_id check
    case_data: Dict[str, Any] = {}
    if case_path and case_path.exists():
        cdata, cerr = load_json_safe(case_path)
        if cerr:
            warnings.append(f"Could not parse case.json for contract check: {cerr}")
        elif isinstance(cdata, dict):
            case_data = cdata

    expected_case_id = case_data.get("case_id") or case_data.get("id")
    if expected_case_id is not None:
        if result_data.get("case_id") != str(expected_case_id):
            errors.append(
                f"case_id mismatch: expected {expected_case_id!r}, got {result_data.get('case_id')!r}"
            )
    elif "case_id" not in result_data or not str(result_data.get("case_id") or "").strip():
        errors.append("Missing non-empty 'case_id' field.")

    contract_info = parse_output_contract(case_data)
    for req_field in contract_info.get("required") or []:
        if req_field not in result_data or result_data[req_field] is None:
            errors.append(f"Missing required output_contract field: '{req_field}'")

    # 5. Core Harbor accountability fields
    for acct_field in ("status", "sources", "uncertainty"):
        if acct_field not in result_data or result_data[acct_field] is None:
            errors.append(f"Missing required accountability field: '{acct_field}'")
    if "change_records" not in result_data:
        warnings.append("Recommended field 'change_records' is absent.")

    # 6. Load intake bundle for quote & completeness grounding
    doc_texts: Dict[str, str] = {}
    doc_ft_status: Dict[str, str] = {}
    all_texts: List[str] = []
    if intake_path and intake_path.exists():
        idata, ierr = load_json_safe(intake_path)
        if ierr:
            warnings.append(f"Could not load intake_bundle.json: {ierr}")
        elif isinstance(idata, dict):
            for d in idata.get("documents") or []:
                if isinstance(d, dict):
                    did = str(d.get("doc_id") or "")
                    txt = str(d.get("raw_text_for_verification") or "")
                    if did:
                        doc_texts[did] = txt
                        doc_ft_status[did] = str(d.get("fulltext_status") or "")
                    if d.get("source_path"):
                        doc_texts[str(d["source_path"])] = txt
                    if txt:
                        all_texts.append(txt)

    combined_all_text = "\n\n".join(all_texts)

    # 7. Audit quality appraisals (checking multiple possible container field names)
    appraisals_list: List[Dict[str, Any]] = []
    for key in ("quality_appraisals", "appraisals", "quality_evaluation", "evidence_records"):
        val = result_data.get(key)
        if isinstance(val, list):
            appraisals_list.extend(x for x in val if isinstance(x, dict))

    if isinstance(result_data.get("evaluation_table"), list):
        appraisals_list.append(
            {
                "doc_id": result_data.get("doc_id") or "",
                "overall_grade": result_data.get("overall_grade"),
                "evaluation_table": result_data["evaluation_table"],
            }
        )

    for ap in appraisals_list:
        did = str(ap.get("doc_id") or "")
        ft_st = str(ap.get("fulltext_status") or doc_ft_status.get(did) or "")
        overall = str(ap.get("overall_grade") or "")

        if ft_st in ("abstract_only", "metadata_only", "ocr_required_or_empty", "unreadable_pdf"):
            if overall == "high_quality_low_risk":
                errors.append(
                    f"Document {did or '<unknown>'} has fulltext_status='{ft_st}' but claims overall_grade='high_quality_low_risk'; must cap or abstain."
                )

        rows = ap.get("evaluation_table")
        if not isinstance(rows, list):
            continue

        dims_seen = set()
        for ridx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            dim = str(row.get("dimension") or "").strip()
            if dim:
                dims_seen.add(dim)
            cp_id = str(row.get("checkpoint_id") or f"row_{ridx}")
            judgment = str(row.get("judgment") or "").strip()
            risk = str(row.get("bias_or_risk_level") or "").strip()

            if risk and risk not in VALID_BIAS_LABELS:
                warnings.append(f"{did}:{cp_id} uses non-standard bias_or_risk_level '{risk}'.")

            is_abstained = (
                judgment.lower() in ABSTENTION_MARKERS
                or risk.lower() in ABSTENTION_MARKERS
                or "证据不足" in judgment
                or "不可评价" in judgment
            )
            quote = row.get("evidence_quote") or row.get("quote")

            if not is_abstained and (not quote or not str(quote).strip()):
                errors.append(
                    f"{did}:{cp_id} states judgment '{judgment}' without verbatim evidence_quote or abstention (证据不足)."
                )
            elif quote and isinstance(quote, str) and quote.strip():
                loc = row.get("evidence_location") or {}
                src_ref = loc.get("source_path") if isinstance(loc, dict) else None
                target_text = (
                    doc_texts.get(did)
                    or (doc_texts.get(str(src_ref)) if src_ref else None)
                    or combined_all_text
                )
                if target_text:
                    quote_checks["checked"] += 1
                    vres = verify_quote_in_text(quote, target_text)
                    if vres["matched"]:
                        if vres["match_type"] == "exact":
                            quote_checks["matched_exact"] += 1
                        else:
                            quote_checks["matched_normalized"] += 1
                    else:
                        quote_checks["unmatched"] += 1
                        msg = f"Ungrounded quote in {did}:{cp_id}: {quote[:80]!r}"
                        quote_checks["details"].append(msg)
                        if strict_quotes:
                            errors.append(msg)
                        else:
                            warnings.append(msg)

        if rows and len(dims_seen) < 4:
            warnings.append(
                f"Document {did or '<unknown>'} evaluation_table covers {len(dims_seen)} dimension(s) ({sorted(dims_seen)}); expected all 4 (研究设计, 证据充分性, 偏倚风险, 报告完整性)."
            )

    # 8. Check offline boundary honesty
    scope = result_data.get("search_scope")
    if isinstance(scope, dict) and scope.get("live_remote_coverage") is True:
        errors.append("search_scope.live_remote_coverage cannot be true in offline source-bound execution.")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "quote_checks": quote_checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate result.json contract and quote grounding.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json")
    parser.add_argument("--result", default="/app/output/result.json", help="Path to result.json")
    parser.add_argument("--intake", default="/app/work/intake_bundle.json", help="Path to intake_bundle.json")
    parser.add_argument("--allow-unmatched-quotes", action="store_true", help="Downgrade unmatched quotes to warnings")
    args = parser.parse_args()

    report = validate_result(
        result_path=Path(args.result),
        case_path=Path(args.case) if args.case else None,
        intake_path=Path(args.intake) if args.intake else None,
        strict_quotes=not args.allow_unmatched_quotes,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
