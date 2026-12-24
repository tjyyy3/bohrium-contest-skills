#!/usr/bin/env python3
"""Offline self-test suite for ppt-c7b80f0d Skill package."""
import sys

sys.dont_write_bytecode = True

import json
import os
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from common import ALLOWED_PACKAGE_EXTS, write_json  # noqa: E402
from intake_paper_and_template import run_intake  # noqa: E402
from build_and_audit_deck import run_build_and_audit  # noqa: E402
from ooxml_pptx import inspect_pptx  # noqa: E402
from validate_output import audit_and_validate  # noqa: E402


def _make_solid_png(path: Path, width: int = 320, height: int = 200, rgb=(27, 54, 93)) -> None:
    """Create a valid minimal RGB PNG using pure Python stdlib."""
    raw_rows = []
    row_bytes = bytes([rgb[0], rgb[1], rgb[2]]) * width
    for _ in range(height):
        raw_rows.append(b"\x00" + row_bytes)
    compressed = zlib.compress(b"".join(raw_rows), level=6)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")
    path.write_bytes(png_bytes)


def _create_sample_paper(input_dir: Path, include_fig_png: bool = True) -> None:
    (input_dir / "case.json").write_text(json.dumps({
        "case_id": "test-case-001",
        "audience": "AI Systems Lab Seminar",
        "duration_minutes": 10,
        "max_slides": 6,
        "language": "en",
        "output_contract": {
            "required_fields": ["case_id", "status", "output_pptx", "evidence_map", "render_report"],
            "required_files": ["presentation.pptx", "evidence_map.json"],
        },
    }, indent=2), encoding="utf-8")

    (input_dir / "task.md").write_text(
        "# Task\nConvert the supplied paper into an editable 6-slide academic presentation for a 10-minute group seminar.\n",
        encoding="utf-8",
    )

    paper_md = "\f".join([
        (
            "# Sparse Routing for Low-Latency Edge Inference\n\n"
            "## 1. Introduction\n"
            "Dense transformer blocks incur 42.5 ms latency on edge CPUs, blocking real-time deployment.\n"
            "Figure 1: Overview schematic of the two-stage sparse router architecture.\n\n"
            "## 2. Method\n"
            "Our Dynamic Gate prunes 65.0% of attention heads per token without retraining.\n"
        ),
        (
            "## 3. Experimental Results\n"
            "On ImageNet-1K, Dynamic Gate achieves 81.6% top-1 accuracy at 14.2 ms latency, outperforming Static Pruning (78.1% at 19.8 ms, p < 0.01).\n"
            "Figure 2: Measured latency vs. top-1 accuracy across edge devices (N = 50000 validation images).\n"
            "Table 1: Edge inference benchmark on Cortex-A78.\n"
            "| Method | Top-1 (%) | Latency (ms) |\n"
            "|---|---|---|\n"
            "| Static Pruning | 78.1% | 19.8 ms |\n"
            "| Dynamic Gate (Ours) | 81.6% | 14.2 ms |\n\n"
            "## 4. Limitations\n"
            "Latency gains shrink on batch sizes > 16 due to irregular memory gather overhead.\n"
        ),
    ])
    (input_dir / "paper.md").write_text(paper_md, encoding="utf-8")
    if include_fig_png:
        _make_solid_png(input_dir / "fig2_plot.png", 400, 240, (15, 118, 110))


