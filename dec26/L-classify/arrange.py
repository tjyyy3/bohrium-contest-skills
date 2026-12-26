"""Joins, reviewed patches and conservative relations between library items."""
from collections import defaultdict
from pathlib import Path
import csv
import io
import json
import re
import unicodedata
from reader import clean, decode, digest
from classify import fieldmap, key, norm, ref, values, words


def table(path):
    if path.stat().st_size > 15_000_000:
        raise ValueError("catalog too large")
    txt,enc=decode(path.read_bytes())
    if path.suffix.lower()==".json":
        rows=json.loads(txt)
        if isinstance(rows,dict):
            rows=next((rows[k] for k in ("items","records","documents","files","data","materials")
                       if isinstance(rows.get(k),list)),[rows])
        if not isinstance(rows,list) or not all(isinstance(x,dict) for x in rows):
            raise ValueError("catalog requires a list of objects")
        for i,r in enumerate(rows):
            yield f"record:{i+1}",r
    elif path.suffix.lower()==".jsonl":
        for i,line in enumerate(txt.splitlines(),1):
            if line.strip():
                yield f"L{i}",json.loads(line)
    else:
        rows=csv.DictReader(io.StringIO(txt),delimiter="\t" if path.suffix.lower()==".tsv" else ",")
        if len(set(rows.fieldnames or []))!=len(rows.fieldnames or []):
            raise ValueError("duplicate columns")
        for r in rows:
            if None in r:
                raise ValueError("malformed row")
            yield f"L{rows.line_num}",r


def join_catalog(paths,files,rules):
    fieldnames=fieldmap(rules)
    add=defaultdict(list)
    events=[]
    by_hash=defaultdict(list)
    by_name=defaultdict(list)
    by_id=defaultdict(list)
    for name,r in files.items():
        if r["sha256"]:
            by_hash[r["sha256"]].append(name)
            by_name[norm(Path(name).name)].append(name)
            if r.get("local_id"):
                by_id[norm(r["local_id"])].append(name)
    for source in paths:
        fileid=digest(source)
        for loc,row in table(source):
            data=defaultdict(list)
            for col,val in row.items():
                field=fieldnames.get(key(col))
                if not field or val is None or isinstance(val,dict):
                    continue
                value=clean("; ".join(map(str,val)) if isinstance(val,list) else val)
                if value:
                    data[field].append((value,col))
            keys={k:data[k][0][0] if data[k] else "" for k in ("path","sha256","id")}
            rel=keys["path"].replace("\\","/").removeprefix("./")
            sha=keys["sha256"].lower()
            if rel:
                found=[rel] if rel in files and files[rel]["sha256"] else (
                    by_name.get(norm(rel),[]) if "/" not in rel else [])
                if sha:
                    found=[f for f in found if files[f]["sha256"]==sha]
            elif sha:
                found=by_hash.get(sha,[])
            else:
                found=by_id.get(norm(keys["id"]),[])
            conflict=any(len(data[k])>1 for k in keys)
            e={"source":source.name,"sha256":fileid,"at":loc,"key":keys,"matches":found,
               "status":"joined" if len(found)==1 and not conflict else "unmatched_or_ambiguous"}
            events.append(e)
            if e["status"]!="joined":
                continue
            for f,items in data.items():
                if f not in {"path","sha256"}:
                    for val,col in items:
                        add[found[0]].append((f,val,ref(loc+":"+col,val,"catalog",source.name)))
    return add,events


