"""Input discovery and multi-format manuscript/bibliography/source parsers.

Stdlib-first with graceful optional support for pdftotext/pypdf/python-docx.
Never fabricates missing bibliographic fields or source text.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DOI_FIND_RE = re.compile(r"(?:https?://(?:dx\.)?doi\.org/|doi\s*[:：]\s*)?(10\.\d{4,9}/[^\s\"'<>\]\)},;]+)", re.IGNORECASE)
ARXIV_FIND_RE = re.compile(r"(?:arxiv\s*[:：]\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+/\d{7}(?:v\d+)?)", re.IGNORECASE)
PMID_FIND_RE = re.compile(r"(?:pmid\s*[:：]\s*)(\d{6,9})\b", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(1[89]\d{2}|20[0-3]\d)\b")

PREPRINT_HINTS = (
    "arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn", "preprint",
    "corr", "research square", "osf preprints", "chinaxiv",
)


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def read_text_safe(path: Path) -> Tuple[str, Optional[str]]:
    """Read text trying UTF-8-SIG, UTF-8, GB18030, Latin-1 without crashing."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return "", f"Failed to read {path.name}: {exc}"
    if b"\x00" in raw[:4096] and path.suffix.lower() not in {".docx", ".pdf"}:
        return "", f"Binary or corrupted byte stream detected in {path.name}"
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            warn = None if enc in ("utf-8-sig", "utf-8") else f"Decoded {path.name} using fallback encoding {enc}"
            return text, warn
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), f"Decoded {path.name} with replacement characters"


def extract_doi_from_text(raw: str) -> str:
    """Extract a DOI pattern from free text; returns '' if none is present."""
    if not raw:
        return ""
    m = DOI_FIND_RE.search(raw)
    if not m:
        return ""
    return m.group(1).rstrip(".,;)]}")


def clean_doi(raw: str, from_explicit_field: bool = True) -> str:
    """Clean an explicit DOI field (preserving malformed values for audit) or extract from text."""
    if not raw:
        return ""
    extracted = extract_doi_from_text(raw)
    if extracted:
        return extracted
    if not from_explicit_field:
        return ""
    val = raw.strip()
    val = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", val, flags=re.IGNORECASE)
    val = re.sub(r"^doi\s*[:：]\s*", "", val, flags=re.IGNORECASE)
    return val.rstrip(".,;)]}")


def clean_arxiv(raw: str) -> str:
    if not raw:
        return ""
    m = ARXIV_FIND_RE.search(raw)
    if m:
        return re.sub(r"v\d+$", "", m.group(1).strip(), flags=re.IGNORECASE)
    stripped = raw.strip()
    if re.fullmatch(r"\d{4}\.\d{4,5}(?:v\d+)?", stripped, flags=re.IGNORECASE):
        return re.sub(r"v\d+$", "", stripped, flags=re.IGNORECASE)
    return ""


def clean_pmid(raw: str) -> str:
    if not raw:
        return ""
    m = PMID_FIND_RE.search(raw)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d{6,9}", raw.strip()):
        return raw.strip()
    return ""


def strip_latex(text: str) -> str:
    if not text:
        return ""
    out = text
    out = re.sub(r"\\&", "&", out)
    out = re.sub(r"\\%", "%", out)
    out = re.sub(r"\\(?:emph|textit|textbf|mathrm|text)\{([^{}]*)\}", r"\1", out)
    out = out.replace("{", "").replace("}", "")
    out = re.sub(r"\s+", " ", out).strip()
    return out


def normalize_entry_type(raw_type: str, venue: str = "", doi: str = "", arxiv_id: str = "", url: str = "") -> str:
    rt = (raw_type or "").strip().lower()
    venue_l = (venue or "").lower()
    url_l = (url or "").lower()
    if arxiv_id or any(h in venue_l or h in url_l for h in PREPRINT_HINTS):
        if rt in ("", "misc", "unpublished", "preprint", "online", "elec", "eb/ol", "eb", "article", "jour"):
            if not venue_l or any(h in venue_l for h in PREPRINT_HINTS):
                return "preprint"
    mapping = {
        "article": "article", "jour": "article", "j": "article", "j/ol": "article", "journal article": "article",
        "期刊": "article", "journal": "article",
        "inproceedings": "inproceedings", "conf": "inproceedings", "cpaper": "inproceedings",
        "c": "inproceedings", "c/ol": "inproceedings", "conference": "inproceedings", "proceedings": "inproceedings",
        "conference proceedings": "inproceedings", "会议": "inproceedings",
        "book": "book", "m": "book", "m/ol": "book", "whole": "book", "专著": "book",
        "incollection": "incollection", "inbook": "incollection", "chap": "incollection",
        "phdthesis": "thesis", "mastersthesis": "thesis", "thes": "thesis", "d": "thesis",
        "thesis": "thesis", "dissertation": "thesis", "学位论文": "thesis",
        "techreport": "techreport", "rprt": "techreport", "r": "techreport", "report": "techreport",
        "standard": "standard", "stand": "standard", "s": "standard", "标准": "standard",
        "patent": "patent", "pat": "patent", "p": "patent", "专利": "patent",
        "preprint": "preprint", "unpublished": "preprint",
        "online": "online", "elec": "online", "eb/ol": "online", "eb": "online", "webpage": "online",
        "misc": "misc", "gen": "misc",
    }
    return mapping.get(rt, "article" if venue_l else "misc")


def split_authors_string(raw: str) -> List[str]:
    if not raw:
        return []
    cleaned = strip_latex(raw)
    if not cleaned:
        return []
    if re.search(r"\s+and\s+", cleaned, flags=re.IGNORECASE):
        parts = re.split(r"\s+and\s+", cleaned, flags=re.IGNORECASE)
    elif ";" in cleaned or "；" in cleaned:
        parts = re.split(r"[;；]", cleaned)
    elif "、" in cleaned:
        parts = cleaned.split("、")
    elif has_cjk(cleaned) and ("，" in cleaned or "," in cleaned):
        parts = re.split(r"[,，]", cleaned)
    else:
        # Handle "Smith, J., Doe, A." vs "ZHANG W, LI H" vs "Smith, John"
        comma_parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        if (
            len(comma_parts) == 2
            and len(comma_parts[0].split()) == 1
            and len(comma_parts[1].split()) <= 2
            and not re.search(r"\b(?:et al|等)\b", comma_parts[1], re.I)
        ):
            # Single author in "Surname, Given" format
            parts = [cleaned]
        elif (
            len(comma_parts) > 2
            and len(comma_parts) % 2 == 0
            and all(len(p.split()) == 1 for p in comma_parts[0::2])
            and all(len(p.split()) <= 2 for p in comma_parts[1::2])
        ):
            parts = [f"{comma_parts[i]}, {comma_parts[i+1]}" for i in range(0, len(comma_parts), 2)]
        else:
            parts = comma_parts
    out: List[str] = []
    for p in parts:
        p = re.sub(r"\b(?:et\s+al\.?|等)\b", "", p, flags=re.IGNORECASE).strip(" ,.;，。；")
        if p:
            out.append(p)
    return out


