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
WINDOW_GE_RE = re.compile(r"(?:>=|≥|since|from|after)\s*(\d{4})", re.IGNORECASE)
WINDOW_LE_RE = re.compile(r"(?:<=|≤|until|to|before)\s*(\d{4})", re.IGNORECASE)
WINDOW_SINGLE_RE = re.compile(r"^\s*(\d{4})\s*$")
DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/\S+$")
STOPWORDS_AND_BOOL = {
    "and", "or", "not", "near", "adj", "a", "an", "the", "of", "in", "on",
    "for", "to", "with", "by", "from", "at", "as", "is", "are", "was", "were",
    "using", "via", "based", "into", "over", "under", "between",
}


def norm_doi(v):
    s = str(v or "").strip().lower()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    return s.strip().strip('.,;')


def doi_of(d):
    if not isinstance(d, dict):
        return ""
    v = d.get("doi") or d.get("DOI")
    ids = d.get("identifiers")
    if not v and isinstance(ids, dict):
        v = ids.get("doi") or ids.get("DOI")
    return norm_doi(v)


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


def title_of(d):
    if not isinstance(d, dict):
        return ""
    t = d.get("title")
    if isinstance(t, list):
        for x in t:
            if isinstance(x, str) and x.strip():
                return x
        return ""
    return t if isinstance(t, str) else str(t or "")


