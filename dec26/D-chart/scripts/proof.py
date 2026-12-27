"""Read the saved vector file, independently projecting data through the recorded axes."""
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image, ImageStat

from source import fail

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
COMMAND = re.compile(r"([ML])\s*("+NUMBER+r")[ ,]+("+NUMBER+r")")


def fraction(value,limits,scale):
    a,b=limits
    if scale=="log":
        return math.log(value/a)/math.log(b/a)
    return (value-a)/(b-a)


def check_svg(path,proof,elements):
    root=ET.parse(path).getroot()
    nodes={e.get("id"): e for e in root.iter() if e.get("id")}
    _,_,w,h=map(float,root.get("viewBox").split())
    if abs(w-proof["points"][0])>.01 or abs(h-proof["points"][1])>.01:
        fail("SVG physical size mismatch")
    labels=["".join(e.itertext()).strip() for e in root.findall(".//{*}text")]
    if not labels or any(x not in labels for x in proof["labels"] if x):
        fail("Missing editable SVG axis, legend or title text")
    x0,y0,dx,dy=proof["axes_pt"]
    count=0
    worst=0.
    by_gid={}
    for row in elements:
        by_gid.setdefault(row["gid"],[]).append(row)
    for gid,rows in by_gid.items():
        if gid not in nodes:
            fail(f"Missing SVG group {gid}")
        node=nodes[gid]
        if node.get("transform"):
            fail("Unexpected group transform: "+gid)
        expected=[]
        for r in rows:
            x=x0+dx*fraction(float(r["x"]),proof["xlim"],proof["xscale"])
            y=h-y0-dy*fraction(float(r["y"]),proof["ylim"],proof["yscale"])
            if not (x0-.01<=x<=x0+dx+.01 and h-y0-dy-.01<=y<=h-y0+.01):
                fail(f"{gid}: data or interval clipped. Widen limits.")
            expected.append((r["op"],x,y))
        layer=rows[0]["layer"]
        if layer in ("points","curve"):
            uses=list(node.findall(".//{*}use"))
            if len(uses)!=len(expected):
                fail(f"{gid} marker count {len(uses)} vs {len(expected)}")
            for u,(_,x,y) in zip(uses,expected):
                if u.get("transform"):
                    fail("Unexpected marker transform")
                worst=max(worst,abs(float(u.get("x"))-x),abs(float(u.get("y"))-y))
                count+=1
        if layer!="points":
            p=node.find("{*}path")
            if p is None:
                fail(f"{gid}: path not found")
            seq=COMMAND.findall(p.get("d",""))
            if len(seq)!=len(expected) or [z[0] for z in seq]!=[z[0] for z in expected]:
                fail(f"{gid}: vertex or gap mismatch, {len(seq)} vs {len(expected)}")
            for (_,sx,sy),(_,x,y) in zip(seq,expected):
                worst=max(worst,abs(float(sx)-x),abs(float(sy)-y))
                count+=1
        if worst>.01:
            fail(f"{gid}: SVG coordinate error {worst:.5g} pt")
        if rows[0].get("color"):
            styles=[e.get("style","") for e in node.iter()]
            if not any(rows[0]["color"].lower() in z.lower() for z in styles):
                fail(f"{gid}: missing expected series or cell color")
    if not count:
        fail("No source marks")
    return dict(svg_groups=len(by_gid),checked_coordinates=count,max_error_pt=worst,
                editable_text_nodes=len(labels),tolerance_pt=.01)


def check_files(folder,proof,elements):
    folder=Path(folder)
    audit=check_svg(folder/"figure.svg",proof,elements)
    with Image.open(folder/"figure.png") as im:
        dpi=im.info.get("dpi",(0,0))
        pix=tuple(v*proof["dpi"]/72 for v in proof["points"])
        if min(dpi)<299.95 or max(abs(x-proof["dpi"]) for x in dpi)>.05 or max(abs(x-y) for x,y in zip(im.size,pix))>1:
            fail("PNG pixel size or dpi mismatch")
        im.load()
        if ImageStat.Stat(im.convert("L")).stddev[0]<1:
            fail("PNG appears empty")
        audit.update(png_px=im.size,png_dpi=dpi)
    pdf=(folder/"figure.pdf").read_bytes()
    if not pdf.startswith(b"%PDF-") or b"/Type3 " in pdf or b"/FontFile2" not in pdf:
        fail("PDF requires an embedded TrueType font. Choose an installed TTF family.")
    box=re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)",pdf)
    if not box or any(abs(float(a)-b)>.01 for a,b in zip(box.groups(),proof["points"])):
        fail("PDF MediaBox mismatch")
    audit["pdf_truetype_streams"]=pdf.count(b"/FontFile2")
    return audit