def apply_reviews(files,docs,edits,rules,witnesses):
    # Each patch is tied to the source bytes and to one accessible witness.
    history=[]
    for i,edit in enumerate(edits,1):
        name=edit["path"]
        r=files.get(name)
        src=edit.get("source",name)
        quote=edit.get("quote","")
        at=edit.get("at","")
        change=edit.get("set",{})
        reason=edit.get("reason","")
        event={"number":i,"path":name,"source":src,"at":at,"reason":reason,"status":"rejected"}
        history.append(event)
        if not r or not r.get("sha256") or edit.get("sha256")!=r["sha256"] or name not in docs:
            event["problem"]="missing_or_changed_target"
            continue
        if not quote.strip() or not reason.strip() or not any(
                at==pos and quote in text for pos,text in docs.get(src,{}).get("lines",[])):
            event["problem"]="missing_exact_evidence"
            continue
        h=witnesses.get(src,files.get(src,{}).get("sha256",""))
        if src!=name and (not h or edit.get("source_sha256")!=h):
            event["problem"]="changed_evidence"
            continue
        allowed=set(rules["fields"])-{"path","sha256","access","abstract"} | {"role","tags","folder","name","aliases"}
        valid=bool(change) and set(change)<=allowed
        for k,v in change.items():
            if k in {"tags","aliases"}:
                valid &= isinstance(v,list) and all(isinstance(x,str) and 0<len(x.strip())<=100 for x in v)
                if k=="aliases" and valid:
                    valid &= all(norm(x) in norm(quote) for x in v)
                if k=="tags" and valid:
                    valid &= len(v)<=rules["max_tags"] and len(set(v))==len(v)
                    valid &= not any(len(set(v)&set(group))>1 for group in rules.get("exclusive_tags",[]))
            elif not isinstance(v,str) or len(v)>500:
                valid=False
            elif k=="role":
                valid &= v in rules["roles"]
            elif k in {"year","doi","parent_doi"} and v:
                valid &= values(k,v)==[v] and norm(v) in norm(quote)
            elif k in {"author","title","journal","alias","id","version"} and v:
                valid &= norm(v) in norm(quote)
            elif k=="folder":
                valid &= bool(v) and not re.search(r"(^|/)\.\.?(/|$)|[:\\]|^/",v) and len(v.split("/"))<=5
            elif k=="name":
                valid &= bool(v) and not re.search(r"[\\/:]",v)
        if not valid:
            event["problem"]="invalid_fields_or_unattested_value"
            continue
        if len(quote)>225:
            event["problem"]="use_a_shorter_quote"
            continue
        proof=ref(at,quote,"review",src)
        event.update(status="applied",sha256=r["sha256"],source_sha256=h,
                     proof=proof,before={},after=change)
        if {"title","keywords"} & set(change) and "tags" not in change and r["tags"]:
            for old in r["tags"]:
                proof_old=r["evidence"].pop("tag:"+old,[])
                if proof_old:
                    r["candidates"].setdefault("tags",[]).append(
                        {"value":old,"proof":proof_old[0],"why":"metadata_changed"})
            r["tags"]=[]
            r["issues"].append("check_tags_after_edit")
        for k,v in change.items():
            dst=r if k in {"tags","aliases","role","folder","name"} else r["metadata"]
            event["before"][k]=dst.get(k)
            dst[k]=v
            if k=="role":
                r["confidence"]="reviewed" if v!="unknown" else "low"
            if k=="tags":
                r["issues"]=[x for x in r["issues"] if x not in {"check_tags_after_edit","tag_limit"}]
                for x in list(r["evidence"]):
                    if x.startswith("tag:"):
                        del r["evidence"][x]
                for x in v:
                    r["evidence"]["tag:"+x]=[proof]
            r["evidence"][k]=[proof]
            r["issues"]=[x for x in r["issues"] if x not in {"conflict:"+k,"invalid:"+k}
                         and not(k=="role" and v!="unknown" and x=="insufficient_role")]
    return history


def route_piece(value,limit=65):
    s=unicodedata.normalize("NFC",value)
    s=re.sub(r"[\x00-\x1f\x7f\\/:*?\"<>|\u202a-\u202e\u2066-\u2069]+","_",s)
    s=re.sub(r"\s+"," ",s).strip(" .")
    s=s.encode("utf-8")[:limit].decode("utf-8","ignore").rstrip(" .") or "unknown"
    if re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)",s):
        s="_"+s
    return s


def route(row,rules,force_hash=False):
    src=Path(row["path"])
    meta=row["metadata"]
    context={"role":rules["roles"][row["role"]],"year":meta.get("year") or "undated",
             "author":route_piece(re.split(r"[;；、]| and ",meta.get("author",""))[0] or "anon",24),
             "title":route_piece(meta.get("title") or meta.get("doi") or src.stem,80),
             "doi":route_piece(meta.get("doi") or "no-doi"),"stem":route_piece(src.stem),
             "tag":route_piece(row["tags"][0] if row["tags"] else "untagged"),
             "id":route_piece(meta.get("id") or row["sha256"][:12]),
             "journal":route_piece(meta.get("journal") or "unknown")}
    def format_one(s):
        if re.search("[{}]",re.sub(r"\{(?:\w+)\}","",s)):
            raise ValueError("invalid template")
        return re.sub(r"\{(\w+)\}",lambda m:context[m[1]],s)
    folder=row.get("folder") or format_one(rules["folder"])
    parts=[route_piece(s,40) for s in folder.split("/")]
    name=row.get("name") or format_one(rules["name"])
    if row.get("name") and src.suffix and name.lower().endswith(src.suffix.lower()):
        name=name[:-len(src.suffix)]
    ext="."+route_piece(src.suffix[1:],20) if src.suffix else ""
    mode=rules.get("hash_suffix","always")
    if mode not in {"always","collision"}:
        raise ValueError("hash_suffix must be always or collision")
    suffix="--"+row["sha256"][:12] if force_hash or mode=="always" else ""
    return "/".join(["library",*parts,route_piece(name,98)+suffix+ext])


