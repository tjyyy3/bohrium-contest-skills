"""Figures and captions are derived only from the current unit table."""
import warnings
from statistics import fmean
from tables import require


def draw(ctx, result, event):
    cfg=ctx["plan"]
    metrics,groups,units=ctx["rules"],ctx["levels"],ctx["units"]
    defaults=list(cfg.get("compare",[]))+list(cfg.get("correlate",[]))
    plots=cfg.get("plots",defaults or list(metrics)[:1])
    require(isinstance(plots,list),"plots must be a list")
    if not plots:
        return
    import matplotlib as mpl
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    mpl.rcParams.update({"svg.fonttype":"none","svg.hashsalt":"meter",
        "font.family":"DejaVu Sans","font.size":10,"axes.spines.top":False,
        "axes.spines.right":False,"axes.edgecolor":"#93a2b4","axes.labelcolor":"#223646",
        "xtick.color":"#324755","ytick.color":"#324755","text.color":"#152e41",
        "axes.titleweight":"bold","axes.titlepad":18,"axes.labelpad":10})
    palette=["#137978","#355491","#b0552b","#7863a5","#567435"]
    for ix,request in enumerate(plots,1):
        cols=[request] if isinstance(request,str) else request
        require(isinstance(cols,list) and 1<=len(cols)<=2 and
                len(set(cols))==len(cols) and set(cols)<=set(metrics),"Invalid figure fields",fields=cols)
        sel=[u for u in units if all(u[c] is not None for c in cols)]
        if not sel:
            result["issues"].append(dict(kind="insufficient",message="Empty figure omitted",fields=cols))
            continue
        aliases={}
        def label(s, code, limit=42):
            if len(s)<=limit and s.isascii() and s.isprintable() and "$" not in s:
                return s
            aliases[code]=s
            return code
        def axis(c):
            unit=metrics[c].get("unit")
            return label(c+(" ("+unit+")" if unit else ""),"M"+str(list(metrics).index(c)+1))
        name="figure-"+str(ix).zfill(2)
        single=len(cols)==1
        require(not single or len(groups)<=24,"Too many groups for a single dot plot; facet in an extension")
        fig,ax=plt.subplots(figsize=(8.2,max(4.3,1.9+.67*len(groups)) if single else 5.2),
                            layout="constrained")
        try:
            ax.set_axisbelow(True)
            ax.grid(axis="x" if single else "both",lw=.7,color="#dfe7ec")
            pooled={}
            if single:
                c=cols[0]
                paired=cfg.get("paired",False)
                gc={g:[u for u in sel if u["group"]==g] for g in groups}
                if not paired and any(s["field"]==c and s["readings"]>s["n"] for s in result["statistics"]):
                    pooled={s["group"]:s["record_mean"] for s in result["statistics"]
                            if s["field"]==c and "record_mean" in s}
                def offset(u):
                    return 0 if paired else ((u["index"]*.61803398875)%1-.5)*.36
                if paired:
                    left={u["id"]:u[c] for u in gc[groups[0]]}
                    for u in gc[groups[1]]:
                        if u["id"] in left:
                            ax.plot([left[u["id"]],u[c]],[0,1],color="#abb8c4",lw=.85,zorder=1,alpha=.6)
                for i,g in enumerate(groups):
                    vals=[u[c] for u in gc[g]]
                    if not vals:
                        continue
                    ax.scatter(vals,[i+offset(u) for u in gc[g]],s=39 if len(sel)<80 else 12,
                               color=palette[i%len(palette)],edgecolors="white",linewidths=.5,
                               alpha=.76 if len(sel)<100 else .46,zorder=2)
                    if not paired:
                        ax.scatter([fmean(vals)],[i],marker="D",s=86,color="#172d3e",
                                   edgecolors="white",linewidths=1.1,zorder=3)
                    if g in pooled:
                        ax.scatter([pooled[g]],[i+.28],marker="s",s=58,facecolors="none",
                                   edgecolors="#aa491b",linewidths=1.6,zorder=3)
                ticks=[label(g,"G"+str(i+1),18)+"   n="+str(len(gc[g])) for i,g in enumerate(groups)]
                ax.set_yticks(list(range(len(groups))),ticks)
                ax.set_ylim(len(groups)-.53,-.53)
                ax.set_xlabel(axis(c))
                ax.set_title("Matched units   /   lines join complete pairs" if paired else
                             ("Unit means   /   diamond = unit average   /   square = reading average"
                              if pooled else "Unit means   /   diamond = equal-weight mean"),loc="left",fontsize=12)
                caption=("点表示有效单位均值，连线只连接两侧都有读数的同一单位。" if paired else
                         "每个点代表一个有效单位，纵向错开仅用于显示。菱形为单位等权均值。")
                if pooled:
                    caption+="空心方块为按记录计算的读数均值，取自 statistics.csv，仅用于检查权重敏感性。"
                caption+="n 为各组有效单位数，图中无误差条。"
            else:
                x,y=cols
                ax.scatter([u[x] for u in sel],[u[y] for u in sel],s=31,color="#087c79",
                           edgecolors="white",linewidths=.5,alpha=.68)
                ax.set_xlabel(axis(x))
                ax.set_ylabel(axis(y))
                ax.set_title("Complete unit means   /   n="+str(len(sel)),loc="left",fontsize=13)
                caption="每点表示同一单位在同一条件下的完整均值对，重合点可能遮挡。未画拟合线。"
            ax.margins(x=.09)
            with warnings.catch_warnings():
                warnings.simplefilter("error",UserWarning)
                fig.canvas.draw()
                bbox=ax.get_tightbbox(fig.canvas.get_renderer())
                require(bbox.x0>=-1 and bbox.y0>=-1 and bbox.x1<=fig.bbox.x1+1 and bbox.y1<=fig.bbox.y1+1,
                        "Figure labels exceed canvas",figure=name)
                fig.savefig(ctx["out"]/(name+".png"),dpi=200)
                fig.savefig(ctx["out"]/(name+".svg"),metadata={"Date":None})
            entry=dict(png=name+".png",svg=name+".svg",data="units.csv",fields=cols,
                       unit_rows=[u["index"] for u in sel],n=len(sel),caption=caption,
                       aliases=aliases,reading_means=pooled,xlim=list(map(float,ax.get_xlim())),ylim=list(map(float,ax.get_ylim())))
            result["figures"].append(entry)
            event("figure",file=entry["png"],fields=cols,n=len(sel))
        finally:
            plt.close(fig)
