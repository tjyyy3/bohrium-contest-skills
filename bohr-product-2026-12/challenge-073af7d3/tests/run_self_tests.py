#!/usr/bin/env python3
"""Comprehensive offline self-test & adversarial audit suite for challenge-073af7d3 Skill package.

Covers:
  1. Normal multi-year, multi-format corpus (JSON + CSV + BibTeX + Markdown + RIS) & sample case
  2. Sparse / single-year corpus (verifies honest suppression of multi-year growth/bursts)
  3. Conflicting trends & opposing evidence (sub-corpus divergence + stance conflict)
  4. Malformed input & deduplication (corrupt JSONL lines, bad CSV columns, missing years, dup DOIs)
  5. Empty input (0 records -> honest insufficient_data, zero fabrication)
  6. Arbitrary output_contract validator (JSON Schema, template dict, field list, orphan/NaN/null catch)
  7. CLI entrypoint (Command 1 + Command 2) and finite JSON guarantee
  8. Real raw Crossref, OpenAlex (abstract_inverted_index), EuropePMC, and nested case.json (no double-counting)
  9. Partial-year cutoff guard (date_window/observed months), date_basis_sensitivity, and citation-lag velocity
  10. Homonym two-cluster precision (zero false positive on MLIP; true positive on power-grid vs NLP transformer)
      and zero false LLM alias collision on foundation model
  11. Implicit cross-paper contradiction (no stance column), methodological_bottleneck verbatim snippets,
      nested JSON Schema & nested template output_contract auto-population, and dishonest-status rejection
  12. Strict package hygiene (<= 16 UTF-8 files, extension whitelist, zero symlinks/__pycache__/binaries/secrets,
      sys.dont_write_bytecode=True in all .py files, SKILL.md 110-165 lines & /skills/weekly-skill paths)
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PKG_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from analyze_trends import analyze_corpus  # noqa: E402
from common import find_non_finite, read_json, write_text_utf8  # noqa: E402
from ingest_corpus import ingest_corpus  # noqa: E402
from run_pipeline import run_pipeline  # noqa: E402
from validate_contract import validate_result  # noqa: E402


ALLOWED_EXTENSIONS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}


class TestResearchFrontierSkill(unittest.TestCase):
    def test_01_normal_multiformat_and_sample_case(self) -> None:
        """Multi-format ingestion + example case pipeline produces grounded trends, evolution, reps, and gaps."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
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
                        "limitations": "High cost on large unit cells.",
                    },
                    {
                        "record_id": "dup_bib2020",
                        "title": "Message Passing Neural Network for Crystal Properties",
                        "year": 2020,
                        "doi": "https://doi.org/10.1000/test.2020.01",
                        "abstract": "Duplicate DOI test.",
                    },
                ],
            }
            case_file = tmp_path / "case.json"
            write_text_utf8(case_file, json.dumps(case_obj, indent=2))

            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=tmp_path, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"], summary["validation"])

            result = read_json(out_dir / "result.json")
            self.assertEqual(result["case_id"], "TEST-MULTIFORMAT-01")
            corpus = read_json(out_dir / "normalized_corpus.json")
            self.assertEqual(corpus["ingestion_audit"]["duplicates_merged"], 1)
            self.assertEqual(corpus["ingestion_audit"]["included_records"], 5)

            canon_topics = [t["topic"] for t in result["topic_evolution"]["topic_trajectories"]]
            self.assertIn("graph neural network", canon_topics)
            self.assertTrue(len(result["representative_works"]["works"]) >= 2)
            self.assertTrue((out_dir / "trend_report.md").exists())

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
        """Single-year and sparse corpora must not fabricate multi-year growth rates or bursts."""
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
            self.assertTrue(any("single_year_corpus" in w for w in res["uncertainty"]["warnings"]))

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
                '{"record_id": "M2", "title": "", "abstract": ""}\n',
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

        tpl_contract = {"case_id": "id", "metrics": {"count": 1}}
        rep2_ok = validate_result({"case_id": "Y", "metrics": {"count": 5}}, contract=tpl_contract, expected_case_id="Y")
        self.assertTrue(rep2_ok["valid"])
        rep2_bad = validate_result({"case_id": "Y", "metrics": {"count": "wrong_type"}}, contract=tpl_contract, expected_case_id="Y")
        self.assertFalse(rep2_bad["valid"])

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

    def test_07_cli_two_command_workflow(self) -> None:
        """Verify mandatory 2-command CLI execution (run_pipeline.py + validate_contract.py) with -B -X utf8."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "cli_out"
            proc1 = subprocess.run(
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
            self.assertEqual(proc1.returncode, 0, proc1.stderr + proc1.stdout)
            cli_summary = json.loads(proc1.stdout)
            self.assertTrue(cli_summary["validation"]["valid"])

            val_out = out_dir / "revalidated.json"
            proc2 = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(SCRIPTS_DIR / "validate_contract.py"),
                    "--result",
                    str(out_dir / "result.json"),
                    "--case",
                    str(PKG_ROOT / "examples" / "sample_case.json"),
                    "--corpus",
                    str(out_dir / "normalized_corpus.json"),
                    "--out",
                    str(val_out),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc2.returncode, 0, proc2.stderr + proc2.stdout)
            val_rep = read_json(val_out)
            self.assertTrue(val_rep["valid"])
            res = read_json(out_dir / "result.json")
            self.assertEqual(find_non_finite(res), [])

    def test_08_raw_crossref_openalex_europepmc_and_nested_case(self) -> None:
        """Ingest real Crossref, OpenAlex (abstract_inverted_index), EuropePMC, and nested case.json without double-counting."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 1. Raw Crossref API JSON
            crossref_dump = {
                "status": "ok",
                "message": {
                    "items": [
                        {
                            "DOI": "10.1038/s41586-021-00001-x",
                            "title": ["Equivariant Graph Potentials for Solid Electrolytes"],
                            "author": [{"given": "Lin", "family": "Chen"}, {"given": "Ada", "family": "Ng"}],
                            "container-title": ["Nature"],
                            "published-print": {"date-parts": [[2021, 6, 15]]},
                            "published-online": {"date-parts": [[2020, 11, 2]]},
                            "is-referenced-by-count": 150,
                            "subject": ["machine learning interatomic potential"],
                            "abstract": "<jats:p>Demonstrates accurate ionic conductivity with <jats:italic>equivariant</jats:italic> potentials. Scalability remains a bottleneck.</jats:p>",
                        }
                    ]
                },
            }
            write_text_utf8(tmp_path / "crossref.json", json.dumps(crossref_dump))

            # 2. Raw OpenAlex API JSON with abstract_inverted_index
            openalex_dump = {
                "meta": {"count": 1},
                "results": [
                    {
                        "id": "https://openalex.org/W4388123456",
                        "doi": "https://doi.org/10.1021/jacs.2023.99",
                        "display_name": "Universal Atomistic Pretraining at Scale",
                        "publication_year": 2023,
                        "publication_date": "2023-08-10",
                        "cited_by_count": 90,
                        "primary_location": {"source": {"display_name": "JACS"}},
                        "authorships": [{"author": {"display_name": "Marco Rossi"}}],
                        "concepts": [{"display_name": "machine learning interatomic potential"}],
                        "abstract_inverted_index": {
                            "Universal": [0],
                            "MLIP": [1],
                            "outperforms": [2],
                            "baselines": [3],
                            "across": [4],
                            "crystals.": [5],
                        },
                    }
                ],
            }
            write_text_utf8(tmp_path / "openalex.json", json.dumps(openalex_dump))

            # 3. Raw EuropePMC API JSON
            epmc_dump = {
                "resultList": {
                    "result": [
                        {
                            "pmid": "38990011",
                            "doi": "10.1101/2024.02.11.580000",
                            "title": "Preprint Audit of Charged Electrolyte Force Fields",
                            "pubYear": "2024",
                            "firstPublicationDate": "2024-02-14",
                            "citedByCount": 24,
                            "journalTitle": "bioRxiv",
                            "authorString": "K. Patel, J. Wu",
                            "pubTypeList": {"pubType": ["Preprint"]},
                            "keywordList": {"keyword": ["mlip", "long-range electrostatics"]},
                            "abstractText": "However, short-range MLIPs fail on charged interfaces due to energy drift.",
                        }
                    ]
                }
            }
            write_text_utf8(tmp_path / "europepmc.json", json.dumps(epmc_dump))

            # 4. Attached Markdown referenced via case.json string-list sources + harness task.md (must not be ingested as paper)
            write_text_utf8(tmp_path / "attached_note.md", "# Benchmark Note on MLIP Stability (2022)\n\nEvaluates stability across 2022 benchmarks.\n")
            write_text_utf8(tmp_path / "task.md", "# Official Task Instructions\nDo not treat this prompt as a paper.\n")

            nested_case = {
                "case_id": "TEST-RAW-APIS-08",
                "protocol": {
                    "research_question": "Multi-API ingestion test",
                    "search_scope": {"databases": ["Crossref", "OpenAlex", "EuropePMC"], "date_window": "2020-01 to 2024-12"},
                },
                "inputs": {
                    "sources": ["attached_note.md"],
                },
            }
            case_file = tmp_path / "case.json"
            write_text_utf8(case_file, json.dumps(nested_case))

            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=tmp_path, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"], summary["validation"])

            corpus = read_json(out_dir / "normalized_corpus.json")
            # Exactly 4 records: Crossref + OpenAlex + EuropePMC + attached_note.md (NO double count, NO task.md!)
            self.assertEqual(corpus["ingestion_audit"]["included_records"], 4)
            by_id = {r["record_id"]: r for r in corpus["records"]}
            self.assertIn("W4388123456", by_id)
            self.assertIn("Universal MLIP outperforms baselines across crystals.", by_id["W4388123456"]["abstract"])
            self.assertIn("38990011", by_id)
            self.assertEqual(by_id["38990011"]["year_basis"], "preprint_year")
            # Crossref JATS tags stripped cleanly and date_candidates captures both online(2020) and print(2021)
            cr_rec = next(r for r in corpus["records"] if r["doi"] == "10.1038/s41586-021-00001-x")
            self.assertNotIn("<jats:p>", cr_rec["abstract"])
            self.assertEqual(cr_rec["authors"], ["Lin Chen", "Ada Ng"])
            self.assertEqual(cr_rec["date_candidates"].get("online_year"), 2020)
            self.assertEqual(cr_rec["date_candidates"].get("published_year"), 2021)

    def test_09_partial_year_cutoff_date_basis_sensitivity_and_citation_lag(self) -> None:
        """Verify declared date_window partial-year guard, date_basis_sensitivity, and age-normalized citation velocity."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            case_obj = {
                "case_id": "TEST-TEMPORAL-09",
                "search_scope": {"date_window": "2019-01 to 2025-04"},
                "records": [
                    {"record_id": "R19", "title": "Old Moderate Paper", "published_year": 2019, "citations": 70, "keywords": ["mlip"], "abstract": "Baseline 2019 study."},
                    {"record_id": "R21", "title": "Preprint Lag Paper", "published_year": 2021, "preprint_year": 2019, "citations": 50, "keywords": ["mlip"], "abstract": "Published 2021 after 2019 preprint."},
                    {"record_id": "R23", "title": "High Velocity Recent Breakthrough", "published_year": 2023, "citations": 60, "keywords": ["mlip"], "abstract": "Recent 2023 breakthrough."},
                    {"record_id": "R24A", "title": "2024 Study A", "published_year": 2024, "citations": 30, "keywords": ["mlip"], "abstract": "2024 study A."},
                    {"record_id": "R24B", "title": "2024 Study B", "published_year": 2024, "citations": 25, "keywords": ["mlip"], "abstract": "2024 study B."},
                    {"record_id": "R25", "title": "Early 2025 Paper", "publication_date": "2025-02-10", "citations": 2, "keywords": ["mlip"], "abstract": "Early 2025 study."},
                ],
            }
            case_file = tmp_path / "case.json"
            write_text_utf8(case_file, json.dumps(case_obj))
            out_dir = tmp_path / "out"
            summary = run_pipeline(case_path=case_file, input_dir=None, files=None, out_dir=out_dir)
            self.assertTrue(summary["validation"]["valid"], summary["validation"])

            res = read_json(out_dir / "result.json")
            tt = res["temporal_trends"]
            self.assertTrue(tt["partial_final_year_flagged"])
            self.assertTrue(any("declared_window_cutoff:2025-04" in r for r in tt["partial_final_year_reasons"]))
            self.assertTrue(tt["annual_series"][-1].get("is_partial_year"))
            # CAGR excluded partial final year 2025 and ended at 2024
            self.assertEqual(tt["cagr_window"]["end_year"], 2024)
            self.assertTrue(tt["cagr_window"]["excluded_partial_final_year"])

            # Date basis sensitivity recorded 2-year lag on R21
            dbs = tt["date_basis_sensitivity"]
            self.assertEqual(dbs["shifted_records_count"], 1)
            self.assertEqual(dbs["max_lag_years"], 2)

            # Age-normalized velocity in P3 (2024-2025) or P2/P3 picks highest citations_per_year and stores metrics
            vel_works = [w for w in res["representative_works"]["works"] if w["role"] == "high_velocity_impact"]
            self.assertTrue(len(vel_works) >= 1)
            for w in vel_works:
                self.assertIn("age_years", w)
                self.assertIn("citations_per_year", w)
            # In P3 (2024-2025), R24A has 30/2=15 cites/yr > R24B (12.5) > R25 (2.0)
            p3_vel = [w for w in vel_works if w["phase_id"] == "P3"]
            self.assertEqual(p3_vel[0]["record_id"], "R24A")

    def test_10_homonym_precision_and_no_false_llm_alias(self) -> None:
        """MLIP foundation models must NOT map to LLM or trigger false homonyms; true polysemy MUST trigger."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 1. Sample MLIP case: zero false LLM alias, zero false homonyms, transient_mid_phase fixed
            ex_out = tmp_path / "ex_out"
            run_pipeline(case_path=PKG_ROOT / "examples" / "sample_case.json", input_dir=None, files=None, out_dir=ex_out)
            ex_res = read_json(ex_out / "result.json")
            trajs = {t["topic"]: t for t in ex_res["topic_evolution"]["topic_trajectories"]}
            self.assertNotIn("large language model", trajs)
            self.assertIn("foundation model", trajs)
            self.assertEqual(ex_res["topic_evolution"]["homonym_warnings"], [])
            self.assertEqual(trajs["equivariant message passing"]["lifecycle"], "transient_mid_phase")

            # 2. Genuine polysemy corpus: "transformer" in electrical power-grid substations vs neural NLP attention
            poly_case = {
                "case_id": "TEST-HOMONYM-10",
                "records": [
                    {"record_id": "PWR1", "title": "Power Transformer Dissolved Gas Fault Diagnosis", "year": 2020, "keywords": ["transformer"], "abstract": "Substation high-voltage oil-immersed winding insulation fault diagnosis in electrical grid substations."},
                    {"record_id": "PWR2", "title": "Substation Transformer Thermal Winding Aging", "year": 2021, "keywords": ["transformer"], "abstract": "Electrical grid oil-immersed winding thermal insulation monitoring in high-voltage substations."},
                    {"record_id": "NLP1", "title": "Transformer Tokenization and Decoding Efficiency", "year": 2022, "keywords": ["transformer"], "abstract": "Autoregressive decoder vocabulary tokenization and beam search perplexity on language benchmarks."},
                    {"record_id": "NLP2", "title": "Sparse Transformer Decoder Vocabulary Scaling", "year": 2023, "keywords": ["transformer"], "abstract": "Autoregressive language decoder tokenization perplexity and context window length scaling."},
                ],
            }
            poly_file = tmp_path / "poly.json"
            write_text_utf8(poly_file, json.dumps(poly_case))
            poly_out = tmp_path / "poly_out"
            run_pipeline(case_path=poly_file, input_dir=None, files=None, out_dir=poly_out)
            poly_res = read_json(poly_out / "result.json")
            hws = poly_res["topic_evolution"]["homonym_warnings"]
            self.assertTrue(any(h["topic"] == "transformer" for h in hws), f"Expected homonym warning for transformer, got {hws}")

    def test_11_implicit_contradiction_bottlenecks_and_nested_contracts(self) -> None:
        """Verify implicit contradictions without stance field, bottleneck snippets, nested contracts, and status guard."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Nested JSON Schema contract
            schema_case = {
                "case_id": "TEST-NESTED-SCHEMA-11",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "deliverables", "sources", "uncertainty", "change_records", "evidence_matrix"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "sources": {"type": "array", "minItems": 1},
                        "uncertainty": {"type": "object"},
                        "change_records": {"type": "array", "minItems": 1},
                        "evidence_matrix": {"type": "array", "minItems": 1},
                        "deliverables": {
                            "type": "object",
                            "required": ["summary", "annual_series", "gaps"],
                            "properties": {
                                "summary": {"type": "string", "minLength": 5},
                                "annual_series": {"type": "array", "minItems": 1},
                                "gaps": {"type": "array"},
                            },
                        },
                    },
                },
                "records": [
                    {"record_id": "N1", "title": "MLIP Achieves High Accuracy", "year": 2021, "keywords": ["mlip"], "abstract": "Our MLIP outperforms classical force fields and achieves accurate energy predictions. Memory footprint limits scalability beyond 50k atoms."},
                    {"record_id": "N2", "title": "MLIP Fails Out-of-Distribution", "year": 2022, "keywords": ["mlip"], "abstract": "Contrary to prior claims, MLIP fails on out-of-distribution melting regimes. Computational cost remains a severe bottleneck."},
                    {"record_id": "N3", "title": "MLIP Benchmark 2023", "year": 2023, "keywords": ["mlip"], "abstract": "Evaluates MLIP accuracy on bulk crystals."},
                    {"record_id": "N4", "title": "MLIP Benchmark 2024", "year": 2024, "keywords": ["mlip"], "abstract": "Extends MLIP benchmarking to interfaces."},
                ],
            }
            cfile = tmp_path / "schema_case.json"
            write_text_utf8(cfile, json.dumps(schema_case))
            out1 = tmp_path / "out1"
            s1 = run_pipeline(case_path=cfile, input_dir=None, files=None, out_dir=out1)
            self.assertTrue(s1["validation"]["valid"], s1["validation"])
            res1 = read_json(out1 / "result.json")
            self.assertEqual(res1["status"], "completed")
            # Implicit contradiction detected without any "stance" field!
            ctypes = {c["conflict_type"] for c in res1["conflicting_evidence"]}
            self.assertIn("opposing_findings_within_topic", ctypes)
            # Methodological bottleneck detected with verbatim sentence snippet
            bn_gaps = [g for g in res1["research_gaps"] if g["gap_type"] == "methodological_bottleneck"]
            self.assertTrue(len(bn_gaps) >= 1)
            self.assertTrue(any("scalability" in ref["snippet"].lower() or "bottleneck" in ref["snippet"].lower() for ref in bn_gaps[0]["evidence_refs"]))
            # Nested deliverables object populated cleanly
            self.assertTrue(len(res1["deliverables"]["annual_series"]) >= 4)

            # Nested template-dict contract
            tpl_case = dict(schema_case)
            tpl_case["case_id"] = "TEST-NESTED-TPL-11"
            tpl_case["output_contract"] = {
                "case_id": "id",
                "status": "ok",
                "nested_block": {"summary": "text", "custom_flag": False, "custom_count": 0},
            }
            tfile = tmp_path / "tpl_case.json"
            write_text_utf8(tfile, json.dumps(tpl_case))
            out2 = tmp_path / "out2"
            s2 = run_pipeline(case_path=tfile, input_dir=None, files=None, out_dir=out2)
            self.assertTrue(s2["validation"]["valid"], s2["validation"])

            # Honest status guard rejects "completed" on empty corpus
            dishonest = {
                "case_id": "DISHONEST",
                "status": "completed",
                "sources": [],
                "uncertainty": {},
                "change_records": [],
                "research_product": {"temporal_trends": {"temporal_adequacy": "empty"}},
                "evidence_matrix": [],
            }
            drep = validate_result(dishonest, expected_case_id="DISHONEST")
            self.assertFalse(drep["valid"])
            self.assertTrue(any("dishonest_status_on_empty_corpus" in e for e in drep["errors"]))

    def test_12_package_hygiene_whitelist_and_skill_contract(self) -> None:
        """Enforce <= 16 UTF-8 files, extension whitelist, zero symlinks/__pycache__/binaries/secrets, and SKILL.md rules."""
        all_paths = list(PKG_ROOT.rglob("*"))
        for p in all_paths:
            self.assertFalse(p.is_symlink(), f"Symlink forbidden: {p}")
            self.assertNotIn("__pycache__", p.parts, f"Found __pycache__: {p}")

        all_files = [p for p in all_paths if p.is_file()]
        self.assertLessEqual(len(all_files), 16, f"Too many files ({len(all_files)} > 16)")
        total_bytes = sum(p.stat().st_size for p in all_files)
        self.assertLess(total_bytes, 1_800_000, f"Package too large: {total_bytes} bytes")

        secret_pattern = re.compile(r"(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,})")
        for f in all_files:
            self.assertIn(f.suffix.lower(), ALLOWED_EXTENSIONS, f"Disallowed extension: {f}")
            self.assertLess(f.stat().st_size, 500_000, f"File exceeds 500KB: {f}")
            raw_bytes = f.read_bytes()
            self.assertNotIn(b"\x00", raw_bytes, f"Binary null byte found in {f}")
            text = raw_bytes.decode("utf-8")
            self.assertIsNone(secret_pattern.search(text), f"Potential secret pattern in {f}")
            if f.suffix.lower() == ".py":
                self.assertIn("sys.dont_write_bytecode = True", text, f"Missing dont_write_bytecode in {f}")

        skill_lines = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(skill_lines), 110, f"SKILL.md too short: {len(skill_lines)} lines")
        self.assertLessEqual(len(skill_lines), 165, f"SKILL.md too long: {len(skill_lines)} lines")
        skill_text = "\n".join(skill_lines)
        self.assertTrue(skill_text.startswith("---\n"))
        self.assertIn("/skills/weekly-skill/scripts/run_pipeline.py", skill_text)
        self.assertIn("/skills/weekly-skill/scripts/validate_contract.py", skill_text)
        self.assertIn("python3 -B -X utf8", skill_text)

        sub_text = (PKG_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
        for heading in ("好任务", "好作品", "好效果"):
            self.assertIn(heading, sub_text)

        gh_url = (PKG_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()[0]
        self.assertEqual(
            gh_url,
            "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-073af7d3",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
