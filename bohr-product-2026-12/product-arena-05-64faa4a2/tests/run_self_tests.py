#!/usr/bin/env python3
"""Offline self-test suite: normal, cross-discipline, adversarial, dynamic contract, edge, and hygiene checks."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
INTAKE_SCRIPT = SCRIPTS_DIR / "intake_extract.py"
AUDIT_SCRIPT = SCRIPTS_DIR / "audit_and_validate.py"

ALLOWED_EXTENSIONS: set[str] = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
EXPECTED_GITHUB_URL = (
    "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/"
    "bohr-product-2026-12/product-arena-05-64faa4a2"
)


def _run_cli(script: Path, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(script), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )


def test_normal_ml_pipeline_and_conflict_detection() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir = base / "input"
        work_dir = base / "work"
        out_dir = base / "output"
        in_dir.mkdir()
        work_dir.mkdir()
        out_dir.mkdir()

        (in_dir / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "ml-methods-001",
                    "domain": "machine_learning",
                    "output_contract": {
                        "required_fields": [
                            "case_id",
                            "status",
                            "deliverables",
                            "fact_source_map",
                            "parameter_table",
                            "conflicts",
                            "author_confirmations",
                            "change_records",
                            "uncertainty",
                        ],
                        "expected_artifacts": ["methods_and_experiments.md"],
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (in_dir / "task.md").write_text(
            "Write a reproducible Methods and Experiments section with parameter provenance and author confirmations.\n",
            encoding="utf-8",
        )
        (in_dir / "config.yaml").write_text(
            "training:\n"
            "  learning_rate: 3e-4\n"
            "  batch_size: 32\n"
            "  epochs: 50\n"
            "  weight_decay: 0.0001\n"
            "  optimizer: AdamW\n"
            "eval:\n"
            "  batch_size: 64\n",
            encoding="utf-8",
        )
        (in_dir / "train.log").write_text(
            "2026-10-01 INFO PyTorch 2.2.1 CUDA 12.1 GPU NVIDIA A100 80GB\n"
            "2026-10-01 INFO commit: a1b2c3d4\n"
            "2026-10-01 INFO args: lr=1e-4 batch_size=32 weight_decay=1e-4 seed=42\n"
            "2026-10-01 INFO Dataset MedBench v2.1 (n=12000 samples), stratified split 70/15/15\n"
            "2026-10-01 INFO Baseline: ResNet50 v1.5 evaluated under identical split; metric macro-F1 mean ± std\n"
            "2026-10-01 WARNING OOM observed when batch_size=64 on long sequences; early stopped at epoch=37\n",
            encoding="utf-8",
        )
        (in_dir / "run.sh").write_text(
            "#!/usr/bin/env bash\n"
            "python train.py --lr 1e-4 --batch_size 32 --seed 42\n",
            encoding="utf-8",
        )
        (in_dir / "draft.md").write_text(
            "Step 1: Preprocess images and normalize intensities.\n"
            "We trained the model with learning rate 5e-4 for 50 epochs across 3 independent runs.\n",
            encoding="utf-8",
        )

        p1 = _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=work_dir)
        assert p1.returncode == 0, f"intake failed: {p1.stderr}\n{p1.stdout}"
        manifest = json.loads((work_dir / "intake_manifest.json").read_text(encoding="utf-8"))

        # Scientific notation equivalence: weight_decay 0.0001 vs 1e-4 must NOT conflict!
        conflict_params = {c["parameter"] for c in manifest["conflicts"]}
        assert "weight_decay" not in conflict_params, f"False scientific notation conflict: {manifest['conflicts']}"
        # Real conflicts MUST be detected: learning_rate (3e-4 vs 1e-4 vs 5e-4) and epochs (50 vs 37)
        assert "learning_rate" in conflict_params, f"Missing learning_rate conflict: {manifest['conflicts']}"
        assert "epochs" in conflict_params, f"Missing epochs conflict: {manifest['conflicts']}"
        # Phase separation: train batch_size=32 vs eval.batch_size=64 must NOT falsely conflict!
        assert "batch_size" not in conflict_params, f"False train vs eval batch_size conflict: {manifest['conflicts']}"

        # Write grounded deliverable + result.json
        (out_dir / "methods_and_experiments.md").write_text(
            "# Methods and Experiments\n\n"
            "## 1. Method Steps\n"
            "- Step 1: Input raw MedBench v2.1 images, normalize intensities, output normalized tensors; stop on QC pass `[src: draft.md:1; train.log:4]`.\n"
            "- Step 2: Run training pipeline via `python train.py --lr 1e-4 --batch_size 32 --seed 42` `[src: run.sh:2]`, stopping early at epoch 37 `[src: train.log:6]`.\n\n"
            "## 2. Experimental Setup\n"
            "- Training uses batch size 32 `[src: config.yaml:3; train.log:3]`, whereas validation/evaluation uses batch size 64 `[src: config.yaml:8]`.\n"
            "- Hardware & Software: NVIDIA A100 80GB, PyTorch 2.2.1, CUDA 12.1 `[src: train.log:1]`, random seed 42 `[src: train.log:3]`, 3 independent runs `[src: draft.md:2]`.\n\n"
            "## 3. Parameters & Provenance\n"
            "- Learning rate conflict: config declares 3e-4 `[src: config.yaml:2]`, executed log records 1e-4 `[src: train.log:3]`, draft states 5e-4 `[src: draft.md:2]` `[TO_CONFIRM: learning_rate]`.\n"
            "- Epochs conflict: config/draft specify 50 epochs `[src: config.yaml:4; draft.md:2]`, while runtime early stopped at epoch 37 `[src: train.log:6]` `[TO_CONFIRM: epochs]`.\n"
            "- Weight decay is 1e-4 `[src: config.yaml:5; train.log:3]` with AdamW `[src: config.yaml:6]`.\n\n"
            "## 4. Datasets & Splits\n"
            "- MedBench v2.1 with n=12000 samples, stratified train/val/test split 70/15/15 `[src: train.log:4]`.\n\n"
            "## 5. Baselines & Controls\n"
            "- Baseline ResNet50 v1.5 evaluated on identical split using macro-F1 (mean ± std) `[src: train.log:5]`; tuning budget parity `[TO_CONFIRM: baseline compute budget]`.\n\n"
            "## 6. Reproducibility & Limitations\n"
            "- Reproducibility: git commit `a1b2c3d4` `[src: train.log:2]`, command `python train.py --lr 1e-4 --batch_size 32 --seed 42` `[src: run.sh:2]`.\n"
            "- Concrete Limitation: OOM failure occurs on long sequences when batch size reaches 64 `[src: train.log:6]`, bounding memory scalability on 80GB GPUs.\n",
            encoding="utf-8",
        )
        result_obj = {
            "case_id": "ml-methods-001",
            "status": "completed",
            "deliverables": {"methods_markdown": str(out_dir / "methods_and_experiments.md")},
            "fact_source_map": [
                {"fact_id": "F1", "claim": "PyTorch 2.2.1, CUDA 12.1, A100 80GB", "source": "train.log", "line": 1},
                {"fact_id": "F2", "claim": "MedBench v2.1, 12000 samples, stratified 70/15/15", "source": "train.log", "line": 4},
            ],
            "parameter_table": [
                {"name": "learning_rate", "value": "1e-4 (log) / 3e-4 (cfg) / 5e-4 (draft)", "unit": "-", "scope": "optimizer", "source": "train.log:3; config.yaml:2; draft.md:2", "status": "conflict"},
                {"name": "batch_size", "value": "32", "unit": "-", "scope": "training", "source": "config.yaml:3", "status": "verified"},
                {"name": "eval_batch_size", "value": "64", "unit": "-", "scope": "evaluation", "source": "config.yaml:8", "status": "verified"},
                {"name": "weight_decay", "value": "1e-4", "unit": "-", "scope": "optimizer", "source": "config.yaml:5", "status": "verified"},
                {"name": "epochs", "value": "37 (log early-stop) / 50 (cfg)", "unit": "epochs", "scope": "training", "source": "train.log:6; config.yaml:4", "status": "conflict"},
                {"name": "random_seed", "value": "42", "unit": "-", "scope": "reproducibility", "source": "train.log:3", "status": "verified"},
            ],
            "conflicts": [
                {"parameter": "learning_rate", "values": ["3e-4", "1e-4", "5e-4"], "resolution": "Flagged for author confirmation."},
                {"parameter": "epochs", "values": ["50", "37"], "resolution": "Flagged config max epochs vs early-stopped epoch."},
            ],
            "author_confirmations": [
                {"id": "Q1", "topic": "learning_rate & epochs", "question": "Confirm which run produced final metrics."},
                {"id": "Q2", "topic": "baseline budget parity", "question": "Confirm whether ResNet50 v1.5 used identical tuning budget."},
            ],
            "change_records": [
                {"change_id": "CHG-01", "action": "conflict_flagged", "before": "draft.md:2 claimed lr=5e-4", "after": "Aligned all 3 sources and added Q1."}
            ],
            "uncertainty": ["Baseline tuning budget parity is not recorded in train.log."],
        }
        (out_dir / "result.json").write_text(json.dumps(result_obj, indent=2), encoding="utf-8")

        p2 = _run_cli(
            AUDIT_SCRIPT,
            ["--work-dir", str(work_dir), "--output-dir", str(out_dir), "--strict"],
            cwd=work_dir,
        )
        assert p2.returncode == 0, f"audit failed unexpectedly: {p2.stdout}\n{p2.stderr}"
        rep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        assert rep["passed"] is True
        assert rep["error_count"] == 0, f"Unexpected errors: {rep['errors']}"
        assert rep["warning_count"] == 0, f"Unexpected warnings: {rep['warnings']}"
        assert rep["metrics"]["conflicts_addressed"] == rep["metrics"]["conflicts_total"]


def test_cross_discipline_wetlab_protocol() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
        in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()

        (in_dir / "case.json").write_text(
            json.dumps({"case_id": "chem-assay-02", "output_contract": ["case_id", "status", "deliverables", "parameter_table", "uncertainty"]}),
            encoding="utf-8",
        )
        (in_dir / "protocol_notes.txt").write_text(
            "Step 1: Prepare phosphate buffer at pH 7.4 and equilibrate at temperature 37 °C.\n"
            "Step 2: Measure absorbance on HPLC Agilent 1260 across 3 independent replicates (n=24 samples).\n"
            "Control group: blank solvent control; statistical comparison via Wilcoxon test (p-value < 0.05).\n"
            "Caveat: baseline drift occurs above 40 °C causing signal degradation.\n",
            encoding="utf-8",
        )

        p1 = _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)
        assert p1.returncode == 0, p1.stderr
        manifest = json.loads((work_dir / "intake_manifest.json").read_text(encoding="utf-8"))
        cnames = {p["canonical_name"] for p in manifest["parameters"]}
        assert "ph" in cnames and "temperature" in cnames, f"Wet-lab params missed: {cnames}"
        assert manifest["six_pillar_pre_audit"]["experimental_setup"]["hardware_found"] is True

        (out_dir / "methods.md").write_text(
            "# Methods\n"
            "Step 1: Input buffer reagents, set pH 7.4 and temperature 37 °C, output equilibrated buffer `[src: protocol_notes.txt:1]`.\n"
            "Step 2: Experimental setup uses HPLC Agilent 1260 across 3 replicates on dataset of n=24 samples; split strategy N/A `[TO_CONFIRM: reagent lot/version]` `[src: protocol_notes.txt:2]`.\n"
            "Control group uses blank solvent baseline with Wilcoxon statistical metric `[src: protocol_notes.txt:3]`.\n"
            "Reproducibility & Limitation: failure mode due to thermal baseline drift above 40 °C `[src: protocol_notes.txt:4]`.\n",
            encoding="utf-8",
        )
        (out_dir / "result.json").write_text(
            json.dumps(
                {
                    "case_id": "chem-assay-02",
                    "status": "partial",
                    "deliverables": ["methods.md"],
                    "parameter_table": [
                        {"name": "ph", "value": "7.4", "unit": "-", "source": "protocol_notes.txt:1", "status": "verified"},
                        {"name": "temperature", "value": "37 °C", "unit": "°C", "source": "protocol_notes.txt:1", "status": "verified"},
                    ],
                    "uncertainty": ["Reagent batch version and calibration command absent from protocol_notes.txt."],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        p2 = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir), "--strict"], cwd=base)
        assert p2.returncode == 0, p2.stdout


def test_adversarial_hallucinated_source_and_line_bounds() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
        in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()

        (in_dir / "case.json").write_text(json.dumps({"case_id": "adv-01"}), encoding="utf-8")
        (in_dir / "config.yaml").write_text("learning_rate: 1e-4\nbatch_size: 16\n", encoding="utf-8")
        _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)

        (out_dir / "methods.md").write_text(
            "We used lr=1e-4 `[src: ghost_file.yaml:5]` and batch size 16 `[src: config.yaml:99]`.\n",
            encoding="utf-8",
        )
        (out_dir / "result.json").write_text(
            json.dumps({"case_id": "adv-01", "status": "completed", "deliverables": ["methods.md"]}),
            encoding="utf-8",
        )
        p2 = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir), "--strict"], cwd=base)
        assert p2.returncode == 1, "Expected hard failure on hallucinated file & out-of-bounds line"
        rep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        err_codes = {e["code"] for e in rep["errors"]}
        assert "unknown_source_file" in err_codes, err_codes
        assert "invalid_source_line" in err_codes, err_codes


def test_adversarial_param_table_mismatch_and_ungrounded_prose() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
        in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()

        (in_dir / "case.json").write_text(json.dumps({"case_id": "adv-02"}), encoding="utf-8")
        (in_dir / "config.yaml").write_text("learning_rate: 3e-4\nbatch_size: 32\n", encoding="utf-8")
        _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)

        # Prose invents batch size 256 (ungrounded!) and table mis-copies learning_rate as 0.05 citing config.yaml
        (out_dir / "methods.md").write_text(
            "We trained with batch size 256 and learning rate 3e-4 `[src: config.yaml:1]`.\n",
            encoding="utf-8",
        )
        (out_dir / "result.json").write_text(
            json.dumps(
                {
                    "case_id": "adv-02",
                    "status": "completed",
                    "deliverables": ["methods.md"],
                    "parameter_table": [
                        {"name": "learning_rate", "value": "0.05", "source": "config.yaml:1", "status": "verified"},
                        {"name": "batch_size", "value": "32", "source": "config.yaml:2", "status": "verified"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        p2 = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir), "--strict"], cwd=base)
        assert p2.returncode == 1
        rep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        assert any(e["code"] == "param_table_source_mismatch" for e in rep["errors"]), rep["errors"]
        warn_codes = {w["code"] for w in rep["warnings"]}
        assert "ungrounded_prose_number" in warn_codes, warn_codes
        assert "prose_table_mismatch" in warn_codes, warn_codes


def test_adversarial_unaddressed_conflict_strict_gate() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
        in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()

        (in_dir / "case.json").write_text(json.dumps({"case_id": "adv-03"}), encoding="utf-8")
        (in_dir / "config.yaml").write_text("learning_rate: 3e-4\n", encoding="utf-8")
        (in_dir / "train.log").write_text("INFO lr=1e-4\n", encoding="utf-8")
        _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)

        # Silently pick 1e-4 and ignore 3e-4 conflict!
        (out_dir / "methods.md").write_text("We used lr=1e-4 `[src: train.log:1]`.\n", encoding="utf-8")
        (out_dir / "result.json").write_text(
            json.dumps({"case_id": "adv-03", "status": "completed", "deliverables": ["methods.md"]}),
            encoding="utf-8",
        )
        p2 = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir), "--strict"], cwd=base)
        assert p2.returncode == 1, "Strict gate must reject silently ignored high-severity conflict"
        rep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        assert any(e["code"] == "unaddressed_high_conflict" for e in rep["errors"]), rep["errors"]


def test_non_finite_json_rejected() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
        in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()

        (in_dir / "case.json").write_text(json.dumps({"case_id": "nan-01"}), encoding="utf-8")
        _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)

        (out_dir / "result.json").write_text('{"case_id": "nan-01", "status": "completed", "score": NaN}\n', encoding="utf-8")
        p2 = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir), "--strict"], cwd=base)
        assert p2.returncode == 1
        rep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        assert any(e["code"] == "invalid_result_json" for e in rep["errors"])


def test_dynamic_output_contract_variants() -> None:
    variants = [
        # 1. JSON Schema style
        {
            "case_id": "dyn-schema",
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "methods_markdown", "provenance_ledger"],
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string"},
                    "methods_markdown": {"type": "string"},
                    "provenance_ledger": {"type": "array"},
                },
            },
        },
        # 2. Flat dict style
        {
            "case_id": "dyn-flat",
            "output_contract": {
                "case_id": "string",
                "status": "completed|partial|failed",
                "revised_section": "markdown string",
                "open_questions": "list",
            },
        },
        # 3. List style
        {
            "case_id": "dyn-list",
            "output_contract": ["case_id", "status", "custom_table", "diff_summary"],
        },
    ]

    for spec in variants:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
            in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()
            (in_dir / "case.json").write_text(json.dumps(spec), encoding="utf-8")
            (in_dir / "notes.txt").write_text("epochs: 10\n", encoding="utf-8")
            _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)

            # Missing custom fields must fail
            (out_dir / "result.json").write_text(json.dumps({"case_id": spec["case_id"], "status": "partial"}), encoding="utf-8")
            p_fail = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir)], cwd=base)
            assert p_fail.returncode == 1, f"Missing contract fields should fail for {spec['case_id']}"

            # Populating from skeleton must pass
            skel = json.loads((work_dir / "result_skeleton.json").read_text(encoding="utf-8"))
            (out_dir / "result.json").write_text(json.dumps(skel), encoding="utf-8")
            p_ok = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir)], cwd=base)
            assert p_ok.returncode == 0, f"Skeleton matching contract should pass for {spec['case_id']}: {p_ok.stdout}"


def test_edge_and_malformed_inputs() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        in_dir, work_dir, out_dir = base / "in", base / "work", base / "out"
        in_dir.mkdir(); work_dir.mkdir(); out_dir.mkdir()

        # Case with misleading domain label, missing referenced file, empty file, binary blob, scanned PDF stub
        (in_dir / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "edge-01",
                    "domain": "wrong_astrophysics_label",
                    "materials": ["missing_log.log", "empty.txt", "scan.pdf", "blob.bin"],
                }
            ),
            encoding="utf-8",
        )
        (in_dir / "empty.txt").write_text("", encoding="utf-8")
        (in_dir / "blob.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR")
        # Minimal PDF header without text layer (triggers ocr_required or pdf_extractor_unavailable_or_scanned)
        (in_dir / "scan.pdf").write_bytes(b"%PDF-1.4\n" + b"0" * 300 + b"\n%%EOF\n")

        p1 = _run_cli(INTAKE_SCRIPT, ["--input-dir", str(in_dir), "--work-dir", str(work_dir)], cwd=base)
        assert p1.returncode == 0, p1.stderr
        manifest = json.loads((work_dir / "intake_manifest.json").read_text(encoding="utf-8"))
        codes = {a["code"] for a in manifest["anomalies"]}
        assert "missing_material" in codes, codes
        assert "empty_file" in codes, codes
        assert "binary_material" in codes, codes
        assert "ocr_required" in codes or "pdf_read_error" in codes, codes
        assert manifest["contract_plan"]["metadata_labels"]["domain"] == "wrong_astrophysics_label"

        # Test Office deliverable without preview triggers warning
        (out_dir / "methods.docx").write_bytes(b"PK\x03\x04fake-docx")
        (out_dir / "result.json").write_text(
            json.dumps({"case_id": "edge-01", "status": "partial", "deliverables": ["methods.docx"], "uncertainty": ["Scanned PDF needs OCR"]}),
            encoding="utf-8",
        )
        p2 = _run_cli(AUDIT_SCRIPT, ["--work-dir", str(work_dir), "--output-dir", str(out_dir)], cwd=base)
        assert p2.returncode == 0, p2.stdout
        rep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        assert any(w["code"] == "missing_rendered_preview" for w in rep["warnings"]), rep["warnings"]

        # Test broken case.json does not crash intake_extract.py
        bad_in = base / "bad_in"
        bad_work = base / "bad_work"
        bad_in.mkdir(); bad_work.mkdir()
        (bad_in / "case.json").write_text("{broken json", encoding="utf-8")
        p3 = _run_cli(INTAKE_SCRIPT, ["--input-dir", str(bad_in), "--work-dir", str(bad_work)], cwd=base)
        assert p3.returncode == 0, p3.stderr
        bad_m = json.loads((bad_work / "intake_manifest.json").read_text(encoding="utf-8"))
        assert any(a["code"] == "malformed_input" for a in bad_m["anomalies"])


def test_package_hygiene() -> None:
    files: list[Path] = []
    total_size = 0
    secret_re = re.compile(
        r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|BEGIN\s+(?:RSA|EC|OPENSSH)\s+PRIVATE\s+KEY)"
    )

    for root, dirs, fnames in os.walk(SKILL_ROOT):
        assert "__pycache__" not in dirs, f"__pycache__ found under {root}"
        for d in dirs:
            dp = Path(root) / d
            assert not dp.is_symlink(), f"Symlink dir found: {dp}"
        for fn in fnames:
            fp = Path(root) / fn
            assert not fp.is_symlink(), f"Symlink file found: {fp}"
            ext = fp.suffix.lower()
            assert ext in ALLOWED_EXTENSIONS, f"Disallowed extension {ext} on {fp}"
            raw = fp.read_bytes()
            assert b"\x00" not in raw, f"Binary null byte found in {fp}"
            size = len(raw)
            assert size <= 500_000, f"File exceeds 500KB: {fp} ({size} bytes)"
            total_size += size
            text = raw.decode("utf-8")  # Must be strict UTF-8
            if fp != Path(__file__).resolve():
                assert not secret_re.search(text), f"Secret pattern detected in {fp}"
            if ext == ".py":
                assert "sys.dont_write_bytecode = True" in text, f"Missing dont_write_bytecode in {fp}"
            files.append(fp)

    assert 5 <= len(files) <= 45, f"File count out of range: {len(files)}"
    assert total_size < 1_800_000, f"Total package size >= 1.8MB: {total_size}"

    # Validate SKILL.md YAML frontmatter & length
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_md.splitlines()
    assert 120 <= len(skill_lines) <= 200, f"SKILL.md length {len(skill_lines)} outside 120-200 target"
    assert skill_lines[0].strip() == "---", "SKILL.md must start with YAML frontmatter ---"
    fm_end = skill_lines.index("---", 1)
    fm_text = "\n".join(skill_lines[1:fm_end])
    assert re.search(r"^name:\s+\S+", fm_text, re.MULTILINE), "Missing name in SKILL.md frontmatter"
    assert re.search(r"^description:\s+", fm_text, re.MULTILINE), "Missing description in SKILL.md frontmatter"

    # Validate SUBMISSION.md exact 3 H2 sections
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    h2s = re.findall(r"^##\s+(.+?)\s*$", sub_md, re.MULTILINE)
    assert h2s == ["好任务", "好作品", "好效果"], f"SUBMISSION.md H2 sections mismatch: {h2s}"

    # Validate GITHUB_URL.txt exact line 1
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert gh_lines and gh_lines[0] == EXPECTED_GITHUB_URL, f"GITHUB_URL.txt line 1 mismatch: {gh_lines}"


def main() -> int:
    tests: list[tuple[str, Callable[[], None]]] = [
        ("normal_ml_pipeline_and_conflict_detection", test_normal_ml_pipeline_and_conflict_detection),
        ("cross_discipline_wetlab_protocol", test_cross_discipline_wetlab_protocol),
        ("adversarial_hallucinated_source_and_line_bounds", test_adversarial_hallucinated_source_and_line_bounds),
        ("adversarial_param_table_mismatch_and_ungrounded_prose", test_adversarial_param_table_mismatch_and_ungrounded_prose),
        ("adversarial_unaddressed_conflict_strict_gate", test_adversarial_unaddressed_conflict_strict_gate),
        ("non_finite_json_rejected", test_non_finite_json_rejected),
        ("dynamic_output_contract_variants", test_dynamic_output_contract_variants),
        ("edge_and_malformed_inputs", test_edge_and_malformed_inputs),
        ("package_hygiene", test_package_hygiene),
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
