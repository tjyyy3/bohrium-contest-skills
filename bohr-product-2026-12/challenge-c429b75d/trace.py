"""Separate ink, then trace centre lines or measure vertical stems."""
import sys
sys.dont_write_bytecode = True
import colorsys
import re
import numpy as np
from PIL import ImageColor
from axes import runs


def color(raw):
    if isinstance(raw, str):
        raw = raw.strip()
        if re.fullmatch("[0-9a-fA-F]{6}", raw):
            raw = "#"+raw
        if raw.startswith("tab:"):
            raw = dict(blue="#1f77b4", orange="#ff7f0e", green="#2ca02c",
                       red="#d62728", purple="#9467bd", brown="#8c564b",
                       pink="#e377c2", gray="#7f7f7f", olive="#bcbd22",
                       cyan="#17becf")[raw[4:]]
        return ImageColor.getrgb(raw)[:3]
    v = np.asarray(raw[:3], float)
    if v.max() <= 1:
        v *= 255
    if v.shape != (3,) or not ((v>=0)&(v<=255)).all():
        raise ValueError("Check series RGB")
    return tuple(map(int,np.rint(v)))


def series(meta):
    items = meta.get("series", meta.get("curves",meta.get("datasets")))
    if isinstance(items,dict):
        items = [dict(v if isinstance(v,dict) else {"color":v},name=k) for k,v in items.items()]
    if not items:
        raise ValueError("Supply series names and colors")
    names = set()
    for item in items:
        s = item.copy()
        name = str(s.get("name",s.get("label",s.get("id",""))))
        if not name or name in names:
            raise ValueError("Missing or duplicate series name")
        names.add(name)
        s["name"] = name
        s["rgb"] = color(s.get("color", s.get("rgb",s.get("color_hex",s.get("hex")))))
        s["color"] = "#%02x%02x%02x" % s["rgb"]
        kind = s.get("type",s.get("kind",s.get("chart_type",meta.get("chart_type","line"))))
        s["sticks"] = bool(re.search("stick|stem|bar|peak|impulse|spike|vline|竖|棒|柱",str(kind),re.I))
        yield s


def lab(rgb):
    v = np.asarray(rgb,np.float32)/255
    lin = np.where(v>.04045,((v+.055)/1.055)**2.4,v/12.92)
    xyz = lin @ np.array([[.41246,.21267,.01933],[.35758,.71515,.11919],
                          [.18044,.07217,.95030]],np.float32)
    xyz /= np.array([.95047,1,1.08883],np.float32)
    x,y,z = np.where(xyz>.008856,np.cbrt(xyz),7.787*xyz+16/116).T
    return np.stack((116*y-16,500*(x-y),200*(y-z)),axis=-1)


def separate(image, specs):
    """Tile the colour calculation. Fit AA mixtures along each ink-to-white ray."""
    h,w = image.shape[:2]
    weights = [np.zeros((h,w),np.float32) for _ in specs]
    for start in range(0,h,192):
        block = image[start:start+192]
        y,x = np.nonzero(block.min(2)<239)
        if not len(y):
            continue
        rgb = block[y,x].astype(np.float32)
        delta = np.ptp(rgb,axis=1)
        high = rgb.max(1)
        sat = delta/np.maximum(high,1)
        r,g,b = rgb.T
        hue = np.where(high==r,(g-b)/np.maximum(delta,1),
                       np.where(high==g,2+(b-r)/np.maximum(delta,1),
                                4+(r-g)/np.maximum(delta,1))) % 6
        labs = lab(rgb)
        best = np.full(len(x), np.inf)
        owner = np.full(len(x),-1)
        power = np.zeros(len(x))
        for index,s in enumerate(specs):
            target = np.array(s["rgb"],np.float32)
            ink = 255-target
            alpha = np.clip(((255-rgb)*ink).sum(1)/max(1,float(ink@ink)),0,1)
            mixerr = np.linalg.norm((255-rgb)-alpha[:,None]*ink,axis=1)
            de = np.linalg.norm(labs-lab(target),axis=1)
            h0,s0,_ = colorsys.rgb_to_hsv(*(target/255))
            dh = abs((hue-6*h0+3)%6-3)*60
            if s0>.10 and np.ptp(target)>12:
                eligible = ((delta>10)&(sat>.06)&(alpha>.075)&
                            ((dh<s.get("hue_tol",24)) | (de<14)) &
                            ((mixerr<25+.48*delta) | (de<30) | (dh<10)))
                score = .34*de+.6*mixerr+.72*dh
                weight = np.minimum(1,delta/max(24,np.ptp(target)))**.85
            else:
                eligible = (delta<24)&(alpha>.37)&(high<=max(142,target.max()+30))
                score = de+mixerr*.3
                weight = alpha
            if "tolerance" in s:
                eligible &= (de<=s["tolerance"]) | (mixerr<=s["tolerance"])
            take = eligible & (score<best)
            best[take],owner[take],power[take] = score[take],index,weight[take]
        for i,plane in enumerate(weights):
            use = owner==i
            plane[start+y[use],x[use]] = power[use]
    return weights


