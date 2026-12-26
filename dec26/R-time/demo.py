"""Synthetic excerpts only. Run python -B -X utf8 demo.py in this directory."""
from collections import Counter

from years import audit

# 合成原始条目。ref 为材料定位，paper 是两处索引可核对的同一论文号。
rows = [
    dict(ref="a", paper="A", web="2021-06", issue=2021,
         text="【方法】仅在室内实验池测试，浊度计用清水参照扣除零漂，称零点回调。"),
    dict(ref="b", paper="B", web="2022-08", issue=2022,
         text="【结果】淡水河现场七天，浊度计以清水扣零漂（基线复位），误差 MAE 从 4 降至 2 NTU。"),
    dict(ref="c", paper="C", web="2023-12-03", issue=2024,
         text="【表2】淡水河现场七天，清水扣零漂后浊度 MAE 从 4 升至 5 NTU。"),
    dict(ref="c2", paper="C", web="2023-12", issue=2024,
         text="【索引】论文 C 的再收录，题名为河道浊度基线复位。"),
    dict(ref="d", paper="D", web="2023-07", issue=None,
         text="【摘要】原位浊度仪以电路复位校正漂移，未注明试验场地和盐度。"),
    dict(ref="e", paper="E", web=None, issue=2023,
         text="【方法】高盐水槽内完成浊度漂移校正，尚待现场验证。"),
    dict(ref="f", paper="F", web="2023-03", issue=2023,
         text="【摘要】高盐滩涂现场测盐度，未研究浊度或漂移校正。"),
]


def run():
    kept = [r for r in rows if r["paper"] != "F"]  # 非浊度校正
    field = {"A": False, "B": True, "C": True, "E": False}  # D 场地不明
    result = audit(kept, (2021, 2023), key="ref", date="web", unit="paper",
                   alt="issue", topic=lambda r: field.get(r["paper"]))
    raw = Counter(r["web"][:4] for r in kept if r["web"])
    main, pair = result["main"], result["paired"]
    print("合成示例 | 在线年，现场验证为主题")
    for y, row in main["annual"].items():
        links = " ".join(w + "(" + ",".join(result["records"][w]) + ")" for w in row["works"])
        print(y, "逐行", raw[str(y)], "工作", row["n"], links,
              "确认", row["hit"], "待定", row["unsure"], "占比范围", row.get("share_bounds"))
    print("未定在线年", list(result["unresolved"]), "卷期缺失记录", pair["missing_alt"])
    print("末年减首年", main["last_minus_first"], "删首年一项", main["omit_first_work"],
          "删末年一项", main["omit_last_work"])
    for label, table in [("配对在线年", pair["main"]), ("配对卷期年", pair["alt"])]:
        print(label, {y: row["works"] for y, row in table["annual"].items()})
    print("双日期可比", pair["n"], "项，在线差与卷期差",
          pair["main"]["last_minus_first"], pair["alt"]["last_minus_first"], "迁年", pair["moved"])
    return result


if __name__ == "__main__":
    run()
