#!/usr/bin/env python3
"""Offline self-test and package hygiene suite for ppt-6ad93034."""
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

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from layout_audit import audit_pptx_deck
from material_parser import extract_output_contract
from ooxml_pptx import HAS_PYTHON_PPTX, build_or_edit_pptx, inspect_pptx
from ppt_workflow import cmd_finalize, cmd_prepare
from validate_output import validate_output

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)


def _make_png_bytes(width: int, height: int, rgb: tuple = (15, 118, 110)) -> bytes:
    """Create a minimal valid RGBA/RGB PNG using stdlib zlib only."""
    r, g, b = rgb
    raw_row = b"\x00" + bytes([r, g, b]) * width
    raw = raw_row * height

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _run_cli(args: list, cwd: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "ppt_workflow.py")] + args,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _run_inprocess_prepare(case_p: Path, input_dir: Path, work_dir: Path, task_p: Path = None) -> int:
    import argparse
    return cmd_prepare(argparse.Namespace(
        case=str(case_p),
        task=str(task_p) if task_p else str(input_dir / "task.md"),
        input_dir=str(input_dir),
        work_dir=str(work_dir),
    ))


def _run_inprocess_finalize(case_p: Path, work_dir: Path, out_dir: Path, plan_p: Path = None, skip_render: bool = True) -> int:
    import argparse
    return cmd_finalize(argparse.Namespace(
        case=str(case_p),
        input_dir=None,
        work_dir=str(work_dir),
        out_dir=str(out_dir),
        plan=str(plan_p) if plan_p else str(work_dir / "slide_plan.json"),
        skip_render=skip_render,
    ))


