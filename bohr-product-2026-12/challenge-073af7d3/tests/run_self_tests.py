#!/usr/bin/env python3
"""Comprehensive offline self-test suite for challenge-073af7d3 Skill package.

Covers:
  1. Normal multi-year, multi-format corpus (JSON + CSV + BibTeX + Markdown + RIS)
  2. Sparse / single-year corpus (verifies honest suppression of multi-year growth/bursts)
  3. Conflicting trends & opposing evidence (sub-corpus divergence + stance conflict)
  4. Malformed input & deduplication (corrupt JSONL lines, bad CSV columns, missing years, dup DOIs)
  5. Empty input (0 records -> honest insufficient_data, zero fabrication)
  6. Arbitrary output_contract validator (JSON Schema, template dict, field list, orphan citation catch, NaN/null catch)
  7. Package hygiene (UTF-8 text only, no __pycache__/.pyc, <= 45 files, < 1.8 MB, no secret patterns)
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PKG_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from analyze_trends import analyze_corpus  # noqa: E402
from common import find_non_finite, read_json, write_text_utf8  # noqa: E402
from ingest_corpus import ingest_corpus  # noqa: E402
from run_pipeline import run_pipeline  # noqa: E402
from validate_contract import validate_result  # noqa: E402


class TestResearchFrontierSkill(unittest.TestCase):
    def test_01_normal_multiformat_and_sample_case(self) -> None:
        """Multi-format ingestion + example case pipeline produces grounded trends, evolution, reps, and gaps."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Create supplementary BibTeX, CSV, RIS, and Markdown files alongside a case.json
            bib_text = """
@article{bib2020,
  title = {Message Passing Neural Network for Crystal Properties},
  author = {Alice Smith and Bob Lee},
  journal = {Journal of Chemical Information},
  year = {2020},
  doi = {10.1000/test.2020.01},
  keywords = {mpnn, crystal},
  abstract = {Uses message passing neural network for crystal formation energy prediction.}
}
"""
            csv_text = (
                "record_id,title,year,venue,citations,keywords,methods,findings,limitations\n"
                "csv2024,Graph Neural Networks for Alloy Phase Stability,2024,Acta Materialia,18,gnn;alloy,fine-tuning,Improves phase diagram prediction,Scalability remains an open problem\n"
            )
            ris_text = (
                "TY  - JOUR\n"
                "ID  - ris2021\n"
                "TI  - Graph Convolutional Network Benchmark on Molecules\n"
                "PY  - 2021\n"
                "KW  - gcn\n"
                "AB  - Evaluates graph convolutional network models on molecular benchmarks.\n"
                "ER  - \n"
            )
            md_text = "# Long-Tail Seminal Note on Equivariant Kernels (2019)\n\nIntroduced foundational equivariant kernels with few citations.\n"

            write_text_utf8(tmp_path / "extra.bib", bib_text)
            write_text_utf8(tmp_path / "extra.csv", csv_text)
            write_text_utf8(tmp_path / "extra.ris", ris_text)
            write_text_utf8(tmp_path / "note_2019.md", md_text)

            case_obj = {
                "case_id": "TEST-MULTIFORMAT-01",
                "research_question": "Evolution of graph neural network methods in materials",
                "records": [
                    {
                        "record_id": "json2018",
                        "title": "Early GCN Models for Materials",
                        "year": 2018,
                        "citations": 300,
                        "is_pioneer": True,
                        "keywords": ["gcn"],
                        "methods": ["descriptor regression"],
                        "stance": "positive",
                        "abstract": "Early gcn work.",
                        "limitations": "High cost on large unit cells."
                    },
                    {
                        "record_id": "dup_bib2020",
                        "title": "Message Passing Neural Network for Crystal Properties",
                        "year": 2020,
                        "doi": "https://doi.org/10.1000/test.2020.01",
                        "abstract": "Duplicate DOI test."
                    }
                ]
            }
            case_file = tmp_path / "case.json"
            write_text_utf8(case_file, json.dumps(case_obj, indent=2))

            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=tmp_path, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"], summary["validation"])

            result = read_json(out_dir / "result.json")
            self.assertEqual(result["case_id"], "TEST-MULTIFORMAT-01")
            # Deduplication merged dup_bib2020 + bib2020 into 1 record -> total 5 unique records
            corpus = read_json(out_dir / "normalized_corpus.json")
            self.assertEqual(corpus["ingestion_audit"]["duplicates_merged"], 1)
            self.assertEqual(corpus["ingestion_audit"]["included_records"], 5)

            # Verify alias consolidation collapsed mpnn / gcn / gnn -> graph neural network
            canon_topics = [t["topic"] for t in result["topic_evolution"]["topic_trajectories"]]
            self.assertIn("graph neural network", canon_topics)
            self.assertTrue(len(result["representative_works"]["works"]) >= 2)
            self.assertTrue((out_dir / "trend_report.md").exists())

            # Also run full pipeline on examples/sample_case.json
            ex_out = tmp_path / "ex_out"
            ex_summary = run_pipeline(
                case_path=PKG_ROOT / "examples" / "sample_case.json",
                input_dir=None,
                files=None,
                out_dir=ex_out,
            )
            self.assertTrue(ex_summary["validation"]["valid"], ex_summary["validation"])
            ex_res = read_json(ex_out / "result.json")
            self.assertEqual(ex_res["temporal_trends"]["temporal_adequacy"], "adequate")
            self.assertTrue(ex_res["temporal_trends"]["partial_final_year_flagged"])
            self.assertTrue(len(ex_res["research_gaps"]) >= 2)
            self.assertTrue(len(ex_res["conflicting_evidence"]) >= 1)

    def test_02_sparse_and_single_year_honesty(self) -> None:
        """Single-year corpus must not fabricate multi-year growth rates or bursts."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            case_file = tmp_path / "case.json"
            write_text_utf8(
                case_file,
                json.dumps({
                    "case_id": "TEST-SINGLE-YEAR",
                    "research_question": "Snapshot in 2024",
                    "records": [
                        {"record_id": "S1", "title": "Paper One", "year": 2024, "abstract": "Alpha method."},
                        {"record_id": "S2", "title": "Paper Two", "year": 2024, "abstract": "Beta method."},
                        {"record_id": "S3", "title": "Paper Three", "year": 2024, "abstract": "Gamma method."},
                    ],
                }),
            )
            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=None, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"])
            res = read_json(out_dir / "result.json")
            self.assertEqual(res["status"], "partial_with_warnings")
            self.assertEqual(res["temporal_trends"]["temporal_adequacy"], "single_year")
            self.assertEqual(res["temporal_trends"]["burst_years"], [])
            self.assertEqual(res["temporal_trends"]["turning_points"], [])
            self.assertNotIn("cagr_window", res["temporal_trends"])
            self.assertTrue(
                any("single_year_corpus" in w for w in res["uncertainty"]["warnings"])
            )

    def test_03_conflicting_trends_and_opposing_evidence(self) -> None:
        """Conflicting sub-corpus trends and opposing findings must both be preserved."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            case_file = tmp_path / "case.json"
            write_text_utf8(
                case_file,
                json.dumps({
                    "case_id": "TEST-CONFLICT",
                    "records": [
                        {"record_id": "C1", "title": "Method A Succeeds", "year": 2020, "subset": "sub_a", "keywords": ["diffusion model"], "stance": "positive", "findings": "Strong accuracy."},
                        {"record_id": "C2", "title": "Method A Expands", "year": 2023, "subset": "sub_a", "keywords": ["diffusion model"], "stance": "positive", "findings": "High yield."},
                        {"record_id": "C3", "title": "Method A Peaks", "year": 2024, "subset": "sub_a", "keywords": ["diffusion model"], "stance": "positive", "findings": "Even better."},
                        {"record_id": "C4", "title": "Method A Fails Regime", "year": 2020, "subset": "sub_b", "keywords": ["diffusion model"], "stance": "negative", "findings": "However, degrades sharply out-of-distribution."},
                        {"record_id": "C5", "title": "Method A Declines B", "year": 2020, "subset": "sub_b", "keywords": ["diffusion model"], "stance": "negative", "findings": "Fails under noise."},
                    ],
                }),
            )
            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=None, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"])
            res = read_json(out_dir / "result.json")
            ctypes = {c["conflict_type"] for c in res["conflicting_evidence"]}
            self.assertIn("opposing_findings_within_topic", ctypes)
            self.assertIn("subcorpus_directional_divergence", ctypes)
            self.assertIn("explicit_literature_conflict_markers", ctypes)
            gtypes = {g["gap_type"] for g in res["research_gaps"]}
            self.assertIn("unresolved_empirical_conflict", gtypes)

    def test_04_malformed_inputs_graceful_handling(self) -> None:
        """Corrupt JSONL lines, bad CSV rows, and invalid years degrade gracefully with diagnostics."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            write_text_utf8(
                tmp_path / "bad.jsonl",
                '{"record_id": "M1", "title": "Valid Record", "year": "bad_year", "abstract": "Valid abstract."}\n'
                '{not valid json\n'
                '["not_an_object"]\n'
                '{"record_id": "M2", "title": "", "abstract": ""}\n'
            )
            write_text_utf8(
                tmp_path / "bad.csv",
                "record_id,title,year,abstract\n"
                "C1,Good CSV Row,2022,Fine abstract,EXTRA_COL\n",
            )
            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=None, input_dir=tmp_path, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"])
            corpus = read_json(out_dir / "normalized_corpus.json")
            warnings = corpus["ingestion_audit"]["warnings"]
            self.assertTrue(any("malformed_jsonl_line" in w for w in warnings))
            self.assertTrue(any("malformed_column_count" in w for w in warnings))
            self.assertTrue(any("missing_year" in w for w in warnings))
            self.assertEqual(corpus["ingestion_audit"]["included_records"], 2)

    def test_05_empty_input_honest_insufficient(self) -> None:
        """Empty corpus yields status=insufficient_data with zero fabricated trends or gaps."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            case_file = tmp_path / "case.json"
            write_text_utf8(case_file, json.dumps({"case_id": "TEST-EMPTY", "records": []}))
            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=None, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"])
            res = read_json(out_dir / "result.json")
            self.assertEqual(res["status"], "insufficient_data")
            self.assertEqual(res["temporal_trends"]["temporal_adequacy"], "empty")
            self.assertEqual(res["temporal_trends"]["annual_series"], [])
            self.assertEqual(res["research_gaps"], [])

    def test_06_arbitrary_output_contract_validator(self) -> None:
        """Validator handles JSON Schema, template dict, field list, and catches NaN/null/orphan citations."""
        # 1. JSON Schema failure on missing field
        schema_contract = {
            "type": "object",
            "required": ["case_id", "custom_trends"],
            "properties": {
                "case_id": {"type": "string"},
                "custom_trends": {"type": "array", "minItems": 1},
            },
        }
        bad = {"case_id": "X", "custom_trends": []}
        rep1 = validate_result(bad, contract=schema_contract, expected_case_id="X")
        self.assertFalse(rep1["valid"])
        self.assertTrue(any("minItems" in e or "expected at least 1" in e for e in rep1["errors"]))

        # 2. Template dict contract
        tpl_contract = {"case_id": "id", "metrics": {"count": 1}}
        rep2_ok = validate_result({"case_id": "Y", "metrics": {"count": 5}}, contract=tpl_contract, expected_case_id="Y")
        self.assertTrue(rep2_ok["valid"])
        rep2_bad = validate_result({"case_id": "Y", "metrics": {"count": "wrong_type"}}, contract=tpl_contract, expected_case_id="Y")
        self.assertFalse(rep2_bad["valid"])

        # 3. Field list contract + orphan citation + null/NaN detection
        list_contract = ["case_id", "sources", "research_gaps"]
        orphan_payload = {
            "case_id": "Z",
            "sources": [{"record_id": "R1"}],
            "research_gaps": [
                {
                    "gap_id": "G1",
                    "evidence_record_ids": ["NON_EXISTENT_ID"],
                    "search_scope_checked": "local",
                }
            ],
            "bad_num": float("nan"),
            "bad_null": None,
        }
        rep3 = validate_result(orphan_payload, contract=list_contract, expected_case_id="Z")
        self.assertFalse(rep3["valid"])
        joined = " | ".join(rep3["errors"])
        self.assertIn("non_finite_value", joined)
        self.assertIn("null_value_forbidden", joined)
        self.assertIn("orphan_record_id_citations", joined)

    def test_07_cli_entrypoint_and_package_hygiene(self) -> None:
        """Verify CLI execution with python -B -X utf8 and enforce Harbor/package hygiene."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "cli_out"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(SCRIPTS_DIR / "run_pipeline.py"),
                    "--case",
                    str(PKG_ROOT / "examples" / "sample_case.json"),
                    "--out-dir",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            cli_summary = json.loads(proc.stdout)
            self.assertTrue(cli_summary["validation"]["valid"])
            res = read_json(out_dir / "result.json")
            self.assertEqual(find_non_finite(res), [])

        # Package hygiene checks
        all_files = [p for p in PKG_ROOT.rglob("*") if p.is_file()]
        self.assertLessEqual(len(all_files), 45, f"Too many files: {len(all_files)}")
        total_bytes = sum(p.stat().st_size for p in all_files)
        self.assertLess(total_bytes, 1_800_000, f"Package too large: {total_bytes} bytes")

        secret_pattern = re.compile(r"(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,})")
        for f in all_files:
            self.assertNotIn("__pycache__", f.parts, f"Found __pycache__: {f}")
            self.assertNotEqual(f.suffix.lower(), ".pyc", f"Found .pyc: {f}")
            self.assertLess(f.stat().st_size, 500_000, f"File exceeds 500KB: {f}")
            raw_bytes = f.read_bytes()
            self.assertNotIn(b"\x00", raw_bytes, f"Binary null byte found in {f}")
            text = raw_bytes.decode("utf-8")
            self.assertIsNone(secret_pattern.search(text), f"Potential secret pattern in {f}")

        # Verify SKILL.md frontmatter
        skill_text = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_text.startswith("---\n"))
        self.assertIn("\nname:", skill_text)
        self.assertIn("\ndescription:", skill_text)

        # Verify GITHUB_URL.txt exact required URL
        gh_url = (PKG_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()[0]
        self.assertEqual(
            gh_url,
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-073af7d3",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
