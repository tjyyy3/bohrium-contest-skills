#!/usr/bin/env python3
"""Offline & Harbor-simulated self-test suite for challenge-041f89c5 topic & novelty Skill."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import subprocess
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

ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
EXPECTED_GITHUB_URL = "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-041f89c5"


def _run_cli(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *args],
        cwd=str(cwd or SKILL_ROOT),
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
            str(SCRIPTS_DIR / "score_topic.py"),
            "--case", str(case_path),
            "--corpus", str(corpus_path),
            "--out-dir", str(out_dir),
        ])
        assert proc.returncode == 0, f"CLI failed: {proc.stderr}"

        val = _run_cli([
            str(SCRIPTS_DIR / "validate_output.py"),
            "--out-dir", str(out_dir),
            "--case", str(case_path),
        ])
        assert val.returncode == 0, f"Validator failed: {val.stdout}\n{val.stderr}"

        result, err = read_json_file(out_dir / "result.json")
        assert err is None and isinstance(result, dict)
        assert result["case_id"] == "EXAMPLE-NOVEL-001"
        assert result["status"] == "complete"
        assert result["decision_gate"] == "CONDITIONAL_GO"
        assert result["verdict_label"] == "Conditional-Go"
        assert result["feasibility_audit"]["feasibility_verdict"] == "feasible_as_scoped"
        assert result["uncertainty"]["global_novelty_claimed"] is False
        assert len(result["conflicting_evidence"]) == 1
        assert result["conflicting_evidence"][0]["source_id"] == "LIT-2025-CONF-NEG"
        assert "novelty_decomposition" in result
        assert result["novelty_decomposition"]["incremental_overlap_risk"] in {"low", "moderate", "high"}
        assert len(result["pivot_options"]) >= 1
        assert len(result["feasibility_audit"]["risk_mitigation_plan"]) >= 1
        # Verify excluded record year preserved (regression test for year=None bug)
        excl = [s for s in result["sources"] if s["source_id"] == "LIT-2023-LAB"]
        assert len(excl) == 1 and excl[0]["year"] == 2023
        # Verify C1 and C2 get distinct claim-specific gap derivations
        assert result["claim_assessments"][0]["closest_prior_work_ids"][0] == "LIT-2025-CONF-NEG"
        assert (out_dir / "topic_assessment.md").exists()
        assert (out_dir / "evidence_matrix.json").exists()
        assert (out_dir / "uncertainty.json").exists()
    print("[PASS] test_1_novel_proposal_with_conflict")


def test_2_comprehensive_verified_go_and_threshold() -> None:
    raw_case, err = read_json_file(SKILL_ROOT / "examples" / "sample_case_novel.json")
    raw_corpus, c_err = read_json_file(SKILL_ROOT / "examples" / "sample_corpus.json")
    assert err is None and c_err is None and isinstance(raw_case, dict) and isinstance(raw_corpus, dict)

    raw_case["case_id"] = "TEST-VERIFIED-GO"
    raw_case["search_protocol"]["corpus_completeness"] = "comprehensive_verified"
    clean_records = [r for r in raw_corpus["records"] if r["source_id"] != "LIT-2025-CONF-NEG"]
    raw_case["prior_art"] = clean_records

    result = evaluate_case(raw_case)
    assert result["status"] == "complete"
    assert result["decision_gate"] == "GO", f"Expected GO, got {result['decision_gate']}: {result['gate_reasons']}"
    assert result["scores"]["weighted_score_100"] >= 75.0

    # Regression check: comprehensive_verified with only partially_covered claims (< 75 or no novel_gap) must NOT emit GO
    partial_case = json.loads(json.dumps(raw_case))
    partial_case["case_id"] = "TEST-VERIFIED-PARTIAL-ONLY"
    for r in partial_case["prior_art"]:
        if r.get("inclusion_status") == "included":
            r["stance_toward_claim"] = "boundary_or_partial"
            r["method"] = partial_case["method"]
            r["data_corpus"] = partial_case["data_corpus"]
    res_part = evaluate_case(partial_case)
    assert res_part["decision_gate"] != "GO", "Partial-overlap-only topic must not emit GO"
    print("[PASS] test_2_comprehensive_verified_go_and_threshold")


def test_3_incremental_already_covered_and_transfer() -> None:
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
    assert res_cov["novelty_decomposition"]["incremental_overlap_risk"] == "high"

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
    assert res_tr["novelty_decomposition"]["scenario_novelty"]["status"] == "scenario_transfer_detected"
    assert res_tr["decision_gate"] == "REFRAME_NEEDED"
    assert any(p["target_issue"] == "scenario_transfer_reframe" for p in res_tr["pivot_options"])
    print("[PASS] test_3_incremental_already_covered_and_transfer")


def test_4_infeasible_and_underspecified() -> None:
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
    assert res_inf["status"] == "complete"
    assert res_inf["feasibility_audit"]["feasibility_verdict"] == "infeasible_under_constraints"
    assert res_inf["feasibility_audit"]["blockers_count"] >= 3
    assert res_inf["decision_gate"] == "NO_GO"
    assert any(p["target_issue"] == "resource_constraint_blocker" for p in res_inf["pivot_options"])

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
    assert any(p["target_issue"] == "testability_and_falsification" for p in res_vague["pivot_options"])
    print("[PASS] test_4_infeasible_and_underspecified")


def test_5_malformed_input() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        bad_json = tmp_dir / "bad_case.json"
        bad_json.write_text("{malformed: json, missing quotes", encoding="utf-8")
        out_dir = tmp_dir / "out"

        proc = _run_cli([
            str(SCRIPTS_DIR / "score_topic.py"),
            "--case", str(bad_json),
            "--out-dir", str(out_dir),
        ])
        assert proc.returncode == 1
        result, err = read_json_file(out_dir / "result.json")
        assert err is None and isinstance(result, dict)
        assert result["status"] == "failed"
        assert result["uncertainty"]["global_novelty_claimed"] is False

        val = _run_cli([str(SCRIPTS_DIR / "validate_output.py"), "--out-dir", str(out_dir)])
        assert val.returncode == 0, f"Validator should accept honest failed bundle: {val.stdout}"

        insp = inspect_directory(tmp_dir, case_file=bad_json)
        assert insp["status"] == "error"
    print("[PASS] test_5_malformed_input")


def test_6_empty_input_and_empty_corpus() -> None:
    res_empty = evaluate_case({"case_id": "TEST-EMPTY-01"})
    assert res_empty["status"] == "insufficient_evidence"
    assert res_empty["decision_gate"] == "INSUFFICIENT_EVIDENCE"
    assert res_empty["uncertainty"]["global_novelty_claimed"] is False
    assert len(res_empty["sources"]) == 0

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
            "output_contract": {
                "type": "object",
                "required": ["case_id", "research_product", "summary"],
                "properties": {
                    "case_id": {"type": "string"},
                    "research_product": {"type": "object"},
                    "summary": {
                        "type": "object",
                        "required": ["verdict"],
                        "properties": {"verdict": {"type": "string"}},
                    },
                },
                "deliverables": {"report": "report.md"},
            },
        })

        out1 = tmp_dir / "out1"
        out1.mkdir()
        (out1 / "result.json").write_text(
            json.dumps({
                "case_id": "WRONG-ID",
                "status": "complete",
                "decision_gate": "GO",
                "scores": {
                    "novelty": 3.0,
                    "significance": 3.0,
                    "technical_feasibility": 3.0,
                    "risk_and_falsifiability": 3.0,
                    "resource_fit": 3.0,
                    "weighted_score_100": 60.0,
                },
                "corpus_boundary": {"corpus_completeness": "empty", "included_records": 0},
                "claim_assessments": [
                    {
                        "claim_id": "C1",
                        "statement": "TODO fill",
                        "coverage_status": "already_covered",
                        "evidence_anchors": [{"source_id": "GHOST-999", "locator": "p.1"}],
                    }
                ],
                "sources": [{"source_id": "REAL-1", "title": "Real Paper", "locator": "p.1"}],
                "uncertainty": {
                    "global_novelty_claimed": True,
                    "cannot_determine_items": ["We searched Google Scholar in real time to verify."],
                },
                "change_records": [],
                "summary": {},
            }),
            encoding="utf-8",
        )
        v1 = validate_output_bundle(out1, case_path=case_file)
        assert v1["ok"] is False
        joined = "\n".join(v1["errors"])
        assert "case_id mismatch" in joined
        assert "Missing output_contract required field 'research_product'" in joined
        assert "Missing nested output_contract required field 'summary.verdict'" in joined
        assert "Missing deliverable file" in joined
        assert "Fabricated/dangling citation" in joined
        assert "Fabricated live-web browsing claim" in joined
        assert "weighted_score_100=60.0 < 75.0" in joined
        assert "global_novelty_claimed=true" in joined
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
        assert item.suffix.lower() in ALLOWED_EXTENSIONS, f"Extension not in whitelist: {item}"
        raw = item.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AssertionError(f"Non-UTF-8 file found: {item}: {exc}") from exc
        assert len(raw) <= 500_000, f"File exceeds 500KB limit: {item}"
        if item.suffix == ".py":
            assert "sys.dont_write_bytecode = True" in text, f"Missing sys.dont_write_bytecode = True in {item}"
        secret_patterns = (
            "sk-" + "proj-",
            "AK" + "IA" + "0",
            "gh" + "p_",
            "BEGIN " + "PRIVATE KEY",
        )
        for secret_pat in secret_patterns:
            assert secret_pat not in text, f"Potential secret {secret_pat!r} found in {item}"
        files.append(item)
        total_bytes += len(raw)

    assert len(files) <= 16, f"Too many files ({len(files)} > 16)"
    assert total_bytes < 1_800_000, f"Total size too large ({total_bytes} >= 1.8MB)"
    assert (SKILL_ROOT / "SKILL.md").exists()
    assert (SKILL_ROOT / "SUBMISSION.md").exists()
    assert (SKILL_ROOT / "GITHUB_URL.txt").exists()

    skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_text.splitlines()
    assert 110 <= len(skill_lines) <= 165, f"SKILL.md line count {len(skill_lines)} outside [110, 165]"
    assert "/skills/weekly-skill/scripts/score_topic.py" in skill_text
    assert "/skills/weekly-skill/scripts/validate_output.py" in skill_text
    assert "python3 -B -X utf8" in skill_text

    sub_text = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("## 好任务", "## 好作品", "## 好效果"):
        assert heading in sub_text, f"SUBMISSION.md missing required section {heading!r}"

    gh_url = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    assert gh_url == EXPECTED_GITHUB_URL, f"Unexpected GITHUB_URL.txt: {gh_url!r}"
    print(f"[PASS] test_8_package_hygiene (files={len(files)}, bytes={total_bytes}, SKILL.md={len(skill_lines)} lines)")


def test_9_harbor_cwd_independent_multi_format_and_json_schema() -> None:
    """Simulate Harbor execution from /app/work with unseen case.json layout, multi-format corpus & JSON Schema."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir = root / "input"
        work_dir = root / "work"
        out_dir = root / "output"
        in_dir.mkdir()
        work_dir.mkdir()
        out_dir.mkdir()

        # Unseen nested case.json layout + JSON Schema output_contract with nested required & files
        write_json_file(
            in_dir / "case.json",
            {
                "case_id": "HARBOR-MULTIFORMAT-009",
                "scenario": {
                    "proposal_title": "Physics-Informed Neural Operators for Subsurface CO2 Plume Forecasting",
                    "discipline": "computational_geoscience",
                    "target_system": "Saline aquifer multiphase CO2 saturation fields over 50-year injection horizons",
                    "variables": {
                        "interventions": ["Fourier Neural Operator with Darcy-mass-conservation residual loss"],
                        "outcomes": ["Plume saturation L2 error", "Mass balance residual (%)"],
                        "controls": ["Matched 3D permeability realizations and Eclipse numerical simulator ground truth"],
                    },
                    "reference_methods": ["Standard data-driven FNO without physics residual", "U-Net surrogate"],
                    "central_hypothesis": "Adding Darcy-flux conservation loss cuts 50-year mass-balance drift by >= 40% under unseen injection schedules.",
                    "stop_criteria": ["Mass-balance drift reduction < 15% on held-out variable-rate injection wells"],
                    "methodology": "3D Fourier Neural Operator coupled with weak-form Darcy mass conservation penalty",
                    "datasets": "1,800 synthetic 3D multiphase CO2 reservoir simulations with variable injection rates",
                    "evaluation_metrics": "Saturation L2 error, mass balance residual, speedup vs Eclipse",
                    "novelty_claims": [
                        {
                            "id": "C1",
                            "claim": "Weak-form Darcy conservation residual inside 3D FNO stabilizes multi-decade CO2 saturation rollouts.",
                            "category": "method_innovation",
                        }
                    ],
                    "constraints": {
                        "data_availability": {"status": "verified", "note": "1,800 simulations already archived."},
                        "compute_budget": {"required": 120, "available": 300},
                        "experimental_conditions": {"status": "verified", "note": "PyTorch + Modulus installed."},
                        "time_window": {"required": 30, "available": 45},
                        "team_expertise": {"status": "verified"},
                    },
                },
                "screening_protocol": {
                    "queries": ["Fourier neural operator CO2 storage", "physics informed Darcy surrogate"],
                    "date_range": "2021-2026",
                    "databases": ["Crossref", "EuropePMC", "Local CSV"],
                    "corpus_completeness": "partial_scoped",
                },
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "research_product", "evidence_matrix", "novelty_assessment", "summary"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "research_product": {"type": "object"},
                        "evidence_matrix": {"type": "array"},
                        "novelty_assessment": {"type": "object"},
                        "summary": {
                            "type": "object",
                            "required": ["verdict", "rationale"],
                            "properties": {
                                "verdict": {"type": "string"},
                                "rationale": {"type": "string"},
                            },
                        },
                    },
                    "deliverables": {
                        "report": "/app/output/reports/summary.md",
                        "evidence_csv": "tables/evidence.csv",
                    },
                },
            },
        )
        (in_dir / "task.md").write_text("# CO2 Plume Forecasting Topic Evaluation\nEvaluate novelty and feasibility.\n", encoding="utf-8")

        # Crossref JSON source
        write_json_file(
            in_dir / "crossref_hits.json",
            {
                "status": "ok",
                "message": {
                    "items": [
                        {
                            "DOI": "10.1016/j.advwatres.2023.104512",
                            "title": ["U-FNO: An enhanced Fourier neural operator for multiphase flow"],
                            "published-print": {"date-parts": [[2023, 4]]},
                            "container-title": ["Advances in Water Resources"],
                            "author": [{"given": "Gege", "family": "Wen"}],
                            "abstract": "<jats:p>Data-driven U-FNO accelerates CO2 plume prediction on fixed injection rates without explicit mass conservation constraints.</jats:p>",
                        }
                    ]
                },
            },
        )
        # EuropePMC JSON source
        write_json_file(
            in_dir / "europepmc_hits.json",
            {
                "resultList": {
                    "result": [
                        {
                            "pmid": "39100234",
                            "title": "Benchmarking Reservoir Surrogates Under Variable Injection Schedules",
                            "pubYear": "2025",
                            "journalTitle": "Computational Geosciences",
                            "authorString": "Li H, Zhang M",
                            "abstractText": "Purely data-driven neural operators accumulate mass-balance drift under variable schedules.",
                        }
                    ]
                }
            },
        )
        # CSV source with explicit conflict
        (in_dir / "screening_table.csv").write_text(
            "source_id,title,year,method,data_corpus,conclusion,stance_toward_claim,quote_snippet\n"
            "CSV-NEG-1,Limits of Soft Physics Penalties in Multiphase Neural PDEs,2024,PINN soft PDE penalty,2D Buckley-Leverett,\"Soft penalty weights failed to enforce strict mass conservation across sharp saturation fronts\",conflicts,\"Soft residual weighting failed to prevent 8.4% mass-conservation error at shock fronts.\"\n",
            encoding="utf-8",
        )
        # BibTeX source
        (in_dir / "refs.bib").write_text(
            "@article{darcy2022,\n  title={Finite-Volume Conservative Surrogates for Porous Media},\n  author={Smith, A.},\n  year={2022},\n  journal={JCP},\n  abstract={Conservative flux layers preserve mass on 2D grids.}\n}\n",
            encoding="utf-8",
        )
        # Markdown note source
        (in_dir / "field_note.md").write_text(
            "# Field Note: Operational Reservoir Permeability Uncertainty\n\nSubsurface heterogeneity remains a key confounder for CO2 plume forecasting (2024).\n",
            encoding="utf-8",
        )

        # Execute Command 1 from work_dir (CWD-independent!)
        p1 = _run_cli(
            [
                str(SCRIPTS_DIR / "score_topic.py"),
                "--input-dir", str(in_dir),
                "--work-dir", str(work_dir),
                "--out-dir", str(out_dir),
            ],
            cwd=work_dir,
        )
        assert p1.returncode == 0, f"Command 1 failed: {p1.stderr}\n{p1.stdout}"
        assert (work_dir / "inspection.json").exists()
        assert (work_dir / "extracted").exists()

        # Execute Command 2 from work_dir
        p2 = _run_cli(
            [
                str(SCRIPTS_DIR / "validate_output.py"),
                "--out-dir", str(out_dir),
                "--case", str(in_dir / "case.json"),
            ],
            cwd=work_dir,
        )
        assert p2.returncode == 0, f"Command 2 failed: {p2.stdout}\n{p2.stderr}"

        res, err = read_json_file(out_dir / "result.json")
        assert err is None and isinstance(res, dict)
        assert res["status"] == "complete"
        assert res["corpus_boundary"]["included_records"] == 5
        assert len(res["conflicting_evidence"]) == 1
        assert res["conflicting_evidence"][0]["source_id"] == "CSV-NEG-1"
        assert isinstance(res["research_product"], dict)
        assert isinstance(res["evidence_matrix"], list) and len(res["evidence_matrix"]) == 5
        assert isinstance(res["summary"]["verdict"], str) and res["summary"]["verdict"]
        assert isinstance(res["summary"]["rationale"], str) and res["summary"]["rationale"]
        assert (out_dir / "reports" / "summary.md").exists()
        assert (out_dir / "tables" / "evidence.csv").exists()
        # Ensure JSON Schema keywords were NOT materialized as bogus files
        assert not (out_dir / "object").exists()
        assert not (out_dir / "properties.json").exists()
        assert not (out_dir / "required.json").exists()
    print("[PASS] test_9_harbor_cwd_independent_multi_format_and_json_schema")


