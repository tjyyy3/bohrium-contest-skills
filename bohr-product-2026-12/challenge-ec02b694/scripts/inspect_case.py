#!/usr/bin/env python3
"""Inspect Harbor case inputs, extract text/tables/PDFs, parse dynamic output_contract,
and emit /app/work/case_manifest.json + starter /app/work/optimization_spec.json.

Pure Python 3 stdlib (gracefully uses pdftotext/pypdf/fitz/pdfplumber if installed for PDFs).
"""

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


TEXT_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv",
    ".py", ".tex", ".html", ".xml", ".rst", ".ini", ".cfg",
}


def safe_read_text(path: Path, max_bytes: int = 512_000) -> Tuple[str, bool]:
    raw = path.read_bytes()
    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    return text, truncated


def extract_pdf_text(path: Path) -> Dict[str, Any]:
    """Attempt lawful local text extraction from a PDF without fabricating content."""
    # 1. Try pdftotext (commonly installed in Harbor container as pdf-text-tool)
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw_pages = proc.stdout.split("\f")
                pages = [
                    {"page": idx + 1, "text": p.strip()}
                    for idx, p in enumerate(raw_pages)
                    if p.strip()
                ]
                return {
                    "extraction_status": "ok",
                    "tool": "pdftotext",
                    "page_count": len(pages),
                    "pages": pages,
                    "full_text": "\n\n".join(
                        f"--- Page {p['page']} ---\n{p['text']}" for p in pages
                    ),
                }
        except Exception as exc:  # pragma: no cover - environment dependent
            last_err = f"pdftotext failed: {exc}"
    else:
        last_err = "pdftotext not on PATH"

    # 2. Try Python PDF libraries if available in container
    for mod_name in ("pypdf", "PyPDF2", "fitz", "pdfplumber"):
        try:
            if mod_name in ("pypdf", "PyPDF2"):
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                pages = []
                for idx, page in enumerate(reader.pages):
                    txt = (page.extract_text() or "").strip()
                    pages.append({"page": idx + 1, "text": txt})
                return {
                    "extraction_status": "ok" if any(p["text"] for p in pages) else "empty_text_layer",
                    "tool": mod_name,
                    "page_count": len(pages),
                    "pages": pages,
                    "full_text": "\n\n".join(
                        f"--- Page {p['page']} ---\n{p['text']}" for p in pages
                    ),
                }
            if mod_name == "fitz":
                import fitz  # type: ignore

                doc = fitz.open(str(path))
                pages = []
                for idx, page in enumerate(doc):
                    pages.append({"page": idx + 1, "text": page.get_text("text").strip()})
                doc.close()
                return {
                    "extraction_status": "ok" if any(p["text"] for p in pages) else "empty_text_layer",
                    "tool": "pymupdf",
                    "page_count": len(pages),
                    "pages": pages,
                    "full_text": "\n\n".join(
                        f"--- Page {p['page']} ---\n{p['text']}" for p in pages
                    ),
                }
            if mod_name == "pdfplumber":
                import pdfplumber  # type: ignore

                pages = []
                with pdfplumber.open(str(path)) as pdf:
                    for idx, page in enumerate(pdf.pages):
                        pages.append({"page": idx + 1, "text": (page.extract_text() or "").strip()})
                return {
                    "extraction_status": "ok" if any(p["text"] for p in pages) else "empty_text_layer",
                    "tool": "pdfplumber",
                    "page_count": len(pages),
                    "pages": pages,
                    "full_text": "\n\n".join(
                        f"--- Page {p['page']} ---\n{p['text']}" for p in pages
                    ),
                }
        except Exception as exc:
            last_err = f"{mod_name}: {exc}"

    return {
        "extraction_status": "unavailable_or_failed",
        "tool": "none",
        "page_count": 0,
        "pages": [],
        "full_text": "",
        "error": last_err,
    }


