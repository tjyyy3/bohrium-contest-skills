#!/usr/bin/env python3
"""lookup.py: 离线轻量索引 build ROOT WORK OUT INDEX.json / find INDEX.json QUERY"""
import json, os, sys
from pathlib import Path
from catalog import norm, norm_doi, nfc
import shelf
from handover import verify

FIELDS = ("title", "author", "year", "journal", "doi", "version", "kind", "topic")
LISTS = ("aliases", "tags")

def die(msg):
    print("lookup.py: " + msg, file=sys.stderr)
    sys.exit(1)

def out(obj):
    print(json.dumps(obj, ensure_ascii=False, sort_keys=True))

def build(root_arg, work_arg, out_arg, index_arg):
    # Index only files whose copy receipt and current bytes have been verified.
    root, work, archive = [shelf.base_dir(p) for p in (root_arg, work_arg, out_arg)]
    idx = Path(index_arg).absolute()
    if not idx.parent.is_dir() or ".." in idx.parts or any(shelf.linked(p) for p in (idx, *idx.parents)):
        die("输出父目录须存在且不经链接")
    if any(shelf.overlap(idx.resolve(), base) for base in (root, work, archive)):
        die("索引须放在源、工作区和副本库之外")
    if os.path.lexists(idx):
        die("输出已存在，拒绝覆盖")
    proof = verify(root, work, archive)
    plan = shelf.load(shelf.safe_path(work, "plan.json"))
    docs = list(shelf.unique(plan.get("documents"), "plan").values())
    rows = []
    for d in docs:
        if not isinstance(d, dict) or d.get("access") != "copy":
            continue
        md = d.get("metadata") or {}
        row = {"id": d.get("id"), "dest": d.get("dest"), "sha256": d.get("sha256")}
        if not isinstance(row["id"], str) or not isinstance(row["dest"], str) or not row["id"] or not row["dest"]:
            die("copy 项缺少 id/dest")
        if not isinstance(row["sha256"], str):
            die("copy 项缺少 sha256")
        for k in FIELDS:
            m = md.get(k) or {}
            row[k] = {"value": m.get("value"), "state": m.get("state")}
        for k in LISTS:
            v = md.get(k) or []
            row[k] = [{"value": x.get("value"), "state": x.get("state")} for x in v if isinstance(x, dict)]
        rows.append(row)
    if len(rows) != proof["checked"]:
        die("已核对数量与索引不一致")
    data = (json.dumps({"documents": rows}, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    try:
        with open(idx, "xb") as fh:
            fh.write(data)
    except FileExistsError:
        die("输出已存在，拒绝覆盖")
    except OSError as e:
        die(f"写入失败: {e}")
    out({"status": "built", "documents": len(rows)})

def flatten(row):
    ents = []
    for k in FIELDS:
        v = row.get(k) or {}
        if v.get("value"):
            ents.append((k, v["value"], v.get("state")))
    for k in LISTS:
        for x in row.get(k) or []:
            if x.get("value"):
                ents.append((k, x["value"], x.get("state")))
    return ents

def rank(qraw, val, field):
    if field == "doi":
        if norm(nfc(val)) == norm(nfc(qraw)):
            return 0
        if norm(norm_doi(qraw)) == norm(norm_doi(val)):
            return 1
        qn, vn = norm(norm_doi(qraw)), norm(norm_doi(val))
        return 2 if qn and qn in vn else None
    nq, nv = norm(qraw), norm(val)
    if not nq:
        return None
    if nq == nv:
        return 0
    return 1 if nq in nv else None

def find(index_arg, query):
    idx_p = Path(index_arg)
    if any(shelf.linked(p) for p in (idx_p.absolute(), *idx_p.absolute().parents)):
        die("索引路径不能经过链接")
    idx = shelf.load(idx_p)
    docs = idx.get("documents") if isinstance(idx, dict) else None
    if not isinstance(docs, list):
        die("索引缺少 documents")
    shelf.unique(docs, "index")
    qraw = nfc(query)
    nq = norm(qraw)
    if not nq:
        die("查询为空")
    hits = []
    for row in docs:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            die("索引条目无效")
        for field, val, state in flatten(row):
            r = rank(qraw, val, field)
            if r is not None:
                hits.append({"id": row["id"], "dest": row.get("dest"), "field": field,
                             "value": val, "state": state, "match": r})
        if norm(row["id"]) == nq:
            hits.append({"id": row["id"], "dest": row.get("dest"), "field": "id",
                         "value": row["id"], "state": "index", "match": 0})
    hits.sort(key=lambda h: (h["match"], h["id"], h["field"]))
    ids = sorted({h["id"] for h in hits})
    status = "miss" if not ids else ("unique" if len(ids) == 1 else "ambiguous")
    out({"status": status, "query": query, "documents": ids, "hits": hits})

def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    try:
        if len(a) == 5 and a[0] == "build":
            return build(*a[1:])
        if len(a) == 3 and a[0] == "find":
            return find(a[1], a[2])
        die("用法: python lookup.py build ROOT WORK OUT INDEX.json | find INDEX.json QUERY")
    except (shelf.Fail, OSError, ValueError, UnicodeDecodeError) as e:
        die(str(e))

if __name__ == "__main__":
    main()
