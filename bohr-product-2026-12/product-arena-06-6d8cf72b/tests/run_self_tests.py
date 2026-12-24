#!/usr/bin/env python3
"""Comprehensive offline self-test suite for Paper Summaries & Structured Notes Skill."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import dump_json_strict, extract_output_contract, load_json_strict  # noqa: E402
from intake_and_index import run_intake  # noqa: E402
from validate_notes import run_validation  # noqa: E402

ALLOWED_EXTENSIONS: set[str] = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex",
    ".py", ".sh", ".js", ".html", ".css", ".svg",
}


def _make_minimal_pdf_with_text(path: Path, lines: list[str]) -> None:
    """Create a valid minimal single-page uncompressed PDF containing BT...ET text operators."""
    text_cmds = ["BT", "/F1 12 Tf", "72 720 Td"]
    for idx, ln in enumerate(lines):
        escaped = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            text_cmds.append(f"({escaped}) Tj")
        else:
            text_cmds.append(f"0 -16 Td ({escaped}) Tj")
    text_cmds.append("ET")
    stream_data = "\n".join(text_cmds).encode("latin-1", errors="replace")

    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
        + stream_data
        + b"\nendstream\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(bytes(buf))


def _make_minimal_scanned_pdf(path: Path) -> None:
    """Create a valid PDF header containing an image XObject and zero extractable text."""
    pad = b"%" + b" " * 250 + b"\n"
    body = (
        b"%PDF-1.4\n"
        + pad
        + b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /Resources << /XObject << /Im0 4 0 R >> >> >> endobj\n"
        b"4 0 obj << /Type /XObject /Subtype /Image /Width 100 /Height 100 /Length 4 >>\nstream\n\x00\xff\x00\xff\nendstream\nendobj\n"
        b"%%EOF\n"
    )
    path.write_bytes(body)


def _make_minimal_encrypted_pdf(path: Path) -> None:
    pad = b"%" + b" " * 150 + b"\n"
    body = (
        b"%PDF-1.4\n"
        + pad
        + b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Filter /Standard /V 2 /R 3 /O (abc) /U (def) >> endobj\n"
        b"trailer << /Root 1 0 R /Encrypt 2 0 R >>\n%%EOF\n"
    )
    path.write_bytes(body)


def _make_minimal_docx(path: Path, paragraphs: list[str]) -> None:
    p_xml = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{p_xml}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)


class ReadingSkillTests(unittest.TestCase):
    def test_01_end_to_end_imrad_paper_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp, wrk, out = root / "input", root / "work", root / "output"
            inp.mkdir()
            out.mkdir()

            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "case-reading-imrad-01",
                    "question": "What MAE did CatalystNet achieve and under what temperature boundary?",
                    "output_contract": {
                        "case_id": "string",
                        "status": "string",
                        "answer": "string",
                        "paper_card": "object",
                        "section_summaries": "array",
                        "knowledge_units": "array",
                        "sources": "array",
                        "uncertainty": "object",
                    },
                }),
                encoding="utf-8",
            )
            (inp / "task.md").write_text(
                "Produce /app/output/structured_notes.md and /app/output/result.json.\n",
                encoding="utf-8",
            )
            (inp / "paper.md").write_text(
                "\n".join([
                    "# 1. Introduction",
                    "CatalystNet models alloy adsorption energies using Graph Neural Networks (GNN).",
                    "# 2. Methods",
                    "Training used 1,200 PBE DFT slabs at T = 300 K and pH = 7.2 (Eq. (1)).",
                    "Random seed was fixed at 42 across 5-fold cross-validation.",
                    "# 3. Results",
                    "On the 20% test split, CatalystNet achieved MAE = 0.041 eV (Table 1; Fig. 2).",
                    "# 4. Limitations",
                    "Prediction degrades above T > 800 K due to unmodeled anharmonicity.",
                ]),
                encoding="utf-8",
            )

            manifest = run_intake(inp, wrk)
            self.assertEqual(manifest["case_id"], "case-reading-imrad-01")
            self.assertEqual(manifest["readable_primary_count"], 1)

            chunks = load_json_strict(wrk / "section_chunks.json")
            titles = [s["title"] for s in chunks["sections"]]
            self.assertEqual(titles, ["1. Introduction", "2. Methods", "3. Results", "4. Limitations"])
            self.assertTrue(len(chunks["visual_and_equation_refs"]) >= 3)

            (out / "structured_notes.md").write_text(
                "\n".join([
                    "# Notes",
                    "- Test MAE = 0.041 eV [src: paper.md:L7 | Table 1]",
                    "- Precondition: T = 300 K, pH = 7.2 [src: paper.md:L4]",
                    "- Limitation: degrades above T > 800 K [src: paper.md:L9]",
                ]),
                encoding="utf-8",
            )
            dump_json_strict(
                out / "result.json",
                {
                    "case_id": "case-reading-imrad-01",
                    "status": "completed",
                    "deliverables": ["/app/output/structured_notes.md"],
                    "answer": "MAE = 0.041 eV at T = 300 K [src: paper.md:L4; paper.md:L7].",
                    "paper_card": {
                        "research_question": "Predict alloy adsorption energy [src: paper.md:L2]",
                        "data_and_scope": "1,200 PBE DFT slabs, 20% test split [src: paper.md:L4-L7]",
                        "method_and_conditions": "GNN trained at T = 300 K, pH = 7.2, seed=42 [src: paper.md:L4-L5]",
                        "main_findings": "MAE = 0.041 eV (Table 1) [src: paper.md:L7]",
                        "limitations_and_boundaries": "Degrades for T > 800 K [src: paper.md:L9]",
                        "unreported_items": ["hardware_gpu_type"],
                    },
                    "section_summaries": [
                        {"section_order": 1, "section_title": "1. Introduction", "summary": "Adsorption prediction.", "provenance": [{"file": "paper.md", "line_start": 1, "line_end": 2}]},
                        {"section_order": 2, "section_title": "2. Methods", "summary": "1,200 DFT slabs at 300 K.", "provenance": [{"file": "paper.md", "line_start": 3, "line_end": 5}]},
                    ],
                    "knowledge_units": [
                        {
                            "unit_id": "KU-001",
                            "category": "finding",
                            "canonical_term": "CatalystNet MAE",
                            "aliases": ["MAE"],
                            "definition_or_claim": "MAE = 0.041 eV on 20% test split.",
                            "preconditions": "Static PBE DFT slabs at T = 300 K",
                            "provenance": [{"file": "paper.md", "line_start": 7, "line_end": 7, "quote": "CatalystNet achieved MAE = 0.041 eV"}],
                            "verification_level": "machine_verified",
                        }
                    ],
                    "sources": [{"file": "paper.md", "line_start": 2, "line_end": 9}],
                    "uncertainty": {"needs_human_review": [], "extraction_warnings": []},
                },
            )

            report = run_validation(inp, wrk, out, strict=True)
            self.assertTrue(report["passed"], msg=str(report))
            self.assertEqual(report["anchor_stats"]["failed"], 0)
            self.assertGreaterEqual(report["anchor_stats"]["verified"], 5)

    def test_02_dynamic_output_contract_variants(self) -> None:
        # Variant 1: required_fields list + expected_files
        c1 = extract_output_contract({
            "case_id": "c-list",
            "output_contract": {
                "required_fields": ["summary", "provenance"],
                "optional_fields": ["notes"],
                "expected_files": ["notes_card.md"],
            },
        })
        self.assertEqual(c1["required_fields"], ["case_id", "summary", "provenance"])
        self.assertEqual(c1["expected_output_files"], ["notes_card.md"])

        # Variant 2: JSON Schema properties + required
        c2 = extract_output_contract(
            {
                "id": "c-schema",
                "output_contract": {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "properties": {
                        "case_id": {"type": "string"},
                        "claims": {"type": "array"},
                        "extra": {"type": "string"},
                    },
                    "required": ["case_id", "claims"],
                },
            },
            task_text="Write final summary to /app/output/custom_notes.md and /app/output/result.json.",
        )
        self.assertEqual(c2["case_id"], "c-schema")
        self.assertEqual(set(c2["required_fields"]), {"case_id", "claims"})
        self.assertEqual(c2["optional_fields"], ["extra"])
        self.assertEqual(c2["expected_output_files"], ["custom_notes.md"])

        # Ensure input filename in case.json is NOT mistaken for expected output file
        c3 = extract_output_contract({"case_id": "c-in", "paper_file": "study.pdf", "output_contract": {"answer": "string"}})
        self.assertEqual(c3["expected_output_files"], [])

    def test_03_pdf_valid_scanned_encrypted_corrupt_and_two_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # A. Valid minimal PDF with text layer
            inp1, wrk1, out1 = root / "i1", root / "w1", root / "o1"
            inp1.mkdir(); out1.mkdir()
            (inp1 / "case.json").write_text(json.dumps({"case_id": "pdf-valid", "output_contract": {"case_id": "string", "status": "string", "answer": "string"}}), encoding="utf-8")
            _make_minimal_pdf_with_text(inp1 / "study.pdf", [
                "1. Introduction",
                "We evaluate AlphaModel on 500 clinical samples at 37 C.",
                "2. Limitations",
                "External validation cohort was not available.",
            ])
            m1 = run_intake(inp1, wrk1, max_ocr_pages=0)
            self.assertEqual(m1["readable_primary_count"], 1)
            dump_json_strict(out1 / "result.json", {
                "case_id": "pdf-valid",
                "status": "completed",
                "answer": "AlphaModel evaluated on 500 clinical samples [src: study.pdf#p1:L2].",
                "sources": [{"file": "study.pdf", "page": 1, "line_start": 2, "line_end": 2, "quote": "AlphaModel on 500 clinical samples"}],
            })
            r1 = run_validation(inp1, wrk1, out1, strict=True)
            self.assertTrue(r1["passed"], msg=str(r1))

            # B. Scanned PDF -> ocr_required, must block status='completed'
            inp2, wrk2, out2 = root / "i2", root / "w2", root / "o2"
            inp2.mkdir(); out2.mkdir()
            (inp2 / "case.json").write_text(json.dumps({"case_id": "pdf-scan", "output_contract": {"case_id": "string", "status": "string"}}), encoding="utf-8")
            _make_minimal_scanned_pdf(inp2 / "scan.pdf")
            m2 = run_intake(inp2, wrk2, max_ocr_pages=0)
            codes2 = {a["code"] for a in m2["anomalies"]}
            self.assertIn("ocr_required", codes2)
            self.assertEqual(m2["readable_primary_count"], 0)
            dump_json_strict(out2 / "result.json", {"case_id": "pdf-scan", "status": "completed"})
            r2_bad = run_validation(inp2, wrk2, out2, strict=True)
            self.assertFalse(r2_bad["passed"])
            dump_json_strict(out2 / "result.json", {"case_id": "pdf-scan", "status": "partial", "uncertainty": {"ocr_required": ["scan.pdf"]}})
            r2_ok = run_validation(inp2, wrk2, out2, strict=True)
            self.assertTrue(r2_ok["passed"], msg=str(r2_ok))

            # C. Encrypted PDF -> encrypted_or_restricted
            inp3, wrk3 = root / "i3", root / "w3"
            inp3.mkdir()
            (inp3 / "case.json").write_text(json.dumps({"case_id": "pdf-enc"}), encoding="utf-8")
            _make_minimal_encrypted_pdf(inp3 / "locked.pdf")
            m3 = run_intake(inp3, wrk3, max_ocr_pages=0)
            self.assertIn("encrypted_or_restricted", {a["code"] for a in m3["anomalies"]})

            # D. Corrupt PDF -> malformed_pdf
            inp4, wrk4 = root / "i4", root / "w4"
            inp4.mkdir()
            (inp4 / "case.json").write_text(json.dumps({"case_id": "pdf-bad"}), encoding="utf-8")
            (inp4 / "broken.pdf").write_bytes(b"NOT_A_PDF_HEADER_GARBAGE")
            m4 = run_intake(inp4, wrk4, max_ocr_pages=0)
            self.assertIn("malformed_pdf", {a["code"] for a in m4["anomalies"]})

            # E. Two-column layout risk in PDF text
            inp5, wrk5 = root / "i5", root / "w5"
            inp5.mkdir()
            (inp5 / "case.json").write_text(json.dumps({"case_id": "pdf-2col"}), encoding="utf-8")
            two_col_lines = [f"Left column sentence {i}          Right column sentence {i}" for i in range(18)]
            _make_minimal_pdf_with_text(inp5 / "twocol.pdf", two_col_lines)
            m5 = run_intake(inp5, wrk5, max_ocr_pages=0)
            self.assertIn("two_column_order_risk", {a["code"] for a in m5["anomalies"]})

    def test_04_ultra_long_multilingual_acronym_conflict_and_docx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp, wrk = root / "inp", root / "wrk"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "long-cn-en"}), encoding="utf-8")

            long_lines = [
                "# 1. 引言",
                "图神经网络 (GNN) 在分子性质预测中表现优异。",
                "We also test Graph Neural Network (GNN) vs General Neural Network (GNN) baselines.",
                "# 2. 方法",
            ] + [f"实验记录第 {i} 行：在 298 K 条件下保持稳定。" for i in range(620)]
            (inp / "long_paper.md").write_text("\n".join(long_lines), encoding="utf-8")
            _make_minimal_docx(inp / "appendix.docx", ["Appendix A: Supplementary Protocol", "Reaction held at pH 6.8."])

            manifest = run_intake(inp, wrk)
            codes = {a["code"] for a in manifest["anomalies"]}
            self.assertIn("ultra_long_paper", codes)
            self.assertEqual(manifest["readable_primary_count"], 2)
            conflicts = {c["acronym"]: c["expansions"] for c in manifest["term_conflicts"]}
            self.assertIn("GNN", conflicts)
            self.assertGreaterEqual(len(conflicts["GNN"]), 2)

    def test_05_adversarial_anchor_and_json_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp, wrk, out = root / "inp", root / "wrk", root / "out"
            inp.mkdir(); out.mkdir()
            (inp / "case.json").write_text(json.dumps({
                "case_id": "adv-01",
                "output_contract": {"case_id": "string", "status": "string", "answer": "string"},
            }), encoding="utf-8")
            (inp / "paper.md").write_text("# 1. Results\nAccuracy was 91.2% on dataset X.\n", encoding="utf-8")
            run_intake(inp, wrk)

            # A. Fabricated source filename
            dump_json_strict(out / "result.json", {
                "case_id": "adv-01",
                "status": "completed",
                "answer": "Accuracy 91.2% [src: hallucinated_file.pdf#p2:L10].",
            })
            rep_a = run_validation(inp, wrk, out, strict=True)
            self.assertFalse(rep_a["passed"])
            self.assertTrue(any("unknown_or_fabricated_source_file" in e for e in rep_a["errors"]))

            # B. Out-of-bounds line number
            dump_json_strict(out / "result.json", {
                "case_id": "adv-01",
                "status": "completed",
                "answer": "Accuracy 91.2% [src: paper.md:L99].",
            })
            rep_b = run_validation(inp, wrk, out, strict=True)
            self.assertFalse(rep_b["passed"])
            self.assertTrue(any("line_out_of_bounds" in e for e in rep_b["errors"]))

            # C. Mismatched quote snippet
            dump_json_strict(out / "result.json", {
                "case_id": "adv-01",
                "status": "completed",
                "answer": "Grounded text",
                "sources": [{"file": "paper.md", "line_start": 2, "line_end": 2, "quote": "completely fabricated claim not in paper"}],
            })
            rep_c = run_validation(inp, wrk, out, strict=True)
            self.assertFalse(rep_c["passed"])
            self.assertTrue(any("quote_not_found_in_cited_location" in e for e in rep_c["errors"]))

            # D. Non-finite NaN JSON rejected
            (out / "result.json").write_text('{"case_id": "adv-01", "status": "completed", "answer": "ok", "score": NaN}', encoding="utf-8")
            rep_d = run_validation(inp, wrk, out, strict=True)
            self.assertFalse(rep_d["passed"])
            self.assertTrue(any("Non-finite" in e for e in rep_d["errors"]))

            # E. Missing required output_contract key
            dump_json_strict(out / "result.json", {"case_id": "adv-01", "status": "completed", "sources": [{"file": "paper.md", "line_start": 2}]})
            rep_e = run_validation(inp, wrk, out, strict=True)
            self.assertFalse(rep_e["passed"])
            self.assertTrue(any("Missing required output_contract fields" in e for e in rep_e["errors"]))

    def test_06_malformed_empty_missing_and_misleading_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp, wrk = root / "inp", root / "wrk"
            inp.mkdir()
            (inp / "case.json").write_text(json.dumps({
                "case_id": "edge-01",
                "domain": "astrophysics",
                "missing_ref": "absent_suppl.csv",
            }), encoding="utf-8")
            (inp / "empty.txt").write_bytes(b"")
            (inp / "notes.txt").write_text("Biochemistry assay at pH 7.4.\n", encoding="utf-8")

            manifest = run_intake(inp, wrk)
            codes = {a["code"] for a in manifest["anomalies"]}
            self.assertIn("missing_material", codes)
            self.assertIn("empty_file", codes)
            self.assertTrue(any("domain" in w for w in manifest["metadata_warnings"]))
            self.assertEqual(manifest["readable_primary_count"], 1)

    def test_07_package_hygiene_and_whitelist(self) -> None:
        all_files: list[Path] = []
        total_bytes = 0
        for p in sorted(SKILL_ROOT.rglob("*")):
            self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
            self.assertNotIn("__pycache__", p.parts, f"__pycache__ forbidden: {p}")
            if p.is_file():
                self.assertNotEqual(p.suffix.lower(), ".pyc", f".pyc forbidden: {p}")
                self.assertIn(p.suffix.lower(), ALLOWED_EXTENSIONS, f"Disallowed extension: {p}")
                raw = p.read_bytes()
                self.assertNotIn(b"\x00", raw, f"Binary file forbidden: {p}")
                text = raw.decode("utf-8")
                self.assertFalse(
                    re.search(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_\-]{20,}|AKIA[A-Z0-9]{16})", text),
                    f"Potential secret detected in {p}",
                )
                all_files.append(p)
                total_bytes += len(raw)

        self.assertLessEqual(len(all_files), 45, f"Too many files: {len(all_files)}")
        self.assertLess(total_bytes, 1_800_000, f"Package too large: {total_bytes} bytes")

        # SKILL.md frontmatter and line count check
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        skill_lines = skill_text.splitlines()
        self.assertGreaterEqual(len(skill_lines), 90)
        self.assertLessEqual(len(skill_lines), 190)
        self.assertTrue(skill_text.startswith("---\n"))
        self.assertRegex(skill_text, r"(?m)^name:\s*\S+")
        self.assertRegex(skill_text, r"(?m)^description:\s*.+")
        self.assertIn("/skills/weekly-skill/scripts/intake_and_index.py", skill_text)
        self.assertIn("/skills/weekly-skill/scripts/validate_notes.py", skill_text)

        # SUBMISSION.md exact 3 sections
        sub_text = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        h2_headings = re.findall(r"^##\s+(.+?)\s*$", sub_text, flags=re.MULTILINE)
        self.assertEqual(h2_headings, ["好任务", "好作品", "好效果"])

        # GITHUB_URL.txt line 1 check
        gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(gh_lines), 1)
        self.assertEqual(
            gh_lines[0].strip(),
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/product-arena-06-6d8cf72b",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
