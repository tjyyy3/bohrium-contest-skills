"""Multi-format literature/source ingestion with strict provenance and deduplication."""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import (
    append_trace,
    dump_json,
    load_json,
    normalize_ws,
    parse_output_contract,
    sha256_bytes,
    sha256_file,
)


def _extract_pdf_pages(pdf_path: Path) -> tuple[list[dict[str, str]], str | None]:
    """Attempt multi-tier PDF text extraction without fabricating pages."""
    # Tier 1: PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages: list[dict[str, str]] = []
        for idx, page in enumerate(doc, 1):
            txt = normalize_ws(page.get_text("text") or "")
            if txt:
                pages.append({"locator": f"page_{idx}", "text": txt})
        if pages:
            return pages, None
        return [], "[UNREADABLE_PDF] PyMuPDF extracted zero selectable text (likely scanned/image-only)."
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        return [], f"[UNREADABLE_PDF] PyMuPDF failed: {exc}"

    # Tier 2: pypdf
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        pages = []
        for idx, page in enumerate(reader.pages, 1):
            txt = normalize_ws(page.extract_text() or "")
            if txt:
                pages.append({"locator": f"page_{idx}", "text": txt})
        if pages:
            return pages, None
        return [], "[UNREADABLE_PDF] pypdf extracted zero selectable text."
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        return [], f"[UNREADABLE_PDF] pypdf failed: {exc}"

    # Tier 3: pdftotext CLI
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw_pages = proc.stdout.split("\x0c")
                pages = []
                for idx, chunk in enumerate(raw_pages, 1):
                    txt = normalize_ws(chunk)
                    if txt:
                        pages.append({"locator": f"page_{idx}", "text": txt})
                if pages:
                    return pages, None
        except Exception as exc:  # noqa: BLE001
            return [], f"[UNREADABLE_PDF] pdftotext failed: {exc}"

    return [], "[UNREADABLE_PDF] No PDF text extractor available or PDF contains no extractable text."


def _parse_xml_source(xml_path: Path, raw_bytes: bytes) -> dict[str, Any]:
    """Extract JATS/publisher XML paragraphs with exact paragraph_id locators."""
    root = ET.fromstring(raw_bytes.decode("utf-8", errors="replace"))

    def _strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    title = ""
    doi = ""
    year = ""
    paragraphs: list[dict[str, str]] = []

    for elem in root.iter():
        tag = _strip_ns(elem.tag)
        if tag in ("article-title", "title") and not title:
            txt = normalize_ws("".join(elem.itertext()))
            if txt:
                title = txt
        elif tag == "article-id" and elem.attrib.get("pub-id-type") == "doi" and not doi:
            doi = normalize_ws("".join(elem.itertext()))
        elif tag == "year" and not year:
            year = normalize_ws("".join(elem.itertext()))
        elif tag == "p":
            pid = elem.attrib.get("id") or f"P{len(paragraphs) + 1}"
            txt = normalize_ws("".join(elem.itertext()))
            if txt:
                paragraphs.append({"locator": pid, "text": txt})

    return {
        "source_id": xml_path.stem,
        "title": title or xml_path.stem,
        "doi": doi,
        "year": year,
        "authors": [],
        "source_tier": "primary_empirical",
        "locator_type": "paragraph_id",
        "pdf_page_available": False,
        "paragraphs": paragraphs,
        "file_path": str(xml_path),
        "sha256": sha256_bytes(raw_bytes),
    }


def _parse_text_or_md(path: Path, raw_text: str, raw_bytes: bytes) -> dict[str, Any]:
    """Parse Markdown or plain text into paragraph-indexed records."""
    title = ""
    paragraphs: list[dict[str, str]] = []
    buf: list[str] = []
    current_sec = "body"

    def _flush() -> None:
        if buf:
            txt = normalize_ws(" ".join(buf))
            if txt:
                paragraphs.append(
                    {
                        "locator": f"P{len(paragraphs) + 1}",
                        "section": current_sec,
                        "text": txt,
                    }
                )
            buf.clear()

    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            _flush()
            continue
        if s.startswith("#"):
            _flush()
            heading = s.lstrip("#").strip()
            if not title and s.startswith("# "):
                title = heading
            current_sec = heading or current_sec
            continue
        buf.append(s)
    _flush()

    return {
        "source_id": path.stem,
        "title": title or path.stem,
        "doi": "",
        "year": "",
        "authors": [],
        "source_tier": "primary_empirical",
        "locator_type": "paragraph_id",
        "pdf_page_available": False,
        "paragraphs": paragraphs,
        "file_path": str(path),
        "sha256": sha256_bytes(raw_bytes),
    }


