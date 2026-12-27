"""Regression checks using only invented materials. Usage: python -B checks.py NEW_DIR"""
import argparse
import contextlib
import copy
import io
import json
from pathlib import Path
from compare import compare,render
from contract import inspect_result
from demo import demo
from review import BASE,assemble,build,freeze,read,recover,save,verify
from screen import decision,evaluate,observation,validate
from sources import collect,search,span


def reject(fn,message):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc),str(exc)
    else:
        raise AssertionError("Should have rejected "+message)


def leaves(x):
    if isinstance(x,dict):
        return sum(map(leaves,x.values()))
    if isinstance(x,list):
        return sum(map(leaves,x))
    return 1


def expand(notes,db):
    """An explicit-input control: require addresses plus the original literal at each use."""
    domains=list(read(BASE/"example"/"plan.json")["domains"].values())
    result=copy.deepcopy(notes)
    for rid,n in result.items():
        def literal(ref):
            x=span(db[rid],ref,title=isinstance(ref,str) and ref.startswith("M."))
            return [x["at"],x["quote"]]
        for key in ("t","f"):
            dec=n.get(key)
            if isinstance(dec,dict):
                n[key]={k:literal(v) for k,v in dec.items()}
            elif isinstance(dec,str):
                n[key]=literal(dec)
            elif isinstance(dec,list) and len(dec)==3:
                dec[1]=literal(dec[1])
        if "study" in n:
            n["study"][1]=literal(n["study"][1])
        for i,v in enumerate(n.get("q",[])):
            if isinstance(v,str):
                n["q"][i]=["+",literal(v[1:]),domains[i]]
            else:
                v[1]=literal(v[1])
        for o in n.get("e",[]):
            o[1]=literal(o[1])
    return result


