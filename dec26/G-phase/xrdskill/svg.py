"""XML and typography helpers for editable Matplotlib SVGs."""
import re
from collections import Counter
from xml.parsers import expat
from xml.sax.saxutils import quoteattr

from lxml import etree as ET
from PIL import ImageColor

SVG = "http://www.w3.org/2000/svg"
DIGITS = "0123456789"
SUB = "₀₁₂₃₄₅₆₇₈₉"
PLAIN = str.maketrans(SUB, DIGITS)
CARD_ID = re.compile(r"(?:PDF|JCPDS|ICDD)(?=[\s#:\-]|\d{2}-|$)|#", re.I)
ELEMENTS = set("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn
Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I
Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg
Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh
Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og""".split())


def parse(raw):
    if re.search(br"<!ENTITY\s", raw, re.I):
        raise ValueError("Entity declarations are not supported")
    root = ET.fromstring(raw, ET.XMLParser(resolve_entities=False, no_network=True))
    if root.tag not in ("svg", f"{{{SVG}}}svg"):
        raise ValueError("Expected SVG root")
    ids = {}
    for e in root.iter():
        if e.get("id"):
            if e.get("id") in ids:
                raise ValueError("Duplicate SVG id " + e.get("id"))
            ids[e.get("id")] = e
    return root, ids


def serialize(raw, root, changed):
    """Preserve original bytes outside edited labels and attributes, including path d."""
    if not changed:
        return raw
    elements = iter(e for e in root.iter() if isinstance(e.tag, str))
    parser = expat.ParserCreate()
    stack, edits = [], []

    def start(name, attrs):
        e = next(elements)
        begin = parser.CurrentByteIndex
        outer = any(parent in changed and ET.QName(parent).localname == "text"
                    for parent, _ in stack)
        stack.append((e, begin))
        if e not in changed or outer or ET.QName(e).localname == "text":
            return
        # Only presentation attributes change on drawing primitives.
        tag = re.match(br"""<(?:[^"'<>]|"[^"]*"|'[^']*')*>""", raw[begin:])[0]
        stop = begin + len(tag)
        for key in ("fill", "stroke", "style", "font-size", "text-anchor", "transform",
                    "opacity", "display", "visibility", "stroke-width", "stroke-opacity", "fill-opacity"):
            value = e.get(key)
            if value is None or attrs.get(key) == value:
                continue
            pattern = rb"(\s" + key.encode() + rb"""\s*=\s*)("[^"]*"|'[^']*')"""
            quoted = quoteattr(value).encode("utf-8")
            if re.search(pattern, tag):
                tag = re.sub(pattern, lambda m: m[1] + quoted, tag, count=1)
            else:
                tag = re.sub(br"/?>$", lambda m: b" " + key.encode() + b"=" + quoted + m[0], tag)
        edits.append((begin, stop, tag))

    def end(name):
        e, begin = stack.pop()
        if e not in changed or ET.QName(e).localname != "text":
            return
        stop = parser.CurrentByteIndex
        if raw.startswith(b"</" + name.encode(), stop):
            stop = raw.index(b">", stop) + 1
        edits.append((begin, stop, ET.tostring(e, encoding="utf-8", with_tail=False)))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(raw, True)
    chunks = []
    last = 0
    for begin, stop, node in sorted(edits):
        chunks.extend([raw[last:begin], node])
        last = stop
    out = b"".join(chunks + [raw[last:]])
    written, index = parse(out)
    original, before = parse(raw)
    if (dict(original.attrib) != dict(written.attrib) or list(before) != list(index)
            or len(list(original.iter("{*}text"))) != len(list(written.iter("{*}text")))):
        raise ValueError("Canvas, IDs or text count changed")
    for gid, group in before.items():
        if not re.fullmatch(r"curve-[ab]\d+|sticks-\d+", gid):
            continue
        if protected_geometry(group) != protected_geometry(index[gid]):
            raise ValueError(f"Protected coordinates changed in {gid}")
    return out


def protected_geometry(group):
    keys = ("d", "points", "transform", "clip-path", "x", "y", "x1", "y1", "x2", "y2",
            "href", "{http://www.w3.org/1999/xlink}href")
    nodes = list(group.iterancestors()) + list(group.iter())
    return [(node.tag, tuple(node.get(k) for k in keys)) for node in nodes
            if isinstance(node.tag, str)]


def prop(e, key, default=None, inherit=True):
    while e is not None:
        value = e.get(key)
        for pair in e.get("style", "").split(";"):
            k, _, v = pair.partition(":")
            if k.strip() == key:
                value = v.strip()
            elif key == "font-size" and k.strip() == "font":
                size = re.search(r"[\d.]+(?:pt|px|em|%)", v)
                if size:
                    value = size.group()
        if value and value != "inherit":
            return value
        if not inherit:
            break
        e = e.getparent()
    return default


def font_shorthand(style):
    """Only the last font or font-size declaration controls the CSS size."""
    declarations = re.findall(r"(?:^|;)\s*(font(?:-size)?)\s*:\s*([^;]+)", style)
    if declarations and declarations[-1][0] == "font":
        return declarations[-1][1].strip()
    return ""


def put(e, key, value):
    style = e.get("style", "")
    pattern = r"((?:^|;)\s*" + re.escape(key) + r"\s*:\s*)[^;]*"
    # The export engine can pick the first repeated property while CSS uses
    # the last. Keep both readings consistent for the one property being fixed.
    new_style, count = re.subn(pattern, lambda match: match[1]+value, style)
    if key == "font-size" and font_shorthand(style):
        new_style = new_style.rstrip("; ") + "; font-size: " + value
    if count or new_style != style:
        e.set("style", new_style)
    else:
        e.set(key, value)


def size(e):
    if e is None:
        return None
    value = prop(e, "font-size", "", inherit=False)
    if not value:
        return size(e.getparent())
    m = re.fullmatch(r"(\d*\.?\d+)(px|pt|%|em)?", value)
    if not m:
        return None
    n, unit = float(m[1]), m[2]
    if unit in ("%", "em"):
        return n * (size(e.getparent()) or 16) / (100 if unit == "%" else 1)
    return n


def formula_indices(name):
    """Recognize formula tokens, not arbitrary digits in specimen or card identifiers."""
    prefix = CARD_ID.split(name)[0]
    result = set()
    for m in re.finditer(r"[A-Za-z0-9().]+", prefix):
        token = m[0].strip(".")
        atoms = re.findall(r"[A-Z][a-z]?", token)
        if not atoms or not set(atoms) <= ELEMENTS:
            continue
        if not re.fullmatch(r"(?:[A-Z][a-z]?|\()(?:[A-Z][a-z]?|[()]|\d+(?:\.\d+)?)*", token):
            continue
        if len(atoms) == 1 and not re.fullmatch(r"(?:H2|N2|O[23]|Cl2|F2|Br2|I2|S8|P4|C60|C70)", token):
            continue
        for n in re.finditer(r"(?<=[A-Za-z)])\d+(?:\.\d+)?", token):
            pos = m.start() + m[0].index(token)
            result.update(pos + k for k in range(n.start(), n.end()) if token[k].isdigit())
    return result


def lowered(node, text):
    shift = prop(node, "baseline-shift", "")
    if (shift == "sub" or prop(node, "vertical-align") == "sub" or
            ET.QName(node).localname == "sub" or shift.startswith("-")):
        return True
    for attr, base in (("dy", "0"), ("y", text.get("y"))):
        if node.get(attr) and base:
            n = re.match(r"[-+]?[\d.]+", node.get(attr))
            origin = re.match(r"[-+]?[\d.]+", base)
            if n and origin and float(n[0]) > float(origin[0]) + .05:
                return True
    return False


def read_label(e):
    letters, flags = [], set()

    def add(text, sub):
        for c in text or "":
            if c.isspace() and (not letters or letters[-1] == " "):
                continue
            if sub or c in SUB:
                flags.add(len(letters))
            letters.append(" " if c.isspace() else c)

    def walk(node, sub=False):
        add(node.text, sub)
        for child in node:
            if isinstance(child.tag, str):
                walk(child, sub or lowered(child, e))
            add(child.tail, sub)

    walk(e)
    return "".join(letters).strip(), flags


def set_label(e, label):
    # Retain tspan nodes, including IDs and namespace bindings.
    e.text = label
    for child in e.iterdescendants():
        if isinstance(child.tag, str):
            if ET.QName(child).localname in ("tspan", "textPath", "sub"):
                child.text = None
        child.tail = None


def color(e, key):
    value = prop(e, key, "black" if key == "fill" else "none").lower()
    if value == "currentcolor":
        value = prop(e, "color", "black").lower()
    if value in ("none", "transparent") or re.fullmatch(
            r"rgba\([^()]+,\s*(?:0+\.?0*|\.0+)%?\s*\)", value):
        return "none"
    try:
        rgb = ImageColor.getrgb(value)
        if len(rgb) == 4 and rgb[3] == 0:
            return "none"
        return "#%02x%02x%02x" % rgb[:3]
    except ValueError:
        return None


def neutral(value):
    return bool(value and re.fullmatch(r"#([0-5][0-9a-f])\1\1", value))


def colored_legend(ids, texts):
    """Infer the label convention from independent matching coloured rows."""
    labels = [g for g in texts if g.startswith("legend-")]
    matched = 0
    for gid in labels:
        value = color(texts[gid], "fill")
        if not value or neutral(value) or value == "none":
            continue
        i = gid.split("-")[1]
        strokes = []
        for p in "ab":
            group = ids.get(f"curve-{p}{i}")
            if group is not None:
                e = next(group.iter("{*}path", "{*}line", "{*}polyline"), None)
                if e is not None:
                    strokes.append(color(e, "stroke"))
        if strokes == [value, value]:
            matched += 1
    return matched >= 2 and matched >= len(labels)-1


def colors(ids, i, mark, colored, notes):
    groups = []
    for gid in (f"curve-a{i}", f"curve-b{i}", f"leghandle-{i}", f"name-{i}",
                f"card-{i}", f"sticks-{i}", f"legend-{i}"):
        if gid not in ids:
            continue
        members = []
        for e in ids[gid].iter():
            if not isinstance(e.tag, str):
                continue
            tag = ET.QName(e).localname
            if tag not in ("text", "path", "line", "polyline", "use", "tspan") or (
                    tag == "tspan" and not prop(e, "fill", inherit=False)):
                continue
            if any(ET.QName(parent).localname == "defs" for parent in e.iterancestors()):
                continue
            key = "fill" if tag in ("text", "tspan") else "stroke"
            value = color(e, key)
            # The public template has black legend text and coloured handles.
            if value is None or (gid.startswith("legend-") and not colored and neutral(value)):
                continue
            if tag == "use" and value == "none":
                continue
            members.append((e, key, value))
        if members:
            groups.append((gid, members))
    votes = [Counter(c for _, _, c in members).most_common(1)[0][0] for _, members in groups]
    if len(votes) < 2:
        return
    counts = Counter(c for c in votes if c != "none")
    if not counts:
        return
    ranked = counts.most_common()
    target = ranked[0][0]
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        if ([g for g,_ in groups[:2]] == [f"curve-a{i}", f"curve-b{i}"]
                and votes[0] == votes[1] != "none"):
            target = votes[0]
            notes.append(f"sample {i}: tied colour votes, both curves agree; verify palette")
        else:
            notes.append(f"sample {i}: tied colour evidence, original palette retained")
            return
    for gid, members in groups:
        for e, key, value in members:
            if value != target:
                put(e, key, target)
                mark(gid, e, f"{key} 颜色 {value} 与样品不一致", f"{key} 改为 {target}")