def relate(rows,rules):
    # Canonical is a deterministic storage representative, not a claim of authority.
    groups=defaultdict(list)
    for r in rows:
        r["links"]=[]
        r["duplicate_of"]=""
        r["target"]=""
        if r["sha256"]:
            groups[r["sha256"]].append(r)
    representatives=[]
    for group in groups.values():
        group.sort(key=lambda r:(not r["eligible"],r["role"]=="unknown",not r.get("name"),
                                 -sum(bool(v) for v in r["metadata"].values()),r["path"]))
        head=group[0]
        representatives.append(head)
        if head["eligible"]:
            head["target"]=route(head,rules)
        for r in group[1:]:
            r["duplicate_of"]=head["path"]
            if r["eligible"]:
                r["target"]=head["target"]
            for k in ["doi","title","author","year","version","id"]:
                v,u=r["metadata"].get(k),head["metadata"].get(k)
                if v and u and norm(v)!=norm(u):
                    r["issues"].append("duplicate_disagrees:"+k)
                    head["issues"].append("duplicate_disagrees:"+k)
            if r["role"]!=head["role"]:
                for x in [r,head]:
                    x["issues"].append("duplicate_disagrees:role")
            r["links"].append({"kind":"exact_copy","to":head["path"],"basis":["sha256"]})
    buckets=defaultdict(list)
    for r in representatives:
        if r["target"]:
            buckets[norm(r["target"])].append(r)
    for bucket in buckets.values():
        if len(bucket)>1:
            for head in bucket:
                target=route(head,rules,force_hash=True)
                for item in groups[head["sha256"]]:
                    if item["eligible"]:
                        item["target"]=target
                        item["name_collision"]=True
    doi=defaultdict(list)
    titles=defaultdict(list)
    for r in representatives:
        m=r["metadata"]
        if m.get("doi"):
            doi[m["doi"]].append(r)
        if key(m.get("title","")):
            titles[key(m["title"])].append(r)
    for r in representatives:
        m=r["metadata"]
        neighbors=set()
        def link(t,kind,basis):
            if t is r or t["path"] in neighbors:
                return
            neighbors.add(t["path"])
            r["links"].append({"kind":kind,"to":t["path"],"basis":basis})
        if m.get("parent_doi") or m.get("parent_title"):
            candidates=doi.get(m.get("parent_doi"),[]) if m.get("parent_doi") else titles.get(key(m["parent_title"]),[])
            eligible=[t for t in candidates if t is not r and t["role"]!="supplement"]
            if m.get("parent_title"):
                eligible=[t for t in eligible if not t["metadata"]["title"] or key(t["metadata"]["title"])==key(m["parent_title"])]
            preferred=[t for t in eligible if t["role"]=="article"]
            targets=preferred if len(preferred)==1 else eligible
            if len(targets)!=1:
                r["issues"].append("unresolved_parent")
            for t in targets:
                link(t,"supplement_to" if r["role"]=="supplement" and len(targets)==1 else "possible_parent",
                     ["parent_doi","doi"] if m.get("parent_doi") else ["parent_title","title"])
        for t in doi.get(m.get("doi"),[]):
            if r is t:
                continue
            same=key(m["title"])==key(t["metadata"]["title"]) and bool(m["title"])
            if not same and m["title"] and t["metadata"]["title"]:
                r["issues"].append("doi_title_mismatch")
            if same and (r["role"]==t["role"] or "unknown" in {r["role"],t["role"]}):
                r["issues"].append("check_same_doi_version")
            link(t,"shared_doi_distinct_bytes",["doi","sha256"])
        for t in titles.get(key(m.get("title","")),[]):
            if r is t or t["path"] in neighbors:
                continue
            other=t["metadata"]
            if not (m.get("author") and key(m["author"])==key(other.get("author",""))):
                if m["title"] and len(key(m["title"]))>=5:
                    r["issues"].append("title_only_not_merged")
                continue
            close=bool(m.get("year") and other.get("year") and abs(int(m["year"])-int(other["year"]))<=4)
            basis=["title","author"]+(["year"] if close else [])
            possible=close and r["role"]!=t["role"] and "unknown" not in {r["role"],t["role"]}
            if not possible:
                r["issues"].append("check_version")
            link(t,"likely_version" if possible else "check_version",basis)
        if len(r["links"])>20:
            r["issues"].append("link_limit")
            r["links"]=r["links"][:20]
    for group in groups.values():
        for r in group[1:]:
            r["links"].extend(group[0]["links"])
            r["issues"].extend(x for x in group[0]["issues"] if x.startswith(("check_version","check_same_doi","doi_title_mismatch")))
    for r in rows:
        r["issues"]=sorted(set(r["issues"]))
        r["missing"]=[k for k in ("title","author","year","journal","doi","version") if not r["metadata"].get(k)]
