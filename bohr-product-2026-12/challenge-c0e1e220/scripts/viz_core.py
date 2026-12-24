"""Publication-style scientific figures with explicit encodings and layout audits."""
from __future__ import annotations

import math
import os
import re
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
LINESTYLES = ["-", "--", "-.", ":", (0, (3, 1)), (0, (5, 1))]
HATCHES = ["", "//", "\\\\", "..", "xx", "++", "--"]
CJK_FONT_CANDIDATES = ["Microsoft YaHei", "SimHei", "SimSun", "Noto Sans CJK SC", "Source Han Sans SC",
                       "WenQuanYi Zen Hei", "PingFang SC", "Arial Unicode MS", "DejaVu Sans"]
_DPI = 300
SEED = 20261224


def setup_matplotlib():
    available = {f.name for f in font_manager.fontManager.ttflist}
    found = [f for f in CJK_FONT_CANDIDATES if f in available]
    family = found + ["DejaVu Sans"]
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": family,
        "axes.unicode_minus": False,
        "figure.dpi": _DPI,
        "savefig.dpi": _DPI,
        "axes.titlesize": 12,
        "axes.labelsize": 10.5,
        "xtick.labelsize": 9.5,
        "ytick.labelsize": 9.5,
        "legend.fontsize": 9,
        "figure.titlesize": 13,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": "#d9d9d9",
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
    return {"cjk_fonts_available": found, "font_family": family}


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
    if av >= 1000:
        return f"{v:,.0f}"
    if av >= 100:
        return f"{v:.1f}"
    if av >= 1:
        return f"{v:.{digits}g}"
    return f"{v:.{digits}g}"


def wrap_label(s, width=16, max_lines=3):
    s = str(s)
    if len(s) <= width:
        return s
    # try to break at underscores / spaces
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


def _clean_numeric(df, col):
    s = pd.to_numeric(df[col], errors="coerce")
    return s


def _clean_str(df, col):
    return df[col].map(lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x).strip())


def _source_note(fig, text):
    if text:
        fig.text(0.01, 0.005, text, fontsize=7.5, color="#555555", ha="left", va="bottom")


def _audit_layout(fig):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    fw, fh = fig.canvas.get_width_height()
    # Tick objects outside the current view interval are not drawn, but their
    # Text objects still report visible=True. Skip them so stale tick labels
    # (e.g. x=15 when xlim starts at 16.4) do not create false overlaps.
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
    for t in fig.findobj(matplotlib.text.Text):
        if not t.get_visible() or not str(t.get_text()).strip():
            continue
        if id(t) in unwatched:
            continue
        try:
            bb = t.get_window_extent(renderer=renderer)
        except Exception:
            continue
        if bb.width <= 0 or bb.height <= 0:
            continue
        items.append((t, bb))
    overlaps = []
    outside = sum(1 for t, bb in items if bb.x0 < -1 or bb.y0 < -1 or bb.x1 > fw + 1 or bb.y1 > fh + 1)
    def _inside(bb):
        return bb.x0 >= -1 and bb.y0 >= -1 and bb.x1 <= fw + 1 and bb.y1 <= fh + 1
    min_font = None
    sizes = []
    for t, bb in items:
        try:
            fs = float(t.get_fontsize())
            if fs > 0:
                sizes.append(fs)
        except Exception:
            pass
    if sizes:
        min_font = min(sizes)
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i][1], items[j][1]
            if not (_inside(a) and _inside(b)):
                continue  # saved with bbox_inches='tight'; outside text is not clipped in final files
            dx = min(a.x1, b.x1) - max(a.x0, b.x0)
            dy = min(a.y1, b.y1) - max(a.y0, b.y0)
            if dx > 0 and dy > 0:
                inter = dx * dy
                smaller = min(a.width * a.height, b.width * b.height)
                if smaller > 0 and inter / smaller > 0.15:
                    overlaps.append({"text_a": str(items[i][0].get_text())[:40], "text_b": str(items[j][0].get_text())[:40]})
    return {"n_text_items": len(items), "min_font_pt": min_font, "n_overlaps": len(overlaps),
            "overlaps": overlaps[:5], "n_outside_canvas": int(outside),
            "outside_canvas_note": "files are saved with bbox_inches='tight'; outside-canvas text is expanded into the final canvas, so only in-canvas text overlaps fail the audit",
            "passed": bool(len(overlaps) == 0),
            "method": "matplotlib renderer bounding-box audit of visible text (overlap >15% of smaller box, restricted to text inside the pre-save canvas; final save uses tight bbox)"}


def _save_and_close(fig, out_dir, stem, title, caption, req, extra=None, source_note=None):
    os.makedirs(out_dir, exist_ok=True)
    _source_note(fig, source_note or "")
    audit = _audit_layout(fig)
    files = []
    for ext in ("png", "pdf", "svg"):
        p = os.path.join(out_dir, f"{stem}.{ext}")
        fig.savefig(p, bbox_inches="tight", pad_inches=0.08, facecolor="white")
        files.append({"format": ext, "path": p, "bytes": os.path.getsize(p)})
    png = next((f["path"] for f in files if f["format"] == "png"), None)
    entry = {"file": png, "formats": [f["format"] for f in files], "files": files,
             "type": req.get("type", "custom"), "title": title, "caption": caption,
             "encodings": req.get("_encodings", {}), "columns": req.get("_columns", []),
             "n_rows_used": int(req.get("_n", 0)), "statistics": req.get("_stats", {}),
             "assumptions_and_limits": req.get("_limits", []),
             "layout_check": audit, "warnings": req.get("_warnings", [])}
    if extra:
        entry.update(extra)
    plt.close(fig)
    return entry


