#!/usr/bin/env python3
"""case_intake.py - Harbor case inventory, integrity check, image inspect, and literal-table extractor.

Usage:
  python3 -B /skills/weekly-skill/scripts/case_intake.py \
    --case /input/case.json --task /input/task.md --work /app/work --out /app/output

Reads case.json, task.md, material.json, declared images, tables, and PDFs without
fabricating missing artifacts. Writes:
  - <work>/intake_manifest.json
  - <work>/inspect_<stem>.json (for each readable image)
  - <work>/extracted_tables.json (verbatim literal tables & missing table IDs)
  - <out>/result.json (honest initial partial/insufficient_evidence draft if absent)
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import hashlib
import importlib.util
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import chart_tool  # noqa: E402

SCHEMA_VERSION = "1.0"
ENVELOPE_KEYS = {"case_id", "status", "status_reason", "result", "claims", "uncertainties"}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_stem(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "image"


def _resolve_input_path(raw: str, case_dir: Path) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    direct = case_dir / p
    if direct.exists():
        return direct
    for sub in ("artifacts", "materials", "data"):
        cand = case_dir / sub / p
        if cand.exists():
            return cand
    return direct


def _collect_image_specs(case: dict) -> list[dict]:
    specs = []
    seen = set()

    def _add(file_ref: str, expected_sha: str | None = None, role: str = "declared_image"):
        key = str(file_ref).strip()
        if not key or key in seen:
            return
        seen.add(key)
        specs.append({
            "file": key,
            "expected_sha256": expected_sha,
            "role": role,
        })

    scope = case.get("organizer_supplied_scope")
    if isinstance(scope, dict):
        for item in scope.get("required_actual_image_files", []) or []:
            if isinstance(item, dict) and item.get("file"):
                _add(str(item["file"]), item.get("sha256"), "required_actual_image_file")
            elif isinstance(item, str):
                _add(item, None, "required_actual_image_file")

    mats = case.get("materials")
    if isinstance(mats, dict):
        for item in mats.get("images", []) or []:
            if isinstance(item, dict) and (item.get("file") or item.get("path")):
                _add(str(item.get("file") or item.get("path")), item.get("sha256"), "materials.images")
            elif isinstance(item, str):
                _add(item, None, "materials.images")

    for key in ("images", "figures"):
        val = case.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict) and (item.get("file") or item.get("path")):
                    _add(str(item.get("file") or item.get("path")), item.get("sha256"), key)
                elif isinstance(item, str):
                    _add(item, None, key)

    return specs


def _collect_table_specs(case: dict) -> tuple[list[str], list[str]]:
    """Return (declared_table_files, required_table_ids)."""
    files = []
    seen_files = set()
    table_ids = []
    seen_ids = set()

    def _add_file(val: str):
        s = str(val).strip()
        if s and s not in seen_files:
            seen_files.add(s)
            files.append(s)

    def _add_id(val: str):
        s = str(val).strip()
        if s and s not in seen_ids:
            seen_ids.add(s)
            table_ids.append(s)

    scope = case.get("organizer_supplied_scope")
    if isinstance(scope, dict):
        for tid in scope.get("required_literal_source_table_ids", []) or []:
            if isinstance(tid, str):
                _add_id(tid)

    mats = case.get("materials")
    if isinstance(mats, dict):
        for item in mats.get("tables", []) or []:
            if isinstance(item, dict):
                if item.get("file") or item.get("path"):
                    _add_file(str(item.get("file") or item.get("path")))
                if item.get("id") or item.get("table_id"):
                    _add_id(str(item.get("id") or item.get("table_id")))
            elif isinstance(item, str):
                if any(item.lower().endswith(ext) for ext in (".json", ".csv", ".txt", ".md")):
                    _add_file(item)
                else:
                    _add_id(item)

    if isinstance(case.get("material_file"), str):
        _add_file(case["material_file"])

    return files, table_ids


def _extract_literal_tables_from_obj(obj, required_ids: list[str]) -> tuple[dict, list[dict]]:
    """Recursively locate records matching required_ids and table-like structures verbatim."""
    found_by_id: dict[str, list] = {}
    table_like_records: list[dict] = []
    req_set = set(required_ids)

    def _walk(node, path: str):
        if isinstance(node, dict):
            # Direct key match in dict (e.g. {"C01-P003": {...}})
            for k, v in node.items():
                if k in req_set:
                    found_by_id.setdefault(k, []).append({"path": path + f".{k}", "record": v})
            # Value match for id fields
            node_id = None
            for id_key in ("id", "paragraph_id", "table_id", "source_id", "block_id"):
                val = node.get(id_key)
                if isinstance(val, str) and val in req_set:
                    node_id = val
                    found_by_id.setdefault(val, []).append({"path": path, "record": node})
                    break
            # General table-like object detection
            if any(k in node for k in ("rows", "headers", "columns", "table", "cells")) or (
                str(node.get("type", "")).lower() == "table"
            ):
                table_like_records.append({"path": path, "id": node_id, "record": node})
            for k, v in node.items():
                if k not in req_set:
                    _walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                _walk(item, f"{path}[{idx}]")

    _walk(obj, "$")
    return found_by_id, table_like_records


def _parse_csv_verbatim(path: Path) -> dict:
    with path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    return {
        "file": str(path),
        "n_rows": len(rows),
        "headers": rows[0] if rows else [],
        "rows": rows[1:] if len(rows) > 1 else [],
    }


def _extract_contract_fields(case: dict) -> list[str]:
    for k in ("output_contract", "output_fields", "required_outputs", "outputs"):
        c = case.get(k)
        if isinstance(c, list):
            return [str(x) for x in c if isinstance(x, str)]
        if isinstance(c, dict):
            req = c.get("required")
            if isinstance(req, list):
                return [str(x) for x in req if isinstance(x, str)]
            return [str(x) for x in c.keys()]
    return []


def _runtime_capabilities() -> dict:
    return {
        "pillow": importlib.util.find_spec("PIL") is not None,
        "pypdf": importlib.util.find_spec("pypdf") is not None,
        "pymupdf": importlib.util.find_spec("fitz") is not None,
        "pdftotext": shutil.which("pdftotext"),
        "pdftoppm": shutil.which("pdftoppm"),
        "tesseract": shutil.which("tesseract"),
    }


def run_intake(
    case_path: Path,
    task_path: Path,
    work_dir: Path,
    out_dir: Path,
    init_result: bool = True,
) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not case_path.exists():
        raise chart_tool.ChartToolError(f"case file not found: {case_path}")
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise chart_tool.ChartToolError(f"case.json is not valid JSON: {exc}")
    if not isinstance(case, dict):
        raise chart_tool.ChartToolError("case.json must be a JSON object")

    case_dir = case_path.resolve().parent
    case_id = str(case.get("case_id", ""))
    task_text = ""
    if task_path.exists():
        task_text = task_path.read_text(encoding="utf-8")

    contract_fields = _extract_contract_fields(case)
    img_specs = _collect_image_specs(case)
    table_files, required_table_ids = _collect_table_specs(case)

    # Auto-discover material.json alongside case.json if present
    default_material = case_dir / "material.json"
    if default_material.exists() and "material.json" not in table_files and str(default_material) not in table_files:
        table_files.insert(0, str(default_material))

    sources_log = []
    uncertainties = []
    images_report = []

    if task_path.exists():
        sources_log.append({
            "id": "task_md",
            "path": str(task_path),
            "read_scope": f"full text ({len(task_text)} chars)",
            "status": "read",
        })
    sources_log.append({
        "id": "case_json",
        "path": str(case_path),
        "read_scope": "full JSON metadata and task contract",
        "status": "read",
    })

    # Process images
    n_images_ok = 0
    for spec in img_specs:
        rel = spec["file"]
        resolved = _resolve_input_path(rel, case_dir)
        entry = {
            "declared_file": rel,
            "resolved_path": str(resolved),
            "role": spec["role"],
            "expected_sha256": spec["expected_sha256"],
            "exists": resolved.exists(),
        }
        if not resolved.exists():
            entry["status"] = "missing"
            images_report.append(entry)
            sources_log.append({
                "id": rel,
                "path": str(resolved),
                "read_scope": "not found on disk",
                "status": "missing",
            })
            uncertainties.append({
                "item": f"Missing required image: {rel}",
                "reason": f"File does not exist at {resolved}",
                "impact": "Cannot read pixels, axes, legends, or values from this image.",
            })
            continue

        actual_sha = _sha256_file(resolved)
        sha_match = None if not spec["expected_sha256"] else (actual_sha.lower() == spec["expected_sha256"].lower())
        entry["actual_sha256"] = actual_sha
        entry["size_bytes"] = resolved.stat().st_size
        entry["sha256_match"] = sha_match
        if sha_match is False:
            uncertainties.append({
                "item": f"SHA-256 mismatch on {rel}",
                "reason": f"expected {spec['expected_sha256']}, got {actual_sha}",
                "impact": "Input file differs from declared manifest hash; verify source integrity.",
            })

        try:
            inspect_info = chart_tool.inspect_image_data(resolved)
            inspect_out = work_dir / f"inspect_{_safe_stem(Path(rel).stem)}.json"
            inspect_out.write_text(json.dumps(inspect_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            entry["status"] = "inspected"
            entry["inspect_file"] = str(inspect_out)
            entry["width"] = inspect_info["width"]
            entry["height"] = inspect_info["height"]
            entry["format"] = inspect_info["format"]
            entry["dark_row_candidates"] = inspect_info["dark_row_candidates"][:6]
            entry["dark_col_candidates"] = inspect_info["dark_col_candidates"][:6]
            entry["candidate_plot_box"] = inspect_info["candidate_plot_box"]
            entry["top_color_clusters"] = inspect_info["color_clusters"][:8]
            # If decoded via Pillow (non-PNG or 16-bit/interlaced), write a stdlib-friendly PNG copy under work/
            if inspect_info["format"] != "PNG-8bit-noninterlaced":
                w, h, rgb, _ = chart_tool.load_image_rgb(resolved)
                conv_path = work_dir / f"converted_{_safe_stem(Path(rel).stem)}.png"
                chart_tool.encode_png_rgb(conv_path, w, h, rgb)
                entry["working_png"] = str(conv_path)
            n_images_ok += 1
            sources_log.append({
                "id": rel,
                "path": str(resolved),
                "read_scope": f"full image inspected ({inspect_info['width']}x{inspect_info['height']})",
                "status": "read" if sha_match is not False else "sha256_mismatch",
            })
        except chart_tool.ChartToolError as exc:
            entry["status"] = "unreadable"
            entry["error"] = str(exc)
            sources_log.append({
                "id": rel,
                "path": str(resolved),
                "read_scope": str(exc),
                "status": "unreadable",
            })
            uncertainties.append({
                "item": f"Unreadable image: {rel}",
                "reason": str(exc),
                "impact": "Image could not be decoded for pixel inspection or calibration.",
            })
        images_report.append(entry)

    # Process tables / material.json
    found_tables_by_id: dict[str, list] = {}
    all_table_like: list[dict] = []
    csv_tables: list[dict] = []
    table_files_report = []

    for tf in table_files:
        resolved = _resolve_input_path(tf, case_dir)
        if not resolved.exists():
            table_files_report.append({"file": tf, "resolved_path": str(resolved), "status": "missing"})
            sources_log.append({
                "id": tf,
                "path": str(resolved),
                "read_scope": "not found on disk",
                "status": "missing",
            })
            uncertainties.append({
                "item": f"Missing table/material file: {tf}",
                "reason": f"File does not exist at {resolved}",
                "impact": "Literal table cross-check unavailable.",
            })
            continue
        if resolved.suffix.lower() == ".csv":
            parsed = _parse_csv_verbatim(resolved)
            csv_tables.append(parsed)
            table_files_report.append({"file": tf, "resolved_path": str(resolved), "status": "read", "n_rows": parsed["n_rows"]})
            sources_log.append({
                "id": tf,
                "path": str(resolved),
                "read_scope": f"CSV verbatim ({parsed['n_rows']} rows)",
                "status": "read",
            })
        elif resolved.suffix.lower() == ".json":
            try:
                obj = json.loads(resolved.read_text(encoding="utf-8"))
                by_id, tlikes = _extract_literal_tables_from_obj(obj, required_table_ids)
                for tid, recs in by_id.items():
                    found_tables_by_id.setdefault(tid, []).extend(recs)
                all_table_like.extend(tlikes)
                table_files_report.append({
                    "file": tf,
                    "resolved_path": str(resolved),
                    "status": "read",
                    "matched_ids": sorted(by_id.keys()),
                    "table_like_count": len(tlikes),
                })
                sources_log.append({
                    "id": tf,
                    "path": str(resolved),
                    "read_scope": f"JSON material parsed; matched IDs={sorted(by_id.keys())}",
                    "status": "read",
                })
            except Exception as exc:
                table_files_report.append({"file": tf, "resolved_path": str(resolved), "status": "unreadable", "error": str(exc)})
                uncertainties.append({
                    "item": f"Unreadable JSON table/material file: {tf}",
                    "reason": str(exc),
                    "impact": "Cannot extract literal tables.",
                })
        else:
            txt = resolved.read_text(encoding="utf-8", errors="replace")
            table_files_report.append({"file": tf, "resolved_path": str(resolved), "status": "read", "chars": len(txt)})
            sources_log.append({
                "id": tf,
                "path": str(resolved),
                "read_scope": f"text file ({len(txt)} chars)",
                "status": "read",
            })

    missing_table_ids = [tid for tid in required_table_ids if tid not in found_tables_by_id]
    for tid in missing_table_ids:
        uncertainties.append({
            "item": f"Missing required literal table/paragraph ID: {tid}",
            "reason": "ID not found in material.json or declared table files",
            "impact": "Cannot quote or cross-check this required source block.",
        })

    extracted_tables_payload = {
        "schema_version": SCHEMA_VERSION,
        "case_id": case_id,
        "required_literal_source_table_ids": required_table_ids,
        "found_ids": sorted(found_tables_by_id.keys()),
        "missing_ids": missing_table_ids,
        "records_by_id": found_tables_by_id,
        "table_like_records": all_table_like,
        "csv_tables": csv_tables,
    }
    extracted_tables_path = work_dir / "extracted_tables.json"
    extracted_tables_path.write_text(
        json.dumps(extracted_tables_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Discover PDFs in case_dir or declared materials
    pdf_files = []
    for p in sorted(case_dir.rglob("*.pdf")):
        pdf_files.append({
            "file": str(p.relative_to(case_dir)),
            "resolved_path": str(p),
            "size_bytes": p.stat().st_size,
            "sha256": _sha256_file(p),
        })

    scope = case.get("organizer_supplied_scope") if isinstance(case.get("organizer_supplied_scope"), dict) else {}
    manifest = {
        "tool": "case_intake.py",
        "schema_version": SCHEMA_VERSION,
        "case_id": case_id,
        "case_path": str(case_path),
        "task_path": str(task_path) if task_path.exists() else None,
        "task_excerpt": task_text[:600] if task_text else "",
        "output_contract_fields": contract_fields,
        "organizer_supplied_scope": scope,
        "images": images_report,
        "table_files": table_files_report,
        "extracted_tables_file": str(extracted_tables_path),
        "required_table_ids_found": sorted(found_tables_by_id.keys()),
        "required_table_ids_missing": missing_table_ids,
        "pdf_files": pdf_files,
        "runtime_capabilities": _runtime_capabilities(),
        "uncertainties": uncertainties,
        "sources": sources_log,
    }
    manifest_path = work_dir / "intake_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result_path = out_dir / "result.json"
    wrote_initial_result = False
    if init_result and not result_path.exists():
        # Build contract-compliant initial scaffold
        extra_contract = {k: None for k in contract_fields if k not in ENVELOPE_KEYS}
        no_readable_materials = (
            (len(img_specs) > 0 and n_images_ok == 0)
            and (len(required_table_ids) == 0 or len(found_tables_by_id) == 0)
            and len(csv_tables) == 0
        )
        init_status = "insufficient_evidence" if no_readable_materials else "partial"
        if no_readable_materials:
            reason = (
                "Required input images/tables listed in case.json were not found or unreadable on disk; "
                "no fabricated data generated."
            )
        else:
            reason = (
                "Initial intake and material inspection complete; visual axis reading, calibration, "
                "extraction, and claim synthesis pending."
            )
        initial_result = {
            "case_id": case_id,
            "status": init_status,
            "status_reason": reason,
            "result": extra_contract,
            "claims": [],
            "uncertainties": uncertainties,
            "changes": [
                {
                    "what": "initial_case_intake",
                    "why": "Inventory case inputs, verify image SHA-256, inspect images, and extract literal tables verbatim.",
                    "before": "none",
                    "after": f"{manifest_path.name}, {extracted_tables_path.name}",
                }
            ],
            "sources": sources_log,
            "limitations": [
                "Initial scaffold only; requires visual inspection of chart axes, legends, error bars, or photo/schematic applicability before finalizing."
            ],
        }
        result_path.write_text(json.dumps(initial_result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        wrote_initial_result = True

    return {
        "tool": "case_intake.py",
        "ok": True,
        "case_id": case_id,
        "manifest_file": str(manifest_path),
        "extracted_tables_file": str(extracted_tables_path),
        "initial_result_written": wrote_initial_result,
        "result_file": str(result_path) if result_path.exists() else None,
        "n_images_declared": len(img_specs),
        "n_images_inspected": n_images_ok,
        "required_table_ids_found": sorted(found_tables_by_id.keys()),
        "required_table_ids_missing": missing_table_ids,
        "n_uncertainties": len(uncertainties),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Harbor case intake, SHA-256 verification, and table extraction")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--task", default="/input/task.md")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--out", default="/app/output")
    p.add_argument("--no-init-result", action="store_true")
    args = p.parse_args(argv)
    try:
        summary = run_intake(
            Path(args.case),
            Path(args.task),
            Path(args.work),
            Path(args.out),
            init_result=not args.no_init_result,
        )
    except chart_tool.ChartToolError as exc:
        print(json.dumps({"tool": "case_intake.py", "ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    except Exception as exc:
        print(json.dumps({"tool": "case_intake.py", "ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
