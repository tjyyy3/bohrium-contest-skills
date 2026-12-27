"""Build a synthetic Word exercise in a fresh directory. No model or network."""
import hashlib
import json
from pathlib import Path
import sys
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZipInfo

from check import audit, compare
from word import read, show

FIRST = "两轮测量均使用同一块灰板。"
CITATION = "文献[6]建议复测边缘照度。"
SCOPE = "D1=P004,D2=P005,D3=P006"
LOCKS = ["D1", "D2=在暗箱内", "D3="+CITATION]
OBSERVED = "在暗箱内，灯距从 20 cm 增至 40 cm 时，中心照度"
ORIGINAL = OBSERVED+"呈现出从 92 lx 降至 31 lx 的下降趋势。这一现象在一定程度上提示，中心照度的变化可能与灯距有关，但尚不能据此确定因果关系。"
UNSAFE = "在暗箱内，将灯距从 20 cm 增至 40 cm 会使中心照度从 92 lx 降至 31 lx。"
EDIT = OBSERVED+"从 92 lx 降至 31 lx。灯距与中心照度可能相关，但尚不能据此确定因果关系。"
PLAN = CITATION+"本组拟分别对中心照度和边缘照度进行复测，并对后者增加一个测点。目前尚未开始复测。"
CLEAR = CITATION+"本组计划复测中心照度和边缘照度，并在边缘增设一个测点。复测尚未开始。"


def make_word(path):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    package = "http://schemas.openxmlformats.org/package/2006"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"

    def run(t, prop=""):
        properties = "<w:rPr>"+prop+"</w:rPr>" if prop else ""
        return f'<w:r>{properties}<w:t xml:space="preserve">{escape(t)}</w:t></w:r>'

    def para(content):
        return "<w:p>"+content+"</w:p>"

    def target(key, text, span, i):
        a, b = text.split(span)
        return para(run("【"+key+"】"+a)+f'<w:commentRangeStart w:id="{i}"/>'+
                    run(span, '<w:highlight w:val="yellow"/>')+f'<w:commentRangeEnd w:id="{i}"/>'+
                    f'<w:r><w:commentReference w:id="{i}"/></w:r>'+run(b))

    body = para(run("虚构的测光札记。[6] 仅作引文标记。按表格和批注处理 D1–D3，方头括号内为定位号。"))
    body += '<w:tbl><w:tblGrid><w:gridCol w:w="1200"/><w:gridCol w:w="5400"/></w:tblGrid><w:tr>'
    for value in ("D1", "原样保留。另两段的数字、单位与引文句锁定。"):
        body += "<w:tc>"+para(run(value))+"</w:tc>"
    body += "</w:tr></w:tbl>"
    body += para(run("【D1】")+run(FIRST, "<w:b/>"))
    body += target("D2", ORIGINAL, "呈现出从 92 lx 降至 31 lx 的下降趋势", 1)
    body += target("D3", PLAN, "后者", 2)
    body += para(run("测点布置见下节。"))
    notes = ["去掉趋势重报，保留推断边界。", "明确测点加在哪里。不要扩大文献建议。"]
    comments = "".join(f'<w:comment w:id="{i}" w:author="Demo">{para(run(t))}</w:comment>'
                       for i,t in enumerate(notes, 1))
    kinds = {"document":"document.main", "comments":"comments"}
    types = "".join(f'<Override PartName="/word/{k}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{v}+xml"/>' for k,v in kinds.items())

    def link(kind, name):
        return f'<Relationships xmlns="{package}/relationships"><Relationship Id="rId1" Type="{rel+kind}" Target="{name}"/></Relationships>'

    parts = {
        "[Content_Types].xml": f'<Types xmlns="{package}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{types}</Types>',
        "_rels/.rels": link("officeDocument", "word/document.xml"),
        "word/document.xml": f'<w:document xmlns:w="{ns}"><w:body>{body}<w:sectPr/></w:body></w:document>',
        "word/_rels/document.xml.rels": link("comments", "comments.xml"),
        "word/comments.xml": f'<w:comments xmlns:w="{ns}">{comments}</w:comments>'
    }
    with ZipFile(path, "x") as z:
        for name, value in parts.items():
            z.writestr(ZipInfo(name), value.encode("utf-8"))


def example(key, at, text, why, pairs):
    return dict(id=key, at=at, prefix="【"+key+"】", action="keep" if key=="D1" else "edit",
                replacement=text, reason=why, checklist=[
                    dict(before=before, after=after, check=note) for before, after, note in pairs])


def main(folder):
    folder.mkdir()
    path = folder/"lamp.docx"
    make_word(path)
    job = dict(case_id="lamp", material=dict(path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    ticket = folder/"input.json"
    ticket.write_text(json.dumps(job, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    doc = read(ticket)
    show(doc)
    rows = [
        example("D1","P004",FIRST,"表格要求照录。两轮共用一块灰板，含义清楚。",[
            (FIRST,FIRST,"已逐字核对。仍指同一块灰板，原稿加粗。")]),
        example("D2","P005",EDIT,"批注 1 指出重复。用起止值报告下降，另句交代解释限度。",[
            ("在暗箱内，灯距从 20 cm 增至 40 cm","在暗箱内，灯距从 20 cm 增至 40 cm","暗箱条件相同，灯距由近及远。"),
            ("从 92 lx 降至 31 lx","从 92 lx 降至 31 lx","中心照度从高到低，读数与单位未变。"),
            ("可能与灯距有关，但尚不能据此确定因果关系","可能相关，但尚不能据此确定因果关系","可能相关，未断定因果。")]),
        example("D3","P006",CLEAR,"按批注 2 将“后者”落实为边缘，将文献建议与本组安排分开。",[
            (CITATION,CITATION,"已逐字核对，引文仅支持复测边缘照度。"),
            ("拟分别对中心照度和边缘照度进行复测，并对后者增加一个测点","计划复测中心照度和边缘照度，并在边缘增设一个测点","两项均拟复测，只在边缘增加一点。"),
            ("尚未开始复测","复测尚未开始","复测未开始。")])
    ]
    evidence = dict(source=path.name, sha256=doc["sha256"], scope=SCOPE,
                    run=f"示例 1.0，Python {sys.version.split()[0]}。读取表格、批注 1 和 2，执行字符核对，无模型调用或随机抽样。")
    draft = dict(case_id="lamp", result=rows, evidence=evidence, status="成功", uncertainties=[])
    errors, alerts = audit(doc, draft, SCOPE, LOCKS)
    if errors:
        sys.exit(str(errors))
    for message in alerts:
        print("复核", message)
    (folder/"draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print("\n不采用", UNSAFE, "\n“会使”把可能相关说成了因果。程序提示", compare(ORIGINAL,UNSAFE))
    for item in rows:
        print("\n",item["id"],item["replacement"],"\n",item["reason"])
    print("\n示例核对完成。请打开 draft.json 查看各项原改摘录，再试换掉一个数值。")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("python -B -X utf8 demo.py 新目录")
    try:
        main(Path(sys.argv[1]))
    except FileExistsError:
        sys.exit("为保留已有文件，请指定一个新目录")
