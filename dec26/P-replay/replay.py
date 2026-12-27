"""Freeze source-linked checks, capture one reviewed Python method, compare scalars."""
import argparse
import datetime
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from residuals import number, show, valid_unit


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def invalid(value):
    raise ValueError(f"non-finite JSON number: {value}")


def load(path):
    with Path(path).open(encoding="utf-8-sig") as f:
        return json.load(f, parse_float=Decimal, parse_constant=invalid, object_pairs_hook=unique)


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False, default=str)


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(dump(data) + "\n")


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(262144), b""):
            h.update(block)
    return h.hexdigest()


def local(root, relative):
    require(isinstance(relative, str) and relative and not Path(relative).anchor, "need relative path")
    p = root
    for part in Path(relative).parts:
        require(part != "..", "path traversal")
        p = p / part
        require(not p.is_symlink(), "unexpected symlink")
    require(p.resolve().is_relative_to(root.resolve()) and p.is_file(), f"missing file: {relative}")
    return p


def pointer(doc, key):
    require(isinstance(key, str) and key.startswith("/"), "use a JSON pointer beginning with /")
    for token in key[1:].split("/"):
        require(not re.search(r"~(?![01])", token), "bad pointer escape")
        t = token.replace("~1", "/").replace("~0", "~")
        if isinstance(doc, list):
            require(re.fullmatch("0|[1-9][0-9]*", t) and int(t) < len(doc), f"bad index: {key}")
            doc = doc[int(t)]
        else:
            require(isinstance(doc, dict) and t in doc, f"missing field: {key}")
            doc = doc[t]
    return doc


