"""Editable vector output and explicit data geometry. No GUI or network."""
import math
import warnings
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import dates, font_manager, ticker
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle

from source import check_keys, fail, write_csv, write_json
from proof import check_files

COLORS=["#155885","#AC4516","#007262","#75498B","#4B5363"]
MARKERS=["o","s","^","D","P"]
DASH=["-","--","-.",":",(0,(5,2,1,2))]
HATCH=["","///","\\\\","xxx","..."]
INK="#172D40"


def font_for(r,f,style):
    strings=[*r.get("labels",[]),r["xlabel"],r["ylabel"],r.get("legend",""), *r["series"],
             f.get("title",""),f.get("panel",""),f.get("reference",{}).get("label","")]
    if r["kind"] in ("compare","bar","share","paired"):
        strings+=r["levels"]
    strings.extend(a.get("text","") for a in f.get("annotations",[]))
    chars={ord(c) for s in strings for c in s if not c.isspace()}
    families=[style["font"]] if style.get("font") else [
        "DejaVu Sans","Noto Sans CJK SC","Microsoft YaHei","SimHei","WenQuanYi Zen Hei","Arial Unicode MS"]
    for family in families:
        try:
            file=font_manager.findfont(font_manager.FontProperties(family=[family]),fallback_to_default=False)
        except ValueError:
            continue
        if chars.issubset(font_manager.get_font(file).get_charmap()):
            return family
    fail(f"No installed font covers the labels. Map them explicitly or select a local TTF. Tried {families}")


def settings(style,family):
    fs=style.get("font_pt",9)
    if not 8<=fs<=18:
        fail("Use 8–18 pt at final size")
    return {"font.family":family,"font.size":fs,"text.parse_math":False,"axes.unicode_minus":False,
            "axes.titlesize":fs+1.5,"axes.titlepad":9,"axes.labelpad":5,
            "axes.spines.top":False,"axes.spines.right":False,"axes.linewidth":.7,
            "axes.edgecolor":"#71808B","text.color":INK,"axes.labelcolor":INK,
            "xtick.color":INK,"ytick.color":INK,"xtick.major.width":.65,"ytick.major.width":.65,
            "legend.frameon":False,"legend.handlelength":2.1,"legend.fontsize":max(fs-.5,8),
            "lines.linewidth":1.25,"lines.markersize":5,"svg.fonttype":"none","pdf.fonttype":42,
            "svg.hashsalt":"unitplot-v1","path.simplify":False,"savefig.facecolor":"white",
            "hatch.linewidth":.65,"figure.constrained_layout.w_pad":.09,"figure.constrained_layout.h_pad":.09}


class Canvas:
    def __init__(self,ax):
        self.ax=ax
        self.items=[]
        self.handles=[]
        self.count=0

    def tag(self,artist,layer,coords,color=""):
        self.count+=1
        gid=f"data-{self.count:04d}"
        artist.set_gid(gid)
        for cmd,x,y,source in coords:
            self.items.append(dict(gid=gid,layer=layer,op=cmd,x=x,y=y,source=source,color=color))

    def rectangle(self,left,right,bottom,top,source,color,hatch="",edge="white"):
        box=Rectangle((left,bottom),right-left,top-bottom,facecolor=color,edgecolor=edge,
                      linewidth=.65,hatch=hatch,zorder=2)
        self.ax.add_patch(box)
        self.tag(box,"box",[("M",left,bottom,source),("L",right,bottom,source),
                            ("L",right,top,source),("L",left,top,source)],"" if hatch else color)

    def dots(self,points,j,layer="points",ms=5,raw=False):
        c=COLORS[j]
        xs,ys=[],[]
        for op,x,y,_ in points:
            if op=="M" and xs and layer=="curve":
                xs.append(math.nan)
                ys.append(math.nan)
            xs.append(x)
            ys.append(y)
        line,=self.ax.plot(xs,ys,linestyle=DASH[j] if layer=="curve" else "none",
                         marker=MARKERS[j],markersize=ms,color=c,markerfacecolor="white" if raw else c,
                         markeredgecolor=c if raw else "white",markeredgewidth=.75 if raw else .5,
                         zorder=3 if raw else 5)
        self.tag(line,layer,points,c)

    def interval(self,x,m,c,i):
        if m.get("low") is None:
            return
        v=[m["low"],m["high"]]
        err,=self.ax.plot([x,x],v,marker="_",ms=6,mew=1,color=c,lw=1,zorder=4)
        self.tag(err,"interval",[(op,x,y,"m"+str(i)) for op,y in zip("ML",v)],c)