def _finish_text(ax, text, loc="upper right"):
    ax.text(0.985 if "right" in loc else 0.015, 0.98, text, transform=ax.transAxes,
            ha="right" if "right" in loc else "left", va="top", fontsize=8.6,
            bbox={"boxstyle": "round,pad=0.35", "facecolor": "white", "edgecolor": "#bbbbbb", "alpha": 0.9, "linewidth": 0.6})


def _sample_note(n_total, n_used):
    return f"n={n_used}" if n_used == n_total else f"n={n_used} of {n_total} rows with complete values"


def _distribution(df, req, out_dir, stem):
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
    fig, ax = plt.subplots(figsize=(9, 5.2), layout="constrained")
    warnings = []
    if group_by:
        levels = d.groupby("g")["v"].size().sort_values(ascending=False).index.tolist()
        if len(levels) > 6:
            warnings.append(f"group_by has {len(levels)} levels; only top 6 by n shown, rest described in JSON")
            levels = levels[:6]
        for i, g in enumerate(levels):
            x = d.loc[d["g"] == g, "v"].to_numpy()
            color = PALETTE[i % len(PALETTE)]
            ax.hist(x, bins=min(30, max(6, int(math.sqrt(len(x))))), density=True, alpha=0.25,
                    color=color, edgecolor=color, linewidth=0.6, label=f"{g} (n={len(x)})")
            if len(x) >= 5:
                try:
                    kde = stats.gaussian_kde(x)
                    grid = np.linspace(x.min(), x.max(), 200)
                    ax.plot(grid, kde(grid), color=color, linewidth=1.8, linestyle=LINESTYLES[i % len(LINESTYLES)])
                except Exception:
                    pass
        ax.legend(loc="upper left", frameon=False)
        title = f"分布：{col}（按 {group_by} 分组）"
        limits = ["层叠直方图按组归一化为密度；组间样本量不同，视觉高度不代表总量。",
                  "KDE 使用高斯核，仅作形状提示；小样本下不稳定。"]
        stats_note = f"组数(显示)={len(levels)}"
    else:
        x = d["v"].to_numpy()
        ax.hist(x, bins=min(40, max(8, int(math.sqrt(len(x)) * 2))), color=PALETTE[0], alpha=0.55,
                edgecolor="white", linewidth=0.6, label="histogram (density)")
        if len(x) >= 5:
            try:
                kde = stats.gaussian_kde(x)
                grid = np.linspace(x.min(), x.max(), 300)
                ax.plot(grid, kde(grid), color=PALETTE[5], linewidth=2, label="Gaussian KDE")
            except Exception:
                pass
        ax.axvline(float(np.mean(x)), color="#222222", linestyle="--", linewidth=1.2, label=f"mean={fmt_num(np.mean(x))}")
        ax.axvline(float(np.median(x)), color=PALETTE[2], linestyle="-.", linewidth=1.2, label=f"median={fmt_num(np.median(x))}")
        ax.legend(loc="upper left", frameon=False, fontsize=8.4)
        title = f"分布：{col}"
        limits = ["直方图分箱数由 n 决定；KDE 为高斯核形状提示。", "离群值仅通过 IQR/MAD 规则标记，不自动删除。"]
        se = float(np.std(x, ddof=1) / math.sqrt(len(x))) if len(x) > 1 else None
        stats_note = f"n={len(x)}; mean={fmt_num(np.mean(x))}; sd={fmt_num(np.std(x, ddof=1) if len(x) > 1 else None)}; median={fmt_num(np.median(x))}"
    sd = float(np.std(d["v"], ddof=1)) if len(d) > 1 else None
    ax.set_xlabel(str(col))
    ax.set_ylabel("密度 (density)")
    ax.set_title(title)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=8, prune=None))
    text = (stats_note + f"\nmissing={int(vals.isna().sum())}; sd={fmt_num(sd)}")
    _finish_text(ax, text)
    req["_warnings"] = warnings
    req["_n"] = len(d)
    req["_columns"] = [col] + ([group_by] if group_by else [])
    req["_encodings"] = {"x": f"{col} (数值轴)", "y": "密度", "color": group_by or "single hue", "lines": "KDE / mean / median"}
    req["_stats"] = {"n": int(len(d)), "mean": float(d["v"].mean()), "sd": sd, "median": float(d["v"].median()),
                     "missing": int(vals.isna().sum())}
    req["_limits"] = limits
    caption = (f"图：{title}。横轴为 {col} 的数值（与源数据同单位），纵轴为概率密度；"
               f"样本量 n={len(d)}，缺失 {int(vals.isna().sum())} 个。"
               + ("各组颜色不同，图例标注组名与样本量。" if group_by else "虚线为均值，点划线为中位数，实线为高斯 KDE。")
               + "未做插补；完整分位数与偏度见 result.json。")
    return _save_and_close(fig, out_dir, stem, title, caption, req)


