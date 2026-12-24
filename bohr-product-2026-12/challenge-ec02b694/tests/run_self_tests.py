#!/usr/bin/env python3
"""Comprehensive offline self-test suite for challenge-ec02b694 Skill package.

Covers:
1. End-to-end illustrative 3-version case (exact arithmetic, LOOCV surrogate, Pareto, dynamic contract)
2. Automatic 3-version plan synthesis when no candidate_plans are provided
3. Automatic constraint-repair version when all supplied plans violate constraints
4. Infeasible parameter bound inversion -> exact IIS conflict diagnosis
5. Infeasible coupled & mutex constraints -> exact IIS conflict diagnosis
6. Infeasible budget/booking cap -> honest infeasible status & exact deficit
7. Missing historical data -> honest partial status with zero fabricated predictions
8. Empty/malformed inputs & dynamic binary/PDF/CSV handling in TemporaryDirectory
9. Adversarial AST injection rejection & validator tamper-detection checks
10. Dynamic output_contract schemas (JSON Schema, flat dict, bespoke keys + overrides)
11. Package hygiene (extension whitelist, file count, size, UTF-8, no __pycache__, no symlinks, no secrets)
"""

import sys

sys.dont_write_bytecode = True

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from core_optimizer import safe_eval_expr  # noqa: E402
from inspect_case import inspect_input_directory  # noqa: E402
from optimize_plan import build_and_write_outputs  # noqa: E402
from validate_output import validate_result  # noqa: E402


ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex",
    ".py", ".sh", ".js", ".html", ".css", ".svg",
}

EXPECTED_GITHUB_URL = "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-ec02b694"


