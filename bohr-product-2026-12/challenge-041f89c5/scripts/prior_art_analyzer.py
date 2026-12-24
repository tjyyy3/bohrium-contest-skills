#!/usr/bin/env python3
"""Prior-art overlap, comparison matrix, 5D novelty decomposition, and conflict analyzer."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    CORPUS_LIST_KEYS,
    as_list,
    as_text,
    extract_year,
    load_records_from_file,
    read_json_file,
    shared_terms,
    similarity_score,
    strip_xml_tags,
    write_json_file,
)

VALID_INNOVATION_TYPES = {
    "method_innovation",
    "data_innovation",
    "domain_or_scenario_transfer",
    "conclusion_revision",
    "engineering_integration",
    "theory_innovation",
    "unspecified",
}

CONFLICT_HINTS = (
    "negative result",
    "fails to",
    "failed to",
    "no significant improvement",
    "contradicts",
    "worse than",
    "underperforms",
    "refutes",
    "counterexample",
    "does not improve",
    "null result",
    "反例",
    "未显著优于",
    "失效",
    "相反结论",
    "冲突",
)

THEORY_HINTS = (
    "theorem", "proof", "bound", "convergence", "theoretical", "asymptotic",
    "guarantee", "minimax", "identifiability", "mechanistic", "derivation",
    "finite-sample", "generalization bound", "理论", "定理", "证明", "收敛界", "机理",
)

SUPPORTED_SOURCE_SUFFIXES = {
    ".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".bib", ".md", ".txt", ".pdf",
}


def _select_proposal_root(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Locate the proposal object inside diverse unseen case.json layouts."""
    for key in (
        "proposal",
        "topic_proposal",
        "research_proposal",
        "scenario",
        "idea",
        "project",
        "hypothesis_spec",
        "study",
        "input",
        "problem",
        "task",
    ):
        cand = raw.get(key)
        if isinstance(cand, dict) and cand:
            # Merge root fallbacks without clobbering proposal-specific keys
            merged = dict(raw)
            merged.update(cand)
            return merged
    return raw


def _extract_task_md_heading(task_md_text: str) -> str:
    for line in task_md_text.splitlines()[:25]:
        s = line.strip()
        if s.startswith("#"):
            title = s.lstrip("#").strip()
            if title:
                return title
    return ""


