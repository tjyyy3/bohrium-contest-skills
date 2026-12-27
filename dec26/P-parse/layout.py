"""Order measured regions. A block points to source fragments, never to reconstructed PDF text."""
import bisect
import re
from collections import Counter
from statistics import median
from source import mid, union
from objects import objects, by_row

PAGENO = re.compile(r"^(?:[-–—]\s*)?(?:page\s*|第\s*)?(\d{1,5}|[ivxlcdm]{1,8})(?:\s*(?:of|/)\s*\d+|\s*页|\s*[-–—])?$",re.I)
LABEL = re.compile(r"^[（(]\s*([A-Z]?\d+(?:[.-]\d+)*[a-z]?)\s*[)）]$",re.I)
HEADING = re.compile(r"^(?:abstract|摘要|摘\s+要|references|bibliography|参考文献|introduction|conclusions?|discussion|methods?|results|acknowledg(?:e)?ments?|supplementary materials?|appendix(?: [A-Z])?|materials and methods|background|引言|实验方法|讨论|结论|致谢)\s*[:：]?$", re.I)
LEAD = re.compile(r"^(abstract|摘\s*要|key\s*words?|关键词|關鍵詞)\s*(?:[:：.—–\-]\s*|\s+)(\S.*)$",re.I)
NUMSEC = re.compile(r"^((?:\d+\.)*\d+|[IVX]+|[A-Z]\.\d+)[.)、]?\s+([^\d\s%±].*)$")
MATH = re.compile(r"[=≈≡∝≤≥≠∫∑∏∂√∇∞⇌→↔]|[+\-−*/×]\s*(?:\w|[([])")
END = re.compile(r"""[.!?。！？:：;；]["'”’）)\]]*$""")


def standard_size(lines):
    freq=Counter()
    for l in lines:
        freq[round(l["size"]*2)/2]+=min(55,len(l["text"].strip()))
    return freq.most_common(1)[0][0] if freq else 10


def margin_key(page,l):
    y=mid(l["bbox"])[1]/page["height"]
    t=l["text"].strip()
    if .075<y<.925 or len(t)>165 or HEADING.match(t) or NUMSEC.match(t):
        return ""
    return ("h/" if y<.5 else "f/")+re.sub(r"\s+"," ",re.sub(r"\d+","#",t.casefold()))


def margin(page,l,common,sz):
    t=l["text"].strip()
    y=mid(l["bbox"])[1]/page["height"]
    m=PAGENO.match(t)
    if m and (y<.07 or y>.925) and l["size"]<=sz*1.2:
        page["printed_labels"].append(m[1])
        return "page_number"
    if margin_key(page,l) in common and l["size"]<=sz*1.1:
        return "header" if y<.5 else "footer"
    if y<.055 and l["size"]<=sz*.85 and any(
            axis=="h" and 0<=pos-l["bbox"][3]<=sz*1.5 and right-left>page["width"]*.6
            for axis,pos,left,right in page["rules"]):
        page["notes"].append("rule_separated_header:"+l["id"])
        return "header"
    if y>.805 and (l["size"]<sz*.84 or re.match(r"^[*†‡§⁎]\s*\S",t)):
        return "footnote"
    return ""


def unit(kind,l,**extra):
    return dict(kind=kind,bbox=l["bbox"],parts=[l],**extra)


def script_runs(parts):
    runs=[(l,r) for l in parts for r in l["runs"] if r["text"].strip()]
    if not runs:
        return []
    words=all("flags" not in r for l,r in runs)
    # A word merging a base and a subscript can be taller than the actual main font.
    if words and len(runs)>=3:
        size=median(r["size"] for l,r in runs)
        y=median(r["base"] for l,r in runs)
    else:
        size=max(r["size"] for l,r in runs)
        y=median(r["base"] for l,r in runs if r["size"]>=.90*size)
    data=[]
    for l,r in runs:
        delta=r["base"]-y
        role="baseline"
        if r["size"]<.9*size and abs(delta)>size*(.21 if words else .14):
            role="superscript" if delta<0 else "subscript"
        elif r.get("flags",0)&1:
            role="superscript"
        data.append(dict(role=role,text=r["text"],bbox=r["bbox"],source_id=l["id"]))
    return sorted(data,key=lambda r:r["bbox"][0])