def _parse_csv_or_tsv(path: Path, raw_text: str, raw_bytes: bytes) -> dict[str, Any]:
    """Parse CSV/TSV into row-indexed records."""
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.DictReader(raw_text.splitlines(), delimiter=delim)
    paragraphs: list[dict[str, str]] = []
    for idx, row in enumerate(reader, 1):
        parts = [f"{k}: {normalize_ws(str(v))}" for k, v in row.items() if k is not None and v is not None]
        if parts:
            paragraphs.append({"locator": f"row_{idx}", "text": "; ".join(parts)})
    return {
        "source_id": path.stem,
        "title": path.stem,
        "doi": "",
        "year": "",
        "authors": [],
        "source_tier": "primary_empirical",
        "locator_type": "row_id",
        "pdf_page_available": False,
        "paragraphs": paragraphs,
        "file_path": str(path),
        "sha256": sha256_bytes(raw_bytes),
    }


def _normalize_json_record(rec: dict[str, Any], origin_path: str, idx: int, fallback_sha: str) -> dict[str, Any]:
    """Normalize a JSON literature record into canonical source format."""
    sid = str(rec.get("source_id") or rec.get("record_id") or rec.get("id") or f"SRC_{idx}").strip()
    title = normalize_ws(str(rec.get("title") or sid))
    doi = normalize_ws(str(rec.get("doi") or ""))
    year = normalize_ws(str(rec.get("year") or rec.get("publication_year") or ""))
    authors = rec.get("authors") if isinstance(rec.get("authors"), list) else []
    tier = str(rec.get("source_tier") or rec.get("credibility_tier") or "primary_empirical").strip()
    pdf_avail = bool(rec.get("pdf_page_available", False))
    locator_type = str(rec.get("locator_type") or ("pdf_page" if pdf_avail else "paragraph_id")).strip()

    paragraphs: list[dict[str, str]] = []
    if isinstance(rec.get("paragraphs"), list):
        for p_idx, p in enumerate(rec["paragraphs"], 1):
            if isinstance(p, dict):
                loc = str(p.get("paragraph_id") or p.get("locator") or p.get("id") or f"P{p_idx}").strip()
                txt = normalize_ws(str(p.get("text") or p.get("content") or ""))
                if txt:
                    item = {"locator": loc, "text": txt}
                    if p.get("section"):
                        item["section"] = str(p["section"])
                    paragraphs.append(item)
            elif isinstance(p, str) and p.strip():
                paragraphs.append({"locator": f"P{p_idx}", "text": normalize_ws(p)})
    elif isinstance(rec.get("sections"), list):
        for s_idx, sec in enumerate(rec["sections"], 1):
            if isinstance(sec, dict):
                sec_name = str(sec.get("heading") or sec.get("title") or f"sec_{s_idx}")
                loc = str(sec.get("paragraph_id") or sec.get("locator") or f"S{s_idx}").strip()
                txt = normalize_ws(str(sec.get("text") or sec.get("content") or ""))
                if txt:
                    paragraphs.append({"locator": loc, "section": sec_name, "text": txt})
    else:
        for field_name, default_loc in [("abstract", "abstract"), ("findings", "findings"), ("text", "P1"), ("content", "P1")]:
            val = rec.get(field_name)
            if isinstance(val, str) and val.strip():
                paragraphs.append({"locator": default_loc, "text": normalize_ws(val)})

    if isinstance(rec.get("abstract"), str) and rec["abstract"].strip() and not any(
        p["locator"] == "abstract" for p in paragraphs
    ):
        paragraphs.insert(0, {"locator": "abstract", "text": normalize_ws(rec["abstract"])})

    return {
        "source_id": sid,
        "record_id": str(rec.get("record_id") or sid),
        "has_explicit_id": bool(rec.get("source_id") or rec.get("record_id") or rec.get("id")),
        "title": title,
        "doi": doi,
        "year": year,
        "authors": authors,
        "venue": normalize_ws(str(rec.get("venue") or rec.get("journal") or "")),
        "source_tier": tier,
        "locator_type": locator_type,
        "pdf_page_available": pdf_avail,
        "paragraphs": paragraphs,
        "file_path": origin_path,
        "sha256": str(rec.get("sha256") or fallback_sha),
    }


