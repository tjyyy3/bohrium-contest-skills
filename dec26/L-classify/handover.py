"""Case inspection, local search and explicit answer projection."""
from collections import defaultdict
from pathlib import Path
import re
import json
from classify import norm, words
from store import read, save, cache_path, inside, rows
from reader import digest

TYPES={"str":str,"string":str,"array":list,"list":list,"object":dict,"dict":dict,
       "integer":int,"boolean":bool,"number":(int,float),"float":(int,float),"bool":bool}
WRAPS=("result.json","result_json","result_json_schema","result_schema","schema","result","json")
LISTS=("required_fields","required_keys","result_json_fields","required_result_fields","fields","keys","required","output_fields")


def names(value):
    if isinstance(value,dict):
        return value
    if isinstance(value,list):
        data={}
        for x in value:
            if isinstance(x,str) and re.fullmatch(r"[\w.\-一-龥]+",x):
                data[x]={}
            if isinstance(x,dict):
                k=x.get("name",x.get("field",x.get("key")))
                if isinstance(k,str):
                    data[k]=x
        return data
    return {}


def spec(contract):
    if not isinstance(contract,dict):
        return names(contract)
    if "properties" in contract and isinstance(contract["properties"],dict):
        p=contract["properties"]
        return {k:p.get(k,{}) for k in contract.get("required",list(p)) if isinstance(k,str)}
    for w in WRAPS:
        if isinstance(contract.get(w),(dict,list)):
            found=spec(contract[w])
            if found:
                return found
    for w in LISTS:
        if isinstance(contract.get(w),(dict,list)):
            found=names(contract[w])
            if found:
                return found
    return {k:v for k,v in contract.items() if k not in {
        "additionalProperties","$schema","description","required_files","artifacts","required_artifacts",
        "files","format","notes","instructions","type","schema_version","output_dir"}} if any(
            k in contract for k in ("required_files","artifacts","required_artifacts","$schema")) else contract


def check_values(document,required,prefix=""):
    errors=[]
    if not isinstance(document,dict):
        return [prefix+"expected object"]
    for k,rule in required.items():
        path=prefix+k
        if k not in document:
            errors.append("missing:"+path)
            continue
        value=document[k]
        t=rule.get("type") if isinstance(rule,dict) else rule
        if isinstance(t,str) and t.lower() in TYPES:
            cls=TYPES[t.lower()]
            if not isinstance(value,cls) or (isinstance(value,bool) and cls!=bool):
                errors.append("type:"+path)
                continue
        if isinstance(rule,dict):
            if isinstance(rule.get("enum"),list) and value not in rule["enum"]:
                errors.append("enum:"+path)
            if isinstance(value,list):
                if len(value)<rule.get("minItems",0):
                    errors.append("minItems:"+path)
                if isinstance(rule.get("items"),dict):
                    for i,a in enumerate(value):
                        errors.extend(check_values({"item":a},{"item":rule["items"]},f"{path}[{i}]."))
            if "properties" in rule or "required" in rule:
                errors.extend(check_values(value,spec(rule),path+"."))
            if value is None and not rule.get("nullable"):
                errors.append("null:"+path)
    return errors


def contract_check(case,doc,out):
    c=case.get("output_contract",{})
    keys=spec(c)
    errors=check_values(doc,keys)
    if "case_id" not in case or doc.get("case_id")!=case.get("case_id"):
        errors.append("case_id")
    if c and not keys:
        errors.append("unparsed_contract")
    if isinstance(c,dict):
        for k in ("required_files","required_artifacts"):
            for name in c.get(k,[]) if isinstance(c.get(k),list) else []:
                if isinstance(name,dict):
                    name=name.get("path",name.get("name"))
                if isinstance(name,str):
                    name=name.removeprefix("/app/output/")
                    if name!="result.json" and not inside(out,name).is_file():
                        errors.append("missing_file:"+name)
    return {"required":list(keys),"errors":errors,"manual_check":"Compare every instruction, file and answer to the actual work order."}


def finish(out,case,answer,exact):
    base=read(out/"audit.json")
    if not isinstance(answer,dict):
        raise ValueError("answer must be an object")
    if "case_id" not in case or case["case_id"]!=base["case_id"]:
        raise ValueError("wrong case")
    if "case_id" in answer and answer["case_id"]!=base["case_id"]:
        raise ValueError("answer for another case")
    merged={**base,**answer}
    if exact:
        keys=set(spec(case.get("output_contract",{})))|{"case_id"}
        merged={k:v for k,v in merged.items() if k in keys}
    check=contract_check(case,merged,out)
    if base["status"]!="complete" and str(merged.get("status","")).lower() in {"complete","completed","success","ok","成功","完成"}:
        check["errors"].append("cannot_claim_completion_over_partial_inventory")
    check["overrides"]=[k for k in answer if k in base and answer[k]!=base[k]]
    save(out/"contract-check.json",check)
    if not check["errors"]:
        save(out/"result.json",merged)
    else:
        save(out/"result.json",{**base,"status":"partial","pending":"See contract-check.json. Answer not applied."})
    return check


