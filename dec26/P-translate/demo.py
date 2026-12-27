"""A read-only, synthetic demonstration. No translation service and no model."""
from collections import Counter
from pathlib import Path

from review import blocks, describe, inspect, pair, source_blocks, terms
from signals import facts

EXAMPLE = Path(__file__).resolve().parent / "example"


def paragraph_inventory(source, target):
    # Same extractor on both sides; ignore order and sentence boundaries.
    def inventory(text):
        return {key: Counter(items) for key, items in facts(text).items()}
    return {"盘点差异"} if inventory(source) != inventory(target) else set()


def sentence_review(source, target):
    item = lambda text: {1: {"loc": "L1", "text": text}}
    return {a["check"] for a in inspect(item(source), item(target), [])[0]["alerts"]}


def compare_methods():
    pairs = [line.split("\t") for line in (EXAMPLE / "pairs.tsv").read_text(encoding="utf-8").splitlines()]
    print(f"\n{len(pairs)} 组原创句对，比较有无新增提示类别。仅衡量规则对这些改动的反应。")
    for name, check in [("按段无序盘点", paragraph_inventory), ("逐句回读提示", sentence_review)]:
        clean, missed = [], []
        for code, src, reference, changed in pairs:
            base = check(src, reference)
            if base:
                clean.append(code)
            if not (check(src, changed) - base):
                missed.append(code)
        print(f"{name}　参考稿有提示 {len(clean)}，改动后新增提示 {len(pairs)-len(missed)}/{len(pairs)}")
        print("  参考稿触发项", ", ".join(clean) or "无")
        print("  无新增项", ", ".join(missed) or "无")


def main():
    source = source_blocks(blocks(str(EXAMPLE / "source.txt")), set())
    glossary = terms(EXAMPLE / "terms.tsv", source)
    for name in ("draft", "revised"):
        target = pair(source, blocks(str(EXAMPLE / (name + ".txt"))))
        rows = inspect(source, target, glossary)
        alerts = [a for row in rows for a in row["alerts"]]
        print(f"\n原创示例 {name}　{len(rows)} 段，{len(alerts)} 条提示，{len({a['at'] for a in alerts})} 处")
        for a in alerts:
            print(describe(a))
        # Show the actual wording of the claim, including its antecedent.
        for row in rows[2:4]:
            print(row["id"], row["source"]["text"])
            print("  ", row["draft"]["text"])
    compare_methods()
    print("\n人工回查：逐处纠错和未决指代见 example/walkthrough.md。")


if __name__ == "__main__":
    main()