def parse_csv_preview(path: Path, max_rows: int = 200) -> Dict[str, Any]:
    text, truncated = safe_read_text(path)
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    headers = list(reader.fieldnames or [])
    rows: List[Dict[str, Any]] = []
    total_rows = 0
    for row in reader:
        total_rows += 1
        if len(rows) < max_rows:
            cleaned: Dict[str, Any] = {}
            for k, v in row.items():
                if k is None:
                    continue
                s = (v or "").strip()
                try:
                    num = float(s)
                    cleaned[k.strip()] = int(num) if num.is_integer() and "." not in s else num
                except ValueError:
                    cleaned[k.strip()] = s
            rows.append(cleaned)
    return {
        "headers": [h.strip() for h in headers],
        "total_rows": total_rows,
        "truncated": truncated or total_rows > max_rows,
        "rows": rows,
    }


def extract_output_contract(case_data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize dynamic output_contract definitions from case.json."""
    raw_contract = None
    contract_key = None
    for key in ("output_contract", "output_schema", "expected_output", "deliverable_contract"):
        if key in case_data and case_data[key] is not None:
            raw_contract = case_data[key]
            contract_key = key
            break

    required_fields: List[str] = []
    field_specs: Dict[str, Any] = {}
    required_files: List[str] = []

    if isinstance(raw_contract, dict):
        # JSON Schema style: {"required": [...], "properties": {...}}
        if isinstance(raw_contract.get("required"), list):
            for f in raw_contract["required"]:
                if isinstance(f, str) and f not in required_fields:
                    required_fields.append(f)
        if isinstance(raw_contract.get("required_fields"), list):
            for f in raw_contract["required_fields"]:
                if isinstance(f, str) and f not in required_fields:
                    required_fields.append(f)
        if isinstance(raw_contract.get("fields"), dict):
            for k, v in raw_contract["fields"].items():
                field_specs[k] = v
                if k not in required_fields:
                    required_fields.append(k)
        elif isinstance(raw_contract.get("fields"), list):
            for f in raw_contract["fields"]:
                if isinstance(f, str) and f not in required_fields:
                    required_fields.append(f)
                elif isinstance(f, dict) and isinstance(f.get("name"), str):
                    name = f["name"]
                    field_specs[name] = f
                    if name not in required_fields:
                        required_fields.append(name)
        if isinstance(raw_contract.get("properties"), dict):
            for k, v in raw_contract["properties"].items():
                field_specs[k] = v
                if not raw_contract.get("required") and k not in required_fields:
                    required_fields.append(k)
        if isinstance(raw_contract.get("artifacts"), list):
            for item in raw_contract["artifacts"]:
                if isinstance(item, str):
                    required_files.append(item)
                elif isinstance(item, dict) and item.get("path"):
                    required_files.append(str(item["path"]))
        if isinstance(raw_contract.get("required_files"), list):
            for item in raw_contract["required_files"]:
                if isinstance(item, str):
                    required_files.append(item)

        # Direct flat contract mapping: {"field_a": "description or type", ...}
        meta_keys = {
            "required", "required_fields", "properties", "fields", "artifacts",
            "required_files", "type", "title", "description", "result_file",
            "format", "version", "notes", "additionalProperties",
        }
        if not required_fields and not field_specs:
            for k, v in raw_contract.items():
                if k not in meta_keys:
                    required_fields.append(k)
                    field_specs[k] = v
    elif isinstance(raw_contract, list):
        for item in raw_contract:
            if isinstance(item, str) and item not in required_fields:
                required_fields.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                name = item["name"]
                field_specs[name] = item
                if name not in required_fields:
                    required_fields.append(name)

    return {
        "source_key": contract_key,
        "raw": raw_contract,
        "required_fields": required_fields,
        "field_specs": field_specs,
        "required_files": required_files,
    }


def first_present(data: Dict[str, Any], keys: List[str], default: Any = None) -> Any:
    for k in keys:
        if k in data and data[k] is not None:
            return data[k]
    return default


def infer_case_id(case_data: Dict[str, Any], input_dir: Path) -> str:
    val = first_present(case_data, ["case_id", "id", "caseId", "task_id", "slug"])
    if val is not None and str(val).strip():
        return str(val).strip()
    return input_dir.name or "unknown_case"


def normalize_starter_spec(
    case_id: str,
    case_data: Dict[str, Any],
    task_md_text: str,
    sources_index: List[Dict[str, Any]],
    contract_info: Dict[str, Any],
) -> Dict[str, Any]:
    """Build a clean, pre-populated optimization_spec.json from any structured inputs
    present in case.json while clearly keeping unverified fields ready for agent grounding."""
    title = str(first_present(case_data, ["title", "name", "case_title"], f"Constrained Parameter Optimization: {case_id}"))
    goal = str(first_present(case_data, ["research_goal", "objective", "goal", "prompt", "problem_statement", "summary"], ""))
    if not goal and task_md_text:
        first_lines = [ln.strip() for ln in task_md_text.splitlines() if ln.strip()][:5]
        goal = " ".join(first_lines)[:500]

    raw_params = first_present(case_data, ["parameters", "decision_variables", "variables", "parameter_space"], [])
    raw_coupled = first_present(case_data, ["coupled_constraints", "constraints", "cross_constraints"], [])
    raw_responses = first_present(case_data, ["responses", "response_metrics", "objectives", "metrics"], [])
    raw_hist = first_present(case_data, ["historical_data", "experiments", "observations", "runs", "history"], [])
    raw_resource = first_present(case_data, ["resource_contract", "budget_contract", "resources", "pricing_contract", "booking_contract", "budget"], {})
    raw_plans = first_present(case_data, ["candidate_plans", "versioned_plans", "plans", "candidate_versions"], [])
    raw_controls = first_present(case_data, ["controls", "control_groups"], [])

    # Normalize parameters if structured list provided
    parameters: List[Dict[str, Any]] = []
    if isinstance(raw_params, list):
        for p in raw_params:
            if isinstance(p, dict) and p.get("name"):
                parameters.append(p)
    elif isinstance(raw_params, dict):
        for name, spec in raw_params.items():
            if isinstance(spec, dict):
                entry = dict(spec)
                entry.setdefault("name", name)
                parameters.append(entry)

    # Normalize responses if structured list provided
    responses: List[Dict[str, Any]] = []
    if isinstance(raw_responses, list):
        for r in raw_responses:
            if isinstance(r, dict) and r.get("name"):
                responses.append(r)
    elif isinstance(raw_responses, dict):
        for name, spec in raw_responses.items():
            if isinstance(spec, dict):
                entry = dict(spec)
                entry.setdefault("name", name)
                responses.append(entry)

    # Normalize resource contract
    resource_contract: Dict[str, Any] = {
        "contract_basis": "organizer_prospective_planning_contract",
        "currency": "USD",
        "fixed_setup_cost": 0.0,
        "cost_per_run": 0.0,
        "analysis_cost_per_run": 0.0,
        "machine_hourly_rate": 0.0,
        "booking_block_hours": 0.5,
        "setup_hours_per_session": 0.0,
        "run_hours_per_batch": 1.0,
        "batch_capacity": 1,
        "replicates_per_candidate": 1,
        "control_runs_per_round": 0,
        "consumables": [],
        "source_ids": ["S_case_json"],
    }
    if isinstance(raw_resource, dict):
        resource_contract.update(raw_resource)
        resource_contract.setdefault("contract_basis", "organizer_prospective_planning_contract")

    # Normalize candidate plans
    candidate_plans: List[Dict[str, Any]] = []
    if isinstance(raw_plans, list):
        for idx, pl in enumerate(raw_plans):
            if isinstance(pl, dict):
                entry = dict(pl)
                entry.setdefault("version", f"v{idx + 1}")
                entry.setdefault("name", f"candidate_plan_{idx + 1}")
                candidate_plans.append(entry)

    sources = [
        {
            "source_id": item["source_id"],
            "file": item["path"],
            "location": item.get("location", "full_file"),
            "type": item.get("inferred_type", "input_material"),
            "summary": item.get("summary", item["rel_path"]),
        }
        for item in sources_index
    ]

    return {
        "case_id": case_id,
        "title": title,
        "research_goal": goal,
        "domain": str(first_present(case_data, ["domain", "discipline", "field"], "experimental_science")),
        "hypotheses": first_present(case_data, ["hypotheses"], []),
        "sources": sources,
        "equipment_and_materials": first_present(
            case_data,
            ["equipment_and_materials"],
            {"equipment": [], "materials": []},
        ),
        "controls": raw_controls if isinstance(raw_controls, list) else [],
        "parameters": parameters,
        "coupled_constraints": raw_coupled if isinstance(raw_coupled, list) else [],
        "responses": responses,
        "historical_data": raw_hist if isinstance(raw_hist, list) else [],
        "resource_contract": resource_contract,
        "search_strategy": first_present(
            case_data,
            ["search_strategy"],
            {
                "method": "auto",
                "rounds": 2,
                "candidates_per_round": 4,
                "ucb_beta": 1.5,
                "stopping_criteria": [
                    "Target response thresholds achieved with 95% confidence interval inside specification",
                    "Remaining prospective budget or machine booking hours cannot fund one full batch plus mandatory controls",
                    "Marginal predicted gain falls below measurement repeatability floor",
                ],
                "update_rule": "Update surrogate predictions and active feasible bounds after each completed batch using control-verified measurements.",
            },
        ),
        "candidate_plans": candidate_plans,
        "protocol_steps": first_present(case_data, ["protocol_steps", "steps"], []),
        "exception_playbooks": first_present(case_data, ["exception_playbooks"], []),
        "confirmations_required": [
            {
                "category": "safety",
                "item": "Verify equipment interlocks, hazard controls, and material safety limits with lab safety officer before operation.",
                "status": "unconfirmed_requires_expert_signoff",
                "blocking": True,
            },
            {
                "category": "equipment_availability",
                "item": "Confirm actual instrument calibration, maintenance status, and real facility booking slot availability.",
                "status": "unconfirmed_requires_expert_signoff",
                "blocking": True,
            },
            {
                "category": "vendor_pricing",
                "item": "Confirm current consumable/reagent stock and real vendor pricing (prospective contract numbers are planning baselines, not live quotes).",
                "status": "unconfirmed_requires_expert_signoff",
                "blocking": False,
            },
        ],
        "data_gaps": [],
        "output_contract_detected": contract_info,
        "output_overrides": {},
    }


def inspect_input_directory(input_dir: Path, work_dir: Path, overwrite_spec: bool = True) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    extracted_dir = work_dir / "extracted_sources"
    extracted_dir.mkdir(parents=True, exist_ok=True)

    case_json_path = input_dir / "case.json"
    task_md_path = input_dir / "task.md"

    case_data: Dict[str, Any] = {}
    case_json_error: Optional[str] = None
    if case_json_path.is_file():
        try:
            text, _ = safe_read_text(case_json_path, max_bytes=5_000_000)
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                case_data = parsed
            else:
                case_json_error = f"case.json root is {type(parsed).__name__}, expected object"
        except Exception as exc:
            case_json_error = f"Failed to parse case.json: {exc}"
    else:
        case_json_error = "case.json not found"

    task_md_text = ""
    if task_md_path.is_file():
        task_md_text, _ = safe_read_text(task_md_path)

    case_id = infer_case_id(case_data, input_dir)
    contract_info = extract_output_contract(case_data)

    sources_index: List[Dict[str, Any]] = []
    if input_dir.exists():
        all_files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    else:
        all_files = []

    for idx, fpath in enumerate(all_files, start=1):
        rel = fpath.relative_to(input_dir).as_posix()
        ext = fpath.suffix.lower()
        safe_slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", rel)
        source_id = "S_case_json" if rel == "case.json" else ("S_task_md" if rel == "task.md" else f"S{idx}_{Path(safe_slug).stem[:24]}")

        entry: Dict[str, Any] = {
            "source_id": source_id,
            "path": str(fpath),
            "rel_path": rel,
            "extension": ext,
            "size_bytes": fpath.stat().st_size,
            "inferred_type": (
                "case_contract" if rel == "case.json"
                else "task_instruction" if rel == "task.md"
                else "tabular_data" if ext in (".csv", ".tsv")
                else "pdf_source" if ext == ".pdf"
                else "input_material"
            ),
        }

        if ext == ".pdf":
            pdf_info = extract_pdf_text(fpath)
            entry["extraction_status"] = pdf_info["extraction_status"]
            entry["extraction_tool"] = pdf_info["tool"]
            entry["page_count"] = pdf_info["page_count"]
            if pdf_info.get("error"):
                entry["extraction_error"] = pdf_info["error"]
            out_txt = extracted_dir / f"{safe_slug}.txt"
            out_txt.write_text(pdf_info["full_text"], encoding="utf-8")
            entry["extracted_text_file"] = str(out_txt)
            entry["location"] = f"pages 1-{pdf_info['page_count']}" if pdf_info["page_count"] else "pdf_unextracted"
            entry["preview"] = pdf_info["full_text"][:600]
        elif ext in (".csv", ".tsv"):
            csv_info = parse_csv_preview(fpath)
            entry["extraction_status"] = "ok"
            entry["headers"] = csv_info["headers"]
            entry["total_rows"] = csv_info["total_rows"]
            entry["truncated"] = csv_info["truncated"]
            out_json = extracted_dir / f"{safe_slug}.parsed.json"
            out_json.write_text(json.dumps(csv_info, ensure_ascii=False, indent=2), encoding="utf-8")
            entry["extracted_text_file"] = str(out_json)
            entry["location"] = f"rows 1-{csv_info['total_rows']}"
        elif ext in TEXT_EXTENSIONS:
            txt, trunc = safe_read_text(fpath)
            entry["extraction_status"] = "ok"
            entry["truncated"] = trunc
            entry["line_count"] = len(txt.splitlines())
            entry["preview"] = txt[:600]
            if rel not in ("case.json", "task.md"):
                out_txt = extracted_dir / f"{safe_slug}.txt"
                out_txt.write_text(txt, encoding="utf-8")
                entry["extracted_text_file"] = str(out_txt)
        else:
            entry["extraction_status"] = "binary_unparsed"
            entry["note"] = "Non-text binary file; inspect with domain-specific tools if needed."

        sources_index.append(entry)

    manifest = {
        "case_id": case_id,
        "input_dir": str(input_dir),
        "work_dir": str(work_dir),
        "case_json_present": case_json_path.is_file(),
        "case_json_error": case_json_error,
        "case_json_top_keys": sorted(case_data.keys()),
        "task_md_present": task_md_path.is_file(),
        "output_contract": contract_info,
        "sources": sources_index,
    }

    manifest_path = work_dir / "case_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    spec_path = work_dir / "optimization_spec.json"
    if overwrite_spec or not spec_path.exists():
        starter_spec = normalize_starter_spec(case_id, case_data, task_md_text, sources_index, contract_info)
        spec_path.write_text(json.dumps(starter_spec, ensure_ascii=False, indent=2), encoding="utf-8")

    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect case inputs and build starter optimization spec.")
    parser.add_argument("--input-dir", default="/input", help="Directory containing case.json, task.md, and source files")
    parser.add_argument("--work-dir", default="/app/work", help="Working directory for manifest and starter spec")
    parser.add_argument("--no-overwrite-spec", action="store_true", help="Do not overwrite existing optimization_spec.json")
    args = parser.parse_args(argv)

    manifest = inspect_input_directory(
        Path(args.input_dir),
        Path(args.work_dir),
        overwrite_spec=not args.no_overwrite_spec,
    )

    summary = {
        "status": "ok" if not manifest["case_json_error"] else "warning",
        "case_id": manifest["case_id"],
        "case_json_error": manifest["case_json_error"],
        "case_json_top_keys": manifest["case_json_top_keys"],
        "required_output_contract_fields": manifest["output_contract"]["required_fields"],
        "source_count": len(manifest["sources"]),
        "sources": [
            {
                "source_id": s["source_id"],
                "rel_path": s["rel_path"],
                "extraction_status": s.get("extraction_status"),
                "extracted_text_file": s.get("extracted_text_file"),
            }
            for s in manifest["sources"]
        ],
        "manifest_path": str(Path(args.work_dir) / "case_manifest.json"),
        "starter_spec_path": str(Path(args.work_dir) / "optimization_spec.json"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
