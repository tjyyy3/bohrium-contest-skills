"""Local, page-streamed research PDF parsing. See SKILL.md before interpreting content."""
import argparse
from collections import Counter
from pathlib import Path
import re
import time
from contract import project
from layout import margin_key, analyze
from records import load,save,digest,link,summary,check_page,reading_copy,audit,structural_index
from source import PDF,Failure


def pages_arg(s,total):
    if not s:
        return list(range(1,total+1))
    chosen=set()
    for part in s.split(","):
        if not re.fullmatch(r"\d+(-\d+)?",part):
            raise Failure("invalid_page_selection")
        nums=list(map(int,part.split("-")))
        if nums[0]<1 or nums[-1]>total or nums[0]>nums[-1]:
            raise Failure("selection_out_of_range")
        chosen.update(range(nums[0],nums[-1]+1))
    return sorted(chosen)


def why(e):
    return str(e) if isinstance(e,Failure) else "failed:"+type(e).__name__


def process(path,d,r,args,until):
    out=args.out
    doc=PDF(path,args.backend)
    d.update(page_count=doc.count,engine=doc.engine)
    d["issues"].extend(doc.issues)
    try:
        selected=pages_arg(args.pages,doc.count)
        if args.pages:
            d["selection"]=args.pages
        folder=out/d["id"]
        folder.mkdir(exist_ok=True)
        # Checkpoint each page before layout. No raster pages are cached in memory.
        stamps=Counter()
        for n in selected:
            if time.monotonic()>until:
                d["issues"].append("time_limit_before_page:"+str(n))
                break
            pid=d["id"]+"p"+str(n)
            rel=d["id"]+"/p"+str(n)+".json"
            entry=dict(page=n,id=pid,issues=["layout_pending"])
            d["pages"].append(entry)
            try:
                a=doc.read(n,args.ocr,args.lang)
                stamps.update({k for l in a["lines"] if (k:=margin_key(a,l))})
                a["id"]=pid
                save(out/rel,a)
                entry["file"]=rel
                if args.previews>0 and (a["issues"] or n==selected[0] or len(a["rules"])>5 or a["images"]):
                    try:
                        name=rel[:-5]+".png"
                        (out/name).write_bytes(doc.image(n,1400))
                        entry["preview"]=name
                        args.previews-=1
                    except Exception as e:
                        entry["preview_error"]=why(e)
            except Exception as e:
                entry["issues"]=["page_read:"+why(e)]
            if len(d["pages"])==1 or len(d["pages"])%10==0:
                save(out/"result.json",r)
        common={k for k,n in stamps.items() if n>=2 and n>=.36*len(d["pages"])}
        state={}
        d["reading_copy"]=d["id"]+"/reading.md"
        with (out/d["reading_copy"]).open("w",encoding="utf-8") as f:
            f.write("# Reading copy\n\nPhysical order. Use page JSON for exact fragments and boxes.\n")
            for entry in d["pages"]:
                if "file" not in entry:
                    f.write("\n## Page {} · unavailable\n".format(entry["page"]))
                    continue
                rel=entry["file"]
                try:
                    a=analyze(load(out/rel),entry["id"],common)
                    link(a,state)
                    a["issues"].extend(check_page(a))
                    if entry.get("preview_error"):
                        a["notes"].append("preview:"+entry.pop("preview_error"))
                    reading_copy(f,a,rel)
                    save(out/rel,a)
                    entry.update(summary(a,rel),sha256=digest(out/rel))
                except Exception as e:
                    entry["issues"]=["layout_failed:"+why(e)]
                    state.clear()
    finally:
        doc.close()


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf",nargs="*",type=Path,help="one or more original files; defaults to PDFs below input")
    ap.add_argument("--input",type=Path,default=Path("/input"))
    ap.add_argument("--case",type=Path,help="case.json; auto-detect under --input")
    ap.add_argument("--id",help="identifier for direct use without case.json")
    ap.add_argument("--out",type=Path,default=Path("/app/output"))
    ap.add_argument("--backend",choices=["auto","pymupdf","poppler"],default="auto")
    ap.add_argument("--ocr",choices=["auto","off","force"],default="auto")
    ap.add_argument("--lang",default="eng",help="installed Tesseract languages, e.g. chi_sim+eng")
    ap.add_argument("--pages",help="physical, 1-based, e.g. 1,3-5")
    ap.add_argument("--seconds",type=float,default=600,help="soft scan budget checked before each page")
    ap.add_argument("--previews",type=int,default=5,help="max local page review PNGs")
    args=ap.parse_args()
    until=time.monotonic()+args.seconds
    out=args.out
    out.mkdir(parents=True,exist_ok=True)
    dest=out/"result.json"
    case_path=args.case or (args.input/"case.json")
    files=args.pdf or (sorted(p for p in args.input.rglob("*") if p.is_file() and p.suffix.lower()==".pdf")
                       if args.input.is_dir() else [])
    case={}
    warnings=[]
    if case_path.is_file():
        try:
            case=load(case_path)
            if not isinstance(case,dict):
                raise ValueError
        except (OSError,ValueError):
            case={}
            warnings.append({"code":"invalid_case_json"})
    elif args.case or not args.pdf:
        warnings.append({"code":"missing_case_json"})
    standalone=bool(args.pdf and not args.case and not case_path.is_file())
    cid=case.get("case_id",args.id or (files[0].stem if standalone else ""))
    if cid is None or cid=="" or (case and "case_id" not in case):
        warnings.append({"code":"case_id_unavailable"})
    if not files:
        warnings.append({"code":"missing_material"})
    r=dict(case_id=cid,status="partial",documents=[],sources=[],uncertainty=warnings,
           needs_review={"runtime":"in_progress"},field_evidence={},changes=[],
           coordinates="physical page 1-based; [x0,y0,x1,y1] points, displayed crop top-left, x right, y down",
           method_limits=["layout and semantic roles are geometric candidates",
                          "check formulas and missing content against original pixels"])
    if case_path.is_file():
        r["case_sha256"]=digest(case_path)
    task=case_path.parent/"task.md"
    if task.is_file():
        r["task_sha256"]=digest(task)
    save(dest,r)
    totals=Counter()
    for i,path in enumerate(files,1):
        d=dict(id="d"+str(i),name=path.name,issues=[],pages=[])
        r["documents"].append(d)
        try:
            if not path.is_file():
                raise Failure("missing_pdf")
            d["sha256"]=digest(path)
            process(path,d,r,args,until)
        except Exception as e:
            d["issues"].append(why(e))
        for code in d["issues"]:
            warnings.append({"source":d["id"],"code":code})
        for p in d["pages"]:
            totals.update(p.get("counts",{}))
            r["sources"].append({k:p[k] for k in ("id","page","file","preview") if k in p})
            for code in p["issues"]:
                warnings.append({"source":p["id"],"code":code})
        r["changes"].append(dict(document=d["id"],action="read_original_and_index",
                                 engine=d.get("engine","unavailable"),pages_indexed=sum("counts" in p for p in d["pages"])))
        save(dest,r)
    r["main_result"]=dict(counts=dict(totals),reading_copies=[d["reading_copy"] for d in r["documents"] if "reading_copy" in d],
                          evidence="documents[].pages[].file -> blocks[].source_ids -> lines[].runs")
    r["main_result"].update(structural_index(out,r["documents"]))
    r["audit"]=audit(out,r)
    r["needs_review"].clear()
    project(out,r,case.get("output_contract",{}))
    save(dest,r)
    print("status =",r["status"],"pages =",r["audit"]["pages"],"fragments =",r["audit"]["fragments"],
          "audit errors =",len(r["audit"]["errors"]))
    print("review fields =",list(r["needs_review"]),"issues =",len(warnings),"result =",dest)


if __name__=="__main__":
    main()
