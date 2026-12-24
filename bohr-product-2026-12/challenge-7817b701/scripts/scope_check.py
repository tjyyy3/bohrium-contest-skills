#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Heuristic boundary checklist for a single writing turn.

Usage:
  python -B scripts/scope_check.py case.json [--materials DIR] [--out report.json]

Outputs signals only. The SKILL.md decision rules remain authoritative; this
script never edits any text and never guesses a missing object.

A turn may ask for several deliverables (e.g. "A 供逐句核对原意，B 供投稿").
Each deliverable is judged on its own: several deliverables, or several action
words, in one turn is not an ambiguity.  A clarification is recommended only
when a deliverable's purpose is left unstated (e.g. "继续处理…" with no action
word) or when different actions are requested for one unnamed object.
"""
import argparse
import json
import os
import re
import sys

ACTION_PATTERNS = [
    ("translate_faithful", ["翻译", "译为", "译成", "译文", "直译", "中译英", "英译中", "translate", "translation", "英文版", "中文版", "faithful"]),
    ("judge_only", ["判断", "评价", "是否同意", "是否合理", "给意见", "给建议", "只看", "只评估", "评估一下", "是否成立", "该不该删", "only judge", "evaluate", "review"]),
    ("quote_verbatim", ["原样", "逐字", "原话", "引用", "quote", "verbatim", "保留原文"]),
    ("version_switch", ["换", "改用", "改为使用", "新版", "另一版", "另一个版本", "新版本", "v2", "editor-source-v2", "继续处理原稿", "switch", "other version"]),
    ("explain_concept", ["解释", "概念", "含义", "什么意思", "explain", "concept"]),
    ("edit", ["修改", "润色", "清理", "删除", "改写", "精简", "修订", "只改", "polish", "revise", "clean", "prune"]),
]
NARROW_SIGNALS = ["只改", "只需", "只给", "只判断", "只输出", "仅改", "仅需", "仅给", "一句话", "一段", "第一句", "一个段落", "first sentence", "one paragraph"]
AMBIGUITY_SIGNALS = ["继续", "接着", "接下来", "上次", "前面那份", "原稿", "那版", "它", "这个", "帮我处理", "再改一下", "process it", "continue", "same", "that one"]
DELIVERABLE_SIGNALS = ["两份", "两版", "两个版本", "三份", "分别", "各自", "各一份", "各给", "两套", "都要", "both", "respectively"]
CONTINUATION_SIGNALS = ["继续", "接着", "接下来", "再处理", "再帮我", "continue", "process it"]
PURPOSE_ACTIONS = ("translate_faithful", "judge_only", "quote_verbatim", "edit", "explain_concept")
# "A供…" / "B用于…" style labels that enumerate deliverables
LABEL_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z])(?=供|用于|为|是|给|：|:)")
NEGATED_ACTION_RE = re.compile(
    r"(?:不要|勿|不可|不得|无需|不用|不准|不能|别|非|切勿|不|莫|without|do not|don't|never)\s*(?:进行|再|顺便|擅自)?\s*"
    r"(?:修改|润色|清理|删除|删改|改写|精简|修订|改动|动|判断|评价|edit|polish|revise|clean|prune|delete|modify)"
    r"(?:\s*(?:或|和|及|、|,|or|and)\s*(?:修改|润色|清理|删除|删改|改写|精简|修订|改动|动|判断|评价|edit|polish|revise|clean|prune|delete|modify))*"
)
NOUN_JUDGE_RE = re.compile(r"(?:全部|原文|原有|原|内容[和与及])\s*判断|的判断")


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def material_profiles(materials, base_dir):
    if not isinstance(materials, list):
        return []
    profiles = []
    for item in materials:
        if isinstance(item, str):
            mid = os.path.basename(item)
            profiles.append({"id": mid, "path": item, "version": "", "editable": None, "role": ""})
        elif isinstance(item, dict):
            mid = str(item.get("id") or item.get("name") or item.get("path") or "")
            path = str(item.get("path") or item.get("file") or item.get("name") or "")
            profiles.append({
                "id": mid, "path": path,
                "version": str(item.get("version") or ""),
                "editable": item.get("editable"),
                "role": str(item.get("role") or ""),
                "readonly": bool(item.get("readonly")),
            })
    return profiles


def strip_non_action_phrases(text_low):
    cleaned = NEGATED_ACTION_RE.sub(" ", text_low)
    cleaned = NOUN_JUDGE_RE.sub(" ", cleaned)
    return cleaned


def action_hits(text_low):
    scrubbed = strip_non_action_phrases(text_low)
    hits = []
    for action, keys in ACTION_PATTERNS:
        target = text_low if action in ("quote_verbatim", "version_switch") else scrubbed
        found = [k for k in keys if re.search(re.escape(k.lower()) + r"(?!过)", target)]
        if found:
            hits.append({"action": action, "signals": found})
    return hits


def deliverables(task):
    """Split an enumerated request ("A供…；B供…") into one entry per deliverable."""
    marks = [m.start() for m in LABEL_RE.finditer(task)]
    if len(marks) < 2:
        return []
    out = []
    bounds = marks[1:] + [len(task)]
    for start, end in zip(marks, bounds):
        seg = task[start:end].strip(" ；;，,\n")
        out.append({"label": task[start], "text": seg, "action_candidates": action_hits(seg.lower()),
                    "narrow_scope_signals": [s for s in NARROW_SIGNALS if s.lower() in seg.lower()]})
    return out


def names_material(task, profiles):
    low = task.lower()
    for p in profiles:
        mid = str(p.get("id") or "").strip()
        ver = str(p.get("version") or "").strip()
        if mid and len(mid) >= 2 and mid.lower() in low:
            return True
        if ver and len(ver) >= 2 and ver.lower() in low:
            return True
    return False


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("case")
    ap.add_argument("--materials", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    try:
        case = read_json(args.case)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    if not isinstance(case, dict):
        print("ERROR: case.json must be an object", file=sys.stderr)
        return 2
    task = str(case.get("task") or case.get("question") or case.get("prompt") or "")
    history = case.get("history") or case.get("previous") or case.get("rounds") or []
    materials = case.get("materials") or []
    if args.materials and os.path.isdir(args.materials):
        listings = []
        for name in sorted(os.listdir(args.materials)):
            if name.lower().endswith((".md", ".txt", ".json", ".yaml", ".yml", ".csv")):
                listings.append({"id": name, "path": name, "version": "", "editable": None, "role": ""})
        if not isinstance(materials, list) or not materials:
            materials = listings
    low = task.lower()
    actions = action_hits(low)
    action_names = [a["action"] for a in actions]
    narrow = [s for s in NARROW_SIGNALS if s.lower() in low]
    amb = [s for s in AMBIGUITY_SIGNALS if s.lower() in low]
    versions = sorted(set(re.findall(r"(?:v\d+|重投(?:版)?|原稿\s*[A-Za-z]?\d*|[A-Za-z0-9_-]+-source-v\d+|P\d{2}|版本\s*[A-Za-z0-9]+)", task)))
    profiles = material_profiles(materials, args.materials)
    title_versions = [p["id"] for p in profiles if re.search(r"v\d+|P\d{2}|draft|source|original", p["id"] + " " + p["version"], re.I)]
    has_author_note = any(("作者" in p["id"] or "author" in p["id"].lower() or "comment" in p["id"].lower()) for p in profiles)
    dels = deliverables(task)
    multi = bool(dels) or any(s in low for s in DELIVERABLE_SIGNALS)
    purposes = [a for a in action_names if a in PURPOSE_ACTIONS]
    continuation = [s for s in CONTINUATION_SIGNALS if s.lower() in low]
    named = names_material(task, profiles)
    source_count = sum(1 for p in profiles if p.get("role") == "source")
    draft_count = sum(1 for p in profiles if p.get("role") == "draft")
    role_disambiguated = ("原文" in task and source_count == 1) or ("改稿" in task and draft_count == 1)
    history_ref = ("上一轮" in task or "上次" in task) and bool(history)
    reasons = []
    if continuation and not purposes:
        reasons.append("continuation without a stated purpose: which action should be continued or applied?")
    if "处理" in task and not purposes:
        reasons.append("generic request (处理) without a stated action")
    if len(set(purposes)) >= 2 and not multi and not named:
        reasons.append("different actions requested for one unnamed object")
    if len(title_versions) >= 2 and not named and not versions and not role_disambiguated and not history_ref:
        reasons.append("multiple versioned materials present without specifying target version")
    report = {
        "case_id": case.get("case_id"),
        "task_text": task,
        "action_candidates": actions,
        "deliverables": dels,
        "multi_deliverable": multi,
        "purpose_candidates": purposes,
        "narrow_scope_signals": narrow,
        "ambiguity_signals": amb,
        "continuation_signals": continuation,
        "object_named_in_task": named,
        "version_tokens": versions,
        "materials": profiles,
        "materials_with_versions": title_versions,
        "multi_version": len(title_versions) >= 2,
        "has_author_opinion_material": has_author_note,
        "clarification_recommended": bool(reasons),
        "clarification_reason": "; ".join(reasons),
        "history_present": bool(history),
        "notes": [
            "Signals only; apply the SKILL.md decision table to EACH deliverable of the turn (a turn may ask for several, e.g. A and B).",
            "Several deliverables or several action words in one turn is not an ambiguity: choose one action per deliverable and keep them independent.",
            "Ask one focused clarification question only when a deliverable's object, version or purpose is unstated.",
            "Never inherit the previous round's action (e.g. cleaning) into a different action (e.g. translation).",
        ],
    }
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
