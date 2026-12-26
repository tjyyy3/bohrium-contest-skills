"""Reproducible synthetic exercise. Use a fresh destination."""
import sys
sys.dont_write_bytecode=True
from contextlib import redirect_stdout
from pathlib import Path
import io
import itertools
import json
import re
import example
import shelf
from store import read, rows, save
from reader import digest


def guess(name):
    n=name.lower()
    rules=[(r"\.(?:tsv|csv|xlsx)$","dataset"),(r"readme|note|memo","note"),
           (r"supp|appendix|附件|附录","supplement"),(r"thesis|学位","thesis"),
           (r"arxiv|预印本|preprint","preprint"),(r"revise|draft|修订","revision"),
           (r"meeting|proceeding|会议","conference"),(r"paper|article|final|论文|定稿|\.pdf$","article")]
    return next((c for pattern,c in rules if re.search(pattern,n)),"unknown")


def compare(records,items):
    gold={name:label for name,label,_ in items}
    pairs=list(itertools.combinations(gold,2))
    material={name:s for name,_,s in items}
    truth={p for p in pairs if material[p[0]]==material[p[1]]}
    results={}
    for engine in ("filename","shelf"):
        if engine=="filename":
            pred={name:guess(Path(name).name) for name in gold}
            ids={name:Path(name).name.casefold() for name in gold}
        else:
            pred={r["path"]:r["role"] for r in records}
            ids={r["path"]:r["sha256"] for r in records}
        duplicates={p for p in pairs if ids[p[0]] and ids[p[0]]==ids[p[1]]}
        results[engine]={"correct":sum(gold[k]==pred[k] for k in gold),
                         "abstain":sum(v=="unknown" for v in pred.values()),
                         "wrong_non_abstention":sum(pred[k]!="unknown" and pred[k]!=gold[k] for k in gold),
                         "true_duplicate_pairs":len(duplicates & truth),
                         "false_duplicate_pairs":len(duplicates-truth)}
    return results


def call(*args):
    result=io.StringIO()
    with redirect_stdout(result):
        status=shelf.run(list(map(str,args)))
    if status:
        raise RuntimeError(result.getvalue()[:400])
    return json.loads(result.getvalue())


def main(folder):
    folder.mkdir(parents=True,exist_ok=False)
    src,work,trial,out,restore=[folder/x for x in ("input","work","trial","reviewed","restored")]
    example.build(src)
    original={p.relative_to(src).as_posix():digest(p) for p in src.rglob("*") if p.is_file()}
    first=call("build",src,trial,"--work",work)
    checked=call("verify",src,trial)
    records=rows(trial/"catalog.jsonl")
    by={r["path"]:r for r in records}
    score=compare(records,example.ITEMS)
    assert checked["integrity"]=="pass" and checked["verified_targets"]==10
    assert score["shelf"]["correct"]==len(original) and score["shelf"]["false_duplicate_pairs"]==0
    assert not by["ambiguous.txt"]["metadata"]["doi"] and by["ambiguous.txt"]["role"]=="unknown"
    assert len(by["inbox/结果.md"]["tags"])==2
    assert by["press/appendix.md"]["links"][0]["kind"]=="supplement_to"
    assert by["press/final.txt"]["target"]!=by["new/final.txt"]["target"]
    assert by["backup/paper.txt"]["target"]==by["press/final.txt"]["target"]
    assert call("find",trial,"green-7","--field","alias")["total"]==0
    note=call("find",trial,"green-7","--work",work)["hits"][0]
    witness=note["evidence"][0]
    # Only add the alias to the path named in the administrative note.
    patch=[{"path":"press/final.txt","sha256":original["press/final.txt"],"source":note["path"],
            "source_sha256":note["sha256"],"at":witness["at"],"quote":witness["quote"],
            "reason":"Explicit alias mapping in the curation note","set":{"aliases":["green-7"]}}]
    save(work/"edits.json",patch)
    args=["build",src,out,"--work",work,"--edits",work/"edits.json"]
    reviewed=call(*args)
    hit=call("find",out,"green-7","--field","alias","--save","alias-check.json")
    assert hit["total"]==1 and hit["hits"][0]["path"]=="press/final.txt"
    repeated=call(*args)
    assert repeated["summary"]["new_extractions"]==0 and repeated["summary"]["actions"]["reused"]==10
    assert call("verify",src,out)["integrity"]=="pass"
    call("recover",src,out,"--restore-to",restore)
    assert {p.relative_to(restore).as_posix():digest(p) for p in restore.rglob("*") if p.is_file()}==original
    assert call("undo",trial)["actions"]=={"eligible":10}
    withdrawn=call("undo",trial,"--apply")
    assert withdrawn["actions"]=={"withdrawn":10}
    assert all(digest(src/name)==sha for name,sha in original.items())
    summary={"synthetic_files":len(original),"comparison":score,"first":first["summary"]["actions"],
             "review":reviewed["summary"]["review"],"alias_hits_before_after":[0,hit["total"]],
             "rerun":repeated["summary"]["actions"],"reextracted":repeated["summary"]["new_extractions"],
             "restored_and_verified":len(original),"trial_rollback":withdrawn["actions"]}
    save(folder/"demo.json",summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":
    if len(sys.argv)!=2 or not __debug__:
        sys.exit("Use python -B demo.py NEW_DIRECTORY without optimization")
    main(Path(sys.argv[1]))
