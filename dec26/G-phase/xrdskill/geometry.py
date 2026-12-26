"""All diagnosis is in page points. Convert back only when moving text."""
import math
from bisect import bisect_left
import re
from dataclasses import dataclass
from functools import lru_cache

from lxml import etree as ET

NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
IDENTITY = 1, 0, 0, 1, 0, 0


def numbers(value):
    return list(map(float, re.findall(NUMBER, value)))


def scalar(value):
    if value is None:
        return 0.
    match = re.fullmatch(r"\s*(" + NUMBER + r")(?:px|pt)?\s*", value)
    if not match:
        raise ValueError("Expected a single coordinate in user units")
    return float(match[1])


def mul(m, n):
    a, b, c, d, x, y = m
    e, f, g, h, u, v = n
    return a*e+c*f, b*e+d*f, a*g+c*h, b*g+d*h, a*u+c*v+x, b*u+d*v+y


def apply(m, u, v):
    a, b, c, d, x, y = m
    return a*u+c*v+x, b*u+d*v+y


def inverse_delta(m, u, v):
    a, b, c, d = m[:4]
    det = a*d-b*c
    if abs(det) < 1e-12:
        raise ValueError("Singular text transform")
    return (d*u-c*v)/det, (a*v-b*u)/det


def translate(x, y):
    return 1, 0, 0, 1, x, y


@lru_cache(maxsize=512)
def transform(s):
    m = IDENTITY
    parts = re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", s)
    if re.sub(r"[A-Za-z]+\s*\([^)]*\)", "", s).strip(", "):
        raise ValueError("Unknown SVG transform")
    for op, params in parts:
        args = numbers(params)
        if op == "matrix" and len(args) == 6:
            t = tuple(args)
        elif op == "translate" and len(args) in (1, 2):
            t = translate(args[0], args[1] if len(args) == 2 else 0)
        elif op == "scale" and len(args) in (1, 2):
            t = args[0], 0, 0, args[-1], 0, 0
        elif op == "rotate" and len(args) in (1, 3):
            angle = math.radians(args[0])
            c, s = math.cos(angle), math.sin(angle)
            t = c, s, -s, c, 0, 0
            if len(args) == 3:
                x, y = args[1:]
                t = mul(mul(translate(x, y), t), translate(-x, -y))
        elif op in ("skewX", "skewY") and len(args) == 1:
            v = math.tan(math.radians(args[0]))
            t = (1, 0, v, 1, 0, 0) if op == "skewX" else (1, v, 0, 1, 0, 0)
        else:
            raise ValueError(f"Invalid SVG transform {op}")
        m = mul(m, t)
    return m


@dataclass
class Stroke:
    node: object
    vertices: list
    points: list


def path_parts(d, matrix):
    """Separate subpaths. Keep exact data knots apart from interpolated ink."""
    tokens = re.findall(NUMBER + r"|[a-zA-Z]", d)
    i = 0
    cmd = prev = ""
    p = last = 0j
    start = 0j
    verts, points = [], []

    def page(z):
        return apply(matrix, z.real, z.imag)

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        op = cmd.upper()
        n = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "Z": 0}.get(op)
        if n is None or i + n > len(tokens):
            raise ValueError("Unsupported or truncated path")
        v = list(map(float, tokens[i:i+n]))
        i += n
        base = p if cmd.islower() else 0j
        if op == "H":
            q = complex(base.real + v[0], p.imag)
        elif op == "V":
            q = complex(p.real, base.imag + v[0])
        elif op == "Z":
            q = start
            cmd = ""
        else:
            q = base + complex(*v[-2:])
        if op == "M":
            if verts:
                yield verts, points
            verts, points = [], []
            start = q
            cmd = "l" if cmd == "m" else "L"
        if op in ("C", "S", "Q", "T"):
            cubic = op in ("C", "S")
            if op in ("C", "Q"):
                c1 = base + complex(*v[:2])
            else:
                c1 = 2*p-last if prev in (("C", "S") if cubic else ("Q", "T")) else p
            c2 = base + complex(*v[-4:-2]) if cubic else c1
            last = c2
            if c1 != p or c2 != q:
                for j in range(1, 13):
                    t = j / 13
                    a = 1 - t
                    z = (a**3*p + 3*t*a*a*c1 + 3*a*t*t*c2 + t**3*q if cubic
                         else a*a*p + 2*a*t*c1 + t*t*q)
                    points.append(page(z))
        p, prev = q, op
        verts.append(page(p))
        points.append(verts[-1])
    if verts:
        yield verts, points


def polylines(e, m):
    tag = ET.QName(e).localname
    if tag == "path":
        yield from path_parts(e.get("d", ""), m)
        return
    if tag == "line":
        pts = [apply(m, scalar(e.get("x"+i)), scalar(e.get("y"+i))) for i in "12"]
    elif tag in ("polyline", "polygon"):
        a = numbers(e.get("points", ""))
        pts = [apply(m, x, y) for x, y in zip(a[::2], a[1::2])]
        if tag == "polygon" and pts:
            pts.append(pts[0])
    else:
        return
    if pts:
        yield pts, pts


