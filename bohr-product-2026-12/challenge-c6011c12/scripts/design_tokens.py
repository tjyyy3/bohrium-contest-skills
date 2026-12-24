#!/usr/bin/env python3
"""Design-token extraction, colorblind-safe palettes, accessibility audits, and exports.

Pure Python standard library. Part of series-figure-style-unify (challenge-c6011c12).
"""
import sys

sys.dont_write_bytecode = True

import json
import math
import re
from collections import Counter
from pathlib import Path

REFERENCES_DIR = Path(__file__).resolve().parents[1] / "references"

NAMED_COLORS = {
    "black": "#000000",
    "white": "#FFFFFF",
    "red": "#FF0000",
    "green": "#008000",
    "blue": "#0000FF",
    "yellow": "#FFFF00",
    "cyan": "#00FFFF",
    "magenta": "#FF00FF",
    "gray": "#808080",
    "grey": "#808080",
    "darkgray": "#A9A9A9",
    "darkgrey": "#A9A9A9",
    "lightgray": "#D3D3D3",
    "lightgrey": "#D3D3D3",
    "silver": "#C0C0C0",
    "orange": "#FFA500",
    "purple": "#800080",
    "navy": "#000080",
    "teal": "#008080",
    "olive": "#808000",
    "maroon": "#800000",
    "brown": "#A52A2A",
    "pink": "#FFC0CB",
    "gold": "#FFD700",
    "steelblue": "#4682B4",
    "royalblue": "#4169E1",
    "crimson": "#DC143C",
    "forestgreen": "#228B22",
}

FALLBACK_PALETTES = {
    "default_palette_id": "okabe-ito",
    "palettes": {
        "okabe-ito": {
            "name": "Okabe-Ito Colorblind-Safe",
            "colorblind_safe": True,
            "colors": [
                "#0072B2", "#E69F00", "#009E73", "#D55E00",
                "#CC79A7", "#56B4E9", "#F0E442", "#4D4D4D",
            ],
            "line_color": "#222222",
            "muted_color": "#666666",
            "background": "#FFFFFF",
            "panel_fill": "#F8FAFC",
            "grid_color": "#E2E8F0",
        }
    },
    "typography_presets": {
        "publication-default": {
            "font_family": "Arial, Helvetica, Noto Sans CJK SC, DejaVu Sans, sans-serif",
            "title_size": 15,
            "subtitle_size": 13,
            "panel_label_size": 15,
            "font_size": 12,
            "legend_size": 11,
            "annotation_size": 10,
            "tick_size": 10,
            "title_weight": "bold",
            "panel_label_weight": "bold",
            "body_weight": "normal",
        }
    },
    "stroke_presets": {
        "publication-default": {
            "stroke_width": 1.5,
            "axis_stroke_width": 1.2,
            "connector_stroke_width": 1.5,
            "frame_stroke_width": 1.0,
            "dash_patterns": {
                "solid": "",
                "dashed": "6,4",
                "dotted": "2,3",
                "dashdot": "6,3,2,3",
            },
        }
    },
    "panel_label_conventions": {
        "upper_bold": {"pattern": "^[A-Z]$", "format": "{upper}", "font_weight": "bold"},
        "lower_bold": {"pattern": "^[a-z]$", "format": "{lower}", "font_weight": "bold"},
        "lower_paren": {"pattern": "^\\([a-z]\\)$", "format": "({lower})", "font_weight": "bold"},
        "upper_paren": {"pattern": "^\\([A-Z]\\)$", "format": "({upper})", "font_weight": "bold"},
    },
    "icon_shapes": ["circle", "rounded-rect", "diamond", "triangle", "hexagon", "rect"],
}

# Viénot et al. (1999) / Brettel linear-sRGB simulation matrices for dichromacy
CVD_MATRICES = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}

