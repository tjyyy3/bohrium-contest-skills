#!/usr/bin/env python3
"""Exhaustive offline self-test suite for research-library-classifier (challenge-666fefb0).

Tests covered:
  1. Multi-domain scholarly batch (MD, BibTeX, RIS, JSON, CSV, synthetic PDF, synthetic DOCX)
  2. Multi-label cross-disciplinary assignment with provenance
  3. Boundary-ambiguous document detection & calibrated confidence reduction
  4. Out-of-domain / unclassifiable quarantine (never forced into wrong domain)
  5. Misleading filename vs. actual content conflict guard
  6. 4-tier deduplication & version lineage:
     - exact SHA-256 duplicate vs. preprint vs. revised manuscript vs. published VoR
     - supplementary material & dataset preserved as linked companions (never archived as dup)
     - same-basename collision across folders for unrelated distinct works
     - administrative version notes + --overrides JSON integration
  7. Malformed & edge-case inputs:
     - empty input directory
     - zero-byte file
     - truncated/corrupted PDF
     - text/HTML spoofed as .pdf
     - encrypted PDF (/Encrypt dictionary)
     - scanned image-only PDF with zero text layer (ocr_needed=True)
     - malformed JSON
     - GBK-encoded Chinese file + mojibake warning detection
     - missing metadata graceful degradation (zero hallucinated metadata)
     - long CJK + forbidden Windows/POSIX filename sanitization
  8. Reversible execution: apply_plan (dry-run, copy, --resume, move) + rollback_plan with SHA-256 verification
  9. Strict idempotency across repeated runs
 10. Search & audit CLI (query_index.py) with provenance citations
 11. Harbor case.json output_contract passthrough & validate_output.py enforcement
 12. Package hygiene & submission constraints (<=45 files, <1.8MB, UTF-8 text only, no binaries/pycache/secrets)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import apply_plan
import classify_organize
import inventory_extract
import query_index
import rollback_plan
import validate_output
from text_extractors import sha256_file


def make_minimal_pdf(text_lines: list[str], title: str | None = None, author: str | None = None, encrypted: bool = False, image_only: bool = False) -> bytes:
    """Construct a minimal valid PDF byte stream purely in memory for testing."""
    objs: list[bytes] = []
    # Obj 1: Catalog
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    # Obj 2: Pages
    objs.append(b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n")
    # Obj 3: Page
    if image_only:
        objs.append(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /XObject << /Im0 4 0 R >> >> >>\nendobj\n")
        objs.append(b"4 0 obj\n<< /Type /XObject /Subtype /Image /Width 10 /Height 10 >>\nstream\n0000000000\nendstream\nendobj\n")
    else:
        objs.append(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>\nendobj\n")
        ops = ["BT"]
        for line in text_lines:
            esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({esc}) Tj")
        ops.append("ET")
        stream_raw = "\n".join(ops).encode("latin-1", errors="ignore")
        compressed = zlib.compress(stream_raw)
        objs.append(
            f"4 0 obj\n<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + compressed
            + b"\nendstream\nendobj\n"
        )

    info_parts = []
    if title:
        info_parts.append(f"/Title ({title})")
    if author:
        info_parts.append(f"/Author ({author})")
    objs.append(f"5 0 obj\n<< {' '.join(info_parts)} >>\nendobj\n".encode("latin-1", errors="ignore"))

    trailer_extra = b" /Encrypt 6 0 R" if encrypted else b""
    if encrypted:
        objs.append(b"6 0 obj\n<< /Filter /Standard /V 2 /R 3 >>\nendobj\n")

    body = b"%PDF-1.4\n" + b"".join(objs) + b"trailer\n<< /Root 1 0 R /Info 5 0 R" + trailer_extra + b" >>\n%%EOF\n"
    return body


def make_minimal_docx(path: Path, paragraphs: list[str], title: str = "", creator: str = "") -> None:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
        + "</w:body></w:document>"
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title><dc:creator>{creator}</dc:creator>"
        "</cp:coreProperties>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("docProps/core.xml", core_xml)


def run_cli_capture(fn, argv: list[str]) -> tuple[int, str]:
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = fn(argv)
    return rc, buf.getvalue()


def test_1_to_7_full_corpus_and_edge_cases() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir = root / "input_lib"
        out_dir = root / "out"
        org_dir = root / "organized"
        in_dir.mkdir()
        (in_dir / "folder_a").mkdir()
        (in_dir / "folder_b").mkdir()

        # 1. Published VoR (Multi-label: Materials + AI/ML)
        vor_content = """---
