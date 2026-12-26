"""Structural audit. Semantic sufficiency, permissions and deliverable rules require review."""
import json
import re
from library import load,save,pointer,read_lines,sha
from search import search

STATES={"supported","qualified","conflict","missing","unresolved","restricted","failed"}

def require(ok,message):
    if not ok:
        raise ValueError(message)

def shape(value,schema,at=""):
    if not isinstance(schema,dict):
        return
    tags=schema.get("type",[])
    if isinstance(tags,str):
        tags=[tags]
    types={"string":type(value)==str,"number":type(value) in (float,int),
           "integer":type(value)==int,"array":type(value)==list,"object":type(value)==dict,
           "boolean":type(value)==bool,"null":value is None}
    if tags:
        require(any(types.get(t,False) for t in tags),at+" wrong type "+str(tags))
    if "enum" in schema:
        require(value in schema["enum"],at+" outside enum")
    if isinstance(value,dict):
        missing=set(schema.get("required",[]))-set(value)
        require(not missing,at+" missing "+str(sorted(missing)))
        props=schema.get("properties",{})
        if schema.get("additionalProperties") is False:
            require(not (set(value)-set(props)),at+" unexpected fields "+str(sorted(set(value)-set(props))))
        for k,v in value.items():
            shape(v,props.get(k),at+"/"+k)
    if isinstance(value,list):
        require(len(value)>=schema.get("minItems",0),at+" too few items")
        for i,v in enumerate(value):
            shape(v,schema.get("items"),at+"/"+str(i))

def contract(case,result,manual=None,note=None):
    require(isinstance(result,dict),"result must be an object")
    require(case.get("case_id") is not None and result.get("case_id")==case["case_id"],"case_id missing or differs")
    spec=case.get("output_contract")
    mode="literal keys"
    fields=None
    if isinstance(spec,dict) and isinstance(spec.get("properties"),dict):
        shape(result,spec)
        fields=spec.get("required",list(spec["properties"]))
        mode="schema subset"
    elif isinstance(spec,dict):
        for k in ("required_fields","required_keys","required","fields"):
            if isinstance(spec.get(k),list) and all(isinstance(x,str) for x in spec[k]):
                fields=spec[k]
                mode=k
                break
        if fields is None:
            fields=list(spec)
    elif isinstance(spec,list) and all(isinstance(x,str) for x in spec):
        fields=spec
    if manual is not None:
        require(isinstance(manual,list) and manual and all(isinstance(x,str) and x for x in manual)
                and isinstance(note,str) and note.strip(),"manual fields need contract_note with original mapping")
        if mode!="literal keys":
            require(set(fields)<=set(manual),"cannot drop explicitly required fields")
        fields=manual
        mode="manual mapping"
    require(fields is not None,"complex contract: map fields and contract_note in draft")
    missing=set(fields)-set(result)
    require(not missing,"missing output keys "+str(sorted(missing)))
    return {"mode":mode,"fields":fields,"note":note or "Check original instructions and value semantics separately."}

def expand(s,obj,linked):
    if isinstance(obj,dict):
        if set(obj)=={"$cite"}:
            linked.add(obj["$cite"])
            return s.cite(obj["$cite"])
        return {k:expand(s,v,linked) for k,v in obj.items()}
    if isinstance(obj,list):
        return [expand(s,v,linked) for v in obj]
    if isinstance(obj,str):
        def cite(match):
            ref=match.group(1)
            linked.add(ref)
            c=s.cite(ref)
            return f'[{ref} {c["path"]} v={c["version"]} {c["loc"]} sha256:{c["sha256"][:12]}] “{c["quote"]}”'
        return re.sub(r"\{\{(D\d+\.\d+)\}\}",cite,obj)
    return obj