def standard(cv,r,f):
    ax=cv.ax
    kind=r["kind"]
    levels=r["levels"]
    groups=r["series"]
    cat=kind in ("compare","bar","paired","share")
    if cat:
        ax.set_xticks(range(len(levels)),levels)
        ax.set_xlim(-.52,len(levels)-.48)
    if f.get("date"):
        loc=dates.AutoDateLocator(minticks=3,maxticks=6)
        ax.xaxis.set_major_locator(loc)
        ax.xaxis.set_major_formatter(dates.ConciseDateFormatter(loc))
    if kind=="share":
        ax.set_ylim(0,100)
        ax.yaxis.set_major_formatter(ticker.PercentFormatter(xmax=100,decimals=0))
    if kind=="hist":
        if len(groups)>1:
            fail("Use one histogram per panel with common bins. Overlapping bars are disabled.")
        ax.set_xlim(r["edges"][0],r["edges"][-1])
        ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True,nbins=6))
    if kind=="trend" and not f.get("date") and len(levels)<=7:
        ax.set_xticks(levels)
    for j,s in enumerate(groups):
        c=COLORS[j]
        offset=(j-(len(groups)-1)/2)*.74/len(groups)
        pos=lambda x:levels.index(x)+offset if cat else x
        rows=[(i,m) for i,m in enumerate(r["marks"],1) if m["series"]==s]
        if kind in ("compare","paired"):
            units=[(i,u) for i,u in enumerate(r["units"],1) if u["series"]==s]
            if kind=="paired":
                pairs={}
                for i,u in units:
                    pairs.setdefault(u["unit"],{})[u["x"]]=(i,u)
                for pair in pairs.values():
                    p=[(op,pos(k),pair[k][1]["y"],"u"+str(pair[k][0])) for op,k in zip("ML",levels)]
                    artist,=ax.plot([v[1] for v in p],[v[2] for v in p],lw=.7,color=c,alpha=.45,zorder=2)
                    cv.tag(artist,"pair",p,c)
            dots=[]
            for k in levels:
                cell=sorted(((i,u) for i,u in units if u["x"]==k),key=lambda v:v[1]["y"])
                for loc,(i,u) in enumerate(cell):
                    shift=0 if kind=="paired" else ((loc*.61803398875+.15)%1-.5)*.51/len(groups)
                    dots.append(("M",pos(k)+shift,u["y"],"u"+str(i)))
            cv.dots(dots,j,ms=3.9,raw=True)
        pts=[]
        previous=None
        for i,m in rows:
            x,y=pos(m["x"]),m["y"]
            if y is None:
                previous=None
                continue
            source="m"+str(i)
            if kind in ("bar","share","hist"):
                width=.65/len(groups)
                a,b=(m["left"],m["right"]) if kind=="hist" else (x-width/2,x+width/2)
                cv.rectangle(a,b,0,y,source,c,HATCH[j])
                cv.interval(x,m,INK,i)
            else:
                joins=kind=="trend" and previous is not None and x-previous<=f.get("max_gap",math.inf)
                pts.append(("L" if joins else "M",x,y,source))
                previous=x
                cv.interval(x,m,c,i)
        if pts:
            cv.dots(pts,j,layer="curve" if kind=="trend" else "points",
                    ms=(3.3 if len(pts)>150 else 4.5) if kind=="scatter" else 5.7)
        if s:
            if kind in ("bar","share","hist"):
                cv.handles.append(Patch(facecolor=c,edgecolor="white",hatch=HATCH[j],label=s))
            else:
                cv.handles.append(Line2D([],[],color=c,marker=MARKERS[j],markeredgecolor="white",
                                         markeredgewidth=.5,ls=DASH[j] if kind=="trend" else "none",label=s))
    ax.margins(y=.12,x=.075)
    if kind in ("hist","bar"):
        ys=[e["y"] for e in cv.items]
        if min(ys)>=0:
            ax.set_ylim(bottom=0)
        elif max(ys)<=0:
            ax.set_ylim(top=0)
        else:
            ax.axhline(0,color=INK,lw=.8)
    if ref:=f.get("reference"):
        check_keys(ref,"value label source","reference")
        if not ref.get("source") or not ref.get("label"):
            fail("Provide reference label and source")
        y=ref["value"]
        artist=ax.axhline(y,color="#505660",ls="--",lw=1,label=ref["label"],zorder=1)
        cv.handles.append(artist)
    if cv.handles:
        ax.legend(handles=cv.handles,loc="upper left",bbox_to_anchor=(1.015,1.01),
                  title=r.get("legend","") if not f.get("reference") else "",borderaxespad=0)


