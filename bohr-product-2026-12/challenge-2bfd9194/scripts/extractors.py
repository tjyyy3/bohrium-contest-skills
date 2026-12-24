#!/usr/bin/env python3
"""extractors.py - multi-format content metadata, link, and admin-note extractors.

All extractors are stdlib-first with graceful optional acceleration for PDFs
(pypdf / PyMuPDF / pdftotext). Every extracted field carries provenance so
downstream manifests never confuse content-grounded facts with filename guesses.
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+?)(?=[\s,;)\]}>\"']|$)")
YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2}|2100)(?!\d)")
MD_LINK_RE = re.compile(
    r"(?<!!)\[([^\]]*)\]\((<[^>\r\n]+>|[^)\s]+)(?:\s+\"[^\"]*\")?\)"
    r"|!\[([^\]]*)\]\((<[^>\r\n]+>|[^)\s]+)(?:\s+\"[^\"]*\")?\)"
)
WIKI_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
FILE_TOKEN = r"(?:[`\"']([A-Za-z0-9_\u4e00-\u9fff./\\ ()+-]+\.[A-Za-z0-9]{1,8})[`\"']|([A-Za-z0-9_\u4e00-\u9fff./\\-]+\.[A-Za-z0-9]{1,8}))"

ADMIN_NAME_HINTS = (
    "changelog", "version", "release", "admin", "alias", "rename", "migration",
    "handoff", "readme", "notes", "errata", "manifest", "index", "catalog",
    "版本", "变更", "说明", "日志", "清单", "交接", "别名", "重命名",
)

PATH_COL_NAMES = {"path", "file", "filename", "file_name", "rel_path", "source", "source_path", "document", "文件", "文件名", "路径"}
ALIAS_FROM_COLS = {"alias", "old_name", "old_path", "former_name", "legacy_name", "legacy_path", "from", "alias_path", "别名", "旧名", "原文件名"}
ALIAS_TO_COLS = {"canonical", "canonical_name", "canonical_path", "new_name", "new_path", "target", "to", "current_name", "规范名", "新名", "目标文件"}
META_COL_MAP = {
    "title": "title", "标题": "title", "题名": "title",
    "author": "author", "authors": "author", "作者": "author", "creator": "author", "owner": "author",
    "year": "year", "年份": "year", "pub_year": "year",
    "date": "date", "日期": "date", "created": "date",
    "project": "project", "project_id": "project", "项目": "project", "项目号": "project", "课题": "project",
    "doi": "doi",
    "instrument": "instrument", "仪器": "instrument", "仪器型号": "instrument", "device": "instrument",
    "version": "version", "版本": "version", "ver": "version",
    "supersedes": "supersedes", "replaces": "supersedes", "替代": "supersedes", "前序版本": "supersedes",
    "retention": "retention_policy", "retention_policy": "retention_policy", "保存期限": "retention_policy",
    "access": "access_scope", "access_scope": "access_scope", "权限": "access_scope", "权限范围": "access_scope", "visibility": "access_scope",
    "source_origin": "source_origin", "origin": "source_origin", "来源": "source_origin", "provenance": "source_origin",
    "status": "lifecycle_status", "状态": "lifecycle_status",
    "tags": "tags", "keywords": "tags", "标签": "tags", "关键词": "tags",
    "notes": "notes", "note": "notes", "备注": "notes", "description": "notes",
    "doc_id": "doc_id", "record_id": "doc_id", "document_id": "doc_id", "编号": "doc_id",
}


def read_text_safely(path, max_bytes=2 * 1024 * 1024):
    """Read text up to max_bytes with deterministic encoding detection."""
    try:
        with open(path, "rb") as f:
            raw = f.read(max_bytes + 1)
    except OSError as exc:
        return None, "unreadable", False, str(exc)
    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
    if b"\x00" in raw[:65536]:
        return None, "binary", truncated, None
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig", truncated, None
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8"), "utf-8", truncated, None
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030"), "gb18030", truncated, None
    except UnicodeDecodeError:
        return None, "non-utf8", truncated, None


def _clean_doi(val):
    if not val:
        return None
    m = DOI_RE.search(str(val))
    return m.group(1).rstrip(".,;)") if m else None


def _extract_year(val):
    if not val:
        return None
    m = YEAR_RE.search(str(val))
    return m.group(1) if m else None


def _parse_simple_yaml_block(text):
    """Minimal stdlib YAML frontmatter / flat-mapping parser (no PyYAML required)."""
    data = {}
    current_list_key = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        list_m = re.match(r"^\s*-\s+(.*)$", line)
        if list_m and current_list_key:
            val = list_m.group(1).strip().strip("\"'")
            if isinstance(data.get(current_list_key), list):
                data[current_list_key].append(val)
            continue
        kv_m = re.match(r"^([A-Za-z0-9_\-\u4e00-\u9fff]+)\s*:\s*(.*)$", line)
        if not kv_m:
            current_list_key = None
            continue
        key = kv_m.group(1).strip().lower()
        val = kv_m.group(2).strip()
        if val == "":
            data[key] = []
            current_list_key = key
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [x.strip().strip("\"'") for x in inner.split(",") if x.strip()]
            data[key] = items
            current_list_key = None
        else:
            data[key] = val.strip("\"'")
            current_list_key = None
    return data


def extract_markdown(path, rel_path):
    """Extract frontmatter metadata, headings, links, and explicit directives from Markdown."""
    text, enc, truncated, err = read_text_safely(path)
    out = {
        "fields": {},
        "field_sources": {},
        "links": [],
        "relations": [],
        "diagnostics": [],
    }
    if err:
        out["diagnostics"].append({"code": "read_error", "message": err})
        return out
    if text is None:
        return out
    if truncated:
        out["diagnostics"].append({"code": "truncated_for_extraction", "message": "file exceeded 2MB extraction cap"})

    body = text
    body_start_line = 1
    if text.startswith("---\n") or text.startswith("---\r\n"):
        lines = text.splitlines()
        end_idx = None
        for idx in range(1, min(len(lines), 120)):
            if lines[idx].strip() in ("---", "..."):
                end_idx = idx
                break
        if end_idx is not None:
            fm = _parse_simple_yaml_block("\n".join(lines[1:end_idx]))
            body = "\n".join(lines[end_idx + 1:])
            body_start_line = end_idx + 2
            for raw_k, raw_v in fm.items():
                mapped = META_COL_MAP.get(raw_k, raw_k)
                if raw_v in (None, "", []):
                    continue
                if mapped in ("title", "author", "year", "date", "project", "doi", "instrument",
                              "version", "supersedes", "retention_policy", "access_scope",
                              "source_origin", "lifecycle_status", "tags", "notes", "doc_id"):
                    val = ", ".join(raw_v) if isinstance(raw_v, list) and mapped not in ("tags",) else raw_v
                    if mapped == "doi":
                        val = _clean_doi(val) or val
                    elif mapped == "year":
                        val = _extract_year(val) or str(val)
                    out["fields"][mapped] = val
                    out["field_sources"][mapped] = f"content:frontmatter:{rel_path}"
                elif raw_k in ("alias", "aliases", "former_name", "replaces"):
                    vals = raw_v if isinstance(raw_v, list) else [raw_v]
                    rel_type = "supersedes" if raw_k == "replaces" else "alias"
                    for item in vals:
                        if item:
                            out["relations"].append({
                                "type": rel_type,
                                "source": str(item),
                                "target": rel_path,
                                "source_file": rel_path,
                                "evidence": f"content:frontmatter:{rel_path}",
                            })
            if "supersedes" in out["fields"]:
                sup = out["fields"]["supersedes"]
                sup_list = sup if isinstance(sup, list) else [x.strip() for x in str(sup).split(",") if x.strip()]
                for s in sup_list:
                    out["relations"].append({
                        "type": "supersedes",
                        "source": s,
                        "target": rel_path,
                        "source_file": rel_path,
                        "evidence": f"content:frontmatter:{rel_path}",
                    })
            if "year" not in out["fields"] and "date" in out["fields"]:
                y = _extract_year(out["fields"]["date"])
                if y:
                    out["fields"]["year"] = y
                    out["field_sources"]["year"] = f"content:frontmatter_date:{rel_path}"
        else:
            out["diagnostics"].append({"code": "malformed_frontmatter", "message": "unclosed YAML frontmatter delimiter"})

    # Heading title & inline DOI & links
    in_code_fence = False
    for offset, line in enumerate(body.splitlines()):
        lineno = body_start_line + offset
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue
        if "title" not in out["fields"]:
            hm = re.match(r"^#\s+(.+)$", stripped)
            if hm:
                out["fields"]["title"] = hm.group(1).strip()
                out["field_sources"]["title"] = f"content:md_heading:{rel_path}:L{lineno}"
        if "doi" not in out["fields"]:
            d = _clean_doi(line)
            if d:
                out["fields"]["doi"] = d
                out["field_sources"]["doi"] = f"content:text_doi:{rel_path}:L{lineno}"
        for m in MD_LINK_RE.finditer(line):
            target = m.group(2) or m.group(4) or ""
            label = m.group(1) if m.group(2) else (m.group(3) or "")
            raw_clean = target.strip("<>").strip()
            if not raw_clean or raw_clean.startswith(("#", "http://", "https://", "mailto:", "data:", "ftp:", "tel:", "javascript:")):
                continue
            clean_target = raw_clean.split("#", 1)[0].split("?", 1)[0].strip()
            if clean_target:
                out["links"].append({
                    "source_file": rel_path,
                    "line": lineno,
                    "kind": "markdown_link",
                    "label": label,
                    "raw_target": clean_target,
                })
        for m in WIKI_LINK_RE.finditer(line):
            wt = m.group(1).strip()
            if wt:
                out["links"].append({
                    "source_file": rel_path,
                    "line": lineno,
                    "kind": "wiki_link",
                    "label": wt,
                    "raw_target": wt,
                })
    return out


def extract_bibtex(path, rel_path):
    """Parse BibTeX entries, file links, duplicates, and syntax diagnostics."""
    text, enc, truncated, err = read_text_safely(path)
    out = {"fields": {}, "field_sources": {}, "records": [], "links": [], "diagnostics": []}
    if err:
        out["diagnostics"].append({"code": "read_error", "message": err})
        return out
    if text is None:
        return out

    entries = []
    i = 0
    n = len(text)
    seen_keys = set()
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        lineno = text.count("\n", 0, at) + 1
        head_m = re.match(r"@([A-Za-z]+)\s*([{(])", text[at:])
        if not head_m:
            i = at + 1
            continue
        etype = head_m.group(1).lower()
        open_ch = head_m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        start_body = at + head_m.end()
        depth = 1
        j = start_body
        while j < n and depth > 0:
            ch = text[j]
            if ch == "\\" and j + 1 < n:
                j += 2
                continue
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
            j += 1
        if depth != 0:
            out["diagnostics"].append({
                "code": "malformed_bibtex",
                "line": lineno,
                "message": f"unclosed @{etype} entry starting at L{lineno}",
            })
            break
        raw_body = text[start_body:j - 1].strip()
        i = j
        if etype in ("comment", "preamble", "string"):
            continue
        comma = raw_body.find(",")
        if comma == -1:
            out["diagnostics"].append({
                "code": "malformed_bibtex",
                "line": lineno,
                "message": f"entry @{etype} at L{lineno} missing comma/fields",
            })
            continue
        citekey = raw_body[:comma].strip()
        if not citekey:
            out["diagnostics"].append({
                "code": "malformed_bibtex",
                "line": lineno,
                "message": f"entry @{etype} at L{lineno} missing citekey",
            })
        elif citekey in seen_keys:
            out["diagnostics"].append({
                "code": "duplicate_citekey",
                "line": lineno,
                "citekey": citekey,
                "message": f"duplicate BibTeX citekey '{citekey}' at L{lineno}",
            })
        else:
            seen_keys.add(citekey)

        fields_str = raw_body[comma + 1:]
        rec_fields = {}
        pos = 0
        fn = len(fields_str)
        while pos < fn:
            while pos < fn and fields_str[pos] in " \t\r\n,":
                pos += 1
            if pos >= fn:
                break
            km = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*", fields_str[pos:])
            if not km:
                break
            fkey = km.group(1).lower()
            pos += km.end()
            if pos >= fn:
                break
            if fields_str[pos] == "{":
                d = 1
                vstart = pos + 1
                pos += 1
                while pos < fn and d > 0:
                    if fields_str[pos] == "\\" and pos + 1 < fn:
                        pos += 2
                        continue
                    if fields_str[pos] == "{":
                        d += 1
                    elif fields_str[pos] == "}":
                        d -= 1
                    pos += 1
                fval = fields_str[vstart:pos - 1].strip()
            elif fields_str[pos] == '"':
                vstart = pos + 1
                pos += 1
                while pos < fn:
                    if fields_str[pos] == '"' and fields_str[pos - 1] != "\\":
                        break
                    pos += 1
                fval = fields_str[vstart:pos].strip()
                pos += 1
            else:
                vstart = pos
                while pos < fn and fields_str[pos] not in ",\r\n}":
                    pos += 1
                fval = fields_str[vstart:pos].strip()
            rec_fields[fkey] = re.sub(r"\s+", " ", fval).strip("{}")

        rec = {
            "source_file": rel_path,
            "line": lineno,
            "format": "bibtex",
            "entry_type": etype,
            "citekey": citekey,
            "title": rec_fields.get("title"),
            "author": rec_fields.get("author"),
            "year": _extract_year(rec_fields.get("year")),
            "doi": _clean_doi(rec_fields.get("doi")),
            "journal": rec_fields.get("journal") or rec_fields.get("booktitle"),
        }
        if not rec["title"]:
            out["diagnostics"].append({
                "code": "incomplete_bibtex_record",
                "line": lineno,
                "citekey": citekey,
                "message": f"BibTeX record '{citekey}' missing title",
            })
        file_field = rec_fields.get("file") or rec_fields.get("localfile") or rec_fields.get("pdf")
        if file_field:
            for seg in file_field.split(";"):
                seg = seg.strip()
                if not seg:
                    continue
                # JabRef/Zotero style: desc:path/to/file.pdf:PDF (respect escaped colons \:)
                parts = re.split(r"(?<!\\):", seg)
                candidate = parts[1].strip() if len(parts) >= 3 and parts[1].strip() else seg
                candidate = candidate.replace("\\:", ":").strip()
                if candidate and not candidate.startswith(("http://", "https://")):
                    out["links"].append({
                        "source_file": rel_path,
                        "line": lineno,
                        "kind": "bibtex_file",
                        "label": citekey,
                        "raw_target": candidate,
                    })
        entries.append(rec)

    out["records"] = entries
    out["fields"]["record_count"] = len(entries)
    out["field_sources"]["record_count"] = f"content:bibtex:{rel_path}"
    if len(entries) == 1:
        for k in ("title", "author", "year", "doi"):
            if entries[0].get(k):
                out["fields"][k] = entries[0][k]
                out["field_sources"][k] = f"content:bibtex:{rel_path}:L{entries[0]['line']}"
    elif entries:
        years = sorted({e["year"] for e in entries if e.get("year")})
        if years:
            out["fields"]["year"] = years[-1]
            out["field_sources"]["year"] = f"content:bibtex_latest_year:{rel_path}"
    return out


def extract_ris(path, rel_path):
    """Parse RIS bibliographic records, local links, and malformed record diagnostics."""
    text, enc, truncated, err = read_text_safely(path)
    out = {"fields": {}, "field_sources": {}, "records": [], "links": [], "diagnostics": []}
    if err:
        out["diagnostics"].append({"code": "read_error", "message": err})
        return out
    if text is None:
        return out

    records = []
    cur = None
    cur_line = None
    tag_re = re.compile(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$")
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip("\r\n")
        if not line.strip():
            continue
        m = tag_re.match(line)
        if not m:
            if cur is not None:
                continue
            out["diagnostics"].append({
                "code": "malformed_ris_line",
                "line": lineno,
                "message": f"unrecognized RIS line outside record at L{lineno}",
            })
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            if cur is not None:
                out["diagnostics"].append({
                    "code": "malformed_ris_unclosed",
                    "line": cur_line,
                    "message": f"RIS record starting at L{cur_line} missing ER terminator before L{lineno}",
                })
                records.append(cur)
            cur = {"source_file": rel_path, "line": lineno, "format": "ris", "entry_type": val, "authors": [], "links": []}
            cur_line = lineno
        elif tag == "ER":
            if cur is None:
                out["diagnostics"].append({"code": "malformed_ris_stray_er", "line": lineno, "message": f"stray ER tag at L{lineno}"})
            else:
                records.append(cur)
                cur = None
                cur_line = None
        else:
            if cur is None:
                out["diagnostics"].append({"code": "malformed_ris_orphan_tag", "line": lineno, "message": f"tag {tag} before TY at L{lineno}"})
                continue
            if tag in ("TI", "T1") and not cur.get("title"):
                cur["title"] = val
            elif tag in ("AU", "A1"):
                if val:
                    cur["authors"].append(val)
            elif tag in ("PY", "Y1", "DA") and not cur.get("year"):
                cur["year"] = _extract_year(val)
            elif tag == "DO" and not cur.get("doi"):
                cur["doi"] = _clean_doi(val) or val
            elif tag in ("JO", "T2", "JF") and not cur.get("journal"):
                cur["journal"] = val
            elif tag in ("L1", "L2", "LK"):
                target = re.sub(r"^file://", "", val, flags=re.I).strip()
                if target and not target.startswith(("http://", "https://")):
                    out["links"].append({
                        "source_file": rel_path,
                        "line": lineno,
                        "kind": f"ris_{tag.lower()}",
                        "label": cur.get("title") or f"ris_L{cur_line}",
                        "raw_target": target,
                    })
    if cur is not None:
        out["diagnostics"].append({
            "code": "malformed_ris_unclosed",
            "line": cur_line,
            "message": f"RIS record starting at L{cur_line} reached EOF without ER terminator",
        })
        records.append(cur)

    norm_records = []
    for r in records:
        rec = {
            "source_file": r["source_file"],
            "line": r["line"],
            "format": "ris",
            "entry_type": r["entry_type"],
            "title": r.get("title"),
            "author": "; ".join(r["authors"]) if r["authors"] else None,
            "year": r.get("year"),
            "doi": r.get("doi"),
            "journal": r.get("journal"),
        }
        if not rec["title"]:
            out["diagnostics"].append({
                "code": "incomplete_ris_record",
                "line": r["line"],
                "message": f"RIS record at L{r['line']} missing title",
            })
        norm_records.append(rec)

    out["records"] = norm_records
    out["fields"]["record_count"] = len(norm_records)
    out["field_sources"]["record_count"] = f"content:ris:{rel_path}"
    if len(norm_records) == 1:
        for k in ("title", "author", "year", "doi"):
            if norm_records[0].get(k):
                out["fields"][k] = norm_records[0][k]
                out["field_sources"][k] = f"content:ris:{rel_path}:L{norm_records[0]['line']}"
    elif norm_records:
        years = sorted({r["year"] for r in norm_records if r.get("year")})
        if years:
            out["fields"]["year"] = years[-1]
            out["field_sources"]["year"] = f"content:ris_latest_year:{rel_path}"
    return out


def _decode_pdf_str(raw_bytes):
    if raw_bytes.startswith(b"<") and raw_bytes.endswith(b">"):
        hex_str = re.sub(rb"\s+", b"", raw_bytes[1:-1])
        if len(hex_str) % 2 == 1:
            hex_str += b"0"
        try:
            data = bytes.fromhex(hex_str.decode("ascii"))
            if data.startswith(b"\xfe\xff"):
                return data[2:].decode("utf-16-be", errors="replace").strip()
            return data.decode("utf-8", errors="replace").strip()
        except ValueError:
            return ""
    inner = raw_bytes[1:-1] if raw_bytes.startswith(b"(") and raw_bytes.endswith(b")") else raw_bytes
    inner = inner.replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
    if inner.startswith(b"\xfe\xff"):
        return inner[2:].decode("utf-16-be", errors="replace").strip()
    try:
        return inner.decode("utf-8").strip()
    except UnicodeDecodeError:
        return inner.decode("latin-1", errors="replace").strip()


def extract_pdf(path, rel_path):
    """Extract PDF metadata and text cues using optional libs with stdlib fallback."""
    out = {"fields": {}, "field_sources": {}, "diagnostics": [], "extractor": None}
    try:
        with open(path, "rb") as f:
            head = f.read(1024 * 1024)  # first 1 MB for header & info inspection
    except OSError as exc:
        out["diagnostics"].append({"code": "read_error", "message": str(exc)})
        return out
    if not head.startswith(b"%PDF-"):
        out["diagnostics"].append({"code": "corrupt_pdf", "message": "missing %PDF- header"})
        return out

    text_snippet = ""
    info_fields = {}

    # 1. Try pypdf / PyPDF2 if installed
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(path))
            out["extractor"] = mod_name
            encrypted = bool(getattr(reader, "is_encrypted", False))
            if encrypted:
                try:
                    if reader.decrypt(""):
                        encrypted = False
                except Exception:
                    pass
            if encrypted:
                out["diagnostics"].append({"code": "encrypted_pdf", "message": "PDF is encrypted"})
            else:
                meta = reader.metadata or {}
                for pdf_k, dest_k in (("/Title", "title"), ("/Author", "author"), ("/CreationDate", "date")):
                    val = meta.get(pdf_k)
                    if val:
                        info_fields[dest_k] = str(val).strip()
                out["fields"]["page_count"] = len(reader.pages)
                out["field_sources"]["page_count"] = f"content:{mod_name}:{rel_path}"
                chunks = []
                for p in reader.pages[:3]:
                    t = p.extract_text() or ""
                    if t.strip():
                        chunks.append(t)
                text_snippet = "\n".join(chunks)[:8000]
            break
        except Exception:
            continue

    # 1b. Try PyMuPDF (fitz) if installed and no text yet
    if not text_snippet:
        try:
            fitz = __import__("fitz")
            doc = fitz.open(str(path))
            try:
                if getattr(doc, "needs_pass", False):
                    if not any(d["code"] == "encrypted_pdf" for d in out["diagnostics"]):
                        out["diagnostics"].append({"code": "encrypted_pdf", "message": "PDF is encrypted"})
                else:
                    out["extractor"] = out["extractor"] or "pymupdf"
                    meta = doc.metadata or {}
                    for fitz_k, dest_k in (("title", "title"), ("author", "author"), ("creationDate", "date")):
                        val = meta.get(fitz_k)
                        if val and dest_k not in info_fields:
                            info_fields[dest_k] = str(val).strip()
                    if "page_count" not in out["fields"]:
                        out["fields"]["page_count"] = len(doc)
                        out["field_sources"]["page_count"] = f"content:pymupdf:{rel_path}"
                    chunks = [doc[i].get_text() or "" for i in range(min(3, len(doc)))]
                    text_snippet = "\n".join(c for c in chunks if c.strip())[:8000]
            finally:
                doc.close()
        except Exception:
            pass

    # 2. Try pdftotext if no text yet and binary available
    if not text_snippet and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-l", "3", str(path), "-"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                text_snippet = proc.stdout[:8000]
                out["extractor"] = out["extractor"] or "pdftotext"
        except Exception:
            pass

    # 3. Deterministic stdlib PDF /Info + text fallback (always checks tail too if needed)
    if not info_fields or not out["extractor"]:
        out["extractor"] = out["extractor"] or "stdlib_pdf_info"
        blob = head
        try:
            size = os.path.getsize(path)
            if size > len(head):
                with open(path, "rb") as f:
                    f.seek(max(0, size - 262144))
                    blob = head + b"\n" + f.read(262144)
        except OSError:
            pass
        if b"/Encrypt" in blob:
            out["diagnostics"].append({"code": "encrypted_pdf", "message": "PDF contains /Encrypt dictionary"})
        for pdf_k, dest_k in ((b"Title", "title"), (b"Author", "author"), (b"CreationDate", "date"), (b"Subject", "notes")):
            if dest_k in info_fields:
                continue
            m = re.search(rb"/" + pdf_k + rb"\s*(\((?:\\.|[^()\\])*\)|<[0-9A-Fa-f\s]+>)", blob)
            if m:
                val = _decode_pdf_str(m.group(1))
                if val:
                    info_fields[dest_k] = val
        if "page_count" not in out["fields"]:
            pages = len(re.findall(rb"/Type\s*/Page\b", blob))
            if pages > 0:
                out["fields"]["page_count"] = pages
                out["field_sources"]["page_count"] = f"content:stdlib_pdf:{rel_path}"
        if not text_snippet:
            # Scan literal text runs inside uncompressed content streams
            literals = re.findall(rb"\(([\x20-\x7e]{6,200})\)", blob)
            if literals:
                text_snippet = "\n".join(x.decode("latin-1", errors="ignore") for x in literals[:80])

    for k, v in info_fields.items():
        if k == "date":
            y = _extract_year(v)
            if y and "year" not in out["fields"]:
                out["fields"]["year"] = y
                out["field_sources"]["year"] = f"content:pdf_info:{rel_path}"
        else:
            out["fields"][k] = v
            out["field_sources"][k] = f"content:pdf_info:{rel_path}"

    if text_snippet:
        doi = _clean_doi(text_snippet)
        if doi:
            out["fields"]["doi"] = doi
            out["field_sources"]["doi"] = f"content:pdf_text:{rel_path}"
        if "year" not in out["fields"]:
            y = _extract_year(text_snippet[:1500])
            if y:
                out["fields"]["year"] = y
                out["field_sources"]["year"] = f"content:pdf_text:{rel_path}"
    else:
        out["diagnostics"].append({
            "code": "pdf_no_extractable_text",
            "message": "no extractable text layer found (may be scanned or compressed without pypdf/pdftotext)",
        })
    return out


def extract_companion_table(path, rel_path, ext):
    """Extract companion metadata rows, alias maps, and version links from CSV/TSV/JSON/YAML."""
    text, enc, truncated, err = read_text_safely(path)
    out = {"row_metadata": [], "relations": [], "links": [], "diagnostics": [], "is_companion_table": False}
    if err or text is None:
        if err:
            out["diagnostics"].append({"code": "read_error", "message": err})
        return out

    rows = []
    src_kind = "companion_table"
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=delim)
            if not reader.fieldnames:
                return out
            for idx, r in enumerate(reader, 2):
                if None in r:
                    out["diagnostics"].append({
                        "code": "malformed_csv_row",
                        "line": idx,
                        "message": f"extra columns at row {idx} in {rel_path}",
                    })
                clean = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v)
                         for k, v in r.items() if k is not None}
                rows.append((idx, clean))
        except csv.Error as exc:
            out["diagnostics"].append({"code": "malformed_csv", "message": str(exc)})
            return out
    elif ext == ".json":
        src_kind = "companion_json"
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            out["diagnostics"].append({"code": "malformed_json", "message": str(exc)})
            return out
        if isinstance(obj, list):
            for idx, item in enumerate(obj, 1):
                if isinstance(item, dict):
                    rows.append((idx, {str(k).strip().lower(): v for k, v in item.items()}))
        elif isinstance(obj, dict):
            # Support {"aliases": {...}} or {"files": [...]} or {"records": [...]} or {"metadata": [...]}
            if isinstance(obj.get("aliases"), dict):
                out["is_companion_table"] = True
                for old_k, new_v in obj["aliases"].items():
                    if isinstance(new_v, str) and new_v.strip():
                        out["relations"].append({
                            "type": "alias",
                            "source": str(old_k).strip(),
                            "target": new_v.strip(),
                            "evidence": f"{src_kind}:{rel_path}#aliases",
                        })
            for list_key in ("files", "records", "items", "metadata", "documents", "entries", "aliases", "versions"):
                val = obj.get(list_key)
                if isinstance(val, list):
                    for idx, item in enumerate(val, 1):
                        if isinstance(item, dict):
                            rows.append((idx, {str(k).strip().lower(): v for k, v in item.items()}))
            if not rows:
                # Support {filepath: {meta_fields...}} mapping objects
                dict_vals = [(k, v) for k, v in obj.items() if isinstance(v, dict)]
                if dict_vals and any(set(str(mk).lower() for mk in v.keys()) & set(META_COL_MAP.keys()) for _, v in dict_vals[:5]):
                    for idx, (fp_k, meta_v) in enumerate(dict_vals, 1):
                        rec = {"path": str(fp_k).strip()}
                        rec.update({str(mk).strip().lower(): mv for mk, mv in meta_v.items()})
                        rows.append((idx, rec))
    elif ext in (".yaml", ".yml"):
        src_kind = "companion_yaml"
        parsed_yaml = None
        try:
            yaml_mod = __import__("yaml")
            parsed_yaml = yaml_mod.safe_load(text)
        except Exception:
            parsed_yaml = None
        if isinstance(parsed_yaml, list):
            for idx, item in enumerate(parsed_yaml, 1):
                if isinstance(item, dict):
                    rows.append((idx, {str(k).strip().lower(): v for k, v in item.items()}))
        elif isinstance(parsed_yaml, dict):
            if isinstance(parsed_yaml.get("aliases"), dict):
                out["is_companion_table"] = True
                for old_k, new_v in parsed_yaml["aliases"].items():
                    if isinstance(new_v, str) and new_v.strip():
                        out["relations"].append({
                            "type": "alias",
                            "source": str(old_k).strip(),
                            "target": new_v.strip(),
                            "source_file": rel_path,
                            "evidence": f"{src_kind}:{rel_path}#aliases",
                        })
            for list_key in ("files", "records", "items", "metadata", "documents", "entries", "aliases", "versions"):
                val = parsed_yaml.get(list_key)
                if isinstance(val, list):
                    for idx, item in enumerate(val, 1):
                        if isinstance(item, dict):
                            rows.append((idx, {str(k).strip().lower(): v for k, v in item.items()}))
            if not rows and any(str(k).lower() in PATH_COL_NAMES or str(k).lower() in ALIAS_FROM_COLS for k in parsed_yaml):
                rows.append((1, {str(k).strip().lower(): v for k, v in parsed_yaml.items()}))
        else:
            # Stdlib fallback for YAML list-of-dicts or flat mapping
            cur_item = None
            item_idx = 0
            for raw_line in text.splitlines():
                stripped = raw_line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                m_item = re.match(r"^\s*-\s+([A-Za-z0-9_\-\u4e00-\u9fff]+)\s*:\s*(.*)$", raw_line)
                if m_item:
                    if cur_item:
                        rows.append((item_idx, cur_item))
                    item_idx += 1
                    cur_item = {m_item.group(1).strip().lower(): m_item.group(2).strip().strip("\"'")}
                    continue
                if cur_item is not None:
                    m_sub = re.match(r"^\s+([A-Za-z0-9_\-\u4e00-\u9fff]+)\s*:\s*(.*)$", raw_line)
                    if m_sub:
                        cur_item[m_sub.group(1).strip().lower()] = m_sub.group(2).strip().strip("\"'")
                        continue
            if cur_item:
                rows.append((item_idx, cur_item))
            if not rows:
                flat = _parse_simple_yaml_block(text)
                if any(k in PATH_COL_NAMES or k in ALIAS_FROM_COLS for k in flat):
                    rows.append((1, flat))

    if not rows:
        return out

    # Check if rows carry file/alias columns
    sample_keys = set()
    for _, r in rows[:5]:
        sample_keys.update(r.keys())
    has_path_col = bool(sample_keys & PATH_COL_NAMES)
    has_alias_cols = bool((sample_keys & ALIAS_FROM_COLS) and (sample_keys & ALIAS_TO_COLS))
    has_meta_cols = bool(sample_keys & set(META_COL_MAP.keys()))
    if not ((has_path_col and (has_meta_cols or has_alias_cols)) or has_alias_cols):
        return out

    out["is_companion_table"] = True
    for row_num, r in rows:
        ref_path = None
        for k in PATH_COL_NAMES:
            if r.get(k):
                ref_path = str(r[k]).strip()
                break
        alias_from = None
        for k in ALIAS_FROM_COLS:
            if r.get(k):
                alias_from = str(r[k]).strip()
                break
        alias_to = None
        for k in ALIAS_TO_COLS:
            if r.get(k):
                alias_to = str(r[k]).strip()
                break

        ev = f"{src_kind}:{rel_path}:row{row_num}"
        if alias_from and (alias_to or ref_path):
            tgt = alias_to or ref_path
            out["relations"].append({
                "type": "alias",
                "source": alias_from,
                "target": tgt,
                "source_file": rel_path,
                "evidence": ev,
            })
            out["links"].append({"source_file": rel_path, "line": row_num, "kind": "companion_alias", "label": alias_from, "raw_target": tgt})

        target_key = ref_path or alias_to
        if target_key:
            out["links"].append({"source_file": rel_path, "line": row_num, "kind": "companion_ref", "label": f"row{row_num}", "raw_target": target_key})
            fields = {}
            field_sources = {}
            for raw_k, raw_v in r.items():
                if raw_k in PATH_COL_NAMES or raw_v in (None, "", []):
                    continue
                mapped = META_COL_MAP.get(raw_k)
                if not mapped:
                    continue
                val = raw_v
                if mapped == "doi":
                    val = _clean_doi(val) or str(val)
                elif mapped == "year":
                    val = _extract_year(val) or str(val)
                fields[mapped] = val
                field_sources[mapped] = ev
            if "supersedes" in fields and fields["supersedes"]:
                out["relations"].append({
                    "type": "supersedes",
                    "source": str(fields["supersedes"]).strip(),
                    "target": target_key,
                    "source_file": rel_path,
                    "evidence": ev,
                })
            if fields:
                out["row_metadata"].append({
                    "target_ref": target_key,
                    "source_file": rel_path,
                    "fields": fields,
                    "field_sources": field_sources,
                    "evidence": ev,
                })
    return out


def _pick_file_token(match, first_group_idx):
    """Extract matched filename from a 2-group FILE_TOKEN capture (quoted/backticked or bare)."""
    return (match.group(first_group_idx) or match.group(first_group_idx + 1) or "").strip()


def extract_admin_notes(path, rel_path):
    """Extract version supersession, rename/alias, and deprecation directives from admin notes."""
    text, enc, truncated, err = read_text_safely(path)
    out = {"relations": [], "links": [], "diagnostics": []}
    if err or text is None:
        return out

    low_name = Path(rel_path).name.lower()
    is_admin_file = any(h in low_name for h in ADMIN_NAME_HINTS)

    # Patterns for explicit version/alias/rename notes (support both bare and `backticked`/"quoted" filenames)
    p_arrow = re.compile(rf"{FILE_TOKEN}\s*(->|=>|→|替换为|更名为|重命名为)\s*{FILE_TOKEN}")
    p_sup = re.compile(rf"(?i){FILE_TOKEN}\s+(?:supersedes|replaces|overrides|替代|取代)\s+{FILE_TOKEN}")
    p_sup_dir = re.compile(rf"(?i)(?:supersedes|replaces|替代)\s*[:：]\s*{FILE_TOKEN}")
    p_alias = re.compile(rf"(?i)(?:alias|别名)\s*[:：]\s*{FILE_TOKEN}\s*(?:=|->|=>|→|为|is)\s*{FILE_TOKEN}")
    p_rename = re.compile(rf"(?i)(?:renamed|moved|重命名)\s+(?:from\s+)?{FILE_TOKEN}\s+(?:to|->|=>|→|为)\s+{FILE_TOKEN}")
    p_dep = re.compile(rf"(?i)(?:deprecated|obsolete|superseded|废弃|作废)\s*[:：]\s*{FILE_TOKEN}")

    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        ev = f"admin_note:{rel_path}:L{lineno}"
        m = p_sup.search(line)
        if m:
            new_f = _pick_file_token(m, 1)
            old_f = _pick_file_token(m, 3)
            out["relations"].append({"type": "supersedes", "source": old_f, "target": new_f, "source_file": rel_path, "evidence": ev, "raw_line": line})
            out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "supersedes_src", "raw_target": old_f})
            out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "supersedes_tgt", "raw_target": new_f})
            continue
        m = p_alias.search(line)
        if m:
            src_f = _pick_file_token(m, 1)
            tgt_f = _pick_file_token(m, 3)
            out["relations"].append({"type": "alias", "source": src_f, "target": tgt_f, "source_file": rel_path, "evidence": ev, "raw_line": line})
            out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "alias_tgt", "raw_target": tgt_f})
            continue
        m = p_rename.search(line)
        if m:
            src_f = _pick_file_token(m, 1)
            tgt_f = _pick_file_token(m, 3)
            out["relations"].append({"type": "renamed_to", "source": src_f, "target": tgt_f, "source_file": rel_path, "evidence": ev, "raw_line": line})
            out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "rename_tgt", "raw_target": tgt_f})
            continue
        if is_admin_file:
            m = p_arrow.search(line)
            if m:
                src_f = _pick_file_token(m, 1)
                op_tok = m.group(3)
                tgt_f = _pick_file_token(m, 4)
                if op_tok in ("更名为", "重命名为"):
                    out["relations"].append({"type": "renamed_to", "source": src_f, "target": tgt_f, "source_file": rel_path, "evidence": ev, "raw_line": line})
                    out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "rename_tgt", "raw_target": tgt_f})
                else:
                    out["relations"].append({"type": "supersedes", "source": src_f, "target": tgt_f, "source_file": rel_path, "evidence": ev, "raw_line": line})
                    out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "arrow_src", "raw_target": src_f})
                    out["links"].append({"source_file": rel_path, "line": lineno, "kind": "admin_note_ref", "label": "arrow_tgt", "raw_target": tgt_f})
                continue
        m = p_dep.search(line)
        if m:
            dep_f = _pick_file_token(m, 1)
            out["relations"].append({"type": "deprecated", "source": dep_f, "target": None, "source_file": rel_path, "evidence": ev, "raw_line": line})
            continue
        if is_admin_file:
            m = p_sup_dir.search(line)
            if m:
                sup_f = _pick_file_token(m, 1)
                out["relations"].append({"type": "supersedes_hint", "source": sup_f, "target": rel_path, "source_file": rel_path, "evidence": ev, "raw_line": line})
    return out


def inspect_zip_archive(path, rel_path, max_members=2000, max_uncompressed_bytes=512 * 1024 * 1024):
    """Safely inspect a .zip archive for members, corruption, zip-slip, and zip-bomb risks."""
    out = {"members": [], "diagnostics": [], "safe_to_unpack": True}
    try:
        with zipfile.ZipFile(path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                out["diagnostics"].append({"code": "corrupt_archive_member", "member": bad, "message": f"CRC error in zip member {bad}"})
                out["safe_to_unpack"] = False
            infos = zf.infolist()
            total_uncompressed = 0
            for idx, info in enumerate(infos):
                if idx >= max_members:
                    out["diagnostics"].append({"code": "archive_member_limit", "message": f"archive exceeds {max_members} members"})
                    out["safe_to_unpack"] = False
                    break
                name = info.filename
                total_uncompressed += info.file_size
                norm = name.replace("\\", "/")
                is_unsafe = (
                    norm.startswith("/")
                    or re.match(r"^[A-Za-z]:", norm) is not None
                    or ".." in [p for p in norm.split("/") if p]
                )
                if is_unsafe:
                    out["diagnostics"].append({"code": "unsafe_archive_member", "member": name, "message": f"zip-slip path rejected: {name}"})
                    out["safe_to_unpack"] = False
                out["members"].append({
                    "name": name,
                    "size": info.file_size,
                    "compressed_size": info.compress_size,
                    "is_dir": info.is_dir(),
                    "unsafe_path": is_unsafe,
                })
            if total_uncompressed > max_uncompressed_bytes:
                out["diagnostics"].append({"code": "zip_bomb_risk", "message": f"uncompressed size {total_uncompressed} exceeds limit"})
                out["safe_to_unpack"] = False
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        out["diagnostics"].append({"code": "corrupt_archive", "message": str(exc)})
        out["safe_to_unpack"] = False
    return out
