"""XML and typography helpers for editable Matplotlib SVGs."""
import re
from collections import Counter
from xml.parsers import expat

from lxml import etree as ET
from PIL import ImageColor

SVG = "http://www.w3.org/2000/svg"
DIGITS = "0123456789"
SUB = "₀₁₂₃₄₅₆₇₈₉"
PLAIN = str.maketrans(SUB, DIGITS)
ELEMENTS = set("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn
Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I
Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg
Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh
Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og""".split())


def parse(raw):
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
    """Splice edited nodes only. XML serialization alone flattens path newlines."""
    if not changed:
        return raw
    elements = iter(e for e in root.iter() if isinstance(e.tag, str))
    parser = expat.ParserCreate()
    stack, edits = [], []

    def start(name, attrs):
        stack.append((next(elements), parser.CurrentByteIndex))

    def end(name):
        e, begin = stack.pop()
        if e not in changed or any(parent in changed for parent, _ in stack):
            return
        stop = parser.CurrentByteIndex
        if raw.startswith(b"</" + name.encode(), stop):
            stop = raw.index(b">", stop) + 1
        node = ET.tostring(e, encoding="utf-8", with_tail=False)
        edits.append((begin, stop, node))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(raw, True)
    for begin, stop, node in reversed(edits):
        raw = raw[:begin] + node + raw[stop:]
    parse(raw)
    return raw


def prop(e, key, default=None):
    while e is not None:
        value = e.get(key)
        for pair in e.get("style", "").split(";"):
            k, _, v = pair.partition(":")
            if k.strip() == key:
                value = v.strip()
            elif key == "font-size" and k.strip() == "font":
                size = re.search(r"[\d.]+(?:pt|px|%)", v)
                if size:
                    value = size.group()
        if value and value != "inherit":
            return value
        e = e.getparent()
    return default


def put(e, key, value):
    style = e.get("style", "")
    pattern = r"((?:^|;)\s*" + re.escape(key) + r"\s*:\s*)[^;]*"
    if re.search(pattern, style):
        e.set("style", re.sub(pattern, lambda m: m[1] + value, style))
    elif key == "font-size" and re.search(r"(?:^|;)\s*font\s*:", style):
        e.set("style", style.rstrip("; ") + "; font-size: " + value)
    else:
        e.set(key, value)


def size(e):
    value = prop(e, "font-size", "")
    m = re.fullmatch(r"([\d.]+)(px|pt|%|em)?", value)
    if not m:
        return None
    n, unit = float(m[1]), m[2]
    if unit in ("%", "em"):
        parent = size(e.getparent()) or 7
        return n * parent / (100 if unit == "%" else 1)
    return n


def formula_indices(name):
    # Exclude identifiers even when a card number contains several digit groups.
    prefix = re.split(r"PDF|JCPDS|ICDD|#", name, flags=re.I)[0]
    result = set()
    for m in re.finditer(r"[A-Za-z0-9().]+", prefix):
        token = m[0].strip(".")
        atoms = re.findall(r"[A-Z][a-z]?", token)
        if not atoms or not set(atoms) <= ELEMENTS:
            continue
        if not re.fullmatch(r"(?:[A-Z][a-z]?|\(|\))(?:[A-Z][a-z]?|[()]|\d+(?:\.\d+)?)*", token):
            continue
        for n in re.finditer(r"(?<=[A-Za-z)])\d+(?:\.\d+)?", token):
            result.update(m.start() + k for k in range(n.start(), n.end()) if token[k].isdigit())
    return result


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
                shift = prop(child, "baseline-shift", "")
                lowered = (shift == "sub" or prop(child, "vertical-align") == "sub"
                           or ET.QName(child).localname == "sub" or shift.startswith("-"))
                for attr, base in (("dy", "0"), ("y", e.get("y"))):
                    if child.get(attr) and base:
                        n = re.match(r"[-+]?[\d.]+", child.get(attr))
                        if n and float(n[0]) > float(base) + .05:
                            lowered = True
                walk(child, sub or lowered)
            add(child.tail, sub)

    walk(e)
    return "".join(letters).strip(), flags


def set_label(e, label):
    # Retain tspan nodes, including IDs and namespace bindings.
    e.text = label
    for child in e.iterdescendants():
        if isinstance(child.tag, str):
            child.text = None
        child.tail = None


def color(e, key):
    value = prop(e, key, "black" if key == "fill" else "none").lower()
    if value == "none":
        return value
    try:
        return "#%02x%02x%02x" % ImageColor.getrgb(value)[:3]
    except ValueError:
        return None


def colors(ids, i, mark):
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
            if tag not in ("text", "path", "line", "polyline"):
                continue
            key = "fill" if tag == "text" else "stroke"
            value = color(e, key)
            # The public template has black legend text and coloured handles.
            if value is None or (gid.startswith("legend-") and value == "#000000"):
                continue
            members.append((e, key, value))
        if members:
            groups.append((gid, members))
    votes = [Counter(c for _, _, c in members).most_common(1)[0][0] for _, members in groups]
    if len(votes) < 2:
        return
    if groups[1][0] == f"curve-b{i}" and votes[0] == votes[1] != "none":
        target = votes[0]
    else:
        counts = Counter(c for c in votes if c != "none")
        if not counts:
            return
        target = counts.most_common(1)[0][0]
    for gid, members in groups:
        for e, key, value in members:
            if value != target:
                put(e, key, target)
                mark(gid, e, f"{key} 颜色 {value} 与样品不一致", f"{key} 改为 {target}")
