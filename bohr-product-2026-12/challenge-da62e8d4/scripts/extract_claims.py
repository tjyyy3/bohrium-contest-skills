#!/usr/bin/env python3
"""Extract paper claims, target metrics, parameter provenance, and artifact inventory."""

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
    VALID_PARAM_PROVENANCE,
    as_text,
    first_present,
    read_json_file,
    read_utf8_text,
    resolve_case_contract,
    safe_float,
    sha256_file,
    write_json_file,
)

DEFAULT_ABS_TOL = 1e-4
DEFAULT_REL_TOL = 1e-2


def _infer_trial_scope(case_data: Dict[str, Any], task_text: str) -> Tuple[str, str]:
    """Classify whether this run uses original author setup or an organizer synthetic proxy."""
    explicit = as_text(case_data.get("trial_scope") or case_data.get("scope"))
    combined = f"{explicit}\n{as_text(case_data.get('description'))}\n{task_text}".lower()
    if explicit in {"synthetic_proxy", "author_original", "partial_subset", "unspecified"}:
        scope = explicit
    elif any(kw in combined for kw in ("synthetic", "合成试验", "proxy", "不是原作者代码", "candidate")):
        scope = "synthetic_proxy"
    elif any(kw in combined for kw in ("subset", "partial", "子集")):
        scope = "partial_subset"
    else:
        scope = "unspecified"

    if scope == "synthetic_proxy":
        warning = (
            "Trial runs inside a bounded synthetic/verification harness rather than original author "
            "repositories, physical experiments, or full-scale external benchmarks (e.g., full PMLB)."
        )
    elif scope == "partial_subset":
        warning = "Trial evaluates a partial subset of datasets/experiments declared in the paper."
    else:
        warning = "Scope provenance must remain bounded to artifacts explicitly verified on disk."
    return scope, warning