LOCKED_STYLE_KEYS = (
    "name",
    "palette_preset",
    "palette",
    "line_color",
    "muted_color",
    "background",
    "panel_fill",
    "grid_color",
    "font_family",
    "title_size",
    "subtitle_size",
    "panel_label_size",
    "font_size",
    "legend_size",
    "annotation_size",
    "tick_size",
    "title_weight",
    "panel_label_weight",
    "body_weight",
    "stroke_width",
    "axis_stroke_width",
    "connector_stroke_width",
    "frame_stroke_width",
    "dash_patterns",
    "panel_label_style",
    "icon_size",
    "icon_shapes",
    "corner_radius",
    "spacing",
    "show_legend",
)


def load_palette_catalog():
    path = REFERENCES_DIR / "palettes.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return FALLBACK_PALETTES


def build_default_style(palette_preset=None, typography_preset="publication-default"):
    cat = load_palette_catalog()
    pal_id = palette_preset or cat.get("default_palette_id") or "okabe-ito"
    pal = (cat.get("palettes") or {}).get(pal_id) or FALLBACK_PALETTES["palettes"]["okabe-ito"]
    typo = (cat.get("typography_presets") or {}).get(typography_preset) or \
        FALLBACK_PALETTES["typography_presets"]["publication-default"]
    strokes = (cat.get("stroke_presets") or {}).get("publication-default") or \
        FALLBACK_PALETTES["stroke_presets"]["publication-default"]
    return {
        "name": f"series-{pal_id}",
        "version": "2.0",
        "palette_preset": pal_id,
        "colorblind_safe": bool(pal.get("colorblind_safe", True)),
        "palette": list(pal["colors"]),
        "line_color": pal.get("line_color", "#222222"),
        "muted_color": pal.get("muted_color", "#666666"),
        "background": pal.get("background", "#FFFFFF"),
        "panel_fill": pal.get("panel_fill", "#F8FAFC"),
        "grid_color": pal.get("grid_color", "#E2E8F0"),
        "font_family": typo["font_family"],
        "title_size": typo["title_size"],
        "subtitle_size": typo["subtitle_size"],
        "panel_label_size": typo["panel_label_size"],
        "font_size": typo["font_size"],
        "legend_size": typo["legend_size"],
        "annotation_size": typo["annotation_size"],
        "tick_size": typo["tick_size"],
        "title_weight": typo["title_weight"],
        "panel_label_weight": typo["panel_label_weight"],
        "body_weight": typo["body_weight"],
        "stroke_width": strokes["stroke_width"],
        "axis_stroke_width": strokes["axis_stroke_width"],
        "connector_stroke_width": strokes["connector_stroke_width"],
        "frame_stroke_width": strokes["frame_stroke_width"],
        "dash_patterns": dict(strokes.get("dash_patterns") or {}),
        "panel_label_style": "upper_bold",
        "icon_size": 44,
        "icon_shapes": list(cat.get("icon_shapes") or FALLBACK_PALETTES["icon_shapes"]),
        "icon_rule": "same semantic role -> same shape and palette index across every figure in the series",
        "corner_radius": 8,
        "spacing": 170,
        "show_legend": True,
    }


DEFAULT_STYLE = build_default_style()


def normalize_hex(color):
    """Normalize #RGB, #RRGGBB, rgb(r,g,b), or CSS color name to #RRGGBB uppercase. Returns None if not a color."""
    if not isinstance(color, str):
        return None
    s = color.strip()
    if not s:
        return None
    low = s.lower()
    if low in ("none", "transparent", "inherit", "currentcolor") or low.startswith("url("):
        return None
    if low in NAMED_COLORS:
        return NAMED_COLORS[low]
    m_hex = re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", s)
    if m_hex:
        body = m_hex.group(1)
        if len(body) == 3:
            body = "".join(c * 2 for c in body)
        return "#" + body.upper()
    m_rgb = re.fullmatch(r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", low)
    if m_rgb:
        r, g, b = (min(255, int(m_rgb.group(i))) for i in (1, 2, 3))
        return f"#{r:02X}{g:02X}{b:02X}"
    return None


def hex_to_rgb(h):
    nh = normalize_hex(h)
    if not nh:
        raise ValueError(f"invalid color: {h!r}")
    return int(nh[1:3], 16), int(nh[3:5], 16), int(nh[5:7], 16)


def rgb_to_hex(rgb):
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _srgb_to_linear(c):
    v = c / 255.0
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(v):
    v = max(0.0, min(1.0, v))
    s = 12.92 * v if v <= 0.0031308 else 1.055 * (v ** (1.0 / 2.4)) - 0.055
    return int(round(s * 255.0))


def relative_luminance(color):
    r, g, b = hex_to_rgb(color)
    return 0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b)