def audit(s,result,checks,replay=False):
    reports=read_lines(s.out/"searches.jsonl")
    catalog={r["query"]["id"]:r for r in reports}
    require(len(catalog)==len(reports),"duplicate search id")
    if replay:
        for qid,r in catalog.items():
            require(search(s.manifest,s.chunks,r["query"])==r,"search changed: "+qid)
    require(isinstance(checks,list) and checks,"checks must cover individual claims")
    evidence=set()
    review=[]
    for item in checks:
        at=item["at"]
        require(at and pointer(result,at) is not None,"bind check to result value")
        state=item["state"]
        require(state in STATES,"unknown check state "+str(state))
        q=item.get("q",[])
        if isinstance(q,str):
            q=[q]
        require(isinstance(q,list) and all(k in catalog for k in q),"unknown query in "+at)
        use=item.get("use",[])
        against=item.get("against",[])
        records=item.get("records",[])
        for group in (use,against,records):
            require(isinstance(group,list) and all(isinstance(x,str) for x in group),"expected list of refs in "+at)
        require(not set(use).intersection(against),"same ref on both sides of "+at)
        require(q or records or state in {"failed","restricted"},"give query or inventory record for "+at)
        for rec in records:
            require(rec and pointer(s.manifest,rec) is not None,"unknown inventory pointer "+rec)
        if state in ("supported","qualified","conflict"):
            require(use or records,"support missing at "+at)
        if state=="conflict":
            require(use and against,"conflict needs distinct evidence on both sides at "+at)
        if state=="missing":
            require(q and not use and s.manifest["coverage"]=="indexed",
                    "missing needs scoped search and full indexed coverage; otherwise use unresolved/failed/restricted")
        if state!="supported":
            require(isinstance(item.get("gap"),str) and item["gap"].strip(),"explain limits and next step at "+at)
        if state=="missing":
            if len(set(q))<2:
                review.append([at,"One search only. Check aliases, units and alternative terms."])
            if all(catalog[k]["query"].get("where") for k in q):
                review.append([at,"All searches used metadata filters. Check entries with missing labels."])
            if any(catalog[k]["totals"]["hits"] for k in q):
                review.append([at,"Describe why candidates fail to establish the claim."])
        for k in q:
            report=catalog[k]
            if report["totals"]["hits"]>len(report["hits"]):
                review.append([at,"Review other hit pages before concluding: "+k])
            if any("adjacent only" in c.get("check","") for c in report["near"]):
                review.append([at,"Conditions occur in adjacent text. Inspect subject continuity: "+k])
        selected={r["ref"] for k in q for r in catalog[k]["hits"]}
        extra=set(use)-selected
        if extra:
            require(isinstance(item.get("via"),str) and item["via"].strip(),
                    "explain direct reading, header or alternate scope in via: "+str(sorted(extra)))
        for ref in use+against:
            s.cite(ref)
            evidence.add(ref)
        if state=="conflict":
            def anchor(ref):
                c=s.checked[ref]
                return c["sha256"],c["loc"]
            require(not set(map(anchor,use)).intersection(map(anchor,against)),
                    "same bytes and location cannot be opposing sources at "+at)
    return {k:s.checked[k] for k in sorted(evidence)},review

def digest(path):
    return sha(path.read_bytes())

def finish(s,packet):
    require(not set(packet)-{"result","checks","fields","contract_note"},"unexpected top-level draft fields")
    count=s.validate_snapshot()
    linked=set()
    result=expand(s,packet["result"],linked)
    result.setdefault("case_id",s.case.get("case_id"))
    mapping=contract(s.case,result,packet.get("fields"),packet.get("contract_note"))
    evidence,review=audit(s,result,packet["checks"],True)
    require(linked<=set(evidence),"citation has no matching check: "+str(sorted(linked-set(evidence))))
    proof=dict(case_id=result["case_id"],contract=mapping,checks=packet["checks"],evidence=evidence,review=review,
               scope=s.manifest["coverage"],files_rehashed=count,
               hashes={p:digest(s.out/p) for p in ["inventory.json","index.jsonl","plan.json","searches.jsonl"]})
    dest=s.out.parent/"result.json"
    save(dest,result)
    proof["result_sha256"]=digest(dest)
    save(s.out/"proof.json",proof)
    if review:
        print("Review before delivery:",len(review),"items in kb/proof.json",review[:3])
    print("saved result.json + kb/proof.json |",len(evidence),"anchors,",len(proof["checks"]),"checks,",count,"files rehashed; review meaning and case rules")

def verify(s):
    proof=load(s.out/"proof.json")
    dest=s.out.parent/"result.json"
    require(digest(dest)==proof["result_sha256"],"result changed")
    for name,h in proof["hashes"].items():
        require(digest(s.out/name)==h,"audit file changed: "+name)
    result=load(dest)
    mode=proof["contract"]
    contract(s.case,result,mode["fields"] if mode["mode"]=="manual mapping" else None,mode["note"])
    count=s.validate_snapshot()
    evidence,review=audit(s,result,proof["checks"],True)
    require(proof["review"]==review,"review flags differ")
    require(proof["evidence"]==evidence,"evidence differs")
    print("verified",count,"files,",len(evidence),"reopened anchors and search replay; semantics require review")
