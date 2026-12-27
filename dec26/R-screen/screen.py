"""Review judgments. The reader supplies meaning, the program verifies links and structure."""
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import re
from sources import clean, digest, span, term_pattern


def need(condition, message):
    if not condition:
        raise ValueError(message)


def text(x):
    return isinstance(x,str) and bool(x.strip())


def validate(p):
    for k in ("version","reviewer","question","scope","timing","independence","intent"):
        need(text(p.get(k)), "Describe "+k)
    need(p.get("basis") in ("full","supplied"), "basis must be full or supplied")
    for k in ("rules","domains","axes"):
        need(isinstance(p.get(k),dict) and p[k] and all(text(i) for i in p[k]),"Define "+k)
    for k in ("rules","domains"):
        need(all(text(v) for v in p[k].values()), "Give operational tests for "+k)
    for key,a in p["axes"].items():
        need(isinstance(a,dict) and text(a.get("test")), f"{key}: missing proposition & conditions")
        need(a.get("better","manual") in ("lower","higher","manual"), key+": better")
        if "require" in a:
            need(isinstance(a["require"],list) and a["require"],"Give local condition groups")
            for terms in a["require"]:
                term_pattern(terms)
        if a.get("better","manual") != "manual":
            need(text(a.get("unit")) and text(a.get("order")),key+": give unit and pair order")
    need(isinstance(p.get("search"),dict) and p["search"],"Missing local search")
    need(p.get("mode","review") in ("review","screen","protocol"),"Unknown mode")
    need("pilot" not in p or type(p["pilot"]) is bool,"pilot must be boolean")
    for query in p.get("planned",[]):
        need(isinstance(query,dict) and all(text(query.get(k)) for k in
             ("database","fields","expression","limits","intent")),"Incomplete planned search")
        need(not {"hits","hit_count","run_date","executed"} & query.keys(),
             "Keep execution counts and dates out of unrun plans")


def keys(row):
    meta = row["meta"]
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "",meta.get("doi","").lower())
    if re.fullmatch(r"10\.\d{4,9}/\S+",doi):
        yield "doi:"+doi
    if meta.get("report","").lower() not in ("","-","?","na","n/a","unknown","none"):
        yield "report:"+meta["report"]
    if row["blocks"]:
        yield "body:"+digest(row["blocks"])[:24]
    if meta.get("title"):
        yield "title:"+clean(meta["title"]).casefold()
    if row["source_id"]!="":
        yield "source:"+str(row["source_id"])


def groups(db):
    index = defaultdict(list)
    for rid,row in db.items():
        for k in keys(row):
            index[k].append(rid)
    return {k:v for k,v in index.items() if len(v)>1}


def decision(item,row,p,stage):
    """Explicit failure outranks an unknown. Plan order breaks ties within one stage."""
    def cite(ref):
        if stage=="t":
            k = ref[0] if isinstance(ref,list) and ref else ref
            return span(row, ref, title=isinstance(k,str) and k.startswith("M."))
        return span(row,ref)

    def one(x,code=None):
        if isinstance(x,list) and x and isinstance(x[0],str) and x[0][:1] in ("-","?"):
            action = "out" if x[0][0]=="-" else "wait"
            rule = x[0][1:] or code
            need(rule in p["rules"] and (code is None or code==rule),"Unknown or conflicting criterion")
            need(len(x) in (2,3) and text(x[-1]),"Provide a reason for "+rule)
            need(len(x)==3 or action=="wait","Exclusion requires evidence")
            out = dict(action=action,rule=rule,test=p["rules"][rule],why=x[-1])
            if len(x)==3:
                out["evidence"] = cite(x[1])
                if action=="out" and stage=="f" and p["basis"]=="full":
                    need(not out["evidence"]["at"].startswith(("R:","R/")),
                         "Use full material for full-text decisions")
            return out
        basis = cite(x)
        if stage=="f" and p["basis"]=="full":
            need(not basis["at"].startswith(("R:","R/")),"Use full material for full-text decisions")
        why = (p["rules"][code] if code else
               "Plausible under title/abstract screen. No decisive failure in cited material." if stage=="t" else
               "Reader affirms all listed criteria on the cited material.")
        return dict(action="in",rule=code or "ALL",why=why,evidence=basis)

    if isinstance(item,dict):
        need(set(item)==set(p["rules"]),"Per-criterion decisions must cover all rules")
        checks = {code:one(item[code],code) for code in p["rules"]}
        first = min(checks.values(), key=lambda v: ["out","wait","in"].index(v["action"]))
        result = dict(first,checks=checks)
        if first["action"]=="in":
            result = dict(action="in",rule="ALL",why="All listed tests passed.",checks=checks)
    else:
        result = one(item)
    return dict(result,by=p["reviewer"],version=p["version"])


