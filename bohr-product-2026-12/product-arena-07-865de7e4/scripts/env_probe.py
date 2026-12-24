#!/usr/bin/env python3
"""Environment probe for LaTeX authoring, compilation, and PDF inspection.

Detects available TeX engines, bibliography processors, PDF/preview utilities,
kpsewhich-resolved classes/packages, and font availability without failing when
tools are absent. Outputs reproducible environment metadata as JSON.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


TEX_ENGINES = [
    "pdflatex",
    "xelatex",
    "lualatex",
    "bibtex",
    "biber",
    "latexmk",
    "tectonic",
    "kpsewhich",
    "fc-list",
]

PDF_TOOLS = [
    "pdfinfo",
    "pdftoppm",
    "pdftotext",
    "mutool",
    "gs",
    "gswin64c",
]

STRIP_COMMENT_RE = re.compile(r"(?<!\\)%.*")
DOC_CLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}")
USE_PKG_RE = re.compile(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}")
FONT_CMD_RE = re.compile(
    r"\\(?:setmainfont|setsansfont|setmonofont|setCJKmainfont|setCJKsansfont|setCJKmonofont)"
    r"(?:\[[^\]]*\])?\{([^}]+)\}"
)


def _run_cmd(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except Exception as exc:  # pragma: no cover - defensive
        return 1, "", str(exc)


def _first_nonempty_line(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s:
            return s
    return ""


def probe_tool(name: str, version_flag: str = "--version") -> dict[str, Any]:
    path = shutil.which(name)
    if not path:
        return {"name": name, "installed": False, "path": None, "version": None}

    rc, out, err = _run_cmd([path, version_flag], timeout=10)
    version_line = _first_nonempty_line(out) or _first_nonempty_line(err)
    if not version_line and version_flag == "--version":
        rc2, out2, err2 = _run_cmd([path, "-v"], timeout=10)
        if rc2 == 0 or out2 or err2:
            version_line = _first_nonempty_line(out2) or _first_nonempty_line(err2)
    return {
        "name": name,
        "installed": True,
        "path": path,
        "version": version_line or f"exit_code={rc}",
    }


def probe_python_pdf_libs() -> dict[str, bool]:
    libs = {}
    for mod in ("fitz", "pypdf", "pdfplumber", "PIL"):
        try:
            __import__(mod)
            libs[mod] = True
        except Exception:
            libs[mod] = False
    return libs


def extract_tex_dependencies(tex_path: Path) -> dict[str, list[str]]:
    """Extract documentclass, packages, and explicit font names from a TeX file."""
    classes: list[str] = []
    packages: list[str] = []
    fonts: list[str] = []
    if not tex_path.exists():
        return {"classes": classes, "packages": packages, "fonts": fonts}

    text = tex_path.read_text(encoding="utf-8", errors="replace")
    cleaned_lines = [STRIP_COMMENT_RE.sub("", line) for line in text.splitlines()]
    cleaned = "\n".join(cleaned_lines)

    for m in DOC_CLASS_RE.finditer(cleaned):
        cls = m.group(1).strip()
        if cls and cls not in classes:
            classes.append(cls)

    for m in USE_PKG_RE.finditer(cleaned):
        for pkg in m.group(1).split(","):
            p = pkg.strip()
            if p and p not in packages:
                packages.append(p)

    for m in FONT_CMD_RE.finditer(cleaned):
        font_name = m.group(1).strip()
        if font_name and font_name not in fonts:
            fonts.append(font_name)

    return {"classes": classes, "packages": packages, "fonts": fonts}


def check_kpsewhich(
    items: list[str], suffix: str, local_dir: Path | None = None
) -> list[dict[str, Any]]:
    kpse = shutil.which("kpsewhich")
    results: list[dict[str, Any]] = []
    for item in items:
        filename = item if item.endswith(suffix) else f"{item}{suffix}"
        local_hit = None
        if local_dir and (local_dir / filename).exists():
            local_hit = str((local_dir / filename).resolve())

        if local_hit:
            results.append(
                {
                    "name": item,
                    "filename": filename,
                    "found": True,
                    "source": "local_project",
                    "resolved_path": local_hit,
                }
            )
            continue

        if not kpse:
            results.append(
                {
                    "name": item,
                    "filename": filename,
                    "found": None,
                    "source": "kpsewhich_unavailable",
                    "resolved_path": None,
                }
            )
            continue

        rc, out, _ = _run_cmd([kpse, filename], timeout=10)
        resolved = _first_nonempty_line(out)
        results.append(
            {
                "name": item,
                "filename": filename,
                "found": rc == 0 and bool(resolved),
                "source": "tex_tree" if (rc == 0 and resolved) else "missing",
                "resolved_path": resolved or None,
            }
        )
    return results


def check_fonts(fonts: list[str]) -> list[dict[str, Any]]:
    fc = shutil.which("fc-list")
    results: list[dict[str, Any]] = []
    if not fonts:
        return results
    if not fc:
        for font in fonts:
            results.append(
                {
                    "font": font,
                    "found": None,
                    "source": "fc-list_unavailable",
                    "matches": [],
                }
            )
        return results

    rc, out, _ = _run_cmd([fc, ":", "family"], timeout=15)
    families = [line.strip().lower() for line in out.splitlines() if line.strip()] if rc == 0 else []
    for font in fonts:
        needle = font.strip().lower()
        matches = sorted({fam for fam in families if needle in fam})[:5]
        results.append(
            {
                "font": font,
                "found": bool(matches),
                "source": "fc-list",
                "matches": matches,
            }
        )
    return results


def probe_environment(
    tex_file: Path | None = None,
    extra_packages: list[str] | None = None,
    extra_classes: list[str] | None = None,
    extra_fonts: list[str] | None = None,
) -> dict[str, Any]:
    engines = {name: probe_tool(name) for name in TEX_ENGINES}
    pdf_tools = {name: probe_tool(name) for name in PDF_TOOLS}
    python_pdf_libs = probe_python_pdf_libs()

    deps = {"classes": [], "packages": [], "fonts": []}
    local_dir: Path | None = None
    if tex_file is not None:
        local_dir = tex_file.parent
        deps = extract_tex_dependencies(tex_file)

    for c in extra_classes or []:
        if c not in deps["classes"]:
            deps["classes"].append(c)
    for p in extra_packages or []:
        if p not in deps["packages"]:
            deps["packages"].append(p)
    for f in extra_fonts or []:
        if f not in deps["fonts"]:
            deps["fonts"].append(f)

    class_checks = check_kpsewhich(deps["classes"], ".cls", local_dir=local_dir)
    package_checks = check_kpsewhich(deps["packages"], ".sty", local_dir=local_dir)
    font_checks = check_fonts(deps["fonts"])

    gaps: list[str] = []
    if not any(engines[e]["installed"] for e in ("pdflatex", "xelatex", "lualatex", "tectonic")):
        gaps.append("No LaTeX compiler engine installed (pdflatex/xelatex/lualatex/tectonic).")
    if not any(engines[b]["installed"] for b in ("bibtex", "biber")):
        gaps.append("No bibliography processor installed (bibtex/biber).")
    if not pdf_tools["pdftoppm"]["installed"] and not python_pdf_libs["fitz"]:
        gaps.append("No PDF-to-PNG preview renderer installed (pdftoppm or PyMuPDF/fitz).")

    for chk in class_checks:
        if chk["found"] is False:
            gaps.append(f"Missing document class: {chk['filename']}")
    for chk in package_checks:
        if chk["found"] is False:
            gaps.append(f"Missing LaTeX package: {chk['filename']}")
    for chk in font_checks:
        if chk["found"] is False:
            gaps.append(f"Font not detected by fc-list: {chk['font']}")

    fingerprint_src = json.dumps(
        {
            "os": platform.platform(),
            "python": sys.version.split()[0],
            "engines": {k: v["version"] for k, v in engines.items() if v["installed"]},
        },
        sort_keys=True,
    )
    fingerprint = hashlib.sha256(fingerprint_src.encode("utf-8")).hexdigest()[:16]

    return {
        "schema_version": "1.0",
        "system": {
            "os": platform.system(),
            "platform": platform.platform(),
            "python_version": sys.version.split()[0],
            "cwd": os.getcwd(),
        },
        "reproducibility_fingerprint": fingerprint,
        "engines": engines,
        "pdf_tools": pdf_tools,
        "python_pdf_libs": python_pdf_libs,
        "inspected_tex": str(tex_file) if tex_file else None,
        "class_checks": class_checks,
        "package_checks": package_checks,
        "font_checks": font_checks,
        "environment_gaps": gaps,
        "can_compile": any(
            engines[e]["installed"] for e in ("pdflatex", "xelatex", "lualatex", "tectonic")
        ),
        "can_render_png": bool(pdf_tools["pdftoppm"]["installed"] or python_pdf_libs["fitz"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Probe local LaTeX compilers, packages, fonts, and PDF tools."
    )
    parser.add_argument("--tex", type=Path, default=None, help="Optional main .tex file to inspect dependencies.")
    parser.add_argument("--pkg", action="append", default=[], help="Extra package name(s) to check via kpsewhich.")
    parser.add_argument("--cls", action="append", default=[], help="Extra class name(s) to check via kpsewhich.")
    parser.add_argument("--font", action="append", default=[], help="Extra font name(s) to check via fc-list.")
    parser.add_argument("--out", type=Path, default=None, help="Optional path to write JSON report.")
    args = parser.parse_args(argv)

    report = probe_environment(
        tex_file=args.tex,
        extra_packages=args.pkg,
        extra_classes=args.cls,
        extra_fonts=args.font,
    )
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
