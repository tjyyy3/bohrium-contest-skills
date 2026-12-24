"""Comprehensive offline and adversarial self-test suite for agent-f8fb8bda Deep Research Skill."""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import dump_json, load_json  # noqa: E402
from ingest_sources import ingest_corpus  # noqa: E402
from pipeline import assemble_and_finalize, validate_output_bundle  # noqa: E402
from plan_compiler import compile_matrix, compile_plan  # noqa: E402
from verify_claims import verify_all  # noqa: E402

ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}


def _run_cli(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "pipeline.py"), *args],
        cwd=str(cwd or SKILL_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _load_sample_workspace() -> dict:
    return load_json(SKILL_DIR / "examples" / "sample_work" / "research_workspace.json")


def test_01_normal_two_command_end_to_end() -> str:
    """Mandatory 2-command workflow (inspect -> finalize) passes deduplication, coverage_matrix, and output_contract."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        input_dir = tmp_path / "input"
        shutil.copytree(SKILL_DIR / "examples" / "sample_case", input_dir)
        # Inject a duplicate Markdown representation of SRC_CHEN2023 to verify multi-format deduplication
        (input_dir / "dup_chen.md").write_text(
            "# Aldehyde-Free ALD LiNbO3 Interlayers Elevate Critical Current Density in Pressurized Li6PS5Cl Symmetric Cells\n\n"
            "Supplementary note confirming identical pressurized symmetric cell protocol.\n",
            encoding="utf-8",
        )
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "output"

        # Command 1: inspect (run from an unrelated CWD to verify CWD independence)
        p1 = _run_cli(["inspect", "--input-dir", str(input_dir), "--work-dir", str(work_dir)], cwd=tmp_path)
        assert p1.returncode == 0, f"inspect failed: stdout={p1.stdout!r} stderr={p1.stderr!r}"
        assert (work_dir / "research_workspace.template.json").exists()

        # Copy authored workspace into work_dir
        shutil.copy2(
            SKILL_DIR / "examples" / "sample_work" / "research_workspace.json",
            work_dir / "research_workspace.json",
        )

        # Command 2: finalize
        p2 = _run_cli(
            [
                "finalize",
                "--work-dir",
                str(work_dir),
                "--output-dir",
                str(out_dir),
                "--case-json",
                str(input_dir / "case.json"),
                "--strict-verify",
            ],
            cwd=tmp_path,
        )
        assert p2.returncode == 0, f"finalize failed: stdout={p2.stdout!r} stderr={p2.stderr!r}"

        result = load_json(out_dir / "result.json")
        val = load_json(out_dir / "validation_report.json")
        assert val["passed"] is True, f"Validation errors: {val}"
        assert result["case_id"] == "example-li6ps5cl-interface-001"
        assert result["status"] == "ok", f"Expected status=ok, got {result['status']}"
        assert len(result["sources"]) == 4, f"Expected 4 deduplicated sources, got {len(result['sources'])}"
        assert len(result["coverage_matrix"]) == 3
        assert len(result["replanning_log"]) == 1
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
            f"coverage_rows={len(result['coverage_matrix'])}, verified_ev={len(result['evidence_matrix'])}/6, "
            f"in_sentence_cmp={result['synthesis']['weaving_summary']['in_sentence_comparisons']}"
        )


def test_02_conflicts_metric_norm_and_unresolved_honesty() -> str:
    """Metric-normalized contradiction detection, anti-boilerplate, fabricated-ref block, and unresolved conflict honesty."""
    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp) / "work"
        insp, corpus = ingest_corpus(SKILL_DIR / "examples" / "sample_case", work_dir)
        ws = _load_sample_workspace()
        plan = compile_plan(insp, ws["research_plan"], work_dir)

        # Mutate metric spacing in EV003 ("critical current density" vs "critical_current_density")
        ev_spaced = json.loads(json.dumps(ws["evidence_records"]))
        ev_spaced[2]["comparison_fields"]["metric"] = "Critical Current Density"

        # 2a: Unaddressed conflict across punctuation-variant metric names must still trigger UNADDRESSED_CONFLICT
        mat_no_conf = compile_matrix(corpus, plan, ws["screening_log"], ev_spaced, conflicts_input=[], uncertainty_input=ws["uncertainty_and_gaps"])
        rep_a = verify_all(corpus, plan, mat_no_conf, ws["synthesis_draft"])
        codes_a = {i["code"] for i in rep_a["issues"]}
        assert "UNADDRESSED_CONFLICT" in codes_a, f"Expected UNADDRESSED_CONFLICT across spaced metric, got {codes_a}"

        # 2b: Embedded boilerplate dismissal must trigger BOILERPLATE_CONFLICT_DISMISSAL
        bp_conf = [
            {
                "sq_id": "SQ3_PRESSURE_CONF",
                "metric": "critical_current_density",
                "source_ids": ["SRC_CHEN2023", "SRC_KIM2024"],
                "resolution_type": "condition_explained",
                "condition_analysis": "Studies show mixed results and further study is needed.",
                "scope_boundary": "unclear",
            }
        ]
        mat_bp = compile_matrix(corpus, plan, ws["screening_log"], ev_spaced, conflicts_input=bp_conf, uncertainty_input=ws["uncertainty_and_gaps"])
        rep_b = verify_all(corpus, plan, mat_bp, ws["synthesis_draft"])
        codes_b = {i["code"] for i in rep_b["issues"]}
        assert "BOILERPLATE_CONFLICT_DISMISSAL" in codes_b, f"Expected BOILERPLATE_CONFLICT_DISMISSAL, got {codes_b}"

        # 2c: Fabricated source/evidence reference in conflicts[] must trigger CONFLICT_UNVERIFIED_REF
        fake_ref_conf = [
            {
                "sq_id": "SQ3_PRESSURE_CONF",
                "metric": "critical_current_density",
                "source_ids": ["SRC_CHEN2023", "SRC_GHOST999"],
                "evidence_ids": ["EV001", "EV999"],
                "resolution_type": "methodological_confound",
                "condition_analysis": "SRC_CHEN2023 and SRC_GHOST999 used differing baseline normalization protocols across 25 MPa vs 5 MPa.",
                "scope_boundary": "Valid only for symmetric cells.",
            }
        ]
        mat_fake = compile_matrix(corpus, plan, ws["screening_log"], ev_spaced, conflicts_input=fake_ref_conf, uncertainty_input=ws["uncertainty_and_gaps"])
        rep_fake = verify_all(corpus, plan, mat_fake, ws["synthesis_draft"])
        codes_fake = {i["code"] for i in rep_fake["issues"]}
        assert "CONFLICT_UNVERIFIED_REF" in codes_fake, f"Expected CONFLICT_UNVERIFIED_REF, got {codes_fake}"

        # 2d: unresolved_genuine_conflict must require cannot_determine log AND downgrade RQ2 from 'answered'
        unres_conf = [
            {
                "sq_id": "SQ3_PRESSURE_CONF",
                "metric": "critical_current_density",
                "source_ids": ["SRC_CHEN2023", "SRC_KIM2024"],
                "evidence_ids": ["EV001", "EV003"],
                "resolution_type": "unresolved_genuine_conflict",
                "condition_analysis": "SRC_CHEN2023 (1.80 mA/cm2 at 25 MPa) and SRC_KIM2024 (0.45 mA/cm2 at 1.5 MPa) diverge without controlled pressure sweep.",
                "scope_boundary": "Intermediate pressure regime (2-20 MPa) remains unresolved pending controlled sweep.",
            }
        ]
        mat_unres = compile_matrix(corpus, plan, ws["screening_log"], ev_spaced, conflicts_input=unres_conf, uncertainty_input=ws["uncertainty_and_gaps"])
        rep_unres = verify_all(corpus, plan, mat_unres, ws["synthesis_draft"])
        codes_unres = {i["code"] for i in rep_unres["issues"]}
        assert "UNLOGGED_UNRESOLVED_CONFLICT" in codes_unres, f"Expected UNLOGGED_UNRESOLVED_CONFLICT, got {codes_unres}"
        assert "OVERCLAIMED_UNRESOLVED_CONFLICT" in codes_unres, f"Expected OVERCLAIMED_UNRESOLVED_CONFLICT, got {codes_unres}"
        assert rep_unres["recommended_status"] != "ok"

        # 2e: Proper condition analysis passes with conflict_resolution_rate == 1.0
        mat_ok = compile_matrix(corpus, plan, ws["screening_log"], ev_spaced, conflicts_input=ws["conflicts"], uncertainty_input=ws["uncertainty_and_gaps"])
        rep_ok = verify_all(corpus, plan, mat_ok, ws["synthesis_draft"])
        assert rep_ok["passed"] is True, f"Expected pass, got {rep_ok['issues']}"
        assert rep_ok["conflict_resolution_rate"] == 1.0

        return (
            f"spaced_metric_caught=True, boilerplate_caught=True, fake_ref_caught=True, "
            f"unresolved_enforced=True, resolved_rate={rep_ok['conflict_resolution_rate']}"
        )


def test_03_coverage_gaps_boilerplate_and_honest_abstention() -> str:
    """Missing SQ coverage generates corpus_absence gap, blocks boilerplate gaps/overclaiming, and yields honest partial."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "out"
        insp, corpus = ingest_corpus(SKILL_DIR / "examples" / "sample_case", work_dir)
        ws = _load_sample_workspace()
        ws["research_plan"]["research_brief"]["research_questions"].append(
            {"rq_id": "RQ3", "question": "What is the >1000-cycle calendar aging rate below 1 MPa?"}
        )
        ws["research_plan"]["sub_questions"].append(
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
        plan = compile_plan(insp, ws["research_plan"], work_dir)

        # 3a: Boilerplate retrieval_gap must trigger BOILERPLATE_GAP
        unc_bp = json.loads(json.dumps(ws["uncertainty_and_gaps"]))
        unc_bp["retrieval_gaps"] = [
            {"sq_id": "SQ4_CALENDAR_AGING", "gap_type": "corpus_absence", "description": "More research is needed.", "impact": "Unknown"}
        ]
        mat_bp = compile_matrix(corpus, plan, ws["screening_log"], ws["evidence_records"], ws["conflicts"], unc_bp, work_dir)
        synth_overclaim = json.loads(json.dumps(ws["synthesis_draft"]))
        synth_overclaim["rq_answers"].append(
            {"rq_id": "RQ3", "answer_status": "answered", "answer": "Calendar aging is minimal.", "supporting_evidence_ids": []}
        )
        rep_bad = verify_all(corpus, plan, mat_bp, synth_overclaim, work_dir)
        bad_codes = {i["code"] for i in rep_bad["issues"]}
        assert "BOILERPLATE_GAP" in bad_codes, f"Expected BOILERPLATE_GAP, got {bad_codes}"
        assert "OVERCLAIMED_RQ_STATUS" in bad_codes
        assert "UNSUPPORTED_RQ_ANSWER" in bad_codes

        # 3b: Auto-populated non-boilerplate gap + honest cannot_determine -> status='partial', passes validation
        ws["synthesis_draft"]["rq_answers"].append(
            {
                "rq_id": "RQ3",
                "answer_status": "cannot_determine",
                "answer": "Cannot determine: zero corpus studies tested >1000 cycles below 1 MPa.",
                "supporting_evidence_ids": [],
            }
        )
        dump_json(work_dir / "research_workspace.json", ws)
        fin = assemble_and_finalize(work_dir, out_dir)
        assert fin["validation"]["passed"] is True, f"Validation failed: {fin['validation']}"
        assert fin["verification"]["passed"] is True, f"Verification failed: {fin['verification']['issues']}"
        assert fin["result"]["status"] == "partial"
        sq4_cov = [c for c in fin["result"]["coverage_matrix"] if c["sq_id"] == "SQ4_CALENDAR_AGING"][0]
        assert sq4_cov["coverage_status"] == "gap_documented"

        return (
            f"boilerplate_gap_blocked=True, sq_coverage_rate={fin['verification']['sq_coverage_rate']}, "
            f"sq4_status={sq4_cov['coverage_status']}, final_status={fin['result']['status']}"
        )


def test_04_ungrounded_claims_excluded_sources_and_numeric_fidelity() -> str:
    """Fake/excluded sources, fabricated PDF pages, altered quotes, numeric drift, and negation flips are caught."""
    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp) / "work"
        insp, corpus = ingest_corpus(SKILL_DIR / "examples" / "sample_case", work_dir)
        ws = _load_sample_workspace()
        plan = compile_plan(insp, ws["research_plan"], work_dir)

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
                "evidence_id": "EV_EXCLUDED_SRC",
                "sq_id": "SQ1_OXIDE_PERF",
                "source_id": "SRC_LIU2022_COMM",
                "locator_type": "paragraph_id",
                "locator_value": "P1",
                "quote": "High-throughput roll-to-roll sulfide processing remains costly compared to liquid carbonate cells, though quantitative interfacial metrics are omitted in this commentary.",
                "epistemic_level": "material_fact",
                "claim_text": "Commentary cites scale-up cost.",
                "comparison_fields": {"metric": "cost", "value_or_outcome": "high", "direction": "negative"},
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
                "evidence_id": "EV_CLAIM_ONLY_BAD_NUM",
                "sq_id": "SQ_UNDECLARED",
                "source_id": "SRC_CHEN2023",
                "locator_type": "paragraph_id",
                "locator_value": "P1",
                "quote": "At an applied stack pressure of 25 MPa and 25 C, conformal 8 nm ALD LiNbO3 coatings on Li6PS5Cl raised the critical current density from 0.40 mA/cm2 (uncoated) to 1.80 mA/cm2 in Li|Li6PS5Cl|Li symmetric cells.",
                "epistemic_level": "material_fact",
                "claim_text": "CCD did not reach 9.99 mA/cm2 in Li6PS5Cl.",
                "comparison_fields": {"metric": "ccd", "value_or_outcome": "1.8 mA/cm2", "direction": "positive"},
            },
            {
                "evidence_id": "EV_NULL_FLIPPED_POS",
                "sq_id": "SQ3_PRESSURE_CONF",
                "source_id": "SRC_KIM2024",
                "locator_type": "paragraph_id",
                "locator_value": "P1",
                "quote": "Under low stack pressure of 1.5 MPa at 25 C, 10 nm LiNbO3-coated Li6PS5Cl exhibited no significant CCD improvement (0.45 mA/cm2 vs 0.42 mA/cm2 uncoated) and interfacial resistance increased by 65% after 20 cycles.",
                "epistemic_level": "material_fact",
                "claim_text": "At 1.5 MPa, 10 nm LiNbO3 improved CCD to 0.45 mA/cm2.",
                "comparison_fields": {"metric": "ccd_flip", "value_or_outcome": "0.45 mA/cm2", "direction": "positive"},
            },
        ]
        mat = compile_matrix(corpus, plan, ws["screening_log"], bad_evidence, ws["conflicts"], ws["uncertainty_and_gaps"])
        rep = verify_all(corpus, plan, mat, ws["synthesis_draft"])
        codes = {i["code"] for i in rep["issues"]}
        for expected in (
            "MISSING_SOURCE",
            "EXCLUDED_SOURCE_CITED",
            "FABRICATED_PDF_PAGE",
            "UNVERIFIED_QUOTE",
            "NUMERIC_UNGROUNDED",
            "NEGATION_POLARITY_ALERT",
            "UNKNOWN_SQ_ID",
        ):
            assert expected in codes, f"Expected {expected}, got {codes}"
        # Confirm 1.8 == 1.80 did NOT fail numeric check (only 9.99 should be flagged)
        num_issues = [i["message"] for i in rep["issues"] if i["code"] == "NUMERIC_UNGROUNDED"]
        assert all("9.99" in m and "1.8" not in m and "'6'" not in m for m in num_issues), f"Unexpected numeric alert: {num_issues}"
        assert rep["quarantined_evidence_count"] == 4

        return f"caught={len(codes)} defect classes, quarantined={rep['quarantined_evidence_count']}, formula_fp=0"


