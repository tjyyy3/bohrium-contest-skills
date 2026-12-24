#!/usr/bin/env python3
"""Unified single-command LaTeX Skill workflow orchestrator.

Chains environment probing, static linting, multi-pass compilation, log
diagnosis, source-diff fact auditing, and Harbor output_contract validation so
an Agent minimizes turns inside the 64-request execution budget.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_runner  # noqa: E402
import env_probe  # noqa: E402
import latex_lint  # noqa: E402
import source_diff_tracker  # noqa: E402
import validate_result  # noqa: E402


def cmd_preflight(args: argparse.Namespace) -> int:
    env_rep = env_probe.probe_environment(tex_file=args.tex)
    lint_rep = latex_lint.lint_project(args.tex, template_override=args.template)
    bundle = {
        "stage": "preflight",
        "environment": env_rep,
        "lint": lint_rep,
        "next_step_guidance": (
            "Fix static lint errors first before compiling."
            if not lint_rep["summary"]["passed"]
            else (
                "Static lint clean; proceed to `build`."
                if env_rep["can_compile"]
                else "Static lint clean, but no TeX engine is installed; deliver verified editable source + dry-run build recipe and report environment_gap honestly."
            )
        ),
    }
    _emit(bundle, args.out)
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    lint_rep = latex_lint.lint_project(args.tex, template_override=args.template)
    manifest = build_runner.build_project(
        main_tex=args.tex,
        work_dir=args.work,
        engine=args.engine,
        bib_backend=args.bib,
        max_passes=args.max_passes,
        timeout_per_pass=args.timeout,
        halt_on_error=args.halt_on_error,
        dry_run=args.dry_run,
        render_previews_dir=args.render_previews,
    )
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    bundle = {
        "stage": "build",
        "lint_summary": lint_rep["summary"],
        "lint_errors": [i for i in lint_rep["issues"] if i["severity"] == "error"][:25],
        "build": manifest,
    }
    _emit(bundle, args.out)
    return 0 if (manifest["compiled"] or manifest["status"] == "dry_run") else 1


def cmd_audit(args: argparse.Namespace) -> int:
    diff_rep = source_diff_tracker.compare_sources(args.orig, args.edited)
    lint_rep = None
    if args.tex:
        lint_rep = latex_lint.lint_project(args.tex, template_override=args.template)
    bundle = {
        "stage": "audit",
        "diff_and_fact_audit": diff_rep,
        "lint": lint_rep,
    }
    _emit(bundle, args.out)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    report = validate_result.validate_result(
        result_path=args.result,
        case_path=args.case,
        output_dir=args.output_dir,
    )
    _emit(report, args.out)
    return 0 if report["passed"] else 1


def _emit(payload: dict[str, Any], out_path: Path | None) -> None:
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unified LaTeX Authoring & Compilation Skill CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pre = sub.add_parser("preflight", help="Run env_probe + static latex_lint in one call.")
    p_pre.add_argument("--tex", type=Path, required=True)
    p_pre.add_argument("--template", default=None)
    p_pre.add_argument("--out", type=Path, default=None)
    p_pre.set_defaults(func=cmd_preflight)

    p_bld = sub.add_parser("build", help="Run static lint + multi-pass build + log diagnosis.")
    p_bld.add_argument("--tex", type=Path, required=True)
    p_bld.add_argument("--work", type=Path, required=True)
    p_bld.add_argument("--template", default=None)
    p_bld.add_argument("--engine", default="auto", choices=["auto", "pdflatex", "xelatex", "lualatex"])
    p_bld.add_argument("--bib", default="auto", choices=["auto", "bibtex", "biber", "none"])
    p_bld.add_argument("--max-passes", type=int, default=4)
    p_bld.add_argument("--timeout", type=int, default=90)
    p_bld.add_argument("--halt-on-error", action="store_true")
    p_bld.add_argument("--dry-run", action="store_true")
    p_bld.add_argument("--render-previews", type=Path, default=None)
    p_bld.add_argument("--manifest", type=Path, default=None)
    p_bld.add_argument("--out", type=Path, default=None)
    p_bld.set_defaults(func=cmd_build)

    p_aud = sub.add_parser("audit", help="Compare original vs edited sources and audit fact preservation.")
    p_aud.add_argument("--orig", type=Path, required=True)
    p_aud.add_argument("--edited", type=Path, required=True)
    p_aud.add_argument("--tex", type=Path, default=None)
    p_aud.add_argument("--template", default=None)
    p_aud.add_argument("--out", type=Path, default=None)
    p_aud.set_defaults(func=cmd_audit)

    p_val = sub.add_parser("validate", help="Validate result.json against case.json output_contract.")
    p_val.add_argument("--case", type=Path, required=True)
    p_val.add_argument("--result", type=Path, required=True)
    p_val.add_argument("--output-dir", type=Path, default=None)
    p_val.add_argument("--out", type=Path, default=None)
    p_val.set_defaults(func=cmd_validate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
