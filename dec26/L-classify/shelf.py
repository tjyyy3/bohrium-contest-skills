"""Local research shelf. Run with Python 3.10+; see SKILL.md."""
import sys
sys.dont_write_bytecode=True
from collections import Counter
from pathlib import Path
import argparse
import csv
import hashlib
import io
import json

from arrange import apply_reviews, join_catalog, relate
from classify import analyze, norm
from handover import batch_search, next_steps, build_index, contract_check, finish, search, spec
from reader import READER, digest, extract
from store import (cache_path, atomic, copy_new, inside, json_str, journal, material, ownership, read, recover,
                   rows, save, separate, snapshot, undo)

VERSION="1.0"
HERE=Path(__file__).resolve().parent
DEFAULT_RULES=HERE/"rules.json"
BLOCK=("denied","encrypted","unsupported","decode_failed","read_failed","bad_text","image_needs_ocr",
       "no_text","timeout","pdf_tool_missing","pdf_failed","pdf_restricted","invalid_pdf","pdf_limit","office_limit")
FILES=["audit.json","result.json","contract-check.json","catalog.jsonl","inventory.json","actions.jsonl","index.json",
       "review.jsonl","files.csv","decisions.json","delta.json","verification.json","recovery.json","withdrawal.json"]


def emit(obj):
    print(json_str(obj))


def counts(values):
    return dict(sorted(Counter(values).items()))


def compact_list(path,items):
    atomic(path,"".join(json_str(item)+"\n" for item in items))


def write_sheet(out,records):
    buf=io.StringIO(newline="")
    w=csv.writer(buf)
    keys=["id","title","author","year","journal","doi","version","source","access"]
    w.writerow(["line","path","mode","read","sha256","role","confidence","tags",*keys,
                "target","action","duplicate_of","issues","missing"])
    # Display table only. Raw strings for reuse stay in JSONL.
    def display(s):
        value=str(s)
        return "'"+value if value.lstrip().startswith(("=","+","-","@")) else value
    for i,r in enumerate(records,1):
        w.writerow(map(display,[i,r["path"],r["mode"],r["read"],r["sha256"],r["role"],r["confidence"],
                  "; ".join(r["tags"]),*[r["metadata"].get(k,"") for k in keys],r["target"],r["action"],
                  r["duplicate_of"],"; ".join(r["issues"]),"; ".join(r["missing"])]))
    atomic(out/"files.csv","\ufeff"+buf.getvalue())


