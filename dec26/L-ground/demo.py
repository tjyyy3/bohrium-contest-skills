"""Offline, fictional teaching example. Creates a NEW directory; never use on case data."""
from pathlib import Path
import sys

import ground
from library import digest, load, save, require


def fixture(folder):
    root = folder / "materials"
    for name in ("rules", "run", "old"):
        (root/name).mkdir(parents=True)
    table = ("specimen,batch,lighting,equilibration (min),liquid concentration (mg/L)\n"
             "Amber strip,Kite,dark,120,240\nAmber strip,Kite,light,30,190\n")
    texts = {
        "rules/current.md": ("# 雾箱操作\n\n琥珀片在暗室中平衡两小时，液相浓度上限为 ≤0.25 mg/mL。\n"
                             "\n本规程未规定储存期。\n"),
        "run/book.csv": table,
        "run/transcript.jsonl": ('{"sheet/α~":{"tag":"Amber strip","batch":"Kite","run":'
                                 '[{"illumination":"dark","hold":"7.2 × 10³ s","strength":"280 μg/mL"}]}}\n'),
        "old/instruction.txt": "琥珀片在暗室停留 90 min。\n",
        "rules/register.txt": ("雾箱规程乙版仅在本库取代甲版，乙版对应 current.md，甲版对应 instruction.txt。\n"
                               "book 和 transcript 描述同一批次的同一测点，未标明校正顺序。\n"),
        "old/book-copy.csv": table,
    }
    for name, text in texts.items():
        (root/name).write_bytes(text.encode())
    active = {"active": True}
    bank = digest(table.encode())
    plan = {
        "folders": [".", "rules", "run", "old"],
        "files": [
            {"path": "rules/current.md", "id": "guide", "version": "乙版", "meta": active},
            {"path": "run/book.csv", "id": "book", "aliases": ["ledger", "paper-log"],
             "meta": active, "sha256": bank, "copy": True},
            {"path": "run/transcript.jsonl", "id": "transcript", "aliases": ["ledger"], "meta": active},
            {"path": "old/instruction.txt", "id": "guide", "version": "甲版", "meta": {"active": False}},
            {"path": "rules/register.txt", "role": "local administration"},
            {"path": "old/book-copy.csv", "id": "archive", "meta": {"active": False}},
            "run/calibration.txt",
            {"path": "run/restricted.txt", "access": "deny"}
        ],
        "links": [{"from": "rules/current.md", "to": "old/instruction.txt",
                   "kind": "local replacement", "basis": {"path": "rules/register.txt",
                   "quote": "雾箱规程乙版仅在本库取代甲版，乙版对应 current.md，甲版对应 instruction.txt。"} }],
        "terms": [["琥珀片", "Amber strip"], ["暗室", "dark"], ["平衡", "equilibration", "hold"],
                  ["液相浓度", "liquid concentration", "strength"]],
        "queries": {
            "duration": "琥珀片在暗室需要平衡多久？",
            "same_conditions": {"all": ["琥珀片", "暗室", "2 h"], "where": {"meta.active": True}},
            "revision": {"q": "取代", "exact": True},
            "reading": {"all": ["Kite", "dark", "液相浓度"]},
            "threshold": "液相浓度上限",
            "storage": "储存期",
            "spectrum": {"any": ["荧光", "fluorescence"]},
        },
    }
    save(folder/"plan.json", plan)
    return root, plan


