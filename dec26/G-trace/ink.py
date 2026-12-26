"""Separate ink, then trace centre lines or measure vertical stems."""
import colorsys
import re
import numpy as np
from PIL import ImageColor
from axes import runs, pick, rectangle
from shapes import outline_stems, collapse_rings


def color(raw):
    if isinstance(raw,dict):
        raw = pick(raw,"hex","rgb","value","name",default=[pick(raw,c) for c in "rgb"])
    if isinstance(raw, str):
        raw = raw.strip().lower()
        names = {"黑":"black","红":"red","蓝":"blue","绿":"green","棕":"brown","青":"cyan",
                 "灰":"gray","品红":"magenta","紫":"purple","粉":"pink","黄":"yellow","橙":"orange",
                 "深蓝":"navy","浅蓝":"lightblue","深绿":"darkgreen"}
        raw = names.get(raw.removesuffix("色"),raw)
        raw = {"r":"red","b":"blue","g":"#008000","k":"black","m":"magenta",
               "c":"cyan","y":"yellow"}.get(raw,raw)
        if re.fullmatch("[a-z]+[ -][a-z]+",raw):
            raw = raw.replace(" ","").replace("-","")
        if re.fullmatch(r"\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}",raw):
            raw = "rgb("+raw+")"
        if re.fullmatch("[0-9a-fA-F]{6}", raw):
            raw = "#"+raw
        if raw.startswith("tab:"):
            raw = dict(blue="#1f77b4", orange="#ff7f0e", green="#2ca02c",
                       red="#d62728", purple="#9467bd", brown="#8c564b",
                       pink="#e377c2", gray="#7f7f7f", olive="#bcbd22",
                       cyan="#17becf")[raw[4:]]
        rgb = ImageColor.getrgb(raw)[:3]
        if min(rgb)<0 or max(rgb)>255:
            raise ValueError("Invalid color")
        return rgb
    if not isinstance(raw,(list,tuple)) or len(raw) not in (3,4):
        raise ValueError("Use an RGB triplet or a CSS color")
    v = np.asarray(raw[:3], float)
    if v.max() <= 1:
        v *= 255
    if v.shape != (3,) or not ((v>=0)&(v<=255)).all():
        raise ValueError("Check series RGB")
    return tuple(map(int,np.rint(v)))


def series(meta):
    items = pick(meta,"series","curves","datasets","data_series","lines","traces","series_names")
    global_kind = pick(meta,"chart_type","plot_type","graph_type","kind","type",default="line")
    if isinstance(items,dict):
        items = [dict(v if isinstance(v,dict) else {"color":v},name=k) for k,v in items.items()]
    if not items:
        raise ValueError("Supply series with names and colors")
    if not isinstance(items,list):
        raise ValueError("series must be a list or name-to-color mapping")
    names = set()
    for index,item in enumerate(items):
        if not isinstance(item,(str,dict)):
            raise ValueError("A series must be a name or a description object")
        s = {"name":item} if isinstance(item,str) else dict(item)
        for internal in ("observed_rings","outline_width","broad_name"):
            s.pop(internal,None)
        name = str(pick(s,"name","label","id","series","series_name","series_id","legend","title",default=""))
        if not name.strip() or name in names or any(ord(c)<32 for c in name):
            raise ValueError("Supply distinct nonempty series names without line breaks")
        names.add(name)
        s["name"] = name
        if "exclude" in s and not isinstance(s["exclude"],list):
            raise ValueError("Series exclude must be a list of rectangles")
        raw = pick(s,"color_hex","hex_color","hex","rgb","color_rgb","rgb_color","color",
                   "colour","line_color","stroke","color_name","colour_hex")
        if raw is None:
            palette = pick(meta,"colors","series_colors",default={})
            raw = palette.get(name) if isinstance(palette,dict) else palette[index] if index<len(palette) else None
        if raw is None:
            raise ValueError(f"Missing color for {name}. Sample the visible ink on a working copy.")
        if isinstance(raw,str) and raw.strip().lower().removesuffix("色") in (
                "red","green","blue","orange","purple","红","绿","蓝","橙","紫"):
            # A generic colour word may describe a nearby plotting palette.
            s["broad_name"] = raw
        s["rgb"] = color(raw)
        s["color"] = "#%02x%02x%02x" % s["rgb"]
        types = pick(meta,"series_types","series_kinds")
        default = global_kind
        if isinstance(types,dict):
            default = types.get(name,global_kind)
        elif isinstance(types,list):
            if len(types)!=len(items):
                raise ValueError("series_types must match the number of series")
            default = types[index]
        kind = str(pick(s,"type","kind","chart_type","plot_type","geometry","mark",
                        "mode","series_type","trace_type","plot_kind",default=default)).lower()
        s["sticks"] = bool(re.search("stick|stem|bar|peak|impulse|spike|vline|vertical|竖|棒|柱",kind))
        if not s["sticks"] and not re.search("line|curve|trace|solid|dash|折|曲线",kind):
            raise ValueError(f"Unsupported type {kind} for {name}. Use line or stick")
        if "baseline" not in s:
            base = pick(s,"baseline","base","y0","baseline_y",default=pick(meta,"baseline","y_baseline"))
            if base is not None:
                s["baseline"] = base
        for key in ("threshold","hue_tol","min_mass","tolerance","min_height","min_points",
                    "max_gap","join_px","frame_pad","bar_width_px","bridge_px","base_tolerance_px","width"):
            raw_value = pick(s,key)
            if raw_value is not None:
                val = float(raw_value)
                if not np.isfinite(val) or val<0 or (key in ("threshold","min_mass","min_height",
                        "min_points","bar_width_px","width") and not val) or (key=="threshold" and val>1):
                    raise ValueError(f"Invalid {key} for {name}")
                s[key] = val
        for key in ("line_width","line_style"):
            value = pick(s,key)
            if value is not None:
                s[key.replace("_","")] = value
        if "linewidth" in s:
            s["linewidth"] = float(s["linewidth"])
            if s["linewidth"]<=0 or not np.isfinite(s["linewidth"]):
                raise ValueError(f"Expected positive line width for {name}")
        if "legend_box" in meta or meta.get("legend") is False:
            s.setdefault("remove_legend",False)
        if "remove_grid" in meta:
            s.setdefault("remove_grid",meta["remove_grid"])
        yield s


