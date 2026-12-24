"""Local smoke tests for the feasibility skill (synthetic fixtures only)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "scripts" / "run_feasibility.py"
FULL_PLAN = """# Plan\nHypothesis: treatment increases yield. Variables: treatment, primary endpoint.\nControl group: vehicle control and untreated control. The untreated control runs in the same batch.\nEquipment: 恒温培养箱. Materials: 胎牛血清.\nTotal time: 3 days and 4 hours.\nTemperature is 37 ± 0.5 °C; concentration 10 mM.\nRisk: contamination; fallback protocol if failure occurs.\nEthics and safety: IRB approval covers this protocol. Biosafety approval status is pending.\n"""


def run(input_dir, output_dir):
    return subprocess.run([sys.executable, "-B", str(RUNNER), "--input", str(input_dir), "--output", str(output_dir)], capture_output=True, text=True, encoding="utf-8", timeout=120)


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
        # 1. complete synthetic plan
        d = t / "full"; o = t / "full-out"
        case_file(d, {"case_id": "full", "output_contract": {"result_json_fields": ["summary", "findings", "decision", "evidence"]}, "available_resources": ["恒温培养箱", "胎牛血清"]}, plan=FULL_PLAN)
        cp = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("full_exit", cp.returncode == 0))
        results.append(("full_fields", all(k in r for k in ("summary", "findings", "decision", "evidence", "case_id", "validation"))))
        results.append(("full_all_categories", len(r.get("findings", [])) == 7))
        results.append(("full_status_success", r.get("status") == "success"))
        # 2. missing categories must be partial and list gaps
        d = t / "missing"; o = t / "missing-out"
        case_file(d, {"case_id": "missing"}, plan="Hypothesis: X. Control: vehicle. Temperature 37 ± 1 °C.")
        cp = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("missing_exit", cp.returncode == 0))
        results.append(("missing_partial", r.get("status") in ("partial", "unable_to_determine")))
        results.append(("missing_gap_listed", len(r.get("missing_information", [])) >= 1))
        # 3. TBD-only is not covered
        d = t / "tbd"; o = t / "tbd-out"
        case_file(d, {"case_id": "tbd"}, plan="Risk: TBD. Ethics approval: not specified. Hypotheses and variables are pending.")
        cp = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("tbd_not_success", r.get("status") != "success"))
        # 4. malformed JSON must not crash or fabricate a success
        d = t / "bad"; o = t / "bad-out"
        case_file(d, "{not valid json")
        cp = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("bad_exit", cp.returncode == 0))
        results.append(("bad_status", r.get("status") == "input_error"))
        results.append(("bad_no_fake_findings", r.get("findings") == []))
        # 5. empty input
        d = t / "empty"; o = t / "empty-out"; d.mkdir()
        cp = run(d, o); r = json.loads((o / "result.json").read_text(encoding="utf-8"))
        results.append(("empty_exit", cp.returncode == 0))
        results.append(("empty_status", r.get("status") == "input_error"))
        # 6. output is UTF-8 without BOM and JSON is valid
        raw = (o / "result.json").read_bytes()
        results.append(("utf8_no_bom", not raw.startswith(b"\xef\xbb\xbf") and bool(json.loads(raw.decode("utf-8")))))
    for name, ok in results:
        print(("PASS  " if ok else "FAIL  ") + name)
    n = sum(1 for _, ok in results if ok)
    print(f"SUMMARY: {n}/{len(results)} checks passed")
    return 0 if n == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
