"""Local synthetic example only. Draw one figure and create a small source pack."""
from pathlib import Path
import argparse
from PIL import Image, ImageDraw, ImageFont
from intake import digest, dump, scan
from read import assemble
from measure import measure
from view import write_views, rgb

BLUE=(0,99,163)
RED=(185,76,24)
INK="#172c3e"
FIG="artifacts/bench.png"

TABLE="""<table><caption>Bench check, separate vials at 25 °C</caption>
<thead><tr><th rowspan="2">Lot</th><th rowspan="2">Bath</th>
<th colspan="2">Signal (mV)</th><th rowspan="2">Q</th><th rowspan="2">n</th></tr>
<tr><th>Start</th><th>End</th></tr></thead>
<tbody><tr><td rowspan="2">03</td><td>Dry</td><td>0.030</td><td>3.20 ± 0.10</td><td>7.0</td><td>3</td></tr>
<tr><td>Wet</td><td>&lt;0.20</td><td>2.40 ± 0.15*</td><td>—</td><td>3</td></tr></tbody>
</table>"""

def draw_figure(file):
    im=Image.new("RGB",(1120,570),"white")
    g=ImageDraw.Draw(im)
    def label(x,y,text,size=18,fill=INK,anchor="lm"):
        font=ImageFont.load_default(size=size)
        g.text((x,y),text,font=font,fill=fill,anchor=anchor)
    label(44,34,"A   Ramp test",26)
    label(798,34,"B   Probe layout",26)
    g.line((764,20,764,540),fill="#d2dbdf",width=2)
    label(90,83,"Signal (mV)",19,BLUE)
    label(630,83,"Bath (deg C)",19,RED,"rm")
    for y,left,right in [(120,"100","80"),(240,"10","60"),(360,"1","40"),(480,"0.1","20")]:
        g.line((88,y,632,y),fill="#d6dfe3",width=1)
        label(78,y,left,18,BLUE,"rm")
        label(643,y,right,18,RED)
    g.line((90,120,90,480,630,480,630,120),fill=INK,width=2)
    for i,x in enumerate(range(90,631,135)):
        g.line((x,480,x,487),fill=INK,width=2)
        label(x,506,str(i),anchor="mm")
    label(360,543,"Time (h)",anchor="mm")
    for offset,colour,tag in [(206,BLUE,"Signal"),(337,RED,"Bath")]:
        g.line((offset,35,offset+28,35),fill=colour,width=4)
        label(offset+36,35,tag,18,colour)
    for colour,ys in [(BLUE,[420,370,300,240,190]),(RED,[390,330,270,220,157])]:
        pts=[(90+i*135,y) for i,y in enumerate(ys)]
        g.line(pts,fill=colour,width=3)
        for x,y in pts:
            if colour==BLUE:
                g.ellipse((x-4,y-4,x+4,y+4),fill=colour)
            else:
                g.rectangle((x-4,y-4,x+4,y+4),fill=colour)
    label(496,265,"10.0 mV",15,BLUE)
    g.rounded_rectangle((804,106,1080,477),radius=22,fill="#eef3f6",outline="#acbfc9",width=2)
    g.rectangle((858,256,1026,386),fill="white",outline=INK,width=3)
    g.rectangle((863,284,1021,380),fill="#cfe4e9")
    g.rounded_rectangle((931,185,953,342),radius=8,fill=BLUE)
    g.line((942,185,942,151,1024,151),fill=INK,width=4)
    label(880,218,"Probe",16)
    g.line((907,235,937,250),fill=INK,width=2)
    label(942,418,"Vial",17,anchor="mm")
    label(942,515,"Schematic / not to scale",17,anchor="mm")
    im.save(file)

def create(base):
    root=base/"input"
    (root/"artifacts").mkdir(parents=True,exist_ok=True)
    draw_figure(root/FIG)
    question="A 在 2 h 的信号与浴温？区分原标注和估读。B 的蓝色是什么？逐格读表，能否说干湿显著不同？"
    scope={"required_actual_image_files":[{"file":FIG,"sha256":digest(root/FIG)}],
           "required_literal_source_table_ids":["T7"]}
    dump(root/"case.json",{"case_id":"synthetic-ramp","source":{"paper_id":"demo"},
         "task_instruction":question,"organizer_supplied_scope":scope,
         "output_contract":dict.fromkeys(["case_id","status","result","claims","uncertainties"],"required")})
    (root/"task.md").write_text("独立合成示例，仅限本包。\n"+question+"\n",encoding="utf-8")
    dump(root/"material.json",{"paragraphs":[
        {"paragraph_id":"F2","type":"figure_caption","text":"Fig. 2. A: blue circles, left; orange squares, right. B: blue probe, not to scale."},
        {"paragraph_id":"T7","type":"table","text":TABLE},
        {"paragraph_id":"N8","text":"n counts technical repeats within each vial."},
        {"paragraph_id":"F3","type":"figure_caption","text":"Fig. 3. Storage test."}]})
    cfg={"panel":"A","box":[84,112,637,488],"legend_box":[200,21,440,51],
         "x":{"label":"Time (h)","ticks":[[90,0],[225,1],[360,2],[495,3],[630,4]],"unit":"h","scale":"linear"},
         "y":{"left":{"label":"Signal (mV)","ticks":[[120,100],[240,10],[360,1],[480,0.1]],"unit":"mV","scale":"auto"},
              "right":{"label":"Bath (deg C)","ticks":[[120,80],[240,60],[360,40],[480,20]],"unit":"deg C","scale":"linear"}},
         "series":[{"name":"Signal","axis":"left","swatch":[218,35],"columns":[90,225,360,495,630],"max_width":11},
                   {"name":"Bath","axis":"right","swatch":[349,35],"columns":[90,225,360,495,630],"max_width":11}]}
    dump(base/"marks.json",cfg)
    return cfg

