"""Comprehensive offline self-test suite for the Scientific Paper Translation Skill.

Run with:
    python -B -X utf8 tests/run_self_tests.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from align_render import align_translations, build_result_json, render_bilingual_markdown
from common import mask_protected_tokens, read_json_utf8, restore_protected_tokens, write_json_utf8, write_text_utf8
from glossary_engine import audit_glossary_consistency, build_translation_packets, merge_glossaries
from ingest_segment import extract_document, inspect_case, segment_document
from qa_audit import render_review_checklist, run_qa_audit
from validate_contract import validate_result


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_01_normal_end_to_end_cli() -> dict[str, Any]:
    """End-to-end CLI test on examples/sample_input.md with prepare -> finalize."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        work = tmp_path / "work"
        out = tmp_path / "output"

        prep_cmd = [
            sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "pipeline.py"),
            "prepare",
            "--input", str(SKILL_ROOT / "examples" / "sample_input.md"),
            "--work-dir", str(work),
            "--glossary", str(SKILL_ROOT / "examples" / "sample_glossary.json"),
        ]
        p1 = subprocess.run(prep_cmd, capture_output=True, text=True, encoding="utf-8", check=True)
        prep_out = json.loads(p1.stdout)
        _assert(prep_out["status"] == "prepared", f"Unexpected prepare output: {prep_out}")
        _assert(prep_out["segments_in_scope"] >= 5, f"Expected >=5 segments, got {prep_out['segments_in_scope']}")

        seg_doc = read_json_utf8(work / "segments.json")
        # Build accurate masked translations for every extracted segment
        translations: dict[str, str] = {}
        for seg in seg_doc["segments"]:
            sid = seg["seg_id"]
            src = seg["source_text"]
            masked = seg["masked_text"]
            if "Low-Temperature Density Functional Theory" in src:
                translations[sid] = "# 金属有机框架的低温密度泛函理论分析"
            elif "Abstract:" in src:
                # Use masked tokens to verify lossless restoration of math & citations
                translations[sid] = (
                    "摘要：我们采用密度泛函理论（DFT）计算研究了一种铜基金属有机框架（MOF）中的气体吸附行为 ⟦CIT_001⟧。"
                    "尽管孔隙体积增加了 14.2%，但除非活化温度达到至少 150 °C，否则结合焓并未发生显著变化（⟦MATH_001⟧，⟦MATH_002⟧）。"
                )
            elif src.startswith("## 1. Methods"):
                translations[sid] = "## 1. 方法"
            elif "Electronic energies were computed" in src:
                translations[sid] = "电子能量采用密度泛函理论（DFT）计算，平面波截断能为 500 eV，收敛阈值为 ⟦MATH_001⟧ ⟦CIT_001⟧。吸附能如式 (1) 所示："
            elif "E_{\\text{ads}}" in src:
                translations[sid] = masked
            elif "Fig. 1:" in src:
                translations[sid] = "图 1：在 273 K 和 298 K 下模拟得到的 ⟦MATH_001⟧ 吸附等温线（分别为红色和蓝色曲线），在 100 kPa 下显示为 ⟦MATH_002⟧。"
            else:
                translations[sid] = src

        t_path = work / "translations.json"
        write_json_utf8(t_path, translations)

        fin_cmd = [
            sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "pipeline.py"),
            "finalize",
            "--segments", str(work / "segments.json"),
            "--translations", str(t_path),
            "--glossary", str(work / "glossary_draft.json"),
            "--output-dir", str(out),
            "--case-id", "TEST_CASE_01",
        ]
        p2 = subprocess.run(fin_cmd, capture_output=True, text=True, encoding="utf-8", check=True)
        fin_out = json.loads(p2.stdout)
        _assert(fin_out["status"] == "success", f"Expected status=success, got {fin_out}")
        _assert(fin_out["qa_verdict"] == "PASS", f"Expected PASS, got {fin_out}")
        _assert(fin_out["contract_valid"] is True, f"Contract invalid: {fin_out}")
        for fname in ("result.json", "bilingual.md", "alignment.json", "glossary.json", "qa_report.json", "review_checklist.md"):
            _assert((out / fname).exists(), f"Missing output artifact: {fname}")
        return {"segments": prep_out["segments_in_scope"], "metrics": fin_out["metrics"]}


