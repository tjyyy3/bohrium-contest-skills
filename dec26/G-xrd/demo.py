"""Generate a fictional, editable XRD manuscript. No downloaded data needed."""
from copy import deepcopy
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from lxml import etree as ET
try:
    import pymupdf as mu
except ImportError:
    import fitz as mu

SVG = "http://www.w3.org/2000/svg"
COLORS = ["#006989", "#b34117", "#5654aa", "#267029", "#8a296d"]
NAMES = ["Rutile", "Oxide-A", "Annealed 7", "Thin film", "Lot-27"]


def fmt(x):
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


def manuscript(count=2, double=False, namespace=True, nested=False, mode="line",
               cards=True, variant=0):
    """Construct a clean manuscript independently of the repair modules."""
    cm = 17.1 if double else 8.3
    width = 72 * cm / 2.54
    left, right = 23, width - 12
    a_bottom = 18 + count * 39 + (26 if cards else 0)
    b_top = a_bottom + 40
    b_bottom = b_top + max(85, 36 * count + 15)
    height = b_bottom + 29
    shift = variant * .5
    limits = {"a": [15 + shift, 75 + shift], "b": [31 + shift, 35 + shift]}
    data = dict(column="double" if double else "single", width_cm=cm,
                panels={k: {"x_range": v} for k, v in limits.items()}, samples=[])
    root = ET.Element("svg", nsmap={None: SVG} if namespace else None,
                      width=fmt(width) + "pt", height=fmt(height) + "pt",
                      viewBox=f"0 0 {fmt(width)} {height}")
    ET.SubElement(root, "rect", width=fmt(width), height=str(height), fill="#fff")
    base = ET.SubElement(root, "g", style="font-family: Arial; font-size: 7px; fill: #182936")
    # Coordinates below are in page units, with a nontrivial local frame for nested tests.
    if nested:
        base.set("transform", "translate(4,6) scale(0.5)")
        base = ET.SubElement(base, "g", transform="matrix(1 0 0 1 6 -4)", **{"font-size": "14px"})
    k = 2 if nested else 1

    def xy(x, y):
        return ((x - 7) * 2, (y - 4) * 2) if nested else (x, y)

    def group(gid, parent=None):
        g = ET.SubElement(base if parent is None else parent, "g", id=gid)
        return ET.SubElement(g, "g") if nested else g

    def label(gid, word, x, y, anchor="middle", color=None, angle=None, parent=None):
        u, v = map(fmt, xy(x, y))
        g = group(gid, parent)
        e = ET.SubElement(g, "text", x=u, y=v, **{"text-anchor": anchor})
        if color:
            e.set("fill", color)
        if angle:
            e.set("transform", f"rotate({angle} {u} {v})")
        e.text = word

    def line(g, pts, color, kind):
        pts = [xy(x, y) for x, y in pts]
        attr = {"stroke": color, "fill": "none", "stroke-width": fmt(.85 * k)}
        if kind == "poly":
            ET.SubElement(g, "polyline", points=" ".join(f"{fmt(x)},{fmt(y)}" for x, y in pts), **attr)
        elif kind == "segment":
            (x, y), (u, v) = pts
            ET.SubElement(g, "line", x1=fmt(x), y1=fmt(y), x2=fmt(u), y2=fmt(v), **attr)
        else:
            x0, y0 = pts[0]
            tokens = ["M" + fmt(x0), fmt(y0)]
            for x, y in pts[1:]:
                if kind == "rel":
                    if x == x0:
                        tokens.append("v" + fmt(y - y0))
                    elif y == y0:
                        tokens.append("h" + fmt(x - x0))
                    else:
                        tokens.extend(["l" + fmt(x - x0), fmt(y - y0)])
                elif kind == "cubic":
                    tokens.extend(["C" + fmt(x0), fmt(y0), fmt(x), fmt(y), fmt(x), fmt(y)])
                else:
                    tokens.extend(["L" + fmt(x), fmt(y)])
                x0, y0 = x, y
            ET.SubElement(g, "path", d=" ".join(tokens), **attr)

    def world(p, t):
        lo, hi = limits[p]
        return left + (right - left) * (t - lo) / (hi - lo)

    for p, y0, y1 in (("a", 18, a_bottom), ("b", b_top, b_bottom)):
        label("panel-" + p, "(" + p + ")", 4, y0 - 7, "start")
        line(base, [(left, y0), (left, y1), (right, y1)], "#435468", "line")
        label("ylabel-" + p, "Intensity (a.u.)", 11, (y0 + y1) / 2, angle=-90)
        label("xlabel-" + p, "2θ (°)", (left + right) / 2, y1 + 22)
        ticks = [15, 30, 45, 60, 75] if p == "a" else [31, 32, 33, 34, 35]
        for j, t in enumerate(ticks, 1):
            x = world(p, t + shift)
            g = ET.SubElement(base, "g", id=f"xtick_{p}_{j}")
            line(g, [(x, y1), (x, y1 + 3)], "#435468", "segment")
            label(f"xtick-{p}{j}", fmt(t + shift), x, y1 + 11, parent=g)

    for i in range(1, count + 1):
        color, name = COLORS[i - 1], NAMES[i - 1]
        center = 32.8 + shift + (i - 1) * .15
        peaks = [round(center, 2), round(56 + shift + i * .2, 2)]
        theta = [round(15 + shift + j / 20, 2) for j in range(1201)]

        def signal(t):
            return round(sum(a * math.exp(-((t - c) / w) ** 2)
                             for a, c, w in [(1, center, .155), (.58, peaks[1], .24),
                                             (.21, 44 + shift, .36), (.13, 63 + shift, .42)]), 6)

        intensities = list(map(signal, theta))
        sample = dict(name=name, two_theta=theta, intensity=intensities, peaks=peaks)
        data["samples"].append(sample)
        ya = 18 + 39 * i - 6
        yb = b_bottom - 5 - (count - i) * 26
        for p, baseline, amplitude in (("a", ya, 21), ("b", yb, 16)):
            lo, hi = limits[p]
            line(group(f"curve-{p}{i}"), [(world(p, t), baseline - amplitude * v)
                                         for t, v in zip(theta, intensities) if lo <= t <= hi], color, mode)
        label(f"name-{i}", name, right - .01 * (right - left), ya - 3, "end", color)
        for j, t in enumerate(peaks, 1):
            label(f"plabel-{i}-{j}", f"{t:.1f}", world("a", t), ya - 21 * signal(t) - 2.3)
        y = b_top + 8 + (i - 1) * 10
        line(group(f"leghandle-{i}"), [(left + 4, y), (left + 16, y)], color,
             "segment" if mode == "poly" else mode)
        label(f"legend-{i}", name, left + 21.6, y + 2.45, "start", "#000000")
        if i == count and cards:
            # Illustrative identifier only. These data do not describe a real reference phase.
            card = dict(name="TiO2 PDF#00-0000", two_theta=peaks + [round(64 + shift, 2)],
                        intensity=[100, 56, 14])
            sample["card"] = card
            label(f"card-{i}", "TiO₂ PDF#00-0000", left + 2, a_bottom - 19, "start", color)
            g = group(f"sticks-{i}")
            for t, v in zip(card["two_theta"], card["intensity"]):
                x = world("a", t)
                line(g, [(x, a_bottom - 3), (x, a_bottom - 3 - .13 * v)], color,
                     "segment" if mode == "poly" else mode)
    return root, data


