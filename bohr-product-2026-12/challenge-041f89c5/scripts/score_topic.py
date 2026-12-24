#!/usr/bin/env python3
"""Multi-axis scoring, feasibility premise audit, decision-gate engine, and output writer."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    as_list,
    as_text,
    read_json_file,
    resolve_case_contract,
    write_json_file,
    write_utf8_text,
)
from prior_art_analyzer import analyze_prior_art

PREMISE_KEYS = (
    "data_availability",
    "compute_budget",
    "experimental_conditions",
    "time_window",
    "team_expertise",
)


def _num(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        s = val.strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


def audit_feasibility(raw_case: Dict[str, Any]) -> Dict[str, Any]:
    """Audit resource/constraint premises into verified facts, explicit assumptions, or blockers."""
    constraints = raw_case.get("constraints")
    if not isinstance(constraints, dict):
        constraints = raw_case.get("resources") if isinstance(raw_case.get("resources"), dict) else {}

    premises: List[Dict[str, Any]] = []
    blockers: List[str] = []
    assumptions: List[str] = []
    verified_count = 0

    for key in PREMISE_KEYS:
        entry = constraints.get(key)
        status = "explicit_assumption"
        detail = "Not specified in input constraints; treated as unverified assumption."
        source_anchor = "constraints:missing"

        if isinstance(entry, dict):
            req = _num(entry.get("required"))
            avail = _num(entry.get("available"))
            raw_status = as_text(entry.get("status")).lower()
            note = as_text(entry.get("note") or entry.get("evidence") or entry.get("detail"))
            source_anchor = as_text(entry.get("locator") or f"constraints.{key}")

            if raw_status in {"unavailable", "blocked", "violated", "infeasible", "missing_required"}:
                status = "blocker"
                detail = note or f"{key} marked {raw_status}."
            elif req is not None and avail is not None:
                if req > avail:
                    status = "blocker"
                    detail = f"Required {req} exceeds available {avail}. {note}".strip()
                else:
                    status = "verified_from_input"
                    detail = f"Available {avail} >= required {req}. {note}".strip()
            elif raw_status in {"verified", "available", "ok", "sufficient", "confirmed"}:
                status = "verified_from_input"
                detail = note or f"{key} verified as {raw_status}."
            elif note:
                status = "explicit_assumption"
                detail = f"Unverified premise note: {note}"
        elif isinstance(entry, str) and entry.strip():
            low = entry.strip().lower()
            source_anchor = f"constraints.{key}"
            if any(w in low for w in ("unavailable", "none", "insufficient", "blocked", "missing", "不足", "缺失", "无法获取")):
                status = "blocker"
                detail = entry.strip()
            elif any(w in low for w in ("verified", "available", "confirmed", "ready", "已具备", "可用", "充足")):
                status = "verified_from_input"
                detail = entry.strip()
            else:
                status = "explicit_assumption"
                detail = entry.strip()

        if status == "blocker":
            blockers.append(f"{key}: {detail}")
        elif status == "explicit_assumption":
            assumptions.append(f"{key}: {detail}")
        else:
            verified_count += 1

        premises.append(
            {
                "premise": key,
                "status": status,
                "detail": detail,
                "source_anchor": source_anchor,
            }
        )

    # Check optional hard numeric limits such as compute_hours or budget_days
    req_hours = _num(constraints.get("required_gpu_hours"))
    avail_hours = _num(constraints.get("available_gpu_hours"))
    if req_hours is not None and avail_hours is not None and req_hours > avail_hours:
        msg = f"required_gpu_hours ({req_hours}) > available_gpu_hours ({avail_hours})"
        blockers.append(msg)
        premises.append(
            {
                "premise": "gpu_hours_budget",
                "status": "blocker",
                "detail": msg,
                "source_anchor": "constraints.required_gpu_hours",
            }
        )

    if blockers:
        verdict = "infeasible_under_constraints"
    elif verified_count == 0:
        verdict = "insufficient_information"
    elif assumptions:
        verdict = "conditionally_feasible"
    else:
        verdict = "feasible_as_scoped"

    return {
        "feasibility_verdict": verdict,
        "verified_premises_count": verified_count,
        "assumptions_count": len(assumptions),
        "blockers_count": len(blockers),
        "premises": premises,
        "blockers": blockers,
        "unverified_assumptions": assumptions,
    }


def compute_scores_and_gate(
    analysis: Dict[str, Any],
    feasibility: Dict[str, Any],
) -> Dict[str, Any]:
    """Compute 5-axis scores (0..5), weighted 0..100 score, and deterministic decision gate."""
    proposal = analysis["proposal"]
    boundary = analysis["corpus_boundary"]
    claims = analysis["claim_assessments"]
    conflicts = analysis["conflicting_evidence"]
    spec_checks = proposal["specification_checks"]
    spec_passed = sum(1 for v in spec_checks.values() if v)

    completeness = boundary["corpus_completeness"]
    included_n = boundary["included_records"]

    # 1. Novelty (0..5)
    if not claims or completeness == "empty":
        novelty = 1.5 if claims else 0.5
    else:
        novel_n = sum(1 for c in claims if c["coverage_status"] == "novel_gap")
        partial_n = sum(1 for c in claims if c["coverage_status"] == "partially_covered")
        covered_n = sum(1 for c in claims if c["coverage_status"] == "already_covered")
        unverif_n = sum(1 for c in claims if c["coverage_status"] == "unverifiable_due_to_corpus_gap")
        transfer_n = sum(1 for c in claims if c.get("transfer_warning"))

        raw_nov = (4.6 * novel_n + 2.8 * partial_n + 0.8 * covered_n + 2.0 * unverif_n) / len(claims)
        if transfer_n > 0:
            raw_nov = min(raw_nov, 3.0)
        if completeness == "severely_incomplete":
            raw_nov = min(raw_nov, 2.5)
        novelty = round(max(0.0, min(5.0, raw_nov)), 2)

    # 2. Significance (0..5)
    sig = 1.0 + 0.45 * min(spec_passed, 6)
    if claims and all(c["coverage_status"] == "already_covered" for c in claims):
        sig = min(sig, 1.8)
    if not proposal["expected_claim"]:
        sig = min(sig, 2.0)
    significance = round(max(0.0, min(5.0, sig)), 2)

    # 3. Technical Feasibility (0..5)
    tech = 1.2
    if spec_checks["has_method"]:
        tech += 1.2
    if spec_checks["has_data_or_metrics"]:
        tech += 1.0
    if spec_checks["has_baselines"]:
        tech += 0.9
    if feasibility["blockers_count"] > 0:
        tech -= min(2.0, 0.8 * feasibility["blockers_count"])
    if conflicts and not spec_checks["has_falsification_conditions"]:
        tech -= 0.7
    technical_feasibility = round(max(0.0, min(5.0, tech)), 2)

    # 4. Risk & Falsifiability (0..5)
    rf = 1.0
    if spec_checks["has_falsification_conditions"]:
        rf += 1.8
    if spec_checks["has_baselines"]:
        rf += 0.8
    if spec_checks["has_key_variables"]:
        rf += 0.7
    if included_n > 0:
        rf += 0.4
    if conflicts and spec_checks["has_falsification_conditions"]:
        rf += 0.3
    risk_and_falsifiability = round(max(0.0, min(5.0, rf)), 2)

    # 5. Resource Fit (0..5)
    verdict = feasibility["feasibility_verdict"]
    if verdict == "feasible_as_scoped":
        res = 4.6
    elif verdict == "conditionally_feasible":
        res = max(2.4, 4.0 - 0.35 * feasibility["assumptions_count"])
    elif verdict == "insufficient_information":
        res = 1.8
    else:
        res = max(0.5, 1.8 - 0.5 * feasibility["blockers_count"])
    resource_fit = round(max(0.0, min(5.0, res)), 2)

    weighted_100 = round(
        (
            0.25 * novelty
            + 0.20 * significance
            + 0.20 * technical_feasibility
            + 0.15 * risk_and_falsifiability
            + 0.20 * resource_fit
        )
        * 20.0,
        2,
    )

    # Decision Gate rules
    gate_reasons: List[str] = []
    any_covered = any(c["coverage_status"] == "already_covered" for c in claims)
    all_covered = bool(claims) and all(c["coverage_status"] == "already_covered" for c in claims)
    any_transfer = any(bool(c.get("transfer_warning")) for c in claims)

    if not proposal["title"] and not proposal["expected_claim"] and not proposal["method"]:
        decision_gate = "INSUFFICIENT_EVIDENCE"
        status = "insufficient_evidence"
        gate_reasons.append("Proposal lacks title, research claim, and method description.")
    elif included_n == 0 or spec_passed < 3:
        decision_gate = "INSUFFICIENT_EVIDENCE"
        status = "insufficient_evidence"
        if included_n == 0:
            gate_reasons.append("Prior-art corpus has 0 included records; cannot verify novelty.")
        if spec_passed < 3:
            gate_reasons.append(f"Research problem under-specified ({spec_passed}/8 specification elements present).")
    elif verdict == "infeasible_under_constraints" or (all_covered and not any_transfer):
        if verdict == "infeasible_under_constraints":
            gate_reasons.append("Hard resource/constraint blockers prevent execution as scoped.")
        if all_covered and not any_transfer:
            gate_reasons.append("All claimed innovations are already covered by closest prior work in the same domain/task.")
        decision_gate = "NO_GO"
        status = "complete"
    elif any_covered or any_transfer or not spec_checks["has_falsification_conditions"] or not spec_checks["has_baselines"]:
        decision_gate = "REFRAME_NEEDED"
        status = "complete"
        if any_covered:
            gate_reasons.append("At least one innovation claim is already covered by prior art.")
        if any_transfer:
            gate_reasons.append("Claimed method novelty overlaps closely with prior work and appears to be scenario transfer.")
        if not spec_checks["has_falsification_conditions"]:
            gate_reasons.append("Missing explicit falsification / refutation conditions.")
        if not spec_checks["has_baselines"]:
            gate_reasons.append("Missing explicit baseline comparators.")
    elif verdict in {"conditionally_feasible", "insufficient_information"} or completeness != "comprehensive_verified" or conflicts:
        decision_gate = "CONDITIONAL_GO"
        status = "complete"
        if verdict != "feasible_as_scoped":
            gate_reasons.append(f"Feasibility is {verdict}; unverified premises require confirmation.")
        if completeness != "comprehensive_verified":
            gate_reasons.append(f"Prior-art corpus is {completeness}; broaden search before locking final claims.")
        if conflicts:
            gate_reasons.append(f"{len(conflicts)} conflicting/negative prior record(s) require explicit ablation control.")
    else:
        decision_gate = "GO"
        status = "complete"
        gate_reasons.append("Problem is testable, differentiated from closest prior work, and feasible under verified constraints.")

    return {
        "status": status,
        "decision_gate": decision_gate,
        "gate_reasons": gate_reasons,
        "scores": {
            "novelty": novelty,
            "significance": significance,
            "technical_feasibility": technical_feasibility,
            "risk_and_falsifiability": risk_and_falsifiability,
            "resource_fit": resource_fit,
            "weighted_score_100": weighted_100,
        },
    }


def render_markdown_report(result: Dict[str, Any]) -> str:
    """Render a structured Markdown evaluation report with evidence anchors and uncertainty."""
    prop = result["problem_decomposition"]
    scores = result["scores"]
    boundary = result["corpus_boundary"]
    lines: List[str] = [
        f"# Research Topic & Novelty Assessment: {prop.get('title') or result['case_id']}",
        "",
        f"- **Case ID**: `{result['case_id']}`",
        f"- **Execution Status**: `{result['status']}`",
        f"- **Decision Gate**: `{result['decision_gate']}`",
        f"- **Feasibility Verdict**: `{result['feasibility_audit']['feasibility_verdict']}`",
        f"- **Weighted Composite Score**: `{scores['weighted_score_100']} / 100`",
        "",
        "## 1. Testable Problem Decomposition",
        f"- **Research Object**: {prop.get('research_object') or 'UNSPECIFIED'}",
        f"- **Domain**: {prop.get('domain') or 'UNSPECIFIED'}",
        f"- **Independent Variables**: {', '.join(prop['key_variables']['independent']) or 'UNSPECIFIED'}",
        f"- **Dependent Variables**: {', '.join(prop['key_variables']['dependent']) or 'UNSPECIFIED'}",
        f"- **Confounders / Controls**: {', '.join(prop['key_variables']['confounders_or_controls']) or 'UNSPECIFIED'}",
        f"- **Baseline Comparators**: {', '.join(prop['baseline_comparators']) or 'UNSPECIFIED'}",
        f"- **Expected Claim**: {prop.get('expected_claim') or 'UNSPECIFIED'}",
        f"- **Falsification Conditions**: {', '.join(prop['falsification_conditions']) or 'UNSPECIFIED'}",
        "",
        "## 2. Multi-Axis Scores",
        "| Dimension | Score (0-5) |",
        "|---|---|",
        f"| Novelty | {scores['novelty']} |",
        f"| Significance | {scores['significance']} |",
        f"| Technical Feasibility | {scores['technical_feasibility']} |",
        f"| Risk & Falsifiability | {scores['risk_and_falsifiability']} |",
        f"| Resource Fit | {scores['resource_fit']} |",
        "",
        "## 3. Search Scope & Corpus Boundary",
        f"- **Total Records Examined**: {boundary['total_records']} (Included: {boundary['included_records']}, Excluded: {boundary['excluded_records']})",
        f"- **Corpus Completeness**: `{boundary['corpus_completeness']}`",
        f"- **Boundary Warning**: {boundary['boundary_note']}",
        "",
        "## 4. Prior-Art Comparison Matrix",
        "| Source ID | Title | Overall Sim | Method Sim | Stance | Comparability Caveat | Locator |",
        "|---|---|---:|---:|---|---|---|",
    ]
    if result["comparison_matrix"]:
        for row in result["comparison_matrix"]:
            lines.append(
                f"| `{row['source_id']}` | {row['title']} | {row['similarity']['overall']} | "
                f"{row['similarity']['method']} | `{row['stance_toward_claim']}` | "
                f"{row['comparability_caveat']} | `{row['locator']}` |"
            )
    else:
        lines.append("| NONE | No included prior-art records | 0.0 | 0.0 | `empty` | Empty corpus | `empty` |")

    lines.extend(["", "## 5. Innovation Claims & Coverage Audit"])
    if result["claim_assessments"]:
        for c in result["claim_assessments"]:
            anchors = ", ".join(f"{a['source_id']}@{a['locator']}" for a in c["evidence_anchors"]) or "none"
            lines.append(
                f"- **{c['claim_id']}** (`{c['coverage_status']}`, claimed=`{c['claimed_type']}`, assessed=`{c['assessed_type']}`, tag=`{c['epistemic_tag']}`): "
                f"{c['statement']} [Anchors: {anchors}]"
            )
            if c.get("transfer_warning"):
                lines.append(f"  - *Transfer Warning*: {c['transfer_warning']}")
    else:
        lines.append("- No innovation claims provided.")

    lines.extend(["", "## 6. Conflicting Evidence & Feasibility Audit"])
    if result["conflicting_evidence"]:
        for ce in result["conflicting_evidence"]:
            lines.append(f"- **Conflict `{ce['source_id']}`** (`{ce['locator']}`): {ce['conflict_summary']}")
    else:
        lines.append("- No explicit conflicting records flagged in examined corpus.")

    lines.append("")
    for p in result["feasibility_audit"]["premises"]:
        lines.append(f"- **Premise `{p['premise']}`** (`{p['status']}`, anchor=`{p['source_anchor']}`): {p['detail']}")

    lines.extend(["", "## 7. Honest Uncertainty & Cannot-Determine Items"])
    unc = result["uncertainty"]
    for item in unc["cannot_determine_items"]:
        lines.append(f"- Cannot determine: {item}")
    for gap in unc["corpus_gaps"]:
        lines.append(f"- Corpus gap: {gap}")
    return "\n".join(lines) + "\n"


def evaluate_case(
    raw_case: Dict[str, Any],
    corpus_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run full topic assessment pipeline and assemble canonical result payload."""
    case_id, output_contract = resolve_case_contract(raw_case)
    analysis = analyze_prior_art(raw_case, corpus_path=corpus_path)
    feasibility = audit_feasibility(raw_case)
    scoring = compute_scores_and_gate(analysis, feasibility)

    boundary = analysis["corpus_boundary"]
    cannot_determine: List[str] = []
    if boundary["absence_is_not_novelty_warning"]:
        cannot_determine.append(
            "Global field-wide novelty cannot be proven solely from absence in the examined bounded corpus."
        )
    for field in analysis["proposal"]["missing_specification_fields"]:
        cannot_determine.append(f"Proposal specification missing `{field}`; impact on comparison completeness is unverified.")
    for item in feasibility["unverified_assumptions"]:
        cannot_determine.append(f"Unverified feasibility premise -> {item}")

    sources = [
        {
            "source_id": row["source_id"],
            "title": row["title"],
            "year": row["year"],
            "locator": row["locator"],
            "inclusion_status": "included",
        }
        for row in analysis["comparison_matrix"]
    ] + [
        {
            "source_id": ex["source_id"],
            "title": ex["title"],
            "year": None,
            "locator": ex["locator"],
            "inclusion_status": "excluded",
        }
        for ex in analysis["excluded_records"]
    ]

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": scoring["status"],
        "decision_gate": scoring["decision_gate"],
        "gate_reasons": scoring["gate_reasons"],
        "scores": scoring["scores"],
        "problem_decomposition": analysis["proposal"],
        "search_protocol": analysis["search_protocol"],
        "corpus_boundary": boundary,
        "closest_prior_works": analysis["closest_prior_works"],
        "comparison_matrix": analysis["comparison_matrix"],
        "claim_assessments": analysis["claim_assessments"],
        "conflicting_evidence": analysis["conflicting_evidence"],
        "feasibility_audit": feasibility,
        "sources": sources,
        "uncertainty": {
            "global_novelty_claimed": False,
            "corpus_gaps": [boundary["boundary_note"]],
            "conflicting_evidence_count": len(analysis["conflicting_evidence"]),
            "unverified_assumptions": feasibility["unverified_assumptions"],
            "cannot_determine_items": cannot_determine,
        },
        "change_records": [
            "Automated offline topic decomposition, prior-art overlap scoring, feasibility audit, and uncertainty boundary generation."
        ],
        "output_contract": output_contract,
    }
    return result