def clocks(w):
    ledger=read(w/"evidence.json")
    state=recover(w,True)
    frozen,snap,db,run=state
    p=frozen["plan"]
    n=read(BASE/"example"/"notes.json")
    room,cold=[ledger["comparisons"][x] for x in ("room","cold")]
    f=ledger["flow"]
    assert (f["records"],f["source_ids"],f["direct_units"],f["included"])==(10,9,3,6)
    assert (f["duplicate"],f["title_out"],f["material_out"],f["material_pending"])==(1,1,1,1)
    assert room["all"]["pattern"]=="opposed" and len(room["units"]["X"]["links"])==2
    assert room["restricted"]["pattern"]=="counter_with_unresolved"
    assert room["all"]["drop_one_changes"]["Y"]=="support_with_unresolved"
    assert len(room["context"])==1 and room["counter"][0]["id"]=="r4"
    assert cold["restricted"]["pattern"]=="no_direct_units"
    assert cold["all"]["n_units"]==1 and run["misses"]==["r8"]
    assert frozen["frozen_utc"]<=snap["started_utc"]<=snap["ended_utc"]
    ref=expand(n,db)
    expanded=assemble(state,ref,ledger["changes"])
    assert expanded["matrix"]==ledger["matrix"] and expanded["comparisons"]==ledger["comparisons"]
    def size(v):
        return len(json.dumps(v,separators=(",",":"),ensure_ascii=False).encode())
    print("Same matrix and profiles. Decision inputs (scalar values, compact UTF-8 bytes)")
    print("explicit",leaves(ref),size(ref),"short",leaves(n),size(n))
    reject(lambda:span(db["r1"],["F:L3","3.4 vs 2.0 ms"]),"missing or ambiguous")
    reject(lambda:observation(["room","F:L4","pair"],db["r1"],p),"required condition")
    reject(lambda:observation(["cold","F:L3","pair"],db["r2"],p),"required condition")
    reject(lambda:render(ledger,{"test":{"$cite":["r9",1]}}),"$cite")
    reject(lambda:render(ledger,{"x":{"$get":"flow.missing"}}),"Unknown projection")
    projected=render(ledger,{"rows":{"$each":"observations","where":{"axis":"room","signal":"-"},
                                     "as":{"ref":{"$get":"id"},"offset":{"$get":"evidence.offset"}}}})
    assert projected["rows"]==[{"ref":"r4","offset":0}]
    reject(lambda:evaluate(db,p,{**n,"r8":dict(n["r8"],f="*")},run),"Material after title stop")
    reject(lambda:evaluate(db,p,{**n,"r10":{"dup":["r8","Unrelated"]}},run),"insufficient")
    reject(lambda:evaluate(db,p,{**n,"r2":{"dup":["r1","Same report"]}},run),"Different segments")
    assert db["r2"]["meta"]["segment"]=="cold" and db["r2"]["origins"]["M.segment"].endswith("/1/segment")
    reject(lambda:evaluate(db,p,{**n,"r1":dict(n["r1"],q=["+F:L2"])},run),"One mark")
    wrong=copy.deepcopy(db)
    wrong["r1"]["level"]="excerpt"
    reject(lambda:evaluate(wrong,p,n,run),"No confirmed full text")
    reject(lambda:decision(["-other","M.abstract","Scope"],db["r1"],p,"t"),"criterion")
    vote=decision({"P":["?","Unknown sample"],"C":["-","F:L1","Wrong control"],
                   "O":["-","F:L3","Wrong outcome"]},db["r1"],p,"f")
    assert vote["rule"]=="C" and vote["checks"]["O"]["action"]=="out"
    mixed=copy.deepcopy(n)
    mixed["r3"]["e"]=[["room","F:L3","reverse"]]
    # A deliberately inconsistent annotation tests contradiction reporting, not the science.
    matrix,_,_=evaluate(db,p,mixed,run)
    assert "opposite observations within a unit" in compare(matrix,p)["room"]["warnings"]
    held=copy.deepcopy(n)
    held["r2"]["study"][0]="Other"
    matrix,_,problems=evaluate(db,p,held,run)
    assert compare(matrix,p)["cold"]["held"] and any("share" in v["detail"] for v in problems)
    empty=search(db,{"title":[["nonexistent literal"]]})
    matrix,flow,_=evaluate(db,p,n,empty)
    assert empty["n_hits"]==0 and len(flow["included_misses"])==6
    errors,_=inspect_result("a",{"output_contract":["review.items[].ref"]},
                            {"case_id":"a","review":{"items":[{}]}})
    assert errors and "ref" in errors[0]
    errors,_=inspect_result("a",{"output_contract":{"fields":[{"name":"ids","type":"array",
                            "minItems":1}] }},{"case_id":"a","ids":[]})
    assert errors
    print("Screening, attribution, quality, opposing readings, search misses and projection checked.")


