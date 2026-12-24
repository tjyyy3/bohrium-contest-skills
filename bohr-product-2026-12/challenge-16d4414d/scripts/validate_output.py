#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 argument_audit.py 生成的 result.json 是否满足契约。

用法：
  python -X utf8 validate_output.py --input <case.json> --result <result.json> \
      [--input-dir <材料目录>] [--report <report.json>]
退出码：0 通过（可含 warnings），1 有 errors，2 参数/文件错误。
只读输入与结果文件；不修改任何提交产物。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

try:
    from argument_audit import (  # noqa: E402
        CHECKLIST, FACET_ENUM, SEVERITY_ENUM, STATUS_ENUM, TOOL_VERSION, TYPE_ENUM,
        get_contract_path, has_contract_path, load_case, now_utc,
    )
except Exception as exc:  # noqa: BLE001
    print(json.dumps({"ok": False, "errors": ["cannot_import_argument_audit: %s" % exc]}, ensure_ascii=False, allow_nan=False))
    sys.exit(2)

REQUIRED_TOP = ("case_id", "status", "result", "claims", "findings", "coverage", "sources",
                "uncertainties", "change_records", "review_status", "output_contract_unbound")
CLAIM_TYPE_ENUM = (
    "aim_claim", "result_claim", "causal_claim", "novelty_or_strong_claim",
    "assertion", "hypothesis", "cited_source_summary",
)
ATTRIBUTION_ENUM = ("author", "cited_source", "hypothesis")
RESULT_BODY_KEYS = ("summary", "findings", "claims", "review_status", "coverage", "limits")
BAD_PLACEHOLDERS = ("TODO", "TBD", "FIXME", "lorem ipsum", "待填写", "待补充", "占位")


def _walk_strings(obj, key=""):
    if isinstance(obj, str):
        yield key, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, str(k))
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v, key)


def _reject_non_finite(token: str):
    raise ValueError("non_finite_json_constant: %s" % token)


