"""Offline synthetic regression checks. No competition files or network required."""
import io
import argparse
import json
import re
from pathlib import Path
import math
import sys
import time

from lxml import etree as ET
from PIL import Image, ImageChops

sys.dont_write_bytecode = True
from demo import manuscript, fmt, COLORS
from fix_figure import repair, png_problems, render
from xrdskill.geometry import Page
from xrdskill.svg import color, size, parse, protected_geometry


def element(root, gid):
    group = root.xpath("//*[@id=$ident]", ident=gid)[0]
    return next(e for e in group.iter() if ET.QName(e).localname in
                ("text", "path", "line", "polyline"))


def invariants(root):
    attrs = ("transform", "x1", "y1", "x2", "y2", "d", "points", "clip-path")
    return (dict(root.attrib), [e.get("id") for e in root.iter() if e.get("id")],
            len(list(root.iter("{*}text"))),
            [(e.tag, tuple(e.get(k) for k in attrs))
             for e in root.iter("{*}line", "{*}path", "{*}polyline", "{*}rect", "{*}g")])


def checked(root, data, expected):
    raw = ET.tostring(root)
    notes = []
    svg, issues = repair(data, raw, notes)
    ids = [item["element"] for item in issues]
    assert all(set(i) == {"element", "problem", "fix"} and all(i.values()) for i in issues)
    assert set(ids) == set(expected) and len(ids) == len(expected), (expected, issues)
    if not expected:
        assert raw == svg
    fixed = ET.fromstring(svg)
    original = ET.fromstring(raw)
    assert invariants(fixed) == invariants(original)
    assert repair(data, svg) == (svg, [])
    assert not notes, notes
    return fixed


def inject(root, data, kind):
    def node(gid):
        return element(root, gid)
    if kind == "clean":
        return []
    if kind == "labels":
        targets = {"panel-b": "(a)", "name-1": "Wrong", "plabel-1-2": "37.0",
                   "xtick-b2": "0.1", "legend-1": "Wrong"}
        if data["samples"][1].get("card"):
            targets["card-2"] = "TiO2 PDF#11-9999"
        for k, value in targets.items():
            node(k).text = value
        return list(targets)
    if kind == "positions":
        keys = {"plabel-1-2": "x", "name-2": "y", "legend-2": "x", "xtick-a2": "y"}
        for gid, attr in keys.items():
            node(gid).set(attr, fmt(float(node(gid).get(attr))+32))
        return list(keys)
    if kind == "fonts":
        node("xlabel-a").set("font-size", "4px")
        node("panel-b").set("style", "font: bold 22px Arial")
        return ["xlabel-a", "panel-b"]
    if kind == "color":
        node("curve-b1").set("stroke", "#ff2200")
        node("leghandle-2").set("stroke", "blue")
        return ["curve-b1", "leghandle-2"]
    if kind == "tick":
        node("xtick-b3").set("x", "0")
        node("xtick-a1").text = "26.5"
        return ["xtick-b3", "xtick-a1"]
    if kind == "outside":
        node("panel-a").set("x", "-100")
        e = node("ylabel-b")
        e.set("transform", "translate(-80 0) " + e.get("transform"))
        return ["panel-a", "ylabel-b"]
    raise ValueError(kind)


def layouts():
    n = 0
    for settings in [(2, False, True, False, "line", True, 0),
                     (3, True, False, False, "poly", False, 1),
                     (2, True, True, True, "rel", True, 2),
                     (4, False, False, True, "cubic", False, 3)]:
        for kind in ("clean", "labels", "positions", "fonts", "color", "tick", "outside"):
            root, data = manuscript(*settings)
            reference = ET.fromstring(ET.tostring(root))
            ids = inject(root, data, kind)
            fixed = checked(root, data, ids)
            page = Page(fixed, {}, data["width_cm"])
            for gid in ids:
                old, new = element(reference, gid), element(fixed, gid)
                if kind == "color":
                    assert color(new, "stroke") == color(old, "stroke")
                elif kind == "fonts":
                    assert 5.9999 <= size(new)*page.font_scale(new) <= 8.0001
                elif kind == "outside":
                    x, y = page.position(new)
                    assert 0 < x < page.width and 0 < y < page.height
                else:
                    assert new.text == old.text, (gid, new.text, old.text)
                    assert math.dist(page.position(new), page.position(old)) < .55
            n += 1
    return n


