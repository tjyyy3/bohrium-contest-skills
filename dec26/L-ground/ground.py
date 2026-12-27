"""Research-library search, source replay and auditable question answering."""
import argparse
from pathlib import Path
import sys

from audit import audit, bind
from library import digest, load, require, save
from operations import VERSION, away, build, recover, replay
from search import spread


def summary(idx):
    print(idx["material_state"], f"{len(idx['files'])} files | {len(idx['blocks'])} units | "
          f"{len(idx['duplicates'])} identical-byte groups")
    if not idx["files"]:
        print("EMPTY MANIFEST: verify scope and authorization")
    for row in idx["files"]:
        print(row["doc"], row["path"], row.get("version", ""), row["status"],
              row.get("sha256", "-")[:12], row["units"], " | ".join(row["issues"][:3]))
    for f in idx["folders"]:
        if f["status"] != "ok" or f.get("unlisted"):
            print("FOLDER", f["path"], f["status"], f.get("unlisted", [])[:8], f.get("issue", ""))
    for key, paths in idx["aliases"].items():
        if len(paths) > 1:
            print("AMBIGUOUS", key, paths)
    for edge in idx["links"]:
        print(edge["from"], edge["kind"], edge["to"],
              "basis", edge["verification"],
              ("changed units",len(edge["only_from"]),len(edge["only_to"]))
              if "only_from" in edge else "diff unavailable")


def render(part):
    head = f"{part['key']}@{part['head']} = " if part.get("key") else ""
    return f"{part['at']} {head}{part['text']}"


def provenance(citation, numbers):
    label = citation["version"]
    tag = citation["sha256"][:12]
    if not label.startswith("sha256:"):
        tag = label+" "+tag
    text = " | ".join(render(p) for p in citation["parts"]).replace("\n", " ")
    pieces = [f"{n['value']} ← {n['source_value']} @ {n['at']}" for n in numbers
              if n["ref"] == citation["ref"]]
    print("   ", citation["ref"], citation["path"], tag,
          text[:200]+(" […]" if len(text) > 200 else ""))
    if pieces:
        print("     ", " | ".join(pieces))


def show_matches(idx, qid, limit):
    require(qid in idx["queries"], "unknown query "+qid)
    result = idx["queries"][qid]
    rows = spread(result)
    print(f"\n[{qid}] {result['matched']}/{result['searched_units']} candidate units "
          f"| catalog leads {result['catalog_leads']} | duplicate views {result['same_view']}")
    for dim, alternatives in result["variants"].items():
        preview = " | ".join(v["locations"][0]["ref"]+" "+v["locations"][0]["value"]
                             for v in alternatives[:5])
        print(f"  compare {dim} ({len(alternatives)} variants, check scope):", preview)
    for item in rows[:limit or None]:
        u = idx["blocks"][item["ref"]]
        detail = " | ".join(render(p) for p in u["parts"]).replace("\n", " ")
        note = " check="+item["check"] if item["check"] else ""
        if "possible_pairs" in item:
            note += " inspect pair="+str(item["possible_pairs"][:4])
        hits = ", ".join(item["hits"][:8])
        print(f"  {item['ref']} {hits}{note} | "+detail[:220]+(" […]" if len(detail)>220 else ""))
    if limit and len(rows) > limit:
        print("  … full ranked list in index. Use show INDEX -q ID --limit 0")


def show(idx, refs, context):
    seen = set()
    for ref in refs:
        require(ref in idx["blocks"], "unknown location "+ref)
        doc, seq = ref.split(".")
        n = int(seq)
        row = idx["files"][int(doc[1:])-1]
        print(row["path"], row.get("version", ""), row.get("sha256", ""))
        for k in range(max(1, n-context), min(n+context, row["units"])+1):
            current = doc+"."+str(k)
            if current in seen:
                continue
            seen.add(current)
            block = idx["blocks"][current]
            print(current, block["kind"])
            for p in block["context"]:
                print("   context", render(p))
            for i, p in enumerate(block["parts"], 1):
                print("   #"+str(i), render(p))


def positive(s):
    i = int(s)
    if i < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return i


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    subs = root.add_subparsers(dest="mode", required=True)
    for cmd, fields, desc in [
        ("find", "root plan index", "create a new searchable index from an authorized plan"),
        ("show", "index", "show original parts or a query from an index"),
        ("check", "root index answers report", "replay and expand claims, reject mismatches"),
        ("replay", "root index", "reread all authorized files and recompute the search"),
        ("restore", "root index requests dest receipt", "copy verified files to a fresh tree")]:
        sub = subs.add_parser(cmd, help=desc)
        for name in fields.split():
            sub.add_argument(name, type=Path)
        if cmd in ("find", "show"):
            sub.add_argument("--limit", type=positive, default=7, help="display per query, 0 for all")
        if cmd == "show":
            sub.add_argument("refs", nargs="*")
            sub.add_argument("-C", type=positive, default=0, help="adjacent units on each side")
            sub.add_argument("-q", action="append", default=[], help="query ID")
        if cmd == "check":
            sub.add_argument("--case", type=Path)
            sub.add_argument("--result", type=Path)
    return root


def execute(args):
    if args.mode == "find":
        away(args.root, args.index)
        idx = build(args.root, load(args.plan))
        checksum = save(args.index, idx)
        print("created", args.index.name, checksum)
        summary(idx)
        for qid in idx["queries"]:
            show_matches(idx, qid, args.limit)
        return 0
    if args.mode == "show":
        idx = load(args.index)
        require(isinstance(idx, dict) and idx.get("schema") == VERSION, "invalid index")
        if not args.q and not args.refs:
            summary(idx)
        for qid in args.q:
            show_matches(idx, qid, args.limit)
        show(idx, args.refs, args.C)
        return 0
    idx = replay(args.root, args.index)
    print("replay OK", len(idx["files"]), "file records", len(idx["queries"]), "queries")
    if args.mode == "restore":
        report = recover(args.root, idx, load(args.requests), args.dest, args.receipt)
        for item in report["events"]:
            print(item["request"]["id"], item["status"], item.get("issue", ""))
        return int(any(item["status"] != "verified_copy" for item in report["events"]))
    if args.mode == "check":
        away(args.root, args.report)
        require(bool(args.case) == bool(args.result), "use --case and --result together")
        report = audit(idx, load(args.answers))
        report.update(schema=VERSION, index_sha256=digest(args.index.read_bytes()))
        if args.case:
            bind(report, load(args.case), load(args.result))
            report["binding"]["result_sha256"] = digest(args.result.read_bytes())
        checksum = save(args.report, report)
        require(load(args.report) == report, "report reread failed")
        print("created", args.report.name, checksum)
        print(report["material_state"], report["coverage"])
        for qid, rec in report["answers"].items():
            print(qid, rec["state"], len(rec["claims"]), "claims")
            for i, c in enumerate(rec["claims"], 1):
                print(f" {i}", c["say"], " ".join(p["ref"] for p in c["citations"]))
                for citation in c["citations"]:
                    provenance(citation, c["numbers"])
                for msg in c["review"]:
                    print("   REVIEW", msg)
        print("Check meaning, conditions not enumerated, exclusions and the complete runtime contract separately.")
    return 0


def main(argv=None):
    try:
        return execute(parser().parse_args(argv))
    except (OSError, ValueError, KeyError, IndexError, TypeError, ArithmeticError, RecursionError) as exc:
        print("ERROR", type(exc).__name__, str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
