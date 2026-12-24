"""Synthetic smoke tests for the literature cleaning skill."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "scripts" / "run_cleaning.py"
EXAMPLE = ROOT / "examples" / "example_input"


def run(inp, out):
    return subprocess.run([sys.executable, "-B", str(RUN), "--input", str(inp), "--output", str(out)], capture_output=True, text=True, encoding="utf-8", timeout=180)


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
        # empty input
        d = t / "empty"; d.mkdir(); o2 = t / "empty-out"
        cp = run(d, o2); r2 = json.loads((o2 / "result.json").read_text(encoding="utf-8"))
        out.append(("empty_exit", cp.returncode == 0))
        out.append(("empty_honest", r2.get("status") in ("failed", "input_error", "partial")))
        out.append(("empty_no_rows", not r2.get("cleaned_data") or all((x.get("n_rows") == 0) if isinstance(x, dict) else True for x in (r2.get("cleaned_data") or [])) if isinstance(r2.get("cleaned_data"), list) else True))
        # malformed JSON case
        d = t / "bad"; d.mkdir(); (d / "case.json").write_text("{bad", encoding="utf-8"); o3 = t / "bad-out"
        cp = run(d, o3); r3 = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        out.append(("bad_exit", cp.returncode == 0))
        out.append(("bad_no_fabrication", r3.get("status") in ("failed", "input_error", "unable_to_determine")))
    for name, ok in out:
        print(("PASS  " if ok else "FAIL  ") + name)
    n = sum(1 for _, ok in out if ok)
    print(f"SUMMARY: {n}/{len(out)} checks passed")
    return 0 if n == len(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
