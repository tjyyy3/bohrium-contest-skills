#!/usr/bin/env python3
"""End-to-end topic inspection, prior-art scoring, feasibility audit, pivot engine, and contract writer."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    as_list,
    as_text,
    iter_unique,
    parse_output_contract,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
    write_json_file,
    write_utf8_text,
)
from inspect_case import inspect_directory
from prior_art_analyzer import analyze_prior_art

PREMISE_KEYS = (
    "data_availability",
    "compute_budget",
    "experimental_conditions",
    "time_window",
    "team_expertise",
)

ETHICS_TRIGGER_TERMS = (
    "patient", "clinical", "human subject", "ehr", "medical record", "biopsy",
    "cohort", "biosafety", "pathogen", "animal model", "mice", "personal data",
    "privacy", "pii", "irb", "伦理", "患者", "临床", "动物实验", "生物安全",
)

VERDICT_LABELS = {
    "GO": "Go",
    "CONDITIONAL_GO": "Conditional-Go",
    "REFRAME_NEEDED": "Pivot / Reframe",
    "NO_GO": "No-Go",
    "INSUFFICIENT_EVIDENCE": "Insufficient Evidence",
}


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


def _locate_constraints(raw_case: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("constraints", "resources", "feasibility_constraints", "operational_constraints", "conditions", "budget"):
        if isinstance(raw_case.get(key), dict):
            return raw_case[key]
    for parent in ("proposal", "scenario", "topic_proposal", "research_proposal"):
        sub = raw_case.get(parent)
        if isinstance(sub, dict):
            for key in ("constraints", "resources", "feasibility_constraints", "conditions"):
                if isinstance(sub.get(key), dict):
                    return sub[key]
    return {}


def _audit_single_premise(key: str, entry: Any) -> Tuple[str, str, str]:
    status = "explicit_assumption"
    detail = "Not specified in input constraints; treated as unverified assumption."
    source_anchor = "constraints:missing"

    if isinstance(entry, dict):
        req = _num(entry.get("required"))
        avail = _num(entry.get("available"))
        raw_status = as_text(entry.get("status")).lower()
        note = as_text(entry.get("note") or entry.get("evidence") or entry.get("detail"))
        source_anchor = as_text(entry.get("locator") or f"constraints.{key}")

        if raw_status in {"unavailable", "blocked", "violated", "infeasible", "missing_required", "denied", "unapproved"}:
            status = "blocker"
            detail = note or f"{key} marked {raw_status}."
        elif req is not None and avail is not None:
            if req > avail:
                status = "blocker"
                detail = f"Required {req} exceeds available {avail}. {note}".strip()
            else:
                status = "verified_from_input"
                detail = f"Available {avail} >= required {req}. {note}".strip()
        elif raw_status in {"verified", "available", "ok", "sufficient", "confirmed", "approved", "exempt"}:
            status = "verified_from_input"
            detail = note or f"{key} verified as {raw_status}."
        elif note:
            status = "explicit_assumption"
            detail = f"Unverified premise note: {note}"
    elif isinstance(entry, str) and entry.strip():
        low = entry.strip().lower()
        source_anchor = f"constraints.{key}"
        if any(w in low for w in ("unavailable", "none", "insufficient", "blocked", "missing", "denied", "不足", "缺失", "无法获取", "未批准")):
            status = "blocker"
            detail = entry.strip()
        elif any(w in low for w in ("verified", "available", "confirmed", "ready", "approved", "exempt", "已具备", "可用", "充足", "已获批")):
            status = "verified_from_input"
            detail = entry.strip()
        else:
            status = "explicit_assumption"
            detail = entry.strip()
    return status, detail, source_anchor


def audit_feasibility(
    raw_case: Dict[str, Any],
    proposal: Optional[Dict[str, Any]] = None,
    conflicts: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Audit operational, ethics/compliance, and falsifiability premises plus risk mitigation."""
    constraints = _locate_constraints(raw_case)

    premises: List[Dict[str, Any]] = []
    blockers: List[str] = []
    assumptions: List[str] = []
    verified_count = 0

    for key in PREMISE_KEYS:
        entry = constraints.get(key)
        if entry is None and key == "experimental_conditions":
            entry = constraints.get("equipment") or constraints.get("equipment_access")
        status, detail, source_anchor = _audit_single_premise(key, entry)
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

    # Conditional 6th premise: ethics / IRB / biosafety / privacy compliance
    ethics_entry = (
        constraints.get("ethics_and_compliance")
        or constraints.get("ethics")
        or constraints.get("compliance")
        or constraints.get("irb")
        or constraints.get("regulatory")
        or raw_case.get("ethics")
    )
    prop_blob = " ".join(
        [
            as_text((proposal or {}).get("title")),
            as_text((proposal or {}).get("domain")),
            as_text((proposal or {}).get("research_object")),
            as_text((proposal or {}).get("data_corpus")),
            as_text((proposal or {}).get("method")),
        ]
    ).lower()
    ethics_triggered = any(term in prop_blob for term in ETHICS_TRIGGER_TERMS)

    if ethics_entry is not None:
        e_status, e_detail, e_anchor = _audit_single_premise("ethics_and_compliance", ethics_entry)
        if e_status == "blocker":
            blockers.append(f"ethics_and_compliance: {e_detail}")
        elif e_status == "explicit_assumption":
            assumptions.append(f"ethics_and_compliance: {e_detail}")
        else:
            verified_count += 1
        premises.append(
            {
                "premise": "ethics_and_compliance",
                "status": e_status,
                "detail": e_detail,
                "source_anchor": e_anchor,
            }
        )
    elif ethics_triggered:
        e_detail = "Proposal references human/clinical/animal/biosafety/privacy domain without documented ethics/IRB approval."
        assumptions.append(f"ethics_and_compliance: {e_detail}")
        premises.append(
            {
                "premise": "ethics_and_compliance",
                "status": "explicit_assumption",
                "detail": e_detail,
                "source_anchor": "proposal:ethics_trigger",
            }
        )
    else:
        premises.append(
            {
                "premise": "ethics_and_compliance",
                "status": "not_triggered_in_input",
                "detail": "No human-subject, clinical, animal, biosafety, or PII triggers detected in scoped input.",
                "source_anchor": "constraints:not_triggered",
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

    # Risk-mitigation plan linking blockers, assumptions, conflicts, and falsifiability gaps
    risk_mitigation: List[Dict[str, Any]] = []
    idx = 1
    for b in blockers:
        risk_mitigation.append(
            {
                "risk_id": f"R{idx}",
                "category": "constraint_blocker",
                "severity": "critical",
                "description": b,
                "mitigation_action": "Rescope experiment budget/dataset or secure formal access before execution.",
                "verification_gate": "Confirm required <= available in written resource manifest.",
                "source_anchor": "constraints",
            }
        )
        idx += 1
    for a in assumptions:
        risk_mitigation.append(
            {
                "risk_id": f"R{idx}",
                "category": "unverified_premise",
                "severity": "medium",
                "description": a,
                "mitigation_action": "Verify premise via dry-run pilot or documented resource/ethics sign-off before full commitment.",
                "verification_gate": "Convert explicit_assumption to verified_from_input.",
                "source_anchor": "constraints",
            }
        )
        idx += 1
    for ce in conflicts or []:
        risk_mitigation.append(
            {
                "risk_id": f"R{idx}",
                "category": "conflicting_prior_evidence",
                "severity": "high",
                "description": f"{ce['source_id']} ({ce['locator']}): {ce['conflict_summary'][:180]}",
                "mitigation_action": f"Add controlled ablation directly testing the failure condition reported in {ce['source_id']}.",
                "verification_gate": "Pass falsification threshold under the exact stress regime from conflicting prior work.",
                "source_anchor": f"{ce['source_id']}@{ce['locator']}",
            }
        )
        idx += 1
    if proposal and not proposal["specification_checks"].get("has_falsification_conditions"):
        risk_mitigation.append(
            {
                "risk_id": f"R{idx}",
                "category": "falsifiability_gap",
                "severity": "high",
                "description": "Proposal lacks explicit empirical falsification / refutation criteria.",
                "mitigation_action": "Define quantitative stop/refutation criteria against named baselines before running experiments.",
                "verification_gate": "Pre-registered falsification thresholds recorded in study protocol.",
                "source_anchor": "proposal:falsification_conditions",
            }
        )

    return {
        "feasibility_verdict": verdict,
        "verified_premises_count": verified_count,
        "assumptions_count": len(assumptions),
        "blockers_count": len(blockers),
        "premises": premises,
        "blockers": blockers,
        "unverified_assumptions": assumptions,
        "risk_mitigation_plan": risk_mitigation,
    }


def build_pivot_options(
    analysis: Dict[str, Any],
    feasibility: Dict[str, Any],
    decision_gate: str,
) -> List[Dict[str, Any]]:
    """Generate concrete, evidence-anchored actionable pivot / de-risking options."""
    options: List[Dict[str, Any]] = []
    proposal = analysis["proposal"]
    claims = analysis["claim_assessments"]
    conflicts = analysis["conflicting_evidence"]
    boundary = analysis["corpus_boundary"]

    def _add(target: str, action: str, impact: str, sources: List[str]) -> None:
        options.append(
            {
                "option_id": f"P{len(options) + 1}",
                "target_issue": target,
                "action": action,
                "expected_impact": impact,
                "linked_sources": iter_unique(sources),
            }
        )

    covered = [c for c in claims if c["coverage_status"] == "already_covered"]
    if covered:
        src_ids = [sid for c in covered for sid in c.get("closest_prior_work_ids", [])]
        _add(
            "covered_innovation_claim",
            "Narrow or pivot the primary claim away from the overlapping mechanism toward an unaddressed failure regime, tighter theoretical bound, or matched-compute benchmark gap.",
            "Eliminates direct novelty overlap and establishes verifiable incremental value.",
            src_ids,
        )

    transfers = [c for c in claims if c.get("transfer_warning")]
    if transfers:
        src_ids = [sid for c in transfers for sid in c.get("closest_prior_work_ids", [])]
        _add(
            "scenario_transfer_reframe",
            "Reframe claimed contribution honestly as domain_or_scenario_transfer or data_innovation, and add domain-specific failure analysis explaining why off-the-shelf transfer degrades.",
            "Aligns claims with evidence and avoids reviewer rejection for inflated method novelty.",
            src_ids,
        )

    if feasibility["blockers"]:
        _add(
            "resource_constraint_blocker",
            "Downscale scope to match verified resources (e.g., substitute pretrained foundation backbone / parameter-efficient adaptation / public benchmark subset) or secure licensed access before kickoff.",
            "Converts an infeasible plan into a scoped pilot executable within current budget and timeline.",
            ["constraints"],
        )

    missing_spec = proposal["missing_specification_fields"]
    if "baselines" in missing_spec or "falsification_conditions" in missing_spec:
        _add(
            "testability_and_falsification",
            "Add >= 2 named baseline comparators under matched compute/data splits and explicit quantitative falsification thresholds that would refute the hypothesis.",
            "Turns a vague proposal into a falsifiable, review-ready experimental protocol.",
            [w["source_id"] for w in analysis["closest_prior_works"][:2]],
        )

    if conflicts:
        _add(
            "conflicting_evidence_ablation",
            "Design a dedicated diagnostic ablation targeting the exact covariate/regime failure reported in conflicting prior work before full-scale execution.",
            "Directly addresses counter-evidence early and bounds validity scope.",
            [c["source_id"] for c in conflicts],
        )

    if boundary["corpus_completeness"] != "comprehensive_verified":
        _add(
            "prospective_literature_verification",
            "Execute a prospective multi-database retrieval pass with explicit date windows and screening logs before finalizing novelty claims.",
            "Closes bounded-corpus blind spots and prevents mistaking corpus absence for global novelty.",
            [w["source_id"] for w in analysis["closest_prior_works"][:2]],
        )

    if not options and decision_gate == "GO":
        _add(
            "pre_registration_safeguard",
            "Pre-register evaluation splits, baselines, and falsification criteria prior to running main experiments.",
            "Preserves methodological rigor and reproducibility during execution.",
            [w["source_id"] for w in analysis["closest_prior_works"][:2]],
        )
    return options


def compute_scores_and_gate(
    analysis: Dict[str, Any],
    feasibility: Dict[str, Any],
    extraction_failures: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Compute 5-axis scores (0..5), weighted 0..100 score, calibrated verdict, and honest status."""
    proposal = analysis["proposal"]
    boundary = analysis["corpus_boundary"]
    claims = analysis["claim_assessments"]
    conflicts = analysis["conflicting_evidence"]
    spec_checks = proposal["specification_checks"]
    spec_passed = sum(1 for v in spec_checks.values() if v)
    ext_failures = extraction_failures or []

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

    # Decision Gate rules (honest status calibration: never falsely downgrade valid runs to partial)
    gate_reasons: List[str] = []
    any_covered = any(c["coverage_status"] == "already_covered" for c in claims)
    all_covered = bool(claims) and all(c["coverage_status"] == "already_covered" for c in claims)
    any_transfer = any(bool(c.get("transfer_warning")) for c in claims)
    any_novel = any(c["coverage_status"] == "novel_gap" for c in claims)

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
        status = "partial" if ext_failures else "complete"
    elif any_covered or any_transfer or not spec_checks["has_falsification_conditions"] or not spec_checks["has_baselines"]:
        decision_gate = "REFRAME_NEEDED"
        status = "partial" if ext_failures else "complete"
        if any_covered:
            gate_reasons.append("At least one innovation claim is already covered by prior art.")
        if any_transfer:
            gate_reasons.append("Claimed method novelty overlaps closely with prior work and appears to be scenario transfer.")
        if not spec_checks["has_falsification_conditions"]:
            gate_reasons.append("Missing explicit falsification / refutation conditions.")
        if not spec_checks["has_baselines"]:
            gate_reasons.append("Missing explicit baseline comparators.")
    elif (
        verdict in {"conditionally_feasible", "insufficient_information"}
        or completeness != "comprehensive_verified"
        or conflicts
        or weighted_100 < 75.0
        or not any_novel
    ):
        decision_gate = "CONDITIONAL_GO"
        status = "partial" if ext_failures else "complete"
        if verdict != "feasible_as_scoped":
            gate_reasons.append(f"Feasibility is {verdict}; unverified premises require confirmation.")
        if completeness != "comprehensive_verified":
            gate_reasons.append(f"Prior-art corpus is {completeness}; broaden search before locking final claims.")
        if conflicts:
            gate_reasons.append(f"{len(conflicts)} conflicting/negative prior record(s) require explicit ablation control.")
        if weighted_100 < 75.0:
            gate_reasons.append(f"Composite score ({weighted_100}) is below the 75.0 GO threshold.")
        if not any_novel:
            gate_reasons.append("No claim achieved clear novel_gap status; tighten differentiation.")
    else:
        decision_gate = "GO"
        status = "partial" if ext_failures else "complete"
        gate_reasons.append("Problem is testable, differentiated from closest prior work, and feasible under verified constraints.")

    if ext_failures and status == "partial":
        gate_reasons.append(f"{len(ext_failures)} input material(s) failed extraction; evaluation reflects readable sources only.")

    return {
        "status": status,
        "decision_gate": decision_gate,
        "verdict_label": VERDICT_LABELS[decision_gate],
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


def _apply_agent_overrides(raw_case: Dict[str, Any], overrides: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Safely merge agent-verified input refinements prior to deterministic evaluation."""
    merged = json.loads(json.dumps(raw_case))
    notes: List[str] = []

    if isinstance(overrides.get("proposal"), dict):
        prop_patch = overrides["proposal"]
        if isinstance(merged.get("proposal"), dict):
            merged["proposal"].update(prop_patch)
        else:
            merged.update(prop_patch)
        notes.append("Applied agent-verified proposal decomposition refinements from overrides.")

    if isinstance(overrides.get("constraints"), dict):
        existing_c = dict(_locate_constraints(merged))
        existing_c.update(overrides["constraints"])
        merged["constraints"] = existing_c
        notes.append("Applied agent-verified constraint/feasibility refinements from overrides.")

    if isinstance(overrides.get("search_protocol"), dict):
        sp = dict(merged.get("search_protocol") or {}) if isinstance(merged.get("search_protocol"), dict) else {}
        sp.update(overrides["search_protocol"])
        merged["search_protocol"] = sp
        notes.append("Applied agent-verified search_protocol metadata from overrides.")

    if isinstance(overrides.get("additional_prior_art"), list) and overrides["additional_prior_art"]:
        existing_pa = merged.get("prior_art") if isinstance(merged.get("prior_art"), list) else []
        merged["prior_art"] = list(existing_pa) + list(overrides["additional_prior_art"])
        notes.append(f"Merged {len(overrides['additional_prior_art'])} agent-extracted prior-art record(s) from source files.")

    return merged, notes


def render_markdown_report(result: Dict[str, Any]) -> str:
    """Render a structured Markdown evaluation report with verbatim quotes, gap derivation, and pivots."""
    prop = result["problem_decomposition"]
    scores = result["scores"]
    boundary = result["corpus_boundary"]
    nd = result["novelty_decomposition"]
    lines: List[str] = [
        f"# Research Topic & Novelty Assessment: {prop.get('title') or result['case_id']}",
        "",
        f"- **Case ID**: `{result['case_id']}`",
        f"- **Execution Status**: `{result['status']}`",
        f"- **Decision Gate**: `{result['decision_gate']}` ({result.get('verdict_label', result['decision_gate'])})",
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
        "## 2. Multi-Axis Scores & 5D Novelty Decomposition",
        "| Dimension | Score (0-5) |",
        "|---|---|",
        f"| Novelty | {scores['novelty']} |",
        f"| Significance | {scores['significance']} |",
        f"| Technical Feasibility | {scores['technical_feasibility']} |",
        f"| Risk & Falsifiability | {scores['risk_and_falsifiability']} |",
        f"| Resource Fit | {scores['resource_fit']} |",
        "",
        f"- **Incremental Overlap Risk**: `{nd['incremental_overlap_risk']}` — {nd['summary']}",
        f"- **Problem Novelty**: `{nd['problem_novelty']['status']}` ({nd['problem_novelty']['rationale']})",
        f"- **Method Novelty**: `{nd['method_novelty']['status']}` ({nd['method_novelty']['rationale']})",
        f"- **Data Novelty**: `{nd['data_novelty']['status']}` ({nd['data_novelty']['rationale']})",
        f"- **Scenario Novelty**: `{nd['scenario_novelty']['status']}` ({nd['scenario_novelty']['rationale']})",
        f"- **Theory Novelty**: `{nd['theory_novelty']['status']}` ({nd['theory_novelty']['rationale']})",
        "",
        "## 3. Search Scope & Corpus Boundary",
        f"- **Total Records Examined**: {boundary['total_records']} (Included: {boundary['included_records']}, Excluded: {boundary['excluded_records']})",
        f"- **Corpus Completeness**: `{boundary['corpus_completeness']}`",
        f"- **Boundary Warning**: {boundary['boundary_note']}",
        "",
        "## 4. Closest Prior-Art Evidence Table (Quotes & Gap Derivation)",
        "| Source ID | Title | Overall | Method | Stance | Locator | Verbatim / Record Quote | Explicit Gap Derivation |",
        "|---|---|---:|---:|---|---|---|---|",
    ]
    if result["comparison_matrix"]:
        for row in result["comparison_matrix"]:
            q_clean = (row.get("quote_snippet") or "N/A").replace("|", "/").replace("\n", " ")[:180]
            g_clean = (row.get("explicit_gap_derivation") or "").replace("|", "/").replace("\n", " ")[:220]
            t_clean = (row.get("title") or "").replace("|", "/").replace("\n", " ")
            lines.append(
                f"| `{row['source_id']}` | {t_clean} | {row['similarity']['overall']} | "
                f"{row['similarity']['method']} | `{row['stance_toward_claim']}` | "
                f"`{row['locator']}` | {q_clean} | {g_clean} |"
            )
    else:
        lines.append("| NONE | No included prior-art records | 0.0 | 0.0 | `empty` | `empty` | N/A | Empty corpus |")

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
            if c.get("explicit_gap_derivation"):
                lines.append(f"  - *Gap Derivation*: {c['explicit_gap_derivation']}")
    else:
        lines.append("- No innovation claims provided.")

    lines.extend(["", "## 6. Conflicting Evidence, Feasibility & Risk Mitigation"])
    if result["conflicting_evidence"]:
        for ce in result["conflicting_evidence"]:
            lines.append(f"- **Conflict `{ce['source_id']}`** (`{ce['locator']}`): {ce['conflict_summary']}")
    else:
        lines.append("- No explicit conflicting records flagged in examined corpus.")

    lines.append("")
    for p in result["feasibility_audit"]["premises"]:
        lines.append(f"- **Premise `{p['premise']}`** (`{p['status']}`, anchor=`{p['source_anchor']}`): {p['detail']}")

    if result["feasibility_audit"].get("risk_mitigation_plan"):
        lines.extend(["", "### Risk-Mitigation Plan"])
        for rm in result["feasibility_audit"]["risk_mitigation_plan"]:
            lines.append(
                f"- **{rm['risk_id']}** (`{rm['severity']}` / `{rm['category']}`): {rm['description']} -> *Mitigation*: {rm['mitigation_action']}"
            )

    lines.extend(["", "## 7. Actionable Pivot & De-Risking Options"])
    for opt in result.get("pivot_options", []):
        src = ", ".join(opt.get("linked_sources", [])) or "protocol"
        lines.append(
            f"- **{opt['option_id']} (`{opt['target_issue']}`)**: {opt['action']} (*Impact*: {opt['expected_impact']}; linked: {src})"
        )

    lines.extend(["", "## 8. Honest Uncertainty & Cannot-Determine Items"])
    unc = result["uncertainty"]
    for item in unc["cannot_determine_items"]:
        lines.append(f"- Cannot determine: {item}")
    for gap in unc["corpus_gaps"]:
        lines.append(f"- Corpus gap: {gap}")
    return "\n".join(lines) + "\n"


def evaluate_case(
    raw_case: Dict[str, Any],
    corpus_path: Optional[Path] = None,
    input_dir: Optional[Path] = None,
    extract_dir: Optional[Path] = None,
    task_md_text: str = "",
    overrides: Optional[Dict[str, Any]] = None,
    external_extraction_failures: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run full topic assessment pipeline and assemble canonical result payload."""
    change_records: List[str] = [
        "Automated offline topic decomposition, 5D novelty decomposition, prior-art overlap scoring, feasibility/ethics audit, and pivot synthesis."
    ]
    working_case = raw_case
    if isinstance(overrides, dict) and overrides:
        working_case, ov_notes = _apply_agent_overrides(raw_case, overrides)
        change_records.extend(ov_notes)

    case_id, output_contract = resolve_case_contract(raw_case)
    parsed_contract = parse_output_contract(raw_case)

    analysis = analyze_prior_art(
        working_case,
        corpus_path=corpus_path,
        input_dir=input_dir,
        extract_dir=extract_dir,
        task_md_text=task_md_text,
    )
    all_ext_failures = iter_unique((external_extraction_failures or []) + analysis.get("extraction_failures", []))
    feasibility = audit_feasibility(
        working_case,
        proposal=analysis["proposal"],
        conflicts=analysis["conflicting_evidence"],
    )
    scoring = compute_scores_and_gate(analysis, feasibility, extraction_failures=all_ext_failures)
    pivot_options = build_pivot_options(analysis, feasibility, scoring["decision_gate"])

    # Allow agent-supplied pivot options or custom fields from overrides (without violating guardrails)
    if isinstance(overrides, dict):
        if isinstance(overrides.get("pivot_options"), list) and overrides["pivot_options"]:
            pivot_options = overrides["pivot_options"]
            change_records.append("Applied agent-curated pivot_options from overrides.")

    boundary = analysis["corpus_boundary"]
    cannot_determine: List[str] = []
    corpus_gaps: List[str] = [boundary["boundary_note"]]
    if boundary["absence_is_not_novelty_warning"]:
        cannot_determine.append(
            "Global field-wide novelty cannot be proven solely from absence in the examined bounded corpus."
        )
    for field in analysis["proposal"]["missing_specification_fields"]:
        cannot_determine.append(f"Proposal specification missing `{field}`; impact on comparison completeness is unverified.")
    for item in feasibility["unverified_assumptions"]:
        cannot_determine.append(f"Unverified feasibility premise -> {item}")
    for fail in all_ext_failures:
        corpus_gaps.append(f"Source extraction unavailable: {fail}")
        cannot_determine.append(f"Unreadable/unextracted source material -> {fail}")

    sources = [
        {
            "source_id": row["source_id"],
            "title": row["title"],
            "year": row["year"],
            "doi": row.get("doi", ""),
            "pmid": row.get("pmid", ""),
            "locator": row["locator"],
            "inclusion_status": "included",
        }
        for row in analysis["comparison_matrix"]
    ] + [
        {
            "source_id": ex["source_id"],
            "title": ex["title"],
            "year": ex.get("year"),
            "locator": ex["locator"],
            "inclusion_status": "excluded",
        }
        for ex in analysis["excluded_records"]
    ]

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": scoring["status"],
        "decision_gate": scoring["decision_gate"],
        "verdict_label": scoring["verdict_label"],
        "gate_reasons": scoring["gate_reasons"],
        "scores": scoring["scores"],
        "problem_decomposition": analysis["proposal"],
        "search_protocol": analysis["search_protocol"],
        "corpus_boundary": boundary,
        "novelty_decomposition": analysis["novelty_decomposition"],
        "closest_prior_works": analysis["closest_prior_works"],
        "comparison_matrix": analysis["comparison_matrix"],
        "claim_assessments": analysis["claim_assessments"],
        "conflicting_evidence": analysis["conflicting_evidence"],
        "feasibility_audit": feasibility,
        "pivot_options": pivot_options,
        "sources": sources,
        "uncertainty": {
            "global_novelty_claimed": False,
            "corpus_gaps": iter_unique(corpus_gaps),
            "conflicting_evidence_count": len(analysis["conflicting_evidence"]),
            "unverified_assumptions": feasibility["unverified_assumptions"],
            "cannot_determine_items": iter_unique(cannot_determine),
        },
        "change_records": change_records,
        "output_contract": output_contract if output_contract else parsed_contract["raw"],
    }

    if isinstance(overrides, dict) and isinstance(overrides.get("custom_fields"), dict):
        for k, v in overrides["custom_fields"].items():
            if k not in RESERVED_RESULT_KEYS:
                result[k] = v
        change_records.append("Merged custom_fields from overrides for task-specific schema alignment.")

    # Dynamically populate any required JSON Schema / structured output_contract fields
    _populate_contract_fields(result, parsed_contract)
    return result


RESERVED_RESULT_KEYS = {
    "case_id",
    "status",
    "decision_gate",
    "verdict_label",
    "gate_reasons",
    "scores",
    "problem_decomposition",
    "search_protocol",
    "corpus_boundary",
    "novelty_decomposition",
    "closest_prior_works",
    "comparison_matrix",
    "claim_assessments",
    "conflicting_evidence",
    "feasibility_audit",
    "pivot_options",
    "sources",
    "uncertainty",
    "change_records",
    "output_contract",
    "delivered_files",
}


def _synthesize_field_value(key: str, expected_type: Optional[str], result: Dict[str, Any]) -> Any:
    """Synthesize a grounded, properly typed value for an unseen output_contract field."""
    lk = key.lower()
    if lk in ("verdict", "decision", "recommendation", "go_nogo"):
        val: Any = result["verdict_label"] if expected_type == "string" else {
            "decision_gate": result["decision_gate"],
            "verdict_label": result["verdict_label"],
            "gate_reasons": result["gate_reasons"],
            "weighted_score_100": result["scores"]["weighted_score_100"],
        }
    elif "summary" in lk or "rationale" in lk or "conclusion" in lk or "research_product" in lk:
        summary_str = (
            f"Decision={result['decision_gate']} ({result['verdict_label']}), "
            f"score={result['scores']['weighted_score_100']}/100, "
            f"feasibility={result['feasibility_audit']['feasibility_verdict']}. "
            + " ".join(result["gate_reasons"])
        ).strip()
        val = summary_str if expected_type == "string" else {
            "decision_gate": result["decision_gate"],
            "verdict_label": result["verdict_label"],
            "scores": result["scores"],
            "problem_decomposition": result["problem_decomposition"],
            "novelty_decomposition": result["novelty_decomposition"],
            "feasibility_verdict": result["feasibility_audit"]["feasibility_verdict"],
            "pivot_options": result["pivot_options"],
            "summary": summary_str,
        }
    elif "problem" in lk or "question" in lk or "hypothesis" in lk:
        val = result["problem_decomposition"]
    elif "novel" in lk or "innovation" in lk or "gap" in lk:
        val = {
            "novelty_decomposition": result["novelty_decomposition"],
            "claim_assessments": result["claim_assessments"],
            "corpus_boundary": result["corpus_boundary"],
        }
    elif "feasib" in lk or "risk" in lk or "constraint" in lk:
        val = result["feasibility_audit"]
    elif "matrix" in lk or "evidence" in lk or "prior" in lk or "comparison" in lk or "literature" in lk:
        val = result["comparison_matrix"] if expected_type == "array" else {
            "closest_prior_works": result["closest_prior_works"],
            "comparison_matrix": result["comparison_matrix"],
            "sources": result["sources"],
        }
    elif "conflict" in lk or "counter" in lk:
        val = result["conflicting_evidence"]
    elif "pivot" in lk or "reframe" in lk or "next_step" in lk:
        val = result["pivot_options"]
    elif "protocol" in lk or "search" in lk or "screen" in lk:
        val = result["search_protocol"]
    elif "score" in lk:
        val = result["scores"]["weighted_score_100"] if expected_type in {"number", "integer"} else result["scores"]
    elif "source" in lk or "citation" in lk or "reference" in lk:
        val = result["sources"]
    elif "uncertaint" in lk or "limit" in lk or "boundary" in lk:
        val = result["uncertainty"]
    else:
        val = {
            "decision_gate": result["decision_gate"],
            "verdict_label": result["verdict_label"],
            "summary": " ".join(result["gate_reasons"]),
        }

    # Coerce to expected JSON Schema type cleanly without placeholders
    if expected_type == "string" and not isinstance(val, str):
        return as_text(val) or f"{result['decision_gate']}: {' '.join(result['gate_reasons'])}"
    if expected_type == "array" and not isinstance(val, list):
        return [val] if val is not None else []
    if expected_type == "object" and not isinstance(val, dict):
        return {"value": val}
    if expected_type == "number" and not isinstance(val, (int, float)):
        return float(result["scores"]["weighted_score_100"])
    if expected_type == "integer" and not isinstance(val, int):
        return int(round(result["scores"]["weighted_score_100"]))
    if expected_type == "boolean" and not isinstance(val, bool):
        return result["decision_gate"] in {"GO", "CONDITIONAL_GO"}
    return val


def _populate_contract_fields(result: Dict[str, Any], parsed_contract: Dict[str, Any]) -> None:
    """Ensure every top-level and nested required field in dynamic output_contract is present."""
    prop_types = parsed_contract.get("property_types") or {}
    nested_req = parsed_contract.get("nested_required") or {}

    for field in parsed_contract.get("required_fields", []):
        if field not in result:
            result[field] = _synthesize_field_value(field, prop_types.get(field), result)

    # Ensure nested required paths exist (e.g., "summary.verdict", "assessment.novelty")
    for parent_path, child_keys in nested_req.items():
        parts = parent_path.split(".")
        cur: Any = result
        for idx, part in enumerate(parts):
            dot_here = ".".join(parts[: idx + 1])
            if not isinstance(cur, dict):
                break
            if part not in cur or not isinstance(cur[part], dict):
                synthesized = _synthesize_field_value(part, "object", result)
                cur[part] = synthesized if isinstance(synthesized, dict) else {}
            cur = cur[part]
        if isinstance(cur, dict):
            for ck in child_keys:
                if ck not in cur:
                    cur[ck] = _synthesize_field_value(ck, prop_types.get(f"{parent_path}.{ck}"), result)


def _render_evidence_csv(result: Dict[str, Any], delimiter: str = ",") -> str:
    buf = io.StringIO()
    cols = [
        "source_id", "title", "year", "stance_toward_claim",
        "overall_similarity", "method_similarity", "data_similarity",
        "locator", "quote_snippet", "comparability_caveat", "explicit_gap_derivation",
    ]
    writer = csv.DictWriter(buf, fieldnames=cols, delimiter=delimiter)
    writer.writeheader()
    for row in result.get("comparison_matrix", []):
        writer.writerow(
            {
                "source_id": row.get("source_id", ""),
                "title": row.get("title", ""),
                "year": row.get("year") if row.get("year") is not None else "",
                "stance_toward_claim": row.get("stance_toward_claim", ""),
                "overall_similarity": row.get("similarity", {}).get("overall", 0.0),
                "method_similarity": row.get("similarity", {}).get("method", 0.0),
                "data_similarity": row.get("similarity", {}).get("data", 0.0),
                "locator": row.get("locator", ""),
                "quote_snippet": row.get("quote_snippet", ""),
                "comparability_caveat": row.get("comparability_caveat", ""),
                "explicit_gap_derivation": row.get("explicit_gap_derivation", ""),
            }
        )
    return buf.getvalue()


def write_deliverables(
    result: Dict[str, Any],
    out_dir: Path,
    parsed_contract: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Write result.json, Markdown report, and any dynamic output_contract mapped deliverables."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if parsed_contract is not None:
        file_map = dict(parsed_contract.get("file_deliverables") or {})
    else:
        raw_c = result.get("output_contract")
        file_map = {k: v for k, v in raw_c.items() if isinstance(v, str)} if isinstance(raw_c, dict) else {}

    written_files: Dict[str, str] = {}
    md_report = render_markdown_report(result)
    default_md_path = out_dir / "topic_assessment.md"
    write_utf8_text(default_md_path, md_report)
    written_files["default_report"] = default_md_path.name

    for key, rel_filename in file_map.items():
        if rel_filename == "result.json":
            written_files[key] = "result.json"
            continue
        target = out_dir / rel_filename
        low_key = key.lower()
        suf = target.suffix.lower()
        if suf in {".md", ".txt"}:
            write_utf8_text(target, md_report)
        elif suf == ".csv":
            write_utf8_text(target, _render_evidence_csv(result, delimiter=","))
        elif suf == ".tsv":
            write_utf8_text(target, _render_evidence_csv(result, delimiter="\t"))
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

        if key not in RESERVED_RESULT_KEYS and key not in result:
            result[key] = rel_filename
        elif key in RESERVED_RESULT_KEYS:
            result[f"{key}_path"] = rel_filename
        written_files[key] = rel_filename

    result["delivered_files"] = written_files
    write_json_file(out_dir / "result.json", result)
    return written_files


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect inputs, analyze prior art, audit feasibility, and emit contract-compliant deliverables."
    )
    parser.add_argument("--input-dir", default=None, help="Input directory containing case.json, task.md, and source files (e.g. /input)")
    parser.add_argument("--case", default=None, help="Explicit path to case JSON (defaults to <input-dir>/case.json)")
    parser.add_argument("--corpus", default=None, help="Optional external prior-art JSON/CSV/MD/PDF or directory")
    parser.add_argument("--work-dir", default=None, help="Optional working directory for inspection.json and extracted texts (e.g. /app/work)")
    parser.add_argument("--overrides", default=None, help="Optional agent review JSON patch to merge before scoring")
    parser.add_argument("--out-dir", required=True, help="Output directory (e.g. /app/output)")
    args = parser.parse_args(argv)

    if not args.input_dir and not args.case:
        parser.error("Provide --input-dir (e.g. /input) or --case <case.json>.")

    input_dir = Path(args.input_dir) if args.input_dir else None
    case_path = Path(args.case) if args.case else (input_dir / "case.json" if input_dir else Path("/input/case.json"))
    work_dir = Path(args.work_dir) if args.work_dir else None
    extract_dir = (work_dir / "extracted") if work_dir else None
    out_dir = Path(args.out_dir)

    # Step 1: Run inspection & extract source texts when input_dir is supplied
    inspection_failures: List[str] = []
    task_md_text = ""
    if input_dir is not None and input_dir.exists():
        insp = inspect_directory(input_dir, case_file=case_path, extract_dir=extract_dir)
        inspection_failures = list(insp.get("extraction_failures") or [])
        if work_dir is not None:
            write_json_file(work_dir / "inspection.json", insp)
        task_md_path = input_dir / "task.md"
        if task_md_path.exists():
            txt, _ = read_utf8_text(task_md_path)
            task_md_text = txt or ""

    raw_case, err = read_json_file(case_path)
    if err or not isinstance(raw_case, dict):
        fallback_case_id = case_path.stem or "malformed_case"
        error_payload = {
            "case_id": fallback_case_id,
            "status": "failed",
            "decision_gate": "INSUFFICIENT_EVIDENCE",
            "verdict_label": VERDICT_LABELS["INSUFFICIENT_EVIDENCE"],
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
        print(json.dumps(error_payload, ensure_ascii=False, indent=2, allow_nan=False))
        return 1

    overrides_data: Optional[Dict[str, Any]] = None
    if args.overrides:
        ov, ov_err = read_json_file(Path(args.overrides))
        if ov_err or not isinstance(ov, dict):
            print(json.dumps({"status": "error", "error": ov_err or "Overrides JSON must be an object."}, ensure_ascii=False))
            return 1
        overrides_data = ov

    corpus_path = Path(args.corpus) if args.corpus else None
    parsed_contract = parse_output_contract(raw_case)
    result = evaluate_case(
        raw_case,
        corpus_path=corpus_path,
        input_dir=input_dir,
        extract_dir=extract_dir,
        task_md_text=task_md_text,
        overrides=overrides_data,
        external_extraction_failures=inspection_failures,
    )
    write_deliverables(result, out_dir, parsed_contract=parsed_contract)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
