#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reference-set coverage and omission analysis.

Usage: python -B scripts/coverage.py config.json --out analysis.json
Config (all data comes from the input; no network):
{
  "case_id": "...", "research_question": "...",
  "frozen_version": "v1",
  "reference_set": {"items": [...], "source": "..."}   # or top-level reference_items
  "records": [...], "queries": [...],
  "options": {"title_jaccard": 0.85, "include_unavailable_in_denominator": false}
}
Reference item: {"id","doi","pmid","title","authors","year","eligible","reason"}
Record: {"id","doi","pmid","title","authors","year","source","query_id","round"}
Query:  {"id","expression","field","time_window","source","round"}

Rounds: queries (or records) with round > 1 are supplementary searches.  The
baseline counts every eligible item returned by any round-1 query.  For each
supplementary query, in round order, "newly_covered" counts the items it
returned that no earlier query had returned; this never depends on the order
of the records list.  An item returned by several queries is attributed to the
earliest round (ties: doi, pmid, exact title, fuzzy title) and all of its
matching records are listed in hit_matrix[].all_matches.
"""
import argparse
import json
import os
import re
import sys
import unicodedata

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

UNAVAILABLE_REASONS = {"retracted", "unavailable_fulltext", "cannot_access_fulltext", "no_access", "撤稿", "无法获取全文", "权限不足"}
WINDOW_RE = re.compile(r"(\d{4})\s*[-–~至到]\s*(\d{4})")


def norm_doi(v):
    s = str(v or "").strip().lower()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    return s.strip().strip('.,;')


def norm_pmid(v):
    s = str(v or "").strip()
    s = re.sub(r"(?i)^pmid[:\s]*", "", s)
    return s.strip()


def pmid_of(d):
    """PMID of a reference item or record: top-level pmid/PMID or identifiers.pmid."""
    if not isinstance(d, dict):
        return ""
    v = d.get("pmid") or d.get("PMID")
    ids = d.get("identifiers")
    if not v and isinstance(ids, dict):
        v = ids.get("pmid") or ids.get("PMID")
    return norm_pmid(v)


def norm_title(v):
    s = unicodedata.normalize("NFKD", str(v or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return " ".join(s.split())


def title_tokens(v):
    return set(norm_title(v).split())


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def last_names(authors):
    out = set()
    if isinstance(authors, str):
        authors = re.split(r"[;,/|]", authors)
    if not isinstance(authors, (list, tuple)):
        return out
    for a in authors:
        if not isinstance(a, str):
            continue
        s = unicodedata.normalize("NFKD", a).strip()
        s = "".join(ch for ch in s if not unicodedata.combining(ch)).strip()
        if s:
            out.add(s.split()[-1].lower())
    return out


def int_year(v):
    """Leading four-digit year as int, or None ("2018a" -> 2018, "in press" -> None)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"\d{4}", str(v))
    return int(m.group(0)) if m else None


