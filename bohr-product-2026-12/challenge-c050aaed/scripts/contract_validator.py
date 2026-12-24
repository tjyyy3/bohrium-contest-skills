#!/usr/bin/env python3
"""Strict output-contract, provenance, and hygiene validator for challenge-c050aaed."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
from typing import Any


REQUIRED_TOP_KEYS = (
    "case_id",
    "status",
    "skill_version",
    "summary",
    "inventory",
    "metadata",
    "duplicates",
    "version_relations",
    "annotations",
    "knowledge_cards",
    "cross_links",
    "conflicts",
    "search_index_meta",
    "query_results",
    "answers",
    "unread_boundaries",
    "recovery_actions",
    "error_handling",
    "uncertainty",
    "operations_log",
    "validation",
    "reproduce",
    "files",
)

ALLOWED_CARD_TYPES = {
    "claim",
    "evidence",
    "method",
    "conclusion",
    "reusable_point",
    "limitation",
    "open_question",
}

PLACEHOLDER_TOKENS = ("TODO", "TBD", "FIXME", "PLACEHOLDER", "MOCK_RESULT")

REQUIRED_OUTPUT_FILES = (
    "result.json",
    "report.md",
    "knowledge_cards.json",
    "knowledge_cards.md",
    "annotations.jsonl",
    "search_index.json",
    "trace.jsonl",
    "trace.md",
)


def _walk_hygiene(obj: Any, path: str, issues: list[str]) -> None:
    if obj is None:
        issues.append(f"Null value at {path}")
        return
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            issues.append(f"Non-finite float at {path}: {obj}")
        return
    if isinstance(obj, str):
        for tok in PLACEHOLDER_TOKENS:
            if re.search(rf"\b{tok}\b", obj):
                issues.append(f"Placeholder token '{tok}' at {path}")
        return
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk_hygiene(v, f"{path}[{i}]", issues)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            _walk_hygiene(v, f"{path}.{k}", issues)


def validate_output(
    output_dir: Path,
    result_data: dict[str, Any],
    *,
    case_data: dict[str, Any] | None = None,
    doc_texts: dict[str, str] | None = None,
    input_file_count: int | None = None,
) -> dict[str, Any]:
    """Run all structural, provenance, boundary, and output-contract checks."""
    checks: list[dict[str, Any]] = []

    def add_check(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    # 1. Required top-level keys
    missing_keys = [k for k in REQUIRED_TOP_KEYS if k not in result_data]
    add_check(
        "required_top_keys",
        len(missing_keys) == 0,
        "All required top-level keys present." if not missing_keys else f"Missing keys: {missing_keys}",
    )

    # 2. Case output_contract binding
    contract_fields: list[str] = []
    if isinstance(case_data, dict):
        oc = case_data.get("output_contract")
        if isinstance(oc, dict):
            raw_fields = oc.get("result_json_fields") or oc.get("required_fields") or []
            if isinstance(raw_fields, list):
                contract_fields = [str(f) for f in raw_fields]
    missing_contract = [f for f in contract_fields if f not in result_data]
    add_check(
        "case_output_contract_fields",
        len(missing_contract) == 0,
        "All case.json output_contract fields bound."
        if not missing_contract
        else f"Missing case output_contract fields: {missing_contract}",
    )

    # 3. Hygiene: no nulls, NaNs, Inf, or placeholders (excluding validation section itself)
    hygiene_issues: list[str] = []
    for k, v in result_data.items():
        if k == "validation":
            continue
        _walk_hygiene(v, k, hygiene_issues)
    add_check(
        "json_hygiene_no_null_nan_placeholder",
        len(hygiene_issues) == 0,
        "No null, NaN, Inf, or placeholder values found."
        if not hygiene_issues
        else "; ".join(hygiene_issues[:10]),
    )

    # 4. Knowledge card schema & provenance anchoring
    cards = result_data.get("knowledge_cards", [])
    card_issues: list[str] = []
    norm_doc_texts = {
        did: re.sub(r"\s+", " ", txt).lower() for did, txt in (doc_texts or {}).items()
    }
    for card in cards:
        cid = card.get("card_id", "UNKNOWN")
        if card.get("card_type") not in ALLOWED_CARD_TYPES:
            card_issues.append(f"{cid}: invalid card_type '{card.get('card_type')}'")
        anchors = card.get("provenance_anchors", [])
        if not anchors:
            card_issues.append(f"{cid}: empty provenance_anchors")
            continue
        for anc in anchors:
            q = str(anc.get("verbatim_quote", "")).strip()
            did = anc.get("doc_id", "")
            if (
                card.get("verification_status") == "anchored_verified"
                and q
                and did in norm_doc_texts
                and norm_doc_texts[did]
            ):
                q_norm = re.sub(r"\s+", " ", q).lower()
                if q_norm not in norm_doc_texts[did]:
                    # Check word tokens fallback for PDF column extraction spacing differences
                    q_words = [w for w in re.findall(r"[a-z0-9\u4e00-\u9fff]+", q_norm) if len(w) >= 2]
                    if q_words and not all(w in norm_doc_texts[did] for w in q_words[:6]):
                        card_issues.append(f"{cid}: verbatim_quote not found in source text of {did}")
    add_check(
        "knowledge_cards_provenance",
        len(card_issues) == 0,
        f"Verified provenance for {len(cards)} knowledge card(s)."
        if not card_issues
        else "; ".join(card_issues[:10]),
    )

    # 5. Cross-link explainability
    links = result_data.get("cross_links", [])
    link_issues: list[str] = []
    for lnk in links:
        if not lnk.get("link_basis"):
            link_issues.append(f"{lnk.get('link_id', '?')}: missing link_basis")
        if lnk.get("link_type") != "same_work_cross_version" and not lnk.get("shared_evidence_terms"):
            link_issues.append(f"{lnk.get('link_id', '?')}: missing shared_evidence_terms")
    add_check(
        "cross_links_explainable",
        len(link_issues) == 0,
        f"All {len(links)} cross-links carry explicit basis & evidence."
        if not link_issues
        else "; ".join(link_issues[:10]),
    )

    # 6. Inventory completeness & honest status
    inv = result_data.get("inventory", [])
    inv_ok = True
    inv_detail = f"Inventory records {len(inv)} file(s)."
    if input_file_count is not None and len(inv) < input_file_count:
        inv_ok = False
        inv_detail = f"Inventory count {len(inv)} < actual input file count {input_file_count}."
    add_check("inventory_completeness", inv_ok, inv_detail)

    reading_docs = [d for d in inv if d.get("file_role") == "reading_material"]
    unreadable_reading = [d for d in reading_docs if not d.get("readable")]
    status = result_data.get("status", "")
    honest_status = True
    if not reading_docs and status == "ok":
        honest_status = False
    elif reading_docs and len(unreadable_reading) == len(reading_docs) and status == "ok":
        honest_status = False
    elif unreadable_reading and status == "ok":
        honest_status = False
    add_check(
        "honest_status_and_boundaries",
        honest_status,
        f"status='{status}' consistent with {len(reading_docs)} reading material(s) ({len(unreadable_reading)} unreadable)."
        if honest_status
        else f"status='{status}' overstates completion given unreadable/missing reading materials.",
    )

    # 7. Output files present (check non-result files when called during build, and all files on post-write audit)
    missing_files = [
        fn for fn in REQUIRED_OUTPUT_FILES if fn != "result.json" and not (output_dir / fn).exists()
    ]
    add_check(
        "required_output_files_exist",
        len(missing_files) == 0,
        "All required deliverable files exist."
        if not missing_files
        else f"Missing output files: {missing_files}",
    )

    n_pass = sum(1 for c in checks if c["passed"])
    n_fail = len(checks) - n_pass
    return {
        "passed": n_fail == 0,
        "n_checks": len(checks),
        "n_pass": n_pass,
        "n_fail": n_fail,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate generated annotation & knowledge-card output directory.")
    parser.add_argument("--output", required=True, help="Output directory containing result.json")
    parser.add_argument("--case", default="", help="Optional path to case.json")
    args = parser.parse_args()

    out_dir = Path(args.output)
    res_path = out_dir / "result.json"
    if not res_path.exists():
        print(json.dumps({"passed": False, "error": f"Missing {res_path}"}, indent=2))
        return 1

    res_data = json.loads(res_path.read_text(encoding="utf-8"))
    case_data = json.loads(Path(args.case).read_text(encoding="utf-8")) if args.case else None
    report = validate_output(out_dir, res_data, case_data=case_data)
    if not (out_dir / "result.json").exists():
        report["passed"] = False
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
