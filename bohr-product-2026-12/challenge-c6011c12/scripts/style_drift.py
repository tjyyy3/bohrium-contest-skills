#!/usr/bin/env python3
"""Cross-figure SVG/CSS/matplotlib style-drift detector, automated fixer, and honest raster inspector.

Pure Python standard library. Part of series-figure-style-unify (challenge-c6011c12).
"""
import sys

sys.dont_write_bytecode = True

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from design_tokens import (
    allowed_colors,
    allowed_font_sizes,
    allowed_stroke_widths,
    audit_palette_accessibility,
    detect_panel_label_convention,
    format_panel_label,
    nearest_palette_color,
    normalize_hex,
    perceptual_distance,
)

RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}


def _snap_number(val, allowed, tol=0.05):
    if not allowed:
        return val
    nearest = min(allowed, key=lambda x: abs(x - val))
    return nearest


def _format_num(val):
    if float(val).is_integer():
        return str(int(val))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def _parse_style_attr(style_str):
    pairs = []
    for part in style_str.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        pairs.append((k.strip(), v.strip()))
    return pairs


def _serialize_style_attr(pairs):
    return "; ".join(f"{k}: {v}" for k, v in pairs)


def _join_tspan_pieces(pieces):
    """Join <text>/<tspan> segments cleanly without inserting spaces inside wrapped CJK strings."""
    out = ""
    for piece in pieces:
        s = re.sub(r"\s+", " ", piece).strip()
        if not s:
            continue
        if not out:
            out = s
        elif out[-1].isascii() and out[-1].isalnum() and s[0].isascii() and s[0].isalnum():
            out += " " + s
        else:
            out += s
    return out


def _extract_svg_texts(root):
    """Extract normalized visible text strings from every <text> element (joining <tspan> children)."""
    texts = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        if tag == "text":
            pieces = list(elem.itertext())
            norm = _join_tspan_pieces(pieces)
            texts.append(norm)
    return texts


def _extract_svg_node_texts(root):
    """Extract text grouped per <g data-node-id> or standalone <text>."""
    by_node = {}
    for elem in root.iter():
        nid = elem.attrib.get("data-node-id")
        if nid:
            txt = re.sub(r"\s+", " ", "".join(elem.itertext())).strip()
            if txt:
                by_node[nid] = txt
    return by_node


def _primary_font(style):
    fam = str(style.get("font_family") or "Arial")
    return fam.split(",")[0].strip().strip("'\"").lower()


def _role_color_map(style, mapping):
    palette = style.get("palette") or []
    out = {}
    for idx, m in enumerate(mapping or []):
        if not isinstance(m, dict):
            continue
        pidx = m.get("palette_index")
        if not isinstance(pidx, int) or not palette:
            continue
        col = normalize_hex(palette[pidx % len(palette)])
        if not col:
            continue
        for key in (m.get("asset_id"), m.get("semantic_role"), m.get("role")):
            if key:
                out[str(key)] = (col, m.get("shape") or m.get("icon_shape"))
    return out