def quality(raw,row,p):
    if isinstance(raw,dict):
        need(set(raw)==set(p["domains"]),"Incomplete quality domains")
        raw=[raw[k] for k in p["domains"]]
    need(isinstance(raw,list) and len(raw)==len(p["domains"]),"One mark per quality domain")
    appraisal={}
    for (name,test),x in zip(p["domains"].items(),raw):
        if isinstance(x,str) and x.startswith("+"):
            x=["+",x[1:],test]
        need(isinstance(x,list) and len(x)==3 and x[0] in ("+","-","?") and text(x[2]),
             "Use +address or [+/−/?,address,reason] for "+name)
        appraisal[name]=dict(mark=x[0],test=test,why=x[2],evidence=span(row,x[1]))
    labels={v["mark"] for v in appraisal.values()}
    grade="risk" if "-" in labels else "unclear" if "?" in labels else "pass"
    return dict(grade=grade, domains=appraisal, use="retain in restricted set" if grade=="pass"
                else "show in all evidence only; exclude unit in restriction")


NUMBER=r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?"
PAIR=re.compile(r"(?<![\w.,])("+NUMBER+r")\s+vs\.?\s+("+NUMBER+r")(?!\d|[.,]\d)",re.I)


def observation(x,row,p):
    need(isinstance(x,list) and len(x) in (3,4),"Use [axis,address,signal,optional interpretation]")
    axis,ref,sign=x[:3]
    need(axis in p["axes"],"Unknown axis "+str(axis))
    a=p["axes"][axis]
    evidence=span(row,ref)
    if len(x)==4:
        need(text(x[3]),"Use a concrete interpretation")
    result=dict(axis=axis, evidence=evidence)
    if "require" in a:
        found=[]
        for terms in a["require"]:
            match=term_pattern(terms).search(evidence["quote"].casefold())
            need(match, f"{axis}: cited passage lacks required condition {terms}")
            found.append(match.group())
        result["condition_matches"]=found
    if len(x)==4:
        result["interpretation"]=x[3]
    if sign in ("pair","reverse"):
        need(a.get("better") in ("lower","higher"),"Pair requires prespecified direction")
        q=evidence["quote"]
        need(not re.search(r"±|[<>≤≥≈~]|\+\s*/\s*[-−]|\b(?:SD|SE|SEM)\s*[:=]?\s*$",q,re.I),
             "Uncertain or bounded values. Use manual direction and explain the uncertainty.")
        pairs=list(PAIR.finditer(q))
        need(len(pairs)==1,"Need exactly one numeric A vs B pair; otherwise use manual judgment")
        m=pairs[0]
        need(not re.search(r"\b(?:SD|SE|SEM)\s*[:=]?\s*$",q[:m.start()],re.I),
             "Do not treat dispersion as an estimate")
        # Stop at a genuine unit boundary, not the prefix of a compound unit.
        unit=r"\s*"+re.escape(a["unit"])+r"(?=$|[.,;:!?。)；，](?:\s|$)|\s+(?:at|after|on|under|for)\s)"
        need(re.match(unit,q[m.end():]),"Unit mismatch. Check scale and denominator.")
        need(not re.search(r"\b(includes?|spans?|cross(?:es|ed)?)\s+(?:the\s+)?(?:zero|0\b|null|both)"
                           r"|\bnot significant\b|跨零|方向不明",q,re.I),
             "Interval or null qualification. Use a manual, explained signal.")
        left,right=[Decimal(v.replace("−","-")) for v in m.groups()]
        need(all(abs(n.adjusted())<1000 and len(n.as_tuple().digits)<=25 for n in (left,right)),
             "Use manual comparison for extreme values")
        if sign=="reverse":
            left,right=right,left
        with localcontext() as context:
            context.prec=60+abs(left.adjusted()-right.adjusted())
            result.update(order=a["order"],reversed=sign=="reverse",values=[str(left),str(right)],
                          unit=a["unit"],delta=str(left-right),better=a["better"])
        sign="0" if left==right else "+" if (left<right)==(a["better"]=="lower") else "-"
    else:
        need(sign in ("+","-","?","0","~"),"Unknown signal")
        need(len(x)==4,"Explain manual direction, ambiguity or context")
    return dict(result,signal=sign)


