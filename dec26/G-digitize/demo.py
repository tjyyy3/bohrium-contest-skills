"""Create two original fixtures, run the public CLI and compare with the generating geometry."""
import argparse
import csv
import html
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
L,T,R,B = 100,46,860,430
W,H = 920,506
LOG_MIN = math.log10(.004)
BARS = [(1.1,.75),(2,.24),(2.65,.56),(3.2,.92),(4.5,.68),
        (5.1,.12),(6.5,.64),(7.8,.89),(8.7,.31),(9.3,.59)]


def xp(x):
    return L+x*(R-L)/10


def yp(y,log):
    fraction = (math.log10(y)-LOG_MIN)/(3-LOG_MIN) if log else y
    return B-(B-T)*fraction


def curves(log):
    if log:
        return {"Fresh":("#09b5dc",lambda x:10**(1.55-.32*x+.48*math.sin(x*1.53))),
                "Aged":("#1565bf",lambda x:10**(-1.48+.26*x+.42*math.cos(x*1.5)))}
    return {"Reference":("#141414",lambda x:.38)}


def build(folder,log):
    folder.mkdir()
    im = Image.new("RGB",(W,H),"white")
    draw = ImageDraw.Draw(im)
    def line(points,ink="black",width=1):
        draw.line([(round(x),round(y)) for x,y in points],fill=ink,width=width)
    def text(x,y,msg):
        draw.text((round(x),round(y)),msg,fill="black")
    x_ticks = list(range(0,11,2))
    y_ticks = [.01,.1,1,10,100,1000] if log else []
    for x in x_ticks:
        u = xp(x)
        line([(u,B),(u,B+6)])
        text(u-4,B+10,str(x))
    if log:
        for e in range(-3,4):
            for multiple in range(1,10):
                value = multiple*10**e
                y = yp(value,True)
                if T<=y<=B:
                    line([(L-(7 if multiple==1 else 3),y),(L,y)])
                    if multiple==1:
                        text(L-42,y-5,str(value))
    label = "Yield (mV)" if log else "Frame fraction"
    text(L,15,label)
    text((L+R)/2-24,H-36,"Time (ms)")
    specs = []
    if not log:
        for x,y in BARS:
            u,v = round(xp(x)),round(yp(y,False))
            draw.rectangle((u-6,v,u+6,B),fill="#cf4b28")
        specs.append({"name":"Pulse","color":"#cf4b28","type":"bar"})
    for name,(ink,func) in curves(log).items():
        line([(xp(u/76),yp(func(u/76),log)) for u in range(761)],ink,3)
        specs.append({"name":name,"color":ink,"type":"line"})
    line([(L,T),(R,T),(R,B),(L,B),(L,T)])
    for i,s in enumerate(specs):
        u,v = 119,69+21*i
        if s["type"]=="bar":
            line([(u+14,v-6),(u+14,v+6)],s["color"],12)
        else:
            line([(u,v),(u+29,v)],s["color"],3)
        text(u+36,v-6,s["name"])
    file = folder/("source.jpg" if log else "source.png")
    im.save(file,quality=82)
    if log:
        meta = {"x_axis":{"label":"Time","unit":"ms","ticks":x_ticks},
                "y_axis":{"label":"Yield","unit":"mV","scale":"log10","ticks":y_ticks},
                "series":specs}
    else:
        meta = {"x_ticks":x_ticks,"x_range":[0,10],"x_label":"Time (ms)",
                "y_label":label,"y_scale":"height_fraction","series":specs}
    meta["legend_box"] = [113,52,247,103]
    (folder/"meta.json").write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8")
    return file


def measure(file):
    folder = file.parent
    log = file.suffix==".jpg"
    rows = {}
    with (folder/"out"/"data.csv").open(encoding="utf-8",newline="") as f:
        reader = csv.reader(f)
        if next(reader)!=["series","x","y"]:
            raise ValueError("CSV header mismatch")
        for name,x,y in reader:
            rows.setdefault(name,[]).append((float(x),float(y)))
    lines = []
    for name,(_,func) in curves(log).items():
        pts = rows.get(name,[])
        if not pts:
            lines.append(f"{name}: missing")
            continue
        errors = [abs(yp(y,log)-yp(func(x),log)) for x,y in pts]
        p95 = np.quantile(errors,.95)
        lines.append(f"{name}: {len(pts)} points, vertical error p95 {p95:.2f} px, max {max(errors):.2f} px")
    if not log:
        sticks = rows.get("Pulse",[])
        matches = set()
        for x,y in sticks:
            for k,(u,v) in enumerate(BARS):
                if math.hypot(xp(x)-xp(u),yp(y,False)-yp(v,False))<=3:
                    matches.add(k)
        lines.append(f"Pulse: {len(sticks)} detected, {len(matches)}/{len(BARS)} tips within 3 px")
    return lines


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination",type=Path,help="new demo directory")
    args = cli.parse_args()
    root = args.destination.resolve()
    if root.exists():
        cli.error("Choose a new demo directory to preserve earlier examples")
    root.mkdir(parents=True)
    content = ["""<!doctype html><html lang="zh"><meta charset="utf-8">
<title>原图与可编辑重绘对照</title>
<style>
body{max-width:1440px;margin:32px auto;font:16px/1.6 system-ui;color:#163555;padding:0 3%}
figure{margin:0}img{display:block;width:100%;border:1px solid #ccd8dc}
section{display:grid;grid-template-columns:1fr 1fr;gap:16px}a{color:#076e76}
pre{background:#eef6f5;padding:12px;white-space:pre-wrap}
@media(max-width:740px){section{grid-template-columns:1fr}}
</style><h1>栅格估读与矢量重绘</h1>
<p>两张合成图都由本次演示生成。曲线误差按恢复的 x 代回生成函数，再换算成图上的纵向像素差。未采到的点不计入分位数。</p>"""]
    for name,title,log in [("log","相近蓝色与对数主次刻度",True),("mix","水平线遮挡竖棒与相对高度",False)]:
        folder = root/name
        image = build(folder,log)
        cmd = [sys.executable,"-B","-X","utf8"]
        subprocess.run(cmd+[str(HERE/"digitize.py"),str(image),str(folder/"meta.json"),str(folder/"out")],
                       check=True,stdout=subprocess.DEVNULL)
        subprocess.run(cmd+[str(HERE/"verify.py"),str(image),str(folder/"out")],
                       check=True,stdout=subprocess.DEVNULL)
        lines = "\n".join(measure(image))
        print(name,lines,sep="\n")
        content.append(f'<h2>{title}</h2><section><figure>输入图<img src="{name}/{image.name}" alt="输入图"></figure>'
                       f'<figure>矢量重绘<img src="{name}/out/figure.svg" alt="矢量重绘"></figure></section>'
                       f'<pre>{html.escape(lines)}</pre><a href="{name}/meta.json">坐标说明</a> · '
                       f'<a href="{name}/out/figure.svg">查看 SVG</a> · <a href="{name}/out/data.csv">数据表</a> · '
                       f'<a href="{name}/out/result.json">标定与检查</a>')
    (root/"index.html").write_text("\n".join(content)+"\n</html>\n",encoding="utf-8")
    print("Open index.html in the new demo directory.")


if __name__=="__main__":
    main()
