#!/usr/bin/env python3
"""screen.py - Deterministic, auditable literature screening & ranking engine (challenge-2dd1f64c).

Features:
- Flexible input ingestion (inline case.json + external JSON/JSONL/CSV/TSV/BibTeX files)
- Explicit inclusion/exclusion clause tracking (I1..Ik, E1..Em, E_TIME, E_STUDY_TYPE)
- Word-boundary & negation-aware verbatim evidence extraction with exact raw character offsets
- Optional agent-assisted screening_plan.json with mechanical verbatim quote verification
- Smart duplicate & preprint-vs-published version merging with canonical promotion
- Conflicting annotator/export opinion detection & human-adjudication escalation
- Borderline/uncertain paper triage with confidence scores & actionable human review prompts
- Transparent exact-sum multi-criteria weighted scoring (0-100) + 7-level tie-breaking cascade
- Dynamic output_contract binding and honest degradation (zero fabricated records or fields)
"""
import argparse
import csv
import difflib
import json
import math
import re
import sys
from pathlib import Path

STATUSES = ("answered", "partial", "insufficient_evidence", "input_error")
LABEL_ORDER = {"core_evidence": 0, "method_reference": 1, "pending": 2, "exclude": 3}
DEFAULT_WEIGHTS = {
    "inclusion_coverage": 45.0,
    "evidence_depth": 20.0,
    "study_design_fit": 15.0,
    "temporal_relevance": 10.0,
    "metadata_integrity": 10.0,
}

PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
YEAR_RE = re.compile(r"\b(1[89]\d{2}|20\d{2}|2100)\b")
ARXIV_RE = re.compile(r"(?:arxiv[:/\s.]*)(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
VERSION_SUFFIX_RE = re.compile(
    r"[\s:;\-\[\(]*(?:preprint|pre-print|working\s+paper|manuscript|draft|revised|version\s*\d+|v\d+)[\]\)\s]*$",
    re.IGNORECASE,
)

PREPRINT_DOI_PREFIXES = (
    "10.48550/arxiv",
    "10.1101/",
    "10.2139/ssrn",
    "10.26434/chemrxiv",
    "10.21203/rs.",
    "10.31219/osf.io",
    "10.20944/preprints",
    "10.31234/osf.io",
)
PREPRINT_VENUE_TERMS = (
    "arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn", "research square",
    "preprint", "osf preprints", "psyarxiv", "techrxiv", "eartharxiv",
)
STUB_ABSTRACTS = {
    "", "n/a", "na", "none", "null", "unknown", "missing", "tbd",
    "no abstract", "no abstract available", "abstract not available",
    "not available", "not provided", "无摘要", "暂无摘要", "缺失",
}
REVIEW_STUDY_TYPES = {
    "review", "systematic review", "scoping review", "narrative review",
    "literature review", "meta-analysis", "editorial", "commentary",
    "perspective", "letter", "opinion", "综述", "评述",
}
PRIMARY_STUDY_TYPES = {
    "original_research", "original research", "research article", "empirical",
    "experimental", "clinical trial", "rct", "randomized controlled trial",
    "cohort", "case-control", "observational", "computational", "benchmark",
    "method", "original", "article", "journal article", "conference paper",
    "原始研究", "实验研究", "临床试验",
}
RHETORICAL_REVIEW_RE = re.compile(
    r"(?:we\s+(?:briefly\s+|also\s+)?|peer[\s\-]+|under\s+|institutional\s+|ethics?\s+|ethical\s+|board\s+)review\b",
    re.IGNORECASE,
)
EN_NEGATION_RE = re.compile(
    r"(?:\b(?:not|no|non|without|neither|nor|excluding|excluded|rather\s+than|instead\s+of|unlike|never)\s+"
    r"(?:a\s+|an\s+|the\s+|only\s+|merely\s+|purely\s+|strictly\s+)?)$",
    re.IGNORECASE,
)
ZH_NEGATION_RE = re.compile(r"(?:并非|不是|非|未|无|不涉及|不包括|排除|而非|并不是)\s*$")

POSITIVE_OPINIONS = {
    "include", "included", "retain", "retained", "keep", "accept", "accepted",
    "core_evidence", "core", "method_reference", "relevant", "direct", "yes",
    "pass", "纳入", "保留", "相关", "直接相关", "通过",
}
PENDING_OPINIONS = {
    "pending", "uncertain", "maybe", "borderline", "unsure", "review",
    "needs_human", "defer", "conflict", "待定", "存疑", "人工复核",
}
NEGATIVE_OPINIONS = {
    "exclude", "excluded", "reject", "rejected", "irrelevant", "drop", "no",
    "fail", "排除", "不相关", "拒绝",
}


def norm(text):
    return PUNCT_RE.sub(" ", str(text or "").casefold()).strip()


def clean_title_norm(title):
    t = str(title or "").strip()
    while True:
        nt = VERSION_SUFFIX_RE.sub("", t).strip()
        if nt == t:
            break
        t = nt
    return norm(t)


def norm_doi(doi):
    if not doi:
        return None
    s = str(doi).strip().casefold()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    s = s.strip().rstrip(".")
    return s or None


def extract_arxiv_id(rec):
    for field in ("arxiv_id", "doi", "url", "id", "journal", "venue"):
        val = str(rec.get(field) or "")
        m = ARXIV_RE.search(val)
        if m:
            return m.group(1)
    return None


def parse_year(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if 1800 <= val <= 2100 else None
    if isinstance(val, float) and math.isfinite(val):
        iv = int(val)
        return iv if 1800 <= iv <= 2100 and abs(val - iv) < 1e-6 else None
    s = str(val).strip()
    if not s:
        return None
    m = YEAR_RE.search(s)
    return int(m.group(1)) if m else None


def is_stub_abstract(text):
    raw = str(text or "").strip()
    if not raw:
        return True
    cleaned = re.sub(r"[\s\.\!\?\-\:;]+$", "", raw).casefold().strip()
    if cleaned in STUB_ABSTRACTS:
        return True
    # Very short non-informative abstract (e.g. "<12 chars" without CJK or "<6 CJK chars")
    compact = re.sub(r"\s+", "", raw)
    if CJK_RE.search(compact):
        return len(compact) < 4
    return len(compact) < 12


def as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value if v is not None and str(v).strip()]
    return [str(value)]


def author_surnames(authors):
    names = []
    if isinstance(authors, str):
        parts = re.split(r"[;|\n]|(?:\band\b)", authors)
    elif isinstance(authors, list):
        parts = [str(a.get("name") if isinstance(a, dict) else a) for a in authors]
    else:
        parts = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if "," in p:
            sn = p.split(",", 1)[0].strip()
        else:
            toks = p.split()
            sn = toks[-1] if toks else ""
        sn_n = norm(sn)
        if len(sn_n) >= 2:
            names.append(sn_n)
    return set(names)


def detect_version_type(rec):
    vt = str(rec.get("version_type") or rec.get("publication_status") or "").strip().casefold()
    if vt in ("preprint", "pre-print", "working_paper"):
        return "preprint"
    if vt in ("published", "peer_reviewed", "peer-reviewed", "journal", "final"):
        return "published"
    if rec.get("is_preprint") is True:
        return "preprint"
    doi = norm_doi(rec.get("doi"))
    if doi and any(doi.startswith(p) for p in PREPRINT_DOI_PREFIXES):
        return "preprint"
    venue_blob = " ".join(
        str(rec.get(k) or "") for k in ("journal", "venue", "source", "source_export", "publisher", "title")
    ).casefold()
    if any(term in venue_blob for term in PREPRINT_VENUE_TERMS):
        return "preprint"
    if doi or str(rec.get("journal") or rec.get("venue") or "").strip():
        return "published"
    return "unknown"


def normalize_polarity(val):
    if val is None:
        return "unknown"
    s = str(val).strip().casefold()
    if s in POSITIVE_OPINIONS:
        return "retain"
    if s in NEGATIVE_OPINIONS:
        return "exclude"
    if s in PENDING_OPINIONS:
        return "pending"
    if any(k in s for k in ("include", "retain", "keep", "accept", "纳入", "保留")):
        return "retain"
    if any(k in s for k in ("exclude", "reject", "irrelevant", "排除", "不相关")):
        return "exclude"
    if any(k in s for k in ("pending", "uncertain", "borderline", "maybe", "待定", "存疑")):
        return "pending"
    return "unknown"


def extract_opinions_from_record(rec, rec_id):
    out = []
    for key in ("opinions", "reviewer_opinions", "annotations", "annotator_labels", "screening_opinions", "reviews"):
        raw = rec.get(key)
        if isinstance(raw, list):
            for idx, op in enumerate(raw):
                if isinstance(op, dict):
                    dec = op.get("decision") or op.get("label") or op.get("verdict") or op.get("judgment") or op.get("vote")
                    rev = op.get("reviewer") or op.get("annotator") or op.get("source") or op.get("rater") or f"annotator_{idx + 1}"
                    out.append({
                        "reviewer": str(rev),
                        "decision": str(dec) if dec is not None else "",
                        "polarity": normalize_polarity(dec),
                        "reason": str(op.get("reason") or op.get("rationale") or op.get("note") or op.get("comment") or ""),
                        "from_record_id": str(rec_id),
                    })
                elif isinstance(op, str):
                    out.append({
                        "reviewer": f"annotator_{idx + 1}",
                        "decision": op,
                        "polarity": normalize_polarity(op),
                        "reason": "",
                        "from_record_id": str(rec_id),
                    })
        elif isinstance(raw, dict):
            for rev, val in raw.items():
                if isinstance(val, dict):
                    dec = val.get("decision") or val.get("label") or val.get("verdict")
                    reason = str(val.get("reason") or val.get("note") or "")
                else:
                    dec, reason = val, ""
                out.append({
                    "reviewer": str(rev),
                    "decision": str(dec) if dec is not None else "",
                    "polarity": normalize_polarity(dec),
                    "reason": reason,
                    "from_record_id": str(rec_id),
                })
    # Also capture single-record pre-existing export decision/label if present
    for key in ("existing_label", "export_decision", "annotator_decision", "reviewer_decision", "pre_label"):
        if rec.get(key) is not None and str(rec.get(key)).strip():
            src = str(rec.get("source_export") or rec.get("source_db") or rec_id)
            out.append({
                "reviewer": f"export:{src}",
                "decision": str(rec.get(key)),
                "polarity": normalize_polarity(rec.get(key)),
                "reason": str(rec.get("opinion_reason") or rec.get("label_note") or ""),
                "from_record_id": str(rec_id),
            })
    return [o for o in out if o["polarity"] != "unknown"]


def parse_bibtex_records(text):
    entries = []
    for idx, m in enumerate(re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)\n\}", text, re.DOTALL)):
        entry_type, citekey, body = m.group(1), m.group(2), m.group(3)
        rec = {"id": citekey, "study_type": entry_type.lower()}
        for fm in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d+))", body, re.DOTALL):
            k = fm.group(1).lower()
            v = (fm.group(2) if fm.group(2) is not None else (fm.group(3) if fm.group(3) is not None else fm.group(4))) or ""
            v = re.sub(r"\s+", " ", v).strip()
            if k == "author":
                rec["authors"] = [a.strip() for a in re.split(r"\s+and\s+", v) if a.strip()]
            elif k == "year":
                rec["year"] = parse_year(v)
            else:
                rec[k] = v
        entries.append(rec)
    return entries


