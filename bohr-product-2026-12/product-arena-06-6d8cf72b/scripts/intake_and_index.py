#!/usr/bin/env python3
"""Command 1: Schema-agnostic case intake, PDF/text/DOCX extraction, section indexing, and anomaly pre-audit."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    TEXT_SOURCE_EXTS,
    dump_json_strict,
    extract_output_contract,
    extract_pdf_pages,
    load_json_strict,
    read_text_safe,
    sha256_file,
)

_SECTION_KNOWN_RE = re.compile(
    r"^(?:abstract|introduction|background|related\s+work|preliminaries|methods?|methodology|"
    r"materials?\s+and\s+methods?|experimental\s+setup|experiments?|results?|findings|"
    r"discussion|limitations?|conclusion[s]?|acknowledg[e]?ments?|references|appendix|"
    r"摘要|引言|研究背景|相关工作|研究方法|方法|实验(?:设置|设计|结果)?|结果(?:与分析)?|讨论|局限性|结论|参考文献|附录)$",
    re.IGNORECASE,
)
_SECTION_NUM_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+){0,3}|[IVXLCDM]{1,5})[.)]?\s+[A-Za-z\u4e00-\u9fff][^\n]{1,90}|第[一二三四五六七八九十百0-9]+[章节部分]\s*[^\n]{1,60})$"
)
_MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*$")
_TEX_SECTION_RE = re.compile(r"\\(?:section|subsection|subsubsection)\*?\{([^}]+)\}")

_VISUAL_REF_RE = re.compile(
    r"\b(Fig(?:ure)?\.?\s*\d+[A-Za-z]?|Table\s*\d+[A-Za-z]?|Eq(?:uation)?\.?\s*\(?\d+\)?)"
    r"|(图\s*\d+[A-Za-z]?|表\s*\d+[A-Za-z]?|公式\s*[（(]?\d+[)）]?)",
    re.IGNORECASE,
)
_ACRONYM_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9\-/ ]{3,65})\s*\(([A-Z][A-Z0-9\-]{1,10})\)")
_CN_ACRONYM_RE = re.compile(r"([\u4e00-\u9fff]{2,20})\s*[（(]([A-Z][A-Z0-9\-]{1,10})[)）]")

_CONDITION_LIMIT_RE = re.compile(
    r"\b(assuming|assumption|provided\s+that|under\s+the\s+condition|only\s+when|only\s+if|"
    r"restricted\s+to|valid\s+for|boundary|limitation[s]?|caveat[s]?|fail[s]?|degrade[s]?|"
    r"not\s+reported|unreported|however|sample\s+size|p\s*[<=>]\s*0\.\d+|95%\s*ci|"
    r"at\s+\d+(?:\.\d+)?\s*(?:°C|℃|K|M|mM|pH))\b"
    r"|(?:前提|假设|适用条件|适用范围|仅适用于|局限|不足|退化|失效|未报告|边界条件|样本量)",
    re.IGNORECASE,
)


def _extract_docx_text(path: Path) -> tuple[str | None, str | None]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return None, "malformed_docx"
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs: list[str] = []
        for p in root.iter():
            if p.tag.endswith("}p"):
                texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
        return "\n".join(paragraphs), None
    except (zipfile.BadZipFile, ET.ParseError, OSError):
        return None, "malformed_docx"


def _collect_referenced_paths(obj: Any, out: list[str]) -> None:
    if isinstance(obj, str):
        s = obj.strip()
        if not s or s.startswith(("http://", "https://", "ftp://", "mailto:", "/app/output")):
            return
        if len(s) < 240 and not any(c in s for c in ("\n", "\r", "\t")):
            ext = Path(s).suffix.lower()
            if ext in (TEXT_SOURCE_EXTS | {".pdf", ".docx", ".xlsx", ".pptx"}):
                if s not in out:
                    out.append(s)
    elif isinstance(obj, list):
        for item in obj:
            _collect_referenced_paths(item, out)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"output_contract", "expected_files", "expected_artifacts", "expected_output_files", "deliverables"}:
                continue
            _collect_referenced_paths(v, out)


def _detect_sections_in_pages(
    rel_name: str, pages: list[str], is_paged: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, set[str]]]:
    sections: list[dict[str, Any]] = []
    visuals: list[dict[str, Any]] = []
    cues: list[dict[str, Any]] = []
    acronyms: dict[str, set[str]] = {}

    current_sec: dict[str, Any] | None = None
    sec_order = 0

    for page_idx, page_text in enumerate(pages, start=1):
        lines = page_text.splitlines()
        for line_idx, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue

            # Detect heading
            heading_title: str | None = None
            m_md = _MD_HEADING_RE.match(raw_line)
            m_tex = _TEX_SECTION_RE.search(stripped)
            if m_md:
                heading_title = m_md.group(2).strip()
            elif m_tex:
                heading_title = m_tex.group(1).strip()
            elif len(stripped) <= 95 and not stripped.endswith((".", "。", ";", "；", ",", "，")):
                if _SECTION_KNOWN_RE.match(stripped) or _SECTION_NUM_RE.match(stripped):
                    # Avoid false headings on pure reference/table lines
                    if not re.match(r"^\d+\s+\d+", stripped):
                        heading_title = stripped

            if heading_title:
                if current_sec is not None:
                    sections.append(current_sec)
                sec_order += 1
                current_sec = {
                    "section_order": sec_order,
                    "file": rel_name,
                    "title": heading_title,
                    "page_start": page_idx if is_paged else None,
                    "page_end": page_idx if is_paged else None,
                    "line_start": line_idx,
                    "line_end": line_idx,
                    "line_count": 1,
                    "preview": stripped[:180],
                }
            elif current_sec is not None:
                current_sec["page_end"] = page_idx if is_paged else None
                current_sec["line_end"] = line_idx
                current_sec["line_count"] += 1

            # Visuals & Equations
            for vm in _VISUAL_REF_RE.finditer(stripped):
                label = (vm.group(1) or vm.group(2) or "").strip()
                if label:
                    visuals.append({
                        "file": rel_name,
                        "page": page_idx if is_paged else None,
                        "line": line_idx,
                        "label": re.sub(r"\s+", " ", label),
                        "context": stripped[:180],
                    })

            # Acronyms
            for am in _ACRONYM_RE.finditer(stripped):
                exp = re.sub(r"\s+", " ", am.group(1).strip())
                abbr = am.group(2).strip()
                if len(exp.split()) >= 2:
                    acronyms.setdefault(abbr, set()).add(exp)
            for cam in _CN_ACRONYM_RE.finditer(stripped):
                exp = cam.group(1).strip()
                abbr = cam.group(2).strip()
                acronyms.setdefault(abbr, set()).add(exp)

            # Conditions & Limitations cues
            if _CONDITION_LIMIT_RE.search(stripped) and len(cues) < 80:
                cues.append({
                    "file": rel_name,
                    "page": page_idx if is_paged else None,
                    "line": line_idx,
                    "anchor": f"{rel_name}#p{page_idx}:L{line_idx}" if is_paged else f"{rel_name}:L{line_idx}",
                    "snippet": stripped[:220],
                })

    if current_sec is not None:
        sections.append(current_sec)

    return sections, visuals, cues, acronyms


def _write_extracted_text(
    out_path: Path, rel_name: str, pages: list[str], is_paged: bool
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rendered_lines: list[str] = []
    page_line_counts: dict[str, int] = {}
    total_lines = 0
    total_pages = len(pages)

    for page_idx, page_text in enumerate(pages, start=1):
        lines = page_text.splitlines()
        page_line_counts[str(page_idx)] = len(lines)
        total_lines += len(lines)
        if is_paged:
            rendered_lines.append(f"=== SOURCE: {rel_name} | PAGE {page_idx} / {total_pages} ===")
            for line_idx, ln in enumerate(lines, start=1):
                rendered_lines.append(f"[p{page_idx}:L{line_idx}] {ln}")
        else:
            rendered_lines.append(f"=== SOURCE: {rel_name} | LINES 1..{len(lines)} ===")
            for line_idx, ln in enumerate(lines, start=1):
                rendered_lines.append(f"[L{line_idx}] {ln}")

    out_path.write_text("\n".join(rendered_lines) + "\n", encoding="utf-8")
    return {
        "total_pages": total_pages if is_paged else None,
        "total_lines": total_lines,
        "page_line_counts": page_line_counts,
        "extracted_txt": str(out_path),
    }


def run_intake(input_dir: Path, work_dir: Path, max_ocr_pages: int = 8) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    extracted_dir = work_dir / "extracted_sources"
    extracted_dir.mkdir(parents=True, exist_ok=True)

    anomalies: list[dict[str, Any]] = []
    metadata_warnings: list[str] = []

    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case_obj: dict[str, Any] = {}
    task_text = ""

    if case_path.exists():
        try:
            loaded = load_json_strict(case_path)
            if isinstance(loaded, dict):
                case_obj = loaded
            else:
                anomalies.append({"code": "case_json_not_object", "file": "case.json", "severity": "high"})
        except Exception as exc:
            anomalies.append({"code": "case_json_corrupt", "file": "case.json", "detail": str(exc), "severity": "high"})
    else:
        anomalies.append({"code": "case_json_missing", "file": "case.json", "severity": "medium"})

    if task_path.exists():
        t_txt, _, t_err, _ = read_text_safe(task_path)
        if t_txt is not None:
            task_text = t_txt
        elif t_err:
            anomalies.append({"code": t_err, "file": "task.md", "severity": "medium"})

    # Isolate misleading domain/topic tags in case.json
    for tag_key in ("domain", "disc", "topic", "tags", "meta", "subject"):
        if tag_key in case_obj and case_obj[tag_key]:
            metadata_warnings.append(
                f"Metadata key '{tag_key}' is descriptive only; verify all facts strictly against actual files."
            )

    contract_plan = extract_output_contract(case_obj, task_text)
    dump_json_strict(work_dir / "contract_plan.json", contract_plan)

    # Check referenced input paths
    referenced: list[str] = []
    _collect_referenced_paths(case_obj, referenced)
    for ref in referenced:
        norm = ref.replace("\\", "/")
        if norm.startswith("/input/"):
            cand = input_dir / norm[len("/input/"):]
        elif "/input/" in norm:
            cand = input_dir / norm.split("/input/", 1)[1]
        else:
            cand = Path(ref)
            if not cand.is_absolute():
                cand = input_dir / ref
        if not cand.exists():
            anomalies.append({"code": "missing_material", "file": ref, "severity": "high"})

    # Inventory all files under input_dir
    files_inventory: list[dict[str, Any]] = []
    source_index: dict[str, dict[str, Any]] = {}
    all_sections: list[dict[str, Any]] = []
    all_visuals: list[dict[str, Any]] = []
    all_cues: list[dict[str, Any]] = []
    merged_acronyms: dict[str, set[str]] = {}
    readable_primary_count = 0

    all_paths = sorted(p for p in input_dir.rglob("*") if p.is_file()) if input_dir.exists() else []
    for path in all_paths:
        rel = path.relative_to(input_dir).as_posix()
        ext = path.suffix.lower()
        size_bytes = path.stat().st_size
        digest = sha256_file(path)

        role = "task_spec" if rel in ("case.json", "task.md") else "source_material"
        rec: dict[str, Any] = {
            "file": rel,
            "ext": ext,
            "size_bytes": size_bytes,
            "sha256": digest,
            "role": role,
            "readable": False,
            "extraction_method": "none",
        }

        if size_bytes == 0:
            rec["error"] = "empty_file"
            anomalies.append({"code": "empty_file", "file": rel, "severity": "high" if role == "source_material" else "medium"})
            files_inventory.append(rec)
            continue

        if ext == ".pdf":
            pdf_res = extract_pdf_pages(path, max_ocr_pages=max_ocr_pages)
            rec["extraction_method"] = pdf_res["method"]
            rec["has_image_objects"] = pdf_res["has_image_objects"]
            if pdf_res["encrypted_or_restricted"]:
                rec["error"] = "encrypted_or_restricted"
                anomalies.append({"code": "encrypted_or_restricted", "file": rel, "severity": "high"})
            elif pdf_res["error"] == "malformed_pdf":
                rec["error"] = "malformed_pdf"
                anomalies.append({"code": "malformed_pdf", "file": rel, "severity": "high"})
            elif pdf_res["needs_ocr"] and not pdf_res["pages"]:
                rec["error"] = "ocr_required"
                anomalies.append({"code": "ocr_required", "file": rel, "severity": "high"})
            elif pdf_res["pages"]:
                rec["readable"] = True
                if role == "source_material":
                    readable_primary_count += 1
                if pdf_res["ocr_confidence_warning"]:
                    anomalies.append({"code": "ocr_confidence_warning", "file": rel, "severity": "medium"})
                if pdf_res["two_column_order_risk"]:
                    anomalies.append({"code": "two_column_order_risk", "file": rel, "severity": "medium"})

                safe_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", rel) + ".txt"
                meta = _write_extracted_text(extracted_dir / safe_name, rel, pdf_res["pages"], is_paged=True)
                rec.update({k: v for k, v in meta.items() if k != "extracted_txt"})
                rec["extracted_txt"] = f"extracted_sources/{safe_name}"
                source_index[rel] = {
                    "is_paged": True,
                    "total_pages": meta["total_pages"],
                    "total_lines": meta["total_lines"],
                    "page_line_counts": meta["page_line_counts"],
                    "extracted_txt": str(extracted_dir / safe_name),
                    "raw_path": str(path),
                }
                secs, vis, cues, acrs = _detect_sections_in_pages(rel, pdf_res["pages"], is_paged=True)
                all_sections.extend(secs)
                all_visuals.extend(vis)
                all_cues.extend(cues)
                for k, v in acrs.items():
                    merged_acronyms.setdefault(k, set()).update(v)
                if pdf_res["has_image_objects"] or vis:
                    if not any(v["label"].lower().startswith(("fig", "table", "图", "表")) for v in vis) and pdf_res["has_image_objects"]:
                        anomalies.append({"code": "missing_visual_elements", "file": rel, "detail": "PDF contains image objects without detected captions/text.", "severity": "medium"})
                if meta["total_lines"] > 600 or sum(len(p) for p in pdf_res["pages"]) > 45000:
                    anomalies.append({"code": "ultra_long_paper", "file": rel, "total_lines": meta["total_lines"], "severity": "low"})

        elif ext == ".docx":
            d_txt, d_err = _extract_docx_text(path)
            if d_err or d_txt is None:
                rec["error"] = d_err or "malformed_docx"
                anomalies.append({"code": rec["error"], "file": rel, "severity": "high"})
            else:
                rec["readable"] = True
                rec["extraction_method"] = "stdlib_docx_xml"
                if role == "source_material":
                    readable_primary_count += 1
                safe_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", rel) + ".txt"
                meta = _write_extracted_text(extracted_dir / safe_name, rel, [d_txt], is_paged=False)
                rec.update({k: v for k, v in meta.items() if k != "extracted_txt"})
                rec["extracted_txt"] = f"extracted_sources/{safe_name}"
                source_index[rel] = {
                    "is_paged": False,
                    "total_pages": None,
                    "total_lines": meta["total_lines"],
                    "page_line_counts": meta["page_line_counts"],
                    "extracted_txt": str(extracted_dir / safe_name),
                    "raw_path": str(path),
                }
                secs, vis, cues, acrs = _detect_sections_in_pages(rel, [d_txt], is_paged=False)
                all_sections.extend(secs)
                all_visuals.extend(vis)
                all_cues.extend(cues)
                for k, v in acrs.items():
                    merged_acronyms.setdefault(k, set()).update(v)

        elif ext in TEXT_SOURCE_EXTS or ext == "":
            txt, enc, err, trunc = read_text_safe(path)
            if err or txt is None:
                rec["error"] = err or "read_error"
                anomalies.append({"code": rec["error"], "file": rel, "severity": "high" if role == "source_material" else "medium"})
            else:
                rec["readable"] = True
                rec["extraction_method"] = f"text_{enc}"
                rec["truncated"] = trunc
                lines = txt.splitlines()
                rec["total_lines"] = len(lines)
                if role == "source_material":
                    readable_primary_count += 1
                safe_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", rel) + ".txt"
                if role == "source_material":
                    meta = _write_extracted_text(extracted_dir / safe_name, rel, [txt], is_paged=False)
                    rec["extracted_txt"] = f"extracted_sources/{safe_name}"
                source_index[rel] = {
                    "is_paged": False,
                    "total_pages": None,
                    "total_lines": len(lines),
                    "page_line_counts": {"1": len(lines)},
                    "extracted_txt": str(extracted_dir / safe_name) if role == "source_material" else str(path),
                    "raw_path": str(path),
                }
                if role == "source_material":
                    secs, vis, cues, acrs = _detect_sections_in_pages(rel, [txt], is_paged=False)
                    all_sections.extend(secs)
                    all_visuals.extend(vis)
                    all_cues.extend(cues)
                    for k, v in acrs.items():
                        merged_acronyms.setdefault(k, set()).update(v)
                    if len(lines) > 600 or len(txt) > 45000:
                        anomalies.append({"code": "ultra_long_paper", "file": rel, "total_lines": len(lines), "severity": "low"})
        else:
            rec["error"] = "unsupported_or_binary_format"
            anomalies.append({"code": "unsupported_or_binary_format", "file": rel, "severity": "medium"})

        files_inventory.append(rec)

    if readable_primary_count == 0:
        anomalies.append({
            "code": "no_readable_primary_source",
            "file": "(input_dir)",
            "severity": "high",
            "detail": "Zero readable primary source files found; final status cannot be 'completed'.",
        })

    # Detect acronym/term conflicts
    glossary_candidates: list[dict[str, Any]] = []
    term_conflicts: list[dict[str, Any]] = []
    for abbr, exps in sorted(merged_acronyms.items()):
        exp_list = sorted(exps)
        glossary_candidates.append({"acronym": abbr, "expansions": exp_list})
        if len(exp_list) > 1:
            term_conflicts.append({"acronym": abbr, "expansions": exp_list})

    # Build section_chunks.json
    section_chunks_obj = {
        "case_id": contract_plan["case_id"],
        "total_sections": len(all_sections),
        "sections": all_sections,
        "visual_and_equation_refs": all_visuals[:120],
        "condition_and_limitation_cues": all_cues[:80],
    }
    dump_json_strict(work_dir / "section_chunks.json", section_chunks_obj)

    manifest = {
        "case_id": contract_plan["case_id"],
        "input_dir": str(input_dir),
        "work_dir": str(work_dir),
        "readable_primary_count": readable_primary_count,
        "anomalies": anomalies,
        "metadata_warnings": metadata_warnings,
        "files": files_inventory,
        "source_index": source_index,
        "glossary_candidates": glossary_candidates,
        "term_conflicts": term_conflicts,
    }
    dump_json_strict(work_dir / "intake_manifest.json", manifest)

    # Build source_index.md
    md_lines: list[str] = [
        f"# Source Reading Index — `{contract_plan['case_id']}`",
        "",
        "## 1. Anomalies & Reading Boundaries",
    ]
    if anomalies:
        for a in anomalies:
            md_lines.append(f"- **[{a['severity'].upper()}] `{a['code']}`** on `{a['file']}`" + (f" — {a.get('detail')}" if a.get("detail") else ""))
    else:
        md_lines.append("- None detected.")

    if metadata_warnings:
        md_lines.append("")
        md_lines.append("## 2. Metadata Isolation Warnings")
        for w in metadata_warnings:
            md_lines.append(f"- {w}")

    md_lines.extend([
        "",
        "## 3. Dynamic Output Contract",
        f"- **Required JSON keys**: `{', '.join(contract_plan['required_fields'])}`",
        f"- **Expected deliverable files**: `{', '.join(contract_plan['expected_output_files']) or 'default (structured_notes.md, paper_card.json, knowledge_units.csv)'}`",
        "",
        "## 4. Extracted Sources & Coordinates",
    ])
    for rel, info in source_index.items():
        if info["is_paged"]:
            md_lines.append(f"- `{rel}` -> `{info['extracted_txt']}` ({info['total_pages']} pages, {info['total_lines']} lines)")
        else:
            md_lines.append(f"- `{rel}` -> `{info['extracted_txt']}` ({info['total_lines']} lines)")

    md_lines.extend(["", "## 5. Detected Section Skeleton (Paper Order)"])
    if all_sections:
        for s in all_sections[:60]:
            loc = f"p{s['page_start']}..p{s['page_end']} L{s['line_start']}-L{s['line_end']}" if s["page_start"] else f"L{s['line_start']}-L{s['line_end']}"
            md_lines.append(f"- [{s['section_order']}] **{s['title']}** (`{s['file']}` {loc}, {s['line_count']} lines)")
    else:
        md_lines.append("- No explicit numbered/Markdown headings detected; read extracted source sequentially.")

    if term_conflicts:
        md_lines.extend(["", "## 6. Potential Acronym/Term Conflicts"])
        for tc in term_conflicts:
            md_lines.append(f"- `{tc['acronym']}` -> {', '.join(tc['expansions'])}")

    if all_visuals:
        md_lines.extend(["", "## 7. Visual & Equation References (Sample)"])
        for v in all_visuals[:25]:
            loc = f"{v['file']}#p{v['page']}:L{v['line']}" if v["page"] else f"{v['file']}:L{v['line']}"
            md_lines.append(f"- `{v['label']}` at `[src: {loc}]`: {v['context']}")

    (work_dir / "source_index.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Build result_skeleton.json
    skeleton: dict[str, Any] = {
        "case_id": contract_plan["case_id"],
        "status": "partial",
        "deliverables": [],
        "section_summaries": [],
        "paper_card": {
            "research_question": "",
            "data_and_scope": "",
            "method_and_conditions": "",
            "main_findings": "",
            "limitations_and_boundaries": "",
            "unreported_items": [],
        },
        "knowledge_units": [],
        "unreported_items": [],
        "conflicts": [],
        "uncertainty": {
            "needs_human_review": [],
            "extraction_warnings": [a["code"] + ":" + a["file"] for a in anomalies],
            "missing_visual_elements": [],
        },
        "change_records": [],
    }
    for req_field in contract_plan["required_fields"]:
        if req_field not in skeleton:
            spec = contract_plan["field_specs"].get(req_field)
            spec_str = str(spec.get("type") if isinstance(spec, dict) else spec).lower()
            if "array" in spec_str or "list" in spec_str:
                skeleton[req_field] = []
            elif "object" in spec_str or "dict" in spec_str:
                skeleton[req_field] = {}
            else:
                skeleton[req_field] = ""

    dump_json_strict(work_dir / "result_skeleton.json", skeleton)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Intake and index research reading materials.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"))
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    parser.add_argument("--max-ocr-pages", type=int, default=8)
    args = parser.parse_args()

    manifest = run_intake(args.input_dir, args.work_dir, max_ocr_pages=args.max_ocr_pages)
    print(json.dumps({
        "case_id": manifest["case_id"],
        "readable_primary_count": manifest["readable_primary_count"],
        "anomaly_count": len(manifest["anomalies"]),
        "source_index_md": str(args.work_dir / "source_index.md"),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