def round_of(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def years(query):
    m = WINDOW_RE.search(str(query.get("time_window") or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def query_expr(query):
    return str(query.get("expression") or query.get("query") or query.get("query_expression") or "")


def match_method(item, rec, title_threshold, cached):
    """Match one record to one reference item.

    Returns (method, rank, score) or None.  Lower rank is stronger:
    0 doi, 1 pmid, 2 exact title, 3 fuzzy title, 4 near title with author/year
    conflict (ambiguous, never counted as a hit).
    """
    itoks, tkey, la, year = cached
    doi = norm_doi(item.get("doi"))
    rdoi = norm_doi(rec.get("doi"))
    if doi and rdoi and doi == rdoi:
        return "doi", 0, 1.0
    pmid = pmid_of(item)
    rpmid = pmid_of(rec)
    if pmid and rpmid and pmid == rpmid:
        return "pmid", 1, 1.0
    rtitle = norm_title(rec.get("title"))
    if tkey and rtitle == tkey:
        return "title_exact", 2, 1.0
    if not itoks or not rtitle:
        return None
    j = jaccard(itoks, title_tokens(rec.get("title")))
    if j < title_threshold:
        return None
    iy = int_year(year)
    ry = int_year(rec.get("year"))
    ymatch = iy is None or ry is None or abs(iy - ry) <= 1
    ra = last_names(rec.get("authors"))
    amatch = (not la) or (not ra) or bool(la & ra)
    if ymatch and amatch:
        return "title_fuzzy(%.2f)" % j, 3, j
    return "title_fuzzy(%.2f)" % j, 4, j


def classify(item, queries, records, title_j, qfields):
    """Return (classification, evidence). Evidence always names query/field/window/source when available.

    Order follows the explanatory power for an omission: which source was
    searched, which window and field the queries used, which terms they
    contain, and only then whether the item's own identifiers are malformed.
    """
    year = int_year(item.get("year"))
    item_tokens = title_tokens(item.get("title"))
    # 1) source not indexed, if item declares indexed_by
    indexed_by = item.get("indexed_by") or item.get("sources")
    if isinstance(indexed_by, (list, str)) and indexed_by:
        if isinstance(indexed_by, str):
            indexed_by = [s.strip() for s in indexed_by.split(",") if s.strip()]
        queried_sources = {str(q.get("source")) for q in queries if q.get("source")}
        if queried_sources and not (set(map(str, indexed_by)) & queried_sources):
            return "source_not_indexed", "研究条目声明来源索引=%s；已查询来源=%s，均未覆盖该条目" % (sorted(map(str, indexed_by)), sorted(queried_sources))
    # 2) time window cut
    windows = []
    for q in queries:
        w = years(q)
        if w:
            windows.append((w, q.get("id") or q.get("query_id")))
    if year is not None and windows and all(year < w[0] or year > w[1] for w, _ in windows):
        w, qid = windows[0]
        return "time_window_cut", "条目的年份=%s 落在所有查询时间窗之外（示例：query %s 窗口 %s-%s）" % (year, qid, w[0], w[1])
    # 3) field restriction: item only has abstract/keywords but queries search title only
    if str(item.get("venue_field") or "").lower() in {"abstract", "keywords", "keyword"} and all(qfields.get(q.get("id") or q.get("query_id")) == "title" for q in queries if q.get("id") or q.get("query_id")):
        return "field_restriction", "条目仅出现在 %s 字段；全部查询仅检索 title 字段" % item.get("venue_field")
    # 4) query term gap: NO query shares a title token with the item
    if queries and item_tokens:
        overlapping = [q for q in queries if (title_tokens(query_expr(q)) | title_tokens(q.get("keywords") or "")) & item_tokens]
        if not overlapping:
            q0 = queries[0]
            return "query_term_gap", "全部 %d 条查询的表达式与条目标题没有共同词元（例如 query %s 表达式=%r，字段=%s，时间窗=%s，来源=%s）" % (
                len(queries), q0.get("id") or q0.get("query_id"), query_expr(q0), q0.get("field"), q0.get("time_window"), q0.get("source"))
    # 5) identifier anomaly
    doi = norm_doi(item.get("doi"))
    if "doi" in [k.lower() for k in item.keys()] and not doi and not norm_title(item.get("title")):
        return "identifier_anomaly", "条目标识与标题均缺失或格式异常"
    if item.get("identifier_conflict"):
        return "identifier_anomaly", "输入标注标识冲突：%s" % item.get("identifier_conflict")
    return "inconclusive", "现有查询/字段/时间窗/来源元数据不足以归因；需补充该条目的查询级命中日志或来源索引记录"


def build(cfg, material_id="case.json"):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    ref = cfg.get("reference_set") if isinstance(cfg.get("reference_set"), dict) else {}
    items = ref.get("items") if isinstance(ref.get("items"), list) else cfg.get("reference_items")
    if not isinstance(items, list):
        items = []
    records = [r for r in cfg.get("records") if isinstance(r, dict)] if isinstance(cfg.get("records"), list) else []
    queries = [q for q in cfg.get("queries") if isinstance(q, dict)] if isinstance(cfg.get("queries"), list) else []
    opts = cfg.get("options") if isinstance(cfg.get("options"), dict) else {}
    title_threshold = float(opts.get("title_jaccard", 0.85))
    include_unavail = bool(opts.get("include_unavailable_in_denominator", False))
    limits = []
    qfields = {}
    qinfo = {}
    qorder = {}
    for i, q in enumerate(queries):
        qid = str(q.get("id") or q.get("query_id") or "")
        qfields[qid] = str(q.get("field") or "").lower()
        if qid and qid not in qinfo:
            qinfo[qid] = q
            qorder[qid] = i
    # effective round of every query: the query's own round, or the largest round
    # seen on its records; queries and records without a round count as round 1
    eff_round = {qid: round_of(q.get("round")) for qid, q in qinfo.items()}
    unknown_qids = {}
    for rec in records:
        qid = str(rec.get("query_id") or rec.get("query") or "")
        rnd = round_of(rec.get("round"))
        if qid not in eff_round:
            unknown_qids[qid] = rnd
        elif rnd and (eff_round[qid] is None or rnd > eff_round[qid]):
            eff_round[qid] = rnd
    for qid, rnd in list(unknown_qids.items()):
        eff_round[qid] = rnd
    for qid, rnd in eff_round.items():
        if rnd is None:
            eff_round[qid] = 1
    if unknown_qids:
        limits.append("%d 个 query_id（%s）只出现在记录中、不在 queries 里，按其记录的 round 计入（缺省为首轮）" % (len(unknown_qids), ",".join(sorted(unknown_qids))))
    # dedup reference set
    seen_ids, seen_key, unique, duplicates = set(), set(), [], []
    for it in items:
        if not isinstance(it, dict):
            limits.append("skipped non-object reference item")
            continue
        rid = str(it.get("id") or it.get("reference_id") or "").strip()
        doi = norm_doi(it.get("doi"))
        tkey = norm_title(it.get("title"))
        ykey = str(it.get("year") or "")
        if rid in seen_ids:
            duplicates.append({"id": rid, "reason": "duplicate id"})
            continue
        key = ("doi:" + doi) if doi else (("title:" + tkey + ":" + ykey) if tkey else "")
        if key and key in seen_key:
            duplicates.append({"id": rid, "reason": "duplicate identifier/title+year"})
            seen_ids.add(rid)
            continue
        seen_ids.add(rid)
        if key:
            seen_key.add(key)
        unique.append(it)
    # identify unavailable
    excluded, eligible = [], []
    for it in unique:
        reason = str(it.get("reason") or it.get("availability") or "").strip()
        is_unavail = (it.get("eligible") is False) or (reason.lower() in UNAVAILABLE_REASONS) or bool(it.get("retracted"))
        if is_unavail and not include_unavail:
            excluded.append({"id": it.get("id") or it.get("reference_id"), "reason": reason or "eligible=false"})
        else:
            eligible.append(it)
    # match every eligible item against every record
    hit_matrix, matched_ids, matched_meta = [], {}, {}
    per_query_covered = {}
    covering_rounds = {}
    for it in unique:
        rid = str(it.get("id") or it.get("reference_id") or "").strip()
        if any(str(e["id"]) == rid for e in excluded):
            hit_matrix.append({"reference_id": rid, "status": "unavailable", "matched_record_id": None, "match_method": None, "evidence": "excluded from denominator: %s" % next((e["reason"] for e in excluded if str(e["id"]) == rid), "")})
            continue
        cached = (title_tokens(it.get("title")), norm_title(it.get("title")), last_names(it.get("authors")), it.get("year"))
        hits = []
        ambiguous = None
        for order, rec in enumerate(records):
            m = match_method(it, rec, title_threshold, cached)
            if not m:
                continue
            method, rank, score = m
            if rank == 4:
                if ambiguous is None or score > ambiguous[1]:
                    ambiguous = (rec, score, method)
                continue
            qid = str(rec.get("query_id") or rec.get("query") or "")
            rnd = round_of(rec.get("round")) or eff_round.get(qid, 1)
            hits.append((rnd, rank, order, rec, method, qid))
        if hits:
            hits.sort(key=lambda h: (h[0], h[1], h[2]))
            rnd, rank, order, rec, method, qid = hits[0]
            rec_id = rec.get("id") or rec.get("record_id")
            matched_ids[rid] = rec_id
            matched_meta[rid] = rec
            all_matches = []
            for h in hits:
                per_query_covered.setdefault(h[5], set()).add(rid)
                covering_rounds.setdefault(rid, set()).add(h[0])
                all_matches.append({"record_id": h[3].get("id") or h[3].get("record_id"), "query_id": h[5], "round": h[0], "match_method": h[4]})
            hit_matrix.append({"reference_id": rid, "status": "matched", "matched_record_id": rec_id,
                               "match_method": method, "query_id": qid, "round": rnd, "all_matches": all_matches,
                               "evidence": "record=%s query=%s round=%s source=%s; %d matching record(s) from %d query(ies)" % (
                                   rec_id, qid, rnd, rec.get("source"), len(hits), len({h[5] for h in hits}))})
        elif ambiguous:
            rec, score, method = ambiguous
            hit_matrix.append({"reference_id": rid, "status": "ambiguous", "matched_record_id": None, "match_method": method,
                               "evidence": "candidate record=%s but author/year conflict; needs adjudication" % (rec.get("id") or rec.get("record_id"))})
        else:
            hit_matrix.append({"reference_id": rid, "status": "unmatched", "matched_record_id": None, "match_method": None, "evidence": "no record matched by doi/pmid/title rules"})
    denom = len(eligible)
    numer = len(matched_ids)
    coverage = (numer / denom) if denom else None
    # baseline: eligible items returned by any round-1 query
    base_ids = {rid for rid, rounds in covering_rounds.items() if min(rounds) <= 1}
    baseline_coverage = (len(base_ids) / denom) if denom else None
    missed = []
    for it in eligible:
        rid = str(it.get("id") or it.get("reference_id"))
        if rid in matched_ids:
            continue
        cls, ev = classify(it, queries, records, title_threshold, qfields)
        missed.append({"reference_id": rid, "classification": cls, "evidence": ev, "title": it.get("title"), "year": it.get("year")})
    # per query: every eligible reference item this query returned
    per_query = []
    for q in queries:
        qid = str(q.get("id") or q.get("query_id") or "")
        recs = [r for r in records if str(r.get("query_id") or r.get("query")) == qid]
        got = per_query_covered.get(qid, set())
        per_query.append({"query_id": qid, "round": eff_round.get(qid, 1), "expression": query_expr(q), "field": q.get("field"), "time_window": q.get("time_window"),
                          "source": q.get("source"), "n_records": len(recs), "covered_reference_items": len(got),
                          "new_vs_baseline": len(got - base_ids),
                          "coverage": (len(got) / denom) if denom else None})
    # supplementary rounds (round > 1), in round order: newly covered = items no earlier query returned
    covered = set(base_ids)
    supp_qids = sorted((qid for qid, rnd in eff_round.items() if rnd > 1), key=lambda k: (eff_round[k], qorder.get(k, len(qorder))))
    supp = []
    for qid in supp_qids:
        q = qinfo.get(qid, {})
        recs = [r for r in records if str(r.get("query_id") or r.get("query")) == qid]
        got = per_query_covered.get(qid, set())
        new = got - covered
        covered |= got
        supp.append({"query_id": qid, "round": eff_round[qid], "expression": query_expr(q), "field": q.get("field"), "time_window": q.get("time_window"),
                     "source": q.get("source"), "n_records": len(recs), "covered_reference_items": len(got),
                     "already_covered": len(got) - len(new), "newly_covered": len(new), "newly_covered_ids": sorted(new),
                     "marginal_gain": (len(new) / denom) if denom else None,
                     "coverage_after": (len(covered) / denom) if denom else None,
                     "stop_reason": "no new coverage in this query" if not new else "recorded per supplied query"})
    after_coverage = (len(covered) / denom) if denom else None
    # candidates
    candidates = []
    matched_records = set(matched_ids.values())
    for rec in records:
        rid = rec.get("id") or rec.get("record_id")
        candidates.append({"record_id": rid, "title": rec.get("title"), "doi": rec.get("doi"), "year": rec.get("year"),
                           "source": rec.get("source"), "query_id": rec.get("query_id") or rec.get("query"),
                           "in_reference_set": rid in matched_records,
                           "relevance_basis": "matched reference set" if rid in matched_records else "returned by query; not matched to frozen reference set"})
    if not items:
        limits.append("reference set missing or empty: denominator and coverage cannot be computed")
    if not records:
        limits.append("no search records provided: coverage numerator may be 0 because of missing evidence, not absence")
    if any(m["classification"] == "inconclusive" for m in missed):
        limits.append("some omissions are inconclusive: insufficient query/field/time/source metadata")
    result = {
        "case_id": cfg.get("case_id"),
        "research_question": cfg.get("research_question"),
        "reference_set": {"n_items": len(unique), "n_eligible": denom, "n_excluded": len(excluded), "excluded": excluded,
                          "duplicates": duplicates, "frozen_version": cfg.get("frozen_version") or ref.get("version"),
                          "source": cfg.get("reference_source") or ref.get("source")},
        "matching_rule": {"identifier": "DOI/PMID exact", "title": "normalized exact; fuzzy jaccard>=%.2f with year(<=1) and author last-name overlap" % title_threshold,
                          "ambiguous": "near title with author/year conflict requires adjudication",
                          "attribution": "earliest round, then doi > pmid > exact title > fuzzy title; all matching records kept in hit_matrix[].all_matches",
                          "supplemental_gain": "items returned by the query that no earlier-round query returned (independent of record order)"},
        "coverage": {"denominator": denom, "numerator": numer, "coverage": coverage, "omission_rate": (1 - coverage) if coverage is not None else None},
        "coverage_before_supplementary": {"numerator": len(base_ids), "coverage": baseline_coverage,
                                           "omission_rate": (1 - baseline_coverage) if baseline_coverage is not None else None},
        "supplementary": supp,
        "coverage_after_supplementary": {"numerator": len(covered), "coverage": after_coverage,
                                         "omission_rate": (1 - after_coverage) if after_coverage is not None else None},
        "per_query": per_query,
        "hit_matrix": hit_matrix,
        "missed_classification": missed,
        "residual_omissions": [m for m in missed if m["classification"] != "inconclusive"],
        "candidates": candidates,
        "limits": limits,
        "evidence": [{"material_id": material_id, "supports": "参考集、查询与检索记录均来自输入（sections: reference_set/queries/records）"}],
    }
    return result


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    try:
        with open(args.config, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        result = build(cfg, material_id=os.path.basename(args.config))
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
