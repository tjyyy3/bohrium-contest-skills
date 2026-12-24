#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive offline self-test & adversarial verification suite for Systematic Literature Review Skill.

Run with:
  python -B -X utf8 tests/run_self_tests.py
"""

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(BASE_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from assemble_result import assemble  # noqa: E402
from common import load_json, write_json  # noqa: E402
from extract_synthesize import run_extract_synthesize  # noqa: E402
from run_review import run_review  # noqa: E402
from screen_prisma import run_screening  # noqa: E402
from validate_output import validate_result  # noqa: E402


class SystematicReviewSkillTests(unittest.TestCase):
    def setUp(self):
        self.sample_case = load_json(os.path.join(BASE_DIR, "examples", "sample_case.json"))
        self.sample_input = load_json(os.path.join(BASE_DIR, "examples", "sample_input.json"))

    def _run_pipeline(self, payload, case=None, auto_rules=False):
        return run_review(payload, case_data=case, auto_apply_rules=auto_rules)

    def _run_cli(self, args, cwd=None):
        cmd = [sys.executable, "-B", "-X", "utf8"] + args
        return subprocess.run(
            cmd,
            cwd=cwd or BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_01_normal_end_to_end_and_2command_cli_cwd_independent(self):
        scr, syn, res = self._run_pipeline(self.sample_input, case=self.sample_case)
        pf = scr["prisma_flow"]
        self.assertEqual(pf["records_identified"], 7)
        self.assertEqual(pf["duplicates_removed"], 1)
        self.assertEqual(pf["records_screened"], 6)
        self.assertEqual(pf["title_abstract_included"], 5)
        self.assertEqual(pf["title_abstract_excluded"], 1)
        self.assertEqual(pf["reports_sought_for_retrieval"], 5)
        self.assertEqual(pf["reports_not_retrieved"], 0)
        self.assertEqual(pf["reports_assessed_for_eligibility"], 5)
        self.assertEqual(pf["studies_included"], 4)
        self.assertEqual(pf["reports_of_included_studies"], 4)
        self.assertEqual(pf["full_text_excluded"], 1)
        self.assertEqual(res["status"]["code"], "success")

        errors, warnings = validate_result(res, case=self.sample_case)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

        # Test exact 2-command Harbor workflow from an unrelated CWD (temp directory)
        with tempfile.TemporaryDirectory() as td:
            out_p = os.path.join(td, "result.json")
            run_script = os.path.join(BASE_DIR, "scripts", "run_review.py")
            val_script = os.path.join(BASE_DIR, "validate_output.py")
            sample_in = os.path.join(BASE_DIR, "examples", "sample_input.json")
            sample_case = os.path.join(BASE_DIR, "examples", "sample_case.json")

            p1 = self._run_cli([run_script, sample_in, "--case", sample_case, "--out", out_p], cwd=td)
            self.assertEqual(p1.returncode, 0, p1.stderr)
            self.assertIn("REVIEW_OK:", p1.stdout)

            p2 = self._run_cli([val_script, out_p, "--case", sample_case], cwd=td)
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
            self.assertIn("RESULT: VALID", p2.stdout)

    def test_02_contradictory_studies_detected_and_enforced(self):
        scr, syn, res = self._run_pipeline(self.sample_input, case=self.sample_case)
        conflicts = res["result"]["conflict_matrix"]
        self.assertEqual(len(conflicts), 1)
        conf = conflicts[0]
        self.assertEqual(conf["outcome_domain"], "factual_accuracy")
        self.assertEqual(conf["directions_observed"], ["negative", "positive"])
        self.assertEqual(conf["resolution_status"], "explained_by_moderator")

        # Adversarial: remove conflict_matrix entry -> validator must reject!
        bad_res = copy.deepcopy(res)
        bad_res["result"]["conflict_matrix"] = []
        errors, _ = validate_result(bad_res, case=self.sample_case)
        self.assertTrue(any("conflict_matrix" in e for e in errors), errors)

        # Unresolved contradiction auto-detected and recorded in uncertainties
        payload = copy.deepcopy(self.sample_input)
        payload["contradictions"] = []
        for ext in payload["extractions"]:
            if ext["study_id"] == "S02":
                ext["effect_direction"] = "null"
        _, syn2, res2 = self._run_pipeline(payload, case=self.sample_case)
        self.assertEqual(len(syn2["conflict_matrix"]), 1)
        self.assertEqual(syn2["conflict_matrix"][0]["resolution_status"], "unresolved_conflict")
        self.assertTrue(any("unresolved" in u.lower() for u in res2["uncertainties"]))

    def test_03_missing_full_text_isolation_and_status_calibration(self):
        payload = copy.deepcopy(self.sample_input)
        payload["records"].append({
            "record_id": "REC-999",
            "study_id": "S99",
            "title": "Paywalled clinical RAG trial without accessible full text",
            "authors": ["Doe, J."],
            "year": 2025,
            "doi": "10.1000/syn.paywall.2025.999",
            "source_db": "PubMed",
            "query_id": "Q1",
            "language": "en",
            "study_type": "RCT",
            "full_text_status": "unavailable",
            "source_locator": "synthetic_corpus/REC999_abstract_only.txt",
            "screening": {
                "title_abstract": {
                    "decision": "include",
                    "reviewer_a": "include",
                    "reviewer_b": "include",
                    "criterion_id": "IC-01,IC-02",
                    "reason": "Potentially eligible from abstract.",
                    "locator": "synthetic_corpus/REC999_abstract_only.txt#abstract"
                }
            }
        })
        # Case A: Minority unretrieved (1 of 6 sought; 5 assessed & complete) -> NOT falsely downgraded to partial!
        scr, syn, res = self._run_pipeline(payload, case=self.sample_case)
        pf = res["result"]["prisma_flow"]
        self.assertEqual(pf["title_abstract_included"], 6)
        self.assertEqual(pf["reports_sought_for_retrieval"], 6)
        self.assertEqual(pf["reports_not_retrieved"], 1)
        self.assertEqual(pf["reports_assessed_for_eligibility"], 5)
        self.assertEqual(pf["studies_included"], 4)
        self.assertEqual(len(res["result"]["unverified_or_missing_full_texts"]), 1)
        self.assertEqual(res["status"]["code"], "success")
        self.assertTrue(any("Full text unavailable" in u for u in res["uncertainties"]))
        errors, _ = validate_result(res, case=self.sample_case)
        self.assertEqual(errors, [])

        # Case B: strict_retrieval=True -> honest partial
        strict_payload = copy.deepcopy(payload)
        strict_payload["strict_retrieval"] = True
        _, _, res_strict = self._run_pipeline(strict_payload, case=self.sample_case)
        self.assertEqual(res_strict["status"]["code"], "partial")
        errors_s, _ = validate_result(res_strict, case=self.sample_case)
        self.assertEqual(errors_s, [])

        # Case C: All sought reports unretrieved (0 assessed) -> MUST be partial; pretending success REJECTED!
        all_unret = {
            "case_id": "unret-all-001",
            "research_question": "Test all unretrieved",
            "records": [{
                "record_id": "R1",
                "title": "Paywalled study",
                "full_text_status": "paywalled",
                "screening": {"title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"}},
            }],
        }
        _, _, res_all_unret = self._run_pipeline(all_unret)
        self.assertEqual(res_all_unret["status"]["code"], "partial")
        bad_all = copy.deepcopy(res_all_unret)
        bad_all["status"]["code"] = "success"
        errs_all, _ = validate_result(bad_all)
        self.assertTrue(any("0 sought full texts" in e for e in errs_all), errs_all)

        # Case D: Adversarial - cannot force unavailable full text into included_studies
        bad_res2 = copy.deepcopy(res)
        bad_res2["result"]["included_studies"].append({"study_id": "S99", "record_id": "REC-999"})
        errors2, _ = validate_result(bad_res2, case=self.sample_case)
        self.assertTrue(any("Unretrieved full-text study S99" in e for e in errors2), errors2)

        # Case E: Adversarial - cannot perform Stage 2 content exclusion when full_text_status is unavailable
        bad_excl_payload = copy.deepcopy(payload)
        bad_excl_payload["records"][-1]["screening"]["full_text"] = {
            "decision": "exclude",
            "criterion_id": "EC-04",
            "reason": "Guessed comparator without reading full text",
        }
        with self.assertRaises(ValueError):
            run_screening(bad_excl_payload)

    def test_04_unresolved_disagreement_and_auto_rules_conflict(self):
        payload = copy.deepcopy(self.sample_input)
        del payload["records"][5]["screening"]["title_abstract"]["adjudicated_by"]
        payload["records"][5]["screening"]["title_abstract"]["adjudication_note"] = ""
        scr, syn, res = self._run_pipeline(payload, case=self.sample_case)
        self.assertEqual(scr["unresolved_disagreements"], 1)
        self.assertEqual(res["status"]["code"], "partial")
        errors, _ = validate_result(res, case=self.sample_case)
        self.assertEqual(errors, [])

        bad_res = copy.deepcopy(res)
        bad_res["status"]["code"] = "success"
        errors, _ = validate_result(bad_res, case=self.sample_case)
        self.assertTrue(any("disagreement" in e for e in errors), errors)

        # Test auto-apply-rules precedence, criterion conflict, and exclude_preprints
        rule_payload = {
            "case_id": "rule-test-001",
            "research_question": "Test declarative rules",
            "eligibility_criteria": {
                "version": "v1.0",
                "precedence": ["EC-YEAR", "EC-PREPRINT"],
                "inclusion": [{"id": "IC-TOPIC", "domain": "topic", "keywords_any": ["clinical rag"]}],
                "exclusion": [
                    {"id": "EC-YEAR", "domain": "date", "min_year": 2022},
                    {"id": "EC-PREPRINT", "domain": "pub_status", "exclude_preprints": True},
                ],
            },
            "records": [
                {"record_id": "R1", "title": "Clinical RAG in 2020", "year": 2020, "language": "en"},
                {"record_id": "R2", "title": "Clinical RAG preprint 2024", "year": 2024, "source_db": "medRxiv"},
            ],
        }
        scr_rule = run_screening(rule_payload, auto_apply_rules=True)
        self.assertEqual(scr_rule["prisma_flow"]["title_abstract_excluded"], 2)
        self.assertEqual(scr_rule["screening_log"][0]["exclusion_criterion_id"], "EC-YEAR")
        self.assertEqual(scr_rule["screening_log"][1]["exclusion_criterion_id"], "EC-PREPRINT")
        self.assertEqual(len(scr_rule["criterion_conflicts"]), 2)

    def test_05_empty_search_vs_missing_records_vs_prospective_protocol(self):
        # Case A: Queries executed, 0 records returned -> partial
        zero_hit_payload = {
            "case_id": "empty-hits-001",
            "research_question": "Ultra-rare intervention review",
            "search_strategy": {"queries": [{"query_id": "Q1", "database": "PubMed", "expression": "rare_xyz"}]},
            "records": [],
        }
        _, _, res = self._run_pipeline(zero_hit_payload)
        self.assertEqual(res["status"]["code"], "partial")
        self.assertEqual(res["result"]["prisma_flow"]["records_identified"], 0)
        errors, _ = validate_result(res)
        self.assertEqual(errors, [])

        # Case B: Missing records & no queries -> unable_to_determine
        missing_payload = {"case_id": "missing-corpus-001", "research_question": "Missing corpus review"}
        _, _, res2 = self._run_pipeline(missing_payload)
        self.assertEqual(res2["status"]["code"], "unable_to_determine")
        errors2, _ = validate_result(res2)
        self.assertEqual(errors2, [])

        # Case C: Prospective protocol mode -> valid success (never falsely downgraded!)
        proto_payload = {
            "case_id": "proto-001",
            "review_mode": "prospective_protocol",
            "research_question": "Prospective protocol for AI triage safety",
            "peco": {"population": "ED patients", "exposure": "AI triage", "comparator": "nurse triage", "outcome": "undertriage"},
            "search_strategy": {"queries": [{"query_id": "Q1", "database": "PubMed", "expression": "AI AND triage"}]},
            "eligibility_criteria": {
                "version": "v1.0",
                "inclusion": [{"id": "IC-01", "domain": "population", "rule": "Emergency department patients"}],
                "exclusion": [{"id": "EC-01", "domain": "type", "rule": "Case reports"}],
            },
            "records": [],
        }
        _, _, res3 = self._run_pipeline(proto_payload)
        self.assertEqual(res3["status"]["code"], "success")
        self.assertTrue(any("Prospective" in lim for lim in res3["result"]["limits"]))
        errors3, _ = validate_result(res3)
        self.assertEqual(errors3, [])

        # Adversarial: cannot report success on 0 identified records in full_review mode
        bad_res = copy.deepcopy(res)
        bad_res["status"]["code"] = "success"
        errors4, _ = validate_result(bad_res)
        self.assertTrue(any("records_identified is 0" in e for e in errors4), errors4)

    def test_06_malformed_inputs_and_placeholders_fail_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            bad_json = os.path.join(td, "bad.json")
            with open(bad_json, "w", encoding="utf-8") as f:
                f.write("{broken json")
            p1 = self._run_cli([os.path.join("scripts", "run_review.py"), bad_json, "--out", os.path.join(td, "o.json")])
            self.assertEqual(p1.returncode, 2)
            self.assertIn("ERROR:", p1.stderr)

            nan_json = os.path.join(td, "nan.json")
            with open(nan_json, "w", encoding="utf-8") as f:
                f.write('{"case_id": "x", "val": NaN}')
            p2 = self._run_cli(["validate_output.py", nan_json])
            self.assertEqual(p2.returncode, 2)
            self.assertIn("Non-finite", p2.stderr)

            list_json = os.path.join(td, "list.json")
            with open(list_json, "w", encoding="utf-8") as f:
                json.dump([1, 2, 3], f)
            p3 = self._run_cli([os.path.join("scripts", "run_review.py"), list_json, "--out", os.path.join(td, "o2.json")])
            self.assertEqual(p3.returncode, 2)

            bad_dec = copy.deepcopy(self.sample_input)
            bad_dec["records"][0]["screening"]["title_abstract"]["decision"] = "maybe_later"
            bad_dec_p = os.path.join(td, "bad_dec.json")
            write_json(bad_dec_p, bad_dec)
            p4 = self._run_cli([os.path.join("scripts", "run_review.py"), bad_dec_p, "--out", os.path.join(td, "o3.json")])
            self.assertEqual(p4.returncode, 2)

        # Embedded placeholder in status.reason rejected
        _, _, res = self._run_pipeline(self.sample_input, case=self.sample_case)
        bad_ph = copy.deepcopy(res)
        bad_ph["status"]["reason"] = "TODO: summarize clinical findings"
        errs_ph, _ = validate_result(bad_ph, case=self.sample_case)
        self.assertTrue(any("placeholder" in e for e in errs_ph), errs_ph)

    def test_07_arbitrary_output_contract_schemas_and_nested_paths(self):
        # Test JSON Schema top-level auto-surfacing + dotted contract_fields
        payload = copy.deepcopy(self.sample_input)
        payload["contract_fields"] = {"deliverables.executive_summary": "RAG improves accuracy when corpus is curated."}
        case_schema = {
            "case_id": self.sample_input["case_id"],
            "output_contract": {
                "type": "object",
                "required": ["case_id", "prisma_flow", "synthesis", "deliverables"],
                "properties": {
                    "case_id": {"type": "string", "minLength": 1},
                    "prisma_flow": {"type": "object"},
                    "synthesis": {"type": "object"},
                    "deliverables": {
                        "type": "object",
                        "required": ["executive_summary"],
                        "properties": {"executive_summary": {"type": "string", "minLength": 5}},
                    },
                },
            },
        }
        _, _, res = self._run_pipeline(payload, case=case_schema)
        self.assertIn("prisma_flow", res)
        self.assertIn("synthesis", res)
        self.assertEqual(res["deliverables"]["executive_summary"], "RAG improves accuracy when corpus is curated.")
        errs_sc, _ = validate_result(res, case=case_schema)
        self.assertEqual(errs_sc, [])

        # Nested dotted path required_fields
        case_dotted = {
            "case_id": res["case_id"],
            "required_fields": ["case_id", "result.prisma_flow.studies_included", "deliverables.executive_summary"],
        }
        errs_dot, _ = validate_result(res, case=case_dotted)
        self.assertEqual(errs_dot, [])

        case_dotted_miss = {"case_id": res["case_id"], "required_fields": ["result.prisma_flow.nonexistent_metric"]}
        errs_miss, _ = validate_result(res, case=case_dotted_miss)
        self.assertTrue(any("nonexistent_metric" in e for e in errs_miss), errs_miss)

        # Wrapper dict schema + field descriptors
        case_wrapper = {
            "case_id": res["case_id"],
            "output_contract": {
                "required_fields": [
                    {"name": "result.prisma_flow.studies_included", "type": "integer", "minimum": 1},
                    {"name": "review_tier", "type": "string", "enum": ["gold", "silver"], "required": True},
                ]
            },
        }
        errs_w1, _ = validate_result(res, case=case_wrapper)
        self.assertTrue(any("review_tier" in e for e in errs_w1), errs_w1)
        res_tier = copy.deepcopy(res)
        res_tier["review_tier"] = "gold"
        errs_w2, _ = validate_result(res_tier, case=case_wrapper)
        self.assertEqual(errs_w2, [])

    def test_08_adversarial_prisma_conservation_and_empty_slog_bypass(self):
        _, _, res = self._run_pipeline(self.sample_input, case=self.sample_case)

        # 1. Empty screening_log bypass when records_screened > 0 -> MUST BE CAUGHT!
        bad_empty_slog = copy.deepcopy(res)
        bad_empty_slog["result"]["screening_log"] = []
        errs_slog, _ = validate_result(bad_empty_slog, case=self.sample_case)
        self.assertTrue(any("screening_log length (0)" in e for e in errs_slog), errs_slog)

        # 2. by_database sum mismatch
        bad_db = copy.deepcopy(res)
        bad_db["result"]["prisma_flow"]["by_database"]["PubMed"] = 99
        errs_db, _ = validate_result(bad_db, case=self.sample_case)
        self.assertTrue(any("sum(by_database)" in e for e in errs_db), errs_db)

        # 3. exclusion_reasons_stage1 sum mismatch
        bad_ex1 = copy.deepcopy(res)
        bad_ex1["result"]["prisma_flow"]["exclusion_reasons_stage1"]["EC-02"] = 5
        errs_ex1, _ = validate_result(bad_ex1, case=self.sample_case)
        self.assertTrue(any("exclusion_reasons_stage1" in e for e in errs_ex1), errs_ex1)

        # 4. duplicates list length mismatch
        bad_dup = copy.deepcopy(res)
        bad_dup["result"]["duplicates"] = []
        errs_dup, _ = validate_result(bad_dup, case=self.sample_case)
        self.assertTrue(any("len(duplicates)" in e for e in errs_dup), errs_dup)

        # 5. Claim cites excluded study
        bad_claim = copy.deepcopy(res)
        bad_claim["result"]["synthesis"]["claims"][0]["supporting_study_ids"].append("REC-003")
        errs_cl, _ = validate_result(bad_claim, case=self.sample_case)
        self.assertTrue(any("non-included study_id" in e for e in errs_cl), errs_cl)

    def test_09_preprint_vs_published_deduplication_prefers_published(self):
        payload = {
            "case_id": "preprint-dedup-001",
            "research_question": "Does intervention X improve outcome Y?",
            "records": [
                {
                    "record_id": "REC-PRE",
                    "study_id": "S01_PRE",
                    "title": "Randomized evaluation of intervention X on clinical outcome Y",
                    "authors": ["Lin, M.", "Park, S."],
                    "year": 2024,
                    "doi": "10.1101/2024.01.15.24301111",
                    "source_db": "medRxiv",
                    "publication_status": "preprint",
                    "screening": {
                        "title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                        "full_text": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                    },
                },
                {
                    "record_id": "REC-PUB",
                    "study_id": "S01",
                    "title": "Randomized evaluation of intervention X on clinical outcome Y",
                    "authors": ["Lin, M.", "Park, S."],
                    "year": 2025,
                    "doi": "10.1056/NEJMoa2409999",
                    "source_db": "PubMed",
                    "publication_status": "published",
                    "source_locator": "corpus/S01_lin2025.pdf#p1-p10",
                    "screening": {
                        "title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                        "full_text": {"decision": "include", "criterion_id": "IC-01", "reason": "peer-reviewed"},
                    },
                },
            ],
            "extractions": [{
                "study_id": "S01",
                "source_locator": "corpus/S01_lin2025.pdf#table2",
                "study_design": "RCT",
                "population_or_object": "Adults",
                "intervention_or_exposure": "Intervention X",
                "outcome_domain": "mortality",
                "effect_direction": "positive",
                "key_finding": "Reduced mortality.",
            }],
            "quality_appraisals": [{
                "study_id": "S01",
                "tool": "RoB 2",
                "domains": [{"domain": "randomization", "judgment": "low_risk", "evidence_locator": "S01#p3"}],
                "overall_quality": "low_risk",
                "evidence_locator": "corpus/S01_lin2025.pdf#methods",
            }],
            "synthesis_claims": [{
                "claim_id": "CLM-01",
                "statement": "Intervention X reduced mortality in S01.",
                "supporting_study_ids": ["S01"],
                "evidence_locators": ["corpus/S01_lin2025.pdf#table2"],
                "certainty": "moderate",
            }],
        }
        scr, _, res = self._run_pipeline(payload)
        self.assertEqual(scr["prisma_flow"]["records_identified"], 2)
        self.assertEqual(scr["prisma_flow"]["duplicates_removed"], 1)
        self.assertEqual(scr["prisma_flow"]["records_screened"], 1)
        self.assertEqual(scr["duplicates"][0]["record_id"], "REC-PRE")
        self.assertEqual(scr["duplicates"][0]["duplicate_of"], "REC-PUB")
        self.assertEqual(scr["duplicates"][0]["method"], "preprint_superseded_by_published")
        self.assertEqual(scr["included_studies"][0]["study_id"], "S01")
        self.assertEqual(res["status"]["code"], "success")
        errs, _ = validate_result(res)
        self.assertEqual(errs, [])

    def test_10_multi_report_single_study_prisma_conservation(self):
        payload = {
            "case_id": "multi-report-001",
            "research_question": "Long-term outcomes of therapy Z",
            "records": [
                {
                    "record_id": "REC-01",
                    "study_id": "TRIAL-A",
                    "title": "Therapy Z primary 1-year randomized trial results",
                    "authors": ["Smith, A."],
                    "year": 2023,
                    "source_db": "PubMed",
                    "source_locator": "corpus/trialA_2023.pdf#p1-8",
                    "screening": {
                        "title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                        "full_text": {"decision": "include", "criterion_id": "IC-01", "reason": "primary report"},
                    },
                },
                {
                    "record_id": "REC-02",
                    "study_id": "TRIAL-A",
                    "title": "Therapy Z 3-year extended follow-up of TRIAL-A cohort",
                    "authors": ["Smith, A."],
                    "year": 2025,
                    "source_db": "Embase",
                    "source_locator": "corpus/trialA_2025_followup.pdf#p1-6",
                    "screening": {
                        "title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                        "full_text": {"decision": "include", "criterion_id": "IC-01", "reason": "secondary report"},
                    },
                },
            ],
            "extractions": [{
                "study_id": "TRIAL-A",
                "source_locator": "corpus/trialA_2025_followup.pdf#table1",
                "study_design": "RCT",
                "population_or_object": "Patients",
                "intervention_or_exposure": "Therapy Z",
                "outcome_domain": "survival",
                "effect_direction": "positive",
                "key_finding": "Sustained benefit at 3 years.",
            }],
            "quality_appraisals": [{
                "study_id": "TRIAL-A",
                "tool": "RoB 2",
                "overall_quality": "high",
                "evidence_locator": "corpus/trialA_2023.pdf#methods",
            }],
            "synthesis_claims": [{
                "claim_id": "CLM-01",
                "statement": "TRIAL-A demonstrated sustained survival benefit.",
                "supporting_study_ids": ["TRIAL-A"],
                "evidence_locators": ["corpus/trialA_2025_followup.pdf#table1"],
                "certainty": "moderate",
            }],
        }
        scr, _, res = self._run_pipeline(payload)
        pf = res["result"]["prisma_flow"]
        self.assertEqual(pf["reports_assessed_for_eligibility"], 2)
        self.assertEqual(pf["reports_of_included_studies"], 2)
        self.assertEqual(pf["studies_included"], 1)
        self.assertEqual(res["result"]["included_studies"][0]["report_ids"], ["REC-01", "REC-02"])
        self.assertEqual(res["status"]["code"], "success")
        errs, _ = validate_result(res)
        self.assertEqual(errs, [])

    def test_11_quantitative_meta_analysis_math_and_log_ratio_pooling(self):
        # Part A: Additive MD pooling check on sample_input (S01, S02, S04 share factual_accuracy_delta_pct + SE)
        _, syn, res = self._run_pipeline(self.sample_input, case=self.sample_case)
        ma_map = {(m["outcome_domain"], m["comparison_axis"]): m for m in syn["meta_analysis"]}
        ma_acc = ma_map[("factual_accuracy", "curated_vs_uncurated_corpus")]
        self.assertEqual(ma_acc["pooling_decision"], "pooled")
        self.assertEqual(ma_acc["k_studies"], 3)
        self.assertGreater(ma_acc["heterogeneity"]["i_squared_pct"], 90.0)
        self.assertEqual(ma_acc["recommended_model"], "random_effects_DL")
        self.assertIn("I^2 >= 75%", ma_acc["caution"])

        # Single-study group (S03 citation_grounding) must NOT be pooled
        ma_cit = ma_map[("citation_grounding", "fda_label_rag")]
        self.assertEqual(ma_cit["pooling_decision"], "not_pooled")
        self.assertEqual(ma_cit["synthesis_method"], "narrative_synthesis")

        # Part B: Exact analytical verification of log-scale Odds Ratio pooling
        ratio_payload = {
            "case_id": "ratio-ma-001",
            "included_studies": [{"study_id": "T1"}, {"study_id": "T2"}],
            "extractions": [
                {
                    "study_id": "T1",
                    "source_locator": "T1#table2",
                    "study_design": "RCT",
                    "population_or_object": "Adults",
                    "intervention_or_exposure": "Drug A",
                    "outcome_domain": "event",
                    "comparison_axis": "drug_a_vs_placebo",
                    "metric_name": "odds_ratio",
                    "metric_unit": "ratio",
                    "effect_scale": "OR",
                    "effect_size": 0.50,
                    "ci_low": 0.30,
                    "ci_high": 0.833333,
                    "effect_direction": "positive",
                    "key_finding": "OR 0.50",
                },
                {
                    "study_id": "T2",
                    "source_locator": "T2#table2",
                    "study_design": "RCT",
                    "population_or_object": "Adults",
                    "intervention_or_exposure": "Drug A",
                    "outcome_domain": "event",
                    "comparison_axis": "drug_a_vs_placebo",
                    "metric_name": "odds_ratio",
                    "metric_unit": "ratio",
                    "effect_scale": "OR",
                    "effect_size": 0.50,
                    "ci_low": 0.30,
                    "ci_high": 0.833333,
                    "effect_direction": "positive",
                    "key_finding": "OR 0.50",
                },
            ],
        }
        syn_r = run_extract_synthesize(ratio_payload)
        ma_r = syn_r["meta_analysis"][0]
        self.assertEqual(ma_r["pooling_decision"], "pooled")
        self.assertTrue(ma_r["pooled_on_log_scale"])
        self.assertAlmostEqual(ma_r["fixed_effect_IV"]["estimate"], 0.50, places=4)
        self.assertAlmostEqual(ma_r["heterogeneity"]["i_squared_pct"], 0.0, places=2)
        self.assertEqual(ma_r["recommended_model"], "fixed_effect_IV")

        # Adversarial: invalid I^2 > 100 caught by validator
        bad_ma = copy.deepcopy(res)
        bad_ma["result"]["meta_analysis"][1]["heterogeneity"]["i_squared_pct"] = 140.0
        errs_ma, _ = validate_result(bad_ma, case=self.sample_case)
        self.assertTrue(any("i_squared_pct" in e for e in errs_ma), errs_ma)

    def test_12_never_pool_incompatible_outcomes_or_designs(self):
        base_ext = [
            {
                "study_id": "A1",
                "source_locator": "A1#p2",
                "study_design": "RCT",
                "population_or_object": "Patients",
                "intervention_or_exposure": "Intervention",
                "outcome_domain": "clinical_outcome",
                "comparison_axis": "main",
                "metric_name": "score_delta",
                "metric_unit": "points",
                "effect_scale": "MD",
                "metric_value": 5.0,
                "se": 1.0,
                "effect_direction": "positive",
                "key_finding": "Gain of 5 points",
            },
            {
                "study_id": "A2",
                "source_locator": "A2#p3",
                "study_design": "RCT",
                "population_or_object": "Patients",
                "intervention_or_exposure": "Intervention",
                "outcome_domain": "clinical_outcome",
                "comparison_axis": "main",
                "metric_name": "score_delta",
                "metric_unit": "points",
                "effect_scale": "MD",
                "metric_value": 6.0,
                "se": 1.2,
                "effect_direction": "positive",
                "key_finding": "Gain of 6 points",
            },
        ]
        # 1. Incompatible metric_name
        e1 = copy.deepcopy(base_ext)
        e1[1]["metric_name"] = "hazard_ratio"
        m1 = run_extract_synthesize({"extractions": e1})["meta_analysis"][0]
        self.assertEqual(m1["pooling_decision"], "not_pooled")
        self.assertIn("metric_name", m1["pooling_rationale"])

        # 2. Incompatible metric_unit
        e2 = copy.deepcopy(base_ext)
        e2[1]["metric_unit"] = "milliseconds"
        m2 = run_extract_synthesize({"extractions": e2})["meta_analysis"][0]
        self.assertEqual(m2["pooling_decision"], "not_pooled")
        self.assertIn("units", m2["pooling_rationale"])

        # 3. Incompatible effect_scale
        e3 = copy.deepcopy(base_ext)
        e3[1]["effect_scale"] = "OR"
        m3 = run_extract_synthesize({"extractions": e3})["meta_analysis"][0]
        self.assertEqual(m3["pooling_decision"], "not_pooled")
        self.assertIn("scales", m3["pooling_rationale"])

        # 4. Incompatible study designs (RCT vs retrospective_cohort)
        e4 = copy.deepcopy(base_ext)
        e4[1]["study_design"] = "retrospective_cohort"
        m4 = run_extract_synthesize({"extractions": e4})["meta_analysis"][0]
        self.assertEqual(m4["pooling_decision"], "not_pooled")
        self.assertIn("design", m4["pooling_rationale"])

        # 5. Missing variance/SE/CI
        e5 = copy.deepcopy(base_ext)
        del e5[1]["se"]
        m5 = run_extract_synthesize({"extractions": e5})["meta_analysis"][0]
        self.assertEqual(m5["pooling_decision"], "not_pooled")

    def test_13_peco_framework_rob2_robins_nos_grade_coherence(self):
        payload = {
            "case_id": "peco-grade-001",
            "research_question": "Does PM2.5 exposure increase asthma hospitalization?",
            "peco": {
                "population": "Children aged 5-14",
                "exposure": "PM2.5 > 25 ug/m3",
                "comparator": "PM2.5 <= 10 ug/m3",
                "outcome": "Asthma hospitalization",
            },
            "records": [
                {
                    "record_id": "R1",
                    "study_id": "OBS1",
                    "title": "Cohort study of PM2.5 and pediatric asthma",
                    "year": 2024,
                    "source_db": "PubMed",
                    "source_locator": "obs1.pdf#p1",
                    "screening": {
                        "title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                        "full_text": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                    },
                },
                {
                    "record_id": "R2",
                    "study_id": "OBS2",
                    "title": "Case-control study of PM2.5 and pediatric asthma",
                    "year": 2024,
                    "source_db": "PubMed",
                    "source_locator": "obs2.pdf#p1",
                    "screening": {
                        "title_abstract": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                        "full_text": {"decision": "include", "criterion_id": "IC-01", "reason": "ok"},
                    },
                },
            ],
            "extractions": [
                {
                    "study_id": "OBS1",
                    "source_locator": "obs1.pdf#table1",
                    "study_design": "cohort",
                    "population_or_object": "Children",
                    "intervention_or_exposure": "High PM2.5",
                    "outcome_domain": "asthma",
                    "effect_direction": "positive",
                    "key_finding": "Increased risk.",
                },
                {
                    "study_id": "OBS2",
                    "source_locator": "obs2.pdf#table1",
                    "study_design": "case_control",
                    "population_or_object": "Children",
                    "intervention_or_exposure": "High PM2.5",
                    "outcome_domain": "asthma",
                    "effect_direction": "positive",
                    "key_finding": "Increased risk.",
                },
            ],
            "quality_appraisals": [
                {
                    "study_id": "OBS1",
                    "tool": "ROBINS-I",
                    "domains": [{"domain": "confounding", "judgment": "serious_risk", "evidence_locator": "obs1#p3"}],
                    "overall_quality": "high",  # Deliberately incoherent to test detector!
                    "evidence_locator": "obs1.pdf#methods",
                },
                {
                    "study_id": "OBS2",
                    "tool": "Newcastle-Ottawa Scale",
                    "nos_score": 2,
                    "overall_quality": "",
                    "evidence_locator": "obs2.pdf#methods",
                },
            ],
            "synthesis_claims": [{
                "claim_id": "CLM-01",
                "statement": "PM2.5 increases hospitalization.",
                "supporting_study_ids": ["OBS2"],
                "evidence_locators": ["obs2.pdf#table1"],
                "certainty": "high",  # Incoherent with low-quality OBS2!
            }],
        }
        _, syn, res = self._run_pipeline(payload)
        self.assertEqual(res["result"]["question_framework"]["type"], "PECO")
        qa_by_id = {q["study_id"]: q for q in syn["quality_appraisal"]["studies"]}
        self.assertEqual(qa_by_id["OBS2"]["overall_quality"], "low")
        self.assertEqual(len(syn["quality_appraisal"]["coherence_warnings"]), 1)
        self.assertEqual(len(syn["synthesis"]["certainty_warnings"]), 1)
        self.assertTrue(any("OBS1" in u for u in res["uncertainties"]))
        self.assertTrue(any("CLM-01" in u for u in res["uncertainties"]))

    def test_14_change_records_and_verbatim_quotes_passthrough(self):
        payload = copy.deepcopy(self.sample_input)
        payload["change_records"] = [
            {
                "version": "v1.1",
                "date": "2025-12-02",
                "change": "Clarified EC-02 to explicitly retain pharmacology dosing QA under clinical scope.",
                "impact": "REC-006 adjudicated include at Stage 1.",
            }
        ]
        _, _, res = self._run_pipeline(payload, case=self.sample_case)
        self.assertEqual(len(res["change_records"]), 1)
        self.assertEqual(res["change_records"][0]["version"], "v1.1")
        self.assertTrue(any(ev.get("verbatim_quote") for ev in res["evidence"]))
        self.assertTrue(any(f.get("verbatim_quote") for f in res["result"]["synthesis"]["material_facts"]))
        errs, warns = validate_result(res, case=self.sample_case)
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
