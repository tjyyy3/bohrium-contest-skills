"""Portable assets and local edits of existing scientific SVGs."""
import base64
import hashlib
import io
import math
import re
from copy import deepcopy
from xml.etree import ElementTree as ET
from lettering import SVG, number

XLINK = "{http://www.w3.org/1999/xlink}"
ET.register_namespace("", SVG[1:-1])
ET.register_namespace("xlink", XLINK[1:-1])
COLOR = re.compile(r"#[a-fA-F0-9]{6}")
URI = re.compile(r"url\(\s*['\"]?#([\w.:-]+)['\"]?\s*\)")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ident(value):
    value = str(value)
    require(re.fullmatch(r"[\w.-]+", value) and value not in (".",".."), f"unsafe or empty id {value!r}")
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def xml(el):
    return ET.tostring(el, encoding="unicode")


def tag(el):
    return el.tag.rsplit("}", 1)[-1]


def box(value):
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value.strip())
    require(len(value)==4, "expected x y width height")
    x,y,w,h = map(float, value)
    require(all(map(math.isfinite,(x,y,w,h))) and w>0 and h>0, "non-positive or invalid box")
    return x,y,w,h


def view(root):
    if "viewBox" in root.attrib:
        return box(root.get("viewBox"))
    return box([0,0,root.get("width","").removesuffix("px"),root.get("height","").removesuffix("px")])


def svg_input(data):
    require(not re.search(br"<!ENTITY|<!DOCTYPE|<\?xml-stylesheet", data, re.I), "use self-contained plain SVG")
    root = ET.fromstring(data)
    require(root.tag == SVG+"svg", "SVG namespace required")
    ids = set()
    refs = set()
    for el in root.iter():
        require(tag(el) not in ("script","foreignObject","style","animate","animateTransform","set","a"),
                f"flatten active, CSS or interactive element {tag(el)} first")
        if "id" in el.attrib:
            name = el.get("id")
            require(name not in ids, f"duplicate id {name}")
            ids.add(name)
        for k,v in el.attrib.items():
            key = k.rsplit("}",1)[-1].lower()
            require(not key.startswith("on") and "@import" not in v.lower(), "active SVG content")
            if key=="href":
                if v.startswith("#"):
                    refs.add(v[1:])
                else:
                    require(tag(el)=="image" and v.startswith(("data:image/png;base64,","data:image/jpeg;base64,")),
                            "embed approved PNG or JPEG, no external reference")
            if "url(" in v.lower():
                require("url(" not in URI.sub("",v).lower(), "external or malformed resource")
                refs.update(URI.findall(v))
    require(not refs-ids, f"unresolved references {refs-ids}")
    view(root)
    return root


def token(value, style):
    if isinstance(value,str) and value.startswith("$"):
        value = style["palette"][value[1:]]
    require(isinstance(value,str) and (COLOR.fullmatch(value) or value=="none"), f"use #RRGGBB or palette key: {value}")
    return value


def patch(el, changes, style, face=None):
    for k,v in changes.items():
        require(k in ("fill","stroke","stroke-width","stroke-linecap","stroke-linejoin","font-family","font-size"),
                f"unsupported edit {k}")
        require(not re.search(r"(?:^|;)\s*"+re.escape(k)+r"\s*:",el.get("style","")), f"inline CSS overrides {k}, resolve first")
        if k in ("fill","stroke"):
            v = token(v,style)
        elif k in ("stroke-width","font-size"):
            require(0 < float(v) < 10000, "invalid width/size")
            v = number(float(v))
        elif k=="font-family":
            require(face and v=="$font", "font must refer to $font")
            v = face.family
        else:
            require(v in ("round","butt","square","bevel","miter"), "join/cap value")
        el.set(k,v)


def by_id(root, name):
    matches = [e for e in root.iter() if e.get("id")==name]
    require(len(matches)==1, f"expected one element with id {name!r}")
    return matches[0]


