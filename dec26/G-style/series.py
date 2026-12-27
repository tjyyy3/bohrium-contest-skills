"""Series · read the original case, build from an explicit plan, verify on disk."""
import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from artwork import (ident, svg_input, digest, xml, prepare, view, source_edit,
                     require, COLOR, SVG)
from lettering import Typeface
from layout import flow, measure, luminance
from delivery import encoded, finish, load, relative, preview, check_art, check_slots

DEFAULT = {
    "palette":{"ink":"#16324C","paper":"#FFFFFF","line":"#44637A","muted":"#425F70"},
    "font":["DejaVu Sans","Liberation Sans","Arial"], "size":17, "small":14,
    "heading":22, "icon":110, "margin":26, "gap":56, "stroke":2,
    "label_width":184, "scale":2
}
DIRECTIONS = {"horizontal":"lr","vertical":"tb","left-to-right":"lr","top-to-bottom":"tb",
              "right-to-left":"rl","bottom-to-top":"bt","ltr":"lr","rtl":"rl",
              **{k:k for k in ("lr","rl","tb","bt","free")}}


def pick(d, *keys, default=None):
    values = [d[k] for k in keys if k in d]
    require(all(v==values[0] for v in values),f"conflicting aliases {keys}")
    return values[0] if values else default


def groups(data):
    return pick(data,"figures","figure_specs","drawings","diagrams",default=[])


def stages(f):
    return pick(f,"nodes","stages","steps","objects",default=[])


def scan(path):
    if path.suffix.lower()==".svg":
        root = svg_input(path.read_bytes())
        print(json.dumps({"svg":path.name,"viewBox":view(root),
              "colors":Counter(v for e in root.iter() for k,v in e.attrib.items() if k in ("fill","stroke")),
              "font":Counter(e.get("font-family","inherited") for e in root.iter(SVG+"text")),
              "size":Counter(e.get("font-size","inherited") for e in root.iter(SVG+"text")),
              "stroke_width":Counter(e.get("stroke-width") for e in root.iter() if e.get("stroke-width")),
              "ids":[e.get("id") for e in root.iter() if e.get("id")],
              "text":["".join(e.itertext()) for e in root.iter(SVG+"text")]},ensure_ascii=False))
        return
    data = load(path)
    print(json.dumps({"keys":list(data),"case_id":data.get("case_id"),"output_contract":data.get("output_contract")},ensure_ascii=False))
    for k,v in data.items():
        if isinstance(v,list) and v:
            print(k, len(v),list(v[0]) if isinstance(v[0],dict) else type(v[0]).__name__)
        elif isinstance(v,dict) and k!="output_contract":
            print(k,list(v))
    for f in groups(data):
        if isinstance(f,dict):
            print("figure",pick(f,"id","figure_id"),"stages",len(stages(f)),
                  "direction",pick(f,"layout","orientation", "direction"))


def rules(data, prior, fonts):
    style = dict(prior.get("style",DEFAULT))
    given = dict(pick(data,"style","style_rules",default={}))
    for src,dest in (("font_family","font"),("font_size","size"),("stroke_width","stroke")):
        if src in given:
            require(dest not in given,"duplicate style key "+src)
            given[dest] = given.pop(src)
    if isinstance(given.get("font"),str):
        given["font"] = [given["font"]]
    for k,v in given.items():
        require(k in DEFAULT,f"unknown style rule {k}")
        if k=="palette":
            v = {**style[k],**v}
            require(all(COLOR.fullmatch(c) for c in v.values()),"use six-digit RGB")
        if prior and k!="font":
            require(style[k]==v,f"locked style changed: {k}")
        style[k] = v
    for k,v in style.items():
        if k not in ("palette","font"):
            require(type(v) in (int,float) and math.isfinite(v) and 0<v<10000,"invalid style "+k)
    require(isinstance(style["font"],list),"use a list of accepted font families")
    face = Typeface(style["font"],fonts)
    if prior:
        require(prior["style"]["font"]==face.names,"locked font unavailable, supply the approved font")
    style["font"] = face.names
    return style,face


