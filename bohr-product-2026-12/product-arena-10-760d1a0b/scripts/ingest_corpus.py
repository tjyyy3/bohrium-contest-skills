#!/usr/bin/env python3
"""Step 1: Ingest and normalize multi-paper scientific corpora with strict provenance.

Supports:
- Harbor revised multi-paper bundles: case.json, corpus-manifest.json,
  primary-material.json, secondary-material.json, material.json, secondary-publisher.xml / .jats.txt
- General JSON, JATS/XML, Markdown, TXT, and optional PDF (pdftotext/pypdf/fitz) inputs.

Key guarantees:
1. Root DOI/title/authors from case.json belong ONLY to the primary paper and are
   never copied onto secondary papers.
2. Same-paper alternate formats (e.g. primary-material.md alongside primary-material.json)
   are deduplicated into a single source_id and never counted as cross-paper evidence.
3. JATS paragraph IDs are strictly separated from PDF page numbers (pdf_page_available=False
   when no real PDF is parsed).
4. Inline formulas/subscripts/superscripts in JATS XML are extracted for cross-checking
   against linearized JSON text.
5. Malformed, missing, or empty files are captured gracefully with honest status and
   manual takeover points.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    dedupe_preserve_order,
    normalize_term,
    normalize_whitespace,
    read_json,
    sha256_file,
    sha256_text,
    utc_now_iso,
    write_json,
)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _is_xml_like_file(path: Path) -> bool:
    """Return True for .xml files, .jats.txt files, or .txt files whose content starts with XML/JATS root tags."""
    name_l = path.name.lower()
    if path.suffix.lower() == ".xml" or name_l.endswith(".jats.txt"):
        return True
    if path.suffix.lower() == ".txt":
        try:
            head = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff \t\r\n")[:64].lower()
            return head.startswith("<?xml") or head.startswith("<article")
        except Exception:
            return False
    return False


def _xml_text_with_markup(elem: ET.Element) -> Tuple[str, str, List[Dict[str, str]]]:
    """Return (plain_linearized_text, markup_annotated_text, formula_annotations)."""
    formulas: List[Dict[str, str]] = []

    def walk(node: ET.Element) -> Tuple[str, str]:
        tag = _strip_ns(node.tag)
        plain_parts: List[str] = []
        annot_parts: List[str] = []
        if node.text:
            plain_parts.append(node.text)
            annot_parts.append(node.text)
        for child in node:
            ctag = _strip_ns(child.tag)
            cp, ca = walk(child)
            if ctag == "sub":
                plain_parts.append(cp)
                annot_parts.append(f"_{{{ca}}}")
                formulas.append({"tag": "sub", "linearized": cp.strip(), "structured": f"_{{{ca.strip()}}}"})
            elif ctag == "sup":
                plain_parts.append(cp)
                annot_parts.append(f"^{{{ca}}}")
                formulas.append({"tag": "sup", "linearized": cp.strip(), "structured": f"^{{{ca.strip()}}}"})
            elif ctag in {"inline-formula", "disp-formula", "tex-math"}:
                plain_parts.append(cp)
                annot_parts.append(f"[FORMULA:{ca}]")
                formulas.append({"tag": ctag, "linearized": normalize_whitespace(cp), "structured": normalize_whitespace(ca)})
            else:
                plain_parts.append(cp)
                annot_parts.append(ca)
            if child.tail:
                plain_parts.append(child.tail)
                annot_parts.append(child.tail)
        return "".join(plain_parts), "".join(annot_parts)

    plain, annot = walk(elem)
    return normalize_whitespace(plain), normalize_whitespace(annot), formulas


def parse_jats_xml(xml_path: Path) -> Dict[str, Any]:
    """Extract metadata, paragraphs, and sub/sup/formula markup from JATS or publisher XML."""
    tree = ET.parse(xml_path)
    root = tree.getroot()

    doi: Optional[str] = None
    title: Optional[str] = None
    authors: List[str] = []
    license_text: Optional[str] = None
    paragraphs: List[Dict[str, Any]] = []
    formula_checks: List[Dict[str, Any]] = []

    for elem in root.iter():
        tag = _strip_ns(elem.tag)
        if tag == "article-id" and elem.attrib.get("pub-id-type", "").lower() == "doi":
            val = normalize_whitespace("".join(elem.itertext()))
            if val:
                doi = val
        elif tag == "article-title" and not title:
            val = normalize_whitespace("".join(elem.itertext()))
            if val:
                title = val
        elif tag == "contrib" and elem.attrib.get("contrib-type", "author") == "author":
            surname = ""
            given = ""
            for sub in elem.iter():
                stag = _strip_ns(sub.tag)
                if stag == "surname":
                    surname = normalize_whitespace("".join(sub.itertext()))
                elif stag == "given-names":
                    given = normalize_whitespace("".join(sub.itertext()))
            full = f"{given} {surname}".strip()
            if full:
                authors.append(full)
        elif tag in {"license-p", "license"} and not license_text:
            val = normalize_whitespace("".join(elem.itertext()))
            if val:
                license_text = val

    # Walk sections and paragraphs to preserve section context + JATS paragraph IDs
    p_counter = 0

    def walk_body(node: ET.Element, section_title: str = "body") -> None:
        nonlocal p_counter
        tag = _strip_ns(node.tag)
        cur_sec = section_title
        if tag in {"sec", "abstract"}:
            if tag == "abstract":
                cur_sec = "Abstract"
            for child in node:
                if _strip_ns(child.tag) == "title":
                    t = normalize_whitespace("".join(child.itertext()))
                    if t:
                        cur_sec = t
                    break
        if tag == "p":
            p_counter += 1
            pid = node.attrib.get("id") or f"xml-p-{p_counter}"
            plain, annot, formulas = _xml_text_with_markup(node)
            if plain:
                paragraphs.append(
                    {
                        "paragraph_id": pid,
                        "section": cur_sec,
                        "text": plain,
                        "xml_annotated_text": annot,
                        "locator_type": "jats_paragraph_id" if node.attrib.get("id") else "xml_element_id",
                        "has_formula_markup": bool(formulas),
                    }
                )
                if formulas:
                    formula_checks.append(
                        {
                            "paragraph_id": pid,
                            "section": cur_sec,
                            "linearized_text": plain,
                            "xml_annotated_text": annot,
                            "markup_items": formulas,
                        }
                    )
            return
        for child in node:
            walk_body(child, cur_sec)

    walk_body(root)
    return {
        "doi": doi,
        "title": title,
        "authors": dedupe_preserve_order(authors),
        "license": license_text,
        "paragraphs": paragraphs,
        "formula_checks": formula_checks,
    }


def _extract_paragraphs_from_json_payload(payload: Any, default_source_id: str) -> List[Dict[str, Any]]:
    """Flexibly normalize paragraph lists from diverse JSON schemas."""
    out: List[Dict[str, Any]] = []

    def add_para(item: Any, idx: int, section_default: str = "body", sid_default: str = default_source_id) -> None:
        if isinstance(item, str):
            text = normalize_whitespace(item)
            if text:
                out.append(
                    {
                        "source_id": sid_default,
                        "paragraph_id": f"p-{idx}",
                        "section": section_default,
                        "text": text,
                        "locator_type": "section_paragraph",
                    }
                )
            return
        if not isinstance(item, dict):
            return
        text = item.get("text") or item.get("content") or item.get("body") or item.get("paragraph") or ""
        text = normalize_whitespace(str(text)) if text is not None else ""
        if not text:
            return
        pid = (
            item.get("paragraph_id")
            or item.get("jats_paragraph_id")
            or item.get("pid")
            or item.get("id")
            or f"p-{idx}"
        )
        sid = item.get("source_id") or item.get("paper_id") or item.get("doc_id") or sid_default
        sec = item.get("section") or item.get("section_title") or item.get("heading") or section_default
        loc_type = item.get("locator_type")
        if not loc_type:
            if item.get("paragraph_id") or item.get("jats_paragraph_id") or re.match(r"^[a-zA-Z]*p[-_]?\d+", str(pid)):
                loc_type = "jats_paragraph_id"
            else:
                loc_type = "section_paragraph"
        out.append(
            {
                "source_id": str(sid),
                "paragraph_id": str(pid),
                "section": str(sec),
                "text": text,
                "locator_type": str(loc_type),
            }
        )

    if isinstance(payload, list):
        for i, item in enumerate(payload, 1):
            add_para(item, i)
    elif isinstance(payload, dict):
        sid_here = str(payload.get("source_id") or payload.get("paper_id") or payload.get("id") or default_source_id)
        if isinstance(payload.get("paragraphs"), list):
            for i, item in enumerate(payload["paragraphs"], 1):
                add_para(item, i, sid_default=sid_here)
        if isinstance(payload.get("sections"), list):
            idx = len(out)
            for sec in payload["sections"]:
                if not isinstance(sec, dict):
                    continue
                sec_name = str(sec.get("title") or sec.get("heading") or sec.get("section") or "body")
                for item in sec.get("paragraphs", []) or []:
                    idx += 1
                    add_para(item, idx, section_default=sec_name, sid_default=sid_here)
        for multi_key in ("documents", "papers", "sources", "materials"):
            if isinstance(payload.get(multi_key), list):
                for doc in payload[multi_key]:
                    if isinstance(doc, dict):
                        dsid = str(doc.get("source_id") or doc.get("paper_id") or doc.get("id") or sid_here)
                        out.extend(_extract_paragraphs_from_json_payload(doc, dsid))
        if not out and isinstance(payload.get("text"), str) and payload["text"].strip():
            for i, chunk in enumerate(re.split(r"\n\s*\n+", payload["text"].strip()), 1):
                add_para(chunk, i, sid_default=sid_here)
    return out


def parse_markdown_or_text(path: Path, source_id: str) -> List[Dict[str, Any]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    section = "Document"
    buf: List[str] = []
    start_line = 1
    out: List[Dict[str, Any]] = []
    p_idx = 0

    def flush(end_line: int) -> None:
        nonlocal p_idx, buf
        joined = normalize_whitespace(" ".join(buf))
        buf = []
        if joined:
            p_idx += 1
            out.append(
                {
                    "source_id": source_id,
                    "paragraph_id": f"md-L{start_line}-L{end_line}",
                    "section": section,
                    "text": joined,
                    "locator_type": "markdown_section_line",
                }
            )

    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        m = re.match(r"^#{1,6}\s+(.*)$", stripped)
        if m:
            flush(lineno - 1)
            section = normalize_whitespace(m.group(1))
            start_line = lineno + 1
        elif not stripped:
            flush(lineno - 1)
            start_line = lineno + 1
        else:
            if not buf:
                start_line = lineno
            buf.append(stripped)
    flush(len(lines))
    return out


def parse_pdf_optional(pdf_path: Path, source_id: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Extract per-page text from an actual PDF if a parser is installed; never fabricate pages."""
    # Try pypdf / PyPDF2 / fitz first, then pdftotext CLI
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(pdf_path))
            paras: List[Dict[str, Any]] = []
            for pno, page in enumerate(reader.pages, 1):
                txt = normalize_whitespace(page.extract_text() or "")
                if txt:
                    paras.append(
                        {
                            "source_id": source_id,
                            "paragraph_id": f"pdf-page-{pno}",
                            "section": f"Page {pno}",
                            "text": txt,
                            "locator_type": "pdf_page",
                            "pdf_page": pno,
                        }
                    )
            if paras:
                return paras, None
            return [], f"PDF {pdf_path.name} parsed via {mod_name} but yielded empty text (likely scanned image PDF)."
        except Exception:
            pass

    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        paras = []
        for pno in range(len(doc)):
            txt = normalize_whitespace(doc[pno].get_text("text") or "")
            if txt:
                paras.append(
                    {
                        "source_id": source_id,
                        "paragraph_id": f"pdf-page-{pno + 1}",
                        "section": f"Page {pno + 1}",
                        "text": txt,
                        "locator_type": "pdf_page",
                        "pdf_page": pno + 1,
                    }
                )
        doc.close()
        if paras:
            return paras, None
        return [], f"PDF {pdf_path.name} parsed via PyMuPDF but yielded empty text."
    except Exception:
        pass

    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                pages = proc.stdout.split("\f")
                paras = []
                for pno, page_txt in enumerate(pages, 1):
                    txt = normalize_whitespace(page_txt)
                    if txt:
                        paras.append(
                            {
                                "source_id": source_id,
                                "paragraph_id": f"pdf-page-{pno}",
                                "section": f"Page {pno}",
                                "text": txt,
                                "locator_type": "pdf_page",
                                "pdf_page": pno,
                            }
                        )
                if paras:
                    return paras, None
        except Exception as exc:
            return [], f"pdftotext failed on {pdf_path.name}: {exc}"

    return [], f"No PDF text extractor available or PDF {pdf_path.name} could not be parsed."


