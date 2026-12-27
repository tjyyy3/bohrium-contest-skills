"""Read explicit local sources without modifying them. UTF-8, Python 3.10+."""
import csv
import json
import math
from pathlib import Path
import posixpath
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def unique_object(entries):
    obj = {}
    for key, value in entries:
        if key in obj:
            raise ValueError("JSON 重复键 " + key)
        obj[key] = value
    return obj


def reject_constant(name):
    raise ValueError("非法 JSON 数字 " + name)


class NumericLiteral(str):
    """Retain decimal precision and trailing zeros when locating JSON evidence."""


def raw_float(token):
    if not math.isfinite(float(token)):
        raise ValueError("数值超出有限浮点范围，需查原始文本")
    return NumericLiteral(token)


def load(path, literal=False):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object,
                      parse_float=raw_float if literal else float, parse_int=NumericLiteral if literal else int,
                      parse_constant=reject_constant)


def pointer(data, key=""):
    if isinstance(data, (dict, list)) and data:
        entries = data.items() if isinstance(data, dict) else enumerate(data)
        for name, value in entries:
            node = str(name).replace("~", "~0").replace("/", "~1")
            yield from pointer(value, key + "/" + node)
    elif isinstance(data, NumericLiteral):
        yield key or "$", str(data)
    else:
        yield key or "$", json.dumps(data, ensure_ascii=False, allow_nan=False)


def docx_rows(path):
    # Only main-body paragraphs/tables in document order. Do not silently merge revisions.
    with ZipFile(path) as doc:
        root = ET.fromstring(doc.read("word/document.xml"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(w + "body")
    if body is None:
        raise ValueError("无法识别 Word 正文，请另行转换")
    if any(el.tag in {w + "ins", w + "del", w + "drawing", w + "fldChar",
                      w + "txbxContent", w + "sdt", w + "footnoteReference"} for el in body.iter()):
        print("注意：有修订、对象、域或附注，正文提取不完整，须核对原件。", file=sys.stderr)

    def words(node):
        return "".join(el.text or "" if el.tag == w + "t" else
                       " " if el.tag in {w + "tab", w + "br", w + "p"} else ""
                       for el in node.iter()).strip()

    para = table = 0
    for node in body:
        if node.tag == w + "p":
            para += 1
            yield f"P{para}", words(node)
        elif node.tag == w + "tbl":
            table += 1
            for row, tr in enumerate(node.findall(w + "tr"), 1):
                yield f"T{table}R{row}", " | ".join(words(tc) for tc in tr.findall(w + "tc"))


def xlsx_rows(path):
    # Keep cell addresses and raw stored values. No formula evaluation or style conversion.
    x = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

    def string(node):
        return "".join(t.text or "" for t in node.iter(x + "t"))

    with ZipFile(path) as doc:
        book = ET.fromstring(doc.read("xl/workbook.xml"))
        targets = {r.get("Id"): r.get("Target") for r in
                   ET.fromstring(doc.read("xl/_rels/workbook.xml.rels"))}
        shared = []
        if "xl/sharedStrings.xml" in doc.namelist():
            shared = [string(s) for s in ET.fromstring(doc.read("xl/sharedStrings.xml"))]
        for i, sheet in enumerate(book.iter(x + "sheet"), 1):
            name = sheet.get("name", "")
            member = posixpath.normpath(posixpath.join("xl", targets[sheet.get(rel)])).lstrip("/")
            data = ET.fromstring(doc.read(member))
            for row in data.iter(x + "row"):
                values = []
                for cell in row.findall(x + "c"):
                    kind = cell.get("t", "n")
                    value = cell.findtext(x + "v", "")
                    if kind == "s":
                        value = shared[int(value)]
                    elif kind == "inlineStr":
                        value = string(cell)
                    if cell.find(x + "f") is not None:
                        value = "公式(缓存待核) " + cell.findtext(x + "f", "") + " → " + value
                    values.append(cell.attrib["r"] + "=" + value)
                yield f"S{i}R{row.attrib['r']}", name + " | " + " | ".join(values)


def pdf_pages(path):
    executable = shutil.which("pdftotext")
    if executable:
        proc = subprocess.run([executable, "-layout", "-enc", "UTF-8", str(path.resolve()), "-"],
                              capture_output=True, timeout=45)
        if proc.returncode == 0:
            pages = proc.stdout.decode("utf-8").split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            if pages:
                if proc.stderr:
                    print("PDF 转换有警告，核对页面渲染。", file=sys.stderr)
                yield from pages
                return
        print("pdftotext 未能提取，尝试 PyMuPDF。", file=sys.stderr)
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("缺少 pdftotext 或 PyMuPDF，需另行读取 PDF 原件") from exc
    with fitz.open(str(path)) as doc:
        for page in doc:
            yield page.get_text(sort=True)


def records(path):
    kind = path.suffix.lower()
    if kind == ".json":
        yield from pointer(load(path, literal=True))
    elif kind in {".csv", ".tsv"}:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.reader(stream, delimiter="," if kind == ".csv" else "\t", strict=True)
            for i, row in enumerate(rows, 1):
                yield "R" + str(i), " | ".join(row)
    elif kind == ".docx":
        yield from docx_rows(path)
    elif kind == ".xlsx":
        print("XLSX 显示存储值，须回查百分比、日期、合并单元格和公式。", file=sys.stderr)
        yield from xlsx_rows(path)
    elif kind == ".pdf":
        for p, page in enumerate(pdf_pages(path), 1):
            if not page.strip():
                print(f"{path.name} p{p} 无文字层，回看页面或 OCR。", file=sys.stderr)
            for line, value in enumerate(page.splitlines(), 1):
                yield f"p{p}L{line}", value
    elif kind in {".txt", ".md", ".tex", ".bib", ".ris", ".jsonl", ".py", ".html", ".rst"}:
        with path.open(encoding="utf-8-sig") as stream:
            for i, line in enumerate(stream, 1):
                yield f"L{i}", line.rstrip("\r\n")
    else:
        raise ValueError("请直接查看图像/原文件或另行转换，此扩展名不作文本解析")


def read_command(args):
    errors = 0
    for path in args.files:
        try:
            seen = shown = 0
            for loc, value in records(path):
                if args.loc and loc != args.loc:
                    continue
                if args.match.casefold() not in value.casefold() or not value.strip():
                    continue
                seen += 1
                if seen <= args.offset:
                    continue
                if shown >= args.limit:
                    print(f"{path.name} 尚有内容，续读 --offset {args.offset + shown}")
                    break
                visible = value.replace("\r", r"\r").replace("\n", r"\n")
                if args.width and len(visible) > args.width:
                    visible = visible[:args.width] + "…[截断，--loc " + loc + " --width 0]"
                print(f"{path.name}#{loc}\t{visible}")
                shown += 1
            if not shown:
                errors += 1
                print(f"{path.name} 没有可显示的匹配行，检查筛选、文件或扫描页。", file=sys.stderr)
        except Exception as exc:
            errors += 1
            print(f"{path.name} 读取失败 {exc}", file=sys.stderr)
    return 2 if errors else 0


def add_read(sub):
    read = sub.add_parser("read", help="从原文件提取带定位的材料")
    read.add_argument("files", type=Path, nargs="+")
    read.add_argument("--match", default="", help="不区分大小写的片段")
    read.add_argument("--loc", help="精确位置，如 P3、R4、/source/title")
    read.add_argument("--offset", type=int, default=0)
    read.add_argument("--limit", type=int, default=60)
    read.add_argument("--width", type=int, default=500, help="每条显示字符数，0 不截断")
    read.set_defaults(run=read_command)