def _valid_deck_plan(input_dir: Path, template_mode: str = "clean_master", template_path: str = "", out_name: str = "presentation.pptx") -> dict:
    fig_path = str(input_dir / "fig2_plot.png")
    return {
        "deck_meta": {
            "title": "Sparse Routing for Edge Inference",
            "audience": "AI Systems Lab Seminar",
            "duration_min": 10,
            "max_slides": 6,
            "language": "en",
            "template_mode": template_mode,
            "template_path": template_path,
            "output_pptx_name": out_name,
        },
        "change_records": ["Authored 5-slide structured narrative from paper.md pages 1-2."],
        "slides": [
            {
                "slide_number": 1,
                "role": "title",
                "claim_title": "Sparse Routing Cuts Edge Inference Latency Without Retraining",
                "bullets": ["Dynamic Gate Architecture", "AI Systems Lab Seminar — 10 min"],
                "speaker_notes": "Welcome everyone. Today I will walk through how dynamic head pruning reduces edge CPU latency from 42.5 ms to 14.2 ms.",
                "evidence_anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "section": "1. Introduction",
                        "verbatim_quote": "Dense transformer blocks incur 42.5 ms latency on edge CPUs",
                        "claim_type": "background",
                    }
                ],
            },
            {
                "slide_number": 2,
                "role": "method",
                "claim_title": "Two-Stage Dynamic Gate Prunes 65.0% of Heads (Fig. 1)",
                "bullets": [
                    "Dense transformers stall at 42.5 ms latency on edge CPUs.",
                    "Dynamic Gate drops 65.0% of attention heads per token without retraining.",
                ],
                "visual": {"ref_id": "Fig. 1", "kind": "schematic"},
                "speaker_notes": "Unlike static pruning, routing happens token-by-token. Emphasize that Fig. 1 is a conceptual schematic; quantitative accuracy numbers follow on the next slide.",
                "evidence_anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 1,
                        "figure_or_table_id": "Fig. 1",
                        "verbatim_quote": "Our Dynamic Gate prunes 65.0% of attention heads per token without retraining",
                        "claim_type": "schematic",
                    }
                ],
            },
            {
                "slide_number": 3,
                "role": "experiments_results",
                "claim_title": "Dynamic Gate Reaches 81.6% Accuracy at 14.2 ms (Fig. 2)",
                "bullets": [
                    "Achieves 81.6% top-1 accuracy at 14.2 ms on ImageNet-1K.",
                    "Beats Static Pruning (78.1% at 19.8 ms, p < 0.01).",
                ],
                "visual": {
                    "ref_id": "Fig. 2",
                    "kind": "experimental_data",
                    "image_path": fig_path,
                    "caption_note": "Fig. 2: Latency vs. Top-1 accuracy (N = 50000 validation images).",
                },
                "speaker_notes": "Point out the Pareto shift on Cortex-A78: we gain +3.5 percentage points over static pruning while cutting latency by 5.6 ms.",
                "evidence_anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 2,
                        "figure_or_table_id": "Fig. 2",
                        "verbatim_quote": "Dynamic Gate achieves 81.6% top-1 accuracy at 14.2 ms latency",
                        "claim_type": "authors_result",
                    }
                ],
            },
            {
                "slide_number": 4,
                "role": "experiments_results",
                "claim_title": "Cortex-A78 Benchmark Summary Confirms Speedup (Table 1)",
                "bullets": [
                    "Measured on Cortex-A78 across N = 50000 validation images.",
                    "14.2 ms vs. 19.8 ms static baseline (p < 0.01).",
                ],
                "table": {
                    "headers": ["Method", "Top-1 (%)", "Latency (ms)"],
                    "rows": [
                        ["Static Pruning", "78.1%", "19.8 ms"],
                        ["Dynamic Gate (Ours)", "81.6%", "14.2 ms"],
                    ],
                },
                "speaker_notes": "Keep Table 1 brief in talk: highlight that baseline numbers come from the same Cortex-A78 hardware harness.",
                "evidence_anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 2,
                        "figure_or_table_id": "Table 1",
                        "verbatim_quote": "outperforming Static Pruning (78.1% at 19.8 ms, p < 0.01)",
                        "claim_type": "authors_result",
                    }
                ],
            },
            {
                "slide_number": 5,
                "role": "limitations_conclusion",
                "claim_title": "Scope Boundary: Gains Shrink Above Batch Size 16",
                "bullets": [
                    "Irregular memory gather limits speedup when batch size > 16.",
                    "Best suited for batch-1 real-time edge CPU inference.",
                ],
                "speaker_notes": "Be upfront about Section 4 limitations during Q&A: batched server GPUs will not see the same memory savings.",
                "evidence_anchors": [
                    {
                        "source_file": "paper.md",
                        "page": 2,
                        "section": "4. Limitations",
                        "verbatim_quote": "Latency gains shrink on batch sizes > 16 due to irregular memory gather overhead",
                        "claim_type": "limitation",
                    }
                ],
            },
        ],
    }


