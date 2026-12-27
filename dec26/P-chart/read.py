"""Case inventory, source lookup and optional answer assembly. Python 3.10+."""
import argparse
from pathlib import Path
import json
import re
import sys
from intake import scan, load, dump
from tables import align

def segments(work):
    with (work/"segments.jsonl").open(encoding="utf-8") as f:
        return {r["ref"]:r for r in map(json.loads,f)}

def substantive(x):
    return isinstance(x,(dict,list,str)) and bool(x if not isinstance(x,str) else x.strip())

def assemble(work,notes):
    d=load(work/"draft.json")
    idx=load(work/"index.json")
    rec=segments(work)
    status=notes["status"]
    errors=[]
    if status not in ("answered","partial","insufficient_evidence","input_error"):
        errors.append("check the actual status enum; merge custom contracts manually")
    complete=status=="answered"
    if complete:
        errors.extend(idx["alerts"])
    elif not notes.get("reason"):
        errors.append("give a reason for the incomplete result")
    for name,key in (("figures","file"),("tables","ref")):
        details=notes.get(name,{})
        targets={row[key]:row for row in d["result"][name]}
        for target in details:
            if target not in targets:
                errors.append(f"unknown {name} key {target}")
        for target,row in targets.items():
            a=details.get(target)
            if not substantive(a):
                if complete:
                    errors.append("missing interpretation: "+target)
                continue
            row["reading"]=a
            if name=="tables":
                manual=a.get("manual") if isinstance(a,dict) else None
                if isinstance(manual,list):
                    try:
                        row["manual_row_offsets"]=align(row["literal"],manual)
                    except ValueError as e:
                        errors.append(f"{target}: {e}")
                elif complete and not row["grids"] and not (isinstance(manual,str) and manual.strip()):
                    errors.append("supply manual rows or explain unavailable layout: "+target)
    d["status"]=status
    d["uncertainties"]=notes["uncertainties"]
    if not isinstance(d["uncertainties"],list):
        errors.append("uncertainties must be a list")
    if not complete:
        d["uncertainties"].extend(idx["alerts"])
    if not isinstance(notes.get("claims"),list) or complete and not notes.get("claims"):
        errors.append("need a claims list and evidence for completed work")
    for i,c in enumerate(notes.get("claims",[]),1):
        claim=dict(c)
        ref=claim.pop("ref",None) or claim.get("paragraph_id")
        if ref:
            r=rec.get(ref)
            if not r:
                errors.append(f"claim {i}: unknown reference {ref}")
            else:
                if "source_id" in r:
                    if claim.setdefault("source_id",r["source_id"])!=r["source_id"]:
                        errors.append(f"claim {i}: source conflicts with {ref}")
                if r["paragraph_id"]:
                    claim.setdefault("paragraph_id",r["paragraph_id"])
                    if claim["paragraph_id"]!=r["paragraph_id"]:
                        errors.append(f"claim {i}: mismatched paragraph")
                else:
                    claim["source_pointer"]=idx["material"]+"#"+r["path"]
                q=claim.get("quote")
                if not isinstance(q,str) or not q.strip() or not any(q in s for s in r.get("fragments",[r["text"]])):
                    errors.append(f"claim {i}: quote not found verbatim in {ref}")
                claim.setdefault("evidence",q)
        elif not claim.get("no_text_reason"):
            errors.append(f"claim {i}: supply ref or explicit no_text_reason with visual evidence")
        claim.setdefault("source_id",idx["source_id"])
        for k in ("kind","finding","evidence","source_id","location","conditions"):
            if not substantive(claim.get(k)):
                errors.append(f"claim {i}: missing {k}")
        d["claims"].append(claim)
    extras=notes.get("result",{})
    if not isinstance(extras,dict) or set(extras)&{"figures","tables"}:
        errors.append("result extras must be an object without reserved figures/tables")
    else:
        d["result"]={**extras,**d["result"]}
    if "changes" in notes:
        d["changes"].extend(notes["changes"])
    if "sources" in notes:
        d["sources"].extend(notes["sources"])
    for k,v in notes.items():
        if k not in ("figures","tables","result","claims","status","sources","changes","uncertainties"):
            if k=="case_id" and v!=d["case_id"]:
                errors.append("case_id changed")
            else:
                d[k]=v
    contract=idx["contract"]
    if isinstance(contract,dict):
        for k in contract:
            if k not in d:
                errors.append("missing contract field "+k)
    if errors:
        raise ValueError("\n".join(errors))
    return d

