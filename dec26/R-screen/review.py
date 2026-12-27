"""Local review workbench. Run python -B review.py --help from anywhere."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from compare import compare,glance,render
from contract import inspect_result
from screen import evaluate,groups,need,text,validate
from sources import collect,digest,find_lists,inventory,read,search

VERSION="1.0"
BASE=Path(__file__).resolve().parent


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def emit(x):
    print(json.dumps(x,ensure_ascii=False,allow_nan=False))


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+".part")
    tmp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+"\n",
                   encoding="utf-8",newline="\n")
    os.replace(tmp,path)


def fingerprint(path):
    result=hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda:src.read(1024*512),b""):
            result.update(block)
    return result.hexdigest()


def software():
    return {k:fingerprint(BASE/k) for k in
            ("review.py","sources.py","screen.py","compare.py","contract.py")}


def contract(case):
    keys=("output_contract","required_fields","result_schema")
    return {k:case[k] for k in keys if k in case}


def identity(case):
    return case.get("case_id",case.get("id"))


def brief(a):
    root=a.input.resolve()
    case=read(root/"case.json")
    print("Read case.json and task.md in full. Inventory only; no screening.")
    lists=list(find_lists(case))
    emit(dict(case_id=identity(case),keys=list(case),candidate_arrays=lists,
              paths=[str(f.relative_to(root)) for f in sorted(root.rglob("*")) if f.is_file()]))
    for key in ("task","question","research_question","objective","constraints","deliverables"):
        if key in case:
            emit({key:case[key]})
    emit(contract(case))


def stamp(root):
    return {str(p.relative_to(root)):fingerprint(p) for p in sorted(root.rglob("*"))
            if p.is_file() and p.resolve().is_relative_to(root)}


def guarded(work):
    locked=read(work/"locked.json")
    need(digest(locked["payload"])==locked["digest"],"Protocol changed. Amend in a new directory.")
    return locked["payload"]


def run_search(library,p,mapping):
    if p.get("mode")=="protocol" and p.get("pilot") is False:
        return dict(kind="not run",database="local pilot disabled",query=p["search"],misses=[])
    result=search(library,p["search"],mapping.get("extra",{}))
    result.update(intent=p["intent"],scope=p["scope"],kind="local pilot only" if p.get("mode")=="protocol" else "local retrieval",
                  policy="OR inside each list; AND across lists and fields groups. Screen every supplied record, including misses. Apply range and language criteria in screening.")
    return result


def freeze(a):
    w=a.work.resolve()
    root=a.input.resolve()
    need(not w.is_relative_to(root),"Keep work outside input")
    need(not (w/"locked.json").exists(),"Use a new work path for another freeze")
    case=read(root/"case.json")
    p=read(a.plan)
    need(identity(case) is not None,"Input identity missing. Resolve from task before using helpers.")
    p.setdefault("question",case.get("research_question",case.get("question")))
    mapping=read(a.map) if a.map else p.pop("map",{})
    validate(p)
    search({},p["search"],mapping.get("extra",{}))
    events=[]
    if a.amend:
        old=guarded(a.amend)
        need(text(a.reason) and old["plan"]["version"]!=p["version"],"Change version and supply --reason")
        need(identity(case)==old["case_id"],"Different case")
        changes=[k for k in set(p)|set(old["plan"]) if digest(p.get(k))!=digest(old["plan"].get(k))]
        if digest(mapping)!=digest(old["mapping"]):
            changes.append("map")
        events=old["amendments"]+[dict(previous=digest(old),previous_version=old["plan"]["version"],
                 changed=sorted(changes),at=now(),reason=a.reason,action="re-screen entire input")]
    payload=dict(case_id=identity(case),plan=p,mapping=mapping,frozen_utc=now(),amendments=events,
                 software=software(),version=VERSION)
    save(w/"locked.json",dict(payload=payload,digest=digest(payload)))
    # No study extraction, hit count or result-dependent criterion before this point.
    save(w/"location.json",dict(root=str(root)))
    library={} if p.get("mode")=="protocol" and p.get("pilot") is False else collect(root,case,mapping)
    started=now()
    run=run_search(library,p,mapping)
    ended=now()
    files=stamp(root)
    save(w/"index.json",library)
    save(w/"retrieval.json",run)
    save(w/"snapshot.json",dict(protocol=digest(payload),materials=files,library=digest(library),
                               retrieval=digest(run),started_utc=started,ended_utc=ended,
                               python=sys.version.split()[0],contract=contract(case)))
    (w/"read.txt").write_text("\n".join(inventory(library))+"\n",encoding="utf-8")
    save(w/"groups.json",groups(library))
    emit(dict(case_id=identity(case),version=p["version"],records=run.get("n_input","not indexed"),local_hits=run.get("n_hits","not run"),
              misses=run["misses"][:20],groups=len(groups(library)),
              issues=[[k,r["issue"]] for k,r in library.items() if r["issue"]][:15],
              review="read.txt + actual materials; confirm IDs, missed rows and full-text status"))


def recover(w,replay=False):
    frozen=guarded(w)
    snap=read(w/"snapshot.json")
    need(snap["protocol"]==digest(frozen) and frozen["software"]==software(),
         "Protocol or software differs. Use the frozen version or rerun in a new work directory.")
    library=read(w/"index.json")
    run=read(w/"retrieval.json")
    need(digest(library)==snap["library"] and digest(run)==snap["retrieval"],"Index or search changed")
    if replay:
        root=Path(read(w/"location.json")["root"])
        need(stamp(root)==snap["materials"],"Input files changed since freeze")
        case=read(root/"case.json")
        fresh=({} if frozen["plan"].get("mode")=="protocol" and frozen["plan"].get("pilot") is False
               else collect(root,case,frozen["mapping"]))
        need(digest(fresh)==snap["library"],"Material extraction changed")
        need(digest(run_search(fresh,frozen["plan"],frozen["mapping"]))==snap["retrieval"],"Retrieval changed")
        need(digest(contract(case))==digest(snap["contract"]),"Contract changed")
    return frozen,snap,library,run


def assemble(state,notes,changes):
    frozen,snap,library,run=state
    p=frozen["plan"]
    mode=p.get("mode","review")
    if mode=="protocol":
        need(not notes,"Protocol-only mode accepts no screening outcomes")
        matrix,flow,issues=[],dict(screened=False,indexed=run["kind"]!="not run"),[]
        if flow["indexed"]:
            flow["records"]=len(library)
            issues=[dict(id=k,kind="pilot_input",detail=r["issue"]) for k,r in library.items() if r["issue"]]
        comparisons={}
    else:
        matrix,flow,issues=evaluate(library,p,notes,run)
        comparisons=compare(matrix,p) if mode=="review" else {}
        if not library:
            issues.append(dict(id="corpus",kind="missing",detail="empty supplied set"))
        if mode=="review" and not flow["included"]:
            issues.append(dict(id="corpus",kind="uncertain",detail="no included evidence"))
    limitations=["Local records only. A hit is not eligibility. Rerun scope and timing are in the protocol.",
                 "Markers reflect reviewer judgments. Text matches do not establish scientific entailment."]
    if run.get("n_hits")==0:
        limitations.append("Zero local hits. Inspect spelling, fields, synonyms and missing records.")
    if p["basis"]=="supplied":
        limitations.append("Material-level decisions can rely on excerpts. Check source level before claiming full-text review.")
    if mode!="review":
        limitations.append("No synthesis in "+mode+" mode.")
    if mode=="review" and not any(c["all"]["n_units"] for c in comparisons.values()):
        limitations.append("No attributable direct evidence. Withhold directional inference.")
    status=("protocol_only" if mode=="protocol" else "partial" if issues else
            "screened" if mode=="screen" else "reviewed")
    return dict(case_id=frozen["case_id"],status=status,protocol=p,version=VERSION,
                lock=dict(digest=snap["protocol"],frozen_utc=frozen["frozen_utc"],
                          inputs=snap["materials"],python=snap["python"],software=frozen["software"],
                          mapping=frozen["mapping"]),
                search=(run if run["kind"]=="not run" else
                        dict(run,started_utc=snap["started_utc"],ended_utc=snap["ended_utc"])),
                flow=flow,matrix=matrix,comparisons=comparisons,issues=issues,limits=limitations,
                changes=frozen["amendments"]+changes)


def inspect(state,obj):
    errors,manual=inspect_result(state[0]["case_id"],state[1]["contract"],obj)
    emit(dict(structural_errors=errors[:12],manual=manual[:8]))
    need(not errors,"Revise required fields. Check scientific meaning and all prose requirements separately.")


def build(a):
    w=a.work
    state=recover(w,replay=bool(a.out))
    notes=read(a.notes) if a.notes else {}
    if not a.notes:
        need(state[0]["plan"].get("mode")=="protocol","Provide decisions by record ID")
    old=read(w/"current.json") if (w/"current.json").exists() else dict(notes={},changes=[])
    edits=sorted(k for k in old["notes"] if k not in notes or digest(notes[k])!=digest(old["notes"][k]))
    added=sorted(set(notes)-set(old["notes"]))
    changes=old["changes"]
    if edits or added:
        need(not edits or text(a.reason),"Changed prior decisions. Supply --reason.")
        changes=changes+[dict(at=now(),by=state[0]["plan"]["reviewer"],modified=edits,added=added,
                         reason=a.reason or "initial judgments on listed records",decisions=digest(notes))]
    evidence=assemble(state,notes,changes)
    if edits or added:
        save(w/"history"/(str(len(changes))+".json"),notes)
    save(w/"current.json",dict(notes=notes,changes=changes))
    save(w/"evidence.json",evidence)
    (w/"readout.md").write_text("\n".join(glance(evidence))+"\n",encoding="utf-8")
    emit(dict(status=evidence["status"],flow=evidence["flow"],issues=evidence["issues"][:6],
              profiles={k:[s["all"]["pattern"],s["restricted"]["pattern"]]
                        for k,s in evidence["comparisons"].items()}))
    need(bool(a.answer)==bool(a.out),"Use --answer and --out together")
    if a.answer:
        spec=read(a.answer)
        result=render(evidence,spec)
        inspect(state,result)
        save(a.out,result)
        save(w/"delivered.json",dict(spec=spec,evidence=digest(evidence),result=digest(result)))
        print("Wrote",a.out)


def verify(a):
    w=a.work
    state=recover(w,replay=True)
    evidence=read(w/"evidence.json")
    current=read(w/"current.json")
    need(digest(assemble(state,current["notes"],current["changes"]))==digest(evidence),
         "Evidence differs from replay")
    for i,change in enumerate(current["changes"],1):
        need(digest(read(w/"history"/(str(i)+".json")))==change["decisions"],
             "A historical decision snapshot changed")
    if a.result:
        result=read(a.result)
        inspect(state,result)
        if (w/"delivered.json").exists() and not a.external:
            copy=read(w/"delivered.json")
            need(digest(evidence)==copy["evidence"] and
                 digest(render(evidence,copy["spec"]))==digest(result)==copy["result"],
                 "Result differs from current evidence or projection; rebuild or check --external")
    print("Replay matched. Inspect original pages, meaning, uncertainty and deliverables manually.")


def check(a):
    case=read(a.input/"case.json")
    result=read(a.result)
    errors,manual=inspect_result(identity(case),contract(case),result)
    emit(dict(structural_errors=errors[:16],manual=manual[:8]))
    need(not errors,"Revise required fields, then check scientific meaning and prose requirements.")
    print("Structure inspected only. Check all references against original materials.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="op",required=True)
    b=sub.add_parser("brief",help="Inventory and original output contract")
    b.add_argument("input",type=Path)
    f=sub.add_parser("freeze",help="Lock protocol first, then index, run and log the local search")
    for key in ("input","plan","work"):
        f.add_argument(key,type=Path)
    f.add_argument("--map",type=Path)
    f.add_argument("--amend",type=Path)
    f.add_argument("--reason")
    r=sub.add_parser("build",help="Screen, extract, compare and optionally fill original fields")
    r.add_argument("work",type=Path)
    r.add_argument("notes",nargs="?",type=Path)
    r.add_argument("--answer",type=Path)
    r.add_argument("--out",type=Path)
    r.add_argument("--reason")
    v=sub.add_parser("verify",help="Replay from originals and inspect a result if supplied")
    v.add_argument("work",type=Path)
    v.add_argument("result",type=Path,nargs="?")
    v.add_argument("--external",action="store_true",help="Structure check for independently written JSON")
    c=sub.add_parser("check",help="Inspect a standalone result against the original contract")
    c.add_argument("input",type=Path)
    c.add_argument("result",type=Path)
    a=parser.parse_args()
    {"brief":brief,"freeze":freeze,"build":build,"verify":verify,"check":check}[a.op](a)


if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,OSError,TypeError,IndexError) as exc:
        sys.exit(f"Review stopped: {exc}")
