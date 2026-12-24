#!/usr/bin/env python3
"""2-Command runtime orchestrator (`prepare` and `finalize`) for ppt-6ad93034."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from layout_audit import audit_pptx_deck, compute_deck_diff
from material_parser import parse_input_bundle, safe_read_json
from ooxml_pptx import build_or_edit_pptx, inspect_pptx
from validate_output import validate_output

try:
    import fitz  # type: ignore
    HAS_FITZ = True
except Exception:
    fitz = None
    HAS_FITZ = False


def _render_pdf_and_previews(pptx_path: Path, out_dir: Path, skip_render: bool = False) -> Dict[str, Any]:
    """Export PPTX -> PDF via LibreOffice and PDF -> PNG previews if tools exist."""
    if skip_render or os.environ.get("PPT_SKIP_RENDER") == "1":
        return {
            "pdf_path": None,
            "preview_images": [],
            "render_status": "skipped_by_flag",
            "tool": None,
            "notes": "Rendering skipped by flag/environment setting.",
        }

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return {
            "pdf_path": None,
            "preview_images": [],
            "render_status": "tool_unavailable",
            "tool": None,
            "notes": "soffice/libreoffice not found in PATH; PDF/PNG preview not rendered.",
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_expected = out_dir / f"{pptx_path.stem}.pdf"
    previews_dir = out_dir / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as lo_prof:
        prof_uri = Path(lo_prof).resolve().as_uri()
        cmd = [
            soffice,
            "--headless",
            "--norestore",
            f"-env:UserInstallation={prof_uri}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(pptx_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except Exception as exc:
            return {
                "pdf_path": None,
                "preview_images": [],
                "render_status": "render_error",
                "tool": soffice,
                "notes": f"LibreOffice invocation failed: {exc}",
            }

    if proc.returncode != 0 or not pdf_expected.exists():
        return {
            "pdf_path": None,
            "preview_images": [],
            "render_status": "render_error",
            "tool": soffice,
            "notes": f"LibreOffice conversion failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[:400]}",
        }

    preview_images: List[str] = []
    png_tool = None
    if HAS_FITZ:
        try:
            doc = fitz.open(str(pdf_expected))
            for idx, page in enumerate(doc, start=1):
                pix = page.get_pixmap(dpi=150)
                png_p = previews_dir / f"slide-{idx:02d}.png"
                pix.save(str(png_p))
                preview_images.append(str(png_p))
            doc.close()
            png_tool = "pymupdf"
        except Exception:
            preview_images = []

    if not preview_images:
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            prefix = previews_dir / "slide"
            try:
                p_res = subprocess.run([pdftoppm, "-png", "-r", "150", str(pdf_expected), str(prefix)], capture_output=True, text=True, timeout=90)
                if p_res.returncode == 0:
                    preview_images = [str(p) for p in sorted(previews_dir.glob("slide-*.png"))]
                    png_tool = "pdftoppm"
            except Exception:
                pass

    return {
        "pdf_path": str(pdf_expected),
        "preview_images": preview_images,
        "render_status": "ok",
        "tool": soffice,
        "png_tool": png_tool,
        "page_count": len(preview_images) if preview_images else None,
    }


def _render_brief_md(brief: Dict[str, Any]) -> str:
    lines: List[str] = [
        f"# Academic Presentation Brief (`{brief['case_id']}`)",
        "",
        f"- **Mode**: `{brief['mode']}`",
        f"- **Audience**: {brief['audience']}",
        f"- **Duration (min)**: {brief.get('duration_minutes')}",
        f"- **Target Slide Count**: {brief.get('target_slide_count')}",
        f"- **Language**: {brief['language']}",
        f"- **Template PPTX**: `{brief.get('template_path')}`",
        f"- **Starting Deck PPTX**: `{brief.get('starting_deck_path')}`",
        f"- **Output Contract ({brief['contract_kind']})**: `{list(brief['contract_fields'].keys())}`",
        "",
    ]
    if not brief["case_valid"]:
        lines.append(f"> **INPUT ERROR**: `case.json` error: `{brief['case_error']}`")
        lines.append("")

    if brief["pptx_files"]:
        lines.append("## Detected PPTX Files")
        for pf in brief["pptx_files"]:
            ins = pf["inspection"]
            lines.append(f"### `{pf['rel_path']}` (role=`{pf['role']}`, slides={ins['slide_count']}, size={ins['slide_size_in']['width']}x{ins['slide_size_in']['height']} in)")
            lines.append(f"- Theme fonts: major=`{ins['theme']['major_font']}`, minor=`{ins['theme']['minor_font']}`")
            lines.append(f"- Layouts: {[l['name'] for l in ins['layouts']]}")
            for sl in ins["slides"]:
                lines.append(f"- **Slide {sl['slide_index']}** (`{sl['layout_name']}`)")
                for sh in sl["shapes"]:
                    preview = (sh.get("text") or "").replace("\n", " / ")[:120]
                    if sh.get("kind") == "picture":
                        lines.append(f"  - `[pic]` name=`{sh['name']}` px={sh.get('pixel_size')} part=`{sh.get('media_part')}`")
                    elif sh.get("kind") == "table":
                        lines.append(f"  - `[table]` name=`{sh['name']}` rows={len(sh.get('rows', []))}")
                    else:
                        lines.append(f"  - `[{sh.get('ph_type') or sh.get('kind')}]` name=`{sh['name']}` id=`{sh['id']}`: {preview!r}")
                if sl.get("notes"):
                    lines.append(f"  - `[notes]`: {sl['notes'][:120]!r}")
        lines.append("")

    lines.append("## Indexed Sources")
    for s in brief["sources"]:
        lines.append(f"- `{s.get('material_id')}` ({s.get('kind')}, status=`{s.get('parse_status')}`)")
        if s.get("excerpt"):
            lines.append(f"  Excerpt: {s['excerpt'][:300].replace(chr(10), ' ')}")
    lines.append("")

    if brief["images"]:
        lines.append("## Available Figures / Images")
        for im in brief["images"]:
            lines.append(f"- `{im['path']}` (px={im['pixel_size']}, bytes={im['bytes']})")
        lines.append("")

    fi = brief["fact_index"]
    lines.append("## Fact & Reference Anchor Index")
    lines.append(f"- Figures/Tables/Eqs mentioned: {fi['labels'][:30]}")
    lines.append(f"- Indexed numbers/units (sample): {fi['numbers'][:40]}")
    return "\n".join(lines) + "\n"


def _build_plan_template(brief: Dict[str, Any]) -> Dict[str, Any]:
    mode = brief["mode"]
    tpl: Dict[str, Any] = {
        "case_id": brief["case_id"],
        "mode": mode,
        "audience": brief["audience"],
        "duration_minutes": brief.get("duration_minutes"),
        "target_slide_count": brief.get("target_slide_count"),
        "language": brief["language"],
        "template_path": brief.get("template_path"),
        "starting_deck_path": brief.get("starting_deck_path"),
        "content_map": [],
        "change_records": [],
        "exceptions": [],
        "uncertainties": [],
        "extra_contract_fields": {},
    }
    if mode == "edit" and brief.get("starting_deck_path"):
        sd = next((pf["inspection"] for pf in brief["pptx_files"] if pf["path"] == brief["starting_deck_path"]), None)
        n_slides = sd["slide_count"] if sd else 0
        tpl["operations"] = [{"action": "keep", "slide_index": i} for i in range(1, n_slides + 1)]
        tpl["slides"] = []
    else:
        n = int(brief["target_slide_count"]) if str(brief.get("target_slide_count") or "").isdigit() else 5
        slides = []
        for i in range(1, max(1, n) + 1):
            role = "title" if i == 1 else ("conclusion" if i == n else f"section_{i}")
            layout = "title" if i == 1 else "title_and_content"
            slides.append({
                "slide_no": i,
                "role": role,
                "layout": layout,
                "title": f"Slide {i} Title",
                "bullets": [],
                "images": [],
                "tables": [],
                "notes": "",
                "evidence_sources": [],
            })
        tpl["slides"] = slides
        tpl["operations"] = []
    return tpl


def cmd_prepare(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case) if args.case else (input_dir / "case.json")
    task_path = Path(args.task) if args.task else (input_dir / "task.md")

    brief = parse_input_bundle(input_dir, case_path=case_path, task_path=task_path)
    brief["input_dir"] = str(input_dir)
    (work_dir / "material_brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
    (work_dir / "material_brief.md").write_text(_render_brief_md(brief), encoding="utf-8")

    if brief.get("starting_deck_path"):
        sd_p = Path(brief["starting_deck_path"])
        if sd_p.exists():
            snap = inspect_pptx(sd_p)
            (work_dir / "baseline_snapshot.json").write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")

    plan_tpl = _build_plan_template(brief)
    (work_dir / "slide_plan_template.json").write_text(json.dumps(plan_tpl, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "status": "prepared" if brief["case_valid"] else "input_error",
        "case_id": brief["case_id"],
        "mode": brief["mode"],
        "template_path": brief.get("template_path"),
        "starting_deck_path": brief.get("starting_deck_path"),
        "sources_count": len(brief["sources"]),
        "brief_md": str(work_dir / "material_brief.md"),
        "plan_template": str(work_dir / "slide_plan_template.json"),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case) if args.case else None

    brief_path = work_dir / "material_brief.json"
    if brief_path.exists():
        brief, _ = safe_read_json(brief_path)
    else:
        brief = None

    if not isinstance(brief, dict):
        in_dir = Path(args.input_dir) if args.input_dir else (case_path.parent if case_path else Path("/input"))
        brief = parse_input_bundle(in_dir, case_path=case_path)

    case_id = brief.get("case_id", "UNKNOWN")
    contract_fields: Dict[str, str] = brief.get("contract_fields") or {}
    sources = brief.get("sources") or []
    input_dir = Path(brief.get("input_dir") or (case_path.parent if case_path else "/input"))

    plan_path = Path(args.plan) if args.plan else (work_dir / "slide_plan.json")
    plan_obj: Any = {}
    plan_err: Optional[str] = None
    if plan_path.exists():
        plan_obj, plan_err = safe_read_json(plan_path)
        if not isinstance(plan_obj, dict):
            plan_obj = {}

    baseline_path = work_dir / "baseline_snapshot.json"
    baseline_snap = None
    if baseline_path.exists():
        b_data, _ = safe_read_json(baseline_path)
        if isinstance(b_data, dict):
            baseline_snap = b_data

    exceptions: List[Any] = list(plan_obj.get("exceptions") or [])
    uncertainties: List[Any] = list(plan_obj.get("uncertainties") or [])
    change_records: List[Any] = list(plan_obj.get("change_records") or [])

    # Handle case.json invalid / missing
    if not brief.get("case_valid"):
        err_msg = f"Invalid or missing case.json: {brief.get('case_error')}"
        exceptions.append(err_msg)
        uncertainties.append(err_msg)
        res = _assemble_result(
            case_id=case_id,
            status="input_error",
            contract_fields=contract_fields,
            editable_source={"path": None, "format": "pptx"},
            export_artifact={"pdf_path": None, "preview_images": [], "render_status": "skipped_input_error"},
            content_map=[],
            compliance_checks={"passed": False, "reason": err_msg},
            exceptions=exceptions,
            sources=sources,
            uncertainties=uncertainties,
            change_records=change_records,
            plan_obj=plan_obj,
        )
        return _write_and_validate(res, out_dir, case_path)

    # Handle insufficient evidence
    has_plan_content = bool(plan_obj.get("slides")) or bool(plan_obj.get("operations"))
    if not brief.get("has_usable_material") and not has_plan_content:
        msg = "No readable research material or starting deck found in input directory."
        exceptions.append(msg)
        uncertainties.append(msg)
        res = _assemble_result(
            case_id=case_id,
            status="insufficient_evidence",
            contract_fields=contract_fields,
            editable_source={"path": None, "format": "pptx"},
            export_artifact={"pdf_path": None, "preview_images": [], "render_status": "skipped_insufficient_evidence"},
            content_map=[],
            compliance_checks={"passed": False, "reason": msg},
            exceptions=exceptions,
            sources=sources,
            uncertainties=uncertainties,
            change_records=change_records,
            plan_obj=plan_obj,
        )
        return _write_and_validate(res, out_dir, case_path)

    # If no slide_plan.json provided, fall back to slide_plan_template.json and mark partial
    missing_plan = False
    if not plan_path.exists() or plan_err is not None:
        missing_plan = True
        tpl_p = work_dir / "slide_plan_template.json"
        if tpl_p.exists():
            tpl_obj, _ = safe_read_json(tpl_p)
            if isinstance(tpl_obj, dict):
                plan_obj = tpl_obj
        exceptions.append(f"Missing or invalid slide plan ({plan_path}); fell back to template skeleton.")
        uncertainties.append("Slide plan was not populated by agent; output requires completion.")

    template_path = Path(plan_obj["template_path"]) if plan_obj.get("template_path") else (Path(brief["template_path"]) if brief.get("template_path") else None)
    starting_deck_path = Path(plan_obj["starting_deck_path"]) if plan_obj.get("starting_deck_path") else (Path(brief["starting_deck_path"]) if brief.get("starting_deck_path") else None)

    pptx_out = out_dir / "presentation.pptx"
    build_res = build_or_edit_pptx(
        plan_obj,
        pptx_out,
        template_path=template_path,
        starting_deck_path=starting_deck_path,
        base_dir=input_dir,
    )
    for w in build_res.get("warnings") or []:
        exceptions.append(w)
        uncertainties.append(w)

    target_sc = plan_obj.get("target_slide_count") or brief.get("target_slide_count")
    audit_res = audit_pptx_deck(
        pptx_out,
        fact_index=brief.get("fact_index"),
        target_slide_count=target_sc,
        baseline_snapshot=baseline_snap,
    )
    diff_res = compute_deck_diff(baseline_snap, build_res["final_inspection"])

    export_res = _render_pdf_and_previews(pptx_out, out_dir, skip_render=args.skip_render)
    if export_res["render_status"] != "ok":
        msg = export_res.get("notes") or f"Render status: {export_res['render_status']}"
        exceptions.append(msg)
        uncertainties.append(msg)

    non_ok_sources = [
        s.get("material_id")
        for s in sources
        if isinstance(s, dict) and s.get("parse_status") not in ("ok", "inline", None)
    ]
    if non_ok_sources:
        msg = f"Unreadable or partial source files: {non_ok_sources}"
        if msg not in uncertainties:
            uncertainties.append(msg)

    # Build content_map from plan + final inspection
    content_map = list(plan_obj.get("content_map") or [])
    if not content_map:
        plan_slides = {int(s.get("slide_no", i + 1)): s for i, s in enumerate(plan_obj.get("slides") or []) if isinstance(s, dict)}
        for sl in build_res["final_inspection"]["slides"]:
            idx = sl["slide_index"]
            ps = plan_slides.get(idx, {})
            texts = [sh.get("text", "") for sh in sl["shapes"] if sh.get("text")]
            content_map.append({
                "slide_index": idx,
                "role": ps.get("role", sl.get("layout_name", "")),
                "title": ps.get("title") or (texts[0] if texts else ""),
                "evidence_sources": ps.get("evidence_sources", []),
                "has_notes": bool(str(sl.get("notes", "")).strip()),
            })

    if not change_records:
        change_records.append({
            "action": f"build_or_edit ({build_res['mode']})",
            "slide_count": build_res["final_inspection"]["slide_count"],
            "template_preserved": template_path is not None or starting_deck_path is not None,
        })

    editable_source = {
        "path": str(pptx_out),
        "format": "pptx",
        "mode": build_res["mode"],
        "slide_count": build_res["final_inspection"]["slide_count"],
        "template_used": str(template_path) if template_path else None,
        "starting_deck_used": str(starting_deck_path) if starting_deck_path else None,
        "python_pptx_verified": build_res.get("python_pptx_verified"),
    }

    compliance_checks = {
        "layout_audit": audit_res,
        "page_diff": diff_res,
        "passed": audit_res["passed"] and export_res["render_status"] == "ok" and not missing_plan,
    }

    # Honest status determination
    if missing_plan or not audit_res["passed"] or export_res["render_status"] != "ok" or non_ok_sources:
        status = "partial"
    else:
        status = "completed"

    res = _assemble_result(
        case_id=case_id,
        status=status,
        contract_fields=contract_fields,
        editable_source=editable_source,
        export_artifact=export_res,
        content_map=content_map,
        compliance_checks=compliance_checks,
        exceptions=exceptions,
        sources=sources,
        uncertainties=uncertainties,
        change_records=change_records,
        plan_obj=plan_obj,
    )
    return _write_and_validate(res, out_dir, case_path)


def _assemble_result(
    case_id: str,
    status: str,
    contract_fields: Dict[str, str],
    editable_source: Dict[str, Any],
    export_artifact: Dict[str, Any],
    content_map: Any,
    compliance_checks: Dict[str, Any],
    exceptions: List[Any],
    sources: List[Any],
    uncertainties: List[Any],
    change_records: List[Any],
    plan_obj: Dict[str, Any],
) -> Dict[str, Any]:
    base: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "editable_source": editable_source,
        "export_artifact": export_artifact,
        "content_map": content_map,
        "compliance_checks": compliance_checks,
        "exceptions": exceptions,
        "sources": sources,
        "uncertainties": uncertainties,
        "change_records": change_records,
    }
    extra = plan_obj.get("extra_contract_fields") if isinstance(plan_obj.get("extra_contract_fields"), dict) else {}
    for k in contract_fields:
        if k not in base:
            if k in plan_obj and plan_obj[k] is not None:
                base[k] = plan_obj[k]
            elif k in extra:
                base[k] = extra[k]
            elif k in ("slide_deck", "presentation", "deliverable"):
                base[k] = editable_source
            elif k in ("evidence_map", "claim_source_map", "plan"):
                base[k] = content_map
            elif k in ("audit", "checks", "page_diff"):
                base[k] = compliance_checks
            else:
                base[k] = None
    return base


def _write_and_validate(res: Dict[str, Any], out_dir: Path, case_path: Optional[Path]) -> int:
    result_path = out_dir / "result.json"
    result_path.write_text(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    ok, errors, warnings, code = validate_output(result_path, case_path=case_path, out_dir=out_dir)
    print(json.dumps({
        "ok": ok,
        "status": res["status"],
        "result_path": str(result_path),
        "pptx_path": (res.get("editable_source") or {}).get("path"),
        "pdf_path": (res.get("export_artifact") or {}).get("pdf_path"),
        "errors": errors,
        "warnings": warnings,
    }, ensure_ascii=False, indent=2))
    return code


def main() -> None:
    parser = argparse.ArgumentParser(description="ppt-6ad93034 academic PPT workflow CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare", help="Inspect /input materials, PPTX templates/decks, and generate brief.")
    p_prep.add_argument("--case", default="/input/case.json")
    p_prep.add_argument("--task", default="/input/task.md")
    p_prep.add_argument("--input-dir", default="/input")
    p_prep.add_argument("--work-dir", default="/app/work")

    p_fin = sub.add_parser("finalize", help="Build/edit PPTX, run layout/grounding audit, render previews, and validate.")
    p_fin.add_argument("--case", default="/input/case.json")
    p_fin.add_argument("--input-dir", default=None)
    p_fin.add_argument("--work-dir", default="/app/work")
    p_fin.add_argument("--out-dir", default="/app/output")
    p_fin.add_argument("--plan", default="/app/work/slide_plan.json")
    p_fin.add_argument("--skip-render", action="store_true", help="Skip LibreOffice PDF/PNG rendering (records honest skip)")

    args = parser.parse_args()
    if args.command == "prepare":
        sys.exit(cmd_prepare(args))
    elif args.command == "finalize":
        sys.exit(cmd_finalize(args))


if __name__ == "__main__":
    main()
