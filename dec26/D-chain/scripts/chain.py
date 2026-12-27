"""Offline single-process CLI for auditable table analysis."""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import sqlite3
import sys
import time

sys.dont_write_bytecode=True
for var in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS","BLIS_NUM_THREADS","VECLIB_MAXIMUM_THREADS"):
    os.environ[var]="1"

from tables import Stop, DB, candidates, digest, dump, inspect, local, query, read_json, require
from prepare import prepare
from analysis_steps import analyse
from delivery import bind, contract_fields, report, synthesize

VERSION="1.0.0"
CODE=["chain.py","tables.py","prepare.py","analysis_steps.py","figures.py","delivery.py","model.py","verify.py"]
PLAN={"source","basis","documents","case_id","read","expect","mirror","key","duplicates","join",
      "unit","group","levels","paired","numbers","compare","correlate","independence","model",
      "plots","queries","bindings","required_fields","required_files","limitations"}


def versions():
    info=dict(chain=VERSION,python=platform.python_version(),sqlite=sqlite3.sqlite_version)
    for name in ("numpy","scipy","matplotlib"):
        try:
            info[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            info[name]="not installed"
    return info


def failure(ex):
    if isinstance(ex,Stop):
        return dict(kind=ex.kind,message=str(ex),**ex.details)
    if isinstance(ex,FileNotFoundError):
        return dict(kind="missing",message="File not found",source=Path(ex.filename).name)
    if isinstance(ex,PermissionError):
        return dict(kind="runtime",message="Permission denied",source=Path(ex.filename).name)
    if isinstance(ex,(UnicodeError,sqlite3.Error,json.JSONDecodeError,KeyError)):
        return dict(kind="input_error",message=type(ex).__name__+" "+str(ex))
    return dict(kind="runtime",message=type(ex).__name__+" "+str(ex))


def save_checkpoint(out,r):
    tmp=out/"result.next"
    for delay in (.03,.1,.3,0):
        try:
            dump(tmp,r)
            tmp.replace(out/"result.json")
            return
        except PermissionError:
            if not delay:
                raise
            time.sleep(delay)


def capture(root,out,plan,r):
    files=["case.json","task.md"] if (root/"case.json").is_file() or "case_id" not in plan else []
    files.extend(plan.get("documents",[]))
    files.extend(x["source"] for x in plan.get("queries",[]) if (root/x["source"]).is_file())
    for obj in (plan,plan.get("join",{}),plan.get("mirror",{})):
        if "source" in obj:
            files.append(obj["source"].partition("::")[0])
    for rel in dict.fromkeys(files):
        src=local(root,rel)
        if src.suffix.lower() in DB:
            require(not any(Path(str(src)+s).exists() for s in ("-wal","-journal")),
                    "Supply a consistent closed database snapshot",source=rel)
        dest=out/"repro/input"/rel
        require(".." not in Path(rel).parts,"Use canonical source paths")
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(src,dest)
        sha=digest(dest)
        require(sha==digest(src),"Source changed during capture",source=rel)
        r["sources"].append(dict(file=rel,sha256=sha,bytes=dest.stat().st_size,snapshot="repro/input/"+rel))


def instruction(out,extension):
    suffix=" --extension repro/extend.py" if extension else ""
    text=("# 从交付目录重算\n\n先核对代码和材料，切换到本目录。使用与 result.json 相同的 Python 和包版本。"
          "在相邻的全新目录写入结果。\n\n"
          "    python -B repro/code/chain.py run repro/input repro/plan.json ../rerun"+suffix+"\n"
          "    python -B repro/code/chain.py verify ../rerun --against .\n\n"
          "若状态为 blocked 或 failed，先按 issues 修复输入。部分产物不能作为完整结论。\n")
    (out/"reproduce.md").write_text(text,encoding="utf-8",newline="\n")


def run(root,plan_path,out,extension=None):
    require(not out.is_relative_to(root) and not root.is_relative_to(out),
            "Keep input and output directories separate")
    require(not out.exists() or (out.is_dir() and not any(out.iterdir())),
            "Use a fresh output directory; existing results are preserved")
    out.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    def event(stage,**kw):
        entry=dict(stage=stage,utc=datetime.now(timezone.utc).isoformat(),elapsed_s=round(time.monotonic()-started,6),**kw)
        with (out/"events.jsonl").open("a",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(entry,ensure_ascii=False,allow_nan=False)+"\n")
    r=dict(case_id=None,status="partial",versions=versions(),sources=[],tables={},quality={},
           figures=[],issues=[],uncertainty=["仅描述材料所覆盖的样本。观察差异与相关性不能证明因果。缺测可能造成选择偏差。"],
           evidence={"events":"events.jsonl","code":"repro/code","manifest":"manifest.json","report":"report.md"})
    plan,case={},{}
    event("start",version=VERSION)
    save_checkpoint(out,r)
    def problem(ex,stage):
        detail=failure(ex)
        detail["stage"]=stage
        r["issues"].append(detail)
        event("exception",detail=detail)
    try:
        stage="snapshot"
        repro=out/"repro"
        (repro/"code").mkdir(parents=True)
        (repro/"input").mkdir()
        for name in CODE:
            shutil.copyfile(Path(__file__).with_name(name),repro/"code"/name)
        if extension:
            require(not extension.is_relative_to(root),"Never execute a program from the input directory")
            shutil.copyfile(extension,repro/"extend.py")
        instruction(out,extension)
        if (root/"case.json").is_file():
            item=read_json(root/"case.json")
            require(isinstance(item,dict) and item.get("case_id") is not None,"case.json needs case_id")
            case=item
            r["case_id"]=case["case_id"]
        shutil.copyfile(plan_path,repro/"plan.json")
        item=read_json(repro/"plan.json")
        require(isinstance(item,dict),"Expected JSON plan object")
        plan=item
        if not case:
            r["case_id"]=plan.get("case_id")
        if case or "case_id" in plan:
            require(type(r["case_id"]) in (str,int) and str(r["case_id"]).strip(),
                    "Case identity is missing or invalid")
        require(not set(plan)-PLAN,"Unknown plan keys",keys=sorted(set(plan)-PLAN))
        require(isinstance(plan.get("basis"),str) and plan["basis"].strip(),
                "Cite the task, field dictionary and analysis unit in basis")
        require("source" in plan and "unit" in plan,"Specify source and analysis unit")
        require(not case or "case_id" not in plan or case["case_id"]==plan["case_id"],"Case ID mismatch")
        r["basis"]=plan["basis"]
        require(isinstance(plan.get("limitations",[]),list),"limitations must be a list")
        r["uncertainty"].extend(plan.get("limitations",[]))
        capture(root,out,plan,r)
        if case:
            require(case==read_json(repro/"input/case.json"),"Case changed during capture")
        event("snapshot",sources=r["sources"],plan_sha256=digest(repro/"plan.json"))
        save_checkpoint(out,r)
        require(r["case_id"] is not None,"Missing case identity")
        stage="prepare"
        ctx=prepare(repro/"input",plan,out,event,r)
        ctx["case"]=case
        r["evidence"].update(raw="raw.csv",clean="clean.csv",profile="profile.json",
                             unit_values="units.csv",lineage="lineage.csv")
        save_checkpoint(out,r)
        stage="analysis"
        analyse(ctx,r,event)
        r["summary"]=synthesize(r)
        save_checkpoint(out,r)
        if "queries" in plan:
            r["queries"]=[]
            for i,q in enumerate(plan["queries"],1):
                item={"request":q}
                try:
                    item.update(query(ctx["root"],out,q,i))
                    if item["status"]!="ok":
                        r["issues"].append(dict(kind="review",message="Query returned no rows or NULL",
                                                query=i,details=item["status"]))
                    event("query",index=i,status=item["status"],rows=item["rows"],sql=q["sql"])
                except Exception as ex:
                    problem(ex,"query."+str(i))
                    item.update(status="failed",error=failure(ex))
                r["queries"].append(item)
        if "model" in plan:
            try:
                from model import fit
                fit(ctx,r)
                event("model",mode=r["model"]["mode"],complete=r["model"]["complete"])
            except Exception as ex:
                problem(ex,"model")
        try:
            from figures import draw
            draw(ctx,r,event)
        except Exception as ex:
            problem(ex,"figures")
        r["summary"]=synthesize(r)
        if extension:
            save_checkpoint(out,r)
            stage="extension"
            custom=runpy.run_path(str(repro/"extend.py"))["extend"](ctx,r,event)
            require(isinstance(custom,dict) and not set(custom).intersection(r),
                    "Extension returns new, non-colliding sections only")
            json.dumps(custom,allow_nan=False)
            r.update(custom)
            event("extension",fields=list(custom))
        if not ctx["rules"] and not extension:
            r["issues"].append(dict(kind="review",message="No numeric analysis or case-specific extension"))
    except Exception as ex:
        problem(ex,stage)
        if "statistics" not in r:
            r["status"]="blocked" if isinstance(ex,Stop) or isinstance(ex,FileNotFoundError) else "failed"
    r.setdefault("summary",synthesize(r))
    try:
        bind(r,case,plan,out)
    except Exception as ex:
        problem(ex,"contract")
    if r["status"]=="partial" and not r["issues"]:
        r["status"]="ok"
    event("finish",status=r["status"],issues=len(r["issues"]))
    report(r,out)
    save_checkpoint(out,r)
    manifest={p.relative_to(out).as_posix():digest(p) for p in sorted(out.rglob("*"))
              if p.is_file() and p!=out/"manifest.json"}
    dump(out/"manifest.json",manifest)
    print(json.dumps(dict(case_id=r["case_id"],status=r["status"],summary=r["summary"],
                          issues=r["issues"][:4]),ensure_ascii=False))
    return {"ok":0,"partial":2,"blocked":3,"failed":4}[r["status"]]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    check=sub.add_parser("inspect")
    check.add_argument("input",type=Path)
    check.add_argument("inventory",type=Path)
    check.add_argument("--plan",type=Path)
    job=sub.add_parser("run")
    job.add_argument("input",type=Path)
    job.add_argument("plan",type=Path)
    job.add_argument("output",type=Path)
    job.add_argument("--extension",type=Path)
    audit=sub.add_parser("verify")
    audit.add_argument("output",type=Path)
    audit.add_argument("--against",type=Path)
    args=parser.parse_args()
    if args.cmd=="inspect":
        root=args.input.resolve()
        require(root.is_dir(),"Missing material directory")
        require(not args.inventory.resolve().is_relative_to(root),"Write inventory outside materials")
        options=read_json(args.plan) if args.plan else {}
        info=inspect(root,options.get("read"))
        if args.plan:
            info["candidate_checks"]=candidates(info,options)
            print(json.dumps(dict(candidates=info["candidate_checks"][:15]),ensure_ascii=False))
        if (root/"case.json").exists():
            case=read_json(root/"case.json")
            info.update(case_id=case.get("case_id"),case_keys=list(case),
                        contract=contract_fields(case.get("output_contract",{})))
        args.inventory.parent.mkdir(parents=True,exist_ok=True)
        dump(args.inventory,info)
        print(json.dumps(dict(files=len(info["files"]),tables=[
            [v["source"],v["rows"],v["columns"][:15]] for v in info["tables"][:25]],
            issues=info["issues"][:5]),ensure_ascii=False))
        return 0
    if args.cmd=="run":
        return run(args.input.resolve(),args.plan.resolve(),args.output.resolve(),
                   args.extension.resolve() if args.extension else None)
    from verify import verify
    return verify(args.output.resolve(),args.against.resolve() if args.against else None)


if __name__=="__main__":
    try:
        sys.exit(main())
    except Exception as ex:
        print(json.dumps(failure(ex),ensure_ascii=False),file=sys.stderr)
        sys.exit(4)
