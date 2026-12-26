"""Geometry in pixel-centre coordinates. Tick anchors override frame limits."""
import math
import re
import numpy as np


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return edges.reshape(-1, 2)


def neutral_ink(rgb):
    # Preserve faint grey antialiasing, suppress coloured traces.
    high, low = rgb.max(2), rgb.min(2)
    return np.where(high-low < 45, 255-high, 0).astype(np.float32)


def spines(ink, horizontal):
    """Long neutral strokes, with evidence from both endpoints and outside the plot."""
    h,w = ink.shape
    candidates = []
    side = 1 if horizontal else -1
    for threshold in (102, 35, 20):
        mask = ink >= threshold
        for i,j in runs(mask.mean(axis=1) > .22):
            rows = ink[i:j]
            k = i+int(np.argmax(rows.mean(1)))
            if any(abs(p[1]-k)<2 for p in candidates):
                continue
            q = np.flatnonzero(mask[k])
            # Permit short interruptions where data overprint the frame.
            for part in np.split(q, np.where(np.diff(q)>max(4, w//75))[0]+1):
                if part.size < w*.21:
                    continue
                a,z = map(int,(part[0],part[-1]))
                span = z-a+1
                density = part.size/span
                if density < .62:
                    continue
                profile = np.mean(rows[:,part],axis=1)
                # Short dense minor ticks can connect to a narrow spine.
                # Weight the continuous core rather than their projecting ends.
                core = (rows[:,part]>=threshold).mean(1)>=.76
                if not core.any():
                    core = profile>=.76*profile.max()
                level = float(np.average(np.arange(i,j)[core],weights=profile[core]))
                distance = (h-k-1) if horizontal else k
                idx = k+side*np.arange(2,min(32,distance+1))
                outer = ink[idx,a:z+1]
                # A page rule can be longer than the axes but often has
                # neither short ticks nor a band of printed labels outside.
                ticks = 0
                if len(outer)>=3:
                    sticks = np.all(outer[:3]>49,axis=0)
                    if len(outer)>=10:
                        sticks &= np.min(outer[7:10],axis=0)<70
                    ticks = sum(1 for u,v in runs(sticks) if v-u<=6)
                labels = len(outer)>9 and (outer[7:]>90).any(0).mean()>.055
                confidence = (.65+.35*density) * (.76+.24*min(1,float(profile.max())/202))
                confidence *= (1+.23*min(1,ticks/3)+.20*labels)
                confidence *= 1.08-.25*distance/h
                if distance<.028*h:
                    confidence *= .73
                candidates.append((span/w*confidence,level,a,z))
    return sorted(candidates,reverse=True)[:36]


def supplied_box(meta):
    return pick(meta,"plot_box","plot_bbox","plot_area","axes_box","bbox",
                "plot_rect","plot_box_px","plot_bbox_px","axes_bbox","plot_area_px")


def frame(rgb, meta):
    h, w = rgb.shape[:2]
    ink = neutral_ink(rgb)
    dark = ink > 105
    box = supplied_box(meta)
    if box is not None:
        box = rectangle(box)
    else:
        hs, vs = spines(ink,True), spines(ink.T,False)
        pairs = []
        for sh,y,x0,x1 in hs:
            for sv,x,y0,y1 in vs:
                if x1-x<w*.18 or y-y0<h*.18:
                    continue
                off = max(0,abs(x-x0)-max(9,w*.014))/w + max(0,abs(y-y1)-max(9,h*.014))/h
                pairs.append((sh+sv-4*off,x,y0,x1,y))
        if not pairs:
            raise ValueError("No orthogonal spines. Supply plot_box=[left,top,right,bottom].")
        _, l,t,r,b = max(pairs)
        # Where available use the centres of the opposite borders.
        near_t = [y for _,y,a,z in hs if abs(y-t)<max(5,h*.015) and a<=l+4 and z>=r-6]
        near_r = [x for _,x,a,z in vs if abs(x-r)<max(5,w*.015) and a<=t+4 and z>=b-6]
        if near_t:
            t = min(near_t,key=lambda p:abs(p-t))
        if near_r:
            r = min(near_r,key=lambda p:abs(p-r))
        box = [l,t,r,b]
    l, t, r, b = map(float, box)
    if not (0<=l<r<=w and 0<=t<b<=h and r-l>3 and b-t>3):
        raise ValueError(f"Invalid frame {box}")
    return (l,t,min(w-1.,r),min(h-1.,b)), dark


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
        if "width" in raw or "w" in raw:
            x,y = number(raw["x"]),number(raw["y"])
            raw = [x,y,x+number(pick(raw,"width","w")),y+number(pick(raw,"height","h"))]
        else:
            raw = [pick(raw,k,v) for k,v in zip(("left","top","right","bottom"),("x0","y0","x1","y1"))]
    if len(raw)!=4 or any(a is None for a in raw):
        raise ValueError("Expected rectangle [left, top, right, bottom]")
    l,t,r,b = map(float,raw)
    if not (l<r and t<b and np.isfinite((l,t,r,b)).all()):
        raise ValueError("Invalid rectangle")
    return [l,t,r,b]


def number(x):
    if not isinstance(x,(str,int,float)) or isinstance(x,bool):
        raise ValueError("Expected a numeric coordinate")
    s = str(x).strip().replace("−","-").replace(" ","").strip("$")
    if "," in s:
        if not re.fullmatch(r"[+\-]?\d{1,3}(,\d{3})+(\.\d+)?",s):
            raise ValueError("Ambiguous comma in coordinate. Use decimal points")
        s = s.replace(",","")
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


def tick_marks(ink,start,end,spine,sign):
    """Measure runs attached to the spine. Do not count detached text pixels."""
    idx = int(round(spine))+sign*np.arange(2,14)
    rows = ink[idx[(idx>=0)&(idx<len(ink))]]
    if len(rows)<2:
        return []
    depth = np.cumprod(rows>=48,axis=0).sum(0)
    power = rows[:min(4,len(rows))].mean(0)
    marks = []
    for i,j in runs(depth>=2):
        # A log minor tick can touch a major one in a small image.
        # Keep adjacent pixels with comparable continuous lengths.
        d = int(depth[i:j].max())
        cores = runs(depth[i:j]>=max(2,.68*d)) if d>=4 else [(0,j-i)]
        for a,b in cores:
            if b-a>7:
                continue
            core = np.arange(i+a,i+b)
            x = np.average(core,weights=power[core])
            if min(start,end)-2<=x<=max(start,end)+2:
                marks.append((x,int(depth[core].max())))
    return sorted(marks,reverse=start>end)


def label_centres(ink,start,end,spine,sign,values):
    """Use the geometry of a full band of printed labels, without OCR."""
    lo,hi=sorted((int(round(start)),int(round(end))))
    count=len(values)
    if count<3 or count>36:
        return None
    u=(values-values[0])/(values[-1]-values[0])
    padding=int(min(28,max(8,.38*(hi-lo)/(count-1))))
    left=max(0,lo-padding);right=hi+padding+1
    index=round(spine)+sign*np.arange(2, min(95,max(45,int((hi-lo)*.11))))
    strip=ink[index[(index>=0)&(index<len(ink))],left:right]>63
    if len(strip)<5:
        return None
    bands=[]
    if sign>0:
        for i,j in runs(strip.sum(1)>=max(4,count)):
            if j-i>=4:
                bands.append((strip[i:j],max(3,round(.50*(j-i)))))
    else:
        bands=[(strip[i:i+32],2) for i in (6,3,9,12)]
    for patch,merge in bands:
        idx=np.flatnonzero(patch.any(0))
        if not len(idx):
            continue
        groups=np.split(idx,np.flatnonzero(np.diff(idx)>merge+1)+1)
        centres=[left+(g[0]+g[-1])/2 for g in groups if len(g)>=2]
        if len(centres)!=count:
            continue
        if end<start:
            centres.reverse()
        pos=np.asarray(centres)
        residual=pos-(pos[0]+u*(pos[-1]-pos[0]))
        if max(abs(residual))<=max(4,(hi-lo)*.006) and abs(pos[-1]-pos[0])>.35*(hi-lo):
            return pos
    return None


def match_ticks(values,marks,start,end,printed=None):
    n = len(values)
    if n<2 or len(marks)<n:
        return None
    if printed is not None and len(marks)>n:
        # Many stems can coincide with inward ticks. They have no
        # corresponding labels, so test matching the printed positions.
        aligned = [q for q in marks if np.min(abs(printed-q[0]))<=4]
        if len(aligned)>=n and len(aligned)<len(marks):
            fit = match_ticks(values,aligned,start,end)
            if fit is not None and max(abs(fit[1]-printed))<=4:
                return fit
    if len(marks)>140:
        return None
    u = (values-values[0])/(values[-1]-values[0])
    positions,depth = np.array(marks).T
    best = None
    # Long inward strokes at the endpoints may just be the other two spines.
    # Try the interior set first, also allowing genuine ticks at the frame.
    boundary = (depth>=10)&(np.minimum(abs(positions-start),abs(positions-end))<2.5)
    groups = [~boundary,np.ones(len(depth),bool)] if boundary.any() else [~boundary]
    for selected in groups:
        for d in sorted(set(depth[selected]),reverse=True):
            keep = selected&(depth>=d)
            p = positions[keep]
            if len(p)<n or n==2 and len(p)!=2:
                continue
            for i,a in enumerate(p[:len(p)-n+1]):
                for b in p[i+n-1:]:
                    span = abs((b-a)/(end-start))
                    if span<.25 and len(p)>n:
                        continue
                    dist = abs(a+u[:,None]*(b-a)-p)
                    idx = dist.argmin(1)
                    err = float(dist.min(1).max())
                    if err>max(1.9,abs(end-start)*.0015) or len(set(idx))!=n:
                        continue
                    score = err + .6*(1-span) + (.6 if len(p)>n else 0)
                    score -= .34*min(d,6)
                    score += .91*boundary[keep][idx].sum()
                    if best is None or score<best[0]:
                        best = (score,p[idx])
            if len(p)==n and best is not None:
                break
    return best


class Axis:
    def __init__(self,meta,key,box,ink,notes):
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

        label = str(field("label","name","title","axis_label","axis_name","axis_title",default="")).strip()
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
        ticks = field("ticks","tick_values","major_ticks","values","tick_vals","major_tick_values","tick_marks")
        pixels = field("tick_pixels","tick_positions_px","pixels","tick_px","tick_pixel_positions")
        labels = field("tick_labels","tick_text","labels")
        generate_ends = ticks is None and labels is None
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
        if ticks and isinstance(ticks[0],list):
            order = str(field("tick_pair_order",default=pick(meta,"tick_pair_order",default=""))).replace(" ","")
            if order not in ("value,pixel","pixel,value") or not all(isinstance(z,list) and len(z)==2 for z in ticks):
                raise ValueError("For tick pairs specify tick_pair_order: value,pixel or pixel,value")
            index = int(order=="pixel,value")
            ticks = [{"value":z[index],"pixel":z[1-index]} for z in ticks]
        if ticks and isinstance(ticks[0],dict):
            if pixels is None:
                pixels = [pick(z,"pixel","px","position_px","pixel_position","pixel_"+key,key+"_pixel",key+"_px",key) for z in ticks]
            values = [pick(z,"value","val","v","label","text") for z in ticks]
            if labels is None:
                labels = [pick(z,"label","text",default=v) for z,v in zip(ticks,values)]
            ticks = values
        if isinstance(pixels,dict):
            pixels = [pixels.get(str(v)) for v in ticks]
        if not isinstance(ticks,list) or (labels is not None and not isinstance(labels,list)) or (
                pixels is not None and not isinstance(pixels,list)):
            raise ValueError(f"{key}: tick values, labels and pixel coordinates must be lists")
        if fraction and limits is None:
            percent = "percent" in scale or "百分" in scale or unit in ("%","％")
            limits = [0,100 if percent else 1]
            self.relative_default = True
            if not percent and ticks and all(str(v).endswith(("%","％")) for v in ticks):
                if labels is None:
                    labels = ticks
                ticks = [number(v)/100 for v in ticks]
        if limits is not None:
            if not isinstance(limits,list) or len(limits)!=2 or any(z is None for z in limits):
                raise ValueError(f"Supply both {key} range endpoints")
            if not ticks and not fraction and generate_ends:
                ticks = list(limits)
            limits = list(map(number,limits))
        if labels is None:
            # Keep explicitly supplied strings intact. Shorten numerical
            # binary tails only for display, never for the fit or CSV.
            labels = []
            for value in ticks:
                text = str(value)
                if isinstance(value,float) and len(text)>11:
                    short = format(value,".12g")
                    if math.isclose(value,float(short),rel_tol=5e-15):
                        text = short
                labels.append(text)
            if len(set(labels))!=len(labels):
                labels = ticks
        if len(labels)!=len(ticks) or pixels is not None and len(pixels)!=len(ticks):
            raise ValueError(f"{key}: tick labels and pixels must match the tick count")
        if any(isinstance(s,(list,dict,bool)) or s is None for s in labels):
            raise ValueError(f"{key}: tick labels must be text or numbers")
        self.ticks = [[number(v),str(s)] for v,s in zip(ticks,labels)]
        data = np.array([v for v,_ in self.ticks],float)
        if len(set(data))!=len(data):
            raise ValueError(f"Duplicate {key} tick values")
        if self.log and (np.any(data<=0) or limits and min(limits)<=0):
            raise ValueError(f"{key}: log coordinates must be positive values, not exponents")
        u = np.log10(data) if self.log else data
        valid = [i for i,p in enumerate(pixels or []) if p is not None]
        order = str(field("tick_order",default="")).lower().replace("-","_")
        direction = str(field("direction",default="")).lower()
        inverted = field("inverted","reversed","reverse",default=False) or direction in ("reverse","reversed","decreasing","descending")
        if len(valid)<2 and limits is None and len(u)>=2:
            descend = u[-1]<u[0]
            if inverted and not descend or not inverted and order in ("top_to_bottom","right_to_left"):
                u = u[::-1]
            elif descend and not order and not inverted:
                notes.append(f"{key}: descending values read in axis order. Confirm orientation or give range.")
        if limits and inverted and limits[0]<limits[1]:
            limits = limits[::-1]
        tick_side = field("tick_direction","tick_side",default=pick(meta,"tick_direction"))
        if tick_side not in (None,"in","out","inward","outward"):
            raise ValueError(f"{key}: use in or out for tick_direction")
        self.tick_direction = "in" if tick_side in ("in","inward") else "out"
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
            matches = []
            printed = label_centres(ink if horizontal else ink.T,start,end,
                                    b if horizontal else l,1 if horizontal else -1,u)
            for side in (1,-1):
                marks = tick_marks(ink if horizontal else ink.T,start,end,b if horizontal else l,
                                   side if horizontal else -side)
                fit = match_ticks(u,marks,start,end,printed)
                if fit is not None:
                    mismatch = 0 if printed is None else float(max(abs(fit[1]-printed)))
                    if mismatch<=max(5,abs(end-start)*.012):
                        matches.append((fit[0]+(.3 if side<0 else 0),fit[1],side))
            if matches:
                self.method = "detected ticks"
                _,px,side = min(matches,key=lambda pair:pair[0])
                if tick_side is None and side<0:
                    self.tick_direction = "in"
            if px is None and printed is not None:
                # Printed labels have asymmetric bearings. Only use the band
                # as a last resort when it fits the supplied values closely.
                residual = np.polyval(np.polyfit((u-u[0])/(u[-1]-u[0]),printed,1),
                                      (u-u[0])/(u[-1]-u[0]))-printed
                if max(abs(residual))<=1.5 and min(printed)>=min(start,end)-1 and max(printed)<=max(start,end)+1:
                    px = printed
                    self.method = "label centres"
                    notes.append(f"{key}: estimated from label centres. Verify against tick pixels.")
            if px is None:
                self.method = "outer ticks at frame"
                notes.append(f"{key}: assumed outer ticks at frame; confirm or give range/tick_pixels")
                px = [start,end]
                u = u[[0,-1]]
        px = np.asarray(px,float)
        self.observed_pixels = px.tolist()
        if not np.ptp(u) or not np.ptp(px):
            raise ValueError(f"{key}: need two distinct calibration pairs")
        # Centre the fit to preserve precision even with a large axis offset.
        self.origin = float(u.mean())
        self.anchor = float(px.mean())
        self.slope = float(np.dot(u-self.origin,px-self.anchor)/np.dot(u-self.origin,u-self.origin))
        if not math.isfinite(self.slope) or self.slope==0:
            raise ValueError(f"Invalid {key} calibration")
        if self.log:
            self.decades_per_pixel = abs(1/self.slope)
        else:
            self.units_per_pixel = abs(1/self.slope)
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


def correct_snapping(axes,box,ink,meta,notes):
    """Account for rasterisers that snap axis rules separately from curves."""
    l,t,r,b = box
    offset = pick(meta,"tick_offset_px","tick_correction_px",default="auto")
    auto = offset=="auto"
    if auto:
        # A repeated integer phase despite jitter between regular tick
        # intervals, coupled with symmetric antialiasing on both axes.
        if any(ax.method!="detected ticks" or len(ax.observed_pixels)<4 for ax in axes):
            return
        positions = np.concatenate([a.observed_pixels for a in axes])
        jitter = max(a.error for a in axes)
        if np.max(abs(positions-np.rint(positions)))>.065 or jitter>=.68:
            return
        if jitter<.12 and min(len(a.observed_pixels) for a in axes)<5:
            return
        for image,pos,start,end in [(ink,b,l,r),(ink.T,l,t,b)]:
            p = round(pos)
            if p<1 or p+1>=len(image):
                return
            left,core,right = np.median(image[p-1:p+2,round(start):round(end)],axis=1)
            if abs(left-right)>6 or core<55 or max(left,right)>core*.7:
                return
            if min(left,right)<4 and (core>224 or core<75):
                return
            # With perfectly regular marks, require a solid black core
            # flanked by two distinct, symmetric antialias samples.
            if jitter<.12 and (core<252 or min(left,right)<6 or abs(left-right)>2):
                return
        offset = -.5
    for axis,k,(a,b) in zip(axes,"xy",[(l,r),(b,t)]):
        delta = number(pick(offset,k,default=0) if isinstance(offset,dict) else offset)
        if not delta or axis.method!="detected ticks":
            continue
        axis.anchor += delta
        axis.tick_offset_px = delta
        axis.limits = [axis.value(a),axis.value(b)]
        axis.tick_pixels = [axis.pixel(v) for v,_ in axis.ticks]
        if any(p<min(a,b)-3 or p>max(a,b)+3 for p in axis.tick_pixels):
            raise ValueError("tick_offset_px moves ticks outside the frame")
    if auto:
        notes.append("Snapped ticks suspected: estimated -0.5 px offset on both axes. Set tick_offset_px=0 to disable.")