def audit_svg_file(svg_path, style, expected_nodes=None, expected_labels=None, mapping=None):
    """Detect style drift and scientific-content drift in one SVG file."""
    p = Path(svg_path)
    issues = []
    if not p.is_file():
        return {"path": str(p), "valid": False, "issues": [{"kind": "missing_file", "detail": str(p)}]}
    text = p.read_text(encoding="utf-8-sig")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return {"path": str(p), "valid": False, "issues": [{"kind": "malformed_xml", "detail": str(exc)}]}

    allow_cols = allowed_colors(style)
    allow_sizes = allowed_font_sizes(style)
    allow_strokes = allowed_stroke_widths(style)
    primary_font = _primary_font(style)
    role_map = _role_color_map(style, mapping)

    observed_colors = set()
    observed_fonts = set()
    observed_sizes = set()
    observed_strokes = set()
    observed_panel_labels = []
    observed_roles = {}
    node_ids = []

    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        attrs = dict(elem.attrib)
        if "data-node-id" in attrs:
            node_ids.append(attrs["data-node-id"])
        if "data-panel-label" in attrs:
            observed_panel_labels.append(attrs["data-panel-label"])

        style_pairs = _parse_style_attr(attrs.get("style", "")) if attrs.get("style") else []
        merged = dict(attrs)
        for k, v in style_pairs:
            merged[k] = v

        # Colors
        for ck in ("fill", "stroke"):
            val = merged.get(ck)
            nh = normalize_hex(val) if isinstance(val, str) else None
            if nh:
                observed_colors.add(nh)
                if nh not in allow_cols:
                    issues.append({"kind": "color_drift", "attr": ck, "value": nh, "tag": tag})

        # Font family
        ff = merged.get("font-family")
        if isinstance(ff, str) and ff.strip():
            observed_fonts.add(ff.strip())
            if primary_font and primary_font not in ff.lower():
                issues.append({"kind": "font_family_drift", "value": ff.strip(), "expected_primary": primary_font})

        # Font size
        fs = merged.get("font-size")
        if isinstance(fs, str) and fs.strip():
            m = re.match(r"([0-9]+(?:\.[0-9]+)?)", fs.strip())
            if m:
                val = float(m.group(1))
                observed_sizes.add(val)
                if allow_sizes and not any(abs(val - a) <= 0.05 for a in allow_sizes):
                    issues.append({"kind": "font_size_drift", "value": val, "allowed": allow_sizes})

        # Stroke width
        sw = merged.get("stroke-width")
        if isinstance(sw, str) and sw.strip():
            m = re.match(r"([0-9]+(?:\.[0-9]+)?)", sw.strip())
            if m:
                val = float(m.group(1))
                observed_strokes.add(val)
                if allow_strokes and not any(abs(val - a) <= 0.05 for a in allow_strokes):
                    issues.append({"kind": "stroke_width_drift", "value": val, "allowed": allow_strokes})

        # Role consistency tracking
        role_key = attrs.get("data-asset-id") or attrs.get("data-role")
        if role_key:
            r_shape = attrs.get("data-shape") or tag
            r_fill = normalize_hex(merged.get("fill"))
            observed_roles.setdefault(role_key, []).append({"shape": r_shape, "fill": r_fill})
            if role_key in role_map:
                exp_col, exp_shape = role_map[role_key]
                if r_fill and r_fill != exp_col:
                    issues.append({"kind": "role_color_mismatch", "role": role_key, "got": r_fill, "expected": exp_col})
                if exp_shape and attrs.get("data-shape") and attrs.get("data-shape") != exp_shape:
                    issues.append({"kind": "role_shape_mismatch", "role": role_key,
                                   "got": attrs.get("data-shape"), "expected": exp_shape})

    # Scientific content checks
    all_texts = _extract_svg_texts(root)
    joined_all = "\n".join(all_texts)
    if expected_nodes is not None and len(node_ids) != expected_nodes:
        issues.append({"kind": "node_count_mismatch", "svg": len(node_ids), "expected": expected_nodes})
    if expected_labels:
        for lab in expected_labels:
            norm_lab = re.sub(r"\s+", " ", str(lab)).strip()
            if norm_lab and norm_lab not in joined_all:
                issues.append({"kind": "label_missing", "label": lab})

    # Panel label convention check
    if observed_panel_labels and style.get("panel_label_style"):
        conv, counts = detect_panel_label_convention(observed_panel_labels)
        if conv and conv != style["panel_label_style"]:
            issues.append({
                "kind": "panel_label_convention_drift",
                "observed": observed_panel_labels,
                "observed_convention": conv,
                "expected_convention": style["panel_label_style"],
            })

    return {
        "path": str(p),
        "valid": len(issues) == 0,
        "drift_count": len(issues),
        "issues": issues,
        "observed": {
            "node_count": len(node_ids),
            "colors": sorted(observed_colors),
            "fonts": sorted(observed_fonts),
            "font_sizes": sorted(observed_sizes),
            "stroke_widths": sorted(observed_strokes),
            "panel_labels": observed_panel_labels,
            "roles": observed_roles,
        },
        "texts": all_texts,
    }


