"""Build two invented Word reports, recover their evidence, and run a controlled comparison."""
import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZipInfo

from context import finish, start
from source import digest, encoded, prepare, write

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
GROUP = ["第一，", "第二，", "第三，"]


def run(s, lit=False):
    style = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if lit else ""
    return "<w:r>" + style + "<w:t>" + escape(s) + "</w:t></w:r>"


def pin(i, phrase):
    return (f'<w:commentRangeStart w:id="{i}"/>' + run(phrase[:1], True) + run(phrase[1:], True)
            + f'<w:commentRangeEnd w:id="{i}"/><w:r><w:commentReference w:id="{i}"/></w:r>')


def make_docx(path, pairs):
    def p(s):
        return "<w:p>" + s + "</w:p>"

    def rel(kind, name):
        return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="r1" Type="{REL}{kind}" Target="{name}"/></Relationships>')

    body = p(run("光点检测简报（合成）")) + p(run("只复核黄色片段。指标重要性只按本期验收权重比较。数值和工序号原样保留。"))
    body += '<w:tbl><w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="6000"/></w:tblGrid>'
    for stage, (a, b) in zip(["甲期", "乙期"], pairs):
        body += "<w:tr><w:tc>" + p(run(stage)) + "</w:tc><w:tc>"
        body += p(run(f"误报率权重{a}%，漏报率权重{b}%")) + "</w:tc></w:tr>"
    body += "</w:tbl>"
    for i, stage in enumerate(["甲期", "乙期"], 1):
        body += p(run(stage)) + p(run("误报率为4%。") + pin(i, "更重要的是") + run("，漏报率为2%。"))
    body += p(run("复核流程。") + pin(3, GROUP[0]) + run("导出帧号。") +
              run(GROUP[1], True) + run("按帧号配对。") + run(GROUP[2], True) + run("统计未配对帧。"))
    body += p(run("第二步缺帧号时返回第一步，第三步须等配对完成。"))
    comments = "".join(f'<w:comment w:author="示例" w:id="{i}">' + p(run(f"LAB-{i}")) +
                       "</w:comment>" for i in range(1, 4))
    prefix = "application/vnd.openxmlformats-officedocument."
    entries = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{prefix}wordprocessingml.document.main+xml"/>'
            f'<Override PartName="/word/comments.xml" ContentType="{prefix}wordprocessingml.comments+xml"/></Types>',
        "_rels/.rels": rel("officeDocument", "word/document.xml"),
        "word/_rels/document.xml.rels": rel("comments", "comments.xml"),
        "word/document.xml": f'<w:document xmlns:w="{NS}"><w:body>{body}<w:sectPr/></w:body></w:document>',
        "word/comments.xml": f'<w:comments xmlns:w="{NS}">{comments}</w:comments>'
    }
    with ZipFile(path, "w") as z:
        for name, xml in entries.items():
            z.writestr(ZipInfo(name), xml.encode("utf-8"))