class TestPPTWorkflow(unittest.TestCase):
    def test_01_generate_from_scratch_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            in_dir = root / "input"
            work_dir = root / "work"
            out_dir = root / "output"
            in_dir.mkdir()
            work_dir.mkdir()

            (in_dir / "case.json").write_text(
                json.dumps({
                    "case_id": "CASE-GEN-01",
                    "mode": "generate",
                    "target_slide_count": 3,
                    "audience": "research seminar",
                    "duration_minutes": 8,
                    "output_contract": [
                        "case_id",
                        "status",
                        "editable_source",
                        "export_artifact",
                        "content_map",
                        "compliance_checks",
                        "exceptions",
                    ],
                }),
                encoding="utf-8",
            )
            (in_dir / "task.md").write_text("Create a 3-slide research seminar deck.", encoding="utf-8")
            (in_dir / "paper.md").write_text(
                "# Fast Catalyst Screening\nTested n=120 samples; achieved 94.2% accuracy vs 88.5% baseline (Fig. 1, Table 1).\n",
                encoding="utf-8",
            )
            (in_dir / "fig1.png").write_bytes(_make_png_bytes(160, 100))

            p1 = _run_cli(
                ["prepare", "--case", str(in_dir / "case.json"), "--task", str(in_dir / "task.md"), "--input-dir", str(in_dir), "--work-dir", str(work_dir)],
                cwd=work_dir,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr + p1.stdout)
            self.assertTrue((work_dir / "material_brief.md").exists())
            self.assertTrue((work_dir / "slide_plan_template.json").exists())

            plan = {
                "case_id": "CASE-GEN-01",
                "mode": "generate",
                "target_slide_count": 3,
                "slides": [
                    {
                        "slide_no": 1,
                        "role": "title",
                        "layout": "title",
                        "title": "Fast Catalyst Screening",
                        "subtitle": "Research Seminar (8 min) | n=120",
                        "footer": "CASE-GEN-01",
                        "notes": "Introduce the screening problem and 8-minute structure.",
                        "evidence_sources": ["paper.md#L1"],
                    },
                    {
                        "slide_no": 2,
                        "role": "method",
                        "layout": "title_and_content",
                        "title": "Screening Pipeline & Fig. 1",
                        "bullets": [
                            "Evaluated on n=120 catalyst candidates",
                            "Achieved 94.2% accuracy (vs 88.5% baseline)",
                        ],
                        "images": [{"path": "fig1.png", "caption": "Fig. 1: Screening curve (paper.md)"}],
                        "footer": "CASE-GEN-01",
                        "notes": "Explain Fig. 1 and contrast 94.2% vs 88.5%.",
                        "evidence_sources": ["paper.md#L2", "fig1.png"],
                    },
                    {
                        "slide_no": 3,
                        "role": "results",
                        "layout": "title_and_content",
                        "title": "Quantitative Summary (Table 1)",
                        "tables": [
                            {
                                "headers": ["Model", "Accuracy", "Samples"],
                                "rows": [["Baseline", "88.5%", "120"], ["Proposed", "94.2%", "120"]],
                                "caption": "Table 1: Benchmark results (paper.md)",
                            }
                        ],
                        "footer": "CASE-GEN-01",
                        "notes": "Conclude with Table 1 metrics and scope limits.",
                        "evidence_sources": ["paper.md#Table1"],
                    },
                ],
            }
            plan_path = work_dir / "slide_plan.json"
            plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            p2 = _run_cli(
                ["finalize", "--case", str(in_dir / "case.json"), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--plan", str(plan_path), "--skip-render"],
                cwd=work_dir,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)

            pptx_out = out_dir / "presentation.pptx"
            self.assertTrue(pptx_out.exists())
            info = inspect_pptx(pptx_out)
            self.assertEqual(info["slide_count"], 3)
            self.assertTrue(all(s["notes"] for s in info["slides"]))
            self.assertTrue(any(sh["kind"] == "picture" for sh in info["slides"][1]["shapes"]))
            self.assertTrue(any(sh["kind"] == "table" for sh in info["slides"][2]["shapes"]))

            res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["case_id"], "CASE-GEN-01")
            # Honest partial status when rendering is skipped
            self.assertEqual(res["status"], "partial")
            self.assertEqual(res["export_artifact"]["render_status"], "skipped_by_flag")
            self.assertTrue(res["compliance_checks"]["layout_audit"]["passed"])

            if HAS_PYTHON_PPTX:
                import pptx
                prs = pptx.Presentation(str(pptx_out))
                self.assertEqual(len(prs.slides), 3)

    def test_02_template_inheritance_and_dict_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            in_dir = root / "input"
            work_dir = root / "work"
            out_dir = root / "output"
            in_dir.mkdir()
            work_dir.mkdir()

            # Build custom target-template.pptx (10x7.5 in, 1 sample slide to be replaced)
            tpl_path = in_dir / "target-template.pptx"
            build_or_edit_pptx(
                {
                    "mode": "generate",
                    "slides": [{"slide_no": 1, "layout": "title", "title": "TEMPLATE SAMPLE", "notes": "sample"}],
                },
                tpl_path,
            )
            # Customize slide size in template to 4:3 (9144000 x 6858000) to verify inheritance
            with zipfile.ZipFile(tpl_path, "r") as zin:
                entries = {n: zin.read(n) for n in zin.namelist()}
            entries["ppt/presentation.xml"] = entries["ppt/presentation.xml"].replace(
                b'cx="12192000" cy="6858000" type="screen16x9"',
                b'cx="9144000" cy="6858000" type="screen4x3"',
            )
            entries["ppt/theme/theme1.xml"] = entries["ppt/theme/theme1.xml"].replace(b"1B365D", b"881337")
            with zipfile.ZipFile(tpl_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for k, v in entries.items():
                    zout.writestr(k, v)

            (in_dir / "case.json").write_text(
                json.dumps({
                    "case_id": "CASE-TPL-02",
                    "mode": "generate",
                    "target_slide_count": 2,
                    "output_contract": {
                        "case_id": "id",
                        "status": "status",
                        "editable_source": "pptx metadata",
                        "export_artifact": "pdf/png metadata",
                        "content_map": "slide evidence mapping",
                        "compliance_checks": "audit report",
                        "exceptions": "gaps list",
                        "presenter_checklist": "custom contract key",
                    },
                }),
                encoding="utf-8",
            )
            (in_dir / "notes.txt").write_text("Key metric: RMSE = 0.042 eV/atom across 500 structures.", encoding="utf-8")

            rc1 = _run_inprocess_prepare(in_dir / "case.json", in_dir, work_dir)
            self.assertEqual(rc1, 0)

            plan = {
                "case_id": "CASE-TPL-02",
                "mode": "generate",
                "target_slide_count": 2,
                "slides": [
                    {"slide_no": 1, "layout": "Title Slide", "title": "Potential Fitting", "subtitle": "RMSE 0.042 eV/atom", "notes": "Slide 1"},
                    {"slide_no": 2, "layout": "Title and Content", "title": "Dataset Coverage", "bullets": ["500 structures", "RMSE = 0.042 eV/atom"], "notes": "Slide 2"},
                ],
                "extra_contract_fields": {"presenter_checklist": ["Verify 500-structure split"]},
            }
            plan_path = work_dir / "slide_plan.json"
            plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")

            rc2 = _run_inprocess_finalize(in_dir / "case.json", work_dir, out_dir, plan_path, skip_render=True)
            self.assertEqual(rc2, 0)

            out_info = inspect_pptx(out_dir / "presentation.pptx")
            self.assertEqual(out_info["slide_size_emu"]["cx"], 9144000)
            self.assertEqual(out_info["theme"]["colors"]["dk2"], "881337")
            self.assertEqual(out_info["slide_count"], 2)
            res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["presenter_checklist"], ["Verify 500-structure split"])

    def test_03_surgical_edit_preserves_untouched_slides_and_master(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            in_dir = root / "input"
            work_dir = root / "work"
            out_dir = root / "output"
            in_dir.mkdir()
            work_dir.mkdir()

            start_deck = in_dir / "starting-deck.pptx"
            build_or_edit_pptx(
                {
                    "mode": "generate",
                    "slides": [
                        {"slide_no": 1, "layout": "title", "title": "Keep Me Untouched", "subtitle": "Original Subtitle", "notes": "Keep notes"},
                        {"slide_no": 2, "layout": "title_and_content", "title": "Old Method Title", "bullets": ["Old bullet 1"], "notes": "Old notes"},
                        {"slide_no": 3, "layout": "title_and_content", "title": "Remove This Slide", "bullets": ["Obsolete"], "notes": "Bye"},
                    ],
                },
                start_deck,
            )
            with zipfile.ZipFile(start_deck, "r") as zf:
                orig_slide1 = zf.read("ppt/slides/slide1.xml")
                orig_master = zf.read("ppt/slideMasters/slideMaster1.xml")

            (in_dir / "case.json").write_text(json.dumps({"case_id": "CASE-EDIT-03", "mode": "edit"}), encoding="utf-8")
            (in_dir / "task.md").write_text("Keep slide 1, update slide 2 with F1=0.91, remove slide 3, add slide 4.", encoding="utf-8")
            (in_dir / "data.md").write_text("Updated evaluation: F1 = 0.91 on test set (n=200).", encoding="utf-8")

            p1 = _run_cli(["prepare", "--case", str(in_dir / "case.json"), "--task", str(in_dir / "task.md"), "--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=work_dir)
            self.assertEqual(p1.returncode, 0, p1.stderr + p1.stdout)

            plan = {
                "case_id": "CASE-EDIT-03",
                "mode": "edit",
                "operations": [
                    {"action": "keep", "slide_index": 1},
                    {
                        "action": "edit",
                        "slide_index": 2,
                        "title": "Updated Method (F1 = 0.91)",
                        "bullets": ["Evaluated on n=200 test cases", "Macro F1 improved to 0.91"],
                        "notes": "Updated speaker notes for slide 2.",
                    },
                    {"action": "delete", "slide_index": 3},
                    {
                        "action": "add",
                        "after_slide": 2,
                        "layout": "title_and_content",
                        "title": "Summary Table",
                        "tables": [{"headers": ["Metric", "Value"], "rows": [["F1", "0.91"], ["n", "200"]]}],
                        "notes": "Added summary table slide.",
                    },
                ],
                "change_records": [{"slide": 2, "change": "Updated F1=0.91"}, {"slide": 3, "change": "Deleted"}],
            }
            plan_path = work_dir / "slide_plan.json"
            plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")

            p2 = _run_cli(["finalize", "--case", str(in_dir / "case.json"), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--plan", str(plan_path), "--skip-render"], cwd=work_dir)
            self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)

            out_pptx = out_dir / "presentation.pptx"
            with zipfile.ZipFile(out_pptx, "r") as zf:
                self.assertEqual(zf.read("ppt/slides/slide1.xml"), orig_slide1)
                self.assertEqual(zf.read("ppt/slideMasters/slideMaster1.xml"), orig_master)

            out_info = inspect_pptx(out_pptx)
            self.assertEqual(out_info["slide_count"], 3)
            self.assertIn("Updated Method (F1 = 0.91)", out_info["slides"][1]["shapes"][0]["text"])
            self.assertEqual(out_info["slides"][1]["notes"], "Updated speaker notes for slide 2.")
            self.assertTrue(any(sh["kind"] == "table" for sh in out_info["slides"][2]["shapes"]))

            res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
            diff_statuses = [d["status"] for d in res["compliance_checks"]["page_diff"]["slides"]]
            self.assertEqual(diff_statuses[0], "unchanged")
            self.assertEqual(diff_statuses[1], "modified")

            if HAS_PYTHON_PPTX:
                import pptx
                prs = pptx.Presentation(str(out_pptx))
                self.assertEqual(len(prs.slides), 3)

    def test_04_layout_and_contrast_audit_detects_defects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_p = root / "square.png"
            img_p.write_bytes(_make_png_bytes(100, 100))

            bad_pptx = root / "bad.pptx"
            # Construct slide with out-of-bounds, overlap, low contrast, text overflow, and distorted image
            from ooxml_pptx import _make_pic_elem, _make_placeholder_sp, _make_sp_tree_header, _serialize_xml, create_builtin_template_bytes, _add_media_to_slide, _add_rel, _ensure_content_type, SLIDE_CT, SLIDE_REL_TYPE, LAYOUT_REL_TYPE, P_NS, R_NS, _qn
            import xml.etree.ElementTree as ET

            raw = create_builtin_template_bytes()
            import io
            with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
                entries = {n: zf.read(n) for n in zf.namelist()}

            slide_part = "ppt/slides/slide1.xml"
            _ensure_content_type(entries, slide_part, SLIDE_CT, is_override=True)
            _add_rel(entries, "ppt/presentation.xml", SLIDE_REL_TYPE, slide_part)
            _add_rel(entries, slide_part, LAYOUT_REL_TYPE, "ppt/slideLayouts/slideLayout2.xml")
            rid, _ = _add_media_to_slide(entries, slide_part, img_p)

            s_root = ET.Element(_qn(P_NS, "sld"))
            c_sld = ET.SubElement(s_root, _qn(P_NS, "cSld"))
            sp_tree = ET.SubElement(c_sld, _qn(P_NS, "spTree"))
            for el in _make_sp_tree_header():
                sp_tree.append(el)

            # 1. Out of bounds + low contrast + overflow
            long_paras = [{"text": f"Overflow line {i} with lengthy text content", "level": 0, "font_size_pt": 18.0, "color_hex": "E2E8F0"} for i in range(18)]
            sp_tree.append(_make_placeholder_sp(2, "BadBox1", "body", "1", (11500000, 1000000, 2000000, 914400), long_paras, default_size_pt=18.0, default_color="E2E8F0"))
            # 2. Overlapping shape
            sp_tree.append(_make_placeholder_sp(3, "BadBox2", "body", "2", (11600000, 1100000, 1500000, 800000), [{"text": "Overlap", "level": 0, "font_size_pt": 16.0, "color_hex": "1E293B"}]))
            # 3. Distorted 1:1 image into 6:1 box
            sp_tree.append(_make_pic_elem(4, "DistortedPic", rid, (914400, 3000000, 5486400, 914400)))
            entries[slide_part] = _serialize_xml(s_root)

            pres_root = ET.fromstring(entries["ppt/presentation.xml"])
            sld_id_lst = pres_root.find(_qn(P_NS, "sldIdLst"))
            pres_rels = [r for r in ET.fromstring(entries["ppt/_rels/presentation.xml.rels"]) if r.attrib.get("Target") == "slides/slide1.xml"]
            ET.SubElement(sld_id_lst, _qn(P_NS, "sldId"), {"id": "256", _qn(R_NS, "id"): pres_rels[0].attrib["Id"]})
            entries["ppt/presentation.xml"] = _serialize_xml(pres_root)

            with zipfile.ZipFile(bad_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
                for k, v in entries.items():
                    zout.writestr(k, v)

            audit = audit_pptx_deck(bad_pptx)
            issue_types = {it["type"] for it in audit["issues"]}
            self.assertFalse(audit["passed"])
            self.assertIn("out_of_bounds", issue_types)
            self.assertIn("text_overflow", issue_types)
            self.assertIn("low_contrast", issue_types)
            self.assertIn("shape_overlap", issue_types)
            self.assertIn("aspect_distortion", issue_types)

    def test_05_error_fallbacks_and_validator_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Corrupt case.json -> input_error
            in1, w1, o1 = root / "in1", root / "w1", root / "o1"
            in1.mkdir()
            (in1 / "case.json").write_text("{corrupt json", encoding="utf-8")
            _run_inprocess_prepare(in1 / "case.json", in1, w1)
            rc_err = _run_inprocess_finalize(in1 / "case.json", w1, o1, skip_render=True)
            self.assertEqual(rc_err, 0)
            self.assertEqual(json.loads((o1 / "result.json").read_text(encoding="utf-8"))["status"], "input_error")

            # 2. Empty materials -> insufficient_evidence
            in2, w2, o2 = root / "in2", root / "w2", root / "o2"
            in2.mkdir()
            (in2 / "case.json").write_text(json.dumps({"case_id": "EMPTY-01", "output_contract": "case_id, status, editable_source, export_artifact, content_map, compliance_checks, exceptions"}), encoding="utf-8")
            cf, kind, _ = extract_output_contract(json.loads((in2 / "case.json").read_text(encoding="utf-8")))
            self.assertEqual(kind, "str")
            self.assertIn("compliance_checks", cf)
            _run_inprocess_prepare(in2 / "case.json", in2, w2)
            rc_ins = _run_inprocess_finalize(in2 / "case.json", w2, o2, skip_render=True)
            self.assertEqual(rc_ins, 0)
            self.assertEqual(json.loads((o2 / "result.json").read_text(encoding="utf-8"))["status"], "insufficient_evidence")

            # 3. Validator rejects NaN, secrets, and dishonest completed status with missing PDF
            bad_res = root / "bad_result.json"
            bad_res.write_text('{"case_id": "X", "status": "completed", "score": NaN, "sources": [], "uncertainties": [], "change_records": []}', encoding="utf-8")
            ok, errs, _, code = validate_output(bad_res)
            self.assertFalse(ok)
            self.assertEqual(code, 1)

            secret_res = root / "secret_result.json"
            dummy_tok = "sk-" + "1234567890" + "abcdefghijklmno"
            secret_res.write_text(json.dumps({"case_id": "X", "status": "partial", "note": dummy_tok, "sources": [], "uncertainties": [], "change_records": []}), encoding="utf-8")
            ok_s, errs_s, _, _ = validate_output(secret_res)
            self.assertFalse(ok_s)
            self.assertTrue(any("secret" in e for e in errs_s))

            fake_pdf_res = root / "fake_pdf.json"
            fake_pdf_res.write_text(json.dumps({
                "case_id": "X",
                "status": "completed",
                "export_artifact": {"pdf_path": None, "render_status": "tool_unavailable"},
                "sources": [],
                "uncertainties": [],
                "change_records": [],
            }), encoding="utf-8")
            ok_f, _, _, _ = validate_output(fake_pdf_res)
            self.assertFalse(ok_f)

    def test_06_package_hygiene(self) -> None:
        files = []
        total_bytes = 0
        for p in SKILL_ROOT.rglob("*"):
            self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
            if p.is_dir():
                self.assertNotEqual(p.name, "__pycache__", f"__pycache__ forbidden: {p}")
                continue
            files.append(p)
            total_bytes += p.stat().st_size
            self.assertIn(p.suffix.lower(), ALLOWED_EXTS, f"Disallowed extension: {p}")
            raw = p.read_bytes()
            self.assertNotIn(b"\x00", raw, f"Binary null byte detected in {p}")
            text = raw.decode("utf-8")
            self.assertIsNone(SECRET_RE.search(text), f"Secret pattern in {p}")

        self.assertLessEqual(len(files), 45)
        self.assertLess(total_bytes, 1_800_000)

        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        skill_lines = skill_md.splitlines()
        self.assertGreaterEqual(len(skill_lines), 110)
        self.assertLessEqual(len(skill_lines), 180)
        self.assertTrue(skill_md.startswith("---\n"))
        self.assertIn("name:", skill_md)
        self.assertIn("description:", skill_md)
        self.assertIn("/skills/weekly-skill/scripts/ppt_workflow.py prepare", skill_md)
        self.assertIn("/skills/weekly-skill/scripts/ppt_workflow.py finalize", skill_md)

        sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for heading in ("好任务", "好作品", "好效果"):
            self.assertIn(heading, sub_md)

        gh = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
        self.assertEqual(gh, "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/ppt-6ad93034")


if __name__ == "__main__":
    unittest.main(verbosity=2)
