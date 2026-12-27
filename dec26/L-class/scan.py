#!/usr/bin/env python3
"""Read-only scanner compatible with `shelf.py scan`.

scan(root) -> {"files": [...]} walks ROOT without following symlinks or
junctions, hashes the raw bytes, and extracts text defensively. It never
writes anything. Every entry also has a "note" field that records why a
status was chosen, for example "pdf module unavailable" or "encrypted pdf".
PDF pages are separated by a form feed (\f), so page N is the text after
the (N-1)th \f.
"""
from __future__ import annotations
import hashlib, html.parser, io, json, os, pathlib, re, stat, sys, zipfile, zlib
import xml.etree.ElementTree as ET

CHUNK, MAX_KEEP, MAX_TEXT = 1 << 20, 32 << 20, 2_000_000
ZIP_MEMBERS, ZIP_MEMBER, ZIP_TOTAL = 4000, 16 << 20, 48 << 20
TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".rst", ".log", ".bib", ".ris", ".tex", ".yaml", ".yml"}
HTML_EXT = {".html", ".htm", ".xhtml"}
OFFICE = {".docx": ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml"),
          ".xlsx": ("xl/sharedStrings.xml", "xl/worksheets/"), ".pptx": ("ppt/slides/",)}
BLOCK = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6",
         "title", "section", "article", "header", "footer", "pre", "blockquote", "table"}


def _is_link(st: os.stat_result) -> bool:
    # S_ISLNK covers POSIX symlinks; 0x400 is FILE_ATTRIBUTE_REPARSE_POINT (Windows junctions and links).
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _entry(path, status, sha=None, size=None, text="", note=""):
    return {"path": path, "sha256": sha, "size": size, "status": status, "text": text, "note": note}


def _err(e: BaseException) -> str:
    return "restricted" if isinstance(e, PermissionError) else "error"


def _decode(data: bytes, truncated: bool):
    for enc in ("utf-8-sig", "gb18030"):
        for cut in range(4 if truncated else 1):  # a truncated prefix may end mid-character
            try:
                return data[:len(data) - cut].decode(enc), enc, False
            except UnicodeDecodeError:
                pass
    return data.decode("utf-8", "replace"), "utf-8 with replacements", True


