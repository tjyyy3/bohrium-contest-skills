"""UnitPlot. Inspect first, then build in an empty directory or verify an existing run."""
import argparse
import csv
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from collections import Counter

sys.dont_write_bytecode=True
for key in ["OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"]:
    os.environ[key]="1"
os.environ["MPLBACKEND"]="Agg"

from model import compute
from report import caption, outcome
from source import Data, check_keys, digest, fail, inspect, load, mirror_check, rows_from, write_csv, write_json

VERSION="1.0.0"
CODE=["chart.py","draw.py","source.py","proof.py","model.py","report.py"]


def contract_names(contract):
    if not contract:
        return []
    if isinstance(contract,dict):
        if isinstance(contract.get("properties"),dict):
            return list(dict.fromkeys([*contract["properties"],*contract.get("required",[])]))
        for k in ("fields","required_fields","output_fields","required"):
            if k in contract:
                return contract_names(contract[k])
        if "type" in contract and "description" in contract:
            return None
        return list(contract)
    if isinstance(contract,list):
        keys=[v if isinstance(v,str) else v.get("name",v.get("key",v.get("field"))) if isinstance(v,dict) else None
              for v in contract]
        return keys if all(isinstance(k,str) and k.strip() for k in keys) else None
    return None


def coverage(case,result,declared=None):
    names=contract_names(case.get("output_contract"))
    if names is None and not declared:
        return dict(checked=[],missing=[],unresolved=True)
    fields=list(dict.fromkeys([*(names or []),*(declared or [])]))
    return dict(checked=fields,missing=[k for k in fields if k not in result or result[k] is None or result[k]==""],
                unresolved=False)


def versions():
    ver=dict(unitplot=VERSION,python=sys.version.split()[0],sqlite=sqlite3.sqlite_version)
    for key in ["numpy","matplotlib","Pillow","scipy","fonttools"]:
        try:
            ver[key]=importlib.metadata.version(key)
        except importlib.metadata.PackageNotFoundError:
            continue
    return ver


def checkpoint(folder,r,case,p,provisional=True):
    r["contract_check"]=coverage(case,r,p.get("case_fields"))
    cc=r["contract_check"]
    if provisional:
        r["status"]="partial"
    elif r["failures"] or cc["missing"] or cc["unresolved"] or r.get("needs_review"):
        r["status"]="partial" if r["main_result"] else "failed"
    else:
        r["status"]="ok"
    write_json(folder/"result.json",r)


