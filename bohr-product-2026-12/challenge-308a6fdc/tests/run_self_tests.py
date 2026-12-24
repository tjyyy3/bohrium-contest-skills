#!/usr/bin/env python3
"""Comprehensive offline self-test and package-hygiene suite for challenge-308a6fdc."""
import sys

sys.dont_write_bytecode = True

import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
WORKFLOW_PY = SCRIPTS_DIR / "paper_workflow.py"
VALIDATE_PY = SCRIPTS_DIR / "validate_output.py"

sys.path.insert(0, str(SCRIPTS_DIR))
from consistency_audit import audit_deliverable
from material_parser import extract_output_contract, read_material
from validate_output import validate_result

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml",
    ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
EXPECTED_GITHUB_URL = "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-308a6fdc"


def _run_cli(cmd_args, cwd=None):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *cmd_args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _make_docx_bytes(paragraphs):
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
        + "</w:body></w:document>"
    )
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        with zipfile.ZipFile(tmp_path, "w") as zf:
            zf.writestr("word/document.xml", doc_xml)
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def test_normal_bilingual_e2e():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir = root / "input"
        work_dir = root / "work"
        out_dir = root / "output"
        in_dir.mkdir()

        (in_dir / "task.md").write_text(
            "请依据给定实验记录与参考文献撰写 Results 章节与 Figure 1 图注，保持数值与来源一致。",
            encoding="utf-8",
        )
        (in_dir / "notes.md").write_text(
            "# Lab Notes\nGroup A (n = 12) achieved viability 84.5 ± 2.1% at 24 h (p = 0.003 vs control).\n",
            encoding="utf-8",
        )
        (in_dir / "assay.csv").write_text(
            "group,n,viability_pct,sd,p_value\ncontrol,12,51.2,3.4,1.0\ntreatment,12,84.5,2.1,0.003\n",
            encoding="utf-8",
        )
        (in_dir / "refs.bib").write_text(
            "@article{smith2024,\n"
            "  author = {Alice Smith and Bob Lee},\n"
            "  title = {Viability assay benchmark},\n"
            "  journal = {J. Exp. Methods},\n"
            "  year = {2024},\n"
            "  doi = {10.1000/test2024}\n"
            "}\n",
            encoding="utf-8",
        )
        (in_dir / "extra.docx").write_bytes(_make_docx_bytes(["Supplemental note: temperature held at 37 °C."]))

        case_obj = {
            "case_id": "CASE-BILINGUAL-001",
            "task_instruction": "Draft editable Results section and Figure 1 caption.",
            "materials": [
                {"material_id": "notes", "path": "notes.md"},
                {"material_id": "assay", "path": "assay.csv"},
                {"material_id": "refs", "path": "refs.bib"},
                {"material_id": "extra_doc", "path": "extra.docx"},
            ],
            "output_contract": {
                "case_id": "原样保留",
                "deliverable": "可编辑文稿",
                "preserved_facts": "数值、单位和条件",
                "evidence_map": "论断来源映射",
                "change_log": "修改记录与待确认项",
            },
        }
        (in_dir / "case.json").write_text(json.dumps(case_obj, ensure_ascii=False), encoding="utf-8")

        r1 = _run_cli([
            str(WORKFLOW_PY), "prepare",
            "--case", str(in_dir / "case.json"),
            "--task", str(in_dir / "task.md"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
        ])
        assert r1.returncode == 0, f"prepare failed: {r1.stdout}\n{r1.stderr}"
        brief = json.loads((work_dir / "material_brief.json").read_text(encoding="utf-8"))
        assert brief["case_id"] == "CASE-BILINGUAL-001"
        assert len(brief["sources"]) == 4
        assert any(r["ref_id"] == "smith2024" for r in brief["index"]["references_inventory"])
        assert any("37 °C" in m.get("text", "") for m in brief["materials_full"])

        payload = {
            "case_id": "CASE-BILINGUAL-001",
            "deliverable": (
                "## Results\n\n"
                "At 37 °C for 24 h, the treatment group (n = 12) achieved 84.5 ± 2.1% viability compared "
                "with 51.2 ± 3.4% in the control group (n = 12, p = 0.003) [@smith2024].\n\n"
                "**Figure 1.** Cell viability at 24 h (mean ± SD, n = 12 per group).\n\n"
                "## Data Availability\n\n[MISSING: Repository accession not provided in input materials.]\n"
            ),
            "preserved_facts": [
                {"fact": "84.5 ± 2.1% vs 51.2 ± 3.4%, n = 12, p = 0.003", "source_id": "M2", "location": "assay.csv:row_2"},
                {"fact": "37 °C, 24 h", "source_id": "M4", "location": "extra.docx"},
            ],
            "evidence_map": [
                {"claim": "Treatment achieved 84.5 ± 2.1% viability (p = 0.003).", "source_id": "M2", "location": "assay.csv:row_2", "ref_id": "smith2024"}
            ],
            "change_log": [
                {"action": "Drafted Results and Figure 1 caption", "reason": "Synthesized M1-M4 with exact SD and p-value", "needs_human_review": True}
            ],
        }
        (work_dir / "draft_payload.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        r2 = _run_cli([
            str(WORKFLOW_PY), "finalize",
            "--case", str(in_dir / "case.json"),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
            "--payload", str(work_dir / "draft_payload.json"),
        ])
        assert r2.returncode == 0, f"finalize failed: {r2.stdout}\n{r2.stderr}"
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "completed", res
        assert res["case_id"] == "CASE-BILINGUAL-001"
        assert (out_dir / "deliverable.md").exists()

        rv = _run_cli([
            str(VALIDATE_PY),
            "--case", str(in_dir / "case.json"),
            "--result", str(out_dir / "result.json"),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
        ])
        assert rv.returncode == 0, rv.stdout


