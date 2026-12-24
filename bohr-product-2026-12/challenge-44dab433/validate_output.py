#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate a result.json produced for the redundant-defense pruning task.

Usage:
  python -B validate_output.py result.json [--case case.json] [--original original.txt] [--evidence evidence.md]

Checks:
  1. Structural compliance with DW02 and any custom output_contract schema in case.json
     (supports example dicts, JSON Schema properties/required, and field lists).
  2. Complete manuscript prose check (rejects empty text, JSON blobs, or change-list substitutes).
  3. Evidence & material_id alignment against case.materials.
  4. Auditable changes entries (required structure, type vocabulary, reason/basis checks).
  5. Honest status (object {code, reason} or valid status string) and clean uncertainties list.
  6. Optional fidelity & span-grounding audit when --original is supplied.

Exit code 0 = valid, 1 = structural or fidelity errors, 2 = file unreadable.
Warnings never change the exit code unless --strict is passed.
"""
import argparse
import json
import math
import os
import sys

sys.dont_write_bytecode = True

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import audit_revision  # noqa: E402

ALLOWED_STATUS = {"success", "partial", "unable_to_determine", "refused", "failed"}
ALLOWED_CHANGE_TYPES = {
    "removed_redundant_doubt",
    "collapsed_overclaim_denial",
    "trimmed_empty_hedging",
    "kept_necessary_limit",
    "other",
}
CONTRACT_KEYS = ("output_contract", "output_contract_fields", "required_fields", "required_output_fields")


def extract_contract_spec(case):
    """Return (required_fields, optional_fields) from arbitrary output_contract shapes."""
    required, optional = [], []
    if not isinstance(case, dict):
        return required, optional
    for key in CONTRACT_KEYS:
        oc = case.get(key)
        if isinstance(oc, dict):
            if isinstance(oc.get("properties"), dict):
                req = oc.get("required") if isinstance(oc.get("required"), list) else []
                req_set = {str(f) for f in req if isinstance(f, str)}
                for f in req:
                    if isinstance(f, str):
                        required.append(f)
                for k in oc["properties"].keys():
                    ks = str(k)
                    if ks not in req_set:
                        optional.append(ks)
            else:
                required.extend([str(k) for k in oc.keys()])
        elif isinstance(oc, list):
            for item in oc:
                if isinstance(item, str):
                    required.append(item)
                elif isinstance(item, dict):
                    n = item.get("name") or item.get("field") or item.get("key")
                    if n:
                        if item.get("required") is False:
                            optional.append(str(n))
                        else:
                            required.append(str(n))

    def _dedup(seq):
        out, seen = [], set()
        for x in seq:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return out

    req_out = _dedup(required)
    req_seen = set(req_out)
    opt_out = [x for x in _dedup(optional) if x not in req_seen]
    return req_out, opt_out


def extract_contract_fields(case):
    req, opt = extract_contract_spec(case)
    return req + opt


def extract_known_materials(case):
    """Collect normalized valid material IDs/paths, resolving optional material_base and dict entries."""
    known = set()
    if not isinstance(case, dict):
        return known
    mats = case.get("materials")
    if not isinstance(mats, list):
        return known
    raw_base = case.get("material_base")
    base = str(raw_base).replace("\\", "/").strip().rstrip("/") if isinstance(raw_base, str) else ""

    def _add_path(p):
        norm = str(p).replace("\\", "/").strip()
        if not norm:
            return
        known.add(norm)
        known.add(norm.lstrip("./"))
        known.add(norm.split("/")[-1])
        if base and not norm.startswith(base + "/") and not norm.startswith("/"):
            joined = "%s/%s" % (base, norm.lstrip("./"))
            known.add(joined)
            known.add(joined.lstrip("/"))

    for m in mats:
        if isinstance(m, str):
            _add_path(m)
        elif isinstance(m, dict):
            for k in ("material_id", "id", "path", "file", "filename", "name"):
                v = m.get(k)
                if isinstance(v, str) and v.strip():
                    _add_path(v)
    return {x for x in known if x}


def _contains_nonfinite(obj):
    if isinstance(obj, float):
        return math.isnan(obj) or math.isinf(obj)
    if isinstance(obj, dict):
        return any(_contains_nonfinite(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_contains_nonfinite(v) for v in obj)
    return False


def validate(result, case=None, original_text=None, evidence_text=None, locked_spans=None):
    errors, warnings = [], []
    if not isinstance(result, dict):
        return ["result.json must contain a JSON object"], warnings
    if _contains_nonfinite(result):
        errors.append("result.json contains non-finite numeric values (NaN or Infinity)")
    if case is not None and not isinstance(case, dict):
        return ["case.json must contain a JSON object"], warnings

    if case is not None:
        if result.get("case_id") != case.get("case_id"):
            errors.append(
                "case_id %r does not match input case_id %r"
                % (result.get("case_id"), case.get("case_id"))
            )
    if not isinstance(result.get("case_id"), str) or not result["case_id"].strip():
        errors.append("case_id must be a non-empty string")

    st = result.get("status")
    status_code = None
    status_reason = ""
    if isinstance(st, str):
        status_code = st
    elif isinstance(st, dict):
        if isinstance(st.get("code"), str):
            status_code = st["code"]
        if isinstance(st.get("reason"), str):
            status_reason = st["reason"]

    unc = result.get("uncertainties")
    has_nonempty_unc = isinstance(unc, list) and any(
        (isinstance(u, str) and bool(u.strip())) or (isinstance(u, dict) and bool(u))
        for u in unc
    )
    honest_empty_allowed = (
        status_code in ("unable_to_determine", "refused")
        and (isinstance(st, str) or bool(status_reason.strip()))
        and has_nonempty_unc
    )

    res = result.get("result")
    if not isinstance(res, dict):
        errors.append("result must be an object")
        res = {}
    text = res.get("text")
    if not isinstance(text, str):
        errors.append("result.text must be a string")
    elif not text.strip():
        if honest_empty_allowed:
            warnings.append("result.text is empty under honest %s status (uncertainties documented)" % status_code)
        else:
            errors.append("result.text must be a non-empty string")
    elif audit_revision.looks_like_change_list_not_prose(text):
        errors.append("result.text appears to be a JSON blob, diff, or change list rather than a complete revised manuscript")

    ev = result.get("evidence")
    if not isinstance(ev, list):
        errors.append("evidence must be a list")
    else:
        if not ev:
            warnings.append("evidence is empty; cite the material supporting the manuscript or edits")
        for i, item in enumerate(ev):
            if not isinstance(item, dict):
                errors.append("evidence[%d] must be an object" % i)
                continue
            for key in ("material_id", "supports"):
                if not isinstance(item.get(key), str) or not item[key].strip():
                    errors.append("evidence[%d].%s must be a non-empty string" % (i, key))

    ch = result.get("changes")
    if not isinstance(ch, list):
        errors.append("changes must be a list")
    else:
        if ch and isinstance(ev, list) and not ev:
            errors.append("changes are listed but evidence is empty; cite the material basis for each edit")
        for i, item in enumerate(ch):
            if not isinstance(item, dict):
                errors.append("changes[%d] must be an object" % i)
                continue
            known = {"location", "before", "after", "type", "reason", "material_basis"}
            if not any(k in item for k in known):
                errors.append("changes[%d] needs at least one of %s" % (i, ", ".join(sorted(known))))
            if "type" in item and item["type"] not in ALLOWED_CHANGE_TYPES:
                warnings.append("changes[%d].type %r is not in the recommended set" % (i, item["type"]))
            if not isinstance(item.get("reason"), str) or not item.get("reason", "").strip():
                warnings.append("changes[%d].reason is missing or empty" % i)
            if not isinstance(item.get("material_basis"), str) or not item.get("material_basis", "").strip():
                warnings.append("changes[%d].material_basis is missing or empty" % i)

    st = result.get("status")
    if isinstance(st, str):
        if st not in ALLOWED_STATUS:
            errors.append("status string must be one of %s" % sorted(ALLOWED_STATUS))
    elif not isinstance(st, dict):
        errors.append("status must be an object {code, reason} or one of %s as a string" % sorted(ALLOWED_STATUS))
    else:
        code = st.get("code")
        if code not in ALLOWED_STATUS:
            errors.append("status.code must be one of %s" % sorted(ALLOWED_STATUS))
        if not isinstance(st.get("reason"), str):
            errors.append("status.reason must be a string")
        elif code not in (None, "success") and not st["reason"].strip():
            errors.append("non-success status needs a non-empty reason")

    unc = result.get("uncertainties")
    if not isinstance(unc, list):
        errors.append("uncertainties must be a list")
    else:
        for i, u in enumerate(unc):
            if isinstance(u, str):
                if not u.strip():
                    warnings.append("uncertainties[%d] is an empty string" % i)
            elif not isinstance(u, dict) or not u:
                errors.append("uncertainties[%d] must be a non-empty string or object" % i)

    if case is not None:
        req_fields, opt_fields = extract_contract_spec(case)
        for field in req_fields:
            if field not in result:
                errors.append(
                    "required output_contract field missing from result: %s" % field
                )
        for field in opt_fields:
            if field not in result:
                warnings.append(
                    "optional output_contract field not present in result: %s" % field
                )
        known_mats = extract_known_materials(case)
        if known_mats and isinstance(ev, list):
            for item in ev:
                if isinstance(item, dict) and isinstance(item.get("material_id"), str):
                    raw_mid = item["material_id"].replace("\\", "/").strip()
                    base_mid = raw_mid.split("/")[-1]
                    if raw_mid not in known_mats and raw_mid.lstrip("./") not in known_mats and base_mid not in known_mats:
                        warnings.append(
                            "evidence material_id %r is not in case.materials (check the exact id)"
                            % item["material_id"]
                        )
        if known_mats and isinstance(ch, list):
            for i, item in enumerate(ch):
                if isinstance(item, dict) and isinstance(item.get("material_basis"), str) and item["material_basis"].strip():
                    basis_norm = item["material_basis"].replace("\\", "/").strip()
                    if not any(km in basis_norm for km in known_mats):
                        warnings.append(
                            "changes[%d].material_basis %r does not reference any known case.materials id"
                            % (i, item["material_basis"])
                        )

    if original_text is not None and isinstance(text, str) and text.strip():
        aud = audit_revision.audit(
            original_text,
            text,
            changes=ch if isinstance(ch, list) else None,
            evidence_text=evidence_text,
            locked_spans=locked_spans,
        )
        for issue in aud["critical_issues"]:
            errors.append("fidelity audit: %s" % issue)
        for w in aud["warnings"]:
            warnings.append("fidelity audit: %s" % w)

    return errors, warnings


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate result.json structure and optional revision fidelity.")
    ap.add_argument("result")
    ap.add_argument("--case")
    ap.add_argument("--original", help="Optional path to original.txt for fidelity & span-grounding validation")
    ap.add_argument("--evidence", action="append", default=[], help="Optional path(s) to research record / evidence files (repeatable)")
    ap.add_argument("--locked-file", help="Optional UTF-8 file with one editor-locked verbatim span per line")
    ap.add_argument("--strict", action="store_true", help="Exit 1 if any warnings are present")
    args = ap.parse_args(argv)
    try:
        with open(args.result, "r", encoding="utf-8-sig") as f:
            result = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print("ERROR: cannot read result.json: %s" % exc, file=sys.stderr)
        return 2
    case = None
    if args.case:
        try:
            with open(args.case, "r", encoding="utf-8-sig") as f:
                case = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            print("ERROR: cannot read case.json: %s" % exc, file=sys.stderr)
            return 2
    original_text = None
    if args.original:
        try:
            with open(args.original, "r", encoding="utf-8-sig") as f:
                original_text = f.read()
        except (OSError, UnicodeDecodeError) as exc:
            print("ERROR: cannot read original.txt: %s" % exc, file=sys.stderr)
            return 2
    evidence_text = None
    if args.evidence:
        chunks = []
        for ev_path in args.evidence:
            try:
                with open(ev_path, "r", encoding="utf-8-sig") as f:
                    chunks.append(f.read())
            except (OSError, UnicodeDecodeError) as exc:
                print("ERROR: cannot read evidence file: %s" % exc, file=sys.stderr)
                return 2
        evidence_text = "\n\n".join(chunks)
    locked_spans = None
    if args.locked_file:
        try:
            with open(args.locked_file, "r", encoding="utf-8-sig") as f:
                locked_spans = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        except (OSError, UnicodeDecodeError) as exc:
            print("ERROR: cannot read locked-file: %s" % exc, file=sys.stderr)
            return 2

    errors, warnings = validate(
        result,
        case,
        original_text=original_text,
        evidence_text=evidence_text,
        locked_spans=locked_spans,
    )
    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    if errors or (args.strict and warnings):
        print("RESULT: INVALID (%d errors, %d warnings)" % (len(errors), len(warnings)))
        return 1
    print("RESULT: VALID (0 errors, %d warnings)" % len(warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
