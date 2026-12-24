#!/usr/bin/env python3
"""Compare candidate numerical outputs against paper claims, attribute discrepancies, and emit deliverables."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_environment import audit_environment
from common import (
    CORE_RESERVED_KEYS,
    as_text,
    read_json_file,
    resolve_case_contract,
    safe_float,
    write_json_file,
    write_utf8_text,
)
from extract_claims import extract_claims_and_params
from run_candidates import execute_candidates


def _compare_metric(
    cand_run: Dict[str, Any],
    claim: Dict[str, Any],
) -> Dict[str, Any]:
    """Compare a single candidate's observed metric against one target claim."""
    cid = cand_run["candidate_id"]
    metric_name = claim["metric_name"]
    target = claim.get("target_value")
    abs_tol = float(claim.get("abs_tol", 1e-4))
    rel_tol = float(claim.get("rel_tol", 1e-2))

    run_status = cand_run.get("run_status")
    obs = cand_run.get("metrics", {}).get(metric_name)

    if run_status not in {"success", "pre_observed"}:
        return {
            "candidate_id": cid,
            "claim_id": claim["claim_id"],
            "metric_name": metric_name,
            "observed_value": None,
            "target_value": target,
            "abs_diff": None,
            "rel_diff": None,
            "abs_tol": abs_tol,
            "rel_tol": rel_tol,
            "tolerance_source": claim.get("tolerance_source", "default_fallback"),
            "source_locator": claim.get("source_locator", "unreported_locator"),
            "discrepancy_class": "unreproducible",
            "reason": cand_run.get("failure_reason") or f"Candidate run status={run_status}",
        }

    if target is None:
        return {
            "candidate_id": cid,
            "claim_id": claim["claim_id"],
            "metric_name": metric_name,
            "observed_value": obs,
            "target_value": None,
            "abs_diff": None,
            "rel_diff": None,
            "abs_tol": abs_tol,
            "rel_tol": rel_tol,
            "tolerance_source": claim.get("tolerance_source", "default_fallback"),
            "source_locator": claim.get("source_locator", "unreported_locator"),
            "discrepancy_class": "unreproducible",
            "reason": "Paper claim does not report a numeric target_value.",
        }

    if obs is None:
        return {
            "candidate_id": cid,
            "claim_id": claim["claim_id"],
            "metric_name": metric_name,
            "observed_value": None,
            "target_value": target,
            "abs_diff": None,
            "rel_diff": None,
            "abs_tol": abs_tol,
            "rel_tol": rel_tol,
            "tolerance_source": claim.get("tolerance_source", "default_fallback"),
            "source_locator": claim.get("source_locator", "unreported_locator"),
            "discrepancy_class": "unreproducible",
            "reason": f"Candidate did not emit metric {metric_name!r}.",
        }

    abs_diff = abs(obs - target)
    denom = max(abs(target), 1e-12)
    rel_diff = abs_diff / denom

    if abs_diff <= 1e-12:
        dclass = "exact"
        reason = "Observed value matches target within floating-point precision (<= 1e-12)."
    elif abs_diff <= abs_tol or rel_diff <= rel_tol:
        dclass = "within_tolerance"
        reason = (
            f"abs_diff={abs_diff:.6g} (tol={abs_tol:.6g}), "
            f"rel_diff={rel_diff:.6g} (tol={rel_tol:.6g})."
        )
    else:
        dclass = "divergent"
        reason = (
            f"Exceeds pre-declared tolerance: abs_diff={abs_diff:.6g} > {abs_tol:.6g} "
            f"and rel_diff={rel_diff:.6g} > {rel_tol:.6g}."
        )

    return {
        "candidate_id": cid,
        "claim_id": claim["claim_id"],
        "metric_name": metric_name,
        "observed_value": obs,
        "target_value": target,
        "abs_diff": round(abs_diff, 12),
        "rel_diff": round(rel_diff, 12),
        "abs_tol": abs_tol,
        "rel_tol": rel_tol,
        "tolerance_source": claim.get("tolerance_source", "default_fallback"),
        "source_locator": claim.get("source_locator", "unreported_locator"),
        "discrepancy_class": dclass,
        "reason": reason,
    }


