#!/usr/bin/env python3
"""Comprehensive offline self-test suite for ppt-710fbc72 Skill package."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import struct
import subprocess
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
import xml.etree.ElementTree as ET

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_and_audit_ppt import run_build_and_audit  # noqa: E402
from common import EMU_PER_INCH, dump_json_strict, load_json_strict  # noqa: E402
from inspect_and_plan import run_inspect  # noqa: E402
from pptx_ooxml import create_fallback_academic_template, inspect_pptx  # noqa: E402
from validate_output import validate_output  # noqa: E402

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}


def make_png(path: Path, width: int, height: int, rgb: tuple[int, int, int] = (30, 80, 160)) -> Path:
    """Create a valid minimal RGB PNG using pure stdlib zlib + struct."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw_rows = bytearray()
    row_bytes = bytes(rgb) * width
    for _ in range(height):
        raw_rows.append(0)  # filter type 0
        raw_rows.extend(row_bytes)

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows))
    png_bytes = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    path.write_bytes(png_bytes)
    return path


def make_template_with_sample_slide(out_path: Path) -> Path:
    """Create a realistic target template .pptx that includes a sample slide to be cleanly replaced."""
    create_fallback_academic_template(out_path, aspect_ratio="16:9")
    # Add 1 sample slide via python-pptx if available, else keep clean template
    try:
        from pptx import Presentation  # type: ignore

        prs = Presentation(str(out_path))
        s = prs.slides.add_slide(prs.slide_layouts[0])
        s.shapes.title.text = "TEMPLATE SAMPLE COVER (SHOULD BE REMOVED)"
        prs.save(str(out_path))
    except Exception:
        pass
    return out_path


def make_defective_starting_deck(out_path: Path, img_path: Path) -> Path:
    """Build a defective starting deck (tiny font, overflow, stretched image, missing notes, 2nd master)."""
    try:
        from pptx import Presentation  # type: ignore
        from pptx.util import Inches, Pt  # type: ignore

        prs = Presentation()
        prs.slide_width = Inches(10.0)
        prs.slide_height = Inches(7.5)  # 4:3 mismatch vs 16:9 target template!

        # Slide 1: Cover without notes
        s1 = prs.slides.add_slide(prs.slide_layouts[0])
        s1.shapes.title.text = "Catalytic CO2 Reduction on Cu-Pd Nanoalloys"
        s1.placeholders[1].text = "Draft Presentation"

        # Slide 2: Overflowing long text + tiny 7pt font + stretched 800x400 image inside square 2x4 box
        s2 = prs.slides.add_slide(prs.slide_layouts[1])
        s2.shapes.title.text = "Experimental Setup and Faradaic Efficiency"
        tf = s2.placeholders[1].text_frame
        tf.clear()
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = ("Long overflowing paragraph " * 35).strip()
        r.font.size = Pt(7)  # unreadable tiny font!
        # Intentionally distorted: 800x400 (2:1) placed in 2.0 x 4.0 (0.5:1) -> 75% distortion!
        s2.shapes.add_picture(str(img_path), Inches(7.2), Inches(1.5), Inches(2.0), Inches(4.0))

        # Slide 3: Method slide with speaker notes
        s3 = prs.slides.add_slide(prs.slide_layouts[1])
        s3.shapes.title.text = "Reaction Mechanism & Selectivity"
        s3.placeholders[1].text = "CO dimerization pathway favored at -1.05 V vs. RHE (FE = 74.2%)."
        s3.notes_slide.notes_text_frame.text = "Highlight selectivity shift at -1.05 V."

        out_path.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(out_path))
        return out_path
    except Exception:
        # Pure stdlib fallback starting deck if python-pptx absent
        create_fallback_academic_template(out_path, aspect_ratio="4:3")
        return out_path