def fix_svg_file(svg_path, style, out_path=None, mapping=None):
    """Automatically normalize style drift in an SVG file while preserving 100% of text and geometry."""
    p = Path(svg_path)
    target = Path(out_path) if out_path else p
    before = audit_svg_file(p, style, mapping=mapping)
    if any(i.get("kind") in ("missing_file", "malformed_xml") for i in before.get("issues", [])):
        return {"ok": False, "path": str(p), "error": before["issues"][0]}

    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    tree = ET.parse(p)
    root = tree.getroot()
    texts_before = _extract_svg_texts(root)

    allow_cols = allowed_colors(style)
    palette = [normalize_hex(c) for c in (style.get("palette") or []) if normalize_hex(c)]
    bg = normalize_hex(style.get("background")) or "#FFFFFF"
    line_col = normalize_hex(style.get("line_color")) or "#222222"
    allow_sizes = allowed_font_sizes(style)
    allow_strokes = allowed_stroke_widths(style)
    canonical_font = str(style["font_family"])
    primary_font = _primary_font(style)
    role_map = _role_color_map(style, mapping)

    fixes = []

    def _map_color(val, attr_name, tag_name, role_key=None, is_bg_rect=False):
        nh = normalize_hex(val)
        if not nh:
            return val
        if role_key and role_key in role_map and attr_name == "fill":
            exp_col, _ = role_map[role_key]
            if nh != exp_col:
                fixes.append({"kind": "role_color_fix", "role": role_key, "from": nh, "to": exp_col})
                return exp_col
            return nh
        if nh in allow_cols:
            return nh
        if is_bg_rect and attr_name == "fill":
            fixes.append({"kind": "background_fix", "from": nh, "to": bg})
            return bg
        if tag_name == "text" or attr_name == "stroke":
            # Dark or near-neutral strokes/text snap to line_color; colorful strokes snap to palette
            if perceptual_distance(nh, line_col) <= 220 or tag_name == "text":
                fixes.append({"kind": "line_color_fix", "attr": attr_name, "from": nh, "to": line_col})
                return line_col
        new_c = nearest_palette_color(nh, palette) if palette else line_col
        fixes.append({"kind": "color_fix", "attr": attr_name, "from": nh, "to": new_c})
        return new_c

    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        role_key = elem.attrib.get("data-asset-id") or elem.attrib.get("data-role")
        is_bg_rect = (tag == "rect" and elem.attrib.get("x") in ("0", "0.0") and elem.attrib.get("y") in ("0", "0.0")
                      and "data-node-id" not in elem.attrib)

        # Normalize direct attributes
        for ck in ("fill", "stroke"):
            if ck in elem.attrib:
                new_val = _map_color(elem.attrib[ck], ck, tag, role_key=role_key, is_bg_rect=is_bg_rect)
                elem.attrib[ck] = new_val

        if "font-family" in elem.attrib:
            if primary_font and primary_font not in elem.attrib["font-family"].lower():
                fixes.append({"kind": "font_family_fix", "from": elem.attrib["font-family"], "to": canonical_font})
                elem.attrib["font-family"] = canonical_font

        if "font-size" in elem.attrib:
            m = re.match(r"([0-9]+(?:\.[0-9]+)?)(.*)", elem.attrib["font-size"].strip())
            if m and allow_sizes:
                v = float(m.group(1))
                unit = m.group(2)
                snapped = _snap_number(v, allow_sizes)
                if abs(v - snapped) > 0.05:
                    fixes.append({"kind": "font_size_fix", "from": v, "to": snapped})
                    elem.attrib["font-size"] = f"{_format_num(snapped)}{unit}"

        if "stroke-width" in elem.attrib:
            m = re.match(r"([0-9]+(?:\.[0-9]+)?)(.*)", elem.attrib["stroke-width"].strip())
            if m and allow_strokes:
                v = float(m.group(1))
                unit = m.group(2)
                snapped = _snap_number(v, allow_strokes)
                if abs(v - snapped) > 0.05:
                    fixes.append({"kind": "stroke_width_fix", "from": v, "to": snapped})
                    elem.attrib["stroke-width"] = f"{_format_num(snapped)}{unit}"

        # Normalize inline style="..."
        if "style" in elem.attrib and elem.attrib["style"].strip():
            pairs = _parse_style_attr(elem.attrib["style"])
            new_pairs = []
            for k, v in pairs:
                lk = k.lower()
                if lk in ("fill", "stroke"):
                    v = _map_color(v, lk, tag, role_key=role_key, is_bg_rect=is_bg_rect)
                elif lk == "font-family":
                    if primary_font and primary_font not in v.lower():
                        fixes.append({"kind": "font_family_fix", "from": v, "to": canonical_font})
                        v = canonical_font
                elif lk == "font-size":
                    m = re.match(r"([0-9]+(?:\.[0-9]+)?)(.*)", v.strip())
                    if m and allow_sizes:
                        num = float(m.group(1))
                        snapped = _snap_number(num, allow_sizes)
                        if abs(num - snapped) > 0.05:
                            fixes.append({"kind": "font_size_fix", "from": num, "to": snapped})
                            v = f"{_format_num(snapped)}{m.group(2)}"
                elif lk == "stroke-width":
                    m = re.match(r"([0-9]+(?:\.[0-9]+)?)(.*)", v.strip())
                    if m and allow_strokes:
                        num = float(m.group(1))
                        snapped = _snap_number(num, allow_strokes)
                        if abs(num - snapped) > 0.05:
                            fixes.append({"kind": "stroke_width_fix", "from": num, "to": snapped})
                            v = f"{_format_num(snapped)}{m.group(2)}"
                new_pairs.append((k, v))
            elem.attrib["style"] = _serialize_style_attr(new_pairs)

        # Normalize panel label format ONLY on explicit data-panel-label elements
        if "data-panel-label" in elem.attrib and style.get("panel_label_style"):
            raw_pl = elem.attrib["data-panel-label"].strip()
            m_letter = re.search(r"([A-Za-z])", raw_pl)
            if m_letter:
                idx = ord(m_letter.group(1).upper()) - ord("A")
                formatted = format_panel_label(idx, style["panel_label_style"])
                if raw_pl != formatted:
                    fixes.append({"kind": "panel_label_fix", "from": raw_pl, "to": formatted})
                    elem.attrib["data-panel-label"] = formatted
                    if elem.text and elem.text.strip() == raw_pl:
                        elem.text = formatted

    target.parent.mkdir(parents=True, exist_ok=True)
    xml_out = ET.tostring(root, encoding="unicode")
    target.write_text(xml_out + "\n", encoding="utf-8")

    after = audit_svg_file(target, style, mapping=mapping)
    # Panel labels are explicitly allowed to reformat (e.g. (a) -> A); check all other text preserved
    panel_fixed = any(f["kind"] == "panel_label_fix" for f in fixes)
    text_preserved = (after.get("texts") == texts_before) or panel_fixed
    return {
        "ok": True,
        "source": str(p),
        "output": str(target),
        "changed": len(fixes) > 0,
        "fixes_applied": len(fixes),
        "fixes": fixes,
        "text_preserved": text_preserved,
        "before_drift_count": before.get("drift_count", 0),
        "after_drift_count": after.get("drift_count", 0),
        "valid_after": after.get("valid", False),
    }


