"""Font selection, advance widths and preview-only text outlines."""
import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

SVG = "{http://www.w3.org/2000/svg}"


def number(x):
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


@lru_cache(maxsize=48)
def installed(family):
    return tuple(system_faces(family))


def system_faces(family):
    if shutil.which("fc-match"):
        match = subprocess.run(["fc-match", "-f", "%{file}\\n%{index}", family],
                               capture_output=True, text=True, encoding="utf8", timeout=5)
        lines = match.stdout.splitlines()
        if lines and Path(lines[0]).is_file():
            yield Path(lines[0]), int(lines[1] or 0) if len(lines) > 1 else 0
    local = {"arial": "arial.ttf", "microsoft yahei": "msyh.ttc",
             "dengxian": "Deng.ttf", "simsun": "simsun.ttc", "simhei": "simhei.ttf",
             "segoe ui": "segoeui.ttf", "noto sans sc": "NotoSansSC-VF.ttf",
             "times new roman": "times.ttf", "calibri": "calibri.ttf",
             "cambria": "cambria.ttc", "consolas": "consola.ttf"}
    name = local.get(family.lower(), family.replace(" ", "") + ".ttf")
    for d in (Path(os.environ.get("WINDIR", "/"))/"Fonts",
              Path("/System/Library/Fonts/Supplemental"),
              Path("/usr/share/fonts/truetype/dejavu"),
              Path("/usr/share/fonts/truetype/liberation2")):
        if (d/name).is_file():
            yield d/name, 0


@lru_cache(maxsize=24)
def read_face(path, index):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        from sfnt import TrueType
        return TrueType(path,index)
    return TTFont(path, fontNumber=index, lazy=True, recalcBBoxes=False, recalcTimestamp=False)