def run_cli(script_name: str, args: list) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / script_name)] + args
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_illustrative_example_e2e() -> None:
    example_case = SKILL_ROOT / "examples" / "example_case.json"
    assert example_case.is_file(), "examples/example_case.json missing"

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir = t / "input"
        work_dir = t / "work"
        out_dir = t / "output"
        in_dir.mkdir()
        shutil.copy2(example_case, in_dir / "case.json")
        (in_dir / "task.md").write_text("# Illustrative Esterification Optimization Task\n", encoding="utf-8")

        p1 = run_cli("inspect_case.py", ["--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert p1.returncode == 0, f"inspect_case failed: {p1.stderr}\n{p1.stdout}"
        manifest = json.loads((work_dir / "case_manifest.json").read_text(encoding="utf-8"))
        assert manifest["case_id"] == "illustrative_example_catalytic_esterification_001"
        assert len(manifest["output_contract"]["required_fields"]) == 12

        p2 = run_cli("optimize_plan.py", [
            "--spec", str(work_dir / "optimization_spec.json"),
            "--case-json", str(in_dir / "case.json"),
            "--output-dir", str(out_dir),
        ])
        assert p2.returncode == 0, f"optimize_plan failed: {p2.stderr}\n{p2.stdout}"

        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "completed", f"Unexpected status: {res['status']}"
        assert res["selected_plan_version"] == "v3"
        assert (out_dir / "optimization_plan.md").is_file()

        plans_by_ver = {p["version"]: p for p in res["candidate_plans_audit"]}
        assert not plans_by_ver["v1"]["parameter_domain_feasible"], "v1 should violate temp & thermal budget"
        assert plans_by_ver["v1"]["parameter_violation_count"] >= 2
        assert plans_by_ver["v2"]["parameter_domain_feasible"], "v2 points should be parameter-feasible"
        assert not plans_by_ver["v2"]["resource_contract_feasible"], "v2 should exceed budget/runs"
        assert plans_by_ver["v3"]["overall_feasible"], "v3 should be fully feasible"
        assert plans_by_ver["v3"]["pareto_optimal"] is True

        # Exact hand-checked arithmetic on v3:
        # 3 pts * 2 reps = 6 exp + 2 ctrl = 8 runs, 4 batches;
        # run hours = 1.25 + 1.25 + 1.0 + 1.0 = 4.5h + 0.5h setup = 5.0h booked;
        # cost = 80 + 250 + 160 + 120 + 64 = 674.0 USD
        ra = plans_by_ver["v3"]["resource_audit"]
        assert ra["total_runs"] == 8
        assert ra["total_batches"] == 4
        assert abs(ra["booked_machine_hours"] - 5.0) < 1e-6, f"Expected 5.0h, got {ra['booked_machine_hours']}"
        assert abs(ra["cost_breakdown"]["total_cost"] - 674.0) < 1e-6, f"Expected 674.0, got {ra['cost_breakdown']['total_cost']}"

        # Competing objective conflict (temperature helps yield, worsens impurity)
        assert len(res["evidence_and_risks"]["objective_conflicts"]) >= 1

        # Standalone validator gate must pass
        p3 = run_cli("validate_output.py", [
            "--result", str(out_dir / "result.json"),
            "--case-json", str(in_dir / "case.json"),
            "--spec", str(work_dir / "optimization_spec.json"),
        ])
        assert p3.returncode == 0, f"validate_output failed: {p3.stdout}"


def test_synthesized_three_version_plans() -> None:
    case = json.loads((SKILL_ROOT / "examples" / "example_case.json").read_text(encoding="utf-8"))
    case["case_id"] = "synth_3_versions_case"
    case["candidate_plans"] = []

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert len(res["candidate_plans_audit"]) == 3
        assert res["status"] == "completed"
        assert any(p["overall_feasible"] for p in res["candidate_plans_audit"])


def test_repaired_plan_when_all_supplied_violate() -> None:
    case = json.loads((SKILL_ROOT / "examples" / "example_case.json").read_text(encoding="utf-8"))
    case["case_id"] = "all_supplied_violate_repair_case"
    # Keep only v1 (param violation) and v2 (budget violation), plus a v3 with step violation
    v3_bad_step = {
        "version": "v3",
        "name": "off_step_plan",
        "replicates": 2,
        "control_runs": 2,
        "rounds": 1,
        "sessions": 1,
        "candidate_points": [
            {"point_id": "BAD_STEP", "params": {"temperature_c": 122.5, "residence_time_min": 60, "catalyst_mg": 20}}
        ],
    }
    case["candidate_plans"] = [case["candidate_plans"][0], case["candidate_plans"][1], v3_bad_step]

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "completed"
        assert res["selected_plan_version"] == "v4_repaired"
        by_v = {p["version"]: p for p in res["candidate_plans_audit"]}
        assert not by_v["v3"]["parameter_domain_feasible"]
        assert by_v["v4_repaired"]["overall_feasible"]


def test_infeasible_bound_inversion_iis() -> None:
    case = {
        "case_id": "infeasible_temp_conflict",
        "research_goal": "Anneal film at >= 450 degC on polymer substrate rated <= 380 degC.",
        "parameters": [
            {
                "name": "anneal_temp_c",
                "unit": "degC",
                "kind": "continuous",
                "domain_min": 25.0,
                "domain_max": 600.0,
                "step": 10.0,
                "bounds": [
                    {"id": "B_goal_min", "category": "protocol_target", "min": 450.0, "hard": True, "source_id": "S_goal"},
                    {"id": "B_substrate_max", "category": "material_limit", "max": 380.0, "hard": True, "source_id": "S_mat"},
                ],
            }
        ],
        "responses": [{"name": "crystallinity_pct", "unit": "%", "goal": "maximize"}],
        "resource_contract": {"max_budget": 500.0, "cost_per_run": 50.0},
    }

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "infeasible"
        conflicts = res["exception_handling"]["infeasibility_conflicts"]
        assert len(conflicts) == 1
        assert conflicts[0]["type"] == "hard_bound_conflict"
        assert abs(conflicts[0]["gap"] - (-70.0)) < 1e-6


def test_infeasible_coupled_and_mutex_iis() -> None:
    case = {
        "case_id": "infeasible_coupled_mutex",
        "research_goal": "Test coupled constraint conflict diagnosis.",
        "parameters": [
            {"name": "solvent", "unit": "", "kind": "categorical", "allowed_values": ["THF"]},
            {"name": "temp_c", "unit": "degC", "kind": "continuous", "domain_min": 70.0, "domain_max": 90.0, "step": 10.0},
        ],
        "coupled_constraints": [
            {
                "id": "CC_thf_bp",
                "type": "mutex",
                "if": {"solvent": "THF"},
                "forbid": {"temp_c_gt": 60.0},
                "category": "safety_threshold",
                "hard": True,
                "source_id": "S_sds",
            }
        ],
        "responses": [{"name": "conversion", "unit": "%", "goal": "maximize"}],
        "resource_contract": {"max_budget": 500.0, "cost_per_run": 20.0},
    }

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "infeasible"
        iis = res["exception_handling"]["infeasibility_conflicts"]
        assert any("CC_thf_bp" in str(c.get("constraints_involved")) for c in iis)


def test_infeasible_budget_too_small() -> None:
    case = json.loads((SKILL_ROOT / "examples" / "example_case.json").read_text(encoding="utf-8"))
    case["case_id"] = "infeasible_tiny_budget"
    case["resource_contract"]["max_budget"] = 100.0  # Fixed setup 80 + machine + runs > 100

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "infeasible"
        assert any(c.get("type") == "resource_contract_violation" for c in res["exception_handling"]["infeasibility_conflicts"])


def test_missing_historical_data_honest_partial() -> None:
    case = json.loads((SKILL_ROOT / "examples" / "example_case.json").read_text(encoding="utf-8"))
    case["case_id"] = "no_history_partial_case"
    case["historical_data"] = []

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "partial"
        assert len(res["uncertainty"]["data_gaps"]) >= 1
        rec = res["experimental_plan"]["recommended_plan"]
        for pt in rec["candidate_points"]:
            for pred in pt["predicted_responses"].values():
                assert "predicted_mean" not in pred, "Must not fabricate predicted_mean when historical_data is empty"
                assert pred["prediction_status"] == "unmeasured_no_historical_data"


def test_empty_malformed_and_binary_inputs() -> None:
    # 1. Empty parameters -> blocked
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({"case_id": "empty_params_case"}), encoding="utf-8")
        # Also create dynamic CSV + fake PDF + binary blob inside tempdir only
        (in_dir / "hist.csv").write_text("temp,yield\n100,70.5\n120,82.1\n", encoding="utf-8")
        (in_dir / "paper.pdf").write_bytes(b"%PDF-1.4\n%fake-corrupted-pdf-for-fallback-test\n")
        (in_dir / "raw.bin").write_bytes(b"\x00\x01\x02\x03")

        manifest = inspect_input_directory(in_dir, work_dir)
        by_rel = {s["rel_path"]: s for s in manifest["sources"]}
        assert by_rel["hist.csv"]["total_rows"] == 2
        assert by_rel["raw.bin"]["extraction_status"] == "binary_unparsed"
        assert "extraction_status" in by_rel["paper.pdf"]

        out = build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "blocked"

    # 2. Malformed case.json does not crash inspect_case
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir = t / "in", t / "work"
        in_dir.mkdir()
        (in_dir / "case.json").write_text("{not valid json", encoding="utf-8")
        manifest = inspect_input_directory(in_dir, work_dir)
        assert manifest["case_json_error"] is not None


def test_adversarial_ast_and_validator_tamper() -> None:
    # AST sandbox must reject code execution attempts
    for bad_expr in [
        "__import__('os').system('echo bad')",
        "(lambda x: x)(1)",
        "open('/etc/passwd')",
        "[x for x in range(3)]",
        "x.__class__.__mro__",
    ]:
        ok, _, err = safe_eval_expr(bad_expr, {"x": 10})
        assert not ok and err is not None, f"Adversarial expr was not rejected: {bad_expr}"

    # Validator must catch tampering
    case = json.loads((SKILL_ROOT / "examples" / "example_case.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        build_and_write_outputs(work_dir / "optimization_spec.json", out_dir, in_dir / "case.json")

        base_res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))

        # Tamper A: placeholder string
        t1 = json.loads(json.dumps(base_res))
        t1["decision_summary"] = "TODO fill in later"
        p1 = out_dir / "t1.json"
        p1.write_text(json.dumps(t1), encoding="utf-8")
        v1 = validate_result(p1, in_dir / "case.json", work_dir / "optimization_spec.json")
        assert not v1["valid"] and any("placeholder_string" in e for e in v1["errors"])

        # Tamper B: out-of-bounds temperature on recommended plan
        t2 = json.loads(json.dumps(base_res))
        t2["experimental_plan"]["recommended_plan"]["candidate_points"][0]["params"]["temperature_c"] = 155.0
        p2 = out_dir / "t2.json"
        p2.write_text(json.dumps(t2), encoding="utf-8")
        v2 = validate_result(p2, in_dir / "case.json", work_dir / "optimization_spec.json")
        assert not v2["valid"] and any("recommended_point_violates_hard_constraint" in e for e in v2["errors"])

        # Tamper C: cost arithmetic mismatch
        t3 = json.loads(json.dumps(base_res))
        t3["experimental_plan"]["recommended_plan"]["resource_audit"]["cost_breakdown"]["total_cost"] = 123.45
        p3 = out_dir / "t3.json"
        p3.write_text(json.dumps(t3), encoding="utf-8")
        v3 = validate_result(p3, in_dir / "case.json", work_dir / "optimization_spec.json")
        assert not v3["valid"] and any("cost_arithmetic_mismatch" in e for e in v3["errors"])

        # Tamper D: predicted response falsely tagged is_measured=True
        t4 = json.loads(json.dumps(base_res))
        first_preds = t4["experimental_plan"]["recommended_plan"]["candidate_points"][0]["predicted_responses"]
        first_preds["yield_pct"]["is_measured"] = True
        p4 = out_dir / "t4.json"
        p4.write_text(json.dumps(t4), encoding="utf-8")
        v4 = validate_result(p4, in_dir / "case.json", work_dir / "optimization_spec.json")
        assert not v4["valid"] and any("predicted_response_missing_unmeasured_flag" in e for e in v4["errors"])

        # Tamper E: missing output_contract field
        t5 = json.loads(json.dumps(base_res))
        del t5["cost_breakdown"]
        p5 = out_dir / "t5.json"
        p5.write_text(json.dumps(t5), encoding="utf-8")
        v5 = validate_result(p5, in_dir / "case.json", work_dir / "optimization_spec.json")
        assert not v5["valid"] and any("missing_or_empty_output_contract_fields" in e for e in v5["errors"])


def test_dynamic_output_contract_schemas() -> None:
    case = json.loads((SKILL_ROOT / "examples" / "example_case.json").read_text(encoding="utf-8"))
    case["case_id"] = "json_schema_contract_case"
    case["output_contract"] = {
        "type": "object",
        "required": [
            "case_id",
            "status",
            "pareto_frontier",
            "booking_plan",
            "bespoke_executive_summary",
            "bespoke_signoff_list",
        ],
        "properties": {
            "case_id": {"type": "string"},
            "status": {"type": "string"},
            "pareto_frontier": {"type": "array"},
            "booking_plan": {"type": "object"},
            "bespoke_executive_summary": {"type": "string"},
            "bespoke_signoff_list": {"type": "array"},
        },
    }

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        in_dir, work_dir, out_dir = t / "in", t / "work", t / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        inspect_input_directory(in_dir, work_dir)
        spec_path = work_dir / "optimization_spec.json"
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec["output_overrides"] = {
            "bespoke_signoff_list": ["Lab safety officer", "Facility manager"]
        }
        spec_path.write_text(json.dumps(spec), encoding="utf-8")

        out = build_and_write_outputs(spec_path, out_dir, in_dir / "case.json")
        assert out["validation"]["valid"], out["validation"]
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert isinstance(res["bespoke_executive_summary"], str) and res["bespoke_executive_summary"]
        assert res["bespoke_signoff_list"] == ["Lab safety officer", "Facility manager"]
        assert len(res["pareto_frontier"]) >= 1


def test_package_hygiene() -> None:
    all_entries = list(SKILL_ROOT.rglob("*"))
    files = []
    total_bytes = 0
    secret_patterns = [
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
    ]

    for entry in all_entries:
        assert not entry.is_symlink(), f"Symlink forbidden: {entry}"
        assert "__pycache__" not in entry.parts, f"__pycache__ forbidden: {entry}"
        if entry.is_file():
            files.append(entry)
            ext = entry.suffix.lower()
            assert ext in ALLOWED_EXTENSIONS, f"Disallowed extension {ext} on {entry}"
            size = entry.stat().st_size
            assert size <= 500_000, f"File > 500KB: {entry} ({size} bytes)"
            total_bytes += size
            raw = entry.read_bytes()
            assert b"\x00" not in raw, f"Binary NUL byte found in {entry}"
            text = raw.decode("utf-8")
            for pat in secret_patterns:
                assert not pat.search(text), f"Secret-like pattern {pat.pattern} found in {entry}"

    assert len(files) <= 45, f"Too many files: {len(files)} > 45"
    assert total_bytes < 1_800_000, f"Total size too large: {total_bytes} bytes"

    # SKILL.md frontmatter check
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---\n")
    fm_end = skill_md.find("\n---\n", 4)
    assert fm_end > 0, "SKILL.md missing closing YAML frontmatter ---"
    fm = skill_md[4:fm_end]
    assert re.search(r"^name:\s+\S+", fm, re.MULTILINE), "SKILL.md missing name in frontmatter"
    assert re.search(r"^description:\s+\S+", fm, re.MULTILINE), "SKILL.md missing description in frontmatter"
    line_count = len(skill_md.splitlines())
    assert 120 <= line_count <= 220, f"SKILL.md line count {line_count} outside [120, 220]"

    # SUBMISSION.md required sections
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec in ("好任务", "好作品", "好效果"):
        assert sec in sub_md, f"SUBMISSION.md missing section '{sec}'"

    # GITHUB_URL.txt line 1 exact match
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert gh_lines and gh_lines[0].strip() == EXPECTED_GITHUB_URL, f"GITHUB_URL.txt mismatch: {gh_lines}"

    # Verify example_output.json is valid finite JSON
    ex_out = SKILL_ROOT / "examples" / "example_output.json"
    assert ex_out.is_file(), "examples/example_output.json missing"
    json.loads(ex_out.read_text(encoding="utf-8"))


def main() -> int:
    tests = [
        ("illustrative_example_e2e", test_illustrative_example_e2e),
        ("synthesized_three_version_plans", test_synthesized_three_version_plans),
        ("repaired_plan_when_all_supplied_violate", test_repaired_plan_when_all_supplied_violate),
        ("infeasible_bound_inversion_iis", test_infeasible_bound_inversion_iis),
        ("infeasible_coupled_and_mutex_iis", test_infeasible_coupled_and_mutex_iis),
        ("infeasible_budget_too_small", test_infeasible_budget_too_small),
        ("missing_historical_data_honest_partial", test_missing_historical_data_honest_partial),
        ("empty_malformed_and_binary_inputs", test_empty_malformed_and_binary_inputs),
        ("adversarial_ast_and_validator_tamper", test_adversarial_ast_and_validator_tamper),
        ("dynamic_output_contract_schemas", test_dynamic_output_contract_schemas),
        ("package_hygiene", test_package_hygiene),
    ]
    passed = 0
    for name, fn in tests:
        fn()
        passed += 1
        print(f"[PASS] {name}")
    print(f"\nALL {passed}/{len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
