#!/usr/bin/env python3
"""End-to-end offline orchestrator for Research Frontier & Trend Analysis.

Runs:
  1. Multi-format corpus ingestion & normalization
  2. Temporal bibliometrics, topic evolution, method-shift, representative works & gaps
  3. Contract-aligned result assembly (preserving case_id, status, sources, uncertainty, change_records)
  4. Human-readable Markdown report & evidence matrix generation
  5. Strict output-contract & citation-grounding validation
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from analyze_trends import analyze_corpus  # noqa: E402
from common import read_json, write_json, write_text_utf8  # noqa: E402
from ingest_corpus import ingest_corpus  # noqa: E402
from validate_contract import is_json_schema_contract, validate_result  # noqa: E402


def strip_nulls(obj: Any) -> Any:
    """Recursively omit None values from dicts and lists so deliverables have zero JSON nulls."""
    if isinstance(obj, dict):
        return {k: strip_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [strip_nulls(x) for x in obj if x is not None]
    return obj


def build_evidence_matrix(corpus: Dict[str, Any], analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build compact, source-grounded evidence matrix for all included and excluded records."""
    ann = analysis["topic_evolution"]["rec_annotations"]
    rows: List[Dict[str, Any]] = []
    for rec in corpus.get("records") or []:
        rid = rec["record_id"]
        rec_ann = ann.get(rid, {"topics": [], "methods": [], "phase_id": "undated"})
        row: Dict[str, Any] = {
            "record_id": rid,
            "title": rec["title"],
            "year_basis": rec.get("year_basis") or "missing",
            "phase_id": rec_ann["phase_id"],
            "venue": rec.get("venue") or "unknown",
            "screening_status": rec.get("screening_status", "included"),
            "inclusion_rationale": "Matched case scope and passed format/content normalization.",
            "topics": rec_ann["topics"],
            "methods": rec_ann["methods"],
            "citations": rec.get("citations") if rec.get("citations") is not None else 0,
            "findings_excerpt": (rec.get("findings") or rec.get("abstract") or "")[:240],
            "limitations_excerpt": (rec.get("limitations") or "")[:240],
            "source_file": rec.get("source_file") or "",
            "locator": rec.get("locator") or "",
        }
        if rec.get("year") is not None:
            row["year"] = rec["year"]
        else:
            row["year_status"] = "missing"
        if rec.get("doi"):
            row["doi"] = rec["doi"]
        rows.append(row)

    for rec in corpus.get("excluded_records") or []:
        row = {
            "record_id": rec["record_id"],
            "title": rec["title"],
            "year_basis": rec.get("year_basis") or "missing",
            "screening_status": "excluded",
            "exclusion_reason": rec.get("exclusion_reason") or "Marked excluded in input screening metadata.",
            "source_file": rec.get("source_file") or "",
            "locator": rec.get("locator") or "",
        }
        if rec.get("year") is not None:
            row["year"] = rec["year"]
        rows.append(row)
    return rows


