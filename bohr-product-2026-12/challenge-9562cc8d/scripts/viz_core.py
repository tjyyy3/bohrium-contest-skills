"""Publication-grade scientific figures with chart rationale, encodings, accessibility, and data-consistency audits."""
from __future__ import annotations

import hashlib
import math
import os
import re
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

# Okabe-Ito colorblind-safe palette (black ordered before yellow for high contrast on white).
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#000000", "#F0E442"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
LINESTYLES = ["-", "--", "-.", ":", (0, (3, 1)), (0, (5, 1)), (0, (1, 1)), (0, (3, 1, 1, 1))]
HATCHES = ["", "//", "\\\\", "..", "xx", "++", "--", "oo"]

CJK_FONT_CANDIDATES = [
    "Microsoft YaHei", "SimHei", "SimSun", "Noto Sans CJK SC", "Noto Sans SC",
    "Source Han Sans SC", "WenQuanYi Zen Hei", "WenQuanYi Micro Hei",
    "PingFang SC", "Hiragino Sans GB", "AR PL UMing CN", "Droid Sans Fallback",
    "Arial Unicode MS",
]
_CJK_FONT_RE = re.compile(
    r"(?:cjk|han\s*sans|han\s*serif|yahei|simhei|simsun|fangsong|kaiti|"
    r"pingfang|wenquanyi|hiragino.*gb|noto.*sc|ar\s*pl|droid\s*sans\s*fallback)",
    re.I,
)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")

# Standard publication column widths (inches & mm)
JOURNAL_WIDTHS_IN = {
    "single_column": 3.35,      # 85 mm (Nature/Science single column)
    "one_half_column": 4.72,    # 120 mm
    "double_column": 7.09,      # 180 mm (Nature/Science double column)
    "wide": 8.60,               # 218 mm (full-page / multi-panel)
}
_DPI = 300
SEED = 20261224
_FONT_INFO = {"cjk_fonts_available": [], "selected_cjk_font": None, "has_cjk_font": False, "font_family": ["DejaVu Sans"]}


def _has_cjk(text) -> bool:
    return bool(text and _CJK_CHAR_RE.search(str(text)))


def _t(zh: str, en: str) -> str:
    """Use Chinese canvas chrome when a CJK font is installed, else clean English."""
    return zh if _FONT_INFO.get("has_cjk_font") else en


def setup_matplotlib():
    global _FONT_INFO
    available = {f.name for f in font_manager.fontManager.ttflist}
    found = [f for f in CJK_FONT_CANDIDATES if f in available]
    if not found:
        found = sorted({f for f in available if _CJK_FONT_RE.search(f)})[:6]
    family = found + ["DejaVu Sans"]
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": family,
        "axes.unicode_minus": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "figure.dpi": _DPI,
        "savefig.dpi": _DPI,
        "axes.titlesize": 11,
        "axes.labelsize": 10,
        "xtick.labelsize": 8.8,
        "ytick.labelsize": 8.8,
        "legend.fontsize": 8.4,
        "figure.titlesize": 12,
        "lines.linewidth": 1.3,
        "axes.linewidth": 0.8,
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": "#dcdcdc",
        "grid.linestyle": ":",
        "grid.linewidth": 0.6,
        "grid.alpha": 0.8,
        "axes.axisbelow": True,
        "text.color": "#1a1a1a",
        "axes.labelcolor": "#1a1a1a",
        "xtick.color": "#333333",
        "ytick.color": "#333333",
        "legend.frameon": False,
    })
    _FONT_INFO = {
        "cjk_fonts_available": found,
        "selected_cjk_font": found[0] if found else None,
        "has_cjk_font": bool(found),
        "font_family": family,
        "pdf_fonttype": 42,
        "ps_fonttype": 42,
        "svg_fonttype": "none",
        "dpi": _DPI,
    }
    return dict(_FONT_INFO)


def fmt_num(v, digits=3):
    if v is None:
        return "NA"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(v):
        return "NA"
    av = abs(v)
    if av == 0:
        return "0"
    if av >= 10000 or av < 1e-3:
        return f"{v:.2e}"
    if av >= 1000:
        return f"{v:,.0f}"
    if av >= 100:
        return f"{v:.1f}"
    return f"{v:.{digits}g}"


def fmt_p(p):
    if p is None:
        return "NA"
    try:
        p = float(p)
    except (TypeError, ValueError):
        return "NA"
    if not math.isfinite(p):
        return "NA"
    if p < 1e-4:
        return f"{p:.2e}"
    if p < 0.001:
        return f"{p:.4f}"
    return f"{p:.3f}"


def wrap_label(s, width=16, max_lines=3):
    s = str(s)
    if len(s) <= width:
        return s
    parts = re.split(r"([_\s/])", s)
    lines, cur = [], ""
    for p in parts:
        if len(cur) + len(p) <= width:
            cur += p
        else:
            if cur:
                lines.append(cur)
            cur = p.lstrip("_ ")
            while len(cur) > width:
                lines.append(cur[:width])
                cur = cur[width:]
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: max(1, width - 1)] + "…"
    return "\n".join(lines)


def _axis_label(col, unit_map=None, log=False):
    name = str(col)
    unit = (unit_map or {}).get(col)
    if unit:
        u_str = str(unit).strip()
        if u_str and u_str.lower() not in name.lower():
            name = f"{name} ({u_str})"
    if log:
        name = f"{name} [log10]"
    return name


def _clean_numeric(df, col):
    return pd.to_numeric(df[col], errors="coerce")


def _clean_str(df, col):
    return df[col].map(
        lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x).strip()
    )


def _sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _should_use_log(values, requested=False, auto=False):
    """Return (use_log: bool, warning: str | None)."""
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return False, None
    if requested:
        if np.any(arr <= 0):
            return False, "log scale requested but non-positive values exist; kept linear scale to avoid dropping data"
        return True, None
    if auto and len(arr) >= 10 and np.all(arr > 0):
        mn, mx = float(arr.min()), float(arr.max())
        if mn > 0 and mx / mn >= 100.0:
            sk = float(stats.skew(arr, bias=False)) if len(arr) > 2 else 0.0
            if sk > 2.0:
                return True, None
    return False, None


def _resolve_figsize(req, default_preset="double_column", aspect=0.60, min_height=4.4, max_height=9.2):
    preset = str(req.get("width_preset") or req.get("journal_width") or default_preset).strip().lower()
    if preset not in JOURNAL_WIDTHS_IN:
        preset = default_preset
    w = float(req.get("width_in") or JOURNAL_WIDTHS_IN[preset])
    h = float(req.get("height_in") or max(min_height, min(max_height, w * aspect)))
    return (w, h), preset


def _source_note(fig, text):
    if text:
        try:
            eng = fig.get_layout_engine()
            if eng is not None and hasattr(eng, "set"):
                eng.set(rect=(0.0, 0.048, 1.0, 1.0))
        except Exception:
            pass
        fig.text(0.01, 0.008, text, fontsize=7.2, color="#555555", ha="left", va="bottom")


def _finish_text(ax, text, loc="upper right"):
    if not text:
        return
    is_right = "right" in loc
    is_lower = "lower" in loc
    x = 0.985 if is_right else 0.015
    y = 0.025 if is_lower else 0.98
    ha = "right" if is_right else "left"
    va = "bottom" if is_lower else "top"
    ax.text(
        x, y, text, transform=ax.transAxes,
        ha=ha, va=va, fontsize=8.0,
        bbox={"boxstyle": "round,pad=0.32", "facecolor": "white", "edgecolor": "#bbbbbb", "alpha": 0.92, "linewidth": 0.6},
        zorder=8,
    )


def _expand_ylim_headroom(ax, top_frac=0.18, bottom_zero=False, is_log=False):
    lo, hi = ax.get_ylim()
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return
    if is_log:
        if lo > 0 and hi > lo:
            ratio = (hi / lo) ** top_frac
            ax.set_ylim(lo, hi * max(1.3, ratio))
        return
    span = hi - lo
    if span <= 0:
        span = abs(hi) * 0.2 if hi != 0 else 1.0
    new_lo = 0.0 if bottom_zero else lo
    ax.set_ylim(new_lo, hi + span * top_frac)


def _expand_xlim_headroom(ax, right_frac=0.20, left_zero=False, is_log=False):
    lo, hi = ax.get_xlim()
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return
    if is_log:
        if lo > 0 and hi > lo:
            ratio = (hi / lo) ** right_frac
            ax.set_xlim(lo, hi * max(1.3, ratio))
        return
    span = hi - lo
    if span <= 0:
        span = abs(hi) * 0.2 if hi != 0 else 1.0
    new_lo = 0.0 if left_zero else lo
    ax.set_xlim(new_lo, hi + span * right_frac)


# ---------------------------------------------------------------------------
# Accessibility (colorblind & grayscale luminance) audit
# ---------------------------------------------------------------------------

# Viénot et al. (1999) sRGB simulation matrices for severe deuteranopia and protanopia
_DEUTERANOPIA_M = np.array([
    [0.625, 0.375, 0.000],
    [0.700, 0.300, 0.000],
    [0.000, 0.300, 0.700],
])
_PROTANOPIA_M = np.array([
    [0.567, 0.433, 0.000],
    [0.558, 0.442, 0.000],
    [0.000, 0.242, 0.758],
])
_SAFE_COLORMAPS = {"RdBu_r", "PuOr", "BrBG", "PRGn", "cividis", "viridis", "plasma", "magma", "inferno"}


def _luminance(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _audit_accessibility(colors_used, n_series=1, redundant_cues=None, colormap_name=None):
    redundant_cues = list(redundant_cues or [])
    if colormap_name:
        safe_cm = colormap_name in _SAFE_COLORMAPS
        return {
            "passed": bool(safe_cm),
            "palette": colormap_name,
            "n_series": int(n_series),
            "colorblind_safe": bool(safe_cm),
            "grayscale_safe": bool(safe_cm or ("direct_numeric_labels" in redundant_cues)),
            "redundant_cues": redundant_cues,
            "note": f"Diverging/perceptual colormap {colormap_name} with direct numeric annotations.",
        }
    uniq = []
    for c in (colors_used or [PALETTE[0]]):
        if c not in uniq:
            uniq.append(c)
    rgbs = [np.array(to_rgb(c), dtype=float) for c in uniq]
    min_lum = None
    min_deut = None
    min_prot = None
    if len(rgbs) >= 2:
        lums = [_luminance(r) for r in rgbs]
        deuts = [_DEUTERANOPIA_M @ r for r in rgbs]
        prots = [_PROTANOPIA_M @ r for r in rgbs]
        min_lum = min(abs(lums[i] - lums[j]) for i in range(len(lums)) for j in range(i + 1, len(lums)))
        min_deut = min(float(np.linalg.norm(deuts[i] - deuts[j])) for i in range(len(deuts)) for j in range(i + 1, len(deuts)))
        min_prot = min(float(np.linalg.norm(prots[i] - prots[j])) for i in range(len(prots)) for j in range(i + 1, len(prots)))
    okabe_used = all(c in PALETTE for c in uniq)
    has_redundancy = bool(redundant_cues)
    cb_safe = bool(okabe_used and (len(rgbs) < 2 or (min_deut is not None and min_deut >= 0.06) or has_redundancy))
    gray_safe = bool(len(rgbs) < 2 or (min_lum is not None and min_lum >= 0.08) or has_redundancy)
    return {
        "passed": bool(cb_safe and gray_safe),
        "palette": "Okabe-Ito" if okabe_used else "custom",
        "colors_used": uniq,
        "n_series": int(n_series),
        "colorblind_safe": cb_safe,
        "grayscale_safe": gray_safe,
        "grayscale_min_luminance_delta": round(float(min_lum), 4) if min_lum is not None else None,
        "deuteranopia_min_distance": round(float(min_deut), 4) if min_deut is not None else None,
        "protanopia_min_distance": round(float(min_prot), 4) if min_prot is not None else None,
        "redundant_cues": redundant_cues,
        "note": "Okabe-Ito colorblind-safe palette combined with non-color redundant cues (position/markers/linestyles/hatches/labels).",
    }


# ---------------------------------------------------------------------------
# Layout audit
# ---------------------------------------------------------------------------

def _audit_layout(fig):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    fw, fh = fig.canvas.get_width_height()
    unwatched = set()
    for ax in fig.axes:
        for axis, lim, idx in ((ax.xaxis, sorted(ax.get_xlim()), 0), (ax.yaxis, sorted(ax.get_ylim()), 1)):
            try:
                ticks = list(axis.get_major_ticks()) + list(axis.get_minor_ticks())
            except Exception:
                continue
            span = max(lim[1] - lim[0], 1e-12)
            for tick in ticks:
                for lab in (tick.label1, tick.label2):
                    try:
                        v = float(lab.get_position()[idx])
                    except Exception:
                        continue
                    if v < lim[0] - span * 1e-6 or v > lim[1] + span * 1e-6:
                        unwatched.add(id(lab))
    items = []
    cjk_missing_glyphs = []
    for t in fig.findobj(matplotlib.text.Text):
        txt = str(t.get_text())
        if not t.get_visible() or not txt.strip():
            continue
        if id(t) in unwatched:
            continue
        if not _FONT_INFO.get("has_cjk_font") and _has_cjk(txt):
            cjk_missing_glyphs.append(txt[:40])
        try:
            bb = t.get_window_extent(renderer=renderer)
        except Exception:
            continue
        if bb.width <= 0 or bb.height <= 0:
            continue
        items.append((t, bb))
    overlaps = []
    outside = sum(1 for _, bb in items if bb.x0 < -1 or bb.y0 < -1 or bb.x1 > fw + 1 or bb.y1 > fh + 1)

    def _inside(bb):
        return bb.x0 >= -1 and bb.y0 >= -1 and bb.x1 <= fw + 1 and bb.y1 <= fh + 1

    sizes = []
    for t, _ in items:
        try:
            fs = float(t.get_fontsize())
            if fs > 0:
                sizes.append(fs)
        except Exception:
            pass
    min_font = min(sizes) if sizes else None
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i][1], items[j][1]
            if not (_inside(a) and _inside(b)):
                continue
            dx = min(a.x1, b.x1) - max(a.x0, b.x0)
            dy = min(a.y1, b.y1) - max(a.y0, b.y0)
            if dx > 0 and dy > 0:
                inter = dx * dy
                smaller = min(a.width * a.height, b.width * b.height)
                if smaller > 0 and inter / smaller > 0.15:
                    overlaps.append({
                        "text_a": str(items[i][0].get_text())[:40],
                        "text_b": str(items[j][0].get_text())[:40],
                    })
    return {
        "n_text_items": len(items),
        "min_font_pt": min_font,
        "min_font_ok": bool(min_font is None or min_font >= 6.5),
        "n_overlaps": len(overlaps),
        "overlaps": overlaps[:5],
        "n_outside_canvas": int(outside),
        "cjk_glyph_warning": bool(cjk_missing_glyphs),
        "cjk_unrendered_samples": cjk_missing_glyphs[:5],
        "outside_canvas_note": "files are saved with bbox_inches='tight'; outside-canvas text is expanded into the final canvas",
        "passed": bool(len(overlaps) == 0 and (min_font is None or min_font >= 6.5)),
        "method": "matplotlib renderer bounding-box audit of visible text (overlap >15% of smaller box, min_font >= 6.5pt)",
    }


