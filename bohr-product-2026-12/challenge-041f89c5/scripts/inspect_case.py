#!/usr/bin/env python3
"""Inspect a Harbor or offline topic-evaluation case directory, contract, and source materials."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    as_text,
    extract_pdf_text,
    parse_output_contract,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
    write_json_file,
    write_utf8_text,
)

TEXT_SOURCE_SUFFIXES = {".json", ".jsonl", ".ndjson", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".bib"}


def inspect_directory(
    input_dir: Path,
    case_file: Optional[Path] = None,
    extract_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Inspect case.json, task.md, dynamic output_contract, and attached materials under input_dir."""
    resolved_case = case_file or (input_dir / "case.json")
    errors: List[str] = []
    warnings: List[str] = []
    extraction_failures: List[str] = []

    case_data: Dict[str, Any] = {}
    if resolved_case.exists():
        raw, err = read_json_file(resolved_case)
        if err:
            errors.append(err)
        elif not isinstance(raw, dict):
            errors.append(f"Expected JSON object at root of {resolved_case}, got {type(raw).__name__}")
        else:
            case_data = raw
    else:
        warnings.append(f"No case.json found at {resolved_case}")

    case_id, output_contract = resolve_case_contract(case_data)
    parsed_contract = parse_output_contract(case_data)
    if parsed_contract["mode"] == "none":
        warnings.append("output_contract is absent or empty in case.json; default deliverables will be used.")

    task_md_path = input_dir / "task.md"
    task_md_excerpt = ""
    if task_md_path.exists():
        txt, err = read_utf8_text(task_md_path)
        if err:
            errors.append(err)
        elif txt is not None:
            task_md_excerpt = txt[:2400]
    else:
        warnings.append(f"No task.md found at {task_md_path}")

    materials: List[Dict[str, Any]] = []
    source_files: List[str] = []
    if input_dir.exists():
        for item in sorted(input_dir.rglob("*")):
            if item.is_dir():
                continue
            rel = item.relative_to(input_dir).as_posix()
            suffix = item.suffix.lower()
            is_manifest = item.resolve() == resolved_case.resolve() if resolved_case.exists() else (rel == "case.json")
            is_task = rel == "task.md"
            role = "case_manifest" if is_manifest else ("task_spec" if is_task else "source_material")

            entry: Dict[str, Any] = {
                "relative_path": rel,
                "role": role,
                "size_bytes": item.stat().st_size,
                "suffix": suffix,
                "status": "readable",
            }
            if suffix == ".pdf":
                extracted, method, pdf_err = extract_pdf_text(item)
                entry["pdf_extraction_method"] = method
                if pdf_err or not extracted:
                    msg = pdf_err or f"Empty extracted text from {rel}"
                    entry["status"] = "extraction_unavailable"
                    entry["note"] = msg
                    warnings.append(msg)
                    extraction_failures.append(f"{rel}: {msg}")
                else:
                    entry["extracted_chars"] = len(extracted)
                    if extract_dir is not None:
                        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", rel) + ".txt"
                        out_txt = extract_dir / safe_name
                        write_utf8_text(out_txt, extracted)
                        entry["extracted_text_path"] = str(out_txt)
            elif suffix in TEXT_SOURCE_SUFFIXES:
                txt, err = read_utf8_text(item)
                if err:
                    entry["status"] = "unreadable"
                    entry["note"] = err
                    warnings.append(err)
                    extraction_failures.append(f"{rel}: {err}")
                else:
                    entry["chars"] = len(txt or "")
                    if role == "source_material" and extract_dir is not None:
                        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", rel)
                        if not safe_name.endswith(".txt"):
                            safe_name += ".txt"
                        out_txt = extract_dir / safe_name
                        write_utf8_text(out_txt, txt or "")
                        entry["extracted_text_path"] = str(out_txt)
            if role == "source_material" and suffix in (TEXT_SOURCE_SUFFIXES | {".pdf"}):
                source_files.append(rel)
            materials.append(entry)
    else:
        errors.append(f"Input directory does not exist: {input_dir}")

    return {
        "status": "error" if errors else "ok",
        "input_dir": str(input_dir),
        "case_file": str(resolved_case),
        "case_id": case_id,
        "output_contract": output_contract,
        "parsed_contract": {
            "mode": parsed_contract["mode"],
            "required_fields": parsed_contract["required_fields"],
            "nested_required": parsed_contract["nested_required"],
            "property_types": parsed_contract["property_types"],
            "file_deliverables": parsed_contract["file_deliverables"],
        },
        "case_keys": sorted(case_data.keys()),
        "topic_summary": as_text(
            case_data.get("title")
            or case_data.get("topic")
            or case_data.get("research_question")
            or case_data.get("proposal")
        )[:400],
        "task_md_present": task_md_path.exists(),
        "task_md_preview": task_md_excerpt,
        "materials_count": len(materials),
        "source_material_files": source_files,
        "extraction_failures": extraction_failures,
        "materials": materials,
        "warnings": warnings,
        "errors": errors,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect case input directory and output contract.")
    parser.add_argument("--input-dir", default="/input", help="Input directory containing case.json and task.md")
    parser.add_argument("--case-file", default=None, help="Optional explicit path to case JSON")
    parser.add_argument("--extract-dir", default=None, help="Optional directory to write extracted source texts")
    parser.add_argument("--out", default=None, help="Optional path to write inspection JSON report")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir)
    case_file = Path(args.case_file) if args.case_file else None
    extract_dir = Path(args.extract_dir) if args.extract_dir else None
    if case_file and args.input_dir == "/input" and not input_dir.exists():
        input_dir = case_file.parent

    report = inspect_directory(input_dir, case_file=case_file, extract_dir=extract_dir)
    if args.out:
        write_json_file(Path(args.out), report)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if report["status"] == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
