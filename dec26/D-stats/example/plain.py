"""Simple row means on the example only. No reconciliation by specimen."""
import csv
from pathlib import Path
from statistics import mean

with Path(__file__).with_name("film.csv").open(encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))
means = {}
for device in ["ref", "scan"]:
    x = [float(r["film_um"]) for r in rows if r["gauge"] == device and r["film_um"] != "ND"]
    means[device] = mean(x)
    print(device, "rows", len(x), "mean", means[device])
print("scan - ref (um), row means", means["scan"] - means["ref"])
