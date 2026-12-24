#!/usr/bin/env python3
"""Comprehensive offline self-test suite for the Research PDF Parsing Skill.

Run with:
  python -B -X utf8 tests/run_self_tests.py

Tests covered:
  1. Multi-column academic PDF (headers/footers, offset printed pages, de-hyphenation,
     cross-column sentence stitching, sections, cross-page merged table with MD/HTML/JSON,
     display equation with Greek + super/subscripts, figure caption + subpanels, footnote, references)
  2. Corrupted / CID-garbled font & image-only table honesty audit
  3. Scanned image-only PDF triage & graceful OCR-unavailable / uncertainty reporting
  4. Encrypted PDF refusal without crash
  5. Malformed, truncated, non-PDF, and empty 0-byte inputs
  6. Pure-stdlib zero-dependency PDF fallback (--backend stdlib)
  7. Harbor contract_helper (inspect -> assemble -> validate) + negative validation test
  8. Synthetic Baseline vs Layout-Aware quantitative reading-order comparison
  9. Package hygiene check (UTF-8 text only, no binaries, no __pycache__, no secrets, size/count caps)
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List


SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
TESTS_DIR = SKILL_ROOT / "tests"

for p in (str(SCRIPTS_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from contract_helper import assemble_result, inspect_case, validate_result
from parse_document import query_parsed, run_full_parse
from pdf_backends import detect_capabilities, triage_document
from pdf_fixture_builder import (
    build_encrypted_pdf,
    build_garbled_and_image_table_pdf,
    build_pure_python_minimal_pdf,
    build_scanned_pdf,
    build_two_column_paper_pdf,
)


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_01_two_column_academic_paper(tmp: Path, caps: Dict[str, Any]) -> Dict[str, Any]:
    """Verify full structural parsing on a realistic 2-page two-column paper."""
    _assert(caps["python_modules"]["fitz"], "PyMuPDF (fitz) required to build full two-column synthetic PDF")
    pdf_path = build_two_column_paper_pdf(tmp / "two_col_paper.pdf")
    out_dir = tmp / "out_two_col"

    summary = run_full_parse(str(pdf_path), str(out_dir), write_table_files=True)
    parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
    audit = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))

    _assert(parsed["status"] == "completed", f"Expected status='completed', got {parsed['status']} with unc={parsed['uncertainty']}")
    _assert(parsed["triage"]["total_pages"] == 2, "Expected 2 pages")

    # Metadata checks
    meta = parsed["metadata"]
    _assert("Layout-Aware Structural Parsing" in meta["title"], f"Title mismatch: {meta['title']}")
    _assert("Alice Chen" in str(meta["authors"]), f"Authors mismatch: {meta['authors']}")
    _assert("deterministic layout-aware parser" in str(meta["abstract"]).lower(), f"Abstract mismatch: {meta['abstract']}")

    # Running headers/footers separated & offset printed pages (101, 102) recorded
    hf_texts = " ".join(hf["text"] for hf in parsed["headers_footers"])
    _assert("Journal of Experimental Computing" in hf_texts, "Running header should be isolated into headers_footers")
    _assert("Copyright 2026" in hf_texts, "Running footer should be isolated into headers_footers")
    _assert(audit["reading_order_audit"]["header_footer_leaks"] == 0, "Zero header/footer leaks allowed in body prose")
    unc_codes = {u["code"] for u in parsed["uncertainty"]}
    _assert("page_number_mismatch" in unc_codes, "Expected info page_number_mismatch for printed pages 101/102 vs PDF pages 1/2")

    # De-hyphenation & compound hyphen preservation & cross-column continuation stitch
    all_body_text = "\n".join(b["text"] for b in parsed["body_blocks"])
    _assert("interleaving" in all_body_text, f"Soft hyphen 'interleav-\\ning' was not de-hyphenated: {all_body_text}")
    _assert("self-consistent" in all_body_text, f"Compound hyphen 'self-consistent' should be preserved: {all_body_text}")
    _assert(
        "preserves each paragraph in true reading order without merging unrelated column lines" in all_body_text,
        f"Cross-column continuation stitching failed:\n{all_body_text}",
    )
    stitched = [b for b in parsed["body_blocks"] if b.get("stitched_continuation")]
    _assert(len(stitched) >= 1 and len(stitched[0]["provenance_spans"]) >= 2, "Stitched block must preserve multi-span provenance")

    # Sections hierarchy
    sec_paths = [s["section_path"] for s in parsed["sections"]]
    _assert(any("1 Introduction" in p for p in sec_paths), f"Missing section 1: {sec_paths}")
    _assert(any("1 Introduction > 1.1 Mathematical Formulation" in p for p in sec_paths), f"Missing nested subsection 1.1: {sec_paths}")
    _assert(any("2 Results and Discussion" in p for p in sec_paths), f"Missing section 2: {sec_paths}")
    _assert(any("References" in p for p in sec_paths), f"Missing References section: {sec_paths}")

    # Cross-page merged table check (Table 1 on p.1 + Table 1 continued on p.2)
    tables = parsed["tables"]
    _assert(len(tables) == 1, f"Expected 1 merged cross-page table, got {len(tables)}: {[t['label'] for t in tables]}")
    t1 = tables[0]
    _assert(t1["merged_cross_page"] is True and t1["pages"] == [1, 2], f"Table 1 cross-page merge failed: {t1}")
    _assert(len(t1["structured"]["rows"]) == 3, f"Expected 3 merged data rows, got {len(t1['structured']['rows'])}")
    _assert("<table>" in t1["html"] and "Hybrid OCR Cascade" in t1["markdown"], "Table HTML/MD missing merged row")

    # Equation with Symbol-font Greek + baseline-shifted super/subscripts
    eqs = parsed["equations"]
    _assert(len(eqs) >= 1, "Expected at least 1 extracted display equation")
    eq1 = eqs[0]
    _assert(eq1["equation_number"] == "(1)", f"Expected equation_number '(1)', got {eq1['equation_number']}")
    _assert("Δ" in eq1["normalized_text"] and "α" in eq1["normalized_text"] and "β" in eq1["normalized_text"], f"Greek mapping failed: {eq1['normalized_text']}")
    _assert("^{2}" in eq1["normalized_text"] and "_{1}" in eq1["normalized_text"], f"Super/subscript recovery failed: {eq1['normalized_text']}")
    _assert(eq1["fidelity_status"] == "clean", f"Expected clean equation fidelity: {eq1}")

    # Figure caption + subpanel labels + image bbox
    figs = parsed["figures"]
    _assert(len(figs) == 1, f"Expected 1 figure, got {len(figs)}")
    _assert(figs[0]["subpanel_labels"] == ["a", "b"], f"Expected subpanels ['a','b'], got {figs[0]['subpanel_labels']}")
    _assert(figs[0]["image_bbox"] is not None, "Expected associated image_bbox for Fig. 1")

    # Footnote isolation
    _assert(len(parsed["footnotes"]) == 1 and "Corresponding author" in parsed["footnotes"][0]["text"], f"Footnote missing: {parsed['footnotes']}")

    # References & in-text citations
    refs = parsed["references"]
    _assert(len(refs) == 2, f"Expected 2 parsed references, got {len(refs)}")
    _assert(refs[0]["doi"] == "10.1000/j.doc.2024.001", f"DOI extraction failed: {refs[0]}")
    resolved_cites = [c for c in parsed["citations"] if c.get("resolved_ref_ids")]
    _assert(len(resolved_cites) >= 2, f"Expected >=2 resolved in-text citations, got {parsed['citations']}")

    # Provenance coverage == 100%
    _assert(audit["provenance_coverage"]["page_anchor_rate"] == 1.0, f"Expected 100% page anchors: {audit['provenance_coverage']}")
    _assert(audit["provenance_coverage"]["bbox_anchor_rate"] == 1.0, f"Expected 100% bbox anchors: {audit['provenance_coverage']}")

    # Query helper check
    q_hits = query_parsed(str(out_dir / "parsed_document.json"), "Hybrid OCR Cascade", item_type="table")
    _assert(len(q_hits) == 1 and q_hits[0]["pages"] == [1, 2], f"Query table match failed: {q_hits}")

    # Also verify CLI subprocess outputs clean JSON on stdout (no third-party advisory pollution)
    cli_proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "parse_document.py"), "triage", "--input", str(pdf_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    _assert(cli_proc.returncode == 0, f"CLI triage failed: {cli_proc.stderr}")
    cli_json = json.loads(cli_proc.stdout)
    _assert(cli_json["ok"] and cli_json["total_pages"] == 2, "CLI triage JSON validation failed")

    return {
        "status": parsed["status"],
        "sections": len(parsed["sections"]),
        "tables_merged": sum(1 for t in tables if t["merged_cross_page"]),
        "equations": len(eqs),
        "figures": len(figs),
        "footnotes": len(parsed["footnotes"]),
        "references": len(refs),
        "page_anchor_rate": audit["provenance_coverage"]["page_anchor_rate"],
        "bbox_anchor_rate": audit["provenance_coverage"]["bbox_anchor_rate"],
    }


def test_02_garbled_and_image_only_table(tmp: Path, caps: Dict[str, Any]) -> Dict[str, Any]:
    """Verify honest flagging of CID-garbled text/equations and image-only tables."""
    _assert(caps["python_modules"]["fitz"], "PyMuPDF required for garbled PDF fixture")
    pdf_path = build_garbled_and_image_table_pdf(tmp / "garbled_paper.pdf")
    out_dir = tmp / "out_garbled"

    run_full_parse(str(pdf_path), str(out_dir), ocr_mode="off", render_flagged=True)
    parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
    unc_codes = {u["code"] for u in parsed["uncertainty"]}

    _assert(parsed["status"] == "partial", f"Expected status='partial' for garbled/image-table doc, got {parsed['status']}")
    _assert("cid_garbled_font" in unc_codes, f"Missing cid_garbled_font flag: {unc_codes}")
    _assert("math_glyph_loss" in unc_codes, f"Missing math_glyph_loss flag: {unc_codes}")
    _assert("image_only_table" in unc_codes, f"Missing image_only_table flag: {unc_codes}")
    img_tables = [t for t in parsed["tables"] if t.get("image_only")]
    _assert(len(img_tables) == 1 and img_tables[0]["structured"]["rows"] == [], "Image-only table must not fabricate rows")
    crops_created = [u["crop_path"] for u in parsed["uncertainty"] if u.get("crop_path") and Path(u["crop_path"]).exists()]
    _assert(len(crops_created) >= 1, "Expected --render-flagged to produce verification PNG crop in temp dir")

    return {"status": parsed["status"], "uncertainty_codes": sorted(unc_codes), "crops_created": len(crops_created)}


def test_03_scanned_image_only_pdf(tmp: Path, caps: Dict[str, Any]) -> Dict[str, Any]:
    """Verify scanned PDF triage and honest OCR/unreadable handling."""
    _assert(caps["python_modules"]["fitz"], "PyMuPDF required for scanned PDF fixture")
    pdf_path = build_scanned_pdf(tmp / "scanned.pdf")
    tri = triage_document(str(pdf_path))
    _assert(tri["ok"] and tri["pages"][0]["page_class"] == "scanned_no_text", f"Expected scanned_no_text triage: {tri}")

    out_dir = tmp / "out_scanned"
    run_full_parse(str(pdf_path), str(out_dir), ocr_mode="auto")
    parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
    unc_codes = {u["code"] for u in parsed["uncertainty"]}
    _assert(parsed["status"] == "partial", f"Expected status='partial' on scanned PDF without OCR, got {parsed['status']}")
    _assert("scanned_no_text_layer" in unc_codes, f"Missing scanned_no_text_layer uncertainty: {unc_codes}")
    _assert(len(parsed["body_blocks"]) == 0, "Must never hallucinate body text on unreadable scanned page")

    return {"status": parsed["status"], "uncertainty_codes": sorted(unc_codes)}


def test_04_encrypted_pdf(tmp: Path, caps: Dict[str, Any]) -> Dict[str, Any]:
    """Verify encrypted PDF produces honest refusal without crashing."""
    _assert(caps["python_modules"]["fitz"], "PyMuPDF required for encrypted PDF fixture")
    pdf_path = build_encrypted_pdf(tmp / "encrypted.pdf")
    out_dir = tmp / "out_encrypted"
    run_full_parse(str(pdf_path), str(out_dir))
    parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
    unc_codes = {u["code"] for u in parsed["uncertainty"]}

    _assert(parsed["status"] == "refused", f"Expected status='refused' for encrypted PDF, got {parsed['status']}")
    _assert("encrypted_pdf" in unc_codes, f"Missing encrypted_pdf code: {unc_codes}")
    return {"status": parsed["status"], "uncertainty_codes": sorted(unc_codes)}


def test_05_malformed_and_empty_inputs(tmp: Path) -> Dict[str, Any]:
    """Verify empty, corrupted non-PDF, and nonexistent inputs fail gracefully."""
    empty_pdf = tmp / "empty.pdf"
    empty_pdf.write_bytes(b"")
    bad_pdf = tmp / "corrupted.pdf"
    bad_pdf.write_text("NOT A REAL PDF FILE CONTENT", encoding="utf-8")
    missing_pdf = tmp / "does_not_exist.pdf"

    results = {}
    for label, fp in (("empty", empty_pdf), ("corrupted", bad_pdf), ("missing", missing_pdf)):
        out_dir = tmp / f"out_{label}"
        run_full_parse(str(fp), str(out_dir))
        parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
        _assert(parsed["status"] == "failed", f"Expected status='failed' for {label}, got {parsed['status']}")
        _assert(any(u["code"] == "invalid_or_empty_input" for u in parsed["uncertainty"]), f"Missing error code for {label}")
        results[label] = parsed["status"]
    return results


def test_06_stdlib_zero_dependency_fallback(tmp: Path) -> Dict[str, Any]:
    """Verify pure-Python stdlib PDF stream parser works with zero third-party deps."""
    pdf_path = build_pure_python_minimal_pdf(
        tmp / "stdlib_minimal.pdf",
        [
            "Minimal Stdlib Fallback Verification Paper",
            "1 Introduction",
            "This paragraph verifies pure-Python PDF stream decoding without external libraries.",
        ],
    )
    out_dir = tmp / "out_stdlib"
    run_full_parse(str(pdf_path), str(out_dir), prefer_backend="stdlib", ocr_mode="off")
    parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
    all_text = " ".join(b["text"] for b in parsed["body_blocks"])
    unc_codes = {u["code"] for u in parsed["uncertainty"]}

    _assert(parsed["triage"]["backend"] == "stdlib_pdf_stream", f"Expected stdlib_pdf_stream, got {parsed['triage']['backend']}")
    _assert("pure-Python PDF stream decoding" in all_text, f"Stdlib PDF text missing: {all_text}")
    _assert("degraded_backend_no_bbox" in unc_codes, "Stdlib fallback must honestly warn about degraded geometry")
    return {"backend": parsed["triage"]["backend"], "status": parsed["status"], "blocks": len(parsed["body_blocks"])}


def test_07_harbor_contract_roundtrip(tmp: Path, caps: Dict[str, Any]) -> Dict[str, Any]:
    """Verify Harbor inspect -> assemble -> validate round-trip + negative violation catch."""
    pdf_path = build_two_column_paper_pdf(tmp / "case_paper.pdf")
    case_path = tmp / "case.json"
    case_obj = {
        "case_id": "self-test-case-08",
        "input_files": [str(pdf_path)],
        "output_contract": {
            "required_fields": ["metadata", "sections", "tables", "equations", "figures", "references", "custom_summary"]
        },
    }
    case_path.write_text(json.dumps(case_obj, indent=2), encoding="utf-8")

    plan = inspect_case(str(case_path))
    _assert(plan["case_id"] == "self-test-case-08", "inspect_case case_id mismatch")
    _assert(str(pdf_path.resolve()) in plan["input_files"], "inspect_case failed to discover PDF")

    work_dir = tmp / "work_parse"
    run_full_parse(str(pdf_path), str(work_dir))

    # 1. Partial assemble without custom_summary -> must mark partial & flag missing_section_or_field
    partial_out = tmp / "result_partial.json"
    assemble_result(str(case_path), str(work_dir / "parsed_document.json"), str(partial_out))
    val_partial = validate_result(str(case_path), str(partial_out))
    _assert(val_partial["valid"] is True and val_partial["status"] == "partial", f"Partial contract check failed: {val_partial}")

    # 2. Complete assemble with verified custom_summary override -> completed & valid
    overrides_path = tmp / "overrides.json"
    overrides_path.write_text(
        json.dumps({"custom_summary": "Parsed 2-page two-column paper with 1 cross-page table and Eq. (1)."}),
        encoding="utf-8",
    )
    final_out = tmp / "result_final.json"
    assemble_result(str(case_path), str(work_dir / "parsed_document.json"), str(final_out), overrides_path=str(overrides_path))
    val_final = validate_result(str(case_path), str(final_out))
    _assert(val_final["valid"] is True and val_final["status"] == "completed", f"Final contract check failed: {val_final}")

    # 3. Negative check: placeholder string must be rejected by validator
    bad_out = tmp / "result_bad.json"
    bad_payload = json.loads(final_out.read_text(encoding="utf-8"))
    bad_payload["custom_summary"] = "TODO fill in later"
    bad_out.write_text(json.dumps(bad_payload), encoding="utf-8")
    val_bad = validate_result(str(case_path), str(bad_out))
    _assert(val_bad["valid"] is False, "Validator failed to reject placeholder string!")

    return {"partial_valid": val_partial["valid"], "final_valid": val_final["valid"], "placeholder_rejected": not val_bad["valid"]}


def test_08_synthetic_baseline_vs_skill_comparison(tmp: Path, caps: Dict[str, Any]) -> Dict[str, Any]:
    """Objective offline comparison on the synthetic two-column paper: naive line-sorted dump vs Skill."""
    import fitz  # type: ignore

    pdf_path = build_two_column_paper_pdf(tmp / "compare_paper.pdf")
    # Baseline: naive horizontal top-to-bottom line dump (typical of raw PDF text extraction without column analysis)
    doc = fitz.open(str(pdf_path))
    raw_lines = []
    for page in doc:
        words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
        # Group by y-band ignoring columns (simulates naive horizontal reading across 2 columns)
        words.sort(key=lambda w: (round(w[1] / 6.0), w[0]))
        cur_band = None
        buf = []
        for w in words:
            band = round(w[1] / 6.0)
            if cur_band is not None and band != cur_band:
                raw_lines.append(" ".join(buf))
                buf = []
            cur_band = band
            buf.append(w[4])
        if buf:
            raw_lines.append(" ".join(buf))
    doc.close()
    baseline_text = "\n".join(raw_lines)

    out_dir = tmp / "out_compare"
    run_full_parse(str(pdf_path), str(out_dir))
    parsed = json.loads((out_dir / "parsed_document.json").read_text(encoding="utf-8"))
    skill_body_text = "\n".join(b["text"] for b in parsed["body_blocks"])

    target_sentence = "preserves each paragraph in true reading order without merging unrelated column lines"
    baseline_has_clean_sentence = target_sentence in re.sub(r"\s+", " ", baseline_text)
    skill_has_clean_sentence = target_sentence in re.sub(r"\s+", " ", skill_body_text)
    baseline_leaks_header = "Journal of Experimental Computing" in baseline_text
    skill_leaks_header = "Journal of Experimental Computing" in skill_body_text

    _assert(not baseline_has_clean_sentence, "Baseline unexpectedly avoided cross-column interleaving")
    _assert(skill_has_clean_sentence, "Skill failed to reconstruct cross-column sentence cleanly")
    _assert(baseline_leaks_header and not skill_leaks_header, "Skill should isolate running headers from body prose")

    return {
        "note": "Synthetic offline test fixture comparison (not an official platform benchmark).",
        "baseline_cross_column_sentence_intact": baseline_has_clean_sentence,
        "skill_cross_column_sentence_intact": skill_has_clean_sentence,
        "baseline_header_pollutes_body": baseline_leaks_header,
        "skill_header_pollutes_body": skill_leaks_header,
        "skill_merged_cross_page_tables": sum(1 for t in parsed["tables"] if t.get("merged_cross_page")),
        "skill_equation_scripts_recovered": any("^{2}" in e["normalized_text"] and "_{1}" in e["normalized_text"] for e in parsed["equations"]),
        "skill_bbox_anchor_rate": parsed["provenance_summary"]["bbox_anchor_rate"],
    }


def test_09_package_hygiene() -> Dict[str, Any]:
    """Audit submission directory hygiene: UTF-8 text only, no binaries/caches/secrets, size & count bounds."""
    forbidden_exts = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".tar", ".gz", ".docx", ".pptx", ".xlsx", ".pyc", ".pyo", ".so", ".dll", ".exe"}
    secret_patterns = [
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ]

    files: List[Path] = []
    total_bytes = 0
    for p in sorted(SKILL_ROOT.rglob("*")):
        if "__pycache__" in p.parts:
            raise AssertionError(f"Forbidden __pycache__ found: {p}")
        if p.is_symlink():
            raise AssertionError(f"Forbidden symlink found: {p}")
        if p.is_dir():
            continue
        files.append(p)
        ext = p.suffix.lower()
        _assert(ext not in forbidden_exts, f"Forbidden binary extension in package: {p}")
        size = p.stat().st_size
        _assert(size < 500 * 1024, f"File exceeds 500 KB limit ({size} B): {p}")
        total_bytes += size
        raw = p.read_bytes()
        _assert(b"\x00" not in raw, f"Null byte found (binary content) in {p}")
        text = raw.decode("utf-8")  # Strict UTF-8 check
        for pat in secret_patterns:
            _assert(not pat.search(text), f"Potential secret matched in {p}: {pat.pattern}")

    _assert(len(files) <= 45, f"Too many files ({len(files)} > 45)")
    _assert(total_bytes < 1800 * 1024, f"Total package size exceeds 1.8 MB ({total_bytes} B)")

    # Validate SKILL.md YAML frontmatter
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    _assert(skill_md.startswith("---\n"), "SKILL.md must begin with YAML frontmatter '---'")
    fm_end = skill_md.find("\n---", 4)
    _assert(fm_end != -1, "SKILL.md YAML frontmatter not properly closed")
    fm = skill_md[4:fm_end]
    _assert(re.search(r"^name:\s*\S+", fm, re.MULTILINE) is not None, "SKILL.md frontmatter missing 'name:'")
    _assert(re.search(r"^description:\s*\S+", fm, re.MULTILINE) is not None, "SKILL.md frontmatter missing 'description:'")

    # Validate SUBMISSION.md three required sections
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec in ("好任务", "好作品", "好效果"):
        _assert(sec in sub_md, f"SUBMISSION.md missing required section: {sec}")

    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "all_utf8_text": True,
        "skill_frontmatter_valid": True,
        "submission_sections_valid": True,
    }


def main() -> int:
    caps = detect_capabilities()
    report: Dict[str, Any] = {"capabilities": caps, "tests": {}}
    with tempfile.TemporaryDirectory(prefix="pdf_skill_selftest_") as td:
        tmp = Path(td)
        suites = [
            ("01_two_column_academic_paper", lambda: test_01_two_column_academic_paper(tmp, caps)),
            ("02_garbled_and_image_only_table", lambda: test_02_garbled_and_image_only_table(tmp, caps)),
            ("03_scanned_image_only_pdf", lambda: test_03_scanned_image_only_pdf(tmp, caps)),
            ("04_encrypted_pdf", lambda: test_04_encrypted_pdf(tmp, caps)),
            ("05_malformed_and_empty_inputs", lambda: test_05_malformed_and_empty_inputs(tmp)),
            ("06_stdlib_zero_dependency_fallback", lambda: test_06_stdlib_zero_dependency_fallback(tmp)),
            ("07_harbor_contract_roundtrip", lambda: test_07_harbor_contract_roundtrip(tmp, caps)),
            ("08_synthetic_baseline_vs_skill", lambda: test_08_synthetic_baseline_vs_skill_comparison(tmp, caps)),
            ("09_package_hygiene", test_09_package_hygiene),
        ]
        failed = 0
        for name, fn in suites:
            try:
                res = fn()
                report["tests"][name] = {"passed": True, "details": res}
            except Exception as exc:
                failed += 1
                report["tests"][name] = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}

    report["all_passed"] = failed == 0
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
