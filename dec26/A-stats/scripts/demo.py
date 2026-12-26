"""Offline synthetic demonstration. Run directly with Python 3.10+; no files written."""
from collections import Counter
import csv
from fractions import Fraction as Q
from pathlib import Path
from types import SimpleNamespace as Args

import compare
import evidence
import stats


EX = Path(__file__).resolve().parents[1] / "examples"


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def matches(docs, anchor, quote):
    try:
        evidence.verify_quote(docs, anchor, quote)
        return True
    except ValueError:
        return False


def quote_trial(docs):
    # Single-line quotes from eight distinct source lines. Check each at its
    # own line, at the next selected line, and with one extra invented suffix.
    locs = [f"D1:P1:L{i}" for i in [2, 3, 4, 5]] + [f"D3:P1:L{i}" for i in [3, 4, 6, 8]]
    texts = [evidence.original(*evidence.locate(docs, a))[0] for a in locs]
    require(len(set(texts)) == len(locs) and all(texts), "check source lines")
    counts = [Counter(), Counter()]
    for i, (loc, text) in enumerate(zip(locs, texts)):
        for cited, q, valid in [(loc, text, True), (locs[(i+1) % len(locs)], text, False),
                                (loc, text + " †", False)]:
            # Both methods see the same match vector and have the same search cost.
            hits = {a: matches(docs, a, q) for a in locs}
            for counter, yes in zip(counts, [any(hits.values()), hits[cited]]):
                counter[("T" if valid == yes else "F") + ("P" if yes else "N")] += 1
    for name, counter in zip(["任一候选行", "指定来源行"], counts):
        print(name, " ".join(f"{k}={counter[k]}" for k in ("TP", "TN", "FP", "FN")))
    require(not counts[1]["FP"] and not counts[1]["FN"], "check the locator")


def expanded_contrast(source):
    # Independent route for the tiny demonstration only: expand counts and
    # replicate each cell to equal size. No expansion is used for inference.
    cells = {}
    with source.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            y, n = int(row["发芽数"]), int(row["播种数"])
            cells[row["试验站"], row["种植方案"]] = [1]*y + [0]*(n-y)
    largest = max(map(len, cells.values()))
    require(all(largest % len(cell) == 0 for cell in cells.values()), "demo ratios changed")
    def rate(group, common):
        selected = [v for (site, g), v in cells.items() if group == g]
        values = [x for v in selected for x in (v*(largest//len(v)) if common else v)]
        return Q(sum(values), len(values))
    return [rate("A", mode) - rate("B", mode) for mode in (False, True)]


def main():
    print("合成示例 | 本地功能对照，不衡量 Agent 表现")
    docs = [evidence.extract(EX/name, f"D{i}") for i, name in enumerate(
            ["batches.csv", "brief.json", "note.md"], 1)]
    require(all(d["status"] == "indexed" for d in docs), "cannot read demo material")
    print(evidence.read_json(EX/"brief.json")["task"])
    evidence.show(*evidence.locate(docs, "D3:P1:L8"))
    quote_trial(docs)
    raw = compare.compare(Args(source=EX/"batches.csv", path="", arm="种植方案",
                          a="A", b="B", stratum="试验站", reference="equal", unit=None,
                          events="发芽数", total="播种数", lost=None, disjoint=False,
                          skip_other=False, outcome=None, positive=None, negative=None, missing=[""]))
    crude, std = expanded_contrast(EX/"batches.csv")
    require(float(crude) == raw["crude"]["difference"] and
            float(std) == raw["standardized_difference"], "two calculations disagree")
    print(f"D1:P1:L2-5  A−B 粗差 {float(crude):+.1%}，两站等权差 {float(std):+.1%}。",
          f"逐粒展开复核 {crude}, {std}。")
    print("逐站差", [(s["stratum"], s["difference"]) for s in raw["strata"]])
    print("请核对 D3:P1:L3 的选择机制。方向改变本身不足以判定计算出错或因果效应。")
    for both in [10, 0]:
        gains, losses = 16-both, 10-both
        p = stats.paired(Args(gains=gains, losses=losses))["two_sided_conditional_p"]
        print(f"合成配对示例 n=30，前10后16，假设两次阳性 {both}，新增/转阴 {gains}/{losses}，p={p:.8g}")
    print("仅有前后边际数，原配对 p 待复核。需实际配对转移表。")


if __name__ == "__main__":
    main()