def build_sources_list(corpus: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build exact source provenance records."""
    sources: List[Dict[str, Any]] = []
    for rec in (corpus.get("records") or []) + (corpus.get("excluded_records") or []):
        entry: Dict[str, Any] = {
            "record_id": rec["record_id"],
            "title": rec["title"],
            "source_file": rec.get("source_file") or "",
            "locator": rec.get("locator") or "",
            "year_basis": rec.get("year_basis") or "missing",
            "extraction_note": rec.get("extraction_note") or "ok",
            "screening_status": rec.get("screening_status", "included"),
        }
        if rec.get("year") is not None:
            entry["year"] = rec["year"]
        if rec.get("doi"):
            entry["doi"] = rec["doi"]
        sources.append(entry)
    return sources


def default_value_for_schema(schema: Dict[str, Any], canonical: Dict[str, Any], field_name: str) -> Any:
    """Resolve an arbitrary contract property from canonical analysis or safe schema default."""
    if field_name in canonical:
        return canonical[field_name]

    alias_map = {
        "temporal_analysis": "temporal_trends",
        "trends": "temporal_trends",
        "time_trends": "temporal_trends",
        "evolution": "topic_evolution",
        "topics": "topic_evolution",
        "method_shifts": "method_evolution",
        "representatives": "representative_works",
        "key_papers": "representative_works",
        "gaps": "research_gaps",
        "open_questions": "research_gaps",
        "conflicts": "conflicting_evidence",
        "boundaries": "conclusion_boundaries",
        "limitations": "uncertainty",
        "uncertainties": "uncertainty",
        "summary": "executive_summary",
        "report": "executive_summary",
    }
    mapped = alias_map.get(field_name.lower())
    if mapped and mapped in canonical:
        return canonical[mapped]
    if field_name.lower() in ("method_evolution",):
        return canonical["research_product"]["topic_evolution"]["method_evolution"]

    t = schema.get("type")
    if t == "string":
        return canonical.get("executive_summary", "") if "summary" in field_name.lower() else "not_applicable_in_corpus"
    if t == "array":
        return []
    if t == "object":
        out: Dict[str, Any] = {}
        for k, sub in schema.get("properties", {}).items():
            if isinstance(sub, dict):
                out[k] = default_value_for_schema(sub, canonical, k)
        return out
    if t == "integer":
        return 0
    if t == "number":
        return 0.0
    if t == "boolean":
        return False
    return ""


def assemble_result_payload(
    corpus: Dict[str, Any],
    analysis: Dict[str, Any],
    evidence_matrix: List[Dict[str, Any]],
    sources: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Assemble contract-compliant result.json preserving all Harbor & task requirements."""
    temporal = analysis["temporal_trends"]
    evo = analysis["topic_evolution"]
    reps = analysis["representative_works"]
    gaps = analysis["research_gaps"]
    conflicts = analysis["conflicting_evidence"]
    bounds = analysis["conclusion_boundaries"]

    exec_summary = (
        f"Analyzed {temporal['total_records']} included records "
        f"(temporal_adequacy={temporal['temporal_adequacy']}). "
        f"Tracked {len(evo['topic_trajectories'])} canonical topics, "
        f"{len(evo['method_evolution'])} methods, "
        f"{len(reps['works'])} multi-role representative works, "
        f"{len(conflicts)} conflict signal(s), and {len(gaps)} evidence-anchored research gap(s)."
    )

    uncertainty_obj = {
        "temporal_adequacy": temporal["temporal_adequacy"],
        "warnings": sorted(set(temporal.get("warnings", []) + corpus["ingestion_audit"].get("warnings", []))),
        "indeterminate_items": bounds["indeterminate_and_uncertain"],
        "forecasting_boundaries": bounds["forecasting_boundaries"],
    }

    change_records = [
        {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stage": "ingest_and_deduplicate",
            "detail": (
                f"Scanned {len(corpus['ingestion_audit']['scanned_files'])} file(s); "
                f"included={corpus['ingestion_audit']['included_records']}, "
                f"excluded={corpus['ingestion_audit']['excluded_records']}, "
                f"duplicates_merged={corpus['ingestion_audit']['duplicates_merged']}, "
                f"skipped_malformed={corpus['ingestion_audit']['skipped_malformed_records']}."
            ),
        },
        {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stage": "analyze_trends_and_frontiers",
            "detail": f"analysis_status={analysis['analysis_status']}; temporal_adequacy={temporal['temporal_adequacy']}.",
        },
    ]

    research_product = {
        "research_question": corpus.get("research_question", ""),
        "search_scope": corpus.get("search_scope", {}),
        "inclusion_rules": corpus.get("inclusion_rules", []),
        "exclusion_rules": corpus.get("exclusion_rules", []),
        "executive_summary": exec_summary,
        "temporal_trends": temporal,
        "topic_evolution": {
            "phases": evo["phases"],
            "topic_trajectories": evo["topic_trajectories"],
            "terminology_drift": evo["terminology_drift"],
            "homonym_warnings": evo["homonym_warnings"],
            "merge_split_events": evo["merge_split_events"],
            "method_evolution": evo["method_evolution"],
        },
        "representative_works": reps,
        "conflicting_evidence": conflicts,
        "research_gaps": gaps,
        "conclusion_boundaries": bounds,
    }

    canonical: Dict[str, Any] = {
        "case_id": corpus["case_id"],
        "status": analysis["analysis_status"],
        "executive_summary": exec_summary,
        "sources": sources,
        "uncertainty": uncertainty_obj,
        "change_records": change_records,
        "research_product": research_product,
        "evidence_matrix": evidence_matrix,
        "temporal_trends": research_product["temporal_trends"],
        "topic_evolution": research_product["topic_evolution"],
        "representative_works": research_product["representative_works"],
        "conflicting_evidence": research_product["conflicting_evidence"],
        "research_gaps": research_product["research_gaps"],
        "conclusion_boundaries": research_product["conclusion_boundaries"],
    }

    contract = corpus.get("output_contract")
    if is_json_schema_contract(contract):
        props = contract.get("properties", {})
        for k, sub in props.items():
            if k not in canonical and isinstance(sub, dict):
                canonical[k] = default_value_for_schema(sub, canonical, k)
        if contract.get("additionalProperties") is False and props:
            canonical = {k: canonical[k] for k in props if k in canonical}
    elif isinstance(contract, dict):
        for k, tpl in contract.items():
            if k not in canonical:
                canonical[k] = default_value_for_schema(
                    {"type": "object" if isinstance(tpl, dict) else ("array" if isinstance(tpl, list) else "string")},
                    canonical,
                    k,
                )
    elif isinstance(contract, list):
        for item in contract:
            fname = item if isinstance(item, str) else (item.get("name") if isinstance(item, dict) else None)
            if fname and fname not in canonical:
                canonical[fname] = default_value_for_schema({}, canonical, fname)

    return strip_nulls(canonical)


def render_markdown_report(corpus: Dict[str, Any], analysis: Dict[str, Any]) -> str:
    """Render concise, evidence-linked Markdown synthesis report."""
    t = analysis["temporal_trends"]
    evo = analysis["topic_evolution"]
    reps = analysis["representative_works"]["works"]
    gaps = analysis["research_gaps"]
    bounds = analysis["conclusion_boundaries"]

    lines: List[str] = [
        f"# Research Frontier & Trend Analysis Report (`{analysis['case_id']}`)",
        "",
        f"- **Research Question**: {analysis.get('research_question') or 'Not explicitly specified'}",
        f"- **Analysis Status**: `{analysis['analysis_status']}` (`temporal_adequacy={t['temporal_adequacy']}`)",
        f"- **Corpus Summary**: {t['total_records']} included records ({t['records_with_year']} dated, {t['records_missing_year']} undated), duplicates merged = {corpus['ingestion_audit']['duplicates_merged']}",
        f"- **Year Basis Breakdown**: `{json.dumps(t['year_basis_breakdown'], ensure_ascii=False)}`",
        "",
        "## 1. Temporal Trends & Inflections",
        "",
    ]

    if t["annual_series"]:
        lines.append("| Year | Count | Cumulative | Share | YoY Growth | Burst Z-Score |")
        lines.append("|---:|---:|---:|---:|---:|---:|")
        for row in t["annual_series"]:
            yoy = f"{row['yoy_growth_rate']:+.2%}" if "yoy_growth_rate" in row else row["yoy_status"]
            z = f"{row['burst_z_score']:.2f}" if "burst_z_score" in row else "n/a"
            lines.append(
                f"| {row['year']} | {row['count']} | {row['cumulative_count']} | {row['share_of_dated_corpus']:.2%} | {yoy} | {z} |"
            )
    else:
        lines.append("_No annual distribution available (empty or undated corpus)._")

    if t.get("warnings"):
        lines.extend(["", "**Temporal & Date-Basis Warnings:**"])
        for w in t["warnings"]:
            lines.append(f"- `{w}`")

    lines.extend(["", "## 2. Phase Segmentation & Topic Evolution", ""])
    if evo["phases"]:
        for ph in evo["phases"]:
            top_t = ", ".join(f"{x['topic']} ({x['count']})" for x in ph["top_topics"]) or "none"
            top_m = ", ".join(f"{x['method']} ({x['count']})" for x in ph["top_methods"]) or "none"
            lines.append(
                f"- **{ph['phase_id']} — {ph['label']}**: {ph['record_count']} records ({ph['share_of_corpus']:.1%}); top topics: {top_t}; top methods: {top_m}"
            )

    if evo["terminology_drift"]:
        lines.extend(["", "**Terminology Drift & Alias Consolidation:**"])
        for td in evo["terminology_drift"]:
            lines.append(f"- `{td['drift_type']}`: {json.dumps(td, ensure_ascii=False)}")

    if evo["merge_split_events"]:
        lines.extend(["", "**Topic Merge / Split Events:**"])
        for ev in evo["merge_split_events"]:
            lines.append(f"- `{ev['event_type']}` ({ev['from_phase']} -> {ev['to_phase']}): evidence={ev['evidence_record_ids']}")

    lines.extend(["", "## 3. Representative Works (Multi-Criteria)", ""])
    if reps:
        for w in reps:
            yr = w.get("year", w.get("year_status", "missing"))
            lines.append(
                f"- **`{w['record_id']}`** ({yr}, `{w['year_basis']}`, {w['phase_id']}, role=`{w['role']}`): {w['title']} — {w['selection_basis']} [source: `{w['locator']}`]"
            )
    else:
        lines.append("_No representative works selected._")

    lines.extend(["", "## 4. Conflicting Evidence & Research Gaps", ""])
    if analysis["conflicting_evidence"]:
        for c in analysis["conflicting_evidence"]:
            lines.append(f"- **Conflict (`{c['conflict_type']}`)**: {c['summary']}")
    else:
        lines.append("- No explicit intra-corpus contradictions detected.")

    if gaps:
        lines.append("")
        for g in gaps:
            lines.append(
                f"- **{g['gap_id']} (`{g['gap_type']}`)**: {g['claim']} | evidence=`{g['evidence_record_ids']}` | scope=`{g['search_scope_checked']}`"
            )
    else:
        lines.append("- No positive-evidence research gaps extracted within this corpus.")

    lines.extend(["", "## 5. Evidence Facts vs Bounded Inferences vs Uncertainties", ""])
    for f in bounds["observed_facts"]:
        lines.append(f"- **[FACT]** {f['statement']} (refs: `{f['evidence_record_ids']}`)")
    for b in bounds["bounded_inferences"]:
        lines.append(f"- **[INFERENCE]** {b['statement']} _Condition: {b['condition']}_ (refs: `{b['evidence_record_ids']}`)")
    for u in bounds["indeterminate_and_uncertain"]:
        lines.append(f"- **[UNCERTAIN / {u['category']}]** {u['detail']}")
    for fb in bounds["forecasting_boundaries"]:
        lines.append(f"- **[BOUNDARY]** {fb}")

    return "\n".join(lines) + "\n"


def run_pipeline(
    case_path: Optional[Path],
    input_dir: Optional[Path],
    files: Optional[List[Path]],
    out_dir: Path,
    taxonomy_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute full ingest -> analyze -> assemble -> validate pipeline."""
    out_dir.mkdir(parents=True, exist_ok=True)
    corpus = ingest_corpus(case_path=case_path, input_dir=input_dir, files=files)
    analysis = analyze_corpus(corpus, custom_taxonomy_path=taxonomy_path)

    evidence_matrix = build_evidence_matrix(corpus, analysis)
    sources = build_sources_list(corpus)
    result_payload = assemble_result_payload(corpus, analysis, evidence_matrix, sources)

    known_ids = {s["record_id"] for s in sources}
    validation = validate_result(
        result=result_payload,
        contract=corpus.get("output_contract"),
        expected_case_id=corpus["case_id"],
        known_record_ids=known_ids if known_ids else None,
        forbid_nulls=True,
    )

    write_json(out_dir / "normalized_corpus.json", strip_nulls(corpus))
    write_json(out_dir / "analysis.json", strip_nulls(analysis))
    write_json(out_dir / "evidence_matrix.json", strip_nulls(evidence_matrix))
    write_json(out_dir / "result.json", result_payload)
    write_text_utf8(out_dir / "trend_report.md", render_markdown_report(corpus, analysis))
    write_json(out_dir / "validation_report.json", validation)

    return {
        "case_id": corpus["case_id"],
        "status": result_payload["status"],
        "validation": validation,
        "out_dir": str(out_dir),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run full Research Frontier & Trend Analysis pipeline.")
    parser.add_argument("--case", type=Path, help="Path to case.json")
    parser.add_argument("--input-dir", type=Path, help="Directory containing input files")
    parser.add_argument("--files", type=Path, nargs="*", help="Explicit list of input files")
    parser.add_argument("--taxonomy", type=Path, help="Optional custom taxonomy JSON")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory")
    args = parser.parse_args()

    if not args.case and not args.input_dir and not args.files:
        parser.error("Provide at least one of --case, --input-dir, or --files.")

    summary = run_pipeline(
        case_path=args.case,
        input_dir=args.input_dir,
        files=args.files,
        out_dir=args.out_dir,
        taxonomy_path=args.taxonomy,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["validation"]["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
