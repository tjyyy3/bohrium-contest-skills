#!/usr/bin/env python3
"""Comprehensive offline self-test suite for challenge-c050aaed.
Run with: python -B -X utf8 tests/run_self_tests.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
import zipfile

PKG_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PKG_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from contract_validator import validate_output
from doc_inventory import scan_inventory
from link_and_conflict import build_cross_links
from run_pipeline import run_pipeline
from search_engine import build_search_index, search_index

try:
    import fitz  # type: ignore
except ImportError:
    fitz = None  # type: ignore

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # type: ignore


class PackageHygieneTests(unittest.TestCase):
    def test_required_files_and_size_limits(self) -> None:
        self.assertTrue((PKG_ROOT / "SKILL.md").is_file())
        self.assertTrue((PKG_ROOT / "SUBMISSION.md").is_file())
        self.assertTrue((PKG_ROOT / "GITHUB_URL.txt").is_file())

        expected_url = "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-c050aaed"
        self.assertEqual((PKG_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip(), expected_url)

        files = []
        total_bytes = 0
        for dp, dn, fn in os.walk(PKG_ROOT, followlinks=False):
            self.assertNotIn("__pycache__", dn, "Found forbidden __pycache__ directory")
            for f in fn:
                p = Path(dp) / f
                self.assertFalse(p.is_symlink(), f"Found symlink: {p}")
                self.assertFalse(f.endswith(".pyc"), f"Found .pyc file: {p}")
                size = p.stat().st_size
                self.assertLess(size, 500 * 1024, f"File exceeds 500KB: {p}")
                # Ensure valid UTF-8 text
                p.read_text(encoding="utf-8")
                files.append(p)
                total_bytes += size

        self.assertLessEqual(len(files), 45, f"Too many files: {len(files)}")
        self.assertLess(total_bytes, int(1.8 * 1024 * 1024), f"Package exceeds 1.8 MB: {total_bytes}")

    def test_skill_frontmatter_and_submission_sections(self) -> None:
        skill_txt = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_txt.startswith("---\n"), "SKILL.md must start with YAML frontmatter")
        parts = skill_txt.split("---\n", 2)
        self.assertEqual(len(parts), 3, "SKILL.md frontmatter must be closed by ---")
        fm_text = parts[1]
        if yaml is not None:
            fm = yaml.safe_load(fm_text)
            self.assertIsInstance(fm, dict)
            self.assertTrue(fm.get("name"))
            self.assertTrue(fm.get("description"))
        else:
            self.assertIn("name:", fm_text)
            self.assertIn("description:", fm_text)

        sub_txt = (PKG_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        h2_headers = [ln.strip() for ln in sub_txt.splitlines() if ln.startswith("## ")]
        self.assertEqual(h2_headers, ["## 好任务", "## 好作品", "## 好效果"])


class EndToEndAndAdversarialTests(unittest.TestCase):
    def test_sample_case_end_to_end(self) -> None:
        sample_in = PKG_ROOT / "examples" / "sample_case"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            res = run_pipeline(sample_in, out_dir)

            self.assertEqual(res["case_id"], "example-c050aaed-demo")
            self.assertEqual(res["status"], "partial")  # corrupt_appendix_stub.pdf causes partial status
            self.assertTrue(res["validation"]["passed"], msg=json.dumps(res["validation"], ensure_ascii=False))
            self.assertEqual(res["validation"]["n_fail"], 0)

            # Exact duplicate detected and merged on anchors
            self.assertEqual(len(res["duplicates"]), 1)
            self.assertIn("materials/paper_alpha_v2_copy.md", res["duplicates"][0]["duplicate_rel_paths"])

            # Version relation v1 -> v2
            self.assertEqual(len(res["version_relations"]), 1)
            ver_roles = {v["rel_path"]: v["role"] for v in res["version_relations"][0]["versions"]}
            self.assertEqual(ver_roles["materials/paper_alpha_v2.md"], "canonical_latest")
            self.assertEqual(ver_roles["materials/paper_alpha_v1.md"], "older_or_alternate_version")

            # Conflicts: metadata + version drift + claim/limitation tension
            ctypes = {c["conflict_type"] for c in res["conflicts"]}
            self.assertIn("metadata_conflict", ctypes)
            self.assertIn("version_drift_conflict", ctypes)
            self.assertIn("claim_conflict", ctypes)

            # Answers: Q1 & Q2 supported/partial, Q3 unsupported
            ans_map = {a["question_id"]: a for a in res["answers"]}
            self.assertIn(ans_map["Q1"]["status"], ("supported", "partial_unread_boundary"))
            self.assertIn(ans_map["Q2"]["status"], ("supported", "partial_unread_boundary"))
            self.assertEqual(ans_map["Q3"]["status"], "unsupported")
            self.assertEqual(ans_map["Q3"]["provenance_citations"], [])

            # Re-validate from disk via validator
            case_data = json.loads((sample_in / "case.json").read_text(encoding="utf-8"))
            disk_res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
            reval = validate_output(out_dir, disk_res, case_data=case_data)
            self.assertTrue(reval["passed"], msg=json.dumps(reval, ensure_ascii=False))

    def test_empty_and_missing_input_graceful_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_in = Path(tmp) / "empty_in"
            empty_in.mkdir()
            out1 = Path(tmp) / "out1"
            res1 = run_pipeline(empty_in, out1)
            self.assertEqual(res1["status"], "failed")
            self.assertTrue(res1["validation"]["passed"])

            missing_in = Path(tmp) / "does_not_exist"
            out2 = Path(tmp) / "out2"
            res2 = run_pipeline(missing_in, out2)
            self.assertEqual(res2["status"], "failed")
            self.assertGreater(len(res2["errors"]), 0)

    def test_docx_and_malformed_files_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir = Path(tmp) / "in"
            mats = in_dir / "materials"
            mats.mkdir(parents=True)

            # Build minimal valid DOCX with highlight + comment via stdlib zipfile
            docx_path = mats / "annotated_doc.docx"
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p>"
                '<w:commentRangeStart w:id="0"/>'
                '<w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr>'
                "<w:t>Cryo-EM resolution reached 2.8 Angstrom.</w:t></w:r>"
                '<w:commentRangeEnd w:id="0"/>'
                "</w:p></w:body></w:document>"
            )
            comments_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:comment w:id="0" w:author="tester" w:date="2025-04-01T10:00:00Z">'
                "<w:p><w:r><w:t>Key cryo-EM evidence #evidence</w:t></w:r></w:p>"
                "</w:comment></w:comments>"
            )
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/comments.xml", comments_xml)

            # Add empty file & malformed JSON
            (mats / "zero_bytes.txt").write_text("", encoding="utf-8")
            (mats / "broken.json").write_text("{bad json", encoding="utf-8")

            out_dir = Path(tmp) / "out"
            res = run_pipeline(in_dir, out_dir)
            self.assertEqual(res["status"], "partial")
            self.assertTrue(res["validation"]["passed"], msg=json.dumps(res["validation"], ensure_ascii=False))
            quotes = [a["verbatim_quote"] for a in res["annotations"]]
            self.assertIn("Cryo-EM resolution reached 2.8 Angstrom.", quotes)
            issue_types = {r["issue_type"] for r in res["recovery_actions"]}
            self.assertIn("empty_file", issue_types)
            self.assertIn("malformed_json", issue_types)

    def test_overlink_suppression_guard(self) -> None:
        cards = [
            {
                "card_id": "KC-0001",
                "doc_id": "DOC-001",
                "canonical_doc_id": "DOC-001",
                "version_label": "v1",
                "rel_path": "a.md",
                "card_type": "claim",
                "structured_summary": "Transformer training requires warmup.",
                "entities": ["Transformer", "warmup"],
            },
            {
                "card_id": "KC-0002",
                "doc_id": "DOC-002",
                "canonical_doc_id": "DOC-002",
                "version_label": "v1",
                "rel_path": "b.md",
                "card_type": "claim",
                "structured_summary": "Transformer inference runs on mobile.",
                "entities": ["Transformer", "mobile"],
            },
            {
                "card_id": "KC-0003",
                "doc_id": "DOC-003",
                "canonical_doc_id": "DOC-003",
                "version_label": "v1",
                "rel_path": "c.md",
                "card_type": "claim",
                "structured_summary": "Transformer quantization uses INT8.",
                "entities": ["Transformer", "quantization", "INT8"],
            },
            {
                "card_id": "KC-0004",
                "doc_id": "DOC-004",
                "canonical_doc_id": "DOC-004",
                "version_label": "v1",
                "rel_path": "d.md",
                "card_type": "claim",
                "structured_summary": "Transformer quantization preserves INT8 accuracy.",
                "entities": ["Transformer", "quantization", "INT8", "accuracy"],
            },
        ]
        inv = [{"doc_id": f"DOC-00{i}", "rel_path": f"x{i}.md", "header_metadata": {}} for i in range(1, 5)]
        links, suppressed, _ = build_cross_links(cards, inv)
        pair_set = {(l["source_card_id"], l["target_card_id"]) for l in links}
        # KC-0001 and KC-0002 share only high-DF "Transformer" -> must be suppressed
        self.assertNotIn(("KC-0001", "KC-0002"), pair_set)
        self.assertGreater(len(suppressed), 0)
        # KC-0003 and KC-0004 share specific "quantization" + "INT8" -> must be linked
        self.assertIn(("KC-0003", "KC-0004"), pair_set)

    @unittest.skipIf(fitz is None, "PyMuPDF (fitz) not installed")
    def test_real_pdf_two_column_and_unscanned_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir = Path(tmp) / "in"
            in_dir.mkdir()
            pdf_path = in_dir / "two_col_paper.pdf"

            doc = fitz.open()
            p1 = doc.new_page(width=600, height=800)
            # Create two-column text blocks (>15 words per column)
            left_lines = [
                f"LeftColToken{i} catalytic selectivity metric increases rapidly."
                for i in range(8)
            ]
            right_lines = [
                f"RightColToken{i} catalyst stability degrades above 600K."
                for i in range(8)
            ]
            p1.insert_textbox(fitz.Rect(40, 60, 260, 360), "\n".join(left_lines), fontsize=10)
            p1.insert_textbox(fitz.Rect(330, 60, 560, 360), "\n".join(right_lines), fontsize=10)
            # Highlight on left column
            hl = p1.add_highlight_annot(fitz.Rect(40, 60, 260, 95))
            hl.set_colors(stroke=(1, 1, 0))
            hl.set_info(content="Important catalytic observation #evidence")
            hl.update()

            # Page 2: no selectable text layer + ink stroke
            p2 = doc.new_page(width=600, height=800)
            ink = p2.add_ink_annot([[(100, 100), (180, 130)]])
            ink.update()
            doc.save(str(pdf_path))
            doc.close()

            out_dir = Path(tmp) / "out"
            res = run_pipeline(in_dir, out_dir)
            self.assertEqual(res["status"], "partial")
            self.assertTrue(res["validation"]["passed"], msg=json.dumps(res["validation"], ensure_ascii=False))

            anns = res["annotations"]
            self.assertEqual(len(anns), 2)
            p1_ann = [a for a in anns if a["page"] == 1][0]
            self.assertEqual(p1_ann["column_layout_hint"], "multi_column_sorted")
            self.assertIn("LeftColToken0", p1_ann["verbatim_quote"])

            p2_ann = [a for a in anns if a["page"] == 2][0]
            self.assertEqual(p2_ann["annotation_type"], "handwritten_ink")
            self.assertEqual(p2_ann["anchor_status"], "unanchored_no_text_layer")

            b0 = res["unread_boundaries"][0]
            self.assertEqual(b0["unparsed_or_unread_units"], [2])

    def test_search_diagnostics_and_time_filters(self) -> None:
        sample_in = PKG_ROOT / "examples" / "sample_case"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            run_pipeline(sample_in, out_dir)
            idx_data = json.loads((out_dir / "search_index.json").read_text(encoding="utf-8"))

            r_ok = search_index(idx_data, query="GraphRAG", time_from="2025-01-01", time_to="2025-12-31")
            self.assertGreaterEqual(len(r_ok["hits"]), 1)
            self.assertEqual(r_ok["diagnostics"]["recall_status"], "ok")

            r_zero = search_index(idx_data, query="alpha_latest nonexistent_xyz", tag="limitation")
            self.assertEqual(len(r_zero["hits"]), 0)
            self.assertEqual(r_zero["diagnostics"]["recall_status"], "zero_recall")
            self.assertGreater(len(r_zero["diagnostics"]["under_recall_suggestions"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
