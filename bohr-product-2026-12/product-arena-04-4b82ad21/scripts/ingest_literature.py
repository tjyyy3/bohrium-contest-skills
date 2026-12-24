"""Step 2: Ingest literature (BibTeX/RIS/JSON/CSV/MD/TeX/PDF/DOCX) and manuscript facts with strict provenance."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from common import (
    append_trace,
    dump_json,
    extract_document_text,
    load_json,
    normalize_ws,
)


def _clean_bib_val(val: str) -> str:
    val = val.strip()
    if (val.startswith("{") and val.endswith("}")) or (val.startswith('"') and val.endswith('"')):
        val = val[1:-1].strip()
    return normalize_ws(val.replace("{", "").replace("}", ""))


def parse_bibtex_entries(text: str, source_name: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse BibTeX entries safely, preserving line locators and flagging truncation."""
    entries: list[dict[str, Any]] = []
    warnings: list[str] = []
    lines = text.splitlines()
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i].strip()
        m = re.match(r"^@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,", line)
        if not m:
            i += 1
            continue
        entry_type = m.group(1).lower()
        cite_key = m.group(2).strip()
        start_line = i + 1
        depth = line.count("{") - line.count("}")
        chunk_lines = [lines[i]]
        j = i + 1
        while j < n and depth > 0:
            chunk_lines.append(lines[j])
            depth += lines[j].count("{") - lines[j].count("}")
            j += 1
        if depth > 0:
            warnings.append(f"[SOURCE_TRUNCATED] Unclosed BibTeX entry @{entry_type}{{{cite_key}}} at {source_name}#L{start_line}")
        end_line = j
        body = "\n".join(chunk_lines)

        fields: dict[str, str] = {}
        # Parse field = {value} or field = "value" or field = 2023
        field_pat = re.compile(r"([A-Za-z_][A-Za-z0-9_\-]*)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|\d{4})")
        for fm in field_pat.finditer(body):
            fields[fm.group(1).lower()] = _clean_bib_val(fm.group(2))

        authors_raw = fields.get("author") or fields.get("authors") or ""
        authors = [normalize_ws(a) for a in re.split(r"\s+and\s+|;", authors_raw) if normalize_ws(a)] if authors_raw else []
        year_str = fields.get("year") or ""
        year = int(year_str) if re.fullmatch(r"(?:19|20)\d{2}", year_str) else None
        venue = fields.get("journal") or fields.get("booktitle") or fields.get("venue") or fields.get("publisher") or ""
        title = fields.get("title") or ""
        doi = fields.get("doi") or fields.get("url") or ""

        entries.append(
            {
                "cite_key": cite_key,
                "entry_type": entry_type,
                "authors": authors,
                "year": year,
                "title": title,
                "venue": venue,
                "doi_or_url": doi,
                "abstract_or_notes": fields.get("abstract") or fields.get("note") or "",
                "method_route": fields.get("keywords") or fields.get("route") or "",
                "source_locator": f"{source_name}#L{start_line}-L{end_line}",
            }
        )
        i = j
    return entries, warnings


def parse_ris_entries(text: str, source_name: str) -> list[dict[str, Any]]:
    """Parse RIS bibliography entries."""
    entries: list[dict[str, Any]] = []
    cur: dict[str, Any] = {"authors": []}
    start_line = 1
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s*(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), normalize_ws(m.group(2))
        if tag == "TY":
            cur = {"authors": [], "entry_type": val.lower()}
            start_line = lineno
        elif tag in ("AU", "A1"):
            if val:
                cur["authors"].append(val)
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in ("PY", "Y1"):
            ym = re.search(r"(19|20)\d{2}", val)
            if ym:
                cur["year"] = int(ym.group(0))
        elif tag in ("JO", "JF", "T2", "JA"):
            cur.setdefault("venue", val)
        elif tag in ("DO", "UR"):
            cur.setdefault("doi_or_url", val)
        elif tag in ("AB", "N1"):
            cur["abstract_or_notes"] = (cur.get("abstract_or_notes", "") + " " + val).strip()
        elif tag == "ID":
            cur["cite_key"] = val
        elif tag == "ER":
            if cur.get("title") or cur.get("authors"):
                cur.setdefault("cite_key", f"ris_{len(entries) + 1}")
                cur.setdefault("year", None)
                cur.setdefault("title", "")
                cur.setdefault("venue", "")
                cur.setdefault("doi_or_url", "")
                cur["source_locator"] = f"{source_name}#L{start_line}-L{lineno}"
                entries.append(cur)
            cur = {"authors": []}
    return entries