def run(base):
    cfg=create(base)
    work=base/"work"
    idx=scan(base/"input",work)
    if idx["alerts"]:
        raise ValueError(idx["alerts"])
    im=rgb(base/"input"/FIG)
    write_views(im,None,work,1,100,None)
    data=measure(im,cfg)
    dump(work/"points.json",data)
    panel=data["panels"][0]
    if any("unreadable" in r for s in panel["series"] for r in s["samples"]):
        raise ValueError("inspect points.json")
    a,b=[s["samples"][2]["y"] for s in panel["series"]]
    answer=f"2 h 约 {a['value']:.1f} mV 和 {b['value']:.0f} °C。B 为探头示意。表中没有足够依据判断显著性。"
    notes={"status":"answered","result":{"answer":answer,"caption_gaps":[{"ref":"F3","object":"Fig. 3","reason":"仅有图注，未提供像素"}]},
      "figures":{FIG:{"caption":"F2","A":{"legend":"蓝圆左轴信号，橙方右轴浴温","printed":"3 h 蓝点旁 10.0 mV",
        "trend":"两条折线在所示五个时点均上升，连线不增加独立观测。","estimates":panel},
        "B":"右侧蓝色探头伸入小瓶。示意不按比例，无可标定的轴和长度。"}},
      "tables":{"T7":{"groups":"25 °C，03 批，Dry/Wet 两瓶，Start/End 同属 Signal (mV)。与 A 的升温过程分开。",
        "reading":"End 的中心值 Dry 高于 Wet。Wet 的 Start 为 <0.20，Q 的破折号未释。",
        "n":"N8 明确每瓶 3 次技术重复，不能合计为独立样本。"}},
      "claims":[{"kind":"estimate","finding":f"信号约 {a['value']:.1f} mV，浴温约 {b['value']:.0f} °C",
       "ref":"F2","quote":"blue circles, left; orange squares, right","conditions":"升温，2 h",
       "evidence":"原图两点中心，左右轴分别对数、线性。读图范围见 A.estimates 的第 3 个样点。",
       "location":"bench.png A (360,300), (360,270)"},
       {"kind":"direct","finding":"3 h 蓝点旁标注 10.0 mV","ref":"F2","quote":"blue circles, left",
        "evidence":"10.0 mV","conditions":"升温，3 h","location":"bench.png A (496,265)"},
       {"kind":"comparison","finding":"两个系列五个标记位置的读数都依次升高",
        "ref":"F2","quote":"A: blue circles, left; orange squares, right.",
        "conditions":"升温，0–4 h，各系列只沿自身纵轴比较",
        "evidence":"五列中心从左到右的原图 y 坐标依次减小，两条纵轴向上增大。见 A.estimates。",
        "location":"bench.png A x=90,225,360,495,630 px"},
       {"kind":"direct","finding":"B 蓝色为探头","ref":"F2","quote":"B: blue probe, not to scale",
        "conditions":"右侧示意","location":"bench.png B (942,250)"},
       {"kind":"comparison","finding":"End 的 3.20 高于 2.40 mV，显著性不确定","ref":"T7",
        "quote":"2.40 ± 0.15*","evidence":"3.20 ± 0.10 对 2.40 ± 0.15*，无检验定义",
        "conditions":"25 °C，03，Dry 对 Wet","location":"T7 R3C4 / R4C4"},
       {"kind":"direct","finding":"每瓶技术重复 3 次","ref":"N8","quote":"technical repeats within each vial",
        "conditions":"每个浴条件","location":"N8 + T7 R3C6 / R4C6"}],
      "uncertainties":["Q 单位、± 类型、* 与 — 的含义未明确。<0.20 仅表明上界，未给出阈值来源。","图 A 未见误差线。像素区间仅反映读数界限。","F3 无像素。"],
      "changes":["对照图注、分组表和原图。保留原单位。标记中心按像素估读。"]}
    dump(work/"notes.json",notes)
    result=assemble(work,notes)
    (base/"output").mkdir(exist_ok=True)
    dump(base/"output"/"result.json",result)
    print("Synthetic example / 合成示例",answer)
    print("2 h ranges:",a["range"],b["range"])
    print("Owner-labelled point: 10.0 mV. Result:",base/"output"/"result.json")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--input-only",action="store_true")
    args=p.parse_args()
    if args.input_only:
        create(args.folder)
    else:
        run(args.folder)