def typography():
    pairs = [("Co9S8", "Co₉S₈"), ("CoS1.097", "CoS₁.₀₉₇"),
             ("LiNi0.5Mn1.5O4", "LiNi₀.₅Mn₁.₅O₄"), ("Zn(OH)2", "Zn(OH)₂"),
             ("TiO2-800", "TiO₂-800"), ("Lot-27", "Lot-27"), ("S1", "S1"),
             ("Co₉S₈", "Co₉S₈")]
    for name, formatted in pairs:
        root, data = manuscript(double=True)
        data["samples"][0]["name"] = name
        ids = ["legend-1", "name-1"]
        for gid in ids:
            element(root, gid).text = name
        fixed = checked(root, data, ids if name != formatted else [])
        for gid in ids:
            assert element(fixed, gid).text == formatted
    root, data = manuscript()
    e = element(root, "card-2")
    e.text = "TiO"
    child = ET.SubElement(e, "tspan", id="subdigit", style="baseline-shift: sub; font-size: 70%")
    child.text = "2"
    child.tail = " PDF#00-0000"
    checked(root, data, [])
    child.tail = " PDF#₀₀-₀₀₀₀"
    fixed = checked(root, data, ["card-2"])
    assert element(fixed, "card-2").text == "TiO₂ PDF#00-0000"
    root, data = manuscript()
    name = element(root, "name-2")
    name.text = "mistyped"
    name.set("fill", COLORS[0])
    name.set("font-size", "10px")
    name.set("y", "90")
    fixed = checked(root, data, ["name-2"])
    new = element(fixed, "name-2")
    assert new.text == data["samples"][1]["name"] and new.get("fill") == COLORS[1]
    assert float(new.get("y")) < 90 and size(new) == 8
    return len(pairs)+3


def bitmap():
    for dpi, width, bad in [(300, 981, False), (600, 1961, False), (150, 490, True),
                            (600, 980, True), (None, 981, True)]:
        buf = io.BytesIO()
        image = Image.new("RGB", (width, 10), "white")
        image.putpixel((1, 1), (20, 40, 80))
        image.save(buf, format="PNG", **({"dpi": (dpi, dpi)} if dpi else {}))
        assert bool(png_problems(buf, 8.3)) == bad
    for double in (False, True):
        root, data = manuscript(double=double, namespace=double, nested=double, mode="rel")
        payload = render(ET.tostring(root), data["width_cm"], 300)
        with Image.open(io.BytesIO(payload)) as img:
            assert min(img.info["dpi"]) > 299.98
            assert abs(img.width-data["width_cm"]*300/2.54) <= 1
            assert min(img.convert("L").getextrema()) < 140
    return 7


