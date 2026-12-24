#!/usr/bin/env python3
"""Ingest /input/case.json, task.md, PDFs, Crossref/EuropePMC/publisher JSONs, and reference graphs."""

import argparse
import csv
import html
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    SKILL_ROOT,
    classify_study_type,
    default_value_for_spec,
    dump_json_finite,
    extract_indexed_units,
    load_json_safe,
    load_scales,
    normalize_for_match,
    parse_output_contract,
    score_bm25_light,
    tokenize_bilingual,
)


def strip_markup(text: str) -> str:
    """Remove JATS/XML/HTML tags and unescape entities cleanly."""
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", text)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_doi(doi: Any) -> Optional[str]:
    if not doi or not isinstance(doi, str):
        return None
    d = doi.strip().lower()
    d = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d or None


def reconstruct_openalex_abstract(inv_idx: Any) -> str:
    """Reconstruct plain abstract from OpenAlex abstract_inverted_index dict."""
    if not isinstance(inv_idx, dict) or not inv_idx:
        return ""
    pairs: List[Tuple[int, str]] = []
    for word, positions in inv_idx.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int):
                    pairs.append((pos, str(word)))
    pairs.sort(key=lambda x: x[0])
    return " ".join(w for _, w in pairs).strip()


def read_text_with_fallback(path: Path) -> Tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=enc), enc
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace"), "utf-8-replace"


def extract_pdf_pages(path: Path) -> Dict[str, Any]:
    """Extract page-by-page text from a PDF using installed Python libs or pdftotext."""
    pages: List[Dict[str, Any]] = []
    backend_used: Optional[str] = None
    warnings: List[str] = []

    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        for i, page in enumerate(doc, start=1):
            pages.append({"page": i, "text": page.get_text("text") or ""})
        doc.close()
        backend_used = "pymupdf"
    except Exception as exc:
        if "No module named" not in str(exc):
            warnings.append(f"pymupdf error on {path.name}: {exc}")

    # 2. Try pypdf / PyPDF2
    if backend_used is None:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                for i, page in enumerate(reader.pages, start=1):
                    pages.append({"page": i, "text": page.extract_text() or ""})
                backend_used = mod_name
                break
            except Exception as exc:
                if "No module named" not in str(exc):
                    warnings.append(f"{mod_name} error on {path.name}: {exc}")

    # 3. Try pdfplumber
    if backend_used is None:
        try:
            import pdfplumber  # type: ignore

            with pdfplumber.open(str(path)) as pdf:
                for i, page in enumerate(pdf.pages, start=1):
                    pages.append({"page": i, "text": page.extract_text() or ""})
            backend_used = "pdfplumber"
        except Exception as exc:
            if "No module named" not in str(exc):
                warnings.append(f"pdfplumber error on {path.name}: {exc}")

    # 4. Try pdftotext CLI
    if backend_used is None and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout:
                raw_pages = proc.stdout.split("\f")
                for i, ptxt in enumerate(raw_pages, start=1):
                    if i == len(raw_pages) and not ptxt.strip():
                        continue
                    pages.append({"page": i, "text": ptxt})
                backend_used = "pdftotext"
            else:
                warnings.append(f"pdftotext failed on {path.name}: rc={proc.returncode}")
        except Exception as exc:
            warnings.append(f"pdftotext error on {path.name}: {exc}")

    if backend_used is None:
        warnings.append(
            f"No PDF extraction backend succeeded for {path.name} (install/use pymupdf, pypdf, pdfplumber, or pdftotext)."
        )
        return {
            "pages": [],
            "backend": None,
            "empty_pages": [],
            "fulltext_status": "unreadable_pdf",
            "warnings": warnings,
        }

    empty_pages = [p["page"] for p in pages if len(normalize_for_match(p["text"])) < 20]
    non_empty_chars = sum(len(p["text"].strip()) for p in pages)
    if non_empty_chars < 50:
        status = "ocr_required_or_empty"
        warnings.append(f"PDF {path.name} extracted <50 chars across {len(pages)} pages; may be scanned image.")
    elif empty_pages:
        status = "full_text_with_empty_pages"
    else:
        status = "full_text"

    return {
        "pages": pages,
        "backend": backend_used,
        "empty_pages": empty_pages,
        "fulltext_status": status,
        "warnings": warnings,
    }


def parse_crossref_item(item: Dict[str, Any], source_path: str, pointer: str) -> Dict[str, Any]:
    titles = item.get("title")
    if isinstance(titles, list) and titles:
        title = strip_markup(str(titles[0]))
    elif isinstance(titles, str):
        title = strip_markup(titles)
    else:
        title = ""

    authors: List[str] = []
    for a in item.get("author") or []:
        if isinstance(a, dict):
            name = " ".join(x for x in (a.get("given", ""), a.get("family", "")) if x).strip()
            if name:
                authors.append(name)

    year = None
    for date_key in ("published-print", "published-online", "published", "issued", "created"):
        d = item.get(date_key)
        if isinstance(d, dict) and isinstance(d.get("date-parts"), list) and d["date-parts"]:
            parts = d["date-parts"][0]
            if isinstance(parts, list) and parts and isinstance(parts[0], int):
                year = parts[0]
                break

    venue_list = item.get("container-title")
    venue = str(venue_list[0]) if isinstance(venue_list, list) and venue_list else str(venue_list or "")
    abstract = strip_markup(str(item.get("abstract") or ""))
    refs: List[Dict[str, Any]] = []
    for r in item.get("reference") or []:
        if isinstance(r, dict):
            refs.append(
                {
                    "doi": normalize_doi(r.get("DOI") or r.get("doi")),
                    "title": r.get("article-title") or r.get("volume-title") or r.get("unstructured"),
                    "year": r.get("year"),
                    "key": r.get("key"),
                }
            )

    full_text = str(item.get("full_text") or item.get("body") or "")
    ft_status = "full_text" if len(full_text) >= 400 else ("abstract_only" if len(abstract) >= 40 else "metadata_only")

    return {
        "doi": normalize_doi(item.get("DOI") or item.get("doi")),
        "pmid": str(item.get("PMID") or "") or None,
        "pmcid": str(item.get("PMCID") or "") or None,
        "title": title,
        "authors": authors,
        "year": year,
        "venue": venue,
        "abstract": abstract,
        "full_text": full_text,
        "fulltext_status": ft_status,
        "access_status": "license_present" if item.get("license") else "metadata_record",
        "import_state": str(item.get("import_state") or "imported"),
        "references": refs,
        "source_path": source_path,
        "source_pointer": pointer,
        "source_kind": "crossref_json",
    }