RESERVED_RESULT_KEYS = {
    "case_id",
    "status",
    "decision_gate",
    "gate_reasons",
    "scores",
    "problem_decomposition",
    "search_protocol",
    "corpus_boundary",
    "closest_prior_works",
    "comparison_matrix",
    "claim_assessments",
    "conflicting_evidence",
    "feasibility_audit",
    "sources",
    "uncertainty",
    "change_records",
    "output_contract",
    "delivered_files",
}


def write_deliverables(result: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    """Write result.json, Markdown report, and any output_contract mapped deliverables."""
    out_dir.mkdir(parents=True, exist_ok=True)
    contract = result.get("output_contract") or {}
    written_files: Dict[str, str] = {}

    md_report = render_markdown_report(result)
    default_md_path = out_dir / "topic_assessment.md"
    write_utf8_text(default_md_path, md_report)
    written_files["default_report"] = default_md_path.name

    for key, rel_filename in contract.items():
        target = out_dir / rel_filename
        low_key = key.lower()
        if target.suffix.lower() == ".md":
            write_utf8_text(target, md_report)
        elif "evidence" in low_key or "matrix" in low_key:
            write_json_file(
                target,
                {
                    "case_id": result["case_id"],
                    "comparison_matrix": result["comparison_matrix"],
                    "closest_prior_works": result["closest_prior_works"],
                    "sources": result["sources"],
                },
            )
        elif "uncertaint" in low_key:
            write_json_file(target, {"case_id": result["case_id"], "uncertainty": result["uncertainty"]})
        else:
            write_json_file(target, result)
        if key not in RESERVED_RESULT_KEYS:
            result[key] = rel_filename
        else:
            result[f"{key}_path"] = rel_filename
        written_files[key] = rel_filename

    result["delivered_files"] = written_files
    write_json_file(out_dir / "result.json", result)
    return written_files


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a research topic and emit contract-compliant deliverables.")
    parser.add_argument("--case", required=True, help="Path to case JSON")
    parser.add_argument("--corpus", default=None, help="Optional external prior-art JSON or directory")
    parser.add_argument("--out-dir", required=True, help="Output directory (e.g. /app/output)")
    args = parser.parse_args(argv)

    case_path = Path(args.case)
    out_dir = Path(args.out_dir)
    raw_case, err = read_json_file(case_path)

    if err or not isinstance(raw_case, dict):
        fallback_case_id = case_path.stem or "malformed_case"
        error_payload = {
            "case_id": fallback_case_id,
            "status": "failed",
            "decision_gate": "INSUFFICIENT_EVIDENCE",
            "gate_reasons": [err or "Case JSON root must be a JSON object."],
            "sources": [],
            "uncertainty": {
                "global_novelty_claimed": False,
                "corpus_gaps": ["Input case could not be parsed."],
                "conflicting_evidence_count": 0,
                "unverified_assumptions": [],
                "cannot_determine_items": [err or "Malformed input JSON."],
            },
            "change_records": ["Failed at input parsing stage; no fabricated outputs written."],
            "output_contract": {},
        }
        write_json_file(out_dir / "result.json", error_payload)
        print(json.dumps(error_payload, ensure_ascii=False, indent=2))
        return 1

    corpus_path = Path(args.corpus) if args.corpus else None
    result = evaluate_case(raw_case, corpus_path=corpus_path)
    write_deliverables(result, out_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
