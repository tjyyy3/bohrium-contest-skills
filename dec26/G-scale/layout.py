"""Lay out panels on a 300 dpi grid. Vector dimensions retain the exact aspect."""
from __future__ import annotations

from dataclasses import dataclass
from math import floor

import numpy as np
from matplotlib import font_manager
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
from matplotlib.textpath import TextToPath

DPI = 300
PX = DPI / 72
SCALE_PT = 6.15
TYPE = TextToPath()
FAMILIES = ["DejaVu Sans"]
for candidate in ("Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "WenQuanYi Zen Hei"):
    if any(f.name == candidate for f in font_manager.fontManager.ttflist):
        FAMILIES.append(candidate)


def measure(text, size):
    font = FontProperties(family=FAMILIES, size=size)
    width, _, _ = TYPE.get_text_width_height_descent(text, font, False)
    return width * PX + 2


@dataclass
class Panel:
    width: int
    height: float
    length: float
    label: str
    text_width: float
    inline: bool


def fit(row, available):
    """Keep an exact vector bar, with endpoints close to the PNG pixel grid."""
    h, w = row.shape
    field_um = w * row.um
    choices = []
    for um in (1, 2, 5, 10, 20, 50, 100, 200, 500):
        fraction = um / field_um
        if not 0.081 <= fraction <= 0.399:
            continue
        label = f"{um} µm"
        text_width = measure(label, SCALE_PT)
        for width in range(floor(available), max(0, floor(available * 0.85) - 1), -1):
            height = width * h / w
            if height < 34 or abs(height / round(height) - 1) >= 0.009:
                continue
            length = width * fraction
            quantization = abs(round(length) / length - 1)
            inline = height < 62
            needed = length + 5 + text_width if inline else max(length, text_width)
            if needed + 8 > width:
                continue
            cost = ((available - width) / available + 0.34 * abs(fraction - 0.23)
                    + 3 * quantization + (quantization >= 0.009))
            choices.append((cost, Panel(width, height, length, label, text_width, inline)))
    if not choices:
        raise ValueError("no readable scale fits this panel")
    return min(choices, key=lambda pair: pair[0])[1]


def arrange(width_cm, rows):
    """Make room for actual text advances before allocating image rectangles."""
    width = width_cm / 2.54 * DPI
    columns = [p.name for p in rows[0].planes]
    if len(columns) > 1:
        columns.append("Merge")
    n = len(columns)
    font = 6.4 if width_cm == 8.3 else 7.2
    gap = 10 if width_cm == 8.3 else 16
    margin = 14
    name_widths = [measure(row.name, font) for row in rows]
    name_limit = min(width * 0.32, width - 2 * margin - gap * n - n * 150)
    rotate = [size > name_limit for size in name_widths]
    left = margin + gap + max(font * PX * 1.25 if turn else size
                              for turn, size in zip(rotate, name_widths))
    cell = (width - left - margin - (n - 1) * gap) / n
    centers = [left + k * (cell + gap) + cell / 2 for k in range(n)]
    titles, edges = [], []
    line = round(1.5 * font * PX)
    for index, (text, center) in enumerate(zip(columns, centers)):
        half = measure(text, font) / 2
        if 2 * half > width - 2 * margin:
            raise ValueError("column title exceeds the page width")
        x = min(max(center, half + margin), width - half - margin)
        level = next((i for i, right in enumerate(edges) if x - half >= right + gap), len(edges))
        if level == len(edges):
            edges.append(0)
        edges[level] = x + half
        key = "merge" if index == n - 1 and n > 1 else str(index + 1)
        titles.append((text, x, margin + line * (0.5 + level), "chlabel-" + key))
    top = margin + line * len(edges) + 6
    layouts = []
    for row, length, turn in zip(rows, name_widths, rotate):
        h, w = row.shape
        panel = fit(row, min(cell - 1, 2880 / len(rows) * w / h))
        band = max(panel.height, length + 6 if turn else font * PX * 1.3)
        y = round(top + (band - panel.height) / 2)
        layouts.append((panel, y, turn))
        top += round(band) + gap
    return width, round(top - gap + margin), font, centers, titles, layouts


def scale(ax, panel, gray, index):
    """Place a single no-stroke rectangle and its editable label inside a corner."""
    w, h = panel.width, panel.height
    length, tw = panel.length, panel.text_width
    if panel.inline:
        bw, bh = length + 5 + tw + 6, 33
    else:
        bw, bh = max(length, tw) + 8, 47
    # Prefer the least bright corner. The translucent backing keeps a white
    # mark legible even on a saturated field, without editing image data.
    rh, rw = gray.shape
    dh, dw = max(1, round(bh / h * rh)), max(1, round(bw / w * rw))
    corners = [(True, True), (False, True), (True, False), (False, False)]

    def corner(pair):
        right, bottom = pair
        return gray[
            slice(-dh, None) if bottom else slice(dh),
            slice(-dw, None) if right else slice(dw)]

    right, bottom = min(corners, key=lambda pair: corner(pair).mean())
    pad = max(0, min(7, round(min(w, h) * 0.035), int((h - bh) / 2), int((w - bw) / 2)))
    x = w - bw - pad if right else pad
    y = h - bh - pad if bottom else pad
    if panel.inline:
        bx, by = round(x + 3), round(y + bh / 2 - 2.5)
        tx, ty = x + bw - 3 - tw / 2, y + bh / 2
    else:
        bx, by = round(x + (bw - length) / 2), round(y + bh - 9)
        tx, ty = x + bw / 2, y + 18

    def rect(x0, y0, width, height, **kwargs):
        ax.add_patch(Rectangle((x0 / w, 1 - (y0 + height) / h), width / w, height / h,
                               transform=ax.transAxes, linewidth=0, edgecolor="none",
                               **kwargs))

    # Include the pad in the contrast check. Cap the brightest background
    # under white lettering at 40% of full white, leaving dark regions intact.
    patch = gray[int(y / h * rh):int((y + bh) / h * rh) + 1,
                 int(x / w * rw):int((x + bw) / w * rw) + 1]
    peak = int(patch.max())
    if peak > 102:
        rect(x, y, bw, bh, facecolor="black", alpha=1 - 102 / peak)
    rect(bx, by, length, 5, facecolor="white", snap=True, gid=f"scalebar-{index}")
    ax.text(tx / w, 1 - ty / h, panel.label, transform=ax.transAxes, fontsize=SCALE_PT,
            color="white", ha="center", va="center", gid=f"scalelabel-{index}")
