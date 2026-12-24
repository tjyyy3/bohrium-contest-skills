"""Comprehensive offline self-test suite for product-arena-04-4b82ad21 Skill."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from audit_writing import run_four_pillar_audit  # noqa: E402
from common import dump_json, load_json  # noqa: E402
from draft_renderer import render_draft_artifacts  # noqa: E402
from ingest_literature import ingest_case_materials  # noqa: E402
from inspect_case import inspect_case_dir  # noqa: E402
from scaffold_blueprint import build_blueprint  # noqa: E402
from validate_contract import assemble_final_output, validate_output_bundle  # noqa: E402


def _run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "pipeline.py")] + args
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)


def _good_overrides() -> dict:
    return {
        "background_lineage": [
            {
                "step": "lineage_context",
                "statement": "Electrocatalyst screening relies on DFT adsorption descriptors [CITE:hammer2000dft].",
                "ref_ids": ["REF_001"],
                "evidence_type": "cited_fact",
            },
            {
                "step": "concrete_bottleneck",
                "statement": "Cubic DFT scaling and implicit solvation gaps restrict screening throughput [CITE:chen2021dft_solvation].",
                "ref_ids": ["REF_002"],
                "evidence_type": "cited_fact",
            },
            {
                "step": "why_now",
                "statement": "Equivariant ML potentials enable large-scale exploration if OOD defect and electrostatic errors are resolved [CITE:zhang2022mlip_catalyst,liu2024active_mlip].",
                "ref_ids": ["REF_003", "REF_004"],
                "evidence_type": "author_judgment",
            },
        ],
        "related_work_groups": [
            {
                "route_id": "R1",
                "group_name": "DFT First-Principles Screening",
                "comparison_dimensions": ["problem_setting", "method_route", "data_and_eval_protocol"],
                "ref_ids": ["REF_001", "REF_002"],
                "tradeoff_synthesis": "High physical fidelity on ordered slabs at the cost of cubic scaling and continuum solvent approximations.",
                "shared_limitations": "Cubic scaling and omission of explicit interfacial hydrogen-bond fluctuations.",
            },
            {
                "route_id": "R2",
                "group_name": "Equivariant ML Potential",
                "comparison_dimensions": ["problem_setting", "method_route", "data_and_eval_protocol"],
                "ref_ids": ["REF_003", "REF_004"],
                "tradeoff_synthesis": "Orders-of-magnitude faster inference than DFT, trading off OOD defect force accuracy and potential-dependent electrostatics.",
                "shared_limitations": "OOD force degradation >3x on defect sites and lack of explicit long-range electrostatic response.",
            },
        ],
        "gap_derivation_chains": [
            {
                "gap_id": "GAP_1",
                "limitation_type": "uncovered_regime",
                "derived_from_ref_ids": ["REF_002", "REF_003", "REF_004"],
                "evidence_summary": "DFT solvation models omit explicit dynamics [REF_002]; MLIPs degrade >3x on OOD defects [REF_003] and lack potential-dependent electrostatics [REF_004].",
                "gap_statement": "No existing route jointly achieves OOD explicit-solvent defect accuracy and applied-potential electrostatic modeling at high-throughput cost.",
                "addressed_by_our_work": "PE-GNN injects surface-charge conditioning and DUC-AL targets OOD defect environments.",
                "evidence_status": "source_grounded",
            }
        ],
        "contribution_alignment": [
            {
                "contrib_id": "C1",
                "contribution_claim": "Propose PE-GNN integrating surface-charge conditioning into equivariant message passing, reducing OOD force RMSE from 148 meV/A to 54 meV/A.",
                "mapped_method_modules": ["METH_001"],
                "mapped_figures_tables": ["Fig. 1", "Table 1"],
                "mapped_metrics": ["METRIC_001"],
                "scope_boundary": "Validated on Cu-Pd and Cu-Ag interfaces at -0.8 V to 0.0 V vs. RHE.",
                "alignment_status": "aligned",
            },
            {
                "contrib_id": "C2",
                "contribution_claim": "Design DUC-AL combining ensemble variance and coordination coverage to sample defect interfaces efficiently.",
                "mapped_method_modules": ["METH_002"],
                "mapped_figures_tables": ["Fig. 2"],
                "mapped_metrics": [],
                "scope_boundary": "Evaluated on explicit-solvent slab reconstructions.",
                "alignment_status": "aligned",
            },
            {
                "contrib_id": "C3",
                "contribution_claim": "Demonstrate 420x screening speedup over ab initio DFT on Cu-Pd/Cu-Ag electrocatalytic benchmarks.",
                "mapped_method_modules": ["METH_001", "METH_002"],
                "mapped_figures_tables": ["Table 1", "Fig. 2"],
                "mapped_metrics": ["METRIC_001"],
                "scope_boundary": "Extension to oxide-derived catalysts requires additional training frames.",
                "alignment_status": "aligned",
            },
        ],
    }


def _good_draft_zh() -> dict:
    return {
        "sections": {
            "research_background": (
                "电催化双金属合金的理性筛选要求在原子尺度同时刻画显式溶剂界面、高覆盖度缺陷重构与外加电极电势效应。"
                "传统密度泛函理论（DFT）吸附能描述符虽奠定了催化活性预测基础 [CITE:hammer2000dft]，但计算复杂度随原子数呈立方增长，"
                "加之隐式溶剂近似难以反映显式界面氢键涨落 [CITE:chen2021dft_solvation]，导致高通量筛选难以覆盖真实重构构型空间。"
                "尽管等变机器学习原子间势显著压缩了单次能量与力评估耗时 [CITE:zhang2022mlip_catalyst]，"
                "如何在维持高通量优势的同时解决外推缺陷误差与电势响应缺失，成为当前亟待突破的核心瓶颈 [CITE:liu2024active_mlip]。"
            ),
            "related_work": (
                "现有电催化计算筛选工作主要分为**第一性原理DFT路线**与**等变机器学习势（MLIP）路线**，两者在物理完备性与筛选通量间存在显著权衡。\n\n"
                "在第一性原理路线上，Hammer 与 Norskov [CITE:hammer2000dft] 在洁净低覆盖度真空表面上建立了 d 带吸附能概念体系；"
                "Chen 与 Patel [CITE:chen2021dft_solvation] 进一步采用隐式溶剂化模型在 Cu(111) 上评估电化学 CO2 还原能垒。"
                "然而，该路线受限于立方级计算开销与连续介质假设，适用条件集中在小尺寸有序晶面，难以扩展至大规模显式溶剂重构采样 [CITE:hammer2000dft,chen2021dft_solvation]。\n\n"
                "相比之下，等变 MLIP 路线通过图神经网络势将构型采样扩展至数千步尺度：Zhang 与 Wang [CITE:zhang2022mlip_catalyst] 在近平衡双金属基准上获得高精度预测，"
                "而 Liu 等 [CITE:liu2024active_mlip] 利用集成方差主动学习加速重构轨迹探索。"
                "但这一路线的共同局限在于：模型假设训练域内局部环境稳定，面对高覆盖度缺陷位点时力误差放大超过三倍 [CITE:zhang2022mlip_catalyst]，且缺乏外加电极电势下的显式长程静电响应 [CITE:liu2024active_mlip]。"
            ),
            "research_gap": (
                "由上述两条路线的比较可以推出明确的研究空白：隐式溶剂 DFT 路线受限于算力与连续介质假设 [CITE:chen2021dft_solvation]，"
                "而现有等变 MLIP 路线在显式溶剂高覆盖度缺陷位点存在分布外误差放大且忽略外加电势静电项 [CITE:zhang2022mlip_catalyst,liu2024active_mlip]。"
                "因此，学界尚缺一种能在可控计算成本下同时处理显式溶剂缺陷外推与电势依赖静电耦合的筛选框架。"
                "为此，本文提出电势条件等变势 `PE-GNN` 与双准则主动学习策略 `DUC-AL` 以填补该空白 [EVID:EVID_FIG_1]。"
            ),
            "contributions": (
                "1. 提出融合表面电荷密度条件嵌入的等变图神经网络势 `PE-GNN` [EVID:EVID_FIG_1]，在 1200 个显式溶剂 Cu-Pd 构型基准 [EVID:EVID_TABLE_1] 上将分布外力 RMSE 从 148 meV/A 降至 54 meV/A。\n"
                "2. 设计结合集成方差与局部配位覆盖度的双准则采样策略 `DUC-AL` [EVID:EVID_FIG_2]，在有限 DFT 标注预算下抑制高覆盖度缺陷位点外推误差。\n"
                "3. 在 -0.8 V 至 0.0 V vs. RHE 电势区间内的 Cu-Pd 与 Cu-Ag 界面上实现相对从头算 DFT 420x 的筛选加速 [EVID:EVID_TABLE_1,EVID_FIG_2]（向氧化物衍生催化剂推广仍需补充训练构型）。"
            ),
        },
        "change_records": [
            {"section": "all", "action": "initial_structured_draft", "reason": "Grounded in sample_case/references.bib and manuscript_notes.md"}
        ],
    }


class TestIntroRelatedWorkSkill(unittest.TestCase):
    def test_01_normal_end_to_end_pipeline(self) -> None:
        sample_in = SKILL_ROOT / "examples" / "sample_case"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            work_dir = tmp_path / "work"
            out_dir = tmp_path / "output"

            r1 = _run_cli(["inspect", "--input-dir", str(sample_in), "--work-dir", str(work_dir)])
            self.assertEqual(r1.returncode, 0, r1.stderr)
            r2 = _run_cli(["ingest", "--input-dir", str(sample_in), "--work-dir", str(work_dir)])
            self.assertEqual(r2.returncode, 0, r2.stderr)

            ov_path = tmp_path / "overrides.json"
            dump_json(ov_path, _good_overrides())
            r3 = _run_cli(["blueprint", "--work-dir", str(work_dir), "--overrides", str(ov_path)])
            self.assertEqual(r3.returncode, 0, r3.stderr)

            draft_path = tmp_path / "draft.json"
            dump_json(draft_path, _good_draft_zh())
            r4 = _run_cli(
                [
                    "finalize",
                    "--work-dir",
                    str(work_dir),
                    "--output-dir",
                    str(out_dir),
                    "--case-json",
                    str(sample_in / "case.json"),
                    "--draft",
                    str(draft_path),
                ]
            )
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)

            result = load_json(out_dir / "result.json")
            audit = load_json(out_dir / "audit_report.json")
            claim_map = load_json(out_dir / "citation_claim_map.json")
            self.assertEqual(result["case_id"], "demo-intro-rw-001")
            self.assertEqual(result["status"], "ok")
            self.assertEqual(audit["overall_audit_score"], 100.0)
            self.assertEqual(audit["metrics"]["citation_coverage_rate"], 1.0)
            self.assertEqual(audit["metrics"]["contribution_alignment_rate"], 1.0)
            self.assertEqual(audit["metrics"]["gap_grounded_rate"], 1.0)
            self.assertGreaterEqual(len(claim_map), 5)

            # Verify author_year and latex citation style rendering
            out_ay = tmp_path / "output_ay"
            r5 = _run_cli(
                [
                    "finalize",
                    "--work-dir",
                    str(work_dir),
                    "--output-dir",
                    str(out_ay),
                    "--case-json",
                    str(sample_in / "case.json"),
                    "--draft",
                    str(draft_path),
                    "--style",
                    "author_year",
                ]
            )
            self.assertEqual(r5.returncode, 0, r5.stdout + r5.stderr)
            md_ay = (out_ay / "intro_and_related_work.md").read_text(encoding="utf-8")
            self.assertIn("(Hammer & Norskov, 2000)", md_ay)
            self.assertIn("(Liu et al., 2024)", md_ay)

            # Verify latex rendering
            render_draft_artifacts(work_dir, draft_path, "latex")
            md_tex = (work_dir / "intro_and_related_work.md").read_text(encoding="utf-8")
            self.assertIn("\\cite{hammer2000dft}", md_tex)

    def test_02_baseline_vs_skill_ablation(self) -> None:
        sample_in = SKILL_ROOT / "examples" / "sample_case"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Arm A: Typical Base-Agent Failure Draft
            work_a = tmp_path / "work_base"
            inspect_case_dir(sample_in, work_a)
            ingest_case_materials(sample_in, work_a)
            bp_fail_ov = {
                "related_work_groups": [
                    {
                        "route_id": "R1",
                        "group_name": "All Papers Chronological",
                        "ref_ids": ["REF_001", "REF_002", "REF_003", "REF_004"],
                    }
                ],
                "gap_derivation_chains": [
                    {
                        "gap_id": "GAP_1",
                        "limitation_type": "common_limitation",
                        "derived_from_ref_ids": [],
                        "gap_statement": "However, few studies have addressed this important direction.",
                        "addressed_by_our_work": "",
                        "evidence_status": "ungrounded",
                    }
                ],
                "contribution_alignment": [
                    {
                        "contrib_id": "C1",
                        "contribution_claim": "First ever method that completely solves all catalyst errors.",
                        "mapped_method_modules": [],
                        "mapped_figures_tables": [],
                        "mapped_metrics": [],
                        "alignment_status": "unaligned",
                    }
                ],
            }
            ov_a = tmp_path / "ov_a.json"
            dump_json(ov_a, bp_fail_ov)
            build_blueprint(work_a, ov_a)
            draft_a = {
                "sections": {
                    "research_background": "近年来，电催化筛选受到了学术界的广泛关注。该领域具有十分重要的理论意义。",
                    "related_work": "Hammer (2000) proposed d-band theory. Later, Zhang (2022) introduced graph potentials [CITE:ghost2099].",
                    "research_gap": "However, few studies have explored this important problem.",
                    "contributions": "首次彻底解决了所有催化剂体系中的力场外推误差。",
                }
            }
            da_path = tmp_path / "draft_a.json"
            dump_json(da_path, draft_a)
            render_draft_artifacts(work_a, da_path)
            audit_base = run_four_pillar_audit(work_a)

            # Arm B: Skill-Guided Draft
            work_b = tmp_path / "work_skill"
            inspect_case_dir(sample_in, work_b)
            ingest_case_materials(sample_in, work_b)
            ov_b = tmp_path / "ov_b.json"
            dump_json(ov_b, _good_overrides())
            build_blueprint(work_b, ov_b)
            db_path = tmp_path / "draft_b.json"
            dump_json(db_path, _good_draft_zh())
            render_draft_artifacts(work_b, db_path)
            audit_skill = run_four_pillar_audit(work_b)

            self.assertFalse(audit_base["passed"])
            self.assertTrue(audit_skill["passed"])
            self.assertGreater(audit_skill["overall_audit_score"], audit_base["overall_audit_score"] + 60.0)
            self.assertGreater(audit_skill["metrics"]["citation_coverage_rate"], audit_base["metrics"]["citation_coverage_rate"])
            self.assertEqual(audit_skill["counts"]["critical"], 0)
            self.assertGreaterEqual(audit_base["counts"]["critical"], 2)

    def test_03_conflicting_evidence_and_gap_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "input"
            in_dir.mkdir()
            work_dir = tmp_path / "work"
            dump_json(in_dir / "case.json", {"case_id": "conflict-003", "language": "en", "citation_style": "author_year"})
            (in_dir / "task.md").write_text("Write English Introduction and Related Work reconciling conflicting studies.", encoding="utf-8")
            dump_json(
                in_dir / "refs.json",
                {
                    "references": [
                        {
                            "cite_key": "alpha2021",
                            "authors": ["Alpha, J."],
                            "year": 2021,
                            "title": "High-accuracy catalysis under low noise",
                            "venue": "Catalysis Today",
                            "method_route": "Route A",
                            "limitations": "Evaluated only under clean low-noise conditions.",
                        },
                        {
                            "cite_key": "beta2023",
                            "authors": ["Beta, K."],
                            "year": 2023,
                            "title": "Degradation under realistic noisy feeds",
                            "venue": "ACS Catalysis",
                            "method_route": "Route B",
                            "limitations": "Accuracy drops to 64% under high-impurity feeds.",
                        },
                    ]
                },
            )

            inspect_case_dir(in_dir, work_dir)
            ingest_case_materials(in_dir, work_dir)

            # Unreconciled conflict + ungrounded gap -> CRITICAL/MAJOR
            ov_bad = tmp_path / "ov_bad.json"
            dump_json(
                ov_bad,
                {
                    "conflicts": [
                        {"conflict_id": "CONF_1", "ref_ids": ["REF_001", "REF_002"], "condition_analysis": ""}
                    ],
                    "gap_derivation_chains": [
                        {
                            "gap_id": "GAP_1",
                            "limitation_type": "conflicting_conclusions",
                            "derived_from_ref_ids": [],
                            "gap_statement": "Neither model is tested carefully.",
                            "addressed_by_our_work": "",
                        }
                    ],
                    "contribution_alignment": [
                        {
                            "contrib_id": "C1",
                            "contribution_claim": "Bridge clean and noisy feed regimes.",
                            "mapped_method_modules": ["M1"],
                            "mapped_figures_tables": [],
                            "mapped_metrics": [],
                        }
                    ],
                },
            )
            build_blueprint(work_dir, ov_bad)
            d_path = tmp_path / "draft.json"
            dump_json(
                d_path,
                {
                    "sections": {
                        "research_background": "Industrial feeds vary in impurity levels [CITE:alpha2021].",
                        "related_work": "Route A [CITE:alpha2021] outperforms Route B [CITE:beta2023] in clean feeds, whereas Route B exposes severe degradation under noisy feeds [CITE:beta2023].",
                        "research_gap": "Conflicting results across clean vs. noisy feeds remain unresolved [CITE:alpha2021,beta2023].",
                        "contributions": "We reconcile impurity-dependent performance via robust conditioning.",
                    }
                },
            )
            render_draft_artifacts(work_dir, d_path)
            aud_bad = run_four_pillar_audit(work_dir)
            codes_bad = {i["code"] for i in aud_bad["issues"]}
            self.assertIn("UNRECONCILED_CONFLICT", codes_bad)
            self.assertIn("UNGROUNDED_GAP", codes_bad)

            # Reconciled conflict + derived gap -> PASS
            ov_good = tmp_path / "ov_good.json"
            dump_json(
                ov_good,
                {
                    "conflicts": [
                        {
                            "conflict_id": "CONF_1",
                            "ref_ids": ["REF_001", "REF_002"],
                            "condition_analysis": "Discrepancy stems from clean feeds in Alpha (2021) vs. high-impurity feeds in Beta (2023).",
                        }
                    ],
                    "gap_derivation_chains": [
                        {
                            "gap_id": "GAP_1",
                            "limitation_type": "conflicting_conclusions",
                            "derived_from_ref_ids": ["REF_001", "REF_002"],
                            "gap_statement": "Performance diverges between clean and impurity-rich feeds [CITE:alpha2021,beta2023].",
                            "addressed_by_our_work": "Our noise-conditioned training reconciles both operating regimes.",
                            "evidence_status": "source_grounded",
                        }
                    ],
                    "contribution_alignment": [
                        {
                            "contrib_id": "C1",
                            "contribution_claim": "Noise-conditioned model validated across clean and noisy feeds.",
                            "mapped_method_modules": ["METH_NOISE"],
                            "mapped_figures_tables": [],
                            "mapped_metrics": [],
                        }
                    ],
                },
            )
            build_blueprint(work_dir, ov_good)
            aud_good = run_four_pillar_audit(work_dir)
            self.assertTrue(aud_good["passed"], aud_good["issues"])

    def test_04_missing_metadata_and_citation_styles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "input"
            in_dir.mkdir()
            work_dir = tmp_path / "work"
            dump_json(in_dir / "case.json", {"case_id": "meta-004", "citation_style": "unknown_journal_xyz"})
            (in_dir / "task.md").write_text("目标期刊格式未知，请使用已知文献撰写综述。", encoding="utf-8")
            (in_dir / "refs.ris").write_text(
                "TY  - JOUR\nAU  - Wang, Lei\nTI  - Partial metadata study\nPY  - 2023\nID  - wang2023\nER  -\n",
                encoding="utf-8",
            )
            insp = inspect_case_dir(in_dir, work_dir)
            self.assertFalse(insp["preferences"]["citation_style_known"])
            ing = ingest_case_materials(in_dir, work_dir)
            self.assertEqual(ing["catalog"]["references"][0]["metadata_completeness"], "partial")
            self.assertIn("venue", ing["catalog"]["references"][0]["missing_metadata_fields"])

            build_blueprint(work_dir)
            d_path = tmp_path / "draft.json"
            dump_json(
                d_path,
                {
                    "sections": {
                        "research_background": "本工作针对未知期刊格式下的模型泛化问题展开研究 [CITE:wang2023]。",
                        "related_work": "已有工作 [CITE:wang2023] 与早期结果 (Smith, 2020) 相比存在局限性。",
                        "research_gap": "基于已有工作的局限，仍缺统一验证 [CITE:wang2023]。",
                        "contributions": "1. 建立可追溯基线。",
                    }
                },
            )
            render_draft_artifacts(work_dir, d_path)
            aud = run_four_pillar_audit(work_dir)
            codes = {i["code"] for i in aud["issues"]}
            self.assertIn("MISSING_METADATA", codes)
            self.assertIn("MIXED_CITATION_STYLE", codes)
            self.assertIn("UNKNOWN_CITATION_STYLE", codes)

    def test_05_malformed_truncated_and_honesty_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "input"
            in_dir.mkdir()
            work_dir = tmp_path / "work"
            out_dir = tmp_path / "output"

            dump_json(in_dir / "case.json", {"case_id": "corrupt-005"})
            # Corrupted UTF-8 bytes + truncated BibTeX + fake unreadable binary PDF
            (in_dir / "broken.bib").write_bytes(b"@article{trunc2024,\n  author = {Doe, Jane},\n  title = {\xff\xfeBroken")
            (in_dir / "scanned.pdf").write_bytes(b"%PDF-1.4\n\x00\x01\x02\x03")

            insp = inspect_case_dir(in_dir, work_dir)
            self.assertTrue(any("[SOURCE_TRUNCATED]" in w for w in insp["warnings"]))
            self.assertTrue(any("[UNREADABLE_SOURCE]" in w for w in insp["warnings"]))

            ingest_case_materials(in_dir, work_dir)
            build_blueprint(work_dir)
            d_path = tmp_path / "draft.json"
            dump_json(
                d_path,
                {
                    "sections": {
                        "research_background": "TODO fill background [CITE:missing_key].",
                        "related_work": "Only partial text.",
                        "research_gap": "Gap text.",
                        "contributions": "1. Contribution.",
                    }
                },
            )
            res = assemble_final_output(
                work_dir,
                out_dir,
                in_dir / "case.json",
            ) if False else None
            _ = res
            render_draft_artifacts(work_dir, d_path)
            run_four_pillar_audit(work_dir)
            assembled = assemble_final_output(work_dir, out_dir, in_dir / "case.json")
            # Must fail because of TODO placeholder + [CITE:missing_key] leak
            self.assertFalse(assembled["validation"]["passed"])

            # Now test honest status guard against dishonest status="ok" & NaN
            clean_res = load_json(out_dir / "result.json")
            clean_res["status"] = "ok"
            clean_res["target_deliverable"]["sections"]["research_background"] = "Cleaned text."
            clean_res["target_deliverable"]["full_text"] = "Cleaned text."
            (out_dir / "intro_and_related_work.md").write_text("Cleaned text.\n", encoding="utf-8")
            (out_dir / "result.json").write_text(json.dumps(clean_res), encoding="utf-8")
            val_dishonest = validate_output_bundle(out_dir, in_dir / "case.json")
            self.assertFalse(val_dishonest["passed"])
            self.assertTrue(any("HONEST_STATUS_VIOLATION" in e for e in val_dishonest["errors"]))

            # Test NaN rejection
            (out_dir / "result.json").write_text(
                json.dumps(clean_res).replace("0.0", "NaN", 1),
                encoding="utf-8",
            )
            val_nan = validate_output_bundle(out_dir, in_dir / "case.json")
            self.assertFalse(val_nan["passed"])

    def test_06_empty_and_missing_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "empty_input"
            in_dir.mkdir()
            work_dir = tmp_path / "work"
            out_dir = tmp_path / "output"

            dump_json(in_dir / "case.json", {"case_id": "empty-006", "language": "zh"})
            (in_dir / "task.md").write_text("请基于文献撰写引言。", encoding="utf-8")

            inspect_case_dir(in_dir, work_dir)
            ing = ingest_case_materials(in_dir, work_dir)
            self.assertTrue(ing["catalog"]["empty_literature_base"])
            build_blueprint(work_dir)

            d_path = tmp_path / "draft.json"
            dump_json(
                d_path,
                {
                    "sections": {
                        "research_background": "[EMPTY_LITERATURE_BASE] 输入目录未提供任何文献，无法建立引用支撑。",
                        "related_work": "[EMPTY_LITERATURE_BASE] 文献库为空，待补充参考文献后再行分组比较。",
                        "research_gap": "[GAP_LACKS_EVIDENCE] 缺乏文献依据，暂无法由文献缺口推导研究空白。",
                        "contributions": "[INSUFFICIENT_CONTEXT] 尚未提供实验与图表材料。",
                    }
                },
            )
            render_draft_artifacts(work_dir, d_path)
            aud = run_four_pillar_audit(work_dir)
            self.assertEqual(aud["recommended_status"], "cannot_determine")
            out = assemble_final_output(work_dir, out_dir, in_dir / "case.json")
            self.assertEqual(out["result"]["status"], "cannot_determine")
            self.assertTrue(out["validation"]["passed"], out["validation"]["errors"])

            # Missing input dir check
            r_missing = _run_cli(["inspect", "--input-dir", str(tmp_path / "does_not_exist"), "--work-dir", str(tmp_path / "w_miss")])
            self.assertNotEqual(r_missing.returncode, 0)

    def test_07_dynamic_output_contract(self) -> None:
        sample_in = SKILL_ROOT / "examples" / "sample_case"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "input"
            shutil.copytree(sample_in, in_dir)
            case_data = load_json(in_dir / "case.json")
            case_data["case_id"] = "dynamic-007"
            case_data["output_contract"] = {
                "required_fields": ["case_id", "status", "introduction_text", "related_work_text", "custom_summary_flag"],
                "required_files": ["result.json", "intro_and_related_work.md", "custom_manuscript.md"],
            }
            dump_json(in_dir / "case.json", case_data)

            work_dir = tmp_path / "work"
            out_dir = tmp_path / "output"
            inspect_case_dir(in_dir, work_dir)
            ingest_case_materials(in_dir, work_dir)
            ov_path = tmp_path / "ov.json"
            dump_json(ov_path, _good_overrides())
            build_blueprint(work_dir, ov_path)
            d_path = tmp_path / "draft.json"
            dump_json(d_path, _good_draft_zh())
            ef_path = tmp_path / "extra.json"
            dump_json(ef_path, {"custom_summary_flag": True})

            render_draft_artifacts(work_dir, d_path)
            run_four_pillar_audit(work_dir)
            # Without custom_manuscript.md -> validation must fail
            out_missing = assemble_final_output(work_dir, out_dir, in_dir / "case.json", ef_path)
            self.assertFalse(out_missing["validation"]["passed"])
            self.assertTrue(any("custom_manuscript.md" in e for e in out_missing["validation"]["errors"]))

            # Adding custom_manuscript.md -> validation must pass
            shutil.copy2(out_dir / "intro_and_related_work.md", out_dir / "custom_manuscript.md")
            val_ok = validate_output_bundle(out_dir, in_dir / "case.json")
            self.assertTrue(val_ok["passed"], val_ok["errors"])
            res = load_json(out_dir / "result.json")
            self.assertTrue(res["custom_summary_flag"])
            self.assertIn("PE-GNN", res["introduction_text"])

    def test_08_package_hygiene(self) -> None:
        files: list[Path] = []
        total_bytes = 0
        for dp, dirnames, filenames in os.walk(SKILL_ROOT):
            self.assertNotIn("__pycache__", dirnames, f"Forbidden __pycache__ found in {dp}")
            for fn in filenames:
                p = Path(dp) / fn
                self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
                self.assertFalse(fn.endswith(".pyc"), f"Compiled .pyc forbidden: {p}")
                size = p.stat().st_size
                self.assertLess(size, 500 * 1024, f"File exceeds 500KB: {p}")
                # Strict UTF-8 text verification
                raw = p.read_bytes()
                self.assertNotIn(b"\x00", raw, f"Binary NUL byte in {p}")
                raw.decode("utf-8")
                files.append(p)
                total_bytes += size

        self.assertLessEqual(len(files), 45, f"Too many files: {len(files)} > 45")
        self.assertLess(total_bytes, int(1.8 * 1024 * 1024), f"Package exceeds 1.8MB: {total_bytes}")

        # GITHUB_URL.txt exact check
        gh_url = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(
            gh_url,
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/product-arena-04-4b82ad21",
        )

        # SKILL.md YAML frontmatter check
        skill_txt = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n", skill_txt, re.S)
        self.assertIsNotNone(m, "SKILL.md missing YAML frontmatter")
        fm = m.group(1)  # type: ignore[union-attr]
        self.assertIn("name:", fm)
        self.assertIn("description:", fm)

        # SUBMISSION.md exact three sections check (if already created)
        sub_path = SKILL_ROOT / "SUBMISSION.md"
        if sub_path.exists():
            sub_txt = sub_path.read_text(encoding="utf-8")
            for h in ("## 好任务", "## 好作品", "## 好效果"):
                self.assertIn(h, sub_txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
