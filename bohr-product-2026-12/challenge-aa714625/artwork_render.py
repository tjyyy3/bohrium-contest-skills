"""Apply print policy at draw time, after layout, colormapping and tick creation."""
import copy
import io
import math
import re
from unittest.mock import patch

import numpy as np
from PIL import Image
from matplotlib.backends import backend_agg as agg


def white(color):
    if color is None or len(color) < 4 or color[3] == 1:
        return color
    r, g, b, a = color
    if not a:
        return None
    return (1-a+a*r, 1-a+a*g, 1-a+a*b, 1.)


def opaque_colors(colors):
    colors = np.asarray(colors)
    if not colors.size or colors.shape[-1] != 4:
        return colors
    rgba = colors.copy()
    alpha = rgba[..., 3:]
    rgba[..., :3] = 1 - alpha * (1 - rgba[..., :3])
    # A mask means no paint. Do not create a white outline at an absent edge.
    alpha[alpha > 0] = 1
    return rgba


def opaque_image(im):
    if im.shape[2] == 3 or im[..., 3].min(initial=255) == 255:
        return im
    result = im.copy()
    for j in range(0, len(result), 256):
        rows = result[j:j+256]
        a = rows[..., 3:].astype(np.uint16)
        rows[..., :3] = 255 - ((255 - rows[..., :3]) * a + 127) // 255
        rows[..., 3] = 255
    return result


