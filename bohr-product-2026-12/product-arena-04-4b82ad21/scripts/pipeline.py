"""Unified CLI entrypoint for Introduction & Related Work Skill."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from audit_writing import run_four_pillar_audit
from draft_renderer import render_draft_artifacts
from ingest_literature import ingest_case_materials
from inspect_case import inspect_case_dir
from scaffold_blueprint import build_blueprint
from validate_contract import assemble_final_output, validate_output_bundle


def main() -> int:
    parser = argparse.ArgumentParser(description="Introduction & Related Work Verifiable Writing Pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_insp = sub.add_parser("inspect", help="Inspect /input/case.json, task.md, and source files")
    p_insp.add_argument("--input-dir", required=True)
    p_insp.add_argument("--work-dir", required=True)

    p_ing = sub.add_parser("ingest", help="Ingest literature catalog and manuscript facts")
    p_ing.add_argument("--input-dir", required=True)
    p_ing.add_argument("--work-dir", required=True)

    p_bp = sub.add_parser("blueprint", help="Build route-grouped comparative matrix & gap/contribution blueprint")
    p_bp.add_argument("--work-dir", required=True)
    p_bp.add_argument("--overrides", default="")

    p_ren = sub.add_parser("render", help="Render citation-anchored draft sections and provenance maps")
    p_ren.add_argument("--work-dir", required=True)
    p_ren.add_argument("--draft", required=True)
    p_ren.add_argument("--style", default="")

    p_aud = sub.add_parser("audit", help="Run deterministic 4-pillar academic audit")
    p_aud.add_argument("--work-dir", required=True)

    p_fin = sub.add_parser("finalize", help="Render (optional), audit, assemble /app/output, and validate contract")
    p_fin.add_argument("--work-dir", required=True)
    p_fin.add_argument("--output-dir", required=True)
    p_fin.add_argument("--case-json", default="")
    p_fin.add_argument("--draft", default="")
    p_fin.add_argument("--style", default="")
    p_fin.add_argument("--extra-fields", default="")

    p_val = sub.add_parser("validate", help="Validate /app/output bundle")
    p_val.add_argument("--output-dir", required=True)
    p_val.add_argument("--case-json", default="")

    args = parser.parse_args()

    if args.cmd == "inspect":
        res = inspect_case_dir(Path(args.input_dir), Path(args.work_dir))
        print(json.dumps({"case_id": res["case_id"], "status": res["status"], "files": len(res["files"])}, ensure_ascii=False))
        return 0 if res["status"] != "failed" else 1

    if args.cmd == "ingest":
        res = ingest_case_materials(Path(args.input_dir), Path(args.work_dir))
        print(
            json.dumps(
                {
                    "reference_count": res["catalog"]["reference_count"],
                    "empty_literature_base": res["catalog"]["empty_literature_base"],
                },
                ensure_ascii=False,
            )
        )
        return 0

    if args.cmd == "blueprint":
        ov = Path(args.overrides) if args.overrides else None
        bp = build_blueprint(Path(args.work_dir), ov)
        print(
            json.dumps(
                {
                    "groups": len(bp["related_work_groups"]),
                    "gaps": len(bp["gap_derivation_chains"]),
                    "contributions": len(bp["contribution_alignment"]),
                },
                ensure_ascii=False,
            )
        )
        return 0

    if args.cmd == "render":
        ren = render_draft_artifacts(Path(args.work_dir), Path(args.draft), args.style)
        print(json.dumps({"cited_refs": len(ren["cited_ref_ids"]), "unresolved": len(ren["unresolved_citations"])}, ensure_ascii=False))
        return 0

    if args.cmd == "audit":
        aud = run_four_pillar_audit(Path(args.work_dir))
        print(json.dumps({"passed": aud["passed"], "score": aud["overall_audit_score"], "counts": aud["counts"]}, ensure_ascii=False))
        return 0

    if args.cmd == "finalize":
        work_dir = Path(args.work_dir)
        if args.draft:
            render_draft_artifacts(work_dir, Path(args.draft), args.style)
        run_four_pillar_audit(work_dir)
        cj = Path(args.case_json) if args.case_json else None
        ef = Path(args.extra_fields) if args.extra_fields else None
        out = assemble_final_output(work_dir, Path(args.output_dir), cj, ef)
        print(json.dumps(out["validation"], ensure_ascii=False, indent=2))
        return 0 if out["validation"]["passed"] else 1

    if args.cmd == "validate":
        cj = Path(args.case_json) if args.case_json else None
        rep = validate_output_bundle(Path(args.output_dir), cj)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["passed"] else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