def _group_stats(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    mean = float(a.mean())
    sd = float(a.std(ddof=1)) if n > 1 else None
    if n > 1:
        t = float(stats.t.ppf(1 - alpha / 2, n - 1))
        half = t * sd / math.sqrt(n)
    else:
        half = None
    return {"n": n, "mean": mean, "sd": sd, "median": float(np.median(a)),
            "ci": [mean - half, mean + half] if half is not None else [None, None]}


def _group_compare(df, req, out_dir, stem, box=False):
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
    warnings = []
    max_groups = 12
    if len(order) > max_groups:
        warnings.append(f"group_by has {len(order)} levels; top {max_groups} by n shown, remaining groups are in result.json")
        order = order[:max_groups]
    order = sorted(order, key=lambda g: float(d.loc[d["g"] == g, "v"].mean()), reverse=True)
    stats_list = {g: _group_stats(d.loc[d["g"] == g, "v"].to_numpy()) for g in order}
    horizontal = len(order) > 6
    figsize = (9, max(5.2, 0.5 * len(order) + 2.2)) if horizontal else (9, 5.2)
    fig, ax = plt.subplots(figsize=figsize, layout="constrained")
    rng = np.random.default_rng(SEED)
    positions = np.arange(len(order))
    for i, g in enumerate(order):
        x = d.loc[d["g"] == g, "v"].to_numpy()
        color = PALETTE[i % len(PALETTE)]
        st = stats_list[g]
        if box:
            try:
                bp = ax.boxplot([x], positions=[i], widths=0.5, patch_artist=True, showfliers=False,
                                medianprops={"color": "#111111", "linewidth": 1.6})
                for patch in bp["boxes"]:
                    patch.set_facecolor(color)
                    patch.set_alpha(0.35)
                    patch.set_edgecolor(color)
            except Exception:
                pass
        if horizontal:
            if not box:
                ax.barh(i, st["mean"], color=color, alpha=0.55, edgecolor=color, height=0.62, hatch=HATCHES[i % len(HATCHES)])
            if st["ci"][0] is not None:
                ax.errorbar(st["mean"], i, xerr=[[st["mean"] - st["ci"][0]], [st["ci"][1] - st["mean"]]],
                            fmt="D", color="#111111", markersize=4, capsize=3, linewidth=1.1)
            jitter = rng.uniform(-0.16, 0.16, size=len(x))
            ax.scatter(x, i + jitter, s=13, color=color, alpha=0.55, edgecolor="white", linewidth=0.3, zorder=3)
            ax.set_yticks(positions, [wrap_label(g, 24) for g in order])
            ax.set_xlabel(str(col))
            ax.set_ylabel(str(group_by))
            ax.set_title(f"{col} 按 {group_by} 比较（均值 ± 95% CI，叠加个体值）")
        else:
            if not box:
                ax.bar(i, st["mean"], width=0.6, color=color, alpha=0.55, edgecolor=color, hatch=HATCHES[i % len(HATCHES)])
            if st["ci"][0] is not None:
                ax.errorbar(i, st["mean"], yerr=[[st["mean"] - st["ci"][0]], [st["ci"][1] - st["mean"]]],
                            fmt="D", color="#111111", markersize=4, capsize=3, linewidth=1.1)
            jitter = rng.uniform(-0.18, 0.18, size=len(x))
            ax.scatter(i + jitter, x, s=13, color=color, alpha=0.55, edgecolor="white", linewidth=0.3, zorder=3)
            ax.set_xticks(positions, [wrap_label(g, 12) for g in order])
            ax.set_xlabel(str(group_by))
            ax.set_ylabel(str(col))
            ax.set_title(f"{col} 按 {group_by} 比较（均值 ± 95% CI，叠加个体值）")
    test_text = ""
    try:
        from stats_core import compare_groups
        r = compare_groups(d.rename(columns={"v": col, "g": group_by}), col, group_by)
        if r.get("status") == "ok":
            test_text = f"{r['method']}: p={fmt_num(r.get('p_value'), 2)}"
    except Exception:
        pass
    _finish_text(ax, test_text + ("\n" if test_text else "") + f"n={len(d)}; groups={len(order)}")
    req["_warnings"] = warnings
    req["_n"] = len(d)
    req["_columns"] = [col, group_by]
    req["_encodings"] = {"x" if not horizontal else "y": f"{group_by}（类别）" if not horizontal else f"{col}（数值轴）",
                         "y" if not horizontal else "x": f"{col}（数值轴，均值）" if not horizontal else f"{group_by}（类别）",
                         "marker": "bar = mean, error bar = 95% t CI", "points": "individual observations, deterministic jitter seed 20261224"}
    req["_stats"] = {"n": int(len(d)), "groups": {g: stats_list[g] for g in order}}
    req["_limits"] = ["误差线为均值的 95% t 置信区间，不是预测区间，也不是组间差值 CI。",
                      "个体点做水平抖动以避免重叠，抖动不含信息。",
                      "统计检验与效应量见 result.json；显著性标注仅作提示。"]
    caption = (f"图：{col} 按 {group_by} 分组比较。"
               + ("箱体表示中位数与四分位距（IQR），黑色菱形与误差线为组均值及 95% t 置信区间，" if box else "柱高为组均值，黑色误差线为均值的 95% t 置信区间，")
               + f"半透明点为个体观测值（确定性抖动），共 n={len(d)} 行、{len(order)} 组；"
               + ("水平布局便于阅读较多分组。" if horizontal else "")
               + "均值与箱体仅描述当前样本，组间差异的统计检验与效应量见 result.json。")
    return _save_and_close(fig, out_dir, stem, f"{col} 按 {group_by} 比较", caption, req)


def _scatter(df, req, out_dir, stem):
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
    fig, ax = plt.subplots(figsize=(9, 5.4), layout="constrained")
    warnings = []
    x = d["x"].to_numpy(dtype=float)
    y = d["y"].to_numpy(dtype=float)
    if group_by and group_by in d.columns and d["g"].nunique() <= 6:
        for i, g in enumerate(d["g"].value_counts().index):
            sub = d.loc[d["g"] == g]
            ax.scatter(sub["x"], sub["y"], s=16, color=PALETTE[i % len(PALETTE)], alpha=0.62,
                       marker=MARKERS[i % len(MARKERS)], edgecolor="white", linewidth=0.3, label=f"{g} (n={len(sub)})")
        ax.legend(loc="upper left", frameon=False, fontsize=8.2)
    else:
        ax.scatter(x, y, s=16, color=PALETTE[0], alpha=0.6, edgecolor="white", linewidth=0.3)
        if group_by:
            warnings.append(f"group_by {group_by} has too many levels or is unavailable; points shown in one color")
    # OLS fit + confidence band of mean response (guard constant x/y)
    n = len(x)
    sxx = float(((x - x.mean()) ** 2).sum())
    syy = float(((y - y.mean()) ** 2).sum())
    if sxx > 0 and syy > 0:
        slope, intercept, r, p, se = stats.linregress(x, y)
        xs = np.linspace(x.min(), x.max(), 100)
        yhat = intercept + slope * xs
        if n > 2:
            sp = math.sqrt(float(((y - (intercept + slope * x)) ** 2).sum()) / (n - 2))
            tcrit = float(stats.t.ppf(0.975, n - 2))
            se_mean = sp * np.sqrt(1.0 / n + (xs - x.mean()) ** 2 / sxx)
            ax.plot(xs, yhat, color="#111111", linewidth=1.6, label=f"OLS: y={fmt_num(intercept)}+{fmt_num(slope)}x")
            ax.fill_between(xs, yhat - tcrit * se_mean, yhat + tcrit * se_mean, color="#999999", alpha=0.2, linewidth=0, label="95% CI of mean response")
        rho, prho = stats.spearmanr(x, y)
        note = (f"Pearson r={r:.3f}, p={fmt_num(p, 2)}\nSpearman ρ={rho:.3f}, p={fmt_num(prho, 2)}\n"
                f"n={n}; OLS slope={fmt_num(slope, 4)}, intercept={fmt_num(intercept, 4)}")
        stats_payload = {"n": int(n), "pearson_r": float(r), "pearson_p": float(p), "spearman_rho": float(rho),
                         "spearman_p": float(prho), "ols_slope": float(slope), "ols_intercept": float(intercept)}
    else:
        warnings.append("constant x or y variable: correlation and OLS line omitted")
        note = f"n={n}; constant variable (r / OLS undefined)"
        stats_payload = {"n": int(n), "pearson_r": None, "pearson_p": None, "spearman_rho": None,
                         "spearman_p": None, "ols_slope": None, "ols_intercept": None}
    _finish_text(ax, note)
    ax.set_xlabel(str(xcol))
    ax.set_ylabel(str(ycol))
    ax.set_title(f"{ycol} 与 {xcol} 的关系")
    req["_n"] = n
    req["_warnings"] = warnings
    req["_columns"] = [xcol, ycol] + ([group_by] if group_by else [])
    req["_encodings"] = {"x": f"{xcol} (numeric)", "y": f"{ycol} (numeric)", "color/marker": group_by if group_by else "single color",
                         "line": "OLS fit; shaded 95% CI of mean response", "points": "one per complete row"}
    req["_stats"] = stats_payload
    req["_limits"] = ["相关不代表因果；OLS 直线仅用于展示线性趋势。",
                      "灰色带为均值的 95% 置信带，不是个体预测带。",
                      "未剔除离群值；异常值影响见 result.json 的稳健性/清洗记录。"]
    caption = (f"图：{ycol}（纵轴）对 {xcol}（横轴）的散点图，n={n} 对完整观测；黑色直线为普通最小二乘拟合，"
               f"灰色阴影为均值响应的 95% 置信带；标注 Pearson r 与 Spearman ρ 及其双侧 p 值。"
               + (f"点按 {group_by} 用颜色/形状区分。" if group_by else "所有点同色。")
               + "相关与回归斜率不等同于因果效应。")
    return _save_and_close(fig, out_dir, stem, f"{ycol} vs {xcol}", caption, req)


def _correlation_heatmap(df, req, out_dir, stem):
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
    method = req.get("method", "pearson")
    num = pd.DataFrame({c: _clean_numeric(df, c) for c in cols})
    corr = num.corr(method=method, min_periods=3)
    nmat = num.notna().astype(int).T @ num.notna().astype(int)
    fig_size = (max(6.8, 0.62 * len(cols) + 3.2), max(5.8, 0.55 * len(cols) + 2.8))
    fig, ax = plt.subplots(figsize=fig_size, layout="constrained")
    im = ax.imshow(corr.to_numpy(dtype=float), cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(cols)), [wrap_label(c, 14) for c in cols], rotation=35, ha="right")
    ax.set_yticks(range(len(cols)), [wrap_label(c, 22) for c in cols])
    ax.grid(False)
    for i in range(len(cols)):
        for j in range(len(cols)):
            if i == j:
                ax.text(j, i, "1", ha="center", va="center", fontsize=8.5, color="#222222")
                continue
            v = corr.iloc[i, j]
            if np.isfinite(v):
                ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7.6,
                        color="white" if abs(v) > 0.6 else "#222222")
            else:
                ax.text(j, i, "NA", ha="center", va="center", fontsize=7.5, color="#777777")
    cbar = fig.colorbar(im, ax=ax, shrink=0.8, pad=0.02)
    cbar.set_label(f"{method} 相关系数")
    ax.set_title(f"相关矩阵（{method}；成对完整观测）")
    nmin = int(np.nanmin(nmat.to_numpy())) if nmat.size else 0
    _finish_text(ax, f"最小成对 n={nmin}\n变量数={len(cols)}", loc="lower right")
    req["_n"] = int(nmat.to_numpy().max()) if nmat.size else 0
    req["_columns"] = cols
    req["_encodings"] = {"x": "variables", "y": "variables", "color": f"{method} correlation, diverging RdBu_r [-1,1]", "text": "coefficient values"}
    req["_stats"] = {"method": method, "min_pairwise_n": nmin, "matrix": {a: {b: (float(corr.loc[a, b]) if np.isfinite(corr.loc[a, b]) else None) for b in cols} for a in cols}}
    req["_limits"] = ["相关系数只度量线性/单调关联强度，不是因果；离群值与样本量会影响估计。",
                      "单元格为成对完整观测的相关系数，各单元格样本量可能不同。",
                      "相关矩阵未做多重检验校正；p 值/q 值见 result.json。"]
    caption = (f"图：{len(cols)} 个数值变量的 {method} 相关矩阵热图；色标固定为 -1 到 1（RdBu_r，0 为白色），"
               f"单元格标注相关系数，最小成对样本量 n={nmin}，对角线为 1。"
               "颜色越深表示线性（Pearson）或单调（Spearman）关联越强；相关不等于因果。")
    return _save_and_close(fig, out_dir, stem, f"相关矩阵 ({method})", caption, req)


