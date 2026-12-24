#!/usr/bin/env python3
"""Input loading and multi-database record normalization for search_merge."""
import csv
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.dont_write_bytecode = True

PUNCT = re.compile(r"[^\w\u4e00-\u9fff]+")
TAG_RE = re.compile(r"<[^>]+>")
YEAR_RE = re.compile(r"(?<!\d)(1[89]\d{2}|20\d{2}|21\d{2})(?!\d)")
DOI_RE = re.compile(r"(10\.\d{4,9}/[-._;()/:a-z0-9]+)", re.IGNORECASE)
ARXIV_NEW_RE = re.compile(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b", re.IGNORECASE)
ARXIV_OLD_RE = re.compile(r"\b([a-z\-]+(?:\.[a-z\-]+)?/\d{7})(?:v\d+)?\b", re.IGNORECASE)
RETRACT_RE = re.compile(r"\b(retract(?:ed|ion)|withdrawn?)\b|撤回|撤销", re.IGNORECASE)
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def strip_markup(s):
    if s is None:
        return ""
    if isinstance(s, list):
        s = " ".join(str(x) for x in s if x is not None)
    text = html.unescape(str(s))
    text = TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def norm_text(s):
    return PUNCT.sub(" ", strip_markup(s).casefold()).strip()


def norm_doi(v):
    if not v:
        return None
    s = unquote(str(v).strip()).casefold()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    s = s.strip(" \t\r\n.,;)")
    m = DOI_RE.search(s)
    if m:
        return m.group(1).rstrip(".,;)")
    return s or None


def norm_pmid(v):
    if not v:
        return None
    s = str(v).strip().casefold()
    s = re.sub(r"^https?://(www\.)?(pubmed\.ncbi\.nlm\.nih\.gov/(?:pubmed/)?|ncbi\.nlm\.nih\.gov/pubmed/)", "", s)
    s = re.sub(r"^pmid:\s*", "", s)
    s = s.strip("/ ")
    return s if re.fullmatch(r"\d{1,12}", s) else (s or None)


def norm_pmcid(v):
    if not v:
        return None
    s = str(v).strip().casefold()
    s = re.sub(r"^https?://(www\.)?ncbi\.nlm\.nih\.gov/pmc/articles/", "", s)
    s = re.sub(r"^https?://europepmc\.org/article/pmc/", "", s)
    s = re.sub(r"^pmcid:\s*", "", s)
    s = s.strip("/ ")
    s = re.sub(r"^pmc(?=\d)", "", s)
    return f"pmc{s}" if re.fullmatch(r"\d+", s) else (s or None)


def norm_arxiv(v):
    if not v:
        return None, None
    raw = str(v).strip().casefold()
    s = re.sub(r"^oai:arxiv\.org:", "", raw, flags=re.IGNORECASE)
    s = re.sub(r"^https?://(www\.)?arxiv\.org/(abs|pdf)/", "", s)
    s = re.sub(r"^arxiv:\s*", "", s)
    s = re.sub(r"\.pdf$", "", s)
    ver_m = re.search(r"(v\d+)$", s)
    ver = ver_m.group(1) if ver_m else None
    s = re.sub(r"v\d+$", "", s)
    m_new = ARXIV_NEW_RE.search(s)
    if m_new:
        return m_new.group(1), ver
    m_old = ARXIV_OLD_RE.search(s)
    if m_old:
        return m_old.group(1), ver
    return (s or None), ver


def norm_openalex(v):
    if not v:
        return None
    s = str(v).strip().casefold()
    s = re.sub(r"^https?://(api\.)?openalex\.org/(works/)?", "", s)
    s = re.sub(r"^openalex:\s*", "", s)
    s = s.strip("/ ")
    return s or None


def norm_isbn(v):
    if not v:
        return None
    s = str(v).strip().casefold()
    s = re.sub(r"^isbn(?:-1[03])?:\s*", "", s)
    s = re.sub(r"[\- ]", "", s)
    return s if re.fullmatch(r"\d{9}[\dx]|\d{13}", s) else (s or None)


def extract_year(fields):
    """Extract 4-digit year (1800-2100) from standard, Crossref, EuropePMC, or OpenAlex fields."""
    candidates = [
        ("year", fields.get("year")),
        ("publication_year", fields.get("publication_year")),
        ("pubYear", fields.get("pubYear")),
        ("published", fields.get("published")),
        ("published-print", fields.get("published-print")),
        ("published-online", fields.get("published-online")),
        ("issued", fields.get("issued")),
        ("publication_date", fields.get("publication_date")),
        ("pubdate", fields.get("pubdate")),
        ("epubdate", fields.get("epubdate")),
        ("date", fields.get("date")),
        ("created", fields.get("created")),
        ("updated", fields.get("updated")),
    ]
    for src_key, val in candidates:
        if val is None or val == "":
            continue
        if isinstance(val, int) and 1800 <= val <= 2100:
            return val, src_key
        if isinstance(val, dict):
            dp = val.get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                try:
                    y = int(dp[0][0])
                    if 1800 <= y <= 2100:
                        return y, src_key
                except (TypeError, ValueError):
                    pass
            for subk in ("raw", "date-time", "timestamp"):
                if val.get(subk):
                    m = YEAR_RE.search(str(val[subk]))
                    if m:
                        return int(m.group(1)), src_key
        m = YEAR_RE.search(str(val))
        if m:
            return int(m.group(1)), src_key
    return None, None


def reconstruct_openalex_abstract(inv_idx):
    if not isinstance(inv_idx, dict) or not inv_idx:
        return ""
    pos_words = []
    for word, positions in inv_idx.items():
        if isinstance(positions, list):
            for p in positions:
                if isinstance(p, int) and p >= 0:
                    pos_words.append((p, str(word)))
    if not pos_words:
        return ""
    pos_words.sort(key=lambda x: x[0])
    return " ".join(w for _, w in pos_words)


def _format_author_dict(a):
    if isinstance(a.get("author"), dict):
        a = a["author"]
    for key in ("fullName", "display_name", "name"):
        if a.get(key):
            return str(a[key]).strip()
    given = str(a.get("given") or a.get("firstName") or a.get("foreName") or "").strip()
    family = str(a.get("family") or a.get("lastName") or a.get("surname") or "").strip()
    if family and given:
        return f"{family}, {given}"
    return family or given


def norm_authors_with_raw(fields):
    """Extract authors from flat lists, strings, Crossref author[], EuropePMC authorString/authorList, OpenAlex authorships."""
    raw_list, src_key = [], None
    if fields.get("authors") is not None:
        v, src_key = fields["authors"], "authors"
    elif fields.get("author") is not None:
        v, src_key = fields["author"], "author"
    elif fields.get("authorships") is not None:
        v, src_key = fields["authorships"], "authorships"
    elif isinstance(fields.get("authorList"), dict) and fields["authorList"].get("author") is not None:
        v, src_key = fields["authorList"]["author"], "authorList.author"
    elif fields.get("authorString"):
        v, src_key = fields["authorString"], "authorString"
    else:
        return [], [], None

    parts = []
    if isinstance(v, str):
        parts = [
            p.strip()
            for p in re.split(
                r"[;、]|\band\b|(?<=\.),(?=\s*[A-Za-z\u4e00-\u9fff])|,(?=\s*[A-Za-z\u4e00-\u9fff]+\s+[A-Z]{1,3}\b)",
                v,
            )
            if p.strip()
        ]
        if len(parts) == 1 and "," in v and not re.search(r",\s*[A-Z]\.?$", v.strip()):
            # Comma-separated list of full names like "John Smith, Jane Doe"
            cand = [p.strip() for p in v.split(",") if p.strip()]
            if all(len(c.split()) >= 2 for c in cand):
                parts = cand
    elif isinstance(v, (list, tuple)):
        for a in v:
            if isinstance(a, dict):
                s = _format_author_dict(a)
                if s:
                    parts.append(s)
            elif a is not None:
                s = str(a).strip()
                if s:
                    parts.append(s)
    else:
        parts = [str(v).strip()]

    normed, raw_kept = [], []
    for p in parts:
        np = norm_text(p)
        if np:
            normed.append(np)
            raw_kept.append(strip_markup(p))
    return normed, raw_kept, src_key


def _extract_journal(fields):
    candidates = [
        ("journal", fields.get("journal")),
        ("container-title", fields.get("container-title")),
        ("container_title", fields.get("container_title")),
        ("journalTitle", fields.get("journalTitle")),
        ("fulljournalname", fields.get("fulljournalname")),
        ("publication_name", fields.get("publication_name")),
        ("journal_name", fields.get("journal_name")),
        ("venue", fields.get("venue")),
        ("booktitle", fields.get("booktitle")),
        ("book_title", fields.get("book_title")),
        ("source", fields.get("source")),
    ]
    for k, val in candidates:
        if isinstance(val, dict):
            val = val.get("name") or val.get("title") or val.get("display_name")
        if isinstance(val, list):
            val = val[0] if val else ""
        s = strip_markup(val)
        if s and not (k == "source" and s.upper() in {"MED", "PMC", "PPR", "AGR"}):
            return s, k
    ji = fields.get("journalInfo")
    if isinstance(ji, dict) and isinstance(ji.get("journal"), dict):
        s = strip_markup(ji["journal"].get("title") or ji["journal"].get("medlineAbbreviation"))
        if s:
            return s, "journalInfo.journal.title"
    pl = fields.get("primary_location")
    if isinstance(pl, dict) and isinstance(pl.get("source"), dict):
        s = strip_markup(pl["source"].get("display_name"))
        if s:
            return s, "primary_location.source.display_name"
    return "", None


def _extract_url(fields):
    for k in ("url", "URL", "pdf_url", "link"):
        val = fields.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip(), k
    ft = fields.get("fullTextUrlList")
    if isinstance(ft, dict) and isinstance(ft.get("fullTextUrl"), list):
        for item in ft["fullTextUrl"]:
            if isinstance(item, dict) and item.get("url"):
                return str(item["url"]).strip(), "fullTextUrlList.fullTextUrl"
    links = fields.get("links")
    if isinstance(links, list):
        for item in links:
            if isinstance(item, dict) and item.get("href"):
                return str(item["href"]).strip(), "links"
    return "", None


def _extract_references(fields):
    refs = []
    for k in ("references", "reference", "referenced_works", "cited_references"):
        val = fields.get(k)
        if not isinstance(val, list):
            continue
        for item in val:
            if isinstance(item, str):
                d = norm_doi(item) if "10." in item else None
                oa = norm_openalex(item) if "openalex.org" in item.lower() else None
                refs.append({"doi": d, "openalex": oa, "raw": item})
            elif isinstance(item, dict):
                d = norm_doi(item.get("DOI") or item.get("doi"))
                pm = norm_pmid(item.get("pmid") or item.get("PMID"))
                ax, _ = norm_arxiv(item.get("arxiv") or item.get("arXiv"))
                title = strip_markup(item.get("article-title") or item.get("title") or item.get("unstructured"))
                refs.append({"doi": d, "pmid": pm, "arxiv": ax, "title": title})
    return refs


def _detect_retraction(fields, title, pub_type):
    signals = []
    for k in ("retracted", "is_retracted", "isRetracted"):
        if fields.get(k) is True or str(fields.get(k)).casefold() == "true":
            signals.append(f"{k}=true")
    for k in ("update-to", "update_to"):
        val = fields.get(k)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict) and "retract" in str(item.get("type") or "").casefold():
                    signals.append(f"{k}:{item.get('type')}")
    if RETRACT_RE.search(pub_type or ""):
        signals.append(f"type:{pub_type}")
    if re.search(r"^(?:\[?\s*retracted|retraction\s*:|withdrawn\s*:)", title or "", re.IGNORECASE):
        signals.append("title_marker")
    return bool(signals), signals


