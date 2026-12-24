#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-tests for citation/fact verification (example + adversarial)."""
import copy
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check_citations.py")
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


def write(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def run_script(cfg, td, name):
    p = os.path.join(td, name + ".json")
    write(p, cfg)
    out = os.path.join(td, name + "_out.json")
    rc, so, se = run([SCRIPT, p, "--out", out])
    data = None
    if rc == 0 and os.path.exists(out):
        with open(out, "r", encoding="utf-8") as f:
            data = json.load(f)
    return rc, data, so, se


def main():
    cfg = json.load(open(os.path.join(ROOT, "examples", "minimal_config.json"), encoding="utf-8"))
    casep = os.path.join(ROOT, "examples", "case.json")
    with tempfile.TemporaryDirectory() as td:
        rc, data, so, se = run_script(cfg, td, "example")
        check("example_exit0", rc == 0, se[:120])
        res = data["result"]
        fs = res["findings"]
        cov = res["coverage"]
        check("example_finding_count", len(fs) == 6, str([(f["claim_id"], f["judgement"]) for f in fs]))
        c1 = [f for f in fs if f["claim_id"] == "C1"]
        check("example_factual_error_contradict", any(f["judgement"] == "factual_error" and f["severity"] == "high" and f["evidence"].get("source_id") == "S1" and f["evidence"].get("quote") for f in c1), str(c1))
        c3 = [f for f in fs if f["claim_id"] == "C3"]
        check("example_retracted_high", any(f["judgement"] == "compliance_issue" and f["severity"] == "high" and "retract" in f["evidence"].get("detail", "") for f in c3), str(c3))
        c4 = [f for f in fs if f["claim_id"] == "C4"]
        check("example_missing_ref_high", any(f["judgement"] == "compliance_issue" and "R9" in f["evidence"].get("detail", "") for f in c4), str(c4))
        c2 = [f for f in fs if f["claim_id"] == "C2"]
        check("example_insufficient_evidence", any(f["judgement"] == "insufficient_evidence" for f in c2))
        check("example_locations_offsets", all(f["location"].get("char_offset", -1) >= 0 for f in fs), str([f["location"] for f in fs]))
        check("example_coverage", cov["n_claims"] == 4 and cov["n_reviewed"] == 4 and cov["n_findings"] == 6, str(cov))
        check("example_sorted_by_severity", fs[0]["severity"] == "high" and fs[-1]["severity"] in ("medium", "low"), str([f["severity"] for f in fs]))
        check("example_ids_sequential", [f["id"] for f in fs] == ["F%d" % i for i in range(1, len(fs) + 1)], str([f["id"] for f in fs]))
        # dimensions list only what the script really examined with the example's material;
        # the method/statistics labels on C1/C2/C4 do not count as a review
        check("example_dimensions_actual_checks", cov["dimensions_checked"] == ["factual", "citation_support", "ethics"]
              and [x["dimension"] for x in cov["dimensions_not_checked"]] == ["method", "statistics", "argument"]
              and cov["checks_performed"] == ["claim_structure", "citation_exists", "retraction_status", "source_support", "evidence_coverage"], str(cov["dimensions_checked"]))
        # every reviewed claim gets a four-way support level; fully supported claims have no finding
        check("example_support_assessments", [a["claim_id"] for a in cov["support_assessments"]] == ["C1", "C2", "C3", "C4"]
              and all(a["support_level"] == "none" for a in cov["support_assessments"])
              and cov["support_summary"] == {"full": 0, "partial": 0, "none": 4, "undeterminable": 0}, str(cov["support_summary"]))

        outp = os.path.join(td, "example_out.json")
        rc, so, se = run([VALID, outp, "--case", casep])
        check("example_valid", rc == 0 and "VALID" in so and "0 errors" in so and "0 warnings" in so, so.strip().replace("\n", " | ")[:300])

        # partial support is its own class and never reported as "no support"
        c = copy.deepcopy(cfg)
        c["case_id"] = "PARTIAL-1"
        c["sources"].append({"id": "S2", "quote": "趋势一致，但效应量小于报告值", "claim_ids": ["C2"], "relation": "partial"})
        rc, data, so, se = run_script(c, td, "partial")
        c2 = [f for f in data["result"]["findings"] if f["claim_id"] == "C2"]
        check("partial_support_distinct", rc == 0 and any(f["judgement"] == "partial_support" and f["support_level"] == "partial" and f["evidence"].get("quote") for f in c2)
              and not any(f["judgement"] == "insufficient_evidence" for f in c2) and data["result"]["coverage"]["support_summary"]["partial"] == 1,
              str([(f["judgement"], f["support_level"]) for f in c2]))
        rc, so, se = run([VALID, os.path.join(td, "partial_out.json")])
        check("partial_support_valid", rc == 0 and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # fully supported claim: no finding, counted under full
        c = copy.deepcopy(cfg)
        c["case_id"] = "FULL-1"
        c["sources"].append({"id": "S3", "quote": "p<0.01", "claim_ids": ["C2"], "relation": "supports"})
        rc, data, so, se = run_script(c, td, "full")
        summ = data["result"]["coverage"]["support_summary"]
        check("full_support_counted", rc == 0 and [f for f in data["result"]["findings"] if f["claim_id"] == "C2"] == []
              and summ["full"] == 1 and summ["none"] == 3, str(summ))

        # no source material: nothing is claimed as checked, status is partial
        c = copy.deepcopy(cfg)
        c["case_id"] = "NOSRC-1"
        c["sources"] = []
        rc, data, so, se = run_script(c, td, "nosources")
        cov = data["result"]["coverage"]
        check("nosources_honest", rc == 0 and data["status"]["code"] == "partial" and data["status"]["reason"]
              and "source_support" not in cov["checks_performed"] and "factual" not in cov["dimensions_checked"]
              and not ({"method", "statistics", "argument"} & set(cov["dimensions_checked"]))
              and "citation_exists" in cov["checks_performed"] and "retraction_status" in cov["checks_performed"]
              and all(a["support_level"] == "undeterminable" for a in cov["support_assessments"])
              and not any(f["judgement"] == "factual_error" for f in data["result"]["findings"]),
              str((data["status"], cov["dimensions_checked"], cov["checks_performed"])))
        rc, so, se = run([VALID, os.path.join(td, "nosources_out.json")])
        check("nosources_valid", rc == 0 and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # sources but no reference list: citation existence is not checked
        c = copy.deepcopy(cfg)
        c["case_id"] = "NOREFLIST-1"
        c["references"] = []
        rc, data, so, se = run_script(c, td, "noreflist")
        check("noreflist_partial", rc == 0 and data["status"]["code"] == "partial" and "citation_exists" not in data["result"]["coverage"]["checks_performed"]
              and "citation_support" in data["result"]["coverage"]["dimensions_checked"], str(data["result"]["coverage"]["checks_performed"]))

        # claim_type labels alone never count as a reviewed dimension
        c = copy.deepcopy(cfg)
        c["case_id"] = "LABELS-1"
        c["sources"] = []
        c["claims"] = [{"id": "L1", "paragraph": 1, "sentence_index": 3, "sentence": "已有研究通过独立实验支持这一趋势（C3）", "cited_refs": ["R3"], "claim_type": "argument"},
                       {"id": "L2", "paragraph": 1, "sentence_index": 4, "sentence": "此外，样本量 n=12 足以覆盖主要变异（C4）", "cited_refs": [], "claim_type": "method"}]
        rc, data, so, se = run_script(c, td, "labels")
        cov = data["result"]["coverage"]
        check("labels_never_claim_dimensions", rc == 0 and cov["dimensions_checked"] == ["citation_support", "ethics"]
              and [x["dimension"] for x in cov["dimensions_not_checked"]] == ["factual", "method", "statistics", "argument"], str(cov["dimensions_checked"]))

        # a class the Agent reviewed by reading is listed only together with its recorded note
        c["case_id"] = "REVIEWS-1"
        c["dimension_reviews"] = [{"dimension": "method", "note": "样本量 n=12 没有功效分析支撑"},
                                  {"dimension": "statistics", "note": ""},
                                  {"dimension": "methodology", "note": "x"}]
        rc, data, so, se = run_script(c, td, "reviews")
        cov = data["result"]["coverage"]
        check("dimension_reviews_recorded", rc == 0 and "method" in cov["dimensions_checked"] and "statistics" not in cov["dimensions_checked"]
              and cov["dimension_reviews"] == [{"dimension": "method", "note": "样本量 n=12 没有功效分析支撑"}]
              and any("statistics 缺少 note" in u for u in data["uncertainties"]) and any("methodology" in u for u in data["uncertainties"]),
              str((cov["dimensions_checked"], data["uncertainties"])))
        rc, so, se = run([VALID, os.path.join(td, "reviews_out.json")])
        check("dimension_reviews_valid", rc == 0 and "0 errors" in so and "dimension_review" in cov["checks_performed"], so.strip().replace("\n", " | ")[:200])

        # a fully supporting source is not downgraded by an extra partial source
        c = copy.deepcopy(cfg)
        c["case_id"] = "FULLPARTIAL-1"
        c["sources"].append({"id": "S3", "quote": "p<0.01", "claim_ids": ["C2"], "relation": "supports"})
        c["sources"].append({"id": "S2", "quote": "趋势一致，但效应量小于报告值", "claim_ids": ["C2"], "relation": "partial"})
        rc, data, so, se = run_script(c, td, "fullpartial")
        a2 = [a for a in data["result"]["coverage"]["support_assessments"] if a["claim_id"] == "C2"][0]
        check("full_plus_partial_stays_full", rc == 0 and a2["support_level"] == "full"
              and [f for f in data["result"]["findings"] if f["claim_id"] == "C2"] == []
              and a2["supporting_source_ids"] == ["S3"] and a2["partial_source_ids"] == ["S2"], str(a2))

        # supporting and contradicting sources together: needs review, not a confirmed factual error
        c = copy.deepcopy(cfg)
        c["case_id"] = "FULLCONTRA-1"
        c["sources"].append({"id": "S4", "quote": "强度提升 32%", "claim_ids": ["C1"], "relation": "supports"})
        rc, data, so, se = run_script(c, td, "fullcontra")
        a1 = [a for a in data["result"]["coverage"]["support_assessments"] if a["claim_id"] == "C1"][0]
        f1 = [f for f in data["result"]["findings"] if f["claim_id"] == "C1"]
        check("full_plus_contradict_needs_review", rc == 0 and a1["support_level"] == "undeterminable"
              and [f["judgement"] for f in f1] == ["unverifiable"] and set(f1[0]["evidence"].get("source_ids", [])) == {"S1", "S4"}, str((a1, f1)))
        rc, so, se = run([VALID, os.path.join(td, "fullcontra_out.json")])
        check("full_plus_contradict_valid", rc == 0 and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # partial and contradicting sources together: also needs review, not confirmed factual error
        c = copy.deepcopy(cfg)
        c["case_id"] = "PARTCONTRA-1"
        c["sources"].append({"id": "S5", "quote": "材料在27度下有所提升", "claim_ids": ["C1"], "relation": "partial"})
        rc, data, so, se = run_script(c, td, "partcontra")
        a1 = [a for a in data["result"]["coverage"]["support_assessments"] if a["claim_id"] == "C1"][0]
        f1 = [f for f in data["result"]["findings"] if f["claim_id"] == "C1"]
        check("partial_plus_contradict_needs_review", rc == 0 and a1["support_level"] == "undeterminable"
              and [f["judgement"] for f in f1] == ["unverifiable"] and set(f1[0]["evidence"].get("source_ids", [])) == {"S1", "S5"}, str((a1, f1)))
        rc, so, se = run([VALID, os.path.join(td, "partcontra_out.json")])
        check("partial_plus_contradict_valid", rc == 0 and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # unquoted sources must never trigger factual_error/partial_support/full
        c = copy.deepcopy(cfg)
        c["case_id"] = "UNQUOTED-1"
        c["sources"] = [
            {"id": "S_NOQ1", "quote": "", "claim_ids": ["C1"], "relation": "contradicts"},
            {"id": "S_NOQ2", "quote": "   ", "claim_ids": ["C2"], "relation": "partial"},
            {"id": "S_NOQ3", "quote": "", "claim_ids": ["C3"], "relation": "supports"},
        ]
        rc, data, so, se = run_script(c, td, "unquoted")
        fs_u = data["result"]["findings"]
        check("unquoted_sources_refused", rc == 0
              and not any(f["judgement"] in ("factual_error", "partial_support") for f in fs_u)
              and all(a["support_level"] in ("undeterminable", "none") for a in data["result"]["coverage"]["support_assessments"])
              and sum(1 for u in data["uncertainties"] if "缺少原文摘录" in u) == 3,
              str(([(f["claim_id"], f["judgement"]) for f in fs_u], data["uncertainties"])))
        rc, so, se = run([VALID, os.path.join(td, "unquoted_out.json")])
        check("unquoted_sources_valid", rc == 0 and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # uncited method claim without dimension_reviews gets honest unverifiable instead of silent pass
        c = copy.deepcopy(cfg)
        c["case_id"] = "UNCITED-METHOD-1"
        c["claims"] = [{"id": "M1", "paragraph": 1, "sentence_index": 4, "sentence": "此外，样本量 n=12 足以覆盖主要变异（C4）", "cited_refs": [], "claim_type": "method"}]
        rc, data, so, se = run_script(c, td, "uncited_method")
        check("uncited_method_unverifiable", rc == 0 and [f["judgement"] for f in data["result"]["findings"]] == ["unverifiable"]
              and data["result"]["coverage"]["support_assessments"][0]["support_level"] == "undeterminable",
              str(data["result"]["findings"]))

        # erratum / correction flag on reference detected
        c = copy.deepcopy(cfg)
        c["case_id"] = "ERRATUM-1"
        c["references"][1]["erratum"] = {"date": "2022-05-01", "note": "table 2 p-value corrected"}
        rc, data, so, se = run_script(c, td, "erratum")
        c2_err = [f for f in data["result"]["findings"] if f["claim_id"] == "C2"]
        check("erratum_ref_flagged", rc == 0 and any(f["judgement"] == "compliance_issue" and f["severity"] == "medium" and "erratum" in f["evidence"].get("detail", "") for f in c2_err), str(c2_err))

        # a factual claim without citation or source gets exactly one finding
        c = copy.deepcopy(cfg)
        c["case_id"] = "FACT-1"
        c["sources"] = []
        c["claims"] = [{"id": "X1", "paragraph": 1, "sentence_index": 1, "sentence": "结果显示", "cited_refs": [], "claim_type": "factual"}]
        rc, data, so, se = run_script(c, td, "fact_nosrc")
        check("factual_uncited_single_finding", rc == 0 and [f["judgement"] for f in data["result"]["findings"]] == ["unverifiable"], str([f["judgement"] for f in data["result"]["findings"]]))
        c = copy.deepcopy(cfg)
        c["case_id"] = "FACT-2"
        c["claims"] = [{"id": "X1", "paragraph": 1, "sentence_index": 1, "sentence": "结果显示", "cited_refs": [], "claim_type": "factual"}]
        rc, data, so, se = run_script(c, td, "fact_src")
        check("factual_uncited_one_finding_with_sources", rc == 0 and [f["judgement"] for f in data["result"]["findings"]] == ["insufficient_evidence"])

        # retraction flag given as an object is still detected
        c = copy.deepcopy(cfg)
        c["case_id"] = "RETR-1"
        c["references"][2]["retracted"] = {"date": "2019-01-01", "reason": "data duplication"}
        rc, data, so, se = run_script(c, td, "retracted")
        check("retracted_object_detected", rc == 0 and any(f["claim_id"] == "C3" and "retract" in f["evidence"].get("detail", "") for f in data["result"]["findings"]))

        # empty claims -> unable, no findings, no fake dimensions checked
        c = copy.deepcopy(cfg)
        c["case_id"] = "EMPTY-1"
        c["claims"] = []
        rc, data, so, se = run_script(c, td, "empty")
        check("empty_exit0_unable", rc == 0 and data["status"]["code"] == "unable_to_determine"
              and data["result"]["findings"] == [] and data["result"]["coverage"]["n_claims"] == 0
              and data["result"]["coverage"]["dimensions_checked"] == []
              and len(data["result"]["coverage"]["dimensions_not_checked"]) == 6)
        rc, so, se = run([VALID, os.path.join(td, "empty_out.json")])
        check("empty_valid", rc == 0 and "VALID" in so, so.strip().splitlines()[-1])

        # no refs and no sources -> partial, honest
        c = copy.deepcopy(cfg)
        c["case_id"] = "NOREF-1"
        c["references"] = []
        c["sources"] = []
        rc, data, so, se = run_script(c, td, "noref")
        check("noref_partial", rc == 0 and data["status"]["code"] == "partial" and data["status"]["reason"], str(data["status"]))
        check("noref_no_factual_error", all(f["judgement"] != "factual_error" for f in data["result"]["findings"]))
        rc, so, se = run([VALID, os.path.join(td, "noref_out.json")])
        check("noref_valid", rc == 0 and "0 errors" in so, so.strip().replace("\n", " | ")[:200])

        # claim without sentence -> skipped with uncertainty
        c = copy.deepcopy(cfg)
        c["case_id"] = "NOSENT-1"
        c["claims"] = c["claims"] + [{"id": "C9", "cited_refs": ["R1"], "claim_type": "factual"}]
        rc, data, so, se = run_script(c, td, "nosent")
        check("nosent_skipped", rc == 0 and data["result"]["coverage"]["n_claims"] == 5 and data["result"]["coverage"]["n_reviewed"] == 4 and any("C9" in u for u in data["uncertainties"]), str(data["uncertainties"]))

        # unknown claim type -> uncertainty, no crash
        c = copy.deepcopy(cfg)
        c["case_id"] = "UNKTYPE-1"
        c["claims"][0]["claim_type"] = "weird_type"
        rc, data, so, se = run_script(c, td, "unktype")
        check("unktype_no_crash", rc == 0 and any("未知 claim_type" in u for u in data["uncertainties"]))

        # dirty/non-dict entries -> skipped
        c = copy.deepcopy(cfg)
        c["case_id"] = "DIRTY-1"
        c["claims"] = [1, "x", None] + c["claims"]
        c["references"] = ["bad"] + c["references"]
        c["sources"] = [None] + c["sources"]
        rc, data, so, se = run_script(c, td, "dirty")
        check("dirty_no_crash", rc == 0 and data["result"]["coverage"]["n_claims"] == 4)

        # unreadable / non-object
        p = os.path.join(td, "bad.json")
        with open(p, "wb") as f:
            f.write(b"\xff\xfe\x00broken")
        rc, so, se = run([SCRIPT, p])
        check("unreadable_exit2", rc == 2 and "ERROR" in se)
        p = os.path.join(td, "list.json")
        write(p, [1, 2, 3])
        rc, so, se = run([SCRIPT, p])
        check("non_object_exit1", rc == 1 and "ERROR" in se)

        # validator adversarial
        good = json.load(open(outp, encoding="utf-8"))
        adv = []
        b = copy.deepcopy(good)
        for f in b["result"]["findings"]:
            if f["judgement"] == "factual_error":
                f["evidence"] = {"source_id": "S1"}
        adv.append(("factual_no_quote", b))
        b = copy.deepcopy(good); b["result"]["findings"][0]["quote"] = "不存在的原文"; adv.append(("quote_not_in_text", b))
        b = copy.deepcopy(good); del b["result"]["findings"][0]["location"]["paragraph"]; adv.append(("location_incomplete", b))
        b = copy.deepcopy(good); b["result"]["findings"][0]["judgement"] = "wrong"; adv.append(("bad_judgement", b))
        b = copy.deepcopy(good); b["evidence"] = []; adv.append(("no_evidence", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["n_findings"] = 99; adv.append(("n_findings_mismatch", b))
        b = copy.deepcopy(good); b["case_id"] = ""; adv.append(("no_case_id", b))
        b = copy.deepcopy(good); b["status"] = {"code": "maybe", "reason": ""}; adv.append(("bad_status", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["n_claims"] = 0; b["result"]["coverage"]["n_reviewed"] = 0; adv.append(("findings_with_zero_claims", b))
        b = copy.deepcopy(good)
        for f in b["result"]["findings"]:
            if f["judgement"] == "factual_error":
                f["evidence"] = {"source_id": "S1", "quote": "x"}
        b["result"]["findings"][0]["revision_suggestion"] = ""
        adv.append(("no_suggestion", b))
        b = copy.deepcopy(good); b["result"]["findings"][0]["support_level"] = "maybe"; adv.append(("bad_support_level", b))
        b = copy.deepcopy(good); b["result"]["findings"][3]["judgement"] = "partial_support"; b["result"]["findings"][3]["support_level"] = "partial"
        b["result"]["findings"][3]["evidence"] = {"source_id": "S2"}; adv.append(("partial_support_without_quote", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["dimensions_checked"] = []; adv.append(("empty_dimensions_success", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["dimensions_checked"] = ["factual", "citation_support", "methodology"]; adv.append(("dimension_name_outside_six", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["dimensions_not_checked"] = [{"dimension": "ethics", "reason": "x"}]; adv.append(("not_checked_overlaps_checked", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["dimension_reviews"] = [{"dimension": "method", "note": "n=12"}]; adv.append(("review_not_in_dimensions", b))
        b = copy.deepcopy(good); b["result"]["coverage"]["support_summary"]["full"] = 5; adv.append(("support_summary_mismatch", b))
        b = copy.deepcopy(good); b["result"]["findings"][0]["location"]["char_offset"] = 5; adv.append(("char_offset_mismatch", b))
        b = copy.deepcopy(good); b["result"]["findings"][0]["location"]["char_offset"] = -1; adv.append(("char_offset_minus1_in_text", b))
        b = copy.deepcopy(good); b["result"]["findings"][3]["judgement"] = "unverifiable"; b["result"]["findings"][3]["support_level"] = "full"; adv.append(("unverifiable_full_support_level", b))
        b = copy.deepcopy(good); b["result"]["findings"] = []; b["result"]["coverage"]["n_claims"] = 0; b["result"]["coverage"]["n_reviewed"] = 0; b["result"]["coverage"]["n_findings"] = 0; b["result"]["coverage"]["support_assessments"] = []; b["result"]["coverage"]["support_summary"] = {"full": 0, "partial": 0, "none": 0, "undeterminable": 0}; b["status"] = {"code": "unable_to_determine", "reason": "no claims"}; adv.append(("empty_claims_fake_dimensions", b))
        ok = True
        for name, obj in adv:
            p = os.path.join(td, "adv_" + name + ".json")
            write(p, obj)
            rc, so, se = run([VALID, p, "--case", casep])
            if rc != 1:
                ok = False
                print("  expected INVALID for", name, "got", rc, so.strip()[:200])
        check("validator_rejects_adversarial", ok)

        # validator rejects fabricated source quote when case provides sources
        b = copy.deepcopy(good)
        for f in b["result"]["findings"]:
            if f["judgement"] == "factual_error":
                f["evidence"]["quote"] = "完全不存在于来源中的伪造摘录"
        p = os.path.join(td, "adv_source_quote_fabricated.json")
        write(p, b)
        rc, so, se = run([VALID, p, "--case", os.path.join(ROOT, "examples", "minimal_config.json")])
        check("validator_rejects_fabricated_source_quote", rc == 1 and "does not match source" in so, so.strip().replace("\n", " | ")[:200])

        # validator accepts empty findings with warning when claims > 0
        b = copy.deepcopy(good)
        b["result"]["findings"] = []
        b["result"]["coverage"]["n_findings"] = 0
        p = os.path.join(td, "nofindings.json")
        write(p, b)
        rc, so, se = run([VALID, p, "--case", casep])
        check("validator_empty_findings_warn", rc == 0 and "WARNING" in so and "VALID" in so, so.strip().replace("\n", " | ")[:200])

        # validator rejects case_id mismatch
        cp = os.path.join(td, "mismatch.json")
        write(cp, {"case_id": "OTHER"})
        rc, so, se = run([VALID, outp, "--case", cp])
        check("validator_case_id_mismatch", rc == 1 and "mismatch" in so)
        # validator warns unknown contract field
        cp = os.path.join(td, "extra_contract.json")
        write(cp, {"case_id": "DEMO-CITE-1", "output_contract": {"findings": "", "nonexistent_field_xyz": ""}})
        rc, so, se = run([VALID, outp, "--case", cp])
        check("validator_warns_unknown_field", rc == 0 and "WARNING" in so and "VALID" in so)

    print("\nSELF-TESTS: %d/%d passed" % (len(PASS), len(PASS) + len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
