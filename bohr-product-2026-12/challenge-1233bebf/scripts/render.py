"""Draw the same measured geometry to PNG and a reviewable SVG."""
import unicodedata
from html import escape
from math import ceil
from pathlib import Path

from geometry import NoSpace, plan

INK = "#173950"
EDGE = "#284f63"
ACCENT = "#903f23"


def font_for(text, requested):
    from PIL import ImageFont
    candidates = [requested] if requested else [
        "msyh.ttc", "NotoSansSC-VF.ttf", "simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc", "DejaVuSans.ttf", "arial.ttf"]
    chars = set(text) - {"\n", " "}
    for path in candidates:
        try:
            f = ImageFont.truetype(path, 26)
        except OSError:
            continue
        missing = bytes(f.getmask("\U0010ffff"))
        if all(bytes(f.getmask(c)) != missing and f.getmask(c).getbbox() for c in chars):
            return f
    raise ValueError("no font covering labels; specify --font or review text manually")


def lines_for(text, font, limit):
    """Keep every character and measure ink including negative bearings."""
    lines = []
    for line in text.split("\n"):
        chunk = ""
        for c in line:
            if chunk and not unicodedata.combining(c) and font.getlength(chunk+c) > limit:
                lines.append(chunk)
                chunk = ""
            chunk += c
        lines.append(chunk)
    return lines


def extent(lines, font):
    if not lines:
        return 0, 0
    widths = []
    for s in lines:
        x, _, right, _ = font.getbbox(s)
        widths.append(max(right-x, ceil(font.getlength(s))))
    return max(widths), len(lines)*sum(font.getmetrics())


def markers(path, kind):
    marks = []
    tips = []
    if kind == "both":
        tips.append((path[0], path[1]))
    if kind != "none":
        tips.append((path[-1], path[-2]))
    for (x, y), (u, v) in tips:
        dx, dy = (u > x)-(u < x), (v > y)-(v < y)
        if kind in ("inhibit", "reverse_inhibit"):
            # Outer face touches the border. All of the bar stays outside.
            marks.append(("bar", [(x+2*dx+t*dy, y+2*dy-t*dx) for t in (-10, 10)]))
        else:
            marks.append(("arrow", [(x, y)] + [(x+16*dx+t*dy, y+16*dy-t*dx) for t in (-8, 8)]))
    return marks


def render_diagram(nodes, edges, out_dir, layout, font_path=None):
    from PIL import Image, ImageDraw, ImageFont
    ids = [n["id"] for n in nodes]
    font = font_for("".join(row["label"] for row in nodes+edges), font_path)
    small = ImageFont.truetype(font.path, 21)
    node_text = [lines_for(n["label"], font, 320) for n in nodes]
    edge_text = [lines_for(e["label"], small, 235) if e["label"] else [] for e in edges]
    vertical = layout == "vertical"
    for extra in (0, 3, 7):
        try:
            boxes, paths, labels, crossings = plan(
                ids, edges, [extent(t, font) for t in node_text],
                [extent(t, small) for t in edge_text], vertical, extra)
            break
        except NoSpace:
            if extra == 7:
                raise
    areas = list(boxes.values()) + [b for b in labels if b]
    areas += [(x-12, y-12, x+12, y+12) for path in paths for x, y in path]
    left, top = min(b[0] for b in areas), min(b[1] for b in areas)
    w, h = max(b[2] for b in areas)-left, max(b[3] for b in areas)-top
    w0, h0 = w+max(64, ceil(.09*w)), h+max(64, ceil(.09*h))
    if vertical:
        h0 = max(h0, ceil(w0*1.12))
    else:
        w0 = max(w0, ceil(h0*1.12))
    if w0*h0 > 40000000:
        raise ValueError("large review canvas; revise grouping or use image editor")
    ox, oy = (w0-w)//2-left, (h0-h)//2-top
    image = Image.new("RGB", (w0, h0), "white")
    draw = ImageDraw.Draw(image)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w0}" height="{h0}" viewBox="0 0 {w0} {h0}">',
           '<rect width="100%" height="100%" fill="white"/>']

    def shift(box):
        x, y, u, v = box
        return x+ox, y+oy, u+ox, v+oy

    def draw_text(box, lines, face, color, label):
        x, y, u, v = box
        step = sum(face.getmetrics())
        base = (y+v-len(lines)*step)//2+face.getmetrics()[0]
        family = escape(face.getname()[0])
        accessible = escape(label).replace("\n", "&#10;")
        svg.append(f'<g aria-label="{accessible}" font-family="{family}, sans-serif" '
                   f'font-size="{face.size}" fill="{color}" xml:space="preserve">')
        for line in lines:
            l, t, r, b = face.getbbox(line, anchor="ls")
            start = (x+u-r-l)//2
            if start+l < x or start+r > u or base+t < y or base+b > v:
                raise NoSpace("ink outside label box")
            draw.text((start, base), line, font=face, anchor="ls", fill=color)
            svg.append(f'<text x="{start}" y="{base}" textLength="{face.getlength(line):.2f}" '
                       f'lengthAdjust="spacingAndGlyphs">{escape(line)}</text>')
            base += step
        svg.append("</g>")

    def points(line):
        return " ".join(f"{x},{y}" for x, y in line)

    for i, (node, lines) in enumerate(zip(nodes, node_text)):
        x, y, u, v = shift(boxes[node["id"]])
        draw.rectangle((x, y, u, v), fill="#f1f7fa", outline=INK, width=3)
        svg.append(f'<rect id="node-{i}" x="{x}" y="{y}" width="{u-x}" height="{v-y}" '
                   f'fill="#f1f7fa" stroke="{INK}" stroke-width="3"/>')
        draw_text((x, y, u, v), lines, font, INK, node["label"])
    for i, (edge, path) in enumerate(zip(edges, paths)):
        line = [(x+ox, y+oy) for x, y in path]
        svg.append(f'<g id="edge-{i}" data-direction="{edge["direction"]}" '
                   f'data-from="{escape(edge["from"])}" data-to="{escape(edge["to"])}">')
        # A white halo breaks the lower shaft at crossings without a junction dot.
        for width, color in ((11, "white"), (4, EDGE)):
            draw.line(line, fill=color, width=width, joint="curve")
            svg.append(f'<polyline points="{points(line)}" fill="none" stroke="{color}" '
                       f'stroke-width="{width}" stroke-linejoin="round"/>')
        for shape, mark in markers(line, edge["direction"]):
            if shape == "bar":
                draw.line(mark, fill=EDGE, width=5)
                svg.append(f'<polyline class="bar" points="{points(mark)}" stroke="{EDGE}" stroke-width="5"/>')
            else:
                draw.polygon(mark, fill=EDGE)
                svg.append(f'<polygon class="arrow" points="{points(mark)}" fill="{EDGE}"/>')
        if labels[i]:
            draw_text(shift(labels[i]), edge_text[i], small, ACCENT, edge["label"])
        svg.append("</g>")
    svg.append("</svg>")
    png, vector = (Path(out_dir)/("diagram."+ext) for ext in ("png", "svg"))
    image.save(png)
    vector.write_text("\n".join(svg), encoding="utf-8")
    return {"svg": str(vector), "png": str(png), "nodes": len(nodes), "edges": len(edges),
            "layout": layout, "width": w0, "height": h0, "font": font.getname()[0],
            "crossings": [[x+ox, y+oy] for x, y in crossings]}
