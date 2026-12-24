#!/usr/bin/env python3
"""Command 1: Inspect Harbor /input contract, sources, PPTX templates, starting decks, and figures."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    IMAGE_EXTS,
    TEXT_SOURCE_EXTS,
    dump_json_strict,
    extract_output_contract,
    extract_pdf_pages,
    get_image_dimensions,
    load_json_strict,
    parse_task_constraints,
    probe_runtime_tools,
    read_text_safe,
    sha256_file,
)
from pptx_ooxml import inspect_pptx  # noqa: E402


_FIG_REF_RE = re.compile(
    r"\b(?:Fig(?:ure)?\.?\s*\d+[a-zA-Z]?|Table\s*\d+|Eq(?:uation)?\.?\s*\(?\d+\)?)"
    r"|(?:图\s*\d+[a-zA-Z]?|表\s*\d+|公式\s*\(?\d+\)?)",
    re.IGNORECASE,
)


def _classify_pptx_files(
    pptx_files: list[Path],
    input_dir: Path,
    constraints: dict[str, Any],
    task_text: str,
) -> tuple[Path | None, Path | None, dict[str, dict[str, Any]]]:
    """Identify target_template vs starting_deck among .pptx files in /input."""
    if not pptx_files:
        return None, None, {}

    inspections: dict[str, dict[str, Any]] = {}
    for p in pptx_files:
        rel = p.relative_to(input_dir).as_posix()
        inspections[rel] = inspect_pptx(p)

    tpl_hint = str(constraints.get("target_template_hint") or "").strip().lower()
    src_hint = str(constraints.get("starting_deck_hint") or "").strip().lower()

    target_tpl: Path | None = None
    starting_deck: Path | None = None

    def match_hint(hint: str) -> Path | None:
        if not hint:
            return None
        for p in pptx_files:
            rel = p.relative_to(input_dir).as_posix().lower()
            if hint in rel or p.name.lower() == Path(hint).name.lower():
                return p
        return None

    target_tpl = match_hint(tpl_hint)
    starting_deck = match_hint(src_hint)

    # Heuristic scoring if hints didn't resolve both
    for p in pptx_files:
        if p == target_tpl or p == starting_deck:
            continue
        rel = p.relative_to(input_dir).as_posix()
        low = rel.lower()
        info = inspections[rel]
        sc = info.get("slide_count", 0)
        is_tpl_name = any(k in low for k in ("template", "tpl", "master", "theme", "模板", "母版"))
        is_src_name = any(k in low for k in ("draft", "deck", "source", "input", "orig", "old", "原稿", "初稿", "slides"))

        if is_tpl_name and target_tpl is None:
            target_tpl = p
        elif is_src_name and starting_deck is None:
            starting_deck = p
        elif target_tpl is None and sc <= 3 and len(info.get("layouts", [])) >= 3:
            target_tpl = p
        elif starting_deck is None and sc >= 3:
            starting_deck = p

    if len(pptx_files) == 1 and target_tpl is None and starting_deck is None:
        only = pptx_files[0]
        rel = only.relative_to(input_dir).as_posix()
        if inspections[rel].get("slide_count", 0) >= 3 and any(
            k in task_text.lower() for k in ("adapt", "fix", "reformat", "适配", "修改", "迁移")
        ):
            starting_deck = only
        else:
            target_tpl = only

    return target_tpl, starting_deck, inspections


def _audit_starting_deck(info: dict[str, Any]) -> dict[str, Any]:
    """Summarize concrete defects in a starting deck for transparent change planning."""
    if not info.get("valid"):
        return {"present": False, "error": info.get("error")}
    slides = info.get("slides") or []
    masters_used = {s.get("master_part") for s in slides if s.get("master_part")}
    overflow_slides = [s["slide_number"] for s in slides if s.get("overflow_shapes", 0) > 0]
    oob_slides = [s["slide_number"] for s in slides if s.get("out_of_bounds_shapes", 0) > 0]
    overlap_slides = [s["slide_number"] for s in slides if s.get("overlap_pairs", 0) > 0]
    missing_notes = [s["slide_number"] for s in slides if not s.get("speaker_notes")]
    missing_footer = [s["slide_number"] for s in slides if not s.get("has_footer_or_number")]
    tiny_font_slides = [
        s["slide_number"] for s in slides
        if s.get("min_font_pt") is not None and s["min_font_pt"] < 10.0
    ]
    distorted_images: list[dict[str, Any]] = []
    for s in slides:
        for im in s.get("images") or []:
            d = im.get("distortion_pct")
            if d is not None and d > 2.0:
                distorted_images.append({
                    "slide_number": s["slide_number"],
                    "media_part": im.get("media_part"),
                    "distortion_pct": d,
                })

    return {
        "present": True,
        "slide_count": len(slides),
        "aspect_ratio": info.get("slide_size", {}).get("aspect_ratio"),
        "distinct_masters": sorted(masters_used),
        "mixed_masters": len(masters_used) > 1,
        "overflow_slides": overflow_slides,
        "out_of_bounds_slides": oob_slides,
        "overlap_slides": overlap_slides,
        "missing_speaker_notes_slides": missing_notes,
        "missing_footer_slides": missing_footer,
        "tiny_font_slides": tiny_font_slides,
        "distorted_images": distorted_images,
        "broken_relationships": info.get("broken_relationships") or [],
    }


def _extract_source_text(
    file_path: Path, rel_name: str, extracted_dir: Path
) -> dict[str, Any]:
    """Extract numbered lines from PDF or text sources into /app/work/extracted_sources/."""
    ext = file_path.suffix.lower()
    out_txt = extracted_dir / f"{rel_name.replace('/', '__')}.txt"
    out_txt.parent.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "file": rel_name,
        "raw_path": str(file_path),
        "sha256": sha256_file(file_path),
        "bytes": file_path.stat().st_size,
        "ext": ext,
        "extracted_txt": str(out_txt),
        "pages": 0,
        "lines": 0,
        "figure_mentions": [],
        "headings": [],
        "anomalies": [],
    }

    lines_formatted: list[str] = []
    fig_mentions: set[str] = set()
    headings: list[dict[str, Any]] = []

    if ext == ".pdf":
        pdf_info = extract_pdf_pages(file_path)
        record["pdf_engine"] = pdf_info["engine"]
        if pdf_info.get("encrypted"):
            record["anomalies"].append("encrypted_pdf")
        if pdf_info.get("ocr_required"):
            record["anomalies"].append("ocr_required")
        if pdf_info.get("error"):
            record["anomalies"].append(str(pdf_info["error"]))
        pages = pdf_info.get("pages") or []
        record["pages"] = len(pages)
        for p_idx, p_txt in enumerate(pages, start=1):
            lines_formatted.append(f"=== SOURCE: {rel_name} | PAGE {p_idx} / {len(pages)} ===")
            for l_idx, line in enumerate(p_txt.splitlines(), start=1):
                clean = line.rstrip()
                lines_formatted.append(f"[p{p_idx}:L{l_idx}] {clean}")
                for m in _FIG_REF_RE.findall(clean):
                    fig_mentions.add(m.strip())
                if re.match(r"^(?:\d+(?:\.\d+)*\s+[A-Z\u4e00-\u9fff]|#{1,4}\s+|Abstract|Introduction|Methods?|Results?|Discussion|Conclusion|Limitations?)", clean.strip()):
                    if len(clean.strip()) <= 100:
                        headings.append({"page": p_idx, "line": l_idx, "text": clean.strip()})
    else:
        txt, enc, err, truncated = read_text_safe(file_path)
        if err:
            record["anomalies"].append(err)
        if truncated:
            record["anomalies"].append("source_truncated")
        if txt is not None:
            raw_lines = txt.splitlines()
            record["pages"] = 1
            record["lines"] = len(raw_lines)
            lines_formatted.append(f"=== SOURCE: {rel_name} | PAGE 1 / 1 ===")
            for l_idx, line in enumerate(raw_lines, start=1):
                clean = line.rstrip()
                lines_formatted.append(f"[p1:L{l_idx}] {clean}")
                for m in _FIG_REF_RE.findall(clean):
                    fig_mentions.add(m.strip())
                if re.match(r"^(?:#{1,4}\s+|\\(?:sub)*section\{|Abstract|Introduction|Method|Result|Discussion|Conclusion|Limitation|\d+\.\s+[A-Z\u4e00-\u9fff])", clean.strip()):
                    if len(clean.strip()) <= 120:
                        headings.append({"page": 1, "line": l_idx, "text": clean.strip()})

    if lines_formatted:
        record["lines"] = sum(1 for ln in lines_formatted if not ln.startswith("=== SOURCE:"))
        out_txt.write_text("\n".join(lines_formatted) + "\n", encoding="utf-8")

    record["figure_mentions"] = sorted(fig_mentions)
    record["headings"] = headings[:40]
    return record


def _build_deck_plan_skeleton(
    case_id: str,
    target_tpl_rel: str | None,
    starting_deck_info: dict[str, Any] | None,
    constraints: dict[str, Any],
    sources: list[dict[str, Any]],
    figures: list[dict[str, Any]],
) -> dict[str, Any]:
    """Create a starter deck_plan.json (pre-populated from starting_deck if adapting)."""
    slides: list[dict[str, Any]] = []
    if starting_deck_info and starting_deck_info.get("valid"):
        for s in starting_deck_info.get("slides") or []:
            bullets: list[str] = []
            for bt in s.get("body_texts") or []:
                for ln in bt.splitlines():
                    ln_s = ln.strip().lstrip("•-* ").strip()
                    if ln_s:
                        bullets.append(ln_s)
            fig_entries: list[dict[str, Any]] = []
            for im in s.get("images") or []:
                if im.get("extracted_path"):
                    fig_entries.append({
                        "path": im["extracted_path"],
                        "caption": "",
                        "source_anchor": f"starting_deck#slide{s['slide_number']}",
                    })
            tbl_entries = [{"rows": t["rows"]} for t in (s.get("tables") or []) if t.get("rows")]
            role = s.get("layout_role") or ("cover" if s["slide_number"] == 1 else "title_and_content")
            if fig_entries and role == "title_and_content":
                role = "picture_with_caption"
            slides.append({
                "slide_number": s["slide_number"],
                "layout_role": role,
                "title": s.get("title") or f"Slide {s['slide_number']}",
                "subtitle": "",
                "claim": "",
                "bullets": bullets[:8],
                "right_bullets": [],
                "figures": fig_entries,
                "tables": tbl_entries,
                "speaker_notes": s.get("speaker_notes") or "",
                "evidence_anchors": [f"starting_deck#slide{s['slide_number']}"],
            })
    else:
        src_hint = sources[0]["file"] if sources else "input_source"
        fig_first = [{"path": figures[0]["path"], "caption": figures[0]["file"], "source_anchor": figures[0]["file"]}] if figures else []
        slides = [
            {
                "slide_number": 1,
                "layout_role": "cover",
                "title": "Academic Presentation Title (Replace with Source Title)",
                "subtitle": f"Audience: {constraints.get('audience') or 'Academic Reviewers'}",
                "bullets": [],
                "figures": [],
                "speaker_notes": "Introduce research topic, authors, and core motivation.",
                "evidence_anchors": [f"{src_hint}#p1:L1"],
            },
            {
                "slide_number": 2,
                "layout_role": "title_and_content",
                "title": "Research Question & Motivation",
                "claim": "State core scientific gap from the source paper.",
                "bullets": ["Background and problem definition", "Key limitations of prior approaches"],
                "figures": [],
                "speaker_notes": "Summarize motivation and research question.",
                "evidence_anchors": [f"{src_hint}#p1:L1"],
            },
            {
                "slide_number": 3,
                "layout_role": "picture_with_caption" if fig_first else "title_and_content",
                "title": "Methodology & Key Architecture",
                "claim": "Summarize core method and experimental setup.",
                "bullets": ["Model/experimental workflow", "Key parameters and boundary conditions"],
                "figures": fig_first,
                "speaker_notes": "Walk through the method and visual diagram.",
                "evidence_anchors": [f"{src_hint}#p1:L1"],
            },
            {
                "slide_number": 4,
                "layout_role": "title_and_content",
                "title": "Main Quantitative Results",
                "claim": "Highlight verified metrics and comparisons.",
                "bullets": ["Primary benchmark metrics with units", "Baseline comparison and ablation"],
                "figures": [],
                "speaker_notes": "Present main findings with exact figures.",
                "evidence_anchors": [f"{src_hint}#p1:L1"],
            },
            {
                "slide_number": 5,
                "layout_role": "title_and_content",
                "title": "Limitations & Conclusions",
                "claim": "State validated conclusions and explicit applicability bounds.",
                "bullets": ["Takeaway summary", "Explicit limitations and future work"],
                "figures": [],
                "speaker_notes": "Conclude honestly with scope boundaries.",
                "evidence_anchors": [f"{src_hint}#p1:L1"],
            },
        ]

    return {
        "case_id": case_id,
        "target_template": target_tpl_rel,
        "short_title": constraints.get("audience") or "Academic Presentation",
        "footer": "",
        "allow_auto_split": False,
        "font_policy": {},
        "slides": slides,
    }


def run_inspect(input_dir: Path, work_dir: Path) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"

    case_obj: dict[str, Any] = {}
    anomalies: list[str] = []
    if case_path.exists():
        try:
            loaded = load_json_strict(case_path)
            if isinstance(loaded, dict):
                case_obj = loaded
            else:
                anomalies.append("malformed_case_json_not_object")
        except Exception as exc:
            anomalies.append(f"malformed_case_json:{exc}")
    else:
        anomalies.append("missing_case_json")

    task_text = ""
    if task_path.exists():
        t_txt, _, t_err, _ = read_text_safe(task_path)
        if t_txt is not None:
            task_text = t_txt
        elif t_err:
            anomalies.append(f"task_md_error:{t_err}")

    contract = extract_output_contract(case_obj, task_text)
    constraints = parse_task_constraints(task_text, case_obj)
    tools = probe_runtime_tools()

    all_files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    pptx_files = [p for p in all_files if p.suffix.lower() == ".pptx"]
    target_tpl, starting_deck, pptx_inspections = _classify_pptx_files(
        pptx_files, input_dir, constraints, task_text
    )

    extracted_media_dir = work_dir / "extracted_media"
    starting_deck_full: dict[str, Any] | None = None
    if starting_deck is not None:
        starting_deck_full = inspect_pptx(starting_deck, extract_media_dir=extracted_media_dir)
        starting_deck_rel = starting_deck.relative_to(input_dir).as_posix()
        pptx_inspections[starting_deck_rel] = starting_deck_full
    else:
        starting_deck_rel = None

    target_tpl_rel = target_tpl.relative_to(input_dir).as_posix() if target_tpl else None
    if target_tpl_rel is None:
        anomalies.append("no_template_pptx_in_input")

    # Extract papers/text sources & index figures
    extracted_src_dir = work_dir / "extracted_sources"
    sources: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []

    for p in all_files:
        rel = p.relative_to(input_dir).as_posix()
        if rel in ("case.json", "task.md"):
            continue
        ext = p.suffix.lower()
        if ext == ".pptx":
            continue
        if ext in IMAGE_EXTS:
            dims = get_image_dimensions(p)
            figures.append({
                "file": rel,
                "path": str(p),
                "ext": ext,
                "dimensions_px": list(dims) if dims else None,
                "aspect_ratio": round(dims[0] / dims[1], 3) if dims and dims[1] > 0 else None,
                "sha256": sha256_file(p),
            })
        elif ext == ".pdf":
            # Heuristic: single-page PDF named fig* might be a vector figure AND/OR paper
            src_rec = _extract_source_text(p, rel, extracted_src_dir)
            sources.append(src_rec)
            anomalies.extend(f"{rel}:{a}" for a in src_rec["anomalies"])
            if re.search(r"(?:fig|chart|plot|diagram|scheme)", p.stem, re.IGNORECASE) or src_rec["pages"] == 1:
                figures.append({
                    "file": rel,
                    "path": str(p),
                    "ext": ext,
                    "dimensions_px": None,
                    "aspect_ratio": None,
                    "sha256": src_rec["sha256"],
                    "note": "pdf_figure_candidate",
                })
        elif ext in TEXT_SOURCE_EXTS:
            src_rec = _extract_source_text(p, rel, extracted_src_dir)
            sources.append(src_rec)
            anomalies.extend(f"{rel}:{a}" for a in src_rec["anomalies"])

    if not sources and starting_deck is None:
        anomalies.append("no_readable_source_or_starting_deck")

    starting_audit = _audit_starting_deck(starting_deck_full) if starting_deck_full else {"present": False}

    # Check template theme fonts against fc-list
    font_warnings: list[str] = []
    if target_tpl_rel and tools["font_discovery"]["available"]:
        installed_low = {f.lower() for f in tools["font_discovery"]["families"]}
        t_info = pptx_inspections[target_tpl_rel]
        for th in t_info.get("themes") or []:
            for kind in ("major", "minor"):
                for script_k in ("latin", "ea"):
                    fname = th.get("fonts", {}).get(kind, {}).get(script_k)
                    if fname and fname.lower() not in installed_low:
                        font_warnings.append(f"template_font_not_installed:{fname}")

    report = {
        "case_id": contract["case_id"],
        "output_contract": contract,
        "constraints": constraints,
        "runtime_tools": tools,
        "target_template": target_tpl_rel,
        "target_template_path": str(target_tpl) if target_tpl else None,
        "starting_deck": starting_deck_rel,
        "starting_deck_path": str(starting_deck) if starting_deck else None,
        "starting_deck_audit": starting_audit,
        "pptx_inspections": pptx_inspections,
        "sources": sources,
        "figures": figures,
        "font_warnings": sorted(set(font_warnings)),
        "anomalies": sorted(set(anomalies)),
    }
    dump_json_strict(work_dir / "intake_report.json", report)

    # Write concise high-signal intake_brief.md
    brief_lines = [
        f"# Intake Brief — `{contract['case_id']}`",
        "",
        "## 1. Output Contract & Constraints",
        f"- Required `result.json` fields: `{', '.join(contract['required_fields'])}`",
        f"- Expected output files: `{', '.join(contract['expected_output_files']) or '(default: adapted_deck.pptx + preview.pdf + evidence_mapping.md)'}`",
        f"- Audience: `{constraints.get('audience')}` | Duration (min): `{constraints.get('duration_minutes')}` | Target slides: `{constraints.get('target_slide_count') or constraints.get('slide_count_range')}` | Aspect ratio: `{constraints.get('aspect_ratio')}`",
        f"- Tools: `python-pptx={tools['python_pptx']}`, `soffice={bool(tools['soffice'])}`, `pdftoppm={bool(tools['pdftoppm'])}`, `fc-list={tools['font_discovery']['available']}`",
        "",
        "## 2. Target Template Inspection",
    ]
    if target_tpl_rel:
        ti = pptx_inspections[target_tpl_rel]
        brief_lines.append(f"- Template: `{target_tpl_rel}` ({ti['slide_size']['width_in']}x{ti['slide_size']['height_in']} in, `{ti['slide_size']['aspect_ratio']}`, sample slides: {ti['slide_count']})")
        for lay in ti.get("layouts") or []:
            ph_desc = ", ".join(f"{p['type']}(idx={p['idx']})" for p in lay.get("placeholders") or [])
            brief_lines.append(f"  - Layout [{lay['index']}] `{lay['name']}` (role=`{lay['role']}`): {ph_desc or 'no placeholders'}")
    else:
        brief_lines.append("- **NO template `.pptx` found in `/input/`** (Command 2 will synthesize a clean academic 16:9 fallback template only if permitted and mark `synthetic_default_template_used`).")

    brief_lines.extend(["", "## 3. Starting Deck Audit"])
    if starting_audit.get("present"):
        brief_lines.append(f"- Starting deck: `{starting_deck_rel}` ({starting_audit['slide_count']} slides, aspect=`{starting_audit['aspect_ratio']}`)")
        brief_lines.append(f"- Mixed masters: `{starting_audit['mixed_masters']}` | Overflow slides: `{starting_audit['overflow_slides']}` | Distorted images: `{len(starting_audit['distorted_images'])}` | Missing notes: `{starting_audit['missing_speaker_notes_slides']}`")
    else:
        brief_lines.append("- No starting deck `.pptx` provided (author slides from paper sources).")

    brief_lines.extend(["", "## 4. Extracted Sources & Figures"])
    for s in sources:
        brief_lines.append(f"- Source `{s['file']}` ({s['pages']} pages, {s['lines']} lines) -> `{s['extracted_txt']}` | Fig mentions: `{', '.join(s['figure_mentions'][:10])}` | Anomalies: `{s['anomalies']}`")
    for f in figures:
        brief_lines.append(f"- Figure `{f['file']}` dims=`{f['dimensions_px']}` ratio=`{f['aspect_ratio']}`")
    if anomalies or font_warnings:
        brief_lines.extend(["", "## 5. Anomalies & Warnings"])
        for a in sorted(set(anomalies + font_warnings)):
            brief_lines.append(f"- `{a}`")

    (work_dir / "intake_brief.md").write_text("\n".join(brief_lines) + "\n", encoding="utf-8")

    # Write starter deck_plan_skeleton.json & result_skeleton.json
    skeleton = _build_deck_plan_skeleton(
        contract["case_id"], target_tpl_rel, starting_deck_full, constraints, sources, figures
    )
    dump_json_strict(work_dir / "deck_plan_skeleton.json", skeleton)

    result_skel: dict[str, Any] = {
        "case_id": contract["case_id"],
        "status": "partial",
        "sources": [s["file"] for s in sources] + ([starting_deck_rel] if starting_deck_rel else []),
        "uncertainty": anomalies or ["skeleton_checkpoint_before_build"],
        "change_records": [],
    }
    for req_k in contract["required_fields"]:
        result_skel.setdefault(req_k, [] if req_k.endswith("s") else "")
    result_skel["case_id"] = contract["case_id"]
    dump_json_strict(work_dir / "result_skeleton.json", result_skel)

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect /input sources, PPTX templates, and output contract.")
    parser.add_argument("--input-dir", default="/input", help="Input directory path")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory path")
    args = parser.parse_args()

    report = run_inspect(Path(args.input_dir), Path(args.work_dir))
    print(json.dumps({
        "case_id": report["case_id"],
        "target_template": report["target_template"],
        "starting_deck": report["starting_deck"],
        "sources_count": len(report["sources"]),
        "figures_count": len(report["figures"]),
        "anomalies": report["anomalies"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