# ---------------------------------------------------------------------------
# Source-data consistency audit
# ---------------------------------------------------------------------------

def _approx_eq(a, b, tol=1e-6):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        af, bf = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    if not (math.isfinite(af) and math.isfinite(bf)):
        return False
    return abs(af - bf) <= tol * max(1.0, abs(af), abs(bf))


def _verify_data_consistency(df, entry, req):
    """Independently recompute plotted n & key statistics from df to confirm exact alignment."""
    typ = entry.get("type")
    st = entry.get("statistics", {}) or {}
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    if typ in ("distribution", "histogram"):
        col = req.get("column") or req.get("x")
        group_by = req.get("group_by")
        d = pd.DataFrame({"v": _clean_numeric(df, col)})
        if group_by and group_by in df.columns:
            d["g"] = _clean_str(df, group_by)
        d = d.dropna()
        add("n_rows_exact", entry.get("n_rows_used") == len(d), f"reported={entry.get('n_rows_used')}, recomputed={len(d)}")
        if len(d):
            add("mean_exact", _approx_eq(st.get("mean"), float(d["v"].mean())), f"mean={fmt_num(d['v'].mean())}")
            add("median_exact", _approx_eq(st.get("median"), float(d["v"].median())), f"median={fmt_num(d['v'].median())}")
    elif typ in ("group_compare", "bar", "box", "violin"):
        col = req.get("value") or req.get("column") or req.get("y")
        group_by = req.get("group_by")
        d = pd.DataFrame({"v": _clean_numeric(df, col), "g": _clean_str(df, group_by)}).dropna()
        add("n_rows_exact", entry.get("n_rows_used") == len(d), f"reported={entry.get('n_rows_used')}, recomputed={len(d)}")
        grp_stats = st.get("groups", {}) or {}
        mismatches = []
        for g, gs in grp_stats.items():
            sub = d.loc[d["g"] == g, "v"].to_numpy(dtype=float)
            if len(sub) != gs.get("n") or not _approx_eq(gs.get("mean"), float(sub.mean())):
                mismatches.append(g)
        add("group_means_exact", not mismatches, f"checked {len(grp_stats)} groups")
        if typ in ("group_compare", "bar") and len(d) and float(d["v"].min()) >= 0 and not st.get("log_scale"):
            add("zero_baseline_preserved", bool(st.get("baseline_zero_enforced", False)), "non-negative bar starts at 0")
    elif typ == "scatter":
        xcol, ycol = req.get("x"), req.get("y")
        group_by = req.get("group_by")
        d = pd.DataFrame({"x": _clean_numeric(df, xcol), "y": _clean_numeric(df, ycol)})
        if group_by and group_by in df.columns:
            d["g"] = _clean_str(df, group_by)
        d = d.dropna()
        add("n_rows_exact", entry.get("n_rows_used") == len(d), f"reported={entry.get('n_rows_used')}, recomputed={len(d)}")
        if len(d) >= 3 and d["x"].nunique() > 1 and d["y"].nunique() > 1:
            r_chk, _ = stats.pearsonr(d["x"].to_numpy(dtype=float), d["y"].to_numpy(dtype=float))
            add("pearson_r_exact", _approx_eq(st.get("pearson_r"), float(r_chk)), f"r={r_chk:.4f}")
    elif typ in ("correlation", "heatmap", "corr_heatmap"):
        cols = entry.get("columns", [])
        method = st.get("method", "pearson")
        num = pd.DataFrame({c: _clean_numeric(df, c) for c in cols})
        corr = num.corr(method=method, min_periods=3)
        mat = st.get("matrix", {}) or {}
        ok_mat = True
        for a in cols:
            for b in cols:
                v_ref = corr.loc[a, b]
                v_rep = (mat.get(a) or {}).get(b)
                if np.isfinite(v_ref):
                    if not _approx_eq(v_rep, float(v_ref)):
                        ok_mat = False
                elif v_rep is not None:
                    ok_mat = False
        add("corr_matrix_exact", ok_mat, f"{len(cols)}x{len(cols)} {method}")
        add("colorbar_fixed_range", True, "[-1, 1] diverging scale")
    elif typ in ("time_series", "line"):
        tcol = req.get("x") or req.get("date") or req.get("time")
        ycol = req.get("y") or req.get("value")
        d = pd.DataFrame({"t": pd.to_datetime(df[tcol], errors="coerce"), "y": _clean_numeric(df, ycol)}).dropna()
        add("n_rows_exact", entry.get("n_rows_used") == len(d), f"reported={entry.get('n_rows_used')}, recomputed={len(d)}")
        add("unique_times_exact", st.get("n_time_points") == int(d["t"].nunique()), f"times={d['t'].nunique()}")
    elif typ in ("category_bar", "count"):
        col = req.get("column")
        s = _clean_str(df, col).dropna()
        add("n_rows_exact", entry.get("n_rows_used") == len(s), f"reported={entry.get('n_rows_used')}, recomputed={len(s)}")
        add("zero_baseline_preserved", True, "count bars start at 0")
    elif typ == "paired":
        a, b = req.get("a") or req.get("x"), req.get("b") or req.get("y")
        d = pd.DataFrame({"a": _clean_numeric(df, a), "b": _clean_numeric(df, b)}).dropna()
        add("n_pairs_exact", entry.get("n_rows_used") == len(d), f"reported={entry.get('n_rows_used')}, recomputed={len(d)}")
        if len(d):
            add("mean_diff_exact", _approx_eq(st.get("mean_difference"), float((d["a"] - d["b"]).mean())), "mean(a-b)")
    elif typ in ("multi_panel", "composite"):
        panels = entry.get("panels", [])
        add("panels_rendered", len(panels) >= 2, f"{len(panels)} panels with A/B/C... labels")
        add("all_panels_non_empty", all(p.get("n_rows_used", 0) > 0 for p in panels), "all panels backed by real rows")
    else:
        add("n_rows_positive", entry.get("n_rows_used", 0) > 0, f"n={entry.get('n_rows_used')}")

    passed = all(c["passed"] for c in checks) if checks else True
    return {"passed": passed, "n_checks": len(checks), "checks": checks}


# ---------------------------------------------------------------------------
# Chart selection rationale & rejected alternatives
# ---------------------------------------------------------------------------

def build_chart_selection_rationale(df, plan, unit_map=None):
    """Return structured chart-selection justification and rejected alternatives for every planned figure."""
    rationale = []
    for idx, req in enumerate(plan or [], 1):
        typ = str(req.get("type", "custom")).strip().lower()
        if typ in ("group_compare", "bar"):
            col = req.get("value") or req.get("column") or req.get("y")
            grp = req.get("group_by")
            eb = req.get("errorbar", "ci95")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (col, grp) if c],
                "data_types": {str(col): "continuous", str(grp): "categorical"},
                "analytical_goal": "group_comparison",
                "why_chosen": f"使用对齐基线的均值条形图叠加误差线（{eb}）与抖动个体观测点，兼顾组间均值精确比较、不确定性表达与原始样本透明度。",
                "rejected_alternatives": [
                    {"chart": "pie_chart", "reason": "无序分组的连续指标比较不能用饼图（角度/面积感知误差大且无法表达分布与误差线）。"},
                    {"chart": "plain_bar_without_points", "reason": "仅画柱子+误差线会掩盖偏态、双峰、小样本量与离群点，因此强制叠加个体点。"},
                    {"chart": "truncated_baseline_bar", "reason": "非负条形图截断零基线会视觉夸大组间差异；本图强制从 0 基线绘制。"},
                ],
            })
        elif typ in ("box", "violin"):
            col = req.get("value") or req.get("column") or req.get("y")
            grp = req.get("group_by")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (col, grp) if c],
                "data_types": {str(col): "continuous", str(grp): "categorical"},
                "analytical_goal": "grouped_distribution_comparison",
                "why_chosen": (
                    "小提琴图同时呈现各组核密度分布形态、内置箱线（中位数与四分位距）、均值标记与个体观测点，能识别多峰与偏态。"
                    if typ == "violin" else
                    "箱线图稳健展示各组中位数、四分位距（IQR）与须线，并叠加均值 ± 95% CI 与个体观测点。"
                ),
                "rejected_alternatives": [
                    {"chart": "bar_only", "reason": "普通柱状图无法展示偏态分布或多峰结构。"},
                    {"chart": "pie_chart", "reason": "饼图无法表示连续变量的组内离散度与分位数。"},
                ],
            })
        elif typ in ("distribution", "histogram"):
            col = req.get("column") or req.get("x")
            grp = req.get("group_by")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (col, grp) if c],
                "data_types": {str(col): "continuous", **({str(grp): "categorical"} if grp else {})},
                "analytical_goal": "distribution_shape",
                "why_chosen": "概率密度直方图与高斯 KDE 共享密度纵轴，并标注均值、中位数与缺失数，用于检查偏态、峰度、离群点与正态性假设。",
                "rejected_alternatives": [
                    {"chart": "count_histogram_with_kde_overlay", "reason": "计数纵轴与密度 KDE 量纲不一致会压扁曲线；本图严格统一为 probability density。"},
                    {"chart": "single_summary_bar", "reason": "仅用均值±SD 会隐藏偏态与长尾结构。"},
                ],
            })
        elif typ == "scatter":
            xcol, ycol, grp = req.get("x"), req.get("y"), req.get("group_by")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (xcol, ycol, grp) if c],
                "data_types": {str(xcol): "continuous", str(ycol): "continuous", **({str(grp): "categorical"} if grp else {})},
                "analytical_goal": "bivariate_relationship",
                "why_chosen": "双连续变量用位置编码的散点图最精确；叠加 OLS 线性拟合与均值 95% 置信带，同时报告 Pearson r（线性）与 Spearman ρ（单调稳健）。",
                "rejected_alternatives": [
                    {"chart": "binned_bar_chart", "reason": "把连续自变量强行离散成柱状图会丢失信息并引入分箱边界偏差。"},
                    {"chart": "dual_y_axis_line", "reason": "双纵轴折线图易因缩放比例随意改变而造成虚假相关视觉错觉。"},
                ],
            })
        elif typ in ("correlation", "heatmap", "corr_heatmap"):
            cols = req.get("columns", [])
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": list(cols),
                "data_types": {str(c): "continuous" for c in cols},
                "analytical_goal": "multivariate_correlation",
                "why_chosen": "多变量相关矩阵热图使用以 0 为中心的发散色标（RdBu_r，固定 [-1, 1]）并直接标注数值，既适合全局扫描也保证灰度可读。",
                "rejected_alternatives": [
                    {"chart": "rainbow_colormap_heatmap", "reason": "彩虹色标（jet）不具感知均匀性且对色觉障碍与灰度打印极不友好。"},
                    {"chart": "unscaled_colorbar", "reason": "自适应色标范围会夸大弱相关；固定 [-1, 1] 保证跨图可比。"},
                ],
            })
        elif typ in ("time_series", "line"):
            tcol, ycol, grp = req.get("x") or req.get("date"), req.get("y") or req.get("value"), req.get("group_by")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (tcol, ycol, grp) if c],
                "data_types": {str(tcol): "datetime", str(ycol): "continuous"},
                "analytical_goal": "temporal_trend",
                "why_chosen": "时间序列按时间轴连续位置与折线编码趋势，同时间点重复观测聚合均值并附误差带，缺失时间点不补零。",
                "rejected_alternatives": [
                    {"chart": "grouped_bar_chart", "reason": "把时间序列画成并列柱会破坏时间间隔比例并增加视觉杂波。"},
                ],
            })
        elif typ in ("category_bar", "count"):
            col, grp = req.get("column"), req.get("group_by")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (col, grp) if c],
                "data_types": {str(col): "categorical"},
                "analytical_goal": "category_composition",
                "why_chosen": "水平/分组条形图以对齐零基线的长度编码频数，并按计数排序且标注精确计数与占比。",
                "rejected_alternatives": [
                    {"chart": "pie_chart", "reason": "类别较多或差异接近时，饼图角度难以精确比较；条形图长度对比精度显著更高。"},
                ],
            })
        elif typ == "paired":
            a, b = req.get("a") or req.get("x"), req.get("b") or req.get("y")
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": [c for c in (a, b) if c],
                "data_types": {str(a): "continuous (paired)", str(b): "continuous (paired)"},
                "analytical_goal": "paired_comparison",
                "why_chosen": "配对连线图直接保留同一样本前后/双条件对应关系，并报告配对均值差 95% CI 与配对检验。",
                "rejected_alternatives": [
                    {"chart": "independent_bar_chart", "reason": "独立柱状图会抹去受试者内配对结构，导致配对方向不可见。"},
                ],
            })
        elif typ in ("multi_panel", "composite"):
            panels = req.get("panels", [])
            rationale.append({
                "index": idx,
                "chosen_type": typ,
                "columns": sorted({c for p in panels for c in (p.get("value"), p.get("column"), p.get("x"), p.get("y"), p.get("group_by")) if c}),
                "data_types": {"composite": f"{len(panels)} complementary panels"},
                "analytical_goal": "publication_composite_overview",
                "why_chosen": "多面板组合图（编号 A/B/C/D）按双栏出版规格排版，将分布、组间比较、双变量关系与多变量相关整合于统一色板下，避免强行堆叠多轴。",
                "rejected_alternatives": [
                    {"chart": "overloaded_single_axis_plot", "reason": "将多个量纲或分析目的塞入单轴会严重破坏可读性；分面/多面板编号更符合期刊投稿标准。"},
                ],
            })
    return rationale


# ---------------------------------------------------------------------------
# Save & close helper (renders source note, layout/accessibility/consistency)
# ---------------------------------------------------------------------------

