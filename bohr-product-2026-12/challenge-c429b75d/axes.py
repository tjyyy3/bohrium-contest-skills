"""Geometry in pixel-centre coordinates. Tick anchors override frame limits."""
import sys
sys.dont_write_bytecode = True
import math
import re
import numpy as np


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return edges.reshape(-1, 2)


def bands(mask, threshold):
    levels = mask.mean(axis=1)
    return [int(round(np.average(np.arange(i, j), weights=levels[i:j])))
            for i, j in runs(levels > threshold)]


def spines(mask, reverse):
    # Look for sustained strokes. Allow holes at intersections with data.
    h, w = mask.shape
    candidates = []
    for i, j in runs(mask.mean(axis=1) > .22):
        row = mask[i:j].mean(axis=1)
        k = i + int(np.argmax(row))
        q = np.flatnonzero(mask[k])
        for part in np.split(q, np.where(np.diff(q) > max(6, w // 28))[0] + 1):
            if part.size < w * .20:
                continue
            level = np.average(np.arange(i, j), weights=row)
            span = part[-1]-part[0]+1
            score = (.82*span+.18*part.size) * (1 + .30 * (level/h if reverse else 1-level/h))
            candidates.append((score, level, part[0], part[-1]))
    return sorted(candidates, reverse=True)


def frame(rgb, meta):
    h, w = rgb.shape[:2]
    dark = (rgb.max(2) < 150) & (np.ptp(rgb, axis=2) < 50)
    box = meta.get("plot_box", meta.get("plot_bbox", meta.get("bbox")))
    if isinstance(box, dict):
        box = [box[k] for k in ("left", "top", "right", "bottom")]
    if box is None:
        for mask in (dark, rgb.max(2) < 205):
            hs, vs = spines(mask, True), spines(mask.T, False)
            if hs and vs:
                break
        if not hs or not vs:
            raise ValueError("No orthogonal spines. Supply plot_box=[left,top,right,bottom].")
        _, b, x0, r = hs[0]
        _, l, t, y1 = vs[0]
        # Snap to opposite spines where present, ignoring projecting ticks.
        for _, y, start, end in hs[1:]:
            if abs(y-t) < max(9, h*.025) and start <= l+5 and end >= r-12:
                t = y
                break
        for _, x, start, end in vs[1:]:
            if abs(x-r) < max(9, w*.025) and start <= t+5 and end >= b-12:
                r = x
                break
        box = [l, t, r, b]
    l, t, r, b = map(float, box)
    if not (0 <= l < r <= w and 0 <= t < b <= h):
        raise ValueError(f"Invalid frame {box}")
    return (l, t, min(w-1., r), min(h-1., b)), dark


def number(x):
    if isinstance(x, (float, int)):
        return float(x)
    s = str(x).strip().replace("−", "-").replace(",", "").replace("^{", "^").replace("}", "")
    if s.startswith("10^"):
        return 10 ** float(s[3:])
    return float(s.rstrip("%"))


def tick_marks(mask, start, end, spine, sign):
    # The first rows outside the frame often contain an antialiased spine.
    idx = int(round(spine)) + sign*np.arange(2, 7)
    rows = mask[idx[(idx >= 0) & (idx < len(mask))]]
    if not len(rows):
        return []
    marks = []
    for i, j in runs(rows.sum(0) >= min(2, len(rows))):
        x = (i+j-1)/2
        if j-i <= 5 and min(start,end)-2 <= x <= max(start,end)+2:
            marks.append(x)
    return sorted(marks, reverse=start>end)


def match_ticks(values, marks, start, end):
    n = len(values)
    if n < 3 or not n <= len(marks) <= 100:
        return
    u = (values-values[0])/(values[-1]-values[0])
    best = None
    for i, x in enumerate(marks[:len(marks)-n+1]):
        for y in marks[i+n-1:]:
            span = abs((y-x)/(end-start))
            if span < .53:
                continue
            pred = x+u*(y-x)
            dist = np.abs(pred[:, None]-marks)
            selected = np.argmin(dist, axis=1)
            err = dist.min(1).max()
            if len(set(selected)) == n and err <= 1.7:
                score = err + 2*(1-span)
                if best is None or score < best[0]:
                    best = score, np.array(marks)[selected]
    if best:
        return best[1]


class Axis:
    def __init__(self, meta, key, box, dark):
        x = key == "x"
        l, t, r, b = box
        start, end = (l,r) if x else (b,t)
        opts = meta.get(key+"_axis", meta.get("axes", {}).get(key, meta.get(key, {})))
        if isinstance(opts, str):
            opts = {"scale": opts}
        def field(name, default=None):
            return opts.get(name, meta.get(key+"_"+name, default))

        self.label = str(field("label", field("name", field("title", ""))))
        scale = str(field("scale", field("type", "linear"))).lower()
        self.log = "log" in scale or "对数" in scale
        fraction = bool(re.search("frac|ratio|relative|height|norm|比例|相对", scale))
        ticks = field("ticks", field("tick_values", [])) or []
        if isinstance(ticks, dict):
            ticks = [{"value": k, "pixel": v} for k,v in ticks.items()]
        pixels = field("tick_pixels")
        labels = field("tick_labels")
        if ticks and isinstance(ticks[0], dict):
            pixels = [z.get("pixel", z.get("px")) for z in ticks]
            if None in pixels:
                pixels = None
            labels = [z.get("label",z.get("value")) for z in ticks]
            ticks = [z.get("value",z.get("label")) for z in ticks]
        limits = field("range", field("limits", field("lim")))
        if limits is None and field("min") is not None:
            limits = [field("min"),field("max")]
        if fraction and limits is None:
            limits = [0,1]
        if not ticks and limits is not None:
            ticks = limits
        if len(ticks) < 2 and limits is None:
            raise ValueError(f"Supply {key}_axis ticks or range")
        self.ticks = list(zip(map(number,ticks), map(str,labels or ticks), strict=True))
        data = np.array([v for v,_ in self.ticks])
        if not np.isfinite(data).all() or (self.log and np.min(data)<=0):
            raise ValueError("Check tick values and log domain")
        u = np.log10(data) if self.log else data
        self.method = "explicit ticks"
        if pixels is None and limits is None:
            order = np.argsort(u)
            u = u[order]
            for side in (1,-1):
                marks = tick_marks(dark if x else dark.T, start,end,b if x else l,side if x else -side)
                pixels = match_ticks(u,marks,start,end)
                if pixels is not None:
                    self.method = "detected ticks"
                    break
        if pixels is None:
            self.method = "frame range" if limits is not None else "outer ticks at frame"
            if limits is not None:
                u = np.array(list(map(number,limits)))
                if self.log:
                    u = np.log10(u)
            else:
                u = u[[0,-1]]
            pixels = [start,end]
        px = np.asarray(pixels,float)
        if len(u)<2 or len(px)!=len(u) or not np.ptp(u) or not np.ptp(px):
            raise ValueError("Need two distinct calibration pairs")
        slope, intercept = np.polyfit(u,px,1)
        if not np.isfinite([slope,intercept]).all() or abs(slope)<1e-30:
            raise ValueError("Invalid calibration")
        self.slope, self.intercept = float(slope), float(intercept)
        self.error = float(np.max(np.abs(self.slope*u+self.intercept-px)))
        if self.error > 2.5:
            raise ValueError(f"Inconsistent {key} ticks ({self.error:.2f} px); check scale")
        self.limits = [self.value(start),self.value(end)]

    def value(self, pixel):
        v = (pixel-self.intercept)/self.slope
        return float(10**v if self.log else v)

    def pixel(self, v):
        return self.slope*(math.log10(v) if self.log else v)+self.intercept
