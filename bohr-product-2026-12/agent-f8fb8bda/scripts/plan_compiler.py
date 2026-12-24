"""Research-plan DAG compiler, coverage matrix builder, and evidence-matrix CSV exporter."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common import append_trace, dump_json, load_json, normalize_metric_key, normalize_ws

REQUIRED_SQ_FIELDS = [
    "sq_id",
    "parent_rq",
    "question",
    "object",
    "mechanism_or_variable",
    "method_or_intervention",
    "time_range",
    "comparison_axis",
    "evidence_requirement",
    "depends_on",
    "perspective",
    "search_query",
    "source_scope",
    "inclusion_rules",
    "exclusion_rules",
    "stop_rule",
]

ALLOWED_PERSPECTIVES = {
    "mainstream",
    "critic_or_counter",
    "methodology_or_confounder",
    "application_or_boundary",
    "primary_synthesis",
}

ALLOWED_EPISTEMIC = {"material_fact", "reasonable_inference", "cannot_determine"}


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9\u4e00-\u9fff]{2,}", (text or "").lower()))


def bootstrap_plan_from_inspection(inspection: dict[str, Any]) -> dict[str, Any]:
    """Generate a deterministic baseline research plan when no custom plan is supplied."""
    questions = inspection.get("questions") or [{"rq_id": "RQ1", "question": inspection.get("topic") or "Primary research objective"}]
    sub_questions: list[dict[str, Any]] = []
    for idx, rq in enumerate(questions, 1):
        rq_id = rq.get("rq_id", f"RQ{idx}")
        qtxt = rq.get("question", "")
        sub_questions.append(
            {
                "sq_id": f"SQ{idx}_MAIN",
                "parent_rq": rq_id,
                "question": qtxt,
                "object": inspection.get("topic") or "Target corpus system",
                "mechanism_or_variable": "Primary mechanism/outcome reported in corpus",
                "method_or_intervention": "Reported experimental/analytical protocols",
                "time_range": "unbounded_in_corpus",
                "comparison_axis": "Intervention/condition vs baseline/control",
                "evidence_requirement": "Verbatim locator-pinned quantitative or mechanistic outcome",
                "depends_on": [],
                "perspective": "mainstream",
                "search_query": qtxt,
                "source_scope": ["input_corpus"],
                "inclusion_rules": ["Directly addresses RQ scope with verifiable locator"],
                "exclusion_rules": ["Secondary opinion without primary data or out-of-scope system"],
                "stop_rule": "Stop once all corpus sources are screened against RQ scope.",
            }
        )
    return {
        "auto_generated": True,
        "research_brief": {
            "topic": inspection.get("topic") or "Deep Research Case",
            "research_questions": questions,
            "scope": "Bounded to verified materials in input corpus.",
            "intended_reader": "Scientific researcher / reviewer",
            "core_angle": "Evidence-grounded synthesis with explicit condition boundaries and gaps.",
        },
        "sub_questions": sub_questions,
    }


def compile_plan(
    inspection: dict[str, Any],
    plan_data: dict[str, Any] | None = None,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate question decomposition, detect dependency cycles, compute parallel waves, and audit coverage."""
    if not plan_data or not isinstance(plan_data, dict) or not plan_data.get("sub_questions"):
        plan_data = bootstrap_plan_from_inspection(inspection)

    errors: list[str] = []
    warnings: list[str] = []

    brief = plan_data.get("research_brief")
    if not isinstance(brief, dict):
        errors.append("research_brief must be an object.")
        brief = {}

    for key in ("topic", "research_questions", "scope", "core_angle"):
        val = brief.get(key)
        if not val:
            errors.append(f"research_brief missing required field: {key}")

    rqs = brief.get("research_questions") or []
    rq_ids: set[str] = set()
    for idx, rq in enumerate(rqs, 1):
        if isinstance(rq, dict) and rq.get("rq_id"):
            rq_ids.add(str(rq["rq_id"]))
        else:
            rq_ids.add(f"RQ{idx}")

    sub_questions = plan_data.get("sub_questions")
    if not isinstance(sub_questions, list) or not sub_questions:
        errors.append("sub_questions must be a non-empty list.")
        sub_questions = []

    sq_map: dict[str, dict[str, Any]] = {}
    for idx, sq in enumerate(sub_questions):
        if not isinstance(sq, dict):
            errors.append(f"sub_questions[{idx}] must be an object.")
            continue
        sq_id = str(sq.get("sq_id") or "").strip()
        if not sq_id:
            errors.append(f"sub_questions[{idx}] missing sq_id.")
            continue
        if sq_id in sq_map:
            errors.append(f"Duplicate sq_id: {sq_id}")
            continue
        for req_f in REQUIRED_SQ_FIELDS:
            val = sq.get(req_f)
            if val is None or (isinstance(val, (str, list)) and len(val) == 0 and req_f != "depends_on"):
                errors.append(f"{sq_id} missing required field: {req_f}")
        persp = str(sq.get("perspective") or "")
        if persp and persp not in ALLOWED_PERSPECTIVES:
            warnings.append(f"{sq_id} uses non-standard perspective {persp!r}.")
        if rq_ids and sq.get("parent_rq") not in rq_ids:
            warnings.append(f"{sq_id} parent_rq {sq.get('parent_rq')!r} not in declared research_questions {sorted(rq_ids)}.")
        sq_map[sq_id] = sq

    # Build DAG and run Kahn's topological sort for execution waves
    indegree: dict[str, int] = {sq_id: 0 for sq_id in sq_map}
    dependents: dict[str, list[str]] = defaultdict(list)
    dependency_edges: list[dict[str, str]] = []

    for sq_id, sq in sq_map.items():
        deps = sq.get("depends_on") or []
        if not isinstance(deps, list):
            errors.append(f"{sq_id}.depends_on must be a list.")
            continue
        for dep in deps:
            dep_s = str(dep)
            if dep_s not in sq_map:
                errors.append(f"{sq_id} depends_on unknown sq_id: {dep_s}")
                continue
            if dep_s == sq_id:
                errors.append(f"{sq_id} cannot depend on itself.")
                continue
            indegree[sq_id] += 1
            dependents[dep_s].append(sq_id)
            dependency_edges.append({"from": dep_s, "to": sq_id})

    execution_waves: list[dict[str, Any]] = []
    sq_wave_map: dict[str, int] = {}
    ready = deque(sorted(sq_id for sq_id, deg in indegree.items() if deg == 0))
    visited_count = 0
    wave_num = 1
    while ready:
        wave_nodes = list(ready)
        ready.clear()
        for sid in wave_nodes:
            sq_wave_map[sid] = wave_num
        execution_waves.append(
            {
                "wave": wave_num,
                "mode": "parallel" if len(wave_nodes) > 1 else "single",
                "sq_ids": wave_nodes,
                "queries": [{"sq_id": sid, "search_query": sq_map[sid].get("search_query", "")} for sid in wave_nodes],
            }
        )
        visited_count += len(wave_nodes)
        next_candidates: list[str] = []
        for sid in wave_nodes:
            for nxt in dependents[sid]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    next_candidates.append(nxt)
        for nxt in sorted(next_candidates):
            ready.append(nxt)
        wave_num += 1

    if visited_count != len(sq_map):
        cycle_nodes = sorted(sq_id for sq_id, deg in indegree.items() if deg > 0)
        errors.append(f"Cyclic dependency detected among sub_questions: {cycle_nodes}")

    # Deduplication check on search queries
    dedup_notes: list[str] = []
    sq_list = list(sq_map.values())
    for i in range(len(sq_list)):
        for j in range(i + 1, len(sq_list)):
            a, b = sq_list[i], sq_list[j]
            ta = _tokenize(f"{a.get('search_query', '')} {a.get('object', '')} {a.get('comparison_axis', '')}")
            tb = _tokenize(f"{b.get('search_query', '')} {b.get('object', '')} {b.get('comparison_axis', '')}")
            if ta and tb:
                jacc = len(ta & tb) / len(ta | tb)
                if jacc >= 0.85:
                    msg = (
                        f"High query overlap (Jaccard={jacc:.2f}) between {a['sq_id']} and {b['sq_id']}; "
                        "share retrieval pass rather than re-running duplicate searches."
                    )
                    dedup_notes.append(msg)
                    warnings.append(msg)
    if not dedup_notes:
        dedup_notes.append("No duplicate high-overlap sub-question queries detected; retrieval passes are distinct.")

    # Multi-angle / adversarial coverage check
    persp_counts: dict[str, int] = defaultdict(int)
    for sq in sq_map.values():
        persp_counts[str(sq.get("perspective") or "unspecified")] += 1

    if len(sq_map) >= 2 and "critic_or_counter" not in persp_counts and "methodology_or_confounder" not in persp_counts:
        warnings.append(
            "Plan lacks an explicit critic_or_counter or methodology_or_confounder sub-question; "
            "consider adding an adversarial perspective."
        )

    # Check RQ mapping coverage
    mapped_rqs = {str(sq.get("parent_rq")) for sq in sq_map.values()}
    unmapped_rqs = sorted(rq_ids - mapped_rqs)
    if unmapped_rqs:
        errors.append(f"Research questions have no mapped sub-questions: {unmapped_rqs}")

    compiled = {
        "valid": len(errors) == 0,
        "auto_generated": bool(plan_data.get("auto_generated", False)),
        "research_brief": brief,
        "sub_questions": list(sq_map.values()),
        "execution_waves": execution_waves,
        "sq_wave_map": sq_wave_map,
        "dependency_edges": dependency_edges,
        "deduplication_notes": dedup_notes,
        "stop_rules": [{"sq_id": sid, "stop_rule": sq.get("stop_rule", "")} for sid, sq in sq_map.items()],
        "perspective_coverage": dict(persp_counts),
        "errors": errors,
        "warnings": warnings,
    }

    if work_dir is not None:
        dump_json(work_dir / "research_plan_compiled.json", compiled)
        append_trace(
            work_dir / "trace.jsonl",
            "plan",
            "compile_plan",
            {"sub_question_count": len(sq_map)},
            "ok" if compiled["valid"] else "failed",
            f"Compiled {len(sq_map)} sub-questions across {len(execution_waves)} execution wave(s); "
            f"errors={len(errors)}, warnings={len(warnings)}.",
            artifacts=[str(work_dir / "research_plan_compiled.json")],
            error="; ".join(errors) if errors else None,
        )
    return compiled


