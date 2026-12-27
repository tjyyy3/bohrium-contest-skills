"""Search artifacts and assemble an operator-reviewed work order."""
import json
import re

from readers import canonical
from storage import load, manifest, member, now, sha, verify, write


def search(base,terms=(),filters=None,limit=12):
    """AND across terms and exact field filters. A hit is evidence, not a semantic answer."""
    filters=filters or {}
    if not isinstance(limit,int) or not 1<=limit<=10000:
        raise ValueError("query limit must be between 1 and 10000")
    terms=[str(x).casefold() for x in terms if str(x).strip()]
    expected=load(member(base,"seal.json"))["files"]["index.jsonl"]
    index=member(base,"index.jsonl")
    if sha(index)!=expected:
        raise ValueError("index checksum failed, check the snapshot")
    hits=[]
    with index.open(encoding="utf-8") as f:
        for line in f:
            entry=json.loads(line)
            text=entry.pop("lines")
            meta=entry.pop("metadata")
            attrs={**meta,**{k:[str(v)] for k,v in entry.items()}}
            if not all(str(v).casefold() in {str(x).casefold() for x in attrs.get(k,[])} for k,v in filters.items()):
                continue
            pieces=[("field:"+k,str(t)) for k,vs in attrs.items() for t in vs]+text
            if not terms and not filters:
                continue
            locations=[]
            rank=0
            for word in terms:
                matches=[]
                for loc,t in pieces:
                    pos=t.casefold().find(word)
                    if pos<0:
                        continue
                    rank+=1
                    if len(matches)<3:
                        matches.append(dict(at=entry["path"]+"#"+loc,excerpt=t[max(0,pos-90):pos+len(word)+130]))
                if not matches:
                    break
                for match in matches:
                    if match not in locations:
                        locations.append(match)
            else:
                hits.append(dict(**entry,metadata=meta,locations=locations,
                                 evidence="manifest.json#"+entry["key"],occurrences_in_units=rank))
    hits.sort(key=lambda h:(-h["occurrences_in_units"],h["path"]))
    return dict(terms=terms,filters=filters,limit=limit,total=len(hits),hits=hits[:limit],
                omitted=max(0,len(hits)-limit),scope="indexed content and fields only")


def contract_keys(spec):
    if isinstance(spec,str):
        return [spec] if re.fullmatch(r"[\w.-]+",spec) else []
    if isinstance(spec,list):
        keys=[]
        for item in spec:
            if isinstance(item,str):
                keys.append(item)
            elif isinstance(item,dict):
                name=next((item[k] for k in ("name","field","key","field_name") if isinstance(item.get(k),str)),"")
                keys.extend([name] if name else list(item))
        return list(dict.fromkeys(keys))
    if not isinstance(spec,dict):
        return []
    keys=[]
    for name in ("fields","required_fields","required","properties","output_fields","result_fields"):
        if isinstance(spec.get(name),(list,dict)):
            keys.extend(contract_keys(spec[name]))
    return list(dict.fromkeys(keys)) if keys else list(spec)


def questions(case):
    result=[]
    def visit(data,at):
        if isinstance(data,dict):
            for key,v in data.items():
                name=canonical(key)
                if name in {"outputcontract","schema","examples"}:
                    continue
                if name in {"questions","searches","queries","searchqueries","retrievaltasks","检索","问题","查询"}:
                    if isinstance(v,dict) and not ({"query","question","id"}&set(v)):
                        for k,item in v.items():
                            result.append((f"{at}.{key}.{k}",name,item))
                    else:
                        for i,item in enumerate(v if isinstance(v,list) else [v]):
                            result.append((f"{at}.{key}[{i}]",name,item))
                elif isinstance(v,(dict,list)):
                    visit(v,at+"."+key)
        elif isinstance(data,list):
            for i,item in enumerate(data):
                visit(item,f"{at}[{i}]")
    visit(case,"$")
    return result


