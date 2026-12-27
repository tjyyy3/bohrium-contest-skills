"""Local fault injection for this teaching example only. Never edits source files."""
import argparse
import contextlib
import copy
import io
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import review
from paper import inspect_contract
from sources import load


def replace_fragment(doc, number, old, new):
    # Keep the index in sync with the text so stale locations cannot explain a detection.
    entry = doc["evidence_map"][number - 1]
    original = entry["text"]
    if old not in original or original not in doc["deliverable"]:
        raise ValueError("示例版本不匹配，请用同版本 demo.py 生成新目录")
    entry["text"] = original.replace(old, new)
    doc["deliverable"] = doc["deliverable"].replace(original, entry["text"])


def changes(base):
    edits = [
        ("等权换成合并值", 4, "1.6%", "53.8%"),
        ("合并改称平均", 3, "合并", "等权平均"),
        ("逆转前后量", 2, "186 B 降至 86 B", "86 B 降至 186 B"),
        ("逆转方向词", 2, "降至", "升至"),
        ("改变单位", 2, " B", " kB"),
        ("样本数改变", 2, "6 个", "7 个"),
        ("组别方向改变", 5, "B、D 变长", "B、D 变短"),
        ("单项贡献改变", 8, "92 B", "29 B"),
        ("子集小数点改变", 9, "8.9%", "89.0%"),
        ("超出样本外推", 10, "不能代表单个文件通常能节省多少空间", "可以推广到任意真实文件"),
        ("虚构计时步骤", 11, "本实验未测量处理时间，无法判断速度变化", "我们重复了 15 次计时，证实处理速度提高"),
    ]
    for label, number, old, new in edits:
        doc = copy.deepcopy(base)
        replace_fragment(doc, number, old, new)
        yield label, doc
    for label, anchor in (("来源文件不存在", "absent.csv#R3"), ("行不存在", "runs.csv#R82")):
        doc = copy.deepcopy(base)
        doc["evidence_map"][4]["at"][0] = anchor
        yield label, doc
    doc = copy.deepcopy(base)
    doc["evidence_map"][0]["quotes"] = {"protocol.md#L3": "进行了三次计时"}
    yield "引文摘录改写", doc
    doc = copy.deepcopy(base)
    doc["deliverable"] += "本法已成为标准流程。"
    yield "额外未映射句", doc
    doc = copy.deepcopy(base)
    del doc["change_log"]
    yield "遗漏必需字段", doc
    doc = copy.deepcopy(base)
    doc["case_id"] += "01"
    yield "标识漂移", doc
    for label, where in (("引文编号错配", "protocol.md#L3"), ("真引文支持错论断", "protocol.md#L4")):
        doc = copy.deepcopy(base)
        replace_fragment(doc, 1, "[1]", "[2]")
        entry = doc["evidence_map"][0]
        entry["cite"] = {"[2]": where}
        if where.endswith("L4"):
            entry["at"][1] = where
            entry["quotes"] = {where: "逐项解码"}
        yield label, doc


def assess(root, case, doc):
    with contextlib.redirect_stdout(io.StringIO()):
        basic = inspect_contract(case, doc)
        extra = review(root, doc["deliverable"], doc["evidence_map"], strict=True)
    return basic, basic + extra


def main(folder):
    root = folder / "input"
    case = load(root / "case.json")
    base = load(folder / "output" / "result.json")
    if base.get("case_id") != "byte-runs-demo":
        raise ValueError("只用于本地教学示例")
    if assess(root, case, base)[1]:
        raise ValueError("未修改的示例已有错误，请先查明原因")
    print("未施加改动的修订稿无硬错误。以下每次只改一个问题，两种检查读取同一变体。")
    total = basic_hits = combined_hits = 0
    for label, variant in changes(base):
        basic, combined = assess(root, case, variant)
        total += 1
        basic_hits += bool(basic)
        combined_hits += bool(combined)
        print(f"{label} | 结构 {int(bool(basic))} | 结构加证据 {int(bool(combined))} | "
              + (combined[0] if combined else "未拦截，须人工判断"))
    print(f"硬错误检出次数为结构 {basic_hits}/{total}，结构加证据 {combined_hits}/{total}。"
          "这是针对本示例设计的故障检查，不能估计通用准确率。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo_directory", type=Path)
    main(parser.parse_args().demo_directory)