def test_02_formula_heavy_masking_and_mutation_detection() -> dict[str, Any]:
    """Verify display/inline math, scientific notation, LaTeX citations, and mutation detection."""
    src = (
        r"Using $\Delta G = \Delta H - T\Delta S$ and $k_{\text{cat}} = 3.2 \times 10^{-4}\ \text{s}^{-1}$, "
        r"we verify Eq. (3) and Table 2a at $25 \pm 0.5$ °C with 12.5 mg/mL \cite{smith2023,lee2024} [4-6]."
    )
    masked, tmap = mask_protected_tokens(src)
    _assert("⟦MATH_001⟧" in masked and "⟦CIT_001⟧" in masked and "⟦CIT_002⟧" in masked, f"Masking missed tokens: {masked}")

    # Good translation with masked tokens
    good_zh = (
        "利用 ⟦MATH_001⟧ 与 ⟦MATH_002⟧，我们在 ⟦MATH_003⟧ °C、12.5 mg/mL 条件下验证了式 (3) 与表 2a ⟦CIT_001⟧ ⟦CIT_002⟧。"
    )
    restored, missing = restore_protected_tokens(good_zh, tmap)
    _assert(not missing, f"Unexpected missing tokens: {missing}")
    _assert(r"\Delta G = \Delta H - T\Delta S" in restored and r"\cite{smith2023,lee2024}" in restored, "Restoration failed")

    # Build a 1-segment doc and verify good passes while mutated fails
    with tempfile.TemporaryDirectory() as tmp:
        fpath = Path(tmp) / "formula.md"
        write_text_utf8(fpath, src)
        seg_doc = segment_document(extract_document(fpath))
        sid = seg_doc["segments"][0]["seg_id"]

        good_align = align_translations(seg_doc, {sid: good_zh})
        good_qa = run_qa_audit(good_align)
        _assert(good_qa["overall_verdict"] == "PASS", f"Expected PASS on faithful formula translation: {good_qa['issues']}")

        # Mutated translation: altered formula, dropped citation, changed unit mg/mL -> mg/L, dropped Table 2a index
        bad_zh = (
            r"利用 $\Delta G = \Delta H + T\Delta S$，我们在 25 ± 0.5 °C、12.5 mg/L 条件下验证了式 (3) 与表 3 [4-5]。"
        )
        bad_align = align_translations(seg_doc, {sid: bad_zh})
        bad_qa = run_qa_audit(bad_align)
        codes = {i["code"] for i in bad_qa["issues"]}
        _assert("FORMULA_MISMATCH" in codes, f"Missed formula mutation: {codes}")
        _assert("CITATION_MISSING_OR_ALTERED" in codes, f"Missed citation mutation: {codes}")
        _assert("CROSS_REF_NUMBER_MISSING" in codes, f"Missed Table 2a ref mutation: {codes}")
        _assert("UNIT_MISSING_OR_ALTERED" in codes, f"Missed mg/mL -> mg/L unit mutation: {codes}")
        return {"good_verdict": good_qa["overall_verdict"], "mutated_codes_caught": sorted(codes)}


