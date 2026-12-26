"""Run the bundled synthetic demonstration and a same-data comparison."""
from pathlib import Path
import argparse
import sys
from time import perf_counter
import evidence
import review
import check


def demo(dest):
    started = perf_counter()
    here = Path(__file__).resolve().parent
    example = here / "example"
    original, idx, run = example / "input", dest / "index", dest / "review"
    evidence.fresh(dest, example)
    if evidence.index(original, idx):
        raise ValueError("example unavailable")
    review.build(original, idx, example / "plan.json", run)
    verified = check.check(original, run)
    print(evidence.encode(verified))
    if verified["errors"]:
        raise ValueError("check example version and files")
    obj = evidence.load((run / "result.json").read_text("utf-8"))
    book = evidence.load((idx / "index.json").read_text("utf-8"))
    expanded = evidence.load((example / "plan.json").read_text("utf-8"))
    typed = sum(len(pin[1]) for pin in expanded["pins"].values() if len(pin) == 2)
    for pin in expanded["pins"].values():
        if len(pin) == 1:
            pin.append(book["units"][str(pin[0])][2].strip())
    full = sum(len(pin[1]) for pin in expanded["pins"].values())
    if review.compile_review(expanded, book) != obj:
        raise ValueError("abbreviated and explicit references disagree")
    print(f"原句全部输入 {full} 字符，短字段引用后输入 {typed} 字符。逐字段复算一致，仍须读原文。")
    matrix = obj["comparison"]
    print("合成示例 | 合并命中只问各项有无出处。单篇核对另查同一记录能否同时满足。")
    priority = set()
    print("主张 | 移除纳入记录 | 合并各项均有命中 | 有单篇同时匹配 | 覆盖类型 | 最小差异组合")
    for cid, claim in obj["claims"].items():
        priority.update((r, axis) for r, cells in claim["changes_if_unknown"].items() for axis in cells)
        for removed in [None, *matrix]:
            left = {k: row for k, row in matrix.items() if k != removed}
            target = "".join(claim["axes"])
            pooled = all(any(x["match"][a] == "=" for x in left.values()) for a in target)
            result = review.project(left, obj["axes"], target)
            print(cid, removed or "无", pooled, bool(result["witnesses"]),
                  result["coverage"], result["minimal_differences"], sep=" | ")
    print("最先复核", sorted(priority), "，全部比较格", len(matrix) * len(obj["axes"]))
    print("建议", obj["decision"])
    print("原句与判断并排见", run / "audit.md")
    print("程序耗时（不含进程启动及人工编码）", round(perf_counter() - started, 4), "s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_dir", type=Path)
    try:
        demo(parser.parse_args().new_dir)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
