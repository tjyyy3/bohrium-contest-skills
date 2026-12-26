"""Lexical candidates and exclusions, never entailment or claims of absence."""
import re
import unicodedata
from collections import Counter,defaultdict
from math import log
from functools import lru_cache

def norm(s):
    return " ".join(unicodedata.normalize("NFKC",s).replace("−","-").split())

def terms(s):
    us=norm(s).casefold()
    atoms=set(re.findall(r"[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*",us))
    for run in re.findall(r"[\u3400-\u9fff]+",us):
        atoms.update(run[i:i+2] for i in range(max(1,len(run)-1)))
    return atoms

@lru_cache(maxsize=512)
def pattern(x):
    # Hyphenated identifiers and decimal fragments need boundaries.
    x=norm(x)
    pat = re.escape(x).replace(r"\ ",r"\s*")
    if re.match("[a-zA-Z0-9]",x):
        pat=r"(?<![a-zA-Z0-9])(?<![a-zA-Z0-9][-._])"+pat
    if x[0].isdigit():
        pat=r"(?<![±-])"+pat
    if re.search("[a-zA-Z0-9]$",x):
        pat+=r"(?![a-zA-Z0-9]|[-._][a-zA-Z0-9])"
    return re.compile(pat)

def literal(s,x):
    if ("-" in s or "±" in s) and x[0].isdigit():
        s=re.sub(r"([±-])\s+(?=\d)",r"\1",s)
    return bool(pattern(x).search(s))

NEGATION=re.compile(
    r"未能|未发现|未观察|未检测|无法证实|不支持|不显著|不能|无效|矛盾|相反|撤回|更正|失败|冲突"
    r"|\b(no|not|never|failed?|without|inconclusive|withdrawn|retract\w*|contrary|erratum|contradict\w*)\b"
)
CAUTION=re.compile(r"未|无效|不支持|不显著|不能|但|例外|相反|仅|撤回|更正|废止|失败|局限|冲突|\b(no|not|failed?|except|without|only|inconclusive|limit\w*|withdrawn|retract\w*|contrary|however|erratum)\b")

def groups(values):
    if not isinstance(values,list):
        raise ValueError("need and counter must be lists")
    result=[]
    for x in values:
        g=[x] if isinstance(x,str) else x
        if not isinstance(g,list) or not g or not all(isinstance(a,str) and a.strip() for a in g):
            raise ValueError("use nonempty strings or lists of alternative strings")
        result.append(g)
    return result

def matches(m,where):
    bad=[]
    for k,v in where.items():
        choices=v if isinstance(v,list) else [v]
        fields=m.get(k)
        values=fields if isinstance(fields,list) else [fields]
        if k not in m or not any(a in choices for a in values):
            bad.append(k)
    return bad

def diversify(pool):
    pool.sort(key=lambda r:(-r["matched"],-r["rank"],r["path"],r["ref"]))
    if not pool:
        return []
    first=pool[0]
    seen={first["_hash"]}
    lead=[first]
    rest=[]
    # A contrary result can share a file with the primary evidence.
    review=next((r for r in pool[1:] if r.get("check")=="counter term"),None)
    if review is None and first.get("check") not in ("counter term","negation or correction"):
        review=next((r for r in pool[1:] if r.get("check")=="negation or correction"),None)
    if review is None and not first.get("check"):
        review=next((r for r in pool[1:] if r.get("check")),None)
    if review:
        lead.append(review)
        seen.add(review["_hash"])
    for row in pool[1:]:
        if row is review:
            continue
        if row["_hash"] in seen:
            rest.append(row)
        else:
            lead.append(row)
            seen.add(row["_hash"])
    return lead+rest

def search(manifest,chunks,q):
    if not isinstance(q,dict) or set(q)-{"id","text","need","where","counter","k","window","offset"}:
        raise ValueError("query fields: id text need where counter k window offset")
    if not all(isinstance(q.get(k),str) and q[k].strip() for k in ("id","text")):
        raise ValueError("provide string query id and text")
    need=groups(q.get("need",[]))
    counter=groups(q.get("counter",[]))
    k=q.get("k",5)
    window=q.get("window",0)
    offset=q.get("offset",0)
    where=q.get("where",{})
    if not isinstance(where,dict) or not all(type(x)==int for x in (k,window,offset)) or not (1<=k<=100 and 0<=window<=5 and offset>=0):
        raise ValueError("where is a map; k 1..100, window 0..5, offset >=0")
    files={r["path"]:r for r in manifest["files"]}
    target=terms(q["text"])
    scored=[]
    computed={}
    query_text=norm(q["text"]).casefold()
    freq=Counter()
    seen=set()
    for i,c in enumerate(chunks):
        m=files[c["path"]]
        context=[c]
        structured=m["format"] in {"csv","tsv","xlsx","json","jsonl","ndjson"}
        if window and not structured:
            context=[r for r in chunks[max(0,i-window):i+window+1] if r["path"]==c["path"]]
        raw=c["text"]
        if raw not in computed:
            s=norm(raw)
            overlap=terms(s)&target
            tests=[any(literal(s,x) for x in alternatives) for alternatives in need]
            flag=any(literal(s,x) for group in counter for x in group)
            computed[raw]=(s,overlap,tests,flag,query_text in s.casefold())
        s,overlap,tests,flag,exact=computed[raw]
        if not (overlap or any(tests) or flag or exact):
            continue
        bad=matches({**m["meta"],"path":m["path"],"format":m["format"]},where)
        missing=["|".join(group) for group,ok in zip(need,tests) if not ok]
        key=(m["sha256"],c["loc"],c["text"])
        if key not in seen:
            seen.add(key)
            freq.update(overlap)
        row=dict(ref=c["ref"],path=c["path"],loc=c["loc"],version=m["meta"].get("version","?"),
                 matched=sum(tests),excerpt=c["text"][:220],_hash=m["sha256"])
        if len(c["text"])>220:
            row["clipped"]=True
        if window and not structured:
            row["window_refs"]=[r["ref"] for r in context]
            if missing:
                combined=norm(" ".join(r["text"] for r in context))
                if all(any(literal(combined,x) for x in group) for group in need):
                    row["check"]="adjacent only; verify same subject"
        if flag:
            row["check"]="counter term"
        elif NEGATION.search(s.casefold()):
            row["check"]="negation or correction"
        elif CAUTION.search(s.casefold()):
            row["check"]="read qualifier"
        if bad:
            row["outside"]=bad
        if missing:
            row["missing"]=missing
        scored.append((row,key,overlap,not bad and not missing, exact))
    scored.sort(key=lambda x:files[x[0]["path"]]["meta"].get("primary") is not True)
    bins=[{},{}]
    for row,key,overlap,good,exact in scored:
        row["rank"]=round(sum(1+log((1+len(seen))/(1+freq[t])) for t in overlap)+3*exact,3)
        bucket=bins[0 if good else 1]
        if key not in bucket:
            bucket[key]=row
        else:
            bucket[key]["copies"]=bucket[key].get("copies",0)+1
    result={"query":q,"coverage":manifest["coverage"],"totals":{}}
    for name,bucket in zip(("hits","near"),bins):
        result["totals"][name]=len(bucket)
        candidates=diversify(list(bucket.values()))
        result[name]=[{a:b for a,b in row.items() if a!="_hash"}
                      for row in candidates[offset:offset+k]]
    return result