def test_01_end_to_end_python_pptx() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        _create_sample_paper(in_dir)
        manifest = run_intake(in_dir, work_dir)
        assert manifest["case_id"] == "test-case-001"
        assert (work_dir / "source_index.md").exists()
        assert (work_dir / "result_skeleton.json").exists()

        write_json(work_dir / "deck_plan.json", _valid_deck_plan(in_dir))
        rep = run_build_and_audit(in_dir, work_dir, out_dir, engine="python-pptx", strict=True)
        assert rep["passed"], f"Expected pass, got: {rep}"
        assert rep["slide_count"] == 5
        assert (out_dir / "presentation.pptx").exists()
        assert (out_dir / "evidence_map.json").exists()
        assert (out_dir / "qa_report.md").exists()
        from pptx import Presentation
        prs = Presentation(str(out_dir / "presentation.pptx"))
        assert len(prs.slides) == 5
        assert prs.slides[2].notes_slide.notes_text_frame.text.strip() != ""
    return "PASS (5 slides built with python-pptx, embedded PNG + Table, 0 findings)"


def test_02_pure_stdlib_ooxml_fallback() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        _create_sample_paper(in_dir)
        run_intake(in_dir, work_dir)
        write_json(work_dir / "deck_plan.json", _valid_deck_plan(in_dir))
        rep = run_build_and_audit(in_dir, work_dir, out_dir, engine="stdlib", strict=True)
        assert rep["passed"], f"Stdlib engine failed: {rep}"
        # Verify python-pptx opens and edits the pure-stdlib OOXML output cleanly!
        from pptx import Presentation
        prs = Presentation(str(out_dir / "presentation.pptx"))
        assert len(prs.slides) == 5
        assert "81.6%" in "\n".join(shp.text for shp in prs.slides[2].shapes if shp.has_text_frame)
        assert prs.slides[3].shapes
        assert "Pareto" in prs.slides[2].notes_slide.notes_text_frame.text
    return "PASS (pure-stdlib OOXML deck validated & opened cleanly by python-pptx)"


def test_03_template_and_starting_deck_adaptation() -> str:
    from pptx import Presentation
    from pptx.util import Inches
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        _create_sample_paper(in_dir)

        # Build a custom starting deck with 6 existing slides & single content layout
        tpl_path = in_dir / "starting_deck.pptx"
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        for i in range(6):
            s = prs.slides.add_slide(prs.slide_layouts[0 if i == 0 else 1])
            if s.shapes.title:
                s.shapes.title.text = f"Old Slide {i + 1}"
        prs.save(str(tpl_path))

        manifest = run_intake(in_dir, work_dir)
        assert len(manifest["pptx_templates"]) == 1
        assert manifest["pptx_templates"][0]["role_hint"] == "starting_deck"

        write_json(work_dir / "deck_plan.json", _valid_deck_plan(in_dir, template_mode="adapt_starting", template_path="starting_deck.pptx"))
        rep = run_build_and_audit(in_dir, work_dir, out_dir, engine="python-pptx", strict=True)
        assert rep["passed"], f"Template adapt failed: {rep}"
        prs_out = Presentation(str(out_dir / "presentation.pptx"))
        assert len(prs_out.slides) == 5

        # Also test stdlib template-preserving path!
        out_dir2 = root / "output_stdlib"
        write_json(work_dir / "deck_plan.json", _valid_deck_plan(in_dir, template_mode="from_template", template_path="starting_deck.pptx"))
        rep2 = run_build_and_audit(in_dir, work_dir, out_dir2, engine="stdlib", strict=True)
        assert rep2["passed"], f"Stdlib template adapt failed: {rep2}"
        insp = inspect_pptx(out_dir2 / "presentation.pptx")
        assert insp["valid"] and insp["existing_slide_count"] == 5
    return "PASS (starting_deck & template modes verified on both engines)"