def workorder(case,base,rules):
    spec=case.get("output_contract",{})
    tasks=[]
    for at,kind,q in questions(case)+[("@rules"+at,kind,q) for at,kind,q in questions(rules)]:
        if q is None:
            continue
        item=q if isinstance(q,dict) else {}
        qid=str(item.get("id",item.get("question_id",item.get("query_id",at))))
        if any(j["id"]==qid for j in tasks):
            qid=at+"."+qid
        terms=item.get("terms",item.get("keywords",item.get("query",q if isinstance(q,str) else [])))
        filters=item.get("filters",item.get("where",{}))
        job=dict(id=qid,at=at,kind=kind,request=q,status="needs_review")
        if isinstance(terms,str):
            terms=[terms]
        if (isinstance(terms,list) and all(isinstance(t,str) for t in terms)
                and isinstance(filters,dict) and (terms or filters)):
            job["retrieval"]=search(base,terms,filters,5)
        tasks.append(job)
    return dict(output_contract=spec,fields=contract_keys(spec),requests=tasks)


def shape_issues(value,schema,prefix="$"):
    errors=[]
    if not isinstance(schema,dict):
        return errors
    types={"array":list,"object":dict,"string":str,"number":(int,float),"integer":int,"boolean":bool}
    kind=schema.get("type")
    if isinstance(kind,str) and kind in types and (not isinstance(value,types[kind]) or (kind in {"integer","number"} and isinstance(value,bool))):
        return [prefix+" expected "+kind]
    if isinstance(value,dict):
        for k in schema.get("required",[]) if isinstance(schema.get("required"),list) else []:
            if isinstance(k,str) and k not in value:
                errors.append(prefix+" missing "+k)
        for k,s in schema.get("properties",{}).items() if isinstance(schema.get("properties"),dict) else []:
            if k in value:
                errors.extend(shape_issues(value[k],s,prefix+"."+k))
    if isinstance(value,list):
        for i,x in enumerate(value):
            errors.extend(shape_issues(x,schema.get("items"),f"{prefix}[{i}]"))
    return errors


def start_result(base,summary,work,issues):
    missing=[k for k in work["fields"] if k not in {"case_id","status"}]
    state=summary["status"]
    if state=="ok" and (issues or missing or work["requests"]):
        state="partial"
    summary.update(status=state,
                   review_required=missing,open_requests=[j["id"] for j in work["requests"]])
    write(base/"result.json",summary)


def pointer(data, expression):
    if not expression:
        return data
    if not isinstance(expression,str) or not expression.startswith("/"):
        raise ValueError("use JSON Pointer, for example /files")
    for raw in expression[1:].split("/"):
        k=raw.replace("~1","/").replace("~0","~")
        if isinstance(data,list):
            if not k.isdecimal():
                raise ValueError("invalid list position")
            data=data[int(k)]
        else:
            data=data[k]
    return data


def expand(value, base, allowed, addressed):
    if isinstance(value,list):
        return [expand(v,base,allowed,addressed) for v in value]
    if not isinstance(value,dict):
        return value
    if "$artifact" in value:
        name=value["$artifact"]
        if name not in allowed or not name.endswith(".json"):
            raise ValueError("unverified artifact reference")
        return pointer(load(member(base,name)),value.get("pointer",""))
    if value=={"$answers":True}:
        return [{"id":key,**item} for key,item in addressed.items()]
    return {k:expand(v,base,allowed,addressed) for k,v in value.items()}


