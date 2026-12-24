#!/usr/bin/env python3
"""Capture actual runtime environment snapshot and audit against declared requirements."""

from __future__ import annotations

import argparse
import importlib.metadata as importlib_meta
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import as_text, read_json_file, sha256_file, write_json_file

DEFAULT_PROBE_PACKAGES: Tuple[str, ...] = (
    "numpy",
    "scipy",
    "pandas",
    "scikit-learn",
    "torch",
    "matplotlib",
    "statsmodels",
    "sympy",
    "jax",
)


def _probe_packages(extra_packages: List[str] | None = None) -> Dict[str, str]:
    """Query installed versions of scientific Python packages without importing heavy binaries."""
    names = list(DEFAULT_PROBE_PACKAGES)
    for pkg in extra_packages or []:
        clean = pkg.strip()
        if clean and clean not in names:
            names.append(clean)

    versions: Dict[str, str] = {}
    for pkg in names:
        try:
            versions[pkg] = importlib_meta.version(pkg)
        except importlib_meta.PackageNotFoundError:
            versions[pkg] = "not_installed"
        except Exception as exc:
            versions[pkg] = f"probe_error:{exc}"
    return versions


def _parse_version_tuple(ver: str) -> Tuple[int, ...]:
    """Extract leading integer version components for coarse comparison."""
    parts: List[int] = []
    for seg in ver.strip().lstrip("=<>~^!v").split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def audit_environment(
    input_dir: Optional[Path] = None,
    case_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Capture real local environment and compare with case-declared requirements."""
    case_data: Dict[str, Any] = {}
    errors: List[str] = []

    resolved_case = case_file or ((input_dir / "case.json") if input_dir else None)
    if resolved_case and resolved_case.exists():
        raw, err = read_json_file(resolved_case)
        if err:
            errors.append(err)
        elif isinstance(raw, dict):
            case_data = raw

    declared = (
        case_data.get("environment_requirements")
        or case_data.get("declared_environment")
        or case_data.get("environment")
        or {}
    )
    if not isinstance(declared, dict):
        declared = {}

    extra_pkgs: List[str] = []
    decl_pkgs = declared.get("packages") or declared.get("dependencies") or {}
    if isinstance(decl_pkgs, dict):
        extra_pkgs = [str(k) for k in decl_pkgs.keys()]
    elif isinstance(decl_pkgs, list):
        for item in decl_pkgs:
            if isinstance(item, str):
                name = item.split("==")[0].split(">=")[0].split("<=")[0].strip()
                extra_pkgs.append(name)

    packages = _probe_packages(extra_pkgs)

    file_hashes: Dict[str, Dict[str, Any]] = {}
    if input_dir and input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if p.is_file():
                rel = p.relative_to(input_dir).as_posix()
                file_hashes[rel] = {
                    "size_bytes": p.stat().st_size,
                    "sha256": sha256_file(p),
                }

    runtime_snapshot = {
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "os": platform.system(),
        "os_release": platform.release(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "packages": packages,
        "determinism_env_vars": {
            "PYTHONHASHSEED": os.environ.get("PYTHONHASHSEED", "unset"),
            "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "unset"),
            "MKL_NUM_THREADS": os.environ.get("MKL_NUM_THREADS", "unset"),
            "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS", "unset"),
            "CUBLAS_WORKSPACE_CONFIG": os.environ.get("CUBLAS_WORKSPACE_CONFIG", "unset"),
        },
        "default_encoding": sys.getdefaultencoding(),
        "filesystem_encoding": sys.getfilesystemencoding(),
    }

    mismatches: List[Dict[str, Any]] = []

    # Check declared Python version
    decl_py = as_text(declared.get("python") or declared.get("python_version"))
    if decl_py:
        obs_tup = _parse_version_tuple(runtime_snapshot["python_version"])
        exp_tup = _parse_version_tuple(decl_py)
        if exp_tup and obs_tup[:2] != exp_tup[:2]:
            mismatches.append(
                {
                    "component": "python_version",
                    "declared": decl_py,
                    "observed": runtime_snapshot["python_version"],
                    "severity": "warning",
                    "detail": "Python minor version differs from paper/repo declaration.",
                }
            )

    # Check declared packages
    if isinstance(decl_pkgs, dict):
        for pkg_name, req_ver in decl_pkgs.items():
            obs_ver = packages.get(pkg_name, "not_installed")
            req_str = as_text(req_ver)
            if obs_ver == "not_installed":
                mismatches.append(
                    {
                        "component": f"package:{pkg_name}",
                        "declared": req_str or "required",
                        "observed": "not_installed",
                        "severity": "blocker",
                        "detail": f"Declared dependency {pkg_name!r} is not installed in runtime environment.",
                    }
                )
            elif req_str and _parse_version_tuple(req_str) and _parse_version_tuple(obs_ver)[:2] != _parse_version_tuple(req_str)[:2]:
                mismatches.append(
                    {
                        "component": f"package:{pkg_name}",
                        "declared": req_str,
                        "observed": obs_ver,
                        "severity": "warning",
                        "detail": f"Package {pkg_name!r} version differs from declared {req_str!r}.",
                    }
                )
    elif isinstance(decl_pkgs, list):
        for item in decl_pkgs:
            item_str = as_text(item)
            if not item_str:
                continue
            pkg_name = item_str.split("==")[0].split(">=")[0].split("<=")[0].strip()
            obs_ver = packages.get(pkg_name, "not_installed")
            if obs_ver == "not_installed":
                mismatches.append(
                    {
                        "component": f"package:{pkg_name}",
                        "declared": item_str,
                        "observed": "not_installed",
                        "severity": "blocker",
                        "detail": f"Declared dependency {item_str!r} is missing.",
                    }
                )

    # Check declared hardware / GPU
    decl_hw = as_text(declared.get("hardware") or declared.get("device"))
    if decl_hw and ("gpu" in decl_hw.lower() or "cuda" in decl_hw.lower()):
        mismatches.append(
            {
                "component": "hardware_accelerator",
                "declared": decl_hw,
                "observed": f"CPU ({platform.machine()}, cpu_count={os.cpu_count()})",
                "severity": "warning",
                "detail": "Paper declares GPU/CUDA execution; local audit runs on CPU unless GPU runtime is explicitly verified.",
            }
        )

    # Check seed declaration
    decl_seed = declared.get("seed") if "seed" in declared else declared.get("random_seed")
    if decl_seed is None and declared:
        mismatches.append(
            {
                "component": "random_seed",
                "declared": "unspecified",
                "observed": "not_declared_in_environment_spec",
                "severity": "info",
                "detail": "Environment specification does not fix a global random seed.",
            }
        )

    has_blocker = any(m["severity"] == "blocker" for m in mismatches)
    return {
        "status": "error" if errors else ("mismatch_blocker" if has_blocker else "ok"),
        "declared_environment": declared,
        "runtime_snapshot": runtime_snapshot,
        "input_file_hashes": file_hashes,
        "mismatches": mismatches,
        "errors": errors,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capture environment snapshot and check reproducibility requirements.")
    parser.add_argument("--input-dir", default=None, help="Input directory for case.json and artifact hashing")
    parser.add_argument("--case-file", default=None, help="Optional explicit path to case JSON")
    parser.add_argument("--out", default=None, help="Optional path to write environment snapshot JSON")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir) if args.input_dir else None
    case_file = Path(args.case_file) if args.case_file else None
    report = audit_environment(input_dir=input_dir, case_file=case_file)

    if args.out:
        write_json_file(Path(args.out), report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))

    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