def sample_named_colors(image,specs,notes):
    """Choose a representative core ink when the only clue is a colour word."""
    if not any(s.get("broad_name") for s in specs):
        return
    ink = image[np.ptp(image,axis=2)>38].astype(float)
    if len(ink)<12:
        return
    r,g,b = ink.T
    delta = np.ptp(ink,axis=1)
    high = ink.max(1)
    hue = np.where(high==r,(g-b)/delta,
                   np.where(high==g,2+(b-r)/delta,4+(r-g)/delta))%6*60
    hues = np.array([colorsys.rgb_to_hsv(*s["rgb"])[0]*360 for s in specs])
    distance = abs((hue[:,None]-hues+180)%360-180)
    for i,s in enumerate(specs):
        if not s.get("broad_name") or s.get("sample_color") is False:
            continue
        limit = s.get("hue_tol",41 if s["rgb"][2]>190 else 32)
        possible = (distance[:,i]<limit)&(distance[:,i]==distance.min(1))
        if possible.sum()<12:
            continue
        histogram = np.bincount((hue[possible]//5).astype(int),weights=delta[possible],minlength=72)
        mode = 5*int(np.argmax(histogram+np.roll(histogram,1)+np.roll(histogram,-1)))+2.5
        group = possible&(abs((hue-mode+180)%360-180)<10)
        if group.sum()<10:
            continue
        core = ink[group&(delta>=np.quantile(delta[group],.72))]
        rgb = tuple(map(int,np.rint(np.median(core,axis=0))))
        if np.linalg.norm(np.subtract(rgb,s["rgb"]))<24 or any(z["rgb"]==rgb for z in specs):
            continue
        s["rgb"] = rgb
        s["color"] = "#%02x%02x%02x" % rgb
        notes.append(f"{s['name']}: sampled {s['color']} for {s['broad_name']}. Confirm or give an exact RGB.")


def lab(rgb):
    v = np.asarray(rgb,np.float32)/255
    lin = np.where(v>.04045,((v+.055)/1.055)**2.4,v/12.92)
    xyz = lin @ np.array([[.41246,.21267,.01933],[.35758,.71515,.11919],
                          [.18044,.07217,.95030]],np.float32)
    xyz /= np.array([.95047,1,1.08883],np.float32)
    x,y,z = np.where(xyz>.008856,np.cbrt(xyz),7.787*xyz+16/116).T
    return np.stack((116*y-16,500*(x-y),200*(y-z)),axis=-1)


def separate(image, specs, jpeg=False, notes=None):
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
                if s.get("broad_name"):
                    limit = 41 if target[2]>190 else 32
                    eligible |= (delta>17)&(sat>.13)&(dh<s.get("hue_tol",limit))&(alpha>.1)
                score = .34*de+.6*mixerr+.72*dh
                weight = np.minimum(1,delta/max(24,np.ptp(target)))**.85
                weight = np.minimum(weight,alpha*1.24)
                if jpeg:
                    # Subsampled chroma spreads beyond a thin stroke. Its
                    # luminance is a better measure of the actual footprint.
                    luma = .299*r+.587*g+.114*b
                    expected = float(target @ np.array([.299,.587,.114]))
                    contrast = np.clip((255-luma)/max(18,255-expected),0,1)
                    chroma = np.minimum(1,delta/max(19,np.ptp(target)))
                    weak = (dh<s.get("hue_tol",29))&(delta>=7)&(contrast>.14)
                    eligible = (eligible|weak)&(contrast>.085)
                    weight = contrast*np.minimum(1,2.3*np.sqrt(chroma))
                    # Ignore chromatic bleed onto an adjacent black spine.
                    weight = np.where((luma<expected*.49)&(chroma<.43),0,weight)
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
    if len(specs)>1:
        # A light JPEG fringe adjacent to a darker, similarly coloured stroke
        # can outlast the true track. Compare actual local ink, not its label.
        strength = 255-image.min(2).astype(float)
        for i,(s,plane) in enumerate(zip(specs,weights)):
            hue,sat,_ = colorsys.rgb_to_hsv(*s["rgb"])
            yy,xx = np.nonzero(plane>0)
            if not len(xx):
                continue
            for j,(other,target) in enumerate(zip(specs,weights)):
                if i==j:
                    continue
                h1,s1,_ = colorsys.rgb_to_hsv(*other["rgb"])
                gap = abs((hue-h1+.5)%1-.5)*360
                if not ((sat<.1 and s1<.1) or (sat>.1 and s1>.1 and gap<55)):
                    continue
                rival = np.zeros(len(yy))
                for dy,dx in ((-1,0),(0,-1),(0,1),(1,0),(-2,0),(2,0),(0,-2),(0,2)):
                    y = (yy+dy).clip(0,h-1)
                    x = (xx+dx).clip(0,w-1)
                    rival = np.maximum(rival,np.where(target[y,x]>.32,strength[y,x],0))
                losing = (rival>strength[yy,xx]*1.24+10)
                plane[yy[losing],xx[losing]] = 0
    if jpeg and len(specs)>=2:
        # Restrict a brightness comparison to isolated pairs. A third line
        # of the same hue makes the paired-stroke assumption ambiguous.
        neighbours = [[] for s in specs]
        for i,s in enumerate(specs):
            if s["sticks"]:
                continue
            ha,sa,_ = colorsys.rgb_to_hsv(*s["rgb"])
            for j in range(i):
                if specs[j]["sticks"]:
                    continue
                hb,sb,_ = colorsys.rgb_to_hsv(*specs[j]["rgb"])
                gap = abs((ha-hb+.5)%1-.5)*360
                contrast = abs(np.subtract(s["rgb"],specs[j]["rgb"]) @ np.array([.299,.587,.114]))
                if min(sa,sb)>=.2 and gap<=(18 if contrast>=45 else 11):
                    neighbours[i].append(j)
                    neighbours[j].append(i)
        if any(len(g)>1 for g in neighbours) and notes is not None:
            notes.append("Several similar hues. Check assignments where strokes approach one another.")
        for i,g in enumerate(neighbours):
            if len(g)==1 and g[0]>i and len(neighbours[g[0]])==1:
                j = g[0]
                split_shades(image,[specs[i],specs[j]],[weights[i],weights[j]],notes)
    return weights


def split_shades(image,specs,weights,notes):
    """Use separated, locally paired strokes to resolve similar JPEG hues."""
    a,b = specs
    luma = np.array([.299,.587,.114],np.float32)
    target = np.array([a["rgb"],b["rgb"]]) @ luma
    if abs(target[0]-target[1])<11:
        return
    dark,light = np.argsort(target)
    gray = image @ luma
    union = np.maximum(*weights)
    strokes = []
    pairs = []
    for x,col in enumerate(union.T):
        here = []
        for i,j in runs(col>.17):
            # Split touching fringes at a substantial luminance valley.
            z = gray[i:j,x]
            bounds = [i]
            if len(z)>=4:
                peaks = np.flatnonzero((z[1:-1]>=z[:-2])&(z[1:-1]>z[2:]))+1
                for k in peaks:
                    if z[k]-max(z[:k].min(),z[k+1:].min())>35 and z[k]>min(target)+39:
                        bounds.append(i+k)
            for lo,hi in zip(bounds,bounds[1:]+[j]):
                tone = float(gray[lo:hi,x].min())
                if tone<max(target)+52 and col[lo:hi].sum()>.42:
                    here.append((lo,hi,tone))
        if len(here)==2:
            pairs.append(sorted(q[2] for q in here))
        strokes.append(here)
    if len(pairs)<max(12,.06*len(strokes)):
        return
    low,high = np.median(pairs,axis=0)
    if high-low<max(9,.38*np.ptp(target)) or max(abs(np.sort(target)-[low,high]))>44:
        return
    if notes is not None:
        notes.append(f"{a['name']} / {b['name']}: compared close JPEG hues by luminance. Check overlaps.")
    for x,here in enumerate(strokes):
        if not here or (len(here)==1 and len(pairs)<.56*len(strokes)):
            continue
        who = [dark if item[2]<(low+high)/2 else light for item in here]
        if len(here)==2 and abs(here[0][2]-here[1][2])>max(4,.28*(high-low)):
            who = [dark,light] if here[0][2]<here[1][2] else [light,dark]
        for owner,(i,j,tone) in zip(who,here):
            weights[owner][i:j,x] = union[i:j,x]
            weights[1-owner][i:j,x] = 0


def glyphs(plane):
    """Isolated letter-like components sharing a baseline. No OCR required."""
    h,w = plane.shape
    marks = plane>.26
    parent,parts = [],[]
    def root(i):
        while parent[i]!=i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    previous = []
    for y,row in enumerate(marks):
        active = []
        k = 0
        for a,b in runs(row):
            while k<len(previous) and previous[k][1]<a:
                k += 1
            connected = []
            for p in range(k,len(previous)):
                i,j,idx = previous[p]
                if i>b:
                    break
                connected.append(root(idx))
            idx = len(parent)
            if connected:
                idx = connected[0]
                for other in connected[1:]:
                    parent[other] = idx
            else:
                parent.append(idx)
            active.append((a,b,idx))
            parts.append((idx,y,a,b))
        previous = active
    components = {}
    for idx,y,a,b in parts:
        components.setdefault(root(idx),[]).append((y,a,b))
    small = []
    for piece in components.values():
        t,b = piece[0][0],piece[-1][0]+1
        if not 4<=b-t<=max(14,min(52,.115*h)):
            continue
        l = min(a for _,a,_ in piece)
        r = max(z for _,_,z in piece)
        if r-l>1.9*(b-t) or sum(z-a for _,a,z in piece)<5:
            continue
        # Letters often have an internal gap on some scanline.
        shape = len(piece)>b-t or any(len(runs(c))>1 for c in marks[t:b,l:r].T)
        small.append((l,t,r,b,shape,piece))
    small.sort(key=lambda item:item[0])
    remove = set()
    for i,(l,t,r,b,_,_) in enumerate(small):
        height = b-t
        neighbours = [i]
        end = r
        for j in range(i+1,len(small)):
            x,y,z,q,_,_ = small[j]
            if x-end>1.15*height+3:
                break
            if x>=end-1 and .46*height<=q-y<=1.7*height and abs(q-b)<=.45*height+1:
                neighbours.append(j)
                end = z
        if len(neighbours)>=3 and any(small[j][4] for j in neighbours):
            remove.update(neighbours)
    for i in sorted(remove):
        yield small[i]


def clean(plane,spec,dark,origin,exclusions):
    h,w = plane.shape
    l,t = origin
    for raw in exclusions+spec.get("exclude",[]):
        x0,y0,x1,y1 = rectangle(raw)
        plane[max(0,round(y0-t)):max(0,round(y1-t+1)),
              max(0,round(x0-l)):max(0,round(x1-l+1))] = 0
    if np.ptp(spec["rgb"])<18:
        if spec.get("remove_grid",True):
            # Repeated horizontal and vertical rules of the same grey value.
            # Keep darker data where visible across a lighter grid.
            rows = np.flatnonzero((plane>.25).mean(1)>.77)
            cols = np.flatnonzero((plane>.25).mean(0)>.77)
            rows = rows[(rows>3)&(rows<h-4)]
            cols = cols[(cols>3)&(cols<w-4)]
            if len(rows)>=2 and len(cols)>=2:
                level = np.median(plane[rows])
                aligned = cols[abs(np.median(plane[:,cols],axis=0)-level)<.075]
                if len(aligned)>=2 and level<.87:
                    plane[rows] = np.where(abs(plane[rows]-level)<.09,0,plane[rows])
                    plane[:,aligned] = np.where(abs(plane[:,aligned]-level)<.09,0,plane[:,aligned])
        for direction,img in enumerate((plane,plane.T)):
            bands = [(i,j) for i,j in runs((img>.25).mean(1)>.76)
                     if j-i<=6 and i>=4 and j<=len(img)-4]
            if not spec.get("remove_grid",True):
                continue
            for i,j in bands:
                # A long upright can be a measured stem; a single horizontal
                # stroke can itself be constant data.
                if direction and spec["sticks"] and not spec.get("remove_vertical_grid"):
                    continue
                if not direction and len(bands)==1 and not spec["sticks"] and "remove_grid" not in spec:
                    continue
                img[i:j] = 0
        pad = int(spec.get("frame_pad",2))
        if pad>0:
            plane[:,:pad] = plane[:,-pad:] = 0
            plane[:pad] = plane[-pad:] = 0
    if not spec.get("remove_legend",True):
        return
    # Remove a swatch before clearing the nearby text that identifies it.
    lettering = dark if spec["sticks"] else dark | (plane>.3)
    # A swatch is horizontal over many columns and followed by lettering.
    for y in np.flatnonzero((plane>.30).sum(1)>=10):
        col = np.flatnonzero(plane[y]>.30)
        if len(col)<10:
            continue
        for group in np.split(col,np.flatnonzero(np.diff(col)>4)+1):
            i,j = group[0],group[-1]+1
            if not 11<=j-i<=min(.24*w,140) or len(group)<.70*(j-i):
                continue
            u,v = max(0,y-7),min(h,y+8)
            nearby = lettering[u:v,j+2:min(w,j+66)]
            if nearby.any(0).sum()<5 or nearby.any(1).sum()<5 or nearby.sum()<10:
                continue
            # Reject pieces that continue diagonally outside the putative key.
            if ((plane[u:v,max(0,i-5):i]>.25).sum()>3 or
                (plane[u:v,j:j+5]>.25).sum()>3):
                continue
            if (plane[max(0,y-1):y+2,i:j]>.2).sum()>=.8*(j-i):
                if spec["sticks"]:
                    # Filled or adjacent bars have substantial ink above or
                    # below a horizontal run. Do not carve holes in them.
                    flank = plane[[max(0,y-4),min(h-1,y+4)],i:j]
                    if (flank>.23).any(0).mean()>.30:
                        continue
                    # A horizontal legend key may nearly touch a tall stem.
                    # Erase only the key, keeping the shaft below it.
                    plane[max(0,y-1):y+2,max(0,i-1):j+1] = 0
                else:
                    plane[u:v,max(0,i-1):j+1] = 0

    if spec["sticks"]:
        return
    # Only run the connected-component pass where there are competing marks.
    if ((plane>.25).sum(0)>3).sum()>=3 and spec.get("remove_text",True):
        previous = None
        for x,y,r,b,_,piece in glyphs(plane):
            if previous is not None:
                end,top,bottom = previous
                # Compression can break a single letter into pieces that
                # are too small to classify alone. Only clear the word gap.
                if 0<x-end<=1.2*(b-y)+3 and abs(bottom-b)<=.45*(b-y)+1:
                    plane[min(top,y):max(bottom,b),end:x] = 0
            for row,a,z in piece:
                plane[max(0,row-1):row+2,max(0,a-1):z+1] = 0
            previous = r,y,b


def sticks(plane,spec,baseline,image=None):
    """Return one (centre, tip, width) per supported column group."""
    h,w = plane.shape
    min_height = int(spec.get("min_height",3))
    bridge = int(spec.get("bridge_px",max(4,min(12,round(h*.018)))))
    near = float(spec.get("base_tolerance_px",max(5,h*.04)))
    visible = plane>=float(spec.get("threshold",.26))
    length = np.zeros(w)
    tips = np.zeros(w)
    mass = np.zeros(w)
    for x in np.flatnonzero(visible.sum(0)>=min_height):
        ys = np.flatnonzero(visible[:,x])
        chunks = np.split(ys,np.flatnonzero(np.diff(ys)>bridge+1)+1)
        for rows in chunks:
            a,b = rows[0],rows[-1]
            if not spec.get("floating") and not a-near<=baseline<=b+near:
                continue
            if len(rows)<min_height or len(rows)<.5*(b-a+1):
                continue
            weights = plane[rows,x]
            core = rows[weights>=.48*np.quantile(weights,.85)]
            tip = core[0] if abs(core[0]-baseline)>=abs(core[-1]-baseline) else core[-1]
            if abs(tip-baseline)>length[x]:
                length[x] = abs(tip-baseline)
                tips[x] = tip
                mass[x] = weights.sum()
    # At a compressed tip, luminance often survives farther than chroma.
    # Use contrast with the flanking background to locate that edge.
    if image is not None and spec.get("refine_tips",True):
        lum = image.mean(axis=2)
        colour = np.asarray(spec["rgb"],dtype=float)
        shade = colour-colour.mean()
        for i,j in runs(length>0):
            if j-i>5 or i<3 or j+3>w:
                continue
            left = lum[:,i-3:i-1].mean(1)
            right = lum[:,j+1:j+3].mean(1)
            bg = np.maximum(left,right)
            for x in range(i,j):
                good = (plane[:,x]>=.25)&(length[x]>3)
                if good.sum()<3:
                    continue
                contrast = bg-lum[:,x]
                min_contrast = max(15,.38*np.median(contrast[good]))
                # A neutral grid may take on the colour of a nearby JPEG
                # stroke. Check whether the same stripe spans most other rows.
                neutral = np.ptp(image[:,x],axis=1)<22
                gray_grid = ((abs(lum[:,x]-np.median(lum[good,x]))<12)&neutral&(lum[:,x]<231)).mean()>.60
                if j-i==1 and (np.median(contrast[good])<18 or
                               (gray_grid and np.ptp(spec["rgb"])>30 and length[x]<h*.4)):
                    length[x] = 0
                    continue
                tip = int(tips[x])
                sign = 1 if tip>baseline else -1
                for y in range(tip+sign,tip+5*sign,sign):
                    if not 0<=y<h or contrast[y]<min_contrast:
                        break
                    # Do not extend the tip along an unrelated crossing line.
                    sample = image[y,x].astype(float)
                    tint = sample-sample.mean()
                    if np.ptp(sample)>29 and (np.ptp(colour)<18 or
                            tint@shade < .73*np.linalg.norm(tint)*np.linalg.norm(shade)):
                        break
                    tips[x] = y
                    length[x] = abs(y-baseline)
    result = []
    for i,j in runs(length>0):
        step = int(spec.get("bar_width_px",j-i))
        if step<=0:
            raise ValueError("bar_width_px must be a positive integer")
        edge = list(range(i,j,step))+[j]
        if spec.get("split_touching") and "bar_width_px" not in spec and j-i>=6:
            candidates = np.flatnonzero(abs(np.diff(tips[i:j]))>max(3,h*.015))+i+1
            edge = [i]
            for c in candidates:
                if c-edge[-1]>=3 and j-c>=3:
                    edge.append(int(c))
            edge.append(j)
        for a,b in zip(edge,edge[1:]):
            cols = np.arange(a,b)
            strong = cols[mass[cols]>=.40*mass[cols].max()]
            centre = np.average(strong,weights=mass[strong])
            core = strong[mass[strong]>=.76*mass[strong].max()]
            tip = np.median(tips[core])
            if abs(tip-baseline)<min_height-1:
                continue
            result.append((float(centre),float(tip),float(len(strong))))
    return outline_stems(result,plane,spec,baseline)


def candidates(plane,threshold,multi,min_mass):
    """One weighted centre per vertical ink run. Work in narrow column tiles."""
    h,w = plane.shape
    points = [[] for _ in range(w)]
    for start in range(0,w,256):
        tile = plane[:,start:start+256]
        x,y = np.nonzero(tile.T>=threshold)
        if not len(x):
            continue
        first = np.r_[0,np.flatnonzero((np.diff(x)!=0)|(np.diff(y)!=1))+1]
        weight = tile[y,x].astype(float)
        mass = np.add.reduceat(weight,first)
        centres = np.add.reduceat(y*weight,first)/mass
        widths = np.diff(np.r_[first,len(x)])
        strengths = np.minimum(3,mass)*np.sqrt(np.maximum.reduceat(weight,first))
        for i in np.flatnonzero(mass>=min_mass):
            points[start+x[first[i]]].append((float(centres[i]),int(widths[i]),float(strengths[i])))
    if not multi:
        for col in points:
            if len(col)>1:
                strongest = max(q[2] for q in col)
                col[:] = [q for q in col if q[2]>=.27*strongest]
    return points


def side_centres(plane,path):
    """Locate steep sides by the centre of horizontal ink runs. Preserve extrema."""
    if len(path)<3 or not any(q[2]>=9 for q in path):
        return path
    # Effective width on locally shallow sections.
    xs=np.array([q[0] for q in path])
    ys=np.array([q[1] for q in path])
    width=np.array([q[2] for q in path])
    slope=np.gradient(ys,xs)
    mass=[]
    for i in np.flatnonzero((abs(slope)<1.5)&(width<9)):
        x,y,d=path[i];v=int(round(y))
        mass.append(plane[max(0,v-d):v+d+1,x].sum()/np.hypot(1,slope[i]))
    if not mass:
        return path
    radius=np.clip(.5*np.median(mass),.35,3)
    new=path.copy()
    for k in np.flatnonzero((width>=9)&(abs(slope)>3.5)):
        if k==0 or k==len(path)-1:
            continue
        x,y,d=path[k]
        prev,nxt=ys[k-1],ys[k+1]
        if xs[k+1]-xs[k-1]!=2 or (prev-y)*(nxt-y)>=0:
            continue
        lo=max(0,x-7);hi=min(plane.shape[1],x+8)
        v=int(round(y));rows=np.flatnonzero(plane[max(0,v-d):v+d+1,x]>.10)+max(0,v-d)
        rows=rows[(rows>=min(prev,nxt))&(rows<=max(prev,nxt))]
        if len(rows)<5:
            continue
        strips=plane[rows,lo:hi]
        c=x-lo
        valid=strips>.075
        left=c-np.cumprod(valid[:,:c][:,::-1],1).sum(1)
        right=c+np.cumprod(valid[:,c+1:],1).sum(1)
        idx=np.arange(len(rows))
        low=left+.5-strips[idx,left]
        high=right-.5+strips[idx,right]
        mid=(low+high)/2.
        center=np.where(high-low>radius*2+.45,np.where(mid>c,low+radius,high-radius),mid)
        dist=abs(center-c)
        if np.min(dist)>.27:
            continue
        support=dist<.22
        if support.any():
            value=float(np.average(rows[support],weights=.25-dist[support]))
            if abs(value-y)<d*.48 and plane[round(value),x]>.13:
                new[k]=(x,value,d)
    return new


def trace(plane, spec):
    """Link runs to locally extrapolated tracks, retaining gaps in the observations."""
    points = candidates(plane,spec.get("threshold",.13),spec.get("multi",False),spec.get("min_mass",.32))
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
    # Resolve overlapping tracks using length and local support.
    occupied = set()
    output = []
    def quality(tr):
        power = [plane[int(round(y)),x] for x,y,_ in tr]
        return len(tr)*(.25+float(np.mean(power)))

    for tr in sorted(tracks,key=quality,reverse=True):
        if len(tr)<spec.get("min_points",3):
            continue
        branch = []
        for i,(x,y,width) in enumerate(tr):
            if not multi and x in occupied:
                continue
            if spec.get("remove_whiskers") and 0<i<len(tr)-1 and width>max(9,typical*3):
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
        path = sorted(p for branch in output for p in branch)
        # Discard isolated alternatives inserted into holes by secondary tracks.
        # Do not interpolate. Preserve broad runs belonging to steep strokes.
        cuts = [0]
        for k,(p,q) in enumerate(zip(path,path[1:]),1):
            if abs(p[1]-q[1])>max(8,4*(q[0]-p[0])+.8*(p[2]+q[2])):
                cuts.append(k)
        cuts.append(len(path))
        if len(cuts)>2:
            pieces = [path[i:j] for i,j in zip(cuts,cuts[1:])]
            path = [p for piece in pieces if len(piece)>=max(4,spec.get("min_points",3))
                    or max(t[2] for t in piece)>max(16,4*typical) for p in piece]
        # A near-vertical change is often several columns wide. Anchor the
        # two sides to observed shelf pixels instead of creating a middle shelf.
        wide = np.array([p[2]>max(16,4*typical) for p in path])
        for i,j in runs(wide):
            if not i or j==len(path) or j-i>12:
                continue
            a,b = path[i-1],path[j]
            if b[0]-a[0]>j-i+3 or abs(a[1]-b[1])<.78*max(p[2] for p in path[i:j]):
                continue
            y0,y1 = sorted((a[1],b[1]))
            mid = plane[round(.85*y0+.15*y1):round(.15*y0+.85*y1),a[0]:b[0]+1]
            if not mid.size or not mid.any():
                continue
            transition = float(np.average(np.arange(a[0],b[0]+1),weights=mid.mean(0)))
            for k in range(i,j):
                x,y,width = path[k]
                anchor = a[1] if x<transition else b[1]
                rows = np.flatnonzero(plane[:,x]>=spec.get("threshold",.13))
                if rows.size and abs(rows-anchor).min()<=max(5,.08*width):
                    path[k] = (x,float(rows[abs(rows-anchor).argmin()]),width)
        # In a sharp peak the middle of a vertical run can lie far below
        # the visible apex. Use its supported outer edge at a true reversal.
        if spec.get("refine_peaks",True):
            ink_width = max(1,min(6,float(np.quantile([q[2] for q in path],.15)))) if path else 1
            old = path.copy()
            for k in range(1,len(old)-1):
                x,y,width = old[k]
                if width<max(7,2.5*ink_width) or old[k+1][0]-old[k-1][0]>3:
                    continue
                dy1,dy2 = old[k-1][1]-y,old[k+1][1]-y
                if dy1*dy2<=0 or min(abs(dy1),abs(dy2))<.5:
                    continue
                direction = 1 if dy1<0 else -1
                boundary = []
                for xx,yy,_ in old[k-1:k+2]:
                    for a,b in runs(plane[:,xx]>=spec.get("threshold",.13)):
                        if a-.5<=yy<b+.5:
                            boundary.append(b-1 if direction>0 else a)
                            break
                if len(boundary)<2:
                    continue
                # Require at least two supporting columns, discount stroke radius.
                edge = sorted(boundary,reverse=direction>0)[1]
                tip = float(edge-direction*max(.5,(ink_width-1)*.45))
                if 1<(tip-y)*direction<=width*.68 and plane[int(round(tip)),x]>=.1:
                    path[k] = (x,tip,width)
        if spec.get("refine_slopes",True):
            path = side_centres(plane,path)
        path = collapse_rings(path,spec,plane)
        output = [path] if path else []
    return output


def measure_width(image, paths, spec):
    """Estimate stroke width from optical density across locally isolated lines."""
    if "linewidth" in spec or "width" in spec or not paths:
        return
    path = max(paths,key=len)
    if len(path)<9:
        return
    x,y,height = np.array(path).T
    # Use two neighbours on either side to average pixel stair steps.
    slope = (y[4:]-y[:-4])/np.maximum(1,x[4:]-x[:-4])
    sample = (x[4:]-x[:-4]==4)&(abs(slope)<2.8)&(height[2:-2]<30)
    if sample.sum()<5:
        return
    u = x[2:-2][sample].astype(int)
    v = np.rint(y[2:-2][sample]).astype(int)
    rad = np.ceil(height[2:-2][sample]*.5+1)
    offset = np.arange(-int(rad.max()),int(rad.max())+1)[:,None]
    row = v+offset
    h = image.shape[0]
    inside = (abs(offset)<=rad)&(row>=0)&(row<h)
    rgb = image[row.clip(0,h-1),u].astype(np.float32)
    luma = np.array([.299,.587,.114],np.float32)
    expected = max(14,255-np.dot(spec["rgb"],luma))
    opacity = ((255-rgb@luma)/expected).clip(0,1)
    density = np.where(inside&(opacity>.075),opacity,0).sum(0)
    width = np.median(density/np.hypot(1,slope[sample]))
    if np.isfinite(width) and width>.1:
        spec["linewidth"] = float(max(.42,width))
