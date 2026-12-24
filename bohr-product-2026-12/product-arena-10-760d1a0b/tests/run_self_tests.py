#!/usr/bin/env python3
"""Comprehensive offline self-test & ablation suite for LitKG-Trace.

Run with:
    python -B -X utf8 tests/run_self_tests.py
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_graph import build_or_update_graph  # noqa: E402
from common import read_json, write_json  # noqa: E402
from export_result import export_final_result  # noqa: E402
from extract_candidates import extract_candidates  # noqa: E402
from ingest_corpus import ingest_corpus  # noqa: E402
from query_graph import run_queries  # noqa: E402
from validate_kg import validate_deliverable  # noqa: E402


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(f"ASSERTION FAILED: {msg}")


def test_1_end_to_end_and_incremental(tmp: Path) -> Dict[str, Any]:
    work = tmp / "t1_work"
    out = tmp / "t1_out"
    corpus_dir = SKILL_ROOT / "examples" / "sample_corpus"

    # 1. Ingest
    corpus = ingest_corpus(corpus_dir, work)
    assert_true(corpus["status"] == "success", f"Expected ingest success, got {corpus['status']}")
    assert_true(corpus["distinct_source_count"] == 2, f"Expected 2 distinct sources, got {corpus['distinct_source_count']}")
    assert_true(len(corpus["deduplicated_alternate_formats"]) == 1, "Expected primary-material.md to be deduplicated")
    assert_true(len(corpus["formula_cross_checks"]) >= 3, "Expected XML formula cross-checks from secondary-publisher.jats.txt")

    src_by_id = {s["source_id"]: s for s in corpus["sources"]}
    assert_true(src_by_id["paper_1_hcell"]["doi"] == "10.9999/demo.co2rr.2025.001", "Primary DOI mismatch")
    assert_true(src_by_id["paper_2_flowcell"]["doi"] == "10.9999/demo.co2rr.2025.002", "Secondary DOI leaked or missing")
    assert_true(not src_by_id["paper_1_hcell"]["pdf_page_available"], "Primary should have pdf_page_available=False")
    assert_true(not src_by_id["paper_2_flowcell"]["pdf_page_available"], "Secondary should have pdf_page_available=False")

    # 2. Candidate mining
    cands = extract_candidates(work / "corpus_index.json", work / "candidates.json")
    homonym_abbrs = {h["abbreviation"] for h in cands["homonym_alerts"]}
    assert_true(homonym_abbrs == {"MEC"}, f"Expected exact homonym alert on MEC only, got {homonym_abbrs}")
    merge_abbrs = {m["abbreviation"] for m in cands["abbreviation_merge_candidates"]}
    assert_true({"CO2RR", "OD-Cu", "DFT"}.issubset(merge_abbrs), f"Expected CO2RR/OD-Cu/DFT merge candidates, got {merge_abbrs}")

    # 3. Base KG from Paper 1
    base_kg = build_or_update_graph(
        corpus_index_path=work / "corpus_index.json",
        extraction_paths=[SKILL_ROOT / "examples" / "sample_extraction_paper1.json"],
        output_dir=work / "base_kg",
    )
    base_node_ids = [n["node_id"] for n in base_kg["nodes"]]
    assert_true(len(base_node_ids) == 9, f"Expected 9 base nodes, got {len(base_node_ids)}")

    # 4. Incremental update with Paper 2
    upd_kg = build_or_update_graph(
        corpus_index_path=work / "corpus_index.json",
        extraction_paths=[SKILL_ROOT / "examples" / "sample_extraction_paper2.json"],
        output_dir=work / "updated_kg",
        base_graph_path=work / "base_kg" / "knowledge_graph.json",
    )
    upd_node_ids = {n["node_id"] for n in upd_kg["nodes"]}
    for bid in base_node_ids:
        assert_true(bid in upd_node_ids, f"Base node_id {bid} was not preserved in incremental update!")

    # Verify homonyms separated
    mec_nodes = [n for n in upd_kg["nodes"] if "MEC" in n.get("aliases", [])]
    assert_true(len(mec_nodes) == 2, f"Expected 2 distinct MEC homonym nodes, got {len(mec_nodes)}")

    # Verify study_instance isolation
    inst_nodes = [n for n in upd_kg["nodes"] if n["entity_scope"] == "study_instance"]
    assert_true(len(inst_nodes) == 4, f"Expected 4 paper-scoped study_instance nodes, got {len(inst_nodes)}")
    for inode in inst_nodes:
        assert_true(len(inode["source_ids"]) == 1, f"study_instance {inode['node_id']} merged across papers!")

    # Verify polarity conflict auto-detected
    conflict_types = {c["conflict_type"] for c in upd_kg["conflicts"]}
    assert_true("polarity_contradiction" in conflict_types, f"Expected polarity_contradiction, got {conflict_types}")

    # Verify GraphML parses as valid XML
    ET.parse(work / "updated_kg" / "graph.graphml")
    assert_true((work / "updated_kg" / "graph.mmd").read_text(encoding="utf-8").startswith("flowchart LR"), "Invalid Mermaid export")

    # 5. Execute 5 queries
    qres = run_queries(
        graph_path=work / "updated_kg" / "knowledge_graph.json",
        queries_path=SKILL_ROOT / "examples" / "sample_queries.json",
        output_path=work / "query_results.json",
    )
    assert_true(qres["query_count"] == 5, "Expected 5 executed queries")
    q_by_id = {q["query_id"]: q for q in qres["queries"]}
    assert_true(q_by_id["Q1"]["status"] == "answered", "Q1 should be answered")
    assert_true(q_by_id["Q3"]["status"] == "answered" and len(q_by_id["Q3"]["result_subgraph"]["edges"]) == 2, "Q3 should find 2 indirect/speculative edges")
    assert_true(q_by_id["Q5"]["status"] == "undetermined", f"Q5 should be undetermined, got {q_by_id['Q5']['status']}")

    # 6. Export & validate
    final_res = export_final_result(
        corpus_index_path=work / "corpus_index.json",
        graph_path=work / "updated_kg" / "knowledge_graph.json",
        queries_path=work / "query_results.json",
        output_dir=out,
        case_json_path=corpus_dir / "case.json",
        base_graph_path=work / "base_kg" / "knowledge_graph.json",
    )
    assert_true(final_res["status"] == "success", f"Expected final status success, got {final_res['status']}")
    assert_true(final_res["validation_report"]["passed"], f"Validation failed: {final_res['validation_report']}")
    assert_true("summary" in final_res, "Dynamic output_contract key 'summary' missing")
    return {
        "nodes": upd_kg["stats"]["node_count"],
        "edges": upd_kg["stats"]["edge_count"],
        "cross_paper_nodes": upd_kg["stats"]["cross_paper_verified_nodes"],
        "study_instances": upd_kg["stats"]["study_instance_nodes"],
        "conflicts": upd_kg["stats"]["conflict_count"],
        "queries": qres["query_count"],
        "validator_checks_passed": final_res["validation_report"]["total_checks"],
    }


def test_2_hallucination_and_pdf_page_rejection(tmp: Path) -> None:
    work = tmp / "t2_work"
    corpus_dir = SKILL_ROOT / "examples" / "sample_corpus"
    ingest_corpus(corpus_dir, work)

    bad_ext = {
        "entities": [
            {
                "temp_id": "hallucinated",
                "canonical_name": "Graphene Aerogel",
                "entity_type": "Material",
                "entity_scope": "canonical_concept",
                "evidence": [
                    {
                        "source_id": "paper_1_hcell",
                        "paragraph_id": "p1-abs-1",
                        "quote": "Graphene aerogel achieved 99.9% selectivity",
                        "attribution": "author_direct_finding",
                    }
                ],
            },
            {
                "temp_id": "fake_pdf",
                "canonical_name": "Oxide-Derived Copper",
                "entity_type": "Material",
                "entity_scope": "canonical_concept",
                "evidence": [
                    {
                        "source_id": "paper_1_hcell",
                        "paragraph_id": "p1-abs-1",
                        "locator_type": "pdf_page",
                        "quote": "oxide-derived copper (OD-Cu)",
                        "attribution": "author_direct_finding",
                    }
                ],
            },
            {
                "temp_id": "valid_ent",
                "canonical_name": "Carbon Dioxide Reduction Reaction",
                "entity_type": "Task",
                "entity_scope": "canonical_concept",
                "evidence": [
                    {
                        "source_id": "paper_1_hcell",
                        "paragraph_id": "p1-abs-1",
                        "quote": "carbon dioxide reduction reaction (CO2RR)",
                        "attribution": "author_direct_finding",
                    }
                ],
            },
        ],
        "relations": [],
    }
    ext_path = work / "bad_ext.json"
    write_json(ext_path, bad_ext)
    kg = build_or_update_graph(work / "corpus_index.json", [ext_path], work / "kg")
    assert_true(kg["stats"]["node_count"] == 1, f"Only 1 valid entity should survive, got {kg['stats']['node_count']}")
    assert_true(kg["stats"]["rejected_ungrounded_count"] == 2, f"Expected 2 rejected items, got {kg['stats']['rejected_ungrounded_count']}")


def test_3_validator_catches_tampered_result(tmp: Path) -> None:
    work = tmp / "t3_work"
    corpus_dir = SKILL_ROOT / "examples" / "sample_corpus"
    corpus = ingest_corpus(corpus_dir, work)

    tampered = {
        "case_id": "tampered-case",
        "status": "success",
        "status_reason": "tampered",
        "sources": [
            {"source_id": "paper_1_hcell", "doi": "10.9999/demo.co2rr.2025.001", "title": "Same Title", "locator_system": "jats_paragraph_id", "pdf_page_available": False},
            {"source_id": "paper_2_flowcell", "doi": "10.9999/demo.co2rr.2025.001", "title": "Same Title", "locator_system": "jats_paragraph_id", "pdf_page_available": False},
        ],
        "knowledge_graph": {
            "nodes": [
                {
                    "node_id": "n1",
                    "canonical_name": "Fake Node",
                    "entity_type": "Material",
                    "entity_scope": "study_instance",
                    "study_source_id": "paper_1_hcell",
                    "aliases": ["Fake Node"],
                    "source_ids": ["paper_1_hcell", "paper_2_flowcell"],
                    "cross_paper_verified": True,
                    "evidence": [
                        {
                            "source_id": "paper_1_hcell",
                            "paragraph_id": "page 1",
                            "locator_type": "pdf_page",
                            "quote": "fabricated quote not in paper",
                            "attribution": "author_direct_finding",
                            "evidence_verified": False,
                        }
                    ],
                }
            ],
            "edges": [
                {
                    "edge_id": "e1",
                    "subject_id": "n1",
                    "relation_type": "achieves_value",
                    "object_id": "n1",
                    "directed": True,
                    "conditions": [],
                    "attribution": "cited_prior_work",
                    "evidence_strength": "direct_quantitative",
                    "source_ids": ["paper_1_hcell"],
                    "evidence": [
                        {
                            "source_id": "paper_1_hcell",
                            "paragraph_id": "p1-abs-1",
                            "locator_type": "jats_paragraph_id",
                            "quote": "nonexistent edge quote",
                            "attribution": "cited_prior_work",
                            "evidence_verified": False,
                        }
                    ],
                }
            ],
            "alignment_decisions": {"merged": [], "not_merged": []},
            "conflicts": [],
            "unreported_or_unverifiable": [],
        },
        "queries": [],
        "uncertainty": [],
        "change_records": [],
    }
    tpath = work / "tampered_result.json"
    write_json(tpath, tampered)
    rep = validate_deliverable(tpath, work / "corpus_index.json", case_json_path=corpus_dir / "case.json")
    assert_true(not rep["passed"], "Tampered result MUST fail validation")
    failed_checks = {c["check"] for c in rep["checks"] if not c["passed"]}
    expected_failures = {
        "quote_grounding_100pct",
        "no_fabricated_pdf_pages",
        "no_root_metadata_leakage",
        "study_instance_isolation",
        "cited_vs_direct_consistency",
        "query_coverage_and_traceability",
        "case_output_contract_compliance",
    }
    assert_true(expected_failures.issubset(failed_checks), f"Missing expected validator catches: {expected_failures - failed_checks}")


def test_4_cited_prior_work_downgrade(tmp: Path) -> None:
    work = tmp / "t4_work"
    corpus_dir = SKILL_ROOT / "examples" / "sample_corpus"
    ingest_corpus(corpus_dir, work)
    ext = {
        "entities": [
            {
                "temp_id": "a",
                "canonical_name": "Bare Polycrystalline Cu Foil",
                "entity_type": "Material",
                "entity_scope": "canonical_concept",
                "evidence": [{"source_id": "paper_1_hcell", "paragraph_id": "p1-intro-1", "quote": "bare polycrystalline Cu foil", "attribution": "cited_prior_work"}],
            },
            {
                "temp_id": "b",
                "canonical_name": "C2H4 Faradaic Efficiency",
                "entity_type": "Metric",
                "entity_scope": "canonical_concept",
                "evidence": [{"source_id": "paper_1_hcell", "paragraph_id": "p1-intro-1", "quote": "41.2% FE toward C2H4", "attribution": "cited_prior_work"}],
            },
        ],
        "relations": [
            {
                "subject_id": "a",
                "relation_type": "achieves_value",
                "object_id": "b",
                "quantitative_value": "41.2%",
                "attribution": "cited_prior_work",
                "evidence_strength": "direct_quantitative",
                "evidence": [{"source_id": "paper_1_hcell", "paragraph_id": "p1-intro-1", "quote": "bare polycrystalline Cu foil yielded only 41.2% FE toward C2H4", "attribution": "cited_prior_work"}],
            }
        ],
    }
    write_json(work / "ext.json", ext)
    kg = build_or_update_graph(work / "corpus_index.json", [work / "ext.json"], work / "kg")
    assert_true(kg["edges"][0]["evidence_strength"] == "cited_indirect", "Cited prior work edge must be downgraded to cited_indirect")


def test_5_empty_and_malformed_inputs(tmp: Path) -> None:
    # Empty directory
    empty_in = tmp / "empty_in"
    empty_in.mkdir(parents=True)
    res_empty = ingest_corpus(empty_in, tmp / "empty_work")
    assert_true(res_empty["status"] == "failed", f"Expected failed on empty dir, got {res_empty['status']}")
    assert_true(len(res_empty["manual_takeover_points"]) >= 1, "Expected manual takeover guidance on empty dir")

    # Partial failure: valid primary + corrupted secondary JSON
    partial_in = tmp / "partial_in"
    partial_in.mkdir(parents=True)
    shutil.copyfile(SKILL_ROOT / "examples" / "sample_corpus" / "primary-material.json", partial_in / "primary-material.json")
    (partial_in / "secondary-material.json").write_text("{broken json!!!", encoding="utf-8")
    res_partial = ingest_corpus(partial_in, tmp / "partial_work")
    assert_true(res_partial["status"] == "partial", f"Expected partial status on malformed secondary, got {res_partial['status']}")
    assert_true(res_partial["distinct_source_count"] == 1, "Expected valid primary source to still be preserved")


def test_6_offline_ablation_comparison(tmp: Path) -> Dict[str, Any]:
    """Controlled offline comparison on 7 failure traps (Naive Unguarded vs LitKG-Trace)."""
    work = tmp / "t6_work"
    corpus_dir = SKILL_ROOT / "examples" / "sample_corpus"
    corpus = ingest_corpus(corpus_dir, work)

    # Simulated naive unguarded baseline output on the exact same corpus (typical baseline failure modes)
    naive_result = {
        "case_id": corpus["case_id"],
        "status": "success",
        "status_reason": "naive extraction",
        "sources": [
            {"source_id": "paper_1_hcell", "doi": "10.9999/demo.co2rr.2025.001", "title": "Paper 1", "locator_system": "pdf_page", "pdf_page_available": False},
            {"source_id": "paper_1_md_dup", "doi": "10.9999/demo.co2rr.2025.001", "title": "Paper 1", "locator_system": "markdown_section_line", "pdf_page_available": False},
            {"source_id": "paper_2_flowcell", "doi": "10.9999/demo.co2rr.2025.001", "title": "Paper 1", "locator_system": "pdf_page", "pdf_page_available": False},
        ],
        "knowledge_graph": {
            "nodes": [
                {
                    "node_id": "mec_merged",
                    "canonical_name": "MEC",
                    "entity_type": "Method",
                    "entity_scope": "canonical_concept",
                    "aliases": ["MEC", "Microbial Electrolysis Cell", "Membrane Electrode Cell"],
                    "source_ids": ["paper_1_hcell", "paper_2_flowcell"],
                    "cross_paper_verified": True,
                    "evidence": [
                        {
                            "source_id": "paper_1_hcell",
                            "paragraph_id": "page 1",
                            "locator_type": "pdf_page",
                            "quote": "MEC reactor achieved high efficiency",
                            "attribution": "author_direct_finding",
                            "evidence_verified": False,
                        }
                    ],
                }
            ],
            "edges": [
                {
                    "edge_id": "naive_e1",
                    "subject_id": "mec_merged",
                    "relation_type": "achieves_value",
                    "object_id": "mec_merged",
                    "directed": True,
                    "conditions": [],
                    "attribution": "cited_prior_work",
                    "evidence_strength": "direct_quantitative",
                    "source_ids": ["paper_1_hcell"],
                    "evidence": [
                        {
                            "source_id": "paper_1_hcell",
                            "paragraph_id": "p1-intro-1",
                            "locator_type": "jats_paragraph_id",
                            "quote": "bare Cu foil achieves 41.2% ethylene",
                            "attribution": "cited_prior_work",
                            "evidence_verified": False,
                        }
                    ],
                }
            ],
            "alignment_decisions": {"merged": [], "not_merged": []},
            "conflicts": [],
            "unreported_or_unverifiable": [],
        },
        "queries": [{"query_id": "Q1", "query_type": "entity_neighborhood", "question": "q", "status": "answered", "answer_summary": "x", "result_subgraph": {}, "supporting_evidence": [], "undetermined_or_missing": []}],
        "uncertainty": [],
        "change_records": [],
    }
    write_json(work / "naive_result.json", naive_result)
    naive_val = validate_deliverable(work / "naive_result.json", work / "corpus_index.json", case_json_path=corpus_dir / "case.json")

    # LitKG-Trace pipeline output on the exact same corpus
    base_kg = build_or_update_graph(work / "corpus_index.json", [SKILL_ROOT / "examples" / "sample_extraction_paper1.json"], work / "base")
    upd_kg = build_or_update_graph(
        work / "corpus_index.json",
        [SKILL_ROOT / "examples" / "sample_extraction_paper2.json"],
        work / "upd",
        base_graph_path=work / "base" / "knowledge_graph.json",
    )
    run_queries(work / "upd" / "knowledge_graph.json", work / "q.json", SKILL_ROOT / "examples" / "sample_queries.json")
    skill_res = export_final_result(
        work / "corpus_index.json",
        work / "upd" / "knowledge_graph.json",
        work / "q.json",
        work / "out",
        case_json_path=corpus_dir / "case.json",
        base_graph_path=work / "base" / "knowledge_graph.json",
    )
    skill_val = skill_res["validation_report"]

    assert_true(not naive_val["passed"] and naive_val["error_count"] >= 5, "Naive baseline should fail >=5 hard checks")
    assert_true(skill_val["passed"] and skill_val["error_count"] == 0, "LitKG-Trace should pass all checks with 0 errors")

    return {
        "naive_passed_checks": f"{naive_val['total_checks'] - naive_val['error_count']}/{naive_val['total_checks']}",
        "naive_errors": naive_val["error_count"],
        "skill_passed_checks": f"{skill_val['total_checks'] - skill_val['error_count']}/{skill_val['total_checks']}",
        "skill_errors": skill_val["error_count"],
    }


def test_7_package_hygiene() -> Dict[str, Any]:
    allowed_exts = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg"}
    banned_exts = {".xml", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".docx", ".pptx", ".xlsx", ".zip", ".tar", ".gz", ".pyc", ".pyo", ".exe", ".dll", ".so"}
    secret_patterns = [
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"BEGIN\s+PRIVATE\s+KEY"),
    ]
    files: List[Path] = []
    total_bytes = 0
    for p in sorted(SKILL_ROOT.rglob("*")):
        assert_true(not p.is_symlink(), f"Symlink forbidden: {p}")
        assert_true("__pycache__" not in p.parts, f"__pycache__ forbidden: {p}")
        if p.is_file():
            files.append(p)
            ext = p.suffix.lower()
            assert_true(ext in allowed_exts, f"Disallowed Harbor extension: {p}")
            assert_true(ext not in banned_exts, f"Binary/forbidden extension: {p}")
            size = p.stat().st_size
            assert_true(size < 500 * 1024, f"File exceeds 500KB: {p} ({size} bytes)")
            total_bytes += size
            # Verify valid UTF-8 text
            text = p.read_text(encoding="utf-8")
            for pat in secret_patterns:
                assert_true(not pat.search(text), f"Potential secret pattern found in {p}")

    assert_true(len(files) <= 45, f"File count {len(files)} exceeds limit 45")
    assert_true(total_bytes < 1800 * 1024, f"Total package size {total_bytes} bytes exceeds 1.8 MB")
    return {"file_count": len(files), "total_bytes": total_bytes}


def test_8_runtime_xml_and_txt_xml_ingestion(tmp: Path) -> Dict[str, Any]:
    """Verify real .xml files (as mounted at /input/*.xml) and XML-in-.txt files both ingest cleanly."""
    sample_xml_text = (SKILL_ROOT / "examples" / "sample_corpus" / "secondary-publisher.jats.txt").read_text(encoding="utf-8")

    # Case A: Real .xml file in temp directory
    xml_in = tmp / "t8_real_xml"
    xml_in.mkdir(parents=True)
    (xml_in / "secondary-publisher.xml").write_text(sample_xml_text, encoding="utf-8")
    res_xml = ingest_corpus(xml_in, tmp / "t8_real_xml_work")
    assert_true(res_xml["status"] == "success", f"Expected .xml ingest success, got {res_xml['status']}")
    assert_true(res_xml["distinct_source_count"] == 1, "Expected 1 source from standalone .xml")
    assert_true(len(res_xml["formula_cross_checks"]) >= 3, "Expected >=3 formula cross-checks from real .xml")
    assert_true(res_xml["sources"][0]["doi"] == "10.9999/demo.co2rr.2025.002", "Expected DOI from real .xml")
    assert_true(res_xml["sources"][0]["locator_system"] == "jats_paragraph_id", "Expected jats_paragraph_id locator")

    # Case B: .txt file starting with <?xml / <article
    txt_xml_in = tmp / "t8_txt_xml"
    txt_xml_in.mkdir(parents=True)
    (txt_xml_in / "article_xml.txt").write_text(sample_xml_text, encoding="utf-8")
    res_txt = ingest_corpus(txt_xml_in, tmp / "t8_txt_xml_work")
    assert_true(res_txt["status"] == "success", f"Expected XML-in-.txt ingest success, got {res_txt['status']}")
    assert_true(len(res_txt["formula_cross_checks"]) >= 3, "Expected >=3 formula cross-checks from XML-in-.txt")

    return {
        "real_xml_paragraphs": res_xml["total_paragraph_count"],
        "real_xml_formulas": len(res_xml["formula_cross_checks"]),
        "txt_xml_formulas": len(res_txt["formula_cross_checks"]),
    }


def main() -> int:
    summary: Dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="litkg_test_") as td:
        tmp = Path(td)
        summary["test_1_e2e_incremental"] = test_1_end_to_end_and_incremental(tmp)
        test_2_hallucination_and_pdf_page_rejection(tmp)
        summary["test_2_hallucination_and_pdf_rejection"] = "PASS"
        test_3_validator_catches_tampered_result(tmp)
        summary["test_3_validator_catches_tampered_result"] = "PASS"
        test_4_cited_prior_work_downgrade(tmp)
        summary["test_4_cited_prior_work_downgrade"] = "PASS"
        test_5_empty_and_malformed_inputs(tmp)
        summary["test_5_empty_and_malformed_inputs"] = "PASS"
        summary["test_6_offline_ablation"] = test_6_offline_ablation_comparison(tmp)
        summary["test_8_runtime_xml_and_txt_xml"] = test_8_runtime_xml_and_txt_xml_ingestion(tmp)
    summary["test_7_package_hygiene"] = test_7_package_hygiene()
    print(json.dumps({"all_tests_passed": True, "summary": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
