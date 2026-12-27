"""Local figure inspection. Boxes use PIL's [left, top, right, bottom) convention."""
import argparse
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
from PIL import Image, ImageDraw, ImageOps

def rgb(path):
    with Image.open(path) as im:
        rgba=im.convert("RGBA")
        base=Image.new("RGB",im.size,"white")
        base.paste(rgba,mask=rgba.getchannel("A"))
        return base

def bounds(im,box):
    l,t,r,b=box or (0,0,*im.size)
    if not all(type(x)==int for x in (l,t,r,b)) or not (0<=l<r<=im.width and 0<=t<b<=im.height):
        raise ValueError("box must be integer L,T,R,B within original image (R,B exclusive)")
    return l,t,r,b

def runs(im, offset, vertical=False):
    """Find long dark runs as hints; lines can be borders or scale bars."""
    if vertical:
        im=im.transpose(Image.Transpose.TRANSPOSE)
    pixels=im.tobytes()
    import re
    pattern=re.compile(rb"[\x00-\x82]{"+str(max(12,im.width//7)).encode()+rb",}")
    candidates=[]
    for i in range(im.height):
        for match in pattern.finditer(pixels[i*im.width:(i+1)*im.width]):
            x0,x1=match.span()
            candidates.append((x1-x0,i,x0,x1-1))
    lines=[]
    a,b=offset
    for _,i,x0,x1 in sorted(candidates,reverse=True):
        pos=i+(a if vertical else b)
        if any(abs(pos-q[0])<=2 for q in lines):
            continue
        start=b if vertical else a
        lines.append([pos,x0+start,x1+start])
        if len(lines)>=10:
            break
    return lines

def swatches(roi,l,t):
    # Group sampled chromatic pixels coarsely. Return a real pixel, never a mean colour.
    import math
    step=max(1,math.ceil(math.sqrt(roi.width*roi.height/120000)))
    bins={}
    data=roi.load()
    for y in range(0,roi.height,step):
        for x in range(0,roi.width,step):
            r,g,b=data[x,y]
            if max(r,g,b)-min(r,g,b)<45:
                continue
            key=(r//32,g//32,b//32)
            bucket=bins.setdefault(key,[0,x+l,y+t,[r,g,b]])
            bucket[0]+=1
    return {"stride":step,"sampled_count_x_y_rgb":sorted(bins.values(),reverse=True)[:6]}

def inspect(im,box):
    l,t,r,b=bounds(im,box)
    roi=im.crop((l,t,r,b))
    gray=ImageOps.grayscale(roi)
    hist=gray.histogram()
    fraction=round(sum(hist[248:])/(roi.width*roi.height),4)
    return {"original_size":list(im.size),"box":[l,t,r,b],"gray_range":gray.getextrema(),
            "near_white_fraction":fraction,"color_hints":swatches(roi,l,t),
            "dark_runs_y_x0_x1":runs(gray,(l,t)),
            "dark_runs_x_y0_y1":runs(gray,(l,t),True)}

def write_views(im,box,out,zoom,step,ocr):
    out.mkdir(parents=True,exist_ok=True)
    l,t,r,b=bounds(im,box)
    roi=im.crop((l,t,r,b))
    if not (1<=zoom<=8 and step>=1):
        raise ValueError("zoom 1..8; step >= 1")
    if roi.width*roi.height*zoom*zoom>40000000:
        raise ValueError("reduce box or zoom")
    crop=roi.resize((roi.width*zoom,roi.height*zoom),Image.Resampling.NEAREST)
    crop.save(out/"crop.png")
    pad=42
    overlay=Image.new("RGB",(crop.width+pad,crop.height+pad),"white")
    overlay.paste(crop,(pad,pad))
    draw=ImageDraw.Draw(overlay,"RGBA")
    step=max(step,40//zoom)
    for i in range(l,r,step):
        p=pad+(i-l)*zoom
        draw.line((p,pad,p,overlay.height),fill=(100,30,174,100))
        draw.text((p-4,15),str(i),fill="#472082")
    for i in range(t,b,step):
        p=pad+(i-t)*zoom
        draw.line((pad,p,overlay.width,p),fill=(100,30,174,100))
        draw.text((3,p-6),str(i),fill="#472082")
    overlay.save(out/"grid.png")
    if ocr:
        try:
            proc=subprocess.run(["tesseract",str(out/"crop.png"),"stdout","-l",ocr,"--psm","11","tsv"],
                                capture_output=True,timeout=45,check=True)
        except (FileNotFoundError,subprocess.CalledProcessError,subprocess.TimeoutExpired):
            return "OCR unavailable/failed; use crop for manual reading"
        rows=[]
        for v in csv.DictReader(io.StringIO(proc.stdout.decode("utf-8")),delimiter="\t",quoting=csv.QUOTE_NONE):
            if v["text"] and v["text"].strip():
                rows.append([v["text"],v["conf"],l+int(v["left"])/zoom,t+int(v["top"])/zoom,
                             int(v["width"])/zoom,int(v["height"])/zoom])
        (out/"ocr.json").write_text(json.dumps(rows,ensure_ascii=False),encoding="utf-8")
        return f"{len(rows)} candidate words: text,confidence,x,y,w,h (original px)"

def preview(im,box,n):
    roi=im.crop(bounds(im,box)).convert("L")
    chars="@%#*+=-:. "
    cols=min(180,roi.width,max(10,n))
    small=roi.resize((cols,min(100,max(1,round(cols*roi.height/roi.width*.5)))),Image.Resampling.BOX)
    for y in range(small.height):
        print("".join(chars[small.getpixel((x,y))*len(chars)//256] for x in range(cols)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("image",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--box",nargs=4,type=int)
    p.add_argument("--zoom",type=int,default=1)
    p.add_argument("--step",type=int,default=100)
    p.add_argument("--ocr",metavar="LANG")
    p.add_argument("--ascii",type=int,metavar="COLUMNS")
    p.add_argument("--at",nargs=2,type=int,action="append",metavar=("X","Y"),help="probe original RGB, repeatable")
    a=p.parse_args()
    im=rgb(a.image)
    info=inspect(im,a.box)
    if a.at:
        if any(x<0 or y<0 or x>=im.width or y>=im.height for x,y in a.at):
            raise ValueError("probe outside original image")
        info["probes"]=[[x,y,im.getpixel((x,y))] for x,y in a.at]
    msg=write_views(im,a.box,a.out,a.zoom,a.step,a.ocr)
    if msg:
        info["ocr"]=msg
    print(json.dumps(info,ensure_ascii=False,indent=1))
    if a.ascii:
        preview(im,a.box,a.ascii)

if __name__=="__main__":
    try:
        main()
    except (ValueError, OSError) as e:
        sys.exit(str(e))