def test_05_dynamic_json_schema_output_contract() -> str:
    """Dynamic output_contract supports JSON Schema properties/required, nested dot-paths, and strict type checks."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir = tmp_path / "in"
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "out"
        shutil.copytree(SKILL_DIR / "examples" / "sample_case", in_dir)

        case_data = load_json(in_dir / "case.json")
        case_data["output_contract"] = {
            "required": ["case_id", "status", "evidence_table", "custom_metrics"],
            "properties": {
                "evidence_table": {"type": "array"},
                "custom_metrics": {
                    "type": "object",
                    "required": ["screened_count", "protocol_tag"],
                    "properties": {
                        "screened_count": {"type": "integer"},
                        "protocol_tag": {"type": "string"},
                    },
                },
            },
            "required_files": [{"path": "result.json", "required": True}, "report.md"],
        }
        dump_json(in_dir / "case.json", case_data)

        ingest_corpus(in_dir, work_dir)
        ws = _load_sample_workspace()

        # 5a: Missing custom_metrics must FAIL validation (never silently fabricated!)
        dump_json(work_dir / "research_workspace.json", ws)
        fin_missing = assemble_and_finalize(work_dir, out_dir, in_dir / "case.json")
        assert fin_missing["validation"]["passed"] is False
        assert any("custom_metrics" in e for e in fin_missing["validation"]["errors"])

        # 5b: Wrong type for custom_metrics.screened_count (string instead of integer) must FAIL validation
        ws["extra_fields"] = {
            "custom_metrics.screened_count": "four",
            "custom_metrics.protocol_tag": "PRISMA-like",
        }
        dump_json(work_dir / "research_workspace.json", ws)
        fin_bad_type = assemble_and_finalize(work_dir, out_dir, in_dir / "case.json")
        assert fin_bad_type["validation"]["passed"] is False
        assert any("Type mismatch" in e and "screened_count" in e for e in fin_bad_type["validation"]["errors"])

        # 5c: Exact schema-compliant extra_fields + auto-mapped alias evidence_table passes cleanly
        ws["extra_fields"] = {
            "custom_metrics.screened_count": 4,
            "custom_metrics.protocol_tag": "PRISMA-like",
        }
        dump_json(work_dir / "research_workspace.json", ws)
        fin_ok = assemble_and_finalize(work_dir, out_dir, in_dir / "case.json")
        assert fin_ok["validation"]["passed"] is True, f"Expected pass, got {fin_ok['validation']}"
        assert isinstance(fin_ok["result"]["evidence_table"], list)
        assert fin_ok["result"]["custom_metrics"]["screened_count"] == 4

        return "missing_blocked=True, type_mismatch_blocked=True, nested_schema_passed=True"


def test_06_multiformat_corpus_cjk_comparison_and_collision_safety() -> str:
    """JSONL/HTML/XML/CSV ingestion, subdir stem-collision isolation, task.md RQ parsing, and CJK in-sentence comparison."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir = tmp_path / "in"
        (in_dir / "study_a").mkdir(parents=True)
        (in_dir / "study_b").mkdir(parents=True)
        work_dir = tmp_path / "work"

        # case.json intentionally omits research_questions to test task.md fallback
        dump_json(in_dir / "case.json", {"case_id": "multiformat-cjk-001", "topic": "多源高温催化稳定性评估"})
        (in_dir / "task.md").write_text(
            "# 多源高温催化稳定性评估\n\n- RQ1: 不同载体在 600 C 下的烧结速率有何差异？\n",
            encoding="utf-8",
        )
        # JSONL with 2 valid objects and 1 corrupted line
        (in_dir / "records.jsonl").write_text(
            json.dumps({"source_id": "SRC_A", "title": "Al2O3 Support Study", "body": "在600 C下持续100小时后，分散度保持在78%。"}, ensure_ascii=False) + "\n"
            "{broken jsonl line\n"
            + json.dumps({"source_id": "SRC_B", "title": "CeO2 Support Study", "pages": [{"page": 2, "text": "在600 C下持续100小时后，分散度提升至91%。"}]}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        # HTML file
        (in_dir / "web_note.html").write_text(
            "<html><head><title>Catalyst Note</title><script>var x=1;</script></head>"
            "<body><p>Thermal sintering dominates above 650 C.</p></body></html>",
            encoding="utf-8",
        )
        # Two distinct files in different subdirectories sharing the stem "notes.md" (must NOT collapse!)
        (in_dir / "study_a" / "notes.md").write_text("Study A lab log: baseline pressure 1 bar.\n", encoding="utf-8")
        (in_dir / "study_b" / "notes.md").write_text("Study B lab log: high pressure 10 bar.\n", encoding="utf-8")

        insp, corpus = ingest_corpus(in_dir, work_dir)
        assert insp["status"] == "partial"  # due to 1 corrupted JSONL line
        assert len(insp["questions"]) == 1 and insp["questions"][0]["rq_id"] == "RQ1"
        assert len(corpus["corrupted_files"]) == 1
        assert len(corpus["sources"]) == 5, f"Expected 5 distinct sources (no subdir stem collision), got {[s['source_id'] for s in corpus['sources']]}"
        src_b = [s for s in corpus["sources"] if s["source_id"] == "SRC_B"][0]
        assert src_b["pdf_page_available"] is True and "page_2" in src_b["locators"]

        # Verify CJK in-sentence cross-comparison without ASCII spaces around source_ids
        plan = compile_plan(insp, None, work_dir)
        screening = [{"source_id": s["source_id"], "decision": "included", "sq_ids": ["SQ1_MAIN"], "reason": "In scope"} for s in corpus["sources"]]
        ev = [
            {
                "evidence_id": "EV1",
                "sq_id": "SQ1_MAIN",
                "source_id": "SRC_A",
                "locator_type": "paragraph_id",
                "locator_value": "P",
                "quote": "在600 C下持续100小时后，分散度保持在78%。",
                "epistemic_level": "material_fact",
                "claim_text": "600 C下100小时后分散度为78%。",
                "comparison_fields": {"metric": "dispersion", "value_or_outcome": "78%", "direction": "positive"},
            },
            {
                "evidence_id": "EV2",
                "sq_id": "SQ1_MAIN",
                "source_id": "SRC_B",
                "locator_type": "pdf_page",
                "locator_value": "page_2",
                "quote": "在600 C下持续100小时后，分散度提升至91%。",
                "epistemic_level": "material_fact",
                "claim_text": "600 C下100小时后分散度达91%。",
                "comparison_fields": {"metric": "dispersion", "value_or_outcome": "91%", "direction": "positive"},
            },
        ]
        synth = {
            "taxonomy_branches": [
                {
                    "theme": "载体高温分散度对比",
                    "evidence_ids": ["EV1", "EV2"],
                    "narrative": "与SRC_A相比，SRC_B在600 C下100小时后的分散度从78%提升至91%。",
                }
            ],
            "cross_branch_insights": ["CeO2 载体在600 C下抗烧结能力优于 Al2O3。"],
            "rq_answers": [{"rq_id": "RQ1", "answer_status": "answered", "answer": "SRC_B优于SRC_A。", "supporting_evidence_ids": ["EV1", "EV2"]}],
        }
        mat = compile_matrix(corpus, plan, screening, ev)
        rep = verify_all(corpus, plan, mat, synth)
        assert rep["in_sentence_comparisons"] == 1, f"CJK comparison missed: {rep}"
        assert rep["passed"] is True, f"Unexpected issues: {rep['issues']}"

        return f"sources={len(corpus['sources'])} (no_collision), jsonl_corrupt_isolated=1, cjk_in_sent_cmp={rep['in_sentence_comparisons']}"


def test_07_malformed_cyclic_and_direct_finalize_on_failed() -> str:
    """Cyclic DAG blocked, direct inspect->finalize on empty input succeeds honestly, and NaN/placeholder/empty-ok blocked."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # 7a: Cyclic depends_on in plan
        insp_dummy = {"case_id": "c-mal", "topic": "Cycle test", "questions": [{"rq_id": "RQ1", "question": "Q"}]}
        ws = _load_sample_workspace()
        ws["research_plan"]["sub_questions"][0]["depends_on"] = ["SQ3_PRESSURE_CONF"]
        res_cycle = compile_plan(insp_dummy, ws["research_plan"])
        assert res_cycle["valid"] is False
        assert any("Cyclic dependency" in e for e in res_cycle["errors"])

        # 7b: Direct Command 1 (inspect) -> Command 2 (finalize) on empty input (no workspace authored!)
        empty_in = tmp_path / "empty_in"
        empty_in.mkdir()
        work_dir = tmp_path / "work_empty"
        out_dir = tmp_path / "out_empty"
        p1 = _run_cli(["inspect", "--input-dir", str(empty_in), "--work-dir", str(work_dir)])
        assert p1.returncode == 0
        p2 = _run_cli(["finalize", "--work-dir", str(work_dir), "--output-dir", str(out_dir)])
        assert p2.returncode == 0, f"Direct finalize on empty input failed: stdout={p2.stdout!r} stderr={p2.stderr!r}"
        res = load_json(out_dir / "result.json")
        val = load_json(out_dir / "validation_report.json")
        assert res["status"] == "failed"
        assert len(res["sources"]) == 0
        assert len(res["limitations"]) >= 1
        assert val["passed"] is True

        # 7c: Placeholder, empty evidence_matrix under status='ok', and NaN guard
        bad_out = tmp_path / "bad_out"
        bad_out.mkdir()
        bad_result = {
            "case_id": "mal-001",
            "status": "ok",
            "research_brief": {"topic": "T", "research_questions": [], "scope": "S", "core_angle": "A"},
            "question_decomposition": {"sub_questions": [], "execution_waves": [], "dependency_edges": []},
            "search_plan": {"waves": [], "deduplication_notes": [], "stop_rules": []},
            "coverage_matrix": [],
            "replanning_log": [],
            "screening_log": [],
            "tool_trace": [],
            "sources": [{"source_id": "S1"}],
            "evidence_matrix": [],
            "conflicts": [],
            "synthesis": {"taxonomy_branches": [], "cross_branch_insights": [], "weaving_summary": {}},
            "rq_answers": [{"rq_id": "RQ1", "answer_status": "cannot_determine", "answer": "TBD"}],
            "uncertainty_and_gaps": {"material_facts": [], "reasonable_inferences": [], "cannot_determine": [], "biases": [], "retrieval_gaps": []},
            "verification_summary": {"passed": True, "critical_count": 0, "major_count": 0, "minor_count": 0, "citation_trace_rate": float("nan"), "sq_coverage_rate": 0.0},
            "limitations": [],
            "change_records": [],
        }
        (bad_out / "result.json").write_text(json.dumps(bad_result, allow_nan=True), encoding="utf-8")
        vbad = validate_output_bundle(bad_out)
        assert vbad["passed"] is False
        assert any("non-finite" in e for e in vbad["errors"])
        assert any("placeholder" in e for e in vbad["errors"])
        assert any("evidence_matrix is empty" in e for e in vbad["errors"])
        assert any("not 'answered'" in e for e in vbad["errors"])

        return f"cycle_caught=True, direct_empty_finalize=failed(valid), bad_bundle_errors={vbad['error_count']}"


def test_08_package_hygiene_and_design_alignment() -> str:
    """Verify <=16 UTF-8 files, strict extension whitelist, no bytecode/symlinks/secrets, and doc alignment."""
    all_items = list(SKILL_DIR.rglob("*"))
    for p in all_items:
        assert not p.is_symlink(), f"Symlink forbidden: {p}"
        assert "__pycache__" not in p.parts, f"__pycache__ forbidden: {p}"
        assert p.suffix.lower() != ".pyc", f".pyc forbidden: {p}"

    files = sorted(p for p in all_items if p.is_file())
    assert len(files) <= 16, f"Too many files for streamlined package: {len(files)} > 16"
    total_bytes = sum(p.stat().st_size for p in files)
    assert total_bytes < 1_800_000, f"Total size too large: {total_bytes} bytes"

    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for p in files:
        assert p.suffix.lower() in ALLOWED_EXTENSIONS, f"Disallowed extension {p.suffix!r}: {p}"
        assert p.stat().st_size < 500_000, f"File exceeds 500KB: {p}"
        text = p.read_bytes().decode("utf-8")
        assert not secret_re.search(text), f"Potential secret token in {p}"
        if p.suffix.lower() == ".py":
            assert "sys.dont_write_bytecode = True" in text, f"Missing sys.dont_write_bytecode = True in {p}"

    # Validate SKILL.md YAML frontmatter, line budget (110-165), absolute paths, and python3 -B -X utf8
    skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_text.splitlines()
    assert 110 <= len(skill_lines) <= 165, f"SKILL.md line count {len(skill_lines)} outside [110, 165]"
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", skill_text, re.DOTALL)
    assert fm_match, "SKILL.md missing YAML frontmatter"
    fm = fm_match.group(1)
    assert "name:" in fm and "description:" in fm
    assert "/skills/weekly-skill/scripts/pipeline.py inspect" in skill_text
    assert "/skills/weekly-skill/scripts/pipeline.py finalize" in skill_text
    assert "python3 -B -X utf8" in skill_text

    # Validate SUBMISSION.md exact three top-level ## sections
    sub_text = (SKILL_DIR / "SUBMISSION.md").read_text(encoding="utf-8")
    h2s = re.findall(r"^##\s+(.+)$", sub_text, re.MULTILINE)
    assert h2s == ["好任务", "好作品", "好效果"], f"SUBMISSION.md ## headings must be ['好任务', '好作品', '好效果'], got {h2s}"

    # Validate GITHUB_URL.txt
    gh = (SKILL_DIR / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()
    assert gh[0].strip() == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/agent-f8fb8bda"

    return f"files={len(files)}/16, skill_lines={len(skill_lines)}, total_bytes={total_bytes}, utf8_clean=True"


def main() -> int:
    tests = [
        test_01_normal_two_command_end_to_end,
        test_02_conflicts_metric_norm_and_unresolved_honesty,
        test_03_coverage_gaps_boilerplate_and_honest_abstention,
        test_04_ungrounded_claims_excluded_sources_and_numeric_fidelity,
        test_05_dynamic_json_schema_output_contract,
        test_06_multiformat_corpus_cjk_comparison_and_collision_safety,
        test_07_malformed_cyclic_and_direct_finalize_on_failed,
        test_08_package_hygiene_and_design_alignment,
    ]
    failures = 0
    for fn in tests:
        try:
            detail = fn()
            print(f"[PASS] {fn.__name__}: {detail}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"[FAIL] {fn.__name__}: {exc}")

    print(json.dumps({"total": len(tests), "passed": len(tests) - failures, "failed": failures}, ensure_ascii=False))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