def test_03_cross_page_stitching_and_header_filtering() -> dict[str, Any]:
    """Test multi-page hyphenation merge, cross-page sentence stitching, and running header/footer stripping."""
    page1 = (
        "Journal of Test Science\n\n"
        "# Cross-Page Paper\n\n"
        "The catalytic reaction proceeds via an electro-\n\n"
        "Page 1"
    )
    page2 = (
        "Journal of Test Science\n\n"
        "chemical pathway that reduces overpotential by 35 mV.\n\n"
        "A second paragraph begins cleanly on page two and continues\n\n"
        "Page 2"
    )
    page3 = (
        "Journal of Test Science\n\n"
        "without interruption onto page three with consistent provenance.\n\n"
        "Page 3"
    )
    with tempfile.TemporaryDirectory() as tmp:
        fpath = Path(tmp) / "multipage.txt"
        write_text_utf8(fpath, "\f".join([page1, page2, page3]))
        seg_doc = segment_document(extract_document(fpath))
        _assert(seg_doc["pages_total"] == 3, f"Expected 3 pages, got {seg_doc['pages_total']}")
        _assert(len(seg_doc["filtered_artifacts"]) >= 6, f"Expected running headers & page numbers filtered, got {seg_doc['filtered_artifacts']}")
        texts = [s["source_text"] for s in seg_doc["segments"]]
        _assert(any("electrochemical pathway" in t for t in texts), f"Hyphenation cross-page merge failed: {texts}")
        _assert(any("continues without interruption" in t for t in texts), f"Mid-sentence cross-page merge failed: {texts}")
        merged_segs = [s for s in seg_doc["segments"] if s["cross_page_merged"]]
        _assert(len(merged_segs) == 2, f"Expected 2 cross-page merged segments, got {len(merged_segs)}")
        _assert(merged_segs[0]["pages"] == [1, 2] and merged_segs[1]["pages"] == [2, 3], "Cross-page provenance incorrect")
        return {"filtered_artifacts": len(seg_doc["filtered_artifacts"]), "merged_segments": len(merged_segs)}


def test_04_bilingual_mixed_input() -> dict[str, Any]:
    """Test Chinese-English mixed scientific text with inline code and proper nouns."""
    mixed_text = (
        "## 实验配置 (Experimental Setup)\n\n"
        "在预处理阶段，我们调用 `normalize_tensor` 对输入特征进行归一化，while preserving the attention mask "
        "in Transformer layers with learning rate $3 \\times 10^{-4}$ and batch size 64 [7]."
    )
    with tempfile.TemporaryDirectory() as tmp:
        fpath = Path(tmp) / "mixed.md"
        write_text_utf8(fpath, mixed_text)
        seg_doc = segment_document(extract_document(fpath))
        para = seg_doc["segments"][1]
        _assert(para["language_profile"]["mixed"] is True, f"Failed to detect mixed language: {para['language_profile']}")
        _assert("[MIXED_LANGUAGE_KEEP]" in para["flags"], f"Expected [MIXED_LANGUAGE_KEEP] flag: {para['flags']}")

        translations = {
            seg_doc["segments"][0]["seg_id"]: "## 实验配置（Experimental Setup）",
            para["seg_id"]: "在预处理阶段，我们调用 `normalize_tensor` 对输入特征进行归一化，同时在 Transformer 层中保留注意力掩码，学习率为 $3 \\times 10^{-4}$，批大小为 64 [7]。",
        }
        align = align_translations(seg_doc, translations)
        qa = run_qa_audit(align)
        _assert(qa["overall_verdict"] == "PASS", f"Expected PASS on mixed input: {qa['issues']}")
        return {"detected_mixed": para["language_profile"]["mixed"], "verdict": qa["overall_verdict"]}


