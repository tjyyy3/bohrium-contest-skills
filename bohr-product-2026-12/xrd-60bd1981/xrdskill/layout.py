"""Coordinate checks for untransformed Matplotlib XRD paths and labels."""
import re

from .svg import prop, put, read_label, set_label, size

NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def points(node):
    if node.get("transform"):
        return []
    if node.get("x1") is not None:
        return [(float(node.get("x" + i)), float(node.get("y" + i))) for i in "12"]
    d = node.get("d", node.get("points", ""))
    if re.search("[a-df-km-zA-DF-KN-Z]", d):
        return []
    nums = list(map(float, re.findall(NUMBER, d)))
    return list(zip(nums[::2], nums[1::2]))


def x_scale(panel, data, paths, ids):
    lo, hi = data["panels"][panel]["x_range"]
    for i, sample in enumerate(data["samples"], 1):
        gid = f"curve-{panel}{i}"
        if not paths.get(gid):
            continue
        node, xy = paths[gid][0]
        x = [v for v in sample["two_theta"] if lo <= v <= hi]
        if len(x) == len(xy) and len(x) > 1 and x[-1] > x[0]:
            slope = (xy[-1][0] - xy[0][0]) / (x[-1] - x[0])
            intercept = xy[0][0] - x[0] * slope
            if slope > 0 and all(abs(t * slope + intercept - p[0]) < .02 for t, p in zip(x, xy)):
                return slope, intercept
        clip = re.fullmatch(r"url\(#([^)]+)\)", prop(node, "clip-path", ""))
        if clip and clip[1] in ids:
            rect = ids[clip[1]].find("{*}rect")
            if rect is not None:
                slope = float(rect.get("width")) / (hi - lo)
                return slope, float(rect.get("x", "0")) - lo * slope
    return None


def position(e):
    if not re.fullmatch(r"\s*(?:rotate\([-+]?0(?:\.0+)?[ ,][^)]*\))?\s*", e.get("transform", "")):
        return None
    if all(re.fullmatch(NUMBER, e.get(k, "")) for k in "xy"):
        return float(e.get("x")), float(e.get("y"))
    return None


def align(data, root, ids, texts, mark):
    paths = {}
    for gid, group in ids.items():
        if re.fullmatch(r"curve-[ab]\d+|sticks-\d+|leghandle-\d+", gid):
            paths[gid] = [(e, points(e)) for e in group.iter("{*}path", "{*}line", "{*}polyline")]
    positions = {g: pos for g, e in texts.items() if (pos := position(e)) is not None}

    def move(gid, x, y, problem):
        old = positions[gid]
        for attr, v, prev in zip("xy", (x, y), old):
            if abs(v - prev) > .00001:
                texts[gid].set(attr, f"{v:.6f}".rstrip("0").rstrip("."))
        positions[gid] = x, y
        mark(gid, texts[gid], problem, f"文字坐标由 ({old[0]:g}, {old[1]:g}) 调至 ({x:g}, {y:g})")

    scales = {p: x_scale(p, data, paths, ids) for p in "ab"}
    for p, scale in scales.items():
        if not scale:
            continue
        slope, intercept = scale
        for gid, (x, y) in positions.items():
            if not gid.startswith("xtick-" + p):
                continue
            e = texts[gid]
            parent = ids[gid].getparent()
            if parent is not None and parent.get("id", "").startswith("xtick_"):
                tick = parent.find(".//{*}use")
                if tick is not None and tick.get("x") and abs(float(tick.get("x")) - x) > .1:
                    x = float(tick.get("x"))
                    move(gid, x, y, "刻度文字偏离刻线")
            actual = read_label(e)[0].replace("−", "-")
            value = (x - intercept) / slope
            if re.fullmatch(NUMBER, actual) and abs(float(actual) - value) * slope < .005:
                continue
            # Infer the shortest decimal within Matplotlib coordinate rounding.
            target = next((round(value, k) for k in range(7)
                           if abs(round(value, k) - value) * slope < .0001), round(value, 6))
            label = f"{target:.6f}".rstrip("0").rstrip(".")
            set_label(e, label)
            mark(gid, e, f"刻度 {actual} 与曲线坐标不符", f"按横坐标映射改为 {label}")

    view = list(map(float, root.get("viewBox", "").replace(",", " ").split()))
    if len(view) != 4:
        return
    left, top, width, height = view
    right, bottom = left + width, top + height
    guides = {}
    if scales["a"]:
        slope, intercept = scales["a"]
        lo, hi = data["panels"]["a"]["x_range"]
        for i, sample in enumerate(data["samples"], 1):
            xy = [pt for _, line in paths.get(f"curve-a{i}", []) for pt in line]
            if not xy:
                continue
            for j, peak in enumerate(sample["peaks"], 1):
                gid = f"plabel-{i}-{j}"
                if gid not in positions:
                    continue
                x = peak * slope + intercept
                nearby = [y for t, y in xy if abs(t - x) <= max(1, slope * .2)]
                if nearby:
                    guides[gid] = (x, min(nearby) - 1.6, "middle")
            gid = f"name-{i}"
            if gid in positions:
                x = intercept + slope * (hi - .01 * (hi - lo))
                end = [y for t, y in xy if t >= x - .08 * width]
                if end:
                    guides[gid] = x, min(end) - 2.5, "end"

    for gid, (x, y, anchor) in guides.items():
        e = texts[gid]
        ox, oy = positions[gid]
        if prop(e, "text-anchor", "start") != anchor:
            put(e, "text-anchor", anchor)
            mark(gid, e, "文字对齐方式与模板不符", f"改为 {anchor}")
        is_peak = gid.startswith("plabel-")
        off_x = abs(x - ox) > (.12 if is_peak else .025 * width)
        off_y = oy > y + 1.45 or oy < y - (size(e) or 7) * 1.5
        if off_x or off_y:
            move(gid, x if off_x else ox, y if off_y else oy,
                 "标签偏离指定峰顶" if is_peak else "样品名偏离曲线右端上方")

    # The legend line segment identifies its row independently of its text.
    rows = {}
    for gid, lines in paths.items():
        if gid.startswith("leghandle-") and lines and lines[0][1]:
            line = lines[0][1]
            rows[gid.replace("leghandle", "legend")] = max(x for x, _ in line), line[0][1]
    for gid, (end, line_y) in rows.items():
        if gid in positions:
            x, y = positions[gid]
            font = size(texts[gid]) or 7
            if x < end or x > end + 2 * font or abs(y - line_y - .35 * font) > .55 * font:
                move(gid, end + .8 * font, line_y + .35 * font, "图例文字偏离对应线段")

    avoid_collisions(positions, texts, paths, (left, top, right, bottom), move)