def transfer(root):
    # New topic, nested headings, external TSV, non-English labels, missing attachment.
    root.mkdir()
    (root/"export.tsv").write_text(
        "uid\tlabel\tfile\tgroup\n001\t缓存吞吐\tbench.txt\tU\n002\t缓存系统\tabsent.txt\tV\n",
        encoding="utf-8")
    (root/"bench.txt").write_text(
        "Trial A. Random order. Same load. All runs reported.\nStock vs cache: 8 vs 12 req/s.\n"
        "Cache vs stock: 8 vs 12 req/s.\n",encoding="utf-8")
    m={"table":"export.tsv","id":"uid","title":"label","link":"group","file_level":"full"}
    db=collect(root,{},m)
    p=dict(question="Does cache improve throughput?",version="t1",reviewer="reader",timing="synthetic",
           scope="Local TSV, all years, all languages",intent="Check Chinese and English device terms",
           search={"title":[["缓存","cache"]]},rules={"P":"Compare cache with stock"},
           independence="By trial",domains={"order":"Random order","load":"Fixed load"},
           axes={"speed":{"test":"Cache improves throughput in req/s","better":"higher","unit":"req/s",
                          "order":"cache then stock"}},basis="full")
    validate(p)
    run=search(db,p["search"])
    n={"001":{"t":"M.title","f":"L2","study":["A","L1"],"q":["+L1","+L1"],
              "e":[["speed","L2","reverse"]]},"002":{"t":"M.title","f":["?P","Get report"]}}
    matrix,flow,issues=evaluate(db,p,n,run)
    assert run["n_hits"]==2 and flow["material_pending"]==1 and issues[0]["kind"]=="missing"
    assert compare(matrix,p)["speed"]["all"]["pattern"]=="support_only"
    assert matrix[0]["observations"][0]["delta"]=="4"
    obs=observation(["speed","L3","pair"],db["001"],p)
    assert obs["delta"]=="-4" and obs["signal"]=="-"
    def pair(q):
        row=dict(db["001"],blocks={"L1":q})
        return observation(["speed","*","pair"],row,p)
    for q in ("6 vs 10 req/s·m⁻²","6 vs 10 req/s per m2","6 vs 10 req/s/h","6 vs 10 req/sec"):
        reject(lambda:pair(q),"Unit mismatch")
    reject(lambda:pair("7 vs 8 req/s, CI includes zero"),"Interval")
    for x in ("12 ± 4 vs 16 req/s","≤2 vs 7 req/s","1 +/- 4 vs 5 req/s"):
        reject(lambda:pair(x),"bounded")
    reject(lambda:collect(root,{},dict(m,id="nonexistent")),"Mapped ID")
    absent=collect(root,{"records":[{"id":"x","title":"out of scope"}]}, {})
    _,_,closed=evaluate(absent,p,{"x":{"t":["-P","M.title","Other subject."]}},{"misses":["x"]})
    assert not closed
    errors,_=inspect_result("x",{"output_contract":{"notes":"array","constraints":"array"}},{"case_id":"x"})
    assert len(errors)==2
    reject(lambda:pair("1 vs 2 req/s. 3 vs 4 req/s."),"exactly one")
    assert pair("-0.1 vs −0.20 req/s")["delta"]=="0.10" and pair("3 vs 3 req/s")["signal"]=="0"
    assert not search(db,{"title":[["cache"]]})["hits"]
    print("Transfer checked. Same numbers under reversed arms give +4 and -4 req/s; partial unit matches rejected.")


def plan_only(base):
    plan=read(BASE/"example"/"plan.json")
    plan.update(question="Future screen",mode="protocol",pilot=False)
    plan["planned"]=[dict(database="Example local catalog",fields="title, abstract",
                      expression='(clock OR clocks) AND ("time offset" OR "timing error")',
                      limits="All years and languages",intent="Pilot before study selection")]
    src=base/"protocol-source"
    save(src/"case.json",{"case_id":"plan-only","output_contract":["status","method"]})
    save(base/"plan.json",plan)
    save(base/"fields.json",{"status":{"$get":"status"},"method":{"$get":"protocol"}})
    work=base/"protocol"
    a=argparse.Namespace(input=src,plan=base/"plan.json",work=work,map=None,amend=None,
                         reason=None,notes=None,answer=base/"fields.json",out=base/"planned.json")
    freeze(a)
    build(a)
    a.result=a.out
    a.external=False
    verify(a)
    e=read(work/"evidence.json")
    assert e["status"]=="protocol_only" and e["search"]["kind"]=="not run" and "n_hits" not in e["search"]
    assert e["flow"]=={"screened":False,"indexed":False}
    plan["planned"][0]["hits"]=0
    reject(lambda:validate(plan),"unrun plans")
    save(src/"extra.json",{"data":"changed"})
    reject(lambda:verify(a),"Input files changed")
    print("Unrun prospective search separate from zero hits. Input drift detected.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",type=Path,help="new directory")
    args=parser.parse_args()
    root=args.target.resolve()
    root.mkdir(parents=True,exist_ok=False)
    with contextlib.redirect_stdout(io.StringIO()):
        w=demo(root/"clock")
    clocks(w)
    transfer(root/"software")
    plan_only(root)
    print("All checks passed on synthetic inputs.")


if __name__=="__main__":
    main()
