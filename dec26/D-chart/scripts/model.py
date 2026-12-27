"""One figure, one estimand. Unit records precede every summary."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from statistics import correlation, fmean, median, stdev
from math import sqrt, isfinite

from source import check_keys, fail, text

KINDS = "compare bar trend paired scatter share hist correlation".split()
ERRORS = {"none":"no intervals", "sd":"sample SD (n−1)", "se":"SE = SD/√n",
          "ci95":"two-sided 95% Student t CI of the mean (df = n−1)", "iqr":"Q1–Q3 (linear interpolation)"}
REASON = {
    "compare":"Position shows level and spread. Unit points retain variation hidden by bars.",
    "paired":"Lines link the same unit across two specified conditions. Unpaired bars lose direction.",
    "bar":"Length on a common zero baseline encodes magnitude. No truncated or logarithmic bars.",
    "trend":"Ordered x positions preserve elapsed distances. Lines break at known gaps.",
    "scatter":"Two quantitative positions preserve joint variation without implying a time path.",
    "share":"Aligned lengths compare percentages with an explicit denominator in each series.",
    "hist":"Common bin boundaries expose distribution shape. Counts retain sample size.",
    "correlation":"A fixed diverging scale and printed values distinguish sign, magnitude and support."
}


def refs(rows):
    return " ".join(map(str,sorted(set(rows))))


def records(u):
    return [int(i) for i in u["records"].split()]


def interval(v, stat, error):
    center = (fmean if stat=="mean" else median)(v)
    if len(v)<2 or error=="none":
        return center,None,None
    if error=="iqr":
        def quant(p):
            s=sorted(v)
            i=(len(s)-1)*p
            return s[int(i)]+(i-int(i))*(s[int(i)+1]-s[int(i)])
        return center,quant(.25),quant(.75)
    d=stdev(v)
    if error in ("se","ci95"):
        d /= sqrt(len(v))
    if error=="ci95":
        from scipy.stats import t
        d *= float(t.ppf(.975,len(v)-1))
    return center,center-d,center+d


def pearson(xs,ys):
    if len(xs)<2 or len(set(xs))==1 or len(set(ys))==1:
        return None
    return max(-1., min(1.,correlation(xs,ys)))


def compute(data, f):
    check_keys(f, "id kind question title x y group wide xlabel ylabel order series error stat "
               "date max_gap xscale yscale xlim ylim relative where bins cols reference panel style "
               "note annotations", "figure")
    name,kind=f["id"],f["kind"]
    if kind not in KINDS or not f["question"].strip():
        fail("Supply a scientific question and one of "+", ".join(KINDS))
    p=data.plan
    uid=p.get("id")
    x,y,g=f.get("x"),f.get("y"),f.get("group")
    wide,rel=f.get("wide",{}),f.get("relative")
    is_cat=kind in ("bar","compare","paired","share")
    is_xy=kind in ("trend","scatter")
    stat,error=f.get("stat","mean"),f.get("error","none")
    if stat not in ("median","mean") or error not in ERRORS:
        fail("Unknown statistic or interval")
    if (stat=="median" and error not in ("iqr","none")) or (stat=="mean" and error=="iqr"):
        fail("Use median with iqr/none or mean with sd/se/ci95/none")
    if kind in ("scatter","hist","share","correlation") and (error!="none" or "stat" in f):
        fail(f"{kind} does not aggregate by stat/error")
    if "date" in f and (not is_xy or f["date"] is not True):
        fail("date:true requires a trend or scatter x axis")
    if "max_gap" in f and (kind!="trend" or f["max_gap"]<=0):
        fail("max_gap must be positive and applies to trends")
    if "bins" in f and kind!="hist":
        fail("bins applies to hist only")
    if "cols" in f and kind!="correlation":
        fail("cols applies to correlation only")
    if rel:
        check_keys(rel,"by at end mode","relative")
        if kind not in ("bar","compare") or not uid or rel["mode"] not in ("percent","delta","ratio"):
            fail("relative requires compare/bar, an id and percent, delta or ratio")
        if text(rel["at"])==text(rel["end"]) or rel["by"] in (x,g):
            fail("Choose two distinct endpoints and a separate condition column")
    if wide and (g or y or kind in ("share","correlation")):
        fail("wide replaces y and group for numeric outcomes")
    if wide and (len(set(wide.values()))!=len(wide) or len({data.fields.get(k,{}).get("unit","") for k in wide})!=1):
        fail("wide needs unique aliases and one common output unit")
    if (is_xy or kind=="share") and not x:
        fail("x is required")
    if kind=="share" and f.get("ylabel") and "%" not in f["ylabel"]:
        fail("Include % in the share label")
    if kind=="share" and y:
        fail("share counts units. Do not supply an aggregated value as y.")
    if kind=="hist" and x:
        fail("For hist use y as the measured variable")
    if kind not in ("share","correlation") and not (y or wide):
        fail("Specify y or wide")
    if kind=="paired" and (not uid or not f.get("order") or len(f["order"])!=2):
        fail("paired needs id and exactly two ordered levels")
    where=f.get("where",{})
    data.require([k for k in [x,y,g,*wide,*where,*f.get("cols",[]),rel and rel["by"]] if k])
    retained={i:r for i,r in data.rows.items() if all(data.cell(r,k)==text(v) for k,v in where.items())}
    if not retained:
        fail("Selection is empty")
    result=dict(id=name,kind=kind,question=f["question"],reason=REASON[kind],filtered_out=len(data.rows)-len(retained),
                warnings=[],units=[],marks=[],totals=[],stat=stat,error=error,series=[],levels=[])
    if kind=="correlation":
        return matrix(data,f,retained,result)
    if wide and not f.get("ylabel"):
        fail("Specify ylabel including the common unit for wide data")
    result["xlabel"]=f.get("xlabel",data.label(x) if x else "")
    result["ylabel"]=f.get("ylabel","Share (%)" if kind=="share" else data.label(y) if y else "")
    if kind=="hist":
        result["xlabel"],result["ylabel"]=result["ylabel"],"Count"
    if rel:
        result["ylabel"]={"percent":"Change from baseline (%)","delta":"Δ "+result["ylabel"],
                          "ratio":"Ratio to baseline (×)"}[rel["mode"]]
    if g:
        result["legend"]=data.label(g)

    bins=defaultdict(list)
    series_seen,levels_seen={},{}
    zones=set()
    for i,r in retained.items():
        endpoint=data.cell(r,rel["by"]) if rel else ""
        if rel and endpoint not in (text(rel["at"]),text(rel["end"])):
            result["filtered_out"]+=1
            continue
        ident=data.cell(r,uid) if uid else str(i)
        series=data.category(r,g) if g else ""
        if not ident or (g and not series):
            data.note(name,i,"missing_key","omitted missing id or series")
            continue
        abscissa=""
        if x and is_cat:
            abscissa=data.category(r,x)
            if not abscissa:
                data.note(name,i,"missing_category","omitted from analysis and denominator")
                continue
        elif is_xy:
            if f.get("date"):
                try:
                    dt=datetime.fromisoformat(data.cell(r,x).replace("Z","+00:00"))
                    zones.add(dt.tzinfo is not None)
                    dt=dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
                    abscissa=(dt-datetime(1970,1,1)).total_seconds()/86400
                except ValueError:
                    data.note(name,i,"invalid_date","omitted invalid ISO date/time")
                    continue
            else:
                abscissa=data.number(r,x,i,name)
                if abscissa is None:
                    continue
        for col,alias in (wide.items() if wide else [(y,"")]):
            a=alias if wide and is_cat and not x else abscissa
            s=alias if wide and not (is_cat and not x) else series
            if is_cat and not x and not wide:
                a="All"
            series_seen[s]=1
            if not (kind in ("hist","scatter")):
                levels_seen[a]=1
            value=1 if kind=="share" else data.number(r,col,i,name)
            if value is not None:
                bins[s,a,ident,endpoint].append((i,value,col))
    if len(zones)>1:
        fail("Do not mix zoned and naive datetimes")
    if f.get("date") and True in zones:
        result["xlabel"]+=" (UTC)"
    if not bins:
        fail("No usable measurements")
    groups=f.get("series",list(series_seen))
    if sorted(groups)!=sorted(series_seen):
        fail("series must list each observed display name exactly once")
    result["series"]=groups
    if len(groups)>5:
        fail("More than five series. Split by question or facet with where and shared limits.")
    if is_cat:
        levels=f.get("order",list(levels_seen))
        if sorted(levels)!=sorted(levels_seen):
            fail(f"order must list each observed level once: {list(levels_seen)}")
        result["levels"]=levels
    elif "order" in f:
        fail("order applies to categorical x")
    elif kind=="trend":
        result["levels"]=sorted(levels_seen)
    unit_bins=defaultdict(dict)
    for (s,a,ident,ep),obs in bins.items():
        if len(obs)>1 and kind!="share" and p.get("replicates")!="mean":
            fail(f"Repeated analysis unit in record {obs[1][0]}. Check grain or explicitly request replicates: mean")
        if len(obs)>1 and len({z[2] for z in obs})>1:
            fail("Multiple response variables mapped to the same cell")
        unit_bins[s,a,ident][ep]=(fmean(z[1] for z in obs),[z[0] for z in obs],obs[0][2])
    seen=set()
    for (s,a,ident),endpoints in unit_bins.items():
        extra={}
        if rel:
            b,t=text(rel["at"]),text(rel["end"])
            if b not in endpoints or t not in endpoints:
                data.note(name, next(iter(endpoints.values()))[1][0],"unmatched","omitted incomplete unit pair")
                continue
            base,bi,col=endpoints[b]
            end,ei,_=endpoints[t]
            if rel["mode"]!="delta" and base<=0:
                data.note(name,bi[0],"invalid_base","omitted nonpositive denominator, consider absolute change")
                continue
            v={"delta":lambda:end-base,"percent":lambda:100*(end-base)/base,"ratio":lambda:end/base}[rel["mode"]]()
            ids=bi+ei
            extra=dict(start=base,end=end,baseline_records=refs(bi),end_records=refs(ei))
        else:
            v,ids,col=endpoints[""]
        if kind in ("share","scatter") and (s,ident) in seen:
            fail("A unit spans categories or predictor values in the same series. Resolve grain first.")
        seen.add((s,ident))
        if not isfinite(v):
            fail("Nonfinite transformed value")
        result["units"].append(dict(series=s,x=a,unit=ident,y=v,column=col or x,records=refs(ids),**extra))
    if kind=="paired":
        pairs=defaultdict(list)
        for u in result["units"]:
            pairs[u["series"],u["unit"]].append(u)
        complete=[]
        for pair in pairs.values():
            if len(pair)==2:
                complete.extend(pair)
            else:
                data.note(name,records(pair[0])[0],"unmatched","omitted incomplete unit pair")
        result["units"]=complete
    if not result["units"]:
        fail("No complete analysis units")
    summarize(result,f)
    return result


def summarize(r,f):
    kind=r["kind"]
    marks=r["marks"]
    if kind=="hist":
        ys=[u["y"] for u in r["units"]]
        edges=f.get("bins",10)
        if type(edges)==int and 1<=edges<=100:
            a,b=min(ys),max(ys)
            if a==b:
                a,b=a-.5,b+.5
            edges=[a+(b-a)*i/edges for i in range(edges)]+[b]
        if not isinstance(edges,list) or not 2<=len(edges)<=101 or any(a>=b for a,b in zip(edges,edges[1:])):
            fail("bins needs 1–100 equal bins or 2–101 increasing edges")
        if min(ys)<edges[0] or max(ys)>edges[-1]:
            fail("Bin edges truncate observations")
        if any(abs((b-a)-(edges[1]-edges[0]))>1e-8*(edges[1]-edges[0])
               for a,b in zip(edges,edges[1:])):
            fail("Count histograms require equal bin widths")
        r["edges"]=edges
    for s in r["series"]:
        units=[u for u in r["units"] if u["series"]==s]
        if not units:
            fail(f"Series {s} has no observation")
        cells=defaultdict(list)
        for u in units:
            j=min(bisect_right(edges,u["y"])-1,len(edges)-2) if kind=="hist" else u["x"]
            cells[j].append(u)
        total=dict(series=s,units=len(set(u["unit"] for u in units)),observations=len(units))
        r["totals"].append(total)
        if kind=="scatter":
            xs,ys=([u[k] for u in units] for k in ("x","y"))
            total["pearson_r"]=pearson(xs,ys)
            if total["pearson_r"] is None or len(xs)<3:
                r["warnings"].append(f"{s} Pearson r is undefined or has fewer than three pairs.")
            total["coincident"]=len(xs)-len(set(zip(xs,ys)))
            for u in units:
                marks.append(dict(series=s,x=u["x"],y=u["y"],n=1,records=u["records"]))
            continue
        if kind=="paired":
            left,right=({u["unit"]:u["y"] for u in cells[k]} for k in r["levels"])
            total["mean_change"]=fmean(right[i]-v for i,v in left.items())
        for a in (range(len(edges)-1) if kind=="hist" else r["levels"]):
            members=cells[a]
            n=len(members)
            rec=refs(i for u in members for i in records(u))
            row=dict(series=s,x=a,n=n,records=rec)
            if kind=="share":
                row.update(y=100*n/len(units),denominator=len(units))
            elif kind=="hist":
                row.update(left=edges[a],right=edges[a+1],y=n)
            else:
                center,lo,hi=interval([v["y"] for v in members],r["stat"],r["error"]) if n else (None,None,None)
                row.update(y=center,low=lo,high=hi)
                if n==0:
                    r["warnings"].append(f"{s} at {a}: no valid units, no estimate.")
                elif n<2 and r["error"]!="none":
                    r["warnings"].append(f"{s} at {a}: n=1, interval omitted.")
            marks.append(row)
    if kind=="trend" and len(r["levels"])<2:
        r["warnings"].append("Only one x position. No trend can be assessed.")


def matrix(data,f,retained,r):
    keys=f["cols"]
    if not 2<=len(keys)<=12 or len(keys)!=len(set(keys)):
        fail("Choose 2–12 unique quantitative cols for a correlation matrix")
    if set(f)&set("x y group wide order series relative".split()):
        fail("Use cols for a correlation matrix, where for a subset")
    uid=data.plan.get("id")
    used=set()
    for i,row in retained.items():
        ident=data.cell(row,uid) if uid else str(i)
        if not ident or ident in used:
            fail("Correlation requires one complete identifier per independent row")
        used.add(ident)
        for k in keys:
            v=data.number(row,k,i,f["id"])
            if v is not None:
                r["units"].append(dict(series="",unit=ident,x=k,y=v,column=k,records=str(i)))
    if not r["units"]:
        fail("All matrix fields are missing")
    m=defaultdict(dict)
    for u in r["units"]:
        m[u["x"]][int(u["records"])]=u["y"]
    r["labels"]=[data.fields.get(k,{}).get("label",k) for k in keys]
    if len(set(r["labels"]))!=len(keys):
        fail("Use unique matrix labels")
    r["levels"]=keys
    for row in keys:
        for col in keys:
            ids=sorted(m[col].keys() & m[row].keys())
            z=pearson([m[col][i] for i in ids],[m[row][i] for i in ids])
            if z is None or len(ids)<3:
                r["warnings"].append(f"{row} vs {col}: constant, undefined or fewer than 3 pairs.")
            r["marks"].append(dict(series=row,x=col,y=z,n=len(ids),records=refs(ids)))
    r.update(xlabel=f.get("xlabel",""),ylabel=f.get("ylabel",""))
    return r
