"""A controlled comparison on the bundled, wholly synthetic pair of tables."""
import argparse
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from clean import run, verify


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(condition, label):
    if not condition:
        raise ValueError("demo check failed: " + label)


def compare(folder):
    base = Path(__file__).resolve().parents[1] / "example"
    folder.mkdir(parents=True, exist_ok=False)
    config = read(base / "rules.json")
    comparisons = []
    for policy in ("flag", "first", "first_equal"):
        out = folder / policy
        rules = folder / (policy + ".json")
        rules.write_text(json.dumps(dict(config, duplicates=policy), ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8", newline="\n")
        args = SimpleNamespace(base=base, rules=rules, out=out)
        summary = run(args)
        verify(args)
        with (out / "cleaned.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        by_id = {r["__source"]: r for r in rows}
        copper = [r for r in rows if r["assay"] == "Cu" and r["value"]]
        total = sum(Decimal(r["value"]) for r in copper)
        ok = sum(Decimal(r["value"]) for r in copper if r["value__qc"] == "ok")
        report = read(out / "report.json")
        cu = next(x for x in report["checksums"] if x["metric"] == "Cu")
        check(len(rows) == len(by_id) == summary["rows"]["kept"], "row partition")
        check(len(copper) == cu["kept_numeric"]["count"] and total == Decimal(cu["kept_numeric"]["sum"]),
              "independent Cu record sum")
        check(ok == Decimal(cu["kept_qc_ok"]["sum"]), "separate flag impact")
        check(all(r["unit"] == "mg/L" for r in copper), "Cu units")
        check([by_id["s1:" + str(i)]["value"] for i in (1, 2, 3, 4)] == ["0.5", "0.5", "0.5", "0"],
              "replicates, batches and zero")
        check(by_id["s1:4"]["tag"] == "0007" and by_id["s2:5"]["tag"] == "7", "identifiers")
        check(by_id["s1:8"]["value"] == "20" and by_id["s1:8"]["unit"] == "°C", "affine conversion")
        check(by_id["s1:7"]["value"] == "25" and by_id["s1:7"]["value__qc"] == "outlier:above_max",
              "retained high observation")
        check(all(not by_id[k]["value"] for k in ("s1:5", "s1:6", "s1:9", "s2:3", "s2:4", "s2:7", "s2:8")),
              "no imputation")
        check(("s2:1" in by_id) == (policy == "flag"), "unit-equivalent repeat")
        check(("s2:2" in by_id) == (policy != "first"), "same-key conflict")
        comparisons.append({"policy": policy, "rows": len(rows), "numeric_Cu": len(copper),
                            "Cu_sum_mg_L": str(total), "Cu_qc_ok_sum_mg_L": str(ok),
                            "kept_conflict_members": sum(r["tag"] == "0015" for r in rows)})
    data = {"scope": "synthetic row checksums, not population estimates", "comparison": comparisons}
    text = json.dumps(data, ensure_ascii=False, indent=2)
    (folder / "comparison.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="new folder outside the input and skill")
    try:
        compare(parser.parse_args().folder)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