def build(a):
    root,out,work=a.input.resolve(),a.out.resolve(),a.work.resolve()
    separate(root,out,work)
    if not root.is_dir() or a.input.is_symlink() or a.out.is_symlink() or a.work.is_symlink():
        raise ValueError("use real, disjoint directories")
    case=read(a.case) if a.case else {"case_id":a.case_id or root.name}
    if "case_id" not in case:
        raise ValueError("case_id missing in supplied case")
    rules=read(a.rules)
    if not isinstance(rules.get("max_tags"),int) or not 0<=rules["max_tags"]<=50:
        raise ValueError("max_tags")
    out.mkdir(exist_ok=True,parents=True)
    marker=inside(out,"shelf.json")
    if marker.exists():
        owner=read(marker)
        if owner.get("case_id")!=case["case_id"] or owner.get("tool")!="research-shelf":
            raise ValueError("use a new output for another case")
    elif any((out/x).exists() for x in FILES):
        raise ValueError("output contains unmanaged reports")
    for name in FILES:
        inside(out,name)
    save(marker,{"tool":"research-shelf","version":VERSION,"case_id":case["case_id"]})
    previous={r["path"]:r for r in rows(out/"catalog.jsonl")}
    excluded=set(a.exclude)
    if a.case and a.case.resolve().is_relative_to(root):
        excluded.add(a.case.resolve().relative_to(root).as_posix())
    if set(a.hold)&excluded:
        raise ValueError("a withheld item cannot be a control file")
    if any(x.resolve().is_relative_to(root) and x.resolve().relative_to(root).as_posix() in a.hold for x in a.catalog):
        raise ValueError("cannot read a withheld catalog")
    files,dirs=snapshot(root,set(a.hold),excluded)
    policy_missing=sorted((set(a.hold)|excluded)-set(files))
    save(out/"inventory.json",{"directories":dirs,"entries":list(files.values()),"unknown_controls":policy_missing})
    source_id=hashlib.sha256(json_str([(name,r["sha256"],r["read"]) for name,r in files.items()]).encode()).hexdigest()
    docs={}
    hit=0
    for name,r in files.items():
        if r["sha256"]:
            doc,reused=material(root,work,r,a.refresh)
            docs[name]=doc
            hit+=int(reused)
            r.update(analyze(doc,rules),format=doc["format"],encoding=doc["encoding"])
            r["local_id"]=r["metadata"].get("id","")
        else:
            r.update(role="unknown",confidence="low",tags=[],metadata={},evidence={},candidates={},role_votes={},
                     format="",encoding="",issues=[r["read"]])
    extra,joins=join_catalog(a.catalog,files,rules)
    for name,entries in extra.items():
        files[name].update(analyze(docs[name],rules,entries))
    edits=read(a.edits) if a.edits else []
    if not isinstance(edits,list):
        raise ValueError("edits should be an array")
    witnesses={}
    for name in a.witness:
        if name not in excluded or files.get(name,{}).get("read")!="control":
            raise ValueError("evidence control must be explicitly excluded from materials")
        source=inside(root,name)
        witnesses[name]=digest(source)
        docs[name]=extract(source)
    history=apply_reviews(files,docs,edits,rules,witnesses)
    for name in witnesses:
        del docs[name]
    # An excluded mapping can change assignments without changing any material.
    controls=dict(witnesses)
    external=[]
    for source in a.catalog:
        source=source.resolve()
        if source.is_relative_to(root):
            controls[source.relative_to(root).as_posix()]=digest(source)
        else:
            external.append({"name":source.name,"sha256":digest(source)})
    if a.case and a.case.resolve().is_relative_to(root):
        controls[a.case.resolve().relative_to(root).as_posix()]=digest(a.case)
    save(out/"decisions.json",{"catalog":joins,"reviews":history,"controls":controls,"external_catalogs":external})
    records=list(files.values())
    for r in records:
        r.pop("local_id",None)
        if r["metadata"].get("access") and norm(r["metadata"]["access"]) not in {
            "public","copy allowed","cc0","公开","允许复制","可复制"}:
            r["issues"].append("check_rights")
        r["eligible"]=bool(r["sha256"]) and not any(x.startswith(BLOCK) or x in {"conflict:access","check_rights"}
                                                    for x in r["issues"])
    relate(records,rules)
    plan=a.plan
    for r in sorted(records,key=lambda x:bool(x["duplicate_of"])):
        status="excluded" if r["read"]=="control" else "skipped"
        if r["eligible"]:
            if plan:
                status="planned"
            else:
                try:
                    src=inside(root,r["path"])
                    dest=inside(out,r["target"])
                    if not src.is_file() or digest(src)!=r["sha256"]:
                        status="source_changed"
                    elif r["duplicate_of"]:
                        status="linked" if dest.is_file() and digest(dest)==r["sha256"] else "duplicate_pending"
                    else:
                        status=copy_new(src,dest,r["sha256"])
                except (OSError,ValueError) as exc:
                    status="failed:"+type(exc).__name__
        r["action"]=status
        journal(out,{k:r[k] for k in ("path","sha256","target","action","duplicate_of")})
    compact_list(out/"catalog.jsonl",records)
    write_sheet(out,records)
    index=build_index(records)
    save(out/"index.json",index)
    conflicts={k:sorted({i for i,f in links if f in {"id","alias","name"}})
               for k,links in index.items() if len({i for i,f in links if f in {"id","alias","name"}})>1}
    active={r["target"] for r in records if r["target"]}
    stale=sorted(name for name in set(ownership(out))-active if inside(out,name).exists())
    changed=[]
    for r in records:
        before=previous.get(r["path"])
        if not before:
            continue
        diff={k:[before.get(k),r.get(k)] for k in ("sha256","target","role","tags","metadata","issues")
              if before.get(k)!=r.get(k)}
        if diff:
            changed.append({"path":r["path"],"changes":diff})
    save(out/"delta.json",{"added":sorted(set(files)-set(previous)),"removed":sorted(set(previous)-set(files)),
                           "changed":changed,"stale_copies_kept":stale})
    pending=[]
    for i,r in enumerate(records,1):
        if r["read"]=="control":
            continue
        if r["issues"] or r["action"] not in {"created","linked","reused"}:
            pending.append({"row":i,"path":r["path"],"sha256":r["sha256"],"action":r["action"],
                            "issues":r["issues"],"next":next_steps(r),"candidates":r["candidates"],"role_votes":r["role_votes"]})
    compact_list(out/"review.jsonl",pending)
    actual=[r for r in records if r["read"]!="control"]
    blocked=[d["path"] for d in dirs if d["state"]!="listed"]
    rejected=[e["number"] for e in history if e["status"]!="applied"]
    badjoins=sum(e["status"]!="joined" for e in joins)
    status="planned" if plan else ("partial" if pending or blocked or stale or rejected or badjoins or policy_missing or not actual else "complete")
    stats={"materials":len(actual),"controls":len(records)-len(actual),"directories":len(dirs),
           "hashed":len(docs),"cache_hits":hit,"new_extractions":len(docs)-hit,
           "unique_hashes":len({r["sha256"] for r in actual if r["sha256"]}),
           "exact_copies":sum(bool(r["duplicate_of"]) for r in actual),
           "review":len(pending),"missing_fields":counts(k for r in actual for k in r["missing"]),
           "roles":counts(r["role"] for r in actual),"actions":counts(r["action"] for r in actual)}
    main=[{"row":i,"input":r["path"],"id":r["metadata"].get("id",""),"role":r["role"],"tags":r["tags"],
           "target":r["target"],"action":r["action"],"duplicate_of":r["duplicate_of"],
           "sha256":r["sha256"],"uncertainty":r["issues"],
           "evidence":f"catalog.jsonl#L{i}"} for i,r in enumerate(records,1) if r["read"]!="control"]
    audit={"case_id":case["case_id"],"status":status,"summary":stats,"items":main,
           "sources":{"inventory":"inventory.json","snapshot_sha256":source_id,"catalog":"catalog.jsonl",
                      "index":"index.json","rules_sha256":digest(a.rules),"version":VERSION,"reader":READER},
           "uncertainty":{"queue":"review.jsonl","unlisted":blocked,"unresolved_catalog_rows":badjoins,
                          "rejected_edits":rejected,"ambiguous_keys":conflicts,"unknown_controls":policy_missing,
                          "stale_copies_kept":stale,"missing_fields":"catalog.jsonl:missing"},
           "changes":{"operations":"actions.jsonl","review":"decisions.json","delta":"delta.json",
                      "originals":"read only","mode":"plan" if plan else "copy"}}
    audit["sources"]["catalog_sha256"]=digest(out/"catalog.jsonl")
    if a.case:
        audit["sources"]["case_sha256"]=digest(a.case)
    if not (out/"actions.jsonl").exists():
        atomic(out/"actions.jsonl","")
    save(out/"audit.json",audit)
    save(out/"verification.json",{"integrity":"pending","reason":"verify after build"})
    draft=dict(audit)
    check=contract_check(case,audit,out) if a.case else {"errors":[]}
    if a.case:
        draft.update(status="partial" if not plan else "planned",pending="Check the work order, then run finish.")
        save(out/"contract-check.json",check)
    save(out/"result.json",draft)
    emit({"case_id":case["case_id"],"status":draft["status"],"summary":stats,
          "contract_errors":check["errors"][:15],"rejected_edits":rejected,"unresolved_catalog_rows":badjoins,
          "ambiguous_keys":len(conflicts),"stale":len(stale)})