def parse_europepmc_item(item: Dict[str, Any], source_path: str, pointer: str) -> Dict[str, Any]:
    title = strip_markup(str(item.get("title") or ""))
    abstract = strip_markup(str(item.get("abstractText") or item.get("abstract") or ""))
    year_raw = item.get("pubYear") or item.get("year")
    try:
        year = int(year_raw) if year_raw is not None else None
    except (ValueError, TypeError):
        year = None

    authors_str = str(item.get("authorString") or "")
    authors = [a.strip() for a in authors_str.split(",") if a.strip()] if authors_str else []
    if not authors and isinstance(item.get("authorList"), dict):
        for a in item["authorList"].get("author") or []:
            if isinstance(a, dict) and a.get("fullName"):
                authors.append(str(a["fullName"]))

    is_oa = str(item.get("isOpenAccess") or "").upper() == "Y"
    has_ft = str(item.get("inEPMC") or "").upper() == "Y" or bool(item.get("fullTextIdList"))
    full_text = str(item.get("full_text") or item.get("body") or "")
    if len(full_text) >= 400:
        ft_status = "full_text"
    elif len(abstract) >= 40:
        ft_status = "abstract_only"
    else:
        ft_status = "metadata_only"

    refs: List[Dict[str, Any]] = []
    for r in item.get("references") or []:
        if isinstance(r, dict):
            refs.append(
                {
                    "doi": normalize_doi(r.get("doi") or r.get("DOI")),
                    "pmid": str(r.get("pmid") or "") or None,
                    "title": r.get("title"),
                    "year": r.get("year"),
                }
            )

    return {
        "doi": normalize_doi(item.get("doi") or item.get("DOI")),
        "pmid": str(item.get("pmid") or "") or None,
        "pmcid": str(item.get("pmcid") or "") or None,
        "title": title,
        "authors": authors,
        "year": year,
        "venue": str(item.get("journalTitle") or item.get("bookTitle") or ""),
        "abstract": abstract,
        "full_text": full_text,
        "fulltext_status": ft_status,
        "access_status": "open_access" if (is_oa or has_ft) else "restricted_or_abstract",
        "import_state": str(item.get("import_state") or "imported"),
        "references": refs,
        "source_path": source_path,
        "source_pointer": pointer,
        "source_kind": "europepmc_json",
    }


def parse_generic_doc_dict(item: Dict[str, Any], source_path: str, pointer: str) -> Optional[Dict[str, Any]]:
    """Parse generic publisher/OpenAlex/case document dict into normalized record."""
    if not isinstance(item, dict):
        return None
    # Check Crossref shape
    if "DOI" in item and ("container-title" in item or "published-print" in item or "reference" in item):
        return parse_crossref_item(item, source_path, pointer)
    # Check EuropePMC shape
    if any(k in item for k in ("pmid", "pmcid", "abstractText", "inEPMC", "isOpenAccess")):
        return parse_europepmc_item(item, source_path, pointer)

    title = strip_markup(str(item.get("title") or item.get("paper_title") or item.get("name") or ""))
    abstract = strip_markup(str(item.get("abstract") or item.get("summary") or ""))
    if not abstract and isinstance(item.get("abstract_inverted_index"), dict):
        abstract = reconstruct_openalex_abstract(item["abstract_inverted_index"])

    body_parts: List[str] = []
    for k in ("full_text", "fulltext", "body", "text", "content", "manuscript"):
        val = item.get(k)
        if isinstance(val, str) and val.strip():
            body_parts.append(val.strip())
        elif isinstance(val, list):
            body_parts.extend(str(x) for x in val if x)
    if isinstance(item.get("sections"), dict):
        for sec_name, sec_txt in item["sections"].items():
            body_parts.append(f"{sec_name}\n{sec_txt}")
    elif isinstance(item.get("sections"), list):
        for sec in item["sections"]:
            if isinstance(sec, dict):
                heading = sec.get("heading") or sec.get("title") or sec.get("name") or ""
                stxt = sec.get("text") or sec.get("content") or ""
                body_parts.append(f"{heading}\n{stxt}".strip())

    full_text = "\n\n".join(body_parts).strip()
    doi = normalize_doi(item.get("doi") or item.get("DOI"))
    pmid = str(item.get("pmid") or item.get("PMID") or "") or None
    pmcid = str(item.get("pmcid") or item.get("PMCID") or "") or None

    if not any((title, abstract, full_text, doi, pmid, pmcid)):
        return None

    year_raw = item.get("year") or item.get("publication_year") or item.get("pub_year")
    try:
        year = int(year_raw) if year_raw is not None else None
    except (ValueError, TypeError):
        year = None

    authors_raw = item.get("authors") or item.get("author") or []
    authors: List[str] = []
    if isinstance(authors_raw, list):
        for a in authors_raw:
            if isinstance(a, str):
                authors.append(a)
            elif isinstance(a, dict):
                authors.append(str(a.get("name") or a.get("fullName") or a.get("author", "")).strip())
    elif isinstance(authors_raw, str):
        authors = [x.strip() for x in authors_raw.split(",") if x.strip()]

    refs: List[Dict[str, Any]] = []
    for r in item.get("references") or item.get("referenced_works") or item.get("citations") or []:
        if isinstance(r, str):
            refs.append({"doi": normalize_doi(r), "ref_id": r})
        elif isinstance(r, dict):
            refs.append(
                {
                    "doi": normalize_doi(r.get("doi") or r.get("DOI")),
                    "pmid": str(r.get("pmid") or "") or None,
                    "ref_id": r.get("id") or r.get("doc_id") or r.get("key"),
                    "title": r.get("title"),
                    "year": r.get("year"),
                }
            )

    explicit_status = str(item.get("fulltext_status") or "").lower()
    if explicit_status in ("full_text", "abstract_only", "metadata_only", "restricted", "pending_import"):
        ft_status = explicit_status
    elif len(full_text) >= 400:
        ft_status = "full_text"
    elif len(abstract) >= 40:
        ft_status = "abstract_only"
    else:
        ft_status = "metadata_only"

    return {
        "doc_id": str(item.get("doc_id") or item.get("id") or "") or None,
        "doi": doi,
        "pmid": pmid,
        "pmcid": pmcid,
        "title": title,
        "authors": [a for a in authors if a],
        "year": year,
        "venue": str(item.get("venue") or item.get("journal") or item.get("source") or ""),
        "abstract": abstract,
        "full_text": full_text,
        "fulltext_status": ft_status,
        "access_status": str(item.get("access_status") or ("restricted" if item.get("restricted") else "local_provided")),
        "import_state": str(item.get("import_state") or item.get("status") or "imported"),
        "references": refs,
        "study_type_hint": item.get("study_type"),
        "file_ref": item.get("file") or item.get("path") or item.get("pdf_path") or item.get("file_path"),
        "source_path": source_path,
        "source_pointer": pointer,
        "source_kind": "generic_json",
    }


