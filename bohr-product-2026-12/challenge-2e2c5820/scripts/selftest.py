"""Local smoke tests for the feasibility skill (synthetic fixtures only)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "scripts" / "run_feasibility.py"
sys.path.insert(0, str(ROOT / "scripts"))
import run_feasibility
FULL_PLAN = """# Plan
Hypothesis: treatment increases yield. Variables: treatment, primary endpoint.
Control group: vehicle control and untreated control. The untreated control runs in the same batch.
Equipment: 恒温培养箱, 移液器. Materials: 胎牛血清.
Total time: 3 days and 4 hours.
Temperature is 37 ± 0.5 °C; concentration 10 mM.
Risk: contamination; fallback protocol if failure occurs.
Ethics and safety: IRB approval covers this protocol. Biosafety approval status is pending.
"""


def run(input_dir, output_dir, use_subprocess=False):
    if use_subprocess:
        cp = subprocess.run(
            [sys.executable, "-B", str(RUNNER), "--input", str(input_dir), "--output", str(output_dir)],
            capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        rpath = Path(output_dir) / "result.json"
        if not rpath.exists():
            raise RuntimeError(f"result.json missing rc={cp.returncode}\nSTDOUT:\n{cp.stdout}\nSTDERR:\n{cp.stderr}")
        return cp.returncode
    return run_feasibility.main(["--input", str(input_dir), "--output", str(output_dir)])


def case_file(d, case, task="", plan=None):
    d.mkdir(parents=True, exist_ok=True)
    if case is not None:
        (d / "case.json").write_text(case if isinstance(case, str) else json.dumps(case, ensure_ascii=False), encoding="utf-8")
    if task:
        (d / "task.md").write_text(task, encoding="utf-8")
    if plan is not None:
        (d / "materials").mkdir(exist_ok=True)
        (d / "materials" / "plan.md").write_text(plan, encoding="utf-8")


def main():
    results = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        # 1. complete synthetic plan (with pending biosafety approval) via real CLI subprocess
        d = t / "full"; o = t / "full-out"
        case_file(
            d,
            {
                "case_id": "full",
                "output_contract": {"result_json_fields": ["summary", "findings", "decision", "evidence", "ethics_safety"]},
                "available_resources": ["恒温培养箱", "移液器", "胎牛血清"],
            },
            plan=FULL_PLAN,
        )
        rc = run(d, o, use_subprocess=True); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("full_exit", rc == 0))
        results.append(("full_fields", all(k in r for k in ("summary", "findings", "decision", "evidence", "ethics_safety", "case_id", "validation"))))
        results.append(("full_validation_passed", r.get("validation", {}).get("passed") is True))
        results.append(("full_all_categories", len(r.get("findings", [])) == 7))
        results.append(("full_status_success", r.get("status") == "success"))
        results.append(("full_pending_not_approved", r.get("decision") == "conditionally_feasible" and r.get("ethics_safety", {}).get("approved") is False))
        results.append(("full_compound_time_76h", r.get("time_assessment", {}).get("effective_total_hours") == 76.0))

        # 2. missing categories must be partial and list gaps
        d = t / "missing"; o = t / "missing-out"
        case_file(d, {"case_id": "missing"}, plan="Hypothesis: X. Control: vehicle. Temperature 37 ± 1 °C.")
        rc = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("missing_exit", rc == 0))
        results.append(("missing_partial", r.get("status") in ("partial", "unable_to_determine")))
        results.append(("missing_gap_listed", len(r.get("missing_information", [])) >= 1))

        # 3. TBD-only is not covered
        d = t / "tbd"; o = t / "tbd-out"
        case_file(d, {"case_id": "tbd"}, plan="Risk: TBD. Ethics approval: not specified. Hypotheses and variables are pending.")
        rc = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("tbd_not_success", r.get("status") != "success"))

        # 4. malformed JSON must not crash or fabricate a success even if task.md exists
        d = t / "bad"; o = t / "bad-out"
        case_file(d, "{not valid json", task="# Task\nFallback text should not mask broken case.json")
        rc = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("bad_exit", rc == 0))
        results.append(("bad_status", r.get("status") == "input_error"))
        results.append(("bad_no_fake_findings", r.get("findings") == []))

        # 5. empty input
        d = t / "empty"; o = t / "empty-out"; d.mkdir()
        rc = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("empty_exit", rc == 0))
        results.append(("empty_status", r.get("status") == "input_error"))

        # 6. 3 versioned candidate plans + finite parameter domains + 4-state resource contracts
        d = t / "versions"; o = t / "versions-out"
        versioned_case = {
            "case_id": "versions-demo",
            "deadline_days": 10,
            "budget": 5000,
            "parameter_domains": {"Temperature": {"min": 35.0, "max": 40.0, "unit": "°C"}},
            "resources": [
                {"name": "恒温培养箱", "status": "available", "unit_price": 0},
                {"name": "测序服务", "status": "outsourced", "unit_price": 1200, "booking_wait_days": 2},
                {"name": "质谱仪X", "status": "unavailable"},
            ],
            "candidate_plans": [
                {
                    "version_id": "v1_blocked",
                    "text": (
                        "Hypothesis: A improves yield. Variables: A, yield.\n"
                        "Control: vehicle control and blank control.\n"
                        "Equipment: 质谱仪X.\n"
                        "Step 1 takes 2 days; Step 2 takes 2 days.\n"
                        "Temperature is 45 ± 0.5 °C.\n"
                        "Risk: sensor drift; fallback stop.\n"
                        "Ethics: IRB approval #2026-01 approved."
                    ),
                },
                {
                    "version_id": "v2_incomplete",
                    "text": "Hypothesis: B improves yield. Equipment: 恒温培养箱. Temperature is 37 ± 0.5 °C.",
                },
                {
                    "version_id": "v3_ready",
                    "text": (
                        "Hypothesis: C improves yield. Variables: C, primary endpoint.\n"
                        "Control: vehicle control and untreated control.\n"
                        "Equipment: 恒温培养箱, 测序服务.\n"
                        "Step 1 takes 3 days; Step 2 takes 24 hours.\n"
                        "Temperature is 37 ± 0.5 °C.\n"
                        "Risk: contamination; fallback to backup aliquot.\n"
                        "Ethics: IRB approval #2026-02 approved; biosafety approved."
                    ),
                },
            ],
        }
        case_file(d, versioned_case)
        rc = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        v_map = {vr["version_id"]: vr for vr in r.get("version_reviews", [])}
        results.append(("versions_count_3", len(v_map) == 3))
        results.append(("versions_v1_blocked", v_map.get("v1_blocked", {}).get("decision") == "infeasible_or_blocked"))
        results.append(("versions_v1_out_of_domain", len(v_map.get("v1_blocked", {}).get("parameter_check", {}).get("out_of_domain", [])) >= 1))
        results.append(("versions_v3_recommended", r.get("recommended_version") == "v3_ready"))
        results.append(("versions_v3_arithmetic", v_map.get("v3_ready", {}).get("time_assessment", {}).get("effective_total_hours") == 144.0 and v_map.get("v3_ready", {}).get("cost_assessment", {}).get("known_resource_cost") == 1200.0))

        # 7. internal time contradiction + unreadable image boundary
        d = t / "edge"; o = t / "edge-out"
        case_file(
            d,
            {"case_id": "edge"},
            plan="Step 1 takes 3 days. Step 2 takes 2 days. Total time: 2 days.",
        )
        (d / "materials" / "diagram.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        rc = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("edge_exit", rc == 0))
        results.append(("edge_time_contradiction", len(r.get("time_assessment", {}).get("internal_contradictions", [])) >= 1))
        results.append(("edge_unreadable_image_flagged", any(u.get("source_id", "").endswith("diagram.png") for u in r.get("unreadable_materials", []))))
        results.append(("edge_partial_status", r.get("status") == "partial"))

        # 8. output is UTF-8 without BOM and JSON is valid
        raw = (o / "result.json").read_bytes()
        results.append(("utf8_no_bom", not raw.startswith(b"\xef\xbb\xbf") and bool(json.loads(raw.decode("utf-8")))))

    for name, ok in results:
        print(("PASS  " if ok else "FAIL  ") + name)
    n = sum(1 for _, ok in results if ok)
    print(f"SUMMARY: {n}/{len(results)} checks passed")
    return 0 if n == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