def normalize_proposal(raw: Dict[str, Any], task_md_text: str = "") -> Dict[str, Any]:
    """Normalize diverse case/proposal JSON layouts into a canonical proposal structure."""
    prop = _select_proposal_root(raw)

    title = as_text(
        prop.get("title")
        or prop.get("topic")
        or prop.get("proposal_title")
        or prop.get("project_title")
        or prop.get("research_topic")
        or prop.get("research_question")
        or prop.get("question")
        or raw.get("title")
        or raw.get("topic")
        or raw.get("research_question")
    )
    if not title and task_md_text:
        title = _extract_task_md_heading(task_md_text)

    domain = as_text(
        prop.get("domain")
        or prop.get("field")
        or prop.get("discipline")
        or prop.get("sub_domain")
        or prop.get("research_area")
        or raw.get("domain")
        or raw.get("field")
    )
    research_object = as_text(
        prop.get("research_object")
        or prop.get("target_system")
        or prop.get("study_object")
        or prop.get("system_under_study")
        or prop.get("population")
        or prop.get("target")
        or title
    )

    kv_raw = prop.get("key_variables") or prop.get("variables") or {}
    if isinstance(kv_raw, dict):
        key_variables = {
            "independent": as_list(
                kv_raw.get("independent")
                or kv_raw.get("inputs")
                or kv_raw.get("interventions")
                or kv_raw.get("predictors")
                or kv_raw.get("exposures")
            ),
            "dependent": as_list(
                kv_raw.get("dependent")
                or kv_raw.get("outcomes")
                or kv_raw.get("targets")
                or kv_raw.get("endpoints")
                or kv_raw.get("responses")
            ),
            "confounders_or_controls": as_list(
                kv_raw.get("confounders")
                or kv_raw.get("controls")
                or kv_raw.get("confounders_or_controls")
                or kv_raw.get("covariates")
            ),
        }
    else:
        key_variables = {
            "independent": as_list(kv_raw),
            "dependent": [],
            "confounders_or_controls": [],
        }

    baseline_comparators = as_list(
        prop.get("baseline_comparators")
        or prop.get("baselines")
        or prop.get("comparators")
        or prop.get("reference_methods")
        or prop.get("control_group")
        or prop.get("benchmark_baselines")
    )
    expected_claim = as_text(
        prop.get("expected_claim")
        or prop.get("hypothesis")
        or prop.get("central_hypothesis")
        or prop.get("expected_conclusion")
        or prop.get("research_question")
        or prop.get("claim")
        or prop.get("objective")
        or prop.get("goal")
    )
    falsification_conditions = as_list(
        prop.get("falsification_conditions")
        or prop.get("falsification")
        or prop.get("refutation_criteria")
        or prop.get("failure_criteria")
        or prop.get("stop_criteria")
        or prop.get("disconfirmation_criteria")
    )

    method = as_text(
        prop.get("method")
        or prop.get("proposed_method")
        or prop.get("approach")
        or prop.get("methodology")
        or prop.get("technical_route")
        or prop.get("algorithm")
    )
    data_corpus = as_text(
        prop.get("data_corpus")
        or prop.get("data")
        or prop.get("dataset")
        or prop.get("datasets")
        or prop.get("data_sources")
        or prop.get("benchmark")
    )
    metrics = as_text(
        prop.get("metrics")
        or prop.get("evaluation_metrics")
        or prop.get("evaluation")
        or prop.get("endpoints")
        or prop.get("success_metrics")
    )

    raw_claims = (
        prop.get("claimed_innovations")
        or prop.get("innovations")
        or prop.get("novelty_claims")
        or prop.get("contributions")
        or prop.get("claims")
        or prop.get("proposed_contributions")
        or []
    )
    claims: List[Dict[str, Any]] = []
    if isinstance(raw_claims, str) and raw_claims.strip():
        raw_claims = [raw_claims.strip()]
    if isinstance(raw_claims, list):
        for idx, item in enumerate(raw_claims, start=1):
            if isinstance(item, dict):
                stmt = as_text(item.get("statement") or item.get("claim") or item.get("description") or item.get("text"))
                ctype = as_text(item.get("claimed_type") or item.get("type") or item.get("category") or "unspecified").lower()
                if ctype not in VALID_INNOVATION_TYPES:
                    ctype = "unspecified"
                cid = as_text(item.get("claim_id") or item.get("id") or f"C{idx}")
                kws = as_list(item.get("keywords"))
            else:
                stmt = as_text(item)
                ctype = "unspecified"
                cid = f"C{idx}"
                kws = []
            if stmt:
                claims.append(
                    {
                        "claim_id": cid,
                        "statement": stmt,
                        "claimed_type": ctype,
                        "keywords": kws,
                    }
                )

    spec_checks = {
        "has_research_object": bool(research_object),
        "has_key_variables": bool(key_variables["independent"] or key_variables["dependent"]),
        "has_baselines": bool(baseline_comparators),
        "has_expected_claim": bool(expected_claim),
        "has_falsification_conditions": bool(falsification_conditions),
        "has_method": bool(method),
        "has_data_or_metrics": bool(data_corpus or metrics),
        "has_claimed_innovations": bool(claims),
    }
    missing_spec = [k.replace("has_", "") for k, present in spec_checks.items() if not present]

    return {
        "title": title,
        "domain": domain,
        "research_object": research_object,
        "key_variables": key_variables,
        "baseline_comparators": baseline_comparators,
        "expected_claim": expected_claim,
        "falsification_conditions": falsification_conditions,
        "method": method,
        "data_corpus": data_corpus,
        "metrics": metrics,
        "claimed_innovations": claims,
        "specification_checks": spec_checks,
        "missing_specification_fields": missing_spec,
    }


def _extract_authors(raw: Dict[str, Any]) -> str:
    if isinstance(raw.get("authorString"), str):
        return raw["authorString"].strip()
    if isinstance(raw.get("authors"), str):
        return raw["authors"].strip()
    if isinstance(raw.get("authors"), list):
        return "; ".join(as_text(a) for a in raw["authors"] if as_text(a))
    # Crossref author array: [{"given": "...", "family": "..."}]
    if isinstance(raw.get("author"), list):
        names: List[str] = []
        for a in raw["author"]:
            if isinstance(a, dict):
                given = as_text(a.get("given"))
                family = as_text(a.get("family") or a.get("name"))
                full = f"{given} {family}".strip()
                if full:
                    names.append(full)
            elif as_text(a):
                names.append(as_text(a))
        return "; ".join(names)
    return as_text(raw.get("author"))


