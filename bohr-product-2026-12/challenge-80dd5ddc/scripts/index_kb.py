#!/usr/bin/env python3
"""Local scientific KB inventory, version/dedup resolver, and BM25/TF-IDF indexer."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    extract_case_contract,
    extract_identifiers,
    load_json,
    load_kb_schema,
    normalize_ws,
    parse_version_hints,
    safe_relpath,
    sha256_bytes,
    tokenize_text,
    utcnow_iso,
    write_json,
)

CONTROL_FILES = {
    "case.json",
    "task.md",
    "metadata_registry.json",
    "corpus-manifest.json",
    "manifest.json",
}
ADMIN_NOTE_NAMES = {"version_notes.md", "version_notes.txt", "changelog.md"}


def _parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str, int]:
    """Parse optional YAML-like key: value frontmatter, returning (meta, body, start_line)."""
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].strip() == "---":
        end_idx = None
        for i in range(1, min(len(lines), 60)):
            if lines[i].strip() == "---":
                end_idx = i
                break
        if end_idx is not None:
            meta: Dict[str, Any] = {}
            for raw in lines[1:end_idx]:
                if ":" in raw and not raw.lstrip().startswith("#"):
                    k, v = raw.split(":", 1)
                    key = k.strip().lower().replace(" ", "_")
                    val = v.strip().strip('"').strip("'")
                    if val.startswith("[") and val.endswith("]"):
                        items = [x.strip().strip('"').strip("'") for x in val[1:-1].split(",") if x.strip()]
                        meta[key] = items
                    else:
                        meta[key] = val
            body = "\n".join(lines[end_idx + 1 :])
            return meta, body, end_idx + 2
    return {}, text, 1


def _chunk_markdown_or_text(
    doc_id: str, rel_path: str, text: str, doc_meta: Dict[str, Any]
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Chunk Markdown/TXT/LaTeX into paragraph chunks with exact line_range locators."""
    fm_meta, _, body_start_line = _parse_frontmatter(text)
    merged_meta = {**fm_meta, **doc_meta}
    lines = text.splitlines()

    heading_stack: List[str] = []
    chunks: List[Dict[str, Any]] = []
    buf: List[str] = []
    buf_start = body_start_line

    def flush(end_line: int) -> None:
        if not buf:
            return
        raw_chunk = "\n".join(buf).strip()
        if not raw_chunk:
            buf.clear()
            return
        para_idx = len(chunks) + 1
        locator = f"L{buf_start}-L{end_line}"
        chunks.append(
            {
                "chunk_id": f"{doc_id}::P{para_idx:03d}",
                "doc_id": doc_id,
                "rel_path": rel_path,
                "locator_type": "line_range",
                "locator": locator,
                "paragraph_id": f"P{para_idx:03d}",
                "section_path": " > ".join(heading_stack) if heading_stack else "root",
                "text": raw_chunk,
            }
        )
        buf.clear()

    in_frontmatter = body_start_line > 1
    for lineno, line in enumerate(lines, start=1):
        if in_frontmatter and lineno < body_start_line:
            continue
        stripped = line.strip()
        heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading_match:
            flush(lineno - 1)
            level = len(heading_match.group(1))
            title_txt = heading_match.group(2).strip()
            heading_stack = heading_stack[: max(0, level - 1)]
            heading_stack.append(title_txt)
            if not merged_meta.get("title") and level == 1:
                merged_meta["title"] = title_txt
            buf_start = lineno + 1
            continue
        if not stripped:
            flush(lineno - 1)
            buf_start = lineno + 1
            continue
        if not buf:
            buf_start = lineno
        buf.append(line)

    flush(len(lines))
    return merged_meta, chunks


