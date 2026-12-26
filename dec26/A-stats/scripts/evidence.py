"""Local source index and literal checks for a methods review. Python 3.10+."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def bad_number(token):
    raise ValueError(f"invalid JSON number: {token}")


def finite_float(token):
    x = float(token)
    if not math.isfinite(x):
        raise ValueError(f"JSON float out of range: {token}")
    return x


def printed_float(token):
    finite_float(token)
    return token


def read_json(path, *, printed=False):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=strict_object, parse_constant=bad_number,
                      parse_float=printed_float if printed else finite_float,
                      parse_int=str if printed else int)


def pointer(value, path=""):
    """One addressable line per scalar or string line. Escape keys per RFC 6901."""
    if isinstance(value, (list, dict)) and value:
        items = enumerate(value) if isinstance(value, list) else value.items()
        for key, child in items:
            key = str(key).replace("~", "~0").replace("/", "~1")
            yield from pointer(child, path + "/" + key)
    else:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        for i, part in enumerate(text.split("\n"), 1):
            yield f"{path}#{i}\t{part.rstrip(chr(13))}"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(262144), b""):
            h.update(block)
    return h.hexdigest()


def pdf_text(path):
    errors = []
    for engine in ("pdftotext", "pypdf", "fitz"):
        try:
            if engine == "pdftotext":
                if not shutil.which(engine):
                    continue
                call = subprocess.run([engine, "-layout", "-enc", "UTF-8", str(path), "-"],
                                      capture_output=True, check=True, timeout=90)
                parts = call.stdout.decode("utf-8").split("\f")
                if parts and not parts[-1].strip():
                    parts.pop()
                if call.stderr.strip():
                    errors.append("pdftotext warning; inspect rendering")
            elif engine == "pypdf":
                from pypdf import PdfReader
                reader = PdfReader(str(path))
                parts = [page.extract_text() or "" for page in reader.pages]
            else:
                import fitz
                with fitz.open(path) as doc:
                    parts = [p.get_text("text", sort=True) for p in doc]
            if parts:
                return engine, parts, errors
            errors.append(engine + ": no page boundaries")
        except Exception as exc:
            errors.append(f"{engine}: {type(exc).__name__}")
    raise ValueError("PDF extraction failed: " + ", ".join(errors))


TEXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".tex", ".jsonl", ".yaml",
        ".yml", ".htm", ".html", ".xml", ".rst", ".log", ".r", ".py", ".bib"}


def extract(path, doc_id):
    entry = {"id": doc_id, "file": str(path.absolute()), "status": "indexed",
             "warnings": [], "pages": []}
    if not path.exists():
        entry["status"] = "missing"
        return entry
    try:
        entry["sha256"] = digest(path)
        suffix = path.suffix.lower()
        if suffix == ".json":
            data = read_json(path, printed=True)
            if isinstance(data, dict):
                entry["keys"] = list(data)
            entry["method"] = "JSON pointer#line"
            parts = ["\n".join(pointer(data))]
        elif suffix == ".pdf":
            engine, parts, warnings = pdf_text(path.absolute())
            entry["method"] = engine
            entry["warnings"].extend(warnings)
        elif suffix in TEXT:
            parts = [path.read_text(encoding="utf-8-sig")]
            if "\0" in parts[0]:
                raise ValueError("unexpected binary content")
            entry["method"] = "text"
        else:
            entry["status"] = "not_indexed"
            entry["warnings"].append("open in a suitable local reader")
            return entry
        for n, part in enumerate(parts, 1):
            if not part.strip():
                entry["warnings"].append(f"P{n}: no readable text")
            elif "\ufffd" in part or (suffix == ".pdf" and len(part.strip()) < 48):
                entry["warnings"].append(f"P{n}: sparse or suspect text, inspect page")
            entry["pages"].append(part.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
        if not any(p.strip() for p in parts):
            entry["status"] = "no_text"
    except Exception as exc:
        entry["status"] = "failed"
        entry["warnings"].append(f"{type(exc).__name__}: {str(exc)[:220]}")
    return entry


def index(args):
    paths = []
    out = Path(args.out).resolve()
    for source in args.sources:
        path = Path(source)
        if path.is_symlink():
            raise ValueError("supply a regular file or directory")
        if path.is_dir():
            if out.is_relative_to(path.resolve()):
                raise ValueError("keep index outside the input directory")
            paths.extend(sorted(p for p in path.rglob("*") if p.is_file() and not p.is_symlink()))
        else:
            paths.append(path)
    if not paths:
        raise ValueError("no source files")
    if out in (p.resolve() for p in paths):
        raise ValueError("index path must differ from source")
    docs = [extract(p, f"D{i}") for i, p in enumerate(dict.fromkeys(paths), 1)]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(docs, ensure_ascii=False), encoding="utf-8")
    for d in docs:
        print(d["id"], d["file"], d["status"], d.get("method", ""),
              len(d["pages"]), "pages", d.get("sha256", "")[:12],
              ("keys=" + str(d["keys"][:30])) if "keys" in d else "",
              *d["warnings"][:12])
    return int(any(d["status"] != "indexed" for d in docs))


def original(doc, page, start, stop):
    lines = doc["pages"][page-1]
    return [s.partition("\t")[2] if doc["method"].startswith("JSON") else s
            for s in lines[start-1:stop]]


LOC = re.compile(r"(D[1-9]\d*):P([1-9]\d*):L([1-9]\d*)(?:-(?:L)?([1-9]\d*))?")


def locate(docs, anchor):
    match = LOC.fullmatch(anchor)
    if not match:
        raise ValueError("expected D1:P1:L2 or D1:P1:L2-4")
    key, page, a, b = match.groups()
    p, first, last = int(page), int(a), int(b or a)
    doc = next((d for d in docs if d["id"] == key), None)
    if not doc or p > len(doc["pages"]) or not (first <= last <= len(doc["pages"][p-1])):
        raise ValueError("out of range: " + anchor)
    return doc, p, first, last


def show(doc, p, a, b, target=None, width=0):
    for n, text in enumerate(doc["pages"][p-1][a-1:b], a):
        if width and len(text) > width:
            hit = text.casefold().find(target.casefold())
            if hit < 0:
                token = next(iter(target.split()), "")
                hit = text.casefold().find(token[:12].casefold())
            start = min(len(text)-width, max(0, hit-width//3))
            text = f"[chars {start+1}-{start+width} of {len(text)}] " + text[start:start+width]
        print(f'{doc["id"]}:P{p}:L{n}\t{text}')


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def find(args):
    docs = read_json(args.index)
    missing = False
    for term in args.terms:
        needle = compact(term).casefold()
        if not needle:
            raise ValueError("empty term")
        print("----", term)
        hits = 0
        for doc in docs:
            if args.doc and args.doc != doc["id"]:
                continue
            for p, page in enumerate(doc["pages"], 1):
                if hits >= args.limit:
                    break
                values = original(doc, p, 1, len(page))
                words = [compact(s).casefold() for s in values]
                for i, word in enumerate(words):
                    if hits >= args.limit:
                        break
                    if not word:
                        continue
                    end = i + 1
                    if needle not in word:
                        key = None
                        if doc["method"].startswith("JSON"):
                            key = page[i].partition("\t")[0].rsplit("#", 1)[0]
                        combined = word
                        while end < min(len(page), i+4) and needle not in combined:
                            if key is not None and page[end].partition("\t")[0].rsplit("#", 1)[0] != key:
                                break
                            combined += words[end]
                            end += 1
                        if needle not in combined or combined.index(needle) >= len(word):
                            continue
                    show(doc, p, max(1, i+1-args.around), min(len(page), end+args.around), term, args.width)
                    hits += 1
        if not hits:
            missing = True
            print("no text hit; inspect layout, synonyms and missing material")
        elif hits == args.limit:
            print("hit display limit", args.limit)
    return int(missing)


def verify_quote(docs, anchor, quote):
    doc, p, a, b = locate(docs, anchor)
    lines = original(doc, p, a, b)
    if doc["method"].startswith("JSON") and a != b:
        keys = [x.split("\t")[0].rsplit("#", 1)[0] for x in doc["pages"][0][a-1:b]]
        if len(set(keys)) != 1:
            raise ValueError("JSON quote spans separate values")
    # Compare literal text first. Do not turn '1 2' into '12' or erase decimals.
    raw = unicodedata.normalize("NFC", "\n".join(lines))
    q = unicodedata.normalize("NFC", quote).strip()
    if not q:
        raise ValueError("empty quote")
    def collapse(text):
        text = re.sub(r"(?<=[\u3400-\u9fff])\s*\n\s*(?=[\u3400-\u9fff])", "", text)
        return re.sub(r"\s+", " ", text)
    q, raw = collapse(q), collapse(raw)
    ext = Path(doc["file"]).suffix.lower()
    if ext in (".csv", ".tsv") and a == b:
        try:
            cells = next(csv.reader(lines, delimiter="," if ext == ".csv" else "\t", strict=True))
        except (csv.Error, StopIteration):
            cells = []
        if q in (collapse(cell.strip()) for cell in cells):
            return
    # Avoid accepting a fragment of a printed decimal, sign, exponent or percentage.
    starts_number = q[0].isdigit() or re.match(r"[.,]\d", q)
    prefix = r"(?<![\d.,+−-])(?<![+−-] )" if starts_number else ""
    suffix = r"(?!\d|[.,]\d| ?[eE][+−-]?\d| ?[%％‰])" if q[-1].isdigit() else ""
    if not re.search(prefix + re.escape(q) + suffix, raw):
        raise ValueError("literal mismatch; inspect source and range")


TYPES = {"string": (str,), "integer": (int,), "number": (int, float),
         "object": (dict,), "array": (list,), "boolean": (bool,), "null": (type(None),)}


def structural(value, spec, path, errors):
    if not isinstance(spec, dict):
        return
    choices = spec.get("enum")
    if isinstance(choices, list) and not any(
            v == value and (isinstance(v, bool) == isinstance(value, bool)) for v in choices):
        errors.append(f"{path}: value outside declared enum")
    if isinstance(value, list) and type(spec.get("minItems")) is int:
        if len(value) < spec["minItems"]:
            errors.append(f"{path}: fewer than {spec['minItems']} items")
    if isinstance(value, str) and type(spec.get("minLength")) is int:
        if len(value) < spec["minLength"]:
            errors.append(f"{path}: shorter than {spec['minLength']}")
    kind = spec.get("type")
    if isinstance(kind, str) and kind in TYPES and type(value) not in TYPES[kind]:
        errors.append(f"{path}: expected {kind}")
        return
    if isinstance(value, dict):
        needed = spec.get("required", [])
        if isinstance(needed, list):
            for k in needed:
                if isinstance(k, str) and k not in value:
                    errors.append(f"{path}: missing {k}")
        fields = spec.get("properties")
        if isinstance(fields, dict):
            if spec.get("additionalProperties") is False and "patternProperties" not in spec:
                for k in value.keys() - fields.keys():
                    errors.append(f"{path}: additional field {k}")
            for k in fields.keys() & value.keys():
                structural(value[k], fields[k], f"{path}/{k}", errors)
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        for i, item in enumerate(value):
            structural(item, spec["items"], f"{path}/{i}", errors)


def nodes(data, path="$"):
    if isinstance(data, dict):
        yield path, data
        for k, v in data.items():
            yield from nodes(v, path + "/" + k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            yield from nodes(v, f"{path}/{i}")


def check(args):
    case = read_json(args.case)
    result = read_json(args.result)
    if type(case) is not dict or type(result) is not dict:
        raise ValueError("case and result must be JSON objects")
    errors = []
    if "case_id" not in case or case["case_id"] in (None, ""):
        errors.append("no case_id in original; resolve from work order")
    elif (type(case["case_id"]) is not type(result.get("case_id"))
          or result.get("case_id") != case["case_id"]):
        errors.append("case_id missing or changed")
    contract = case.get("output_contract")
    needed = list(args.require)
    if isinstance(contract, list) and all(isinstance(x, str) for x in contract):
        needed += contract
    elif isinstance(contract, dict):
        structural(result, contract, "$", errors)
        for k in ("required_fields", "fields"):
            items = contract.get(k)
            if isinstance(items, list) and all(isinstance(x, str) for x in items):
                needed += items
        print("contract keys:", list(contract))
        if not any(k in contract for k in ("properties", "fields", "required", "required_fields")):
            print("REVIEW: unrecognized field layout; check against original or use --require per key")
    for k in dict.fromkeys(needed):
        if k not in result:
            errors.append("missing field: " + k)
    print("result keys:", list(result))
    print("Limited check: case_id, field lists, basic types, enum, lengths and object keys.",
          "Compare ALL fields, restrictions, values and evidence manually.")
    if args.index:
        docs = read_json(args.index)
        for d in docs:
            if d.get("sha256"):
                try:
                    if digest(Path(d["file"])) != d["sha256"]:
                        errors.append(d["id"] + ": source changed; rebuild index")
                except OSError:
                    errors.append(d["id"] + ": source unavailable")
            if d["status"] != "indexed" or d["warnings"]:
                print("REVIEW", d["id"], d["status"], *d["warnings"][:4])
    elif args.pair or args.quote:
        raise ValueError("quote checks require --index")
    quotes = [("direct", loc, phrase) for loc, phrase in args.quote]
    for loc_key, text_key in args.pair:
        count = 0
        for path, obj in nodes(result):
            if not ({loc_key, text_key} & obj.keys()):
                continue
            count += 1
            a, q = obj.get(loc_key), obj.get(text_key)
            if not isinstance(a, str) or not isinstance(q, str):
                errors.append(f"{path}: need two sibling strings {loc_key}, {text_key}")
            else:
                quotes.append((path, a, q))
        if not count:
            errors.append(f"pair not found: {loc_key}, {text_key}")
    passed = 0
    for path, anchor, quote in quotes:
        try:
            verify_quote(docs, anchor, quote)
            passed += 1
        except ValueError as exc:
            errors.append(f"{path} {anchor}: {exc}")
    print(f"located excerpts: {passed}/{len(quotes)}; scope and meaning require reading the source")
    if not quotes:
        print("NO QUOTES CHECKED")
    for msg in errors:
        print("REVIEW:", msg)
    return int(bool(errors))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    cmd = ap.add_subparsers(dest="command", required=True)
    idx = cmd.add_parser("index", help="index original file(s) or directory")
    idx.add_argument("sources", nargs="+")
    idx.add_argument("-o", "--out", required=True)
    idx.set_defaults(run=index)
    seek = cmd.add_parser("find", help="locate terms, insensitive to spaces and case")
    seek.add_argument("index")
    seek.add_argument("terms", nargs="+")
    seek.add_argument("--doc")
    seek.add_argument("--around", type=int, default=0)
    seek.add_argument("--limit", type=int, default=8)
    seek.add_argument("--width", type=int, default=480, help="maximum characters per line; 0 for full")
    seek.set_defaults(run=find)
    view = cmd.add_parser("show", help="display actual numbered lines")
    view.add_argument("index")
    view.add_argument("anchors", nargs="+")
    audit = cmd.add_parser("check", help="limited structure, provenance and literal check")
    audit.add_argument("case")
    audit.add_argument("result")
    audit.add_argument("--require", action="append", default=[], metavar="KEY")
    audit.add_argument("--index")
    audit.add_argument("--pair", action="append", nargs=2, default=[], metavar=("LOC_KEY", "TEXT_KEY"))
    audit.add_argument("--quote", action="append", nargs=2, default=[], metavar=("LOC", "TEXT"))
    audit.set_defaults(run=check)
    args = ap.parse_args()
    if args.command == "show":
        docs = read_json(args.index)
        for anchor in args.anchors:
            if re.fullmatch(r"D[1-9]\d*:P[1-9]\d*", anchor):
                doc, page, _, _ = locate(docs, anchor + ":L1")
                show(doc, page, 1, len(doc["pages"][page-1]))
            else:
                show(*locate(docs, anchor))
        return 0
    if args.command == "find" and (args.limit < 1 or args.around < 0 or args.width < 0):
        ap.error("limit > 0 and around, width >= 0 required")
    return args.run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        print("Cannot check:", exc, file=sys.stderr)
        sys.exit(2)
