"""Render only the data analyzed. No user identifiers displayed as plot labels."""
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path

import numpy as np

BLUE, TEAL, RED, INK = "#21476a", "#087b70", "#b64321", "#182e40"


def draw(dest, plan, series, units, retained, analysis):
    with ExitStack() as stack:
        if not os.environ.get("MPLCONFIGDIR"):
            config = stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd()))
            os.environ["MPLCONFIGDIR"] = config
            stack.callback(os.environ.pop, "MPLCONFIGDIR", None)
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import pyplot as plt, font_manager
        fonts = {f.name for f in font_manager.fontManager.ttflist}
        extra = [f for f in ("Noto Sans CJK SC","Microsoft YaHei","SimHei","WenQuanYi Micro Hei") if f in fonts]
        with plt.rc_context({"font.family":["DejaVu Sans", *extra], "font.size":10, "text.parse_math":False,
                             "axes.spines.top":False, "axes.spines.right":False, "axes.edgecolor":"#a4b6c1",
                             "text.color":INK, "axes.labelcolor":INK, "ytick.color":INK, "xtick.color":INK,
                             "svg.hashsalt":"unit-analysis"}):
            fig, ax = plt.subplots(figsize=(8.4,4.6), layout="constrained")
            stack.callback(plt.close,fig)
            ax.set_axisbelow(True)
            ax.grid(axis="x", color="#dde7eb", linewidth=.75)
            fields = plan["fields"]
            labels = {}

            def label(k, fallback):
                title = f"{k} ({fields[k].get('unit') or '?'})"
                if len(title)>55 or not extra and any(ord(c)>255 for c in title):
                    labels[fallback] = title
                    return fallback
                return title

            v = plan.get("value")
            r = analysis.get("estimate")
            groups = list(series)
            if groups and all(series.values()) and plan["design"] == "paired":
                d = np.array([u["delta"] for u in units if u["included"]])
                j = np.arange(1,len(d)+1)
                flags = analysis["sensitivity"]["difference"].get("flag_indices_1based",[])
                marked = np.isin(j,flags)
                ax.axvline(0,color=INK,lw=1,ls="--",label="Zero difference")
                if r:
                    ax.axvspan(*r["ci"],alpha=.14,color=TEAL,label=f"{r['nominal_level']:.1%} interval")
                    ax.axvline(r["estimate"],color=TEAL,lw=1.8,label=f"Estimate {r['estimate']:.4g}")
                ax.scatter(d[~marked],j[~marked],s=30 if len(d)<80 else 10,color=BLUE,alpha=.82)
                if flags:
                    ax.scatter(d[marked],j[marked],marker="D",s=37,color=RED,label="Fence flag")
                ax.set_ylim(.4,len(j)+.6)
                ax.set_yticks(j if len(d)<=15 else np.unique(np.linspace(1,len(d),6).astype(int)))
                ax.set_ylabel("Complete pair index")
                direction = groups[1] + " − " + groups[0]
                if len(direction)>40 or not extra and any(ord(c)>255 for c in direction if c!="−"):
                    labels["Second minus first"] = direction
                    direction = "Second minus first"
                ax.set_xlabel(direction + "   /   " + label(v,"Value"))
                ax.legend(frameon=False,loc="upper left",bbox_to_anchor=(1.01,1))
                title = f"Within-unit differences    /    {len(d)} complete pairs"
                purpose = "Pair order follows included units. Zero is the reference. Shading is for the estimated parameter."
            elif groups and all(series.values()) and plan["design"] == "association":
                x = plan["x"]
                ax.scatter(series[x],series[v],s=18,alpha=.55,c=TEAL,edgecolors="none")
                ax.set_xlabel(label(x,"X"))
                ax.set_ylabel(label(v,"Y"))
                title = f"Complete observations    /    n = {len(series[x])}"
                purpose = "Examine curvature, ties, spread and leverage. Coincident units can overlap."
            elif groups and all(series.values()) and len(groups)<=12:
                ticks = []
                for i,(key,y) in enumerate(series.items(),1):
                    stripe = ((np.arange(len(y))*.61803398875)%1-.5)*.44
                    ax.scatter(y,i+stripe,color=BLUE,alpha=.4 if len(y)<300 else .17,s=14)
                    q1,m,q3 = np.quantile(y,[.25,.5,.75])
                    ax.plot([q1,q3],[i,i],lw=4,color=TEAL,solid_capstyle="round")
                    ax.scatter([m],[i],marker="|",s=135,color=INK,zorder=4)
                    k = key
                    if len(k)>22 or not extra and any(ord(c)>255 for c in k):
                        k = f"Group {i}"
                        labels[k] = key
                    ticks.append(f"{k}  (n={len(y)})")
                ax.set_yticks(range(1,len(groups)+1),ticks)
                ax.set_ylim(.5,len(groups)+.5)
                ax.set_xlabel(label(v,"Value"))
                title = "Unit distributions    /    median and middle 50%"
                purpose = "Dots represent units. Vertical offsets separate overlapping values and have no numeric meaning."
            else:
                if groups:
                    return {"status":"skipped","reason":"Empty level or more than 12 levels. Review group coverage."}
                if not v:
                    return {"status":"skipped","reason":"Specify a numeric value for a record histogram."}
                y = [z["data"][v] for z in retained if z["data"][v] is not None]
                if not y:
                    return {"status":"skipped","reason":"No numeric observations."}
                ax.hist(y,bins=min(40,max(1,int(len(y)**.5))),color=TEAL,edgecolor="white")
                ax.set_xlabel(label(v,"Value"))
                ax.set_ylabel("Count")
                title = f"Record distribution    /    n = {len(y)}"
                purpose = "Retained records, before any unit aggregation. Bins = floor(sqrt(n)), capped at 40."
            ax.set_title(title,loc="left",fontweight="bold",pad=13,color=INK)
            fig.savefig(dest/"plot.png",dpi=155)
            fig.savefig(dest/"plot.svg",metadata={"Date":None})
            return {"status":"rendered","purpose":purpose,"labels":labels, "version":matplotlib.__version__,
                    "files":["plot.svg","plot.png"]}
