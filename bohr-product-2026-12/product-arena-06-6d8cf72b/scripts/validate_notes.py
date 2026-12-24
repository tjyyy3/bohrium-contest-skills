#!/usr/bin/env python3
"""Command 2: Deterministic Harbor output_contract, provenance-anchor, and quality validator."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    OFFICE_DIAGRAM_EXTS,
    dump_json_strict,
    load_json_strict,
    normalize_for_match,
    read_text_safe,
)

VALID_STATUSES: set[str] = {"completed", "partial", "failed"}
_ALLOW_EMPTY_LIST_FIELDS: set[str] = {
    "conflicts",
    "unreported_items",
    "missing_items",
    "change_records",
    "needs_human_review",
    "warnings",
    "errors",
    "missing_visual_elements",
}

_SRC_BRACKET_RE = re.compile(r"\[src:\s*([^\]]+)\]", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD|FIXME|Lorem\s+ipsum)\b|\[FILL_ME\]", re.IGNORECASE)

_IGNORE_TOKENS: set[str] = {
    "",
    "-",
    "n/a",
    "na",
    "none",
    "null",
    "unreported",
    "unknown",
    "uncertain",
    "未报告",
    "无法判断",
    "无",
}

_LOC_DESCRIPTOR_RE = re.compile(
    r"^(?:sec(?:tion)?|fig(?:ure)?|table|tab|eq(?:uation)?|para(?:graph)?|chart|appendix|图|表|公式|节)\b",
    re.IGNORECASE,
)


def _resolve_output_path(raw_path: str, output_dir: Path) -> Path:
    norm = raw_path.strip().replace("\\", "/")
    if norm.startswith("/app/output/"):
        cand = output_dir / norm[len("/app/output/"):]
        if cand.exists() or not Path(raw_path).exists():
            return cand
    p = Path(raw_path)
    if p.exists():
        return p
    if "/output/" in norm:
        tail = norm.split("/output/", 1)[1]
        cand = output_dir / tail
        if cand.exists():
            return cand
    if norm.startswith("/"):
        return output_dir / norm.lstrip("/")
    return output_dir / p


def _parse_anchor_string(raw: str) -> dict[str, Any] | None:
    """Parse 'paper.pdf#p3:L12-L18 | sec:2 | Fig.1' or 'notes.md:L45-L52' into structured anchor."""
    # First split off optional descriptor pipes like '| sec:3.2 | Fig.2'
    parts = [p.strip() for p in raw.split("|")]
    head = parts[0].strip().strip("`\"'()")
    if not head or head.lower() in _IGNORE_TOKENS:
        return None
    if _LOC_DESCRIPTOR_RE.match(head) and "." not in head:
        return None

    # Handle trailing parenthetical like 'paper.pdf (p. 3, L12)'
    paren_page: int | None = None
    m_paren = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", head)
    if m_paren:
        head = m_paren.group(1).strip()
        pm = re.search(r"\bp\.?\s*(\d+)\b", m_paren.group(2), re.IGNORECASE)
        if pm:
            paren_page = int(pm.group(1))

    file_part = head
    page: int | None = paren_page
    line_start: int | None = None
    line_end: int | None = None

    if "#" in head:
        file_part, frag = head.split("#", 1)
        file_part = file_part.strip()
        m_pl = re.match(r"^p(\d+)(?::[Ll]?(\d+)(?:-[Ll]?(\d+))?)?$", frag.strip(), re.IGNORECASE)
        if m_pl:
            page = int(m_pl.group(1))
            if m_pl.group(2):
                line_start = int(m_pl.group(2))
                line_end = int(m_pl.group(3) or line_start)
        else:
            m_l = re.match(r"^[Ll]?(\d+)(?:-[Ll]?(\d+))?$", frag.strip())
            if m_l:
                line_start = int(m_l.group(1))
                line_end = int(m_l.group(2) or line_start)
    else:
        m_fl = re.match(r"^(.+?):[Ll]?(\d+)(?:-[Ll]?(\d+))?$", head)
        if m_fl:
            file_part = m_fl.group(1).strip()
            line_start = int(m_fl.group(2))
            line_end = int(m_fl.group(3) or line_start)

    file_part = file_part.replace("\\", "/").lstrip("./")
    if file_part.startswith("input/"):
        file_part = file_part[len("input/"):]
    if file_part.startswith("/input/"):
        file_part = file_part[len("/input/"):]
    if not file_part or file_part.lower() in _IGNORE_TOKENS:
        return None

    return {
        "file": file_part,
        "page": page,
        "line_start": line_start,
        "line_end": line_end,
        "quote": None,
        "raw": raw,
    }


def _extract_inline_anchors(text: str) -> list[dict[str, Any]]:
    anchors: list[dict[str, Any]] = []
    for m in _SRC_BRACKET_RE.finditer(text):
        inner = m.group(1).strip()
        for chunk in re.split(r"[;]+", inner):
            parsed = _parse_anchor_string(chunk.strip())
            if parsed:
                anchors.append(parsed)
    return anchors


def _collect_structured_anchors(obj: Any, anchors: list[dict[str, Any]], context_key: str = "") -> None:
    if isinstance(obj, str):
        anchors.extend(_extract_inline_anchors(obj))
        if context_key in {"provenance", "anchors", "source_anchors", "sources", "evidence"}:
            parsed = _parse_anchor_string(obj)
            if parsed:
                anchors.append(parsed)
    elif isinstance(obj, list):
        for item in obj:
            _collect_structured_anchors(item, anchors, context_key)
    elif isinstance(obj, dict):
        if "file" in obj and isinstance(obj.get("file"), str):
            fname = obj["file"].strip().replace("\\", "/").lstrip("./")
            if fname.startswith("input/"):
                fname = fname[len("input/"):]
            if fname.startswith("/input/"):
                fname = fname[len("/input/"):]
            if fname and fname.lower() not in _IGNORE_TOKENS:
                ls = obj.get("line_start") or obj.get("line")
                le = obj.get("line_end") or ls
                anchors.append({
                    "file": fname,
                    "page": obj.get("page"),
                    "line_start": int(ls) if isinstance(ls, int) else None,
                    "line_end": int(le) if isinstance(le, int) else None,
                    "quote": obj.get("quote") or obj.get("snippet") or obj.get("verbatim"),
                    "raw": json.dumps(obj, ensure_ascii=False),
                })
        for k, v in obj.items():
            _collect_structured_anchors(v, anchors, k)


def _load_source_pages(source_index: dict[str, Any]) -> dict[str, dict[int, list[str]]]:
    """Load clean per-page line arrays for quote/line verification."""
    cache: dict[str, dict[int, list[str]]] = {}
    for rel, info in source_index.items():
        pages_map: dict[int, list[str]] = {}
        ext_path = Path(info.get("extracted_txt", ""))
        if ext_path.exists():
            txt, _, err, _ = read_text_safe(ext_path)
            if txt is not None and not err:
                cur_page = 1
                for line in txt.splitlines():
                    m_hdr = re.match(r"^=== SOURCE: .+ \| PAGE (\d+) / \d+ ===$", line)
                    if m_hdr:
                        cur_page = int(m_hdr.group(1))
                        pages_map.setdefault(cur_page, [])
                        continue
                    if line.startswith("=== SOURCE: "):
                        cur_page = 1
                        pages_map.setdefault(cur_page, [])
                        continue
                    cleaned = re.sub(r"^\[(?:p\d+:)?L\d+\]\s?", "", line)
                    pages_map.setdefault(cur_page, []).append(cleaned)
        elif info.get("raw_path") and Path(info["raw_path"]).exists():
            txt, _, err, _ = read_text_safe(Path(info["raw_path"]))
            if txt is not None and not err:
                pages_map[1] = txt.splitlines()
        cache[rel] = pages_map
    return cache


def _resolve_source_key(fname: str, source_index: dict[str, Any]) -> str | None:
    if fname in source_index:
        return fname
    # Basename match if unique
    base = Path(fname).name
    matches = [k for k in source_index if Path(k).name == base]
    if len(matches) == 1:
        return matches[0]
    if matches:
        return matches[0]
    return None


def _is_nonempty(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict)):
        return len(val) > 0
    return True


def run_validation(
    input_dir: Path, work_dir: Path, output_dir: Path, strict: bool = False
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    contract_path = work_dir / "contract_plan.json"
    manifest_path = work_dir / "intake_manifest.json"
    chunks_path = work_dir / "section_chunks.json"

    contract_plan: dict[str, Any] = load_json_strict(contract_path) if contract_path.exists() else {}
    manifest: dict[str, Any] = load_json_strict(manifest_path) if manifest_path.exists() else {}
    chunks_obj: dict[str, Any] = load_json_strict(chunks_path) if chunks_path.exists() else {}

    if not contract_path.exists():
        warnings.append("contract_plan.json missing in work_dir; dynamic contract checks degraded.")
    if not manifest_path.exists():
        warnings.append("intake_manifest.json missing in work_dir; source anchor bounds degraded.")

    result_path = output_dir / "result.json"
    if not result_path.exists():
        errors.append("Missing required /app/output/result.json.")
        report = {
            "passed": False,
            "errors": errors,
            "warnings": warnings,
            "anchor_stats": {"total_checked": 0, "verified": 0, "failed": 0},
        }
        dump_json_strict(output_dir / "verification_report.json", report)
        return report

    try:
        result_obj = load_json_strict(result_path)
    except Exception as exc:
        errors.append(f"Invalid or non-finite JSON in result.json: {exc}")
        report = {
            "passed": False,
            "errors": errors,
            "warnings": warnings,
            "anchor_stats": {"total_checked": 0, "verified": 0, "failed": 0},
        }
        dump_json_strict(output_dir / "verification_report.json", report)
        return report

    if not isinstance(result_obj, dict):
        errors.append("result.json top-level value must be a JSON object.")
        report = {
            "passed": False,
            "errors": errors,
            "warnings": warnings,
            "anchor_stats": {"total_checked": 0, "verified": 0, "failed": 0},
        }
        dump_json_strict(output_dir / "verification_report.json", report)
        return report

    # 1. Status & case_id check
    status = result_obj.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid status {status!r}; expected one of {sorted(VALID_STATUSES)}.")

    expected_case_id = contract_plan.get("case_id")
    if expected_case_id and expected_case_id != "unknown_case":
        if str(result_obj.get("case_id", "")) != str(expected_case_id):
            errors.append(f"case_id mismatch: expected {expected_case_id!r}, got {result_obj.get('case_id')!r}.")

    # Honest status enforcement when intake had blocking unreadable sources
    anomalies = manifest.get("anomalies", [])
    readable_primary = manifest.get("readable_primary_count", 1)
    blocking_codes = {"no_readable_primary_source", "ocr_required", "encrypted_or_restricted", "malformed_pdf"}
    blocking = [a for a in anomalies if a.get("code") in blocking_codes]
    if readable_primary == 0 and status == "completed":
        errors.append("honest_status_violation: status cannot be 'completed' when readable_primary_count == 0.")
    elif blocking and status == "completed":
        warnings.append(
            "Intake recorded blocking source anomalies ("
            + ", ".join(f"{a['code']}:{a['file']}" for a in blocking)
            + "); confirm 'completed' status is justified."
        )

    # 2. Dynamic output_contract field coverage
    missing_contract_fields: list[str] = []
    empty_contract_fields: list[str] = []
    for req_field in contract_plan.get("required_fields", []):
        if req_field not in result_obj:
            missing_contract_fields.append(req_field)
        elif status == "completed" and req_field not in _ALLOW_EMPTY_LIST_FIELDS:
            if not _is_nonempty(result_obj[req_field]):
                empty_contract_fields.append(req_field)

    if missing_contract_fields:
        errors.append(f"Missing required output_contract fields: {missing_contract_fields}")
    if empty_contract_fields:
        errors.append(f"Required output_contract fields are empty under status='completed': {empty_contract_fields}")

    # 3. Deliverable files existence & Office/diagram preview check
    deliverable_paths: list[Path] = []
    for exp_file in contract_plan.get("expected_output_files", []):
        p = _resolve_output_path(exp_file, output_dir)
        if not p.exists() or p.stat().st_size == 0:
            errors.append(f"Expected output artifact missing or empty: {exp_file}")
        else:
            deliverable_paths.append(p)

    listed_deliverables = result_obj.get("deliverables")
    if isinstance(listed_deliverables, list):
        for item in listed_deliverables:
            if isinstance(item, str) and item.strip():
                p = _resolve_output_path(item.strip(), output_dir)
                if not p.exists() or p.stat().st_size == 0:
                    errors.append(f"Listed deliverable missing or empty: {item}")
                elif p not in deliverable_paths:
                    deliverable_paths.append(p)

    # Also scan default text deliverables if present
    for p in sorted(output_dir.glob("*")):
        if p.is_file() and p.name not in ("result.json", "verification_report.json") and p not in deliverable_paths:
            deliverable_paths.append(p)

    for p in deliverable_paths:
        if p.suffix.lower() in OFFICE_DIAGRAM_EXTS:
            has_preview = any(
                (p.with_suffix(ext).exists() or (output_dir / (p.stem + ext)).exists())
                for ext in (".pdf", ".png")
            )
            if not has_preview:
                warnings.append(f"Office/diagram deliverable {p.name} has no rendered .pdf/.png preview in output_dir.")

    # 4. Deterministic Source-Anchor Verification
    source_index: dict[str, Any] = manifest.get("source_index", {})
    source_pages = _load_source_pages(source_index)

    all_anchors: list[dict[str, Any]] = []
    _collect_structured_anchors(result_obj, all_anchors)

    placeholder_hits: list[str] = []
    for p in deliverable_paths:
        if p.suffix.lower() in {".md", ".txt", ".tex", ".csv", ".rst"}:
            txt, _, err, _ = read_text_safe(p)
            if txt is not None and not err:
                all_anchors.extend(_extract_inline_anchors(txt))
                if status == "completed":
                    for m_ph in _PLACEHOLDER_RE.finditer(txt):
                        placeholder_hits.append(f"{p.name}:{m_ph.group(0)}")

    if placeholder_hits:
        warnings.append(f"Placeholder tokens found in deliverables: {placeholder_hits[:10]}")

    verified_count = 0
    failed_anchors: list[dict[str, Any]] = []

    if source_index:
        for anc in all_anchors:
            resolved_key = _resolve_source_key(anc["file"], source_index)
            if resolved_key is None:
                failed_anchors.append({"anchor": anc, "reason": "unknown_or_fabricated_source_file"})
                continue

            info = source_index[resolved_key]
            is_paged = bool(info.get("is_paged"))
            total_pages = info.get("total_pages") or 1
            total_lines = info.get("total_lines") or 0
            page_line_counts = info.get("page_line_counts") or {}

            page = anc.get("page")
            ls = anc.get("line_start")
            le = anc.get("line_end")

            if page is not None:
                if not isinstance(page, int) or page < 1 or (is_paged and page > total_pages):
                    failed_anchors.append({"anchor": anc, "reason": f"page_out_of_bounds (1..{total_pages})"})
                    continue

            if ls is not None:
                if le is None:
                    le = ls
                if ls < 1 or le < ls:
                    failed_anchors.append({"anchor": anc, "reason": "invalid_line_range"})
                    continue
                if is_paged and page is not None:
                    p_max = page_line_counts.get(str(page), total_lines)
                    if le > p_max:
                        failed_anchors.append({"anchor": anc, "reason": f"line_out_of_bounds_on_page_{page} (1..{p_max})"})
                        continue
                else:
                    if le > total_lines:
                        failed_anchors.append({"anchor": anc, "reason": f"line_out_of_bounds (1..{total_lines})"})
                        continue

            quote = anc.get("quote")
            if isinstance(quote, str) and len(quote.strip()) >= 10:
                norm_q = normalize_for_match(quote)
                pages_dict = source_pages.get(resolved_key, {})
                if page is not None and page in pages_dict:
                    haystack = normalize_for_match("\n".join(pages_dict[page]))
                else:
                    haystack = normalize_for_match("\n".join(ln for p_lines in pages_dict.values() for ln in p_lines))
                if norm_q not in haystack:
                    failed_anchors.append({"anchor": anc, "reason": "quote_not_found_in_cited_location"})
                    continue

            verified_count += 1

    if failed_anchors:
        for fa in failed_anchors[:10]:
            errors.append(f"Anchor verification failed ({fa['reason']}): {fa['anchor'].get('raw')}")

    if status == "completed" and readable_primary > 0 and len(all_anchors) == 0:
        errors.append("missing_provenance_anchors: 'completed' reading output has zero verifiable source anchors.")

    # 5. Domain Rubrics: Condition/Limitation Retention & Knowledge-Unit Hygiene
    paper_card = result_obj.get("paper_card")
    if isinstance(paper_card, dict) and status == "completed":
        lim = paper_card.get("limitations_and_boundaries") or paper_card.get("limitations")
        cond = paper_card.get("method_and_conditions") or paper_card.get("conditions")
        if not _is_nonempty(lim):
            warnings.append("paper_card missing 'limitations_and_boundaries'.")
        if not _is_nonempty(cond):
            warnings.append("paper_card missing 'method_and_conditions'.")

    ku_list = result_obj.get("knowledge_units")
    if isinstance(ku_list, list) and ku_list:
        seen_ids: set[str] = set()
        term_claims: dict[tuple[str, str], set[str]] = {}
        for ku in ku_list:
            if not isinstance(ku, dict):
                continue
            uid = str(ku.get("unit_id", "")).strip()
            if uid:
                if uid in seen_ids:
                    warnings.append(f"Duplicate knowledge_unit id: {uid}")
                seen_ids.add(uid)
            term = str(ku.get("canonical_term", "")).strip().lower()
            cat = str(ku.get("category", "")).strip().lower()
            claim = str(ku.get("definition_or_claim", "")).strip()
            if term:
                term_claims.setdefault((term, cat), set()).add(claim)
        for (term, cat), claims in term_claims.items():
            if len(claims) > 1:
                warnings.append(f"Potential duplicate/conflicting knowledge_units for ({term}, {cat}).")

    # Section alignment check against intake section skeleton
    intake_sections = chunks_obj.get("sections", [])
    out_sections = result_obj.get("section_summaries")
    if isinstance(intake_sections, list) and len(intake_sections) >= 3 and isinstance(out_sections, list) and not out_sections and status == "completed":
        warnings.append("Intake detected >= 3 paper sections, but 'section_summaries' in result.json is empty.")

    passed = len(errors) == 0
    report: dict[str, Any] = {
        "passed": passed,
        "strict_mode": strict,
        "case_id": result_obj.get("case_id"),
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "anchor_stats": {
            "total_checked": len(all_anchors),
            "verified": verified_count,
            "failed": len(failed_anchors),
        },
        "deliverables_checked": [p.name for p in deliverable_paths],
    }
    dump_json_strict(output_dir / "verification_report.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate structured reading notes and output contract.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"))
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"))
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    report = run_validation(args.input_dir, args.work_dir, args.output_dir, strict=args.strict)
    print(json.dumps({
        "passed": report["passed"],
        "errors": len(report["errors"]),
        "warnings": len(report["warnings"]),
        "anchors": report["anchor_stats"],
    }, ensure_ascii=False))
    if args.strict and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
