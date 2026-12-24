#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-tests for experiment trend/anomaly interpretation (example + adversarial)."""
import copy
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "analyze_experiment.py")
VALID = os.path.join(ROOT, "validate_output.py")
PY = sys.executable
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + ((" | " + detail) if detail else ""))


def run(args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run([PY, "-B"] + args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return p.returncode, p.stdout, p.stderr


def write(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def analyze(cfg, td, name):
    p = os.path.join(td, name + ".json")
    write(p, cfg)
    out = os.path.join(td, name + "_out.json")
    rc, so, se = run([SCRIPT, p, "--out", out])
    data = None
    if rc == 0 and os.path.exists(out):
        with open(out, "r", encoding="utf-8") as f:
            data = json.load(f)
    return rc, data, os.path.join(td, name + "_out.json"), se


def main():
    cfg = json.load(open(os.path.join(ROOT, "examples", "minimal_config.json"), encoding="utf-8"))
    casep = os.path.join(ROOT, "examples", "case.json")
    with tempfile.TemporaryDirectory() as td:
        rc, data, outp, se = analyze(cfg, td, "example")
        check("example_exit0", rc == 0, se[:120])
        res = data["result"]
        check("example_trends", len(res["trends"]) == 2 and all(t["direction"] == "rise" and t["plateau_from_x"] is None for t in res["trends"]), str([(t["series"], t["direction"], t["plateau_from_x"]) for t in res["trends"]]))
        an = res["anomalies"]
        check("example_anomaly", len(an) == 1 and an[0]["record_id"] == "R-S02-008" and an[0]["rule"] and an[0]["evidence"], str([(a["record_id"], a["y"]) for a in an]))
        check("example_anomaly_dimensions", an[0].get("dimensions") == {"batch": "B1", "channel": "2"}
              and res["anomaly_groups"].get("by_batch") == {"B1": ["R-S02-008"]}
              and res["anomaly_groups"].get("by_channel") == {"2": ["R-S02-008"]}, str(res.get("anomaly_groups")))
        check("example_coverage", res["coverage"]["n_records"] == 24 and res["coverage"]["n_series"] == 2, str(res["coverage"]))
        check("example_cause_strength", res["possible_causes"][0]["evidence_strength"] == "medium" and res["possible_causes"][0]["support"])
        check("example_verification", len(res["verification_steps"]) >= 3 and all(v.get("evidence_ref") for v in res["verification_steps"]))
        check("example_next_steps", any("重复" in n["step"] for n in res["next_steps"]), str([n["step"] for n in res["next_steps"]]))
        check("example_uncertainty_repeat", any("重复" in u for u in data["uncertainties"]))
        # anomaly is judged against its own series (S02 median 4.2, MAD 1.4), not all records pooled
        check("example_per_series_reference", an[0]["stat_basis"] == "series" and an[0]["deviation_basis"] == "value"
              and abs(an[0]["robust_median"] - 4.2) < 1e-9 and abs(an[0]["mad"] - 1.4) < 1e-9, str(an[0]))
        plan, br, cf = res["experiment_plan"], res["basis_and_risks"], res["confirmations"]
        check("example_plan_sections", plan["status"] == "proposed_not_executed" and plan["targets"] == ["R-S02-008"] and plan["hypotheses"] and plan["steps"]
              and br["basis"] and any("未提供重复测量" in r for r in br["risks"])
              and {"safety", "ethics", "equipment", "expert"} <= {c["kind"] for c in cf} and all(c["status"] == "unconfirmed" for c in cf),
              str((plan["status"], plan["targets"], [c["kind"] for c in cf])))

        rc, so, se = run([VALID, outp, "--case", casep])
        check("example_valid", rc == 0 and "VALID" in so and "0 errors" in so and "0 warnings" in so, so.strip().replace("\n", " | ")[:300])

        # empty records -> honest unable, no crash
        c = copy.deepcopy(cfg)
        c["case_id"] = "EMPTY-1"
        c["dataset"]["records"] = []
        rc, data, outp, se = analyze(c, td, "empty")
        check("empty_exit0_unable", rc == 0 and data["status"]["code"] == "unable_to_determine" and data["result"]["anomalies"] == [] and data["result"]["trends"] == [], str(data.get("status")))
        check("empty_plan_not_proposed", data["result"]["experiment_plan"]["status"] == "not_proposed_no_data")
        rc, so, se = run([VALID, outp])
        check("empty_validator_accept_unable", rc == 0 and "VALID" in so, so.strip().splitlines()[-1])

        # dirty y values skipped and noted; status must be partial because records are missing
        c = copy.deepcopy(cfg)
        c["case_id"] = "DIRTY-1"
        c["dataset"]["records"] += [
            {"id": "BAD-1", "series": "S01", "x": 12, "y": "not-a-number"},
            {"id": "BAD-2", "series": "S01", "x": 13, "y": None},
            {"id": "BAD-3", "series": "S01", "x": 14},
            {"id": "BAD-4", "series": "S01", "x": 15, "y": True},
        ]
        rc, data, outp, se = analyze(c, td, "dirty")
        check("dirty_exit0", rc == 0 and data["result"]["coverage"]["n_records"] == 24, str(data["result"]["coverage"]["n_records"]))
        check("dirty_limits_noted", any("未参与统计" in x for x in data["result"]["limits"]))
        check("dirty_status_partial", data["status"]["code"] == "partial" and "4" in data["status"]["reason"], str(data["status"]))

        # two series resting at different levels: the true within-series outlier must be found,
        # and the other series must not be flagged (pooled statistics got this wrong)
        c = {"case_id": "LEVELS-1", "dataset": {"name": "two levels", "fields": {"x": "x", "y": "y"}, "records": []},
             "thresholds": {"anomaly_z": 3.5}, "candidates": []}
        for i in range(12):
            c["dataset"]["records"].append({"id": "A-%d" % i, "series": "batchA", "x": i, "y": 10.0 + (i % 3) * 0.1})
            c["dataset"]["records"].append({"id": "B-%d" % i, "series": "batchB", "x": i, "y": 50.0 + (i % 3) * 0.1})
        c["dataset"]["records"][6]["y"] = 12.0  # A-3: 20 standard deviations above its own series
        rc, data, outp, se = analyze(c, td, "levels")
        ids = [a["record_id"] for a in data["result"]["anomalies"]]
        check("per_series_detects_outlier_within_level", rc == 0 and ids == ["A-3"] and all(a["stat_basis"] == "series" for a in data["result"]["anomalies"]), str(ids))
        rc, so, se = run([VALID, outp])
        check("levels_output_valid", rc == 0 and "0 errors" in so, so.strip().splitlines()[-1])

        # aligned repeated curves: a spike sits inside the curve's own spread, so the "value"
        # basis cannot see it; the "replicate" basis compares with the other records at the same x
        c = {"case_id": "REPL-1", "dataset": {"name": "aligned curves", "fields": {"x": "x", "y": "y"}, "records": []},
             "thresholds": {"anomaly_z": 3.5}, "candidates": []}
        for s in ("S1", "S2", "S3"):
            for x in range(10):
                c["dataset"]["records"].append({"id": "%s-%d" % (s, x), "series": s, "x": x, "y": float(x * x)})
        c["dataset"]["records"][15]["y"] = 55.0  # S2 x=5: 25 -> 55
        rc, data, outp, se = analyze(c, td, "repl_value")
        check("value_basis_misses_spike_on_curve", rc == 0 and data["result"]["anomalies"] == [], str(data["result"]["anomalies"]))
        c["thresholds"]["anomaly_basis"] = "replicate"
        rc, data, outp, se = analyze(c, td, "repl_replicate")
        an = data["result"]["anomalies"]
        check("replicate_basis_finds_spike_on_curve", rc == 0 and [a["record_id"] for a in an] == ["S2-5"]
              and an[0]["deviation_basis"] == "replicate" and an[0]["stat_basis"] == "replicate_group" and an[0]["reference_n"] == 2, str([(a["record_id"], a["deviation_basis"], a["reference_n"]) for a in an]))
        rc, so, se = run([VALID, outp])
        check("replicate_output_valid", rc == 0 and "0 errors" in so, so.strip().splitlines()[-1])

        # records without x: anomaly keeps x=null and the validator must accept it
        c = {"case_id": "YONLY-1", "dataset": {"name": "y only", "fields": {"y": "y"}, "records": [
            {"id": "R%d" % i, "series": "S", "y": (20.0 if i == 7 else 1.0 + 0.01 * i)} for i in range(16)]},
             "thresholds": {"anomaly_z": 3.5}, "candidates": []}
        rc, data, outp, se = analyze(c, td, "yonly")
        check("y_only_keeps_null_x", rc == 0 and [a["record_id"] for a in data["result"]["anomalies"]] == ["R7"] and data["result"]["anomalies"][0]["x"] is None, str(data["result"]["anomalies"]))
        rc, so, se = run([VALID, outp])
        check("y_only_output_valid", rc == 0 and "VALID" in so and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # high threshold -> zero anomalies, must not claim data normal
        c = copy.deepcopy(cfg)
        c["case_id"] = "HIGHTHR-1"
        c["thresholds"] = {"anomaly_z": 500.0, "anomaly_abs": 1000.0}
        rc, data, outp, se = analyze(c, td, "highthr")
        res = data["result"]
        check("highthr_zero_anomalies", rc == 0 and res["anomalies"] == [] and res["coverage"]["n_records"] == 24)
        check("highthr_no_absolute_normal_claim", "未见超阈值异常不代表数据无异常" in " ".join(v["step"] for v in res["verification_steps"]), str(res["verification_steps"]))

        # z-only detection
        c = copy.deepcopy(cfg)
        c["case_id"] = "ZONLY-1"
        c["thresholds"] = {"anomaly_z": 2.0}
        rc, data, outp, se = analyze(c, td, "zonly")
        check("zonly_detects_outlier", rc == 0 and any(a["record_id"] == "R-S02-008" for a in data["result"]["anomalies"]))

        # no candidates -> honest insufficient, still evidence
        c = copy.deepcopy(cfg)
        c["case_id"] = "NOCAUSE-1"
        c["candidates"] = []
        rc, data, outp, se = analyze(c, td, "nocause")
        check("nocause_insufficient", rc == 0 and data["result"]["possible_causes"][0]["evidence_strength"] == "insufficient")
        check("nocause_plan_hypothesis_pending", any("待确认" in h for h in data["result"]["experiment_plan"]["hypotheses"]))

        # candidate with missing fields gets honest defaults
        c = copy.deepcopy(cfg)
        c["case_id"] = "SPARSE-1"
        c["candidates"] = [{"cause": "样本混样（假设）"}]
        rc, data, outp, se = analyze(c, td, "sparse")
        pc = data["result"]["possible_causes"][0]
        check("sparse_candidate_defaults", rc == 0 and pc["evidence_strength"] == "low" and pc["support"] and pc["exclude"])

        # causes are listed strongest evidence first, not in the order the input happened to use
        c = copy.deepcopy(cfg)
        c["case_id"] = "ORDER-1"
        c["candidates"] = [{"cause": "低证据原因", "evidence_strength": "low"},
                           {"cause": "高证据原因", "evidence_strength": "high"},
                           {"cause": "中证据原因", "evidence_strength": "medium"},
                           {"cause": "另一低证据原因", "evidence_strength": "low"}]
        rc, data, outp, se = analyze(c, td, "order")
        order = [x["cause"] for x in data["result"]["possible_causes"]]
        check("causes_sorted_by_evidence_strength", rc == 0 and order == ["高证据原因", "中证据原因", "低证据原因", "另一低证据原因"], str(order))

        # caller-supplied plan fields pass through and are marked as not executed
        c = copy.deepcopy(cfg)
        c["case_id"] = "PLAN-1"
        c["experiment_plan"] = {"hypotheses": ["H1"], "variables": ["温度"], "steps": ["S1"], "parameters": {"t": 1}, "resources": ["炉"], "readout_criteria": ["R"], "controls": ["C"]}
        rc, data, outp, se = analyze(c, td, "plan")
        plan = data["result"]["experiment_plan"]
        check("plan_passthrough_not_executed", rc == 0 and plan["hypotheses"] == ["H1"] and plan["variables"] == ["温度"] and plan["status"] == "proposed_not_executed" and plan["missing_inputs"] == [], str(plan))

        # single point series
        c = copy.deepcopy(cfg)
        c["case_id"] = "SINGLE-1"
        c["dataset"]["records"] = [{"id": "ONE", "series": "S", "x": 0, "y": 1.0}]
        rc, data, outp, se = analyze(c, td, "single")
        check("single_point_insufficient", rc == 0 and data["result"]["trends"][0]["direction"] == "insufficient_points")

        # unreadable / non-object config
        p = os.path.join(td, "bad.json")
        with open(p, "wb") as f:
            f.write(b"\xff\xfe\x00broken")
        rc, so, se = run([SCRIPT, p])
        check("unreadable_exit2", rc == 2 and "ERROR" in se)
        p = os.path.join(td, "list.json")
        write(p, [1, 2, 3])
        rc, so, se = run([SCRIPT, p])
        check("non_object_exit1", rc == 1 and "ERROR" in se)

        # validator adversarial fixtures
        good = json.load(open(os.path.join(td, "example_out.json"), encoding="utf-8"))
        adv = []
        b = copy.deepcopy(good); b["result"]["anomalies"][0]["evidence"] = ""; adv.append(("anomaly_no_evidence", b))
        b = copy.deepcopy(good); b["result"]["possible_causes"][0]["support"] = ""; adv.append(("cause_no_support", b))
        b = copy.deepcopy(good); b["case_id"] = ""; adv.append(("no_case_id", b))
        b = copy.deepcopy(good); b["evidence"] = []; adv.append(("no_evidence", b))
        b = copy.deepcopy(good); b["result"]["trends"][0]["direction"] = "sideways"; adv.append(("bad_direction", b))
        b = copy.deepcopy(good); b["result"]["anomalies"][0]["threshold"] = "t"; adv.append(("threshold_str", b))
        b = copy.deepcopy(good); b["status"] = {"code": "maybe", "reason": ""}; adv.append(("bad_status", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["n_records"] = 0; adv.append(("success_zero_records", b))
        b = copy.deepcopy(good); b["evidence"] = [{"material_id": "", "supports": "x"}]; adv.append(("evidence_no_material", b))
        b = copy.deepcopy(good); b["result"]["anomalies"][0]["stat_basis"] = "everywhere"; adv.append(("bad_stat_basis", b))
        b = copy.deepcopy(good); b["result"]["experiment_plan"] = "do more experiments"; adv.append(("plan_not_object", b))
        b = copy.deepcopy(good); b["result"]["confirmations"][0].pop("status"); adv.append(("confirmation_no_status", b))
        b = copy.deepcopy(good); b["result"]["basis_and_risks"]["risks"] = []; adv.append(("risks_empty", b))
        ok = True
        for name, obj in adv:
            p = os.path.join(td, "adv_" + name + ".json")
            write(p, obj)
            rc, so, se = run([VALID, p, "--case", casep])
            if rc != 1:
                ok = False
                print("  expected INVALID for", name, "got", rc, so.strip()[:200])
        check("validator_rejects_adversarial", ok)

        # validator warnings on unknown contract field, not error
        cp = os.path.join(td, "contract_extra.json")
        write(cp, {"case_id": "DEMO-EXP-1", "output_contract": {"summary": "", "nonexistent_field_xyz": ""}})
        rc, so, se = run([VALID, os.path.join(td, "example_out.json"), "--case", cp])
        check("validator_warns_unknown_contract_field", rc == 0 and "WARNING" in so and "VALID" in so, so.strip().replace("\n", " | ")[:200])

        # a result without the plan-design sections is still valid, but the validator points it out
        b = copy.deepcopy(good)
        for key in ("experiment_plan", "basis_and_risks", "confirmations"):
            b["result"].pop(key)
        p = os.path.join(td, "no_plan.json")
        write(p, b)
        rc, so, se = run([VALID, p, "--case", casep])
        check("validator_warns_missing_plan_sections", rc == 0 and "VALID" in so
              and all(("result.%s absent" % k) in so for k in ("experiment_plan", "basis_and_risks", "confirmations")), so.strip().replace("\n", " | ")[:300])

        # validator rejects case_id mismatch
        cp = os.path.join(td, "contract_mismatch.json")
        write(cp, {"case_id": "OTHER-1"})
        rc, so, se = run([VALID, os.path.join(td, "example_out.json"), "--case", cp])
        check("validator_case_id_mismatch", rc == 1 and "mismatch" in so)

        # genuine plateau is detected when tail slope flattens
        c = {"case_id": "PLAT-1", "dataset": {"name": "plateau", "fields": {"x": "x", "y": "y"}, "records": [
            {"id": "P%d" % i, "series": "S1", "x": i, "y": v}
            for i, v in enumerate([0.0, 2.0, 4.0, 6.0, 8.0, 8.0, 8.02, 7.99, 8.01])]},
             "thresholds": {"anomaly_z": 3.5}, "candidates": []}
        rc, data, outp, se = analyze(c, td, "plateau")
        check("real_plateau_detected", rc == 0 and data["result"]["trends"][0]["plateau_from_x"] is not None, str(data["result"]["trends"][0]))

        # explicit control comparison without pooling control and treatment series
        c = {"case_id": "CTRL-1", "control_series": "CTRL",
             "dataset": {"name": "ctrl vs trt", "fields": {"x": "x", "y": "y"}, "records": []},
             "thresholds": {"anomaly_z": 3.5}, "candidates": []}
        for i in range(6):
            c["dataset"]["records"].append({"id": "C-%d" % i, "series": "CTRL", "is_control": True, "x": i, "y": 1.0 + (i % 2) * 0.05})
            c["dataset"]["records"].append({"id": "T-%d" % i, "series": "TRT", "x": i, "y": 10.0 + (i % 2) * 0.1})
        c["dataset"]["records"][-1]["y"] = 25.0  # T-5 outlier within TRT
        rc, data, outp, se = analyze(c, td, "ctrl")
        cc = data["result"]["control_comparison"]
        check("control_comparison_without_pooling", rc == 0 and cc["status"] == "compared"
              and cc["control_series"] == ["CTRL"] and [a["record_id"] for a in data["result"]["anomalies"]] == ["T-5"], str(cc))

        # mixed units -> partial + limits; saturation -> limits
        c = {"case_id": "QUAL-1", "dataset": {"name": "quality checks", "fields": {"x": "x", "y": "y"}, "records": [
            {"id": "Q0", "series": "S1", "unit": "N", "x": 0, "y": 10.0},
            {"id": "Q1", "series": "S1", "unit": "kN", "x": 1, "y": 20.0},
            {"id": "Q2", "series": "S1", "unit": "N", "x": 2, "y": 100.0},
            {"id": "Q3", "series": "S1", "unit": "N", "x": 3, "y": 100.0},
            {"id": "Q4", "series": "S1", "unit": "N", "x": 4, "y": 100.0},
        ]}, "thresholds": {"anomaly_z": 3.5, "upper_limit": 100.0}, "candidates": []}
        rc, data, outp, se = analyze(c, td, "qual")
        check("mixed_units_partial_and_saturation", rc == 0 and data["status"]["code"] == "partial"
              and any("单位" in x for x in data["result"]["limits"])
              and any("上限" in x or "饱和" in x for x in data["result"]["limits"]), str((data["status"], data["result"]["limits"])))

        # --analysis-only outputs result block directly
        p_cfg = os.path.join(td, "minimal_copy.json")
        write(p_cfg, cfg)
        rc, so, se = run([SCRIPT, p_cfg, "--analysis-only"])
        ao = json.loads(so) if rc == 0 else {}
        check("analysis_only_flag", rc == 0 and "trends" in ao and "case_id" not in ao)

        # validator catches NaN, n<=0 trend, and warns on unsorted causes
        b = copy.deepcopy(good); b["result"]["anomalies"][0]["y"] = float("nan")
        p = os.path.join(td, "adv_nan.json"); write(p, b)
        rc, so, se = run([VALID, p, "--case", casep])
        check("validator_rejects_nan", rc == 1 and "numeric" in so, so.strip())

        b = copy.deepcopy(good); b["result"]["trends"][0]["n"] = 0
        p = os.path.join(td, "adv_zero_n.json"); write(p, b)
        rc, so, se = run([VALID, p, "--case", casep])
        check("validator_rejects_zero_trend_n", rc == 1 and "positive integer" in so, so.strip())

        b = copy.deepcopy(good)
        b["result"]["possible_causes"] = [
            {"cause": "低", "evidence_strength": "low", "support": "s1", "exclude": "e1"},
            {"cause": "高", "evidence_strength": "high", "support": "s2", "exclude": "e2"},
        ]
        p = os.path.join(td, "warn_unsorted.json"); write(p, b)
        rc, so, se = run([VALID, p, "--case", casep])
        check("validator_warns_unsorted_causes", rc == 0 and "not sorted by evidence_strength" in so, so.strip())

    print("\nSELF-TESTS: %d/%d passed" % (len(PASS), len(PASS) + len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