class SkillSelfTests(unittest.TestCase):
    def test_01_end_to_end_dual_engine_paper_and_template(self) -> None:
        """Test paper + figure + template end-to-end under both python-pptx and pure-stdlib OOXML."""
        for force_stdlib in (False, True):
            with self.subTest(force_stdlib=force_stdlib):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    inp = root / "input"
                    work = root / "work"
                    out = root / "output"
                    inp.mkdir()

                    tpl = make_template_with_sample_slide(inp / "inst_template.pptx")
                    fig = make_png(inp / "fig1_architecture.png", 900, 450, (20, 90, 150))  # 2:1 wide image
                    (inp / "paper.md").write_text(
                        "# Cu-Pd Tandem Catalysts for CO2 Electroreduction\n\n"
                        "## 1. Introduction\n"
                        "Electrochemical CO2 reduction to C2+ products suffers from competing HER.\n\n"
                        "## 2. Methods\n"
                        "Fig. 1 shows the core-shell Cu-Pd architecture synthesized at 353 K.\n\n"
                        "## 3. Results\n"
                        "At -1.05 V vs. RHE, C2H4 Faradaic efficiency reached 74.2% over 120 h.\n\n"
                        "## 4. Limitations\n"
                        "Tested only in 0.1 M KHCO3 H-cell; industrial MEA stability remains unverified.\n",
                        encoding="utf-8",
                    )
                    (inp / "task.md").write_text(
                        "Audience: Electrochemistry seminar\n"
                        "Duration: 10 minutes\n"
                        "Slide count: 4 slides\n"
                        "Deliver `/app/output/adapted_deck.pptx`.\n",
                        encoding="utf-8",
                    )
                    dump_json_strict(
                        inp / "case.json",
                        {
                            "case_id": "case-paper-01",
                            "output_contract": {
                                "required_fields": ["case_id", "status", "pptx_path", "slide_map", "template_audit"],
                                "expected_files": ["/app/output/adapted_deck.pptx"],
                            },
                        },
                    )

                    intake = run_inspect(inp, work)
                    self.assertEqual(intake["case_id"], "case-paper-01")
                    self.assertEqual(intake["target_template"], "inst_template.pptx")
                    self.assertEqual(len(intake["sources"]), 1)
                    self.assertEqual(len(intake["figures"]), 1)

                    plan = {
                        "case_id": "case-paper-01",
                        "target_template": "inst_template.pptx",
                        "footer": "Seminar · Cu-Pd CO2RR",
                        "slides": [
                            {
                                "slide_number": 1,
                                "layout_role": "cover",
                                "title": "Cu-Pd Tandem Catalysts for CO2 Electroreduction",
                                "subtitle": "Electrochemistry Seminar (10 min)",
                                "bullets": [],
                                "figures": [],
                                "speaker_notes": "Introduce the CO2RR selectivity challenge.",
                                "evidence_anchors": ["paper.md#p1:L1-L4"],
                            },
                            {
                                "slide_number": 2,
                                "layout_role": "picture_with_caption",
                                "title": "Core-Shell Architecture (Fig. 1)",
                                "claim": "Synthesized at 353 K to promote CO spillover.",
                                "bullets": [
                                    "Core-shell Cu-Pd interface suppresses competing HER",
                                    "Synthesis temperature controlled at 353 K",
                                ],
                                "figures": [
                                    {
                                        "path": str(fig),
                                        "caption": "Fig. 1: Cu-Pd core-shell schematic [src: paper.md#p1:L7]",
                                        "source_anchor": "paper.md#p1:L7",
                                    }
                                ],
                                "speaker_notes": "Point out Fig. 1 morphology and spillover path.",
                                "evidence_anchors": ["paper.md#p1:L6-L8"],
                            },
                            {
                                "slide_number": 3,
                                "layout_role": "title_and_content",
                                "title": "Quantitative Performance",
                                "claim": "Achieves 74.2% C2H4 Faradaic efficiency at -1.05 V vs. RHE.",
                                "bullets": [
                                    "74.2% C2H4 Faradaic efficiency at -1.05 V vs. RHE",
                                    "Stable operation verified for 120 h",
                                ],
                                "figures": [],
                                "speaker_notes": "Report exact Faradaic efficiency and duration.",
                                "evidence_anchors": ["paper.md#p1:L9-L10"],
                            },
                            {
                                "slide_number": 4,
                                "layout_role": "title_and_content",
                                "title": "Scope & Limitations",
                                "claim": "Validated in 0.1 M KHCO3 H-cell only.",
                                "bullets": [
                                    "Electrolyte restricted to 0.1 M KHCO3 H-cell",
                                    "Industrial MEA high-current stability unverified",
                                ],
                                "figures": [],
                                "speaker_notes": "State boundary conditions explicitly.",
                                "evidence_anchors": ["paper.md#p1:L12-L13"],
                            },
                        ],
                    }
                    plan_path = work / "deck_plan.json"
                    dump_json_strict(plan_path, plan)

                    res = run_build_and_audit(
                        case_path=inp / "case.json",
                        intake_path=work / "intake_report.json",
                        plan_path=plan_path,
                        out_dir=out,
                        work_dir=work,
                        force_stdlib=force_stdlib,
                    )
                    self.assertEqual(res["slide_count"], 4)
                    self.assertTrue(res["template_audit"]["all_slides_inherit_template_master"])
                    self.assertEqual(res["template_audit"]["broken_relationships"], [])
                    self.assertEqual(res["figure_audit"]["embedded_image_count"], 1)
                    self.assertLessEqual(res["figure_audit"]["max_aspect_distortion_pct"], 0.2)
                    self.assertEqual(res["layout_audit"]["footer_consistency_rate"], 1.0)
                    self.assertEqual(res["layout_audit"]["speaker_notes_coverage_rate"], 1.0)

                    # Cross-inspect with OOXML inspector (and python-pptx if installed) to ensure zero corruption
                    out_pptx = out / "adapted_deck.pptx"
                    self.assertTrue(out_pptx.exists())
                    insp = inspect_pptx(out_pptx)
                    self.assertTrue(insp["valid"])
                    self.assertEqual(insp["slide_count"], 4)
                    self.assertEqual(insp["slide_size"]["aspect_ratio"], "16:9")
                    self.assertNotIn("TEMPLATE SAMPLE COVER", insp["slides"][0]["title"])
                    if force_stdlib:
                        try:
                            from pptx import Presentation  # type: ignore

                            p_check = Presentation(str(out_pptx))
                            self.assertEqual(len(p_check.slides), 4)
                        except ImportError:
                            pass

                    # Validate output contract
                    val = validate_output(inp / "case.json", out / "result.json", inp / "task.md", strict=True)
                    self.assertTrue(val["valid"], f"Validation errors: {val['errors']}")

    def test_02_starting_deck_migration_and_defect_repair(self) -> None:
        """Migrate a defective 4:3 starting deck onto a 16:9 target template and repair all defects."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()

            make_template_with_sample_slide(inp / "target_template.pptx")
            bad_img = make_png(inp / "raw_fig.png", 800, 400, (160, 50, 50))
            make_defective_starting_deck(inp / "draft_deck.pptx", bad_img)
            (inp / "task.md").write_text("Migrate draft_deck.pptx into target_template.pptx (16:9).", encoding="utf-8")
            dump_json_strict(inp / "case.json", {"case_id": "case-migrate-02"})

            intake = run_inspect(inp, work)
            self.assertEqual(intake["target_template"], "target_template.pptx")
            self.assertEqual(intake["starting_deck"], "draft_deck.pptx")
            sa = intake["starting_deck_audit"]
            self.assertTrue(sa["present"])
            self.assertGreaterEqual(sa["slide_count"], 1)

            # Auto-adapt skeleton and verify clean 16:9 master inheritance + 0% image distortion
            skel_path = work / "deck_plan_skeleton.json"
            skel = load_json_strict(skel_path)
            for s in skel["slides"]:
                # Shorten overflowing paragraph & ensure notes on every slide
                s["bullets"] = [b[:90] for b in s.get("bullets", [])][:4]
                if not s.get("speaker_notes"):
                    s["speaker_notes"] = f"Narrate slide {s['slide_number']} cleanly."
            dump_json_strict(work / "deck_plan.json", skel)

            res = run_build_and_audit(
                case_path=inp / "case.json",
                intake_path=work / "intake_report.json",
                plan_path=work / "deck_plan.json",
                out_dir=out,
                work_dir=work,
            )
            self.assertTrue(res["template_audit"]["all_slides_inherit_template_master"])
            self.assertEqual(res["template_audit"]["aspect_ratio"], "16:9")
            self.assertEqual(res["layout_audit"]["tiny_font_slides"], [])
            self.assertLessEqual(res["figure_audit"]["max_aspect_distortion_pct"], 0.2)
            self.assertEqual(res["layout_audit"]["speaker_notes_coverage_rate"], 1.0)

    def test_03_auto_split_and_dynamic_output_contract(self) -> None:
        """Test allow_auto_split pagination and JSON Schema output_contract with custom filenames."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()

            make_template_with_sample_slide(inp / "template.pptx")
            (inp / "notes.txt").write_text("Line 1: Experiment A\nLine 2: Experiment B\n", encoding="utf-8")
            (inp / "task.md").write_text("Deliver /app/output/custom_talk.pptx", encoding="utf-8")
            dump_json_strict(
                inp / "case.json",
                {
                    "case_id": "case-dyn-03",
                    "output_contract": {
                        "type": "object",
                        "required": ["case_id", "status", "custom_summary", "speaker_notes_list"],
                        "properties": {
                            "case_id": {"type": "string"},
                            "status": {"type": "string"},
                            "custom_summary": {"type": "string"},
                            "speaker_notes_list": {"type": "array"},
                        },
                        "expected_files": ["/app/output/custom_talk.pptx"],
                    },
                },
            )
            run_inspect(inp, work)
            plan = {
                "case_id": "case-dyn-03",
                "allow_auto_split": True,
                "slides": [
                    {
                        "slide_number": 1,
                        "layout_role": "title_and_content",
                        "title": "Long List Split Demo",
                        "bullets": [f"Verified finding item {i} with exact bound" for i in range(1, 9)],
                        "speaker_notes": "Walk through all 8 findings across split slides.",
                        "evidence_anchors": ["notes.txt#p1:L1-L2"],
                    }
                ],
            }
            dump_json_strict(work / "deck_plan.json", plan)
            dump_json_strict(work / "extra_fields.json", {"custom_summary": "Verified custom summary field."})

            res = run_build_and_audit(
                case_path=inp / "case.json",
                intake_path=work / "intake_report.json",
                plan_path=work / "deck_plan.json",
                out_dir=out,
                work_dir=work,
                extra_fields_path=work / "extra_fields.json",
            )
            self.assertEqual(res["slide_count"], 2)  # 8 bullets split into 5 + 3!
            self.assertTrue((out / "custom_talk.pptx").exists())
            self.assertEqual(res["custom_summary"], "Verified custom summary field.")
            val = validate_output(inp / "case.json", out / "result.json", inp / "task.md", strict=True)
            self.assertTrue(val["valid"], f"Errors: {val['errors']}")

    def test_04_exceptions_and_anti_fabrication_validator(self) -> None:
        """Test encrypted PDF detection, missing template fallback, empty failure, and validator traps."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp = root / "input"
            work = root / "work"
            out = root / "output"
            inp.mkdir()

            # Encrypted PDF stub + no template
            (inp / "locked.pdf").write_bytes(b"%PDF-1.5\n1 0 obj << /Encrypt 2 0 R >> endobj\n%%EOF\n")
            (inp / "task.md").write_text("Create slides from locked.pdf", encoding="utf-8")
            dump_json_strict(inp / "case.json", {"case_id": "case-exc-04"})

            intake = run_inspect(inp, work)
            self.assertIn("no_template_pptx_in_input", intake["anomalies"])
            self.assertIn("encrypted_pdf", intake["sources"][0]["anomalies"])

            # Missing plan -> honest failed status
            res_fail = run_build_and_audit(
                case_path=inp / "case.json",
                intake_path=work / "intake_report.json",
                plan_path=work / "nonexistent_plan.json",
                out_dir=out,
                work_dir=work,
            )
            self.assertEqual(res_fail["status"], "failed")
            val_fail = validate_output(inp / "case.json", out / "result.json")
            self.assertTrue(val_fail["valid"])

            # Adversarial validator rejections: placeholder token, NaN, false completed without render
            bad_res = {
                "case_id": "case-exc-04",
                "status": "completed",
                "sources": ["locked.pdf"],
                "uncertainty": [],
                "change_records": [],
                "pptx_path": "/app/output/missing.pptx",
                "render_audit": {"status": "skipped_tool_missing"},
                "notes": "TODO fill later",
            }
            bad_path = out / "bad_result.json"
            bad_path.write_text(json.dumps(bad_res), encoding="utf-8")
            v_bad = validate_output(inp / "case.json", bad_path)
            self.assertFalse(v_bad["valid"])
            self.assertGreaterEqual(len(v_bad["errors"]), 3)

            # Non-finite NaN rejection
            nan_path = out / "nan_result.json"
            nan_path.write_text('{"case_id": "case-exc-04", "status": "failed", "x": NaN}', encoding="utf-8")
            v_nan = validate_output(inp / "case.json", nan_path)
            self.assertFalse(v_nan["valid"])

    def test_05_package_hygiene_and_cli_invocation(self) -> None:
        """Verify Harbor packaging rules, whitelist, UTF-8, GITHUB_URL.txt, SUBMISSION.md, and CLI exit."""
        files = [p for p in SKILL_ROOT.rglob("*") if p.is_file()]
        self.assertLessEqual(len(files), 45)
        self.assertGreaterEqual(len(files), 8)

        total_bytes = 0
        for p in files:
            self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
            self.assertNotIn("__pycache__", p.parts, f"__pycache__ forbidden: {p}")
            self.assertIn(p.suffix.lower(), ALLOWED_EXTS, f"Disallowed extension: {p}")
            sz = p.stat().st_size
            self.assertLess(sz, 500 * 1024, f"File exceeds 500KB: {p}")
            total_bytes += sz
            # Must decode cleanly as UTF-8 with no NUL bytes
            raw = p.read_bytes()
            self.assertNotIn(b"\x00", raw, f"Binary NUL byte in {p}")
            txt = raw.decode("utf-8")
            self.assertFalse(re.search(r"sk-[A-Za-z0-9]{20,}", txt), f"Potential secret in {p}")

        self.assertLess(total_bytes, 1_800_000)

        # SKILL.md frontmatter + line length check
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_md.startswith("---\n"))
        self.assertIn("name:", skill_md[:300])
        self.assertIn("description:", skill_md[:600])
        line_cnt = len(skill_md.splitlines())
        self.assertGreaterEqual(line_cnt, 110)
        self.assertLessEqual(line_cnt, 180)

        # GITHUB_URL.txt exact line 1
        gh = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            gh[0].strip(),
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/ppt-710fbc72",
        )

        # SUBMISSION.md exact three sections
        sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for sec in ("## 好任务", "## 好作品", "## 好效果"):
            self.assertIn(sec, sub_md)

        # Subprocess CLI smoke check from a separate cwd (verifying path-independence)
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            inp = tpath / "in"
            wrk = tpath / "wrk"
            out = tpath / "out"
            inp.mkdir()
            make_template_with_sample_slide(inp / "tpl.pptx")
            (inp / "src.md").write_text("# Sample Title\nKey finding: accuracy = 96.4%.\n", encoding="utf-8")
            (inp / "task.md").write_text("Generate 2 slides.", encoding="utf-8")
            dump_json_strict(inp / "case.json", {"case_id": "cli-smoke-05"})

            p1 = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "inspect_and_plan.py"),
                 "--input-dir", str(inp), "--work-dir", str(wrk)],
                cwd=str(tpath),
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)

            p2 = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "build_and_audit_ppt.py"),
                 "--case", str(inp / "case.json"),
                 "--intake", str(wrk / "intake_report.json"),
                 "--auto-adapt",
                 "--out-dir", str(out),
                 "--work-dir", str(wrk)],
                cwd=str(tpath),
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)

            p3 = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "validate_output.py"),
                 "--case", str(inp / "case.json"),
                 "--task", str(inp / "task.md"),
                 "--result", str(out / "result.json"),
                 "--strict"],
                cwd=str(tpath),
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