def norm_title(v):
    s = unicodedata.normalize("NFKD", str(v or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return " ".join(s.split())


def title_tokens(v):
    return set(norm_title(v).split())


def content_tokens(v):
    toks = title_tokens(v)
    filtered = {t for t in toks if t not in STOPWORDS_AND_BOOL and len(t) > 1}
    return filtered or toks


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _author_surname(name):
    s = unicodedata.normalize("NFKD", name).strip()
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).strip()
    if not s:
        return ""
    if "," in s:
        family = s.split(",", 1)[0].strip()
        toks = re.findall(r"[0-9a-z\u4e00-\u9fff]+", family.lower())
        return toks[-1] if toks else ""
    parts = [p for p in re.split(r"\s+", s) if p]
    if len(parts) >= 2 and re.fullmatch(r"[A-Z]{1,3}\.?", parts[-1]) and len(parts[0].rstrip(".")) > 1:
        tok = parts[0]
    else:
        tok = parts[-1]
    toks = re.findall(r"[0-9a-z\u4e00-\u9fff]+", tok.lower())
    return toks[-1] if toks else ""


def last_names(authors):
    out = set()
    if isinstance(authors, str):
        if any(sep in authors for sep in (";", "/", "|")):
            authors = re.split(r"[;/|]", authors)
        elif " and " in authors.lower():
            authors = re.split(r"\s+and\s+", authors, flags=re.IGNORECASE)
        else:
            authors = [authors]
    if not isinstance(authors, (list, tuple)):
        return out
    for a in authors:
        if isinstance(a, dict):
            fam = a.get("family") or a.get("last_name") or a.get("surname")
            if isinstance(fam, str) and fam.strip():
                ln = _author_surname(fam + ",")
            else:
                nm = a.get("name") or a.get("full_name") or ""
                ln = _author_surname(nm) if isinstance(nm, str) else ""
        elif isinstance(a, str):
            ln = _author_surname(a)
        else:
            continue
        if ln:
            out.add(ln)
    return out


def authors_of(d):
    if not isinstance(d, dict):
        return []
    return d.get("authors") if d.get("authors") is not None else (d.get("author") if d.get("author") is not None else d.get("authorString"))


def int_year(v):
    """Leading four-digit year as int, or None ("2018a" -> 2018, "in press" -> None)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"\d{4}", str(v))
    return int(m.group(0)) if m else None


def year_of(d):
    if not isinstance(d, dict):
        return None
    for k in ("year", "pubYear", "publication_year"):
        if d.get(k) is not None:
            return d.get(k)
    for k in ("issued", "published-print", "published-online", "published"):
        blk = d.get(k)
        if isinstance(blk, dict):
            dp = blk.get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                return dp[0][0]
    return None


def round_of(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def years(query):
    raw = str(query.get("time_window") or "").strip()
    if not raw:
        return None
    m = WINDOW_RE.search(raw)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return min(a, b), max(a, b)
    m = WINDOW_GE_RE.search(raw)
    if m:
        return int(m.group(1)), 9999
    m = WINDOW_LE_RE.search(raw)
    if m:
        return 0, int(m.group(1))
    m = WINDOW_SINGLE_RE.match(raw)
    if m:
        y = int(m.group(1))
        return y, y
    return None


def query_expr(query):
    return str(query.get("expression") or query.get("query") or query.get("query_expression") or "")


def match_method(item, rec, title_threshold, cached):
    """Match one record to one reference item.

    Returns (method, rank, score) or None.  Lower rank is stronger:
    0 doi, 1 pmid, 2 exact title, 3 fuzzy title, 4 near title with author/year
    conflict (ambiguous, never counted as a hit).
    """
    itoks, tkey, la, year = cached
    doi = doi_of(item)
    rdoi = doi_of(rec)
    if doi and rdoi and doi == rdoi:
        return "doi", 0, 1.0
    pmid = pmid_of(item)
    rpmid = pmid_of(rec)
    if pmid and rpmid and pmid == rpmid:
        return "pmid", 1, 1.0
    rtitle_raw = title_of(rec)
    rtitle = norm_title(rtitle_raw)
    iy = int_year(year)
    ry = int_year(year_of(rec))
    ymatch = iy is None or ry is None or abs(iy - ry) <= 1
    ra = last_names(authors_of(rec))
    amatch = (not la) or (not ra) or bool(la & ra)
    if tkey and rtitle == tkey:
        if len(itoks) <= 3 and not (ymatch and amatch):
            return "title_exact", 4, 1.0
        return "title_exact", 2, 1.0
    if not itoks or not rtitle:
        return None
    j = jaccard(itoks, title_tokens(rtitle_raw))
    if j < title_threshold:
        return None
    if ymatch and amatch:
        return "title_fuzzy(%.2f)" % j, 3, j
    return "title_fuzzy(%.2f)" % j, 4, j


def classify(item, queries, records, title_j, qfields, ambiguous_info=None):
    """Return (primary_class, evidence, secondary_classes).

    Evidence always names query/field/window/source when available.
    Order follows the explanatory power for an omission: ambiguous candidate
    conflict, source indexing, time window, field restriction, query term gap,
    and identifier anomaly.
    """
    year = int_year(year_of(item))
    raw_title = title_of(item)
    item_tokens = content_tokens(raw_title)
    abs_text = " ".join(str(x) for x in (item.get("abstract") or "", item.get("abstractText") or "", item.get("keywords") or "") if x)
    abs_tokens = content_tokens(abs_text)

    if ambiguous_info:
        rec, score, method = ambiguous_info
        rec_id = rec.get("id") or rec.get("record_id")
        ev = (
            "存在高度相似候选记录=%s（%s，query=%s），但作者/年份冲突（参考=%s/%s vs 记录=%s/%s），需人工裁决"
            % (rec_id, method, rec.get("query_id") or rec.get("query"), year, sorted(last_names(authors_of(item))),
               int_year(year_of(rec)), sorted(last_names(authors_of(rec))))
        )
        return "inconclusive", ev, []

    findings = []
    # 1) source not indexed, if item declares indexed_by
    indexed_by = item.get("indexed_by") or item.get("sources")
    if isinstance(indexed_by, (list, str)) and indexed_by:
        if isinstance(indexed_by, str):
            indexed_by = [s.strip() for s in indexed_by.split(",") if s.strip()]
        norm_idx = {str(s).strip().lower() for s in indexed_by if str(s).strip()}
        queried_sources = [str(q.get("source")).strip() for q in queries if q.get("source")]
        norm_queried = {s.lower() for s in queried_sources}
        if norm_queried and not (norm_idx & norm_queried):
            findings.append((
                "source_not_indexed",
                "研究条目声明来源索引=%s；已查询来源=%s，均未覆盖该条目" % (sorted(map(str, indexed_by)), sorted(set(queried_sources))),
            ))

    # 2) time window cut
    windows = []
    missing_window_qids = []
    for q in queries:
        qid = q.get("id") or q.get("query_id")
        w = years(q)
        if w:
            windows.append((w, qid))
        else:
            missing_window_qids.append(qid)
    if year is not None and windows and not missing_window_qids and all(year < w[0] or year > w[1] for w, _ in windows):
        desc = ", ".join("%s(%s-%s)" % (qid, w[0], w[1]) for w, qid in windows[:4])
        findings.append(("time_window_cut", "条目的年份=%s 落在所有查询时间窗之外（查询窗口：%s）" % (year, desc)))

    # 3) field restriction: all queries restrict to title while item matches abstract/keywords or declares venue_field
    declared_fields = [qfields.get(q.get("id") or q.get("query_id")) for q in queries if (q.get("id") or q.get("query_id"))]
    title_only_fields = {"title", "ti", "title_only"}
    all_title_only = bool(declared_fields) and all(f in title_only_fields for f in declared_fields)
    if all_title_only:
        venue_f = str(item.get("venue_field") or "").lower()
        q_terms_in_abs = set()
        for q in queries:
            qt = content_tokens(query_expr(q)) | content_tokens(q.get("keywords") or "")
            q_terms_in_abs |= (qt & abs_tokens) - item_tokens
        if venue_f in {"abstract", "keywords", "keyword", "fulltext", "mesh"}:
            findings.append((
                "field_restriction",
                "条目仅出现在 %s 字段；全部查询（%s）仅检索 title 字段" % (item.get("venue_field"), ",".join(str(q.get("id") or q.get("query_id")) for q in queries)),
            ))
        elif q_terms_in_abs:
            findings.append((
                "field_restriction",
                "查询词项 %s 仅命中条目的 abstract/keywords（未出现在 title），而全部查询仅检索 title 字段" % sorted(q_terms_in_abs)[:6],
            ))

    # 4) query term gap: NO query shares a content token with the item title
    if queries and item_tokens:
        overlapping = [q for q in queries if (content_tokens(query_expr(q)) | content_tokens(q.get("keywords") or "")) & item_tokens]
        if not overlapping:
            q0 = queries[0]
            findings.append((
                "query_term_gap",
                "全部 %d 条查询的表达式与条目标题没有共同词元（例如 query %s 表达式=%r，字段=%s，时间窗=%s，来源=%s）" % (
                    len(queries), q0.get("id") or q0.get("query_id"), query_expr(q0), q0.get("field"), q0.get("time_window"), q0.get("source")),
            ))

    # 5) identifier anomaly
    doi = doi_of(item)
    has_doi_key = any(k.lower() == "doi" for k in item.keys())
    if has_doi_key and not doi and not norm_title(raw_title):
        findings.append(("identifier_anomaly", "条目标识与标题均缺失或格式异常"))
    elif doi and not DOI_VALID_RE.match(doi):
        findings.append(("identifier_anomaly", "条目 DOI 格式异常：%r" % (item.get("doi") or item.get("DOI"))))
    elif item.get("identifier_conflict"):
        findings.append(("identifier_anomaly", "输入标注标识冲突：%s" % item.get("identifier_conflict")))

    if findings:
        primary_cls, primary_ev = findings[0]
        secondary = [c for c, _ in findings[1:]]
        return primary_cls, primary_ev, secondary
    return "inconclusive", "现有查询/字段/时间窗/来源元数据不足以归因；需补充该条目的查询级命中日志或来源索引记录", []


def build(cfg, material_id="case.json"):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    raw_ref = cfg.get("reference_set")
    if isinstance(raw_ref, dict):
        ref = raw_ref
        items = ref.get("items") if isinstance(ref.get("items"), list) else cfg.get("reference_items")
    elif isinstance(raw_ref, list):
        ref = {}
        items = raw_ref
    else:
        ref = {}
        items = cfg.get("reference_items")
    if not isinstance(items, list):
        items = []
    raw_records = cfg.get("records")
    records_missing_key = ("records" not in cfg) or (raw_records is None)
    records = [r for r in raw_records if isinstance(r, dict)] if isinstance(raw_records, list) else []
    queries = [q for q in cfg.get("queries") if isinstance(q, dict)] if isinstance(cfg.get("queries"), list) else []
    opts = cfg.get("options") if isinstance(cfg.get("options"), dict) else {}
    title_threshold = float(opts.get("title_jaccard", 0.85))
    if not (0.0 < title_threshold <= 1.0):
        raise ValueError("options.title_jaccard must be in (0, 1]")
    include_unavail = bool(opts.get("include_unavailable_in_denominator", False))
    limits = []
    qfields = {}
    qinfo = {}
    qorder = {}
    for i, q in enumerate(queries):
        qid = str(q.get("id") or q.get("query_id") or ("Q-%d" % (i + 1))).strip()
        qfields[qid] = str(q.get("field") or "").strip().lower()
        if qid not in qinfo:
            qinfo[qid] = q
            qorder[qid] = i
    # effective round of every query: the query's own round, or the largest round
    # seen on its records; queries and records without a round count as round 1
    eff_round = {qid: round_of(q.get("round")) for qid, q in qinfo.items()}
    unknown_qids = {}
    unattributed_records = 0
    norm_records = []
    for r_idx, rec in enumerate(records):
        rec_copy = dict(rec)
        if not str(rec_copy.get("id") or rec_copy.get("record_id") or "").strip():
            rec_copy["id"] = "REC-%d" % (r_idx + 1)
            limits.append("assigned fallback record_id %s for record missing id" % rec_copy["id"])
        qid = str(rec_copy.get("query_id") or rec_copy.get("query") or "").strip()
        if not qid:
            qid = "(unattributed)"
            unattributed_records += 1
            rec_copy["query_id"] = qid
        rnd = round_of(rec_copy.get("round"))
        if qid not in eff_round:
            prev = unknown_qids.get(qid)
            if prev is None or (rnd is not None and rnd > prev):
                unknown_qids[qid] = rnd
        elif rnd is not None and (eff_round[qid] is None or rnd > eff_round[qid]):
            eff_round[qid] = rnd
        norm_records.append(rec_copy)
    records = norm_records
    for qid, rnd in list(unknown_qids.items()):
        eff_round[qid] = rnd
    for qid, rnd in eff_round.items():
        if rnd is None:
            eff_round[qid] = 1
    if unknown_qids:
        limits.append("%d 个 query_id（%s）只出现在记录中、不在 queries 里，按其记录的 round 计入（缺省为首轮）" % (len(unknown_qids), ",".join(sorted(unknown_qids))))
    if unattributed_records:
        limits.append("%d 条检索记录缺少 query_id，已标记为 (unattributed)" % unattributed_records)
    # dedup reference set
    seen_ids, seen_key, unique, duplicates = set(), set(), [], []
    missing_ref_ids = 0
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            limits.append("skipped non-object reference item")
            continue
        it_copy = dict(it)
        rid = str(it_copy.get("id") or it_copy.get("reference_id") or "").strip()
        if not rid:
            rid = "REF-%d" % (idx + 1)
            it_copy["id"] = rid
            missing_ref_ids += 1
        doi = doi_of(it_copy)
        pmid = pmid_of(it_copy)
        tkey = norm_title(title_of(it_copy))
        yval = int_year(year_of(it_copy))
        ykey = str(yval) if yval is not None else ""
        if rid in seen_ids:
            duplicates.append({"id": rid, "reason": "duplicate id"})
            continue
        key = ("doi:" + doi) if doi else (("pmid:" + pmid) if pmid else (("title:" + tkey + ":" + ykey) if tkey else ""))
        if key and key in seen_key:
            duplicates.append({"id": rid, "reason": "duplicate identifier/title+year"})
            seen_ids.add(rid)
            continue
        seen_ids.add(rid)
        if key:
            seen_key.add(key)
        unique.append(it_copy)
    if missing_ref_ids:
        limits.append("assigned fallback reference_id for %d reference item(s) missing id" % missing_ref_ids)
    # identify unavailable
    excluded, excluded_reason, eligible = [], {}, []
    for it in unique:
        rid = str(it.get("id") or it.get("reference_id"))
        reason = str(it.get("reason") or it.get("availability") or "").strip()
        is_unavail = (it.get("eligible") is False) or (reason.lower() in UNAVAILABLE_REASONS) or bool(it.get("retracted"))
        if is_unavail and not include_unavail:
            r_text = reason or "eligible=false"
            excluded.append({"id": rid, "reason": r_text})
            excluded_reason[rid] = r_text
        else:
            eligible.append(it)
    retrieval_missing = records_missing_key or (not records and not queries)
    # match every eligible item against every record
    hit_matrix, matched_ids, matched_meta = [], {}, {}
    per_query_covered = {}
    covering_rounds = {}
    ambiguous_by_rid = {}
    record_to_ref_ids = {}
    for it in unique:
        rid = str(it.get("id") or it.get("reference_id"))
        if rid in excluded_reason:
            hit_matrix.append({"reference_id": rid, "status": "unavailable", "matched_record_id": None, "match_method": None, "evidence": "excluded from denominator: %s" % excluded_reason[rid]})
            continue
        if retrieval_missing:
            hit_matrix.append({"reference_id": rid, "status": "unmatched", "matched_record_id": None, "match_method": None, "evidence": "not evaluated: retrieval records missing"})
            continue
        raw_t = title_of(it)
        cached = (title_tokens(raw_t), norm_title(raw_t), last_names(authors_of(it)), year_of(it))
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
            qid = str(rec.get("query_id") or rec.get("query") or "(unattributed)").strip()
            rec_rnd = round_of(rec.get("round"))
            rnd = rec_rnd if rec_rnd is not None else eff_round.get(qid, 1)
            hits.append((rnd, rank, order, rec, method, qid))
        if hits:
            hits.sort(key=lambda h: (h[0], h[1], h[2]))
            rnd, rank, order, rec, method, qid = hits[0]
            rec_id = rec.get("id") or rec.get("record_id")
            matched_ids[rid] = rec_id
            matched_meta[rid] = rec
            all_matches = []
            for h in hits:
                h_rec_id = h[3].get("id") or h[3].get("record_id")
                per_query_covered.setdefault(h[5], set()).add(rid)
                covering_rounds.setdefault(rid, set()).add(h[0])
                record_to_ref_ids.setdefault(h_rec_id, set()).add(rid)
                all_matches.append({"record_id": h_rec_id, "query_id": h[5], "round": h[0], "match_method": h[4]})
            hit_matrix.append({"reference_id": rid, "status": "matched", "matched_record_id": rec_id,
                               "match_method": method, "query_id": qid, "round": rnd, "all_matches": all_matches,
                               "evidence": "record=%s query=%s round=%s source=%s; %d matching record(s) from %d query(ies)" % (
                                   rec_id, qid, rnd, rec.get("source"), len(hits), len({h[5] for h in hits}))})
        elif ambiguous:
            rec, score, method = ambiguous
            ambiguous_by_rid[rid] = ambiguous
            hit_matrix.append({"reference_id": rid, "status": "ambiguous", "matched_record_id": None, "match_method": method,
                               "evidence": "candidate record=%s but author/year conflict; needs adjudication" % (rec.get("id") or rec.get("record_id"))})
        else:
            hit_matrix.append({"reference_id": rid, "status": "unmatched", "matched_record_id": None, "match_method": None, "evidence": "no record matched by doi/pmid/title rules"})
    denom = len(eligible)
    numer = len(matched_ids)
    computable = bool(denom) and not retrieval_missing
    coverage = (numer / denom) if computable else None
    # baseline: eligible items returned by any round-1 query
    base_ids = {rid for rid, rounds in covering_rounds.items() if min(rounds) <= 1}
    baseline_coverage = (len(base_ids) / denom) if computable else None
    missed = []
    if not retrieval_missing:
        for it in eligible:
            rid = str(it.get("id") or it.get("reference_id"))
            if rid in matched_ids:
                continue
            cls, ev, sec = classify(it, queries, records, title_threshold, qfields, ambiguous_by_rid.get(rid))
            entry = {"reference_id": rid, "classification": cls, "evidence": ev, "title": title_of(it) or None, "year": year_of(it)}
            if sec:
                entry["secondary_classifications"] = sec
            missed.append(entry)
    # per query: every eligible reference item this query returned (declared + unlisted queries)
    all_qids_ordered = [str(q.get("id") or q.get("query_id") or ("Q-%d" % (i + 1))).strip() for i, q in enumerate(queries)]
    for qid in sorted(unknown_qids):
        if qid not in all_qids_ordered:
            all_qids_ordered.append(qid)
    per_query = []
    for qid in all_qids_ordered:
        q = qinfo.get(qid, {})
        recs = [r for r in records if str(r.get("query_id") or r.get("query") or "(unattributed)").strip() == qid]
        got = per_query_covered.get(qid, set())
        per_query.append({"query_id": qid, "round": eff_round.get(qid, 1), "expression": query_expr(q), "field": q.get("field"), "time_window": q.get("time_window"),
                          "source": q.get("source"), "n_records": len(recs), "covered_reference_items": len(got),
                          "new_vs_baseline": len(got - base_ids),
                          "coverage": (len(got) / denom) if computable else None})
    # supplementary rounds (round > 1), in round order: newly covered = items no earlier query returned
    covered = set(base_ids)
    supp_qids = sorted((qid for qid, rnd in eff_round.items() if rnd > 1), key=lambda k: (eff_round[k], qorder.get(k, len(qorder))))
    supp = []
    for qid in supp_qids:
        q = qinfo.get(qid, {})
        recs = [r for r in records if str(r.get("query_id") or r.get("query") or "(unattributed)").strip() == qid]
        got = per_query_covered.get(qid, set())
        new = got - covered
        covered |= got
        supp.append({"query_id": qid, "round": eff_round[qid], "expression": query_expr(q), "field": q.get("field"), "time_window": q.get("time_window"),
                     "source": q.get("source"), "n_records": len(recs), "covered_reference_items": len(got),
                     "already_covered": len(got) - len(new), "newly_covered": len(new), "newly_covered_ids": sorted(new),
                     "marginal_gain": (len(new) / denom) if computable else None,
                     "coverage_after": (len(covered) / denom) if computable else None,
                     "stop_reason": "no new coverage in this query" if not new else "recorded per supplied query"})
    after_coverage = (len(covered) / denom) if computable else None
    # candidates: all matching records marked in_reference_set, sorted reference-hit first
    candidates = []
    for orig_idx, rec in enumerate(records):
        rid = rec.get("id") or rec.get("record_id")
        ref_hits = sorted(record_to_ref_ids.get(rid, set()))
        in_ref = bool(ref_hits)
        missing_meta = [
            f for f, v in (
                ("doi", doi_of(rec)),
                ("title", title_of(rec)),
                ("authors", authors_of(rec)),
                ("year", year_of(rec)),
                ("source", rec.get("source")),
            )
            if not v
        ]
        qid = rec.get("query_id") or rec.get("query")
        rec_rnd = round_of(rec.get("round"))
        rnd = rec_rnd if rec_rnd is not None else eff_round.get(str(qid or ""), 1)
        candidates.append((
            0 if in_ref else 1,
            rnd,
            orig_idx,
            {
                "record_id": rid,
                "title": title_of(rec) or None,
                "doi": doi_of(rec) or None,
                "year": year_of(rec),
                "source": rec.get("source"),
                "query_id": qid,
                "in_reference_set": in_ref,
                "matched_reference_ids": ref_hits,
                "missing_metadata": missing_meta,
                "relevance_basis": ("matched reference set (%s)" % ",".join(ref_hits)) if in_ref else "returned by query; not matched to frozen reference set",
            },
        ))
    candidates.sort(key=lambda x: (x[0], x[1], x[2]))
    candidates = [x[3] for x in candidates]
    if not items:
        limits.append("reference set missing or empty: denominator and coverage cannot be computed")
    elif not denom:
        limits.append("reference set has 0 eligible items after exclusions: denominator=0 and coverage cannot be computed")
    if retrieval_missing and items:
        limits.append("retrieval records missing: reference-set statistics computed, coverage marked missing (null)")
    elif not records:
        limits.append("no search records returned for supplied queries: coverage=0.0 reflects zero hits; verify whether queries returned 0 records or retrieval export is missing")
    if any(m["classification"] == "inconclusive" for m in missed):
        limits.append("some omissions are inconclusive: insufficient query/field/time/source metadata or unresolved ambiguity")
    result = {
        "case_id": cfg.get("case_id"),
        "research_question": cfg.get("research_question"),
        "reference_set": {"n_items": len(unique), "n_eligible": denom, "n_excluded": len(excluded), "excluded": excluded,
                          "duplicates": duplicates, "frozen_version": cfg.get("frozen_version") or ref.get("version"),
                          "source": cfg.get("reference_source") or ref.get("source")},
        "matching_rule": {"identifier": "DOI/PMID exact", "title": "normalized exact; fuzzy jaccard>=%.2f with year(<=1) and author last-name overlap" % title_threshold,
                          "ambiguous": "near title with author/year conflict requires adjudication",
                          "attribution": "earliest round, then doi > pmid > exact title > fuzzy title; all matching records kept in hit_matrix[].all_matches",
                          "supplemental_gain": "items returned by the query that no earlier-round query returned (independent of record order)",
                          "candidate_sorting": "in_reference_set first, then round, then input order"},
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
