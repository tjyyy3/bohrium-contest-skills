"""Map requested field names to measured objects. Unknown semantics are explicit review items."""
import re
from records import checkpoints

KINDS={
    "title":{"title"}, "authors":{"author_candidate"}, "affiliations":{"affiliation_candidate"},
    "abstract":{"abstract_text"}, "keywords":{"keywords"}, "sections":{"heading"}, "tables":{"table","table_caption"},
    "figures":{"figure","image"}, "equations":{"equation"}, "references":{"reference"},
    "footnotes":{"footnote"}, "headers":{"header"}, "footers":{"page_number","footer"},
    "captions":{"figure","table","table_caption"}, "paragraphs":{"text","abstract_text"},
    "running_matter":{"header","footer","page_number"},
    "margins":{"header","footer","page_number","footnote","side_text"},
}
ALIAS={
    "标题":"title","paper_title":"title","document_title":"title","作者":"authors","author":"authors",
    "单位":"affiliations","affiliation":"affiliations","关键词":"keywords","摘要":"abstract","章节":"sections",
    "headings":"sections","section_hierarchy":"sections","outline":"sections","表格":"tables",
    "表":"tables","图":"figures","图片":"figures","图注":"captions","公式":"equations",
    "formulas":"equations","math":"equations","参考文献":"references","bibliography":"references",
    "脚注":"footnotes","页眉":"headers","页脚":"footers","段落":"paragraphs","正文":"body_text",
    "阅读顺序":"reading_order","readingorder":"reading_order","文本":"full_text","text":"full_text",
    "全文":"full_text","页面":"pages","页数":"page_count","区块":"blocks","ordered_blocks":"blocks",
    "总页数":"page_count","证据":"sources","evidence":"sources","source_map":"locations",
    "不确定性":"uncertainty","uncertainties":"uncertainty","warnings":"uncertainty",
    "change_log":"changes","change_records":"changes","运行状态":"status","run_status":"status",
    "result":"main_result","results":"main_result","document_structure":"structure",
    "structure_elements":"structure","parsed_document":"main_result","extracted_text":"full_text",
    "page_blocks":"blocks","source_locations":"locations","article_title":"title","全文文本":"full_text",
    "limitations":"method_limits","unresolved":"uncertainty","headers_footers":"running_matter",
}


def fields(contract):
    """Support field lists, descriptor lists, direct maps and simple JSON Schema objects."""
    out={}
    def add(item):
        if isinstance(item,str):
            out.setdefault(item,{})
        elif isinstance(item,dict):
            key=item.get("name") or item.get("field") or item.get("key")
            if isinstance(key,str):
                out[key]=item
            else:
                for k,v in item.items():
                    out[k]=v if isinstance(v,dict) else {"type":v} if isinstance(v,str) else {}
    if isinstance(contract,list):
        for item in contract:
            add(item)
    elif isinstance(contract,dict):
        groups=("required_fields","fields","properties","required","output_fields")
        if any(isinstance(contract.get(g),(list,dict)) for g in groups):
            for g in groups:
                value=contract.get(g)
                if isinstance(value,list):
                    for item in value:
                        add(item)
                elif isinstance(value,dict):
                    for k,v in value.items():
                        out[k]=v if isinstance(v,dict) else {"type":v}
        elif "result.json" in contract and isinstance(contract["result.json"],(dict,list)):
            return fields(contract["result.json"])
        else:
            for k,v in contract.items():
                out[k]=v if isinstance(v,dict) else {"type":v} if isinstance(v,str) else {}
    return out


def fits(value,spec):
    if not isinstance(spec,dict):
        return True
    t=spec.get("type")
    simple={"string":str,"array":list,"list":list,"object":dict,"dict":dict,
            "number":(float,int),"integer":int,"boolean":bool}
    if isinstance(t,str) and t in simple and not isinstance(value,simple[t]):
        return False
    if "enum" in spec and value not in spec["enum"]:
        return False
    if isinstance(value,list):
        if len(value)<spec.get("minItems",0):
            return False
        return all(fits(x,spec.get("items",{})) for x in value)
    if isinstance(value,dict):
        req=spec.get("required",[])
        if isinstance(req,list) and any(isinstance(k,str) and k not in value for k in req):
            return False
        props=spec.get("properties",{})
        if isinstance(props,dict):
            return all(fits(v,props.get(k,{})) for k,v in value.items())
    return True


def normalize(key):
    v=re.sub(r"(?<=[a-z])(?=[A-Z])","_",key).lower().replace("-","_").replace(" ","_")
    return ALIAS.get(v,v)


