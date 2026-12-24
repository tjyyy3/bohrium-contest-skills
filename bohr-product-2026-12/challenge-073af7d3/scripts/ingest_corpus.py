#!/usr/bin/env python3
"""Multi-format literature corpus ingestor, normalizer, and provenance auditor.

Supports:
  - Harbor /input/case.json (flat or nested layouts, attached/referenced files under --input-dir)
  - Raw API JSON dumps: Crossref (message.items), OpenAlex (results + abstract_inverted_index),
    EuropePMC (resultList.result)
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
from typing import Any, Dict, List, Optional, Set, Tuple

sys.dont_write_bytecode = True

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
    reconstruct_openalex_abstract,
    resolve_observed_month,
    safe_float,
    safe_int,
    strip_markup,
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
    "results",
    "works",
    "materials",
    "attachments",
    "evidence_files",
)

NESTED_CONTAINER_KEYS = (
    "inputs",
    "input",
    "data",
    "corpus",
    "dataset",
    "bundle",
    "message",
    "resultList",
)

HARNESS_ROOT_SKIP_FILES = {
    "task.md",
    "readme.md",
    "config.json",
    "challenge.json",
    "rubric.md",
}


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
        pattern = re.compile(
            r"([A-Za-z0-9_\-]+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d{4}))",
            re.S,
        )
        for m in pattern.finditer(body):
            k = m.group(1).strip().lower()
            v = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
            v = " ".join((v or "").split())
            if k in ("journal", "booktitle"):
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
    title_line = 1
    for i, ln in enumerate(lines[:12], start=1):
        if ln.startswith("#"):
            title = ln.lstrip("#").strip()
            title_line = i
            break
        if len(ln) > 12 and not ln.lower().startswith(("abstract", "doi:", "http")):
            title = ln[:220]
            title_line = i
            break

    doi_match = re.search(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b", content[:4000])
    rec: Dict[str, Any] = {
        "record_id": path.stem,
        "title": title,
        "full_text": content,
        "abstract": "\n".join(lines[:25])[:2000],
        "_locator": f"{path.name}:L{title_line}",
        "source_file": path.name,
    }
    if doi_match:
        rec["doi"] = doi_match.group(0).rstrip(".,;)")
    if extraction_note:
        rec["_extraction_note"] = extraction_note
    return rec


def _extract_title_string(raw: Dict[str, Any]) -> str:
    """Handle scalar or Crossref list titles and OpenAlex display_name."""
    for key in ("title", "display_name", "paper_title", "article_title", "name"):
        val = raw.get(key)
        if not val:
            continue
        if isinstance(val, list):
            joined = " ".join(strip_markup(x) for x in val if x)
            if joined:
                return joined
        else:
            cleaned = strip_markup(val)
            if cleaned:
                return cleaned
    return ""


def _extract_venue_string(raw: Dict[str, Any]) -> str:
    """Resolve venue across standard, Crossref, OpenAlex, and EuropePMC schemas."""
    for key in ("venue", "journal", "journalTitle", "booktitle", "source"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, list) and val:
            return strip_markup(val[0])
    container = raw.get("container-title") or raw.get("short-container-title")
    if isinstance(container, list) and container:
        return strip_markup(container[0])
    if isinstance(container, str) and container.strip():
        return strip_markup(container)
    # OpenAlex primary_location / host_venue
    for loc_key in ("primary_location", "host_venue"):
        loc = raw.get(loc_key)
        if isinstance(loc, dict):
            src = loc.get("source") if isinstance(loc.get("source"), dict) else loc
            if isinstance(src, dict) and src.get("display_name"):
                return str(src["display_name"]).strip()
    return ""


def _extract_abstract_string(raw: Dict[str, Any]) -> str:
    """Resolve abstract across standard, JATS XML Crossref, EuropePMC, and OpenAlex inverted index."""
    for key in ("abstract", "abstractText", "summary", "description"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return strip_markup(val)
    if isinstance(raw.get("abstract_inverted_index"), dict):
        return reconstruct_openalex_abstract(raw["abstract_inverted_index"])
    return ""


def _extract_citations_int(raw: Dict[str, Any]) -> Optional[int]:
    """Resolve citation count across standard, Crossref, OpenAlex, and EuropePMC fields."""
    for key in (
        "citations",
        "citation_count",
        "cited_by",
        "cited_by_count",
        "is-referenced-by-count",
        "citedByCount",
    ):
        if raw.get(key) is not None and raw.get(key) != "":
            val = safe_int(raw.get(key))
            if val is not None:
                return val
    return None


def _extract_record_id(raw: Dict[str, Any], fallback_idx: int) -> str:
    """Resolve stable record_id across standard, Crossref, OpenAlex, and EuropePMC."""
    for key in ("record_id", "paper_id", "cite_key", "pmid", "pmcid", "id", "DOI", "doi"):
        val = raw.get(key)
        if val is not None and str(val).strip():
            s = str(val).strip()
            # Shorten OpenAlex URL IDs (https://openalex.org/W12345 -> W12345)
            m_oa = re.match(r"^https?://openalex\.org/([A-Za-z0-9]+)$", s)
            if m_oa:
                return m_oa.group(1)
            return s
    return f"rec_{fallback_idx:04d}"


def normalize_record(
    raw: Dict[str, Any],
    default_source_file: str,
    fallback_idx: int,
    input_root: Optional[Path] = None,
    ingested_file_paths: Optional[Set[Path]] = None,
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
            if ingested_file_paths is not None:
                ingested_file_paths.add(candidate.resolve())
            source_file = str(pval)
            suf = candidate.suffix.lower()
            if suf == ".pdf":
                attached_text, note = extract_pdf_text(candidate)
                extraction_note = note
                if not note.startswith("ok_"):
                    warnings.append(f"{note}:{candidate.name}")
            elif suf in (".md", ".txt", ".rst", ".tex"):
                try:
                    attached_text = read_text_utf8(candidate)
                    extraction_note = "ok_text_file"
                except OSError as exc:
                    warnings.append(f"file_read_error:{candidate.name}:{exc}")
            break

    title = _extract_title_string(rec)
    abstract = _extract_abstract_string(rec)
    full_text = str(rec.get("full_text") or rec.get("body") or rec.get("text") or attached_text or "").strip()
    findings = strip_markup(rec.get("findings") or rec.get("conclusions") or rec.get("key_claims") or "")
    limitations = strip_markup(rec.get("limitations") or rec.get("gaps") or rec.get("open_problems") or "")

    if not any([title, abstract, full_text, findings]):
        return None, [f"empty_or_unusable_record:{source_file}:idx_{fallback_idx}"]

    raw_text_for_year = " ".join([title, abstract[:500], full_text[:1000]])
    year, year_basis, date_candidates = parse_year_with_basis(rec, raw_text=raw_text_for_year)
    observed_month = resolve_observed_month(rec, year)

    rid = _extract_record_id(rec, fallback_idx)

    date_conflict_note = ""
    distinct_years = sorted(set(date_candidates.values()))
    if len(distinct_years) > 1:
        date_conflict_note = f"multiple_date_bases:{date_candidates}"
        warnings.append(f"date_basis_spread:{rid}:{date_candidates}")

    if year is None:
        warnings.append(f"missing_year:{source_file}:{title[:40] or fallback_idx}")

    citations = _extract_citations_int(rec)
    doi = normalize_doi(rec.get("doi") or rec.get("DOI"))
    authors = normalize_list_field(
        rec.get("authors") or rec.get("author") or rec.get("authorships") or rec.get("authorString")
    )

    keywords_raw: List[str] = []
    for kw_key in ("keywords", "topics", "tags", "subject", "keywordList", "concepts"):
        if rec.get(kw_key):
            keywords_raw.extend(normalize_list_field(rec.get(kw_key)))
    # Preserve order while deduplicating case-insensitively
    seen_kw: Set[str] = set()
    keywords: List[str] = []
    for kw in keywords_raw:
        low = kw.lower()
        if low not in seen_kw:
            seen_kw.add(low)
            keywords.append(kw)

    methods = normalize_list_field(rec.get("methods") or rec.get("methodology") or rec.get("techniques"))
    scales_or_objects = normalize_list_field(
        rec.get("scales") or rec.get("objects") or rec.get("regimes") or rec.get("domain_objects")
    )

    screening_status = str(rec.get("screening_status") or "included").strip().lower()
    exclusion_reason = str(rec.get("exclusion_reason") or "").strip()

    pub_types = rec.get("pubTypeList")
    src_type = rec.get("source_type") or rec.get("entry_type") or rec.get("type")
    if not src_type and isinstance(pub_types, dict):
        pt = pub_types.get("pubType")
        if isinstance(pt, list) and pt:
            src_type = str(pt[0])
    source_type_str = str(src_type or "unknown").strip()

    norm: Dict[str, Any] = {
        "record_id": rid,
        "title": title or f"Untitled ({rid})",
        "normalized_title": normalize_title(title),
        "doi": doi,
        "year": year,
        "year_basis": year_basis,
        "date_candidates": date_candidates,
        "date_conflict_note": date_conflict_note,
        "authors": authors,
        "venue": _extract_venue_string(rec),
        "source_type": source_type_str,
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
    if observed_month is not None:
        norm["observed_month"] = observed_month
    return norm, warnings


def _extract_json_records_recursive(
    data: Any,
    source_name: str,
    input_root: Optional[Path],
    ingested_file_paths: Set[Path],
    depth: int = 0,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Extract raw record dicts from flat, nested case.json, Crossref, OpenAlex, or EuropePMC JSON."""
    if depth > 4:
        return [], []
    raw_list: List[Dict[str, Any]] = []
    warnings: List[str] = []

    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                raw_list.append(item)
            elif isinstance(item, str) and input_root is not None:
                # Handle string file references such as "sources": ["paper1.pdf", "notes.md"]
                cand = Path(item)
                if not cand.is_absolute():
                    cand = input_root / cand
                if cand.exists() and cand.is_file():
                    res = cand.resolve()
                    if res not in ingested_file_paths:
                        ingested_file_paths.add(res)
                        sub_recs, _, sub_w = load_records_from_file(cand, input_root=input_root, ingested_file_paths=ingested_file_paths)
                        raw_list.extend(sub_recs)
                        warnings.extend(sub_w)
                else:
                    warnings.append(f"unresolved_file_reference:{source_name}:{item}")
        return raw_list, warnings

    if not isinstance(data, dict):
        return [], [f"unexpected_json_root_type:{source_name}"]

    # EuropePMC: {"resultList": {"result": [...]}}
    if isinstance(data.get("resultList"), dict) and isinstance(data["resultList"].get("result"), list):
        for item in data["resultList"]["result"]:
            if isinstance(item, dict):
                raw_list.append(item)
        return raw_list, warnings

    # Crossref: {"message": {"items": [...]}} or single work {"message": {"DOI": ...}}
    if isinstance(data.get("message"), dict):
        msg = data["message"]
        if isinstance(msg.get("items"), list):
            for item in msg["items"]:
                if isinstance(item, dict):
                    raw_list.append(item)
            return raw_list, warnings
        if any(k in msg for k in ("DOI", "title")):
            return [msg], warnings

    # Standard / OpenAlex / case.json list keys
    found_any_list = False
    for key in RECORD_LIST_KEYS:
        val = data.get(key)
        if isinstance(val, list):
            found_any_list = True
            sub_recs, sub_w = _extract_json_records_recursive(
                val, source_name, input_root, ingested_file_paths, depth=depth + 1
            )
            raw_list.extend(sub_recs)
            warnings.extend(sub_w)

    # Nested container dicts (e.g., {"inputs": {"records": [...]}} or {"corpus": {"papers": [...]}})
    for ckey in NESTED_CONTAINER_KEYS:
        cval = data.get(ckey)
        if isinstance(cval, dict) and ckey not in ("message", "resultList"):
            sub_recs, sub_w = _extract_json_records_recursive(
                cval, source_name, input_root, ingested_file_paths, depth=depth + 1
            )
            if sub_recs or sub_w:
                found_any_list = True
                raw_list.extend(sub_recs)
                warnings.extend(sub_w)

    if not found_any_list and not raw_list:
        if any(k in data for k in ("title", "display_name", "abstract", "abstract_inverted_index", "full_text")):
            raw_list = [data]

    return raw_list, warnings


