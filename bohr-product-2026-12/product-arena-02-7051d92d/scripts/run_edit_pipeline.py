#!/usr/bin/env python3
"""Academic Language Editing Pipeline (Command 1 of 2).

Usage:
  Initial inspection & workspace prep:
    python3 -B /skills/weekly-skill/scripts/run_edit_pipeline.py \
      --input-dir /input --work-dir /app/work --output-dir /app/output

  Apply semantic edits, restore masks, audit invariants, and emit final deliverables:
    python3 -B /skills/weekly-skill/scripts/run_edit_pipeline.py \
      --input-dir /input --work-dir /app/work --output-dir /app/output \
      --edits /app/work/edits.json
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import difflib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.ingest_and_contract import (
    discover_inputs,
    reconstruct_manuscript,
    restore_masks,
    segment_manuscript,
)
from lib.invariant_auditor import (
    extract_sentence_invariants,
    lint_sentence,
    load_editing_rules,
    run_full_audit,
)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_edits_file(edits_path: Path) -> Tuple[Dict[str, Any], List[str]]:
    warnings: List[str] = []
    if not edits_path.exists():
        return {}, [f"MISSING_EDITS_FILE: {edits_path}"]
    try:
        raw = json.loads(edits_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {}, [f"MALFORMED_EDITS_FILE: {exc}"]

    if isinstance(raw, list):
        return {"sentence_edits": raw}, warnings
    if isinstance(raw, dict):
        return raw, warnings
    return {}, ["MALFORMED_EDITS_FILE: root must be a JSON object or list"]


def _resolve_glossary_with_overrides(
    glossary: List[Dict[str, Any]],
    conflicts: List[Dict[str, Any]],
    resolutions: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    res_map: Dict[str, Dict[str, str]] = {}
    if isinstance(resolutions, list):
        for r in resolutions:
            if isinstance(r, dict):
                term = str(r.get("term") or r.get("source_term") or "").strip().lower()
                chosen = str(r.get("chosen") or r.get("target_term") or "").strip()
                if term and chosen:
                    res_map[term] = {"chosen": chosen, "reason": str(r.get("reason") or "").strip()}
    elif isinstance(resolutions, dict):
        for k, v in resolutions.items():
            if isinstance(v, str) and v.strip():
                res_map[str(k).strip().lower()] = {"chosen": v.strip(), "reason": "Resolved via edits.json"}
            elif isinstance(v, dict) and (v.get("chosen") or v.get("target_term")):
                res_map[str(k).strip().lower()] = {
                    "chosen": str(v.get("chosen") or v.get("target_term")).strip(),
                    "reason": str(v.get("reason") or "").strip(),
                }

    updated_glossary: List[Dict[str, Any]] = []
    remaining_conflicts: List[Dict[str, Any]] = []
    for g in glossary:
        g_copy = dict(g)
        key = g_copy.get("source_term", "").lower()
        if key in res_map:
            old_tgt = g_copy.get("target_term", "")
            new_tgt = res_map[key]["chosen"]
            if old_tgt and old_tgt.lower() != new_tgt.lower():
                forb = list(g_copy.get("forbidden_variants") or [])
                if old_tgt not in forb:
                    forb.append(old_tgt)
                g_copy["forbidden_variants"] = forb
            g_copy["target_term"] = new_tgt
            g_copy["conflict"] = False
            g_copy["resolution_reason"] = res_map[key]["reason"]
        updated_glossary.append(g_copy)

    for c in conflicts:
        if c.get("source_term", "").lower() not in res_map:
            remaining_conflicts.append(c)

    return updated_glossary, remaining_conflicts


def _render_edit_log_md(
    case_id: str,
    register: str,
    status: str,
    audit_summary: Dict[str, Any],
    records: List[Dict[str, Any]],
    glossary: List[Dict[str, Any]],
    human_review_items: List[Dict[str, Any]],
    uncertainty: List[Dict[str, Any]],
) -> str:
    lines: List[str] = [
        f"# Academic Language Editing Report — `{case_id}`",
        "",
        f"- **Status**: `{status}`",
        f"- **Target Register**: `{register}`",
        f"- **Audit Verdict**: `{audit_summary.get('verdict')}`",
        f"- **Sentences**: {audit_summary.get('total_sentences', 0)} total, {audit_summary.get('edited_sentences', 0)} edited, mean edit ratio `{audit_summary.get('mean_edit_ratio', 0.0)}`",
        f"- **Fidelity Rates**: numeric/unit `{audit_summary.get('numeric_unit_fidelity_rate', 0.0):.1%}`, citation/ref `{audit_summary.get('citation_crossref_fidelity_rate', 0.0):.1%}`, qualifier/causal `{audit_summary.get('qualifier_causal_conservation_rate', 0.0):.1%}`, negation/scope `{audit_summary.get('negation_scope_fidelity_rate', 0.0):.1%}`, glossary `{audit_summary.get('glossary_adherence_rate', 0.0):.1%}`",
        "",
    ]

    if uncertainty:
        lines.append("## Uncertainties & Warnings")
        lines.append("")
        for u in uncertainty:
            lines.append(f"- **[{u.get('code', 'INFO')}]** {u.get('message', '')}")
        lines.append("")

    if human_review_items:
        lines.append("## Human Confirmation Checklist")
        lines.append("")
        for item in human_review_items:
            lines.append(f"- `{item.get('sent_id')}` ({item.get('code', 'REVIEW')} / {item.get('risk_level', 'medium')}): {item.get('message', '')}")
        lines.append("")

    if glossary:
        lines.append("## Terminology Table")
        lines.append("")
        lines.append("| Source Term | Locked Target | Forbidden Variants | Conflict |")
        lines.append("|---|---|---|---|")
        for g in glossary:
            forb = ", ".join(g.get("forbidden_variants") or []) or "-"
            conf = "YES (unresolved)" if g.get("conflict") else "no"
            lines.append(f"| {g.get('source_term', '')} | {g.get('target_term', '')} | {forb} | {conf} |")
        lines.append("")

    lines.append("## Sentence-by-Sentence Edit Log")
    lines.append("")
    lines.append("| ID | Section | Edit Type | Risk | Original | Revised | Rationale |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in records:
        orig_esc = r["original"].replace("|", "\\|").replace("\n", " ")
        rev_esc = r["revised"].replace("|", "\\|").replace("\n", " ")
        rat_esc = (r.get("rationale") or "-").replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {r['sent_id']} | {r.get('section', '')} | {r.get('edit_type', 'no_change')} | {r.get('risk_level', 'none')} | {orig_esc} | {rev_esc} | {rat_esc} |"
        )
    lines.append("")
    return "\n".join(lines)


def _write_edit_log_csv(path: Path, records: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["sent_id", "section", "block_type", "edit_type", "risk_level", "original", "revised", "rationale"])
        for r in records:
            writer.writerow([
                r["sent_id"],
                r.get("section", ""),
                r.get("block_type", ""),
                r.get("edit_type", ""),
                r.get("risk_level", ""),
                r["original"].replace("\n", " "),
                r["revised"].replace("\n", " "),
                (r.get("rationale") or "").replace("\n", " "),
            ])


def _apply_dynamic_contract(
    result: Dict[str, Any],
    contract: Dict[str, Any],
    extra_fields: Dict[str, Any],
    output_dir: Path,
    polished_text: str,
    records: List[Dict[str, Any]],
    edit_log_md: str,
    diff_text: str,
) -> List[str]:
    """Map pipeline outputs onto arbitrary case.json output_contract fields & files."""
    alias_map = {
        "polished_text": polished_text,
        "revised_text": polished_text,
        "edited_text": polished_text,
        "final_text": polished_text,
        "output_text": polished_text,
        "polished_manuscript": polished_text,
        "revised_manuscript": polished_text,
        "manuscript": polished_text,
        "edits": records,
        "edit_records": records,
        "edit_log": records,
        "changes": records,
        "change_log": records,
        "modifications": records,
        "revisions": records,
        "terminology": result["glossary"],
        "term_table": result["glossary"],
        "human_review": result["human_review_items"],
        "review_items": result["human_review_items"],
        "manual_checks": result["human_review_items"],
        "uncertainties": result["uncertainty"],
        "warnings": result["uncertainty"],
        "provenance": result["sources"],
        "audit": result["audit_summary"],
        "qa_report": result["audit_summary"],
        "diff": diff_text,
        "edit_diff": diff_text,
        "report": edit_log_md,
        "summary": (
            f"Processed {result['audit_summary'].get('total_sentences', 0)} sentences "
            f"({result['audit_summary'].get('edited_sentences', 0)} edited); "
            f"status={result['status']}, audit_verdict={result['audit_summary'].get('verdict')}."
        ),
    }

    missing_custom: List[str] = []
    for req_field in contract.get("required_fields", []):
        if req_field in extra_fields and extra_fields[req_field] is not None:
            result[req_field] = extra_fields[req_field]
        elif req_field in result and result[req_field] is not None:
            continue
        elif req_field in alias_map:
            result[req_field] = alias_map[req_field]
        elif req_field.lower() in alias_map:
            result[req_field] = alias_map[req_field.lower()]
        else:
            result[req_field] = f"[UNFILLED_CUSTOM_CONTRACT_FIELD:{req_field}]"
            missing_custom.append(req_field)

    # Ensure required custom files exist under output_dir
    for req_file in contract.get("required_files", []):
        rel = Path(req_file)
        target = output_dir / rel.name if rel.parent == Path(".") else (output_dir / rel)
        if target.exists() and target.stat().st_size > 0:
            continue
        low = target.name.lower()
        target.parent.mkdir(parents=True, exist_ok=True)
        if low.endswith(".csv"):
            _write_edit_log_csv(target, records)
        elif low.endswith(".json"):
            if "gloss" in low or "term" in low:
                _write_json(target, result["glossary"])
            elif "audit" in low or "qa" in low:
                _write_json(target, result["audit_summary"])
            else:
                _write_json(target, records)
        elif low.endswith((".diff", ".patch")) or "diff" in low:
            target.write_text(diff_text, encoding="utf-8")
        elif "report" in low or "log" in low or "review" in low:
            target.write_text(edit_log_md, encoding="utf-8")
        elif low.endswith((".md", ".txt", ".tex")):
            target.write_text(polished_text, encoding="utf-8")

    return missing_custom


def run_pipeline(
    input_dir: Path,
    work_dir: Path,
    output_dir: Path,
    edits_path: Optional[Path] = None,
    explicit_manuscript: Optional[Path] = None,
    register_override: Optional[str] = None,
    lang_override: Optional[str] = None,
) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    rules = load_editing_rules(SKILL_ROOT / "references" / "editing_rules.json")
    discovered = discover_inputs(input_dir, explicit_manuscript=explicit_manuscript)

    edits_payload: Dict[str, Any] = {}
    edits_warnings: List[str] = []
    edits_applied = False
    if edits_path is not None:
        edits_payload, edits_warnings = _load_edits_file(edits_path)
        if not edits_warnings:
            edits_applied = True

    reg_info = dict(discovered["register_info"])
    if register_override:
        reg_info["register"] = register_override
        reg_info["register_status"] = "specified"
    elif edits_payload.get("register_choice"):
        reg_info["register"] = str(edits_payload["register_choice"]).strip()
        reg_info["register_status"] = "specified"

    if lang_override:
        reg_info["target_language"] = lang_override

    register = reg_info["register"]
    minimal_edit_mode = bool(reg_info.get("minimal_edit_mode", True))

    glossary, remaining_conflicts = _resolve_glossary_with_overrides(
        discovered["glossary"],
        discovered["glossary_conflicts"],
        edits_payload.get("glossary_resolutions"),
    )

    seg_data = segment_manuscript(discovered["manuscript_text"], discovered["source_format"])
    blocks = seg_data["blocks"]
    sentences = seg_data["sentences"]
    acronym_audit = seg_data["acronym_audit"]

    # Build pre-edit workspace sentences with invariants & lint hints
    workspace_sentences: List[Dict[str, Any]] = []
    for s in sentences:
        invs = extract_sentence_invariants(s["original"], rules)
        hints = lint_sentence(s["original"], register, glossary, rules)
        workspace_sentences.append({
            "sent_id": s["sent_id"],
            "para_id": s["para_id"],
            "section": s["section"],
            "block_type": s["block_type"],
            "original": s["original"],
            "masked_text": s["masked_text"],
            "invariants": invs,
            "lint_hints": hints,
        })

    # Snapshot immutable input state
    snapshot = {
        "case_id": discovered["case_id"],
        "manuscript_source": discovered["manuscript_source"],
        "source_format": discovered["source_format"],
        "detected_language": discovered["detected_language"],
        "register_info": reg_info,
        "output_contract": discovered["output_contract"],
        "glossary": discovered["glossary"],
        "glossary_conflicts": discovered["glossary_conflicts"],
        "acronym_audit": acronym_audit,
        "sources": discovered["sources_used"],
        "sentences": sentences,
    }
    _write_json(work_dir / "case_snapshot.json", snapshot)

    # Map edits onto sentences (schema-agnostic)
    edit_entries_by_sid: Dict[str, Dict[str, Any]] = {}
    edit_entries_by_orig: Dict[str, Dict[str, Any]] = {}
    raw_edits = (
        edits_payload.get("sentence_edits")
        or edits_payload.get("edits")
        or edits_payload.get("sentences")
        or edits_payload.get("revisions")
        or edits_payload.get("changes")
        or []
    )
    if isinstance(raw_edits, list):
        for item in raw_edits:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("sent_id") or item.get("id") or item.get("sentence_id") or "").strip()
            if sid:
                edit_entries_by_sid[sid] = item
            elif isinstance(item.get("original"), str):
                edit_entries_by_orig[item["original"].strip()] = item

    # Support single-block polished_text override if no sentence_edits provided
    if not edit_entries_by_sid and not edit_entries_by_orig and isinstance(edits_payload.get("polished_text"), str) and len(sentences) == 1:
        edit_entries_by_sid[sentences[0]["sent_id"]] = {
            "sent_id": sentences[0]["sent_id"],
            "revised": edits_payload["polished_text"],
            "edit_type": "clarity",
            "rationale": "Full-text single-unit revision",
        }

    revised_map: Dict[str, str] = {}
    edit_meta_map: Dict[str, Dict[str, Any]] = {}
    leaked_mask_notes: List[str] = []

    for s in sentences:
        sid = s["sent_id"]
        orig = s["original"]
        entry = edit_entries_by_sid.get(sid) or edit_entries_by_orig.get(orig.strip())
        if entry:
            raw_rev = entry.get("revised") or entry.get("after") or entry.get("polished") or entry.get("edited") or entry.get("target_text") or entry.get("text")
            if isinstance(raw_rev, str) and raw_rev.strip():
                restored, leaked = restore_masks(raw_rev.strip(), s["mask_map"])
                if leaked:
                    leaked_mask_notes.append(f"{sid}: {leaked}")
                revised_map[sid] = restored
            else:
                revised_map[sid] = orig
            edit_meta_map[sid] = {
                "edit_type": str(entry.get("edit_type") or entry.get("type") or entry.get("category") or ("no_change" if revised_map[sid] == orig else "clarity")),
                "rationale": str(entry.get("rationale") or entry.get("reason") or entry.get("explanation") or ""),
                "human_confirm": bool(entry.get("human_confirm") or entry.get("needs_review") or False),
                "notes": str(entry.get("notes") or ""),
            }
        else:
            revised_map[sid] = orig
            edit_meta_map[sid] = {
                "edit_type": "no_change",
                "rationale": "No modification needed" if edits_applied else "Pending semantic review",
                "human_confirm": False,
                "notes": "",
            }

    audit_result = run_full_audit(
        sentences=sentences,
        revised_map=revised_map,
        edit_meta_map=edit_meta_map,
        register=register,
        glossary=glossary,
        rules=rules,
        minimal_edit_mode=minimal_edit_mode,
    )

    per_sent_audit = {a["sent_id"]: a for a in audit_result["per_sentence"]}
    records: List[Dict[str, Any]] = []
    change_records: List[Dict[str, Any]] = []
    human_review_items: List[Dict[str, Any]] = []

    for s in sentences:
        sid = s["sent_id"]
        orig = s["original"]
        rev = revised_map[sid]
        meta = edit_meta_map[sid]
        aud = per_sent_audit.get(sid, {})
        changed = rev != orig
        rec = {
            "sent_id": sid,
            "para_id": s["para_id"],
            "section": s["section"],
            "block_type": s["block_type"],
            "original": orig,
            "revised": rev,
            "changed": changed,
            "edit_type": meta["edit_type"] if changed else "no_change",
            "rationale": meta["rationale"],
            "edit_ratio": aud.get("edit_ratio", 0.0),
            "risk_level": aud.get("risk_level", "none"),
            "issues": aud.get("issues", []),
            "human_confirm": meta["human_confirm"] or aud.get("risk_level") in ("medium", "high"),
            "notes": meta["notes"],
        }
        records.append(rec)
        if changed:
            change_records.append({
                "sent_id": sid,
                "section": s["section"],
                "original": orig,
                "revised": rev,
                "edit_type": rec["edit_type"],
                "rationale": rec["rationale"],
                "risk_level": rec["risk_level"],
            })
        if rec["human_confirm"]:
            issue_msgs = "; ".join(i["message"] for i in rec["issues"])
            human_review_items.append({
                "sent_id": sid,
                "code": rec["issues"][0]["code"] if rec["issues"] else "HUMAN_CONFIRM",
                "risk_level": rec["risk_level"] if rec["risk_level"] != "none" else "medium",
                "message": issue_msgs or meta["notes"] or "Marked for author confirmation.",
                "original": orig,
                "revised": rev,
            })

    polished_text = reconstruct_manuscript(blocks, revised_map)
    diff_lines = list(
        difflib.unified_diff(
            discovered["manuscript_text"].splitlines(),
            polished_text.splitlines(),
            fromfile=f"a/{discovered['manuscript_source'] or 'original'}",
            tofile="b/polished_manuscript",
            lineterm="",
        )
    )
    diff_text = "\n".join(diff_lines) + ("\n" if diff_lines else "")

    # Assemble uncertainty list
    uncertainty: List[Dict[str, Any]] = []
    for w in discovered["warnings"] + edits_warnings:
        code = w.split(":", 1)[0].strip() if ":" in w else "INPUT_WARNING"
        uncertainty.append({"code": code, "message": w})

    if reg_info["register_status"] == "unspecified":
        uncertainty.append({
            "code": "UNKNOWN_REGISTER",
            "message": f"Target genre/register not specified; defaulted to '{register}'. Confirm register in edits.json -> register_choice.",
        })

    for conf in remaining_conflicts:
        uncertainty.append({"code": conf["code"], "message": conf["message"], "source_term": conf["source_term"]})

    for a_iss in acronym_audit.get("issues", []):
        uncertainty.append({"code": a_iss["code"], "message": a_iss["message"]})

    for iss in audit_result["issues"]:
        if iss["severity"] in ("CRITICAL", "MAJOR"):
            uncertainty.append({
                "code": iss["code"],
                "severity": iss["severity"],
                "sent_id": iss["sent_id"],
                "message": iss["message"],
            })

    total_lint_hints = sum(len(ws["lint_hints"]) for ws in workspace_sentences)
    if not edits_applied and total_lint_hints > 0:
        uncertainty.append({
            "code": "PENDING_SEMANTIC_EDITS",
            "message": f"Initial baseline pass detected {total_lint_hints} lint/style hints across {len(sentences)} sentences; supply --edits /app/work/edits.json.",
        })

    # Honest status determination
    crit_count = audit_result["summary"]["critical_issues"]
    has_empty = len(sentences) == 0
    has_trunc = any(u["code"] == "SOURCE_TRUNCATED" for u in uncertainty)
    if has_empty:
        status = "blocked"
    elif (
        crit_count > 0
        or len(remaining_conflicts) > 0
        or has_trunc
        or (not edits_applied and total_lint_hints > 0)
        or edits_warnings
    ):
        status = "partial"
    else:
        status = "completed"

    # Emit editable artifacts under output_dir
    out_ext = "tex" if discovered["source_format"] == "tex" else ("txt" if discovered["source_format"] == "txt" else "md")
    polished_path = output_dir / f"polished_manuscript.{out_ext}"
    polished_path.write_text(polished_text, encoding="utf-8")

    edit_log_md = _render_edit_log_md(
        case_id=discovered["case_id"],
        register=register,
        status=status,
        audit_summary=audit_result["summary"],
        records=records,
        glossary=glossary,
        human_review_items=human_review_items,
        uncertainty=uncertainty,
    )
    edit_log_md_path = output_dir / "edit_log.md"
    edit_log_md_path.write_text(edit_log_md, encoding="utf-8")

    edit_log_json_path = output_dir / "edit_log.json"
    _write_json(edit_log_json_path, records)

    glossary_path = output_dir / "glossary.json"
    _write_json(glossary_path, {"entries": glossary, "unresolved_conflicts": remaining_conflicts, "acronym_audit": acronym_audit})

    diff_path = output_dir / "edit_diff.txt"
    diff_path.write_text(diff_text if diff_text else "(no textual differences)\n", encoding="utf-8")

    audit_path = output_dir / "audit_report.json"
    _write_json(audit_path, audit_result)

    deliverables = {
        "result_json": str(output_dir / "result.json"),
        "polished_manuscript": str(polished_path),
        "edit_log_md": str(edit_log_md_path),
        "edit_log_json": str(edit_log_json_path),
        "glossary_json": str(glossary_path),
        "edit_diff": str(diff_path),
        "audit_report": str(audit_path),
    }

    result: Dict[str, Any] = {
        "case_id": discovered["case_id"],
        "status": status,
        "register": register,
        "register_status": reg_info["register_status"],
        "target_language": reg_info["target_language"],
        "sources": discovered["sources_used"],
        "polished_text": polished_text,
        "sentence_edits": records,
        "change_records": change_records,
        "glossary": glossary,
        "human_review_items": human_review_items,
        "uncertainty": uncertainty,
        "audit_summary": audit_result["summary"],
        "deliverables": deliverables,
    }

    extra_fields = edits_payload.get("extra_output_fields")
    if not isinstance(extra_fields, dict):
        extra_fields = {}

    missing_custom = _apply_dynamic_contract(
        result=result,
        contract=discovered["output_contract"],
        extra_fields=extra_fields,
        output_dir=output_dir,
        polished_text=polished_text,
        records=records,
        edit_log_md=edit_log_md,
        diff_text=diff_text,
    )

    _write_json(output_dir / "result.json", result)

    # Save concise Agent workspace
    workspace = {
        "case_id": discovered["case_id"],
        "manuscript_source": discovered["manuscript_source"],
        "detected_language": discovered["detected_language"],
        "register_info": reg_info,
        "total_sentences": len(sentences),
        "lint_hints_count": total_lint_hints,
        "glossary": glossary,
        "unresolved_glossary_conflicts": remaining_conflicts,
        "acronym_issues": acronym_audit.get("issues", []),
        "missing_custom_contract_fields": missing_custom,
        "required_contract_files": discovered["output_contract"].get("required_files", []),
        "sentences": workspace_sentences,
    }
    _write_json(work_dir / "edit_workspace.json", workspace)

    return {
        "case_id": discovered["case_id"],
        "status": status,
        "edits_applied": edits_applied,
        "total_sentences": len(sentences),
        "edited_sentences": audit_result["summary"]["edited_sentences"],
        "lint_hints_count": total_lint_hints,
        "unresolved_conflicts": len(remaining_conflicts),
        "missing_custom_contract_fields": missing_custom,
        "audit_verdict": audit_result["summary"]["verdict"],
        "result_path": str(output_dir / "result.json"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic academic language editing pipeline.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Input directory containing case.json and manuscript files")
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"), help="Working directory for snapshot and edit workspace")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"), help="Output directory for result.json and artifacts")
    parser.add_argument("--edits", type=Path, default=None, help="Path to Agent semantic edits JSON (/app/work/edits.json)")
    parser.add_argument("--manuscript", type=Path, default=None, help="Optional explicit manuscript file path")
    parser.add_argument("--register", type=str, default=None, choices=["journal_article", "grant_proposal", "rebuttal", "thesis", "abstract"], help="Override detected academic register")
    parser.add_argument("--lang", type=str, default=None, help="Override detected target language")
    args = parser.parse_args()

    summary = run_pipeline(
        input_dir=args.input_dir,
        work_dir=args.work_dir,
        output_dir=args.output_dir,
        edits_path=args.edits,
        explicit_manuscript=args.manuscript,
        register_override=args.register,
        lang_override=args.lang,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