def wcag_contrast(c1, c2):
    l1 = relative_luminance(c1)
    l2 = relative_luminance(c2)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 2)


def simulate_cvd(color, deficiency):
    r, g, b = hex_to_rgb(color)
    lr, lg, lb = _srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b)
    mat = CVD_MATRICES[deficiency]
    nr = mat[0][0] * lr + mat[0][1] * lg + mat[0][2] * lb
    ng = mat[1][0] * lr + mat[1][1] * lg + mat[1][2] * lb
    nb = mat[2][0] * lr + mat[2][1] * lg + mat[2][2] * lb
    return rgb_to_hex((_linear_to_srgb(nr), _linear_to_srgb(ng), _linear_to_srgb(nb)))


def perceptual_distance(c1, c2):
    """Redmean weighted RGB distance (0..~765); perceptually much better than raw Euclidean RGB."""
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    rmean = (r1 + r2) / 2.0
    dr, dg, db = r1 - r2, g1 - g2, b1 - b2
    return math.sqrt(((2 + rmean / 256.0) * dr * dr) + (4.0 * dg * dg) + ((2 + (255 - rmean) / 256.0) * db * db))


def nearest_palette_color(color, palette):
    nh = normalize_hex(color)
    if not nh or not palette:
        return nh or color
    norm_pal = [normalize_hex(p) for p in palette if normalize_hex(p)]
    if not norm_pal:
        return nh
    if nh in norm_pal:
        return nh
    return min(norm_pal, key=lambda p: perceptual_distance(nh, p))


def audit_palette_accessibility(palette, background="#FFFFFF", line_color="#222222"):
    """Audit palette validity, text contrast (WCAG AA), and colorblind (CVD) pair distinguishability."""
    norm = []
    invalid = []
    for c in palette or []:
        nh = normalize_hex(c)
        if nh:
            norm.append(nh)
        else:
            invalid.append(c)
    bg = normalize_hex(background) or "#FFFFFF"
    fg = normalize_hex(line_color) or "#222222"
    text_contrast = wcag_contrast(fg, bg)
    cvd_warnings = []
    min_cvd_dist = None
    # Check pairwise distinguishability across the first 6 primary categorical colors
    check_colors = norm[:8]
    for i in range(len(check_colors)):
        for j in range(i + 1, len(check_colors)):
            c1, c2 = check_colors[i], check_colors[j]
            normal_d = perceptual_distance(c1, c2)
            for mode in ("deuteranopia", "protanopia", "tritanopia"):
                d = perceptual_distance(simulate_cvd(c1, mode), simulate_cvd(c2, mode))
                if min_cvd_dist is None or d < min_cvd_dist:
                    min_cvd_dist = round(d, 1)
                if d < 42.0 and normal_d >= 42.0:
                    cvd_warnings.append({
                        "mode": mode,
                        "pair": [c1, c2],
                        "normal_distance": round(normal_d, 1),
                        "simulated_distance": round(d, 1),
                    })
    return {
        "valid_colors": len(invalid) == 0 and len(norm) > 0,
        "invalid_colors": invalid,
        "normalized_palette": norm,
        "text_contrast_ratio": text_contrast,
        "wcag_aa_text_pass": text_contrast >= 4.5,
        "min_cvd_distance": min_cvd_dist,
        "cvd_safe": len(cvd_warnings) == 0 and len(invalid) == 0,
        "cvd_warnings": cvd_warnings,
    }