def avoid_collisions(positions, texts, paths, bounds, move):
    """Conservative ink boxes for the template's horizontal labels."""
    try:
        import pymupdf as mu
    except ImportError:
        import fitz as mu
    left, top, right, bottom = bounds
    boxes = {}
    for gid, (x, y) in positions.items():
        e = texts[gid]
        font = size(e) or 7
        width = mu.get_text_length(read_label(e)[0], fontsize=font)
        offset = {"end": 1, "middle": .5}.get(prop(e, "text-anchor"), 0)
        start = x - offset * width
        boxes[gid] = start, y - .72 * font, start + width, y + .12 * font
    segments = [(x, y, u, v) if x <= u else (u, v, x, y)
                for lines in paths.values() for _, line in lines
                for (x, y), (u, v) in zip(line, line[1:])]

    def blocked(gid, box):
        l, t, r, b = box
        if l < left - .05 or t < top - .05 or r > right + .05 or b > bottom + .05:
            return "文字超出画布"
        for other, (x, y, u, v) in boxes.items():
            if other != gid and x < r - .25 and y < b - .25 and u > l + .25 and v > t + .25:
                return f"文字与 {other} 重叠"
        for x, y, u, v in segments:
            if x > r or u < l or min(y, v) > b or max(y, v) < t:
                continue
            if x == u:
                return "文字压线"
            # Clip each segment to the text's horizontal extent before checking y.
            slope = (v - y) / (u - x)
            a = y + slope * (max(l, x) - x)
            z = y + slope * (min(r, u) - x)
            if min(a, z) <= b and max(a, z) >= t:
                return "文字压线"
        return None

    # Keep tick and peak x coordinates fixed. Move a free annotation first.
    for gid in sorted(boxes, key=lambda k: not k.startswith(("card-", "name-", "legend-"))):
        l, t, r, b = boxes[gid]
        problem = blocked(gid, boxes[gid])
        if not problem:
            continue
        x, y = positions[gid]
        dx = max(left - l, min(0, right - r))
        dy = max(top - t, min(0, bottom - b))
        for delta in [0] + [sign * step for step in range(1, 41) for sign in (-1, 1)]:
            shift = dy + delta * .5
            if gid.startswith("plabel-") and shift > 0:
                continue
            candidate = l + dx, t + shift, r + dx, b + shift
            if not blocked(gid, candidate):
                move(gid, x + dx, y + shift, problem)
                boxes[gid] = candidate
                break
