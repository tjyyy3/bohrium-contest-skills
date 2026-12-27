"""Write only a new, synthetic laboratory handoff. Python 3.10+."""
import argparse
import csv
import hashlib
import shutil
import subprocess
import json
import sys
from pathlib import Path


def sample(base):
    src = base / "box"
    src.mkdir(parents=True, exist_ok=False)
    (src / "incoming" / "empty").mkdir(parents=True)
    files = {
        "team A/plan.md": "# Carbon log\nFamily: C8\nRelease: 1\nWindow: 12 min\n",
        "team B/plan.md": "# Carbon log\nFamily: C8\nRelease: 2\nWindow: 18 min\n",
        "copy/异名 (旧).txt": "# Carbon log\nFamily: C8\nRelease: 1\nWindow: 12 min\n",
        "raw/run_01.csv": "time_s,signal\n0,1.1\n1,1.8\n",
        "raw/run_02.csv": "time_s,signal\n0,0.1\n1,0.2\n",
        "notes/记录.md": "# 复测\n基准样为岩芯乙。详见 [新稿](../team%20B/plan.md) 和 [空缺](missing.txt)。\n",
        "notes/trail.txt": "Management changes only. No change of publisher version is asserted.\n",
        "notes/check.txt": "Control stored in cabinet H.\n",
        "raw/零字节.dat": "",
    }
    for name, content in files.items():
        p = src / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="")
    with (src / "register.csv").open("w", encoding="utf-8", newline="") as f:
        row = csv.writer(f).writerow
        row(["relative_path", "doc_id", "short_name", "acl", "title", "keep_until", "collection"])
        row(["team A/plan.md", "C1", "carbon-old", "group", "Carbon log", "2031", "Lab"])
        row(["copy/异名 (旧).txt", "C1-copy", "copy-old", "group", "Carbon log", "2031", "Lab"])
        row(["team B/plan.md", "C2", "carbon-new", "group", "Carbon log", "2031", "Lab"])
        row(["notes/记录.md", "M3", "现场", "internal", "复测", "", "Lab"])
    (src / "changes.json").write_text(json.dumps([
        {"from": "C1", "to": "C2", "reason": "approved longer window", "scope": "administrative"},
    ], indent=2), encoding="utf-8", newline="\r\n")
    case = {
        "case_id": "local-demo",
        "library_dir": "box",
        "aliases": {"旧稿": "C1", "新稿": "C2", "无着落": "gone.pdf"},
        "questions": [{"id": "q1", "question": "行政记录中的后继文件采用多长的时间窗口？", "query": "18 min"},
                      {"id": "q2", "question": "基准样是什么？", "query": "基准样"}],
        "output_contract": ["catalog", "versions", "answers", "recovery"],
    }
    (base / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
    (base / "task.md").write_text("Local exercise. Index all files. Restore 新稿. Answer q1 and q2 with lines.\n", encoding="utf-8")
    return base


def load(p):
    return json.loads(p.read_text("utf8"))


def require(condition, label):
    if not condition:
        raise ValueError(label)


def main():
    parser = argparse.ArgumentParser(description="Run the synthetic field exercise in a NEW directory.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--damage", action="store_true", help="break one file in an extra disposable snapshot copy")
    args = parser.parse_args()
    demo = args.directory.absolute()
    demo.mkdir(parents=True,exist_ok=False)
    home = Path(__file__).resolve().parent
    vault = demo/"vault"
    base = sample(demo/"input")
    source = base/"box"

    def run(*cmd, expected=0):
        proc = subprocess.run([sys.executable,"-B","-X","utf8",home/"vault.py",*cmd],
                              capture_output=True,encoding="utf-8",timeout=90)
        if proc.returncode!=expected:
            raise RuntimeError(proc.stderr or proc.stdout)
        return json.loads(proc.stdout)

    def checksum(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    originals = {p.relative_to(source):checksum(p) for p in source.rglob("*") if p.is_file()}
    build = run("build",source,vault,"--case",base/"case.json","--rules",home/"rules.json")
    audit = run("check",vault,"--source",source,"--seal-sha256",build["seal_sha256"])
    comparison = demo/"full.json"
    policy = load(home/"rules.json")
    policy["dedupe"]=False
    comparison.write_text(json.dumps(policy),encoding="utf-8")
    full=run("build",source,demo/"full","--case",base/"case.json","--rules",comparison)
    require(full["verification"]=="ok" and full["counts"]["physical_copies"]==len(originals),"copy-all control")
    require(audit["status"]=="ok","byte verification")
    table = load(vault/"manifest.json")
    graph = load(vault/"relations.json")
    require(len(table["files"])==len(originals),"input coverage")
    require(build["counts"]["physical_copies"]==len(originals)-1,"one shared file")
    require(full["counts"]["stored_bytes"]-build["counts"]["stored_bytes"]==(source/"team A/plan.md").stat().st_size,
            "byte savings correspond to the duplicate")
    require(len(graph["identical"])==1 and len(graph["same_name"])==1,"identity groups")
    edge = graph["versions"][0]
    require(edge["status"]=="declared" and not edge["same_bytes"],"version evidence")
    requests = load(vault/"workorder.json")["requests"]
    answers = {}
    for q in requests:
        # Only the synthetic exercise has these short, self-contained quoted lines.
        hit = q["retrieval"]["hits"][0]
        match = hit["locations"][0]
        answers[q["id"]]={"response":match["excerpt"],"sources":[match["at"]]}
    require(answers["q1"]["sources"][0].startswith(edge["new_paths"][0]+"#"),"successor evidence")
    answers["q1"]["sources"].append("relations.json#/versions/0")
    query = run("find",vault,"--where","aliases=新稿","--save","by-alias")
    require(query["total"]==1,"alias lookup")
    target = vault/"recovered"/"one"
    run("restore",vault,target,"新稿")
    requested = edge["new_paths"][0]
    require(checksum(target/"files"/requested)==originals[Path(requested)],"restored target")
    receipt="recovered/one/recovery.json"
    reply={
        "status":"partial",
        "receipts":[receipt],
        "searches":["searches/by-alias.json"],
        "addressed":answers,
        "fields":{
            "catalog":{"$artifact":"manifest.json","pointer":"/files"},
            "versions":{"$artifact":"relations.json","pointer":"/versions"},
            "answers":{"$answers":True},
            "recovery":{"$artifact":receipt},
        },
    }
    path = demo/"reply.json"
    path.write_text(json.dumps(reply,ensure_ascii=False,indent=2),encoding="utf-8")
    finish = run("finish",vault,path)
    require(not any(finish[k] for k in ("missing","open","invalid_sources","shape")),"reply coverage")
    result = load(vault/"result.json")
    require(result["status"]=="partial","retain unresolved input findings")
    codes = {e["code"] for e in result["uncertainty"]}
    require({"empty_file","alias_missing","link_unresolved"}<=codes,"disclose missing materials")
    recovered = demo/"roundtrip"
    run("restore",vault,recovered,"--prefer","archive")
    restored = {p.relative_to(recovered/"files"):checksum(p) for p in (recovered/"files").rglob("*") if p.is_file()}
    require(restored==originals,"archive round trip")
    summary = dict(case_id=build["case_id"],counts=build["counts"],checked=audit["checked"],answers=answers,
                   full_copy_bytes=full["counts"]["stored_bytes"],full_copies=full["counts"]["physical_copies"],
                   unresolved=sorted(codes),restored=len(restored),status=result["status"])
    if args.damage:
        trial=demo/"damage-copy"
        shutil.copytree(vault,trial)
        entry=next(d for d in table["files"] if d["path"]==requested)
        (trial/entry["stored"]).write_bytes(b"Synthetic damage in a demonstration copy only")
        detected=run("check",trial,expected=2)
        require(len(detected["failures"])==1 and detected["failures"][0]["path"]==entry["stored"],"damage isolation")
        (demo/"detected.json").write_text(json.dumps(detected,ensure_ascii=False,indent=2),encoding="utf8")
        repaired=demo/"fallback"
        run("restore",trial,repaired,"新稿")
        event=load(repaired/"recovery.json")["events"][0]
        require(event["via"]=="archive" and checksum(repaired/"files"/requested)==entry["sha256"],"archive fallback")
        summary["damaged_copy"]=entry["stored"]
        summary["fallback"]=event["via"]
    require(originals=={p.relative_to(source):checksum(p) for p in source.rglob("*") if p.is_file()},"source changed")
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
