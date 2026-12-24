#!/usr/bin/env python3
"""Render a clean human-auditable Markdown report from /app/output/result.json."""

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import load_json_safe  # noqa: E402


def _md_cell(val: Any) -> str:
    s = str(val if val is not None else "-")
    return s.replace("\n", " ").replace("|", "\\|").strip()


def render_markdown(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append(f"# 文献检索筛选与研究质量评价复核报告 ({result.get('case_id', 'unknown')})")
    lines.append("")
    lines.append(f"- **运行状态 (`status`)**: `{result.get('status', 'unknown')}`")

    scope = result.get("search_scope") or {}
    if isinstance(scope, dict):
        lines.append(f"- **研究问题**: {scope.get('research_question') or '-'}")
        lines.append(f"- **语料范围**: `{scope.get('corpus_mode', 'offline_local_source_bound')}` (live_remote_coverage=`{scope.get('live_remote_coverage', False)}`)")

    lines.append("")

    # Import state summary
    imp = result.get("import_state_summary")
    if isinstance(imp, dict):
        lines.append("## 1. 本地增量导入与全文可得性状态")
        lines.append(
            f"- imported: `{imp.get('imported', 0)}`, pending: `{imp.get('pending', 0)}`, "
            f"failed: `{imp.get('failed', 0)}`, abstract_only: `{imp.get('abstract_only', 0)}`, "
            f"restricted: `{imp.get('restricted', 0)}`"
        )
        lines.append("")

    # Retrieval candidates
    cands = result.get("retrieval_candidates")
    if isinstance(cands, list) and cands:
        lines.append("## 2. 可追溯候选集与筛选依据")
        lines.append("| doc_id | 标题 | 筛选结论 | 相关性分 | 全文状态 | 筛选依据 |")
        lines.append("|---|---|---|---|---|---|")
        for c in cands:
            if not isinstance(c, dict):
                continue
            lines.append(
                f"| {_md_cell(c.get('doc_id'))} | {_md_cell(str(c.get('title') or '')[:60])} | "
                f"{_md_cell(c.get('screening_decision'))} | {_md_cell(c.get('relevance_score'))} | "
                f"{_md_cell(c.get('fulltext_status'))} | {_md_cell(c.get('relevance_rationale'))} |"
            )
        lines.append("")

    # Reference graph
    rg = result.get("reference_graph")
    if isinstance(rg, dict):
        lines.append("## 3. 保留引用图 (Retained Reference Graph)")
        lines.append(
            f"- 语料内节点: `{rg.get('in_corpus_nodes', len(rg.get('nodes') or []))}` | "
            f"引用边: `{rg.get('total_edges', len(rg.get('edges') or []))}` | "
            f"未拉取外部引用: `{rg.get('unresolved_external_refs', 0)}`"
        )
        lines.append("")

    # Quality appraisals
    appraisals = result.get("quality_appraisals") or []
    if isinstance(appraisals, list) and appraisals:
        lines.append("## 4. 逐篇质量评价表（维度—判断—证据—等级）")
        for ap in appraisals:
            if not isinstance(ap, dict):
                continue
            lines.append(f"### {ap.get('doc_id', '')}: {ap.get('title', '')}")
            lines.append(
                f"- **研究类型**: `{ap.get('detected_study_type', '-')}` | **量表**: `{ap.get('scale_id', '-')}` | "
                f"**全文状态**: `{ap.get('fulltext_status', '-')}` | **综合等级**: `{ap.get('overall_grade', '-')}`"
            )
            lines.append(f"- **汇总理由**: {ap.get('aggregation_rationale', '-')}")
            lines.append("")
            lines.append("| 检查点 | 维度 | 判断 | 偏倚/风险等级 | 原文证据片段 | 原文定位 | 复核 |")
            lines.append("|---|---|---|---|---|---|---|")
            for row in ap.get("evaluation_table") or []:
                if not isinstance(row, dict):
                    continue
                loc = row.get("evidence_location") or {}
                loc_str = (
                    f"{Path(str(loc.get('source_path') or '')).name} "
                    f"p.{loc.get('page')} / {loc.get('section')} / {loc.get('paragraph_or_table')}"
                    if isinstance(loc, dict)
                    else str(loc)
                )
                lines.append(
                    f"| {_md_cell(row.get('checkpoint_id'))} | {_md_cell(row.get('dimension'))} | "
                    f"{_md_cell(row.get('judgment'))} | {_md_cell(row.get('bias_or_risk_level'))} | "
                    f"{_md_cell(row.get('evidence_quote') or '（证据不足，未引用）')} | "
                    f"{_md_cell(loc_str)} | {'是' if row.get('needs_human_review') else '否'} |"
                )
            lines.append("")

    # Uncertainty & omissions
    unc = result.get("uncertainty") or []
    if isinstance(unc, list) and unc:
        lines.append("## 5. 不确定性与遗漏说明")
        for u in unc:
            lines.append(f"- {u}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Markdown audit report from result.json.")
    parser.add_argument("--result", default="/app/output/result.json", help="Path to result.json")
    parser.add_argument("--out", default="/app/output/appraisal_report.md", help="Output Markdown path")
    args = parser.parse_args()

    data, err = load_json_safe(Path(args.result))
    if err or not isinstance(data, dict):
        print(err or "Invalid result.json", file=sys.stderr)
        return 1

    md = render_markdown(data)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
