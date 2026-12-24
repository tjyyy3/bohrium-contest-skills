#!/usr/bin/env python3
"""Series-figure asset reuse and style unification toolkit for challenge-c6011c12.

Commands:
  build          --case CASE --out OUT [--existing-style STYLE.json] [--existing-mapping MAP.json] [--render-png]
  check          --case CASE --out OUT
  style          --case CASE --out STYLE.json [--existing-style STYLE.json]
  extract        --sources FILE [FILE ...] --out STYLE.json
  audit          --style STYLE.json --files FILE [FILE ...] [--mapping MAPPING.json]
  fix            --style STYLE.json --files FILE [FILE ...] --out-dir DIR [--mapping MAPPING.json]
  inspect-raster --files FILE [FILE ...]
  prompt-spec    --case CASE --style STYLE.json --out PROMPT_SPECS.json [--mapping MAPPING.json]

Pure Python standard library. PNG preview rendering is optional and only attempted when
an SVG rasterizer (cairosvg, svglib, rsvg-convert, resvg, or inkscape) is available;
otherwise the limitation is reported honestly without fabricating PNG outputs.
"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from contract_utils import bind_output_contract, validate_contract_compliance  # noqa: E402
from design_tokens import (  # noqa: E402
    DEFAULT_STYLE,
    audit_palette_accessibility,
    build_design_tokens_manifest,
    export_asset_manifest,
    export_css_stylesheet,
    export_mplstyle,
    extract_tokens_from_sources,
    format_panel_label,
    normalize_hex,
    resolve_style,
)
from style_drift import (  # noqa: E402
    RASTER_EXTENSIONS,
    audit_css_file,
    audit_matplotlib_file,
    audit_series_consistency,
    audit_svg_file,
    build_prompt_specs,
    fix_css_file,
    fix_matplotlib_file,
    fix_svg_file,
    inspect_raster_file,
)

SHAPES = {"circle", "rounded-rect", "rect", "diamond", "triangle", "hexagon"}
ORIENTATIONS = {"horizontal", "vertical", "grid"}


def load_json(path, errors=None, code="read_error"):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        if errors is not None:
            errors.append({"code": code, "path": str(path), "detail": str(exc)})
        return None


def dump_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def node_label(node):
    for k in ("label", "text", "name", "title", "scientific_label"):
        if isinstance(node, dict) and node.get(k) not in (None, ""):
            return str(node[k])
    return str(node.get("id", "")) if isinstance(node, dict) else str(node)


def node_id(node, index):
    if isinstance(node, dict) and node.get("id") not in (None, ""):
        return str(node["id"])
    return f"n{index + 1}"


def figure_id(fig, index):
    if isinstance(fig, dict):
        for k in ("figure_id", "id", "name", "stage"):
            if fig.get(k) not in (None, ""):
                return str(fig[k])
    return f"figure-{index + 1}"


def figure_nodes(fig):
    if not isinstance(fig, dict):
        return []
    for k in ("nodes", "objects", "stages"):
        val = fig.get(k)
        if isinstance(val, list):
            return val
    return []


def figure_edges(fig):
    if not isinstance(fig, dict):
        return []
    for k in ("edges", "links", "relations"):
        val = fig.get(k)
        if isinstance(val, list):
            return val
    return []


def _extract_existing_mapping(existing_style, existing_mapping):
    entries = []
    for src in (existing_mapping, existing_style):
        if not isinstance(src, dict):
            continue
        raw = src.get("asset_mapping") or src.get("mapping") or src.get("assets")
        if isinstance(raw, list):
            for e in raw:
                if isinstance(e, dict) and (e.get("asset_id") or e.get("id")):
                    item = dict(e)
                    item.setdefault("asset_id", item.get("id"))
                    item.setdefault("source", "existing_mapping")
                    entries.append(item)
    return entries


def build_mapping(case, figures, style, existing_style=None, existing_mapping=None):
    """Build deterministic reusable asset_mapping; preserve confirmed mappings and never invent missing ones."""
    assets = case.get("assets") or case.get("materials") or []
    given = case.get("mapping") or case.get("asset_mapping") or []
    palette = style.get("palette") or DEFAULT_STYLE["palette"]
    shapes = style.get("icon_shapes") or DEFAULT_STYLE["icon_shapes"]

    mapping = []
    by_id = {}

    def _upsert(entry):
        aid = entry.get("asset_id")
        if not aid:
            return
        if aid in by_id:
            prev = by_id[aid]
            for k, v in entry.items():
                if v is not None and prev.get(k) is None:
                    prev[k] = v
            return
        by_id[aid] = entry
        mapping.append(entry)

    # 1. Previously confirmed mappings take precedence so replaced/added figures stay locked
    for e in _extract_existing_mapping(existing_style, existing_mapping):
        _upsert(e)

    # 2. Case-provided explicit mappings
    if isinstance(given, dict):
        for aid, target in given.items():
            if isinstance(target, dict):
                entry = dict(target)
                entry.setdefault("asset_id", aid)
            else:
                entry = {"asset_id": aid, "semantic_role": str(target), "target": str(target)}
            entry.setdefault("source", "case_mapping")
            _upsert(entry)
    elif isinstance(given, list):
        for e in given:
            if isinstance(e, dict):
                entry = dict(e)
                entry.setdefault("asset_id", entry.get("id") or entry.get("asset"))
                entry.setdefault("source", "case_mapping")
                _upsert(entry)

    # 3. Asset metadata (file paths / roles) only enriches already-mapped entries or informs usage
    asset_meta = {}
    declared = []
    if isinstance(assets, list):
        for a in assets:
            if isinstance(a, dict):
                aid = a.get("asset_id") or a.get("id") or a.get("name")
                if aid:
                    declared.append(str(aid))
                    asset_meta[str(aid)] = a
            else:
                declared.append(str(a))
    elif isinstance(assets, dict):
        for aid, val in assets.items():
            declared.append(str(aid))
            if isinstance(val, dict):
                asset_meta[str(aid)] = val

    # 4. Derive from figure nodes when a node explicitly references asset_id / asset
    usage_by_asset = {}
    for fi, fig in enumerate(figures):
        fid = figure_id(fig, fi)
        for node in figure_nodes(fig):
            if not isinstance(node, dict):
                continue
            aid = node.get("asset_id") or node.get("asset")
            if not aid:
                continue
            aid = str(aid)
            usage_by_asset.setdefault(aid, [])
            if fid not in usage_by_asset[aid]:
                usage_by_asset[aid].append(fid)
            if aid not in by_id:
                meta = asset_meta.get(aid) or {}
                _upsert({
                    "asset_id": aid,
                    "semantic_role": node.get("role") or meta.get("role") or node_label(node),
                    "figure_ids": [fid],
                    "target": node_label(node),
                    "shape": node.get("shape") if node.get("shape") in SHAPES else None,
                    "asset_file": node.get("asset_file") or meta.get("asset_file") or meta.get("file"),
                    "source": "derived_from_node",
                })
            else:
                ent = by_id[aid]
                fids = ent.setdefault("figure_ids", [])
                if fid not in fids:
                    fids.append(fid)
                if not ent.get("asset_file"):
                    meta = asset_meta.get(aid) or {}
                    af = node.get("asset_file") or meta.get("asset_file") or meta.get("file")
                    if af:
                        ent["asset_file"] = af

    # 5. Deterministically assign missing shape / palette_index on mapped entries so cross-figure rendering is 100% locked
    for idx, entry in enumerate(mapping):
        meta = asset_meta.get(entry["asset_id"]) or {}
        if not entry.get("semantic_role"):
            entry["semantic_role"] = meta.get("role") or entry.get("role") or entry.get("target") or entry["asset_id"]
        if not entry.get("asset_file"):
            af = meta.get("asset_file") or meta.get("file")
            if af:
                entry["asset_file"] = af
        if entry.get("shape") not in SHAPES:
            cand = entry.get("icon_shape") or meta.get("shape")
            entry["shape"] = cand if cand in SHAPES else shapes[idx % len(shapes)]
        if not isinstance(entry.get("palette_index"), int):
            entry["palette_index"] = idx % max(len(palette), 1)
        if palette:
            entry["resolved_color"] = palette[entry["palette_index"] % len(palette)]

    # 6. Gaps: declared assets with no mapping and no node target (never invent!)
    gaps = []
    for aid in declared:
        if aid and aid not in by_id:
            gaps.append({
                "kind": "unmapped_asset",
                "asset_id": aid,
                "note": "asset declared in case but no mapping or node target provided; not invented",
            })

    return mapping, gaps, usage_by_asset


def _lookup_mapping_entry(mapping, node):
    if not isinstance(node, dict):
        return None
    for key in (node.get("asset_id"), node.get("asset"), node.get("role"), node.get("kind")):
        if not key:
            continue
        for m in mapping:
            if m.get("asset_id") == key or m.get("semantic_role") == key:
                return m
    return None


def pick_shape(style, mapping, node, idx):
    m = _lookup_mapping_entry(mapping, node)
    if m:
        for cand in (m.get("shape"), m.get("icon_shape")):
            if cand in SHAPES:
                return cand
    if isinstance(node, dict) and node.get("shape") in SHAPES:
        return node["shape"]
    shapes = style.get("icon_shapes") or DEFAULT_STYLE["icon_shapes"]
    return shapes[idx % len(shapes)]


def pick_color(style, mapping, node, idx):
    palette = style.get("palette") or DEFAULT_STYLE["palette"]
    m = _lookup_mapping_entry(mapping, node)
    if m and isinstance(m.get("palette_index"), int):
        return palette[m["palette_index"] % len(palette)]
    if isinstance(node, dict) and isinstance(node.get("color"), str):
        nh = normalize_hex(node["color"])
        if nh and nh in palette:
            return nh
    return palette[idx % len(palette)]


def _display_units(text):
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _wrap_label(label, max_units=22):
    """Wrap long scientific labels cleanly into <= 3 lines without dropping characters."""
    s = str(label)
    if _display_units(s) <= max_units:
        return [s]
    # Word-wrap for space-delimited Latin text; char-wrap for CJK / unbroken tokens
    if " " in s and all(ord(ch) < 128 for ch in s):
        words = s.split(" ")
        lines, cur = [], ""
        for w in words:
            cand = f"{cur} {w}".strip()
            if cur and _display_units(cand) > max_units:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        if cur:
            lines.append(cur)
        return lines
    lines, cur, units = [], "", 0
    for ch in s:
        u = 2 if ord(ch) > 127 else 1
        if cur and units + u > max_units:
            lines.append(cur)
            cur, units = ch, u
        else:
            cur += ch
            units += u
    if cur:
        lines.append(cur)
    return lines


def _hexagon_points(cx, cy, icon):
    r = icon / 2.0
    mx, my = cx + r, cy + r
    pts = []
    for deg in (0, 60, 120, 180, 240, 300):
        rad = math.radians(deg - 30)
        pts.append(f"{mx + r * math.cos(rad):.1f},{my + r * math.sin(rad):.1f}")
    return " ".join(pts)


def _edge_endpoints(pa, pb, icon):
    """Route connectors cleanly between icon borders based on relative geometry."""
    ax_c, ay_c = pa[2], pa[3]
    bx_c, by_c = pb[2], pb[3]
    dx, dy = bx_c - ax_c, by_c - ay_c
    half = icon / 2.0
    if abs(dx) >= abs(dy):
        if dx >= 0:
            return pa[0] + icon, ay_c, pb[0], by_c
        return pa[0], ay_c, pb[0] + icon, by_c
    if dy >= 0:
        return ax_c, pa[1] + icon, bx_c, pb[1]
    return ax_c, pa[1], bx_c, pb[1] + icon


def _render_mini_swatch(shape, x, y, size, color, line_color, stroke_w):
    if shape == "circle":
        return (f'<circle cx="{x + size / 2:.1f}" cy="{y + size / 2:.1f}" r="{size / 2:.1f}" '
                f'fill="{color}" stroke="{line_color}" stroke-width="{stroke_w}"/>')
    if shape == "diamond":
        return (f'<polygon points="{x + size / 2:.1f},{y:.1f} {x + size:.1f},{y + size / 2:.1f} '
                f'{x + size / 2:.1f},{y + size:.1f} {x:.1f},{y + size / 2:.1f}" '
                f'fill="{color}" stroke="{line_color}" stroke-width="{stroke_w}"/>')
    if shape == "triangle":
        return (f'<polygon points="{x + size / 2:.1f},{y:.1f} {x + size:.1f},{y + size:.1f} '
                f'{x:.1f},{y + size:.1f}" fill="{color}" stroke="{line_color}" stroke-width="{stroke_w}"/>')
    if shape == "hexagon":
        return (f'<polygon points="{_hexagon_points(x, y, size)}" '
                f'fill="{color}" stroke="{line_color}" stroke-width="{stroke_w}"/>')
    rx = 3 if shape == "rounded-rect" else 0
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{size:.1f}" height="{size:.1f}" rx="{rx}" '
            f'fill="{color}" stroke="{line_color}" stroke-width="{stroke_w}"/>')


def build_svg(fig, fid, fig_index, style, mapping, assets_dir):
    nodes = figure_nodes(fig)
    edges = figure_edges(fig)
    layout = fig.get("layout") if isinstance(fig, dict) else None
    orientation = "horizontal"
    cols = None
    if isinstance(layout, dict):
        orientation = layout.get("orientation") or "horizontal"
        cols = layout.get("cols")
    if isinstance(fig, dict):
        orientation = fig.get("orientation") or orientation
    if orientation not in ORIENTATIONS:
        orientation = "horizontal"

    n = max(len(nodes), 1)
    if orientation in ("horizontal", "vertical"):
        cols = n if orientation == "horizontal" else 1
    else:
        if not isinstance(cols, int) or cols < 1:
            cols = max(1, int(math.ceil(math.sqrt(n))))
    rows = int(math.ceil(n / cols))

    spacing = int(style.get("spacing", 170))
    icon = int(style.get("icon_size", 44))
    wrapped_labels = [_wrap_label(node_label(nd), max_units=22) for nd in nodes]
    max_lines = max((len(wl) for wl in wrapped_labels), default=1)
    label_h = 26 + max_lines * int(float(style["font_size"]) * 1.45)

    margin_x = 64
    gap_x = max(spacing, 155)
    title_h = 62
    row_gap = 28

    # Collect legend entries actually relevant to the series / figure
    legend_entries = []
    if style.get("show_legend", True) and mapping:
        seen_aid = set()
        for m in mapping:
            aid = m.get("asset_id")
            if aid and aid not in seen_aid:
                seen_aid.add(aid)
                legend_entries.append(m)
    legend_h = 46 if legend_entries else 0

    width = max(680, margin_x * 2 + cols * gap_x, 120 + len(legend_entries) * 148)
    height = title_h + rows * (icon + label_h + row_gap) + legend_h + 36

    title = str(fig.get("title") or fig.get("caption") or fid) if isinstance(fig, dict) else fid
    panel_label = (fig.get("panel_label") if isinstance(fig, dict) and fig.get("panel_label")
                   else format_panel_label(fig_index, style.get("panel_label_style", "upper_bold")))

    font = escape(str(style["font_family"]))
    fs = style["font_size"]
    ts = style["title_size"]
    pls = style.get("panel_label_size", ts)
    ls = style.get("legend_size", fs)
    stroke = style["stroke_width"]
    conn_stroke = style.get("connector_stroke_width", stroke)
    frame_stroke = style.get("frame_stroke_width", stroke)
    line = style["line_color"]
    bg = style["background"]
    panel_fill = style.get("panel_fill", bg)
    grid_col = style.get("grid_color", line)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'data-figure-id="{escape(fid)}" data-orientation="{escape(orientation)}">',
        f'<title>{escape(fid)}</title>',
        f'<!-- generated by series_style.py; style={escape(str(style.get("name")))}; nodes={len(nodes)} -->',
        f'<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
        f'markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" '
        f'fill="{line}"/></marker></defs>',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="{bg}"/>',
        f'<text x="24" y="34" text-anchor="start" font-family="{font}" font-size="{pls}" '
        f'font-weight="{escape(str(style.get("panel_label_weight", "bold")))}" '
        f'fill="{line}" data-panel-label="{escape(str(panel_label))}">{escape(str(panel_label))}</text>',
        f'<text x="{width // 2}" y="34" text-anchor="middle" font-family="{font}" '
        f'font-size="{ts}" font-weight="{escape(str(style.get("title_weight", "bold")))}" '
        f'fill="{line}">{escape(title)}</text>',
    ]

    pos = {}
    for i, node in enumerate(nodes):
        nid = node_id(node, i)
        r, c = divmod(i, cols)
        cx = margin_x + c * gap_x + (gap_x - icon) // 2
        cy = title_h + r * (icon + label_h + row_gap) + 18
        pos[nid] = (cx, cy, cx + icon / 2.0, cy + icon / 2.0)

    # Edges with directional routing + optional edge labels
    for e in edges:
        if not isinstance(e, dict):
            continue
        a = str(e.get("source") or e.get("from") or "")
        b = str(e.get("target") or e.get("to") or "")
        if a in pos and b in pos:
            ax, ay, bx, by = _edge_endpoints(pos[a], pos[b], icon)
            dash = ""
            style_kind = e.get("line_style") or e.get("style")
            if isinstance(style_kind, str) and style_kind in (style.get("dash_patterns") or {}):
                pat = style["dash_patterns"][style_kind]
                if pat:
                    dash = f' stroke-dasharray="{escape(pat)}"'
            parts.append(
                f'<path d="M {ax:.1f} {ay:.1f} L {bx:.1f} {by:.1f}" fill="none" stroke="{line}" '
                f'stroke-width="{conn_stroke}"{dash} marker-end="url(#arrow)"/>'
            )
            elab = e.get("label") or e.get("text")
            if elab:
                mx, my = (ax + bx) / 2.0, (ay + by) / 2.0 - 8
                parts.append(
                    f'<text x="{mx:.1f}" y="{my:.1f}" text-anchor="middle" font-family="{font}" '
                    f'font-size="{style.get("annotation_size", ls)}" fill="{line}">{escape(str(elab))}</text>'
                )

    # Nodes (unified vector icons or embedded raster assets with consistent frame + data-node-id)
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            node = {"label": str(node)}
        nid = node_id(node, i)
        cx, cy = pos[nid][0], pos[nid][1]
        color = pick_color(style, mapping, node, i)
        shape = pick_shape(style, mapping, node, i)
        m_entry = _lookup_mapping_entry(mapping, node)
        aid = node.get("asset_id") or node.get("asset") or (m_entry.get("asset_id") if m_entry else "")
        role = node.get("role") or (m_entry.get("semantic_role") if m_entry else "")
        meta_attrs = f'data-node-id="{escape(nid)}" data-shape="{escape(shape)}"'
        if aid:
            meta_attrs += f' data-asset-id="{escape(str(aid))}"'
        if role:
            meta_attrs += f' data-role="{escape(str(role))}"'

        asset_file = node.get("asset_file") or (m_entry.get("asset_file") if m_entry else None)
        asset_name = Path(asset_file).name if isinstance(asset_file, str) and asset_file else None
        has_asset_img = bool(asset_name and assets_dir and (Path(assets_dir) / asset_name).is_file())

        label = node_label(node)
        lines = wrapped_labels[i]
        parts.append(f'<g class="series-node"><title>{escape(label)}</title>')
        if has_asset_img:
            # Uniform styled frame + embedded raster asset so node_id, color swatch, and stroke stay locked
            parts.append(
                f'<rect x="{cx - 3}" y="{cy - 3}" width="{icon + 6}" height="{icon + 6}" '
                f'rx="{int(style.get("corner_radius", 8))}" fill="{panel_fill}" '
                f'stroke="{color}" stroke-width="{stroke}"/>'
            )
            parts.append(
                f'<image x="{cx}" y="{cy}" width="{icon}" height="{icon}" '
                f'href="assets/{escape(asset_name)}" xlink:href="assets/{escape(asset_name)}" '
                f'preserveAspectRatio="xMidYMid meet" {meta_attrs}/>'
            )
        elif shape == "circle":
            parts.append(
                f'<circle cx="{cx + icon / 2:.1f}" cy="{cy + icon / 2:.1f}" r="{icon / 2:.1f}" '
                f'fill="{color}" stroke="{line}" stroke-width="{stroke}" {meta_attrs}/>'
            )
        elif shape == "diamond":
            parts.append(
                f'<polygon points="{cx + icon / 2:.1f},{cy:.1f} {cx + icon:.1f},{cy + icon / 2:.1f} '
                f'{cx + icon / 2:.1f},{cy + icon:.1f} {cx:.1f},{cy + icon / 2:.1f}" fill="{color}" '
                f'stroke="{line}" stroke-width="{stroke}" {meta_attrs}/>'
            )
        elif shape == "triangle":
            parts.append(
                f'<polygon points="{cx + icon / 2:.1f},{cy:.1f} {cx + icon:.1f},{cy + icon:.1f} '
                f'{cx:.1f},{cy + icon:.1f}" fill="{color}" stroke="{line}" stroke-width="{stroke}" {meta_attrs}/>'
            )
        elif shape == "hexagon":
            parts.append(
                f'<polygon points="{_hexagon_points(cx, cy, icon)}" fill="{color}" '
                f'stroke="{line}" stroke-width="{stroke}" {meta_attrs}/>'
            )
        else:
            r = int(style.get("corner_radius", 8)) if shape == "rounded-rect" else 0
            parts.append(
                f'<rect x="{cx}" y="{cy}" width="{icon}" height="{icon}" rx="{r}" '
                f'fill="{color}" stroke="{line}" stroke-width="{stroke}" {meta_attrs}/>'
            )

        tx = cx + icon / 2.0
        ty = cy + icon + 20
        if len(lines) == 1:
            parts.append(
                f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{font}" '
                f'font-size="{fs}" fill="{line}">{escape(lines[0])}</text>'
            )
        else:
            dy_step = round(float(fs) * 1.35, 1)
            tspans = []
            for li, seg in enumerate(lines):
                dy = 0 if li == 0 else dy_step
                tspans.append(f'<tspan x="{tx:.1f}" dy="{dy}">{escape(seg)}</tspan>')
            parts.append(
                f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{font}" '
                f'font-size="{fs}" fill="{line}">{"".join(tspans)}</text>'
            )
        parts.append("</g>")

    # Shared series legend bar
    if legend_entries:
        ly = height - legend_h - 10
        parts.append(
            f'<g class="series-legend" data-legend="shared">'
            f'<rect x="24" y="{ly}" width="{width - 48}" height="{legend_h - 6}" rx="6" '
            f'fill="{panel_fill}" stroke="{grid_col}" stroke-width="{frame_stroke}"/>'
        )
        lx = 40
        palette = style.get("palette") or DEFAULT_STYLE["palette"]
        for m in legend_entries:
            pidx = m.get("palette_index") if isinstance(m.get("palette_index"), int) else 0
            lcol = palette[pidx % len(palette)]
            lshape = m.get("shape") or "circle"
            lname = str(m.get("semantic_role") or m.get("asset_id"))
            parts.append(_render_mini_swatch(lshape, lx, ly + 12, 14, lcol, line, frame_stroke))
            parts.append(
                f'<text x="{lx + 20}" y="{ly + 23}" text-anchor="start" font-family="{font}" '
                f'font-size="{ls}" fill="{line}">{escape(lname)}</text>'
            )
            lx += max(125, int(_display_units(lname) * float(ls) * 0.65) + 42)
        parts.append("</g>")

    parts.append("</svg>")
    return "\n".join(parts) + "\n", pos


def render_png(svg_path, png_path):
    """Attempt SVG -> PNG using available runtime rasterizers; return (ok, backend_or_reason)."""
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path))
        return True, "cairosvg"
    except Exception:
        pass
    try:
        from svglib.svglib import svg2rlg  # type: ignore
        from reportlab.graphics import renderPM  # type: ignore
        drawing = svg2rlg(str(svg_path))
        renderPM.drawToFile(drawing, str(png_path), fmt="PNG")
        return True, "svglib"
    except Exception:
        pass
    for cli_name, cmd_fn in (
        ("rsvg-convert", lambda s, p: ["rsvg-convert", "-o", str(p), str(s)]),
        ("resvg", lambda s, p: ["resvg", str(s), str(p)]),
        ("inkscape", lambda s, p: ["inkscape", str(s), "--export-type=png", f"--export-filename={p}"]),
    ):
        exe = shutil.which(cli_name)
        if exe:
            try:
                proc = subprocess.run(cmd_fn(svg_path, png_path), capture_output=True, text=True, timeout=30)
                if proc.returncode == 0 and Path(png_path).is_file() and Path(png_path).stat().st_size > 0:
                    return True, cli_name
            except Exception:
                pass
    return False, "no SVG rasterizer available in runtime (tried cairosvg, svglib, rsvg-convert, resvg, inkscape)"


def _resolve_input_path(raw_path, case):
    p = Path(raw_path)
    if p.is_file():
        return p
    case_path = case.get("_path")
    if case_path:
        cand = Path(case_path).resolve().parent / raw_path
        if cand.is_file():
            return cand
    asset_dir = case.get("asset_dir")
    if asset_dir:
        cand = Path(asset_dir) / raw_path
        if cand.is_file():
            return cand
    return p


def build(case, out, existing_style=None, existing_mapping=None, render=False, auto_fix_existing=True):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    errors, uncertainties, limitations, claims = [], [], [], []
    case_id = str(case.get("case_id") or case.get("id") or "case")

    # Optional token extraction from case-declared reference figures if no explicit style or existing_style
    ref_sources = []
    for k in ("reference_style_files", "reference_svgs", "reference_files"):
        val = case.get(k)
        if isinstance(val, list):
            for item in val:
                rp = _resolve_input_path(str(item), case)
                if rp.is_file() and rp.suffix.lower() in (".svg", ".css", ".py", ".mplstyle", ".json"):
                    ref_sources.append(rp)
    if not existing_style and not case.get("style") and not case.get("style_rules") and ref_sources:
        extracted = extract_tokens_from_sources(ref_sources)
        existing_style = {"style": extracted["style"]}

    style = resolve_style(case, existing_style)
    accessibility = audit_palette_accessibility(
        style.get("palette") or [], style.get("background", "#FFFFFF"), style.get("line_color", "#222222")
    )
    style["colorblind_safe"] = accessibility["cvd_safe"]
    if style.get("_locked_conflicts"):
        uncertainties.append({
            "kind": "locked_style_conflicts",
            "conflicts": style["_locked_conflicts"],
            "note": "kept confirmed existing style tokens to maintain cross-figure consistency",
        })

    figures = case.get("figures") or case.get("figure_specs") or []
    if not isinstance(figures, list):
        figures = []
    mapping, map_gaps, usage_by_asset = build_mapping(case, figures, style, existing_style, existing_mapping)

    assets_dir = out / "assets"
    assets_dir.mkdir(exist_ok=True)
    copied_raster_assets = []

    # Copy any runtime asset files declared in mapping or nodes
    asset_candidates = []
    for m in mapping:
        if isinstance(m.get("asset_file"), str) and m["asset_file"]:
            asset_candidates.append(m["asset_file"])
    for fig in figures:
        for node in figure_nodes(fig):
            if isinstance(node, dict) and isinstance(node.get("asset_file"), str) and node["asset_file"]:
                asset_candidates.append(node["asset_file"])
    for af in dict.fromkeys(asset_candidates):
        src = _resolve_input_path(af, case)
        if src.is_file():
            dst = assets_dir / src.name
            shutil.copyfile(src, dst)
            if src.suffix.lower() in RASTER_EXTENSIONS:
                copied_raster_assets.append(inspect_raster_file(dst))

    fig_out = []
    drift_fixes = []
    raster_inputs = []
    scales_by_figure = {}

    for i, fig in enumerate(figures):
        if not isinstance(fig, dict):
            fig = {"figure_id": f"figure-{i + 1}", "nodes": []}
        fid = figure_id(fig, i)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", fid) or f"figure-{i + 1}"
        required = fig.get("required_outputs") if isinstance(fig.get("required_outputs"), list) else ["svg"]
        if isinstance(fig.get("scales"), list):
            scales_by_figure[fid] = fig["scales"]

        nodes = figure_nodes(fig)
        src_svg_raw = fig.get("source_svg") or fig.get("svg_file") or fig.get("input_svg")
        src_raster_raw = fig.get("source_image") or fig.get("input_image") or fig.get("raster_file")
        svg_path = out / "figures" / f"{safe}.svg"
        svg_rel = None
        png_rel = None
        mode = "generated_svg"

        if src_svg_raw and not nodes:
            src_svg = _resolve_input_path(str(src_svg_raw), case)
            if src_svg.is_file():
                mode = "unified_existing_svg"
                if auto_fix_existing:
                    fx = fix_svg_file(src_svg, style, out_path=svg_path, mapping=mapping)
                    drift_fixes.append(fx)
                    if fx.get("ok"):
                        svg_rel = f"figures/{svg_path.name}"
                    else:
                        errors.append({"code": "svg_fix_failed", "figure_id": fid, "detail": fx.get("error")})
                else:
                    svg_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src_svg, svg_path)
                    svg_rel = f"figures/{svg_path.name}"
            else:
                errors.append({"code": "missing_source_svg", "figure_id": fid, "path": str(src_svg_raw)})
        elif nodes:
            svg_text, _ = build_svg(fig, fid, i, style, mapping, assets_dir)
            svg_path.parent.mkdir(parents=True, exist_ok=True)
            svg_path.write_text(svg_text, encoding="utf-8")
            svg_rel = f"figures/{svg_path.name}"
        elif src_raster_raw:
            mode = "raster_image_only"
            rp = _resolve_input_path(str(src_raster_raw), case)
            r_info = inspect_raster_file(rp)
            r_info["figure_id"] = fid
            raster_inputs.append(r_info)
            limitations.append({
                "kind": "raster_requires_image_model",
                "figure_id": fid,
                "path": str(src_raster_raw),
                "format": r_info.get("format"),
                "dimensions": [r_info.get("width"), r_info.get("height")],
                "detail": r_info.get("limitation"),
            })
            uncertainties.append({
                "kind": "raster_requires_image_model",
                "figure_id": fid,
                "note": "Raster-only figure inspected; deterministic stdlib script cannot restyle pixels without an image-generation model. Locked prompt contract emitted in prompt_specs.json.",
            })
        else:
            # Empty figure spec still builds a valid empty SVG only if explicitly requested; otherwise flag
            svg_text, _ = build_svg(fig, fid, i, style, mapping, assets_dir)
            svg_path.parent.mkdir(parents=True, exist_ok=True)
            svg_path.write_text(svg_text, encoding="utf-8")
            svg_rel = f"figures/{svg_path.name}"

        # Also inspect attached source_image if present alongside nodes
        if src_raster_raw and mode != "raster_image_only":
            rp = _resolve_input_path(str(src_raster_raw), case)
            r_info = inspect_raster_file(rp)
            r_info["figure_id"] = fid
            raster_inputs.append(r_info)

        if svg_rel and ("png" in required or render):
            png_path = svg_path.with_suffix(".png")
            ok, msg = render_png(svg_path, png_path)
            if ok:
                png_rel = f"figures/{png_path.name}"
            else:
                limitations.append({"kind": "png_not_rendered", "figure_id": fid, "detail": msg})
                if "png" in required:
                    uncertainties.append({
                        "kind": "required_png_missing",
                        "figure_id": fid,
                        "note": "Editable SVG produced; PNG preview requires an SVG rasterizer in runtime",
                    })

        panel_label = (fig.get("panel_label") if fig.get("panel_label")
                       else format_panel_label(i, style.get("panel_label_style", "upper_bold")))
        fig_out.append({
            "figure_id": fid,
            "panel_label": panel_label,
            "title": fig.get("title"),
            "mode": mode,
            "svg": svg_rel,
            "png": png_rel,
            "required": required,
            "node_count": len(nodes),
            "labels": [node_label(nd) for nd in nodes],
        })

    # Optional additional existing CSS / matplotlib / raster files listed at case level
    for extra_raster in (case.get("raster_files") or []):
        rp = _resolve_input_path(str(extra_raster), case)
        r_info = inspect_raster_file(rp)
        raster_inputs.append(r_info)
        limitations.append({
            "kind": "raster_requires_image_model",
            "path": str(extra_raster),
            "format": r_info.get("format"),
            "dimensions": [r_info.get("width"), r_info.get("height")],
            "detail": r_info.get("limitation"),
        })
        uncertainties.append({
            "kind": "raster_requires_image_model",
            "path": str(extra_raster),
            "note": "Raster input inspected honestly; locked prompt spec generated instead of fabricating pixel edits",
        })

    for css_raw in (case.get("existing_css_files") or []):
        cp = _resolve_input_path(str(css_raw), case)
        if cp.is_file() and auto_fix_existing:
            drift_fixes.append(fix_css_file(cp, style, out_path=out / "unified_sources" / cp.name))
    for mpl_raw in (case.get("existing_matplotlib_files") or []):
        mp = _resolve_input_path(str(mpl_raw), case)
        if mp.is_file() and auto_fix_existing:
            drift_fixes.append(fix_matplotlib_file(mp, style, out_path=out / "unified_sources" / mp.name))

    # Write reusable style & asset manifests
    style_doc = {
        "case_id": case_id,
        "style": style,
        "accessibility": accessibility,
        "mapping": mapping,
        "figures": [f["figure_id"] for f in fig_out],
        "sources": [str(p) for p in ref_sources],
    }
    dump_json(out / "style.json", style_doc)

    design_tokens_doc = build_design_tokens_manifest(
        case_id, style, mapping, [f["figure_id"] for f in fig_out],
        scales=scales_by_figure, accessibility=accessibility,
    )
    dump_json(out / "design_tokens.json", design_tokens_doc)
    (out / "series_style.css").write_text(export_css_stylesheet(style, mapping), encoding="utf-8")
    (out / "series_style.mplstyle").write_text(export_mplstyle(style), encoding="utf-8")

    map_doc = {
        "case_id": case_id,
        "asset_mapping": mapping,
        "gaps": map_gaps,
        "rule": "mapping is derived only from confirmed prior mappings, case mappings, and explicit node declarations; nothing invented",
    }
    dump_json(out / "mapping.json", map_doc)

    asset_manifest_doc = export_asset_manifest(
        case_id, style, mapping, map_gaps, usage_by_asset=usage_by_asset,
        raster_assets=copied_raster_assets + raster_inputs,
    )
    dump_json(out / "asset_manifest.json", asset_manifest_doc)

    prompt_specs_doc = build_prompt_specs(case, style, mapping, raster_inputs=raster_inputs)
    dump_json(out / "prompt_specs.json", prompt_specs_doc)

    # Status determination
    status = "success"
    reasons = []
    editable_count = sum(1 for f in fig_out if f.get("svg"))
    if not fig_out:
        status = "unable"
        reasons.append("no figures in case")
    elif editable_count == 0 and raster_inputs:
        status = "unable"
        reasons.append("all figures are raster/image-only and require a runtime image-generation model")
    elif any(f.get("mode") == "raster_image_only" for f in fig_out) or any(
        u.get("kind") == "raster_requires_image_model" for u in uncertainties
    ):
        status = "partial"
        reasons.append("one or more raster/image-only figures require a runtime image-generation model")
    if map_gaps:
        if status == "success":
            status = "partial"
        reasons.append(f"{len(map_gaps)} declared asset(s) have no provided mapping")
    if any(u.get("kind") == "required_png_missing" for u in uncertainties):
        if status == "success":
            status = "partial"
        reasons.append("required PNG previews not rendered by this runtime")
    if errors:
        status = "partial" if editable_count > 0 else "unable"
        reasons.append(f"{len(errors)} build error(s) encountered")

    claims.append({
        "id": "c1",
        "text": (
            f"generated/unified {editable_count} editable SVG figure(s) and exported reusable "
            f"style.json, design_tokens.json, series_style.css, series_style.mplstyle, mapping.json, and asset_manifest.json"
        ),
        "evidence": "style.json",
        "location": "style.json",
    })

    result = {
        "case_id": case_id,
        "status": status,
        "status_reason": "; ".join(reasons) if reasons else "figures, design tokens, reusable stylesheets, and asset mapping generated",
        "figures": fig_out,
        "style_config": {
            "path": "style.json",
            "design_tokens_path": "design_tokens.json",
            "css_path": "series_style.css",
            "mplstyle_path": "series_style.mplstyle",
            "name": style.get("name"),
            "palette": style["palette"],
            "colorblind_safe": accessibility["cvd_safe"],
            "font_family": style["font_family"],
            "font_size": style["font_size"],
            "title_size": style["title_size"],
            "panel_label_style": style.get("panel_label_style"),
            "stroke_width": style["stroke_width"],
        },
        "asset_mapping": {
            "path": "mapping.json",
            "manifest_path": "asset_manifest.json",
            "entries": mapping,
            "gaps": map_gaps,
        },
        "raster_handling": {
            "raster_count": len(raster_inputs),
            "raster_inputs": raster_inputs,
            "prompt_specs_path": "prompt_specs.json",
        },
        "drift_fixes": drift_fixes,
        "accessibility": accessibility,
        "checks": {},
        "limitations": limitations,
        "claims": claims,
        "uncertainties": uncertainties + map_gaps,
        "sources": [{"kind": "case", "path": str(case.get("_path", "case.json"))}] + [
            {"kind": "reference_style", "path": str(p)} for p in ref_sources
        ],
        "errors": errors,
    }

    # Run consistency checks before contract binding so check reports can be bound into contract fields
    try:
        chk = run_checks(case, out, result)
        result["checks"] = chk
        if not chk["valid"]:
            if result["status"] == "success":
                result["status"] = "partial"
            result["status_reason"] = (result["status_reason"] + "; output checks detected issues").strip("; ")
    except Exception as exc:
        result["errors"].append({"code": "check_error", "detail": str(exc)})
        chk = {"valid": False, "errors": [str(exc)]}

    # Build rich semantic bindings for dynamic output_contract fields
    risk_flags = []
    for g in map_gaps:
        risk_flags.append(dict({"code": "asset_mapping_gap"}, **g) if isinstance(g, dict) else {"code": "asset_mapping_gap", "detail": str(g)})
    for u in result["uncertainties"]:
        if isinstance(u, dict) and u.get("kind"):
            risk_flags.append({"code": u["kind"], "detail": u.get("figure_id") or u.get("field") or u.get("note")})
    for e in errors:
        risk_flags.append({"code": "error", "detail": str(e)})

    figure_summary = {
        "figure_count": len(fig_out),
        "editable_svg_count": editable_count,
        "raster_only_count": sum(1 for f in fig_out if f.get("mode") == "raster_image_only"),
        "figure_ids": [f["figure_id"] for f in fig_out],
        "style_name": style.get("name"),
        "palette": style["palette"],
        "colorblind_safe": accessibility["cvd_safe"],
        "font_family": style["font_family"],
        "font_size": style["font_size"],
        "title_size": style["title_size"],
        "panel_label_style": style.get("panel_label_style"),
        "stroke_width": style["stroke_width"],
        "mapping_entries": len(mapping),
        "mapping_gaps": len(map_gaps),
        "png_rendered": sum(1 for f in fig_out if f.get("png")),
    }
    rendered_list = [{"figure_id": f["figure_id"], "svg": f["svg"], "png": f["png"], "mode": f["mode"]} for f in fig_out]
    svg_list = [f["svg"] for f in fig_out if f.get("svg")]
    png_list = [f["png"] for f in fig_out if f.get("png")]

    bindings = {
        "figure_summary": figure_summary,
        "summary": result["status_reason"],
        "risk_flags": risk_flags,
        "rendered": rendered_list,
        "rendered_outputs": rendered_list,
        "previews": rendered_list,
        "unified_figures": fig_out,
        "figure_files": svg_list + png_list,
        "svg_files": svg_list,
        "png_files": png_list,
        "figure_ids": [f["figure_id"] for f in fig_out],
        "outputs": svg_list + png_list + [
            "style.json", "design_tokens.json", "series_style.css",
            "series_style.mplstyle", "mapping.json", "asset_manifest.json",
        ],
        "style_rules": result["style_config"],
        "style_manifest": design_tokens_doc,
        "design_tokens": design_tokens_doc,
        "reusable_style": result["style_config"],
        "reusable_config": {
            "style_json": "style.json",
            "design_tokens_json": "design_tokens.json",
            "css": "series_style.css",
            "mplstyle": "series_style.mplstyle",
            "mapping_json": "mapping.json",
            "asset_manifest_json": "asset_manifest.json",
        },
        "style_path": "style.json",
        "css_stylesheet": "series_style.css",
        "mplstyle": "series_style.mplstyle",
        "asset_manifest": asset_manifest_doc,
        "reusable_assets": asset_manifest_doc,
        "mapping_path": "mapping.json",
        "mapping_gaps": map_gaps,
        "consistency_report": chk,
        "drift_report": chk,
        "accessibility_report": accessibility,
        "preserved_content": [
            {"figure_id": f["figure_id"], "node_count": f["node_count"], "labels": f["labels"]}
            for f in fig_out
        ],
        "raster_inputs": raster_inputs,
        "prompt_specs": prompt_specs_doc,
        "limitations": limitations,
    }

    contract = case.get("output_contract")
    if contract:
        bind_rep = bind_output_contract(result, contract, bindings)
        unbound_all = bind_rep["unbound_required"] + bind_rep["unbound_optional"]
        for k in unbound_all:
            result["uncertainties"].append({
                "kind": "output_contract_field_unbound",
                "field": k,
                "required": k in bind_rep["unbound_required"],
                "note": "field declared in output_contract has no deterministic generator binding; left null instead of fabricating",
            })
        if bind_rep["unbound_required"]:
            if result["status"] == "success":
                result["status"] = "partial"
            extra = "unbound required output_contract fields: " + ", ".join(bind_rep["unbound_required"])
            result["status_reason"] = (result["status_reason"] + "; " + extra).strip("; ")
        if bind_rep["type_mismatches"]:
            for tm in bind_rep["type_mismatches"]:
                result["uncertainties"].append({"kind": "output_contract_type_mismatch", **tm})
        result["checks"]["output_contract"] = validate_contract_compliance(result, contract)

    dump_json(out / "result.json", result)
    return result


def run_checks(case, out, result_doc=None):
    out = Path(out)
    style_doc = load_json(out / "style.json", [], "style_read") or {}
    style = style_doc.get("style") or {}
    mapping_doc = load_json(out / "mapping.json", [], "mapping_read") or {}
    mapping = mapping_doc.get("asset_mapping") or []
    figures = case.get("figures") or case.get("figure_specs") or []
    errors = []
    fig_checks = []
    fig_audits = []
    scales_by_figure = {}

    for i, fig in enumerate(figures if isinstance(figures, list) else []):
        if not isinstance(fig, dict):
            continue
        fid = figure_id(fig, i)
        if isinstance(fig.get("scales"), list):
            scales_by_figure[fid] = fig["scales"]
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", fid) or f"figure-{i + 1}"
        p = out / "figures" / f"{safe}.svg"
        nodes = figure_nodes(fig)
        src_raster = fig.get("source_image") or fig.get("input_image") or fig.get("raster_file")
        if not p.is_file():
            if src_raster and not nodes:
                fig_checks.append({
                    "figure_id": fid,
                    "mode": "raster_image_only",
                    "nodes": 0,
                    "labels_preserved": True,
                    "drift_count": 0,
                })
                continue
            errors.append(f"missing svg for {fid}")
            continue

        expected_nodes = len(nodes) if nodes else None
        expected_labels = [node_label(n) for n in nodes] if nodes else None
        audit = audit_svg_file(
            p, style, expected_nodes=expected_nodes, expected_labels=expected_labels, mapping=mapping
        )
        fig_audits.append(audit)
        for iss in audit.get("issues") or []:
            errors.append(f"{fid}: {iss.get('kind')} ({iss})")
        fig_checks.append({
            "figure_id": fid,
            "mode": "svg",
            "nodes": audit.get("observed", {}).get("node_count", 0),
            "labels_preserved": not any(iss.get("kind") == "label_missing" for iss in audit.get("issues", [])),
            "drift_count": audit.get("drift_count", 0),
        })

    series_rep = audit_series_consistency(fig_audits, style, scales_by_figure=scales_by_figure)
    for se in series_rep.get("errors") or []:
        errors.append(f"series_consistency: {se.get('kind')} ({se})")

    result = result_doc if isinstance(result_doc, dict) else load_json(out / "result.json", [], "result_read")
    contract_rep = None
    if isinstance(result, dict):
        if not result.get("case_id"):
            errors.append("result.json missing case_id")
        if result.get("status") not in {"success", "partial", "unable", "input_error"}:
            errors.append(f"invalid status {result.get('status')!r}")
        if "figures" not in result or "style_config" not in result:
            errors.append("result.json missing figures/style_config")
        if case.get("output_contract"):
            contract_rep = validate_contract_compliance(result, case["output_contract"])
            errors.extend(contract_rep.get("errors") or [])
    else:
        errors.append("result.json missing")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": series_rep.get("warnings") or [],
        "figures": fig_checks,
        "series_consistency": series_rep,
        "output_contract": contract_rep,
        "mapping_entries": len(mapping),
        "mapping_gaps": len(mapping_doc.get("gaps") or []),
    }


def _audit_any_file(path, style, mapping=None):
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".svg":
        return audit_svg_file(p, style, mapping=mapping)
    if ext == ".css":
        return audit_css_file(p, style)
    if ext in (".py", ".mplstyle"):
        return audit_matplotlib_file(p, style)
    if ext in RASTER_EXTENSIONS:
        info = inspect_raster_file(p)
        info["valid"] = True
        info["drift_count"] = 0
        info["issues"] = []
        return info
    return {"path": str(p), "valid": False, "issues": [{"kind": "unsupported_file_type", "ext": ext}]}


def _fix_any_file(path, style, out_dir, mapping=None):
    p = Path(path)
    ext = p.suffix.lower()
    target = Path(out_dir) / p.name
    if ext == ".svg":
        return fix_svg_file(p, style, out_path=target, mapping=mapping)
    if ext == ".css":
        return fix_css_file(p, style, out_path=target)
    if ext in (".py", ".mplstyle"):
        return fix_matplotlib_file(p, style, out_path=target)
    if ext in RASTER_EXTENSIONS:
        info = inspect_raster_file(p)
        info["ok"] = False
        info["skipped"] = True
        return info
    return {"ok": False, "path": str(p), "error": f"unsupported file type: {ext}"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="series figure asset reuse and style unification")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build")
    b.add_argument("--case", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--existing-style")
    b.add_argument("--existing-mapping")
    b.add_argument("--render-png", action="store_true")
    b.add_argument("--no-auto-fix", action="store_true")

    c = sub.add_parser("check")
    c.add_argument("--case", required=True)
    c.add_argument("--out", required=True)

    s = sub.add_parser("style")
    s.add_argument("--case", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--existing-style")

    ex = sub.add_parser("extract")
    ex.add_argument("--sources", nargs="+", required=True)
    ex.add_argument("--out", required=True)

    au = sub.add_parser("audit")
    au.add_argument("--style", required=True)
    au.add_argument("--files", nargs="+", required=True)
    au.add_argument("--mapping")

    fx = sub.add_parser("fix")
    fx.add_argument("--style", required=True)
    fx.add_argument("--files", nargs="+", required=True)
    fx.add_argument("--out-dir", required=True)
    fx.add_argument("--mapping")

    ir = sub.add_parser("inspect-raster")
    ir.add_argument("--files", nargs="+", required=True)

    ps = sub.add_parser("prompt-spec")
    ps.add_argument("--case", required=True)
    ps.add_argument("--style", required=True)
    ps.add_argument("--out", required=True)
    ps.add_argument("--mapping")

    args = ap.parse_args(argv)
    errors = []

    if args.cmd == "extract":
        extracted = extract_tokens_from_sources(args.sources)
        dump_json(args.out, extracted)
        print(json.dumps({"ok": True, "out": args.out, "sources": len(extracted["sources"]),
                          "colorblind_safe": extracted["accessibility"]["cvd_safe"]}, ensure_ascii=False))
        return 0

    if args.cmd == "inspect-raster":
        reports = [inspect_raster_file(f) for f in args.files]
        print(json.dumps({"files": reports}, ensure_ascii=False, indent=2))
        return 0 if all(r["exists"] for r in reports) else 1

    if args.cmd in ("audit", "fix"):
        sdoc = load_json(args.style, errors, "style_read")
        if not isinstance(sdoc, dict):
            print(json.dumps({"valid": False, "errors": errors}, ensure_ascii=False))
            return 2
        st = sdoc.get("style") if isinstance(sdoc.get("style"), dict) else sdoc
        mdoc = load_json(args.mapping, errors, "mapping_read") if args.mapping else None
        mp = (mdoc.get("asset_mapping") or mdoc.get("mapping")) if isinstance(mdoc, dict) else sdoc.get("mapping")
        if args.cmd == "audit":
            reports = [_audit_any_file(f, st, mapping=mp) for f in args.files]
            svg_audits = [r for r in reports if str(r.get("path", "")).lower().endswith(".svg")]
            series_rep = audit_series_consistency(svg_audits, st)
            all_valid = all(r.get("valid", False) for r in reports) and series_rep["valid"]
            print(json.dumps({"valid": all_valid, "files": reports, "series_consistency": series_rep},
                             ensure_ascii=False, indent=2))
            return 0 if all_valid else 1
        reports = [_fix_any_file(f, st, args.out_dir, mapping=mp) for f in args.files]
        print(json.dumps({"ok": all(r.get("ok") or r.get("skipped") for r in reports), "results": reports},
                         ensure_ascii=False, indent=2))
        return 0

    case = load_json(args.case, errors, "case_read")
    if not isinstance(case, dict):
        print(json.dumps({"valid": False, "errors": errors or [{"code": "case_not_object"}]}, ensure_ascii=False))
        return 2
    case["_path"] = args.case

    if args.cmd == "prompt-spec":
        sdoc = load_json(args.style, errors, "style_read") or {}
        st = sdoc.get("style") if isinstance(sdoc.get("style"), dict) else resolve_style(case)
        mdoc = load_json(args.mapping, errors, "mapping_read") if args.mapping else None
        mp = (mdoc.get("asset_mapping") or mdoc.get("mapping")) if isinstance(mdoc, dict) else (sdoc.get("mapping") or [])
        spec = build_prompt_specs(case, st, mp)
        dump_json(args.out, spec)
        print(json.dumps({"ok": True, "out": args.out, "figure_prompts": len(spec["figure_prompts"])}, ensure_ascii=False))
        return 0

    if args.cmd == "style":
        existing = load_json(args.existing_style, errors, "style_read") if args.existing_style else None
        style = resolve_style(case, existing)
        acc = audit_palette_accessibility(style["palette"], style["background"], style["line_color"])
        dump_json(args.out, {"style": style, "accessibility": acc})
        print(json.dumps({"ok": True, "style": args.out, "colorblind_safe": acc["cvd_safe"]}, ensure_ascii=False))
        return 0

    if args.cmd == "check":
        rep = run_checks(case, args.out)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["valid"] else 1

    existing = load_json(args.existing_style, errors, "style_read") if args.existing_style else None
    existing_map = load_json(args.existing_mapping, errors, "mapping_read") if args.existing_mapping else None
    result = build(
        case,
        args.out,
        existing_style=existing,
        existing_mapping=existing_map,
        render=args.render_png,
        auto_fix_existing=not args.no_auto_fix,
    )
    print(json.dumps({
        "case_id": result["case_id"],
        "status": result["status"],
        "figures": [f["figure_id"] for f in result["figures"]],
        "style_config": "style.json",
        "design_tokens": "design_tokens.json",
        "asset_mapping": "mapping.json",
    }, ensure_ascii=False))
    return 0 if result["status"] != "input_error" else 2


if __name__ == "__main__":
    sys.exit(main())