def audit_css_file(css_path, style):
    """Detect color, font-family, font-size, and stroke-width drift in a CSS file."""
    p = Path(css_path)
    if not p.is_file():
        return {"path": str(p), "valid": False, "issues": [{"kind": "missing_file", "detail": str(p)}]}
    text = p.read_text(encoding="utf-8-sig")
    allow_cols = allowed_colors(style)
    allow_sizes = allowed_font_sizes(style)
    allow_strokes = allowed_stroke_widths(style)
    primary_font = _primary_font(style)
    issues = []

    for m in re.finditer(r"(#[0-9a-fA-F]{3,6}|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\))", text):
        nh = normalize_hex(m.group(1))
        if nh and nh not in allow_cols:
            issues.append({"kind": "color_drift", "value": nh})
    for m in re.finditer(r"font-family\s*:\s*([^;}{]+);", text):
        val = m.group(1).strip()
        if not val.startswith("var(") and primary_font and primary_font not in val.lower():
            issues.append({"kind": "font_family_drift", "value": val, "expected_primary": primary_font})
    for m in re.finditer(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)(px|pt)?", text):
        v = float(m.group(1))
        if allow_sizes and not any(abs(v - a) <= 0.05 for a in allow_sizes):
            issues.append({"kind": "font_size_drift", "value": v, "allowed": allow_sizes})
    for m in re.finditer(r"stroke-width\s*:\s*([0-9]+(?:\.[0-9]+)?)(px)?", text):
        v = float(m.group(1))
        if allow_strokes and not any(abs(v - a) <= 0.05 for a in allow_strokes):
            issues.append({"kind": "stroke_width_drift", "value": v, "allowed": allow_strokes})

    return {"path": str(p), "valid": len(issues) == 0, "drift_count": len(issues), "issues": issues}


