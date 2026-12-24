#!/usr/bin/env python3
"""Strict output-contract, dynamic JSON Schema / nested-path, provenance,
quote-vs-commentary separation, finite-JSON, and honest-status validator
for challenge-c050aaed.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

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
    "thematic_synthesis",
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

ALLOWED_CONTENT_ROLES = {
    "quote_only",
    "commentary_only",
    "quote_with_commentary",
    "marker_only",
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


def extract_output_contract_specs(case_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Extract required field specs (including nested dotted paths and JSON Schema
    properties/required/type) from arbitrary unseen case.json output_contract layouts.
    Each spec is {"path": "a.b", "expected_type": str | ""}.
    """
    if not isinstance(case_data, dict):
        return []

    oc = case_data.get("output_contract")
    if oc is None and isinstance(case_data.get("evaluation"), dict):
        oc = case_data["evaluation"].get("output_contract")
    if oc is None and isinstance(case_data.get("task"), dict):
        oc = case_data["task"].get("output_contract")
    if not isinstance(oc, dict):
        return []

    specs: dict[str, str] = {}

    def _add(path: str, etype: str = "") -> None:
        p = path.strip().strip(".")
        if not p:
            return
        if p not in specs or (not specs[p] and etype):
            specs[p] = etype

    def _walk_schema(schema: dict[str, Any], prefix: str = "") -> None:
        props = schema.get("properties")
        req = schema.get("required")
        if isinstance(req, list):
            for r in req:
                if isinstance(r, str):
                    full = f"{prefix}.{r}" if prefix else r
                    etype = ""
                    if isinstance(props, dict) and isinstance(props.get(r), dict):
                        raw_t = props[r].get("type", "")
                        etype = raw_t[0] if isinstance(raw_t, list) and raw_t else str(raw_t)
                    _add(full, etype)
        if isinstance(props, dict):
            for pname, pdef in props.items():
                full = f"{prefix}.{pname}" if prefix else str(pname)
                if isinstance(pdef, dict):
                    raw_t = pdef.get("type", "")
                    etype = raw_t[0] if isinstance(raw_t, list) and raw_t else str(raw_t)
                    _add(full, etype)
                    if isinstance(pdef.get("properties"), dict) or isinstance(pdef.get("required"), list):
                        _walk_schema(pdef, full)

    # 1. Flat/list field declarations
    for key in ("result_json_fields", "required_fields", "fields"):
        val = oc.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    _add(item)
                elif isinstance(item, dict):
                    fname = str(item.get("name") or item.get("field") or item.get("path") or "")
                    etype = str(item.get("type") or "")
                    _add(fname, etype)
        elif isinstance(val, dict):
            for fname, fdef in val.items():
                etype = str(fdef.get("type", "")) if isinstance(fdef, dict) else (str(fdef) if isinstance(fdef, str) else "")
                _add(str(fname), etype)

    # 2. JSON Schema declarations at root or nested containers
    _walk_schema(oc)
    for subkey in ("schema", "result_json", "result_schema", "json_schema"):
        sub = oc.get(subkey)
        if isinstance(sub, dict):
            _walk_schema(sub)

    return [{"path": p, "expected_type": t} for p, t in specs.items()]