def evaluate(db,p,notes,search):
    need(isinstance(notes,dict) and set(notes)<=set(db),"Map decisions by original record id")
    matrix=[]
    issues=[]
    hints=groups(db)
    missed=set(search["misses"])
    retained={rid for rid in db if isinstance(notes.get(rid,{}),dict) and "dup" not in notes.get(rid,{})}
    for rid,row in db.items():
        entry={k:v for k,v in row.items() if k!="blocks"}
        entry.update(id=rid, hit=rid not in missed, reviewer=p["reviewer"],version=p["version"],
                     state="title_pending")
        matrix.append(entry)
        def issue(kind,reason):
            issues.append(dict(id=rid,kind=kind,detail=reason))

        if row["issue"]:
            kind = ("missing" if row["issue"] in ("file_missing","material_missing","unresolved_source_link")
                    else "uncertain" if row["issue"]=="blank_pages_check" else "failure")
            issue(kind,row["issue"])
        n=notes.get(rid,{})
        try:
            need(isinstance(n,dict) and set(n)<={"dup","t","f","study","q","e","why","distinct","adjudication"},
                 "Check decision keys")
            if "dup" in n:
                need(len(n)==1 and isinstance(n["dup"],list) and len(n["dup"])==2,
                     "Duplicate requires only [retained id,reason]")
                other,why=n["dup"]
                need(other in retained and text(why),"Invalid retained id or duplicate rationale")
                a=row["meta"].get("segment")
                b=db[other]["meta"].get("segment")
                need(not (a and b and a!=b and row["source_id"]!="" and
                          row["source_id"]==db[other]["source_id"]),
                     "Different segments of the same source must be reviewed separately")
                overlap=sorted(k for k in set(keys(row))&set(keys(db[other]))
                               if k.startswith(("doi:","report:","body:")))
                need(overlap,"A shared source or title alone is insufficient to delete a record")
                entry.update(state="duplicate",kept=other,why=why,match=overlap)
                continue
            for k in ("why","distinct","adjudication"):
                if k in n:
                    need(text(n[k]),"Explain "+k)
                    entry[k]=n[k]
            if "t" not in n:
                need(not n,"Missing title decision before later judgments")
                issue("uncertain","title not screened")
                continue
            for stage in ("t","f"):
                if stage=="f" and stage not in n:
                    issue("uncertain","No material decision")
                    break
                dec=decision(n[stage],row,p,stage)
                entry[stage]=dec
                if stage=="f" and dec["action"]!="wait":
                    need(row["blocks"] and (p["basis"]!="full" or row["level"]=="full"),
                         "No confirmed full text. Mark pending or use a justified supplied-material protocol.")
                    need(row["issue"]!="unresolved_source_link","Cannot attest a broken source link")
                if dec["action"]=="wait":
                    issue("uncertain",dec["why"])
                    break
                if dec["action"]=="out":
                    entry["state"]="title_out" if stage=="t" else "material_out"
                    break
                entry["state"]="material_pending" if stage=="t" else "included"
            if entry["state"]!="included":
                need("f" not in n or entry.get("t",{}).get("action")=="in","Material after title stop")
                need(not {"study","q","e"}&n.keys(),"Do not extract from excluded or pending material")
                continue
            if p.get("mode")=="screen" and not {"study","q","e"}&n.keys():
                continue
            if not {"q","e"}<=n.keys():
                issue("uncertain","appraisal or extraction not finished")
                continue
            qa=quality(n["q"],row,p)
            need(isinstance(n["e"],list) and n["e"],"Give observations or explain as context")
            observations=[observation(x,row,p) for x in n["e"]]
            if "study" in n:
                unit=n["study"]
                need(isinstance(unit,list) and len(unit)==2 and text(unit[0]),"study=[independent unit,address]")
                need(unit[0].strip().casefold() not in ("?","unknown","unclear","n/a","未知"),
                     "Omit study when identity is uncertain")
                entry["study"]=dict(id=unit[0],evidence=span(row,unit[1]))
            elif any(o["signal"]!="~" for o in observations):
                issue("uncertain","independence unknown; display only")
            if p["basis"]=="full":
                used=[o["evidence"] for o in observations]+[v["evidence"] for v in qa["domains"].values()]
                if "study" in entry:
                    used.append(entry["study"]["evidence"])
                need(not any(e["at"].startswith(("R:","R/")) for e in used),
                     "Record-only excerpt cannot substitute for full material")
            entry.update(quality=qa,observations=observations)
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            raise ValueError(f"{rid}: {exc}") from exc

    lookup={m["id"]:m for m in matrix}
    # A title rejection or confirmed mirror does not require an additional full report.
    issues=[i for i in issues if not (lookup[i["id"]]["state"] in ("title_out","duplicate")
            and i["detail"] in ("material_missing","file_missing"))]
    for hint,ids in hints.items():
        live=[lookup[k] for k in ids if lookup[k]["state"]=="included"]
        if len(live)<2 or hint.startswith("title:"):
            continue
        units={m.get("study",{}).get("id") for m in live}
        if len(units)>1 and not all(m.get("distinct") for m in live):
            for m in live:
                m["hold"]="check overlap: "+hint
            issues.append(dict(id=ids,kind="uncertain",detail="different units share "+hint))
    counts=Counter(x["state"] for x in matrix)
    flow={k:counts[k] for k in ("duplicate","title_pending","title_out","material_pending",
                                "material_out","included")}
    need(sum(flow.values())==len(db),"Record count mismatch")
    flow.update(records=len(db), source_ids=len({v["source_id"] for v in db.values() if v["source_id"]!=""}),
                no_source_id=sum(v["source_id"]=="" for v in db.values()),
                direct_units=len({m["study"]["id"] for m in matrix if "study" in m and "hold" not in m
                                  and any(o["signal"]!="~" for o in m["observations"])}),
                title_queue=len(db)-counts["duplicate"],
                material_queue=counts["included"]+counts["material_out"]+counts["material_pending"],
                full_examined=sum("f" in m and m["level"]=="full" and m["f"]["action"]!="wait" for m in matrix),
                included_misses=[m["id"] for m in matrix if m["state"]=="included" and not m["hit"]])
    return matrix,flow,issues