def equations(lines):
    labels=[l for l in lines if LABEL.match(l["text"].strip())]
    found=[]
    used=set()
    for l in sorted(lines,key=lambda v:(-v["size"],v["bbox"][0])):
        t=l["text"].strip()
        size=l["size"]
        if not MATH.search(t) or l["id"] in used or len(t)>155 or "direction" in l:
            continue
        if len(re.findall(r"[A-Za-z]{4,}",t))>3 or len(re.findall(r"[\u4e00-\u9fff]",t))>6:
            continue
        parts=[l]
        candidates=[r for r in lines if r["id"] not in used and r is not l and r not in labels
                    and abs(r["base"]-l["base"])<=.71*size and "direction" not in r]
        for r in sorted(candidates,key=lambda v:abs(v["bbox"][0]-l["bbox"][0])):
            b=union([q["bbox"] for q in parts])
            gap=max(r["bbox"][0]-b[2],b[0]-r["bbox"][2])
            if -.75*size<=gap<=1.45*size and (len(r["text"])<30 or MATH.search(r["text"])):
                parts.append(r)
        parts.sort(key=lambda q:q["bbox"][0])
        b=union([q["bbox"] for q in parts])
        label=min((r for r in labels if r["id"] not in used and abs(r["base"]-l["base"])<=.53*size
                   and r["bbox"][0]>=b[2]-1 and not any(
                     a not in parts and b[2]+1<a["bbox"][0]<r["bbox"][0] and
                     abs(a["base"]-l["base"])<size*.55 for a in lines)),
                  key=lambda r:r["bbox"][0],default=None)
        if not label and not re.search(r"[=≈≡∝≤≥≠∫∑∏∂√∇∞⇌→↔]",t):
            continue
        obj=dict(kind="equation",parts=parts,math_runs=script_runs(parts))
        notation=[]
        for run in obj["math_runs"]:
            op={"superscript":"^","subscript":"_"}.get(run["role"])
            notation.append(op+"{"+run["text"].strip()+"}" if op else run["text"])
        obj["geometry_notation"]="".join(notation)
        if label:
            obj["number"]=LABEL.match(label["text"].strip())[1]
            obj["number_id"]=label["id"]
            parts.append(label)
        obj["bbox"]=union([v["bbox"] for v in parts])
        used.update(v["id"] for v in parts)
        found.append(obj)
    return found,[l for l in lines if l["id"] not in used]


def identify(lines, page, sz):
    out=[]
    top=[l for l in lines if mid(l["bbox"])[1]<page["height"]*.32 and
         len(l["text"].strip())>=5 and not HEADING.match(l["text"].strip())]
    title=max(top,key=lambda l:l["size"],default=None) if page["page"]==1 else None
    if title and (title["size"]<sz*1.27 or NUMSEC.match(title["text"].strip()) or
                  sum(v["base"]<title["base"]-sz*1.6 and v["size"]<title["size"]*.9 for v in top)>=3):
        title=None
    front=bool(title)
    for l in sorted(lines,key=by_row):
        t=l["text"].strip()
        n=NUMSEC.match(t)
        large=l["size"]>sz*1.13
        bold=any(r.get("flags",0)&16 for r in l["runs"])
        if "direction" in l:
            item=unit("side_text",l)
        elif lead:=LEAD.match(t):
            kind="abstract_text" if lead[1].lower().startswith(("abstract","摘")) else "keywords"
            item=unit(kind,l,inline_heading=lead[1],payload=lead[2])
            front=False
        elif title and (l is title or (abs(l["base"]-title["base"])<title["size"]*2.4
                                       and l["size"]>=title["size"]*.94)):
            item=unit("title",l)
        elif HEADING.match(t) or (len(t)<110 and n and (large or bold or
              (len(t)<70 and not END.search(t) and not re.match(r"^\d{3,}",t)))):
            item=unit("heading",l,level=n[1].count(".")+1 if n else 1)
        elif re.match(r"^第[一二三四五六七八九十\d]+[章节]|^[一二三四五六七八九十]+、",t):
            item=unit("heading",l,level=2 if "节" in t[:6] else 1)
        elif front and title["base"]<l["base"]<title["base"]+sz*7 and len(t)<140 and not END.search(t):
            affiliation=re.search(r"universit|institut|laborator|colleg|department|academy|centr[e]|center|school|大学|研究|学院|医院|实验室|@|\d{5}",t,re.I)
            item=unit("affiliation_candidate" if affiliation else "author_candidate",l)
        elif (large or bold) and len(t)<85 and not END.search(t) and not re.match(r"^(?:\[|\d+\s*[.,%)])",t):
            item=unit("heading",l,level=1,heuristic="style")
        else:
            item=unit("text",l)
            if any(r["size"]<.90*l["size"] or r.get("flags",0)&1 for r in l["runs"]):
                runs=script_runs([l])
                if any(v["role"]!="baseline" for v in runs):
                    item["inline_runs"]=runs
        if item["kind"] in ("heading","text") and title and l["base"]>title["base"]:
            front=False
        out.append(item)
    return out


