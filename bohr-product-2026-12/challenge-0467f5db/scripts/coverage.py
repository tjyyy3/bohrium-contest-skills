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
import html
import json
import math
import os
import re
import sys
import unicodedata

sys.dont_write_bytecode = True

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

UNAVAILABLE_REASONS = {
    "retracted", "withdrawn", "unavailable_fulltext", "cannot_access_fulltext",
    "full_text_unavailable", "fulltext_unavailable", "no_access", "paywalled",
    "permission_denied", "撤稿", "已撤稿", "无法获取全文", "权限不足", "无权限",
}
UNAVAILABLE_SUBSTRINGS = ("retracted", "withdrawn", "撤稿")
WINDOW_RE = re.compile(r"(\d{4})\s*[-–~至到]\s*(\d{4})")
WINDOW_GE_RE = re.compile(r"(?:>=|≥|since|from|after)\s*(\d{4})", re.IGNORECASE)
WINDOW_LE_RE = re.compile(r"(?:<=|≤|until|to|before)\s*(\d{4})", re.IGNORECASE)
WINDOW_SINGLE_RE = re.compile(r"^\s*(\d{4})\s*$")
DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/\S+$")
ARXIV_DOI_RE = re.compile(r"^10\.48550/arxiv\.(.+)$", re.IGNORECASE)
ARXIV_ID_RE = re.compile(r"^(?:(?:https?://)?arxiv\.org/(?:abs|pdf)/)?(?:arxiv:)?([a-z\-]+/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?$", re.IGNORECASE)
PMCID_RE = re.compile(r"(?:https?://(?:www\.)?ncbi\.nlm\.nih\.gov/pmc/articles/|https?://europepmc\.org/article/pmc/)?(pmc\d+)/?$", re.IGNORECASE)
BLOCK_TAG_RE = re.compile(r"</?(?:p|jats:p|br|div|sec|jats:sec|title|jats:title|li|tr|td)\b[^>]*>", re.IGNORECASE)
INLINE_TAG_RE = re.compile(r"<[^>]+>")
QUERY_SYNTAX_TAG_RE = re.compile(r"\[[a-z]{1,8}\]|\b(?:ti|ab|tiab|ts|au|kw|ak|py|so|title-abs-key)\s*[:=]", re.IGNORECASE)
CORPORATE_WORDS = {
    "group", "consortium", "collaboration", "organization", "organisation",
    "committee", "society", "institute", "institution", "association",
    "foundation", "network", "team", "study", "panel", "board", "task", "force",
    "center", "centre", "ministry", "department", "project", "initiative", "working",
}
SURNAME_PARTICLES = {"de", "del", "della", "der", "den", "di", "da", "dos", "das", "la", "le", "van", "von", "zu", "st", "el", "al", "bin", "ibn"}
SOURCE_ALIASES = {
    "epmc": "europepmc",
    "wos": "webofscience",
    "s2": "semanticscholar",
    "gs": "googlescholar",
}
RANK_AMBIGUOUS = 99
STOPWORDS_AND_BOOL = {
    "and", "or", "not", "near", "adj", "a", "an", "the", "of", "in", "on",
    "for", "to", "with", "by", "from", "at", "as", "is", "are", "was", "were",
    "using", "via", "based", "into", "over", "under", "between",
}


def norm_doi(v):
    s = str(v or "").strip()
    if not s:
        return ""
    s = re.sub(r"(?i)^doi:\s*", "", s)
    s = re.sub(r"(?i)^https?://(?:dx\.)?doi\.org/", "", s)
    s = re.sub(r"(?i)^doi:\s*", "", s)
    s = re.sub(r"(?i)%2f", "/", s)
    return s.strip().lower().strip(".,;)]\"'")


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
    if not s:
        return ""
    s = re.sub(r"(?i)^https?://pubmed\.ncbi\.nlm\.nih\.gov/", "", s)
    s = re.sub(r"(?i)^pmid[:\s]*", "", s)
    return s.strip().strip("/.,;")


