"""Run the synthetic review and compare two ways of checking a quotation."""
import argparse
import json
from pathlib import Path
import re

import pins


def demo(work):
    src = Path(__file__).resolve().parent / "example"
    paper = src / "draft.md"
    idx = work / "idx"
    if pins.index(idx, [str(paper)]):
        raise SystemExit("示例材料不完整")
    target = work / "result.json"
    pins.bind(idx, src / "case.json", src / "review.json", target)
    report = json.loads(target.read_bytes())["review"]
    print("\n合成示例 · 以下判断来自示例审稿底稿")
    for issue in report["issues"]:
        print(issue["id"], issue["severity"], issue["claim"])
        print("依据", *issue["evidence"], sep="\n  ")
        print("改法", issue["revision"])
    for item in report["keep"]:
        print("保留", item["reason"])

    # Independent check of the inclusive line/column addresses in this example.
    text = paper.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    refs = json.loads((idx / "pins.json").read_bytes())
    docs = json.loads((idx / "index.json").read_bytes())["docs"]
    cache = {}
    correct = misplaced = global_errors = local_errors = 0
    for ref in refs:
        q = ref["quote"]
        n, a, b = map(int, re.search(r" L(\d+):(\d+)–(\d+)$", ref["location"]).groups())
        if lines[n-1][a-1:b] != q:
            raise SystemExit("回取失败 " + ref["location"])
        for line_no, line in enumerate(lines, 1):
            if not line.strip() or line.startswith("#"):
                continue
            valid = q in line
            correct += int(valid)
            misplaced += int(not valid)
            global_errors += int((q in text) != valid)
            try:
                pins.resolve(f"1.{line_no}|{q}", docs, cache, [], "")
                accepted = True
            except ValueError:
                accepted = False
            local_errors += int(accepted != valid)
    print(f"\n按原坐标回取 {len(refs)} 处。逐行换位对照含 {correct} 个相符位置、{misplaced} 个错位。")
    print(f"与原行是否包含摘录相比，全文查找误判 {global_errors} 次，限定行查找误判 {local_errors} 次。")
    # A literal match can still reverse the meaning of a sentence.
    print("\n再看两个可精确命中但丢掉限定的短串。请回读方括号前后的文字。")
    for q in ("证明因果关系", "提醒能够减少工伤"):
        cut = []
        pins.resolve(f"1.10|{q}", docs, cache, cut, "")
        at = cut[0]
        print(at["before"].split("\n")[-1] + "【" + q + "】" + at["after"].split("\n")[0])
    if not correct or not misplaced or local_errors:
        raise SystemExit("位置自查未通过")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new folder for the example result and its index")
    demo(parser.parse_args().work)