def load_records_from_file(
    path: Path,
    input_root: Optional[Path] = None,
    ingested_file_paths: Optional[Set[Path]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[str]]:
    """Load raw records and optional case metadata from a single file."""
    suf = path.suffix.lower()
    meta: Dict[str, Any] = {}
    raw_list: List[Dict[str, Any]] = []
    warnings: List[str] = []
    seen_paths = ingested_file_paths if ingested_file_paths is not None else set()

    try:
        if suf == ".json":
            data = read_json(path)
            if isinstance(data, dict):
                skip_meta = set(RECORD_LIST_KEYS) | {"resultList", "message"}
                meta = {k: v for k, v in data.items() if k not in skip_meta}
                # Lift nested protocol/meta fields if top-level lacks them
                for nest_key in ("protocol", "meta", "metadata", "constraints"):
                    nest = data.get(nest_key)
                    if isinstance(nest, dict):
                        for mk in (
                            "research_question",
                            "search_scope",
                            "inclusion_rules",
                            "inclusion_criteria",
                            "exclusion_rules",
                            "exclusion_criteria",
                            "output_contract",
                            "topic_aliases",
                            "partial_final_year",
                            "cutoff_date",
                            "date_window",
                        ):
                            if mk in nest and mk not in meta:
                                meta[mk] = nest[mk]
            raw_list, w = _extract_json_records_recursive(
                data, path.name, input_root or path.parent, seen_paths
            )
            warnings.extend(w)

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
            if not note.startswith("ok_"):
                warnings.append(f"{note}:{path.name}")
            raw_list = [parse_text_or_markdown_doc(path, txt, note)]

    except Exception as exc:
        warnings.append(f"file_ingest_error:{path.name}:{type(exc).__name__}:{exc}")

    return raw_list, meta, warnings


def _merge_duplicate_fields(winner: Dict[str, Any], donor: Dict[str, Any]) -> None:
    """Merge complementary metadata from a deduplicated donor record into the kept record."""
    for field in ("keywords", "methods", "authors", "scales_or_objects"):
        w_vals = winner.get(field) or []
        d_vals = donor.get(field) or []
        if d_vals:
            seen = {str(x).lower() for x in w_vals}
            for x in d_vals:
                if str(x).lower() not in seen:
                    w_vals.append(x)
                    seen.add(str(x).lower())
            winner[field] = w_vals
    for text_field in ("abstract", "findings", "limitations", "full_text", "venue", "doi", "stance"):
        if not winner.get(text_field) and donor.get(text_field):
            winner[text_field] = donor[text_field]
    if winner.get("citations") is None and donor.get("citations") is not None:
        winner["citations"] = donor["citations"]
    if donor.get("is_pioneer_hint"):
        winner["is_pioneer_hint"] = True
    # Merge date candidates so preprint + published duplicates expose exact publication lag
    merged_dates = dict(winner.get("date_candidates") or {})
    for dk, dv in (donor.get("date_candidates") or {}).items():
        merged_dates.setdefault(dk, dv)
    winner["date_candidates"] = merged_dates
    if len(set(merged_dates.values())) > 1 and not winner.get("date_conflict_note"):
        winner["date_conflict_note"] = f"multiple_date_bases:{merged_dates}"


def deduplicate_records(records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deduplicate by DOI then normalized title, retaining richer metadata and audit trail."""
    kept: List[Dict[str, Any]] = []
    by_doi: Dict[str, int] = {}
    by_title: Dict[str, int] = {}
    dedup_log: List[Dict[str, Any]] = []

    def richness(r: Dict[str, Any]) -> Tuple[int, int, int, int]:
        return (
            1 if r.get("year") is not None else 0,
            1 if r.get("year_basis") == "published_year" else 0,
            len(r.get("full_text") or "") + len(r.get("abstract") or "") + len(r.get("findings") or ""),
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
                _merge_duplicate_fields(rec, existing)
                dedup_log.append({
                    "dropped_record_id": existing["record_id"],
                    "kept_record_id": rec["record_id"],
                    "match_on": match_on,
                    "reason": "kept_richer_metadata",
                })
                kept[dup_idx] = rec
            else:
                _merge_duplicate_fields(existing, rec)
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
    ingested_file_paths: Set[Path] = set()

    input_root = input_dir or (case_path.parent if case_path else None)

    if case_path and case_path.exists():
        ingested_file_paths.add(case_path.resolve())
        raw_list, meta, w = load_records_from_file(
            case_path, input_root=input_root, ingested_file_paths=ingested_file_paths
        )
        case_meta.update(meta)
        warnings.extend(w)
        scanned_files.append(str(case_path))
        for item in raw_list:
            src_label = str(item.get("source_file") or case_path.name)
            all_raw.append((item, src_label))

    # Normalize case-level records first so any referenced local files are registered in ingested_file_paths
    normalized: List[Dict[str, Any]] = []
    skipped_malformed = 0
    idx_counter = 0

    for raw_rec, src_name in all_raw:
        idx_counter += 1
        norm, w = normalize_record(
            raw_rec, src_name, idx_counter, input_root=input_root, ingested_file_paths=ingested_file_paths
        )
        warnings.extend(w)
        if norm is None:
            skipped_malformed += 1
        else:
            normalized.append(norm)

    extra_raw: List[Tuple[Dict[str, Any], str]] = []

    if input_dir and input_dir.exists():
        supported_ext = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".bib", ".ris", ".md", ".txt", ".pdf"}
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file():
                continue
            resolved = p.resolve()
            if resolved in ingested_file_paths:
                continue
            if p.parent == input_dir and p.name.lower() in HARNESS_ROOT_SKIP_FILES:
                if p.name.lower() == "task.md":
                    case_meta.setdefault("task_md_excerpt", read_text_utf8(p)[:3000])
                continue
            if p.suffix.lower() not in supported_ext:
                continue
            ingested_file_paths.add(resolved)
            raw_list, meta, w = load_records_from_file(
                p, input_root=input_dir, ingested_file_paths=ingested_file_paths
            )
            warnings.extend(w)
            scanned_files.append(str(p))
            for item in raw_list:
                extra_raw.append((item, p.name))

    if files:
        for p in files:
            if not p.exists():
                warnings.append(f"missing_input_file:{p}")
                continue
            resolved = p.resolve()
            if resolved in ingested_file_paths:
                continue
            ingested_file_paths.add(resolved)
            raw_list, meta, w = load_records_from_file(
                p, input_root=p.parent, ingested_file_paths=ingested_file_paths
            )
            if not case_meta and meta:
                case_meta.update(meta)
            warnings.extend(w)
            scanned_files.append(str(p))
            for item in raw_list:
                extra_raw.append((item, p.name))

    for raw_rec, src_name in extra_raw:
        idx_counter += 1
        norm, w = normalize_record(
            raw_rec, src_name, idx_counter, input_root=input_root, ingested_file_paths=ingested_file_paths
        )
        warnings.extend(w)
        if norm is None:
            skipped_malformed += 1
        else:
            normalized.append(norm)

    total_raw_seen = len(all_raw) + len(extra_raw)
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
            "raw_records_seen": total_raw_seen,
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
