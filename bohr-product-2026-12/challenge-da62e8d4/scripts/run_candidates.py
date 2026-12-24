#!/usr/bin/env python3
"""Safely execute candidate numerical methods and perform bounded sanity/ablation checks."""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    as_text,
    check_finite,
    read_json_file,
    safe_float,
    sha256_file,
    write_json_file,
)


def _discover_candidates(case_data: Dict[str, Any], input_dir: Optional[Path]) -> List[Dict[str, Any]]:
    """Normalize candidate method definitions from case.json or fallback .py discovery."""
    raw = case_data.get("candidates") or case_data.get("methods") or case_data.get("candidate_methods")
    normalized: List[Dict[str, Any]] = []

    if isinstance(raw, list):
        for idx, item in enumerate(raw, start=1):
            if isinstance(item, dict):
                rec = dict(item)
                rec.setdefault("candidate_id", as_text(rec.get("id") or rec.get("name")) or f"candidate_{idx}")
                normalized.append(rec)
    elif isinstance(raw, dict):
        for cid, item in raw.items():
            if isinstance(item, dict):
                rec = dict(item)
                rec.setdefault("candidate_id", str(cid))
                normalized.append(rec)

    if not normalized and input_dir and input_dir.exists():
        py_files = sorted(
            p for p in input_dir.rglob("*.py")
            if p.name != "__init__.py" and not p.name.startswith("test_")
        )
        for idx, p in enumerate(py_files, start=1):
            normalized.append(
                {
                    "candidate_id": p.stem or f"candidate_{idx}",
                    "label": p.stem,
                    "script_path": p.relative_to(input_dir).as_posix(),
                    "params": {},
                    "source_origin": "discovered_input_script",
                }
            )
    return normalized


def _parse_metrics_from_output(stdout_text: str, out_json_path: Optional[Path]) -> Tuple[Dict[str, float], Optional[str]]:
    """Parse finite numeric metrics from JSON output file, stdout JSON, or key=value lines."""
    if out_json_path and out_json_path.exists():
        obj, err = read_json_file(out_json_path)
        if err:
            return {}, err
        if isinstance(obj, dict):
            source_map = obj.get("metrics") if isinstance(obj.get("metrics"), dict) else obj
            metrics = {
                str(k): fval
                for k, v in source_map.items()
                if (fval := safe_float(v)) is not None
            }
            if metrics:
                return metrics, None

    # Try parsing stdout as JSON (either full stdout or last {...} JSON block)
    stripped = stdout_text.strip()
    if stripped:
        try:
            obj = json.loads(stripped)
            if check_finite(obj):
                return {}, "Non-finite float detected in candidate stdout JSON."
            if isinstance(obj, dict):
                source_map = obj.get("metrics") if isinstance(obj.get("metrics"), dict) else obj
                metrics = {
                    str(k): fval
                    for k, v in source_map.items()
                    if (fval := safe_float(v)) is not None
                }
                if metrics:
                    return metrics, None
        except json.JSONDecodeError:
            # Try scanning lines from bottom for single-line JSON object
            for line in reversed(stripped.splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        obj = json.loads(line)
                        if check_finite(obj):
                            return {}, "Non-finite float detected in candidate stdout JSON line."
                        if isinstance(obj, dict):
                            source_map = obj.get("metrics") if isinstance(obj.get("metrics"), dict) else obj
                            metrics = {
                                str(k): fval
                                for k, v in source_map.items()
                                if (fval := safe_float(v)) is not None
                            }
                            if metrics:
                                return metrics, None
                    except json.JSONDecodeError:
                        continue

    # Fallback: key=value or key: value numeric lines
    fallback_metrics: Dict[str, float] = {}
    for line in stdout_text.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.\-]+)\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|nan|inf|-inf)\s*$", line, re.IGNORECASE)
        if m:
            k, raw_v = m.group(1), m.group(2)
            fval = safe_float(raw_v)
            if fval is None:
                return {}, f"Non-finite metric value {raw_v!r} reported for {k!r}."
            fallback_metrics[k] = fval
    if fallback_metrics:
        return fallback_metrics, None

    return {}, "Candidate completed without parseable numeric metrics."