def clean(plane, spec, dark, origin, exclusions):
    h,w = plane.shape
    l,t = origin
    for x0,y0,x1,y1 in exclusions + spec.get("exclude",[]):
        plane[max(0,round(y0-t)):max(0,round(y1-t+1)),
              max(0,round(x0-l)):max(0,round(x1-l+1))] = 0
    if np.ptp(spec["rgb"]) < 18:
        # A neutral grid or border is long, thin and nearly continuous.
        for img in (plane,plane.T):
            length = img.shape[1]
            for i,j in runs((img>.25).mean(1)>.76):
                if j-i>5:
                    continue
                if i<4 or j>len(img)-4 or spec.get("remove_grid",True):
                    img[i:j] = 0
        plane[:, :2] = 0
        plane[:, -2:] = 0
        plane[:2] = 0
        plane[-2:] = 0
    if spec["sticks"] or not spec.get("remove_legend",True):
        return
    # A key swatch sits in a quiet rectangle followed by a text cluster.
    for y0,y1 in runs((plane>.22).any(1)):
        if y1-y0>max(14,h*.055):
            continue
        for x0,x1 in runs((plane[y0:y1]>.18).any(0)):
            if 7<=x1-x0<=.26*w:
                nearby = dark[max(0,y0-6):y1+6,x1+2:min(w,x1+70)]
                if (nearby.any(0).sum()>=6 and nearby.any(1).sum()>=5
                        and nearby.sum()>12):
                    plane[y0:y1,x0:x1] = 0


def sticks(plane, spec, baseline):
    h,w = plane.shape
    visible = plane > spec.get("threshold", .31)
    min_height = spec.get("min_height", 3)
    # Form columns from uninterrupted vertical support; split touching peaks
    # at the metadata-defined width when individual bars are known.
    tops = np.full(w,h)
    ends = np.zeros(w,int)
    for x in np.flatnonzero(visible.sum(0)>=min_height):
        chunks = runs(visible[:,x])
        a,b = max(chunks,key=lambda ab:ab[1]-ab[0])
        if b-a>=min_height and (spec.get("floating") or
                                min(abs(b-1-baseline),abs(a-baseline)) <= max(5,h*.04)
                                or a<=baseline<b):
            tops[x],ends[x] = a,b
    result = []
    for i,j in runs(tops<h):
        step = spec.get("bar_width_px",j-i)
        for a in range(i,j,step):
            b = min(a+step,j)
            weights = plane[:,a:b].sum(0)
            strong = weights>.46*weights.max()
            cols = np.arange(a,b)[strong]
            centre = np.average(cols,weights=weights[strong])
            # Edge columns are interrupted where other inks show through.
            core = cols[weights[strong] >= .80*weights.max()]
            top = np.median(tops[core])
            end = np.median(ends[core])-1
            tip = top if abs(top-baseline)>=abs(end-baseline) else end
            result.append((float(centre),float(tip),float(len(cols))))
    return result


def candidates(plane, threshold):
    points = []
    for col in plane.T:
        items = []
        for i,j in runs(col>=threshold):
            weight = col[i:j]
            if weight.sum()>=.32:
                centre = np.dot(np.arange(i,j),weight)/weight.sum()
                items.append((float(centre),j-i,float(weight.sum())))
        points.append(items)
    return points


def trace(plane, spec):
    """Link runs to locally extrapolated tracks, retaining gaps in the observations."""
    points = candidates(plane,spec.get("threshold",.13))
    h,w = plane.shape
    multi = spec.get("multi",False)
    gap = spec.get("max_gap",max(25,w//24))
    typical = np.median([min(p[1] for p in col) for col in points if col] or [1])
    tracks = []
    active = []
    for x,col in enumerate(points):
        if not col:
            continue
        active = [k for k in active if x-tracks[k][-1][0]<=gap]
        pairs = []
        for k in active:
            path = tracks[k]
            u,v,_ = path[-1]
            a,b,_ = path[-min(6,len(path))]
            slope = np.clip((v-b)/max(1,u-a),-8,8)
            dx = x-u
            forecast = v+slope*min(dx,10)
            for j,(y,width,mass) in enumerate(col):
                diff = abs(y-forecast)
                if min(abs(v-y),diff)<max(8,3*typical,4*dx+width*.65):
                    pairs.append((diff+.25*abs(y-v)+.23*dx+.08*width,k,j))
        assigned,used = set(),set()
        for _,k,j in sorted(pairs):
            if k not in assigned and j not in used:
                tracks[k].append((x,*col[j][:2]))
                assigned.add(k)
                used.add(j)
        for j,item in enumerate(col):
            if j not in used:
                active.append(len(tracks))
                tracks.append([(x,*item[:2])])
    # Keep the longest continuous candidate at each x, including disjoint domains.
    occupied = set()
    output = []
    for tr in sorted(tracks,key=len,reverse=True):
        if len(tr)<spec.get("min_points",3):
            continue
        branch = []
        for i,(x,y,width) in enumerate(tr):
            if not multi and x in occupied:
                continue
            if 0<i<len(tr)-1 and width>max(9,typical*3):
                left = next((q for q in reversed(tr[max(0,i-12):i]) if q[2]<=2*typical+2),None)
                right = next((q for q in tr[i+1:i+13] if q[2]<=2*typical+2),None)
                if left and right and abs(right[1]-left[1])<max(5,width*.6):
                    # Suppress the vertical whisker using the neighbouring centre.
                    y = np.interp(x,[left[0],right[0]],[left[1],right[1]])
            occupied.add(x)
            branch.append((int(x),float(y),width))
        if branch:
            output.append(branch)
    if not multi and output:
        output = [sorted(p for branch in output for p in branch)]
    return output
