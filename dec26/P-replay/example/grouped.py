"""Synthetic example A. Each device has one vote."""
import csv
import json
import statistics
import sys

groups = {}
with open(sys.argv[1], encoding="utf-8", newline="") as stream:
    for row in csv.DictReader(stream):
        error = abs(float(row["reported_mV"]) - float(row["reference_mV"]))
        groups.setdefault(row["device"], []).append(error)
print(json.dumps({"metric": "MAE", "mae": statistics.mean(statistics.mean(v) for v in groups.values()),
                  "n": sum(map(len, groups.values())), "devices": len(groups), "unit": "mV"},
                 allow_nan=False))
