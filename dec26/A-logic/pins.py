"""Index scientific sources and resolve reviewer-selected spans. Python >= 3.9."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import BadZipFile

VERSION = "1.0"


def strict_object(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate JSON key {k!r}")
        obj[k] = v
    return obj


def invalid_number(s):
    raise ValueError(f"invalid JSON number {s}")


def parse(data):
    return json.loads(data, object_pairs_hook=strict_object, parse_constant=invalid_number)


def write(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())


def pointer(node, path):
    if path and not path.startswith("/"):
        raise ValueError("use #/key or #/list/0/text")
    for part in path.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        node = node[int(key)] if isinstance(node, list) and key.isdecimal() else node[key]
    return node


def pdf_pages(path):
    # Retain every physical page, including scanned or empty pages.
    def poppler():
        if not shutil.which("pdftotext"):
            raise RuntimeError("not installed")
        run = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                             capture_output=True, timeout=60, check=True)
        pages = run.stdout.decode().split("\f")
        if pages and pages[-1] == "":
            pages.pop()
        return pages

    def pymupdf():
        import fitz
        with fitz.open(path) as doc:
            return [page.get_text(sort=True) for page in doc]

    def pypdf():
        from pypdf import PdfReader
        return [page.extract_text() or "" for page in PdfReader(str(path)).pages]

    failures = []
    for reader in (poppler, pymupdf, pypdf):
        try:
            pages = reader()
            if pages:
                return reader.__name__, pages
        except Exception as e:
            failures.append(f"{reader.__name__} {type(e).__name__}")
    raise ValueError("PDF extraction failed (" + ", ".join(failures) + ")")


def extract(spec):
    path, sep, ptr = spec.partition("#")
    path = Path(path).resolve()
    raw = path.read_bytes()
    kind = path.suffix.lower()
    info = {"path": str(path) + sep + ptr, "source": path.name + sep + ptr,
            "sha256": hashlib.sha256(raw).hexdigest()}
    if sep:
        text = pointer(parse(raw.decode("utf-8-sig")), ptr)
        if not isinstance(text, str):
            raise ValueError("pointer must select one string")
        method, pages = "JSON", [text]
    elif kind == ".pdf":
        method, pages = pdf_pages(path)
    elif kind == ".docx":
        from zipfile import ZipFile
        from xml.etree import ElementTree as ET
        with ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paras = ["".join(t.text or "" for t in p.iter(ns+"t")) for p in body.iter(ns+"p")]
        method, pages = "DOCX body paragraphs", ["\n".join(paras)]
    else:
        method, pages = "UTF-8", [raw.decode("utf-8-sig")]
    pages = [p.replace("\r\n", "\n").replace("\r", "\n") for p in pages]
    if any("\x00" in p for p in pages):
        raise ValueError("binary or unsupported encoding")
    info.update(method=method, pages=len(pages), chars=sum(map(len, pages)),
                text_sha256=hashlib.sha256(json.dumps(pages, ensure_ascii=False).encode()).hexdigest(),
                empty_pages=[n for n, pg in enumerate(pages, 1) if not pg.strip()])
    rows = []
    for pg, text in enumerate(pages, 1):
        for line, s in enumerate(text.removesuffix("\n").split("\n"), 1):
            rows.append((pg if kind == ".pdf" else 0, line, s))
    info["rows"] = len(rows)
    return info, rows


def index(work, specs):
    work.mkdir(parents=True, exist_ok=True)
    docs = {}
    limited = False
    with (work/"lines.txt").open("w", encoding="utf-8", newline="\n") as out:
        for n, spec in enumerate(specs, 1):
            try:
                info, rows = extract(spec)
            except (ValueError, KeyError, OSError, IndexError, TypeError, SyntaxError,
                    RuntimeError, BadZipFile) as e:
                print(f"D{n} {spec} unreadable: {e}", file=sys.stderr)
                limited = True
                continue
            docs[str(n)] = info
            print(f"D{n}", info["source"], info["method"], info["pages"], "pages",
                  len(rows), "rows", info["chars"], "chars")
            if info["empty_pages"]:
                print("Check empty pages", info["empty_pages"][:30], "(see index.json)")
                limited = True
            for j, (page, line, s) in enumerate(rows, 1):
                if s.strip():
                    label = (f"p{page} " if page else "") + f"L{line}"
                    out.write(f"D{n}.{j}\t{label}\t{s}\n")
    write(work/"index.json", {"version": VERSION, "limited": limited, "docs": docs})
    return 1 if limited else 0


MARK = re.compile(r"\[\[D(\d+\.\d.*?)\]\](?!\])", re.S)
SPAN = re.compile(r"([1-9]\d*)\.([1-9]\d*)(?:-([1-9]\d*))?(?::(loc|text))?")


def resolve(expr, docs, cache, pins, key):
    spec, sep, fragment = expr.partition("|")
    match = SPAN.fullmatch(spec)
    if not match:
        raise ValueError(f"invalid reference {spec}")
    doc, a, b, mode = match.groups()
    if doc not in docs:
        raise ValueError(f"D{doc} not indexed")
    meta = docs[doc]
    if doc not in cache:
        fresh, rows = extract(meta["path"])
        if fresh != meta:
            raise ValueError(f"D{doc} changed, re-index and review")
        cache[doc] = rows
    rows = cache[doc]
    start, end = int(a)-1, int(b or a)
    if not 0 <= start < end <= len(rows):
        raise ValueError(f"{spec} out of range")
    page, line, _ = rows[start]
    if rows[end-1][0] != page:
        raise ValueError(f"{spec} crosses pages, use two references")
    block = "\n".join(r[2] for r in rows[start:end])
    quote = fragment if sep else block.strip()
    pos = block.find(quote)
    if not quote.strip() or pos < 0:
        raise ValueError(f"{spec} empty or inexact quote")
    if block.find(quote, pos+1) >= 0:
        raise ValueError(f"{spec} ambiguous, lengthen quote or narrow range")

    def coord(i):
        return line + block.count("\n", 0, i), i - block.rfind("\n", 0, i)

    first, col = coord(pos)
    last, final = coord(pos+len(quote)-1)
    place = f"D{doc} " + meta["source"] + (f" p.{page}" if page else "")
    where = f"{place} L{first}:{col}–" + (f"L{last}:" if last != first else "") + str(final)
    # Keep nearby qualifiers for review without changing the requested result fields.
    stop = pos + len(quote)
    left = block[max(0, pos-96):pos]
    right = block[stop:stop+96]
    if len(left) < 96 and start and rows[start-1][0] == page:
        left = (rows[start-1][2][-96:] + "\n" + left)[-96:]
    if len(right) < 96 and end < len(rows) and rows[end][0] == page:
        right = (right + "\n" + rows[end][2][:96])[:96]
    pins.append({"field": key, "ref": "D"+spec, "location": where,
                 "quote": quote, "before": left, "after": right})
    if mode == "loc":
        return where
    if mode == "text":
        return quote
    return f"{where}「{quote}」"


def expand(value, docs, cache, pins, key=""):
    if isinstance(value, str):
        def repl(m):
            try:
                return resolve(m[1], docs, cache, pins, key)
            except ValueError as e:
                raise ValueError(f"{key}: {e}") from e
        if "[[D" not in value:
            return value
        if re.search(r"\[\[D\d+\.", MARK.sub("", value)):
            raise ValueError(f"{key}: incomplete reference")
        return MARK.sub(repl, value)
    if isinstance(value, dict):
        return {k: expand(v, docs, cache, pins, key+"/"+k.replace("~","~0").replace("/","~1"))
                for k,v in value.items()}
    if isinstance(value, list):
        return [expand(v, docs, cache, pins, f"{key}/{i}") for i,v in enumerate(value)]
    return value


def check_fields(case, result):
    if not isinstance(case, dict) or not isinstance(result, dict):
        raise ValueError("case and result must be objects")
    if "case_id" not in result or result["case_id"] in (None, ""):
        raise ValueError("missing case_id")
    if "case_id" in case and (type(case["case_id"]) != type(result["case_id"])
                              or result["case_id"] != case["case_id"]):
        raise ValueError("case_id differs")
    contract = case.get("output_contract")
    if isinstance(contract, str) and contract.lstrip().startswith(("{", "[")):
        try:
            contract = parse(contract)
        except ValueError:
            print("Non-JSON contract, check manually")
    checked, missing = [], []

    def visit(schema, obj, prefix):
        if isinstance(schema, list):
            names = schema
        elif isinstance(schema, dict):
            if isinstance(schema.get("schema"), dict):
                visit(schema["schema"], obj, prefix)
            names = [f for key in ("required", "required_fields")
                     if isinstance(schema.get(key), list) for f in schema[key]]
            fields = schema.get("fields")
            if isinstance(fields, list):
                names.extend(f for f in fields if isinstance(f, dict) and f.get("required") is True)
            elif isinstance(fields, dict):
                names.extend(k for k, v in fields.items() if isinstance(v, dict) and v.get("required") is True)
            props = schema.get("properties")
            if isinstance(props, dict) and isinstance(obj, dict):
                for k, inner in props.items():
                    if k in obj:
                        visit(inner, obj[k], prefix+k+".")
            if isinstance(schema.get("items"), dict) and isinstance(obj, list):
                for i, item in enumerate(obj):
                    visit(schema["items"], item, f"{prefix}{i}.")
        else:
            return
        for name in names:
            if isinstance(name, dict):
                if name.get("required") is False or name.get("optional") is True:
                    continue
                name = name.get("name", name.get("field"))
            if not isinstance(name, str) or not re.fullmatch(r"[\w.-]+", name):
                continue
            checked.append(prefix+name)
            if isinstance(obj, dict) and name in obj:
                continue
            part = obj
            for k in name.split("."):
                if not isinstance(part, dict) or k not in part:
                    missing.append(prefix+name)
                    break
                part = part[k]

    visit(contract, result, "")
    if missing:
        raise ValueError("missing fields: " + ", ".join(missing))
    print("Presence checks:", ", ".join(checked) or "case_id only",
          "| Check remaining contract, types and meaning manually.")


def bind(work, case_path, draft, output):
    idx = parse((work/"index.json").read_bytes())
    pins = []
    result = expand(parse(draft.read_bytes()), idx["docs"], {}, pins)
    check_fields(parse(case_path.read_bytes()), result)
    if idx["limited"]:
        print("Limited index. Account for missing evidence in the result.")
    output.parent.mkdir(parents=True, exist_ok=True)
    write(output, result)
    write(work/"pins.json", pins)
    print(len(pins), "spans resolved. Result:", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    ix = commands.add_parser("index", help="number lines and check readability")
    ix.add_argument("work", type=Path)
    ix.add_argument("sources", nargs="+", help="file or file#/json/pointer")
    br = commands.add_parser("bind", help="expand selected quotes in a case-shaped JSON draft")
    for name in ("work", "case", "draft", "output"):
        br.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.cmd == "index":
        return index(args.work, args.sources)
    bind(args.work, args.case, args.draft, args.output)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, IndexError, OSError, BadZipFile, SyntaxError) as e:
        print(f"pins: {e}", file=sys.stderr)
        sys.exit(2)