def test_dynamic_output_contracts_and_example_shape():
    # Dict, list, str, and missing contracts
    f1, s1, _ = extract_output_contract({"output_contract": ["case_id", "deliverable", "custom_a"]})
    assert s1 == "list" and set(f1.keys()) == {"case_id", "deliverable", "custom_a"}

    f2, s2, _ = extract_output_contract({"output_contract": "case_id: id\nmanuscript: text\nunbound_field: gap"})
    assert s2 == "str" and set(f2.keys()) == {"case_id", "manuscript", "unbound_field"}

    f3, s3, w3 = extract_output_contract({"case_id": "X"})
    assert s3 == "missing_defaulted" and "deliverable" in f3 and len(w3) == 1

    # End-to-end with str contract having an unbound field -> must downgrade to partial & set null
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir, work_dir, out_dir = root / "in", root / "work", root / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "EXAMPLE-CONTRACT-STR",
            "task_instruction": "Summarize synthetic source.",
            "output_contract": "case_id, deliverable, custom_unbound_field",
            "source": {"title": "Synthetic example", "doi": None},
        }, ensure_ascii=False), encoding="utf-8")
        (work_dir).mkdir()
        (work_dir / "draft_payload.json").write_text(json.dumps({
            "case_id": "EXAMPLE-CONTRACT-STR",
            "deliverable": "## Summary\n\nSynthetic example has no DOI.\n",
        }), encoding="utf-8")
        r = _run_cli([
            str(WORKFLOW_PY), "finalize",
            "--case", str(in_dir / "case.json"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
            "--payload", str(work_dir / "draft_payload.json"),
        ])
        assert r.returncode == 0, r.stdout + r.stderr
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["custom_unbound_field"] is None
        assert res["status"] == "partial"
        assert any(u.get("kind") == "output_contract_field_unbound" for u in res["uncertainties"])


def test_conflicts_and_latex_artifact():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir, work_dir, out_dir = root / "in", root / "work", root / "out"
        in_dir.mkdir()
        (in_dir / "a.txt").write_text("Cohort A included n = 30 subjects with AUC = 0.88.", encoding="utf-8")
        (in_dir / "b.txt").write_text("Final table reports n = 28 subjects with AUC = 0.85.", encoding="utf-8")
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "CONFLICT-TEX-01",
            "output_contract": ["case_id", "deliverable", "preserved_facts", "evidence_map", "change_log"],
        }), encoding="utf-8")

        r_prep = _run_cli([str(WORKFLOW_PY), "prepare", "--case", str(in_dir / "case.json"), "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert r_prep.returncode == 0, f"prepare failed: {r_prep.stdout}\n{r_prep.stderr}"
        brief = json.loads((work_dir / "material_brief.json").read_text(encoding="utf-8"))
        kinds = {c["kind"] for c in brief["index"]["potential_conflicts"]}
        assert "sample_size_conflict_across_materials" in kinds
        assert "metric_value_conflict_across_materials" in kinds

        (work_dir / "draft_payload.json").write_text(json.dumps({
            "case_id": "CONFLICT-TEX-01",
            "deliverable": "\\section{Results}\nNote conflict: M1 reports n = 30 (AUC = 0.88) while M2 reports n = 28 (AUC = 0.85).\n",
            "preserved_facts": ["n=30 vs n=28"],
            "evidence_map": [{"claim": "Conflict reported", "source_id": "M1"}],
            "change_log": [{"action": "Flagged conflict"}],
        }), encoding="utf-8")
        r = _run_cli([
            str(WORKFLOW_PY), "finalize",
            "--case", str(in_dir / "case.json"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
            "--payload", str(work_dir / "draft_payload.json"),
        ])
        assert r.returncode == 0, r.stdout + r.stderr
        assert (out_dir / "deliverable.tex").exists()


def test_malformed_empty_and_fallback_cases():
    # 1. Invalid JSON case.json -> honest input_error
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir, work_dir, out_dir = root / "in", root / "work", root / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text("{bad json", encoding="utf-8")
        r = _run_cli([
            str(WORKFLOW_PY), "finalize",
            "--case", str(in_dir / "case.json"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
        ])
        assert r.returncode == 0, r.stdout + r.stderr
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "input_error"

    # 2. Missing referenced file + no other text -> insufficient_evidence
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir, work_dir, out_dir = root / "in", root / "work", root / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "MISSING-MAT-01",
            "materials": ["does_not_exist.csv"],
            "output_contract": {"case_id": "id", "deliverable": "text"},
        }), encoding="utf-8")
        r = _run_cli([
            str(WORKFLOW_PY), "finalize",
            "--case", str(in_dir / "case.json"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
        ])
        assert r.returncode == 0, r.stdout + r.stderr
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "insufficient_evidence"

    # 3. Auto-fallback when payload absent but material exists -> partial
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        in_dir, work_dir, out_dir = root / "in", root / "work", root / "out"
        in_dir.mkdir()
        (in_dir / "data.txt").write_text("Sample size n = 15, yield = 72%.", encoding="utf-8")
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "FALLBACK-01",
            "output_contract": ["case_id", "deliverable"],
        }), encoding="utf-8")
        r = _run_cli([
            str(WORKFLOW_PY), "finalize",
            "--case", str(in_dir / "case.json"),
            "--input-dir", str(in_dir),
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
        ])
        assert r.returncode == 0, r.stdout + r.stderr
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "partial"