def test_05_ablation_baseline_failures_vs_skill_repair() -> dict[str, Any]:
    """Local deterministic ablation comparing an unverified baseline draft vs. Skill-audited & repaired output."""
    paper = (
        "# Graph Neural Network Predictions of Solid-State Electrolytes\n\n"
        "Abstract: We train a graph neural network (GNN) to screen solid-state electrolytes [1, 2]. "
        "However, the activation barrier did not significantly decrease ($p = 0.34$) unless lattice strain was at least 2.5%. "
        "These findings may suggest a secondary migration channel for Li and Na ions, respectively.\n\n"
        "## Conclusion\n\n"
        "In summary, the graph neural network achieved 94.6% accuracy across 1200 compounds with error $0.08 \\pm 0.01$ eV [3].\n\n"
        "Fig. 1: Predicted ionic conductivity of solid-state electrolytes versus experimental values at 300 K."
    )
    with tempfile.TemporaryDirectory() as tmp:
        fpath = Path(tmp) / "ablation.md"
        write_text_utf8(fpath, paper)
        seg_doc = segment_document(extract_document(fpath))
        glossary = merge_glossaries(
            seg_doc["segments"],
            user_glossary=[
                {
                    "source_term": "graph neural network",
                    "acronym": "GNN",
                    "target_term": "图神经网络",
                    "forbidden_variants": ["图形神经网"],
                    "status": "locked",
                },
                {
                    "source_term": "solid-state electrolyte",
                    "target_term": "固态电解质",
                    "forbidden_variants": ["固体电解液"],
                    "status": "locked",
                },
            ],
        )
        segs = seg_doc["segments"]
        # Simulated unverified baseline draft with classic errors:
        # - Title uses forbidden variant 图形神经网 & 固体电解液
        # - Abstract drops negation ("显著降低"), drops "unless"/"at least"/"respectively", inflates hedging to "绝对证明", drops [1, 2]
        # - Conclusion drifts GNN to "网络模型", mutates 94.6% -> 96.4% and drops [3]
        # - Caption omits "固态电解质" and drops 300 K
        baseline_trans = {
            segs[0]["seg_id"]: "# 图形神经网对固体电解液的预测",
            segs[1]["seg_id"]: "摘要：我们训练了图神经网络（GNN）筛选固态电解质。活化势垒显著降低（$p = 0.34$），当晶格应变为 2.5%。这些结果绝对证明了锂和钠离子的次级迁移通道。",
            segs[2]["seg_id"]: "## 结论",
            segs[3]["seg_id"]: "总之，该网络模型在 1200 种化合物上达到了 96.4% 准确率，误差为 $0.08 \\pm 0.01$ eV。",
            segs[4]["seg_id"]: "图 1：预测离子电导率与实验值对比。",
        }
        base_align = align_translations(seg_doc, baseline_trans, glossary)
        base_qa = run_qa_audit(base_align, glossary)
        base_codes = sorted({i["code"] for i in base_qa["issues"]})
        _assert(base_qa["overall_verdict"] == "FAIL_CRITICAL", f"Baseline should fail critically: {base_qa}")
        for expected_code in (
            "GLOSSARY_FORBIDDEN_VARIANT",
            "GLOSSARY_TERM_DRIFT",
            "NEGATION_CUE_MISSING",
            "QUALIFIER_MISSING_CONDITIONAL_UNLESS",
            "QUALIFIER_MISSING_BOUND_AT_LEAST",
            "QUALIFIER_MISSING_ORDERING_RESPECTIVELY",
            "EPISTEMIC_OVERCLAIM",
            "CITATION_MISSING_OR_ALTERED",
            "NUMERIC_MISMATCH",
        ):
            _assert(expected_code in base_codes, f"Expected QA to catch {expected_code}, got {base_codes}")

        # Skill-repaired translation fixing every item on the checklist
        repaired_trans = {
            segs[0]["seg_id"]: "# 图神经网络对固态电解质的预测",
            segs[1]["seg_id"]: (
                "摘要：我们训练了一种图神经网络（GNN）用于筛选固态电解质 [1, 2]。"
                "然而，除非晶格应变达到至少 2.5%，否则活化势垒并未显著降低（$p = 0.34$）。"
                "这些发现可能提示锂离子和钠离子分别存在次级迁移通道。"
            ),
            segs[2]["seg_id"]: "## 结论",
            segs[3]["seg_id"]: "总之，该图神经网络在 1200 种化合物上达到了 94.6% 的准确率，误差为 $0.08 \\pm 0.01$ eV [3]。",
            segs[4]["seg_id"]: "图 1：300 K 下固态电解质预测离子电导率与实验值的对比。",
        }
        rep_align = align_translations(seg_doc, repaired_trans, glossary)
        rep_qa = run_qa_audit(rep_align, glossary)
        _assert(rep_qa["overall_verdict"] == "PASS", f"Repaired output should PASS, got {rep_qa['issues']}")
        return {
            "baseline_verdict": base_qa["overall_verdict"],
            "baseline_issues": base_qa["total_issues"],
            "baseline_metrics": base_qa["metrics"],
            "repaired_verdict": rep_qa["overall_verdict"],
            "repaired_issues": rep_qa["total_issues"],
            "repaired_metrics": rep_qa["metrics"],
        }