def normalize_record(raw: Any, idx: int) -> Optional[Dict[str, Any]]:
    """Normalize a single prior-art record (generic, Crossref, EuropePMC, CSV, BibTeX, MD/PDF)."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        return {
            "source_id": f"SRC-{idx:02d}",
            "title": text[:100],
            "year": extract_year(text[:200]),
            "authors": "",
            "doi": "",
            "pmid": "",
            "venue_or_type": "text_record",
            "task": text,
            "method": text,
            "data_corpus": "",
            "metrics": "",
            "conclusion": text,
            "stance_toward_claim": "neutral",
            "comparability_caveat": "Unstructured text snippet; component alignment inferred from full text.",
            "locator": f"record_{idx}",
            "quote_snippet": text[:280],
            "quote_provenance": "verbatim_from_source",
            "inclusion_status": "included",
            "inclusion_reason": "Provided in case source records.",
            "keywords": [],
            "full_text": text,
        }

    if not isinstance(raw, dict):
        return None

    doi = as_text(raw.get("doi") or raw.get("DOI"))
    pmid = as_text(raw.get("pmid") or raw.get("pmcid"))
    source_id = as_text(
        raw.get("source_id")
        or raw.get("id")
        or raw.get("record_id")
        or raw.get("paper_id")
        or raw.get("cite_key")
        or (f"PMID:{pmid}" if pmid else "")
        or (f"DOI:{doi}" if doi else "")
        or f"SRC-{idx:02d}"
    )

    # Crossref title can be a 1-element list
    raw_title = raw.get("title")
    if isinstance(raw_title, list):
        title = as_text(raw_title[0]) if raw_title else source_id
    else:
        title = as_text(raw_title or raw.get("name") or raw.get("paper_title") or source_id)

    year = (
        extract_year(raw.get("year"))
        or extract_year(raw.get("pubYear"))
        or extract_year(raw.get("published-print"))
        or extract_year(raw.get("published-online"))
        or extract_year(raw.get("issued"))
        or extract_year(raw.get("created"))
        or extract_year(raw.get("publication_date"))
        or extract_year(raw.get("date"))
    )

    raw_abs = (
        raw.get("abstract_or_text")
        or raw.get("abstract")
        or raw.get("abstractText")
        or raw.get("text")
        or raw.get("summary")
        or raw.get("content")
    )
    abstract_or_text = strip_xml_tags(as_text(raw_abs))

    task = as_text(raw.get("task") or raw.get("problem") or raw.get("research_question") or title)
    method = as_text(raw.get("method") or raw.get("approach") or raw.get("methodology") or abstract_or_text)
    data_corpus = as_text(raw.get("data_corpus") or raw.get("data") or raw.get("dataset") or raw.get("datasets"))
    metrics = as_text(raw.get("metrics") or raw.get("evaluation_metric") or raw.get("evaluation") or raw.get("metric"))
    conclusion = strip_xml_tags(as_text(raw.get("conclusion") or raw.get("findings") or raw.get("key_finding") or abstract_or_text))

    locator = as_text(
        raw.get("locator")
        or raw.get("location")
        or raw.get("section")
        or raw.get("page")
        or (f"DOI:{doi}" if doi else "")
        or (f"PMID:{pmid}" if pmid else "")
        or f"{source_id}:record"
    )

    explicit_quote = strip_xml_tags(as_text(raw.get("quote_snippet") or raw.get("quote") or raw.get("verbatim_quote") or raw.get("excerpt")))
    if explicit_quote:
        snippet = explicit_quote[:300]
        quote_provenance = as_text(raw.get("quote_provenance")) or "verbatim_from_source"
    elif conclusion or abstract_or_text:
        snippet = (conclusion or abstract_or_text)[:300]
        quote_provenance = "record_conclusion_excerpt"
    else:
        snippet = ""
        quote_provenance = "no_text_available"

    stance = as_text(raw.get("stance_toward_claim") or raw.get("stance") or "neutral").lower()
    if stance not in {"supports", "conflicts", "overlaps", "boundary_or_partial", "non_comparable", "neutral"}:
        stance = "neutral"

    combined_low = " ".join([title, conclusion, abstract_or_text]).lower()
    if stance == "neutral" and any(hint in combined_low for hint in CONFLICT_HINTS):
        stance = "conflicts"

    inc_status = as_text(raw.get("inclusion_status") or raw.get("screening_status") or "included").lower()
    if inc_status in {"exclude", "excluded", "rejected", "out_of_scope"}:
        inc_status = "excluded"
    else:
        inc_status = "included"

    raw_venue = raw.get("venue_or_type") or raw.get("venue") or raw.get("journalTitle") or raw.get("journal") or raw.get("source_type") or raw.get("type")
    if not raw_venue and isinstance(raw.get("container-title"), list) and raw["container-title"]:
        raw_venue = raw["container-title"][0]
    venue_or_type = as_text(raw_venue or "literature")

    return {
        "source_id": source_id,
        "title": title,
        "year": year,
        "authors": _extract_authors(raw),
        "doi": doi,
        "pmid": pmid,
        "venue_or_type": venue_or_type,
        "task": task,
        "method": method,
        "data_corpus": data_corpus,
        "metrics": metrics,
        "conclusion": conclusion,
        "stance_toward_claim": stance,
        "comparability_caveat": as_text(
            raw.get("comparability_caveat")
            or raw.get("caveat")
            or raw.get("limitations")
            or "Verify dataset split, evaluation protocol, and metric alignment before direct numerical comparison."
        ),
        "locator": locator,
        "quote_snippet": snippet,
        "quote_provenance": quote_provenance,
        "inclusion_status": inc_status,
        "inclusion_reason": as_text(raw.get("inclusion_reason") or raw.get("exclusion_reason") or "Matches domain/topic screening scope."),
        "keywords": as_list(raw.get("keywords")),
        "full_text": " ".join(x for x in [title, task, method, data_corpus, metrics, conclusion, abstract_or_text] if x),
    }


def _collect_embedded_records(raw_case: Dict[str, Any], base_dir: Optional[Path], extract_dir: Optional[Path]) -> Tuple[List[Any], List[str], List[str]]:
    """Extract embedded records or file-path references inside case.json."""
    loaded: List[Any] = []
    warnings: List[str] = []
    failures: List[str] = []

    # Crossref or EuropePMC embedded directly in case.json
    if isinstance(raw_case.get("message"), dict) and isinstance(raw_case["message"].get("items"), list):
        loaded.extend(raw_case["message"]["items"])
    if isinstance(raw_case.get("resultList"), dict) and isinstance(raw_case["resultList"].get("result"), list):
        loaded.extend(raw_case["resultList"]["result"])

    for key in CORPUS_LIST_KEYS:
        val = raw_case.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and base_dir is not None and (base_dir / item).is_file():
                    recs, w, f = load_records_from_file(base_dir / item, extract_dir=extract_dir)
                    loaded.extend(recs)
                    warnings.extend(w)
                    failures.extend(f)
                else:
                    loaded.append(item)
            if loaded:
                break
        elif isinstance(val, dict):
            for sub in ("records", "items", "result", "results"):
                if isinstance(val.get(sub), list):
                    loaded.extend(val[sub])
                    break
            if loaded:
                break

    # Also resolve explicit attached file lists if present in case.json
    if base_dir is not None:
        for ref_key in ("source_files", "materials", "attached_files", "corpus_files", "files"):
            ref_val = raw_case.get(ref_key)
            if isinstance(ref_val, list):
                for entry in ref_val:
                    rel = entry if isinstance(entry, str) else (as_text(entry.get("path") or entry.get("file") or entry.get("filename")) if isinstance(entry, dict) else "")
                    if rel and (base_dir / rel).is_file():
                        recs, w, f = load_records_from_file(base_dir / rel, extract_dir=extract_dir)
                        loaded.extend(recs)
                        warnings.extend(w)
                        failures.extend(f)
    return loaded, warnings, failures


def load_corpus_from_raw(
    raw_case: Dict[str, Any],
    corpus_path: Optional[Path] = None,
    input_dir: Optional[Path] = None,
    extract_dir: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """Extract and normalize prior-art records from corpus_path, input_dir, and/or case JSON."""
    warnings: List[str] = []
    extraction_failures: List[str] = []
    raw_records: List[Any] = []
    seen_files: Set[Path] = set()

    if corpus_path is not None:
        if corpus_path.is_dir():
            for p in sorted(corpus_path.rglob("*")):
                if p.is_file() and p.suffix.lower() in SUPPORTED_SOURCE_SUFFIXES:
                    seen_files.add(p.resolve())
                    recs, w, f = load_records_from_file(p, extract_dir=extract_dir)
                    raw_records.extend(recs)
                    warnings.extend(w)
                    extraction_failures.extend(f)
        elif corpus_path.is_file():
            seen_files.add(corpus_path.resolve())
            recs, w, f = load_records_from_file(corpus_path, extract_dir=extract_dir)
            raw_records.extend(recs)
            warnings.extend(w)
            extraction_failures.extend(f)
        else:
            msg = f"Corpus path does not exist: {corpus_path}"
            warnings.append(msg)
            extraction_failures.append(msg)

    # Embedded records inside case.json
    emb_recs, emb_w, emb_f = _collect_embedded_records(raw_case, base_dir=input_dir, extract_dir=extract_dir)
    raw_records.extend(emb_recs)
    warnings.extend(emb_w)
    extraction_failures.extend(emb_f)

    # Auto-discover additional multi-format source files in input_dir (excluding case.json and task.md)
    if input_dir is not None and input_dir.is_dir():
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(input_dir).as_posix()
            if rel in {"case.json", "task.md"} or p.resolve() in seen_files:
                continue
            if p.suffix.lower() in SUPPORTED_SOURCE_SUFFIXES:
                seen_files.add(p.resolve())
                recs, w, f = load_records_from_file(p, extract_dir=extract_dir)
                raw_records.extend(recs)
                warnings.extend(w)
                extraction_failures.extend(f)

    records: List[Dict[str, Any]] = []
    dedup_keys: Set[Tuple[str, str]] = set()
    for idx, item in enumerate(raw_records, start=1):
        rec = normalize_record(item, idx)
        if rec is None:
            continue
        dk = (rec["source_id"], rec["title"].lower())
        if dk in dedup_keys:
            continue
        dedup_keys.add(dk)
        records.append(rec)

    return records, warnings, extraction_failures


def _build_gap_derivation(proposal: Dict[str, Any], row: Dict[str, Any]) -> str:
    """Derive an explicit overlap-vs-gap statement relative to a closest prior work."""
    sim = row["similarity"]
    terms = ", ".join(row["shared_terms"][:5]) if row["shared_terms"] else "minimal lexical overlap"
    axes = [
        ("method", sim["method"]),
        ("task", sim["task"]),
        ("data", sim["data"]),
        ("metric", sim["metric"]),
    ]
    top_axis, top_val = max(axes, key=lambda kv: kv[1])
    if sim["method"] >= 0.42 and sim["data"] < 0.30:
        diff = "Method mechanism closely overlaps while target dataset/domain differs (scenario-transfer boundary)."
    elif sim["overall"] >= 0.50:
        diff = "Substantial overlap across task and method; requires concrete algorithmic or boundary differentiation."
    elif row["stance_toward_claim"] == "conflicts":
        diff = "Contradicts or bounds a key assumption of the proposal; ablation must directly test this failure mode."
    else:
        prop_target = proposal["data_corpus"] or proposal["research_object"] or "proposed target regime"
        diff = f"Prior work differs in scope/data ({row['data_corpus'] or 'unspecified corpus'}) vs proposal ({prop_target[:90]})."
    return f"Primary overlap on {top_axis} ({top_val}; terms: {terms}). Gap/Boundary: {diff} Caveat: {row['comparability_caveat']}"


def _compute_novelty_decomposition(
    proposal: Dict[str, Any],
    comparison_matrix: List[Dict[str, Any]],
    claim_assessments: List[Dict[str, Any]],
    corpus_completeness: str,
) -> Dict[str, Any]:
    """Decompose novelty across problem, method, data, scenario, and theory vs incremental overlap."""
    if not comparison_matrix:
        unver = {
            "status": "unverifiable_due_to_corpus_gap",
            "max_prior_similarity": 0.0,
            "closest_source_id": None,
            "rationale": "0 included prior-art records; cannot evaluate novelty dimension against literature.",
        }
        return {
            "problem_novelty": dict(unver),
            "method_novelty": dict(unver),
            "data_novelty": dict(unver),
            "scenario_novelty": dict(unver),
            "theory_novelty": {
                "status": "unverifiable_due_to_corpus_gap",
                "claimed": False,
                "rationale": "0 included prior-art records.",
            },
            "incremental_overlap_risk": "unverifiable",
            "summary": "Novelty decomposition cannot be verified with an empty corpus; absence of hits does not prove novelty.",
        }

    def _dim_eval(axis_key: str, label: str) -> Dict[str, Any]:
        best_row = max(comparison_matrix, key=lambda r: r["similarity"][axis_key])
        score = best_row["similarity"][axis_key]
        if corpus_completeness == "severely_incomplete" and score < 0.35:
            status = "unverifiable_due_to_corpus_gap"
        elif score >= 0.55:
            status = "low_high_overlap"
        elif score >= 0.30:
            status = "moderate_partial_overlap"
        else:
            status = "differentiated_in_examined_corpus"
        return {
            "status": status,
            "max_prior_similarity": score,
            "closest_source_id": best_row["source_id"],
            "closest_locator": best_row["locator"],
            "rationale": f"Highest {label} overlap with {best_row['source_id']} ({score}) at {best_row['locator']}.",
        }

    prob = _dim_eval("task", "problem/task")
    meth = _dim_eval("method", "method")
    data = _dim_eval("data", "data/corpus")

    any_transfer = any(bool(c.get("transfer_warning")) for c in claim_assessments)
    if any_transfer or (meth["max_prior_similarity"] >= 0.42 and data["max_prior_similarity"] < 0.30):
        scen = {
            "status": "scenario_transfer_detected",
            "max_prior_similarity": data["max_prior_similarity"],
            "closest_source_id": meth["closest_source_id"],
            "closest_locator": meth.get("closest_locator", ""),
            "rationale": (
                f"Method closely overlaps {meth['closest_source_id']} (method_sim={meth['max_prior_similarity']}) "
                f"while data/domain diverges (data_sim={data['max_prior_similarity']}); classify as domain/scenario transfer, not method innovation."
            ),
        }
    else:
        scen = {
            "status": "domain_aligned_or_new_setting",
            "max_prior_similarity": data["max_prior_similarity"],
            "closest_source_id": data["closest_source_id"],
            "closest_locator": data.get("closest_locator", ""),
            "rationale": f"Scenario alignment checked against {data['closest_source_id']} (data_sim={data['max_prior_similarity']}).",
        }

    prop_text = " ".join([proposal["title"], proposal["method"], proposal["expected_claim"]] + [c["statement"] for c in proposal["claimed_innovations"]]).lower()
    theory_claimed = any(h in prop_text for h in THEORY_HINTS) or any(c["claimed_type"] == "theory_innovation" for c in proposal["claimed_innovations"])
    if not theory_claimed:
        theory = {
            "status": "not_claimed",
            "claimed": False,
            "rationale": "Proposal does not claim a formal theoretical proof, generalization bound, or new physical law.",
        }
    else:
        theory = {
            "status": "claimed_requires_proof_verification" if meth["max_prior_similarity"] < 0.55 else "overlaps_existing_theory_context",
            "claimed": True,
            "closest_source_id": meth["closest_source_id"],
            "rationale": f"Theoretical/guarantee claim detected; verify formal assumptions against {meth['closest_source_id']} ({meth.get('closest_locator', '')}).",
        }

    any_covered = any(c["coverage_status"] == "already_covered" for c in claim_assessments)
    any_partial = any(c["coverage_status"] == "partially_covered" for c in claim_assessments)
    if any_covered or any_transfer:
        risk = "high"
    elif any_partial or meth["max_prior_similarity"] >= 0.35:
        risk = "moderate"
    else:
        risk = "low"

    return {
        "problem_novelty": prob,
        "method_novelty": meth,
        "data_novelty": data,
        "scenario_novelty": scen,
        "theory_novelty": theory,
        "incremental_overlap_risk": risk,
        "summary": (
            f"Incremental overlap risk={risk}; max method_sim={meth['max_prior_similarity']} ({meth['closest_source_id']}), "
            f"max data_sim={data['max_prior_similarity']} ({data['closest_source_id']})."
        ),
    }


def analyze_prior_art(
    raw_case: Dict[str, Any],
    corpus_path: Optional[Path] = None,
    input_dir: Optional[Path] = None,
    extract_dir: Optional[Path] = None,
    task_md_text: str = "",
) -> Dict[str, Any]:
    """Run deterministic component-level prior-art overlap, 5D novelty decomposition, and gap analysis."""
    proposal = normalize_proposal(raw_case, task_md_text=task_md_text)
    records, load_warnings, extraction_failures = load_corpus_from_raw(
        raw_case,
        corpus_path=corpus_path,
        input_dir=input_dir,
        extract_dir=extract_dir,
    )

    included = [r for r in records if r["inclusion_status"] == "included"]
    excluded = [r for r in records if r["inclusion_status"] == "excluded"]

    search_proto = {}
    for sp_key in ("search_protocol", "screening_protocol", "protocol", "search_strategy", "literature_search", "review_protocol"):
        if isinstance(raw_case.get(sp_key), dict):
            search_proto = raw_case[sp_key]
            break

    declared_completeness = as_text(
        search_proto.get("corpus_completeness") or raw_case.get("corpus_completeness") or ""
    ).lower()

    if len(included) == 0:
        corpus_completeness = "empty"
    elif declared_completeness in {"comprehensive_verified", "complete_scoped", "partial", "partial_scoped", "severely_incomplete"}:
        corpus_completeness = declared_completeness
    elif len(included) < 3:
        corpus_completeness = "severely_incomplete"
    else:
        corpus_completeness = "partial_scoped"

    years = [r["year"] for r in included if isinstance(r["year"], int)]
    time_span = {"min_year": min(years), "max_year": max(years)} if years else None

    prop_full = " ".join(
        x
        for x in [
            proposal["title"],
            proposal["domain"],
            proposal["research_object"],
            proposal["method"],
            proposal["data_corpus"],
            proposal["metrics"],
            proposal["expected_claim"],
        ]
        if x
    )

    comparison_matrix: List[Dict[str, Any]] = []
    conflicting_evidence: List[Dict[str, Any]] = []

    for rec in included:
        task_sim = similarity_score(proposal["title"] + " " + proposal["research_object"], rec["task"])
        method_sim = similarity_score(proposal["method"] or prop_full, rec["method"] or rec["full_text"])
        data_sim = similarity_score(proposal["data_corpus"] or proposal["domain"], rec["data_corpus"] or rec["full_text"])
        metric_sim = similarity_score(proposal["metrics"], rec["metrics"] or rec["full_text"])
        full_sim = similarity_score(prop_full, rec["full_text"])

        overall_sim = round(
            0.35 * method_sim + 0.30 * task_sim + 0.15 * data_sim + 0.10 * metric_sim + 0.10 * full_sim,
            4,
        )
        overlap_terms = shared_terms(prop_full, rec["full_text"], limit=8)

        row: Dict[str, Any] = {
            "source_id": rec["source_id"],
            "title": rec["title"],
            "year": rec["year"],
            "authors": rec["authors"],
            "doi": rec["doi"],
            "pmid": rec["pmid"],
            "venue_or_type": rec["venue_or_type"],
            "task": rec["task"],
            "method": rec["method"],
            "data_corpus": rec["data_corpus"],
            "metrics": rec["metrics"],
            "conclusion": rec["conclusion"],
            "stance_toward_claim": rec["stance_toward_claim"],
            "comparability_caveat": rec["comparability_caveat"],
            "locator": rec["locator"],
            "quote_snippet": rec["quote_snippet"],
            "quote_provenance": rec["quote_provenance"],
            "similarity": {
                "overall": overall_sim,
                "task": task_sim,
                "method": method_sim,
                "data": data_sim,
                "metric": metric_sim,
                "full_text": full_sim,
            },
            "shared_terms": overlap_terms,
        }
        row["explicit_gap_derivation"] = _build_gap_derivation(proposal, row)
        comparison_matrix.append(row)

        if rec["stance_toward_claim"] == "conflicts":
            conflicting_evidence.append(
                {
                    "source_id": rec["source_id"],
                    "title": rec["title"],
                    "locator": rec["locator"],
                    "quote_snippet": rec["quote_snippet"],
                    "conflict_summary": rec["conclusion"] or rec["quote_snippet"],
                    "comparability_caveat": rec["comparability_caveat"],
                    "epistemic_tag": "fact",
                }
            )

    comparison_matrix.sort(key=lambda r: (-r["similarity"]["overall"], r["source_id"]))
    closest_prior_works = comparison_matrix[:3]

    # Evaluate each claimed innovation against included prior works (type-aware matching)
    claim_assessments: List[Dict[str, Any]] = []
    claims_to_eval = proposal["claimed_innovations"]
    if not claims_to_eval and (proposal["expected_claim"] or proposal["method"]):
        claims_to_eval = [
            {
                "claim_id": "C1",
                "statement": proposal["expected_claim"] or proposal["method"],
                "claimed_type": "unspecified",
                "keywords": [],
            }
        ]

    rec_by_id = {r["source_id"]: r for r in included}
    for claim in claims_to_eval:
        ctype = claim["claimed_type"]
        kw_str = " ".join(claim["keywords"])
        if ctype == "data_innovation":
            c_text = " ".join(x for x in [claim["statement"], kw_str, proposal["data_corpus"]] if x)
        elif ctype == "method_innovation":
            c_text = " ".join(x for x in [claim["statement"], kw_str, proposal["method"]] if x)
        else:
            c_text = " ".join(x for x in [claim["statement"], kw_str] if x)

        best_match: Optional[Dict[str, Any]] = None
        best_score = 0.0
        best_method_sim = 0.0
        best_data_sim = 0.0

        for row in comparison_matrix:
            rec_obj = rec_by_id[row["source_id"]]
            stmt_sim = similarity_score(c_text, rec_obj["full_text"])
            m_sim = max(row["similarity"]["method"], similarity_score(claim["statement"], rec_obj["method"]))
            d_sim = max(row["similarity"]["data"], similarity_score(c_text, rec_obj["data_corpus"] or rec_obj["full_text"]))

            if ctype == "data_innovation":
                combined = round(0.50 * stmt_sim + 0.35 * d_sim + 0.15 * row["similarity"]["overall"], 4)
            else:
                combined = round(0.50 * stmt_sim + 0.35 * m_sim + 0.15 * row["similarity"]["overall"], 4)

            if rec_obj["stance_toward_claim"] == "overlaps" and (ctype != "data_innovation" or d_sim >= 0.30):
                combined = max(combined, 0.62)

            if combined > best_score:
                best_score = combined
                best_method_sim = m_sim
                best_data_sim = row["similarity"]["data"]
                best_match = row

        inferred_type = ctype
        transfer_warning: Optional[str] = None
        if best_match is not None and best_method_sim >= 0.42 and best_data_sim < 0.30:
            if inferred_type in {"method_innovation", "unspecified"}:
                transfer_warning = (
                    f"Core method shows high overlap (method_sim={best_method_sim}) with {best_match['source_id']}, "
                    "while dataset/domain differs; assess as domain_or_scenario_transfer rather than pure method innovation."
                )
                inferred_type = "domain_or_scenario_transfer"

        if corpus_completeness in {"empty", "severely_incomplete"} and best_score < 0.35:
            coverage_status = "unverifiable_due_to_corpus_gap"
            epistemic_tag = "unverified_or_unknown"
        elif best_score >= 0.58:
            coverage_status = "already_covered"
            epistemic_tag = "fact"
        elif best_score >= 0.30 or (best_match and best_match["stance_toward_claim"] == "boundary_or_partial" and best_score >= 0.18):
            coverage_status = "partially_covered"
            epistemic_tag = "reasonable_inference"
        else:
            coverage_status = "novel_gap"
            epistemic_tag = "reasonable_inference"

        anchors: List[Dict[str, Any]] = []
        if best_match is not None:
            anchors.append(
                {
                    "source_id": best_match["source_id"],
                    "locator": best_match["locator"],
                    "snippet": best_match["quote_snippet"],
                    "quote_provenance": best_match["quote_provenance"],
                    "overlap_score": best_score,
                    "epistemic_tag": "fact",
                }
            )

        gap_note = (
            best_match["explicit_gap_derivation"]
            if best_match is not None
            else "No prior-art records available to derive a bounded gap."
        )

        claim_assessments.append(
            {
                "claim_id": claim["claim_id"],
                "statement": claim["statement"],
                "claimed_type": ctype,
                "assessed_type": inferred_type,
                "coverage_status": coverage_status,
                "max_overlap_score": best_score,
                "closest_prior_work_ids": [best_match["source_id"]] if best_match else [],
                "evidence_anchors": anchors,
                "transfer_warning": transfer_warning,
                "explicit_gap_derivation": gap_note,
                "epistemic_tag": epistemic_tag,
                "rationale": (
                    f"Best match {best_match['source_id']} (overlap={best_score}, method_sim={best_method_sim}, data_sim={best_data_sim})."
                    if best_match
                    else "No prior-art records available to compare against."
                ),
            }
        )

    novelty_decomposition = _compute_novelty_decomposition(
        proposal, comparison_matrix, claim_assessments, corpus_completeness
    )
    absence_warning = corpus_completeness != "comprehensive_verified"

    return {
        "status": "ok",
        "proposal": proposal,
        "search_protocol": {
            "query_terms": as_list(search_proto.get("query_terms") or search_proto.get("queries")),
            "date_range": as_text(search_proto.get("date_range") or search_proto.get("time_window") or "unspecified"),
            "inclusion_criteria": as_list(search_proto.get("inclusion_criteria")),
            "exclusion_criteria": as_list(search_proto.get("exclusion_criteria")),
            "sources_searched": as_list(search_proto.get("sources_searched") or search_proto.get("databases")),
        },
        "corpus_boundary": {
            "total_records": len(records),
            "included_records": len(included),
            "excluded_records": len(excluded),
            "corpus_completeness": corpus_completeness,
            "time_span": time_span,
            "absence_is_not_novelty_warning": absence_warning,
            "boundary_note": (
                "No included prior-art records; absence of hits does NOT prove global novelty."
                if len(included) == 0
                else (
                    "Corpus is bounded/partial; gaps reflect absence within examined records, not global field novelty."
                    if absence_warning
                    else "Corpus verified within defined search scope."
                )
            ),
        },
        "novelty_decomposition": novelty_decomposition,
        "closest_prior_works": closest_prior_works,
        "comparison_matrix": comparison_matrix,
        "excluded_records": [
            {
                "source_id": r["source_id"],
                "title": r["title"],
                "year": r["year"],
                "locator": r["locator"],
                "inclusion_reason": r["inclusion_reason"],
            }
            for r in excluded
        ],
        "claim_assessments": claim_assessments,
        "conflicting_evidence": conflicting_evidence,
        "warnings": load_warnings,
        "extraction_failures": extraction_failures,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze prior-art overlap and novelty gaps for a research topic.")
    parser.add_argument("--case", required=True, help="Path to input case JSON")
    parser.add_argument("--corpus", default=None, help="Optional external prior-art JSON/CSV/MD/PDF or directory")
    parser.add_argument("--input-dir", default=None, help="Optional input directory for multi-file discovery")
    parser.add_argument("--out", default=None, help="Optional output JSON path")
    args = parser.parse_args(argv)

    raw_case, err = read_json_file(Path(args.case))
    if err or not isinstance(raw_case, dict):
        payload = {"status": "error", "error": err or "Case JSON root must be an object."}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    corpus_path = Path(args.corpus) if args.corpus else None
    input_dir = Path(args.input_dir) if args.input_dir else None
    result = analyze_prior_art(raw_case, corpus_path=corpus_path, input_dir=input_dir)
    if args.out:
        write_json_file(Path(args.out), result)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
