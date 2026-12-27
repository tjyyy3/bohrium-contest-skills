"""Geometric tables and caption anchors. No cell filling or scientific interpretation."""
import re
from collections import defaultdict
from statistics import mean
from source import mid, union

TAB = re.compile(r"^\s*(?:table|tab\.?|表|续表)\s*([A-Z]?\d+(?:[.-]\d+)*|[IVXL]+|[一二三四五六七八九十]+)(?![a-z])", re.I)
FIG = re.compile(r"^\s*(?:fig(?:ure)?\.?|图)\s*([A-Z]?\d+(?:[.-]\d+)*[a-z]?|[IVXL]+|[一二三四五六七八九十]+)(?![a-z])", re.I)


def inside(b, q, pad=0):
    x,y = mid(b)
    return q[0]-pad <= x <= q[2]+pad and q[1]-pad <= y <= q[3]+pad


def overlap(a, b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))


def by_row(l):
    return l["base"], l["bbox"][0]


def rows(lines):
    out = []
    for l in sorted(lines,key=by_row):
        if not out or l["base"]-out[-1][0]["base"] > .4*l["size"]:
            out.append([])
        out[-1].append(l)
    return [sorted(group,key=lambda l:l["bbox"][0]) for group in out]


def components(count, edges):
    groups = list(range(count))
    def root(i):
        while groups[i]!=i:
            groups[i] = groups[groups[i]]
            i = groups[i]
        return i
    for i,j in edges:
        groups[root(i)] = root(j)
    out = defaultdict(list)
    for i in range(count):
        out[root(i)].append(i)
    return list(out.values())


def snap(strokes):
    clusters = []
    for k,left,right in sorted(strokes):
        if not clusters or k-clusters[-1][0][0]>1.8:
            clusters.append([])
        clusters[-1].append((k,left,right))
    return [(round(mean(o[0] for o in c),3), [(a,b) for k,a,b in c]) for c in clusters]


def covered(segments, a,b):
    cursor = a
    for x,y in sorted(segments):
        if x>cursor+2.5:
            break
        cursor = max(cursor,y)
    return cursor>=b-2.5


def grids(page):
    rules = page["rules"]
    if len(rules)>1800:
        page["issues"].append("dense_rules_review")
        return
    hs = [(i,*r[1:]) for i,r in enumerate(rules) if r[0]=="h"]
    vs = [(i,*r[1:]) for i,r in enumerate(rules) if r[0]=="v"]
    links = ((i,j) for i,y,a,b in hs for j,x,c,d in vs if a-2<=x<=b+2 and c-2<=y<=d+2)
    for group in components(len(rules),links):
        if len(group)<4:
            continue
        xx,yy = [snap([rules[i][1:] for i in group if rules[i][0]==a]) for a in "vh"]
        if len(xx)==len(yy)==2 and page.get("raster_regions"):
            l,r=xx[0][0],xx[1][0]
            t,b=yy[0][0],yy[1][0]
            if (r-l>40 and b-t>22 and all(covered(m,t,b) for _,m in xx)
                    and all(covered(m,l,r) for _,m in yy)):
                page.setdefault("framed_regions",[]).append([l,t,r,b])
        if min(len(xx),len(yy))<3:
            continue
        x,y = [[k for k,_ in axis] for axis in (xx,yy)]
        if len(x)*len(y)>3200:
            page["issues"].append("dense_grid_review")
            continue
        if not all(covered(xx[i][1],y[0],y[-1]) and covered(yy[i][1],x[0],x[-1]) for i in (0,-1)):
            page["notes"].append("open_frame_skipped")
            continue
        nr,nc = len(y)-1,len(x)-1
        missing = []
        for i in range(nr):
            for j in range(nc):
                k = i*nc+j
                if i and not covered(yy[i][1],x[j],x[j+1]):
                    missing.append((k,k-nc))
                if j and not covered(xx[j][1],y[i],y[i+1]):
                    missing.append((k,k-1))
        cells = []
        for c in components(nr*nc,missing):
            rr,cc = zip(*(divmod(k,nc) for k in c))
            a,b,r,d = min(cc),min(rr),max(cc)+1,max(rr)+1
            if (r-a)*(d-b)!=len(c):
                page["issues"].append("irregular_merge_review")
                cells = []
                break
            cells.append(dict(row=b+1,col=a+1,rowspan=d-b,colspan=r-a,bbox=[x[a],y[b],x[r],y[d]]))
        if cells:
            yield dict(strategy="intersecting_rules",rows=nr,columns=nc,cells=cells,
                       bbox=[x[0],y[0],x[-1],y[-1]])


