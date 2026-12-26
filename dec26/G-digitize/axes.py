"""Geometry in pixel-centre coordinates. Tick anchors override frame limits."""
import math
import re
import numpy as np


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return edges.reshape(-1, 2)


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
    box = pick(meta, "plot_box", "plot_bbox", "plot_area", "axes_box", "bbox", "plot_rect")
    if isinstance(box, dict):
        box = rectangle(box)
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
    if not (0 <= l < r <= w and 0 <= t < b <= h and r-l>3 and b-t>3):
        raise ValueError(f"Invalid frame {box}")
    return (l, t, min(w-1., r), min(h-1., b)), dark


def pick(mapping, *names, default=None):
    """Read snake_case, camelCase and hyphenated JSON keys."""
    if not isinstance(mapping, dict):
        return default
    def key(s):
        return re.sub(r"[_\s-]", "", s).lower()
    table = {key(k): v for k,v in mapping.items() if v is not None}
    return next((table[key(n)] for n in names if key(n) in table), default)


def rectangle(raw):
    if isinstance(raw, dict):
        if "width" in raw:
            x,y = raw["x"],raw["y"]
            raw = [x,y,x+raw["width"],y+raw["height"]]
        else:
            raw = [pick(raw,k,v) for k,v in zip(("left","top","right","bottom"),("x0","y0","x1","y1"))]
    if len(raw)!=4 or any(a is None for a in raw):
        raise ValueError("Expected rectangle [left, top, right, bottom]")
    l,t,r,b = map(float,raw)
    if not (l<r and t<b and np.isfinite((l,t,r,b)).all()):
        raise ValueError("Invalid rectangle")
    return [l,t,r,b]


def number(x):
    s = str(x).strip().replace("−","-").replace(",","").replace(" ","").strip("$")
    s = s.replace("^{","^").replace("}","").replace("**","^").replace("×","*")
    s = re.sub(r'10([⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+)', lambda m:"10^"+m[1].translate(
        str.maketrans("⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹","-+0123456789")),s)
    s = s.rstrip("%％")
    if "10^" in s:
        a,e = s.split("10^")
        z = float(a.rstrip("*x") or "1") * 10.0**float(e)
    else:
        z = float(s)
    if not math.isfinite(z):
        raise ValueError(f"Nonfinite calibration {x}")
    return z


def tick_marks(mask,start,end,spine,sign):
    # Retain lengths: regular subsets of log minor ticks also fit a straight line.
    idx = int(round(spine))+sign*np.arange(2,12)
    rows = mask[idx[(idx>=0)&(idx<len(mask))]]
    if not len(rows):
        return []
    depth = rows.sum(0)
    marks = []
    for i,j in runs(depth>=min(2,len(rows))):
        x = (i+j-1)/2
        if j-i<=6 and min(start,end)-2<=x<=max(start,end)+2:
            marks.append((x,int(depth[i:j].max())))
    return sorted(marks,reverse=start>end)


def match_ticks(values,marks,start,end):
    n = len(values)
    if n<2 or not n<=len(marks)<=120:
        return None
    u = (values-values[0])/(values[-1]-values[0])
    pos,depth = np.array(marks).T
    best = None
    for d in sorted(set(depth),reverse=True):
        p = pos[depth>=d]
        if len(p)<n or (n==2 and len(p)!=2):
            continue
        if len(p)==n:
            candidates = [(p[0],p[-1])]
        else:
            candidates = [(a,b) for i,a in enumerate(p[:len(p)-n+1]) for b in p[i+n-1:]]
        for x,y in candidates:
            span = abs((y-x)/(end-start))
            if span<.25 and len(p)>n:
                continue
            dist = abs(x+u[:,None]*(y-x)-p)
            idx = dist.argmin(1)
            err = float(dist.min(1).max())
            if len(set(idx))==n and err<=max(1.8,abs(end-start)*.001):
                score = err + .7*(1-span) + (0 if len(p)==n else .75) - .32*min(d,6)
                if best is None or score<best[0]:
                    best = score,p[idx]
        if best is not None and len(p)==n:
            break
    return None if best is None else best[1]


