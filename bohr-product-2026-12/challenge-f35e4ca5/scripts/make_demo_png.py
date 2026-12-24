#!/usr/bin/env python3
"""Generate small synthetic chart PNGs (stdlib only) for demos and self-tests.

Default chart (build_curve_canvas):
  * linear x-axis 0..10 (pixel x 80..470)
  * linear y-axis 0..100 (pixel y 320..40, y down)
  * red curve y = 30 + 5x + 8*sin(1.1x)
  * blue markers at x = 1,3,5,7,9 with y = 15,25,35,45,55

Usage: python -B scripts/make_demo_png.py --out /app/work/demo.png
Generated files are runtime fixtures, not part of the Skill package.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import math
import struct
import zlib
from pathlib import Path

W, H = 560, 400
LEFT, RIGHT, TOP, BOTTOM = 80, 470, 40, 320


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def write_png_rgb(path, width: int, height: int, rgb: bytes | bytearray) -> None:
    rows = bytearray()
    stride = width * 3
    for y in range(height):
        rows.append(0)
        rows.extend(rgb[y * stride:(y + 1) * stride])
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + _chunk(b"IEND", b"")
    )
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)


class Canvas:
    def __init__(self, width: int, height: int, bg=(255, 255, 255)):
        self.w, self.h = width, height
        self.rgb = bytearray(bg * (width * height))

    def put(self, x: int, y: int, color) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.rgb[i], self.rgb[i + 1], self.rgb[i + 2] = color

    def disc(self, cx: float, cy: float, radius: float, color) -> None:
        r2 = radius * radius
        for y in range(int(cy - radius) - 1, int(cy + radius) + 2):
            for x in range(int(cx - radius) - 1, int(cx + radius) + 2):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r2:
                    self.put(x, y, color)

    def rect(self, x0: int, y0: int, x1: int, y1: int, color) -> None:
        for y in range(min(y0, y1), max(y0, y1) + 1):
            for x in range(min(x0, x1), max(x0, x1) + 1):
                self.put(x, y, color)

    def hline(self, y: int, x0: int, x1: int, color, width: int = 1) -> None:
        for dy in range(width):
            for x in range(x0, x1 + 1):
                self.put(x, y + dy, color)

    def vline(self, x: int, y0: int, y1: int, color, width: int = 1) -> None:
        for dx in range(width):
            for y in range(y0, y1 + 1):
                self.put(x + dx, y, color)


def y_to_px(v: float) -> float:
    return BOTTOM - (v / 100.0) * (BOTTOM - TOP)


def x_to_px(v: float) -> float:
    return LEFT + (v / 10.0) * (RIGHT - LEFT)


def build_curve_canvas() -> Canvas:
    c = Canvas(W, H)
    grid = (225, 225, 225)
    axis = (60, 60, 60)
    for i in range(1, 5):
        c.hline(int(y_to_px(i * 20)), LEFT, RIGHT, grid)
    c.hline(BOTTOM, LEFT, RIGHT, axis, 2)
    c.vline(LEFT, TOP, BOTTOM, axis, 2)
    red = (214, 39, 40)
    for px in range(LEFT, RIGHT + 1):
        x = (px - LEFT) / (RIGHT - LEFT) * 10.0
        y = 30.0 + 5.0 * x + 8.0 * math.sin(1.1 * x)
        c.disc(px, y_to_px(y), 1.6, red)
    blue = (31, 119, 180)
    for x, y in ((1, 15), (3, 25), (5, 35), (7, 45), (9, 55)):
        c.disc(x_to_px(x), y_to_px(y), 5, blue)
    return c


def build_spectrum_canvas() -> Canvas:
    """Synthetic linear-x (400..700 nm), linear-y (0..1.0 a.u.) spectrum with 2 Gaussian peaks."""
    c = Canvas(W, H)
    axis = (50, 50, 50)
    c.hline(BOTTOM, LEFT, RIGHT, axis, 2)
    c.vline(LEFT, TOP, BOTTOM, axis, 2)
    green = (44, 160, 44)
    for px in range(LEFT, RIGHT + 1):
        wl = 400.0 + (px - LEFT) / (RIGHT - LEFT) * 300.0
        y = 0.08 + 0.72 * math.exp(-0.5 * ((wl - 520.0) / 14.0) ** 2) + 0.40 * math.exp(-0.5 * ((wl - 615.0) / 10.0) ** 2)
        py = BOTTOM - y * (BOTTOM - TOP)
        c.disc(px, py, 1.5, green)
    return c


def build_microscopy_canvas() -> Canvas:
    """Synthetic microscopy image with a 100 px white/dark scale bar (= 50 um) and two discs."""
    c = Canvas(400, 300, bg=(220, 220, 220))
    c.disc(140, 120, 20, (40, 40, 40))   # diameter ~ 40 px = 20 um
    c.disc(260, 150, 10, (40, 40, 40))   # diameter ~ 20 px = 10 um
    # Scale bar at bottom-right: x=260..360 (100 px), y=270..274
    c.rect(260, 270, 360, 274, (20, 20, 20))
    return c


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Generate demo synthetic chart PNG")
    p.add_argument("--out", required=True)
    p.add_argument("--kind", choices=["curve", "spectrum", "microscopy"], default="curve")
    args = p.parse_args(argv)
    if args.kind == "spectrum":
        c = build_spectrum_canvas()
    elif args.kind == "microscopy":
        c = build_microscopy_canvas()
    else:
        c = build_curve_canvas()
    write_png_rgb(args.out, c.w, c.h, c.rgb)
    print(f"wrote {args.out} ({c.w}x{c.h}, kind={args.kind})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
