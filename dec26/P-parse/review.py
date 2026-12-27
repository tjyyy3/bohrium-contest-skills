"""Audit provenance, locate text, request a PDF crop, or record a small evidence-based field edit."""
import argparse
from pathlib import Path
import json
from contract import fields,fits,normalize,refresh,check_projection
from records import audit,checkpoints,digest,load,save
from source import PDF,fitz,program


def stop(message):
    raise SystemExit(message)


def crop(pdf,n,b,output):
    doc=PDF(pdf)
    try:
        if doc.doc is not None:
            p=doc.doc[n-1]
            clip=(fitz.Rect(b)+(-6,-6,6,6)) & p.rect
            factor=min(3,2200/max(clip.width,clip.height))
            pix=p.get_pixmap(clip=clip,matrix=fitz.Matrix(factor,factor),annots=False)
            data=pix.tobytes("png")
        else:
            x,y=max(0,int(b[0]*2)-12),max(0,int(b[1]*2)-12)
            data=program(["pdftoppm","-f",str(n),"-l",str(n),"-singlefile","-cropbox",
                          "-r","144","-x",str(x),"-y",str(y),"-W",str(int(b[2]*2)+13-x),
                          "-H",str(int(b[3]*2)+13-y),"-png",str(pdf.resolve())])[0]
        if not data.startswith(b"\x89PNG"):
            stop("render did not produce a PNG")
        output.write_bytes(data)
    finally:
        doc.close()


def revise(out,r,args,known):
    if not args.case or r.get("case_sha256")!=digest(args.case):
        stop("Use the unchanged case.json that produced this result.")
    spec=fields(load(args.case).get("output_contract",{}))
    edits=load(args.apply)
    if not isinstance(edits,dict) or not edits:
        stop("Expected an object keyed by the fields being changed.")
    reserved={"documents","case_id","status","audit","uncertainty","needs_review","sources","changes",
              "field_evidence","coordinates","main_result","contract_fields","case_sha256","task_sha256"}
    for key,change in edits.items():
        path=[key] if key in spec else key.split(".")
        target=r
        level=spec
        for part in path[:-1]:
            if part not in level or not isinstance(target.get(part),dict):
                stop("Unrecognized object: "+part)
            target=target[part]
            level=fields(level[part])
        leaf=path[-1]
        if leaf not in level or path[0] in reserved or normalize(leaf)=="status":
            stop("Field is absent from contract or maintained by the parser: "+key)
        if not isinstance(change,dict) or "value" not in change or not fits(change["value"],level[leaf]):
            stop("Missing value or type mismatch: "+key)
        refs=change.get("refs",[])
        state=change.get("state","checked")
        if state not in ("checked","not_reported","undetermined","conflict","missing_material","run_failed"):
            stop("Unrecognized state: "+key)
        if not isinstance(refs,list) or any(ref not in known for ref in refs):
            stop("Unknown evidence reference: "+key)
        if state in ("checked","not_reported","conflict") and not refs:
            stop("Evidence or inspected scope is required: "+key)
        if not isinstance(change.get("reason"),str) or not change["reason"].strip():
            stop("Give a short reason: "+key)
        target[leaf]=change["value"]
        r["field_evidence"][key]=refs
        r["changes"].append(dict(action="field_review",field=key,state=state,refs=refs,reason=change["reason"]))
        if state=="checked":
            r["needs_review"].pop(key,None)
        else:
            r["needs_review"][key]=state
    refresh(r)
    save(out/"result.json",r)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out",type=Path)
    ap.add_argument("--pdf",action="append",type=Path,default=[],help="repeat for each input file")
    ap.add_argument("--find",help="case-insensitive substring in source blocks")
    ap.add_argument("--id",help="page, block or line ID to inspect")
    ap.add_argument("--crop",type=Path,help="PNG from matching original PDF; use with --id and --pdf")
    ap.add_argument("--case",type=Path)
    ap.add_argument("--apply",type=Path,help="JSON containing only edited contract fields")
    args=ap.parse_args()
    out=args.out
    r=load(out/"result.json")
    report=audit(out,r,args.pdf)
    print(json.dumps(report,ensure_ascii=False))
    if report["errors"]:
        stop("Evidence check failed.")
    if args.case:
        if digest(args.case)!=r.get("case_sha256"):
            stop("case.json changed")
        case=load(args.case)
        if "case_id" in case and r["case_id"]!=case["case_id"]:
            stop("case_id mismatch")
        absent=[k for k in fields(case.get("output_contract",{})) if k not in r]
        if absent:
            stop("Missing contract fields: "+str(absent))
        stale=check_projection(out,r,case.get("output_contract",{}))
        if stale:
            stop("Automatic fields differ from evidence: "+str(stale))
    known=set()
    matches=0
    for page in checkpoints(out,r["documents"]):
        known.add(page["id"])
        page_region=dict(id=page["id"],kind="page",page=page["page"],
                         bbox=[0,0,page["width"],page["height"]],method=page["method"],
                         text="",issues=page["issues"],rotation=page["rotation"])
        for b in [page_region]+page["blocks"]+page["lines"]:
            known.add(b["id"])
            if args.id:
                hit=args.id==b["id"]
            else:
                hit=args.find and "kind" in b and args.find.casefold() in b["text"].casefold()
            if not hit:
                continue
            matches+=1
            if matches<=16:
                print(json.dumps(b if args.id else {k:b[k] for k in ("id","kind","page","bbox","text")},
                                 ensure_ascii=False))
            if args.crop and args.id:
                doc=next(d for d in r["documents"] if any(p["id"]==page["id"] for p in d["pages"]))
                path=next((f for f in args.pdf if digest(f)==doc["sha256"]),None)
                if not path or args.crop.suffix.lower()!=".png":
                    stop("Provide matching --pdf and PNG --crop.")
                crop(path,page["page"],b["bbox"],args.crop)
    if args.crop and not args.id:
        stop("Specify one --id for the crop.")
    if (args.find or args.id) and not matches:
        stop("No indexed match. Inspect the source before drawing conclusions.")
    if matches>16:
        print("Showing first 16 of",matches,"matches")
    if args.apply:
        revise(out,r,args,known)
    bad=[k for k,refs in r["field_evidence"].items() if any(ref not in known for ref in refs)]
    if bad:
        stop("Unresolved field references: "+str(bad))
    print("status =",r["status"],"needs_review =",r["needs_review"],"warnings =",len(r["uncertainty"]))


if __name__=="__main__":
    main()