class Page:
    def __init__(self, root, ids, width_cm):
        view = numbers(root.get("viewBox", ""))
        if len(view) != 4:
            view = [0, 0, numbers(root.get("width", ""))[0], numbers(root.get("height", ""))[0]]
        x, y, width, height = view
        if width <= 0 or height <= 0:
            raise ValueError("Invalid canvas")
        self.width = width_cm * 72 / 2.54
        unit = self.width / width
        # Matplotlib rounds viewBox dimensions to six decimals.
        if abs(unit - 1) < 1e-6:
            unit = 1.
        self.height = height * unit
        self.frames = {None: (unit, 0, 0, unit, -x*unit, -y*unit)}
        self.ids = ids
        self.notes = []

    def frame(self, node):
        if node not in self.frames:
            self.frames[node] = mul(self.frame(node.getparent()), transform(node.get("transform", "")))
        return self.frames[node]

    def font_scale(self, node):
        m = self.frame(node)
        return math.hypot(m[2], m[3])

    def position(self, node):
        x, y = (scalar(node.get(k)) + scalar(node.get("d" + k)) for k in "xy")
        return apply(self.frame(node), x, y)

    def strokes(self, group):
        def walk(node, parent, seen):
            if not isinstance(node.tag, str):
                return
            tag = ET.QName(node).localname
            if tag in ("defs", "clipPath", "metadata"):
                return
            m = mul(parent, transform(node.get("transform", "")))
            if tag == "use":
                link = node.get("href", node.get("{http://www.w3.org/1999/xlink}href", ""))
                if link.startswith("#") and link[1:] in self.ids and link not in seen:
                    m = mul(m, translate(scalar(node.get("x")), scalar(node.get("y"))))
                    yield from walk(self.ids[link[1:]], m, seen | {link})
                return
            if tag in ("g", "svg", "symbol"):
                for child in node:
                    yield from walk(child, m, seen)
            else:
                for verts, pts in polylines(node, m):
                    yield Stroke(node, verts, pts)
        try:
            return list(walk(group, self.frame(group.getparent()), set()))
        except ValueError as exc:
            self.notes.append(f"{group.get('id')}: {exc}")
            return []


def axis_scale(panel, data, paths, page):
    """Trust an affine fit only when every x coordinate agrees, else try a clip."""
    lo, hi = data["panels"][panel]["x_range"]
    clips, reduced = [], []
    for i, sample in enumerate(data["samples"], 1):
        lines = paths.get(f"curve-{panel}{i}", [])
        if not lines:
            continue
        xy = [p for line in lines for p in line.vertices]
        theta = sample["two_theta"]
        for ts in ([t for t in theta if lo <= t <= hi], theta):
            if len(ts) != len(xy) or len(ts) < 2 or ts[-1] <= ts[0]:
                continue
            slope = (xy[-1][0] - xy[0][0]) / (ts[-1] - ts[0])
            offset = xy[0][0] - ts[0]*slope
            if slope > 0 and all(abs(x - (t*slope+offset)) < .012 for (x, _), t in zip(xy, ts)):
                return slope, offset
        # A decimated polyline can still identify the endpoints. Require both the
        # retained x coordinates and their intensities to match the source samples.
        subset = [(t, y) for t, y in zip(theta, sample["intensity"]) if lo <= t <= hi]
        if 5 <= len(xy) < len(subset) and subset[-1][0] > subset[0][0]:
            ts = [t for t, _ in subset]
            slope = (xy[-1][0] - xy[0][0]) / (ts[-1] - ts[0])
            offset = xy[0][0] - ts[0]*slope
            matched = []
            if slope > 0:
                for x, y in xy:
                    t = (x-offset)/slope
                    j = bisect_left(ts, t)
                    k = min((max(0,j-1), min(j,len(ts)-1)), key=lambda n: abs(t-ts[n]))
                    if abs((ts[k]-t)*slope) > .012:
                        break
                    matched.append((subset[k][1], y))
            if len(matched) == len(xy):
                low, high = min(matched), max(matched)
                if high[0] > low[0] and high[1] < low[1]:
                    ratio = (high[1]-low[1])/(high[0]-low[0])
                    if all(abs(y-low[1]-(val-low[0])*ratio) < .05 for val,y in matched):
                        reduced.append((slope, offset))
        node = lines[0].node
        while node is not None and node.get("clip-path") is None:
            node = node.getparent()
        if node is not None:
            clip = re.fullmatch(r"url\(\s*#([^) ]+)\s*\)", node.get("clip-path"))
            if clip and clip[1] in page.ids:
                c = page.ids[clip[1]]
                rect = next(c.iter("{*}rect"), None)
                if rect is not None and c.get("clipPathUnits") != "objectBoundingBox":
                    m = mul(mul(page.frame(node), transform(c.get("transform", ""))),
                            transform(rect.get("transform", "")))
                    x = scalar(rect.get("x"))
                    a = apply(m, x, 0)[0]
                    b = apply(m, x+scalar(rect.get("width")), 0)[0]
                    slope = (b-a)/(hi-lo)
                    if slope > 0 and abs(m[1])+abs(m[2]) < .00001:
                        clips.append((slope, a-lo*slope))
    clips = clips or reduced
    if clips and all(abs(s - clips[0][0]) < .01 and abs(b-clips[0][1]) < .01 for s,b in clips):
        return clips[0]
    page.notes.append(f"panel {panel}: no reliable angle calibration")
    return None