def missing_sources(base, addressed, allowed):
    """Validate evidence addresses; evaluating whether they entail a claim is a human/agent step."""
    refs=set()
    for answer in addressed.values():
        if not isinstance(answer,dict):
            continue
        sources=answer.get("sources",[])
        if isinstance(sources,list):
            refs.update(s for s in sources if isinstance(s,str))
    if not refs:
        return []
    unresolved=refs.copy()
    with member(base,"index.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            doc=json.loads(line)
            prefix=doc["path"]+"#"
            locs={loc for loc,_ in doc["lines"]}
            locs.update("field:"+k for k in set(doc)|set(doc["metadata"]))
            unresolved.discard("manifest.json#"+doc["key"])
            for ref in list(unresolved):
                if ref.startswith(prefix) and ref[len(prefix):] in locs:
                    unresolved.remove(ref)
    for ref in list(unresolved):
        name,_,part=ref.partition("#")
        if name in allowed and name.endswith(".json") and part.startswith("/"):
            try:
                pointer(load(member(base,name)),part)
                unresolved.remove(ref)
            except (KeyError,IndexError,TypeError,ValueError):
                pass
    return sorted(unresolved)


def finish(base,reply):
    """Publish a local result revision. Only the operator supplies substantive answers."""
    original=load(member(base,"snapshot.json"))
    if original["seal_sha256"]!=sha(member(base,"seal.json")):
        raise ValueError("seal changed since ingestion")
    recorded,_=manifest(base)
    if original["case_id"]!=recorded["case_id"]:
        raise ValueError("case_id differs from sealed manifest")
    if original["workorder_sha256"]!=sha(member(base,"workorder.json")):
        raise ValueError("workorder changed since ingestion")
    work=load(member(base,"workorder.json"))
    fields=reply.get("fields",{})
    if not isinstance(fields,dict):
        raise ValueError("reply.fields must be an object")
    if fields.get("case_id",original["case_id"])!=original["case_id"]:
        raise ValueError("case_id differs")
    check=verify(base)
    receipts=[]
    allowed=set(load(member(base,"seal.json"))["files"])|{"snapshot.json","workorder.json","verification.json"}
    for name in reply.get("receipts",[]):
        path=member(base,name)
        receipt=load(path)
        if not name.startswith("recovered/") or not name.endswith("/recovery.json"):
            raise ValueError("use a receipt under recovered/<run>/recovery.json")
        if receipt["verified"]!=sum(e["status"]=="verified" for e in receipt["events"]):
            raise ValueError("wrong recovery count")
        allowed.add(name)
        for item in receipt["events"]:
            if item.get("status")=="verified" and sha(member(path.parent,item["output"]))!=item["sha256"]:
                raise ValueError("recovered copy changed: "+item["output"])
        receipts.append(dict(path=name,status=receipt["status"],verified=receipt["verified"],sha256=sha(path)))
    searches=[]
    for name in reply.get("searches",[]):
        if not name.startswith("searches/") or not name.endswith(".json"):
            raise ValueError("use find --save and provide searches/<name>.json")
        path=member(base,name)
        saved=load(path)
        fresh=search(base,saved["terms"],saved["filters"],saved["limit"])
        if fresh!=saved:
            raise ValueError("search result does not replay: "+name)
        allowed.add(name)
        searches.append(dict(path=name,total=fresh["total"],sha256=sha(path)))
    open_jobs=[]
    addressed=reply.get("addressed",{})
    invalid=missing_sources(base,addressed,allowed)
    ids=list(dict.fromkeys([job["id"] for job in work["requests"]]+list(addressed)))
    for qid in ids:
        detail=addressed.get(qid)
        if (not isinstance(detail,dict) or not detail.get("response")
                or not isinstance(detail.get("sources"),list) or not detail["sources"]
                or any(not isinstance(x,str) or x in invalid for x in detail["sources"])
                or detail.get("status") in ("unconfirmed","failed","missing","partial")):
            open_jobs.append(qid)
    fields=expand(fields,base,allowed,addressed)
    report=dict(snapshot="snapshot.json",verification=check,updated=now(),receipts=receipts,searches=searches,
                pending_requests=open_jobs,invalid_sources=invalid,review=addressed)
    result={**original,**fields,"case_id":original["case_id"],"work_report":"review.json"}
    gaps=[k for k in work["fields"] if k not in result or result[k] in (None,"")]
    errors=shape_issues(result,work["output_contract"])
    report.update(missing_fields=gaps,schema_errors=errors)
    state=reply.get("status",fields.get("status","partial"))
    if state not in {"ok","partial","failed","input_error"}:
        raise ValueError("use ok, partial, failed or input_error")
    if state=="ok" and (open_jobs or gaps or errors or invalid or check["status"]!="ok"
            or original["status"]!="ok" or any(r["status"]!="ok" for r in receipts)):
        state="partial"
    result["status"]=state
    if original["status"]=="input_error":
        state="input_error"
        result["status"]=state
    if gaps or errors or open_jobs or invalid:
        result["pending"]={"fields":gaps,"schema":errors,"requests":open_jobs,"invalid_sources":invalid}
    write(base/"review.json",report)
    write(base/"result.json",result)
    return {"status":state,"open":open_jobs,"missing":gaps,"shape":errors,"checks":check["status"],"invalid_sources":invalid}