def parse_structured_dict_ref(item: dict[str, Any], source_name: str, idx: int) -> dict[str, Any]:
    """Normalize a JSON/CSV reference object."""
    authors_raw = item.get("authors") or item.get("author") or []
    if isinstance(authors_raw, str):
        authors = [normalize_ws(a) for a in re.split(r";|\band\b|,", authors_raw) if normalize_ws(a)]
    elif isinstance(authors_raw, list):
        authors = [normalize_ws(str(a)) for a in authors_raw if normalize_ws(str(a))]
    else:
        authors = []
    year_val = item.get("year")
    year: int | None = None
    if isinstance(year_val, int) and 1900 <= year_val <= 2100:
        year = year_val
    elif isinstance(year_val, str) and re.search(r"(19|20)\d{2}", year_val):
        year = int(re.search(r"(19|20)\d{2}", year_val).group(0))  # type: ignore[union-attr]

    return {
        "cite_key": str(item.get("cite_key") or item.get("key") or item.get("id") or item.get("ref_id") or f"ref_{idx}"),
        "entry_type": str(item.get("entry_type") or "article"),
        "authors": authors,
        "year": year,
        "title": normalize_ws(str(item.get("title") or "")),
        "venue": normalize_ws(str(item.get("venue") or item.get("journal") or item.get("booktitle") or item.get("source") or "")),
        "doi_or_url": normalize_ws(str(item.get("doi") or item.get("url") or item.get("doi_or_url") or "")),
        "abstract_or_notes": normalize_ws(str(item.get("abstract") or item.get("summary") or item.get("conclusion") or item.get("core_conclusion") or "")),
        "problem_setting": normalize_ws(str(item.get("problem_setting") or "")),
        "method_route": normalize_ws(str(item.get("method_route") or item.get("route") or item.get("group") or "")),
        "data_and_eval_protocol": normalize_ws(str(item.get("data_and_eval_protocol") or item.get("eval_protocol") or "")),
        "applicability_conditions": normalize_ws(str(item.get("applicability_conditions") or item.get("conditions") or "")),
        "limitations": normalize_ws(str(item.get("limitations") or item.get("limitation") or "")),
        "role_tag": normalize_ws(str(item.get("role_tag") or item.get("coverage_role") or "")),
        "source_locator": str(item.get("source_locator") or f"{source_name}#item_{idx}"),
    }


def parse_text_references(text: str, source_name: str) -> list[dict[str, Any]]:
    """Parse LaTeX \\bibitem or Markdown numbered/bullet bibliography lines."""
    entries: list[dict[str, Any]] = []
    # 1. \bibitem{key} ...
    bib_pat = re.compile(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}\s*(.+?)(?=(?:\\bibitem|\\end\{thebibliography\}|$))", re.S)
    for idx, bm in enumerate(bib_pat.finditer(text), start=1):
        key = bm.group(1).strip()
        body = normalize_ws(bm.group(2))
        ym = re.search(r"\b((?:19|20)\d{2})\b", body)
        year = int(ym.group(1)) if ym else None
        entries.append(
            {
                "cite_key": key,
                "entry_type": "bibitem",
                "authors": [body.split(",")[0].strip()] if "," in body else [],
                "year": year,
                "title": body[:160],
                "venue": "",
                "doi_or_url": "",
                "abstract_or_notes": body,
                "source_locator": f"{source_name}#bibitem_{idx}",
            }
        )
    if entries:
        return entries

    # 2. Markdown / plain reference lines: e.g., [1] Author (2022). Title. Venue.
    in_ref_section = False
    for lineno, raw in enumerate(text.splitlines(), start=1):
        s = raw.strip()
        if re.match(r"^#{1,4}\s*(?:references|bibliography|参考文献|文献列表|literature)", s, re.I):
            in_ref_section = True
            continue
        if in_ref_section and re.match(r"^#{1,4}\s+", s):
            in_ref_section = False
        m = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s+(.+)$", s)
        if m and (in_ref_section or re.search(r"\b(19|20)\d{2}\b", s)):
            idx_num = m.group(1) or m.group(2)
            body = normalize_ws(m.group(3))
            if len(body) < 12:
                continue
            ym = re.search(r"\b((?:19|20)\d{2})\b", body)
            year = int(ym.group(1)) if ym else None
            parts = [p.strip() for p in re.split(r"\.\s+|；|。", body) if p.strip()]
            authors = [parts[0]] if parts else []
            title = parts[1] if len(parts) > 1 else body[:120]
            venue = parts[2] if len(parts) > 2 else ""
            entries.append(
                {
                    "cite_key": f"ref_{idx_num}",
                    "entry_type": "text_ref",
                    "authors": authors,
                    "year": year,
                    "title": title,
                    "venue": venue,
                    "doi_or_url": "",
                    "abstract_or_notes": body,
                    "source_locator": f"{source_name}#L{lineno}",
                }
            )
    return entries