def test_adversarial_audit_and_validator_rejections():
    brief = {
        "sources": [{"material_id": "M1", "declared_id": "obs"}],
        "index": {
            "raw_numbers_set": ["10", "50", "0.04", "2023"],
            "references_inventory": [{"ref_id": "1", "authors": "Zhang", "year": "2023", "title": "Obs study"}],
            "design_cue": "observational_only",
        },
    }
    bad_text = (
        "## Results\n\n"
        "In this cross-sectional observation, factor X causes a 99.7% increase [99].\n"
        "Legitimate point: 50 units [1].\n"
    )
    audit = audit_deliverable(bad_text, brief, evidence_map=[{"claim": "x", "source_id": "FAKE_ID", "ref_id": "99"}])
    assert audit["stats"]["ungrounded_numbers_count"] >= 1
    assert any(c["key"] == "99" for c in audit["unresolved_citations"])
    assert len(audit["bad_evidence_links"]) == 2
    assert any(w["kind"] == "causal_overreach_in_observational_materials" for w in audit["causal_warnings"])

    # Validator must reject NaN, case_id mismatch, dishonest completed status, and secret leak
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        case_p = root / "case.json"
        res_p = root / "result.json"
        case_p.write_text(json.dumps({"case_id": "ID-1", "output_contract": {"case_id": "id", "deliverable": "text"}}), encoding="utf-8")

        res_p.write_text('{"case_id": "WRONG", "status": "completed", "deliverable": "ok", "sources": [], "uncertainties": [], "change_records": [{}]}', encoding="utf-8")
        ok, errs, _, code = validate_result(res_p, case_path=case_p, out_dir=root)
        assert not ok and code == 1 and any("case_id mismatch" in e for e in errs)

        res_p.write_text('{"case_id": "ID-1", "status": "completed", "deliverable": "ok", "val": NaN, "sources": [], "uncertainties": [], "change_records": [{}]}', encoding="utf-8")
        ok, errs, _, _ = validate_result(res_p, case_path=case_p, out_dir=root)
        assert not ok and any("non-finite" in e for e in errs)

        res_p.write_text(json.dumps({
            "case_id": "ID-1",
            "status": "completed",
            "deliverable": None,
            "sources": [],
            "uncertainties": [],
            "change_records": [{}],
        }), encoding="utf-8")
        ok, errs, _, _ = validate_result(res_p, case_path=case_p, out_dir=root)
        assert not ok and any("null" in e for e in errs)

        synthetic_secret = "sk-" + "1234567890" + "abcdefghijklmnop"
        res_p.write_text(json.dumps({
            "case_id": "ID-1",
            "status": "partial",
            "deliverable": f"key {synthetic_secret}",
            "sources": [],
            "uncertainties": [],
            "change_records": [{}],
        }), encoding="utf-8")
        ok, errs, _, _ = validate_result(res_p, case_path=case_p, out_dir=root)
        assert not ok and any("secret" in e for e in errs)