def verify(root,out,records,catalogs=()):
    separate(root,out)
    errors=[]
    inv=read(out/"inventory.json")
    held={r["path"] for r in inv["entries"] if r["read"]=="withheld"}
    control={r["path"] for r in inv["entries"] if r["read"]=="control"}
    current,dirs=snapshot(root,held,control)
    by_path={r["path"]:r for r in records}
    if len(records)!=len(by_path) or set(by_path)!={r["path"] for r in inv["entries"]}:
        errors.append(["coverage","inventory vs catalog"])
    if dirs!=inv["directories"]:
        errors.append(["directories","changed"])
    for name in sorted(set(current)^set(by_path)):
        errors.append(["source_list",name])
    verified={}
    planned=0
    for r in records:
        name=r["path"]
        if name in current and any(r[k]!=current[name][k] for k in ("sha256","read","bytes","mode")):
            errors.append(["source_changed",name])
        original=by_path.get(r.get("duplicate_of"))
        if r["duplicate_of"] and (not original or r["sha256"]!=original["sha256"]):
            errors.append(["duplicate_mismatch",name])
        if r["action"]=="planned":
            planned+=1
        elif r["target"]:
            try:
                if r["target"] not in verified:
                    verified[r["target"]]=digest(inside(out,r["target"]))
                if verified[r["target"]]!=r["sha256"]:
                    errors.append(["target_mismatch",r["target"]])
            except (OSError,ValueError):
                errors.append(["target_unavailable",r["target"]])
        elif r["action"] in {"created","linked","reused"}:
            errors.append(["empty_target",name])
        for link in r["links"]:
            if link["to"] not in by_path:
                errors.append(["broken_relation",name])
        for k in ["title","author","year","journal","doi","version"]:
            if r["metadata"].get(k) and not r["evidence"].get(k):
                errors.append(["missing_evidence",name,k])
        if r["role"]!="unknown" and not r["evidence"].get("role"):
            errors.append(["missing_role_evidence",name])
        if any("tag:"+tag not in r["evidence"] for tag in r["tags"]):
            errors.append(["missing_tag_evidence",name])
    try:
        if read(out/"index.json")!=build_index(records):
            errors.append(["index","mismatch"])
    except (OSError,ValueError):
        errors.append(["index","missing_or_unreadable"])
    decisions=read(out/"decisions.json")
    if digest(out/"catalog.jsonl")!=read(out/"audit.json")["sources"].get("catalog_sha256"):
        errors.append(["catalog_changed","catalog.jsonl"])
    supplied={(p.name,digest(p)) for p in catalogs if p.is_file()}
    for entry in decisions.get("external_catalogs",[]):
        if (entry["name"],entry["sha256"]) not in supplied:
            errors.append(["external_catalog_changed_or_missing_use_--catalog",entry["name"]])
    for name,sha in decisions.get("controls",{}).items():
        source=inside(root,name)
        if not source.is_file() or digest(source)!=sha:
            errors.append(["control_changed",name])
    result={"integrity":"failed" if errors else "pass","entries":len(records),"verified_targets":len(verified),
            "catalog_sha256":digest(out/"catalog.jsonl"),"planned_without_copy":planned,
            "skipped":sum(r["action"]=="skipped" for r in records),"errors":errors}
    save(out/"verification.json",result)
    return result


