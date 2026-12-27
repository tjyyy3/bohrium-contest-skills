"""Build an editable UTF-8 evidence matrix from a newly verified local review."""
import csv
from collections import defaultdict
from pathlib import Path
import json
import sys

import prior
import records


def cell(x):
    if x is None:
        return ""
    s = str(x)
    if s.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + s
    return s


def rows(report, raw):
    refs = {x["id"]: x for x in report["evidence"]}
    readings = defaultdict(list)
    for r in report["readings"]:
        readings[r["record"]].append(r)
    data = {r["id"]: r for r in raw}
    for step in report["screening"]:
        key = step["id"]
        source = data[key]
        head = [json.dumps(key, ensure_ascii=False), source["source"], source["locator"], source.get("study"),
                step["status"], step["reason"], json.dumps(step["of"], ensure_ascii=False) if "of" in step else None]
        if not readings[key]:
            yield head + [None] * 7
        for r in readings[key]:
            for qid in r["refs"] or [None]:
                q = refs.get(qid, {})
                if qid:
                    if q["record"] != key or source["text"][q["start"]:q["end"]] != q["quote"]:
                        raise ValueError("quoted evidence changed")
                yield head + [r["axis"], {"=": "equivalent", "-": "different", "?": "unknown"}[r["value"]],
                              r["why"], qid, q.get("start"), q.get("end"), q.get("quote")]


def export(root, dest):
    if not root.is_dir() or any(p.is_symlink() for p in (root, *root.parents, dest, *dest.parents)):
        raise ValueError("expected real local paths")
    audit = prior.audit(root)
    source = records.records(records.load(prior.path(root, "records.json")))
    header = "record_json source locator study screening reason duplicate_of_json axis relation interpretation quote_id start end quote".split()
    matrix = [[cell(x) for x in row] for row in rows(audit["evaluation"], source)]
    if not matrix or any(len(line) != len(header) for line in matrix):
        raise ValueError("empty or malformed evidence table")
    with dest.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, dialect="excel-tab")
        writer.writerow(header)
        writer.writerows(matrix)
    with dest.open("r", encoding="utf-8", newline="") as stream:
        csv.field_size_limit(16 * 1024 * 1024)
        if list(csv.reader(stream, dialect="excel-tab")) != [header, *matrix]:
            raise ValueError("read-back failed")
    print(json.dumps({"rows": len(matrix), "records": len(source), "protocol_sha256": audit["protocol_sha256"]}))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python matrix.py WORK NEW.tsv")
    try:
        export(Path(sys.argv[1]).absolute(), Path(sys.argv[2]).absolute())
    except (ValueError, OSError, KeyError, TypeError, csv.Error) as exc:
        sys.exit(f"matrix.py: {exc}")
