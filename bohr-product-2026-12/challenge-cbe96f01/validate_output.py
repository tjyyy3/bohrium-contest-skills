#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate citation/fact verification result.json."""
import argparse
import json
import sys

JUDGEMENTS = {"factual_error", "partial_support", "insufficient_evidence", "compliance_issue", "suggestion", "unverifiable"}
TYPES = {"factual", "citation_support", "method", "statistics", "argument", "ethics"}
SEVERITIES = {"high", "medium", "low"}
STATUS = {"success", "partial", "unable_to_determine", "failed"}
SUPPORT_LEVELS = {"full", "partial", "none", "undeterminable"}
# judgements that must cite the source snippet they rest on
EVIDENCE_REQUIRED = ("factual_error", "partial_support")


def _s(v):
    return isinstance(v, str) and v.strip() != ""


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def validate(obj, case_obj=None):
    errors, warnings = [], []
    if not isinstance(obj, dict):
        return ["root must be a JSON object"], warnings
    if not _s(obj.get("case_id")):
        errors.append("case_id missing or empty")
    if case_obj and isinstance(case_obj, dict) and case_obj.get("case_id"):
        if str(obj.get("case_id")) != str(case_obj.get("case_id")):
            errors.append("case_id mismatch: case=%s result=%s" % (case_obj.get("case_id"), obj.get("case_id")))
    st = obj.get("status")
    if not isinstance(st, dict):
        errors.append("status must be an object {code, reason}")
        st = {}
    code = st.get("code")
    res = obj.get("result")
    if not isinstance(res, dict):
        errors.append("result must be an object")
        res = {}
    findings = res.get("findings")
    if not isinstance(findings, list):
        errors.append("result.findings must be a list")
        findings = []
    coverage = res.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("result.coverage must be an object")
        coverage = {}
    text = ""
    claim_sentences = set()
    source_quotes = {}
    if case_obj and isinstance(case_obj, dict):
        if isinstance(case_obj.get("text"), str):
            text = case_obj.get("text") or ""
        for c in (case_obj.get("claims") or []):
            if isinstance(c, dict) and c.get("sentence"):
                claim_sentences.add(str(c.get("sentence")).strip())
        for s in (case_obj.get("sources") or []):
            if isinstance(s, dict) and s.get("id") is not None:
                source_quotes[str(s.get("id"))] = str(s.get("quote") or "").strip()
    seen_ids = set()
    for i, f in enumerate(findings):
        if not isinstance(f, dict):
            errors.append("finding[%d] must be an object" % i)
            continue
        fid = f.get("id")
        if not _s(fid):
            errors.append("finding[%d].id missing" % i)
        elif str(fid) in seen_ids:
            errors.append("duplicate finding id: %s" % fid)
        else:
            seen_ids.add(str(fid))
        if not _s(f.get("quote")):
            errors.append("finding[%d].quote missing or empty" % i)
            q = ""
        else:
            q = str(f.get("quote")).strip()
            if text and q not in text:
                errors.append("finding[%d].quote not found verbatim in provided text" % i)
            if claim_sentences and q not in claim_sentences and (not text or q not in text):
                warnings.append("finding[%d].quote does not match a claim sentence exactly" % i)
        loc = f.get("location")
        if not isinstance(loc, dict):
            errors.append("finding[%d].location must be an object" % i)
        else:
            for key in ("paragraph", "sentence", "char_offset"):
                v = loc.get(key)
                if not isinstance(v, int) or isinstance(v, bool):
                    errors.append("finding[%d].location.%s must be an integer" % (i, key))
            if isinstance(loc.get("paragraph"), int) and loc["paragraph"] < 0:
                errors.append("finding[%d].location.paragraph negative" % i)
            if isinstance(loc.get("sentence"), int) and loc["sentence"] < 0:
                errors.append("finding[%d].location.sentence negative" % i)
            off = loc.get("char_offset")
            if isinstance(off, int) and not isinstance(off, bool):
                if off < -1:
                    errors.append("finding[%d].location.char_offset invalid: %d" % (i, off))
                elif text and q and q in text:
                    if off == -1:
                        errors.append("finding[%d].location.char_offset is -1 although quote exists in text" % i)
                    elif text[off:off + len(q)] != q:
                        errors.append("finding[%d].location.char_offset=%d does not match quote in text" % (i, off))
        if f.get("judgement") not in JUDGEMENTS:
            errors.append("finding[%d].judgement invalid: %r" % (i, f.get("judgement")))
        if f.get("severity") not in SEVERITIES:
            errors.append("finding[%d].severity invalid: %r" % (i, f.get("severity")))
        if f.get("type") not in TYPES:
            errors.append("finding[%d].type invalid: %r" % (i, f.get("type")))
        if not _s(f.get("revision_suggestion")):
            errors.append("finding[%d].revision_suggestion missing" % i)
        ev = f.get("evidence")
        if not isinstance(ev, dict) or not ev:
            errors.append("finding[%d].evidence missing" % i)
            ev = {}
        if f.get("judgement") in EVIDENCE_REQUIRED:
            if not _s(ev.get("source_id")) or not _s(ev.get("quote")):
                errors.append("finding[%d] %s needs evidence.source_id and evidence.quote" % (i, f.get("judgement")))
        if source_quotes and _s(ev.get("source_id")) and _s(ev.get("quote")):
            sid = str(ev.get("source_id"))
            if sid in source_quotes and source_quotes[sid]:
                eq = str(ev.get("quote")).strip()
                if eq not in source_quotes[sid] and source_quotes[sid] not in eq:
                    errors.append("finding[%d].evidence.quote does not match source %s" % (i, sid))
        if f.get("judgement") == "unverifiable" and not (_s(ev.get("detail")) or _s(ev.get("source_id")) or ev.get("source_ids")):
            errors.append("finding[%d] unverifiable needs evidence detail/source" % i)
        level = f.get("support_level")
        if level is not None and level not in SUPPORT_LEVELS:
            errors.append("finding[%d].support_level invalid: %r" % (i, level))
        if f.get("judgement") == "partial_support" and level != "partial":
            errors.append("finding[%d] partial_support must carry support_level=partial" % i)
        if f.get("judgement") == "unverifiable" and level == "full":
            errors.append("finding[%d] unverifiable cannot carry support_level=full" % i)
    for key in ("n_claims", "n_reviewed", "n_findings"):
        v = coverage.get(key)
        if not _count(v):
            errors.append("result.coverage.%s must be a non-negative integer" % key)
    n_claims = coverage.get("n_claims")
    n_reviewed = coverage.get("n_reviewed")
    if _count(n_claims) and _count(n_reviewed) and n_reviewed > n_claims:
        errors.append("coverage.n_reviewed > n_claims")
    if _count(n_claims) and n_claims == 0 and findings:
        errors.append("findings present but coverage.n_claims == 0 (fabrication)")
    if _count(coverage.get("n_findings")) and coverage["n_findings"] != len(findings):
        errors.append("coverage.n_findings != len(findings)")
    dims = coverage.get("dimensions_checked")
    if not isinstance(dims, list):
        errors.append("coverage.dimensions_checked must be a list")
    elif not dims and code == "success":
        # nothing could be examined: the honest status is partial/unable, not success
        errors.append("coverage.dimensions_checked is empty but status is success")
    if isinstance(dims, list):
        # dimensions_checked must name task classes only; nothing else may be presented as examined
        outside = [d for d in dims if d not in TYPES]
        if outside:
            errors.append("coverage.dimensions_checked has names outside the six classes: %r" % (outside,))
        if len(set(dims)) != len(dims):
            errors.append("coverage.dimensions_checked has duplicates")
        not_checked = coverage.get("dimensions_not_checked")
        if not_checked is not None:
            names = [x.get("dimension") if isinstance(x, dict) else None for x in not_checked] if isinstance(not_checked, list) else None
            if names is None or any(n not in TYPES for n in names):
                errors.append("coverage.dimensions_not_checked must list the six-class dimensions that were not checked")
            else:
                if set(names) & set(dims):
                    errors.append("coverage.dimensions_not_checked overlaps dimensions_checked")
                if (set(names) | set(dims)) != set(TYPES):
                    errors.append("dimensions_checked + dimensions_not_checked must cover the six classes")
        reviews = coverage.get("dimension_reviews")
        if reviews is not None:
            if not isinstance(reviews, list):
                errors.append("coverage.dimension_reviews must be a list")
                reviews = []
            for i, r in enumerate(reviews):
                if not isinstance(r, dict) or r.get("dimension") not in TYPES or not _s(r.get("note")):
                    errors.append("dimension_reviews[%d] needs a six-class dimension and a note" % i)
                elif r["dimension"] not in dims:
                    errors.append("dimension_reviews[%d] names %s but it is not in dimensions_checked" % (i, r["dimension"]))
        if _count(n_reviewed) and n_reviewed == 0 and dims:
            reviewed_by_note = {r.get("dimension") for r in (reviews or []) if isinstance(r, dict) and _s(r.get("note"))}
            if not set(dims).issubset(reviewed_by_note):
                errors.append("coverage.dimensions_checked claims checked dimensions despite n_reviewed == 0")
    assessments = coverage.get("support_assessments")
    if assessments is not None and not isinstance(assessments, list):
        errors.append("coverage.support_assessments must be a list")
        assessments = None
    tally = {level: 0 for level in SUPPORT_LEVELS}
    if assessments is not None:
        for i, a in enumerate(assessments):
            if not isinstance(a, dict) or not _s(a.get("claim_id")) or a.get("support_level") not in SUPPORT_LEVELS:
                errors.append("support_assessments[%d] needs claim_id and a valid support_level" % i)
            else:
                tally[a["support_level"]] += 1
        if _count(n_reviewed) and len(assessments) != n_reviewed:
            errors.append("coverage.support_assessments does not match n_reviewed")
    summary = coverage.get("support_summary")
    if summary is not None:
        if not isinstance(summary, dict) or any(not _count(summary.get(k)) for k in SUPPORT_LEVELS):
            errors.append("coverage.support_summary must count full/partial/none/undeterminable")
        elif assessments is not None and any(summary.get(k) != tally[k] for k in SUPPORT_LEVELS):
            errors.append("coverage.support_summary does not match support_assessments")
    if "scope_note" in coverage and not isinstance(coverage.get("scope_note"), str):
        errors.append("coverage.scope_note must be a string")
    if not _s(res.get("summary")):
        errors.append("result.summary missing or empty")
    ev = obj.get("evidence")
    if not isinstance(ev, list) or not ev:
        errors.append("evidence must be a non-empty list")
    else:
        for e in ev:
            if not isinstance(e, dict) or not _s(e.get("material_id")) or not _s(e.get("supports")):
                errors.append("evidence entries need material_id and supports")
    if code not in STATUS:
        errors.append("status.code invalid: %r" % (code,))
    if code != "success" and not _s(st.get("reason")):
        errors.append("non-success status needs reason")
    if code == "success" and _count(n_claims) and n_claims == 0:
        errors.append("status success but coverage.n_claims == 0")
    if code == "success" and _count(n_reviewed) and n_reviewed == 0:
        errors.append("status success but coverage.n_reviewed == 0")
    if not isinstance(obj.get("uncertainties"), list):
        errors.append("uncertainties must be a list")
    if findings and not any(f.get("judgement") for f in findings):
        errors.append("findings lack judgements")
    if case_obj and isinstance(case_obj, dict):
        contract = case_obj.get("output_contract")
        if isinstance(contract, dict):
            for field in contract:
                if field not in obj and field not in res and field != "case_id":
                    warnings.append("output_contract field not present: %s" % field)
            for field in obj:
                if field not in contract and field not in ("case_id", "result", "evidence", "status", "uncertainties"):
                    warnings.append("extra top-level field: %s" % field)
    if findings == [] and _count(n_claims) and n_claims > 0:
        warnings.append("findings is empty: state that no verifiable problem was found, with coverage")
    return errors, warnings


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("--case", default="")
    args = ap.parse_args(argv)
    try:
        with open(args.result, "r", encoding="utf-8-sig") as f:
            obj = json.load(f)
        case_obj = None
        if args.case:
            with open(args.case, "r", encoding="utf-8-sig") as f:
                case_obj = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        errors, warnings = validate(obj, case_obj)
    except (TypeError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    for w in warnings:
        print("WARNING: " + w)
    for e in errors:
        print("ERROR: " + e)
    print("RESULT: %s (%d errors, %d warnings)" % ("VALID" if not errors else "INVALID", len(errors), len(warnings)))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
