#!/usr/bin/env python3
"""Export an existing matplotlib figure and measure the file delivered."""
import sys
sys.dont_write_bytecode = True

from contextlib import chdir
import importlib.util
import json
import math
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import font_manager as fm
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import QuadMesh
from matplotlib.figure import Figure
from matplotlib.image import _ImageBase
from matplotlib.legend import Legend
from matplotlib.lines import Line2D
from matplotlib.offsetbox import DrawingArea, PackerBase
from matplotlib.patches import Rectangle
from matplotlib.text import Text
from matplotlib.transforms import Bbox
import numpy as np

from artwork_render import render
from artwork_check import preflight


def load_figure(script):
    spec = importlib.util.spec_from_file_location("_journal_figure", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    sys.path.insert(0, str(script.parent))
    try:
        with chdir(script.parent):
            spec.loader.exec_module(module)
            fig = module.make_figure()
    finally:
        sys.path.pop(0)
    if not isinstance(fig, Figure):
        raise TypeError("make_figure() must return a matplotlib Figure")
    FigureCanvasAgg(fig)
    return fig


def prepare(fig, req, temp):
    # Apply the print settings *after* both the import and the factory.
    mpl.rcParams.update({
        "savefig.bbox": None, "savefig.pad_inches": 0,
        "savefig.transparent": False, "text.usetex": False,
        "pdf.fonttype": 42, "pdf.use14corefonts": False, "pdf.compression": 9,
        "ps.fonttype": 42, "ps.useafm": False, "ps.usedistiller": None,
        "image.composite_image": False, "path.simplify": False,
        "hatch.linewidth": max(mpl.rcParams["hatch.linewidth"], req["min_line_width_pt"] or 0),
    })
    fig.suppressComposite = True
    vector = req["format"] != "TIFF"
    for artist in fig.findobj():
        if isinstance(artist, Text):
            artist.set_usetex(False)
        if isinstance(artist, _ImageBase) and artist.get_interpolation() == "none":
            artist.set_interpolation("nearest")
        if vector:
            # Only a pre-rasterized mesh or an image is a bitmap layer.
            if artist.get_rasterized() and not isinstance(artist, QuadMesh):
                artist.set_rasterized(False)
            if artist.get_agg_filter() is not None:
                artist.set_agg_filter(None)
            if hasattr(artist, "set_rasterization_zorder"):
                artist.set_rasterization_zorder(None)
    prepare_fonts(fig, temp)


def prepare_fonts(fig, temp):
    # The offline image may have no system CJK fonts. MuPDF ships a
    # TrueType fallback. Never download a font or put one in the package.
    texts = fig.findobj(Text)
    cjk = re.compile(r"[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")
    if not any(cjk.search(t.get_text()) for t in texts):
        return
    family = next((f.name for f in fm.fontManager.ttflist
                   if f.name in ("SimHei", "Droid Sans Fallback", "WenQuanYi Micro Hei")
                   and f.fname.lower().endswith(".ttf")), None)
    if family is None:
        from fitz import Font
        path = temp / "fallback.ttf"
        path.write_bytes(Font("cjk").buffer)
        fm.fontManager.addfont(str(path))
        family = fm.FontProperties(fname=str(path)).get_name()
    for text in texts:
        if cjk.search(text.get_text()):
            # Mathtext uses one default face for the plain part of a
            # mixed formula. Give it the covering face first.
            prop = text.get_fontproperties().copy()
            prop.set_file(None)
            prop.set_family([family, "DejaVu Sans"])
            text.set_fontproperties(prop)


def canvas_size(fig, req):
    width = req["width_mm"] / 25.4
    natural = width * fig.get_figheight() / fig.get_figwidth()
    cap = req["max_height_mm"] / 25.4
    if req["format"] == "TIFF":
        dpi = req["dpi"]
        # Agg truncates to integer pixels. Select the nearest width exactly.
        px = round(width * dpi)
        py = min(round(natural * dpi), math.floor(cap * dpi + 1e-9))
        return (px + 1e-6) / dpi, (py + 1e-6) / dpi
    if req["format"] == "EPS":
        # DSC integer bounds enclose the high-resolution box.
        cap = math.floor(cap * 72 + 1e-9) / 72
    return width, min(natural, cap - 1e-6)


def scale_legends(fig, factor):
    # Legend packers and handle boxes store absolute point lengths at creation.
    # Scale the existing samples, preserving colors, line styles and labels.
    for legend in fig.findobj(Legend):
        legend._fontsize *= factor
        legend.prop.set_size(legend._fontsize)
        for packer in legend.findobj(PackerBase):
            packer.pad *= factor
            packer.sep *= factor
        for box in legend.findobj(DrawingArea):
            samples = box.get_children()
            if not all(isinstance(a, (Line2D, Rectangle)) for a in samples):
                continue
            box.width *= factor
            box.height *= factor
            box.ydescent *= factor
            for sample in samples:
                if isinstance(sample, Line2D):
                    sample.set_data(sample.get_xydata().T * factor)
                    sample.set_markersize(sample.get_markersize() * factor)
                else:
                    sample.set_bounds(*(np.array(sample.get_bbox().bounds) * factor))


def print_box(fig, size):
    """Place the live figure inside a fixed page, including external labels."""
    width, height = size
    fig.set_dpi(144)
    initial = min(1., width / fig.get_figwidth(), height / fig.get_figheight())
    fig.set_size_inches(size)
    pad = min(.045, min(size) * .035)
    factor = initial ** .77
    # A one-shot tight_layout leaves a placeholder. Reflow adjacent panels
    # at print size, while keeping active constrained-layout engines intact.
    engine = fig.get_layout_engine()
    if (len(fig.axes) > 1 and type(engine).__name__ == "PlaceHolderLayoutEngine"
            and engine.colorbar_gridspec and all(ax.get_subplotspec() for ax in fig.axes)):
        fig.set_layout_engine("tight", pad=.55)
    for attempt in range(7):
        scale_legends(fig, factor)
        for text in fig.findobj(Text):
            text.set_fontsize(text.get_fontsize() * factor)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        boxes = [fig.get_tightbbox(renderer)]
        # Include visible opt-outs from tight/constrained layout. Hidden and
        # out-of-range ticks should never affect either layout or outlining.
        for a in fig.findobj():
            if a.get_visible() and not a.get_in_layout():
                box = a.get_tightbbox(renderer)
                if box is not None and np.isfinite(box.extents).all() and box.width and box.height:
                    boxes.append(box.transformed(fig.dpi_scale_trans.inverted()))
        box = Bbox.union(boxes)
        factor = min((width - 2*pad) / max(box.width, .001),
                     (height - 2*pad) / max(box.height, .001))
        if factor >= 1 or attempt == 6:
            break
        factor *= .975
        fig.set_size_inches(fig.get_size_inches() * factor)
    fig.set_layout_engine("none")
    cx, cy = (box.p0 + box.p1) / 2
    return Bbox.from_bounds(cx - width / 2, cy - height / 2, width, height)


def export_artwork(req_path, script_path, out_dir):
    req = json.loads(Path(req_path).read_text("utf-8-sig"))
    script = Path(script_path).resolve()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    dst = out / req["file_name"]
    if dst.parent != out or dst.name == "preflight.json":
        raise ValueError("file_name must be the artwork basename")
    with mpl.rc_context(), TemporaryDirectory(dir=out) as temp:
        fig = load_figure(script)
        prepare(fig, req, Path(temp))
        box = print_box(fig, canvas_size(fig, req))
        render(fig, box, req, dst)
        if (Path(temp) / "fallback.ttf").exists():
            # Release FreeType handles before deleting the temporary font on Windows.
            import gc
            from matplotlib.mathtext import MathTextParser
            fm._get_font.cache_clear()
            MathTextParser._parse_cached.cache_clear()
            gc.collect()
    report = preflight(dst, req)
    result = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    (out / "preflight.json").write_text(result + "\n", encoding="utf8")
    print(result)
    return report


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: export_artwork.py <requirements.json> <figure.py> <out_dir>")
    export_artwork(*sys.argv[1:])