def _deduplicate_sources(raw_sources: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deduplicate multi-format representations of the same source without inflating counts."""
    # Prefer richer, explicitly-identified records (DOI, explicit source_id, more paragraphs)
    # as canonical regardless of filesystem alphabetical order.
    ranked_sources = sorted(
        enumerate(raw_sources),
        key=lambda pair: (
            -(1 if pair[1].get("doi") else 0),
            -(1 if pair[1].get("has_explicit_id") else 0),
            -len(pair[1].get("paragraphs") or []),
            -sum(len(p.get("text", "")) for p in (pair[1].get("paragraphs") or [])),
            pair[0],
        ),
    )

    deduped: list[dict[str, Any]] = []
    seen_by_key: dict[str, int] = {}
    dedup_events: list[dict[str, Any]] = []

    for _, src in ranked_sources:
        keys: list[str] = [f"id:{src['source_id'].lower()}"]
        if src.get("doi"):
            keys.append(f"doi:{src['doi'].lower()}")
        norm_title = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", src.get("title", "").lower())
        if len(norm_title) >= 8:
            keys.append(f"title:{norm_title}")

        matched_idx = None
        matched_key = ""
        for k in keys:
            if k in seen_by_key:
                matched_idx = seen_by_key[k]
                matched_key = k
                break

        if matched_idx is None:
            idx = len(deduped)
            src_copy = {k: v for k, v in src.items() if k != "has_explicit_id"}
            src_copy["alternate_files"] = []
            loc_map: dict[str, str] = {}
            for p in src_copy.get("paragraphs", []):
                loc_map[p["locator"]] = p["text"]
            src_copy["locators"] = loc_map
            deduped.append(src_copy)
            for k in keys:
                seen_by_key[k] = idx
        else:
            existing = deduped[matched_idx]
            existing["alternate_files"].append(src["file_path"])
            for p in src.get("paragraphs", []):
                loc = p["locator"]
                if loc not in existing["locators"]:
                    existing["paragraphs"].append(p)
                    existing["locators"][loc] = p["text"]
                elif p["text"] != existing["locators"][loc]:
                    alt_loc = f"alt_{src['source_id']}_{loc}"
                    if alt_loc not in existing["locators"]:
                        alt_p = dict(p)
                        alt_p["locator"] = alt_loc
                        existing["paragraphs"].append(alt_p)
                        existing["locators"][alt_loc] = p["text"]
            if src.get("pdf_page_available") and not existing.get("pdf_page_available"):
                existing["pdf_page_available"] = True
            dedup_events.append(
                {
                    "kept_source_id": existing["source_id"],
                    "merged_file": src["file_path"],
                    "matched_on": matched_key,
                }
            )

    return deduped, dedup_events


def ingest_corpus(input_dir: Path, work_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Inspect /input and ingest all readable scientific sources into work_dir."""
    work_dir.mkdir(parents=True, exist_ok=True)
    trace_path = work_dir / "trace.jsonl"

    errors: list[str] = []
    warnings: list[str] = []
    corrupted_files: list[dict[str, str]] = []
    unreadable_pdfs: list[dict[str, str]] = []

    if not input_dir.exists() or not input_dir.is_dir():
        err = f"Input directory does not exist: {input_dir}"
        errors.append(err)
        inspection = {
            "case_id": "unknown_missing_input",
            "status": "failed",
            "input_dir": str(input_dir),
            "files": [],
            "errors": errors,
            "warnings": warnings,
            "output_contract": {},
            "result_json_fields": [],
            "required_files": [],
            "questions": [],
        }
        corpus = {
            "case_id": "unknown_missing_input",
            "status": "failed",
            "source_count": 0,
            "record_count": 0,
            "sources": [],
            "deduplication_events": [],
            "corrupted_files": [],
            "unreadable_pdfs": [],
            "errors": errors,
        }
        dump_json(work_dir / "case_inspection.json", inspection)
        dump_json(work_dir / "corpus_index.json", corpus)
        append_trace(trace_path, "inspect", "ingest_corpus", {"input_dir": str(input_dir)}, "failed", err, error=err)
        return inspection, corpus

    case_path = input_dir / "case.json"
    task_md_path = input_dir / "task.md"
    case_data: dict[str, Any] = {}
    task_md_text = ""

    if task_md_path.exists():
        try:
            task_md_text = task_md_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Failed reading task.md: {exc}")

    if case_path.exists():
        try:
            loaded = load_json(case_path)
            if isinstance(loaded, dict):
                case_data = loaded
            else:
                errors.append("case.json root must be a JSON object.")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Corrupted case.json: {exc}")
            corrupted_files.append({"file": str(case_path), "reason": str(exc)})
    else:
        warnings.append("case.json not found in input_dir; using fallback case metadata.")

    contract_info = parse_output_contract(case_data, task_md_text)
    if not contract_info["case_id"]:
        contract_info["case_id"] = input_dir.name or "case_unknown"

    all_files = sorted(
        [p for p in input_dir.rglob("*") if p.is_file() and not p.name.startswith(".")],
        key=lambda p: str(p).lower(),
    )

    file_inventory: list[dict[str, Any]] = []
    raw_sources: list[dict[str, Any]] = []

    # Check if case.json itself embeds a source array (without copying root metadata onto separate files)
    for embed_key in ("sources", "records", "materials", "documents", "papers"):
        embedded = case_data.get(embed_key)
        if isinstance(embedded, list):
            file_sha = sha256_file(case_path) if case_path.exists() else ""
            for idx, item in enumerate(embedded, 1):
                if isinstance(item, dict):
                    raw_sources.append(
                        _normalize_json_record(item, f"{case_path}#{embed_key}[{idx - 1}]", idx, file_sha)
                    )

    for fp in all_files:
        rel = str(fp.relative_to(input_dir))
        fsha = sha256_file(fp)
        file_inventory.append({"path": rel, "size_bytes": fp.stat().st_size, "sha256": fsha})

        if fp.name in ("case.json", "task.md"):
            continue

        suffix = fp.suffix.lower()
        try:
            raw_bytes = fp.read_bytes()
            if suffix == ".json":
                payload = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(payload, list):
                    for idx, rec in enumerate(payload, 1):
                        if isinstance(rec, dict):
                            raw_sources.append(_normalize_json_record(rec, rel, idx, fsha))
                elif isinstance(payload, dict):
                    found_list = False
                    for key in ("sources", "records", "materials", "documents", "papers"):
                        if isinstance(payload.get(key), list):
                            found_list = True
                            for idx, rec in enumerate(payload[key], 1):
                                if isinstance(rec, dict):
                                    raw_sources.append(_normalize_json_record(rec, f"{rel}#{key}[{idx - 1}]", idx, fsha))
                    if not found_list:
                        raw_sources.append(_normalize_json_record(payload, rel, 1, fsha))
                else:
                    corrupted_files.append({"file": rel, "reason": "JSON root is neither list nor object."})
            elif suffix == ".xml":
                raw_sources.append(_parse_xml_source(fp, raw_bytes))
            elif suffix in (".md", ".txt"):
                raw_sources.append(_parse_text_or_md(fp, raw_bytes.decode("utf-8", errors="replace"), raw_bytes))
            elif suffix in (".csv", ".tsv"):
                raw_sources.append(_parse_csv_or_tsv(fp, raw_bytes.decode("utf-8", errors="replace"), raw_bytes))
            elif suffix == ".pdf":
                pages, pdf_err = _extract_pdf_pages(fp)
                if pages:
                    raw_sources.append(
                        {
                            "source_id": fp.stem,
                            "record_id": fp.stem,
                            "title": fp.stem,
                            "doi": "",
                            "year": "",
                            "authors": [],
                            "source_tier": "primary_empirical",
                            "locator_type": "pdf_page",
                            "pdf_page_available": True,
                            "paragraphs": pages,
                            "file_path": rel,
                            "sha256": fsha,
                        }
                    )
                else:
                    unreadable_pdfs.append({"file": rel, "reason": pdf_err or "[UNREADABLE_PDF]"})
                    warnings.append(f"{rel}: {pdf_err}")
            else:
                warnings.append(f"Skipped unsupported auxiliary file: {rel}")
        except Exception as exc:  # noqa: BLE001
            corrupted_files.append({"file": rel, "reason": str(exc)})
            warnings.append(f"Failed parsing {rel}: {exc}")

    deduped_sources, dedup_events = _deduplicate_sources(raw_sources)
    non_empty_sources = [s for s in deduped_sources if s.get("paragraphs")]
    empty_sources = [s["source_id"] for s in deduped_sources if not s.get("paragraphs")]
    if empty_sources:
        warnings.append(f"Sources with zero extractable text paragraphs: {empty_sources}")

    if errors or (len(non_empty_sources) == 0 and len(unreadable_pdfs) == 0):
        status = "failed"
        if not errors:
            errors.append("No readable literature/source material found in input directory.")
    elif corrupted_files or unreadable_pdfs or len(non_empty_sources) == 0:
        status = "partial"
    else:
        status = "ok"

    inspection = {
        "case_id": contract_info["case_id"],
        "status": status,
        "topic": contract_info["topic"],
        "questions": contract_info["questions"],
        "constraints": contract_info["constraints"],
        "screening_protocol": contract_info["screening_protocol"],
        "output_contract": contract_info["output_contract"],
        "result_json_fields": contract_info["result_json_fields"],
        "required_files": contract_info["required_files"],
        "file_inventory": file_inventory,
        "source_count": len(deduped_sources),
        "readable_source_count": len(non_empty_sources),
        "corrupted_files": corrupted_files,
        "unreadable_pdfs": unreadable_pdfs,
        "errors": errors,
        "warnings": warnings,
    }

    corpus = {
        "case_id": contract_info["case_id"],
        "status": status,
        "source_count": len(deduped_sources),
        "record_count": sum(1 + len(s.get("alternate_files", [])) for s in deduped_sources),
        "sources": deduped_sources,
        "deduplication_events": dedup_events,
        "corrupted_files": corrupted_files,
        "unreadable_pdfs": unreadable_pdfs,
        "errors": errors,
        "warnings": warnings,
    }

    dump_json(work_dir / "case_inspection.json", inspection)
    dump_json(work_dir / "corpus_index.json", corpus)
    append_trace(
        trace_path,
        "inspect",
        "ingest_corpus",
        {"input_dir": str(input_dir)},
        status,
        f"Ingested {len(deduped_sources)} unique source(s) ({len(non_empty_sources)} readable), "
        f"{len(corrupted_files)} corrupted, {len(unreadable_pdfs)} unreadable PDF(s).",
        artifacts=[str(work_dir / "case_inspection.json"), str(work_dir / "corpus_index.json")],
        error="; ".join(errors) if errors else None,
    )
    return inspection, corpus


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest research case and literature sources.")
    parser.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, sources.")
    parser.add_argument("--work-dir", required=True, help="Working directory for corpus_index.json.")
    args = parser.parse_args()

    inspection, _ = ingest_corpus(Path(args.input_dir), Path(args.work_dir))
    print(json.dumps({"case_id": inspection["case_id"], "status": inspection["status"], "source_count": inspection["source_count"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
