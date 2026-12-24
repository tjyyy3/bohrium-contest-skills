#!/usr/bin/env python3
"""Deterministic PPTX, layout, evidence-grounding, and Harbor contract validator."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET

from common import (
    PLACEHOLDER_PATTERNS,
    ensure_finite,
    estimate_textbox_height_pt,
    extract_fig_table_refs,
    extract_significant_numbers,
    normalize_space,
    read_json,
    write_json,
)
from ooxml_pptx import inspect_pptx


def _tokenize_for_similarity(text: str) -> Set[str]:
    low = (text or "").lower()
    words = set(re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", low))
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", low)
    for run in cjk_runs:
        if len(run) == 1:
            words.add(run)
        else:
            for i in range(len(run) - 1):
                words.add(run[i:i + 2])
    return words


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _load_extracted_pages(work_dir: Path) -> Dict[str, Dict[int, str]]:
    """Map source relpath/stem -> {page_num: raw_page_text}."""
    pages_map: Dict[str, Dict[int, str]] = {}
    ext_dir = work_dir / "extracted_sources"
    if not ext_dir.exists():
        return pages_map
    for txt_file in sorted(ext_dir.glob("*.txt")):
        cur_src = txt_file.stem
        cur_page = 1
        buf: List[str] = []
        for raw_line in txt_file.read_text(encoding="utf-8", errors="replace").splitlines():
            hdr = re.match(r"^=== SOURCE:\s*(.+?)\s*\|\s*PAGE\s*(\d+)\s*/\s*\d+\s*===$", raw_line)
            if hdr:
                if buf:
                    pages_map.setdefault(cur_src, {})[cur_page] = "\n".join(buf)
                    buf = []
                cur_src = hdr.group(1).strip()
                cur_page = int(hdr.group(2))
            else:
                cleaned = re.sub(r"^\[p\d+:L\d+\]\s*", "", raw_line)
                buf.append(cleaned)
        if buf:
            pages_map.setdefault(cur_src, {})[cur_page] = "\n".join(buf)
    return pages_map


def _resolve_source_pages(source_name: str, pages_map: Dict[str, Dict[int, str]]) -> Optional[Dict[int, str]]:
    if source_name in pages_map:
        return pages_map[source_name]
    base = Path(source_name).name
    for k, v in pages_map.items():
        if Path(k).name == base or Path(k).stem == Path(source_name).stem:
            return v
    return None


def _base_fig_id(fid: str) -> str:
    return re.sub(r"[a-z]+$", "", fid.lower())


def audit_and_validate(
    input_dir: Path,
    work_dir: Path,
    output_dir: Path,
    strict: bool = True,
) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []

    def add_finding(severity: str, code: str, message: str, slide: Optional[int] = None) -> None:
        findings.append({
            "severity": severity,
            "code": code,
            "slide": slide,
            "message": message,
        })

    contract_plan = read_json(work_dir / "contract_plan.json") if (work_dir / "contract_plan.json").exists() else {"case_id": "unknown", "required_fields": [], "required_files": [], "constraints": {}, "output_pptx_name": "presentation.pptx"}
    intake_manifest = read_json(work_dir / "intake_manifest.json") if (work_dir / "intake_manifest.json").exists() else {"sources": [], "anomalies": []}
    paper_struct = read_json(work_dir / "paper_structure.json") if (work_dir / "paper_structure.json").exists() else {"figures": [], "tables": [], "sections": []}
    deck_plan = read_json(work_dir / "deck_plan.json") if (work_dir / "deck_plan.json").exists() else {}
    build_report = read_json(work_dir / "build_report.json") if (work_dir / "build_report.json").exists() else {}

    result_path = output_dir / "result.json"
    if not result_path.exists():
        add_finding("CRITICAL", "MISSING_RESULT_JSON", f"Missing required file: {result_path}")
        result_obj: Dict[str, Any] = {}
    else:
        try:
            result_obj = read_json(result_path)
            ensure_finite(result_obj, "result.json")
        except Exception as exc:
            add_finding("CRITICAL", "INVALID_RESULT_JSON", f"Failed finite JSON validation: {exc}")
            result_obj = {}

    # 1. Check contract_plan fields and files
    if result_obj:
        if str(result_obj.get("case_id", "")) != str(contract_plan.get("case_id", "")):
            add_finding("CRITICAL", "CASE_ID_MISMATCH", f"result.case_id={result_obj.get('case_id')} != expected {contract_plan.get('case_id')}")
        for rf in contract_plan.get("required_fields", []):
            if rf not in result_obj:
                add_finding("CRITICAL", "MISSING_CONTRACT_FIELD", f"Missing output_contract field '{rf}' in result.json")

    pptx_name = (deck_plan.get("deck_meta", {}) or {}).get("output_pptx_name") or contract_plan.get("output_pptx_name") or "presentation.pptx"
    pptx_path = output_dir / pptx_name
    if not pptx_path.exists():
        # Fallback if a different .pptx exists when pptx_name wasn't matched
        cands = list(output_dir.glob("*.pptx"))
        if cands and not contract_plan.get("required_files"):
            pptx_path = cands[0]
        else:
            add_finding("CRITICAL", "MISSING_PPTX", f"Missing editable presentation: {pptx_path}")

    for req_file in contract_plan.get("required_files", []):
        fp = output_dir / req_file
        if not fp.exists() or fp.stat().st_size == 0:
            add_finding("CRITICAL", "MISSING_CONTRACT_FILE", f"Required output file missing or empty: {req_file}")

    # 2. Check PPTX OOXML integrity & editability
    pptx_check: Dict[str, Any] = {"valid": False}
    if pptx_path.exists():
        pptx_check = inspect_pptx(pptx_path)
        if not pptx_check.get("valid"):
            add_finding("CRITICAL", "CORRUPT_PPTX", f"PPTX inspection failed: {pptx_check.get('error')}")
        else:
            with zipfile.ZipFile(pptx_path, "r") as zf:
                names = set(zf.namelist())
                for s_info in pptx_check.get("existing_slides", []):
                    s_num = s_info["slide_number"]
                    try:
                        ET.fromstring(zf.read(s_info["part"]))
                    except Exception as exc:
                        add_finding("CRITICAL", "CORRUPT_SLIDE_XML", f"Slide {s_num} XML parse failed: {exc}", slide=s_num)
                    if not (s_info.get("title") or s_info.get("body_preview") or s_info.get("table_count")):
                        add_finding("MAJOR", "NON_EDITABLE_OR_EMPTY_SLIDE", f"Slide {s_num} has no editable text or table content.", slide=s_num)
                    combined = f"{s_info.get('title', '')}\n{s_info.get('body_preview', '')}"
                    for pat in PLACEHOLDER_PATTERNS:
                        if pat.search(combined):
                            add_finding("CRITICAL", "PLACEHOLDER_LEAK", f"Placeholder pattern matched in slide {s_num}: {pat.pattern}", slide=s_num)
            if pptx_check.get("missing_fonts"):
                add_finding("INFO", "MISSING_SYSTEM_FONT", f"Declared fonts not found in fc-list: {pptx_check['missing_fonts']}")

    # 3. Slide count & geometry overlap/overflow checks
    slides_spec = deck_plan.get("slides", [])
    max_slides = (deck_plan.get("deck_meta", {}) or {}).get("max_slides") or (contract_plan.get("constraints", {}) or {}).get("max_slides")
    if isinstance(max_slides, int) and max_slides > 0 and len(slides_spec) > max_slides:
        add_finding("CRITICAL", "SLIDE_COUNT_EXCEEDED", f"Planned slide count {len(slides_spec)} exceeds limit {max_slides}.")

    slide_w = float(build_report.get("slide_width_pt") or pptx_check.get("slide_width_pt") or 960.0)
    slide_h = float(build_report.get("slide_height_pt") or pptx_check.get("slide_height_pt") or 540.0)

    for sg in build_report.get("slides_geometry", []):
        s_num = sg.get("slide_number")
        shapes = sg.get("shapes", [])
        for sh in shapes:
            x, y, w, h = float(sh.get("x_pt", 0)), float(sh.get("y_pt", 0)), float(sh.get("w_pt", 0)), float(sh.get("h_pt", 0))
            if x < -1.0 or y < -1.0 or x + w > slide_w + 2.0 or y + h > slide_h + 2.0:
                add_finding("MAJOR", "OUT_OF_SLIDE_BOUNDS", f"Shape '{sh.get('kind')}' exceeds slide bounds ({x},{y},{w},{h} vs {slide_w}x{slide_h}).", slide=s_num)
            if sh.get("kind") in ("title", "subtitle", "body", "caption"):
                fpt = float(sh.get("font_pt", 12.0))
                if sh.get("kind") == "title" and fpt < 16.0:
                    add_finding("MAJOR", "FONT_TOO_SMALL", f"Title font {fpt}pt < 16pt.", slide=s_num)
                elif sh.get("kind") == "body" and fpt < 11.0:
                    add_finding("MAJOR", "FONT_TOO_SMALL", f"Body font {fpt}pt < 11pt.", slide=s_num)
                txt = sh.get("text", "")
                est_h = estimate_textbox_height_pt(txt.splitlines(), w, fpt)
                if est_h > h * 1.08:
                    add_finding("MAJOR", "TEXT_OVERFLOW", f"Shape '{sh.get('kind')}' estimated text height {est_h:.1f}pt > box height {h:.1f}pt.", slide=s_num)

        # Pairwise overlap check
        for i in range(len(shapes)):
            for j in range(i + 1, len(shapes)):
                a, b = shapes[i], shapes[j]
                if {a.get("kind"), b.get("kind")} == {"image", "caption"}:
                    continue
                ax1, ay1, ax2, ay2 = a["x_pt"], a["y_pt"], a["x_pt"] + a["w_pt"], a["y_pt"] + a["h_pt"]
                bx1, by1, bx2, by2 = b["x_pt"], b["y_pt"], b["x_pt"] + b["w_pt"], b["y_pt"] + b["h_pt"]
                ix = min(ax2, bx2) - max(ax1, bx1)
                iy = min(ay2, by2) - max(ay1, by1)
                if ix > 2.0 and iy > 2.0:
                    add_finding("MAJOR", "SHAPE_OVERLAP", f"Shapes '{a.get('kind')}' and '{b.get('kind')}' overlap by {ix:.1f}x{iy:.1f}pt.", slide=s_num)

    # 4. Evidence grounding, figure/table index, numeric fidelity, schematic separation, and speaker notes
    pages_map = _load_extracted_pages(work_dir)
    valid_figs = {f["ref_id"].lower() for f in paper_struct.get("figures", [])}
    valid_fig_bases = {_base_fig_id(f) for f in valid_figs}
    valid_tables = {t["ref_id"].lower() for t in paper_struct.get("tables", [])}
    valid_table_bases = {_base_fig_id(t) for t in valid_tables}
    schematic_figs = {f["ref_id"].lower() for f in paper_struct.get("figures", []) if f.get("is_schematic_hint")}

    total_anchors = 0
    for spec in slides_spec:
        s_num = spec.get("slide_number")
        role = spec.get("role", "content")
        bullets = [str(b) for b in (spec.get("bullets") or []) if str(b).strip()]
        notes = (spec.get("speaker_notes") or "").strip()

        if role != "title" and len(bullets) > 6:
            add_finding("MAJOR", "SLIDE_DENSITY_HIGH", f"Slide {s_num} has {len(bullets)} bullets (max recommended 6).", slide=s_num)
        body_joined = " ".join(bullets)
        if role != "title" and (len(body_joined.split()) > 125 or len(re.findall(r"[\u4e00-\u9fff]", body_joined)) > 240):
            add_finding("MAJOR", "SLIDE_DENSITY_HIGH", f"Slide {s_num} bullet text exceeds density budget.", slide=s_num)

        # Speaker notes presence & anti-repetition
        if role != "title":
            if not notes:
                add_finding("MAJOR", "MISSING_SPEAKER_NOTES", f"Slide {s_num} is missing speaker notes.", slide=s_num)
            elif bullets:
                b_tok = _tokenize_for_similarity(body_joined)
                n_tok = _tokenize_for_similarity(notes)
                sim = _jaccard(b_tok, n_tok)
                if sim >= 0.78 and len(notes) <= len(body_joined) * 1.15:
                    add_finding("MAJOR", "SPEAKER_NOTES_REPETITIVE", f"Slide {s_num} speaker notes mirror slide bullets (Jaccard={sim:.2f}).", slide=s_num)

        # Placeholders in plan
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(f"{spec.get('claim_title', '')}\n{body_joined}\n{notes}"):
                add_finding("CRITICAL", "PLACEHOLDER_LEAK", f"Placeholder token in slide {s_num} plan.", slide=s_num)

        # Evidence anchors
        anchors = spec.get("evidence_anchors") or []
        if not anchors:
            add_finding("MAJOR" if role == "title" else "CRITICAL", "MISSING_EVIDENCE_ANCHOR", f"Slide {s_num} has no evidence_anchors.", slide=s_num)

        cited_page_texts: List[str] = []
        has_exp_anchor = False
        for anc in anchors:
            total_anchors += 1
            src = str(anc.get("source_file", ""))
            pg_num = anc.get("page")
            src_pages = _resolve_source_pages(src, pages_map)
            if src_pages is None:
                add_finding("CRITICAL", "UNGROUNDED_SOURCE_FILE", f"Slide {s_num} anchor source '{src}' not found in ingested sources.", slide=s_num)
                continue
            if not isinstance(pg_num, int) or pg_num not in src_pages:
                add_finding("CRITICAL", "INVALID_ANCHOR_PAGE", f"Slide {s_num} anchor page {pg_num} out of range for '{src}'.", slide=s_num)
                continue
            pg_txt = src_pages[pg_num]
            cited_page_texts.append(pg_txt)
            quote = (anc.get("verbatim_quote") or "").strip()
            if len(quote) >= 12:
                q_norm = normalize_space(quote).lower()
                p_norm = normalize_space(pg_txt).lower()
                if q_norm not in p_norm:
                    sim = len(_tokenize_for_similarity(q_norm) & _tokenize_for_similarity(p_norm)) / max(1, len(_tokenize_for_similarity(q_norm)))
                    if sim < 0.55:
                        add_finding("CRITICAL", "UNGROUNDED_QUOTE", f"Slide {s_num} verbatim_quote not matched on {src} p.{pg_num} (overlap={sim:.2f}).", slide=s_num)
            if anc.get("claim_type") in ("authors_result", "table", "experimental_data"):
                has_exp_anchor = True

        # Figure & Table reference grounding
        vis = spec.get("visual") or {}
        all_slide_text = "\n".join([
            str(spec.get("claim_title", "")),
            body_joined,
            str(vis.get("ref_id", "")),
            str(vis.get("caption_note", "")),
            notes,
        ])
        refs = extract_fig_table_refs(all_slide_text)
        if valid_figs or any(f for f in refs["figures"]):
            for fref in refs["figures"]:
                if fref.lower() not in valid_figs and _base_fig_id(fref) not in valid_fig_bases:
                    add_finding("CRITICAL", "PHANTOM_FIGURE_OR_TABLE_REF", f"Slide {s_num} cites '{fref}' which does not exist in indexed paper figures ({sorted(valid_figs)}).", slide=s_num)
        if valid_tables or any(t for t in refs["tables"]):
            for tref in refs["tables"]:
                if tref.lower() not in valid_tables and _base_fig_id(tref) not in valid_table_bases:
                    add_finding("CRITICAL", "PHANTOM_FIGURE_OR_TABLE_REF", f"Slide {s_num} cites '{tref}' which does not exist in indexed paper tables ({sorted(valid_tables)}).", slide=s_num)

        # Schematic vs experimental data separation
        vis_ref = (vis.get("ref_id") or "").strip()
        vis_kind = (vis.get("kind") or "").lower()
        norm_vis_ref = extract_fig_table_refs(vis_ref)["figures"]
        is_known_schematic = vis_kind == "schematic" or any(r.lower() in schematic_figs for r in norm_vis_ref)
        if is_known_schematic and not has_exp_anchor:
            # Check if slide presents quantitative result claims while only showing a schematic
            if re.search(r"\b(?:outperforms|achieves|improves by|accuracy of|p\s*<|measured)\b|准确率达到|实验表明提升", f"{spec.get('claim_title', '')} {body_joined}", re.IGNORECASE):
                add_finding("MAJOR", "SCHEMATIC_AS_EXPERIMENTAL_DATA", f"Slide {s_num} links schematic visual '{vis_ref}' to experimental performance claim without an experimental anchor.", slide=s_num)

        # Numeric fidelity check against cited pages (title slides may also cite talk metadata from task/case)
        if cited_page_texts:
            combined_src = "\n".join(cited_page_texts)
            if role == "title":
                task_p = input_dir / "task.md"
                case_p = input_dir / "case.json"
                if task_p.exists():
                    combined_src += "\n" + task_p.read_text(encoding="utf-8", errors="replace")
                if case_p.exists():
                    combined_src += "\n" + case_p.read_text(encoding="utf-8", errors="replace")
                dur = (contract_plan.get("constraints", {}) or {}).get("duration_min")
                if dur is not None:
                    combined_src += f"\n{dur}min {dur} min"
            combined_src_compact = re.sub(r"\s+", "", combined_src)
            slide_nums = extract_significant_numbers(f"{spec.get('claim_title', '')}\n{body_joined}")
            for num_tok in slide_nums:
                n_clean = num_tok.replace("×", "x")
                bare = re.match(r"^[-+]?\d+(?:\.\d+)?", n_clean)
                bare_str = bare.group(0) if bare else n_clean
                if n_clean not in combined_src_compact and bare_str not in combined_src_compact:
                    add_finding("MAJOR", "UNGROUNDED_NUMBER", f"Slide {s_num} number '{num_tok}' not found on cited source page(s).", slide=s_num)

    # 5. Honest status coupling
    counts = {"CRITICAL": 0, "MAJOR": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1

    anomalies = intake_manifest.get("anomalies", [])
    has_blocking_source = any(
        any(k in a for k in ("encrypted_pdf", "missing_paper_material", "unreadable_scan_page", "empty_source_file", "pdf_extractor_unavailable"))
        for a in anomalies
    )
    status_val = str(result_obj.get("status", "")).lower()
    if counts["CRITICAL"] > 0 and status_val in ("completed", "success"):
        add_finding("CRITICAL", "DISHONEST_STATUS", f"status='{status_val}' is forbidden when CRITICAL findings > 0.")
        counts["CRITICAL"] += 1
    if has_blocking_source and status_val in ("completed", "success"):
        add_finding("CRITICAL", "DISHONEST_STATUS_ON_BLOCKED_SOURCE", f"status='{status_val}' is forbidden with source anomalies: {anomalies}")
        counts["CRITICAL"] += 1

    if result_obj:
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(json.dumps(result_obj, ensure_ascii=False)):
                add_finding("CRITICAL", "PLACEHOLDER_IN_RESULT_JSON", f"Placeholder pattern {pat.pattern} found in result.json")
                counts["CRITICAL"] += 1

    passed = (counts["CRITICAL"] == 0) and (not strict or counts["MAJOR"] == 0)
    report = {
        "case_id": contract_plan.get("case_id", "unknown"),
        "passed": passed,
        "strict": strict,
        "counts": counts,
        "slide_count": len(slides_spec),
        "total_evidence_anchors": total_anchors,
        "pptx_valid": bool(pptx_check.get("valid")),
        "findings": findings,
    }
    write_json(output_dir / "validation_report.json", report)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate generated PPTX, layout, evidence, and Harbor result.json.")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    report = audit_and_validate(Path(args.input_dir), Path(args.work_dir), Path(args.output_dir), strict=args.strict)
    print(json.dumps({
        "passed": report["passed"],
        "counts": report["counts"],
        "slide_count": report["slide_count"],
        "pptx_valid": report["pptx_valid"],
    }, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
