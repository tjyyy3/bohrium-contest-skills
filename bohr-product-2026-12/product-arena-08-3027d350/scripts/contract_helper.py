#!/usr/bin/env python3
"""Dynamic Harbor /input/case.json <-> /app/output/result.json helper and contract validator.

Subcommands:
  inspect   Read case.json (and optional task.md), discover input PDF/material paths and required output_contract fields.
  assemble  Build /app/output/result.json preserving case_id, all output_contract keys, status, sources, uncertainty, change_records.
  validate  Strictly audit result.json against case.json contract, finiteness, placeholder bans, and provenance rules.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


VALID_STATUSES = {"completed", "partial", "cannot_determine", "refused", "failed"}
PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b"),
    re.compile(r"\bTBD\b"),
    re.compile(r"\bFIXME\b"),
    re.compile(r"\blorem ipsum\b", re.IGNORECASE),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
]


def extract_contract_fields(case_data: Dict[str, Any]) -> Dict[str, Any]:
    """Dynamically extract required output_contract field names regardless of contract representation."""
    oc = case_data.get("output_contract")
    fields: Dict[str, Any] = {}
    if isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                fields[item] = {"required": True, "spec": "any"}
            elif isinstance(item, dict) and "name" in item:
                fields[str(item["name"])] = {"required": bool(item.get("required", True)), "spec": item}
    elif isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            for k in oc["required_fields"]:
                fields[str(k)] = {"required": True, "spec": "required_field"}
        if isinstance(oc.get("properties"), dict):
            req_set = set(oc.get("required", []))
            for k, v in oc["properties"].items():
                fields[str(k)] = {"required": (k in req_set) if req_set else True, "spec": v}
        elif isinstance(oc.get("fields"), dict):
            for k, v in oc["fields"].items():
                fields[str(k)] = {"required": True, "spec": v}
        elif isinstance(oc.get("fields"), list):
            for item in oc["fields"]:
                if isinstance(item, str):
                    fields[item] = {"required": True, "spec": "any"}
                elif isinstance(item, dict) and "name" in item:
                    fields[str(item["name"])] = {"required": bool(item.get("required", True)), "spec": item}
        else:
            # Direct mapping {field_name: description_or_type}
            meta_keys = {"required_fields", "optional_fields", "format", "version", "description"}
            for k, v in oc.items():
                if k not in meta_keys:
                    fields[str(k)] = {"required": True, "spec": v}
    return fields


def discover_input_files(case_data: Dict[str, Any], case_path: Path) -> List[str]:
    """Find candidate PDF/document files referenced in case.json or sitting alongside it."""
    found: List[str] = []
    base_dir = case_path.parent

    def walk(obj: Any) -> None:
        if isinstance(obj, str):
            low = obj.lower()
            if any(low.endswith(ext) for ext in (".pdf", ".txt", ".md", ".html", ".json")):
                if low.endswith("case.json") or low.endswith("result.json"):
                    return
                p = Path(obj)
                if p.exists():
                    found.append(str(p.resolve()))
                elif (base_dir / obj).exists():
                    found.append(str((base_dir / obj).resolve()))
        elif isinstance(obj, dict):
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(case_data)
    # Also scan base_dir for PDFs in case case.json omits full paths
    for pdf in sorted(base_dir.rglob("*.pdf")):
        rp = str(pdf.resolve())
        if rp not in found:
            found.append(rp)
    # Deduplicate preserving order
    deduped = []
    for f in found:
        if f not in deduped:
            deduped.append(f)
    return deduped


def inspect_case(case_path: str, task_md_path: Optional[str] = None) -> Dict[str, Any]:
    """Inspect /input/case.json and optional task.md to produce an actionable execution plan."""
    cp = Path(case_path)
    case_data = json.loads(cp.read_text(encoding="utf-8"))
    contract_fields = extract_contract_fields(case_data)
    input_files = discover_input_files(case_data, cp)
    task_excerpt = None
    if task_md_path and Path(task_md_path).exists():
        task_excerpt = Path(task_md_path).read_text(encoding="utf-8", errors="replace")[:2000]

    return {
        "case_id": case_data.get("case_id", case_data.get("id", "unknown_case")),
        "top_level_keys": sorted(case_data.keys()),
        "input_files": input_files,
        "output_contract_fields": contract_fields,
        "required_envelope_fields": ["case_id", "status", "sources", "uncertainty", "change_records"],
        "has_task_md": task_excerpt is not None,
    }


def _auto_map_field(key: str, parsed_doc: Dict[str, Any], parsed_md: str) -> Tuple[bool, Any]:
    """Map standard academic PDF parsing keys from parsed_document.json without fabricating absent data."""
    k = key.lower().strip()
    meta = parsed_doc.get("metadata", {})
    mapping: Dict[str, Any] = {
        "metadata": meta,
        "document_metadata": meta,
        "title": meta.get("title", "not_reported"),
        "authors": meta.get("authors", "not_reported"),
        "affiliations": meta.get("affiliations", "not_reported"),
        "abstract": meta.get("abstract", "not_reported"),
        "keywords": meta.get("keywords", "not_reported"),
        "sections": parsed_doc.get("sections", []),
        "section_hierarchy": parsed_doc.get("sections", []),
        "outline": parsed_doc.get("sections", []),
        "body_blocks": parsed_doc.get("body_blocks", []),
        "paragraphs": [b for b in parsed_doc.get("body_blocks", []) if b.get("role") == "body_paragraph"],
        "reading_order_blocks": parsed_doc.get("body_blocks", []),
        "tables": parsed_doc.get("tables", []),
        "extracted_tables": parsed_doc.get("tables", []),
        "equations": parsed_doc.get("equations", []),
        "formulas": parsed_doc.get("equations", []),
        "figures": parsed_doc.get("figures", []),
        "figure_captions": parsed_doc.get("figures", []),
        "footnotes": parsed_doc.get("footnotes", []),
        "headers_footers": parsed_doc.get("headers_footers", []),
        "references": parsed_doc.get("references", []),
        "bibliography": parsed_doc.get("references", []),
        "citations": parsed_doc.get("citations", []),
        "parsed_markdown": parsed_md,
        "markdown": parsed_md,
        "full_text": "\n\n".join(b["text"] for b in parsed_doc.get("body_blocks", [])),
        "triage": parsed_doc.get("triage", {}),
        "layout": parsed_doc.get("layout", {}),
        "provenance_summary": parsed_doc.get("provenance_summary", {}),
    }
    if k in mapping:
        return True, mapping[k]
    return False, None


def assemble_result(
    case_path: str,
    parsed_json_path: str,
    out_path: str,
    overrides_path: Optional[str] = None,
    status_override: str = "auto",
    change_note: str = "Automated layout-aware parse and contract assembly.",
) -> Dict[str, Any]:
    """Assemble Harbor-compliant result.json combining parsed artifacts, overrides, and all contract fields."""
    cp = Path(case_path)
    case_data = json.loads(cp.read_text(encoding="utf-8"))
    case_id = case_data.get("case_id", case_data.get("id", "unknown_case"))
    contract_fields = extract_contract_fields(case_data)

    pp = Path(parsed_json_path)
    parsed_doc = json.loads(pp.read_text(encoding="utf-8"))
    md_candidate = pp.parent / "parsed_document.md"
    parsed_md = md_candidate.read_text(encoding="utf-8") if md_candidate.exists() else ""

    overrides: Dict[str, Any] = {}
    if overrides_path and Path(overrides_path).exists():
        overrides = json.loads(Path(overrides_path).read_text(encoding="utf-8"))

    # Build provenance sources list
    pages_covered = sorted({b["page"] for b in parsed_doc.get("body_blocks", []) if isinstance(b.get("page"), int)})
    sources: List[Dict[str, Any]] = [{
        "source_file": parsed_doc.get("source_file"),
        "backend": parsed_doc.get("triage", {}).get("backend"),
        "pages_covered": pages_covered,
        "total_pages": parsed_doc.get("triage", {}).get("total_pages", 0),
        "provenance_summary": parsed_doc.get("provenance_summary", {}),
    }]
    if isinstance(overrides.get("sources"), list):
        sources.extend(overrides["sources"])

    uncertainty: List[Dict[str, Any]] = list(parsed_doc.get("uncertainty", []))
    if isinstance(overrides.get("uncertainty"), list):
        uncertainty.extend(overrides["uncertainty"])

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": parsed_doc.get("status", "partial"),
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": [],
    }

    # Populate every declared output_contract field
    unmapped_required: List[str] = []
    for field_name, fmeta in contract_fields.items():
        if field_name in ("case_id", "status", "sources", "uncertainty", "change_records"):
            continue
        if field_name in overrides:
            result[field_name] = overrides[field_name]
        else:
            found, val = _auto_map_field(field_name, parsed_doc, parsed_md)
            if found:
                result[field_name] = val
            else:
                result[field_name] = "not_reported"
                if fmeta.get("required", True):
                    unmapped_required.append(field_name)

    # Include extra override keys (e.g., task-specific Q&A answers)
    for k, v in overrides.items():
        if k not in ("sources", "uncertainty", "change_records", "status"):
            result[k] = v

    if unmapped_required:
        result["uncertainty"].append({
            "code": "missing_section_or_field",
            "severity": "warning",
            "page": None,
            "bbox": None,
            "region_id": None,
            "message": (
                f"Contract field(s) {unmapped_required} had no automatic mapping or override; "
                "set to 'not_reported' rather than fabricated."
            ),
            "human_takeover": "Supply verified task-specific values via --overrides JSON after reading parsed_document.md.",
            "crop_path": None,
        })
        if result["status"] == "completed":
            result["status"] = "partial"

    if status_override != "auto":
        if status_override not in VALID_STATUSES:
            raise ValueError(f"Invalid status_override: {status_override}")
        result["status"] = status_override
    elif isinstance(overrides.get("status"), str) and overrides["status"] in VALID_STATUSES:
        result["status"] = overrides["status"]

    # Record honest change log
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    existing_changes = overrides.get("change_records", []) if isinstance(overrides.get("change_records"), list) else []
    result["change_records"] = list(existing_changes) + [{
        "timestamp_utc": ts,
        "action": "assemble_result",
        "backend": parsed_doc.get("triage", {}).get("backend"),
        "status": result["status"],
        "note": change_note,
    }]

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def _check_json_finiteness_and_placeholders(obj: Any, path: str = "$") -> List[str]:
    """Recursively verify no NaN/Inf floats and no forbidden placeholder strings."""
    errors: List[str] = []
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            errors.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                errors.append(f"Placeholder pattern '{pat.pattern}' found at {path}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errors.extend(_check_json_finiteness_and_placeholders(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            errors.extend(_check_json_finiteness_and_placeholders(item, f"{path}[{i}]"))
    return errors


def validate_result(case_path: str, result_path: str) -> Dict[str, Any]:
    """Validate /app/output/result.json against /input/case.json and Harbor runtime rules."""
    errors: List[str] = []
    warnings: List[str] = []

    cp = Path(case_path)
    rp = Path(result_path)
    if not rp.exists():
        return {"valid": False, "errors": [f"Result file not found: {result_path}"], "warnings": []}

    try:
        result = json.loads(rp.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"valid": False, "errors": [f"Invalid UTF-8 JSON in result: {exc}"], "warnings": []}

    if not isinstance(result, dict):
        return {"valid": False, "errors": ["result.json top-level value must be a JSON object."], "warnings": []}

    case_data = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else {}
    expected_case_id = case_data.get("case_id", case_data.get("id"))
    if expected_case_id is not None and result.get("case_id") != expected_case_id:
        errors.append(f"case_id mismatch: expected {expected_case_id!r}, got {result.get('case_id')!r}")
    elif "case_id" not in result:
        errors.append("Missing required top-level field: 'case_id'")

    status = result.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid or missing 'status': {status!r} (expected one of {sorted(VALID_STATUSES)})")

    if not isinstance(result.get("sources"), list):
        errors.append("Missing or non-list required field: 'sources'")
    elif status in ("completed", "partial") and len(result["sources"]) == 0:
        errors.append("Field 'sources' must be non-empty when status is 'completed' or 'partial'.")

    if not isinstance(result.get("uncertainty"), list):
        errors.append("Missing or non-list required field: 'uncertainty'")
    elif status in ("partial", "cannot_determine", "refused", "failed") and len(result["uncertainty"]) == 0:
        errors.append(f"Field 'uncertainty' must document limits/reasons when status is {status!r}.")

    if not isinstance(result.get("change_records"), list):
        errors.append("Missing or non-list required field: 'change_records'")

    contract_fields = extract_contract_fields(case_data)
    for field_name, fmeta in contract_fields.items():
        if fmeta.get("required", True) and field_name not in result:
            errors.append(f"Missing required output_contract field: {field_name!r}")

    errors.extend(_check_json_finiteness_and_placeholders(result))

    return {
        "valid": len(errors) == 0,
        "case_id": result.get("case_id"),
        "status": status,
        "checked_contract_fields": sorted(contract_fields.keys()),
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Harbor case.json / result.json Contract Helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect case.json and discover inputs & output_contract fields")
    p_ins.add_argument("--case", required=True, help="Path to /input/case.json")
    p_ins.add_argument("--task", default=None, help="Optional path to /input/task.md")
    p_ins.add_argument("--out", default=None, help="Optional output JSON plan path")

    p_asm = sub.add_parser("assemble", help="Assemble Harbor result.json")
    p_asm.add_argument("--case", required=True, help="Path to /input/case.json")
    p_asm.add_argument("--parsed", required=True, help="Path to parsed_document.json")
    p_asm.add_argument("--out", required=True, help="Path to /app/output/result.json")
    p_asm.add_argument("--overrides", default=None, help="Optional JSON with task-specific answers/fields")
    p_asm.add_argument("--status", default="auto", choices=["auto", "completed", "partial", "cannot_determine", "refused", "failed"])
    p_asm.add_argument("--note", default="Automated layout-aware parse and contract assembly.")

    p_val = sub.add_parser("validate", help="Validate result.json against case.json contract")
    p_val.add_argument("--case", required=True, help="Path to /input/case.json")
    p_val.add_argument("--result", required=True, help="Path to /app/output/result.json")

    args = parser.parse_args(argv)

    if args.cmd == "inspect":
        plan = inspect_case(args.case, args.task)
        txt = json.dumps(plan, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(txt, encoding="utf-8")
        print(txt)
        return 0

    if args.cmd == "assemble":
        res = assemble_result(
            case_path=args.case,
            parsed_json_path=args.parsed,
            out_path=args.out,
            overrides_path=args.overrides,
            status_override=args.status,
            change_note=args.note,
        )
        print(json.dumps({"assembled": args.out, "case_id": res["case_id"], "status": res["status"]}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "validate":
        report = validate_result(args.case, args.result)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["valid"] else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
