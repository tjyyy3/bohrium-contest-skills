#!/usr/bin/env python3
"""verify_release.py NEW: 独立回归检查 scan/shelf/catalog/demo（仅标准库，只写全新目录 NEW）。"""
import copy
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PASSED = []


def run(script, *args):
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / script), *map(str, args)],
                          capture_output=True, encoding="utf-8", timeout=30)


def need(cond, msg):
    if not cond:
        raise SystemExit(f"FAIL: {msg}")


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def xwrite(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    with open(p, "x", encoding="utf-8", newline="\n") as f:
        f.write(text)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def flip(h):
    return h[:-1] + ("1" if h[-1] == "0" else "0")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python verify_release.py NEW")
    new = Path(sys.argv[1]).absolute()
    new.mkdir(exist_ok=False)

    good = new / "good"
    p = run("demo.py", good)
    need(p.returncode == 0, f"demo.py: {p.stdout}{p.stderr}")
    src, work, out = good / "source", good / "work", good / "out"
    p = run("shelf.py", "verify", src, work, out)
    need(p.returncode == 0 and json.loads(p.stdout)["ok"] is True, f"good verify: {p.stdout}{p.stderr}")
    PASSED.append("demo 样本 verify 一次通过")

    base_data = {"scan": load(work / "scan.json"), "plan": load(work / "plan.json"),
                 "choices": load(work / "choices.json"), "ops": load(out / "operations.json")}

    def docs(d):
        return d["plan"]["documents"]

    def copies(d):
        return [r for r in docs(d) if r["access"] == "copy"]

    need(len(copies(base_data)) >= 2, "demo plan needs at least two copy rows")

    def case(name, label, edit, log=False):
        d = copy.deepcopy(base_data)
        want = edit(d)
        base = new / "cases" / name
        base.mkdir(parents=True)
        for k in ("scan", "plan", "choices"):
            xwrite(base / "work" / f"{k}.json", d[k])
        o = out
        if log:
            o = base / "out"
            xwrite(o / "operations.json", d["ops"])
        p = run("shelf.py", "verify", src, base / "work", o)
        need(p.returncode == 1 and want in p.stdout + p.stderr, f"{name}: want {want!r}, got {p.stdout}{p.stderr}")
        PASSED.append(label)

    def missing_row(d):
        docs(d).pop()
        return "plan or choice IDs differ from inventory"

    def dup_id(d):
        docs(d).append(copy.deepcopy(docs(d)[0]))
        return f"plan: missing or duplicate id {docs(d)[0]['id']!r}"

    def forged(d):
        rules = {c["id"]: c.get("access") for c in d["choices"]["documents"]}
        r = next(r for r in docs(d) if r["access"] != "copy" and r["status"] == "ok" and rules.get(r["id"]) != "copy")
        r.update(access="copy", dest=f"forged/{r['id']}.txt")
        return f"{r['id']}: no explicit copy permission or unreadable"

    def escape(d):
        r = copies(d)[0]
        r["dest"] = "../" + r["dest"]
        return f"{r['id']}: invalid destination or digest"

    def case_clash(d):
        a, b = copies(d)[:2]
        need(a["dest"].upper() != a["dest"], "dest has no cased letters")
        b["dest"] = a["dest"].upper()
        return f"{b['id']}: colliding destination"

    def drift(d):
        r = copies(d)[0]
        r["sha256"] = flip(r["sha256"])
        return f"{r['id']}: plan disagrees with inventory"

    def summary_drift(d):
        s = d["ops"]["summary"]
        s[next(iter(s))] += 1
        return "summary disagrees with operation rows"

    def wrong_row(d):
        a, b = d["ops"]["operations"][:2]
        a["id"], b["id"] = b["id"], a["id"]
        return json.dumps({"id": a["id"], "reason": "operation source disagrees with inventory"}, ensure_ascii=False)

    def lost_row(d):
        d["ops"]["operations"].pop()
        return "operation coverage differs from scan"

    case("plan_missing_row", "计划缺行", missing_row)
    case("plan_duplicate_id", "计划重复ID", dup_id)
    case("forged_copy", "冒充授权", forged)
    case("escape_dest", "越界目标", escape)
    case("dest_case_clash", "目标大小写冲突", case_clash)
    case("digest_drift", "计划摘要漂移", drift)
    case("summary_drift", "日志汇总漂移", summary_drift, log=True)
    case("log_wrong_row", "日志错行", wrong_row, log=True)
    case("log_lost_row", "日志缺行", lost_row, log=True)

    acc = next(o for o in base_data["ops"]["operations"] if o["result"] == "created")

    def restore(name, digest, pre=None):
        base = new / "cases" / name
        base.mkdir(parents=True)
        req, dest = base / "request.json", base / "new" / acc["source"]
        xwrite(req, {"requests": [{"id": acc["id"], "sha256": digest, "authorized": True}]})
        if pre is not None:
            xwrite(dest, pre)
        p = run("shelf.py", "restore", out, req, base / "new")
        return p, base / "new", dest, load(base / "new" / "restore-operations.json")["operations"][0]

    p, rnew, dest, rep = restore("restore_bad_digest", flip(acc["sha256_after"]))
    need(p.returncode == 1 and not dest.exists() and list(rnew.rglob("*")) == [rnew / "restore-operations.json"]
         and rep["result"] == "failed" and rep["reason"] == "no accepted copy with this id and full sha256",
         f"restore bad digest: {p.stdout}{p.stderr}{rep}")
    PASSED.append("恢复错摘要不产生目标")
    p, rnew, dest, rep = restore("restore_existing", acc["sha256_after"], "不同内容\n")
    need(p.returncode == 1 and dest.read_text(encoding="utf-8") == "不同内容\n"
         and rep["reason"].startswith("destination exists with different content"), f"restore existing: {rep}")
    PASSED.append("已存在不同内容不被覆盖")

    edge = new / "edge"
    esrc, ework, eout = edge / "source", edge / "work", edge / "out"
    long = "离线资料库超长标题命名截断测试" * 6
    samples = {  # rel: (text, title, quote, topic, kind)
        "long/a.txt": ("标题：" + long + "\n版本：甲稿\n", long, "标题：" + long, "Lab", "Report"),
        "long/b.txt": ("标题：" + long + "\n版本：乙稿\n", long, "标题：" + long, "Lab", "Report"),
        "case/x.txt": ("Title: Alpha Notes\n", "Alpha Notes", "Title: Alpha Notes", "Lab", "Report"),
        "case/y.txt": ("Title: ALPHA NOTES\n", "ALPHA NOTES", "Title: ALPHA NOTES", "lab", "report"),
        "miss/m.txt": ("标题：缺失证据样本\n", "缺失证据样本", "标题：并不存在的引句", "Lab", "Report"),
        "amb/n.txt": ("重复标题\n重复标题\n", "重复标题", "重复标题", "Lab", "Report"),
    }
    for rel, s in samples.items():
        xwrite(esrc / rel, s[0])
    p = run("shelf.py", "scan", esrc, ework)
    need(p.returncode == 0, f"edge scan: {p.stderr}")
    ids = {f["path"]: f["id"] for f in load(ework / "scan.json")["files"]}
    need(set(ids) == set(samples), f"edge scan paths: {sorted(ids)}")
    xwrite(ework / "choices.json", {"documents": [
        {"id": ids[rel], "access": "copy", "title": t, "topic": tp, "kind": k,
         "evidence": [{"field": "title", "source_id": ids[rel], "quote": q}]}
        for rel, (_, t, q, tp, k) in samples.items()]})
    for args in (("catalog.py", ework), ("shelf.py", "apply", esrc, ework, eout),
                 ("shelf.py", "verify", esrc, ework, eout)):
        p = run(*args)
        need(p.returncode == 0, f"edge {args[:2]}: {p.stdout}{p.stderr}")
    vr = json.loads(p.stdout)
    need(vr["ok"] is True and vr["checked"] == len(samples) and not vr["problems"], f"edge verify: {vr}")

    plan = {r["path"]: r for r in load(ework / "plan.json")["documents"]}
    basis = {rel: plan[rel]["archive"]["name_basis"] for rel in samples}
    codes = {rel: {i["code"] for i in plan[rel]["issues"]} for rel in samples}
    need(basis["long/a.txt"] == basis["long/b.txt"] == "verified_title"
         and plan["long/a.txt"]["dest"] != plan["long/b.txt"]["dest"], "长标题重名未区分")
    PASSED.append("有效长标题重名")
    ax, ay = plan["case/x.txt"]["archive"], plan["case/y.txt"]["archive"]
    need(basis["case/x.txt"] == basis["case/y.txt"] == "verified_title"
         and (ax["topic_dir"], ax["kind_dir"]) == (ay["topic_dir"], ay["kind_dir"])
         and plan["case/x.txt"]["dest"].casefold() != plan["case/y.txt"]["dest"].casefold(), "大小写冲突处理错误")
    PASSED.append("标题与目录大小写冲突")
    need("evidence_not_found" in codes["miss/m.txt"] and basis["miss/m.txt"] == "original_filename_id", "缺失证据")
    PASSED.append("缺失证据")
    need("evidence_ambiguous" in codes["amb/n.txt"] and basis["amb/n.txt"] == "original_filename_id", "歧义证据")
    PASSED.append("歧义证据")

    dests = [plan[rel]["dest"] for rel in samples]
    need(None not in dests and len({d.casefold() for d in dests}) == len(dests), f"edge dests: {dests}")
    lib = eout / "library"
    landed = {q.relative_to(lib).as_posix() for q in lib.rglob("*") if q.is_file()}
    need(landed == set(dests), f"landed files {sorted(landed)} != plan {sorted(dests)}")
    ops = load(eout / "operations.json")
    rows = {o["id"]: o for o in ops["operations"]}
    need(ops["summary"] == {"created": len(samples)} and set(rows) == set(ids.values()), f"edge log: {ops['summary']}")
    for rel in samples:
        data, r, o = (esrc / rel).read_bytes(), plan[rel], rows[ids[rel]]
        need((lib / r["dest"]).read_bytes() == data and sha(data) == r["sha256"] == o["sha256_after"]
             and o["result"] == "created" and o["dest"] == "library/" + r["dest"] and o["source"] == rel,
             f"edge file/log mismatch: {rel}")
    PASSED.append("自制样本落地文件内容与日志")

    p = run("compare.py", good)
    need(p.returncode == 0, f"comparison: {p.stderr}")
    result = json.loads(p.stdout)
    need(result["pairs_tested"] == 21 and len(result["byte_equal"]) == 1
         and len(result["same_title"]["false_merges"]) == 3
         and result["same_sha256"] == {"correct_pairs": 1, "false_merges": [], "missed": []},
         "duplicate comparison differs from the fictional corpus")
    PASSED.append("同批 21 对逐字节比对，核查两种合并规则")

    tables = good / "tables"
    p = run("handover.py", src, work, out, tables)
    need(p.returncode == 0, f"handover: {p.stdout}{p.stderr}")
    counts = json.loads(p.stdout)

    def read_table(name):
        with (tables / name).open(encoding="utf-8", newline="") as f:
            records = list(csv.DictReader(f, dialect="excel-tab"))
        need(len(records) == counts[name] and all(None not in t for t in records), name)
        return records

    inv = read_table("inventory.tsv")
    ev = read_table("evidence.tsv")
    group = read_table("relations.tsv")
    queries = read_table("queries.tsv")
    need(len(inv) == 9 and sum(x["result"] == "created" for x in inv) == 5, "inventory rows")
    need(len(ev) == sum(len(row["evidence"]) for row in docs(base_data) if row["access"] != "deny"), "evidence rows")
    need(any("title_author_conflict" in x["flags"] for x in group)
         and any("version_variants" in x["flags"] for x in group), "conflicts and editions")
    need({x["query_id"]: x["query_status"] for x in queries} == result["queries"], "query coverage")
    PASSED.append("四表回读、引文、同题异人、不同版本及查询完整性")

    masked = [row for row in inv if row["access"] == "deny"]
    need(len(masked) == 1 and {k for k, v in masked[0].items() if v} == {"id", "access", "result"},
         "masked inventory entry")
    need(not any("受限记录" in q.read_text("utf-8") for q in tables.glob("*.tsv")), "disallowed record")
    PASSED.append("禁止项只保留编号、权限与操作状态")

    before = {q.name: sha(q.read_bytes()) for q in tables.iterdir()}
    p = run("handover.py", src, work, out, tables)
    need(p.returncode != 0 and before == {q.name: sha(q.read_bytes()) for q in tables.iterdir()},
         "must not overwrite existing handover")
    p = run("handover.py", src, work, out, out / "nested")
    need(p.returncode != 0 and not (out / "nested").exists(), "must not export inside archive")
    PASSED.append("既有交接目录与输入输出目录重叠时拒绝写入")

    index = good / "index.json"
    p = run("lookup.py", "build", src, work, out, index)
    need(p.returncode == 0, f"build: {p.stdout}{p.stderr}")
    entries = load(index)["documents"]
    accepted = {d["id"]: d for d in docs(base_data) if d["access"] == "copy"}
    need({x["id"] for x in entries} == set(accepted) and len(entries) == 5, "index coverage")
    for record in entries:
        need(record["sha256"] == sha((out / "library" / record["dest"]).read_bytes()), "index hash")
    PASSED.append("索引只收已核对的授权副本")
    for text, status, size in [("散热研究", "ambiguous", 2), ("传热数据", "unique", 1),
                                ("受限记录", "miss", 0), (entries[0]["id"], "unique", 1)]:
        p = run("lookup.py", "find", index, text)
        need(p.returncode == 0, f"find: {p.stderr}")
        result = json.loads(p.stdout)
        need(result["status"] == status and len(result["documents"]) == size, f"bad index query: {text}")
        need(all(h["dest"] == accepted[h["id"]]["dest"] for h in result["hits"]), "wrong library path")
    PASSED.append("关闭原始材料后按别名、编号重新检索，保留歧义并排除限制项")
    digest = sha(index.read_bytes())
    p = run("lookup.py", "build", src, work, out, index)
    need(p.returncode != 0 and digest == sha(index.read_bytes()), "index overwritten")
    p = run("lookup.py", "build", src, work, out, src / "index.json")
    need(p.returncode != 0 and not (src / "index.json").exists(), "index inside source")
    PASSED.append("禁止覆盖既有索引或写进原件目录")

    print(f"全部通过：共 {len(PASSED)} 项测试")
    for i, name in enumerate(PASSED, 1):
        print(f"{i}. {name}")


if __name__ == "__main__":
    main()
