"""File-based handoff. The input contract remains authoritative."""
import json
import re
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from artwork import require, view, svg_input, xml, tag


def load(path):
    def unique(items):
        d = {}
        for key,value in items:
            require(key not in d,f"duplicate JSON key {key!r}")
            d[key] = value
        return d
    return json.loads(Path(path).read_text("utf-8-sig"),object_pairs_hook=unique,
                      parse_constant=lambda v:require(False,"non-finite "+v))


def encoded(value):
    return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()


def relative(name):
    require(isinstance(name,str) and name and "\\" not in name and ":" not in name
            and all(p not in ("",".","..") for p in name.split("/")),f"expected relative output path: {name!r}")
    return name


def pixels(value):
    m = re.fullmatch(r"([0-9]+(?:[.][0-9]+)?)(px|in|mm|cm|pt|pc)?",value.strip())
    require(m is not None,"specify absolute SVG width and height for preview")
    return float(m[1])*{None:1,"px":1,"in":96,"mm":96/25.4,"cm":96/2.54,"pt":96/72,"pc":16}[m[2]]


def dimensions(root,scale):
    _,_,w,h = view(root)
    width = pixels(root.get("width",str(w)))
    height = pixels(root.get("height",str(h)))
    require(abs(width/height-w/h)<.001*max(1,w/h), "non-matching viewport, use native preview")
    size = round(width*scale),round(height*scale)
    require(min(size)>0 and size[0]*size[1]<=24_000_000,"choose a practical preview scale")
    return size


def check_png(data, size=None, probe=False):
    from PIL import Image, ImageChops
    with Image.open(BytesIO(data)) as im:
        require(im.format=="PNG" and (not size or im.size==size), "wrong PNG format or dimensions")
        rgba = im.convert("RGBA")
        if probe:
            return {"alpha":rgba.getchannel("A").getbbox()}
        paper = Image.new("RGB",im.size,"white")
        paper.paste(rgba,mask=rgba.getchannel("A"))
        diff = ImageChops.difference(paper,Image.new("RGB",im.size,paper.getpixel((0,0))))
        extent = diff.getbbox()
        require(extent is not None,"blank preview")
        return {"pixels":list(im.size),"ink":list(extent)}


def preview(data, face, scale, backend, probe=False):
    root = svg_input(data)
    w,h = dimensions(root,scale)
    # This temporary tree is never saved over the editable SVG.
    root.set("width",str(w))
    root.set("height",str(h))
    if backend!="native":
        face.outline(root)
    source = xml(root).encode()
    if backend=="auto":
        from importlib.util import find_spec
        backend = ("cairo" if find_spec("cairosvg") else
                   "rsvg" if shutil.which("rsvg-convert") else "fitz")
    if backend=="fitz":
        import fitz
        risky = {"mask","clipPath","filter","pattern","marker","use","linearGradient","radialGradient"}
        require(not any(tag(e) in risky for e in root.iter()),"use cairo or rsvg for advanced SVG effects")
        with fitz.open(stream=source,filetype="svg") as doc:
            page = doc[0]
            matrix = fitz.Matrix(w/page.rect.width,h/page.rect.height)
            result = page.get_pixmap(matrix=matrix,alpha=True).tobytes("png")
    elif backend=="rsvg":
        result = subprocess.run(["rsvg-convert","--width",str(w),"--height",str(h)],
                                input=source,capture_output=True,check=True,timeout=50).stdout
    else:
        import cairosvg
        result = cairosvg.svg2png(bytestring=source,output_width=w,output_height=h)
    return result,dict(check_png(result,(w,h),probe),backend=backend)


def check_art(key, asset, face, backend):
    art = svg_input(asset["svg"].encode())
    x,y,w,h = view(art)
    # Render around the declared frame so an overhanging path is visible to the test.
    side = max(w,h)*1.4
    px,py = x+(w-side)/2,y+(h-side)/2
    art.set("viewBox",f"{px} {py} {side} {side}")
    art.set("width","420")
    art.set("height","420")
    _,audit = preview(xml(art).encode(),face,1,backend,True)
    require(audit["alpha"], f"empty or outside declared viewBox: {key}")
    a,b,c,d = audit["alpha"]
    sx,sy = w*420/side,h*420/side
    require(a>=209-sx/2 and b>=209-sy/2 and c<=211+sx/2 and d<=211+sy/2,
            f"art crosses viewBox: {key}")
    return audit


