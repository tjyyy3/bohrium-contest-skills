"""Find candidate passages in explicitly selected files. Python 3.10+."""
import argparse
import csv
import hashlib
import io
import re
from pathlib import Path
import stat
import sys
import unicodedata

TEXT = set("txt text md markdown rst csv tsv json jsonl ndjson yaml yml toml bib ris xml html htm tex log org adoc srt".split())


def read_source(root, name):
    path = Path(name)
    if path.anchor or ".." in path.parts or not path.parts:
        raise ValueError("use a relative file without ..")
    target = root
    for part in path.parts:
        target /= part
        info = target.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError("link or reparse point")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular file")
    return target.read_bytes()


def extract(data, kind):
    if not data:
        return [], "empty file"
    if kind == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return [], "no pypdf; check with pdftotext or page images"
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            return [], "encrypted PDF"
        pages = [(f"p{i}:", page.extract_text() or "") for i, page in enumerate(reader.pages, 1)]
        blanks = [tag[:-1] for tag, text in pages if not text.strip()]
        return pages, ("no text " + ",".join(blanks) if blanks else "" if pages else "no pages")
    if kind != "text":
        return [], "unsupported format; use native reader"
    if b"\0" in data:
        return [], "binary or other encoding"
    text = data.decode("utf-8-sig")
    return [("", text)], "" if text.strip() else "blank text"


def physical_lines(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def check(root, name, digest, location, quote):
    data = read_source(root, name)
    if hashlib.sha256(data).hexdigest() != digest.lower():
        raise ValueError("file digest differs")
    match = re.fullmatch(r"(p[1-9]\d*:)?L([1-9]\d*)(?:-L([1-9]\d*))?", location)
    if not match or not quote.strip():
        raise ValueError("use L2-L5 or p3:L2-L5 with a nonblank quote")
    page, start, end = match.groups()
    a, b = int(start), int(end or start)
    pages, issue = extract(data, reader_for(name))
    text = dict(pages).get(page or "")
    if text is None:
        raise ValueError(issue or "wrong page or document type")
    lines = physical_lines(text)
    if not a <= b <= len(lines):
        raise ValueError("range outside source")
    span = "\n".join(lines[a-1:b])
    if quote not in span:
        raise ValueError("quote absent from range")
    # Do not verify “12 ms” cut from “112 ms”, “0.12 ms” or “−12 ms”.
    pattern = re.escape(quote)
    if quote[0].isdecimal():
        pattern = r"(?<![\d.+−±-])(?<!\d,)(?<!\d[eE])" + pattern
    if quote[-1].isdecimal():
        pattern += r"(?!\d|[.,]\d|[eE][+-]?\d)"
    if not re.search(pattern, span):
        raise ValueError("quote cuts through a number or sign; include more context")
    print(f"verified bytes and wording only: {name}:{location}\n{span}")
    if issue:
        print(f"other gaps: {issue}")


def reader_for(name):
    suffix = Path(name).suffix.lower().lstrip(".")
    return "text" if suffix in TEXT else suffix


def fold(text):
    return unicodedata.normalize("NFKC", text).casefold()


def blocks(lines, terms, radius):
    spans = []
    for i, line in enumerate(lines):
        haystack = fold(line)
        if not any(term in haystack for term in terms):
            continue
        left, right = max(0, i - radius), min(len(lines), i + radius + 1)
        if spans and spans[-1][1] >= left:
            spans[-1] = spans[-1][0], right
        else:
            spans.append((left, right))
    return spans


def excerpt(line, terms):
    if len(line) <= 320:
        return line
    # Slice the original first: NFKC and case folding can change string length.
    remaining = set(terms)
    pieces = []
    for start in range(0, len(line), 160):
        part = line[start:start+320]
        key = fold(part)
        found = {word for word in remaining if word in key}
        if found:
            pieces.append(("…" if start else "") + part + ("…" if start+320 < len(line) else ""))
            remaining -= found
        if not remaining or len(pieces) == 3:
            break
    return " […] ".join(pieces or [line[:320] + "…"]) + " [clipped]"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("files", nargs="+", help="authorized relative paths only")
    parser.add_argument("-q", action="append", default=[], help="literal OR term, repeatable")
    parser.add_argument("-C", type=int, default=1, help="lines of context per side")
    parser.add_argument("--limit", type=int, default=5, help="blocks per file; 0 = all")
    parser.add_argument("--full", action="store_true", help="show complete long lines")
    parser.add_argument("-i", "--inventory", type=Path, help="write a NEW TSV manifest")
    parser.add_argument("--check", nargs=3, metavar=("SHA256", "LOCATION", "QUOTE"),
                        help="verify exact bytes and quotation in one file")
    args = parser.parse_args()
    terms = [fold(t) for t in args.q]
    if any(not t.strip() for t in terms) or min(args.C, args.limit) < 0:
        parser.error("use nonblank terms and nonnegative counts")
    if not args.root.is_dir() or args.root.is_symlink():
        parser.error("choose an authorized real directory")
    if args.check:
        if len(args.files) != 1 or args.q or args.inventory:
            parser.error("--check needs one file, without -q or -i")
        try:
            check(args.root, args.files[0], *args.check)
        except Exception as exc:
            print(f"unverified: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.inventory and args.inventory.exists():
        parser.error("inventory exists; choose a new path")
    rows = []
    seen = {}
    for name in dict.fromkeys(args.files):
        digest = size = same = issue = ""
        matches = []
        try:
            data = read_source(args.root, name)
            size = len(data)
            digest = hashlib.sha256(data).hexdigest()
            kind = reader_for(name)
            key = (digest, kind)
            if key in seen:
                same, issue = seen[key]
            else:
                pages, issue = extract(data, kind)
                seen[key] = name, issue
                for tag, text in pages:
                    lines = physical_lines(text)
                    if terms:
                        matches.extend((tag, lines, a, b) for a, b in blocks(lines, terms, args.C))
        except Exception as exc:
            # Isolate reader failures and keep processing other requested files.
            issue = type(exc).__name__ + (f": {exc}" if isinstance(exc, ValueError) else "")
        shown = matches[:args.limit or None]
        print(f"# {name} {digest[:12]} {issue or 'ok'}", f"see {same}" if same else
              (f"{len(shown)}/{len(matches)} blocks" if terms and (not issue or matches) else "inventory"))
        rows.append([name, Path(name).suffix.lower(), size, digest, same, issue, len(matches) if terms and not same and (not issue or matches) else ""])
        for tag, lines, a, b in shown:
            print(f"{name}:{tag}L{a+1}-L{b}")
            for i in range(a, b):
                print(f" {i+1}|{lines[i] if args.full else excerpt(lines[i], terms)}")
    if args.inventory:
        with args.inventory.open("x", encoding="utf-8", newline="") as out:
            writer = csv.writer(out, delimiter="\t", lineterminator="\n")
            writer.writerow(["path", "suffix", "bytes", "sha256", "same_view_as", "issue", "blocks"])
            writer.writerows(rows)
    return int(any(row[5] for row in rows))


if __name__ == "__main__":
    sys.exit(main())
