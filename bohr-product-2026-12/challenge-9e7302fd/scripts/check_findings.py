#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate a methods/statistics review findings file against source text(s) or source_index.json.

Usage:
  python -B scripts/check_findings.py --source <source.txt> [<source2.txt> ...] --findings findings.json [--json report.json]
  python -B scripts/check_findings.py --index source_index.json --findings findings.json [--json report.json]

Exit 0 = no errors, 1 = errors, 2 = unreadable file.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import re

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from review_common import (  # noqa: E402
    CORE_FACETS_5,
    FINDING_STATUS_ALLOWED,
    OVERALL_STATUS_ALLOWED,
    SEVERITY_ALLOWED,
    SUMMARY_RESULT_ALLOWED,
    TYPE_ALLOWED,
    extract_quote,
    has_locator,
    load_json_safe,
    norm_pdf,
    quote_in_source,
)

_PVAL_EVIDENCE_RE = re.compile(r"\b[pP]\s*[=<>≤≥]\s*(\d*\.?\d+(?:[eE][+-]?\d+)?)")


def _load_sources(source_paths, index_path):
    """Return (combined_source_text, per_material_dict, err_msg)."""
    texts = []
    per_mat = {}
    if index_path:
        idx_obj, err = load_json_safe(index_path)
        if err or not isinstance(idx_obj, dict):
            return "", {}, f"invalid source_index.json: {err or 'must be a JSON object'}"
        for m in idx_obj.get("materials", []):
            if isinstance(m, dict):
                mid = str(m.get("material_id", ""))
                txt = str(m.get("text", ""))
                if mid:
                    per_mat[mid] = txt
                if txt:
                    texts.append(txt)
    for sp in source_paths or []:
        try:
            with open(sp, "r", encoding="utf-8-sig") as f:
                txt = f.read()
        except (OSError, UnicodeDecodeError) as exc:
            return "", {}, str(exc)
        per_mat[os.path.basename(sp)] = txt
        texts.append(txt)
    return "\n\n".join(texts), per_mat, None