def resolve_nested_path(data: dict[str, Any], dotted_path: str) -> tuple[bool, Any]:
    cur: Any = data
    for part in dotted_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _matches_json_type(val: Any, expected_type: str) -> bool:
    if not expected_type:
        return True
    et = expected_type.lower()
    if et == "object":
        return isinstance(val, dict)
    if et == "array":
        return isinstance(val, list)
    if et == "string":
        return isinstance(val, str)
    if et == "boolean":
        return isinstance(val, bool)
    if et == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if et == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))
    return True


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
    """Run all structural, dynamic output_contract, provenance, separation,
    finite-JSON, and honest-status checks.
    """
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

    # 2. Dynamic case.json output_contract binding (flat + JSON Schema + nested paths + types)
    specs = extract_output_contract_specs(case_data)
    contract_issues: list[str] = []
    for sp in specs:
        found, val = resolve_nested_path(result_data, sp["path"])
        if not found:
            contract_issues.append(f"Missing contract path '{sp['path']}'")
        elif sp["expected_type"] and not _matches_json_type(val, sp["expected_type"]):
            contract_issues.append(
                f"Contract path '{sp['path']}' expected type '{sp['expected_type']}', got {type(val).__name__}"
            )
    add_check(
        "case_output_contract_fields",
        len(contract_issues) == 0,
        f"All {len(specs)} case.json output_contract path(s) bound with valid types."
        if not contract_issues
        else "; ".join(contract_issues[:10]),
    )

    # 3. Hygiene: strict finite JSON (no nulls, NaNs, Inf, or placeholders)
    hygiene_issues: list[str] = []
    for k, v in result_data.items():
        if k == "validation":
            continue
        _walk_hygiene(v, k, hygiene_issues)
    try:
        json.dumps(
            {k: v for k, v in result_data.items() if k != "validation"},
            ensure_ascii=False,
            allow_nan=False,
        )
    except (ValueError, TypeError) as exc:
        hygiene_issues.append(f"Strict JSON serialization error: {exc}")
    add_check(
        "json_hygiene_no_null_nan_placeholder",
        len(hygiene_issues) == 0,
        "Strict finite JSON verified (no null, NaN, Inf, or placeholders)."
        if not hygiene_issues
        else "; ".join(hygiene_issues[:10]),
    )

    # 4. Knowledge card provenance & strict quote-vs-commentary separation
    cards = result_data.get("knowledge_cards", [])
    card_issues: list[str] = []
    norm_doc_texts = {
        did: re.sub(r"\s+", " ", txt).lower() for did, txt in (doc_texts or {}).items()
    }
    for card in cards:
        cid = card.get("card_id", "UNKNOWN")
        if card.get("card_type") not in ALLOWED_CARD_TYPES:
            card_issues.append(f"{cid}: invalid card_type '{card.get('card_type')}'")
        crole = card.get("content_role", "")
        if crole and crole not in ALLOWED_CONTENT_ROLES:
            card_issues.append(f"{cid}: invalid content_role '{crole}'")
        if crole == "commentary_only" and card.get("verbatim_quotes"):
            card_issues.append(f"{cid}: commentary_only card must not populate verbatim_quotes")
        if crole == "quote_only" and card.get("reader_commentary"):
            card_issues.append(f"{cid}: quote_only card must not populate reader_commentary")

        anchors = card.get("provenance_anchors", [])
        if not anchors:
            card_issues.append(f"{cid}: empty provenance_anchors")
            continue
        for anc in anchors:
            q = str(anc.get("verbatim_quote", "")).strip()
            comm = str(anc.get("reader_commentary", "")).strip()
            did = anc.get("doc_id", "")
            if card.get("verification_status") == "anchored_verified" and did in norm_doc_texts and norm_doc_texts[did]:
                check_text = q if q else comm
                if check_text:
                    t_norm = re.sub(r"\s+", " ", check_text).lower()
                    if t_norm not in norm_doc_texts[did]:
                        t_words = [w for w in re.findall(r"[a-z0-9\u4e00-\u9fff]+", t_norm) if len(w) >= 2]
                        if t_words and not all(w in norm_doc_texts[did] for w in t_words[:6]):
                            card_issues.append(f"{cid}: anchored excerpt not found in source text of {did}")
    add_check(
        "knowledge_cards_provenance",
        len(card_issues) == 0,
        f"Verified provenance and quote/commentary separation for {len(cards)} card(s)."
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

    # 6. Inventory completeness & honest status calibration
    inv = result_data.get("inventory", [])
    inv_ok = True
    inv_detail = f"Inventory records {len(inv)} file(s)."
    if input_file_count is not None and len(inv) < input_file_count:
        inv_ok = False
        inv_detail = f"Inventory count {len(inv)} < actual input file count {input_file_count}."
    add_check("inventory_completeness", inv_ok, inv_detail)

    reading_docs = [
        d
        for d in inv
        if d.get("file_role") == "reading_material"
        or (d.get("file_role") == "admin_metadata" and d.get("has_embedded_annotations"))
    ]
    unreadable_reading = [d for d in reading_docs if not d.get("readable")]
    partial_boundaries = [
        b for b in result_data.get("unread_boundaries", []) if b.get("unparsed_or_unread_units")
    ]
    all_errors = result_data.get("error_handling", [])
    status = result_data.get("status", "")
    honest_status = status in ("ok", "partial", "failed")
    if not reading_docs and status != "failed":
        honest_status = False
    elif reading_docs and len(unreadable_reading) == len(reading_docs) and status != "failed":
        honest_status = False
    elif (unreadable_reading or partial_boundaries or all_errors) and status == "ok":
        honest_status = False
    add_check(
        "honest_status_and_boundaries",
        honest_status,
        f"status='{status}' calibrated honestly against {len(reading_docs)} reading doc(s), "
        f"{len(unreadable_reading)} unreadable, {len(partial_boundaries)} partial boundaries, {len(all_errors)} error(s)."
        if honest_status
        else f"status='{status}' misstates completion given unreadable/missing materials or unread boundaries.",
    )

    # 7. Required deliverable files present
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
        print(json.dumps({"passed": False, "error": f"Missing {res_path}"}, indent=2, allow_nan=False))
        return 1

    try:
        res_data = json.loads(res_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"passed": False, "error": f"Invalid result.json: {exc}"}, indent=2, allow_nan=False))
        return 1

    case_data = None
    if args.case and Path(args.case).exists():
        try:
            case_data = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            case_data = None

    report = validate_output(out_dir, res_data, case_data=case_data)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
