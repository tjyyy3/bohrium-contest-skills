"""Freeze a research protocol or audit a completed local evidence review."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

import records


def path(root, filename):
    item = root / filename
    if item.is_symlink() or (item.exists() and not item.is_file()):
        raise ValueError(f"expected a regular file: {filename}")
    return item


def read_protocol(root):
    data = path(root, "protocol.json").read_bytes()
    plan = json.loads(data.decode("utf-8-sig"), object_pairs_hook=records.unique, parse_constant=records.invalid)
    if not isinstance(plan, dict):
        raise ValueError("protocol must be an object")
    for field in ("claim", "scope", "stop"):
        if not isinstance(plan.get(field), str) or not plan[field].strip():
            raise ValueError(f"provide {field} as text")
    for field in ("axes", "queries", "include", "exclude"):
        values = plan.get(field)
        if not isinstance(values, list) or not values or any(not isinstance(x, str) or not x.strip() for x in values):
            raise ValueError(f"{field} must contain one or more strings")
        if len(set(x.strip().casefold() for x in values)) != len(values):
            raise ValueError(f"duplicate values in {field}")
    resources = plan.get("resources", [])
    if not isinstance(resources, list) or any(not isinstance(x, dict) for x in resources):
        raise ValueError("resources must be a list of objects")
    return {"sha256": sha256(data).hexdigest(), "bytes": len(data), "protocol": plan}


def freeze(root):
    """Identify the protocol, preserving its content. The clock is not a proof of chronology."""
    lock = read_protocol(root)
    lock["utc"] = datetime.now(timezone.utc).isoformat()
    body = json.dumps(lock, ensure_ascii=False, allow_nan=False, indent=2)
    with path(root, "protocol.lock.json").open("x", encoding="utf8", newline="\n") as fh:
        fh.write(body + "\n")
    return {key: value for key, value in lock.items() if key != "protocol"}


def audit(root):
    from judge import evaluate

    expected = read_protocol(root)
    lock = records.load(path(root, "protocol.lock.json"))
    if not isinstance(lock, dict) or any(lock.get(k) != val for k, val in expected.items()):
        raise ValueError("protocol changed. Preserve this review, document the change and start a new directory.")
    rows = records.records(records.load(path(root, "records.json")))
    review = records.load(path(root, "review.json"))
    if not rows or not isinstance(review, dict):
        raise ValueError("audit requires records and a review object")
    report = evaluate(expected["protocol"], rows, review)
    return {"protocol_sha256": expected["sha256"], "evaluation": report}


def main(args):
    if len(args) != 2 or args[0] not in ("freeze", "audit"):
        raise ValueError("usage: python prior.py freeze|audit WORK")
    root = Path(args[1]).absolute()
    if not root.is_dir() or any(x.is_symlink() for x in (root, *root.parents)):
        raise ValueError("WORK must be an existing local directory without links")
    result = freeze(root) if args[0] == "freeze" else audit(root)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        sys.exit(f"prior.py: {exc}")