title: "Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis"
authors:
  - "Zhang, Wei"
  - "Li, Qian"
year: 2025
journal: "Nature Catalysis"
doi: "10.1038/s41929-025-01234-5"
keywords:
  - "graph neural network"
  - "machine learning"
  - "electrocatalysis"
  - "interatomic potential"
  - "density functional theory"
---
# Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis
Version of Record. Published online in Nature Catalysis, Volume 8, pp. 110-122 (2025).
## Abstract
We combine deep learning graph neural networks with density functional theory (DFT) and molecular dynamics to discover high-activity battery and catalyst surfaces with low overpotential.
"""
        (in_dir / "folder_a" / "paper_vor.md").write_text(vor_content, encoding="utf-8")
        # Exact byte duplicate in another folder with same basename!
        (in_dir / "folder_b" / "paper_vor.md").write_text(vor_content, encoding="utf-8")

        # 2. Earlier Preprint of same paper (arXiv v1)
        (in_dir / "arxiv_2408_05555v1.md").write_text(
            "Title: Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis\n"
            "Authors: Wei Zhang; Qian Li\n"
            "Year: 2024\n"
            "arXiv: 2408.05555v1\n"
            "Preprint version not peer-reviewed (arXiv:2408.05555v1).\n"
            "Abstract: Graph neural network interatomic potential trained on DFT for electrocatalysis.\n",
            encoding="utf-8",
        )

        # 3. Supplementary material linked to same paper (MUST NOT be archived as duplicate!)
        (in_dir / "SI_catalysis_benchmarks.csv").write_text(
            "catalyst,overpotential_mV,dft_energy_eV,note\n"
            "PtNi,24.5,-112.4,Table S1 Supplementary Information for Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis\n",
            encoding="utf-8",
        )

        # 4. Synthetic real PDF (valid, FlateDecode text stream, published biomedicine paper)
        (in_dir / "clinical_protein_2023.pdf").write_bytes(
            make_minimal_pdf(
                [
                    "Title: Single-Cell Transcriptomics of Tumor Antibody Biomarkers",
                    "Authors: Maria Gomez; John Patel",
                    "Year: 2023",
                    "Journal: Nature Medicine",
                    "DOI: 10.1038/s41591-023-07777-8",
                    "Published online in Nature Medicine Volume 29 pp. 50-61.",
                    "Abstract: Single-cell transcriptomics and protein biomarker analysis across clinical trial tumor patient cohorts.",
                ],
                title="Single-Cell Transcriptomics of Tumor Antibody Biomarkers",
                author="Maria Gomez; John Patel",
            )
        )

        # 5. Synthetic DOCX (revised manuscript of a physics paper)
        make_minimal_docx(
            in_dir / "superconductor_rev2.docx",
            [
                "Title: Topological Superconductor Qubit Hamiltonian Stability",
                "Authors: Kenji Sato; Elena Novak",
                "Year: 2024",
                "Revised Manuscript R2 for Physical Review Letters.",
                "Abstract: We analyze topological superconductor spin entanglement and quantum qubit Hamiltonian coherence.",
            ],
            title="Topological Superconductor Qubit Hamiltonian Stability",
            creator="Kenji Sato",
        )

        # 6. Misleading filename test: named quantum_physics_2025.txt, actually 2022 climate/carbon note!
        (in_dir / "quantum_physics_2025.txt").write_text(
            "Title: Global Carbon Emissions and Ocean Atmosphere Climate Feedbacks\n"
            "Authors: A. Rivera; B. Okafor\n"
            "Year: 2022\n"
            "Journal: Nature Climate Change\n"
            "Abstract: Remote sensing of atmosphere aerosol, carbon capture, hydrology, and climate emissions across ocean ecosystems.\n",
            encoding="utf-8",
        )

        # 7. Boundary-ambiguous document (equal strong evidence in Physics AND Math/Stats)
        (in_dir / "ambiguous_pde_quantum.txt").write_text(
            "Title: Stochastic Partial Differential Equations for Quantum Spin Hamiltonians\n"
            "Authors: D. Cho\n"
            "Year: 2024\n"
            "Keywords: partial differential equation, theorem, bayesian, quantum, hamiltonian, spin\n"
            "Abstract: We prove a theorem on stochastic pde optimization and quantum hamiltonian topological spin dynamics.\n",
            encoding="utf-8",
        )

        # 8. Out-of-domain / unclassifiable document
        (in_dir / "grocery_packing_list.txt").write_text(
            "Monday errand list:\n- buy apples, bread, coffee filters\n- pick up dry cleaning at 5pm\n",
            encoding="utf-8",
        )

        # 9. Same-basename collision across two folders representing UNRELATED distinct works!
        (in_dir / "folder_a" / "notes.md").write_text(
            "# Robotic Manipulator SLAM Control Notes\n"
            "Authors: H. Tanaka\n"
            "Year: 2024\n"
            "Discussion of autonomous vehicle robotics manipulator actuator sensor and SLAM control theory.\n",
            encoding="utf-8",
        )
        (in_dir / "folder_b" / "notes.md").write_text(
            "# Econometrics and Causal Inference Policy Seminar\n"
            "Authors: S. Muller\n"
            "Year: 2023\n"
            "Discussion of economics econometrics causal inference labor market inequality and science policy governance.\n",
            encoding="utf-8",
        )

        # 10. Administrative version note + alias file
        (in_dir / "doc_alias_07.txt").write_text(
            "Working draft manuscript on lithium-ion solid-state electrolyte catalyst synthesis and xrd characterization.\n",
            encoding="utf-8",
        )
        (in_dir / "version_notes.txt").write_text(
            "# Administrative Version Notes\n"
            "- folder_a/paper_vor.md supersedes arxiv_2408_05555v1.md as published VoR.\n"
            "- doc_alias_07.txt is an alias of folder_a/paper_vor.md (early bench draft).\n",
            encoding="utf-8",
        )

        # 11. BibTeX & RIS bibliography files
        (in_dir / "library_export.bib").write_text(
            "@article{zhang2025eq,\n  title={Equivariant GNN},\n  author={Zhang, Wei},\n  journal={Nature Catalysis},\n  year={2025},\n  doi={10.1038/s41929-025-01234-5}\n}\n",
            encoding="utf-8",
        )
        (in_dir / "refs.ris").write_text(
            "TY  - JOUR\nTI  - Climate Carbon Flux\nAU  - Rivera, A.\nPY  - 2022\nER  -\n",
            encoding="utf-8",
        )

        # 12. Malformed & special edge cases
        (in_dir / "zero_bytes.pdf").write_bytes(b"")
        (in_dir / "truncated_corrupt.pdf").write_bytes(b"%PDF-1.7\n1 0 obj << /Broken")
        (in_dir / "html_spoofed.pdf").write_text("<!DOCTYPE html><html><body>403 Paywall</body></html>", encoding="utf-8")
        (in_dir / "encrypted_secret.pdf").write_bytes(make_minimal_pdf(["Secret"], encrypted=True))
        (in_dir / "scanned_no_text.pdf").write_bytes(make_minimal_pdf([], image_only=True))
        (in_dir / "broken_meta.json").write_text("{not valid json", encoding="utf-8")

        # 13. GBK-encoded Chinese file + long CJK/special chars title
        gbk_text = (
            "标题：基于深度学习与密度泛函理论的新型钙钛矿电催化剂研究：从头计算/实验表征*分析\n"
            "作者：王磊、赵敏\n"
            "年份：2024\n"
            "摘要：本文采用深度学习神经网络结合密度泛函理论(DFT)研究钙钛矿电催化剂的过电位与晶体结构。\n"
        )
        (in_dir / "chinese_gbk_paper.txt").write_bytes(gbk_text.encode("gbk"))

        # 14. Mojibake artifact file
        (in_dir / "mojibake_sample.txt").write_text(
            "Title: Catalyst Study with Mojibake Ã©â€™ï¼\n"
            "Abstract: Electrocatalysis catalyst synthesis with density functional theory and spectroscopy Ã©â€™Ã¼.\n",
            encoding="utf-8",
        )

        # Harbor case.json mock with custom output_contract fields
        case_json = root / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "test-case-full-001",
                    "output_contract": {"required_fields": ["case_id", "status", "catalog", "work_groups"]},
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Step 1: Inventory
        inv_path = root / "inventory.json"
        rc, _ = run_cli_capture(inventory_extract.main, ["--input-dir", str(in_dir), "--out", str(inv_path)])
        assert rc == 0, "inventory_extract failed"

        # Step 2: Classify & Organize
        rc, _ = run_cli_capture(
            classify_organize.main,
            ["--inventory", str(inv_path), "--out-dir", str(out_dir), "--case-json", str(case_json)],
        )
        assert rc == 0, "classify_organize failed"

        result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        by_rel = {it["source_relpath"]: it for it in result["materials_result"]["catalog"]}

        # Verify total conservation (23 files)
        assert result["summary"]["total_input_files"] == 23, f"Expected 23 files, got {result['summary']['total_input_files']}"
        assert result["case_id"] == "test-case-full-001"
        assert "catalog" in result and "work_groups" in result

        # Check multi-label on paper_vor.md
        vor_a = by_rel["folder_a/paper_vor.md"]
        vor_b = by_rel["folder_b/paper_vor.md"]
        cats_vor = {vor_a["classification"]["primary_category"]} | {s["id"] for s in vor_a["classification"]["secondary_categories"]}
        assert {"materials_chemistry", "ai_ml"}.issubset(cats_vor), f"Expected multi-label materials+ai_ml, got {cats_vor}"
        assert vor_a["version_lineage"]["retention_decision"] == "retain_primary"
        assert vor_b["version_lineage"]["retention_decision"] == "archive_exact_duplicate"
        assert vor_b["deduplication"]["duplicate_status"] == "exact_duplicate_archived"

        # Check preprint archived as superseded & SI preserved as linked companion
        pre = by_rel["arxiv_2408_05555v1.md"]
        si = by_rel["SI_catalysis_benchmarks.csv"]
        assert pre["version_lineage"]["version_stage"] == "preprint"
        assert pre["version_lineage"]["retention_decision"] == "archive_superseded_version"
        assert pre["version_lineage"]["work_group_id"] == vor_a["version_lineage"]["work_group_id"]
        assert si["version_lineage"]["version_stage"] == "supplementary"
        assert si["version_lineage"]["retention_decision"] == "keep_linked_companion"
        assert si["version_lineage"]["work_group_id"] == vor_a["version_lineage"]["work_group_id"]

        # Check admin note linked doc_alias_07.txt into the same work group
        alias = by_rel["doc_alias_07.txt"]
        assert alias["version_lineage"]["work_group_id"] == vor_a["version_lineage"]["work_group_id"], "Admin note alias link failed"

        # Check PDF & DOCX pure-Python extraction
        pdf_rec = by_rel["clinical_protein_2023.pdf"]
        assert pdf_rec["classification"]["primary_category"] == "biomedicine_life_sciences"
        assert pdf_rec["metadata"]["doi"] == "10.1038/s41591-023-07777-8"
        assert pdf_rec["metadata"]["year"] == 2023
        docx_rec = by_rel["superconductor_rev2.docx"]
        assert docx_rec["classification"]["primary_category"] == "physics_astronomy"
        assert docx_rec["version_lineage"]["version_stage"] == "revised_manuscript"

        # Check misleading filename guard
        mislead = by_rel["quantum_physics_2025.txt"]
        assert mislead["classification"]["primary_category"] == "earth_environment_energy", f"Misleading filename fooled classifier: {mislead['classification']}"
        assert mislead["classification"]["filename_content_conflict"] is True
        assert mislead["metadata"]["year"] == 2022  # From actual content, NOT 2025 filename!

        # Check boundary ambiguity
        ambig = by_rel["ambiguous_pde_quantum.txt"]
        assert ambig["classification"]["ambiguous_boundary"] is True, f"Ambiguity not flagged: {ambig['classification']}"
        assert ambig["status"] == "needs_review_ambiguous"

        # Check out-of-domain quarantine
        oos = by_rel["grocery_packing_list.txt"]
        assert oos["classification"]["primary_category"] == "unclassified"
        assert oos["classification"]["out_of_scope"] is True
        assert "authors" in oos["missing_fields"] and oos["metadata"]["authors"] is None

        # Check same-filename distinct works collision resolved without overwrite
        na = by_rel["folder_a/notes.md"]
        nb = by_rel["folder_b/notes.md"]
        assert na["classification"]["primary_category"] == "engineering_robotics"
        assert nb["classification"]["primary_category"] == "social_policy_management"
        assert na["directory_placement"]["target_relpath"] != nb["directory_placement"]["target_relpath"]
        assert any(c["conflict_type"] == "same_filename_distinct_works" for c in result["materials_result"]["conflict_resolutions"])

        # Check edge-case quarantine states
        assert by_rel["zero_bytes.pdf"]["status"] == "quarantined_corrupted"
        assert by_rel["truncated_corrupt.pdf"]["status"] == "quarantined_corrupted"
        assert by_rel["html_spoofed.pdf"]["status"] == "quarantined_corrupted"
        assert by_rel["html_spoofed.pdf"]["file_type"]["extension_mismatch_warning"] is not None
        assert by_rel["encrypted_secret.pdf"]["status"] == "quarantined_encrypted"
        assert by_rel["scanned_no_text.pdf"]["status"] == "quarantined_ocr_needed"
        assert by_rel["scanned_no_text.pdf"]["file_type"]["ocr_needed"] is True
        assert by_rel["broken_meta.json"]["status"] == "quarantined_corrupted"

        # Check GBK Chinese decoding & safe filename sanitization (no illegal chars)
        gbk_rec = by_rel["chinese_gbk_paper.txt"]
        assert gbk_rec["file_type"]["encoding"] in {"gb18030", "gbk"}
        assert gbk_rec["classification"]["primary_category"] in {"materials_chemistry", "ai_ml"}
        tfn = gbk_rec["directory_placement"]["target_filename"]
        assert not re.search(r'[<>:"/\\|?*]', tfn), f"Illegal char in sanitized filename: {tfn}"
        assert len(tfn) <= 110

        # Check mojibake warning
        moji = by_rel["mojibake_sample.txt"]
        assert moji["file_type"]["encoding_warnings"], "Mojibake warning should be raised"

        # Check --overrides support
        ov_path = root / "overrides.json"
        ov_path.write_text(
            json.dumps(
                {
                    "files": {
                        "doc_alias_07.txt": {
                            "metadata": {"year": 2023},
                            "provenance_source": "version_notes.txt",
                            "provenance_quote": "Bench draft dated 2023",
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        out_dir_ov = root / "out_ov"
        rc, _ = run_cli_capture(
            classify_organize.main,
            ["--inventory", str(inv_path), "--out-dir", str(out_dir_ov), "--overrides", str(ov_path)],
        )
        assert rc == 0
        res_ov = json.loads((out_dir_ov / "result.json").read_text(encoding="utf-8"))
        ov_rec = {it["source_relpath"]: it for it in res_ov["materials_result"]["catalog"]}["doc_alias_07.txt"]
        assert ov_rec["metadata"]["year"] == 2023
        assert ov_rec["metadata_provenance"]["year"]["method"] == "explicit_override"

        # Step 3: apply_plan dry-run -> copy -> resume -> validate -> rollback!
        rc, _ = run_cli_capture(
            apply_plan.main,
            ["--plan", str(out_dir / "result.json"), "--source-dir", str(in_dir), "--target-dir", str(org_dir), "--mode", "dry-run"],
        )
        assert rc == 0 and not org_dir.exists()

        rc, _ = run_cli_capture(
            apply_plan.main,
            ["--plan", str(out_dir / "result.json"), "--source-dir", str(in_dir), "--target-dir", str(org_dir), "--mode", "copy"],
        )
        assert rc == 0 and org_dir.exists()

        # Resume should skip all 23 already-present files cleanly
        rc, resume_out = run_cli_capture(
            apply_plan.main,
            ["--plan", str(out_dir / "result.json"), "--source-dir", str(in_dir), "--target-dir", str(org_dir), "--mode", "copy", "--resume"],
        )
        assert rc == 0
        assert json.loads(resume_out)["counts"]["resumed_skipped"] == 23

        # Strict independent validation including on-disk SHA-256 verification!
        rc, val_out = run_cli_capture(
            validate_output.main,
            [
                "--result", str(out_dir / "result.json"),
                "--input-dir", str(in_dir),
                "--organized-dir", str(org_dir),
                "--case-json", str(case_json),
            ],
        )
        assert rc == 0, f"validate_output failed: {val_out}"
        assert json.loads(val_out)["valid"] is True

        # Idempotency check: second run produces identical canonical plan
        out_dir_2 = root / "out_2"
        rc, _ = run_cli_capture(
            classify_organize.main,
            ["--input-dir", str(in_dir), "--out-dir", str(out_dir_2), "--case-json", str(case_json)],
        )
        assert rc == 0
        rc, idem_out = run_cli_capture(
            validate_output.main,
            ["--result", str(out_dir / "result.json"), "--compare-result", str(out_dir_2 / "result.json")],
        )
        assert rc == 0, f"Idempotency check failed: {idem_out}"

        # Search CLI test
        rc, q_out = run_cli_capture(
            query_index.main,
            ["--result", str(out_dir / "result.json"), "--inventory", str(inv_path), "--stage", "supplementary"],
        )
        assert rc == 0 and json.loads(q_out)["query_hits"] == 1

        rc, q_txt = run_cli_capture(
            query_index.main,
            ["--result", str(out_dir / "result.json"), "--inventory", str(inv_path), "--text", "overpotential"],
        )
        assert rc == 0 and json.loads(q_txt)["query_hits"] >= 1

        # Rollback copy mode
        rc, rb_out = run_cli_capture(rollback_plan.main, ["--manifest", str(out_dir / "rollback_manifest.json")])
        assert rc == 0 and json.loads(rb_out)["counts"]["reverted"] == 23
        assert list(org_dir.rglob("*")) == [], "Copy rollback left files behind!"

        # Move mode + Move rollback with exact pre/post SHA-256 verification!
        pre_hashes = {p.relative_to(in_dir).as_posix(): sha256_file(p) for p in in_dir.rglob("*") if p.is_file()}
        rc, _ = run_cli_capture(
            apply_plan.main,
            ["--plan", str(out_dir / "result.json"), "--source-dir", str(in_dir), "--target-dir", str(org_dir), "--mode", "move"],
        )
        assert rc == 0
        assert [p for p in in_dir.rglob("*") if p.is_file()] == [], "Move mode did not move all files!"

        rc, rb_move_out = run_cli_capture(rollback_plan.main, ["--manifest", str(out_dir / "rollback_manifest.json")])
        assert rc == 0 and json.loads(rb_move_out)["counts"]["reverted"] == 23
        post_hashes = {p.relative_to(in_dir).as_posix(): sha256_file(p) for p in in_dir.rglob("*") if p.is_file()}
        assert pre_hashes == post_hashes, "Move rollback did not restore exact files & hashes!"


def test_empty_input_directory() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        empty_in = root / "empty"
        out_dir = root / "out"
        empty_in.mkdir()

        rc, _ = run_cli_capture(classify_organize.main, ["--input-dir", str(empty_in), "--out-dir", str(out_dir)])
        assert rc == 0
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "empty_input"
        assert res["summary"]["total_input_files"] == 0

        rc, val_out = run_cli_capture(
            validate_output.main,
            ["--result", str(out_dir / "result.json"), "--input-dir", str(empty_in)],
        )
        assert rc == 0, f"Empty input validation failed: {val_out}"


def test_validator_rejects_hallucinated_metadata_and_placeholders() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        bad_res = root / "bad_result.json"
        bad_res.write_text(
            json.dumps(
                {
                    "schema_version": "1.0.0",
                    "case_id": "bad-01",
                    "status": "completed",
                    "summary": {"total_input_files": 1},
                    "materials_result": {
                        "catalog": [
                            {
                                "file_id": "DOC-0001",
                                "source_relpath": "a.txt",
                                "file_type": {"document_type": "report_or_note"},
                                "metadata": {"title": "Invented Title", "authors": None, "year": 2025, "venue_or_journal": None, "doi": None},
                                "metadata_provenance": {},  # Missing provenance!
                                "missing_fields": ["authors", "venue_or_journal", "doi"],
                                "classification": {"primary_category": "ai_ml", "confidence": 0.9},
                                "tags": [],
                                "directory_placement": {"target_relpath": "01/a.txt"},
                                "deduplication": {"sha256": "abc"},
                                "version_lineage": {"version_stage": "unknown"},
                                "permissions_and_provenance": {"original_relpath": "a.txt"},
                                "status": "processed",
                                "uncertainty": {"has_uncertainty": False, "flags": []},
                            }
                        ]
                    },
                    "operation_evidence": {},
                    "failures_and_recovery": [],
                    "sources": [],
                    "uncertainty": {"items": []},
                    "change_records": [{"note": "TBD"}],
                }
            ),
            encoding="utf-8",
        )
        rc, out = run_cli_capture(validate_output.main, ["--result", str(bad_res)])
        assert rc == 1, "Validator MUST reject hallucinated metadata and TBD placeholders"
        rep = json.loads(out)
        assert any("lacks valid provenance" in e for e in rep["errors"])
        assert any("Forbidden placeholder token" in e for e in rep["errors"])


def test_sample_library_end_to_end() -> None:
    sample_dir = SKILL_ROOT / "examples" / "sample_library"
    assert sample_dir.exists()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        out_dir = root / "out"
        org_dir = root / "org"
        rc, _ = run_cli_capture(classify_organize.main, ["--input-dir", str(sample_dir), "--out-dir", str(out_dir)])
        assert rc == 0
        rc, _ = run_cli_capture(
            apply_plan.main,
            ["--plan", str(out_dir / "result.json"), "--source-dir", str(sample_dir), "--target-dir", str(org_dir), "--mode", "copy"],
        )
        assert rc == 0
        rc, val_out = run_cli_capture(
            validate_output.main,
            ["--result", str(out_dir / "result.json"), "--input-dir", str(sample_dir), "--organized-dir", str(org_dir)],
        )
        assert rc == 0, f"Sample library validation failed: {val_out}"


def test_package_hygiene() -> None:
    files = [p for p in SKILL_ROOT.rglob("*") if p.is_file()]
    assert len(files) <= 45, f"File count {len(files)} exceeds 45"

    total_bytes = 0
    secret_patterns = [
        re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
        re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ]
    for p in files:
        assert not p.is_symlink(), f"Symlink forbidden: {p}"
        assert "__pycache__" not in p.parts, f"__pycache__ forbidden: {p}"
        assert p.suffix != ".pyc", f".pyc forbidden: {p}"
        sz = p.stat().st_size
        assert sz <= 500_000, f"File exceeds 500KB: {p} ({sz}B)"
        total_bytes += sz
        raw = p.read_bytes()
        assert b"\x00" not in raw, f"Binary NUL bytes found in {p}"
        txt = raw.decode("utf-8")  # Must be strict valid UTF-8
        for sp in secret_patterns:
            assert not sp.search(txt), f"Possible secret leaked in {p}"

    assert total_bytes < 1_800_000, f"Total package size {total_bytes} exceeds 1.8MB"

    # Check SKILL.md YAML frontmatter
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---\n")
    fm_end = skill_md.find("\n---\n", 4)
    assert fm_end != -1
    fm = skill_md[4:fm_end]
    assert "name:" in fm and "description:" in fm

    # Check SUBMISSION.md 3 mandatory sections
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec in ("好任务", "好作品", "好效果"):
        assert sec in sub_md, f"Missing section '{sec}' in SUBMISSION.md"

    # Check GITHUB_URL.txt
    gh = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    assert gh == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-666fefb0"


def main() -> int:
    tests = [
        ("test_1_to_7_full_corpus_and_edge_cases", test_1_to_7_full_corpus_and_edge_cases),
        ("test_empty_input_directory", test_empty_input_directory),
        ("test_validator_rejects_hallucinated_metadata_and_placeholders", test_validator_rejects_hallucinated_metadata_and_placeholders),
        ("test_sample_library_end_to_end", test_sample_library_end_to_end),
        ("test_package_hygiene", test_package_hygiene),
    ]
    passed = 0
    for name, fn in tests:
        fn()
        passed += 1
        print(f"PASS: {name}")
    print(f"\nALL {passed}/{len(tests)} SELF-TEST SUITES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