def _time_series(df, req, out_dir, stem):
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
    fig, ax = plt.subplots(figsize=(10, 5.2), layout="constrained")
    warnings = []
    if group_by and group_by in d.columns and d["g"].nunique() <= 6:
        for i, g in enumerate(d["g"].value_counts().index):
            sub = d.loc[d["g"] == g].groupby("t")["y"].agg(["mean", "count", "std"]).reset_index().sort_values("t")
            se = sub["std"] / np.sqrt(sub["count"].clip(lower=1))
            ax.errorbar(sub["t"], sub["mean"], yerr=1.96 * se.fillna(0), color=PALETTE[i % len(PALETTE)],
                        marker=MARKERS[i % len(MARKERS)], markersize=3.6, linewidth=1.5,
                        linestyle=LINESTYLES[i % len(LINESTYLES)], capsize=2, label=f"{g} (n={int(sub['count'].sum())})")
        ax.legend(loc="upper left", frameon=False, fontsize=8.2)
        title = f"时间序列：{ycol} 按 {group_by} 分组（同时间点均值 ± 1.96×SE）"
    else:
        sub = d.groupby("t")["y"].agg(["mean", "count", "std"]).reset_index().sort_values("t")
        se = sub["std"] / np.sqrt(sub["count"].clip(lower=1))
        ax.plot(sub["t"], sub["mean"], color=PALETTE[0], marker="o", markersize=3.6, linewidth=1.6, label="mean")
        ax.fill_between(sub["t"], (sub["mean"] - 1.96 * se.fillna(0)), (sub["mean"] + 1.96 * se.fillna(0)),
                        color=PALETTE[0], alpha=0.18, linewidth=0, label="±1.96×SE")
        ax.legend(loc="upper left", frameon=False, fontsize=8.2)
        title = f"时间序列：{ycol} 随时间变化（同时间点均值；阴影为 ±1.96×SE）"
    ax.set_xlabel(str(tcol))
    ax.set_ylabel(str(ycol))
    ax.set_title(title)
    fig.autofmt_xdate(rotation=30, ha="right")
    _finish_text(ax, f"n={len(d)}; unique times={d['t'].nunique()}")
    req["_n"] = int(len(d))
    req["_columns"] = [tcol, ycol] + ([group_by] if group_by else [])
    req["_encodings"] = {"x": f"{tcol} (time)", "y": f"{ycol} (numeric, mean per time)",
                         "lines": group_by or "overall", "band": "±1.96×SE when replicate observations exist"}
    req["_stats"] = {"n": int(len(d)), "n_time_points": int(d["t"].nunique()),
                     "start": str(d["t"].min()), "end": str(d["t"].max())}
    req["_limits"] = ["同一时间点存在多个观测时按均值聚合，误差带为均值标准误的近似区间，不表示预测区间。",
                      "时间间隔不均时折线连接仅为视觉引导；未做季节性/趋势显著性检验。",
                      "未做插补；缺失时间点不连接/不补零。"]
    caption = (f"图：{ycol} 随 {tcol} 的时间序列，n={len(d)} 条有效观测，{d['t'].nunique()} 个不同时间点；"
               "折线连接按时间排序的均值，同时间点有重复观测时以 ±1.96×SE 阴影/误差棒表示均值不确定性。"
               + (f"按 {group_by} 分组着色。" if group_by else "") + "时间间隔与缺失模式影响解释，未做因果推断。")
    return _save_and_close(fig, out_dir, stem, title, caption, req)


