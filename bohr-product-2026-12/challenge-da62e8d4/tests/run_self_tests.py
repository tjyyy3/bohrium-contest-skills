#!/usr/bin/env python3
"""Comprehensive offline self-tests for challenge-da62e8d4 (paper reproduction & method verification)."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import check_finite, read_json_file, write_json_file, write_utf8_text  # noqa: E402
from compare_reproduction import build_reproduction_bundle  # noqa: E402
from inspect_case import inspect_directory  # noqa: E402
from validate_output import validate_output_bundle  # noqa: E402


def test_1_normal_reproduction_and_candidate_divergence() -> None:
    """Normal two-candidate verification: Paper-Faithful RK4 reproduces, Repo-Default Euler diverges."""
    sample_dir = SKILL_ROOT / "examples" / "sample_case"
    with tempfile.TemporaryDirectory(prefix="da62_t1_") as tmp:
        out_dir = Path(tmp) / "out"
        insp = inspect_directory(sample_dir)
        assert insp["status"] == "ok", insp
        assert insp["case_id"] == "EXAMPLE-REPRO-001"
        assert "method_paper_faithful.py" in insp["discovered_python_scripts"]
        assert "method_repo_default.py" in insp["discovered_python_scripts"]

        result, code = build_reproduction_bundle(out_dir=out_dir, input_dir=sample_dir)
        assert code == 0, f"Unexpected exit code {code}"
        assert result["status"] == "complete"
        assert result["verdict"] == "partially_reproducible"
        assert result["candidate_verdicts"]["cand_paper_rk4"] == "reproducible"
        assert result["candidate_verdicts"]["cand_repo_euler"] == "not_reproducible"
        assert result["uncertainty"]["full_original_reproduction_claimed"] is False
        assert result["uncertainty"]["trial_scope"] == "synthetic_proxy"
        assert len(result["parameter_audit"]["conflicts"]) >= 3

        # Verify comparisons classify RK4 as within_tolerance and Euler as divergent
        rk4_classes = {
            c["discrepancy_class"]
            for c in result["metric_comparisons"]
            if c["candidate_id"] == "cand_paper_rk4"
        }
        euler_classes = {
            c["discrepancy_class"]
            for c in result["metric_comparisons"]
            if c["candidate_id"] == "cand_repo_euler"
        }
        assert rk4_classes <= {"exact", "within_tolerance"}, rk4_classes
        assert euler_classes == {"divergent"}, euler_classes

        # Verify attribution links parameter_mismatch on Euler
        euler_causes = {
            cause
            for attr in result["discrepancy_attributions"]
            if attr["candidate_id"] == "cand_repo_euler"
            for cause in attr["root_causes"]
        }
        assert "parameter_mismatch" in euler_causes, euler_causes

        # Verify sanity/ablation checks ran
        sanity_kinds = {c["kind"] for c in result["ablation_and_sanity_checks"]}
        assert "candidate_parameter_diff" in sanity_kinds
        assert "same_seed_determinism" in sanity_kinds
        assert "alternate_seed_sensitivity" in sanity_kinds

        # Verify output_contract files exist & pass strict validator
        assert (out_dir / "comparisons.csv").exists()
        val = validate_output_bundle(out_dir, case_path=sample_dir / "case.json")
        assert val["ok"] is True, val


def test_2_exact_and_divergent_not_reproducible() -> None:
    """Single paper-aligned candidate that diverges beyond tolerance yields not_reproducible."""
    with tempfile.TemporaryDirectory(prefix="da62_t2_") as tmp:
        in_dir = Path(tmp) / "in"
        out_dir = Path(tmp) / "out"
        in_dir.mkdir()

        write_utf8_text(
            in_dir / "solver_div.py",
            "import json\nprint(json.dumps({'accuracy': 0.51, 'loss': 1.42}))\n",
        )
        write_json_file(
            in_dir / "case.json",
            {
                "case_id": "TEST-DIVERGE-002",
                "trial_scope": "author_original",
                "tolerances": {"abs_tol": 0.005, "rel_tol": 0.01},
                "claims": [
                    {
                        "claim_id": "C1",
                        "metric_name": "accuracy",
                        "target_value": 0.92,
                        "source_locator": "Table 2, p. 6",
                    },
                    {
                        "claim_id": "C2",
                        "metric_name": "loss",
                        "target_value": 0.21,
                        "source_locator": "Table 2, p. 6",
                    },
                ],
                "candidates": [
                    {
                        "candidate_id": "cand_main",
                        "script_path": "solver_div.py",
                        "params": {"lr": 0.001},
                    }
                ],
                "parameters": [
                    {"name": "lr", "paper_value": 0.001, "provenance_category": "paper_explicit"}
                ],
                "output_contract": {"report": "custom_report.md"},
            },
        )
        result, code = build_reproduction_bundle(out_dir=out_dir, input_dir=in_dir)
        assert code == 0
        assert result["status"] == "complete"
        assert result["verdict"] == "not_reproducible"
        assert all(c["discrepancy_class"] == "divergent" for c in result["metric_comparisons"])
        assert (out_dir / "custom_report.md").exists()
        val = validate_output_bundle(out_dir, case_path=in_dir / "case.json")
        assert val["ok"] is True, val


def test_3_missing_data_and_code_honest_refusal() -> None:
    """Missing script & missing dataset produce honest unreproducible/insufficient_evidence without fabrication."""
    with tempfile.TemporaryDirectory(prefix="da62_t3_") as tmp:
        in_dir = Path(tmp) / "in"
        out_dir = Path(tmp) / "out"
        in_dir.mkdir()

        write_json_file(
            in_dir / "case.json",
            {
                "case_id": "TEST-MISSING-003",
                "trial_scope": "author_original",
                "claims": [
                    {
                        "claim_id": "C1",
                        "metric_name": "f1_score",
                        "target_value": 0.88,
                        "source_locator": "Table 1",
                    }
                ],
                "artifacts": [
                    {
                        "artifact_id": "UPSTREAM-DATA",
                        "kind": "dataset",
                        "local_path": "data/private_benchmark.csv",
                        "status": "missing",
                        "note": "Dataset requires institutional agreement and was not included.",
                    }
                ],
                "candidates": [
                    {
                        "candidate_id": "cand_missing_script",
                        "script_path": "src/train_missing.py",
                        "dataset_path": "data/private_benchmark.csv",
                    }
                ],
            },
        )
        result, code = build_reproduction_bundle(out_dir=out_dir, input_dir=in_dir)
        assert code == 0
        assert result["status"] == "insufficient_evidence"
        assert result["verdict"] == "insufficient_evidence"
        assert result["uncertainty"]["full_original_reproduction_claimed"] is False
        assert len(result["uncertainty"]["missing_artifacts"]) >= 2
        assert result["candidate_runs"][0]["run_status"] == "missing_artifact"
        assert result["candidate_runs"][0]["metrics"] == {}
        assert result["metric_comparisons"][0]["discrepancy_class"] == "unreproducible"
        assert result["metric_comparisons"][0]["observed_value"] is None

        val = validate_output_bundle(out_dir, case_path=in_dir / "case.json")
        assert val["ok"] is True, val


def test_4_malformed_json_and_nonfinite() -> None:
    """Malformed JSON fails gracefully and emits honest status='failed' result.json."""
    with tempfile.TemporaryDirectory(prefix="da62_t4_") as tmp:
        in_dir = Path(tmp) / "in"
        out_dir = Path(tmp) / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text("{broken json: [1, 2", encoding="utf-8")

        result, code = build_reproduction_bundle(out_dir=out_dir, input_dir=in_dir)
        assert code == 1
        assert result["status"] == "failed"
        assert result["verdict"] == "failed"
        assert (out_dir / "result.json").exists()
        val = validate_output_bundle(out_dir)
        assert val["ok"] is True, val

        # Also verify NaN emitted by candidate script is caught cleanly
        in_dir2 = Path(tmp) / "in2"
        out_dir2 = Path(tmp) / "out2"
        in_dir2.mkdir()
        write_utf8_text(in_dir2 / "nan_solver.py", "print('loss=nan')\n")
        write_json_file(
            in_dir2 / "case.json",
            {
                "case_id": "TEST-NAN-004",
                "claims": [{"claim_id": "C1", "metric_name": "loss", "target_value": 0.1}],
                "candidates": [{"candidate_id": "cand_nan", "script_path": "nan_solver.py"}],
            },
        )
        res2, code2 = build_reproduction_bundle(out_dir=out_dir2, input_dir=in_dir2)
        assert code2 == 0
        assert res2["candidate_runs"][0]["run_status"] == "non_finite_output"
        assert res2["metric_comparisons"][0]["discrepancy_class"] == "unreproducible"
        assert check_finite(res2) is None
        val2 = validate_output_bundle(out_dir2, case_path=in_dir2 / "case.json")
        assert val2["ok"] is True, val2


def test_5_empty_input() -> None:
    """Empty case {} emits honest insufficient_evidence without crashing or fabricating claims."""
    with tempfile.TemporaryDirectory(prefix="da62_t5_") as tmp:
        in_dir = Path(tmp) / "in"
        out_dir = Path(tmp) / "out"
        in_dir.mkdir()
        write_json_file(in_dir / "case.json", {})

        result, code = build_reproduction_bundle(out_dir=out_dir, input_dir=in_dir)
        assert code == 0
        assert result["status"] == "insufficient_evidence"
        assert result["verdict"] == "insufficient_evidence"
        assert result["uncertainty"]["full_original_reproduction_claimed"] is False
        assert len(result["uncertainty"]["cannot_determine_items"]) >= 1
        val = validate_output_bundle(out_dir, case_path=in_dir / "case.json")
        assert val["ok"] is True, val


def test_6_validator_rejects_violations() -> None:
    """validate_output.py must catch contract mismatches, placeholders, and epistemic violations."""
    with tempfile.TemporaryDirectory(prefix="da62_t6_") as tmp:
        case_file = Path(tmp) / "case.json"
        out_dir = Path(tmp) / "out"
        out_dir.mkdir()
        write_json_file(
            case_file,
            {
                "case_id": "EXPECTED-ID",
                "output_contract": {"summary_csv": "comparisons.csv"},
            },
        )
        # Write a bad result.json violating multiple rules
        write_json_file(
            out_dir / "result.json",
            {
                "case_id": "WRONG-ID",
                "status": "complete",
                "verdict": "reproducible",
                "summary": "TODO finish summary later",
                "candidate_runs": [{"candidate_id": "c1", "run_status": "missing_artifact"}],
                "metric_comparisons": [
                    {
                        "candidate_id": "c1",
                        "metric_name": "acc",
                        "observed_value": None,
                        "target_value": None,
                        "discrepancy_class": "within_tolerance",
                    }
                ],
                "sources": [],
                "uncertainty": {
                    "full_original_reproduction_claimed": True,
                    "trial_scope": "synthetic_proxy",
                    "missing_artifacts": [{"artifact_id": "A1"}],
                    "cannot_determine_items": [],
                },
                "change_records": [],
                "delivered_files": {"result": "result.json"},
            },
        )
        val = validate_output_bundle(out_dir, case_path=case_file)
        assert val["ok"] is False
        joined = "\n".join(val["errors"])
        assert "case_id mismatch" in joined
        assert "Missing deliverable file" in joined
        assert "Placeholder token" in joined
        assert "Epistemic violation" in joined
        assert "Integrity violation" in joined


def test_7_package_hygiene() -> None:
    """Verify UTF-8 text only, no binaries/__pycache__/.pyc/symlinks, <= 45 files, < 1.8 MB."""
    files = []
    total_bytes = 0
    for p in sorted(SKILL_ROOT.rglob("*")):
        assert not p.is_symlink(), f"Symlink forbidden: {p}"
        assert "__pycache__" not in p.parts, f"__pycache__ forbidden: {p}"
        assert p.suffix != ".pyc", f".pyc forbidden: {p}"
        if p.is_file():
            files.append(p)
            size = p.stat().st_size
            total_bytes += size
            assert size < 500 * 1024, f"File exceeds 500KB: {p}"
            raw = p.read_bytes()
            assert b"\x00" not in raw, f"Binary null byte detected in {p}"
            raw.decode("utf-8")

    assert len(files) <= 45, f"Too many files: {len(files)} > 45"
    assert total_bytes < 1_800_000, f"Package too large: {total_bytes} bytes"
    github_url = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip()
    assert github_url == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-da62e8d4"


def main() -> int:
    tests = [
        test_1_normal_reproduction_and_candidate_divergence,
        test_2_exact_and_divergent_not_reproducible,
        test_3_missing_data_and_code_honest_refusal,
        test_4_malformed_json_and_nonfinite,
        test_5_empty_input,
        test_6_validator_rejects_violations,
        test_7_package_hygiene,
    ]
    passed = 0
    for fn in tests:
        fn()
        print(f"[PASS] {fn.__name__}")
        passed += 1
    print(f"\nALL {passed}/{len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