def prepare(key, spec, base, style):
    if isinstance(spec,str):
        spec = {"file":spec}
    extra = set(spec)-{"id","asset_id","file","origin","paint","sha256","evidence"}
    require(not extra, f"unsupported asset fields {extra}. Adapt the plan")
    p = base/spec["file"]
    raw = p.read_bytes()
    sha = digest(raw)
    require(spec.get("sha256",sha)==sha, f"changed source bytes: {key}")
    origin = spec.get("origin", "provided")
    require(origin in ("provided","generated","authored"), "asset origin not declared")
    if origin=="generated":
        require(spec.get("evidence"), f"{key} needs real generation source note")
    if p.suffix.lower()==".svg":
        art = svg_input(raw)
        require(not any(tag(e)=="text" for e in art.iter()), "separate lettering from icons before reuse")
        for name, edits in spec.get("paint",{}).items():
            patch(by_id(art,name),edits,style)
    else:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            require(im.format in ("PNG","JPEG") and im.getexif().get(274,1)==1, "upright PNG/JPEG only")
            width, height = im.size
            mime = im.format.lower()
            im.load()
            require(im.convert("RGBA").getchannel("A").getbbox(), f"transparent asset {key}")
        require(not spec.get("paint"),"cannot recolor raster as vector")
        art = ET.Element(SVG+"svg",viewBox=f"0 0 {width} {height}")
        el = ET.SubElement(art,SVG+"image",width=str(width),height=str(height),x="0",y="0")
        el.set(XLINK+"href","data:image/"+mime+";base64,"+base64.b64encode(raw).decode())
    # Carry the root presentation attributes into every placed group.
    require(not any(k in art.attrib for k in ("x","y","transform","clip-path")), "normalize icon root first")
    require(len(art)>0, f"empty asset {key}")
    bounds = view(art)
    for k in ("width","height","version","preserveAspectRatio"):
        art.attrib.pop(k,None)
    art.set("viewBox"," ".join(map(number,bounds)))
    payload = xml(art)
    return {"source":p.name,"sha256":sha,"origin":origin,"evidence":spec.get("evidence",""),
            "paint":spec.get("paint",{}),"render_sha256":digest(payload.encode()),"svg":payload}


def place(asset, node, rect):
    x,y,w,h = box(rect)
    payload = asset["svg"]
    require(digest(payload.encode())==asset["render_sha256"], "asset changed since approval")
    art = svg_input(payload.encode())
    u,v,aw,ah = view(art)
    s = min(w/aw,h/ah)
    dx,dy = x+(w-s*aw)/2-s*u, y+(h-s*ah)/2-s*v
    prefix = "a-"+node["id"]+"-"
    for el in art.iter():
        if el.get("id"):
            el.set("id",prefix+el.get("id"))
        for k,val in el.attrib.items():
            if k in ("href",XLINK+"href") and val.startswith("#"):
                val = "#"+prefix+val[1:]
            el.set(k, URI.sub(lambda m: "url(#"+prefix+m.group(1)+")",val))
    art.tag = SVG+"g"
    art.attrib.pop("viewBox")
    group = ET.Element(SVG+"g",{"id":"icon-"+node["id"],"data-node-id":node["id"],
                      "data-role":node["role"],"data-asset":node["asset"],
                      "data-art-hash":asset["render_sha256"],
                      "data-box":" ".join(map(number,(x,y,w,h)))})
    child = ET.SubElement(group,SVG+"g",transform=f"translate({number(dx)} {number(dy)}) scale({number(s)})")
    child.append(art)
    return group


def source_edit(fig, base, style, assets, face):
    raw = (base/fig["source"]).read_bytes()
    root = svg_input(raw)
    original = deepcopy(root)
    protected = {i:xml(by_id(root,i)) for i in fig.get("protect",[])}
    text_before = ["".join(t.itertext()) for t in root.iter(SVG+"text")]
    if fig.get("normalize_text"):
        for t in root.iter(SVG+"text"):
            require(not len(t), "normalize simple text only")
            patch(t,{"font-family":"$font","font-size":style["size"],"fill":"$ink"},style,face)
    for name, edits in fig.get("paint",{}).items():
        patch(by_id(root,name), edits, style,face)
    touched = set()
    for node in fig["nodes"]:
        if node["label"]:
            label = by_id(root,node["label_id"])
            require(tag(label)=="text" and "".join(label.itertext())==node["label"],
                    f"source label mismatch {node['id']}")
        target = node.get("target")
        new = place(assets[node["asset"]],node,node["box"])
        if target:
            require(target not in touched, "same target twice")
            touched.add(target)
            old = by_id(root,target)
            require(tag(old) in ("g","use","image","path","circle","rect","polygon","ellipse"),
                    "target must be isolated artwork")
            require(not any(tag(el) in ("text","title","desc") for el in old.iter()),"target contains protected text")
            parent = next(e for e in root.iter() if old in list(e))
            index = list(parent).index(old)
            parent.remove(old)
            new.set("id",target)
            new.tail = old.tail
            parent.insert(index,new)
        else:
            require(node.get("insert") is True, "set target for replacement or insert=true for a new slot")
            root.append(new)
    for i,old in protected.items():
        require(xml(by_id(root,i))==old, f"protected element changed: {i}")
    require(text_before==["".join(t.itertext()) for t in root.iter(SVG+"text")],"source text altered")
    require(root.attrib==original.attrib, "source page geometry changed")
    return root, {"source_sha256":digest(raw),"preserved":list(protected),"source_text":text_before,
                  "review":"inspect transformed coordinates, stroke extent, arrow routing and semantic mapping on source"}
