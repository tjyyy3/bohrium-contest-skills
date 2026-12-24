#!/usr/bin/env python3
"""Self tests and adversarial tests for challenge-5c918ff0 (multi-database search & merge)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "search_merge.py"
sys.path.insert(0, str(ROOT))
import validate_output  # noqa: E402


def write(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def run_tool(case, out, cmd="run"):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(TOOL), cmd, "--case", str(case), "--out", str(out)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise AssertionError(f"tool {cmd} failed: {proc.stdout}\n{proc.stderr}")
    if cmd == "run":
        rep = validate_output.validate(out, case_path=case)
        if not rep["valid"]:
            raise AssertionError(f"validation failed: {rep}")
        return json.loads((Path(out) / "result.json").read_text(encoding="utf-8"))
    return json.loads((Path(out) / "query_plan.json").read_text(encoding="utf-8"))


def test_example(tmp):
    case = {
        "case_id": "merge-ex",
        "question": "cold plasma and membrane permeability",
        "field_priority": ["doi", "title", "authors", "year", "journal", "type", "abstract"],
        "source_priority": ["crossref", "arxiv", "pubmed"],
        "sources": [
            {"db": "crossref", "query": "query.bibliographic=cold plasma permeability", "status": "ok", "records": [
                {"id": "cr1", "title": "Cold Plasma Increases Membrane Permeability in Cells",
                 "authors": ["Smith, J.", "Lee, K."], "year": 2021, "journal": "PLOS ONE",
                 "doi": "https://doi.org/10.1000/ABC", "type": "journal-article"},
                {"id": "cr2", "title": "Another paper about plasma", "authors": ["Doe, A."], "year": 2019,
                 "doi": "10.1000/zzz"},
            ]},
            {"db": "arxiv", "query": 'ti:"cold plasma" AND abs:"membrane"', "status": "ok", "records": [
                {"id": "ar1", "title": "Cold plasma increases membrane permeability in cells",
                 "authors": ["J. Smith", "K. Lee"], "year": 2020, "doi": "10.1000/abc", "type": "preprint"},
                {"id": "ar2", "title": "Cold plasma increases membrane permeability in cells (expanded)",
                 "authors": ["J. Smith"], "year": 2021, "type": "preprint"},
            ]},
            {"db": "pubmed", "query": '("plasma"[tiab]) AND ("permeability"[tiab])', "status": "rate_limited", "records": []},
        ],
    }
    cpath = Path(tmp) / "case.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    assert res["status"] == "partial", res["status"]
    stats = res["result"]["stats"]
    assert stats["records_total"] == 4, stats
    assert stats["unique_records"] == 2, stats
    assert stats["merged_groups"] == 1, stats
    assert stats["gaps"] == 1
    assert stats["single_source_records"] == 1, stats
    recs = {r["id"]: r for r in res["result"]["records"]}
    merged = recs["cr1"]
    assert len(merged["merged_from"]) == 3, merged["merged_from"]
    assert {m["db"] for m in merged["merged_from"]} == {"crossref", "arxiv"}
    assert merged["provenance"]["doi"]["db"] == "crossref"
    assert merged["provenance"]["doi"]["source_field"] == "doi"
    assert any(c["field"] == "year" for c in merged["conflicts"])
    assert any(c["field"] == "type" for c in merged["conflicts"])
    assert merged["dedupe_evidence"]
    assert res["result"]["gaps"][0]["db"] == "pubmed"
    assert any(u.get("kind") == "coverage_gap" for u in res["uncertainties"])
    assert (Path(tmp) / "out" / "merged.json").is_file()
    return "canonical multi-db dedupe (1 group of 3, 1 single-source), provenance, conflicts, rate_limited gap"


def test_raw_api_formats_and_ref_graph(tmp):
    """Test real Crossref, EuropePMC, OpenAlex, arXiv payloads, reference graph, retraction, and per-field priority."""
    case = {
        "case_id": "raw-apis",
        "question": "CRISPR off-target cleavage quantification",
        "target_databases": ["crossref", "europepmc", "openalex", "arxiv"],
        "source_priority": ["crossref", "europepmc", "openalex", "arxiv"],
        "field_priority": {
            "abstract": ["europepmc", "openalex", "arxiv", "crossref"],
            "doi": ["crossref", "europepmc", "openalex"],
            "title": ["crossref", "europepmc", "openalex", "arxiv"],
            "authors": ["crossref", "europepmc", "openalex", "arxiv"],
            "year": ["crossref", "europepmc", "openalex", "arxiv"],
            "journal": ["europepmc", "crossref", "openalex"],
        },
        "sources": [
            {
                "db": "crossref",
                "query": "query.bibliographic=CRISPR off-target cleavage",
                "message": {
                    "total-results": 2,
                    "items": [
                        {
                            "DOI": "10.1038/s41587-022-0001-1",
                            "title": ["<i>In vivo</i> quantification of CRISPR off-target cleavage"],
                            "author": [{"given": "Alice", "family": "Zhang"}, {"given": "Bob", "family": "Miller"}],
                            "issued": {"date-parts": [[2022, 6, 15]]},
                            "container-title": ["Nature Biotechnology"],
                            "type": "journal-article",
                            "URL": "https://dx.doi.org/10.1038/s41587-022-0001-1",
                            "reference": [
                                {"DOI": "10.1016/j.cell.2020.01.001", "article-title": "Foundational Cas9 specificity"},
                                {"DOI": "10.1101/2021.05.01.0002", "article-title": "External cited preprint"},
                            ],
                        },
                        {
                            "DOI": "10.1000/ret-2021",
                            "title": ["Retracted: Unverified Cas9 editing claim"],
                            "author": [{"given": "Eve", "family": "Chen"}],
                            "published-print": {"date-parts": [[2021]]},
                            "container-title": ["Demo Journal"],
                            "update-to": [{"type": "retraction", "DOI": "10.1000/ret-notice"}],
                        },
                    ],
                },
            },
            {
                "db": "europepmc",
                "query": 'TITLE:"CRISPR off-target cleavage"',
                "hitCount": 2,
                "resultList": {
                    "result": [
                        {
                            "id": "35700001",
                            "pmid": "35700001",
                            "pmcid": "PMC9100001",
                            "doi": "https://doi.org/10.1038/s41587-022-0001-1",
                            "title": "In vivo quantification of CRISPR off-target cleavage",
                            "authorString": "Zhang A, Miller B",
                            "pubYear": "2022",
                            "journalTitle": "Nature Biotechnology",
                            "abstractText": "We quantify off-target cleavage in primary tissue.",
                            "pubType": "Journal Article",
                        },
                        {
                            "id": "33100002",
                            "pmid": "33100002",
                            "doi": "10.1016/j.cell.2020.01.001",
                            "title": "Foundational Cas9 specificity",
                            "authorList": {"author": [{"fullName": "Carol Wu"}]},
                            "pubYear": "2020",
                            "journalInfo": {"journal": {"title": "Cell"}},
                            "abstractText": "Foundational specificity analysis.",
                        },
                    ]
                },
            },
            {
                "db": "openalex",
                "query": "default.search:CRISPR off-target cleavage",
                "meta": {"count": 1},
                "results": [
                    {
                        "id": "https://openalex.org/W4200000001",
                        "doi": "https://doi.org/10.1038/s41587-022-0001-1",
                        "display_name": "In vivo quantification of CRISPR off-target cleavage",
                        "publication_year": 2022,
                        "authorships": [{"author": {"display_name": "Alice Zhang"}}, {"author": {"display_name": "Bob Miller"}}],
                        "primary_location": {"source": {"display_name": "Nature Biotechnology"}},
                        "abstract_inverted_index": {"CRISPR": [0], "cleavage": [1], "study": [2]},
                        "referenced_works": ["https://openalex.org/W3000000002"],
                    }
                ],
            },
            {
                "db": "arxiv",
                "query": 'ti:"CRISPR off-target"',
                "entries": [
                    {
                        "id": "http://arxiv.org/abs/2205.12345v2",
                        "title": "In vivo quantification of CRISPR off-target cleavage",
                        "authors": ["Alice Zhang", "Bob Miller"],
                        "published": "2022-05-24T00:00:00Z",
                        "summary": "Preprint version of CRISPR off-target quantification.",
                    }
                ],
            },
        ],
    }
    cpath = Path(tmp) / "case_raw.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    inner = res["result"]
    assert inner["stats"]["records_total"] == 6, inner["stats"]
    assert inner["stats"]["unique_records"] == 3, inner["stats"]
    assert inner["stats"]["retracted_records"] == 1, inner["retractions"]
    by_doi = {r["fields"]["doi"]: r for r in inner["records"]}
    main_rec = by_doi["10.1038/s41587-022-0001-1"]
    assert len(main_rec["merged_from"]) == 4, main_rec["merged_from"]
    assert main_rec["fields"]["identifiers"]["pmid"] == "35700001"
    assert main_rec["fields"]["identifiers"]["pmcid"] == "pmc9100001"
    assert main_rec["fields"]["identifiers"]["arxiv"] == "2205.12345"
    assert main_rec["fields"]["identifiers"]["openalex"] == "w4200000001"
    # Per-field priority picks europepmc abstract over openalex/arxiv
    assert main_rec["provenance"]["abstract"]["db"] == "europepmc"
    assert main_rec["provenance"]["identifiers"]["by_key"]["arxiv"]["db"] == "arxiv"
    # Reference graph connects main paper -> foundational Cell paper
    rg = inner["reference_graph"]
    assert len(rg["internal_edges"]) == 1, rg
    assert rg["snowball_candidates"], rg
    return "raw Crossref/EuropePMC/OpenAlex/arXiv merged 4->1, per-field priority, ref graph & retraction"


def test_query_audit_pagination_and_cjk_guards(tmp):
    """Test query syntax audit, pagination truncation, CJK fuzzy dedupe, short-title & surname guards."""
    case = {
        "case_id": "audit-cjk-guard",
        "question": "低温等离子体细胞膜通透性",
        "target_databases": ["crossref", "pubmed", "scopus"],
        "fuzzy_threshold": 0.88,
        "sources": [
            {
                "db": "crossref",
                "query": '("cold plasma"[tiab]) AND ("membrane"[tiab])',
                "total": 120,
                "pagination": {"has_more": True, "next_cursor": "cur-2"},
                "records": [
                    {"id": "cn1", "title": "低温等离子体对细胞膜通透性的影响", "authors": "张三; 李四", "year": "12/05/2022"},
                    {"id": "ed1", "title": "Editorial", "authors": ["David Kim"], "year": 2022},
                    {"id": "dk1", "title": "Plasma dynamics in lipid bilayers", "authors": ["David Kim"], "year": "May 2022"},
                    {"id": "enc1", "title": "Broken encoding\ufffd title", "authors": ["X. Wang"], "year": 2020},
                ],
            },
            {
                "db": "pubmed",
                "query": '("cold plasma"[tiab]) AND ("membrane"[tiab])',
                "records": [
                    {"id": "cn2", "title": "低温等离子体对细胞膜通透性的影响研究", "authors": ["张三"], "year": 2022},
                    {"id": "ed2", "title": "Editorial", "authors": ["David Kim"], "year": 2022},
                    {"id": "ds1", "title": "Plasma dynamics in lipid bilayers", "authors": ["David Smith"], "year": 2022},
                ],
            },
        ],
    }
    cpath = Path(tmp) / "case_audit.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    inner = res["result"]
    qa_kinds = {q["kind"] for q in inner["query_audit"]}
    assert "syntax_mismatch" in qa_kinds, inner["query_audit"]
    assert "verbatim_cross_db_query" in qa_kinds, inner["query_audit"]
    assert "pagination_truncated" in qa_kinds, inner["query_audit"]
    assert "missing_target_database" in qa_kinds, inner["query_audit"]
    # CJK title + suffix study should merge (1 group of 2)
    cn_merged = [r for r in inner["records"] if "低温等离子体" in (r["fields"]["title"] or "")]
    assert len(cn_merged) == 1 and len(cn_merged[0]["merged_from"]) == 2, cn_merged
    # "Editorial" must NOT auto-merge; "David Kim" vs "David Smith" must NOT auto-merge
    eds = [r for r in inner["records"] if r["fields"]["title"] == "Editorial"]
    assert len(eds) == 2, eds
    pds = [r for r in inner["records"] if r["fields"]["title"] == "Plasma dynamics in lipid bilayers"]
    assert len(pds) == 2, pds
    assert any(a["reason"] == "short_or_generic_title_guard" for a in inner["arbitration_queue"]), inner["arbitration_queue"]
    assert any(a["reason"] == "author_mismatch" for a in inner["arbitration_queue"]), inner["arbitration_queue"]
    assert any(u.get("kind") == "encoding_anomaly" for u in res["uncertainties"])
    return "syntax/copy-paste/pagination/missing-DB audit, CJK bigram merge, short-title & surname guards, encoding check"


def test_external_files_incremental_and_contract(tmp):
    """Test external response file loading, incremental import state, JSON-schema output_contract & unbound fields."""
    ext_cr = {
        "status": "ok",
        "message": {
            "items": [
                {"DOI": "10.1000/inc1", "title": ["Incremental Paper One"], "author": [{"family": "Liu", "given": "Wei"}], "issued": {"date-parts": [[2023]]}},
                {"DOI": "10.1000/inc2", "title": ["Incremental Paper Two"], "author": [{"family": "Chen", "given": "Bo"}], "issued": {"date-parts": [[2024]]}},
            ]
        },
    }
    write(Path(tmp) / "crossref_resp.json", ext_cr)
    case = {
        "case_id": "inc-contract",
        "question": "incremental import",
        "incremental_state": {"checkpoint": "batch-2026-10", "known_dois": ["10.1000/inc1"]},
        "output_contract": {
            "type": "object",
            "required": ["records", "incremental_state", "coverage_analysis", "unmapped_custom_metric"],
            "properties": {
                "records": {"type": "array"},
                "incremental_state": {"type": "object"},
                "coverage_analysis": {"type": "object"},
                "unmapped_custom_metric": {"type": "number"},
            },
        },
        "sources": [
            {"db": "crossref", "query": "query.bibliographic=incremental", "file": "crossref_resp.json"},
        ],
    }
    cpath = Path(tmp) / "case_ext.json"
    write(cpath, case)
    res = run_tool(cpath, Path(tmp) / "out")
    assert res["status"] == "partial", res["status"]
    assert res["unmapped_custom_metric"] is None
    assert any(u.get("kind") == "output_contract_field_unbound" and u.get("field") == "unmapped_custom_metric" for u in res["uncertainties"])
    inc = res["incremental_state"]
    assert inc["new_count"] == 1 and inc["unchanged_count"] == 1, inc
    assert "type" not in res and "properties" not in res
    return "external file load, incremental diff (1 new, 1 unchanged), JSON-Schema output_contract + honest unbound null"


def test_all_failed_and_plan_cmd(tmp):
    """Test all-failed insufficient_evidence + malformed handling + plan subcommand."""
    case = {
        "case_id": "merge-fail",
        "question": "plasma membrane electroporation",
        "keywords": ["plasma", "electroporation"],
        "year_from": 2020,
        "year_to": 2025,
        "target_databases": ["crossref", "pubmed", "europepmc", "arxiv"],
        "sources": [
            {"db": "crossref", "query": "q", "status": "timeout", "records": []},
            {"db": "arxiv", "query": "q", "status": "error", "records": [{"id": "x", "title": "t"}]},
            {"db": "pubmed", "query": "q", "status": "ok", "records": ["bad-non-object"]},
        ],
    }
    cpath = Path(tmp) / "case_fail.json"
    write(cpath, case)
    plan_res = run_tool(cpath, Path(tmp) / "plan_out", cmd="plan")
    assert len(plan_res["query_plan"]) == 4
    by_db = {p["canonical_db"]: p["adapted_query"] for p in plan_res["query_plan"]}
    assert "[tiab]" in by_db["pubmed"] and "PUB_YEAR:" in by_db["europepmc"] and "ti:" in by_db["arxiv"]

    res = run_tool(cpath, Path(tmp) / "out", cmd="run")
    assert res["status"] == "insufficient_evidence", res["status"]
    assert res["result"]["records"] == []
    assert any(e["code"] == "record_not_object" for e in res["errors"])
    assert len(res["result"]["gaps"]) == 3, res["result"]["gaps"]
    return "plan subcommand generated syntax-adapted queries for 4 DBs; all-failed run returned insufficient_evidence with 0 fabricated records"


def main():
    tests = [
        ("example", test_example),
        ("raw_api_formats_and_ref_graph", test_raw_api_formats_and_ref_graph),
        ("query_audit_pagination_and_cjk_guards", test_query_audit_pagination_and_cjk_guards),
        ("external_files_incremental_and_contract", test_external_files_incremental_and_contract),
        ("all_failed_and_plan_cmd", test_all_failed_and_plan_cmd),
    ]
    passed, failures = 0, []
    with tempfile.TemporaryDirectory(prefix="mergetest-") as tmp:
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
