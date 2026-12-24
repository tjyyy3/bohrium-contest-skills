#!/usr/bin/env python3
"""Comprehensive offline self-test suite for reference-citation-management Skill.

Generates all format fixtures (including .bib, .ris, .enw, .docx, .tex) dynamically
inside tempfile.TemporaryDirectory() so the Skill package stays strictly within the
Harbor preflight extension whitelist.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import List, Tuple

TESTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = TESTS_DIR.parent
PIPELINE_SCRIPT = SKILL_ROOT / "scripts" / "run_citation_pipeline.py"
VALIDATOR_SCRIPT = SKILL_ROOT / "scripts" / "validate_output.py"

ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
EXPECTED_GITHUB_URL = "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/product-arena-03-429cc14d"


def run_cli(script: Path, args: List[str]) -> Tuple[int, str, str]:
    cmd = [sys.executable, "-B", "-X", "utf8", str(script)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    return proc.returncode, proc.stdout, proc.stderr


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def build_minimal_docx(path: Path, paragraphs: List[str], footnote_text: str = "") -> None:
    doc_body = "".join(
        f"<w:p><w:r><w:t>{p.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')}</w:t></w:r></w:p>"
        for p in paragraphs
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{doc_body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
        if footnote_text:
            fn_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:footnote w:id="1"><w:p><w:r><w:t>'
                f"{footnote_text}"
                "</w:t></w:r></w:p></w:footnote></w:footnotes>"
            )
            zf.writestr("word/footnotes.xml", fn_xml.encode("utf-8"))


def test_1_full_six_action_gbt_numeric() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()

        (inp / "case.json").write_text(json.dumps({
            "case_id": "test_full_gbt_01",
            "target_style": "GB/T 7714-2015",
            "citation_mode": "numeric",
            "output_contract": {
                "required_fields": [
                    "case_id", "status", "revised_manuscript_path", "reference_list",
                    "dedup_merges", "renumbering_map", "claim_audit", "ghost_citations",
                    "orphan_references", "sources", "uncertainty", "change_records",
                ]
            },
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        (inp / "manuscript.md").write_text(
            "# 1 引言\n\n"
            "先前研究表明，图神经网络在分子毒性预测任务中显著提高了收敛精度 [3]。\n"
            "另一项多尺度注意力框架在基准测试集上将预测误差降低了 18.5% [CITATION NEEDED]。\n"
            "相比之下，随机森林基线模型显著降低了预测准确率 [4]。\n"
            "此外，有一处未入库的引用需要核查 [99]。\n\n"
            "**Figure 1:** 不同模型在标准分子毒性基准数据集上的对比结果 [1, 3]。\n\n"
            "## Appendix A\n\n"
            "附录补充了催化反应速率常数与双语对比实验 [5]。\n\n"
            "## 参考文献\n\n"
            "[1] ZHANG W, LI H. Graph neural networks for molecular toxicity prediction[EB/OL]. arXiv:2305.01234, 2023.\n"
            "[3] ZHANG W, LI H. Graph neural networks for molecular toxicity prediction[J]. Journal of Chemical Information, 2024, 64(2): 100-112. DOI: 10.1021/acs.jcim.0001234.\n"
            "[4] CHEN Y, ZHOU M. Random forest baselines for toxicity screening[J]. Computational Biology Letters, 2022, 11(1): 12-20. DOI: 10.0000/fake-doi-test.\n"
            "[5] 王强, 赵敏. 催化反应速率常数的多尺度计算研究[J]. 化学学报, 2023, 81(4): 310-320.\n",
            encoding="utf-8",
        )

        (inp / "library.bib").write_text(
            "@article{wang2024multiscale,\n"
            "  author = {Wang, Ming and Liu, Fang},\n"
            "  title = {Multiscale attention framework for reducing molecular benchmark error},\n"
            "  journal = {Nature Computational Science},\n"
            "  year = {2024},\n"
            "  volume = {4},\n"
            "  doi = {10.1038/s43588-024-00010-1},\n"
            "  abstract = {Our multiscale attention framework reduces prediction error by 18.5% on benchmark datasets.}\n"
            "}\n\n"
            "@article{wang2023catalysis_en,\n"
            "  author = {Wang, Qiang and Zhao, Min},\n"
            "  title = {Multiscale computational study of catalytic reaction rate constants},\n"
            "  title_zh = {催化反应速率常数的多尺度计算研究},\n"
            "  journal = {Acta Chimica Sinica},\n"
            "  year = {2023},\n"
            "  volume = {81},\n"
            "  number = {4},\n"
            "  pages = {310-320},\n"
            "  doi = {10.6023/A23010001},\n"
            "  abstract = {Catalytic reaction rate constants were computed across multiscale regimes.}\n"
            "}\n\n"
            "@article{chen2022rf_abs,\n"
            "  author = {Chen, Y and Zhou, M},\n"
            "  title = {Random forest baselines for toxicity screening},\n"
            "  journal = {Computational Biology Letters},\n"
            "  year = {2022},\n"
            "  volume = {11},\n"
            "  number = {1},\n"
            "  pages = {12-20},\n"
            "  abstract = {Random forest baselines significantly improved prediction accuracy across toxicity screening tasks.}\n"
            "}\n\n"
            "@article{orphan2021unused,\n"
            "  author = {Miller, Alice},\n"
            "  title = {Unrelated astronomy catalog for pulsar timing},\n"
            "  journal = {Astrophysical Journal},\n"
            "  year = {2021},\n"
            "  volume = {900},\n"
            "  pages = {1-15},\n"
            "  doi = {10.3847/1538-4357/ab1234}\n"
            "}\n",
            encoding="utf-8",
        )

        # Attached local source text for cross-verification
        sources_dir = inp / "sources"
        sources_dir.mkdir()
        (sources_dir / "zhang2024_source.txt").write_text(
            "Graph neural networks for molecular toxicity prediction\n"
            "DOI: 10.1021/acs.jcim.0001234\n"
            "Abstract: Graph neural networks significantly improve convergence accuracy in molecular toxicity prediction.\n",
            encoding="utf-8",
        )

        rc, _, stderr = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out)])
        assert_true(rc == 0, f"Pipeline failed: {stderr}")
        rc_v, v_out, v_err = run_cli(VALIDATOR_SCRIPT, ["--input-dir", str(inp), "--output-dir", str(out)])
        assert_true(rc_v == 0, f"Validator failed: {v_out} {v_err}")

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(res["case_id"] == "test_full_gbt_01", "case_id mismatch")
        assert_true(res["status"] == "partial", f"Expected partial status with ghost/malformed DOI, got {res['status']}")
        assert_true(len(res["dedup_merges"]) >= 3, f"Expected >=3 dedup merges (preprint, bilingual, rf abstract), got {len(res['dedup_merges'])}")
        assert_true(any(m["preprint_superseded"] for m in res["dedup_merges"]), "Preprint superseded flag missing")
        assert_true(len(res["ghost_citations"]) == 1 and res["ghost_citations"][0]["token"] == "[99]", "Ghost citation [99] not caught")
        assert_true(len(res["orphan_references"]) == 1 and "pulsar" in res["orphan_references"][0]["title"].lower(), "Orphan reference not caught")
        assert_true(len(res["insertion_actions"]) >= 1, "Placeholder [CITATION NEEDED] was not grounded")
        assert_true(res["audit_summary"]["malformed_doi_count"] >= 1, "Suspicious DOI 10.0000/... not flagged")
        assert_true(res["audit_summary"]["missing_field_record_count"] >= 1, "Missing pages field not flagged")
        assert_true(any(ca["verdict"] == "potential_mismatch" for ca in res["claim_audit"]), "Polarity conflict on RF baseline not flagged")
        assert_true({"main_body", "caption", "appendix"}.issubset(set(res["audit_summary"]["zones_covered"])), "Missing manuscript zone coverage")

        rev_ms = (out / "revised_manuscript.md").read_text(encoding="utf-8")
        # Caption [1, 3] must collapse to [1] after preprint-published merge!
        assert_true("**Figure 1:** 不同模型在标准分子毒性基准数据集上的对比结果 [1]。" in rev_ms, f"Caption sync failed:\n{rev_ms}")
        # Reference list must be contiguous 1..4
        nums = [r["number"] for r in res["reference_list"]]
        assert_true(nums == list(range(1, len(nums) + 1)), f"Non-contiguous numbering: {nums}")


def test_2_multiformat_and_apa7_disambiguation() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()

        (inp / "case.json").write_text(json.dumps({
            "case_id": "test_apa_multiformat_02",
            "target_style": "APA 7",
            "citation_mode": "author_year",
        }), encoding="utf-8")

        (inp / "paper.md").write_text(
            "# Results\n\n"
            "Recent catalysis benchmarks show strong selectivity (Lin, 2023).\n"
            "A companion study on electrocatalysis stability confirms long lifetime [@lin2023b].\n"
            "RIS imported thermal analysis also agrees [@keller2022].\n"
            "EndNote battery modeling supports the mechanism [@park2021].\n",
            encoding="utf-8",
        )

        (inp / "refs.bib").write_text(
            "@article{lin2023a,\n"
            "  author = {Lin, Tao},\n"
            "  title = {Selectivity benchmarks in heterogeneous catalysis},\n"
            "  journal = {Journal of Catalysis},\n"
            "  year = {2023},\n"
            "  volume = {418},\n"
            "  pages = {10-22},\n"
            "  doi = {10.1016/j.jcat.2023.01.001}\n"
            "}\n\n"
            "@article{lin2023b,\n"
            "  author = {Lin, Tao},\n"
            "  title = {Long-lifetime electrocatalysis membrane stability},\n"
            "  journal = {ACS Catalysis},\n"
            "  year = {2023},\n"
            "  volume = {13},\n"
            "  pages = {500-515},\n"
            "  doi = {10.1021/acscatal.2023.0002}\n"
            "}\n",
            encoding="utf-8",
        )

        (inp / "export.ris").write_text(
            "TY  - JOUR\n"
            "ID  - keller2022\n"
            "AU  - Keller, Anna\n"
            "AU  - Novak, Peter\n"
            "TI  - Thermal stability analysis of oxide catalysts\n"
            "JF  - Energy & Environmental Science\n"
            "PY  - 2022\n"
            "VL  - 15\n"
            "SP  - 88\n"
            "EP  - 102\n"
            "DO  - 10.1039/D2EE00001A\n"
            "ER  -\n",
            encoding="utf-8",
        )

        (inp / "endnote.enw").write_text(
            "%0 Journal Article\n"
            "%F park2021\n"
            "%A Park, Jihoon\n"
            "%T Battery electrolyte degradation modeling\n"
            "%J Nature Energy\n"
            "%D 2021\n"
            "%V 6\n"
            "%P 210-221\n"
            "%R 10.1038/s41560-021-00001-1\n",
            encoding="utf-8",
        )

        (inp / "cnki_export.txt").write_text(
            "RT Journal Article\n"
            "A1 张伟; 李明\n"
            "T1 固态电池界面阻抗演化机制研究\n"
            "JF 物理化学学报\n"
            "YR 2024\n"
            "VO 40\n"
            "IS 3\n"
            "OP 1-12\n",
            encoding="utf-8",
        )

        rc, _, err = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out)])
        assert_true(rc == 0, f"Pipeline failed: {err}")
        rc_v, v_out, _ = run_cli(VALIDATOR_SCRIPT, ["--input-dir", str(inp), "--output-dir", str(out)])
        assert_true(rc_v == 0, f"Validator failed: {v_out}")

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(res["audit_summary"]["raw_record_count"] == 5, f"Expected 5 parsed records across 4 formats, got {res['audit_summary']['raw_record_count']}")
        suffixes = sorted(r["year_suffix"] for r in res["reference_list"] if r["canonical_id"].startswith("lin2023"))
        assert_true(suffixes == ["a", "b"], f"Expected APA 7 year disambiguation ['a', 'b'], got {suffixes}")
        rev_ms = (out / "revised_manuscript.md").read_text(encoding="utf-8")
        assert_true("(Lin, 2023a)" in rev_ms and "(Lin, 2023b)" in rev_ms, f"Disambiguated markers missing in manuscript:\n{rev_ms}")
        assert_true("Keller & Novak, 2022" in rev_ms, "Two-author APA '&' formatting missing")


def test_3_anti_false_merge_and_ambiguous_queue() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()

        (inp / "case.json").write_text(json.dumps({"case_id": "test_antimerge_03"}), encoding="utf-8")
        (inp / "refs.bib").write_text(
            "@article{zhang2024a,\n"
            "  author = {Zhang, Wei and Li, Hao},\n"
            "  title = {Protein folding dynamics under extreme salinity},\n"
            "  journal = {Biophysical Journal},\n"
            "  year = {2024},\n"
            "  volume = {123},\n"
            "  pages = {10-20},\n"
            "  doi = {10.1016/j.bpj.2024.01.001}\n"
            "}\n\n"
            "@article{zhang2024b,\n"
            "  author = {Zhang, Wei and Li, Hao},\n"
            "  title = {Quantum dot photoluminescence in microfluidic arrays},\n"
            "  journal = {Nano Letters},\n"
            "  year = {2024},\n"
            "  volume = {24},\n"
            "  pages = {300-310},\n"
            "  doi = {10.1021/acs.nanolett.2024.0009}\n"
            "}\n\n"
            "@article{doe2023v1,\n"
            "  author = {Doe, Jane and Smith, Bob},\n"
            "  title = {Adaptive sparse transformers for clinical imaging segmentation},\n"
            "  journal = {Medical Image Analysis},\n"
            "  year = {2023}\n"
            "}\n\n"
            "@article{doe2023v2,\n"
            "  author = {Doe, Jane and Smith, Bob},\n"
            "  title = {Adaptive sparse transformers for clinical segmentation tasks},\n"
            "  journal = {Medical Image Analysis},\n"
            "  year = {2023}\n"
            "}\n",
            encoding="utf-8",
        )

        rc, _, err = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out)])
        assert_true(rc == 0, f"Pipeline failed: {err}")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(res["audit_summary"]["canonical_record_count"] == 4, f"Expected 4 separate records (no false merges), got {res['audit_summary']['canonical_record_count']}")
        assert_true(len(res["anti_false_merge_preserved"]) >= 1, "Anti-false-merge guard did not log protected pair")
        assert_true(len(res["ambiguous_dedup_pairs"]) == 1, f"Expected 1 ambiguous pair for review, got {len(res['ambiguous_dedup_pairs'])}")


def test_4_dynamic_output_contract() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # Schema A: JSON Schema properties + required + custom field filled via overrides
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()
        work.mkdir()

        (inp / "case.json").write_text(json.dumps({
            "case_id": "test_contract_04",
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "edited_manuscript", "formatted_references", "custom_editorial_note"],
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string"},
                    "edited_manuscript": {"type": "string"},
                    "formatted_references": {"type": "string"},
                    "custom_editorial_note": {"type": "string"},
                },
            },
        }), encoding="utf-8")
        (inp / "draft.md").write_text("Thermodynamic scaling holds across regimes [1].\n\n## References\n\n[1] Smith J. Scaling laws[J]. Physics Today, 2023, 76(1): 10-15.\n", encoding="utf-8")
        (work / "overrides.json").write_text(json.dumps({
            "extra_output_fields": {"custom_editorial_note": "Verified against journal house style."}
        }), encoding="utf-8")

        rc, _, err = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out)])
        assert_true(rc == 0, f"Pipeline failed: {err}")
        rc_v, v_out, _ = run_cli(VALIDATOR_SCRIPT, ["--input-dir", str(inp), "--output-dir", str(out)])
        assert_true(rc_v == 0, f"Validator failed on dynamic contract: {v_out}")

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(res["custom_editorial_note"] == "Verified against journal house style.", "Custom contract field not populated from overrides")

        # Negative test: corrupt result.json by removing required contract field -> validator MUST fail!
        del res["custom_editorial_note"]
        (out / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        rc_fail, _, _ = run_cli(VALIDATOR_SCRIPT, ["--input-dir", str(inp), "--output-dir", str(out)])
        assert_true(rc_fail != 0, "Validator failed to reject missing dynamic output_contract field")


def test_5_latex_docx_corrupted_and_empty() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        # 5a: LaTeX manuscript + \cite + \bibitem + preprint dedup
        inp1, work1, out1 = root / "in_tex", root / "w_tex", root / "o_tex"
        inp1.mkdir()
        (inp1 / "case.json").write_text(json.dumps({"case_id": "test_latex_05a", "target_style": "IEEE"}), encoding="utf-8")
        (inp1 / "paper.tex").write_text(
            "\\section{Introduction}\n"
            "Quantum error mitigation reduces bias \\cite{kim2023pre,lee2024}.\n"
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{kim2023pre} J. Kim, \"Quantum error mitigation,\" arXiv:2301.00001, 2023.\n"
            "\\bibitem{lee2024} S. Lee, \"Surface code thresholds,\" IEEE Trans. Quantum Eng., vol. 5, pp. 1-9, 2024.\n"
            "\\end{thebibliography}\n",
            encoding="utf-8",
        )
        (inp1 / "published.bib").write_text(
            "@article{kim2024pub,\n"
            "  author = {Kim, J.},\n"
            "  title = {Quantum error mitigation},\n"
            "  journal = {Nature Physics},\n"
            "  year = {2024},\n"
            "  volume = {20},\n"
            "  pages = {50-58},\n"
            "  doi = {10.1038/s41567-024-00001-x}\n"
            "}\n",
            encoding="utf-8",
        )
        rc, _, err = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp1), "--work-dir", str(work1), "--output-dir", str(out1)])
        assert_true(rc == 0, f"LaTeX pipeline failed: {err}")
        tex_out = (out1 / "revised_manuscript.tex").read_text(encoding="utf-8")
        assert_true("\\cite{kim2024pub,lee2024}" in tex_out, f"LaTeX citekey not canonicalized:\n{tex_out}")

        # 5b: Dynamically created DOCX + corrupted .bib
        inp2, work2, out2 = root / "in_docx", root / "w_docx", root / "o_docx"
        inp2.mkdir()
        (inp2 / "case.json").write_text(json.dumps({"case_id": "test_docx_05b"}), encoding="utf-8")
        build_minimal_docx(
            inp2 / "manuscript.docx",
            [
                "Introduction",
                "Electrochemical impedance measurements agree with prior models [1].",
                "References",
                "[1] Brown A. Impedance modeling[J]. Electrochimica Acta, 2023, 440: 141700.",
            ],
            footnote_text="Supplementary measurement note.",
        )
        (inp2 / "broken.bib").write_text("@article{broken_entry, author = {Unclosed brace\n", encoding="utf-8")
        rc2, _, err2 = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp2), "--work-dir", str(work2), "--output-dir", str(out2)])
        assert_true(rc2 == 0, f"DOCX/corrupted-bib pipeline crashed: {err2}")
        res2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
        assert_true(any(u["code"] == "INPUT_PARSE_WARNING" for u in res2["uncertainty"]), "Malformed bib warning missing")

        # 5c: Completely empty input dir -> honest blocked status
        inp3, work3, out3 = root / "in_empty", root / "w_empty", root / "o_empty"
        inp3.mkdir()
        rc3, _, err3 = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp3), "--work-dir", str(work3), "--output-dir", str(out3)])
        assert_true(rc3 == 0, f"Empty input crashed: {err3}")
        rc3_v, v3_out, _ = run_cli(VALIDATOR_SCRIPT, ["--input-dir", str(inp3), "--output-dir", str(out3)])
        assert_true(rc3_v == 0, f"Validator failed on honest blocked case: {v3_out}")
        res3 = json.loads((out3 / "result.json").read_text(encoding="utf-8"))
        assert_true(res3["status"] == "blocked", f"Expected blocked on empty input, got {res3['status']}")


def test_6_overrides_resync() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()

        (inp / "case.json").write_text(json.dumps({"case_id": "test_overrides_06", "target_style": "GB/T 7714-2015"}), encoding="utf-8")
        (inp / "draft.md").write_text(
            "Sparse transformers accelerate segmentation [1].\n"
            "Clinical validation confirms robustness [2].\n\n"
            "## References\n\n"
            "[1] Doe J. Adaptive sparse transformers for clinical imaging segmentation[J]. Med Image Anal, 2023, 88.\n"
            "[2] Doe J. Adaptive sparse transformers for clinical segmentation tasks[J]. Med Image Anal, 2023, 88.\n",
            encoding="utf-8",
        )

        # Pass 1: borderline pair flagged as ambiguous
        rc1, _, err1 = run_cli(PIPELINE_SCRIPT, ["--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out)])
        assert_true(rc1 == 0, f"Pass 1 failed: {err1}")
        q = json.loads((work / "review_queue.json").read_text(encoding="utf-8"))
        amb = [it for it in q["items"] if it["type"] == "AMBIGUOUS_DEDUP"]
        assert_true(len(amb) == 1, f"Expected 1 ambiguous item in review queue, got {len(amb)}")

        # Pass 2: agent confirms merge + patches verified pages via overrides.json
        (work / "overrides.json").write_text(json.dumps({
            "dedup_decisions": [{"record_ids": amb[0]["record_ids"], "action": "merge", "reason": "Confirmed same paper via PDF check"}],
            "metadata_patches": [{"source_record_id": amb[0]["record_ids"][0], "fields": {"pages": "102850"}}],
        }), encoding="utf-8")

        rc2, _, err2 = run_cli(PIPELINE_SCRIPT, [
            "--input-dir", str(inp), "--work-dir", str(work), "--output-dir", str(out),
            "--overrides", str(work / "overrides.json"),
        ])
        assert_true(rc2 == 0, f"Pass 2 with overrides failed: {err2}")
        rc_v, v_out, _ = run_cli(VALIDATOR_SCRIPT, ["--input-dir", str(inp), "--output-dir", str(out)])
        assert_true(rc_v == 0, f"Validator failed after overrides: {v_out}")

        res2 = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(len(res2["reference_list"]) == 1, f"Expected 1 merged reference after override, got {len(res2['reference_list'])}")
        assert_true("102850" in res2["reference_list"][0]["formatted"], "Patched page number not reflected in formatted entry")
        rev_ms = (out / "revised_manuscript.md").read_text(encoding="utf-8")
        assert_true("confirm" in rev_ms.lower() and "[2]" not in rev_ms, f"Citation [2] was not renumbered to [1]:\n{rev_ms}")


def test_7_package_hygiene_and_preflight() -> None:
    files: List[Path] = []
    total_bytes = 0
    for p in SKILL_ROOT.rglob("*"):
        assert_true(not p.is_symlink(), f"Symlink prohibited: {p}")
        if p.is_dir():
            assert_true(p.name != "__pycache__", f"__pycache__ directory prohibited: {p}")
            continue
        files.append(p)
        sz = p.stat().st_size
        total_bytes += sz
        assert_true(sz <= 500_000, f"File exceeds 500KB limit: {p} ({sz} bytes)")
        assert_true(p.suffix.lower() in ALLOWED_EXTENSIONS, f"Disallowed file extension: {p}")
        raw = p.read_bytes()
        assert_true(b"\x00" not in raw, f"Binary null byte found in {p}")
        raw.decode("utf-8")  # Must be strict UTF-8

    assert_true(len(files) <= 45, f"File count {len(files)} exceeds 45")
    assert_true(total_bytes < 1_800_000, f"Total package size {total_bytes} exceeds 1.8 MB")

    # SKILL.md frontmatter check
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert_true(skill_md.startswith("---\n"), "SKILL.md missing YAML frontmatter start")
    fm_end = skill_md.find("\n---\n", 4)
    assert_true(fm_end != -1, "SKILL.md missing YAML frontmatter end")
    fm = skill_md[4:fm_end]
    assert_true("name:" in fm and "description:" in fm, "SKILL.md frontmatter must declare name and description")

    # SUBMISSION.md exact three sections check
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    h2s = re.findall(r"^##\s+(.+)$", sub_md, re.M)
    assert_true(h2s == ["好任务", "好作品", "好效果"], f"SUBMISSION.md must have exact 3 H2 sections, got {h2s}")

    # GITHUB_URL.txt check
    gh_line1 = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()[0].strip()
    assert_true(gh_line1 == EXPECTED_GITHUB_URL, f"GITHUB_URL.txt line 1 mismatch: {gh_line1}")

    print(f"  [hygiene] files={len(files)}, total_bytes={total_bytes}, extensions={sorted({f.suffix for f in files})}")


def main() -> int:
    tests = [
        ("test_1_full_six_action_gbt_numeric", test_1_full_six_action_gbt_numeric),
        ("test_2_multiformat_and_apa7_disambiguation", test_2_multiformat_and_apa7_disambiguation),
        ("test_3_anti_false_merge_and_ambiguous_queue", test_3_anti_false_merge_and_ambiguous_queue),
        ("test_4_dynamic_output_contract", test_4_dynamic_output_contract),
        ("test_5_latex_docx_corrupted_and_empty", test_5_latex_docx_corrupted_and_empty),
        ("test_6_overrides_resync", test_6_overrides_resync),
        ("test_7_package_hygiene_and_preflight", test_7_package_hygiene_and_preflight),
    ]
    passed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            return 1
    print(f"\nALL {passed}/{len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
