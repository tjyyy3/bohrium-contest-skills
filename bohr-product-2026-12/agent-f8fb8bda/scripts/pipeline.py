"""Unified CLI orchestrator for the Deep Research & Literature Evidence Synthesis Skill."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running directly as `python -B -X utf8 scripts/pipeline.py ...`
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from common import dump_json, load_json
from ingest_sources import ingest_corpus
from plan_compiler import compile_matrix, compile_plan
from validate_output import assemble_and_finalize, validate_output_bundle
from verify_claims import verify_all


def cmd_inspect(args: argparse.Namespace) -> int:
    insp, corpus = ingest_corpus(Path(args.input_dir), Path(args.work_dir))
    print(
        json.dumps(
            {
                "case_id": insp["case_id"],
                "status": insp["status"],
                "source_count": corpus["source_count"],
                "readable_source_count": insp["readable_source_count"],
                "errors": insp["errors"],
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    insp = load_json(Path(args.inspection))
    plan_data = load_json(Path(args.plan)) if args.plan else None
    compiled = compile_plan(insp, plan_data, Path(args.work_dir))
    print(
        json.dumps(
            {
                "valid": compiled["valid"],
                "sub_questions": len(compiled["sub_questions"]),
                "waves": len(compiled["execution_waves"]),
                "errors": compiled["errors"],
                "warnings": compiled["warnings"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if compiled["valid"] else 1


def cmd_verify(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    corpus = load_json(Path(args.corpus_index))
    plan = load_json(Path(args.plan))
    screening = load_json(Path(args.screening)) if args.screening else []
    evidence = load_json(Path(args.evidence)) if args.evidence else []
    conflicts = load_json(Path(args.conflicts)) if args.conflicts else None
    uncertainty = load_json(Path(args.uncertainty)) if args.uncertainty else None
    synthesis = load_json(Path(args.synthesis)) if args.synthesis else None

    if synthesis is not None:
        dump_json(work_dir / "synthesis_draft.json", synthesis)

    matrix = compile_matrix(corpus, plan, screening, evidence, conflicts, uncertainty, work_dir)
    rep = verify_all(corpus, plan, matrix, synthesis, work_dir)
    print(
        json.dumps(
            {
                "passed": rep["passed"],
                "recommended_status": rep["recommended_status"],
                "critical_count": rep["critical_count"],
                "major_count": rep["major_count"],
                "minor_count": rep["minor_count"],
                "citation_trace_rate": rep["citation_trace_rate"],
                "sq_coverage_rate": rep["sq_coverage_rate"],
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    out = assemble_and_finalize(
        Path(args.work_dir),
        Path(args.output_dir),
        Path(args.case_json) if args.case_json else None,
        Path(args.extra_fields) if args.extra_fields else None,
        Path(args.change_records) if args.change_records else None,
    )
    print(
        json.dumps(
            {
                "case_id": out["result"]["case_id"],
                "status": out["result"]["status"],
                "validation_passed": out["validation"]["passed"],
                "validation_errors": out["validation"]["errors"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if out["validation"]["passed"] else 1


def cmd_validate(args: argparse.Namespace) -> int:
    rep = validate_output_bundle(Path(args.output_dir), Path(args.case_json) if args.case_json else None)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["passed"] else 1


def cmd_run_bundle(args: argparse.Namespace) -> int:
    """Run full pipeline end-to-end given input_dir and an optional pre-authored work_bundle dir."""
    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    output_dir = Path(args.output_dir)
    bundle_dir = Path(args.work_bundle) if args.work_bundle else None

    insp, corpus = ingest_corpus(input_dir, work_dir)
    plan_path = (bundle_dir / "research_plan.json") if bundle_dir and (bundle_dir / "research_plan.json").exists() else None
    plan_data = load_json(plan_path) if plan_path else None
    compiled_plan = compile_plan(insp, plan_data, work_dir)

    def _opt_load(name: str, default):
        if bundle_dir and (bundle_dir / name).exists():
            return load_json(bundle_dir / name)
        return default

    screening = _opt_load("screening_log.json", [])
    evidence = _opt_load("evidence_records.json", [])
    conflicts = _opt_load("conflicts.json", None)
    uncertainty = _opt_load("uncertainty_and_gaps.json", None)
    synthesis = _opt_load("synthesis_draft.json", None)

    if synthesis is None:
        # Honest fallback when no synthesis draft is provided (e.g., failed/empty corpus)
        rqs = (compiled_plan.get("research_brief") or {}).get("research_questions") or []
        synthesis = {
            "taxonomy_branches": [],
            "cross_branch_insights": [],
            "rq_answers": [
                {
                    "rq_id": rq.get("rq_id", f"RQ{i}"),
                    "answer_status": "cannot_determine",
                    "answer": "Cannot determine from available input corpus (no verified synthesis produced).",
                    "supporting_evidence_ids": [],
                }
                for i, rq in enumerate(rqs, 1)
            ],
        }
    dump_json(work_dir / "synthesis_draft.json", synthesis)

    matrix = compile_matrix(corpus, compiled_plan, screening, evidence, conflicts, uncertainty, work_dir)
    verify_all(corpus, compiled_plan, matrix, synthesis, work_dir)
    case_json = input_dir / "case.json"
    out = assemble_and_finalize(work_dir, output_dir, case_json if case_json.exists() else None)
    print(
        json.dumps(
            {
                "case_id": out["result"]["case_id"],
                "status": out["result"]["status"],
                "validation_passed": out["validation"]["passed"],
                "errors": out["validation"]["errors"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if out["validation"]["passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Deep Research & Literature Evidence Synthesis CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect case.json, task.md, and ingest sources.")
    p_ins.add_argument("--input-dir", required=True)
    p_ins.add_argument("--work-dir", required=True)
    p_ins.set_defaults(func=cmd_inspect)

    p_pl = sub.add_parser("plan", help="Compile and validate research plan DAG.")
    p_pl.add_argument("--inspection", required=True)
    p_pl.add_argument("--plan", default="")
    p_pl.add_argument("--work-dir", required=True)
    p_pl.set_defaults(func=cmd_plan)

    p_ver = sub.add_parser("verify", help="Compile evidence matrix and verify claims/contradictions.")
    p_ver.add_argument("--corpus-index", required=True)
    p_ver.add_argument("--plan", required=True)
    p_ver.add_argument("--screening", default="")
    p_ver.add_argument("--evidence", default="")
    p_ver.add_argument("--conflicts", default="")
    p_ver.add_argument("--uncertainty", default="")
    p_ver.add_argument("--synthesis", default="")
    p_ver.add_argument("--work-dir", required=True)
    p_ver.set_defaults(func=cmd_verify)

    p_fin = sub.add_parser("finalize", help="Assemble output bundle and validate output_contract.")
    p_fin.add_argument("--work-dir", required=True)
    p_fin.add_argument("--output-dir", required=True)
    p_fin.add_argument("--case-json", default="")
    p_fin.add_argument("--extra-fields", default="")
    p_fin.add_argument("--change-records", default="")
    p_fin.set_defaults(func=cmd_finalize)

    p_val = sub.add_parser("validate", help="Validate an existing output directory.")
    p_val.add_argument("--output-dir", required=True)
    p_val.add_argument("--case-json", default="")
    p_val.set_defaults(func=cmd_validate)

    p_rb = sub.add_parser("run-bundle", help="Run full pipeline end-to-end on input_dir + optional work_bundle.")
    p_rb.add_argument("--input-dir", required=True)
    p_rb.add_argument("--work-dir", required=True)
    p_rb.add_argument("--output-dir", required=True)
    p_rb.add_argument("--work-bundle", default="")
    p_rb.set_defaults(func=cmd_run_bundle)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