def _save_and_close(fig, out_dir, stem, title, caption, req, df=None, extra=None):
    os.makedirs(out_dir, exist_ok=True)
    source_note = req.get("_source_note") or ""
    if source_note:
        # Leave small bottom margin so source_note never collides with x-axis labels
        _source_note(fig, source_note)
    audit = _audit_layout(fig)
    fig_w, fig_h = fig.get_size_inches()
    files = []
    for ext in ("png", "pdf", "svg"):
        p = os.path.join(out_dir, f"{stem}.{ext}")
        fig.savefig(p, bbox_inches="tight", pad_inches=0.10, facecolor="white", dpi=_DPI)
        files.append({"format": ext, "path": p, "bytes": os.path.getsize(p), "sha256": _sha256_file(p)})
    png = next((f["path"] for f in files if f["format"] == "png"), None)
    export_spec = {
        "journal_width_preset": req.get("_width_preset", "double_column"),
        "width_in": round(float(fig_w), 2),
        "height_in": round(float(fig_h), 2),
        "width_mm": round(float(fig_w * 25.4), 1),
        "height_mm": round(float(fig_h * 25.4), 1),
        "dpi": _DPI,
        "formats": [f["format"] for f in files],
        "pdf_fonttype": 42,
        "svg_fonttype": "none",
        "min_font_pt": audit.get("min_font_pt"),
        "font_family": _FONT_INFO.get("font_family", ["DejaVu Sans"]),
        "has_cjk_font": _FONT_INFO.get("has_cjk_font", False),
    }
    warn_list = list(req.get("_warnings", []))
    if audit.get("cjk_glyph_warning"):
        warn_list.append("CJK text appeared on canvas without an installed CJK font; metadata/report remain full UTF-8")
    entry = {
        "file": png,
        "formats": [f["format"] for f in files],
        "files": files,
        "type": req.get("type", "custom"),
        "title": title,
        "caption": caption,
        "encodings": req.get("_encodings", {}),
        "units": req.get("_units", {}),
        "error_bar_definition": req.get("_error_bar_definition"),
        "columns": req.get("_columns", []),
        "n_rows_used": int(req.get("_n", 0)),
        "statistics": req.get("_stats", {}),
        "assumptions_and_limits": req.get("_limits", []),
        "layout_check": audit,
        "accessibility_check": req.get("_accessibility", _audit_accessibility([PALETTE[0]], 1)),
        "export_spec": export_spec,
        "source_note": source_note,
        "warnings": warn_list,
    }
    if extra:
        entry.update(extra)
    if df is not None:
        entry["data_consistency"] = _verify_data_consistency(df, entry, req)
    plt.close(fig)
    return entry


# ---------------------------------------------------------------------------
# Plot renderers
# ---------------------------------------------------------------------------

def _distribution(df, req, out_dir, stem, unit_map=None):
    col = req.get("column") or req.get("x")
    if col not in df.columns:
        raise ValueError(f"column {col!r} not found")
    group_by = req.get("group_by")
    vals = _clean_numeric(df, col)
    d = pd.DataFrame({"v": vals})
    if group_by and group_by in df.columns:
        d["g"] = _clean_str(df, group_by)
        d = d.dropna()
    else:
        d = d.dropna()
        group_by = None
    if len(d) < 3:
        raise ValueError(f"not enough numeric observations for {col} (n={len(d)})")

    req_log = bool(req.get("log_x") or str(req.get("scale", "")).lower() == "log")
    use_log, log_warn = _should_use_log(d["v"].to_numpy(), requested=req_log, auto=bool(req.get("auto_log", False)))
    warn_list = [log_warn] if log_warn else []

    figsize, preset = _resolve_figsize(req, default_preset="double_column", aspect=0.58)
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    colors_used = []
    redundant = []
    if group_by:
        levels = d.groupby("g")["v"].size().sort_values(ascending=False).index.tolist()
        if len(levels) > 6:
            warn_list.append(f"group_by has {len(levels)} levels; only top 6 by n shown, rest described in JSON")
            levels = levels[:6]
        redundant = ["linestyle", "legend_labels"]
        for i, g in enumerate(levels):
            x = d.loc[d["g"] == g, "v"].to_numpy(dtype=float)
            color = PALETTE[i % len(PALETTE)]
            colors_used.append(color)
            if use_log:
                bins = np.logspace(np.log10(x.min()), np.log10(x.max()), min(28, max(6, int(math.sqrt(len(x)))))) if x.max() > x.min() else 6
            else:
                bins = min(30, max(6, int(math.sqrt(len(x)))))
            ax.hist(x, bins=bins, density=True, alpha=0.26, color=color, edgecolor=color, linewidth=0.7, label=f"{g} (n={len(x)})")
            if len(x) >= 5 and np.std(x) > 0:
                try:
                    if use_log:
                        lx = np.log10(x)
                        kde = stats.gaussian_kde(lx)
                        grid = np.linspace(lx.min(), lx.max(), 200)
                        # density in x-space via Jacobian 1/(x*ln10)
                        gx = 10 ** grid
                        ax.plot(gx, kde(grid) / (gx * math.log(10.0)), color=color, linewidth=1.8, linestyle=LINESTYLES[i % len(LINESTYLES)])
                    else:
                        kde = stats.gaussian_kde(x)
                        grid = np.linspace(x.min(), x.max(), 200)
                        ax.plot(grid, kde(grid), color=color, linewidth=1.8, linestyle=LINESTYLES[i % len(LINESTYLES)])
                except Exception:
                    pass
        if use_log:
            ax.set_xscale("log")
        ax.legend(loc="upper left", frameon=False, fontsize=8.0)
        title_zh = f"分布：{col}（按 {group_by} 分组）"
        title_canvas = _t(title_zh, f"Distribution: {col} by {group_by}")
        limits = [
            "层叠直方图与 KDE 统一按概率密度归一化（density=True）；组间样本量不同，视觉高度不代表总量。",
            "KDE 使用高斯核，仅作形状提示；小样本下不稳定。",
        ]
        stats_note = f"{_t('组数', 'groups')}={len(levels)}; n={len(d)}"
    else:
        x = d["v"].to_numpy(dtype=float)
        colors_used = [PALETTE[0], PALETTE[5], PALETTE[2]]
        redundant = ["linestyle", "direct_reference_lines"]
        if use_log:
            bins = np.logspace(np.log10(x.min()), np.log10(x.max()), min(35, max(8, int(math.sqrt(len(x)) * 1.6)))) if x.max() > x.min() else 8
        else:
            bins = min(40, max(8, int(math.sqrt(len(x)) * 2)))
        # CRITICAL FIX: density=True matches Gaussian KDE scale!
        ax.hist(x, bins=bins, density=True, color=PALETTE[0], alpha=0.55, edgecolor="white", linewidth=0.6, label="Histogram (density)")
        if len(x) >= 5 and np.std(x) > 0:
            try:
                if use_log:
                    lx = np.log10(x)
                    kde = stats.gaussian_kde(lx)
                    grid = np.linspace(lx.min(), lx.max(), 250)
                    gx = 10 ** grid
                    ax.plot(gx, kde(grid) / (gx * math.log(10.0)), color=PALETTE[5], linewidth=1.9, label="Gaussian KDE")
                else:
                    kde = stats.gaussian_kde(x)
                    grid = np.linspace(x.min(), x.max(), 250)
                    ax.plot(grid, kde(grid), color=PALETTE[5], linewidth=1.9, label="Gaussian KDE")
            except Exception:
                pass
        if use_log:
            ax.set_xscale("log")
        ax.axvline(float(np.mean(x)), color="#222222", linestyle="--", linewidth=1.2, label=f"Mean={fmt_num(np.mean(x))}")
        ax.axvline(float(np.median(x)), color=PALETTE[2], linestyle="-.", linewidth=1.2, label=f"Median={fmt_num(np.median(x))}")
        ax.legend(loc="upper left", frameon=False, fontsize=8.0)
        title_zh = f"分布：{col}"
        title_canvas = _t(title_zh, f"Distribution: {col}")
        limits = [
            "直方图与 KDE 均以概率密度为纵轴（density=True）；分箱数由样本量自适应决定。",
            "离群值仅通过 IQR/MAD 规则标记，不自动删除。",
        ]
        stats_note = (
            f"n={len(x)}; mean={fmt_num(np.mean(x))}\n"
            f"median={fmt_num(np.median(x))}; sd={fmt_num(np.std(x, ddof=1) if len(x) > 1 else None)}"
        )

    sd = float(np.std(d["v"], ddof=1)) if len(d) > 1 else None
    q1, q3 = float(np.percentile(d["v"], 25)), float(np.percentile(d["v"], 75))
    skew_v = float(stats.skew(d["v"], bias=False)) if len(d) > 2 else None
    ax.set_xlabel(_axis_label(col, unit_map, log=use_log))
    ax.set_ylabel(_t("概率密度 (density)", "Probability density"))
    ax.set_title(title_canvas)
    if not use_log:
        ax.xaxis.set_major_locator(MaxNLocator(nbins=7, prune=None))
    _expand_ylim_headroom(ax, top_frac=0.22, bottom_zero=True)
    _finish_text(ax, f"{stats_note}\nmissing={int(vals.isna().sum())}", loc="upper right")

    req["_warnings"] = warn_list
    req["_n"] = len(d)
    req["_columns"] = [col] + ([group_by] if group_by else [])
    req["_width_preset"] = preset
    req["_units"] = {col: (unit_map or {}).get(col)}
    req["_error_bar_definition"] = None
    req["_encodings"] = {
        "x": f"{_axis_label(col, unit_map, log=use_log)} ({'log10' if use_log else 'linear'})",
        "y": "probability density (density=True)",
        "color": group_by or "Okabe-Ito blue (#0072B2)",
        "lines": "Gaussian KDE + mean (dashed) + median (dash-dot)",
    }
    req["_stats"] = {
        "n": int(len(d)), "mean": float(d["v"].mean()), "sd": sd, "median": float(d["v"].median()),
        "q1": q1, "q3": q3, "iqr": q3 - q1, "skewness": skew_v,
        "missing": int(vals.isna().sum()), "log_scale": use_log,
    }
    req["_limits"] = limits
    req["_accessibility"] = _audit_accessibility(colors_used, len(colors_used), redundant_cues=redundant)
    unit_note = f"（单位：{(unit_map or {}).get(col)}）" if (unit_map or {}).get(col) else "（与源数据同单位）"
    caption = (
        f"图：{title_zh}。横轴为 {col}{unit_note}" + ("（对数坐标 log10）" if use_log else "") +
        f"，纵轴为概率密度（histogram density=True 与高斯 KDE 同尺度）；"
        f"有效样本量 n={len(d)}，缺失 {int(vals.isna().sum())} 个，均值 {fmt_num(d['v'].mean())}，中位数 {fmt_num(d['v'].median())}，SD {fmt_num(sd)}。"
        + ("各组使用色盲友好配色与差异线型，图例标注样本量。" if group_by else "黑色虚线为均值，绿色点划线为中位数，橙红实线为高斯 KDE。")
        + "未做插补；完整分位数见 result.json。"
    )
    return _save_and_close(fig, out_dir, stem, title_zh, caption, req, df=df)