def normalize_record(rec, db, index, query=None):
    fields = dict(rec)
    identifiers = {}
    id_source_fields = {}

    def set_id(kind, val, src_field):
        if val and kind not in identifiers:
            identifiers[kind] = val
            id_source_fields[kind] = src_field

    # Direct keys (case-insensitive variants)
    for k, src_k in (
        ("doi", "doi"), ("doi", "DOI"),
        ("pmid", "pmid"), ("pmid", "PMID"),
        ("pmcid", "pmcid"), ("pmcid", "PMCID"),
        ("arxiv", "arxiv"), ("arxiv", "arXiv"), ("arxiv", "arxiv_id"), ("arxiv", "eprint"),
        ("openalex", "openalex"), ("openalex", "openalex_id"),
        ("isbn", "isbn"), ("isbn", "ISBN"),
    ):
        val = fields.get(src_k)
        if not val:
            continue
        if k == "doi":
            set_id("doi", norm_doi(val), src_k)
        elif k == "pmid":
            set_id("pmid", norm_pmid(val), src_k)
        elif k == "pmcid":
            set_id("pmcid", norm_pmcid(val), src_k)
        elif k == "arxiv":
            ax, _ = norm_arxiv(val)
            set_id("arxiv", ax, src_k)
        elif k == "openalex":
            set_id("openalex", norm_openalex(val), src_k)
        elif k == "isbn":
            set_id("isbn", norm_isbn(val), src_k)

    # Nested identifier dicts/lists (OpenAlex ids, Semantic Scholar externalIds, PubMed articleids)
    for container_key in ("ids", "externalIds", "external_ids"):
        cont = fields.get(container_key)
        if isinstance(cont, dict):
            mapping = {
                "doi": ("doi", "DOI"), "pmid": ("pmid", "PubMed", "PMID"),
                "pmcid": ("pmcid", "PubMedCentral", "PMCID"),
                "arxiv": ("arxiv", "ArXiv", "arXiv"), "openalex": ("openalex",),
                "isbn": ("isbn", "ISBN"),
            }
            for kind, keys in mapping.items():
                for subk in keys:
                    if cont.get(subk):
                        fn = {"doi": norm_doi, "pmid": norm_pmid, "pmcid": norm_pmcid,
                              "openalex": norm_openalex, "isbn": norm_isbn}.get(kind)
                        val = norm_arxiv(cont[subk])[0] if kind == "arxiv" else fn(cont[subk])
                        set_id(kind, val, f"{container_key}.{subk}")

    if isinstance(fields.get("articleids"), list):
        for item in fields["articleids"]:
            if not isinstance(item, dict):
                continue
            it = str(item.get("idtype") or "").casefold()
            iv = item.get("value")
            if it == "doi":
                set_id("doi", norm_doi(iv), "articleids.doi")
            elif it in ("pmc", "pmcid"):
                set_id("pmcid", norm_pmcid(iv), f"articleids.{it}")
            elif it == "pmid":
                set_id("pmid", norm_pmid(iv), "articleids.pmid")

    url, url_key = _extract_url(fields)
    raw_id = fields.get("id") or fields.get("paperId")
    # Embedded IDs from url or id
    for probe_key, probe in (("url", url), ("id", raw_id)):
        ps = str(probe or "")
        if not ps:
            continue
        if "doi.org/" in ps.lower():
            set_id("doi", norm_doi(ps), probe_key)
        if "arxiv.org/" in ps.lower() or ps.lower().startswith("arxiv:"):
            ax, _ = norm_arxiv(ps)
            set_id("arxiv", ax, probe_key)
        if "openalex.org/w" in ps.lower():
            set_id("openalex", norm_openalex(ps), probe_key)
        if "pubmed.ncbi.nlm.nih.gov/" in ps.lower():
            set_id("pmid", norm_pmid(ps), probe_key)

    # Title
    title_key = None
    title_val = ""
    for k in ("title", "display_name", "article_title"):
        if fields.get(k) not in (None, "", []):
            title_val = strip_markup(fields[k])
            title_key = k
            break

    authors_norm, authors_raw, authors_key = norm_authors_with_raw(fields)
    year, year_key = extract_year(fields)
    journal, journal_key = _extract_journal(fields)

    # Type
    type_key, type_val = None, ""
    for k in ("type", "document_type", "pubType", "publicationTypes", "pubTypeList", "pubtype"):
        tv = fields.get(k)
        if isinstance(tv, dict) and "pubType" in tv:
            tv = tv["pubType"]
        if isinstance(tv, list):
            tv = ", ".join(str(x) for x in tv if x)
        if tv:
            type_val = strip_markup(tv)
            type_key = k
            break

    # Abstract
    abstract_key, abstract_val = None, ""
    for k in ("abstract", "abstractText", "summary"):
        if fields.get(k):
            abstract_val = strip_markup(fields[k])
            abstract_key = k
            break
    if not abstract_val and isinstance(fields.get("abstract_inverted_index"), dict):
        abstract_val = reconstruct_openalex_abstract(fields["abstract_inverted_index"])
        if abstract_val:
            abstract_key = "abstract_inverted_index"

    encoding_issues = []
    for fname, fval in (("title", title_val), ("journal", journal), ("abstract", abstract_val)):
        if "\ufffd" in fval or CONTROL_CHAR_RE.search(fval):
            encoding_issues.append(fname)

    is_retracted, retraction_signals = _detect_retraction(fields, title_val, type_val)
    references = _extract_references(fields)
    rec_id = str(raw_id or identifiers.get("doi") or identifiers.get("arxiv") or identifiers.get("pmid") or f"{db}-{index}")

    source_field_map = {
        k: v for k, v in (
            ("title", title_key), ("authors", authors_key), ("year", year_key),
            ("journal", journal_key), ("doi", id_source_fields.get("doi")),
            ("type", type_key), ("abstract", abstract_key), ("url", url_key),
        ) if v
    }
    raw_snippet = {
        k: fields[k] for k in ("id", "DOI", "doi", "pmid", "pmcid", "arxiv", "title", "display_name", "year", "pubYear", "issued", "journal", "container-title", "url", "URL")
        if k in fields
    }

    return {
        "db": db,
        "index": index,
        "query": query,
        "id": rec_id,
        "title": title_val,
        "authors": authors_norm,
        "authors_raw": authors_raw,
        "year": year,
        "journal": journal,
        "doi": identifiers.get("doi"),
        "type": type_val,
        "abstract": abstract_val,
        "url": url,
        "identifiers": identifiers,
        "id_source_fields": id_source_fields,
        "source_field_map": source_field_map,
        "raw_snippet": raw_snippet,
        "encoding_issues": encoding_issues,
        "is_retracted": is_retracted,
        "retraction_signals": retraction_signals,
        "references": references,
        "raw": fields,
    }


