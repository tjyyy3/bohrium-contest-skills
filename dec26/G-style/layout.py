"""Simple process strips. No graph edges or scientific labels are inferred."""
import math
from itertools import combinations
from xml.etree import ElementTree as ET
from artwork import SVG, number, require, view, box, place, tag, token


def add_text(root, text, x, y, size, fill, face, group, anchor="middle"):
    t = ET.SubElement(root, SVG+"text", {
        "x":number(x),"y":number(y),"font-size":number(size),"fill":fill,
        "font-family":face.family,"text-anchor":anchor,"data-for":group,
        "font-kerning":"none","font-variant-ligatures":"none",
        "{http://www.w3.org/XML/1998/namespace}space":"preserve"})
    t.text = text


def luminance(hex_color):
    def linear(c):
        v = c/255
        return v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4
    return sum(w*linear(int(hex_color[i:i+2],16)) for w,i in zip((.2126,.7152,.0722),(1,3,5)))


def flow(fig, style, assets, face):
    nodes, direction = fig["nodes"], fig["direction"]
    require(direction in ("lr","rl","tb","bt"), "use source for a non-linear layout")
    horizontal = direction in ("lr","rl")
    reverse = direction in ("rl","bt")
    size, small, head = (style[k] for k in ("size","small","heading"))
    icon, margin, gap, sw = (style[k] for k in ("icon","margin","gap","stroke"))
    palette = style["palette"]
    paper, ink, muted, line = (palette[k] for k in ("paper","ink","muted","line"))
    title = fig.get("title","")
    heading_h = head*1.75 if title else 0
    ids = [n["id"] for n in nodes]
    pairs = list(zip(ids,ids[1:]))
    links = {}
    if fig.get("connect"):
        require("edges" not in fig,"choose connect or edges")
        links = dict.fromkeys(pairs,"")
    for edge in fig.get("edges",[]):
        pair = (str(edge["from"]),str(edge["to"]))
        require(pair in pairs and pair not in links,"explicit adjacent edges only. Use a source SVG for branches or loops")
        links[pair] = edge.get("label","")
    max_edge = max([0]+[face.width(label,small) for label in links.values()])
    gap = max(gap, (max_edge+20 if horizontal else 2*small+8), 10*sw+20)
    blocks = []
    for n in nodes:
        lines = []
        for text,fs,fill in [(n["label"],size,ink),(n.get("detail",""),small,muted)]:
            if not text:
                continue
            rows = n.get("breaks") if fs==size and text==n["label"] else None
            if rows:
                require("".join(rows)==text,"breaks changed the scientific label")
            else:
                rows = face.lines(text,fs,style["label_width"])
            lines.extend((v,fs,fill) for v in rows)
        blocks.append(lines)
    max_w = max([0]+[face.width(t,fs) for block in blocks for t,fs,_ in block])
    max_h = max(sum(1.45*fs for _,fs,_ in block) for block in blocks)
    if horizontal:
        cell_w = max(icon+8,max_w+12)
        cell_h = icon+(size*.65 if max_h else 0)+max_h
        body_w,body_h = cell_w*len(nodes)+gap*len(pairs),cell_h
    else:
        cell_w = icon+max(max_w+size if max_w else 0,max_edge+6)
        cell_h = max(icon,max_h+6)
        body_w,body_h = cell_w,cell_h*len(nodes)+gap*len(pairs)
    w = math.ceil(2*margin+max(body_w,face.width(title,head)+6))
    h = math.ceil(2*margin+body_h+heading_h)
    if "canvas" in fig:
        fw,fh = fig["canvas"]
        require(fw>=w and fh>=h,f"canvas too small. Need at least {w} × {h} at approved scale")
        w,h = fw,fh
    root = ET.Element(SVG+"svg", width=str(w),height=str(h),viewBox=f"0 0 {w} {h}",
                      attrib={"data-direction":direction,"data-figure":fig["id"]})
    ET.SubElement(root, SVG+"rect", width=str(w),height=str(h),fill=paper)
    if title:
        add_text(root,title,margin,margin+head,head,ink,face,"title","start")
    left,top = (w-body_w)/2, heading_h+(h-heading_h-body_h)/2
    centers = []
    for i,(n,lines) in enumerate(zip(nodes,blocks)):
        j = len(nodes)-1-i if reverse else i
        if horizontal:
            x = left+j*(cell_w+gap)+cell_w/2
            y = top+icon/2
            tx,ty = x,top+icon+size*.65
        else:
            x = left+icon/2
            y = top+j*(cell_h+gap)+cell_h/2
            tx,ty = left+icon+size, y-sum(1.45*fs for _,fs,_ in lines)/2
        # Place identical art on the same pixel phase across unequal page sizes.
        x,y = round(x-icon/2)+icon/2, round(y-icon/2)+icon/2
        if horizontal:
            tx = x
        centers.append((x,y))
        item = ET.SubElement(root,SVG+"g",{"id":"stage-"+n["id"]})
        item.append(place(assets[n["asset"]],n,[x-icon/2,y-icon/2,icon,icon]))
        for text,fs,fill in lines:
            add_text(item,text,tx,ty+fs,fs,fill,face,"node:"+n["id"],"middle" if horizontal else "start")
            ty += fs*1.45
    sign = -1 if reverse else 1
    for i,pair in enumerate(pairs):
        if pair not in links:
            continue
        x,y = centers[i]
        u,v = centers[i+1]
        start = (x+sign*(icon/2+10),y) if horizontal else (x,y+sign*(icon/2+9))
        end = (u-sign*(icon/2+10),v) if horizontal else (u,v-sign*(icon/2+9))
        a,b = end
        tip = min(5*sw,10)
        dx,dy = (sign*tip,0) if horizontal else (0,sign*tip)
        coords = [(a,b),(a-dx+dy*.48,b-dy-dx*.48),(a-dx-dy*.48,b-dy+dx*.48)]
        g = ET.SubElement(root,SVG+"g",{"data-from":pair[0],"data-to":pair[1]})
        ET.SubElement(g,SVG+"line", {"x1":number(start[0]),"y1":number(start[1]),
                      "x2":number(a-dx*.65),"y2":number(b-dy*.65),"stroke":line,"stroke-width":number(sw)})
        ET.SubElement(g,SVG+"polygon",points=" ".join(number(p)+","+number(q) for p,q in coords),fill=line)
        if links[pair]:
            add_text(g,links[pair],(x+u)/2 if horizontal else x+tip+5,
                     y-tip*.6-5 if horizontal else (y+v)/2+small*.32,
                     small, muted,face,"edge:"+str(i),"middle" if horizontal else "start")
    return root, {"directed_pairs":[list(k) for k in links]}


