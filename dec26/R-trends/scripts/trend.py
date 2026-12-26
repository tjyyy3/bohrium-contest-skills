"""CLI for the finite literature trend ledger."""
import argparse
import hashlib
from pathlib import Path
import sys

from contract import validate, verify_bindings
from report import render
from review import analyze
from sources import encode, inventory, read, save, scan, search, segments

VERSION = "1.0"


def compute(meta, work, plan):
    texts = {x["ref"]:x["fields"] for x in segments(work)}
    a = analyze(meta, texts, plan)
    a["version"] = VERSION
    a["sources"] = meta["files"]
    a["extraction"] = {k:meta[k] for k in ("readers","mapping","limit","segments")}
    a["coding_sha256"] = hashlib.sha256(encode(plan).encode("utf-8")).hexdigest()
    a["changes"] = {"merged_versions":{i:r["of"] for i,r in a["evidence_matrix"].items() if "of" in r},
                    "date_corrections":{i:r["corrections"] for i,r in a["evidence_matrix"].items()
                                         if r.get("corrections")}, "alternative_year_moves":a["reassigned"]}
    return a


def draft(a):
    # This generic checkpoint deliberately does not guess the case's field semantics.
    return dict(case_id=a["case_id"], status="partial",
        synthesis={"question":a["protocol"]["question"],
                   "annual_counts":[[r["start"],r["n"]] for r in a["primary"]["annual"]],
                   "stages":[{"name":p["name"],"n":p["n"],"representatives":p["representatives"]["selected"]}
                             for p in a["primary"]["stages"]],
                   "events":a["events"],"sensitivity":a["sensitivity"],
                   "counterchecks":[{k:c[k] for k in ("target","status","direct_ids","explicit_limits","unassessed")}
                                    for c in a["checks"]]},
        evidence_matrix=a["evidence_matrix"], sources=a["sources"],
        uncertainty=a["uncertainty"]+["draft: verify source interpretation and adapt to original contract"],
        changes=a["changes"], artifacts=["analysis.json","report.md","coding.json"])


def build(work, review_file, out):
    plan = read(review_file)
    meta = read(work/"index.json")
    a = compute(meta,work,plan)
    report = render(a)
    out.mkdir(parents=True, exist_ok=True)
    save(out/"coding.json",plan)
    save(out/"analysis.json",a)
    (out/"report.md").write_text(report,encoding="utf-8")
    save(work/"result.draft.json",draft(a))
    print(encode({k:a[k] for k in ("case_id","status","flow","uncertainty","reassigned")}))
    print("Review report.md and analysis.json. Adapt the draft in work to the actual case.")


def check(root,work,result_file,out,bind=None):
    meta = read(work/"index.json")
    if not root.exists() or inventory(root.resolve()) != meta["files"]:
        raise ValueError("input inventory changed; rescan and recheck coding")
    fresh = scan(root, work/"recheck", meta["mapping"], meta["limit"])
    if fresh != meta or (work/"segments.jsonl").read_bytes() != (work/"recheck/segments.jsonl").read_bytes():
        raise ValueError("extraction changed; review new index and anchors")
    a = compute(fresh,work/"recheck",read(out/"coding.json"))
    if read(out/"analysis.json") != a or (out/"report.md").read_text(encoding="utf-8") != render(a):
        raise ValueError("analysis or report differs from recomputation; rebuild")
    result = read(result_file)
    errors, manual = validate(result,a["case_id"],meta.get("output_contract"))
    bindings = read(bind) if bind else {}
    if bind:
        errors.extend(verify_bindings(result,a,bindings))
    if isinstance(result,dict):
        if a["status"]=="partial" and str(result.get("status","")).lower() in ("complete","completed","success","ok"):
            manual.append("reconcile claimed completion with partial evidence")
        if result == draft(a):
            manual.append("generic draft only; write case-specific findings before delivery")
    print(encode(dict(recomputed=True, bindings=len(bindings), errors=errors[:30], review=manual[:30],
                      total_errors=len(errors), total_review=len(manual))))
    print("Checks cover source replay and supported shapes. Verify semantics, numbers and other artifacts separately.")
    return int(bool(errors))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for action in ("scan","find","build","check"):
        x = sub.add_parser(action)
        if action in ("scan","check"):
            x.add_argument("input",type=Path)
        x.add_argument("work",type=Path)
        if action=="scan":
            x.add_argument("--map",type=Path,help="JSON mapping from internal names to additional field names")
            x.add_argument("--limit",type=int,default=20000)
        if action=="find":
            x.add_argument("terms",nargs="+")
            x.add_argument("--cap",type=int,default=20)
        if action=="build":
            x.add_argument("--review",type=Path)
        if action=="check":
            x.add_argument("result",type=Path)
            x.add_argument("--bind",type=Path,help="JSON Pointer map from final result to recomputed analysis")
        if action in ("build","check"):
            x.add_argument("--out",type=Path,help="artifact directory, defaults to work")
    args = p.parse_args()
    work = args.work
    if args.action=="scan":
        meta = scan(args.input,work,read(args.map) if args.map else {},args.limit)
        print(encode({"files":len(meta["files"]),"candidates":len(meta["items"]),
                      "duplicate_groups":len(meta["duplicates_to_check"]),
                      "issues":meta["issues"][:10],"total_issues":len(meta["issues"])}))
        print("Read index.json and the original files. Start from seed.json in a separate review.json.")
    elif args.action=="find":
        search(work,args.terms,args.cap)
    elif args.action=="build":
        build(work,args.review or work/"review.json",args.out or work)
    else:
        return check(args.input,work,args.result,args.out or work,args.bind)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError) as exc:
        print(f"STOP {type(exc).__name__}: {exc}. Check input, index and review; previous files may be stale.",
              file=sys.stderr)
        sys.exit(2)