def extract_manuscript_facts(texts_by_file: list[tuple[str, str]]) -> dict[str, Any]:
    """Extract candidate methods, figures/tables, quantitative claims, and draft sections."""
    figures_tables: list[dict[str, str]] = []
    seen_ft: set[str] = set()
    quantitative_metrics: list[dict[str, str]] = []
    method_components: list[dict[str, str]] = []
    contribution_notes: list[dict[str, str]] = []
    existing_draft_sections: dict[str, str] = {}

    fig_pat = re.compile(r"\b(?:Fig(?:ure)?s?\.?|Table|Tab\.?|Eq\.?)\s*\d+[a-zA-Z]?\b|图\s*\d+[a-zA-Z]?|表\s*\d+[a-zA-Z]?")
    num_pat = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:%|×|x|ms|s|Hz|nm|meV|kcal/mol|kJ/mol|GB|MB)|p\s*[<≤=]\s*0\.\d+)")

    for fname, txt in texts_by_file:
        lines = txt.splitlines()
        cur_heading = ""
        for lineno, raw in enumerate(lines, start=1):
            s = raw.strip()
            if not s:
                continue
            hm = re.match(r"^#{1,4}\s+(.+)$", s)
            if hm:
                cur_heading = hm.group(1).strip()
            for fm in fig_pat.finditer(s):
                label = normalize_ws(fm.group(0))
                if label not in seen_ft:
                    seen_ft.add(label)
                    figures_tables.append(
                        {
                            "evidence_id": f"EVID_{re.sub(r'[^A-Za-z0-9]+', '_', label).strip('_').upper()}",
                            "label": label,
                            "context": s[:220],
                            "source_locator": f"{fname}#L{lineno}",
                        }
                    )
            if num_pat.search(s) and len(quantitative_metrics) < 80:
                quantitative_metrics.append(
                    {
                        "evidence_id": f"METRIC_{len(quantitative_metrics) + 1:03d}",
                        "statement": s[:260],
                        "source_locator": f"{fname}#L{lineno}",
                    }
                )
            low_h = cur_heading.lower()
            if any(k in low_h for k in ("method", "approach", "architecture", "system", "方法", "模型", "设计")):
                if s.startswith(("-", "*", "•")) or re.match(r"^\d+\.", s):
                    method_components.append(
                        {
                            "evidence_id": f"METH_{len(method_components) + 1:03d}",
                            "statement": s.lstrip("-*•0123456789. ").strip(),
                            "source_locator": f"{fname}#L{lineno}",
                        }
                    )
            if any(k in low_h for k in ("contribution", "贡献", "创新")):
                if s.startswith(("-", "*", "•")) or re.match(r"^\d+\.", s):
                    contribution_notes.append(
                        {
                            "statement": s.lstrip("-*•0123456789. ").strip(),
                            "source_locator": f"{fname}#L{lineno}",
                        }
                    )

        # Capture existing draft sections if present
        sec_pat = re.compile(
            r"(?:^|\n)#{1,3}\s*(Introduction|Related\s+Work|Background|Contributions?|引言|研究背景|相关工作|研究空白|主要贡献)\s*\n(.*?)(?=\n#{1,3}\s+|\Z)",
            re.S | re.I,
        )
        for sm in sec_pat.finditer(txt):
            key = sm.group(1).strip().lower()
            body = sm.group(2).strip()
            if body:
                existing_draft_sections[key] = body

    return {
        "figures_tables": figures_tables,
        "quantitative_metrics": quantitative_metrics,
        "method_components": method_components,
        "contribution_notes": contribution_notes,
        "existing_draft_sections": existing_draft_sections,
    }


