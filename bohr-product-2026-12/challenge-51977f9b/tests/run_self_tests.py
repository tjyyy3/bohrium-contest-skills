#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive offline self-test suite for Systematic Literature Review Skill.

Run with:
  python -B -X utf8 tests/run_self_tests.py
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(BASE_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from assemble_result import assemble  # noqa: E402
from common import load_json, write_json  # noqa: E402
from extract_synthesize import run_extract_synthesize  # noqa: E402
from screen_prisma import run_screening  # noqa: E402
from validate_output import validate_result  # noqa: E402


class SystematicReviewSkillTests(unittest.TestCase):
    def setUp(self):
        self.sample_case = load_json(os.path.join(BASE_DIR, "examples", "sample_case.json"))
        self.sample_input = load_json(os.path.join(BASE_DIR, "examples", "sample_input.json"))

    def _run_pipeline(self, payload, case=None, auto_rules=False):
        scr = run_screening(payload, auto_apply_rules=auto_rules)
        syn = run_extract_synthesize(payload, screen_data=scr)
        res = assemble(scr, syn, case_data=case)
        return scr, syn, res

    def _run_cli(self, args):
        cmd = [sys.executable, "-B", "-X", "utf8"] + args
        return subprocess.run(
            cmd,
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_01_normal_end_to_end_and_cli(self):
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
        self.assertEqual(pf["full_text_excluded"], 1)
        self.assertEqual(res["status"]["code"], "success")

        errors, warnings = validate_result(res, case=self.sample_case)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

        # Also test full CLI roundtrip
        with tempfile.TemporaryDirectory() as td:
            scr_p = os.path.join(td, "scr.json")
            syn_p = os.path.join(td, "syn.json")
            out_p = os.path.join(td, "result.json")
            p1 = self._run_cli([os.path.join("scripts", "screen_prisma.py"), os.path.join("examples", "sample_input.json"), "--out", scr_p])
            self.assertEqual(p1.returncode, 0, p1.stderr)
            p2 = self._run_cli([os.path.join("scripts", "extract_synthesize.py"), os.path.join("examples", "sample_input.json"), "--screen", scr_p, "--out", syn_p])
            self.assertEqual(p2.returncode, 0, p2.stderr)
            p3 = self._run_cli([os.path.join("scripts", "assemble_result.py"), "--screen", scr_p, "--synthesis", syn_p, "--case", os.path.join("examples", "sample_case.json"), "--out", out_p])
            self.assertEqual(p3.returncode, 0, p3.stderr)
            p4 = self._run_cli(["validate_output.py", out_p, "--case", os.path.join("examples", "sample_case.json")])
            self.assertEqual(p4.returncode, 0, p4.stdout + p4.stderr)
            self.assertIn("RESULT: VALID", p4.stdout)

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

        # Test auto-detected unresolved contradiction (e.g. positive vs null without supplied explanation)
        payload = copy.deepcopy(self.sample_input)
        payload["contradictions"] = []
        for ext in payload["extractions"]:
            if ext["study_id"] == "S02":
                ext["effect_direction"] = "null"
        _, syn2, res2 = self._run_pipeline(payload, case=self.sample_case)
        self.assertEqual(len(syn2["conflict_matrix"]), 1)
        self.assertEqual(syn2["conflict_matrix"][0]["resolution_status"], "unresolved_conflict")
        self.assertTrue(any("unresolved" in u.lower() for u in res2["uncertainties"]))

    def test_03_missing_full_text_routed_to_not_retrieved_and_partial(self):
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
        scr, syn, res = self._run_pipeline(payload, case=self.sample_case)
        pf = res["result"]["prisma_flow"]
        self.assertEqual(pf["title_abstract_included"], 6)
        self.assertEqual(pf["reports_sought_for_retrieval"], 6)
        self.assertEqual(pf["reports_not_retrieved"], 1)
        self.assertEqual(pf["reports_assessed_for_eligibility"], 5)
        self.assertEqual(pf["studies_included"], 4)
        self.assertEqual(len(res["result"]["unverified_or_missing_full_texts"]), 1)
        self.assertEqual(res["status"]["code"], "partial")

        errors, _ = validate_result(res, case=self.sample_case)
        self.assertEqual(errors, [])

        # Adversarial: cannot pretend success when full text is unretrieved
        bad_res = copy.deepcopy(res)
        bad_res["status"]["code"] = "success"
        errors, _ = validate_result(bad_res, case=self.sample_case)
        self.assertTrue(any("unretrieved" in e for e in errors), errors)

        # Adversarial: cannot force unavailable full text into included_studies
        bad_res2 = copy.deepcopy(res)
        bad_res2["result"]["included_studies"].append({"study_id": "S99", "record_id": "REC-999"})
        errors2, _ = validate_result(bad_res2, case=self.sample_case)
        self.assertTrue(any("Unretrieved full-text study S99" in e for e in errors2), errors2)

    def test_04_unresolved_disagreement_and_auto_rules_conflict(self):
        payload = copy.deepcopy(self.sample_input)
        # Remove adjudication from REC-006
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

        # Test auto-apply-rules precedence & criterion conflict logging
        rule_payload = {
            "case_id": "rule-test-001",
            "research_question": "Test declarative rules",
            "eligibility_criteria": {
                "version": "v1.0",
                "precedence": ["EC-YEAR", "EC-LANG"],
                "inclusion": [{"id": "IC-TOPIC", "domain": "topic", "keywords_any": ["clinical rag"]}],
                "exclusion": [
                    {"id": "EC-YEAR", "domain": "date", "min_year": 2022},
                    {"id": "EC-LANG", "domain": "lang", "languages_allowed": ["en"]},
                ],
            },
            "records": [
                {
                    "record_id": "R1",
                    "title": "Clinical RAG in 2020",
                    "year": 2020,
                    "language": "en",
                }
            ],
        }
        scr_rule = run_screening(rule_payload, auto_apply_rules=True)
        self.assertEqual(scr_rule["prisma_flow"]["title_abstract_excluded"], 1)
        self.assertEqual(scr_rule["screening_log"][0]["exclusion_criterion_id"], "EC-YEAR")
        self.assertEqual(len(scr_rule["criterion_conflicts"]), 1)

    def test_05_empty_search_vs_missing_records(self):
        # Case A: Queries executed, 0 records returned -> partial
        zero_hit_payload = {
            "case_id": "empty-hits-001",
            "research_question": "Ultra-rare intervention review",
            "search_strategy": {"queries": [{"query_id": "Q1", "database": "PubMed", "expression": "rare_xyz"}]},
            "records": [],
        }
        scr, syn, res = self._run_pipeline(zero_hit_payload)
        self.assertEqual(res["status"]["code"], "partial")
        self.assertEqual(res["result"]["prisma_flow"]["records_identified"], 0)
        errors, _ = validate_result(res)
        self.assertEqual(errors, [])

        # Case B: Missing records & no queries -> unable_to_determine
        missing_payload = {
            "case_id": "missing-corpus-001",
            "research_question": "Missing corpus review",
        }
        scr2, syn2, res2 = self._run_pipeline(missing_payload)
        self.assertEqual(res2["status"]["code"], "unable_to_determine")
        errors2, _ = validate_result(res2)
        self.assertEqual(errors2, [])

        # Adversarial: cannot report success on 0 identified records
        bad_res = copy.deepcopy(res)
        bad_res["status"]["code"] = "success"
        errors3, _ = validate_result(bad_res)
        self.assertTrue(any("records_identified is 0" in e for e in errors3), errors3)

    def test_06_malformed_inputs_fail_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            # Invalid JSON
            bad_json = os.path.join(td, "bad.json")
            with open(bad_json, "w", encoding="utf-8") as f:
                f.write("{broken json")
            p1 = self._run_cli([os.path.join("scripts", "screen_prisma.py"), bad_json, "--out", os.path.join(td, "o.json")])
            self.assertEqual(p1.returncode, 2)
            self.assertIn("ERROR:", p1.stderr)

            # NaN literal in JSON
            nan_json = os.path.join(td, "nan.json")
            with open(nan_json, "w", encoding="utf-8") as f:
                f.write('{"case_id": "x", "val": NaN}')
            p2 = self._run_cli(["validate_output.py", nan_json])
            self.assertEqual(p2.returncode, 2)
            self.assertIn("Non-finite", p2.stderr)

            # Non-object JSON
            list_json = os.path.join(td, "list.json")
            with open(list_json, "w", encoding="utf-8") as f:
                json.dump([1, 2, 3], f)
            p3 = self._run_cli([os.path.join("scripts", "extract_synthesize.py"), list_json, "--out", os.path.join(td, "o2.json")])
            self.assertEqual(p3.returncode, 2)

            # Invalid stage decision
            bad_dec = copy.deepcopy(self.sample_input)
            bad_dec["records"][0]["screening"]["title_abstract"]["decision"] = "maybe_later"
            bad_dec_p = os.path.join(td, "bad_dec.json")
            write_json(bad_dec_p, bad_dec)
            p4 = self._run_cli([os.path.join("scripts", "screen_prisma.py"), bad_dec_p, "--out", os.path.join(td, "o3.json")])
            self.assertEqual(p4.returncode, 2)

    def test_07_arbitrary_output_contract_schemas(self):
        _, _, res = self._run_pipeline(self.sample_input, case=self.sample_case)

        # 1. List of string field names
        case_str_list = {"case_id": res["case_id"], "required_fields": ["case_id", "prisma_flow", "missing_custom_field"]}
        errs, _ = validate_result(res, case=case_str_list)
        self.assertTrue(any("missing_custom_field" in e for e in errs), errs)

        # 2. List of field descriptor dicts with enum & type
        case_desc_list = {
            "case_id": res["case_id"],
            "output_contract": [
                {"name": "prisma_flow", "type": "object", "required": True},
                {"name": "review_tier", "type": "string", "enum": ["gold", "silver"], "required": True},
            ],
        }
        errs2, _ = validate_result(res, case=case_desc_list)
        self.assertTrue(any("review_tier" in e for e in errs2), errs2)

        res_with_tier = copy.deepcopy(res)
        res_with_tier["review_tier"] = "bronze"
        errs3, _ = validate_result(res_with_tier, case=case_desc_list)
        self.assertTrue(any("enum mismatch" in e for e in errs3), errs3)

        res_with_tier["review_tier"] = "gold"
        errs4, _ = validate_result(res_with_tier, case=case_desc_list)
        self.assertEqual(errs4, [])

        # 3. Mapping output_contract (field -> type string)
        case_map = {"case_id": res["case_id"], "output_contract": {"case_id": "string", "prisma_flow": "integer"}}
        errs5, _ = validate_result(res, case=case_map)
        self.assertTrue(any("type mismatch" in e for e in errs5), errs5)

    def test_08_adversarial_prisma_backlink_and_exclusion_integrity(self):
        _, _, res = self._run_pipeline(self.sample_input, case=self.sample_case)

        # 1. PRISMA arithmetic corruption
        bad1 = copy.deepcopy(res)
        bad1["result"]["prisma_flow"]["records_screened"] = 99
        errs1, _ = validate_result(bad1, case=self.sample_case)
        self.assertTrue(any("PRISMA mismatch" in e for e in errs1), errs1)

        # 2. Excluded study missing exclusion reason
        bad2 = copy.deepcopy(res)
        for row in bad2["result"]["screening_log"]:
            if row["final_status"] == "excluded_title_abstract":
                row["exclusion_reason"] = ""
                row["exclusion_criterion_id"] = ""
        errs2, _ = validate_result(bad2, case=self.sample_case)
        self.assertTrue(any("excluded without exclusion_reason" in e for e in errs2), errs2)

        # 3. Claim cites excluded or non-existent study_id
        bad3 = copy.deepcopy(res)
        bad3["result"]["synthesis"]["claims"][0]["supporting_study_ids"].append("REC-003")
        errs3, _ = validate_result(bad3, case=self.sample_case)
        self.assertTrue(any("non-included study_id" in e for e in errs3), errs3)

        # 4. Claim missing evidence_locators
        bad4 = copy.deepcopy(res)
        bad4["result"]["synthesis"]["claims"][0]["evidence_locators"] = []
        errs4, _ = validate_result(bad4, case=self.sample_case)
        self.assertTrue(any("missing evidence_locators" in e for e in errs4), errs4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