def caption(l, regex):
    t=l["text"].strip()
    m=regex.match(t)
    if m and not re.match(r"\s+(shows?|illustrates?|presents?|lists?|reports?|summarizes?|is|was)\b",t[m.end():],re.I):
        return m.group(1)
    if regex is TAB:
        m=re.match(r"续表\s*(\d*)",t)
        if m:
            return m.group(1) or "?"
    return ""


def connect(grid, lines, page):
    for cell in grid["cells"]:
        cell["source_ids"]=[]
        cell["text"]=""
    for l in sorted(lines,key=by_row):
        cell = next((c for c in grid["cells"] if inside(l["bbox"],c["bbox"])),None)
        if cell is None:
            page["issues"].append("unassigned_cell")
            continue
        cell["source_ids"].append(l["id"])
        cell["text"] += ("\n" if cell["text"] else "")+l["text"]
        if l["bbox"][0]<cell["bbox"][0]-3 or l["bbox"][2]>cell["bbox"][2]+3:
            page["issues"].append("cell_boundary_review")
    if not lines or not any(c["source_ids"] for c in grid["cells"]):
        page["issues"].append("table_text_unreadable")


def aligned(cap, active, page):
    """Require a caption, nearby aligned columns and numeric support. Leave uncertain rows in place."""
    # A parallel prose column crossing the caption baseline is outside this table.
    x0,x1=0,page["width"]
    w=page["width"]
    y=cap["base"]
    for other in active:
        b=other["bbox"]
        if other is cap or abs(other["base"]-y)>.86*cap["size"] or b[2]-b[0]<w*.12:
            continue
        parallel=[l for l in active if abs(l["bbox"][0]-b[0])<w*.022 and l["bbox"][2]-l["bbox"][0]>w*.12
                  and abs(l["base"]-y)<160]
        if len(parallel)<3 or not (any(l["base"]<y-5 for l in parallel) and any(l["base"]>y+5 for l in parallel)):
            continue
        if b[0]>cap["bbox"][2]+3:
            x1=min(x1,b[0]-4)
        elif b[2]<cap["bbox"][0]-3:
            x0=max(x0,min(cap["bbox"][0]-12,max(l["bbox"][2] for l in parallel)+3))
    below=[l for l in active if y+3<l["base"]<y+page["height"]*.47 and x0<=mid(l["bbox"])[0]<=x1]
    groups = []
    for row in rows(below):
        prev = groups[-1][0] if groups else cap
        if (len(row)<2 or len(row)>16 or row[0]["base"]-prev["base"]>max(29,prev["size"]*2.6)
                or any(len(l["text"])>60 for l in row)):
            break
        if groups and (len(row)!=len(groups[0]) or any(
                min(abs(l["bbox"][i]-m["bbox"][i]) for i in (0,2))>max(13,l["size"]*1.75)
                for l,m in zip(row,groups[0]))):
            break
        groups.append(row)
    if len(groups)<2 or sum(bool(re.search(r"\d",l["text"])) for rr in groups for l in rr)<2:
        return None
    cells = [dict(row=i+1,col=j+1,rowspan=1,colspan=1,bbox=l["bbox"],text=l["text"],source_ids=[l["id"]])
             for i,row in enumerate(groups) for j,l in enumerate(row)]
    return dict(strategy="alignment_candidate", rows=len(groups),columns=len(groups[0]),cells=cells,
                bbox=union([c["bbox"] for c in cells])),[l for row in groups for l in row]