def heatmap(cv,r,fig):
    ax=cv.ax
    keys=r["levels"]
    n=len(keys)
    cm=mpl.colormaps["RdBu_r"]
    norm=mpl.colors.Normalize(-1,1)
    for i,m in enumerate(r["marks"],1):
        row,col=divmod(i-1,n)
        z=m["y"]
        c="#E2E7EA" if z is None else mpl.colors.to_hex(cm(norm(z)))
        cv.rectangle(col-.5,col+.5,row-.5,row+.5,"m"+str(i),c)
        rgb=mpl.colors.to_rgb(c)
        lum=sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),rgb))
        label=("NA" if z is None else f"{z:.2f}")+f'\nn={m["n"]}'
        ax.text(col,row,label,ha="center",va="center",color="#000000" if lum>.179 else "white",
                fontsize=8,zorder=4)
    ax.set_xticks(range(n),r["labels"])
    ax.set_yticks(range(n),r["labels"])
    ax.set(xlim=(-.5,n-.5),ylim=(n-.5,-.5),aspect="equal")
    fig.colorbar(mpl.cm.ScalarMappable(norm,cm),ax=ax,ticks=[-1,-.5,0,.5,1],
                 shrink=.82,label="Pearson r",pad=.045,aspect=24)


def check_axes(r,f):
    kind=r["kind"]
    for k in ("x","y"):
        lim=f.get(k+"lim")
        scale=f.get(k+"scale","linear")
        if scale not in ("linear","log") or lim is not None and (len(lim)!=2 or not lim[0]<lim[1]):
            fail("Scale must be linear or log. Limits must strictly increase.")
        if kind=="correlation" or (k=="x" and (kind not in ("trend","scatter") or f.get("date"))):
            if lim is not None or scale!="linear":
                fail("Keep the defined category, bin, time or matrix scale.")
        if k=="y" and kind in ("share","bar","hist"):
            if scale!="linear" or lim and not lim[0]<=0<=lim[1]:
                fail("Length encodes magnitude. A linear scale including zero is required.")
            if kind=="share" and lim and list(lim)!=[0,100]:
                fail("Keep share limits [0,100]")
        if scale=="log":
            values=[m[k] for m in r["marks"]]
            if k=="y":
                values += [m.get("low") for m in r["marks"]]+[u["y"] for u in r["units"]]
                if "reference" in f:
                    values.append(f["reference"]["value"])
            if any(z is not None and z<=0 for z in values) or lim and lim[0]<=0:
                fail("Log scale requires positive observations, limits and interval endpoints")
            r[k+"label"]+=" · log10 scale"
    if kind=="correlation" and (f.get("reference") or f.get("annotations")):
        fail("Use a separate panel note for a matrix")


def layout(fig,ax):
    fig.canvas.draw()
    render=fig.canvas.get_renderer()
    errors=[]
    boxes=[]
    for a in fig.axes:
        blocks=[]
        for axis in (a.xaxis,a.yaxis):
            lo,hi=sorted(axis.get_view_interval())
            tol=(hi-lo)*1e-10
            blocks.append([tick.label1 for tick in axis.get_major_ticks()
                           if lo-tol<=tick.get_loc()<=hi+tol])
        blocks.append(a.texts)
        for block in blocks:
            last=[]
            for item in block:
                if not item.get_visible() or not item.get_text():
                    continue
                bb=item.get_window_extent(render)
                if any(bb.overlaps(b) for b in last):
                    errors.append("overlap: "+item.get_text())
                last.append(bb)
                boxes.append(bb)
        for t in [a.xaxis.label,a.yaxis.label,a.title,a._left_title,a.xaxis.offsetText,a.yaxis.offsetText]:
            if t.get_text():
                boxes.append(t.get_window_extent(render))
        if a.get_legend():
            boxes.append(a.get_legend().get_window_extent(render))
    if any(b.x0<-.5 or b.y0<-.5 or b.x1>fig.bbox.width+.5 or b.y1>fig.bbox.height+.5 for b in boxes):
        errors.append("text outside canvas")
    if ax.bbox.width/fig.dpi<1.4 or ax.bbox.height/fig.dpi<1.1:
        errors.append("plot area too small")
    if errors:
        fail("Layout: "+", ".join(errors[:3])+". Increase size, shorten aliases, rotate labels or facet.")
    fig.set_layout_engine("none")
    return len(boxes)


