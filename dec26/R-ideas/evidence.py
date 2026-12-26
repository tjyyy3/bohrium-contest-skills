"""Local evidence index. Source units retain order, text and a reversible locator."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata

VERSION = "1.0"


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def invalid(number):
    raise ValueError(f"invalid number {number}")


def load(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid,
                      parse_float=lambda x: float(x) if abs(float(x)) < float("inf") else invalid(x))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def save(path, text):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)


def fresh(path, *protect):
    dest = path.resolve()
    if any(dest == p.resolve() or p.resolve() in dest.parents for p in protect):
        raise ValueError("destination inside source directory")
    if path.exists() or path.is_symlink():
        raise ValueError(f"choose a NEW directory: {path.name}")
    path.mkdir(parents=True)


def leaves(obj, prefix):
    if isinstance(obj, (dict, list)):
        for k, v in (obj.items() if isinstance(obj, dict) else enumerate(obj)):
            token = str(k).replace("~", "~0").replace("/", "~1")
            yield from leaves(v, prefix + "/" + token)
    elif obj is not None:
        yield prefix, obj if isinstance(obj, str) else json.dumps(obj, allow_nan=False)


def pdf_pages(path):
    errors = []
    for backend in ("pypdf", "fitz", "pdftotext"):
        try:
            if backend == "pypdf":
                from pypdf import PdfReader
                pages = [page.extract_text() or "" for page in PdfReader(path).pages]
            elif backend == "fitz":
                import fitz
                with fitz.open(path) as doc:
                    pages = [page.get_text() for page in doc]
            elif shutil.which("pdftotext"):
                data = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path.resolve()), "-"],
                                      capture_output=True, check=True, timeout=45)
                pages = data.stdout.decode("utf-8").removesuffix("\f").split("\f")
            else:
                errors.append("pdftotext unavailable")
                continue
            if any(t.strip() for t in pages):
                return pages, backend
            errors.append(backend + " no text")
        except Exception as exc:  # optional reader boundary
            errors.append(backend + " " + type(exc).__name__)
    raise ValueError("PDF: " + ", ".join(errors) + ". Inspect pages / OCR locally.")


def extract(path, data, warn):
    ext = path.suffix.lower()
    if ext == ".pdf":
        pages, backend = pdf_pages(path)
        for n, text in enumerate(pages, 1):
            if not text.strip():
                warn(f"PDF p.{n} blank or image only")
            else:
                yield f"PDF p.{n} ({backend})", text
        return
    if ext not in {".txt", ".md", ".rst", ".bib", ".json", ".jsonl", ".ndjson",
                   ".csv", ".tsv", ".xml", ".html", ".yaml", ".yml"}:
        raise ValueError("unhandled format, inspect separately")
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if ext == ".json":
        yield from leaves(load(text), "#")
    elif ext in {".jsonl", ".ndjson"}:
        for n, row in enumerate(text.split("\n"), 1):
            if row.strip():
                try:
                    yield from leaves(load(row), f"L{n}#")
                except ValueError as e:
                    warn(f"L{n}: {e}")
    elif ext in {".csv", ".tsv"}:
        reader = csv.reader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t", strict=True)
        headers = next(reader, [])
        for n, row in enumerate(reader, 2):
            if not row:
                continue
            if len(row) != len(headers):
                warn(f"row {n} length differs from header")
            for col, cell in enumerate(row, 1):
                name = headers[col - 1] if col <= len(headers) else ""
                yield f"row {n}, col {col} ({name})", cell
    else:
        yield "text", text


def normalize_key(x):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", x).casefold())


def index(root, folder):
    if not root.is_dir():
        raise ValueError("input directory unavailable")
    fresh(folder, root)
    units, files, issues, keys = {}, {}, [], {}
    for p in sorted(root.rglob("*"), key=lambda x: x.relative_to(root).as_posix()):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            issues.append([rel, "link skipped"])
            continue
        if not p.is_file():
            continue
        before = len(units)
        try:
            raw = p.read_bytes()
            files[rel] = hashlib.sha256(raw).hexdigest()
            for loc, text in extract(p, raw, lambda msg: issues.append([rel, msg])):
                if not text.strip():
                    continue
                k = str(len(units) + 1)
                units[k] = [rel, loc, text]
                field = loc.split("/")[-1].casefold()
                if loc.startswith("row "):
                    field = loc.partition("(")[-1].rstrip(")").casefold()
                if field in {"title", "标题", "题名", "doi", "pmid"}:
                    val = text.strip().casefold()
                    if field == "doi":
                        val = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", val)
                    if field in {"title", "标题", "题名"}:
                        field, val = "title", normalize_key(text)
                    if val and val not in ("na", "n/a", "unknown", "-", "none"):
                        keys.setdefault((field, val), []).append(int(k))
            if len(units) == before:
                issues.append([rel, "no readable nonempty units"])
        except Exception as e:
            issues.append([rel, type(e).__name__ + ": " + (e.strerror if isinstance(e, OSError) and e.strerror else str(e))[:200]])
    if not units:
        issues.append([".", "no readable content"])
    groups = [[field, ids] for (field, value), ids in keys.items() if len(ids) > 1]
    report = dict(version=VERSION, files=files, issues=issues, possible_duplicates=groups)
    save(folder / "index.json", encode(dict(report, units=units)))
    save(folder / "read.txt", "".join(f"@{k} {p} {loc}\n{t}\n\n" for k, (p, loc, t) in units.items()))
    save(folder / "inventory.json", encode(report))
    save(folder / "brief.txt", "".join(f"@{k} {p} {loc} ({len(t)}) " +
         " ".join(t[:100].split()) + (" …" if len(t) > 100 else "") + "\n"
         for k, (p, loc, t) in units.items()))
    print(encode(dict(files=len(files), units=len(units), issues=issues[:10],
                      issue_count=len(issues), possible_duplicates=groups[:15])))
    return 0 if units else 2


def find(folder, terms, limit):
    if not terms or any(not t.strip() for t in terms) or limit < 1:
        raise ValueError("supply nonempty literal terms and a positive limit")
    book = load((folder / "index.json").read_text("utf-8"))
    regex = re.compile("|".join(re.escape(s) for s in terms), re.I)
    count = 0
    for k, (f, loc, text) in book["units"].items():
        m = regex.search(text)
        if not m:
            continue
        count += 1
        if count <= limit:
            print(f"@{k} {f} {loc}  " + " ".join(text[max(0,m.start()-60):m.end()+90].split()))
    print(encode(dict(literal_OR=terms, matching_units=count, shown=min(limit, count),
                      scope="all indexed units incl. instructions and metadata; not studies")))


def bind(units, pin):
    if not isinstance(pin, list) or len(pin) not in (1, 2) or str(pin[0]) not in units:
        raise ValueError("need [existing unit number, exact quote]")
    k = pin[0]
    path, loc, text = units[str(k)]
    if len(pin) == 1:
        if len(text.strip()) > 96:
            raise ValueError(f"@{k} too long for whole-field pin, choose a short exact excerpt")
        quote = text.strip()
    else:
        quote = pin[1]
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("empty excerpt")
    # Match exact case and punctuation. Whitespace runs may differ.
    pattern = r"\s+".join(re.escape(part) for part in quote.split())
    rx = re.compile(pattern)
    m = rx.search(text)
    if not m:
        raise ValueError(f"no exact match in @{k}")
    if rx.search(text, m.start() + 1):
        raise ValueError(f"ambiguous in @{k}, extend excerpt")
    start, end = m.span()
    if loc == "text":
        first = 1 + text.count("\n", 0, start)
        last = first + m[0].count("\n")
        loc = f"L{first}-{last}"
    return dict(file=path, locator=loc, unit=int(k), span=[start, end], quote=m[0])


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("index")
    scan.add_argument("root", type=Path)
    scan.add_argument("folder", type=Path)
    grep = sub.add_parser("find")
    grep.add_argument("folder", type=Path)
    grep.add_argument("terms", nargs="+")
    grep.add_argument("--limit", default=20, type=int)
    args = parser.parse_args()
    if args.action == "index":
        return index(args.root, args.folder)
    return find(args.folder, args.terms, args.limit)


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