def test_ris_svg_tsv_and_unreadable_pdf_degradation():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ris_p = root / "refs.ris"
        ris_p.write_text("TY  - JOUR\nAU  - Doe, J.\nTI  - Sample RIS Paper\nPY  - 2022\nDO  - 10.1000/ris\nER  -\n", encoding="utf-8")
        svg_p = root / "fig.svg"
        svg_p.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>Control 12%</text></svg>', encoding="utf-8")
        tsv_p = root / "data.tsv"
        tsv_p.write_text("colA\tcolB\n1\t2\n", encoding="utf-8")
        bad_pdf = root / "scan.pdf"
        bad_pdf.write_bytes(b"%PDF-1.4\n%fake binary stream without text layer\n")

        m_ris = read_material({"resolved_path": ris_p, "path": "refs.ris"}, 1)
        assert m_ris["parse_status"] == "ok" and len(m_ris["bib_entries"]) == 1
        m_svg = read_material({"resolved_path": svg_p, "path": "fig.svg"}, 2)
        assert m_svg["parse_status"] == "ok" and "Control 12%" in m_svg["text"]
        m_tsv = read_material({"resolved_path": tsv_p, "path": "data.tsv"}, 3)
        assert m_tsv["parse_status"] == "ok" and m_tsv["table_meta"]["rows"] == 1
        m_pdf = read_material({"resolved_path": bad_pdf, "path": "scan.pdf"}, 4)
        assert m_pdf["parse_status"] != "ok" and m_pdf["text"] == ""


def test_package_hygiene():
    files = []
    total_bytes = 0
    for root, dirs, filenames in os.walk(SKILL_ROOT):
        assert "__pycache__" not in dirs, f"__pycache__ found in {root}"
        for d in dirs:
            assert not (Path(root) / d).is_symlink(), f"symlink dir: {d}"
        for fn in filenames:
            p = Path(root) / fn
            assert not p.is_symlink(), f"symlink file: {p}"
            assert not fn.endswith((".pyc", ".pyo")), f"bytecode file: {p}"
            ext = p.suffix.lower()
            assert ext in ALLOWED_EXTS, f"disallowed extension {ext!r}: {p}"
            raw = p.read_bytes()
            assert b"\x00" not in raw, f"binary NUL byte found in {p}"
            text = raw.decode("utf-8")
            assert not re.search(r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})", text), f"secret in {p}"
            assert len(raw) < 500 * 1024, f"file too large: {p}"
            files.append(p)
            total_bytes += len(raw)

    assert 1 <= len(files) <= 45, f"unexpected file count: {len(files)}"
    assert total_bytes < int(1.8 * 1024 * 1024), f"total bytes too large: {total_bytes}"

    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert gh_lines and gh_lines[0].strip() == EXPECTED_GITHUB_URL

    sub = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec in ("好任务", "好作品", "好效果"):
        assert sec in sub, f"SUBMISSION.md missing section {sec}"

    skill = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\n") and "name:" in skill[:300] and "description:" in skill[:500]
    assert len(skill.splitlines()) <= 200


def main():
    tests = [
        test_normal_bilingual_e2e,
        test_dynamic_output_contracts_and_example_shape,
        test_conflicts_and_latex_artifact,
        test_malformed_empty_and_fallback_cases,
        test_adversarial_audit_and_validator_rejections,
        test_ris_svg_tsv_and_unreadable_pdf_degradation,
        test_package_hygiene,
    ]
    passed = 0
    for fn in tests:
        fn()
        passed += 1
        print(f"PASS {fn.__name__}")
    print(f"ALL TESTS PASSED: {passed}/{len(tests)}")


if __name__ == "__main__":
    main()