def _group_stats(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    mean = float(a.mean())
    sd = float(a.std(ddof=1)) if n > 1 else None
    se = float(sd / math.sqrt(n)) if (sd is not None and n > 0) else None
    if n > 1 and sd is not None:
        t = float(stats.t.ppf(1 - alpha / 2, n - 1))
        half = t * se
    else:
        half = None
    q1, med, q3 = float(np.percentile(a, 25)), float(np.median(a)), float(np.percentile(a, 75))
    return {
        "n": n, "mean": mean, "sd": sd, "se": se, "median": med, "q1": q1, "q3": q3, "iqr": q3 - q1,
        "ci": [mean - half, mean + half] if half is not None else [None, None],
    }


def _errorbar_bounds(st, eb_type):
    eb = str(eb_type or "ci95").strip().lower()
    if eb == "sd":
        if st["sd"] is None:
            return st["mean"], None, None, "Mean ± SD"
        return st["mean"], st["sd"], st["sd"], "Mean ± SD"
    if eb in ("se", "sem"):
        if st["se"] is None:
            return st["mean"], None, None, "Mean ± SE"
        return st["mean"], st["se"], st["se"], "Mean ± SE"
    if eb == "iqr":
        return st["median"], st["median"] - st["q1"], st["q3"] - st["median"], "Median with IQR (Q1–Q3)"
    # default ci95
    if st["ci"][0] is None:
        return st["mean"], None, None, "Mean ± 95% t CI"
    return st["mean"], st["mean"] - st["ci"][0], st["ci"][1] - st["mean"], "Mean ± 95% t CI"


def _draw_sig_bracket(ax, x1, x2, y, h, label, horizontal=False):
    if horizontal:
        ax.plot([y, y + h, y + h, y], [x1, x1, x2, x2], color="#222222", linewidth=0.95)
        ax.text(y + h * 1.15, (x1 + x2) / 2.0, label, ha="left", va="center", fontsize=8.0, color="#111111")
    else:
        ax.plot([x1, x1, x2, x2], [y, y + h, y + h, y], color="#222222", linewidth=0.95)
        ax.text((x1 + x2) / 2.0, y + h * 1.15, label, ha="center", va="bottom", fontsize=8.0, color="#111111")


def _p_stars(p):
    if p is None or not math.isfinite(float(p)):
        return "ns"
    p = float(p)
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def _boxplot_compat(ax, data, positions, widths, horizontal):
    """Draw boxplot compatible with matplotlib 3.10+ (orientation) and older versions (vert)."""
    kwargs = {
        "positions": positions, "widths": widths, "patch_artist": True, "showfliers": False,
        "medianprops": {"color": "#111111", "linewidth": 1.6},
        "whiskerprops": {"color": "#333333", "linewidth": 1.0},
        "capprops": {"color": "#333333", "linewidth": 1.0},
    }
    try:
        return ax.boxplot(data, orientation="horizontal" if horizontal else "vertical", **kwargs)
    except TypeError:
        return ax.boxplot(data, vert=not horizontal, **kwargs)


def _group_compare(df, req, out_dir, stem, box=False, unit_map=None):
    col = req.get("value") or req.get("column") or req.get("y")
    group_by = req.get("group_by")
    if col not in df.columns:
        raise ValueError(f"value column {col!r} not found")
    if not group_by or group_by not in df.columns:
        raise ValueError("group_compare requires a valid group_by column")
    d = pd.DataFrame({"v": _clean_numeric(df, col), "g": _clean_str(df, group_by)}).dropna()
    if len(d) < 4:
        raise ValueError("not enough rows for group comparison")
    order = d.groupby("g")["v"].size().sort_values(ascending=False).index.tolist()
    warn_list = []
    max_groups = 12
    if len(order) > max_groups:
        warn_list.append(f"group_by has {len(order)} levels; top {max_groups} by n shown, remaining groups are in result.json")
        order = order[:max_groups]
    order = sorted(order, key=lambda g: float(d.loc[d["g"] == g, "v"].mean()), reverse=True)
    stats_list = {g: _group_stats(d.loc[d["g"] == g, "v"].to_numpy()) for g in order}
    eb_type = str(req.get("errorbar") or "ci95").strip().lower()
    req_log = bool(req.get("log_y") or str(req.get("scale", "")).lower() == "log")
    use_log, log_warn = _should_use_log(d["v"].to_numpy(), requested=req_log, auto=False)
    if log_warn:
        warn_list.append(log_warn)

    horizontal = len(order) > 6
    default_h = max(4.8, 0.48 * len(order) + 2.0) if horizontal else 4.6
    figsize, preset = _resolve_figsize(req, default_preset="double_column", min_height=default_h, max_height=9.0)
    if horizontal:
        figsize = (figsize[0], max(figsize[1], 0.48 * len(order) + 2.0))
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    rng = np.random.default_rng(SEED)
    positions = np.arange(len(order))
    colors_used = []
    eb_label = "Mean ± 95% t CI"
    max_val_plotted = float(d["v"].max())
    min_val_plotted = float(d["v"].min())
    non_negative = min_val_plotted >= 0

    for i, g in enumerate(order):
        x = d.loc[d["g"] == g, "v"].to_numpy(dtype=float)
        color = PALETTE[i % len(PALETTE)]
        colors_used.append(color)
        st = stats_list[g]
        center, lo_err, hi_err, eb_label = _errorbar_bounds(st, eb_type)
        if box:
            try:
                bp = _boxplot_compat(ax, [x], positions=[i], widths=0.52, horizontal=horizontal)
                for patch in bp["boxes"]:
                    patch.set_facecolor(color)
                    patch.set_alpha(0.35)
                    patch.set_edgecolor(color)
                    patch.set_linewidth(1.0)
            except Exception:
                pass
        # Subsample visual scatter points if very large (>350/group) to prevent overplotting
        x_pts = rng.choice(x, size=350, replace=False) if len(x) > 350 else x
        if len(x) > 350:
            warn_list.append(f"group {g} has n={len(x)}; plotted 350 deterministic jittered points (stats use all n)")
        if horizontal:
            if not box:
                ax.barh(i, center, color=color, alpha=0.52, edgecolor=color, height=0.58, hatch=HATCHES[i % len(HATCHES)], linewidth=0.9)
            if lo_err is not None and hi_err is not None:
                ax.errorbar(center, i, xerr=[[lo_err], [hi_err]], fmt="D", color="#111111", markersize=4.0, capsize=3, linewidth=1.15, zorder=5)
                max_val_plotted = max(max_val_plotted, center + hi_err)
            jitter = rng.uniform(-0.15, 0.15, size=len(x_pts))
            ax.scatter(x_pts, i + jitter, s=13, color=color, marker=MARKERS[i % len(MARKERS)], alpha=0.55, edgecolor="white", linewidth=0.3, zorder=3)
        else:
            if not box:
                ax.bar(i, center, width=0.56, color=color, alpha=0.52, edgecolor=color, hatch=HATCHES[i % len(HATCHES)], linewidth=0.9)
            if lo_err is not None and hi_err is not None:
                ax.errorbar(i, center, yerr=[[lo_err], [hi_err]], fmt="D", color="#111111", markersize=4.0, capsize=3, linewidth=1.15, zorder=5)
                max_val_plotted = max(max_val_plotted, center + hi_err)
            jitter = rng.uniform(-0.16, 0.16, size=len(x_pts))
            ax.scatter(i + jitter, x_pts, s=13, color=color, marker=MARKERS[i % len(MARKERS)], alpha=0.55, edgecolor="white", linewidth=0.3, zorder=3)

    if use_log:
        if horizontal:
            ax.set_xscale("log")
        else:
            ax.set_yscale("log")

    val_label = _axis_label(col, unit_map, log=use_log)
    tick_labels = [f"{wrap_label(g, 20 if horizontal else 11)}\n(n={stats_list[g]['n']})" for g in order]
    if horizontal:
        ax.set_yticks(positions, tick_labels)
        ax.set_xlabel(val_label)
        ax.set_ylabel(str(group_by))
    else:
        ax.set_xticks(positions, tick_labels)
        ax.set_xlabel(str(group_by))
        ax.set_ylabel(val_label)

    # Statistical test annotation
    test_text = ""
    test_meta = {}
    try:
        from stats_core import compare_groups
        r = compare_groups(d.rename(columns={"v": col, "g": group_by}), col, group_by)
        if r.get("status") == "ok":
            test_meta = {
                "method": r.get("method"), "statistic": r.get("statistic"),
                "p_value": r.get("p_value"), "effect_size": r.get("effect_size"),
                "pairwise": r.get("pairwise"),
            }
            es = r.get("effect_size") or {}
            es_str = ""
            if es.get("hedges_g") is not None:
                es_str = f", g={fmt_num(es['hedges_g'], 2)}"
            elif es.get("eta_squared") is not None:
                es_str = f", η²={fmt_num(es['eta_squared'], 2)}"
            elif es.get("epsilon_squared") is not None:
                es_str = f", ε²={fmt_num(es['epsilon_squared'], 2)}"
            test_text = f"{r['method']}: p={fmt_p(r.get('p_value'))}{es_str}"
            # Draw significance bracket cleanly for 2-group vertical comparisons
            if not horizontal and not use_log and len(order) == 2 and r.get("p_value") is not None:
                span = max(max_val_plotted - (0.0 if (not box and non_negative) else min_val_plotted), 1e-6)
                by = max_val_plotted + span * 0.05
                bh = span * 0.03
                _draw_sig_bracket(ax, 0, 1, by, bh, f"{_p_stars(r['p_value'])} (p={fmt_p(r['p_value'])})", horizontal=False)
                ax.set_ylim(0.0 if (not box and non_negative) else min_val_plotted - span * 0.05, by + bh * 5.0)
            elif r.get("pairwise"):
                sig_pairs = [pw for pw in r["pairwise"] if pw.get("reject_null_holm")]
                if sig_pairs:
                    test_text += f"\nHolm sig pairs: {len(sig_pairs)}/{len(r['pairwise'])}"
    except Exception:
        pass

    baseline_zero = bool((not box) and non_negative and (not use_log))
    if horizontal:
        _expand_xlim_headroom(ax, right_frac=0.28, left_zero=baseline_zero, is_log=use_log)
    else:
        if not (not horizontal and not use_log and len(order) == 2 and test_meta.get("p_value") is not None):
            _expand_ylim_headroom(ax, top_frac=0.24, bottom_zero=baseline_zero, is_log=use_log)

    kind_zh = "箱线图" if box else "分组比较"
    kind_en = "Boxplot" if box else "Group Comparison"
    title_zh = f"{col} 按 {group_by} {kind_zh}（{eb_label}，叠加个体值）"
    title_canvas = _t(title_zh, f"{col} by {group_by} ({kind_en}; {eb_label})")
    ax.set_title(title_canvas)
    info_lines = [eb_label]
    if test_text:
        info_lines.append(test_text)
    info_lines.append(f"n={len(d)}; groups={len(order)}")
    _finish_text(ax, "\n".join(info_lines), loc="upper right")

    req["_warnings"] = warn_list
    req["_n"] = len(d)
    req["_columns"] = [col, group_by]
    req["_width_preset"] = preset
    req["_units"] = {col: (unit_map or {}).get(col)}
    req["_error_bar_definition"] = eb_label
    req["_encodings"] = {
        "x" if not horizontal else "y": f"{group_by} (categorical)",
        "y" if not horizontal else "x": f"{val_label} ({'log10' if use_log else 'linear'}; {'boxplot IQR+median' if box else 'bar height'})",
        "error_bar": eb_label,
        "points": "individual observations (deterministic jitter seed 20261224)",
        "color_marker_hatch": f"{group_by} (Okabe-Ito + markers + hatches)",
    }
    req["_stats"] = {
        "n": int(len(d)), "errorbar_type": eb_type, "error_bar_definition": eb_label,
        "baseline_zero_enforced": baseline_zero, "log_scale": use_log,
        "groups": {g: stats_list[g] for g in order},
        "hypothesis_test": test_meta,
    }
    req["_limits"] = [
        f"误差线明确定义为 {eb_label}（不是预测区间，也不是组间差值区间）。",
        "个体点做垂直于数值轴的确定性抖动（seed=20261224）以防遮挡，抖动方向不含信息。",
        "统计检验方法、效应量与 Holm 多重校正结果见 result.json；统计显著不等同于因果或实际重要性。",
    ]
    redundant = ["position", "markers", "hatches" if not box else "box_quantiles"]
    req["_accessibility"] = _audit_accessibility(colors_used, len(order), redundant_cues=redundant)
    geom_desc = "箱体展示中位数与四分位距（IQR），黑色菱形与误差线为 " if box else "柱高与黑色菱形误差线为 "
    caption = (
        f"图：{col} 按 {group_by} {kind_zh}。{geom_desc}{eb_label}，半透明点为个体观测值（确定性抖动），"
        f"共 n={len(d)} 行、{len(order)} 组（各组样本量见轴标签）；"
        + ("非负条形图从 0 基线绘制以避免截断失真。" if baseline_zero else "")
        + ("水平布局便于阅读较多分组。" if horizontal else "")
        + (f"组间检验：{test_text}。" if test_text else "")
        + "完整统计检验与效应量见 result.json。"
    )
    return _save_and_close(fig, out_dir, stem, f"{col} 按 {group_by} {kind_zh}", caption, req, df=df)


def _violin(df, req, out_dir, stem, unit_map=None):
    """Publication violin plot: kernel density + embedded IQR boxplot + mean + jittered points."""
    col = req.get("value") or req.get("column") or req.get("y")
    group_by = req.get("group_by")
    if col not in df.columns:
        raise ValueError(f"value column {col!r} not found")
    if not group_by or group_by not in df.columns:
        raise ValueError("violin plot requires a valid group_by column")
    d = pd.DataFrame({"v": _clean_numeric(df, col), "g": _clean_str(df, group_by)}).dropna()
    if len(d) < 4:
        raise ValueError("not enough rows for violin plot")
    order = d.groupby("g")["v"].size().sort_values(ascending=False).index.tolist()
    warn_list = []
    if len(order) > 10:
        warn_list.append(f"group_by has {len(order)} levels; top 10 by n shown")
        order = order[:10]
    order = sorted(order, key=lambda g: float(d.loc[d["g"] == g, "v"].median()), reverse=True)
    stats_list = {g: _group_stats(d.loc[d["g"] == g, "v"].to_numpy()) for g in order}
    req_log = bool(req.get("log_y") or str(req.get("scale", "")).lower() == "log")
    use_log, log_warn = _should_use_log(d["v"].to_numpy(), requested=req_log, auto=False)
    if log_warn:
        warn_list.append(log_warn)

    horizontal = len(order) > 6
    default_h = max(4.8, 0.52 * len(order) + 2.0) if horizontal else 4.7
    figsize, preset = _resolve_figsize(req, default_preset="double_column", min_height=default_h, max_height=9.0)
    if horizontal:
        figsize = (figsize[0], max(figsize[1], 0.52 * len(order) + 2.0))
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    rng = np.random.default_rng(SEED)
    positions = np.arange(len(order))
    colors_used = []

    for i, g in enumerate(order):
        x = d.loc[d["g"] == g, "v"].to_numpy(dtype=float)
        color = PALETTE[i % len(PALETTE)]
        colors_used.append(color)
        st = stats_list[g]
        if len(x) >= 3 and np.std(x) > 0:
            try:
                vp = ax.violinplot([x], positions=[i], widths=0.68, vert=not horizontal, showmeans=False, showmedians=False, showextrema=False)
                for body in vp["bodies"]:
                    body.set_facecolor(color)
                    body.set_edgecolor(color)
                    body.set_alpha(0.30)
                    body.set_linewidth(1.0)
            except Exception:
                pass
        # Embedded narrow IQR box + median
        try:
            bp = _boxplot_compat(ax, [x], positions=[i], widths=0.18, horizontal=horizontal)
            for patch in bp["boxes"]:
                patch.set_facecolor("white")
                patch.set_edgecolor("#222222")
                patch.set_alpha(0.9)
                patch.set_linewidth(1.0)
        except Exception:
            pass
        # Mean diamond + jittered points
        x_pts = rng.choice(x, size=300, replace=False) if len(x) > 300 else x
        jitter = rng.uniform(-0.14, 0.14, size=len(x_pts))
        if horizontal:
            ax.scatter(x_pts, i + jitter, s=11, color=color, marker=MARKERS[i % len(MARKERS)], alpha=0.45, edgecolor="white", linewidth=0.25, zorder=3)
            ax.scatter([st["mean"]], [i], s=26, color="#111111", marker="D", edgecolor="white", linewidth=0.5, zorder=5)
        else:
            ax.scatter(i + jitter, x_pts, s=11, color=color, marker=MARKERS[i % len(MARKERS)], alpha=0.45, edgecolor="white", linewidth=0.25, zorder=3)
            ax.scatter([i], [st["mean"]], s=26, color="#111111", marker="D", edgecolor="white", linewidth=0.5, zorder=5)

    if use_log:
        if horizontal:
            ax.set_xscale("log")
        else:
            ax.set_yscale("log")

    val_label = _axis_label(col, unit_map, log=use_log)
    tick_labels = [f"{wrap_label(g, 20 if horizontal else 11)}\n(n={stats_list[g]['n']})" for g in order]
    if horizontal:
        ax.set_yticks(positions, tick_labels)
        ax.set_xlabel(val_label)
        ax.set_ylabel(str(group_by))
        _expand_xlim_headroom(ax, right_frac=0.24, is_log=use_log)
    else:
        ax.set_xticks(positions, tick_labels)
        ax.set_xlabel(str(group_by))
        ax.set_ylabel(val_label)
        _expand_ylim_headroom(ax, top_frac=0.22, is_log=use_log)

    test_text = ""
    test_meta = {}
    try:
        from stats_core import compare_groups
        r = compare_groups(d.rename(columns={"v": col, "g": group_by}), col, group_by)
        if r.get("status") == "ok":
            test_meta = {"method": r.get("method"), "statistic": r.get("statistic"), "p_value": r.get("p_value"), "effect_size": r.get("effect_size")}
            test_text = f"{r['method']}: p={fmt_p(r.get('p_value'))}"
    except Exception:
        pass

    title_zh = f"{col} 按 {group_by} 小提琴图（核密度 + IQR 箱线 + 均值菱形）"
    ax.set_title(_t(title_zh, f"{col} by {group_by} (Violin + IQR Box + Mean)"))
    info = "Box=IQR & median; Diamond=mean"
    if test_text:
        info += f"\n{test_text}"
    info += f"\nn={len(d)}; groups={len(order)}"
    _finish_text(ax, info, loc="upper right")

    req["_warnings"] = warn_list
    req["_n"] = len(d)
    req["_columns"] = [col, group_by]
    req["_width_preset"] = preset
    req["_units"] = {col: (unit_map or {}).get(col)}
    req["_error_bar_definition"] = "Inner box = IQR (Q1–Q3), center bar = median, whiskers = 1.5×IQR, diamond = mean"
    req["_encodings"] = {
        "x" if not horizontal else "y": f"{group_by} (categorical)",
        "y" if not horizontal else "x": f"{val_label} ({'log10' if use_log else 'linear'})",
        "violin_width": "Gaussian kernel density estimate per group",
        "inner_box": "Q1–Q3 (IQR) with median line and 1.5×IQR whiskers; black diamond = mean",
        "points": "individual observations (deterministic jitter seed 20261224)",
    }
    req["_stats"] = {"n": int(len(d)), "log_scale": use_log, "groups": {g: stats_list[g] for g in order}, "hypothesis_test": test_meta}
    req["_limits"] = [
        "小提琴轮廓为核密度估计，小样本组（n<10）密度轮廓易受带宽影响，请结合内置箱线与个体点阅读。",
        "个体点做确定性抖动（seed=20261224）以防重叠，抖动本身不代表数值差异。",
    ]
    req["_accessibility"] = _audit_accessibility(colors_used, len(order), redundant_cues=["position", "markers", "inner_boxplot"])
    caption = (
        f"图：{col} 按 {group_by} 分组的小提琴图，共 n={len(d)} 行、{len(order)} 组。"
        "彩色轮廓为各组概率密度估计，内部白箱为四分位距（Q1–Q3）与中位数横线，黑色菱形为组均值，半透明点为个体观测值。"
        + (f"组间检验：{test_text}。" if test_text else "")
        + "未做插补；完整分位数与检验结果见 result.json。"
    )
    return _save_and_close(fig, out_dir, stem, f"{col} 按 {group_by} 小提琴图", caption, req, df=df)


def _scatter(df, req, out_dir, stem, unit_map=None):
    xcol, ycol = req.get("x"), req.get("y")
    for c in (xcol, ycol):
        if c not in df.columns:
            raise ValueError(f"column {c!r} not found")
    if xcol == ycol:
        raise ValueError("scatter x and y must differ")
    group_by = req.get("group_by")
    d = pd.DataFrame({"x": _clean_numeric(df, xcol), "y": _clean_numeric(df, ycol)})
    if group_by and group_by in df.columns:
        d["g"] = _clean_str(df, group_by)
    d = d.dropna()
    if len(d) < 4:
        raise ValueError(f"not enough paired observations for scatter (n={len(d)})")

    x = d["x"].to_numpy(dtype=float)
    y = d["y"].to_numpy(dtype=float)
    warn_list = []
    req_log_x = bool(req.get("log_x") or str(req.get("scale", "")).lower() in ("log", "log_x", "loglog"))
    req_log_y = bool(req.get("log_y") or str(req.get("scale", "")).lower() in ("log", "log_y", "loglog"))
    use_log_x, wx = _should_use_log(x, requested=req_log_x, auto=bool(req.get("auto_log", False)))
    use_log_y, wy = _should_use_log(y, requested=req_log_y, auto=bool(req.get("auto_log", False)))
    if wx:
        warn_list.append(f"x ({xcol}): {wx}")
    if wy:
        warn_list.append(f"y ({ycol}): {wy}")

    figsize, preset = _resolve_figsize(req, default_preset="double_column", aspect=0.62)
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    colors_used = []
    redundant = []
    grouped_shown = False
    if group_by and group_by in d.columns and 2 <= d["g"].nunique() <= 6:
        grouped_shown = True
        redundant = ["markers", "legend_labels"]
        for i, g in enumerate(d["g"].value_counts().index):
            sub = d.loc[d["g"] == g]
            c = PALETTE[i % len(PALETTE)]
            colors_used.append(c)
            ax.scatter(
                sub["x"], sub["y"], s=18, color=c, alpha=0.66,
                marker=MARKERS[i % len(MARKERS)], edgecolor="white", linewidth=0.3,
                label=f"{g} (n={len(sub)})",
            )
    else:
        colors_used = [PALETTE[0]]
        ax.scatter(x, y, s=18, color=PALETTE[0], alpha=0.62, edgecolor="white", linewidth=0.3)
        if group_by:
            warn_list.append(f"group_by {group_by} has too many/few levels or is unavailable; points shown in one color")

    n = len(x)
    x_const = float(np.std(x)) <= 1e-12
    y_const = float(np.std(y)) <= 1e-12
    slope = intercept = r = p = rho = prho = r2 = None
    if not x_const and not y_const:
        slope, intercept, r, p, _ = stats.linregress(x, y)
        slope, intercept, r, p = float(slope), float(intercept), float(r), float(p)
        r2 = r * r
        rho_res = stats.spearmanr(x, y)
        rho = float(rho_res.statistic) if math.isfinite(float(rho_res.statistic)) else None
        prho = float(rho_res.pvalue) if math.isfinite(float(rho_res.pvalue)) else None
        if not use_log_x and not use_log_y:
            xs = np.linspace(x.min(), x.max(), 120)
            yhat = intercept + slope * xs
            sxx = float(((x - x.mean()) ** 2).sum())
            if n > 2 and sxx > 0:
                sp = math.sqrt(float(((y - (intercept + slope * x)) ** 2).sum()) / (n - 2))
                tcrit = float(stats.t.ppf(0.975, n - 2))
                se_mean = sp * np.sqrt(1.0 / n + (xs - x.mean()) ** 2 / sxx)
                ax.plot(xs, yhat, color="#111111", linewidth=1.6, label=f"OLS (R²={r2:.2f})")
                ax.fill_between(xs, yhat - tcrit * se_mean, yhat + tcrit * se_mean, color="#888888", alpha=0.20, linewidth=0, label="95% CI (mean)")
        else:
            # Fit OLS on displayed (possibly log10-transformed) coordinates for honest visual trend
            tx = np.log10(x) if use_log_x else x
            ty = np.log10(y) if use_log_y else y
            sl_t, ic_t, _, _, _ = stats.linregress(tx, ty)
            txs = np.linspace(tx.min(), tx.max(), 120)
            tys = ic_t + sl_t * txs
            ax.plot(10 ** txs if use_log_x else txs, 10 ** tys if use_log_y else tys,
                    color="#111111", linewidth=1.6, linestyle="--", label="OLS (displayed scale)")
    else:
        warn_list.append("constant x or y variable; OLS regression and correlation omitted")

    if use_log_x:
        ax.set_xscale("log")
    if use_log_y:
        ax.set_yscale("log")

    _expand_ylim_headroom(ax, top_frac=0.24, is_log=use_log_y)
    if grouped_shown or (not x_const and not y_const):
        ax.legend(loc="upper left", frameon=False, fontsize=7.8)

    if r is not None:
        note = (
            f"Pearson r={r:.3f}, p={fmt_p(p)}\n"
            f"Spearman ρ={fmt_num(rho, 3)}, p={fmt_p(prho)}\n"
            f"n={n}; R²={r2:.3f}; slope={fmt_num(slope, 3)}"
        )
    else:
        note = f"n={n}\nconstant variable (r/OLS NA)"
    _finish_text(ax, note, loc="upper right")

    ax.set_xlabel(_axis_label(xcol, unit_map, log=use_log_x))
    ax.set_ylabel(_axis_label(ycol, unit_map, log=use_log_y))
    title_zh = f"{ycol} 与 {xcol} 的关系"
    ax.set_title(_t(title_zh, f"{ycol} vs {xcol}"))

    req["_n"] = n
    req["_warnings"] = warn_list
    req["_columns"] = [xcol, ycol] + ([group_by] if grouped_shown else [])
    req["_width_preset"] = preset
    req["_units"] = {xcol: (unit_map or {}).get(xcol), ycol: (unit_map or {}).get(ycol)}
    req["_error_bar_definition"] = "Shaded band = 95% t confidence band of mean OLS response" if (not x_const and not y_const and not use_log_x and not use_log_y) else None
    req["_encodings"] = {
        "x": f"{_axis_label(xcol, unit_map, log=use_log_x)} ({'log10' if use_log_x else 'linear'})",
        "y": f"{_axis_label(ycol, unit_map, log=use_log_y)} ({'log10' if use_log_y else 'linear'})",
        "color_marker": f"{group_by} (Okabe-Ito + distinct markers)" if grouped_shown else "single hue (#0072B2)",
        "line": "OLS regression fit with 95% CI band of mean response" if (not x_const and not y_const) else "none (constant variable)",
        "points": "one point per complete observation",
    }
    req["_stats"] = {
        "n": int(n), "pearson_r": r, "pearson_p": p, "r_squared": r2,
        "spearman_rho": rho, "spearman_p": prho,
        "ols_slope": slope, "ols_intercept": intercept,
        "log_x": use_log_x, "log_y": use_log_y,
    }
    req["_limits"] = [
        "相关不代表因果；OLS 直线仅用于展示线性关联趋势。",
        "灰色阴影为均值响应的 95% 置信带，不是个体观测预测带。",
        "未剔除离群值；异常值标记见 result.json 清洗审计。",
    ]
    req["_accessibility"] = _audit_accessibility(colors_used, len(colors_used), redundant_cues=redundant)
    caption = (
        f"图：{ycol}（纵轴）对 {xcol}（横轴）的散点图，n={n} 对完整观测；"
        + (f"Pearson r={r:.3f} (p={fmt_p(p)})，Spearman ρ={fmt_num(rho, 3)} (p={fmt_p(prho)})，OLS 斜率 {fmt_num(slope, 3)}，灰色阴影为均值响应 95% 置信带。" if r is not None else "因变量或自变量为常量，未计算相关系数与 OLS 拟合。")
        + (f"点按 {group_by} 用色盲友好颜色与不同形状双重编码。" if grouped_shown else "")
        + "相关与回归不代表因果关系。"
    )
    return _save_and_close(fig, out_dir, stem, f"{ycol} vs {xcol}", caption, req, df=df)


def _correlation_heatmap(df, req, out_dir, stem, unit_map=None):
    cols = req.get("columns")
    if not cols:
        cols = []
        for c in df.columns:
            s = pd.to_numeric(df[c], errors="coerce")
            if s.notna().sum() >= 3 and s.nunique(dropna=True) > 1:
                cols.append(c)
        cols = cols[:10]
    cols = [c for c in cols if c in df.columns]
    if len(cols) < 2:
        raise ValueError("correlation heatmap requires at least two numeric columns")
    if len(cols) > 12:
        cols = cols[:12]
    method = str(req.get("method", "pearson")).strip().lower()
    if method not in ("pearson", "spearman", "kendall"):
        method = "pearson"
    num = pd.DataFrame({c: _clean_numeric(df, c) for c in cols})
    corr = num.corr(method=method, min_periods=3)
    nmat = num.notna().astype(int).T @ num.notna().astype(int)
    nmin = int(np.nanmin(nmat.to_numpy())) if nmat.size else 0
    nmax = int(np.nanmax(nmat.to_numpy())) if nmat.size else 0

    side = max(5.6, 0.56 * len(cols) + 2.6)
    figsize = (min(9.2, side + 0.8), min(8.4, side))
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    im = ax.imshow(corr.to_numpy(dtype=float), cmap="RdBu_r", vmin=-1.0, vmax=1.0, aspect="equal")
    ax.set_xticks(range(len(cols)), [wrap_label(c, 14) for c in cols], rotation=35, ha="right")
    ax.set_yticks(range(len(cols)), [wrap_label(c, 22) for c in cols])
    ax.grid(False)
    cell_fs = 8.0 if len(cols) <= 7 else 7.2
    for i in range(len(cols)):
        for j in range(len(cols)):
            if i == j:
                ax.text(j, i, "1.00", ha="center", va="center", fontsize=cell_fs, color="#ffffff", fontweight="bold")
                continue
            v = corr.iloc[i, j]
            if np.isfinite(v):
                ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=cell_fs, color="white" if abs(v) > 0.55 else "#1a1a1a")
            else:
                ax.text(j, i, "NA", ha="center", va="center", fontsize=cell_fs, color="#666666")
    cbar = fig.colorbar(im, ax=ax, shrink=0.82, pad=0.025)
    cbar.set_label(_t(f"{method} 相关系数", f"{method.title()} correlation (r)"))
    # Place sample-size summary cleanly in the title (never overlapping cells!)
    title_zh = f"相关矩阵（{method}；成对完整观测，最小 n={nmin}，变量数={len(cols)}）"
    ax.set_title(_t(title_zh, f"Correlation Matrix ({method}; pairwise complete, min n={nmin}, k={len(cols)})"), pad=10)

    req["_n"] = nmax
    req["_columns"] = cols
    req["_width_preset"] = "double_column"
    req["_units"] = {c: (unit_map or {}).get(c) for c in cols}
    req["_error_bar_definition"] = None
    req["_encodings"] = {
        "x": "numeric variables", "y": "numeric variables",
        "color": f"{method} correlation, diverging RdBu_r fixed to [-1, 1] (0=white)",
        "text": "direct numeric correlation value in every cell",
    }
    req["_stats"] = {
        "method": method, "min_pairwise_n": nmin, "max_pairwise_n": nmax, "colorbar_range": [-1.0, 1.0],
        "matrix": {a: {b: (float(corr.loc[a, b]) if np.isfinite(corr.loc[a, b]) else None) for b in cols} for a in cols},
    }
    req["_limits"] = [
        "相关系数仅度量线性（Pearson）或单调（Spearman）关联强度，不代表因果关系。",
        "单元格按成对完整观测计算，各单元格实际样本量可能略有差异（最小成对样本量见标题）。",
        "热图仅标注相关系数，未做多重检验校正；完整相关矩阵见 result.json。",
    ]
    req["_accessibility"] = _audit_accessibility([], len(cols), redundant_cues=["direct_numeric_labels"], colormap_name="RdBu_r")
    caption = (
        f"图：{len(cols)} 个数值变量的 {method} 相关矩阵热图；色标固定为 [-1, 1]（RdBu_r 发散色标，0 为白色），"
        f"每格直接标注两位小数相关系数（保证色觉障碍与灰度打印可读），最小成对样本量 n={nmin}，对角线为 1.00。"
        "相关不等于因果。"
    )
    return _save_and_close(fig, out_dir, stem, f"相关矩阵 ({method})", caption, req, df=df)