def render(directory,r,f,base):
    style={**base,**f.get("style",{})}
    check_keys(style,"font width_mm height_mm font_pt dpi rotate","style")
    check_axes(r,f)
    family=font_for(r,f,style)
    width,height=style.get("width_mm",112),style.get("height_mm",78)
    dpi=style.get("dpi",320)
    if not (65<=width<=320 and 50<=height<=320 and 300<=dpi<=1200 and width*height*(dpi/25.4)**2<=30000000):
        fail("Check final size (mm), dpi >= 300 and raster <= 30 megapixels")
    folder=Path(directory)
    folder.mkdir(parents=True,exist_ok=True)
    write_csv(folder/"units.csv",r["units"])
    write_csv(folder/"marks.csv",r["marks"])
    title="  ".join(v for v in [f.get("panel"),f.get("title")] if v)
    with mpl.rc_context(settings(style,family)),warnings.catch_warnings():
        warnings.filterwarnings("error",message="Glyph .*missing from font.*")
        warnings.filterwarnings("error",message="constrained_layout not applied.*")
        fig,ax=plt.subplots(figsize=(width/25.4,height/25.4),layout="constrained",dpi=144)
        try:
            cv=Canvas(ax)
            if r["kind"]=="correlation":
                heatmap(cv,r,fig)
            else:
                ax.set_axisbelow(True)
                ax.grid(axis="y",lw=.55,color="#D7E1E5")
                for k in ("x","y"):
                    if f.get(k+"scale")=="log":
                        getattr(ax,"set_"+k+"scale")("log",base=10)
                standard(cv,r,f)
                for k in ("x","y"):
                    if k+"lim" in f:
                        getattr(ax,"set_"+k+"lim")(f[k+"lim"])
                for k,axis in (("x",ax.xaxis),("y",ax.yaxis)):
                    if f.get(k+"scale")=="log":
                        lo,hi=axis.get_view_interval()
                        if hi/lo<15:
                            ticks=[lo*(hi/lo)**(i/3) for i in range(4)]
                            axis.set_major_locator(ticker.FixedLocator(ticks))
                        axis.set_major_formatter(ticker.FuncFormatter(lambda v,pos: f"{v:.4g}"))
                        axis.set_minor_formatter(ticker.NullFormatter())
                if ref:=f.get("reference"):
                    x0,x1=ax.get_xlim()
                    cv.tag(cv.handles[-1],"reference",[("M",x0,ref["value"],"reference"),
                           ("L",x1,ref["value"],"reference")],"#505660")
                for a in f.get("annotations",[]):
                    check_keys(a,"mark text source","annotation")
                    if not a.get("source") or not a.get("text") or not 1<=a["mark"]<=len(r["marks"]):
                        fail("Annotation needs source, text and valid 1-based mark")
                    m=r["marks"][a["mark"]-1]
                    if m["y"] is None:
                        fail("Cannot annotate an absent estimate")
                    if r["kind"] in ("compare","paired","bar","share"):
                        x=r["levels"].index(m["x"])+.74*(r["series"].index(m["series"])-(len(r["series"])-1)/2)/len(r["series"])
                    else:
                        x=(m["left"]+m["right"])/2 if "left" in m else m["x"]
                    ax.annotate(a["text"],(x,m["high"] if m.get("high") is not None else m["y"]),
                                xytext=(0,5),textcoords="offset points",ha="center",va="bottom",fontsize=8)
            ax.set_xlabel(r["xlabel"])
            ax.set_ylabel(r["ylabel"])
            ax.set_title(title,loc="left")
            if angle:=style.get("rotate",0):
                plt.setp(ax.get_xticklabels(),rotation=angle,ha="right",rotation_mode="anchor")
            checks=layout(fig,ax)
            pts=list(fig.get_size_inches()*72)
            left,bottom,w,h=ax.get_position().bounds
            labels=[title,r["xlabel"],r["ylabel"],*[a.get_label() for a in cv.handles],
                    *[a["text"] for a in f.get("annotations",[])]]
            proof=dict(axes_pt=[left*pts[0],bottom*pts[1],w*pts[0],h*pts[1]],points=pts,
                       xlim=list(ax.get_xlim()),ylim=list(ax.get_ylim()),xscale=ax.get_xscale(),yscale=ax.get_yscale(),
                       labels=[line for label in labels for line in label.splitlines()],
                       font=family,font_pt=style.get("font_pt",9),layout_boxes=checks,dpi=dpi,
                       size_mm=[width,height],series_encoding=[
                           dict(name=s,color=COLORS[j],marker=MARKERS[j],hatch=HATCH[j],line=str(DASH[j]))
                           for j,s in enumerate(r["series"])])
            write_csv(folder/"elements.csv",cv.items)
            write_json(folder/"axes.json",proof)
            fig.savefig(folder/"figure.svg",metadata={"Date":None})
            fig.savefig(folder/"figure.pdf",metadata={"CreationDate":None,"ModDate":None})
            fig.savefig(folder/"figure.png",dpi=dpi)
        finally:
            plt.close(fig)
    audit=check_files(folder,proof,cv.items)
    audit.update(font=family,layout_boxes=checks,size_mm=proof["size_mm"],dpi=dpi)
    write_json(folder/"preflight.json",audit)
    return audit