def env_info():
    packages = {}
    for name in ("numpy", "scipy", "pandas", "scikit-learn", "torch"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return {"python": platform.python_version(), "implementation": platform.python_implementation(),
            "os": sys.platform, "release": platform.release(), "machine": platform.machine() or "unreported", "logical_cpus": os.cpu_count(),
            "visible_distribution_metadata": packages}


def case_at(root):
    data = load(local(root, "case.json"))
    require(isinstance(data, dict) and type(data.get("case_id")) in (str, int)
            and str(data["case_id"]).strip(), "missing or ambiguous case_id")
    return data


def resolve(root, plan, used):
    require(isinstance(plan, dict) and set(plan) <= {"runs", "metrics", "files", "match", "basis"},
            "unknown plan option")
    runs, metrics = plan["runs"], plan["metrics"]
    require(isinstance(runs, dict) and runs and isinstance(metrics, dict), "need methods and a metrics object")
    require(isinstance(plan["basis"], str) and plan["basis"].strip(), "missing method and tolerance sources")
    require(isinstance(plan.get("files", []), list), "files must be a list")
    used.update(plan.get("files", []))
    require(len({k.lower() for k in runs}) == len(runs), "case collision in run IDs")
    for label, script in runs.items():
        require(re.fullmatch(r"[A-Za-z0-9_-]+", label) and isinstance(script, str)
                and script.endswith(".py"), "bad run label or script")
        used.add(script)
    cache = {}

    def fetch(x):
        if isinstance(x, str) and "#/" in x:
            name, key = x.split("#", 1)
            used.add(name)
            if name not in cache:
                cache[name] = load(local(root, name))
            x = pointer(cache[name], key)
        require(type(x) in (int, Decimal, str) and str(x).strip(), "missing or nonscalar source")
        return x

    def paths(mapping, labels):
        if isinstance(mapping, str):
            mapping = dict.fromkeys(labels, mapping)
        require(isinstance(mapping, dict) and set(labels) <= set(mapping) <= set(runs) and
                all(isinstance(x, str) and x.startswith("/") for x in mapping.values()),
                "provide a JSON pointer for every applicable run")
        return {key: mapping[key] for key in labels}

    def context(items, unit, unit_source, labels):
        require(isinstance(items, dict), "match must be a map")
        fields = {label: {} for label in labels}
        for key, source in items.items():
            if isinstance(source, dict):
                require(set(source) == {"ref", "read"}, "use ref and read for per-run context")
                locations, value = paths(source["read"], labels), fetch(source["ref"])
            else:
                locations, value = paths(key, labels), fetch(source)
            for label, location in locations.items():
                require(location not in fields[label], "repeated context field")
                fields[label][location] = ({"text": value} if isinstance(value, str)
                                           else {"number": str(value)})
        unit_at = paths(unit_source, labels)
        for label, field in unit_at.items():
            require(fields[label].get(field, {"text": unit}) == {"text": unit}, "conflicting unit gates")
            fields[label][field] = {"text": unit}
        return fields

    checks = {}
    for name, m in metrics.items():
        allowed = {"ref", "unit", "unit_read", "read", "abs", "rel", "control", "match", "only"}
        require(name.strip() and isinstance(m, dict) and set(m) <= allowed, f"unknown option for {name}")
        u = fetch(m["unit"])
        require(valid_unit(u), "supply a verified unit or 1 for dimensionless quantities")
        limits = {k: fetch(m[k]) for k in ("abs", "rel") if k in m}
        require(limits and all(number(x) >= 0 for x in limits.values()), "missing or negative tolerance")
        target = fetch(m["ref"])
        number(target)
        common, extra = plan.get("match", {}), m.get("match", {})
        require(isinstance(common, dict) and isinstance(extra, dict) and common.keys().isdisjoint(extra),
                "use distinct common and metric context fields")
        labels = m.get("only", list(runs))
        require(isinstance(labels, list) and labels and set(labels) <= set(runs) and
                len(labels) == len(set(labels)), "only must list known, distinct methods")
        gates = context({**common, **extra}, u, m.get("unit_read", "/unit"), labels)
        read = paths(m["read"], labels)
        control = m.get("control", [])
        require(isinstance(control, list) and set(control) < set(labels), "need a primary method")
        links = {k: m[k] for k in ("ref", "unit", "abs", "rel")
                 if isinstance(m.get(k), str) and "#/" in m[k]}
        checks[name] = {"ref": str(target), "unit": u, "read": read, "match": gates, "control": control,
                        "source_pointers": links, **{k: str(v) for k, v in limits.items()}}
    return checks


def tool_versions():
    base = Path(__file__).resolve().parent
    return {f: digest(base / f) for f in ("replay.py", "residuals.py")}


def freeze(root, plan_file, work):
    root = root.resolve()
    require(not work.resolve().is_relative_to(root), "choose a fresh directory outside the input")
    case, plan = case_at(root), load(plan_file)
    used = {"case.json", "task.md"}
    checks = resolve(root, plan, used)
    hashes = {k: digest(local(root, k)) for k in sorted(used)}
    lock = {"case_id": case["case_id"], "input": str(root), "created": stamp(),
            "files_sha256": hashes, "plan_sha256": digest(plan_file), "tools_sha256": tool_versions(),
            "basis": plan["basis"], "runs": plan["runs"], "checks": checks}
    work.mkdir(parents=True)
    (work / "plan.json").write_bytes(plan_file.read_bytes())
    save(work / "lock.json", lock)
    print(dump({"case_id": lock["case_id"], "checks": checks, "files": list(hashes)}))


def verified(work):
    lock = load(work / "lock.json")
    root = Path(lock["input"])
    require(lock.get("tools_sha256") == tool_versions(), "tool version differs from frozen plan")
    require(lock["plan_sha256"] == digest(work / "plan.json"), "plan changed")
    for k, v in lock["files_sha256"].items():
        require(digest(local(root, k)) == v, f"changed input: {k}")
    return lock, root


def capture(work, label, script, args, seconds, result, raw=False):
    lock, root = verified(work)
    require(lock["runs"].get(label) == script, "reviewed filename must match frozen method")
    require(0 < seconds <= 600, "choose a timeout in 1..600")
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(local(root, script))]
    for token in args:
        if token.startswith("@"):
            require(token[1:] in lock["files_sha256"], "unlocked argument")
            token = str(local(root, token[1:]))
        command.append(token)
    folder = work / label
    folder.mkdir()
    limits = {v: "1" for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                               "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS")}
    env = {**os.environ, **limits, **{k: str(folder.resolve()) for k in ("TMPDIR", "TEMP", "TMP")}}
    rec = {"started": stamp(), "command": command, "cwd": str(folder.resolve()), "seconds": seconds,
           "lock_sha256": digest(work / "lock.json"), "threads": limits, "environment": env_info(),
           "result": result, "raw": raw}
    save(folder / "request.json", rec)
    start = time.monotonic()
    with (folder / "stdout.txt").open("xb") as out, (folder / "stderr.txt").open("xb") as err:
        try:
            p = subprocess.run(command, cwd=folder, env=env, timeout=seconds, stdout=out, stderr=err,
                               stdin=subprocess.DEVNULL, check=False)
            rec.update(exit_code=p.returncode, state="exited" if p.returncode == 0 else "failed")
        except subprocess.TimeoutExpired:
            rec.update(state="timeout")
        except OSError as error:
            rec.update(state="launch_error", error=str(error))
    rec["elapsed_s"] = time.monotonic() - start
    rec["ended"] = stamp()
    if rec["state"] == "exited":
        try:
            verified(work)
            output = local(folder, result)
            rec["output_sha256"] = digest(output)
            require(output.stat().st_size, "empty output")
            if raw:
                rec["state"] = "raw"
            else:
                load(output)
                rec["state"] = "parsed"
        except (OSError, ValueError) as error:
            rec.update(state="invalid_output_or_input_changed", error=str(error))
    save(folder / "run.json", rec)
    print(label, rec["state"], rec.get("error", ""), rec["elapsed_s"])
    return 0 if rec["state"] in {"parsed", "raw"} else 1


