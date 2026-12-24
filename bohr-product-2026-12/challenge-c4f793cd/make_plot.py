#!/usr/bin/env python3
"""Run with raw.csv design.json output_dir. No network or external resources."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import statistics
import sys
from urllib.parse import quote

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextToPath
from matplotlib.ticker import MaxNLocator, NullLocator
from scipy.stats import t


MISSING = {"", "na", "nan", "null", "none", "n/a"}
ERRORS = {"SD": "SD", "SEM": "SEM", "CI95": "95% CI"}


def unique_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Repeated design field {key!r}")
        result[key] = value
    return result


def load_design(path):
    with open(path, encoding="utf-8-sig") as stream:
        d = json.load(stream, object_pairs_hook=unique_fields)
    if not isinstance(d, dict) or not isinstance(d.get("columns"), dict):
        raise ValueError("Expected design object with columns")
    cols = d["columns"]
    names = []
    for field in ("group", "unit", "technical", "value"):
        if field == "technical" and field in cols and cols[field] is None:
            continue
        name = cols.get(field)
        if not isinstance(name, str) or not name.strip() or name.strip() in names:
            raise ValueError(f"Missing or ambiguous column mapping for {field}")
        cols[field] = name.strip()
        names.append(name.strip())
    groups = d.get("groups")
    if (not isinstance(groups, list) or not groups
            or any(not isinstance(g, str) or not g.strip() for g in groups)
            or len({g.strip() for g in groups}) != len(groups)):
        raise ValueError("Expected distinct, nonempty group labels")
    if type(d.get("paired")) is not bool:
        raise ValueError("paired must be a JSON boolean")
    if d.get("scale") not in ("linear", "log") or d.get("error_bar") not in ERRORS:
        raise ValueError("Expected linear/log and SD/SEM/CI95")
    for key in ("y_label", "unit_name"):
        if not isinstance(d.get(key), str) or not d[key].strip():
            raise ValueError(f"Missing {key}")
    width = d.get("width_cm")
    if type(width) not in (float, int) or not math.isfinite(width) or width <= 0:
        raise ValueError("Expected positive, finite width_cm")
    return d


def load_rows(csv_path, design):
    cols = design["columns"]
    required = {v for k, v in cols.items() if k in ("group", "unit", "technical", "value") and v}
    groups = {g.strip(): g for g in design["groups"]}
    rows = []
    with open(csv_path, encoding="utf-8-sig", newline="") as stream:
        # Match declared headers instead of guessing a separator from data values.
        for delimiter in (",", "\t", ";"):
            stream.seek(0)
            reader = csv.reader(stream, delimiter=delimiter)
            header = [c.strip() for c in next(reader, [])]
            if required.issubset(header):
                break
        else:
            raise ValueError(f"Missing required CSV headers for {sorted(required)}")
        if any(header.count(name) != 1 for name in required):
            raise ValueError("Duplicate mapped CSV header")
        for fields in reader:
            if not any(s.strip() for s in fields):
                continue
            if len(fields) > len(header):
                raise ValueError(f"Extra fields on CSV line {reader.line_num}")
            record = dict(zip(header, (s.strip() for s in fields)))
            group = groups.get(record.get(cols["group"]))
            unit = record.get(cols["unit"], "")
            raw = record.get(cols["value"], "")
            if group is None or unit.lower() in MISSING or raw.lower() in MISSING:
                continue
            well = None
            if cols["technical"] is not None:
                well = record.get(cols["technical"], "")
                if well.lower() in MISSING:
                    continue
            try:
                value = float(raw)
            except ValueError as exc:
                raise ValueError(f"Invalid measurement on CSV line {reader.line_num}") from exc
            if math.isfinite(value) and (design["scale"] == "linear" or value > 0):
                rows.append((group, unit, well, value))
    return rows


def aggregate(rows, design):
    """Average distinct measurements within unit, then restrict to complete pairs."""
    is_log = design["scale"] == "log"
    by_group = {g: {} for g in design["groups"]}
    for group, unit, well, value in rows:
        wells = by_group[group].setdefault(unit, {})
        # Without a well identifier each row is a measurement of the same unit.
        if well is None:
            well = len(wells)
        if well in wells and wells[well] != value:
            raise ValueError(f"Conflicting values for {(group, unit, well)!r}")
        wells[well] = value

    units = {}
    for group, samples in by_group.items():
        units[group] = {}
        for unit, wells in sorted(samples.items()):
            values = wells.values()
            units[group][unit] = statistics.mean(map(math.log10, values) if is_log else values)
    if design["paired"]:
        common = set.intersection(*(set(samples) for samples in units.values()))
        units = {g: {u: samples[u] for u in sorted(common)} for g, samples in units.items()}
    return units, is_log, design["columns"]["technical"] is not None


def error_of(values, err_type):
    n = len(values)
    if n < 2:
        return None
    sd = statistics.stdev(values)
    if err_type == "SD":
        return sd
    sem = sd / math.sqrt(n)
    if err_type == "SEM":
        return sem
    return float(t.ppf(0.975, n - 1)) * sem


def group_stats(unit_vals, error_bar, is_log):
    values = list(unit_vals)
    mean = statistics.mean(values) if values else None
    err = error_of(values, error_bar)
    original = back_transform if is_log else float
    return dict(n=len(values), mean=mean, err=err, vals=values,
                center=original(mean) if values else None,
                lo=original(mean - err) if err is not None else None,
                hi=original(mean + err) if err is not None else None)


def back_transform(x):
    if not -323 <= x <= 308:
        raise ValueError("Back-transformed log range exceeds supported plotting precision")
    return 10.0 ** x


def setup_rc():
    matplotlib.rcdefaults()
    plt.rcParams.update({
        "svg.fonttype": "none", "svg.hashsalt": "bio-replicates",
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Liberation Sans", "DejaVu Sans"],
        "font.size": 7, "text.parse_math": False,
        "axes.unicode_minus": False, "axes.linewidth": 0.65,
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "xtick.major.pad": 3, "ytick.major.pad": 3,
        "xtick.major.width": 0.65, "ytick.major.width": 0.65,
        "path.simplify": False,
    })


def tick_label(value, precision):
    label = format(value, f".{precision}g")
    if "e" in label:
        mantissa, exponent = label.split("e")
        return f"{mantissa}e{int(exponent)}"
    return label


def axis_scale(stats, is_log):
    # Include both observational extremes and the full interval, even for wide t CIs.
    points = [v for s in stats.values() for v in s["vals"]]
    for s in stats.values():
        if s["err"] is not None:
            points.extend([s["mean"] - s["err"], s["mean"] + s["err"]])
    low, high = (min(points), max(points)) if points else (0, 1)
    span = high - low
    if is_log:
        # At least a fraction of a decade so near-constant data have readable ticks.
        span = max(span, 0.2)
        mid = (high + low) / 2
        a, b = max(-323, mid - 0.62 * span), min(308, mid + 0.62 * span)
        if b - a >= 2.5:
            step = max(1, math.ceil((b - a) / 5))
            ticks = [10.0 ** k for k in range(math.ceil(a), math.floor(b) + 1, step)]
        else:
            # Round in original units, then locate these exact values on the log axis.
            ticks = [float(f"{10.0 ** (a + (b-a)*i/6):.3g}") for i in range(1, 6)]
        limits = back_transform(a), back_transform(b)
    else:
        if not span:
            span = abs(low) * 0.25 or 1
        span = max(span, max(abs(low), abs(high)) * 1e-6)
        mid = low + (high - low) / 2
        a, b = mid - 0.62 * span, mid + 0.62 * span
        limits = a, b
        ticks = [float(x) for x in MaxNLocator(nbins=5).tick_values(a, b) if a <= x <= b]
    labels = [tick_label(v, 10) for v in ticks]
    return limits, ticks, labels


def layout(fig, ax, groups, counts, y_label, labels):
    """Reserve physical space in points before assigning data coordinates."""
    width, height = fig.get_size_inches() * 72
    metrics = TextToPath()

    def measure(text, size):
        return metrics.get_text_width_height_descent(
            text, FontProperties(size=size), ismath=False)[0]

    y_size = next((s for s in (8, 7, 6) if measure(y_label, s) <= height - 10), None)
    if y_size is None:
        raise ValueError("y_label too long for an 8 cm figure at 6 pt")
    left = y_size + 16 + max(measure(s, 7) for s in labels)
    right = 6
    pitch = (width - left - right) / len(groups)
    if pitch < 10:
        raise ValueError("Insufficient width for group labels at 6 pt")
    x_size = 7 if max(measure(g, 7) for g in groups) < pitch - 2 else 6
    longest = max(measure(g, x_size) for g in groups)
    vertical = longest > pitch - 2
    bottom = (longest if vertical else x_size) + 13
    n_size = 7 if max(measure(n, 7) for n in counts) < pitch - 2 else 6
    rows = math.ceil((max(measure(n, n_size) for n in counts) + 2) / pitch)
    top = rows * 10 + 7
    if height - top - bottom < 70:
        raise ValueError("Group labels leave insufficient plotting height at 6 pt")
    fig.subplots_adjust(left=left/width, right=1-right/width,
                        bottom=bottom/height, top=1-top/height)
    ax.set_ylabel(y_label, fontsize=y_size)
    ax.yaxis.set_label_coords((4 + y_size/2)/width, (height+bottom-top)/(2*height),
                              transform=fig.transFigure)
    if measure(y_label, y_size) > height - top - bottom:
        ax.yaxis.set_label_coords((4 + y_size/2)/width, 0.5, transform=fig.transFigure)
    ax.set_xticks(range(len(groups)), groups, rotation=90 if vertical else 0, fontsize=x_size)
    for i, count in enumerate(counts):
        ax.annotate(count, xy=(i, 1), xycoords=ax.get_xaxis_transform(),
                    xytext=(0, 4 + 10*(i % rows)), textcoords="offset points",
                    ha="center", va="bottom", fontsize=n_size)
    return pitch


def swarm(ax, units, pitch, is_log):
    """Pack points in horizontal lanes. Preserve y, leaving the centre for the summary."""
    coordinates = {}
    for g, samples in units.items():
        coords = []
        for u, value in samples.items():
            y = back_transform(value) if is_log else value
            height = ax.transData.transform((0, y))[1] * 72 / ax.figure.dpi
            coords.append((height, u, y))
        coordinates[g] = sorted(coords)

    half = min(0.36 * pitch, 27)
    diameter = min(4.25, half * 0.55)
    while True:
        summary = min(4.8, diameter * 1.25)
        first = (summary + diameter) / 2 + 0.3
        offsets = {}
        for i, (g, coords) in enumerate(coordinates.items()):
            last = []
            offsets[g] = {}
            for height, u, y in coords:
                lane = next((j for j, h in enumerate(last) if height-h >= diameter*1.08), len(last))
                dx = first + (lane // 2) * diameter * 1.08
                if dx + diameter/2 > half:
                    break
                if lane == len(last):
                    last.append(height)
                else:
                    last[lane] = height
                offsets[g][u] = (i + (-dx if lane % 2 == 0 else dx)/pitch, y)
            else:
                continue
            break
        else:
            return offsets, diameter, summary
        diameter *= 0.9
        if diameter < 0.4:
            raise ValueError("Too many coincident points for this width")


def make_figure(design, units, is_log, use_tech):
    groups = design["groups"]
    stats = {g: group_stats(units[g].values(), design["error_bar"], is_log) for g in groups}
    limits, ticks, labels = axis_scale(stats, is_log)
    fig, ax = plt.subplots(figsize=(design["width_cm"]/2.54, 7.95/2.54), dpi=144)
    ax.set_xlim(-0.5, len(groups)-0.5)
    if is_log:
        ax.set_yscale("log")
        ax.yaxis.set_minor_locator(NullLocator())
    ax.set_yticks(ticks, labels)
    ax.set_ylim(*limits)
    counts = [f"n = {stats[g]['n']}" for g in groups]
    pitch = layout(fig, ax, groups, counts, design["y_label"], labels)
    points, diameter, summary = swarm(ax, units, pitch, is_log)

    if design["paired"] and len(groups) > 1:
        for unit in units[groups[0]]:
            xs, ys = zip(*(points[g][unit] for g in groups))
            ax.plot(xs, ys, color="#9baab3", lw=0.6, zorder=1, gid=f"pair-{quote(unit, safe='')}")

    for i, g in enumerate(groups):
        for unit in units[g]:
            x, y = points[g][unit]
            edge = min(0.35, diameter*0.1)
            ax.plot([x], [y], marker="o", ms=diameter-edge, mec="#074361",
                    mew=edge, mfc="#2985a9", ls="none", zorder=3, gid=f"pts-{i}-{quote(unit, safe='')}")
        s = stats[g]
        if s["err"] is not None:
            # Subtracting (center - lo) from center can round a positive lo to zero.
            ax.plot([i, i], [s["lo"], s["hi"]], color="#192731", lw=0.9,
                    solid_capstyle="round", zorder=4, gid=f"err-{i}")
        if s["n"]:
            edge = min(0.95, summary*0.2)
            ax.plot([i], [s["center"]], marker="s", ms=summary-edge, mew=edge,
                    mfc="none", mec="#a13610", ls="none", zorder=5, gid=f"mean-{i}")
    return fig, groups, stats


def build_caption(design, groups, stats, is_log, use_tech):
    unit = design["unit_name"]
    center = "geometric mean" if is_log else "arithmetic mean"
    error = ERRORS[design["error_bar"]]
    details = {"SD": "sample standard deviation, divisor n − 1 for the variance",
               "SEM": "standard error of the mean",
               "95% CI": "two-sided Student's t interval with n − 1 degrees of freedom"}
    parts = [
        f"Each blue point represents one biological individual. The sample size n counts independent {unit} per group.",
        "Sample sizes: " + ", ".join(f"{g} n = {stats[g]['n']}" for g in groups) + ".",
    ]
    if is_log:
        parts.append("Positive raw measurements were log10-transformed before averaging and statistical analysis.")
    if use_tech:
        parts.append("Available technical replicates were averaged within each biological individual and group"
                     + (" on the log10 scale." if is_log else "."))
    if design["paired"]:
        if len(groups) > 1:
            parts.append("Lines connect paired measurements from the same individual across adjacent groups.")
        parts.append("Individuals missing data in any target group were excluded entirely.")
    parts.append(f"Open squares indicate the {center}. Vertical error bars represent {error} ({details[error]}).")
    if is_log:
        parts.append("Points, means and interval endpoints were back-transformed to original units on a log10 y-axis.")
    if any(s["n"] < 2 for s in stats.values()):
        parts.append("No error is estimated for fewer than two units. Empty groups have no summary marker.")
    if any(s["err"] == 0 for s in stats.values()):
        parts.append("Zero-width intervals coincide with the mean.")
    return " ".join(parts) + "\n"


def make_plot(csv_path, design_path, out_dir):
    design = load_design(design_path)
    units, is_log, tech = aggregate(load_rows(csv_path, design), design)
    setup_rc()
    fig, groups, stats = make_figure(design, units, is_log, tech)
    out = Path(out_dir)
    try:
        out.mkdir(exist_ok=True, parents=True)
        fig.savefig(out/"figure.svg", metadata={"Date": None})
        fig.savefig(out/"figure.png", dpi=600)
        (out/"caption.txt").write_text(build_caption(design, groups, stats, is_log, tech),
                                       encoding="utf-8", newline="\n")
    finally:
        plt.close(fig)
    return {"groups": {g: stats[g]["n"] for g in groups},
            "scale": design["scale"], "paired": design["paired"]}


def main(argv):
    if len(argv) != 3:
        print("usage: python -X utf8 make_plot.py <raw.csv> <design.json> <output_dir>",
              file=sys.stderr)
        return 2
    try:
        info = make_plot(*argv)
    except (OSError, ValueError, csv.Error, OverflowError) as exc:
        print(f"make_plot: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(info, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
