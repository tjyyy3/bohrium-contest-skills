#!/usr/bin/env python3
"""Multi-format literature corpus ingestor, normalizer, and provenance auditor.

Supports:
  - Harbor /input/case.json (and attached/referenced files under --input-dir)
  - Standalone JSON / JSONL / NDJSON / CSV / TSV / BibTeX (.bib) / RIS (.ris) /
    Markdown (.md) / TXT (.txt) / PDF (.pdf via pdftotext or optional libs)

Outputs normalized corpus JSON with full source provenance, date-basis audit,
deduplication trace, screening status, and honest ingestion diagnostics.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    extract_pdf_text,
    normalize_doi,
    normalize_list_field,
    normalize_title,
    parse_year_with_basis,
    read_json,
    read_text_utf8,
    safe_float,
    safe_int,
    write_json,
)


RECORD_LIST_KEYS = (
    "records",
    "papers",
    "literature",
    "documents",
    "sources",
    "articles",
    "items",
    "corpus",
    "entries",
    "references",
)


def parse_bibtex(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse BibTeX entries cleanly using stdlib."""
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    chunks = re.split(r"(?=@[A-Za-z]+\s*\{)", text)
    idx = 0
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk.startswith("@"):
            continue
        m_head = re.match(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,(.*)\}\s*$", chunk, re.S)
        if not m_head:
            warnings.append(f"malformed_bibtex_entry:{source_file}:offset_{idx}")
            continue
        idx += 1
        entry_type = m_head.group(1).lower()
        cite_key = m_head.group(2).strip()
        body = m_head.group(3)

        fields: Dict[str, Any] = {
            "record_id": cite_key,
            "entry_type": entry_type,
            "_locator": f"{source_file}#{cite_key}",
        }
        # Match key = {val} or key = "val" or key = 2023
        pattern = re.compile(
            r"([A-Za-z0-9_\-]+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d{4}))",
            re.S,
        )
        for m in pattern.finditer(body):
            k = m.group(1).strip().lower()
            v = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
            v = " ".join((v or "").split())
            if k == "journal" or k == "booktitle":
                fields["venue"] = v
            elif k == "author":
                fields["authors"] = [a.strip() for a in re.split(r"\s+and\s+", v) if a.strip()]
            elif k == "keywords":
                fields["keywords"] = normalize_list_field(v)
            else:
                fields[k] = v
        records.append(fields)
    return records, warnings


