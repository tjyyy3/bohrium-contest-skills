"""File measurements for the single-page containers emitted by matplotlib."""
import math
import re

from PIL import Image


def measure_tiff(path):
    with Image.open(path) as im:
        im.load()
        tags = im.tag_v2
        scale = {2: 1, 3: 2.54}.get(tags.get(296, 2), 0)
        dx, dy = (float(tags.get(k, 0)) * scale for k in (282, 283))
        return dict(format=im.format, pages=im.n_frames,
                    width=im.width * 25.4 / dx if dx else 0,
                    height=im.height * 25.4 / dy if dy else 0,
                    dpi=dx, dpi_y=dy,
                    color="Grayscale" if im.mode == "L" else im.mode,
                    compression={1: "none", 5: "LZW"}.get(tags.get(259, 1), im.info.get("compression")),
                    alpha="A" in im.getbands() or bool(tags.get(338)))


def effective_dpi(w, h, transform):
    a, b, c, d = transform[:4]
    return min(w * 72 / math.hypot(a, b), h * 72 / math.hypot(c, d))


def measure_pdf(path):
    import fitz
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    box = reader.pages[0].mediabox
    with fitz.open(path) as doc:
        page = doc[0]
        fonts = page.get_fonts(full=True)
        types = {f[2] for f in fonts}
        embedded = all(doc.extract_font(f[0])[3] for f in fonts)
        summary = ("none" if not fonts else "Type3" if "Type3" in types else
                   "TrueType" if types <= {"Type0", "TrueType", "CIDFontType2"} and embedded
                   else "unsupported or unembedded")
        text = page.get_text().strip()
        # Inspect dictionaries, without searching binary font/image payloads.
        alpha = False
        for ref in range(1, doc.xref_length()):
            obj = doc.xref_object(ref)
            if re.search(r"/(?:SMask|Mask)\b", obj) or any(
                    float(a) < 1 for a in re.findall(r"/(?:ca|CA)\s+([\d.]+)", obj)):
                alpha = True
                break
        widths = [p["width"] for p in page.get_drawings() if "s" in p["type"]]
        # Tiling pattern strokes are separate streams from page drawings.
        resources = reader.pages[0]["/Resources"]
        for val in (resources["/Pattern"].values() if "/Pattern" in resources else []):
            stream = val.get_object()
            widths.extend(float(w) for w in re.findall(rb"([\d.]+)\s+w\b", stream.get_data()))
        dpis = [effective_dpi(i["width"], i["height"], i["transform"])
                for i in page.get_image_info()]
        return dict(format="PDF" if doc.is_pdf else "unknown", pages=len(doc),
                    width=float(box.width)*25.4/72, height=float(box.height)*25.4/72,
                    dpi=min(dpis, default=None), fonts=summary,
                    text=bool(text), readable=bool(text) and "\ufffd" not in text,
                    linewidth=min(widths, default=None), alpha=alpha)


def measure_eps(path):
    """Inspect DSC and the image/paint operators of the mpl PS backend."""
    eps = path.read_text("latin1")
    header, body = eps.split("%%EndProlog", 1)
    bbox = re.search(r"^%%HiResBoundingBox:\s*(.+)$", header, re.M)
    if not bbox:
        bbox = re.search(r"^%%BoundingBox:\s*(.+)$", header, re.M)
    x, y, x1, y1 = map(float, bbox[1].split())
    types = re.findall(r"/FontType\s+(\d+)", header)
    summary = ("none" if not types else "Type3" if "3" in types else
               "TrueType" if set(types) == {"42"} and header.count("/sfnts") == len(types)
               else "unsupported or unembedded")
    text = bool(re.search(r"\b(?:glyphshow|show|xshow|ashow)\b", body))
    widths = [float(v) for v in re.findall(r"(?<!\S)([\d.]+)\s+setlinewidth\b", body)]
    glyphs = {}
    for block in header.split("/FontName /")[1:]:
        glyphs[block.split()[0]] = set(re.findall(r"/(\S+) \d+ def", block.split("/sfnts")[0]))
    available = set()
    readable = text
    for name, op in re.findall(r"/([^\s/]+) (?:[\d.]+ )?(selectfont|glyphshow)\b", body):
        if op == "selectfont":
            available = glyphs.get(name, set())
        elif name == ".notdef" or name not in available:
            readable = False
    images = re.findall(
        r"(?:\[([^\]\n]+)\] concat\s+)?([\d.eE+-]+) ([\d.eE+-]+) scale\s+"
        r"/DataString \d+ string def\s+(\d+) (\d+) 8 ", body)
    dpis = []
    for matrix, sx, sy, w, h in images:
        a, b, c, d, _, _ = map(float, (matrix or "1 0 0 1 0 0").split())
        dpis.append(effective_dpi(int(w), int(h),
                                  (a*float(sx), b*float(sx), c*float(sy), d*float(sy))))
    if len(images) != body.count("colorimage"):
        raise ValueError("Unexpected EPS image placement")
    return dict(format="EPS" if eps.startswith("%!PS-Adobe") and "EPSF" in eps[:64] else "unknown",
                pages=len(re.findall(r"^showpage\s*$", body, re.M)),
                width=(x1-x)*25.4/72, height=(y1-y)*25.4/72,
                fonts=summary, text=text, readable=readable,
                linewidth=min(widths, default=None), dpi=min(dpis, default=None),
                alpha=bool(re.search(r"set(?:opacity|shape)?alpha|/SMask\b", eps)))


def preflight(path, req):
    fmt = req["format"]
    m = {"TIFF": measure_tiff, "PDF": measure_pdf, "EPS": measure_eps}[fmt](path)
    checks = {}

    def add(key, required, measured, ok):
        checks[key] = {"required": required, "measured": measured, "pass": bool(ok)}

    size = path.stat().st_size / 1048576
    add("format", fmt, m["format"], m["format"] == fmt and m["pages"] == 1)
    add("width_mm", req["width_mm"], m["width"], abs(m["width"] - req["width_mm"]) <= .5)
    add("height_mm", f"<= {req['max_height_mm']}", m["height"],
        0 < m["height"] <= req["max_height_mm"])
    add("file_size_mb", f"<= {req['max_file_size_mb']}", size, size <= req["max_file_size_mb"])
    if fmt == "TIFF":
        add("dpi", req["dpi"], m["dpi"], m["dpi"] == m["dpi_y"] == req["dpi"])
        add("color_mode", req["color_mode"], m["color"], m["color"] == req["color_mode"])
        if req["compression"] == "LZW":
            add("compression", "LZW", m["compression"], m["compression"] == "LZW")
    else:
        if req["fonts"] == "embed":
            good = m["fonts"] == "TrueType" and m["readable"]
        else:
            good = m["fonts"] == "none" and not m["text"]
        add("fonts", req["fonts"], m["fonts"], good)
        lw = m["linewidth"]
        limit = req["min_line_width_pt"]
        add("min_line_width_pt", f">= {limit}", lw, lw is None or lw >= limit)
        if fmt == "PDF" and m["dpi"] is not None:
            add("dpi", req["dpi"], m["dpi"], m["dpi"] >= req["dpi"])
        if fmt == "EPS" and m["dpi"] is not None and m["dpi"] < req["dpi"]:
            raise ValueError(f"EPS bitmap below required resolution: {m['dpi']} dpi")
    if not req["transparency_allowed"]:
        add("transparency", "none", "present" if m["alpha"] else "none", not m["alpha"])
    return {"file": path.name, "checks": checks, "all_pass": all(c["pass"] for c in checks.values())}
