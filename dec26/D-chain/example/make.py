"""Create fictional meter readings and a deliberately misleading archive."""
import csv
import json
import sqlite3
import sys
from pathlib import Path


def create(root):
    root.mkdir(parents=True, exist_ok=False)
    case = {
        "case_id": "meter-shift",
        "questions": [
            {"id": "weight", "text": "What is the contrast and how sensitive is it to one meter?"},
            {"id": "cause", "text": "Can this shift alone identify a causal mode effect?"}
        ],
        "output_contract": {"result_json_fields": [
            "case_id", "status", "summary", "effects", "figures", "quality",
            "sources", "uncertainty", "changes", "evidence", "answers", "influence"],
            "required_files": ["report.md","clean.csv","units.csv","influence.csv","figure-01.png"]},
    }
    (root/"case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
    (root/"task.md").write_text(
        "Compare mean power by operating mode (B minus A) across meters in this shift. "
        "Use samples and registry in telemetry.db. Verify the export readings.csv. "
        "Each meter has equal weight. Report the observed contrast and its leave-one-meter-out range. "
        "Retain the invalid readings in the audit and show a figure.\n", encoding="utf-8")
    (root/"dictionary.md").write_text(
        "meter and asset are matching text IDs. tick is the sequence within meter. "
        "Only an identical retransmission of the same meter and tick may be collapsed. "
        "p_mW is power in mW, NA means missing. Valid interval [0, 20000] mW. "
        "Report watts. registry.mode is A or B. The archive is an earlier shift.\n",
        encoding="utf-8")
    readings = []
    for j, watts in enumerate([2, 4, 6, 12, 7, 8, 9, 10], 1):
        for tick in range(1, 11 if j == 4 else 2):
            readings.append((f"{j:03}", tick, str(watts*1000)))
    readings += [readings[0], ("005", 2, "NA"), ("007", 2, "24000")]
    with sqlite3.connect(root/"telemetry.db") as db:
        db.execute("CREATE TABLE archive(meter TEXT, tick INTEGER, p_mW TEXT)")
        db.executemany("INSERT INTO archive VALUES(?,?,?)", readings[:2])
        db.execute("CREATE TABLE samples(meter TEXT, tick INTEGER, p_mW TEXT)")
        db.executemany("INSERT INTO samples VALUES(?,?,?)", readings)
        db.execute("CREATE TABLE registry(asset TEXT, mode TEXT)")
        db.executemany("INSERT INTO registry VALUES(?,?)",
                       [(f"{i:03}", "A" if i < 5 else "B") for i in range(1,9)])
    db.close()
    with (root/"readings.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f, lineterminator="\n")
        wr.writerow(["id", "time_index", "value"])
        wr.writerows(reversed(readings))


if __name__ == "__main__":
    create(Path(sys.argv[1]))
