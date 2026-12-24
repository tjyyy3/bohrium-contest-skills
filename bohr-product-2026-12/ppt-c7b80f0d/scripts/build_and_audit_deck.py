#!/usr/bin/env python3
"""Command 2: Build/adapt editable PPTX, render previews if tools exist, write evidence map, audit & validate."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from common import discover_system_fonts, read_json, write_json
from ooxml_pptx import build_pptx
from validate_output import audit_and_validate


def _render_previews(pptx_path: Path, previews_dir: Path) -> Dict[str, Any]:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return {
            "render_status": "tool_unavailable",
            "tool": None,
            "pdf_path": None,
            "png_paths": [],
            "note": "LibreOffice (soffice) is not installed in this environment; PDF/PNG rendering skipped honestly.",
        }

    previews_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(previews_dir), str(pptx_path)],
        capture_output=True, text=True, timeout=90,
    )
    pdf_path = previews_dir / f"{pptx_path.stem}.pdf"
    if proc.returncode != 0 or not pdf_path.exists() or pdf_path.stat().st_size == 0:
        return {
            "render_status": "render_failed",
            "tool": soffice,
            "pdf_path": None,
            "png_paths": [],
            "note": f"soffice failed rc={proc.returncode}: {(proc.stderr or proc.stdout)[:240]}",
        }

    png_paths: List[str] = []
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        prefix = previews_dir / "slide"
        p2 = subprocess.run(
            [pdftoppm, "-png", "-r", "150", str(pdf_path), str(prefix)],
            capture_output=True, text=True, timeout=90,
        )
        if p2.returncode == 0:
            png_paths = [str(p) for p in sorted(previews_dir.glob("slide*.png")) if p.stat().st_size > 0]

    if not png_paths:
        try:
            import fitz
            doc = fitz.open(str(pdf_path))
            for idx, page in enumerate(doc, start=1):
                pm = page.get_pixmap(dpi=150)
                out_png = previews_dir / f"slide-{idx:02d}.png"
                pm.save(str(out_png))
                png_paths.append(str(out_png))
            doc.close()
        except Exception:
            pass

    return {
        "render_status": "rendered" if png_paths else "pdf_only",
        "tool": soffice,
        "pdf_path": str(pdf_path),
        "png_paths": png_paths,
        "note": f"Rendered PDF ({pdf_path.name}) and {len(png_paths)} PNG slide previews.",
    }


def _write_evidence_markdown(deck_plan: Dict[str, Any], out_md: Path) -> None:
    meta = deck_plan.get("deck_meta", {})
    lines = [
        f"# Slide-Level Evidence Map: {meta.get('title', 'Academic Presentation')}",
        "",
        f"- Audience: `{meta.get('audience', 'unspecified')}` | Duration: `{meta.get('duration_min', 'unspecified')} min` | Slides: `{len(deck_plan.get('slides', []))}`",
        "",
        "| Slide | Role | Claim Title | Visual / Ref | Evidence Anchors | Uncertainty |",
        "|---|---|---|---|---|---|",
    ]
    for sl in deck_plan.get("slides", []):
        vis = sl.get("visual") or {}
        vis_str = f"{vis.get('ref_id', '-')} ({vis.get('kind', '-')})" if vis else "-"
        anc_strs = []
        for a in sl.get("evidence_anchors", []):
            anc_strs.append(f"`{a.get('source_file', '?')} p.{a.get('page', '?')}` {a.get('figure_or_table_id') or a.get('section', '')} [{a.get('claim_type', 'source')}]".strip())
        unc = ", ".join(sl.get("uncertainty") or []) or "none"
        lines.append(
            f"| {sl.get('slide_number')} | {sl.get('role', 'content')} | {str(sl.get('claim_title', '')).replace('|', '/')} | {vis_str} | {'; '.join(anc_strs) or 'MISSING'} | {unc} |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_qa_markdown(report: Dict[str, Any], render_info: Dict[str, Any], out_md: Path) -> None:
    lines = [
        f"# Presentation Audit & QA Report (`{report['case_id']}`)",
        "",
        f"- **Passed**: `{report['passed']}` (`strict={report['strict']}`)",
        f"- **Counts**: CRITICAL=`{report['counts']['CRITICAL']}`, MAJOR=`{report['counts']['MAJOR']}`, INFO=`{report['counts']['INFO']}`",
        f"- **PPTX Valid**: `{report['pptx_valid']}` | **Slides**: `{report['slide_count']}` | **Evidence Anchors**: `{report['total_evidence_anchors']}`",
        f"- **Render Status**: `{render_info.get('render_status')}` ({render_info.get('note', '')})",
        "",
        "## Findings",
    ]
    if not report["findings"]:
        lines.append("- No issues found.")
    else:
        for f in report["findings"]:
            sl = f"Slide {f['slide']}" if f.get("slide") is not None else "Deck"
            lines.append(f"- **[{f['severity']}]** `{f['code']}` ({sl}): {f['message']}")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_build_and_audit(
    input_dir: Path,
    work_dir: Path,
    output_dir: Path,
    engine: str = "auto",
    strict: bool = True,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    contract_plan = read_json(work_dir / "contract_plan.json") if (work_dir / "contract_plan.json").exists() else {"case_id": "unknown", "required_fields": [], "required_files": [], "constraints": {}, "output_pptx_name": "presentation.pptx"}
    intake_manifest = read_json(work_dir / "intake_manifest.json") if (work_dir / "intake_manifest.json").exists() else {"sources": [], "anomalies": [], "pptx_templates": []}
    tmpl_insp = read_json(work_dir / "template_inspection.json") if (work_dir / "template_inspection.json").exists() else {"pptx_files": []}
    deck_plan_path = work_dir / "deck_plan.json"
    if not deck_plan_path.exists():
        raise FileNotFoundError(f"Missing {deck_plan_path}; author deck_plan.json before running build_and_audit_deck.py")
    deck_plan = read_json(deck_plan_path)
    extra_fields = read_json(work_dir / "extra_fields.json") if (work_dir / "extra_fields.json").exists() else {}

    meta = deck_plan.setdefault("deck_meta", {})
    output_pptx_name = Path(meta.get("output_pptx_name") or contract_plan.get("output_pptx_name") or "presentation.pptx").name
    meta["output_pptx_name"] = output_pptx_name
    pptx_out_path = output_dir / output_pptx_name

    # Resolve template / starting deck path if any
    template_path: Optional[Path] = None
    template_info: Optional[Dict[str, Any]] = None
    req_tpl = meta.get("template_path")
    if req_tpl:
        cand = Path(req_tpl)
        if not cand.is_absolute():
            cand = input_dir / req_tpl
        if cand.exists():
            template_path = cand
    elif tmpl_insp.get("pptx_files"):
        first = tmpl_insp["pptx_files"][0]
        if first.get("valid"):
            template_path = Path(first["path"])
            template_info = first
            if not meta.get("template_mode"):
                meta["template_mode"] = "adapt_starting" if first.get("role_hint") == "starting_deck" else "from_template"

    if template_path and template_info is None:
        for pf in tmpl_insp.get("pptx_files", []):
            if Path(pf.get("path", "")) == template_path:
                template_info = pf
                break

    system_fonts = discover_system_fonts()
    build_report = build_pptx(
        deck_plan=deck_plan,
        output_path=pptx_out_path,
        template_path=template_path,
        template_info=template_info,
        system_fonts=system_fonts,
        engine=engine,
    )
    write_json(work_dir / "build_report.json", build_report)

    render_info = _render_previews(pptx_out_path, output_dir / "previews")

    # Build evidence map & render/version report
    evidence_map = []
    uncertainty_items: List[str] = list(intake_manifest.get("anomalies", []))
    if render_info["render_status"] != "rendered":
        uncertainty_items.append(f"preview_{render_info['render_status']}:{render_info['note']}")
    if template_info and template_info.get("missing_fonts"):
        uncertainty_items.append(f"missing_template_fonts:{template_info['missing_fonts']}")

    for sl in deck_plan.get("slides", []):
        for u in (sl.get("uncertainty") or []):
            if u not in uncertainty_items:
                uncertainty_items.append(u)
        evidence_map.append({
            "slide_number": sl.get("slide_number"),
            "role": sl.get("role", "content"),
            "claim_title": sl.get("claim_title", ""),
            "visual": sl.get("visual"),
            "evidence_anchors": sl.get("evidence_anchors", []),
            "speaker_notes_present": bool((sl.get("speaker_notes") or "").strip()),
            "uncertainty": sl.get("uncertainty") or [],
        })

    write_json(output_dir / "evidence_map.json", {"case_id": contract_plan["case_id"], "slides": evidence_map})
    _write_evidence_markdown(deck_plan, output_dir / "evidence_map.md")

    change_records: List[str] = list(deck_plan.get("change_records") or [])
    change_records.extend(build_report.get("adjustments") or [])
    change_records.append(f"Built editable PPTX ({output_pptx_name}) via {build_report['engine']} ({build_report['slide_count']} slides).")

    render_and_version = {
        "case_id": contract_plan["case_id"],
        "output_pptx": output_pptx_name,
        "engine": build_report["engine"],
        "template_used": str(template_path.name) if template_path else None,
        "template_mode": meta.get("template_mode", "clean_master"),
        "font_family": build_report["font_family"],
        "missing_fonts": template_info.get("missing_fonts", []) if template_info else [],
        "slide_dimensions_pt": [build_report["slide_width_pt"], build_report["slide_height_pt"]],
        "render": render_info,
        "change_records": change_records,
    }
    write_json(output_dir / "render_and_version_report.json", render_and_version)

    # Assemble result.json
    has_blocking = any(
        any(k in a for k in ("encrypted_pdf", "missing_paper_material", "unreadable_scan_page", "empty_source_file", "pdf_extractor_unavailable"))
        for a in intake_manifest.get("anomalies", [])
    )
    total_pages = sum(int(s.get("page_count", 0)) for s in intake_manifest.get("sources", []))
    initial_status = deck_plan.get("status") or ("cannot_determine" if total_pages == 0 else ("partial" if has_blocking else "completed"))

    result_obj: Dict[str, Any] = {
        "case_id": contract_plan["case_id"],
        "status": initial_status,
        "sources": [s["relpath"] for s in intake_manifest.get("sources", [])],
        "output_pptx": output_pptx_name,
        "slide_count": len(deck_plan.get("slides", [])),
        "slides": [
            {
                "slide_number": sl.get("slide_number"),
                "role": sl.get("role", "content"),
                "claim_title": sl.get("claim_title", ""),
                "bullets": sl.get("bullets", []),
                "speaker_notes": sl.get("speaker_notes", ""),
                "visual": sl.get("visual"),
                "evidence_anchors": sl.get("evidence_anchors", []),
            }
            for sl in deck_plan.get("slides", [])
        ],
        "evidence_map": evidence_map,
        "render_report": render_and_version,
        "uncertainty": sorted(set(uncertainty_items)),
        "change_records": change_records,
    }
    for k, v in extra_fields.items():
        result_obj[k] = v
    for rf in contract_plan.get("required_fields", []):
        if rf not in result_obj:
            if rf == "previews":
                result_obj[rf] = render_info.get("png_paths") or ([render_info["pdf_path"]] if render_info.get("pdf_path") else [])
            elif rf == "deck_title":
                result_obj[rf] = meta.get("title", "")

    write_json(output_dir / "result.json", result_obj)

    # Run validation; downgrade status honestly if CRITICAL findings exist
    val_report = audit_and_validate(input_dir, work_dir, output_dir, strict=strict)
    if val_report["counts"]["CRITICAL"] > 0 and result_obj["status"] in ("completed", "success"):
        result_obj["status"] = "partial"
        if "critical_validation_findings_present" not in result_obj["uncertainty"]:
            result_obj["uncertainty"].append("critical_validation_findings_present")
        write_json(output_dir / "result.json", result_obj)
        val_report = audit_and_validate(input_dir, work_dir, output_dir, strict=strict)

    _write_qa_markdown(val_report, render_info, output_dir / "qa_report.md")
    return val_report


def main() -> int:
    ap = argparse.ArgumentParser(description="Build editable PPTX, render previews, and validate deliverables.")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--engine", choices=("auto", "python-pptx", "stdlib"), default="auto")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    report = run_build_and_audit(
        input_dir=Path(args.input_dir),
        work_dir=Path(args.work_dir),
        output_dir=Path(args.output_dir),
        engine=args.engine,
        strict=args.strict,
    )
    print(json.dumps({
        "passed": report["passed"],
        "counts": report["counts"],
        "slide_count": report["slide_count"],
        "pptx_valid": report["pptx_valid"],
    }, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
