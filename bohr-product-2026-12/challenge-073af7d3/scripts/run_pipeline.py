#!/usr/bin/env python3
"""End-to-end offline orchestrator for Research Frontier & Trend Analysis.

Runs:
  1. Multi-format corpus ingestion & normalization (case.json, Crossref, OpenAlex,
     EuropePMC, CSV/TSV, JSON/JSONL, BibTeX, RIS, Markdown/TXT, PDF)
  2. Temporal bibliometrics, date-basis sensitivity, topic evolution, method-shift,
     citation-lag normalized representative works, conflicts, bottlenecks & gaps
  3. Contract-aligned result assembly (supporting arbitrary nested JSON Schema,
     template dicts, and field-list output_contracts)
  4. Human-readable Markdown report & evidence matrix generation
  5. Strict output-contract & citation-grounding validation
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from analyze_trends import analyze_corpus  # noqa: E402
from common import safe_round, write_json, write_text_utf8  # noqa: E402
from ingest_corpus import ingest_corpus  # noqa: E402
from validate_contract import check_type_name, is_json_schema_contract, validate_result  # noqa: E402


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
    ref_year = analysis["temporal_trends"].get("max_year")
    rows: List[Dict[str, Any]] = []
    for rec in corpus.get("records") or []:
        rid = rec["record_id"]
        rec_ann = ann.get(rid, {"topics": [], "methods": [], "phase_id": "undated"})
        cites_known = rec.get("citations") is not None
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
            "citations": rec.get("citations") if cites_known else 0,
            "citations_known": cites_known,
            "findings_excerpt": (rec.get("findings") or rec.get("abstract") or "")[:240],
            "limitations_excerpt": (rec.get("limitations") or "")[:240],
            "source_file": rec.get("source_file") or "",
            "locator": rec.get("locator") or "",
        }
        if rec.get("year") is not None:
            row["year"] = rec["year"]
            if ref_year is not None:
                age = max(1, int(ref_year) - int(rec["year"]) + 1)
                row["age_years"] = age
                if cites_known:
                    row["citations_per_year"] = safe_round((rec["citations"] or 0) / age, 4)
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


CONTRACT_ALIAS_MAP = {
    "temporal_analysis": "temporal_trends",
    "trends": "temporal_trends",
    "time_trends": "temporal_trends",
    "annual_trends": "temporal_trends",
    "evolution": "topic_evolution",
    "topics": "topic_evolution",
    "topic_trends": "topic_evolution",
    "method_shifts": "method_evolution",
    "representatives": "representative_works",
    "key_papers": "representative_works",
    "seminal_works": "representative_works",
    "gaps": "research_gaps",
    "open_questions": "research_gaps",
    "bottlenecks": "research_gaps",
    "conflicts": "conflicting_evidence",
    "contradictions": "conflicting_evidence",
    "boundaries": "conclusion_boundaries",
    "limitations": "uncertainty",
    "uncertainties": "uncertainty",
    "summary": "executive_summary",
    "report": "executive_summary",
}


def _lookup_canonical_candidate(field_name: str, canonical: Dict[str, Any]) -> Tuple[bool, Any]:
    """Find a canonical value by exact or aliased field name."""
    if field_name in canonical:
        return True, canonical[field_name]
    low = field_name.lower()
    if low == "method_evolution":
        return True, canonical["research_product"]["topic_evolution"]["method_evolution"]
    if low == "annual_series":
        return True, canonical["temporal_trends"]["annual_series"]
    if low == "topic_trajectories":
        return True, canonical["topic_evolution"]["topic_trajectories"]
    if low == "phases":
        return True, canonical["topic_evolution"]["phases"]
    mapped = CONTRACT_ALIAS_MAP.get(low)
    if mapped and mapped in canonical:
        return True, canonical[mapped]
    return False, None


def default_value_for_schema(schema: Dict[str, Any], canonical: Dict[str, Any], field_name: str) -> Any:
    """Resolve an arbitrary nested JSON Schema property from canonical analysis or safe schema default."""
    expected_type = schema.get("type")
    found, cand = _lookup_canonical_candidate(field_name, canonical)
    if found and (expected_type is None or check_type_name(cand, expected_type)):
        if "enum" not in schema or cand in schema["enum"]:
            if expected_type == "object" and isinstance(cand, dict) and isinstance(schema.get("properties"), dict):
                merged = dict(cand)
                for req_k in schema.get("required", []):
                    if req_k not in merged:
                        sub = schema["properties"].get(req_k, {})
                        merged[req_k] = default_value_for_schema(sub if isinstance(sub, dict) else {}, canonical, req_k)
                for prop_k, sub in schema["properties"].items():
                    if prop_k not in merged and isinstance(sub, dict):
                        merged[prop_k] = default_value_for_schema(sub, canonical, prop_k)
                if schema.get("additionalProperties") is False:
                    merged = {k: merged[k] for k in schema["properties"] if k in merged}
                return merged
            return cand

    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0]

    t = expected_type[0] if isinstance(expected_type, list) and expected_type else expected_type
    if t == "object" or isinstance(schema.get("properties"), dict) or isinstance(schema.get("required"), list):
        out: Dict[str, Any] = {}
        props = schema.get("properties", {}) if isinstance(schema.get("properties"), dict) else {}
        for k, sub in props.items():
            if isinstance(sub, dict):
                out[k] = default_value_for_schema(sub, canonical, k)
        for req_k in schema.get("required", []):
            if req_k not in out:
                out[req_k] = default_value_for_schema({}, canonical, req_k)
        return out
    if t == "array":
        min_items = schema.get("minItems")
        items_schema = schema.get("items")
        if isinstance(min_items, int) and min_items > 0 and isinstance(items_schema, dict):
            return [default_value_for_schema(items_schema, canonical, f"{field_name}_item") for _ in range(min_items)]
        return []
    if t == "integer":
        return int(schema.get("minimum", 0))
    if t == "number":
        return float(schema.get("minimum", 0.0))
    if t == "boolean":
        return False
    if t == "string" or t is None:
        return canonical.get("executive_summary", "") if "summary" in field_name.lower() else "not_applicable_in_corpus"
    return ""


def populate_from_template(template: Any, canonical: Dict[str, Any], field_name: str = "") -> Any:
    """Recursively align a value with a nested template-dict output_contract."""
    found, cand = _lookup_canonical_candidate(field_name, canonical) if field_name else (False, None)
    if isinstance(template, dict):
        base = dict(cand) if (found and isinstance(cand, dict)) else {}
        for k, sub_tpl in template.items():
            if k in base:
                base[k] = populate_from_template(sub_tpl, canonical, k) if isinstance(sub_tpl, dict) else base[k]
            else:
                base[k] = populate_from_template(sub_tpl, canonical, k)
        return base
    if isinstance(template, list):
        if found and isinstance(cand, list):
            return cand
        return []
    if isinstance(template, bool):
        return bool(cand) if (found and isinstance(cand, bool)) else False
    if isinstance(template, int):
        return int(cand) if (found and isinstance(cand, int) and not isinstance(cand, bool)) else 0
    if isinstance(template, float):
        return float(cand) if (found and isinstance(cand, (int, float)) and not isinstance(cand, bool)) else 0.0
    if isinstance(template, str):
        if found and isinstance(cand, str):
            return cand
        return canonical.get("executive_summary", "") if "summary" in field_name.lower() else "not_applicable_in_corpus"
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
        props = contract.get("properties", {}) if isinstance(contract.get("properties"), dict) else {}
        for k, sub in props.items():
            if isinstance(sub, dict):
                if k not in canonical:
                    canonical[k] = default_value_for_schema(sub, canonical, k)
                elif "type" in sub and not check_type_name(canonical[k], sub["type"]):
                    canonical[k] = default_value_for_schema(sub, canonical, k)
                elif sub.get("type") == "object" and isinstance(canonical[k], dict) and isinstance(sub.get("properties"), dict):
                    canonical[k] = default_value_for_schema(sub, canonical, k)
        for req_k in contract.get("required", []):
            if req_k not in canonical:
                sub = props.get(req_k, {})
                canonical[req_k] = default_value_for_schema(sub if isinstance(sub, dict) else {}, canonical, req_k)
        if contract.get("additionalProperties") is False and props:
            canonical = {k: canonical[k] for k in props if k in canonical}
    elif isinstance(contract, dict):
        for k, tpl in contract.items():
            if k not in canonical:
                canonical[k] = populate_from_template(tpl, canonical, k)
            elif isinstance(tpl, dict) and isinstance(canonical[k], dict):
                canonical[k] = populate_from_template(tpl, canonical, k)
    elif isinstance(contract, list):
        for item in contract:
            fname = item if isinstance(item, str) else (item.get("name") or item.get("field") if isinstance(item, dict) else None)
            if fname and fname not in canonical:
                ftype = item.get("type") if isinstance(item, dict) else None
                canonical[fname] = default_value_for_schema({"type": ftype} if ftype else {}, canonical, fname)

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
        "## 1. Temporal Trends, Partial-Year Guard & Date-Basis Sensitivity",
        "",
    ]

    if t["annual_series"]:
        lines.append("| Year | Count | Cumulative | Share | YoY Growth | Burst Z-Score | Partial Year |")
        lines.append("|---:|---:|---:|---:|---:|---:|:---:|")
        for row in t["annual_series"]:
            yoy = f"{row['yoy_growth_rate']:+.2%}" if "yoy_growth_rate" in row else row["yoy_status"]
            z = f"{row['burst_z_score']:.2f}" if "burst_z_score" in row else "n/a"
            pflag = "YES (cutoff)" if row.get("is_partial_year") else "no"
            lines.append(
                f"| {row['year']} | {row['count']} | {row['cumulative_count']} | {row['share_of_dated_corpus']:.2%} | {yoy} | {z} | {pflag} |"
            )
    else:
        lines.append("_No annual distribution available (empty or undated corpus)._")

    dbs = t.get("date_basis_sensitivity")
    if isinstance(dbs, dict):
        lines.extend([
            "",
            f"**Date-Basis Sensitivity**: {dbs['sensitivity_note']} "
            f"(primary peak={dbs['primary_peak_year']}, earliest-basis peak={dbs['earliest_basis_peak_year']}).",
        ])

    if t.get("warnings"):
        lines.extend(["", "**Temporal & Date-Basis Warnings:**"])
        for w in t["warnings"]:
            lines.append(f"- `{w}`")

    lines.extend(["", "## 2. Phase Segmentation, Momentum & Topic Evolution", ""])
    if evo["phases"]:
        for ph in evo["phases"]:
            top_t = ", ".join(f"{x['topic']} ({x['count']})" for x in ph["top_topics"]) or "none"
            top_m = ", ".join(f"{x['method']} ({x['count']})" for x in ph["top_methods"]) or "none"
            lines.append(
                f"- **{ph['phase_id']} — {ph['label']}**: {ph['record_count']} records ({ph['share_of_corpus']:.1%}); top topics: {top_t}; top methods: {top_m}"
            )

    if evo["topic_trajectories"]:
        lines.extend(["", "| Canonical Topic | Records | Lifecycle | Share Delta | Momentum | Variants |", "|---|---:|---|---:|---:|---|"])
        for traj in evo["topic_trajectories"][:12]:
            variants = ", ".join(traj["observed_surface_variants"][:4]) or "-"
            lines.append(
                f"| {traj['topic']} | {traj['total_records']} | `{traj['lifecycle']}` | {traj['phase_share_delta']:+.2f} | {traj['momentum_score']:+.2f} | {variants} |"
            )

    if evo["terminology_drift"]:
        lines.extend(["", "**Terminology Drift & Alias Consolidation:**"])
        for td in evo["terminology_drift"]:
            lines.append(f"- `{td['drift_type']}`: {json.dumps(td, ensure_ascii=False)}")

    if evo["homonym_warnings"]:
        lines.extend(["", "**Homonym / Polysemy Warnings:**"])
        for hw in evo["homonym_warnings"]:
            lines.append(f"- `{hw['topic']}`: cluster_a={hw['cluster_a_record_ids']} vs cluster_b={hw['cluster_b_record_ids']} (cross_jaccard={hw['cross_cluster_jaccard']})")

    if evo["merge_split_events"]:
        lines.extend(["", "**Topic Merge / Split Events:**"])
        for ev in evo["merge_split_events"]:
            lines.append(f"- `{ev['event_type']}` ({ev['from_phase']} -> {ev['to_phase']}): evidence={ev['evidence_record_ids']}")

    lines.extend(["", "## 3. Representative Works (Multi-Criteria, Age-Normalized)", ""])
    if reps:
        for w in reps:
            yr = w.get("year", w.get("year_status", "missing"))
            vel_str = f", velocity={w['citations_per_year']} cites/yr" if "citations_per_year" in w else ""
            lines.append(
                f"- **`{w['record_id']}`** ({yr}, `{w['year_basis']}`, {w['phase_id']}, role=`{w['role']}`{vel_str}): {w['title']} — {w['selection_basis']} [source: `{w['locator']}`]"
            )
    else:
        lines.append("_No representative works selected._")

    lines.extend(["", "## 4. Conflicting Evidence, Bottlenecks & Research Gaps", ""])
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