def compare(obs, expected, label):
    for field, value in expected["match"][label].items():
        actual = pointer(obs, field)
        if "number" in value:
            same = type(actual) in (int, Decimal) and number(actual) == number(value["number"])
        else:
            same = actual == value["text"]
        require(same, f"context differs: {field} = {actual!r}, need {value!r}")
    raw = pointer(obs, expected["read"][label])
    require(type(raw) in (int, Decimal), "expected a finite JSON number")
    value, ref = number(raw), number(expected["ref"])
    delta = value - ref
    error = abs(delta)
    caps = []
    if "abs" in expected:
        caps.append(number(expected["abs"]))
    if "rel" in expected and ref:
        caps.append(number(expected["rel"]) * abs(ref))
    relative = show(error / abs(ref)) if ref else "undefined for zero target"
    row = {"observed": str(raw), "signed_delta": show(delta), "abs_error": show(error),
           "relative_error": relative}
    if not caps:
        return dict(row, decision="unresolved", reason=relative)
    within = error <= max(caps)
    return dict(row, bound=show(max(caps)), within=within,
                decision="control_only" if label in expected["control"] else
                "within" if within else "outside")


def report(work, save_to=None):
    lock, root = verified(work)
    rows, changes = [], [{"event": "freeze", "utc": lock["created"]}]
    for label in lock["runs"]:
        folder = work / label
        receipt = folder / "run.json"
        try:
            require(receipt.is_file(), "no run receipt")
            rec = load(receipt)
            require(rec["lock_sha256"] == digest(work / "lock.json"), "receipt refers to another lock")
            changes.append({"method": label, "event": rec["state"], "utc": rec["ended"]})
            if rec["state"] not in {"parsed", "raw"}:
                detail = rec.get("error", f"exit code {rec['exit_code']}" if "exit_code" in rec else "")
                raise ValueError(f"{rec['state']} {detail}".strip())
            output = local(folder, rec["result"])
            require(digest(output) == rec["output_sha256"], "result changed after capture")
            require(rec["state"] == "parsed", "raw output: review manually")
            obs = load(output)
            failure = ""
        except (OSError, KeyError, ValueError) as e:
            failure = str(e)
        checks = {name: m for name, m in lock["checks"].items() if label in m["read"]}
        if not checks:
            pending = {"method": label, "decision": "unresolved",
                       "reason": failure or "no numeric check declared"}
            if receipt.is_file():
                pending["receipt"] = f"{label}/run.json"
            rows.append(pending)
        for name, m in checks.items():
            row = {"method": label, "metric": name, "ref": m["ref"], "unit": m["unit"],
                   "pointer": m["read"][label], "source_pointers": m["source_pointers"],
                   "limits": {k: m[k] for k in ("abs", "rel") if k in m}}
            if receipt.is_file():
                row["receipt"] = f"{label}/run.json"
            try:
                require(not failure, failure)
                row.update(compare(obs, m, label))
            except (ValueError, KeyError) as e:
                row.update(decision="unresolved", reason=str(e))
            rows.append(row)
    pending = sum(r["decision"] == "unresolved" for r in rows)
    status = "complete" if not pending else "partial" if pending < len(rows) else "unresolved"
    data = {"case_id": lock["case_id"], "status": status, "basis": lock["basis"],
            "lock_sha256": digest(work / "lock.json"), "comparisons": rows,
            "sources": lock["files_sha256"], "changes": changes,
            "uncertainty": {"unresolved_rows": pending,
                            "scope": "Only the locked numeric checks. Controls cannot certify a method."}}
    if save_to is not None:
        save(save_to, data)
    print(dump(data))
    return 1 if pending else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("freeze")
    p.add_argument("root", type=Path)
    p.add_argument("plan", type=Path)
    p.add_argument("work", type=Path)
    p = sub.add_parser("run")
    p.add_argument("work", type=Path)
    p.add_argument("label")
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--result", default="stdout.txt")
    p.add_argument("--raw", action="store_true", help="retain non-JSON output without scoring")
    p.add_argument("--reviewed", required=True, metavar="SCRIPT")
    p.add_argument("args", nargs="*")
    p = sub.add_parser("compare")
    p.add_argument("work", type=Path)
    p.add_argument("--save", type=Path, help="write numeric report to a new file")
    argv = sys.argv[1:]
    tail = []
    if argv[:1] == ["run"] and "--" in argv:
        split = argv.index("--")
        argv, tail = argv[:split], argv[split + 1:]
    a = parser.parse_args(argv)
    try:
        if a.action == "freeze":
            freeze(a.root, a.plan, a.work)
        elif a.action == "run":
            return capture(a.work, a.label, a.reviewed, a.args + tail, a.seconds, a.result, a.raw)
        else:
            return report(a.work, a.save)
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as e:
        parser.exit(2, f"stopped: {e}\n")


if __name__ == "__main__":
    sys.exit(main())