def load_external_records(path, errors, access_limitations):
    p = Path(path)
    if not p.exists():
        msg = f"referenced external file not found: {p}"
        errors.append({"code": "missing_external_file", "path": str(p).replace("\\", "/"), "message": msg})
        access_limitations.append({"kind": "missing_material", "path": str(p).replace("\\", "/"), "note": msg})
        return []
    suffix = p.suffix.lower()
    try:
        raw_text = p.read_text(encoding="utf-8")
    except Exception as exc:
        msg = f"cannot read external file {p}: {exc}"
        errors.append({"code": "unreadable_external_file", "path": str(p).replace("\\", "/"), "message": msg})
        access_limitations.append({"kind": "access_error", "path": str(p).replace("\\", "/"), "note": msg})
        return []
    if suffix == ".json":
        obj = json.loads(raw_text)
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict):
            for k in ("candidates", "records", "papers", "articles", "documents", "items", "literature"):
                if isinstance(obj.get(k), list):
                    return obj[k]
        return []
    if suffix == ".jsonl":
        rows = []
        for ln_no, line in enumerate(raw_text.splitlines(), 1):
            s = line.strip()
            if not s:
                continue
            try:
                rows.append(json.loads(s))
            except json.JSONDecodeError as exc:
                errors.append({"code": "jsonl_parse_error", "line": ln_no, "message": str(exc)})
        return rows
    if suffix in (".csv", ".tsv"):
        delim = "\t" if suffix == ".tsv" else ","
        reader = csv.DictReader(raw_text.splitlines(), delimiter=delim)
        return [dict(row) for row in reader]
    if suffix == ".bib":
        return parse_bibtex_records(raw_text)
    access_limitations.append({
        "kind": "unsupported_external_format",
        "path": str(p).replace("\\", "/"),
        "note": f"file format {suffix or 'unknown'} requires manual/agent text extraction rather than tabular parsing",
    })
    return []


def collect_raw_candidates(case, case_path, errors, access_limitations, sources):
    raw_list = None
    for k in ("candidates", "records", "papers", "articles", "documents", "items", "literature", "references", "exports"):
        if k in case and case[k] is not None:
            raw_list = case[k]
            break
    candidates = []
    if raw_list is not None:
        if isinstance(raw_list, list):
            candidates.extend(raw_list)
        else:
            errors.append({"code": "candidates_not_list", "message": "candidates must be a list"})
    base_dir = Path(case_path).resolve().parent
    file_refs = []
    for k in ("candidates_file", "records_file", "input_file", "data_file"):
        if isinstance(case.get(k), str) and case[k].strip():
            file_refs.append(case[k].strip())
    for k in ("files", "materials", "attachments", "candidate_files"):
        val = case.get(k)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    file_refs.append(item.strip())
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    file_refs.append(item["path"].strip())
    for ref in file_refs:
        if ref.startswith(("http://", "https://")):
            access_limitations.append({
                "kind": "offline_snapshot_only",
                "uri": ref,
                "note": "live network fetch disabled; only local snapshot files are screened",
            })
            continue
        p = Path(ref)
        if not p.is_absolute():
            p = base_dir / p
        ext_recs = load_external_records(p, errors, access_limitations)
        if ext_recs:
            sources.append({"kind": "external_candidates", "path": str(p).replace("\\", "/"), "record_count": len(ext_recs)})
            candidates.extend(ext_recs)
    # Record explicit access/API/permission notices if present in case
    for k in ("inaccessible_sources", "permission_errors", "api_errors", "access_limitations"):
        val = case.get(k)
        if isinstance(val, list):
            for item in val:
                access_limitations.append(item if isinstance(item, dict) else {"kind": k, "note": str(item)})
    return candidates


def attach_top_level_opinions(case, candidates):
    """Merge top-level opinion maps/lists in case.json into candidate records."""
    top_ops = []
    for k in ("opinions", "reviewer_opinions", "conflicting_opinions", "annotations", "annotator_opinions"):
        val = case.get(k)
        if isinstance(val, list):
            top_ops.extend(val)
        elif isinstance(val, dict):
            for rec_key, ops in val.items():
                if isinstance(ops, list):
                    for o in ops:
                        entry = dict(o) if isinstance(o, dict) else {"decision": str(o)}
                        entry.setdefault("record_id", rec_key)
                        top_ops.append(entry)
                elif isinstance(ops, dict):
                    entry = dict(ops)
                    entry.setdefault("record_id", rec_key)
                    top_ops.append(entry)
    if not top_ops:
        return
    by_id = {str(c.get("id")): c for c in candidates if isinstance(c, dict) and c.get("id")}
    by_doi = {norm_doi(c.get("doi")): c for c in candidates if isinstance(c, dict) and norm_doi(c.get("doi"))}
    by_title = {clean_title_norm(c.get("title")): c for c in candidates if isinstance(c, dict) and clean_title_norm(c.get("title"))}
    for op in top_ops:
        if not isinstance(op, dict):
            continue
        target = None
        for fk in ("record_id", "paper_id", "candidate_id", "id"):
            if op.get(fk) and str(op[fk]) in by_id:
                target = by_id[str(op[fk])]
                break
        if target is None and op.get("doi") and norm_doi(op["doi"]) in by_doi:
            target = by_doi[norm_doi(op["doi"])]
        if target is None and op.get("title") and clean_title_norm(op["title"]) in by_title:
            target = by_title[clean_title_norm(op["title"])]
        if target is not None:
            existing = target.get("opinions")
            if not isinstance(existing, list):
                existing = []
                target["opinions"] = existing
            existing.append(op)


def parse_criteria_and_weights(case, plan=None):
    raw_criteria = {}
    for k in ("criteria", "screening_criteria", "selection_criteria", "rules", "rubric"):
        if isinstance(case.get(k), dict):
            raw_criteria = dict(case[k])
            break
    # Allow top-level fallback keys in case.json
    for k in ("include", "must", "include_keywords", "inclusion_criteria", "exclude", "exclude_keywords",
              "exclusion_criteria", "time_range", "year_range", "min_year", "max_year",
              "study_types", "allowed_study_types", "excluded_study_types", "weights"):
        if k not in raw_criteria and k in case and case[k] is not None:
            raw_criteria[k] = case[k]

    inclusion_clauses = []
    exclusion_clauses = []
    criteria_conflicts = []

    def add_inc_item(item, default_dim="topic", idx_start=1):
        if isinstance(item, dict):
            cid = str(item.get("clause_id") or item.get("id") or f"I{idx_start}")
            phrases = as_list(item.get("phrases") or item.get("keywords") or item.get("terms") or item.get("synonyms"))
            desc = str(item.get("description") or item.get("text") or (", ".join(phrases) if phrases else cid))
            if not phrases and item.get("text"):
                phrases = [str(item["text"])]
            inclusion_clauses.append({
                "clause_id": cid,
                "dimension": str(item.get("dimension") or default_dim),
                "description": desc,
                "phrases": phrases,
                "required": bool(item.get("required", True)),
                "weight": float(item.get("weight", 1.0)),
            })
        elif isinstance(item, (list, tuple)):
            phrases = [str(x) for x in item if str(x).strip()]
            if phrases:
                inclusion_clauses.append({
                    "clause_id": f"I{idx_start}",
                    "dimension": default_dim,
                    "description": " / ".join(phrases),
                    "phrases": phrases,
                    "required": True,
                    "weight": 1.0,
                })
        elif isinstance(item, str) and item.strip():
            inclusion_clauses.append({
                "clause_id": f"I{idx_start}",
                "dimension": default_dim,
                "description": item.strip(),
                "phrases": [item.strip()],
                "required": True,
                "weight": 1.0,
            })

    def add_exc_item(item, default_dim="exclusion", idx_start=1):
        if isinstance(item, dict):
            cid = str(item.get("clause_id") or item.get("id") or f"E{idx_start}")
            phrases = as_list(item.get("phrases") or item.get("keywords") or item.get("terms") or item.get("synonyms"))
            desc = str(item.get("description") or item.get("text") or (", ".join(phrases) if phrases else cid))
            if not phrases and item.get("text"):
                phrases = [str(item["text"])]
            exclusion_clauses.append({
                "clause_id": cid,
                "dimension": str(item.get("dimension") or default_dim),
                "description": desc,
                "phrases": phrases,
                "hard": bool(item.get("hard", True)),
            })
        elif isinstance(item, (list, tuple)):
            phrases = [str(x) for x in item if str(x).strip()]
            if phrases:
                exclusion_clauses.append({
                    "clause_id": f"E{idx_start}",
                    "dimension": default_dim,
                    "description": " / ".join(phrases),
                    "phrases": phrases,
                    "hard": True,
                })
        elif isinstance(item, str) and item.strip():
            exclusion_clauses.append({
                "clause_id": f"E{idx_start}",
                "dimension": default_dim,
                "description": item.strip(),
                "phrases": [item.strip()],
                "hard": True,
            })

    # Plan overrides/augments clauses if supplied
    plan = plan if isinstance(plan, dict) else {}
    if plan.get("inclusion_clauses"):
        for it in plan["inclusion_clauses"]:
            add_inc_item(it, "topic", len(inclusion_clauses) + 1)
    else:
        for key in ("inclusion_criteria", "include", "must", "include_keywords", "required_criteria"):
            val = raw_criteria.get(key)
            if isinstance(val, list):
                for it in val:
                    add_inc_item(it, "topic", len(inclusion_clauses) + 1)
                if val:
                    break
        # Optional structured dimension shortcuts
        for dim_key, dim_name in (
            ("research_object", "research_object"),
            ("population", "population"),
            ("methods", "method"),
            ("method", "method"),
            ("outcomes", "outcome"),
            ("intervention", "intervention"),
        ):
            val = raw_criteria.get(dim_key)
            if val:
                if isinstance(val, list) and all(isinstance(x, str) for x in val):
                    add_inc_item({"dimension": dim_name, "description": f"{dim_name}: {' / '.join(val)}", "phrases": val}, dim_name, len(inclusion_clauses) + 1)
                elif isinstance(val, str):
                    add_inc_item({"dimension": dim_name, "description": f"{dim_name}: {val}", "phrases": [val]}, dim_name, len(inclusion_clauses) + 1)

    if plan.get("exclusion_clauses"):
        for it in plan["exclusion_clauses"]:
            add_exc_item(it, "exclusion", len(exclusion_clauses) + 1)
    else:
        for key in ("exclusion_criteria", "exclude", "exclude_keywords"):
            val = raw_criteria.get(key)
            if isinstance(val, list):
                for it in val:
                    add_exc_item(it, "exclusion", len(exclusion_clauses) + 1)
                if val:
                    break

    # Time range
    time_range = plan.get("time_range") or raw_criteria.get("time_range") or raw_criteria.get("year_range")
    if time_range is None and (raw_criteria.get("min_year") is not None or raw_criteria.get("max_year") is not None):
        lo = raw_criteria.get("min_year", 1800)
        hi = raw_criteria.get("max_year", 2100)
        time_range = [lo, hi]
    parsed_time_range = None
    if isinstance(time_range, (list, tuple)) and len(time_range) >= 2:
        lo, hi = parse_year(time_range[0]), parse_year(time_range[1])
        if lo is not None and hi is not None:
            if lo > hi:
                criteria_conflicts.append({
                    "conflict_id": "CF-CRIT-TIME",
                    "kind": "criteria_time_range_inverted",
                    "severity": "high",
                    "details": {"declared_time_range": [lo, hi]},
                    "resolution": "time_range disabled pending human clarification",
                    "needs_human": True,
                })
            else:
                parsed_time_range = [lo, hi]

    allowed_types = [s.casefold() for s in as_list(plan.get("study_types") or raw_criteria.get("study_types") or raw_criteria.get("allowed_study_types") or raw_criteria.get("study_type"))]
    excluded_types = [s.casefold() for s in as_list(plan.get("excluded_study_types") or raw_criteria.get("excluded_study_types"))]
    st_overlap = sorted(set(allowed_types) & set(excluded_types))
    if st_overlap:
        criteria_conflicts.append({
            "conflict_id": "CF-CRIT-STYPE",
            "kind": "criteria_study_type_conflict",
            "severity": "high",
            "details": {"overlapping_study_types": st_overlap},
            "resolution": "overlapping study types flagged; records matching overlapping types require human review",
            "needs_human": True,
        })

    # Detect include vs exclude phrase overlap
    inc_norm_map = {norm(p): (cl["clause_id"], p) for cl in inclusion_clauses for p in cl["phrases"] if norm(p)}
    exc_norm_map = {norm(p): (cl["clause_id"], p) for cl in exclusion_clauses for p in cl["phrases"] if norm(p)}
    phrase_overlap = sorted(set(inc_norm_map) & set(exc_norm_map))
    if phrase_overlap:
        criteria_conflicts.append({
            "conflict_id": "CF-CRIT-OVERLAP",
            "kind": "criteria_include_exclude_overlap",
            "severity": "high",
            "details": {
                "overlapping_phrases": [
                    {"normalized": np, "include_clause": inc_norm_map[np][0], "exclude_clause": exc_norm_map[np][0]}
                    for np in phrase_overlap
                ]
            },
            "resolution": "records hitting overlapping phrase escalated to pending/human_adjudication",
            "needs_human": True,
        })

    # Weights
    raw_weights = plan.get("weights") or raw_criteria.get("weights") or raw_criteria.get("criteria_weights")
    weights = dict(DEFAULT_WEIGHTS)
    if isinstance(raw_weights, dict) and raw_weights:
        valid = True
        merged_w = {}
        for k, default_v in DEFAULT_WEIGHTS.items():
            v = raw_weights.get(k, default_v)
            try:
                fv = float(v)
            except (TypeError, ValueError):
                valid = False
                break
            if not math.isfinite(fv) or fv < 0:
                valid = False
                break
            merged_w[k] = fv
        total_w = sum(merged_w.values()) if valid else 0.0
        if valid and total_w > 0:
            weights = {k: round(100.0 * v / total_w, 4) for k, v in merged_w.items()}
            # Adjust rounding residue so exact sum == 100.0
            diff = round(100.0 - sum(weights.values()), 4)
            weights["inclusion_coverage"] = round(weights["inclusion_coverage"] + diff, 4)
        else:
            criteria_conflicts.append({
                "conflict_id": "CF-CRIT-WEIGHTS",
                "kind": "criteria_invalid_weights",
                "severity": "medium",
                "details": {"declared_weights": raw_weights},
                "resolution": "reverted to default 100-point weights",
                "needs_human": False,
            })

    return {
        "inclusion_clauses": inclusion_clauses,
        "exclusion_clauses": exclusion_clauses,
        "time_range": parsed_time_range,
        "allowed_study_types": allowed_types,
        "excluded_study_types": excluded_types,
        "overlapping_phrases": set(phrase_overlap),
        "overlapping_study_types": set(st_overlap),
        "weights": weights,
        "criteria_conflicts": criteria_conflicts,
    }


