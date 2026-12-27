#!/usr/bin/env python3
"""Proof-carrying, local research handoffs. Python 3.10+."""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode=True

from jobs import finish, search, start_result, workorder
from readers import json_rows, read_file
from relations import reconcile, signature
from storage import arrange, fresh, link, load, member, now, restore, scan, seal, separate, sha, verify, write

VERSION="1.0"
SKIPPED={"skipped_special","skipped_link","file_denied","directory_denied","scan_failed","skipped_path"}
NEXT={
    "source_hash_mismatch":"quarantine by path; compare trusted digest and listed candidates before restore",
    "copy_failed":"check destination space, path and rights; rebuild into a new directory",
    "link_candidate":"check candidate, then fix links only in a separate derivative",
    "link_unresolved":"locate referenced source; keep original reference",
    "empty_file":"confirm intended empty placeholder or retrieve source",
    "field_conflict":"inspect competing field evidence; obtain decision from custodian",
    "layout_unknown":"check field mapping before rerun",
    "alias_missing":"get original or corrected alias mapping",
    "no_page_text":"inspect page manually or use authorized OCR and verify",
}
ARTIFACTS=["manifest.json","catalog.csv","index.jsonl","relations.json","operations.jsonl","issues.json"]


def dump_lines(path,records):
    with path.open("w",encoding="utf-8",newline="\n") as f:
        for rec in records:
            f.write(json.dumps(rec,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n")


def catalog(out,rows):
    keys=["key","path","stored","state","sha256","bytes","mtime_utc","mode","os_read","format","text_status","access_status","source_status"]
    fields=sorted(set().union(*(r["metadata"] for r in rows.values())))
    def cell(v):
        s=str(v)
        return "'"+s if s.lstrip().startswith(("=","+","-","@")) else s
    with (out/"catalog.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(keys+[cell("meta."+k) for k in fields])
        for item in rows.values():
            writer.writerow([cell(item.get(k,"")) for k in keys]+[cell(" | ".join(item["metadata"].get(k,[]))) for k in fields])


def groupings(rows,texts):
    groups={k:defaultdict(list) for k in ("identical","same_name","same_indexed_text","same_doi","families")}
    for p,r in rows.items():
        groups["identical"][r["sha256"]].append(p)
        groups["same_name"][PurePosixPath(p).name.casefold()].append(p)
        if r["text_status"]=="extracted":
            value=signature(texts[p])
            if value:
                groups["same_indexed_text"][hashlib.sha256(value.encode()).hexdigest()].append(p)
        for k,kind in (("doi","same_doi"),("family","families")):
            for val in r["metadata"].get(k,[]):
                groups[kind][val].append(p)
    return {k:[{"value":v,"paths":paths} for v,paths in m.items()
               if len(paths)>1 and (k=="identical" or len({rows[p]["sha256"] for p in paths})>1)]
            for k,m in groups.items()}


def summarize(rows,dirs,issues,groups):
    saved={r["stored"]:r["bytes"] for r in rows.values() if "stored" in r}
    return dict(scanned=len(rows),verified=sum(r["state"]=="verified" for r in rows.values()),
                physical_copies=len(saved),original_bytes=sum(r["bytes"] for r in rows.values()),
                stored_bytes=sum(saved.values()),directories=len(dirs),
                empty_dirs=sum(d.get("entries")==0 for d in dirs),
                duplicate_groups=len(groups["identical"]),name_conflicts=len(groups["same_name"]),
                version_edges=len(groups["versions"]),issues=len(issues),
                unconfirmed_access=sum(r["access_status"]=="unconfirmed" for r in rows.values()),
                declared_sources=sum(r["source_status"]=="declared_unverified" for r in rows.values()))


def build(args):
    root,out=args.source,args.out
    if not root.is_dir() or link(root):
        raise ValueError("select an existing unlinked source directory")
    separate(root,out)
    for file in (args.case,args.rules,*args.companion):
        if file and (link(file) or not file.is_file() or file.resolve().is_relative_to(out.resolve())):
            raise ValueError("expected regular case, rules or companion file outside output")
    case=load(args.case) if args.case else {}
    rules=load(args.rules) if args.rules else {}
    if not isinstance(case,dict) or not isinstance(rules,dict):
        raise ValueError("case and rules must be JSON objects")
    for k in ("exclude","required","fields","text_required","tables","ignore_tables"):
        if k in rules and (not isinstance(rules[k],list) or any(not isinstance(v,str) for v in rules[k])):
            raise ValueError(k+" must be an array of strings")
    for k in ("archive","dedupe"):
        if k in rules and type(rules[k]) is not bool:
            raise ValueError(k+" must be a boolean")
    if not all(isinstance(v,str) for v in rules.get("columns",{}).values()):
        raise ValueError("columns must map header names to field names")
    if args.layout:
        rules["layout"]=args.layout
    if args.dedupe:
        rules["dedupe"]=True
    if args.no_zip:
        rules["archive"]=False
    case_id=case.get("case_id",case.get("id",args.id or root.name))
    fresh(out)
    write(out/"result.json",{"case_id":case_id,"status":"partial","stage":"inventory","started":now()})
    issues=[]

    def issue(code,path,detail,candidates=()):
        kind="failed" if code in SKIPPED|{"copy_failed","read_error","archive_failed","verify_failed"} else (
             "missing" if code.endswith("missing") or code in {"empty_input","link_unresolved"} else "uncertain")
        todo=NEXT.get(code,"obtain access or a regular source copy" if code in SKIPPED else "review evidence and record a correction separately")
        issues.append(dict(kind=kind,code=code,at=path,detail=detail,candidates=list(candidates),next=todo))

    rows,dirs=scan(root,issue,rules.get("exclude",[]))
    if not rows:
        issue("empty_input",".","no readable files")
    write(out/"inventory.json",dict(case_id=case_id,directories=dirs,files=list(rows.values()),issues=issues))
    texts,facts,links,tables={},{},{},{}
    for path,item in rows.items():
        def report(code,reason):
            issue(code,path,reason)
        info,texts[path],facts[path],links[path],tables[path]=read_file(member(root,path),report)
        item.update(info)
        if "text_required" in rules and item["format"] in rules["text_required"] and info["text_status"]!="extracted":
            issue("text_unconfirmed",path,info["text_status"])
    controls=[]
    if args.case:
        tables["@case"]=list(json_rows(case))
        controls.append(dict(at="@case",sha256=sha(args.case),name=args.case.name))
    if args.rules:
        controls.append(dict(at="@rules",sha256=sha(args.rules),name=args.rules.name))
    for i,source in enumerate(args.companion,1):
        if source.resolve().is_relative_to(root.resolve()):
            raise ValueError("companions are for files outside the source directory")
        label=f"@table{i}/{source.name}"
        info,lines,fields,refs,records=read_file(source,lambda code,detail:issue(code,label,detail))
        controls.append(dict(at=label,name=source.name,sha256=sha(source),records=len(records),format=info["format"]))
        if not records and info["format"] not in ("md","txt","markdown","rst"):
            issue("no_records",label,"no supported structured records")
        tables[label]=records
        if info["format"] in ("md","txt","markdown","rst"):
            texts[label]=lines
    if args.rules:
        tables["@rules"]=list(json_rows({k:v for k,v in rules.items() if k in ("records","aliases","versions","relations")}))
    relations=reconcile(rows,texts,facts,tables,links,rules,issue)
    relations.update(groupings(rows,texts))
    actions=arrange(root,out,rows,rules,issue)
    config=dict(layout=rules.get("layout","{parent}/{name}"),dedupe=rules.get("dedupe",False),
                archive=rules.get("archive",True),rules_sha256=sha(args.rules) if args.rules else "none",
                case_sha256=sha(args.case) if args.case else "none")
    data=dict(case_id=case_id,tool=VERSION,created=now(),policy=config,controls=controls,
              files=list(rows.values()),directories=dirs,missing_records=relations["missing_records"],unscanned=[i for i in issues if i["code"] in SKIPPED])
    write(out/"manifest.json",data)
    write(out/"relations.json",relations)
    write(out/"issues.json",issues)
    dump_lines(out/"operations.jsonl",actions)
    dump_lines(out/"index.jsonl",({**{k:r[k] for k in ("path","key","format","sha256","state","text_status","metadata","source_status","access_status")},
                                   "stored":r.get("stored",""),"lines":texts[p]} for p,r in rows.items()))
    catalog(out,rows)
    try:
        seal(out,rows,ARTIFACTS,config["archive"])
    except (OSError,ValueError,RuntimeError) as exc:
        issue("archive_failed","archive.zip",type(exc).__name__)
        seal(out,rows,ARTIFACTS,False)
    result=verify(out,root)
    write(out/"verification.json",result)
    if result["status"]!="ok":
        issue("verify_failed","verification.json",str(len(result["failures"])))
    summary=summarize(rows,dirs,issues,relations)
    base=dict(case_id=case_id,status="partial" if issues else "ok",counts=summary,
              artifacts={k:k for k in ARTIFACTS+["inventory.json","seal.json","verification.json"]},
              sources=["manifest.json","operations.jsonl"],uncertainty=issues,
              limitations=["Declared access is not effective ACL authorization.",
                           "No remote, publisher, or private service state checked.",
                           "Search is limited to indexed units. See text_status and issues.json."],
              verified_integrity=result["status"],seal_sha256=sha(out/"seal.json"))
    if not rows:
        base["status"]="input_error"
    if (out/"archive.zip").is_file() and "archive_sha256" in load(out/"seal.json"):
        base["artifacts"]["archive.zip"]="archive.zip"
    work=workorder(case,out,rules)
    write(out/"workorder.json",work)
    base["workorder_sha256"]=sha(out/"workorder.json")
    write(out/"snapshot.json",base)
    start_result(out,dict(base),work,issues)
    return dict(case_id=case_id,status=load(out/"result.json")["status"],counts=summary,seal_sha256=base["seal_sha256"],
                required=work["fields"],requests=len(work["requests"]),verification=result["status"])


def run():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="cmd",required=True)
    new=sub.add_parser("build",help="scan, organize, index, zip and verify")
    new.add_argument("source",type=Path)
    new.add_argument("out",type=Path)
    new.add_argument("--case",type=Path)
    new.add_argument("--rules",type=Path)
    new.add_argument("--companion",type=Path,action="append",default=[],help="outside-root table or admin notes, repeatable")
    new.add_argument("--id")
    new.add_argument("--layout")
    new.add_argument("--dedupe",action="store_true")
    new.add_argument("--no-zip",action="store_true")
    for name in ("check","restore","find","finish"):
        op=sub.add_parser(name)
        op.add_argument("base",type=Path)
        if name in {"check","restore"}:
            op.add_argument("--source",type=Path)
        if name=="check":
            op.add_argument("--seal-sha256",help="digest kept separately at ingestion")
        if name=="restore":
            op.add_argument("dest",type=Path)
            op.add_argument("refs",nargs="*")
            op.add_argument("--prefer",choices=["archive","library"],default="library")
            op.add_argument("--reports",action="store_true")
            op.add_argument("--expected",action="store_true",help="recover a registered hash, including missing paths")
        if name=="find":
            op.add_argument("terms",nargs="*")
            op.add_argument("--where",action="append",default=[])
            op.add_argument("--limit",type=int,default=12)
            op.add_argument("--save",help="store searches/NAME.json for a later replay")
        if name=="finish":
            op.add_argument("reply",type=Path)
    args=cli.parse_args()
    if args.cmd=="build":
        return build(args)
    if not args.base.is_dir() or link(args.base):
        raise ValueError("invalid snapshot directory")
    if getattr(args,"source",None) is not None and (not args.source.is_dir() or link(args.source)):
        raise ValueError("invalid source directory")
    if args.cmd=="find":
        if not args.terms and not args.where:
            raise ValueError("supply literal terms or --where field=value")
        result=search(args.base,args.terms,dict(s.split("=",1) for s in args.where),args.limit)
        if args.save:
            if not re.fullmatch(r"[\w-]{1,80}",args.save):
                raise ValueError("use a simple search name")
            target=member(args.base,"searches/"+args.save+".json")
            target.parent.mkdir(mode=0o700,exist_ok=True)
            if target.exists():
                raise ValueError("choose a new search name")
            write(target,result)
        return result
    if args.cmd=="check":
        return verify(args.base,args.source,args.seal_sha256)
    if args.cmd=="restore":
        result=restore(args.base,args.dest,args.refs,args.prefer,args.source,args.reports,args.expected)
        return dict(status=result["status"],verified=result["verified"],report="recovery.json")
    return finish(args.base,load(args.reply))


if __name__=="__main__":
    if os.name=="posix":
        os.umask(0o077)
    try:
        output=run()
        print(json.dumps(output,ensure_ascii=False,indent=2))
        sys.exit(2 if output.get("status") in {"failed","input_error"} else 0)
    except Exception as exc:
        print(json.dumps({"status":"failed","error":type(exc).__name__,"detail":str(exc)},ensure_ascii=False),file=sys.stderr)
        sys.exit(2)
