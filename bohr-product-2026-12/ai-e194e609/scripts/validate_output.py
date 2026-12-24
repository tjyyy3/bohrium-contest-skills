"""Strict contract validator for result.json deliverables and Skill package hygiene."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    extract_citations,
    extract_numbers,
    load_json_utf8,
    load_rules,
    read_text_utf8,
)

ALLOWED_STATUSES = {"success", "partial", "unable_to_determine", "failed"}
ALLOWED_ACTIONS = {"rewritten", "preserved_verbatim", "skipped_missing"}
ALLOWED_REVIEW_STATUSES = {"verified", "needs_review", "failed"}
REQUIRED_CHECKLIST_BOOLS = (
    "research_status_preserved",
    "numbers_and_units_preserved",
    "citations_and_attribution_preserved",
    "conditions_negations_exceptions_preserved",
    "claim_strength_and_causality_preserved",
    "terminology_and_direction_preserved",
    "scope_and_locks_respected",
)

ALLOWED_TEXT_EXTENSIONS = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".csv",
    ".tex",
    ".py",
    ".sh",
    ".js",
    ".html",
    ".css",
    ".svg",
}
FORBIDDEN_EXTENSIONS = {".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".pyc", ".pyo", ".exe", ".dll", ".so", ".bin"}
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(?:api_key|secret_key|password|token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}['\"]"),
]


def validate_result(
    data: Any,
    expected_case_id: str | None = None,
    expected_targets: list[str] | None = None,
    rules_path: Path | None = None,
) -> tuple[list[str], list[str]]:
    """Validate result.json structure, anchor integrity, and status honesty."""
    errors: list[str] = []
    warnings: list[str] = []
    rules = load_rules(rules_path)
    placeholder_pats = [re.compile(p, re.IGNORECASE) for p in rules.get("placeholder_patterns", [])]

    if not isinstance(data, dict):
        return ["Top-level result must be a JSON object."], []

    for key in ("case_id", "result", "evidence", "status", "uncertainties"):
        if key not in data:
            errors.append(f"Missing required outer field: '{key}'.")

    if errors:
        return errors, warnings

    case_id = data["case_id"]
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("'case_id' must be a non-empty string.")
    elif expected_case_id and case_id != expected_case_id:
        errors.append(f"'case_id' mismatch: expected '{expected_case_id}', got '{case_id}'.")

    status = data["status"]
    if status not in ALLOWED_STATUSES:
        errors.append(f"Invalid 'status' '{status}'; expected one of {sorted(ALLOWED_STATUSES)}.")

    if not isinstance(data["uncertainties"], list) or not all(isinstance(u, str) for u in data["uncertainties"]):
        errors.append("'uncertainties' must be a list of strings.")

    if not isinstance(data["evidence"], dict):
        errors.append("'evidence' must be a JSON object.")

    result_obj = data["result"]
    if not isinstance(result_obj, dict):
        errors.append("'result' must be a JSON object.")
        return errors, warnings

    if result_obj.get("case_id") != case_id:
        errors.append("'result.case_id' must match top-level 'case_id'.")

    passages = result_obj.get("passages")
    if not isinstance(passages, list):
        errors.append("'result.passages' must be a list.")
        return errors, warnings

    if status == "success" and len(passages) == 0:
        errors.append("Cannot report status='success' when 'result.passages' is empty.")

    seen_ids: list[str] = []
    n_verified = 0
    n_review = 0
    n_failed = 0
    any_critical = False

    for idx, p in enumerate(passages, start=1):
        if not isinstance(p, dict):
            errors.append(f"Passage #{idx} must be a JSON object.")
            continue
        tid = p.get("target_id")
        if not isinstance(tid, str) or not re.fullmatch(r"E\d{2}", tid):
            errors.append(f"Passage #{idx} has invalid target_id '{tid}' (expected e.g. 'E01').")
            continue
        if tid in seen_ids:
            errors.append(f"Duplicate target_id '{tid}' in 'result.passages'.")
        seen_ids.append(tid)

        orig = p.get("original_text")
        repl = p.get("replacement_text")
        action = p.get("action")
        if not isinstance(orig, str) or not orig.strip():
            errors.append(f"{tid}: 'original_text' must be a non-empty string.")
        if not isinstance(repl, str):
            errors.append(f"{tid}: 'replacement_text' must be a string.")
            continue
        if action not in ALLOWED_ACTIONS:
            errors.append(f"{tid}: invalid action '{action}' (allowed: {sorted(ALLOWED_ACTIONS)}).")

        if action != "skipped_missing" and not repl.strip():
            errors.append(f"{tid}: 'replacement_text' cannot be empty when action='{action}'.")
        if action == "preserved_verbatim" and isinstance(orig, str) and repl.strip() != orig.strip():
            errors.append(f"{tid}: action='preserved_verbatim' requires replacement_text == original_text.")

        for pat in placeholder_pats:
            if pat.search(repl):
                errors.append(f"{tid}: placeholder token matched in replacement_text ({pat.pattern}).")

        # Independent cross-check of numeric & citation anchors to prevent forged checklists.
        if isinstance(orig, str) and orig.strip() and repl.strip():
            if Counter(extract_numbers(orig)) != Counter(extract_numbers(repl)):
                if status == "success":
                    errors.append(f"{tid}: numeric tokens differ between original and replacement; status cannot be 'success'.")
                else:
                    warnings.append(f"{tid}: numeric tokens differ between original and replacement.")
            if Counter(extract_citations(orig)) != Counter(extract_citations(repl)):
                if status == "success":
                    errors.append(f"{tid}: citation tokens differ between original and replacement; status cannot be 'success'.")
                else:
                    warnings.append(f"{tid}: citation tokens differ between original and replacement.")

        chk = p.get("fidelity_checklist")
        if not isinstance(chk, dict):
            errors.append(f"{tid}: missing 'fidelity_checklist' object.")
            continue

        for bkey in REQUIRED_CHECKLIST_BOOLS:
            if not isinstance(chk.get(bkey), bool):
                errors.append(f"{tid}: fidelity_checklist.{bkey} must be a boolean.")

        rev_status = chk.get("review_status")
        if rev_status not in ALLOWED_REVIEW_STATUSES:
            errors.append(f"{tid}: invalid review_status '{rev_status}'.")
        elif rev_status == "verified":
            n_verified += 1
        elif rev_status == "needs_review":
            n_review += 1
        else:
            n_failed += 1

        flags = chk.get("audit_flags")
        if not isinstance(flags, list):
            errors.append(f"{tid}: fidelity_checklist.audit_flags must be a list.")
        else:
            for fl in flags:
                if isinstance(fl, dict) and fl.get("severity") == "critical":
                    any_critical = True

    if expected_targets:
        missing = [t for t in expected_targets if t not in seen_ids]
        if missing and status == "success":
            errors.append(f"Missing expected targets {missing}; status cannot be 'success'.")

    scope_comp = result_obj.get("scope_compliance")
    if not isinstance(scope_comp, dict):
        errors.append("'result.scope_compliance' must be an object.")
    elif scope_comp.get("all_locked_unchanged") is False and status == "success":
        errors.append("Cannot report status='success' when 'scope_compliance.all_locked_unchanged' is False.")

    summary = result_obj.get("summary")
    if not isinstance(summary, dict):
        errors.append("'result.summary' must be an object.")
    else:
        if summary.get("total_targets") != len(passages):
            errors.append("'result.summary.total_targets' does not match len(passages).")
        if summary.get("verified") != n_verified or summary.get("needs_review") != n_review or summary.get("failed") != n_failed:
            errors.append("'result.summary' status counts do not match passage review_status totals.")

    if status == "success" and (any_critical or n_failed > 0 or n_review > 0):
        errors.append("Cannot report status='success' when critical flags, failed passages, or needs_review passages exist.")

    return errors, warnings


def validate_package(package_dir: Path) -> tuple[list[str], list[str], dict[str, Any]]:
    """Verify Skill package meets UTF-8, text-only, size, count, frontmatter, and SUBMISSION.md rules."""
    errors: list[str] = []
    warnings: list[str] = []
    if not package_dir.is_dir():
        return [f"Package directory does not exist: {package_dir}"], [], {}

    files: list[Path] = []
    total_bytes = 0
    for item in sorted(package_dir.rglob("*")):
        if item.is_symlink():
            errors.append(f"Symlink forbidden in package: {item}")
            continue
        if "__pycache__" in item.parts or ".git" in item.parts:
            errors.append(f"Forbidden cache/VCS path in package: {item}")
            continue
        if item.is_file():
            files.append(item)
            size = item.stat().st_size
            total_bytes += size
            if size > 500 * 1024:
                errors.append(f"File exceeds 500 KB limit ({size} B): {item}")
            ext = item.suffix.lower()
            if ext in FORBIDDEN_EXTENSIONS:
                errors.append(f"Forbidden binary/non-text extension '{ext}': {item}")
            elif ext and ext not in ALLOWED_TEXT_EXTENSIONS:
                warnings.append(f"Unusual extension '{ext}': {item}")
            elif not ext and item.name != "LICENSE":
                warnings.append(f"Extensionless file other than LICENSE: {item}")

            try:
                content = read_text_utf8(item)
            except ValueError as exc:
                errors.append(str(exc))
                continue

            for pat in SECRET_PATTERNS:
                if pat.search(content):
                    errors.append(f"Potential credential/secret pattern matched in {item}: {pat.pattern}")

    if len(files) > 45:
        errors.append(f"File count {len(files)} exceeds conservative limit of 45 (Harbor cap 50).")
    if total_bytes >= int(1.8 * 1024 * 1024):
        errors.append(f"Total package size {total_bytes} B exceeds conservative limit of 1.8 MB (Harbor cap 2 MB).")

    skill_md = package_dir / "SKILL.md"
    if not skill_md.is_file():
        errors.append("Missing root SKILL.md.")
    else:
        txt = read_text_utf8(skill_md)
        fm_match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", txt, re.DOTALL)
        if not fm_match:
            errors.append("SKILL.md missing valid YAML frontmatter delimited by '---'.")
        else:
            fm = fm_match.group(1)
            if not re.search(r"(?m)^name:\s*\S+", fm):
                errors.append("SKILL.md frontmatter missing 'name'.")
            if not re.search(r"(?m)^description:\s*\S+", fm):
                errors.append("SKILL.md frontmatter missing 'description'.")

    sub_md = package_dir / "SUBMISSION.md"
    if not sub_md.is_file():
        errors.append("Missing root SUBMISSION.md.")
    else:
        stxt = read_text_utf8(sub_md)
        for heading in ("好任务", "好作品", "好效果"):
            if not re.search(rf"(?m)^#{{1,3}}\s*{heading}\b", stxt):
                errors.append(f"SUBMISSION.md missing required section heading: '{heading}'.")

    stats = {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "files": [str(f.relative_to(package_dir)).replace("\\", "/") for f in files],
    }
    return errors, warnings, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate result.json or Skill package hygiene.")
    parser.add_argument("--result", default=None, help="Path to result.json to validate.")
    parser.add_argument("--case-id", default=None, help="Expected case_id.")
    parser.add_argument("--expected-targets", default="", help="Comma-separated expected target IDs.")
    parser.add_argument("--rules", default=None, help="Optional custom rewrite_rules.json path.")
    parser.add_argument("--check-package", default=None, help="Path to Skill root directory to audit package hygiene.")
    args = parser.parse_args(argv)

    if not args.result and not args.check_package:
        print("ERROR: Specify --result <path> and/or --check-package <dir>.", file=sys.stderr)
        return 2

    exit_code = 0
    if args.result:
        try:
            payload = load_json_utf8(Path(args.result))
            expected = [x.strip() for x in args.expected_targets.split(",") if x.strip()] or None
            errs, warns = validate_result(
                payload,
                expected_case_id=args.case_id,
                expected_targets=expected,
                rules_path=Path(args.rules) if args.rules else None,
            )
            print(f"RESULT_VALIDATION: {'VALID' if not errs else 'INVALID'} ({len(errs)} errors, {len(warns)} warnings)")
            for e in errs:
                print(f"  ERROR: {e}")
            for w in warns:
                print(f"  WARN: {w}")
            if errs:
                exit_code = 1
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

    if args.check_package:
        errs, warns, stats = validate_package(Path(args.check_package))
        print(
            f"PACKAGE_HYGIENE: {'VALID' if not errs else 'INVALID'} "
            f"(files={stats.get('file_count', 0)}, bytes={stats.get('total_bytes', 0)}, "
            f"{len(errs)} errors, {len(warns)} warnings)"
        )
        for e in errs:
            print(f"  ERROR: {e}")
        for w in warns:
            print(f"  WARN: {w}")
        if errs:
            exit_code = 1

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
