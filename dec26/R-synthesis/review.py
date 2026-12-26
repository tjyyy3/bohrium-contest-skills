"""Local, auditable evidence ledger. No network or automatic semantic decisions."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from sources import collect, digest, read, search
from synthesis import candidates, evaluate, require, summarize, validate

VERSION = "1.0.0"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(path, obj):
    blob = json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(blob, encoding="utf-8")
    tmp.replace(path)


def plan_template(case):
    return dict(version="v1", reviewer="", question=case.get("question", ""),
                scope="", basis="full", search={"title|abstract":[[""], [""]]},
                rules={"P":"", "C":"", "O":""},
                domains={"design":"", "measure":"", "report":""},
                strata={"main":""}, claims={"Q":["", "main"]})


def start(args):
    root = args.input.resolve()
    if root.is_file():
        require(root.name == "case.json", "Specify input directory or case.json")
        root = root.parent
    work = args.work
    require(not work.exists() or work.is_dir() and not any(work.iterdir()),
            "Use a new empty work directory, or lock/build the existing one")
    case = read(root/"case.json")
    require(isinstance(case, dict), "case.json needs an object")
    mapping = read(args.map) if args.map else {}
    library = collect(root, case, mapping)
    plan = read(args.plan) if args.plan else plan_template(case)
    identity = case.get("case_id", case.get("id"))
    envelope = {"case_id": identity, "case_hash": digest(case),
                "contract": {k:case[k] for k in ("output_contract", "required_fields",
                                                  "schema") if k in case},
                "mapping":mapping, "records":library}
    work.mkdir(parents=True, exist_ok=True)
    save(work/"catalog.json", envelope)
    save(work/"plan.json", plan)
    save(work/"notes.json", {k:{} for k in library})
    hints = candidates(library)
    save(work/"candidates.json", hints)
    with (work/"read.txt").open("w", encoding="utf-8") as out:
        for rid, row in library.items():
            print(f'\n[{rid}] {row["record"]} -> {row["source"]} '
                  f'({row["level"]} {row["issue"]})', file=out)
            for k, value in row["meta"].items():
                print(f"M.{k}\t{value}", file=out)
            for loc, body in row["blocks"].items():
                print(f"{loc}\t{body}", file=out)
    summary = dict(case_id=identity, records=len(library), candidate_groups=len(hints),
                   issues=[[r,x["issue"]] for r,x in library.items() if x["issue"]][:8])
    print(json.dumps(summary, ensure_ascii=False))
    if args.plan:
        lock(work)
    else:
        print("Fill plan.json and run lock before screening. Check input coverage first.")


def snapshot(envelope, plan):
    return digest([envelope, plan, list(plan["rules"]), list(envelope["records"])])


def lock(work):
    envelope = read(work/"catalog.json")
    plan = read(work/"plan.json")
    require(not (work/"lock.json").exists(), "Already locked. Amend in a new directory.")
    require(not any(read(work/"notes.json").values()), "Lock before entering decisions")
    validate(plan)
    run = search(envelope["records"], plan.get("search"))
    run["run_utc"] = now()
    stamp = snapshot(envelope, plan)
    save(work/"lock.json", dict(version=VERSION, snapshot=stamp, protocol=plan, search=run))
    print(f"Locked {plan['version']} {stamp[:12]}. "
          f"Local search {run['n_hits']}/{run['n_input']}. Screen misses too.")


def locked(work):
    envelope = read(work/"catalog.json")
    plan = read(work/"plan.json")
    if not (work/"lock.json").exists():
        raise ValueError("Complete plan.json, then lock the protocol before build")
    record = read(work/"lock.json")
    require(record["snapshot"] == snapshot(envelope, plan)
            and record["protocol"] == plan and record["version"] == VERSION,
            "Input copy, protocol or version changed. Start a new dated work directory.")
    logged = {k:v for k,v in record["search"].items() if k != "run_utc"}
    require(digest(search(envelope["records"], plan["search"])) == digest(logged),
            "Local query results differ from the locked run. Inspect work history.")
    return envelope, record


def changes(work, stamp, notes, reason):
    hist = work/"revisions"
    hist.mkdir(exist_ok=True)
    old = {}
    log = []
    prior = sorted(hist.glob("*.json"))
    for path in prior:
        rev = read(path)
        require(rev["snapshot"] == stamp, "Mismatched revision")
        old.update(rev["delta"])
        log.append({k:v for k,v in rev.items() if k != "delta"})
    delta = {k:notes.get(k, {}) for k in sorted(set(old) | set(notes))
             if old.get(k, {}) != notes.get(k, {})}
    replaced = [k for k in delta if old.get(k)]
    require(not replaced or reason.strip(),
            "Explain revised decisions with --change for " + ", ".join(replaced[:10]))
    if delta:
        row = dict(snapshot=stamp, time_utc=now(), changed=list(delta),
                   reason=reason.strip() or "entered first decisions", revision=len(log)+1)
        save(hist/f'{len(log)+1:06}.json', dict(**row, delta=delta))
        log.append(row)
    return log


def build(args):
    work = args.work
    envelope, record = locked(work)
    plan, run = record["protocol"], record["search"]
    notes = read(args.notes or work/"notes.json")
    matrix, flow, issues, facts = evaluate(envelope["records"], plan, notes, run["misses"])
    claims = summarize(plan, facts)
    if envelope["case_id"] is None:
        issues.append(["*", "missing original case_id"])
    if not flow["included"]:
        issues.append(["*", "no eligible evidence yet"])
    for k, obj in claims.items():
        if not obj["strata"][obj["target"]]["n_studies"]:
            issues.append([k, "target lacks direct study evidence"])
    log = changes(work, record["snapshot"], notes, args.change)
    status = "partial" if issues else "reviewed"
    limits = ["Corpus-bounded; screening and semantic judgments are reviewer supplied.",
              "Citation checks verify text occurrence, not entailment. No automatic pooling."]
    if plan["basis"] == "supplied":
        limits.append("Supplied materials only. Extracts do not constitute full-text review.")
    triage = {"missing_material":[], "read_problem":[], "undecided":[]}
    for row in matrix:
        if row["issue"] in {"material_missing", "file_missing", "unresolved_source_link"}:
            triage["missing_material"].append(row["id"])
        elif row["issue"]:
            triage["read_problem"].append(row["id"])
        if row["state"].endswith("pending") or row.get("usable") is False:
            triage["undecided"].append(row["id"])
    output = dict(case_id=envelope["case_id"], status=status, software=VERSION,
                  snapshot=record["snapshot"], case_hash=envelope["case_hash"],
                  protocol=plan, search=run, flow=flow, matrix=matrix, claims=claims,
                  issues=issues, triage=triage, limits=limits, changes=log, decisions_hash=digest(notes))
    save(work/"review.json", output)
    print(json.dumps(dict(status=status, flow=flow, issues=len(issues),
                          first_issues=issues[:6]), ensure_ascii=False))
    for code, obj in list(claims.items())[:8]:
        focus = obj["strata"][obj["target"]]
        print(code, obj["target"], "independent units", focus["n_studies"],
              "flags", ", ".join(focus["flags"]) or "none")
    print("Review written to review.json. Map to the original contract and check the result.")


def check(args):
    from contract import inspect_result
    envelope = read(args.work/"catalog.json")
    result = read(args.result)
    errors, manual = inspect_result(envelope["case_id"], envelope["contract"], result)
    print(json.dumps({"structural_errors":errors[:25], "n_errors":len(errors),
                      "manual_checks":manual[:12]}, ensure_ascii=False))
    if errors:
        return 1
    print("Check meaning, citations, all prose constraints and artifact paths manually.")
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    sub = cli.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start", help="index case.json and selected materials")
    p.add_argument("input", type=Path)
    p.add_argument("work", type=Path)
    p.add_argument("--map", type=Path, help="optional JSON field map")
    p.add_argument("--plan", type=Path, help="prospective protocol to lock now")
    p = sub.add_parser("lock", help="freeze plan.json and run local query")
    p.add_argument("work", type=Path)
    p = sub.add_parser("build", help="validate decisions and build evidence matrix")
    p.add_argument("work", type=Path)
    p.add_argument("--notes", type=Path, help="external notes JSON in place of work/notes.json")
    p.add_argument("--change", default="", help="reason for replacing existing decisions")
    p = sub.add_parser("check", help="check actual result against original contract")
    p.add_argument("work", type=Path)
    p.add_argument("result", type=Path)
    args = cli.parse_args()
    if args.command == "start":
        start(args)
    elif args.command == "lock":
        lock(args.work)
    elif args.command == "build":
        build(args)
    else:
        return check(args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        print(f"Review stopped: {exc}", file=sys.stderr)
        sys.exit(2)