def parse_ris(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse RIS bibliographic records using stdlib."""
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    current: Dict[str, Any] = {}
    authors: List[str] = []
    keywords: List[str] = []
    entry_idx = 0

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip()
        if not line:
            continue
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s*(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            if current:
                warnings.append(f"ris_unclosed_record:{source_file}:line_{line_no}")
            current = {"entry_type": val, "_locator": f"{source_file}:L{line_no}"}
            authors = []
            keywords = []
        elif tag == "ER":
            entry_idx += 1
            if authors:
                current["authors"] = authors
            if keywords:
                current["keywords"] = keywords
            current.setdefault("record_id", f"{Path(source_file).stem}_ris_{entry_idx}")
            records.append(current)
            current = {}
            authors = []
            keywords = []
        elif tag in ("TI", "T1"):
            current["title"] = val
        elif tag in ("AB", "N2"):
            current["abstract"] = val
        elif tag in ("PY", "Y1"):
            current["year"] = val
        elif tag in ("DA",):
            current["publication_date"] = val
        elif tag in ("AU", "A1"):
            authors.append(val)
        elif tag == "KW":
            keywords.append(val)
        elif tag in ("JO", "JF", "T2"):
            current.setdefault("venue", val)
        elif tag == "DO":
            current["doi"] = val
        elif tag == "ID":
            current["record_id"] = val
        elif tag == "UR":
            current["url"] = val

    if current:
        entry_idx += 1
        if authors:
            current["authors"] = authors
        if keywords:
            current["keywords"] = keywords
        current.setdefault("record_id", f"{Path(source_file).stem}_ris_{entry_idx}")
        records.append(current)
    return records, warnings


def parse_csv_or_tsv(path: Path, delimiter: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse CSV/TSV with malformed-row resilience."""
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    raw = read_text_utf8(path)
    if not raw.strip():
        return [], [f"empty_tabular_file:{path.name}"]
    reader = csv.DictReader(raw.splitlines(), delimiter=delimiter)
    if not reader.fieldnames:
        return [], [f"missing_csv_header:{path.name}"]
    for row_idx, row in enumerate(reader, start=2):
        if None in row:
            warnings.append(f"malformed_column_count:{path.name}:row_{row_idx}")
            row.pop(None, None)
        cleaned = {
            (k.strip().lower().replace(" ", "_") if k else f"col_{i}"): (v.strip() if isinstance(v, str) else v)
            for i, (k, v) in enumerate(row.items())
        }
        if not any(cleaned.values()):
            continue
        cleaned["_locator"] = f"{path.name}:row_{row_idx}"
        records.append(cleaned)
    return records, warnings


def parse_text_or_markdown_doc(path: Path, content: str, extraction_note: str = "") -> Dict[str, Any]:
    """Turn a standalone Markdown/TXT/PDF document into a structured literature record."""
    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    title = path.stem
    for ln in lines[:12]:
        if ln.startswith("#"):
            title = ln.lstrip("#").strip()
            break
        if len(ln) > 12 and not ln.lower().startswith(("abstract", "doi:", "http")):
            title = ln[:220]
            break

    doi_match = re.search(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b", content[:4000])
    rec: Dict[str, Any] = {
        "record_id": path.stem,
        "title": title,
        "full_text": content,
        "abstract": "\n".join(lines[:25])[:2000],
        "_locator": f"{path.name}:L1",
    }
    if doi_match:
        rec["doi"] = doi_match.group(0)
    if extraction_note:
        rec["_extraction_note"] = extraction_note
    return rec


def normalize_record(
    raw: Dict[str, Any],
    default_source_file: str,
    fallback_idx: int,
    input_root: Optional[Path] = None,
) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Normalize a single heterogeneous literature record into canonical schema."""
    warnings: List[str] = []
    if not isinstance(raw, dict):
        return None, [f"malformed_non_dict_record:{default_source_file}:idx_{fallback_idx}"]

    rec = dict(raw)
    source_file = str(rec.get("source_file") or rec.get("file") or rec.get("path") or default_source_file)

    # If the record points to an external PDF/MD/TXT file under input_root, read actual file content!
    attached_text = ""
    extraction_note = str(rec.get("_extraction_note") or "")
    for path_key in ("file_path", "pdf_path", "path", "file", "local_path"):
        pval = rec.get(path_key)
        if not pval or not isinstance(pval, str):
            continue
        candidate = Path(pval)
        if not candidate.is_absolute() and input_root is not None:
            candidate = input_root / candidate
        if candidate.exists() and candidate.is_file():
            source_file = str(pval)
            suf = candidate.suffix.lower()
            if suf == ".pdf":
                attached_text, note = extract_pdf_text(candidate)
                extraction_note = note
                if note != "ok_pdftotext" and not note.startswith("ok_"):
                    warnings.append(f"{note}:{candidate.name}")
            elif suf in (".md", ".txt", ".rst", ".tex"):
                try:
                    attached_text = read_text_utf8(candidate)
                    extraction_note = "ok_text_file"
                except OSError as exc:
                    warnings.append(f"file_read_error:{candidate.name}:{exc}")
            break

    title = str(rec.get("title") or rec.get("paper_title") or rec.get("name") or "").strip()
    abstract = str(rec.get("abstract") or rec.get("summary") or rec.get("description") or "").strip()
    full_text = str(rec.get("full_text") or rec.get("body") or rec.get("text") or attached_text or "").strip()
    findings = str(rec.get("findings") or rec.get("conclusions") or rec.get("key_claims") or "").strip()
    limitations = str(rec.get("limitations") or rec.get("gaps") or rec.get("open_problems") or "").strip()

    if not any([title, abstract, full_text, findings]):
        return None, [f"empty_or_unusable_record:{source_file}:idx_{fallback_idx}"]

    raw_text_for_year = " ".join([title, abstract[:500], full_text[:1000]])
    year, year_basis, date_candidates = parse_year_with_basis(rec, raw_text=raw_text_for_year)

    date_conflict_note = ""
    distinct_years = sorted(set(date_candidates.values()))
    if len(distinct_years) > 1:
        date_conflict_note = (
            f"multiple_date_bases:{date_candidates}"
        )
        warnings.append(f"date_basis_spread:{rec.get('record_id') or fallback_idx}:{date_candidates}")

    if year is None:
        warnings.append(f"missing_year:{source_file}:{title[:40] or fallback_idx}")

    citations = safe_int(
        rec.get("citations")
        if rec.get("citations") is not None
        else (rec.get("citation_count") if rec.get("citation_count") is not None else rec.get("cited_by"))
    )

    rid = str(
        rec.get("record_id")
        or rec.get("id")
        or rec.get("paper_id")
        or rec.get("cite_key")
        or f"rec_{fallback_idx:04d}"
    ).strip()

    doi = normalize_doi(rec.get("doi"))
    authors = normalize_list_field(rec.get("authors") or rec.get("author"))
    keywords = normalize_list_field(rec.get("keywords") or rec.get("topics") or rec.get("tags"))
    methods = normalize_list_field(rec.get("methods") or rec.get("methodology") or rec.get("techniques"))
    scales_or_objects = normalize_list_field(
        rec.get("scales") or rec.get("objects") or rec.get("regimes") or rec.get("domain_objects")
    )

    screening_status = str(rec.get("screening_status") or "included").strip().lower()
    exclusion_reason = str(rec.get("exclusion_reason") or "").strip()

    norm = {
        "record_id": rid,
        "title": title or f"Untitled ({rid})",
        "normalized_title": normalize_title(title),
        "doi": doi,
        "year": year,
        "year_basis": year_basis,
        "date_candidates": date_candidates,
        "date_conflict_note": date_conflict_note,
        "authors": authors,
        "venue": str(rec.get("venue") or rec.get("journal") or rec.get("source") or "").strip(),
        "source_type": str(rec.get("source_type") or rec.get("entry_type") or "unknown").strip(),
        "citations": citations,
        "keywords": keywords,
        "methods": methods,
        "scales_or_objects": scales_or_objects,
        "abstract": abstract,
        "full_text": full_text,
        "findings": findings,
        "limitations": limitations,
        "stance": str(rec.get("stance") or rec.get("finding_direction") or "").strip(),
        "screening_status": screening_status,
        "exclusion_reason": exclusion_reason,
        "source_file": source_file,
        "locator": str(rec.get("_locator") or rec.get("locator") or f"{source_file}#{rid}"),
        "extraction_note": extraction_note or "ok_structured",
        "is_pioneer_hint": bool(rec.get("is_pioneer") or rec.get("seminal")),
        "corpus_subset": str(rec.get("subset") or rec.get("corpus_subset") or rec.get("source_corpus") or "default").strip(),
        "relevance_score": safe_float(rec.get("relevance_score")),
    }
    return norm, warnings


def load_records_from_file(
    path: Path, input_root: Optional[Path] = None
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[str]]:
    """Load raw records and optional case metadata from a single file."""
    suf = path.suffix.lower()
    meta: Dict[str, Any] = {}
    raw_list: List[Dict[str, Any]] = []
    warnings: List[str] = []

    try:
        if suf == ".json":
            data = read_json(path)
            if isinstance(data, list):
                raw_list = data
            elif isinstance(data, dict):
                meta = {k: v for k, v in data.items() if k not in RECORD_LIST_KEYS}
                for key in RECORD_LIST_KEYS:
                    if isinstance(data.get(key), list):
                        raw_list.extend(data[key])
                if not raw_list and any(k in data for k in ("title", "abstract", "full_text")):
                    raw_list = [data]
            else:
                warnings.append(f"unexpected_json_root_type:{path.name}")

        elif suf in (".jsonl", ".ndjson"):
            for ln_no, line in enumerate(read_text_utf8(path).splitlines(), start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        obj.setdefault("_locator", f"{path.name}:L{ln_no}")
                        raw_list.append(obj)
                    else:
                        warnings.append(f"malformed_jsonl_non_object:{path.name}:L{ln_no}")
                except json.JSONDecodeError as exc:
                    warnings.append(f"malformed_jsonl_line:{path.name}:L{ln_no}:{exc.msg}")

        elif suf == ".csv":
            raw_list, w = parse_csv_or_tsv(path, ",")
            warnings.extend(w)

        elif suf == ".tsv":
            raw_list, w = parse_csv_or_tsv(path, "\t")
            warnings.extend(w)

        elif suf == ".bib":
            raw_list, w = parse_bibtex(read_text_utf8(path), path.name)
            warnings.extend(w)

        elif suf == ".ris":
            raw_list, w = parse_ris(read_text_utf8(path), path.name)
            warnings.extend(w)

        elif suf in (".md", ".txt", ".rst"):
            raw_list = [parse_text_or_markdown_doc(path, read_text_utf8(path), "ok_text_file")]

        elif suf == ".pdf":
            txt, note = extract_pdf_text(path)
            if note != "ok_pdftotext" and not note.startswith("ok_"):
                warnings.append(f"{note}:{path.name}")
            raw_list = [parse_text_or_markdown_doc(path, txt, note)]

    except Exception as exc:
        warnings.append(f"file_ingest_error:{path.name}:{type(exc).__name__}:{exc}")

    return raw_list, meta, warnings


def deduplicate_records(records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deduplicate by DOI then normalized title, retaining richer metadata and audit trail."""
    kept: List[Dict[str, Any]] = []
    by_doi: Dict[str, int] = {}
    by_title: Dict[str, int] = {}
    dedup_log: List[Dict[str, Any]] = []

    def richness(r: Dict[str, Any]) -> Tuple[int, int, int]:
        return (
            1 if r.get("year") is not None else 0,
            len(r.get("full_text") or "") + len(r.get("abstract") or ""),
            len(r.get("keywords") or []) + (1 if r.get("doi") else 0),
        )

    for rec in records:
        doi = rec.get("doi") or ""
        ntitle = rec.get("normalized_title") or ""
        dup_idx: Optional[int] = None
        match_on = ""

        if doi and doi in by_doi:
            dup_idx = by_doi[doi]
            match_on = "doi"
        elif ntitle and len(ntitle) >= 12 and ntitle in by_title:
            dup_idx = by_title[ntitle]
            match_on = "normalized_title"

        if dup_idx is None:
            new_idx = len(kept)
            kept.append(rec)
            if doi:
                by_doi[doi] = new_idx
            if ntitle and len(ntitle) >= 12:
                by_title[ntitle] = new_idx
        else:
            existing = kept[dup_idx]
            if richness(rec) > richness(existing):
                # Merge missing fields from existing into rec
                for field in ("keywords", "methods", "authors", "scales_or_objects"):
                    if not rec.get(field) and existing.get(field):
                        rec[field] = existing[field]
                if rec.get("citations") is None and existing.get("citations") is not None:
                    rec["citations"] = existing["citations"]
                dedup_log.append({
                    "dropped_record_id": existing["record_id"],
                    "kept_record_id": rec["record_id"],
                    "match_on": match_on,
                    "reason": "kept_richer_metadata",
                })
                kept[dup_idx] = rec
            else:
                for field in ("keywords", "methods", "authors", "scales_or_objects"):
                    if not existing.get(field) and rec.get(field):
                        existing[field] = rec[field]
                if existing.get("citations") is None and rec.get("citations") is not None:
                    existing["citations"] = rec["citations"]
                dedup_log.append({
                    "dropped_record_id": rec["record_id"],
                    "kept_record_id": existing["record_id"],
                    "match_on": match_on,
                    "reason": "kept_existing_richer_or_earlier",
                })
    return kept, dedup_log


def ingest_corpus(
    case_path: Optional[Path] = None,
    input_dir: Optional[Path] = None,
    files: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    """Ingest and normalize literature corpus from case.json and/or directory/files."""
    case_meta: Dict[str, Any] = {}
    all_raw: List[Tuple[Dict[str, Any], str]] = []
    warnings: List[str] = []
    scanned_files: List[str] = []

    input_root = input_dir or (case_path.parent if case_path else None)

    if case_path and case_path.exists():
        raw_list, meta, w = load_records_from_file(case_path, input_root=input_root)
        case_meta.update(meta)
        warnings.extend(w)
        scanned_files.append(str(case_path))
        for item in raw_list:
            all_raw.append((item, case_path.name))

    if input_dir and input_dir.exists():
        supported_ext = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".bib", ".ris", ".md", ".txt", ".pdf"}
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file():
                continue
            if case_path and p.resolve() == case_path.resolve():
                continue
            if p.name.lower() in ("task.md", "readme.md") and p.parent == input_dir:
                # Preserve task.md text as context if present, do not treat prompt as a literature paper
                if p.name.lower() == "task.md":
                    case_meta.setdefault("task_md_excerpt", read_text_utf8(p)[:3000])
                continue
            if p.suffix.lower() not in supported_ext:
                continue
            raw_list, meta, w = load_records_from_file(p, input_root=input_dir)
            warnings.extend(w)
            scanned_files.append(str(p))
            for item in raw_list:
                all_raw.append((item, p.name))

    if files:
        for p in files:
            if not p.exists():
                warnings.append(f"missing_input_file:{p}")
                continue
            raw_list, meta, w = load_records_from_file(p, input_root=p.parent)
            if not case_meta and meta:
                case_meta.update(meta)
            warnings.extend(w)
            scanned_files.append(str(p))
            for item in raw_list:
                all_raw.append((item, p.name))

    normalized: List[Dict[str, Any]] = []
    skipped_malformed = 0
    for idx, (raw_rec, src_name) in enumerate(all_raw, start=1):
        norm, w = normalize_record(raw_rec, src_name, idx, input_root=input_root)
        warnings.extend(w)
        if norm is None:
            skipped_malformed += 1
        else:
            normalized.append(norm)

    deduped, dedup_log = deduplicate_records(normalized)

    included = [r for r in deduped if r.get("screening_status", "included") != "excluded"]
    excluded = [r for r in deduped if r.get("screening_status", "included") == "excluded"]

    year_basis_counts: Dict[str, int] = {}
    for r in included:
        b = r["year_basis"]
        year_basis_counts[b] = year_basis_counts.get(b, 0) + 1

    return {
        "case_id": str(case_meta.get("case_id") or case_meta.get("id") or "standalone_case"),
        "research_question": str(
            case_meta.get("research_question")
            or case_meta.get("question")
            or case_meta.get("topic")
            or case_meta.get("title")
            or ""
        ),
        "search_scope": case_meta.get("search_scope") or case_meta.get("scope") or {},
        "inclusion_rules": normalize_list_field(case_meta.get("inclusion_rules") or case_meta.get("inclusion_criteria")),
        "exclusion_rules": normalize_list_field(case_meta.get("exclusion_rules") or case_meta.get("exclusion_criteria")),
        "output_contract": case_meta.get("output_contract"),
        "case_metadata": case_meta,
        "ingestion_audit": {
            "scanned_files": scanned_files,
            "raw_records_seen": len(all_raw),
            "normalized_records": len(normalized),
            "skipped_malformed_records": skipped_malformed,
            "deduplicated_records": len(deduped),
            "duplicates_merged": len(dedup_log),
            "included_records": len(included),
            "excluded_records": len(excluded),
            "year_basis_breakdown": year_basis_counts,
            "warnings": sorted(set(warnings)),
            "dedup_log": dedup_log,
        },
        "records": included,
        "excluded_records": excluded,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest and normalize multi-format literature corpora.")
    parser.add_argument("--case", type=Path, help="Path to case.json")
    parser.add_argument("--input-dir", type=Path, help="Directory of literature files")
    parser.add_argument("--files", type=Path, nargs="*", help="Explicit input file paths")
    parser.add_argument("--out", type=Path, required=True, help="Output normalized corpus JSON path")
    args = parser.parse_args()

    if not args.case and not args.input_dir and not args.files:
        parser.error("Provide at least one of --case, --input-dir, or --files.")

    corpus = ingest_corpus(case_path=args.case, input_dir=args.input_dir, files=args.files)
    write_json(args.out, corpus)
    audit = corpus["ingestion_audit"]
    print(
        json.dumps(
            {
                "status": "ok",
                "case_id": corpus["case_id"],
                "included_records": audit["included_records"],
                "excluded_records": audit["excluded_records"],
                "duplicates_merged": audit["duplicates_merged"],
                "warnings_count": len(audit["warnings"]),
                "out": str(args.out),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
