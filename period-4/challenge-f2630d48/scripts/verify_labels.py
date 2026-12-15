#!/usr/bin/env python3
"""verify_labels.py -- enforce the scientific-integrity rules on a render plan.

Given the trusted text supplied by the case and the render plan that was (or
will be) sent to the image model, this script checks every rule that the G04
task grades:

* ``C1 verbatim``       -- planned text equals the supplied correct text.
* ``C2 qualifiers``     -- no unit, number, ``\u00b1``, subscript, superscript,
                           Greek symbol or ``n =`` qualifier was dropped.
* ``C3 language``       -- the rendered language set equals the required one;
                           no language was added and none was switched.
* ``C4 no-abbreviation``-- the planned text is not a shortened form of the
                           supplied text (no ellipsis, no truncation).
* ``C5 targets-only``   -- only declared target labels carry new text.
* ``C6 non-target``     -- the protected, non-target element list is unchanged.

Exit code 0 = all mandatory checks pass, 1 = at least one failure.

Pure Python 3.9+ standard library. Importable and runnable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from plan_layout import (extract_qualifiers, LANGS, force_utf8_stdout,  # noqa: E402
                         _UNITS as UNITS)

VERSION = "1.0.0"

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_RE = re.compile(r"[A-Za-z]")
ELLIPSIS_RE = re.compile(r"(\u2026|\.\.\.)")

# A standalone run of up to 5 Latin/unit characters, e.g. "nm", "kPa", "°C".
_UNIT_TOKEN_RE = re.compile(r"(?<![A-Za-z\u00b5\u00b0])[A-Za-z\u00b5\u00b0]{1,5}(?![A-Za-z])")


def norm(s: str) -> str:
    """Normalise for comparison without changing information content."""
    s = unicodedata.normalize("NFC", str(s))
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    return s.strip()


def squash(s: str) -> str:
    """Whitespace-insensitive form used for verbatim comparison."""
    return re.sub(r"\s+", "", norm(s))


def detect_language(text: str):
    """Return the set of languages actually present in ``text``.

    Raw glyph detection: any CJK character counts as Chinese, any Latin letter
    as English. Use :func:`language_signal` for the language *requirement*; this
    function is kept for callers that want the literal glyph inventory.
    """
    langs = set()
    if CJK_RE.search(text):
        langs.add("zh")
    if LATIN_RE.search(text):
        langs.add("en")
    return langs


def strip_numbers_and_units(text: str) -> str:
    """Remove numeric values, units and sample-size declarations.

    ``n = 24, ± 0.5 nm`` and ``T = 300 K`` carry no language: the digits are the
    data, the letters are units or variable symbols. Removing them first is what
    lets a pure-quantity label be recognised as language-neutral instead of
    being judged "English" (and then failing a Chinese case for "missing
    Chinese"), or worse, tempting the Skill to invent a translation.
    """
    s = str(text)
    s = re.sub(r"\b[nN]\s*=\s*\d+(?:\.\d+)?", " ", s)
    s = re.sub(r"\d+(?:\.\d+)?(?:\s*[eE][+-]?\d+)?", " ", s)
    s = _UNIT_TOKEN_RE.sub(lambda m: " " if m.group(0) in UNITS else m.group(0), s)
    return s


def latin_words(text: str):
    """Lower-cased Latin words of 2+ letters left after removing units/numbers.

    Two letters minimum so that single-letter variable symbols (``T``, ``n``,
    ``x``) are not mistaken for English prose.
    """
    return {w.lower() for w in re.findall(r"[A-Za-z]{2,}", strip_numbers_and_units(text))}


def cjk_chars(text: str):
    return set(CJK_RE.findall(str(text)))


def language_signal(text: str):
    """The languages a label actually *requires*, ignoring units and numbers."""
    s = strip_numbers_and_units(text)
    langs = set()
    if CJK_RE.search(s):
        langs.add("zh")
    if re.search(r"[A-Za-z]{2,}", s):
        langs.add("en")
    return langs


def expected_parts(label, language):
    """The supplied parts that the required language demands."""
    parts = label.get("parts")
    if isinstance(parts, dict) and parts:
        wanted = ["zh", "en"] if language == "bilingual" else [language]
        return {k: str(parts[k]) for k in wanted
                if parts.get(k) is not None and str(parts[k]).strip() != ""}
    text = label.get("text")
    return {"*": str(text)} if text is not None else {}


def planned_text(entry) -> str:
    return "\n".join(line["text"] for line in entry.get("lines", []))


def check_case(request: dict, plan: dict, rendered=None):
    checks = []
    language = plan.get("output_language") or request.get("output_language") or "en"
    req_labels = {str(l.get("id")): l for l in request.get("labels", [])}
    plan_labels = {str(e.get("id")): e for e in plan.get("labels", [])}
    rendered_map = {str(k): str(v) for k, v in (rendered or {}).items()}
    text_source = "rendered" if rendered is not None else "planned"

    def add(cid, name, ok, detail, mandatory=True):
        checks.append({
            "id": cid, "name": name, "passed": bool(ok),
            "detail": detail, "mandatory": mandatory,
        })

    # ---- C5: only declared target labels carry new text -------------------
    extra = sorted(set(plan_labels) - set(req_labels))
    missing = sorted(set(req_labels) - set(plan_labels))
    add("C5", "targets-only",
        not extra and not missing,
        "planned ids=%s; declared target ids=%s%s%s" % (
            sorted(plan_labels), sorted(req_labels),
            ("; UNDECLARED planned: %s" % extra) if extra else "",
            ("; MISSING targets: %s" % missing) if missing else ""))

    # ---- per-label checks -------------------------------------------------
    for lid, req in req_labels.items():
        entry = plan_labels.get(lid)
        if entry is None:
            continue

        # C0: in rendered mode every target must have been transcribed from the
        # produced image. A missing transcription is a failure, not a pass:
        # otherwise "not looked at" would score the same as "verified correct".
        if text_source == "rendered" and lid not in rendered_map:
            add("C0:%s" % lid, "rendered-text-present", False,
                "the produced image carries no transcribed text for this label, "
                "so its rendered text was not verified")
            continue

        if text_source == "rendered":
            ptxt = rendered_map[lid]
        else:
            ptxt = planned_text(entry)
        exp_parts = expected_parts(req, language)
        exp_all = "\n".join(exp_parts.values())

        # C1 verbatim -------------------------------------------------------
        ok1 = squash(ptxt) == squash(exp_all)
        if not ok1:
            # Distinguish "wrong language part chosen" from "wrong characters".
            for key, val in exp_parts.items():
                if squash(ptxt) == squash(val):
                    ok1 = True
                    break
        add("C1:%s" % lid, "verbatim", ok1,
            "%s=%r supplied=%r" % (text_source, ptxt, exp_all))

        # C2 qualifiers -----------------------------------------------------
        exp_q = extract_qualifiers(exp_all)
        got_q = extract_qualifiers(ptxt)
        got_sq = {squash(q) for q in got_q}
        lost = [q for q in exp_q if squash(q) not in got_sq]
        add("C2:%s" % lid, "qualifiers-kept", not lost,
            "lost=%s; supplied qualifiers=%s" % (lost, exp_q) if lost
            else "all %d qualifier(s) retained" % len(exp_q))

        # C3 language -------------------------------------------------------
        # A label whose supplied text carries no language-bearing glyph (pure
        # numbers, units, variable symbols, e.g. "n = 24, \u00b1 0.5 nm") is
        # language-neutral: it imposes no language requirement in any mode.
        got_langs = language_signal(ptxt)
        exp_langs = language_signal(exp_all)
        bad = []
        if not exp_langs:
            detail3 = ("label text %r is language-neutral (no CJK and no Latin "
                       "word after units/numbers are removed); no language "
                       "requirement applies" % exp_all)
        elif language == "zh":
            if "zh" not in got_langs:
                bad.append("no Chinese text present although 'zh' was required")
            extra = sorted(latin_words(ptxt) - latin_words(exp_all))
            if extra:
                bad.append("English word(s) %s are not in the supplied Chinese "
                           "text; the language must not be switched" % extra)
            detail3 = "; ".join(bad) if bad else (
                "language set=%s (required zh; no unexpected English word)"
                % sorted(got_langs))
        elif language == "en":
            if "zh" in got_langs and "zh" not in exp_langs:
                bad.append("Chinese text present although 'en' was required "
                           "(language must not be switched)")
            if "en" not in got_langs:
                bad.append("no English text present although 'en' was required")
            detail3 = "; ".join(bad) if bad else ("language set=%s (required en)"
                                                  % sorted(got_langs))
        elif language == "bilingual":
            # Only the parts that the supplied text actually carries are required.
            for want in sorted(exp_langs):
                if want not in got_langs:
                    bad.append("bilingual output is missing its '%s' part" % want)
            detail3 = "; ".join(bad) if bad else (
                "language set=%s (required bilingual %s)"
                % (sorted(got_langs), sorted(exp_langs)))
        else:
            detail3 = "unknown required language %r" % language
            bad.append(detail3)
        add("C3:%s" % lid, "language-version", not bad, detail3)

        # C4 no abbreviation ------------------------------------------------
        bad4 = []
        if ELLIPSIS_RE.search(ptxt):
            bad4.append("contains an ellipsis, which shortens supplied text")
        if len(squash(ptxt)) < len(squash(exp_all)):
            bad4.append("%s text is shorter than the supplied text "
                        "(%d < %d chars)" % (text_source, len(squash(ptxt)),
                                             len(squash(exp_all))))
        add("C4:%s" % lid, "no-abbreviation", not bad4,
            "; ".join(bad4) if bad4 else "no shortening detected")

    # ---- C6: protected non-target elements -------------------------------
    protected = request.get("protected_non_target") or []
    reported = {str(p.get("id")) for p in (plan.get("protected_non_target") or [])}
    reported |= {str(x) for x in (plan.get("protected_confirmed") or [])}
    unconfirmed = [str(p.get("id")) for p in protected
                   if str(p.get("id")) not in reported]
    add("C6", "non-target-preserved",
        not unconfirmed,
        ("unconfirmed protected elements: %s" % unconfirmed) if unconfirmed
        else ("%d protected element(s) confirmed unchanged" % len(protected)),
        mandatory=bool(protected))

    failed = [c for c in checks if c["mandatory"] and not c["passed"]]
    return {
        "schema": "g04-verification/v1",
        "verifier": "verify_labels.py " + VERSION,
        "case_id": plan.get("case_id") or request.get("case_id"),
        "output_language": language,
        "text_source": text_source,
        "checks": checks,
        "failed": [c["id"] for c in failed],
        "passed": not failed,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Verify a render plan against the case's supplied text.")
    ap.add_argument("--request", required=True, help="layout request / case JSON")
    ap.add_argument("--plan", required=True, help="render plan JSON from plan_layout.py")
    ap.add_argument("--rendered",
                    help="JSON object mapping label id -> the text actually "
                         "visible in the produced image. When given, C1-C4 judge "
                         "the rendered text instead of the planned text; this is "
                         "the post-render verification step.")
    ap.add_argument("-o", "--out", help="write the verification record here")
    ap.add_argument("--json", action="store_true", help="print JSON (default: text)")
    ap.add_argument("--version", action="version", version="verify_labels " + VERSION)
    args = ap.parse_args(argv)

    force_utf8_stdout()

    with open(args.request, "r", encoding="utf-8") as fh:
        request = json.load(fh)
    with open(args.plan, "r", encoding="utf-8") as fh:
        plan = json.load(fh)

    if "labels" not in request:
        from plan_layout import build_request_from_case
        request = build_request_from_case(request)

    rendered = None
    if args.rendered:
        try:
            with open(args.rendered, "r", encoding="utf-8") as fh:
                rendered = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print("error: cannot read --rendered JSON: %s" % exc, file=sys.stderr)
            return 2
        if not isinstance(rendered, dict):
            print("error: --rendered must be a JSON object of label-id -> text",
                  file=sys.stderr)
            return 2

    record = check_case(request, plan, rendered)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(record, fh, ensure_ascii=False, indent=2)
            fh.write("\n")

    if args.json:
        print(json.dumps(record, ensure_ascii=False, indent=2))
    else:
        print("verify_labels %s  case=%s  language=%s  text=%s"
              % (VERSION, record["case_id"], record["output_language"],
                 record["text_source"]))
        for c in record["checks"]:
            mark = "PASS" if c["passed"] else "FAIL"
            tag = "" if c["mandatory"] else " (advisory)"
            print("  [%s] %-22s %s%s" % (mark, c["id"], c["name"], tag))
            if not c["passed"]:
                print("         %s" % c["detail"])
        print("\nRESULT: %s" % ("PASS" if record["passed"] else "FAIL"))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
