"""Measure selected columns or annotated points. No OCR, interpolation between samples or peak inference."""
import argparse
import itertools
import json
import math
from pathlib import Path
import sys
from view import rgb, bounds

def number(x):
    v=float(x)
    if not math.isfinite(v):
        raise ValueError("non-finite number")
    return v

def axis(spec):
    ticks=sorted((number(p),number(v)) for p,v in spec["ticks"])
    if len(ticks)<2:
        raise ValueError("need >=2 distinct ticks")
    (a,u),(b,v)=ticks[0],ticks[-1]
    if not all(p<q and (s-r)*(v-u)>0 for (p,r),(q,s) in zip(ticks,ticks[1:])):
        raise ValueError("ticks must be strictly monotone in one panel")
    ap=number(spec.get("tick_px",0.5))
    tol=number(spec.get("check_px",2))
    if ap<0 or b-a<=2*ap or tol<0:
        raise ValueError("check anchor spacing and pixel tolerances")
    fits={}
    for scale,transform in (("linear",float),("log",math.log)):
        if scale=="log" and min(u,v)<=0:
            continue
        lo,hi=transform(u),transform(v)
        if lo==hi:
            raise ValueError("unresolved tick precision")
        fits[scale]=max(abs(p-a-(b-a)*(transform(z)-lo)/(hi-lo)) for p,z in ticks)
    chosen=spec["scale"]
    if chosen=="auto":
        feasible=[s for s,e in fits.items() if e<=tol]
        if len(ticks)<3 or len(feasible)!=1:
            raise ValueError(f"ambiguous or inconsistent scale: residuals {fits}")
        chosen=feasible[0]
    if chosen not in fits or fits[chosen]>tol:
        raise ValueError(f"check {chosen} ticks, panel and scale: residuals {fits}")
    if chosen=="log":
        u,v=math.log(u),math.log(v)
    def value(p,left,right):
        raw=u+(p-left)*(v-u)/(right-left)
        return number(math.exp(raw) if chosen=="log" else raw)
    def read(pos,error):
        pos=number(pos)
        error=number(error)
        if not a<=pos<=b:
            raise ValueError("outside calibration ticks")
        if error<0:
            raise ValueError("negative pixel bound")
        error+=fits[chosen]
        vals=[value(p,l,r) for p,l,r in itertools.product((pos-error,pos+error),(a-ap,a+ap),(b-ap,b+ap))]
        return {"value":value(pos,a,b),"range":[min(vals),max(vals)]}
    meta={**spec,"scale":chosen,"unit":spec.get("unit") or "unknown","tick_px":ap,
          "check_px":tol,"max_residual_px":fits,"independent_tick_check":len(ticks)>2}
    return meta,read

def inside(box,x,y):
    l,t,r,b=box
    return l<=x<r and t<=y<b

def compact_marker(im,box,x,y,color,tolerance,limit):
    """8-connected extent test only for isolated, approximately equiaxed markers."""
    queue=[(x,y)]
    points=[]
    seen={(x,y)}
    x0=x1=x
    y0=y1=y
    while queue:
        u,v=queue.pop()
        points.append((u,v))
        x0,x1=min(x0,u),max(x1,u)
        y0,y1=min(y0,v),max(y1,v)
        if max(x1-x0+1,y1-y0+1)>limit:
            raise ValueError("connected to another object")
        for i in (u-1,u,u+1):
            for j in (v-1,v,v+1):
                if (i,j) in seen or not inside(box,i,j):
                    continue
                seen.add((i,j))
                if math.dist(im.getpixel((i,j)),color)<=tolerance:
                    queue.append((i,j))
    if x0==box[0] or x1==box[2]-1 or y0==box[1] or y1==box[3]-1:
        raise ValueError("marker touches crop edge")
    width,height=x1-x0+1,y1-y0+1
    if abs(width-height)>max(1,0.20*max(width,height)) or abs((x0+x1)/2-x)>1:
        raise ValueError("off-centre or elongated marker: inspect neighbours")
    # Rotation-invariant second moments: reject highly directional blobs.
    n=len(points)
    if n<4:
        raise ValueError("too few pixels to check marker shape")
    mx=sum(u for u,v in points)/n
    my=sum(v for u,v in points)/n
    # Integrate over each unit pixel square; variance about its centre is 1/12.
    xx=sum((u-mx)**2 for u,v in points)+n/12
    yy=sum((v-my)**2 for u,v in points)+n/12
    xy=sum((u-mx)*(v-my) for u,v in points)
    if math.hypot(xx-yy,2*xy)>0.45*(xx+yy):
        raise ValueError("elongated component: check for fused markers")
    return (y0+y1)/2,height/2

def column(im,box,x,color,tolerance,max_width,isolated=False):
    l,t,r,b=box
    if type(x)!=int or not l<=x<r:
        raise ValueError("column outside panel or noninteger")
    hits=[y for y in range(t,b) if math.dist(im.getpixel((x,y)),color)<=tolerance]
    if not hits:
        raise ValueError("no matching pixel")
    if hits[-1]-hits[0]+1!=len(hits):
        raise ValueError("multiple runs")
    if len(hits)>max_width:
        raise ValueError("wide stroke or overlap")
    if hits[0]==t or hits[-1]==b-1:
        raise ValueError("touches crop edge")
    if isolated:
        return compact_marker(im,box,x,hits[0],color,tolerance,max_width)
    return (hits[0]+hits[-1])/2,len(hits)/2

