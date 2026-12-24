"""Synthetic smoke and regression tests for the literature cleaning skill."""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
RUN = SCRIPTS / "run_cleaning.py"
EXAMPLE = ROOT / "examples" / "example_input"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import run_cleaning as rc  # noqa: E402
import sci_core as sc  # noqa: E402


def run(inp, out):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(RUN), "--input", str(inp), "--output", str(out)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )


def main():
    out = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        o = t / "out"
        cp = run(EXAMPLE, o)
        out.append(("example_exit", cp.returncode == 0))
        rp = o / "result.json"
        out.append(("result_exists", rp.exists()))
        r = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
        out.append(("case_id", r.get("case_id") == "example-cleaning"))
        out.append(("contract_fields", all(k in r for k in ("cleaned_data", "missing_values", "outliers", "duplicates", "unit_conversion", "data_quality_report", "cleaning_log", "rules", "validation", "limitations", "error_handling", "sources", "files"))))
        out.append(("audit_files", (o / "tables").exists()))
        raw = rp.read_bytes() if rp.exists() else b""
        out.append(("utf8_no_bom", bool(raw) and not raw.startswith(b"\xef\xbb\xbf")))
        tables = ((r.get("cleaned_data") or {}).get("tables") or []) if isinstance(r.get("cleaned_data"), dict) else []
        out.append(("cleaned_rows_not_increased", bool(tables) and all(
            isinstance(x, dict) and isinstance(x.get("n_rows_in"), int) and isinstance(x.get("n_rows_out"), int)
            and 0 <= x["n_rows_out"] <= x["n_rows_in"] for x in tables)))
        val = r.get("validation") or {}
        checks = val.get("checks") or []
        out.append(("validation_counts_match", val.get("passed") is True and val.get("n_pass") == len(checks) and val.get("n_fail") == 0))
        mad_rows = (((r.get("outliers") or {}).get("measurements.csv") or {}).get("columns") or {}).get("temp_F", {}).get("rows", [])
        out.append(("outlier_rows_populated", mad_rows == [8]))
        with open(o / "tables" / "audit_00_measurements.csv", encoding="utf-8") as fh:
            arows = list(csv.DictReader(fh))
        out.append(("audit_has_rule_id", bool(arows) and all(row.get("rule_id") for row in arows)))

        # Adversarial scientific fixture: K->°F, kg/ha->g/m2, °C->°F interval, unknown_unit, out_of_range, auto-key conflict
        adv = t / "adv"
        adv.mkdir()
        (adv / "case.json").write_text(json.dumps({
            "case_id": "adv-cleaning",
            "output_contract": {"result_json_fields": ["cleaned_data", "missing_values", "outliers", "duplicates", "unit_conversion", "validation"]},
        }), encoding="utf-8")
        (adv / "data_dictionary.json").write_text(json.dumps({
            "fields": [
                {"name": "sample_id", "type": "string"},
                {"name": "condition", "type": "categorical"},
                {"name": "temp_F", "type": "numeric", "target_unit": "°F", "min": -100, "max": 300},
                {"name": "yield", "type": "numeric", "target_unit": "g/m2", "min": 0, "max": 500},
            ]
        }), encoding="utf-8")
        (adv / "extract.csv").write_text(
            "sample_id,condition,temp_F,yield\n"
            "S1,ctrl,273.15 K,10 kg/ha\n"
            "S2,ctrl,20-25 °C,0\n"
            "S3,heat,999 °F,12 foo_unit\n"
            "S4,ctrl,70 °F,未检测\n"
            "S4,heat,72 °F,25 g/m2\n"
            "S5,ctrl,70 °F,<LOD\n"
            "S5,ctrl,75 °F,15 g/m2\n",
            encoding="utf-8",
        )
        o_adv = t / "adv-out"
        rc_adv = rc.main(["--input", str(adv), "--output", str(o_adv)])
        r_adv = json.loads((o_adv / "result.json").read_text(encoding="utf-8"))
        out.append(("adv_exit", rc_adv == 0 and r_adv.get("status") == "ok"))
        rt_adv = ((r_adv.get("unit_conversion") or {}).get("roundtrip") or [{}])[0]
        out.append(("adv_kelvin_and_interval_roundtrip", rt_adv.get("passed") is True and rt_adv.get("n_checked", 0) == 3))
        with open(o_adv / "tables" / "field_issues.csv", encoding="utf-8") as fh:
            cats = {row["category"] for row in csv.DictReader(fh)}
        out.append(("adv_issue_categories", {"unknown_unit", "out_of_range", "missing", "unresolved_conflict"}.issubset(cats)))
        # S4 ctrl vs S4 heat kept (different context); S5 ctrl conflict kept (auto-key conflict rejected)
        with open(o_adv / "tables" / "cleaned_00_extract.csv", encoding="utf-8") as fh:
            adv_cleaned = list(csv.DictReader(fh))
        out.append(("adv_context_and_conflict_not_merged", len(adv_cleaned) == 7 and adv_cleaned[1]["yield"] == "0.0"))

        # Negative test: verify_audit_references_raw must reject tampered audit rows
        raw_df = sc.read_csv_table(EXAMPLE / "measurements.csv")
        res_clean = sc.clean_table(raw_df, source="measurements.csv")
        tampered = dict(res_clean)
        tampered["audit"] = [dict(res_clean["audit"][0], original="FABRICATED")]
        ok_tamper, _ = rc.verify_audit_references_raw(
            [{"label": "measurements.csv", "source_rel": "measurements.csv", "raw_df": raw_df,
              "res": tampered, "audit_path": o / "tables" / "audit_00_measurements.csv"}],
            o,
            json.loads((o / "snapshot_manifest.json").read_text(encoding="utf-8"))["files"],
        )
        out.append(("audit_check_detects_tamper", ok_tamper is False))

        # empty input
        d = t / "empty"; d.mkdir(); o2 = t / "empty-out"
        rc_empty = rc.main(["--input", str(d), "--output", str(o2)])
        r2 = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        out.append(("empty_exit", rc_empty == 0))
        out.append(("empty_honest", r2.get("status") in ("failed", "input_error", "partial")))
        out.append(("empty_no_rows", not r2.get("cleaned_data") or all((x.get("n_rows") == 0) if isinstance(x, dict) else True for x in (r2.get("cleaned_data") or [])) if isinstance(r2.get("cleaned_data"), list) else True))
        # malformed JSON case
        d = t / "bad"; d.mkdir(); (d / "case.json").write_text("{bad", encoding="utf-8"); o3 = t / "bad-out"
        rc_bad = rc.main(["--input", str(d), "--output", str(o3)])
        r3 = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        out.append(("bad_exit", rc_bad == 0))
        out.append(("bad_no_fabrication", r3.get("status") in ("failed", "input_error", "unable_to_determine")))
    for name, ok in out:
        print(("PASS  " if ok else "FAIL  ") + name)
    n = sum(1 for _, ok in out if ok)
    print(f"SUMMARY: {n}/{len(out)} checks passed")
    return 0 if n == len(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