def save(pack, root, data, dpi=300):
    pack.mkdir(parents=True, exist_ok=True)
    svg = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    (pack / "figure.svg").write_bytes(svg)
    (pack / "data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with mu.open(stream=svg.replace(b"<svg ", b'<svg stroke-linejoin="round" ', 1), filetype="svg") as doc:
        pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
        pix.set_dpi(dpi, dpi)
        pix.save(str(pack / "figure.png"))


def comparison(dst):
    """Compose the two actual demo SVGs without redrawing the manuscript."""
    canvas = ET.Element("svg", nsmap={None: SVG}, width="1140", height="936",
                        viewBox="0 0 1140 936", role="img")
    ET.SubElement(canvas, "title").text = "XRD 合成图稿修复前后对照"
    ET.SubElement(canvas, "desc").text = "左右两图为演示脚本输入和输出。标出的六处分别为峰位、样品位置、卡片、分图号、图例与刻度。"

    def rect(x, y, w, h, fill, radius=0, stroke="none"):
        ET.SubElement(canvas, "rect", x=str(x), y=str(y), width=str(w), height=str(h),
                      rx=str(radius), fill=fill, stroke=stroke)

    def text(x, y, value, size, fill="#142e3c", weight="400", anchor="start"):
        ET.SubElement(canvas, "text", x=str(x), y=str(y), fill=fill,
                      style=f"font-family:Arial,'Microsoft YaHei','Noto Sans CJK SC',sans-serif;"
                            f"font-size:{size}px;font-weight:{weight};text-anchor:{anchor}").text = value

    rect(0, 0, 1140, 936, "#f0f5f6")
    text(34, 45, "XRD 图稿自查与修复", 29, weight="700")
    text(1105, 43, "合成数据    /    双面板    /    单栏 8.3 cm", 17, "#395563", anchor="end")
    for side, (x, key, title, col) in enumerate([(32, "before", "修复前", "#aa3a1f"),
                                                (584, "after", "修复后", "#006950")]):
        rect(x, 70, 522, 643, "#ffffff", 10, "#d6e1e4")
        text(x+19, 104, title, 21, col, "700")
        text(x+498, 103, ("150" if not side else "600")+" dpi", 18, col, "700", "end")
        rect(x+18, 117, 486, 1, "#d6e1e4")
        base_x, base_y, scale = x+22, 132, 2.03
        group = ET.SubElement(canvas, "g", transform=f"translate({base_x} {base_y}) scale({scale})")
        source = ET.parse(str(dst/key/"figure.svg")).getroot()
        for child in source:
            clone = deepcopy(child)
            for e in clone.iter():
                if e.get("id"):
                    e.set("id", key+"-"+e.get("id"))
            group.append(clone)
        for i,(l,t,w,h) in enumerate([(73,20,19,10), (192,80,33,13), (21,94,78,13),
                                      (2,141,18,18), (25,176,16,8), (116,252,14,10)],1):
            a,b = base_x+l*scale,base_y+t*scale
            rect(fmt(a),fmt(b),fmt(w*scale),fmt(h*scale),"none",3,col)
            cx = a+w*scale+11 if i in (1,4,6) else a-11
            cy = b+6
            ET.SubElement(canvas, "circle", cx=fmt(cx), cy=fmt(cy), r="9", fill=col)
            text(fmt(cx),fmt(cy+4),str(i),12,"#ffffff","700","middle")
    for i,(title, detail) in enumerate([
            ("峰位", "36.8 → 32.8"), ("样品名", "从曲线上移 2.5 pt"),
            ("标准卡片", "TiO₂ PDF#00-0000"), ("分图编号", "11 pt → 8 pt"),
            ("图例线段", "蓝色 → 氧化物样品的橙色"), ("放大图刻度", "38 → 33")]):
        x, y = 38+(i%3)*365, 752+(i//3)*73
        text(x, y, str(i+1)+"   "+title, 17, "#006950", "700")
        text(x, y+27, detail, 19)
    text(38, 908, "数字框仅用于对照。演示中的参考编号为虚构示意，两个面板的实验路径与卡片竖线均保留原坐标。", 15, "#395563")
    (dst/"comparison.svg").write_bytes(ET.tostring(canvas, encoding="utf-8", xml_declaration=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new demonstration directory")
    dst = parser.parse_args().directory.resolve()
    dst.mkdir(parents=True, exist_ok=False)
    root, data = manuscript()
    by_id = {e.get("id"): e[0] for e in root.iter("g") if e.get("id")}
    by_id["plabel-1-1"].text = "36.8"
    by_id["card-2"].text = "TiO2 PDF#00-0900"
    by_id["leghandle-2"].set("stroke", COLORS[0])
    by_id["name-2"].set("y", "90")
    by_id["xtick-b3"].text = "38"
    by_id["panel-b"].set("font-size", "11px")
    save(dst / "before", root, data, 150)
    subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("fix_figure.py")),
                    str(dst / "before"), str(dst / "after")], check=True, timeout=120)
    report = json.loads((dst / "after/issues.json").read_text(encoding="utf-8"))
    for entry in report:
        print(" | ".join(entry[k] for k in ("element", "problem", "fix")))
    expected = {"plabel-1-1", "card-2", "leghandle-2", "name-2", "xtick-b3", "panel-b", "figure.png"}
    if {r["element"] for r in report} != expected or len(report) != len(expected):
        raise RuntimeError("Demonstration check failed")
    comparison(dst)
    print(dst)


if __name__ == "__main__":
    main()