def allowed_font_sizes(style):
    vals = set()
    for k in ("title_size", "subtitle_size", "panel_label_size", "font_size",
              "legend_size", "annotation_size", "tick_size"):
        v = style.get(k)
        if isinstance(v, (int, float)) and v > 0:
            vals.add(float(v))
    return sorted(vals)


def allowed_stroke_widths(style):
    vals = set()
    for k in ("stroke_width", "axis_stroke_width", "connector_stroke_width", "frame_stroke_width"):
        v = style.get(k)
        if isinstance(v, (int, float)) and v > 0:
            vals.add(float(v))
    return sorted(vals)


def allowed_colors(style):
    cols = set()
    for c in (style.get("palette") or []):
        nh = normalize_hex(c)
        if nh:
            cols.add(nh)
    for k in ("line_color", "muted_color", "background", "panel_fill", "grid_color"):
        nh = normalize_hex(style.get(k))
        if nh:
            cols.add(nh)
    return cols


def format_panel_label(index, convention="upper_bold"):
    letter_idx = index % 26
    upper = chr(ord("A") + letter_idx)
    lower = chr(ord("a") + letter_idx)
    cat = load_palette_catalog()
    convs = cat.get("panel_label_conventions") or FALLBACK_PALETTES["panel_label_conventions"]
    spec = convs.get(convention) or convs["upper_bold"]
    return spec["format"].format(upper=upper, lower=lower)


def detect_panel_label_convention(labels):
    cat = load_palette_catalog()
    convs = cat.get("panel_label_conventions") or FALLBACK_PALETTES["panel_label_conventions"]
    matched = Counter()
    for lab in labels:
        s = str(lab).strip()
        for cname, spec in convs.items():
            if re.fullmatch(spec["pattern"], s):
                matched[cname] += 1
                break
    if not matched:
        return None, {}
    top = matched.most_common(1)[0][0]
    return top, dict(matched)


def resolve_style(case, existing=None):
    """Merge defaults/preset, confirmed existing style (locked unless override flag), and case style."""
    case_style = case.get("style") or case.get("style_rules") or {}
    if not isinstance(case_style, dict):
        case_style = {}
    preset = case_style.get("palette_preset") or case.get("palette_preset")
    typo_preset = case_style.get("typography_preset") or case.get("typography_preset") or "publication-default"
    style = build_default_style(preset, typo_preset)
    base = f"preset:{style['palette_preset']}" if preset else "defaults"
    conflicts = []

    existing_style = None
    if isinstance(existing, dict):
        if isinstance(existing.get("style"), dict):
            existing_style = existing["style"]
        elif isinstance(existing.get("design_tokens"), dict) and isinstance(existing["design_tokens"].get("style"), dict):
            existing_style = existing["design_tokens"]["style"]
        elif "palette" in existing and "font_family" in existing:
            existing_style = existing

    override_existing = bool(case.get("override_existing_style") or case_style.get("override_existing_style"))
    if existing_style:
        for k, v in existing_style.items():
            if k in style and v is not None:
                style[k] = v
        base = "existing-style"
        if case_style:
            for k, v in case_style.items():
                if k not in style or v is None:
                    continue
                if k in LOCKED_STYLE_KEYS and not override_existing and style.get(k) != v:
                    conflicts.append({
                        "key": k,
                        "kept_existing": style.get(k),
                        "ignored_case_value": v,
                        "note": "preserved confirmed existing style token; set override_existing_style=true to replace",
                    })
                elif override_existing or k not in LOCKED_STYLE_KEYS:
                    style[k] = v
    else:
        for k, v in case_style.items():
            if k in style and v is not None:
                style[k] = v

    # Normalize hex palette and structural colors
    if isinstance(style.get("palette"), list):
        norm_pal = [normalize_hex(c) or c for c in style["palette"]]
        style["palette"] = norm_pal
    for k in ("line_color", "muted_color", "background", "panel_fill", "grid_color"):
        if isinstance(style.get(k), str):
            style[k] = normalize_hex(style[k]) or style[k]

    # Sync subtitle/panel sizes cleanly if case only provided font_size / title_size
    if not existing_style and case_style:
        if "title_size" in case_style and "panel_label_size" not in case_style:
            style["panel_label_size"] = style["title_size"]
        if "font_size" in case_style and "legend_size" not in case_style:
            style["legend_size"] = max(8, round(float(style["font_size"]) - 1, 1))
        if "stroke_width" in case_style and "connector_stroke_width" not in case_style:
            style["connector_stroke_width"] = style["stroke_width"]

    style["_base"] = base
    style["_reused"] = bool(existing_style)
    style["_locked_conflicts"] = conflicts
    return style


