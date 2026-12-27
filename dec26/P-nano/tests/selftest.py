"""Run from the package with python -B tests/selftest.py ../nano-check."""
import contextlib
import csv
import io
import json
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/"scripts"))
from assemble import assemble
from contracts import project
from ground import inspect_claim
from materials import dump, index, locate, read
from nano import build, prepare

EX = BASE / "examples"


def require(ok, label):
    if not ok:
        raise AssertionError(label)


def locator_comparison():
    # Same available units, fragments and human-labelled desired outcomes.
    raw = {"A.1":"Drift was −2.5 V. Final value: 5 μm.", "A.2":"Run IV. Run IV.",
           "B.1":"Yield fell 7%.", "B.2":"Δ = −4 mV. 信号未增加。"}
    data = {"sources":{"A":{"file":"a.txt"},"B":{"file":"b.txt"}},
            "units":{uid:dict(source_id=uid[0],text=s,locator={}) for uid,s in raw.items()}}
    probes = [
        ("signed",True,["A.1","−2.5 V"]), ("greek",True,["A.1","5 μm"]),
        ("whole",True,["B.1","Yield fell 7%."]), ("chinese",True,["B.2","信号未增加"]),
        ("second",True,["A.2","Run IV.","supports",8]), ("punctuation",True,["B.2","Δ = −4 mV."]),
        ("source",False,["A.1","Yield fell 7%."]), ("unit",False,["B.2","Yield fell 7%."]),
        ("ambiguous",False,["A.2","Run IV."]), ("wrong offset",False,["A.2","Run IV.","supports",1]),
        ("lost sign",False,["A.1","Drift was 2.5 V"]), ("wrong case",False,["B.1","yield fell 7%."]),
        ("wrong glyph",False,["A.1","5 µm"]), ("invented",False,["A.1","Yield rose 2%."])]
    scores = {k:{"correct":0,"false_accept":0,"false_reject":0} for k in
              ("any_unit_literal","target_literal","locate")}
    for label, wanted, ref in probes:
        accepted = [any(ref[1] in value for value in raw.values()),ref[1] in raw[ref[0]]]
        try:
            loc = locate(ref,data)["locator"]
            require(raw[ref[0]][slice(*loc["span"])] == ref[1],label)
            accepted.append(True)
        except ValueError:
            accepted.append(False)
        for score, actual in zip(scores.values(),accepted):
            score["correct" if actual == wanted else "false_accept" if actual else "false_reject"] += 1
        require(accepted[-1] == wanted, label)
    return dict(n=len(probes),positive=sum(int(want) for _,want,_ in probes),methods=scores)


def independent_replay(root, data):
    # Independently read the simple fixture formats, without the index or locate().
    count = 0
    src = {s["source_id"]:s for s in data["sources"]}
    for np in data["nanopublications"]:
        prov = np["provenance"]
        require(prov["about"] == np["assertion"]["id"],"provenance target")
        require(np["publication_info"]["about"] == np["nanopub_id"],"publication target")
        for e in prov["evidence"]:
            loc = e["locator"]
            file = root / src[e["source_id"]]["file"]
            raw = file.read_text(encoding="utf-8-sig")
            if file.suffix==".json":
                raw = json.loads(raw)
                for part in loc["pointer"][1:].split("/"):
                    raw = raw[int(part)] if isinstance(raw,list) else raw[part]
            elif file.suffix==".csv":
                raw = list(csv.reader(io.StringIO(raw)))[loc["row"]-1][loc["column"]-1]
            a,b = loc["span"]
            offset = loc.get("offset",0)
            require(raw[offset+a:offset+b] == e["quote"], e["evidence_id"])
            count += 1
    return count