def gutters(units,w):
    # Left-edge modes must coexist at several heights. Indents alone are not a gutter.
    raw=[u for u in units if u["kind"]=="text" and 15<u["bbox"][2]-u["bbox"][0]<.56*w]
    groups=[]
    for u in sorted(raw,key=lambda a:a["bbox"][0]):
        if not groups or u["bbox"][0]-groups[-1][0]["bbox"][0]>.034*w:
            groups.append([])
        groups[-1].append(u)
    groups=[g for g in groups if len(g)>=2]
    if len(groups)<2:
        return []
    modes=[]
    for group in sorted(groups,key=len,reverse=True):
        start=median(u["bbox"][0] for u in group)
        if all(abs(start-x)>.145*w for x,g in modes):
            modes.append((start,group))
        if len(modes)==4:
            break
    modes.sort(key=lambda p:p[0])
    cuts=[]
    for (x,left),(z,right) in zip(modes,modes[1:]):
        if z-x>.68*w:
            continue
        ys=sorted(mid(a["bbox"])[1] for a in right)
        pairs=[]
        for a in left:
            b=a["bbox"]
            tol=max(10,b[3]-b[1])*1.3
            y=mid(b)[1]
            j=bisect.bisect_left(ys,y-tol)
            if j<len(ys) and ys[j]<=y+tol and b[2]<z-3:
                pairs.append(b[2])
        if len(pairs)>=2 and len(pairs)>=.36*min(len(left),len(right)):
            cuts.append(round(z-min(.045*w,(z-max(pairs))/2),3))
    return cuts


def reading_order(page, units):
    bands=[]
    ordered=[]
    width=page["width"]
    def emit(group,cuts):
        if not group:
            return
        bid=len(bands)+1
        bands.append(dict(band=bid,bbox=union([u["bbox"] for u in group]),gutters=cuts))
        for u in group:
            u["band"]=bid
            u["column"]=bisect.bisect_right(cuts,mid(u["bbox"])[0])+1 if cuts else 0
        ordered.extend(sorted(group,key=lambda u:(u["column"],u["bbox"][1],u["bbox"][0])))
    zones=[]
    def collect(zone):
        if not zone:
            return
        cuts=gutters(zone,width)
        # Synchronized paragraph gaps alone do not interrupt a stable column layout.
        if (cuts and zones and len(cuts)==len(zones[-1][1]) and zone[0]["kind"]!="heading"
                and all(abs(x-y)<width*.045 for x,y in zip(cuts,zones[-1][1]))):
            zones[-1][0].extend(zone)
        else:
            zones.append((zone,cuts))
    def section(zone,cuts):
        if not cuts:
            emit(zone,[])
            return
        buffer=[]
        for u in zone:
            b=u["bbox"]
            if any(b[0]<x-1 and b[2]>x+1 for x in cuts) or u["kind"] in ("title","author_candidate","affiliation_candidate"):
                emit(buffer,cuts)
                buffer=[]
                emit([u],[])
            else:
                buffer.append(u)
        emit(buffer,cuts)
    zone=[]
    floor=0
    size=page["body_size"]
    for u in sorted(units,key=lambda u:(u["bbox"][1],u["bbox"][0])):
        b=u["bbox"]
        # Split only if the empty horizontal strip is clear across the entire page.
        gap=b[1]-floor
        if zone and (gap>max(1.65*size,.018*page["height"]) or
                     (u["kind"]=="heading" and gap>1.15*size)):
            collect(zone)
            zone=[]
        floor=max(floor,b[3])
        if b[2]-b[0]>.585*width or u["kind"] in ("title","author_candidate","affiliation_candidate"):
            collect(zone)
            zone=[]
            zones.append(([u],[]))
        else:
            zone.append(u)
    collect(zone)
    for area,cuts in zones:
        section(area,cuts)
    page["bands"]=bands
    return ordered


