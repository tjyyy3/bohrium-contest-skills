"""Build calibrated, editable panels from existing TIFFs. No network or GUI."""
from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True

import matplotlib as mpl
mpl.use("Agg")
from matplotlib.figure import Figure
import numpy as np
from PIL import Image

from layout import arrange, scale, DPI, PX, FAMILIES
from read_stack import read_case, display_ranges


def panels(row, limits):
    """Add the linear channel signals before rounding the merge to 8-bit RGB."""
    merge = np.zeros((*row.shape, 3), dtype=np.float64) if len(row.planes) > 1 else None
    for plane, (low, high) in zip(row.planes, limits):
        signal = (plane.raw.astype(np.float64) - low) / (high - low)
        np.clip(signal, 0, 1, out=signal)
        if merge is not None:
            for component, enabled in enumerate(plane.color):
                if enabled:
                    merge[:, :, component] += signal
        gray = np.rint(255 * signal).astype(np.uint8)
        yield np.repeat(gray[:, :, None], 3, axis=2)
    if merge is not None:
        np.minimum(merge, 1, out=merge)
        yield np.rint(255 * merge).astype(np.uint8)


def svg_file(fig, path, boxes, images):
    """Embed native display pixels in each axes group, below its annotations.

    A grayscale tile needs just one byte per pixel. Encode it directly to
    avoid rendering and compressing four redundant RGBA channels per tile.
    """
    stream = BytesIO()
    for artist in images:
        artist.axes.set_gid("panel-" + artist.get_gid())
        artist.set_visible(False)
    try:
        fig.savefig(stream, format="svg", dpi=DPI, metadata={"Date": None})
    finally:
        for artist in images:
            artist.set_visible(True)
    ns = "http://www.w3.org/2000/svg"
    link = "http://www.w3.org/1999/xlink"
    ET.register_namespace("", ns)
    ET.register_namespace("xlink", link)
    root = ET.fromstring(stream.getvalue())
    groups = {g.get("id"): g for g in root.iter(f"{{{ns}}}g")}
    for artist in images:
        gid = artist.get_gid()
        pixels = np.asarray(artist.get_array())
        tile = pixels[:, :, 0] if gid.startswith("img-") else pixels
        buf = BytesIO()
        Image.fromarray(tile).save(buf, format="PNG", compress_level=1)
        data = base64.b64encode(buf.getvalue()).decode("ascii")
        image = ET.Element(f"{{{ns}}}image", {"id": gid})
        image.set(f"{{{link}}}href", "data:image/png;base64," + data)
        for key, value in zip(("x", "y", "width", "height"), boxes[gid]):
            image.set(key, f"{value / PX:.8f}")
        groups[artist.axes.get_gid()].insert(0, image)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def draw(rows, width_cm, limits, target):
    width, height, font, centers, titles, layouts = arrange(width_cm, rows)
    fig = Figure(figsize=(width / DPI, height / DPI), dpi=DPI, facecolor="white")
    images, boxes = [], {}
    for text, x, y, gid in titles:
        fig.text(x / width, 1 - y / height, text, ha="center", va="center",
                 fontsize=font, gid=gid)

    for i, (row, (panel, y, rotated)) in enumerate(zip(rows, layouts), 1):
        w, h = panel.width, panel.height
        label_x = centers[0] - w / 2 - 10
        fig.text(label_x / width, 1 - (y + h / 2) / height, row.name,
                 ha="right", va="center", fontsize=font, gid=f"name-{i}",
                 rotation=90 if rotated else 0)
        for k, (rgb, center) in enumerate(zip(panels(row, limits), centers), 1):
            x = round(center - w / 2)
            gid = f"img-{i}-{k}" if k <= len(row.planes) else f"merge-{i}"
            ax = fig.add_axes([x / width, 1 - (y + h) / height, w / width, h / height])
            ax.set_axis_off()
            artist = ax.imshow(rgb, origin="upper", aspect="auto",
                               interpolation="none", gid=gid)
            images.append(artist)
            boxes[gid] = (x, y, w, h)
            if k == 1:
                scale(ax, panel, rgb[:, :, 0], i)

    svg_file(fig, target / "figure.svg", boxes, images)
    fig.savefig(target / "figure.pdf", dpi=DPI,
                metadata={"CreationDate": None, "ModDate": None})

    # Rasterize only the final 300 dpi copy. Use pixel-aligned panel bounds.
    pw = round(width)
    fig.set_size_inches((pw + 1e-6) / DPI, (height + 1e-6) / DPI)
    for artist in images:
        x, y, w, h = boxes[artist.get_gid()]
        h = round(h)
        # Agg rounds a fractional image bound up to the next pixel. Inset by
        # 0.0001 px to keep both output dimensions at exactly w × h.
        artist.axes.set_position([x / pw, 1 - (y + h) / height,
                                  (w - 1e-4) / pw, (h - 1e-4) / height])
        rgb = Image.fromarray(np.asarray(artist.get_array()))
        filters = getattr(Image, "Resampling", Image)
        method = filters.BILINEAR if w < rgb.width else filters.NEAREST
        artist.set_data(np.asarray(rgb.resize((w, h), method)))
        artist.set_extent((-0.5, w - 0.5, h - 0.5, -0.5))
    fig.savefig(target / "figure.png", dpi=DPI, metadata={"Software": None})
    fig.clear()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8")


def run(source, target):
    if source == target:
        raise ValueError("use separate input and output directories")
    width_cm, rows = read_case(source)
    limits = display_ranges(rows)
    info = {"samples": [
        {"name": row.name, "pixel_size_um": row.um, "bit_depth": row.bits,
         "channels": [{"name": plane.name, "display_min": lo, "display_max": hi}
                      for plane, (lo, hi) in zip(row.planes, limits)]}
        for row in rows
    ]}
    target.mkdir(parents=True, exist_ok=True)
    with mpl.rc_context({
        "svg.fonttype": "none", "svg.image_inline": True, "svg.hashsalt": "g-scale",
        "pdf.fonttype": 42, "pdf.compression": 3, "image.composite_image": False,
        "font.family": FAMILIES, "text.parse_math": False, "text.usetex": False,
        "savefig.bbox": None,
    }):
        draw(rows, width_cm, limits, target)
    write_json(target / "figure_info.json", info)
    write_json(target / "result.json", {
        "status": "success",
        "outputs": ["figure.svg", "figure.pdf", "figure.png", "figure_info.json"],
    })


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python make_figure.py <input-directory> <output-directory>")
    try:
        run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit(f"make_figure.py: {exc}")
