#!/usr/bin/env python3
"""Offline self-test & adversarial test suite for challenge-c050aaed.
All binary/corrupt fixtures (.pdf, .docx, malformed files) are created inside
tempfile.TemporaryDirectory() so the Skill package stays 100% pure UTF-8 text.
Run: python3 -B -X utf8 tests/run_self_tests.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import ast
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import zipfile

PKG_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PKG_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from contract_validator import validate_output
from knowledge_synthesis import build_cross_links, search_index
from run_pipeline import run_pipeline

try:
    import fitz  # type: ignore
except ImportError:
    fitz = None  # type: ignore

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # type: ignore

ALLOWED_EXTS = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg"}
SECRET_PATS = (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), re.compile(r"\bAKIA[0-9A-Z]{16}\b"), re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"))


class PackageHygieneTests(unittest.TestCase):
    def test_strict_whitelist_size_and_bytecode_guards(self) -> None:
        for req in ("SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt"):
            self.assertTrue((PKG_ROOT / req).is_file(), f"Missing {req}")
        self.assertEqual((PKG_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip(), "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-c050aaed")

        files, total = [], 0
        for dp, dn, fn in os.walk(PKG_ROOT, followlinks=False):
            self.assertNotIn("__pycache__", dn, f"Forbidden __pycache__ in {dp}")
            for f in fn:
                p = Path(dp) / f
                self.assertFalse(p.is_symlink(), f"Forbidden symlink: {p}")
                ext = p.suffix.lower()
                self.assertIn(ext, ALLOWED_EXTS, f"Forbidden extension '{ext}': {p}")
                sz = p.stat().st_size
                self.assertLess(sz, 500 * 1024, f"File > 500KB: {p}")
                txt = p.read_text(encoding="utf-8")
                if p.name != "run_self_tests.py":
                    for pat in SECRET_PATS:
                        self.assertIsNone(pat.search(txt), f"Secret match in {p}")
                if ext == ".py":
                    self.assertIn("sys.dont_write_bytecode = True", txt, f"Missing dont_write_bytecode in {p}")
                files.append(p)
                total += sz
        self.assertLessEqual(len(files), 15, f"File count {len(files)} > 15")
        self.assertLess(total, 180 * 1024, f"Package total bytes {total} >= 180KB")

        for pyf in (PKG_ROOT / "scripts").glob("*.py"):
            tree = ast.parse(pyf.read_text(encoding="utf-8"), filename=pyf.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "dumps":
                    kw = {k.arg: k.value for k in node.keywords}
                    self.assertIn("allow_nan", kw, f"json.dumps missing allow_nan=False in {pyf.name}:{node.lineno}")
                    self.assertTrue(isinstance(kw["allow_nan"], ast.Constant) and kw["allow_nan"].value is False)

    def test_skill_frontmatter_workflow_and_submission_sections(self) -> None:
        sk = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
        lc = len(sk.splitlines())
        self.assertTrue(110 <= lc <= 165, f"SKILL.md line count {lc} outside [110, 165]")
        self.assertTrue(sk.startswith("---\n"))
        parts = sk.split("---\n", 2)
        self.assertEqual(len(parts), 3)
        if yaml is not None:
            fm = yaml.safe_load(parts[1])
            self.assertTrue(isinstance(fm, dict) and fm.get("name") and fm.get("description"))
        self.assertIn("python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py", sk)
        self.assertIn("python3 -B -X utf8 /skills/weekly-skill/scripts/contract_validator.py", sk)
        h2 = [ln.strip() for ln in (PKG_ROOT / "SUBMISSION.md").read_text(encoding="utf-8").splitlines() if ln.startswith("## ")]
        self.assertEqual(h2, ["## 好任务", "## 好作品", "## 好效果"])


class EndToEndAndAdversarialTests(unittest.TestCase):
    def test_sample_case_end_to_end_and_cli(self) -> None:
        sample_in = PKG_ROOT / "examples" / "sample_case"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            res = run_pipeline(sample_in, out_dir)
            self.assertEqual(res["case_id"], "example-c050aaed-demo")
            self.assertEqual(res["status"], "ok")
            self.assertTrue(res["validation"]["passed"], msg=json.dumps(res["validation"], ensure_ascii=False))
            self.assertEqual(len(res["version_relations"]), 1)
            vroles = {v["rel_path"]: v["role"] for v in res["version_relations"][0]["versions"]}
            self.assertEqual(vroles["materials/paper_alpha_v2.md"], "canonical_latest")
            self.assertEqual(vroles["materials/paper_alpha_v1.md"], "older_or_alternate_version")
            ctypes = {c["conflict_type"] for c in res["conflicts"]}
            self.assertTrue({"metadata_conflict", "version_drift_conflict", "claim_conflict"}.issubset(ctypes))
            self.assertGreaterEqual(len(res["thematic_synthesis"]), 1)
            amap = {a["question_id"]: a for a in res["answers"]}
            self.assertIn(amap["Q1"]["status"], ("supported", "partial_unread_boundary"))
            self.assertIn(amap["Q2"]["status"], ("supported", "partial_unread_boundary"))
            self.assertEqual(amap["Q3"]["status"], "unsupported")
            self.assertEqual(amap["Q3"]["provenance_citations"], [])

            pv = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "contract_validator.py"), "--output", str(out_dir), "--case", str(sample_in / "case.json")], capture_output=True, text=True, check=False)
            self.assertEqual(pv.returncode, 0, msg=pv.stdout + pv.stderr)
            ps = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "run_pipeline.py"), "--search-index", str(out_dir / "search_index.json"), "--query", "GraphRAG", "--source", "alpha_latest"], capture_output=True, text=True, check=False)
            self.assertEqual(ps.returncode, 0, msg=ps.stderr)
            so = json.loads(ps.stdout)
            self.assertTrue(so["hits"] and all(h["rel_path"] == "materials/paper_alpha_v2.md" for h in so["hits"]))

    def test_quote_vs_commentary_separation_and_conflicting_notes_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, mats = Path(tmp) / "in", Path(tmp) / "in" / "materials"
            mats.mkdir(parents=True)
            (mats / "mixed.md").write_text(
                "# Mixed\n==Catalyst turnover frequency tripled at 450 K.== [color: green]\n"
                "Note: Pure reader reflection without copying original prose #open_question\n"
                "> \"Nanoparticle sintering begins above 520 K in humid air.\"\n"
                "Limitation: Thermal ceiling restricts scale-up [color: pink]\n", encoding="utf-8",
            )
            (mats / "review.csv").write_text(
                "quote,comment,tags,author,page,color,created_at\n"
                "\"Zeolite selectivity improves 34% dry.\",\"Supports adoption #claim\",claim,alice,4,yellow,2025-02-01\n"
                "\"Zeolite selectivity improves 34% dry.\",\"Fails under humid feed; degrades sharply #limitation\",limitation,bob,4,pink,2025-02-02\n", encoding="utf-8",
            )
            res = run_pipeline(in_dir, Path(tmp) / "out")
            self.assertEqual(res["status"], "ok")
            self.assertTrue(res["validation"]["passed"])
            roles = {c["content_role"] for c in res["knowledge_cards"]}
            self.assertTrue({"quote_only", "commentary_only", "quote_with_commentary"}.issubset(roles))
            for c in res["knowledge_cards"]:
                if c["content_role"] == "commentary_only":
                    self.assertEqual(c["verbatim_quotes"], [])
                    self.assertTrue(c["reader_commentary"])
            ccards = [c for c in res["knowledge_cards"] if c["rel_path"] == "materials/review.csv"]
            self.assertEqual(len(ccards), 2)
            self.assertIn("conflicting_note_preserved", {c["conflict_type"] for c in res["conflicts"]})

    def test_supersedes_distinct_stems_and_earlier_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, mats = Path(tmp) / "in", Path(tmp) / "in" / "materials"
            mats.mkdir(parents=True)
            (mats / "rough_initial.md").write_text("# Solar Draft\n> \"Perovskite efficiency reached 21.1%.\"\nNote: Early #evidence\n", encoding="utf-8")
            fin = "# Solar Final\n> \"Perovskite efficiency reached 24.8%.\"\nNote: Verified NREL #evidence\n"
            (mats / "published_clean.md").write_text(fin, encoding="utf-8")
            (mats / "a_copy_published_clean.md").write_text(fin, encoding="utf-8")
            (in_dir / "version_notes.md").write_text("- materials/published_clean.md supersedes materials/rough_initial.md\n- color pink: limitation\n- color pink: open_question\n", encoding="utf-8")
            res = run_pipeline(in_dir, Path(tmp) / "out")
            self.assertTrue(res["validation"]["passed"])
            self.assertEqual(len(res["version_relations"]), 1)
            self.assertEqual(res["version_relations"][0]["canonical_rel_path"], "materials/published_clean.md")
            pcards = [c for c in res["knowledge_cards"] if "published_clean.md" in c["rel_path"]]
            self.assertEqual(len(pcards), 1)
            self.assertEqual(pcards[0]["rel_path"], "materials/published_clean.md")
            self.assertEqual(len(pcards[0]["provenance_anchors"]), 2)
            self.assertIn("color_convention_conflict", {c["conflict_type"] for c in res["conflicts"]})

    def test_dynamic_json_schema_and_nested_output_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, mats = Path(tmp) / "in", Path(tmp) / "in" / "materials"
            mats.mkdir(parents=True)
            (mats / "clip.html").write_text("<html><head><title>Clip</title></head><body><h1>Protocol</h1><p><mark data-color='blue' data-note='Reusable step' data-tags='reusable_point'>Anneal at 420 K for 40 min.</mark></p></body></html>", encoding="utf-8")
            unseen = {
                "workorder": {"case_id": "unseen-schema-01", "queries": [{"id": "WQ1", "prompt": "Anneal 420 K"}]},
                "output_contract": {"schema": {"type": "object", "required": ["case_id", "status", "deliverables", "audit"], "properties": {
                    "case_id": {"type": "string"}, "status": {"type": "string"},
                    "deliverables": {"type": "object", "required": ["file_inventory", "reading_notes", "themes"], "properties": {"file_inventory": {"type": "array"}, "reading_notes": {"type": "array"}, "themes": {"type": "array"}}},
                    "audit": {"type": "object", "required": ["recovery_plan", "total_count"], "properties": {"recovery_plan": {"type": "array"}, "total_count": {"type": "integer"}}},
                }}},
            }
            (in_dir / "case.json").write_text(json.dumps(unseen), encoding="utf-8")
            res = run_pipeline(in_dir, Path(tmp) / "out")
            self.assertEqual(res["case_id"], "unseen-schema-01")
            self.assertEqual(res["status"], "ok")
            self.assertTrue(res["validation"]["passed"])
            self.assertIsInstance(res["deliverables"]["file_inventory"], list)
            self.assertIsInstance(res["audit"]["total_count"], int)
            self.assertEqual(res["answers"][0]["status"], "supported")

    def test_corrupt_pdf_docx_encrypted_empty_malformed_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, mats = Path(tmp) / "in", Path(tmp) / "in" / "materials"
            mats.mkdir(parents=True)
            dxml = '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Cryo-EM Results</w:t></w:r></w:p><w:p><w:commentRangeStart w:id="0"/><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>Cryo-EM resolution reached 2.8 Angstrom.</w:t></w:r><w:commentRangeEnd w:id="0"/></w:p></w:body></w:document>'
            cxml = '<?xml version="1.0" encoding="UTF-8"?><w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:comment w:id="0" w:author="tester" w:date="2025-04-01T10:00:00Z"><w:p><w:r><w:t>Key cryo-EM evidence #evidence</w:t></w:r></w:p></w:comment></w:comments>'
            with zipfile.ZipFile(mats / "valid_doc.docx", "w") as zf:
                zf.writestr("word/document.xml", dxml)
                zf.writestr("word/comments.xml", cxml)
            (mats / "corrupt_stub.pdf").write_text("NOT A PDF HEADER", encoding="utf-8")
            (mats / "encrypted_stub.pdf").write_bytes(b"%PDF-1.7\n" + b"0" * 3000 + b"\ntrailer << /Encrypt 1 0 R >>\n")
            (mats / "broken.docx").write_bytes(b"not a zip archive")
            (mats / "zero_bytes.txt").write_text("", encoding="utf-8")
            (mats / "broken.json").write_text("{bad json", encoding="utf-8")
            res = run_pipeline(in_dir, Path(tmp) / "out")
            self.assertEqual(res["status"], "partial")
            self.assertTrue(res["validation"]["passed"])
            self.assertIn("Cryo-EM resolution reached 2.8 Angstrom.", [a["verbatim_quote"] for a in res["annotations"]])
            itypes = {r["issue_type"] for r in res["recovery_actions"]}
            self.assertTrue({"corrupt_or_non_pdf", "encrypted_pdf", "corrupt_docx", "empty_file", "malformed_json"}.issubset(itypes))

            empty_in = Path(tmp) / "empty_in"
            empty_in.mkdir()
            self.assertEqual(run_pipeline(empty_in, Path(tmp) / "out_e")["status"], "failed")
            self.assertEqual(run_pipeline(Path(tmp) / "missing", Path(tmp) / "out_m")["status"], "failed")

    def test_validator_rejects_nan_and_dishonest_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            out_dir.mkdir()
            for fn in ("report.md", "knowledge_cards.json", "knowledge_cards.md", "annotations.jsonl", "search_index.json", "trace.jsonl", "trace.md"):
                (out_dir / fn).write_text("ok", encoding="utf-8")
            bad = {k: [] for k in ("inventory", "duplicates", "version_relations", "annotations", "knowledge_cards", "cross_links", "thematic_synthesis", "conflicts", "query_results", "answers", "unread_boundaries", "recovery_actions", "error_handling", "uncertainty", "operations_log")}
            bad.update({"case_id": "t", "status": "ok", "skill_version": "2.0.0", "summary": {"x": float("nan")}, "metadata": {}, "search_index_meta": {}, "validation": {}, "reproduce": {}, "files": {}, "inventory": [{"doc_id": "D1", "file_role": "reading_material", "readable": False}], "error_handling": [{"error": "corrupt"}]})
            rep = validate_output(out_dir, bad)
            self.assertFalse(rep["passed"])
            failed = {c["check"] for c in rep["checks"] if not c["passed"]}
            self.assertTrue({"json_hygiene_no_null_nan_placeholder", "honest_status_and_boundaries"}.issubset(failed))

    def test_overlink_suppression_guard(self) -> None:
        cards = [
            {"card_id": "KC-0001", "doc_id": "D1", "canonical_doc_id": "D1", "version_label": "v1", "rel_path": "a.md", "card_type": "claim", "structured_summary": "Transformer training warmup.", "entities": ["Transformer", "warmup"]},
            {"card_id": "KC-0002", "doc_id": "D2", "canonical_doc_id": "D2", "version_label": "v1", "rel_path": "b.md", "card_type": "claim", "structured_summary": "Transformer inference mobile.", "entities": ["Transformer", "mobile"]},
            {"card_id": "KC-0003", "doc_id": "D3", "canonical_doc_id": "D3", "version_label": "v1", "rel_path": "c.md", "card_type": "claim", "structured_summary": "Transformer quantization INT8.", "entities": ["Transformer", "quantization", "INT8"]},
            {"card_id": "KC-0004", "doc_id": "D4", "canonical_doc_id": "D4", "version_label": "v1", "rel_path": "d.md", "card_type": "claim", "structured_summary": "Transformer quantization INT8 accuracy.", "entities": ["Transformer", "quantization", "INT8", "accuracy"]},
        ]
        inv = [{"doc_id": f"D{i}", "rel_path": f"x{i}.md", "header_metadata": {}} for i in range(1, 5)]
        links, sup, _ = build_cross_links(cards, inv)
        pairs = {(l["source_card_id"], l["target_card_id"]) for l in links}
        self.assertNotIn(("KC-0001", "KC-0002"), pairs)
        self.assertTrue(sup)
        self.assertIn(("KC-0003", "KC-0004"), pairs)

    @unittest.skipIf(fitz is None, "PyMuPDF (fitz) not installed")
    def test_real_pdf_two_column_unscanned_page_and_page_mismatch_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_dir = Path(tmp) / "in"
            in_dir.mkdir()
            doc = fitz.open()
            p1 = doc.new_page(width=600, height=800)
            p1.insert_textbox(fitz.Rect(40, 60, 260, 360), "\n".join(f"LeftColToken{i} catalytic selectivity metric increases rapidly." for i in range(8)), fontsize=10)
            p1.insert_textbox(fitz.Rect(330, 60, 560, 360), "\n".join(f"RightColToken{i} catalyst stability degrades above 600K." for i in range(8)), fontsize=10)
            hl = p1.add_highlight_annot(fitz.Rect(40, 60, 260, 95))
            hl.set_colors(stroke=(1, 1, 0))
            hl.set_info(content="Important catalytic observation #evidence")
            hl.update()
            p2 = doc.new_page(width=600, height=800)
            p2.add_ink_annot([[(100, 100), (180, 130)]]).update()
            doc.save(str(in_dir / "two_col_paper.pdf"))
            doc.close()

            (in_dir / "external_notes.json").write_text(json.dumps({"annotations": [{"source_file": "two_col_paper.pdf", "page": 2, "quote": "LeftColToken0 catalytic selectivity metric increases rapidly.", "comment": "Wrong page #evidence"}]}), encoding="utf-8")
            res = run_pipeline(in_dir, Path(tmp) / "out")
            self.assertEqual(res["status"], "partial")
            self.assertTrue(res["validation"]["passed"])
            panns = [a for a in res["annotations"] if a["rel_path"] == "two_col_paper.pdf"]
            p1a = [a for a in panns if a["page"] == 1][0]
            self.assertEqual(p1a["column_layout_hint"], "multi_column_sorted")
            self.assertIn("LeftColToken0", p1a["verbatim_quote"])
            self.assertEqual([a for a in panns if a["page"] == 2][0]["anchor_status"], "unanchored_no_text_layer")
            self.assertIn("page_anchor_mismatch", {c["conflict_type"] for c in res["conflicts"]})

    def test_search_diagnostics_alias_and_time_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            run_pipeline(PKG_ROOT / "examples" / "sample_case", out_dir)
            idx = json.loads((out_dir / "search_index.json").read_text(encoding="utf-8"))
            self.assertEqual(search_index(idx, query="GraphRAG", time_from="2025-01-01", time_to="2025-12-31")["diagnostics"]["recall_status"], "ok")
            ra = search_index(idx, source="alpha_latest")
            self.assertTrue(ra["hits"] and "alpha_latest" in ra["diagnostics"]["aliases_expanded"])
            rz = search_index(idx, query="What is the nonexistent_xyz constant?", tag="limitation")
            self.assertEqual(rz["diagnostics"]["recall_status"], "zero_recall")
            self.assertTrue(rz["diagnostics"]["under_recall_suggestions"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