def _compute_pairwise_comparisons(runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compare shared metrics directly between the first two runnable candidates."""
    if len(runs) < 2:
        return []
    r0, r1 = runs[0], runs[1]
    m0 = r0.get("metrics") or {}
    m1 = r1.get("metrics") or {}
    shared = sorted(set(m0.keys()) & set(m1.keys()))
    pairwise: List[Dict[str, Any]] = []
    for k in shared:
        v0, v1 = m0[k], m1[k]
        abs_delta = abs(v0 - v1)
        rel_delta = abs_delta / max(abs(v0), abs(v1), 1e-12)
        pairwise.append(
            {
                "metric_name": k,
                "candidate_a": r0["candidate_id"],
                "value_a": v0,
                "candidate_b": r1["candidate_id"],
                "value_b": v1,
                "abs_delta": round(abs_delta, 12),
                "rel_delta": round(rel_delta, 12),
            }
        )
    return pairwise


def _attribute_discrepancies(
    comparisons: List[Dict[str, Any]],
    runs: List[Dict[str, Any]],
    claims_report: Dict[str, Any],
    env_report: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Generate evidence-grounded discrepancy attributions for all non-exact items."""
    attributions: List[Dict[str, Any]] = []
    conflicts = claims_report.get("parameter_conflicts") or []
    env_mismatches = env_report.get("mismatches") or []
    trial_scope = claims_report.get("trial_scope", "unspecified")
    run_by_id = {r["candidate_id"]: r for r in runs}

    for cmp_item in comparisons:
        dclass = cmp_item["discrepancy_class"]
        if dclass == "exact":
            continue

        cid = cmp_item["candidate_id"]
        run_info = run_by_id.get(cid, {})
        cand_conflicts = []
        for conf in conflicts:
            cvals = conf.get("candidate_values") or {}
            paper_v = conf.get("paper_value")
            appendix_v = conf.get("appendix_value")
            if cid in cvals and paper_v is not None:
                if as_text(cvals[cid]) != as_text(paper_v):
                    cand_conflicts.append(
                        f"{conf['name']}={cvals[cid]} vs paper={paper_v} ({conf.get('source_locator', '')})"
                    )
            elif paper_v is not None and appendix_v is not None and as_text(paper_v) != as_text(appendix_v):
                cand_conflicts.append(
                    f"{conf['name']}: paper={paper_v} != appendix={appendix_v}"
                )

        causes: List[str] = []
        evidence: List[str] = []

        if dclass == "unreproducible":
            if run_info.get("run_status") in {"missing_artifact", "failed_execution", "timeout", "non_finite_output", "unparseable_output"}:
                causes.append("missing_code_or_data")
                evidence.append(run_info.get("failure_reason") or f"run_status={run_info.get('run_status')}")
            elif cmp_item.get("target_value") is None:
                causes.append("insufficient_evidence_in_paper")
                evidence.append("Target metric value missing from paper/case specification.")
            else:
                causes.append("missing_code_or_data")
                evidence.append(cmp_item.get("reason") or "Metric omitted by candidate.")
        elif dclass in {"divergent", "within_tolerance"}:
            if cand_conflicts:
                causes.append("parameter_mismatch")
                evidence.extend(cand_conflicts)
            if any(m.get("severity") in {"warning", "blocker"} for m in env_mismatches):
                causes.append("environment_or_dependency_drift")
                evidence.extend(
                    f"{m['component']}: declared={m['declared']}, observed={m['observed']}"
                    for m in env_mismatches
                    if m.get("severity") in {"warning", "blocker"}
                )
            if trial_scope == "synthetic_proxy":
                causes.append("data_or_split_difference")
                evidence.append("Evaluated on organizer synthetic proxy trial rather than full original author dataset.")
            if not causes or (dclass == "divergent" and not cand_conflicts):
                causes.append("implementation_or_numerical_difference")
                evidence.append(
                    "Candidate diverged beyond tolerance without an explicit parameter mismatch; "
                    "check solver discretization, initialization, convergence criteria, or unreported paper details."
                )

        attributions.append(
            {
                "candidate_id": cid,
                "claim_id": cmp_item["claim_id"],
                "metric_name": cmp_item["metric_name"],
                "discrepancy_class": dclass,
                "root_causes": sorted(set(causes)),
                "supporting_evidence": evidence,
            }
        )

    return attributions


def _compute_verdicts(
    comparisons: List[Dict[str, Any]],
    runs: List[Dict[str, Any]],
    claims_report: Dict[str, Any],
) -> Tuple[str, str, Dict[str, str]]:
    """Compute overall status, overall verdict, and per-candidate verdicts."""
    missing_artifacts = claims_report.get("missing_artifacts") or []
    claims = claims_report.get("claims") or []

    if not runs and not claims:
        return "insufficient_evidence", "insufficient_evidence", {}

    cand_verdicts: Dict[str, str] = {}
    for run in runs:
        cid = run["candidate_id"]
        c_cmps = [c for c in comparisons if c["candidate_id"] == cid]
        if run.get("run_status") not in {"success", "pre_observed"}:
            cand_verdicts[cid] = "insufficient_evidence"
            continue
        if not c_cmps:
            cand_verdicts[cid] = "insufficient_evidence"
            continue
        classes = {c["discrepancy_class"] for c in c_cmps}
        if classes <= {"exact", "within_tolerance"}:
            cand_verdicts[cid] = "reproducible"
        elif "divergent" in classes and ("exact" in classes or "within_tolerance" in classes):
            cand_verdicts[cid] = "partially_reproducible"
        elif classes == {"divergent"} or ("divergent" in classes and "unreproducible" in classes):
            cand_verdicts[cid] = "not_reproducible"
        else:
            cand_verdicts[cid] = "insufficient_evidence"

    runnable_count = sum(1 for r in runs if r.get("run_status") in {"success", "pre_observed"})
    if runnable_count == 0 or not comparisons:
        status = "insufficient_evidence"
        verdict = "insufficient_evidence"
        return status, verdict, cand_verdicts

    all_classes = {c["discrepancy_class"] for c in comparisons}
    if runnable_count < len(runs) or missing_artifacts:
        status = "partial"
    else:
        status = "complete"

    if all_classes <= {"exact", "within_tolerance"} and not missing_artifacts:
        verdict = "reproducible"
    elif "exact" in all_classes or "within_tolerance" in all_classes:
        verdict = "partially_reproducible"
    elif "divergent" in all_classes:
        verdict = "not_reproducible"
    else:
        verdict = "insufficient_evidence"
        status = "insufficient_evidence"

    return status, verdict, cand_verdicts


def _render_markdown_report(result: Dict[str, Any]) -> str:
    """Render an auditable Markdown verification report from result.json payload."""
    unc = result["uncertainty"]
    lines: List[str] = [
        f"# Reproducibility & Method Verification Report (`{result['case_id']}`)",
        "",
        f"- **Execution Status**: `{result['status']}`",
        f"- **Reproducibility Verdict**: `{result['verdict']}`",
        f"- **Trial Scope**: `{unc['trial_scope']}` (`full_original_reproduction_claimed={unc['full_original_reproduction_claimed']}`)",
        "",
        "## 1. Executive Summary",
        "",
        result["summary"],
        "",
        "## 2. Artifact & Dependency Inventory",
        "",
        "| Artifact ID | Kind | Status | Source Ref | SHA-256 |",
        "|---|---|---|---|---|",
    ]
    for art in result.get("artifact_inventory") or []:
        sha = (art.get("sha256") or "")[:12] or "n/a"
        lines.append(
            f"| {art['artifact_id']} | {art['kind']} | {art['status']} | {art['source_ref']} | `{sha}` |"
        )
    if not result.get("artifact_inventory"):
        lines.append("| (none) | - | - | - | - |")

    lines.extend(["", "### Missing Artifacts", ""])
    if unc.get("missing_artifacts"):
        for m in unc["missing_artifacts"]:
            lines.append(f"- `{m['artifact_id']}` ({m['kind']}): {m.get('note') or m.get('source_ref')}")
    else:
        lines.append("- None recorded in declared artifact list.")

    lines.extend(
        [
            "",
            "## 3. Environment Snapshot",
            "",
            f"- Python: `{result['environment_audit']['runtime_snapshot'].get('python_version')}`",
            f"- Platform: `{result['environment_audit']['runtime_snapshot'].get('platform')}`",
            f"- CPU count: `{result['environment_audit']['runtime_snapshot'].get('cpu_count')}`",
            "",
            "## 4. Parameter Recovery & Conflicts",
            "",
            "| Parameter | Paper Value | Code Default | Candidate Values | Provenance | Conflict |",
            "|---|---|---|---|---|---|",
        ]
    )
    for p in result.get("parameter_audit", {}).get("parameters", []):
        lines.append(
            f"| {p['name']} | {p['paper_value']} | {p['code_default']} | {p['candidate_values']} | "
            f"{p['provenance_category']} | {p['conflict_detected']} ({p['conflict_detail']}) |"
        )
    if not result.get("parameter_audit", {}).get("parameters"):
        lines.append("| (none) | - | - | - | - | - |")

    lines.extend(
        [
            "",
            "## 5. Candidate Execution Runs",
            "",
            "| Candidate | Run Status | Exit Code | Wall Time (s) | Seed | Metrics |",
            "|---|---|---|---|---|---|",
        ]
    )
    for r in result.get("candidate_runs", []):
        lines.append(
            f"| {r['candidate_id']} | {r['run_status']} | {r.get('exit_code')} | "
            f"{r.get('elapsed_sec')} | {r.get('seed')} | `{json.dumps(r.get('metrics', {}), ensure_ascii=False)}` |"
        )
    if not result.get("candidate_runs"):
        lines.append("| (none) | - | - | - | - | - |")

    lines.extend(
        [
            "",
            "## 6. Numeric Discrepancy & Tolerance Comparison",
            "",
            "| Candidate | Claim | Metric | Observed | Target | Abs Diff | Rel Diff | Class | Locator |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for c in result.get("metric_comparisons", []):
        lines.append(
            f"| {c['candidate_id']} | {c['claim_id']} | {c['metric_name']} | "
            f"{c.get('observed_value')} | {c.get('target_value')} | {c.get('abs_diff')} | "
            f"{c.get('rel_diff')} | `{c['discrepancy_class']}` | {c['source_locator']} |"
        )
    if not result.get("metric_comparisons"):
        lines.append("| (none) | - | - | - | - | - | - | - | - |")

    lines.extend(["", "## 7. Discrepancy Attribution & Sanity Checks", ""])
    for attr in result.get("discrepancy_attributions", []):
        lines.append(
            f"- **{attr['candidate_id']} / {attr['metric_name']}** (`{attr['discrepancy_class']}`): "
            f"causes={attr['root_causes']}; evidence={attr['supporting_evidence']}"
        )
    if not result.get("discrepancy_attributions"):
        lines.append("- No discrepancies observed.")

    lines.extend(["", "### Sanity & Ablation Checks", ""])
    for chk in result.get("ablation_and_sanity_checks", []):
        lines.append(f"- `{chk['check_id']}` ({chk['kind']}): `{chk['status']}` — {chk.get('detail') or chk.get('abs_deltas') or chk.get('max_repeat_abs_delta', '')}")
    if not result.get("ablation_and_sanity_checks"):
        lines.append("- None executed.")

    lines.extend(["", "## 8. Uncertainty & Scope Boundaries", ""])
    for item in unc.get("scope_boundaries", []):
        lines.append(f"- Scope boundary: {item}")
    for item in unc.get("cannot_determine_items", []):
        lines.append(f"- Cannot determine: {item}")
    lines.append("")
    return "\n".join(lines)


def _render_comparisons_csv(comparisons: List[Dict[str, Any]]) -> str:
    """Serialize metric comparisons as UTF-8 CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "candidate_id",
            "claim_id",
            "metric_name",
            "observed_value",
            "target_value",
            "abs_diff",
            "rel_diff",
            "abs_tol",
            "rel_tol",
            "discrepancy_class",
            "source_locator",
        ]
    )
    for c in comparisons:
        writer.writerow(
            [
                c.get("candidate_id"),
                c.get("claim_id"),
                c.get("metric_name"),
                c.get("observed_value"),
                c.get("target_value"),
                c.get("abs_diff"),
                c.get("rel_diff"),
                c.get("abs_tol"),
                c.get("rel_tol"),
                c.get("discrepancy_class"),
                c.get("source_locator"),
            ]
        )
    return buf.getvalue()


def _write_failed_bundle(out_dir: Path, case_id: str, error_msg: str, contract: Dict[str, str]) -> Dict[str, Any]:
    """Emit honest failed result.json and minimal report without crashing."""
    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": "failed",
        "verdict": "failed",
        "summary": f"Verification failed before execution: {error_msg}",
        "claim_inventory": [],
        "parameter_audit": {"parameters": [], "conflicts": []},
        "environment_audit": {"status": "error", "runtime_snapshot": {}, "mismatches": []},
        "artifact_inventory": [],
        "candidate_runs": [],
        "metric_comparisons": [],
        "candidate_pairwise_comparisons": [],
        "discrepancy_attributions": [],
        "ablation_and_sanity_checks": [],
        "sources": [],
        "uncertainty": {
            "full_original_reproduction_claimed": False,
            "trial_scope": "unspecified",
            "missing_artifacts": [],
            "cannot_determine_items": [error_msg],
            "scope_boundaries": ["Input contract failed validation; no numerical verification ran."],
        },
        "change_records": [{"stage": "input_parse", "status": "failed", "detail": error_msg}],
        "output_contract": contract,
        "delivered_files": {"result": "result.json"},
    }
    write_json_file(out_dir / "result.json", result)
    write_utf8_text(out_dir / "reproducibility_report.md", f"# Verification Failed (`{case_id}`)\n\n{error_msg}\n")
    return result


def build_reproduction_bundle(
    out_dir: Path,
    input_dir: Optional[Path] = None,
    case_file: Optional[Path] = None,
    claims_report: Optional[Dict[str, Any]] = None,
    env_report: Optional[Dict[str, Any]] = None,
    runs_report: Optional[Dict[str, Any]] = None,
    timeout_sec: int = 30,
) -> Tuple[Dict[str, Any], int]:
    """Run full comparison/attribution and write all output_contract deliverables."""
    out_dir.mkdir(parents=True, exist_ok=True)

    resolved_case = case_file or ((input_dir / "case.json") if input_dir else None)
    if claims_report is None:
        claims_report = extract_claims_and_params(input_dir=input_dir, case_file=resolved_case)
    if claims_report.get("status") == "error":
        err = "; ".join(claims_report.get("errors") or ["Unknown case extraction failure."])
        failed = _write_failed_bundle(
            out_dir,
            claims_report.get("case_id", "unknown_case"),
            err,
            claims_report.get("output_contract", {}),
        )
        return failed, 1

    if env_report is None:
        env_report = audit_environment(input_dir=input_dir, case_file=resolved_case)
    if runs_report is None:
        runs_report = execute_candidates(input_dir=input_dir, case_file=resolved_case, timeout_sec=timeout_sec)

    case_id = claims_report["case_id"]
    contract = claims_report.get("output_contract") or {}
    claims = claims_report.get("claims") or []
    runs = runs_report.get("candidate_runs") or []

    comparisons: List[Dict[str, Any]] = []
    for run in runs:
        for claim in claims:
            comparisons.append(_compare_metric(run, claim))

    pairwise = _compute_pairwise_comparisons(runs)
    attributions = _attribute_discrepancies(comparisons, runs, claims_report, env_report)
    status, verdict, cand_verdicts = _compute_verdicts(comparisons, runs, claims_report)

    missing_artifacts = claims_report.get("missing_artifacts") or []
    trial_scope = claims_report.get("trial_scope", "unspecified")
    full_orig_claimed = bool(
        verdict == "reproducible"
        and trial_scope == "author_original"
        and not missing_artifacts
    )

    cannot_determine: List[str] = []
    for m in missing_artifacts:
        cannot_determine.append(f"Missing artifact {m['artifact_id']} ({m['kind']}): {m.get('note') or m.get('source_ref')}")
    for c in claims:
        if c.get("target_value") is None:
            cannot_determine.append(f"Claim {c['claim_id']} ({c['metric_name']}) lacks a numeric target_value.")
    for r in runs:
        if r.get("run_status") not in {"success", "pre_observed"}:
            cannot_determine.append(f"Candidate {r['candidate_id']} did not produce valid metrics: {r.get('failure_reason')}")
    if not claims and not runs:
        cannot_determine.append("No target claims or candidate methods were supplied in the input case.")

    scope_boundaries = [claims_report.get("synthetic_scope_warning", "")]
    if trial_scope == "synthetic_proxy":
        scope_boundaries.append(
            "Numeric agreement on organizer synthetic trials verifies candidate implementation under stated parameters and tolerances, not original author runs or full external benchmarks."
        )
    scope_boundaries = [s for s in scope_boundaries if s]

    sources: List[Dict[str, Any]] = []
    if claims_report.get("paper_ref"):
        sources.append({"source_id": "paper_ref", "ref": claims_report["paper_ref"]})
    for rel, meta in (env_report.get("input_file_hashes") or {}).items():
        sources.append({"source_id": rel, "sha256": meta.get("sha256"), "size_bytes": meta.get("size_bytes")})

    summary = (
        f"Evaluated {len(runs)} candidate method(s) against {len(claims)} claim(s) for case {case_id}. "
        f"Status={status}, Verdict={verdict}, ParameterConflicts={claims_report.get('parameter_conflicts_count', 0)}, "
        f"MissingArtifacts={len(missing_artifacts)}."
    )

    delivered_files: Dict[str, str] = {
        "result": "result.json",
        "report": "reproducibility_report.md",
    }

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "verdict": verdict,
        "candidate_verdicts": cand_verdicts,
        "summary": summary,
        "claim_inventory": claims,
        "parameter_audit": {
            "parameters": claims_report.get("parameters") or [],
            "conflicts": claims_report.get("parameter_conflicts") or [],
        },
        "environment_audit": {
            "status": env_report.get("status", "ok"),
            "declared_environment": env_report.get("declared_environment", {}),
            "runtime_snapshot": env_report.get("runtime_snapshot", {}),
            "mismatches": env_report.get("mismatches", []),
        },
        "artifact_inventory": claims_report.get("artifact_inventory") or [],
        "candidate_runs": runs,
        "metric_comparisons": comparisons,
        "candidate_pairwise_comparisons": pairwise,
        "discrepancy_attributions": attributions,
        "ablation_and_sanity_checks": runs_report.get("ablation_and_sanity_checks") or [],
        "sources": sources,
        "uncertainty": {
            "full_original_reproduction_claimed": full_orig_claimed,
            "trial_scope": trial_scope,
            "missing_artifacts": missing_artifacts,
            "cannot_determine_items": cannot_determine,
            "scope_boundaries": scope_boundaries,
        },
        "change_records": [
            {
                "stage": "verification_pipeline",
                "status": status,
                "detail": "Executed claim extraction, environment snapshot, candidate runs, tolerance comparison, and discrepancy attribution.",
            }
        ],
        "output_contract": contract,
        "delivered_files": delivered_files,
    }

    md_report = _render_markdown_report(result)
    write_utf8_text(out_dir / "reproducibility_report.md", md_report)

    # Emit any additional files required by output_contract
    for key, rel_file in contract.items():
        delivered_files[key] = rel_file
        target = out_dir / rel_file
        if rel_file == "result.json":
            continue
        suffix = target.suffix.lower()
        if suffix in {".md", ".txt"}:
            write_utf8_text(target, md_report)
        elif suffix == ".csv":
            write_utf8_text(target, _render_comparisons_csv(comparisons))
        elif suffix == ".json":
            write_json_file(target, result)
        else:
            write_utf8_text(target, md_report)
        if key not in CORE_RESERVED_KEYS:
            result[key] = rel_file

    write_json_file(out_dir / "result.json", result)
    return result, 0


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare candidate runs against paper claims and emit output bundle.")
    parser.add_argument("--input-dir", default="/input", help="Input directory containing case.json and artifacts")
    parser.add_argument("--case-file", default=None, help="Optional explicit path to case JSON")
    parser.add_argument("--claims", default=None, help="Optional pre-extracted claims JSON")
    parser.add_argument("--env", default=None, help="Optional pre-captured environment snapshot JSON")
    parser.add_argument("--runs", default=None, help="Optional pre-executed candidate runs JSON")
    parser.add_argument("--timeout", type=int, default=30, help="Per-candidate execution timeout in seconds")
    parser.add_argument("--out-dir", default="/app/output", help="Output directory for result.json and contract files")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir) if args.input_dir else None
    case_file = Path(args.case_file) if args.case_file else None
    out_dir = Path(args.out_dir)

    claims_rep = None
    if args.claims:
        claims_rep, err = read_json_file(Path(args.claims))
        if err:
            _write_failed_bundle(out_dir, "unknown_case", f"Failed reading --claims: {err}", {})
            return 1

    env_rep = None
    if args.env:
        env_rep, err = read_json_file(Path(args.env))
        if err:
            _write_failed_bundle(out_dir, "unknown_case", f"Failed reading --env: {err}", {})
            return 1

    runs_rep = None
    if args.runs:
        runs_rep, err = read_json_file(Path(args.runs))
        if err:
            _write_failed_bundle(out_dir, "unknown_case", f"Failed reading --runs: {err}", {})
            return 1

    _, code = build_reproduction_bundle(
        out_dir=out_dir,
        input_dir=input_dir,
        case_file=case_file,
        claims_report=claims_rep,
        env_report=env_rep,
        runs_report=runs_rep,
        timeout_sec=args.timeout,
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