def compile_phrase_regex(phrase):
    """Compile word-boundary-aware regex matching raw text (ASCII flexible whitespace/hyphen, CJK substring)."""
    p = str(phrase or "").strip()
    if not p:
        return None
    if CJK_RE.search(p):
        # Allow optional whitespace between CJK chunks and ASCII tokens
        parts = [re.escape(tok) for tok in re.split(r"\s+", p) if tok]
        pat = r"\s*".join(parts)
        return re.compile(pat, re.IGNORECASE)
    tokens = [tok for tok in re.split(r"[\s\-_/]+", p) if tok]
    if not tokens:
        return None
    escaped = []
    for idx, tok in enumerate(tokens):
        e = re.escape(tok)
        if idx == len(tokens) - 1 and re.fullmatch(r"[A-Za-z]{3,}", tok) and not tok.lower().endswith("s"):
            e = e + r"s?"
        escaped.append(e)
    body = r"[\s\-_/,:;]+".join(escaped)
    pat = r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])"
    return re.compile(pat, re.IGNORECASE)


def extract_sentence_window(raw_text, start, end, max_len=200):
    """Return verbatim substring (quote, char_start, char_end) from raw_text enclosing [start, end]."""
    n = len(raw_text)
    # Expand left to sentence boundary or limit
    left = max(0, start - 90)
    for sep in (". ", "; ", "。", "；", "\n"):
        pos = raw_text.rfind(sep, left, start)
        if pos != -1:
            left = max(left, pos + len(sep))
    # Expand right to sentence boundary or limit
    right = min(n, end + 110)
    best_r = right
    for sep in (". ", "; ", "。", "；", "\n"):
        pos = raw_text.find(sep, end, right)
        if pos != -1:
            best_r = min(best_r, pos + len(sep.rstrip()))
    right = best_r
    # Trim leading/trailing whitespace while keeping exact offsets
    while left < start and raw_text[left].isspace():
        left += 1
    while right > end and raw_text[right - 1].isspace():
        right -= 1
    if right - left > max_len:
        left = max(0, start - 40)
        right = min(n, end + 60)
        while left < start and raw_text[left].isspace():
            left += 1
        while right > end and raw_text[right - 1].isspace():
            right -= 1
    return raw_text[left:right], left, right


def is_negated_or_rhetorical(raw_text, start, end, phrase, field, is_exclude=False):
    left_ctx = raw_text[max(0, start - 40):start]
    if EN_NEGATION_RE.search(left_ctx) or ZH_NEGATION_RE.search(left_ctx):
        return "negated"
    if is_exclude and field == "abstract" and norm(phrase) in ("review", "reviews"):
        window = raw_text[max(0, start - 25):min(len(raw_text), end + 15)]
        if RHETORICAL_REVIEW_RE.search(window):
            return "rhetorical_review_mention"
    return None


def find_verbatim_matches(texts, phrases, clause_id, clause_type, is_exclude=False):
    """Find verbatim matches across title and abstract with exact raw character offsets."""
    hits = []
    exemptions = []
    for field in ("title", "abstract"):
        raw = texts.get(field) or ""
        if not raw or (field == "abstract" and is_stub_abstract(raw)):
            continue
        for kw in phrases:
            rx = compile_phrase_regex(kw)
            if rx is None:
                continue
            found_valid = False
            for m in rx.finditer(raw):
                exempt = is_negated_or_rhetorical(raw, m.start(), m.end(), kw, field, is_exclude=is_exclude)
                quote, q_start, q_end = extract_sentence_window(raw, m.start(), m.end())
                entry = {
                    "clause_id": clause_id,
                    "clause_type": clause_type,
                    "field": field,
                    "matched_phrase": kw,
                    "matched_text": raw[m.start():m.end()],
                    "quote": quote,
                    "char_start": q_start,
                    "char_end": q_end,
                    "match_start": m.start(),
                    "match_end": m.end(),
                    "verbatim_verified": (raw[q_start:q_end] == quote),
                    "source": "rule_extractor",
                }
                if exempt:
                    entry["exemption_reason"] = exempt
                    exemptions.append(entry)
                    continue
                hits.append(entry)
                found_valid = True
                break
            if found_valid:
                break
    return hits, exemptions


def verify_plan_quote(raw_text, quote):
    """Verify an agent-supplied quote verbatim in raw_text, returning (exact_quote, start, end) or None."""
    if not raw_text or not quote:
        return None
    idx = raw_text.find(quote)
    if idx >= 0:
        return quote, idx, idx + len(quote)
    # Try whitespace-flexible exact slice matching so minor newline wrapping still maps to exact raw substring
    q_parts = [re.escape(p) for p in quote.strip().split() if p]
    if not q_parts:
        return None
    m = re.search(r"\s+".join(q_parts), raw_text)
    if m:
        return raw_text[m.start():m.end()], m.start(), m.end()
    return None


def title_similarity(t1, t2):
    if not t1 or not t2:
        return 0.0, 0.0
    seq = difflib.SequenceMatcher(None, t1, t2).ratio()
    s1, s2 = set(t1.split()), set(t2.split())
    jac = (len(s1 & s2) / len(s1 | s2)) if (s1 and s2) else 0.0
    return seq, jac


def match_duplicate_cluster(cand, rep):
    """Return merge_reason string if cand belongs to rep's duplicate/version cluster, else None."""
    if cand["_doi"] and rep["_doi"] and cand["_doi"] == rep["_doi"]:
        return "exact_doi"
    if cand["_arxiv"] and rep["_arxiv"] and cand["_arxiv"] == rep["_arxiv"]:
        return "exact_arxiv_id"
    t1, t2 = cand["_clean_title"], rep["_clean_title"]
    min_len = 4 if (CJK_RE.search(t1) or CJK_RE.search(t2)) else 12
    y1, y2 = cand["_year"], rep["_year"]
    ydiff = abs(y1 - y2) if (y1 is not None and y2 is not None) else None
    preprint_pair = ("preprint" in (cand["_version_type"], rep["_version_type"]))
    # Never falsely merge two distinct non-preprint published DOIs
    if cand["_doi"] and rep["_doi"] and cand["_doi"] != rep["_doi"] and not preprint_pair:
        return None
    auth_overlap = bool(cand["_surnames"] and rep["_surnames"] and (cand["_surnames"] & rep["_surnames"]))
    auth_disjoint = bool(cand["_surnames"] and rep["_surnames"] and not (cand["_surnames"] & rep["_surnames"]))

    if t1 and t2 and len(t1) >= min_len and t1 == t2:
        if ydiff is None or ydiff == 0:
            return "preprint_published_match" if preprint_pair else "exact_title_same_year"
        if ydiff <= 3 and not auth_disjoint:
            return "preprint_published_match" if preprint_pair else "exact_title_version_match"
        return None

    if t1 and t2 and len(t1) >= 20 and len(t2) >= 20:
        seq, jac = title_similarity(t1, t2)
        if seq >= 0.90 and jac >= 0.82 and (ydiff is None or ydiff <= 2):
            if (preprint_pair or auth_overlap) and not auth_disjoint:
                return "preprint_published_match" if preprint_pair else "near_duplicate_title_author"
    return None


