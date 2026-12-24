#!/usr/bin/env python3
"""Inspect a Harbor or offline topic-evaluation case directory and output contract."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    as_text,
    extract_pdf_text,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
    write_json_file,
)


def inspect_directory(input_dir: Path, case_file: Path | None = None) -> Dict[str, Any]:
    """Inspect case.json, task.md, and attached materials under input_dir."""
    resolved_case = case_file or (input_dir / "case.json")
    errors: List[str] = []
    warnings: List[str] = []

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
    if not output_contract:
        warnings.append("output_contract is absent or empty in case.json; default deliverables will be used.")

    task_md_path = input_dir / "task.md"
    task_md_excerpt = ""
    if task_md_path.exists():
        txt, err = read_utf8_text(task_md_path)
        if err:
            errors.append(err)
        elif txt is not None:
            task_md_excerpt = txt[:2000]
    else:
        warnings.append(f"No task.md found at {task_md_path}")

    materials: List[Dict[str, Any]] = []
    if input_dir.exists():
        for item in sorted(input_dir.rglob("*")):
            if item.is_dir():
                continue
            rel = item.relative_to(input_dir).as_posix()
            suffix = item.suffix.lower()
            entry: Dict[str, Any] = {
                "relative_path": rel,
                "size_bytes": item.stat().st_size,
                "suffix": suffix,
                "status": "readable",
            }
            if suffix == ".pdf":
                extracted, method, pdf_err = extract_pdf_text(item)
                entry["pdf_extraction_method"] = method
                if pdf_err:
                    entry["status"] = "extraction_unavailable"
                    entry["note"] = pdf_err
                    warnings.append(pdf_err)
                else:
                    entry["extracted_chars"] = len(extracted or "")
            elif suffix in {".json", ".jsonl", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".bib"}:
                txt, err = read_utf8_text(item)
                if err:
                    entry["status"] = "unreadable"
                    entry["note"] = err
                    warnings.append(err)
                else:
                    entry["chars"] = len(txt or "")
            materials.append(entry)
    else:
        errors.append(f"Input directory does not exist: {input_dir}")

    return {
        "status": "error" if errors else "ok",
        "input_dir": str(input_dir),
        "case_file": str(resolved_case),
        "case_id": case_id,
        "output_contract": output_contract,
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
        "materials": materials,
        "warnings": warnings,
        "errors": errors,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect case input directory and output contract.")
    parser.add_argument("--input-dir", default="/input", help="Input directory containing case.json and task.md")
    parser.add_argument("--case-file", default=None, help="Optional explicit path to case JSON")
    parser.add_argument("--out", default=None, help="Optional path to write inspection JSON report")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir)
    case_file = Path(args.case_file) if args.case_file else None
    if case_file and args.input_dir == "/input" and not input_dir.exists():
        input_dir = case_file.parent

    report = inspect_directory(input_dir, case_file=case_file)
    if args.out:
        write_json_file(Path(args.out), report)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if report["status"] == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
