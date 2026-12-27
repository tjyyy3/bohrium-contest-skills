"""Local entry point. Run with python stats.py --help."""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import sys
import time
import warnings

sys.dont_write_bytecode = True
for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","BLIS_NUM_THREADS",
            "NUMEXPR_NUM_THREADS","VECLIB_MAXIMUM_THREADS"):
    os.environ[key] = "1"

from tables import Stop, compare, digest, lines, preview, read_json, read_source, write

VERSION = "1.0"
MODULES = ["stats.py","tables.py","prepare.py","methods.py","report.py","figures.py","review.py"]


def analyze(plan, rows, meta, dest, plot):
    from methods import diagnose, infer, influence
    from prepare import validate, clean, assemble
    from report import conclusion, render

    validate(plan,meta["columns"])
    records, kept, qc, blockers, notes = clean(plan,rows)
    lines(dest/"clean.jsonl",records)
    write(dest/"quality.json",qc)
    units, series, flow = assemble(plan,kept,blockers,notes)
    lines(dest/"units.jsonl",units)
    diagnostic, sens = {}, {}
    estimate = None
    method = plan.get("method","describe")
    if series and all(series.values()):
        diagnostic = diagnose(series,plan["design"])
        if plan["design"] == "paired":
            sens["difference"] = influence([r["delta"] for r in units if r["included"]])
        else:
            sens = {k:influence(v) for k,v in series.items()}
        if method != "describe" and not blockers:
            try:
                estimate = infer(plan,series,diagnostic,notes)
            except Stop as e:
                blockers.append(str(e))
    if not estimate and method != "describe" and not blockers:
        blockers.append("Requested comparison unavailable. Check unit mapping.")
    selected = {k:plan[k] for k in ("value","x","group","levels","design","unit_id") if k in plan}
    counts = {k:qc[k] for k in ("read","retained","removed_exact")}
    if flow:
        counts.update(identified=flow["identified"],included=flow["included"])
    changes = {"counts":counts, "copies":"quality.json#copies", "record_rules":"plan.json",
               "cell_issues":"clean.jsonl", "units":"units.jsonl", "flag_deletions":0}
    if estimate:
        text = conclusion(plan,estimate)
    elif blockers:
        text = "仅作数据核对，暂停目标推断。未解决的键冲突或分组错误会影响描述量。"
    else:
        text = "已完成指定口径的描述统计，未要求推断。"
        if plan.get("value"):
            fld = plan["value"]
            d = qc["retained_fields"][fld]
            if d["n"]:
                text += f"记录层 {fld} 的有效值 {d['n']} 个，中位数 {d['median']:.5g} {d['unit']}。"
    obj = {"case_id":plan["case_id"], "status":"partial" if blockers else "ok",
           "summary":text, "variables":selected, "method":method, "changes":changes,
           "sources":[meta], "blockers":blockers, "uncertainty":notes, "flow":flow, "diagnostics":diagnostic,
           "sensitivity":sens, "evidence":{"snapshot":"raw.jsonl","fields":"quality.json",
                                         "report":"report.md","runtime":"manifest.json"}}
    if estimate:
        obj["estimate"] = estimate
    notes.append("样本代表性和缺失机制需要外部证据。")
    if plot:
        try:
            from figures import draw
            obj["plot"] = draw(dest,plan,series,units,kept,obj)
        except (ImportError,ValueError,OSError,RuntimeError) as e:
            obj["plot"] = {"status":"run_failed","reason":f"{type(e).__name__}: {e}"}
        if obj["plot"]["status"]!="rendered":
            obj["status"] = "partial"
            notes.append("Requested plot unavailable. " + obj["plot"]["reason"])
    else:
        obj["plot"] = {"status":"not_requested"}
    (dest/"report.md").write_text(render(plan,obj,qc,flow,sens,diagnostic),encoding="utf-8")
    return obj


