#!/usr/bin/env python3
"""Offline + adversarial self-test suite for research-library-classifier.
Generates .bib/.ris/.pdf/.docx/.odt/.tsv/GBK fixtures dynamically inside TemporaryDirectory.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import io, json, re, tempfile, zipfile, zlib
from contextlib import redirect_stdout
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import audit_validate, run_pipeline
from extractors import sha256_file

ALLOWED_EXTS = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg"}


def make_pdf(lines: list[str], title: str | None = None, author: str | None = None, encrypted: bool = False, image_only: bool = False) -> bytes:
    objs = [b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n", b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"]
    if image_only:
        objs += [b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /XObject << /Im0 4 0 R >> >> >>\nendobj\n", b"4 0 obj\n<< /Type /XObject /Subtype /Image /Width 10 /Height 10 >>\nstream\n0000000000\nendstream\nendobj\n"]
    else:
        objs.append(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>\nendobj\n")
        ops = ["BT"] + [f"({l.replace(chr(92), chr(92)*2).replace('(', chr(92)+'(').replace(')', chr(92)+')')}) Tj" for l in lines] + ["ET"]
        comp = zlib.compress("\n".join(ops).encode("latin-1", errors="ignore"))
        objs.append(f"4 0 obj\n<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + comp + b"\nendstream\nendobj\n")
    ip = ([f"/Title ({title})"] if title else []) + ([f"/Author ({author})"] if author else [])
    objs.append(f"5 0 obj\n<< {' '.join(ip)} >>\nendobj\n".encode("latin-1", errors="ignore"))
    if encrypted:
        objs.append(b"6 0 obj\n<< /Filter /Standard /V 2 /R 3 >>\nendobj\n")
    return b"%PDF-1.4\n" + b"".join(objs) + b"trailer\n<< /Root 1 0 R /Info 5 0 R" + (b" /Encrypt 6 0 R" if encrypted else b"") + b" >>\n%%EOF\n"


def make_docx(path: Path, paras: list[str], title: str = "", creator: str = "") -> None:
    dxml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras) + "</w:body></w:document>"
    cxml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title><dc:creator>{creator}</dc:creator></cp:coreProperties>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", dxml); zf.writestr("docProps/core.xml", cxml)


def make_odt(path: Path, paras: list[str], title: str = "") -> None:
    cxml = '<?xml version="1.0" encoding="UTF-8"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text>' + "".join(f"<text:p>{p}</text:p>" for p in paras) + "</office:text></office:body></office:document-content>"
    mxml = f'<?xml version="1.0" encoding="UTF-8"?><office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta><dc:title>{title}</dc:title></office:meta></office:document-meta>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("content.xml", cxml); zf.writestr("meta.xml", mxml)


def run_cli(fn, argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = fn(argv)
    return rc, buf.getvalue()


def test_1_full_multiformat_corpus_dedup_edge_rollback_idempotency() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir, work_dir, out_dir = root / "materials", root / "work", root / "output"
        (in_dir / "folder_a").mkdir(parents=True); (in_dir / "folder_b").mkdir(parents=True)

        vor = "---\ntitle: \"Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis\"\nauthors: [\"Zhang, Wei\", \"Li, Qian\"]\nyear: 2025\njournal: \"Nature Catalysis\"\ndoi: \"10.1038/s41929-025-01234-5\"\nkeywords: [graph neural network, machine learning, electrocatalysis, interatomic potential, density functional theory]\n---\nVersion of Record. Published in Nature Catalysis, Vol. 8, pp. 110-122 (2025).\nAbstract: Deep learning graph neural networks with DFT and molecular dynamics for battery catalyst overpotential.\n"
        (in_dir / "folder_a" / "paper_vor.md").write_text(vor, encoding="utf-8")
        (in_dir / "folder_b" / "paper_vor.md").write_text(vor, encoding="utf-8")
        (in_dir / "arxiv_2408_05555v1.md").write_text("Title: Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis\nAuthors: Wei Zhang; Qian Li\nYear: 2024\narXiv: 2408.05555v1\nPreprint version (arXiv:2408.05555v1). Graph neural network interatomic potential DFT electrocatalysis.\n", encoding="utf-8")
        (in_dir / "SI_catalysis_benchmarks.csv").write_text("catalyst,overpotential_mV\nPtNi,24.5,Table S1 Supplementary Information for Equivariant Graph Neural Network Interatomic Potential for Electrocatalysis\n", encoding="utf-8")
        (in_dir / "spectra_measurements.tsv").write_text("sample\twavelength_nm\tintensity\nperovskite_A\t520\t0.91\n", encoding="utf-8")
        (in_dir / "clinical_protein_2023.pdf").write_bytes(make_pdf(["Title: Single-Cell Transcriptomics of Tumor Antibody Biomarkers", "Authors: Maria Gomez; John Patel", "Year: 2023", "Journal: Nature Medicine", "DOI: 10.1038/s41591-023-07777-8", "Published in Nature Medicine Vol. 29.", "Abstract: Single-cell transcriptomics protein biomarker clinical trial tumor patient cohorts."], title="Single-Cell Transcriptomics of Tumor Antibody Biomarkers", author="Maria Gomez; John Patel"))
        make_docx(in_dir / "superconductor_rev2.docx", ["Title: Topological Superconductor Qubit Hamiltonian Stability", "Authors: Kenji Sato; Elena Novak", "Year: 2024", "Revised Manuscript R2 for Physical Review Letters.", "Topological superconductor spin entanglement quantum qubit Hamiltonian."], title="Topological Superconductor Qubit Hamiltonian Stability", creator="Kenji Sato")
        make_odt(in_dir / "protein_docking_note.odt", ["Title: Enzyme Antibody Protein Docking Benchmarks", "Year: 2024", "Molecular docking AlphaFold protein structure drug discovery."], title="Enzyme Antibody Protein Docking Benchmarks")
        (in_dir / "quantum_physics_2025.txt").write_text("Title: Global Carbon Emissions and Ocean Atmosphere Climate Feedbacks\nAuthors: A. Rivera; B. Okafor\nYear: 2022\nJournal: Nature Climate Change\nRemote sensing atmosphere aerosol carbon capture hydrology climate emissions ocean ecosystem.\n", encoding="utf-8")
        (in_dir / "ambiguous_pde_quantum.txt").write_text("Title: Stochastic Partial Differential Equations for Quantum Spin Hamiltonians\nAuthors: D. Cho\nYear: 2024\nKeywords: partial differential equation, theorem, bayesian, quantum, hamiltonian, spin\nTheorem on stochastic pde optimization and quantum hamiltonian topological spin.\n", encoding="utf-8")
        (in_dir / "grocery_packing_list.txt").write_text("Monday errand list:\n- buy apples, bread, coffee filters\n", encoding="utf-8")
        (in_dir / "folder_a" / "notes.md").write_text("# Robotic Manipulator SLAM Control Notes\nAuthors: H. Tanaka\nYear: 2024\nAutonomous vehicle robotics manipulator actuator sensor SLAM control theory.\n", encoding="utf-8")
        (in_dir / "folder_b" / "notes.md").write_text("# Econometrics and Causal Inference Policy Seminar\nAuthors: S. Muller\nYear: 2023\nEconomics econometrics causal inference labor market inequality science policy governance.\n", encoding="utf-8")
        (in_dir / "催化草稿_别名.txt").write_text("Working draft lithium-ion solid-state electrolyte catalyst synthesis xrd.\n", encoding="utf-8")
        (in_dir / "version_notes.txt").write_text("# Admin Version Notes\n- folder_a/paper_vor.md supersedes arxiv_2408_05555v1.md\n- 催化草稿_别名.txt 别名 folder_a/paper_vor.md\n", encoding="utf-8")
        (in_dir / "bib_linked_paper.txt").write_text("Title: High-Throughput Catalyst Screening via Machine Learning Potentials\nDOI: 10.1021/jacs.4c00123\nDFT interatomic potential electrocatalyst.\n", encoding="utf-8")
        (in_dir / "library_export.bib").write_text("@article{chen2024ht, title={High-Throughput Catalyst Screening via Machine Learning Potentials}, author={Chen, Lin and Wang, Bo}, journal={Journal of the American Chemical Society}, year={2024}, doi={10.1021/jacs.4c00123}}\n", encoding="utf-8")
        (in_dir / "refs.ris").write_text("TY  - JOUR\nTI  - Climate Carbon Flux\nAU  - Rivera, A.\nPY  - 2022\nER  -\n", encoding="utf-8")
        (in_dir / "zero_bytes.pdf").write_bytes(b"")
        (in_dir / "truncated_corrupt.pdf").write_bytes(b"%PDF-1.7\n1 0 obj << /Broken")
        (in_dir / "html_spoofed.pdf").write_text("<!DOCTYPE html><html><body>403</body></html>", encoding="utf-8")
        (in_dir / "encrypted_secret.pdf").write_bytes(make_pdf(["Secret"], encrypted=True))
        (in_dir / "scanned_no_text.pdf").write_bytes(make_pdf([], image_only=True))
        (in_dir / "broken_meta.json").write_text("{bad json", encoding="utf-8")
        (in_dir / "chinese_gbk_paper.txt").write_bytes("标题：深度学习与密度泛函理论钙钛矿电催化剂：计算/表征*分析\n作者：王磊、赵敏\n年份：2024\n摘要：深度学习神经网络密度泛函理论钙钛矿电催化剂过电位晶体结构。\n".encode("gbk"))
        (in_dir / "mojibake_sample.txt").write_text("Title: Catalyst Mojibake Ã©â€™ï¼\nElectrocatalysis catalyst DFT spectroscopy Ã©â€™Ã¼.\n", encoding="utf-8")

        case_json = root / "case.json"
        case_json.write_text(json.dumps({"case_id": "harbor-full-001", "questions": ["Which file is the published version of Equivariant Graph Neural Network?"], "output_contract": {"required": ["case_id", "status", "catalog", "work_groups", "qa_summary"], "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}, "catalog": {"type": "array"}, "work_groups": {"type": "array"}, "qa_summary": {"type": "object"}}}}), encoding="utf-8")

        rc, out1 = run_cli(run_pipeline.main, ["--case-json", str(case_json), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "copy"])
        assert rc == 0, out1
        assert (work_dir / "question_evidence.json").exists()
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        by_rel = {it["source_relpath"]: it for it in res["materials_result"]["catalog"]}
        assert res["summary"]["total_input_files"] == 26 and res["case_id"] == "harbor-full-001" and res["status"] == "completed_with_warnings"

        vor_a, vor_b = by_rel["folder_a/paper_vor.md"], by_rel["folder_b/paper_vor.md"]
        assert {"materials_chemistry", "ai_ml"}.issubset({vor_a["classification"]["primary_category"]} | {s["id"] for s in vor_a["classification"]["secondary_categories"]})
        assert vor_a["version_lineage"]["retention_decision"] == "retain_primary"
        assert vor_b["version_lineage"]["retention_decision"] == "archive_exact_duplicate"
        assert by_rel["arxiv_2408_05555v1.md"]["version_lineage"]["retention_decision"] == "archive_superseded_version"
        assert by_rel["SI_catalysis_benchmarks.csv"]["version_lineage"]["retention_decision"] == "keep_linked_companion"
        assert by_rel["催化草稿_别名.txt"]["version_lineage"]["work_group_id"] == vor_a["version_lineage"]["work_group_id"]
        assert by_rel["bib_linked_paper.txt"]["metadata"]["year"] == 2024 and by_rel["bib_linked_paper.txt"]["metadata_provenance"]["year"]["source_file"] == "library_export.bib"
        inv = json.loads((work_dir / "inventory.json").read_text(encoding="utf-8"))
        assert {r["source_relpath"]: r for r in inv["records"]}["spectra_measurements.tsv"]["csv_columns"] == ["sample", "wavelength_nm", "intensity"]
        assert by_rel["clinical_protein_2023.pdf"]["classification"]["primary_category"] == "biomedicine_life_sciences"
        assert by_rel["superconductor_rev2.docx"]["version_lineage"]["version_stage"] == "revised_manuscript"
        assert by_rel["protein_docking_note.odt"]["classification"]["primary_category"] == "biomedicine_life_sciences"
        assert by_rel["quantum_physics_2025.txt"]["classification"]["primary_category"] == "earth_environment_energy" and by_rel["quantum_physics_2025.txt"]["classification"]["filename_content_conflict"] and by_rel["quantum_physics_2025.txt"]["metadata"]["year"] == 2022
        assert by_rel["ambiguous_pde_quantum.txt"]["classification"]["ambiguous_boundary"]
        assert by_rel["grocery_packing_list.txt"]["classification"]["primary_category"] == "unclassified"
        assert by_rel["zero_bytes.pdf"]["status"] == "quarantined_corrupted" and by_rel["truncated_corrupt.pdf"]["status"] == "quarantined_corrupted" and by_rel["html_spoofed.pdf"]["status"] == "quarantined_corrupted"
        assert by_rel["encrypted_secret.pdf"]["status"] == "quarantined_encrypted" and by_rel["scanned_no_text.pdf"]["status"] == "quarantined_ocr_needed" and by_rel["broken_meta.json"]["status"] == "quarantined_corrupted"
        assert by_rel["chinese_gbk_paper.txt"]["file_type"]["encoding"] in {"gb18030", "gbk"} and not re.search(r'[<>:"/\\|?*]', by_rel["chinese_gbk_paper.txt"]["directory_placement"]["target_filename"])
        assert by_rel["mojibake_sample.txt"]["file_type"]["encoding_warnings"]

        ov_path = work_dir / "overrides.json"
        ov_path.write_text(json.dumps({"files": {"grocery_packing_list.txt": {"primary_category": "social_policy_management", "metadata": {"year": 2025}, "provenance_source": "manual_audit", "provenance_quote": "Reclassified"}}, "extra_result_fields": {"qa_summary": {"published_vor": "folder_a/paper_vor.md"}}}), encoding="utf-8")
        rc, out_ov = run_cli(run_pipeline.main, ["--case-json", str(case_json), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "copy", "--overrides", str(ov_path)])
        assert rc == 0, out_ov
        res_ov = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res_ov["status"] != "partial" and res_ov["qa_summary"]["published_vor"] == "folder_a/paper_vor.md"
        assert {it["source_relpath"]: it for it in res_ov["materials_result"]["catalog"]}["grocery_packing_list.txt"]["status"] == "processed"

        rc, val_out = run_cli(audit_validate.main, ["--result", str(out_dir / "result.json"), "--case-json", str(case_json), "--organized-dir", str(out_dir / "organized_library"), "--write-final", str(out_dir / "result.json")])
        assert rc == 0 and json.loads(val_out)["valid"] and json.loads(val_out)["warning_count"] == 0, val_out

        rc, q_out = run_cli(run_pipeline.main, ["--query", "--result", str(out_dir / "result.json"), "--inventory", str(work_dir / "inventory.json"), "--stage", "supplementary"])
        assert rc == 0 and json.loads(q_out)["query_hits"] == 1
        rc, res_out = run_cli(run_pipeline.main, ["--case-json", str(case_json), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "copy", "--resume", "--overrides", str(ov_path)])
        assert rc == 0 and json.loads(res_out)["execution_counts"]["resumed_skipped"] == 26

        out_dir_2 = root / "output_2"
        rc, _ = run_cli(run_pipeline.main, ["--case-json", str(case_json), "--work-dir", str(work_dir), "--out-dir", str(out_dir_2), "--mode", "dry-run", "--overrides", str(ov_path)])
        assert rc == 0
        rc, idem = run_cli(audit_validate.main, ["--result", str(out_dir / "result.json"), "--compare-result", str(out_dir_2 / "result.json")])
        assert rc == 0, idem

        rc, rb_c = run_cli(run_pipeline.main, ["--rollback", str(out_dir / "rollback_manifest.json")])
        assert rc == 0 and json.loads(rb_c)["counts"]["reverted"] == 26 and not list((out_dir / "organized_library").rglob("*"))

        pre = {p.relative_to(in_dir).as_posix(): sha256_file(p) for p in in_dir.rglob("*") if p.is_file()}
        rc, _ = run_cli(run_pipeline.main, ["--input-dir", str(in_dir), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "move"])
        assert rc == 0 and not [p for p in in_dir.rglob("*") if p.is_file()]
        rc, rb_m = run_cli(run_pipeline.main, ["--rollback", str(out_dir / "rollback_manifest.json")])
        assert rc == 0 and json.loads(rb_m)["counts"]["reverted"] == 26
        assert pre == {p.relative_to(in_dir).as_posix(): sha256_file(p) for p in in_dir.rglob("*") if p.is_file()}


def test_2_clean_library_honest_completed_status_and_root_control_exclusion() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "task.md").write_text("# Task\nOrganize library.", encoding="utf-8")
        (root / "case.json").write_text(json.dumps({"id": "clean-root-case", "categories": [{"id": "battery_custom", "label": "Solid-State Batteries", "keywords": ["solid-state electrolyte", "li7la3zr2o12"]}], "output_contract": {"case_id": "string", "status": "string", "files": "array", "custom_report": "string"}}), encoding="utf-8")
        (root / "paper_vor.md").write_text("---\ntitle: Solid-State Electrolyte Transport in Li7La3Zr2O12\nauthors: [Lin, Wei]\nyear: 2024\njournal: Nature Materials\ndoi: 10.1038/s41563-024-09999-1\n---\nVersion of Record. Solid-state electrolyte battery cathode molecular dynamics.\n", encoding="utf-8")
        (root / "preprint_v1.md").write_text("Title: Solid-State Electrolyte Transport in Li7La3Zr2O12\nAuthors: Wei Lin\nYear: 2024\narXiv: 2403.09123v1\nPreprint version. Solid-state electrolyte battery cathode molecular dynamics.\n", encoding="utf-8")
        (root / "SI_data.csv").write_text("sample,conductivity\nLi7La3Zr2O12,1.2e-3,Table S1 Supplementary Information for Solid-State Electrolyte Transport in Li7La3Zr2O12\n", encoding="utf-8")

        out_dir, work_dir = root / "out", root / "work"
        rc, out1 = run_cli(run_pipeline.main, ["--case-json", str(root / "case.json"), "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "copy"])
        assert rc == 0, out1
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["summary"]["total_input_files"] == 3 and res["status"] == "completed" and res["case_id"] == "clean-root-case"
        si_rec = {x["source_relpath"]: x for x in res["materials_result"]["catalog"]}["SI_data.csv"]
        assert si_rec["classification"]["primary_category"] == "materials_chemistry" and si_rec["status"] == "processed"

        ef = work_dir / "extra.json"
        ef.write_text(json.dumps({"custom_report": "All 3 files organized cleanly."}), encoding="utf-8")
        rc, val_out = run_cli(audit_validate.main, ["--result", str(out_dir / "result.json"), "--case-json", str(root / "case.json"), "--extra-fields", str(ef), "--write-final", str(out_dir / "result.json")])
        assert rc == 0 and json.loads(val_out)["warning_count"] == 0, val_out


def test_3_empty_input_directory() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        empty_in, out_dir = root / "empty", root / "out"
        empty_in.mkdir()
        rc, _ = run_cli(run_pipeline.main, ["--input-dir", str(empty_in), "--out-dir", str(out_dir), "--mode", "copy"])
        assert rc == 0
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "empty_input" and res["summary"]["total_input_files"] == 0
        rc, val_out = run_cli(audit_validate.main, ["--result", str(out_dir / "result.json"), "--input-dir", str(empty_in)])
        assert rc == 0, val_out


def test_4_adversarial_validator_rejects_hallucinations_placeholders_and_bad_types() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cj = root / "case.json"
        cj.write_text(json.dumps({"case_id": "bad-01", "output_contract": {"case_id": "string", "catalog": "array"}}), encoding="utf-8")
        br = root / "bad_result.json"
        br.write_text(json.dumps({"schema_version": "1.0.0", "case_id": "bad-01", "status": "completed", "summary": {"total_input_files": 1}, "catalog": "wrong_type", "materials_result": {"catalog": [{"file_id": "DOC-0001", "source_relpath": "a.txt", "file_type": {"document_type": "report_or_note"}, "metadata": {"title": "Invented", "authors": None, "year": 2025, "venue_or_journal": None, "doi": None}, "metadata_provenance": {}, "missing_fields": ["authors", "venue_or_journal", "doi"], "classification": {"primary_category": "ai_ml", "confidence": 0.9}, "tags": [], "directory_placement": {"target_relpath": "01/a.txt"}, "deduplication": {"sha256": "abc"}, "version_lineage": {"version_stage": "unknown"}, "permissions_and_provenance": {"original_relpath": "a.txt"}, "status": "processed", "uncertainty": {"has_uncertainty": False, "flags": []}}]}, "operation_evidence": {}, "failures_and_recovery": [], "sources": [], "uncertainty": {"items": []}, "change_records": [{"note": "TBD"}]}), encoding="utf-8")
        rc, out = run_cli(audit_validate.main, ["--result", str(br), "--case-json", str(cj)])
        assert rc == 1
        errs = json.loads(out)["errors"]
        assert any("lacks valid provenance" in e for e in errs) and any("Forbidden placeholder token" in e for e in errs) and any("Type mismatch on output_contract field 'catalog'" in e for e in errs)


def test_5_package_hygiene_whitelist_and_constraints() -> None:
    files = sorted(p for p in SKILL_ROOT.rglob("*") if p.is_file())
    assert len(files) <= 14, f"File count {len(files)} > 14"
    total_bytes = 0
    secrets = (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), re.compile(r"\bAKIA[0-9A-Z]{16}\b"))
    for p in files:
        assert not p.is_symlink() and "__pycache__" not in p.parts
        assert p.suffix.lower() in ALLOWED_EXTS, f"Disallowed extension: {p}"
        sz = p.stat().st_size
        assert sz <= 500_000
        total_bytes += sz
        raw = p.read_bytes()
        assert b"\x00" not in raw
        txt = raw.decode("utf-8")
        for sp in secrets:
            assert not sp.search(txt), f"Secret in {p}"
        if p.suffix == ".py":
            assert "sys.dont_write_bytecode = True" in txt, f"Missing dont_write_bytecode in {p}"
    assert total_bytes < 200_000, f"Total package size {total_bytes} bytes >= 200 KB"

    smd = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert 110 <= len(smd.splitlines()) <= 160, f"SKILL.md line count {len(smd.splitlines())} outside 110-160"
    assert smd.startswith("---\n") and "\n---\n" in smd[4:]
    fm = smd[4 : smd.find("\n---\n", 4)]
    assert "name:" in fm and "description:" in fm
    assert "/skills/weekly-skill/scripts/run_pipeline.py" in smd and "/skills/weekly-skill/scripts/audit_validate.py" in smd and "python3 -B -X utf8" in smd

    sub = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec in ("好任务", "好作品", "好效果"):
        assert sec in sub
    assert (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()[0].strip() == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-666fefb0"


def main() -> int:
    tests = [
        ("test_1_full_multiformat_corpus_dedup_edge_rollback_idempotency", test_1_full_multiformat_corpus_dedup_edge_rollback_idempotency),
        ("test_2_clean_library_honest_completed_status_and_root_control_exclusion", test_2_clean_library_honest_completed_status_and_root_control_exclusion),
        ("test_3_empty_input_directory", test_3_empty_input_directory),
        ("test_4_adversarial_validator_rejects_hallucinations_placeholders_and_bad_types", test_4_adversarial_validator_rejects_hallucinations_placeholders_and_bad_types),
        ("test_5_package_hygiene_whitelist_and_constraints", test_5_package_hygiene_whitelist_and_constraints),
    ]
    for name, fn in tests:
        fn()
        print(f"PASS: {name}")
    print(f"\nALL {len(tests)}/{len(tests)} SELF-TEST SUITES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