def extract_from_json_payload(
    payload: Any, source_path: str, prefix: str = "$"
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Recursively extract documents, import states, and reference graph edges from JSON."""
    docs: List[Dict[str, Any]] = []
    import_states: List[Dict[str, Any]] = []
    graph_edges: List[Dict[str, Any]] = []

    def walk(obj: Any, ptr: str) -> None:
        if isinstance(obj, dict):
            # Crossref wrapper
            if "message" in obj and isinstance(obj["message"], dict):
                msg = obj["message"]
                if isinstance(msg.get("items"), list):
                    for idx, it in enumerate(msg["items"]):
                        if isinstance(it, dict):
                            docs.append(parse_crossref_item(it, source_path, f"{ptr}.message.items[{idx}]"))
                    return
                if "DOI" in msg or "title" in msg:
                    docs.append(parse_crossref_item(msg, source_path, f"{ptr}.message"))
                    return

            # EuropePMC wrapper
            if "resultList" in obj and isinstance(obj["resultList"], dict):
                res_list = obj["resultList"].get("result")
                if isinstance(res_list, list):
                    for idx, it in enumerate(res_list):
                        if isinstance(it, dict):
                            docs.append(parse_europepmc_item(it, source_path, f"{ptr}.resultList.result[{idx}]"))
                    return

            # Incremental import state block
            if any(
                k in obj
                for k in (
                    "import_state",
                    "incremental_state",
                    "incremental_import",
                    "pending_ids",
                    "failed_ids",
                    "imported_ids",
                    "watermark",
                )
            ):
                import_states.append({"source_path": source_path, "pointer": ptr, "state": obj})

            # Reference graph edges
            if "edges" in obj and isinstance(obj["edges"], list):
                for e in obj["edges"]:
                    if isinstance(e, dict):
                        graph_edges.append({"source_path": source_path, "pointer": ptr, **e})

            # Document candidate
            parsed = parse_generic_doc_dict(obj, source_path, ptr)
            if parsed is not None:
                docs.append(parsed)
                # Still inspect nested documents/papers/candidates lists if wrapper
                for subk in ("documents", "papers", "candidates", "corpus", "records", "results", "items"):
                    if subk in obj and isinstance(obj[subk], (list, dict)):
                        walk(obj[subk], f"{ptr}.{subk}")
                return

            for k, v in obj.items():
                if k in ("output_contract", "contract", "expected_output", "schema"):
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, f"{ptr}.{k}")

        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                walk(item, f"{ptr}[{idx}]")

    walk(payload, prefix)
    return docs, import_states, graph_edges


def parse_ris_or_bib(text: str, ext: str, source_path: str) -> List[Dict[str, Any]]:
    """Lightweight stdlib parser for .ris or .bib files present in /input."""
    docs: List[Dict[str, Any]] = []
    if ext == ".ris":
        entries = re.split(r"\nER\s*-\s*", text)
        for idx, ent in enumerate(entries):
            if not ent.strip():
                continue
            title = ""
            abstract = ""
            doi = None
            year = None
            authors: List[str] = []
            for line in ent.splitlines():
                m = re.match(r"^([A-Z0-9]{2})\s+-\s+(.*)$", line.strip())
                if not m:
                    continue
                tag, val = m.group(1), m.group(2).strip()
                if tag in ("TI", "T1"):
                    title = val
                elif tag in ("AB", "N2"):
                    abstract = (abstract + " " + val).strip()
                elif tag == "DO":
                    doi = normalize_doi(val)
                elif tag in ("PY", "Y1"):
                    ym = re.search(r"\d{4}", val)
                    if ym:
                        year = int(ym.group(0))
                elif tag in ("AU", "A1"):
                    authors.append(val)
            if title or doi or abstract:
                docs.append(
                    {
                        "doi": doi,
                        "pmid": None,
                        "pmcid": None,
                        "title": title,
                        "authors": authors,
                        "year": year,
                        "venue": "",
                        "abstract": abstract,
                        "full_text": "",
                        "fulltext_status": "abstract_only" if abstract else "metadata_only",
                        "access_status": "local_ris",
                        "import_state": "imported",
                        "references": [],
                        "source_path": source_path,
                        "source_pointer": f"ris_entry[{idx}]",
                        "source_kind": "ris",
                    }
                )
    elif ext == ".bib":
        chunks = re.split(r"(?m)^@\w+\s*\{", text)
        for idx, ch in enumerate(chunks[1:], start=1):
            def grab(field: str) -> str:
                m = re.search(rf"(?is)\b{field}\s*=\s*(?:\{{([^}}]*)\}}|\"([^\"]*)\")", ch)
                return (m.group(1) or m.group(2) or "").strip() if m else ""

            title = grab("title")
            abstract = grab("abstract")
            doi = normalize_doi(grab("doi"))
            year_s = grab("year")
            year = int(year_s) if year_s.isdigit() else None
            if title or doi or abstract:
                docs.append(
                    {
                        "doi": doi,
                        "pmid": None,
                        "pmcid": None,
                        "title": title,
                        "authors": [a.strip() for a in grab("author").split(" and ") if a.strip()],
                        "year": year,
                        "venue": grab("journal") or grab("booktitle"),
                        "abstract": abstract,
                        "full_text": "",
                        "fulltext_status": "abstract_only" if abstract else "metadata_only",
                        "access_status": "local_bib",
                        "import_state": "imported",
                        "references": [],
                        "source_path": source_path,
                        "source_pointer": f"bib_entry[{idx}]",
                        "source_kind": "bib",
                    }
                )
    return docs


def parse_xml_document(text: str, source_path: str) -> List[Dict[str, Any]]:
    """Lightweight stdlib parser for PubMed/JATS XML files in /input."""
    docs: List[Dict[str, Any]] = []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return docs

    # Check PubmedArticleSet or single article
    articles = root.findall(".//PubmedArticle") or root.findall(".//article")
    if not articles:
        articles = [root]
    for idx, art in enumerate(articles):
        title_el = art.find(".//ArticleTitle")
        if title_el is None:
            title_el = art.find(".//article-title")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""
        abs_els = art.findall(".//AbstractText") or art.findall(".//abstract")
        abstract = " ".join("".join(el.itertext()).strip() for el in abs_els).strip()
        body_els = art.findall(".//body")
        body = "\n".join("".join(el.itertext()).strip() for el in body_els).strip()
        doi = None
        pmid = None
        for aid in art.findall(".//ArticleId") + art.findall(".//article-id"):
            id_type = (aid.attrib.get("IdType") or aid.attrib.get("pub-id-type") or "").lower()
            val = (aid.text or "").strip()
            if id_type == "doi":
                doi = normalize_doi(val)
            elif id_type == "pmid":
                pmid = val
        if pmid is None:
            pm_el = art.find(".//PMID")
            if pm_el is not None and pm_el.text:
                pmid = pm_el.text.strip()
        if title or abstract or body or doi or pmid:
            docs.append(
                {
                    "doi": doi,
                    "pmid": pmid,
                    "pmcid": None,
                    "title": title,
                    "authors": [],
                    "year": None,
                    "venue": "",
                    "abstract": abstract,
                    "full_text": body,
                    "fulltext_status": "full_text" if len(body) >= 400 else ("abstract_only" if abstract else "metadata_only"),
                    "access_status": "local_xml",
                    "import_state": "imported",
                    "references": [],
                    "source_path": source_path,
                    "source_pointer": f"xml_article[{idx}]",
                    "source_kind": "xml",
                }
            )
    return docs


def extract_query_and_criteria(case_data: Any, task_text: str) -> Dict[str, Any]:
    """Extract research question, search query, inclusion/exclusion criteria cleanly."""
    query_parts: List[str] = []
    inclusion: List[str] = []
    exclusion: List[str] = []

    if isinstance(case_data, dict):
        for k in (
            "research_question",
            "query",
            "search_query",
            "topic",
            "question",
            "prompt",
            "task",
            "objective",
            "title",
        ):
            val = case_data.get(k)
            if isinstance(val, str) and val.strip():
                query_parts.append(val.strip())
            elif isinstance(val, list):
                query_parts.extend(str(x).strip() for x in val if x)
        for k in ("inclusion_criteria", "include_criteria", "scope"):
            val = case_data.get(k)
            if isinstance(val, list):
                inclusion.extend(str(x) for x in val if x)
            elif isinstance(val, str) and val.strip():
                inclusion.append(val.strip())
        for k in ("exclusion_criteria", "exclude_criteria"):
            val = case_data.get(k)
            if isinstance(val, list):
                exclusion.extend(str(x) for x in val if x)
            elif isinstance(val, str) and val.strip():
                exclusion.append(val.strip())

    if not query_parts and task_text.strip():
        query_parts.append(task_text.strip()[:500])

    return {
        "research_question": " | ".join(dict.fromkeys(query_parts)) if query_parts else "",
        "inclusion_criteria": inclusion,
        "exclusion_criteria": exclusion,
    }


def merge_duplicate_docs(raw_docs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deduplicate documents by DOI/PMID/PMCID/title and flag metadata conflicts."""
    merged: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    key_to_idx: Dict[str, int] = {}

    def doc_keys(d: Dict[str, Any]) -> List[str]:
        ks: List[str] = []
        if d.get("doi"):
            ks.append(f"doi:{d['doi']}")
        if d.get("pmid"):
            ks.append(f"pmid:{d['pmid']}")
        if d.get("pmcid"):
            ks.append(f"pmcid:{d['pmcid']}")
        if d.get("title"):
            tnorm = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", d["title"].lower())
            if len(tnorm) >= 12:
                ks.append(f"title:{tnorm[:120]}")
        return ks

    for raw in raw_docs:
        ks = doc_keys(raw)
        match_idx = None
        for k in ks:
            if k in key_to_idx:
                match_idx = key_to_idx[k]
                break

        if match_idx is None:
            idx = len(merged)
            rec = dict(raw)
            rec["provenance_sources"] = [
                {"source_path": raw.get("source_path"), "source_pointer": raw.get("source_pointer"), "kind": raw.get("source_kind")}
            ]
            merged.append(rec)
            for k in ks:
                key_to_idx[k] = idx
        else:
            existing = merged[match_idx]
            existing["provenance_sources"].append(
                {"source_path": raw.get("source_path"), "source_pointer": raw.get("source_pointer"), "kind": raw.get("source_kind")}
            )
            # Detect conflicts
            if existing.get("year") and raw.get("year") and existing["year"] != raw["year"]:
                conflicts.append(
                    {
                        "type": "year_conflict",
                        "doi_or_title": existing.get("doi") or existing.get("title"),
                        "existing_year": existing["year"],
                        "new_year": raw["year"],
                        "sources": [existing.get("source_path"), raw.get("source_path")],
                    }
                )
            if existing.get("title") and raw.get("title"):
                t1 = normalize_for_match(existing["title"]).lower()
                t2 = normalize_for_match(raw["title"]).lower()
                if t1 != t2 and t1[:30] != t2[:30]:
                    conflicts.append(
                        {
                            "type": "title_conflict",
                            "doi": existing.get("doi"),
                            "title_a": existing["title"],
                            "title_b": raw["title"],
                        }
                    )
            # Enrich missing fields from duplicate record
            for fld in ("doi", "pmid", "pmcid", "title", "year", "venue"):
                if not existing.get(fld) and raw.get(fld):
                    existing[fld] = raw[fld]
            if len(raw.get("abstract") or "") > len(existing.get("abstract") or ""):
                existing["abstract"] = raw["abstract"]
            if len(raw.get("full_text") or "") > len(existing.get("full_text") or ""):
                existing["full_text"] = raw["full_text"]
                existing["pages"] = raw.get("pages") or existing.get("pages")
                existing["fulltext_status"] = raw.get("fulltext_status", existing.get("fulltext_status"))
            if not existing.get("authors") and raw.get("authors"):
                existing["authors"] = raw["authors"]
            if raw.get("references"):
                existing.setdefault("references", []).extend(raw["references"])
            for k in ks:
                key_to_idx[k] = match_idx

    # Assign stable doc_ids
    for i, rec in enumerate(merged, start=1):
        if not rec.get("doc_id"):
            rec["doc_id"] = f"DOC_{i:03d}"
    return merged, conflicts


def build_reference_graph(
    docs: List[Dict[str, Any]], extra_edges: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Build retained reference graph linking in-corpus documents and marking external refs."""
    doi_map: Dict[str, str] = {}
    pmid_map: Dict[str, str] = {}
    title_map: Dict[str, str] = {}

    nodes: List[Dict[str, Any]] = []
    for d in docs:
        did = d["doc_id"]
        nodes.append(
            {
                "node_id": did,
                "in_corpus": True,
                "doi": d.get("doi"),
                "pmid": d.get("pmid"),
                "title": d.get("title"),
                "fulltext_status": d.get("fulltext_status"),
            }
        )
        if d.get("doi"):
            doi_map[d["doi"]] = did
        if d.get("pmid"):
            pmid_map[d["pmid"]] = did
        if d.get("title"):
            tn = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", d["title"].lower())
            if len(tn) >= 12:
                title_map[tn[:120]] = did

    edges: List[Dict[str, Any]] = []
    unresolved_count = 0
    seen_edges = set()

    for d in docs:
        src_id = d["doc_id"]
        for ref in d.get("references") or []:
            r_doi = normalize_doi(ref.get("doi"))
            r_pmid = ref.get("pmid")
            r_title = str(ref.get("title") or "")
            target_id = None
            if r_doi and r_doi in doi_map:
                target_id = doi_map[r_doi]
            elif r_pmid and str(r_pmid) in pmid_map:
                target_id = pmid_map[str(r_pmid)]
            elif r_title:
                tn = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", r_title.lower())
                if len(tn) >= 12 and tn[:120] in title_map:
                    target_id = title_map[tn[:120]]

            status = "resolved_in_corpus" if target_id else "external_unfetched"
            if not target_id:
                unresolved_count += 1
            tgt_label = target_id or r_doi or r_pmid or r_title[:80] or str(ref.get("ref_id") or "unknown_ref")
            ekey = (src_id, tgt_label)
            if ekey in seen_edges:
                continue
            seen_edges.add(ekey)
            edges.append(
                {
                    "from": src_id,
                    "to": tgt_label,
                    "relation": "cites",
                    "resolution": status,
                    "cited_doi": r_doi,
                }
            )

    for ee in extra_edges:
        src = str(ee.get("from") or ee.get("source") or "")
        tgt = str(ee.get("to") or ee.get("target") or "")
        if src and tgt and (src, tgt) not in seen_edges:
            seen_edges.add((src, tgt))
            edges.append(
                {
                    "from": src,
                    "to": tgt,
                    "relation": str(ee.get("relation") or "cites"),
                    "resolution": str(ee.get("resolution") or "provided_edge"),
                    "source_path": ee.get("source_path"),
                }
            )

    return {
        "nodes": nodes,
        "edges": edges,
        "in_corpus_nodes": len(nodes),
        "total_edges": len(edges),
        "unresolved_external_refs": unresolved_count,
    }


def prelocate_checkpoint_evidence(
    doc: Dict[str, Any], units: List[Dict[str, Any]], scales_data: Dict[str, Any]
) -> Dict[str, Any]:
    """Classify study type and pre-locate candidate verbatim quotes for every scale checkpoint."""
    full_text = doc.get("full_text") or ""
    abstract = doc.get("abstract") or ""
    combined = (abstract + "\n" + full_text).strip()
    ft_status = doc.get("fulltext_status", "metadata_only")

    stype_info = classify_study_type(combined, doc)
    hint = str(doc.get("study_type_hint") or "").lower().strip()
    scales_map = scales_data.get("scales") or {}
    chosen_type = stype_info["study_type"]
    if hint in scales_map:
        chosen_type = hint

    scale = scales_map.get(chosen_type) or scales_map.get("general_empirical") or {}
    checkpoints = scale.get("checkpoints") or []

    unit_tokens = [tokenize_bilingual(u["text"]) for u in units]
    pre_mapped: List[Dict[str, Any]] = []

    for cp in checkpoints:
        kws = [str(k).lower() for k in (cp.get("evidence_keywords") or [])]
        kw_tokens = tokenize_bilingual(" ".join(kws))
        bm_scores = score_bm25_light(kw_tokens, unit_tokens) if units and kw_tokens else []

        ranked_units: List[Tuple[float, Dict[str, Any], List[str]]] = []
        for idx, u in enumerate(units):
            ut_low = u["text"].lower()
            exact_hits = [kw for kw in kws if kw in ut_low]
            sc = (bm_scores[idx] if idx < len(bm_scores) else 0.0) + 2.5 * len(exact_hits)
            if sc > 0:
                ranked_units.append((sc, u, exact_hits))
        ranked_units.sort(key=lambda x: x[0], reverse=True)
        top_matches = [
            {
                "unit_id": u["unit_id"],
                "kind": u["kind"],
                "page": u["page"],
                "section": u["section"],
                "paragraph_or_table": u["paragraph_or_table"],
                "quote": u["text"],
                "matched_keywords": hits,
                "score": round(sc, 4),
            }
            for sc, u, hits in ranked_units[:3]
        ]

        if ft_status not in ("full_text", "full_text_with_empty_pages") and not top_matches:
            prelim_status = "证据不足"
        elif not top_matches:
            prelim_status = "证据不足"
        else:
            prelim_status = "needs_llm_verification"

        pre_mapped.append(
            {
                "checkpoint_id": cp["checkpoint_id"],
                "dimension": cp["category"],
                "checkpoint_name": cp["name"],
                "critical": bool(cp.get("critical")),
                "required_evidence": cp["required_evidence"],
                "abstention_condition": cp["abstention_condition"],
                "preliminary_status": prelim_status,
                "candidate_evidence": top_matches,
            }
        )

    return {
        "detected_study_type": chosen_type,
        "classification_confidence": stype_info["confidence"],
        "classification_signals": stype_info["matched_signals"],
        "scale_id": scale.get("scale_id", "scale_general_empirical_v1"),
        "scale_name": scale.get("display_name", "General Empirical Appraisal"),
        "checkpoints": pre_mapped,
    }


def build_draft_result(
    case_id: str,
    contract_info: Dict[str, Any],
    query_info: Dict[str, Any],
    docs: List[Dict[str, Any]],
    ref_graph: Dict[str, Any],
    import_states: List[Dict[str, Any]],
    conflicts: List[Dict[str, Any]],
    appraisals_pre: List[Dict[str, Any]],
    warnings: List[str],
    sources_used: List[str],
) -> Dict[str, Any]:
    """Create a schema-compatible draft_result.json honoring output_contract fields."""
    import_summary = {
        "imported": sum(1 for d in docs if d.get("import_state") == "imported"),
        "pending": sum(1 for d in docs if d.get("import_state") == "pending"),
        "failed": sum(1 for d in docs if d.get("import_state") == "failed"),
        "abstract_only": sum(1 for d in docs if d.get("fulltext_status") == "abstract_only"),
        "restricted": sum(1 for d in docs if "restricted" in str(d.get("access_status", "")).lower()),
        "raw_state_manifests": import_states,
    }

    candidates_view = [
        {
            "doc_id": d["doc_id"],
            "title": d.get("title") or "",
            "identifiers": {"doi": d.get("doi"), "pmid": d.get("pmid"), "pmcid": d.get("pmcid")},
            "year": d.get("year"),
            "venue": d.get("venue") or "",
            "relevance_score": d.get("relevance_score", 0.0),
            "matched_query_terms": d.get("matched_query_terms", []),
            "screening_decision": d.get("screening_decision", "review_needed"),
            "relevance_rationale": d.get("relevance_rationale", ""),
            "fulltext_status": d.get("fulltext_status"),
            "access_status": d.get("access_status"),
            "import_state": d.get("import_state"),
            "source_provenance": d.get("provenance_sources", []),
        }
        for d in docs
    ]

    appraisals_scaffold = []
    for ap in appraisals_pre:
        eval_rows = []
        abstentions = []
        flagged = []
        for cp in ap["checkpoints"]:
            top_ev = cp["candidate_evidence"][0] if cp["candidate_evidence"] else None
            is_missing = cp["preliminary_status"] == "证据不足"
            risk_label = "证据不足" if is_missing else "可能存在"
            if is_missing:
                abstentions.append(cp["checkpoint_id"])
            flagged.append(cp["checkpoint_id"])
            eval_rows.append(
                {
                    "checkpoint_id": cp["checkpoint_id"],
                    "dimension": cp["dimension"],
                    "checkpoint_name": cp["checkpoint_name"],
                    "judgment": "证据不足" if is_missing else "待LLM核验原文后定级",
                    "bias_or_risk_level": risk_label,
                    "evidence_quote": top_ev["quote"] if top_ev else None,
                    "evidence_location": {
                        "source_path": ap["source_path"],
                        "page": top_ev["page"] if top_ev else None,
                        "section": top_ev["section"] if top_ev else None,
                        "paragraph_or_table": top_ev["paragraph_or_table"] if top_ev else None,
                    },
                    "rationale": (
                        "Full text or checkpoint-specific verbatim evidence unavailable in local input."
                        if is_missing
                        else "Preliminary candidate quote extracted; verify full context before finalizing."
                    ),
                    "needs_human_review": True,
                }
            )

        appraisals_scaffold.append(
            {
                "doc_id": ap["doc_id"],
                "title": ap["title"],
                "detected_study_type": ap["detected_study_type"],
                "scale_id": ap["scale_id"],
                "fulltext_status": ap["fulltext_status"],
                "evaluation_table": eval_rows,
                "overall_grade": (
                    "indeterminate_insufficient_evidence"
                    if ap["fulltext_status"] not in ("full_text", "full_text_with_empty_pages")
                    else "moderate_quality_some_concerns"
                ),
                "aggregation_rationale": "Draft scaffold generated by intake_corpus.py; finalize after verifying each checkpoint verbatim.",
                "abstention_items": abstentions,
                "review_adjudication": {
                    "flagged_items": flagged,
                    "adjudication_status": "pending_agent_and_human_review",
                },
            }
        )

    draft: Dict[str, Any] = {
        "case_id": case_id,
        "status": "partial",
        "search_scope": {
            "research_question": query_info["research_question"],
            "corpus_mode": "offline_local_source_bound",
            "live_remote_coverage": False,
            "inclusion_criteria": query_info["inclusion_criteria"],
            "exclusion_criteria": query_info["exclusion_criteria"],
            "coverage_gaps_and_omissions": warnings
            + [
                "Offline local corpus only; no live remote database query or global novelty claim performed."
            ],
        },
        "import_state_summary": import_summary,
        "retrieval_candidates": candidates_view,
        "reference_graph": ref_graph,
        "metadata_conflicts": conflicts,
        "quality_appraisals": appraisals_scaffold,
        "sources": sorted(set(sources_used)),
        "uncertainty": warnings
        + [
            "Preliminary intake scaffold only; LLM agent must verify every quote and judgment in context before writing /app/output/result.json."
        ],
        "change_records": [
            "Initial local corpus ingestion, reference graph construction, and study-type checkpoint pre-mapping completed by intake_corpus.py."
        ],
    }

    # Ensure every key in output_contract is present in draft
    contract_fields = contract_info.get("fields") or {}
    alias_map = {
        "results": candidates_view,
        "candidates": candidates_view,
        "retrieval_results": candidates_view,
        "screening_results": candidates_view,
        "appraisals": appraisals_scaffold,
        "quality_evaluation": appraisals_scaffold,
        "evaluation_table": appraisals_scaffold[0]["evaluation_table"] if appraisals_scaffold else [],
        "evidence_records": appraisals_scaffold,
        "import_state": import_summary,
        "import_states": import_summary,
        "conflicts": conflicts,
        "omissions": draft["search_scope"]["coverage_gaps_and_omissions"],
        "limitations": draft["search_scope"]["coverage_gaps_and_omissions"],
        "query": query_info["research_question"],
        "research_question": query_info["research_question"],
    }
    for fname, fspec in contract_fields.items():
        if fname not in draft:
            if fname in alias_map:
                draft[fname] = alias_map[fname]
            else:
                draft[fname] = default_value_for_spec(fspec)

    return draft


def run_intake(case_path: Path, task_path: Path, input_dir: Path, out_dir: Path) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    warnings: List[str] = []
    sources_used: List[str] = []

    case_data: Any = {}
    if case_path.exists():
        loaded, err = load_json_safe(case_path)
        if err:
            warnings.append(err)
        else:
            case_data = loaded
            sources_used.append(str(case_path))
    else:
        warnings.append(f"Missing case file: {case_path}")

    task_text = ""
    if task_path.exists():
        task_text, _ = read_text_with_fallback(task_path)
        sources_used.append(str(task_path))
    else:
        warnings.append(f"Missing task file: {task_path}")

    case_id = "unknown_case"
    if isinstance(case_data, dict):
        case_id = str(case_data.get("case_id") or case_data.get("id") or "unknown_case")

    contract_info = parse_output_contract(case_data)
    query_info = extract_query_and_criteria(case_data, task_text)
    scales_data = load_scales(SKILL_ROOT)
    if "error" in scales_data:
        warnings.append(f"Scales warning: {scales_data['error']}")

    raw_docs: List[Dict[str, Any]] = []
    import_states: List[Dict[str, Any]] = []
    extra_edges: List[Dict[str, Any]] = []

    # 1. Extract embedded docs/import_states/graph from case.json
    if case_data:
        d_c, imp_c, ed_c = extract_from_json_payload(case_data, str(case_path), "$")
        raw_docs.extend(d_c)
        import_states.extend(imp_c)
        extra_edges.extend(ed_c)

    # 2. Discover files in input_dir (plus any explicit paths in raw_docs)
    candidate_files: List[Path] = []
    if input_dir.exists() and input_dir.is_dir():
        for root, dirs, files in os.walk(input_dir):
            dirs[:] = [d for d in sorted(dirs) if not d.startswith(".") and d != "__pycache__"]
            for fn in sorted(files):
                fpath = Path(root) / fn
                if fpath.resolve() in {case_path.resolve(), task_path.resolve()}:
                    continue
                candidate_files.append(fpath)

    # Also resolve any file_ref paths inside embedded docs if relative to input_dir
    seen_paths = {p.resolve() for p in candidate_files}
    for rd in list(raw_docs):
        fref = rd.get("file_ref")
        if isinstance(fref, str) and fref.strip():
            p = Path(fref)
            if not p.is_absolute():
                p = input_dir / fref
            if p.exists() and p.is_file() and p.resolve() not in seen_paths:
                candidate_files.append(p)
                seen_paths.add(p.resolve())

    file_parse_reports: List[Dict[str, Any]] = []
    for fpath in candidate_files:
        ext = fpath.suffix.lower()
        sp = str(fpath)
        sources_used.append(sp)

        if ext == ".pdf":
            pdf_res = extract_pdf_pages(fpath)
            warnings.extend(pdf_res["warnings"])
            full_text = "\n\n".join(p["text"] for p in pdf_res["pages"]).strip()
            file_parse_reports.append(
                {
                    "path": sp,
                    "kind": "pdf",
                    "backend": pdf_res["backend"],
                    "page_count": len(pdf_res["pages"]),
                    "empty_pages": pdf_res["empty_pages"],
                    "fulltext_status": pdf_res["fulltext_status"],
                }
            )
            raw_docs.append(
                {
                    "doi": None,
                    "pmid": None,
                    "pmcid": None,
                    "title": fpath.stem.replace("_", " "),
                    "authors": [],
                    "year": None,
                    "venue": "",
                    "abstract": "",
                    "full_text": full_text,
                    "pages": pdf_res["pages"],
                    "fulltext_status": pdf_res["fulltext_status"],
                    "access_status": "local_pdf",
                    "import_state": "imported",
                    "references": [],
                    "source_path": sp,
                    "source_pointer": "pdf_pages",
                    "source_kind": "pdf",
                }
            )
        elif ext in (".json", ".jsonl"):
            if ext == ".jsonl":
                txt, _ = read_text_with_fallback(fpath)
                for idx, line in enumerate(txt.splitlines()):
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        d_j, imp_j, ed_j = extract_from_json_payload(obj, sp, f"$line[{idx}]")
                        raw_docs.extend(d_j)
                        import_states.extend(imp_j)
                        extra_edges.extend(ed_j)
                    except json.JSONDecodeError as exc:
                        warnings.append(f"Invalid JSONL line {idx} in {fpath.name}: {exc}")
            else:
                jdata, jerr = load_json_safe(fpath)
                if jerr:
                    warnings.append(jerr)
                else:
                    d_j, imp_j, ed_j = extract_from_json_payload(jdata, sp, "$")
                    raw_docs.extend(d_j)
                    import_states.extend(imp_j)
                    extra_edges.extend(ed_j)
            file_parse_reports.append({"path": sp, "kind": ext.lstrip("."), "status": "parsed"})
        elif ext in (".txt", ".md", ".html", ".htm"):
            txt, enc = read_text_with_fallback(fpath)
            if ext in (".html", ".htm"):
                txt = strip_markup(txt)
            first_line = next((ln.strip("# ").strip() for ln in txt.splitlines() if ln.strip()), fpath.stem)
            ft_st = "full_text" if len(txt.strip()) >= 400 else ("abstract_only" if len(txt.strip()) >= 40 else "metadata_only")
            raw_docs.append(
                {
                    "doi": None,
                    "pmid": None,
                    "pmcid": None,
                    "title": first_line[:160],
                    "authors": [],
                    "year": None,
                    "venue": "",
                    "abstract": "",
                    "full_text": txt,
                    "pages": [{"page": None, "text": txt}],
                    "fulltext_status": ft_st,
                    "access_status": "local_text",
                    "import_state": "imported",
                    "references": [],
                    "source_path": sp,
                    "source_pointer": "full_file",
                    "source_kind": ext.lstrip("."),
                }
            )
            file_parse_reports.append({"path": sp, "kind": ext.lstrip("."), "encoding": enc, "fulltext_status": ft_st})
        elif ext in (".csv", ".tsv"):
            txt, enc = read_text_with_fallback(fpath)
            delim = "\t" if ext == ".tsv" else ","
            rows = list(csv.DictReader(txt.splitlines(), delimiter=delim))
            for ridx, row in enumerate(rows):
                parsed = parse_generic_doc_dict(dict(row), sp, f"row[{ridx}]")
                if parsed:
                    raw_docs.append(parsed)
            if not rows:
                warnings.append(f"Empty or headerless table file: {fpath.name}")
            file_parse_reports.append({"path": sp, "kind": ext.lstrip("."), "rows": len(rows), "encoding": enc})
        elif ext in (".ris", ".bib"):
            txt, enc = read_text_with_fallback(fpath)
            parsed_refs = parse_ris_or_bib(txt, ext, sp)
            raw_docs.extend(parsed_refs)
            file_parse_reports.append({"path": sp, "kind": ext.lstrip("."), "entries": len(parsed_refs)})
        elif ext == ".xml":
            txt, enc = read_text_with_fallback(fpath)
            parsed_xml = parse_xml_document(txt, sp)
            raw_docs.extend(parsed_xml)
            file_parse_reports.append({"path": sp, "kind": "xml", "entries": len(parsed_xml)})
        else:
            warnings.append(f"Unparsed auxiliary file in input_dir: {fpath.name}")

    docs, conflicts = merge_duplicate_docs(raw_docs)
    if not docs:
        warnings.append("No candidate documents or literature records discovered in /input.")

    # 3. Local relevance scoring
    q_tokens = tokenize_bilingual(query_info["research_question"])
    doc_texts_toks = [
        tokenize_bilingual(" ".join(filter(None, [d.get("title"), d.get("abstract"), (d.get("full_text") or "")[:4000]])))
        for d in docs
    ]
    bm_scores = score_bm25_light(q_tokens, doc_texts_toks) if q_tokens else [0.0] * len(docs)
    q_unique = list(dict.fromkeys(q_tokens))

    for d, sc, d_toks in zip(docs, bm_scores, doc_texts_toks):
        matched = [t for t in q_unique if t in set(d_toks)][:20]
        d["relevance_score"] = sc
        d["matched_query_terms"] = matched
        if d.get("import_state") in ("pending", "failed"):
            d["screening_decision"] = "pending_or_failed_import"
            d["relevance_rationale"] = f"Import state is {d.get('import_state')}; metadata score={sc}."
        elif not q_unique:
            d["screening_decision"] = "include"
            d["relevance_rationale"] = "No restrictive search query provided; included from case corpus."
        elif sc > 0.0:
            d["screening_decision"] = "include"
            d["relevance_rationale"] = f"Matched {len(matched)} query terms (BM25={sc}): {', '.join(matched[:8])}."
        else:
            d["screening_decision"] = "exclude_or_low_match"
            d["relevance_rationale"] = "Zero lexical overlap with extracted research query."

    docs.sort(key=lambda x: x.get("relevance_score", 0.0), reverse=True)

    # 4. Reference graph & checkpoint evidence pre-mapping
    ref_graph = build_reference_graph(docs, extra_edges)
    indexed_docs: List[Dict[str, Any]] = []
    appraisals_pre: List[Dict[str, Any]] = []

    for d in docs:
        pages = d.get("pages")
        if not pages:
            combined_parts = []
            if d.get("abstract"):
                combined_parts.append(f"Abstract\n{d['abstract']}")
            if d.get("full_text"):
                combined_parts.append(d["full_text"])
            pages = [{"page": None, "text": "\n\n".join(combined_parts)}]

        units = extract_indexed_units(pages)
        pre_ap = prelocate_checkpoint_evidence(d, units, scales_data)
        pre_ap["doc_id"] = d["doc_id"]
        pre_ap["title"] = d.get("title") or ""
        pre_ap["fulltext_status"] = d.get("fulltext_status")
        pre_ap["source_path"] = d.get("source_path")
        appraisals_pre.append(pre_ap)

        indexed_docs.append(
            {
                "doc_id": d["doc_id"],
                "title": d.get("title") or "",
                "doi": d.get("doi"),
                "pmid": d.get("pmid"),
                "pmcid": d.get("pmcid"),
                "year": d.get("year"),
                "venue": d.get("venue") or "",
                "authors": d.get("authors") or [],
                "fulltext_status": d.get("fulltext_status"),
                "access_status": d.get("access_status"),
                "import_state": d.get("import_state"),
                "relevance_score": d.get("relevance_score", 0.0),
                "screening_decision": d.get("screening_decision"),
                "source_path": d.get("source_path"),
                "abstract": d.get("abstract") or "",
                "raw_text_for_verification": "\n\n".join(
                    filter(None, [d.get("title"), d.get("abstract"), d.get("full_text")])
                ),
                "unit_count": len(units),
                "units": units[:400],
            }
        )

    intake_bundle = {
        "case_id": case_id,
        "output_contract": contract_info,
        "query_info": query_info,
        "file_parse_reports": file_parse_reports,
        "import_states": import_states,
        "metadata_conflicts": conflicts,
        "reference_graph": ref_graph,
        "documents": indexed_docs,
        "preliminary_appraisals": appraisals_pre,
        "ingestion_warnings": warnings,
        "sources": sorted(set(sources_used)),
    }

    draft_result = build_draft_result(
        case_id=case_id,
        contract_info=contract_info,
        query_info=query_info,
        docs=docs,
        ref_graph=ref_graph,
        import_states=import_states,
        conflicts=conflicts,
        appraisals_pre=appraisals_pre,
        warnings=warnings,
        sources_used=sources_used,
    )

    dump_json_finite(intake_bundle, out_dir / "intake_bundle.json")
    dump_json_finite(draft_result, out_dir / "draft_result.json")

    return {
        "case_id": case_id,
        "documents_found": len(docs),
        "reference_edges": ref_graph["total_edges"],
        "conflicts": len(conflicts),
        "warnings": len(warnings),
        "intake_bundle": str(out_dir / "intake_bundle.json"),
        "draft_result": str(out_dir / "draft_result.json"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest case corpus and scaffold quality appraisal.")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json")
    parser.add_argument("--task", default="/input/task.md", help="Path to task.md")
    parser.add_argument("--input-dir", default="/input", help="Directory containing case input files")
    parser.add_argument("--out-dir", default="/app/work", help="Output working directory")
    args = parser.parse_args()

    summary = run_intake(
        case_path=Path(args.case),
        task_path=Path(args.task),
        input_dir=Path(args.input_dir),
        out_dir=Path(args.out_dir),
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
