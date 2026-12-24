#!/usr/bin/env python3
"""Physical file inspection, provenance-anchored extraction, and schema-agnostic case discovery."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import csv, datetime as dt, hashlib, io, json, os, re, shutil, stat, subprocess, tempfile, zipfile, zlib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".rst", ".tex", ".bib", ".ris", ".json", ".jsonl",
    ".csv", ".tsv", ".yaml", ".yml", ".xml", ".html", ".htm", ".py", ".r", ".sh", ".log", ".ini", ".cfg", ".toml",
}
OFFICE_ZIP_EXTENSIONS = {".docx", ".xlsx", ".pptx", ".odt"}
CONTROL_FILENAMES = {"case.json", "task.md", "prompt.md", "rubric.json", "resources.yaml"}

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
ARXIV_RE = re.compile(r"\b(?:arXiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)?(\d{4}\.\d{4,5}(?:v\d+)?)\b", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-3]\d)\b")
MOJIBAKE_LATIN_RE = re.compile(r"(?:Ã[\x80-\xbf]|Â[\x80-\xbf]|â€[™œ “”–—]|ï»¿)")
MOJIBAKE_GBK_TOKENS = ("Ã", "Â", "â€", "æ–", "çš", "ä¸", "ï¼", "锛", "銆", "鈥", "鍙")

FILE_REF_EXT = r"(?:pdf|md|markdown|txt|csv|tsv|json|jsonl|bib|ris|docx|xlsx|pptx|odt|tex|yaml|yml)"
FILE_REF_RE = re.compile(
    rf"(?:`([^`\n]+\.{FILE_REF_EXT})`|\"([^\"\n]+\.{FILE_REF_EXT})\"|'([^'\n]+\.{FILE_REF_EXT})'|([A-Za-z0-9_\u4e00-\u9fff./-]+\.{FILE_REF_EXT}))",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def clean_doi(raw: str) -> str:
    return raw.strip().rstrip(".,;)]}>\"'")


def normalize_whitespace(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def snippet(text: str, max_len: int = 180) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned if len(cleaned) <= max_len else cleaned[: max_len - 3].rstrip() + "..."


def detect_magic(head: bytes, ext: str) -> tuple[str, str | None]:
    if not head:
        return "empty_file", "File has 0 bytes."
    if head.startswith(b"%PDF-"):
        return "pdf", None if ext == ".pdf" else f"Magic bytes indicate PDF, but extension is '{ext}'."
    if head.startswith(b"PK\x03\x04"):
        if ext in OFFICE_ZIP_EXTENSIONS:
            return f"office_{ext.lstrip('.')}", None
        return "zip_archive", None if ext == ".zip" else f"Magic bytes indicate ZIP, but extension is '{ext}'."
    for sig, fmt, exts in (
        (b"\x89PNG\r\n\x1a\n", "png_image", {".png"}),
        (b"\xff\xd8\xff", "jpeg_image", {".jpg", ".jpeg"}),
        (b"GIF87a", "gif_image", {".gif"}),
        (b"GIF89a", "gif_image", {".gif"}),
    ):
        if head.startswith(sig):
            return fmt, None if ext in exts else f"Magic bytes indicate {fmt}, but extension is '{ext}'."
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole2_binary", None
    if head.startswith(b"\x1f\x8b"):
        return "gzip_archive", None

    sample = head[:2048]
    if b"\x00" in sample:
        if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
            return "text_utf16", f"Extension is '{ext}' but content is UTF-16 text." if ext == ".pdf" else None
        warn = f"Extension '{ext}' claims text/PDF, but binary NUL bytes detected." if (ext in TEXT_EXTENSIONS or ext == ".pdf") else None
        return "unknown_binary", warn
    if sample.lstrip()[:256].lower().startswith((b"<!doctype html", b"<html", b"<head")):
        return "html", (f"Extension is '{ext}' but content is HTML." if ext not in {".html", ".htm"} else None)
    if ext == ".pdf":
        return "text_spoofed_as_pdf", "File has .pdf extension but lacks %PDF- magic header."
    return "text", None


def decode_text_bytes(raw: bytes) -> tuple[str, str, list[str]]:
    warnings: list[str] = []
    if not raw:
        return "", "empty", warnings
    if raw.startswith(b"\xef\xbb\xbf"):
        text, encoding = raw.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text, encoding = raw.decode("utf-16", errors="replace"), "utf-16"
    else:
        text, encoding, decoded = "", "utf-8", False
        for enc in ("utf-8", "gb18030", "gbk", "cp1252", "latin-1"):
            try:
                text, encoding, decoded = raw.decode(enc), enc, True
                if enc != "utf-8":
                    warnings.append(f"Non-UTF-8 encoding detected; decoded cleanly using {enc}.")
                break
            except UnicodeDecodeError:
                continue
        if not decoded:
            text, encoding = raw.decode("utf-8", errors="replace"), "utf-8-replace"
            warnings.append("Invalid byte sequences; decoded with UTF-8 replacement characters.")

    if "\ufffd" in text:
        warnings.append("Unicode replacement character (U+FFFD) present; text may be mis-encoded.")
    if MOJIBAKE_LATIN_RE.search(text):
        warnings.append("Possible UTF-8-as-Latin-1 mojibake pattern detected.")
    elif sum(text.count(tok) for tok in MOJIBAKE_GBK_TOKENS) >= 3:
        warnings.append("Possible CJK mojibake pattern detected.")
    return text, encoding, warnings


def _decode_pdf_literal(s: str) -> str:
    out: list[str] = []
    i, n = 0, len(s)
    esc = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "(": "(", ")": ")", "\\": "\\"}
    while i < n:
        if s[i] == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt in esc:
                out.append(esc[nxt]); i += 2; continue
            if nxt in "01234567":
                oct_s = ""
                for d in s[i + 1 : i + 4]:
                    if d in "01234567":
                        oct_s += d
                    else:
                        break
                out.append(chr(int(oct_s, 8))); i += 1 + len(oct_s); continue
            out.append(nxt); i += 2
        else:
            out.append(s[i]); i += 1
    return "".join(out)


def _extract_pdf_text_operators(stream_text: str) -> str:
    chunks: list[str] = []
    for m in re.finditer(r"\((?:\\.|[^\\()])*\)\s*Tj", stream_text):
        lit = m.group(0)
        chunks.append(_decode_pdf_literal(lit[lit.find("(") + 1 : lit.rfind(")")]))
    for m in re.finditer(r"\[(.*?)\]\s*TJ", stream_text, re.DOTALL):
        parts = [_decode_pdf_literal(pm.group(1)) for pm in re.finditer(r"\(([^()]*(?:\\.[^()]*)*)\)", m.group(1))]
        if parts:
            chunks.append("".join(parts))
    return "\n".join(c for c in chunks if c.strip())


def inspect_pdf_pure_python(raw: bytes) -> dict[str, Any]:
    info: dict[str, Any] = {
        "valid_header": raw.startswith(b"%PDF-"), "has_eof": (b"%%EOF" in raw[-4096:]) if raw else False,
        "encrypted": False, "page_count": 0, "has_images": False, "info_dict": {},
        "text": "", "corrupted": False, "method": "pure_python_pdf", "warnings": [],
    }
    if not info["valid_header"]:
        info["corrupted"] = True; info["warnings"].append("Missing %PDF- header."); return info
    if re.search(rb"/Encrypt\s+(\d+\s+\d+\s+R|<<)", raw):
        info["encrypted"] = True; info["warnings"].append("PDF contains /Encrypt dictionary."); return info
    if not info["has_eof"] or b"endobj" not in raw:
        info["corrupted"] = True; info["warnings"].append("PDF truncated or malformed (missing %%EOF/endobj).")

    info["page_count"] = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", raw))
    info["has_images"] = bool(re.search(rb"/Subtype\s*/Image\b", raw))
    for key in ("Title", "Author", "Subject", "Keywords", "Creator", "Producer"):
        if m := re.search(rb"/" + key.encode("ascii") + rb"\s*\(((?:\\.|[^\\()])*)\)", raw):
            v, _, _ = decode_text_bytes(m.group(1))
            if dec := _decode_pdf_literal(v).strip():
                info["info_dict"][key.lower()] = dec

    streams: list[str] = []
    for sm in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        body = sm.group(1)
        if len(body) > 4_000_000:
            continue
        try:
            dec_b = zlib.decompress(body)
        except zlib.error:
            dec_b = body
        stext = dec_b.decode("latin-1", errors="ignore")
        if "Tj" in stext or "TJ" in stext:
            if t := _extract_pdf_text_operators(stext).strip():
                streams.append(t)
    info["text"] = "\n".join(streams).strip()
    return info


def extract_pdf(path: Path, raw: bytes, enable_ocr: bool = False) -> dict[str, Any]:
    pure = inspect_pdf_pure_python(raw)
    res = {**pure, "info_dict": dict(pure["info_dict"]), "warnings": list(pure["warnings"]), "ocr_used": False, "ocr_needed": False}
    if res["encrypted"]:
        return res

    if shutil.which("pdfinfo"):
        try:
            proc = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=15, errors="replace")
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if ":" not in line:
                        continue
                    k, v = [x.strip() for x in line.split(":", 1)]
                    kl = k.lower()
                    if kl == "pages" and v.isdigit():
                        res["page_count"] = int(v)
                    elif kl == "encrypted" and v.lower().startswith("yes"):
                        res["encrypted"] = True
                    elif kl in {"title", "author", "subject", "keywords", "creator", "producer"} and v:
                        res["info_dict"].setdefault(kl, v)
            else:
                el = (proc.stderr or "").lower()
                if "password" in el or "encrypt" in el:
                    res["encrypted"] = True; res["warnings"].append("pdfinfo reported encrypted PDF.")
                elif any(tok in el for tok in ("syntax error", "damaged", "couldn't")):
                    res["corrupted"] = True; res["warnings"].append(f"pdfinfo error: {snippet(proc.stderr, 120)}")
        except Exception as exc:
            res["warnings"].append(f"pdfinfo failed: {exc}")

    if res["encrypted"]:
        return res

    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=20)
            if proc.returncode == 0 and proc.stdout:
                txt = proc.stdout.decode("utf-8", errors="replace").strip()
                if len(txt) > len(res["text"]):
                    res["text"], res["method"], res["corrupted"] = txt, "pdftotext", False
        except Exception as exc:
            res["warnings"].append(f"pdftotext failed: {exc}")

    if len(res["text"]) < 40 and not res["corrupted"]:
        for mod_name in ("fitz", "pypdf"):
            try:
                if mod_name == "fitz":
                    import fitz  # type: ignore
                    doc = fitz.open(str(path))
                    if doc.is_encrypted:
                        res["encrypted"] = True; doc.close(); return res
                    res["page_count"] = max(res["page_count"], len(doc))
                    joined = "\n".join(p.get_text("text") for p in doc).strip()
                    doc.close()
                    if len(joined) > len(res["text"]):
                        res["text"], res["method"], res["corrupted"] = joined, "pymupdf", False
                    break
                import pypdf  # type: ignore
                reader = pypdf.PdfReader(str(path))
                if reader.is_encrypted:
                    res["encrypted"] = True; return res
                res["page_count"] = max(res["page_count"], len(reader.pages))
                joined = "\n".join((p.extract_text() or "") for p in reader.pages).strip()
                if len(joined) > len(res["text"]):
                    res["text"], res["method"], res["corrupted"] = joined, "pypdf", False
                break
            except ImportError:
                continue
            except Exception as exc:
                if any(w in str(exc).lower() for w in ("encrypt", "password")):
                    res["encrypted"] = True; return res
                res["warnings"].append(f"{mod_name} error: {snippet(str(exc), 120)}")

    if not res["corrupted"] and res["page_count"] > 0 and len(res["text"].strip()) < 25:
        res["ocr_needed"] = True
        if enable_ocr and shutil.which("pdftoppm") and shutil.which("tesseract"):
            try:
                with tempfile.TemporaryDirectory() as td:
                    subprocess.run(["pdftoppm", "-png", "-f", "1", "-l", "3", str(path), str(Path(td) / "page")], capture_output=True, timeout=30, check=False)
                    chunks = []
                    for img in sorted(Path(td).glob("page*.png")):
                        tp = subprocess.run(["tesseract", str(img), "stdout"], capture_output=True, text=True, timeout=30, errors="replace")
                        if tp.returncode == 0 and tp.stdout.strip():
                            chunks.append(tp.stdout.strip())
                    if chunks:
                        res["text"], res["ocr_used"], res["ocr_needed"], res["method"] = "\n".join(chunks), True, False, "tesseract_ocr"
            except Exception as exc:
                res["warnings"].append(f"OCR failed: {exc}")
        if res["ocr_needed"]:
            res["warnings"].append("PDF has pages but no extractable text layer (OCR required).")
    return res


def extract_office_zip(path: Path, ext: str) -> dict[str, Any]:
    out: dict[str, Any] = {"text": "", "info_dict": {}, "warnings": [], "corrupted": False}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            for prop_xml in ("docProps/core.xml", "meta.xml"):
                if prop_xml in names:
                    for elem in ET.fromstring(zf.read(prop_xml)).iter():
                        tag = elem.tag.split("}")[-1].lower()
                        if elem.text and elem.text.strip() and tag in {"title", "creator", "subject", "keywords", "description"}:
                            out["info_dict"].setdefault(tag, elem.text.strip())
            chunks: list[str] = []
            if ext == ".docx" and "word/document.xml" in names:
                for p in ET.fromstring(zf.read("word/document.xml")).iter():
                    if p.tag.endswith("}p"):
                        if line := "".join(t.text for t in p.iter() if t.tag.endswith("}t") and t.text).strip():
                            chunks.append(line)
            elif ext == ".pptx":
                for sf in sorted(n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")):
                    if texts := [t.text.strip() for t in ET.fromstring(zf.read(sf)).iter() if t.tag.endswith("}t") and t.text and t.text.strip()]:
                        chunks.append(" ".join(texts))
            elif ext == ".xlsx" and "xl/sharedStrings.xml" in names:
                for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).iter():
                    if si.tag.endswith("}si"):
                        if s := "".join(t.text for t in si.iter() if t.tag.endswith("}t") and t.text).strip():
                            chunks.append(s)
            elif ext == ".odt" and "content.xml" in names:
                for elem in ET.fromstring(zf.read("content.xml")).iter():
                    if elem.tag.endswith(("}p", "}h")):
                        if line := "".join(elem.itertext()).strip():
                            chunks.append(line)
            out["text"] = "\n".join(chunks)
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        out["corrupted"] = True; out["warnings"].append(f"Corrupted Office/ODF archive ({ext}): {exc}")
    return out


def parse_bibtex(text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    entry_re = re.compile(r"^\s*@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,")
    cur: dict[str, Any] | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal cur, buf
        if cur is None:
            return
        fields: dict[str, str] = {}
        for fm in re.finditer(r"([A-Za-z0-9_-]+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))", "\n".join(buf), re.DOTALL):
            v = fm.group(2) if fm.group(2) is not None else (fm.group(3) if fm.group(3) is not None else fm.group(4))
            fields[fm.group(1).strip().lower()] = normalize_whitespace(v.replace("{", "").replace("}", ""))
        cur["fields"] = fields
        entries.append(cur)
        cur, buf = None, []

    for idx, line in enumerate(text.splitlines(), start=1):
        if m := entry_re.match(line):
            flush()
            cur = {"entry_type": m.group(1).lower(), "cite_key": m.group(2), "line": idx, "fields": {}}
            buf = [line[m.end():]]
        elif cur is not None:
            buf.append(line)
    flush()
    return entries


def parse_ris(text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for idx, line in enumerate(text.splitlines(), start=1):
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"type": val, "line": idx, "authors": [], "keywords": [], "fields": {}}
        elif tag == "ER":
            if cur is not None:
                records.append(cur); cur = None
        elif cur is not None:
            if tag in {"AU", "A1"}:
                cur["authors"].append(val)
            elif tag == "KW":
                cur["keywords"].append(val)
            else:
                cur["fields"][tag] = val
    if cur is not None:
        records.append(cur)
    return records


def parse_yaml_frontmatter(text: str) -> tuple[dict[str, Any], int]:
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}, 0
    end_idx = next((i for i in range(1, min(len(lines), 120)) if lines[i].strip() in {"---", "..."}), -1)
    if end_idx == -1:
        return {}, 0
    meta: dict[str, Any] = {}
    cur_key: str | None = None
    for line in lines[1:end_idx]:
        if not line.strip() or line.strip().startswith("#"):
            continue
        if (lm := re.match(r"^\s*-\s+(.+)$", line)) and cur_key:
            meta.setdefault(cur_key, []).append(lm.group(1).strip().strip("\"'"))
        elif km := re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line):
            k, v = km.group(1).strip().lower(), km.group(2).strip()
            if not v:
                meta[k], cur_key = [], k
            elif v.startswith("[") and v.endswith("]"):
                meta[k], cur_key = [x.strip().strip("\"'") for x in v[1:-1].split(",") if x.strip()], None
            else:
                meta[k], cur_key = v.strip("\"'"), None
    return meta, end_idx + 1


def extract_admin_directives(text: str, relpath: str) -> list[dict[str, Any]]:
    directives: list[dict[str, Any]] = []
    patterns = [
        ("supersedes", re.compile(r"(?:\b(?:supersedes|replaces|official\s+version\s+of|published\s+version\s+of)\b|替代|取代|正式版对应|替换为)", re.IGNORECASE)),
        ("alias_of", re.compile(r"(?:\b(?:alias\s+of|renamed\s+from|same\s+as|mirror\s+of|duplicate\s+of)\b|别名|更名自|原名为|同文件|重复副本)", re.IGNORECASE)),
        ("supplement_of", re.compile(r"(?:\b(?:supplement(?:ary)?\s+(?:of|for|to)|supporting\s+information\s+for|appendix\s+(?:of|for))\b|补充材料|附表对应|配套数据)", re.IGNORECASE)),
        ("deprecated", re.compile(r"(?:\b(?:deprecated|obsolete|superseded|do\s+not\s+use|archive\s+only)\b|已废弃|已过时|仅归档)", re.IGNORECASE)),
        ("version_note", re.compile(r"(?:\b(?:version\s+note|revision|v[1-9]|preprint|camera[- ]ready|version\s+of\s+record)\b|版本说明|修订版)", re.IGNORECASE)),
    ]
    for idx, line in enumerate(text.splitlines(), start=1):
        refs = [next(g for g in m.groups() if g) for m in FILE_REF_RE.finditer(line)]
        if not refs:
            continue
        for rel_type, pat in patterns:
            if pat.search(line):
                directives.append({"source_file": relpath, "line": idx, "relation": rel_type, "referenced_files": list(dict.fromkeys(refs)), "quote": snippet(line, 220)})
                break
    return directives


def extract_structured_metadata_from_text(
    text: str, relpath: str, ext: str, info_dict: dict[str, Any], extraction_method: str,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[str]]:
    meta: dict[str, Any] = {k: None for k in ("title", "authors", "year", "venue_or_journal", "doi", "arxiv_id", "keywords", "abstract_excerpt", "language")}
    prov: dict[str, dict[str, Any]] = {}
    headings: list[str] = []

    def set_f(field: str, val: Any, loc: str, quote: str, method: str = extraction_method) -> None:
        if val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, list) and not val):
            return
        if meta.get(field) is None:
            meta[field] = val
            prov[field] = {"source_file": relpath, "method": method, "locator": loc, "quote": snippet(quote, 200)}

    fm, body_start = parse_yaml_frontmatter(text)
    if fm:
        if isinstance(fm.get("title"), str):
            set_f("title", fm["title"], "yaml_frontmatter:title", f"title: {fm['title']}", "yaml_frontmatter")
        for ak in ("authors", "author"):
            if ak in fm:
                ra = fm[ak]
                alist = [str(x).strip() for x in ra if str(x).strip()] if isinstance(ra, list) else [x.strip() for x in re.split(r";|\band\b|、", str(ra)) if x.strip()]
                set_f("authors", alist, f"yaml_frontmatter:{ak}", f"{ak}: {ra}", "yaml_frontmatter")
        for yk in ("year", "date"):
            if yk in fm and (ym := YEAR_RE.search(str(fm[yk]))):
                set_f("year", int(ym.group(1)), f"yaml_frontmatter:{yk}", f"{yk}: {fm[yk]}", "yaml_frontmatter")
        for vk in ("journal", "venue", "booktitle", "conference", "publisher"):
            if isinstance(fm.get(vk), str):
                set_f("venue_or_journal", fm[vk], f"yaml_frontmatter:{vk}", f"{vk}: {fm[vk]}", "yaml_frontmatter")
        if "doi" in fm and (dm := DOI_RE.search(str(fm["doi"]))):
            set_f("doi", clean_doi(dm.group(1)), "yaml_frontmatter:doi", f"doi: {fm['doi']}", "yaml_frontmatter")
        for ark in ("arxiv", "arxiv_id", "eprint"):
            if ark in fm and (am := ARXIV_RE.search(str(fm[ark]))):
                set_f("arxiv_id", am.group(1), f"yaml_frontmatter:{ark}", f"{ark}: {fm[ark]}", "yaml_frontmatter")
        for kk in ("keywords", "tags"):
            if kk in fm:
                rk = fm[kk]
                set_f("keywords", rk if isinstance(rk, list) else [x.strip() for x in re.split(r"[,;；、]", str(rk)) if x.strip()], f"yaml_frontmatter:{kk}", f"{kk}: {rk}", "yaml_frontmatter")

    if info_dict:
        if len(info_dict.get("title", "")) >= 4:
            set_f("title", info_dict["title"], "embedded_properties:title", info_dict["title"], "embedded_properties")
        for ak in ("author", "creator"):
            if ak in info_dict and info_dict[ak].lower() not in {"unknown", "user", "admin", "microsoft word", "latex", "libreoffice"}:
                set_f("authors", [x.strip() for x in re.split(r";|\band\b|、", info_dict[ak]) if x.strip()], f"embedded_properties:{ak}", info_dict[ak], "embedded_properties")
        if "keywords" in info_dict:
            set_f("keywords", [x.strip() for x in re.split(r"[,;；、]", info_dict["keywords"]) if x.strip()], "embedded_properties:keywords", info_dict["keywords"], "embedded_properties")

    lines = text.splitlines()
    for idx, line in enumerate(lines, start=1):
        s = line.strip()
        if not s:
            continue
        if hm := re.match(r"^(#{1,4})\s+(.+)$", s):
            headings.append(hm.group(2).strip())
            if len(hm.group(1)) == 1 and idx <= 40:
                set_f("title", hm.group(2).strip(), f"line:{idx}", s)
        if ext == ".tex" or "\\title{" in s:
            if tm := re.search(r"\\title\{([^}]+)\}", s):
                set_f("title", normalize_whitespace(tm.group(1)), f"line:{idx}", s, "latex_header")
            if am := re.search(r"\\author\{([^}]+)\}", s):
                set_f("authors", [normalize_whitespace(x) for x in re.split(r"\\and|,|;", am.group(1)) if x.strip()], f"line:{idx}", s, "latex_header")
        lm = re.match(r"^(?:\*\*)?(Title|标题|题目|Authors?|作者|Year|Date|年份|Published|Journal|Venue|Conference|期刊|会议|DOI|arXiv|Keywords?|关键词|Abstract|摘要)(?:\*\*)?\s*[:：]\s*(.+)$", s, re.IGNORECASE)
        if lm and idx <= 120:
            kr, vr = lm.group(1).lower(), lm.group(2).strip().strip("*")
            if kr in {"title", "标题", "题目"}:
                set_f("title", vr, f"line:{idx}", s)
            elif kr in {"author", "authors", "作者"}:
                al = [x.strip() for x in re.split(r";|\band\b|、|，", vr) if x.strip()]
                if len(al) == 1 and "," in al[0]:
                    parts = [p.strip() for p in al[0].split(",") if p.strip()]
                    if len(parts) >= 2 and all(" " in p or "." in p for p in parts):
                        al = parts
                set_f("authors", al, f"line:{idx}", s)
            elif kr in {"year", "date", "年份", "published"} and (ym := YEAR_RE.search(vr)):
                set_f("year", int(ym.group(1)), f"line:{idx}", s)
            elif kr in {"journal", "venue", "conference", "期刊", "会议"}:
                set_f("venue_or_journal", vr, f"line:{idx}", s)
            elif kr == "doi" and (dm := DOI_RE.search(vr)):
                set_f("doi", clean_doi(dm.group(1)), f"line:{idx}", s)
            elif kr == "arxiv" and (am := ARXIV_RE.search(vr)):
                set_f("arxiv_id", am.group(1), f"line:{idx}", s)
            elif kr in {"keyword", "keywords", "关键词"}:
                set_f("keywords", [x.strip() for x in re.split(r"[,;；、]", vr) if x.strip()], f"line:{idx}", s)
            elif kr in {"abstract", "摘要"}:
                set_f("abstract_excerpt", snippet(vr, 400), f"line:{idx}", s)
        if idx <= 200:
            if meta["doi"] is None and (dm := DOI_RE.search(s)):
                set_f("doi", clean_doi(dm.group(1)), f"line:{idx}", s)
            if meta["arxiv_id"] is None and "arxiv" in s.lower() and (am := ARXIV_RE.search(s)):
                set_f("arxiv_id", am.group(1), f"line:{idx}", s)
        if meta["abstract_excerpt"] is None and re.match(r"^(?:#{1,3}\s*)?(?:abstract|摘要)\s*$", s, re.IGNORECASE):
            para: list[str] = []
            for j in range(idx, min(len(lines), idx + 10)):
                nxt = lines[j].strip()
                if not nxt:
                    if para:
                        break
                    continue
                if nxt.startswith("#"):
                    break
                para.append(nxt)
            if para:
                set_f("abstract_excerpt", snippet(" ".join(para), 400), f"line:{idx + 1}", " ".join(para))

    if meta["title"] is None and ext in {".pdf", ".docx", ".odt", ".md", ".txt", ".tex"}:
        start = max(body_start, 0)
        for idx, line in enumerate(lines[start : start + 15], start=start + 1):
            s = line.strip()
            if 8 <= len(s) <= 220 and not re.match(r"^(?:doi|arxiv|http|copyright|©|page\s+\d+|submitted|received|accepted)", s, re.IGNORECASE) and not (":" in s[:20] and not s.startswith("#")):
                set_f("title", s.lstrip("#").strip(), f"line:{idx}", s, "first_heading_line")
                break

    if meta["year"] is None:
        if meta["arxiv_id"]:
            yt = int(meta["arxiv_id"][:2])
            set_f("year", (2000 + yt if yt <= 35 else 1900 + yt), "derived_from:arxiv_id", f"arXiv:{meta['arxiv_id']}", "arxiv_id_year")
        else:
            for idx, line in enumerate(lines[:120], start=1):
                if re.search(r"(?:\b(?:published|copyright|©|accepted|proceedings|journal|vol\.|volume|preprint)\b|发表|出版)", line, re.IGNORECASE) and (ym := YEAR_RE.search(line)):
                    set_f("year", int(ym.group(1)), f"line:{idx}", line)
                    break

    if text.strip():
        cjk = sum(1 for ch in text[:4000] if "\u4e00" <= ch <= "\u9fff")
        lat = sum(1 for ch in text[:4000] if "a" <= ch.lower() <= "z")
        lang = "zh-en-mixed" if (cjk >= 20 and lat >= 40) else ("zh" if cjk >= 15 else ("en" if lat >= 20 else "unknown"))
        set_f("language", lang, "body_char_distribution", f"cjk={cjk}, latin={lat}", "script_detection")

    return meta, prov, headings


def inspect_file(path: Path, root_dir: Path, enable_ocr: bool = False) -> dict[str, Any]:
    relpath, ext = path.relative_to(root_dir).as_posix(), path.suffix.lower()
    record: dict[str, Any] = {
        "source_relpath": relpath, "filename": path.name, "extension": ext,
        "permissions_and_provenance": {
            "original_relpath": relpath, "mode_octal": None, "readable": False, "writable": False,
            "is_symlink": path.is_symlink(), "symlink_target": None, "size_bytes": None,
            "mtime_utc": None, "source_origin_hint": "unknown", "access_error": None,
        },
        "file_type": {
            "extension": ext or "(none)", "detected_magic": "unknown", "extension_mismatch_warning": None,
            "page_count": None, "encoding": None, "encoding_warnings": [],
            "is_empty": False, "is_corrupted": False, "is_encrypted": False, "ocr_needed": False, "ocr_used": False,
        },
        "sha256": None, "extraction_method": "none", "extracted_text": "", "text_length": 0,
        "headings": [], "raw_metadata": {}, "raw_provenance": {}, "structured_records": [],
        "admin_directives": [], "csv_columns": [], "csv_row_count": None, "json_top_keys": [], "warnings": [],
    }
    try:
        if path.is_symlink():
            try:
                record["permissions_and_provenance"]["symlink_target"] = os.readlink(path)
            except OSError:
                record["permissions_and_provenance"]["symlink_target"] = "(unreadable_symlink_target)"
        st = path.stat()
        record["permissions_and_provenance"].update({
            "mode_octal": oct(stat.S_IMODE(st.st_mode)), "size_bytes": st.st_size,
            "mtime_utc": dt.datetime.fromtimestamp(st.st_mtime, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "readable": os.access(path, os.R_OK), "writable": os.access(path, os.W_OK),
        })
    except OSError as exc:
        record["permissions_and_provenance"]["access_error"] = str(exc)
        record["warnings"].append(f"Stat/access error: {exc}")
        return record

    try:
        raw = path.read_bytes()
        record["permissions_and_provenance"]["readable"] = True
    except OSError as exc:
        record["permissions_and_provenance"].update({"readable": False, "access_error": str(exc)})
        record["warnings"].append(f"Permission denied: {exc}")
        return record

    record["sha256"] = hashlib.sha256(raw).hexdigest()
    if not raw:
        record["file_type"].update({"detected_magic": "empty_file", "is_empty": True})
        record["warnings"].append("Zero-byte empty file.")
        return record

    magic, mismatch = detect_magic(raw[:4096], ext)
    record["file_type"].update({"detected_magic": magic, "extension_mismatch_warning": mismatch})
    if mismatch:
        record["warnings"].append(mismatch)

    info_dict: dict[str, Any] = {}
    text, method = "", "none"
    if magic == "pdf":
        pr = extract_pdf(path, raw, enable_ocr=enable_ocr)
        text, info_dict, method = pr["text"], pr["info_dict"], pr["method"]
        record["file_type"].update({"page_count": pr["page_count"], "is_encrypted": pr["encrypted"], "is_corrupted": pr["corrupted"], "ocr_needed": pr["ocr_needed"], "ocr_used": pr["ocr_used"]})
        record["warnings"].extend(pr["warnings"])
    elif magic.startswith("office_"):
        off = extract_office_zip(path, ext)
        text, info_dict, method = off["text"], off["info_dict"], "openxml_xml"
        record["file_type"]["is_corrupted"] = off["corrupted"]
        record["warnings"].extend(off["warnings"])
    elif magic in {"text", "text_utf16", "html", "text_spoofed_as_pdf"}:
        text, enc, ew = decode_text_bytes(raw)
        record["file_type"].update({"encoding": enc, "encoding_warnings": ew})
        record["warnings"].extend(ew)
        method = "text_decode"
        if magic == "text_spoofed_as_pdf" or (ext == ".pdf" and magic != "pdf"):
            record["file_type"]["is_corrupted"] = True
    elif magic == "unknown_binary":
        record["file_type"]["is_corrupted"] = ext in TEXT_EXTENSIONS or ext == ".pdf"
        record["warnings"].append("Opaque binary file; text extraction skipped.")
        return record
    else:
        record["warnings"].append(f"Non-text binary format ({magic}).")
        return record

    record.update({"extraction_method": method, "extracted_text": text[:20000], "text_length": len(text)})

    if ext == ".bib" and text.strip():
        bibs = parse_bibtex(text)
        record["structured_records"] = bibs
        if len(bibs) == 1:
            for k in ("title", "author", "keywords"):
                if k in bibs[0]["fields"]:
                    info_dict[k] = bibs[0]["fields"][k]
    elif ext == ".ris" and text.strip():
        record["structured_records"] = parse_ris(text)
    elif ext in {".csv", ".tsv"} and text.strip():
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter="\t" if ext == ".tsv" else ","))
            if rows:
                record["csv_columns"], record["csv_row_count"] = [c.strip() for c in rows[0]], max(len(rows) - 1, 0)
        except csv.Error as exc:
            record["warnings"].append(f"CSV/TSV parse warning: {exc}")
    elif ext == ".json" and text.strip():
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                record["json_top_keys"] = sorted(str(k) for k in parsed.keys())
                if isinstance(parsed.get("title"), str):
                    info_dict["title"] = parsed["title"]
                if isinstance(parsed.get("authors"), list):
                    info_dict["author"] = "; ".join(str(x) for x in parsed["authors"])
                elif isinstance(parsed.get("author"), str):
                    info_dict["author"] = parsed["author"]
        except json.JSONDecodeError as exc:
            record["file_type"]["is_corrupted"] = True
            record["warnings"].append(f"Malformed JSON: {exc}")

    meta, prov, headings = extract_structured_metadata_from_text(text, relpath, ext, info_dict, method)

    if ext == ".json" and not record["file_type"]["is_corrupted"] and text.strip():
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                for jf, mf in (("year", "year"), ("journal", "venue_or_journal"), ("venue", "venue_or_journal"), ("doi", "doi"), ("arxiv_id", "arxiv_id")):
                    if meta.get(mf) is None and parsed.get(jf) is not None:
                        val = parsed[jf]
                        if mf == "year" and (ym := YEAR_RE.search(str(val))):
                            meta["year"], prov["year"] = int(ym.group(1)), {"source_file": relpath, "method": "json_key", "locator": f"$.{jf}", "quote": f"{jf}: {val}"}
                        elif mf == "doi" and (dm := DOI_RE.search(str(val))):
                            meta["doi"], prov["doi"] = clean_doi(dm.group(1)), {"source_file": relpath, "method": "json_key", "locator": f"$.{jf}", "quote": f"{jf}: {val}"}
                        elif mf not in {"year", "doi"}:
                            meta[mf], prov[mf] = str(val).strip(), {"source_file": relpath, "method": "json_key", "locator": f"$.{jf}", "quote": snippet(str(val), 160)}
                if meta.get("keywords") is None and isinstance(parsed.get("keywords"), list):
                    meta["keywords"] = [str(k).strip() for k in parsed["keywords"] if str(k).strip()]
                    prov["keywords"] = {"source_file": relpath, "method": "json_key", "locator": "$.keywords", "quote": snippet(str(parsed["keywords"]), 160)}
        except json.JSONDecodeError:
            pass

    if ext == ".bib" and len(record["structured_records"]) == 1:
        be = record["structured_records"][0]
        bf, bline = be["fields"], be["line"]
        if meta["year"] is None and "year" in bf and (ym := YEAR_RE.search(bf["year"])):
            meta["year"], prov["year"] = int(ym.group(1)), {"source_file": relpath, "method": "bibtex_field", "locator": f"line:{bline}:year", "quote": f"year = {{{bf['year']}}}"}
        for vk in ("journal", "booktitle"):
            if meta["venue_or_journal"] is None and vk in bf:
                meta["venue_or_journal"], prov["venue_or_journal"] = bf[vk], {"source_file": relpath, "method": "bibtex_field", "locator": f"line:{bline}:{vk}", "quote": f"{vk} = {{{bf[vk]}}}"}
        if meta["doi"] is None and "doi" in bf and (dm := DOI_RE.search(bf["doi"])):
            meta["doi"], prov["doi"] = clean_doi(dm.group(1)), {"source_file": relpath, "method": "bibtex_field", "locator": f"line:{bline}:doi", "quote": f"doi = {{{bf['doi']}}}"}

    if text.strip():
        record["admin_directives"] = extract_admin_directives(text, relpath)

    lt = text[:4000].lower()
    origin = (
        "arxiv_preprint" if (meta.get("arxiv_id") or "arxiv" in lt)
        else "preprint_server" if any(s in lt for s in ("biorxiv", "medrxiv", "chemrxiv"))
        else f"publisher_doi:{meta['doi'].split('/')[0]}" if meta.get("doi")
        else "bibliography_export" if ext in {".bib", ".ris"}
        else "local_admin_note" if record["admin_directives"]
        else "tabular_data_file" if ext in {".csv", ".tsv"}
        else "local_file"
    )
    record["permissions_and_provenance"]["source_origin_hint"] = origin
    record.update({"raw_metadata": meta, "raw_provenance": prov, "headings": headings[:20]})
    return record


def _resolve_dir(raw_val: str, base_dir: Path | None) -> Path | None:
    if not raw_val or not isinstance(raw_val, str):
        return None
    for cand in ([Path(raw_val)] + ([base_dir / raw_val] if base_dir is not None else [])):
        if cand.exists() and cand.is_dir():
            return cand.resolve()
    return None


def discover_input_dir(
    explicit_input_dir: Path | None = None,
    case_spec: dict[str, Any] | None = None,
    case_json_path: Path | None = None,
) -> tuple[Path, bool]:
    if explicit_input_dir is not None:
        return explicit_input_dir.resolve(), False
    base_dir = case_json_path.resolve().parent if case_json_path and case_json_path.exists() else None
    dir_keys = ("input_dir", "materials_dir", "library_dir", "files_dir", "source_dir", "data_dir", "documents_dir", "corpus_dir", "root_dir", "library_root", "materials_root", "source_root", "library_path", "input_path", "workspace_dir")

    if isinstance(case_spec, dict):
        for d in [case_spec] + [v for v in case_spec.values() if isinstance(v, dict)]:
            for k in dir_keys:
                if isinstance(d.get(k), str) and (cand := _resolve_dir(d[k], base_dir)):
                    return cand, (base_dir is not None and cand == base_dir)
        fpaths: list[Path] = []
        for lk in ("files", "documents", "materials", "inputs", "items"):
            if isinstance(case_spec.get(lk), list):
                for entry in case_spec[lk]:
                    rp = entry if isinstance(entry, str) else (entry.get("path") or entry.get("file") or entry.get("relpath") or entry.get("filepath") if isinstance(entry, dict) else None)
                    if isinstance(rp, str):
                        p = Path(rp) if Path(rp).is_absolute() or base_dir is None else (base_dir / rp)
                        if p.exists() and p.is_file():
                            fpaths.append(p.resolve())
        if fpaths:
            common = Path(os.path.commonpath([str(p.parent) for p in fpaths]))
            if common.exists() and common.is_dir():
                return common, (base_dir is not None and common == base_dir)

    if base_dir is not None and base_dir.exists():
        for sub in ("materials", "library", "files", "documents", "corpus", "data", "docs", "papers", "input_files", "archive"):
            cand = base_dir / sub
            if cand.exists() and cand.is_dir() and any(cand.rglob("*")):
                return cand.resolve(), False
        return base_dir.resolve(), True
    raise FileNotFoundError("Could not locate input directory; pass --input-dir or a valid --case-json.")


def extract_case_contract_fields(case_spec: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(case_spec, dict):
        return []
    contract = next((case_spec[k] for k in ("output_contract", "contract", "expected_output", "result_contract", "output_schema") if case_spec.get(k)), None)
    if contract is None and isinstance(case_spec.get("deliverables"), dict):
        contract = case_spec["deliverables"].get("result_json") or case_spec["deliverables"].get("output_contract")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(name: str, etype: str | None = None, desc: str | None = None) -> None:
        nm = name.strip()
        if nm and nm not in seen:
            seen.add(nm); out.append({"name": nm, "type": etype, "description": desc})

    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict) and item.get("name"):
                add(str(item["name"]), item.get("type"), item.get("description"))
    elif isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
        req = contract.get("required_fields") or contract.get("fields") or contract.get("required")
        if isinstance(req, list):
            for item in req:
                if isinstance(item, str):
                    pi = props.get(item, {}) if isinstance(props.get(item), dict) else {}
                    add(item, pi.get("type"), pi.get("description"))
                elif isinstance(item, dict) and item.get("name"):
                    add(str(item["name"]), item.get("type"), item.get("description"))
        elif isinstance(req, dict):
            for k, v in req.items():
                add(str(k), v.get("type") if isinstance(v, dict) else (v if isinstance(v, str) else None), v.get("description") if isinstance(v, dict) else None)
        else:
            meta_k = {"schema_version", "description", "title", "type", "additionalProperties", "properties", "$schema", "format", "file", "path"}
            for k, v in contract.items():
                if k in meta_k:
                    continue
                if isinstance(v, dict):
                    add(str(k), v.get("type"), v.get("description"))
                elif isinstance(v, str):
                    add(str(k), v if v.lower() in {"string", "array", "list", "object", "dict", "number", "integer", "boolean", "bool"} else None, v)
                else:
                    add(str(k))
    return out


def extract_case_id(case_spec: dict[str, Any] | None) -> str:
    if isinstance(case_spec, dict):
        for k in ("case_id", "id", "task_id", "case"):
            if case_spec.get(k):
                return str(case_spec[k])
    return "local-run"


def extract_case_questions(case_spec: dict[str, Any] | None) -> list[str]:
    if not isinstance(case_spec, dict):
        return []
    out: list[str] = []
    for k in ("questions", "queries", "search_queries", "audit_questions", "tasks"):
        if isinstance(case_spec.get(k), list):
            for q in case_spec[k]:
                txt = q if isinstance(q, str) else (q.get("question") or q.get("query") or q.get("prompt") or q.get("text") if isinstance(q, dict) else None)
                if isinstance(txt, str) and txt.strip():
                    out.append(txt.strip())
    return out


def scan_directory(
    input_dir: Path,
    enable_ocr: bool = False,
    exclude_root_control_files: bool = False,
    exclude_dirs: list[Path] | set[Path] | None = None,
) -> dict[str, Any]:
    input_dir = input_dir.resolve()
    excluded = {p.resolve() for p in (exclude_dirs or []) if p is not None}
    files: list[Path] = []
    if input_dir.exists() and input_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(input_dir):
            cur = Path(dirpath).resolve()
            dirnames.sort()
            dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".ipynb_checkpoints"} and (cur / d).resolve() not in excluded]
            for fname in sorted(filenames):
                if fname.endswith(".pyc") or (exclude_root_control_files and cur == input_dir and fname.lower() in CONTROL_FILENAMES):
                    continue
                files.append(cur / fname)
    records = [inspect_file(p, input_dir, enable_ocr=enable_ocr) for p in files]
    return {
        "schema_version": "1.0.0",
        "scanned_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "input_dir": str(input_dir),
        "exclude_root_control_files": exclude_root_control_files,
        "total_files": len(records),
        "records": records,
    }