class _HTML(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def _pdf(data: bytes):
    try:
        from pypdf import PdfReader
    except ImportError:
        return "opaque", "", "pdf module unavailable (pypdf not installed)"
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception as e:
                return "restricted", "", f"encrypted pdf ({type(e).__name__})"
            if not ok:
                return "restricted", "", "encrypted pdf"
        pages = list(reader.pages)
    except Exception as e:
        return "error", "", f"pdf parse failed: {type(e).__name__}"
    texts, bad = [], 0
    for page in pages:
        try:
            texts.append((page.extract_text() or "").replace("\f", " "))
        except Exception:
            texts.append("")
            bad += 1
    note = f"pages={len(pages)} failed={bad}; pages separated by \\f"
    if not "".join(texts).strip():
        return ("error" if pages and bad == len(pages) else "opaque"), "", "no extractable text layer; " + note
    return ("partial" if bad else "ok"), "\f".join(texts), note


def _natural(name: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


def _office(data: bytes, ext: str):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError):
        return "opaque", "", "not an Office Open XML package (legacy or encrypted)"
    parts, total, bad = [], 0, 0
    with zf:
        infos = zf.infolist()
        if len(infos) > ZIP_MEMBERS:
            return "opaque", "", "package has too many members"
        want = sorted((i for i in infos if i.filename.endswith(".xml") and any(
            i.filename == p or (p.endswith("/") and i.filename.startswith(p)) for p in OFFICE[ext])),
            key=lambda i: _natural(i.filename))
        for info in want:
            if info.file_size > ZIP_MEMBER or total + info.file_size > ZIP_TOTAL:
                bad += 1
                continue
            total += info.file_size
            try:
                raw = zf.read(info)  # ZipExtFile stops at the declared size and checks CRC
                if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                    bad += 1  # refuse DTDs to avoid entity expansion
                    continue
                buf = []
                for _, el in ET.iterparse(io.BytesIO(raw), events=("end",)):
                    tag = el.tag.rsplit("}", 1)[-1]
                    if tag == "t" and el.text:
                        buf.append(el.text)
                    elif tag in ("p", "si", "row", "tr"):
                        buf.append("\n")
                parts.append("".join(buf).strip("\n"))
            except (ET.ParseError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError):
                bad += 1
    text = "\n".join(p for p in parts if p)
    note = f"office parts={len(want)} skipped={bad}"
    if not text.strip():
        return ("error" if bad else "opaque"), "", "no extractable text; " + note
    return ("partial" if bad else "ok"), text, note


def _extract(data: bytes, ext: str, truncated: bool):
    if ext == ".pdf" or ext in OFFICE:
        if truncated:
            return "opaque", "", f"larger than {MAX_KEEP} bytes; not extracted"
        return _pdf(data) if ext == ".pdf" else _office(data, ext)
    if b"\x00" in data[:8192]:
        return "opaque", "", "binary content"
    text, enc, lossy = _decode(data, truncated)
    text, note = text.replace("\r\n", "\n"), f"encoding={enc}"
    if ext in HTML_EXT:
        parser = _HTML()
        try:
            parser.feed(text)
            parser.close()
        except Exception as e:
            return "error", "", f"html parse failed: {type(e).__name__}"
        lines = (" ".join(line.split()) for line in "".join(parser.out).splitlines())
        text = "\n".join(line for line in lines if line)
    elif ext == ".json" and not truncated:
        try:
            json.loads(text)
        except ValueError:
            note += "; invalid JSON, raw text kept"
    if not text.strip():
        return "empty", "", note + "; no visible text"
    status = "partial" if (lossy or truncated) else "ok"
    if truncated:
        note += f"; only first {MAX_KEEP} bytes decoded"
    return status, text, note


def _read(full: str, st: os.stat_result):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    h, keep, size = hashlib.sha256(), bytearray(), 0
    with os.fdopen(os.open(full, flags), "rb") as fh:
        fs = os.fstat(fh.fileno())
        if not stat.S_ISREG(fs.st_mode) or (st.st_ino and fs.st_ino and (st.st_ino, st.st_dev) != (fs.st_ino, fs.st_dev)):
            raise OSError("file changed or was replaced during scan")
        while chunk := fh.read(CHUNK):
            h.update(chunk)
            size += len(chunk)
            if len(keep) < MAX_KEEP:
                keep += chunk[:MAX_KEEP - len(keep)]
    return h.hexdigest(), size, bytes(keep), size > len(keep)


def _file(full: str, rel: str, st: os.stat_result):
    try:
        sha, size, data, truncated = _read(full, st)
    except OSError as e:
        return _entry(rel, _err(e), size=st.st_size, note=f"read failed: {type(e).__name__}: {e.strerror or e}")
    if size == 0:
        return _entry(rel, "empty", sha, 0, note="zero-byte file")
    status, text, note = _extract(data, os.path.splitext(rel)[1].lower(), truncated)
    if len(text) > MAX_TEXT:
        text, note = text[:MAX_TEXT], note + f"; text truncated at {MAX_TEXT} characters"
        status = "partial" if status == "ok" else status
    return _entry(rel, status, sha, size, text, note)


def _walk(base: str, rel: tuple, out: list):
    try:
        with os.scandir(base) as it:
            entries = list(it)
    except OSError as e:
        if not rel:
            raise
        out.append(_entry("/".join(rel), _err(e), note=f"directory unreadable: {type(e).__name__}"))
        return
    for de in entries:
        parts = rel + (de.name,)
        path, bad_name = "/".join(parts), False
        try:
            path.encode("utf-8")
        except UnicodeEncodeError:
            path, bad_name = path.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace"), True
        try:
            st = de.stat(follow_symlinks=False)
        except OSError as e:
            out.append(_entry(path, _err(e), note=f"stat failed: {type(e).__name__}"))
            continue
        if bad_name:
            out.append(_entry(path, "error", note="file name is not valid UTF-8; not read"))
        elif _is_link(st):
            out.append(_entry(path, "restricted", note="symlink or junction; not followed"))
        elif stat.S_ISDIR(st.st_mode):
            _walk(de.path, parts, out)
        elif stat.S_ISREG(st.st_mode):
            out.append(_file(de.path, path, st))
        else:
            out.append(_entry(path, "opaque", note="special file (device, fifo or socket); not read"))


def scan(root: pathlib.Path) -> dict:
    """Return {"files": [...]} for ROOT. Read-only; never follows links."""
    root = pathlib.Path(root)
    st = os.lstat(root)
    if _is_link(st) or not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"ROOT must be a real directory, not a link or file: {root}")
    files: list = []
    _walk(os.fspath(root), (), files)
    files.sort(key=lambda f: f["path"])
    return {"files": [{"id": f"D{i:04d}", **f} for i, f in enumerate(files, 1)]}


def main(argv: list) -> int:
    if len(argv) != 1:
        print("usage: scan.py ROOT  (prints scan JSON to stdout; writes no files)", file=sys.stderr)
        return 2
    try:
        result = scan(pathlib.Path(argv[0]))
    except (OSError, ValueError) as e:
        print(f"scan.py: error: {e}", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
