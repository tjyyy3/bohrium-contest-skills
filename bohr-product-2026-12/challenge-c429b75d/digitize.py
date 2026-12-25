"""Offline command line entry point."""
import sys
sys.dont_write_bytecode = True
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image
from axes import Axis, frame
from draw import render, previews
from trace import series, separate, clean, sticks, trace
from verify import audit


def run(image, metadata, out, preview=False):
    meta = json.loads(metadata.read_text(encoding="utf-8-sig"))
    with Image.open(image) as im:
        rgba = im.convert("RGBA")
        rgb = np.asarray(Image.alpha_composite(Image.new("RGBA",im.size,"white"),rgba).convert("RGB"))
    box,dark = frame(rgb,meta)
    l,t,r,b = map(round,box)
    axes = [Axis(meta,k,box,dark) for k in "xy"]
    xaxis,yaxis = axes
    specs = list(series(meta))
    roi = np.s_[t:b+1,l:r+1]
    planes = separate(rgb[roi],specs)
    excluded = list(meta.get("exclude",[]))
    if meta.get("legend_box"):
        excluded.append(meta["legend_box"])
    rows,records,notes,summary = [],[],[],[]
    if "boxed" not in meta:
        meta["boxed"] = bool(dark[t,l:r].mean()>.5 and dark[t:b,r].mean()>.5)
    for s,plane in zip(specs,planes):
        clean(plane,s,dark[roi],(l,t),excluded)
        base = box[3]
        if s["sticks"]:
            if "baseline" in s:
                base = yaxis.pixel(float(s["baseline"]))
            elif not yaxis.log:
                base = float(np.clip(yaxis.pixel(0),box[1],box[3]))
            points = sticks(plane,s,base-t)
            branches = [points] if points else []
        else:
            branches = trace(plane,s)
        paths = []
        for branch in branches:
            path = []
            for u,v,width in branch:
                px = min(box[2],max(box[0],l+u))
                py = min(box[3],max(box[1],t+v))
                path.append((px,py,width))
                rows.append((s["name"],xaxis.value(px),yaxis.value(py)))
            paths.append(path)
        records.append((s,paths,base))
        count = sum(map(len,paths))
        summary.append(dict(name=s["name"],color=s["color"],kind="stick" if s["sticks"] else "line",
                            points=count,branches=len(paths),baseline_px=base))
        if not count:
            notes.append(f"No supported observations for {s['name']}")
    if not all(math.isfinite(x) and math.isfinite(y) for _,x,y in rows):
        raise ValueError("Nonfinite value. Check axis ranges.")
    out.mkdir(parents=True,exist_ok=True)
    with (out/"data.csv").open("w",encoding="utf-8",newline="") as f:
        csv.writer(f,lineterminator="\n").writerows([("series","x","y"),*rows])
    render(out/"figure.svg",im.size,box,axes,records,meta)
    files = ["data.csv","figure.svg"]
    if preview:
        previews(out/"figure.svg")
        files += ["figure.pdf","figure.png"]
    result = dict(status="partial" if notes else "ok",files=files,
                  sources=[image.name,metadata.name],plot_box=box,
                  axes={k:vars(ax) for k,ax in zip("xy",axes)},series=summary,
                  uncertainty="Raster estimates, not raw measurements. Check tick assumptions, overlaps and gaps.",
                  warnings=notes)
    if "case_id" in meta:
        result["case_id"] = meta["case_id"]
    checks = audit(image,out,result)
    result["checks"] = checks
    for s in checks:
        if s["support_3px"]<.85:
            notes.append(f"Review colour and alignment for {s['name']}")
            result["status"] = "partial"
    (out/"result.json").write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n",
                                  encoding="utf-8")
    return result


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("image",type=Path)
    cli.add_argument("meta",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--preview",action="store_true",help="Also export vector PDF and PNG via PyMuPDF")
    args = cli.parse_args()
    answer = run(args.image,args.meta,args.out,args.preview)
    print(json.dumps({k:answer[k] for k in ("status","plot_box","checks","warnings")},ensure_ascii=False))
    if answer["status"]!="ok":
        sys.exit(2)
