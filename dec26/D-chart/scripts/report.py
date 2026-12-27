"""Stand-alone captions and case-level evidence."""
from collections import Counter
from model import ERRORS


def caption(p,f,r,info,issues):
    k=r["kind"]
    s=[f.get("title") or f["question"],f'Question: {f["question"]}',
       f'Source: {p["source_note"]} ({info["file"]}'+(f', {info["table"]}' if "table" in info else "")+
       f', {info["records"]} records). Analysis unit: {p["analysis_unit"]}']
    s.append(f'Axes: {r["xlabel"] or "categories"} / {r["ylabel"] or "categories"}.')
    if f.get("where"):
        s.append(f'Filtered by raw values {f["where"]}.')
    if f.get("wide"):
        s.append(f'Wide columns: {f["wide"]}.')
    if rel:=f.get("relative"):
        mode={"percent":"100 × (end − start) / start (%)","delta":"end − start",
              "ratio":"end / start"}[rel["mode"]]
        s.append(f'Paired within unit by {rel["by"]} from {rel["at"]} to {rel["end"]}: {mode}. '
                 'Compute each change before summarizing units. Only complete eligible pairs enter.')
    if k in ("compare","bar","paired","trend"):
        m={"compare":"Open markers are individual units (horizontal offsets for visibility), filled markers",
           "paired":"Thin lines connect matched units in the indicated order, filled markers",
           "bar":"Bars from zero","trend":"Markers at actual x positions"}[k]
        s.append(f'{m} show the {r["stat"]}. Error bars: {ERRORS[r["error"]]}.')
        if r["error"]!="none":
            s.append("Intervals omitted for n < 2.")
        if r["error"]=="ci95":
            s.append("Pointwise t intervals assume independent units and approximately normal unit means. No multiplicity adjustment.")
        if k=="trend":
            gap=f' or gaps > {f["max_gap"]} '+("days" if f.get("date") else "x units") if f.get("max_gap") else ""
            s.append("Lines link observations, broken at missing levels"+gap+". No imputation.")
    elif k=="scatter":
        s.append("One marker per analysis unit. Coincident markers may overlap. Pearson r describes linear association only.")
    elif k=="share":
        s.append("Percent of distinct eligible units within each series. Missing categories are excluded from numerator and denominator.")
    elif k=="hist":
        s.append("Counts in common-width bins [left, right), with the final right edge included.")
    else:
        s.append("Pairwise complete Pearson correlation r, scale −1 to +1. Cell text gives r and pair count. "
                 "NA indicates insufficient pairs or zero variance. Pair populations can differ.")
        s.append("Variables: "+", ".join(r["labels"])+".")
    if p.get("replicates")=="mean" and k not in ("share","correlation"):
        s.append("Technical repeats averaged within each unit and cell before aggregation.")
    if r["series"]:
        counts=[]
        for j,group in enumerate(r["series"]):
            marks=[m for m in r["marks"] if m["series"]==group]
            name=group or "All"
            if k in ("share","hist","scatter"):
                label=f'{name} n={r["totals"][j]["observations"]}'
            else:
                nums=[m["n"] for m in marks]
                if len(nums)<=12 and not f.get("date"):
                    label=name+" n by x: "+", ".join(f'{m["x"]}={m["n"]}' for m in marks)
                else:
                    label=f"{name} n={min(nums)}–{max(nums)} per x (see marks.csv)"
            counts.append(label)
        s.append("Sample sizes. "+" | ".join(counts)+".")
    if ref:=f.get("reference"):
        s.append(f'Dashed line: {ref["label"]} = {ref["value"]} ({ref["source"]}).')
    for a in f.get("annotations",[]):
        s.append(f'Mark {a["mark"]}: {a["text"]} ({a["source"]}).')
    if f.get("note"):
        s.append(f["note"])
    if issues:
        s.append("Quality events (not necessarily unique records): "+
                 ", ".join(f"{k}={n}" for k,n in sorted(Counter(i["issue"] for i in issues).items()))+
                 ". See issues.csv for actions.")
    s.extend(r["warnings"])
    s.append("Descriptive evidence only. No automatic significance or causal claim.")
    return "\n".join(s)+"\n"


def outcome(r,f,preflight):
    name=r["id"]
    vals=[m["y"] for m in r["marks"] if m["y"] is not None]
    item=dict(id=name,question=r["question"],kind=r["kind"],choice=r["reason"],
              axes=[r["xlabel"],r["ylabel"]],series=r["totals"],warnings=r["warnings"],
              excluded_by_selection=r["filtered_out"],source_fields={
                  k:f[k] for k in ("x","y","group","wide","cols","where","relative") if k in f},
              artifacts={fn:f"{name}/{fn}" for fn in (
                  "figure.svg","figure.pdf","figure.png","caption.txt","marks.csv","units.csv",
                  "axes.json","elements.csv","preflight.json")},preflight=preflight)
    if vals:
        item["plotted_range"]=[min(vals),max(vals)]
    if len(r["marks"])<=24:
        item["values"]=[{k:v for k,v in row.items() if k!="records"} for row in r["marks"]]
    if r["kind"] in ("bar","compare","trend","paired"):
        item.update(stat=r["stat"],interval=ERRORS[r["error"]])
    return item