def extract_tokens_from_sources(paths):
    """Extract candidate design tokens from existing SVG, CSS, matplotlib (.py/.mplstyle), or JSON files."""
    color_counts = Counter()
    font_counts = Counter()
    size_counts = Counter()
    stroke_counts = Counter()
    panel_labels = []
    sources_used = []
    bg_candidates = Counter()

    for raw_path in paths:
        p = Path(raw_path)
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        try:
            text = p.read_text(encoding="utf-8-sig")
        except Exception:
            continue
        sources_used.append({"path": str(p), "kind": ext.lstrip(".") or "text"})

        if ext == ".json":
            try:
                doc = json.loads(text)
                st = doc.get("style") if isinstance(doc, dict) else None
                if isinstance(st, dict):
                    for c in st.get("palette") or []:
                        nh = normalize_hex(c)
                        if nh:
                            color_counts[nh] += 5
                    if st.get("background"):
                        nh = normalize_hex(st["background"])
                        if nh:
                            bg_candidates[nh] += 5
                    if st.get("font_family"):
                        font_counts[str(st["font_family"])] += 5
                    for sk in ("title_size", "font_size", "legend_size", "panel_label_size"):
                        if isinstance(st.get(sk), (int, float)):
                            size_counts[float(st[sk])] += 3
                    if isinstance(st.get("stroke_width"), (int, float)):
                        stroke_counts[float(st["stroke_width"])] += 5
            except Exception:
                pass
            continue

        if ext == ".svg":
            # Detect canvas background rect if present
            for m in re.finditer(r'<rect[^>]+x="0"[^>]+y="0"[^>]+fill="([^"]+)"', text):
                nh = normalize_hex(m.group(1))
                if nh:
                    bg_candidates[nh] += 3
            for m in re.finditer(r'(?:fill|stroke)\s*[:=]\s*["\']?(#[0-9a-fA-F]{3,6}|rgb\([^)]+\))', text):
                nh = normalize_hex(m.group(1))
                if nh:
                    color_counts[nh] += 1
            for m in re.finditer(r'font-family\s*[:=]\s*["\']?([^;"\'>]+)', text):
                fam = m.group(1).strip().strip("'\"")
                if fam:
                    font_counts[fam] += 1
            for m in re.finditer(r'font-size\s*[:=]\s*["\']?([0-9]+(?:\.[0-9]+)?)', text):
                size_counts[float(m.group(1))] += 1
            for m in re.finditer(r'stroke-width\s*[:=]\s*["\']?([0-9]+(?:\.[0-9]+)?)', text):
                stroke_counts[float(m.group(1))] += 1
            for m in re.finditer(r'data-panel-label="([^"]+)"', text):
                panel_labels.append(m.group(1))
            continue

        if ext == ".css":
            for m in re.finditer(r'(?:color|background|fill|stroke)\s*:\s*(#[0-9a-fA-F]{3,6}|rgb\([^)]+\))', text):
                nh = normalize_hex(m.group(1))
                if nh:
                    color_counts[nh] += 1
            for m in re.finditer(r'font-family\s*:\s*([^;}{]+)', text):
                fam = m.group(1).strip().strip("'\"")
                if fam and not fam.startswith("var("):
                    font_counts[fam] += 1
            for m in re.finditer(r'font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)', text):
                size_counts[float(m.group(1))] += 1
            for m in re.finditer(r'stroke-width\s*:\s*([0-9]+(?:\.[0-9]+)?)', text):
                stroke_counts[float(m.group(1))] += 1
            continue

        if ext in (".py", ".mplstyle"):
            for m in re.finditer(r'["\'](#[0-9a-fA-F]{3,6})["\']', text):
                nh = normalize_hex(m.group(1))
                if nh:
                    color_counts[nh] += 1
            for m in re.finditer(r'(?:font\.sans-serif|font\.family)\s*[:=]\s*[\[\'"\s]*([A-Za-z0-9 _,-]+)', text):
                fam = m.group(1).strip().strip("'\"[]")
                if fam:
                    font_counts[fam] += 1
            for m in re.finditer(r'(?:font\.size|fontsize|titlesize|labelsize)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)', text):
                size_counts[float(m.group(1))] += 1
            for m in re.finditer(r'(?:lines\.linewidth|axes\.linewidth|linewidth|lw)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)', text):
                stroke_counts[float(m.group(1))] += 1

    base = build_default_style()
    bg = bg_candidates.most_common(1)[0][0] if bg_candidates else base["background"]
    # Separate dark neutral line colors and background from categorical palette
    dark_neutrals = []
    categorical = []
    for c, _ in color_counts.most_common():
        if c == bg:
            continue
        r, g, b = hex_to_rgb(c)
        sat = max(r, g, b) - min(r, g, b)
        lum = relative_luminance(c)
        if sat <= 18 and lum < 0.2:
            dark_neutrals.append(c)
        elif lum > 0.92 and sat <= 18:
            if not bg_candidates:
                bg = c
        else:
            categorical.append(c)

    if categorical:
        base["palette"] = categorical[:8]
    if dark_neutrals:
        base["line_color"] = dark_neutrals[0]
    base["background"] = bg
    if font_counts:
        base["font_family"] = font_counts.most_common(1)[0][0]
    if size_counts:
        ordered_sizes = sorted(size_counts.keys())
        most_common_size = size_counts.most_common(1)[0][0]
        base["font_size"] = most_common_size
        base["title_size"] = max(ordered_sizes) if max(ordered_sizes) >= most_common_size else most_common_size + 3
        base["panel_label_size"] = base["title_size"]
        base["legend_size"] = min(ordered_sizes) if min(ordered_sizes) < most_common_size else max(8.0, most_common_size - 1)
    if stroke_counts:
        base["stroke_width"] = stroke_counts.most_common(1)[0][0]
        base["connector_stroke_width"] = base["stroke_width"]
    conv, _ = detect_panel_label_convention(panel_labels)
    if conv:
        base["panel_label_style"] = conv
    base["name"] = "extracted-series-style"
    base["_base"] = "extracted"
    base["_reused"] = False
    acc = audit_palette_accessibility(base["palette"], base["background"], base["line_color"])
    base["colorblind_safe"] = acc["cvd_safe"]
    return {
        "style": base,
        "extracted_counts": {
            "colors": dict(color_counts.most_common(16)),
            "fonts": dict(font_counts.most_common(8)),
            "font_sizes": {str(k): v for k, v in size_counts.most_common(8)},
            "stroke_widths": {str(k): v for k, v in stroke_counts.most_common(8)},
            "panel_labels_observed": panel_labels,
        },
        "accessibility": acc,
        "sources": sources_used,
    }