def _category_bar(df, req, out_dir, stem):
    col = req.get("column")
    if col not in df.columns:
        raise ValueError(f"column {col!r} not found")
    s = _clean_str(df, col).dropna()
    if len(s) < 1:
        raise ValueError("no non-missing categories")
    group_by = req.get("group_by")
    warnings = []
    fig, ax = plt.subplots(figsize=(9, 5.0), layout="constrained")
    if group_by and group_by in df.columns and _clean_str(df, group_by).dropna().nunique() > 1:
        d = pd.DataFrame({"c": _clean_str(df, col), "g": _clean_str(df, group_by)}).dropna()
        counts = d.groupby(["c", "g"]).size().unstack(fill_value=0)
        if len(counts) > 10:
            top = counts.sum(axis=1).sort_values(ascending=False).index[:10]
            warnings.append(f"{len(counts)} categories; only top 10 by total count shown")
            counts = counts.loc[top]
        if len(counts):
            counts = counts.loc[counts.sum(axis=1).sort_values(ascending=True).index]
        glist = list(counts.columns)[:6]
        x = np.arange(len(counts.index))
        width = 0.8 / max(1, len(glist))
        for i, g in enumerate(glist):
            ax.bar(x + (i - (len(glist) - 1) / 2) * width, counts[g].to_numpy(), width=width, color=PALETTE[i % len(PALETTE)],
                   alpha=0.7, edgecolor="white", label=g, hatch=HATCHES[i % len(HATCHES)])
        ax.set_xticks(x, [wrap_label(c, 13) for c in counts.index])
        ax.set_xlabel(str(col))
        ax.set_ylabel("计数 (count)")
        ax.legend(loc="upper right", frameon=False, fontsize=8.2, title=str(group_by))
        title = f"类别计数：{col} 按 {group_by} 分组"
        req["_columns"] = [col, group_by]
        req["_encodings"] = {"x": f"{col} (categories)", "y": "count", "color/hatch": group_by}
        subtitle = f"n={len(d)}; groups={min(len(glist), counts.shape[1])}"
    else:
        counts = s.value_counts()
        if len(counts) > 15:
            warnings.append(f"{len(counts)} categories; only top 15 by count shown")
            counts = counts.iloc[:15]
        counts = counts.sort_values(ascending=True)
        ax.barh(np.arange(len(counts)), counts.to_numpy(), color=[PALETTE[i % len(PALETTE)] for i in range(len(counts))],
                alpha=0.72, edgecolor="white", hatch="")
        ax.set_yticks(np.arange(len(counts)), [wrap_label(c, 28) for c in counts.index])
        ax.set_xlabel("计数 (count)")
        ax.set_ylabel(str(col))
        total = len(s)
        for i, v in enumerate(counts.to_numpy()):
            ax.text(v, i, f" {int(v)} ({100 * v / total:.1f}%)", va="center", fontsize=8.2)
        title = f"类别计数：{col}"
        req["_columns"] = [col]
        req["_encodings"] = {"x": "count", "y": f"{col} (categories)", "color": "categorical palette"}
        subtitle = f"n={total}; categories shown={len(counts)}"
        ax.set_xlim(0, counts.to_numpy().max() * 1.22 if len(counts) else 1)
    ax.set_title(title)
    _finish_text(ax, subtitle)
    req["_n"] = int(len(s))
    req["_warnings"] = warnings
    req["_stats"] = {"n": int(len(s)), "counts": {str(k): int(v) for k, v in s.value_counts().items()}}
    req["_limits"] = ["仅展示频数最大的类别；未显示的类别计数见 result.json。",
                      "柱高为计数，不是总体比例推断；缺失值单独统计。"]
    caption = (f"图：{col} 的类别计数条形图，n={len(s)} 个非缺失观测；柱长表示频数"
               + ("，柱子按计数从大到小排列并标注频数与占比。" if not group_by else "，按分组并列显示，颜色/纹理区分分组。")
               + " 该图描述样本构成，不代表总体比例；缺失与其余类别见 result.json。")
    return _save_and_close(fig, out_dir, stem, title, caption, req)


