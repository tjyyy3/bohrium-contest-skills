"""Data registration and annotation placement for the two XRD panels."""
import re
from statistics import median

from .geometry import NUMBER, axis_scale, inverse_delta, scalar
from .svg import prop, put, read_label, set_label, size
from .spacing import separate


def tick_mark(page, gid):
    """A physical mark can distinguish a shifted number from a wrong number."""
    group = page.ids[gid]
    for ancestor in (group, *list(group.iterancestors())[:3]):
        if ancestor is not group and not ancestor.get("id", "").startswith("xtick_"):
            if any(e.get("id", "").startswith("xtick-") and e is not group
                   for e in ancestor.iter("{*}g")):
                break
            if ancestor.tag.endswith("svg"):
                break
        pts = []
        for e in ancestor.iter("{*}use"):
            try:
                pts.append(page.position(e))
            except ValueError:
                continue
        if len(pts) == 1:
            return pts[0]
        if len(pts) > 1:
            return None
        for line in page.strokes(ancestor):
            if len(line.vertices) == 2:
                (x, y), (u, v) = line.vertices
                if abs(x-u) < .1 and .3 < abs(v-y) < 10:
                    pts.append((x, min(y, v)))
        if len(pts) == 1:
            return pts[0]
    return None


def ticks(panel, scale, page, positions, texts, mark, move):
    keys = [g for g in positions if g.startswith("xtick-" + panel)]
    if not keys:
        return
    marks = {g: tick_mark(page, g) for g in keys}
    base = median(positions[g][1] for g in keys)
    gaps = [positions[g][1] - m[1] for g, m in marks.items()
            if m and 4 < positions[g][1] - m[1] < 19]
    for gid in keys:
        e = texts[gid]
        ox, oy = positions[gid]
        x, y = ox, oy
        if marks[gid]:
            u, v = marks[gid]
            if abs(u-x) > .16:
                x = u
            if gaps and abs(oy - v - median(gaps)) > 1:
                y = v + median(gaps)
        if len(keys) >= 3 and abs(y-base) > 2 and (not marks[gid] or not gaps):
            y = base
        if (x, y) != (ox, oy):
            move(gid, x, y, "刻度数字偏离刻线或同排基线")
        if not scale:
            continue
        slope, offset = scale
        word = read_label(e)[0]
        actual = word.replace("−", "-").strip()
        value = (x - offset) / slope
        if re.fullmatch(NUMBER, actual) and abs(float(actual)-value)*slope <= .025:
            continue
        if not marks[gid] and re.fullmatch(NUMBER, actual):
            # No separate mark. A single displaced label must not define a new tick grid.
            adjacent = sorted((int(k[7:]), positions[k][0]) for k in keys if k != gid)
            pairs = [(v-u)/(j-i) for (i,u), (j,v) in zip(adjacent, adjacent[1:]) if i != j]
            if len(pairs) >= 2 and max(pairs)-min(pairs) < .05:
                idx, origin = adjacent[0]
                inferred = origin + (int(gid[7:])-idx) * median(pairs)
                if abs(inferred - (float(actual)*slope+offset)) < .05 and abs(x-inferred) > .16:
                    move(gid, inferred, y, "刻度文字偏离等距刻度位置")
                    continue
        target = next((round(value, k) for k in range(7)
                       if abs(round(value, k)-value)*slope < .002), round(value, 6))
        label = f"{target or 0:.6f}".rstrip("0").rstrip(".")
        if label != word:
            set_label(e, label)
            mark(gid, e, f"刻度 {word!r} 与角度映射不符", f"按实际位置改为 {label}")


