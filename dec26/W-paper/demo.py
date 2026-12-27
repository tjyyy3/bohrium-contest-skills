"""A small authored writing example driven by actual measurements. Offline."""
import argparse
import csv
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import sys

from example.measure import measure

HERE = Path(__file__).resolve().parent


def write(path, value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    path.write_text(value.rstrip("\n") + "\n", encoding="utf-8", newline="\n")


def percent(value):
    return f"{float(value * 100):.1f}%"


def create(dest):
    if dest.exists():
        raise ValueError("请给一个尚不存在的演示目录，避免覆盖已有资料")
    src, out = dest / "input", dest / "output"
    src.mkdir(parents=True)
    out.mkdir()
    shutil.copyfile(HERE / "example" / "protocol.md", src / "protocol.md")
    with (src / "runs.csv").open("w", encoding="utf-8", newline="") as stream:
        measure(stream)
    with (src / "runs.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    x = {r["item"]: (int(r["raw_B"]), int(r["rle_B"])) for r in rows}
    n = len(x)
    a, b = map(sum, zip(*x.values()))
    pooled = Fraction(a - b, a)
    mean = sum(Fraction(u - v, u) for u, v in x.values()) / n
    longest = max(x, key=lambda k: x[k][0])
    u, v = x[longest]
    focus = "R" + str(list(x).index(longest) + 2)
    rest = Fraction((a - u) - (b - v), a - u)
    shorter = "、".join(k for k, (left, right) in x.items() if right < left)
    unchanged = "、".join(k for k, (left, right) in x.items() if right == left)
    longer = "、".join(k for k, (left, right) in x.items() if right > left)
    restored = sum(int(r["identical"]) for r in rows)
    old = (f"这种编码只统计载荷[2]，每串平均节省 {percent(pooled)}，"
           "说明所有文件都能压缩，处理速度也会提高。")
    case = {
        "case_id": "byte-runs-demo",
        "task_instruction": "把笔记和实测表改写为给软件研究者的中文结果与讨论。"
                            "区分合计与等权，说明例外。用方括号引用内部记录，标出改动和证据。",
        "notes": {"scope": f"游程编码，{n} 个合成字节串，长度单位为字节（B）。"
                           "未抽取实际文件，未测量处理时间。",
                  "columns": "raw_B 原始长度，rle_B 编码后长度，identical 为 1 表示还原一致。",
                  "rough": old, "provenance": "本地教学示例，故意写错的草稿，仅供修订。"},
        "materials": ["runs.csv", "protocol.md"],
        "output_contract": {"case_id": "保留输入标识", "deliverable": "完整 Markdown",
                            "preserved_facts": "测量口径与原值", "evidence_map": "按语句对应材料",
                            "change_log": "原稿到新稿的变化和原因", "status": "本例完成情况",
                            "uncertainty": "推断边界"}
    }
    write(src / "case.json", case)
    data = f"runs.csv#R2..R{n + 1}"
    scope, columns = "case.json#/notes/scope", "case.json#/notes/columns"
    count, restore = "protocol.md#L3", "protocol.md#L4"
    base = {"table": data, "before": "raw_B", "after": "rle_B"}
    links = []

    def sentence(text, at, why, **checks):
        links.append(dict(text=text, at=at, why=why, **checks))
        return text

    # Domain-specific prose for this small demonstration, not a general text generator.
    result = "".join([
        sentence("游程编码前后的大小比较只计载荷[1]。", [scope, count],
                 "限定计数边界", cite={"[1]": count}, quotes={count: "只统计载荷，不计容器和文件头"}),
        sentence(f"{n} 个合成字节串的载荷总量从 {a} B 降至 {b} B，", [scope, columns, data],
                 "分别求和 raw_B 和 rle_B", pair=dict(base, metric="totals", unit="B", count=True)),
        sentence(f"合并节省率为 {percent(pooled)}。", [data, columns],
                 f"({a}−{b})/{a}，保留一位小数", pair=dict(base, metric="pooled")),
        sentence(f"逐串等权计算的平均节省率为 {percent(mean)}。", [data, columns],
                 "各行先算 (raw_B−rle_B)/raw_B，再取算术平均", pair=dict(base, metric="mean")),
        sentence(f"{shorter} 变短，{unchanged} 长度不变，{longer} 变长。", [data, columns],
                 "逐行比较编码前后的字节数", pair=dict(base, metric="groups", key="item",
                 labels={"lower": "变短", "equal": "长度不变", "higher": "变长"})),
        sentence(f"逐字节核对[2]显示，{restored} 个字节串均能完整还原。", [scope, data, restore, columns],
                 "汇总 identical，核对测试步骤", cite={"[2]": restore}, quotes={restore: "逐项解码"}),
    ])
    discussion = "".join([
        sentence(f"合并后的节省率受最长的字节串 {longest} 影响较大。", [data, columns],
                 "依据下句拆分汇总，不把个例外推到真实负载"),
        sentence(f"净减少的 {a - b} B 中，{u - v} B 来自 {longest}。", [data, columns],
                 f"总量 {a}−{b}，{longest} 为 {u}−{v}",
                 pair=dict(base, metric="net", unit="B", key="item", focus=focus)),
        sentence(f"若只汇总其余字节串，节省率为 {percent(rest)}。", [data, columns],
                 f"补充计算，保留全部原始观测。1−({b}−{v})/({a}−{u})",
                 pair=dict(base, metric="without", focus=focus)),
        sentence("因此，合并值描述的是这批数据的总空间变化，不能代表单个文件通常能节省多少空间。", [data, scope],
                 "逐串结果方向不一，且没有实际文件样本"),
        sentence("本实验未测量处理时间，无法判断速度变化。", [scope, restore],
                 "缺少计时数据，撤回速度判断"),
    ])
    refs = "\n\n".join([
        sentence("[1] 计数规则。", [count], "内部记录标题", cite={"[1]": count}),
        sentence("[2] 还原检查。", [restore], "内部记录标题", cite={"[2]": restore}),
    ])
    draft = f"## 结果\n\n{result}\n\n## 讨论\n\n{discussion}\n\n## 内部实验记录\n\n{refs}\n"
    changes = [
        {"from": "只统计载荷[2]", "to": links[0]["text"], "reason": "计数规则在记录[1]，记录[2]只支持还原检查。"},
        {"from": f"每串平均节省 {percent(pooled)}", "to": links[2]["text"] + links[3]["text"],
         "reason": "合计后相除与逐串等权的分母不同。"},
        {"from": "所有文件都能压缩", "to": links[4]["text"], "reason": "以实测反例限定结论，并在讨论中拆出最大输入的贡献。"},
        {"from": "处理速度也会提高", "to": links[10]["text"], "reason": "研究记录没有计时数据。"},
    ]
    final = dict(case_id=case["case_id"], deliverable=draft,
                 preserved_facts={"scope": case["notes"]["scope"], "table": data, "measurements": rows},
                 evidence_map=links, change_log=changes, status="complete",
                 uncertainty=["仅比较指定字节串的载荷，实际文件分布和速度均未知。"])
    write(out / "manuscript.md", draft)
    write(out / "result.json", final)
    print("本地演示 · 原始待改句\n" + old + "\n\n" + draft, flush=True)
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "paper.py"), "check",
                           str(src / "case.json"), str(out / "result.json"),
                           "--draft", "manuscript.md", "--audit", "--cover"],
                          timeout=20).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    args = parser.parse_args()
    try:
        sys.exit(create(args.new_directory))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
