#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ingest case.json, task.md, and all materials; build source index and pre-audit signals.

Usage:
  python -B scripts/prepare_audit.py --case /input/case.json --out-dir /app/work [--task /input/task.md]
"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from review_common import (  # noqa: E402
    extract_contract_fields,
    extract_nested_result_fields,
    load_json_safe,
)
from stats_audit import run_pre_audit  # noqa: E402
from text_extract import (  # noqa: E402
    extract_material,
    index_material_text,
    read_text_with_fallback,
    resolve_material_entries,
)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True, help="Path to case.json")
    ap.add_argument("--out-dir", required=True, help="Working directory for source_corpus.txt, source_index.json, audit_signals.json")
    ap.add_argument("--task", help="Optional path to task.md (auto-discovered beside case.json if omitted)")
    args = ap.parse_args(argv)

    case, err = load_json_safe(args.case)
    if err or not isinstance(case, dict):
        print(f"ERROR: invalid case.json: {err or 'must be a JSON object'}", file=sys.stderr)
        return 2

    task_text = ""
    task_path = args.task
    if not task_path:
        candidate = os.path.join(os.path.dirname(os.path.abspath(args.case)), "task.md")
        if os.path.isfile(candidate):
            task_path = candidate
    if task_path and os.path.isfile(task_path):
        task_text, _, _ = read_text_with_fallback(task_path)

    entries = resolve_material_entries(case, args.case)
    materials = [extract_material(e) for e in entries]

    # Fallback: inline text fields inside case.json if no external materials were provided
    if not materials:
        for inline_key in ("manuscript", "text", "content", "paper_text", "excerpt"):
            val = case.get(inline_key)
            if isinstance(val, str) and val.strip():
                materials.append({
                    "material_id": f"case.{inline_key}",
                    "raw_ref": inline_key,
                    "resolved_path": args.case,
                    "status": "ok",
                    "text": val,
                    "meta": {"method": "inline_case_field", "chars": len(val)},
                })

    all_chunks = []
    corpus_parts = []
    mat_summaries = []
    for m in materials:
        mid = m["material_id"]
        corpus_parts.append(f"===== [MATERIAL: {mid}] (status={m['status']}) =====\n{m['text']}")
        chunks = index_material_text(mid, m["text"])
        all_chunks.extend(chunks)
        mat_summaries.append({
            "material_id": mid,
            "raw_ref": m.get("raw_ref"),
            "resolved_path": m.get("resolved_path"),
            "status": m["status"],
            "meta": m.get("meta", {}),
            "chunk_count": len(chunks),
            "text": m["text"],
        })

    os.makedirs(args.out_dir, exist_ok=True)
    corpus_path = os.path.join(args.out_dir, "source_corpus.txt")
    index_path = os.path.join(args.out_dir, "source_index.json")
    signals_path = os.path.join(args.out_dir, "audit_signals.json")

    with open(corpus_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n\n".join(corpus_parts) + ("\n" if corpus_parts else ""))

    case_id = case.get("case_id") or case.get("id") or ""
    contract_fields = extract_contract_fields(case)
    nested_fields = extract_nested_result_fields(case)

    index_obj = {
        "case_id": case_id,
        "case_path": os.path.abspath(args.case),
        "task_excerpt": task_text[:2000] if task_text else "",
        "contract_fields": contract_fields,
        "nested_result_fields": nested_fields,
        "materials": mat_summaries,
        "chunks": all_chunks,
    }
    with open(index_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(index_obj, f, ensure_ascii=False, indent=2)

    pre_audit = run_pre_audit(all_chunks)
    with open(signals_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(pre_audit, f, ensure_ascii=False, indent=2)

    summary = {
        "case_id": case_id,
        "contract_fields": contract_fields,
        "nested_result_fields": nested_fields,
        "materials": [
            {"material_id": m["material_id"], "status": m["status"], "chunks": m["chunk_count"]}
            for m in mat_summaries
        ],
        "total_chunks": len(all_chunks),
        "reporting_cues": pre_audit["reporting_cues"],
        "n_candidate_signals": len(pre_audit["signals"]),
        "candidate_signals": pre_audit["signals"],
        "outputs": {
            "source_corpus": corpus_path,
            "source_index": index_path,
            "audit_signals": signals_path,
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
