#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-tests for search-coverage-omission (example + adversarial fixtures)."""
import copy
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COVERAGE = os.path.join(ROOT, "scripts", "coverage.py")
ASSEMBLE = os.path.join(ROOT, "scripts", "assemble_result.py")
VALID = os.path.join(ROOT, "validate_output.py")
PY = sys.executable
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + ((" | " + detail) if detail else ""))


def run(args):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run([PY, "-B"] + args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return p.returncode, p.stdout, p.stderr


def write(path, obj, encoding="utf-8"):
    with open(path, "w", encoding=encoding) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def cov(cfg, td, name="cfg"):
    p = os.path.join(td, name + ".json")
    write(p, cfg)
    out = os.path.join(td, name + "_out.json")
    rc, so, se = run([COVERAGE, p, "--out", out])
    data = None
    if rc == 0 and os.path.exists(out):
        with open(out, "r", encoding="utf-8") as f:
            data = json.load(f)
    return rc, data, so, se


def base_config():
    return json.load(open(os.path.join(ROOT, "examples", "minimal_config.json"), encoding="utf-8"))


def q3_of(data):
    return [s for s in data["supplementary"] if s["query_id"] == "Q3"][0]


def row_of(data, rid):
    return [h for h in data["hit_matrix"] if h["reference_id"] == rid][0]


def main():
    with tempfile.TemporaryDirectory() as td:
        # 1. public example
        rc, so, se = run([COVERAGE, os.path.join(ROOT, "examples", "minimal_config.json"), "--out", os.path.join(td, "analysis.json")])
        check("coverage_example_exit0", rc == 0, se[:120])
        a = json.load(open(os.path.join(td, "analysis.json"), encoding="utf-8"))
        c = a["coverage"]
        check("coverage_example_numbers", c["denominator"] == 3 and c["numerator"] == 3 and abs(c["coverage"] - 1.0) < 1e-9, str(c))
        check("coverage_baseline_before_supp", a["coverage_before_supplementary"]["numerator"] == 2 and abs(a["coverage_before_supplementary"]["coverage"] - 2 / 3) < 1e-9)
        supp = q3_of(a)
        check("supplementary_gain", supp["newly_covered"] == 1 and abs(supp["marginal_gain"] - 1 / 3) < 1e-9, str(supp))
        check("coverage_after_supp", a["coverage_after_supplementary"]["numerator"] == 3 and abs(a["coverage_after_supplementary"]["coverage"] - 1.0) < 1e-9, str(a["coverage_after_supplementary"]))
        st = {h["reference_id"]: h["status"] for h in a["hit_matrix"]}
        check("hit_matrix_statuses", st.get("R1") == "matched" and st.get("R2") == "matched" and st.get("R3") == "matched" and st.get("R4") == "unavailable", str(st))

        # 1b. the same paper returned by a round-1 query and by the supplemental query,
        # with the supplemental record listed first: baseline 2/3, the supplement adds 1
        cfg = base_config()
        cfg["case_id"] = "ORDER-1"
        cfg["records"] = [dict(r) for r in cfg["records"]]
        cfg["records"].insert(0, dict(cfg["records"][0], id="REC1-S", query_id="Q3"))
        rc, data, so, se = cov(cfg, td, "order")
        before = data["coverage_before_supplementary"]
        s3 = q3_of(data)
        check("supp_gain_independent_of_record_order", rc == 0 and before["numerator"] == 2 and abs(before["coverage"] - 2 / 3) < 1e-9
              and s3["newly_covered"] == 1 and s3["newly_covered_ids"] == ["R3"] and s3["covered_reference_items"] == 2
              and s3["already_covered"] == 1 and abs(s3["marginal_gain"] - 1 / 3) < 1e-9
              and data["coverage_after_supplementary"]["numerator"] == 3, str((before, s3)))
        r1 = row_of(data, "R1")
        check("first_hit_attributed_to_earliest_round", r1["matched_record_id"] == "REC1" and r1["query_id"] == "Q1" and r1["round"] == 1
              and len(r1["all_matches"]) == 2 and {m["query_id"] for m in r1["all_matches"]} == {"Q1", "Q3"}, str(r1))
        cfg2 = copy.deepcopy(cfg)
        cfg2["case_id"] = "ORDER-2"
        for r in cfg2["records"]:
            r.pop("doi", None)
        for it in cfg2["reference_set"]["items"]:
            it.pop("doi", None)
        rc, data, so, se = cov(cfg2, td, "order_title")
        check("supp_gain_title_only_same", rc == 0 and data["coverage_before_supplementary"]["numerator"] == 2 and q3_of(data)["newly_covered"] == 1
              and row_of(data, "R1")["matched_record_id"] == "REC1", str((data["coverage_before_supplementary"], q3_of(data))))

        # 1c. round given on the records only: the query is still a supplementary round
        cfg = base_config()
        cfg["case_id"] = "ROUND-1"
        for q in cfg["queries"]:
            q.pop("round", None)
        cfg["records"][2]["round"] = 2
        rc, data, so, se = cov(cfg, td, "roundrec")
        s3 = q3_of(data)
        check("supp_round_from_records", rc == 0 and data["coverage_before_supplementary"]["numerator"] == 2 and s3["newly_covered"] == 1 and s3["round"] == 2, str(s3))

        # 1d. PMID exact match
        cfg = base_config()
        cfg["case_id"] = "PMID-1"
        cfg["reference_set"]["items"][1]["pmid"] = "PMID: 29876543"
        cfg["records"][1]["pmid"] = "29876543"
        cfg["records"][1]["title"] = "A Completely Different Printed Title"
        rc, data, so, se = cov(cfg, td, "pmid")
        r2 = row_of(data, "R2")
        check("pmid_exact_match", rc == 0 and r2["status"] == "matched" and r2["match_method"] == "pmid" and data["coverage"]["numerator"] == 3, str(r2))

        # 1e. odd metadata must not crash
        cfg = base_config()
        cfg["case_id"] = "ODD-1"
        cfg["records"][1]["year"] = "2018a"
        cfg["records"][1]["title"] = "Delta Epsilon Review Article"
        cfg["records"][1]["authors"] = 3
        rc, data, so, se = cov(cfg, td, "odd")
        check("odd_year_and_authors_no_crash", rc == 0 and data is not None and data["coverage"]["numerator"] == 2, se[:160])

        # 1f. an unmatched item whose title shares a query term is not a "query term gap"
        cfg = base_config()
        cfg["case_id"] = "TERM-1"
        cfg["reference_set"]["items"].append({"id": "R9", "title": "Alpha Unreturned Study", "authors": ["New, A."], "year": 2020})
        rc, data, so, se = cov(cfg, td, "term")
        mc = {m["reference_id"]: m["classification"] for m in data["missed_classification"]}
        check("term_overlap_not_term_gap", rc == 0 and mc.get("R9") == "inconclusive", str(mc))

        # 2. omission classification
        cfg = base_config()
        cfg["case_id"] = "DIRTY-1"
        cfg["reference_set"]["items"] += [
            {"id": "R5", "title": "Wholly Unrelated Topic Words", "authors": ["Zed"], "year": 2020},
            {"id": "R6", "title": "Old Historical Review", "authors": ["Old"], "year": 2000},
            {"id": "R7", "title": "Pubmed Only Study", "authors": ["Med"], "year": 2020, "indexed_by": ["pubmed"]},
            {"id": "R8", "year": 2020, "reason": "not_available_metadata_only"}
        ]
        cfg["records"] = [r for r in cfg["records"] if r["id"] != "REC3"]
        cfg["queries"] = [q for q in cfg["queries"] if q["id"] != "Q3"]
        rc, data, so, se = cov(cfg, td, "dirty")
        check("dirty_exit0", rc == 0, se[:120])
        mc = {m["reference_id"]: m["classification"] for m in data["missed_classification"]}
        check("class_query_term_gap", mc.get("R5") == "query_term_gap", str(mc))
        check("class_time_window_cut", mc.get("R6") == "time_window_cut", str(mc))
        check("class_source_not_indexed", mc.get("R7") == "source_not_indexed", str(mc))
        check("class_inconclusive_honest", mc.get("R8") == "inconclusive", str(mc))
        check("dirty_denominator_counts_eligible", data["coverage"]["denominator"] == 7, str(data["coverage"]))

        # 3. missing reference set -> coverage null, status unable
        rc, data, so, se = cov({"case_id": "EMPTY-1", "records": [{"id": "x", "title": "T"}], "queries": []}, td, "noref")
        check("missing_ref_exit0", rc == 0 and data["coverage"]["denominator"] == 0 and data["coverage"]["coverage"] is None, str(data.get("coverage")))
        casep = os.path.join(td, "case.json")
        write(casep, {"case_id": "EMPTY-1"})
        anp = os.path.join(td, "noref_out.json")
        rc, so, se = run([ASSEMBLE, "--case", casep, "--analysis", anp, "--out", os.path.join(td, "res_noref.json")])
        res = json.load(open(os.path.join(td, "res_noref.json"), encoding="utf-8"))
        check("assemble_unable_not_fabricated", rc == 0 and res["status"]["code"] == "unable_to_determine" and res["status"]["reason"], str(res["status"]))

        # 4. assemble + validate example
        casep = os.path.join(ROOT, "examples", "case.json")
        anp = os.path.join(td, "analysis.json")
        resp = os.path.join(td, "result.json")
        rc, so, se = run([ASSEMBLE, "--case", casep, "--analysis", anp, "--out", resp])
        check("assemble_example", rc == 0, se[:120])
        rc, so, se = run([VALID, resp, "--case", casep])
        check("validate_example_valid", rc == 0 and "VALID" in so, so.strip().splitlines()[-1] if so.strip() else "")
        res = json.load(open(resp, encoding="utf-8"))
        check("assemble_evidence_not_invented", isinstance(res["evidence"], list) and res["evidence"] == a["evidence"])

        # 5. validator adversarial
        bad_arith = dict(res, result=dict(res["result"], coverage={"denominator": 2, "numerator": 1, "coverage": 0.9, "omission_rate": 0.1}))
        bad_num = dict(res, result=dict(res["result"], coverage={"denominator": 2, "numerator": 3, "coverage": 1.5, "omission_rate": -0.5}))
        bad_miss = dict(res, result=dict(res["result"], missed_classification=[{"reference_id": "R5", "classification": "query_term_gap", "evidence": ""}]))
        bad_class = dict(res, result=dict(res["result"], missed_classification=[{"reference_id": "R5", "classification": "whatever", "evidence": "q"}]))
        bad_ev = dict(res, evidence=[])
        bad_hm = dict(res, result=dict(res["result"], hit_matrix=[]))
        no_case = {k: v for k, v in res.items() if k != "case_id"}
        bad_gain = dict(res, result=dict(res["result"], supplementary=[{"query_id": "Q9", "newly_covered": 3, "marginal_gain": 1.0}]))
        flipped = [dict(h, status="unmatched", matched_record_id=None, match_method=None) if h["status"] == "matched" else h for h in res["result"]["hit_matrix"]]
        bad_hm2 = dict(res, result=dict(res["result"], hit_matrix=flipped))
        bad_before = dict(res, result=dict(res["result"], coverage_before_supplementary={"numerator": 3, "coverage": 0.5}))
        all_bad = True
        for name, obj in [("arith", bad_arith), ("num_gt_den", bad_num), ("miss_no_evidence", bad_miss),
                          ("bad_class", bad_class), ("empty_evidence", bad_ev), ("empty_hit_matrix", bad_hm), ("no_case", no_case),
                          ("gain_exceeds_omissions", bad_gain), ("matched_rows_vs_numerator", bad_hm2), ("baseline_inconsistent", bad_before)]:
            p = os.path.join(td, "bad_" + name + ".json")
            write(p, obj)
            rc, so, se = run([VALID, p, "--case", casep])
            if rc != 1:
                all_bad = False
                print("  expected INVALID for", name, "got", rc, so.strip()[:200])
        check("validate_rejects_adversarial", all_bad)

        # 6. unreadable config, non-object config
        bad = os.path.join(td, "bad.json")
        with open(bad, "wb") as f:
            f.write(b"\xff\xfe\x00broken")
        rc, so, se = run([COVERAGE, bad])
        check("coverage_unreadable_exit2", rc == 2 and "ERROR" in se)
        p = os.path.join(td, "list.json")
        write(p, [1, 2, 3])
        rc, so, se = run([COVERAGE, p])
        check("coverage_non_object_exit1", rc == 1 and "ERROR" in se)

        # 7. zero retrieval (queries present, records=[]) vs missing retrieval records
        cfg = base_config()
        cfg["case_id"] = "NOREC-1"
        cfg["records"] = []
        rc, data, so, se = cov(cfg, td, "norec")
        check("no_records_honest_zero", rc == 0 and data["coverage"]["numerator"] == 0
              and data["coverage"]["coverage"] == 0.0 and any("no search records" in x for x in data["limits"]))
        write(os.path.join(td, "norec_case.json"), {"case_id": "NOREC-1"})
        rc, so, se = run([ASSEMBLE, "--case", os.path.join(td, "norec_case.json"), "--analysis", os.path.join(td, "norec_out.json"), "--out", os.path.join(td, "norec_res.json")])
        norec_res = json.load(open(os.path.join(td, "norec_res.json"), encoding="utf-8"))
        check("zero_retrieval_partial_status", rc == 0 and norec_res["status"]["code"] == "partial")
        rc, so, se = run([VALID, os.path.join(td, "norec_res.json"), "--case", os.path.join(td, "norec_case.json")])
        check("zero_retrieval_validates", rc == 0 and "VALID" in so)

        # 8. missing retrieval records (reference set only, no records key) -> coverage null, ref stats preserved
        cfg = {"case_id": "REFONLY-1", "reference_set": base_config()["reference_set"], "queries": []}
        rc, data, so, se = cov(cfg, td, "refonly")
        check("missing_records_coverage_null", rc == 0 and data["reference_set"]["n_eligible"] == 3
              and data["coverage"]["coverage"] is None and data["coverage"]["omission_rate"] is None
              and data["missed_classification"] == [], str(data.get("coverage")))
        write(os.path.join(td, "refonly_case.json"), {"case_id": "REFONLY-1"})
        rc, so, se = run([ASSEMBLE, "--case", os.path.join(td, "refonly_case.json"), "--analysis", os.path.join(td, "refonly_out.json"), "--out", os.path.join(td, "refonly_res.json")])
        refonly_res = json.load(open(os.path.join(td, "refonly_res.json"), encoding="utf-8"))
        check("missing_records_unable_status", rc == 0 and refonly_res["status"]["code"] == "unable_to_determine", str(refonly_res.get("status")))
        rc, so, se = run([VALID, os.path.join(td, "refonly_res.json"), "--case", os.path.join(td, "refonly_case.json")])
        check("missing_records_validates", rc == 0 and "VALID" in so, so.strip())

        # 9. author formats ("Smith, J." vs "John Smith" and Crossref [{"family": "Chen"}]) + fuzzy match
        cfg = {
            "case_id": "AUTH-1",
            "reference_set": {"items": [
                {"id": "R1", "title": "Deep Learning for Molecular Property Prediction in Chemistry", "authors": ["Smith, J."], "year": 2021},
                {"id": "R2", "title": "Graph Neural Networks in Modern Computational Drug Discovery", "authors": [{"family": "Chen", "given": "Wei"}], "year": 2020},
                {"id": "R3", "title": "Quantum Chemistry Basis Sets Benchmark Review Study", "authors": ["Brown, A."], "year": 2019}
            ]},
            "queries": [{"id": "Q1", "expression": "molecular drug", "field": "title", "time_window": "2018-2023", "source": "Crossref", "round": 1}],
            "records": [
                {"id": "REC1", "title": ["Deep Learning for Molecular Property Prediction in Chemistry Analysis"], "authors": ["John Smith"], "pubYear": 2021, "source": "crossref", "query_id": "Q1"},
                {"id": "REC2", "title": "Graph Neural Networks in Modern Computational Drug Discovery Survey", "authors": ["Wei Chen"], "issued": {"date-parts": [[2020]]}, "source": "crossref", "query_id": "Q1"},
                {"id": "REC3", "title": "Quantum Chemistry Basis Sets Benchmark Review", "authors": ["Alice White"], "year": 2015, "source": "crossref", "query_id": "Q1"}
            ]
        }
        rc, data, so, se = cov(cfg, td, "auth")
        check("author_formats_fuzzy_matched", rc == 0 and row_of(data, "R1")["status"] == "matched"
              and row_of(data, "R2")["status"] == "matched", str(data["hit_matrix"][:2]))
        check("ambiguous_conflict_marked_inconclusive", row_of(data, "R3")["status"] == "ambiguous"
              and any(m["reference_id"] == "R3" and m["classification"] == "inconclusive" and "REC3" in m["evidence"] for m in data["missed_classification"])
              and not any(m["reference_id"] == "R3" for m in data["residual_omissions"]))

        # 10. content-based field_restriction, boolean/stopword filtering in query_term_gap, case-insensitive source_not_indexed
        cfg = {
            "case_id": "CLASS-2",
            "reference_set": {"items": [
                {"id": "R_FLD", "title": "Novel Catalyst Synthesis", "abstract": "Evaluated with transformer attention mechanisms.", "year": 2021},
                {"id": "R_GAP", "title": "Structure and Function of Proteins", "year": 2021},
                {"id": "R_SRC", "title": "Transformer Survey", "year": 2021, "indexed_by": ["PubMed"]},
                {"id": "R_DOI", "title": "Transformer Malformed DOI Paper", "doi": "not-a-valid-doi", "year": 2021}
            ]},
            "queries": [{"id": "Q1", "expression": "transformer AND catalyst", "field": "title", "time_window": "2019-2023", "source": "crossref", "round": 1}],
            "records": []
        }
        rc, data, so, se = cov(cfg, td, "class2")
        mc = {m["reference_id"]: m for m in data["missed_classification"]}
        check("class_content_field_restriction", mc["R_FLD"]["classification"] == "field_restriction", str(mc["R_FLD"]))
        check("class_bool_stopword_query_term_gap", mc["R_GAP"]["classification"] == "query_term_gap", str(mc["R_GAP"]))
        check("class_case_insensitive_source_not_indexed", mc["R_SRC"]["classification"] == "source_not_indexed", str(mc["R_SRC"]))
        check("class_malformed_doi_anomaly", mc["R_DOI"]["classification"] == "identifier_anomaly", str(mc["R_DOI"]))

        # 11. candidates includes all matched records (not just earliest round) + missing_metadata + sorted + missing item IDs not dropped
        cfg = base_config()
        cfg["case_id"] = "CAND-1"
        cfg["records"] = [dict(r) for r in cfg["records"]]
        cfg["records"].insert(0, {"id": "REC1-S", "doi": "10.1000/alpha-2020", "title": "Alpha Beta Gamma Study", "query_id": "Q3"})
        cfg["reference_set"]["items"] = list(cfg["reference_set"]["items"]) + [
            {"title": "Missing ID One", "year": 2020},
            {"title": "Missing ID Two", "year": 2020}
        ]
        rc, data, so, se = cov(cfg, td, "cand")
        cand_by_id = {c["record_id"]: c for c in data["candidates"]}
        check("candidates_all_matched_records_marked", cand_by_id["REC1"]["in_reference_set"] and cand_by_id["REC1-S"]["in_reference_set"]
              and not cand_by_id["REC4"]["in_reference_set"] and "authors" in cand_by_id["REC1-S"]["missing_metadata"])
        check("candidates_sorted_ref_first", data["candidates"][-1]["record_id"] == "REC4")
        check("missing_ref_ids_not_dropped_as_dup", data["reference_set"]["n_items"] == 6 and not data["reference_set"]["duplicates"])

        # 12. extra adversarial validator checks (success with null coverage / ambiguous, duplicate hit_matrix, missing missed_classification, bad supp total)
        bad_succ_amb = copy.deepcopy(res)
        bad_succ_amb["result"]["hit_matrix"][0] = {"reference_id": "R1", "status": "ambiguous", "matched_record_id": None, "match_method": "title_fuzzy(0.90)", "evidence": "x"}
        bad_succ_amb["result"]["coverage"] = {"denominator": 3, "numerator": 2, "coverage": 2 / 3, "omission_rate": 1 / 3}
        bad_succ_amb["result"]["coverage_after_supplementary"] = {"numerator": 2, "coverage": 2 / 3, "omission_rate": 1 / 3}
        bad_dup_hm = copy.deepcopy(res)
        bad_dup_hm["result"]["hit_matrix"].append(copy.deepcopy(bad_dup_hm["result"]["hit_matrix"][0]))
        bad_missing_mc = copy.deepcopy(res)
        bad_missing_mc["result"]["hit_matrix"][0] = {"reference_id": "R1", "status": "unmatched", "matched_record_id": None, "match_method": None, "evidence": "x"}
        bad_missing_mc["result"]["coverage"] = {"denominator": 3, "numerator": 2, "coverage": 2 / 3, "omission_rate": 1 / 3}
        bad_missing_mc["result"]["coverage_after_supplementary"] = {"numerator": 2, "coverage": 2 / 3, "omission_rate": 1 / 3}
        bad_supp_after = copy.deepcopy(res)
        bad_supp_after["result"]["coverage_before_supplementary"] = {"numerator": 1, "coverage": 1 / 3}
        all_bad2 = True
        for name, obj in [("succ_with_ambiguous", bad_succ_amb), ("dup_hit_matrix", bad_dup_hm),
                          ("unmatched_without_mc", bad_missing_mc), ("supp_after_mismatch", bad_supp_after)]:
            p = os.path.join(td, "bad2_" + name + ".json")
            write(p, obj)
            rc, so, se = run([VALID, p, "--case", casep])
            if rc != 1:
                all_bad2 = False
                print("  expected INVALID for", name, "got", rc, so.strip()[:200])
        check("validate_rejects_extra_adversarial", all_bad2)

    total = len(PASS) + len(FAIL)
    print("\nSELF-TESTS: %d/%d passed" % (len(PASS), total))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
