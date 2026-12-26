"""Measure glyphs with the export engine and check nearby data segments."""
from functools import lru_cache
from math import hypot
from xml.sax.saxutils import escape

from PIL import Image
try:
    import pymupdf as mu
except ImportError:
    import fitz as mu

from .svg import prop, read_label, size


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


def separate(page, positions, texts, paths, move, changed):
    boxes = {g: bounds(page, texts[g], *p) for g,p in positions.items()}
    # A small x index keeps searches local on finely sampled traces.
    bands = {}
    for lines in paths.values():
        for line in lines:
            for (x,y), (u,v) in zip(line.points, line.points[1:]):
                if x > u:
                    x,y,u,v = u,v,x,y
                for idx in range(int(max(0, x)//8), int(min(page.width, u)//8)+1):
                    bands.setdefault(idx, []).append((x,y,u,v))

    def blocked(gid, box):
        l,t,r,b = box
        if l < -.06 or t < -.06 or r > page.width+.06 or b > page.height+.06:
            return "文字超出画布"
        for other, (x,y,u,v) in boxes.items():
            if other != gid and x < r-.28 and y < b-.28 and u > l+.28 and v > t+.28:
                return f"文字与 {other} 重叠"
        for idx in range(int(l//8), int(r//8)+1):
            for x,y,u,v in bands.get(idx, ()):
                if x > r or u < l or min(y,v) > b or max(y,v) < t:
                    continue
                if x == u:
                    return "文字压线"
                slope = (v-y)/(u-x)
                start, end = y+slope*max(0,l-x), v+slope*min(0,r-u)
                if min(start,end) <= b and max(start,end) >= t:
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
