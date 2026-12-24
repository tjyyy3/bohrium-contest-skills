#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_output.py — 校验 patent_search.py 生成的 result.json（纯标准库）。

用法:
  python -B validate_output.py --result result.json [--input case.json] [--input-dir DIR] [--strict]

退出码: 0 校验通过; 1 存在 error（或 strict 下存在 warning）; 2 参数/文件错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import patent_search as ps  # noqa: E402

STATUSES = ps.STATUSES
REQUIRED_TOP = ["case_id", "status", "result", "sources", "uncertainties", "change_records",
                "output_contract_fields", "output_contract_unbound", "queries", "families",
                "candidates", "legal_status_checks", "coverage", "limitations", "summary",
                "counts", "gaps"]
EVIDENCE_FIELDS = {"title", "abstract", "claims", "text", "ipc", "cpc", "assignee", "inventors", "keywords"}


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip().lower()


def _check_source_location(chk, loc, ctx: str):
    if not isinstance(loc, dict):
        chk(False, "%s source_location must be object" % ctx)
        return
    chk(isinstance(loc.get("material_id"), str) and bool(loc.get("material_id")),
        "%s source_location material_id missing" % ctx)
    page = loc.get("page")
    cs = loc.get("char_start")
    ce = loc.get("char_end")
    chk(isinstance(page, int) and page >= 1, "%s source_location page invalid: %r" % (ctx, page))
    chk(isinstance(cs, int) and cs >= 0, "%s source_location char_start invalid: %r" % (ctx, cs))
    chk(isinstance(ce, int) and isinstance(cs, int) and ce >= cs,
        "%s source_location char_end invalid: %r" % (ctx, ce))