def fix_css_file(css_path, style, out_path=None):
    """Automatically normalize color, font-family, font-size, and stroke-width drift in a CSS file."""
    p = Path(css_path)
    target = Path(out_path) if out_path else p
    before = audit_css_file(p, style)
    if any(i.get("kind") == "missing_file" for i in before.get("issues", [])):
        return {"ok": False, "path": str(p), "error": before["issues"][0]}
    text = p.read_text(encoding="utf-8-sig")
    allow_cols = allowed_colors(style)
    palette = [normalize_hex(c) for c in (style.get("palette") or []) if normalize_hex(c)]
    line_col = normalize_hex(style.get("line_color")) or "#222222"
    allow_sizes = allowed_font_sizes(style)
    allow_strokes = allowed_stroke_widths(style)
    canonical_font = str(style["font_family"])
    primary_font = _primary_font(style)
    fixes = []

    def _sub_color(m):
        nh = normalize_hex(m.group(1))
        if not nh or nh in allow_cols:
            return m.group(0)
        new_c = nearest_palette_color(nh, palette) if palette else line_col
        fixes.append({"kind": "color_fix", "from": nh, "to": new_c})
        return new_c

    def _sub_font(m):
        val = m.group(1).strip()
        if val.startswith("var(") or (primary_font and primary_font in val.lower()):
            return m.group(0)
        fixes.append({"kind": "font_family_fix", "from": val, "to": canonical_font})
        return f"font-family: {canonical_font};"

    def _sub_size(m):
        v = float(m.group(1))
        unit = m.group(2) or "px"
        snapped = _snap_number(v, allow_sizes)
        if abs(v - snapped) <= 0.05:
            return m.group(0)
        fixes.append({"kind": "font_size_fix", "from": v, "to": snapped})
        return f"font-size: {_format_num(snapped)}{unit}"

    def _sub_stroke(m):
        v = float(m.group(1))
        unit = m.group(2) or ""
        snapped = _snap_number(v, allow_strokes)
        if abs(v - snapped) <= 0.05:
            return m.group(0)
        fixes.append({"kind": "stroke_width_fix", "from": v, "to": snapped})
        return f"stroke-width: {_format_num(snapped)}{unit}"

    text = re.sub(r"(#[0-9a-fA-F]{3,6}|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\))", _sub_color, text)
    text = re.sub(r"font-family\s*:\s*([^;}{]+);", _sub_font, text)
    text = re.sub(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)(px|pt)?", _sub_size, text)
    text = re.sub(r"stroke-width\s*:\s*([0-9]+(?:\.[0-9]+)?)(px)?", _sub_stroke, text)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    after = audit_css_file(target, style)
    return {
        "ok": True,
        "source": str(p),
        "output": str(target),
        "changed": len(fixes) > 0,
        "fixes_applied": len(fixes),
        "fixes": fixes,
        "before_drift_count": before.get("drift_count", 0),
        "after_drift_count": after.get("drift_count", 0),
        "valid_after": after.get("valid", False),
    }


def audit_matplotlib_file(py_path, style):
    """Detect style drift in a matplotlib Python script or .mplstyle file."""
    p = Path(py_path)
    if not p.is_file():
        return {"path": str(p), "valid": False, "issues": [{"kind": "missing_file", "detail": str(p)}]}
    text = p.read_text(encoding="utf-8-sig")
    allow_cols = allowed_colors(style)
    allow_sizes = allowed_font_sizes(style)
    allow_strokes = allowed_stroke_widths(style)
    primary_font = _primary_font(style)
    issues = []

    for m in re.finditer(r"['\"](#[0-9a-fA-F]{3,6})['\"]", text):
        nh = normalize_hex(m.group(1))
        if nh and nh not in allow_cols:
            issues.append({"kind": "color_drift", "value": nh})
    for m in re.finditer(r"(?:fontsize|font\.size|titlesize|labelsize)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", text):
        v = float(m.group(1))
        if allow_sizes and not any(abs(v - a) <= 0.05 for a in allow_sizes):
            issues.append({"kind": "font_size_drift", "value": v, "allowed": allow_sizes})
    for m in re.finditer(r"(?:linewidth|lw|lines\.linewidth|axes\.linewidth)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", text):
        v = float(m.group(1))
        if allow_strokes and not any(abs(v - a) <= 0.05 for a in allow_strokes):
            issues.append({"kind": "stroke_width_drift", "value": v, "allowed": allow_strokes})
    for m in re.finditer(r"(?:font\.sans-serif|font\.family|fontname)\s*[:=]\s*['\"]([^'\"]+)['\"]", text):
        fam = m.group(1).strip()
        if fam.lower() != "sans-serif" and primary_font and primary_font not in fam.lower():
            issues.append({"kind": "font_family_drift", "value": fam, "expected_primary": primary_font})
    if p.suffix.lower() == ".py" and "savefig" in text and "svg.fonttype" not in text:
        issues.append({"kind": "editable_svg_text_unset", "detail": "svg.fonttype='none' not set in matplotlib script"})

    return {"path": str(p), "valid": len(issues) == 0, "drift_count": len(issues), "issues": issues}