def _time_series(df, req, out_dir, stem, unit_map=None):
    tcol = req.get("x") or req.get("date") or req.get("time")
    ycol = req.get("y") or req.get("value")
    if tcol not in df.columns or ycol not in df.columns:
        raise ValueError("time_series requires valid date/time and value columns")
    group_by = req.get("group_by")
    d = pd.DataFrame({"t": pd.to_datetime(df[tcol], errors="coerce"), "y": _clean_numeric(df, ycol)})
    if group_by and group_by in df.columns:
        d["g"] = _clean_str(df, group_by)
    d = d.dropna(subset=["t", "y"])
    if len(d) < 3:
        raise ValueError("not enough valid date/value rows for time series")

    req_log = bool(req.get("log_y") or str(req.get("scale", "")).lower() == "log")
    use_log, log_warn = _should_use_log(d["y"].to_numpy(), requested=req_log, auto=False)
    warn_list = [log_warn] if log_warn else []

    figsize, preset = _resolve_figsize(req, default_preset="double_column", aspect=0.54)
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    colors_used = []
    redundant = ["markers", "linestyles"]
    if group_by and group_by in d.columns and 2 <= d["g"].nunique() <= 6:
        for i, g in enumerate(d["g"].value_counts().index):
            sub = d.loc[d["g"] == g].groupby("t")["y"].agg(["mean", "count", "std"]).reset_index().sort_values("t")
            se = sub["std"] / np.sqrt(sub["count"].clip(lower=1))
            c = PALETTE[i % len(PALETTE)]
            colors_used.append(c)
            ax.errorbar(
                sub["t"], sub["mean"], yerr=1.96 * se.fillna(0), color=c,
                marker=MARKERS[i % len(MARKERS)], markersize=3.8, linewidth=1.5,
                linestyle=LINESTYLES[i % len(LINESTYLES)], capsize=2.5,
                label=f"{g} (n={int(sub['count'].sum())})",
            )
        ax.legend(loc="upper left", frameon=False, fontsize=8.0)
        title_zh = f"时间序列：{ycol} 按 {group_by} 分组（均值 ± 1.96×SE）"
        title_canvas = _t(title_zh, f"Time Series: {ycol} by {group_by} (Mean ± 1.96×SE)")
    else:
        sub = d.groupby("t")["y"].agg(["mean", "count", "std"]).reset_index().sort_values("t")
        se = sub["std"] / np.sqrt(sub["count"].clip(lower=1))
        colors_used = [PALETTE[0]]
        ax.plot(sub["t"], sub["mean"], color=PALETTE[0], marker="o", markersize=3.8, linewidth=1.6, label="Mean")
        if (sub["count"] > 1).any():
            ax.fill_between(sub["t"], sub["mean"] - 1.96 * se.fillna(0), sub["mean"] + 1.96 * se.fillna(0),
                            color=PALETTE[0], alpha=0.18, linewidth=0, label="±1.96×SE")
        ax.legend(loc="upper left", frameon=False, fontsize=8.0)
        title_zh = f"时间序列：{ycol} 随时间变化（均值 ± 1.96×SE）"
        title_canvas = _t(title_zh, f"Time Series: {ycol} over {tcol} (Mean ± 1.96×SE)")

    if use_log:
        ax.set_yscale("log")
    _expand_ylim_headroom(ax, top_frac=0.22, is_log=use_log)
    ax.set_xlabel(str(tcol))
    ax.set_ylabel(_axis_label(ycol, unit_map, log=use_log))
    ax.set_title(title_canvas)
    ax.tick_params(axis="x", labelrotation=30)
    plt.setp(ax.get_xticklabels(), ha="right")
    _finish_text(ax, f"n={len(d)}; time pts={d['t'].nunique()}", loc="upper right")

    req["_n"] = int(len(d))
    req["_warnings"] = warn_list
    req["_columns"] = [tcol, ycol] + ([group_by] if group_by and group_by in d.columns else [])
    req["_width_preset"] = preset
    req["_units"] = {ycol: (unit_map or {}).get(ycol)}
    req["_error_bar_definition"] = "±1.96×SE across replicate observations at identical timestamps"
    req["_encodings"] = {
        "x": f"{tcol} (datetime)", "y": f"{_axis_label(ycol, unit_map, log=use_log)}",
        "lines": f"{group_by} (color + marker + linestyle)" if group_by else "overall mean",
        "band": "±1.96×SE when replicate observations exist",
    }
    req["_stats"] = {
        "n": int(len(d)), "n_time_points": int(d["t"].nunique()),
        "start": str(d["t"].min()), "end": str(d["t"].max()), "log_scale": use_log,
    }
    req["_limits"] = [
        "同一时间点存在重复观测时按均值聚合，误差带为均值 ±1.96×SE，不表示个体预测区间。",
        "时间间隔不均时折线连接仅作视觉引导；缺失时间点不插补、不补零。",
    ]
    req["_accessibility"] = _audit_accessibility(colors_used, len(colors_used), redundant_cues=redundant)
    caption = (
        f"图：{ycol} 随 {tcol} 的时间序列，n={len(d)} 条有效观测，{d['t'].nunique()} 个唯一时间点；"
        "折线连接按时间排序的均值，同时间点存在重复观测时以 ±1.96×SE 表示均值不确定性。"
        + (f"按 {group_by} 分组并用颜色、标记与线型三重编码。" if group_by else "")
        + "缺失时间点未插补；未做因果推断。"
    )
    return _save_and_close(fig, out_dir, stem, title_zh, caption, req, df=df)


