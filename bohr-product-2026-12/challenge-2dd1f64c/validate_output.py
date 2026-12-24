#!/usr/bin/env python3
"""Strict independent validator for literature-screen-rank outputs.

Usage:
  python -B -X utf8 validate_output.py --dir OUT [--case CASE.json] [--compare-official OFFICIAL.json]
"""
import argparse
import json
import math
import sys
from pathlib import Path

STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
LABELS = {"core_evidence", "method_reference", "pending", "exclude"}
DECISIONS = {"retain", "pending", "exclude"}
RELEVANCE_TIERS = {"direct", "indirect", "uncertain", "irrelevant"}
TRIAGE_BUCKETS = {"auto_retain", "borderline_review", "conflict_adjudication", "insufficient_info", "auto_exclude"}
ORDER = {"core_evidence": 0, "method_reference": 1, "pending": 2, "exclude": 3}

SCRIPT_DIR = Path(__file__).resolve().parent / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import screen as screen_mod  # noqa: E402


def load_json(path, errors):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"cannot read {path}: {exc}")
        return None


def is_finite_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def check_no_nonfinite(obj, path_prefix, errors):
    if isinstance(obj, float):
        if not math.isfinite(obj):
            errors.append(f"non-finite float at {path_prefix}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            check_no_nonfinite(v, f"{path_prefix}.{k}", errors)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            check_no_nonfinite(v, f"{path_prefix}[{i}]", errors)


def validate(directory, case_path=None):
    d = Path(directory)
    errors, warnings = [], []
    result = load_json(d / "result.json", errors)
    if not isinstance(result, dict):
        return {"valid": False, "errors": errors, "warnings": warnings}

    check_no_nonfinite(result, "result", errors)

    # Top-level contract checks
    if not isinstance(result.get("case_id"), str) or not result.get("case_id"):
        errors.append("case_id missing or empty")
    if result.get("status") not in STATUSES:
        errors.append(f"invalid status: {result.get('status')!r}")
    if not isinstance(result.get("status_reason"), str) or not result["status_reason"].strip():
        errors.append("status_reason missing or empty")
    for k in ("claims", "uncertainties", "sources", "errors"):
        if not isinstance(result.get(k), list):
            errors.append(f"top-level {k} missing or not a list")
    if isinstance(result.get("claims"), list):
        if not result["claims"]:
            errors.append("claims must be non-empty")
        for c in result["claims"]:
            if not isinstance(c, dict) or not all(k in c for k in ("id", "text", "evidence", "location")):
                errors.append(f"malformed claim: {c!r}")
    if isinstance(result.get("sources"), list) and not result["sources"]:
        errors.append("sources must be non-empty")

    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result.result missing or not dict")
        return {"valid": False, "errors": errors, "warnings": warnings}

    required_res_keys = (
        "query", "total_input_candidates", "unique_canonical_count", "merged_duplicate_count",
        "skipped_malformed_count", "labelled_count", "labels", "decision_counts",
        "relevance_tier_counts", "triage_summary", "criteria_clauses", "ranking_policy",
        "tie_statistics", "cutoff_boundary_ties", "ranked", "human_review_queue",
        "merged", "conflicts", "access_and_scope_limitations", "method_notes",
    )
    for k in required_res_keys:
        if k not in res:
            errors.append(f"result.{k} missing")

    # Coverage arithmetic invariant
    if all(isinstance(res.get(k), int) for k in ("total_input_candidates", "unique_canonical_count", "merged_duplicate_count", "skipped_malformed_count")):
        accounted = res["unique_canonical_count"] + res["merged_duplicate_count"] + res["skipped_malformed_count"]
        if accounted != res["total_input_candidates"]:
            errors.append(
                f"coverage accounting mismatch: unique({res['unique_canonical_count']}) + "
                f"merged({res['merged_duplicate_count']}) + skipped({res['skipped_malformed_count']}) != total({res['total_input_candidates']})"
            )

    # Weights sum check
    rp = res.get("ranking_policy") if isinstance(res.get("ranking_policy"), dict) else {}
    weights = rp.get("weights") if isinstance(rp.get("weights"), dict) else {}
    if weights:
        wsum = sum(float(v) for v in weights.values() if is_finite_num(v))
        if abs(wsum - 100.0) > 0.05:
            errors.append(f"ranking_policy.weights sum={wsum} != 100.0")

    ranked = res.get("ranked") if isinstance(res.get("ranked"), list) else []
    if res.get("labelled_count") != len(ranked):
        errors.append(f"result.labelled_count ({res.get('labelled_count')}) != len(result.ranked) ({len(ranked)})")

    expected_clause_ids = []
    cc = res.get("criteria_clauses") if isinstance(res.get("criteria_clauses"), dict) else {}
    for cl in cc.get("inclusion") or []:
        if isinstance(cl, dict) and cl.get("clause_id"):
            expected_clause_ids.append(cl["clause_id"])
    for cl in cc.get("exclusion") or []:
        if isinstance(cl, dict) and cl.get("clause_id"):
            expected_clause_ids.append(cl["clause_id"])
    if cc.get("time_range"):
        expected_clause_ids.append("E_TIME")
    if cc.get("allowed_study_types") or cc.get("excluded_study_types"):
        expected_clause_ids.append("E_STUDY_TYPE")

    counts, dec_counts, rel_counts, tri_counts = {}, {}, {}, {}
    prev_key = None
    seen_ids = set()
    for idx, it in enumerate(ranked, 1):
        rid = it.get("id")
        if not rid or rid in seen_ids:
            errors.append(f"missing or duplicate canonical id in ranked: {rid!r}")
        seen_ids.add(rid)
        req_item_keys = (
            "id", "rank", "competition_rank", "label", "decision", "relevance_tier",
            "triage_bucket", "score", "score_breakdown", "confidence", "confidence_score",
            "clause_evaluations", "rationale", "evidence", "flags", "merged_ids", "needs_human",
        )
        for k in req_item_keys:
            if k not in it:
                errors.append(f"ranked item {rid} missing {k}")
        if it.get("rank") != idx:
            errors.append(f"ranked item {rid} has rank={it.get('rank')} expected {idx}")

        lbl = it.get("label")
        dec = it.get("decision")
        rel = it.get("relevance_tier")
        tri = it.get("triage_bucket")
        if lbl not in LABELS:
            errors.append(f"invalid label for {rid}: {lbl!r}")
        else:
            counts[lbl] = counts.get(lbl, 0) + 1
            expected_dec = "retain" if lbl in ("core_evidence", "method_reference") else lbl
            if dec != expected_dec:
                errors.append(f"decision mismatch for {rid}: label={lbl} decision={dec}")
        if dec in DECISIONS:
            dec_counts[dec] = dec_counts.get(dec, 0) + 1
        else:
            errors.append(f"invalid decision for {rid}: {dec!r}")
        if rel in RELEVANCE_TIERS:
            rel_counts[rel] = rel_counts.get(rel, 0) + 1
        else:
            errors.append(f"invalid relevance_tier for {rid}: {rel!r}")
        if tri in TRIAGE_BUCKETS:
            tri_counts[tri] = tri_counts.get(tri, 0) + 1
        else:
            errors.append(f"invalid triage_bucket for {rid}: {tri!r}")

        # Pending items must always require human review
        if lbl == "pending" and it.get("needs_human") is not True:
            errors.append(f"pending record {rid} must have needs_human=true")
        if "annotator_disagreement" in (it.get("flags") or []) and it.get("needs_human") is not True:
            errors.append(f"annotator_disagreement record {rid} must have needs_human=true")

        # Score & score_breakdown arithmetic verification
        sc = it.get("score")
        if not is_finite_num(sc) or not (0.0 <= float(sc) <= 100.0):
            errors.append(f"invalid score for {rid}: {sc!r}")
        sb = it.get("score_breakdown")
        if isinstance(sb, dict) and isinstance(sb.get("components"), dict):
            comp_sum = 0.0
            for cname, cobj in sb["components"].items():
                if not isinstance(cobj, dict) or not all(is_finite_num(cobj.get(x)) for x in ("subscore", "weight", "contribution")):
                    errors.append(f"malformed score component {cname} for {rid}")
                    continue
                if not (0.0 <= float(cobj["subscore"]) <= 1.0):
                    errors.append(f"subscore out of [0,1] for {rid}.{cname}: {cobj['subscore']}")
                expected_c = round(float(cobj["weight"]) * float(cobj["subscore"]), 4)
                if abs(expected_c - float(cobj["contribution"])) > 0.01:
                    errors.append(f"contribution arithmetic mismatch for {rid}.{cname}: {cobj['contribution']} != {expected_c}")
                comp_sum += float(cobj["contribution"])
            expected_pre = round(min(100.0, max(0.0, comp_sum)), 3)
            if abs(expected_pre - float(sb.get("pre_exclusion_score", -1))) > 0.02:
                errors.append(f"pre_exclusion_score mismatch for {rid}: declared={sb.get('pre_exclusion_score')} computed={expected_pre}")
            expected_final = 0.0 if lbl == "exclude" else expected_pre
            if abs(expected_final - float(sc)) > 0.02:
                errors.append(f"final score mismatch for {rid}: declared={sc} computed={expected_final}")
        else:
            errors.append(f"score_breakdown missing/malformed for {rid}")

        # Clause ledger completeness
        ce_list = it.get("clause_evaluations") if isinstance(it.get("clause_evaluations"), list) else []
        ce_ids = {c.get("clause_id") for c in ce_list if isinstance(c, dict)}
        for ecid in expected_clause_ids:
            if ecid not in ce_ids:
                errors.append(f"clause ledger for {rid} missing clause {ecid}")

        # Verbatim evidence structure & offset verification against item title (and case raw text when available)
        for ev in it.get("evidence") or []:
            if not isinstance(ev, dict):
                errors.append(f"evidence not dict for {rid}")
                continue
            for ek in ("field", "quote", "char_start", "char_end", "verbatim_verified"):
                if ek not in ev:
                    errors.append(f"evidence missing {ek} for {rid}")
            if ev.get("verbatim_verified") is not True:
                errors.append(f"unverified quote present in evidence for {rid}: {ev.get('quote')!r}")
            if ev.get("field") == "title" and isinstance(it.get("title"), str):
                cs, ce = ev.get("char_start"), ev.get("char_end")
                if isinstance(cs, int) and isinstance(ce, int):
                    if it["title"][cs:ce] != ev.get("quote"):
                        errors.append(f"title verbatim offset mismatch for {rid}: slice={it['title'][cs:ce]!r} quote={ev.get('quote')!r}")

        # Strict 7-level sort monotonicity
        cur_key = (
            ORDER.get(lbl, 9),
            -round(float(sc or 0.0), 4),
            -int(it.get("inclusion_matched_count", 0)),
            -int(it.get("abstract_evidence_count", 0)),
            -round(float(it.get("confidence_score", 0.0)), 4),
            -(it["year"] if it.get("year") is not None else -1),
            str(rid),
        )
        if prev_key is not None and cur_key < prev_key:
            errors.append(f"ranked sort monotonicity violated at {rid} (rank {idx})")
        prev_key = cur_key

    if res.get("labels") != counts:
        errors.append(f"labels mismatch: declared={res.get('labels')} counted={counts}")
    if res.get("decision_counts") != dec_counts:
        errors.append(f"decision_counts mismatch: declared={res.get('decision_counts')} counted={dec_counts}")
    if res.get("relevance_tier_counts") != rel_counts:
        errors.append(f"relevance_tier_counts mismatch: declared={res.get('relevance_tier_counts')} counted={rel_counts}")
    if res.get("triage_summary") != tri_counts:
        errors.append(f"triage_summary mismatch: declared={res.get('triage_summary')} counted={tri_counts}")

    # Check human_review_queue consistency
    hrq = res.get("human_review_queue") if isinstance(res.get("human_review_queue"), list) else []
    hrq_ids = [h.get("id") for h in hrq if isinstance(h, dict)]
    expected_hrq_ids = [it["id"] for it in ranked if it.get("needs_human")]
    if hrq_ids != expected_hrq_ids:
        errors.append(f"human_review_queue ids mismatch: declared={hrq_ids} expected={expected_hrq_ids}")

    # Artifact consistency: screened.json and screening_report.md
    screened = load_json(d / "screened.json", errors)
    if isinstance(screened, dict) and screened != res:
        errors.append("screened.json differs from result.result")
    report_path = d / "screening_report.md"
    if not report_path.exists() or not report_path.read_text(encoding="utf-8").strip():
        errors.append("screening_report.md missing or empty")

    # Optional cross-check against original case.json (dynamic output_contract + raw abstract verbatim check)
    if case_path:
        case = load_json(case_path, errors)
        if isinstance(case, dict):
            req_contract_fields = screen_mod.contract_field_names(case.get("output_contract"))
            for f in req_contract_fields:
                if f not in result:
                    errors.append(f"dynamic output_contract field missing at top level: {f}")
            # Re-verify every abstract/title quote directly against merged canonical source text
            tmp_err, tmp_lim, tmp_src = [], [], []
            raw_cands = screen_mod.collect_raw_candidates(case, case_path, tmp_err, tmp_lim, tmp_src)
            canonical, _, _ = screen_mod.merge_duplicates(raw_cands, tmp_err)
            raw_by_id = {str(r["id"]): r for r in canonical}
            for it in ranked:
                src_rec = raw_by_id.get(it["id"])
                if not src_rec:
                    continue
                for ev in it.get("evidence") or []:
                    fld = ev.get("field")
                    if fld in ("title", "abstract"):
                        raw_txt = str(src_rec.get(fld) or "")
                        cs, ce = ev.get("char_start"), ev.get("char_end")
                        if not (isinstance(cs, int) and isinstance(ce, int) and raw_txt[cs:ce] == ev.get("quote")):
                            errors.append(f"source-level verbatim check failed for {it['id']}.{fld}: quote={ev.get('quote')!r}")

    return {"valid": not errors, "errors": errors, "warnings": warnings}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate literature-screen-rank output directory")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--case", help="Optional original case.json for dynamic output_contract and verbatim source audit")
    ap.add_argument("--compare-official", help="Optional official reference output schema JSON")
    args = ap.parse_args(argv)
    rep = validate(args.dir, case_path=args.case)
    if args.compare_official:
        errs = []
        official = load_json(args.compare_official, errs)
        rep["errors"].extend(errs)
        if isinstance(official, dict):
            res = load_json(Path(args.dir) / "result.json", []) or {}
            for k in official:
                if k not in res and k != "case_id":
                    rep["errors"].append(f"official output field missing in result: {k}")
            rep["valid"] = not rep["errors"]
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