def answers():
    specimen = {"as": "琥珀片", "quote": "Amber strip"}
    dark = {"as": "暗室", "quote": "dark"}
    return {
        "duration": {
            "state": "supported", "also": ["revision"], "pointer": "/items/duration",
            "claims": [
                {"say": "琥珀片在暗室按现行规程平衡 2 h。",
                 "refs": ["D1.2", {"ref": "D5.1", "quote": "雾箱规程乙版仅在本库取代甲版，乙版对应 current.md，甲版对应 instruction.txt。"}],
                 "when": ["琥珀片", "暗室"]},
                {"say": "甲版的暗室停留时间为 90 min，仅作历史记录。",
                 "refs": ["D4.1", "D5.1"], "when": [{"as": "甲版", "quote": "甲版", "ref": "D5.1"}, "暗室"]},
            ],
        },
        "same_conditions": {
            "state": "search", "pointer": "/items/same_conditions", "selected": ["D1.2", "D2.2", "D3.2"],
            "review": "限现行材料，同物、同暗室、等时长；明室与归档记录排除。",
        },
        "reading": {
            "state": "conflict", "also": ["threshold"], "pointer": "/items/reading",
            "claims": [
                {"say": "台账中，Kite 批琥珀片暗室 2 h 后为 240 mg/L。",
                 "refs": ["D2.2"], "when": ["Kite", specimen, dark]},
                {"say": "转录表中，Kite 批琥珀片暗室 2 h 后为 280 mg/L。",
                 "refs": ["D3.2"], "when": ["Kite", specimen, dark]},
                {"say": "暗室规程要求液相浓度 ≤250 mg/L。",
                 "refs": ["D1.2"], "when": ["暗室"]},
                {"say": "登记说明将两表指向同一测点，未标明校正顺序。",
                 "refs": ["D5.1"], "when": ["同一测点"]},
            ],
            "gap": "两值分处上限两侧，不能据此确认合规，校正表缺失。",
            "next": "补取带原始测点和时间的校正表，核对两次转录来源。",
        },
        "storage": {
            "state": "partial", "pointer": "/items/storage",
            "claims": [{"say": "本规程未规定储存期。", "refs": ["D1.3"], "when": ["本规程"]}],
            "gap": "在本次可查范围无法给出有效期。", "next": "取得受控的稳定性研究。"
        },
        "spectrum": {
            "state": "insufficient", "pointer": "/items/spectrum",
            "gap": "可读材料中未找到支持荧光结论的记录，未查受限文件。",
            "next": "请提供获准核验的原始光谱及采集条件。"
        },
    }


def invoke(*args):
    status = ground.main([str(x) for x in args])
    require(status == 0, f"demo step {args[0]} returned {status}")


def run(folder):
    folder.mkdir()
    root, plan = fixture(folder)
    index, replies = folder/"index.json", folder/"answers.json"
    invoke("find", root, folder/"plan.json", index, "--limit", "3")
    invoke("show", index, "D2.2", "D3.2")
    save(replies, answers())
    invoke("check", root, index, replies, folder/"evidence.json")
    report = load(folder/"evidence.json")
    recovery = [{"id": "return-log", "key": "paper-log", "sha256": plan["files"][1]["sha256"],
                 "to": "copied/ledger.csv"}]
    save(folder/"requests.json", recovery)
    invoke("restore", root, index, folder/"requests.json", folder/"new", folder/"receipt.json")
    require((folder/"new/copied/ledger.csv").read_bytes() == (root/"run/book.csv").read_bytes(),
            "copy mismatch")
    case = {"case_id": "fictional-fog-chamber",
            "output_contract": {"required": ["case_id", "items", "status", "sources", "changes", "limitations"]}}
    result = {"case_id": case["case_id"], "items": report["answers"], "status": "partial",
              "sources": report["files"], "limitations": report["limitations"],
              "changes": load(folder/"receipt.json")["events"]}
    save(folder/"example-case.json", case)
    save(folder/"example-result.json", result)
    invoke("check", root, index, replies, folder/"bound.json",
           "--case", folder/"example-case.json", "--result", folder/"example-result.json")
    print("FICTIONAL DEMO OK | review example-result.json and bound.json")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -B demo.py NEW_DIRECTORY")
    if Path(sys.argv[1]).exists():
        raise SystemExit("Directory exists. Choose a fresh path for the demo.")
    run(Path(sys.argv[1]))
