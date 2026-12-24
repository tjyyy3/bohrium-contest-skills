#!/usr/bin/env python3
"""Comprehensive offline self-test suite for SciKB-Trace (challenge-80dd5ddc)."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
EXAMPLES_DIR = SKILL_ROOT / "examples"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import load_json, write_json, write_text
from index_kb import index_knowledge_base
from package_answer import package_results
from retrieve_kb import retrieve_for_query
from validate_output import validate_result


class SciKBTraceTests(unittest.TestCase):
    """End-to-end, edge-case, anti-hallucination, and hygiene test suite."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_lib = EXAMPLES_DIR / "sample_library"
        cls.sample_case = load_json(cls.sample_lib / "case.json")
        cls.sample_draft = load_json(EXAMPLES_DIR / "sample_qa_draft.json")

    def test_1_inventory_dedup_and_versions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            idx = index_knowledge_base(self.sample_lib, work)

            self.assertEqual(idx["case_id"], "sample_co2rr_library_01")
            self.assertEqual(idx["status"], "partial")
            self.assertEqual(len(idx["documents"]), 9)
            self.assertEqual(len(idx["duplicate_clusters"]), 1)

            dup = idx["duplicate_clusters"][0]
            self.assertEqual(dup["canonical_path"], "protocols/SOP_catalyst_prep_v2_active.md")
            self.assertIn("protocols/SOP_catalyst_prep_v2_copy.md", dup["duplicate_paths"])

            vg = idx["version_graph"]
            self.assertGreaterEqual(len(vg["edges"]), 1)
            self.assertIn("DOC-005", vg["active_doc_ids"])
            self.assertIn("DOC-004", vg["superseded_doc_ids"])

            fr = idx["failure_and_recovery"]
            self.assertEqual(len(fr["permission_restricted"]), 1)
            self.assertEqual(
                fr["permission_restricted"][0]["rel_path"],
                "restricted/Confidential_Clinical_Pilot.restricted",
            )

            inv = idx["library_inventory"]
            for dim in (
                "file_types",
                "metadata_fields",
                "directory_hierarchy",
                "duplicate_files",
                "version_relations",
                "permissions_and_provenance",
            ):
                self.assertIn(dim, inv)

    def test_2_hybrid_retrieval_bilingual_and_multihop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            idx = index_knowledge_base(self.sample_lib, work)

            # Multi-hop Q1
            r1 = retrieve_for_query(
                self.sample_case["questions"][0]["question"],
                idx,
                top_k=6,
                hops=2,
                version_policy="active_first",
            )
            hit_paths = [h["rel_path"] for h in r1["hits"]]
            self.assertIn("protocols/SOP_catalyst_prep_v2_active.md", hit_paths)
            self.assertIn("specs/Characterisation_Spec_2026.json", hit_paths)
            self.assertEqual(r1["hits"][0]["rel_path"], "protocols/SOP_catalyst_prep_v2_active.md")
            # Generic 'active' word in Q1 should NOT falsely flag Confidential_Clinical_Pilot as relevant
            self.assertEqual(r1["diagnostics"]["relevant_inaccessible_docs"], [])

            # Metadata filter test (.xml only)
            r_xml = retrieve_for_query(
                "CAT-09 FE_C2H4",
                idx,
                top_k=4,
                hops=1,
                filters={"doc_type": ".xml"},
            )
            self.assertTrue(all(h["rel_path"].endswith(".xml") for h in r_xml["hits"]))
            self.assertGreaterEqual(len(r_xml["hits"]), 1)

            # Restricted query should surface DOC-007 in relevant_inaccessible_docs
            r4 = retrieve_for_query(
                "Confidential_Clinical_Pilot stability",
                idx,
                top_k=4,
                hops=1,
            )
            self.assertGreaterEqual(len(r4["diagnostics"]["relevant_inaccessible_docs"]), 1)

            # Bilingual CJK library test
            cjk_dir = Path(tmp) / "cjk_kb"
            write_text(
                cjk_dir / "notes" / "calcination_zh.md",
                "# 催化剂煅烧规范\n\n批号 CAT-12 需在氩气保护下 550 度煅烧 4 小时。\n",
            )
            cjk_idx = index_knowledge_base(cjk_dir, Path(tmp) / "cjk_work")
            r_zh = retrieve_for_query("CAT-12 煅烧 温度 小时", cjk_idx, top_k=3, hops=1)
            self.assertGreaterEqual(len(r_zh["hits"]), 1)
            self.assertIn("550", r_zh["hits"][0]["text"])

    def test_3_answerable_and_multihop_packaging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            out = Path(tmp) / "output"
            idx = index_knowledge_base(self.sample_lib, work)
            ret = {
                "results": [
                    {**retrieve_for_query(q["question"], idx), "question_id": q["question_id"]}
                    for q in self.sample_case["questions"]
                ]
            }
            res = package_results(idx, self.sample_draft, out, retrieval_data=ret, case_data=self.sample_case)
            report = validate_result(res, idx, self.sample_case)

            self.assertTrue(report["passed"], msg=json.dumps(report, ensure_ascii=False, indent=2))
            self.assertEqual(report["checks_passed"], 15)
            self.assertEqual(report["error_count"], 0)
            self.assertEqual(len(res["rejected_ungrounded_items"]), 0)
            self.assertIn("summary", res)
            self.assertTrue((out / "qa_report.md").exists())
            self.assertTrue((out / "inventory_manifest.json").exists())

    def test_4_conflict_detection_and_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            out = Path(tmp) / "output"
            idx = index_knowledge_base(self.sample_lib, work)

            # Clone draft and deliberately mislabel Q2 as plain "answered" despite unresolved conflict
            tampered_draft = copy.deepcopy(self.sample_draft)
            tampered_draft["questions"][1]["answer_status"] = "answered"

            res = package_results(idx, tampered_draft, out, case_data=self.sample_case)
            q2 = next(q for q in res["qa_results"] if q["question_id"] == "Q2")
            self.assertEqual(q2["answer_status"], "answered_with_conflict")
            self.assertEqual(len(q2["conflicts"]), 1)
            self.assertEqual(len(q2["conflicts"][0]["sides"]), 2)
            report = validate_result(res, idx, self.sample_case)
            self.assertTrue(report["passed"])

    def test_5_strict_abstention_protocols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir = Path(tmp) / "kb"
            work = Path(tmp) / "work"
            out = Path(tmp) / "output"

            write_text(
                kb_dir / "deprecated_only_note.md",
                "---\nversion: v1\nversion_status: deprecated\n---\n\nLegacy solvent density was 0.789 g/mL.\n",
            )
            # Simulated scanned PDF (no extractable text)
            write_text(kb_dir / "scan_1998.pdf", "%PDF-1.4\n% binary-image-stub-without-text\n")

            idx = index_knowledge_base(kb_dir, work)
            self.assertEqual(idx["status"], "partial")
            self.assertEqual(len(idx["failure_and_recovery"]["unreadable_or_corrupted"]), 1)

            # Draft attempts to claim deprecated-only doc as active answered + ignores scanned PDF
            draft = {
                "case_id": "abstention_case",
                "questions": [
                    {
                        "question_id": "Q_DEP",
                        "question": "What is the current active solvent density?",
                        "query_scope": "active_current",
                        "answer_status": "answered",
                        "answer": "0.789 g/mL",
                        "claims": [
                            {
                                "claim_id": "C1",
                                "statement": "Solvent density is 0.789 g/mL.",
                                "citations": [
                                    {
                                        "doc_id": "DOC-001",
                                        "locator_type": "line_range",
                                        "locator": "L6-L6",
                                        "quote": "Legacy solvent density was 0.789 g/mL.",
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "question_id": "Q_SCAN",
                        "question": "What does scan_1998.pdf say?",
                        "query_scope": "active_current",
                        "answer_status": "answered",
                        "answer": "Guessing contents.",
                        "claims": [],
                    },
                ],
            }
            ret = {
                "results": [
                    {**retrieve_for_query(q["question"], idx), "question_id": q["question_id"]}
                    for q in draft["questions"]
                ]
            }
            res = package_results(idx, draft, out, retrieval_data=ret)
            q_dep, q_scan = res["qa_results"]
            self.assertEqual(q_dep["answer_status"], "deprecated_only")
            self.assertTrue(bool(q_dep["what_is_missing"]))
            self.assertEqual(q_scan["answer_status"], "unreadable_or_missing")
            self.assertTrue(bool(q_scan["what_is_missing"]))

            report = validate_result(res, idx)
            self.assertTrue(report["passed"], msg=json.dumps(report, ensure_ascii=False, indent=2))

    def test_6_hallucination_and_stale_version_quarantine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            out = Path(tmp) / "output"
            idx = index_knowledge_base(self.sample_lib, work)

            bad_draft = {
                "case_id": "sample_co2rr_library_01",
                "questions": [
                    {
                        "question_id": "Q_HALLUC",
                        "question": "What is the current calcination temperature?",
                        "query_scope": "active_current",
                        "answer_status": "answered",
                        "answer": "999 deg C from page 4 and 450 deg C from v1.",
                        "claims": [
                            {
                                "claim_id": "C_FAKE_QUOTE",
                                "statement": "Fabricated quote.",
                                "citations": [
                                    {
                                        "doc_id": "DOC-005",
                                        "locator_type": "line_range",
                                        "locator": "L13-L13",
                                        "quote": "completely invented quote not in file",
                                    }
                                ],
                            },
                            {
                                "claim_id": "C_FAKE_PDF",
                                "statement": "Fabricated PDF page on Markdown.",
                                "citations": [
                                    {
                                        "doc_id": "DOC-005",
                                        "locator_type": "pdf_page",
                                        "locator": "page_1",
                                        "quote": "520 deg C",
                                    }
                                ],
                            },
                            {
                                "claim_id": "C_STALE",
                                "statement": "Uses deprecated v1 as current truth.",
                                "citations": [
                                    {
                                        "doc_id": "DOC-004",
                                        "locator_type": "line_range",
                                        "locator": "L14-L14",
                                        "quote": "anneal Cu2O precursor powders at 450 deg C for 2 h",
                                    }
                                ],
                            },
                        ],
                    }
                ],
            }
            res = package_results(idx, bad_draft, out, case_data=self.sample_case)
            # All 3 bad citations + 3 stripped claims quarantined; Q_HALLUC forced to abstain
            self.assertGreaterEqual(len(res["rejected_ungrounded_items"]), 3)
            q = res["qa_results"][0]
            self.assertEqual(q["claims"], [])
            self.assertEqual(q["answer_status"], "insufficient_evidence")
            report = validate_result(res, idx, self.sample_case)
            self.assertTrue(report["passed"])

    def test_7_malformed_and_empty_kb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 7a. Empty KB
            empty_dir = Path(tmp) / "empty_kb"
            empty_dir.mkdir(parents=True, exist_ok=True)
            empty_idx = index_knowledge_base(empty_dir, Path(tmp) / "empty_work")
            self.assertEqual(empty_idx["status"], "failed")
            self.assertEqual(empty_idx["chunks"], [])

            empty_draft = {
                "case_id": "empty_case",
                "questions": [
                    {
                        "question_id": "Q1",
                        "question": "Any findings?",
                        "answer_status": "answered",
                        "answer": "Should abstain",
                        "claims": [],
                    }
                ],
            }
            empty_res = package_results(empty_idx, empty_draft, Path(tmp) / "empty_out")
            self.assertEqual(empty_res["qa_results"][0]["answer_status"], "insufficient_evidence")
            self.assertTrue(validate_result(empty_res, empty_idx)["passed"])

            # 7b. Mixed valid + malformed JSON + malformed XML + empty TXT + non-UTF8 binary
            mixed_dir = Path(tmp) / "mixed_kb"
            write_text(mixed_dir / "valid.md", "# Valid Note\n\nMeasured pH = 6.8 in buffer.\n")
            write_text(mixed_dir / "broken.json", "{bad json: [1, 2")
            write_text(mixed_dir / "broken.xml", "<root><unclosed></root>")
            write_text(mixed_dir / "empty.txt", "")
            (mixed_dir / "bad_bytes.md").write_bytes(b"\xff\xfe\x00\x80invalid_utf8")

            mixed_idx = index_knowledge_base(mixed_dir, Path(tmp) / "mixed_work")
            self.assertEqual(mixed_idx["status"], "partial")
            self.assertGreaterEqual(len(mixed_idx["chunks"]), 1)
            self.assertGreaterEqual(len(mixed_idx["failure_and_recovery"]["unreadable_or_corrupted"]), 3)
            self.assertEqual(len(mixed_idx["failure_and_recovery"]["skipped_files"]), 1)

    def test_8_validator_catches_all_tamper_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            out = Path(tmp) / "output"
            idx = index_knowledge_base(self.sample_lib, work)
            clean_res = package_results(idx, self.sample_draft, out, case_data=self.sample_case)

            # 1. Missing output_contract key
            t1 = copy.deepcopy(clean_res)
            del t1["summary"]
            r1 = validate_result(t1, idx, self.sample_case)
            self.assertFalse(r1["passed"])

            # 2. Tampered quote
            t2 = copy.deepcopy(clean_res)
            t2["qa_results"][0]["claims"][0]["citations"][0]["quote"] = "tampered non-existent quote"
            r2 = validate_result(t2, idx, self.sample_case)
            self.assertFalse(r2["passed"])

            # 3. Fabricated pdf_page
            t3 = copy.deepcopy(clean_res)
            t3["qa_results"][0]["claims"][0]["citations"][0]["locator_type"] = "pdf_page"
            r3 = validate_result(t3, idx, self.sample_case)
            self.assertFalse(r3["passed"])

            # 4. Hidden restricted file
            t4 = copy.deepcopy(clean_res)
            t4["failure_and_recovery"]["permission_restricted"] = []
            r4 = validate_result(t4, idx, self.sample_case)
            self.assertFalse(r4["passed"])

            # 5. Placeholder leakage
            t5 = copy.deepcopy(clean_res)
            t5["qa_results"][0]["answer"] = "TODO fill in final temperature"
            r5 = validate_result(t5, idx, self.sample_case)
            self.assertFalse(r5["passed"])

            # 6. Abstention without what_is_missing
            t6 = copy.deepcopy(clean_res)
            t6["qa_results"][2]["what_is_missing"] = []
            r6 = validate_result(t6, idx, self.sample_case)
            self.assertFalse(r6["passed"])

            # 7. Unresolved conflict disguised as plain answered
            t7 = copy.deepcopy(clean_res)
            t7["qa_results"][1]["answer_status"] = "answered"
            r7 = validate_result(t7, idx, self.sample_case)
            self.assertFalse(r7["passed"])

            # 8. Active-current 'answered' claim citing deprecated/superseded doc
            t8 = copy.deepcopy(clean_res)
            t8["qa_results"][0]["claims"][0]["citations"][0] = {
                "doc_id": "DOC-004",
                "rel_path": "protocols/SOP_catalyst_prep_v1_deprecated.md",
                "version": "v1",
                "version_status": "deprecated",
                "locator_type": "line_range",
                "locator": "L14-L14",
                "quote": "anneal Cu2O precursor powders at 450 deg C for 2 h in static air.",
            }
            r8 = validate_result(t8, idx, self.sample_case)
            self.assertFalse(r8["passed"])

    def test_9_package_hygiene(self) -> None:
        all_files = [p for p in SKILL_ROOT.rglob("*") if p.is_file()]
        all_dirs = [p for p in SKILL_ROOT.rglob("*") if p.is_dir()]

        self.assertLessEqual(len(all_files), 45, f"Too many files: {len(all_files)}")
        total_bytes = sum(p.stat().st_size for p in all_files)
        self.assertLess(total_bytes, int(1.8 * 1024 * 1024), f"Total size too large: {total_bytes}")

        for d in all_dirs:
            self.assertNotEqual(d.name, "__pycache__")
            self.assertFalse(d.is_symlink())

        secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})")
        for p in all_files:
            self.assertFalse(p.is_symlink(), f"Symlink disallowed: {p}")
            self.assertNotEqual(p.suffix.lower(), ".pyc", f".pyc disallowed: {p}")
            self.assertLess(p.stat().st_size, 500 * 1024, f"File exceeds 500KB: {p}")
            raw = p.read_bytes()
            self.assertNotIn(b"\x00", raw, f"Binary null byte found in {p}")
            txt = raw.decode("utf-8")
            self.assertIsNone(secret_re.search(txt), f"Possible secret token found in {p}")

        gh_url = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(
            gh_url,
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-80dd5ddc",
        )

        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_md.startswith("---\n"))
        self.assertIn("name:", skill_md[:400])
        self.assertIn("description:", skill_md[:1200])

        sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for sec in ("## 好任务", "## 好作品", "## 好效果"):
            self.assertIn(sec, sub_md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