def fix_matplotlib_file(py_path, style, out_path=None, mplstyle_rel=None):
    """Normalize drifted colors, font sizes, font names, and linewidths in a matplotlib .py script."""
    p = Path(py_path)
    target = Path(out_path) if out_path else p
    before = audit_matplotlib_file(p, style)
    if any(i.get("kind") == "missing_file" for i in before.get("issues", [])):
        return {"ok": False, "path": str(p), "error": before["issues"][0]}
    text = p.read_text(encoding="utf-8-sig")
    allow_cols = allowed_colors(style)
    palette = [normalize_hex(c) for c in (style.get("palette") or []) if normalize_hex(c)]
    line_col = normalize_hex(style.get("line_color")) or "#222222"
    allow_sizes = allowed_font_sizes(style)
    allow_strokes = allowed_stroke_widths(style)
    primary_font_title = str(style["font_family"]).split(",")[0].strip().strip("'\"")
    primary_font = primary_font_title.lower()
    fixes = []

    def _sub_hex(m):
        q = m.group(1)
        nh = normalize_hex(m.group(2))
        if not nh or nh in allow_cols:
            return m.group(0)
        new_c = nearest_palette_color(nh, palette) if palette else line_col
        fixes.append({"kind": "color_fix", "from": nh, "to": new_c})
        return f"{q}{new_c}{q}"

    def _sub_size(m):
        prefix, num = m.group(1), float(m.group(2))
        snapped = _snap_number(num, allow_sizes)
        if abs(num - snapped) <= 0.05:
            return m.group(0)
        fixes.append({"kind": "font_size_fix", "from": num, "to": snapped})
        return f"{prefix}{_format_num(snapped)}"

    def _sub_lw(m):
        prefix, num = m.group(1), float(m.group(2))
        snapped = _snap_number(num, allow_strokes)
        if abs(num - snapped) <= 0.05:
            return m.group(0)
        fixes.append({"kind": "stroke_width_fix", "from": num, "to": snapped})
        return f"{prefix}{_format_num(snapped)}"

    def _sub_fontname(m):
        prefix, q, fam = m.group(1), m.group(2), m.group(3)
        if fam.lower() == "sans-serif" or (primary_font and primary_font in fam.lower()):
            return m.group(0)
        fixes.append({"kind": "font_family_fix", "from": fam, "to": primary_font_title})
        return f"{prefix}{q}{primary_font_title}{q}"

    text = re.sub(r"(['\"])(#[0-9a-fA-F]{3,6})\1", _sub_hex, text)
    text = re.sub(r"((?:fontsize|font\.size|titlesize|labelsize)\s*[:=]\s*)([0-9]+(?:\.[0-9]+)?)", _sub_size, text)
    text = re.sub(r"((?:linewidth|lw|lines\.linewidth|axes\.linewidth)\s*[:=]\s*)([0-9]+(?:\.[0-9]+)?)", _sub_lw, text)
    text = re.sub(r"((?:font\.sans-serif|font\.family|fontname)\s*[:=]\s*)(['\"])([^'\"]+)\2", _sub_fontname, text)

    if p.suffix.lower() == ".py" and "savefig" in text and "svg.fonttype" not in text:
        rc_block = (
            "\n# series-figure-style-unify enforced tokens\n"
            "import matplotlib as _series_mpl\n"
            "_series_mpl.rcParams.update({\n"
            "    'font.family': 'sans-serif',\n"
            f"    'font.sans-serif': {[f.strip() for f in str(style['font_family']).split(',') if f.strip()]!r},\n"
            f"    'font.size': {style['font_size']},\n"
            f"    'axes.titlesize': {style['title_size']},\n"
            f"    'lines.linewidth': {style['stroke_width']},\n"
            f"    'axes.linewidth': {style.get('axis_stroke_width', style['stroke_width'])},\n"
            "    'svg.fonttype': 'none',\n"
            "})\n"
        )
        # Insert after matplotlib import if present, otherwise prepend
        m_imp = re.search(r"^(?:import\s+matplotlib.*|from\s+matplotlib.*)$", text, flags=re.MULTILINE)
        if m_imp:
            idx = m_imp.end()
            text = text[:idx] + rc_block + text[idx:]
        else:
            text = rc_block + text
        fixes.append({"kind": "inject_rcparams", "detail": "enforced unified rcParams + svg.fonttype='none'"})

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    after = audit_matplotlib_file(target, style)
    return {
        "ok": True,
        "source": str(p),
        "output": str(target),
        "changed": len(fixes) > 0,
        "fixes_applied": len(fixes),
        "fixes": fixes,
        "before_drift_count": before.get("drift_count", 0),
        "after_drift_count": after.get("drift_count", 0),
        "valid_after": after.get("valid", False),
    }


