#!/usr/bin/env python3
"""Command 1: Intake /input/case.json, source paper, and .pptx template/starting deck."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    discover_system_fonts,
    extract_fig_table_refs,
    extract_significant_numbers,
    normalize_space,
    parse_output_contract,
    read_json,
    read_text_safe,
    sha256_file,
    write_json,
)
from ooxml_pptx import inspect_pptx


SCHEMATIC_HINTS = re.compile(
    r"\b(?:overview|architecture|framework|pipeline|workflow|schematic|diagram|illustration|concept)\b|示意图|框架图|流程图|结构图",
    re.IGNORECASE,
)


def _sort_blocks_two_column(blocks: List[Tuple[float, float, float, float, str]], page_w: float) -> List[str]:
    if not blocks:
        return []
    mid = page_w * 0.5
    left_only = [b for b in blocks if b[2] <= mid + 18.0]
    right_only = [b for b in blocks if b[0] >= mid - 18.0]
    spanning = [b for b in blocks if b[0] < mid - 18.0 and b[2] > mid + 18.0]
    if len(left_only) >= 2 and len(right_only) >= 2:
        spanning_sorted = sorted(spanning, key=lambda b: (round(b[1], 1), round(b[0], 1)))
        top_span = [b for b in spanning_sorted if b[1] < 180.0]
        bottom_span = [b for b in spanning_sorted if b[1] >= 180.0]
        left_sorted = sorted(left_only, key=lambda b: (round(b[1], 1), round(b[0], 1)))
        right_sorted = sorted(right_only, key=lambda b: (round(b[1], 1), round(b[0], 1)))
        ordered = top_span + left_sorted + right_sorted + bottom_span
    else:
        ordered = sorted(blocks, key=lambda b: (round(b[1], 1), round(b[0], 1)))
    return [b[4].strip() for b in ordered if b[4].strip()]


def _ocr_pdf_page(pdf_path: Path, page_num_1based: int) -> Tuple[str, Optional[str]]:
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm or not tesseract:
        return "", "ocr_tools_unavailable"
    with tempfile.TemporaryDirectory() as tmp:
        prefix = Path(tmp) / "page"
        p1 = subprocess.run(
            [pdftoppm, "-png", "-r", "200", "-f", str(page_num_1based), "-l", str(page_num_1based), str(pdf_path), str(prefix)],
            capture_output=True, text=True, timeout=30,
        )
        if p1.returncode != 0:
            return "", f"pdftoppm_failed:{p1.returncode}"
        pngs = sorted(Path(tmp).glob("page*.png"))
        if not pngs:
            return "", "pdftoppm_no_output"
        p2 = subprocess.run(
            [tesseract, str(pngs[0]), "stdout", "--psm", "6"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if p2.returncode != 0:
            return "", f"tesseract_failed:{p2.returncode}"
        return p2.stdout.strip(), None


def _ingest_pdf(pdf_path: Path, fig_dir: Path) -> Dict[str, Any]:
    anomalies: List[str] = []
    pages_text: List[Dict[str, Any]] = []
    extracted_figures: List[Dict[str, Any]] = []
    backend = "none"

    try:
        import fitz  # PyMuPDF
        backend = "pymupdf"
        doc = fitz.open(str(pdf_path))
        if doc.is_encrypted or doc.needs_pass:
            doc.close()
            return {
                "backend": backend,
                "encrypted": True,
                "page_count": 0,
                "pages": [],
                "extracted_figures": [],
                "anomalies": ["encrypted_pdf"],
            }
        page_count = len(doc)
        for idx in range(page_count):
            page = doc[idx]
            pno = idx + 1
            raw_blocks = page.get_text("blocks") or []
            text_blocks = []
            for b in raw_blocks:
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip() and (len(b) < 7 or b[6] == 0):
                    text_blocks.append((float(b[0]), float(b[1]), float(b[2]), float(b[3]), b[4]))
            ordered_texts = _sort_blocks_two_column(text_blocks, float(page.rect.width))
            joined = "\n".join(ordered_texts).strip()
            non_ws = len(re.sub(r"\s+", "", joined))
            imgs = page.get_images(full=True)
            ocr_used = False
            if non_ws < 20 and imgs:
                ocr_txt, ocr_err = _ocr_pdf_page(pdf_path, pno)
                if ocr_txt:
                    joined = ocr_txt
                    ocr_used = True
                    anomalies.append(f"ocr_page:{pno}")
                else:
                    joined = f"[UNREADABLE_SCAN: page {pno}; {ocr_err or 'empty_ocr'}]"
                    anomalies.append(f"unreadable_scan_page:{pno}")
            elif non_ws < 10 and not imgs:
                anomalies.append(f"blank_or_minimal_page:{pno}")

            pages_text.append({"page": pno, "text": joined, "ocr_used": ocr_used})

            # Extract embedded images and match caption hints on the same page
            fig_dir.mkdir(parents=True, exist_ok=True)
            img_infos = []
            try:
                img_infos = page.get_image_info(xrefs=True)
            except Exception:
                img_infos = []
            saved_on_page = 0
            for img_i, info in enumerate(img_infos, start=1):
                xref = info.get("xref", 0)
                bbox = info.get("bbox")
                if not xref or xref <= 0:
                    continue
                try:
                    pix_data = doc.extract_image(xref)
                    ext = pix_data.get("ext", "png")
                    w, h = int(pix_data.get("width", 0)), int(pix_data.get("height", 0))
                    if w < 60 or h < 60:
                        continue  # skip tiny icons/bullets
                    out_img = fig_dir / f"{pdf_path.stem}_p{pno}_img{img_i}.{ext}"
                    out_img.write_bytes(pix_data["image"])
                    saved_on_page += 1
                    extracted_figures.append({
                        "page": pno,
                        "image_path": str(out_img),
                        "width_px": w,
                        "height_px": h,
                        "bbox": [round(float(v), 1) for v in bbox] if bbox else None,
                        "extraction_method": "embedded_image",
                    })
                except Exception:
                    continue

            # If captions exist on page but no raster image extracted (vector figure), crop above caption
            if saved_on_page == 0 and re.search(r"\bFig(?:ure)?\.?\s*\d+|图\s*\d+", joined, re.IGNORECASE):
                for b in text_blocks:
                    if re.match(r"^\s*(?:Fig(?:ure)?\.?\s*\d+|图\s*\d+)", b[4], re.IGNORECASE):
                        crop_top = max(24.0, b[1] - 240.0)
                        crop_rect = fitz.Rect(max(18.0, b[0] - 10.0), crop_top, min(page.rect.width - 18.0, max(b[2] + 10.0, page.rect.width * 0.5)), max(crop_top + 40.0, b[1] - 2.0))
                        if crop_rect.height >= 50.0 and crop_rect.width >= 80.0:
                            try:
                                pm = page.get_pixmap(clip=crop_rect, dpi=180)
                                out_crop = fig_dir / f"{pdf_path.stem}_p{pno}_crop{len(extracted_figures)+1}.png"
                                pm.save(str(out_crop))
                                extracted_figures.append({
                                    "page": pno,
                                    "image_path": str(out_crop),
                                    "width_px": pm.width,
                                    "height_px": pm.height,
                                    "bbox": [round(crop_rect.x0, 1), round(crop_rect.y0, 1), round(crop_rect.x1, 1), round(crop_rect.y1, 1)],
                                    "extraction_method": "vector_region_crop",
                                    "caption_hint": normalize_space(b[4])[:140],
                                })
                            except Exception:
                                pass
        doc.close()
        return {
            "backend": backend,
            "encrypted": False,
            "page_count": page_count,
            "pages": pages_text,
            "extracted_figures": extracted_figures,
            "anomalies": sorted(set(anomalies)),
        }
    except ImportError:
        pass
    except Exception as exc:
        anomalies.append(f"pymupdf_error:{exc}")

    # Tier 2: pypdf
    try:
        import pypdf
        backend = "pypdf"
        reader = pypdf.PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return {
                "backend": backend,
                "encrypted": True,
                "page_count": 0,
                "pages": [],
                "extracted_figures": [],
                "anomalies": ["encrypted_pdf"],
            }
        anomalies.append("degraded_backend_no_figure_extraction")
        for idx, page in enumerate(reader.pages):
            pno = idx + 1
            txt = (page.extract_text() or "").strip()
            if len(re.sub(r"\s+", "", txt)) < 20:
                ocr_txt, ocr_err = _ocr_pdf_page(pdf_path, pno)
                if ocr_txt:
                    txt = ocr_txt
                    anomalies.append(f"ocr_page:{pno}")
                else:
                    txt = f"[UNREADABLE_SCAN: page {pno}; {ocr_err or 'no_text_layer'}]"
                    anomalies.append(f"unreadable_scan_page:{pno}")
            pages_text.append({"page": pno, "text": txt, "ocr_used": False})
        return {
            "backend": backend,
            "encrypted": False,
            "page_count": len(reader.pages),
            "pages": pages_text,
            "extracted_figures": [],
            "anomalies": sorted(set(anomalies)),
        }
    except ImportError:
        pass
    except Exception as exc:
        anomalies.append(f"pypdf_error:{exc}")

    # Tier 3: pdftotext
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        backend = "pdftotext"
        proc = subprocess.run([pdftotext, str(pdf_path), "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode == 0 and proc.stdout.strip():
            raw_pages = proc.stdout.split("\x0c")
            for idx, pg in enumerate(raw_pages):
                if idx == len(raw_pages) - 1 and not pg.strip():
                    continue
                pages_text.append({"page": idx + 1, "text": pg.strip(), "ocr_used": False})
            return {
                "backend": backend,
                "encrypted": False,
                "page_count": len(pages_text),
                "pages": pages_text,
                "extracted_figures": [],
                "anomalies": sorted(set(anomalies + ["degraded_backend_no_figure_extraction"])),
            }

    anomalies.append("pdf_extractor_unavailable_or_corrupt")
    return {
        "backend": backend,
        "encrypted": False,
        "page_count": 0,
        "pages": [],
        "extracted_figures": [],
        "anomalies": sorted(set(anomalies)),
    }


def _parse_structure(source_rel: str, numbered_pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    sections: List[Dict[str, Any]] = []
    figures: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []
    equations: List[Dict[str, Any]] = []
    numbers_by_page: Dict[str, List[str]] = {}
    seen_figs = set()
    seen_tabs = set()

    for pg in numbered_pages:
        pno = pg["page"]
        lines = pg["lines"]
        page_nums = extract_significant_numbers("\n".join(lines))
        numbers_by_page[str(pno)] = page_nums

        for l_idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            # Section heading detection
            if (
                re.match(r"^#{1,4}\s+\S+", stripped)
                or re.match(r"^(?:\d+(?:\.\d+)?\.?\s+[A-Z\u4e00-\u9fff][^\n]{2,80})$", stripped)
                or re.match(r"^(?:Abstract|Introduction|Related Work|Method(?:ology)?|Experiments?|Results?|Discussion|Limitations?|Conclusion|摘要|引言|方法|实验|结果|讨论|局限|结论)\b", stripped, re.IGNORECASE)
            ):
                if len(stripped) <= 110:
                    sections.append({"source_file": source_rel, "page": pno, "line": l_idx, "heading": stripped})

            # Figure caption
            fm = re.match(r"^(?:Fig(?:ure)?\.?\s*(\d+[A-Za-z]?)|图\s*(\d+[A-Za-z]?))\s*[:.：\-\s]+(.+)$", stripped, re.IGNORECASE)
            if fm:
                fid = f"Fig.{(fm.group(1) or fm.group(2)).lower()}"
                if fid not in seen_figs:
                    seen_figs.add(fid)
                    figures.append({
                        "ref_id": fid,
                        "source_file": source_rel,
                        "page": pno,
                        "line": l_idx,
                        "caption": stripped,
                        "is_schematic_hint": bool(SCHEMATIC_HINTS.search(stripped)),
                    })

            # Table caption
            tm = re.match(r"^(?:Table|Tab\.?|表)\s*(\d+[A-Za-z]?)\s*[:.：\-\s]*(.*)$", stripped, re.IGNORECASE)
            if tm:
                tid = f"Table.{tm.group(1).lower()}"
                if tid not in seen_tabs:
                    seen_tabs.add(tid)
                    tables.append({
                        "ref_id": tid,
                        "source_file": source_rel,
                        "page": pno,
                        "line": l_idx,
                        "caption": stripped,
                    })

            # Equation cues
            if re.search(r"\\begin\{equation\}|\$\$|\(\d+(?:\.\d+)?\)\s*$|Eq\.\s*\(\d+\)", stripped):
                equations.append({"source_file": source_rel, "page": pno, "line": l_idx, "snippet": stripped[:140]})

        # Also harvest inline Fig. N / Table N mentions so valid refs without standalone caption lines are indexed
        refs = extract_fig_table_refs("\n".join(lines))
        for fid in refs["figures"]:
            if fid not in seen_figs:
                seen_figs.add(fid)
                figures.append({"ref_id": fid, "source_file": source_rel, "page": pno, "line": 1, "caption": "(referenced in text)", "is_schematic_hint": False})
        for tid in refs["tables"]:
            if tid not in seen_tabs:
                seen_tabs.add(tid)
                tables.append({"ref_id": tid, "source_file": source_rel, "page": pno, "line": 1, "caption": "(referenced in text)"})

    return {
        "sections": sections,
        "figures": figures,
        "tables": tables,
        "equations": equations,
        "numbers_by_page": numbers_by_page,
    }


def run_intake(input_dir: Path, work_dir: Path) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    ext_src_dir = work_dir / "extracted_sources"
    ext_fig_dir = work_dir / "extracted_figures"
    ext_src_dir.mkdir(parents=True, exist_ok=True)
    ext_fig_dir.mkdir(parents=True, exist_ok=True)

    case_json_path = input_dir / "case.json"
    task_md_path = input_dir / "task.md"
    case_obj = read_json(case_json_path) if case_json_path.exists() else {}
    task_md_text, task_warn = read_text_safe(task_md_path) if task_md_path.exists() else ("", [])

    contract_plan = parse_output_contract(case_obj, task_md_text)
    system_fonts = discover_system_fonts()

    inventory: List[Dict[str, Any]] = []
    paper_files: List[Path] = []
    pptx_files: List[Path] = []
    image_files: List[Path] = []

    if input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file() or p.name.startswith("."):
                continue
            rel = p.relative_to(input_dir).as_posix()
            inventory.append({"relpath": rel, "bytes": p.stat().st_size, "sha256": sha256_file(p)})
            if rel in ("case.json", "task.md"):
                continue
            suf = p.suffix.lower()
            if suf == ".pptx":
                pptx_files.append(p)
            elif suf in (".png", ".jpg", ".jpeg"):
                image_files.append(p)
            elif suf in (".pdf", ".md", ".txt", ".tex", ".json", ".csv", ".tsv"):
                paper_files.append(p)

    # Inspect .pptx files
    pptx_inspections: List[Dict[str, Any]] = []
    for pp in pptx_files:
        info = inspect_pptx(pp, system_fonts=system_fonts)
        rel = pp.relative_to(input_dir).as_posix()
        role_hint = "template"
        low = rel.lower()
        if any(k in low for k in ("start", "draft", "deck", "initial", "existing")) or (info.get("existing_slide_count", 0) >= 2 and "template" not in low):
            role_hint = "starting_deck"
        info["relpath"] = rel
        info["role_hint"] = role_hint
        pptx_inspections.append(info)

    # Ingest paper files
    anomalies: List[str] = list(task_warn)
    sources_meta: List[Dict[str, Any]] = []
    all_sections: List[Dict[str, Any]] = []
    all_figures: List[Dict[str, Any]] = []
    all_tables: List[Dict[str, Any]] = []
    all_equations: List[Dict[str, Any]] = []
    numbers_index: Dict[str, Dict[str, List[str]]] = {}
    extracted_images: List[Dict[str, Any]] = []

    for img in image_files:
        extracted_images.append({
            "source_file": img.relative_to(input_dir).as_posix(),
            "image_path": str(img),
            "page": 1,
            "extraction_method": "input_image_file",
        })

    if not paper_files:
        anomalies.append("missing_paper_material")

    for pf in paper_files:
        rel = pf.relative_to(input_dir).as_posix()
        suf = pf.suffix.lower()
        numbered_pages: List[Dict[str, Any]] = []
        txt_blocks_out: List[str] = []
        src_anoms: List[str] = []

        if suf == ".pdf":
            pdf_res = _ingest_pdf(pf, ext_fig_dir)
            src_anoms.extend(pdf_res["anomalies"])
            extracted_images.extend(pdf_res["extracted_figures"])
            for pg in pdf_res["pages"]:
                pno = pg["page"]
                lines = pg["text"].splitlines()
                numbered_pages.append({"page": pno, "lines": lines})
                txt_blocks_out.append(f"=== SOURCE: {rel} | PAGE {pno} / {pdf_res['page_count']} ===")
                for l_i, ln in enumerate(lines, start=1):
                    txt_blocks_out.append(f"[p{pno}:L{l_i}] {ln}")
            sources_meta.append({
                "relpath": rel,
                "format": "pdf",
                "backend": pdf_res["backend"],
                "page_count": pdf_res["page_count"],
                "encrypted": pdf_res["encrypted"],
                "anomalies": src_anoms,
            })
        else:
            raw_txt, warn = read_text_safe(pf)
            src_anoms.extend(warn)
            if not raw_txt.strip():
                src_anoms.append("empty_source_file")
            # Split by explicit form-feed or treat as page 1
            raw_pages = raw_txt.split("\x0c") if "\x0c" in raw_txt else [raw_txt]
            for p_i, pg_txt in enumerate(raw_pages, start=1):
                lines = pg_txt.splitlines()
                numbered_pages.append({"page": p_i, "lines": lines})
                txt_blocks_out.append(f"=== SOURCE: {rel} | PAGE {p_i} / {len(raw_pages)} ===")
                for l_i, ln in enumerate(lines, start=1):
                    txt_blocks_out.append(f"[p{p_i}:L{l_i}] {ln}")
            sources_meta.append({
                "relpath": rel,
                "format": suf.lstrip("."),
                "backend": "text",
                "page_count": len(raw_pages),
                "encrypted": False,
                "anomalies": src_anoms,
            })

        anomalies.extend(f"{rel}:{a}" for a in src_anoms)
        out_txt_path = ext_src_dir / f"{pf.stem}.txt"
        out_txt_path.write_text("\n".join(txt_blocks_out) + "\n", encoding="utf-8")

        parsed = _parse_structure(rel, numbered_pages)
        all_sections.extend(parsed["sections"])
        all_figures.extend(parsed["figures"])
        all_tables.extend(parsed["tables"])
        all_equations.extend(parsed["equations"])
        numbers_index[rel] = parsed["numbers_by_page"]

    # Link extracted PDF images to figure captions on the same page where possible
    for ef in extracted_images:
        same_page_figs = [f for f in all_figures if f["page"] == ef.get("page")]
        if same_page_figs and "ref_id" not in ef:
            ef["candidate_ref_id"] = same_page_figs[0]["ref_id"]

    intake_manifest = {
        "case_id": contract_plan["case_id"],
        "input_files": inventory,
        "sources": sources_meta,
        "pptx_templates": pptx_inspections,
        "extracted_images": extracted_images,
        "system_fonts": {
            "available": system_fonts["available"],
            "family_count": len(system_fonts.get("families", [])),
        },
        "anomalies": sorted(set(anomalies)),
    }
    paper_structure = {
        "sections": all_sections,
        "figures": all_figures,
        "tables": all_tables,
        "equations": all_equations,
        "numbers_by_page": numbers_index,
        "extracted_images": extracted_images,
    }
    template_inspection = {
        "pptx_count": len(pptx_inspections),
        "pptx_files": pptx_inspections,
        "system_fonts_available": system_fonts["available"],
        "system_font_sample": system_fonts.get("families", [])[:40],
    }

    write_json(work_dir / "contract_plan.json", contract_plan)
    write_json(work_dir / "intake_manifest.json", intake_manifest)
    write_json(work_dir / "paper_structure.json", paper_structure)
    write_json(work_dir / "template_inspection.json", template_inspection)

    # Human/Agent readable source_index.md
    idx_lines = [
        f"# Source & Template Intake Index (`{contract_plan['case_id']}`)",
        "",
        "## 1. Contract & Presentation Constraints",
        f"- **Case ID**: `{contract_plan['case_id']}`",
        f"- **Output PPTX Name**: `{contract_plan['output_pptx_name']}`",
        f"- **Required `result.json` Fields**: `{contract_plan['required_fields']}`",
        f"- **Required Output Files**: `{contract_plan['required_files']}`",
        f"- **Constraints**: `{json.dumps(contract_plan['constraints'], ensure_ascii=False)}`",
        "",
        "## 2. Anomalies & Environment",
        f"- **Anomalies**: `{intake_manifest['anomalies'] or ['none']}`",
        f"- **System Fonts (`fc-list`)**: available={system_fonts['available']} ({len(system_fonts.get('families', []))} families)",
        "",
        "## 3. Source Papers",
    ]
    for sm in sources_meta:
        idx_lines.append(f"- `{sm['relpath']}` ({sm['format']}, pages={sm['page_count']}, backend={sm['backend']}, anomalies={sm['anomalies']})")
    idx_lines.extend(["", "## 4. Sections Detected"])
    for sec in all_sections[:40]:
        idx_lines.append(f"- [{sec['source_file']} p.{sec['page']}:L{sec['line']}] {sec['heading']}")
    idx_lines.extend(["", "## 5. Figures & Tables Indexed"])
    for fig in all_figures:
        idx_lines.append(f"- `{fig['ref_id']}` [{fig['source_file']} p.{fig['page']}:L{fig['line']}] schematic_hint={fig['is_schematic_hint']} — {fig['caption'][:120]}")
    for tbl in all_tables:
        idx_lines.append(f"- `{tbl['ref_id']}` [{tbl['source_file']} p.{tbl['page']}:L{tbl['line']}] — {tbl['caption'][:120]}")
    if extracted_images:
        idx_lines.extend(["", "## 6. Extracted / Input Figure Images"])
        for ei in extracted_images:
            idx_lines.append(f"- p.{ei.get('page')} `{ei['image_path']}` ({ei['extraction_method']}, candidate={ei.get('candidate_ref_id', 'none')})")
    idx_lines.extend(["", "## 7. PPTX Templates / Starting Decks"])
    if not pptx_inspections:
        idx_lines.append("- None supplied in `/input/` (will build clean 16:9 widescreen master deck).")
    for pi in pptx_inspections:
        idx_lines.append(f"- `{pi['relpath']}` (role_hint={pi['role_hint']}, valid={pi['valid']}, size={pi.get('slide_width_pt')}x{pi.get('slide_height_pt')}pt, existing_slides={pi.get('existing_slide_count')}, missing_fonts={pi.get('missing_fonts')})")
        for lay in pi.get("layouts", [])[:12]:
            ph_desc = ", ".join(f"{ph['type']}[{ph['idx']}]" for ph in lay["placeholders"])
            idx_lines.append(f"  - Layout {lay['layout_index']}: `{lay['layout_name']}` ({ph_desc})")

    (work_dir / "source_index.md").write_text("\n".join(idx_lines) + "\n", encoding="utf-8")

    # Early valid partial result_skeleton.json
    skeleton: Dict[str, Any] = {
        "case_id": contract_plan["case_id"],
        "status": "partial",
        "sources": [sm["relpath"] for sm in sources_meta],
        "output_pptx": contract_plan["output_pptx_name"],
        "slides": [],
        "evidence_map": [],
        "render_report": {"render_status": "pending"},
        "uncertainty": sorted(set(anomalies)) if anomalies else ["intake_only_pending_deck_build"],
        "change_records": ["Completed Command 1 intake and contract inspection."],
    }
    for rf in contract_plan["required_fields"]:
        if rf not in skeleton:
            skeleton[rf] = [] if rf.endswith(("s", "map", "slides", "records")) else ""
    write_json(work_dir / "result_skeleton.json", skeleton)
    return intake_manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Intake paper, case contract, and PPTX template.")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    args = ap.parse_args()
    manifest = run_intake(Path(args.input_dir), Path(args.work_dir))
    print(json.dumps({
        "status": "ok",
        "case_id": manifest["case_id"],
        "sources": len(manifest["sources"]),
        "pptx_templates": len(manifest["pptx_templates"]),
        "anomalies": manifest["anomalies"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