def pmid_of(d):
    """PMID of a reference item or record: top-level pmid/PMID or identifiers.pmid."""
    if not isinstance(d, dict):
        return ""
    v = d.get("pmid") or d.get("PMID")
    ids = d.get("identifiers")
    if not v and isinstance(ids, dict):
        v = ids.get("pmid") or ids.get("PMID")
    return norm_pmid(v)


def norm_pmcid(v):
    s = str(v or "").strip().strip(".,;)")
    if not s:
        return ""
    m = PMCID_RE.match(s)
    if m:
        return m.group(1).upper()
    s2 = re.sub(r"(?i)^pmcid[:\s]*", "", s).strip()
    return s2.upper() if re.fullmatch(r"(?i)pmc\d+", s2) else ""


def pmcid_of(d):
    if not isinstance(d, dict):
        return ""
    v = d.get("pmcid") or d.get("PMCID") or d.get("pmc_id")
    ids = d.get("identifiers")
    if not v and isinstance(ids, dict):
        v = ids.get("pmcid") or ids.get("PMCID") or ids.get("pmc_id")
    return norm_pmcid(v)


def norm_arxiv(v):
    s = str(v or "").strip().strip(".,;)]")
    if not s:
        return ""
    m = ARXIV_ID_RE.match(s)
    return m.group(1).lower() if m else ""


def arxiv_of(d):
    if not isinstance(d, dict):
        return ""
    for k in ("arxiv_id", "arxiv", "arXiv", "eprint"):
        v = d.get(k)
        if v:
            na = norm_arxiv(v)
            if na:
                return na
    ids = d.get("identifiers")
    if isinstance(ids, dict):
        for k in ("arxiv_id", "arxiv", "arXiv"):
            v = ids.get(k)
            if v:
                na = norm_arxiv(v)
                if na:
                    return na
    doi = doi_of(d)
    if doi:
        m = ARXIV_DOI_RE.match(doi)
        if m:
            na = norm_arxiv(m.group(1))
            if na:
                return na
    return ""


def strip_markup(v):
    s = str(v or "")
    if "<" in s:
        s = BLOCK_TAG_RE.sub(" ", s)
        s = INLINE_TAG_RE.sub("", s)
    if "&" in s:
        s = html.unescape(s)
    return s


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
    s = unicodedata.normalize("NFKD", strip_markup(v))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return " ".join(s.split())


def title_tokens(v):
    s = norm_title(v)
    out = set()
    for part in s.split():
        for m in re.finditer(r"[0-9a-z]+|[\u4e00-\u9fff]+", part):
            seg = m.group(0)
            if "\u4e00" <= seg[0] <= "\u9fff":
                if len(seg) == 1:
                    out.add(seg)
                else:
                    for i in range(len(seg) - 1):
                        out.add(seg[i : i + 2])
            else:
                out.add(seg)
    return out


def content_tokens(v):
    toks = title_tokens(v)
    filtered = {t for t in toks if t not in STOPWORDS_AND_BOOL and len(t) > 1}
    return filtered or toks


def query_tokens(v):
    cleaned = QUERY_SYNTAX_TAG_RE.sub(" ", str(v or ""))
    return content_tokens(cleaned)


def norm_source(s):
    key = re.sub(r"[\s_\-]+", "", str(s or "").strip().lower())
    return SOURCE_ALIASES.get(key, key)


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _is_initial_tok(tok):
    return bool(re.fullmatch(r"(?:[A-Z]\.?){1,3}", tok))


def _is_corporate_name(s):
    toks = set(re.findall(r"[a-z]+", s.lower()))
    return len(toks) >= 2 and bool(toks & CORPORATE_WORDS)


def _author_surname(name):
    s = unicodedata.normalize("NFKD", str(name or "")).strip()
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).strip().strip(".")
    if not s:
        return ""
    if _is_corporate_name(s):
        return "corp:" + norm_title(s)
    if "," in s:
        family = s.split(",", 1)[0].strip()
        toks = re.findall(r"[0-9a-z\u4e00-\u9fff]+", family.lower())
        return toks[-1] if toks else ""
    parts = [p for p in re.split(r"\s+", s) if p]
    while len(parts) >= 2 and _is_initial_tok(parts[-1]) and len(parts[0].rstrip(".")) > 1:
        parts.pop()
    tok = parts[-1]
    toks = re.findall(r"[0-9a-z\u4e00-\u9fff]+", tok.lower())
    return toks[-1] if toks else ""