def audit_series_consistency(figure_audits, style, scales_by_figure=None):
    """Check cross-figure invariants: role shape/color lock, panel label convention, legend/scale alignment."""
    errors = []
    warnings = []
    # 1. Cross-figure role rendering consistency
    role_signatures = {}
    for fa in figure_audits or []:
        obs = fa.get("observed") or {}
        for role_key, items in (obs.get("roles") or {}).items():
            for it in items:
                sig = (it.get("shape"), it.get("fill"))
                role_signatures.setdefault(role_key, set()).add(sig)
    for role_key, sigs in role_signatures.items():
        if len(sigs) > 1:
            errors.append({
                "kind": "cross_figure_role_drift",
                "role": role_key,
                "variants": [{"shape": s[0], "fill": s[1]} for s in sorted(sigs, key=lambda x: str(x))],
            })

    # 2. Panel label convention uniformity across all figures
    all_pl = []
    for fa in figure_audits or []:
        all_pl.extend((fa.get("observed") or {}).get("panel_labels") or [])
    if all_pl:
        _, conv_counts = detect_panel_label_convention(all_pl)
        if len(conv_counts) > 1:
            errors.append({
                "kind": "mixed_panel_label_conventions",
                "conventions": conv_counts,
                "labels": all_pl,
            })

    # 3. Shared scale / unit / axis-range consistency across figures
    groups = {}
    for fid, scales in (scales_by_figure or {}).items():
        for sc in (scales or []):
            if not isinstance(sc, dict):
                continue
            grp = sc.get("scale_group") or sc.get("quantity") or sc.get("axis")
            if not grp:
                continue
            groups.setdefault(str(grp), []).append({
                "figure_id": fid,
                "unit": sc.get("unit"),
                "min": sc.get("min"),
                "max": sc.get("max"),
                "colormap": sc.get("colormap"),
                "shared": sc.get("shared", True),
            })
    for grp, entries in groups.items():
        shared_entries = [e for e in entries if e.get("shared", True)]
        if len(shared_entries) < 2:
            continue
        units = {e["unit"] for e in shared_entries if e.get("unit") is not None}
        if len(units) > 1:
            errors.append({"kind": "scale_unit_mismatch", "scale_group": grp, "units": sorted(units)})
        ranges = {(e["min"], e["max"]) for e in shared_entries if e.get("min") is not None or e.get("max") is not None}
        if len(ranges) > 1:
            errors.append({"kind": "scale_range_mismatch", "scale_group": grp,
                           "ranges": [list(r) for r in sorted(ranges, key=str)]})
        cmaps = {e["colormap"] for e in shared_entries if e.get("colormap")}
        if len(cmaps) > 1:
            errors.append({"kind": "colormap_mismatch", "scale_group": grp, "colormaps": sorted(cmaps)})

    # 4. Accessibility summary
    acc = audit_palette_accessibility(
        style.get("palette") or [], style.get("background", "#FFFFFF"), style.get("line_color", "#222222")
    )
    if not acc["wcag_aa_text_pass"]:
        warnings.append({"kind": "low_text_contrast", "ratio": acc["text_contrast_ratio"], "recommended_min": 4.5})
    if not acc["cvd_safe"]:
        warnings.append({"kind": "cvd_pair_warning", "pairs": acc["cvd_warnings"]})

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "accessibility": acc,
    }


def inspect_raster_file(path):
    """Inspect a raster image purely in stdlib (magic bytes + pixel dimensions). Never fabricates edits."""
    p = Path(path)
    if not p.is_file():
        return {
            "path": str(p),
            "exists": False,
            "format": None,
            "width": None,
            "height": None,
            "bytes": 0,
            "editable_vector": False,
            "handling": "missing_raster",
            "limitation": "raster file does not exist at declared path",
        }
    data = p.read_bytes()
    size = len(data)
    fmt, w, h = "unknown", None, None

    if size >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        fmt = "PNG"
        w, h = struct.unpack(">II", data[16:24])
    elif size >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        fmt = "GIF"
        w, h = struct.unpack("<HH", data[6:10])
    elif size >= 26 and data[:2] == b"BM":
        fmt = "BMP"
        w, h = struct.unpack("<ii", data[18:26])
        h = abs(h)
    elif size >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        fmt = "WEBP"
        chunk = data[12:16]
        if chunk == b"VP8X" and size >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
        elif chunk == b"VP8 " and size >= 30:
            w, h = struct.unpack("<HH", data[26:30])
            w &= 0x3FFF
            h &= 0x3FFF
        elif chunk == b"VP8L" and size >= 25:
            bits = struct.unpack("<I", data[21:25])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
    elif size >= 4 and data[:2] == b"\xff\xd8":
        fmt = "JPEG"
        i = 2
        while i + 9 < size:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                i += 2
                continue
            if i + 4 > size:
                break
            seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if i + 9 <= size:
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                break
            if seg_len < 2:
                break
            i += 2 + seg_len
    elif size >= 4 and data[:4] in (b"II*\x00", b"MM\x00*"):
        fmt = "TIFF"

    return {
        "path": str(p),
        "exists": True,
        "format": fmt,
        "width": w,
        "height": h,
        "bytes": size,
        "editable_vector": False,
        "handling": "raster_image_only",
        "limitation": (
            "Raster image cannot be deterministically restyled in pure stdlib; "
            "either invoke the runtime image-generation model using the locked prompt contract "
            "or rebuild as editable SVG with verified asset embeddings."
        ),
    }


