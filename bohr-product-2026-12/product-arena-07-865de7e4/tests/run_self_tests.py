#!/usr/bin/env python3
"""Comprehensive self-test suite for the LaTeX Authoring & Compilation Skill.

Runs offline verification of all Python tools, plus real TeX compilation tests
inside isolated temporary directories whenever pdflatex/bibtex are installed.
Always execute with `python -B -X utf8 tests/run_self_tests.py`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PKG_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PKG_ROOT / "scripts"
EXAMPLES_DIR = PKG_ROOT / "examples"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_runner  # noqa: E402
import env_probe  # noqa: E402
import latex_lint  # noqa: E402
import log_diagnoser  # noqa: E402
import source_diff_tracker  # noqa: E402
import validate_result  # noqa: E402


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_env_probe() -> dict[str, Any]:
    tex = EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"
    rep = env_probe.probe_environment(tex_file=tex)
    _assert("engines" in rep and "pdflatex" in rep["engines"], "Missing engines in env_probe")
    _assert(len(rep["reproducibility_fingerprint"]) == 16, "Invalid reproducibility_fingerprint")
    cls_names = [c["name"] for c in rep["class_checks"]]
    pkg_names = [p["name"] for p in rep["package_checks"]]
    _assert("article" in cls_names, f"Expected article class check, got {cls_names}")
    _assert("amsmath" in pkg_names and "booktabs" in pkg_names, f"Missing pkg checks: {pkg_names}")
    return {"can_compile": rep["can_compile"], "fingerprint": rep["reproducibility_fingerprint"]}


def test_lint_defective_sample() -> dict[str, Any]:
    main_tex = EXAMPLES_DIR / "sample_case_input" / "main.tex"
    rep = latex_lint.lint_project(main_tex)
    codes = {i["code"] for i in rep["issues"]}
    expected_codes = {
        "HYPERREF_LOAD_ORDER",
        "UNESCAPED_UNDERSCORE_PROSE",
        "LIKELY_UNESCAPED_PERCENT",
        "LABEL_BEFORE_CAPTION",
        "BOOKTABS_VERTICAL_RULES",
        "TABLE_ROW_TOO_MANY_COLS",
        "UNDEFINED_REFERENCE",
        "UNDEFINED_CITATION",
        "BIB_DUPLICATE_KEY",
        "BIB_UNESCAPED_AMP",
        "TRAILING_BACKSLASH_IN_MATH",
    }
    missing = expected_codes - codes
    _assert(not missing, f"Defective sample linter missed codes: {sorted(missing)}; got {sorted(codes)}")
    _assert(not rep["summary"]["passed"], "Defective sample must fail lint")
    _assert("sections/methods.tex" in rep["project_graph"]["tex_files"], "Child file not traversed")
    return {"detected_codes": len(codes), "errors": rep["summary"]["error_count"], "warnings": rep["summary"]["warning_count"]}


def test_lint_fixed_sample_clean() -> dict[str, Any]:
    fixed_tex = EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"
    rep = latex_lint.lint_project(fixed_tex)
    _assert(rep["summary"]["passed"], f"Fixed sample should pass lint, got issues: {rep['issues']}")
    _assert(rep["summary"]["warning_count"] == 0, f"Expected 0 warnings on fixed sample, got: {rep['issues']}")
    _assert(rep["recommended_engine"] == "pdflatex", f"Unexpected engine: {rep['recommended_engine']}")
    _assert(rep["bib_backend"] == "bibtex", f"Unexpected bib backend: {rep['bib_backend']}")
    return {"errors": 0, "warnings": 0}


def test_lint_edge_cases() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        # Case 1: package conflicts, brace/env mismatch, cleveref order, verbatim & URL masking
        t1 = td / "edge1.tex"
        t1.write_text(
            "\n".join(
                [
                    "% !TeX program = pdflatex",
                    "\\documentclass{IEEEtran}",
                    "\\usepackage{fontspec}",
                    "\\usepackage{cleveref}",
                    "\\usepackage{hyperref}",
                    "\\usepackage{subfig}",
                    "\\usepackage{subcaption}",
                    "\\usepackage{biblatex}",
                    "\\usepackage{natbib}",
                    "\\begin{document}",
                    "Valid URL should not trigger underscore: \\url{https://example.org/data_v1_test}.",
                    "\\begin{verbatim}",
                    "raw_underscore_in_verbatim & 50% untouched {",
                    "\\end{verbatim}",
                    "\\begin{table}\\resizebox{\\textwidth}{!}{\\begin{tabular}{ll} a & b \\\\ \\end{tabular}}\\end{table}",
                    "\\begin{align} x = 1 \\label{eq:dup} \\end{equation}",
                    "\\label{eq:dup}",
                    "Unclosed brace \\textbf{hello",
                    "\\end{document}",
                ]
            ),
            encoding="utf-8",
        )
        rep1 = latex_lint.lint_project(t1)
        codes1 = {i["code"] for i in rep1["issues"]}
        for expected in (
            "ENGINE_PACKAGE_CONFLICT",
            "POST_HYPERREF_ORDER",
            "CONFLICTING_PACKAGES",
            "TABLE_SCALING_ANTIPATTERN",
            "ENV_MISMATCH",
            "DUPLICATE_LABEL",
            "UNCLOSED_BRACE",
            "TEMPLATE_REQUIRED_FIELD",
        ):
            _assert(expected in codes1, f"Edge case missed {expected}; got {sorted(codes1)}")
        _assert("UNESCAPED_UNDERSCORE_PROSE" not in codes1, f"False positive underscore on URL/verbatim: {rep1['issues']}")
        _assert("UNESCAPED_AMP_PROSE" not in codes1, f"False positive amp in verbatim: {rep1['issues']}")

        # Case 2: CJK + biblatex auto-detection
        t2 = td / "edge2.tex"
        t2.write_text(
            "\n".join(
                [
                    "\\documentclass{ctexart}",
                    "\\usepackage{biblatex}",
                    "\\addbibresource{refs.bib}",
                    "\\begin{document}",
                    "中文科研测试文档。",
                    "\\printbibliography",
                    "\\end{document}",
                ]
            ),
            encoding="utf-8",
        )
        rep2 = latex_lint.lint_project(t2)
        _assert(rep2["recommended_engine"] == "xelatex", f"Expected xelatex for ctexart, got {rep2['recommended_engine']}")
        _assert(rep2["bib_backend"] == "biber", f"Expected biber for biblatex, got {rep2['bib_backend']}")
    return {"edge_codes_verified": 8}


def test_log_diagnoser_root_vs_cascade() -> dict[str, Any]:
    sample_log = "\n".join(
        [
            "This is pdfTeX, Version 3.141592653",
            "(./main.tex",
            "! LaTeX Error: File `custompkg.sty' not found.",
            "l.5 \\usepackage{custompkg}",
            "",
            "./sections/methods.tex:18: Undefined control sequence.",
            "l.18 \\custommacro{x}",
            "",
            "./sections/methods.tex:24: Missing $ inserted.",
            "l.24 model_v2",
            "",
            "./sections/methods.tex:24: Missing $ inserted.",
            "l.24 model_v2",
            "",
            "Overfull \\hbox (18.4pt too wide) in paragraph at lines 30--34",
            "LaTeX Warning: Reference `eq:missing' on page 2 undefined on input line 40.",
            "LaTeX Warning: Citation `ghost2025' on page 2 undefined on input line 42.",
            "LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.",
            "Missing character: There is no Ω in font cmr10!",
            "! Emergency stop.",
            "Fatal error occurred, no output PDF file produced!",
        ]
    )
    sample_blg = "\n".join(
        [
            "This is BibTeX, Version 0.99d",
            'Warning--I didn\'t find a database entry for "ghost2025"',
            "Repeated entry---line 12 of file refs.bib",
        ]
    )
    diag = log_diagnoser.parse_tex_log(sample_log)
    bdiag = log_diagnoser.parse_bib_log(sample_blg)

    _assert(not diag["compile_succeeded"], "Error log must not report compile_succeeded")
    _assert(diag["root_cause_count"] == 2, f"Expected 2 root causes (missing_package + first math_mode_error), got {diag['root_cause_count']}")
    _assert(diag["cascade_count"] == 3, f"Expected 3 cascade errors, got {diag['cascade_count']}")
    _assert("custompkg.sty" in diag["missing_dependencies"], "Missing custompkg.sty dependency")
    _assert(diag["overflow_summary"]["max_overfull_hbox_pt"] == 18.4, "Overfull hbox pt mismatch")
    _assert(diag["needs_rerun"], "Expected needs_rerun=True")
    _assert(len(diag["undefined_references"]) == 1 and diag["undefined_references"][0]["key"] == "eq:missing", "Undef ref missed")
    _assert(len(diag["undefined_citations"]) == 1 and diag["undefined_citations"][0]["key"] == "ghost2025", "Undef cite missed")
    _assert(len(diag["missing_characters"]) == 1, "Missing character not parsed")
    _assert(not bdiag["bib_ok"] and "ghost2025" in bdiag["missing_keys"], f"Bib log parse failed: {bdiag}")
    return {"root_causes": diag["root_cause_count"], "cascades": diag["cascade_count"]}


def test_build_runner_offline_fallback() -> dict[str, Any]:
    fixed_tex = EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"
    dry = build_runner.build_project(fixed_tex, dry_run=True)
    _assert(dry["status"] == "dry_run" and not dry["compiled"], f"Unexpected dry_run manifest: {dry}")
    _assert("bibtex" in dry["reproduce_command"], "Missing bibtex in dry-run reproduce_command")

    unavail = build_runner.build_project(fixed_tex, force_engine_unavailable=True)
    _assert(unavail["status"] == "engine_unavailable" and not unavail["compiled"], "Expected engine_unavailable status")
    _assert(any("not installed" in g for g in unavail["environment_gaps"]), "Missing honest environment_gap")
    return {"dry_run": "ok", "engine_unavailable_fallback": "ok"}


def test_build_runner_real_tex_if_available() -> dict[str, Any]:
    if not shutil.which("pdflatex"):
        return {"skipped": True, "reason": "pdflatex not installed in local environment"}

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        # 1. Clean fixed example should compile and converge cleanly
        fixed_work = td / "fixed_work"
        fixed_tex = EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"
        manifest = build_runner.build_project(fixed_tex, work_dir=fixed_work, max_passes=4)
        _assert(manifest["compiled"], f"Fixed example failed real pdflatex compile: {manifest}")
        _assert(manifest["converged"], f"Fixed example did not converge: {manifest['passes']}")
        _assert(manifest["diagnostics"]["error_count"] == 0, "Expected 0 TeX errors on fixed example")
        _assert(not manifest["diagnostics"]["undefined_references"], "Unexpected undefined refs after convergence")
        _assert(not manifest["diagnostics"]["undefined_citations"], "Unexpected undefined cites after convergence")
        _assert(manifest["pdf_sha256"] and manifest["pdf_size_bytes"] > 500, "PDF output missing or empty")

        # 2. Defective example should fail compile and yield structured root-cause diagnostics
        bad_work = td / "bad_work"
        bad_tex = EXAMPLES_DIR / "sample_case_input" / "main.tex"
        bad_manifest = build_runner.build_project(bad_tex, work_dir=bad_work, max_passes=2)
        _assert(not bad_manifest["compiled"], "Defective example should fail compilation")
        _assert(bad_manifest["diagnostics"]["error_count"] > 0, "Expected real TeX errors on defective example")
        _assert(len(bad_manifest["diagnostics"]["recommended_actions"]) > 0, "Expected actionable fix recipes")

    return {
        "skipped": False,
        "fixed_status": manifest["status"],
        "fixed_passes": len(manifest["passes"]),
        "fixed_pdf_pages": manifest["pdf_pages"],
        "defective_errors_caught": bad_manifest["diagnostics"]["error_count"],
    }


def test_source_diff_tracker() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        a_dir = td / "orig"
        b_dir = td / "edit"
        a_dir.mkdir()
        b_dir.mkdir()

        (a_dir / "paper.tex").write_text(
            "\\begin{document}\nAccuracy is 94.5% on model_v2 \\cite{smith2024}.\n\\label{eq:a}\n\\end{document}\n",
            encoding="utf-8",
        )
        # Preserves numbers, escapes syntax, adds label
        (b_dir / "paper.tex").write_text(
            "\\begin{document}\nAccuracy is 94.5\\% on model\\_v2 \\cite{smith2024}.\n\\label{eq:a}\n\\label{eq:b}\n\\end{document}\n",
            encoding="utf-8",
        )
        rep = source_diff_tracker.compare_sources(a_dir, b_dir)
        _assert(rep["summary"]["files_changed"] == 1, "Expected 1 changed file")
        _assert("eq:b" in rep["fact_preservation_audit"]["labels_added"], "Added label not tracked")

        # Mutate a number silently -> must flag warning
        (b_dir / "paper.tex").write_text(
            "\\begin{document}\nAccuracy is 99.1\\% on model\\_v2 \\cite{smith2024}.\n\\label{eq:a}\n\\end{document}\n",
            encoding="utf-8",
        )
        rep_drift = source_diff_tracker.compare_sources(a_dir, b_dir)
        _assert(not rep_drift["fact_preservation_audit"]["numeric_tokens_unchanged"], "Numeric drift not detected")
        _assert(len(rep_drift["fact_preservation_audit"]["audit_warnings"]) > 0, "Missing numeric drift warning")
    return {"drift_detected": True}


def test_validate_result_dynamic_contract() -> dict[str, Any]:
    case_path = EXAMPLES_DIR / "sample_case_input" / "case.json"
    res_path = EXAMPLES_DIR / "sample_expected_output" / "result_example.json"
    ok = validate_result.validate_result(
        res_path, case_path=case_path, output_dir=EXAMPLES_DIR / "sample_expected_output"
    )
    _assert(ok["passed"], f"Example result failed validation: {ok['errors']}")

    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        # Dynamic list-of-keys contract + missing field + wrong type + missing artifact
        c2 = td / "case2.json"
        c2.write_text(
            json.dumps(
                {
                    "case_id": "dyn-99",
                    "output_contract": {
                        "custom_summary": {"type": "string"},
                        "metrics": {"type": "object"},
                    },
                }
            ),
            encoding="utf-8",
        )
        r2 = td / "res2.json"
        r2.write_text(
            json.dumps(
                {
                    "case_id": "wrong-id",
                    "status": "completed",
                    "custom_summary": "TBD fill later",
                    "main_tex": "nonexistent.tex",
                }
            ),
            encoding="utf-8",
        )
        bad = validate_result.validate_result(r2, case_path=c2, output_dir=td)
        _assert(not bad["passed"], "Invalid result unexpectedly passed")
        err_joined = " ".join(bad["errors"])
        _assert("case_id" in err_joined and "metrics" in err_joined and "nonexistent.tex" in err_joined, f"Missing expected errors: {bad['errors']}")
        _assert(any("placeholder" in w.lower() for w in bad["warnings"]), f"Missing placeholder warning: {bad['warnings']}")
    return {"example_valid": True, "negative_checks_passed": True}


def test_workflow_cli_end_to_end() -> dict[str, Any]:
    wf = SCRIPTS_DIR / "latex_workflow.py"
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        cmds = [
            [sys.executable, "-B", "-X", "utf8", str(wf), "preflight", "--tex", str(EXAMPLES_DIR / "sample_case_input" / "main.tex"), "--out", str(td / "pre.json")],
            [sys.executable, "-B", "-X", "utf8", str(wf), "build", "--tex", str(EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"), "--work", str(td / "bld"), "--dry-run", "--out", str(td / "bld.json")],
            [sys.executable, "-B", "-X", "utf8", str(wf), "audit", "--orig", str(EXAMPLES_DIR / "sample_case_input" / "main.tex"), "--edited", str(EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"), "--tex", str(EXAMPLES_DIR / "sample_expected_output" / "main_fixed.tex"), "--out", str(td / "aud.json")],
            [sys.executable, "-B", "-X", "utf8", str(wf), "validate", "--case", str(EXAMPLES_DIR / "sample_case_input" / "case.json"), "--result", str(EXAMPLES_DIR / "sample_expected_output" / "result_example.json"), "--output-dir", str(EXAMPLES_DIR / "sample_expected_output"), "--out", str(td / "val.json")],
        ]
        for cmd in cmds:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
            _assert(proc.returncode == 0, f"Workflow CLI failed ({proc.returncode}): {' '.join(cmd)}\nSTDERR: {proc.stderr}")
        for fname in ("pre.json", "bld.json", "aud.json", "val.json"):
            data = json.loads((td / fname).read_text(encoding="utf-8"))
            _assert(isinstance(data, dict), f"{fname} not a JSON object")
    return {"subcommands_passed": 4}


def test_package_hygiene() -> dict[str, Any]:
    rep = validate_result.check_package_hygiene(PKG_ROOT)
    _assert(rep["passed"], f"Package hygiene failed: {rep['errors']}")
    return {"file_count": rep["file_count"], "total_bytes": rep["total_bytes"]}


def main() -> int:
    tests = [
        ("env_probe", test_env_probe),
        ("lint_defective_sample", test_lint_defective_sample),
        ("lint_fixed_sample_clean", test_lint_fixed_sample_clean),
        ("lint_edge_cases", test_lint_edge_cases),
        ("log_diagnoser_root_vs_cascade", test_log_diagnoser_root_vs_cascade),
        ("build_runner_offline_fallback", test_build_runner_offline_fallback),
        ("build_runner_real_tex_if_available", test_build_runner_real_tex_if_available),
        ("source_diff_tracker", test_source_diff_tracker),
        ("validate_result_dynamic_contract", test_validate_result_dynamic_contract),
        ("workflow_cli_end_to_end", test_workflow_cli_end_to_end),
        ("package_hygiene", test_package_hygiene),
    ]
    results: dict[str, Any] = {}
    failed = 0
    for name, fn in tests:
        try:
            detail = fn()
            results[name] = {"status": "PASS", "detail": detail}
        except Exception as exc:
            failed += 1
            results[name] = {"status": "FAIL", "error": str(exc)}

    summary = {
        "total": len(tests),
        "passed": len(tests) - failed,
        "failed": failed,
        "results": results,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