def _execute_single_candidate(
    cand: Dict[str, Any],
    input_dir: Optional[Path],
    timeout_sec: int,
    seed_override: Optional[int] = None,
) -> Dict[str, Any]:
    """Run one candidate numerical method script or record pre-declared missing/precomputed state."""
    cid = as_text(cand.get("candidate_id") or cand.get("id") or cand.get("name")) or "candidate"
    label = as_text(cand.get("label") or cand.get("name")) or cid
    source_origin = as_text(cand.get("source_origin") or cand.get("origin")) or "unspecified"
    params = cand.get("params") if isinstance(cand.get("params"), dict) else {}
    seed = seed_override if seed_override is not None else cand.get("seed")

    # Check if candidate explicitly declares missing code or missing dataset
    if cand.get("status") in {"missing", "missing_code", "missing_data", "unavailable"}:
        return {
            "candidate_id": cid,
            "label": label,
            "source_origin": source_origin,
            "run_status": "missing_artifact",
            "exit_code": None,
            "elapsed_sec": 0.0,
            "seed": seed,
            "effective_params": params,
            "script_sha256": None,
            "command": [],
            "metrics": {},
            "failure_reason": as_text(cand.get("reason") or cand.get("note")) or "Declared missing or unavailable.",
        }

    # Check declared dataset path if specified
    dataset_rel = as_text(cand.get("dataset_path"))
    dataset_path: Optional[Path] = None
    if dataset_rel:
        dp = Path(dataset_rel)
        if not dp.is_absolute() and input_dir is not None:
            dp = input_dir / dataset_rel
        if not dp.exists():
            return {
                "candidate_id": cid,
                "label": label,
                "source_origin": source_origin,
                "run_status": "missing_artifact",
                "exit_code": None,
                "elapsed_sec": 0.0,
                "seed": seed,
                "effective_params": params,
                "script_sha256": None,
                "command": [],
                "metrics": {},
                "failure_reason": f"Required dataset missing: {dataset_rel}",
            }
        dataset_path = dp

    script_rel = as_text(cand.get("script_path") or cand.get("entrypoint"))
    if not script_rel:
        # Support static pre-observed metrics ONLY if explicitly marked as observed_metrics
        pre = cand.get("observed_metrics")
        if isinstance(pre, dict) and pre:
            if check_finite(pre):
                return {
                    "candidate_id": cid,
                    "label": label,
                    "source_origin": source_origin,
                    "run_status": "non_finite_output",
                    "exit_code": None,
                    "elapsed_sec": 0.0,
                    "seed": seed,
                    "effective_params": params,
                    "script_sha256": None,
                    "command": [],
                    "metrics": {},
                    "failure_reason": "Pre-observed metrics contain NaN/Inf.",
                }
            clean_pre = {str(k): fv for k, v in pre.items() if (fv := safe_float(v)) is not None}
            return {
                "candidate_id": cid,
                "label": label,
                "source_origin": source_origin,
                "run_status": "pre_observed",
                "exit_code": 0,
                "elapsed_sec": 0.0,
                "seed": seed,
                "effective_params": params,
                "script_sha256": None,
                "command": [],
                "metrics": clean_pre,
                "failure_reason": "",
            }
        return {
            "candidate_id": cid,
            "label": label,
            "source_origin": source_origin,
            "run_status": "missing_artifact",
            "exit_code": None,
            "elapsed_sec": 0.0,
            "seed": seed,
            "effective_params": params,
            "script_sha256": None,
            "command": [],
            "metrics": {},
            "failure_reason": "No executable script_path or entrypoint provided.",
        }

    script_path = Path(script_rel)
    if not script_path.is_absolute() and input_dir is not None:
        script_path = input_dir / script_rel
    if not script_path.exists():
        return {
            "candidate_id": cid,
            "label": label,
            "source_origin": source_origin,
            "run_status": "missing_artifact",
            "exit_code": None,
            "elapsed_sec": 0.0,
            "seed": seed,
            "effective_params": params,
            "script_sha256": None,
            "command": [],
            "metrics": {},
            "failure_reason": f"Candidate script not found on disk: {script_rel}",
        }

    script_hash = sha256_file(script_path)
    with tempfile.TemporaryDirectory(prefix="repro_run_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        out_json = tmp_path / "candidate_metrics.json"
        cmd: List[str] = [sys.executable, "-B", "-X", "utf8", str(script_path)]

        extra_args = cand.get("args")
        if isinstance(extra_args, list):
            cmd.extend(str(a) for a in extra_args)
        if cand.get("pass_seed_flag") and seed is not None:
            cmd.extend(["--seed", str(seed)])
        if cand.get("pass_out_flag"):
            cmd.extend(["--out", str(out_json)])
        if dataset_path is not None and cand.get("pass_data_flag"):
            cmd.extend(["--data", str(dataset_path)])
        if cand.get("pass_params_json") and params:
            params_file = tmp_path / "params.json"
            write_json_file(params_file, params)
            cmd.extend(["--params-file", str(params_file)])

        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(input_dir if input_dir and input_dir.exists() else script_path.parent),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                check=False,
            )
            elapsed = round(time.perf_counter() - t0, 4)
        except subprocess.TimeoutExpired:
            return {
                "candidate_id": cid,
                "label": label,
                "source_origin": source_origin,
                "run_status": "timeout",
                "exit_code": None,
                "elapsed_sec": round(time.perf_counter() - t0, 4),
                "seed": seed,
                "effective_params": params,
                "script_sha256": script_hash,
                "command": cmd,
                "metrics": {},
                "failure_reason": f"Candidate timed out after {timeout_sec}s.",
            }
        except OSError as exc:
            return {
                "candidate_id": cid,
                "label": label,
                "source_origin": source_origin,
                "run_status": "failed_execution",
                "exit_code": None,
                "elapsed_sec": round(time.perf_counter() - t0, 4),
                "seed": seed,
                "effective_params": params,
                "script_sha256": script_hash,
                "command": cmd,
                "metrics": {},
                "failure_reason": f"OS error launching candidate: {exc}",
            }

        if proc.returncode != 0:
            return {
                "candidate_id": cid,
                "label": label,
                "source_origin": source_origin,
                "run_status": "failed_execution",
                "exit_code": proc.returncode,
                "elapsed_sec": elapsed,
                "seed": seed,
                "effective_params": params,
                "script_sha256": script_hash,
                "command": cmd,
                "metrics": {},
                "stdout_excerpt": proc.stdout[-800:],
                "stderr_excerpt": proc.stderr[-800:],
                "failure_reason": f"Candidate exited with non-zero code {proc.returncode}.",
            }

        metrics, parse_err = _parse_metrics_from_output(proc.stdout, out_json)
        if parse_err:
            status = "non_finite_output" if "Non-finite" in parse_err else "unparseable_output"
            return {
                "candidate_id": cid,
                "label": label,
                "source_origin": source_origin,
                "run_status": status,
                "exit_code": proc.returncode,
                "elapsed_sec": elapsed,
                "seed": seed,
                "effective_params": params,
                "script_sha256": script_hash,
                "command": cmd,
                "metrics": {},
                "stdout_excerpt": proc.stdout[-800:],
                "stderr_excerpt": proc.stderr[-800:],
                "failure_reason": parse_err,
            }

        return {
            "candidate_id": cid,
            "label": label,
            "source_origin": source_origin,
            "run_status": "success",
            "exit_code": proc.returncode,
            "elapsed_sec": elapsed,
            "seed": seed,
            "effective_params": params,
            "script_sha256": script_hash,
            "command": cmd,
            "metrics": metrics,
            "stdout_excerpt": proc.stdout[-600:],
            "stderr_excerpt": proc.stderr[-400:],
            "failure_reason": "",
        }


