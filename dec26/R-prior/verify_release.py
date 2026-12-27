"""发布核查（标准库）：python verify_release.py NEW
NEW 必须尚不存在，其父目录必须存在。脚本只在 NEW 内新建 demo/ 和 changed/，所有写入使用 x/xb 模式，不删除、不覆盖任何文件。"""
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True  # 导入 judge/records 时不在源码目录生成 __pycache__
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import judge  # noqa: E402
import records  # noqa: E402

PASSED = []


def check(cond, name, detail=""):
    if not cond:
        sys.exit(f"verify_release.py: FAIL {name} {detail}".rstrip())
    PASSED.append(name)


def rejects(name, needle, fn, *args):
    try:
        fn(*args)
    except ValueError as exc:  # records.ContractError 是 ValueError 子类
        return check(needle in str(exc), name, f"实际错误：{exc}")
    check(False, name, "未被拒绝")


def clone(obj):
    return json.loads(json.dumps(obj, ensure_ascii=False))


def parse(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=records.unique, parse_constant=records.invalid)


def run(cwd, script, *args):
    target = HERE / script
    if target.is_symlink() or not target.is_file():
        sys.exit(f"verify_release.py: 找不到真实脚本 {target}")
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(target), *map(str, args)],
                          capture_output=True, encoding="utf-8", cwd=str(cwd))


def screen(rv, rid):
    return next(s for s in rv["screen"] if s["id"] == rid)


def restatus(rv, rid, status):
    s = screen(rv, rid)
    s["status"] = status
    s.pop("cells", None)
    return rv