def build_design_tokens_manifest(case_id, style, mapping, figures, scales=None, accessibility=None):
    acc = accessibility or audit_palette_accessibility(
        style.get("palette") or [], style.get("background", "#FFFFFF"), style.get("line_color", "#222222")
    )
    return {
        "schema_version": "2.0",
        "case_id": case_id,
        "name": style.get("name"),
        "color": {
            "palette_preset": style.get("palette_preset"),
            "palette": style.get("palette"),
            "line_color": style.get("line_color"),
            "muted_color": style.get("muted_color"),
            "background": style.get("background"),
            "panel_fill": style.get("panel_fill"),
            "grid_color": style.get("grid_color"),
            "accessibility": acc,
        },
        "typography": {
            "font_family": style.get("font_family"),
            "title_size": style.get("title_size"),
            "subtitle_size": style.get("subtitle_size"),
            "panel_label_size": style.get("panel_label_size"),
            "font_size": style.get("font_size"),
            "legend_size": style.get("legend_size"),
            "annotation_size": style.get("annotation_size"),
            "tick_size": style.get("tick_size"),
            "title_weight": style.get("title_weight", "bold"),
            "panel_label_weight": style.get("panel_label_weight", "bold"),
            "body_weight": style.get("body_weight", "normal"),
        },
        "strokes": {
            "stroke_width": style.get("stroke_width"),
            "axis_stroke_width": style.get("axis_stroke_width"),
            "connector_stroke_width": style.get("connector_stroke_width"),
            "frame_stroke_width": style.get("frame_stroke_width"),
            "dash_patterns": style.get("dash_patterns") or {},
        },
        "panel_labels": {
            "convention": style.get("panel_label_style", "upper_bold"),
            "font_size": style.get("panel_label_size", style.get("title_size")),
            "font_weight": style.get("panel_label_weight", "bold"),
        },
        "icons": {
            "icon_size": style.get("icon_size", 44),
            "icon_shapes": style.get("icon_shapes") or [],
            "corner_radius": style.get("corner_radius", 8),
            "rule": style.get("icon_rule"),
        },
        "legend_and_scales": {
            "show_legend": bool(style.get("show_legend", True)),
            "scales": scales or [],
        },
        "figures": figures,
        "mapping_count": len(mapping or []),
    }


