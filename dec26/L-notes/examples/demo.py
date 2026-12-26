"""Original fictional reading packet. Run once in a new directory."""
import csv
import json
import sys
from pathlib import Path


def make(root):
    root.mkdir(parents=True, exist_ok=False)

    def put(name, data):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8", newline="")

    def obj(name, data):
        put(name, json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    old = ("Pilot • water filters, draft A\nControl delay was 9 ms.\n"
           "Buffer volume was 5 mL.\n\fAppendix A\nControl delay was 9 ms.\n"
           "Filter F7 retained 82% at 4 °C.\n")
    put("papers/v1/pilot.txt", old)
    put("backup/pilot-copy.txt", old)
    put("papers/v2/pilot.txt",
        "Pilot • water filters, revision B\nBuffer volume was 6 mL.\n"
        "Control delay was 9 ms.\n\fCalibration\nControl delay was 9 ms.\n"
        "\fAppendix B\nFilter F7 retained 82% at 4 °C.\n")
    put("other/pilot.txt", "Unrelated run on F7. No filter tests.\n")
    put("web/clip.html", '<h2 id="lab">Log</h2><p>After rain, <mark data-color="blue">check blanks</mark>.</p>\n')
    put("loose.md", "# Notebook\n> Rinse twice.\n- [ ] Verify temperature #protocol\n")
    put("admin.md",
        "P-A = papers/v1/pilot.txt ; P-B = papers/v2/pilot.txt\n"
        "P-B replaces P-A for the internal index only. No publisher claim.\n"
        "Here yellow = recheck. Blue is undefined.\n"
        "Restore missing shelf/pilot.txt from the byte copy of P-A in a new destination only.\n")
    with (root / "marks.tsv").open("w", encoding="utf-8", newline="") as f:
        table = csv.writer(f, delimiter="\t", lineterminator="\n")
        table.writerow(["卡号","卷源","页次","选段","想法","标法","墨色","主题","日期"])
        table.writerows([
            ["N1","P-A","2","Filter F7 retained 82% at 4 °C.","复现实验前查冷藏条件","highlight","yellow","保存|F7","2025-01-03"],
            ["N2","P-A","2","Control delay was 9 ms.","只指附录。","underline","","delay","2025-01-04"],
            ["N3","P-A","1","Buffer volume was 5 mL.","新修订的体积需复核","margin","","volume","2025-01-05"],
            ["N4","pilot.txt","","Control delay was 9 ms.","来源不明","ink","","delay",""],
            ["N5","P-A","1","Filter F7 retained 82% at 4 °C.","页码可能抄错","highlight","","",""],
            ["N6","P-A","2","","82% 是所有温度的表现吗？","comment","","疑问",""]])
    obj("case.json", {"case_id":"tap-water","materials":["papers","backup","web","loose.md","marks.tsv","admin.md","other"],
        "questions":[{"id":"Q1","mark":"N1","question":"冷藏条件在哪一页？能沿用到 B 吗？"},
                     {"id":"Q2","mark":"N3","question":"5 mL 可以直接带入 B 吗？"}],
        "output_contract":{"required":["case_id","status","answers","repair"],
            "properties":{"case_id":{"type":"string"},"status":{"type":"string"},
            "answers":{"type":"array","items":{"type":"object","required":["id","finding","evidence"]}},
            "repair":{"type":"object","required":["destination","sha256","verified"]}}}})
    put("task.md", "Use admin.md to reconcile the selected notes. Answer each question with evidence. Restore the local draft copy under shelf/.\n")


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from notes import execute


def call(*args):
    return execute(list(map(str, args)))


def explain(note):
    src = note["anchor"]
    if src["state"] != "unique":
        return "需核对原位置：" + src["state"]
    hit = src["hits"][0]
    where = f'{src["path"]} 第 {hit["page"]} 页第 {hit["line"]} 行'
    check = note["comparisons"][0]
    if check["state"] == "candidate":
        return f'{where}。{check["path"]} 第 {check["hits"][0]["page"]} 页有唯一同文候选，核对语境再引用。'
    if check.get("candidate_diff"):
        return f'{where}。新版未命中原句，近似行是 “{check["candidate_diff"]["text"]}”，不能照搬。'
    return where + "。需复核：" + check["state"]


def demo(base):
    base.mkdir(parents=True, exist_ok=False)
    root, index = base/"input", base/"index.json"
    make(root)
    order = json.loads((root/"case.json").read_text(encoding="utf-8"))
    print("合成示例 |", order["case_id"])
    print((root/"task.md").read_text(encoding="utf-8").strip())
    summary = call("build", root, index, "--rules", HERE/"rules.json")
    hits = call("find", index, "冷藏", "--source", "P-A", "--tag", "F7")["results"]
    assert len(hits) == 1 and hits[0]["mark"]["id"] == "N1"
    assert summary["duplicate_groups"] == 1
    answers = []
    for question in order["questions"]:
        note, = call("find", index, "--id", question["mark"])["results"]
        quote = note["mark"]["quote"]
        old = call("open", root, index, quote, "--source", note["mark"]["source"],
                   "--page", note["mark"]["page"])["results"][0]
        assert old["hits"] == note["anchor"]["hits"]
        finding = explain(note)
        answers.append({"id": question["id"], "finding": finding, "evidence": note})
        print(question["id"], question["question"], "\n ", quote, "\n ", finding)

    # The comparison uses the same bytes, excluding unresolved sources and empty selections.
    with (root/"marks.tsv").open(encoding="utf-8") as f:
        table = list(csv.DictReader(f, delimiter="\t"))
    pages = (root/"papers/v1/pilot.txt").read_text(encoding="utf-8").split("\f")
    notes = {n["mark"]["id"]: n for n in call("find", index, "--kind", "underline")["results"]}
    record = next(x for x in table if x["卡号"] == "N2")
    first = next(i for i, page in enumerate(pages, 1) if record["选段"] in page)
    fixed = notes["N2"]["anchor"]["hits"][0]["page"]
    assert fixed == int(record["页次"]) and first != fixed
    print(f'N2 | 首次命中 p.{first}，按批注限定 p.{fixed}。新版同句有 {notes["N2"]["comparisons"][0]["matches"]} 处。')
    for key in ("N4", "N5", "N6"):
        note, = call("find", index, "--id", key)["results"]
        print(key, "|", note["anchor"]["state"])
    repair = call("copy", root, index, "backup/pilot-copy.txt", base/"shelf/pilot.txt")
    assert repair["verified"]
    result = {"case_id": order["case_id"], "status": "partial" if summary["issues"] else "complete",
              "answers": answers, "repair": repair, "review": json.loads(index.read_text(encoding="utf-8"))["issues"]}
    path = base/"result.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    lint = call("check", root, path)
    assert lint == {"errors": [], "manual": []}
    assert call("replay", root, index)["verified"]
    print("原件未改 | 恢复哈希一致 | 结构检查、重放通过 |", summary["notes"], "条", summary["issues"], "项待核")
    print(index, path, sep="\n")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit("python -B -X utf8 examples/demo.py NEW_DIR (run without -O)")
    demo(Path(sys.argv[1]))