def run(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    p=sub.add_parser("inspect",help="show runtime, case fields and contract")
    p.add_argument("--case",type=Path)
    p=sub.add_parser("build",help="snapshot, classify and copy to a separate output")
    p.add_argument("input",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--case",type=Path)
    p.add_argument("--case-id")
    p.add_argument("--rules",type=Path,default=DEFAULT_RULES)
    p.add_argument("--catalog",type=Path,action="append",default=[])
    p.add_argument("--edits",type=Path)
    p.add_argument("--refresh",action="store_true",help="ignore extraction cache")
    p.add_argument("--plan",action="store_true",help="no copies; still writes reports")
    p.add_argument("--witness",action="append",default=[],metavar="REL",help="read this excluded control solely as review evidence")
    p.add_argument("--exclude",action="append",default=[],metavar="REL",help="control file; no read")
    p.add_argument("--hold",action="append",default=[],metavar="REL",help="withhold before hashing; exact path")
    for cmd in ("recover","verify"):
        p=sub.add_parser(cmd)
        p.add_argument("input",type=Path)
        p.add_argument("out",type=Path)
        if cmd=="verify":
            p.add_argument("--catalog",type=Path,action="append",default=[],help="external catalog used to build")
        if cmd=="recover":
            p.add_argument("--path",action="append",default=[])
            p.add_argument("--restore-to",type=Path)
    p=sub.add_parser("undo",help="dry run unless --apply; managed copies only")
    p.add_argument("out",type=Path)
    p.add_argument("--apply",action="store_true")
    p=sub.add_parser("peek",help="show cited rows and extracted lines")
    p.add_argument("out",type=Path)
    p.add_argument("row",type=int,nargs="+")
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--start",type=int,default=1)
    p.add_argument("--count",type=int,default=10)
    p=sub.add_parser("reindex",help="rebuild the generated index from the catalog")
    p.add_argument("out",type=Path)
    p=sub.add_parser("queries",help="run a list of scoped searches")
    p.add_argument("out",type=Path)
    p.add_argument("requests",type=Path)
    p.add_argument("--work",type=Path)
    p.add_argument("--save",required=True)
    p=sub.add_parser("find")
    p.add_argument("out",type=Path)
    p.add_argument("query")
    p.add_argument("--work",type=Path,help="include cached lines")
    p.add_argument("--contains",action="store_true")
    p.add_argument("--field")
    p.add_argument("--role")
    p.add_argument("--tag")
    p.add_argument("--save",help="new JSON filename in output")
    p.add_argument("--limit",type=int,default=12)
    p=sub.add_parser("finish",help="merge actual case answers and check required fields")
    p.add_argument("out",type=Path)
    p.add_argument("--case",type=Path,required=True)
    p.add_argument("--answer",type=Path,required=True)
    p.add_argument("--exact",action="store_true",help="keep only detected contract keys and case_id")
    a=parser.parse_args(argv)
    if a.cmd=="inspect":
        info={"version":VERSION,"reader":READER,"python":sys.version.split()[0]}
        if a.case:
            c=read(a.case)
            info.update(case_id=c.get("case_id"),fields=list(c),contract=c.get("output_contract"),
                        inferred=list(spec(c.get("output_contract",{}))))
        emit(info)
        return 0
    if a.cmd=="build":
        build(a)
        return 0
    out=a.out.resolve()
    if a.out.is_symlink() or read(inside(out,"shelf.json")).get("tool")!="research-shelf":
        raise ValueError("expected a managed output")
    records=rows(inside(out,"catalog.jsonl"))
    if a.cmd=="verify":
        report=verify(a.input.resolve(),out,records,a.catalog)
        emit({**report,"errors":report["errors"][:10]})
        return int(bool(report["errors"]))
    if a.cmd=="reindex":
        target=inside(out,"index.json")
        old=digest(target) if target.is_file() else ""
        if not (out/"catalog.jsonl").is_file():
            raise ValueError("catalog missing")
        save(target,build_index(records))
        event={"action":"reindexed","path":"index.json","before":old,"sha256":digest(target),"rows":len(records)}
        journal(out,event)
        save(out/"verification.json",{"integrity":"pending","reason":"index rebuilt"})
        emit(event)
    if a.cmd=="peek":
        if not 1<=a.count<=100 or a.start<1:
            raise ValueError("start >= 1 and count in 1..100")
        for i in a.row:
            if i<1 or i>len(records):
                raise ValueError("unknown catalog row")
            r=records[i-1]
            doc={}
            if r["sha256"]:
                cache=cache_path(a.work,r)
                if cache.exists():
                    doc=read(cache)
                    if doc.get("sha256")!=r["sha256"]:
                        raise ValueError("cache mismatch")
            emit({"row":i,"path":r["path"],"sha256":r["sha256"],"issues":r["issues"],"role":r["role"],
                  "metadata":r["metadata"],"tags":r["tags"],"candidates":r["candidates"],"links":r["links"],
                  "lines":doc.get("lines",[])[a.start-1:a.start-1+a.count],"cached_lines":len(doc.get("lines",[]))})
    if a.cmd=="queries":
        target=inside(out,a.save)
        if target.exists() or not a.save.endswith(".json") or "/" in a.save:
            raise ValueError("choose a new JSON filename")
        results=batch_search(out,read(a.requests),a.work)
        save(target,results)
        emit([{"id":r["id"],"total":r["total"],"truncated":r["truncated"]} for r in results])
    if a.cmd=="find":
        if a.limit<1:
            raise ValueError("positive limit required")
        result=search(out,a.query,a.work,a.limit,a.role,a.tag,a.field,a.contains)
        if a.save:
            target=inside(out,a.save)
            if target.exists() or not a.save.endswith(".json") or "/" in a.save:
                raise ValueError("choose an unused JSON filename in output")
            save(target,result)
        emit(result)
    if a.cmd in {"recover","undo"}:
        if a.cmd=="recover":
            if read(out/"audit.json")["changes"]["mode"]=="plan":
                raise ValueError("cannot recover a plan")
            events=recover(a.input.resolve(),out,records,a.path,a.restore_to)
            save(out/"verification.json",{"integrity":"pending","reason":"check after recovery"})
        else:
            events=undo(out,a.apply)
            if a.apply and any(e["action"]=="withdrawn" for e in events):
                save(out/"verification.json",{"integrity":"pending","reason":"copies withdrawn"})
                for file in ("audit.json","result.json"):
                    doc=read(out/file)
                    doc.update(status="partial",pending="Withdrawn copies. Rebuild before use.")
                    save(out/file,doc)
        failures=[e for e in events if e["action"] not in {"reused","recovered","restored","eligible","absent","withdrawn"}]
        emit({"actions":counts(e["action"] for e in events),"problems":failures[:8]})
        return int(bool(failures))
    if a.cmd=="finish":
        check=read(out/"verification.json") if (out/"verification.json").is_file() else {}
        if check.get("integrity")=="pending" or check.get("catalog_sha256")!=digest(out/"catalog.jsonl"):
            emit({"errors":["verify current inventory, targets and index before finish"]})
            return 1
        if read(out/"audit.json")["sources"].get("case_sha256") not in (None,digest(a.case)):
            emit({"errors":["case changed since build"]})
            return 1
        answer=read(a.answer)
        if check.get("integrity")!="pass" and answer.get("status") not in ("partial","failed"):
            emit({"errors":["unresolved integrity failure; include partial or failed status and explain"]})
            return 1
        report=finish(out,read(a.case),answer,a.exact)
        emit(report)
        return int(bool(report["errors"]))
    return 0


if __name__=="__main__":
    try:
        sys.exit(run())
    except (OSError,ValueError,KeyError,TypeError,csv.Error) as exc:
        emit({"status":"failed","error":type(exc).__name__,"detail":str(exc)[:200]})
        sys.exit(2)
