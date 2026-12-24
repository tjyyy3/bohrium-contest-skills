#!/usr/bin/env python3
"""Validate challenge-c6011c12 runtime outputs and submission package hygiene.

Usage:
  python -B -X utf8 validate_output.py --dir OUT [--case case.json] [--compare-official fields.json]
  python -B -X utf8 validate_output.py --package PKG_DIR
"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from contract_utils import validate_contract_compliance  # noqa: E402
from style_drift import audit_series_consistency, audit_svg_file  # noqa: E402

TEXT_EXT = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py",
    ".sh", ".js", ".html", ".css", ".svg", "",
}
STATUSES = {"success", "partial", "unable", "input_error"}
MAX_PACKAGE_FILES = 48
MAX_SINGLE_FILE_BYTES = 500 * 1024
MAX_TOTAL_PACKAGE_BYTES = int(1.8 * 1024 * 1024)

SECRET_PATTERNS = [
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "OpenAI/DeepSeek-style API key"),
    (re.compile(r"\bghp_[A-Za-z0-9]{30,}\b"), "GitHub PAT"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "GitHub fine-grained PAT"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "Google API key"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "Private key block"),
    (re.compile(r"(?i)\b(?:api_key|secret_key|access_token|password)\s*[:=]\s*['\"][^'\"]{12,}['\"]"), "Hardcoded credential"),
]


def _validate_skill_frontmatter(skill_md_text):
    errors = []
    if not skill_md_text.startswith("---"):
        return ["SKILL.md missing YAML frontmatter opening ---"]
    parts = skill_md_text.split("---", 2)
    if len(parts) < 3:
        return ["SKILL.md missing YAML frontmatter closing ---"]
    fm = parts[1]
    if not re.search(r"(?m)^name\s*:\s*\S+", fm):
        errors.append("SKILL.md frontmatter missing name")
    if not re.search(r"(?m)^description\s*:\s*\S+", fm):
        errors.append("SKILL.md frontmatter missing description")
    return errors


def _validate_submission_md(sub_text):
    errors = []
    for heading in ("# 好任务", "# 好作品", "# 好效果"):
        if not re.search(rf"(?m)^{re.escape(heading)}\s*$", sub_text):
            errors.append(f"SUBMISSION.md missing exact heading: {heading}")
    return errors


def _validate_github_url(url_path):
    errors = []
    if not url_path.is_file():
        return ["GITHUB_URL.txt missing"]
    lines = [ln.strip() for ln in url_path.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
    if not lines:
        return ["GITHUB_URL.txt is empty"]
    first = lines[0]
    if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/.*)?", first):
        errors.append(f"GITHUB_URL.txt line 1 is not a valid public GitHub HTTPS URL: {first!r}")
    return errors


def check_package(pkg):
    pkg = Path(pkg)
    errors, warnings, files = [], [], []
    for p in sorted(pkg.rglob("*")):
        if p.is_symlink():
            errors.append(f"symlink not allowed: {p}")
            continue
        if p.is_dir() and p.name == "__pycache__":
            errors.append(f"__pycache__ directory not allowed: {p.relative_to(pkg).as_posix()}")
            continue
        if not p.is_file():
            continue
        rel = p.relative_to(pkg).as_posix()
        files.append((rel, p.stat().st_size, p.suffix.lower()))

    total = sum(s for _, s, _ in files)
    for rel, size, ext in files:
        if ext not in TEXT_EXT:
            errors.append(f"non-text extension in package: {rel} ({ext or 'no ext'})")
        if ext == "" and Path(rel).name.upper() != "LICENSE":
            errors.append(f"extensionless file other than LICENSE not allowed: {rel}")
        if size > MAX_SINGLE_FILE_BYTES:
            errors.append(f"file over 500KB: {rel} ({size} bytes)")
        if "__pycache__" in rel or rel.endswith(".pyc") or "/.git/" in f"/{rel}":
            errors.append(f"cache/git artefact in package: {rel}")
        full = pkg / rel
        raw = full.read_bytes()
        if b"\x00" in raw:
            errors.append(f"NUL byte (binary data) found in file: {rel}")
            continue
        try:
            text = raw.decode("utf-8-sig")
        except Exception as exc:
            errors.append(f"not valid UTF-8 text: {rel}: {exc}")
            continue
        for pat, desc in SECRET_PATTERNS:
            if pat.search(text):
                errors.append(f"potential secret ({desc}) found in {rel}")

    if len(files) > MAX_PACKAGE_FILES:
        errors.append(f"too many files: {len(files)} > {MAX_PACKAGE_FILES}")
    if total >= MAX_TOTAL_PACKAGE_BYTES:
        errors.append(f"total size >= 1.8MB limit: {total} bytes")

    skill_path = pkg / "SKILL.md"
    if not skill_path.is_file():
        errors.append("SKILL.md missing")
    else:
        errors.extend(_validate_skill_frontmatter(skill_path.read_text(encoding="utf-8-sig")))

    sub_path = pkg / "SUBMISSION.md"
    if not sub_path.is_file():
        errors.append("SUBMISSION.md missing")
    else:
        errors.extend(_validate_submission_md(sub_path.read_text(encoding="utf-8-sig")))

    errors.extend(_validate_github_url(pkg / "GITHUB_URL.txt"))

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "file_count": len(files),
        "total_bytes": total,
        "files": [f[0] for f in files],
    }


def validate_dir(d, case=None, official=None):
    d = Path(d)
    errors, warnings = [], []
    try:
        result = json.loads((d / "result.json").read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {"valid": False, "errors": [f"cannot read result.json: {exc}"], "warnings": []}

    if not result.get("case_id"):
        errors.append("case_id missing")
    if result.get("status") not in STATUSES:
        errors.append(f"invalid status: {result.get('status')!r}")

    style_doc = None
    style = {}
    try:
        style_doc = json.loads((d / "style.json").read_text(encoding="utf-8-sig"))
        style = style_doc.get("style") or {}
        for k in ("palette", "font_family", "font_size", "title_size", "stroke_width", "line_color", "background"):
            if k not in style:
                errors.append(f"style.json missing {k}")
    except Exception as exc:
        errors.append(f"cannot read style.json: {exc}")

    map_doc = {}
    try:
        map_doc = json.loads((d / "mapping.json").read_text(encoding="utf-8-sig"))
        if not isinstance(map_doc.get("asset_mapping"), list):
            errors.append("mapping.json asset_mapping must be a list")
    except Exception as exc:
        errors.append(f"cannot read mapping.json: {exc}")

    # Verify reusable manifest companions exist if declared
    for optional_rel in ("design_tokens.json", "series_style.css", "series_style.mplstyle", "asset_manifest.json"):
        if not (d / optional_rel).is_file():
            warnings.append(f"reusable companion file absent: {optional_rel}")

    figures = result.get("figures")
    if not isinstance(figures, list) or not figures:
        errors.append("result.figures missing or empty")
        figures = []

    fig_audits = []
    mapping = map_doc.get("asset_mapping") or []
    for f in figures:
        if not isinstance(f, dict):
            errors.append("figure entry must be an object")
            continue
        mode = f.get("mode", "svg")
        svg_rel = f.get("svg")
        if mode == "raster_image_only" and not svg_rel:
            warnings.append(f"figure {f.get('figure_id')} is raster_image_only (no editable SVG)")
            continue
        if not svg_rel:
            errors.append(f"figure entry {f.get('figure_id')} missing svg path")
            continue
        svg = d / svg_rel
        if not svg.is_file():
            errors.append(f"missing svg: {svg_rel}")
            continue
        exp_nodes = f.get("node_count") if isinstance(f.get("node_count"), int) and f.get("node_count") > 0 else None
        exp_labels = f.get("labels") if f.get("labels") else None
        audit = audit_svg_file(svg, style, expected_nodes=exp_nodes, expected_labels=exp_labels, mapping=mapping)
        fig_audits.append(audit)
        for iss in audit.get("issues") or []:
            errors.append(f"{svg_rel}: {iss.get('kind')} ({iss})")
        if f.get("png"):
            if not (d / f["png"]).is_file():
                errors.append(f"declared png missing: {f['png']}")
        elif f.get("required") and "png" in f.get("required"):
            warnings.append(f"required png absent for {f.get('figure_id')} (reported as limitation)")

    scales_by_figure = {}
    if case:
        try:
            spec = json.loads(Path(case).read_text(encoding="utf-8-sig"))
        except Exception as exc:
            errors.append(f"cannot read case: {exc}")
            spec = {}
        for idx, fig in enumerate(spec.get("figures") or spec.get("figure_specs") or []):
            if isinstance(fig, dict) and isinstance(fig.get("scales"), list):
                fid = str(fig.get("figure_id") or fig.get("id") or f"figure-{idx + 1}")
                scales_by_figure[fid] = fig["scales"]

        declared = []
        assets = spec.get("assets") or []
        if isinstance(assets, list):
            declared = [
                a.get("asset_id") or a.get("id") or a.get("name") if isinstance(a, dict) else str(a)
                for a in assets
            ]
        elif isinstance(assets, dict):
            declared = list(assets.keys())
        mapped = {m.get("asset_id") for m in mapping if isinstance(m, dict)}
        gaps = {g.get("asset_id") for g in (map_doc.get("gaps") or []) if isinstance(g, dict)}
        for aid in declared:
            if aid and aid not in mapped:
                if aid in gaps and result.get("status") in ("partial", "unable"):
                    warnings.append(f"declared asset honestly recorded in mapping gaps: {aid}")
                else:
                    errors.append(f"declared asset has no mapping and no honest gap/partial status: {aid}")

        contract = spec.get("output_contract") if isinstance(spec, dict) else None
        if contract:
            crep = validate_contract_compliance(result, contract, allow_honest_partial_null=True)
            errors.extend(crep["errors"])
            warnings.extend(crep["warnings"])

    series_rep = audit_series_consistency(fig_audits, style, scales_by_figure=scales_by_figure)
    for se in series_rep.get("errors") or []:
        errors.append(f"series_consistency: {se.get('kind')} ({se})")
    for sw in series_rep.get("warnings") or []:
        warnings.append(f"series_consistency: {sw.get('kind')}")

    if official:
        try:
            off = json.loads(Path(official).read_text(encoding="utf-8-sig"))
            if isinstance(off, dict):
                for k in off:
                    if k not in result:
                        errors.append(f"official output field missing in result: {k}")
        except Exception as exc:
            errors.append(f"cannot read official fields: {exc}")

    return {"valid": not errors, "errors": errors, "warnings": warnings}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--case")
    ap.add_argument("--compare-official")
    ap.add_argument("--package")
    args = ap.parse_args(argv)
    if args.package:
        rep = check_package(args.package)
    elif args.dir:
        rep = validate_dir(args.dir, args.case, args.compare_official)
    else:
        ap.error("need --dir or --package")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
