"""Synthetic mechanism checks only. make -> predict (no truth access) -> audit."""
import argparse
from collections import Counter
from html import escape
from html.parser import HTMLParser
import math
from pathlib import Path
import random
from statistics import median
from PIL import Image, ImageDraw
from intake import load, dump
from measure import measure
from tables import decode
from view import rgb

INK=(0,89,147)

def grouped(rng):
    batch=f"{rng.randrange(99):02d}"
    a,b=[f"{rng.random()*3:.3f}" for _ in range(2)]
    c,d=["−"+f"{rng.random():.2f}" for _ in range(2)]
    table=f"""<table><thead><tr><th rowspan="2">Batch</th><th colspan="2">E (mV)</th>
<th rowspan="2">n</th></tr><tr><th>Dry</th><th>Wet</th></tr></thead>
<tbody><tr><td rowspan="2">{batch}</td><td>{a}</td><td>{b}*</td><td>3</td></tr>
<tr><td>{c}</td><td>{d}</td><td>5</td></tr></tbody></table>"""
    truth=[["Batch","E (mV)","E (mV)","n"],["Batch","Dry","Wet","n"],
           [batch,a,b+"*","3"],[batch,c,d,"5"]]
    return table,truth

def make(root,seed,stress=False,jpeg=False,tolerance=60):
    rng=random.Random(seed)
    cases=[]
    truth=[]
    root.mkdir(parents=True,exist_ok=True)
    for height in (96,192,384):
        for axis in ("log","linear"):
            for reverse in (False,True):
                name=f"strip-{len(cases):02d}"+(".jpg" if jpeg else ".png")
                top=14
                bottom=top+height
                levels=[0.1,1,10,100] if axis=="log" else [2,12,22,32]
                if not reverse:
                    levels.reverse()
                ticks=[[top+i*height//3,v] for i,v in enumerate(levels)]
                tags=["clean"]*6+["gap","split","wide","fused"]
                if stress:
                    tags+=["diagonal","coincident"]
                cols=[65+i*height//4 for i in range(len(tags))]
                w,h=cols[-1]+25,bottom+18
                im=Image.new("RGB",(w*4,h*4),"white")
                g=ImageDraw.Draw(im)
                g.line((164,top*4,164,bottom*4,(w-8)*4,bottom*4),fill="black",width=4)
                for y,_ in ticks:
                    g.line((140,y*4,164,y*4),fill="black",width=4)
                rng.shuffle(tags)
                targets=[]
                for x,tag in zip(cols,tags):
                    pos=rng.uniform(.2,.8)
                    y=top+pos*height
                    def dot(Y,r,dx=0):
                        cx,cy=(x+dx)*4+2,round(4*Y+1.5)
                        g.ellipse((cx-r,cy-r,cx+r,cy+r),fill=INK)
                    if tag=="clean":
                        dot(y,rng.choice([6,8,10]))
                    elif tag=="split":
                        dot(y,8)
                        dot(y+(-1 if pos>.5 else 1)*height/5,8)
                    elif tag=="wide":
                        dot(y,28)
                    elif tag=="fused":
                        dot(y,8)
                        dot(y+3,8)
                    elif tag=="diagonal":
                        dot(y,8)
                        dot(y+2,8,2)
                    elif tag=="coincident":
                        dot(y,8)
                        dot(y,8)
                    targets.append({"label":tag})
                    if tag=="clean":
                        z=pos if reverse else 1-pos
                        value=10**(3*z-1) if axis=="log" else 2+30*z
                        targets[-1].update(px=y,value=value)
                im=im.resize((w,h),Image.Resampling.LANCZOS)
                g=ImageDraw.Draw(im)
                for y,v in ticks:
                    g.text((1,y-6),str(v),fill="black")
                if jpeg:
                    im.save(root/name,quality=80)
                else:
                    im.save(root/name)
                table,cells=grouped(rng)
                cfg={"panel":"trial","box":[45,top,w-9,bottom],
                     "x":{"scale":"linear","ticks":[[cols[0],0],[cols[-1],len(cols)-1]]},
                     "y":{"L":{"scale":"auto","ticks":ticks,"unit":"mV"}},
                     "series":[{"name":"signal","axis":"L","columns":cols,"rgb":INK,"tolerance":tolerance,"max_width":7}]}
                cases.append({"file":name,"config":cfg,"table":table})
                truth.append({"targets":targets,"grid":cells,"axis":axis})
    dump(root/"cases.json",cases)
    dump(root/"truth.json",truth)
    print("Synthetic strips and grouped tables",len(cases),"seed",seed)

class PlainRows(HTMLParser):
    """Reference: read each physical row in order, with no span handling."""
    def __init__(self):
        super().__init__()
        self.rows=[]
        self.open=False
    def handle_starttag(self,tag,attrs):
        if tag=="tr":
            self.rows.append([])
        if tag in ("td","th"):
            self.open=True
            self.rows[-1].append("")
    def handle_data(self,text):
        if self.open:
            self.rows[-1][-1]+=text
    def handle_endtag(self,tag):
        if tag in ("td","th"):
            self.open=False

def centroid(im,cfg):
    # Give this comparator the correct scale, using the labelled middle tick.
    series=cfg["series"][0]
    (a,v0),(_,v1),_,(b,v3)=cfg["y"]["L"]["ticks"]
    log=not math.isclose(v1-v0,(v3-v0)/3)
    rows=[]
    for x in series["columns"]:
        hits=[y for y in range(a,b) if math.dist(im.getpixel((x,y)),series["rgb"])<=series["tolerance"]]
        if not hits:
            rows.append({})
            continue
        p=sum(hits)/len(hits)
        t=(p-a)/(b-a)
        linear=v0+(v3-v0)*t
        correct=v0*(v3/v0)**t if log else linear
        rows.append({"px":p,"linear":linear,"calibrated":correct})
    return rows

def predict(root):
    all_predictions=[]
    for case in load(root/"cases.json"):
        cfg=case["config"]
        im=rgb(root/case["file"])
        report=measure(im,cfg)["panels"][0]
        observed=report["series"][0]["samples"]
        cfg["series"][0]["isolated"]=True
        compact=measure(im,cfg)["panels"][0]["series"][0]["samples"]
        reader=PlainRows()
        reader.feed(case["table"])
        grid=decode(case["table"])["grids"][0]["rows"]
        all_predictions.append({"centroid":centroid(im,cfg),"guard":observed,"compact":compact,
                                "physical":reader.rows,"expanded":grid})
    dump(root/"predictions.json",all_predictions)
    print("Saved predictions for",len(all_predictions),"strips")

def audit(root):
    counts=Counter()
    errs={k:[] for k in ("linear","calibrated","guard","compact")}
    paired={s:[] for s in ("linear","log")}
    failures=[]
    for i,(truth,pred) in enumerate(zip(load(root/"truth.json"),load(root/"predictions.json"),strict=True)):
        for j,(t,c,p) in enumerate(zip(truth["targets"],pred["centroid"],pred["guard"],strict=True)):
            tag=t["label"]
            m=pred["compact"][j]
            counts[tag]+=1
            if tag!="clean":
                counts[tag+"_centroid_accept"]+=bool(c)
                counts[tag+"_guard_accept"]+=int("px" in p)
                counts[tag+"_compact_accept"]+=int("px" in m)
                for mode,item in (("guard",p),("compact",m)):
                    if "px" in item:
                        failures.append([i,j,tag,mode,item["px"]])
                continue
            if c and "px" in m:
                paired[truth["axis"]].append([abs(v/t["value"]-1) for v in (c["linear"],c["calibrated"],m["y"]["value"])])
            if c:
                counts["centroid_within_1px"]+=int(abs(c["px"]-t["px"])<=1)
                for key in ("linear","calibrated"):
                    errs[key].append(abs(c[key]/t["value"]-1))
            for mode,item in (("guard",p),("compact",m)):
                if "px" in item:
                    counts[mode+"_within_1px"]+=int(abs(item["px"][1]-t["px"])<=1)
                    lo,hi=item["y"]["range"]
                    counts[mode+"_in_range"]+=int(lo<=t["value"]<=hi)
                    errs[mode].append(abs(item["y"]["value"]/t["value"]-1))
                else:
                    failures.append([i,j,tag,mode,item["unreadable"]])
        for r,row in enumerate(truth["grid"]):
            for k,v in enumerate(row):
                counts["cells"]+=1
                for mode in ("physical","expanded"):
                    obs=pred[mode]
                    counts[mode]+=int(r<len(obs) and k<len(obs[r]) and obs[r][k]==v)
    report={"counts":dict(counts),"median_relative_error":{k:median(v) if v else "no reads" for k,v in errs.items()},
            "clean_read_count":{k:len(v) for k,v in errs.items()},"review":failures}
    report["paired_clean"]={s:{"n":len(rows),"median_relative_error":dict(zip(
        ["linear","calibrated","compact"],[median(z) for z in zip(*rows)]))}
        for s,rows in paired.items()}
    dump(root/"report.json",report)
    print("Synthetic only",counts)
    print("Median absolute relative error",report["median_relative_error"])
    print("Inspect failures in report.json:",len(failures))

def make_layouts(root,seed):
    """Tile independent grouped rectangles before rendering them into HTML."""
    root.mkdir(exist_ok=True,parents=True)
    rng=random.Random(seed)
    bodies,grids=[],[]
    for k in range(128):
        levels=rng.randint(2,5)
        groups=rng.randint(1,4)
        width=1+levels*groups
        height=2+rng.randint(3,10)
        truth=[['']*width for _ in range(height)]
        origins=[[] for _ in range(height)]
        def tile(i,j,n,m,text):
            attrs=(f' rowspan="{n}"' if n>1 else '')+(f' colspan="{m}"' if m>1 else '')
            tag='th' if i<2 or j==0 else 'td'
            origins[i].append((j,f'<{tag}{attrs}>{escape(text)}</{tag}>'))
            for r in range(i,i+n):
                for c in range(j,j+m):
                    assert not truth[r][c]
                    truth[r][c]=text
        tile(0,0,2,1,'Lot')
        for q in range(groups):
            tile(0,1+q*levels,1,levels,f'Probe {q} (mV)')
            for j in range(levels):
                tile(1,1+q*levels+j,1,1,f't{j}')
        i=2
        while i<height:
            n=rng.randint(1,min(height-i,3))
            tile(i,0,n,1,f'{i-1:03d}')
            for q in range(groups):
                j=1+q*levels
                if rng.random()<.3:
                    tile(i,j,n,levels,'–')
                else:
                    for r in range(i,i+n):
                        for c in range(j,j+levels):
                            value=rng.choice(['ND','−1.20 ± 0.01*','<0.20','~3 × 10⁻²','A & B',f'{rng.random():.4f}'])
                            tile(r,c,1,1,value)
            i+=n
        htmlrows=['<tr>'+''.join(text for _,text in sorted(v))+'</tr>' for v in origins]
        bodies.append('<table><thead>'+''.join(htmlrows[:2])+'</thead><tbody>'+''.join(htmlrows[2:])+'</tbody></table>')
        grids.append(truth)
    dump(root/'tables.json',bodies)
    dump(root/'truth.json',grids)


def predict_layouts(root):
    pred=[]
    for data in load(root/'tables.json'):
        baseline=PlainRows()
        baseline.feed(data)
        d=decode(data)
        pred.append({"physical":baseline.rows,"grid":d["grids"][0] if d["grids"] else {},"alerts":d["review"]})
    dump(root/'pred.json',pred)


def audit_layouts(root):
    total,raw,correct=0,0,0
    failed=[]
    for i,(p,t) in enumerate(zip(load(root/'pred.json'),load(root/'truth.json'),strict=True)):
        g=p['grid'].get('rows',[])
        if t!=g or p['grid'].get('header_rows')!=[1,2]:failed.append(i)
        for r,row in enumerate(t):
            for c,val in enumerate(row):
                total+=1
                raw+=int(c<len(p['physical'][r]) and p['physical'][r][c]==val)
                correct+=int(r<len(g) and c<len(g[r]) and g[r][c]==val)
    out={'cells':total,'plain':raw,'expanded':correct,'failed':failed}
    dump(root/'layout-report.json',out)
    print('Cells, plain hits, expanded hits, failed tables:',total,raw,correct,len(failed),failed[:4])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("--seed",type=int,default=7319)
    p.add_argument("--layouts",action="store_true",help="only run the random grouped-table layout check")
    p.add_argument("--stress",action="store_true",help="add diagonal and coincident dots")
    p.add_argument("--tolerance",type=float,default=60,help="colour radius for all methods")
    p.add_argument("--jpeg",action="store_true",help="compress at quality 80")
    p.add_argument("--step",choices=["all","make","predict","audit"],default="all")
    a=p.parse_args()
    if a.step in ("make","all"):
        if a.layouts:
            make_layouts(a.root,a.seed)
        else:
            make(a.root,a.seed,a.stress,a.jpeg,a.tolerance)
    if a.step in ("predict","all"):
        (predict_layouts if a.layouts else predict)(a.root)
    if a.step in ("audit","all"):
        (audit_layouts if a.layouts else audit)(a.root)