def canonical_priority(rec):
    vt_score = {"published": 2, "unknown": 1, "preprint": 0}.get(rec["_version_type"], 1)
    non_preprint_doi = 1 if (rec["_doi"] and not any(rec["_doi"].startswith(p) for p in PREPRINT_DOI_PREFIXES)) else 0
    has_abs = 1 if not is_stub_abstract(rec.get("abstract")) else 0
    completeness = sum(
        1 for f in ("title", "abstract", "year", "journal", "venue", "authors", "study_type", "doi")
        if rec.get(f) not in (None, "", [])
    )
    return (vt_score, non_preprint_doi, has_abs, completeness, -rec["_input_index"])


def merge_duplicates(raw_candidates, errors):
    prepared = []
    skipped_malformed = 0
    for idx, c in enumerate(raw_candidates):
        if not isinstance(c, dict):
            skipped_malformed += 1
            errors.append({"code": "candidate_not_object", "index": idx, "message": "non-object candidate skipped"})
            continue
        rec = dict(c)
        rid = None
        for fk in ("id", "record_id", "paper_id", "doc_id", "uid", "pmid"):
            if rec.get(fk) is not None and str(rec.get(fk)).strip():
                rid = str(rec.get(fk)).strip()
                break
        if not rid:
            rid = f"cand-{idx + 1}"
            errors.append({"code": "candidate_id_missing", "index": idx, "assigned": rid})
        rec["id"] = rid
        # Normalize common alias fields without fabricating missing data
        if not rec.get("title") and rec.get("paper_title"):
            rec["title"] = rec["paper_title"]
        if not rec.get("abstract"):
            for ak in ("summary", "snippet", "body", "text"):
                if rec.get(ak):
                    rec["abstract"] = rec[ak]
                    break
        if not rec.get("journal") and rec.get("venue"):
            rec["journal"] = rec["venue"]
        if not rec.get("study_type"):
            for sk in ("document_type", "article_type", "publication_type", "type"):
                if rec.get(sk):
                    rec["study_type"] = rec[sk]
                    break
        rec["_input_index"] = idx
        rec["_doi"] = norm_doi(rec.get("doi"))
        rec["_arxiv"] = extract_arxiv_id(rec)
        rec["_year"] = parse_year(rec.get("year") if rec.get("year") is not None else (rec.get("pub_year") or rec.get("publication_year") or rec.get("date")))
        rec["_clean_title"] = clean_title_norm(rec.get("title"))
        rec["_surnames"] = author_surnames(rec.get("authors"))
        rec["_version_type"] = detect_version_type(rec)
        rec["_opinions"] = extract_opinions_from_record(rec, rid)
        prepared.append(rec)

    clusters = []
    for rec in prepared:
        matched_cluster = None
        matched_reason = None
        for cl in clusters:
            for member in cl["members"]:
                reason = match_duplicate_cluster(rec, member)
                if reason:
                    matched_cluster = cl
                    matched_reason = reason
                    break
            if matched_cluster is not None:
                break
        if matched_cluster is None:
            clusters.append({"members": [rec], "reasons": []})
        else:
            matched_cluster["members"].append(rec)
            matched_cluster["reasons"].append(matched_reason)

    canonical_records = []
    merged_summary = []
    for cl in clusters:
        members = cl["members"]
        # Pick canonical record (prefer published over preprint, richer metadata)
        ranked_members = sorted(members, key=canonical_priority, reverse=True)
        primary = dict(ranked_members[0])
        others = ranked_members[1:]
        merge_flags = []
        all_opinions = list(primary.get("_opinions", []))
        merged_ids = []
        merged_versions = [{
            "id": primary["id"],
            "input_index": primary["_input_index"],
            "doi": primary["_doi"],
            "arxiv_id": primary["_arxiv"],
            "year": primary["_year"],
            "venue": primary.get("journal") or primary.get("venue"),
            "version_type": primary["_version_type"],
            "source_export": primary.get("source_export") or primary.get("source_db"),
            "is_canonical": True,
        }]

        if others:
            vtypes = {m["_version_type"] for m in members}
            if "preprint" in vtypes and "published" in vtypes:
                merge_flags.append("preprint_published_merged")
            for other in others:
                all_opinions.extend(other.get("_opinions", []))
                ref_id = other["id"] if other["id"] != primary["id"] else f"{other['id']}#row{other['_input_index'] + 1}"
                merged_ids.append(ref_id)
                merged_versions.append({
                    "id": other["id"],
                    "ref_id": ref_id,
                    "input_index": other["_input_index"],
                    "doi": other["_doi"],
                    "arxiv_id": other["_arxiv"],
                    "year": other["_year"],
                    "venue": other.get("journal") or other.get("venue"),
                    "version_type": other["_version_type"],
                    "source_export": other.get("source_export") or other.get("source_db"),
                    "is_canonical": False,
                })
                # Backfill strictly empty fields only
                for field in ("abstract", "title", "journal", "venue", "study_type", "url", "method", "population"):
                    p_empty = is_stub_abstract(primary.get(field)) if field == "abstract" else (not str(primary.get(field) or "").strip())
                    o_present = (not is_stub_abstract(other.get(field))) if field == "abstract" else bool(str(other.get(field) or "").strip())
                    if p_empty and o_present:
                        primary[field] = other[field]
                        merge_flags.append(f"filled_{field}_from_merged")
                if primary["_year"] is None and other["_year"] is not None:
                    primary["_year"] = other["_year"]
                    primary["year"] = other["_year"]
                    merge_flags.append("filled_year_from_merged")
                if primary["_doi"] is None and other["_doi"] is not None:
                    primary["_doi"] = other["_doi"]
                    primary["doi"] = other.get("doi")
                    merge_flags.append("filled_doi_from_merged")
                if not primary.get("authors") and other.get("authors"):
                    primary["authors"] = other["authors"]
                    merge_flags.append("filled_authors_from_merged")

                # Conflict checks
                if primary["_year"] is not None and other["_year"] is not None and primary["_year"] != other["_year"]:
                    is_expected_lag = (
                        primary["_version_type"] == "published"
                        and other["_version_type"] == "preprint"
                        and 0 < (primary["_year"] - other["_year"]) <= 3
                    )
                    if is_expected_lag:
                        merge_flags.append("preprint_to_published_year_lag")
                    else:
                        merge_flags.append("version_year_conflict")
                if norm(primary.get("title")) and norm(other.get("title")) and norm(primary.get("title")) != norm(other.get("title")):
                    if clean_title_norm(primary.get("title")) != clean_title_norm(other.get("title")):
                        merge_flags.append("version_title_differs")
                if primary["_doi"] and other["_doi"] and primary["_doi"] != other["_doi"]:
                    if not (primary["_version_type"] == "published" and other["_version_type"] == "preprint"):
                        merge_flags.append("version_doi_differs")
                if not is_stub_abstract(primary.get("abstract")) and not is_stub_abstract(other.get("abstract")):
                    sim, _ = title_similarity(norm(primary.get("abstract")), norm(other.get("abstract")))
                    if sim < 0.55 and not (primary["_version_type"] == "published" and other["_version_type"] == "preprint"):
                        merge_flags.append("version_abstract_differs")

            merged_summary.append({
                "canonical_id": primary["id"],
                "merged_ids": sorted(merged_ids),
                "merge_reasons": sorted(set(cl["reasons"])),
                "canonical_version_type": primary["_version_type"],
                "doi": primary["_doi"],
                "title": primary.get("title"),
                "year": primary["_year"],
                "flags": sorted(set(merge_flags)),
                "versions": merged_versions,
            })

        primary["_merged_ids"] = sorted(merged_ids)
        primary["_merged_versions"] = merged_versions
        primary["_merge_flags"] = sorted(set(merge_flags))
        primary["_merge_reasons"] = sorted(set(cl["reasons"]))
        primary["_all_opinions"] = all_opinions
        canonical_records.append(primary)

    return canonical_records, merged_summary, skipped_malformed


def infer_study_design_bucket(rec, plan_study_type=None):
    st = str(plan_study_type or rec.get("study_type") or "").strip().casefold()
    if st:
        if any(r in st for r in REVIEW_STUDY_TYPES):
            return "review_or_secondary", st
        if any(p in st for p in PRIMARY_STUDY_TYPES):
            return "primary", st
        return "other_specified", st
    # Check title only for obvious explicit review label (never fabricate study_type field)
    title_l = str(rec.get("title") or "").casefold()
    if re.search(r"\b(?:systematic\s+review|scoping\s+review|narrative\s+review|meta[\-\s]analysis|review\s+article|a\s+review\s+of)\b|综述", title_l):
        return "review_or_secondary", ""
    return "unspecified", ""