def swatch(im,panel,s):
    if "swatch" in s:
        x,y=s["swatch"]
        if not inside(bounds(im,panel.get("legend_box",panel["box"])),x,y):
            raise ValueError("swatch not inside declared legend area")
        color=im.getpixel((x,y))
    else:
        color=s["rgb"]
    tol=number(s.get("tolerance",36))
    if len(color)!=3 or any(not 0<=v<=255 for v in color) or not 0<=tol<=441:
        raise ValueError("check RGB and tolerance")
    return list(color),tol

def panel_read(im,cfg):
    box=bounds(im,cfg["box"])
    xmeta,rx=axis(cfg["x"])
    ym={}
    axis_errors={}
    for key,spec in cfg["y"].items():
        try:
            ym[key]=axis(spec)
        except (ValueError,TypeError,KeyError,OverflowError) as e:
            axis_errors[key]=str(e)
    series=cfg["series"]
    if not series or len({s["name"] for s in series})!=len(series):
        raise ValueError("use distinct nonempty series per panel")
    palette={s["name"]:swatch(im,cfg,s) for s in series if "columns" in s}
    result={"panel":cfg["panel"],"box":box,"x":xmeta,"y":{k:m[0] for k,m in ym.items()},"series":[]}
    if axis_errors:
        result["axis_errors"]=axis_errors
    if "legend_box" in cfg:
        result["legend_box"]=cfg["legend_box"]
    for s in series:
        name,side=s["name"],s["axis"]
        if side not in ym:
            msg=axis_errors.get(side,"unknown axis binding")
            result.setdefault("axis_errors",{})[side]=msg
            failed=[{"input":v,"unreadable":msg} for v in s.get("points",s.get("columns",[]))]
            result["series"].append({"name":name,"axis":side,"samples":failed})
            continue
        ry=ym[side][1]
        if ("points" in s)==("columns" in s):
            raise ValueError("choose points or columns")
        pixels=number(s.get("radius_px",1))
        if pixels<0.5:
            raise ValueError("use at least half a pixel")
        auto="columns" in s
        obj={"name":name,"axis":side,"mode":"color" if auto else "manual","radius_px":pixels,"samples":[]}
        if auto:
            color,tol=palette[name]
            width=number(s["max_width"])
            conflict=any(math.dist(color,c)<=tol+t for n,(c,t) in palette.items() if n!=name)
            isolated=s.get("isolated",False)
            if type(isolated)!=bool or width<1:
                raise ValueError("check isolated flag or max_width")
            obj.update(rgb=color,tolerance=tol,max_width=width,isolated=isolated)
            if "swatch" in s:
                obj["swatch"]=s["swatch"]
        for point in s["columns" if auto else "points"]:
            try:
                if auto:
                    if conflict:
                        raise ValueError("indistinguishable swatches in this panel")
                    x=point
                    y,half=column(im,box,x,color,tol,width,isolated)
                    ey=max(pixels,half)
                else:
                    x,y=point["px"] if isinstance(point,dict) else point
                    if not inside(box,x,y):
                        raise ValueError("point outside panel")
                    ey=pixels
                row={"px":[x,y],"bound_px":[pixels,ey],"x":rx(x,pixels),"y":ry(y,ey)}
                if isinstance(point,dict) and "caps" in point:
                    top,bot=point["caps"]
                    if not (inside(box,x,top) and inside(box,x,bot) and top<=y<=bot):
                        raise ValueError("check error bar endpoints")
                    row.update(caps_px=[top,bot],caps=[ry(top,ey),ry(bot,ey)])
                obj["samples"].append(row)
            except (ValueError,OverflowError) as e:
                obj["samples"].append({"input":point,"unreadable":str(e)})
        result["series"].append(obj)
    return result

def measure(im,config):
    panels=config.get("panels",[config])
    if len({c["panel"] for c in panels})!=len(panels):
        raise ValueError("duplicate panel labels")
    doc={"size_px":im.size,"method":"pixel estimates; ranges are reading bounds, not statistical intervals","panels":[]}
    for c in panels:
        try:
            doc["panels"].append(panel_read(im,c))
        except (ValueError,OverflowError,KeyError,TypeError) as e:
            doc["panels"].append({"panel":c["panel"],"error":str(e)})
    return doc

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("image",type=Path)
    p.add_argument("config",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    doc=measure(rgb(a.image),json.loads(a.config.read_text(encoding="utf-8-sig")))
    doc["image"]=a.image.name
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    failures=0
    for panel in doc["panels"]:
        if "error" in panel:
            print(panel["panel"],panel["error"])
            failures+=1
        if panel.get("axis_errors"):
            print(panel["panel"],"axis errors",panel["axis_errors"])
            failures+=1
        for s in panel.get("series",[]):
            count=sum("unreadable" in r for r in s["samples"])
            print(panel["panel"],s["name"],len(s["samples"])-count,"read",count,"flagged")
    return 2 if failures else 0

if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,KeyError,TypeError,OSError) as e:
        sys.exit(f"measurement failed: {e}")