def build(args):
    folder=Path(args.out)
    folder.mkdir(parents=True,exist_ok=True)
    if any(folder.iterdir()):
        fail("Use a new or empty --out directory. Previous work was left intact.")
    r=dict(case_id="unspecified",status="partial",main_result=[],failures=[],sources=[],
           uncertainty=["Descriptive analysis only. Check study design, scale and independence before inference."],
           changes=[],quality={},versions=versions())
    stage="case"
    try:
        case=load(args.case) if args.case else {}
        r["case_id"]=case.get("case_id",r["case_id"])
        p=load(args.plan)
        check_keys(p,"source source_note case_id analysis_unit key id fields delimiter encoding table "
                   "missing duplicates replicates style figures case_fields","plan")
        if args.case and not case.get("case_id") and case.get("case_id")!=0:
            fail("Original case_id is required")
        if args.case and "case_id" in p and case["case_id"]!=p["case_id"]:
            fail("case_id mismatch")
        r["case_id"]=case["case_id"] if args.case else p["case_id"]
        if not p["analysis_unit"].strip() or not p["source_note"].strip() or not p["figures"]:
            fail("Provide analysis_unit, source_note and figures")
        if p.get("replicates","error") not in ("mean","error"):
            fail("replicates must be error or mean")
        names=[f["id"] for f in p["figures"]]
        if (len({s.lower() for s in names})!=len(names) or any(not re.fullmatch(
                r"[a-zA-Z][A-Za-z0-9_-]{0,47}",s) or s.lower()=="reproduce" for s in names)):
            fail("Use unique short figure ids starting with a letter, excluding reproduce")
        stage="source"
        source=Path(args.plan).resolve().parent/p["source"]
        d=Data(source,p)
        r["sources"]=[dict(d.info,description=p["source_note"],snapshot="reproduce/"+source.name)]
        r["changes"]=[dict(rules="reproduce/plan.json",analysis_unit=p["analysis_unit"],
                          duplicates=p.get("duplicates","keep"),replicates=p.get("replicates","error"),
                          events="issues.csv",lineage="Each figure: elements.csv → marks.csv / units.csv → snapshot")]
        stage="reproducibility"
        repro=folder/"reproduce"
        repro.mkdir()
        if source.name.lower() in CODE+["case.json","plan.json","answers.json"]:
            fail("Rename the data snapshot to avoid a reproduction filename collision")
        shutil.copyfile(source,repro/source.name)
        for script in CODE:
            shutil.copyfile(Path(__file__).with_name(script),repro/script)
        write_json(repro/"plan.json",dict(p,source=source.name))
        cmd="python reproduce/chart.py build reproduce/plan.json --out rerun"
        if args.case:
            write_json(repro/"case.json",{k:case[k] for k in ("case_id","output_contract") if k in case})
            r["case_sha256"]=digest(args.case)
            cmd+=" --case reproduce/case.json"
        if args.answers:
            answers=load(args.answers)
            if not isinstance(answers,dict) or set(answers)&(set(r)|{"contract_check","needs_review","reproduce"}):
                fail("Answer fields must be a JSON object, separate from generated fields")
            write_json(repro/"answers.json",answers)
            r.update(answers)
            cmd+=" --answers reproduce/answers.json"
        r["reproduce"]=cmd
        write_json(folder/"versions.json",r["versions"])
        checkpoint(folder,r,case,p)
        journal=[]
        for f in p["figures"]:
            name=f["id"]
            try:
                from draw import render
                rr=compute(d,f)
                target=folder/name
                audit=render(target,rr,f,p.get("style",{}))
                events=[q for q in d.issues if q["figure"] in ("source",name)]
                (target/"caption.txt").write_text(caption(p,f,rr,d.info,events),encoding="utf-8",newline="\n")
                r["main_result"].append(outcome(rr,f,audit))
                r["uncertainty"].extend(name+": "+z for z in rr["warnings"])
                journal.append(dict(figure=name,state="verified",units=len(rr["units"]),marks=len(rr["marks"])))
            except Exception as exc:
                err=dict(figure=name,stage="analysis_or_render",error=type(exc).__name__,detail=str(exc))
                r["failures"].append(err)
                journal.append(dict(err,state="not_verified"))
            write_json(folder/"run.json",journal)
            write_csv(folder/"issues.csv",d.issues,["figure","record","issue","action"])
            r["quality"]=dict(events=Counter(q["issue"] for q in d.issues),requested=len(names),
                              verified=len(r["main_result"]),journal="run.json")
            r["needs_review"]=sorted(set(q["issue"] for q in d.issues)-
                                     {"missing","exact_repeat","missing_category"})
            checkpoint(folder,r,case,p)
        checkpoint(folder,r,case,p,False)
        tracked={path.relative_to(folder).as_posix():digest(path) for path in sorted(folder.rglob("*"))
                 if path.is_file() and path.name!="result.json"}
        write_json(folder/"checksums.json",tracked)
    except Exception as exc:
        r["status"]="missing_materials" if isinstance(exc,FileNotFoundError) else "failed"
        r["failures"].append(dict(stage=stage,error=type(exc).__name__,detail=str(exc)))
        write_json(folder/"result.json",r)
    return {k:r[k] for k in ("case_id","status","failures","quality","contract_check") if k in r}


def csv_rows(file):
    with file.open(encoding="utf-8",newline="") as f:
        return list(csv.DictReader(f))


def match_csv(file,rows):
    expected=[{k:str(v) if v is not None else "" for k,v in row.items()} for row in rows]
    if csv_rows(file)!=expected:
        fail(f"{file.name}: records differ from recomputation")


