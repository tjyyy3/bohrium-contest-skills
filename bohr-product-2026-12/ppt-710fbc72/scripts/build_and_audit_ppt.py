#!/usr/bin/env python3
"""Command 2: Build/adapt editable PPTX onto target template, run multi-axis + render audit, and emit result.json."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    dump_json_strict,
    extract_pdf_pages,
    load_json_strict,
    normalize_for_match,
)
from pptx_ooxml import (  # noqa: E402
    build_deck_from_plan,
    create_fallback_academic_template,
    inspect_pptx,
)


def _resolve_output_targets(
    expected_files: list[str], out_dir: Path
) -> dict[str, Path | list[Path]]:
    """Map expected output filenames from output_contract to actual deliverables."""
    pptx_targets: list[Path] = []
    pdf_targets: list[Path] = []
    for rel in expected_files:
        norm = rel.strip().replace("\\", "/").lstrip("/")
        if norm.startswith("output/"):
            norm = norm[len("output/"):]
        low = norm.lower()
        if low.endswith(".pptx"):
            pptx_targets.append(out_dir / norm)
        elif low.endswith(".pdf"):
            pdf_targets.append(out_dir / norm)

    primary_pptx = pptx_targets[0] if pptx_targets else (out_dir / "adapted_deck.pptx")
    primary_pdf = pdf_targets[0] if pdf_targets else (out_dir / f"{primary_pptx.stem}.pdf")
    return {
        "primary_pptx": primary_pptx,
        "extra_pptx": pptx_targets[1:],
        "primary_pdf": primary_pdf,
        "extra_pdf": pdf_targets[1:],
    }


def _verify_evidence_anchors(
    slides: list[dict[str, Any]],
    intake: dict[str, Any],
) -> dict[str, Any]:
    """Verify per-slide evidence_anchors against ingested sources / starting_deck."""
    source_files = {s["file"]: s for s in (intake.get("sources") or [])}
    basenames = {Path(k).name: k for k in source_files}
    has_starting = bool((intake.get("starting_deck_audit") or {}).get("present"))
    starting_count = int((intake.get("starting_deck_audit") or {}).get("slide_count") or 0)

    checked = 0
    ungrounded: list[dict[str, Any]] = []
    missing_anchor_slides: list[int] = []

    for s_idx, s in enumerate(slides, start=1):
        anchors = s.get("evidence_anchors") or []
        if not anchors and str(s.get("layout_role") or "") not in ("cover", "section", "closing"):
            missing_anchor_slides.append(s_idx)
            continue
        for raw in anchors:
            checked += 1
            anc = str(raw).strip()
            if not anc:
                continue
            if anc.startswith("starting_deck"):
                if not has_starting:
                    ungrounded.append({"slide": s_idx, "anchor": anc, "reason": "no_starting_deck"})
                else:
                    m_sn = re.search(r"slide(\d+)", anc)
                    if m_sn and int(m_sn.group(1)) > starting_count:
                        ungrounded.append({"slide": s_idx, "anchor": anc, "reason": "slide_out_of_range"})
                continue

            # Parse file#pX:LY
            head = anc.split("|", 1)[0].strip()
            f_part = head.split("#", 1)[0].strip().lstrip("./")
            if f_part.startswith("input/"):
                f_part = f_part[len("input/"):]
            src_key = f_part if f_part in source_files else basenames.get(Path(f_part).name)
            if not src_key:
                # Check if referencing a figure file directly
                fig_files = {f["file"] for f in (intake.get("figures") or [])}
                fig_bases = {Path(f).name for f in fig_files}
                if f_part in fig_files or Path(f_part).name in fig_bases:
                    continue
                ungrounded.append({"slide": s_idx, "anchor": anc, "reason": "unknown_source_file"})
                continue

            src_rec = source_files[src_key]
            m_p = re.search(r"#p(\d+)", head, re.IGNORECASE)
            if m_p:
                pnum = int(m_p.group(1))
                max_p = max(1, int(src_rec.get("pages") or 1))
                if pnum < 1 or pnum > max_p:
                    ungrounded.append({"slide": s_idx, "anchor": anc, "reason": f"page_out_of_range(1..{max_p})"})

    return {
        "anchors_checked": checked,
        "missing_anchor_slides": missing_anchor_slides,
        "ungrounded_anchors": ungrounded,
        "all_grounded": len(ungrounded) == 0 and len(missing_anchor_slides) == 0,
    }


def _run_export_render(
    pptx_path: Path,
    pdf_path: Path,
    previews_dir: Path,
    expected_slides: int,
    slide_titles: list[str],
    tools: dict[str, Any],
) -> dict[str, Any]:
    """Render PPTX -> PDF -> PNG previews using soffice & pdftoppm when available."""
    soffice = tools.get("soffice") or shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = tools.get("pdftoppm") or shutil.which("pdftoppm")
    if not soffice:
        return {
            "status": "skipped_tool_missing",
            "pdf_path": None,
            "pdf_page_count": None,
            "png_previews": [],
            "title_match_rate": None,
            "notes": "soffice/libreoffice not found in runtime PATH; preview rendering skipped honestly.",
        }

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = pdf_path.parent / "_soffice_tmp"
    tmp_out.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_out), str(pptx_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        gen_pdf = tmp_out / f"{pptx_path.stem}.pdf"
        if proc.returncode != 0 or not gen_pdf.exists():
            return {
                "status": "failed",
                "pdf_path": None,
                "pdf_page_count": None,
                "png_previews": [],
                "title_match_rate": None,
                "notes": f"soffice convert failed (rc={proc.returncode}): {proc.stderr.strip()[:300]}",
            }
        shutil.move(str(gen_pdf), str(pdf_path))
    except Exception as exc:
        return {
            "status": "failed",
            "pdf_path": None,
            "pdf_page_count": None,
            "png_previews": [],
            "title_match_rate": None,
            "notes": f"soffice execution error: {exc}",
        }
    finally:
        shutil.rmtree(tmp_out, ignore_errors=True)

    pdf_info = extract_pdf_pages(pdf_path)
    pdf_pages = pdf_info.get("pages") or []
    pdf_page_cnt = pdf_info.get("page_count") or len(pdf_pages)

    # Check title preservation in exported PDF
    matched_titles = 0
    total_titles = 0
    for idx, title in enumerate(slide_titles):
        t_norm = normalize_for_match(title)
        if not t_norm:
            continue
        total_titles += 1
        if idx < len(pdf_pages) and t_norm[:20] in normalize_for_match(pdf_pages[idx]):
            matched_titles += 1
    title_rate = round(matched_titles / total_titles, 3) if total_titles else 1.0

    # Render PNG previews via pdftoppm or pymupdf
    png_paths: list[str] = []
    previews_dir.mkdir(parents=True, exist_ok=True)
    if pdftoppm:
        try:
            prefix = previews_dir / "slide"
            proc_p = subprocess.run(
                [pdftoppm, "-png", "-r", "150", str(pdf_path), str(prefix)],
                capture_output=True,
                timeout=90,
            )
            if proc_p.returncode == 0:
                png_paths = [str(p) for p in sorted(previews_dir.glob("slide*.png"))]
        except Exception:
            pass
    if not png_paths:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
            for i, page in enumerate(doc, start=1):
                out_png = previews_dir / f"slide-{i:02d}.png"
                page.get_pixmap(dpi=150).save(str(out_png))
                png_paths.append(str(out_png))
        except Exception:
            pass

    page_match = pdf_page_cnt == expected_slides
    return {
        "status": "passed" if page_match else "page_count_mismatch",
        "pdf_path": str(pdf_path),
        "pdf_page_count": pdf_page_cnt,
        "pptx_slide_count": expected_slides,
        "page_count_matches": page_match,
        "png_previews": png_paths,
        "title_match_rate": title_rate,
        "notes": "Rendered via soffice headless conversion.",
    }


def run_build_and_audit(
    case_path: Path,
    intake_path: Path,
    plan_path: Path | None,
    out_dir: Path,
    work_dir: Path,
    extra_fields_path: Path | None = None,
    auto_adapt: bool = False,
    force_stdlib: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_obj = load_json_strict(case_path) if case_path.exists() else {}
    intake = load_json_strict(intake_path)
    case_id = str(intake.get("case_id") or case_obj.get("case_id") or "unknown_case")
    contract = intake.get("output_contract") or {}
    constraints = intake.get("constraints") or {}
    tools = intake.get("runtime_tools") or {}

    targets = _resolve_output_targets(contract.get("expected_output_files") or [], out_dir)
    primary_pptx: Path = targets["primary_pptx"]  # type: ignore[assignment]
    primary_pdf: Path = targets["primary_pdf"]  # type: ignore[assignment]

    # Resolve deck plan
    chosen_plan = plan_path
    if (chosen_plan is None or not chosen_plan.exists()) and auto_adapt:
        skel = work_dir / "deck_plan_skeleton.json"
        if skel.exists():
            chosen_plan = skel

    uncertainty: list[str] = list(intake.get("anomalies") or [])
    change_records: list[dict[str, Any]] = []

    if chosen_plan is None or not chosen_plan.exists():
        # Emit honest failed deliverable
        result_fail: dict[str, Any] = {
            "case_id": case_id,
            "status": "failed",
            "sources": [s["file"] for s in (intake.get("sources") or [])],
            "deliverables": {},
            "uncertainty": uncertainty + ["missing_deck_plan_json"],
            "change_records": [],
            "summary": "Build failed: no deck_plan.json provided and auto_adapt not active.",
        }
        for req_k in contract.get("required_fields") or []:
            result_fail.setdefault(req_k, [] if req_k.endswith("s") else "")
        result_fail["case_id"] = case_id
        dump_json_strict(out_dir / "result.json", result_fail)
        return result_fail

    deck_plan = load_json_strict(chosen_plan)
    slides_spec = deck_plan.get("slides") or []
    if not slides_spec:
        result_empty: dict[str, Any] = {
            "case_id": case_id,
            "status": "failed",
            "sources": [s["file"] for s in (intake.get("sources") or [])],
            "deliverables": {},
            "uncertainty": uncertainty + ["empty_slides_in_deck_plan"],
            "change_records": [],
            "summary": "Build failed: deck_plan contains zero slides.",
        }
        for req_k in contract.get("required_fields") or []:
            result_empty.setdefault(req_k, [] if req_k.endswith("s") else "")
        result_empty["case_id"] = case_id
        dump_json_strict(out_dir / "result.json", result_empty)
        return result_empty

    # Resolve template path
    tpl_path_str = intake.get("target_template_path")
    if not tpl_path_str and deck_plan.get("target_template"):
        cand = case_path.parent / str(deck_plan["target_template"])
        if cand.exists():
            tpl_path_str = str(cand)

    if tpl_path_str and Path(tpl_path_str).exists():
        template_path = Path(tpl_path_str)
    else:
        aspect = str(constraints.get("aspect_ratio") or "16:9")
        template_path = create_fallback_academic_template(
            work_dir / "fallback_academic_template.pptx", aspect_ratio=aspect
        )
        if "synthetic_default_template_used" not in uncertainty:
            uncertainty.append("synthetic_default_template_used: no .pptx template found in /input/")
        change_records.append({
            "scope": "deck",
            "action": "synthesize_fallback_template",
            "detail": f"Created clean {aspect} OOXML fallback template because /input/ lacked a .pptx template.",
        })

    installed_fonts = (tools.get("font_discovery") or {}).get("families") or []
    build_res = build_deck_from_plan(
        deck_plan=deck_plan,
        template_path=template_path,
        out_pptx_path=primary_pptx,
        work_dir=work_dir,
        installed_fonts=installed_fonts,
        force_stdlib=force_stdlib,
    )

    for extra_p in targets["extra_pptx"]:  # type: ignore[attr-defined]
        extra_p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(primary_pptx, extra_p)

    for remap in build_res["fonts"].get("remaps") or []:
        change_records.append({
            "scope": "typography",
            "action": "font_remap",
            "detail": f"{remap['requested']} -> {remap['mapped_to']} (installed font match)",
        })
    for cr_item in deck_plan.get("change_records") or []:
        if isinstance(cr_item, dict):
            change_records.append(cr_item)

    post = build_res["post_audit"]
    post_slides = post.get("slides") or []
    tpl_info = inspect_pptx(template_path)
    tpl_masters = {m["part"] for m in (tpl_info.get("masters") or [])}

    # Multi-axis audit
    used_masters = {s.get("master_part") for s in post_slides if s.get("master_part")}
    ph_slides = sum(1 for s in post_slides if s.get("placeholder_used_count", 0) > 0)
    non_cover_slides = [s for s in post_slides if s.get("layout_role") != "cover"]
    footer_ok_cnt = sum(1 for s in non_cover_slides if s.get("has_footer_or_number"))
    notes_ok_cnt = sum(1 for s in post_slides if s.get("speaker_notes"))

    overflow_slides = [s["slide_number"] for s in post_slides if s.get("overflow_shapes", 0) > 0]
    oob_slides = [s["slide_number"] for s in post_slides if s.get("out_of_bounds_shapes", 0) > 0]
    overlap_slides = [s["slide_number"] for s in post_slides if s.get("overlap_pairs", 0) > 0]
    tiny_font_slides = [
        s["slide_number"] for s in post_slides
        if s.get("min_font_pt") is not None and s["min_font_pt"] < 10.0
    ]

    max_dist = 0.0
    total_imgs = 0
    distorted_imgs: list[dict[str, Any]] = []
    for s in post_slides:
        for im in s.get("images") or []:
            total_imgs += 1
            d = im.get("distortion_pct")
            if d is not None:
                max_dist = max(max_dist, d)
                if d > 1.5:
                    distorted_imgs.append({"slide": s["slide_number"], "distortion_pct": d})

    build_warnings = [
        {"slide_number": bn["slide_number"], "warnings": bn["warnings"]}
        for bn in build_res.get("build_notes") or []
        if bn.get("warnings")
    ]
    for bw in build_warnings:
        for w in bw["warnings"]:
            if any(k in w for k in ("missing_figure", "conversion_unavailable", "rasterizer_unavailable")):
                uncertainty.append(f"slide_{bw['slide_number']}:{w}")

    # Evidence anchor check
    ev_audit = _verify_evidence_anchors(slides_spec, intake)
    if not ev_audit["all_grounded"]:
        uncertainty.append(
            f"evidence_anchor_gaps: ungrounded={len(ev_audit['ungrounded_anchors'])}, "
            f"missing={len(ev_audit['missing_anchor_slides'])}"
        )

    # Constraint checks (slide count & aspect ratio)
    target_sc = constraints.get("target_slide_count")
    sc_range = constraints.get("slide_count_range")
    sc_actual = len(post_slides)
    slide_count_ok = True
    if isinstance(target_sc, int) and sc_actual != target_sc:
        slide_count_ok = False
        uncertainty.append(f"slide_count_mismatch: expected={target_sc}, actual={sc_actual}")
    elif isinstance(sc_range, list) and len(sc_range) == 2:
        if not (sc_range[0] <= sc_actual <= sc_range[1]):
            slide_count_ok = False
            uncertainty.append(f"slide_count_out_of_range: expected={sc_range}, actual={sc_actual}")

    # Export render check
    render_audit = _run_export_render(
        pptx_path=primary_pptx,
        pdf_path=primary_pdf,
        previews_dir=out_dir / "previews",
        expected_slides=sc_actual,
        slide_titles=[s.get("title") or "" for s in post_slides],
        tools=tools,
    )
    if render_audit["status"] == "passed":
        for extra_pdf in targets["extra_pdf"]:  # type: ignore[attr-defined]
            extra_pdf.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(primary_pdf, extra_pdf)
    elif render_audit["status"] == "skipped_tool_missing":
        uncertainty.append("office_renderer_unavailable: soffice/libreoffice missing; PDF/PNG previews not rendered.")
    else:
        uncertainty.append(f"render_audit_{render_audit['status']}: {render_audit.get('notes')}")

    template_audit = {
        "template_file": intake.get("target_template") or template_path.name,
        "engine_used": build_res["engine"],
        "aspect_ratio": post["slide_size"]["aspect_ratio"],
        "masters_inherited": sorted(used_masters),
        "all_slides_inherit_template_master": bool(used_masters) and used_masters.issubset(tpl_masters),
        "placeholder_adoption_rate": round(ph_slides / sc_actual, 3) if sc_actual else 0.0,
        "broken_relationships": post.get("broken_relationships") or [],
    }
    layout_audit = {
        "slide_count": sc_actual,
        "slide_count_ok": slide_count_ok,
        "overflow_slides": overflow_slides,
        "out_of_bounds_slides": oob_slides,
        "overlap_slides": overlap_slides,
        "tiny_font_slides": tiny_font_slides,
        "footer_consistency_rate": round(footer_ok_cnt / len(non_cover_slides), 3) if non_cover_slides else 1.0,
        "speaker_notes_coverage_rate": round(notes_ok_cnt / sc_actual, 3) if sc_actual else 0.0,
        "fonts_resolved": build_res["fonts"],
        "slide_build_warnings": build_warnings,
    }
    figure_audit = {
        "embedded_image_count": total_imgs,
        "max_aspect_distortion_pct": round(max_dist, 3),
        "distorted_images": distorted_imgs,
    }

    audit_report = {
        "case_id": case_id,
        "template_audit": template_audit,
        "layout_audit": layout_audit,
        "figure_audit": figure_audit,
        "evidence_audit": ev_audit,
        "render_audit": render_audit,
    }
    dump_json_strict(out_dir / "audit_report.json", audit_report)

    # Determine honest status
    has_blocking = (
        not post.get("valid")
        or sc_actual == 0
        or bool(template_audit["broken_relationships"])
        or bool(distorted_imgs)
        or not ev_audit["all_grounded"]
        or render_audit["status"] in ("failed", "page_count_mismatch")
    )
    has_preview_gap = render_audit["status"] == "skipped_tool_missing"
    has_source_gap = any(
        a.startswith(("no_template_pptx", "missing_case_json", "slide_count_"))
        or "encrypted_pdf" in a
        or "ocr_required" in a
        or "missing_figure" in a
        or "conversion_unavailable" in a
        for a in uncertainty
    )
    status = "partial" if (has_blocking or has_preview_gap or has_source_gap) else "completed"

    # Build slide_map and human-readable evidence_mapping.md
    slide_map: list[dict[str, Any]] = []
    ev_lines = [
        f"# Slide-Level Evidence & Format Audit — `{case_id}`",
        "",
        f"- Deliverable PPTX: `{primary_pptx.name}` (`engine={build_res['engine']}`, `slides={sc_actual}`, `aspect={post['slide_size']['aspect_ratio']}`)",
        f"- Export Render Status: `{render_audit['status']}` (`pdf={Path(render_audit['pdf_path']).name if render_audit.get('pdf_path') else 'none'}`)",
        f"- Master Inheritance: `{template_audit['all_slides_inherit_template_master']}` | Max Figure Distortion: `{figure_audit['max_aspect_distortion_pct']}%` | Status: `{status}`",
        "",
        "| Slide | Layout | Title | Evidence Anchors | Figures | Overflow / Notes |",
        "|---:|---|---|---|---|---|",
    ]
    for idx, s_spec in enumerate(slides_spec[:sc_actual], start=1):
        ps = post_slides[idx - 1]
        anchors = [str(a) for a in (s_spec.get("evidence_anchors") or [])]
        figs = [Path(str(f.get("path", ""))).name for f in (s_spec.get("figures") or [])]
        slide_map.append({
            "slide_number": idx,
            "layout_name": ps.get("layout_name"),
            "layout_role": ps.get("layout_role"),
            "title": ps.get("title"),
            "claim": s_spec.get("claim") or s_spec.get("subtitle") or "",
            "figures": figs,
            "evidence_anchors": anchors,
            "has_speaker_notes": bool(ps.get("speaker_notes")),
            "overflow_shapes": ps.get("overflow_shapes", 0),
        })
        ev_lines.append(
            f"| {idx} | {ps.get('layout_name')} | {str(ps.get('title') or '').replace('|', '/')} | "
            f"{'; '.join(anchors) or 'none'} | {', '.join(figs) or '-'} | "
            f"ov={ps.get('overflow_shapes', 0)}, notes={'yes' if ps.get('speaker_notes') else 'no'} |"
        )
    if uncertainty:
        ev_lines.extend(["", "## Recorded Uncertainty & Deviations"])
        for u in sorted(set(uncertainty)):
            ev_lines.append(f"- `{u}`")
    (out_dir / "evidence_mapping.md").write_text("\n".join(ev_lines) + "\n", encoding="utf-8")

    # Assemble result.json covering dynamic output_contract
    deliverables: dict[str, Any] = {
        "pptx": str(primary_pptx),
        "pdf_preview": render_audit.get("pdf_path"),
        "png_previews": render_audit.get("png_previews") or [],
        "evidence_mapping": str(out_dir / "evidence_mapping.md"),
        "audit_report": str(out_dir / "audit_report.json"),
    }
    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "sources": [s["file"] for s in (intake.get("sources") or [])] + (
            [intake["starting_deck"]] if intake.get("starting_deck") else []
        ),
        "deliverables": deliverables,
        "pptx_path": str(primary_pptx),
        "pdf_path": render_audit.get("pdf_path"),
        "slide_count": sc_actual,
        "slide_map": slide_map,
        "evidence_mapping": slide_map,
        "template_audit": template_audit,
        "layout_audit": layout_audit,
        "figure_audit": figure_audit,
        "render_audit": render_audit,
        "uncertainty": sorted(set(uncertainty)),
        "change_records": change_records,
        "summary": (
            f"Generated {sc_actual}-slide editable PPTX ({build_res['engine']}) inheriting template "
            f"'{template_audit['template_file']}'; max figure aspect distortion={figure_audit['max_aspect_distortion_pct']}%; "
            f"render_status={render_audit['status']}."
        ),
    }

    if extra_fields_path and extra_fields_path.exists():
        extra_obj = load_json_strict(extra_fields_path)
        if isinstance(extra_obj, dict):
            for k, v in extra_obj.items():
                result[k] = v

    # Ensure every required output_contract key is present with sensible non-null value
    for req_k in contract.get("required_fields") or []:
        if req_k not in result or result[req_k] is None:
            if "note" in req_k.lower():
                result[req_k] = [ps.get("speaker_notes", "") for ps in post_slides]
            elif "slide" in req_k.lower() or "map" in req_k.lower() or "evidence" in req_k.lower():
                result[req_k] = slide_map
            elif "audit" in req_k.lower() or "report" in req_k.lower():
                result[req_k] = audit_report
            elif "pptx" in req_k.lower() or "deck" in req_k.lower():
                result[req_k] = str(primary_pptx)
            else:
                result[req_k] = result.get("summary", "")
    result["case_id"] = case_id

    dump_json_strict(out_dir / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Build/adapt academic PPTX and run audit + export checks.")
    parser.add_argument("--case", default="/input/case.json", help="Path to /input/case.json")
    parser.add_argument("--intake", default="/app/work/intake_report.json", help="Path to intake_report.json")
    parser.add_argument("--plan", default="/app/work/deck_plan.json", help="Path to deck_plan.json")
    parser.add_argument("--out-dir", default="/app/output", help="Output directory")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory")
    parser.add_argument("--extra-fields", default=None, help="Optional JSON of extra output_contract fields")
    parser.add_argument("--auto-adapt", action="store_true", help="Fallback to deck_plan_skeleton.json if --plan absent")
    parser.add_argument("--force-stdlib", action="store_true", help="Force pure-stdlib OOXML writer (testing/fallback)")
    args = parser.parse_args()

    res = run_build_and_audit(
        case_path=Path(args.case),
        intake_path=Path(args.intake),
        plan_path=Path(args.plan) if args.plan else None,
        out_dir=Path(args.out_dir),
        work_dir=Path(args.work_dir),
        extra_fields_path=Path(args.extra_fields) if args.extra_fields else None,
        auto_adapt=args.auto_adapt,
        force_stdlib=args.force_stdlib,
    )
    print(json.dumps({
        "case_id": res["case_id"],
        "status": res["status"],
        "slide_count": res.get("slide_count"),
        "pptx_path": res.get("pptx_path"),
        "render_status": (res.get("render_audit") or {}).get("status"),
        "uncertainty": res.get("uncertainty"),
    }, ensure_ascii=False, indent=2))
    return 0 if res["status"] != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
