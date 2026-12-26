"""Template evidence for axes, transparency and monochrome legend text."""
import re
from collections import Counter

from lxml import etree as ET

from .svg import color, neutral, prop, put, read_label


def check_titles(texts, check, notes):
    """Use a valid companion title. Do not invent an intensity unit."""
    angle = r"(?:2|two)\s*[- ]?\s*(?:θ|theta)"
    intensity = r"(?:intensity|intensities|counts?|cps|强度|计数)"
    wrong_unit = r"\(\s*(?:nm|cm|mm|s|K|eV|rad(?:ians?)?|Hz|Å|keV|min|mV|V|°C)\s*\)"

    def valid(axis, word):
        if re.search(wrong_unit, word, re.I):
            return False
        if axis == "x":
            return bool(re.search(angle, word, re.I) and not re.search(intensity, word, re.I))
        return bool(re.search(intensity, word, re.I) and not re.search(angle, word, re.I)
                    and not re.search(r"°|degrees?", word, re.I))

    for axis in "xy":
        keys = [axis + "label-" + p for p in "ab"]
        words = {g: read_label(texts[g])[0] for g in keys if g in texts}
        good = [g for g in words if valid(axis, words[g])]
        if len(good) == 1 and len(words) == 2:
            other = next(g for g in words if g not in good)
            bad = words[other]
            reference = words[good[0]]
            obvious = (not bad or re.search(wrong_unit, bad, re.I) or
                       re.search(intensity if axis == "x" else angle, bad, re.I) or
                       re.search(r"θ|theta|inten|coun|°|deg", bad, re.I))
            if obvious:
                check(other, reference)
            else:
                notes.append(f"{other}: unrecognised title, please verify")
        elif not good and words:
            notes.append(f"{axis} axis: no reliable companion title")


def neutral_legend(ids, texts, mark, notes):
    """Preserve neutral captions when a line segment carries the sample colour."""
    labels = {g:e for g,e in texts.items() if g.startswith("legend-")}
    inks = {g:color(e, "fill") for g,e in labels.items()}
    dark = Counter(c for c in inks.values() if neutral(c))
    if dark:
        ink, count = dark.most_common(1)[0]
        if count < len(labels)-1:
            return
    elif len(labels) == 1:
        other = [color(e, "fill") for g,e in texts.items()
                 if g.startswith(("plabel-", "xtick-", "panel-"))]
        common = Counter(c for c in other if neutral(c))
        if not common:
            return
        ink, count = common.most_common(1)[0]
    else:
        return
    for gid,value in inks.items():
        if neutral(value):
            continue
        i = gid.split("-")[1]
        strokes = []
        for key in (f"curve-a{i}",f"curve-b{i}",f"leghandle-{i}"):
            if key in ids:
                node = next(ids[key].iter("{*}path","{*}polyline","{*}line"), None)
                if node is not None:
                    strokes.append(color(node,"stroke"))
        if value != "none" and value in strokes:
            if dark:
                notes.append(f"{gid}: mixed neutral and matching coloured text; verify convention")
            continue
        if len(labels) == 1:
            notes.append(f"{gid}: single row, using neutral annotation colour; verify convention")
        e = labels[gid]
        put(e, "fill", ink)
        mark(gid, e, f"图例文字 {value} 与线段和中性标注均不匹配", f"图例文字改为 {ink}")


def restore_visibility(root, ids, texts, mark):
    """Only explicit hiding of template artwork is an error."""
    white_page = True
    first = next(root.iter("{*}rect"), None)
    if first is not None and first.getparent() is root and color(first, "fill") not in (
            None, "none", "#ffffff"):
        white_page = False
    widths = []
    for gid, group in ids.items():
        if gid.startswith(("curve-", "leghandle-", "sticks-")):
            for e in group.iter("{*}line", "{*}path", "{*}polyline"):
                width = prop(e, "stroke-width", "1")
                if re.fullmatch(r"[\d.]+(?:px|pt)?", width) and float(width.rstrip("ptx")) > 0:
                    widths.append(width)
    typical = Counter(widths).most_common(1)[0][0] if widths else "1"
    for gid, group in ids.items():
        text = gid in texts
        if not text and not re.fullmatch(r"(?:curve-[ab]|leghandle-|sticks-)\d+", gid):
            continue
        for node in group.iter():
            if not isinstance(node.tag, str):
                continue
            tag = ET.QName(node).localname
            if tag not in ("g", "text", "tspan", "path", "polyline", "line", "use"):
                continue
            if any(ET.QName(p).localname in ("defs", "clipPath") for p in node.iterancestors()):
                continue
            properties = {"opacity":"1", "display":"inline", "visibility":"visible"}
            if text:
                properties["fill-opacity"] = "1"
            else:
                properties.update({"stroke-opacity":"1", "stroke-width":typical})
            for key, value in properties.items():
                prior = prop(node, key, "", inherit=False).lower().strip()
                if not prior:
                    continue
                if ((key == "display" and prior == "none") or
                        (key == "visibility" and prior in ("hidden", "collapse")) or
                        (key not in ("display", "visibility") and
                         re.fullmatch(r"(?:0+\.?0*|\.0+)(?:%|pt|px)?", prior))):
                    put(node, key, value)
                    mark(gid, node, f"{key}={prior} 导致内容不可见", f"设置 {key}={value}")
            if tag == "text" and not gid.startswith(("name-", "card-")):
                ink = color(node, "fill")
                if ink == "none" or (ink == "#ffffff" and white_page):
                    put(node, "fill", "#000000")
                    mark(gid, node, f"文字填充 {ink} 不可见", "改用黑色文字")