class Axis:
    def __init__(self,meta,key,box,dark,notes):
        horizontal = key=="x"
        l,t,r,b = box
        start,end = (l,r) if horizontal else (b,t)
        axes = pick(meta,"axes","axis","coordinates",default={})
        opts = pick(meta,key+"_axis",key,default=pick(axes,key,key+"_axis",default={}))
        if isinstance(opts,str):
            opts = {"scale":opts} if re.search("log|linear|height|frac|relative|对数|比例|线性",opts,re.I) else {"label":opts}
        if isinstance(opts,list):
            opts = {"ticks":opts}
        if not isinstance(opts,dict):
            raise ValueError(f"Invalid {key}_axis")
        def field(*names,default=None):
            v = pick(opts,*names)
            if v is not None:
                return v
            for src in (meta,axes):
                v = pick(src,*(f"{prefix}_{name}" for prefix in (key,key+"_axis") for name in names))
                if v is not None:
                    return v
                for name in names:
                    v = pick(pick(src,name),key)
                    if v is not None:
                        return v
            return default

        label = str(field("label","name","title",default="")).strip()
        unit = str(field("unit","units","unit_label",default="")).strip()
        self.unit = unit
        if unit and not re.search(r"(?<!\w)"+re.escape(unit)+r"(?!\w)",label):
            label = (label+" "+(unit if unit[0] in "([" else f"({unit})")).strip()
        self.label = label
        if not label:
            notes.append(f"{key}: no axis label supplied")
        scale = str(field("scale","type","mode","scale_type","transform","axis_type",default="linear")).lower()
        self.log = "log" in scale or "对数" in scale
        fraction = bool(re.search("frac|ratio|relative|height|norm|比例|相对|percent|百分",scale))
        if self.log and fraction or horizontal and (self.log or fraction):
            raise ValueError(f"Unsupported axis scale {key}: {scale}")
        if not self.log and not fraction and not re.search("lin|number|value|numeric|线性|普通|absolute",scale):
            raise ValueError(f"Unknown {key} scale {scale}. Specify linear, log10 or height_fraction")
        self.scale = "log10" if self.log else "height_fraction" if fraction else "linear"
        limits = field("range","limits","lim","bounds","domain","axis_range")
        if isinstance(limits,dict):
            limits = [pick(limits,"min","lower","start"),pick(limits,"max","upper","end")]
        if limits is None and (field("min","minimum") is not None or field("max","maximum") is not None):
            limits = [field("min","minimum"),field("max","maximum")]
        ticks = field("ticks","tick_values","major_ticks","values","tick_vals")
        pixels = field("tick_pixels","tick_positions_px","pixels","tick_px","tick_pixel_positions")
        labels = field("tick_labels","tick_text","labels")
        if ticks is None:
            ticks = labels or []
        if isinstance(ticks,dict):
            if pick(ticks,"values") is not None:
                labels = pick(ticks,"labels",default=labels)
                pixels = pick(ticks,"pixels",default=pixels)
                ticks = pick(ticks,"values")
            else:
                ticks = [{"value":k,"pixel":v} for k,v in ticks.items()]
        if not isinstance(ticks,list):
            raise ValueError(f"{key}: ticks must be a list or a value-to-pixel mapping")
        if ticks and isinstance(ticks[0],dict):
            if pixels is None:
                pixels = [pick(z,"pixel","px","position_px",key+"_px",key) for z in ticks]
            values = [pick(z,"value","val","v","label","text") for z in ticks]
            if labels is None:
                labels = [pick(z,"label","text",default=v) for z,v in zip(ticks,values)]
            ticks = values
        if isinstance(pixels,dict):
            pixels = [pixels.get(str(v)) for v in ticks]
        if fraction and limits is None:
            percent = "percent" in scale or "百分" in scale or unit in ("%","％")
            limits = [0,100 if percent else 1]
            self.relative_default = True
        if limits is not None:
            if len(limits)!=2 or any(z is None for z in limits):
                raise ValueError(f"Supply both {key} range endpoints")
            if not ticks and not fraction:
                ticks = list(limits)
            limits = list(map(number,limits))
        if labels is None:
            labels = ticks
        if len(labels)!=len(ticks) or pixels is not None and len(pixels)!=len(ticks):
            raise ValueError(f"{key}: tick labels and pixels must match the tick count")
        self.ticks = [[number(v),str(s)] for v,s in zip(ticks,labels)]
        data = np.array([v for v,_ in self.ticks],float)
        if len(set(data))!=len(data):
            raise ValueError(f"Duplicate {key} tick values")
        if self.log and (np.any(data<=0) or limits and min(limits)<=0):
            raise ValueError(f"{key}: log coordinates must be positive values, not exponents")
        u = np.log10(data) if self.log else data
        valid = [i for i,p in enumerate(pixels or []) if p is not None]
        px = None
        if len(valid)>=2:
            self.method = "explicit ticks"
            px = [number(pixels[i]) for i in valid]
            u = u[valid]
        elif limits is not None:
            self.method = "frame range" if not hasattr(self,"relative_default") else "relative frame"
            u = np.log10(limits) if self.log else np.array(limits)
            px = [start,end]
        else:
            if len(u)<2:
                raise ValueError(f"Supply {key}_axis range or two or more ticks")
            if not (np.all(np.diff(u)>0) or np.all(np.diff(u)<0)):
                raise ValueError(f"Order {key} ticks along the axis or give tick_pixels")
            for side in (1,-1):
                marks = tick_marks(dark if horizontal else dark.T,start,end,b if horizontal else l,side if horizontal else -side)
                px = match_ticks(u,marks,start,end)
                if px is not None:
                    self.method = "detected ticks"
                    break
            if px is None:
                self.method = "outer ticks at frame"
                notes.append(f"{key}: assumed outer ticks at frame; confirm or give range/tick_pixels")
                px = [start,end]
                u = u[[0,-1]]
        px = np.asarray(px,float)
        if not np.ptp(u) or not np.ptp(px):
            raise ValueError(f"{key}: need two distinct calibration pairs")
        # Centre the fit to preserve precision even with a large axis offset.
        self.origin = float(u.mean())
        self.anchor = float(px.mean())
        self.slope = float(np.dot(u-self.origin,px-self.anchor)/np.dot(u-self.origin,u-self.origin))
        if not math.isfinite(self.slope) or self.slope==0:
            raise ValueError(f"Invalid {key} calibration")
        self.error = float(np.max(abs(self.anchor+(u-self.origin)*self.slope-px)))
        if self.error>2.5:
            raise ValueError(f"Inconsistent {key} ticks ({self.error:.2f} px). Check scale and anchors")
        self.limits = [self.value(start),self.value(end)]
        if limits is not None and self.method=="explicit ticks" and not hasattr(self,"relative_default"):
            if max(abs(self.pixel(z)-p) for z,p in zip(limits,(start,end)))>3:
                raise ValueError(f"{key}: tick pixels, range and plot_box disagree")
        for i in valid:
            if abs(self.pixel(data[i])-number(pixels[i]))>2.5:
                raise ValueError(f"{key}: inconsistent pixel anchor")
        self.tick_pixels = [self.pixel(v) for v in data]
        if any(q<min(start,end)-3 or q>max(start,end)+3 for q in self.tick_pixels):
            raise ValueError(f"{key}: ticks outside plot_box. Check units and scale")

    def value(self,pixel):
        z = self.origin+(pixel-self.anchor)/self.slope
        return float(10**z if self.log else z)

    def pixel(self,value):
        return float(self.anchor+((math.log10(value) if self.log else value)-self.origin)*self.slope)
