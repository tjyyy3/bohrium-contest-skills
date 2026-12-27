"""Offline CLI. Run with python -B nano.py -h."""
import argparse
import json
import sys
from pathlib import Path

from assemble import assemble, prepare_draft
from contracts import fieldset, project
from materials import VERSION, dump, index, locate, problem, read


def report(data):
    print(json.dumps(data,ensure_ascii=False,allow_nan=False))


def outside(root, dest):
    if dest.resolve().is_relative_to(root.resolve()):
        raise ValueError("keep work and output outside input")
    dest.mkdir(parents=True,exist_ok=True)


def prepare(root, work, picks):
    outside(root,work)
    idx = index(root,picks)
    dump(work/"index.json",idx)
    props, required, schema = fieldset(idx["contract"])
    draft = dict(case_id=idx["case_id"], pick=idx["pick"],snapshot=idx["snapshot"],
                 claims=[], answers=[], uncertainty=[], metadata={}, fields={})
    dump(work/"start.json",draft)
    with (work/"read.txt").open("w",encoding="utf-8") as f:
        for sid, s in idx["sources"].items():
            print(sid, s["file"], s["root"], json.dumps(s["metadata"],ensure_ascii=False), file=f)
        for key,u in idx["units"].items():
            print(key,json.dumps(u["locator"],ensure_ascii=False),json.dumps(u["text"],ensure_ascii=False),
                  sep="\t",file=f)
    report(dict(case_id=idx["case_id"],case_keys=idx["case_keys"],question_ids=idx["question_ids"],selections=idx["pick"],
                requested=list(props),required=required,units=len(idx["units"]),issues=idx["issues"][:8],
                issue_count=len(idx["issues"]),closed=schema.get("additionalProperties") is False))


def find(work, term, limit):
    if not term:
        raise ValueError("empty query")
    index_data = read(work/"index.json")
    count = 0
    for uid,u in index_data["units"].items():
        pos = u["text"].find(term)
        while pos >= 0:
            report(dict(unit=uid,start=pos,locator=u["locator"],
                        context=u["text"][max(0,pos-65):pos+len(term)+80]))
            count += 1
            if count >= limit:
                return
            pos = u["text"].find(term,pos+1)


def verify_links(data, idx):
    errors = []
    ids = set()
    sources = {s["source_id"]:s for s in data["sources"]}
    for n in data["nanopublications"]:
        nid, prov = n["nanopub_id"],n["provenance"]
        if nid in ids or n["publication_info"]["about"] != nid or prov["about"] != n["assertion"]["id"]:
            errors.append(nid + ": broken local identifier")
        ids.add(nid)
        for e in prov["evidence"]:
            loc = e["locator"]
            ref = [loc["unit"],e["quote"],e["role"],loc["span"][0]]
            got = locate(ref,idx)
            if any(got[k] != e[k] for k in got) or e["source_id"] not in sources:
                errors.append(e["evidence_id"]+": evidence mismatch")
        for k,v in prov["bindings"].items():
            if not v["evidence"] or any("term" in v and v["term"] not in prov["evidence"][i]["quote"]
                                        for i in v["evidence"]):
                errors.append(nid+": binding mismatch "+k)
    return errors


def build(root, draft_path, out, replay=False):
    d = prepare_draft(read(draft_path))
    idx = index(root,d.get("pick"))
    if d.get("case_id") != idx["case_id"]:
        raise ValueError("case_id mismatch: start from the correct index")
    if "snapshot" in d and d["snapshot"] != idx["snapshot"]:
        raise ValueError("source/index changed: index again and examine changed references")
    data = assemble(idx,d)
    result, errors = project(data,d,idx["contract"])
    errors += verify_links(data,idx)
    if errors:
        data["uncertainty"].append(problem("contract","result.json"," | ".join(errors[:12]),
                                           "Repair field projection or links before delivery."))
        data["status_reason"] += ". Contract check failed."
        if data["status"]=="success":
            data["status"]="partial"
        result, more = project(data,d,idx["contract"])
        errors = sorted(set(errors+more))
    files = {"result.json":result,"evidence.json":data}
    if replay:
        for name,expected in files.items():
            if not (out/name).exists() or read(out/name) != expected:
                errors.append(name+": differs from a fresh build")
    else:
        outside(root,out)
        for name,value in files.items():
            dump(out/name,value)
    report(dict(mode="check" if replay else "build",case_id=data["case_id"],status=data["status"],
                claims=len(data["nanopublications"]),answers=len(data["answers"]),
                held=len(data["review"]),uncertainty=len(data["uncertainty"]),conflicts=len(data["conflicts"]),
                errors=errors[:12], fixes=data["uncertainty"][:4]))
    return 2 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version",action="version",version=VERSION)
    commands = parser.add_subparsers(dest="command",required=True)
    p = commands.add_parser("index",help="inventory files, extract exact units, save start.json")
    p.add_argument("input",type=Path)
    p.add_argument("work",type=Path)
    p.add_argument("--pick",action="append",help="repeat to select files or file.json#/pointer instead of defaults")
    p = commands.add_parser("find",help="search indexed units with exact offsets")
    p.add_argument("work",type=Path)
    p.add_argument("text")
    p.add_argument("--limit",type=int,default=12)
    for command in ("build","check"):
        p = commands.add_parser(command,help="re-read sources and "+("write results" if command=="build" else "compare results"))
        p.add_argument("input",type=Path)
        p.add_argument("draft",type=Path)
        p.add_argument("output",type=Path)
    args = parser.parse_args()
    if args.command == "index":
        return prepare(args.input,args.work,args.pick)
    if args.command == "find":
        return find(args.work,args.text,args.limit)
    return build(args.input,args.draft,args.output,args.command=="check")


if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
        report({"error":type(exc).__name__, "detail":str(exc)[:500],
                "action":"Inspect local input/draft and rerun. Disregard stale outputs."})
        sys.exit(2)