def test_04_pdf_two_column_and_figure_extraction() -> str:
    import fitz
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        img_path = root / "fig_src.png"
        _make_solid_png(img_path, 360, 220, (37, 99, 235))

        pdf_path = in_dir / "paper.pdf"
        doc = fitz.open()
        p1 = doc.new_page(width=612, height=792)
        p1.insert_text((50, 50), "Two-Column Scientific Paper Title", fontsize=15)
        p1.insert_text((50, 95), "1. Introduction\nLeft column explains baseline latency 42.5 ms.\nFigure 1: Architecture schematic overview.", fontsize=10)
        p1.insert_text((320, 95), "2. Results\nRight column shows 94.2% accuracy with p < 0.001.\nFigure 2: Measured benchmark plot.", fontsize=10)
        p1.insert_image(fitz.Rect(320, 170, 540, 310), filename=str(img_path))
        doc.save(str(pdf_path))
        doc.close()

        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "pdf-case-01",
            "max_slides": 4,
            "output_contract": {"required_fields": ["case_id", "status", "output_pptx"]},
        }), encoding="utf-8")
        (in_dir / "task.md").write_text("Create a 3-slide presentation from paper.pdf.", encoding="utf-8")

        manifest = run_intake(in_dir, work_dir)
        assert manifest["sources"][0]["page_count"] == 1
        assert len(manifest["extracted_images"]) >= 1
        extracted_img = manifest["extracted_images"][0]["image_path"]

        plan = {
            "deck_meta": {"title": "Two-Column Paper", "max_slides": 4, "output_pptx_name": "presentation.pptx"},
            "slides": [
                {
                    "slide_number": 1,
                    "role": "title",
                    "claim_title": "Two-Column Scientific Paper Summary",
                    "bullets": ["PDF Extraction Verified"],
                    "speaker_notes": "Opening context on baseline latency problem.",
                    "evidence_anchors": [{"source_file": "paper.pdf", "page": 1, "verbatim_quote": "Two-Column Scientific Paper Title", "claim_type": "background"}],
                },
                {
                    "slide_number": 2,
                    "role": "experiments_results",
                    "claim_title": "Method Achieves 94.2% Accuracy (Fig. 2)",
                    "bullets": ["Baseline latency is 42.5 ms.", "Proposed method reaches 94.2% accuracy (p < 0.001)."],
                    "visual": {"ref_id": "Fig. 2", "kind": "experimental_data", "image_path": extracted_img, "caption_note": "Fig. 2 extracted from PDF"},
                    "speaker_notes": "Walk through the extracted Fig. 2 measurement and note statistical significance p < 0.001.",
                    "evidence_anchors": [{"source_file": "paper.pdf", "page": 1, "figure_or_table_id": "Fig. 2", "verbatim_quote": "Right column shows 94.2% accuracy", "claim_type": "authors_result"}],
                },
            ],
        }
        write_json(work_dir / "deck_plan.json", plan)
        rep = run_build_and_audit(in_dir, work_dir, out_dir, strict=True)
        assert rep["passed"], f"PDF pipeline failed: {rep}"
    return "PASS (PDF 2-column reading + embedded image extraction + PPTX build)"