def verify(args):
    from proof import check_files
    root=Path(args.directory)
    r=load(root/"result.json")
    rep=root/"reproduce"
    p=load(rep/"plan.json")
    case=load(args.case) if args.case else (load(rep/"case.json") if (rep/"case.json").exists() else p)
    if r["case_id"]!=case["case_id"]:
        fail("case_id differs from source")
    cc=coverage(case,r,p.get("case_fields"))
    d=Data(rep/p["source"],p)
    if r["sources"][0]["sha256"]!=d.info["sha256"]:
        fail("Snapshot digest mismatch")
    figures={a["id"]:a for a in r["main_result"]}
    if list(figures)!=[f["id"] for f in p["figures"]] or r["failures"]:
        fail("Some figures failed or are absent. Check result.json before delivery.")
    counts={}
    for f in p["figures"]:
        name=f["id"]
        directory=root/name
        rr=compute(d,f)
        match_csv(directory/"marks.csv",rr["marks"])
        match_csv(directory/"units.csv",rr["units"])
        item=figures[name]
        for key in ("values","series","plotted_range","question","choice","interval"):
            if outcome(rr,f,{}).get(key)!=item.get(key):
                fail(f"{name}: {key} in result.json differs from source")
        elem=csv_rows(directory/"elements.csv")
        for row in elem:
            ref=row["source"]
            if ref=="reference":
                if float(row["y"])!=f["reference"]["value"]:
                    fail("Reference mismatch")
                continue
            m=rr["marks" if ref.startswith("m") else "units"][int(ref[1:])-1]
            y=float(row["y"])
            if row["layer"]=="interval":
                expected=m["low" if row["op"]=="M" else "high"]
            elif row["layer"]=="box":
                if rr["kind"]=="correlation":
                    continue
                expected=m["y"] if y!=0 else 0
            else:
                expected=m["y"]
            if y!=expected:
                fail(f"{name}: {ref} did not produce plotted y")
            if rr["kind"] in ("scatter","trend") and float(row["x"])!=m["x"]:
                fail(f"{name}: {ref} did not produce plotted x")
        counts[name]=check_files(directory,load(directory/"axes.json"),elem)["checked_coordinates"]
    match_csv(root/"issues.csv",d.issues)
    manifest=load(root/"checksums.json")
    for fn,sha in manifest.items():
        if digest(root/fn)!=sha:
            fail("Changed artifact: "+fn)
    return dict(status="ok" if not cc["missing"] and not cc["unresolved"] and r["status"]=="ok" else "partial",
                case_id=r["case_id"],contract_check=cc,files=len(manifest),coordinates=counts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    view=sub.add_parser("inspect",help="Field profile, optional case key names. No semantic inference.")
    view.add_argument("source")
    view.add_argument("--table")
    view.add_argument("--delimiter")
    view.add_argument("--encoding",default="utf-8-sig")
    view.add_argument("--case")
    mirror=sub.add_parser("mirror",help="Compare same-named columns as multisets, preserving duplicate counts")
    mirror.add_argument("left")
    mirror.add_argument("right")
    mirror.add_argument("--left-table")
    mirror.add_argument("--right-table")
    mirror.add_argument("--fields",nargs="+")
    mirror.add_argument("--numeric",nargs="+",default=[])
    go=sub.add_parser("build",help="Render in an empty directory")
    go.add_argument("plan")
    go.add_argument("--out",required=True)
    go.add_argument("--case")
    go.add_argument("--answers")
    test=sub.add_parser("verify",help="Recompute and read back a run")
    test.add_argument("directory")
    test.add_argument("--case")
    args=parser.parse_args()
    if args.cmd=="build":
        return build(args)
    if args.cmd=="verify":
        return verify(args)
    if args.cmd=="inspect":
        summary=inspect(args.source,args.table,args.delimiter,args.encoding)
        if args.case:
            c=load(args.case)
            summary.update(case_id=c.get("case_id"),case_keys=list(c),
                           contract_fields=contract_names(c.get("output_contract")))
        return summary
    a,t1=rows_from(args.left,args.left_table)
    b,t2=rows_from(args.right,args.right_table)
    if not args.fields and set(a["columns"])!=set(b["columns"]):
        fail("Columns differ. Declare common --fields or reconcile schemas first.")
    report=mirror_check(t1,t2,args.fields or a["columns"],args.numeric)
    report.update(status="ok" if report["equal"] else "different",sources=[a,b])
    return report


if __name__=="__main__":
    try:
        message=main()
        print(json.dumps(message,indent=2,ensure_ascii=False,allow_nan=False))
    except Exception as exc:
        print(json.dumps({"status":"failed","error":type(exc).__name__,"detail":str(exc)},ensure_ascii=False))
        sys.exit(2)
    sys.exit(0 if message.get("status","ok")=="ok" else 2)
