"""Comprehensive offline self-test suite for challenge-cf1995b5 Skill."""

from __future__ import annotations

import copy
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.cli import build_result_from_spec
from scripts.constraint_checker import check_full_plan
from scripts.contract_validator import audit_package, validate_result
from scripts.protocol_optimizer import compute_schedule, evaluate_parameters, optimize_candidate_plans
from scripts.stats_power import compute_power, required_n_per_group


def _make_base_spec() -> dict:
    return {
        "case_id": "TEST_CASE_NORMAL",
        "objective": "Verify catalytic conversion across 3 temperatures.",
        "n_conditions": 3,
        "base_n_replicates": 4,
        "hypotheses": [
            {
                "id": "H1",
                "statement": "Temperature increases conversion >= 15%.",
                "null_hypothesis": "Mean conversion is equal across temperatures.",
                "decision_rule": "ANOVA p < 0.05 and conversion >= 75%.",
                "target_metric": "conversion_pct",
            }
        ],
        "variables": [
            {
                "name": "temperature",
                "role": "independent",
                "operational_definition": "Reactor setpoint",
                "measurement_method": "Type-K thermocouple",
                "unit": "degC",
            },
            {
                "name": "conversion",
                "role": "dependent",
                "operational_definition": "GC peak area ratio",
                "measurement_method": "GC-FID",
                "unit": "percent",
            },
            {
                "name": "feed_impurity",
                "role": "confounder",
                "operational_definition": "Moisture content in feedstock",
                "measurement_method": "Karl Fischer titration",
                "unit": "ppm",
                "confounder_mitigation": "Use single dried feedstock batch and randomized run order.",
            },
        ],
        "controls": [
            {
                "control_id": "C_BLANK",
                "control_type": "blank",
                "description": "Empty reactor tube",
                "confounder_ruled_out": "Thermal wall reaction",
                "expected_readout": "< 1% conversion",
                "n_runs": 1,
            },
            {
                "control_id": "C_POS",
                "control_type": "positive",
                "description": "Commercial Pt/Al2O3 standard",
                "confounder_ruled_out": "GC detector failure or flow leak",
                "expected_readout": "80-85% conversion",
                "n_runs": 1,
            },
        ],
        "parameters": [
            {
                "name": "reactor_temp",
                "value": 250,
                "unit": "degC",
                "domain_type": "discrete",
                "allowed_range_or_values": [200, 250, 300],
                "equipment_limit": [25, 500],
                "safety_limit": [20, 350],
                "out_of_range_action": "Shut heater and purge with N2",
                "source_basis": "literature:test_protocol",
            }
        ],
        "equipment": [
            {
                "equipment_id": "EQ_REACTOR",
                "model": "Fixed-bed microreactor",
                "exclusive": True,
                "replaceable": False,
                "hourly_rate": 20.0,
                "setup_overhead_hours": 0.5,
                "min_booking_block_hours": 1.0,
                "available_hours": 12.0,
                "available": True,
            }
        ],
        "materials": [
            {
                "material_id": "MAT_FEED",
                "name": "Standardized feed gas",
                "pricing_model": "per_run",
                "quantity_per_unit": 1.0,
                "unit_price": 10.0,
                "in_stock": True,
                "replaceable": False,
            }
        ],
        "steps": [
            {
                "step_id": "S1",
                "name": "Purge & heat",
                "action": "Purge reactor with N2 and ramp to setpoint",
                "duration_min": 60,
                "depends_on": [],
                "equipment_ids": ["EQ_REACTOR"],
                "material_ids": [],
                "scale_with_runs": False,
            },
            {
                "step_id": "S2",
                "name": "Catalytic test runs",
                "action": "Collect GC samples per run",
                "duration_min": 20,
                "depends_on": ["S1"],
                "equipment_ids": ["EQ_REACTOR"],
                "material_ids": ["MAT_FEED"],
                "scale_with_runs": True,
            },
        ],
        "constraints": {
            "budget_cap": 600.0,
            "time_window_hours": 10.0,
            "currency": "USD",
            "qc_runs": 1,
            "min_n_conditions": 2,
            "min_replicates": 2,
            "max_replicates": 4,
            "fixed_costs": [{"name": "GC calibration gas", "amount": 30.0}],
        },
        "statistical_goal": {
            "design_type": "one_way_anova",
            "alpha": 0.05,
            "target_power": 0.80,
            "target_effect_size": 0.90,
            "randomization": "Randomized block run order",
        },
        "sources": [{"source_id": "S1", "location": "test_spec", "claim_supported": "Baseline parameters"}],
    }


