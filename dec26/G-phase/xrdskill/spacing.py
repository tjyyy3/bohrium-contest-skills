"""Measure glyphs with the export engine and check nearby data segments."""
from functools import lru_cache
from math import ceil, hypot
from xml.sax.saxutils import escape, quoteattr
import re
from PIL import Image, ImageChops
try:
    import pymupdf as mu
except ImportError:
    import fitz as mu

from .svg import font_shorthand, prop, read_label, size


@lru_cache(maxsize=384)
def ink(word, font, weight, anchor):
    """Rasterized text extents, relative to its baseline anchor, in points."""
    margin = max(35, (len(word)+2)*font)
    svg = (f'<svg width="{2*margin}pt" height="36pt" viewBox="0 0 {2*margin} 36">'
           f'<text x="{margin}" y="18" font-size="{font}" font-family="Arial" '
           f'font-weight="{weight}" text-anchor="{anchor}">{escape(word)}</text></svg>')
    with mu.open(stream=svg.encode(), filetype="svg") as doc:
        pix = doc[0].get_pixmap(matrix=mu.Matrix(8, 8), alpha=True)
        bbox = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples).getbbox()
    if not bbox:
        return (0, 0, 0, 0)
    l, t, r, b = bbox
    return l/8-margin, t/8-18, r/8-margin, b/8-18


def bounds(page, node, x, y):
    a, b, c, d = page.frame(node)[:4]
    factor = hypot(c, d)
    font = round((size(node) or 7)*factor, 4)
    word, _ = read_label(node)
    anchor = prop(node, "text-anchor", "start")
    if anchor not in ("start", "middle", "end"):
        anchor = "start"
    weight = "bold" if prop(node, "font-weight") in ("bold", "700") else "normal"
    l, t, r, z = ink(word, font, weight, anchor)
    corners = [(x+(a*u+c*v)/factor, y+(b*u+d*v)/factor) for u in (l,r) for v in (t,z)]
    xs, ys = zip(*corners)
    return min(xs), min(ys), max(xs), max(ys)


@lru_cache(maxsize=48)
def rendered_size(unit, parent, inline, css):
    """MuPDF can interpret font-size percentages differently in style and attributes."""
    declaration = f'style="font-size:{unit}"' if inline else f'font-size="{unit}"'
    if css:
        declaration = "style=" + quoteattr(css)
    container = f'font-size="{parent}"' if parent else ''
    svg = (f'<svg width="240pt" height="240pt"><g {container}>'
           f'<text x="10" y="160" {declaration}>X</text></g></svg>')
    with mu.open(stream=svg.encode(), filetype="svg") as doc:
        sizes = [s["size"] for b in doc[0].get_text("dict")["blocks"]
                 for line in b.get("lines",[]) for s in line["spans"]]
    return sizes[0] if sizes else 0


def font_mismatch(node, scale):
    unit = prop(node, "font-size", "")
    if not unit:
        return False
    while not prop(node, "font-size", inherit=False):
        node = node.getparent()
    style = node.get("style","")
    declarations = re.findall(r"(?:^|;)\s*(font(?:-size)?\s*:[^;]*)", style)
    css = "; ".join(declarations) if font_shorthand(style) or len(declarations) > 1 else ""
    if not css and not re.fullmatch(r"\d*\.?\d+(?:%|em)", unit):
        return False
    measured = rendered_size(unit, size(node.getparent()), bool(declarations), css)*scale
    return not 5.9999 <= measured <= 8.0001


def painted_contact(page, node, box, position, segments):
    """Use local alpha masks for close calls. Empty space inside a glyph is not ink."""
    l,t,r,b = box
    width,height = ceil(r-l+3),ceil(b-t+3)
    x,y = position
    a,c,d,e = page.frame(node)[:4]
    family = quoteattr(prop(node,"font-family","Arial"))
    anchor = quoteattr(prop(node,"text-anchor","start"))
    weight = quoteattr(prop(node,"font-weight","normal"))
    word = escape(read_label(node)[0])
    glyph = (f'<text x="0" y="0" font-family={family} font-weight={weight} '
             f'text-anchor={anchor} font-size="{size(node) or 7}" '
             f'transform="matrix({a} {c} {d} {e} {x-l+1} {y-t+1})">{word}</text>')
    strokes = "".join(f'<path stroke="black" stroke-width="{sw}" fill="none" '
                      f'd="M {u-l+1} {v-t+1} L {i-l+1} {j-t+1}"/>'
                      for u,v,i,j,sw in segments)

    def mask(children):
        raw = (f'<svg width="{width}pt" height="{height}pt" '
               f'viewBox="0 0 {width} {height}">{children}</svg>')
        with mu.open(stream=raw.encode(), filetype="svg") as doc:
            pix = doc[0].get_pixmap(matrix=mu.Matrix(6,6),alpha=True,colorspace=mu.csGRAY)
            alpha = Image.frombytes("LA", (pix.width,pix.height), pix.samples).getchannel("A")
        return alpha.point(lambda n: 255 if n>100 else 0)
    return ImageChops.multiply(mask(glyph),mask(strokes)).getbbox() is not None


