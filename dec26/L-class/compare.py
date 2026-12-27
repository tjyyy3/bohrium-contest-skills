"""Audit the small, fictional demo corpus. Pair counts are not a model evaluation."""
import json
import sys
from itertools import combinations
from pathlib import Path

from catalog import norm
from shelf import base_dir, load, read_file, safe_path, sha, unique


def compare(folder):
    root = base_dir(folder / "source")
    work = base_dir(folder / "work")
    plan = load(safe_path(work, "plan.json"))
    docs = unique(plan["documents"], "plan")
    files = unique(load(safe_path(work, "scan.json"))["files"], "scan")
    if set(docs) != set(files):
        raise ValueError("scan and plan IDs differ")
    texts = {}
    titles = {}
    for key, doc in docs.items():
        source = files[key]
        if doc["access"] == "deny" or source["status"] not in ("ok", "partial"):
            continue
        title = doc["metadata"]["title"]
        if title["state"] != "verified":
            continue
        if len(texts) >= 64:
            raise ValueError("comparison limited to 64 small demonstration documents")
        data = read_file(safe_path(root, source["path"]))
        if sha(data) != source["sha256"] or source["sha256"] != doc["sha256"]:
            raise ValueError("source changed")
        texts[key] = data
        titles[key] = norm(title["value"])

    pairs = set(combinations(sorted(texts), 2))
    truth = {p for p in pairs if texts[p[0]] == texts[p[1]]}
    by_title = {p for p in pairs if titles[p[0]] == titles[p[1]]}
    by_hash = set()
    for group in plan["groups"]:
        if group["type"] == "same_sha256":
            by_hash.update(combinations(sorted(set(group["members"]) & texts.keys()), 2))

    def audit(predicted):
        return {"correct_pairs": len(predicted & truth),
                "false_merges": sorted(predicted - truth), "missed": sorted(truth - predicted)}

    return {"eligible": sorted(texts), "pairs_tested": len(pairs), "byte_equal": sorted(truth),
            "same_title": audit(by_title), "same_sha256": audit(by_hash),
            "flagged_groups": {g["id"]: g["flags"] for g in plan["groups"] if g["flags"]},
            "queries": {q["id"]: q["status"] for q in plan["queries"]}}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python compare.py DEMO_DIR")
    print(json.dumps(compare(Path(sys.argv[1])), ensure_ascii=False, indent=2))
