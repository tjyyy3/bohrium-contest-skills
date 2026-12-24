#!/usr/bin/env python3
"""Database capability profiles, syntax-adapted query planning, and query auditing."""
import re
import sys

sys.dont_write_bytecode = True

DB_ALIASES = {
    "crossref": "crossref",
    "cr": "crossref",
    "europepmc": "europepmc",
    "europe_pmc": "europepmc",
    "epmc": "europepmc",
    "pubmed": "pubmed",
    "medline": "pubmed",
    "entrez": "pubmed",
    "arxiv": "arxiv",
    "openalex": "openalex",
    "oa": "openalex",
    "semanticscholar": "semanticscholar",
    "semantic_scholar": "semanticscholar",
    "s2": "semanticscholar",
    "publisher": "publisher",
}

DB_PROFILES = {
    "crossref": {
        "name": "Crossref",
        "supported_fields": ["title", "author", "doi", "journal", "year", "type"],
        "missing_typically": ["abstract"],
        "query_syntax": "REST params: query.bibliographic=..., query.title=..., filter=from-pub-date:YYYY,until-pub-date:YYYY",
        "pagination": "cursor or offset (rows<=1000)",
        "rate_limit": "Polite pool via mailto header; ~50 req/s",
    },
    "europepmc": {
        "name": "EuropePMC",
        "supported_fields": ["title", "author", "doi", "pmid", "pmcid", "abstract", "journal", "year", "type"],
        "missing_typically": [],
        "query_syntax": 'Boolean field tags: TITLE:"..." AND AUTH:"..." AND PUB_YEAR:[YYYY TO YYYY]',
        "pagination": "cursorMark (pageSize<=1000)",
        "rate_limit": "No strict key required; throttle ~5-10 req/s",
    },
    "pubmed": {
        "name": "PubMed",
        "supported_fields": ["title", "author", "doi", "pmid", "abstract", "journal", "year", "type"],
        "missing_typically": [],
        "query_syntax": 'Entrez tags: ("..."[tiab]) AND ("..."[au]) AND YYYY:YYYY[dp]',
        "pagination": "retstart/retmax (retmax<=10000 via E-utilities)",
        "rate_limit": "3 req/s without api_key; 10 req/s with api_key",
    },
    "arxiv": {
        "name": "arXiv",
        "supported_fields": ["title", "author", "arxiv", "abstract", "year"],
        "missing_typically": ["journal", "doi", "pmid"],
        "query_syntax": 'Prefix tags: ti:"..." AND au:"..." AND abs:"..." (plus cat:)',
        "pagination": "start/max_results (recommend <=200 per call)",
        "rate_limit": "1 req per 3s recommended",
    },
    "openalex": {
        "name": "OpenAlex",
        "supported_fields": ["title", "author", "doi", "pmid", "openalex", "abstract", "journal", "year", "type"],
        "missing_typically": [],
        "query_syntax": "REST filter: title.search:...,publication_year:YYYY-YYYY,default.search:...",
        "pagination": "cursor=* or page (per-page<=200)",
        "rate_limit": "Polite pool mailto; 10 req/s / 100k req/day",
    },
    "semanticscholar": {
        "name": "Semantic Scholar",
        "supported_fields": ["title", "author", "doi", "pmid", "arxiv", "abstract", "journal", "year", "type"],
        "missing_typically": [],
        "query_syntax": "Keyword query=... with year=YYYY-YYYY & fields=title,authors,year,externalIds,abstract",
        "pagination": "offset/limit (limit<=100) or bulk token",
        "rate_limit": "100 req/5min unauthenticated; higher with x-api-key",
    },
    "publisher": {
        "name": "Publisher",
        "supported_fields": ["title", "author", "doi", "abstract", "journal", "year", "type", "url"],
        "missing_typically": ["pmid"],
        "query_syntax": "Publisher-specific web/API search or local incremental export",
        "pagination": "varies by publisher",
        "rate_limit": "Strict publisher rate limits; respect robots/TDM",
    },
}

SYNTAX_PATTERNS = {
    "pubmed": re.compile(r"\[(?:tiab|ti|ab|au|dp|mh|pt|tw|all)\]", re.IGNORECASE),
    "europepmc": re.compile(r"\b(?:TITLE|AUTH|ABSTRACT|PUB_YEAR|FIRST_PDATE|JOURNAL):", re.IGNORECASE),
    "arxiv": re.compile(r"\b(?:ti|au|abs|cat|jr|rn|all):", re.IGNORECASE),
    "crossref": re.compile(r"(?:query\.(?:title|author|bibliographic)=|from-pub-date:|until-pub-date:)", re.IGNORECASE),
    "openalex": re.compile(r"(?:title\.search:|default\.search:|publication_year:)", re.IGNORECASE),
}


def canonical_db(db):
    key = re.sub(r"[\s\-]+", "_", str(db or "").strip().casefold())
    return DB_ALIASES.get(key, key or "unknown")