def _split_author_string(raw):
    s = str(raw or "").strip()
    if not s:
        return []
    if any(sep in s for sep in (";", "/", "|", "、", "；")):
        return [x.strip() for x in re.split(r"[;/|、；]", s) if x.strip()]
    if " and " in s.lower() and "," not in s:
        return [x.strip() for x in re.split(r"\s+and\s+", s, flags=re.IGNORECASE) if x.strip()]
    s = s.replace("，", ",")
    if "," not in s:
        return [s]
    chunks = [c.strip() for c in s.split(",") if c.strip()]
    if len(chunks) == 1:
        return chunks
    if len(chunks) == 2:
        c0, c1 = chunks[0], chunks[1]
        c0_parts = c0.split()
        c1_parts = c1.split()
        c0_cjk = bool(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", c0))
        c1_cjk = bool(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", c1))
        if c0_cjk and c1_cjk:
            return [c0, c1]
        if len(c0_parts) >= 2 and _is_initial_tok(c0_parts[-1].rstrip(".")) and len(c1_parts) >= 2:
            return [c0, c1]
        c0_has_particle = any(p.lower() in SURNAME_PARTICLES for p in c0_parts)
        if len(c0_parts) >= 2 and len(c1_parts) >= 2 and not c0_has_particle and not _is_initial_tok(c1_parts[0].rstrip(".")):
            return [c0, c1]
        return [s]
    # 3+ comma-separated chunks: distinguish "Smith, J., Lee, K." vs "Smith J, Lee K, Chen W."
    if len(chunks) % 2 == 0 and all(
        re.fullmatch(r"(?:[A-Za-z]\.?(?:\s*[-.]?\s*[A-Za-z]\.?)*)", chunks[i])
        for i in range(1, len(chunks), 2)
    ):
        return [chunks[i] + ", " + chunks[i + 1] for i in range(0, len(chunks), 2)]
    out = []
    for c in chunks:
        if " and " in c.lower():
            out.extend(x.strip() for x in re.split(r"\s+and\s+", c, flags=re.IGNORECASE) if x.strip())
        else:
            out.append(c)
    return out


def last_names(authors):
    out = set()
    if isinstance(authors, dict):
        if isinstance(authors.get("author"), list):
            authors = authors["author"]
        else:
            authors = [authors]
    elif isinstance(authors, str):
        authors = _split_author_string(authors)
    if not isinstance(authors, (list, tuple)):
        return out
    for a in authors:
        if isinstance(a, dict):
            coll = a.get("collectiveName") or a.get("literal")
            if isinstance(coll, str) and coll.strip():
                ln = "corp:" + norm_title(coll)
            else:
                fam = a.get("family") or a.get("last_name") or a.get("lastName") or a.get("surname")
                if isinstance(fam, str) and fam.strip():
                    ln = _author_surname(fam + ",")
                else:
                    nm = a.get("name") or a.get("full_name") or a.get("fullName") or ""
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
    for k in ("authors", "author", "authorList", "authorString", "creators"):
        v = d.get(k)
        if v is not None and v != "" and v != []:
            return v
    return []


def int_year(v):
    """Leading four-digit year as int, or None ("2018a" -> 2018, "in press" -> None)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            return None
        return int(v)
    m = re.search(r"\d{4}", str(v))
    return int(m.group(0)) if m else None


def year_of(d):
    if not isinstance(d, dict):
        return None
    fallback = None
    for k in ("year", "pubYear", "publication_year", "pub_year", "firstPublicationDate", "publicationDate", "pub_date", "date"):
        v = d.get(k)
        if v is not None and str(v).strip() != "":
            if int_year(v) is not None:
                return v
            if fallback is None:
                fallback = v
    for k in ("issued", "published-print", "published-online", "published", "created"):
        blk = d.get(k)
        if isinstance(blk, dict):
            dp = blk.get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                if int_year(dp[0][0]) is not None:
                    return dp[0][0]
    return fallback


def round_of(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    s = str(v).strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        m = re.fullmatch(r"(?i)(?:r|round|iter|iteration|pass)[_\-\s]*(\d+)", s) or re.fullmatch(r"第\s*(\d+)\s*轮", s)
        return int(m.group(1)) if m else None


def obj_round(obj):
    if not isinstance(obj, dict):
        return None
    for k in ("round", "search_round", "iteration", "pass"):
        r = round_of(obj.get(k))
        if r is not None:
            return r
    if obj.get("is_supplementary") is True:
        return 2
    st = str(obj.get("stage") or obj.get("phase") or obj.get("type") or "").strip().lower()
    if st in {"supplementary", "supplement", "followup", "follow_up", "补检", "补充检索"}:
        return 2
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


def _aux_text(item):
    parts = []
    for k in ("abstract", "abstractText", "keywords", "mesh_terms", "subjects"):
        v = item.get(k)
        if isinstance(v, list):
            parts.extend(str(x) for x in v if x)
        elif v:
            parts.append(str(v))
    kl = item.get("keywordList")
    if isinstance(kl, dict) and isinstance(kl.get("keyword"), list):
        parts.extend(str(x) for x in kl["keyword"] if x)
    return " ".join(parts)


def match_method(item, rec, title_threshold, cached):
    """Match one record to one reference item.

    Returns (method, rank, score) or None.  Lower rank is stronger:
    0 doi, 1 pmid, 2 pmcid, 3 arxiv, 4 exact title, 5 fuzzy title,
    RANK_AMBIGUOUS near title with author/year conflict (never counted as a hit).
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
    pmcid = pmcid_of(item)
    rpmcid = pmcid_of(rec)
    if pmcid and rpmcid and pmcid == rpmcid:
        return "pmcid", 2, 1.0
    arx = arxiv_of(item)
    rarx = arxiv_of(rec)
    if arx and rarx and arx == rarx:
        return "arxiv", 3, 1.0
    rtitle_raw = title_of(rec)
    rtitle = norm_title(rtitle_raw)
    iy = int_year(year)
    ry = int_year(year_of(rec))
    ymatch = iy is None or ry is None or abs(iy - ry) <= 1
    ra = last_names(authors_of(rec))
    amatch = (not la) or (not ra) or bool(la & ra)
    id_conflict = (
        bool(doi and rdoi and DOI_VALID_RE.match(doi) and DOI_VALID_RE.match(rdoi) and doi != rdoi)
        or bool(pmid and rpmid and pmid != rpmid)
    )
    if tkey and rtitle == tkey:
        if id_conflict or (len(itoks) <= 3 and not (ymatch and amatch)):
            return "title_exact", RANK_AMBIGUOUS, 1.0
        return "title_exact", 4, 1.0
    if not itoks or not rtitle:
        return None
    j = jaccard(itoks, title_tokens(rtitle_raw))
    if j < title_threshold:
        return None
    if ymatch and amatch and not id_conflict:
        return "title_fuzzy(%.2f)" % j, 5, j
    return "title_fuzzy(%.2f)" % j, RANK_AMBIGUOUS, j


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
    abs_tokens = content_tokens(_aux_text(item))

    if ambiguous_info:
        rec, score, method = ambiguous_info
        rec_id = rec.get("id") or rec.get("record_id") or rec.get("rec_id")
        doi, rdoi = doi_of(item), doi_of(rec)
        pmid, rpmid = pmid_of(item), pmid_of(rec)
        if doi and rdoi and DOI_VALID_RE.match(doi) and DOI_VALID_RE.match(rdoi) and doi != rdoi:
            ev = "存在标题匹配候选记录=%s（%s，query=%s），但 DOI 冲突（参考=%s vs 记录=%s），需人工裁决" % (
                rec_id, method, rec.get("query_id") or rec.get("query"), doi, rdoi)
        elif pmid and rpmid and pmid != rpmid:
            ev = "存在标题匹配候选记录=%s（%s，query=%s），但 PMID 冲突（参考=%s vs 记录=%s），需人工裁决" % (
                rec_id, method, rec.get("query_id") or rec.get("query"), pmid, rpmid)
        else:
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
            indexed_by = [s.strip() for s in re.split(r"[,;/|]", indexed_by) if s.strip()]
        norm_idx = {norm_source(s) for s in indexed_by if str(s).strip()}
        queried_sources = [str(q.get("source")).strip() for q in queries if q.get("source")]
        norm_queried = {norm_source(s) for s in queried_sources if norm_source(s)}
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
    declared_fields = [qfields.get(q.get("id") or q.get("query_id")) for q in queries]
    title_only_fields = {"title", "ti", "title_only"}
    all_title_only = bool(declared_fields) and all(f in title_only_fields for f in declared_fields)
    if all_title_only:
        venue_f = str(item.get("venue_field") or "").lower()
        q_terms_in_abs = set()
        for q in queries:
            qt = query_tokens(query_expr(q)) | content_tokens(q.get("keywords") or "")
            q_terms_in_abs |= (qt & abs_tokens) - item_tokens
        qids_desc = ",".join(str(q.get("id") or q.get("query_id")) for q in queries[:6])
        if venue_f in {"abstract", "keywords", "keyword", "fulltext", "mesh"}:
            findings.append((
                "field_restriction",
                "条目仅出现在 %s 字段；全部查询（%s）仅检索 title 字段" % (item.get("venue_field"), qids_desc),
            ))
        elif q_terms_in_abs:
            findings.append((
                "field_restriction",
                "查询词项 %s 仅命中条目的 abstract/keywords（未出现在 title），而全部查询（%s）仅检索 title 字段" % (sorted(q_terms_in_abs)[:6], qids_desc),
            ))

    # 4) query term gap: NO query shares a content token with the item title
    if queries and item_tokens:
        overlapping = [q for q in queries if (query_tokens(query_expr(q)) | content_tokens(q.get("keywords") or "")) & item_tokens]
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


def _extract_ref_items(cfg):
    raw_ref = cfg.get("reference_set")
    if isinstance(raw_ref, dict):
        for k in ("items", "references", "papers", "documents", "records"):
            if isinstance(raw_ref.get(k), list):
                return raw_ref, raw_ref[k]
        for k in ("reference_items", "references", "known_references", "gold_set"):
            if isinstance(cfg.get(k), list):
                return raw_ref, cfg[k]
        return raw_ref, []
    if isinstance(raw_ref, list):
        return {}, raw_ref
    for k in ("reference_items", "references", "known_references", "gold_set"):
        if isinstance(cfg.get(k), list):
            return {}, cfg[k]
    return {}, []


def _extract_records(cfg):
    for k in ("records", "search_records", "retrieved_records", "results", "hits"):
        if k in cfg:
            raw = cfg.get(k)
            if raw is None:
                return True, []
            if isinstance(raw, list):
                return False, [r for r in raw if isinstance(r, dict)]
            return False, []
    return True, []


def _is_unavailable_item(it):
    if it.get("eligible") is False:
        return True
    if bool(it.get("retracted")) or bool(it.get("is_retracted")):
        return True
    if it.get("eligible") is True:
        return False
    for field in ("reason", "availability", "status", "retraction_status"):
        val = str(it.get(field) or "").strip().lower()
        if not val or val == "not_available_metadata_only":
            continue
        if val in UNAVAILABLE_REASONS or any(sub in val for sub in UNAVAILABLE_SUBSTRINGS):
            return True
    return False


def build(cfg, material_id="case.json"):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    ref, items = _extract_ref_items(cfg)
    records_missing_key, records = _extract_records(cfg)
    raw_queries = cfg.get("queries") if "queries" in cfg else cfg.get("search_queries")
    queries = [q for q in raw_queries if isinstance(q, dict)] if isinstance(raw_queries, list) else []
    opts = cfg.get("options") if isinstance(cfg.get("options"), dict) else {}
    title_threshold = float(opts.get("title_jaccard", 0.85))
    if not math.isfinite(title_threshold) or not (0.0 < title_threshold <= 1.0):
        raise ValueError("options.title_jaccard must be in (0, 1]")
    include_unavail = bool(opts.get("include_unavailable_in_denominator", False))
    limits = [str(x) for x in cfg.get("limits", []) if str(x).strip()] if isinstance(cfg.get("limits"), list) else []
    qfields = {}
    qinfo = {}
    qorder = {}
    norm_queries = []
    dup_qids = []
    for i, q in enumerate(queries):
        q_copy = dict(q)
        qid = str(q_copy.get("id") or q_copy.get("query_id") or ("Q-%d" % (i + 1))).strip()
        q_copy["id"] = qid
        norm_queries.append(q_copy)
        qfields[qid] = str(q_copy.get("field") or "").strip().lower()
        if qid not in qinfo:
            qinfo[qid] = q_copy
            qorder[qid] = i
        else:
            dup_qids.append(qid)
        q_err = q_copy.get("error") or q_copy.get("failure")
        q_st = str(q_copy.get("status") or "").strip().lower()
        if q_err:
            limits.append("query %s (%s) reported error: %s" % (qid, q_copy.get("source") or "unknown", q_err))
        elif q_st in {"timeout", "error", "failed", "rate_limited", "permission_denied", "truncated", "partial"}:
            limits.append("query %s (%s) reported status=%s" % (qid, q_copy.get("source") or "unknown", q_st))
        if q_copy.get("truncated") is True and q_st != "truncated":
            limits.append("query %s (%s) results truncated" % (qid, q_copy.get("source") or "unknown"))
    queries = norm_queries
    if dup_qids:
        limits.append("duplicate query_id(s) in queries: %s" % ",".join(sorted(set(dup_qids))))
    # effective round of every query: the query's own round, or the largest round
    # seen on its records; queries and records without a round count as round 1
    eff_round = {qid: obj_round(q) for qid, q in qinfo.items()}
    unknown_qids = {}
    unattributed_records = 0
    missing_rec_ids = 0
    norm_records = []
    for r_idx, rec in enumerate(records):
        rec_copy = dict(rec)
        if not str(rec_copy.get("id") or rec_copy.get("record_id") or rec_copy.get("rec_id") or "").strip():
            rec_copy["id"] = "REC-%d" % (r_idx + 1)
            missing_rec_ids += 1
        elif not rec_copy.get("id"):
            rec_copy["id"] = str(rec_copy.get("record_id") or rec_copy.get("rec_id")).strip()
        qid = str(rec_copy.get("query_id") or rec_copy.get("query") or "").strip()
        if not qid:
            qid = "(unattributed)"
            unattributed_records += 1
            rec_copy["query_id"] = qid
        rnd = obj_round(rec_copy)
        if qid not in eff_round:
            prev = unknown_qids.get(qid)
            if prev is None or (rnd is not None and rnd > prev):
                unknown_qids[qid] = rnd
        elif rnd is not None and (eff_round[qid] is None or rnd > eff_round[qid]):
            eff_round[qid] = rnd
        norm_records.append(rec_copy)
    records = norm_records
    if missing_rec_ids:
        limits.append("assigned fallback record_id for %d record(s) missing id" % missing_rec_ids)
    for qid, rnd in list(unknown_qids.items()):
        eff_round[qid] = rnd
    for qid, rnd in eff_round.items():
        if rnd is None:
            eff_round[qid] = 1
    if unknown_qids:
        limits.append("%d 个 query_id（%s）只出现在记录中、不在 queries 里，按其记录的 round 计入（缺省为首轮）" % (len(unknown_qids), ",".join(sorted(unknown_qids))))
    if unattributed_records:
        limits.append("%d 条检索记录缺少 query_id，已标记为 (unattributed)" % unattributed_records)
    # dedup reference set (check all identifiers + title/year, respecting conflicting explicit DOIs/PMIDs)
    seen_ids, seen_id_keys, seen_title_key, unique, duplicates = set(), set(), {}, [], []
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
        pmcid = pmcid_of(it_copy)
        arx = arxiv_of(it_copy)
        tkey = norm_title(title_of(it_copy))
        yval = int_year(year_of(it_copy))
        ykey = str(yval) if yval is not None else ""
        if rid in seen_ids:
            duplicates.append({"id": rid, "reason": "duplicate id"})
            continue
        id_keys = []
        if doi:
            id_keys.append("doi:" + doi)
        if pmid:
            id_keys.append("pmid:" + pmid)
        if pmcid:
            id_keys.append("pmcid:" + pmcid)
        if arx:
            id_keys.append("arxiv:" + arx)
        ty_key = ("title:" + tkey + ":" + ykey) if tkey else ""
        if any(k in seen_id_keys for k in id_keys):
            duplicates.append({"id": rid, "reason": "duplicate identifier/title+year"})
            seen_ids.add(rid)
            continue
        if ty_key and ty_key in seen_title_key:
            prev_doi, prev_pmid = seen_title_key[ty_key]
            doi_conflict = bool(doi and prev_doi and doi != prev_doi)
            pmid_conflict = bool(pmid and prev_pmid and pmid != prev_pmid)
            if not doi_conflict and not pmid_conflict:
                duplicates.append({"id": rid, "reason": "duplicate identifier/title+year"})
                seen_ids.add(rid)
                continue
        seen_ids.add(rid)
        seen_id_keys.update(id_keys)
        if ty_key and ty_key not in seen_title_key:
            seen_title_key[ty_key] = (doi, pmid)
        unique.append(it_copy)
    if missing_ref_ids:
        limits.append("assigned fallback reference_id for %d reference item(s) missing id" % missing_ref_ids)
    # identify unavailable
    excluded, excluded_reason, eligible = [], {}, []
    for it in unique:
        rid = str(it.get("id") or it.get("reference_id"))
        reason = str(it.get("reason") or it.get("availability") or it.get("status") or "").strip()
        is_unavail = _is_unavailable_item(it)
        if is_unavail and not include_unavail:
            r_text = reason or ("retracted" if (it.get("retracted") or it.get("is_retracted")) else "eligible=false")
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
            if rank == RANK_AMBIGUOUS:
                if ambiguous is None or score > ambiguous[1]:
                    ambiguous = (rec, score, method)
                continue
            qid = str(rec.get("query_id") or rec.get("query") or "(unattributed)").strip()
            rec_rnd = obj_round(rec)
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
            doi_i, doi_r = doi_of(it), doi_of(rec)
            pmid_i, pmid_r = pmid_of(it), pmid_of(rec)
            if (doi_i and doi_r and doi_i != doi_r) or (pmid_i and pmid_r and pmid_i != pmid_r):
                conflict_lbl = "identifier (DOI/PMID) conflict"
            else:
                conflict_lbl = "author/year conflict"
            hit_matrix.append({"reference_id": rid, "status": "ambiguous", "matched_record_id": None, "match_method": method,
                               "evidence": "candidate record=%s but %s; needs adjudication" % (rec.get("id") or rec.get("record_id"), conflict_lbl)})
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
    all_qids_ordered = list(dict.fromkeys(
        [str(q.get("id") or q.get("query_id") or ("Q-%d" % (i + 1))).strip() for i, q in enumerate(queries)]
        + sorted(unknown_qids)
    ))
    per_query = []
    for qid in all_qids_ordered:
        q = qinfo.get(qid, {})
        recs = [r for r in records if str(r.get("query_id") or r.get("query") or "(unattributed)").strip() == qid]
        got = per_query_covered.get(qid, set())
        pq_row = {"query_id": qid, "round": eff_round.get(qid, 1), "expression": query_expr(q), "field": q.get("field"), "time_window": q.get("time_window"),
                  "source": q.get("source"), "n_records": len(recs), "covered_reference_items": len(got),
                  "new_vs_baseline": len(got - base_ids),
                  "coverage": (len(got) / denom) if computable else None}
        if q.get("status"):
            pq_row["status"] = q.get("status")
        if q.get("error") or q.get("failure"):
            pq_row["error"] = q.get("error") or q.get("failure")
        per_query.append(pq_row)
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
        rec_rnd = obj_round(rec)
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
        "matching_rule": {"identifier": "DOI/PMID/PMCID/arXiv exact", "title": "normalized exact (HTML/JATS stripped); fuzzy jaccard>=%.2f (CJK bigrams) with year(<=1) and author last-name overlap" % title_threshold,
                          "ambiguous": "near title with author/year conflict requires adjudication",
                          "attribution": "earliest round, then doi > pmid > pmcid > arxiv > exact title > fuzzy title; all matching records kept in hit_matrix[].all_matches",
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
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
