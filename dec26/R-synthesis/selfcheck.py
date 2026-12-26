"""Optional local self-test on fictional material. Copies are for load testing only."""
import argparse
from copy import deepcopy
import csv
from pathlib import Path
from time import perf_counter

from demo import DATA, cli
from review import save
from sources import collect, read
from synthesis import evaluate


def negative_controls():
    library = collect(DATA, read(DATA/"case.json"), read(DATA/"map.json"))
    plan = read(DATA/"plan.json")
    rows = read(DATA/"notes.json")
    checks = {}

    def probe(label, patch, record="d"):
        altered = {**rows, record:{**rows[record], **patch}}
        _, _, issues, facts = evaluate(library, plan, altered, [])
        checks[label] = any(i[0] == record for i in issues) and not any(
            f["id"] == record for f in facts)

    probe("foreign quote", {"facts": rows["a"]["facts"]})
    probe("incomplete appraisal", {"qa": {}})
    probe("unknown unit", {"study":[" ? ", "Series Fir"]})
    probe("invalid criterion", {"t":["out","missing","wrong code","Tile coating"]})
    probe("conflicting votes", {"t":{"votes":{
        "test-1":rows["d"]["t"], "test-2":["out","P","test conflict","Tile coating"]}}})
    probe("duplicate hidden as a different study", {"study":["new unit","Series Cedar"]}, "c")
    return checks


def generate(folder, n):
    case = read(DATA/"case.json")
    cards = case.pop("cards")
    case["case_id"] = "synthetic-load"
    case["notice"] = "Repeated fictional examples exercise software only."
    mapping = read(DATA/"map.json")
    mapping.pop("rows")
    mapping["table"] = "catalog.csv"
    save(folder/"case.json", case)
    save(folder/"fields.json", mapping)
    example = read(DATA/"notes.json")
    decisions = {}
    with (folder/"catalog.csv").open("w", encoding="utf8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(cards[0]))
        writer.writeheader()
        for copy in range(n):
            prefix = f"copy{copy}-"
            for raw in cards:
                row = raw.copy()
                note = deepcopy(example[row["ref"]])
                row["ref"] = prefix + row["ref"]
                row["edition"] = prefix + row["edition"]
                if row["full_text"]:
                    row["full_text"] = prefix + " " + row["full_text"]
                if "study" in note:
                    unit, quote = note["study"]
                    note["study"] = [prefix+unit, prefix+" "+quote]
                if "duplicate" in note:
                    note["duplicate"][0] = prefix + note["duplicate"][0]
                decisions[row["ref"]] = note
                writer.writerow(row)
    save(folder/"decisions.json", decisions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new folder outside the skill")
    parser.add_argument("--copies", type=int, default=2, help="copies of the nine-row fixture")
    args = parser.parse_args()
    folder, n = args.work.resolve(), args.copies
    if n < 1 or folder.exists():
        parser.error("Give a new path and a positive number of copies")
    folder.mkdir(parents=True)
    checks = negative_controls()
    generate(folder, n)
    work = folder/"run"
    start = perf_counter()
    cli("start", folder, work, "--plan", DATA/"plan.json", "--map", folder/"fields.json")
    indexed = perf_counter()
    cli("build", work, "--notes", folder/"decisions.json")
    built = perf_counter()
    path = work/"review.json"
    before = path.read_bytes()
    out = read(path)
    cli("build", work, "--notes", folder/"decisions.json")
    checks["identical rebuild"] = path.read_bytes() == before
    for key, per_copy in {"records":9, "duplicate":1, "title_out":1, "full_out":1,
                          "full_pending":1, "included":5, "usable_reports":5,
                          "linked_primary_studies":4}.items():
        checks[key] = out["flow"][key] == per_copy * n
    by_condition = out["claims"]["loss"]["strata"]
    checks["dry series"] = by_condition["dry"]["n_studies"] == 3*n
    checks["wet series"] = by_condition["wet"]["n_studies"] == n
    failed = [key for key, ok in checks.items() if not ok]
    save(folder/"selfcheck.json", dict(synthetic_copies=n, checks=checks,
         index_seconds=indexed-start, build_seconds=built-indexed, failed=failed))
    print(f"Software controls: {len(checks)-len(failed)}/{len(checks)} passed")
    if failed:
        raise SystemExit("Review failures: " + ", ".join(failed))


if __name__ == "__main__":
    main()