def _flatten_json_chunks(
    doc_id: str, rel_path: str, data: Any
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Extract metadata and readable chunks with json_path locators from JSON."""
    meta: Dict[str, Any] = {}
    chunks: List[Dict[str, Any]] = []

    if isinstance(data, dict):
        for mk in (
            "title",
            "version",
            "version_status",
            "status",
            "superseded_by",
            "supersedes",
            "doc_family",
            "author",
            "authors",
            "doi",
            "date",
            "tags",
        ):
            if mk in data and data[mk] is not None:
                meta[mk] = data[mk]

        # Support JATS-style paragraph lists if present
        paragraphs = data.get("paragraphs") or data.get("sections")
        if isinstance(paragraphs, list) and paragraphs:
            for idx, item in enumerate(paragraphs, start=1):
                if isinstance(item, dict):
                    pid = str(item.get("paragraph_id") or item.get("id") or f"P{idx:03d}")
                    sec = str(item.get("section") or item.get("heading") or "root")
                    txt = str(item.get("text") or item.get("content") or "").strip()
                    if txt:
                        chunks.append(
                            {
                                "chunk_id": f"{doc_id}::{pid}",
                                "doc_id": doc_id,
                                "rel_path": rel_path,
                                "locator_type": "paragraph_id",
                                "locator": pid,
                                "paragraph_id": pid,
                                "section_path": sec,
                                "text": txt,
                            }
                        )
                elif isinstance(item, str) and item.strip():
                    pid = f"P{idx:03d}"
                    chunks.append(
                        {
                            "chunk_id": f"{doc_id}::{pid}",
                            "doc_id": doc_id,
                            "rel_path": rel_path,
                            "locator_type": "paragraph_id",
                            "locator": pid,
                            "paragraph_id": pid,
                            "section_path": "paragraphs",
                            "text": item.strip(),
                        }
                    )
            if chunks:
                return meta, chunks

    def walk(node: Any, jpath: str, sec_name: str) -> None:
        if isinstance(node, dict):
            # If leaf-ish small dict with only scalar values, emit as one coherent chunk
            if node and all(not isinstance(v, (dict, list)) for v in node.values()):
                pairs = [f"{k}: {v}" for k, v in node.items() if v is not None and str(v) != ""]
                if pairs:
                    pid = f"P{len(chunks) + 1:03d}"
                    chunks.append(
                        {
                            "chunk_id": f"{doc_id}::{pid}",
                            "doc_id": doc_id,
                            "rel_path": rel_path,
                            "locator_type": "json_path",
                            "locator": jpath,
                            "paragraph_id": pid,
                            "section_path": sec_name,
                            "text": "; ".join(pairs),
                        }
                    )
                return
            scalar_parts: List[str] = []
            for k, v in node.items():
                child_path = f"{jpath}.{k}"
                if isinstance(v, (dict, list)):
                    walk(v, child_path, k)
                elif v is not None and str(v).strip() != "":
                    scalar_parts.append(f"{k}: {v}")
            if scalar_parts:
                pid = f"P{len(chunks) + 1:03d}"
                chunks.append(
                    {
                        "chunk_id": f"{doc_id}::{pid}",
                        "doc_id": doc_id,
                        "rel_path": rel_path,
                        "locator_type": "json_path",
                        "locator": jpath,
                        "paragraph_id": pid,
                        "section_path": sec_name,
                        "text": "; ".join(scalar_parts),
                    }
                )
        elif isinstance(node, list):
            if node and all(not isinstance(x, (dict, list)) for x in node):
                pid = f"P{len(chunks) + 1:03d}"
                chunks.append(
                    {
                        "chunk_id": f"{doc_id}::{pid}",
                        "doc_id": doc_id,
                        "rel_path": rel_path,
                        "locator_type": "json_path",
                        "locator": jpath,
                        "paragraph_id": pid,
                        "section_path": sec_name,
                        "text": ", ".join(str(x) for x in node),
                    }
                )
            else:
                for idx, item in enumerate(node):
                    walk(item, f"{jpath}[{idx}]", sec_name)

    walk(data, "$", "root")
    return meta, chunks


def _extract_xml_chunks(
    doc_id: str, rel_path: str, text: str
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Parse XML document into section/paragraph chunks with xml_xpath locators."""
    root = ET.fromstring(text)
    meta: Dict[str, Any] = {}
    for attr_key in ("version", "status", "version_status", "doc_family", "id"):
        if root.attrib.get(attr_key):
            meta[attr_key] = root.attrib[attr_key]

    title_el = root.find(".//title")
    if title_el is not None and "".join(title_el.itertext()).strip():
        meta["title"] = normalize_ws("".join(title_el.itertext()))

    meta_el = root.find("./metadata")
    if meta_el is not None:
        for child in meta_el:
            val = normalize_ws("".join(child.itertext()))
            if val:
                meta[child.tag.lower()] = val

    chunks: List[Dict[str, Any]] = []
    # Prefer structured <section> / <p> / <finding> / <record> nodes
    candidate_tags = ("p", "finding", "record", "note", "claim", "item")
    seen_elements: set[int] = set()

    def iter_with_path(elem: ET.Element, cur_path: str, sec_label: str) -> None:
        local_sec = sec_label
        if elem.tag.lower() in {"sec", "section"}:
            t = elem.find("./title")
            if t is not None:
                local_sec = normalize_ws("".join(t.itertext())) or local_sec
            elif elem.attrib.get("title"):
                local_sec = elem.attrib["title"]

        tag_low = elem.tag.lower()
        if tag_low in candidate_tags and id(elem) not in seen_elements:
            txt = normalize_ws("".join(elem.itertext()))
            if txt:
                seen_elements.add(id(elem))
                pid = elem.attrib.get("id") or f"P{len(chunks) + 1:03d}"
                xpath = f"{cur_path}[@id='{elem.attrib['id']}']" if elem.attrib.get("id") else cur_path
                chunks.append(
                    {
                        "chunk_id": f"{doc_id}::{pid}",
                        "doc_id": doc_id,
                        "rel_path": rel_path,
                        "locator_type": "xml_xpath",
                        "locator": xpath,
                        "paragraph_id": pid,
                        "section_path": local_sec,
                        "text": txt,
                    }
                )
            return

        counts: Counter[str] = Counter()
        for child in elem:
            counts[child.tag] += 1
            c_path = f"{cur_path}/{child.tag}[{counts[child.tag]}]"
            iter_with_path(child, c_path, local_sec)

    iter_with_path(root, f"/{root.tag}", "root")

    if not chunks:
        txt = normalize_ws("".join(root.itertext()))
        if txt:
            chunks.append(
                {
                    "chunk_id": f"{doc_id}::P001",
                    "doc_id": doc_id,
                    "rel_path": rel_path,
                    "locator_type": "xml_xpath",
                    "locator": f"/{root.tag}",
                    "paragraph_id": "P001",
                    "section_path": "root",
                    "text": txt,
                }
            )
    return meta, chunks


def _extract_csv_chunks(
    doc_id: str, rel_path: str, text: str, delimiter: str
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Parse CSV/TSV rows into chunks with csv_row locators."""
    lines = text.splitlines()
    reader = list(csv.reader(lines, delimiter=delimiter))
    if not reader:
        return {}, []
    headers = [h.strip() for h in reader[0]]
    chunks: List[Dict[str, Any]] = []
    for row_idx, row in enumerate(reader[1:], start=1):
        if not any(cell.strip() for cell in row):
            continue
        pairs = []
        for col_idx, val in enumerate(row):
            col = headers[col_idx] if col_idx < len(headers) and headers[col_idx] else f"col_{col_idx + 1}"
            pairs.append(f"{col}={val.strip()}")
        chunks.append(
            {
                "chunk_id": f"{doc_id}::row_{row_idx}",
                "doc_id": doc_id,
                "rel_path": rel_path,
                "locator_type": "csv_row",
                "locator": f"row_{row_idx}",
                "paragraph_id": f"row_{row_idx}",
                "section_path": f"columns: {', '.join(headers)}",
                "text": "; ".join(pairs),
            }
        )
    return {"columns": headers, "row_count": len(chunks)}, chunks


def _try_extract_pdf(path: Path, doc_id: str, rel_path: str) -> Tuple[str, List[Dict[str, Any]], str]:
    """Attempt real PDF page text extraction using optional local tools; never fabricate."""
    pages: List[str] = []
    method_used = ""

    # 1. Try pypdf / PyPDF2
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(str(path))
            pages = [page.extract_text() or "" for page in reader.pages]
            method_used = mod_name
            break
        except Exception:
            continue

    # 2. Try PyMuPDF (fitz)
    if not pages:
        try:
            import fitz  # type: ignore

            with fitz.open(str(path)) as doc:
                pages = [page.get_text("text") or "" for page in doc]
            method_used = "pymupdf"
        except Exception:
            pass

    # 3. Try pdftotext CLI if installed
    if not pages and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                pages = proc.stdout.split("\f")
                method_used = "pdftotext"
        except Exception:
            pass

    if not pages:
        return "unreadable_or_corrupted", [], "No PDF parser succeeded or file is invalid PDF; run pdf-text-tool/ocr-tool."

    non_empty_pages = [p.strip() for p in pages if p.strip()]
    if not non_empty_pages:
        return "scanned_no_text", [], "PDF has 0 extractable text characters (likely scanned image PDF); run ocr-tool."

    chunks: List[Dict[str, Any]] = []
    for pno, ptext in enumerate(pages, start=1):
        cleaned = ptext.strip()
        if not cleaned:
            continue
        chunks.append(
            {
                "chunk_id": f"{doc_id}::page_{pno}",
                "doc_id": doc_id,
                "rel_path": rel_path,
                "locator_type": "pdf_page",
                "locator": f"page_{pno}",
                "paragraph_id": f"page_{pno}",
                "section_path": f"page {pno}",
                "text": cleaned,
                "extraction_method": method_used,
            }
        )
    return "readable", chunks, ""


def _parse_version_notes(note_texts: List[Tuple[str, str]]) -> Dict[str, Any]:
    """Parse administrative VERSION_NOTES.md directives (supersedes, alias, restricted)."""
    supersedes_pairs: List[Dict[str, str]] = []
    restricted_hints: List[Dict[str, str]] = []
    alias_pairs: List[Dict[str, str]] = []

    sup_re = re.compile(
        r"([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)\s+(?:supersedes|replaces|取代|替代)\s+([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)",
        re.IGNORECASE,
    )
    alias_re = re.compile(
        r"([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)\s+(?:alias_of|duplicate_of|别名|副本)\s+([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)",
        re.IGNORECASE,
    )
    rest_re = re.compile(
        r"([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)\s*[:\-]\s*(?:restricted|permission_denied|权限受限|不可访问)(.*)",
        re.IGNORECASE,
    )

    for src_rel, txt in note_texts:
        for line in txt.splitlines():
            m = sup_re.search(line)
            if m:
                supersedes_pairs.append(
                    {"newer": m.group(1), "older": m.group(2), "source": src_rel, "note": line.strip()}
                )
            m2 = alias_re.search(line)
            if m2:
                alias_pairs.append(
                    {"alias": m2.group(1), "canonical": m2.group(2), "source": src_rel, "note": line.strip()}
                )
            m3 = rest_re.search(line)
            if m3:
                restricted_hints.append(
                    {"file": m3.group(1), "detail": m3.group(2).strip(), "source": src_rel}
                )
    return {
        "supersedes_pairs": supersedes_pairs,
        "alias_pairs": alias_pairs,
        "restricted_hints": restricted_hints,
    }


def _match_doc_by_ref(ref: str, docs: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Find a document record matching rel_path or filename."""
    ref_norm = ref.replace("\\", "/").strip()
    for d in docs:
        if d["rel_path"] == ref_norm or Path(d["rel_path"]).name == Path(ref_norm).name:
            return d
    return None


def index_knowledge_base(input_dir: Path, output_dir: Path) -> Dict[str, Any]:
    """Inventory, parse, deduplicate, resolve versions, and index input_dir."""
    schema = load_kb_schema()
    supported_text_exts = set(schema["supported_text_extensions"])
    pdf_exts = set(schema["optional_pdf_extensions"])

    if not input_dir.exists() or not input_dir.is_dir():
        empty_index = {
            "schema_version": schema["schema_version"],
            "indexed_at_utc": utcnow_iso(),
            "input_dir": str(input_dir),
            "case_id": "unknown_case",
            "output_contract": {},
            "questions": [],
            "status": "failed",
            "documents": [],
            "chunks": [],
            "library_inventory": {
                "file_types": {},
                "metadata_fields": {},
                "directory_hierarchy": {},
                "duplicate_files": [],
                "version_relations": {"families": [], "edges": []},
                "permissions_and_provenance": [],
            },
            "version_graph": {"families": [], "edges": [], "active_doc_ids": [], "superseded_doc_ids": []},
            "duplicate_clusters": [],
            "operation_evidence": {
                "indexed_at_utc": utcnow_iso(),
                "root_dir": str(input_dir),
                "file_hashes": {},
                "pipeline_steps": ["index_kb: input directory missing"],
            },
            "failure_and_recovery": {
                "skipped_files": [],
                "permission_restricted": [],
                "unreadable_or_corrupted": [],
                "conflicts": [],
                "recovery_actions": [
                    {"target": str(input_dir), "action": "Provide a valid existing input directory."}
                ],
            },
            "bm25_index": {"num_chunks": 0, "avg_chunk_len": 0.0, "doc_freq": {}, "chunk_stats": {}},
        }
        write_json(output_dir / "kb_index.json", empty_index)
        return empty_index

    case_path = input_dir / "case.json"
    case_data = None
    failure_records: Dict[str, List[Dict[str, Any]]] = {
        "skipped_files": [],
        "permission_restricted": [],
        "unreadable_or_corrupted": [],
        "conflicts": [],
        "recovery_actions": [],
    }
    if case_path.exists():
        try:
            case_data = load_json(case_path)
        except Exception as exc:
            failure_records["unreadable_or_corrupted"].append(
                {"rel_path": "case.json", "reason": f"malformed_json: {exc}"}
            )
            failure_records["recovery_actions"].append(
                {"target": "case.json", "action": "Fix JSON syntax in case.json."}
            )
    contract_info = extract_case_contract(case_data)

    # Optional metadata_registry.json / manifest.json declarations
    registry_entries: Dict[str, Dict[str, Any]] = {}
    for reg_name in ("metadata_registry.json", "corpus-manifest.json", "manifest.json"):
        reg_path = input_dir / reg_name
        if reg_path.exists():
            try:
                reg = load_json(reg_path)
                items = reg.get("files") or reg.get("documents") or (reg if isinstance(reg, list) else [])
                if isinstance(items, dict):
                    for k, v in items.items():
                        if isinstance(v, dict):
                            registry_entries[k.replace("\\", "/")] = v
                elif isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            rp = str(item.get("rel_path") or item.get("path") or item.get("file") or "")
                            if rp:
                                registry_entries[rp.replace("\\", "/")] = item
            except Exception as exc:
                failure_records["unreadable_or_corrupted"].append(
                    {"rel_path": reg_name, "reason": f"malformed_manifest: {exc}"}
                )

    # Walk input_dir deterministically
    all_paths = sorted(p for p in input_dir.rglob("*") if p.is_file())
    documents: List[Dict[str, Any]] = []
    chunks: List[Dict[str, Any]] = []
    note_texts: List[Tuple[str, str]] = []
    file_hashes: Dict[str, str] = {}
    dir_summary: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"file_count": 0, "files": [], "restricted_or_failed": 0})
    ext_counts: Counter[str] = Counter()

    doc_counter = 0
    for fpath in all_paths:
        rel_path = safe_relpath(fpath, input_dir)
        fname_low = fpath.name.lower()
        if rel_path.lower() in CONTROL_FILES or fname_low in CONTROL_FILES:
            continue

        parent_dir = Path(rel_path).parent.as_posix()
        ext = fpath.suffix.lower() or "(no_ext)"
        ext_counts[ext] += 1
        dir_summary[parent_dir]["file_count"] += 1
        dir_summary[parent_dir]["files"].append(rel_path)

        doc_counter += 1
        doc_id = f"DOC-{doc_counter:03d}"
        reg_meta = registry_entries.get(rel_path) or registry_entries.get(fpath.name) or {}

        # Check explicit permission restriction in OS or registry or suffix
        size_bytes = 0
        try:
            size_bytes = fpath.stat().st_size
        except OSError:
            pass

        is_restricted_meta = (
            str(reg_meta.get("access", "")).lower() in {"restricted", "denied", "private"}
            or reg_meta.get("readable") is False
            or ext == ".restricted"
        )
        can_open = os.access(fpath, os.R_OK)
        raw_bytes: Optional[bytes] = None
        if can_open and not is_restricted_meta:
            try:
                raw_bytes = fpath.read_bytes()
            except PermissionError:
                can_open = False
            except OSError as exc:
                failure_records["unreadable_or_corrupted"].append(
                    {"rel_path": rel_path, "doc_id": doc_id, "reason": f"os_read_error: {exc}"}
                )
                failure_records["recovery_actions"].append(
                    {"target": rel_path, "action": "Verify filesystem readability or restore file from backup."}
                )
                dir_summary[parent_dir]["restricted_or_failed"] += 1
                documents.append(
                    {
                        "doc_id": doc_id,
                        "rel_path": rel_path,
                        "file_type": ext,
                        "size_bytes": size_bytes,
                        "sha256": "",
                        "access_status": "unreadable_or_corrupted",
                        "readable": False,
                        "pdf_page_available": False,
                        "metadata": reg_meta,
                        "version_family": parse_version_hints(rel_path, reg_meta)["family_key"],
                        "version": parse_version_hints(rel_path, reg_meta)["version_label"],
                        "version_status": parse_version_hints(rel_path, reg_meta)["status_hint"],
                        "superseded_by": None,
                        "canonical_doc_id": doc_id,
                        "is_duplicate_copy": False,
                        "chunk_count": 0,
                    }
                )
                continue

        if is_restricted_meta or not can_open:
            reason = str(reg_meta.get("restriction_reason") or "Permission denied or restricted access policy.")
            failure_records["permission_restricted"].append(
                {"rel_path": rel_path, "doc_id": doc_id, "reason": reason}
            )
            failure_records["recovery_actions"].append(
                {
                    "target": rel_path,
                    "action": "Request data-owner authorization / elevated read permission before citing.",
                }
            )
            dir_summary[parent_dir]["restricted_or_failed"] += 1
            vh = parse_version_hints(rel_path, reg_meta)
            documents.append(
                {
                    "doc_id": doc_id,
                    "rel_path": rel_path,
                    "file_type": ext,
                    "size_bytes": size_bytes,
                    "sha256": "",
                    "access_status": "permission_restricted",
                    "readable": False,
                    "pdf_page_available": False,
                    "metadata": reg_meta,
                    "version_family": vh["family_key"],
                    "version": vh["version_label"],
                    "version_status": vh["status_hint"],
                    "superseded_by": None,
                    "canonical_doc_id": doc_id,
                    "is_duplicate_copy": False,
                    "chunk_count": 0,
                }
            )
            continue

        assert raw_bytes is not None
        digest = sha256_bytes(raw_bytes)
        file_hashes[rel_path] = digest

        if len(raw_bytes) == 0:
            vh = parse_version_hints(rel_path, reg_meta)
            failure_records["skipped_files"].append(
                {"rel_path": rel_path, "doc_id": doc_id, "reason": "empty_file (0 bytes)"}
            )
            failure_records["recovery_actions"].append(
                {"target": rel_path, "action": "Check whether file export was truncated or empty."}
            )
            dir_summary[parent_dir]["restricted_or_failed"] += 1
            documents.append(
                {
                    "doc_id": doc_id,
                    "rel_path": rel_path,
                    "file_type": ext,
                    "size_bytes": 0,
                    "sha256": digest,
                    "access_status": "empty_file",
                    "readable": False,
                    "pdf_page_available": False,
                    "metadata": reg_meta,
                    "version_family": vh["family_key"],
                    "version": vh["version_label"],
                    "version_status": vh["status_hint"],
                    "superseded_by": None,
                    "canonical_doc_id": doc_id,
                    "is_duplicate_copy": False,
                    "chunk_count": 0,
                }
            )
            continue

        doc_chunks: List[Dict[str, Any]] = []
        parsed_meta: Dict[str, Any] = dict(reg_meta)
        access_status = "readable"
        pdf_page_available = False

        if ext in pdf_exts:
            pdf_status, doc_chunks, pdf_err = _try_extract_pdf(fpath, doc_id, rel_path)
            access_status = pdf_status
            if pdf_status == "readable":
                pdf_page_available = True
            else:
                dir_summary[parent_dir]["restricted_or_failed"] += 1
                failure_records["unreadable_or_corrupted"].append(
                    {"rel_path": rel_path, "doc_id": doc_id, "reason": f"{pdf_status}: {pdf_err}"}
                )
                failure_records["recovery_actions"].append({"target": rel_path, "action": pdf_err})
        elif ext in supported_text_exts:
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                access_status = "unreadable_or_corrupted"
                dir_summary[parent_dir]["restricted_or_failed"] += 1
                failure_records["unreadable_or_corrupted"].append(
                    {"rel_path": rel_path, "doc_id": doc_id, "reason": f"utf8_decode_error: {exc}"}
                )
                failure_records["recovery_actions"].append(
                    {"target": rel_path, "action": "Re-encode file as UTF-8 or inspect binary format."}
                )
                text = ""

            if access_status == "readable":
                if fname_low in ADMIN_NOTE_NAMES:
                    note_texts.append((rel_path, text))
                try:
                    if ext == ".json":
                        jobj = json.loads(text)
                        jmeta, doc_chunks = _flatten_json_chunks(doc_id, rel_path, jobj)
                        parsed_meta = {**jmeta, **parsed_meta}
                    elif ext == ".xml":
                        xmeta, doc_chunks = _extract_xml_chunks(doc_id, rel_path, text)
                        parsed_meta = {**xmeta, **parsed_meta}
                    elif ext in {".csv", ".tsv"}:
                        delim = "\t" if ext == ".tsv" else ","
                        cmeta, doc_chunks = _extract_csv_chunks(doc_id, rel_path, text, delim)
                        parsed_meta = {**cmeta, **parsed_meta}
                    else:
                        mmeta, doc_chunks = _chunk_markdown_or_text(doc_id, rel_path, text, parsed_meta)
                        parsed_meta = {**mmeta, **parsed_meta}
                except Exception as exc:
                    access_status = "unreadable_or_corrupted"
                    doc_chunks = []
                    dir_summary[parent_dir]["restricted_or_failed"] += 1
                    failure_records["unreadable_or_corrupted"].append(
                        {"rel_path": rel_path, "doc_id": doc_id, "reason": f"parse_error ({ext}): {exc}"}
                    )
                    failure_records["recovery_actions"].append(
                        {"target": rel_path, "action": f"Repair malformed {ext} syntax and re-run index_kb.py."}
                    )
        else:
            access_status = "unreadable_or_corrupted"
            dir_summary[parent_dir]["restricted_or_failed"] += 1
            failure_records["skipped_files"].append(
                {"rel_path": rel_path, "doc_id": doc_id, "reason": f"unsupported_extension: {ext}"}
            )
            failure_records["recovery_actions"].append(
                {"target": rel_path, "action": f"Convert {ext} to UTF-8 Markdown/JSON/CSV or extract text first."}
            )

        vh = parse_version_hints(rel_path, parsed_meta)
        doc_rec = {
            "doc_id": doc_id,
            "rel_path": rel_path,
            "file_type": ext,
            "size_bytes": size_bytes,
            "sha256": digest,
            "access_status": access_status,
            "readable": access_status == "readable",
            "pdf_page_available": pdf_page_available,
            "metadata": parsed_meta,
            "title": str(parsed_meta.get("title") or Path(rel_path).stem),
            "version_family": vh["family_key"],
            "version": vh["version_label"],
            "version_tuple": vh["version_tuple"],
            "version_status": vh["status_hint"],
            "is_copy_name": vh["is_copy_name"],
            "superseded_by": parsed_meta.get("superseded_by"),
            "canonical_doc_id": doc_id,
            "is_duplicate_copy": False,
            "chunk_count": len(doc_chunks),
        }
        documents.append(doc_rec)
        chunks.extend(doc_chunks)

    # Apply administrative VERSION_NOTES directives
    parsed_notes = _parse_version_notes(note_texts)
    for hint in parsed_notes["restricted_hints"]:
        matched = _match_doc_by_ref(hint["file"], documents)
        if matched is None:
            failure_records["permission_restricted"].append(
                {"rel_path": hint["file"], "doc_id": "UNINDEXED", "reason": f"Admin note ({hint['source']}): {hint['detail']}"}
            )
            failure_records["recovery_actions"].append(
                {"target": hint["file"], "action": "Obtain access to referenced restricted document outside current workspace."}
            )

    # Exact SHA-256 Deduplication
    hash_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for d in documents:
        if d["sha256"] and d["readable"]:
            hash_groups[d["sha256"]].append(d)

    duplicate_clusters: List[Dict[str, Any]] = []
    cluster_idx = 0
    for digest, group in sorted(hash_groups.items()):
        if len(group) < 2:
            continue
        cluster_idx += 1
        # Choose canonical: prefer non-copy name, active status, shortest path
        ranked = sorted(
            group,
            key=lambda x: (
                1 if x["is_copy_name"] else 0,
                0 if x["version_status"] == "active" else 1,
                len(x["rel_path"]),
                x["rel_path"],
            ),
        )
        canonical = ranked[0]
        dup_ids = []
        for other in ranked[1:]:
            other["canonical_doc_id"] = canonical["doc_id"]
            other["is_duplicate_copy"] = True
            dup_ids.append(other["doc_id"])
        duplicate_clusters.append(
            {
                "cluster_id": f"DUP-{cluster_idx:03d}",
                "sha256": digest,
                "canonical_doc_id": canonical["doc_id"],
                "canonical_path": canonical["rel_path"],
                "duplicate_doc_ids": dup_ids,
                "duplicate_paths": [x["rel_path"] for x in ranked[1:]],
                "all_paths": [x["rel_path"] for x in ranked],
            }
        )

    # Apply explicit alias pairs from VERSION_NOTES if not already byte-identical
    for ap in parsed_notes["alias_pairs"]:
        alias_doc = _match_doc_by_ref(ap["alias"], documents)
        canon_doc = _match_doc_by_ref(ap["canonical"], documents)
        if alias_doc and canon_doc and alias_doc["doc_id"] != canon_doc["doc_id"]:
            alias_doc["canonical_doc_id"] = canon_doc["canonical_doc_id"]
            alias_doc["is_duplicate_copy"] = True

    # Resolve Version Chains (within families + explicit supersedes)
    families_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for d in documents:
        if not d["is_duplicate_copy"]:
            families_map[d["version_family"]].append(d)

    version_edges: List[Dict[str, Any]] = []
    seen_edges: set[Tuple[str, str]] = set()

    # First apply explicit metadata & admin note supersessions
    for d in documents:
        sup_target = d.get("superseded_by")
        if isinstance(sup_target, str) and sup_target.strip():
            newer = _match_doc_by_ref(sup_target, documents) or next(
                (x for x in documents if x["doc_id"] == sup_target.strip()), None
            )
            if newer and newer["doc_id"] != d["doc_id"]:
                d["superseded_by"] = newer["doc_id"]
                if d["version_status"] in {"unknown", "active"}:
                    d["version_status"] = "superseded"
                edge_key = (newer["doc_id"], d["doc_id"])
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    version_edges.append(
                        {
                            "from_doc_id": newer["doc_id"],
                            "to_doc_id": d["doc_id"],
                            "relation": "supersedes",
                            "evidence": "document_metadata",
                        }
                    )

    for sp in parsed_notes["supersedes_pairs"]:
        newer = _match_doc_by_ref(sp["newer"], documents)
        older = _match_doc_by_ref(sp["older"], documents)
        if newer and older and newer["doc_id"] != older["doc_id"]:
            older["superseded_by"] = newer["canonical_doc_id"]
            if older["version_status"] in {"unknown", "active"}:
                older["version_status"] = "superseded"
            if newer["version_status"] == "unknown":
                newer["version_status"] = "active"
            edge_key = (newer["canonical_doc_id"], older["doc_id"])
            if edge_key not in seen_edges:
                seen_edges.add(edge_key)
                version_edges.append(
                    {
                        "from_doc_id": newer["canonical_doc_id"],
                        "to_doc_id": older["doc_id"],
                        "relation": "supersedes",
                        "evidence": f"admin_note:{sp['source']}",
                    }
                )

    version_families: List[Dict[str, Any]] = []
    for fam, fam_docs in sorted(families_map.items()):
        ordered = sorted(
            fam_docs,
            key=lambda x: (
                0 if x["version_status"] == "active" else 1 if x["version_status"] == "unknown" else 2,
                [-n for n in x.get("version_tuple", [0])],
                x["rel_path"],
            ),
        )
        # If multiple readable versions in same family and highest has unknown status, promote highest and supersede older unknown/lower ones
        if len(ordered) >= 2:
            top = ordered[0]
            if top["version_status"] == "unknown" and top["readable"]:
                top["version_status"] = "active"
            for prev in ordered[1:]:
                if prev["version_status"] == "unknown" and tuple(prev.get("version_tuple", [0])) < tuple(
                    top.get("version_tuple", [0])
                ):
                    prev["version_status"] = "superseded"
                    prev["superseded_by"] = top["doc_id"]
                    edge_key = (top["doc_id"], prev["doc_id"])
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        version_edges.append(
                            {
                                "from_doc_id": top["doc_id"],
                                "to_doc_id": prev["doc_id"],
                                "relation": "supersedes",
                                "evidence": "version_tag_ordering",
                            }
                        )
        else:
            if ordered[0]["version_status"] == "unknown" and ordered[0]["readable"]:
                ordered[0]["version_status"] = "active"

        version_families.append(
            {
                "family": fam,
                "doc_ids": [x["doc_id"] for x in ordered],
                "active_doc_ids": [x["doc_id"] for x in ordered if x["version_status"] == "active"],
                "non_active_doc_ids": [x["doc_id"] for x in ordered if x["version_status"] != "active"],
            }
        )

    # Propagate canonical status to duplicate copies
    doc_by_id = {d["doc_id"]: d for d in documents}
    for d in documents:
        if d["is_duplicate_copy"] and d["canonical_doc_id"] in doc_by_id:
            canon = doc_by_id[d["canonical_doc_id"]]
            d["version_status"] = canon["version_status"]
            d["superseded_by"] = canon["superseded_by"]

    # Build BM25 / TF-IDF statistics over non-duplicate readable chunks
    indexed_chunks: List[Dict[str, Any]] = []
    doc_freq: Counter[str] = Counter()
    chunk_stats: Dict[str, Dict[str, Any]] = {}

    for ch in chunks:
        parent_doc = doc_by_id[ch["doc_id"]]
        if parent_doc["is_duplicate_copy"]:
            continue
        ch["version"] = parent_doc["version"]
        ch["version_status"] = parent_doc["version_status"]
        ch["superseded_by"] = parent_doc["superseded_by"]
        ch["doc_title"] = parent_doc["title"]
        ch["pdf_page_available"] = parent_doc["pdf_page_available"]
        ch["identifiers"] = extract_identifiers(ch["text"])

        full_text_for_tok = f"{parent_doc['title']} {ch['section_path']} {ch['text']}"
        toks = tokenize_text(full_text_for_tok)
        tf = Counter(toks)
        for term in tf.keys():
            doc_freq[term] += 1
        chunk_stats[ch["chunk_id"]] = {
            "length": len(toks),
            "tf": dict(tf),
        }
        indexed_chunks.append(ch)

    num_chunks = len(indexed_chunks)
    avg_chunk_len = (
        sum(st["length"] for st in chunk_stats.values()) / num_chunks if num_chunks > 0 else 0.0
    )

    readable_count = sum(1 for d in documents if d["readable"])
    has_failures = bool(
        failure_records["permission_restricted"]
        or failure_records["unreadable_or_corrupted"]
        or failure_records["skipped_files"]
    )
    if readable_count == 0:
        overall_status = "failed"
    elif has_failures:
        overall_status = "partial"
    else:
        overall_status = "completed"

    # Build 6-dimension library_inventory
    metadata_cov = {
        "total_documents": len(documents),
        "with_title": sum(1 for d in documents if d.get("title")),
        "with_version": sum(1 for d in documents if d.get("version")),
        "with_explicit_author_or_source": sum(
            1 for d in documents if d["metadata"].get("author") or d["metadata"].get("authors") or d["metadata"].get("source")
        ),
        "with_doc_family": sum(1 for d in documents if d.get("version_family")),
    }
    library_inventory = {
        "file_types": dict(sorted(ext_counts.items())),
        "metadata_fields": metadata_cov,
        "directory_hierarchy": {k: dict(v) for k, v in sorted(dir_summary.items())},
        "duplicate_files": duplicate_clusters,
        "version_relations": {
            "families": version_families,
            "edges": version_edges,
        },
        "permissions_and_provenance": [
            {
                "doc_id": d["doc_id"],
                "rel_path": d["rel_path"],
                "access_status": d["access_status"],
                "readable": d["readable"],
                "sha256": d["sha256"],
                "size_bytes": d["size_bytes"],
                "version": d["version"],
                "version_status": d["version_status"],
                "canonical_doc_id": d["canonical_doc_id"],
                "is_duplicate_copy": d["is_duplicate_copy"],
            }
            for d in documents
        ],
    }

    version_graph = {
        "families": version_families,
        "edges": version_edges,
        "active_doc_ids": [d["doc_id"] for d in documents if d["version_status"] == "active" and not d["is_duplicate_copy"]],
        "superseded_doc_ids": [
            d["doc_id"]
            for d in documents
            if d["version_status"] in {"superseded", "deprecated", "archived"} and not d["is_duplicate_copy"]
        ],
    }

    kb_index = {
        "schema_version": schema["schema_version"],
        "indexed_at_utc": utcnow_iso(),
        "input_dir": str(input_dir),
        "case_id": contract_info["case_id"],
        "output_contract": contract_info["output_contract"],
        "questions": contract_info["questions"],
        "status": overall_status,
        "documents": documents,
        "chunks": indexed_chunks,
        "library_inventory": library_inventory,
        "version_graph": version_graph,
        "duplicate_clusters": duplicate_clusters,
        "operation_evidence": {
            "indexed_at_utc": utcnow_iso(),
            "root_dir": str(input_dir),
            "file_hashes": file_hashes,
            "pipeline_steps": [
                f"index_kb.py scanned {len(documents)} library files ({readable_count} readable, "
                f"{len(duplicate_clusters)} duplicate clusters, {len(indexed_chunks)} indexed chunks)."
            ],
        },
        "failure_and_recovery": failure_records,
        "bm25_index": {
            "num_chunks": num_chunks,
            "avg_chunk_len": avg_chunk_len,
            "doc_freq": dict(doc_freq),
            "chunk_stats": chunk_stats,
        },
    }

    write_json(output_dir / "kb_index.json", kb_index)
    return kb_index


def main() -> int:
    parser = argparse.ArgumentParser(description="Index a scientific research library with version & provenance tracking.")
    parser.add_argument("--input-dir", required=True, help="Directory containing case.json and research files.")
    parser.add_argument("--output-dir", required=True, help="Working directory to write kb_index.json.")
    args = parser.parse_args()

    idx = index_knowledge_base(Path(args.input_dir), Path(args.output_dir))
    print(
        json.dumps(
            {
                "status": idx["status"],
                "case_id": idx["case_id"],
                "documents": len(idx["documents"]),
                "indexed_chunks": len(idx["chunks"]),
                "duplicate_clusters": len(idx["duplicate_clusters"]),
                "permission_restricted": len(idx["failure_and_recovery"]["permission_restricted"]),
                "unreadable_or_corrupted": len(idx["failure_and_recovery"]["unreadable_or_corrupted"]),
                "kb_index_path": str((Path(args.output_dir) / "kb_index.json").resolve()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
