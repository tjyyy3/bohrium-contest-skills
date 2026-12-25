"""Write editable SVG on the source canvas, with one named group per series."""
import sys
sys.dont_write_bytecode = True
from xml.etree import ElementTree as ET
import numpy as np


def element(parent, tag, **attrs):
    return ET.SubElement(parent,tag,{k.replace("_","-"):str(v) for k,v in attrs.items()})


def style(spec, paths):
    widths = [p[2] for path in paths for p in path]
    width = spec.get("linewidth",spec.get("width",max(1,float(np.median(widths))-(0 if spec["sticks"] else 1))))
    name = str(spec.get("linestyle",spec.get("style",""))).lower()
    dash = {"--":"7 4","dashed":"7 4",":":"1 4","dotted":"1 4","-.":"7 3 1 3","dashdot":"7 3 1 3"}.get(name)
    return float(width),spec.get("dash",dash)


def render(out,size,box,axes,records,meta):
    w,h = size
    l,t,r,b = box
    # Image coordinate (0,0) is the centre of the first raster pixel.
    root = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(w),height=str(h),
                      viewBox=f"-0.5 -0.5 {w} {h}",version="1.1")
    element(root,"title").text = meta.get("title","Digitized figure")
    element(root,"rect",x=-.5,y=-.5,width=w,height=h,fill="white")
    defs = element(root,"defs")
    clip = element(defs,"clipPath",id="plot-clip")
    element(clip,"rect",x=l,y=t,width=r-l,height=b-t)
    font = meta.get("font_family","Arial, Noto Sans CJK SC, Microsoft YaHei, sans-serif")
    fs = meta.get("font_size",max(6,min((h-b)/3.7,l/5.5,w/46,22)))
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
    label(frame,(l+r)/2,t*.67,meta.get("title"),factor=1.16)
    data = element(root,"g",id="data",clip_path="url(#plot-clip)",fill="none",
                   stroke_linejoin="round",stroke_linecap="round")
    legend = element(root,"g",id="legend")
    key = meta.get("legend",True)
    bounds = meta.get("legend_box")
    kw = min(r-l,fs*(4+max((sum(1 if ord(c)>255 else .65 for c in s["name"])
                              for s,_,_ in records),default=0)))
    kh = fs*(len(records)*1.42+.5)
    if bounds:
        kx,ky = bounds[:2]
    else:
        # Prefer a clear corner. Check all sides before covering measured ink.
        xgrid = np.linspace(max(l,r-kw),l,9)
        ygrid = np.linspace(t,max(t,b-kh),7)
        points = [(x,y) for s,paths,base in records for path in paths for x,y,_ in path]
        def overlap(corner):
            u,v = corner
            return sum(u-3<=x<=u+kw+3 and v-3<=y<=v+kh+3 for x,y in points)
        kx,ky = min(((u,v) for v in ygrid for u in xgrid),key=overlap)
    for i,(s,paths,base) in enumerate(records):
        if not paths:
            continue
        width,dash = style(s,paths)
        attrs = {"stroke":s["color"],"stroke_width":width}
        if dash and not s["sticks"]:
            attrs["stroke_dasharray"] = " ".join(map(str,dash)) if isinstance(dash,list) else dash
        group = element(data,"g",id=f"series-{i+1}",data_series=s["name"],**attrs)
        element(group,"title").text = s["name"]
        if s["sticks"]:
            for x,y,thick in paths[0]:
                line(group,x,base,x,y,stroke_width=s.get("width",thick),stroke_linecap="butt")
        else:
            for path in paths:
                xs = np.array([q[0] for q in path])
                gaps = np.diff(xs)
                # Preserve visible gaps for regularly broken ink unless a dash pattern is supplied.
                broken = (gaps>2).sum() >= 4 and (gaps>2).sum() > len(gaps)/40
                limit = s.get("join_px",1 if broken and not dash else max(12,w//40))
                cuts = [0]+(np.flatnonzero(gaps>limit)+1).tolist()+[len(path)]
                for lo,hi in zip(cuts,cuts[1:]):
                    pts = path[lo:hi]
                    coords = " ".join(f"{x:.5f},{y:.5f}" for x,y,_ in pts)
                    if len(pts)==1:
                        coords += " "+coords
                    element(group,"polyline",points=coords)
        if key:
            q = ky+(i+.86)*1.42*fs
            line(legend,kx+fs*.4,q,kx+fs*2.6,q,**attrs)
            label(legend,kx+fs*3.1,q+.31*fs,s["name"],"start",.95)
    ET.indent(root)
    ET.ElementTree(root).write(out,encoding="utf-8",xml_declaration=True)


def previews(svg):
    """Replay editable primitives into PDF using built-in Unicode fonts."""
    import pymupdf as fitz
    root = ET.parse(svg).getroot()
    doc = fitz.open()
    page = doc.new_page(width=float(root.get("width")),height=float(root.get("height")))
    font = fitz.Font("helv")
    def paint(node, parent):
        tag = node.tag.split("}")[-1]
        attrs = {**parent,**node.attrib}
        if tag=="defs":
            return
        def f(k):
            return float(attrs[k])+.5
        if tag=="text":
            txt = node.text
            size = float(attrs["font-size"])
            tw = font.text_length(txt,fontsize=size)
            shift = tw*{"start":0,"middle":.5,"end":1}[attrs["text-anchor"]]
            x,y = f("x"),f("y")
            writer = fitz.TextWriter(page.rect)
            writer.append((x-shift,y),txt,font=font,fontsize=size)
            morph = (fitz.Point(x,y),fitz.Matrix(90)) if "transform" in attrs else None
            writer.write_text(page,morph=morph)
        elif tag in ("line","polyline"):
            if tag=="line":
                pts = [(f("x1"),f("y1")),(f("x2"),f("y2"))]
            else:
                pts = [tuple(float(z)+.5 for z in q.split(",")) for q in attrs["points"].split()]
            from PIL import ImageColor
            rgb = tuple(c/255 for c in ImageColor.getrgb(attrs["stroke"]))
            dash = attrs.get("stroke-dasharray")
            page.draw_polyline(pts,color=rgb,width=float(attrs["stroke-width"]),
                               lineCap=int(attrs.get("stroke-linecap")=="round"),
                               dashes="["+dash.replace(","," ")+"] 0" if dash else None)
        for child in node:
            paint(child,attrs)
    paint(root,{})
    doc.subset_fonts()
    doc.save(str(svg.with_suffix(".pdf")),deflate=True,garbage=4,no_new_id=True)
    page.get_pixmap().save(str(svg.with_suffix(".png")))
    doc.close()
