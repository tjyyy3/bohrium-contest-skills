"""Estimate line or stick data from a calibrated PNG or JPEG, offline."""
import sys
sys.dont_write_bytecode = True
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from axes import Axis, frame, number, pick, rectangle, runs
from draw import render
from ink import series, separate, clean, sticks, trace, color, sample_named_colors
from verify import audit


def run(image,metadata,out):
    meta = json.loads(metadata.read_text(encoding="utf-8-sig"))
    if not isinstance(meta,dict):
        raise ValueError("meta.json must contain an object")
    with Image.open(image) as im:
        if im.format not in ("PNG","JPEG"):
            raise ValueError("Input must be PNG or JPEG")
        size = im.size
        rgba = im.convert("RGBA")
        rgb = np.asarray(Image.alpha_composite(Image.new("RGBA",size,"white"),rgba).convert("RGB"))
    notes = []
    box,dark = frame(rgb,meta)
    l,t,r,b = map(round,box)
    axes = [Axis(meta,k,box,dark,notes) for k in "xy"]
    xaxis,yaxis = axes
    legend = meta.get("legend",True)
    if isinstance(legend,dict):
        meta["legend"] = pick(legend,"show","visible",default=True)
        bounds = pick(legend,"box","bbox","bounds")
        if bounds is not None:
            meta["legend_box"] = bounds
    excluded = list(meta.get("exclude",[]))
    bounds = pick(meta,"legend_box","legend_bbox")
    if bounds is not None:
        meta["legend_box"] = rectangle(bounds)
        excluded.append(meta["legend_box"])
    specs = list(series(meta))
    roi = np.s_[t:b+1,l:r+1]
    sample_named_colors(rgb[roi],specs,notes)
    inks = {}
    for s in specs:
        by_kind = inks.setdefault(s["rgb"],{})
        if s["sticks"] in by_kind:
            raise ValueError("Same color and type for multiple series. Isolate visible regions and run separately")
        by_kind[s["sticks"]] = s
    unique = [next(iter(v.values())) for v in inks.values()]
    masks = dict(zip(inks,separate(rgb[roi],unique)))
    planes = []
    for s in specs:
        mask = masks[s["rgb"]]
        if len(inks[s["rgb"]])>1:
            mask = mask.copy()
            if s["sticks"]:
                s.setdefault("min_height",max(8,(b-t)//48))
                notes.append("Shared color: check stick tips where a curve crosses or touches a vertical stroke.")
            else:
                # Remove tall uninterrupted stems that reach the declared
                # baseline. Leave gaps at the intersections, never fill CSV.
                twin = inks[s["rgb"]][True]
                base = yaxis.pixel(number(twin["baseline"])) if "baseline" in twin else (
                    box[3] if yaxis.log else float(np.clip(yaxis.pixel(0),box[1],box[3])))
                min_h = int(twin.get("min_height",max(8,(b-t)//48)))
                for x in np.flatnonzero((mask>.2).sum(0)>=min_h):
                    for a,z in runs(mask[:,x]>.15):
                        if z-a>=min_h and t+a-4<=base<=t+z+4:
                            mask[a:z,x] = 0
        planes.append(mask)
    if "grid_color" in meta:
        meta["grid_color"] = "#%02x%02x%02x" % color(meta["grid_color"])
    if "grid" not in meta:
        values = rgb[roi]
        neutral = (np.ptp(values,axis=2)<18)&(values.min(2)>125)&(values.max(2)<242)
        meta["grid"] = bool((neutral.mean(0)>.70).sum()>=2 and (neutral.mean(1)>.70).sum()>=2)
    rows,records,summary = [],[],[]
    partial = False
    if "boxed" not in meta:
        meta["boxed"] = bool(dark[t,l:r].mean()>.5 and dark[t:b,r].mean()>.5)
    for s,plane in zip(specs,planes):
        clean(plane,s,dark[roi],(l,t),excluded)
        base = box[3]
        if s["sticks"]:
            if "baseline" in s:
                value = number(s["baseline"])
                if yaxis.log and value<=0:
                    raise ValueError("Log baseline must be positive")
                base = yaxis.pixel(value)
                if not box[1]-2<=base<=box[3]+2:
                    raise ValueError(f"Baseline outside plot for {s['name']}")
                base = float(np.clip(base,box[1],box[3]))
            elif not yaxis.log:
                base = float(np.clip(yaxis.pixel(0),box[1],box[3]))
            points = sticks(plane,s,base-t,rgb[roi])
            branches = [points] if points else []
        else:
            branches = trace(plane,s)
        paths = []
        for branch in branches:
            path = []
            for u,v,width in branch:
                px = float(min(box[2],max(box[0],l+u)))
                py = float(min(box[3],max(box[1],t+v)))
                path.append((px,py,width))
                rows.append((s["name"],xaxis.value(px),yaxis.value(py)))
            paths.append(path)
        records.append((s,paths,base))
        count = sum(map(len,paths))
        stats = dict(name=s["name"],color=s["color"],kind="stick" if s["sticks"] else "line",
                     points=count,branches=len(paths))
        if s["sticks"]:
            stats["baseline_px"] = base
            stats["baseline"] = yaxis.value(base)
        elif count:
            xs = sorted(set(q[0] for path in paths for q in path))
            stats["column_coverage"] = len(xs)/(r-l+1)
            stats["max_gap_px"] = float(max(np.diff(xs),default=0))
            spans = [q[2] for path in paths for q in path]
            if np.quantile(spans,.50)>max(12,(b-t)*.05):
                notes.append(f"{s['name']}: very dense trace. Check unresolved turns and amplitudes.")
            if stats["max_gap_px"]>max(15,(r-l)*.05) or stats["column_coverage"]<.5:
                notes.append(f"{s['name']}: sparse or interrupted line. Check gaps, dashes and exclusions.")
        summary.append(stats)
        if not count:
            partial = True
            notes.append(f"No supported observations for {s['name']}")
    if not all(math.isfinite(x) and math.isfinite(y) for _,x,y in rows):
        raise ValueError("Nonfinite coordinates. Check axis ranges")
    files = ["data.csv","figure.svg"]
    targets = [(out/file).resolve() for file in files+["result.json"]]
    if any(p in targets for p in (image.resolve(),metadata.resolve())):
        raise ValueError("Choose an output directory separate from input files")
    out.mkdir(parents=True,exist_ok=True)
    with (out/"data.csv").open("w",encoding="utf-8",newline="") as f:
        writer = csv.writer(f,lineterminator="\n")
        writer.writerow(["series","x","y"])
        writer.writerows(rows)
    render(out/"figure.svg",size,box,axes,records,meta)
    result = dict(status="partial" if partial else "ok",files=files,
                  sources=[image.name,metadata.name],plot_box=box,
                  axes={k:vars(ax) for k,ax in zip("xy",axes)},series=summary,
                  legend=bool(meta.get("legend",True)),
                  uncertainty="Raster estimates only. Inspect calibration, missing ink, crossings and occlusions.",
                  warnings=notes)
    if "case_id" in meta:
        result["case_id"] = meta["case_id"]
    result["checks"] = audit(image,out,result)
    for row in result["checks"]:
        if row["support_3px"]<.85:
            notes.append(f"Review colour and alignment for {row['name']}")
            result["status"] = "partial"
    (out/"result.json").write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n",
                                  encoding="utf-8")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("image",type=Path,help="PNG or JPEG chart")
    cli.add_argument("meta",type=Path,help="UTF-8 JSON axis and series description")
    cli.add_argument("out",type=Path,help="destination for data.csv, figure.svg and result.json")
    args = cli.parse_args()
    try:
        answer = run(args.image,args.meta,args.out)
    except (ValueError,OSError,TypeError,IndexError,KeyError,OverflowError) as exc:
        cli.error(str(exc))
    print(json.dumps({k:answer[k] for k in ("status","plot_box","series","warnings")},ensure_ascii=False))
    return 0 if answer["status"]=="ok" else 2


if __name__=="__main__":
    sys.exit(main())
