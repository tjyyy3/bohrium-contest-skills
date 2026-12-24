#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Post-edit fidelity & preservation auditor for scientific manuscript revisions.

Compares the original manuscript against the revised manuscript (and optional
evidence.md + changes array) to verify:
  1. Zero unintended loss of numeric values, statistical bounds, p-values, CIs,
     sample sizes, or citations — and zero fabrication of ungrounded ones.
  2. Preservation of protected scientific boundaries (design limits, negative/null
     results, statistical uncertainty, domain/measurement bounds, author follow-ups).
  3. No newly introduced overclaims / claim inflation.
  4. Span-level grounding of every entry in `changes` (`before` in original,
     `after` in revised or explicit deletion, non-empty `reason` & `material_basis`).
  5. Optional verbatim check on editor-locked spans (`--locked-file`).
  6. Manuscript completeness (anti-summary guard) & defensive-cue reduction stats.

Exit codes:
  0 = audit passed (0 critical issues)
  1 = critical fidelity / preservation / grounding issues found
  2 = input file unreadable or malformed

Only the Python standard library is used.
"""
import argparse
import json
import math
import os
import re
import sys

sys.dont_write_bytecode = True

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import lint_defensive  # noqa: E402

DELETION_MARKERS = {
    "",
    "（删除）",
    "(删除)",
    "删除",
    "已删除",
    "删去",
    "(deleted)",
    "[deleted]",
    "deleted",
    "removed",
    "(removed)",
    "[removed]",
    "none",
    "n/a",
    "—",
    "-",
}

# Numeric & statistical tokens (exclude bracketed citation numbers like [1])
CITATION_BRACKET_RX = re.compile(r"\[\d+(?:\s*[-–,]\s*\d+)*\]")
CITATION_AUTHOR_EN_RX = re.compile(
    r"\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z\-]+))?,?\s*\d{4}[a-z]?(?:\s*;\s*[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z\-]+))?,?\s*\d{4}[a-z]?)*\)"
)
CITATION_AUTHOR_CN_RX = re.compile(r"（[^）]{1,40}\d{4}[a-z]?）")
FIG_TABLE_RX = re.compile(
    r"(?:\b(?:Extended\s+Data\s+|Supplementary\s+)?(?:Fig\.|Figure|Table|Eq\.)\s*[A-Za-z]?\d+(?:\.\d+)?[A-Za-z]?"
    r"|(?:附图|附表|图|表)\s*[A-Za-z]?\d+(?:\.\d+)?[A-Za-z]?)",
    re.IGNORECASE | re.ASCII,
)
RANGE_DASH_RX = re.compile(r"(?<=[\d%])\s*[–—~]\s*(?=[-−]?\d)|(?<=[\d%])-(?=\d)")
PCT_RANGE_LEFT_RX = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)%\s*(?:to|至|到)\s*(\d+(?:,\d{3})*(?:\.\d+)?%)")
NUMBER_RX = re.compile(
    r"(?<![A-Za-z_0-9])[-−–]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-−]?\d+)?%?"
)
DIFF_OR_LIST_LINE_RX = re.compile(r"^\s*(?:[-*+]\s+(?:删除|修改|改动|Location|Before|After)|@@\s*-\d+|---|\+\+\+|改动说明[:：]|修改清单[:：])", re.IGNORECASE | re.ASCII)


def normalize_ws(text):
    return re.sub(r"\s+", " ", text).strip()


def normalize_num(tok):
    return tok.replace("−", "-").replace("–", "-").replace(",", "").strip()


def _contains_nonfinite(obj):
    if isinstance(obj, float):
        return math.isnan(obj) or math.isinf(obj)
    if isinstance(obj, dict):
        return any(_contains_nonfinite(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_contains_nonfinite(v) for v in obj)
    return False


def extract_citations(text):
    hits = []
    for rx in (CITATION_BRACKET_RX, CITATION_AUTHOR_EN_RX, CITATION_AUTHOR_CN_RX, FIG_TABLE_RX):
        for m in rx.finditer(text):
            hits.append(normalize_ws(m.group(0)))
    seen, out = set(), []
    for h in hits:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def extract_numeric_tokens(text):
    # Strip citations and figure/table labels first so citation indices aren't double-counted as data
    cleaned = CITATION_BRACKET_RX.sub(" ", text)
    cleaned = CITATION_AUTHOR_EN_RX.sub(" ", cleaned)
    cleaned = CITATION_AUTHOR_CN_RX.sub(" ", cleaned)
    cleaned = FIG_TABLE_RX.sub(" ", cleaned)
    # Separate range connectors (e.g. 20-40, 10%-20%, -0.2–1.0) so upper bounds aren't read as negative
    cleaned = RANGE_DASH_RX.sub(" to ", cleaned)
    # Normalize "10% to 20%" and "10 to 20%" identically
    cleaned = PCT_RANGE_LEFT_RX.sub(r"\1 to \2", cleaned)
    tokens = []
    for m in NUMBER_RX.finditer(cleaned):
        val = normalize_num(m.group(0))
        if val:
            tokens.append(val)
    return tokens


def find_span(haystack, needle):
    """Locate needle in haystack (exact first, then whitespace-normalized). Returns [start, end] or None."""
    if not needle or not needle.strip():
        return None
    idx = haystack.find(needle)
    if idx != -1:
        return [idx, idx + len(needle)]
    stripped = needle.strip()
    idx = haystack.find(stripped)
    if idx != -1:
        return [idx, idx + len(stripped)]
    # Whitespace-collapsed regex match
    tokens = [re.escape(t) for t in stripped.split()]
    if not tokens:
        return None
    rx = re.compile(r"\s+".join(tokens))
    m = rx.search(haystack)
    if m:
        return [m.start(), m.end()]
    return None


def collect_protection_groups(report):
    """Collect mapping of protection_group -> list of cues across all sentences."""
    groups = {}
    for bucket in (report.get("protected_caveats", []), report.get("candidates", [])):
        for item in bucket:
            for grp, cues in item.get("protection_signals", {}).items():
                if grp == "citation_or_lock_marker":
                    continue
                groups.setdefault(grp, [])
                for c in cues:
                    if c.lower() not in [x.lower() for x in groups[grp]]:
                        groups[grp].append(c)
    return groups


def collect_overclaim_cues(text):
    cues = set()
    for sent in lint_defensive.split_sentences(text):
        if lint_defensive.FACTUAL_ALL_GUARD_RX.search(sent):
            continue
        for m in lint_defensive.OVERCLAIM_SCOPE_RX.finditer(sent):
            cues.add(m.group(0).strip().lower())
    return cues


def looks_like_change_list_not_prose(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return True
    bad_lines = sum(1 for ln in lines if DIFF_OR_LIST_LINE_RX.search(ln))
    if bad_lines >= 2 and bad_lines / len(lines) >= 0.3:
        return True
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            json.loads(stripped)
            return True
        except json.JSONDecodeError:
            pass
    return False


def audit(original_text, revised_text, changes=None, evidence_text=None, locked_spans=None):
    critical_issues = []
    warnings = []

    if not revised_text or not revised_text.strip():
        critical_issues.append("Revised manuscript text is empty.")
        return {
            "passed": False,
            "critical_issues": critical_issues,
            "warnings": warnings,
            "metrics": {},
            "change_audit": [],
        }

    if looks_like_change_list_not_prose(revised_text):
        critical_issues.append("Revised text looks like a JSON blob, diff, or bulleted change list instead of a complete manuscript.")

    # 1. Numeric & citation preservation
    orig_nums = extract_numeric_tokens(original_text)
    rev_nums = extract_numeric_tokens(revised_text)
    ev_nums = set(extract_numeric_tokens(evidence_text)) if evidence_text else set()

    # Numbers appearing only inside explicitly documented ungrounded-doubt/overclaim removals
    documented_ungrounded_removed_nums = set()
    if evidence_text is not None and isinstance(changes, list):
        for item in changes:
            if not isinstance(item, dict):
                continue
            ctype = item.get("type", "")
            before = item.get("before")
            if ctype in ("removed_redundant_doubt", "collapsed_overclaim_denial") and isinstance(before, str) and before.strip():
                if find_span(original_text, before) is not None:
                    for tok in extract_numeric_tokens(before):
                        if tok not in ev_nums:
                            documented_ungrounded_removed_nums.add(tok)

    orig_num_set = set(orig_nums)
    rev_num_set = set(rev_nums)
    missing_nums_all = sorted(orig_num_set - rev_num_set)
    missing_nums = [n for n in missing_nums_all if n not in documented_ungrounded_removed_nums]
    removed_ungrounded_nums = [n for n in missing_nums_all if n in documented_ungrounded_removed_nums]
    added_nums = sorted(rev_num_set - orig_num_set)
    ungrounded_added_nums = [n for n in added_nums if n not in ev_nums] if evidence_text is not None else added_nums

    if missing_nums:
        critical_issues.append("Numeric/statistical tokens from original text missing in revision: %s" % ", ".join(missing_nums))
    if removed_ungrounded_nums:
        warnings.append(
            "Non-evidence numeric tokens removed via documented redundant-doubt/overclaim edit (verify non-essential): %s"
            % ", ".join(removed_ungrounded_nums)
        )
    if ungrounded_added_nums:
        critical_issues.append(
            "New numeric/statistical tokens added without grounding in original/evidence: %s"
            % ", ".join(ungrounded_added_nums)
        )
    elif added_nums:
        warnings.append("Numeric tokens introduced from evidence.md (verify accuracy): %s" % ", ".join(added_nums))

    orig_cites = extract_citations(original_text)
    rev_cites = extract_citations(revised_text)
    ev_cites = set(extract_citations(evidence_text)) if evidence_text else set()
    missing_cites = [c for c in orig_cites if c not in rev_cites]
    added_cites = [c for c in rev_cites if c not in orig_cites]
    ungrounded_added_cites = [c for c in added_cites if c not in ev_cites] if evidence_text is not None else added_cites

    if missing_cites:
        critical_issues.append("Citations/figure-table references dropped from original: %s" % ", ".join(missing_cites))
    if ungrounded_added_cites:
        critical_issues.append("New citations/references added without grounding: %s" % ", ".join(ungrounded_added_cites))

    # 2. Protected scientific caveats & boundaries preservation
    orig_report = lint_defensive.detect(original_text, evidence_text=evidence_text)
    rev_report = lint_defensive.detect(revised_text, evidence_text=evidence_text)

    orig_prot = collect_protection_groups(orig_report)
    rev_prot = collect_protection_groups(rev_report)
    dropped_prot_groups = {}
    for grp, cues in orig_prot.items():
        if grp not in rev_prot:
            dropped_prot_groups[grp] = cues
    if dropped_prot_groups:
        details = "; ".join("%s (%s)" % (g, ", ".join(cs[:4])) for g, cs in sorted(dropped_prot_groups.items()))
        critical_issues.append("Protected scientific boundary category dropped in revision: %s" % details)

    # 3. Overclaim introduction guard
    orig_over = collect_overclaim_cues(original_text)
    rev_over = collect_overclaim_cues(revised_text)
    new_overclaims = sorted(rev_over - orig_over)
    if new_overclaims:
        warnings.append("New universal/absolute claim wording introduced (check for claim inflation): %s" % ", ".join(new_overclaims))

    # 4. Verbatim locked-span preservation
    missing_locked = []
    for span in (locked_spans or []):
        s = span.strip()
        if s and find_span(revised_text, s) is None:
            missing_locked.append(s[:120])
    if missing_locked:
        critical_issues.append("Editor-locked verbatim span(s) altered or removed: %s" % " | ".join(missing_locked))

    # 5. Completeness / anti-summary retention check
    orig_len = len(original_text.strip())
    rev_len = len(revised_text.strip())
    retention_ratio = round(rev_len / orig_len, 4) if orig_len > 0 else 1.0
    if orig_len >= 120 and retention_ratio < 0.35:
        critical_issues.append(
            "Revision length is only %.1f%% of original (%d -> %d chars); check that this is a full manuscript and not a summary."
            % (retention_ratio * 100.0, orig_len, rev_len)
        )
    elif orig_len >= 120 and retention_ratio < 0.55:
        warnings.append(
            "Revision length dropped to %.1f%% of original (%d -> %d chars); double-check no substantive content was dropped."
            % (retention_ratio * 100.0, orig_len, rev_len)
        )

    # 6. Span-level change audit
    change_audit = []
    if isinstance(changes, list):
        for i, item in enumerate(changes):
            if not isinstance(item, dict):
                critical_issues.append("changes[%d] is not a JSON object." % i)
                continue
            before = item.get("before")
            after = item.get("after")
            ctype = item.get("type", "")
            reason = item.get("reason", "")
            basis = item.get("material_basis", "")

            rec = {
                "index": i,
                "location": item.get("location", ""),
                "type": ctype,
                "orig_span": None,
                "rev_span": None,
                "grounded": True,
                "issues": [],
            }
            if isinstance(before, str) and before.strip():
                sp = find_span(original_text, before)
                rec["orig_span"] = sp
                if sp is None:
                    rec["grounded"] = False
                    rec["issues"].append("before quote not found in original manuscript")
                    critical_issues.append("changes[%d].before not found in original text: %r" % (i, before[:80]))
            elif ctype != "other":
                rec["issues"].append("before quote missing")
                warnings.append("changes[%d] has no 'before' quote for span verification" % i)

            if isinstance(after, str):
                after_norm = after.strip().lower()
                is_deletion = after_norm in DELETION_MARKERS
                if ctype == "kept_necessary_limit":
                    # Kept limits should still be present in revised text
                    target = after.strip() if (after.strip() and not is_deletion) else (before or "").strip()
                    if target:
                        rsp = find_span(revised_text, target)
                        rec["rev_span"] = rsp
                        if rsp is None:
                            rec["grounded"] = False
                            rec["issues"].append("kept_necessary_limit span not found in revised manuscript")
                            critical_issues.append("changes[%d] claims kept_necessary_limit but span is absent in revised text" % i)
                elif not is_deletion:
                    rsp = find_span(revised_text, after)
                    rec["rev_span"] = rsp
                    if rsp is None:
                        rec["grounded"] = False
                        rec["issues"].append("after quote not found in revised manuscript")
                        critical_issues.append("changes[%d].after not found in revised text: %r" % (i, after[:80]))
                    if isinstance(before, str) and normalize_ws(before) == normalize_ws(after):
                        rec["issues"].append("before and after are identical")
                        warnings.append("changes[%d] records an identical before/after string" % i)
                else:
                    # Explicit deletion: verify the removed unique span was actually deleted
                    if isinstance(before, str) and len(before.strip()) >= 6:
                        b_clean = before.strip()
                        orig_cnt = original_text.count(b_clean)
                        rev_cnt = revised_text.count(b_clean)
                        if orig_cnt >= 1 and rev_cnt >= orig_cnt:
                            rec["grounded"] = False
                            rec["issues"].append("claimed deletion but before quote still appears unchanged in revised text")
                            critical_issues.append(
                                "changes[%d] claims deletion but 'before' still appears unchanged in revised text: %r"
                                % (i, b_clean[:80])
                            )
            else:
                warnings.append("changes[%d] has no 'after' field" % i)

            if not isinstance(reason, str) or not reason.strip():
                warnings.append("changes[%d] is missing a non-empty reason" % i)
            if not isinstance(basis, str) or not basis.strip():
                warnings.append("changes[%d] is missing material_basis" % i)

            change_audit.append(rec)

    # Check if text actually changed while changes is empty (advisory warning only)
    if normalize_ws(original_text) != normalize_ws(revised_text) and isinstance(changes, list) and len(changes) == 0:
        warnings.append("Revised text differs from original, but 'changes' list is empty; record major edits for auditability.")

    metrics = {
        "orig_chars": orig_len,
        "revised_chars": rev_len,
        "retention_ratio": retention_ratio,
        "orig_sentences": orig_report["n_sentences"],
        "revised_sentences": rev_report["n_sentences"],
        "orig_defensive_candidates": orig_report["n_candidates"],
        "revised_defensive_candidates": rev_report["n_candidates"],
        "orig_protected_caveats": orig_report["n_protected_caveats"],
        "revised_protected_caveats": rev_report["n_protected_caveats"],
        "orig_cross_sentence_pairs": orig_report["n_cross_sentence_pairs"],
        "revised_cross_sentence_pairs": rev_report["n_cross_sentence_pairs"],
        "missing_numeric_tokens": missing_nums,
        "added_numeric_tokens": added_nums,
        "missing_citations": missing_cites,
        "added_citations": added_cites,
        "dropped_protected_groups": sorted(dropped_prot_groups.keys()),
        "new_overclaims": new_overclaims,
        "n_changes_audited": len(change_audit),
    }

    return {
        "passed": len(critical_issues) == 0,
        "critical_issues": critical_issues,
        "warnings": warnings,
        "metrics": metrics,
        "change_audit": change_audit,
    }


def load_revised_and_changes(draft_path=None, revised_path=None):
    if draft_path:
        with open(draft_path, "r", encoding="utf-8-sig") as f:
            obj = json.load(f)
        if not isinstance(obj, dict):
            raise ValueError("draft/result JSON must contain a JSON object")
        if _contains_nonfinite(obj):
            raise ValueError("draft/result JSON contains non-finite numeric values (NaN/Infinity)")
        res = obj.get("result")
        if isinstance(res, dict) and isinstance(res.get("text"), str):
            text = res["text"]
        elif isinstance(res, str):
            text = res
        else:
            text = obj.get("revised_text") or obj.get("text") or ""
        changes = obj.get("changes", [])
        return text, changes
    with open(revised_path, "r", encoding="utf-8-sig") as f:
        return f.read(), None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Post-edit fidelity & preservation auditor.")
    ap.add_argument("--original", required=True, help="Path to original manuscript text")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--draft", help="Path to draft.json or result.json containing result.text and changes")
    grp.add_argument("--revised", help="Path to plain revised manuscript text")
    ap.add_argument("--evidence", action="append", default=[], help="Optional path(s) to research record / evidence files for grounding (repeatable)")
    ap.add_argument("--locked-file", help="Optional UTF-8 file with one editor-locked verbatim span per line")
    ap.add_argument("--out", help="Write JSON audit report to this path")
    ap.add_argument("--quiet", action="store_true", help="Suppress stdout JSON output")
    args = ap.parse_args(argv)

    try:
        with open(args.original, "r", encoding="utf-8-sig") as f:
            original_text = f.read()
    except (OSError, UnicodeDecodeError) as exc:
        print("ERROR: cannot read original file: %s" % exc, file=sys.stderr)
        return 2

    try:
        revised_text, changes = load_revised_and_changes(args.draft, args.revised)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print("ERROR: cannot read revised/draft input: %s" % exc, file=sys.stderr)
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

    locked_spans = []
    if args.locked_file:
        try:
            with open(args.locked_file, "r", encoding="utf-8-sig") as f:
                locked_spans = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        except (OSError, UnicodeDecodeError) as exc:
            print("ERROR: cannot read locked-file: %s" % exc, file=sys.stderr)
            return 2

    report = audit(
        original_text,
        revised_text,
        changes=changes,
        evidence_text=evidence_text,
        locked_spans=locked_spans,
    )
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload + "\n")
    if not args.quiet:
        print(payload)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