def screen_one(rec, crit, pool_years, plan_assessments=None):
    record_id = str(rec["id"])
    raw_title = str(rec.get("title") or "")
    raw_abstract = str(rec.get("abstract") or "")
    texts = {"title": raw_title, "abstract": raw_abstract}
    year_i = rec.get("_year")

    missing = []
    if not raw_title.strip():
        missing.append("title")
    abstract_stub = is_stub_abstract(raw_abstract)
    if not raw_abstract.strip():
        missing.append("abstract")
    elif abstract_stub:
        missing.append("abstract_stub")
    if year_i is None:
        missing.append("year")

    flags = []
    evidence = []
    clause_evaluations = []
    item_uncertainties = []
    item_conflicts = []
    item_errors = []
    human_prompts = []
    rationale = []

    if missing:
        flags.append("missing_fields")
        if "abstract_stub" in missing:
            flags.append("insufficient_abstract")
        item_uncertainties.append({
            "id": record_id,
            "kind": "missing_fields",
            "missing_fields": sorted(set(missing)),
            "note": "missing or non-informative fields not fabricated",
        })

    # Optional agent-assisted plan assessment for this record (with mechanical verbatim verification!)
    rec_plan = (plan_assessments or {}).get(record_id) if isinstance(plan_assessments, dict) else None
    plan_by_clause = {}
    if isinstance(rec_plan, dict):
        for cj in rec_plan.get("clause_judgments") or []:
            if isinstance(cj, dict) and cj.get("clause_id"):
                plan_by_clause[str(cj["clause_id"])] = cj

    # 1. Evaluate Exclusion Clauses (E1..Em)
    hard_exclude_reasons = []
    overlapping_phrase_hit = False
    for cl in crit["exclusion_clauses"]:
        cid = cl["clause_id"]
        cj = plan_by_clause.get(cid)
        hits = []
        exemptions = []
        status = "not_triggered"
        if cj and str(cj.get("status", "")).lower() in ("triggered", "matched", "not_triggered", "exempted_negation"):
            st_plan = str(cj["status"]).lower()
            if st_plan in ("triggered", "matched"):
                fld = str(cj.get("field") or "abstract")
                verified = verify_plan_quote(texts.get(fld, ""), str(cj.get("quote") or ""))
                if verified:
                    vq, qs, qe = verified
                    hits.append({
                        "clause_id": cid, "clause_type": "exclude", "field": fld,
                        "matched_phrase": cl["description"], "matched_text": vq,
                        "quote": vq, "char_start": qs, "char_end": qe,
                        "verbatim_verified": True, "source": "agent_plan_verified",
                    })
                    status = "triggered"
                else:
                    item_errors.append({
                        "code": "unverified_plan_quote", "id": record_id, "clause_id": cid,
                        "message": "agent plan quote not found verbatim in raw record text; fell back to rule extractor",
                    })
                    flags.append("unverified_plan_quote")
            else:
                status = st_plan
        if not hits and status == "not_triggered":
            hits, exemptions = find_verbatim_matches(texts, cl["phrases"], cid, "exclude", is_exclude=True)
            if hits:
                status = "triggered"
            elif exemptions:
                status = "exempted_negation"
                flags.append("contextual_exclude_term_ignored")
                item_uncertainties.append({
                    "id": record_id, "kind": "contextual_exclude_term_ignored", "clause_id": cid,
                    "note": f"exclusion phrase appeared in negated/rhetorical context: {exemptions[0]['quote']}",
                })
        if status == "triggered":
            if any(norm(h.get("matched_phrase")) in crit["overlapping_phrases"] for h in hits):
                overlapping_phrase_hit = True
                flags.append("criteria_overlap_hit")
                human_prompts.append(f"Resolve conflicting include/exclude criteria for clause {cid}")
            elif cl.get("hard", True):
                hard_exclude_reasons.append(f"{cid}:{cl['description']}")
                rationale.append(f"命中排除条款 {cid} ({cl['description']})")
            evidence.extend(hits[:1])
        clause_evaluations.append({
            "clause_id": cid, "clause_type": "exclude", "dimension": cl["dimension"],
            "description": cl["description"], "hard": cl.get("hard", True),
            "status": status, "evidence": hits[:1] if hits else exemptions[:1],
        })

    # 2. Evaluate Time Range Clause (E_TIME)
    missing_year_for_range = False
    if crit["time_range"]:
        lo, hi = crit["time_range"]
        if year_i is None:
            missing_year_for_range = True
            flags.append("missing_year_for_time_range")
            human_prompts.append(f"Verify publication year against required time_range [{lo}, {hi}]")
            clause_evaluations.append({
                "clause_id": "E_TIME", "clause_type": "exclude", "dimension": "time_range",
                "description": f"Publication year within [{lo}, {hi}]", "hard": True,
                "status": "insufficient_info", "evidence": [],
            })
        elif year_i < lo or year_i > hi:
            hard_exclude_reasons.append(f"out_of_time_range({year_i} not in {lo}-{hi})")
            rationale.append(f"年份 {year_i} 超出限定范围 [{lo}, {hi}]")
            clause_evaluations.append({
                "clause_id": "E_TIME", "clause_type": "exclude", "dimension": "time_range",
                "description": f"Publication year within [{lo}, {hi}]", "hard": True,
                "status": "triggered", "evidence": [],
            })
        else:
            clause_evaluations.append({
                "clause_id": "E_TIME", "clause_type": "exclude", "dimension": "time_range",
                "description": f"Publication year within [{lo}, {hi}]", "hard": True,
                "status": "not_triggered", "evidence": [],
            })

    # 3. Evaluate Study Type Clause (E_STUDY_TYPE)
    plan_st = rec_plan.get("study_type_assessed") if isinstance(rec_plan, dict) else None
    design_bucket, norm_st = infer_study_design_bucket(rec, plan_st)
    missing_study_type = False
    if crit["allowed_study_types"] or crit["excluded_study_types"]:
        if not norm_st:
            missing_study_type = True
            flags.append("missing_study_type")
            item_uncertainties.append({
                "id": record_id, "kind": "missing_study_type",
                "note": "study_type not specified in metadata while study_type filter is active",
            })
            st_status = "insufficient_info"
        elif norm_st in crit["overlapping_study_types"]:
            overlapping_phrase_hit = True
            flags.append("criteria_study_type_conflict_hit")
            human_prompts.append(f"Resolve conflicting allowed/excluded study_type rule for '{norm_st}'")
            st_status = "insufficient_info"
        elif (crit["excluded_study_types"] and norm_st in crit["excluded_study_types"]) or (
            crit["allowed_study_types"] and norm_st not in crit["allowed_study_types"]
        ):
            hard_exclude_reasons.append(f"study_type_mismatch({norm_st})")
            rationale.append(f"研究类型 '{norm_st}' 不符合要求")
            st_status = "triggered"
        else:
            st_status = "not_triggered"
        clause_evaluations.append({
            "clause_id": "E_STUDY_TYPE", "clause_type": "exclude", "dimension": "study_type",
            "description": f"Allowed study types: {crit['allowed_study_types']} | Excluded: {crit['excluded_study_types']}",
            "hard": True, "status": st_status, "evidence": [],
        })

    # 4. Evaluate Inclusion Clauses (I1..Ik)
    inc_clauses = crit["inclusion_clauses"]
    matched_count = 0
    required_total = sum(1 for cl in inc_clauses if cl.get("required", True))
    required_matched = 0
    matched_clause_ids = []
    weighted_inc_num, weighted_inc_den = 0.0, 0.0
    weighted_depth_num = 0.0
    abstract_evidence_count = 0
    title_only_clauses = 0

    for cl in inc_clauses:
        cid = cl["clause_id"]
        w = max(0.0, float(cl.get("weight", 1.0)))
        weighted_inc_den += w
        cj = plan_by_clause.get(cid)
        cl_hits = []
        cl_status = "unmatched"
        if cj and str(cj.get("status", "")).lower() in ("matched", "partial", "unmatched", "insufficient_info"):
            st_plan = str(cj["status"]).lower()
            if st_plan in ("matched", "partial"):
                fld = str(cj.get("field") or "abstract")
                verified = verify_plan_quote(texts.get(fld, ""), str(cj.get("quote") or ""))
                if verified:
                    vq, qs, qe = verified
                    cl_hits.append({
                        "clause_id": cid, "clause_type": "include", "field": fld,
                        "matched_phrase": cl["description"], "matched_text": vq,
                        "quote": vq, "char_start": qs, "char_end": qe,
                        "verbatim_verified": True, "source": "agent_plan_verified",
                    })
                    cl_status = st_plan
                else:
                    item_errors.append({
                        "code": "unverified_plan_quote", "id": record_id, "clause_id": cid,
                        "message": "agent plan quote not found verbatim in raw record text; fell back to rule extractor",
                    })
                    flags.append("unverified_plan_quote")
            else:
                cl_status = st_plan
        if not cl_hits and cl_status in ("unmatched",):
            rule_hits, rule_exempt = find_verbatim_matches(texts, cl["phrases"], cid, "include", is_exclude=False)
            if rule_hits:
                cl_hits = rule_hits
                cl_status = "matched"
            elif rule_exempt:
                cl_status = "unmatched"
                flags.append("negated_inclusion_mention")
            elif "title" in missing or "abstract" in missing or "abstract_stub" in missing:
                cl_status = "insufficient_info"

        fields_hit = {h["field"] for h in cl_hits}
        if cl_status == "matched":
            matched_count += 1
            matched_clause_ids.append(cid)
            if cl.get("required", True):
                required_matched += 1
            weighted_inc_num += w * 1.0
        elif cl_status == "partial":
            matched_count += 1
            matched_clause_ids.append(cid)
            weighted_inc_num += w * 0.5

        if cl_status in ("matched", "partial"):
            if "abstract" in fields_hit and "title" in fields_hit:
                depth = 1.0
                abstract_evidence_count += 1
            elif "abstract" in fields_hit:
                depth = 0.85
                abstract_evidence_count += 1
            elif "title" in fields_hit:
                depth = 0.35
                title_only_clauses += 1
            else:
                depth = 0.50
            weighted_depth_num += w * depth
            # Keep abstract evidence preferentially, plus title if also hit
            cl_hits_sorted = sorted(cl_hits, key=lambda h: 0 if h["field"] == "abstract" else 1)
            evidence.extend(cl_hits_sorted[:2])

        clause_evaluations.append({
            "clause_id": cid, "clause_type": "include", "dimension": cl["dimension"],
            "description": cl["description"], "required": cl.get("required", True),
            "weight": w, "status": cl_status, "evidence": cl_hits[:2],
        })

    # 5. Annotator / Export Opinion Analysis
    opinions = rec.get("_all_opinions") or []
    op_polarities = sorted({o["polarity"] for o in opinions if o["polarity"] != "unknown"})
    has_annotator_disagreement = len(op_polarities) >= 2 and ("retain" in op_polarities and "exclude" in op_polarities)
    has_minor_opinion_split = len(op_polarities) >= 2 and not has_annotator_disagreement
    if has_annotator_disagreement:
        flags.append("annotator_disagreement")
        if any(o["reviewer"].startswith("export:") for o in opinions):
            flags.append("export_label_conflict")
        human_prompts.append(
            "Adjudicate conflicting reviewer/export opinions: "
            + ", ".join(f"{o['reviewer']}={o['decision']}" for o in opinions)
        )
    elif has_minor_opinion_split:
        flags.append("annotator_uncertainty_split")
        human_prompts.append("Confirm borderline annotator split (" + ", ".join(f"{o['reviewer']}={o['decision']}" for o in opinions) + ")")

    # 6. Determine Objective Label (before conflict override)
    total_inc = len(inc_clauses)
    title_only_all = (matched_count > 0 and abstract_evidence_count == 0 and title_only_clauses == matched_count)
    if title_only_all:
        flags.append("title_only_match_risk")
        human_prompts.append("Keywords matched only in title with zero abstract evidence; verify true methodological/object fit")

    if hard_exclude_reasons:
        objective_label = "exclude"
        if total_inc and required_matched == required_total and matched_count == total_inc:
            relevance_tier = "direct"
        elif matched_count > 0:
            relevance_tier = "indirect"
        else:
            relevance_tier = "irrelevant"
    elif "title" in missing or "abstract" in missing or "abstract_stub" in missing:
        objective_label = "pending"
        relevance_tier = "uncertain"
        rationale.append("标题或摘要缺失/无实质信息，转人工复核")
        human_prompts.append("Retrieve full title/abstract before final inclusion decision")
    elif total_inc == 0:
        objective_label = "pending"
        relevance_tier = "uncertain"
        rationale.append("未提供纳入条件，无法自动判定相关性")
        human_prompts.append("Define explicit inclusion criteria clauses")
    elif overlapping_phrase_hit:
        objective_label = "pending"
        relevance_tier = "uncertain"
        rationale.append("命中相互冲突的纳排标准，升级人工裁定")
    elif required_matched == required_total and matched_count == total_inc:
        if missing_year_for_range:
            objective_label = "pending"
            relevance_tier = "uncertain"
            rationale.append(f"命中全部 {total_inc} 项纳入条款，但缺少年份无法校验时间窗，转人工待定")
        elif title_only_all:
            objective_label = "method_reference"
            relevance_tier = "indirect"
            rationale.append(f"仅在标题命中 {matched_count}/{total_inc} 项条款，摘要缺乏直接证据，降级为方法参考并提示人工核查")
        else:
            objective_label = "core_evidence"
            relevance_tier = "direct"
            rationale.append(f"满足全部 {total_inc} 项纳入条款 ({', '.join(matched_clause_ids)}) 且具备摘要直接证据")
    elif matched_count > 0:
        objective_label = "method_reference"
        relevance_tier = "indirect"
        rationale.append(f"部分满足 {matched_count}/{total_inc} 项纳入条款 ({', '.join(matched_clause_ids)})")
    else:
        # Complete title & informative abstract, 0 inclusion matches -> cleanly excluded as irrelevant
        objective_label = "exclude"
        relevance_tier = "irrelevant"
        rationale.append("完整标题与摘要均未命中任何纳入条款 (no_inclusion_criteria_matched)")

    # Check opinion vs objective discrepancy when all opinions agree but disagree with rule
    opinion_rule_discrepancy = False
    if opinions and len(op_polarities) == 1:
        op_pol = op_polarities[0]
        obj_pol = "retain" if objective_label in ("core_evidence", "method_reference") else objective_label
        if (op_pol == "retain" and obj_pol == "exclude") or (op_pol == "exclude" and obj_pol == "retain"):
            opinion_rule_discrepancy = True
            flags.append("opinion_rule_discrepancy")
            human_prompts.append(f"Existing opinion ({op_pol}) contradicts criteria-based decision ({objective_label})")

    # Final label after conflict escalation
    suggested_label = objective_label
    if has_annotator_disagreement or opinion_rule_discrepancy:
        label = "pending"
        relevance_tier = "uncertain"
        triage_bucket = "conflict_adjudication"
        rationale.insert(0, f"存在标注/观点冲突，已升级人工裁定（规则建议: {suggested_label}）")
        item_conflicts.append({
            "conflict_id": f"CF-OP-{record_id}",
            "record_id": record_id,
            "kind": "annotator_disagreement" if has_annotator_disagreement else "opinion_rule_discrepancy",
            "severity": "high",
            "details": {"opinions": opinions, "polarities": op_polarities},
            "rule_based_label": suggested_label,
            "resolution": "escalated_to_pending_human_adjudication",
            "needs_human": True,
        })
    else:
        label = objective_label
        if label == "exclude":
            triage_bucket = "auto_exclude"
        elif label == "pending":
            triage_bucket = "insufficient_info" if ("title" in missing or "abstract" in missing or "abstract_stub" in missing or total_inc == 0) else "borderline_review"
        elif label == "core_evidence":
            triage_bucket = "borderline_review" if (missing_study_type or any(f.startswith("version_") for f in rec.get("_merge_flags", []))) else "auto_retain"
        else:
            triage_bucket = "borderline_review" if (title_only_all or missing_year_for_range or missing_study_type or required_matched < required_total) else "auto_retain"

    decision = "retain" if label in ("core_evidence", "method_reference") else label

    # Merge flags & version conflicts
    mflags = rec.get("_merge_flags") or []
    if mflags:
        flags.extend(mflags)
    if rec.get("_merged_ids"):
        flags.append("merged_versions")
    unresolved_version_conflict = any(
        f in ("version_year_conflict", "version_title_differs", "version_doi_differs", "version_abstract_differs")
        for f in mflags
    )
    if unresolved_version_conflict:
        human_prompts.append(f"Inspect merged version metadata discrepancies: {', '.join(mflags)}")
        item_conflicts.append({
            "conflict_id": f"CF-VER-{record_id}",
            "record_id": record_id,
            "kind": "version_metadata_conflict",
            "severity": "medium",
            "details": {"merge_flags": mflags, "merged_ids": rec.get("_merged_ids", [])},
            "resolution": "canonical_selected_flagged_for_review",
            "needs_human": True,
        })

    # 7. Exact-Sum Multi-Criteria Weighted Scoring (0-100)
    w = crit["weights"]
    s_inc = (weighted_inc_num / weighted_inc_den) if weighted_inc_den > 0 else 0.0
    s_ev = (weighted_depth_num / weighted_inc_den) if weighted_inc_den > 0 else 0.0

    if crit["allowed_study_types"] or crit["excluded_study_types"]:
        if norm_st and norm_st in crit["allowed_study_types"] and norm_st not in crit["excluded_study_types"]:
            s_des = 1.0
        elif not norm_st:
            s_des = 0.4
        else:
            s_des = 0.0
    else:
        if design_bucket == "primary":
            s_des = 1.0
        elif design_bucket == "review_or_secondary":
            s_des = 0.3
        else:
            s_des = 0.7

    if crit["time_range"]:
        lo, hi = crit["time_range"]
        if year_i is not None and lo <= year_i <= hi:
            s_time = 0.4 + 0.6 * ((year_i - lo) / max(1, hi - lo))
        else:
            s_time = 0.0
    elif year_i is not None and pool_years:
        lo, hi = min(pool_years), max(pool_years)
        s_time = 0.7 if lo == hi else (0.4 + 0.6 * ((year_i - lo) / max(1, hi - lo)))
    else:
        s_time = 0.0

    s_meta = 0.0
    if raw_title.strip():
        s_meta += 0.25
    if not abstract_stub:
        s_meta += 0.35
    if year_i is not None:
        s_meta += 0.15
    if rec.get("authors") or rec.get("journal") or rec.get("venue"):
        s_meta += 0.15
    if rec.get("_doi") or rec.get("url") or rec.get("_arxiv"):
        s_meta += 0.10
    if has_annotator_disagreement or opinion_rule_discrepancy:
        s_meta -= 0.25
    if unresolved_version_conflict:
        s_meta -= 0.15
    s_meta = max(0.0, min(1.0, s_meta))

    subscores = {
        "inclusion_coverage": round(s_inc, 4),
        "evidence_depth": round(s_ev, 4),
        "study_design_fit": round(s_des, 4),
        "temporal_relevance": round(s_time, 4),
        "metadata_integrity": round(s_meta, 4),
    }
    components = {}
    pre_exc_sum = 0.0
    for k in DEFAULT_WEIGHTS:
        contrib = round(w[k] * subscores[k], 4)
        components[k] = {"subscore": subscores[k], "weight": w[k], "contribution": contrib}
        pre_exc_sum += contrib
    pre_exclusion_score = round(min(100.0, max(0.0, pre_exc_sum)), 3)
    exclusion_zeroed = (label == "exclude")
    final_score = 0.0 if exclusion_zeroed else pre_exclusion_score

    # 8. Confidence Calculation
    conf = 0.95
    if "title" in missing or "abstract" in missing or "abstract_stub" in missing:
        conf -= 0.45
    if missing_year_for_range:
        conf -= 0.30
    elif "year" in missing:
        conf -= 0.10
    if missing_study_type:
        conf -= 0.15
    if has_annotator_disagreement or opinion_rule_discrepancy:
        conf -= 0.40
    elif has_minor_opinion_split:
        conf -= 0.15
    if unresolved_version_conflict:
        conf -= 0.15
    if title_only_all:
        conf -= 0.25
    if total_inc == 0:
        conf -= 0.50
    confidence_score = round(max(0.05, min(1.0, conf)), 3)
    confidence = "high" if confidence_score >= 0.80 else ("medium" if confidence_score >= 0.55 else "low")

    needs_human = bool(
        label == "pending"
        or has_annotator_disagreement
        or opinion_rule_discrepancy
        or unresolved_version_conflict
        or title_only_all
        or missing_year_for_range
        or overlapping_phrase_hit
        or "unverified_plan_quote" in flags
    )
    if needs_human:
        flags.append("needs_human")

    item = {
        "id": record_id,
        "title": rec.get("title"),
        "year": year_i,
        "doi": rec.get("doi"),
        "venue": rec.get("journal") or rec.get("venue"),
        "study_type": rec.get("study_type"),
        "version_type": rec.get("_version_type"),
        "label": label,
        "decision": decision,
        "relevance_tier": relevance_tier,
        "triage_bucket": triage_bucket,
        "suggested_label": suggested_label,
        "score": final_score,
        "score_breakdown": {
            "weights": w,
            "components": components,
            "pre_exclusion_score": pre_exclusion_score,
            "exclusion_zeroed": exclusion_zeroed,
            "final_score": final_score,
        },
        "confidence": confidence,
        "confidence_score": confidence_score,
        "clause_evaluations": clause_evaluations,
        "inclusion_matched_count": matched_count,
        "inclusion_total_count": total_inc,
        "abstract_evidence_count": abstract_evidence_count,
        "rationale": "; ".join(rationale) if rationale else "evaluated with explicit criteria",
        "evidence": evidence,
        "flags": sorted(set(flags)),
        "merged_ids": rec.get("_merged_ids", []),
        "merged_versions": rec.get("_merged_versions", []),
        "opinions": opinions,
        "needs_human": needs_human,
        "human_review_prompt": "; ".join(dict.fromkeys(human_prompts)) if human_prompts else None,
    }
    return item, item_uncertainties, item_conflicts, item_errors