def validate(result_path: Path, input_path: Path | None, input_dir: Path | None, strict: bool):
    errors, warnings = [], []
    checks = 0

    def chk(cond, msg, warn=False):
        nonlocal checks
        checks += 1
        if not cond:
            (warnings if warn else errors).append(msg)
        return cond

    try:
        result = json.loads(result_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        errors.append("result_not_found: %s" % result_path)
        return {"valid": False, "errors": errors, "warnings": warnings, "checks": checks}
    except Exception as exc:  # noqa: BLE001
        errors.append("result_invalid_json: %s" % str(exc)[:160])
        return {"valid": False, "errors": errors, "warnings": warnings, "checks": checks}
    if not isinstance(result, dict):
        errors.append("result_root_not_object: %s" % type(result).__name__)
        return {"valid": False, "errors": errors, "warnings": warnings, "checks": checks}

    for k in REQUIRED_TOP:
        chk(k in result, "missing_top_level: %s" % k)
    chk(isinstance(result.get("case_id"), str) and (bool(result.get("case_id")) or result.get("status") == "input_error"),
        "case_id must be non-empty string")
    status = result.get("status")
    chk(status in STATUSES, "invalid_status: %r" % (status,))
    for k in ("result", "counts"):
        chk(isinstance(result.get(k), dict), "%s must be object" % k)
    for k in ("sources", "uncertainties", "change_records", "output_contract_fields",
              "output_contract_unbound", "queries", "families", "candidates",
              "legal_status_checks", "coverage", "limitations", "gaps"):
        chk(isinstance(result.get(k), list), "%s must be list" % k)
    chk(isinstance(result.get("summary"), str), "summary must be string")
    if status == "input_error":
        return _finish(errors, warnings, checks, strict, result.get("case_id", ""))
    if not isinstance(result.get("result"), dict):
        return _finish(errors, warnings, checks, strict, result.get("case_id", ""))

    queries = result.get("queries") if isinstance(result.get("queries"), list) else []
    candidates = result.get("candidates") if isinstance(result.get("candidates"), list) else []
    families = result.get("families") if isinstance(result.get("families"), list) else []
    checks_list = result.get("legal_status_checks") if isinstance(result.get("legal_status_checks"), list) else []
    unbound = result.get("output_contract_unbound") if isinstance(result.get("output_contract_unbound"), list) else []
    gaps = result.get("gaps") if isinstance(result.get("gaps"), list) else []

    chk(len(unbound) == len(set(unbound)), "output_contract_unbound has duplicates")
    for f in unbound:
        chk(f in result, "unbound field missing from top-level: %s" % f)
        chk(result.get(f) is None, "unbound field must be null: %s" % f)
    for f in result.get("output_contract_fields", []) if isinstance(result.get("output_contract_fields"), list) else []:
        chk(f in result, "output_contract field missing from result: %s" % f)
        if f in result and f not in unbound:
            chk(result.get(f) is not None, "bound contract field is null: %s" % f)

    if status == "answered":
        chk(not unbound, "status=answered but output_contract_unbound non-empty")
        chk(not gaps, "status=answered but gaps non-empty (should be partial)")
        chk(len(queries) > 0, "status=answered but queries empty")
        chk(len(candidates) > 0, "status=answered but candidates empty")
        chk(not any(u.get("kind") == "output_contract_field_unbound" for u in result.get("uncertainties", [])
                    if isinstance(u, dict)), "status=answered but contract unbound uncertainty present")
        chk(not any(u.get("kind") == "legal_status_conflict" for u in result.get("uncertainties", [])
                    if isinstance(u, dict)), "status=answered but legal_status_conflict present")
    if status == "insufficient_evidence":
        chk(len(candidates) == 0 or len(gaps) > 0, "insufficient_evidence must have no candidates or gaps")

    # 每个 query 的一致性
    seen_qids = set()
    for q in queries:
        if not isinstance(q, dict):
            errors.append("query entry not object")
            continue
        qid = q.get("query_id")
        chk(isinstance(qid, str) and bool(qid), "query_id missing")
        chk(qid not in seen_qids, "duplicate query_id: %s" % qid)
        seen_qids.add(qid)
        chk(q.get("query_type") in ("number", "topic"), "invalid query_type for %s: %r" % (qid, q.get("query_type")))
        hits = q.get("hits") if isinstance(q.get("hits"), list) else []
        chk(q.get("count") == len(hits), "query %s count != len(hits)" % qid)
        rids = [h.get("record_id") for h in hits if isinstance(h, dict)]
        chk(len(rids) == len(set(rids)), "query %s has duplicate hits" % qid)
        for h in hits:
            if not isinstance(h, dict):
                errors.append("hit not object in %s" % qid)
                continue
            for hk in ("record_id", "title", "score", "matched_terms", "evidence", "match_mode"):
                chk(hk in h, "hit missing %s in %s" % (hk, qid))
            chk(h.get("match_mode") in ("number", "topic"), "invalid match_mode in %s" % qid)

    # 候选字段
    cand_rids = set()
    for c in candidates:
        if not isinstance(c, dict):
            errors.append("candidate entry not object")
            continue
        rid = c.get("record_id")
        chk(isinstance(rid, str) and bool(rid), "candidate record_id missing")
        chk(rid not in cand_rids, "duplicate candidate record_id: %s" % rid)
        cand_rids.add(rid)
        chk(c.get("record_id") in {h.get("record_id") for q in queries if isinstance(q, dict)
                                   for h in (q.get("hits") or []) if isinstance(h, dict)},
            "candidate %s not present in any query hits" % rid)
        chk(c.get("query_id") in seen_qids, "candidate %s query_id invalid" % rid)
        chk(isinstance(c.get("matched_terms"), list), "candidate %s matched_terms must be list" % rid)
        if "match_modes" in c:
            chk(isinstance(c.get("match_modes"), list) and all(m in ("number", "topic") for m in c["match_modes"]),
                "candidate %s match_modes invalid" % rid)
        if "source_location" in c:
            _check_source_location(chk, c["source_location"], "candidate %s" % rid)
        for ev in c.get("evidence", []) if isinstance(c.get("evidence"), list) else []:
            if not isinstance(ev, dict):
                errors.append("candidate %s evidence not object" % rid)
                continue
            chk(ev.get("field") in EVIDENCE_FIELDS, "candidate %s evidence field invalid: %r" % (rid, ev.get("field")))
            chk(isinstance(ev.get("quote"), str) and bool(ev.get("quote")), "candidate %s evidence quote empty" % rid)
            if "source_location" in ev:
                _check_source_location(chk, ev["source_location"], "candidate %s evidence" % rid)

    # 族
    fam_ids = set()
    for f in families:
        if not isinstance(f, dict):
            errors.append("family entry not object")
            continue
        fid = f.get("family_id")
        chk(isinstance(fid, str) and bool(fid), "family_id missing")
        chk(fid not in fam_ids, "duplicate family_id: %s" % fid)
        fam_ids.add(fid)
        chk(isinstance(f.get("members"), list) and len(f["members"]) >= 1, "family %s members invalid" % fid)
        chk(isinstance(f.get("basis"), list) and len(f["basis"]) >= 1, "family %s basis invalid" % fid)
        chk("scope_note" in f, "family %s missing scope_note" % fid)
        for m in f.get("members", []) if isinstance(f.get("members"), list) else []:
            chk(isinstance(m, str) and bool(m), "family %s member invalid" % fid)
    all_fam_members = {m for f in families if isinstance(f, dict) for m in f.get("members", []) if isinstance(m, str)}
    for c in candidates:
        if isinstance(c, dict) and c.get("family_id"):
            chk(c["family_id"] in fam_ids, "candidate %s family_id not in families" % c.get("record_id"))
            chk(c.get("record_id") in all_fam_members, "candidate %s not listed in its family" % c.get("record_id"))

    # 法律状态检查
    for c in checks_list:
        if not isinstance(c, dict):
            errors.append("legal_status_check not object")
            continue
        chk(isinstance(c.get("record_id"), str) and bool(c.get("record_id")), "legal check record_id missing")
        chk(isinstance(c.get("legal_status"), str) and bool(c.get("legal_status")), "legal check legal_status missing")
        chk(c.get("basis") == "record_reported", "legal check basis must be record_reported")
        chk(c.get("verified_now") is False, "legal check verified_now must be false")
    for u in result.get("uncertainties", []) if isinstance(result.get("uncertainties"), list) else []:
        chk(isinstance(u, dict) and isinstance(u.get("kind"), str), "uncertainty entries need kind")

    # 与输入语料核对
    case = None
    if input_path is not None:
        loaded = ps.load_case(input_path, input_dir)
        case = loaded["case"]
        chk(case is not None, "input case unreadable: %s" % "; ".join(loaded["errors"]))
        if case is not None:
            chk(result.get("case_id") == loaded["case_id"] or not loaded["case_id"],
                "case_id mismatch: result=%r input=%r" % (result.get("case_id"), loaded["case_id"]))
            records = list(loaded["records"]) + list(loaded.get("blocked_records", []) or [])
            by_id = {r["record_id"]: r for r in records}
            contract = loaded["output_contract"]
            for f in contract:
                chk(f in result, "output_contract field not present in result: %s" % f)
            for f in unbound:
                chk(f in contract, "unbound field not in declared output_contract: %s" % f)
            for c in candidates:
                if not isinstance(c, dict):
                    continue
                rid = c.get("record_id")
                if rid not in by_id:
                    errors.append("candidate %s not found in input corpus" % rid)
                    checks += 1
                    continue
                rec = by_id[rid]
                chk(c.get("title", "") == rec.get("title", ""), "candidate %s title differs from record" % rid)
                chk(c.get("publication_number", "") == rec.get("publication_number", ""),
                    "candidate %s publication_number differs from record" % rid)
                chk(c.get("legal_status", "") == rec.get("legal_status", ""), "candidate %s legal_status differs" % rid)
                fields = ps.record_field_texts(rec)
                for ev in c.get("evidence", []) if isinstance(c.get("evidence"), list) else []:
                    if not isinstance(ev, dict):
                        continue
                    fld = ev.get("field")
                    if fld not in fields:
                        continue
                    quote = ev.get("quote", "")
                    if quote and _norm_ws(quote) not in _norm_ws(fields[fld]):
                        errors.append("candidate %s evidence quote not found in record field %s" % (rid, fld))
                        checks += 1
            for f in families:
                if isinstance(f, dict):
                    for m in f.get("members", []) if isinstance(f.get("members"), list) else []:
                        chk(m in by_id, "family %s member %s not in input corpus" % (f.get("family_id"), m))
                    if f.get("primary_record_id"):
                        chk(f["primary_record_id"] in by_id, "family %s primary not in corpus" % f.get("family_id"))
            for c in checks_list:
                if isinstance(c, dict):
                    chk(c.get("record_id") in by_id, "legal check record %s not in corpus" % c.get("record_id"))
            for cm in result.get("claim_mappings", []) if isinstance(result.get("claim_mappings"), list) else []:
                if not isinstance(cm, dict):
                    errors.append("claim_mapping not object")
                    continue
                rid = cm.get("record_id")
                chk(rid in by_id, "claim_mapping record %s not in corpus" % rid)
                chk(cm.get("claim_type") in ("independent", "dependent", "unknown"),
                    "claim_mapping %s invalid claim_type: %r" % (rid, cm.get("claim_type")))
                chk(isinstance(cm.get("scope_note"), str) and bool(cm.get("scope_note")),
                    "claim_mapping %s missing scope_note" % rid)
                if rid in by_id:
                    fields = ps.record_field_texts(by_id[rid])
                    sf = cm.get("source_field", "claims")
                    for al in cm.get("element_alignments", []) if isinstance(cm.get("element_alignments"), list) else []:
                        if isinstance(al, dict) and al.get("quote") and sf in fields:
                            chk(_norm_ws(al["quote"]) in _norm_ws(fields[sf]),
                                "claim_mapping %s quote not found in %s" % (rid, sf))
            recs_usable = loaded["records"]
            for q in queries:
                if isinstance(q, dict) and q.get("query_type") == "topic":
                    hits = [h for h in (q.get("hits") or []) if isinstance(h, dict)]
                    for h in hits:
                        rid = h.get("record_id")
                        if rid not in by_id:
                            errors.append("hit %s not in corpus" % rid)
                            checks += 1
            # 语料存在但无候选且无 gaps 时提醒
            if recs_usable and len(candidates) == 0 and not gaps:
                chk(False, "corpus has usable records but no candidates and no gaps", warn=True)
    else:
        warnings.append("no --input supplied: corpus/contract cross-checks skipped")

    # counts 一致性
    if isinstance(result.get("counts"), dict):
        cnt = result["counts"]
        if all(k in cnt for k in ("records_total", "records_usable", "records_blocked")):
            chk(cnt["records_total"] == cnt["records_usable"] + cnt["records_blocked"],
                "counts records_total != records_usable + records_blocked")

    # 与 result.result 的重复键一致性
    if isinstance(result.get("result"), dict):
        rb = result["result"]
        chk(rb.get("candidates") == candidates, "result.candidates differs from top-level candidates")
        chk(rb.get("families") == families, "result.families differs from top-level families")
        chk(rb.get("legal_status_checks") == checks_list, "result.legal_status_checks differs")
        chk(rb.get("gaps") == gaps, "result.gaps differs from top-level gaps")
        if "claim_mappings" in rb and "claim_mappings" in result:
            chk(rb.get("claim_mappings") == result.get("claim_mappings"), "result.claim_mappings differs")
        chk(isinstance(rb.get("queries"), list) and len(rb.get("queries")) == len(queries), "result.queries count differs")

    if strict:
        errors.extend("strict: " + w for w in warnings)
        warnings = []
    return _finish(errors, warnings, checks, strict, result.get("case_id", ""))


def _finish(errors, warnings, checks, strict, case_id=""):
    return {"valid": not errors, "case_id": case_id, "checks": checks,
            "errors": errors, "warnings": warnings}


def main(argv=None):
    p = argparse.ArgumentParser(description="校验 patent_search result.json")
    p.add_argument("--result", required=True)
    p.add_argument("--input", default=None)
    p.add_argument("--input-dir", default=None)
    p.add_argument("--strict", action="store_true")
    args = p.parse_args(argv)
    try:
        report = validate(Path(args.result), Path(args.input) if args.input else None,
                          Path(args.input_dir) if args.input_dir else None, args.strict)
    except Exception as exc:  # noqa: BLE001
        report = {"valid": False, "errors": ["validator_error: %s: %s" % (type(exc).__name__, str(exc)[:200])],
                  "warnings": [], "checks": 0}
    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