def short(obj):
    return {k:v for k,v in obj.items() if k not in {"sensitivity","diagnostics","flow"}}


def snapshot(root):
    from review import read_lines
    m = read_json(root/"manifest.json")
    for name in ["plan.json","source.json","raw.jsonl"]:
        if digest(root/name)!=m["files"].get(name):
            raise Stop(f"Changed snapshot member {name}. Resolve source before replay.")
    meta = read_json(root/"source.json")
    data = [x["raw"] for x in read_lines(root/"raw.jsonl")]
    if len(data)!=meta["rows"]:
        raise Stop("Incomplete snapshot.")
    return meta,data


def run_case(plan_path, dest, case_path=None, plot=True, replay=False):
    start = time.perf_counter()
    dest = Path(dest)
    dest.mkdir(parents=True,exist_ok=False)
    plan_path = Path(plan_path)
    summary = {"status":"partial","blockers":["Analysis not finished."],"sources":[]}
    log = {"version":VERSION, "python":platform.python_version(), "sqlite":sqlite3.sqlite_version,
           "threads":1,"plot_requested":plot,"rerun":"python code/stats.py replay . --out rerun" +
           ("" if plot else " --no-plot")}
    write(dest/"result.json",summary)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always",RuntimeWarning)
        try:
            if case_path:
                case = read_json(case_path)
                if not isinstance(case,dict) or case.get("case_id") in (None,""):
                    raise Stop("Read the original case_id first.")
                summary["case_id"] = case["case_id"]
                log["case_sha256"] = digest(Path(case_path))
            p = read_json(plan_path)
            if not isinstance(p,dict):
                raise Stop("Plan must be an object.")
            if case_path:
                if p.get("case_id",case["case_id"]) != case["case_id"]:
                    raise Stop("case_id mismatch. Check plan and source.")
                p["case_id"] = case["case_id"]
            if not isinstance(p.get("case_id"),(str,int)) or p["case_id"]=="":
                raise Stop("Supply case_id in the plan or via --case.")
            summary["case_id"] = p["case_id"]
            write(dest/"plan.json",p)
            write(dest/"result.json",summary)
            if not p.get("source"):
                raise Stop("No source file supplied.","missing_material")
            if replay:
                meta, rows = snapshot(plan_path.parent)
                log["replayed_from_snapshot"] = digest(plan_path.parent/"raw.jsonl")
            else:
                meta, rows = read_source(plan_path.parent/p["source"], p.get("table"))
            summary["sources"] = [meta]
            lines(dest/"raw.jsonl",({"row":i,"raw":r} for i,r in enumerate(rows,1)))
            write(dest/"source.json",meta)
            import numpy as np
            import scipy
            log.update(numpy=np.__version__,scipy=scipy.__version__)
            with np.errstate(over="raise",invalid="raise",divide="raise"):
                result = analyze(p,rows,meta,dest,plot)
            if caught:
                result["uncertainty"].append("Inspect runtime warnings in manifest.json.")
                result["status"] = "partial"
            write(dest/"analysis.json",result)
            summary = short(result)
        except (Stop, OSError, ImportError, csv.Error, sqlite3.Error, ValueError, KeyError,
                TypeError, ArithmeticError, RuntimeError) as e:
            status = (e.status if isinstance(e,Stop) else "missing_material" if isinstance(e,FileNotFoundError)
                      else "undetermined" if isinstance(e,(json.JSONDecodeError,UnicodeError,csv.Error))
                      else "run_failed")
            summary.update(status=status,blockers=[f"{type(e).__name__}: {e}"],
                           uncertainty=["No valid inference from this run."],
                           changes=["Stopped. Correct the input or environment and use a new output directory."])
    log["warnings"] = list(dict.fromkeys(str(w.message) for w in caught))
    log["analysis_status"] = summary["status"]
    if case_path:
        summary["contract_review"] = "Map all original output_contract fields and attach requested evidence."
        if summary["status"] == "ok":
            summary["status"] = "partial"
    write(dest/"result.json",summary)
    code = dest/"code"
    code.mkdir()
    for name in MODULES:
        shutil.copyfile(Path(__file__).with_name(name),code/name)
    log["files"] = {p.relative_to(dest).as_posix():digest(p) for p in sorted(dest.rglob("*"))
                    if p.is_file() and p.name not in {"manifest.json","result.json"}}
    log["elapsed_seconds"] = round(time.perf_counter()-start,5)
    write(dest/"manifest.json",log)
    return summary


