"""Read a local Word job without modifying it. Offsets count Unicode code points."""
import hashlib
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
STRICT = b"http://purl.oclc.org/ooxml/wordprocessingml/main"
ERRORS = (OSError, BadZipFile, KeyError, ValueError, ET.ParseError, RuntimeError)


def quote(x):
    return json.dumps(x, ensure_ascii=False)


def material(path):
    path = Path(path)
    if path.suffix.lower() == ".docx":
        return "", path, ""
    if path.suffix.lower() != ".json":
        raise ValueError("请指定工单 JSON 或 .docx 原稿")
    job = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(job, dict):
        raise ValueError("工单应为对象，也可直接传入 .docx")
    case = str(job.get("case_id", job.get("id", "")))
    item = job.get("material") or job.get("document") or job.get("docx")
    if isinstance(item, str):
        item = {"path": item}
    if not isinstance(item, dict):
        raise ValueError("请从工单核定唯一原稿，直接传入 .docx")
    name = item.get("path") or item.get("filename")
    if not isinstance(name, str):
        raise ValueError("缺少 material.path，核对工单或直接指定 .docx")
    doc = (path.parent / name).resolve()
    if doc.suffix.lower() != ".docx" or path.parent.resolve() not in doc.parents:
        raise ValueError("仅自动读取工单目录下的 .docx，其他位置须明确指定")
    digest = item.get("sha256", job.get("sha256", ""))
    if not isinstance(digest, str):
        raise ValueError("无法读取工单摘要")
    return case, doc, digest.strip().lower()


def local(node):
    name = node.tag.rsplit("}", 1)[-1]
    if name in ("oMath", "oMathPara", "AlternateContent"):
        return name
    return node.tag.removeprefix(W)


def xml(z, name):
    data = z.read(name)
    return ET.fromstring(data.replace(STRICT, W[1:-1].encode()))