def export_css_stylesheet(style, mapping=None):
    lines = [
        f"/* Reusable Series Figure Stylesheet — {style.get('name', 'series-style')} */",
        ":root {",
        f"  --series-font-family: {style['font_family']};",
        f"  --series-title-size: {style['title_size']}px;",
        f"  --series-subtitle-size: {style.get('subtitle_size', style['title_size'])}px;",
        f"  --series-panel-label-size: {style.get('panel_label_size', style['title_size'])}px;",
        f"  --series-font-size: {style['font_size']}px;",
        f"  --series-legend-size: {style.get('legend_size', style['font_size'])}px;",
        f"  --series-annotation-size: {style.get('annotation_size', style['font_size'])}px;",
        f"  --series-line-color: {style['line_color']};",
        f"  --series-muted-color: {style.get('muted_color', '#666666')};",
        f"  --series-background: {style['background']};",
        f"  --series-panel-fill: {style.get('panel_fill', '#F8FAFC')};",
        f"  --series-grid-color: {style.get('grid_color', '#E2E8F0')};",
        f"  --series-stroke-width: {style['stroke_width']};",
        f"  --series-axis-stroke-width: {style.get('axis_stroke_width', style['stroke_width'])};",
        f"  --series-connector-stroke-width: {style.get('connector_stroke_width', style['stroke_width'])};",
    ]
    for idx, col in enumerate(style.get("palette") or []):
        lines.append(f"  --series-color-{idx}: {col};")
    lines.append("}")
    lines.extend([
        "",
        ".series-title { font-family: var(--series-font-family); font-size: var(--series-title-size); font-weight: bold; fill: var(--series-line-color); }",
        ".series-panel-label { font-family: var(--series-font-family); font-size: var(--series-panel-label-size); font-weight: bold; fill: var(--series-line-color); }",
        ".series-label { font-family: var(--series-font-family); font-size: var(--series-font-size); fill: var(--series-line-color); }",
        ".series-legend { font-family: var(--series-font-family); font-size: var(--series-legend-size); fill: var(--series-line-color); }",
        ".series-connector { fill: none; stroke: var(--series-line-color); stroke-width: var(--series-connector-stroke-width); }",
    ])
    palette = style.get("palette") or []
    for entry in (mapping or []):
        aid = str(entry.get("asset_id") or "").strip()
        if not aid:
            continue
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", aid).strip("-").lower()
        pidx = entry.get("palette_index")
        if isinstance(pidx, int) and palette:
            c = palette[pidx % len(palette)]
            lines.append(f".role-{slug} {{ fill: {c}; stroke: {style['line_color']}; stroke-width: {style['stroke_width']}; }}")
    return "\n".join(lines) + "\n"