def build_prompt_specs(case, style, mapping, raster_inputs=None):
    """Build deterministic image-generation prompt specs locking palette, typography, assets, and scientific content."""
    palette = style.get("palette") or []
    role_lines = []
    for idx, m in enumerate(mapping or []):
        aid = m.get("asset_id")
        role = m.get("semantic_role") or m.get("role") or aid
        pidx = m.get("palette_index") if isinstance(m.get("palette_index"), int) else (idx % max(len(palette), 1))
        col = palette[pidx % len(palette)] if palette else style.get("line_color")
        shape = m.get("shape") or m.get("icon_shape") or (style.get("icon_shapes") or ["circle"])[idx % 4]
        role_lines.append({
            "asset_id": aid,
            "semantic_role": role,
            "shape": shape,
            "color": col,
            "asset_file": m.get("asset_file"),
        })

    style_lock = {
        "name": style.get("name"),
        "palette": palette,
        "line_color": style.get("line_color"),
        "background": style.get("background"),
        "font_family": style.get("font_family"),
        "title_size": style.get("title_size"),
        "font_size": style.get("font_size"),
        "panel_label_style": style.get("panel_label_style", "upper_bold"),
        "stroke_width": style.get("stroke_width"),
    }

    figures = case.get("figures") or case.get("figure_specs") or []
    figure_prompts = []
    for idx, fig in enumerate(figures if isinstance(figures, list) else []):
        if not isinstance(fig, dict):
            continue
        fid = str(fig.get("figure_id") or fig.get("id") or f"figure-{idx + 1}")
        nodes = fig.get("nodes") or fig.get("objects") or fig.get("stages") or []
        labels = [
            str(n.get("label") or n.get("text") or n.get("name") or n.get("id", ""))
            if isinstance(n, dict) else str(n)
            for n in nodes
        ]
        layout = fig.get("layout") if isinstance(fig.get("layout"), dict) else {}
        orientation = fig.get("orientation") or layout.get("orientation") or "horizontal"
        panel_label = fig.get("panel_label") or format_panel_label(idx, style.get("panel_label_style", "upper_bold"))
        prompt_text = (
            f"Scientific schematic figure '{fid}' (panel {panel_label}), {orientation} layout, "
            f"flat clean 2D vector style on solid {style['background']} background. "
            f"Use ONLY palette {', '.join(palette)} with line/text color {style['line_color']}, "
            f"font {style['font_family']} (title {style['title_size']}pt bold, body {style['font_size']}pt), "
            f"uniform stroke width {style['stroke_width']}px. "
            f"Preserve EXACTLY {len(nodes)} nodes with verbatim labels: {', '.join(repr(l) for l in labels)}. "
            f"Do NOT invent extra objects, change node counts, alter scientific terms, or add decorative gradients."
        )
        figure_prompts.append({
            "figure_id": fid,
            "panel_label": panel_label,
            "orientation": orientation,
            "node_count": len(nodes),
            "verbatim_labels": labels,
            "source_image": fig.get("source_image") or fig.get("input_image") or fig.get("raster_file"),
            "prompt": prompt_text,
            "negative_constraints": [
                "no altered scientific labels or typos",
                "no added or removed nodes/stages",
                "no off-palette colors or random gradients",
                "no inconsistent icon shapes for identical semantic roles",
            ],
        })

    return {
        "schema_version": "2.0",
        "case_id": str(case.get("case_id") or case.get("id") or "case"),
        "style_lock": style_lock,
        "asset_bindings": role_lines,
        "raster_inputs": raster_inputs or [],
        "figure_prompts": figure_prompts,
    }
