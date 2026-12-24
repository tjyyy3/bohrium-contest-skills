#!/usr/bin/env python3
"""Multi-pass LaTeX build orchestrator with convergence checks and offline fallback.

Auto-selects TeX engine and bibliography processor, compiles in an isolated work
directory without mutating /input, monitors .aux/.toc/.bbl hash convergence,
parses compiler logs via log_diagnoser, optionally renders PNG previews when
pdftoppm or PyMuPDF is available, and emits a reproducible build_manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import env_probe  # noqa: E402
import latex_lint  # noqa: E402
import log_diagnoser  # noqa: E402


def _sha256_file(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _aux_fingerprint(work_dir: Path, stem: str) -> str:
    h = hashlib.sha256()
    for ext in (".aux", ".toc", ".lof", ".lot", ".bbl", ".bcf", ".out"):
        p = work_dir / f"{stem}{ext}"
        if p.exists():
            h.update(ext.encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()


def _run_step(cmd: list[str], cwd: Path, timeout: int) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        dt = round(time.monotonic() - t0, 3)
        return {
            "command": cmd,
            "exit_code": proc.returncode,
            "duration_s": dt,
            "timed_out": False,
            "stdout_tail": proc.stdout.splitlines()[-25:],
            "stderr_tail": proc.stderr.splitlines()[-15:],
        }
    except subprocess.TimeoutExpired:
        dt = round(time.monotonic() - t0, 3)
        return {
            "command": cmd,
            "exit_code": 124,
            "duration_s": dt,
            "timed_out": True,
            "stdout_tail": [],
            "stderr_tail": [f"Command timed out after {timeout}s"],
        }
    except FileNotFoundError as exc:
        return {
            "command": cmd,
            "exit_code": 127,
            "duration_s": 0.0,
            "timed_out": False,
            "stdout_tail": [],
            "stderr_tail": [str(exc)],
        }


def _count_pdf_pages(pdf_path: Path) -> tuple[int | None, str]:
    if not pdf_path.exists():
        return None, "missing"
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        rc, out, _ = env_probe._run_cmd([pdfinfo, str(pdf_path)], timeout=10)
        if rc == 0:
            m = re.search(r"^Pages:\s*(\d+)", out, re.MULTILINE)
            if m:
                return int(m.group(1)), "pdfinfo"
    try:
        import fitz  # type: ignore

        with fitz.open(str(pdf_path)) as doc:
            return len(doc), "pymupdf"
    except Exception:
        pass
    # Stdlib fallback heuristic on PDF page objects
    try:
        raw = pdf_path.read_bytes()
        count = len(re.findall(rb"/Type\s*/Page\b(?!s)", raw))
        return (count if count > 0 else None), "stdlib_pdf_heuristic"
    except Exception:
        return None, "unknown"


def render_pdf_previews(pdf_path: Path, preview_dir: Path, max_pages: int = 8, dpi: int = 144) -> dict[str, Any]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    if not pdf_path.exists():
        return {"status": "no_pdf", "renderer": None, "files": []}

    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        prefix = preview_dir / "page"
        cmd = [pdftoppm, "-png", "-r", str(dpi), "-f", "1", "-l", str(max_pages), str(pdf_path), str(prefix)]
        step = _run_step(cmd, cwd=preview_dir, timeout=60)
        files = sorted(str(p) for p in preview_dir.glob("page-*.png"))
        return {
            "status": "rendered" if step["exit_code"] == 0 and files else "render_failed",
            "renderer": "pdftoppm",
            "files": files,
            "exit_code": step["exit_code"],
        }

    try:
        import fitz  # type: ignore

        files = []
        zoom = dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)
        with fitz.open(str(pdf_path)) as doc:
            for idx in range(min(len(doc), max_pages)):
                pix = doc[idx].get_pixmap(matrix=mat)
                out_png = preview_dir / f"page-{idx + 1:02d}.png"
                pix.save(str(out_png))
                files.append(str(out_png))
        return {"status": "rendered", "renderer": "pymupdf", "files": files}
    except Exception:
        return {
            "status": "renderer_unavailable",
            "renderer": None,
            "files": [],
            "note": "Neither pdftoppm nor PyMuPDF (fitz) is installed in this environment.",
        }


def _copy_project_to_work(src_dir: Path, work_dir: Path) -> None:
    if src_dir.resolve() == work_dir.resolve():
        return
    work_dir.mkdir(parents=True, exist_ok=True)
    for item in src_dir.iterdir():
        if item.name in ("__pycache__", ".git", ".venv"):
            continue
        dest = work_dir / item.name
        if item.is_dir():
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)


def build_project(
    main_tex: Path,
    work_dir: Path | None = None,
    engine: str = "auto",
    bib_backend: str = "auto",
    max_passes: int = 4,
    timeout_per_pass: int = 90,
    halt_on_error: bool = False,
    dry_run: bool = False,
    render_previews_dir: Path | None = None,
    force_engine_unavailable: bool = False,
) -> dict[str, Any]:
    main_tex = main_tex.resolve()
    src_dir = main_tex.parent
    stem = main_tex.stem

    lint_info = latex_lint.lint_project(main_tex)
    env_info = env_probe.probe_environment(tex_file=main_tex)

    chosen_engine = lint_info["recommended_engine"] if engine == "auto" else engine
    chosen_bib = lint_info["bib_backend"] if bib_backend == "auto" else bib_backend

    # If xelatex recommended but missing while lualatex is available, note fallback
    engine_available = (
        False
        if force_engine_unavailable
        else bool(env_info["engines"].get(chosen_engine, {}).get("installed"))
    )
    if not engine_available and not force_engine_unavailable and engine == "auto":
        if chosen_engine == "xelatex" and env_info["engines"].get("lualatex", {}).get("installed"):
            chosen_engine = "lualatex"
            engine_available = True

    bib_available = (
        False
        if force_engine_unavailable
        else (chosen_bib == "none" or bool(env_info["engines"].get(chosen_bib, {}).get("installed")))
    )

    tex_flags = ["-interaction=nonstopmode", "-file-line-error"]
    if halt_on_error:
        tex_flags.append("-halt-on-error")

    planned_commands: list[list[str]] = [[chosen_engine, *tex_flags, main_tex.name]]
    if chosen_bib in ("bibtex", "biber"):
        planned_commands.append([chosen_bib, stem])
        planned_commands.append([chosen_engine, *tex_flags, main_tex.name])
    planned_commands.append([chosen_engine, *tex_flags, main_tex.name])

    reproduce_shell = " && ".join(" ".join(c) for c in planned_commands)

    if dry_run or not engine_available:
        status = "dry_run" if dry_run else "engine_unavailable"
        return {
            "schema_version": "1.0",
            "status": status,
            "compiled": False,
            "converged": False,
            "main_tex": str(main_tex),
            "engine": chosen_engine,
            "engine_version": env_info["engines"].get(chosen_engine, {}).get("version"),
            "bib_backend": chosen_bib,
            "bib_version": env_info["engines"].get(chosen_bib, {}).get("version") if chosen_bib != "none" else None,
            "passes": [],
            "planned_commands": planned_commands,
            "reproduce_command": reproduce_shell,
            "pdf_path": None,
            "pdf_sha256": None,
            "pdf_pages": None,
            "diagnostics": None,
            "bib_diagnostics": None,
            "preview": None,
            "environment_gaps": (
                env_info["environment_gaps"]
                + ([f"Requested TeX engine `{chosen_engine}` is not installed."] if not engine_available else [])
            ),
            "reproducibility_fingerprint": env_info["reproducibility_fingerprint"],
        }

    build_dir = (work_dir or src_dir).resolve()
    _copy_project_to_work(src_dir, build_dir)
    work_tex = build_dir / main_tex.name

    passes: list[dict[str, Any]] = []
    bib_ran = False
    bib_diag: dict[str, Any] | None = None
    last_diag: dict[str, Any] | None = None
    prev_fp: str | None = None
    converged = False
    gaps = list(env_info["environment_gaps"])

    for pass_idx in range(1, max_passes + 1):
        cmd = [chosen_engine, *tex_flags, work_tex.name]
        step = _run_step(cmd, cwd=build_dir, timeout=timeout_per_pass)
        log_path = build_dir / f"{stem}.log"
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else "\n".join(step["stdout_tail"])
        diag = log_diagnoser.parse_tex_log(log_text)
        fp = _aux_fingerprint(build_dir, stem)

        passes.append(
            {
                "pass": pass_idx,
                "tool": chosen_engine,
                "command": cmd,
                "exit_code": step["exit_code"],
                "duration_s": step["duration_s"],
                "timed_out": step["timed_out"],
                "aux_sha256": fp,
                "error_count": diag["error_count"],
                "root_cause_count": diag["root_cause_count"],
                "needs_rerun": diag["needs_rerun"],
                "rerun_reasons": diag["rerun_reasons"],
            }
        )
        last_diag = diag

        # Stop immediately if compilation failed with fatal errors or timed out
        if step["timed_out"] or diag["error_count"] > 0:
            break

        # Run bibliography processor after pass 1 if requested and aux/bcf exists
        if pass_idx == 1 and chosen_bib in ("bibtex", "biber") and not bib_ran:
            aux_path = build_dir / f"{stem}.aux"
            bcf_path = build_dir / f"{stem}.bcf"
            should_run_bib = (
                (chosen_bib == "biber" and bcf_path.exists())
                or (
                    chosen_bib == "bibtex"
                    and aux_path.exists()
                    and ("\\bibdata{" in aux_path.read_text(encoding="utf-8", errors="replace"))
                )
            )
            if should_run_bib:
                if not bib_available:
                    gaps.append(f"Required bibliography tool `{chosen_bib}` is not installed.")
                else:
                    bib_cmd = [chosen_bib, stem]
                    bstep = _run_step(bib_cmd, cwd=build_dir, timeout=timeout_per_pass)
                    blg_path = build_dir / f"{stem}.blg"
                    if blg_path.exists():
                        bib_diag = log_diagnoser.parse_bib_log(
                            blg_path.read_text(encoding="utf-8", errors="replace")
                        )
                    passes.append(
                        {
                            "pass": f"{pass_idx}b",
                            "tool": chosen_bib,
                            "command": bib_cmd,
                            "exit_code": bstep["exit_code"],
                            "duration_s": bstep["duration_s"],
                            "timed_out": bstep["timed_out"],
                            "bib_ok": bib_diag["bib_ok"] if bib_diag else (bstep["exit_code"] == 0),
                        }
                    )
                    bib_ran = True
                    prev_fp = None  # Force next TeX pass after bib generation
                    continue

        # Convergence criterion: zero errors, no rerun warning, and aux fingerprint stabilized (after pass >= 2 or no bib/refs needing rerun)
        if not diag["needs_rerun"] and (
            (pass_idx >= 2 and prev_fp == fp)
            or (pass_idx == 1 and chosen_bib == "none" and not diag["undefined_references"] and not diag["undefined_citations"])
        ):
            converged = True
            break

        prev_fp = fp

    pdf_path = build_dir / f"{stem}.pdf"
    pdf_exists = pdf_path.exists() and pdf_path.stat().st_size > 0
    pdf_pages, page_method = _count_pdf_pages(pdf_path) if pdf_exists else (None, "missing")
    compiled = bool(pdf_exists and last_diag and last_diag["error_count"] == 0)

    preview_info = None
    if render_previews_dir is not None and pdf_exists:
        preview_info = render_pdf_previews(pdf_path, render_previews_dir.resolve())

    if compiled and converged:
        status = "compiled_converged"
    elif compiled:
        status = "compiled_not_converged"
    else:
        status = "compile_failed"

    actual_commands = [p["command"] for p in passes]
    return {
        "schema_version": "1.0",
        "status": status,
        "compiled": compiled,
        "converged": converged,
        "main_tex": str(main_tex),
        "work_dir": str(build_dir),
        "engine": chosen_engine,
        "engine_version": env_info["engines"].get(chosen_engine, {}).get("version"),
        "bib_backend": chosen_bib,
        "bib_version": env_info["engines"].get(chosen_bib, {}).get("version") if chosen_bib != "none" else None,
        "passes": passes,
        "reproduce_command": " && ".join(" ".join(c) for c in actual_commands) if actual_commands else reproduce_shell,
        "pdf_path": str(pdf_path) if pdf_exists else None,
        "pdf_size_bytes": pdf_path.stat().st_size if pdf_exists else 0,
        "pdf_sha256": _sha256_file(pdf_path) if pdf_exists else None,
        "pdf_pages": pdf_pages,
        "pdf_page_count_method": page_method,
        "diagnostics": last_diag,
        "bib_diagnostics": bib_diag,
        "preview": preview_info,
        "environment_gaps": gaps,
        "reproducibility_fingerprint": env_info["reproducibility_fingerprint"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Multi-pass LaTeX build runner with convergence audit.")
    parser.add_argument("main_tex", type=Path, help="Path to main .tex file.")
    parser.add_argument("--work", type=Path, default=None, help="Isolated build working directory.")
    parser.add_argument("--engine", default="auto", choices=["auto", "pdflatex", "xelatex", "lualatex"])
    parser.add_argument("--bib", default="auto", choices=["auto", "bibtex", "biber", "none"])
    parser.add_argument("--max-passes", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--halt-on-error", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--render-previews", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=None, help="Path to write build_manifest.json.")
    args = parser.parse_args(argv)

    manifest = build_project(
        main_tex=args.main_tex,
        work_dir=args.work,
        engine=args.engine,
        bib_backend=args.bib,
        max_passes=args.max_passes,
        timeout_per_pass=args.timeout,
        halt_on_error=args.halt_on_error,
        dry_run=args.dry_run,
        render_previews_dir=args.render_previews,
    )
    rendered = json.dumps(manifest, indent=2, ensure_ascii=False)
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0 if manifest["compiled"] or manifest["status"] == "dry_run" else 1


if __name__ == "__main__":
    raise SystemExit(main())