def _run_ablation_and_sanity(
    candidates: List[Dict[str, Any]],
    runs: List[Dict[str, Any]],
    input_dir: Optional[Path],
    timeout_sec: int,
) -> List[Dict[str, Any]]:
    """Run lightweight repeatability & parameter-diff sanity checks on runnable candidates."""
    checks: List[Dict[str, Any]] = []

    # 1. Parameter difference summary across first two candidates
    if len(runs) >= 2:
        r0, r1 = runs[0], runs[1]
        p0 = r0.get("effective_params") or {}
        p1 = r1.get("effective_params") or {}
        all_keys = sorted(set(p0.keys()) | set(p1.keys()))
        diffs = {}
        for k in all_keys:
            if p0.get(k) != p1.get(k):
                diffs[k] = {r0["candidate_id"]: p0.get(k), r1["candidate_id"]: p1.get(k)}
        checks.append(
            {
                "check_id": "SANITY-PARAM-DIFF",
                "kind": "candidate_parameter_diff",
                "status": "diff_found" if diffs else "identical_params",
                "detail": diffs if diffs else "Both candidates declare identical parameter values.",
            }
        )

    # 2. Determinism / seed repeatability check for runnable candidates
    for cand, run in zip(candidates, runs):
        if run.get("run_status") != "success":
            continue
        if not cand.get("script_path") and not cand.get("entrypoint"):
            continue
        repeat = _execute_single_candidate(cand, input_dir=input_dir, timeout_sec=timeout_sec)
        if repeat.get("run_status") == "success":
            shared = sorted(set(run["metrics"].keys()) & set(repeat["metrics"].keys()))
            max_delta = max(
                (abs(run["metrics"][k] - repeat["metrics"][k]) for k in shared),
                default=0.0,
            )
            deterministic = max_delta <= 1e-12
            checks.append(
                {
                    "check_id": f"SANITY-REPEAT-{run['candidate_id']}",
                    "kind": "same_seed_determinism",
                    "candidate_id": run["candidate_id"],
                    "status": "deterministic" if deterministic else "nondeterministic",
                    "max_repeat_abs_delta": max_delta,
                }
            )

        # Alternate seed sensitivity probe if candidate explicitly accepts --seed
        if cand.get("pass_seed_flag") and cand.get("seed") is not None:
            alt_seed = int(cand["seed"]) + 101
            alt_run = _execute_single_candidate(
                cand, input_dir=input_dir, timeout_sec=timeout_sec, seed_override=alt_seed
            )
            if alt_run.get("run_status") == "success":
                shared = sorted(set(run["metrics"].keys()) & set(alt_run["metrics"].keys()))
                deltas = {
                    k: round(abs(run["metrics"][k] - alt_run["metrics"][k]), 8)
                    for k in shared
                }
                checks.append(
                    {
                        "check_id": f"ABLATION-SEED-{run['candidate_id']}",
                        "kind": "alternate_seed_sensitivity",
                        "candidate_id": run["candidate_id"],
                        "base_seed": cand["seed"],
                        "alt_seed": alt_seed,
                        "status": "completed",
                        "abs_deltas": deltas,
                    }
                )

    return checks


