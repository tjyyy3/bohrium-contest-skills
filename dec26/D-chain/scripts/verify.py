"""Independent read-back of the saved CSVs plus package integrity checks."""
import csv
import json
import math
from collections import defaultdict
from statistics import mean
from tables import digest, read_json, require
from delivery import resolve, md


def read(path):
    with path.open("r",encoding="utf-8",newline="") as f:
        return list(csv.DictReader(f))


def near(a,b):
    return math.isclose(float(a),float(b),rel_tol=1e-10,abs_tol=1e-12)


def integrity(out):
    manifest=read_json(out/"manifest.json")
    actual={p.relative_to(out).as_posix():digest(p) for p in out.rglob("*")
            if p.is_file() and p!=out/"manifest.json"}
    changed=sorted(k for k in set(manifest)|set(actual) if manifest.get(k)!=actual.get(k))
    require(not changed,"Manifest mismatch",files=changed[:25])
    return actual


def verify(out,against=None):
    files=integrity(out)
    r=read_json(out/"result.json")
    log=[json.loads(t) for t in (out/"events.jsonl").read_text(encoding="utf-8").splitlines()]
    require(log[0]["stage"]=="start" and log[-1]["stage"]=="finish"
            and log[-1]["status"]==r["status"],"Incomplete execution record")
    for src in r["sources"]:
        require(files.get(src["snapshot"])==src["sha256"],"Snapshot mismatch",file=src["file"])
    report=(out/"report.md").read_text(encoding="utf-8")
    require(md(r["summary"]) in report and r["status"] in report,"Report mismatch")
    rows_checked=0
    if isinstance(r.get("statistics"),list) and "unit_group_rows" in r["quality"]:
        qc=r["quality"]
        raw=read(out/"raw.csv")
        changes=read(out/"changes.csv")
        clean={int(x["__dc_record"]):x for x in read(out/"clean.csv")}
        units={int(x["__dc_unit"]):x for x in read(out/"units.csv")}
        require(len(raw)==qc["input_rows"] and len(clean)==qc["retained_rows"]
                and len(units)==qc["unit_group_rows"] and len(changes)==r["changes"]["entries"],
                "Denominator mismatch")
        removed=set()
        for row in changes:
            if row["action"]=="collapse_exact":
                i,j=int(row["record"]),int(row["retained"])
                require(j in clean and i not in clean and raw[i-1]==raw[j-1],"Invalid collapse")
                removed.add(i)
        require(removed|set(clean)==set(range(1,len(raw)+1)),"Record gap")
        lineage=read(out/"lineage.csv")
        require(len(lineage)==len(units)*len(r["field_map"]),"Lineage cardinality")
        seen=defaultdict(list)
        for row in lineage:
            ix,c=int(row["unit_row"]),row["field"]
            refs=list(map(int,row["records"].split()))
            seen[c].extend(refs)
            used=[i for i in refs if clean[i][c]!=""]
            require(used==list(map(int,row["used"].split())) and len(refs)==int(row["source_n"])
                    and len(used)==int(row["valid_n"]),"Lineage selection mismatch",field=c,unit=ix)
            xs=[float(clean[i][c]) for i in used]
            require(near(math.fsum(xs),row["total"]),"Lineage sum",field=c,unit=ix)
            if xs:
                require(near(mean(xs),row["mean"]) and near(row["mean"],units[ix][c]),
                        "Unit mean",field=c,unit=ix)
            else:
                require(not units[ix][c] and not row["mean"],"Missing unit received value")
            rows_checked+=1
        for c in r["field_map"]:
            require(sorted(seen[c])==sorted(clean),"Double-counted or dropped rows",field=c)
        data={}
        pooled={}
        stats=read(out/"statistics.csv") if r["statistics"] else []
        require(len(stats)==len(r["statistics"]),"Statistics table mismatch")
        for row,exported in zip(r["statistics"],stats):
            c,g=row["field"],row["group"]
            subset=[u for u in units.values() if u["__dc_group"]==g]
            values={u["__dc_key"]:float(u[c]) for u in subset if u[c]!=""}
            data[c,g]=values
            require(len(values)==row["n"]==int(exported["n"]) and len(subset)==row["units"],
                    "Unit count mismatch",field=c,group=g)
            if values:
                obs=[float(v[c]) for v in clean.values()
                     if v[c]!="" and (qc["group"]=="(none)" or v[qc["group"]]==g)]
                require(len(obs)==row["readings"] and near(mean(obs),row["record_mean"]),
                        "Reading count or mean mismatch",field=c,group=g)
                pooled[c,g]=mean(obs)
                require(near(mean(values.values()),row["mean"]) and near(row["mean"],exported["mean"]),
                        "Group mean mismatch",field=c,group=g)
        for row in r["contrasts"]:
            c=row["field"]
            x,y=data[c,row["first"]],data[c,row["second"]]
            if "difference" in row:
                if qc["paired"]:
                    est=mean(y[i]-x[i] for i in set(x)&set(y))
                else:
                    est=mean(y.values())-mean(x.values())
                require(near(row["difference"],est),"Contrast mismatch",field=c)
                if "weight_check" in row:
                    delta=pooled[c,row["second"]]-pooled[c,row["first"]]
                    require(near(delta,row["weight_check"]["record_difference"]),
                            "Weighting diagnostic mismatch",field=c)
        for fig in r["figures"]:
            sel=[i for i,u in units.items() if all(u[c]!="" for c in fig["fields"])]
            require(sel==fig["unit_rows"] and len(sel)==fig["n"],"Figure population mismatch")
            require((out/fig["png"]).read_bytes().startswith(bytes.fromhex("89504e470d0a1a0a"))
                    and "<svg" in (out/fig["svg"]).read_text(encoding="utf-8"),"Missing plot")
            for g,v in fig.get("reading_means",{}).items():
                require(near(pooled[fig["fields"][0],g],v) and fig["xlim"][0]<=v<=fig["xlim"][1],
                        "Figure pooled mean mismatch",group=g)
            for i in sel:
                for c,limit in zip(fig["fields"],["xlim","ylim"]):
                    lo,hi=sorted(fig[limit])
                    require(lo<=float(units[i][c])<=hi,"Clipped data point",field=c)
        if r["status"]=="ok":
            require(not r["issues"] and r["case_id"] is not None,"Unreported limitation")
            for key in r["contract_check"]["fields"]:
                require(key in r and r[key] is not None,"Contract key missing",field=key)
            for key,path in r["contract_check"]["bindings"].items():
                require(r[key]==resolve(r,path),"Binding mismatch",field=key)
    for q in r.get("queries") or []:
        if "file" in q:
            require(len(read(out/q["file"]))==q["rows"],"Query row count mismatch",file=q["file"])
    if against is not None:
        ref=integrity(against)
        def stable(k):
            return k not in {"events.jsonl"} and not k.endswith((".png",".svg",".pdf"))
        changed=sorted(k for k in set(files)|set(ref) if stable(k) and files.get(k)!=ref.get(k))
        require(not changed,"Reproduction differs",files=changed[:25])
    print(json.dumps(dict(status=r["status"],files=len(files),unit_fields_recomputed=rows_checked,
                          stable_files_equal=True if against else "not compared",
                          scope="integrity and numeric consistency, not task interpretation")))
    return {"ok":0,"partial":2,"blocked":3,"failed":4}[r["status"]]