def separate(page, positions, texts, paths, move, changed):
    boxes = {g: bounds(page, texts[g], *p) for g,p in positions.items()}
    # A small x index keeps searches local on finely sampled traces.
    bands = {}
    for lines in paths.values():
        for line in lines:
            raw_width = prop(line.node, "stroke-width", "1")
            match = re.fullmatch(r"(\d*\.?\d+)(?:px|pt)?", raw_width)
            width = float(match[1])*page.font_scale(line.node) if match else 1
            for (x,y), (u,v) in zip(line.points, line.points[1:]):
                if x > u:
                    x,y,u,v = u,v,x,y
                for idx in range(int(max(0, x-width/2)//8), int(min(page.width, u+width/2)//8)+1):
                    bands.setdefault(idx, []).append((x,y,u,v,width))

    def blocked(gid, box):
        l,t,r,b = box
        if l < -.06 or t < -.06 or r > page.width+.06 or b > page.height+.06:
            return "文字超出画布"
        for other, (x,y,u,v) in boxes.items():
            if other != gid and x < r-.28 and y < b-.28 and u > l+.28 and v > t+.28:
                return f"文字与 {other} 重叠"
        possible = set()
        for idx in range(int(l//8), int(r//8)+1):
            for x,y,u,v,width in bands.get(idx, ()):
                rad = width/2
                if x > r+rad or u < l-rad or min(y,v) > b+rad or max(y,v) < t-rad:
                    continue
                possible.add((x,y,u,v,width))
        if possible:
            x,y = positions[gid]
            px,py = x+l-boxes[gid][0], y+t-boxes[gid][1]
            if painted_contact(page,texts[gid],box,(px,py),possible):
                return "文字压线"
        return None

    def priority(g):
        l,t,r,b = boxes[g]
        outside = l < 0 or t < 0 or r > page.width or b > page.height
        rank = 2
        if g.startswith("card-"):
            rank = 0
        elif g.startswith("panel-"):
            peer = "panel-b" if g == "panel-a" else "panel-a"
            if peer in positions and abs(positions[g][0]-positions[peer][0]) > 4:
                rank = 0 if abs(positions[g][0]) > abs(positions[peer][0]) else 3
        elif g.startswith(("name-", "legend-")):
            rank = 1
        return not outside, rank, texts[g] not in changed

    for gid in sorted(boxes, key=priority):
        l,t,r,b = boxes[gid]
        problem = blocked(gid, boxes[gid])
        if not problem:
            continue
        x, y = positions[gid]
        dx = max(.4-l, min(0, page.width-r-.4)) if l<0 or r>page.width else 0
        dy = max(.4-t, min(0, page.height-b-.4)) if t<0 or b>page.height else 0
        if gid.startswith("panel-"):
            peer = "panel-b" if gid == "panel-a" else "panel-a"
            if peer in positions and abs(x-positions[peer][0]) > 4:
                dx = positions[peer][0] - x
        if x + dx < 0:
            dx = .5-x
        if gid.startswith(("plabel-", "xtick-")) and dx:
            page.notes.append(f"{gid}: text too wide at fixed x")
            continue
        for delta in [0]+[sign*step for step in range(1, 41) for sign in (-1, 1)]:
            shift = dy + delta*.5
            if gid.startswith(("plabel-", "name-")) and shift > 0:
                continue
            candidate = l+dx, t+shift, r+dx, b+shift
            if not blocked(gid, candidate):
                move(gid, x+dx, y+shift, problem)
                boxes[gid] = candidate
                break
        else:
            page.notes.append(f"{gid}: no local clearance ({problem})")