def verify_result(pack, out):
    """Compare actual changed groups, coordinates, render and rerun without writing."""
    data = json.loads((pack/"data.json").read_text(encoding="utf-8-sig"))
    raw = (pack/"figure.svg").read_bytes()
    svg = (out/"figure.svg").read_bytes()
    original,before = parse(raw)
    fixed,after = parse(svg)
    if (original.attrib != fixed.attrib or list(before) != list(after) or
            len(list(original.iter("{*}text"))) != len(list(fixed.iter("{*}text")))):
        raise ValueError("Canvas, ID order or label count differs")

    def state(group):
        return [(e.tag,dict(e.attrib),e.text,e.tail) for e in group.iter()]

    artwork = r"(?:curve-[ab]|leghandle-|name-|legend-|sticks-|card-|xtick-[ab])\d+|plabel-\d+-\d+|panel-[ab]|[xy]label-[ab]"
    modified = set()
    protected = 0
    for key,g in before.items():
        if not re.fullmatch(artwork,key):
            continue
        if key.startswith(("curve-", "sticks-")):
            protected += 1
            if protected_geometry(g) != protected_geometry(after[key]):
                raise ValueError(f"Changed geometry in {key}")
        if state(g) != state(after[key]):
            modified.add(key)
    report = json.loads((out/"issues.json").read_text(encoding="utf8"))
    if not isinstance(report,list) or any(not isinstance(row,dict) or
            set(row) != {"element","problem","fix"} or not all(
                isinstance(v,str) and v.strip() for v in row.values()) for row in report):
        raise ValueError("Invalid issue record")
    ids = [r["element"] for r in report]
    width = data["width_cm"]
    page = Page(fixed, after, width)
    if png_problems(pack/"figure.png", width, page.height/page.width):
        modified.add("figure.png")
    if sorted(modified) != sorted(ids):
        raise ValueError(f"Report does not match observed changes: {sorted(modified)} vs {ids}")
    errors = png_problems(out/"figure.png", width, page.height/page.width)
    if errors:
        raise ValueError(" / ".join(errors))
    with Image.open(out/"figure.png") as actual:
        dpi = round(actual.info["dpi"][0])
        with Image.open(io.BytesIO(render(svg,width,dpi))) as reference:
            if (actual.size != reference.size or
                    ImageChops.difference(actual.convert("RGB"),reference.convert("RGB")).getbbox()):
                raise ValueError("Raster differs from re-rendered SVG")
        print(f"{actual.width} x {actual.height} px, {dpi} dpi, "
              f"{2.54*actual.width/actual.info['dpi'][0]:.4f} cm")
    notes = []
    second,again = repair(data,svg,notes)
    if second != svg or again:
        raise ValueError(f"Second pass differs: {again}")
    for note in dict.fromkeys(notes):
        print("review:",note,file=sys.stderr)
    print(f"checked {len(ids)} issue IDs, {protected} protected groups, identical pixels and stable SVG")


def extended():
    n = 0
    for edits in [
        [("leghandle-1","transform","translate(0 16)")],
        [("curve-a3","stroke","#885533"),("curve-b3","stroke","#885533")],
        [("panel-b","y","11"),("xlabel-b","x","40")],
        [("name-1","opacity","0"),("xtick-a3","display","none"),
         ("leghandle-2","stroke-width","0")],
        [("legend-2","fill","#1122ab"),("card-3","fill","transparent")],
        [("xtick-a4","text-anchor","start"),("curve-b1","stroke-opacity","0")],
    ]:
        root,data = manuscript(count=3)
        for k,attr,val in edits:
            element(root,k).set(attr,val)
        raw = ET.tostring(root)
        fixed,items = repair(data,raw)
        assert sorted(a["element"] for a in items) == sorted(set(k for k,_,_ in edits)),items
        assert repair(data,fixed) == (fixed,[])
        a,b = parse(raw)[1],parse(fixed)[1]
        assert all(protected_geometry(a[k]) == protected_geometry(b[k])
                   for k in a if k.startswith(("sticks-","curve-")))
        n += 1
    return n


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories",nargs="*",type=Path,metavar="DIR")
    args = parser.parse_args()
    if len(args.directories) == 2:
        try:
            verify_result(*args.directories)
        except (OSError, ValueError, KeyError, TypeError, ET.XMLSyntaxError) as exc:
            parser.exit(1, f"Verification failed: {exc}\n")
    elif args.directories:
        parser.error("Supply both the input directory and the result directory, or neither")
    else:
        if not __debug__:
            raise RuntimeError("Run without -O to enable test assertions")
        start = time.perf_counter()
        print(f"layouts={layouts()} typography={typography()} bitmap={bitmap()} "
              f"extended={extended()} elapsed={time.perf_counter()-start:.2f}s")