def _normalize_claims(case_data: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Extract target claims/metrics with pre-declared tolerances and source locators."""
    default_tols = case_data.get("tolerances") if isinstance(case_data.get("tolerances"), dict) else {}
    global_abs = safe_float(first_present(default_tols, ("abs_tol", "default_abs_tol", "atol")))
    global_rel = safe_float(first_present(default_tols, ("rel_tol", "default_rel_tol", "rtol")))

    raw_claims = (
        case_data.get("claims")
        or case_data.get("target_metrics")
        or case_data.get("expected_metrics")
        or case_data.get("paper_claims")
    )

    claims: List[Dict[str, Any]] = []
    notes: List[str] = []

    if isinstance(raw_claims, dict):
        # Support mapping {metric_name: value_or_spec}
        for idx, (metric_name, val) in enumerate(raw_claims.items(), start=1):
            if isinstance(val, dict):
                raw_claims_item = dict(val)
                raw_claims_item.setdefault("metric_name", metric_name)
                raw_claims_item.setdefault("claim_id", f"CLAIM-{idx:02d}")
            else:
                raw_claims_item = {
                    "claim_id": f"CLAIM-{idx:02d}",
                    "metric_name": metric_name,
                    "target_value": val,
                }
            claims.append(_build_claim_record(raw_claims_item, idx, global_abs, global_rel))
    elif isinstance(raw_claims, list):
        for idx, item in enumerate(raw_claims, start=1):
            if isinstance(item, dict):
                claims.append(_build_claim_record(item, idx, global_abs, global_rel))
            elif isinstance(item, str) and item.strip():
                claims.append(
                    {
                        "claim_id": f"CLAIM-{idx:02d}",
                        "metric_name": f"qualitative_claim_{idx}",
                        "statement": item.strip(),
                        "target_value": None,
                        "reported_std": None,
                        "direction": "target_match",
                        "abs_tol": global_abs if global_abs is not None else DEFAULT_ABS_TOL,
                        "rel_tol": global_rel if global_rel is not None else DEFAULT_REL_TOL,
                        "tolerance_source": "case_declared" if (global_abs is not None or global_rel is not None) else "default_fallback",
                        "source_locator": "unreported_locator",
                        "status": "missing_target_value",
                    }
                )
    else:
        notes.append("No structured 'claims' or 'target_metrics' found in case.json.")

    return claims, notes


def _build_claim_record(
    item: Dict[str, Any],
    idx: int,
    global_abs: Optional[float],
    global_rel: Optional[float],
) -> Dict[str, Any]:
    """Build a normalized claim dictionary."""
    claim_id = as_text(item.get("claim_id") or item.get("id")) or f"CLAIM-{idx:02d}"
    metric_name = as_text(item.get("metric_name") or item.get("metric") or item.get("name")) or f"metric_{idx}"
    target_val = safe_float(first_present(item, ("target_value", "expected", "paper_value", "value")))
    reported_std = safe_float(first_present(item, ("reported_std", "std", "ci_half_width")))

    item_abs = safe_float(first_present(item, ("abs_tol", "atol", "tolerance")))
    item_rel = safe_float(first_present(item, ("rel_tol", "rtol")))

    if item_abs is not None or item_rel is not None:
        tol_source = as_text(item.get("tolerance_source")) or "case_declared"
    elif global_abs is not None or global_rel is not None:
        tol_source = "case_declared"
    elif reported_std is not None and reported_std > 0:
        tol_source = "paper_reported_std"
        item_abs = reported_std
    else:
        tol_source = "default_fallback"

    abs_tol = item_abs if item_abs is not None else (global_abs if global_abs is not None else DEFAULT_ABS_TOL)
    rel_tol = item_rel if item_rel is not None else (global_rel if global_rel is not None else DEFAULT_REL_TOL)

    locator = as_text(
        first_present(item, ("source_locator", "locator", "paper_location", "reference", "section"))
    ) or "unreported_locator"

    status = "verifiable" if target_val is not None else "missing_target_value"

    return {
        "claim_id": claim_id,
        "metric_name": metric_name,
        "statement": as_text(item.get("statement") or item.get("description")),
        "target_value": target_val,
        "reported_std": reported_std,
        "direction": as_text(item.get("direction")) or "target_match",
        "abs_tol": abs_tol,
        "rel_tol": rel_tol,
        "tolerance_source": tol_source,
        "source_locator": locator,
        "status": status,
    }


def _values_conflict(a: Any, b: Any) -> bool:
    """Compare two parameter values robustly across numeric and string representations."""
    if a is None or b is None:
        return False
    fa = safe_float(a)
    fb = safe_float(b)
    if fa is not None and fb is not None:
        return abs(fa - fb) > 1e-12 * max(1.0, abs(fa), abs(fb))
    return as_text(a) != as_text(b)


def _normalize_parameters(case_data: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Normalize parameter sources (paper_explicit / inferred_from_code / self_set) and detect conflicts."""
    raw_params = case_data.get("parameters") or case_data.get("hyperparameters") or []
    candidates = case_data.get("candidates") or case_data.get("methods") or []

    # Collect per-candidate parameter dicts if present
    cand_param_map: Dict[str, Dict[str, Any]] = {}
    if isinstance(candidates, list):
        for idx, cand in enumerate(candidates, start=1):
            if isinstance(cand, dict):
                cid = as_text(cand.get("candidate_id") or cand.get("id") or cand.get("name")) or f"candidate_{idx}"
                pdict = cand.get("params") or cand.get("parameters") or {}
                if isinstance(pdict, dict):
                    cand_param_map[cid] = pdict
    elif isinstance(candidates, dict):
        for cid, cand in candidates.items():
            if isinstance(cand, dict):
                pdict = cand.get("params") or cand.get("parameters") or {}
                if isinstance(pdict, dict):
                    cand_param_map[str(cid)] = pdict

    items: List[Dict[str, Any]] = []
    if isinstance(raw_params, dict):
        for pname, spec in raw_params.items():
            if isinstance(spec, dict):
                rec = dict(spec)
                rec.setdefault("name", pname)
                items.append(rec)
            else:
                items.append({"name": pname, "paper_value": spec, "provenance": "paper_explicit"})
    elif isinstance(raw_params, list):
        for spec in raw_params:
            if isinstance(spec, dict):
                items.append(dict(spec))

    # Include any candidate-only parameters not listed in top-level parameters
    known_names = {as_text(item.get("name")) for item in items if as_text(item.get("name"))}
    for cid, pdict in cand_param_map.items():
        for pname, pval in pdict.items():
            if pname not in known_names:
                known_names.add(pname)
                items.append(
                    {
                        "name": pname,
                        "paper_value": None,
                        "code_default": pval,
                        "provenance": "inferred_from_code",
                        "source_locator": f"candidate:{cid}",
                    }
                )

    audited: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []

    for item in items:
        pname = as_text(item.get("name") or item.get("param"))
        if not pname:
            continue
        paper_val = first_present(item, ("paper_value", "paper_text", "declared_value"))
        appendix_val = item.get("appendix_value")
        code_default = first_present(item, ("code_default", "repo_default", "default_value"))
        runtime_override = first_present(item, ("runtime_override", "executed_value", "self_set_value"))

        prov = as_text(item.get("provenance") or item.get("provenance_category") or item.get("source_type"))
        if prov not in VALID_PARAM_PROVENANCE:
            if paper_val is not None:
                prov = "paper_explicit"
            elif code_default is not None:
                prov = "inferred_from_code"
            else:
                prov = "self_set"

        cand_vals: Dict[str, Any] = {}
        for cid, pdict in cand_param_map.items():
            if pname in pdict:
                cand_vals[cid] = pdict[pname]

        conflict_reasons: List[str] = []
        if _values_conflict(paper_val, appendix_val):
            conflict_reasons.append(f"paper_value ({paper_val}) != appendix_value ({appendix_val})")
        if _values_conflict(paper_val, code_default):
            conflict_reasons.append(f"paper_value ({paper_val}) != code_default ({code_default})")
        for cid, cval in cand_vals.items():
            if paper_val is not None and _values_conflict(paper_val, cval):
                conflict_reasons.append(f"paper_value ({paper_val}) != candidate[{cid}] ({cval})")

        if len(set(as_text(v) for v in cand_vals.values())) > 1 and not conflict_reasons:
            conflict_reasons.append(f"candidates disagree on {pname}: {cand_vals}")

        conflict_detected = bool(conflict_reasons)
        entry = {
            "name": pname,
            "paper_value": paper_val,
            "appendix_value": appendix_val,
            "code_default": code_default,
            "runtime_override": runtime_override,
            "candidate_values": cand_vals,
            "provenance_category": prov,
            "source_locator": as_text(item.get("source_locator") or item.get("locator")) or "unreported_locator",
            "conflict_detected": conflict_detected,
            "conflict_detail": "; ".join(conflict_reasons) if conflict_reasons else "none",
        }
        audited.append(entry)
        if conflict_detected:
            conflicts.append(entry)

    return audited, conflicts


def _audit_artifacts(
    case_data: Dict[str, Any],
    input_dir: Optional[Path],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Inventory declared code/data/repo/license artifacts and verify presence on disk."""
    raw_artifacts = case_data.get("artifacts") or case_data.get("dependencies") or case_data.get("provenance") or []
    inventory: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []

    entries: List[Dict[str, Any]] = []
    if isinstance(raw_artifacts, dict):
        for k, v in raw_artifacts.items():
            if isinstance(v, dict):
                rec = dict(v)
                rec.setdefault("artifact_id", k)
                entries.append(rec)
            else:
                entries.append({"artifact_id": k, "kind": k, "path_or_ref": as_text(v)})
    elif isinstance(raw_artifacts, list):
        for idx, item in enumerate(raw_artifacts, start=1):
            if isinstance(item, dict):
                rec = dict(item)
                rec.setdefault("artifact_id", f"ART-{idx:02d}")
                entries.append(rec)

    for rec in entries:
        aid = as_text(rec.get("artifact_id") or rec.get("name")) or "artifact"
        kind = as_text(rec.get("kind") or rec.get("type")) or "other"
        local_path = as_text(rec.get("local_path") or rec.get("path"))
        declared_status = as_text(rec.get("status") or rec.get("availability"))
        source_ref = as_text(rec.get("source_ref") or rec.get("url") or rec.get("repo") or rec.get("commit") or rec.get("path_or_ref"))
        license_info = as_text(rec.get("license")) or "unspecified"

        resolved_file: Optional[Path] = None
        if local_path:
            p = Path(local_path)
            if not p.is_absolute() and input_dir is not None:
                p = input_dir / local_path
            if p.exists():
                resolved_file = p

        if declared_status in {"missing", "unavailable", "restricted", "not_provided"}:
            status = "missing"
        elif declared_status == "synthetic_proxy":
            status = "synthetic_proxy"
        elif resolved_file is not None:
            status = "present_verified"
        elif local_path:
            status = "missing"
        elif declared_status in {"present_verified", "available"}:
            status = "present_verified"
        else:
            status = "unverified_external"

        item_out = {
            "artifact_id": aid,
            "kind": kind,
            "source_ref": source_ref or local_path or "unspecified",
            "local_path": local_path or None,
            "license": license_info,
            "status": status,
            "sha256": sha256_file(resolved_file) if resolved_file and resolved_file.is_file() else None,
            "note": as_text(rec.get("note")),
        }
        inventory.append(item_out)
        if status == "missing":
            missing.append(item_out)

    # Also check candidates' declared script_path / dataset_path on disk
    candidates = case_data.get("candidates") or case_data.get("methods") or []
    cand_list = (
        list(candidates.values()) if isinstance(candidates, dict)
        else (candidates if isinstance(candidates, list) else [])
    )
    for idx, cand in enumerate(cand_list, start=1):
        if not isinstance(cand, dict):
            continue
        cid = as_text(cand.get("candidate_id") or cand.get("id") or cand.get("name")) or f"candidate_{idx}"
        for field_name, kind in (("script_path", "candidate_code"), ("dataset_path", "dataset")):
            rel = as_text(cand.get(field_name))
            if not rel:
                continue
            p = Path(rel)
            if not p.is_absolute() and input_dir is not None:
                p = input_dir / rel
            if not p.exists():
                miss_rec = {
                    "artifact_id": f"{cid}:{field_name}",
                    "kind": kind,
                    "source_ref": rel,
                    "local_path": rel,
                    "license": "unspecified",
                    "status": "missing",
                    "sha256": None,
                    "note": f"Declared {field_name} for candidate {cid!r} does not exist on disk.",
                }
                inventory.append(miss_rec)
                missing.append(miss_rec)

    return inventory, missing


def extract_claims_and_params(
    input_dir: Optional[Path] = None,
    case_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Extract normalized claim inventory, parameter provenance audit, and artifact status."""
    resolved_case = case_file or ((input_dir / "case.json") if input_dir else None)
    if resolved_case is None or not resolved_case.exists():
        return {
            "status": "error",
            "case_id": "unknown_case",
            "output_contract": {},
            "errors": [f"Missing case file: {resolved_case}"],
            "claims": [],
            "parameters": [],
            "parameter_conflicts": [],
            "artifact_inventory": [],
            "missing_artifacts": [],
        }

    case_data, err = read_json_file(resolved_case)
    if err or not isinstance(case_data, dict):
        return {
            "status": "error",
            "case_id": "unknown_case",
            "output_contract": {},
            "errors": [err or "case.json root must be a JSON object."],
            "claims": [],
            "parameters": [],
            "parameter_conflicts": [],
            "artifact_inventory": [],
            "missing_artifacts": [],
        }

    case_id, output_contract = resolve_case_contract(case_data)
    task_text = ""
    if input_dir and (input_dir / "task.md").exists():
        t_txt, _ = read_utf8_text(input_dir / "task.md")
        task_text = t_txt or ""

    trial_scope, scope_warning = _infer_trial_scope(case_data, task_text)
    claims, claim_notes = _normalize_claims(case_data)
    parameters, conflicts = _normalize_parameters(case_data)
    inventory, missing_artifacts = _audit_artifacts(case_data, input_dir)

    return {
        "status": "ok",
        "case_id": case_id,
        "title": as_text(case_data.get("title") or case_data.get("paper_title") or case_data.get("topic")),
        "paper_ref": as_text(case_data.get("paper_ref") or case_data.get("paper") or case_data.get("doi")),
        "output_contract": output_contract,
        "trial_scope": trial_scope,
        "synthetic_scope_warning": scope_warning,
        "claims_count": len(claims),
        "claims": claims,
        "claim_notes": claim_notes,
        "parameters_count": len(parameters),
        "parameters": parameters,
        "parameter_conflicts_count": len(conflicts),
        "parameter_conflicts": conflicts,
        "artifact_inventory": inventory,
        "missing_artifacts": missing_artifacts,
        "errors": [],
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract paper claims, parameter provenance, and artifacts.")
    parser.add_argument("--input-dir", default=None, help="Input directory containing case.json and task.md")
    parser.add_argument("--case-file", default=None, help="Optional explicit path to case JSON")
    parser.add_argument("--out", default=None, help="Optional path to write extracted claims JSON")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir) if args.input_dir else None
    case_file = Path(args.case_file) if args.case_file else None
    report = extract_claims_and_params(input_dir=input_dir, case_file=case_file)

    if args.out:
        write_json_file(Path(args.out), report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))

    return 1 if report["status"] == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
