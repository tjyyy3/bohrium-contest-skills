"""Synthetic example B. Each reading has one vote."""
import csv
import json
import sys

with open(sys.argv[1], encoding="utf-8", newline="") as stream:
    rows = list(csv.DictReader(stream))
total = sum(abs(float(r["reported_mV"]) - float(r["reference_mV"])) for r in rows)
print(json.dumps({"metric": "MAE", "summary": {"loss": total / len(rows)}, "observations": len(rows),
                  "devices": len({r["device"] for r in rows}), "unit": "mV"},
                 allow_nan=False))
