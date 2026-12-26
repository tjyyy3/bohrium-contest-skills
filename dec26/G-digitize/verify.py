"""Independent CSV to SVG reprojection and local source colour support."""
import sys
sys.dont_write_bytecode = True
import csv
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageColor


def require(ok,message):
    if not ok:
        raise ValueError(message)


def project(v,axis,a,b):
    lo,hi = axis["limits"]
    if axis["log"]:
        lo,hi = np.log([lo,hi])
        v = np.log(v)
    return a+(b-a)*(v-lo)/(hi-lo)


def audit(image,out,info):
    with Image.open(image) as im:
        source = np.array(Image.alpha_composite(Image.new("RGBA",im.size,"white"),
                                                im.convert("RGBA")).convert("RGB"))
    h,w = source.shape[:2]
    root = ET.parse(out/"figure.svg").getroot()
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
        require(node.tag in {"svg","g","title","line","polyline","clipPath","defs","text","rect"},
                "Unexpected SVG primitive")
    require(root.tag=="svg" and (int(root.get("width")),int(root.get("height")))==(w,h),"Canvas mismatch")
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    require(len(set(ids))==len(ids),"Duplicate SVG id")
    texts = [z.text for z in root.iter("text")]
    groups = root.findall("./g[@id='data']/g")
    expected = [s["name"] for s in info["series"] if s["points"]]
    require(expected==[g.get("data-series") for g in groups],"Series/order mismatch")
    if info.get("legend"):
        labels = [e.text for e in root.findall("./g[@id='legend']/text")]
        require(labels==expected,"Editable legend mismatch")
    l,t,r,b = info["plot_box"]
    for key,ax in info["axes"].items():
        horizontal = key=="x"
        attr = "x1" if horizontal else "y1"
        tick_lines = [e for e in root.findall("./g[@id='axes']/line")
                      if e.get(attr)==e.get(attr[0]+"2") and
                      (float(e.get("y2"))>b if horizontal else float(e.get("x1"))<l)]
        positions = [float(e.get(attr)) for e in tick_lines]
        require(len(positions)==len(ax["ticks"]),"Tick count mismatch")
        for p,(v,label) in zip(positions,ax["ticks"]):
            q = project(v,ax,l,r) if horizontal else project(v,ax,b,t)
            require(abs(q-p)<.002,"Tick position mismatch")
        for text in [ax["label"]]+[label for _,label in ax["ticks"]]:
            require(not text or text in texts,f"Missing editable text {text}")
    data = {k:[] for k in expected}
    with (out/"data.csv").open(encoding="utf-8",newline="") as f:
        reader = csv.reader(f)
        require(next(reader)==["series","x","y"],"CSV header")
        for name,x,y in reader:
            data[name].append([float(x),float(y)])
    report = []
    for spec,group in zip([s for s in info["series"] if s["points"]],groups,strict=True):
        name = spec["name"]
        require(group.get("stroke")==spec["color"],"Ink mismatch")
        points = []
        if spec["kind"]=="stick":
            for line in group.findall("line"):
                require(line.get("x1")==line.get("x2") and
                        abs(float(line.get("y1"))-spec["baseline_px"])<1e-4,"Stick base mismatch")
                points.append((float(line.get("x2")),float(line.get("y2"))))
        else:
            for item in group.findall("polyline"):
                p = [tuple(map(float,v.split(","))) for v in item.get("points").split()]
                points.extend(p[:1] if len(p)==2 and p[0]==p[1] else p)
        require(len(points)==len(data[name])==spec["points"],"Point count mismatch")
        x,y = np.array(data[name]).T
        px = project(x,info["axes"]["x"],l,r)
        py = project(y,info["axes"]["y"],b,t)
        require(((px>=l-.01)&(px<=r+.01)&(py>=t-.01)&(py<=b+.01)).all(),"Out of bounds")
        error = np.linalg.norm(np.c_[px,py]-points,axis=1)
        require(error.max()<.002,"CSV / SVG disagreement")
        # Search the original raster directly, without using the segmentation mask.
        # The score measures proximity to similar ink, not true numeric accuracy.
        target = np.array(ImageColor.getrgb(spec["color"]),float)
        nearest = np.full(len(x),5.)
        for dx in range(-4,5):
            for dy in range(-4,5):
                u = np.clip(np.rint(px).astype(int)+dx,0,w-1)
                v = np.clip(np.rint(py).astype(int)+dy,0,h-1)
                ink = source[v,u].astype(float)
                # JPEG chroma subsampling can desaturate narrow strokes.
                # Require actual contrast and a similar hue even for light ink.
                shade = ink-ink.mean(axis=1)[:,None]
                chroma = target-target.mean()
                if np.ptp(target)>16:
                    dot = shade@chroma
                    norm = np.linalg.norm(shade,axis=1)*np.linalg.norm(chroma)
                    ok = (dot>.85*norm)&(np.ptp(ink,axis=1)>10)&(ink.min(1)<241)
                else:
                    ok = (np.ptp(ink,axis=1)<27)&(abs(ink.mean(1)-target.mean())<85)&(ink.min(1)<238)
                nearest[ok] = np.minimum(nearest[ok],np.hypot(u-px,v-py)[ok])
        report.append(dict(name=name,points=len(x),csv_svg_rmse_px=float(np.sqrt(np.mean(error**2))),
                           support_3px=float(np.mean(nearest<=3)),
                           ink_rmse_px_capped5=float(np.sqrt(np.mean(nearest**2)))))
    return report


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image",type=Path)
    parser.add_argument("folder",type=Path)
    args = parser.parse_args()
    info = json.loads((args.folder/"result.json").read_text(encoding="utf-8"))
    print(json.dumps(audit(args.image,args.folder,info),indent=2,ensure_ascii=False))
    if info["status"]!="ok":
        sys.exit("Review warnings and missing series in result.json")