def read(path):
    case, doc, expected = material(path)
    if not doc.is_file():
        raise ValueError(f"{case} 缺少 {doc.name}，无法核定委托、段落与批注")
    digest = hashlib.sha256(doc.read_bytes()).hexdigest()
    if expected and digest != expected:
        raise ValueError(f"{case} {doc.name} SHA-256 不符，实得 {digest}，须先确认版本")
    with ZipFile(doc) as z:
        body = xml(z, "word/document.xml").find(W + "body")
        if body is None:
            raise ValueError("未找到 Word 主文档正文")
        names = z.namelist()
        notes = xml(z, "word/comments.xml") if "word/comments.xml" in names else []
    paras, comments, flags = [], {}, set()
    extras = ("word/header", "word/footer", "word/footnotes", "word/endnotes", "word/numbering")
    if any(n.startswith(extras) for n in names):
        flags.add("另核对应的页眉页脚、脚注尾注或自动编号，正文未展开这些部件")
    for note in notes:
        pieces = ["".join(t.text or "" for t in p.iter(W+"t")) for p in note.iter(W+"p")]
        comments[note.get(W+"id","?")] = {"text": "\n".join(pieces), "anchors": []}

    anchors = {"commentRangeStart":"start", "commentRangeEnd":"end", "commentReference":"ref"}

    def anchor(el, at, pos):
        note = comments.setdefault(el.get(W+"id","?"), {"text": "", "anchors": []})
        note["anchors"].append(f"{anchors[local(el)]}={at}:{pos}")

    def paragraph(p, where, change):
        at = f"P{len(paras)+1:03d}"
        style = p.find(W+"pPr/"+W+"pStyle")
        rec = {"at": at, "where": where, "style": style.get(W+"val","") if style is not None else "",
               "text": "", "marks": []}
        paras.append(rec)
        spans = {}

        def mark(kind, a, b, detail=""):
            last = spans.get(kind)
            if b > a and last and last[2] == a and not detail and not last[3]:
                last[2] = b
            else:
                spans[kind] = [kind, a, b, detail]
                rec["marks"].append(spans[kind])

        def visit(el, kinds=()):
            tag = local(el)
            pos = len(rec["text"])
            key = el.get(W+"id", "?")
            if tag in ("pPr", "rPr", "sdtPr"):
                return
            if tag in ("del", "moveFrom"):
                old = "".join(n.text or "" for n in el.iter() if local(n) in ("t", "delText"))
                mark(tag+"#"+key, pos, pos, old)
                return
            if tag in ("ins", "moveTo"):
                kinds += (tag+"#"+key,)
            if tag in anchors:
                anchor(el, at, pos)
                return
            if tag in ("drawing", "pict", "object", "oMath", "oMathPara", "txbxContent", "AlternateContent"):
                mark("object", pos, pos, tag+" 未展开，回原稿核对")
                return
            if tag in ("footnoteReference", "endnoteReference", "sym", "fldChar", "fldSimple", "hyperlink"):
                mark(tag, pos, pos, key if key != "?" else "核对原域")
            if tag == "r":
                pr = el.find(W+"rPr")
                if pr is not None:
                    for attr in pr:
                        choice = local(attr)
                        val = attr.get(W+"val","")
                        if choice == "highlight" and val != "none":
                            kinds += ("highlight:"+val,)
                        elif choice == "shd" and attr.get(W+"fill","").upper() in ("FFFF00", "FFFF99"):
                            kinds += ("shade:"+attr.get(W+"fill"),)
                        elif choice == "vertAlign" and val != "baseline":
                            kinds += (val,)
                        elif choice in ("i","b","u","strike","vanish") and val not in ("0","false","none","off"):
                            kinds += (choice,)
            special = {"tab":"\t", "br":"\n", "cr":"\n", "noBreakHyphen":"‑", "softHyphen":"\u00ad"}
            if tag == "t" or tag in special:
                rec["text"] += (el.text or "") if tag == "t" else special[tag]
                for k in kinds:
                    mark(k, pos, len(rec["text"]))
                return
            for child in el:
                visit(child, kinds)

        for child in p:
            visit(child, change)
        for prop in p.findall(W+"pPr/"+W+"rPr/*"):
            if local(prop) in ("ins","del","moveTo","moveFrom"):
                end = len(rec["text"])
                mark("paragraph-change", end, end, local(prop)+" 段落标记修订，核对分段")

    tables = 0

    def walk(el, where="", change=()):
        nonlocal tables
        tag = local(el)
        if tag == "p":
            paragraph(el, where, change)
            return
        if tag in anchors:
            flags.add("段外批注按段界定位，回原件核查两端")
            if tag == "commentRangeStart" or not paras:
                anchor(el, f"P{len(paras)+1:03d}", 0)
            else:
                anchor(el, paras[-1]["at"], len(paras[-1]["text"]))
            return
        if tag in ("AlternateContent", "oMath", "oMathPara", "altChunk"):
            flags.add(f"段位 {len(paras)} 之后的 {tag} 未展开，请核对原稿")
            return
        if tag == "tbl":
            tables += 1
            where += f"T{tables}/"
        if tag in ("ins", "del", "moveFrom", "moveTo"):
            change += (tag+"#"+el.get(W+"id","?"),)
            flags.add("存在整块修订，保留两版位置，采用范围须回原稿确认")
        counts = {"tr":0, "tc":0}
        for child in el:
            t = local(child)
            coord = where
            if t in counts:
                counts[t] += 1
                coord += ("R" if t == "tr" else "C")+str(counts[t])+"/"
            walk(child, coord, change)

    walk(body)
    if not paras:
        raise ValueError("未读到段落，请检查原件")
    if any(not c["text"] or not c["anchors"] for c in comments.values()):
        flags.add("存在无锚点或空正文的批注，勿猜测对应关系")
    return {"case_id": case, "file": doc.name, "sha256": digest, "paragraphs": paras,
            "comments": comments, "notice": sorted(flags)}


def show(doc):
    print(doc["case_id"], doc["file"], "sha256="+doc["sha256"])
    for warning in doc["notice"]:
        print("!", warning)
    for p in doc["paragraphs"]:
        print(" ".join(filter(None, [p["at"], p["where"].rstrip("/"), p["style"], quote(p["text"])])))
        for label, a, b, extra in p["marks"]:
            print(f"  {label}[{a}:{b}]", quote(extra or p["text"][a:b]))
    for key, c in doc["comments"].items():
        print("#"+key, *c["anchors"], quote(c["text"]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法 python -B -X utf8 word.py 文件路径（工单 JSON 或 DOCX）")
    try:
        show(read(sys.argv[1]))
    except ERRORS as e:
        sys.exit("无法核定原稿："+str(e))
