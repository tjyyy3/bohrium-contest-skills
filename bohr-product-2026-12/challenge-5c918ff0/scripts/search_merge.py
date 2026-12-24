#!/usr/bin/env python3
"""search_merge.py - multi-database query planning, normalization, dedupe, merge and provenance.

Subcommands:
  run   --case CASE.json --out OUT_DIR
  plan  --case CASE.json --out OUT_DIR
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from db_profiles import audit_queries, check_pagination_truncated, plan_queries  # noqa: E402
from dedupe_merge import (  # noqa: E402
    compute_coverage_analysis,
    compute_incremental_state,
    compute_reference_graph,
    dedupe,
    merge_group,
)
from normalizers import load_sources_from_case, norm_text, normalize_record  # noqa: E402

OK = "ok"
SCHEMA_META_KEYS = {
    "type", "properties", "required", "title", "description", "$schema",
    "additionalProperties", "items", "definitions", "$defs",
}


def contract_field_names(contract):
    """Return the field names declared by case.output_contract (list, dict, or JSON schema)."""
    names = []
    if isinstance(contract, dict):
        if "properties" in contract and isinstance(contract["properties"], dict):
            names.extend(str(k) for k in contract["properties"].keys())
            if isinstance(contract.get("required"), list):
                names.extend(str(k) for k in contract["required"] if isinstance(k, str))
        elif set(contract.keys()) == {"fields"} and isinstance(contract["fields"], (list, dict)):
            return contract_field_names(contract["fields"])
        else:
            for key, val in contract.items():
                if key in SCHEMA_META_KEYS and isinstance(val, (str, bool, list)) and key == "required" and isinstance(val, list):
                    names.extend(str(x) for x in val if isinstance(x, str))
                elif key not in SCHEMA_META_KEYS:
                    names.append(str(key))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str) and item:
                names.append(item)
            elif isinstance(item, dict):
                for k in ("name", "field", "key", "id"):
                    if isinstance(item.get(k), str) and item[k]:
                        names.append(item[k])
                        break
    elif isinstance(contract, str) and contract:
        names = [contract]

    out, seen = [], set()
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def apply_output_contract(result, contract, bindings):
    """Add every output_contract field at top level; unbound fields become null + partial."""
    names = contract_field_names(contract)
    unbound = []
    for name in names:
        if name in result:
            continue
        if name in bindings:
            result[name] = bindings[name]
        else:
            result[name] = None
            unbound.append(name)
    if unbound:
        for name in unbound:
            result["uncertainties"].append({
                "kind": "output_contract_field_unbound",
                "field": name,
                "note": "field required by case but no generator binding known; left null instead of fabricating",
            })
        if result["status"] == "answered":
            result["status"] = "partial"
        note = "some output_contract fields unbound: " + ", ".join(unbound)
        if note not in result["status_reason"]:
            result["status_reason"] = (result["status_reason"] + "; " + note).strip("; ")
    return result


def run_plan(case_path, out_dir):
    case = _load_case(case_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    case_id = case.get("case_id") or case.get("id") or Path(case_path).stem
    plan = plan_queries(case)
    payload = {
        "case_id": case_id,
        "question": case.get("question") or "",
        "query_plan": plan,
    }
    (out / "query_plan.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def _load_case(case_path):
    try:
        case = json.loads(Path(case_path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"error: cannot parse case JSON {case_path}: {exc}")
    if not isinstance(case, dict):
        raise SystemExit("error: case.json must be a JSON object")
    return case


def run_case(case_path, out_dir):
    case = _load_case(case_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    case_id = case.get("case_id") or case.get("id") or Path(case_path).stem
    question = case.get("question") or ""
    field_priority = case.get("field_priority") or []
    source_priority_list = case.get("source_priority") or []
    source_priority = {db: i for i, db in enumerate(source_priority_list)}
    threshold = float(case.get("fuzzy_threshold", 0.85))
    target_databases = case.get("target_databases") or case.get("expected_databases") or case.get("databases_required")

    errors, uncertainties = [], []
    sources = load_sources_from_case(case, case_path, errors)
    records, gaps, queries, source_stats = [], [], [], []

    for src in sources:
        db = src["db"]
        status = str(src.get("status") or "ok").casefold()
        raw_records = src.get("records")
        if raw_records is None:
            raw_records = []
        total_declared = src.get("total")
        q_text = src.get("query")
        q = {
            "db": db,
            "query": q_text,
            "status": status,
            "records_returned": len(raw_records) if isinstance(raw_records, list) else 0,
            "total_declared": total_declared,
            "pagination": src.get("pagination"),
        }
        queries.append(q)
        before = len(records)
        if status != OK:
            gaps.append({
                "db": db,
                "status": status,
                "note": src.get("note") or src.get("error") or "source not available",
            })
        elif not isinstance(raw_records, list):
            errors.append({"code": "records_not_list", "db": db})
            gaps.append({"db": db, "status": "malformed", "note": "records is not a list"})
        else:
            if not raw_records:
                gaps.append({"db": db, "status": "empty", "note": "source returned zero records"})
            else:
                trunc_reasons = check_pagination_truncated(q)
                if trunc_reasons:
                    gaps.append({
                        "db": db,
                        "status": "truncated",
                        "note": "; ".join(trunc_reasons),
                    })
            for ri, rec in enumerate(raw_records):
                if not isinstance(rec, dict):
                    errors.append({"code": "record_not_object", "db": db, "index": ri})
                    continue
                records.append(normalize_record(rec, db, ri, query=q_text))
        source_stats.append({
            "db": db,
            "status": status,
            "records_returned": q["records_returned"],
            "records_kept": len(records) - before,
        })

    for r in records:
        missing = [f for f in ("title", "authors", "year") if not r.get(f)]
        if missing:
            uncertainties.append({
                "kind": "missing_fields",
                "db": r["db"],
                "index": r["index"],
                "id": r["id"],
                "missing": missing,
            })
        if r["encoding_issues"]:
            uncertainties.append({
                "kind": "encoding_anomaly",
                "db": r["db"],
                "index": r["index"],
                "id": r["id"],
                "fields": r["encoding_issues"],
            })

    query_plan = case.get("query_plan")
    if not query_plan and (case.get("keywords") or case.get("target_databases")):
        query_plan = plan_queries(case)
    query_audit = audit_queries(queries, target_databases=target_databases, query_plan=query_plan)
    for qa in query_audit:
        if qa["kind"] == "missing_target_database":
            gaps.append({"db": qa["db"], "status": "missing", "note": qa["note"]})
        elif qa["kind"] in ("syntax_mismatch", "verbatim_cross_db_query"):
            uncertainties.append({"kind": qa["kind"], **{k: v for k, v in qa.items() if k != "kind"}})

    if not records:
        status = "insufficient_evidence"
        reasons = ["no retrievable records from any source"]
    else:
        status = "answered"
        reasons = []
    if gaps:
        reasons.append(f"{len(gaps)} source coverage gap(s)")
        if status == "answered":
            status = "partial"
    if errors:
        reasons.append(f"{len(errors)} malformed record/source item(s) skipped")
        if status == "answered":
            status = "partial"
    if uncertainties:
        reasons.append(f"{len(uncertainties)} uncertainty flag(s) recorded without guessing")
        if status == "answered":
            status = "partial"

    group_list, evidence_map, find, arbitration_queue = dedupe(records, threshold)
    group_list.sort(key=lambda g: min(g))
    merged_results = []
    for idxs in group_list:
        merged = merge_group(idxs, records, field_priority, source_priority)
        root_find = find(idxs[0])
        merged["dedupe_evidence"] = evidence_map.get(root_find, [])
        merged["coverage_gaps"] = [g["db"] for g in gaps]
        merged_results.append(merged)

    merged_results.sort(
        key=lambda m: (-(m["fields"].get("year") or 0), norm_text(m["fields"].get("title")), str(m["id"]))
    )
    seen_ids = {}
    for m in merged_results:
        base_id = str(m["id"])
        if base_id in seen_ids:
            seen_ids[base_id] += 1
            m["id"] = f"{base_id}#{seen_ids[base_id]}"
        else:
            seen_ids[base_id] = 1

    retractions = [
        {"id": m["id"], "title": m["fields"].get("title"), "signals": m["retraction_signals"]}
        for m in merged_results
        if m["is_retracted"]
    ]
    for ret in retractions:
        uncertainties.append({"kind": "retracted_publication", "id": ret["id"], "signals": ret["signals"]})
        if status == "answered":
            status = "partial"
    if retractions:
        reasons.append(f"{len(retractions)} retracted/withdrawn record(s) flagged")

    coverage_analysis = compute_coverage_analysis(
        source_stats, records, merged_results, target_databases=target_databases, query_audit=query_audit
    )
    reference_graph = compute_reference_graph(records, merged_results, find)
    incremental_state = compute_incremental_state(case, merged_results)

    if arbitration_queue:
        uncertainties.append({
            "kind": "arbitration_needed",
            "count": len(arbitration_queue),
            "note": "near-threshold or guarded candidate pairs retained in arbitration_queue for human review",
        })

    stats = {
        "sources_total": len(sources),
        "sources_ok": sum(1 for s in source_stats if s["status"] == OK),
        "records_total": len(records),
        "unique_records": len(merged_results),
        "merged_groups": sum(1 for m in merged_results if len(m["merged_from"]) > 1),
        "single_source_records": coverage_analysis["single_source_count"],
        "gaps": len(gaps),
        "conflict_records": sum(1 for m in merged_results if m["conflicts"]),
        "arbitration_candidates": len(arbitration_queue),
        "retracted_records": len(retractions),
    }

    effective_priority = field_priority or ["doi", "title", "authors", "year", "journal", "type", "abstract"]
    result_inner = {
        "question": question,
        "threshold": threshold,
        "field_priority": effective_priority,
        "queries": queries,
        "query_plan": query_plan,
        "query_audit": query_audit,
        "source_stats": source_stats,
        "gaps": gaps,
        "stats": stats,
        "coverage_analysis": coverage_analysis,
        "arbitration_queue": arbitration_queue,
        "reference_graph": reference_graph,
        "incremental_state": incremental_state,
        "retractions": retractions,
        "records": merged_results,
    }
    result = {
        "case_id": case_id,
        "status": status,
        "status_reason": "; ".join(reasons) if reasons else "all sources ok and merged deterministically",
        "result": result_inner,
        "claims": [
            {
                "id": "c1",
                "text": f"merged {len(records)} record(s) from {stats['sources_total']} source(s) into {len(merged_results)} unique record(s)",
                "evidence": "merged.json#records",
                "location": "merged.json",
            },
            {
                "id": "c2",
                "text": f"{stats['merged_groups']} group(s) deduplicated; {stats['single_source_records']} single-source record(s); {stats['gaps']} coverage gap(s)",
                "evidence": "merged.json#stats",
                "location": "merged.json",
            },
        ],
        "uncertainties": uncertainties + [{"kind": "coverage_gap", "db": g["db"], "status": g["status"]} for g in gaps],
        "sources": [{"kind": "case", "path": str(case_path).replace("\\", "/")}]
                   + [{"kind": "db_response", "db": q["db"], "status": q["status"]} for q in queries],
        "errors": errors,
    }

    risk_flags = [{"code": "coverage_gap", "db": g["db"], "status": g["status"]} for g in gaps]
    for err in errors:
        risk_flags.append({"code": err.get("code", "error"), "db": err.get("db"), "index": err.get("index")})
    if any(isinstance(u, dict) and u.get("kind") == "missing_fields" for u in uncertainties):
        risk_flags.append({"code": "missing_fields"})
    if retractions:
        risk_flags.append({"code": "retracted_publication", "count": len(retractions)})
    if not records:
        risk_flags.append({"code": "no_records"})

    merge_summary = {
        "question": question,
        "threshold": threshold,
        "stats": stats,
        "sources": source_stats,
        "gaps": gaps,
        "conflict_records": stats["conflict_records"],
        "coverage_analysis": coverage_analysis,
    }
    bindings = {
        "merge_summary": merge_summary,
        "search_summary": merge_summary,
        "summary": merge_summary,
        "risk_flags": risk_flags,
        "stats": stats,
        "queries": queries,
        "search_log": queries,
        "query_plan": query_plan,
        "query_audit": query_audit,
        "source_stats": source_stats,
        "sources": source_stats,
        "gaps": gaps,
        "coverage_gaps": gaps,
        "coverage_analysis": coverage_analysis,
        "coverage": coverage_analysis,
        "records": merged_results,
        "merged_records": merged_results,
        "results": merged_results,
        "papers": merged_results,
        "candidates": merged_results,
        "documents": merged_results,
        "merged": merged_results,
        "unique_records": merged_results,
        "provenance": [{"id": m["id"], "provenance": m["provenance"]} for m in merged_results],
        "field_provenance": [{"id": m["id"], "provenance": m["provenance"]} for m in merged_results],
        "conflicts": [{"id": m["id"], "conflicts": m["conflicts"]} for m in merged_results if m["conflicts"]],
        "dedupe_evidence": [{"id": m["id"], "dedupe_evidence": m["dedupe_evidence"]} for m in merged_results if m["dedupe_evidence"]],
        "dedupe_log": [{"id": m["id"], "dedupe_evidence": m["dedupe_evidence"]} for m in merged_results if m["dedupe_evidence"]],
        "arbitration_queue": arbitration_queue,
        "review_queue": arbitration_queue,
        "reference_graph": reference_graph,
        "citation_graph": reference_graph,
        "incremental_state": incremental_state,
        "import_state": incremental_state,
        "retractions": retractions,
        "threshold": threshold,
        "field_priority": effective_priority,
        "question": question,
        "record_count": len(merged_results),
        "evidence": result["claims"],
        "limitations": [u for u in result["uncertainties"]],
    }
    for k, v in result_inner.items():
        bindings.setdefault(k, v)
    apply_output_contract(result, case.get("output_contract"), bindings)

    (out / "merged.json").write_text(json.dumps(result["result"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="multi-database search planner, normalizer, deduper and merger")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd_name in ("run", "plan"):
        p = sub.add_parser(cmd_name)
        p.add_argument("--case", required=True)
        p.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "plan":
        res = run_plan(args.case, args.out)
        print(json.dumps({"case_id": res["case_id"], "planned_databases": len(res["query_plan"])}, ensure_ascii=False))
        return 0
    res = run_case(args.case, args.out)
    print(json.dumps({"case_id": res["case_id"], "status": res["status"], "stats": res["result"]["stats"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
