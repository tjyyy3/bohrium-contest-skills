"""Read only case files, local source material and supplied images."""
from pathlib import Path
import hashlib
import json
import re
from tables import first, literal, decode, HTML, ROW_KEYS, HEAD_KEYS

def load(file, numbers=False):
    opts = {"parse_float":str,"parse_int":str} if numbers else {}
    return json.loads(Path(file).read_text(encoding="utf-8-sig"), **opts)

def dump(file, obj):
    Path(file).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")

def digest(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest() if hasattr(hashlib,"file_digest") else hashlib.sha256(stream.read()).hexdigest()

ID = ("paragraph_id","pid","table_id","block_id","id","source_id")
TEXT = ("text","paragraph_text","content","raw_text","body_text","literal","value","body","description","caption","title")
RICH = ("table", "table_html", "table_markdown", "html", "markdown", "raw_table", "table_data")
FIG = re.compile(r"^\s*(?:\[?fig(?:ure|ures|s)?\.?\s*(?:S?\d|[IVX]+[ .:])|[图圖]\s*[S一二三四五六七八九十\d])",re.I)
TAB = re.compile(r"^\s*(?:table\s*[S\dIVX]|[表]\s*[S一二三四五六七八九十\d])",re.I)
CONTEXT = ("title","caption","table_title","table_caption","figure_caption","figcaption","caption_text",
           "legend","units","unit","conditions","notes","note","footnote","footnotes","label","page","page_number")
EXTENSIONS = {".png",".jpg",".jpeg",".tif",".tiff",".webp",".bmp",".svg"}

def array(v):
    return v if isinstance(v,list) else ([] if v is None or v=="" else [v])

def element_id(node):
    return str(first(node,ID) or "")

def pointer(p,key):
    return p+"/"+str(key).replace("~","~0").replace("/","~1")

def text_values(v):
    if isinstance(v,str):
        yield v
    elif isinstance(v,list):
        for child in v:
            yield from text_values(child)
    elif isinstance(v,dict):
        for child in v.values():
            yield from text_values(child)

def collect(material,wanted):
    """Index records by explicit ID or JSON pointer. No invented paragraph numbers."""
    records, originals, found = [],{},set()
    def add(node,path,pid,kind,raw,text):
        key = pid or "#"+path
        if key in originals:
            key = key+"@"+path
        context={k:node[k] for k in CONTEXT if k in node}
        fragments=list(dict.fromkeys(text_values([raw,context])))
        if node and isinstance(raw,str):
            extra=[node[k] for k in TEXT if k in node and isinstance(node[k],str)]
            fragments=list(dict.fromkeys(fragments+extra))
        for note in text_values(context):
            if note and note not in text:
                text+="\n"+note
        item={"ref":key,"paragraph_id":pid,"path":path,"type":kind,"text":text}
        if context:
            item["context"]=context
        if node.get("source_id"):
            item["source_id"]=str(node["source_id"])
        if fragments!=[text]:
            item["fragments"]=fragments
        records.append(item)
        originals[key]=raw
        if pid:
            found.add(pid)

    def walk(node,path="",hint=""):
        if isinstance(node,list):
            if hint in wanted and node and all(isinstance(v,(list,dict)) for v in node):
                add({},path,hint,"table",node,literal(node))
                return
            for n,v in enumerate(node):
                walk(v,pointer(path,n))
            return
        if not isinstance(node,dict):
            if isinstance(node,str) and (hint or node.strip()):
                add({},path,hint,"text",node,node)
            return
        pid=str(first(node,ID[:-1]) or hint or "")
        if not pid and str(node.get("source_id","")) in wanted:
            pid=str(node["source_id"])
        kind=str(first(node,("type","kind","block_type","paragraph_type","category","role")) or "")
        rich=first(node,RICH)
        if rich is None and isinstance(node.get("content"),(dict,list)):
            rich=node["content"]
        rows=first(node,ROW_KEYS)
        body=first(node,TEXT)
        is_grid=isinstance(rows,list) and (first(node,HEAD_KEYS) is not None or "rows" in node or "matrix" in node or pid in wanted or "table" in kind.lower())
        text=body if isinstance(body,str) else ""
        if rich is not None and not text:
            text=literal(rich)
        if pid or is_grid or text or rich is not None:
            raw=node if (is_grid or rich is not None or isinstance(body,(dict,list))) else text
            if is_grid and kind=="":
                kind="table"
            if is_grid or rich is not None:
                extras=literal(node)
                if extras!=text:
                    text+="\n"+extras
            if not text:
                text=literal(node)
            add(node,path,pid,kind,raw,text)
        for k,v in node.items():
            if k in wanted:
                walk(v,pointer(path,k),k)
            elif isinstance(v,(dict,list)):
                if (is_grid and k in ROW_KEYS+HEAD_KEYS) or (k in RICH+("content",) and (pid or is_grid) and not (isinstance(v,dict) and element_id(v) in wanted)):
                    continue
                if k in ("source","metadata","meta") and not isinstance(v,list):
                    continue
                walk(v,pointer(path,k), k if re.search(r"(?:^|[-_])P\d+$",k,re.I) else "")
    walk(material)
    return records,originals,found

def hints(r):
    t=r["text"].strip()
    tp=r["type"].lower()
    image="fig" in tp or "image" in tp or bool(FIG.match(t))
    body=bool(HTML.search(t) or t.count("\t")>=2 or (t.count("|")>=2 and "\n" in t))
    table="table" in tp or bool(TAB.match(t)) or body
    return image,table,body

def choose_file(root, name):
    p=root/name
    if not p.exists() and (root/"artifacts"/name).is_file():
        p=root/"artifacts"/name
    return p

def scan(base, work, add_tables=()):
    base=Path(base).resolve()
    work=Path(work)
    work.mkdir(parents=True,exist_ok=True)
    case=load(base/"case.json")
    if not isinstance(case,dict) or "case_id" not in case:
        raise ValueError("case.json needs case_id")
    alerts=[]
    source=case.get("source") or {}
    sid=source.get("paper_id") or source.get("source_id") if isinstance(source,dict) else ""
    sid=str(sid or case.get("source_id") or "material.json")
    embedded=case.get("organizer_supplied_scope") or {}
    sf=choose_file(base,"organizer-supplied-scope.json")
    scope=load(sf) if sf.is_file() else embedded
    if not isinstance(scope,dict):
        raise ValueError("inspect scope structure manually")
    tk="required_literal_source_table_ids"
    ik="required_actual_image_files"
    if sf.is_file() and isinstance(embedded,dict) and embedded:
        for k in (tk,ik):
            if k in embedded and k in scope and scope[k]!=embedded[k]:
                alerts.append(f"scope conflict in {k}: inspect both lists")
        scope={**embedded,**scope}
    wanted=[str(element_id(v) if isinstance(v,dict) else v) for v in array(scope.get(tk))]
    if not scope or ik not in scope or tk not in scope:
        alerts.append("scope incomplete: verify against actual task and file inventory")
    if len(set(wanted))!=len(wanted):
        alerts.append("repeated scope table identifier")
    mat=choose_file(base,"material.json")
    if mat.is_file():
        material=load(mat,True)
        origin=mat.relative_to(base).as_posix()
    else:
        material=case.get("material",case.get("paragraphs",[]))
        origin="case.json"
        if not material:
            alerts.append("material.json not found: locate actual source manually")
    requested=list(dict.fromkeys(wanted+list(add_tables)))
    records,originals,seen=collect(material,set(requested))
    with (work/"segments.jsonl").open("w",encoding="utf8") as stream:
        for r in records:
            stream.write(json.dumps(r,ensure_ascii=False)+"\n")
    tables=[]
    captions=[]
    other=[]
    for r in records:
        fig,tab,body=hints(r)
        ref=r["ref"]
        if fig:
            captions.append(ref)
        if r["paragraph_id"] in requested or ref in add_tables or (not wanted and (body or "table" in r["type"].lower() and "caption" not in r["type"].lower())):
            parsed=decode(originals[ref])
            tables.append({"ref":ref,"paragraph_id":r["paragraph_id"],"source_id":r.get("source_id",sid),
                           "location":origin+"#"+r["path"],**parsed})
            if r.get("context"):
                tables[-1]["source_context"]=r["context"]
        elif tab:
            other.append(ref)
    for k in requested:
        if k not in seen and k not in originals:
            alerts.append("table ID not located: "+k)
        if sum(t["paragraph_id"]==k for t in tables)>1:
            alerts.append("ambiguous table ID: "+k)
    specs=array(scope.get(ik))
    def candidates():
        for folder in (base,base/"artifacts"):
            if folder.is_dir():
                for p in sorted(folder.iterdir()):
                    if p.is_file() and p.suffix.lower() in EXTENSIONS:
                        yield p.relative_to(base).as_posix()
    available=list(candidates())
    if ik not in scope:
        specs=available
    figures=[]
    for item in specs:
        f=first(item,("file","path","filename")) if isinstance(item,dict) else item
        if not isinstance(f,str) or not f:
            alerts.append("invalid image path entry")
            continue
        expected=item.get("sha256") if isinstance(item,dict) else ""
        p=(base/f).resolve()
        row={"file":f,"source_id":sid}
        if not p.is_relative_to(base) or not p.is_file():
            alerts.append("missing or outside input: "+f)
            row["file_check"]="unavailable"
        else:
            row["sha256"]=digest(p)
            row["file_check"]="present"
            if expected:
                if row["sha256"]!=str(expected).lower():
                    row["file_check"]="mismatch"
                    alerts.append("digest mismatch: "+f)
                else:
                    row["file_check"]="verified"
            if p.suffix.lower()!=".svg":
                try:
                    from PIL import Image
                    with Image.open(p) as im:
                        row["size_px"]=list(im.size)
                        im.verify()
                except ImportError:
                    row["size_check"]="Pillow unavailable"
                except (OSError, SyntaxError, ValueError) as e:
                    alerts.append("cannot decode "+f+": "+str(e))
        figures.append(row)
    if not records:
        alerts.append("no source records indexed")
    def summary(t):
        return [t["ref"], t["format"], [[len(g["rows"]),max(map(len,g["rows"]))] for g in t["grids"]], t["review"]]
    info={"case_id":case["case_id"],"material":origin,"source_id":sid,"record_count":len(records),
          "scope_tables":wanted,"added_tables":list(add_tables),"tables":[summary(t) for t in tables],"figures":figures,
          "other_image_files":[x for x in available if x not in [r["file"] for r in figures]],
          "possible_figure_captions":captions,"other_possible_tables":other,"alerts":alerts,
          "contract":case.get("output_contract",{})}
    sources=list(dict.fromkeys([sid]+[r["source_id"] for r in records if r.get("source_id")]))
    draft={"case_id":case["case_id"],"status":"partial","result":{"figures":figures,"tables":tables},
           "claims":[],"uncertainties":["Inventory only; visual and scientific review pending.",*alerts],
           "sources":[{"source_id":identifier,"file":origin} for identifier in sources],"changes":["Indexed supplied objects; retained literal tables."]}
    dump(work/"index.json",info)
    dump(work/"draft.json",draft)
    return info