def test_06_malformed_truncated_unreadable_and_honesty_guard() -> dict[str, Any]:
    """Test corrupted bytes/CID artifacts, unreadable scanned page, leaked masks, and dishonest status guard."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        corrupted = tmp_path / "corrupted.txt"
        write_text_utf8(corrupted, "The spectra show peak (cid:42) at 520 nm with \ufffd truncated tail.")
        seg_doc = segment_document(extract_document(corrupted))
        _assert("[SOURCE_TRUNCATED]" in seg_doc["segments"][0]["flags"], "Failed to flag corrupted CID/U+FFFD text")

        # Inject a simulated unreadable scanned page into a document
        fake_doc = {
            "path": "scan.pdf",
            "format": "pdf",
            "extraction_method": "pymupdf",
            "pages": [
                {"page": 1, "text": "Readable introduction paragraph with 5.0 mM buffer.", "ocr_used": False, "unreadable": False},
                {"page": 2, "text": "", "ocr_used": False, "unreadable": True},
            ],
            "ocr_pages": [],
            "unreadable_pages": [2],
            "warnings": ["Page 2 lacks readable text layer."],
        }
        scan_seg = segment_document(fake_doc)
        s0 = scan_seg["segments"][0]["seg_id"]
        align = align_translations(scan_seg, {s0: "包含 5.0 mM 缓冲液的可读引言段落。"})
        qa = run_qa_audit(align)
        res = build_result_json("SCAN_CASE", align, {"entries": [], "locked_count": 0}, qa, [], {})
        _assert(res["status"] == "partial", f"Unreadable page must yield status='partial', got {res['status']}")

        # Verify validator rejects dishonest status='success' when CRITICAL > 0 and rejects leaked mask tokens
        dishonest = dict(res)
        dishonest["status"] = "success"
        dishonest["summary"] = dict(res["summary"])
        dishonest["summary"]["qa_issue_counts"] = {"CRITICAL": 1, "MAJOR": 0, "MINOR": 0}
        dishonest["aligned_segments"] = [{"seg_id": "SEG_0001", "in_scope": True, "pages": [1], "source_text": "x", "target_text": "Leaked ⟦EQ_001⟧ TODO"}]
        bad_res_path = tmp_path / "bad_result.json"
        write_json_utf8(bad_res_path, dishonest)
        val = validate_result(bad_res_path)
        _assert(val["valid"] is False and len(val["errors"]) >= 3, f"Validator failed to catch dishonest/leaked payload: {val}")
        return {"corrupted_flagged": True, "scan_status": res["status"], "validator_caught_errors": len(val["errors"])}


def test_07_empty_and_missing_inputs() -> dict[str, Any]:
    """Verify graceful non-fabricating handling of empty and missing inputs."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        empty_file = tmp_path / "empty.md"
        write_text_utf8(empty_file, "   \n\n  ")
        empty_seg = segment_document(extract_document(empty_file))
        _assert(empty_seg["segments_in_scope"] == 0, "Empty file should yield 0 segments")
        align = align_translations(empty_seg, {})
        qa = run_qa_audit(align)
        res = build_result_json("EMPTY_CASE", align, {"entries": [], "locked_count": 0}, qa, [], {})
        _assert(res["status"] == "cannot_determine", f"Empty input should yield cannot_determine, got {res['status']}")
        rpath = tmp_path / "empty_result.json"
        write_json_utf8(rpath, res)
        val = validate_result(rpath)
        _assert(val["valid"] is True, f"Empty cannot_determine result should still be contract-valid: {val}")

        missing_doc = extract_document(tmp_path / "does_not_exist.pdf")
        _assert(missing_doc["format"] == "missing" and missing_doc["warnings"], "Missing file warning not recorded")
        return {"empty_status": res["status"], "missing_handled": True}


