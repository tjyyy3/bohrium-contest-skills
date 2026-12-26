"""Write editable SVG on the source canvas, with one named group per series."""
from xml.etree import ElementTree as ET
import numpy as np


def element(parent, tag, **attrs):
    return ET.SubElement(parent,tag,{k.replace("_","-"):str(v) for k,v in attrs.items()})


def style(spec, paths):
    widths = []
    for path in paths:
        for i,(x,y,span) in enumerate(path):
            a,b = path[max(0,i-2)],path[min(i+2,len(path)-1)]
            slope = (b[1]-a[1])/max(1,b[0]-a[0])
            widths.append(span if spec["sticks"] else span/np.hypot(1,slope))
    width = spec.get("linewidth",spec.get("width",max(1,float(np.median(widths))-(0 if spec["sticks"] else 1))))
    name = str(spec.get("linestyle",spec.get("style",""))).lower()
    dash = {"--":"7 4","dashed":"7 4",":":"1 4","dotted":"1 4","-.":"7 3 1 3","dashdot":"7 3 1 3"}.get(name)
    dash = spec.get("dash",dash)
    if dash:
        vals = dash.replace(","," ").split() if isinstance(dash,str) else dash
        vals = [float(v) for v in vals]
        if min(vals)<0 or not np.isfinite(vals).all() or not sum(vals):
            raise ValueError("dash must contain positive lengths")
        dash = " ".join(map(str,vals))
    if not np.isfinite(float(width)) or float(width)<=0:
        raise ValueError("Line width must be positive")
    return float(width),dash