def sort_key_tuple(item):
    return (
        LABEL_ORDER[item["label"]],
        -round(float(item["score"]), 4),
        -int(item.get("inclusion_matched_count", 0)),
        -int(item.get("abstract_evidence_count", 0)),
        -round(float(item.get("confidence_score", 0.0)), 4),
        -(item["year"] if item.get("year") is not None else -1),
        str(item["id"]),
    )


def annotate_ranks_and_ties(items):
    """Assign 1-based rank, standard competition rank, tie_group_id, and exact tie_breaker_used."""
    items.sort(key=sort_key_tuple)
    # Identify groups sharing identical (label, score)
    key_counts = {}
    for it in items:
        tk = (it["label"], round(float(it["score"]), 4))
        key_counts[tk] = key_counts.get(tk, 0) + 1

    tie_group_ids = {}
    tie_groups = []
    tg_idx = 0
    prev_tk = None
    comp_rank = 0
    for idx, it in enumerate(items, 1):
        tk = (it["label"], round(float(it["score"]), 4))
        if tk != prev_tk:
            comp_rank = idx
            prev_tk = tk
        it["rank"] = idx
        it["competition_rank"] = comp_rank
        if key_counts[tk] > 1:
            if tk not in tie_group_ids:
                tg_idx += 1
                tie_group_ids[tk] = f"TG-{tg_idx}"
            it["tie_group_id"] = tie_group_ids[tk]
        else:
            it["tie_group_id"] = None
        it["tie_breaker_used"] = None

    # Determine which tie-breaker level separated adjacent tied items
    level_names = [
        None, None,
        "inclusion_matched_count",
        "abstract_evidence_count",
        "confidence_score",
        "year_desc",
        "id_asc",
    ]
    for i in range(len(items)):
        if items[i]["tie_group_id"] is None:
            continue
        reasons = []
        for j in (i - 1, i + 1):
            if 0 <= j < len(items) and items[j]["tie_group_id"] == items[i]["tie_group_id"]:
                ka, kb = sort_key_tuple(items[i]), sort_key_tuple(items[j])
                for lvl in range(2, len(ka)):
                    if ka[lvl] != kb[lvl]:
                        reasons.append(level_names[lvl])
                        break
        items[i]["tie_breaker_used"] = sorted(set(reasons))[0] if reasons else "id_asc"

    for tk, gid in tie_group_ids.items():
        members = [it["id"] for it in items if it["tie_group_id"] == gid]
        tie_groups.append({
            "tie_group_id": gid,
            "label": tk[0],
            "score": tk[1],
            "count": len(members),
            "member_ids": members,
        })

    tie_stats = {
        "tied_item_count": sum(g["count"] for g in tie_groups),
        "tie_group_count": len(tie_groups),
        "largest_tie_group": max((g["count"] for g in tie_groups), default=0),
        "tie_groups": tie_groups,
    }
    return items, tie_stats