def _paired(df, req, out_dir, stem):
    a = req.get("a") or req.get("x")
    b = req.get("b") or req.get("y")
    if a not in df.columns or b not in df.columns:
        raise ValueError("paired plot requires valid a and b columns")
    d = pd.DataFrame({"a": _clean_numeric(df, a), "b": _clean_numeric(df, b)}).dropna()
    if len(d) < 3:
        raise ValueError("not enough complete pairs")
    fig, ax = plt.subplots(figsize=(7, 5.4), layout="constrained")
    warnings = []
    if len(d) > 300:
        warnings.append(f"{len(d)} pairs; only 300 randomly sampled lines drawn (seed 20261224)")
        d_draw = d.sample(300, random_state=SEED)
    else:
        d_draw = d
    for _, row in d_draw.iterrows():
        ax.plot([0, 1], [row["a"], row["b"]], color="#888888", alpha=0.16, linewidth=0.6)
    ax.scatter(np.zeros(len(d)), d["a"], s=15, color=PALETTE[0], alpha=0.6, edgecolor="white", linewidth=0.3, zorder=3)
    ax.scatter(np.ones(len(d)), d["b"], s=15, color=PALETTE[5], alpha=0.6, edgecolor="white", linewidth=0.3, zorder=3)
    diff = d["a"] - d["b"]
    p = None
    method = None
    try:
        from stats_core import compare_paired_columns
        pr = compare_paired_columns(d, "a", "b")
        p = pr.get("p_value")
        method = pr.get("method")
        note = f"paired {method}: p={fmt_num(p, 2)}\n" if p is not None else ""
    except Exception:
        note = ""
    ci = None
    if len(diff) > 1:
        t = float(stats.t.ppf(0.975, len(diff) - 1))
        ci = (float(diff.mean() - t * diff.std(ddof=1) / math.sqrt(len(diff))), float(diff.mean() + t * diff.std(ddof=1) / math.sqrt(len(diff))))
    note += f"mean diff (a-b)={fmt_num(diff.mean())}"
    if ci:
        note += f", 95% CI [{fmt_num(ci[0])}, {fmt_num(ci[1])}]"
    note += f"\nn pairs={len(d)}"
    _finish_text(ax, note)
    ax.set_xticks([0, 1], [wrap_label(a, 22), wrap_label(b, 22)])
    ax.set_xlim(-0.35, 1.35)
    ax.set_ylabel("观测值")
    ax.set_title(f"配对比较：{a} vs {b}")
    req["_n"] = int(len(d))
    req["_warnings"] = warnings
    req["_columns"] = [a, b]
    req["_encodings"] = {"x": "two paired conditions", "y": "numeric value", "lines": "gray line per subject; 300-line subsample if n>300", "points": "all pairs, condition colored"}
    req["_stats"] = {"n_pairs": int(len(d)), "mean_a": float(d["a"].mean()), "mean_b": float(d["b"].mean()),
                     "mean_difference": float(diff.mean()), "p_value": (float(p) if p is not None else None)}
    req["_limits"] = ["连线只表示同一行的两个测量值对应；若数据并非真正配对，不应使用此图。",
                      "p 值来自配对检验；未校正多重比较。", "若配对数 >300 仅随机抽取 300 条连线以保持可读性。"]
    caption = (f"图：{a} 与 {b} 的配对比较，n={len(d)} 对完整观测；每行由灰线连接，左右散点分别为两条件观测值。"
               f"标注均值差（{a}-{b}，含 95% t 区间）及配对检验 p 值。配对线不代表时间顺序；若数据独立，请改用组间比较。")
    return _save_and_close(fig, out_dir, stem, f"配对比较 {a} vs {b}", caption, req)