def test_10_overrides_and_ethics_premise() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir = root / "input"
        work_dir = root / "work"
        out_dir = root / "output"
        in_dir.mkdir()
        work_dir.mkdir()
        out_dir.mkdir()

        # Clinical proposal mentioning patient EHR without ethics approval -> triggers ethics explicit_assumption
        write_json_file(
            in_dir / "case.json",
            {
                "case_id": "TEST-CLINICAL-ETHICS",
                "title": "Multimodal EHR Sepsis Early Warning for ICU Patients",
                "domain": "clinical_ai",
                "research_object": "Adult ICU patient time-series EHR trajectories",
                "key_variables": {"independent": ["Causal attention model"], "dependent": ["AUROC at 6h lead time"]},
                "baseline_comparators": ["SOFA score", "XGBoost"],
                "expected_claim": "Causal attention improves 6h sepsis AUROC by >= 0.04 across hospitals.",
                "falsification_conditions": ["External hospital AUROC gain < 0.01"],
                "method": "Temporal causal attention on multi-hospital ICU EHR vitals",
                "data_corpus": "De-identified multi-center ICU EHR cohort",
                "metrics": "AUROC, AUPRC, false alarm rate",
                "claimed_innovations": [{"claim_id": "C1", "statement": "Invariant causal attention for ICU sepsis", "claimed_type": "method_innovation"}],
                "constraints": {
                    "data_availability": "verified",
                    "compute_budget": {"required": 50, "available": 100},
                    "experimental_conditions": "verified",
                    "time_window": {"required": 30, "available": 60},
                    "team_expertise": "verified",
                },
                "prior_art": [
                    {"source_id": "CLIN-1", "title": "XGBoost Sepsis Prediction", "year": 2023, "locator": "Sec 3"},
                    {"source_id": "CLIN-2", "title": "Hospital Shift in Sepsis Alerts", "year": 2024, "locator": "Sec 4"},
                    {"source_id": "CLIN-3", "title": "Transformer ICU Benchmarks", "year": 2024, "locator": "Table 2"},
                ],
            },
        )
        # First run without overrides -> ethics triggered as explicit_assumption
        p1 = _run_cli([
            str(SCRIPTS_DIR / "score_topic.py"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
        ], cwd=work_dir)
        assert p1.returncode == 0
        res1, _ = read_json_file(out_dir / "result.json")
        assert isinstance(res1, dict)
        ethics_p = [p for p in res1["feasibility_audit"]["premises"] if p["premise"] == "ethics_and_compliance"][0]
        assert ethics_p["status"] == "explicit_assumption"
        assert res1["feasibility_audit"]["feasibility_verdict"] == "conditionally_feasible"

        # Now apply agent overrides with verified IRB approval + custom field
        ov_path = work_dir / "agent_review.json"
        write_json_file(
            ov_path,
            {
                "constraints": {
                    "ethics_and_compliance": {"status": "approved", "locator": "IRB-2026-044", "note": "IRB waiver verified."}
                },
                "custom_fields": {"reviewer_note": "Verified IRB-2026-044 in protocol appendix."},
            },
        )
        p2 = _run_cli([
            str(SCRIPTS_DIR / "score_topic.py"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--overrides", str(ov_path),
            "--out-dir", str(out_dir),
        ], cwd=work_dir)
        assert p2.returncode == 0
        res2, _ = read_json_file(out_dir / "result.json")
        assert isinstance(res2, dict)
        ethics_p2 = [p for p in res2["feasibility_audit"]["premises"] if p["premise"] == "ethics_and_compliance"][0]
        assert ethics_p2["status"] == "verified_from_input"
        assert res2["feasibility_audit"]["feasibility_verdict"] == "feasible_as_scoped"
        assert res2["reviewer_note"] == "Verified IRB-2026-044 in protocol appendix."
    print("[PASS] test_10_overrides_and_ethics_premise")


def test_11_honest_partial_on_unreadable_pdf() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        in_dir = root / "input"
        work_dir = root / "work"
        out_dir = root / "output"
        in_dir.mkdir()
        work_dir.mkdir()
        out_dir.mkdir()

        raw_case, _ = read_json_file(SKILL_ROOT / "examples" / "sample_case_novel.json")
        raw_corpus, _ = read_json_file(SKILL_ROOT / "examples" / "sample_corpus.json")
        assert isinstance(raw_case, dict) and isinstance(raw_corpus, dict)
        raw_case["case_id"] = "TEST-UNREADABLE-PDF"
        write_json_file(in_dir / "case.json", raw_case)
        write_json_file(in_dir / "corpus.json", raw_corpus)
        # Write a corrupt/unreadable PDF stub to trigger genuine extraction_unavailable
        (in_dir / "corrupt_paper.pdf").write_bytes(b"%PDF-1.4\nCORRUPT_BINARY_STREAM")

        p1 = _run_cli([
            str(SCRIPTS_DIR / "score_topic.py"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
        ], cwd=work_dir)
        assert p1.returncode == 0, p1.stderr

        p2 = _run_cli([
            str(SCRIPTS_DIR / "validate_output.py"),
            "--out-dir", str(out_dir),
            "--case", str(in_dir / "case.json"),
        ], cwd=work_dir)
        assert p2.returncode == 0, p2.stdout

        res, _ = read_json_file(out_dir / "result.json")
        assert isinstance(res, dict)
        assert res["status"] == "partial", f"Expected honest partial on unreadable PDF, got {res['status']}"
        assert any("corrupt_paper.pdf" in g for g in res["uncertainty"]["corpus_gaps"])
    print("[PASS] test_11_honest_partial_on_unreadable_pdf")


def test_12_example_output_sync() -> None:
    case_path = SKILL_ROOT / "examples" / "sample_case_novel.json"
    corpus_path = SKILL_ROOT / "examples" / "sample_corpus.json"
    sample_out_path = SKILL_ROOT / "examples" / "sample_output_novel.json"
    expected, err = read_json_file(sample_out_path)
    assert err is None and isinstance(expected, dict)

    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "out"
        p1 = _run_cli([
            str(SCRIPTS_DIR / "score_topic.py"),
            "--case", str(case_path),
            "--corpus", str(corpus_path),
            "--out-dir", str(out_dir),
        ])
        assert p1.returncode == 0
        actual, err2 = read_json_file(out_dir / "result.json")
        assert err2 is None and isinstance(actual, dict)
        assert actual == expected, "examples/sample_output_novel.json is out of sync with live score_topic.py output"
    print("[PASS] test_12_example_output_sync")


def main() -> int:
    tests = [
        test_1_novel_proposal_with_conflict,
        test_2_comprehensive_verified_go_and_threshold,
        test_3_incremental_already_covered_and_transfer,
        test_4_infeasible_and_underspecified,
        test_5_malformed_input,
        test_6_empty_input_and_empty_corpus,
        test_7_validator_rejects_violations,
        test_8_package_hygiene,
        test_9_harbor_cwd_independent_multi_format_and_json_schema,
        test_10_overrides_and_ethics_premise,
        test_11_honest_partial_on_unreadable_pdf,
        test_12_example_output_sync,
    ]
    for fn in tests:
        fn()
    print(f"ALL {len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
