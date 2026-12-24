#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Two-stage screening, deterministic deduplication (incl. preprint-vs-published),
multi-report study tracking, and PRISMA 2020 flow counter.

Imported by scripts/run_review.py and also runnable standalone:
  python3 -B -X utf8 scripts/screen_prisma.py input.json --out screen_result.json [--auto-apply-rules]
"""

import argparse
import sys
from collections import Counter

sys.dont_write_bytecode = True

from common import (
    configure_stdio,
    extract_author_surnames,
    extract_year,
    is_finite_number,
    is_non_empty_str,
    is_preprint_record,
    load_json,
    normalize_arxiv_id,
    normalize_doi,
    normalize_pmid,
    normalize_title,
    title_jaccard,
    write_json,
)

TA_DECISIONS = {"include", "exclude", "pending"}
FT_DECISIONS = {"include", "exclude", "not_retrieved", "pending"}
UNAVAILABLE_STATUSES = {"unavailable", "missing", "metadata_only", "paywalled", "not_retrieved"}
REVIEW_MODES = {"full_review", "prospective_protocol", "screening_only"}


def _criterion_lookup(eligibility):
    mapping = {}
    if not isinstance(eligibility, dict):
        return mapping
    for key in ("inclusion", "exclusion"):
        for item in eligibility.get(key) or []:
            if isinstance(item, dict) and is_non_empty_str(item.get("id")):
                mapping[item["id"].strip()] = item
    return mapping


def _extract_question_framework(payload):
    """Normalize PICO / PECO / PEO / PCC framework while preserving backward-compatible `pico`."""
    qf = payload.get("question_framework")
    if isinstance(qf, dict) and isinstance(qf.get("elements"), dict):
        qtype = str(qf.get("type") or "PICO").strip().upper()
        elements = dict(qf["elements"])
        pico = dict(payload.get("pico")) if isinstance(payload.get("pico"), dict) else dict(elements)
        return pico, {"type": qtype, "elements": elements}
    for key, label in (("pico", "PICO"), ("peco", "PECO"), ("peo", "PEO"), ("pcc", "PCC")):
        val = payload.get(key)
        if isinstance(val, dict) and val:
            return dict(val), {"type": label, "elements": dict(val)}
    if isinstance(qf, dict) and qf:
        qtype = str(qf.get("type") or "PICO").strip().upper()
        elements = {k: v for k, v in qf.items() if k != "type"}
        return dict(elements), {"type": qtype, "elements": elements}
    return {}, {"type": "PICO", "elements": {}}


def _auto_evaluate_record(rec, eligibility):
    """Apply deterministic declarative eligibility rules when explicit decisions are absent."""
    if not isinstance(eligibility, dict):
        return None
    excl_rules = eligibility.get("exclusion") or []
    incl_rules = eligibility.get("inclusion") or []
    precedence = eligibility.get("precedence") or [
        r.get("id") for r in excl_rules if isinstance(r, dict) and r.get("id")
    ]
    rule_map = _criterion_lookup(eligibility)

    year = extract_year(rec.get("year"))
    lang = str(rec.get("language") or "").strip().lower()
    stype = str(rec.get("study_type") or "").strip().lower()
    text_blob = " ".join(
        str(rec.get(k) or "") for k in ("title", "abstract", "keywords")
    ).lower()

    triggered_exclusions = []
    for cid in precedence:
        rule = rule_map.get(cid)
        if not isinstance(rule, dict):
            continue
        if rule in excl_rules:
            min_y = rule.get("min_year")
            max_y = rule.get("max_year")
            if year is not None and min_y is not None and year < int(min_y):
                triggered_exclusions.append((cid, "Year %s precedes min_year %s" % (year, min_y)))
                continue
            if year is not None and max_y is not None and year > int(max_y):
                triggered_exclusions.append((cid, "Year %s exceeds max_year %s" % (year, max_y)))
                continue
            langs_excl = {str(x).strip().lower() for x in (rule.get("languages_exclude") or []) if x}
            if lang and lang in langs_excl:
                triggered_exclusions.append((cid, "Language %r excluded by %s" % (lang, cid)))
                continue
            langs_allow = {str(x).strip().lower() for x in (rule.get("languages_allowed") or []) if x}
            if lang and langs_allow and lang not in langs_allow:
                triggered_exclusions.append((cid, "Language %r not in allowed %s" % (lang, sorted(langs_allow))))
                continue
            types_excl = {str(x).strip().lower() for x in (rule.get("study_types_exclude") or []) if x}
            if stype and stype in types_excl:
                triggered_exclusions.append((cid, "Study type %r excluded by %s" % (stype, cid)))
                continue
            if rule.get("exclude_preprints") and is_preprint_record(rec):
                triggered_exclusions.append((cid, "Preprint excluded by %s" % cid))
                continue
            kw_excl = [str(x).strip().lower() for x in (rule.get("keywords_exclude") or []) if x]
            hit_excl = [kw for kw in kw_excl if kw in text_blob]
            if hit_excl:
                triggered_exclusions.append((cid, "Matched exclusion keyword(s) %s" % hit_excl))

    triggered_inclusions = []
    failed_inclusions = []
    for rule in incl_rules:
        if not isinstance(rule, dict) or not is_non_empty_str(rule.get("id")):
            continue
        cid = rule["id"].strip()
        kw_any = [str(x).strip().lower() for x in (rule.get("keywords_any") or []) if x]
        if kw_any:
            if any(kw in text_blob for kw in kw_any):
                triggered_inclusions.append(cid)
            else:
                failed_inclusions.append((cid, "Missing required topic terms %s" % kw_any))

    if triggered_exclusions and triggered_inclusions:
        conflict_note = "Exclusion %s triggered alongside inclusion %s; resolved by precedence=%s" % (
            [c for c, _ in triggered_exclusions], triggered_inclusions, precedence
        )
    else:
        conflict_note = ""

    if triggered_exclusions:
        cid, reason = triggered_exclusions[0]
        return {
            "decision": "exclude",
            "criterion_id": cid,
            "reason": reason,
            "decision_source": "rule_engine",
            "criterion_conflict": conflict_note,
        }
    if failed_inclusions:
        cid, reason = failed_inclusions[0]
        return {
            "decision": "exclude",
            "criterion_id": cid,
            "reason": reason,
            "decision_source": "rule_engine",
            "criterion_conflict": conflict_note,
        }
    if incl_rules and len(triggered_inclusions) == sum(
        1 for r in incl_rules if isinstance(r, dict) and (r.get("keywords_any") or [])
    ):
        return {
            "decision": "include",
            "criterion_id": ",".join(triggered_inclusions) if triggered_inclusions else "IC-ALL",
            "reason": "Satisfied configured inclusion criteria",
            "decision_source": "rule_engine",
            "criterion_conflict": "",
        }
    return None


def _reconcile_stage(stage_obj, fallback_decision="pending"):
    """Extract normalized stage decision and dual-reviewer status."""
    if not isinstance(stage_obj, dict):
        return {
            "decision": fallback_decision,
            "criterion_id": "",
            "reason": "",
            "locator": "",
            "verbatim_quote": "",
            "reviewer_a": None,
            "reviewer_b": None,
            "adjudicated_by": None,
            "adjudication_note": "",
            "disagreement": False,
            "unresolved_disagreement": False,
            "decision_source": "none",
            "criterion_conflict": "",
        }
    rev_a = stage_obj.get("reviewer_a")
    rev_b = stage_obj.get("reviewer_b")
    disagreement = (
        is_non_empty_str(rev_a)
        and is_non_empty_str(rev_b)
        and rev_a.strip().lower() != rev_b.strip().lower()
    )
    adj_by = stage_obj.get("adjudicated_by")
    adj_note = str(stage_obj.get("adjudication_note") or "").strip()
    decision = str(stage_obj.get("decision") or fallback_decision).strip().lower()
    unresolved = bool(disagreement and not (is_non_empty_str(adj_by) or is_non_empty_str(adj_note)))
    return {
        "decision": decision,
        "criterion_id": str(stage_obj.get("criterion_id") or "").strip(),
        "reason": str(stage_obj.get("reason") or "").strip(),
        "locator": str(stage_obj.get("locator") or "").strip(),
        "verbatim_quote": str(stage_obj.get("verbatim_quote") or "").strip(),
        "reviewer_a": rev_a.strip().lower() if is_non_empty_str(rev_a) else None,
        "reviewer_b": rev_b.strip().lower() if is_non_empty_str(rev_b) else None,
        "adjudicated_by": adj_by.strip() if is_non_empty_str(adj_by) else None,
        "adjudication_note": adj_note,
        "disagreement": disagreement,
        "unresolved_disagreement": unresolved,
        "decision_source": str(stage_obj.get("decision_source") or "explicit").strip(),
        "criterion_conflict": str(stage_obj.get("criterion_conflict") or "").strip(),
    }


def _deduplicate_records(raw_records):
    """Deterministic deduplication supporting DOI, PMID, arXiv, title+year, and preprint-vs-published.

    Always retains the peer-reviewed published record when matched against its superseded preprint.
    """
    by_database = Counter()
    prepared = []
    for idx, rec in enumerate(raw_records):
        if not isinstance(rec, dict):
            raise ValueError("records[%d] must be an object" % idx)
        rid = str(rec.get("record_id") or rec.get("id") or ("REC-%03d" % (idx + 1))).strip()
        db = str(rec.get("source_db") or rec.get("source") or "unspecified").strip()
        by_database[db] += 1
        rec_copy = dict(rec)
        rec_copy["_rid"] = rid
        rec_copy["_db"] = db
        rec_copy["_idx"] = idx
        rec_copy["_doi"] = normalize_doi(rec.get("doi"))
        rec_copy["_pmid"] = normalize_pmid(rec.get("pmid"))
        rec_copy["_arxiv"] = normalize_arxiv_id(rec.get("arxiv_id") or rec.get("doi"))
        rec_copy["_norm_title"] = normalize_title(rec.get("title"))
        rec_copy["_year"] = extract_year(rec.get("year"))
        rec_copy["_surnames"] = extract_author_surnames(rec.get("authors"))
        rec_copy["_is_preprint"] = is_preprint_record(rec)
        prepared.append(rec_copy)

    # First pass: resolve explicit or automatic preprint-vs-published pairs so peer-reviewed version wins
    superseded_by = {}  # preprint_rid -> (published_rid, method)
    by_rid = {r["_rid"]: r for r in prepared}

    # 1a. Explicit links (supersedes_record_id on published, or published_version_of / superseded_by on preprint)
    for rec in prepared:
        rid = rec["_rid"]
        sup = str(rec.get("supersedes_record_id") or "").strip()
        if sup and sup in by_rid and sup != rid and sup not in superseded_by:
            superseded_by[sup] = (rid, "preprint_superseded_by_published")
        pub_ref = str(rec.get("superseded_by_record_id") or rec.get("published_record_id") or "").strip()
        if pub_ref and pub_ref in by_rid and pub_ref != rid and rid not in superseded_by:
            superseded_by[rid] = (pub_ref, "preprint_superseded_by_published")

    # 1b. Automatic preprint-vs-published title+author+year matching
    for i, a in enumerate(prepared):
        for j in range(i + 1, len(prepared)):
            b = prepared[j]
            if a["_is_preprint"] == b["_is_preprint"]:
                continue
            pre, pub = (a, b) if a["_is_preprint"] else (b, a)
            if pre["_rid"] in superseded_by:
                continue
            same_title = bool(pre["_norm_title"] and pre["_norm_title"] == pub["_norm_title"])
            sim = 1.0 if same_title else title_jaccard(pre.get("title"), pub.get("title"))
            if sim < 0.88:
                continue
            s_pre, s_pub = pre["_surnames"], pub["_surnames"]
            author_ok = (not s_pre or not s_pub) or bool(s_pre & s_pub)
            y_pre, y_pub = pre["_year"], pub["_year"]
            year_ok = (y_pre is None or y_pub is None) or (y_pub >= y_pre - 1 and y_pub <= y_pre + 3)
            if author_ok and year_ok:
                superseded_by[pre["_rid"]] = (pub["_rid"], "preprint_superseded_by_published")

    seen_doi = {}
    seen_pmid = {}
    seen_arxiv = {}
    seen_title_year = {}
    unique_records = []
    duplicates = []
    ambiguous_duplicates = []

    for rec in prepared:
        rid = rec["_rid"]
        if rid in superseded_by:
            dup_of, dup_method = superseded_by[rid]
            duplicates.append({
                "record_id": rid,
                "duplicate_of": dup_of,
                "method": dup_method,
                "title": rec.get("title") or "",
                "source_db": rec["_db"],
            })
            continue

        doi = rec["_doi"]
        pmid = rec["_pmid"]
        arxiv = rec["_arxiv"]
        norm_title = rec["_norm_title"]
        year = rec["_year"]
        surnames = rec["_surnames"]

        dup_of = None
        dup_method = None
        if doi and doi in seen_doi:
            dup_of = seen_doi[doi]
            dup_method = "doi_exact"
        elif pmid and pmid in seen_pmid:
            dup_of = seen_pmid[pmid]
            dup_method = "pmid_exact"
        elif arxiv and arxiv in seen_arxiv:
            dup_of = seen_arxiv[arxiv]
            dup_method = "arxiv_exact"
        elif norm_title and year is not None and (norm_title, year) in seen_title_year:
            dup_of = seen_title_year[(norm_title, year)]
            dup_method = "normalized_title_year_exact"

        if dup_of is not None:
            duplicates.append({
                "record_id": rid,
                "duplicate_of": dup_of,
                "method": dup_method,
                "title": rec.get("title") or "",
                "source_db": rec["_db"],
            })
            continue

        # Check near-duplicates with conflict (never silently drop)
        for prev in unique_records:
            sim = title_jaccard(rec.get("title"), prev.get("title"))
            if sim >= 0.88:
                prev_year = prev["_year"]
                prev_surnames = prev["_surnames"]
                year_conflict = year is not None and prev_year is not None and abs(year - prev_year) > 1
                author_conflict = bool(surnames and prev_surnames and not (surnames & prev_surnames))
                if year_conflict or author_conflict:
                    ambiguous_duplicates.append({
                        "record_id": rid,
                        "candidate_of": prev["_rid"],
                        "title_jaccard": round(sim, 4),
                        "reason": "High title similarity with author/year conflict; retained for screening",
                    })
                    break

        if doi:
            seen_doi[doi] = rid
        if pmid:
            seen_pmid[pmid] = rid
        if arxiv:
            seen_arxiv[arxiv] = rid
        if norm_title and year is not None:
            seen_title_year[(norm_title, year)] = rid

        unique_records.append(rec)

    return by_database, unique_records, duplicates, ambiguous_duplicates


def run_screening(payload, auto_apply_rules=False):
    """Run deduplication, two-stage screening accounting, and PRISMA 2020 flow calculation."""
    if not isinstance(payload, dict):
        raise ValueError("Input payload must be a JSON object")

    case_id = str(payload.get("case_id") or "").strip()
    research_question = str(payload.get("research_question") or "").strip()
    pico, question_framework = _extract_question_framework(payload)
    eligibility = payload.get("eligibility_criteria") if isinstance(payload.get("eligibility_criteria"), dict) else {}
    criteria_version = str(eligibility.get("version") or payload.get("protocol_version") or "v1.0").strip()
    search_strategy = payload.get("search_strategy") if isinstance(payload.get("search_strategy"), dict) else {}
    review_mode = str(payload.get("review_mode") or "full_review").strip().lower()
    if review_mode not in REVIEW_MODES:
        raise ValueError("Invalid review_mode %r; must be one of %s" % (review_mode, sorted(REVIEW_MODES)))

    declared_criteria = set(_criterion_lookup(eligibility).keys())

    raw_records = payload.get("records")
    records_missing = raw_records is None
    if raw_records is None:
        raw_records = []
    elif not isinstance(raw_records, list):
        raise ValueError("records must be a list when provided")

    decision_index = {}
    for dec in payload.get("screening_decisions") or []:
        if isinstance(dec, dict) and is_non_empty_str(dec.get("record_id")):
            decision_index[dec["record_id"].strip()] = dec

    by_database, unique_records, duplicates, ambiguous_duplicates = _deduplicate_records(raw_records)

    # Two-stage screening
    screening_log = []
    excluded_stage1_reasons = Counter()
    excluded_stage2_reasons = Counter()
    disagreements = []
    criterion_conflicts = []
    undeclared_criteria = []
    missing_full_texts = []
    included_by_study = {}
    included_order = []

    ta_in = ta_out = ta_pending = 0
    ft_not_retrieved = ft_in = ft_out = ft_pending = 0

    for rec in unique_records:
        rid = rec["_rid"]
        study_id = str(rec.get("study_id") or rid).strip()
        scr = rec.get("screening") if isinstance(rec.get("screening"), dict) else {}
        if not scr and rid in decision_index:
            scr = decision_index[rid]

        ta_raw = scr.get("title_abstract")
        if not isinstance(ta_raw, dict) and auto_apply_rules:
            ta_raw = _auto_evaluate_record(rec, eligibility)
        ta = _reconcile_stage(ta_raw, fallback_decision="pending")
        if ta["decision"] not in TA_DECISIONS:
            raise ValueError("Invalid title_abstract decision %r for %s" % (ta["decision"], rid))

        if ta["criterion_conflict"]:
            criterion_conflicts.append({"record_id": rid, "stage": "title_abstract", "detail": ta["criterion_conflict"]})
        if ta["disagreement"]:
            disagreements.append({
                "record_id": rid,
                "stage": "title_abstract",
                "reviewer_a": ta["reviewer_a"],
                "reviewer_b": ta["reviewer_b"],
                "resolved": not ta["unresolved_disagreement"],
                "adjudication_note": ta["adjudication_note"],
            })

        ft_status = str(rec.get("full_text_status") or "available").strip().lower()
        ft_raw = scr.get("full_text")
        ft = None
        final_status = None

        if ta["decision"] == "exclude":
            ta_out += 1
            reason_key = ta["criterion_id"] or ta["reason"] or "unspecified_stage1_exclusion"
            excluded_stage1_reasons[reason_key] += 1
            final_status = "excluded_title_abstract"
        elif ta["decision"] == "pending":
            ta_pending += 1
            final_status = "pending_title_abstract"
        else:
            # Passed Stage 1 -> sought for full-text retrieval
            ta_in += 1
            ft = _reconcile_stage(ft_raw, fallback_decision="pending")

            if ft["decision"] == "not_retrieved" or (
                ft_status in UNAVAILABLE_STATUSES and ft["decision"] in {"pending", "not_retrieved"}
            ):
                ft["decision"] = "not_retrieved"
                if not ft["reason"]:
                    ft["reason"] = "Full text unavailable (full_text_status=%s)" % ft_status
                ft_not_retrieved += 1
                final_status = "full_text_not_retrieved"
                missing_full_texts.append({
                    "record_id": rid,
                    "study_id": study_id,
                    "title": rec.get("title") or "",
                    "full_text_status": ft_status,
                    "reason": ft["reason"],
                    "source_locator": rec.get("source_locator") or ft["locator"] or "",
                })
            else:
                if ft["decision"] not in FT_DECISIONS:
                    raise ValueError("Invalid full_text decision %r for %s" % (ft["decision"], rid))
                if ft_status in UNAVAILABLE_STATUSES and ft["decision"] in {"include", "exclude"}:
                    raise ValueError(
                        "Record %s has full_text_status=%r and cannot be %sd at full-text stage; use 'not_retrieved'"
                        % (rid, ft_status, ft["decision"])
                    )
                if ft["criterion_conflict"]:
                    criterion_conflicts.append({"record_id": rid, "stage": "full_text", "detail": ft["criterion_conflict"]})
                if ft["disagreement"]:
                    disagreements.append({
                        "record_id": rid,
                        "stage": "full_text",
                        "reviewer_a": ft["reviewer_a"],
                        "reviewer_b": ft["reviewer_b"],
                        "resolved": not ft["unresolved_disagreement"],
                        "adjudication_note": ft["adjudication_note"],
                    })

                if ft["decision"] == "include":
                    ft_in += 1
                    final_status = "included"
                    loc = rec.get("source_locator") or ft["locator"] or ""
                    if study_id not in included_by_study:
                        included_order.append(study_id)
                        included_by_study[study_id] = {
                            "study_id": study_id,
                            "record_id": rid,
                            "report_ids": [rid],
                            "title": rec.get("title") or "",
                            "authors": rec.get("authors") or [],
                            "year": rec["_year"],
                            "doi": rec["_doi"] or None,
                            "pmid": rec["_pmid"] or None,
                            "source_db": rec["_db"],
                            "study_type": rec.get("study_type") or "",
                            "publication_status": str(
                                rec.get("publication_status") or ("preprint" if rec["_is_preprint"] else "published")
                            ).strip().lower(),
                            "source_locator": loc,
                            "secondary_locators": [],
                        }
                    else:
                        existing = included_by_study[study_id]
                        existing["report_ids"].append(rid)
                        if loc and loc != existing["source_locator"] and loc not in existing["secondary_locators"]:
                            existing["secondary_locators"].append(loc)
                elif ft["decision"] == "exclude":
                    ft_out += 1
                    reason_key = ft["criterion_id"] or ft["reason"] or "unspecified_stage2_exclusion"
                    excluded_stage2_reasons[reason_key] += 1
                    final_status = "excluded_full_text"
                else:
                    ft_pending += 1
                    final_status = "pending_full_text"

        # Determine primary exclusion fields & trace declared criteria
        excl_reason = ""
        excl_criterion = ""
        if final_status == "excluded_title_abstract":
            excl_reason = ta["reason"]
            excl_criterion = ta["criterion_id"]
        elif final_status == "excluded_full_text" and ft is not None:
            excl_reason = ft["reason"]
            excl_criterion = ft["criterion_id"]
        elif final_status == "full_text_not_retrieved" and ft is not None:
            excl_reason = ft["reason"]
            excl_criterion = ft["criterion_id"] or "RETRIEVAL_UNAVAILABLE"

        if declared_criteria and excl_criterion and excl_criterion != "RETRIEVAL_UNAVAILABLE":
            tokens = [t.strip() for t in excl_criterion.replace(";", ",").split(",") if t.strip()]
            unknown = [t for t in tokens if t not in declared_criteria]
            if unknown:
                undeclared_criteria.append({"record_id": rid, "unknown_criteria": unknown})

        screening_log.append({
            "record_id": rid,
            "study_id": study_id,
            "title": rec.get("title") or "",
            "year": rec["_year"],
            "source_db": rec["_db"],
            "source_locator": rec.get("source_locator") or "",
            "full_text_status": ft_status,
            "stage1_title_abstract": ta,
            "stage2_full_text": ft,
            "final_status": final_status,
            "exclusion_criterion_id": excl_criterion,
            "exclusion_reason": excl_reason,
        })

    included_studies = [included_by_study[sid] for sid in included_order]

    n_identified = len(raw_records)
    n_duplicates = len(duplicates)
    n_screened = len(unique_records)
    n_sought = ta_in
    n_assessed = n_sought - ft_not_retrieved
    n_studies_included = len(included_studies)
    n_reports_included = ft_in

    prisma_flow = {
        "records_identified": n_identified,
        "by_database": dict(sorted(by_database.items())),
        "duplicates_removed": n_duplicates,
        "records_screened": n_screened,
        "title_abstract_included": ta_in,
        "title_abstract_excluded": ta_out,
        "title_abstract_pending": ta_pending,
        "exclusion_reasons_stage1": dict(sorted(excluded_stage1_reasons.items())),
        "reports_sought_for_retrieval": n_sought,
        "reports_not_retrieved": ft_not_retrieved,
        "reports_assessed_for_eligibility": n_assessed,
        "studies_included": n_studies_included,
        "reports_of_included_studies": n_reports_included,
        "full_text_excluded": ft_out,
        "full_text_pending": ft_pending,
        "exclusion_reasons_stage2": dict(sorted(excluded_stage2_reasons.items())),
    }

    unresolved_disagreements = sum(1 for d in disagreements if not d["resolved"])
    limits = []
    if review_mode == "prospective_protocol":
        limits.append(
            "Prospective review protocol only; database screening has not been executed and global completeness is not claimed."
        )
    elif records_missing:
        limits.append("No bibliographic records supplied (records missing); PRISMA screening not executed.")
    elif n_identified == 0:
        queries = search_strategy.get("queries") or []
        if queries:
            limits.append("Executed search queries returned 0 records; verify query bounds vs export completeness.")
        else:
            limits.append("Zero records and zero queries supplied.")
    else:
        queries = search_strategy.get("queries") or []
        if queries and all(isinstance(q, dict) and is_finite_number(q.get("hits")) for q in queries):
            q_hits = int(sum(q["hits"] for q in queries))
            if q_hits != n_identified:
                limits.append(
                    "Search query hits sum (%d) differs from supplied records_identified (%d); verify export completeness."
                    % (q_hits, n_identified)
                )

    if missing_full_texts:
        limits.append(
            "%d report(s) passed title/abstract screening but lacked retrievable full text; excluded from synthesis and tracked separately."
            % len(missing_full_texts)
        )
    if unresolved_disagreements:
        limits.append("%d dual-reviewer disagreement(s) remain unadjudicated." % unresolved_disagreements)
    if ta_pending or ft_pending:
        limits.append(
            "%d record(s) remain pending screening decision (stage1=%d, stage2=%d)."
            % (ta_pending + ft_pending, ta_pending, ft_pending)
        )
    if ambiguous_duplicates:
        limits.append(
            "%d near-duplicate pair(s) showed author/year conflict and were retained for manual check."
            % len(ambiguous_duplicates)
        )
    if undeclared_criteria:
        limits.append(
            "%d excluded record(s) referenced criterion IDs not declared in eligibility_criteria."
            % len(undeclared_criteria)
        )

    preprint_included = [s["study_id"] for s in included_studies if s.get("publication_status") == "preprint"]
    if preprint_included:
        limits.append(
            "Included non-peer-reviewed preprint(s) %s; interpret findings with appropriate certainty downgrade."
            % preprint_included
        )

    return {
        "case_id": case_id,
        "review_mode": review_mode,
        "research_question": research_question,
        "pico": pico,
        "question_framework": question_framework,
        "protocol_version": criteria_version,
        "search_strategy": search_strategy,
        "eligibility_criteria": eligibility,
        "prisma_flow": prisma_flow,
        "duplicates": duplicates,
        "ambiguous_duplicates": ambiguous_duplicates,
        "screening_log": screening_log,
        "included_studies": included_studies,
        "unverified_or_missing_full_texts": missing_full_texts,
        "disagreements": disagreements,
        "unresolved_disagreements": unresolved_disagreements,
        "criterion_conflicts": criterion_conflicts,
        "undeclared_criteria": undeclared_criteria,
        "records_missing": records_missing,
        "strict_retrieval": bool(payload.get("strict_retrieval") or payload.get("full_text_required_for_all")),
        "change_records": list(payload.get("change_records") or []),
        "contract_fields": dict(payload.get("contract_fields") or payload.get("extra_fields") or {}),
        "extra_evidence": list(payload.get("extra_evidence") or []),
        "limits": limits,
    }


def main(argv=None):
    configure_stdio()
    ap = argparse.ArgumentParser(description="Deterministic PRISMA 2020 screening & flow counter")
    ap.add_argument("input_json", help="Input screening JSON bundle")
    ap.add_argument("--out", required=True, help="Output screening JSON path")
    ap.add_argument(
        "--auto-apply-rules",
        action="store_true",
        help="Evaluate declarative eligibility rules for records without explicit decisions",
    )
    args = ap.parse_args(argv)
    try:
        payload = load_json(args.input_json)
        out = run_screening(payload, auto_apply_rules=args.auto_apply_rules)
        write_json(args.out, out)
    except (OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    pf = out["prisma_flow"]
    print(
        "SCREENING_OK: identified=%d dup=%d screened=%d ta_in=%d not_retrieved=%d ft_assessed=%d included=%d"
        % (
            pf["records_identified"],
            pf["duplicates_removed"],
            pf["records_screened"],
            pf["title_abstract_included"],
            pf["reports_not_retrieved"],
            pf["reports_assessed_for_eligibility"],
            pf["studies_included"],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