def exercise(root):
    sample = EX/"input"
    d = read(EX/"draft.json")
    idx = index(sample,d["pick"])
    prepare(sample,root/"work",d["pick"])
    for check in (False,True):
        require(build(sample,EX/"draft.json",root/"out",check)==0,"build and replay")
    data = read(root/"out"/"evidence.json")
    records = data["nanopublications"]
    require(len(records)==len(d["claims"]) and len(data["answers"])==len(d["answers"]),"coverage")
    require(data["status"]=="partial" and not data["review"],"explicit material gaps")
    require(data["conflicts"][0]["claims"]==["c01","c16"] and len(data["conflicts"])==1,"versions")
    require(len(data["different_scopes"])==3,"scope separation")
    require(len({n["nanopub_id"] for n in records})==len(records),"unique local IDs")
    require([s["metadata"]["version"][0]["value"] for s in data["sources"][:2]]==["v1","v2"],"source split")
    require(records[6]["provenance"]["mode"]=="cited","prior work")
    require(records[10]["assertion"]["quantities"][0]["value"].startswith("−"),"signed string")
    require(records[17]["provenance"]["bindings"]["quantities.0.unit"]["evidence"]==[1],"header unit")
    count = independent_replay(sample,data)
    # Change only the generated result, then ensure the replay rejects it and restores it.
    result = read(root/"out"/"result.json")
    result["reading"]["unit"]="V"
    dump(root/"out"/"result.json",result)
    require(build(sample,EX/"draft.json",root/"out",True)==2,"tampering")
    require(build(sample,EX/"draft.json",root/"out")==0,"restore")
    require(build(sample,EX/"draft.json",root/"out",True)==0,"check restored")
    rejects = [
        (1,dict(subject="drift",object="coating L")),
        (1,dict(predicate="increases")),
        (1,dict(conditions={"temperature":"60 °C"})),
        (1,dict(evidence=[["S2.6","coating L reduced drift by 2.5 mV"]])),
        (4,dict(statement="On day 7 L and bare glass were equivalent in offset.")),
        (5,dict(predicate="causes")),
        (6,dict(mode="direct",confidence="high")),
        (7,dict(mode="direct")),
        (9,dict(statement=d["claims"][8]["statement"].replace("above","below"))),
        (11,dict(statement=d["claims"][10]["statement"].replace("−",""))),
        (11,dict(statement=d["claims"][10]["statement"].replace("mV","V"))),
        (11,dict(quantities=[dict(kind="reading",value="1.20",unit="mV")])),
        (11,dict(quantities=[dict(kind="reading",value="−1.20",unitless=True)])),
        (11,dict(evidence=[])),
        (11,dict(evidence=[[*d["claims"][10]["evidence"][0],"opposes"]])),
        (13,dict(predicate="increases")),
        (18,dict(evidence=[["S3.7","−3.0"],["S3.4","Recovery (ms)","header"]])),
        (18,dict(subject="B",evidence=[*d["claims"][17]["evidence"][:2],
                                     ["S3.9","B","context"],*d["claims"][17]["evidence"][3:]]))]
    for i, (n,changes) in enumerate(rejects):
        bad = dict(d["claims"][n-1],**changes)
        require(inspect_claim(bad,idx)[0],f"bad variation {i}")
    altered = deepcopy(d)
    altered["answers"][1]["answer"]="It rose by 90 mV."
    errors = assemble(idx,altered)
    require(any(u["kind"]=="answer_error" for u in errors["uncertainty"]),"answer number")
    answer_checks = [
        (0,{"claims":["c01"],"answer":"仅 v1 报告降低 2.5 mV。"}),
        (1,{"answer":"50 K 下增加 0.8 mV。"}),
        (4,{"answer":"本文实测降噪 7%。"}),
        (6,{"answer":"干态 A 的偏移是 −3.0 V。"})]
    for i,fields in answer_checks:
        candidate = deepcopy(d)
        candidate["answers"][i].update(fields)
        checked = assemble(idx,candidate)
        require(any(u["kind"]=="answer_error" for u in checked["uncertainty"]),f"unbound answer {i}")
    for field, value in (("reading",{"unit":"V","value":"−3.0"}),("sources",[]),("reading",{"value":"","unit":""})):
        invalid = dict(d,fields=dict(d["fields"],**{field:value}))
        projected, errors = project(data,invalid,idx["contract"])
        require(errors and projected.get(field)!=value,"unsafe projection "+field)
    omitted = assemble(idx,dict(d,answers=[]))
    require(sum(u["kind"]=="missing_answer" for u in omitted["uncertainty"])==len(d["answers"]),"missing answers")
    duplicate = dict(d,claims=d["claims"]+[dict(d["claims"][3],id="c21")])
    dup_result = assemble(idx,duplicate)
    require(len(dup_result["nanopublications"])==len(records) and
            dup_result["change_records"][1]["duplicates"][0]["kept"]=="c04","duplicate audit")
    bad_meta = assemble(idx,dict(d,metadata={"S1":{"version":["S2.4","v2"]}}))
    require(any(u["kind"]=="metadata_error" for u in bad_meta["uncertainty"]),"metadata isolation")
    return dict(records=len(records),questions=len(data["answers"]),independent_spans=count,blocked_mutations=len(rejects),
                status=data["status"],conflicts=len(data["conflicts"]),different_scopes=len(data["different_scopes"]))


