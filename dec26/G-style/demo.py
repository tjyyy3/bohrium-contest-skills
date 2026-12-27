"""Run the bundled synthetic example and its counterexamples in a fresh folder."""
import argparse
from copy import deepcopy
from html import escape
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from artwork import SVG, by_id, require, xml
from delivery import load, encoded
from series import run, rules

HERE = Path(__file__).resolve().parent / "example"


def compare_tiles(out):
    """Compare placed artwork at native preview size on the sample's white background."""
    from PIL import Image, ImageChops, ImageStat
    first, rows = {}, []
    for folder in ("pair","extend"):
        for svg in sorted((out/folder/"figures").glob("*.svg")):
            root = ET.parse(svg).getroot()
            with Image.open(svg.with_suffix(".png")) as im:
                scale_x = im.width/float(root.get("width"))
                scale_y = im.height/float(root.get("height"))
                rgba = im.convert("RGBA")
                paper = Image.new("RGB",im.size,"white")
                paper.paste(rgba,mask=rgba.getchannel("A"))
                for el in root.iter():
                    key = el.get("data-asset")
                    if key is None:
                        continue
                    x,y,w,h = map(float,el.get("data-box").split())
                    rect = (round(x*scale_x),round(y*scale_y),round((x+w)*scale_x),round((y+h)*scale_y))
                    tile = paper.crop(rect)
                    ink = ImageChops.difference(tile,Image.new("RGB",tile.size,"white")).getbbox()
                    require(ink, f"blank sample icon {key}")
                    anchor = first.setdefault(key,tile)
                    require(tile.size==anchor.size,"unexpected icon size change")
                    diff = ImageChops.difference(tile,anchor)
                    mae = sum(ImageStat.Stat(diff).mean)/3
                    rows.append({"figure":svg.stem,"asset":key,"pixel_box":rect,"ink":ink,"mae":mae})
    require(rows,"no visible sample assets")
    return rows


def gallery(out, notes, tiles):
    cards = []
    for title, path in [
        ("A · 新图按三个阶段排版","pair/figures/path"),
        ("B · 局部替换前","original"),
        ("B · 复用同一图标，保留箭头和尺寸","pair/figures/reference"),
        ("C · 从右向左检查，复用已确认配置","extend/figures/calibration")]:
        png = path+".png"
        links = '<a href="'+path+'.svg">编辑 SVG</a>'
        if (out/png).is_file():
            links += '　<a href="'+png+'">核对 PNG</a>'
        cards.append('<section><h2>'+title+'</h2><img alt="'+title+'" src="'+path+'.svg"><p>'+links+'</p></section>')
    page = """<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>系列图复用实验</title><style>
body{font:16px/1.6 system-ui,sans-serif;max-width:880px;margin:auto;background:#f4f7f8;color:#16324c;padding:24px}
main{display:grid;grid-template-columns:1fr 1fr;gap:16px}
section{background:white;border:1px solid #dae2e7;padding:14px}
section:first-child,section:last-child{grid-column:1/-1}
img{display:block;max-width:100%;margin:auto}h2{font-size:17px}a{color:#186965}
li{overflow-wrap:anywhere} @media(max-width:610px){main{display:block}section{margin:10px auto}}
</style><h1>光学元件的跨图复用</h1>
<p>合成示意。A 是测量顺序，B 是参考支路，C 是逆向检查顺序。箭头表示步骤，尺寸与参数仅供演示。</p>
<p><a href="pair/mapping.json">素材与出现位置</a>　<a href="pair/style.json">样式</a>　<a href="extend/optics.json">增补后的合并配置</a></p>
<main>"""+"".join(cards)+"</main><h2>本次实际拦截的错误</h2><ol>"
    page += "".join("<li>"+escape(n)+"</li>" for n in notes)+"</ol>"
    if tiles:
        worst = max(t["mae"] for t in tiles)
        page += (f'<h2>重复素材对照</h2><p>按原尺寸裁取 {len(tiles)} 个图标框，'
                 f'与各自首次出现的图标比较。RGB 通道平均绝对差的最大值为 {worst:.4g}（0–255）。'
                 '抗锯齿和像素取整可能影响结果。<a href="tiles.json">查看每处位置与数值</a></p>')
    page += "</html>"
    (out/"index.html").write_text(page,encoding="utf8")