def test_05_ablation_and_trap_detection() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        _create_sample_paper(in_dir)
        run_intake(in_dir, work_dir)

        bad_plan = _valid_deck_plan(in_dir)
        bad_plan["deck_meta"]["max_slides"] = 3  # 5 slides > max 3 -> SLIDE_COUNT_EXCEEDED
        # Slide 2: cite non-existent Fig. 9 + schematic quantitative claim
        bad_plan["slides"][1]["claim_title"] = "Method Outperforms All Baselines by 99.8% (Fig. 9)"
        bad_plan["slides"][1]["bullets"] = ["Achieves 99.8% accuracy in Fig. 9."]
        # Slide 3: repetitive speaker notes matching bullets
        bad_plan["slides"][2]["speaker_notes"] = " ".join(bad_plan["slides"][2]["bullets"])

        write_json(work_dir / "deck_plan.json", bad_plan)
        rep_bad = run_build_and_audit(in_dir, work_dir, out_dir, strict=True)
        codes = {f["code"] for f in rep_bad["findings"]}
        assert not rep_bad["passed"]
        assert "SLIDE_COUNT_EXCEEDED" in codes
        assert "PHANTOM_FIGURE_OR_TABLE_REF" in codes
        assert "UNGROUNDED_NUMBER" in codes
        assert "SPEAKER_NOTES_REPETITIVE" in codes
        assert "SCHEMATIC_AS_EXPERIMENTAL_DATA" in codes
        res_bad = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res_bad["status"] == "partial"

        # Inject synthetic geometry overflow & overlap to verify layout detector
        geom = json.loads((work_dir / "build_report.json").read_text(encoding="utf-8"))
        geom["slides_geometry"][1]["shapes"].append({"kind": "body", "text": "Line\n" * 35, "font_pt": 14.0, "x_pt": 44.0, "y_pt": 30.0, "w_pt": 300.0, "h_pt": 80.0})
        write_json(work_dir / "build_report.json", geom)
        rep_geom = audit_and_validate(in_dir, work_dir, out_dir, strict=True)
        g_codes = {f["code"] for f in rep_geom["findings"]}
        assert "TEXT_OVERFLOW" in g_codes
        assert "SHAPE_OVERLAP" in g_codes
    return f"PASS (traps caught: {sorted(codes | {'TEXT_OVERFLOW', 'SHAPE_OVERLAP'})})"


def test_06_encrypted_pdf_and_missing_inputs() -> str:
    import fitz
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({"case_id": "enc-01", "output_contract": {"required_fields": ["case_id", "status"]}}), encoding="utf-8")
        doc = fitz.open()
        p = doc.new_page()
        p.insert_text((72, 72), "Secret content")
        doc.save(str(in_dir / "locked.pdf"), encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
        doc.close()

        manifest = run_intake(in_dir, work_dir)
        assert any("encrypted_pdf" in a for a in manifest["anomalies"])

        # Build honest refusal/cannot_determine result
        plan = {
            "deck_meta": {"title": "Blocked Encrypted Input", "output_pptx_name": "presentation.pptx"},
            "slides": [{
                "slide_number": 1,
                "role": "title",
                "claim_title": "Cannot Generate Deck: Source PDF Is Encrypted",
                "bullets": ["locked.pdf requires a password; contents were not guessed."],
                "speaker_notes": "Encrypted source reported honestly.",
                "evidence_anchors": [],
                "uncertainty": ["encrypted_pdf:locked.pdf"],
            }],
        }
        write_json(work_dir / "deck_plan.json", plan)
        rep = run_build_and_audit(in_dir, work_dir, out_dir, strict=False)
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "cannot_determine"
        assert any("encrypted_pdf" in u for u in res["uncertainty"])
        assert rep["counts"]["CRITICAL"] == 0
    return "PASS (encrypted PDF detected without bypass; honest status='cannot_determine')"


def test_07_dynamic_output_contract() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir, work_dir, out_dir = root / "input", root / "work", root / "output"
        in_dir.mkdir()
        _create_sample_paper(in_dir)
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "dyn-99",
            "max_slides": 6,
            "output_contract": {
                "required_fields": ["case_id", "status", "custom_summary", "output_pptx"],
                "required_files": ["talk_deck.pptx", "evidence_map.md"],
            },
        }), encoding="utf-8")
        run_intake(in_dir, work_dir)
        plan = _valid_deck_plan(in_dir, out_name="talk_deck.pptx")
        write_json(work_dir / "deck_plan.json", plan)

        # Missing custom_summary should fail strict validation
        rep_fail = run_build_and_audit(in_dir, work_dir, out_dir, strict=True)
        assert not rep_fail["passed"]
        assert "MISSING_CONTRACT_FIELD" in {f["code"] for f in rep_fail["findings"]}

        # Provide extra_fields.json -> pass
        write_json(work_dir / "extra_fields.json", {"custom_summary": "5-slide grounded talk deck"})
        rep_ok = run_build_and_audit(in_dir, work_dir, out_dir, strict=True)
        assert rep_ok["passed"], f"Expected pass after extra_fields: {rep_ok}"
        assert (out_dir / "talk_deck.pptx").exists()
    return "PASS (dynamic output_contract fields & custom filename enforced)"