def inventory(data, prior, base, style):
    assets = dict(prior.get("assets",{}))
    for k,v in assets.items():
        require(digest(v["svg"].encode())==v["render_sha256"],f"damaged locked asset {k}")
    given = data.get("assets",{})
    if isinstance(given,list):
        entries = [(ident(pick(v,"id","asset_id",default="")),v) for v in given]
    else:
        entries = list(given.items())
    require(len(dict(entries))==len(entries),"duplicate asset ids")
    for key,spec in entries:
        asset = prepare(ident(key),spec,base,style)
        if key in assets:
            require(assets[key]["render_sha256"]==asset["render_sha256"] and
                    assets[key]["sha256"]==asset["sha256"],"locked asset changed: "+key)
        else:
            assets[key] = asset
    mapping = dict(prior.get("mapping",{}))
    raw = pick(data,"mapping","asset_mapping",default={})
    if isinstance(raw,list):
        pairs = [(m["role"],m["asset_id"]) for m in raw]
        require(len(pairs)==len(dict(pairs)),"duplicate role")
        raw = dict(pairs)
    for key,asset in raw.items():
        require(asset in assets,f"unknown asset {asset}")
        require(key not in mapping or mapping[key]==asset,"locked role changed: "+key)
        mapping[key] = asset
    return assets,mapping


PLAN_KEYS = set("""case_id output_contract result lock_fields style style_rules assets mapping asset_mapping
    figures figure_specs drawings diagrams figure_count asset_counts role_counts recipe style_file formats""".split())
FIGURE_KEYS = set("""id figure_id direction orientation layout source source_svg nodes stages steps objects
    count counts title connect edges canvas paint normalize_text protect svg png required_outputs""".split())
NODE_KEYS = set("""id node_id stage_id label text role object_type stage asset asset_id detail breaks
    target insert label_id box unlabeled""".split())


def pointer(record, path):
    require(isinstance(path,str) and path.startswith("/"),"use a JSON Pointer such as /figures/0/id")
    for part in path[1:].split("/"):
        key = part.replace("~1","/").replace("~0","~")
        if isinstance(record,list):
            require(key.isdecimal() and int(key)<len(record),"bad list index: "+path)
            record = record[int(key)]
        else:
            require(isinstance(record,dict) and key in record,"bad pointer: "+path)
            record = record[key]
    return record


def resolve(value, case):
    if isinstance(value,dict):
        if set(value)=={"$input"}:
            return pointer(case,value["$input"])
        return {k:resolve(v,case) for k,v in value.items()}
    if isinstance(value,list):
        return [resolve(v,case) for v in value]
    return value


def normalize(data, mapping, assets):
    result = []
    for raw in groups(data):
        f = dict(raw)
        require(not set(f)-FIGURE_KEYS, f"unsupported figure fields {set(f)-FIGURE_KEYS}. Adapt the plan")
        for edge in f.get("edges",[]):
            require(not set(edge)-{"from","to","label"},"adapt additional edge rules explicitly")
        f["id"] = ident(pick(f,"id","figure_id",default=""))
        layout = f.get("layout",{})
        require(not isinstance(layout,dict) or not set(layout)-{"orientation"},"adapt extra layout constraints")
        axis = layout.get("orientation") if isinstance(layout,dict) else layout
        direction = pick(f,"direction","orientation",default=axis)
        require(not axis or direction==axis,"layout conflicts with direction")
        require(direction in DIRECTIONS,f"specify direction for {f['id']}")
        f["direction"] = DIRECTIONS[direction]
        f["source"] = pick(f,"source","source_svg",default="")
        if f["source"]:
            require(not any(k in f for k in ("connect","edges","title","canvas")),
                    "keep title, canvas and edges in source SVG. Use protect for locked IDs")
        else:
            require(not any(k in f for k in ("paint","normalize_text","protect")), "source-only rule on a new figure")
        raw_nodes = stages(f)
        require(isinstance(raw_nodes,list) and (raw_nodes or f["source"]),"explicit nodes required")
        nodes = []
        for item in raw_nodes:
            n = dict(item)
            require(not set(n)-NODE_KEYS,f"unsupported node fields {set(n)-NODE_KEYS}. Adapt the plan")
            n["id"] = ident(pick(n,"id","node_id","stage_id",default=""))
            n["label"] = pick(n,"label","text",default="")
            require(isinstance(n["label"],str),"label must be an exact string")
            require(bool(n["label"].strip()) != bool(n.get("unlabeled")), "supply the exact label or declare unlabeled=true")
            require(not (f["source"] and "breaks" in n),"keep source text unbroken")
            explicit = pick(n,"asset","asset_id")
            role = pick(n,"role","stage","object_type",default=explicit)
            require(isinstance(role,str) and role.strip(),"missing semantic role or explicit asset")
            key = mapping.get(role,explicit)
            require(key in assets,f"unmapped role {role!r}")
            require(not explicit or explicit==key, "inconsistent asset for "+role)
            mapping[role] = key
            n.update(role=role,asset=key)
            if f["source"]:
                require("box" in n and not n.get("detail"),"source needs a box. Keep all text in source")
            else:
                require(not set(n)&{"box","x","y","target","label_id","position","insert"},
                        "use source SVG for fixed placement")
            nodes.append(n)
        require(len(set(n["id"] for n in nodes))==len(nodes),"duplicate node ids")
        require(len(nodes)==f.get("count",len(nodes)),"node count mismatch")
        counts = Counter(n["asset"] for n in nodes)
        for key,count in f.get("counts",{}).items():
            require(type(count) is int and key in assets and counts[key]==count, f"{f['id']} expected {count} x {key}, found {counts[key]}")
        f["nodes"] = nodes
        result.append(f)
    require(result and len({f["id"] for f in result})==len(result),"missing or duplicate figures")
    require(len(result)==data.get("figure_count",len(result)),"figure count mismatch")
    return result


