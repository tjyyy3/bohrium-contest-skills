import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMEOUT = 30


def run(args):
    proc = subprocess.run(
        [sys.executable, "-B", *map(str, args)],
        cwd=HERE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"command failed: {args}\nstdout: {proc.stdout}\nstderr: {proc.stderr}")
    return proc


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_json(path, obj):
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -B demo.py NEWDIR")

    newdir = Path(sys.argv[1]).resolve()
    if newdir.exists():
        raise SystemExit("NEWDIR must not exist")
    newdir.mkdir(parents=True)

    root = newdir / "source"
    work = newdir / "work"
    out = newdir / "out"
    restored = newdir / "restored"
    root.mkdir()
    work.mkdir()

    # 虚构资料集：9 件 UTF8 文本文件（含完全相同字节副本）。
    docs = {
        "papers/heat/传热综述_v1.txt": "标题：微通道传热综述\n作者：林岚\n年份：2020\n版本：预印本\n摘要：微通道强化传热。\n",
        "papers/heat/传热综述_v2.txt": "标题：微通道传热综述\n作者：林岚\n年份：2021\n版本：期刊版\n摘要：微通道强化传热（扩展）。\n",
        "papers/heat/传热综述_v1_副本.txt": "标题：微通道传热综述\n作者：林岚\n年份：2020\n版本：预印本\n摘要：微通道强化传热。\n",
        "papers/heat/补充数据_传热.txt": "标题：微通道传热综述 补充数据表\n作者：林岚\n年份：2021\n说明：表 S1 参数汇总。\n",
        "papers/flow/流动稳定性.txt": "标题：流动稳定性分析\n作者：周禾\n年份：2019\n摘要：边界层失稳。\n",
        "papers/flow/流动稳定性_另一稿.txt": "标题：流动稳定性分析\n作者：沈野\n年份：2018\n摘要：管流稳定性。\n",
        "admin/行政版本备注.txt": "文件：资料库行政说明\n备注：预印本与期刊版并存，引用以期刊版为准。\n",
        "restricted/禁止复制.txt": "文件：受限记录\n说明：本记录禁止复制，仅可登记。\n",
        "empty/blank.txt": "",
    }
    for rel, content in docs.items():
        write_text(root / rel, content)

    # 1. scan
    run([HERE / "shelf.py", "scan", root, work])
    scan = json.loads((work / "scan.json").read_text(encoding="utf-8"))
    files = scan["files"]
    if len(files) != 9:
        raise RuntimeError(f"expected 9 scanned files, got {len(files)}")
    path_to_id = {f["path"]: f["id"] for f in files}
    path_to_sha = {f["path"]: f["sha256"] for f in files}

    def doc_id(rel):
        return path_to_id[rel]

    def evidence(sid, quote):
        return {"field": "title", "source_id": sid, "quote": quote}

    src_v1 = "papers/heat/传热综述_v1.txt"
    src_v2 = "papers/heat/传热综述_v2.txt"
    src_copy = "papers/heat/传热综述_v1_副本.txt"
    src_data = "papers/heat/补充数据_传热.txt"
    src_flow_a = "papers/flow/流动稳定性.txt"
    src_flow_b = "papers/flow/流动稳定性_另一稿.txt"
    src_admin = "admin/行政版本备注.txt"
    src_deny = "restricted/禁止复制.txt"
    src_empty = "empty/blank.txt"

    id_v1 = doc_id(src_v1)
    id_v2 = doc_id(src_v2)
    id_copy = doc_id(src_copy)
    id_data = doc_id(src_data)
    id_flow_a = doc_id(src_flow_a)
    id_flow_b = doc_id(src_flow_b)
    id_admin = doc_id(src_admin)
    id_deny = doc_id(src_deny)
    id_empty = doc_id(src_empty)

    choices = {
        "documents": [
            {
                "id": id_v1, "kind": "article", "topic": "传热", "title": "微通道传热综述",
                "author": "林岚", "year": "2020", "version": "preprint", "access": "copy",
                "tags": ["传热", "预印本"], "aliases": ["微通道综述", "散热研究"],
                "evidence": [evidence(id_v1, "标题：微通道传热综述")],
            },
            {
                "id": id_v2, "kind": "article", "topic": "传热", "title": "微通道传热综述",
                "author": "林岚", "year": "2021", "version": "published", "access": "copy",
                "tags": ["传热", "期刊版"], "aliases": ["散热研究"],
                "evidence": [evidence(id_v2, "标题：微通道传热综述")],
            },
            {
                "id": id_copy, "kind": "article", "topic": "传热", "title": "微通道传热综述",
                "author": "林岚", "year": "2020", "version": "preprint", "access": "copy",
                "tags": ["传热", "副本"], "aliases": ["微通道综述"],
                "evidence": [evidence(id_copy, "标题：微通道传热综述")],
            },
            {
                "id": id_data, "kind": "dataset", "topic": "传热", "title": "微通道传热综述 补充数据表",
                "author": "林岚", "year": "2021", "version": "published", "access": "copy",
                "tags": ["补充数据"], "aliases": ["传热数据"],
                "evidence": [evidence(id_data, "标题：微通道传热综述 补充数据表")],
            },
            {
                "id": id_flow_a, "kind": "article", "topic": "流动", "title": "流动稳定性分析",
                "author": "周禾", "year": "2019", "access": "copy",
                "tags": ["流动"], "aliases": ["流动分析"],
                "evidence": [evidence(id_flow_a, "标题：流动稳定性分析")],
            },
            {
                "id": id_flow_b, "kind": "article", "topic": "流动", "title": "流动稳定性分析",
                "author": "沈野", "year": "2018", "access": "review",
                "tags": ["流动"], "aliases": ["流动分析"],
                "evidence": [evidence(id_flow_b, "标题：流动稳定性分析")],
            },
            {
                "id": id_admin, "kind": "administrative", "topic": "管理", "title": "资料库行政说明",
                "access": "review", "tags": ["行政"],
                "evidence": [{"field": "title", "source_id": id_admin, "quote": "文件：资料库行政说明"}],
            },
            {
                "id": id_deny, "kind": "restricted", "topic": "管理", "title": "受限记录",
                "access": "deny", "tags": ["受限"],
                "evidence": [{"field": "title", "source_id": id_deny, "quote": "文件：受限记录"}],
            },
            {
                "id": id_empty, "kind": "unknown", "access": "review", "tags": [],
            },
        ],
        "queries": [
            {"id": "q_alias", "text": "微通道综述"},
            {"id": "q_title", "text": "微通道传热综述"},
            {"id": "q_miss", "text": "完全不存在的查询词"},
        ],
    }
    # Only the fictional example has these structured field labels.
    # Leave unsupported facts blank. Never infer the edition from a filename.
    records = {item["id"]: item["text"] for item in files}
    for doc in choices["documents"]:
        if doc["access"] == "deny":
            doc["evidence"] = []
            continue
        for field, label in (("author", "作者"), ("year", "年份"), ("version", "版本"), ("journal", "期刊")):
            lines = [line for line in records[doc["id"]].splitlines() if line.startswith(label + "：")]
            if len(lines) == 1:
                doc[field] = lines[0].split("：", 1)[1]
                doc.setdefault("evidence", []).append({"field": field, "source_id": doc["id"], "quote": lines[0]})
            else:
                doc.pop(field, None)
    write_json(work / "choices.json", choices)

    # 2. catalog
    run([HERE / "catalog.py", work])
    plan_path = work / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    rows = plan["documents"]
    if len(rows) != 9:
        raise RuntimeError(f"plan must have 9 document rows, got {len(rows)}")

    copy_rows = [r for r in rows if r.get("access") == "copy"]
    dests = [r.get("dest") for r in copy_rows]
    if any(not d for d in dests):
        raise RuntimeError("copy document without dest")
    if len(set(dests)) != len(dests):
        raise RuntimeError("dest collision among copies")
    if any(r["id"] == id_copy and not r.get("dest") for r in rows):
        raise RuntimeError("duplicate-bytes document should still have its own dest")
    for forbidden in (id_deny, id_empty):
        row = next(r for r in rows if r["id"] == forbidden)
        if row.get("dest"):
            raise RuntimeError(f"forbidden/empty document got dest: {row}")

    # 3. apply, verify, repeat
    run([HERE / "shelf.py", "apply", root, work, out])
    ops1 = json.loads((out / "operations.json").read_text(encoding="utf-8"))
    run([HERE / "shelf.py", "verify", root, work, out])
    run([HERE / "shelf.py", "apply", root, work, out])
    ops2 = json.loads((out / "operations.json").read_text(encoding="utf-8"))
    run([HERE / "shelf.py", "verify", root, work, out])

    # 独立核对：每个授权副本哈希、原件未变
    for row in copy_rows:
        src = root / row["path"]
        dst = out / "library" / row["dest"]
        if not dst.is_file():
            raise RuntimeError(f"copied file missing: {dst}")
        if digest(src) != digest(dst):
            raise RuntimeError(f"copy hash mismatch for {row['id']}")
        expected = path_to_sha.get(row["path"])
        if expected and digest(dst) != expected:
            raise RuntimeError(f"scan hash mismatch for {row['id']}")
    for rel, content in docs.items():
        current = (root / rel).read_text(encoding="utf-8")
        if current != content:
            raise RuntimeError(f"original changed: {rel}")

    # 4. restore: 明确授权一条，另一条未授权
    authorized_id = id_v1
    authorized_sha = path_to_sha[src_v1]
    denied_id = id_v2
    denied_sha = path_to_sha[src_v2]
    request = {
        "requests": [
            {"id": authorized_id, "sha256": authorized_sha, "authorized": True},
            {"id": denied_id, "sha256": denied_sha, "authorized": False},
        ]
    }
    request_path = newdir / "request.json"
    write_json(request_path, request)
    run([HERE / "shelf.py", "restore", out, request_path, restored])
    restored_ok = restored / src_v1
    restored_denied = restored / src_v2
    if not restored_ok.is_file() or digest(restored_ok) != authorized_sha:
        raise RuntimeError("authorized restore failed")
    if restored_denied.exists():
        raise RuntimeError("unauthorized restore produced a file")

    print("scan files:", len(files))
    print("plan documents:", len(rows), "copies:", len(copy_rows))
    print("apply runs:", 2, "operations entries first/second:",
          len(ops1.get("operations", ops1 if isinstance(ops1, list) else [])),
          len(ops2.get("operations", ops2 if isinstance(ops2, list) else [])))
    print("verify: ok")
    print("library:", out / "library")
    print("restored:", restored_ok, "denied_exists:", restored_denied.exists())
    print("demo completed")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"demo error: {exc}", file=sys.stderr)
        raise SystemExit(1)
