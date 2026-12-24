#!/usr/bin/env python3
"""Deterministic Reference & Citation Management Pipeline (Command 1 of 2).

Reads /input/case.json, /input/task.md, manuscript(s), bibliography files, and
optional source PDFs/texts; runs all six citation-management actions with full
provenance; writes editable artifacts and dynamic output_contract result.json.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib.dedup_and_verify import deduplicate_records, verify_records_and_link_sources
from lib.formatter import export_bibtex, export_ris
from lib.manuscript_engine import extract_inline_references, process_manuscript
from lib.parsers import discover_and_load_inputs, has_cjk


def load_json_file(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def sanitize_finite(obj: Any) -> Any:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {str(k): sanitize_finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_finite(v) for v in obj]
    return obj


def write_json_finite(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize_finite(data)
    text = json.dumps(clean, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8")


def try_export_docx_and_preview(
    revised_text: str,
    output_dir: Path,
    work_dir: Path,
) -> Dict[str, Any]:
    info: Dict[str, Any] = {"docx_written": False, "preview_pdf": "", "preview_pngs": [], "note": ""}
    try:
        import docx  # type: ignore
    except ImportError:
        info["note"] = "python-docx not installed; delivered editable Markdown alongside source DOCX."
        return info

    docx_path = output_dir / "revised_manuscript.docx"
    doc = docx.Document()
    for line in revised_text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("### "):
            doc.add_heading(s[4:], level=3)
        elif s.startswith("## "):
            doc.add_heading(s[3:], level=2)
        elif s.startswith("# "):
            doc.add_heading(s[2:], level=1)
        else:
            doc.add_paragraph(line)
    doc.save(str(docx_path))
    info["docx_written"] = True
    info["docx_path"] = str(docx_path)

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = shutil.which("pdftoppm")
    if soffice:
        try:
            proc = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(output_dir), str(docx_path)],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            pdf_path = output_dir / "revised_manuscript.pdf"
            if proc.returncode == 0 and pdf_path.exists():
                info["preview_pdf"] = str(pdf_path)
                if pdftoppm:
                    prefix = output_dir / "preview_page"
                    p2 = subprocess.run(
                        [pdftoppm, "-png", "-r", "120", str(pdf_path), str(prefix)],
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    if p2.returncode == 0:
                        info["preview_pngs"] = sorted(str(p) for p in output_dir.glob("preview_page*.png"))
        except Exception as exc:
            info["note"] = f"DOCX exported; preview render skipped due to error: {exc}"
    else:
        info["note"] = "DOCX exported; LibreOffice (soffice) not available for PDF/PNG preview rendering."
    return info


def build_audit_markdown(
    case_id: str,
    target_style: str,
    citation_mode: str,
    status: str,
    dedup_res: Dict[str, Any],
    ms_res: Dict[str, Any],
    ver_entries: List[Dict[str, Any]],
    uncertainty: List[Dict[str, Any]],
) -> str:
    lines: List[str] = [
        f"# Citation & Reference Audit Report (`{case_id}`)",
        "",
        f"- **Status**: `{status}`",
        f"- **Target Style**: `{target_style}` (`{citation_mode}`)",
        f"- **Canonical References**: {len(dedup_res['canonical_records'])} (Cited: {len(ms_res['reference_entries'])}, Orphans: {len(ms_res['orphan_references'])})",
        f"- **Deduplication Merges**: {len(dedup_res['dedup_merges'])} | **Ambiguous Pairs**: {len(dedup_res['ambiguous_pairs'])} | **Anti-False-Merge Protected**: {len(dedup_res['anti_false_merge_preserved'])}",
        f"- **In-Text Citation Occurrences**: {len(ms_res['citation_occurrences'])} (Renumbered/Updated: {len(ms_res['renumbering_map'])}, Inserted: {len(ms_res['insertion_actions'])})",
        f"- **Ghost / Unresolved Citations**: {len(ms_res['ghost_citations'])}",
        f"- **Zones Covered**: {', '.join(ms_res['zones_covered']) if ms_res['zones_covered'] else 'bibliography-only'}",
        "",
        "## 1. Deduplication & Anti-False-Merge Decisions (收得净)",
    ]
    if dedup_res["dedup_merges"]:
        for m in dedup_res["dedup_merges"]:
            rules = "; ".join(f"{e['rule']} (conf={e['confidence']}): {e['rationale']}" for e in m["merge_evidence"])
            lines.append(
                f"- **Merged `{m['canonical_id']}`** ({m['canonical_title'][:90]}): "
                f"sources={m['merged_source_ids']} from {m['source_files']}. "
                f"Preprint superseded={m['preprint_superseded']}. Basis: {rules}"
            )
    else:
        lines.append("- No duplicate bibliography clusters merged.")
    if dedup_res["anti_false_merge_preserved"]:
        lines.append("")
        lines.append("### Distinct Works Protected by Anti-False-Merge Guard")
        for afm in dedup_res["anti_false_merge_preserved"]:
            lines.append(f"- `{afm['record_ids']}` — `{afm['rule']}`: {afm['rationale']}")

    lines.extend(["", "## 2. Citation Placement & Renumbering Sync (挂得对 & 编得顺)"])
    if ms_res["numbering_defects_detected"]:
        for nd in ms_res["numbering_defects_detected"]:
            lines.append(f"- **Pre-existing defect (`{nd['code']}`)**: {nd['detail']}")
    if ms_res["insertion_actions"]:
        for ins in ms_res["insertion_actions"]:
            lines.append(
                f"- **Inserted** at line {ins['line']} ({ins['zone']}): `{ins['canonical_ids']}` "
                f"(trigger={ins['trigger']}, conf={ins['confidence']}; {ins['evidence']})"
            )
    if ms_res["renumbering_map"]:
        for rm in ms_res["renumbering_map"][:40]:
            lines.append(
                f"- Line {rm['line']} ({rm['zone']}): `{rm['original_marker']}` -> `{rm['new_marker']}` (`{', '.join(rm['canonical_ids'])}`)"
            )
        if len(ms_res["renumbering_map"]) > 40:
            lines.append(f"- ... ({len(ms_res['renumbering_map']) - 40} additional marker updates recorded in `change_log.json`)")
    else:
        lines.append("- No in-text citation marker changes required.")

    lines.extend(["", "## 3. Source Verification & Claim-to-Source Alignment (对得上)"])
    if ms_res["ghost_citations"]:
        lines.append("### Ghost / Unresolved Citations")
        for g in ms_res["ghost_citations"]:
            lines.append(f"- Line {g['line']} ({g['zone']}): `{g['token']}` — {g['detail']}")
    if ms_res["orphan_references"]:
        lines.append("### Orphan References (Uncited)")
        for o in ms_res["orphan_references"]:
            lines.append(f"- `{o['canonical_id']}`: {o['title'][:100]} (from {o['source_files']})")
    if ms_res["claim_audit"]:
        lines.append("### Sentence-Level Claim Alignment Summary")
        for ca in ms_res["claim_audit"]:
            lines.append(
                f"- `{ca['occurrence_id']}` L{ca['line']} ({ca['zone']}) `{ca['citation_marker']}` -> `{ca['canonical_id']}`: "
                f"**{ca['verdict']}** (score={ca['alignment_score']}) — {ca['rationale']}"
            )
    else:
        lines.append("- No in-text citations audited.")

    lines.extend(["", "## 4. Missing Fields, Uncertainties & Manual Confirmation Items"])
    if uncertainty:
        for u in uncertainty:
            lines.append(f"- **[{u.get('severity', 'info').upper()}] `{u.get('code', 'UNCERTAINTY')}`**: {u.get('detail', '')}")
    else:
        lines.append("- None.")
    return "\n".join(lines) + "\n"


def populate_dynamic_contract_fields(
    result: Dict[str, Any],
    output_contract: Dict[str, Any],
    overrides: Dict[str, Any],
    review_queue: List[Dict[str, Any]],
    uncertainty: List[Dict[str, Any]],
    bibtex_text: str,
    ris_text: str,
    formatted_refs_md: str,
    audit_report_md: str,
) -> None:
    """Ensure every dynamic field declared in case.json output_contract is populated."""
    extra_overrides = overrides.get("extra_output_fields") or {}
    if isinstance(extra_overrides, dict):
        for k, v in extra_overrides.items():
            result[k] = v

    alias_map: Dict[str, Any] = {
        "case_id": result["case_id"],
        "status": result["status"],
        "summary": (
            f"Processed {result['audit_summary']['raw_record_count']} raw records into "
            f"{result['audit_summary']['canonical_record_count']} canonical references "
            f"({result['audit_summary']['dedup_merge_count']} merges, "
            f"{result['audit_summary']['cited_reference_count']} cited, "
            f"{result['audit_summary']['ghost_citation_count']} unresolved, "
            f"{result['audit_summary']['orphan_reference_count']} orphans) in {result['target_style']}."
        ),
        "executive_summary": audit_report_md[:1200],
        "target_style": result["target_style"],
        "citation_style": result["target_style"],
        "manuscript": result["revised_manuscript"],
        "revised_manuscript": result["revised_manuscript"],
        "edited_manuscript": result["revised_manuscript"],
        "final_manuscript": result["revised_manuscript"],
        "manuscript_path": result["revised_manuscript_path"],
        "revised_manuscript_path": result["revised_manuscript_path"],
        "references": result["reference_list"],
        "reference_list": result["reference_list"],
        "bibliography": result["reference_list"],
        "formatted_references": formatted_refs_md,
        "bibtex": bibtex_text,
        "ris": ris_text,
        "dedup_merges": result["dedup_merges"],
        "deduplication": {
            "merges": result["dedup_merges"],
            "ambiguous_pairs": result["ambiguous_dedup_pairs"],
            "anti_false_merge_preserved": result["anti_false_merge_preserved"],
        },
        "deduplication_report": {
            "merges": result["dedup_merges"],
            "ambiguous_pairs": result["ambiguous_dedup_pairs"],
            "anti_false_merge_preserved": result["anti_false_merge_preserved"],
        },
        "renumbering": result["renumbering_map"],
        "renumbering_map": result["renumbering_map"],
        "citation_mapping": result["renumbering_map"],
        "citations": result["citation_occurrences"],
        "insertions": result["insertion_actions"],
        "verification": result["verification_report"],
        "verification_report": result["verification_report"],
        "claim_audit": result["claim_audit"],
        "claim_alignment": result["claim_audit"],
        "consistency_check": {
            "ghost_citations": result["ghost_citations"],
            "orphan_references": result["orphan_references"],
            "numbering_defects_detected": result["numbering_defects_detected"],
            "claim_audit": result["claim_audit"],
        },
        "audit_report": audit_report_md,
        "audit_summary": result["audit_summary"],
        "sources": result["sources"],
        "provenance": result["sources"],
        "change_records": result["change_records"],
        "changes": result["change_records"],
        "edit_log": result["change_records"],
        "diff": result["edit_diff"],
        "edit_diff": result["edit_diff"],
        "uncertainty": result["uncertainty"],
        "uncertainties": result["uncertainty"],
        "manual_review": result["uncertainty"],
        "needs_confirmation": result["uncertainty"],
        "limitations": result["limitations"],
        "deliverables": result["deliverables"],
        "artifacts": result["deliverables"],
        "output_files": list(result["deliverables"].values()),
    }

    for req_field in output_contract.get("required_fields", []):
        if req_field in result and result[req_field] is not None:
            continue
        norm_key = req_field.strip().lower()
        if req_field in alias_map:
            result[req_field] = alias_map[req_field]
        elif norm_key in alias_map:
            result[req_field] = alias_map[norm_key]
        else:
            spec = output_contract.get("field_specs", {}).get(req_field, {})
            expected_type = str(spec.get("type", "")).lower() if isinstance(spec, dict) else ""
            if expected_type in ("array", "list"):
                result[req_field] = []
            elif expected_type in ("object", "dict"):
                result[req_field] = {}
            elif expected_type in ("boolean", "bool"):
                result[req_field] = False
            elif expected_type in ("integer", "int", "number", "float"):
                result[req_field] = 0
            else:
                result[req_field] = (
                    f"[UNFILLED_CUSTOM_CONTRACT_FIELD:{req_field}] "
                    "Requires task-specific completion via /app/work/overrides.json -> extra_output_fields."
                )
            uncertainty.append({
                "code": "CUSTOM_CONTRACT_FIELD_UNFILLED",
                "severity": "medium",
                "detail": f"Custom output_contract field '{req_field}' has no deterministic mapping; populate via overrides.json -> extra_output_fields if required.",
            })
            review_queue.append({
                "type": "CUSTOM_CONTRACT_FIELD",
                "field": req_field,
                "spec": spec,
                "action": "Populate overrides.json['extra_output_fields'][field] and re-run pipeline.",
            })


def run_pipeline(
    input_dir: Path,
    work_dir: Path,
    output_dir: Path,
    overrides_path: Optional[Path] = None,
    cli_style: Optional[str] = None,
    cli_mode: Optional[str] = None,
    allow_auto_insert: bool = True,
) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    styles_cfg = load_json_file(SKILL_ROOT / "references" / "citation_styles.json")
    rules_cfg = load_json_file(SKILL_ROOT / "references" / "dedup_and_audit_rules.json")

    overrides: Dict[str, Any] = {}
    eff_overrides_path = overrides_path or (work_dir / "overrides.json")
    if eff_overrides_path and eff_overrides_path.exists():
        try:
            loaded_ov = json.loads(eff_overrides_path.read_text(encoding="utf-8"))
            if isinstance(loaded_ov, dict):
                overrides = loaded_ov
        except Exception as exc:
            overrides = {"_load_error": str(exc)}

    loaded = discover_and_load_inputs(input_dir, styles_cfg)
    target_style = cli_style or loaded["target_style"]
    citation_mode = cli_mode or loaded["citation_mode"]
    use_superscript = loaded["use_superscript"]

    primary_ms = loaded["manuscripts"][0] if loaded["manuscripts"] else None
    all_raw_records = list(loaded["raw_records"])
    inline_ref_count = 0
    if primary_ms:
        inline_recs, _, _ = extract_inline_references(primary_ms["text"], primary_ms["name"])
        inline_ref_count = len(inline_recs)
        start_num = len(all_raw_records) + 1
        for offset, ir in enumerate(inline_recs):
            ir["source_record_id"] = f"src_{start_num + offset:04d}"
            all_raw_records.append(ir)

    # Save immutable raw input snapshot for provenance & traceability
    write_json_finite(
        work_dir / "input_snapshot.json",
        {
            "case_id": loaded["case_id"],
            "input_inventory": loaded["input_inventory"],
            "inline_reference_count": inline_ref_count,
            "raw_record_count": len(all_raw_records),
            "raw_records": all_raw_records,
            "warnings": loaded["warnings"],
        },
    )

    dedup_res = deduplicate_records(all_raw_records, rules_cfg, overrides=overrides)
    canonical_records = dedup_res["canonical_records"]

    ver_entries, ver_issues = verify_records_and_link_sources(
        canonical_records=canonical_records,
        source_docs=loaded["source_docs"],
        target_style=target_style,
        styles_cfg=styles_cfg,
        rules=rules_cfg,
    )

    ms_res = process_manuscript(
        manuscript=primary_ms,
        canonical_records=canonical_records,
        target_style=target_style,
        citation_mode=citation_mode,
        use_superscript=use_superscript,
        styles_cfg=styles_cfg,
        rules=rules_cfg,
        overrides=overrides,
        allow_auto_insert=allow_auto_insert,
    )

    # Assemble structured uncertainty & review queue
    uncertainty: List[Dict[str, Any]] = []
    review_queue: List[Dict[str, Any]] = []

    if overrides.get("_load_error"):
        uncertainty.append({
            "code": "INPUT_PARSE_WARNING",
            "severity": "medium",
            "detail": f"Failed to parse overrides.json: {overrides['_load_error']}",
        })
    for w in loaded["warnings"]:
        uncertainty.append({"code": "INPUT_PARSE_WARNING", "severity": "medium", "detail": w})
    for ap in dedup_res["ambiguous_pairs"]:
        uncertainty.append({
            "code": "AMBIGUOUS_DEDUP",
            "severity": "medium",
            "record_ids": ap["record_ids"],
            "detail": ap["rationale"],
        })
        review_queue.append({"type": "AMBIGUOUS_DEDUP", **ap})
    for iss in ver_issues:
        uncertainty.append({
            "code": iss["code"],
            "severity": iss.get("severity", "medium"),
            "canonical_id": iss.get("canonical_id", ""),
            "detail": iss["detail"],
        })
        if iss["code"] in ("MALFORMED_DOI", "METADATA_CONFLICT"):
            review_queue.append({"type": iss["code"], **iss})
    for g in ms_res["ghost_citations"]:
        uncertainty.append({
            "code": "GHOST_CITATION",
            "severity": "high",
            "line": g["line"],
            "token": g["token"],
            "detail": g["detail"],
        })
        review_queue.append({"type": "GHOST_CITATION", **g})
    for rc in ms_res["review_candidates"]:
        uncertainty.append({
            "code": "CITATION_NEEDED",
            "severity": "low",
            "line": rc["line"],
            "detail": f"Line {rc['line']}: {rc['reason']}",
        })
        review_queue.append(rc)
    for ca in ms_res["claim_audit"]:
        if ca["verdict"] in ("potential_mismatch", "weak_match_needs_review", "unverifiable_metadata_only"):
            code = "CLAIM_CONFLICT" if ca["verdict"] == "potential_mismatch" else (
                "UNVERIFIABLE_NO_ABSTRACT" if ca["verdict"] == "unverifiable_metadata_only" else "CLAIM_UNSUPPORTED"
            )
            uncertainty.append({
                "code": code,
                "severity": "high" if ca["verdict"] == "potential_mismatch" else "low",
                "occurrence_id": ca["occurrence_id"],
                "canonical_id": ca["canonical_id"],
                "detail": f"{ca['occurrence_id']} (line {ca['line']}, {ca['canonical_id']}): {ca['rationale']}",
            })
            if ca["verdict"] in ("potential_mismatch", "weak_match_needs_review"):
                review_queue.append({"type": code, **ca})

    # Explicit offline DOI verification disclosure when syntactically valid DOIs exist
    offline_doi_count = sum(1 for v in ver_entries if v["doi_status"] == "syntax_valid_offline_unverified")
    if offline_doi_count > 0:
        uncertainty.append({
            "code": "DOI_UNVERIFIED_OFFLINE",
            "severity": "info",
            "detail": (
                f"{offline_doi_count} DOI(s) passed syntax validation offline; live CrossRef/DOI registry "
                "HTTP resolution is not performed in offline mode."
            ),
        })

    # Determine honest status
    has_ms = primary_ms is not None
    has_bib = len(canonical_records) > 0
    if not has_ms and not has_bib:
        status = "blocked"
        uncertainty.append({
            "code": "NO_PROCESSABLE_INPUT",
            "severity": "high",
            "detail": "Neither a manuscript nor any bibliography records were found in input directory.",
        })
    elif ms_res["ghost_citations"] or any(u.get("severity") == "high" for u in uncertainty):
        status = "partial"
    else:
        status = "completed"

    # Build structured change_records ledger
    change_records: List[Dict[str, Any]] = []
    for m in dedup_res["dedup_merges"]:
        change_records.append({
            "action": "dedup_merge",
            "canonical_id": m["canonical_id"],
            "merged_source_ids": m["merged_source_ids"],
            "detail": f"Merged {len(m['merged_source_ids'])} duplicate records into {m['canonical_id']}.",
        })
    for ins in ms_res["insertion_actions"]:
        change_records.append({
            "action": "citation_insert",
            "line": ins["line"],
            "zone": ins["zone"],
            "canonical_ids": ins["canonical_ids"],
            "detail": f"Inserted {ins['canonical_ids']} at line {ins['line']} ({ins['trigger']}).",
        })
    for rm in ms_res["renumbering_map"]:
        change_records.append({
            "action": "citation_sync_renumber",
            "occurrence_id": rm["occurrence_id"],
            "line": rm["line"],
            "zone": rm["zone"],
            "before": rm["original_marker"],
            "after": rm["new_marker"],
            "canonical_ids": rm["canonical_ids"],
        })

    # Write editable output artifacts
    deliverables: Dict[str, str] = {}
    revised_ms_path_str = ""
    preview_info: Dict[str, Any] = {}
    if primary_ms:
        out_ext = ".tex" if primary_ms["ext"] == ".tex" else (".txt" if primary_ms["ext"] == ".txt" else ".md")
        ms_out = output_dir / f"revised_manuscript{out_ext}"
        ms_out.write_text(ms_res["revised_manuscript"], encoding="utf-8")
        revised_ms_path_str = str(ms_out)
        deliverables["revised_manuscript"] = str(ms_out)
        if primary_ms["ext"] == ".docx":
            preview_info = try_export_docx_and_preview(ms_res["revised_manuscript"], output_dir, work_dir)
            if preview_info.get("docx_written"):
                deliverables["revised_manuscript_docx"] = preview_info["docx_path"]
            if preview_info.get("preview_pdf"):
                deliverables["preview_pdf"] = preview_info["preview_pdf"]
            if preview_info.get("note"):
                uncertainty.append({"code": "OFFICE_PREVIEW_NOTE", "severity": "info", "detail": preview_info["note"]})

    # Export canonical formatted references, BibTeX, RIS
    cited_cids = [e["canonical_id"] for e in ms_res["reference_entries"]]
    cid_lookup = {r["canonical_id"]: r for r in canonical_records}
    export_order = [cid_lookup[c] for c in cited_cids if c in cid_lookup] or canonical_records

    formatted_refs_md = (
        f"# Synchronized References ({target_style} / {citation_mode})\n\n"
        + ("\n".join(e["formatted"] for e in ms_res["reference_entries"]) if ms_res["reference_entries"] else "_No references generated._")
        + "\n"
    )
    refs_md_path = output_dir / "references_formatted.md"
    refs_md_path.write_text(formatted_refs_md, encoding="utf-8")
    deliverables["references_formatted"] = str(refs_md_path)

    bibtex_text = export_bibtex(export_order)
    bib_path = output_dir / "references_canonical.bib"
    bib_path.write_text(
        bibtex_text if bibtex_text.strip() else "% No canonical references extracted from input snapshot.\n",
        encoding="utf-8",
    )
    deliverables["references_bibtex"] = str(bib_path)

    ris_text = export_ris(export_order)
    if ris_text.strip():
        ris_path = output_dir / "references_canonical.ris"
        ris_path.write_text(ris_text, encoding="utf-8")
        deliverables["references_ris"] = str(ris_path)

    diff_path = output_dir / "edit_diff.txt"
    diff_path.write_text(ms_res["edit_diff"] or "# No textual manuscript diff.\n", encoding="utf-8")
    deliverables["edit_diff"] = str(diff_path)

    audit_md = build_audit_markdown(
        case_id=loaded["case_id"],
        target_style=target_style,
        citation_mode=citation_mode,
        status=status,
        dedup_res=dedup_res,
        ms_res=ms_res,
        ver_entries=ver_entries,
        uncertainty=uncertainty,
    )
    audit_md_path = output_dir / "citation_audit_report.md"
    audit_md_path.write_text(audit_md, encoding="utf-8")
    deliverables["citation_audit_report"] = str(audit_md_path)

    change_log_path = output_dir / "change_log.json"
    write_json_finite(
        change_log_path,
        {
            "case_id": loaded["case_id"],
            "change_records": change_records,
            "dedup_merges": dedup_res["dedup_merges"],
            "renumbering_map": ms_res["renumbering_map"],
            "insertion_actions": ms_res["insertion_actions"],
        },
    )
    deliverables["change_log"] = str(change_log_path)

    audit_summary = {
        "raw_record_count": len(all_raw_records),
        "inline_reference_count": inline_ref_count,
        "canonical_record_count": len(canonical_records),
        "dedup_merge_count": len(dedup_res["dedup_merges"]),
        "ambiguous_dedup_count": len(dedup_res["ambiguous_pairs"]),
        "anti_false_merge_count": len(dedup_res["anti_false_merge_preserved"]),
        "citation_occurrence_count": len(ms_res["citation_occurrences"]),
        "cited_reference_count": len(ms_res["reference_entries"]),
        "insertion_count": len(ms_res["insertion_actions"]),
        "renumbered_marker_count": len(ms_res["renumbering_map"]),
        "ghost_citation_count": len(ms_res["ghost_citations"]),
        "orphan_reference_count": len(ms_res["orphan_references"]),
        "numbering_defect_count": len(ms_res["numbering_defects_detected"]),
        "missing_field_record_count": sum(1 for r in canonical_records if r.get("missing_fields")),
        "malformed_doi_count": sum(1 for v in ver_entries if v["doi_status"] == "malformed_or_suspicious"),
        "claim_audit_counts": {
            "supported": sum(1 for c in ms_res["claim_audit"] if c["verdict"] == "supported"),
            "likely_supported": sum(1 for c in ms_res["claim_audit"] if c["verdict"] == "likely_supported"),
            "weak_match_needs_review": sum(1 for c in ms_res["claim_audit"] if c["verdict"] == "weak_match_needs_review"),
            "potential_mismatch": sum(1 for c in ms_res["claim_audit"] if c["verdict"] == "potential_mismatch"),
            "unverifiable_metadata_only": sum(1 for c in ms_res["claim_audit"] if c["verdict"] == "unverifiable_metadata_only"),
        },
        "zones_covered": ms_res["zones_covered"],
    }

    limitations = [
        "Offline execution does not query live CrossRef/PubMed/CNKI web APIs; DOI authenticity is checked via syntax, suspicious-prefix detection, bibliography cross-consistency, and attached local PDF/source verification.",
        "Missing bibliographic fields (volume, issue, pages, DOI, etc.) are explicitly flagged rather than fabricated.",
        "Claim-to-source alignment requires abstract or full-text source material; metadata-only entries are labeled 'unverifiable_metadata_only' rather than falsely certified.",
    ]

    result: Dict[str, Any] = {
        "case_id": loaded["case_id"],
        "status": status,
        "target_style": target_style,
        "citation_mode": citation_mode,
        "use_superscript": use_superscript,
        "sources": loaded["input_inventory"],
        "deliverables": deliverables,
        "revised_manuscript_path": revised_ms_path_str,
        "revised_manuscript": ms_res["revised_manuscript"],
        "reference_list": ms_res["reference_entries"],
        "dedup_merges": dedup_res["dedup_merges"],
        "ambiguous_dedup_pairs": dedup_res["ambiguous_pairs"],
        "anti_false_merge_preserved": dedup_res["anti_false_merge_preserved"],
        "citation_occurrences": ms_res["citation_occurrences"],
        "insertion_actions": ms_res["insertion_actions"],
        "renumbering_map": ms_res["renumbering_map"],
        "numbering_defects_detected": ms_res["numbering_defects_detected"],
        "ghost_citations": ms_res["ghost_citations"],
        "orphan_references": ms_res["orphan_references"],
        "verification_report": ver_entries,
        "claim_audit": ms_res["claim_audit"],
        "audit_summary": audit_summary,
        "change_records": change_records,
        "edit_diff": ms_res["edit_diff"],
        "uncertainty": uncertainty,
        "limitations": limitations,
    }
    if preview_info:
        result["preview_info"] = preview_info

    populate_dynamic_contract_fields(
        result=result,
        output_contract=loaded["output_contract"],
        overrides=overrides,
        review_queue=review_queue,
        uncertainty=uncertainty,
        bibtex_text=bibtex_text,
        ris_text=ris_text,
        formatted_refs_md=formatted_refs_md,
        audit_report_md=audit_md,
    )

    result_path = output_dir / "result.json"
    write_json_finite(result_path, result)
    write_json_finite(
        work_dir / "review_queue.json",
        {
            "case_id": loaded["case_id"],
            "status": status,
            "review_item_count": len(review_queue),
            "items": review_queue,
            "override_schema_hint": {
                "dedup_decisions": [{"record_ids": ["src_0001", "src_0002"], "action": "merge|keep_separate", "reason": "..."}],
                "citation_insertions": [{"line": 12, "sentence_contains": "...", "canonical_ids": ["smith2023"], "rationale": "..."}],
                "claim_verdicts": [{"occurrence_id": "occ_0001", "verdict": "supported|potential_mismatch", "rationale": "..."}],
                "metadata_patches": [{"canonical_id": "smith2023", "fields": {"pages": "10-20"}}],
                "extra_output_fields": {},
            },
        },
    )

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic reference & citation management pipeline.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"), help="Input case directory (default: /input)")
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"), help="Working directory (default: /app/work)")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"), help="Output directory (default: /app/output)")
    parser.add_argument("--overrides", type=Path, default=None, help="Optional JSON overrides file (default: <work-dir>/overrides.json if present)")
    parser.add_argument("--style", type=str, default=None, help="Optional target citation style override")
    parser.add_argument("--mode", type=str, default=None, choices=["numeric", "author_year", "footnote"], help="Optional citation mode override")
    parser.add_argument("--no-auto-insert", action="store_true", help="Disable automatic high-confidence uncited-claim insertion")
    args = parser.parse_args()

    res = run_pipeline(
        input_dir=args.input_dir,
        work_dir=args.work_dir,
        output_dir=args.output_dir,
        overrides_path=args.overrides,
        cli_style=args.style,
        cli_mode=args.mode,
        allow_auto_insert=not args.no_auto_insert,
    )
    print(json.dumps({
        "case_id": res["case_id"],
        "status": res["status"],
        "target_style": res["target_style"],
        "citation_mode": res["citation_mode"],
        "audit_summary": res["audit_summary"],
        "deliverables": res["deliverables"],
        "result_json": str(args.output_dir / "result.json"),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