def render(out,size,box,axes,records,meta):
    w,h = size
    l,t,r,b = box
    # Image coordinate (0,0) is the centre of the first raster pixel.
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(w),height=str(h),
                      viewBox=f"-0.5 -0.5 {w} {h}",version="1.1")
    element(root,"title").text = str(meta.get("title") or "Digitized figure")
    element(root,"rect",x=-.5,y=-.5,width=w,height=h,fill="white")
    defs = element(root,"defs")
    clip = element(defs,"clipPath",id="plot-clip")
    element(clip,"rect",x=l,y=t,width=r-l,height=b-t)
    font = meta.get("font_family","Arial, Noto Sans CJK SC, Microsoft YaHei, sans-serif")
    def em(txt):
        return sum(1 if ord(c)>255 else .61 for c in str(txt))
    tick_width = max((em(label) for _,label in axes[1].ticks),default=0)
    fs = float(meta.get("font_size",max(6,min((h-b)/3.7,(l-7)/(2.2+tick_width),w/52,22))))
    if not np.isfinite(fs) or fs<=0:
        raise ValueError("Invalid font_size")
    def label(parent,x,y,txt,anchor="middle",factor=1,vertical=False):
        if txt:
            attr = {"transform":f"rotate(-90 {x} {y})"} if vertical else {}
            element(parent,"text",x=x,y=y,font_size=fs*factor,font_family=font,
                    text_anchor=anchor,fill="#151515",**attr).text = str(txt)

    def line(parent,x1,y1,x2,y2,**attrs):
        element(parent,"line",x1=x1,y1=y1,x2=x2,y2=y2,**attrs)

    grid = element(root,"g",id="grid",stroke=meta.get("grid_color","#dedede"),stroke_width=.8)
    frame = element(root,"g",id="axes")
    pen = {"stroke":"#171717","stroke_width":meta.get("axis_width",1.2)}
    line(frame,l,b,r,b,**pen)
    line(frame,l,t,l,b,**pen)
    if meta.get("boxed",True):
        line(frame,l,t,r,t,**pen)
        line(frame,r,t,r,b,**pen)
    for i,axis in enumerate(axes):
        for value,text in axis.ticks:
            q = axis.pixel(value)
            if i==0:
                line(frame,q,b,q,b+4,**pen)
                label(frame,q,b+5+fs,text)
                if meta.get("grid"):
                    line(grid,q,t,q,b)
            else:
                line(frame,l-4,q,l,q,**pen)
                label(frame,l-6,q+.34*fs,text,"end")
                if meta.get("grid"):
                    line(grid,l,q,r,q)
    label(frame,(l+r)/2,h-.45*fs,axes[0].label,factor=1.15)
    label(frame,1.18*fs,(t+b)/2,axes[1].label,factor=1.15,vertical=True)
    label(frame,(l+r)/2,max(t*.67,fs),meta.get("title"),factor=1.16)
    data = element(root,"g",id="data",clip_path="url(#plot-clip)",fill="none",
                   stroke_linejoin="round",stroke_linecap="round")
    legend = element(root,"g",id="legend")
    key = meta.get("legend",True)
    bounds = meta.get("legend_box")
    n_em = 4+max((em(s["name"]) for s,_,_ in records),default=0)
    n_rows = len(records)*1.42+.5
    kfs = min(fs,(r-l)/n_em,(b-t)/n_rows)
    if bounds:
        kfs = min(kfs,(bounds[2]-bounds[0])/n_em,(bounds[3]-bounds[1])/n_rows)
    kw,kh = kfs*n_em,kfs*n_rows
    if bounds:
        kx,ky = bounds[:2]
    else:
        # Prefer a clear corner. Check all sides before covering measured ink.
        xgrid = np.linspace(max(l,r-kw),l,9)
        ygrid = np.linspace(t,max(t,b-kh),7)
        points = [(x,y,base if s["sticks"] else y)
                  for s,paths,base in records for path in paths for x,y,_ in path]
        def overlap(corner):
            u,v = corner
            return sum(u-3<=x<=u+kw+3 and max(y,q)>=v-3 and min(y,q)<=v+kh+3 for x,y,q in points)
        kx,ky = min(((u,v) for v in ygrid for u in xgrid),key=overlap)
    for i,(s,paths,base) in enumerate(records):
        if not paths:
            continue
        width,dash = style(s,paths)
        attrs = {"stroke":s["color"],"stroke_width":width}
        if dash and not s["sticks"]:
            attrs["stroke_dasharray"] = " ".join(map(str,dash)) if isinstance(dash,list) else dash
        group = element(data,"g",id=f"series-{i+1}",data_series=s["name"],data_kind="stick" if s["sticks"] else "line",**attrs)
        element(group,"title").text = s["name"]
        if s["sticks"]:
            for k,(x,y,thick) in enumerate(paths[0],1):
                line(group,x,base,x,y,id=f"stem-{i+1}-{k}",stroke_width=s.get("width",s.get("linewidth",thick)),stroke_linecap="butt")
        else:
            for path in paths:
                xs = np.array([q[0] for q in path])
                gaps = np.diff(xs)
                # Preserve visible gaps for regularly broken ink unless a dash pattern is supplied.
                broken = (gaps>2).sum() >= 4 and (gaps>2).sum() > len(gaps)/40
                limit = s.get("join_px",1 if broken and not dash else max(6,w//80) if not dash else max(14,w//35))
                cuts = [0]+(np.flatnonzero(gaps>limit)+1).tolist()+[len(path)]
                for lo,hi in zip(cuts,cuts[1:]):
                    pts = path[lo:hi]
                    coords = " ".join(f"{x:.5f},{y:.5f}" for x,y,_ in pts)
                    if len(pts)==1:
                        coords += " "+coords
                    element(group,"polyline",points=coords)
        if key:
            q = ky+(i+.86)*1.42*kfs
            if s["sticks"]:
                line(legend,kx+1.5*kfs,q-.45*kfs,kx+1.5*kfs,q+.45*kfs,
                     stroke=s["color"],stroke_width=min(.95*kfs,width))
            else:
                line(legend,kx+kfs*.4,q,kx+kfs*2.6,q,**attrs)
            label(legend,kx+kfs*3.1,q+.31*kfs,s["name"],"start",.95*kfs/fs)
    ET.indent(root)
    ET.ElementTree(root).write(out,encoding="utf-8",xml_declaration=True)