def check(source, data, per_material=None, required_facets=None):
    """Validate findings payload against source text(s). Return (errors, warnings, summary)."""
    errors, warnings = [], []
    if not isinstance(data, dict):
        return ["findings file must contain a JSON object"], warnings, {}

    res_block = data.get("result") if isinstance(data.get("result"), dict) else {}
    findings = data.get("findings")
    if findings is None and "findings" in res_block:
        findings = res_block.get("findings")

    status = data.get("status")
    if status is None and isinstance(res_block.get("status"), dict):
        status = res_block.get("status")
    status_code = status.get("code") if isinstance(status, dict) else "success"

    summary_result = data.get("summary_result")
    if summary_result is None:
        summary_result = res_block.get("summary_result")
    if summary_result is not None and summary_result not in SUMMARY_RESULT_ALLOWED:
        errors.append("summary_result %r is not allowed" % (summary_result,))

    if not isinstance(findings, list):
        errors.append("findings must be a list")
        findings = []

    seen = set()
    quote_type_pairs = {}
    quote_modes = []
    needs_review_count = 0

    for i, f in enumerate(findings):
        tag = "findings[%d]" % i
        if not isinstance(f, dict):
            errors.append("%s must be an object" % tag)
            continue
        fid = f.get("id")
        if not isinstance(fid, str) or not fid.strip():
            errors.append("%s.id must be a non-empty string" % tag)
        elif fid in seen:
            errors.append("duplicate finding id: %s" % fid)
        else:
            seen.add(fid)

        loc = f.get("location")
        if not has_locator(loc):
            errors.append("%s.location must be a non-empty locator (section/paragraph/table/figure/page or string)" % tag)

        ftype = f.get("type")
        if ftype not in TYPE_ALLOWED:
            errors.append("%s.type %r is not an allowed defect type" % (tag, ftype))

        sev = f.get("severity")
        if sev not in SEVERITY_ALLOWED:
            errors.append("%s.severity %r is not allowed" % (tag, sev))

        for key in ("evidence", "suggestion"):
            if not isinstance(f.get(key), str) or not f[key].strip():
                errors.append("%s.%s must be a non-empty string" % (tag, key))

        st = f.get("status")
        if st is not None and st not in FINDING_STATUS_ALLOWED:
            errors.append("%s.status %r is not allowed" % (tag, st))
        if st in {"needs_review", "unchecked", "待复核", "未检查"}:
            needs_review_count += 1

        # Severity-type calibration warnings
        if ftype in {"suggestion", "建议"} and sev in {"critical", "major", "严重", "重要"}:
            warnings.append("%s: suggestion finding should usually have minor/info severity, not %s" % (tag, sev))
        if ftype in {"fact_error", "事实错误"} and sev in {"info", "提示"}:
            warnings.append("%s: fact_error finding should usually not be downgraded to info" % (tag,))

        quote = extract_quote(f)
        if isinstance(quote, str) and quote.strip():
            matched, mode = quote_in_source(quote, source)
            if not matched and per_material:
                for mtxt in per_material.values():
                    matched, mode = quote_in_source(quote, mtxt)
                    if matched:
                        break
            if not matched:
                errors.append("%s.quote not found in source text: %r" % (tag, quote[:80]))
            else:
                quote_modes.append(mode)
                q_key = (norm_pdf(quote), str(ftype))
                if q_key in quote_type_pairs:
                    warnings.append(
                        "%s shares identical quote and type with %s; ensure same root cause is not double-counted"
                        % (tag, quote_type_pairs[q_key])
                    )
                else:
                    quote_type_pairs[q_key] = fid or tag
        else:
            errors.append("%s has no quote; each finding must quote the source text verbatim" % tag)

        ev = f.get("evidence")
        if isinstance(ev, str):
            norm_src = norm_pdf(source)
            for m in _PVAL_EVIDENCE_RE.finditer(ev):
                num = m.group(1)
                if num not in source and num not in norm_src:
                    warnings.append("%s.evidence p-value %s not found in source" % (tag, num))

    cov = data.get("coverage")
    if cov is None and "coverage" in res_block:
        cov = res_block.get("coverage")
    checked_facets = []
    if cov is None:
        errors.append("coverage section is missing; record checked facets")
    elif not isinstance(cov, list):
        errors.append("coverage must be a list")
    else:
        if not cov:
            errors.append("coverage list is empty; record checked facets")
        for i, c in enumerate(cov):
            if not isinstance(c, dict):
                errors.append("coverage[%d] must be an object" % i)
                continue
            facet = c.get("facet")
            if not isinstance(facet, str) or not facet.strip():
                errors.append("coverage[%d].facet must be a non-empty string" % i)
            else:
                checked_facets.append(facet.strip())
            if not isinstance(c.get("checked"), bool):
                errors.append("coverage[%d].checked must be true or false" % i)

    if status_code == "success" and isinstance(cov, list) and cov:
        expected = required_facets or CORE_FACETS_5
        # Warn if standard 5 facets are not all accounted for (substring/alias tolerant)
        joined_cov = " | ".join(checked_facets)
        missing_f = [f for f in expected if f not in joined_cov and not any(f[:2] in cf for cf in checked_facets)]
        if missing_f and len(checked_facets) < len(expected):
            warnings.append("coverage omits standard facets: %s" % ", ".join(missing_f))

    if not findings:
        is_clean_pass = summary_result == "pass" and status_code == "success" and isinstance(cov, list) and any(
            isinstance(c, dict) and c.get("checked") is True for c in cov
        )
        is_unreviewable = status_code in {"unable_to_determine", "refused", "failed"}
        if not (is_clean_pass or is_unreviewable):
            errors.append(
                "findings is empty without summary_result='pass' (checked) or non-success status; do not skip findings"
            )

    uncertainties = data.get("uncertainties")
    if needs_review_count > 0 and (not isinstance(uncertainties, list) or not uncertainties):
        warnings.append(
            "%d finding(s) marked needs_review/unchecked but uncertainties list is empty" % needs_review_count
        )

    if status is not None:
        if not isinstance(status, dict):
            errors.append("status must be an object")
        else:
            if status.get("code") not in OVERALL_STATUS_ALLOWED:
                errors.append("status.code must be one of %s" % sorted(OVERALL_STATUS_ALLOWED))
            if not isinstance(status.get("reason"), str):
                errors.append("status.reason must be a string")
            elif status.get("code") not in (None, "success") and not status["reason"].strip():
                errors.append("non-success status needs a non-empty reason")

    summary = {
        "n_findings": len(findings),
        "types": sorted({str(f.get("type")) for f in findings if isinstance(f, dict)}),
        "severities": sorted({str(f.get("severity")) for f in findings if isinstance(f, dict)}),
        "quote_match_modes": sorted(set(quote_modes)),
    }
    return errors, warnings, summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", nargs="+", help="Path(s) to extracted or plain source text")
    ap.add_argument("--index", help="Path to source_index.json from prepare_audit.py")
    ap.add_argument("--findings", required=True, help="Path to findings/payload JSON")
    ap.add_argument("--json", dest="json_path", help="Optional output report JSON path")
    args = ap.parse_args(argv)

    if not args.source and not args.index:
        print("ERROR: either --source or --index is required", file=sys.stderr)
        return 2

    source, per_mat, err = _load_sources(args.source, args.index)
    if err is not None:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2

    data, err = load_json_safe(args.findings)
    if err is not None:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2

    errors, warnings, summary = check(source, data, per_material=per_mat)
    report = {"summary": summary, "errors": errors, "warnings": warnings}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
    print(text)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