def compile_matrix(
    corpus_index: dict[str, Any],
    compiled_plan: dict[str, Any],
    screening_input: list[dict[str, Any]] | dict[str, Any],
    evidence_input: list[dict[str, Any]] | dict[str, Any],
    conflicts_input: list[dict[str, Any]] | None = None,
    uncertainty_input: dict[str, Any] | None = None,
    work_dir: Path | None = None,
    replanning_input: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile screening decisions, locator-pinned evidence matrix, sub-question coverage matrix, and gaps."""
    screening_list = (
        screening_input.get("records", [])
        if isinstance(screening_input, dict)
        else (screening_input or [])
    )
    evidence_list = (
        evidence_input.get("evidence", evidence_input.get("records", []))
        if isinstance(evidence_input, dict)
        else (evidence_input or [])
    )

    corpus_sources = {s["source_id"]: s for s in corpus_index.get("sources", []) if isinstance(s, dict)}
    screening_by_src = {
        str(item.get("source_id")): item
        for item in screening_list
        if isinstance(item, dict) and item.get("source_id")
    }
    unscreened_sources = sorted(set(corpus_sources.keys()) - set(screening_by_src.keys()))

    evidence_matrix: list[dict[str, Any]] = []
    comparison_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    sq_evidence_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, ev in enumerate(evidence_list, 1):
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("evidence_id") or f"EV{idx:03d}")
        sid = str(ev.get("source_id") or "").strip()
        sq_id = str(ev.get("sq_id") or "").strip()
        scr = screening_by_src.get(sid, {})
        src_meta = corpus_sources.get(sid, {})
        comp = ev.get("comparison_fields") if isinstance(ev.get("comparison_fields"), dict) else {}
        epistemic = str(ev.get("epistemic_level") or "material_fact").strip()
        if epistemic not in ALLOWED_EPISTEMIC:
            epistemic = "material_fact"

        row = {
            "evidence_id": eid,
            "sq_id": sq_id,
            "source_id": sid,
            "record_id": str(ev.get("record_id") or src_meta.get("record_id") or sid),
            "citation_label": str(ev.get("citation_label") or src_meta.get("title") or sid),
            "source_tier": str(ev.get("source_tier") or src_meta.get("source_tier") or "unverified"),
            "screening_status": str(
                scr.get("decision") or ev.get("screening_status") or ("included" if sid in screening_by_src else "unscreened")
            ),
            "screening_reason": str(scr.get("reason") or ev.get("screening_reason") or ""),
            "locator_type": str(ev.get("locator_type") or src_meta.get("locator_type") or "paragraph_id"),
            "locator_value": str(ev.get("locator_value") or ev.get("paragraph_id") or ""),
            "quote": str(ev.get("quote") or ""),
            "comparison_fields": {
                "system_or_population": str(comp.get("system_or_population") or ""),
                "intervention_or_method": str(comp.get("intervention_or_method") or ""),
                "condition_or_context": str(comp.get("condition_or_context") or ""),
                "metric": str(comp.get("metric") or ""),
                "value_or_outcome": str(comp.get("value_or_outcome") or ""),
                "direction": str(comp.get("direction") or "neutral").lower(),
            },
            "epistemic_level": epistemic,
            "claim_text": str(ev.get("claim_text") or ev.get("finding") or ""),
        }
        evidence_matrix.append(row)
        if sq_id:
            sq_evidence_rows[sq_id].append(row)
        metric_key = normalize_metric_key(row["comparison_fields"]["metric"])
        comparison_groups[f"{sq_id}::{metric_key}"].append(row)

    # Retrieval/coverage gaps per sub-question
    unc_in = dict(uncertainty_input or {})
    retrieval_gaps: list[dict[str, Any]] = list(unc_in.get("retrieval_gaps") or [])
    existing_gap_sqs = {str(g.get("sq_id")) for g in retrieval_gaps if isinstance(g, dict) and g.get("sq_id")}

    for sq in compiled_plan.get("sub_questions", []):
        sq_id = sq.get("sq_id")
        if sq_id and len(sq_evidence_rows.get(sq_id, [])) == 0 and sq_id not in existing_gap_sqs:
            retrieval_gaps.append(
                {
                    "sq_id": sq_id,
                    "gap_type": "corpus_absence",
                    "description": f"Zero included evidence items retrieved for {sq_id} ({sq.get('question', '')}).",
                    "impact": "Sub-question cannot be answered from retrieved corpus; requires targeted follow-up or cannot_determine marking.",
                }
            )
            existing_gap_sqs.add(sq_id)

    # Build explicit sub-question coverage matrix (incorporating screening & replanning)
    replanning_log = list(replanning_input or [])
    sq_wave_map = compiled_plan.get("sq_wave_map") or {}
    replan_by_sq: dict[str, list[int]] = defaultdict(list)
    for rp in replanning_log:
        if not isinstance(rp, dict):
            continue
        rnum = int(rp.get("round") or 1)
        trig = str(rp.get("trigger_sq_id") or "").strip()
        if trig:
            replan_by_sq[trig].append(rnum)
        for added in rp.get("added_or_refined_sq_ids") or []:
            replan_by_sq[str(added)].append(rnum)

    coverage_matrix: list[dict[str, Any]] = []
    for sq in compiled_plan.get("sub_questions", []):
        sq_id = str(sq.get("sq_id") or "")
        rows = sq_evidence_rows.get(sq_id, [])
        screened_for_sq = sorted(
            {
                str(s["source_id"])
                for s in screening_list
                if isinstance(s, dict) and sq_id in (s.get("sq_ids") or [])
            }
        )
        included_for_sq = sorted(
            {
                str(s["source_id"])
                for s in screening_list
                if isinstance(s, dict)
                and str(s.get("decision") or "").lower() == "included"
                and sq_id in (s.get("sq_ids") or [])
            }
        )
        ev_sources = sorted({r["source_id"] for r in rows if r.get("source_id")})
        ev_ids = [r["evidence_id"] for r in rows]
        cov_status = "covered" if ev_ids else ("gap_documented" if sq_id in existing_gap_sqs else "uncovered")
        coverage_matrix.append(
            {
                "sq_id": sq_id,
                "parent_rq": str(sq.get("parent_rq") or ""),
                "wave": sq_wave_map.get(sq_id, 1),
                "perspective": str(sq.get("perspective") or ""),
                "depends_on": list(sq.get("depends_on") or []),
                "screened_source_ids": screened_for_sq,
                "included_source_ids": sorted(set(included_for_sq) | set(ev_sources)),
                "evidence_ids": ev_ids,
                "evidence_count": len(ev_ids),
                "source_count": len(ev_sources),
                "replan_rounds": sorted(set(replan_by_sq.get(sq_id, []))),
                "stop_rule": str(sq.get("stop_rule") or ""),
                "coverage_status": cov_status,
            }
        )

    material_facts = list(unc_in.get("material_facts") or [])
    if not material_facts:
        for row in evidence_matrix:
            if row["epistemic_level"] == "material_fact":
                material_facts.append(
                    {
                        "evidence_id": row["evidence_id"],
                        "source_id": row["source_id"],
                        "locator": f"{row['locator_type']}:{row['locator_value']}",
                        "statement": row["claim_text"] or row["quote"],
                    }
                )

    compiled = {
        "case_id": corpus_index.get("case_id", ""),
        "screening_log": screening_list,
        "unscreened_sources": unscreened_sources,
        "evidence_matrix": evidence_matrix,
        "comparison_groups": dict(comparison_groups),
        "sq_evidence_counts": {k: len(v) for k, v in sq_evidence_rows.items()},
        "coverage_matrix": coverage_matrix,
        "replanning_log": replanning_log,
        "conflicts": list(conflicts_input or []),
        "uncertainty_and_gaps": {
            "material_facts": material_facts,
            "reasonable_inferences": list(unc_in.get("reasonable_inferences") or []),
            "cannot_determine": list(unc_in.get("cannot_determine") or []),
            "biases": list(unc_in.get("biases") or []),
            "retrieval_gaps": retrieval_gaps,
        },
    }

    if work_dir is not None:
        dump_json(work_dir / "compiled_matrix.json", compiled)
        append_trace(
            work_dir / "trace.jsonl",
            "compile_matrix",
            "compile_matrix",
            {
                "evidence_count": len(evidence_matrix),
                "screening_count": len(screening_list),
                "replanning_rounds": len(replanning_log),
            },
            "ok",
            f"Compiled {len(evidence_matrix)} evidence row(s) across {len(comparison_groups)} comparison group(s), "
            f"{len(coverage_matrix)} coverage rows, retrieval_gaps={len(retrieval_gaps)}.",
            artifacts=[str(work_dir / "compiled_matrix.json")],
        )
    return compiled


def export_evidence_matrix_csv(evidence_matrix: list[dict[str, Any]], csv_path: Path) -> None:
    """Export evidence matrix as clean, delimiter-safe UTF-8 CSV without unescaped newlines."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "evidence_id",
        "sq_id",
        "source_id",
        "source_tier",
        "screening_status",
        "screening_reason",
        "locator_type",
        "locator_value",
        "system_or_population",
        "intervention_or_method",
        "condition_or_context",
        "metric",
        "value_or_outcome",
        "direction",
        "epistemic_level",
        "claim_text",
        "quote",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in evidence_matrix:
            comp = row.get("comparison_fields") or {}
            writer.writerow(
                {
                    "evidence_id": normalize_ws(str(row.get("evidence_id", ""))),
                    "sq_id": normalize_ws(str(row.get("sq_id", ""))),
                    "source_id": normalize_ws(str(row.get("source_id", ""))),
                    "source_tier": normalize_ws(str(row.get("source_tier", ""))),
                    "screening_status": normalize_ws(str(row.get("screening_status", ""))),
                    "screening_reason": normalize_ws(str(row.get("screening_reason", ""))),
                    "locator_type": normalize_ws(str(row.get("locator_type", ""))),
                    "locator_value": normalize_ws(str(row.get("locator_value", ""))),
                    "system_or_population": normalize_ws(str(comp.get("system_or_population", ""))),
                    "intervention_or_method": normalize_ws(str(comp.get("intervention_or_method", ""))),
                    "condition_or_context": normalize_ws(str(comp.get("condition_or_context", ""))),
                    "metric": normalize_ws(str(comp.get("metric", ""))),
                    "value_or_outcome": normalize_ws(str(comp.get("value_or_outcome", ""))),
                    "direction": normalize_ws(str(comp.get("direction", ""))),
                    "epistemic_level": normalize_ws(str(row.get("epistemic_level", ""))),
                    "claim_text": normalize_ws(str(row.get("claim_text", ""))),
                    "quote": normalize_ws(str(row.get("quote", ""))),
                }
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile research plan DAG and evidence matrix.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("compile-plan", help="Compile and validate question decomposition and search plan.")
    p_plan.add_argument("--inspection", required=True, help="Path to case_inspection.json")
    p_plan.add_argument("--plan", default="", help="Optional path to research_plan.json")
    p_plan.add_argument("--work-dir", required=True, help="Working directory")

    p_mat = sub.add_parser("compile-matrix", help="Compile screening log and evidence matrix.")
    p_mat.add_argument("--corpus-index", required=True, help="Path to corpus_index.json")
    p_mat.add_argument("--plan", required=True, help="Path to research_plan_compiled.json")
    p_mat.add_argument("--screening", required=True, help="Path to screening_log.json")
    p_mat.add_argument("--evidence", required=True, help="Path to evidence_records.json")
    p_mat.add_argument("--conflicts", default="", help="Optional conflicts.json")
    p_mat.add_argument("--uncertainty", default="", help="Optional uncertainty_and_gaps.json")
    p_mat.add_argument("--replanning", default="", help="Optional replanning_log.json")
    p_mat.add_argument("--work-dir", required=True, help="Working directory")

    args = parser.parse_args()
    if args.cmd == "compile-plan":
        insp = load_json(Path(args.inspection))
        plan_data = load_json(Path(args.plan)) if args.plan else None
        out = compile_plan(insp, plan_data, Path(args.work_dir))
        print(json.dumps({"valid": out["valid"], "waves": len(out["execution_waves"]), "errors": out["errors"]}, ensure_ascii=False))
        return 0 if out["valid"] else 1

    corpus = load_json(Path(args.corpus_index))
    plan = load_json(Path(args.plan))
    screening = load_json(Path(args.screening))
    evidence = load_json(Path(args.evidence))
    conflicts = load_json(Path(args.conflicts)) if args.conflicts else None
    uncertainty = load_json(Path(args.uncertainty)) if args.uncertainty else None
    replanning = load_json(Path(args.replanning)) if args.replanning else None
    out = compile_matrix(corpus, plan, screening, evidence, conflicts, uncertainty, Path(args.work_dir), replanning)
    print(json.dumps({"evidence_count": len(out["evidence_matrix"]), "coverage_rows": len(out["coverage_matrix"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