def align(data, page, texts, mark, changed):
    paths = {}
    for gid, group in page.ids.items():
        if re.fullmatch(r"curve-[ab]\d+|sticks-\d+|leghandle-\d+", gid):
            paths[gid] = page.strokes(group)
    positions = {}
    for gid, e in texts.items():
        try:
            positions[gid] = page.position(e)
        except ValueError as exc:
            page.notes.append(f"{gid}: {exc}")

    def move(gid, x, y, problem):
        node = texts[gid]
        ox, oy = positions[gid]
        dx, dy = inverse_delta(page.frame(node), x-ox, y-oy)
        if max(abs(dx), abs(dy)) < 1e-6:
            return
        for key, delta in (("x", dx), ("y", dy)):
            if abs(delta) > 1e-7:
                v = scalar(node.get(key)) + delta
                node.set(key, f"{v:.7f}".rstrip("0").rstrip("."))
        positions[gid] = page.position(node)
        mark(gid, node, problem, f"画布位置从 ({ox:.3f}, {oy:.3f}) 调至 ({x:.3f}, {y:.3f}) pt")

    scales = {p: axis_scale(p, data, paths, page) for p in "ab"}
    for p in "ab":
        ticks(p, scales[p], page, positions, texts, mark, move)
    guides = {}
    if scales["a"]:
        slope, offset = scales["a"]
        lo, hi = data["panels"]["a"]["x_range"]
        span = slope * (hi-lo)
        for i, sample in enumerate(data["samples"], 1):
            xy = [pt for line in paths.get(f"curve-a{i}", []) for pt in line.points]
            if not xy:
                continue
            for j, peak in enumerate(sample["peaks"], 1):
                gid = f"plabel-{i}-{j}"
                if gid not in positions or not lo <= peak <= hi:
                    continue
                x = peak*slope + offset
                nearby = [y for t, y in xy if abs(t-x) <= max(.8, .23*slope)]
                if nearby:
                    guides[gid] = x, min(nearby), "middle"
            gid = f"name-{i}"
            if gid in positions:
                x = offset + slope*hi - .01*span
                end = [y for t, y in xy if x - min(16, .065*span) <= t <= x + .011*span]
                if end:
                    guides[gid] = x, min(end), "end"

    for gid, (x, peak_y, anchor) in guides.items():
        e = texts[gid]
        ox, oy = positions[gid]
        if prop(e, "text-anchor", "start") != anchor:
            put(e, "text-anchor", anchor)
            mark(gid, e, "文字与模板对齐方式不符", f"改为 {anchor}")
        peak = gid.startswith("plabel-")
        y = peak_y - (1.6 if peak else 2.5)
        font = (size(e) or 7) * page.font_scale(e)
        off_x = abs(x-ox) > (.16 if peak else max(3, .022*span))
        off_y = oy >= peak_y - .2 or oy < y - 1.5*font
        if off_x or off_y:
            move(gid, x if off_x else ox, y if off_y else oy,
                 "峰标偏离所属峰顶" if peak else "样品名偏离曲线右端上方")

    # If two handles coincide but the texts occupy distinct rows, the displaced
    # handle is identifiable by its peer. Keep all curve and stick transforms.
    rows = {}
    for gid, lines in paths.items():
        label = gid.replace("leghandle", "legend")
        if gid.startswith("leghandle-") and lines and label in positions:
            rows[gid] = max(lines[0].points), positions[label]
    for gid, ((x, y), (tx, ty)) in rows.items():
        if abs(ty-y-2.45) < 4:
            continue
        for other, ((u, v), (ox, oy)) in rows.items():
            if (other == gid or abs(y-v) > .25 or abs(x-u) > .25 or
                    abs(tx-ox) > .5 or abs(oy-v-2.45) > 1 or abs(ty-oy) < 6):
                continue
            group = page.ids[gid]
            dx, dy = inverse_delta(page.frame(group.getparent()), 0, ty-oy)
            group.set("transform", (f"translate({dx:.8g} {dy:.8g}) " + group.get("transform", "")).strip())
            paths[gid] = page.strokes(group)
            mark(gid, group, f"图例线段与 {other} 重合", "按文字行距与同列线段对齐")
            break

    for gid, lines in paths.items():
        if not gid.startswith("leghandle-") or not lines:
            continue
        label = gid.replace("leghandle", "legend")
        if label not in positions:
            continue
        end, line_y = max(lines[0].points)
        x, y = positions[label]
        font = (size(texts[label]) or 7) * page.font_scale(texts[label])
        if x < end or x > end + 2*font or abs(y-line_y-.35*font) > .55*font:
            move(label, end + .8*font, line_y + .35*font, "图例文字偏离对应线段")

    separate(page, positions, texts, paths, move, changed)