def contract_field_names(contract):
    """Extract required top-level field names from output_contract (flexible schemas)."""
    names = []
    if isinstance(contract, dict):
        if "properties" in contract and isinstance(contract["properties"], dict):
            return contract_field_names(contract["properties"])
        if "schema" in contract and isinstance(contract["schema"], dict):
            return contract_field_names(contract["schema"])
        for wrapper in ("fields", "required_fields", "required", "outputs"):
            if set(contract.keys()) == {wrapper} and isinstance(contract[wrapper], (list, dict)):
                return contract_field_names(contract[wrapper])
        if "required" in contract and isinstance(contract["required"], list):
            for n in contract["required"]:
                if isinstance(n, str) and n:
                    names.append(n)
        for key in contract:
            if key not in ("required", "type", "description", "title", "additionalProperties"):
                names.append(str(key))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str) and item:
                names.append(item)
            elif isinstance(item, dict):
                for k in ("name", "field", "key", "id"):
                    if isinstance(item.get(k), str) and item[k]:
                        names.append(item[k])
                        break
    elif isinstance(contract, str) and contract:
        names = [contract]
    out, seen = [], set()
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def apply_output_contract(result, contract, bindings):
    names = contract_field_names(contract)
    unbound = []
    for name in names:
        if name in result:
            continue
        if name in bindings:
            result[name] = bindings[name]
        else:
            result[name] = None
            unbound.append(name)
    if unbound:
        for name in unbound:
            result["uncertainties"].append({
                "kind": "output_contract_field_unbound",
                "field": name,
                "note": "field required by output_contract has no deterministic binding; left null rather than fabricated",
            })
        if result["status"] == "answered":
            result["status"] = "partial"
        note = "some output_contract fields unbound: " + ", ".join(unbound)
        if note not in result["status_reason"]:
            result["status_reason"] = (result["status_reason"] + "; " + note).strip("; ")
    return result


def render_markdown_report(result):
    res = result["result"]
    lines = [
        f"# Literature Screening & Ranking Report (`{result['case_id']}`)",
        "",
        f"- **Status**: `{result['status']}` — {result['status_reason']}",
        f"- **Research Question**: {res['query'] or '(not specified)'}",
        f"- **Coverage**: {res['total_input_candidates']} raw candidate(s) → {res['unique_canonical_count']} unique canonical record(s) ({res['merged_duplicate_count']} merged duplicate(s), {res['skipped_malformed_count']} malformed skipped)",
        f"- **Label Distribution**: `{json.dumps(res['labels'], ensure_ascii=False)}`",
        f"- **Triage Summary**: `{json.dumps(res['triage_summary'], ensure_ascii=False)}`",
        "",
        "## 1. Criteria & Scoring Policy",
        "",
        f"- **Weights (sum=100)**: `{json.dumps(res['ranking_policy']['weights'], ensure_ascii=False)}`",
        f"- **Tie-Breaking Cascade**: `{' -> '.join(res['ranking_policy']['tie_breaking_cascade'])}`",
        "",
        "## 2. Ranked Candidates",
        "",
        "| Rank | ID | Label | Decision | Score | Conf | Year | Clause Hits | Needs Human | Primary Evidence / Rationale |",
        "|---:|---|---|---|---:|---|---:|---|---|---|",
    ]
    for it in res["ranked"]:
        ev_snippet = it["evidence"][0]["quote"][:70].replace("|", "/") if it["evidence"] else ""
        summary_cell = (it["rationale"] + (f" | Quote: \"{ev_snippet}\"" if ev_snippet else "")).replace("|", "/")
        lines.append(
            f"| {it['rank']} (c:{it['competition_rank']}) | `{it['id']}` | `{it['label']}` | `{it['decision']}` | "
            f"{it['score']:.3f} | {it['confidence']} ({it['confidence_score']:.2f}) | {it['year'] or 'N/A'} | "
            f"{it['inclusion_matched_count']}/{it['inclusion_total_count']} | {it['needs_human']} | {summary_cell} |"
        )
    if res["merged"]:
        lines.extend(["", "## 3. Duplicate & Version Merge Log", ""])
        for m in res["merged"]:
            lines.append(
                f"- Canonical `{m['canonical_id']}` ({m['canonical_version_type']}, year={m['year']}) merged `{m['merged_ids']}` "
                f"via `{m['merge_reasons']}` | flags=`{m['flags']}`"
            )
    if res["conflicts"]:
        lines.extend(["", "## 4. Conflicts & Escalations", ""])
        for cf in res["conflicts"]:
            lines.append(f"- `{cf.get('conflict_id')}` [{cf.get('severity')}]: `{cf.get('kind')}` (record=`{cf.get('record_id', 'criteria')}`) → {cf.get('resolution')}")
    if res["human_review_queue"]:
        lines.extend(["", "## 5. Human Review / Borderline Triage Queue", ""])
        for h in res["human_review_queue"]:
            lines.append(f"- `{h['id']}` (`{h['triage_bucket']}`, suggested=`{h['suggested_label']}`): {h['prompt']}")
    lines.extend(["", "## 6. Scope, Omissions & Uncertainties", ""])
    for lim in res["access_and_scope_limitations"]:
        lines.append(f"- [{lim.get('kind')}] {lim.get('note')}")
    if result["uncertainties"]:
        lines.append(f"- Recorded `{len(result['uncertainties'])}` uncertainty item(s) in `result.json#uncertainties`.")
    return "\n".join(lines) + "\n"


def inspect_case(case_path):
    case = json.loads(Path(case_path).read_text(encoding="utf-8"))
    errors, access_limitations, sources = [], [], []
    raw_candidates = collect_raw_candidates(case, case_path, errors, access_limitations, sources)
    attach_top_level_opinions(case, [c for c in raw_candidates if isinstance(c, dict)])
    crit = parse_criteria_and_weights(case)
    canonical, merged, skipped = merge_duplicates(raw_candidates, errors)
    missing_counts = {"title": 0, "abstract_or_stub": 0, "year": 0, "doi": 0, "study_type": 0}
    opinion_records = 0
    for rec in canonical:
        if not str(rec.get("title") or "").strip():
            missing_counts["title"] += 1
        if is_stub_abstract(rec.get("abstract")):
            missing_counts["abstract_or_stub"] += 1
        if rec.get("_year") is None:
            missing_counts["year"] += 1
        if not rec.get("_doi"):
            missing_counts["doi"] += 1
        if not str(rec.get("study_type") or "").strip():
            missing_counts["study_type"] += 1
        if rec.get("_all_opinions"):
            opinion_records += 1
    return {
        "case_id": case.get("case_id") or case.get("id") or Path(case_path).stem,
        "top_level_keys": sorted(case.keys()),
        "output_contract_fields": contract_field_names(case.get("output_contract")),
        "question": case.get("question") or case.get("research_question") or case.get("query") or "",
        "inclusion_clause_count": len(crit["inclusion_clauses"]),
        "exclusion_clause_count": len(crit["exclusion_clauses"]),
        "time_range": crit["time_range"],
        "allowed_study_types": crit["allowed_study_types"],
        "criteria_conflicts": crit["criteria_conflicts"],
        "raw_candidate_count": len(raw_candidates),
        "unique_canonical_count": len(canonical),
        "duplicate_groups_detected": len(merged),
        "skipped_malformed": skipped,
        "missing_field_counts": missing_counts,
        "records_with_opinions": opinion_records,
        "external_sources": sources,
        "access_limitations": access_limitations,
        "recommended_mode": "direct_rule" if crit["inclusion_clauses"] else "agent_plan_recommended",
    }