def make_record(
    source_file: str,
    source_format: str,
    source_line: int,
    raw_key: str = "",
    original_index: Optional[int] = None,
    entry_type: str = "",
    title: str = "",
    title_en: str = "",
    title_zh: str = "",
    authors: Optional[List[str]] = None,
    year: str = "",
    venue: str = "",
    volume: str = "",
    issue: str = "",
    pages: str = "",
    publisher: str = "",
    place: str = "",
    doi: str = "",
    arxiv_id: str = "",
    pmid: str = "",
    url: str = "",
    abstract: str = "",
    keywords: Optional[List[str]] = None,
    raw_text: str = "",
    parse_warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    title_clean = strip_latex(title)
    title_en_clean = strip_latex(title_en)
    title_zh_clean = strip_latex(title_zh)
    if not title_clean:
        title_clean = title_zh_clean or title_en_clean
    if not title_zh_clean and has_cjk(title_clean):
        title_zh_clean = title_clean
    if not title_en_clean and title_clean and not has_cjk(title_clean):
        title_en_clean = title_clean
    doi_c = clean_doi(doi, from_explicit_field=True) if doi else extract_doi_from_text(url)
    arxiv_c = clean_arxiv(arxiv_id or url or venue or raw_text)
    pmid_c = clean_pmid(pmid)
    yr_m = YEAR_RE.search(str(year or ""))
    yr_c = yr_m.group(1) if yr_m else str(year or "").strip()
    auth_list = [a.strip() for a in (authors or []) if a and a.strip()]
    venue_c = strip_latex(venue)
    etype = normalize_entry_type(entry_type, venue=venue_c, doi=doi_c, arxiv_id=arxiv_c, url=url)
    lang = "zh" if (has_cjk(title_clean) or (auth_list and has_cjk(" ".join(auth_list)))) else "en"
    return {
        "source_record_id": "",
        "source_file": source_file,
        "source_format": source_format,
        "source_line": source_line,
        "raw_key": str(raw_key or "").strip(),
        "original_index": original_index,
        "entry_type": etype,
        "title": title_clean,
        "title_en": title_en_clean,
        "title_zh": title_zh_clean,
        "authors": auth_list,
        "year": yr_c,
        "venue": venue_c,
        "volume": str(volume or "").strip(),
        "issue": str(issue or "").strip(),
        "pages": re.sub(r"--+", "-", str(pages or "").strip()),
        "publisher": strip_latex(publisher),
        "place": strip_latex(place),
        "doi": doi_c,
        "arxiv_id": arxiv_c,
        "pmid": pmid_c,
        "url": str(url or "").strip(),
        "abstract": strip_latex(abstract),
        "keywords": [k.strip() for k in (keywords or []) if k and k.strip()],
        "language": lang,
        "raw_text": raw_text.strip(),
        "parse_warnings": list(parse_warnings or []),
    }


def parse_bibtex(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    n = len(text)
    i = 0
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        line_no = text.count("\n", 0, at) + 1
        m = re.match(r"@([A-Za-z]+)\s*([{(])", text[at:])
        if not m:
            i = at + 1
            continue
        etype = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        body_start = at + m.end()
        if etype in ("comment", "preamble", "string"):
            depth = 1
            j = body_start
            while j < n and depth > 0:
                if text[j] == open_ch:
                    depth += 1
                elif text[j] == close_ch:
                    depth -= 1
                j += 1
            i = j
            continue
        depth = 1
        j = body_start
        in_quotes = False
        while j < n and depth > 0:
            ch = text[j]
            if ch == '"' and (j == 0 or text[j - 1] != "\\") and depth == 1:
                in_quotes = not in_quotes
            elif not in_quotes:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
            j += 1
        if depth != 0:
            warnings.append(f"Unbalanced BibTeX entry starting at {source_file}:{line_no}")
            body = text[body_start:]
            i = n
        else:
            body = text[body_start : j - 1]
            i = j
        comma_idx = body.find(",")
        if comma_idx == -1:
            warnings.append(f"Malformed BibTeX entry without citation key at {source_file}:{line_no}")
            continue
        citekey = body[:comma_idx].strip()
        fields_str = body[comma_idx + 1 :]
        fields: Dict[str, str] = {}
        pos = 0
        fl = len(fields_str)
        while pos < fl:
            while pos < fl and fields_str[pos] in " \t\r\n,":
                pos += 1
            if pos >= fl:
                break
            fm = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*", fields_str[pos:])
            if not fm:
                next_nl = fields_str.find("\n", pos)
                pos = fl if next_nl == -1 else next_nl + 1
                continue
            fname = fm.group(1).lower()
            pos += fm.end()
            if pos >= fl:
                break
            if fields_str[pos] == "{":
                d = 1
                pos += 1
                vstart = pos
                while pos < fl and d > 0:
                    if fields_str[pos] == "{":
                        d += 1
                    elif fields_str[pos] == "}":
                        d -= 1
                    pos += 1
                val = fields_str[vstart : pos - 1] if d == 0 else fields_str[vstart:]
            elif fields_str[pos] == '"':
                pos += 1
                vstart = pos
                while pos < fl:
                    if fields_str[pos] == '"' and fields_str[pos - 1] != "\\":
                        break
                    pos += 1
                val = fields_str[vstart:pos]
                pos += 1
            else:
                vstart = pos
                while pos < fl and fields_str[pos] not in ",\r\n}":
                    pos += 1
                val = fields_str[vstart:pos].strip()
            fields[fname] = val.strip()

        venue = fields.get("journal") or fields.get("booktitle") or fields.get("journaltitle") or fields.get("howpublished") or ""
        arxiv_val = fields.get("eprint") or fields.get("arxiv") or fields.get("archiveprefix") or ""
        if fields.get("eprint") and "arxiv" in (fields.get("archiveprefix") or "").lower():
            arxiv_val = f"arXiv:{fields['eprint']}"
        kw_raw = fields.get("keywords") or ""
        kws = [k.strip() for k in re.split(r"[,;，；]", kw_raw) if k.strip()] if kw_raw else []
        rec = make_record(
            source_file=source_file,
            source_format="bibtex",
            source_line=line_no,
            raw_key=citekey,
            entry_type=etype,
            title=fields.get("title", ""),
            title_en=fields.get("title_en") or fields.get("englishtitle") or "",
            title_zh=fields.get("title_zh") or fields.get("chinesetitle") or "",
            authors=split_authors_string(fields.get("author", "")),
            year=fields.get("year") or fields.get("date") or "",
            venue=venue,
            volume=fields.get("volume", ""),
            issue=fields.get("number") or fields.get("issue") or "",
            pages=fields.get("pages", ""),
            publisher=fields.get("publisher") or fields.get("school") or fields.get("institution") or "",
            place=fields.get("address") or fields.get("location") or "",
            doi=fields.get("doi", ""),
            arxiv_id=arxiv_val,
            pmid=fields.get("pmid", ""),
            url=fields.get("url", ""),
            abstract=fields.get("abstract", ""),
            keywords=kws,
            raw_text=text[at:i],
        )
        records.append(rec)
    return records, warnings


def parse_ris(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    current: Dict[str, List[str]] = {}
    start_line = 1
    raw_lines: List[str] = []

    def flush() -> None:
        if not current:
            return
        sp = (current.get("SP") or [""])[0]
        ep = (current.get("EP") or [""])[0]
        pages = f"{sp}-{ep}" if sp and ep else (sp or ep)
        title = (current.get("TI") or current.get("T1") or [""])[0]
        venue = (current.get("JF") or current.get("JO") or current.get("T2") or current.get("JA") or [""])[0]
        authors = current.get("AU", []) + current.get("A1", [])
        rec = make_record(
            source_file=source_file,
            source_format="ris",
            source_line=start_line,
            raw_key=(current.get("ID") or [""])[0],
            entry_type=(current.get("TY") or ["JOUR"])[0],
            title=title,
            authors=authors,
            year=(current.get("PY") or current.get("Y1") or [""])[0],
            venue=venue,
            volume=(current.get("VL") or [""])[0],
            issue=(current.get("IS") or [""])[0],
            pages=pages,
            publisher=(current.get("PB") or [""])[0],
            place=(current.get("CY") or [""])[0],
            doi=(current.get("DO") or [""])[0],
            url=(current.get("UR") or [""])[0],
            abstract=" ".join(current.get("AB", []) or current.get("N2", [])),
            keywords=current.get("KW", []),
            raw_text="\n".join(raw_lines),
        )
        records.append(rec)

    last_tag: Optional[str] = None
    for idx, line in enumerate(text.splitlines(), start=1):
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "TY":
                if current:
                    flush()
                    current = {}
                    raw_lines = []
                start_line = idx
            if tag == "ER":
                raw_lines.append(line)
                flush()
                current = {}
                raw_lines = []
                last_tag = None
                continue
            current.setdefault(tag, []).append(val)
            raw_lines.append(line)
            last_tag = tag
        elif line.strip() and last_tag and current:
            current[last_tag][-1] = (current[last_tag][-1] + " " + line.strip()).strip()
            raw_lines.append(line)
    if current:
        warnings.append(f"RIS file {source_file} ended without closing ER - tag")
        flush()
    return records, warnings


def parse_endnote_tagged(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    current: Dict[str, List[str]] = {}
    start_line = 1
    raw_lines: List[str] = []

    def flush() -> None:
        if not current:
            return
        rec = make_record(
            source_file=source_file,
            source_format="endnote",
            source_line=start_line,
            raw_key=(current.get("%F") or [""])[0],
            entry_type=(current.get("%0") or ["Journal Article"])[0],
            title=(current.get("%T") or [""])[0],
            authors=current.get("%A", []),
            year=(current.get("%D") or [""])[0],
            venue=(current.get("%J") or current.get("%B") or [""])[0],
            volume=(current.get("%V") or [""])[0],
            issue=(current.get("%N") or [""])[0],
            pages=(current.get("%P") or [""])[0],
            publisher=(current.get("%I") or [""])[0],
            place=(current.get("%C") or [""])[0],
            doi=(current.get("%R") or [""])[0],
            url=(current.get("%U") or [""])[0],
            abstract=" ".join(current.get("%X", [])),
            keywords=current.get("%K", []),
            raw_text="\n".join(raw_lines),
        )
        records.append(rec)

    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            if current:
                flush()
                current = {}
                raw_lines = []
            continue
        m = re.match(r"^(%[A-Za-z0-9])\s+(.*)$", stripped)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "%0" and current:
                flush()
                current = {}
                raw_lines = []
            if not current:
                start_line = idx
            current.setdefault(tag, []).append(val)
            raw_lines.append(line)
        elif current:
            raw_lines.append(line)
    if current:
        flush()
    return records, warnings


def parse_cnki_refworks(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse CNKI RefWorks/NoteExpress ('RT'/'A1'/'T1'/'JF') or CNKI custom ('Title-题名:')."""
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    blocks = re.split(r"\n\s*\n", text.strip())
    line_cursor = 1
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            line_cursor += 2
            continue
        kv: Dict[str, List[str]] = {}
        is_cnki = False
        for ln in lines:
            m1 = re.match(r"^(RT|SR|A1|T1|JF|YR|VO|IS|OP|DO|AB|K1|PB|PP|UL|LK)\s+(.*)$", ln)
            m2 = re.match(r"^(?:Title-题名|Author-作者|Source-文献来源|Year-年|Volume-卷|Issue-期|PageCount-页数|Pages-页码|DOI|Summary-摘要|Keyword-关键词|SrcDatabase-来源库|EnglishTitle-英文题名)\s*[:：]\s*(.*)$", ln)
            if m1:
                is_cnki = True
                kv.setdefault(m1.group(1), []).append(m1.group(2).strip())
            elif m2:
                is_cnki = True
                key = ln.split(":", 1)[0].split("：", 1)[0].strip()
                kv.setdefault(key, []).append(m2.group(1).strip())
        if is_cnki:
            authors: List[str] = []
            for a in kv.get("A1", []) + kv.get("Author-作者", []):
                authors.extend(split_authors_string(a))
            title = (kv.get("T1") or kv.get("Title-题名") or [""])[0]
            title_en = (kv.get("EnglishTitle-英文题名") or [""])[0]
            venue = (kv.get("JF") or kv.get("Source-文献来源") or [""])[0]
            year = (kv.get("YR") or kv.get("Year-年") or [""])[0]
            vol = (kv.get("VO") or kv.get("Volume-卷") or [""])[0]
            iss = (kv.get("IS") or kv.get("Issue-期") or [""])[0]
            pages = (kv.get("OP") or kv.get("Pages-页码") or [""])[0]
            doi = (kv.get("DO") or kv.get("DOI") or [""])[0]
            abstract = " ".join(kv.get("AB", []) + kv.get("Summary-摘要", []))
            kws: List[str] = []
            for k in kv.get("K1", []) + kv.get("Keyword-关键词", []):
                kws.extend([x.strip() for x in re.split(r"[;；,，]", k) if x.strip()])
            rec = make_record(
                source_file=source_file,
                source_format="cnki",
                source_line=line_cursor,
                entry_type=(kv.get("RT") or ["Journal Article"])[0],
                title=title,
                title_en=title_en,
                authors=authors,
                year=year,
                venue=venue,
                volume=vol,
                issue=iss,
                pages=pages,
                publisher=(kv.get("PB") or [""])[0],
                place=(kv.get("PP") or [""])[0],
                doi=doi,
                url=(kv.get("UL") or kv.get("LK") or [""])[0],
                abstract=abstract,
                keywords=kws,
                raw_text=block,
            )
            records.append(rec)
        line_cursor += len(block.splitlines()) + 1
    return records, warnings


def parse_tabular_refs(text: str, source_file: str, delimiter: str = ",") -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return [], [f"Empty tabular bibliography file: {source_file}"]
    for idx, row in enumerate(reader, start=2):
        norm = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        title = norm.get("title") or norm.get("题名") or norm.get("paper_title") or ""
        authors_raw = norm.get("authors") or norm.get("author") or norm.get("作者") or ""
        if not title and not authors_raw and not norm.get("doi"):
            continue
        rec = make_record(
            source_file=source_file,
            source_format="csv" if delimiter == "," else "tsv",
            source_line=idx,
            raw_key=norm.get("id") or norm.get("key") or norm.get("citekey") or norm.get("bibkey") or "",
            entry_type=norm.get("type") or norm.get("entry_type") or norm.get("文献类型") or "",
            title=title,
            title_en=norm.get("title_en") or norm.get("english_title") or "",
            title_zh=norm.get("title_zh") or norm.get("chinese_title") or "",
            authors=split_authors_string(authors_raw),
            year=norm.get("year") or norm.get("年份") or norm.get("pub_year") or "",
            venue=norm.get("venue") or norm.get("journal") or norm.get("booktitle") or norm.get("source") or norm.get("期刊") or "",
            volume=norm.get("volume") or norm.get("vol") or norm.get("卷") or "",
            issue=norm.get("issue") or norm.get("number") or norm.get("期") or "",
            pages=norm.get("pages") or norm.get("页码") or "",
            publisher=norm.get("publisher") or norm.get("出版社") or "",
            place=norm.get("place") or norm.get("address") or "",
            doi=norm.get("doi") or "",
            arxiv_id=norm.get("arxiv") or norm.get("arxiv_id") or "",
            pmid=norm.get("pmid") or "",
            url=norm.get("url") or "",
            abstract=norm.get("abstract") or norm.get("摘要") or "",
            keywords=[k.strip() for k in re.split(r"[;；,，]", norm.get("keywords", "")) if k.strip()],
            raw_text=json.dumps(row, ensure_ascii=False),
        )
        records.append(rec)
    return records, warnings


def parse_json_refs(data: Any, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    items: List[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for k in ("references", "bibliography", "entries", "records", "items", "library", "papers"):
            if isinstance(data.get(k), list):
                items = data[k]
                break
    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            parsed, w = parse_plain_ref_lines(item, source_file, base_line=idx)
            records.extend(parsed)
            warnings.extend(w)
            continue
        if not isinstance(item, dict):
            continue
        raw_auth = item.get("authors") or item.get("author") or []
        if isinstance(raw_auth, str):
            auth_list = split_authors_string(raw_auth)
        elif isinstance(raw_auth, list):
            auth_list = []
            for a in raw_auth:
                if isinstance(a, str):
                    auth_list.append(a)
                elif isinstance(a, dict):
                    fam = a.get("family") or a.get("last") or a.get("surname") or ""
                    giv = a.get("given") or a.get("first") or ""
                    full = a.get("name") or (f"{fam}, {giv}".strip(", ") if fam or giv else "")
                    if full:
                        auth_list.append(full)
        else:
            auth_list = []
        yr = item.get("year") or ""
        if not yr and isinstance(item.get("issued"), dict):
            dp = item["issued"].get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                yr = str(dp[0][0])
        kw_raw = item.get("keywords") or []
        kws = kw_raw if isinstance(kw_raw, list) else [x.strip() for x in re.split(r"[,;，；]", str(kw_raw)) if x.strip()]
        rec = make_record(
            source_file=source_file,
            source_format="json",
            source_line=idx,
            raw_key=str(item.get("id") or item.get("key") or item.get("citekey") or ""),
            original_index=item.get("index") if isinstance(item.get("index"), int) else None,
            entry_type=str(item.get("entry_type") or item.get("type") or ""),
            title=str(item.get("title") or ""),
            title_en=str(item.get("title_en") or ""),
            title_zh=str(item.get("title_zh") or ""),
            authors=auth_list,
            year=str(yr),
            venue=str(item.get("venue") or item.get("journal") or item.get("container-title") or item.get("booktitle") or ""),
            volume=str(item.get("volume") or ""),
            issue=str(item.get("issue") or item.get("number") or ""),
            pages=str(item.get("pages") or item.get("page") or ""),
            publisher=str(item.get("publisher") or ""),
            place=str(item.get("place") or item.get("publisher-place") or ""),
            doi=str(item.get("doi") or item.get("DOI") or ""),
            arxiv_id=str(item.get("arxiv_id") or item.get("arxiv") or ""),
            pmid=str(item.get("pmid") or ""),
            url=str(item.get("url") or item.get("URL") or ""),
            abstract=str(item.get("abstract") or ""),
            keywords=[str(k) for k in kws],
            raw_text=json.dumps(item, ensure_ascii=False),
        )
        records.append(rec)
    return records, warnings


def parse_plain_ref_lines(text: str, source_file: str, base_line: int = 1) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse numbered or author-year plain text reference lists (GB/T 7714, IEEE, APA, etc.)."""
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    lines = text.splitlines()
    for offset, raw_ln in enumerate(lines):
        ln = raw_ln.strip()
        if not ln or ln.startswith("#") or len(ln) < 12:
            continue
        if re.match(r"^(?:references|bibliography|参考文献|引用文献)\s*[:：]?$", ln, re.I):
            continue
        orig_idx: Optional[int] = None
        body = ln
        m_num = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s+(.*)$", ln)
        if m_num:
            orig_idx = int(m_num.group(1) or m_num.group(2))
            body = m_num.group(3).strip()
        elif not YEAR_RE.search(ln):
            continue

        doi = extract_doi_from_text(body)
        arxiv_id = clean_arxiv(body)
        pmid = clean_pmid(body)
        url_m = re.search(r"(https?://\S+)", body)
        url = url_m.group(1).rstrip(".,;)") if url_m else ""
        # Remove trailing DOI/URL segment before heuristic field split
        core = re.sub(r"(?:DOI\s*[:：]?\s*|https?://(?:dx\.)?doi\.org/)10\.\S+", "", body, flags=re.I).strip(" .。;")

        # Detect GB/T doc type tag like [J], [C], [M], [D], [EB/OL]
        doc_tag_m = re.search(r"\[(J|C|M|D|R|S|P|EB/OL|J/OL|C/OL)\]", core)
        entry_type = ""
        title = ""
        authors: List[str] = []
        venue = ""
        year = ""
        volume = ""
        issue = ""
        pages = ""

        if doc_tag_m:
            entry_type = doc_tag_m.group(1)
            before_tag = core[: doc_tag_m.start()].strip()
            after_tag = core[doc_tag_m.end() :].strip(" .。:,，")
            # Split authors and title on first period ('.' or '。')
            split_m = re.search(r"[.。]\s*", before_tag)
            if split_m:
                authors = split_authors_string(before_tag[: split_m.start()])
                title = before_tag[split_m.end() :].strip(" .。")
            else:
                title = before_tag
            # Parse venue, year, vol(issue): pages from after_tag
            ym = YEAR_RE.search(after_tag)
            if ym:
                year = ym.group(1)
                venue = after_tag[: ym.start()].strip(" ,，.。:")
                tail = after_tag[ym.end() :].strip(" ,，.。:")
                vip = re.search(r"(\d+)\s*(?:\(([^)]+)\))?\s*[:：]\s*([A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)", tail)
                if vip:
                    volume = vip.group(1)
                    issue = (vip.group(2) or "").strip()
                    pages = vip.group(3).replace(" ", "")
                else:
                    pm = re.search(r"[:：]\s*([A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)", tail)
                    if pm:
                        pages = pm.group(1).replace(" ", "")
            else:
                venue = after_tag
        else:
            # APA style: Author (2023). Title. Venue, 14(2), 10-20.
            apa_m = re.match(r"^(.+?)\s*\((\d{4}[a-z]?)\)\.\s*(.+)$", core)
            if apa_m:
                authors = split_authors_string(apa_m.group(1))
                year = apa_m.group(2)[:4]
                rest = apa_m.group(3)
                parts = [p.strip() for p in re.split(r"\.\s+", rest, maxsplit=1)]
                title = parts[0]
                if len(parts) > 1:
                    vtail = parts[1]
                    vm = re.search(r",\s*(\d+)(?:\(([^)]+)\))?(?:,\s*([A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?))?", vtail)
                    if vm:
                        venue = vtail[: vm.start()].strip(" ,.*_")
                        volume = vm.group(1)
                        issue = (vm.group(2) or "").strip()
                        pages = (vm.group(3) or "").replace(" ", "")
                    else:
                        venue = vtail.strip(" .")
            else:
                # IEEE / generic: Authors, "Title," Venue, vol. 10, no. 2, pp. 1-10, 2023.
                qm = re.search(r"[\"“](.+?)[\"”]", core)
                if qm:
                    authors = split_authors_string(core[: qm.start()].strip(" ,."))
                    title = qm.group(1).strip(" ,.")
                    after = core[qm.end() :].strip(" ,.")
                    ym = YEAR_RE.search(after)
                    if ym:
                        year = ym.group(1)
                    vol_m = re.search(r"vol\.?\s*(\d+)", after, re.I)
                    iss_m = re.search(r"no\.?\s*([A-Za-z0-9]+)", after, re.I)
                    pp_m = re.search(r"pp?\.?\s*([A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)", after, re.I)
                    if vol_m:
                        volume = vol_m.group(1)
                    if iss_m:
                        issue = iss_m.group(1)
                    if pp_m:
                        pages = pp_m.group(1).replace(" ", "")
                    venue = re.split(r",\s*(?:vol\.|no\.|pp?\.|\d{4})", after, maxsplit=1, flags=re.I)[0].strip(" ,.")
                else:
                    parts = [p.strip() for p in re.split(r"[.。]\s+", core)]
                    if len(parts) >= 2:
                        authors = split_authors_string(parts[0])
                        title = parts[1]
                        tail = ". ".join(parts[2:])
                        ym = YEAR_RE.search(tail or core)
                        if ym:
                            year = ym.group(1)
                        venue = re.sub(r",?\s*(?:1[89]\d{2}|20[0-3]\d).*$", "", tail).strip(" ,.")
                    else:
                        title = core
                        ym = YEAR_RE.search(core)
                        if ym:
                            year = ym.group(1)

        if not title and not authors and not doi:
            continue
        rec = make_record(
            source_file=source_file,
            source_format="plain_list",
            source_line=base_line + offset,
            original_index=orig_idx,
            entry_type=entry_type,
            title=title,
            authors=authors,
            year=year,
            venue=venue,
            volume=volume,
            issue=issue,
            pages=pages,
            doi=doi,
            arxiv_id=arxiv_id,
            pmid=pmid,
            url=url,
            raw_text=ln,
        )
        records.append(rec)
    return records, warnings


def parse_bibliography_file(path: Path, rel_name: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    ext = path.suffix.lower()
    text, enc_warn = read_text_safe(path)
    warnings: List[str] = [enc_warn] if enc_warn else []
    if not text.strip():
        warnings.append(f"Bibliography file is empty or unreadable: {rel_name}")
        return [], warnings

    if ext == ".bib":
        recs, w = parse_bibtex(text, rel_name)
    elif ext == ".ris":
        recs, w = parse_ris(text, rel_name)
    elif ext == ".enw":
        recs, w = parse_endnote_tagged(text, rel_name)
    elif ext == ".csv":
        recs, w = parse_tabular_refs(text, rel_name, delimiter=",")
    elif ext == ".tsv":
        recs, w = parse_tabular_refs(text, rel_name, delimiter="\t")
    elif ext == ".json":
        try:
            data = json.loads(text)
            recs, w = parse_json_refs(data, rel_name)
        except json.JSONDecodeError as exc:
            return [], warnings + [f"Malformed JSON bibliography {rel_name}: {exc}"]
    elif ext == ".jsonl":
        items = []
        w = []
        for idx, ln in enumerate(text.splitlines(), start=1):
            if not ln.strip():
                continue
            try:
                items.append(json.loads(ln))
            except json.JSONDecodeError as exc:
                w.append(f"Malformed JSONL line {rel_name}:{idx}: {exc}")
        recs, w2 = parse_json_refs(items, rel_name)
        w.extend(w2)
    else:
        # Auto-detect format inside .txt / .md
        if re.search(r"^@[A-Za-z]+\s*[{(]", text, re.M):
            recs, w = parse_bibtex(text, rel_name)
        elif re.search(r"^TY\s{1,2}-", text, re.M):
            recs, w = parse_ris(text, rel_name)
        elif re.search(r"^%0\s+", text, re.M):
            recs, w = parse_endnote_tagged(text, rel_name)
        elif re.search(r"^(?:RT\s+|Title-题名\s*[:：]|A1\s+)", text, re.M):
            recs, w = parse_cnki_refworks(text, rel_name)
        else:
            recs, w = parse_plain_ref_lines(text, rel_name)
    return recs, warnings + w


def extract_docx_text(path: Path) -> Tuple[str, List[str]]:
    """Pure-stdlib DOCX text extractor (paragraphs, tables, footnotes, endnotes)."""
    warnings: List[str] = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return "", [f"Invalid DOCX (missing word/document.xml): {path.name}"]
            xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            blocks: List[str] = []
            body = root.find("w:body", ns)
            if body is not None:
                for child in body:
                    tag = child.tag.split("}")[-1]
                    if tag == "p":
                        texts = [t.text for t in child.findall(".//w:t", ns) if t.text]
                        line = "".join(texts).strip()
                        if line:
                            blocks.append(line)
                    elif tag == "tbl":
                        for tr in child.findall(".//w:tr", ns):
                            cells = []
                            for tc in tr.findall(".//w:tc", ns):
                                ctxt = "".join(t.text for t in tc.findall(".//w:t", ns) if t.text).strip()
                                cells.append(ctxt)
                            if any(cells):
                                blocks.append(" | ".join(cells))
            # Extract footnotes/endnotes if present
            for extra_part, label in (("word/footnotes.xml", "Footnotes"), ("word/endnotes.xml", "Endnotes")):
                if extra_part in zf.namelist():
                    eroot = ET.fromstring(zf.read(extra_part))
                    notes = []
                    for fn in eroot:
                        fid = fn.attrib.get(f"{{{ns['w']}}}id", "")
                        if fid in ("-1", "0"):
                            continue
                        ftxt = "".join(t.text for t in fn.findall(".//w:t", ns) if t.text).strip()
                        if ftxt:
                            notes.append(f"[^{fid}]: {ftxt}")
                    if notes:
                        blocks.append(f"\n## {label}\n" + "\n".join(notes))
            return "\n\n".join(blocks), warnings
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
        return "", [f"Failed to parse DOCX {path.name}: {exc}"]


def extract_pdf_text(path: Path) -> Tuple[str, List[str]]:
    """Extract PDF text via pdftotext (preferred in Harbor) or pypdf/fitz fallback."""
    warnings: List[str] = []
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-enc", "UTF-8", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout, warnings
            warnings.append(f"pdftotext returned code {proc.returncode} on {path.name}: {proc.stderr.strip()[:200]}")
        except Exception as exc:
            warnings.append(f"pdftotext failed on {path.name}: {exc}")

    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(path))
            pages = [(p.extract_text() or "") for p in reader.pages]
            txt = "\n\n".join(pages).strip()
            if txt:
                return txt, warnings
        except Exception:
            continue

    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        txt = "\n\n".join(page.get_text() for page in doc).strip()
        if txt:
            return txt, warnings
    except Exception:
        pass

    warnings.append(f"Unable to extract text from PDF {path.name} (file may be scanned, corrupted, or no PDF extractor available)")
    return "", warnings


def parse_output_contract(case_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize dynamic output_contract definitions across common schema conventions."""
    raw = (
        case_data.get("output_contract")
        or case_data.get("output_schema")
        or case_data.get("expected_output")
        or {}
    )
    required_fields: List[str] = []
    field_specs: Dict[str, Any] = {}

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                required_fields.append(item)
                field_specs[item] = {"type": "any"}
            elif isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                required_fields.append(name)
                field_specs[name] = item
    elif isinstance(raw, dict):
        if isinstance(raw.get("required_fields"), list):
            for f in raw["required_fields"]:
                if isinstance(f, str):
                    required_fields.append(f)
                    field_specs.setdefault(f, {"type": "any"})
        if isinstance(raw.get("required"), list):
            for f in raw["required"]:
                if isinstance(f, str) and f not in required_fields:
                    required_fields.append(f)
                    field_specs.setdefault(f, {"type": "any"})
        if isinstance(raw.get("properties"), dict):
            for k, v in raw["properties"].items():
                field_specs[k] = v if isinstance(v, dict) else {"description": str(v)}
                if not raw.get("required") and k not in required_fields:
                    required_fields.append(k)
        if isinstance(raw.get("fields"), dict):
            for k, v in raw["fields"].items():
                field_specs[k] = v if isinstance(v, dict) else {"description": str(v)}
                if k not in required_fields:
                    required_fields.append(k)
        elif isinstance(raw.get("fields"), list):
            for f in raw["fields"]:
                if isinstance(f, str) and f not in required_fields:
                    required_fields.append(f)
                    field_specs.setdefault(f, {"type": "any"})
        # Flat mapping: {"revised_manuscript": "string", "reference_list": "list", ...}
        meta_keys = {
            "required_fields", "required", "properties", "fields", "type",
            "title", "description", "$schema", "additionalProperties", "format",
        }
        if not required_fields:
            for k, v in raw.items():
                if k not in meta_keys:
                    required_fields.append(k)
                    field_specs[k] = v if isinstance(v, dict) else {"type": str(v)}

    # Deduplicate preserving order
    seen = set()
    dedup_req: List[str] = []
    for f in required_fields:
        if f not in seen:
            seen.add(f)
            dedup_req.append(f)
    return {
        "raw": raw,
        "required_fields": dedup_req,
        "field_specs": field_specs,
    }


def detect_target_style(case_data: Dict[str, Any], task_md: str, styles_cfg: Dict[str, Any]) -> Tuple[str, str, bool]:
    """Detect (style_name, mode, use_superscript) from case.json and task.md."""
    explicit_style = str(
        case_data.get("target_style")
        or case_data.get("citation_style")
        or case_data.get("style")
        or case_data.get("reference_style")
        or ""
    ).strip()
    explicit_mode = str(
        case_data.get("citation_mode")
        or case_data.get("in_text_style")
        or case_data.get("numbering_mode")
        or ""
    ).strip().lower()
    combined_prompt = " ".join([
        explicit_style,
        str(case_data.get("instruction") or ""),
        str(case_data.get("prompt") or ""),
        str(case_data.get("task") or ""),
        task_md or "",
    ]).lower()

    chosen_style = styles_cfg.get("default_style", "GB/T 7714-2015")
    styles = styles_cfg.get("styles", {})

    # First check explicit field, then prompt text
    for haystack in (explicit_style.lower(), combined_prompt):
        if not haystack:
            continue
        matched = None
        for sname, scfg in styles.items():
            aliases = [sname.lower()] + [a.lower() for a in scfg.get("aliases", [])]
            if any(a in haystack for a in aliases):
                matched = sname
                break
        if matched:
            chosen_style = matched
            break

    default_mode = styles.get(chosen_style, {}).get("default_mode", "numeric")
    mode = default_mode
    if any(k in explicit_mode for k in ("author", "著者", "year")):
        mode = "author_year"
    elif any(k in explicit_mode for k in ("foot", "note", "脚注")):
        mode = "footnote"
    elif any(k in explicit_mode for k in ("num", "seq", "顺序")):
        mode = "numeric"
    else:
        if any(k in combined_prompt for k in ("著者—出版年", "著者-出版年", "author-year", "author_year", "author-date")):
            mode = "author_year"
        elif any(k in combined_prompt for k in ("脚注", "footnote", "notes-bibliography")):
            mode = "footnote"
        elif any(k in combined_prompt for k in ("顺序编码", "sequential", "numeric")):
            mode = "numeric"

    use_superscript = bool(case_data.get("superscript")) or (
        chosen_style == "Nature" or ("上标" in combined_prompt and "不上标" not in combined_prompt)
    )
    return chosen_style, mode, use_superscript


def is_bib_like_text(text: str) -> bool:
    if re.search(r"^@[A-Za-z]+\s*[{(]", text, re.M):
        return True
    if re.search(r"^TY\s{1,2}-", text, re.M):
        return True
    if re.search(r"^%0\s+", text, re.M):
        return True
    if re.search(r"^(?:RT\s+|Title-题名\s*[:：]|A1\s+)", text, re.M):
        return True
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines:
        numbered = sum(1 for ln in lines if re.match(r"^(?:\[\d+\]|\d+\.)\s+", ln) and YEAR_RE.search(ln))
        if numbered >= 2 and numbered / max(1, len(lines)) >= 0.45:
            return True
    return False


def discover_and_load_inputs(input_dir: Path, styles_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Read /input/case.json, /input/task.md, manuscript(s), bibliographies, and source docs."""
    warnings: List[str] = []
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"

    case_data: Dict[str, Any] = {}
    if case_path.exists():
        txt, w = read_text_safe(case_path)
        if w:
            warnings.append(w)
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, dict):
                case_data = parsed
            else:
                warnings.append("case.json root is not a JSON object")
        except json.JSONDecodeError as exc:
            warnings.append(f"Malformed case.json: {exc}")
    else:
        warnings.append("case.json not found in input directory")

    task_md = ""
    if task_path.exists():
        task_md, w = read_text_safe(task_path)
        if w:
            warnings.append(w)

    case_id = str(
        case_data.get("case_id")
        or case_data.get("id")
        or case_data.get("task_id")
        or input_dir.name
        or "unknown_case"
    )
    target_style, citation_mode, use_superscript = detect_target_style(case_data, task_md, styles_cfg)
    output_contract = parse_output_contract(case_data)

    # Collect explicit path hints from case.json
    explicit_manuscript_paths: List[Path] = []
    for k in ("manuscript_path", "draft_path", "manuscript_file", "draft_file"):
        v = case_data.get(k)
        if isinstance(v, str) and v.strip():
            p = (input_dir / v).resolve() if not Path(v).is_absolute() else Path(v)
            if p.exists():
                explicit_manuscript_paths.append(p)
            else:
                warnings.append(f"Declared manuscript path missing: {v}")

    explicit_bib_paths: List[Path] = []
    for k in ("bibliography_path", "bib_path", "references_path", "library_path", "bib_files", "reference_files"):
        v = case_data.get(k)
        vals = v if isinstance(v, list) else ([v] if isinstance(v, str) and v.strip() else [])
        for item in vals:
            if isinstance(item, str) and item.strip():
                p = (input_dir / item).resolve() if not Path(item).is_absolute() else Path(item)
                if p.exists():
                    explicit_bib_paths.append(p)
                else:
                    warnings.append(f"Declared bibliography path missing: {item}")

    manuscripts: List[Dict[str, Any]] = []
    records: List[Dict[str, Any]] = []
    source_docs: List[Dict[str, Any]] = []
    input_inventory: List[Dict[str, Any]] = []

    # Inline manuscript in case.json
    for k in ("manuscript", "manuscript_text", "draft", "draft_text", "text"):
        v = case_data.get(k)
        if isinstance(v, str) and len(v.strip()) > 20:
            # Check if it's actually a relative file path
            cand = input_dir / v.strip()
            if len(v.strip()) < 260 and "\n" not in v and cand.exists() and cand.is_file():
                explicit_manuscript_paths.append(cand.resolve())
            else:
                manuscripts.append({
                    "name": f"case.json:{k}",
                    "path": str(case_path),
                    "ext": ".md",
                    "text": v,
                })
                break

    # Inline bibliography in case.json
    for k in ("references", "bibliography", "library", "bib_entries", "reference_list"):
        v = case_data.get(k)
        if isinstance(v, list) and v:
            recs, w = parse_json_refs(v, f"case.json:{k}")
            records.extend(recs)
            warnings.extend(w)
        elif isinstance(v, str) and v.strip():
            cand = input_dir / v.strip()
            if len(v.strip()) < 260 and "\n" not in v and cand.exists() and cand.is_file():
                explicit_bib_paths.append(cand.resolve())
            else:
                if re.search(r"^@[A-Za-z]+\s*[{(]", v, re.M):
                    recs, w = parse_bibtex(v, f"case.json:{k}")
                elif re.search(r"^TY\s{1,2}-", v, re.M):
                    recs, w = parse_ris(v, f"case.json:{k}")
                elif re.search(r"^%0\s+", v, re.M):
                    recs, w = parse_endnote_tagged(v, f"case.json:{k}")
                else:
                    recs, w = parse_plain_ref_lines(v, f"case.json:{k}")
                records.extend(recs)
                warnings.extend(w)

    # Walk all files under input_dir
    all_files = sorted(
        [p for p in input_dir.rglob("*") if p.is_file() and not p.name.startswith(".")],
        key=lambda p: str(p.relative_to(input_dir)).lower(),
    )
    processed_paths = set()

    def classify_and_load(p: Path, forced_role: Optional[str] = None) -> None:
        rp = p.resolve()
        if rp in processed_paths:
            return
        processed_paths.add(rp)
        rel = p.relative_to(input_dir).as_posix()
        ext = p.suffix.lower()
        name_l = rel.lower()

        if rel in ("case.json", "task.md"):
            input_inventory.append({"file": rel, "role": "metadata", "bytes": p.stat().st_size})
            return

        role = forced_role
        if role is None:
            if ext in (".bib", ".ris", ".enw", ".csv", ".tsv", ".jsonl"):
                role = "bibliography"
            elif ext == ".pdf":
                role = "source_pdf"
            elif ext == ".json":
                txt, _ = read_text_safe(p)
                try:
                    jd = json.loads(txt)
                    if isinstance(jd, list) or (
                        isinstance(jd, dict)
                        and any(k in jd for k in ("references", "bibliography", "entries", "records", "library"))
                    ):
                        role = "bibliography"
                    else:
                        role = "source_doc"
                except Exception:
                    role = "bibliography"
            elif ext == ".docx":
                role = "manuscript" if not any(h in name_l for h in ("source/", "sources/", "papers/", "ref_")) else "source_doc"
            elif ext in (".tex", ".md", ".txt", ".html"):
                if any(h in name_l for h in ("source/", "sources/", "papers/", "abstracts/")):
                    role = "source_doc"
                elif any(h in name_l for h in ("ref", "bib", "library", "cnki", "endnote", "export", "文献")):
                    txt, _ = read_text_safe(p)
                    role = "bibliography" if is_bib_like_text(txt) else "manuscript"
                else:
                    txt, _ = read_text_safe(p)
                    role = "bibliography" if is_bib_like_text(txt) else "manuscript"
            else:
                role = "unsupported"

        input_inventory.append({"file": rel, "role": role, "bytes": p.stat().st_size})

        if role == "bibliography":
            recs, w = parse_bibliography_file(p, rel)
            records.extend(recs)
            warnings.extend(w)
        elif role == "manuscript":
            if ext == ".docx":
                txt, w = extract_docx_text(p)
                warnings.extend(w)
            else:
                txt, w = read_text_safe(p)
                if w:
                    warnings.append(w)
            if txt.strip():
                manuscripts.append({"name": rel, "path": str(p), "ext": ext, "text": txt})
            else:
                warnings.append(f"Manuscript file {rel} yielded empty text")
        elif role == "source_pdf":
            txt, w = extract_pdf_text(p)
            warnings.extend(w)
            source_docs.append({"name": rel, "path": str(p), "ext": ext, "text": txt, "doi": extract_doi_from_text(txt[:4000]), "arxiv_id": clean_arxiv(txt[:4000])})
        elif role == "source_doc":
            if ext == ".docx":
                txt, w = extract_docx_text(p)
                warnings.extend(w)
            else:
                txt, w = read_text_safe(p)
                if w:
                    warnings.append(w)
            source_docs.append({"name": rel, "path": str(p), "ext": ext, "text": txt, "doi": extract_doi_from_text(txt[:4000]), "arxiv_id": clean_arxiv(txt[:4000])})
        else:
            warnings.append(f"Unsupported input file format skipped: {rel}")

    for p in explicit_manuscript_paths:
        classify_and_load(p, forced_role="manuscript")
    for p in explicit_bib_paths:
        classify_and_load(p, forced_role="bibliography")
    for p in all_files:
        classify_and_load(p)

    # Assign sequential source_record_id
    for idx, rec in enumerate(records, start=1):
        rec["source_record_id"] = f"src_{idx:04d}"

    return {
        "case_id": case_id,
        "case_data": case_data,
        "task_md": task_md,
        "target_style": target_style,
        "citation_mode": citation_mode,
        "use_superscript": use_superscript,
        "output_contract": output_contract,
        "manuscripts": manuscripts,
        "raw_records": records,
        "source_docs": source_docs,
        "input_inventory": input_inventory,
        "warnings": warnings,
    }
