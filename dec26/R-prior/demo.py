"""Fictional demo (虚构示例): prior-work review for a library reading-area lighting energy claim.
Usage: python demo.py NEW   (NEW must not exist yet; its parent directory must exist)
All sources, numbers and text below are invented for demonstration only."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
AXES = ["存在感应控制", "日光联动调光", "照明节能≥30%"]
PROTOCOL = {
    "claim": "（虚构示例）图书馆阅览区照明同时采用存在感应控制与日光联动调光，可使照明能耗降低至少30%。",
    "scope": "仅限本目录 records.json 中虚构的图书馆阅览区 LED 照明改造记录。",
    "stop": "检索式全部执行、全部记录筛选完毕即停止，不追加检索。",
    "axes": AXES,
    "queries": ["图书馆 照明 存在感应", "图书馆 照明 日光 调光", "阅览区 照明 能耗"],
    "include": ["场景为图书馆阅览区", "报告照明控制方式与能耗变化"],
    "exclude": ["非图书馆场景", "无能耗数据"],
    "resources": [{"name": "现场测量周期", "unit": "周", "available": 4},
                  {"name": "照度计", "unit": "台", "available": 2},
                  {"name": "分项电表数据", "unit": "月", "available": 3}],
}
TEXT_A = "阅览区改为人体存在感应控制，无人15分钟后关灯。夜间开放时段照明用电下降34%。本项目未接入日光传感器。"
RECORDS = {"records": [
    {"id": "R1", "source": "虚构文献A：某市图书馆照明改造报告", "locator": "第3节 表2", "text": TEXT_A, "study": "S1"},
    {"id": "R2", "source": "虚构文献B：高校图书馆调光试验", "locator": "第2节 图4", "study": "S2",
     "text": "靠窗阅览区按日光传感器读数连续调光。改造后全年照明能耗降低31%。灯具全程常开，没有存在感应。"},
    {"id": "R3", "source": "虚构文献A（数据库二次导出）", "locator": "第3节 表2", "text": TEXT_A, "study": "S1"},
    {"id": "R4", "source": "虚构文献C：社区图书馆联控案例", "locator": "摘要", "study": "S3",
     "text": "同时使用存在感应与日光联动调光，因传感器误触发频繁开关，照明能耗反而上升5%。"},
    {"id": "R5", "source": "虚构文献D：办公楼照明节能", "locator": "第1节", "study": "S4",
     "text": "办公楼走廊采用存在感应照明，节能40%。"},
]}
TEXT = {r["id"]: r for r in RECORDS["records"]}
QUOTES = [("q1", "R1", "人体存在感应控制"), ("q2", "R1", "未接入日光传感器"), ("q3", "R1", "照明用电下降34%"),
          ("q4", "R2", "按日光传感器读数连续调光"), ("q5", "R2", "没有存在感应"), ("q6", "R2", "照明能耗降低31%"),
          ("q7", "R4", "同时使用存在感应与日光联动调光"), ("q8", "R4", "照明能耗反而上升5%")]


def cell(value, why, *refs):
    return {"value": value, "why": why, "refs": list(refs)}


REVIEW = {
    "quotes": [{"id": q, "record": r, "quote": t} for q, r, t in QUOTES],
    "screen": [
        {"id": "R1", "status": "include", "reason": "图书馆阅览区，有能耗数据", "cells": {
            AXES[0]: cell("=", "明确使用存在感应控制", "q1"),
            AXES[1]: cell("-", "原文写明未接日光传感器", "q2"),
            AXES[2]: cell("=", "下降34%，达到30%", "q3")}},
        {"id": "R2", "status": "include", "reason": "图书馆阅览区，有能耗数据", "cells": {
            AXES[0]: cell("-", "原文写明没有存在感应", "q5"),
            AXES[1]: cell("=", "按日光读数连续调光", "q4"),
            AXES[2]: cell("=", "降低31%，达到30%", "q6")}},
        {"id": "R3", "status": "duplicate", "of": "R1", "reason": "同一报告的重复录入，文本逐字相同"},
        {"id": "R4", "status": "include", "reason": "图书馆场景，反向结果仍需纳入", "cells": {
            AXES[0]: cell("=", "使用存在感应", "q7"),
            AXES[1]: cell("=", "使用日光联动调光", "q7"),
            AXES[2]: cell("-", "能耗上升，结果方向相反", "q8")}},
        {"id": "R5", "status": "exclude", "reason": "办公楼走廊，触发排除条件“非图书馆场景”"},
    ],
    "needs": [
        {"name": "现场测量周期", "unit": "周", "required": 6, "basis": "开学期与假期各测3周"},
        {"name": "照度计", "unit": "台", "required": 2, "basis": "两个阅览区各1台"},
        {"name": "分项电表数据", "unit": "天", "required": 60, "basis": "改造前后各30天"},
    ],
}


def fail(msg):
    sys.exit(f"demo.py: {msg}")


def expect(cond, msg):
    if not cond:
        fail(f"核查失败：{msg}")


def write(root, name, obj):
    body = (json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    with (root / name).open("xb") as fh:
        fh.write(body)
    return body


def run(script, *args):
    target = HERE / script
    if target.is_symlink() or not target.is_file():
        fail(f"找不到真实脚本 {target}")
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(target), *map(str, args)],
                          capture_output=True, encoding="utf-8")
    if proc.returncode != 0:
        fail(f"{script} {args[0]} 退出码 {proc.returncode}：{proc.stderr.strip()}")
    return proc.stdout


def main(argv):
    if len(argv) != 2 or not argv[1].strip() or argv[1] != argv[1].strip() or "\0" in argv[1]:
        fail("用法：python demo.py NEW（NEW 为非空、无首尾空白的新目录名）")
    root = Path(argv[1]).absolute()
    try:
        root.mkdir()  # 独占创建：目录已存在即失败
    except OSError as exc:
        fail(f"无法新建目录 {root}：{exc}")

    pbytes = write(root, "protocol.json", PROTOCOL)  # 协议先于数据写入
    frozen = json.loads(run("prior.py", "freeze", root))
    lock = json.loads((root / "protocol.lock.json").read_text(encoding="utf-8"))
    expect(frozen["sha256"] == sha256(pbytes).hexdigest() and frozen["bytes"] == len(pbytes), "锁文件哈希与协议原件不符")
    expect(lock["protocol"] == PROTOCOL, "锁文件内容与协议不符")

    write(root, "records.json", RECORDS)
    write(root, "review.json", REVIEW)
    rec, rev = root / "records.json", root / "review.json"
    check = json.loads(run("records.py", "check", rec))
    expect(check["ok"] and check["record_count"] == 5, "records check 未通过")
    expect(check["exact_duplicate_groups"] == [["R1", "R3"]], "未识别出重复录入 R1/R3")
    quoted = json.loads(run("records.py", "quote", rec, rev))
    expect(len(quoted["quotes"]) == len(QUOTES) and all(q["ok"] for q in quoted["quotes"]), "引文核对失败")
    for (qid, rid, text), q in zip(QUOTES, quoted["quotes"]):
        expect(q["id"] == qid and TEXT[rid]["text"][q["start"]:q["end"]] == text, f"{qid} 与原文不逐字一致")

    out = run("prior.py", "audit", root)
    report = json.loads(out)
    ev = report["evaluation"]
    expect(report["protocol_sha256"] == frozen["sha256"], "审计所用协议与冻结版本不同")
    for e in ev["evidence"]:
        src = TEXT[e["record"]]
        expect(src["text"][e["start"]:e["end"]] == e["quote"] and src["locator"] == e["locator"], f"证据 {e['id']} 定位不符")
    expect(ev["verdict"] == "distributed" and ev["single"] == [], "预期为 distributed 且无单篇覆盖")
    status = {i["name"]: i["status"] for i in ev["feasibility"]["items"]}
    expect(ev["feasibility"]["status"] == "blocked", "预期资源判定为 blocked")
    expect(status == {"现场测量周期": "short", "照度计": "ok", "分项电表数据": "unknown"}, "资源逐项状态不符")
    expect(ev["counts"] == {"include": 3, "exclude": 1, "pending": 0, "duplicate": 1}, "筛选计数不符")

    # 朴素规则：每个轴都在某处出现等价 -> 认定“已被同一前人覆盖”
    naive = all(ev["axis_coverage"][a] for a in AXES)
    expect(naive and not ev["single"], "朴素规则与逐条判断本应不同")

    with (root / "audit.json").open("xb") as fh:
        fh.write(out.encode("utf-8"))

    print("虚构示例：图书馆阅览区照明能耗")
    print(f"记录 {check['record_count']} 条，筛选 {ev['counts']}，引文核对 {len(QUOTES)}/{len(QUOTES)} 逐字一致")
    for a in AXES:
        print(f"  轴「{a}」等价记录：{', '.join(ev['axis_coverage'][a])}")
    print(f"朴素规则：已被同一前人覆盖 = {naive}；逐条判断：单篇覆盖 = {ev['single']}，verdict = {ev['verdict']}")
    print(f"可行性：{ev['feasibility']['status']}（{', '.join(f'{k}={v}' for k, v in status.items())}）")
    for w in ev["warnings"]:
        print(f"judge 警告（原样保留，请对照 screening 人工核对）：{w}")
    print(f"协议 sha256：{frozen['sha256']}")
    for name in ("protocol.json", "protocol.lock.json", "records.json", "review.json", "audit.json"):
        print(root / name)


if __name__ == "__main__":
    main(sys.argv)
