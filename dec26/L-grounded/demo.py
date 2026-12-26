"""Local synthetic regression and ablation. Does not accept arbitrary cases or infer scientific truth."""
from pathlib import Path
import json
from copy import deepcopy
import re
import subprocess
import sys

from example import create,write_json
from library import load
from search import search

def check(test,reason):
    if not test:
        raise ValueError(reason)

def grams(text):
    x=re.sub(r"\W","",text).lower()
    return set(zip(x,x[1:]))

def demo(base):
    base=Path(base).resolve()
    if base.exists():
        raise ValueError("give a new directory for the synthetic demonstration")
    src=create(base)
    plan=load(base/"plan.json")
    work=base/"work"
    out=base/"out"
    def cli(*args):
        cmd=[sys.executable,"-B",str(Path(__file__).with_name("ground.py")),*map(str,args)]
        p=subprocess.run(cmd,capture_output=True,encoding="utf-8",timeout=60)
        check(p.returncode==0,p.stderr)
        return p.stdout
    cli("build",src,work,out,"--plan",base/"plan.json")
    inv=load(out/"kb/inventory.json")
    chunks=[json.loads(line) for line in (work/"text.jsonl").read_text("utf-8").splitlines()]
    files={r["path"]:r for r in inv["files"]}
    index={r["ref"]:r for r in chunks}
    def anchor(r):
        return files[r["path"]]["sha256"],r["loc"]
    # Gold units are distinct physical observations or qualifications. Copies count once.
    target={("team-a/observation.md","L2"),("team-b/recheck.csv","row3 L3-3"),("team-c/limit.txt","L1")}
    gold={(files[f]["sha256"],loc) for f,loc in target}
    reports=[]
    hits={}
    for q in plan["queries"]:
        baseline=sorted(chunks,key=lambda c:(-len(grams(c["text"])&grams(q["text"])),c["path"],c["ref"]))
        unique={}
        for c in baseline:
            unique.setdefault(anchor(c),c)
        rows=search(inv,chunks,q)["hits"]
        hits[q["id"]]=rows
        bare=search(inv,chunks,{"id":q["id"],"text":q["text"]})["hits"]
        needs=search(inv,chunks,{k:v for k,v in q.items() if k!="where"})["hits"]
        for label,pool in [("bigram",baseline),("bigram_unique",list(unique.values())),
                           ("rank_only",bare),("need",needs),("need+where",rows)]:
            top=[index[r["ref"]] for r in pool[:3]]
            relevant=gold if q["id"]=="hold" else set()
            correct=len({anchor(r) for r in top}&relevant)
            reports.append(dict(question=q["id"],method=label,relevant=len(relevant),found=correct,
                                other_slots=len(top)-correct,shown=[r["path"]+" "+r["loc"] for r in top]))
    # Remove one field in memory and hold text, ranking and questions fixed.
    incomplete=deepcopy(inv)
    target_path="team-b/recheck.csv"
    next(r for r in incomplete["files"] if r["path"]==target_path)["meta"].pop("group")
    probe=plan["queries"][0]
    strict=search(incomplete,chunks,probe)
    relaxed=search(incomplete,chunks,dict(probe,where={"status":"active","role":"measurement"}))
    boundary={"removed_field":"group","path":target_path,"strict":strict["totals"],
              "filtered":[r["ref"] for r in strict["near"] if r["path"]==target_path and "outside" in r],
              "rediscovered":[r["ref"] for r in relaxed["hits"] if r["path"]==target_path]}
    write_json(base/"metadata-gap.json",boundary)
    check(boundary["filtered"] and boundary["rediscovered"],"review missing metadata boundary")
    print("Metadata gap:",boundary)
    write_json(base/"comparison.json",reports)
    for r in reports:
        print(r["question"],r["method"],"found",r["found"],"other slots",r["other_slots"])
    check({anchor(r) for r in hits["hold"][:3]}==gold and not hits["long"],"retrieval regression")
    refs={r["path"]:r["ref"] for r in hits["hold"]}
    a=refs["team-a/observation.md"]
    b=refs["team-b/recheck.csv"]
    note=refs["team-c/limit.txt"]
    opened=[json.loads(line) for line in cli("open",work,a,b,note).splitlines()]
    header=opened[1]["rows"][0][0]
    check("读数" in index[header]["text"],"check table header")
    alt=dict(id="alternate",text="时长及单位",need=[["60h","60 小时","六十小时","2.5 d","两天半"]])
    write_json(base/"alternate.json",alt)
    cli("find",work,base/"alternate.json")
    report=json.loads((out/"kb/searches.jsonl").read_text("utf-8").splitlines()[-1])
    check(not report["totals"]["hits"],"additional duration found; review manually")
    values=[re.search(r"\d+%",index[r]["text"])[0] for r in (a,b)]
    check(values[0]!=values[1],"fixture no longer contains disagreement")
    # This interpretation is specific to the complete, authored fixture.
    gap="未提供批间差异与复验判定规则，不能合并为一个值。"
    absent="检索范围内没有 60 h 的直接测量，需相同条件的长时记录。"
    result=dict(answers=[
        dict(question="hold",finding=f"膜片 K-17，25 °C、pH 7.0、避光 6 h，A 记录 {values[0]}，B 复验 {values[1]}。"+gap,
             refs=[a,b,header],qualification=index[note]["text"]+" 不能推成已证实不超过该阈值。",qualification_ref=note),
        dict(question="long",finding=absent,search=["long","alternate"])],
        status="review",sources=[{"$cite":r} for r in (a,b,header,note)],uncertainty=[gap,absent],
        changes=["原件未改动。目录、分组、版本差异和索引见 kb/。"])
    packet=dict(result=result,checks=[
        dict(at="/answers/0/finding",state="conflict",q="hold",use=[a],against=[b,header],gap=gap),
        dict(at="/answers/0/qualification",state="qualified",q="hold",use=[note],gap="缺阈值检验数据，需核查置信区间。"),
        dict(at="/answers/1/finding",state="missing",q=["long","alternate"],gap=absent)])
    write_json(base/"draft.json",packet)
    print(cli("finish",work,base/"draft.json").strip())
    print(cli("verify",work).strip())
    print("portable",cli("replay",src,out).strip())
    data=load(out/"result.json")
    print("合成示例 |",*(a["finding"] for a in data["answers"]))
    print("See out/result.json, out/kb/proof.json and comparison.json inside the demo directory.")

if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    demo(sys.argv[1])