def print_renderer(base, req):
    # Wrap the bound methods, including Agg's native instance methods.
    flatten = not req["transparency_allowed"] or req["format"] == "EPS"
    minimum = float(req["min_line_width_pt"] or 0)
    if minimum:
        # A float32 reader may round e.g. 0.65 down to 0.649999976.
        minimum = math.ceil(minimum * 1e5) / 1e5 + 1e-5

    def style(gc):
        gc = copy.copy(gc)
        if gc.get_linewidth() > 0:
            gc.set_linewidth(max(minimum, gc.get_linewidth()))
        if gc.get_hatch():
            gc._hatch_linewidth = max(minimum, gc.get_hatch_linewidth())
        if flatten:
            rgb = white(gc.get_rgb())
            if rgb is None:
                gc.set_linewidth(0)
            gc.set_alpha(None)
            gc.set_foreground(rgb or (0, 0, 0, 1), isRGBA=True)
            if gc.get_hatch():
                gc.set_hatch_color(white(gc.get_hatch_color()) or (0, 0, 0, 1))
        return gc

    def face(c):
        return white(c) if flatten else c

    class PrintRenderer(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            path, markers = self.draw_path, self.draw_markers
            collection, mesh = self.draw_path_collection, self.draw_quad_mesh
            image, text = self.draw_image, self.draw_text
            triangles = self.draw_gouraud_triangles

            def draw_path(gc, p, transform, rgbFace=None):
                return path(style(gc), p, transform, face(rgbFace))

            def draw_markers(gc, marker_path, marker_trans, p, trans, rgbFace=None):
                return markers(style(gc), marker_path, marker_trans, p, trans, face(rgbFace))

            def draw_collection(gc, transform, paths, transforms, offsets, offset_trans,
                                facecolors, edgecolors, linewidths, *rest):
                lw = np.asarray(linewidths)
                if minimum:
                    lw = np.where(lw > 0, np.maximum(lw, minimum), lw)
                if flatten:
                    facecolors = opaque_colors(facecolors)
                    edgecolors = opaque_colors(edgecolors)
                return collection(style(gc), transform, paths, transforms, offsets, offset_trans,
                                  facecolors, edgecolors, lw, *rest)

            def draw_mesh(gc, transform, w, h, coords, offsets, offset_trans, fc, aa, ec):
                if flatten:
                    fc, ec = opaque_colors(fc), opaque_colors(ec)
                return mesh(style(gc), transform, w, h, coords, offsets, offset_trans, fc, aa, ec)

            def draw_triangles(gc, points, colors, trans):
                return triangles(style(gc), points, opaque_colors(colors) if flatten else colors, trans)

            def draw_image(gc, x, y, im, *args, **kwargs):
                return image(style(gc), x, y, opaque_image(im) if flatten else im, *args, **kwargs)

            def draw_text(gc, x, y, s, prop, angle, ismath=False, mtext=None):
                if white(gc.get_rgb()) is None or not s.strip():
                    return
                gc = style(gc)
                if req["fonts"] == "outline":
                    return self._draw_text_as_path(gc, x, y, s, prop, angle, ismath)
                return text(gc, x, y, s, prop, angle, ismath=ismath, mtext=mtext)

            self.draw_path = draw_path
            self.draw_markers = draw_markers
            self.draw_path_collection = draw_collection
            self.draw_quad_mesh = draw_mesh
            self.draw_gouraud_triangles = draw_triangles
            self.draw_image = draw_image
            self.draw_text = draw_text

    return PrintRenderer


def save_tiff(fig, opts, req, dst):
    with patch.object(agg, "RendererAgg", print_renderer(agg.RendererAgg, req)):
        buf = io.BytesIO()
        fig.savefig(buf, format="rgba", **opts)
    dpi = req["dpi"]
    size = tuple(round(x * dpi) for x in opts["bbox_inches"].size)
    im = Image.frombuffer("RGBA", size, buf.getbuffer(), "raw", "RGBA", 0, 1)
    mode = {"RGB": "RGB", "CMYK": "CMYK", "Grayscale": "L"}[req["color_mode"]]
    converted = im.convert("RGB")
    if mode != "RGB":
        converted = converted.convert(mode)
    converted.save(dst, format="TIFF", dpi=(dpi, dpi),
                   compression="tiff_lzw" if req["compression"] == "LZW" else "raw")


def font_bounds(font):
    # TrueType's head table contains the font-wide bbox. Avoid traversing
    # tens of thousands of unused CJK glyph outlines in backend_ps.
    h = font["head"]
    return h.xMin, h.yMin, h.xMax, h.yMax


def render(fig, box, req, dst):
    fmt = req["format"]
    opts = dict(dpi=req["dpi"], facecolor="white", edgecolor="none",
                transparent=False, bbox_inches=box, pad_inches=0)
    if fmt == "TIFF":
        return save_tiff(fig, opts, req, dst)

    # One extra sample per inch keeps rounded PS scale operands above target.
    opts["dpi"] += 1
    minimum = req["min_line_width_pt"]
    if fmt == "PDF":
        from matplotlib.backends import backend_pdf as pdf

        class PrintFile(pdf.PdfFile):
            def output(self, *data):
                # Preserve the backend's fill-only decision while avoiding
                # hairline state (0 w) even on paths that are never stroked.
                ops = list(data)
                for i, op in enumerate(ops):
                    if op is pdf.Op.setlinewidth and i and ops[i-1] < minimum:
                        ops[i-1] = minimum
                super().output(*ops)

        with patch.object(pdf, "RendererPdf", print_renderer(pdf.RendererPdf, req)), \
                patch.object(pdf, "PdfFile", PrintFile):
            fig.savefig(dst, format="pdf", **opts)
    elif fmt == "EPS":
        from matplotlib.backends import backend_ps as ps
        buf = io.BytesIO()
        serialize = getattr(ps, "_serialize_type42", None)
        aliases = {}

        def serialize_font(font, subset, data):
            program = serialize(font, subset, data)
            # FreeType synthesizes uniXXXXXXXX from the original glyph index
            # for nameless fonts. Type 42 CharStrings use subset glyph names.
            name = font["name"].getDebugName(6) or "UNAVAILABLE"
            order = set(subset.getGlyphOrder())
            aliases[name] = {f"uni{i:08x}": glyph for i, glyph in enumerate(font.getGlyphOrder())
                             if glyph in order}
            return program.replace("/FontName /None def", "/FontName /UNAVAILABLE def")

        with patch.object(ps, "_serialize_type42", serialize_font, create=True), \
                patch.object(ps, "RendererPS", print_renderer(ps.RendererPS, req)), \
                patch.object(ps, "_bounds", font_bounds, create=True):
            fig.savefig(buf, format="eps", **opts)
        # PS marker procedures round widths to one decimal place.
        def clamp(match):
            return str(max(float(match[1]), minimum)).encode("ascii")
        eps = re.sub(rb"(?<!\S)([\d.]+)(?=\s+setlinewidth\b)", clamp, buf.getvalue())
        selected = {}

        def fix_glyph(match):
            nonlocal selected
            if match[2] == b"selectfont":
                selected = aliases.get(match[1].decode("ascii"), {})
            elif match[1].decode("ascii") in selected:
                return b"/" + selected[match[1].decode("ascii")].encode("ascii") + b" glyphshow"
            return match[0]

        eps = re.sub(rb"/([^\s/]+) (?:[\d.]+ )?(selectfont|glyphshow)\b", fix_glyph, eps)
        dst.write_bytes(eps.replace(b"/UNAVAILABLE ", b"/DroidSansFallback "))
    else:
        raise ValueError("Unknown artwork format")
