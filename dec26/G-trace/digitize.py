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

from axes import supplied_box, correct_snapping, neutral_ink, Axis, frame, number, pick, rectangle, runs
from draw import render
from ink import measure_width, series, separate, clean, sticks, trace, color, sample_named_colors
from verify import audit


def validate_json(value):
    if isinstance(value,dict):
        for key,child in value.items():
            validate_json(key)
            validate_json(child)
    elif isinstance(value,list):
        for child in value:
            validate_json(child)
    elif isinstance(value,str):
        if any(ord(c)<32 and c not in "\t\n\r" or 0xd800<=ord(c)<=0xdfff or
               ord(c) in (0xfffe,0xffff) for c in value):
            raise ValueError("Invalid XML character in metadata")
    elif isinstance(value,float) and not math.isfinite(value):
        raise ValueError("Use finite JSON numbers")


def run(image,metadata,out):
    meta = json.loads(metadata.read_text(encoding="utf-8-sig"))
    validate_json(meta)
    if not isinstance(meta,dict):
        raise ValueError("meta.json must contain an object")
    meta = {k:v for k,v in meta.items() if v is not None}
    for key in ("legend","legend_box","grid","grid_color","boxed","title","font_family","font_size",
                "axis_width","remove_grid","case_id"):
        option = pick(meta,key)
        if option is not None:
            meta[key] = option
    for key in ("font_size","axis_width"):
        if key in meta:
            meta[key] = number(meta[key])
            if meta[key]<=0:
                raise ValueError(f"{key} must be positive")
    with Image.open(image) as im:
        if im.format not in ("PNG","JPEG"):
            raise ValueError("Input must be PNG or JPEG")
        jpeg = im.format=="JPEG"
        size = im.size
        rgba = im.convert("RGBA")
        rgb = np.asarray(Image.alpha_composite(Image.new("RGBA",size,"white"),rgba).convert("RGB"))
    notes = []
    box,dark = frame(rgb,meta)
    l,t,r,b = map(round,box)
    tone = neutral_ink(rgb)
    axes = [Axis(meta,k,box,tone,notes) for k in "xy"]
    correct_snapping(axes,box,tone,meta,notes)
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
    masks = dict(zip(inks,separate(rgb[roi],unique,jpeg,notes)))
    if jpeg:
        for s in specs:
            s.setdefault("min_mass",.22)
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
    grid = meta.get("grid")
    if grid is None:
        # Only count long neutral lines on interior major ticks. A faint
        # fringe next to the four frame spines is not evidence of a grid.
        values = rgb[roi]
        neutral = (np.ptp(values,axis=2)<18)&(values.min(2)>72)&(values.max(2)<242)
        grid = {}
        for k,axis,bands,offset in [("x",xaxis,neutral.T,l),("y",yaxis,neutral,t)]:
            profile = bands[:,3:-3].mean(1) if bands.shape[1]>6 else np.zeros(len(bands))
            marks = [round(v)-offset for v in axis.tick_pixels if 4<=round(v)-offset<len(bands)-4]
            hits = sum(profile[q-1:q+2].max()>.65 for q in marks)
            grid[k] = bool(marks and hits>=min(2,len(marks)) and hits>=len(marks)*.4)
    elif isinstance(grid,bool):
        grid = {"x":grid,"y":grid}
    elif not isinstance(grid,dict):
        raise ValueError("grid must be true, false, or an object with x/y flags")
    meta["grid"] = {k:bool(grid.get(k,False)) for k in "xy"}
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
            measure_width(rgb[roi],branches,s)
        if "observed_rings" in s:
            s["observed_rings"] = [(x+l,y+t,radius,width) for x,y,radius,width in s["observed_rings"]]
            notes.append(f"{s['name']}: hollow markers measured at their centres. Inspect or set marker=false.")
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
            if "outline_width" in s:
                stats["outline"] = True
                notes.append(f"{s['name']}: paired capped edges as open bars. Set outline=false to disable.")
            stats["baseline_px"] = base
            stats["baseline"] = yaxis.value(base)
        elif count:
            if "linewidth" in s or "width" in s:
                stats["stroke_width_px"] = float(pick(s,"linewidth","width"))
            if "observed_rings" in s:
                stats["markers"] = len(s["observed_rings"])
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
    # Rendering validates the supplied display style before writing the table.
    render(out/"figure.svg",size,box,axes,records,meta)
    with (out/"data.csv").open("w",encoding="utf-8",newline="") as f:
        writer = csv.writer(f,lineterminator="\n")
        writer.writerow(["series","x","y"])
        writer.writerows(rows)
    result = dict(status="partial" if partial else "ok",files=files,
                  sources=[image.name,metadata.name],plot_box=box,
                  frame_method="provided" if supplied_box(meta) is not None else "detected",
                  axes={k:vars(ax) for k,ax in zip("xy",axes)},series=summary,
                  legend=bool(meta.get("legend",True)),grid=meta["grid"],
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
    except (ValueError,OSError,TypeError,IndexError,KeyError,OverflowError,ZeroDivisionError) as exc:
        cli.error(str(exc))
    print(json.dumps({k:answer[k] for k in ("status","plot_box","series","warnings")}))
    return 0 if answer["status"]=="ok" else 2


if __name__=="__main__":
    sys.exit(main())