def cli():
    parser = argparse.ArgumentParser(description="Audit source records, then analyze declared independent units.")
    sub = parser.add_subparsers(dest="action",required=True)
    peek = sub.add_parser("peek",help="inspect a source without inferring variable semantics")
    peek.add_argument("source")
    peek.add_argument("--table")
    peek.add_argument("--draft",help="write an untyped plan with the actual column names")
    peek.add_argument("--case",help="read case_id for --draft")
    cmp = sub.add_parser("compare",help="compare a CSV/TSV projection with a SQLite table")
    for key in ("left","database","table","mapping"):
        cmp.add_argument(key)
    run = sub.add_parser("run",help="analyze plan in a new directory")
    run.add_argument("plan")
    run.add_argument("--out",required=True)
    run.add_argument("--case")
    run.add_argument("--no-plot",action="store_true")
    replay = sub.add_parser("replay",help="recompute from immutable raw values in an evidence directory")
    replay.add_argument("directory")
    replay.add_argument("--out",required=True)
    check = sub.add_parser("check",help="check evidence and final hand-off")
    check.add_argument("directory")
    check.add_argument("--case")
    check.add_argument("--schema",help="explicit pure JSON Schema, optional")
    for cmd in (peek,cmp):
        cmd.add_argument("--save",help="new JSON file")
    args = parser.parse_args()
    rc = 0
    try:
        if args.action in {"run","replay"}:
            if args.action == "replay":
                root = Path(args.directory)
                plot = read_json(root/"manifest.json")["plot_requested"]
                data = run_case(root/"plan.json",args.out,plot=plot,replay=True)
            else:
                data = run_case(args.plan,args.out,args.case,not args.no_plot)
            rc = 0 if data["status"] == "ok" else 2
            data = {k:data[k] for k in ("case_id","status","summary","blockers","contract_review") if k in data}
        elif args.action == "peek":
            data = preview(args.source,args.table)
            if args.draft:
                if "columns" not in data:
                    raise Stop("Select a table with --table to draft a data dictionary.")
                draft = {"source":str(Path(args.source).resolve()),
                         "fields":{k:{} for k in data["columns"]},"method":"describe"}
                if args.table:
                    draft["table"] = args.table
                if args.case:
                    draft["case_id"] = read_json(args.case)["case_id"]
                with Path(args.draft).open("x",encoding="utf-8") as f:
                    json.dump(draft,f,ensure_ascii=False,indent=2)
                data["next"] = "Confirm each kind, missing codes, unit, constraints and provenance before use."
        elif args.action == "compare":
            data = compare(args.left,args.database,args.table,read_json(args.mapping))
            rc = 0 if data["equal_projection"] else 2
        else:
            from review import audit
            data = audit(Path(args.directory),args.case,args.schema)
            rc = 0 if not data["errors"] else 2
        if getattr(args,"save",None):
            with Path(args.save).open("x",encoding="utf-8") as f:
                json.dump(data,f,ensure_ascii=False,allow_nan=False,indent=2)
            data = {"saved":args.save, "return_code":rc}
    except (ValueError,TypeError,KeyError,OSError,csv.Error,sqlite3.Error,ImportError) as e:
        data = {"status":getattr(e,"status","run_failed"), "error":str(e)}
        rc = 2
    print(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(cli())