class TestExperimentalPlanSkill(unittest.TestCase):
    def test_01_stats_power_reference_values(self) -> None:
        # Two-sample t: n=26 per group, d=0.8, alpha=0.05 -> power ~ 0.80
        res_t = compute_power("two_sample_t", n_per_group=26, effect_size=0.8, alpha=0.05)
        self.assertGreaterEqual(res_t["achieved_power"], 0.79)
        self.assertLessEqual(res_t["achieved_power"], 0.83)

        # Paired t: required n for d=0.5, power=0.80 -> 33 or 34
        req_p = required_n_per_group("paired_t", effect_size=0.5, target_power=0.80, alpha=0.05)
        self.assertIn(req_p["n_per_group"], (33, 34))

        # One-way ANOVA: k=3, n=21, f=0.4 -> power ~ 0.80
        res_a = compute_power("one_way_anova", n_per_group=21, effect_size=0.4, alpha=0.05, n_groups=3)
        self.assertGreaterEqual(res_a["achieved_power"], 0.78)
        self.assertLessEqual(res_a["achieved_power"], 0.84)

    def test_02_normal_case_end_to_end(self) -> None:
        spec = _make_base_spec()
        res = build_result_from_spec(spec)
        self.assertEqual(res["status"], "complete")
        self.assertEqual(len(res["candidate_plans"]), 3)
        self.assertTrue(res["validation_summary"]["schema_valid"])
        chk = check_full_plan(res, constraints=spec["constraints"])
        self.assertTrue(chk["valid"], msg=f"Errors: {chk['errors']}")

    def test_03_resource_constrained_optimization(self) -> None:
        spec = _make_base_spec()
        # Tighten budget so v1 (3*4 + 2 + 1 = 15 runs -> ~6h eq ($120) + $150 mat + $30 fixed = $300)
        # Let's tighten budget to 240.0 so v1 ($300) fails, while smaller (n_cond, n_rep) fits!
        spec["constraints"]["budget_cap"] = 240.0
        res = build_result_from_spec(spec)
        v1, v2, v3 = res["candidate_plans"]
        self.assertFalse(v1["feasible"])
        self.assertTrue(v2["feasible"])
        self.assertLessEqual(v2["budget_summary"]["total_estimated_cost"], 240.0)
        self.assertGreaterEqual(len(res["change_records"]), 2)
        self.assertTrue(res["validation_summary"]["schema_valid"])

    def test_04_reagent_stockout_and_illustrative_examples(self) -> None:
        for fname in ("electrocatalysis_oer_case.json", "qpcr_expression_case.json"):
            spec = json.loads((_ROOT / "examples" / fname).read_text(encoding="utf-8"))
            res = build_result_from_spec(spec)
            self.assertTrue(res["validation_summary"]["schema_valid"], msg=f"{fname}: {res['validation_summary']}")
            self.assertEqual(len(res["candidate_plans"]), 3)
            self.assertIn(res["status"], ("complete", "partial"))
            # Selected plan must be feasible
            sel = next(c for c in res["candidate_plans"] if c["version_id"] == res["experimental_plan"]["selected_version_id"])
            self.assertTrue(sel["feasible"], msg=f"{fname} selected candidate infeasible: {sel['infeasibility_reasons']}")

    def test_05_unsafe_and_impossible_budget_infeasible(self) -> None:
        # Case A: Unsafe parameter (temp = 480 > safety_limit 350)
        spec_unsafe = _make_base_spec()
        spec_unsafe["parameters"][0]["value"] = 480
        spec_unsafe["parameters"][0]["allowed_range_or_values"] = [200, 250, 300, 480]
        p_eval = evaluate_parameters(spec_unsafe["parameters"])
        self.assertTrue(p_eval["unsafe"])
        self.assertFalse(p_eval["valid"])

        res_unsafe = build_result_from_spec(spec_unsafe)
        v1 = res_unsafe["candidate_plans"][0]
        self.assertTrue(v1["unsafe"])
        self.assertFalse(v1["feasible"])
        # v2 repairs temperature back inside safe domain [20, 350]
        v2 = res_unsafe["candidate_plans"][1]
        self.assertFalse(v2["unsafe"])
        self.assertTrue(v2["feasible"])

        # Case B: Impossible budget (below fixed cost $30)
        spec_imp = _make_base_spec()
        spec_imp["constraints"]["budget_cap"] = 20.0
        res_imp = build_result_from_spec(spec_imp)
        self.assertEqual(res_imp["status"], "infeasible")
        self.assertTrue(res_imp["validation_summary"]["schema_valid"])

        # Honesty check: forcing status='complete' on infeasible result must FAIL validation
        bad_res = copy.deepcopy(res_imp)
        bad_res["status"] = "complete"
        val = validate_result(bad_res, case_data=spec_imp)
        self.assertFalse(val["valid"])

    def test_06_dynamic_output_contract_and_finiteness_placeholders(self) -> None:
        spec = _make_base_spec()
        case_with_contract = {
            "case_id": "TEST_CASE_NORMAL",
            "output_contract": {
                "required": ["case_id", "experimental_plan", "custom_mandatory_field"]
            },
        }
        res = build_result_from_spec(spec, case_data=case_with_contract)
        # Missing custom_mandatory_field must be flagged
        self.assertFalse(res["validation_summary"]["schema_valid"])
        self.assertTrue(any("custom_mandatory_field" in e for e in res["validation_summary"]["errors"]))

        # Add custom field -> passes
        res["custom_mandatory_field"] = "verified"
        val_ok = validate_result(res, case_data=case_with_contract)
        self.assertTrue(val_ok["valid"], msg=val_ok["errors"])

        # Inject NaN and TBD placeholder -> must fail
        res_nan = copy.deepcopy(res)
        res_nan["candidate_plans"][0]["budget_summary"]["total_estimated_cost"] = math.nan
        val_nan = validate_result(res_nan)
        self.assertFalse(val_nan["valid"])

        res_tbd = copy.deepcopy(res)
        res_tbd["experimental_plan"]["hypotheses"][0]["decision_rule"] = "TBD later"
        val_tbd = validate_result(res_tbd)
        self.assertFalse(val_tbd["valid"])

    def test_07_dag_cycle_and_empty_or_malformed_inputs(self) -> None:
        # Cyclic DAG raises ValueError
        with self.assertRaises(ValueError):
            compute_schedule(
                steps=[
                    {"step_id": "A", "duration_min": 10, "depends_on": ["B"]},
                    {"step_id": "B", "duration_min": 10, "depends_on": ["A"]},
                ],
                equipment=[],
                total_runs=1,
            )

        # Empty spec raises ValueError
        with self.assertRaises(ValueError):
            optimize_candidate_plans({})

        # Empty result fails validator cleanly
        val_empty = validate_result({})
        self.assertFalse(val_empty["valid"])

        # Malformed JSON via CLI fails cleanly with non-zero exit code
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_json = Path(tmpdir) / "bad.json"
            bad_json.write_text("{broken json", encoding="utf-8")
            out_json = Path(tmpdir) / "out.json"
            proc = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(_ROOT / "scripts" / "cli.py"),
                    "optimize", "--spec", str(bad_json), "--out", str(out_json),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Malformed JSON", proc.stderr)

    def test_08_package_hygiene_audit(self) -> None:
        aud = audit_package(_ROOT)
        self.assertTrue(aud["valid"], msg=f"Package audit errors: {aud['errors']}")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestExperimentalPlanSkill)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