def check_slots(data, root, names):
    from PIL import Image
    with Image.open(BytesIO(data)) as im:
        x0,y0,w,h = view(root)
        sx,sy = im.width/w,im.height/h
        drawn = []
        for el in root.iter():
            k = el.get("data-node-id")
            if k is None or "object:"+k in names:
                continue
            x,y,r,s = [float(v) for v in el.get("data-box").split()]
            region = im.crop((round((x-x0)*sx),round((y-y0)*sy),round((x+r-x0)*sx),round((y+s-y0)*sy)))
            # Solid tiles may be legitimate. Flag them for review rather than certifying visibility.
            if all(hi==lo for lo,hi in region.convert("RGBA").getextrema()):
                drawn.append(k)
        return drawn


def expand(value, known):
    if isinstance(value,str) and value.startswith("@"):
        require(value[1:] in known,f"unknown output binding {value}")
        return known[value[1:]]
    if isinstance(value,dict):
        return {k:expand(v,known) for k,v in value.items()}
    if isinstance(value,list):
        return [expand(v,known) for v in value]
    return value


def contract_check(case, result):
    require(isinstance(result,dict) and result.get("case_id")==case["case_id"],"missing or mismatched case_id")
    contract = case.get("output_contract",{})
    if not isinstance(contract,(dict,list)):
        return "read prose contract manually"
    if isinstance(contract,list):
        contract = {"required":contract}
    spec = contract.get("result_schema",contract.get("result_json",contract))
    if not isinstance(spec,dict):
        spec = contract
    if isinstance(spec.get("schema"),dict):
        spec = spec["schema"]
    status = []
    fields = spec.get("required_fields",spec.get("required",[]))
    if isinstance(fields,dict):
        fields = [{"name":k,"type":v} for k,v in fields.items()]
    extras = spec.get("fields",[])
    if isinstance(extras,dict):
        extras = [dict(v,name=k) if isinstance(v,dict) else {"name":k,"type":v} for k,v in extras.items()]
    types = {"string":str,"array":list,"list":list,"object":dict,"dict":dict,
             "integer":int,"boolean":bool,"number":(float,int),"str":str,"int":int}
    for f in (fields if isinstance(fields,list) else []) + (extras if isinstance(extras,list) else []):
        if isinstance(f,str):
            f = {"name":f}
        if not isinstance(f,dict) or not ("name" in f or "key" in f):
            status.append("unparsed field")
            continue
        key = f.get("name",f.get("key"))
        if f.get("required",True):
            require(key in result,f"missing contract field {key}")
        kind = f.get("type")
        if key in result and isinstance(kind,str) and kind in types:
            v = result[key]
            require(isinstance(v,types[kind]) and (type(v)!=bool or kind=="boolean"),f"wrong type: {key}")
        if key in result and "enum" in f:
            require(result[key] in f["enum"], f"invalid enum: {key}")
    if "properties" in spec or "$schema" in spec or "oneOf" in spec:
        def local(obj):
            if isinstance(obj,dict):
                for key,val in obj.items():
                    if key in ("$ref","$dynamicRef","$recursiveRef"):
                        require(isinstance(val,str) and val.startswith("#"), "use self-contained schema")
                    local(val)
            elif isinstance(obj,list):
                for v in obj:
                    local(v)
        local(spec)
        import jsonschema
        cls = jsonschema.validators.validator_for(spec)
        cls.check_schema(spec)
        error = next(cls(spec).iter_errors(result),None)
        require(error is None, f"schema failure: {error.message[:240]}" if error else "")
        status.append("schema")
    elif fields or extras:
        status.append("named fields only")
    else:
        status.append("case_id only")
    return ", ".join(status)+"; review file rules and prose"


def finish(case, bindings, known, paths):
    result = expand(bindings,known)
    result.setdefault("case_id",case["case_id"])
    checked = contract_check(case,result)
    def walk(value):
        if isinstance(value,dict):
            for val in value.values():
                walk(val)
        elif isinstance(value,list):
            for val in value:
                walk(val)
        elif isinstance(value,str) and re.fullmatch(r"[^\n]+\.(?:svg|png|json|pdf|csv|jpe?g)",value,re.I):
            path = value.removeprefix("/app/output/")
            require(path in paths,"unresolved result path: "+value)
    walk(result)
    return encoded(result),checked