def execute_candidates(
    input_dir: Optional[Path] = None,
    case_file: Optional[Path] = None,
    timeout_sec: int = 30,
    run_sanity: bool = True,
) -> Dict[str, Any]:
    """Execute all candidate numerical methods in case and run sanity/ablation checks."""
    resolved_case = case_file or ((input_dir / "case.json") if input_dir else None)
    if resolved_case is None or not resolved_case.exists():
        return {
            "status": "error",
            "case_id": "unknown_case",
            "candidate_runs": [],
            "ablation_and_sanity_checks": [],
            "errors": [f"Missing case file: {resolved_case}"],
        }

    case_data, err = read_json_file(resolved_case)
    if err or not isinstance(case_data, dict):
        return {
            "status": "error",
            "case_id": "unknown_case",
            "candidate_runs": [],
            "ablation_and_sanity_checks": [],
            "errors": [err or "case.json root must be a JSON object."],
        }

    case_id = as_text(case_data.get("case_id") or case_data.get("id")) or "unknown_case"
    candidates = _discover_candidates(case_data, input_dir)
    runs = [_execute_single_candidate(c, input_dir=input_dir, timeout_sec=timeout_sec) for c in candidates]
    sanity = _run_ablation_and_sanity(candidates, runs, input_dir=input_dir, timeout_sec=timeout_sec) if run_sanity else []

    return {
        "status": "ok",
        "case_id": case_id,
        "candidates_count": len(runs),
        "candidate_runs": runs,
        "ablation_and_sanity_checks": sanity,
        "errors": [],
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Execute candidate numerical methods and sanity checks.")
    parser.add_argument("--input-dir", default=None, help="Input directory containing case.json and scripts")
    parser.add_argument("--case-file", default=None, help="Optional explicit path to case JSON")
    parser.add_argument("--timeout", type=int, default=30, help="Per-candidate execution timeout in seconds")
    parser.add_argument("--no-sanity", action="store_true", help="Skip repeatability and ablation checks")
    parser.add_argument("--out", default=None, help="Optional path to write candidate runs JSON")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir) if args.input_dir else None
    case_file = Path(args.case_file) if args.case_file else None
    report = execute_candidates(
        input_dir=input_dir,
        case_file=case_file,
        timeout_sec=args.timeout,
        run_sanity=not args.no_sanity,
    )

    if args.out:
        write_json_file(Path(args.out), report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))

    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