def coverage_notes(work,doc):
    """These reminders only test literal references, not semantic support."""
    idx=load(work/"index.json")
    claims=json.dumps(doc["claims"],ensure_ascii=False)
    body=json.dumps(doc["result"],ensure_ascii=False)
    for f in idx["figures"]:
        if Path(f["file"]).name not in claims:
            yield "check figure claim locations: "+f["file"]
    for t in doc["result"]["tables"]:
        if t["ref"] not in claims:
            yield "check table claim locations: "+t["ref"]
    for k in idx["possible_figure_captions"]:
        if k not in body and k not in claims:
            yield "caption unaccounted for? "+k
    if idx["other_possible_tables"]:
        yield "review additional table candidates: "+", ".join(idx["other_possible_tables"])

def show_table(work,ref,rows):
    tables=load(work/"draft.json")["result"]["tables"]
    t=next((item for item in tables if item["ref"]==ref),None)
    if t is None:
        raise ValueError(f"unknown table {ref}; check index.json")
    print(ref,t["source_id"],t["location"],t["format"])
    if t.get("source_context"):
        print(json.dumps(t["source_context"],ensure_ascii=False))
    for flag in t["review"]:
        print("Review:",flag)
    if not t["grids"]:
        print("No reliable grid. Read literal in draft.json and check source.")
        return
    if rows and not 1<=rows[0]<=rows[1]:
        raise ValueError("rows must be 1-based and ordered")
    for index,g in enumerate(t["grids"],1):
        origins={}
        for span in g.get("spans",[]):
            r,c=span["row"],span["col"]
            for i in range(r,r+span["rowspan"]):
                for j in range(c,c+span["colspan"]):
                    if (i,j)!=(r,c):
                        origins[i,j]=f"<-R{r}C{c}"
        print("Grid",index,"rows",len(g["rows"]),"declared headers",g["header_rows"])
        if rows and rows[1]>len(g["rows"]):
            print("Review: requested rows extend past grid")
        for i,row in enumerate(g["rows"],1):
            if rows and not rows[0]<=i<=rows[1] and i not in g["header_rows"]:
                continue
            cells=[f"C{j}{origins.get((i,j),'')}="+json.dumps(s,ensure_ascii=False) for j,s in enumerate(row,1)]
            print(f"R{i}","  ".join(cells))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(required=True,dest="cmd")
    sc=subs.add_parser("scan",help="read local case and save inventory + partial draft")
    sc.add_argument("input",type=Path)
    sc.add_argument("work",type=Path)
    sc.add_argument("--add-table",action="append",default=[],metavar="REF",
                    help="also transcribe this confirmed source table (repeatable)")
    search=subs.add_parser("find",help="find material segments by regex or ID")
    search.add_argument("work",type=Path)
    search.add_argument("pattern")
    search.add_argument("--width",type=int,default=240)
    table=subs.add_parser("table",help="show indexed cells with original span coordinates")
    table.add_argument("work",type=Path)
    table.add_argument("ref")
    table.add_argument("--rows",nargs=2,type=int,metavar=("FIRST","LAST"))
    build=subs.add_parser("build",help="merge notes, check coverage and literal quotes")
    build.add_argument("work",type=Path)
    build.add_argument("notes",type=Path)
    build.add_argument("out",type=Path,help="output result.json")
    a=parser.parse_args()
    if a.cmd=="scan":
        info=scan(a.input,a.work,a.add_table)
        print(json.dumps(info,ensure_ascii=False,indent=2))
    elif a.cmd=="table":
        show_table(a.work,a.ref,a.rows)
    elif a.cmd=="find":
        pattern=re.compile(a.pattern,re.I)
        for key,r in segments(a.work).items():
            text=r["text"]
            m=pattern.search(text)
            if m or pattern.search(key+" "+r["type"]):
                start=max(0,m.start()-a.width//3) if m else 0
                print(key,r["path"],text[start:start+a.width] if a.width else text)
    else:
        doc=assemble(a.work,load(a.notes))
        a.out.parent.mkdir(parents=True,exist_ok=True)
        dump(a.out,doc)
        print(doc["case_id"], doc["status"], len(doc["claims"]), "claims;", a.out)
        for hint in coverage_notes(a.work,doc):
            print("Review:",hint)

if __name__=="__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, re.error) as e:
        sys.exit(f"check input: {e}")