def build_db_query(db, terms, year_from=None, year_to=None, authors=None):
    cdb = canonical_db(db)
    phrase = " ".join(terms).strip()
    yr_range = None
    if year_from and year_to:
        yr_range = (int(year_from), int(year_to))
    elif year_from:
        yr_range = (int(year_from), int(year_from))
    if cdb == "pubmed":
        parts = [f'("{t}"[tiab])' for t in terms if t]
        if authors:
            parts.append("(" + " OR ".join(f'"{a}"[au]' for a in authors) + ")")
        if yr_range:
            parts.append(f"{yr_range[0]}:{yr_range[1]}[dp]")
        return " AND ".join(parts) if parts else phrase
    if cdb == "europepmc":
        parts = [f'(TITLE:"{t}" OR ABSTRACT:"{t}")' for t in terms if t]
        if authors:
            parts.append("(" + " OR ".join(f'AUTH:"{a}"' for a in authors) + ")")
        if yr_range:
            parts.append(f"PUB_YEAR:[{yr_range[0]} TO {yr_range[1]}]")
        return " AND ".join(parts) if parts else phrase
    if cdb == "arxiv":
        parts = [f'(ti:"{t}" OR abs:"{t}")' for t in terms if t]
        if authors:
            parts.append("(" + " OR ".join(f'au:"{a}"' for a in authors) + ")")
        return " AND ".join(parts) if parts else phrase
    if cdb == "crossref":
        q = f"query.bibliographic={phrase}" if phrase else ""
        if yr_range:
            flt = f"filter=from-pub-date:{yr_range[0]}-01-01,until-pub-date:{yr_range[1]}-12-31"
            q = f"{q}&{flt}" if q else flt
        return q
    if cdb == "openalex":
        q = f"default.search:{phrase}" if phrase else ""
        if yr_range:
            flt = f"publication_year:{yr_range[0]}-{yr_range[1]}"
            q = f"{q},{flt}" if q else flt
        return q
    return phrase


def plan_queries(case):
    """Build a per-database syntax-adapted query plan from case metadata."""
    question = str(case.get("question") or "").strip()
    raw_terms = case.get("keywords") or case.get("terms") or ([question] if question else [])
    if isinstance(raw_terms, str):
        raw_terms = [t.strip() for t in re.split(r"[,;]+", raw_terms) if t.strip()]
    authors = case.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    year_from = case.get("year_from") or case.get("from_year")
    year_to = case.get("year_to") or case.get("to_year")
    dbs = (
        case.get("target_databases")
        or case.get("expected_databases")
        or case.get("databases")
        or [s.get("db") for s in (case.get("sources") or []) if isinstance(s, dict) and s.get("db")]
        or ["crossref", "europepmc", "pubmed", "arxiv", "openalex"]
    )
    plan = []
    for db in dbs:
        cdb = canonical_db(db)
        prof = DB_PROFILES.get(cdb, {})
        plan.append({
            "db": db,
            "canonical_db": cdb,
            "adapted_query": build_db_query(cdb, raw_terms, year_from, year_to, authors),
            "supported_fields": prof.get("supported_fields", []),
            "expected_missing_fields": prof.get("missing_typically", []),
            "pagination": prof.get("pagination", "unknown"),
            "rate_limit": prof.get("rate_limit", "unknown"),
        })
    return plan


def check_pagination_truncated(query_entry):
    """Detect whether declared total or pagination metadata indicates truncated results."""
    returned = query_entry.get("records_returned") or 0
    total = query_entry.get("total_declared")
    pag = query_entry.get("pagination")
    reasons = []
    if isinstance(total, int) and total > returned:
        reasons.append(f"declared total={total} > returned={returned}")
    if isinstance(pag, dict):
        if pag.get("has_more") is True or pag.get("truncated") is True:
            reasons.append("pagination indicates more pages available")
        for k in ("next_cursor", "next_page", "nextCursorMark", "next"):
            if pag.get(k):
                reasons.append(f"pagination.{k} present")
                break
        ptotal = pag.get("total") or pag.get("total_results") or pag.get("hitCount")
        if isinstance(ptotal, int) and ptotal > returned:
            reasons.append(f"pagination.total={ptotal} > returned={returned}")
    return reasons


def audit_queries(queries_info, target_databases=None, query_plan=None):
    """Audit executed queries for copy-paste queries, syntax mismatch, missing DBs, and pagination."""
    findings = []
    by_query = {}
    seen_canonical = set()
    for q in queries_info:
        db = q.get("db")
        cdb = canonical_db(db)
        seen_canonical.add(cdb)
        qtext = str(q.get("query") or "").strip()
        if qtext:
            by_query.setdefault(qtext, set()).add(cdb)
            for dialect, pat in SYNTAX_PATTERNS.items():
                if dialect != cdb and cdb in DB_PROFILES and pat.search(qtext):
                    findings.append({
                        "kind": "syntax_mismatch",
                        "db": db,
                        "canonical_db": cdb,
                        "foreign_dialect": dialect,
                        "query": qtext,
                        "note": f"{dialect} syntax used on {cdb} endpoint",
                    })
        trunc_reasons = check_pagination_truncated(q)
        if trunc_reasons:
            findings.append({
                "kind": "pagination_truncated",
                "db": db,
                "canonical_db": cdb,
                "reasons": trunc_reasons,
            })

    for qtext, cdbs in by_query.items():
        if len(cdbs) >= 2 and (len(qtext) > 18 or any(op in qtext for op in (" AND ", " OR ", "[", ":"))):
            findings.append({
                "kind": "verbatim_cross_db_query",
                "databases": sorted(cdbs),
                "query": qtext,
                "note": "identical query string reused across multiple heterogeneous databases without syntax adaptation",
            })

    expected = []
    for item in (target_databases or []):
        expected.append(str(item))
    if isinstance(query_plan, list):
        for item in query_plan:
            if isinstance(item, dict) and item.get("db"):
                expected.append(str(item["db"]))
            elif isinstance(item, str):
                expected.append(item)
    for exp in dict.fromkeys(expected):
        if canonical_db(exp) not in seen_canonical:
            findings.append({
                "kind": "missing_target_database",
                "db": exp,
                "canonical_db": canonical_db(exp),
                "note": "target database from plan/spec is absent from sources",
            })
    return findings