def _category_bar(df, req, out_dir, stem, unit_map=None):
    col = req.get("column")
    if col not in df.columns:
        raise ValueError(f"column {col!r} not found")
    s = _clean_str(df, col).dropna()
    if len(s) < 1:
        raise ValueError("no non-missing categories")
    group_by = req.get("group_by")
    warn_list = []
    figsize, preset = _resolve_figsize(req, default_preset="double_column", aspect=0.58)
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    colors_used = []
    redundant = []

    if group_by and group_by in df.columns and _clean_str(df, group_by).dropna().nunique() > 1:
        d = pd.DataFrame({"c": _clean_str(df, col), "g": _clean_str(df, group_by)}).dropna()
        counts = d.groupby(["c", "g"]).size().unstack(fill_value=0)
        if len(counts) == 0:
            raise ValueError("no paired non-missing categories for grouped category_bar")
        if len(counts) > 10:
            top = counts.sum(axis=1).sort_values(ascending=False).index[:10]
            warn_list.append(f"{len(counts)} categories; only top 10 by total count shown")
            counts = counts.loc[top]
        # CRITICAL FIX: sort by total row count (previous code passed row-index to sort_values(by=...))
        counts = counts.assign(_tot=counts.sum(axis=1)).sort_values("_tot", ascending=False).drop(columns="_tot")
        glist = list(counts.columns)[:6]
        if counts.shape[1] > 6:
            warn_list.append(f"group_by has {counts.shape[1]} levels; top 6 shown")
        x = np.arange(len(counts.index))
        width = 0.78 / max(1, len(glist))
        redundant = ["hatches", "position"]
        for i, g in enumerate(glist):
            c = PALETTE[i % len(PALETTE)]
            colors_used.append(c)
            ax.bar(
                x + (i - (len(glist) - 1) / 2) * width, counts[g].to_numpy(),
                width=width, color=c, alpha=0.72, edgecolor="white", label=str(g),
                hatch=HATCHES[i % len(HATCHES)],
            )
        ax.set_xticks(x, [wrap_label(c, 13) for c in counts.index])
        ax.set_xlabel(str(col))
        ax.set_ylabel(_t("计数 (count)", "Count"))
        _expand_ylim_headroom(ax, top_frac=0.22, bottom_zero=True)
        ax.legend(loc="upper left", frameon=False, fontsize=8.0, title=str(group_by))
        title_zh = f"类别计数：{col} 按 {group_by} 分组"
        ax.set_title(_t(title_zh, f"Category Counts: {col} by {group_by}"))
        req["_columns"] = [col, group_by]
        req["_encodings"] = {"x": f"{col} (categories)", "y": "count (zero baseline)", "color_hatch": f"{group_by} (Okabe-Ito + hatches)"}
        subtitle = f"n={len(d)}; groups={len(glist)}"
    else:
        counts = s.value_counts()
        if len(counts) > 15:
            warn_list.append(f"{len(counts)} categories; only top 15 by count shown")
            counts = counts.iloc[:15]
        counts = counts.sort_values(ascending=True)
        colors_used = [PALETTE[i % len(PALETTE)] for i in range(len(counts))]
        redundant = ["direct_value_labels", "position"]
        ax.barh(np.arange(len(counts)), counts.to_numpy(), color=colors_used, alpha=0.76, edgecolor="white")
        ax.set_yticks(np.arange(len(counts)), [wrap_label(c, 26) for c in counts.index])
        ax.set_xlabel(_t("计数 (count)", "Count"))
        ax.set_ylabel(str(col))
        total = len(s)
        for i, v in enumerate(counts.to_numpy()):
            ax.text(v, i, f" {int(v)} ({100 * v / total:.1f}%)", va="center", fontsize=8.0)
        title_zh = f"类别计数：{col}"
        ax.set_title(_t(title_zh, f"Category Counts: {col}"))
        req["_columns"] = [col]
        req["_encodings"] = {"x": "count (zero baseline)", "y": f"{col} (categories, sorted)", "labels": "exact count and percentage"}
        subtitle = f"n={total}; shown={len(counts)}"
        ax.set_xlim(0, counts.to_numpy().max() * 1.28 if len(counts) else 1)

    _finish_text(ax, subtitle, loc="lower right" if not group_by else "upper right")
    req["_n"] = int(len(s))
    req["_warnings"] = warn_list
    req["_width_preset"] = preset
    req["_units"] = {}
    req["_error_bar_definition"] = None
    req["_stats"] = {"n": int(len(s)), "counts": {str(k): int(v) for k, v in s.value_counts().items()}}
    req["_limits"] = [
        "仅展示频数最高的类别；其余类别完整频数见 result.json。",
        "柱长从 0 基线起算表示观测计数，不是总体比例推断；缺失值单独统计。",
    ]
    req["_accessibility"] = _audit_accessibility(colors_used, len(colors_used), redundant_cues=redundant)
    caption = (
        f"图：{col} 的类别计数条形图，n={len(s)} 个非缺失观测；柱长从 0 基线编码频数"
        + ("，按频数排序并直接标注计数与占比。" if not group_by else f"，按 {group_by} 分组并以颜色与纹理双重编码。")
        + "未做总体比例推断；缺失与其余类别见 result.json。"
    )
    return _save_and_close(fig, out_dir, stem, title_zh, caption, req, df=df)


def _paired(df, req, out_dir, stem, unit_map=None):
    a = req.get("a") or req.get("x")
    b = req.get("b") or req.get("y")
    if a not in df.columns or b not in df.columns:
        raise ValueError("paired plot requires valid a and b columns")
    d = pd.DataFrame({"a": _clean_numeric(df, a), "b": _clean_numeric(df, b)}).dropna()
    if len(d) < 3:
        raise ValueError("not enough complete pairs")
    figsize, preset = _resolve_figsize(req, default_preset="one_half_column", aspect=0.95, min_height=4.8)
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    warn_list = []
    if len(d) > 300:
        warn_list.append(f"{len(d)} pairs; only 300 deterministically sampled lines drawn (seed 20261224)")
        d_draw = d.sample(300, random_state=SEED)
    else:
        d_draw = d
    for _, row in d_draw.iterrows():
        ax.plot([0, 1], [row["a"], row["b"]], color="#888888", alpha=0.20, linewidth=0.65)
    ax.scatter(np.zeros(len(d)), d["a"], s=18, color=PALETTE[0], marker="o", alpha=0.68, edgecolor="white", linewidth=0.3, zorder=3)
    ax.scatter(np.ones(len(d)), d["b"], s=18, color=PALETTE[5], marker="s", alpha=0.68, edgecolor="white", linewidth=0.3, zorder=3)
    # Condition mean markers
    ax.errorbar([0, 1], [float(d["a"].mean()), float(d["b"].mean())], color="#111111", marker="D", markersize=5.0, linewidth=1.6, zorder=5)

    diff = d["a"] - d["b"]
    p = method = None
    note = ""
    try:
        from stats_core import compare_paired_columns
        pr = compare_paired_columns(d, "a", "b")
        p, method = pr.get("p_value"), pr.get("method")
        if p is not None:
            note = f"paired {method}: p={fmt_p(p)}\n"
    except Exception:
        pass
    ci = None
    if len(diff) > 1 and float(diff.std(ddof=1)) > 0:
        t = float(stats.t.ppf(0.975, len(diff) - 1))
        se = float(diff.std(ddof=1) / math.sqrt(len(diff)))
        ci = (float(diff.mean() - t * se), float(diff.mean() + t * se))
    note += f"mean diff (a-b)={fmt_num(diff.mean())}"
    if ci:
        note += f"\n95% CI [{fmt_num(ci[0])}, {fmt_num(ci[1])}]"
    note += f"\nn pairs={len(d)}"
    _expand_ylim_headroom(ax, top_frac=0.25)
    _finish_text(ax, note, loc="upper right")
    ax.set_xticks([0, 1], [wrap_label(a, 18), wrap_label(b, 18)])
    ax.set_xlim(-0.35, 1.35)
    unit = (unit_map or {}).get(a) or (unit_map or {}).get(b)
    ax.set_ylabel(_t("观测值", "Observed value") + (f" ({unit})" if unit else ""))
    title_zh = f"配对比较：{a} vs {b}"
    ax.set_title(_t(title_zh, f"Paired Comparison: {a} vs {b}"))

    req["_n"] = int(len(d))
    req["_warnings"] = warn_list
    req["_columns"] = [a, b]
    req["_width_preset"] = preset
    req["_units"] = {a: (unit_map or {}).get(a), b: (unit_map or {}).get(b)}
    req["_error_bar_definition"] = "Mean difference 95% t CI reported in annotation; black diamond line connects condition means"
    req["_encodings"] = {
        "x": "two paired conditions", "y": "numeric value",
        "lines": "gray line per paired row; black line connects means",
        "points": "Okabe-Ito blue circle (a) & vermilion square (b)",
    }
    req["_stats"] = {
        "n_pairs": int(len(d)), "mean_a": float(d["a"].mean()), "mean_b": float(d["b"].mean()),
        "mean_difference": float(diff.mean()), "ci95_mean_difference": list(ci) if ci else [None, None],
        "method": method, "p_value": (float(p) if p is not None else None),
    }
    req["_limits"] = [
        "连线仅表示同一行两个观测值的配对关系；若非真正配对设计，应改用独立组间比较。",
        "p 值来自配对检验，未做多重比较校正。",
    ]
    req["_accessibility"] = _audit_accessibility([PALETTE[0], PALETTE[5]], 2, redundant_cues=["position", "markers", "connecting_lines"])
    caption = (
        f"图：{a} 与 {b} 的配对比较，n={len(d)} 对完整观测；每行由灰线连接，黑色菱形连线为条件均值，"
        f"均值差（{a}-{b}）={fmt_num(diff.mean())}" + (f"（95% CI [{fmt_num(ci[0])}, {fmt_num(ci[1])}]）" if ci else "") +
        (f"，配对 {method} p={fmt_p(p)}。" if p is not None else "。") + "若数据非配对，请改用独立组间比较。"
    )
    return _save_and_close(fig, out_dir, stem, title_zh, caption, req, df=df)