def main(argv):
    if len(argv) != 2 or not argv[1].strip():
        sys.exit("usage: python verify_release.py NEW")
    root = Path(argv[1]).absolute()
    source_before = set(HERE.iterdir())
    root.mkdir()  # 独占创建，已存在即失败
    demo = root / "demo"
    proc = run(root, "demo.py", demo)
    check(proc.returncode == 0, "demo.py 运行成功", proc.stderr.strip())
    names = ("protocol.json", "protocol.lock.json", "records.json", "review.json", "audit.json")
    check(sorted(p.name for p in demo.iterdir()) == sorted(names), "demo 目录只含五个预期文件")
    raw = {n: (demo / n).read_bytes() for n in names}  # 原件读入内存，后续只改内存副本
    plan, review, audit = parse(raw["protocol.json"]), parse(raw["review.json"]), parse(raw["audit.json"])
    rows = records.records(parse(raw["records.json"]))
    axes = plan["axes"]

    def ev(r=None, rv=None):
        return judge.evaluate(plan, rows if r is None else r, review if rv is None else rv)

    base = ev()
    check(clone(base) == audit["evaluation"], "内存 evaluate 与 audit.json 一致")
    check(base["verdict"] == "distributed" and base["single"] == [] and base["distributed"], "distributed：无单篇全覆盖")
    check(base["axis_coverage"] == dict(zip(axes, (["R1", "R4"], ["R2", "R4"], ["R1", "R2"]))), "逐轴覆盖与原文一致")

    rv = clone(review)
    for a in axes:
        screen(rv, "R4")["cells"][a] = {"value": "=", "why": "正例：假设全轴等价", "refs": ["q7"]}
    r = ev(rv=rv)
    check(r["verdict"] == "single" and r["single"] == ["R4"], "single：单篇全轴等价")

    rv = clone(review)
    for s in rv["screen"]:
        for c in s.get("cells", {}).values():
            c.update(value="?", refs=[])
    r = ev(rv=rv)
    check(r["verdict"] == "unresolved" and len(r["uncertainty"]["unknown_cells"]) == 9
          and r["uncovered_axes"] == axes, "无直接证据：全部 ? 时 unresolved")

    rv = clone(review)
    for rid in ("R1", "R2", "R4"):
        restatus(rv, rid, "exclude")
    r = ev(rv=rv)
    check(r["verdict"] == "unresolved" and r["comparison"] == [] and r["counts"]["exclude"] == 4, "全部排除：unresolved")
    rv = clone(review)
    screen(rv, "R1")["status"] = "exclude"
    rejects("排除记录携带 cells 被拒绝", "cells must be absent", ev, None, rv)

    r = ev(rv=restatus(restatus(clone(review), "R2", "exclude"), "R4", "pending"))
    check(r["verdict"] == "unresolved" and [p["record"] for p in r["uncertainty"]["pending_records"]] == ["R4"],
          "待核：仅 R1 纳入且 R4 待核时 unresolved")
    r = ev(rv=restatus(restatus(clone(review), "R2", "exclude"), "R4", "exclude"))
    check(r["verdict"] == "bounded_gap" and r["uncovered_axes"] == [axes[1]], "反例：无待核时 bounded_gap")

    rv = clone(review)
    screen(rv, "R1")["cells"][axes[0]]["refs"] = ["q4"]
    rejects("证据错绑：引用他记录的引文", "belongs to record", ev, None, rv)
    rv = clone(review)
    rv["quotes"][0]["record"] = "R2"
    rejects("证据错绑：引文挂到错误记录", "exact quote not found", ev, None, rv)
    rv = clone(review)
    screen(rv, "R1")["cells"][axes[0]]["refs"] = []
    rejects("= 判读无引文被拒绝", "requires at least one verified quote", ev, None, rv)

    extra = rows + [{"id": "R9", "source": "构造", "locator": "x", "text": "阅览阅览阅览"}]
    res = records.verify(extra, [{"id": "a", "record": "R9", "quote": "阅览阅览"},
                                 {"id": "b", "record": "R9", "quote": "阅览阅览", "start": 2},
                                 {"id": "c", "record": "R9", "quote": "阅览阅览", "start": 1}])
    qa, qb, qc = res["quotes"]
    check(qa.get("reason") == "ambiguous occurrence", "重叠歧义：无 start 时拒绝")
    check(qb.get("ok") and (qb["start"], qb["end"]) == (2, 6), "重叠歧义：给定 start 后通过")
    check(qc.get("reason") == "exact quote mismatch at start", "重叠歧义：错误 start 被拒绝")

    ids = rows + [{"id": 7, "source": "构造", "locator": "x", "text": "甲"},
                  {"id": "7", "source": "构造", "locator": "y", "text": "乙"}]
    res = records.verify(ids, [{"id": "i", "record": 7, "quote": "甲"}, {"id": "s", "record": "7", "quote": "甲"}])
    check(res["duplicate_ids"] == [] and res["quotes"][0].get("ok")
          and res["quotes"][1].get("reason") == "exact quote not found", "数字字符串 ID：7 与 \"7\" 不混用")
    rejects("布尔 ID 被拒绝", "invalid id", records.records, {"records": [dict(rows[0], id=True)]})
    rows2 = clone(rows)
    next(x for x in rows2 if x["id"] == "R5")["id"] = "5"
    rv = clone(review)
    screen(rv, "R5")["id"] = 5
    rejects("筛选 ID 类型不符被拒绝", "type must match exactly", ev, rows2, rv)
    screen(rv, 5)["id"] = "5"
    check(ev(rows2, rv)["counts"] == base["counts"], "数字字符串 ID 类型一致时通过")

    gone = {x["id"] for x in rows if x.get("study") == "S1"}
    rows3 = [x for x in rows if x["id"] not in gone]
    rv = clone(review)
    rv["quotes"] = [q for q in rv["quotes"] if q["record"] not in gone]
    rv["screen"] = [s for s in rv["screen"] if s["id"] not in gone]
    r = ev(rows3, rv)
    loo = {x["study"]: x for x in base["sensitivity"]["leave_one_study_out"]}
    check(gone == {"R1", "R3"} and set(loo) == {"S1", "S2", "S3"} and loo["S1"]["removed"] == ["R1"]
          and loo["S1"]["verdict"] == r["verdict"] == "distributed"
          and not any(x["changes_verdict"] for x in loo.values()), "删一研究：实删 S1 与敏感性结果一致")
    rejects("删记录但保留引文被拒绝", "record id not found", ev, rows3, review)

    feas = base["feasibility"]
    items = {i["name"]: i for i in feas["items"]}
    check(feas["status"] == "blocked" and items["现场测量周期"]["status"] == "short"
          and items["现场测量周期"]["margin"] == -2 and items["照度计"]["margin"] == 0, "资源不足：blocked 且差额 -2")
    check(items["分项电表数据"]["status"] == "unknown" and items["分项电表数据"]["margin"] is None
          and items["分项电表数据"]["note"] == "单位不一致，不做换算", "单位冲突：unknown 且不换算")
    rv = clone(review)
    need = {n["name"]: n for n in rv["needs"]}
    need["现场测量周期"]["required"] = 4
    need["分项电表数据"].update(unit="月", required=2)
    check(ev(rv=rv)["feasibility"]["status"] == "feasible", "反例：资源充足且同单位时 feasible")
    need["照度计"]["required"] = -1
    rejects("负需求量被拒绝", "nonnegative", ev, None, rv)

    changed = root / "changed"
    changed.mkdir()
    plan2 = clone(plan)
    plan2["stop"] += "（协议变更）"
    with (changed / "protocol.json").open("xb") as fh:
        fh.write((json.dumps(plan2, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    with (changed / "protocol.lock.json").open("xb") as fh:
        fh.write(raw["protocol.lock.json"])
    p = run(root, "prior.py", "audit", changed)
    check(p.returncode != 0 and "protocol changed" in p.stderr and not p.stdout.strip(), "协议变更：audit 拒绝", p.stderr)
    check(sorted(x.name for x in changed.iterdir()) == ["protocol.json", "protocol.lock.json"], "changed 目录无新增文件")
    p = run(root, "prior.py", "audit", demo)
    check(p.returncode == 0 and json.loads(p.stdout) == audit, "反例：原协议 audit 通过且结果不变", p.stderr)
    check(set(HERE.iterdir()) - {root} == source_before, "源码目录无新增文件")

    for name in PASSED:
        print(f"PASS {name}")
    import csv
    matrix = root / "evidence.tsv"
    done = run(root, "matrix.py", demo, matrix)
    check(done.returncode == 0 and matrix.is_file(), "重新核验后导出可编辑证据表")
    with matrix.open(encoding="utf8", newline="") as fh:
        table = list(csv.DictReader(fh, dialect="excel-tab"))
    actual = {json.loads(x["record_json"]) for x in table}
    check(len(table) == 11 and actual == {"R1", "R2", "R3", "R4", "R5"},
          "全部资料可回链，含重复与排除记录")
    source_map = {r["id"]: r for r in records.load(demo / "records.json")["records"]}
    for row in table:
        if row["quote_id"]:
            text = source_map[json.loads(row["record_json"])]["text"]
            if text[int(row["start"]):int(row["end"])] != row["quote"]:
                sys.exit("引用坐标未复现")
    before = matrix.read_bytes()
    again = run(root, "matrix.py", demo, matrix)
    check(again.returncode != 0 and before == matrix.read_bytes(), "核对逐字坐标且拒绝覆盖原有证据表")

    print(f"全部通过：{len(PASSED)} 项；输出目录 {root}")


if __name__ == "__main__":
    main(sys.argv)