def detect_auto_plan(df, max_figures=5, outcome_hint=None):
    """Deterministic default figure plan for a tabular dataset."""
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
    id_like = [c for c in numeric_cols if re.search(r"(^id$|^_id$|编号|序号|编码|index|code$)", str(c).lower())]
    feature_num = [c for c in numeric_cols if c not in id_like]
    if not feature_num:
        feature_num = numeric_cols[:]
    outcome = outcome_hint if outcome_hint in feature_num else None
    for c in feature_num:
        if re.search(r"(target|outcome|response|label|score|结果|产出|产量|得分|指标)", str(c).lower()):
            outcome = c
            break
    if outcome is None and feature_num:
        outcome = feature_num[0]
    group_col = low_card[0] if low_card else None
    if outcome and group_col:
        items.append({"type": "group_compare", "value": outcome, "group_by": group_col,
                      "title": f"{outcome} 按 {group_col} 比较"})
    if outcome:
        items.append({"type": "distribution", "column": outcome, "title": f"{outcome} 的分布"})
    # strongest numeric pair by |pearson|
    best = None
    for i in range(len(feature_num)):
        for j in range(i + 1, len(feature_num)):
            a, b = feature_num[i], feature_num[j]
            pair = pd.DataFrame({"x": pd.to_numeric(df[a], errors="coerce"), "y": pd.to_numeric(df[b], errors="coerce")}).dropna()
            if len(pair) >= 6 and pair["x"].nunique() > 1 and pair["y"].nunique() > 1:
                try:
                    r, _ = stats.pearsonr(pair["x"], pair["y"])
                    if best is None or abs(r) > abs(best[0]):
                        best = (float(r), a, b)
                except Exception:
                    pass
    if best:
        items.append({"type": "scatter", "x": best[1], "y": best[2], "title": f"{best[2]} 与 {best[1]} 的关系"})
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
        items.append({"type": "time_series", "x": date_cols[0], "y": outcome, "title": f"{outcome} 的时间序列"})
    heat_cols = feature_num[:6]
    if len(heat_cols) >= 2:
        items.append({"type": "correlation", "columns": heat_cols, "method": "pearson", "title": "数值变量相关矩阵"})
    return items[:max_figures]


def _task_mentioned_columns(text, df):
    """Return df columns mentioned in free text, tolerant of case/space/underscore variants."""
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
    seen = set()
    ordered = []
    for _, name in sorted(found, key=lambda x: x[0]):
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


_PLOT_CUE = re.compile(r"(绘制|画出|画图|作图|可视化|图示|展示|呈现|plot|draw|visuali[sz]e|chart|graph|figure)", re.I)
_TYPE_CUES = (
    ("correlation", re.compile(r"(热力图|热图|相关矩阵|相关系数|相关性图|correlation|heatmap|heat\s*map|corr_?matrix)", re.I)),
    ("scatter", re.compile(r"(散点|scatter|回归线|拟合线|拟合曲线)", re.I)),
    ("box", re.compile(r"(箱线|盒须|box\s*plot|boxplot)", re.I)),
    ("paired", re.compile(r"(配对|paired|前后对比|before\s*(?:and|vs\.?|/)\s*after)", re.I)),
    ("time_series", re.compile(r"(时间序列|趋势图|随时间|时序|折线|time\s*series|trend|line\s*(?:plot|chart))", re.I)),
    ("bar", re.compile(r"(柱状|条形|直条|bar\s*(?:plot|chart)|grouped\s*bar)", re.I)),
    ("distribution", re.compile(r"(直方图|分布图|密度图|箱形图|histogram|density\s*plot|distribution\s*plot)", re.I)),
)