def load_lock(path):
    if path is None:
        return {}
    obj = load(path)
    require(obj.get("version")==1,"need version 1 recipe")
    if "style_file" in obj:
        obj["style"] = load(path.parent/relative(obj["style_file"]))
    require(digest(encoded(obj["style"]))==obj["style_sha256"],"changed locked style")
    return obj


def run(args):
    data = load(args.plan)
    case = load(args.case) if args.case else data
    if args.case:
        data = resolve(data,case)
    require("case_id" in case and case["case_id"]==data["case_id"],"plan/case id mismatch")
    extra = set(data)-PLAN_KEYS
    require(not extra,f"unsupported plan fields {extra}. Keep original fields in --case and adapt them")
    for target,source in data.get("lock_fields",{}).items():
        require(args.case and pointer(data,target)==pointer(case,source),
                f"source mismatch: {target} must match {source}")
    base = args.plan.parent
    prior = load_lock(args.reuse)
    style,face = rules(data,prior,[(p,0) for p in args.font])
    assets,mapping = inventory(data,prior,base,style)
    figures = normalize(data,mapping,assets)
    totals = {}
    for prop,table in (("asset",assets),("role",mapping)):
        field = prop+"_counts"
        counts = Counter(n[prop] for fig in figures for n in fig["nodes"])
        for key,value in data.get(field,{}).items():
            require(type(value) is int and value>=0 and key in table and counts[key]==value,
                    f"series {field}: expected {value} x {key}, found {counts[key]}")
        totals[field] = dict(counts)
    paths,states,items = set(),[],[]
    checking = args.action=="check"
    out = args.out
    def publish(name, content):
        p = out/relative(name)
        require(name not in paths,"reused output filename: "+name)
        paths.add(name)
        if checking:
            require(p.is_file() and p.read_bytes()==content,"missing or changed file: "+name)
        else:
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(content)
    config_name = data.get("recipe","mapping.json")
    require(config_name.endswith(".json"),"recipe extension")
    style_name = data.get("style_file","style.json")
    recipe = {"version":1,"style_sha256":digest(encoded(style)),"mapping":mapping,"assets":assets,"instances":[]}
    if style_name:
        require(style_name.endswith(".json") and Path(style_name).parent==Path(config_name).parent,
                "keep the style beside the mapping or set style_file to empty")
        recipe["style_file"] = Path(style_name).name
    else:
        recipe["style"] = style
    warnings = []
    if face.unavailable:
        warnings.append("unavailable alternatives: "+", ".join(face.unavailable))
    for k in ("ink","muted","line"):
        a,b = sorted([luminance(style["palette"][q]) for q in (k,"paper")])
        ratio = (b+.05)/(a+.05)
        if ratio<(3 if k=="line" else 4.5):
            warnings.append(f"review {k} on paper contrast {ratio:.2f}")
    probes = {}
    for f in figures:
        key = f["id"]
        root,meta = (source_edit(f,base,style,assets,face) if f["source"] else flow(f,style,assets,face))
        blob = (xml(root)+"\n").encode()
        reopened = svg_input(blob)
        report = measure(reopened,f,face)
        if report["unmeasured"]:
            warnings.append(key+" has unmeasured regions")
        item = {"id":key,"svg":f.get("svg","figures/"+key+".svg")}
        require(item["svg"].endswith(".svg"),"svg filename")
        publish(item["svg"],blob)
        state = dict(id=key,**report,**meta)
        formats = f.get("required_outputs",data.get("formats",["svg","png"]))
        require("svg" in formats and set(formats)<={"svg","png"},"adapt output formats explicitly")
        if "png" in formats or "png" in f:
            item["png"] = f.get("png",str(Path(item["svg"]).with_suffix(".png")).replace("\\","/"))
            require(item["png"].endswith(".png"),"png filename")
            for node in f["nodes"]:
                k = node["asset"]
                if k not in probes:
                    probes[k] = check_art(k,assets[k],face,args.backend)
            content,state["preview"] = preview(blob,face,style["scale"],args.backend)
            flat = check_slots(content,reopened,report["unmeasured"])
            if flat:
                warnings.append(f"{key} uniform icon regions {flat}. Inspect visibility")
            publish(item["png"],content)
        items.append(item)
        states.append(state)
        instances = [{"id":n["id"],"role":n["role"],"asset":n["asset"],"label":n["label"],
                      **{k:n[k] for k in ("detail","target","box","label_id") if k in n}} for n in f["nodes"]]
        recipe["instances"].append(dict(item,direction=f["direction"],nodes=instances))
    if style_name:
        publish(style_name,encoded(style))
    publish(config_name,encoded(recipe))
    known = {"case_id":case["case_id"],"figures":items,"svg":[i["svg"] for i in items],
             "png":[i["png"] for i in items if "png" in i],"recipe":config_name,
             "mapping":mapping,"instances":recipe["instances"]}
    if style_name:
        known["style"] = style_name
    if "result" in data:
        result,level = finish(case,data["result"],known,paths)
        publish("result.json",result)
    else:
        level = "result not built. Use finish before delivery"
        warnings.append(level)
    require({p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}==paths,
            "unexpected files in output. Choose a clean destination")
    report = {**totals,"action":args.action,"case_id":case["case_id"],"files":sorted(paths),"figures":states,
              "fonts_used":sorted(face.used),"asset_probes":probes,"checks":level,"review":warnings}
    if args.report:
        args.report.write_bytes(encoded(report))
    print(json.dumps({"action":args.action,"figures":len(items),"files":len(paths),
                      "measured_boxes":sum(s["checked_boxes"] for s in states),
                      "fonts":report["fonts_used"],"contract":level,"review":warnings},ensure_ascii=False))


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action",required=True)
    sub.add_parser("scan").add_argument("files",nargs="+",type=Path)
    for action in ("build","check","finish"):
        cmd = sub.add_parser(action)
        cmd.add_argument("plan",type=Path,help="plan or explicit result bindings for finish")
        cmd.add_argument("--case",type=Path,required=action=="finish")
        cmd.add_argument("--out",type=Path,required=True)
        if action!="finish":
            cmd.add_argument("--reuse",type=Path)
            cmd.add_argument("--font",type=Path,action="append",default=[])
            cmd.add_argument("--backend",choices=["auto","fitz","rsvg","cairo","native"],default="auto")
            cmd.add_argument("--report",type=Path)
    args = parser.parse_args()
    if args.action=="scan":
        for p in args.files:
            scan(p)
    elif args.action=="finish":
        case = load(args.case)
        paths = {p.relative_to(args.out).as_posix() for p in args.out.rglob("*") if p.is_file() and p.stat().st_size}
        paths.discard("result.json")
        require(paths,"no real files")
        raw,level = finish(case,load(args.plan),{"case_id":case["case_id"]},paths)
        (args.out/"result.json").write_bytes(raw)
        print(level)
    else:
        run(args)


if __name__=="__main__":
    try:
        cli()
    except (ValueError,KeyError,TypeError,OSError,ImportError) as exc:
        sys.exit("Stopped: "+str(exc))
