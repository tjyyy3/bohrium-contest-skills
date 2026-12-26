"""Make four synthetic charts locally, call the real CLI and measure its output."""
import sys
sys.dont_write_bytecode = True
import argparse
import csv
import json
from pathlib import Path
import subprocess
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from verify import audit, require


def chart(folder, mode):
    # Pixel centres of the drawing frame. No box or tick pixels are sent to the solver.
    left, top, right, bottom = 76, 36, 576, 300
    width, height = right-left, bottom-top
    img = Image.new("RGB", (615, 358), "white")
    pen = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=13)
    except TypeError:
        font = ImageFont.load_default()

    def label(x, y, text, align=.5):
        bounds = pen.textbbox((0, 0), text, font=font)
        pen.text((x-align*(bounds[2]-bounds[0])-bounds[0], y-(bounds[1]+bounds[3])/2),
                 text, font=font, fill="#202834")

    def stroke(x1, y1, x2, y2, col, thick=1):
        pen.line((x1,y1,x2,y2), fill=col, width=thick)

    log = mode=="log"
    relative = mode in ("sticks","mixed")
    xticks = list(range(0, 11, 2))
    yticks = [.01,.1,1,10,100] if log else ([] if relative else [0,2,4,6,8])
    yscale = "log10" if log else "height_fraction" if relative else "linear"
    ylabel = "Relative height" if relative else "Signal"
    title = {"log":"Crossing profiles", "sticks":"Reference spectrum",
             "thin":"Single thin trace", "mixed":"Profile and reference peaks"}[mode]
    meta = dict(title=title, x_axis=dict(label="Time (s)", ticks=xticks),
                y_axis=dict(label=ylabel, scale=yscale, ticks=yticks), series=[])
    label((left+right)//2, 15, title)
    label((left+right)//2, 342, "Time (s)")
    label(39, 15, ylabel)
    ink = "#202834"
    for i,x in enumerate(xticks):
        q = left+i*width//(len(xticks)-1)
        stroke(q,top,q,bottom,"#e0e4e8")
        stroke(q,bottom,q,bottom+6,ink)
        label(q,bottom+18,str(x))
    for i,y in enumerate(yticks):
        q = bottom-i*height//(len(yticks)-1)
        stroke(left,q,right,q,"#e0e4e8")
        stroke(left-6,q,left,q,ink)
        label(left-11,q,str(y),1)
    reference = {}
    colors = [("Probe","#1969a8"),("Control","#bb4527")]
    for index,(name,col) in enumerate(colors[:2 if log or mode=="mixed" else 1]):
        sticks = mode=="sticks" or mode=="mixed" and index==1
        if sticks:
            name = "Standard"
            u = np.arange(10,width-5,15)
            height_frac = np.random.default_rng(678).uniform(.055,.8,len(u))
        else:
            u = np.arange(1,width)
            phase = u/width
            height_frac = (.48+.19*np.sin(phase*11)+.08*np.cos(phase*19)) if not index else (
                           .42+.22*np.cos(phase*13+.5)+.06*np.sin(phase*26))
        v = np.rint(height*(1-height_frac)).astype(int)
        if sticks:
            for x,y in zip(u,v):
                stroke(left+int(x),top+int(y),left+int(x),bottom,col,1)
        else:
            pen.line([(left+int(x),top+int(y)) for x,y in zip(u,v)],fill=col,width=2 if log else 1)
        reference[name] = (u,v,sticks)
        meta["series"].append(dict(name=name,color=col,type="stick" if sticks else "line"))
        ykey = top+14+index*17
        if sticks:
            stroke(right-89,ykey-6,right-89,ykey+6,col,2)
        else:
            stroke(right-102,ykey,right-78,ykey,col,2)
        label(right-71,ykey,name,0)
    for a,b,c,d in [(left,top,left,bottom),(left,bottom,right,bottom),
                    (left,top,right,top),(right,top,right,bottom)]:
        stroke(a,b,c,d,ink)
    image = folder/("chart.jpg" if mode=="thin" else "chart.png")
    img.save(image,quality=86)
    if mode=="thin":
        # Equivalent flat metadata is accepted as well.
        meta = dict(title=title,x_label="Time (s)",x_range=[0,10],x_ticks=xticks,
                    y_label=ylabel,y_range=[0,8],y_ticks=yticks,series={"Probe":"#1969a8"})
    path = folder/"meta.json"
    path.write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8")
    return image,path,reference,(left,top,right,bottom)


def evaluate(folder, mode):
    folder.mkdir(parents=True,exist_ok=True)
    image,meta,reference,box = chart(folder,mode)
    dest = folder/"result"
    command = [sys.executable,"-B",str(Path(__file__).with_name("digitize.py")),str(image),str(meta),str(dest)]
    proc = subprocess.run(command,timeout=60,stdout=subprocess.PIPE)
    if proc.returncode:
        raise SystemExit(f"{mode}: digitize exited {proc.returncode}. Check the messages and any result.json.")
    info = json.loads((dest/"result.json").read_text(encoding="utf-8"))
    require(info["status"]=="ok","Review partial result")
    require(np.max(np.abs(np.subtract(info["plot_box"],box)))<=2,"Frame mismatch")
    audit(image,dest,info)
    root = ET.parse(dest/"figure.svg").getroot()
    labels = {node.text for node in root.iter() if node.tag.endswith("}text")}
    require(set(reference)<=labels and "Time (s)" in labels,"Missing editable labels")
    with (dest/"data.csv").open(encoding="utf-8",newline="") as f:
        reader = csv.reader(f)
        require(next(reader)==["series","x","y"],"Unexpected header")
        data = list(reader)
    width,height = box[2]-box[0],box[3]-box[1]
    for name,(u,v,sticks) in reference.items():
        x,y = np.asarray([(float(x),float(y)) for k,x,y in data if k==name]).T
        px = x*width/10
        frac = (np.log10(y)+2)/4 if mode=="log" else y if mode in ("sticks","mixed") else y/8
        py = height*(1-frac)
        if sticks:
            require(len(px)==len(u),"Wrong stem count")
            require(np.max(abs(px-u))<=2 and np.max(abs(py-v))<=3,"Stem position mismatch")
            print(f"{mode} {name}: {len(px)} stems, max tip error {max(abs(py-v)):.2f} px")
        else:
            err = abs(py-np.interp(px,u,v))
            supported = set(np.rint(px[err<=3]).astype(int)) & set(u)
            require(len(supported)>.8*len(u) and np.mean(err<=3)>.95,"Line outside demo tolerance")
            print(f"{mode} {name}: {len(supported)}/{len(u)} columns within 3 px, mean |dy| {err.mean():.3f} px")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path,help="a new, empty working directory")
    args = parser.parse_args()
    if args.directory.exists() and (not args.directory.is_dir() or any(args.directory.iterdir())):
        parser.error("Use an empty directory for demo data")
    for mode in ("log","thin","sticks","mixed"):
        evaluate(args.directory/mode,mode)
    print("Open <directory>/<log|thin|sticks|mixed>/result/figure.svg in a vector editor.")