def extract_records_from_payload(payload):
    """Extract (status_override, records_list, total_declared, pagination) from raw API or canonical source payload."""
    if isinstance(payload, list):
        return None, payload, None, None
    if not isinstance(payload, dict):
        return None, None, None, None
    # Canonical wrapper
    if "records" in payload and isinstance(payload["records"], list):
        return payload.get("status"), payload["records"], payload.get("total"), payload.get("pagination")
    # Crossref envelope: {"status": "ok", "message": {"items": [...], "total-results": N, "next-cursor": ...}}
    msg = payload.get("message")
    if isinstance(msg, dict) and isinstance(msg.get("items"), list):
        pag = {}
        if msg.get("next-cursor"):
            pag["next_cursor"] = msg["next-cursor"]
        return payload.get("status"), msg["items"], msg.get("total-results"), pag or None
    # EuropePMC envelope: {"hitCount": N, "nextCursorMark": ..., "resultList": {"result": [...]}}
    rl = payload.get("resultList")
    if isinstance(rl, dict) and isinstance(rl.get("result"), list):
        pag = {"nextCursorMark": payload["nextCursorMark"]} if payload.get("nextCursorMark") else None
        return None, rl["result"], payload.get("hitCount"), pag
    # OpenAlex / Semantic Scholar / generic wrappers
    for key in ("results", "items", "data", "entries", "hits", "papers", "documents"):
        if isinstance(payload.get(key), list):
            total = payload.get("total") or payload.get("total_results") or (payload.get("meta") or {}).get("count")
            pag = payload.get("pagination") or ({"next_cursor": (payload.get("meta") or {}).get("next_cursor")} if (payload.get("meta") or {}).get("next_cursor") else None)
            return payload.get("status"), payload[key], total, pag
    return payload.get("status"), None, payload.get("total"), payload.get("pagination")