def measure(root, fig, face):
    page_x,page_y,w,h = view(root)
    parents = {el:p for p in root.iter() for el in p}
    regions = []
    skipped = []
    found = {}
    texts = {}
    def ancestors(el):
        while el is not None:
            yield el
            el = parents.get(el)
    for el in root.iter():
        key = el.get("data-node-id")
        if key is not None:
            require(key not in found,f"duplicate placed node {key}")
            found[key] = (el.get("data-role"),el.get("data-asset"))
        if key is None and tag(el)!="text":
            continue
        name = "object:"+key if key is not None else "text:"+el.get("id",str(len(regions)))
        if key is None:
            content = "".join(el.itertext())
            texts.setdefault(el.get("data-for"),[]).append(content)
            if not content.strip():
                continue
        inherited = list(ancestors(el))
        if any(set(a.attrib)&{"transform","clip-path","mask","style","display","opacity","visibility"}
               or (a is not root and tag(a)=="svg") for a in inherited):
            skipped.append(name)
            continue
        if key is not None:
            x,y,r,s = box(el.get("data-box"))
            region = (x,y,x+r,y+s)
        else:
            if (len(el) or el.get("font-family")!=face.family or
                any(k in el.attrib for k in ("dx","dy","textLength","rotate","font-weight","font-style","dominant-baseline"))
                or not all(k in el.attrib for k in ("x","y","font-size"))):
                skipped.append(name)
                continue
            size = float(el.get("font-size").removesuffix("px"))
            region = face.bounds(content,size,float(el.get("x")),float(el.get("y")),el.get("text-anchor","start"))
        a,b,c,d = region
        require(a>=page_x-.01 and b>=page_y-.01 and c<=page_x+w+.01 and d<=page_y+h+.01, f"clipped {name}")
        regions.append((name,region))
    expected = {n["id"]:(n["role"],n["asset"]) for n in fig["nodes"]}
    require(found==expected, "wrong node, count, role or asset")
    for (name,(a,b,c,d)),(other,(e,f,g,h2)) in combinations(regions,2):
        require(min(c,g)-max(a,e)<=0 or min(d,h2)-max(b,f)<=0, f"collision {name} / {other}")
    if not fig.get("source"):
        require(not skipped,"unmeasured layout")
        for n in fig["nodes"]:
            require("".join(texts.get("node:"+n["id"],[]))==n["label"]+n.get("detail",""),"lost or altered text")
        require("".join(texts.get("title",[]))==fig.get("title",""),"title changed")
    if fig["direction"]!="free" and not any(i.startswith("object:") for i in skipped):
        nodes = {name[7:]:q for name,q in regions if name.startswith("object:")}
        axis = int(fig["direction"] in ("tb","bt"))
        order = [nodes[n["id"]][axis]+nodes[n["id"]][axis+2] for n in fig["nodes"]]
        sign = -1 if fig["direction"] in ("rl","bt") else 1
        require(all(sign*(y-x)>0 for x,y in zip(order,order[1:])),"node direction mismatch")
    return {"checked_boxes":len(regions),"unmeasured":skipped,"viewBox":list(view(root))}