def contracts(root):
    quick = EX/"quick"
    d = read(EX/"one.json")
    idx = index(quick)
    record = assemble(idx,d)
    require(record["status"]=="success","quick")
    require(build(quick,EX/"one.json",root/"small")==0,"quick command")
    obj = {"type":"object","required":["value","unit"],"properties":{"value":{"type":"string"},"unit":{"type":"string"}}}
    props={"case_id":{"type":"string"},"reading":obj,"status":{"enum":["done"]}}
    strict={"type":"object","properties":props,"required":list(props),"additionalProperties":False}
    mapped = dict(d,status_map={"success":"done"})
    for spec in (strict,{"schema":strict},{"result.json":strict}):
        actual, errors = project(record,mapped,spec)
        require(not errors and set(actual)==set(props),"strict shape")
    for spec in (["claims","reading"],{"fields":[{"name":"reading","type":"object"}]},
                 {"required_fields":["reading"]},{"reading":"object"}):
        require(not project(record,d,spec)[1],"field lists")
    for spec in (["unmapped"],{"fields":{"reading":"array"}},{"required_fields":[{"name":"absent"}]}):
        require(project(record,d,spec)[1],"missing or malformed fields")
    require(project(record,dict(mapped,fields={"reading":{"unit":"mV"}}),strict)[1],"nested missing")
    bad = dict(d,fields={"reading":{"$use":"/by_id/absent"}})
    require(project(record,bad,idx["contract"])[1],"broken reference")
    inp = root/"synthetic"
    inp.mkdir()
    dump(inp/"case.json",{"case_id":"variants","materials":[{"title":"D","year":2024,"version":"r",
         "doi":"bad format","metadata":{"version":"s"},"data/rows":[{"t~x":"0.50"}]}]})
    (inp/"task.md").write_text("Synthetic inputs",encoding="utf-8")
    ix = index(inp)
    require(any(u["locator"]["pointer"]=="/materials/0/data~1rows/0/t~0x" for u in ix["units"].values()),"pointer escape")
    kinds = {u["kind"] for u in assemble(ix,{})["uncertainty"]}
    require({"identifier_format","metadata_conflict"} <= kinds,"metadata conflicts")
    sentence = "In coating A, treatment Y increased yield by 5%."
    mixed = "In coating A, treatment Y increased yield by 2% and increased noise by 5%."
    dump(inp/"ambiguous.json",{"title":sentence,"body":mixed})
    article = index(inp,["ambiguous.json"])
    for uid,text in (("S1.1",sentence),("S1.2",mixed)):
        claim = dict(id="x",subject="treatment Y",predicate="increases",object="yield",statement=sentence,
                     conditions={"sample":"coating A"},quantities=[dict(kind="gain",value="5",unit="%")],
                     evidence=[[uid,text]],mode="direct",confidence="high",basis="Synthetic rejection probe")
        require(inspect_claim(claim,article)[0],"title-only or mixed outcomes")
    (inp/"bad.json").write_text('{"n": 1, "n": 2}',encoding="utf-8")
    require(assemble(index(inp,["bad.json"]),{})["status"]=="failed","duplicate key")
    require(assemble(index(inp,["missing.pdf"]),{})["status"]=="undetermined","missing")
    require(assemble(ix,{"stop":{"status":"refused","reason":"No authorised copy."}})["status"]=="refused","refusal")
    (inp/"partial.txt").write_text("one\n\nsecond",encoding="utf-8")
    stale = index(inp,["partial.txt"])
    dump(root/"stale.json",{"case_id":"variants","snapshot":stale["snapshot"],"pick":stale["pick"]})
    (inp/"partial.txt").write_text("two\n\nsecond",encoding="utf-8")
    try:
        build(inp,root/"stale.json",root/"stale-out")
    except ValueError as exc:
        require("source/index changed" in str(exc),"unexpected exception")
    else:
        raise AssertionError("old snapshot accepted")
    return "passed"


def main(folder):
    if folder.resolve().is_relative_to(BASE):
        raise ValueError("Give a check directory outside the Skill tree")
    folder.mkdir(parents=True,exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=folder,prefix="nano-"))
    with (root/"checks.txt").open("w",encoding="utf-8") as log,contextlib.redirect_stdout(log):
        summary = dict(locator=locator_comparison(),exercise=exercise(root),contracts_and_failures=contracts(root))
    dump(root/"summary.json",summary)
    print(json.dumps(summary,ensure_ascii=False))
    print("Test directory:",root.name)


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("Usage: python -B tests/selftest.py ../nano-check")
    main(Path(sys.argv[1]))
