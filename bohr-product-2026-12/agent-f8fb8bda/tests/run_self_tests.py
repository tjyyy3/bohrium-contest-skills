"""Comprehensive offline self-test suite for agent-f8fb8bda Deep Research Skill."""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import dump_json, load_json  # noqa: E402
from ingest_sources import ingest_corpus  # noqa: E402
from plan_compiler import compile_matrix, compile_plan  # noqa: E402
from validate_output import assemble_and_finalize, validate_output_bundle  # noqa: E402
from verify_claims import verify_all  # noqa: E402


def _run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "pipeline.py"), *args],
        cwd=str(SKILL_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_01_normal_end_to_end() -> str:
    """Normal multi-source case passes full pipeline, deduplication, and output_contract."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        input_dir = tmp_path / "input"
        shutil.copytree(SKILL_DIR / "examples" / "sample_case", input_dir)
        # Add a duplicate markdown representation of SRC_CHEN2023 to verify deduplication
        (input_dir / "dup_chen.md").write_text(
            "# Aldehyde-Free ALD LiNbO3 Interlayers Elevate Critical Current Density in Pressurized Li6PS5Cl Symmetric Cells\n\n"
            "Supplementary note confirming identical pressurized symmetric cell protocol.\n",
            encoding="utf-8",
        )
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "output"

        proc = _run_cli(
            [
                "run-bundle",
                "--input-dir",
                str(input_dir),
                "--work-dir",
                str(work_dir),
                "--output-dir",
                str(out_dir),
                "--work-bundle",
                str(SKILL_DIR / "examples" / "sample_work"),
            ]
        )
        assert proc.returncode == 0, f"CLI failed (rc={proc.returncode}): stdout={proc.stdout!r} stderr={proc.stderr!r}"

        result = load_json(out_dir / "result.json")
        val = load_json(out_dir / "validation_report.json")
        assert val["passed"] is True, f"Validation errors: {val}"
        assert result["case_id"] == "example-li6ps5cl-interface-001"
        assert result["status"] == "ok", f"Expected status=ok, got {result['status']}"
        assert len(result["sources"]) == 4, f"Expected 4 deduplicated sources, got {len(result['sources'])}"
        assert result["verification_summary"]["citation_trace_rate"] == 1.0
        assert result["verification_summary"]["sq_coverage_rate"] == 1.0
        assert result["verification_summary"]["conflict_resolution_rate"] == 1.0
        assert result["synthesis"]["weaving_summary"]["in_sentence_comparisons"] >= 2
        assert (out_dir / "report.md").exists()
        assert (out_dir / "trace.jsonl").exists()

        with (out_dir / "evidence_matrix.csv").open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        assert len(rows) == 7, f"Expected 1 header + 6 rows, got {len(rows)}"
        assert all(len(r) == len(rows[0]) for r in rows)

        return (
            f"status={result['status']}, sources={len(result['sources'])} (deduped), "
            f"verified_ev={len(result['evidence_matrix'])}/6, "
            f"in_sentence_cmp={result['synthesis']['weaving_summary']['in_sentence_comparisons']}"
        )


def test_02_conflicting_sources() -> str:
    """Conflicting sources fail if unaddressed or dismissed with boilerplate, and pass with condition analysis."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        work_dir = tmp_path / "work"
        insp, corpus = ingest_corpus(SKILL_DIR / "examples" / "sample_case", work_dir)
        plan = compile_plan(insp, load_json(SKILL_DIR / "examples" / "sample_work" / "research_plan.json"), work_dir)
        screening = load_json(SKILL_DIR / "examples" / "sample_work" / "screening_log.json")
        evidence = load_json(SKILL_DIR / "examples" / "sample_work" / "evidence_records.json")
        unc = load_json(SKILL_DIR / "examples" / "sample_work" / "uncertainty_and_gaps.json")
        synth = load_json(SKILL_DIR / "examples" / "sample_work" / "synthesis_draft.json")

        # 2a: Unaddressed conflict -> must raise CRITICAL UNADDRESSED_CONFLICT
        mat_no_conf = compile_matrix(corpus, plan, screening, evidence, conflicts_input=[], uncertainty_input=unc)
        rep_no_conf = verify_all(corpus, plan, mat_no_conf, synth)
        codes_a = {i["code"] for i in rep_no_conf["issues"]}
        assert rep_no_conf["passed"] is False
        assert "UNADDRESSED_CONFLICT" in codes_a, f"Expected UNADDRESSED_CONFLICT, got {codes_a}"
        assert rep_no_conf["recommended_status"] != "ok"

        # 2b: Boilerplate dismissal -> must raise CRITICAL BOILERPLATE_CONFLICT_DISMISSAL
        boilerplate_conf = [
            {
                "sq_id": "SQ3_PRESSURE_CONF",
                "metric": "critical_current_density",
                "source_ids": ["SRC_CHEN2023", "SRC_KIM2024"],
                "resolution_type": "unresolved_genuine_conflict",
                "condition_analysis": "尚存争议",
                "scope_boundary": "",
            }
        ]
        mat_bp = compile_matrix(corpus, plan, screening, evidence, conflicts_input=boilerplate_conf, uncertainty_input=unc)
        rep_bp = verify_all(corpus, plan, mat_bp, synth)
        codes_b = {i["code"] for i in rep_bp["issues"]}
        assert "BOILERPLATE_CONFLICT_DISMISSAL" in codes_b, f"Expected BOILERPLATE_CONFLICT_DISMISSAL, got {codes_b}"

        # 2c: Proper condition analysis -> passes
        good_conf = load_json(SKILL_DIR / "examples" / "sample_work" / "conflicts.json")
        mat_ok = compile_matrix(corpus, plan, screening, evidence, conflicts_input=good_conf, uncertainty_input=unc)
        rep_ok = verify_all(corpus, plan, mat_ok, synth)
        assert rep_ok["passed"] is True
        assert rep_ok["conflict_resolution_rate"] == 1.0

        return (
            f"unaddressed_blocked={sorted(codes_a)}, boilerplate_blocked={sorted(codes_b)}, "
            f"resolved_rate={rep_ok['conflict_resolution_rate']}"
        )


def test_03_insufficient_coverage_and_gaps() -> str:
    """Missing sub-question coverage triggers explicit retrieval_gap and honest partial status."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "out"
        insp, corpus = ingest_corpus(SKILL_DIR / "examples" / "sample_case", work_dir)
        plan_in = load_json(SKILL_DIR / "examples" / "sample_work" / "research_plan.json")
        plan_in["research_brief"]["research_questions"].append(
            {"rq_id": "RQ3", "question": "What is the >1000-cycle calendar aging rate below 1 MPa?"}
        )
        plan_in["sub_questions"].append(
            {
                "sq_id": "SQ4_CALENDAR_AGING",
                "parent_rq": "RQ3",
                "question": "What calendar aging loss occurs after >1000 cycles below 1 MPa?",
                "object": "Coated Li6PS5Cl cells",
                "mechanism_or_variable": "Calendar capacity fade",
                "method_or_intervention": ">1000 cycle aging at <1 MPa",
                "time_range": "2020-2025",
                "comparison_axis": "Coatings at <1 MPa after 1000 cycles",
                "evidence_requirement": "1000-cycle retention at <1 MPa",
                "depends_on": [],
                "perspective": "application_or_boundary",
                "search_query": "Li6PS5Cl 1000 cycles calendar aging below 1 MPa",
                "source_scope": ["primary_empirical"],
                "inclusion_rules": ["Reports >1000 cycles below 1 MPa"],
                "exclusion_rules": ["Short-term <=200 cycle tests"],
                "stop_rule": "Stop after screening all corpus studies for >1000-cycle data.",
            }
        )
        plan = compile_plan(insp, plan_in, work_dir)
        screening = load_json(SKILL_DIR / "examples" / "sample_work" / "screening_log.json")
        evidence = load_json(SKILL_DIR / "examples" / "sample_work" / "evidence_records.json")
        conflicts = load_json(SKILL_DIR / "examples" / "sample_work" / "conflicts.json")
        unc = load_json(SKILL_DIR / "examples" / "sample_work" / "uncertainty_and_gaps.json")
        synth = load_json(SKILL_DIR / "examples" / "sample_work" / "synthesis_draft.json")

        # 3a: Overclaiming RQ3 as 'answered' despite 0 coverage must trigger OVERCLAIMED_RQ_STATUS
        synth_overclaim = json.loads(json.dumps(synth))
        synth_overclaim["rq_answers"].append(
            {
                "rq_id": "RQ3",
                "answer_status": "answered",
                "answer": "Calendar aging is minimal.",
                "supporting_evidence_ids": [],
            }
        )
        mat = compile_matrix(corpus, plan, screening, evidence, conflicts, unc, work_dir)
        assert any(g["sq_id"] == "SQ4_CALENDAR_AGING" for g in mat["uncertainty_and_gaps"]["retrieval_gaps"])
        rep_bad = verify_all(corpus, plan, mat, synth_overclaim, work_dir)
        bad_codes = {i["code"] for i in rep_bad["issues"]}
        assert "OVERCLAIMED_RQ_STATUS" in bad_codes
        assert "UNSUPPORTED_RQ_ANSWER" in bad_codes

        # 3b: Honest cannot_determine for RQ3 -> partial status, passes validation
        synth["rq_answers"].append(
            {
                "rq_id": "RQ3",
                "answer_status": "cannot_determine",
                "answer": "Cannot determine: no corpus study tested >1000 cycles below 1 MPa.",
                "supporting_evidence_ids": [],
            }
        )
        dump_json(work_dir / "synthesis_draft.json", synth)
        rep_honest = verify_all(corpus, plan, mat, synth, work_dir)
        assert rep_honest["passed"] is True, f"Expected pass, got issues={rep_honest['issues']}"
        assert rep_honest["recommended_status"] == "partial"
        fin = assemble_and_finalize(work_dir, out_dir)
        assert fin["validation"]["passed"] is True
        assert fin["result"]["status"] == "partial"

        return (
            f"auto_retrieval_gaps={len(mat['uncertainty_and_gaps']['retrieval_gaps'])}, "
            f"sq_coverage_rate={rep_honest['sq_coverage_rate']}, final_status={fin['result']['status']}"
        )


def test_04_ungrounded_claims_and_locator_guards() -> str:
    """Fake sources, fabricated PDF pages, altered quotes, and numeric mismatches are quarantined."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        work_dir = tmp_path / "work"
        insp, corpus = ingest_corpus(SKILL_DIR / "examples" / "sample_case", work_dir)
        plan = compile_plan(insp, load_json(SKILL_DIR / "examples" / "sample_work" / "research_plan.json"), work_dir)
        screening = load_json(SKILL_DIR / "examples" / "sample_work" / "screening_log.json")
        conflicts = load_json(SKILL_DIR / "examples" / "sample_work" / "conflicts.json")
        unc = load_json(SKILL_DIR / "examples" / "sample_work" / "uncertainty_and_gaps.json")
        synth = load_json(SKILL_DIR / "examples" / "sample_work" / "synthesis_draft.json")

        bad_evidence = [
            {
                "evidence_id": "EV_FAKE_SRC",
                "sq_id": "SQ1_OXIDE_PERF",
                "source_id": "SRC_NONEXISTENT_999",
                "locator_type": "paragraph_id",
                "locator_value": "P1",
                "quote": "Fabricated study quote.",
                "epistemic_level": "material_fact",
                "claim_text": "Fake claim.",
                "comparison_fields": {"metric": "ccd", "value_or_outcome": "5.0", "direction": "positive"},
            },
            {
                "evidence_id": "EV_FAKE_PDF",
                "sq_id": "SQ1_OXIDE_PERF",
                "source_id": "SRC_CHEN2023",
                "locator_type": "pdf_page",
                "locator_value": "page_4",
                "quote": "Some quote",
                "epistemic_level": "material_fact",
                "claim_text": "Claim with fabricated pdf page.",
                "comparison_fields": {"metric": "ccd", "value_or_outcome": "1.80", "direction": "positive"},
            },
            {
                "evidence_id": "EV_ALTERED_QUOTE",
                "sq_id": "SQ2_HYBRID_PERF",
                "source_id": "SRC_PATEL2024",
                "locator_type": "paragraph_id",
                "locator_value": "P1",
                "quote": "Li3InCl6-PEO achieved 99.9% retention over 5000 cycles.",
                "epistemic_level": "material_fact",
                "claim_text": "Altered quote.",
                "comparison_fields": {"metric": "retention", "value_or_outcome": "99.9%", "direction": "positive"},
            },
            {
                "evidence_id": "EV_BAD_NUM",
                "sq_id": "SQ1_OXIDE_PERF",
                "source_id": "SRC_CHEN2023",
                "locator_type": "paragraph_id",
                "locator_value": "P1",
                "quote": "At an applied stack pressure of 25 MPa and 25 C, conformal 8 nm ALD LiNbO3 coatings on Li6PS5Cl raised the critical current density from 0.40 mA/cm2 (uncoated) to 1.80 mA/cm2 in Li|Li6PS5Cl|Li symmetric cells.",
                "epistemic_level": "material_fact",
                "claim_text": "CCD rose to 9.99 mA/cm2.",
                "comparison_fields": {"metric": "ccd", "value_or_outcome": "9.99 mA/cm2", "direction": "positive"},
            },
        ]
        mat = compile_matrix(corpus, plan, screening, bad_evidence, conflicts, unc)
        rep = verify_all(corpus, plan, mat, synth)
        codes = {i["code"] for i in rep["issues"]}
        assert "MISSING_SOURCE" in codes
        assert "FABRICATED_PDF_PAGE" in codes
        assert "UNVERIFIED_QUOTE" in codes
        assert "NUMERIC_UNGROUNDED" in codes
        assert rep["quarantined_evidence_count"] == 3
        assert rep["recommended_status"] != "ok"

        return f"caught_codes={sorted(codes)}, quarantined={rep['quarantined_evidence_count']}"


def test_05_malformed_inputs() -> str:
    """Cyclic DAG, corrupted JSON alongside valid MD, and NaN/placeholder validator failures."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # 5a: Cyclic depends_on in plan
        insp_dummy = {"case_id": "c-mal", "topic": "Cycle test", "questions": [{"rq_id": "RQ1", "question": "Q"}]}
        cyclic_plan = load_json(SKILL_DIR / "examples" / "sample_work" / "research_plan.json")
        cyclic_plan["sub_questions"][0]["depends_on"] = ["SQ3_PRESSURE_CONF"]
        res_cycle = compile_plan(insp_dummy, cyclic_plan)
        assert res_cycle["valid"] is False
        assert any("Cyclic dependency" in e for e in res_cycle["errors"])

        # 5b: Corrupted JSON alongside valid Markdown
        in_dir = tmp_path / "mal_input"
        in_dir.mkdir()
        dump_json(in_dir / "case.json", {"case_id": "mal-001", "topic": "Malformed test", "research_questions": ["Q1"]})
        (in_dir / "broken.json").write_text("{not valid json", encoding="utf-8")
        (in_dir / "valid_note.md").write_text("# Valid Study\n\nMeasured conductivity was 2.4 mS/cm at 25 C.\n", encoding="utf-8")
        insp, corpus = ingest_corpus(in_dir, tmp_path / "work")
        assert insp["status"] == "partial"
        assert len(corpus["corrupted_files"]) == 1
        assert len(corpus["sources"]) == 1

        # 5c: Placeholder and NaN guard in validate_output_bundle
        bad_out = tmp_path / "bad_out"
        bad_out.mkdir()
        bad_result = {
            "case_id": "mal-001",
            "status": "ok",
            "research_brief": {"topic": "T", "research_questions": [], "scope": "S", "core_angle": "A"},
            "question_decomposition": {"sub_questions": [], "execution_waves": [], "dependency_edges": []},
            "search_plan": {"waves": [], "deduplication_notes": [], "stop_rules": []},
            "screening_log": [],
            "tool_trace": [],
            "sources": [],
            "evidence_matrix": [],
            "conflicts": [],
            "synthesis": {"taxonomy_branches": [], "cross_branch_insights": [], "weaving_summary": {}},
            "rq_answers": [],
            "uncertainty_and_gaps": {"material_facts": [], "reasonable_inferences": [], "cannot_determine": [], "biases": [], "retrieval_gaps": []},
            "verification_summary": {"passed": True, "critical_count": 0, "major_count": 0, "minor_count": 0, "citation_trace_rate": 0.0, "sq_coverage_rate": 0.0},
            "limitations": ["TBD pending check"],
            "change_records": [],
        }
        (bad_out / "result.json").write_text(json.dumps(bad_result), encoding="utf-8")
        val = validate_output_bundle(bad_out, in_dir / "case.json")
        assert val["passed"] is False
        assert any("placeholder" in e for e in val["errors"])
        assert any("sources list is empty" in e for e in val["errors"])

        return f"cycle_caught=True, partial_corrupt_isolated=1/1, validator_errors={val['error_count']}"


def test_06_empty_input() -> str:
    """Empty input directory emits honest status='failed' without fabricating sources."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        empty_in = tmp_path / "empty_in"
        empty_in.mkdir()
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "out"

        proc = _run_cli(["run-bundle", "--input-dir", str(empty_in), "--work-dir", str(work_dir), "--output-dir", str(out_dir)])
        assert proc.returncode == 0, f"Empty input should exit cleanly with honest failed result: {proc.stderr}"
        res = load_json(out_dir / "result.json")
        val = load_json(out_dir / "validation_report.json")
        assert res["status"] == "failed"
        assert len(res["sources"]) == 0
        assert len(res["limitations"]) >= 1
        assert val["passed"] is True

        return f"status={res['status']}, sources=0, validation_passed={val['passed']}"


def test_07_package_hygiene() -> str:
    """Verify file count, size, UTF-8 text-only hygiene, YAML frontmatter, SUBMISSION.md, and GITHUB_URL.txt."""
    all_items = list(SKILL_DIR.rglob("*"))
    for p in all_items:
        assert not p.is_symlink(), f"Symlink forbidden: {p}"
        assert "__pycache__" not in p.parts, f"__pycache__ forbidden: {p}"
        assert p.suffix.lower() != ".pyc", f".pyc forbidden: {p}"

    files = [p for p in all_items if p.is_file()]
    assert len(files) <= 45, f"Too many files: {len(files)} > 45"
    total_bytes = sum(p.stat().st_size for p in files)
    assert total_bytes < 1_800_000, f"Total size too large: {total_bytes} bytes"

    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for p in files:
        assert p.stat().st_size < 500_000, f"File exceeds 500KB: {p}"
        text = p.read_bytes().decode("utf-8")  # strictly UTF-8 text, no binaries
        assert not secret_re.search(text), f"Potential secret token in {p}"

    # Validate SKILL.md YAML frontmatter
    skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", skill_text, re.DOTALL)
    assert fm_match, "SKILL.md missing YAML frontmatter"
    fm = fm_match.group(1)
    assert "name:" in fm and "description:" in fm

    # Validate SUBMISSION.md exact three top-level ## sections
    sub_text = (SKILL_DIR / "SUBMISSION.md").read_text(encoding="utf-8")
    h2s = re.findall(r"^##\s+(.+)$", sub_text, re.MULTILINE)
    assert h2s == ["好任务", "好作品", "好效果"], f"SUBMISSION.md ## headings must be ['好任务', '好作品', '好效果'], got {h2s}"

    # Validate GITHUB_URL.txt
    gh = (SKILL_DIR / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()
    assert gh[0].strip() == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/agent-f8fb8bda"

    return f"files={len(files)}/45, total_bytes={total_bytes}/1800000, utf8_clean=True, headings={h2s}"


def main() -> int:
    tests = [
        test_01_normal_end_to_end,
        test_02_conflicting_sources,
        test_03_insufficient_coverage_and_gaps,
        test_04_ungrounded_claims_and_locator_guards,
        test_05_malformed_inputs,
        test_06_empty_input,
        test_07_package_hygiene,
    ]
    results: list[dict[str, str]] = []
    failures = 0
    for fn in tests:
        try:
            detail = fn()
            results.append({"test": fn.__name__, "status": "PASS", "detail": detail})
            print(f"[PASS] {fn.__name__}: {detail}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            results.append({"test": fn.__name__, "status": "FAIL", "detail": str(exc)})
            print(f"[FAIL] {fn.__name__}: {exc}")

    print(json.dumps({"total": len(tests), "passed": len(tests) - failures, "failed": failures}, ensure_ascii=False))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