def run_case(case_path, out_dir, plan_path=None, top=None):
    try:
        case = json.loads(Path(case_path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"error: cannot parse case JSON {case_path}: {exc}")
    if not isinstance(case, dict):
        raise SystemExit("error: case.json must be a JSON object")

    plan = None
    sources = [{"kind": "case", "path": str(case_path).replace("\\", "/")}]
    errors = []
    uncertainties = []
    access_limitations = [{
        "kind": "finite_snapshot_scope",
        "note": "Offline screening over the provided finite snapshot only; no live database query, global recall, or unverified external metadata is claimed.",
    }]
    change_records = []

    if plan_path:
        try:
            plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
            sources.append({"kind": "screening_plan", "path": str(plan_path).replace("\\", "/")})
            change_records.append({"step": "load_plan", "note": f"loaded agent screening plan from {Path(plan_path).name}"})
        except Exception as exc:
            errors.append({"code": "plan_load_error", "message": str(exc)})
            plan = None

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    case_id = str(case.get("case_id") or case.get("id") or Path(case_path).stem)
    question = str(case.get("question") or case.get("research_question") or case.get("query") or case.get("topic") or "")
    effective_top = top if top is not None else case.get("top_k")

    raw_candidates = collect_raw_candidates(case, case_path, errors, access_limitations, sources)
    attach_top_level_opinions(case, [c for c in raw_candidates if isinstance(c, dict)])
    crit = parse_criteria_and_weights(case, plan=plan)

    canonical_records, merged_summary, skipped_malformed = merge_duplicates(raw_candidates, errors)
    pool_years = [r["_year"] for r in canonical_records if r.get("_year") is not None]
    plan_assessments = (plan or {}).get("record_assessments") if isinstance(plan, dict) else None

    all_items = []
    conflicts = list(crit["criteria_conflicts"])
    for rec in canonical_records:
        it, u_list, c_list, e_list = screen_one(rec, crit, pool_years, plan_assessments=plan_assessments)
        all_items.append(it)
        uncertainties.extend(u_list)
        conflicts.extend(c_list)
        errors.extend(e_list)

    all_items, tie_stats = annotate_ranks_and_ties(all_items)

    # Top-k truncation with boundary tie disclosure
    cutoff_boundary_ties = []
    truncated_by_top_k = False
    if effective_top is not None and int(effective_top) > 0 and len(all_items) > int(effective_top):
        k = int(effective_top)
        boundary_item = all_items[k - 1]
        boundary_key = (boundary_item["label"], round(float(boundary_item["score"]), 4))
        for dropped in all_items[k:]:
            if (dropped["label"], round(float(dropped["score"]), 4)) == boundary_key:
                cutoff_boundary_ties.append({
                    "id": dropped["id"],
                    "rank": dropped["rank"],
                    "label": dropped["label"],
                    "score": dropped["score"],
                    "tie_group_id": dropped["tie_group_id"],
                })
        ranked_items = all_items[:k]
        truncated_by_top_k = True
        change_records.append({"step": "top_k_cutoff", "k": k, "total_before_cutoff": len(all_items), "boundary_ties_excluded": len(cutoff_boundary_ties)})
    else:
        ranked_items = all_items

    if not crit["inclusion_clauses"]:
        uncertainties.append({
            "kind": "criteria_missing",
            "note": "no inclusion criteria provided; non-excluded records placed in pending for human review",
        })

    labels = {}
    decision_counts = {}
    relevance_tier_counts = {}
    triage_summary = {}
    human_review_queue = []
    for it in ranked_items:
        labels[it["label"]] = labels.get(it["label"], 0) + 1
        decision_counts[it["decision"]] = decision_counts.get(it["decision"], 0) + 1
        relevance_tier_counts[it["relevance_tier"]] = relevance_tier_counts.get(it["relevance_tier"], 0) + 1
        triage_summary[it["triage_bucket"]] = triage_summary.get(it["triage_bucket"], 0) + 1
        if it["needs_human"]:
            human_review_queue.append({
                "id": it["id"],
                "rank": it["rank"],
                "label": it["label"],
                "suggested_label": it["suggested_label"],
                "triage_bucket": it["triage_bucket"],
                "confidence_score": it["confidence_score"],
                "flags": it["flags"],
                "prompt": it["human_review_prompt"] or "Verify borderline/missing-field record",
            })

    # Status determination
    status = "answered"
    reasons = []
    if not canonical_records:
        status = "insufficient_evidence"
        reasons.append("no valid candidate records provided")
    if skipped_malformed:
        status = "partial" if status == "answered" else status
        reasons.append(f"{skipped_malformed} malformed candidate(s) skipped")
    if not crit["inclusion_clauses"]:
        status = "partial" if status == "answered" else status
        reasons.append("inclusion criteria missing; records require human confirmation")
    if crit["criteria_conflicts"]:
        status = "partial" if status == "answered" else status
        reasons.append(f"{len(crit['criteria_conflicts'])} criteria contradiction(s) detected")
    if any(e.get("code") in ("missing_external_file", "unreadable_external_file", "unverified_plan_quote") for e in errors):
        status = "partial" if status == "answered" else status
        reasons.append("input/evidence verification warnings recorded in errors")

    merged_dup_count = sum(len(m["merged_ids"]) for m in merged_summary)
    ranking_policy = {
        "weights": crit["weights"],
        "score_range": [0.0, 100.0],
        "exclusion_score_policy": "hard-excluded records receive final score 0.0 while preserving pre_exclusion_score in score_breakdown",
        "tie_breaking_cascade": [
            "label_priority(core_evidence<method_reference<pending<exclude)",
            "score_desc",
            "inclusion_matched_count_desc",
            "abstract_evidence_count_desc",
            "confidence_score_desc",
            "year_desc",
            "id_asc",
        ],
        "top_k": int(effective_top) if effective_top else None,
        "truncated_by_top_k": truncated_by_top_k,
    }

    screened_payload = {
        "query": question,
        "total_input_candidates": len(raw_candidates),
        "unique_canonical_count": len(canonical_records),
        "merged_duplicate_count": merged_dup_count,
        "skipped_malformed_count": skipped_malformed,
        "labelled_count": len(ranked_items),
        "labels": labels,
        "decision_counts": decision_counts,
        "relevance_tier_counts": relevance_tier_counts,
        "triage_summary": triage_summary,
        "criteria_clauses": {
            "inclusion": crit["inclusion_clauses"],
            "exclusion": crit["exclusion_clauses"],
            "time_range": crit["time_range"],
            "allowed_study_types": crit["allowed_study_types"],
            "excluded_study_types": crit["excluded_study_types"],
        },
        "ranking_policy": ranking_policy,
        "tie_statistics": tie_stats,
        "cutoff_boundary_ties": cutoff_boundary_ties,
        "ranked": ranked_items,
        "human_review_queue": human_review_queue,
        "merged": merged_summary,
        "conflicts": conflicts,
        "access_and_scope_limitations": access_limitations,
        "method_notes": [
            "dual taxonomy: label(core_evidence|method_reference|pending|exclude) + decision(retain|pending|exclude) + relevance_tier(direct|indirect|uncertain|irrelevant)",
            "exact-sum multi-criteria weighted scoring (0-100) with explicit per-criterion score_breakdown",
            "verbatim evidence quotes verified directly against raw record text with exact character offsets",
            "version merging promotes published versions over preprints and preserves all alternate IDs and opinions",
            "conflicting annotator/export opinions and insufficient-info records are escalated to human_review_queue",
        ],
    }

    result = {
        "case_id": case_id,
        "status": status,
        "status_reason": "; ".join(reasons) if reasons else "all candidate records screened and ranked with explicit auditable criteria",
        "result": screened_payload,
        "claims": [
            {
                "id": "c1",
                "text": (
                    f"screened {len(raw_candidates)} input record(s) into {len(canonical_records)} unique canonical record(s) "
                    f"({merged_dup_count} duplicate/version record(s) merged, {skipped_malformed} malformed skipped)"
                ),
                "evidence": "screened.json#ranked",
                "location": "screened.json#ranked",
            },
            {
                "id": "c2",
                "text": f"label distribution: {json.dumps(labels, ensure_ascii=False)}; human_review_queue: {len(human_review_queue)}",
                "evidence": "screened.json#labels",
                "location": "screened.json#labels",
            },
            {
                "id": "c3",
                "text": f"conflicts detected: {len(conflicts)}; tied items: {tie_stats['tied_item_count']}",
                "evidence": "screened.json#conflicts",
                "location": "screened.json#conflicts",
            },
        ],
        "uncertainties": uncertainties,
        "sources": sources,
        "errors": errors,
        "change_records": change_records,
    }

    # Build comprehensive dynamic output_contract bindings
    risk_flags = []
    if skipped_malformed:
        risk_flags.append({"code": "malformed_candidates_skipped", "count": skipped_malformed})
    if not crit["inclusion_clauses"]:
        risk_flags.append({"code": "criteria_incomplete"})
    if not canonical_records:
        risk_flags.append({"code": "no_candidates"})
    for cf in conflicts:
        risk_flags.append({"code": cf.get("kind", "conflict"), "id": cf.get("record_id") or cf.get("conflict_id")})
    if any(u.get("kind") == "missing_fields" for u in uncertainties):
        risk_flags.append({"code": "missing_fields_present", "count": sum(1 for u in uncertainties if u.get("kind") == "missing_fields")})

    screening_summary = {
        "query": question,
        "total_input_candidates": len(raw_candidates),
        "unique_canonical_count": len(canonical_records),
        "labelled_count": len(ranked_items),
        "labels": labels,
        "decision_counts": decision_counts,
        "triage_summary": triage_summary,
        "criteria_missing": not bool(crit["inclusion_clauses"]),
        "malformed_candidates": skipped_malformed,
        "merged_duplicate_groups": len(merged_summary),
        "conflicts_count": len(conflicts),
        "human_review_count": len(human_review_queue),
    }
    by_label = {lbl: [it["id"] for it in ranked_items if it["label"] == lbl] for lbl in LABEL_ORDER}
    retained_items = [it for it in ranked_items if it["decision"] == "retain"]
    excluded_items = [it for it in ranked_items if it["decision"] == "exclude"]
    pending_items = [it for it in ranked_items if it["decision"] == "pending"]

    bindings = {
        "screening_summary": screening_summary,
        "summary": screening_summary,
        "risk_flags": risk_flags,
        "ranked": ranked_items,
        "ranked_records": ranked_items,
        "ranked_papers": ranked_items,
        "ranked_candidates": ranked_items,
        "ranked_list": ranked_items,
        "screening_results": ranked_items,
        "screened_records": ranked_items,
        "screened_papers": ranked_items,
        "results": ranked_items,
        "records": ranked_items,
        "decisions": [{"id": it["id"], "label": it["label"], "decision": it["decision"], "score": it["score"], "rationale": it["rationale"]} for it in ranked_items],
        "labels": labels,
        "label_counts": labels,
        "label_distribution": labels,
        "decision_counts": decision_counts,
        "relevance_tier_counts": relevance_tier_counts,
        "retained": retained_items,
        "included": retained_items,
        "core_evidence": [it for it in ranked_items if it["label"] == "core_evidence"],
        "method_reference": [it for it in ranked_items if it["label"] == "method_reference"],
        "excluded": excluded_items,
        "pending": pending_items,
        "human_review_queue": human_review_queue,
        "borderline_cases": human_review_queue,
        "needs_human": [it["id"] for it in ranked_items if it["needs_human"]],
        "ids_by_label": by_label,
        "selected_ids": [it["id"] for it in retained_items],
        "retained_ids": [it["id"] for it in retained_items],
        "included_ids": [it["id"] for it in retained_items],
        "excluded_ids": [it["id"] for it in excluded_items],
        "pending_ids": [it["id"] for it in pending_items],
        "criteria": screened_payload["criteria_clauses"],
        "criteria_used": screened_payload["criteria_clauses"],
        "criteria_clauses": screened_payload["criteria_clauses"],
        "scoring_weights": crit["weights"],
        "ranking_policy": ranking_policy,
        "tie_breaking": tie_stats,
        "tie_statistics": tie_stats,
        "cutoff_boundary_ties": cutoff_boundary_ties,
        "query": question,
        "question": question,
        "merged": merged_summary,
        "merged_versions": merged_summary,
        "duplicates": merged_summary,
        "deduplication": {"merged_groups": merged_summary, "merged_duplicate_count": merged_dup_count},
        "conflicts": conflicts,
        "opinion_conflicts": [c for c in conflicts if c.get("kind") in ("annotator_disagreement", "opinion_rule_discrepancy")],
        "method_notes": screened_payload["method_notes"],
        "limitations": access_limitations,
        "omissions": {"access_and_scope_limitations": access_limitations, "uncertainties": uncertainties},
        "coverage": {
            "total_input_candidates": len(raw_candidates),
            "unique_canonical_count": len(canonical_records),
            "merged_duplicate_count": merged_dup_count,
            "skipped_malformed_count": skipped_malformed,
            "returned_count": len(ranked_items),
        },
        "top": int(effective_top) if effective_top else None,
        "evidence_table": [{"id": it["id"], "label": it["label"], "evidence": it["evidence"]} for it in ranked_items],
        "report_path": "screening_report.md",
    }
    for k, v in screened_payload.items():
        bindings.setdefault(k, v)
    apply_output_contract(result, case.get("output_contract"), bindings)

    (out / "screened.json").write_text(json.dumps(result["result"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "screening_report.md").write_text(render_markdown_report(result), encoding="utf-8")
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="Deterministic, auditable literature screening & ranking")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect case.json schema, output_contract, and candidate clues")
    p_ins.add_argument("--case", required=True)

    p_run = sub.add_parser("run", help="Run full screening, version merging, conflict adjudication, and ranking")
    p_run.add_argument("--case", required=True)
    p_run.add_argument("--out", required=True)
    p_run.add_argument("--plan", help="Optional screening_plan.json with clauses and verbatim-verified record assessments")
    p_run.add_argument("--top", type=int, help="Optional top-k cutoff (boundary ties are disclosed)")

    args = ap.parse_args(argv)
    if args.cmd == "inspect":
        info = inspect_case(args.case)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    res = run_case(args.case, args.out, plan_path=args.plan, top=args.top)
    print(json.dumps({
        "case_id": res["case_id"],
        "status": res["status"],
        "labels": res["result"]["labels"],
        "human_review_count": len(res["result"]["human_review_queue"]),
        "conflicts": len(res["result"]["conflicts"]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
