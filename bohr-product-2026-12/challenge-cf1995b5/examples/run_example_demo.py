"""Illustrative demonstration script for challenge-cf1995b5 Skill tooling.

NOTE: Outputs produced by this script are ILLUSTRATIVE EXAMPLES on synthetic cases,
NOT official formal evaluation case results.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.cli import build_result_from_spec


def main() -> int:
    examples_dir = _ROOT / "examples"
    for fname, out_name in (
        ("electrocatalysis_oer_case.json", "expected_illustrative_output.json"),
        ("qpcr_expression_case.json", None),
    ):
        spec = json.loads((examples_dir / fname).read_text(encoding="utf-8"))
        res = build_result_from_spec(spec)
        res["illustrative_example_notice"] = (
            "ILLUSTRATIVE EXAMPLE OUTPUT ONLY — generated from synthetic demo spec, NOT an official formal test case."
        )
        print(f"=== {fname} (case_id={res['case_id']}, status={res['status']}, selected={res['experimental_plan']['selected_version_id']}) ===")
        for c in res["candidate_plans"]:
            print(
                f"  - {c['version_id']}: feasible={c['feasible']} | "
                f"cond={c['n_conditions']} rep={c['n_replicates']} runs={c['budget_summary']['total_runs']} | "
                f"cost=${c['budget_summary']['total_estimated_cost']:.2f} | "
                f"crit_path={c['schedule_summary']['critical_path_hours']:.2f}h | "
                f"power={c['statistical_design']['achieved_power']:.3f}"
            )
        if out_name:
            (examples_dir / out_name).write_text(
                json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"  Saved illustrative output -> examples/{out_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
