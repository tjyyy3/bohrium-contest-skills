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
        require(node.tag in {"svg","g","title","line","polyline","clipPath","defs","text","rect","circle"},
                "Unexpected SVG primitive")
        for key,value in node.attrib.items():
            require(key not in ("opacity","visibility","display","stroke-opacity","fill-opacity")
                    and (key!="transform" or node.tag=="text" and value.startswith("rotate(-90 ")),
                    "Unexpected hidden or transformed object")
            require(not key.lower().startswith("on") and key.split("}")[-1] not in ("href","style"),
                    "External or scripted SVG attribute")
            require("url(" not in value.lower() or (key=="clip-path" and value=="url(#plot-clip)") or
                    key=="data-series","Unexpected SVG reference")
            if key in ("x","y","x1","y1","x2","y2","cx","cy","r","font-size","stroke-width","width","height"):
                require(np.isfinite(float(value)),"Nonfinite SVG coordinate")
                if key in ("r","font-size","stroke-width","width","height"):
                    require(float(value)>0,"SVG size must be positive")
    require(root.tag=="svg" and (int(root.get("width")),int(root.get("height")))==(w,h),"Canvas mismatch")
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    require(len(set(ids))==len(ids),"Duplicate SVG id")
    texts = [z.text for z in root.iter("text")]
    container = root.find("./g[@id='data']")
    require(container is not None and container.get("clip-path")=="url(#plot-clip)" and
            all(e.tag=="g" for e in container),"Missing data groups or plot clipping")
    groups = container.findall("g")
    expected = [s["name"] for s in info["series"] if s["points"]]
    require(expected==[g.get("data-series") for g in groups],"Series/order mismatch")
    if info.get("legend"):
        labels = [e.text for e in root.findall("./g[@id='legend']/text")]
        require(labels==expected,"Editable legend mismatch")
        swatches = [e.get("stroke") for e in root.find("./g[@id='legend']") if e.tag in ("line","rect")]
        require(swatches==[s["color"] for s in info["series"] if s["points"]],"Legend colour mismatch")
    l,t,r,b = info["plot_box"]
    clip = root.find("./defs/clipPath[@id='plot-clip']/rect")
    require(clip is not None and np.allclose([float(clip.get(k)) for k in ("x","y","width","height")],
            [l,t,r-l,b-t],atol=1e-5,rtol=0),"Incorrect clipping rectangle")
    for key,ax in info["axes"].items():
        horizontal = key=="x"
        attr = "x1" if horizontal else "y1"
        tick_lines = [e for e in root.findall("./g[@id='axes']/line") if e.get("data-tick")==key]
        for line in tick_lines:
            require(line.get(attr)==line.get(attr[0]+"2"),"Slanted tick")
            displacement = float(line.get("y2"))-b if horizontal else l-float(line.get("x1"))
            anchor = float(line.get("y1"))-b if horizontal else float(line.get("x2"))-l
            require(abs(anchor)<1e-5 and displacement!=0 and
                    (displacement<0)==(ax.get("tick_direction")=="in"),"Tick direction or base mismatch")
        grid = root.find("./g[@id='grid']")
        strips = [e for e in grid if e.get(attr)==e.get(attr[0]+"2")]
        require(len(strips)==(len(ax["ticks"]) if info.get("grid",{}).get(key) else 0),"Grid count mismatch")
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
            require(name in data,"Unknown CSV series")
            data[name].append([float(x),float(y)])
    report = []
    for spec,group in zip([s for s in info["series"] if s["points"]],groups,strict=True):
        name = spec["name"]
        require(group.get("stroke")==spec["color"],"Ink mismatch")
        require(group.get("data-kind")==spec["kind"],"Data primitive type mismatch")
        primitives = {"rect"} if spec.get("outline") else (
            {"line"} if spec["kind"]=="stick" else {"polyline","circle"})
        require(all(e.tag=="title" or (e.tag in primitives and e.get("stroke",spec["color"])==spec["color"])
                    for e in group),"Unexpected data primitive or colour")
        points = []
        if spec.get("outline"):
            for rect in group.findall("rect"):
                x = float(rect.get("x"))+float(rect.get("width"))/2
                top = float(rect.get("y"))
                bottom = top+float(rect.get("height"))
                base = spec["baseline_px"]
                require(min(abs(top-base),abs(bottom-base))<1e-4,"Open bar baseline mismatch")
                points.append((x,bottom if abs(top-base)<1e-4 else top))
        elif spec["kind"]=="stick":
            for line in group.findall("line"):
                require(line.get("x1")==line.get("x2") and
                        abs(float(line.get("y1"))-spec["baseline_px"])<1e-4,"Stick base mismatch")
                points.append((float(line.get("x2")),float(line.get("y2"))))
        else:
            for item in group.findall("polyline"):
                p = [tuple(map(float,v.split(","))) for v in item.get("points").split()]
                points.extend(p[:1] if len(p)==2 and p[0]==p[1] else p)
        require(len(points)==len(data[name])==spec["points"],"Point count mismatch")
        circles = group.findall("circle")
        require(len(circles)==spec.get("markers",0),"Marker count mismatch")
        for obj in circles:
            centre = np.array([float(obj.get("cx")),float(obj.get("cy"))])
            require(np.min(np.linalg.norm(np.array(points)-centre,axis=1))<.002,"Marker not on data")
        x,y = np.array(data[name]).T
        require(np.isfinite(x).all() and np.isfinite(y).all(),"Nonfinite CSV value")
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
    try:
        info = json.loads((args.folder/"result.json").read_text(encoding="utf-8"))
        checks = audit(args.image,args.folder,info)
    except (ValueError,OSError,KeyError,TypeError,IndexError,ET.ParseError,csv.Error,StopIteration) as exc:
        parser.error(str(exc) or "Incomplete data")
    print(json.dumps(checks,indent=2))
    if info["status"]!="ok":
        sys.exit("Review warnings and missing series in result.json")
