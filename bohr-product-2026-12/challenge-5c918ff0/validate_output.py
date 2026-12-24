#!/usr/bin/env python3
"""Validate output of scripts/search_merge.py: python -B validate_output.py --dir OUT [--case CASE.json]"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from search_merge import contract_field_names  # noqa: E402

STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
FIELDS = ("title", "authors", "year", "journal", "doi", "type", "abstract", "url", "identifiers")


def load(path, errors):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"cannot read {path}: {exc}")
        return None


def validate(directory, case_path=None):
    d = Path(directory)
    errors, warnings = [], []
    result = load(d / "result.json", errors)
    if not isinstance(result, dict):
        return {"valid": False, "errors": errors, "warnings": warnings}
    if not isinstance(result.get("case_id"), str) or not result.get("case_id"):
        errors.append("case_id missing")
    if result.get("status") not in STATUSES:
        errors.append(f"invalid status: {result.get('status')!r}")
    if not isinstance(result.get("status_reason"), str):
        errors.append("status_reason missing")

    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result missing")
        res = {}
    for k in ("question", "threshold", "field_priority", "queries", "source_stats", "gaps", "stats", "records", "coverage_analysis"):
        if k not in res:
            errors.append(f"result.{k} missing")

    records = res.get("records") if isinstance(res.get("records"), list) else []
    for rec in records:
        for k in ("id", "merged_from", "fields", "provenance", "conflicts", "dedupe_evidence", "coverage_gaps"):
            if k not in rec:
                errors.append(f"record missing {k}: {rec.get('id')}")
        mf = rec.get("merged_from") or []
        if not isinstance(mf, list) or not mf:
            errors.append(f"record without merged_from: {rec.get('id')}")
            continue
        keys = {(m.get("db"), m.get("index")) for m in mf}
        for m in mf:
            if "db" not in m or "index" not in m or "id" not in m:
                errors.append(f"merged_from entry malformed: {rec.get('id')}")
        f = rec.get("fields") or {}
        for k in FIELDS:
            if k not in f:
                errors.append(f"record fields missing {k}: {rec.get('id')}")
        for field, prov in (rec.get("provenance") or {}).items():
            if prov is None:
                continue
            if not isinstance(prov, dict) or "db" not in prov or "index" not in prov:
                errors.append(f"provenance malformed: {rec.get('id')} {field}")
            elif (prov.get("db"), prov.get("index")) not in keys:
                errors.append(f"provenance points outside merged_from: {rec.get('id')} {field}")
        if len(mf) > 1 and not rec.get("dedupe_evidence"):
            errors.append(f"merged record without dedupe_evidence: {rec.get('id')}")
        for c in rec.get("conflicts") or []:
            if "field" not in c or "values" not in c:
                errors.append(f"conflict malformed: {rec.get('id')}")

    stats = res.get("stats") or {}
    expected = {
        "unique_records": len(records),
        "merged_groups": sum(1 for r in records if len(r.get("merged_from") or []) > 1),
        "gaps": len(res.get("gaps") or []),
        "conflict_records": sum(1 for r in records if r.get("conflicts")),
        "records_total": sum((s.get("records_kept") or 0) for s in (res.get("source_stats") or [])),
        "single_source_records": sum(1 for r in records if len({m.get("db") for m in (r.get("merged_from") or [])}) == 1),
    }
    for k, v in expected.items():
        if stats.get(k) != v:
            errors.append(f"stats.{k} mismatch: declared={stats.get(k)} counted={v}")

    for q in res.get("queries") or []:
        if "db" not in q or "status" not in q:
            errors.append("query entry malformed")

    merged = load(d / "merged.json", errors)
    if isinstance(merged, dict) and merged != res:
        errors.append("merged.json differs from result.result")

    if not isinstance(result.get("claims"), list) or not result["claims"]:
        errors.append("claims missing or empty")
    else:
        for c in result["claims"]:
            for k in ("id", "text", "evidence", "location"):
                if k not in c:
                    errors.append(f"claim missing {k}")
    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties missing")
    if not isinstance(result.get("sources"), list) or not result["sources"]:
        errors.append("sources missing")
    if not isinstance(result.get("errors"), list):
        errors.append("errors missing")

    if case_path:
        case = load(case_path, errors)
        if isinstance(case, dict):
            expected_cid = case.get("case_id") or case.get("id") or Path(case_path).stem
            if result.get("case_id") != expected_cid:
                errors.append(f"case_id mismatch: got={result.get('case_id')!r} expected={expected_cid!r}")
            for fname in contract_field_names(case.get("output_contract")):
                if fname not in result:
                    errors.append(f"output_contract field missing from result.json: {fname}")

    return {"valid": not errors, "errors": errors, "warnings": warnings}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--case")
    ap.add_argument("--compare-official")
    args = ap.parse_args(argv)
    rep = validate(args.dir, case_path=args.case)
    if args.compare_official:
        errors = []
        official = load(args.compare_official, errors)
        rep["errors"].extend(errors)
        if isinstance(official, dict):
            result = load(Path(args.dir) / "result.json", []) or {}
            for k in official:
                if k not in result and k != "case_id":
                    rep["errors"].append(f"official output field missing in result: {k}")
            rep["valid"] = not rep["errors"]
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