class Typeface:
    """Use only requested real font families. A fallback is explicit and per character."""
    def __init__(self, families, extra=()):
        self.faces = []
        self.names = []
        self.unavailable = []
        self.used = set()
        self.cache = {}
        for name in families:
            if not isinstance(name, str) or not re.fullmatch(r"[\w .\-]+", name):
                raise ValueError(f"invalid font family {name!r}")
            for path, index in [*extra, *installed(name)]:
                face = read_face(path, index)
                names = face.names if hasattr(face,"names") else {face["name"].getDebugName(i) for i in (1,16,4)}
                if not any(n and n.casefold() == name.casefold() for n in names):
                    continue
                if hasattr(face,"names"):
                    if not face.supported:
                        continue
                    self.faces.append((face,face,face.units))
                else:
                    self.faces.append((face,face.getBestCmap(),face["head"].unitsPerEm))
                self.names.append(name)
                break
            else:
                self.unavailable.append(name)
        if not self.faces:
            raise ValueError(f"no requested font found: {families}. Supply --font FILE or revise approved choices")
        self.family = ", ".join(self.names)

    def lookup(self, char):
        if char not in self.cache:
            import unicodedata as ud
            if ud.combining(char) or ud.category(char).startswith("C") or ud.bidirectional(char) in ("R", "AL"):
                raise ValueError(f"complex text U+{ord(char):04X} needs a shaping engine")
            for name, (face, mapping, units) in zip(self.names, self.faces):
                glyph = mapping.get(ord(char))
                if glyph and glyph != ".notdef":
                    self.used.add(name)
                    advance = face.advance(glyph) if face is mapping else face["hmtx"][glyph][0]
                    self.cache[char] = face, glyph, units, advance/units
                    break
            else:
                raise ValueError(f"missing glyph U+{ord(char):04X} {char!r} in {self.family}")
        return self.cache[char]

    def width(self, text, size):
        return sum(self.lookup(c)[3] for c in text) * size

    def lines(self, text, size, limit):
        # The exact concatenation stays in SVG. Do not discard punctuation or spaces.
        result, row = [], ""
        magnitude = r"[+−-]?(?:[0-9]+(?:[.][0-9]+)?|[.][0-9]+)(?:[eE][+−-]?[0-9]+)?[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]*"
        unit = r"[A-Za-z%°℃μµΩÅ][A-Za-z0-9%°℃μµΩÅ/·⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻₂₃-]*"
        quantity = rf"{magnitude}(?: *[±×–] *{magnitude})*(?: *{unit})?"
        tokens = re.findall(rf"{quantity}|[A-Za-zΑ-ω0-9_.+%°µ/−²³₂⁻⁺-]+|.", text)
        if "".join(tokens)!=text:
            raise ValueError("use explicit breaks for multiple lines")
        for token in tokens:
            if token.isspace():
                row += token
                continue
            if row.strip() and self.width(row+token, size) > limit:
                result.append(row)
                row = ""
            width = self.width(token,size)
            if width > limit:
                raise ValueError(f"unbreakable label {token!r} needs {width:.1f} units. Increase label_width")
            row += token
        if row:
            result.append(row)
        return result

    def bounds(self, text, size, x, y, anchor):
        if anchor == "middle":
            x -= self.width(text, size)/2
        elif anchor == "end":
            x -= self.width(text, size)
        elif anchor != "start":
            raise ValueError("unknown text-anchor")
        boxes = []
        for c in text:
            face, glyph, units, advance = self.lookup(c)
            ink = self.ink(c)
            if ink:
                a, b, d, e = ink
                boxes.append((x+a*size/units, y-e*size/units, x+d*size/units, y-b*size/units))
            x += advance * size
        if not boxes:
            raise ValueError("empty ink")
        return [fn(q) for fn,q in zip((min,min,max,max),zip(*boxes))]

    @lru_cache(maxsize=2048)
    def ink(self, char):
        face, glyph, _, _ = self.lookup(char)
        if hasattr(face,"ink"):
            return face.ink(glyph)
        from fontTools.pens.boundsPen import BoundsPen
        gs = glyph_set(face)
        pen = BoundsPen(gs)
        gs[glyph].draw(pen)
        return pen.bounds

    @lru_cache(maxsize=2048)
    def path(self, char):
        try:
            from fontTools.pens.svgPathPen import SVGPathPen
        except ImportError as exc:
            raise ValueError("outline previews need fontTools. Use native rendering and check fonts") from exc
        face, glyph, _, _ = self.lookup(char)
        gs = glyph_set(face)
        pen = SVGPathPen(gs)
        gs[glyph].draw(pen)
        return pen.getCommands()

    def outline(self, svg):
        """Only simple, explicitly positioned text can use the portable path backend."""
        for el in list(svg.iter(SVG+"text")):
            allowed = {"id","x","y","font-family","font-size","text-anchor","fill","transform",
                       "font-kerning","font-variant-ligatures","{http://www.w3.org/XML/1998/namespace}space"}
            if len(el) or any(k not in allowed and not k.startswith("data-") for k in el.attrib):
                raise ValueError("rich/inherited source text needs a native renderer")
            if el.get("font-family") != self.family or "font-size" not in el.attrib:
                raise ValueError("unresolved source font, specify normalize_text or use a native renderer")
            size = float(el.get("font-size").removesuffix("px"))
            text = el.text or ""
            x, y = float(el.get("x")), float(el.get("y"))
            x -= self.width(text,size)*{"start":0,"middle":.5,"end":1}[el.get("text-anchor","start")]
            el.tag = SVG+"g"
            el.text = None
            for k in ("x","y","font-family","font-size","text-anchor","font-kerning","font-variant-ligatures"):
                el.attrib.pop(k,None)
            for c in text:
                _,_,units,advance = self.lookup(c)
                path = self.path(c)
                s = size/units
                if path:
                    ET.SubElement(el, SVG+"path", d=path,
                                  transform=f"translate({number(x)} {number(y)}) scale({number(s)} {number(-s)})")
                x += advance * size


@lru_cache(maxsize=24)
def glyph_set(face):
    return face.getGlyphSet()
