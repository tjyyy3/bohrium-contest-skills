"""Recover local reference positions from drawing primitives, never from filenames."""
import re
from statistics import median

from .geometry import apply, inverse_delta, mul, scalar, transform
from .svg import size
from .spacing import bounds


def panel_boxes(page, paths, scales, data):
    """Prefer a data clip; accept an explicit L-shaped axis frame as a fallback."""
    boxes = {}
    for p, scale in scales.items():
        if not scale:
            continue
        s, b = scale
        left, right = (s*t+b for t in data["panels"][p]["x_range"])
        for key, lines in paths.items():
            if not key.startswith("curve-"+p) or not lines:
                continue
            node = lines[0].node
            while node is not None and not node.get("clip-path"):
                node = node.getparent()
            if node is None:
                continue
            ref = re.fullmatch(r"url\(\s*#([^) ]+)\s*\)", node.get("clip-path"))
            if not ref or ref[1] not in page.ids:
                continue
            clip = page.ids[ref[1]]
            rect = next(clip.iter("{*}rect"), None)
            if rect is None or clip.get("clipPathUnits") == "objectBoundingBox":
                continue
            frame = mul(mul(page.frame(node), transform(clip.get("transform", ""))),
                        transform(rect.get("transform", "")))
            x, y, w, h = (scalar(rect.get(k)) for k in ("x","y","width","height"))
            a, t = apply(frame,x,y)
            u, v = apply(frame,x+w,y+h)
            if abs(a-left) < .1 and abs(u-right) < .1 and v > t:
                boxes[p] = (a,t,u,v)
                break
        if p in boxes:
            continue
        group = next((page.ids[g] for g in paths if g.startswith("curve-"+p)), None)
        if group is None:
            continue
        guesses = []
        root = group.getroottree().getroot()
        for e in root.iter("{*}path", "{*}polyline"):
            if len(e.get("d", e.get("points", ""))) > 256:
                continue
            for line in page.strokes(e):
                if len(line.vertices) != 3:
                    continue
                (x,t),(a,v),(u,y) = line.vertices
                if (abs(x-left)+abs(a-left)+abs(u-right)+abs(y-v) < .08 and v-t > 10):
                    guesses.append((a,t,u,v))
        pts = [y for k,lines in paths.items() if k.startswith("curve-"+p)
               for line in lines for _,y in line.vertices]
        fits = [r for r in guesses if pts and r[1] <= min(pts) and max(pts) <= r[3]]
        if len(fits) == 1:
            boxes[p] = fits[0]
    return boxes


def align_frame(boxes, positions, texts, page, move):
    """Use the opposite panel's margins only when its own anchor is plausible."""
    for p, (l,t,r,b) in boxes.items():
        other = "b" if p == "a" else "a"
        if other not in boxes:
            continue
        a,z,u,v = boxes[other]
        for prefix in ("panel-", "xlabel-", "ylabel-"):
            gid = prefix+p
            if gid not in positions or prefix+other not in positions:
                continue
            x,y = positions[gid]
            ox,oy = positions[prefix+other]
            font = (size(texts[gid]) or 7)*page.font_scale(texts[gid])
            if prefix == "panel-":
                if not (-3*font < ox-a < font and -2*font < oy-z < font):
                    continue
                tx,ty = l+(ox-a),t+(oy-z)
                offx = abs(x-tx) > font and (x < 0 or x > l+font or x < l-3*font)
                offy = abs(y-ty) > font and not t-2*font < y < t+font
            elif prefix == "xlabel-":
                if not (0 < oy-v < 5*font and abs(ox-(a+u)/2) < font):
                    continue
                tx,ty = (l+r)/2,b+(oy-v)
                offx = abs(x-tx) > 1.25*font
                offy = abs(y-ty) > font and (y < b+font or y > b+4*font)
            else:
                if not (-4*font < ox-a < 0 and abs(oy-(z+v)/2) < font):
                    continue
                tx,ty = l+(ox-a),(t+b)/2
                offx = abs(x-tx) > font and (x > l or x < 0 or x < l-3*font)
                offy = abs(y-ty) > 1.25*font
            if offx or offy:
                move(gid, tx if offx else x, ty if offy else y, "文字偏离所属分图的对应位置")