def ingest_case_materials(input_dir: Path, work_dir: Path) -> dict[str, Any]:
    """Ingest all reference sources and manuscript facts into /app/work."""
    work_dir.mkdir(parents=True, exist_ok=True)
    trace_path = work_dir / "trace.jsonl"
    insp_path = work_dir / "case_inspection.json"
    inspection = load_json(insp_path) if insp_path.exists() else {}
    case_path = input_dir / "case.json"
    case_data = load_json(case_path) if case_path.exists() else {}

    raw_refs: list[dict[str, Any]] = []
    warnings: list[str] = list(inspection.get("warnings") or [])
    manuscript_texts: list[tuple[str, str]] = []

    # 1. Embedded case.json references / notes
    embedded_refs = case_data.get("references") or case_data.get("literature") or case_data.get("papers") or []
    if isinstance(embedded_refs, list):
        for idx, item in enumerate(embedded_refs, start=1):
            if isinstance(item, dict):
                raw_refs.append(parse_structured_dict_ref(item, "case.json", idx))

    for note_key in ("manuscript_notes", "materials", "draft", "prompt"):
        val = case_data.get(note_key)
        if isinstance(val, str) and val.strip():
            manuscript_texts.append((f"case.json:{note_key}", val))

    # 2. Files in input_dir
    for finfo in inspection.get("files") or []:
        rel = finfo["relative_path"]
        p = Path(finfo["absolute_path"])
        role = finfo["role"]
        txt, corr, msg = extract_document_text(p)
        if msg and msg not in warnings:
            warnings.append(msg)
        if not txt.strip():
            continue

        if role == "bibtex" or "@article{" in txt.lower() or "@inproceedings{" in txt.lower():
            b_entries, b_warn = parse_bibtex_entries(txt, rel)
            raw_refs.extend(b_entries)
            warnings.extend(b_warn)
        if role == "ris" or (txt.lstrip().startswith("TY  -") and "ER  -" in txt):
            raw_refs.extend(parse_ris_entries(txt, rel))
        if role in ("json_bib", "json_material"):
            try:
                jdata = json.loads(txt)
                if isinstance(jdata, list):
                    for idx, item in enumerate(jdata, start=1):
                        if isinstance(item, dict):
                            raw_refs.append(parse_structured_dict_ref(item, rel, idx))
                elif isinstance(jdata, dict):
                    for rkey in ("references", "literature", "papers", "sources"):
                        if isinstance(jdata.get(rkey), list):
                            for idx, item in enumerate(jdata[rkey], start=1):
                                if isinstance(item, dict):
                                    raw_refs.append(parse_structured_dict_ref(item, rel, idx))
                    manuscript_texts.append((rel, json.dumps(jdata, ensure_ascii=False, indent=2)))
            except Exception as exc:
                warnings.append(f"[SOURCE_TRUNCATED] JSON parse error in {rel}: {exc}")
        elif role == "csv_table":
            try:
                reader = csv.DictReader(io.StringIO(txt))
                rows = list(reader)
                if rows and any(k in (reader.fieldnames or []) for k in ("title", "authors", "author", "ref_id", "cite_key")):
                    for idx, row in enumerate(rows, start=1):
                        raw_refs.append(parse_structured_dict_ref(row, rel, idx))
                manuscript_texts.append((rel, txt))
            except Exception as exc:
                warnings.append(f"[SOURCE_TRUNCATED] CSV parse error in {rel}: {exc}")
        else:
            parsed_txt_refs = parse_text_references(txt, rel)
            raw_refs.extend(parsed_txt_refs)
            manuscript_texts.append((rel, txt))

    # Deduplicate and normalize references
    dedup_refs: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for ref in raw_refs:
        norm_title = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (ref.get("title") or "").lower())
        dedup_sig = (ref.get("doi_or_url") or "").lower().strip() or f"{norm_title}_{ref.get('year')}"
        if dedup_sig and dedup_sig != "_None" and dedup_sig in seen_keys:
            existing = dedup_refs[seen_keys[dedup_sig]]
            ck = ref.get("cite_key")
            if ck and ck != existing["cite_key"] and ck not in existing["aliases"]:
                existing["aliases"].append(ck)
            continue

        ref_id = f"REF_{len(dedup_refs) + 1:03d}"
        missing_fields = []
        if not ref.get("authors"):
            missing_fields.append("authors")
        if not ref.get("year"):
            missing_fields.append("year")
        if not ref.get("venue"):
            missing_fields.append("venue")
        if not ref.get("title"):
            missing_fields.append("title")

        completeness = "complete" if not missing_fields else "partial"
        if missing_fields:
            warnings.append(f"[MISSING_METADATA] {ref_id} ({ref.get('cite_key')}) missing: {', '.join(missing_fields)}")

        record = {
            "ref_id": ref_id,
            "cite_key": ref.get("cite_key") or ref_id.lower(),
            "aliases": [],
            "authors": ref.get("authors") or [],
            "year": ref.get("year"),
            "title": ref.get("title") or "",
            "venue": ref.get("venue") or "",
            "doi_or_url": ref.get("doi_or_url") or "",
            "abstract_or_notes": ref.get("abstract_or_notes") or "",
            "problem_setting": ref.get("problem_setting") or "",
            "method_route": ref.get("method_route") or "",
            "data_and_eval_protocol": ref.get("data_and_eval_protocol") or "",
            "applicability_conditions": ref.get("applicability_conditions") or "",
            "limitations": ref.get("limitations") or "",
            "role_tag": ref.get("role_tag") or "",
            "metadata_completeness": completeness,
            "missing_metadata_fields": missing_fields,
            "source_locator": ref.get("source_locator") or "unknown",
        }
        if dedup_sig and dedup_sig != "_None":
            seen_keys[dedup_sig] = len(dedup_refs)
        dedup_refs.append(record)

    empty_lit = len(dedup_refs) == 0
    if empty_lit:
        warnings.append("[EMPTY_LITERATURE_BASE] No reference records found in input materials")

    facts = extract_manuscript_facts(manuscript_texts)
    facts["case_id"] = inspection.get("case_id", "unknown_case")
    facts["manuscript_sources"] = [name for name, _ in manuscript_texts]
    facts["warnings"] = warnings

    catalog = {
        "case_id": inspection.get("case_id", "unknown_case"),
        "reference_count": len(dedup_refs),
        "empty_literature_base": empty_lit,
        "references": dedup_refs,
        "warnings": warnings,
    }

    cat_path = work_dir / "literature_catalog.json"
    facts_path = work_dir / "manuscript_facts.json"
    dump_json(cat_path, catalog)
    dump_json(facts_path, facts)

    append_trace(
        trace_path,
        "ingest",
        "ingest_literature_and_facts",
        {"input_dir": str(input_dir)},
        "ok" if not empty_lit else "cannot_determine",
        f"Ingested {len(dedup_refs)} unique references, {len(facts['figures_tables'])} figure/table anchors, {len(facts['method_components'])} method items.",
        artifacts=[str(cat_path), str(facts_path)],
    )
    return {"catalog": catalog, "facts": facts}


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest references and manuscript facts with provenance.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--work-dir", required=True)
    args = parser.parse_args()

    res = ingest_case_materials(Path(args.input_dir), Path(args.work_dir))
    print(
        json.dumps(
            {
                "reference_count": res["catalog"]["reference_count"],
                "empty_literature_base": res["catalog"]["empty_literature_base"],
                "figures_tables": len(res["facts"]["figures_tables"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
