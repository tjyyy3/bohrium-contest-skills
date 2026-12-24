"""Comprehensive offline self-test suite for ai-e194e609 faithful-academic-rewrite."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PACKAGE_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ai_pattern_detector import diagnose_case, diagnose_passage
from common import load_json_utf8, load_rules, sha256_file, sha256_text, write_json_utf8
from docx_extract import extract_input
from fidelity_auditor import build_audited_result
from run_pipeline import main as pipeline_main
from validate_output import validate_package, validate_result


def _create_synthetic_docx(path: Path) -> None:
    """Create a valid minimal OOXML .docx with paragraphs, table, yellow highlight, and comment."""
    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:r><w:t>编辑要求：仅修改 E01 和 E02，未编号段落保持只读。</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>引言背景（只读上下文）：风电叶片在服役期受交变载荷影响，需开展定期巡检。</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>E01：第一阶段拟采用激光位移传感器采集叶尖挠度，待实测误差小于3.0%后再冻结阈值。</w:t></w:r>
    </w:p>
    <w:p>
      <w:commentRangeStart w:id="1"/>
      <w:r><w:t>E02：</w:t></w:r>
      <w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>近年来，随着风电装机容量的快速发展，</w:t></w:r>
      <w:r><w:t>本研究拟在实验台架上对比两种算法，但该方案尚未开展现场海试（Wang et al., 2024）。</w:t></w:r>
      <w:commentRangeEnd w:id="1"/>
      <w:r><w:commentReference w:id="1"/></w:r>
    </w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>E01</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>若已清楚可原样保留并说明理由</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>
"""
    comments_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:comment w:id="1" w:author="Editor" w:date="2026-12-01T10:00:00Z">
    <w:p><w:r><w:t>去掉套话，保留未开展现场海试状态与引文。</w:t></w:r></w:p>
  </w:comment>
</w:comments>
"""
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2003/content-types">
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>
</Types>
"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""
    doc_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>
</Relationships>
"""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/comments.xml", comments_xml)


class FaithfulRewriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_rules()

    def test_01_demo_zh_end_to_end_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ext_p = tmp_dir / "extracted.json"
            diag_p = tmp_dir / "diag.json"
            res_p = tmp_dir / "result.json"

            self.assertEqual(
                pipeline_main(["extract", "--input", str(PACKAGE_ROOT / "examples" / "sample_case_zh.json"), "--out", str(ext_p)]),
                0,
            )
            self.assertEqual(
                pipeline_main(["diagnose", "--extracted", str(ext_p), "--genre", "empirical_research", "--no-op-ids", "E01", "--out", str(diag_p)]),
                0,
            )
            diag = load_json_utf8(diag_p)
            self.assertTrue(diag["diagnoses"][0]["no_op_candidate"])
            self.assertGreaterEqual(diag["diagnoses"][1]["ai_feature_count"], 3)

            self.assertEqual(
                pipeline_main([
                    "audit",
                    "--extracted", str(ext_p),
                    "--rewrites", str(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json"),
                    "--expected-targets", "E01,E02,E03",
                    "--out", str(res_p),
                ]),
                0,
            )
            res = load_json_utf8(res_p)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["result"]["summary"]["verified"], 3)
            self.assertEqual(res["result"]["passages"][0]["action"], "preserved_verbatim")
            self.assertEqual(res["result"]["passages"][1]["fidelity_checklist"]["ai_features_after"], 0)
            self.assertEqual(
                pipeline_main(["validate", "--result", str(res_p), "--case-id", "DEMO-ZH", "--expected-targets", "E01,E02,E03"]),
                0,
            )

    def test_02_demo_en_qualitative_interaction_pass(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_en.json")
        diag = diagnose_case(extracted, rules=self.rules, genre="qualitative_interaction", language="en")
        self.assertGreaterEqual(diag["diagnoses"][0]["ai_feature_count"], 3)
        self.assertGreaterEqual(diag["diagnoses"][1]["ai_feature_count"], 2)

        rewrites = {
            "case_id": "DEMO-EN",
            "rewrites": {
                "E01": {
                    "action": "rewritten",
                    "replacement_text": (
                        "In English-medium instruction (EMI) classrooms, students self-reported using L1 terminology "
                        "during group problem-solving to clarify conceptual bottlenecks (Li, 2022), whereas observed "
                        "turn-taking sequences suggested more frequent L1 shifts during procedural repairs."
                    ),
                    "edit_rationale": "Removed boilerplate opener and 'pivotal role' hype while preserving self-report vs. turn-taking distinction and Li (2022) placement.",
                    "ai_features_addressed": ["boilerplate_openers", "empty_elevation"],
                },
                "E02": {
                    "action": "rewritten",
                    "replacement_text": (
                        "The constructed example below illustrates how an instructor may scaffold technical definitions "
                        "across languages, though these illustrative turns do not establish universal pedagogical "
                        "effectiveness across all STEM disciplines."
                    ),
                    "edit_rationale": "Removed 'Needless to say' and 'serves as a testament to' while retaining constructed-example status and scope limit.",
                    "ai_features_addressed": ["boilerplate_openers", "vague_abstract_fillers"],
                },
            },
        }
        res = build_audited_result(extracted, rewrites, rules=self.rules, language="en", expected_targets=["E01", "E02"])
        self.assertEqual(res["status"], "success")
        errs, _ = validate_result(res, expected_case_id="DEMO-EN", expected_targets=["E01", "E02"])
        self.assertEqual(errs, [])

    def test_03_ooxml_docx_extraction_comments_highlights_and_sha(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mat_dir = tmp_dir / "materials"
            mat_dir.mkdir()
            docx_path = mat_dir / "C_SYN.docx"
            _create_synthetic_docx(docx_path)
            actual_sha = sha256_file(docx_path)

            input_json = tmp_dir / "input.json"
            write_json_utf8(
                input_json,
                {
                    "case_id": "C_SYN",
                    "material": {"filename": "C_SYN.docx", "path": "materials/C_SYN.docx", "sha256": actual_sha},
                    "case_specific_instruction": "E01 若清楚可保留。",
                },
            )
            extracted = extract_input(input_json)
            self.assertEqual(extracted["extraction_status"], "ok")
            self.assertTrue(extracted["document_meta"]["sha256_verified"])
            self.assertEqual([t["target_id"] for t in extracted["targets"]], ["E01", "E02"])
            e1, e2 = extracted["targets"]
            self.assertIn("可原样保留", e1["edit_instruction"])
            self.assertEqual(e2["highlights"][0]["color"], "yellow")
            self.assertIn("风电装机容量", e2["highlights"][0]["text"])
            self.assertEqual(e2["comments"][0]["author"], "Editor")
            self.assertIn("未开展现场海试", e2["comments"][0]["comment_text"])
            self.assertGreaterEqual(len(extracted["readonly_context"]), 2)

            # Verify SHA mismatch triggers warning.
            write_json_utf8(
                input_json,
                {
                    "case_id": "C_SYN",
                    "material": {"filename": "C_SYN.docx", "path": "materials/C_SYN.docx", "sha256": "0" * 64},
                },
            )
            bad_sha_ext = extract_input(input_json)
            self.assertFalse(bad_sha_ext["document_meta"]["sha256_verified"])
            self.assertTrue(any("SHA-256 mismatch" in w for w in bad_sha_ext["warnings"]))

    def test_04_missing_docx_material_honest_unable_to_determine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            input_json = Path(tmp) / "input.json"
            write_json_utf8(
                input_json,
                {
                    "case_id": "C01",
                    "material": {"filename": "C01_固定案例.docx", "path": "materials/C01_固定案例.docx", "sha256": "abc"},
                },
            )
            extracted = extract_input(input_json)
            self.assertEqual(extracted["extraction_status"], "missing_material")
            res = build_audited_result(extracted, {"case_id": "C01", "rewrites": {}}, rules=self.rules)
            self.assertEqual(res["status"], "unable_to_determine")
            self.assertTrue(any("missing" in u.lower() for u in res["uncertainties"]))

    def test_05_fatal_overclaim_and_causal_upgrade_blocked(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_zh.json")
        bad_rewrites = load_json_utf8(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json")
        # Turn E03 hedged correlation into strong causal claim!
        bad_rewrites["rewrites"]["E03"]["replacement_text"] = (
            "零模型比较证明，林线过渡带的群落功能多样性必然导致单一气候因子变化（p < 0.05）。"
        )
        res = build_audited_result(extracted, bad_rewrites, rules=self.rules)
        e3 = res["result"]["passages"][2]
        codes = {f["code"] for f in e3["fidelity_checklist"]["audit_flags"]}
        self.assertIn("CAUSAL_OR_OVERCLAIM_UPGRADE", codes)
        self.assertEqual(e3["fidelity_checklist"]["review_status"], "failed")
        self.assertEqual(res["status"], "partial")

    def test_06_fatal_status_promotion_planned_to_completed_blocked(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_zh.json")
        bad_rewrites = load_json_utf8(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json")
        # Promote E01 planned calibration into completed empirical verification!
        bad_rewrites["rewrites"]["E01"] = {
            "action": "rewritten",
            "replacement_text": "第一阶段已验证并完成了叶片根部应变片静载标定，误差低于2.5%且已冻结现场验收阈值。",
            "edit_rationale": "Improper promotion test.",
        }
        res = build_audited_result(extracted, bad_rewrites, rules=self.rules)
        e1 = res["result"]["passages"][0]
        codes = {f["code"] for f in e1["fidelity_checklist"]["audit_flags"]}
        self.assertIn("RESEARCH_STATUS_SHIFT", codes)
        self.assertEqual(e1["fidelity_checklist"]["review_status"], "failed")
        self.assertNotEqual(res["status"], "success")

    def test_07_citation_drop_and_cross_sentence_shift_blocked(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_en.json")
        # Case A: Cross-sentence shift on E01 (2 sentences -> 2 sentences, citation moved).
        rewrites_shift = {
            "case_id": "DEMO-EN",
            "rewrites": {
                "E01": {
                    "action": "rewritten",
                    "replacement_text": (
                        "In EMI classrooms, code-switching shapes classroom discourse (Li, 2022). "
                        "Students self-reported using L1 terminology during group problem-solving, whereas observed "
                        "turn-taking sequences suggested more frequent L1 shifts during procedural repairs."
                    ),
                },
                "E02": {
                    "action": "rewritten",
                    "replacement_text": (
                        "The constructed example below illustrates how an instructor may scaffold technical definitions "
                        "across languages, though these illustrative turns do not establish universal pedagogical "
                        "effectiveness across all STEM disciplines."
                    ),
                },
            },
        }
        res_shift = build_audited_result(extracted, rewrites_shift, rules=self.rules, language="en")
        e1_codes = {f["code"] for f in res_shift["result"]["passages"][0]["fidelity_checklist"]["audit_flags"]}
        self.assertIn("CITATION_SHIFTED_SENTENCE", e1_codes)
        self.assertEqual(res_shift["status"], "partial")

        # Case B: Dropped citation -> critical mismatch.
        rewrites_drop = {
            "case_id": "DEMO-EN",
            "rewrites": {
                "E01": {
                    "action": "rewritten",
                    "replacement_text": (
                        "Students self-reported using L1 terminology during group problem-solving, whereas observed "
                        "turn-taking sequences suggested more frequent L1 shifts during procedural repairs."
                    ),
                },
                "E02": rewrites_shift["rewrites"]["E02"],
            },
        }
        res_drop = build_audited_result(extracted, rewrites_drop, rules=self.rules, language="en")
        e1_drop_codes = {f["code"] for f in res_drop["result"]["passages"][0]["fidelity_checklist"]["audit_flags"]}
        self.assertIn("CITATION_MISMATCH", e1_drop_codes)

    def test_08_number_exception_and_direction_loss_blocked(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_zh.json")
        bad_rewrites = load_json_utf8(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json")
        # Drop 2.5% in E01, drop exception & flip direction in E02.
        bad_rewrites["rewrites"]["E01"] = {
            "action": "rewritten",
            "replacement_text": "第一阶段拟通过静载标定确定叶片根部应变片灵敏度系数，待标定误差小于5.0%后再冻结现场验收阈值。",
        }
        bad_rewrites["rewrites"]["E02"] = {
            "action": "rewritten",
            "replacement_text": "随海拔升高，比叶面积下降而叶片干物质含量上升，种子质量也遵循该策略（Zhang et al., 2023）。",
        }
        res = build_audited_result(extracted, bad_rewrites, rules=self.rules)
        e1_codes = {f["code"] for f in res["result"]["passages"][0]["fidelity_checklist"]["audit_flags"]}
        e2_codes = {f["code"] for f in res["result"]["passages"][1]["fidelity_checklist"]["audit_flags"]}
        self.assertIn("NUMBER_MISMATCH", e1_codes)
        self.assertIn("EXCEPTION_MARKER_DROPPED", e2_codes)

        # Even if someone tampers with status="success", validate_result must reject!
        res["status"] = "success"
        errs, _ = validate_result(res)
        self.assertTrue(any("numeric tokens differ" in e for e in errs))

    def test_09_readonly_scope_and_locked_target_enforcement(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_zh.json")
        rewrites = load_json_utf8(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json")
        # Simulate tampering with a read-only paragraph.
        rewrites["edited_readonly_context"] = [
            {"location": "body.p[1]", "text": "擅自改写了未编号引言。", "sha256": sha256_text("擅自改写了未编号引言。")}
        ]
        res = build_audited_result(extracted, rewrites, rules=self.rules, locked_ids={"E01"})
        self.assertEqual(res["status"], "failed")
        self.assertFalse(res["result"]["scope_compliance"]["all_locked_unchanged"])

        # Locked E01 modified -> critical LOCKED_TARGET_MODIFIED.
        rewrites2 = load_json_utf8(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json")
        rewrites2["rewrites"]["E01"] = {"action": "rewritten", "replacement_text": "改写被锁定的E01，2.5%。"}
        res2 = build_audited_result(extracted, rewrites2, rules=self.rules, locked_ids={"E01"})
        e1_codes = {f["code"] for f in res2["result"]["passages"][0]["fidelity_checklist"]["audit_flags"]}
        self.assertIn("LOCKED_TARGET_MODIFIED", e1_codes)

    def test_10_repetition_distinction_and_empty_malformed_inputs(self) -> None:
        diag = diagnose_passage(
            {
                "target_id": "E01",
                "original_text": "比叶面积在2000 m升高12.5%。值得注意的是，这一显著上升趋势体现出12.5%的变化，凸显了显著上升趋势。",
            },
            rules=self.rules,
            language="zh",
        )
        rep = diag["repetition_analysis"]
        self.assertTrue(any("12.5%" in x for x in rep["necessary_technical_recurrence"]))
        self.assertTrue(any("上升趋势" in x or "显著" in x for x in rep["harmful_repetition"]))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            empty_case = tmp_dir / "empty.json"
            write_json_utf8(empty_case, {"case_id": "EMPTY", "targets": []})
            ext_empty = extract_input(empty_case)
            self.assertEqual(ext_empty["extraction_status"], "empty_targets")
            res_empty = build_audited_result(ext_empty, {"case_id": "EMPTY", "rewrites": {}}, rules=self.rules)
            self.assertEqual(res_empty["status"], "unable_to_determine")
            # Ensure validator blocks claiming success on empty passages.
            res_empty["status"] = "success"
            errs, _ = validate_result(res_empty)
            self.assertTrue(len(errs) > 0)

            # Malformed JSON & non-UTF-8 bytes return exit code 2 cleanly.
            bad_json = tmp_dir / "bad.json"
            bad_json.write_text("{not valid json", encoding="utf-8")
            self.assertEqual(pipeline_main(["extract", "--input", str(bad_json), "--out", str(tmp_dir / "o.json")]), 2)

            non_utf8 = tmp_dir / "bad_utf8.json"
            non_utf8.write_bytes(b"\xff\xfe\x00\x00")
            self.assertEqual(pipeline_main(["extract", "--input", str(non_utf8), "--out", str(tmp_dir / "o2.json")]), 2)

    def test_11_placeholder_rejection_and_missing_target_downgrade(self) -> None:
        extracted = extract_input(PACKAGE_ROOT / "examples" / "sample_case_zh.json")
        rewrites = load_json_utf8(PACKAGE_ROOT / "examples" / "sample_rewrites_zh.json")
        rewrites["rewrites"]["E02"]["replacement_text"] = "[TODO] 随海拔升高，比叶面积上升（Zhang et al., 2023）。"
        del rewrites["rewrites"]["E03"]
        res = build_audited_result(extracted, rewrites, rules=self.rules, expected_targets=["E01", "E02", "E03"])
        self.assertEqual(res["status"], "partial")
        e2_codes = {f["code"] for f in res["result"]["passages"][1]["fidelity_checklist"]["audit_flags"]}
        e3_codes = {f["code"] for f in res["result"]["passages"][2]["fidelity_checklist"]["audit_flags"]}
        self.assertIn("PLACEHOLDER_IN_OUTPUT", e2_codes)
        self.assertIn("MISSING_REPLACEMENT", e3_codes)
        errs, _ = validate_result(res, expected_case_id="DEMO-ZH", expected_targets=["E01", "E02", "E03"])
        self.assertTrue(any("placeholder" in e.lower() for e in errs))

    def test_12_package_hygiene_and_submission_md(self) -> None:
        errs, warns, stats = validate_package(PACKAGE_ROOT)
        self.assertEqual(errs, [], f"Package hygiene errors: {errs}")
        self.assertEqual(warns, [], f"Package hygiene warnings: {warns}")
        self.assertLessEqual(stats["file_count"], 45)
        self.assertLess(stats["total_bytes"], int(1.8 * 1024 * 1024))


if __name__ == "__main__":
    unittest.main(verbosity=2)
