"""Evidence profiles, not a vote, pooled estimate or certainty scale."""
from collections import Counter,defaultdict
from screen import need


def pattern(c):
    pos,neg=c["+"]>0,c["-"]>0
    if pos and neg:
        return "opposed"
    if pos or neg:
        sign="support" if pos else "counter"
        return sign+("_with_unresolved" if c["?"] or c["0"] else "_only")
    if c["?"] or c["0"]:
        return "no_clear_direction"
    return "no_direct_units"


def profile(units):
    counts=Counter(s for u in units.values() for s in u["signals"])
    state=pattern(counts)
    pivotal={}
    for key,u in units.items():
        remaining=counts.copy()
        remaining.subtract(u["signals"])
        new=pattern(remaining)
        if new!=state:
            pivotal[key]=new
    return dict(pattern=state,n_units=len(units),drop_one_changes=pivotal)


def compare(matrix,plan):
    axes=plan["axes"]
    raw={k:[] for k in axes}
    ranks={"pass":0,"unclear":1,"risk":2}
    for m in matrix:
        for i,o in enumerate(m.get("observations",[]),1):
            ref=dict(id=m["id"],observation=i,signal=o["signal"],grade=m["quality"]["grade"])
            if "study" in m:
                ref["unit"]=m["study"]["id"]
            if "hold" in m:
                ref["hold"]=m["hold"]
            raw[o["axis"]].append(ref)

    comparisons={}
    for key,links in raw.items():
        direct=defaultdict(list)
        context,held=[],[]
        for ref in links:
            if ref["signal"]=="~":
                context.append(ref)
            elif "unit" not in ref or "hold" in ref:
                held.append(ref)
            else:
                direct[ref["unit"]].append(ref)
        units={u:dict(grade=max((r["grade"] for r in refs),key=ranks.get),
                      signals=sorted({r["signal"] for r in refs}),links=refs)
               for u,refs in direct.items()}
        restricted={k:v for k,v in units.items() if v["grade"]=="pass"}
        broad,narrow=profile(units),profile(restricted)
        positive=[u for u,v in units.items() if "+" in v["signals"]]
        negative=[u for u,v in units.items() if "-" in v["signals"]]
        # Keep ties. A human must compare directness and precision within this shortlist.
        def best(ids,sign):
            if not ids:
                return []
            level=min(ranks[units[u]["grade"]] for u in ids)
            return [r for u in ids if ranks[units[u]["grade"]]==level
                    for r in units[u]["links"] if r["signal"]==sign]
        flags=[]
        if held:
            flags.append("check unresolved identity before inference")
        if any("+" in v["signals"] and "-" in v["signals"] for v in units.values()):
            flags.append("opposite observations within a unit")
        if positive and negative and len(set(positive+negative))>1:
            flags.append("opposite observations across units")
        if broad["pattern"]!=narrow["pattern"]:
            flags.append("direction profile depends on quality restriction")
        if broad["drop_one_changes"] or narrow["drop_one_changes"]:
            flags.append("one unit can change a profile")
        if not restricted:
            flags.append("no passing direct unit")
        if len(restricted)==1:
            flags.append("single passing unit")
        comparisons[key]=dict(test=axes[key]["test"],units=units,context=context,held=held,
                              all=broad,restricted=narrow,
                              support=best(positive,"+"),counter=best(negative,"-"),
                              unresolved=[r for r in links if r["signal"] in ("0","?")],
                              warnings=flags)
    return comparisons


def rows(matrix):
    for row in matrix:
        for index,o in enumerate(row.get("observations",[]),1):
            yield dict(id=row["id"],record_id=row["record_id"],source_id=row["source_id"],
                       observation=index,study=row.get("study",{}).get("id","unresolved"),
                       held="hold" in row or "study" not in row,
                       grade=row["quality"]["grade"], **o)


def render(ledger,spec):
    """Project actual evidence into a user-authored object. No guessing of field names."""
    facts=list(rows(ledger["matrix"]))
    by_ref={(o["id"],o["observation"]):o for o in facts}
    index={m["id"]:m for m in ledger["matrix"]}
    def lookup(path,scope):
        node=scope
        for part in path.split("."):
            if isinstance(node,list) and part.isdigit() and int(part)<len(node):
                node=node[int(part)]
            elif isinstance(node,dict) and part in node:
                node=node[part]
            else:
                raise ValueError("Unknown projection: "+path)
        return node
    def visit(x,scope):
        if isinstance(x,list):
            return [visit(y,scope) for y in x]
        if not isinstance(x,dict):
            return x
        if set(x)=={"$get"}:
            return lookup(x["$get"],scope)
        if set(x)=={"$record"}:
            need(x["$record"] in index,"Unknown $record")
            return index[x["$record"]]
        if set(x)=={"$cite"}:
            key=x["$cite"]
            need(isinstance(key,list) and len(key)==2 and type(key[1]) is int and
                 tuple(key) in by_ref,"$cite requires [included record id, 1-based observation]")
            return by_ref[tuple(key)]
        if "$each" in x:
            need(set(x)<={"$each","where","as"},"Use $each, optional where and as")
            data=facts if x["$each"]=="observations" else lookup(x["$each"],scope)
            need(isinstance(data,list),"Project from an array")
            return [visit(x["as"],v) if "as" in x else v for v in data
                    if all(lookup(k,v)==value for k,value in x.get("where",{}).items())]
        return {k:visit(v,scope) for k,v in x.items()}
    need(isinstance(spec,dict),"Use original contract names in the answer")
    result=visit(spec,ledger)
    result.setdefault("case_id",ledger["case_id"])
    return result


def glance(ledger):
    yield "# "+ledger["protocol"]["question"]
    yield f"\n{ledger['status']} | {ledger['case_id']} | {ledger['protocol']['version']}"
    yield "\nDirections are relative to the stated test. See evidence.json for complete reasons and qualifiers."
    facts={(o["id"],o["observation"]):o for o in rows(ledger["matrix"])}
    for axis,s in ledger["comparisons"].items():
        yield "\n## "+axis+" · "+s["test"]
        yield f"All {s['all']['n_units']} units: {s['all']['pattern']}. Restricted {s['restricted']['n_units']}: {s['restricted']['pattern']}."
        for key in ("all","restricted"):
            if s[key]["drop_one_changes"]:
                yield f"- {key}, removal changes profile: {s[key]['drop_one_changes']}"
        for label in ("counter","support","unresolved","context","held"):
            for ref in s[label]:
                r=facts[(ref["id"],ref["observation"])]
                e=r["evidence"]
                yield f"- {label} [{r['id']} #{r['observation']}] {r['study']} ({r['grade']}) · {e['source']} {e['at']} · {e['quote']}"
        for w in s["warnings"]:
            yield "- "+w
    yield "\n## Screening"
    for m in ledger["matrix"]:
        dec=m.get("f",m.get("t",{}))
        yield f"- {m['id']} → {m['source_id']} | {m['state']} | {dec.get('rule','')} {m.get('why',dec.get('why',''))}"
    for item in ledger["issues"]:
        yield f"- {item['id']} · {item['kind']} · {item['detail']}"