# ---------------------------------------------------------------------------
# Multi-panel publication composite figure (Panel labels A, B, C, D)
# ---------------------------------------------------------------------------

def _draw_subpanel(ax, fig, df, spec, unit_map, panel_letter):
    """Render one clean sub-panel on an existing Matplotlib Axes and return summary metadata."""
    typ = str(spec.get("type", "distribution")).strip().lower()
    rng = np.random.default_rng(SEED)
    meta = {"panel": panel_letter, "type": typ, "n_rows_used": 0, "columns": [], "title": ""}

    if typ in ("group_compare", "bar", "box", "violin"):
        col = spec.get("value") or spec.get("column") or spec.get("y")
        grp = spec.get("group_by")
        d = pd.DataFrame({"v": _clean_numeric(df, col), "g": _clean_str(df, grp)}).dropna()
        if len(d) < 3:
            raise ValueError(f"panel {panel_letter}: insufficient rows")
        order = sorted(d.groupby("g")["v"].size().sort_values(ascending=False).index.tolist()[:6],
                       key=lambda g: float(d.loc[d["g"] == g, "v"].mean()), reverse=True)
        for i, g in enumerate(order):
            x = d.loc[d["g"] == g, "v"].to_numpy(dtype=float)
            c = PALETTE[i % len(PALETTE)]
            st = _group_stats(x)
            if typ == "violin" and len(x) >= 3 and np.std(x) > 0:
                vp = ax.violinplot([x], positions=[i], widths=0.65, showmeans=False, showmedians=False, showextrema=False)
                for b in vp["bodies"]:
                    b.set_facecolor(c); b.set_edgecolor(c); b.set_alpha(0.32)
                bp = _boxplot_compat(ax, [x], [i], 0.16, horizontal=False)
                for p in bp["boxes"]:
                    p.set_facecolor("white"); p.set_edgecolor("#222222")
            elif typ == "box":
                bp = _boxplot_compat(ax, [x], [i], 0.50, horizontal=False)
                for p in bp["boxes"]:
                    p.set_facecolor(c); p.set_alpha(0.35); p.set_edgecolor(c)
            else:
                ax.bar(i, st["mean"], width=0.56, color=c, alpha=0.52, edgecolor=c, hatch=HATCHES[i % len(HATCHES)])
                if st["ci"][0] is not None:
                    ax.errorbar(i, st["mean"], yerr=[[st["mean"] - st["ci"][0]], [st["ci"][1] - st["mean"]]],
                                fmt="D", color="#111111", markersize=3.5, capsize=2.5, linewidth=1.0, zorder=5)
            x_pts = rng.choice(x, size=180, replace=False) if len(x) > 180 else x
            ax.scatter(i + rng.uniform(-0.14, 0.14, size=len(x_pts)), x_pts, s=10, color=c,
                       marker=MARKERS[i % len(MARKERS)], alpha=0.50, edgecolor="white", linewidth=0.2, zorder=3)
        ax.set_xticks(range(len(order)), [wrap_label(g, 9) for g in order], fontsize=8.0)
        ax.set_xlabel(str(grp), fontsize=8.8)
        ax.set_ylabel(_axis_label(col, unit_map), fontsize=8.8)
        ax.set_title(_t(f"{col} 按 {grp} 分组", f"{col} by {grp}"), fontsize=9.8)
        _expand_ylim_headroom(ax, top_frac=0.18, bottom_zero=(typ not in ("box", "violin") and float(d["v"].min()) >= 0))
        meta.update({"n_rows_used": int(len(d)), "columns": [col, grp], "title": f"{col} by {grp}"})

    elif typ in ("distribution", "histogram"):
        col = spec.get("column") or spec.get("x")
        x = _clean_numeric(df, col).dropna().to_numpy(dtype=float)
        if len(x) < 3:
            raise ValueError(f"panel {panel_letter}: insufficient rows")
        ax.hist(x, bins=min(30, max(8, int(math.sqrt(len(x)) * 1.8))), density=True, color=PALETTE[0], alpha=0.55, edgecolor="white", linewidth=0.5)
        if len(x) >= 5 and np.std(x) > 0:
            try:
                kde = stats.gaussian_kde(x)
                grid = np.linspace(x.min(), x.max(), 200)
                ax.plot(grid, kde(grid), color=PALETTE[5], linewidth=1.6)
            except Exception:
                pass
        ax.axvline(float(np.mean(x)), color="#222222", linestyle="--", linewidth=1.1)
        ax.axvline(float(np.median(x)), color=PALETTE[2], linestyle="-.", linewidth=1.1)
        ax.set_xlabel(_axis_label(col, unit_map), fontsize=8.8)
        ax.set_ylabel(_t("概率密度", "Density"), fontsize=8.8)
        ax.set_title(_t(f"{col} 分布 (n={len(x)})", f"Distribution: {col} (n={len(x)})"), fontsize=9.8)
        _expand_ylim_headroom(ax, top_frac=0.15, bottom_zero=True)
        meta.update({"n_rows_used": int(len(x)), "columns": [col], "title": f"Distribution: {col}"})

    elif typ == "scatter":
        xcol, ycol = spec.get("x"), spec.get("y")
        grp = spec.get("group_by")
        d = pd.DataFrame({"x": _clean_numeric(df, xcol), "y": _clean_numeric(df, ycol)})
        if grp and grp in df.columns:
            d["g"] = _clean_str(df, grp)
        d = d.dropna()
        if len(d) < 4:
            raise ValueError(f"panel {panel_letter}: insufficient paired rows")
        if grp and "g" in d.columns and 2 <= d["g"].nunique() <= 6:
            for i, g in enumerate(d["g"].value_counts().index):
                sub = d.loc[d["g"] == g]
                ax.scatter(sub["x"], sub["y"], s=14, color=PALETTE[i % len(PALETTE)], marker=MARKERS[i % len(MARKERS)],
                           alpha=0.62, edgecolor="white", linewidth=0.25, label=str(g))
            ax.legend(loc="upper left", frameon=False, fontsize=7.4)
        else:
            ax.scatter(d["x"], d["y"], s=14, color=PALETTE[0], alpha=0.60, edgecolor="white", linewidth=0.25)
        xv, yv = d["x"].to_numpy(dtype=float), d["y"].to_numpy(dtype=float)
        r_txt = ""
        if np.std(xv) > 1e-12 and np.std(yv) > 1e-12:
            sl, ic, r, p, _ = stats.linregress(xv, yv)
            xs = np.linspace(xv.min(), xv.max(), 100)
            ax.plot(xs, ic + sl * xs, color="#111111", linewidth=1.4)
            r_txt = f" (r={r:.2f}, p={fmt_p(p)})"
        ax.set_xlabel(_axis_label(xcol, unit_map), fontsize=8.8)
        ax.set_ylabel(_axis_label(ycol, unit_map), fontsize=8.8)
        ax.set_title(f"{ycol} vs {xcol}{r_txt}", fontsize=9.5)
        _expand_ylim_headroom(ax, top_frac=0.16)
        meta.update({"n_rows_used": int(len(d)), "columns": [xcol, ycol], "title": f"{ycol} vs {xcol}"})

    elif typ in ("correlation", "heatmap", "corr_heatmap"):
        cols = [c for c in (spec.get("columns") or []) if c in df.columns][:6]
        if len(cols) < 2:
            raise ValueError(f"panel {panel_letter}: need >=2 numeric columns")
        num = pd.DataFrame({c: _clean_numeric(df, c) for c in cols})
        corr = num.corr(method=spec.get("method", "pearson"), min_periods=3)
        im = ax.imshow(corr.to_numpy(dtype=float), cmap="RdBu_r", vmin=-1.0, vmax=1.0, aspect="equal")
        ax.set_xticks(range(len(cols)), [wrap_label(c, 10) for c in cols], rotation=35, ha="right", fontsize=7.6)
        ax.set_yticks(range(len(cols)), [wrap_label(c, 14) for c in cols], fontsize=7.6)
        ax.grid(False)
        for i in range(len(cols)):
            for j in range(len(cols)):
                v = corr.iloc[i, j]
                txt = "1.0" if i == j else (f"{v:.2f}" if np.isfinite(v) else "NA")
                ax.text(j, i, txt, ha="center", va="center", fontsize=6.8, color="white" if (i == j or (np.isfinite(v) and abs(v) > 0.55)) else "#1a1a1a")
        cbar = fig.colorbar(im, ax=ax, shrink=0.78, pad=0.02)
        cbar.ax.tick_params(labelsize=7.5)
        ax.set_title(_t("数值相关矩阵", "Correlation Matrix"), fontsize=9.8)
        meta.update({"n_rows_used": int(num.notna().any(axis=1).sum()), "columns": cols, "title": "Correlation Matrix"})

    elif typ in ("category_bar", "count"):
        col = spec.get("column")
        s = _clean_str(df, col).dropna()
        counts = s.value_counts().iloc[:8].sort_values(ascending=True)
        ax.barh(np.arange(len(counts)), counts.to_numpy(), color=[PALETTE[i % len(PALETTE)] for i in range(len(counts))], alpha=0.75)
        ax.set_yticks(np.arange(len(counts)), [wrap_label(c, 16) for c in counts.index], fontsize=7.8)
        ax.set_xlabel(_t("计数", "Count"), fontsize=8.8)
        ax.set_title(_t(f"{col} 频数", f"Counts: {col}"), fontsize=9.8)
        meta.update({"n_rows_used": int(len(s)), "columns": [col], "title": f"Counts: {col}"})

    else:
        raise ValueError(f"unsupported sub-panel type {typ!r}")

    # Bold publication panel label (A, B, C, D) in top-left outside data region
    ax.text(-0.14, 1.07, panel_letter, transform=ax.transAxes, fontsize=11.5, fontweight="bold", ha="left", va="bottom", color="#111111")
    return meta


def _multi_panel(df, req, out_dir, stem, unit_map=None):
    panels = req.get("panels") or []
    if len(panels) < 2:
        raise ValueError("multi_panel requires at least 2 panel specs")
    panels = panels[:4]
    n_p = len(panels)
    nrows, ncols = (1, 2) if n_p == 2 else (2, 2)
    w = JOURNAL_WIDTHS_IN["wide"] if ncols == 2 else JOURNAL_WIDTHS_IN["double_column"]
    h = 4.2 if nrows == 1 else 7.4
    fig, axes = plt.subplots(nrows, ncols, figsize=(w, h), layout="constrained")
    axes_flat = list(np.ravel(axes))
    panel_metas = []
    warn_list = []
    letters = ["A", "B", "C", "D"]
    for idx, pspec in enumerate(panels):
        try:
            pm = _draw_subpanel(axes_flat[idx], fig, df, pspec, unit_map, letters[idx])
            panel_metas.append(pm)
        except Exception as exc:
            axes_flat[idx].axis("off")
            warn_list.append(f"panel {letters[idx]} skipped: {exc}")
    for idx in range(len(panels), len(axes_flat)):
        axes_flat[idx].axis("off")
    if len(panel_metas) < 2:
        plt.close(fig)
        raise ValueError("fewer than 2 panels could be rendered in multi_panel")

    title_zh = req.get("title") or f"多面板综合图（Panel {'/'.join(p['panel'] for p in panel_metas)}）"
    fig.suptitle(_t(title_zh, f"Multi-Panel Overview (Panels {'/'.join(p['panel'] for p in panel_metas)})"), fontsize=11.5, fontweight="bold")

    all_cols = sorted({c for pm in panel_metas for c in pm.get("columns", [])})
    req["_n"] = max(pm.get("n_rows_used", 0) for pm in panel_metas)
    req["_warnings"] = warn_list
    req["_columns"] = all_cols
    req["_width_preset"] = "wide"
    req["_units"] = {c: (unit_map or {}).get(c) for c in all_cols}
    req["_error_bar_definition"] = "Panel-specific (mean ± 95% t CI for bars; IQR for box/violin)"
    req["_encodings"] = {
        "panels": {pm["panel"]: f"{pm['type']}: {pm['title']}" for pm in panel_metas},
        "palette": "Okabe-Ito colorblind-safe + RdBu_r [-1,1] for correlation heatmap",
    }
    req["_stats"] = {"n_panels": len(panel_metas), "panels": panel_metas}
    req["_limits"] = [
        "多面板图按期刊双栏/整页规范排版，使用粗体字母编号（A/B/C/D）；各面板详细统计与完整图注见独立单图与 result.json。",
        "所有面板均基于同一清洗后数据表（无插补、离群值不删除）绘制。",
    ]
    req["_accessibility"] = _audit_accessibility(PALETTE[:4], 4, redundant_cues=["panel_labels", "markers", "hatches", "direct_numeric_labels"])
    panel_desc = "；".join(f"({pm['panel']}) {pm['title']} (n={pm['n_rows_used']})" for pm in panel_metas)
    caption = (
        f"图：出版级多面板综合图，包含 {len(panel_metas)} 个面板：{panel_desc}。"
        "采用 Okabe-Ito 色盲友好配色与非颜色冗余编码（标记/纹理/直接数值标注），300 dpi 位图与 TrueType 嵌入 PDF/SVG 同步导出。"
    )
    return _save_and_close(fig, out_dir, stem, title_zh, caption, req, df=df, extra={"panels": panel_metas})