def table(grid, parts, cap=None):
    info = dict(kind="table", grid=grid, bbox=grid["bbox"], parts=parts)
    if cap:
        t = cap["text"]
        info.update(caption=t, number=caption(cap,TAB),caption_ids=[cap["id"]],
                    continued=bool(re.search(r"续|cont(?:inued|\.|['’]d)",t,re.I)),
                    bbox=union([cap["bbox"],grid["bbox"]]), parts=[cap]+parts)
    return info


def gap(a,b):
    return max(0,a[1]-b[3],b[1]-a[3])


def objects(page, lines):
    used = set()
    found = []
    caps = [l for l in lines if caption(l,TAB)]
    for grid in grids(page):
        b=grid["bbox"]
        parts=[l for l in lines if l["id"] not in used and inside(l["bbox"],b)]
        cap=min((l for l in caps if l["id"] not in used and l not in parts and
                 overlap(l["bbox"],b) and gap(b,l["bbox"])<=54),
                key=lambda l:gap(b,l["bbox"]),default=None)
        raster=any(inside(b,q) for q in page.get("raster_regions",[]))
        if not cap and len(parts)<3 and not (raster and grid["rows"]>=3):
            continue
        if raster:
            grid["strategy"]="raster_rules"
            page["issues"].append("review_raster_grid")
        connect(grid,parts,page)
        if not parts:
            grid["text_state"]="unreadable"
        elif raster:
            grid["text_state"]="verify_against_pixels"
        obj=table(grid,parts,cap)
        found.append(obj)
        used.update(l["id"] for l in obj["parts"])
    for cap in caps:
        if cap["id"] in used:
            continue
        candidate=aligned(cap,[l for l in lines if l["id"] not in used],page)
        if candidate:
            grid,parts=candidate
            page["issues"].append("review_aligned_table")
            obj=table(grid,parts,cap)
            found.append(obj)
            used.update(l["id"] for l in obj["parts"])
    tables=[t["grid"]["bbox"] for t in found]
    areas=[]
    for kind,boxes in (("image",page["images"]),("vector",page["drawings"]),
                       ("raster_frame",page.get("framed_regions",[]))):
        for b in boxes:
            if (b[2]-b[0]<24 or b[3]-b[1]<14 or
                (b[2]-b[0])*(b[3]-b[1])>page["width"]*page["height"]*.82 or
                any(inside(b,q) for q in tables)):
                continue
            areas.append((kind,b))
    paired = set()
    for l in lines:
        if l["id"] in used:
            continue
        num = caption(l,FIG)
        is_tab = caption(l,TAB)
        if not num and not is_tab:
            continue
        b=l["bbox"]
        candidates=[(k,q) for k,q in areas if overlap(q,b)>0 and gap(q,b)<45 and
                    (q[3]<=b[1]+4 or b[3]<=q[1]+4) and tuple(q) not in paired]
        obj=dict(kind="table_caption" if is_tab else "figure",caption=l["text"],
                 caption_ids=[l["id"]], bbox=b, parts=[l],number=is_tab or num)
        if candidates:
            k,q=min(candidates,key=lambda pair:gap(b,pair[1]) + (8 if pair[1][1]>b[3] else 0))
            obj["region"] = dict(kind=k,bbox=q)
            if k=="raster_frame":
                page["issues"].append("review_figure_frame:"+l["id"])
            paired.add(tuple(q))
            obj["bbox"] = union([q,b])
        else:
            obj["region_status"]="caption_only"
            page["issues"].append("caption_only:"+l["id"])
        if is_tab:
            page["issues"].append("table_grid_unresolved:"+l["id"])
        found.append(obj)
        used.add(l["id"])
    for kind,b in areas:
        if kind=="image" and tuple(b) not in paired:
            found.append(dict(kind="image",bbox=b,parts=[],region=dict(kind=kind,bbox=b)))
    return found, [l for l in lines if l["id"] not in used]