def export_mplstyle(style):
    primary_fonts = [f.strip().strip("'\"") for f in str(style["font_family"]).split(",") if f.strip()]
    sans_list = ", ".join(primary_fonts) if primary_fonts else "Arial, DejaVu Sans"
    pal = [normalize_hex(c).lstrip("#") for c in (style.get("palette") or []) if normalize_hex(c)]
    cycler_colors = ", ".join(f"'{c}'" for c in pal) if pal else "'0072B2', 'E69F00', '009E73'"
    lines = [
        f"# Reusable Matplotlib style sheet — {style.get('name', 'series-style')}",
        "font.family: sans-serif",
        f"font.sans-serif: {sans_list}",
        f"font.size: {style['font_size']}",
        f"axes.titlesize: {style['title_size']}",
        f"axes.titleweight: {style.get('title_weight', 'bold')}",
        f"axes.labelsize: {style['font_size']}",
        f"xtick.labelsize: {style.get('tick_size', style['font_size'])}",
        f"ytick.labelsize: {style.get('tick_size', style['font_size'])}",
        f"legend.fontsize: {style.get('legend_size', style['font_size'])}",
        f"lines.linewidth: {style['stroke_width']}",
        f"axes.linewidth: {style.get('axis_stroke_width', style['stroke_width'])}",
        f"axes.edgecolor: {style['line_color']}",
        f"text.color: {style['line_color']}",
        f"axes.labelcolor: {style['line_color']}",
        f"xtick.color: {style['line_color']}",
        f"ytick.color: {style['line_color']}",
        f"figure.facecolor: {style['background']}",
        f"axes.facecolor: {style['background']}",
        f"grid.color: {style.get('grid_color', '#E2E8F0')}",
        f"axes.prop_cycle: cycler('color', [{cycler_colors}])",
        "axes.spines.top: False",
        "axes.spines.right: False",
        "svg.fonttype: none",
        "savefig.dpi: 300",
    ]
    return "\n".join(lines) + "\n"


def export_asset_manifest(case_id, style, mapping, gaps, usage_by_asset=None, raster_assets=None):
    palette = style.get("palette") or []
    shapes = style.get("icon_shapes") or ["circle", "rounded-rect", "diamond", "triangle"]
    entries = []
    for idx, m in enumerate(mapping or []):
        aid = m.get("asset_id")
        pidx = m.get("palette_index") if isinstance(m.get("palette_index"), int) else (idx % max(len(palette), 1))
        color = palette[pidx % len(palette)] if palette else None
        shape = m.get("shape") or m.get("icon_shape") or shapes[idx % len(shapes)]
        entries.append({
            "asset_id": aid,
            "semantic_role": m.get("semantic_role") or m.get("role") or m.get("target") or aid,
            "shape": shape,
            "palette_index": pidx,
            "resolved_color": color,
            "asset_file": m.get("asset_file"),
            "source": m.get("source", "case"),
            "used_in_figures": (usage_by_asset or {}).get(aid, []),
        })
    return {
        "schema_version": "2.0",
        "case_id": case_id,
        "style_name": style.get("name"),
        "assets": entries,
        "gaps": gaps or [],
        "raster_assets": raster_assets or [],
        "reuse_rule": "reuse exact asset_id -> semantic_role -> shape & palette_index across all existing, replaced, and newly added figures",
    }