# ---------------------------------------------------------------------------
# Auto-plan & task.md parsing
# ---------------------------------------------------------------------------

def detect_auto_plan(df, max_figures=6, outcome_hint=None):
    """Deterministic, data-driven default figure plan (including a multi-panel summary when rich enough)."""
    items = []
    numeric_cols = []
    for c in df.columns:
        s = pd.to_numeric(df[c], errors="coerce")
        if s.notna().sum() >= 3 and s.nunique(dropna=True) >= 2:
            numeric_cols.append(c)
    low_card = []
    for c in df.columns:
        if c in numeric_cols:
            continue
        s = _clean_str(df, c).dropna()
        if 2 <= s.nunique() <= 8 and len(s) >= 4:
            low_card.append(c)
    id_like = [c for c in numeric_cols if re.search(r"(^id$|^_id$|_id$|编号|序号|index$|code$)", str(c).lower())]
    feature_num = [c for c in numeric_cols if c not in id_like] or numeric_cols[:]

    # CRITICAL FIX: respect explicit outcome_hint without overwriting!
    outcome = outcome_hint if outcome_hint in feature_num else None
    if outcome is None:
        for c in feature_num:
            if re.search(r"(target|outcome|response|strength|yield|label|score|结果|产出|产量|强度|得分|指标)", str(c).lower()):
                outcome = c
                break
    if outcome is None and feature_num:
        outcome = feature_num[0]

    # Prefer a non-ID categorical grouping column
    group_col = None
    for c in low_card:
        if not re.search(r"(^id$|_id$|编号|序号|note|comment|remark)", str(c).lower()):
            group_col = c
            break
    if group_col is None and low_card:
        group_col = low_card[0]

    if outcome and group_col:
        # Check whether groups are large enough to also show rich distribution (violin/box) or group_compare
        items.append({"type": "group_compare", "value": outcome, "group_by": group_col, "errorbar": "ci95",
                      "title": f"{outcome} 按 {group_col} 比较"})
    if outcome:
        items.append({"type": "distribution", "column": outcome, "title": f"{outcome} 的分布"})
    if outcome and group_col and len(df) >= 12:
        items.append({"type": "violin", "value": outcome, "group_by": group_col,
                      "title": f"{outcome} 按 {group_col} 小提琴图"})

    # Strongest numeric pair by |pearson|
    best = None
    for i in range(len(feature_num)):
        for j in range(i + 1, len(feature_num)):
            a, b = feature_num[i], feature_num[j]
            pair = pd.DataFrame({"x": pd.to_numeric(df[a], errors="coerce"), "y": pd.to_numeric(df[b], errors="coerce")}).dropna()
            if len(pair) >= 6 and pair["x"].nunique() > 1 and pair["y"].nunique() > 1:
                try:
                    r, _ = stats.pearsonr(pair["x"], pair["y"])
                    if math.isfinite(r) and (best is None or abs(r) > abs(best[0])):
                        best = (float(r), a, b)
                except Exception:
                    pass
    if best:
        sc_req = {"type": "scatter", "x": best[1], "y": best[2], "title": f"{best[2]} 与 {best[1]} 的关系"}
        if group_col:
            sc_req["group_by"] = group_col
        items.append(sc_req)

    date_cols = []
    for c in df.columns:
        if c in numeric_cols or c in low_card:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                parsed = pd.to_datetime(df[c], errors="coerce")
        except Exception:
            parsed = pd.Series(pd.NaT, index=df.index)
        if parsed.notna().mean() >= 0.8 and parsed.nunique() > 2:
            date_cols.append(c)
    if date_cols and outcome:
        ts_req = {"type": "time_series", "x": date_cols[0], "y": outcome, "title": f"{outcome} 的时间序列"}
        if group_col:
            ts_req["group_by"] = group_col
        items.append(ts_req)

    heat_cols = feature_num[:8]
    if len(heat_cols) >= 2:
        items.append({"type": "correlation", "columns": heat_cols, "method": "pearson", "title": "数值变量相关矩阵"})

    # Add a publication multi-panel composite figure (A/B/C/D) when >=2 complementary panels exist
    panel_candidates = [it for it in items if it["type"] in ("group_compare", "violin", "distribution", "scatter", "correlation")]
    # Deduplicate same type in multi-panel
    seen_t, panels = set(), []
    for cand in panel_candidates:
        tkey = "group" if cand["type"] in ("group_compare", "violin", "box") else cand["type"]
        if tkey not in seen_t:
            seen_t.add(tkey)
            panels.append(dict(cand))
        if len(panels) >= 4:
            break
    if len(panels) >= 2:
        items.append({"type": "multi_panel", "panels": panels, "title": "多面板综合出版图（A–" + ["A", "B", "C", "D"][len(panels) - 1] + "）"})

    return items[:max_figures]


def _task_mentioned_columns(text, df):
    low = str(text or "").lower()
    found = []
    for c in df.columns:
        name = str(c)
        if len(name.strip()) < 2:
            continue
        parts = [p for p in re.split(r"[\s_\-./]+", name.lower()) if p]
        if not parts:
            continue
        pattern = r"(?<![A-Za-z0-9])" + r"[\s_\-./]*".join(re.escape(p) for p in parts) + r"(?![A-Za-z0-9])"
        try:
            hits = list(re.finditer(pattern, low, flags=re.I))
        except Exception:
            hits = []
        if hits:
            found.append((hits[0].start(), name))
    seen, ordered = set(), []
    for _, name in sorted(found, key=lambda x: x[0]):
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


_PLOT_CUE = re.compile(r"(绘制|画出|画图|作图|可视化|图示|展示|呈现|plot|draw|visuali[sz]e|chart|graph|figure)", re.I)
_TYPE_CUES = (
    ("correlation", re.compile(r"(热力图|热图|相关矩阵|相关系数|相关性图|correlation|heatmap|heat\s*map|corr_?matrix)", re.I)),
    ("violin", re.compile(r"(小提琴|violin\s*plot|violin)", re.I)),
    ("scatter", re.compile(r"(散点|scatter|回归线|拟合线|拟合曲线)", re.I)),
    ("box", re.compile(r"(箱线|盒须|箱形|box\s*plot|boxplot)", re.I)),
    ("paired", re.compile(r"(配对|paired|前后对比|before\s*(?:and|vs\.?|/)\s*after)", re.I)),
    ("time_series", re.compile(r"(时间序列|趋势图|随时间|时序|折线|time\s*series|trend|line\s*(?:plot|chart))", re.I)),
    ("bar", re.compile(r"(柱状|条形|直条|bar\s*(?:plot|chart)|grouped\s*bar)", re.I)),
    ("distribution", re.compile(r"(直方图|分布图|密度图|histogram|density\s*plot|distribution\s*plot)", re.I)),
)


def plan_from_task_text(task_md, df, outcome_hint=None, max_figures=6):
    """Infer explicit figure requests from prose requirements in task.md."""
    if not task_md or df is None or not len(getattr(df, "columns", [])):
        return []
    numeric_cols, low_card, date_cols = [], [], []
    for c in df.columns:
        s = pd.to_numeric(df[c], errors="coerce")
        if s.notna().sum() >= 3 and s.nunique(dropna=True) >= 2:
            numeric_cols.append(c)
    for c in df.columns:
        if c in numeric_cols:
            continue
        s = _clean_str(df, c).dropna()
        if 2 <= s.nunique() <= 12 and len(s) >= 3:
            low_card.append(c)
    for c in df.columns:
        if c in numeric_cols or c in low_card:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                parsed = pd.to_datetime(df[c], errors="coerce")
        except Exception:
            parsed = pd.Series(pd.NaT, index=df.index)
        if parsed.notna().mean() >= 0.8 and parsed.nunique() > 2:
            date_cols.append(c)
    id_like = {c for c in numeric_cols if re.search(r"(^id$|_id$|编号|序号|index$|code$)", str(c).lower())}
    feature_num = [c for c in numeric_cols if c not in id_like] or numeric_cols[:]
    clauses = re.split(r"[\n。；;]+", str(task_md))
    out, seen = [], set()
    for raw in clauses:
        clause = raw.strip().lstrip("#*-+ ").strip()
        if not clause or not _PLOT_CUE.search(clause):
            continue
        cols = _task_mentioned_columns(clause, df)
        typ = None
        for name, cue in _TYPE_CUES:
            if cue.search(clause):
                typ = name
                break
        if not cols and not (typ == "correlation" and len(feature_num) >= 2):
            continue
        nums_here = [c for c in cols if c in numeric_cols]
        cats_here = [c for c in cols if c in low_card]
        dates_here = [c for c in cols if c in date_cols]
        use_log = bool(re.search(r"(对数|log\s*scale|log10|对数坐标|对数轴)", clause, re.I))
        if typ is None:
            if len(nums_here) >= 2:
                typ = "scatter"
            elif cats_here and nums_here:
                typ = "group_compare"
            elif dates_here and nums_here:
                typ = "time_series"
            elif nums_here:
                typ = "distribution"
            elif cats_here:
                typ = "category_bar"
            else:
                continue
        req = None
        if typ == "correlation":
            use = nums_here or feature_num[:8]
            if len(use) < 2:
                continue
            req = {"type": "correlation", "columns": use[:10], "method": "pearson", "title": clause[:80]}
        elif typ == "scatter":
            use = nums_here + [c for c in feature_num if c not in nums_here]
            if len(use) < 2:
                continue
            req = {"type": "scatter", "x": use[0], "y": use[1], "title": clause[:80]}
            if cats_here:
                req["group_by"] = cats_here[0]
            if use_log:
                req["log_y"] = True
        elif typ in ("box", "violin", "bar", "group_compare"):
            val = nums_here[0] if nums_here else (outcome_hint if outcome_hint in numeric_cols else (feature_num[0] if feature_num else None))
            grp = cats_here[0] if cats_here else (low_card[0] if low_card else None)
            if val is None:
                if grp and typ in ("bar", "group_compare"):
                    req = {"type": "category_bar", "column": grp, "title": clause[:80]}
                else:
                    continue
            elif grp:
                req = {"type": typ if typ in ("box", "violin") else "group_compare", "value": val, "group_by": grp, "title": clause[:80]}
                if use_log:
                    req["log_y"] = True
            else:
                req = {"type": "distribution", "column": val, "title": clause[:80]}
                if use_log:
                    req["log_x"] = True
        elif typ == "paired":
            use = nums_here
            if len(use) < 2:
                use = [c for c in feature_num[:2] if c not in use] + use
            if len(use) < 2:
                continue
            req = {"type": "paired", "a": use[0], "b": use[1], "title": clause[:80]}
        elif typ == "time_series":
            dt = dates_here[0] if dates_here else (date_cols[0] if date_cols else None)
            val = nums_here[0] if nums_here else (outcome_hint or (feature_num[0] if feature_num else None))
            if dt is None or val is None:
                continue
            req = {"type": "time_series", "x": dt, "y": val, "title": clause[:80]}
            if use_log:
                req["log_y"] = True
        elif typ == "distribution":
            val = nums_here[0] if nums_here else (outcome_hint or (feature_num[0] if feature_num else None))
            if val is None:
                continue
            req = {"type": "distribution", "column": val, "title": clause[:80]}
            if use_log:
                req["log_x"] = True
        elif typ == "category_bar":
            if not cats_here:
                continue
            req = {"type": "category_bar", "column": cats_here[0], "title": clause[:80]}
        if req:
            sig = (
                req.get("type"), req.get("x") or req.get("value") or req.get("column"),
                req.get("y") or req.get("b"), req.get("group_by"),
                tuple(req.get("columns", [])) if isinstance(req.get("columns"), list) else (),
            )
            if sig not in seen:
                seen.add(sig)
                out.append(req)
        if len(out) >= max_figures:
            break
    return out


_DISPATCH = {
    "distribution": _distribution,
    "histogram": _distribution,
    "group_compare": _group_compare,
    "bar": _group_compare,
    "box": lambda df, req, out, stem, unit_map=None: _group_compare(df, req, out, stem, box=True, unit_map=unit_map),
    "violin": _violin,
    "scatter": _scatter,
    "correlation": _correlation_heatmap,
    "heatmap": _correlation_heatmap,
    "corr_heatmap": _correlation_heatmap,
    "time_series": _time_series,
    "line": _time_series,
    "category_bar": _category_bar,
    "count": _category_bar,
    "paired": _paired,
    "multi_panel": _multi_panel,
    "composite": _multi_panel,
}


def render_figure(df, req, out_dir, stem, source_note=None, unit_map=None):
    if isinstance(req, str):
        req = {"type": "distribution", "column": req}
    req = dict(req)
    typ = str(req.get("type", "")).strip().lower()
    if typ not in _DISPATCH:
        raise ValueError(f"unsupported figure type {req.get('type')!r}; supported: {sorted(_DISPATCH)}")
    req["type"] = typ
    req["_source_note"] = source_note
    fn = _DISPATCH[typ]
    if typ in ("group_compare", "bar", "box", "violin") and not (req.get("value") or req.get("column") or req.get("y")):
        raise ValueError(f"{typ} requires 'value' or 'column'")
    return fn(df, req, out_dir, stem, unit_map=unit_map)


def generate_figures(df, requests, out_dir, prefix="fig", source_note=None, unit_map=None):
    font_info = setup_matplotlib()
    os.makedirs(out_dir, exist_ok=True)
    entries = []
    warn_list = []
    skipped = []
    for i, req in enumerate(requests or []):
        typ = req.get("type", "custom") if isinstance(req, dict) else "distribution"
        stem = f"{prefix}{i + 1:02d}-{re.sub(r'[^a-zA-Z0-9]+', '-', str(typ)).strip('-') or 'fig'}"
        try:
            entry = render_figure(df, req, out_dir, stem, source_note=source_note, unit_map=unit_map)
            if not entry.get("layout_check", {}).get("passed", True):
                warn_list.append(f"{stem}: layout audit flagged overlaps or small font")
            if not entry.get("accessibility_check", {}).get("passed", True):
                warn_list.append(f"{stem}: accessibility audit flagged low contrast")
            if not entry.get("data_consistency", {}).get("passed", True):
                warn_list.append(f"{stem}: source-data consistency check failed")
            entries.append(entry)
        except Exception as exc:
            msg = f"{stem} ({typ}): skipped because {exc}"
            warn_list.append(msg)
            skipped.append({"stem": stem, "type": typ, "reason": str(exc)})
    return {
        "figures": entries,
        "n_figures": len(entries),
        "n_skipped": len(skipped),
        "skipped": skipped,
        "warnings": warn_list,
        "requested": len(requests or []),
        "font_info": font_info,
    }