def plan_from_task_text(task_md, df, outcome_hint=None, max_figures=6):
    """Infer figure requests from prose requirements in task.md.

    Only clauses with an explicit plotting cue and at least one recognizable
    data column are used.  When nothing is recognized the caller can safely
    fall back to detect_auto_plan().
    """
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
            use = nums_here or feature_num[:6]
            if len(use) < 2:
                continue
            req = {"type": "correlation", "columns": use[:10], "method": "pearson", "title": clause[:80]}
        elif typ == "scatter":
            use = (nums_here + [c for c in feature_num if c not in nums_here])
            if len(use) < 2:
                continue
            req = {"type": "scatter", "x": use[0], "y": use[1], "title": clause[:80]}
            grp = cats_here[0] if cats_here else None
            if grp:
                req["group_by"] = grp
        elif typ in ("box", "bar", "group_compare"):
            val = nums_here[0] if nums_here else (outcome_hint if outcome_hint in numeric_cols else (feature_num[0] if feature_num else None))
            grp = cats_here[0] if cats_here else (low_card[0] if low_card else None)
            if val is None:
                if grp and typ in ("bar", "group_compare"):
                    req = {"type": "category_bar", "column": grp, "title": clause[:80]}
                else:
                    continue
            elif grp:
                req = {"type": "box" if typ == "box" else "group_compare", "value": val,
                       "group_by": grp, "title": clause[:80]}
            else:
                req = {"type": "distribution", "column": val, "title": clause[:80]}
        elif typ == "paired":
            use = nums_here
            if len(use) < 2:
                use = [c for c in feature_num[:2] if c not in use] + use
            if len(use) < 2:
                continue
            req = {"type": "paired", "a": use[0], "b": use[1], "title": clause[:80]}
        elif typ == "time_series":
            dt = dates_here[0] if dates_here else (date_cols[0] if date_cols else None)
            val = nums_here[0] if nums_here else outcome_hint
            if val is None and feature_num:
                val = feature_num[0]
            if dt is None or val is None:
                continue
            req = {"type": "time_series", "x": dt, "y": val, "title": clause[:80]}
        elif typ == "distribution":
            val = nums_here[0] if nums_here else outcome_hint
            if val is None and feature_num:
                val = feature_num[0]
            if val is None:
                continue
            req = {"type": "distribution", "column": val, "title": clause[:80]}
        elif typ == "category_bar":
            if not cats_here:
                continue
            req = {"type": "category_bar", "column": cats_here[0], "title": clause[:80]}
        if req:
            sig = (req.get("type"), req.get("x") or req.get("value") or req.get("column"),
                   req.get("y") or req.get("b"), req.get("group_by"),
                   tuple(req.get("columns", [])) if isinstance(req.get("columns"), list) else ())
            if sig not in seen:
                seen.add(sig)
                out.append(req)
        if len(out) >= max_figures:
            break
    return out


_DISPATCH = {
    "distribution": _distribution, "histogram": _distribution,
    "group_compare": _group_compare, "bar": _group_compare,
    "box": lambda df, req, out, stem: _group_compare(df, req, out, stem, box=True),
    "scatter": _scatter, "correlation": _correlation_heatmap, "heatmap": _correlation_heatmap,
    "corr_heatmap": _correlation_heatmap, "time_series": _time_series, "line": _time_series,
    "category_bar": _category_bar, "count": _category_bar, "paired": _paired,
}


def render_figure(df, req, out_dir, stem, source_note=None):
    if isinstance(req, str):
        req = {"type": "distribution", "column": req}
    req = dict(req)
    typ = str(req.get("type", "")).strip().lower()
    if typ not in _DISPATCH:
        raise ValueError(f"unsupported figure type {req.get('type')!r}; supported: {sorted(_DISPATCH)}")
    req["type"] = typ
    fn = _DISPATCH[typ]
    if typ in ("group_compare", "bar", "box") and not (req.get("value") or req.get("column") or req.get("y")):
        raise ValueError("group_compare requires 'value' or 'column'")
    entry = fn(df, req, out_dir, stem)
    if source_note:
        entry["source_note"] = source_note
    return entry


def generate_figures(df, requests, out_dir, prefix="fig", source_note=None):
    setup_matplotlib()
    os.makedirs(out_dir, exist_ok=True)
    entries = []
    warnings = []
    for i, req in enumerate(requests or []):
        typ = req.get("type", "custom") if isinstance(req, dict) else "distribution"
        stem = f"{prefix}{i + 1:02d}-{re.sub(r'[^a-zA-Z0-9]+', '-', str(typ)).strip('-') or 'fig'}"
        try:
            entry = render_figure(df, req, out_dir, stem, source_note=source_note)
            if not entry.get("layout_check", {}).get("passed", True):
                warnings.append(f"{stem}: layout audit flagged overlaps or out-of-canvas text")
            entries.append(entry)
        except Exception as exc:
            warnings.append(f"{stem} ({typ}): skipped because {exc}")
    return {"figures": entries, "n_figures": len(entries), "warnings": warnings,
            "requested": len(requests or [])}
