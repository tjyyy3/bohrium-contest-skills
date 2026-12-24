#!/usr/bin/env python3
"""chart_tool.py - offline scientific-chart digitisation, measurement, and verification helper.

Pure standard library for PNG (8-bit, non-interlaced); optional Pillow fallback for
other image formats (and 16-bit/interlaced PNGs when Pillow is installed). Commands:

  inspect   --image IMG
  crop      --image IMG --box L,T,R,B --out CROP.png [--scale 2] [--grid 50]
  calibrate --spec CALIB_SPEC.json
  extract   --spec EXTRACT_SPEC.json [--out OUT.json] [--csv OUT.csv]
  measure   --spec MEASURE_SPEC.json [--out OUT.json]
  project   --calib CALIB.json [--x PX] [--y PY] [--px2 PX2] [--py2 PY2] [--axis x|y]
  verify    --result result.json [--case case.json]

All outputs are JSON on stdout unless --out is given. Coordinates are pixels of
the original image: origin top-left, x right, y down. Data mapping per axis:

  linear: value = slope * px + intercept
  log10 : value = 10 ** (slope * px + intercept)

Calibration is fitted from >= 2 (pixel, value) pairs supplied by the caller, so
the Agent must read axis tick positions; this tool never guesses ticks.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import json
import math
import struct
import zlib
from collections import Counter, deque
from pathlib import Path

SCHEMA_VERSION = "1.1"


class ChartToolError(Exception):
    """User-facing error; CLI prints message and exits 2."""


# ----------------------------------------------------------------------------
# Image loading & writing (PNG via stdlib; optional Pillow fallback)
# ----------------------------------------------------------------------------
def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgb(path: Path) -> tuple[int, int, bytearray]:
    """Decode an 8-bit non-interlaced PNG into (width, height, rgb bytearray).

    Color types 0 (gray), 2 (RGB), 3 (palette), 4 (gray+alpha), 6 (RGBA) are
    supported. Alpha and tRNS are composited on white. 16-bit and interlaced
    PNGs raise ChartToolError with an actionable message.
    """
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ChartToolError(f"not a PNG file: {path}")
    pos = 8
    width = height = bit_depth = color_type = interlace = None
    palette = None
    trns = None
    idat = bytearray()
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        if pos + 12 + length > len(data):
            raise ChartToolError(f"truncated PNG chunk in {path}")
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            if len(chunk) < 13:
                raise ChartToolError(f"invalid IHDR chunk in {path}")
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                ">IIBBBBB", chunk[:13]
            )
        elif ctype == b"PLTE":
            palette = chunk
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if width is None or height is None:
        raise ChartToolError(f"PNG missing IHDR: {path}")
    if width <= 0 or height <= 0:
        raise ChartToolError(f"invalid PNG dimensions {width}x{height}: {path}")
    if bit_depth != 8:
        raise ChartToolError(
            f"unsupported PNG bit depth {bit_depth} (only 8-bit). "
            "Convert with: python -c \"from PIL import Image; Image.open(p).convert('RGB').save(o)\""
        )
    if interlace != 0:
        raise ChartToolError(
            "unsupported interlaced PNG. Re-save as non-interlaced RGB PNG "
            "(e.g. Pillow Image.save without interlace, or screenshot/export)."
        )
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ChartToolError(f"unsupported PNG color type {color_type}")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise ChartToolError(f"corrupt PNG IDAT stream in {path}: {exc}")
    stride = width * channels
    expected = (stride + 1) * height
    if len(raw) < expected:
        raise ChartToolError(f"PNG data truncated ({len(raw)} < {expected} bytes)")
    rgb = bytearray(width * height * 3)
    prev = bytearray(stride)
    offset = 0
    out = 0
    trns_rgb = None
    trns_gray = None
    if trns is not None:
        if color_type == 0 and len(trns) >= 2:
            trns_gray = struct.unpack(">H", trns[:2])[0] & 0xFF
        elif color_type == 2 and len(trns) >= 6:
            trns_rgb = tuple(v & 0xFF for v in struct.unpack(">HHH", trns[:6]))
    for _y in range(height):
        ftype = raw[offset]
        offset += 1
        line = bytearray(raw[offset:offset + stride])
        offset += stride
        if ftype == 1:
            for x in range(channels, stride):
                line[x] = (line[x] + line[x - channels]) & 0xFF
        elif ftype == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif ftype == 3:
            for x in range(stride):
                a = line[x - channels] if x >= channels else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:
            for x in range(stride):
                a = line[x - channels] if x >= channels else 0
                b = prev[x]
                c = prev[x - channels] if x >= channels else 0
                line[x] = (line[x] + _paeth(a, b, c)) & 0xFF
        elif ftype != 0:
            raise ChartToolError(f"invalid PNG filter type {ftype}")
        prev = line
        if color_type == 2:
            if trns_rgb is None:
                rgb[out:out + stride] = line[0:stride]
                out += stride
            else:
                for x in range(0, stride, 3):
                    r, g, b = line[x], line[x + 1], line[x + 2]
                    if (r, g, b) == trns_rgb:
                        r = g = b = 255
                    rgb[out] = r
                    rgb[out + 1] = g
                    rgb[out + 2] = b
                    out += 3
        elif color_type == 6:
            for x in range(0, stride, 4):
                r, g, b, a = line[x], line[x + 1], line[x + 2], line[x + 3]
                if a != 255:
                    r = (r * a + 255 * (255 - a)) // 255
                    g = (g * a + 255 * (255 - a)) // 255
                    b = (b * a + 255 * (255 - a)) // 255
                rgb[out] = r
                rgb[out + 1] = g
                rgb[out + 2] = b
                out += 3
        elif color_type == 0:
            for x in range(stride):
                g = 255 if (trns_gray is not None and line[x] == trns_gray) else line[x]
                rgb[out] = g
                rgb[out + 1] = g
                rgb[out + 2] = g
                out += 3
        elif color_type == 4:
            for x in range(0, stride, 2):
                g, a = line[x], line[x + 1]
                if a != 255:
                    g = (g * a + 255 * (255 - a)) // 255
                rgb[out] = g
                rgb[out + 1] = g
                rgb[out + 2] = g
                out += 3
        else:  # palette
            if palette is None:
                raise ChartToolError("palette PNG without PLTE chunk")
            for x in range(stride):
                pidx = line[x]
                idx = pidx * 3
                if idx + 2 >= len(palette):
                    raise ChartToolError(f"palette index {pidx} out of bounds in {path}")
                r, g, b = palette[idx], palette[idx + 1], palette[idx + 2]
                if trns is not None and pidx < len(trns):
                    a = trns[pidx]
                    if a != 255:
                        r = (r * a + 255 * (255 - a)) // 255
                        g = (g * a + 255 * (255 - a)) // 255
                        b = (b * a + 255 * (255 - a)) // 255
                rgb[out] = r
                rgb[out + 1] = g
                rgb[out + 2] = b
                out += 3
    return width, height, rgb


def encode_png_rgb(path: Path, width: int, height: int, rgb: bytes | bytearray) -> None:
    """Write an 8-bit non-interlaced RGB PNG using stdlib only."""
    def _chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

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
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def load_image_rgb(path: Path) -> tuple[int, int, bytearray, str]:
    """Load an image into (width, height, rgb bytearray, decode_backend)."""
    if not path.exists():
        raise ChartToolError(f"image not found: {path}")
    try:
        w, h, rgb = decode_png_rgb(path)
        return w, h, rgb, "PNG-8bit-noninterlaced"
    except ChartToolError as exc:
        msg = str(exc)
        can_try_pillow = any(
            marker in msg
            for marker in (
                "not a PNG file",
                "unsupported PNG bit depth",
                "unsupported interlaced PNG",
                "unsupported PNG color type",
            )
        )
        if not can_try_pillow:
            raise
        try:
            from PIL import Image  # type: ignore
        except Exception:
            raise ChartToolError(
                f"{msg}; Pillow is unavailable for this format. "
                "Convert the image to non-interlaced 8-bit RGB PNG first."
            )
        try:
            with Image.open(path) as im:
                if im.mode in ("RGBA", "LA", "PA"):
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    rgba = im.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[3])
                    im = bg
                else:
                    im = im.convert("RGB")
                w, h = im.size
                rgb = bytearray(im.tobytes())
        except Exception as exc2:
            raise ChartToolError(f"cannot decode image {path}: {exc2}")
        return w, h, rgb, "via-Pillow"


def pixel_at(rgb: bytearray, width: int, height: int, x: int, y: int):
    if x < 0 or y < 0 or x >= width or y >= height:
        return None
    i = (y * width + x) * 3
    return rgb[i], rgb[i + 1], rgb[i + 2]


def color_distance(c1, c2) -> float:
    return math.sqrt(sum((int(a) - int(b)) ** 2 for a, b in zip(c1, c2)))


# Tiny 3x5 bitmap font for pixel coordinate labels on diagnostic crop grids
_FONT_3X5 = {
    "0": ["111", "101", "101", "101", "111"],
    "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"],
    "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"],
    "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"],
    "7": ["111", "001", "001", "010", "010"],
    "8": ["111", "101", "111", "101", "111"],
    "9": ["111", "101", "111", "001", "111"],
    "-": ["000", "000", "111", "000", "000"],
}


def _draw_text_3x5(rgb: bytearray, w: int, h: int, x0: int, y0: int, text: str, fg=(20, 20, 20), bg=(255, 255, 230)) -> None:
    tw = len(text) * 4 + 1
    th = 7
    for dy in range(th):
        yy = y0 + dy
        if 0 <= yy < h:
            for dx in range(tw):
                xx = x0 + dx
                if 0 <= xx < w:
                    i = (yy * w + xx) * 3
                    rgb[i], rgb[i + 1], rgb[i + 2] = bg
    cx = x0 + 1
    cy = y0 + 1
    for ch in text:
        glyph = _FONT_3X5.get(ch)
        if glyph:
            for r, row in enumerate(glyph):
                for c, bit in enumerate(row):
                    if bit == "1":
                        xx, yy = cx + c, cy + r
                        if 0 <= xx < w and 0 <= yy < h:
                            i = (yy * w + xx) * 3
                            rgb[i], rgb[i + 1], rgb[i + 2] = fg
        cx += 4


# ----------------------------------------------------------------------------
# Calibration
# ----------------------------------------------------------------------------
def _fit_axis(axis_name: str, spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ChartToolError(f"axis '{axis_name}' spec must be an object")
    axis_type = str(spec.get("type", "linear")).lower()
    if axis_type in ("log", "log10", "logarithmic"):
        axis_type = "log10"
    elif axis_type in ("linear", "lin"):
        axis_type = "linear"
    else:
        raise ChartToolError(
            f"axis '{axis_name}': unsupported type {spec.get('type')!r}; use linear or log10"
        )
    points = spec.get("points")
    if not isinstance(points, list) or len(points) < 2:
        raise ChartToolError(
            f"axis '{axis_name}' needs at least 2 [pixel, value] points"
        )
    usable = []
    for p in points:
        if not (isinstance(p, (list, tuple)) and len(p) == 2):
            raise ChartToolError(f"axis '{axis_name}': bad point {p!r}; expected [pixel, value]")
        try:
            px, val = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            raise ChartToolError(f"axis '{axis_name}': non-numeric point {p!r}")
        if not (math.isfinite(px) and math.isfinite(val)):
            raise ChartToolError(f"axis '{axis_name}': non-finite point {p!r}")
        if axis_type == "log10" and val <= 0:
            raise ChartToolError(
                f"axis '{axis_name}': log10 axis needs strictly positive tick values, got {val}"
            )
        usable.append((px, val))
    xs = [p[0] for p in usable]
    if max(xs) - min(xs) < 1e-12:
        raise ChartToolError(f"axis '{axis_name}': pixel positions must differ")
    ts = [math.log10(p[1]) if axis_type == "log10" else p[1] for p in usable]
    n = len(xs)
    mx = sum(xs) / n
    mt = sum(ts) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        raise ChartToolError(f"axis '{axis_name}': degenerate calibration points")
    slope = sum((x - mx) * (t - mt) for x, t in zip(xs, ts)) / denom
    intercept = mt - slope * mx
    if abs(slope) < 1e-15:
        raise ChartToolError(f"axis '{axis_name}': zero slope (all tick values identical)")

    # Residuals in both axis-fit space (t) and back-transformed data units
    residuals_axis = []
    residuals_data = []
    for x, t in zip(xs, ts):
        fitted_t = slope * x + intercept
        residuals_axis.append(t - fitted_t)
        if axis_type == "log10":
            residuals_data.append(10 ** t - 10 ** fitted_t)
        else:
            residuals_data.append(t - fitted_t)
    rms_axis = math.sqrt(sum(r * r for r in residuals_axis) / len(residuals_axis))
    rms_data = math.sqrt(sum(r * r for r in residuals_data) / len(residuals_data))
    max_abs_data = max(abs(r) for r in residuals_data)
    ts_span = max(ts) - min(ts)

    # Check strict monotonicity when sorted by pixel
    ordered = sorted(zip(xs, [p[1] for p in usable]), key=lambda kv: kv[0])
    diffs = [ordered[i + 1][1] - ordered[i][1] for i in range(len(ordered) - 1)]
    non_monotonic = not (all(d > 0 for d in diffs) or all(d < 0 for d in diffs))

    warnings = []
    if non_monotonic:
        warnings.append(
            "tick values are not monotonic with pixel position; check for swapped/misread ticks"
        )
    if len(usable) > 2 and rms_axis > max(1e-6, 0.02 * ts_span):
        warnings.append(
            "calibration residuals large: tick points may be mis-assigned or axis is not "
            "linear/log10; re-check tick pixels and values"
        )

    result = {
        "type": axis_type,
        "unit": spec.get("unit", ""),
        "label": spec.get("label", ""),
        "n_points": n,
        "slope": slope,
        "intercept": intercept,
        "direction": "increasing_with_px" if slope > 0 else "decreasing_with_px",
        "rms_residual_data_units": rms_data,
        "rms_residual_axis_units": rms_axis,
        "max_abs_residual_data_units": max_abs_data,
        "points_used": [[p[0], p[1]] for p in usable],
        "valid_pixel_positions": all(math.isfinite(x) for x in xs),
    }
    if axis_type == "linear":
        result["resolution_per_px"] = abs(slope)
    else:
        result["decades_per_px"] = abs(slope)
        result["factor_per_px"] = 10 ** abs(slope)
    if warnings:
        result["warning"] = "; ".join(warnings)
        result["warnings"] = warnings
    return result


def fit_axes(axes_spec: dict) -> dict:
    if not isinstance(axes_spec, dict):
        raise ChartToolError("axes spec must be an object {x:{...}, y:{...}}")
    out = {}
    for name in ("x", "y"):
        if name not in axes_spec:
            raise ChartToolError(f"axes spec missing '{name}'")
        out[name] = _fit_axis(name, axes_spec[name])
    return out


def px_to_value(axis_fit: dict, px: float) -> float:
    t = axis_fit["slope"] * float(px) + axis_fit["intercept"]
    return 10 ** t if axis_fit["type"] == "log10" else t


def px_interval_bounds(axis_fit: dict, px: float, half_px: float = 1.0) -> tuple[float, float]:
    """Return (low, high) data bounds for px +/- half_px (handles reversed & log10 axes)."""
    v1 = px_to_value(axis_fit, float(px) - half_px)
    v2 = px_to_value(axis_fit, float(px) + half_px)
    return (min(v1, v2), max(v1, v2))


def load_calibration(spec: dict) -> dict:
    if "calibration" in spec and isinstance(spec["calibration"], dict):
        calib = spec["calibration"]
    elif "calibration_file" in spec:
        p = Path(spec["calibration_file"])
        if not p.exists():
            raise ChartToolError(f"calibration_file not found: {p}")
        calib = json.loads(p.read_text(encoding="utf-8"))
    elif "axes" in spec:
        calib = {"axes": spec["axes"]}
    else:
        raise ChartToolError(
            "spec needs 'calibration' (object with axes), 'calibration_file' or 'axes'"
        )
    if "axes" in calib:
        axes = calib["axes"]
        if isinstance(axes, dict) and all(
            isinstance(axes.get(k), dict) and "slope" in axes[k] for k in ("x", "y")
        ):
            return axes
        return fit_axes(axes)
    if all(isinstance(calib.get(k), dict) and "slope" in calib[k] for k in ("x", "y")):
        return calib
    return fit_axes(calib)


# ----------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------
def inspect_image_data(path: Path) -> dict:
    width, height, rgb, fmt = load_image_rgb(path)
    counts = Counter()
    buckets = {}  # (rq, gq, bq) -> [count, sum_r, sum_g, sum_b, min_x, min_y, max_x, max_y]
    dark_rows = [0] * height
    dark_cols = [0] * width
    for y in range(height):
        base = y * width * 3
        for x in range(width):
            i = base + x * 3
            r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
            counts[(r, g, b)] += 1
            if max(r, g, b) < 110:
                dark_rows[y] += 1
                dark_cols[x] += 1
            if not (r > 242 and g > 242 and b > 242):
                key = (r >> 4, g >> 4, b >> 4)
                entry = buckets.get(key)
                if entry is None:
                    buckets[key] = [1, r, g, b, x, y, x, y]
                else:
                    entry[0] += 1
                    entry[1] += r
                    entry[2] += g
                    entry[3] += b
                    if x < entry[4]:
                        entry[4] = x
                    if y < entry[5]:
                        entry[5] = y
                    if x > entry[6]:
                        entry[6] = x
                    if y > entry[7]:
                        entry[7] = y

    total = width * height
    top_colors = [
        {"rgb": list(c), "count": n, "fraction": round(n / total, 5)}
        for c, n in counts.most_common(15)
    ]
    saturated = [
        {"rgb": list(c), "count": n}
        for c, n in counts.most_common()
        if (max(c) - min(c)) >= 40 and n >= max(3, total // 20000)
    ][:12]

    min_cluster_px = max(5, total // 15000)
    clusters = []
    for _key, (cnt, sr, sg, sb, x0, y0, x1, y1) in buckets.items():
        if cnt < min_cluster_px:
            continue
        mr, mg, mb = round(sr / cnt), round(sg / cnt), round(sb / cnt)
        is_sat = (max(mr, mg, mb) - min(mr, mg, mb)) >= 35
        clusters.append({
            "mean_rgb": [mr, mg, mb],
            "count": cnt,
            "fraction": round(cnt / total, 5),
            "is_saturated": is_sat,
            "bbox_px": [x0, y0, x1, y1],
        })
    clusters.sort(key=lambda c: (not c["is_saturated"], -c["count"]))

    row_candidates = sorted(
        [y for y in range(height) if dark_rows[y] >= 0.45 * width],
        key=lambda y: -dark_rows[y],
    )[:12]
    col_candidates = sorted(
        [x for x in range(width) if dark_cols[x] >= 0.45 * height],
        key=lambda x: -dark_cols[x],
    )[:12]

    candidate_plot_box = None
    if row_candidates and col_candidates:
        candidate_plot_box = {
            "left_candidate": min(col_candidates),
            "right_candidate": max(col_candidates),
            "top_candidate": min(row_candidates),
            "bottom_candidate": max(row_candidates),
            "note": "Heuristic dark-line span only; confirm visually against actual axis ticks.",
        }

    return {
        "tool": "chart_tool.py inspect",
        "schema_version": SCHEMA_VERSION,
        "image": str(path),
        "format": fmt,
        "width": width,
        "height": height,
        "top_colors": top_colors,
        "saturated_colors": saturated,
        "color_clusters": clusters[:16],
        "dark_row_candidates": row_candidates,
        "dark_col_candidates": col_candidates,
        "candidate_plot_box": candidate_plot_box,
        "hints": [
            "Pixel origin is top-left; y grows downward.",
            "Dark full-width rows are candidate x-axis/frame lines; dark full-height columns are candidate y-axis/frame lines.",
            "color_clusters aggregates anti-aliased/compressed colors (16-step RGB bins); use mean_rgb when tolerance extraction is needed.",
            "Read tick label values from the image yourself; this tool does not OCR.",
        ],
        "note": "Saturated colors/clusters are candidates for series/lines/markers; verify by cropping/zooming.",
    }


def cmd_inspect(args):
    return inspect_image_data(Path(args.image))


def cmd_crop(args):
    src = Path(args.image)
    w, h, rgb, _fmt = load_image_rgb(src)
    parts = [p.strip() for p in args.box.split(",")]
    if len(parts) != 4:
        raise ChartToolError("--box must be L,T,R,B (4 integers)")
    try:
        left, top, right, bottom = (int(p) for p in parts)
    except ValueError:
        raise ChartToolError(f"invalid --box integers: {args.box!r}")
    left = max(0, min(left, w - 1))
    right = max(left, min(right, w - 1))
    top = max(0, min(top, h - 1))
    bottom = max(top, min(bottom, h - 1))
    cw = right - left + 1
    ch = bottom - top + 1
    if cw < 2 or ch < 2:
        raise ChartToolError("crop box is too small or outside image")
    scale = max(1, int(args.scale))
    out_w = cw * scale
    out_h = ch * scale
    out_rgb = bytearray(out_w * out_h * 3)
    for dy in range(ch):
        src_row_start = ((top + dy) * w + left) * 3
        row_slice = rgb[src_row_start:src_row_start + cw * 3]
        if scale == 1:
            for sy_off in range(1):
                dst_start = (dy * out_w) * 3
                out_rgb[dst_start:dst_start + cw * 3] = row_slice
        else:
            expanded = bytearray(out_w * 3)
            for dx in range(cw):
                r, g, b = row_slice[dx * 3], row_slice[dx * 3 + 1], row_slice[dx * 3 + 2]
                for sx in range(scale):
                    di = (dx * scale + sx) * 3
                    expanded[di], expanded[di + 1], expanded[di + 2] = r, g, b
            for sy in range(scale):
                dst_start = ((dy * scale + sy) * out_w) * 3
                out_rgb[dst_start:dst_start + out_w * 3] = expanded

    grid_step = int(args.grid) if args.grid else 0
    if grid_step > 0:
        grid_color = (220, 80, 200)
        # vertical grid lines aligned to original image pixel coordinates
        first_x = ((left + grid_step - 1) // grid_step) * grid_step
        for ox in range(first_x, right + 1, grid_step):
            gx = (ox - left) * scale
            if 0 <= gx < out_w:
                for gy in range(0, out_h, 2):
                    i = (gy * out_w + gx) * 3
                    out_rgb[i], out_rgb[i + 1], out_rgb[i + 2] = grid_color
                _draw_text_3x5(out_rgb, out_w, out_h, min(gx + 2, max(0, out_w - 20)), 2, str(ox))
        # horizontal grid lines aligned to original image pixel coordinates
        first_y = ((top + grid_step - 1) // grid_step) * grid_step
        for oy in range(first_y, bottom + 1, grid_step):
            gy = (oy - top) * scale
            if 0 <= gy < out_h:
                for gx in range(0, out_w, 2):
                    i = (gy * out_w + gx) * 3
                    out_rgb[i], out_rgb[i + 1], out_rgb[i + 2] = grid_color
                _draw_text_3x5(out_rgb, out_w, out_h, 2, min(gy + 2, max(0, out_h - 8)), str(oy))

    out_path = Path(args.out)
    encode_png_rgb(out_path, out_w, out_h, out_rgb)
    return {
        "tool": "chart_tool.py crop",
        "schema_version": SCHEMA_VERSION,
        "source_image": str(src),
        "crop_box_original_px": {"left": left, "top": top, "right": right, "bottom": bottom},
        "scale": scale,
        "grid_step_original_px": grid_step,
        "output_image": str(out_path),
        "output_size": {"width": out_w, "height": out_h},
    }


def cmd_calibrate(args):
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChartToolError(f"spec not found: {args.spec}")
    except json.JSONDecodeError as exc:
        raise ChartToolError(f"spec is not valid JSON: {exc}")
    axes = fit_axes(spec.get("axes", spec))
    result = {
        "tool": "chart_tool.py calibrate",
        "schema_version": SCHEMA_VERSION,
        "axes": axes,
        "mapping": {
            "linear": "value = slope * px + intercept",
            "log10": "value = 10 ** (slope * px + intercept)",
        },
        "warnings": [a["warning"] for a in axes.values() if "warning" in a],
    }
    return result


def _region_from_spec(spec: dict, calib: dict, width: int, height: int) -> dict:
    region = spec.get("plot_region")
    if isinstance(region, dict):
        try:
            left = int(region.get("left", region.get("x0")))
            right = int(region.get("right", region.get("x1")))
            top = int(region.get("top", region.get("y0")))
            bottom = int(region.get("bottom", region.get("y1")))
        except (TypeError, ValueError):
            raise ChartToolError("plot_region needs numeric left/right/top/bottom")
        source = "spec.plot_region"
    else:
        xs = [p[0] for p in calib["x"]["points_used"]]
        ys = [p[0] for p in calib["y"]["points_used"]]
        left, right = int(round(min(xs))), int(round(max(xs)))
        top, bottom = int(round(min(ys))), int(round(max(ys)))
        source = "auto_from_axis_points"
    left = max(0, min(left, right))
    right = min(width - 1, max(left, right))
    top = max(0, min(top, bottom))
    bottom = min(height - 1, max(top, bottom))
    if right - left < 1 or bottom - top < 1:
        raise ChartToolError("plot_region is empty or outside the image")
    return {"left": left, "top": top, "right": right, "bottom": bottom, "source": source}


def _mask_at(rgb: bytearray, width: int, x: int, y: int, target: tuple[int, int, int], tol2: float) -> bool:
    i = (y * width + x) * 3
    r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
    return ((r - target[0]) ** 2 + (g - target[1]) ** 2 + (b - target[2]) ** 2) <= tol2


def _cluster_y_runs(ys: list[int], max_gap: int = 2) -> list[list[int]]:
    if not ys:
        return []
    clusters = [[ys[0]]]
    for y in ys[1:]:
        if y - clusters[-1][-1] <= max_gap:
            clusters[-1].append(y)
        else:
            clusters.append([y])
    return clusters


def _median_sorted(vals: list[int]) -> float:
    mid = len(vals) // 2
    return float(vals[mid]) if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _detect_local_peaks(points: list[dict], min_prominence: float = 0.0, baseline: float | None = None) -> list[dict]:
    if len(points) < 3:
        return []
    ys = [p["y"] for p in points]
    y_span = max(ys) - min(ys)
    prom_thresh = min_prominence if min_prominence > 0 else 0.05 * y_span
    peaks = []
    for i in range(1, len(points) - 1):
        yi = ys[i]
        if yi >= ys[i - 1] and yi >= ys[i + 1] and (yi > ys[i - 1] or yi > ys[i + 1]):
            left_min = min(ys[max(0, i - 15):i])
            right_min = min(ys[i + 1:min(len(ys), i + 16)])
            prom = yi - max(left_min, right_min)
            if prom >= prom_thresh:
                entry = {
                    "px": points[i]["px"],
                    "py": points[i]["py"],
                    "x": points[i]["x"],
                    "y": yi,
                    "prominence": prom,
                }
                if baseline is not None:
                    entry["height_above_baseline"] = yi - baseline
                peaks.append(entry)
    peaks.sort(key=lambda p: -p["prominence"])
    return peaks[:10]


def _extract_curve(rgb: bytearray, width: int, series_spec: dict, region: dict, x_axis: dict, y_axis: dict) -> dict:
    color = series_spec.get("color")
    if not (isinstance(color, list) and len(color) == 3):
        raise ChartToolError(f"series {series_spec.get('name')!r}: color must be [r,g,b]")
    target = (int(color[0]), int(color[1]), int(color[2]))
    tol = float(series_spec.get("tolerance", 60))
    tol2 = tol * tol
    min_pix = int(series_spec.get("min_pixels_per_column", 1))
    step = max(1, int(series_spec.get("x_step", 1)))
    min_cover = float(series_spec.get("min_series_coverage", 0.0))
    points = []
    empty_columns = 0
    multi_cluster_columns = 0
    prev_py = None
    for px in range(region["left"], region["right"] + 1, step):
        ys = [
            y for y in range(region["top"], region["bottom"] + 1)
            if _mask_at(rgb, width, px, y, target, tol2)
        ]
        if len(ys) >= min_pix:
            clusters = _cluster_y_runs(ys, max_gap=2)
            if len(clusters) > 1:
                multi_cluster_columns += 1
                if prev_py is not None:
                    chosen = min(clusters, key=lambda c: abs(_median_sorted(c) - prev_py))
                else:
                    chosen = max(clusters, key=len)
            else:
                chosen = clusters[0]
            py = _median_sorted(chosen)
            prev_py = py
            y_span_px = chosen[-1] - chosen[0] + 1
            half_px = max(0.5, y_span_px / 2.0)
            y_val = px_to_value(y_axis, py)
            y_lo, y_hi = px_interval_bounds(y_axis, py, half_px)
            points.append({
                "px": px,
                "py": round(py, 3),
                "x": px_to_value(x_axis, px),
                "y": y_val,
                "y_span_px": y_span_px,
                "y_err_low": y_lo,
                "y_err_high": y_hi,
                "n_clusters_in_col": len(clusters),
            })
        else:
            empty_columns += 1

    columns = (region["right"] - region["left"]) // step + 1
    coverage = len(points) / columns if columns else 0.0
    warnings = []
    if min_cover and coverage < min_cover:
        warnings.append(
            f"series coverage {coverage:.2f} below min_series_coverage {min_cover}; "
            "color mask may be too strict or region wrong"
        )
    if not points:
        warnings.append(
            "no pixels matched this color inside plot_region; check color/tolerance/region"
        )
    if points and multi_cluster_columns > max(3, int(0.05 * len(points))):
        warnings.append(
            f"{multi_cluster_columns} columns had multiple disconnected vertical color clusters; "
            "overlapping curves, gridlines, or legend/annotations may be present inside plot_region"
        )

    segments = []
    if points:
        current = [points[0]]
        for p in points[1:]:
            if p["px"] - current[-1]["px"] > max(2, step * 3):
                segments.append(current)
                current = [p]
            else:
                current.append(p)
        segments.append(current)

    summary = None
    if points:
        ys_val = [p["y"] for p in points]
        xs_val = [p["x"] for p in points]
        ys_sorted = sorted(ys_val)
        mid = len(ys_sorted) // 2
        y_med = ys_sorted[mid] if len(ys_sorted) % 2 else (ys_sorted[mid - 1] + ys_sorted[mid]) / 2.0
        summary = {
            "x_min": min(xs_val),
            "x_max": max(xs_val),
            "y_min": min(ys_val),
            "y_max": max(ys_val),
            "y_mean": sum(ys_val) / len(ys_val),
            "y_median": y_med,
            "y_at_first_point": points[0]["y"],
            "y_at_last_point": points[-1]["y"],
            "local_peaks": _detect_local_peaks(points),
        }

    return {
        "name": series_spec.get("name", "series"),
        "mode": "curve",
        "color": color,
        "tolerance": tol,
        "n_points": len(points),
        "coverage": round(coverage, 4),
        "gaps_columns": empty_columns,
        "multi_cluster_columns": multi_cluster_columns,
        "summary": summary,
        "points": points,
        "segments": segments,
        "warnings": warnings,
    }


def _extract_markers(rgb: bytearray, width: int, series_spec: dict, region: dict, x_axis: dict, y_axis: dict) -> dict:
    color = series_spec.get("color")
    if not (isinstance(color, list) and len(color) == 3):
        raise ChartToolError(f"series {series_spec.get('name')!r}: color must be [r,g,b]")
    target = (int(color[0]), int(color[1]), int(color[2]))
    tol = float(series_spec.get("tolerance", 60))
    tol2 = tol * tol
    min_area = int(series_spec.get("min_component_area", 4))
    left, right = region["left"], region["right"]
    top, bottom = region["top"], region["bottom"]
    w = right - left + 1
    h = bottom - top + 1
    mask = bytearray(w * h)
    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            if _mask_at(rgb, width, x, y, target, tol2):
                mask[(y - top) * w + (x - left)] = 1
    seen = bytearray(w * h)
    components = []
    for y0 in range(h):
        for x0 in range(w):
            if not mask[y0 * w + x0] or seen[y0 * w + x0]:
                continue
            q = deque([(x0, y0)])
            seen[y0 * w + x0] = 1
            sx = sy = n = 0
            minx = maxx = x0
            miny = maxy = y0
            while q:
                cx, cy = q.popleft()
                sx += cx
                sy += cy
                n += 1
                minx = min(minx, cx)
                maxx = max(maxx, cx)
                miny = min(miny, cy)
                maxy = max(maxy, cy)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        idx = ny * w + nx
                        if mask[idx] and not seen[idx]:
                            seen[idx] = 1
                            q.append((nx, ny))
            if n >= min_area:
                cx = sx / n
                cy = sy / n
                px = left + cx
                py = top + cy
                x_lo, x_hi = px_interval_bounds(x_axis, px, 0.5)
                y_lo, y_hi = px_interval_bounds(y_axis, py, 0.5)
                components.append({
                    "area": n,
                    "bbox_px": [left + minx, top + miny, left + maxx, top + maxy],
                    "px": round(px, 3),
                    "py": round(py, 3),
                    "x": px_to_value(x_axis, px),
                    "y": px_to_value(y_axis, py),
                    "x_bounds_pm_half_px": [x_lo, x_hi],
                    "y_bounds_pm_half_px": [y_lo, y_hi],
                })
    components.sort(key=lambda c: (c["px"], c["py"]))
    warnings = []
    if not components:
        warnings.append(
            "no marker components found; check color/tolerance/region/min_component_area"
        )
    return {
        "name": series_spec.get("name", "series"),
        "mode": "markers",
        "color": color,
        "tolerance": tol,
        "min_component_area": min_area,
        "n_points": len(components),
        "points": components,
        "warnings": warnings,
    }


def _write_extract_csv(csv_path: Path, series_results: list[dict]) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["series", "mode", "px", "py", "x", "y", "y_err_low", "y_err_high"])
        for s in series_results:
            for pt in s.get("points", []):
                y_lo = pt.get("y_err_low")
                y_hi = pt.get("y_err_high")
                if y_lo is None and "y_bounds_pm_half_px" in pt:
                    y_lo, y_hi = pt["y_bounds_pm_half_px"]
                writer.writerow([
                    s.get("name", ""),
                    s.get("mode", ""),
                    pt.get("px", ""),
                    pt.get("py", ""),
                    pt.get("x", ""),
                    pt.get("y", ""),
                    "" if y_lo is None else y_lo,
                    "" if y_hi is None else y_hi,
                ])


def cmd_extract(args):
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChartToolError(f"spec not found: {args.spec}")
    except json.JSONDecodeError as exc:
        raise ChartToolError(f"spec is not valid JSON: {exc}")
    image_path = Path(spec.get("image", ""))
    if not str(spec.get("image", "")).strip():
        raise ChartToolError("spec needs 'image'")
    if not image_path.is_absolute() and not image_path.exists():
        alt = Path(args.spec).resolve().parent / image_path
        if alt.exists():
            image_path = alt
    width, height, rgb, _fmt = load_image_rgb(image_path)
    calib = load_calibration(spec)
    region = _region_from_spec(spec, calib, width, height)
    series_specs = spec.get("series")
    if not isinstance(series_specs, list) or not series_specs:
        raise ChartToolError("spec needs a non-empty 'series' list")
    results = []
    for s in series_specs:
        mode = str(s.get("mode", "curve")).lower()
        if mode == "curve":
            results.append(_extract_curve(rgb, width, s, region, calib["x"], calib["y"]))
        elif mode in ("markers", "marker", "points"):
            results.append(_extract_markers(rgb, width, s, region, calib["x"], calib["y"]))
        else:
            raise ChartToolError(
                f"series {s.get('name')!r}: unsupported mode {mode!r}; use curve or markers"
            )
    warnings = []
    if region["source"] == "auto_from_axis_points":
        warnings.append(
            "plot_region not given; used the pixel span of calibration points. "
            "If ticks are not at plot edges this clips data; pass plot_region explicitly."
        )
    for a in calib.values():
        if "warning" in a:
            warnings.append(f"calibration: {a['warning']}")

    csv_target = getattr(args, "csv", None) or spec.get("csv_out")
    if csv_target:
        _write_extract_csv(Path(csv_target), results)

    result = {
        "tool": "chart_tool.py extract",
        "schema_version": SCHEMA_VERSION,
        "image": str(image_path),
        "image_size": {"width": width, "height": height},
        "plot_region": region,
        "axes": calib,
        "series": results,
        "warnings": warnings,
        "limitations": [
            "Overlapping curves of the same/different colors may be merged or lost; inspect coverage and verify against the image.",
            "Log axes are assumed base 10; other bases need manual conversion.",
            "Axis breaks (//) and dual axes are not auto-handled: calibrate each axis separately and report the break.",
            "Marker centroids are pixel centroids; asymmetric markers bias values slightly.",
        ],
    }
    if csv_target:
        result["csv_out"] = str(csv_target)
    return result


def cmd_measure(args):
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChartToolError(f"spec not found: {args.spec}")
    except json.JSONDecodeError as exc:
        raise ChartToolError(f"spec is not valid JSON: {exc}")

    out = {"tool": "chart_tool.py measure", "schema_version": SCHEMA_VERSION}

    # 1. Scale bar microscopy measurements
    if "scale_bar" in spec:
        sb = spec["scale_bar"]
        p1, p2 = sb["bar_px"]
        bar_px_len = math.hypot(float(p2[0]) - float(p1[0]), float(p2[1]) - float(p1[1]))
        if bar_px_len <= 0:
            raise ChartToolError("scale_bar bar_px length must be > 0")
        bar_val = float(sb["bar_value"])
        if bar_val <= 0:
            raise ChartToolError("scale_bar bar_value must be > 0")
        unit = str(sb.get("unit", ""))
        unit_per_px = bar_val / bar_px_len
        px_per_unit = bar_px_len / bar_val
        segments_out = []
        for seg in sb.get("segments", []):
            sp1, sp2 = seg["p1"], seg["p2"]
            d_px = math.hypot(float(sp2[0]) - float(sp1[0]), float(sp2[1]) - float(sp1[1]))
            val = d_px * unit_per_px
            # +/- 1 px endpoint uncertainty plus bar length +/- 1 px propagation
            rel_bar = 1.0 / bar_px_len
            rel_seg = 1.0 / max(d_px, 1e-9)
            err = val * math.hypot(rel_bar, rel_seg)
            segments_out.append({
                "name": seg.get("name", "segment"),
                "length_px": round(d_px, 3),
                "value": val,
                "unit": unit,
                "uncertainty_pm_1px": err,
                "p1": sp1,
                "p2": sp2,
            })
        areas_out = []
        for area in sb.get("areas_px", []):
            apx = float(area["area_px"])
            a_val = apx * (unit_per_px ** 2)
            eq_diam = 2.0 * math.sqrt(a_val / math.pi) if a_val >= 0 else 0.0
            areas_out.append({
                "name": area.get("name", "region"),
                "area_px": apx,
                "area": a_val,
                "equivalent_circular_diameter": eq_diam,
                "unit": unit,
            })
        out["scale_bar_result"] = {
            "bar_length_px": round(bar_px_len, 3),
            "bar_value": bar_val,
            "unit": unit,
            "unit_per_px": unit_per_px,
            "px_per_unit": px_per_unit,
            "segments": segments_out,
            "areas": areas_out,
        }

    # 2. Intervals: bars, error bars, box plots on calibrated axes
    if "intervals" in spec:
        calib = load_calibration(spec)
        xa, ya = calib["x"], calib["y"]
        items_out = []
        for item in spec["intervals"]:
            entry = {"name": item.get("name", "item")}
            if "x_px" in item and item["x_px"] is not None:
                entry["x_px"] = item["x_px"]
                entry["x"] = px_to_value(xa, item["x_px"])
            for py_key, val_key in (
                ("value_px", "value"),
                ("baseline_px", "baseline"),
                ("error_top_px", "error_top"),
                ("error_bottom_px", "error_bottom"),
                ("q1_px", "q1"),
                ("median_px", "median"),
                ("q3_px", "q3"),
                ("whisker_low_px", "whisker_low"),
                ("whisker_high_px", "whisker_high"),
            ):
                if py_key in item and item[py_key] is not None:
                    py = float(item[py_key])
                    entry[py_key] = py
                    entry[val_key] = px_to_value(ya, py)
                    entry[f"{val_key}_bounds_pm_1px"] = list(px_interval_bounds(ya, py, 1.0))
            if "value" in entry and "baseline" in entry:
                entry["height_from_baseline"] = entry["value"] - entry["baseline"]
            if "value" in entry and "error_top" in entry:
                entry["error_plus"] = entry["error_top"] - entry["value"]
            if "value" in entry and "error_bottom" in entry:
                entry["error_minus"] = entry["value"] - entry["error_bottom"]
            if "error_top" in entry and "error_bottom" in entry:
                entry["error_total_span"] = entry["error_top"] - entry["error_bottom"]
                entry["error_half_width"] = 0.5 * (entry["error_top"] - entry["error_bottom"])
            if "q1" in entry and "q3" in entry:
                entry["iqr"] = entry["q3"] - entry["q1"]
            entry["error_meaning"] = item.get("error_meaning", "unstated")
            entry["y_unit"] = ya.get("unit", "")
            items_out.append(entry)
        out["intervals_result"] = items_out

    # 3. Peaks from extracted curve or inline points
    if "peaks" in spec:
        pk_spec = spec["peaks"]
        if "extracted_file" in pk_spec:
            ext = json.loads(Path(pk_spec["extracted_file"]).read_text(encoding="utf-8"))
            series_name = pk_spec.get("series_name")
            target_series = None
            for s in ext.get("series", []):
                if series_name is None or s.get("name") == series_name:
                    target_series = s
                    break
            if target_series is None:
                raise ChartToolError(f"series {series_name!r} not found in {pk_spec['extracted_file']}")
            pts = target_series.get("points", [])
        else:
            pts = pk_spec.get("points", [])
        min_prom = float(pk_spec.get("min_prominence", 0.0))
        baseline = pk_spec.get("baseline")
        if baseline is not None:
            baseline = float(baseline)
        peaks = _detect_local_peaks(pts, min_prominence=min_prom, baseline=baseline)
        # Estimate FWHM for each detected peak if pts are ordered in x
        pts_x = [p["x"] for p in pts]
        pts_y = [p["y"] for p in pts]
        for pk in peaks:
            try:
                idx = next(i for i, p in enumerate(pts) if p["px"] == pk["px"] and p["py"] == pk["py"])
            except StopIteration:
                continue
            base = baseline if baseline is not None else min(pts_y)
            half_level = base + 0.5 * (pk["y"] - base)
            x_left = None
            for j in range(idx, 0, -1):
                if (pts_y[j - 1] <= half_level <= pts_y[j]) or (pts_y[j - 1] >= half_level >= pts_y[j]):
                    dy = pts_y[j] - pts_y[j - 1]
                    t = 0.5 if dy == 0 else (half_level - pts_y[j - 1]) / dy
                    x_left = pts_x[j - 1] + t * (pts_x[j] - pts_x[j - 1])
                    break
            x_right = None
            for j in range(idx, len(pts) - 1):
                if (pts_y[j] >= half_level >= pts_y[j + 1]) or (pts_y[j] <= half_level <= pts_y[j + 1]):
                    dy = pts_y[j + 1] - pts_y[j]
                    t = 0.5 if dy == 0 else (half_level - pts_y[j]) / dy
                    x_right = pts_x[j] + t * (pts_x[j + 1] - pts_x[j])
                    break
            if x_left is not None and x_right is not None:
                pk["fwhm_est"] = abs(x_right - x_left)
                pk["half_level_used"] = half_level
        out["peaks_result"] = peaks

    if len(out) == 2:
        raise ChartToolError("measure spec needs at least one of: 'scale_bar', 'intervals', 'peaks'")
    return out


def cmd_project(args):
    try:
        raw = json.loads(Path(args.calib).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChartToolError(f"calibration file not found: {args.calib}")
    except json.JSONDecodeError as exc:
        raise ChartToolError(f"calibration file is not valid JSON: {exc}")
    fits = load_calibration(raw)
    if args.x is None and args.y is None:
        raise ChartToolError("project requires --x and/or --y")
    out: dict = {"tool": "chart_tool.py project", "schema_version": SCHEMA_VERSION}
    if args.x is not None:
        out["px"] = args.x
        if args.axis in ("x", "y"):
            out[f"{args.axis}_value"] = px_to_value(fits[args.axis], args.x)
        else:
            out["x_value"] = px_to_value(fits["x"], args.x)
            if args.y is None:
                out["y_value"] = px_to_value(fits["y"], args.x)
    if args.y is not None:
        out["py"] = args.y
        out["y_value"] = px_to_value(fits["y"], args.y)
    if args.px2 is not None and args.x is not None:
        v1 = px_to_value(fits["x"], args.x)
        v2 = px_to_value(fits["x"], args.px2)
        out["px2"] = args.px2
        out["x2_value"] = v2
        out["dx_value"] = abs(v2 - v1)
        out["x_half_width"] = 0.5 * abs(v2 - v1)
    if args.py2 is not None and (args.y is not None or args.x is not None):
        py1 = args.y if args.y is not None else args.x
        v1 = px_to_value(fits["y"], py1)
        v2 = px_to_value(fits["y"], args.py2)
        out["py2"] = args.py2
        out["y2_value"] = v2
        out["dy_value"] = abs(v2 - v1)
        out["y_half_width"] = 0.5 * abs(v2 - v1)
    return out


def cmd_verify(args):
    result_path = Path(args.result)
    if not result_path.exists():
        raise ChartToolError(f"result not found: {result_path}")
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ChartToolError(f"result.json is not valid JSON: {exc}")
    if not isinstance(result, dict):
        raise ChartToolError("result.json root must be a JSON object")

    errors = []
    warnings = []
    for key in ("case_id", "status", "result", "claims", "uncertainties"):
        if key not in result:
            errors.append(f"missing top-level key: {key}")

    status = result.get("status")
    allowed_status = ("answered", "partial", "insufficient_evidence", "input_error")
    if status not in allowed_status:
        errors.append(f"status {status!r} not in {allowed_status}")
    if status in ("partial", "insufficient_evidence", "input_error"):
        reason = result.get("status_reason") or result.get("reason")
        if not reason:
            errors.append("non-answered status requires non-empty status_reason")

    if "result" in result and not isinstance(result["result"], (dict, list, str)):
        errors.append("'result' must be an object, list or string")
    if "claims" in result and not isinstance(result["claims"], list):
        errors.append("'claims' must be a list")

    allowed_levels = ("directly_read", "reasonable_inference", "cannot_determine")
    for i, ev in enumerate(result.get("claims", []) if isinstance(result.get("claims"), list) else []):
        if isinstance(ev, dict):
            loc = ev.get("location") or ev.get("locator") or ev.get("page")
            if not loc:
                errors.append(f"claims[{i}] lacks location/page/locator")
            for k in ("kind", "evidence", "source_id"):
                if k not in ev:
                    warnings.append(f"claims[{i}] lacks {k}")
            if not (
                ev.get("evidence")
                or ev.get("claim")
                or ev.get("support")
                or ev.get("text")
                or ev.get("value") is not None
            ):
                warnings.append(f"claims[{i}] has no evidence/claim/support/value")
            if "level" in ev and ev["level"] not in allowed_levels:
                warnings.append(f"claims[{i}] level {ev['level']!r} not in {allowed_levels}")
        elif isinstance(ev, str):
            warnings.append(f"claims[{i}] is a bare string; prefer a dict with location")
        else:
            errors.append(f"claims[{i}] must be object or string")

    if "uncertainties" in result and not isinstance(result["uncertainties"], list):
        errors.append("'uncertainties' must be a list")
    if isinstance(result.get("claims"), list) and not result["claims"] and status == "answered":
        warnings.append("claims list is empty for status='answered'; verify that no claim needs a source location")

    if "results" in result and not isinstance(result["results"], (dict, list)):
        errors.append("'results' must be an object or list")
    if "evidence" in result and not isinstance(result["evidence"], list):
        errors.append("'evidence' must be a list")
    if "uncertainty" in result and not isinstance(result["uncertainty"], list):
        errors.append("'uncertainty' must be a list")
    if "changes" in result and not isinstance(result["changes"], list):
        errors.append("'changes' must be a list")

    if args.case:
        case_path = Path(args.case)
        if case_path.exists():
            try:
                case = json.loads(case_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                case = None
            if isinstance(case, dict):
                if case.get("case_id") and result.get("case_id") and result.get("case_id") != case.get("case_id"):
                    errors.append(
                        f"case_id mismatch: result has {result.get('case_id')!r}, case expects {case.get('case_id')!r}"
                    )
                contract = None
                for k in ("output_contract", "output_fields", "required_outputs", "outputs"):
                    if isinstance(case.get(k), (list, dict)):
                        contract = case[k]
                        break
                # Merge top-level keys, result["result"] (official singular), and legacy result["results"]
                merged = {}
                if isinstance(result.get("results"), dict):
                    merged.update(result["results"])
                if isinstance(result.get("result"), dict):
                    merged.update(result["result"])
                merged.update({k: v for k, v in result.items() if k != "results"})

                if isinstance(contract, list) and all(isinstance(x, str) for x in contract):
                    for field in contract:
                        if field not in merged:
                            errors.append(f"output_contract field missing in result: {field}")
                elif isinstance(contract, dict):
                    required = (
                        contract.get("required")
                        if isinstance(contract.get("required"), list)
                        else list(contract.keys())
                    )
                    for field in required:
                        if isinstance(field, str) and field not in merged:
                            errors.append(f"output_contract field missing in result: {field}")

                # Check organizer_supplied_scope coverage when present
                scope = case.get("organizer_supplied_scope")
                if isinstance(scope, dict):
                    blob = json.dumps(result, ensure_ascii=False)
                    for img_item in scope.get("required_actual_image_files", []) or []:
                        fname = img_item.get("file") if isinstance(img_item, dict) else str(img_item)
                        if fname and Path(fname).name not in blob and fname not in blob:
                            warnings.append(
                                f"mandatory image {fname!r} from organizer_supplied_scope not referenced in result"
                            )
                    for tid in scope.get("required_literal_source_table_ids", []) or []:
                        if isinstance(tid, str) and tid not in blob:
                            warnings.append(
                                f"mandatory table id {tid!r} from organizer_supplied_scope not referenced in result"
                            )
            else:
                warnings.append("case.json is not a JSON object; contract check skipped")
        else:
            warnings.append(f"case file not found: {case_path}")

    return {
        "tool": "chart_tool.py verify",
        "schema_version": SCHEMA_VERSION,
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checked": str(result_path),
    }


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Offline scientific chart digitisation helper")
    sub = p.add_subparsers(dest="command", required=True)

    q = sub.add_parser("inspect", help="image summary, color clusters, frame-line candidates")
    q.add_argument("--image", required=True)
    q.set_defaults(func=cmd_inspect)

    q = sub.add_parser("crop", help="crop a region with optional integer upscale and pixel grid")
    q.add_argument("--image", required=True)
    q.add_argument("--box", required=True, help="left,top,right,bottom in original pixels")
    q.add_argument("--out", required=True)
    q.add_argument("--scale", type=int, default=1)
    q.add_argument("--grid", type=int, default=0, help="pixel grid interval (0 disables)")
    q.set_defaults(func=cmd_crop)

    q = sub.add_parser("calibrate", help="fit pixel-to-value mappings from tick points")
    q.add_argument("--spec", required=True)
    q.set_defaults(func=cmd_calibrate)

    q = sub.add_parser("extract", help="digitise curves or markers by color")
    q.add_argument("--spec", required=True)
    q.add_argument("--out")
    q.add_argument("--csv", help="optional CSV export path")
    q.set_defaults(func=cmd_extract)

    q = sub.add_parser("measure", help="measure scale bars, error/box/bar intervals, or curve peaks")
    q.add_argument("--spec", required=True)
    q.add_argument("--out")
    q.set_defaults(func=cmd_measure)

    q = sub.add_parser("project", help="map pixel position(s) to data value(s)")
    q.add_argument("--calib", required=True)
    q.add_argument("--x", type=float, default=None, help="pixel x (or single pixel position)")
    q.add_argument("--y", type=float, default=None, help="pixel y")
    q.add_argument("--px2", type=float, default=None, help="second pixel x for dx/half-width")
    q.add_argument("--py2", type=float, default=None, help="second pixel y for dy/half-width")
    q.add_argument("--axis", choices=["x", "y"], default="")
    q.set_defaults(func=cmd_project)

    q = sub.add_parser("verify", help="validate result.json contract")
    q.add_argument("--result", required=True)
    q.add_argument("--case", default="")
    q.set_defaults(func=cmd_verify)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
    except ChartToolError as exc:
        print(json.dumps({"tool": "chart_tool.py", "ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    except Exception as exc:
        print(json.dumps({"tool": "chart_tool.py", "ok": False,
                          "error": f"{type(exc).__name__}: {exc}", "unexpected": True},
                         ensure_ascii=False, indent=2))
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=2)
    out = getattr(args, "out", None)
    if out and args.command != "crop":
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "written": out, "bytes": len(text.encode("utf-8"))}, ensure_ascii=False))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