def demo(out, svg_only, backend):
    require(not out.exists() or not any(out.iterdir()),"choose an empty demo directory")
    out.mkdir(parents=True,exist_ok=True)
    scratch = out/"trials"
    scratch.mkdir()
    prior = out/"pair/mapping.json"
    def exercise(plan, target, action="build", reuse=None, case=None):
        args = SimpleNamespace(plan=plan, action=action, case=case, reuse=reuse, out=target,
                               report=None, font=[], backend=backend)
        run(args)

    source = load(HERE/"pair.json")
    for path in HERE.glob("*.svg"):
        (scratch/path.name).write_bytes(path.read_bytes())
    extra = load(HERE/"extend.json")
    if svg_only:
        for obj in (source,extra):
            obj["formats"] = ["svg"]
        extra["result"].pop("previews")
        extra["output_contract"]["fields"].pop("previews")
    for folder, obj, reuse in [("pair",source,None),("extend",extra,prior)]:
        file = scratch/(folder+".json")
        file.write_bytes(encoded(obj))
        for action in ("build","check"):
            exercise(file,out/folder,action,reuse)
    a,b = load(prior),load(out/"extend/optics.json")
    for key in ("style_sha256","assets","mapping"):
        require(a[key]==b[key],"reuse drift "+key)
    original = ET.parse(HERE/"original.svg").getroot()
    new = ET.parse(out/"pair/figures/reference.svg").getroot()
    for key in source["figures"][1]["protect"]:
        require(xml(by_id(original,key))==xml(by_id(new,key)),"modified source geometry")
    require([t.text for t in original.iter(SVG+"text")]==[t.text for t in new.iter(SVG+"text")],"lost source text")
    require(not list(new.iter(SVG+"image")),"unexpected raster")
    shapes = [n.get("d") for n in new.iter(SVG+"path")]
    by_id(new,"distance").text = "local edit"
    reopened = ET.fromstring(xml(new))
    require(by_id(reopened,"distance").text=="local edit" and shapes==[n.get("d") for n in reopened.iter(SVG+"path")],
            "text not separately editable")
    (out/"original.svg").write_bytes((HERE/"original.svg").read_bytes())

    face = rules(source,{},[])[1]
    missing = ""
    for candidate in "₂⁻汉𝄞𠀋🙂ꯐ𓂀":
        try:
            face.lookup(candidate)
        except ValueError as exc:
            if "missing glyph" in str(exc):
                missing = candidate
                break
    notes = []
    unit = "/figures/0/nodes/1/detail"
    def reject(title, reason, change, lock=None):
        plan = deepcopy(source)
        plan["formats"] = ["svg"]
        first,second = plan["figures"]
        change(first,second,plan)
        p = scratch/("fault-"+str(len(notes)+1)+".json")
        p.write_bytes(encoded(plan))
        try:
            exercise(p,scratch/("test-"+str(len(notes)+1)),reuse=lock,case=HERE/"pair.json")
        except ValueError as exc:
            if reason not in str(exc):
                raise
            notes.append(title+" · "+str(exc))
        else:
            raise ValueError("counterexample was accepted: "+title)

    reject("数量错误","node count",lambda a,b,p:a.update(count=4))
    reject("改错单位","source mismatch",lambda a,b,p:(
        p.update(lock_fields={unit:unit}),a["nodes"][1].update(detail="530 ± 10 mm")))
    reject("遮住文字","collision",lambda a,b,p:b["nodes"][0].update(box=[145,85,110,110]))
    reject("超出画布","clipped",lambda a,b,p:b["nodes"][1].update(box=[26,321,110,110]))
    reject("误改尺寸线","protected element",lambda a,b,p:b["paint"].update(dimension={"stroke":"#221100"}))
    reject("已确认的角色被换图","locked role",lambda a,b,p:p["mapping"].update(selection="lamp"),prior)
    reject("结果漏项","missing contract field",lambda a,b,p:p["result"].pop("style"))
    if missing:
        reject("缺字","missing glyph",lambda a,b,p:a["nodes"][0].update(label=missing))
    else:
        print("No missing glyph in test set. Skipped this control.")
    tiles = [] if svg_only else compare_tiles(out)
    if tiles:
        (out/"tiles.json").write_bytes(encoded(tiles))
    gallery(out,notes,tiles)
    (out/"controls.json").write_bytes(encoded(notes))
    print("Verified reuse and text edit.",len(notes),"counterexamples rejected. Open index.html")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--svg-only",action="store_true")
    parser.add_argument("--backend",default="auto",choices=("auto","fitz","rsvg","cairo","native"))
    args = parser.parse_args()
    demo(args.directory.resolve(),args.svg_only,args.backend)