def validate(input_path: Path, result_path: Path, input_dir: Path | None):
    errors = []
    warnings = []
    checks = 0

    if not result_path.exists():
        return {"ok": False, "errors": ["result_not_found: %s" % result_path], "warnings": [], "checks": 0}
    try:
        result = json.loads(result_path.read_text(encoding="utf-8-sig"), parse_constant=_reject_non_finite)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "errors": ["result_invalid_json: %s" % str(exc)[:160]], "warnings": [], "checks": 0}
    if not isinstance(result, dict):
        return {"ok": False, "errors": ["result_root_not_object: %s" % type(result).__name__], "warnings": [], "checks": 0}

    loaded = load_case(input_path, input_dir)
    case = loaded["case"]
    contract = loaded["output_contract"]
    primary = loaded["primary"]
    primary_text = primary["text"] if primary else ""

    checks += 1
    for k in REQUIRED_TOP:
        if k not in result:
            errors.append("missing_top_level_field: %s" % k)

    checks += 1
    status = result.get("status")
    if status not in STATUS_ENUM:
        errors.append("status_not_in_enum: %r (allowed: %s)" % (status, "|".join(STATUS_ENUM)))

    checks += 1
    if case is not None and loaded["case_id"]:
        if str(result.get("case_id", "")).strip() != loaded["case_id"]:
            errors.append("case_id_mismatch: input=%r result=%r" % (loaded["case_id"], result.get("case_id")))

    checks += 1
    body = result.get("result")
    if not isinstance(body, dict):
        errors.append("result_not_object")
        body = {}
    else:
        for k in RESULT_BODY_KEYS:
            if k not in body:
                errors.append("result_body_missing_%s" % k)
        for k in ("findings", "claims", "review_status", "coverage", "limits", "summary"):
            if k in body and k in result and body.get(k) != result.get(k):
                errors.append("result_body_mirror_mismatch_%s" % k)
        if not isinstance(body.get("summary"), str) or not body.get("summary", "").strip():
            errors.append("result_body_summary_empty")
        if not isinstance(body.get("limits"), list):
            errors.append("result_body_limits_not_list")

    checks += 1
    if case is not None:
        for f in contract:
            if not has_contract_path(result, f):
                errors.append("output_contract_field_missing: %s" % f)

    checks += 1
    unbound = result.get("output_contract_unbound")
    if not isinstance(unbound, list):
        errors.append("output_contract_unbound_not_list")
        unbound = []
    if status == "answered" and unbound:
        errors.append("status_answered_but_unbound_fields: %s" % ",".join(str(x) for x in unbound))
    for f in contract:
        if has_contract_path(result, f) and get_contract_path(result, f) is None and status == "answered" and f not in unbound:
            errors.append("contract_field_null_but_not_recorded_unbound: %s" % f)

    findings = result.get("findings")
    checks += 1
    if not isinstance(findings, list):
        errors.append("findings_not_list")
        findings = []
    if status in ("input_error", "insufficient_evidence") and findings:
        errors.append("status_%s_but_findings_present: %d" % (status, len(findings)))

    seen_ids = set()
    for i, f in enumerate(findings):
        tag = "findings[%d]" % i
        if not isinstance(f, dict):
            errors.append("%s_not_object" % tag)
            continue
        for k in ("finding_id", "facet", "type", "severity", "kind", "location", "reason", "suggestion", "needs_review"):
            if k not in f:
                errors.append("%s_missing_%s" % (tag, k))
        fid = str(f.get("finding_id", ""))
        if not fid:
            errors.append("%s_empty_finding_id" % tag)
        elif fid in seen_ids:
            errors.append("%s_duplicate_finding_id: %s" % (tag, fid))
        else:
            seen_ids.add(fid)
        if f.get("facet") not in FACET_ENUM:
            errors.append("%s_facet_not_in_enum: %r" % (tag, f.get("facet")))
        if f.get("type") not in TYPE_ENUM:
            errors.append("%s_type_not_in_enum: %r" % (tag, f.get("type")))
        if f.get("severity") not in SEVERITY_ENUM:
            errors.append("%s_severity_not_in_enum: %r" % (tag, f.get("severity")))
        for k in ("reason", "suggestion"):
            v = f.get(k)
            if not isinstance(v, str) or not v.strip():
                errors.append("%s_empty_%s" % (tag, k))
        if not isinstance(f.get("needs_review"), bool):
            errors.append("%s_needs_review_not_bool" % tag)
        elif f.get("needs_review") is True and f.get("type") == "fact_error":
            errors.append("%s_needs_review_cannot_be_fact_error" % tag)
        loc = f.get("location")
        checks += 1
        if not isinstance(loc, dict):
            errors.append("%s_location_not_object" % tag)
            continue
        for k in ("section_id", "paragraph_id", "sentence_id", "quote", "char_start", "char_end"):
            if k not in loc:
                errors.append("%s_location_missing_%s" % (tag, k))
        quote = loc.get("quote", "")
        if not isinstance(quote, str):
            errors.append("%s_location_quote_not_string" % tag)
        elif not quote.strip() and primary_text:
            errors.append("%s_location_quote_empty" % tag)
        elif primary_text and isinstance(quote, str) and quote:
            cs, ce = loc.get("char_start"), loc.get("char_end")
            if type(cs) is not int or type(ce) is not int or cs < 0 or ce > len(primary_text) or cs >= ce:
                errors.append("%s_char_offsets_invalid: %r,%r (text_len=%d)" % (tag, cs, ce, len(primary_text)))
            else:
                if primary_text[cs:ce] != quote:
                    errors.append("%s_quote_offset_mismatch: char[%d:%d]=%r" % (tag, cs, ce, primary_text[cs:ce][:60]))
                if quote not in primary_text:
                    errors.append("%s_quote_not_in_material" % tag)

    claims = result.get("claims")
    checks += 1
    if not isinstance(claims, list):
        errors.append("claims_not_list")
        claims = []
    if status in ("input_error", "insufficient_evidence") and claims:
        errors.append("status_%s_but_claims_present: %d" % (status, len(claims)))
    seen_claims = set()
    for i, c in enumerate(claims):
        tag = "claims[%d]" % i
        if not isinstance(c, dict):
            errors.append("%s_not_object" % tag)
            continue
        for k in ("claim_id", "sentence_id", "section_id", "paragraph_id", "quote",
                  "char_start", "char_end", "type", "attribution", "causal", "strong", "hedged",
                  "citations", "cue"):
            if k not in c:
                errors.append("%s_missing_%s" % (tag, k))
        cid = str(c.get("claim_id", "")).strip()
        if not cid:
            errors.append("%s_empty_claim_id" % tag)
        elif cid in seen_claims:
            errors.append("%s_duplicate_claim_id: %s" % (tag, cid))
        seen_claims.add(cid)
        if c.get("type") not in CLAIM_TYPE_ENUM:
            errors.append("%s_type_not_in_enum: %r" % (tag, c.get("type")))
        if c.get("attribution") not in ATTRIBUTION_ENUM:
            errors.append("%s_attribution_not_in_enum: %r" % (tag, c.get("attribution")))
        for k in ("causal", "strong", "hedged"):
            if not isinstance(c.get(k), bool):
                errors.append("%s_%s_not_bool" % (tag, k))
        if not isinstance(c.get("citations"), list):
            errors.append("%s_citations_not_list" % tag)
        q = c.get("quote", "")
        if not isinstance(q, str) or not q.strip():
            errors.append("%s_quote_empty" % tag)
        cs, ce = c.get("char_start"), c.get("char_end")
        if type(cs) is not int or type(ce) is not int or cs < 0 or ce > len(primary_text) or cs >= ce:
            errors.append("%s_char_offsets_invalid: %r,%r (text_len=%d)" % (tag, cs, ce, len(primary_text)))
        elif primary_text and isinstance(q, str):
            if primary_text[cs:ce] != q:
                errors.append("%s_quote_offset_mismatch: char[%d:%d]=%r" % (tag, cs, ce, primary_text[cs:ce][:60]))
            if q not in primary_text:
                errors.append("%s_quote_not_in_material" % tag)
        elif not primary_text and q:
            errors.append("%s_quote_without_primary_material" % tag)

    checks += 1
    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties_not_list")
    else:
        if status == "partial" and not result["uncertainties"]:
            errors.append("status_partial_without_uncertainties")
        for i, u in enumerate(result["uncertainties"]):
            if not isinstance(u, dict):
                errors.append("uncertainties[%d]_not_object" % i)
            else:
                for k in ("kind", "detail"):
                    if not isinstance(u.get(k), str) or not u.get(k, "").strip():
                        errors.append("uncertainties[%d]_missing_%s" % (i, k))

    for i, f in enumerate(findings):
        if not isinstance(f, dict):
            continue
        claim_id = f.get("claim_id", "")
        if claim_id not in (None, ""):
            if not isinstance(claim_id, str):
                errors.append("findings[%d]_claim_id_not_string" % i)
            elif claim_id not in seen_claims:
                errors.append("findings[%d]_claim_id_not_found: %r" % (i, claim_id))

    checks += 1
    changes = result.get("change_records")
    if not isinstance(changes, list):
        errors.append("change_records_not_list")
    elif not changes:
        errors.append("change_records_empty")
    else:
        for i, change in enumerate(changes):
            if not isinstance(change, dict):
                errors.append("change_records[%d]_not_object" % i)
                continue
            for k in ("step", "action", "detail"):
                if not isinstance(change.get(k), str) or not change.get(k, "").strip():
                    errors.append("change_records[%d]_missing_%s" % (i, k))
            if status != "input_error" and (
                    not isinstance(change.get("time"), str) or not change.get("time", "").strip()):
                errors.append("change_records[%d]_missing_time" % i)

    rs = result.get("review_status")
    checks += 1
    if not isinstance(rs, dict):
        errors.append("review_status_not_object")
    else:
        for k in ("passed", "issues", "needs_review", "not_checked"):
            if not isinstance(rs.get(k), list):
                errors.append("review_status_missing_or_not_list_%s" % k)

    cov = result.get("coverage")
    checks += 1
    if not isinstance(cov, list):
        errors.append("coverage_not_list")
    else:
        allowed_cov = {"checked", "partially_checked", "not_checked"}
        for i, item in enumerate(cov):
            if not isinstance(item, dict):
                errors.append("coverage[%d]_not_object" % i)
                continue
            if item.get("status") not in allowed_cov:
                errors.append("coverage[%d]_status_invalid: %r" % (i, item.get("status")))
            for k in ("check", "label"):
                if not isinstance(item.get(k), str) or not item.get(k, "").strip():
                    errors.append("coverage[%d]_missing_%s" % (i, k))
        expected_facets = {item[0] for item in CHECKLIST}
        actual_facets = [item.get("check") for item in cov if isinstance(item, dict)]
        if status != "input_error" and (len(cov) != len(CHECKLIST) or set(actual_facets) != expected_facets or len(set(actual_facets)) != len(actual_facets)):
            errors.append("coverage_facet_set_invalid: expected=%s actual=%r" % (
                ",".join(item[0] for item in CHECKLIST), actual_facets))
        if status == "input_error" and cov:
            errors.append("status_input_error_but_coverage_present")

    checks += 1
    sources = result.get("sources")
    if not isinstance(sources, list):
        errors.append("sources_not_list")
    else:
        expected_sources = {}
        for m in loaded["materials"]:
            expected_sources[m["material_id"]] = {
                "path": m["path"], "kind": m["kind"], "char_length": len(m["text"]),
                "parse_method": m["parse_method"],
            }
        if loaded["task_text"]:
            expected_sources["task"] = {
                "path": ("task.md" if loaded.get("task_md_text") else "case.json:task"), "kind": "task",
                "char_length": len(loaded["task_text"]), "parse_method": "text",
            }
        actual_source_ids = set()
        for i, s in enumerate(sources):
            if not isinstance(s, dict):
                errors.append("sources[%d]_not_object" % i)
                continue
            for k in ("material_id", "path", "kind", "char_length", "parse_method", "notes"):
                if k not in s:
                    errors.append("sources[%d]_missing_%s" % (i, k))
            mid = s.get("material_id")
            if not isinstance(mid, str) or not mid.strip():
                errors.append("sources[%d]_material_id_empty" % i)
                continue
            if mid in actual_source_ids:
                errors.append("sources[%d]_duplicate_material_id: %s" % (i, mid))
            actual_source_ids.add(mid)
            expected = expected_sources.get(mid)
            if expected is None:
                errors.append("sources[%d]_unexpected_material_id: %s" % (i, mid))
                continue
            for k, expected_value in expected.items():
                if s.get(k) != expected_value:
                    errors.append("sources[%d]_%s_mismatch: expected=%r actual=%r" % (
                        i, k, expected_value, s.get(k)))
            if not isinstance(s.get("notes"), list):
                errors.append("sources[%d]_notes_not_list" % i)
        for mid in sorted(set(expected_sources) - actual_source_ids):
            errors.append("source_missing_for_material_id: %s" % mid)

    checks += 1
    for key, val in _walk_strings(result):
        if key in ("quote", "detail", "reason", "suggestion", "summary", "text"):
            continue
        for bad in BAD_PLACEHOLDERS:
            if bad.lower() in val.lower():
                warnings.append("possible_placeholder_in_%s: %s" % (key, bad))
                break

    if status == "answered" and not primary_text:
        errors.append("status_answered_but_no_readable_material")
    if primary is None and loaded["case"] is not None and status not in ("insufficient_evidence", "input_error"):
        errors.append("no_primary_material_but_status_%s" % status)

    return {
        "ok": not errors,
        "tool_version": TOOL_VERSION,
        "validated_at": now_utc(),
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "status": status,
        "case_id": result.get("case_id", ""),
        "findings": len(findings),
        "claims": len(claims),
    }


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="校验 result.json 契约")
    ap.add_argument("--input", required=True, help="case.json")
    ap.add_argument("--result", required=True, help="result.json")
    ap.add_argument("--input-dir", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args(argv)
    try:
        report = validate(Path(args.input), Path(args.result), Path(args.input_dir) if args.input_dir else None)
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "errors": ["validator_exception: %s: %s" % (type(exc).__name__, str(exc)[:200])], "warnings": [], "checks": 0}
    if args.report:
        try:
            write = Path(args.report)
            write.parent.mkdir(parents=True, exist_ok=True)
            write.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            report["warnings"] = report.get("warnings", []) + ["report_write_failed: %s" % str(exc)[:120]]
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
