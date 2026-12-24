#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-shot verification, contract assembly, final validation, and Markdown review sheet generation.

Usage:
  python -B scripts/finalize_review.py --case /input/case.json --index /app/work/source_index.json \
    --payload /app/work/findings.json --out /app/output/result.json [--md-out /app/output/审查单.md]

Exit 0 = valid and written, 1 = validation/quote errors, 2 = unreadable input.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
for p in (SCRIPT_DIR, ROOT_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from assemble_result import assemble  # noqa: E402
from check_findings import _load_sources, check  # noqa: E402
from review_common import extract_quote, load_json_safe  # noqa: E402
from validate_output import validate  # noqa: E402


def _format_location(loc):
    if isinstance(loc, str):
        return loc
    if not isinstance(loc, dict):
        return "-"
    parts = []
    for k in ("material_id", "page", "section", "paragraph", "table", "figure"):
        v = loc.get(k)
        if v is not None and str(v).strip():
            parts.append(f"{k}={v}")
    for k, v in loc.items():
        if k not in ("material_id", "page", "section", "paragraph", "table", "figure", "quote") and v:
            parts.append(f"{k}={v}")
    return ", ".join(parts) if parts else "-"


def render_review_markdown(result):
    """Render a human- and author-ready Markdown review sheet from validated result.json."""
    res = result.get("result") or {}
    findings = res.get("findings") or []
    coverage = res.get("coverage") or []
    evidence = result.get("evidence") or []
    uncertainties = result.get("uncertainties") or []
    status = result.get("status") or {}

    lines = [
        f"# 研究方法与统计审查单（{result.get('case_id', '')}）",
        "",
        f"- **运行状态**：`{status.get('code', 'unknown')}`"
        + (f"（{status.get('reason')}）" if status.get("reason") else ""),
        f"- **综合结论**：`{res.get('summary_result', 'issues' if findings else 'pass')}`",
        f"- **问题总数**：{len(findings)}",
        "",
        "## 检查覆盖面",
        "",
        "| 检查面 | 是否完成 | 关联问题 ID | 备注 |",
        "|---|---|---|---|",
    ]
    for c in coverage:
        if not isinstance(c, dict):
            continue
        fids = ", ".join(str(x) for x in (c.get("finding_ids") or [])) or "-"
        note = str(c.get("note") or c.get("notes") or "-")
        lines.append(f"| {c.get('facet', '-')} | {'是' if c.get('checked') else '否'} | {fids} | {note} |")

    lines.extend(["", "## 逐条审查意见", ""])
    if not findings:
        lines.append("已按检查面核对现有材料，未发现需要报告的方法或统计缺陷。")
    else:
        for f in findings:
            fid = f.get("id", "?")
            sev = f.get("severity", "?")
            ftype = f.get("type", "?")
            fst = f.get("status", "confirmed")
            loc_str = _format_location(f.get("location"))
            quote = extract_quote(f) or ""
            lines.extend([
                f"### {fid} [{sev} / {ftype} / {fst}]",
                f"- **原文位置**：{loc_str}",
                f"- **原文引句**：`{quote}`",
                f"- **判断依据**：{f.get('evidence', '')}",
                f"- **修改建议**：{f.get('suggestion', '')}",
                "",
            ])

    if evidence:
        lines.extend(["## 证据来源索引", ""])
        for item in evidence:
            if isinstance(item, dict):
                lines.append(f"- `{item.get('material_id', '')}`：{item.get('supports', '')}")
        lines.append("")

    if uncertainties:
        lines.extend(["## 待复核与不确定项", ""])
        for u in uncertainties:
            lines.append(f"- {u}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--payload", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--index", help="Path to source_index.json from prepare_audit.py")
    ap.add_argument("--source", nargs="+", help="Fallback raw source file(s) if --index not supplied")
    ap.add_argument("--md-out", help="Optional Markdown review sheet path (default: <out_dir>/审查单.md)")
    ap.add_argument("--no-md", action="store_true", help="Skip Markdown review sheet output")
    args = ap.parse_args(argv)

    if not args.index and not args.source:
        print("ERROR: either --index or --source is required", file=sys.stderr)
        return 2

    case, err = load_json_safe(args.case)
    if err:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2
    payload, err = load_json_safe(args.payload)
    if err:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2

    source_text, per_mat, err = _load_sources(args.source, args.index)
    if err is not None:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2

    chk_errors, chk_warnings, chk_summary = check(source_text, payload, per_material=per_mat)
    for w in chk_warnings:
        print("WARNING:", w)
    if chk_errors:
        for e in chk_errors:
            print("ERROR:", e)
        print("FINALIZE: FAILED at check_findings (%d errors)" % len(chk_errors))
        return 1

    assembled, asm_warnings, asm_err = assemble(case, payload)
    for w in asm_warnings:
        print("WARNING:", w)
    if asm_err:
        print("ERROR:", asm_err, file=sys.stderr)
        return 2

    val_errors, val_warnings, n_findings = validate(
        assembled, case=case, source_text=source_text, per_material=per_mat
    )
    for w in val_warnings:
        print("WARNING:", w)
    if val_errors:
        for e in val_errors:
            print("ERROR:", e)
        print("FINALIZE: FAILED at validate_output (%d errors)" % len(val_errors))
        return 1

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(assembled, ensure_ascii=False, indent=2) + "\n")

    md_written = None
    if not args.no_md:
        md_path = args.md_out or os.path.join(out_dir or ".", "审查单.md")
        md_dir = os.path.dirname(os.path.abspath(md_path))
        if md_dir:
            os.makedirs(md_dir, exist_ok=True)
        with open(md_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(render_review_markdown(assembled))
        md_written = md_path

    print(
        f"FINALIZE: VALID (0 errors, {len(chk_warnings) + len(val_warnings)} warnings) "
        f"| findings={n_findings} | quote_modes={chk_summary.get('quote_match_modes', [])} "
        f"| out={args.out}" + (f" | md={md_written}" if md_written else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
