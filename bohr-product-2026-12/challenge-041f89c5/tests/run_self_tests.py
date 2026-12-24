#!/usr/bin/env python3
"""Offline self-test suite for challenge-041f89c5 topic & novelty evaluation Skill."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import read_json_file, write_json_file  # noqa: E402
from inspect_case import inspect_directory  # noqa: E402
from score_topic import evaluate_case, write_deliverables  # noqa: E402
from validate_output import validate_output_bundle  # noqa: E402


def _run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *args],
        cwd=str(SKILL_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_1_novel_proposal_with_conflict() -> None:
    case_path = SKILL_ROOT / "examples" / "sample_case_novel.json"
    corpus_path = SKILL_ROOT / "examples" / "sample_corpus.json"
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "out"
        proc = _run_cli([
            "scripts/score_topic.py",
            "--case", str(case_path),
            "--corpus", str(corpus_path),
            "--out-dir", str(out_dir),
        ])
        assert proc.returncode == 0, f"CLI failed: {proc.stderr}"

        val = _run_cli([
            "scripts/validate_output.py",
            "--out-dir", str(out_dir),
            "--case", str(case_path),
        ])
        assert val.returncode == 0, f"Validator failed: {val.stdout}\n{val.stderr}"

        result, err = read_json_file(out_dir / "result.json")
        assert err is None and isinstance(result, dict)
        assert result["case_id"] == "EXAMPLE-NOVEL-001"
        assert result["status"] == "complete"
        assert result["decision_gate"] == "CONDITIONAL_GO"
        assert result["feasibility_audit"]["feasibility_verdict"] == "feasible_as_scoped"
        assert result["uncertainty"]["global_novelty_claimed"] is False
        assert len(result["conflicting_evidence"]) == 1
        assert result["conflicting_evidence"][0]["source_id"] == "LIT-2025-CONF-NEG"
        assert (out_dir / "topic_assessment.md").exists()
        assert (out_dir / "evidence_matrix.json").exists()
        assert (out_dir / "uncertainty.json").exists()
    print("[PASS] test_1_novel_proposal_with_conflict")


def test_2_comprehensive_verified_go() -> None:
    raw_case, err = read_json_file(SKILL_ROOT / "examples" / "sample_case_novel.json")
    raw_corpus, c_err = read_json_file(SKILL_ROOT / "examples" / "sample_corpus.json")
    assert err is None and c_err is None and isinstance(raw_case, dict) and isinstance(raw_corpus, dict)

    raw_case["case_id"] = "TEST-VERIFIED-GO"
    raw_case["search_protocol"]["corpus_completeness"] = "comprehensive_verified"
    # Remove conflict record so verified comprehensive corpus reaches clean GO
    clean_records = [r for r in raw_corpus["records"] if r["source_id"] != "LIT-2025-CONF-NEG"]
    raw_case["prior_art"] = clean_records

    result = evaluate_case(raw_case)
    assert result["status"] == "complete"
    assert result["decision_gate"] == "GO", f"Expected GO, got {result['decision_gate']}: {result['gate_reasons']}"
    assert result["scores"]["weighted_score_100"] >= 75.0
    print("[PASS] test_2_comprehensive_verified_go")


def test_3_incremental_already_covered_and_transfer() -> None:
    # 3A: Already-covered method innovation (including bilingual Chinese terms)
    covered_case = {
        "case_id": "TEST-COVERED-01",
        "title": "基于图注意力与对比学习的分子性质预测",
        "domain": "molecular_ml",
        "research_object": "MoleculeNet solubility and toxicity prediction",
        "key_variables": {"independent": ["Graph attention + contrastive pretraining"], "dependent": ["ROC-AUC"]},
        "baseline_comparators": ["GIN", "SchNet"],
        "expected_claim": "Graph attention with contrastive pretraining improves ROC-AUC by 3%.",
        "falsification_conditions": ["ROC-AUC gain < 1% over supervised GIN baseline"],
        "method": "Graph attention network with subgraph contrastive learning pretraining",
        "data_corpus": "MoleculeNet BBBP and Tox21 benchmarks",
        "metrics": "ROC-AUC",
        "claimed_innovations": [
            {
                "claim_id": "C1",
                "statement": "Graph attention network with subgraph contrastive learning pretraining on MoleculeNet",
                "claimed_type": "method_innovation",
            }
        ],
        "prior_art": [
            {
                "source_id": "PRIOR-1",
                "title": "Subgraph Contrastive Graph Attention for MoleculeNet",
                "year": 2024,
                "task": "MoleculeNet BBBP and Tox21 classification",
                "method": "Graph attention network with subgraph contrastive learning pretraining",
                "data_corpus": "MoleculeNet BBBP and Tox21 benchmarks",
                "metrics": "ROC-AUC",
                "conclusion": "Achieves 0.742 ROC-AUC across MoleculeNet.",
                "stance_toward_claim": "overlaps",
                "locator": "Section 3.1, Table 1",
            },
            {
                "source_id": "PRIOR-2",
                "title": "Supervised GIN Baseline Study",
                "year": 2023,
                "task": "Molecular property prediction",
                "method": "Standard GIN without contrastive loss",
                "data_corpus": "MoleculeNet",
                "metrics": "ROC-AUC",
                "conclusion": "Baseline ROC-AUC 0.710.",
                "stance_toward_claim": "neutral",
                "locator": "Table 2",
            },
            {
                "source_id": "PRIOR-3",
                "title": "Self-Supervised Graph Isomorphism Pretraining",
                "year": 2023,
                "task": "Molecular graph pretraining",
                "method": "Attribute masking pretraining",
                "data_corpus": "ZINC15 + MoleculeNet",
                "metrics": "ROC-AUC",
                "conclusion": "Improves low-label splits.",
                "stance_toward_claim": "neutral",
                "locator": "Section 4",
            },
        ],
    }
    res_cov = evaluate_case(covered_case)
    assert res_cov["claim_assessments"][0]["coverage_status"] == "already_covered"
    assert res_cov["claim_assessments"][0]["evidence_anchors"][0]["source_id"] == "PRIOR-1"
    assert res_cov["decision_gate"] in {"REFRAME_NEEDED", "NO_GO"}
    assert res_cov["scores"]["novelty"] <= 2.0

    # 3B: Scenario transfer mislabeled as method_innovation
    transfer_case = {
        "case_id": "TEST-TRANSFER-01",
        "title": "Applying LoRA Adapter Fine-Tuning to Agricultural Pest Classification",
        "domain": "agricultural_vision",
        "research_object": "Field crop pest leaf images",
        "key_variables": {"independent": ["LoRA rank r=8 adapter"], "dependent": ["Top-1 accuracy"]},
        "baseline_comparators": ["Full fine-tuning ViT-B"],
        "expected_claim": "LoRA rank-8 adapters preserve ViT-B accuracy with 90% fewer trainable parameters on pest images.",
        "falsification_conditions": ["Accuracy drops > 2% vs full fine-tuning"],
        "method": "Low-rank adaptation (LoRA) rank-8 attention projection matrix fine-tuning on frozen ViT-B",
        "data_corpus": "IP102 crop pest leaf photographs",
        "metrics": "Top-1 accuracy, trainable parameters",
        "claimed_innovations": [
            {
                "claim_id": "C1",
                "statement": "Low-rank adaptation attention projection matrix fine-tuning architecture",
                "claimed_type": "method_innovation",
            }
        ],
        "prior_art": [
            {
                "source_id": "LORA-ORIG",
                "title": "LoRA: Low-Rank Adaptation of Frozen Attention Projection Matrices",
                "year": 2022,
                "task": "Parameter-efficient transformer adaptation on NLP benchmarks",
                "method": "Low-rank adaptation (LoRA) rank-8 attention projection matrix fine-tuning on frozen transformer",
                "data_corpus": "GLUE and E2E NLG text corpora",
                "metrics": "BLEU, accuracy, trainable parameter count",
                "conclusion": "Matches full fine-tuning with < 1% trainable parameters.",
                "stance_toward_claim": "boundary_or_partial",
                "locator": "Section 4.1",
            },
            {
                "source_id": "PEST-BASE",
                "title": "Vision Transformers for IP102 Pest Recognition",
                "year": 2023,
                "task": "Crop pest leaf classification",
                "method": "Full-parameter supervised ViT-B fine-tuning",
                "data_corpus": "IP102 crop pest images",
                "metrics": "Top-1 accuracy",
                "conclusion": "Full fine-tuning reaches 74.1% accuracy.",
                "stance_toward_claim": "neutral",
                "locator": "Table 3",
            },
            {
                "source_id": "ADAPT-GEN",
                "title": "Adapter Layers for Fine-Grained Visual Recognition",
                "year": 2023,
                "task": "Fine-grained image classification",
                "method": "Bottleneck MLP adapters",
                "data_corpus": "CUB-200 birds",
                "metrics": "Top-1 accuracy",
                "conclusion": "Reduces memory usage.",
                "stance_toward_claim": "neutral",
                "locator": "Section 2",
            },
        ],
    }
    res_tr = evaluate_case(transfer_case)
    assert res_tr["claim_assessments"][0]["assessed_type"] == "domain_or_scenario_transfer"
    assert res_tr["claim_assessments"][0]["transfer_warning"] is not None
    assert res_tr["decision_gate"] == "REFRAME_NEEDED"
    print("[PASS] test_3_incremental_already_covered_and_transfer")


def test_4_infeasible_and_underspecified() -> None:
    # 4A: Hard compute & data constraint violations
    infeasible_case = {
        "case_id": "TEST-INFEASIBLE-01",
        "title": "Training 70B Multimodal Catalyst Foundation Model from Scratch",
        "domain": "catalysis_ai",
        "research_object": "Heterogeneous catalyst adsorption energies",
        "key_variables": {"independent": ["70B parameter transformer"], "dependent": ["Adsorption MAE"]},
        "baseline_comparators": ["EquiformerV2-153M"],
        "expected_claim": "Scaling to 70B reduces adsorption MAE by 20%.",
        "falsification_conditions": ["Adsorption MAE fails to beat EquiformerV2-153M"],
        "method": "Full pretraining of 70B equivariant transformer",
        "data_corpus": "10M proprietary DFT slabs",
        "metrics": "MAE (meV)",
        "claimed_innovations": [
            {"claim_id": "C1", "statement": "70B equivariant transformer pretraining", "claimed_type": "method_innovation"}
        ],
        "constraints": {
            "data_availability": {"status": "unavailable", "note": "10M proprietary DFT slabs are not licensed."},
            "compute_budget": {"required": 50000, "available": 120, "note": "Only 120 GPU-hours available."},
            "experimental_conditions": "verified",
            "time_window": {"required": 180, "available": 30},
            "team_expertise": "verified",
        },
        "prior_art": [
            {
                "source_id": "CAT-1",
                "title": "EquiformerV2 on OC20",
                "year": 2024,
                "task": "Catalyst adsorption energy prediction",
                "method": "153M equivariant transformer",
                "data_corpus": "OC20",
                "metrics": "MAE",
                "conclusion": "Strong scaling up to 153M.",
                "locator": "Section 5",
            },
            {
                "source_id": "CAT-2",
                "title": "OC22 Oxide Catalysis Benchmark",
                "year": 2023,
                "task": "Oxide catalyst modeling",
                "method": "GemNet-OC",
                "data_corpus": "OC22",
                "metrics": "MAE",
                "conclusion": "Highlights oxygen evolution challenges.",
                "locator": "Section 3",
            },
            {
                "source_id": "CAT-3",
                "title": "Diminishing Returns in Oversized Interatomic Models",
                "year": 2025,
                "task": "Scaling laws for MLIPs",
                "method": "Chinchilla-style scaling fit",
                "data_corpus": "OC20 + MPtrj",
                "metrics": "Force MAE vs FLOPs",
                "conclusion": "Data-limited beyond 500M parameters.",
                "locator": "Figure 2",
            },
        ],
    }
    res_inf = evaluate_case(infeasible_case)
    assert res_inf["feasibility_audit"]["feasibility_verdict"] == "infeasible_under_constraints"
    assert res_inf["feasibility_audit"]["blockers_count"] >= 3
    assert res_inf["decision_gate"] == "NO_GO"

    # 4B: Under-specified proposal missing baselines and falsification conditions
    vague_case = {
        "case_id": "TEST-VAGUE-01",
        "title": "AI-Driven Drug Discovery Optimization",
        "domain": "biomedicine",
        "method": "Use deep learning to improve binding affinity prediction",
        "expected_claim": "Our AI framework works better for drug discovery.",
        "prior_art": [
            {"source_id": "BIO-1", "title": "Binding Affinity GNNs", "year": 2024, "locator": "Sec 2"},
            {"source_id": "BIO-2", "title": "Docking vs ML Scoring", "year": 2023, "locator": "Sec 3"},
            {"source_id": "BIO-3", "title": "PDBbind Leakages", "year": 2024, "locator": "Sec 4"},
        ],
    }
    res_vague = evaluate_case(vague_case)
    missing = res_vague["problem_decomposition"]["missing_specification_fields"]
    assert "baselines" in missing
    assert "falsification_conditions" in missing
    assert res_vague["decision_gate"] == "REFRAME_NEEDED"
    print("[PASS] test_4_infeasible_and_underspecified")


def test_5_malformed_input() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        bad_json = tmp_dir / "bad_case.json"
        bad_json.write_text("{malformed: json, missing quotes", encoding="utf-8")
        out_dir = tmp_dir / "out"

        proc = _run_cli([
            "scripts/score_topic.py",
            "--case", str(bad_json),
            "--out-dir", str(out_dir),
        ])
        assert proc.returncode == 1
        result, err = read_json_file(out_dir / "result.json")
        assert err is None and isinstance(result, dict)
        assert result["status"] == "failed"
        assert result["uncertainty"]["global_novelty_claimed"] is False

        val = _run_cli(["scripts/validate_output.py", "--out-dir", str(out_dir)])
        assert val.returncode == 0, f"Validator should accept honest failed bundle: {val.stdout}"

        insp = inspect_directory(tmp_dir, case_file=bad_json)
        assert insp["status"] == "error"
    print("[PASS] test_5_malformed_input")


def test_6_empty_input_and_empty_corpus() -> None:
    # 6A: Completely empty case object
    res_empty = evaluate_case({"case_id": "TEST-EMPTY-01"})
    assert res_empty["status"] == "insufficient_evidence"
    assert res_empty["decision_gate"] == "INSUFFICIENT_EVIDENCE"
    assert res_empty["uncertainty"]["global_novelty_claimed"] is False
    assert len(res_empty["sources"]) == 0

    # 6B: Valid proposal with 0 prior-art records (absence != novelty)
    no_lit_case = {
        "case_id": "TEST-NOLIT-01",
        "title": "Quantum-Inspired Tensor Compression for Cryo-EM Reconstruction",
        "domain": "structural_biology",
        "research_object": "Single-particle cryo-EM 3D density volumes",
        "key_variables": {"independent": ["MPS bond dimension"], "dependent": ["FSC 0.143 resolution"]},
        "baseline_comparators": ["cryoDRGN"],
        "expected_claim": "Tensor-train decomposition reduces memory by 4x at equal FSC resolution.",
        "falsification_conditions": ["FSC resolution degrades > 0.2 A"],
        "method": "Matrix product state compression on Fourier slice volumes",
        "claimed_innovations": [
            {"claim_id": "C1", "statement": "MPS compression for cryo-EM Fourier slices", "claimed_type": "method_innovation"}
        ],
        "prior_art": [],
    }
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "out"
        case_file = Path(tmp) / "case.json"
        write_json_file(case_file, no_lit_case)
        res_nolit = evaluate_case(no_lit_case)
        write_deliverables(res_nolit, out_dir)

        assert res_nolit["corpus_boundary"]["corpus_completeness"] == "empty"
        assert res_nolit["corpus_boundary"]["absence_is_not_novelty_warning"] is True
        assert res_nolit["scores"]["novelty"] <= 2.5
        assert res_nolit["decision_gate"] == "INSUFFICIENT_EVIDENCE"
        assert res_nolit["claim_assessments"][0]["coverage_status"] == "unverifiable_due_to_corpus_gap"
        assert res_nolit["uncertainty"]["global_novelty_claimed"] is False

        val = validate_output_bundle(out_dir, case_path=case_file)
        assert val["ok"] is True, f"Empty-corpus bundle failed validation: {val['errors']}"
    print("[PASS] test_6_empty_input_and_empty_corpus")


def test_7_validator_rejects_violations() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        case_file = tmp_dir / "case.json"
        write_json_file(case_file, {
            "case_id": "CASE-CONTRACT-1",
            "output_contract": {"report": "report.md"},
        })

        # Violation 1: missing deliverable file + global_novelty_claimed=true under incomplete corpus
        out1 = tmp_dir / "out1"
        out1.mkdir()
        (out1 / "result.json").write_text(
            json.dumps({
                "case_id": "WRONG-ID",
                "status": "complete",
                "decision_gate": "GO",
                "scores": {
                    "novelty": 5.0,
                    "significance": 5.0,
                    "technical_feasibility": 5.0,
                    "risk_and_falsifiability": 5.0,
                    "resource_fit": 5.0,
                    "weighted_score_100": 100.0,
                },
                "corpus_boundary": {"corpus_completeness": "empty", "included_records": 0},
                "claim_assessments": [
                    {"claim_id": "C1", "statement": "TODO fill", "coverage_status": "already_covered", "evidence_anchors": []}
                ],
                "sources": [],
                "uncertainty": {"global_novelty_claimed": True, "cannot_determine_items": []},
                "change_records": [],
            }),
            encoding="utf-8",
        )
        v1 = validate_output_bundle(out1, case_path=case_file)
        assert v1["ok"] is False
        assert len(v1["errors"]) >= 5, f"Expected multiple contract/epistemic errors, got: {v1['errors']}"
    print("[PASS] test_7_validator_rejects_violations")


def test_8_package_hygiene() -> None:
    files = []
    total_bytes = 0
    for item in SKILL_ROOT.rglob("*"):
        assert not item.is_symlink(), f"Symlink forbidden: {item}"
        if item.is_dir():
            assert item.name != "__pycache__", f"__pycache__ forbidden: {item}"
            continue
        assert item.suffix != ".pyc", f".pyc forbidden: {item}"
        raw = item.read_bytes()
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AssertionError(f"Non-UTF-8 file found: {item}: {exc}") from exc
        assert len(raw) <= 500_000, f"File exceeds 500KB limit: {item}"
        files.append(item)
        total_bytes += len(raw)

    assert len(files) <= 45, f"Too many files ({len(files)} > 45)"
    assert total_bytes < 1_800_000, f"Total size too large ({total_bytes} >= 1.8MB)"
    assert (SKILL_ROOT / "SKILL.md").exists()
    assert (SKILL_ROOT / "SUBMISSION.md").exists()
    assert (SKILL_ROOT / "GITHUB_URL.txt").exists()
    sub_text = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("## 好任务", "## 好作品", "## 好效果"):
        assert heading in sub_text, f"SUBMISSION.md missing required section {heading!r}"
    print(f"[PASS] test_8_package_hygiene (files={len(files)}, bytes={total_bytes})")


def main() -> int:
    tests = [
        test_1_novel_proposal_with_conflict,
        test_2_comprehensive_verified_go,
        test_3_incremental_already_covered_and_transfer,
        test_4_infeasible_and_underspecified,
        test_5_malformed_input,
        test_6_empty_input_and_empty_corpus,
        test_7_validator_rejects_violations,
        test_8_package_hygiene,
    ]
    for fn in tests:
        fn()
    print(f"ALL {len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