def test_08_dynamic_case_json_output_contract() -> dict[str, Any]:
    """Verify inspect_case + dynamic output_contract required fields & required files validation."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir = tmp_path / "input"
        out_dir = tmp_path / "output"
        in_dir.mkdir()
        out_dir.mkdir()

        case_payload = {
            "case_id": "HARBOR_SYNTH_08",
            "output_contract": {
                "required": ["case_id", "status", "aligned_segments", "translation_summary_zh"],
                "required_files": ["bilingual.md", "review_checklist.md"],
            },
            "glossary": {"electrocatalyst": "电催化剂"},
        }
        write_json_utf8(in_dir / "case.json", case_payload)
        write_text_utf8(in_dir / "task.md", "Translate the attached excerpt.")
        write_text_utf8(in_dir / "paper.md", "The electrocatalyst exhibits 92% Faradaic efficiency at -0.8 V.")

        insp = inspect_case(in_dir)
        _assert(insp["case_id"] == "HARBOR_SYNTH_08", f"case_id mismatch: {insp}")
        _assert(len(insp["case_glossary"]) == 1 and insp["case_glossary"][0]["target_term"] == "电催化剂", "case glossary not extracted")

        seg_doc = segment_document(extract_document(in_dir / "paper.md"))
        gloss = merge_glossaries(seg_doc["segments"], case_glossary=insp["case_glossary"])
        sid = seg_doc["segments"][0]["seg_id"]
        align = align_translations(seg_doc, {sid: "该电催化剂在 -0.8 V 下表现出 92% 的法拉第效率。"}, gloss)
        qa = run_qa_audit(align, gloss)

        # Missing custom field 'translation_summary_zh' & missing required_files should fail validation
        res_incomplete = build_result_json("HARBOR_SYNTH_08", align, gloss, qa, [], {})
        rpath = out_dir / "result.json"
        write_json_utf8(rpath, res_incomplete)
        v_fail = validate_result(rpath, case_json_path=in_dir / "case.json", output_dir=out_dir)
        _assert(v_fail["valid"] is False, "Validator should fail when custom output_contract field/files are missing")

        # Provide custom field & required files -> should pass
        write_text_utf8(out_dir / "bilingual.md", render_bilingual_markdown(align, gloss, qa))
        write_text_utf8(out_dir / "review_checklist.md", render_review_checklist(qa, align))
        res_complete = build_result_json(
            "HARBOR_SYNTH_08",
            align,
            gloss,
            qa,
            [],
            {"bilingual_markdown": str(out_dir / "bilingual.md")},
            extra_contract_fields={"translation_summary_zh": "已完成 1/1 段翻译与术语校验。"},
        )
        write_json_utf8(rpath, res_complete)
        v_ok = validate_result(rpath, case_json_path=in_dir / "case.json", output_dir=out_dir)
        _assert(v_ok["valid"] is True, f"Expected valid contract after fulfilling custom fields: {v_ok}")
        return {"fail_errors_before_fix": len(v_fail["errors"]), "valid_after_fix": v_ok["valid"]}


def test_09_package_hygiene() -> dict[str, Any]:
    """Verify UTF-8 text-only hygiene, size/file limits, no __pycache__, SKILL.md frontmatter, SUBMISSION.md sections."""
    forbidden_exts = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".docx", ".pptx", ".xlsx", ".zip", ".tar", ".gz", ".pyc", ".pyo", ".exe", ".dll", ".so"}
    files = sorted(p for p in SKILL_ROOT.rglob("*") if p.is_file())
    _assert(len(files) <= 45, f"Too many files: {len(files)} > 45")

    total_bytes = 0
    for p in files:
        rel = str(p.relative_to(SKILL_ROOT)).replace("\\", "/")
        _assert("__pycache__" not in p.parts, f"Found __pycache__ artifact: {rel}")
        _assert(not p.is_symlink(), f"Symlink forbidden: {rel}")
        _assert(p.suffix.lower() not in forbidden_exts, f"Binary/forbidden file extension: {rel}")
        sz = p.stat().st_size
        _assert(sz < 500 * 1024, f"File exceeds 500 KB: {rel} ({sz} bytes)")
        total_bytes += sz
        # Must decode cleanly as UTF-8
        p.read_text(encoding="utf-8")

    _assert(total_bytes < 1_800_000, f"Package exceeds 1.8 MB: {total_bytes} bytes")

    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    _assert(skill_md.startswith("---\n"), "SKILL.md missing YAML frontmatter start")
    fm_end = skill_md.find("\n---\n", 4)
    _assert(fm_end != -1, "SKILL.md missing YAML frontmatter end")
    fm = skill_md[4:fm_end]
    _assert("name:" in fm and "description:" in fm, "SKILL.md frontmatter missing name or description")

    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("好任务", "好作品", "好效果"):
        _assert(heading in sub_md, f"SUBMISSION.md missing required section: {heading}")

    return {"file_count": len(files), "total_bytes": total_bytes, "max_file_bytes": max(p.stat().st_size for p in files)}


def test_10_table_and_caption_fidelity() -> dict[str, Any]:
    """Verify Markdown table preservation, numeric/unit auditing inside table cells, and caption alignment."""
    table_doc = (
        "Table 1: Benchmark accuracy and inference latency across baseline and proposed models.\n\n"
        "| Model | Accuracy (%) | Latency (ms) | Parameters (M) |\n"
        "|---|---|---|---|\n"
        "| Baseline | 87.4 | 18.2 | 110 |\n"
        "| Ours | 93.8 | 12.5 | 112 |"
    )
    with tempfile.TemporaryDirectory() as tmp:
        fpath = Path(tmp) / "table_paper.md"
        write_text_utf8(fpath, table_doc)
        seg_doc = segment_document(extract_document(fpath))
        _assert(len(seg_doc["segments"]) == 2, f"Expected 2 segments (caption + table), got {len(seg_doc['segments'])}")
        _assert(seg_doc["segments"][0]["block_type"] == "table_caption", "First block should be table_caption")
        _assert(seg_doc["segments"][1]["block_type"] == "table", "Second block should be table")

        s0, s1 = seg_doc["segments"][0]["seg_id"], seg_doc["segments"][1]["seg_id"]
        good_trans = {
            s0: "表 1：基线模型与本文模型在基准测试中的准确率与推理延迟对比。",
            s1: (
                "| 模型 | 准确率 (%) | 延迟 (ms) | 参数量 (M) |\n"
                "|---|---|---|---|\n"
                "| Baseline | 87.4 | 18.2 | 110 |\n"
                "| 本文方法 | 93.8 | 12.5 | 112 |"
            ),
        }
        good_qa = run_qa_audit(align_translations(seg_doc, good_trans))
        _assert(good_qa["overall_verdict"] == "PASS", f"Expected PASS on faithful table translation: {good_qa['issues']}")

        # Mutate one cell (93.8 -> 98.3) and verify QA catches it
        bad_trans = dict(good_trans)
        bad_trans[s1] = bad_trans[s1].replace("93.8", "98.3")
        bad_qa = run_qa_audit(align_translations(seg_doc, bad_trans))
        codes = {i["code"] for i in bad_qa["issues"]}
        _assert("NUMERIC_MISMATCH" in codes, f"Expected NUMERIC_MISMATCH on mutated table cell, got {codes}")
        return {"table_segments": len(seg_doc["segments"]), "good_verdict": good_qa["overall_verdict"], "mutated_caught": sorted(codes)}


def main() -> int:
    tests = [
        ("test_01_normal_end_to_end_cli", test_01_normal_end_to_end_cli),
        ("test_02_formula_heavy_masking_and_mutation_detection", test_02_formula_heavy_masking_and_mutation_detection),
        ("test_03_cross_page_stitching_and_header_filtering", test_03_cross_page_stitching_and_header_filtering),
        ("test_04_bilingual_mixed_input", test_04_bilingual_mixed_input),
        ("test_05_ablation_baseline_failures_vs_skill_repair", test_05_ablation_baseline_failures_vs_skill_repair),
        ("test_06_malformed_truncated_unreadable_and_honesty_guard", test_06_malformed_truncated_unreadable_and_honesty_guard),
        ("test_07_empty_and_missing_inputs", test_07_empty_and_missing_inputs),
        ("test_08_dynamic_case_json_output_contract", test_08_dynamic_case_json_output_contract),
        ("test_09_package_hygiene", test_09_package_hygiene),
        ("test_10_table_and_caption_fidelity", test_10_table_and_caption_fidelity),
    ]
    results: dict[str, Any] = {}
    passed = 0
    failed = 0
    for name, fn in tests:
        try:
            detail = fn()
            results[name] = {"status": "PASS", "detail": detail}
            passed += 1
        except Exception as exc:
            results[name] = {"status": "FAIL", "error": repr(exc)}
            failed += 1
    summary = {"passed": passed, "failed": failed, "total": len(tests), "results": results}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
