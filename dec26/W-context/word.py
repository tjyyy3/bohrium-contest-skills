"""Index the main Word story and native comments. No Office or network."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET


def word_blocks(data):
    with ZipFile(BytesIO(data)) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        comments = ET.fromstring(z.read("word/comments.xml")) if "word/comments.xml" in z.namelist() else []
    w = root.tag.split("}")[0] + "}"
    body = root.find(w + "body")
    if body is None:
        raise ValueError("Word 缺少正文")
    blocks, marks, messages, spans = {}, {}, [], {}
    tables = 0

    def block(node, place):
        ref = "p" + str(len(blocks) + 1)
        chars, yellow, pins = [], [], []
        special = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "\u2011", "softHyphen": "\u00ad"}

        def walk(elem, lit=False):
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag in ("del", "moveFrom", "pPr", "rPr", "instrText"):
                return
            if tag in ("drawing", "pict", "object", "AlternateContent", "oMath", "oMathPara", "sym"):
                messages.append(ref + " 有非正文对象，须核实是否影响语境")
                return
            if tag in ("commentRangeStart", "commentRangeEnd", "commentReference"):
                cid = "m" + elem.get(w + "id", "?")
                pin = [ref, len(chars)]
                if tag == "commentRangeStart":
                    spans[cid] = [pin]
                elif tag == "commentRangeEnd":
                    spans.setdefault(cid, []).append(pin)
                else:
                    spans.setdefault(cid, [pin])
                pins.append(cid)
                return
            if tag == "r":
                prop = elem.find(w + "rPr/" + w + "highlight")
                lit = prop is not None and prop.get(w + "val") == "yellow"
            if tag == "t" or tag in special:
                chunk = (elem.text or "") if tag == "t" else special[tag]
                start = len(chars)
                chars.extend(chunk)
                if lit and chunk:
                    if yellow and yellow[-1][1] == start:
                        yellow[-1][1] = len(chars)
                    else:
                        yellow.append([start, len(chars)])
                return
            for child in elem:
                walk(child, lit)

        walk(node)
        blocks[ref] = "".join(chars)
        marks[ref] = {"where": place, "yellow": yellow, "pins": list(dict.fromkeys(pins))}

    def story(node, place="正文"):
        nonlocal tables
        if node.tag == w + "p":
            block(node, place)
        elif node.tag == w + "tbl":
            tables += 1
            tid = tables
            for i, row in enumerate(node.findall(w + "tr"), 1):
                for j, cell in enumerate(row.findall(w + "tc"), 1):
                    story(cell, f"表{tid}行{i}格{j}")
        elif node.tag not in (w + "del", w + "moveFrom"):
            for child in node:
                story(child, place)

    story(body)
    for comment in comments:
        if comment.tag != w + "comment":
            continue
        cid = "m" + comment.get(w + "id", "?")
        if cid in blocks:
            raise ValueError("重复批注编号 " + cid)
        blocks[cid] = "\n".join("".join(t.text or "" for t in p.iter(w + "t"))
                                 for p in comment.iter(w + "p"))
        bounds = spans.get(cid, [])
        pos = "→".join(f"{p}@{off}" for p, off in bounds) or "未定位"
        marks[cid] = {"where": "批注 " + pos, "yellow": [], "pins": [], "range": bounds}
        if not bounds:
            messages.append(cid + " 无定位范围")
    for cid in spans.keys() - blocks.keys():
        messages.append(cid + " 缺批注正文")
    return blocks, marks, list(dict.fromkeys(messages))
