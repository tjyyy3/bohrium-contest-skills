#!/usr/bin/env python3
"""Comprehensive self-test suite for challenge-2dd1f64c (literature-screen-rank)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "screen.py"
EXAMPLE_CASE = ROOT / "examples" / "minimal_case.json"
sys.path.insert(0, str(ROOT))
import validate_output  # noqa: E402


def write(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, str):
        p.write_text(obj, encoding="utf-8")
    else:
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def run_tool(case, out, plan=None, top=None):
    cmd = [sys.executable, "-B", "-X", "utf8", str(TOOL), "run", "--case", str(case), "--out", str(out)]
    if plan:
        cmd.extend(["--plan", str(plan)])
    if top is not None:
        cmd.extend(["--top", str(top)])
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise AssertionError(f"tool failed: {proc.stdout}\n{proc.stderr}")
    rep = validate_output.validate(out, case_path=case)
    if not rep["valid"]:
        raise AssertionError(f"validation failed: {json.dumps(rep, ensure_ascii=False)}")
    return json.loads((Path(out) / "result.json").read_text(encoding="utf-8"))


def by_id(res):
    return {it["id"]: it for it in res["result"]["ranked"]}


def test_minimal_example(tmp):
    res = run_tool(EXAMPLE_CASE, Path(tmp) / "out")
    assert res["status"] == "answered", res["status"]
    items = by_id(res)
    # Preprint merged into canonical published paper
    assert "ex_pub" in items and "ex_preprint" not in items
    assert items["ex_pub"]["merged_ids"] == ["ex_preprint"]
    assert "preprint_published_merged" in items["ex_pub"]["flags"]
    assert items["ex_pub"]["label"] == "core_evidence"
    assert items["ex_pub"]["rank"] == 1
    # Title-only trap downgraded to method_reference + flagged needs_human
    assert items["ex_title_trap"]["label"] == "method_reference"
    assert "title_only_match_risk" in items["ex_title_trap"]["flags"]
    assert items["ex_title_trap"]["needs_human"] is True
    # Conflicting annotator opinions escalated to pending
    assert items["ex_conflict"]["label"] == "pending"
    assert items["ex_conflict"]["triage_bucket"] == "conflict_adjudication"
    assert items["ex_conflict"]["suggested_label"] == "core_evidence"
    # Stub abstract -> pending
    assert items["ex_no_abs"]["label"] == "pending"
    assert "insufficient_abstract" in items["ex_no_abs"]["flags"]
    # Review & off-topic -> cleanly excluded (pending queue stays tight!)
    assert items["ex_review"]["label"] == "exclude"
    assert items["ex_offtopic"]["label"] == "exclude"
    assert res["result"]["labels"] == {"core_evidence": 1, "method_reference": 1, "pending": 2, "exclude": 2}
    return "minimal_case.json: preprint merge, title-trap guard, conflict escalation, stub abstract, clean exclude ok"


def test_inspect_command(tmp):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(TOOL), "inspect", "--case", str(EXAMPLE_CASE)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout)
    assert info["raw_candidate_count"] == 7
    assert info["unique_canonical_count"] == 6
    assert info["duplicate_groups_detected"] == 1
    assert info["records_with_opinions"] == 1
    assert info["recommended_mode"] == "direct_rule"
    return "inspect command accurately reports schema, counts, dedupe preview, and opinion presence"


def test_empty_candidates(tmp):
    cpath = Path(tmp) / "case.json"
    write(cpath, {"case_id": "lit-empty", "question": "q", "criteria": {"include": ["x"]}, "candidates": []})
    res = run_tool(cpath, Path(tmp) / "out")
    assert res["status"] == "insufficient_evidence", res["status"]
    assert res["result"]["ranked"] == []
    return "empty candidates: status=insufficient_evidence, valid"


def test_preprint_canonical_promotion_order_independent(tmp):
    # Put preprint FIRST and published SECOND; published must still win canonical status!
    case = {
        "case_id": "preprint-order",
        "question": "ML interatomic potentials for solid electrolytes",
        "criteria": {"include": ["interatomic potential", "solid electrolyte"], "time_range": [2020, 2025]},
        "candidates": [
            {
                "id": "arx_v1",
                "title": "Equivariant interatomic potentials for fast ion transport in solid electrolytes",
                "abstract": "Preliminary preprint on equivariant interatomic potential modeling of a solid electrolyte.",
                "authors": ["Zhang, L.", "Wang, H."],
                "year": 2022,
                "journal": "arXiv",
                "doi": "10.48550/arXiv.2205.01234",
                "source_export": "arxiv",
            },
            {
                "id": "nat_pub",
                "title": "Equivariant interatomic potentials for fast ion transport in solid electrolytes",
                "abstract": "We train an equivariant interatomic potential and validate lithium diffusion across garnet solid electrolyte phases.",
                "authors": ["Zhang, L.", "Wang, H."],
                "year": 2023,
                "journal": "Nature Materials",
                "doi": "10.1038/s41563-023-01555-x",
                "study_type": "original_research",
                "source_export": "crossref",
            },
        ],
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    items = by_id(res)
    assert list(items.keys()) == ["nat_pub"], items.keys()
    assert items["nat_pub"]["merged_ids"] == ["arx_v1"]
    assert items["nat_pub"]["year"] == 2023
    assert "preprint_to_published_year_lag" in items["nat_pub"]["flags"]
    assert "version_year_conflict" not in items["nat_pub"]["flags"]
    return "preprint appearing first still promotes published version as canonical with clean year-lag tag"


def test_negation_and_bilingual_adversarial(tmp):
    case = {
        "case_id": "lit-adv-bilingual",
        "question": "中文与英文否定语境测试",
        "criteria": {
            "include": ["等离子体", "膜通透性"],
            "exclude": ["综述", "review"],
            "time_range": [2018, 2025],
        },
        "candidates": [
            {
                "id": "cn1",
                "title": "低温等离子体改变细胞膜通透性实验研究",
                "abstract": "本文并非综述，而是实测低温等离子体处理后细胞膜通透性的定量变化。",
                "year": 2022,
                "study_type": "experimental",
            },
            {
                "id": "cn2",
                "title": "低温等离子体研究综述",
                "abstract": "本综述系统总结了等离子体与膜通透性领域进展。",
                "year": 2022,
                "study_type": "review",
            },
            {
                "id": "cn3",
                "title": "低温等离子体增强膜通透性",
                "abstract": "实验测量了等离子体对膜通透性的影响，但本记录缺少年份。",
                "year": None,
            },
            {
                "id": "en_rhetorical",
                "title": "Cold plasma alters membrane permeability",
                "abstract": "We briefly review prior setups and then experimentally quantify 等离子体 effects on 膜通透性 in cultured cells.",
                "year": 2023,
                "study_type": "experimental",
            },
            {
                "id": "dup_same_id",
                "title": "等离子体与膜通透性重复导出",
                "abstract": "等离子体显著提升膜通透性。",
                "year": 2021,
                "doi": "10.9999/dup1",
                "existing_label": "include",
                "source_export": "db_a",
            },
            {
                "id": "dup_same_id",
                "title": "等离子体与膜通透性重复导出",
                "abstract": "等离子体显著提升膜通透性。",
                "year": 2021,
                "doi": "10.9999/dup1",
                "existing_label": "exclude",
                "source_export": "db_b",
            },
            "malformed-string-entry",
            {"title": "缺少 ID 的记录", "abstract": "等离子体研究，未提及其他指标。", "year": 2020},
        ],
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    assert res["status"] == "partial", res["status"]
    items = by_id(res)
    # Negated Chinese "并非综述" should NOT trigger hard exclude
    assert items["cn1"]["label"] == "core_evidence", items["cn1"]
    assert "contextual_exclude_term_ignored" in items["cn1"]["flags"]
    # True review IS excluded
    assert items["cn2"]["label"] == "exclude"
    # Missing year under active time_range -> pending + needs_human
    assert items["cn3"]["label"] == "pending" and items["cn3"]["needs_human"] is True
    assert "missing_year_for_time_range" in items["cn3"]["flags"]
    # Rhetorical "We briefly review" should NOT trigger hard exclude
    assert items["en_rhetorical"]["label"] == "core_evidence", items["en_rhetorical"]
    # Duplicate export with conflicting labels -> escalated to pending conflict adjudication
    assert items["dup_same_id"]["label"] == "pending"
    assert "export_label_conflict" in items["dup_same_id"]["flags"]
    assert items["dup_same_id"]["triage_bucket"] == "conflict_adjudication"
    assert any(e["code"] == "candidate_not_object" for e in res["errors"])
    assert any(e["code"] == "candidate_id_missing" for e in res["errors"])
    return "bilingual negation, rhetorical review exemption, missing-year time_range, export label conflict, malformed skip ok"


def test_criteria_contradictions(tmp):
    case = {
        "case_id": "crit-conflict",
        "question": "Contradictory criteria test",
        "criteria": {
            "include": ["catalysis", "review"],
            "exclude": ["review"],
            "time_range": [2025, 2015],  # inverted!
            "study_types": ["experimental"],
            "excluded_study_types": ["experimental"],
        },
        "candidates": [
            {"id": "c1", "title": "Catalysis review study", "abstract": "A detailed catalysis review.", "year": 2022, "study_type": "experimental"},
        ],
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    assert res["status"] == "partial"
    kinds = {cf["kind"] for cf in res["result"]["conflicts"]}
    assert "criteria_time_range_inverted" in kinds
    assert "criteria_include_exclude_overlap" in kinds
    assert "criteria_study_type_conflict" in kinds
    assert by_id(res)["c1"]["label"] == "pending"
    return "contradictory criteria (inverted time_range, include/exclude overlap, study_type clash) detected & escalated"


def test_massive_ties_and_topk_boundary(tmp):
    # Create 4 distinct candidates with identical label & identical score to test tie-breaking and top_k boundary disclosure
    case = {
        "case_id": "ties-topk",
        "question": "Tie-breaking and top-k boundary test",
        "criteria": {"include": ["catalyst", "selectivity"], "time_range": [2020, 2024]},
        "candidates": [
            {"id": f"p{i}", "title": f"Catalyst selectivity study variant {i}", "abstract": f"Catalyst improves selectivity in system {i}.",
             "authors": ["A. Author"], "year": 2022, "doi": f"10.1000/tie{i}", "study_type": "experimental"}
            for i in (4, 2, 1, 3)
        ],
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out", top=2)
    ranked = res["result"]["ranked"]
    assert [it["id"] for it in ranked] == ["p1", "p2"], [it["id"] for it in ranked]
    assert ranked[0]["competition_rank"] == 1 and ranked[1]["competition_rank"] == 1
    assert ranked[0]["tie_group_id"] == "TG-1" and ranked[1]["tie_group_id"] == "TG-1"
    assert ranked[0]["tie_breaker_used"] == "id_asc"
    assert len(res["result"]["cutoff_boundary_ties"]) == 2
    assert {b["id"] for b in res["result"]["cutoff_boundary_ties"]} == {"p3", "p4"}
    return "massive tie cluster deterministically ordered by id_asc with top_k boundary ties disclosed"


def test_dynamic_output_contract(tmp):
    case = {
        "case_id": "contract-test",
        "question": "Dynamic output contract compliance",
        "criteria": {"include": ["graphene"]},
        "output_contract": {
            "properties": {
                "ranked_papers": {"type": "array"},
                "screening_summary": {"type": "object"},
                "human_review_queue": {"type": "array"},
                "conflicts": {"type": "array"},
                "custom_unbound_metric": {"type": "number"},
            }
        },
        "candidates": [
            {"id": "g1", "title": "Graphene conductivity", "abstract": "We measure graphene conductivity.", "year": 2023},
        ],
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    assert "ranked_papers" in res and len(res["ranked_papers"]) == 1
    assert "screening_summary" in res and res["screening_summary"]["labelled_count"] == 1
    assert "human_review_queue" in res
    assert "custom_unbound_metric" in res and res["custom_unbound_metric"] is None
    assert res["status"] == "partial"  # honest partial downgrade for unbound contract field
    assert any(u.get("kind") == "output_contract_field_unbound" and u.get("field") == "custom_unbound_metric" for u in res["uncertainties"])
    return "dynamic output_contract binds known fields and honestly nulls+downgrades unknown fields"


def test_external_csv_and_top_level_opinions(tmp):
    csv_path = Path(tmp) / "exports.csv"
    csv_path.write_text(
        "id,title,abstract,year,doi,study_type\n"
        "csv1,Quantum error correction threshold,We prove a new quantum error correction threshold on surface codes.,2024,10.1000/qec1,original_research\n"
        "csv2,Classical sorting algorithms,We analyze quicksort pivot selection on integer arrays.,2023,10.1000/sort1,original_research\n",
        encoding="utf-8",
    )
    case = {
        "case_id": "ext-csv",
        "question": "Quantum error correction thresholds",
        "criteria": {"include": ["quantum error correction", "threshold"]},
        "candidates_file": "exports.csv",
        "reviewer_opinions": {
            "csv1": [
                {"reviewer": "Alice", "decision": "include"},
                {"reviewer": "Bob", "decision": "exclude", "reason": "needs threshold proof check"},
            ]
        },
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    items = by_id(res)
    assert set(items.keys()) == {"csv1", "csv2"}
    assert items["csv1"]["label"] == "pending" and items["csv1"]["triage_bucket"] == "conflict_adjudication"
    assert items["csv2"]["label"] == "exclude"
    return "external CSV loading + top-level reviewer_opinions attachment + adjudication ok"


def test_agent_plan_quote_verification(tmp):
    case = {
        "case_id": "plan-verify",
        "question": "Identify empirical studies of catalyst durability under alkaline electrolysis",
        "candidates": [
            {
                "id": "p_real",
                "title": "NiFe layered double hydroxide stability in alkaline water splitting",
                "abstract": "Continuous operation at 500 mA/cm2 in 1 M KOH lasted 1200 hours without overpotential drift.",
                "year": 2024,
                "study_type": "experimental",
            },
            {
                "id": "p_bad_quote",
                "title": "Electrocatalyst synthesis overview",
                "abstract": "We synthesize cobalt oxide nanoparticles by hydrothermal routes.",
                "year": 2023,
                "study_type": "experimental",
            },
        ],
    }
    plan = {
        "inclusion_clauses": [
            {"clause_id": "I1", "dimension": "method", "description": "Alkaline electrolysis durability", "phrases": ["alkaline water splitting", "1 M KOH"], "required": True, "weight": 1.0},
        ],
        "exclusion_clauses": [],
        "record_assessments": {
            "p_real": {
                "study_type_assessed": "experimental",
                "clause_judgments": [
                    {
                        "clause_id": "I1",
                        "status": "matched",
                        "field": "abstract",
                        "quote": "Continuous operation at 500 mA/cm2 in 1 M KOH lasted 1200 hours",
                    }
                ],
            },
            "p_bad_quote": {
                "clause_judgments": [
                    {
                        "clause_id": "I1",
                        "status": "matched",
                        "field": "abstract",
                        "quote": "FABRICATED QUOTE NOT IN ABSTRACT",
                    }
                ],
            },
        },
    }
    cpath, ppath = Path(tmp) / "case.json", Path(tmp) / "plan.json"
    write(cpath, case)
    write(ppath, plan)
    res = run_tool(cpath, Path(tmp) / "out", plan=ppath)
    items = by_id(res)
    assert items["p_real"]["label"] == "core_evidence"
    assert items["p_real"]["evidence"][0]["source"] == "agent_plan_verified"
    assert items["p_real"]["evidence"][0]["verbatim_verified"] is True
    # Hallucinated quote rejected & flagged!
    assert "unverified_plan_quote" in items["p_bad_quote"]["flags"]
    assert items["p_bad_quote"]["needs_human"] is True
    assert items["p_bad_quote"]["label"] == "exclude"  # fell back to rule extractor -> 0 match
    assert any(e["code"] == "unverified_plan_quote" for e in res["errors"])
    return "screening_plan verified quote accepted; fabricated quote mechanically rejected & flagged"


def main():
    tests = [
        ("minimal_example", test_minimal_example),
        ("inspect_command", test_inspect_command),
        ("empty_candidates", test_empty_candidates),
        ("preprint_canonical_promotion", test_preprint_canonical_promotion_order_independent),
        ("negation_and_bilingual_adversarial", test_negation_and_bilingual_adversarial),
        ("criteria_contradictions", test_criteria_contradictions),
        ("massive_ties_and_topk_boundary", test_massive_ties_and_topk_boundary),
        ("dynamic_output_contract", test_dynamic_output_contract),
        ("external_csv_and_opinions", test_external_csv_and_top_level_opinions),
        ("agent_plan_quote_verification", test_agent_plan_quote_verification),
    ]
    passed, failures = 0, []
    with tempfile.TemporaryDirectory(prefix="littest-") as tmp:
        for name, fn in tests:
            sub = Path(tmp) / name
            sub.mkdir()
            try:
                msg = fn(sub)
                print(f"PASS {name}: {msg}")
                passed += 1
            except Exception as exc:
                print(f"FAIL {name}: {exc}")
                failures.append((name, str(exc)))
    print(f"RESULT {passed}/{len(tests)} passed")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