def build_index(records):
    idx=defaultdict(list)
    for i,r in enumerate(records,1):
        m=r["metadata"]
        entries={"path":[r["path"]],"name":[Path(r["path"]).name,Path(r["path"]).stem],
                 "target":[r["target"]],"sha256":[r["sha256"]],"role":[r["role"]],"tag":r["tags"],
                 "alias":r.get("aliases",[])+words(m.get("alias",""))}
        for f in ["title","author","doi","id","year","version","journal","venue","source","parent_doi"]:
            if m.get(f):
                entries[f]=[m[f]]
        for field,vs in entries.items():
            for s in sorted(set(vs)):
                if s:
                    idx[norm(s)].append([i,field])
    return dict(sorted(idx.items()))


def search(out,query,work=None,limit=12,role=None,tag=None,field=None,full=False,data=None):
    if data is None:
        data=read(out/"index.json"),rows(out/"catalog.jsonl")
    index,records=data
    if not isinstance(query,str) or not 1<=limit<=5000:
        raise ValueError("query must be text; limit is 1..5000")
    q=norm(query)
    if not q:
        raise ValueError("empty query")
    match=defaultdict(list)
    for term,entries in index.items():
        if q==term or (full and q in term):
            for i,k in entries:
                if not field or field==k:
                    match[i].append({"field":k,"value":term,"exact":q==term})
    missed=[]
    if work and not field:
        for i,r in enumerate(records,1):
            if not r["sha256"]:
                continue
            cache=cache_path(work,r)
            if not cache.exists():
                missed.append(r["path"])
                continue
            doc=read(cache)
            if doc["sha256"]!=r["sha256"]:
                missed.append(r["path"])
                continue
            for pos,text in doc["lines"]:
                start=norm(text).find(q)
                if start>=0:
                    match[i].append({"field":"text","at":pos,"quote":text[max(0,start-42):start+len(q)+90]})
                    if sum(1 for v in match[i] if v["field"]=="text")>=3:
                        break
    hits=[]
    for i in sorted(match,key=lambda k:(not any(e.get("exact") for e in match[k]),k)):
        r=records[i-1]
        if (role and r["role"]!=role) or (tag and tag not in r["tags"]):
            continue
        for e in match[i]:
            k=e["field"]
            if k=="tag":
                k="tag:"+e["value"]
            if k=="alias" and e["value"] in [norm(v) for v in r.get("aliases",[])]:
                k="aliases"
            if k in r["evidence"]:
                e["witness"]=r["evidence"][k][:3]
        hits.append({"row":i,"path":r["path"],"sha256":r["sha256"],"role":r["role"],"target":r["target"],
                     "status":r["action"],"evidence":match[i],"duplicate_of":r["duplicate_of"],
                     "links":r["links"],"issues":r["issues"]})
    return {"query":query,"catalog_sha256":digest(out/"catalog.jsonl"),"total":len(hits),"truncated":len(hits)>limit,"hits":hits[:limit],
            "scope":"index+extracted_lines" if work and not field else "index",
            "uncached":missed,"flagged_sources":sum(bool(r["issues"]) for r in records),"limits":"See catalog flags for incomplete text. No match is not proof of absence."}


def batch_search(out,requests,work=None):
    if not isinstance(requests,list) or not (1<=len(requests)<=100):
        raise ValueError("use 1 to 100 search requests")
    data=read(out/"index.json"),rows(out/"catalog.jsonl")
    results=[]
    for i,item in enumerate(requests,1):
        if not isinstance(item,dict) or "query" not in item:
            raise ValueError("each search needs a query")
        if set(item)-{"id","query","field","contains","role","tag","text","limit"}:
            raise ValueError("unknown search option")
        if item.get("field") and item.get("text"):
            raise ValueError("search fields and full text separately")
        if not isinstance(item.get("limit",12),int):
            raise ValueError("limit must be an integer")
        results.append({"id":item.get("id",i),"request":item,
                        **search(out,item["query"],work if item.get("text",False) else None,
                                 item.get("limit",12),item.get("role"),item.get("tag"),
                                 item.get("field"),bool(item.get("contains")),data)})
        if item.get("text") and not work:
            raise ValueError("text search requires --work")
    return results


def next_steps(r):
    hints=[]
    for token in r["issues"]+[r["action"]]:
        for markers,suggestion in [
            (("conflict:","invalid:","doi_title_","duplicate_disagrees","unresolved_parent","title_only","check_version","check_same_doi"),"compare sources; review with exact quote"),
            (("insufficient_role","check_table","tag_limit"),"inspect front matter; abstain if unsupported"),
            (("no_text","empty_page","image_needs_ocr"),"inspect rendered page; obtain authorized transcription"),
            (("check_rights","denied","withheld","encrypted","pdf_restricted"),"obtain access or copy approval; keep withheld"),
            (("bad_text","decode_failed","check_encoding"),"verify encoding against original"),
            (("unsupported","read_failed","invalid_pdf","empty","pdf_failed","timeout","page_failed"),"obtain a readable export or retry --refresh"),
            (("pdf_tool_missing",),"supply a supported PDF reader and rerun"),
            (("link_skipped","not_regular"),"verify original source separately"),
            (("target_conflict","copy_mismatch","failed:","duplicate_pending"),"keep both; rebuild in a fresh destination"),
            (("source_changed",),"resnapshot changed input"),
            (("planned",),"confirm permissions, then build"),
            (("reference_record_only",),"catalog metadata only; locate actual source if needed")]:
            if token.startswith(markers):
                hints.append(suggestion)
                break
    return list(dict.fromkeys(hints)) or ["inspect extraction limits before use"]