def _text_token_set(paragraphs: List[Dict[str, Any]]) -> set:
    tokens = set()
    for p in paragraphs:
        for tok in re.findall(r"[a-z0-9\u4e00-\u9fff]{3,}", p.get("text", "").lower()):
            tokens.add(tok)
    return tokens


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _normalize_authors(raw: Any) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [normalize_whitespace(x) for x in re.split(r";|,(?=\s*[A-Z])", raw) if normalize_whitespace(x)]
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, str):
                s = normalize_whitespace(item)
                if s:
                    out.append(s)
            elif isinstance(item, dict):
                name = item.get("name") or f"{item.get('given', '')} {item.get('family', '')}".strip()
                if name:
                    out.append(normalize_whitespace(str(name)))
        return dedupe_preserve_order(out)
    return []


def ingest_corpus(input_dir: Path, output_dir: Path, case_json_path: Optional[Path] = None) -> Dict[str, Any]:
    """Ingest all corpus artifacts under input_dir and emit normalized corpus_index.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    issues: List[Dict[str, Any]] = []
    uncertainty: List[Dict[str, Any]] = []
    manual_takeover: List[str] = []

    if not input_dir.exists() or not input_dir.is_dir():
        result = {
            "schema_version": "1.0.0",
            "generated_at": utc_now_iso(),
            "case_id": "unknown_case",
            "status": "failed",
            "status_reason": f"Input directory does not exist: {input_dir}",
            "output_contract": {},
            "sources": [],
            "paragraphs": [],
            "formula_cross_checks": [],
            "deduplicated_alternate_formats": [],
            "ingest_issues": [{"severity": "error", "message": f"Missing input_dir: {input_dir}"}],
            "uncertainty": [{"category": "missing_input", "description": f"Input directory {input_dir} not found.", "affected_sources": []}],
            "manual_takeover_points": ["Provide a valid --input-dir containing case/corpus materials."],
        }
        write_json(output_dir / "corpus_index.json", result)
        return result

    # 1. Read case.json if present
    case_path = case_json_path or (input_dir / "case.json")
    case_data: Dict[str, Any] = {}
    if case_path.exists():
        try:
            loaded = read_json(case_path)
            if isinstance(loaded, dict):
                case_data = loaded
            else:
                issues.append({"severity": "warning", "file": str(case_path.name), "message": "case.json root is not a JSON object."})
        except Exception as exc:
            issues.append({"severity": "error", "file": str(case_path.name), "message": f"Malformed case.json: {exc}"})
            manual_takeover.append(f"Repair malformed JSON in {case_path.name}.")

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name)
    output_contract = case_data.get("output_contract") if isinstance(case_data.get("output_contract"), dict) else {}

    # Root DOI/title/authors belong ONLY to the primary paper!
    root_primary_meta = {
        "doi": case_data.get("doi") or (case_data.get("metadata", {}) or {}).get("doi"),
        "title": case_data.get("title") or (case_data.get("metadata", {}) or {}).get("title"),
        "authors": _normalize_authors(case_data.get("authors") or (case_data.get("metadata", {}) or {}).get("authors")),
        "license": case_data.get("license") or (case_data.get("metadata", {}) or {}).get("license"),
    }

    # 2. Read corpus-manifest.json if present
    sources_map: Dict[str, Dict[str, Any]] = {}
    file_to_source_id: Dict[str, str] = {}

    manifest_path = input_dir / "corpus-manifest.json"
    if manifest_path.exists():
        try:
            manifest = read_json(manifest_path)
            entries: List[Any] = []
            if isinstance(manifest, list):
                entries = manifest
            elif isinstance(manifest, dict):
                for key in ("sources", "papers", "documents", "corpus", "entries", "items"):
                    if isinstance(manifest.get(key), list):
                        entries = manifest[key]
                        break
            for idx, entry in enumerate(entries, 1):
                if not isinstance(entry, dict):
                    continue
                sid = str(entry.get("source_id") or entry.get("paper_id") or entry.get("id") or f"paper_{idx}")
                role = str(entry.get("role") or ("primary" if idx == 1 else "secondary"))
                entry_files: List[str] = []
                for fk in ("file", "material_file", "path", "xml_file", "source_file"):
                    if entry.get(fk):
                        entry_files.append(str(entry[fk]))
                for flk in ("files", "alternate_files", "formats"):
                    val = entry.get(flk)
                    if isinstance(val, list):
                        for x in val:
                            if isinstance(x, str):
                                entry_files.append(x)
                            elif isinstance(x, dict) and x.get("path"):
                                entry_files.append(str(x["path"]))
                entry_files = dedupe_preserve_order(entry_files)
                sources_map[sid] = {
                    "source_id": sid,
                    "role": role,
                    "doi": entry.get("doi"),
                    "title": entry.get("title"),
                    "authors": _normalize_authors(entry.get("authors")),
                    "license": entry.get("license"),
                    "sha256": entry.get("sha256") or entry.get("source_hash") or entry.get("hash"),
                    "locator_system": "jats_paragraph_id",
                    "pdf_page_available": False,
                    "files": entry_files,
                    "alternate_format_files": [],
                    "paragraph_count": 0,
                    "metadata_origin": "corpus-manifest.json",
                }
                for ef in entry_files:
                    file_to_source_id[Path(ef).name] = sid
        except Exception as exc:
            issues.append({"severity": "error", "file": "corpus-manifest.json", "message": f"Malformed corpus-manifest.json: {exc}"})
            manual_takeover.append("Repair malformed corpus-manifest.json.")

    def ensure_source(sid: str, role: str = "paper") -> Dict[str, Any]:
        if sid not in sources_map:
            sources_map[sid] = {
                "source_id": sid,
                "role": role,
                "doi": None,
                "title": None,
                "authors": [],
                "license": None,
                "sha256": None,
                "locator_system": "section_paragraph",
                "pdf_page_available": False,
                "files": [],
                "alternate_format_files": [],
                "paragraph_count": 0,
                "metadata_origin": "file_inferred",
            }
        return sources_map[sid]

    # 3. Discover material files deterministically
    all_files = sorted(
        [p for p in input_dir.rglob("*") if p.is_file() and not p.name.startswith(".")],
        key=lambda p: (
            0 if p.name == "primary-material.json" else
            1 if p.name == "secondary-material.json" else
            2 if p.name == "material.json" else
            3 if _is_xml_like_file(p) else
            4 if p.suffix.lower() == ".json" else
            5 if p.suffix.lower() == ".pdf" else
            6,
            p.name.lower(),
        ),
    )

    skip_names = {"case.json", "corpus-manifest.json", "task.md", "README.md", "config.json"}
    paragraphs_by_source: Dict[str, List[Dict[str, Any]]] = {}
    seen_para_keys: set = set()
    formula_cross_checks: List[Dict[str, Any]] = []
    dedup_alt_formats: List[Dict[str, Any]] = []
    xml_by_source: Dict[str, Dict[str, Any]] = {}

    def register_paragraphs(sid: str, paras: List[Dict[str, Any]], file_rel: str, is_pdf: bool = False) -> int:
        added = 0
        src = ensure_source(sid)
        if file_rel not in src["files"]:
            src["files"].append(file_rel)
        if not src["sha256"]:
            fp = input_dir / file_rel
            if fp.exists():
                src["sha256"] = sha256_file(fp)
        if is_pdf:
            src["pdf_page_available"] = True
            src["locator_system"] = "pdf_page"
        for p in paras:
            psid = p.get("source_id") or sid
            psrc = ensure_source(psid)
            key = (psid, p["paragraph_id"])
            if key in seen_para_keys:
                continue
            seen_para_keys.add(key)
            p["source_id"] = psid
            p["source_file"] = file_rel
            if p.get("locator_type") == "jats_paragraph_id" and not psrc["pdf_page_available"]:
                psrc["locator_system"] = "jats_paragraph_id"
            paragraphs_by_source.setdefault(psid, []).append(p)
            added += 1
        return added

    for path in all_files:
        rel = path.relative_to(input_dir).as_posix()
        name = path.name
        if name in skip_names:
            continue

        suffix = path.suffix.lower()
        mapped_sid = file_to_source_id.get(name)

        # Infer default source_id from standard Harbor filenames
        if not mapped_sid:
            if name == "primary-material.json":
                mapped_sid = next((k for k, v in sources_map.items() if v.get("role") == "primary"), "primary")
            elif name == "secondary-material.json":
                mapped_sid = next((k for k, v in sources_map.items() if v.get("role") == "secondary"), "secondary")
            elif name in {"secondary-publisher.xml", "secondary-publisher.jats.txt"}:
                mapped_sid = next((k for k, v in sources_map.items() if v.get("role") == "secondary"), "secondary")
            elif name == "material.json":
                mapped_sid = "combined_material"
            else:
                mapped_sid = re.sub(r"[^a-zA-Z0-9_\-]+", "_", path.stem)

        if suffix == ".json":
            try:
                payload = read_json(path)
            except Exception as exc:
                issues.append({"severity": "error", "file": rel, "message": f"Invalid JSON: {exc}"})
                manual_takeover.append(f"Inspect or repair invalid JSON file {rel}.")
                continue

            # Populate source metadata ONLY from this file's own metadata (never cross-pollute!)
            if isinstance(payload, dict) and name != "material.json":
                src = ensure_source(
                    str(payload.get("source_id") or mapped_sid),
                    role="primary" if "primary" in name.lower() else ("secondary" if "secondary" in name.lower() else "paper"),
                )
                mapped_sid = src["source_id"]
                if not src["doi"] and payload.get("doi"):
                    src["doi"] = str(payload["doi"])
                if not src["title"] and payload.get("title"):
                    src["title"] = str(payload["title"])
                if not src["authors"] and payload.get("authors"):
                    src["authors"] = _normalize_authors(payload["authors"])
                if not src["license"] and payload.get("license"):
                    src["license"] = str(payload["license"])

            paras = _extract_paragraphs_from_json_payload(payload, mapped_sid)
            if name == "material.json":
                # Aggregated index: only ingest paragraphs for source_ids not already loaded, or missing paragraph_ids
                for p in paras:
                    psid = p["source_id"]
                    if psid == "combined_material" and sources_map:
                        # Avoid fabricating a fake 3rd paper from an untagged combined index
                        continue
                    register_paragraphs(psid, [p], rel)
            else:
                register_paragraphs(mapped_sid, paras, rel)

        elif _is_xml_like_file(path):
            try:
                xml_parsed = parse_jats_xml(path)
            except Exception as exc:
                issues.append({"severity": "error", "file": rel, "message": f"Invalid XML: {exc}"})
                manual_takeover.append(f"Inspect malformed XML file {rel}.")
                continue
            src = ensure_source(mapped_sid, role="secondary" if "secondary" in name.lower() else "paper")
            if rel not in src["files"]:
                src["files"].append(rel)
            if not src["doi"] and xml_parsed["doi"]:
                src["doi"] = xml_parsed["doi"]
            if not src["title"] and xml_parsed["title"]:
                src["title"] = xml_parsed["title"]
            if not src["authors"] and xml_parsed["authors"]:
                src["authors"] = xml_parsed["authors"]
            if not src["license"] and xml_parsed["license"]:
                src["license"] = xml_parsed["license"]
            xml_by_source[mapped_sid] = xml_parsed

            # If this source has no JSON paragraphs yet, use XML paragraphs directly
            if not paragraphs_by_source.get(mapped_sid):
                xml_paras = [
                    {
                        "source_id": mapped_sid,
                        "paragraph_id": p["paragraph_id"],
                        "section": p["section"],
                        "text": p["text"],
                        "locator_type": p["locator_type"],
                    }
                    for p in xml_parsed["paragraphs"]
                ]
                register_paragraphs(mapped_sid, xml_paras, rel)

            # Build inline-formula verification table comparing XML markup vs JSON linearized text
            json_para_map = {p["paragraph_id"]: p["text"] for p in paragraphs_by_source.get(mapped_sid, [])}
            for fc in xml_parsed["formula_checks"]:
                pid = fc["paragraph_id"]
                formula_cross_checks.append(
                    {
                        "source_id": mapped_sid,
                        "xml_file": rel,
                        "paragraph_id": pid,
                        "section": fc["section"],
                        "json_linearized_text": json_para_map.get(pid, fc["linearized_text"]),
                        "xml_annotated_text": fc["xml_annotated_text"],
                        "markup_items": fc["markup_items"],
                    }
                )

        elif suffix in {".md", ".txt"}:
            md_paras = parse_markdown_or_text(path, mapped_sid)
            if not md_paras:
                issues.append({"severity": "warning", "file": rel, "message": "Empty text/markdown file."})
                continue

            # Check if this MD/TXT is simply an alternate format of an ALREADY ingested paper!
            md_tokens = _text_token_set(md_paras)
            matched_existing_sid: Optional[str] = None
            match_reason = ""
            if mapped_sid in paragraphs_by_source:
                matched_existing_sid = mapped_sid
                match_reason = "manifest_or_stem_same_source_id"
            else:
                for existing_sid, existing_paras in paragraphs_by_source.items():
                    sim = _jaccard(md_tokens, _text_token_set(existing_paras))
                    if sim >= 0.72:
                        matched_existing_sid = existing_sid
                        match_reason = f"high_lexical_overlap_jaccard_{sim:.3f}"
                        break

            if matched_existing_sid:
                src = ensure_source(matched_existing_sid)
                if rel not in src["alternate_format_files"]:
                    src["alternate_format_files"].append(rel)
                dedup_alt_formats.append(
                    {
                        "file": rel,
                        "deduplicated_into_source_id": matched_existing_sid,
                        "reason": match_reason,
                        "note": "Same paper in an alternate file format; MUST NOT be counted as independent cross-paper evidence.",
                    }
                )
            else:
                register_paragraphs(mapped_sid, md_paras, rel)

        elif suffix == ".pdf":
            pdf_paras, pdf_err = parse_pdf_optional(path, mapped_sid)
            if pdf_err:
                issues.append({"severity": "warning", "file": rel, "message": pdf_err})
                uncertainty.append(
                    {
                        "category": "pdf_parse_limitation",
                        "description": pdf_err,
                        "affected_sources": [mapped_sid],
                    }
                )
                manual_takeover.append(f"Provide OCR or extracted text for unparseable PDF {rel}.")
            else:
                register_paragraphs(mapped_sid, pdf_paras, rel, is_pdf=True)

    # 4. Apply root metadata ONLY to the primary paper (NEVER to secondary papers!)
    primary_sid = next((k for k, v in sources_map.items() if v.get("role") == "primary"), None)
    if not primary_sid and len(sources_map) == 1:
        primary_sid = next(iter(sources_map.keys()))
    if primary_sid and primary_sid in sources_map:
        psrc = sources_map[primary_sid]
        if not psrc.get("doi") and root_primary_meta["doi"]:
            psrc["doi"] = root_primary_meta["doi"]
        if not psrc.get("title") and root_primary_meta["title"]:
            psrc["title"] = root_primary_meta["title"]
        if not psrc.get("authors") and root_primary_meta["authors"]:
            psrc["authors"] = root_primary_meta["authors"]
        if not psrc.get("license") and root_primary_meta["license"]:
            psrc["license"] = root_primary_meta["license"]

    # 5. Finalize counts, metadata leakage check, and boundary disclosures
    all_paragraphs: List[Dict[str, Any]] = []
    final_sources: List[Dict[str, Any]] = []
    for sid, src in sources_map.items():
        paras = paragraphs_by_source.get(sid, [])
        src["paragraph_count"] = len(paras)
        src["files"] = dedupe_preserve_order(src["files"])
        src["alternate_format_files"] = dedupe_preserve_order(src["alternate_format_files"])
        if paras:
            final_sources.append(src)
            all_paragraphs.extend(paras)
        else:
            issues.append({"severity": "warning", "file": sid, "message": f"Source '{sid}' has 0 extracted paragraphs."})

    # Explicit provenance boundary disclosures
    non_pdf_sids = [s["source_id"] for s in final_sources if not s["pdf_page_available"]]
    if non_pdf_sids:
        uncertainty.append(
            {
                "category": "locator_boundary_no_pdf_pages",
                "description": (
                    "Source locations use JATS/section paragraph IDs rather than original PDF page numbers. "
                    "No original PDF page numbers exist for these sources; synthetic page numbers must not be fabricated."
                ),
                "affected_sources": non_pdf_sids,
            }
        )

    uncertainty.append(
        {
            "category": "unavailable_modalities_and_supplements",
            "description": (
                "Figure image pixels, supplementary files, and raw underlying clinical/experimental datasets "
                "are not present in the text corpus; no values may be inferred from unavailable figures or supplements."
            ),
            "affected_sources": [s["source_id"] for s in final_sources],
        }
    )

    if formula_cross_checks:
        uncertainty.append(
            {
                "category": "linearized_inline_formulas",
                "description": (
                    f"Detected {len(formula_cross_checks)} paragraph(s) with sub/sup/formula XML markup whose JSON "
                    "text is linearized. Cross-check formulas against xml_annotated_text before finalizing entities/values."
                ),
                "affected_sources": dedupe_preserve_order(fc["source_id"] for fc in formula_cross_checks),
            }
        )

    # Determine honest ingest status
    if not final_sources or not all_paragraphs:
        status = "failed"
        status_reason = "No readable scientific paper paragraphs could be extracted from the input directory."
        manual_takeover.append("Verify input files exist, are non-empty, and use supported JSON/XML/MD/TXT/PDF formats.")
    elif any(i["severity"] == "error" for i in issues):
        status = "partial"
        status_reason = f"Ingested {len(final_sources)} source(s) and {len(all_paragraphs)} paragraph(s) with {sum(1 for i in issues if i['severity']=='error')} file error(s)."
    else:
        status = "success"
        status_reason = f"Successfully ingested {len(final_sources)} distinct source(s) and {len(all_paragraphs)} paragraph(s)."

    corpus_index = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "input_dir": str(input_dir),
        "output_contract": output_contract,
        "root_primary_metadata_isolated": root_primary_meta,
        "distinct_source_count": len(final_sources),
        "total_paragraph_count": len(all_paragraphs),
        "sources": final_sources,
        "paragraphs": all_paragraphs,
        "formula_cross_checks": formula_cross_checks,
        "deduplicated_alternate_formats": dedup_alt_formats,
        "ingest_issues": issues,
        "uncertainty": uncertainty,
        "manual_takeover_points": dedupe_preserve_order(manual_takeover),
    }

    write_json(output_dir / "corpus_index.json", corpus_index)
    return corpus_index


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest multi-paper scientific corpus with strict provenance.")
    parser.add_argument("--input-dir", required=True, help="Directory containing case.json and corpus materials.")
    parser.add_argument("--output-dir", required=True, help="Work directory where corpus_index.json will be written.")
    parser.add_argument("--case-json", default=None, help="Optional explicit path to case.json.")
    args = parser.parse_args()

    res = ingest_corpus(
        input_dir=Path(args.input_dir),
        output_dir=Path(args.output_dir),
        case_json_path=Path(args.case_json) if args.case_json else None,
    )
    print(
        json.dumps(
            {
                "case_id": res["case_id"],
                "status": res["status"],
                "distinct_source_count": res["distinct_source_count"],
                "total_paragraph_count": res["total_paragraph_count"],
                "formula_cross_checks": len(res["formula_cross_checks"]),
                "deduplicated_alternate_formats": len(res["deduplicated_alternate_formats"]),
                "ingest_issues": len(res["ingest_issues"]),
            },
            ensure_ascii=False,
        )
    )
    return 0 if res["status"] in {"success", "partial"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
