#!/usr/bin/env python3
"""Two-step CLI workflow (prepare / finalize) for grounded scientific paper writing."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from consistency_audit import audit_deliverable
from material_parser import (
    discover_materials,
    extract_case_id,
    extract_output_contract,
    extract_task_instruction,
    index_facts_and_conflicts,
    read_material,
    safe_read_json,
    sha256_file,
)
from validate_output import validate_result


def _sanitize_json(obj: Any, path: str = "$", repaired: Optional[List[str]] = None) -> Any:
    if repaired is None:
        repaired = []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            repaired.append(f"{path}: non-finite float {obj!r} replaced with null")
            return None
        return obj
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v, f"{path}.{k}", repaired) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json(v, f"{path}[{i}]", repaired) for i, v in enumerate(obj)]
    return obj


def _write_finite_json(path: Path, obj: Any) -> List[str]:
    repaired: List[str] = []
    clean = _sanitize_json(obj, "$", repaired)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return repaired


def _format_brief_markdown(brief: Dict[str, Any]) -> str:
    lines: List[str] = [
        f"# Material & Provenance Brief (`{brief['case_id']}`)",
        "",
        f"- **Input status**: `{brief['input_status']}`",
        f"- **Contract shape**: `{brief['contract_shape']}`",
        f"- **Required `output_contract` fields**: {', '.join(f'`{k}`' for k in brief['contract_fields'])}",
        f"- **Design cue**: `{brief['index']['design_cue']}`",
        "",
        "## Task Instruction",
        brief["task_instruction"] or "_(None provided)_",
        "",
        "## Sources Read",
    ]
    if not brief["sources"]:
        lines.append("- _(No material files or inline sources discovered)_")
    for s in brief["sources"]:
        lines.append(
            f"- **{s['material_id']}** (`{s['path']}`): kind=`{s['kind']}`, status=`{s['parse_status']}`, "
            f"method=`{s['parse_method']}`, chars={s['char_length']}, sha256=`{s['sha256']}`"
        )

    lines.extend(["", "## Extracted Key Facts (Sample)"])
    facts = brief["index"]["extracted_facts"]
    if not facts:
        lines.append("- _(No numeric/statistical facts extracted)_")
    for f in facts[:40]:
        lines.append(f"- [{f['source_id']}:L{f['line']}] ({f['type']}) `{f['value']}` — {f['quote']}")

    lines.extend(["", "## References Inventory"])
    refs = brief["index"]["references_inventory"]
    if not refs:
        lines.append("- _(No bibliography/references parsed)_")
    for r in refs[:40]:
        lines.append(
            f"- **[{r['ref_id']}]** {r.get('authors') or '(no authors)'} ({r.get('year') or 'n.d.'}). "
            f"{r.get('title') or '(no title)'} | DOI: `{r.get('doi')}` | missing={r.get('missing_fields')}"
        )

    lines.extend(["", "## Potential Conflicts & Gaps"])
    conflicts = brief["index"]["potential_conflicts"]
    gaps = brief["gaps"]
    if not conflicts and not gaps:
        lines.append("- _(None detected automatically)_")
    for c in conflicts:
        lines.append(f"- **CONFLICT** (`{c['kind']}`): {c['detail']}")
    for g in gaps:
        lines.append(f"- **GAP** (`{g['kind']}`): {g['detail']}")

    return "\n".join(lines) + "\n"


def run_prepare(
    case_path: Path,
    task_path: Optional[Path],
    input_dir: Path,
    work_dir: Path,
    strict: bool = False,
) -> Tuple[Dict[str, Any], int]:
    work_dir.mkdir(parents=True, exist_ok=True)
    case_obj, case_err = safe_read_json(case_path)

    task_text = ""
    if task_path and task_path.exists() and task_path.is_file():
        task_text = task_path.read_text(encoding="utf-8", errors="replace")

    input_status = "ok"
    gaps: List[Dict[str, Any]] = []
    if case_err is not None:
        input_status = "input_error"
        gaps.append({"kind": "case_json_error", "detail": case_err})
    elif not isinstance(case_obj, dict):
        input_status = "input_error"
        gaps.append({"kind": "case_json_non_object", "detail": f"Expected JSON object, got {type(case_obj).__name__}"})

    case_id = extract_case_id(case_obj)
    task_instruction = extract_task_instruction(case_obj, task_text)
    contract_fields, contract_shape, contract_warnings = extract_output_contract(case_obj)
    for w in contract_warnings:
        gaps.append({"kind": "output_contract_warning", "detail": w})

    discovered = discover_materials(case_obj, input_dir, case_path=case_path, task_path=task_path) if input_status == "ok" else []
    parsed_materials = [read_material(item, idx) for idx, item in enumerate(discovered, 1)]

    for mat in parsed_materials:
        if mat["parse_status"] != "ok":
            gaps.append({
                "kind": "material_unreadable_or_incomplete",
                "material_id": mat["material_id"],
                "path": mat["path"],
                "detail": f"{mat['parse_status']} ({mat['parse_method']})",
            })

    index_data = index_facts_and_conflicts(parsed_materials, case_obj, task_instruction)

    for r in index_data["references_inventory"]:
        if r.get("missing_fields"):
            gaps.append({
                "kind": "reference_metadata_incomplete",
                "ref_id": r.get("ref_id"),
                "detail": f"Missing fields {r['missing_fields']} in ref {r.get('ref_id')} (source {r.get('source_id')})",
            })

    source_summaries = [
        {k: v for k, v in m.items() if k not in ("text", "bib_entries")}
        for m in parsed_materials
    ]

    brief: Dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "case_path": str(case_path),
        "case_sha256": sha256_file(case_path) if case_path.exists() and case_path.is_file() else None,
        "case_id": case_id,
        "input_status": input_status,
        "task_instruction": task_instruction,
        "contract_shape": contract_shape,
        "contract_fields": contract_fields,
        "sources": source_summaries,
        "materials_full": parsed_materials,
        "index": index_data,
        "gaps": gaps,
    }

    _write_finite_json(work_dir / "material_brief.json", brief)
    (work_dir / "material_brief.md").write_text(_format_brief_markdown(brief), encoding="utf-8")

    # Build draft payload template with exact contract fields
    template: Dict[str, Any] = {}
    for k in contract_fields:
        if k == "case_id":
            template[k] = case_id
        elif k in ("preserved_facts", "evidence_map", "change_log"):
            template[k] = []
        else:
            template[k] = ""
    template.setdefault("deliverable", "")
    template.setdefault("preserved_facts", [])
    template.setdefault("evidence_map", [])
    template.setdefault("change_log", [])
    template.setdefault("uncertainties", [])
    _write_finite_json(work_dir / "draft_payload_template.json", template)

    summary = {
        "ok": input_status == "ok",
        "case_id": case_id,
        "input_status": input_status,
        "contract_fields": list(contract_fields.keys()),
        "sources_count": len(source_summaries),
        "facts_count": len(index_data["extracted_facts"]),
        "references_count": len(index_data["references_inventory"]),
        "conflicts_count": len(index_data["potential_conflicts"]),
        "gaps_count": len(gaps),
        "brief_md": str(work_dir / "material_brief.md"),
        "brief_json": str(work_dir / "material_brief.json"),
        "template_json": str(work_dir / "draft_payload_template.json"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if strict and input_status != "ok":
        return brief, 2
    return brief, 0


def _resolve_field_from_payload(field: str, payload: Dict[str, Any]) -> Tuple[bool, Any]:
    if field in payload:
        return True, payload[field]
    aliases = {
        "deliverable": ("manuscript", "draft", "text", "output_text", "paper", "content"),
        "manuscript": ("deliverable", "draft", "text", "content"),
        "preserved_facts": ("facts", "fact_list", "key_facts"),
        "evidence_map": ("evidence", "citations_map", "provenance_map", "evidence_mapping"),
        "change_log": ("changes", "change_records", "modifications", "revision_log"),
    }
    for cand in aliases.get(field, ()):
        if cand in payload:
            return True, payload[cand]
    return False, None


def _deliverable_to_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    return json.dumps(val, ensure_ascii=False, indent=2)


def _write_editable_artifact(out_dir: Path, deliverable_val: Any) -> List[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[str] = []
    if isinstance(deliverable_val, str):
        text = deliverable_val
        is_tex = bool(re.search(r"\\(?:documentclass|section\*?)\b", text)) and not re.search(r"^#{1,6}\s+", text, re.M)
        fname = "deliverable.tex" if is_tex else "deliverable.md"
        (out_dir / fname).write_text(text, encoding="utf-8")
        written.append(fname)
    elif isinstance(deliverable_val, (dict, list)) and deliverable_val:
        _write_finite_json(out_dir / "deliverable.json", deliverable_val)
        written.append("deliverable.json")
        md_lines = ["# Deliverable (Structured Summary)", "", "```json", json.dumps(deliverable_val, ensure_ascii=False, indent=2), "```", ""]
        (out_dir / "deliverable.md").write_text("\n".join(md_lines), encoding="utf-8")
        written.append("deliverable.md")
    return written


def run_finalize(
    case_path: Path,
    task_path: Optional[Path],
    input_dir: Path,
    work_dir: Path,
    out_dir: Path,
    payload_path: Optional[Path],
    deliverable_path: Optional[Path],
    strict: bool = False,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    brief_path = work_dir / "material_brief.json"
    if not brief_path.exists():
        brief, _ = run_prepare(case_path, task_path, input_dir, work_dir, strict=False)
    else:
        brief, brief_err = safe_read_json(brief_path)
        if brief_err or not isinstance(brief, dict):
            brief, _ = run_prepare(case_path, task_path, input_dir, work_dir, strict=False)

    case_id = brief["case_id"]
    contract_fields: Dict[str, str] = brief["contract_fields"]
    sources: List[Dict[str, Any]] = brief["sources"]
    uncertainties: List[Dict[str, Any]] = []
    for g in brief.get("gaps", []):
        uncertainties.append(dict(g))
    for c in brief.get("index", {}).get("potential_conflicts", []):
        uncertainties.append({"kind": c["kind"], "detail": c["detail"], "sources": c.get("sources", [])})

    change_records: List[Dict[str, Any]] = [
        {
            "step": "prepare",
            "tool": "paper_workflow.py",
            "case_sha256": brief.get("case_sha256"),
            "sources_scanned": len(sources),
        }
    ]

    # Case 1: Input error in case.json
    if brief["input_status"] == "input_error":
        result_obj: Dict[str, Any] = {}
        for k in contract_fields:
            result_obj[k] = case_id if k == "case_id" else None
        result_obj["case_id"] = case_id
        result_obj["status"] = "input_error"
        result_obj["sources"] = sources
        result_obj["uncertainties"] = uncertainties
        change_records.append({"step": "finalize", "tool": "paper_workflow.py", "outcome": "input_error"})
        result_obj["change_records"] = change_records
        _write_finite_json(out_dir / "result.json", result_obj)
        ok, errs, warns, code = validate_result(out_dir / "result.json", case_path=case_path, work_dir=work_dir, out_dir=out_dir)
        print(json.dumps({"ok": ok, "status": "input_error", "validation_errors": errs, "warnings": warns}, ensure_ascii=False, indent=2))
        return code

    # Load draft payload & optional deliverable file
    payload: Dict[str, Any] = {}
    used_fallback = False
    resolved_payload = payload_path or (work_dir / "draft_payload.json")
    if resolved_payload and resolved_payload.exists():
        p_obj, p_err = safe_read_json(resolved_payload)
        if p_err or not isinstance(p_obj, dict):
            uncertainties.append({"kind": "payload_parse_error", "detail": p_err or "payload not a JSON object"})
            used_fallback = True
        else:
            payload = p_obj
    else:
        used_fallback = True

    resolved_deliv_file = deliverable_path or (work_dir / "deliverable.md")
    if (not payload.get("deliverable")) and resolved_deliv_file and resolved_deliv_file.exists():
        file_text = resolved_deliv_file.read_text(encoding="utf-8", errors="replace")
        if file_text.strip():
            payload["deliverable"] = file_text
            used_fallback = False

    # Check if there is any readable evidence at all
    readable_sources = [s for s in sources if s.get("parse_status") == "ok" and s.get("char_length", 0) > 0]
    unreadable_sources = [s for s in sources if s.get("parse_status") != "ok"]
    has_any_material_text = len(readable_sources) > 0 or bool(brief.get("task_instruction", "").strip())

    # Assemble fallback deliverable if agent didn't supply payload yet
    if used_fallback and not payload.get("deliverable"):
        uncertainties.append({
            "kind": "draft_payload_not_provided",
            "detail": "finalize ran without draft_payload.json; generated honest partial summary from indexed materials.",
        })
        payload["deliverable"] = (
            f"# Partial Material Summary ({case_id})\n\n"
            f"[MISSING: Full drafted prose payload was not supplied; see extracted facts below.]\n\n"
            + (work_dir / "material_brief.md").read_text(encoding="utf-8", errors="replace")
        )
        payload.setdefault("preserved_facts", brief["index"]["extracted_facts"][:30])
        payload.setdefault("evidence_map", [])
        payload.setdefault("change_log", [{"action": "auto_fallback_summary", "reason": "draft_payload.json absent", "needs_human_review": True}])

    # Merge payload uncertainties if provided
    if isinstance(payload.get("uncertainties"), list):
        for u in payload["uncertainties"]:
            if u not in uncertainties:
                uncertainties.append(u)

    deliverable_val = payload.get("deliverable")
    if deliverable_val is None:
        for k in contract_fields:
            if k != "case_id":
                found, v = _resolve_field_from_payload(k, payload)
                if found and v is not None:
                    deliverable_val = v
                    break

    deliverable_text = _deliverable_to_text(deliverable_val)
    audit_report = audit_deliverable(
        deliverable_text=deliverable_text,
        material_brief=brief,
        evidence_map=payload.get("evidence_map"),
        preserved_facts=payload.get("preserved_facts"),
    )

    for w in audit_report.get("warnings", []):
        uncertainties.append({"kind": "consistency_audit_warning", "detail": w})
    for u_num in audit_report.get("ungrounded_numbers", [])[:10]:
        uncertainties.append({
            "kind": "ungrounded_number",
            "detail": f"Line {u_num['line']}: number `{u_num['value']}` not matched in indexed input materials ({u_num['context']})",
        })
    for u_cit in audit_report.get("unresolved_citations", [])[:10]:
        uncertainties.append({
            "kind": "unresolved_citation",
            "detail": f"Citation `{u_cit['token']}` not matched in parsed references inventory",
        })

    # Determine honest status
    result_obj = {}
    unbound_fields: List[str] = []
    for k in contract_fields:
        if k == "case_id":
            result_obj[k] = case_id
            continue
        found, val = _resolve_field_from_payload(k, payload)
        if found and val is not None:
            result_obj[k] = val
        else:
            result_obj[k] = None
            unbound_fields.append(k)
            uncertainties.append({
                "kind": "output_contract_field_unbound",
                "field": k,
                "detail": f"Contract field `{k}` not populated by payload or materials.",
            })

    # Preserve canonical provenance fields at top level
    result_obj["case_id"] = case_id
    if not has_any_material_text or (sources and len(readable_sources) == 0):
        status = "insufficient_evidence"
    elif (
        used_fallback
        or bool(unbound_fields)
        or bool(unreadable_sources)
        or not audit_report["passed"]
        or str(payload.get("status", "")).lower() == "partial"
    ):
        status = "partial"
    elif str(payload.get("status", "")).lower() in ("completed", "answered"):
        status = str(payload["status"]).lower()
    else:
        status = "completed"

    written_artifacts = _write_editable_artifact(out_dir, deliverable_val)
    change_records.append({
        "step": "finalize",
        "tool": "paper_workflow.py",
        "status": status,
        "written_artifacts": written_artifacts,
        "audit_passed": audit_report["passed"],
        "audit_stats": audit_report["stats"],
    })

    result_obj["status"] = status
    result_obj["sources"] = sources
    result_obj["uncertainties"] = uncertainties
    result_obj["change_records"] = change_records

    repaired = _write_finite_json(out_dir / "result.json", result_obj)
    if repaired:
        uncertainties.append({"kind": "nonfinite_repaired", "detail": "; ".join(repaired)})
        result_obj["uncertainties"] = uncertainties
        _write_finite_json(out_dir / "result.json", result_obj)

    _write_finite_json(work_dir / "audit_report.json", audit_report)

    ok, errs, warns, val_code = validate_result(
        result_path=out_dir / "result.json",
        case_path=case_path,
        work_dir=work_dir,
        out_dir=out_dir,
    )
    summary = {
        "ok": ok and (not strict or len(audit_report["warnings"]) == 0),
        "case_id": case_id,
        "status": status,
        "result_json": str(out_dir / "result.json"),
        "artifacts": written_artifacts,
        "audit": audit_report["stats"],
        "audit_warnings": audit_report["warnings"],
        "validation_errors": errs,
        "validation_warnings": warns,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not ok:
        return val_code
    if strict and (audit_report["warnings"] or audit_report["critical_issues"]):
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Grounded scientific paper writing workflow CLI.")
    sub = ap.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare", help="Parse case.json, task.md, and all materials into /app/work.")
    p_prep.add_argument("--case", type=Path, default=Path("/input/case.json"))
    p_prep.add_argument("--task", type=Path, default=Path("/input/task.md"))
    p_prep.add_argument("--input-dir", type=Path, default=None)
    p_prep.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    p_prep.add_argument("--strict", action="store_true")

    p_fin = sub.add_parser("finalize", help="Audit draft payload, assemble result.json, and validate /app/output.")
    p_fin.add_argument("--case", type=Path, default=Path("/input/case.json"))
    p_fin.add_argument("--task", type=Path, default=Path("/input/task.md"))
    p_fin.add_argument("--input-dir", type=Path, default=None)
    p_fin.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    p_fin.add_argument("--out-dir", type=Path, default=Path("/app/output"))
    p_fin.add_argument("--payload", type=Path, default=None)
    p_fin.add_argument("--deliverable", type=Path, default=None)
    p_fin.add_argument("--strict", action="store_true")

    args = ap.parse_args()
    in_dir = args.input_dir or args.case.parent

    if args.command == "prepare":
        _, rc = run_prepare(args.case, args.task, in_dir, args.work_dir, strict=args.strict)
        return rc
    if args.command == "finalize":
        return run_finalize(
            args.case,
            args.task,
            in_dir,
            args.work_dir,
            args.out_dir,
            args.payload,
            args.deliverable,
            strict=args.strict,
        )
    return 2


if __name__ == "__main__":
    sys.exit(main())
