#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate a Discussion draft deliverable before final delivery.

Usage:
  python -B validate_output.py --input input.json --draft draft.txt

Exit codes:
  0 = valid (editorial warnings allowed)
  1 = structural/delivery error
  2 = unreadable or malformed input file

Supports both Chinese and English drafts and both `natural_text` (default)
and `json` output modes. Standard library only; zero local imports.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import os
import re

META_LABELS = [
    "来源表", "证据台账", "自评表", "自评说明", "自评结果", "自评：", "自评:",
    "改动清单", "修订说明", "核对清单", "字数统计",
    "source table", "evidence ledger", "self-assessment:", "self-assessment table",
    "change log", "revision notes", "word count:",
]

INLINE_TAG_RE = re.compile(
    r"(?:[\[\【]\s*(?:事实|待核实|未验证|建议|边界|机制|局限|"
    r"fact|unverified|recommendation|boundary|mechanism|limitation)\s*[\]\】])",
    re.I,
)

PREAMBLE_LINE_RE = re.compile(
    r"^\s*(?:以下为.*讨论|以下是.*讨论|讨论正文如下|字数[:：]|"
    r"here\s+is\s+the\s+discussion|below\s+is\s+the\s+discussion|total\s+words\s*:)",
    re.I | re.M,
)

MD_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$", re.M)
BULLET_LINE_RE = re.compile(r"^\s*(?:[-*•]|\d+[.、)）])\s+\S")


def count_words(text):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z0-9]+(?:[./'-][A-Za-z0-9]+)*", text))
    return cjk + latin


def word_range(task_text):
    t = task_text or ""
    m = re.search(r"(\d{2,5})\s*(?:—|–|-|~|～|至|到)\s*(\d{2,5})\s*(?:个)?字", t)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return [min(lo, hi), max(lo, hi)]
    m = re.search(r"(\d{2,5})\s*(?:—|–|-|~|to)\s*(\d{2,5})\s*words?\b", t, re.I)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return [min(lo, hi), max(lo, hi)]
    m = re.search(r"(\d{2,5})\s*(?:个)?字(?:左右|以内|以上)?", t)
    if m:
        n = int(m.group(1))
        return [n, n]
    m = re.search(r"(\d{2,5})\s*words?\b", t, re.I)
    if m:
        n = int(m.group(1))
        return [n, n]
    return None


def validate_json_mode(stripped, errors):
    payload_str = stripped
    if payload_str.startswith("```"):
        payload_str = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", payload_str)
        payload_str = re.sub(r"\s*```$", "", payload_str).strip()
    try:
        obj = json.loads(payload_str)
    except json.JSONDecodeError as exc:
        errors.append("output_mode=json but draft is not valid JSON: %s" % exc)
        return ""
    if not isinstance(obj, dict):
        errors.append("output_mode=json requires a top-level JSON object")
        return ""
    text = ""
    if isinstance(obj.get("result"), dict) and isinstance(obj["result"].get("text"), str):
        text = obj["result"]["text"]
    elif isinstance(obj.get("text"), str):
        text = obj["text"]
    if not text.strip():
        errors.append("output_mode=json object is missing non-empty text/result.text field")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--json", dest="json_path", help="Optional path to save validation summary JSON")
    args = ap.parse_args(argv)
    try:
        with open(args.input, "r", encoding="utf-8-sig") as f:
            inp = json.load(f)
        with open(args.draft, "r", encoding="utf-8-sig") as f:
            draft = f.read()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: cannot read input/draft as UTF-8: %s" % exc, file=sys.stderr)
        return 2

    errors, warnings = [], []
    if not isinstance(inp, dict):
        print("ERROR: input.json must be a JSON object", file=sys.stderr)
        return 2

    stripped = draft.strip()
    if not stripped:
        errors.append("draft is empty")

    mode = str(inp.get("output_mode") or "natural_text").strip().lower()
    prose_for_count = draft

    if mode == "json":
        if stripped:
            prose_for_count = validate_json_mode(stripped, errors)
    else:
        if stripped.startswith("```"):
            fenced = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", stripped)
            fenced = re.sub(r"\s*```$", "", fenced).strip()
            if fenced.startswith("{") or fenced.startswith("["):
                errors.append("draft is a fenced JSON block; natural_text output must be the discussion body only")
            else:
                errors.append("draft is wrapped in a fenced code block; natural_text output must be plain prose")
        elif stripped.startswith("{") and stripped.endswith("}"):
            try:
                json.loads(stripped)
                errors.append("draft looks like a JSON object; natural_text output must be the discussion body only")
            except json.JSONDecodeError:
                pass

        # Meta-label and inline epistemic-tag leakage checks
        dl = draft.lower()
        for label in META_LABELS:
            if label.lower() in dl:
                errors.append("draft contains meta label %r; source/self-assessment labels must not appear in the body" % label)
        m_tag = INLINE_TAG_RE.search(draft)
        if m_tag:
            errors.append("draft contains inline epistemic tag %r; remove drafting tags before delivery" % m_tag.group(0))
        if PREAMBLE_LINE_RE.search(draft):
            errors.append("draft contains conversational preamble or word-count line; output discussion prose only")
        if MD_TABLE_SEP_RE.search(draft):
            errors.append("draft contains a Markdown table; natural_text discussion must be cohesive prose")

        # Warn if prose is mostly bullet points instead of cohesive paragraphs
        non_empty_lines = [ln for ln in draft.splitlines() if ln.strip()]
        if non_empty_lines:
            bullet_count = sum(1 for ln in non_empty_lines if BULLET_LINE_RE.match(ln))
            if bullet_count >= 2 and bullet_count / len(non_empty_lines) >= 0.5:
                warnings.append("draft is mostly bullet lines (%d/%d); prefer cohesive Discussion paragraphs" % (bullet_count, len(non_empty_lines)))

    wc = count_words(prose_for_count)
    task_text = inp.get("task", "") if isinstance(inp.get("task", ""), str) else ""
    rng = word_range(task_text)
    in_range = None
    if rng:
        in_range = rng[0] <= wc <= rng[1]
        if not in_range:
            warnings.append("word count %d outside stated range %s (editing target, not a hard error)" % (wc, rng))

    summary = {
        "valid": len(errors) == 0,
        "output_mode": mode,
        "word_count": wc,
        "word_range": rng,
        "in_range": in_range,
        "errors": errors,
        "warnings": warnings,
    }
    if args.json_path:
        parent = os.path.dirname(os.path.abspath(args.json_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.json_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")

    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        print("RESULT: INVALID (%d errors, %d warnings) | word_count=%d" % (len(errors), len(warnings), wc))
        return 1
    print("RESULT: VALID (0 errors, %d warnings) | word_count=%d range=%s in_range=%s" % (len(warnings), wc, rng, in_range))
    return 0


if __name__ == "__main__":
    sys.exit(main())