def project(out,r,contract):
    specs=fields(contract)
    r["contract_fields"]=list(specs)
    needs=r["needs_review"]
    if contract and not specs:
        needs["output_contract"]="read_prose_contract"
    nested={}
    def collect(path,spec):
        if isinstance(spec.get("properties"),dict) and spec["properties"] and path not in r:
            nested[path]=fields(spec)
            for child,sub in nested[path].items():
                collect(path+"."+child,sub)
    for key,spec in specs.items():
        collect(key,spec)
    wanted={normalize(k) for k in specs}|{normalize(k) for group in nested.values() for k in group}
    pages=[]
    blocks=[]
    if wanted & (set(KINDS)|{"blocks","pages","reading_order","full_text","body_text","locations"}):
        for a in checkpoints(out,r["documents"]):
            blocks.extend(a["blocks"])
            if "pages" in wanted:
                pages.append({k:a[k] for k in ("page","id","width","height","blocks","reading_order","margins","issues")})
    values={"pages":pages,"blocks":blocks,"structure":r["main_result"]["structure"],
            "page_count":sum(d.get("page_count",0) for d in r["documents"]),
            "reading_order":[i for d in r["documents"] for p in d["pages"] for i in p.get("reading_order",[])]}
    if "locations" in wanted:
        values["locations"]={b["id"]:{k:b[k] for k in ("page","bbox","source_ids")} for b in blocks}
    if "full_text" in wanted or "body_text" in wanted:
        for key in ("full_text","body_text"):
            values[key]="\n".join(b["text"] for b in blocks if b["kind"] not in (
                KINDS["margins"] if key=="full_text" else set().union(KINDS["margins"],{"table","figure","image","reference","equation"})))
    def resolve(key,spec,path):
        field=normalize(key)
        if path in nested:
            value={sub:resolve(sub,child,path+"."+sub) for sub,child in nested[path].items()}
        elif path==key and key in r:
            value=r[key]
        elif field in ("status","uncertainty","sources","main_result","changes","method_limits","case_id"):
            value=r[field]
        elif field in KINDS:
            matches=[b for b in blocks if b["kind"] in KINDS[field]]
            value=matches
            if field=="captions":
                value=[dict(id=b["id"],page=b["page"],bbox=b["bbox"],text=b["caption"],
                            source_ids=b["caption_ids"]) for b in matches if "caption" in b]
            if (field in {"title","abstract","keywords"} and spec.get("type") not in ("array","list","object")) or spec.get("type")=="string":
                value="\n".join(b.get("payload",b["text"]) for b in value)
                if len(r["documents"])>1:
                    needs[path]="verify_document_scope"
            elif isinstance(spec.get("items"),dict) and spec["items"].get("type")=="string":
                value=[b["text"] for b in value]
            if field in {"authors","affiliations"} and matches:
                needs[path]="verify_front_matter_candidates"
            if matches:
                r["field_evidence"][path]=[b["id"] for b in matches]
        elif field in values:
            value=values[field]
        else:
            needs[path]="case_specific_field"
            if spec.get("type")=="string":
                value="undetermined"
            elif spec.get("type") in ("array","list"):
                value=[]
            else:
                value={"state":"undetermined","reason":"case_specific_field"}
        if field in KINDS or field in values:
            if not value:
                needs[path]="not_detected_check_source"
        if not fits(value,spec) and not any(k.startswith(path+".") for k in needs):
            needs[path]="check_type_or_structure"
        return value
    for key,spec in specs.items():
        value=resolve(key,spec,key)
        if key not in r:
            r[key]=value
    refresh(r)


def refresh(r):
    usable=any(p.get("fragments",0)>0 for d in r["documents"] for p in d["pages"])
    if not usable:
        r["status"]="undetermined"
    elif r["needs_review"] or r["uncertainty"] or r.get("audit",{}).get("errors"):
        r["status"]="partial"
    else:
        r["status"]="success"
    for k in r.get("contract_fields",[]):
        if normalize(k)=="status":
            r[k]=r["status"]


def check_projection(out,r,contract):
    """Recompute unedited fields from indexed pages. Human corrections stay distinct."""
    base={k:r[k] for k in ("documents","sources","uncertainty","main_result","changes","case_id",
                           "status","method_limits","coordinates","audit")}
    base.update(needs_review={},field_evidence={})
    project(out,base,contract)
    touched={e["field"] for e in r["changes"] if e.get("action")=="field_review"}
    errors=[]
    def compare(path,value,actual,spec):
        if path in touched or normalize(path)=="status":
            return
        if isinstance(value,dict) and isinstance(spec.get("properties"),dict) and isinstance(actual,dict):
            for key,sub in fields(spec).items():
                compare(path+"."+key,value.get(key),actual.get(key),sub)
        elif value!=actual:
            errors.append(path)
    for k,spec in fields(contract).items():
        if k in base:
            compare(k,base[k],r.get(k),spec)
    return errors