def test_08_package_hygiene() -> str:
    files = []
    total_bytes = 0
    for p in SKILL_ROOT.rglob("*"):
        if p.is_symlink():
            raise AssertionError(f"Symlink disallowed: {p}")
        if p.is_dir():
            if p.name in ("__pycache__", ".pytest_cache"):
                raise AssertionError(f"Cache dir disallowed: {p}")
            continue
        ext = p.suffix.lower()
        if ext not in ALLOWED_PACKAGE_EXTS:
            raise AssertionError(f"Disallowed extension in package: {p}")
        sz = p.stat().st_size
        if sz > 500 * 1024:
            raise AssertionError(f"File exceeds 500KB: {p} ({sz})")
        p.read_text(encoding="utf-8")  # strict UTF-8 check
        files.append(p)
        total_bytes += sz

    assert len(files) <= 45, f"Too many files: {len(files)}"
    assert total_bytes < int(1.8 * 1024 * 1024), f"Total size too large: {total_bytes}"

    skill_lines = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert skill_lines[0].strip() == "---" and any(l.startswith("name:") for l in skill_lines[:8]) and any(l.startswith("description:") for l in skill_lines[:8])
    assert 110 <= len(skill_lines) <= 180, f"SKILL.md lines={len(skill_lines)} outside 110-180"

    gh_url = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
    assert gh_url == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/ppt-c7b80f0d"

    sub_txt = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec in ("好任务", "好作品", "好效果"):
        assert sec in sub_txt, f"SUBMISSION.md missing section {sec}"

    return f"PASS ({len(files)} clean UTF-8 files, {total_bytes} bytes, SKILL.md={len(skill_lines)} lines)"


def main() -> int:
    tests = [
        ("test_01_end_to_end_python_pptx", test_01_end_to_end_python_pptx),
        ("test_02_pure_stdlib_ooxml_fallback", test_02_pure_stdlib_ooxml_fallback),
        ("test_03_template_and_starting_deck_adaptation", test_03_template_and_starting_deck_adaptation),
        ("test_04_pdf_two_column_and_figure_extraction", test_04_pdf_two_column_and_figure_extraction),
        ("test_05_ablation_and_trap_detection", test_05_ablation_and_trap_detection),
        ("test_06_encrypted_pdf_and_missing_inputs", test_06_encrypted_pdf_and_missing_inputs),
        ("test_07_dynamic_output_contract", test_07_dynamic_output_contract),
        ("test_08_package_hygiene", test_08_package_hygiene),
    ]
    passed = 0
    for name, fn in tests:
        res = fn()
        print(f"[PASS] {name}: {res}")
        passed += 1
    print(f"\nSUMMARY: {passed}/{len(tests)} tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