def _load_external_file(path_str, base_dir, errors, db):
    p = Path(path_str)
    if not p.is_absolute():
        p = (Path(base_dir) / p).resolve()
    if not p.is_file():
        errors.append({"code": "response_file_not_found", "db": db, "path": str(path_str)})
        return None
    if p.suffix.casefold() == ".csv":
        with p.open("r", encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh))
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        errors.append({"code": "response_file_parse_error", "db": db, "path": str(path_str), "detail": str(exc)})
        return None


def load_sources_from_case(case, case_path, errors):
    """Collect normalized source entries from case.sources / databases / responses."""
    base_dir = Path(case_path).resolve().parent
    raw_sources = case.get("sources")
    if raw_sources is None:
        raw_sources = case.get("databases") or case.get("responses") or case.get("database_responses")
    if isinstance(raw_sources, dict):
        # dict mapping db_name -> payload/list
        converted = []
        for k, v in raw_sources.items():
            if isinstance(v, dict):
                item = dict(v)
                item.setdefault("db", k)
                converted.append(item)
            elif isinstance(v, list):
                converted.append({"db": k, "status": "ok", "records": v})
        raw_sources = converted
    if raw_sources is None:
        return []
    if not isinstance(raw_sources, list):
        errors.append({"code": "sources_not_list"})
        return []

    out = []
    for si, src in enumerate(raw_sources):
        if not isinstance(src, dict):
            errors.append({"code": "source_not_object", "index": si})
            continue
        item = dict(src)
        db = str(item.get("db") or item.get("database") or f"source-{si + 1}")
        item["db"] = db
        if item.get("records") is None:
            ext_path = item.get("file") or item.get("path") or item.get("response_file")
            payload = item.get("response") if item.get("response") is not None else None
            if payload is None and ext_path:
                payload = _load_external_file(ext_path, base_dir, errors, db)
                if payload is None and not item.get("status"):
                    item["status"] = "error"
                    item.setdefault("note", f"failed to load {ext_path}")
            if payload is None:
                payload = item
            st, recs, tot, pag = extract_records_from_payload(payload)
            if recs is not None:
                item["records"] = recs
            if st and not item.get("status"):
                item["status"] = st
            if tot is not None and item.get("total") is None:
                item["total"] = tot
            if pag is not None and item.get("pagination") is None:
                item["pagination"] = pag
        out.append(item)
    return out