def observations(src, notes):
    """Demonstration only. One author-defined numeric criterion and one documented reading."""
    text = src["blocks"]
    notes.update(checked=True, scope=[["p2", text["p2"]]], retain=["LAB-3"])
    for item in notes["items"]:
        ref, phrase = item["anchor"][0]
        if phrase == GROUP[0]:
            item.update(feature="同段序数", finding="必要",
                        function="依次建立帧号、配对和统计的输入依赖，支持步骤间回指。",
                        basis=[["p11", "导出帧号"], ["p11", "按帧号配对"], ["p11", "统计未配对帧"],
                               ["p12", "第二步缺帧号时返回第一步，第三步须等配对完成"]],
                        why="去掉序号后，缺号时回退的起点和终点失去明确指代。",
                        readability="工序号使回退路径可定位。", precision="统计量依赖配对结果，步骤不可交换。",
                        protect="三处编号、导出到统计的依赖和异常回退路径")
            continue
        # Locate the current phase heading and join it to its own table row.
        head = "p" + str(int(ref[1:]) - 1)
        stage = text[head]
        label, = [k for k in text if text[k] == stage and src["marks"][k]["where"].startswith("表")]
        cell = "p" + str(int(label[1:]) + 1)
        a, b = map(int, re.fullmatch(r"误报率权重(\d+)%，漏报率权重(\d+)%", text[cell]).groups())
        if a + b != 100:
            raise ValueError("权重和异常")
        higher = b > a
        item.update(feature="比较式强调", finding="必要" if higher else "越界", focus=[] if higher else [phrase],
                    basis=[[head, stage], [label, stage], [cell, text[cell]], [ref, "误报率为4%"],
                           [ref, "漏报率为2%"], ["p2", "只按本期验收权重比较"]],
                    function=f"把{stage}漏报率置于误报率之前，提示验收优先级。",
                    why=f"{stage}漏报权重{b}%，误报权重{a}%。" + (
                        "删去强调会隐去漏报率虽低却更影响验收的关系。" if higher else
                        "漏报权重没有更高，该强调引入了无依据的排序。"),
                    readability="说明低百分比为何更受关注。" if higher else "使读者误把后一项当作首要指标。",
                    precision="排序与该期权重一致。" if higher else "人为提高漏报率的决策权重。",
                    protect=f"{stage}两项实测率、名称和验收权重")


def example(dest, pairs):
    dest.mkdir(parents=True, exist_ok=False)
    doc = dest / "report.docx"
    make_docx(doc, pairs)
    spec = {"case_id": "LAB", "genre": "检测简报", "candidate_count": 3,
            "material": {"path": doc.name, "sha256": digest(doc.read_bytes())},
            "candidate_groups": [{"id": "LAB-3", "paragraph_anchor": "复核流程", "members": GROUP,
                                  "label_on": "first_member"}]}
    path = dest / "input.json"
    write(path, encoded(spec))
    if start(path, dest):
        raise ValueError("示例提取失败")
    notes = json.loads((dest / "notes.json").read_text(encoding="utf-8"))
    src = prepare(path, {})
    observations(src, notes)
    write(dest / "observations.json", encoded(notes))
    out = dest / "result.json"
    finish(path, dest / "observations.json", out)
    result = json.loads(out.read_text(encoding="utf-8"))["result"]
    for row in result:
        print(row["id"], row["verdict"], row["reason"])
    return [r["verdict"] for r in result]


def compare(root, weights):
    rows, groups = [], []
    for name, pairs in [("original", weights), ("swapped", weights[::-1])]:
        verdicts = example(root / name, pairs)
        for i, (a, b) in enumerate(pairs):
            rows.append({"case": name, "id": "LAB-" + str(i + 1),
                         "false_alarm_weight": a, "miss_weight": b,
                         "priority_supported": b > 50, "verdict": verdicts[i]})
        groups.append(verdicts[2])
    keep = [r for r in rows if r["priority_supported"]]
    change = [r for r in rows if not r["priority_supported"]]
    fp = sum(r["verdict"] == "应修改" for r in keep)
    fn = sum(r["verdict"] == "应保留" for r in change)
    write(root / "comparison.json", encoded({
        "criterion": "合成材料中两权重之和为100，只有漏报权重大于一半才有排序依据。",
        "rows": rows, "false_positive": fp, "keep_n": len(keep),
        "false_negative": fn, "revise_n": len(change),
        "revise_all_control": {"false_positive": len(keep), "false_negative": 0},
        "manual_group_separate": groups
    }))
    if fp or fn or groups != ["应保留", "应保留"]:
        sys.exit("对照不符，检查 comparison.json")
    print("权重关系已复核，方法组不变。合成对照见 comparison.json。")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 4):
        sys.exit("python -B demo.py NEW_DIR [A B]")
    values = sys.argv[2:] or ["50", "80"]
    if any(not s.isascii() or not s.isdecimal() or len(s) > 3 or int(s) > 100 for s in values):
        sys.exit("请输入两个 0 至 100 的整数作为甲、乙期漏报率权重")
    root = Path(sys.argv[1])
    if root.exists():
        sys.exit("请给演示指定一个不存在的新目录")
    compare(root, [(100 - int(s), int(s)) for s in values])