def joinable(prev,cur):
    if prev["kind"]!="text" or cur["kind"]!="text" or prev["column"]!=cur["column"]:
        return False
    if prev["column"] and prev["band"]!=cur["band"]:
        return False
    a,b=prev["parts"][-1],cur["parts"][0]
    s=a["size"]
    if not (.62*s<b["base"]-a["base"]<1.62*s and abs(a["size"]-b["size"])<1.1):
        return False
    if b["bbox"][0]-a["bbox"][0]>s*.82 or re.match(r"^\s*(?:\[\d+\]|\d+\.|[•●])",b["text"]):
        return False
    return a["native"]==b["native"] or not END.search(a["text"].strip())


def pack(item, page_id, i, page):
    u=item.copy()
    parts=u.pop("parts")
    u.update(id=page_id+"-b"+str(i),page=page,source_ids=[l["id"] for l in parts])
    if "grid" in u:
        cells=u["grid"]["cells"]
        rows=["\t".join(c["text"] for c in cells if c["row"]==j) for j in range(1,u["grid"]["rows"]+1)]
        u["text"]="\n".join(([u["caption"]] if "caption" in u else [])+rows)
    else:
        u["text"]=(" " if u["kind"]=="equation" else "\n").join(l["text"] for l in parts)
    return u


def analyze(page, pid, common):
    page.update(id=pid,printed_labels=[])
    lines=page["lines"]
    sz=standard_size(lines)
    page["body_size"]=sz
    edge=[]
    body=[]
    for i,l in enumerate(lines,1):
        l["id"]=pid+"-s"+str(i)
        role=margin(page,l,common,sz)
        if role:
            edge.append(unit(role,l))
        else:
            body.append(l)
    items,rest=objects(page,body)
    eqs,rest=equations(rest)
    for eq in eqs:
        if page["method"]=="native":
            eq["script_basis"]="span_size_and_baseline"
        else:
            eq["script_basis"]="word_boxes_only"
            page["issues"].append("intra_word_scripts_unresolved:"+eq["parts"][0]["id"])
    ordered=reading_order(page, items+eqs+identify(rest,page,sz))
    grouped=[]
    for u in ordered:
        if grouped and joinable(grouped[-1],u):
            prev=grouped[-1]
            prev["parts"].extend(u["parts"])
            prev["bbox"]=union([prev["bbox"],u["bbox"]])
            if "inline_runs" in u:
                prev.setdefault("inline_runs",[]).extend(u["inline_runs"])
        else:
            grouped.append(u)
    page["blocks"]=[pack(u,pid,j,page["page"]) for j,u in enumerate(grouped+sorted(edge,key=lambda v:v["bbox"][1]),1)]
    page["reading_order"]=[b["id"] for b in page["blocks"][:len(grouped)]]
    page["margins"]=[b["id"] for b in page["blocks"][len(grouped):]]
    for key in ("rules","drawings"):
        page.pop(key,None)
    page["issues"]=sorted(set(page["issues"]))
    return page