def align_cards(page, paths, positions, scales, data, texts, move):
    if not scales["a"]:
        return
    s, b = scales["a"]
    left,right = (s*x+b for x in data["panels"]["a"]["x_range"])
    for i,sample in enumerate(data["samples"],1):
        gid = f"card-{i}"
        if not sample.get("card") or gid not in positions:
            continue
        pts = [p for line in paths.get(f"sticks-{i}",[]) for p in line.points]
        if not pts:
            continue
        x,y = positions[gid]
        top = min(y0 for _,y0 in pts)
        bottom = max(y0 for _,y0 in pts)
        tx = left + (right-left)*.01
        ty = top-2
        # Side captions can be valid. Move only when the card is detached,
        # crosses a stick, or its left anchor is outside the plotting frame.
        l,t,r,z = bounds(page, texts[gid], x, y)
        offx = l < -.06 or r > page.width+.06
        offy = y < top-16 or y > bottom+2 or (
            y > top+.05 and any(l <= u <= r and v <= z and bottom >= t for u,v in pts))
        if offx or offy:
            move(gid, tx if offx else x, ty if offy else y, "卡片名脱离对应参考竖线区域或压线")


def align_legend(page, paths, positions, texts, move, mark):
    """Infer which end of a broken pair moved from independent, well-aligned rows."""
    rows = {}
    for gid, lines in paths.items():
        label = gid.replace("leghandle","legend")
        if not gid.startswith("leghandle-") or not lines or label not in positions:
            continue
        x,y = max(lines[0].points)
        u,v = positions[label]
        font = (size(texts[label]) or 7)*page.font_scale(texts[label])
        rows[int(gid.split("-")[1])] = gid,label,x,y,u,v,font
    for i,(gid,label,x,y,u,v,font) in rows.items():
        peers = [(c-a,d-b) for j,(_,_,a,b,c,d,f) in rows.items()
                 if j != i and (abs(c-u)<.6 or abs(a-x)<.6)
                 and abs(c-a-.8*f)<1.2 and abs(d-b-.35*f)<1]
        aligned = .1*font < u-x <= 2*font and abs(v-y-.35*font) <= .55*font
        if aligned and (len(peers) < 2 or (
                abs(u-x-median(g[0] for g in peers)) < .45*font and
                abs(v-y-median(g[1] for g in peers)) < .4*font)):
            continue
        trusted = [(j,a,b,c,d) for j,(_,_,a,b,c,d,f) in rows.items()
                   if j != i and 0 < c-a <= 2*f and abs(d-b-.35*f) <= .35*f]
        dx = median(c-a for j,a,b,c,d in trusted) if trusted else .8*font
        dy = median(d-b for j,a,b,c,d in trusted) if trusted else .35*font
        line_bad = False
        # With a single row there is no grid vote. An isolated translation
        # explains the error if removing just that shift restores the pair.
        node = paths[gid][0].node
        while node is not None:
            m = transform(node.get("transform", ""))
            if m[:4] == (1,0,0,1) and m[4:] != (0,0):
                a,b,c,d = page.frame(node.getparent())[:4]
                sx,sy = a*m[4]+c*m[5], b*m[4]+d*m[5]
                if abs(x-sx+dx-u) < 1 and abs(y-sy+dy-v) < 1:
                    line_bad = True
                    dx,dy = u-(x-sx), v-(y-sy)
                    break
            if node is page.ids[gid]:
                break
            node = node.getparent()
        same_col = [(j,a,b,c,d) for j,a,b,c,d in trusted if abs(a-x)<.6 or abs(u-c)<.6]
        if same_col:
            cx = median(a for j,a,b,c,d in same_col)
            if abs(x-cx) > 2 and abs(u-dx-cx) < .6:
                line_bad = True
            if any(abs(x-a)<.3 and abs(y-b)<.3 and abs(v-d)>font*.75
                   for j,a,b,c,d in same_col):
                line_bad = True
            if len(same_col) >= 2:
                slopes = [(b-d)/(j-k) for j,_,b,_,_ in same_col
                          for k,_,d,_,_ in same_col if j>k]
                step = median(slopes)
                predicted = median(b+(i-j)*step for j,_,b,_,_ in same_col)
                if (step > .7*font and max(slopes)-min(slopes)<.6 and
                        abs(predicted+dy-v)<1 and abs(predicted-y)>1):
                    line_bad = True
            elif any((y-b)*(i-j) <= 0 and (v-d)*(i-j) > 0 for j,_,b,_,d in same_col):
                line_bad = True
        if line_bad:
            group = page.ids[gid]
            tx,ty = inverse_delta(page.frame(group.getparent()),u-dx-x,v-dy-y)
            group.set("transform",(f"translate({tx:.9g} {ty:.9g}) "+group.get("transform","")).strip())
            paths[gid] = page.strokes(group)
            mark(gid,group,"图例线段偏离同列文字行或与其他线段重合",
                 f"按同列图例对齐，线段末端移至 ({u-dx:.3f}, {v-dy:.3f}) pt")
        else:
            move(label,x+dx,y+dy,"图例文字偏离对应线段")
