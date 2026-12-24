#!/usr/bin/env python3
"""terminology_tool.py - deterministic builder/validator for a bilingual
(scientific) terminology library produced from an Agent-authored worksheet.

The Agent does the scholarly reading and fills a worksheet with *verbatim*
quotes + locators + definitions; this tool enforces structure, cross-links,
bilingual ZH/EN alignment, synonym/polysemy/homonym handling, verbatim
source-quote grounding, cross-document conflict detection, finite JSON,
and state changes, and writes the seven official output files:

  terms.json  pending.json  sources.json  evidence.json
  changes.json  run-log.json  summary.md

Standard library only. UTF-8 (no BOM) output.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import datetime as _dt
import json
import math
import platform
import re
import unicodedata
from pathlib import Path

SCHEMA_VERSION = "1.0"
TOOL_VERSION = "2.0.0"
LIBRARY_VERSION = "1.0.0"
SUPPORT_TYPES = ("term_usage", "definition", "bilingual_mapping")
PRIMARY_TYPES = (
    "journal-article", "book", "book-chapter", "report", "standard",
    "web-page", "dataset", "thesis", "preprint", "other",
)
MATERIAL_EXT = (
    ".json", ".md", ".txt", ".csv", ".yaml", ".yml", ".pdf", ".tex",
    ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bib",
)
TEXT_SOURCE_EXT = {".md", ".txt", ".json", ".csv", ".tex", ".yaml", ".yml", ".bib", ".tsv"}
REQUIRED_TERM_FIELDS = ("en", "zh", "subfield", "definition", "boundary")
STATUS_OUTCOMES = ("collected", "pending")
UNREADABLE_SOURCE_STATUSES = {"missing", "unread", "unreadable", "access_failed"}
PLACEHOLDER_TOKENS = ("tbd", "todo", "fixme", "placeholder", "lorem ipsum", "insert_here", "replace_me")


class ToolError(Exception):
    pass


def now_utc():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_finite(obj, path="$"):
    """Return list of non-finite float locations (NaN / Inf)."""
    issues = []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            issues.append(f"non-finite float {obj!r} at {path}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(ensure_finite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            issues.extend(ensure_finite(v, f"{path}[{i}]"))
    return issues


def norm_expr(text):
    """Normalise a term expression for duplicate comparison."""
    if not isinstance(text, str):
        return ""
    s = unicodedata.normalize("NFKC", text).casefold()
    s = re.sub(r"[\s\-\u2010-\u2015_/\\.,;:()\[\]{}'\"]+", "", s)
    return s


def norm_stem(text):
    """Normalise simple English plurals on top of norm_expr for synonym/alias overlap."""
    s = norm_expr(text)
    if not s or re.search(r"[\u4e00-\u9fff]", s):
        return s
    if len(s) > 4 and s.endswith("ies"):
        return s[:-3] + "y"
    if len(s) > 4 and s.endswith(("ses", "xes", "ches", "shes")):
        return s[:-2]
    if len(s) > 3 and s.endswith("s") and not s.endswith(("ss", "us", "is")):
        return s[:-1]
    return s


def has_cjk(text):
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def has_latin(text):
    return bool(re.search(r"[A-Za-z]", text or ""))


def has_placeholder_token(text):
    low = clean_str(text).lower()
    if not low:
        return False
    for tok in PLACEHOLDER_TOKENS:
        if re.search(rf"(?<![a-z0-9_]){re.escape(tok)}(?![a-z0-9_])", low):
            return True
    return False


def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def clean_str(value, default=""):
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _ws_norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def _flatten_json_strings(obj):
    parts = []
    if isinstance(obj, str):
        parts.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            parts.extend(_flatten_json_strings(v))
    elif isinstance(obj, list):
        for v in obj:
            parts.extend(_flatten_json_strings(v))
    return parts


def _resolve_local_source_path(source_obj, source_root):
    if not source_root:
        return None
    root = Path(source_root)
    for key in ("card", "source_card", "local_card", "path", "file"):
        rel = clean_str(source_obj.get(key))
        if not rel:
            continue
        p = Path(rel)
        if p.is_absolute() and p.is_file():
            return p
        for cand in (
            root / p,
            root / "materials" / p,
            root / "source-cards" / p,
            root / "materials" / "source-cards" / p,
            root.parent / p,
        ):
            if cand.is_file():
                return cand
    return None


def _load_source_text(path):
    if path is None or not path.is_file() or path.suffix.lower() not in TEXT_SOURCE_EXT:
        return None
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if path.suffix.lower() == ".json":
        try:
            obj = json.loads(raw)
            return raw + "\n" + "\n".join(_flatten_json_strings(obj))
        except Exception:
            return raw
    return raw


def check_quote_verbatim(quote, source_text):
    """Return True if quote appears verbatim (up to whitespace/NFKC normalisation) in source_text."""
    if not quote or source_text is None:
        return None
    q_norm = _ws_norm(quote)
    s_norm = _ws_norm(source_text)
    if not q_norm:
        return False
    return q_norm in s_norm


# ---------------------------------------------------------------------------
# Official output schema conversion
# ---------------------------------------------------------------------------
def _pending_reason_text(reason, missing_fields=None):
    code = clean_str(reason)
    missing = [clean_str(m) for m in as_list(missing_fields) if clean_str(m)]
    if not code:
        return "待补证（原因未细化）"
    if code == "missing_evidence":
        return "missing_evidence：缺少可核验的原文证据（evidence_ids 为空），需补充逐字引文与定位。"
    if code == "incomplete_fields":
        return "incomplete_fields：必填字段不完整，缺少：" + ("、".join(missing) if missing else "未列出") + "。"
    if code == "bilingual_swapped":
        return "bilingual_swapped：中英文段可能互换或未对齐，需核对中英文对应关系。"
    if code == "bilingual_unaligned":
        return "bilingual_unaligned：中文译名未给出或与英文完全相同，需补充核验中文表达。"
    m = re.match(r"^duplicate_expression(?:\s*\(([^)]+)\))?$", code)
    if m:
        detail = clean_str(m.group(1))
        tail = f"与已收录词条重复（{detail}）" if detail else "与已收录词条重复"
        return f"duplicate_expression：{tail}，需合并或按不同义项显式消歧。"
    return code


def _infer_language(citation):
    return "zh" if has_cjk(citation) else "en"


def _official_term(t, status):
    reason = clean_str(t.get("status_reason") or t.get("reason") or t.get("note"))
    if status == "collected" and not reason:
        reason = "整理者收录（collected），证据见 evidence_ids；仅表示整理者收录，不代表学术核验通过。"
    if status == "pending" and not reason:
        reason = "待补证（原因未细化）"
    out = {
        "term_id": clean_str(t.get("id") or t.get("term_id")),
        "zh": clean_str(t.get("zh")),
        "en": clean_str(t.get("en")),
        "subfield": clean_str(t.get("subfield")),
        "definition": clean_str(t.get("definition")),
        "usage_boundary": clean_str(t.get("usage_boundary") or t.get("boundary")),
        "aliases": [clean_str(a) for a in as_list(t.get("aliases")) if clean_str(a)],
        "evidence_ids": [clean_str(a) for a in as_list(t.get("evidence_ids")) if clean_str(a)],
        "status": status,
        "status_reason": reason,
    }
    for opt in ("sense", "disambiguation", "duplicate_of"):
        val = clean_str(t.get(opt))
        if val:
            out[opt] = val
    if t.get("allow_homonym"):
        out["allow_homonym"] = True
    return out


def _official_source(s, evidence):
    sid = clean_str(s.get("id") or s.get("source_id"))
    excerpts = []
    for e in evidence:
        if clean_str(e.get("source_id")) == sid:
            excerpts.append({
                "excerpt_id": clean_str(e.get("excerpt_id") or e.get("id") or e.get("evidence_id")),
                "quote": clean_str(e.get("quote")),
                "locator": clean_str(e.get("locator")),
            })
    doi = clean_str(s.get("doi"))
    link = clean_str(s.get("link") or s.get("url") or (("https://doi.org/" + doi) if doi else ""))
    out = {
        "source_id": sid,
        "work_id": clean_str(s.get("work_id") or s.get("card") or sid),
        "citation": clean_str(s.get("citation")),
        "type": clean_str(s.get("type")),
        "year": clean_str(s.get("year")),
        "doi": doi,
        "url": clean_str(s.get("url")),
        "link": link,
        "language": clean_str(s.get("language")) or _infer_language(clean_str(s.get("citation"))),
        "read_scope": clean_str(s.get("read_scope")),
        "status": clean_str(s.get("status"), "read"),
        "note": clean_str(s.get("note")),
        "excerpts": excerpts,
    }
    if clean_str(s.get("card")):
        out["card"] = clean_str(s.get("card"))
    return out


def _official_evidence(e):
    tids = [clean_str(x) for x in as_list(e.get("term_ids")) if clean_str(x)]
    out = {
        "evidence_id": clean_str(e.get("id") or e.get("evidence_id")),
        "term_id": tids[0] if tids else "",
        "term_ids": tids,
        "source_id": clean_str(e.get("source_id")),
        "excerpt_id": clean_str(e.get("excerpt_id") or e.get("id") or e.get("evidence_id")),
        "quote": clean_str(e.get("quote")),
        "locator": clean_str(e.get("locator")),
        "read_scope": clean_str(e.get("read_scope")),
        "support_type": clean_str(e.get("support_type")) or "term_usage",
        "concept_note": clean_str(e.get("concept_note") or e.get("note")),
    }
    if clean_str(e.get("grounding_status")):
        out["grounding_status"] = clean_str(e.get("grounding_status"))
    return out


def _official_docs(docs):
    """Convert internal docs dict to the official output JSON contract."""
    terms = docs["terms.json"]
    pending = docs["pending.json"]
    sources = docs["sources.json"]
    evidence = docs["evidence.json"]
    ev_list = evidence.get("evidence", [])
    library_version = clean_str(terms.get("library_version")) or LIBRARY_VERSION
    out = {}
    out["terms.json"] = {
        "library_version": library_version,
        "case_id": terms.get("case_id", ""),
        "domain": terms.get("domain", ""),
        "updated_at": terms.get("updated_at", ""),
        "terms": [_official_term(t, "collected") for t in terms.get("terms", [])],
    }
    p_list = pending.get("terms") if isinstance(pending.get("terms"), list) else pending.get("pending", [])
    out["pending.json"] = {
        "case_id": pending.get("case_id", ""),
        "domain": pending.get("domain", ""),
        "updated_at": pending.get("updated_at", ""),
        "terms": [_official_term(p, "pending") for p in p_list or []],
    }
    out["sources.json"] = {
        "case_id": sources.get("case_id", ""),
        "sources": [_official_source(s, ev_list) for s in sources.get("sources", [])],
    }
    out["evidence.json"] = {
        "case_id": evidence.get("case_id", ""),
        "evidence": [_official_evidence(e) for e in ev_list],
    }
    out["changes.json"] = docs["changes.json"]
    out["run-log.json"] = docs["run-log.json"]
    out["summary.md"] = docs["summary.md"]
    return out


def _internal_term(t, default_status="collected"):
    return {
        "id": clean_str(t.get("id") or t.get("term_id")),
        "en": clean_str(t.get("en") or t.get("english")),
        "zh": clean_str(t.get("zh") or t.get("chinese")),
        "subfield": clean_str(t.get("subfield")),
        "definition": clean_str(t.get("definition")),
        "boundary": clean_str(t.get("usage_boundary") or t.get("boundary")),
        "aliases": [clean_str(a) for a in as_list(t.get("aliases")) if clean_str(a)],
        "evidence_ids": [clean_str(a) for a in as_list(t.get("evidence_ids")) if clean_str(a)],
        "collection_status": clean_str(t.get("status") or t.get("collection_status"), default_status),
        "status_reason": clean_str(t.get("status_reason") or t.get("reason")),
        "reason": clean_str(t.get("status_reason") or t.get("reason")),
        "missing_fields": [clean_str(a) for a in as_list(t.get("missing_fields")) if clean_str(a)],
        "review_status": clean_str(t.get("review_status"), "unreviewed"),
        "sense": clean_str(t.get("sense") or t.get("polysemy_sense")),
        "disambiguation": clean_str(t.get("disambiguation") or t.get("homonym_note")),
        "allow_homonym": bool(t.get("allow_homonym") or t.get("distinct_concept") or t.get("sense") or t.get("polysemy_sense") or t.get("disambiguation")),
        "duplicate_of": clean_str(t.get("duplicate_of")),
        "note": clean_str(t.get("note")),
    }


def _read_library(dirpath):
    """Read an output directory (official or legacy field names) into internal docs."""
    d = Path(dirpath)
    errors = []
    raw = {}
    for name in ("terms.json", "pending.json", "sources.json", "evidence.json",
                 "changes.json", "run-log.json"):
        p = d / name
        if not p.exists():
            errors.append(f"missing output file: {name}")
            continue
        try:
            raw[name] = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{name} is not valid JSON: {exc}")
            continue
        fin_err = ensure_finite(raw[name], name)
        errors.extend(fin_err)
    if not (d / "summary.md").exists():
        errors.append("missing output file: summary.md")
    elif not (d / "summary.md").read_text(encoding="utf-8").strip():
        errors.append("summary.md is empty")
    if errors:
        return None, errors
    terms_doc = raw["terms.json"]
    pending_doc = raw["pending.json"]
    sources_doc = raw["sources.json"]
    evidence_doc = raw["evidence.json"]
    changes_doc = raw["changes.json"]
    terms_raw = terms_doc.get("terms") if isinstance(terms_doc.get("terms"), list) else None
    if terms_raw is None:
        errors.append("terms.json: terms must be a list")
        terms_raw = []
    pending_raw = pending_doc.get("terms") if isinstance(pending_doc.get("terms"), list) else None
    if pending_raw is None:
        pending_raw = pending_doc.get("pending") if isinstance(pending_doc.get("pending"), list) else None
    if pending_raw is None:
        errors.append("pending.json: terms must be a list")
        pending_raw = []
    sources_raw = sources_doc.get("sources")
    if not isinstance(sources_raw, list):
        errors.append("sources.json: sources must be a list")
        sources_raw = []
    evidence_raw = evidence_doc.get("evidence")
    if not isinstance(evidence_raw, list):
        errors.append("evidence.json: evidence must be a list")
        evidence_raw = []
    changes_raw = changes_doc.get("changes")
    if not isinstance(changes_raw, list):
        errors.append("changes.json: changes must be a list")
        changes_raw = []
    src_map = {}
    sources = []
    for s in sources_raw:
        if not isinstance(s, dict):
            errors.append("sources.json: entry is not an object")
            continue
        sid = clean_str(s.get("source_id") or s.get("id"))
        card = clean_str(s.get("card") or s.get("source_card") or s.get("local_card"))
        if not card and clean_str(s.get("work_id")) and clean_str(s.get("work_id")) != sid:
            wid = clean_str(s.get("work_id"))
            if "/" in wid or "\\" in wid or any(wid.lower().endswith(e) for e in TEXT_SOURCE_EXT):
                card = wid
        item = {
            "id": sid,
            "work_id": clean_str(s.get("work_id")),
            "citation": clean_str(s.get("citation")),
            "type": clean_str(s.get("type")),
            "year": clean_str(s.get("year")),
            "doi": clean_str(s.get("doi")),
            "url": clean_str(s.get("url")),
            "link": clean_str(s.get("link")),
            "language": clean_str(s.get("language")),
            "card": card,
            "read_scope": clean_str(s.get("read_scope")),
            "status": clean_str(s.get("status"), "read"),
            "note": clean_str(s.get("note")),
            "excerpts": [x for x in as_list(s.get("excerpts")) if isinstance(x, dict)],
        }
        sources.append(item)
        src_map[sid] = item
    evidence = []
    for e in evidence_raw:
        if not isinstance(e, dict):
            errors.append("evidence.json: entry is not an object")
            continue
        sid = clean_str(e.get("source_id"))
        eid = clean_str(e.get("evidence_id") or e.get("id"))
        tids = [clean_str(x) for x in as_list(e.get("term_ids")) if clean_str(x)]
        if not tids and clean_str(e.get("term_id")):
            tids = [clean_str(e.get("term_id"))]
        scope = clean_str(e.get("read_scope") or (src_map.get(sid, {}).get("read_scope")))
        evidence.append({
            "id": eid,
            "excerpt_id": clean_str(e.get("excerpt_id") or eid),
            "source_id": sid,
            "quote": clean_str(e.get("quote")),
            "locator": clean_str(e.get("locator")),
            "read_scope": scope,
            "term_ids": tids,
            "support_type": clean_str(e.get("support_type")) or "term_usage",
            "concept_note": clean_str(e.get("concept_note") or e.get("note")),
            "note": clean_str(e.get("concept_note") or e.get("note")),
            "grounding_status": clean_str(e.get("grounding_status")),
        })
    docs = {
        "case_id": (
            terms_doc.get("case_id") or pending_doc.get("case_id")
            or sources_doc.get("case_id") or evidence_doc.get("case_id")
            or changes_doc.get("case_id") or ""
        ),
        "domain": terms_doc.get("domain") or pending_doc.get("domain") or "",
        "library_version": clean_str(terms_doc.get("library_version")) or LIBRARY_VERSION,
        "terms": [_internal_term(t, "collected") for t in terms_raw if isinstance(t, dict)],
        "pending": [_internal_term(p, "pending") for p in pending_raw if isinstance(p, dict)],
        "sources": sources,
        "evidence": evidence,
        "changes": [c for c in changes_raw if isinstance(c, dict)],
        "run_log": raw["run-log.json"],
    }
    return docs, errors


def _walk_strings(obj, key=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, str(k))
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v, key)
    elif isinstance(obj, str):
        yield key, obj


def cmd_plan(args):
    path = Path(args.input)
    if not path.exists():
        raise ToolError(f"input not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ToolError(f"input is not valid JSON: {exc}")
    fin = ensure_finite(data, "input")
    if fin:
        raise ToolError("; ".join(fin))
    base = path.resolve().parent
    materials = []
    seen = set()
    dir_hint_keys = {"source_cards", "source_card_dir", "materials_dir", "cards_dir"}
    output_only_keys = {"output_directory", "outdir", "output_dir", "output_path", "result_path"}
    for key, value in _walk_strings(data):
        if key in output_only_keys:
            continue
        v = value.strip()
        if not v or "\n" in v:
            continue
        looks_path = (
            any(v.lower().endswith(ext) for ext in MATERIAL_EXT)
            or (("/" in v or "\\" in v) and " " not in v and len(v) < 200)
            or key in dir_hint_keys
        )
        if not looks_path:
            continue
        if re.match(r"^[a-z]+://", v):
            continue
        if v in seen:
            continue
        seen.add(v)
        candidate = Path(v)
        if not candidate.is_absolute():
            candidate = base / candidate
        materials.append({
            "raw": v,
            "key": key,
            "resolved": str(candidate),
            "exists": candidate.exists(),
            "is_dir": candidate.is_dir(),
            "size": candidate.stat().st_size if candidate.is_file() else None,
            "extension": candidate.suffix.lower(),
        })

    def find_first(d, keys, default=None):
        if isinstance(d, dict):
            for k in keys:
                if k in d and not isinstance(d[k], (dict, list)):
                    return d[k]
        return default

    domain = find_first(data, ("domain", "field", "domain_name", "领域"), "")
    subfield = find_first(data, ("subfield", "sub_field", "子方向"), "")
    case_id = find_first(data, ("case_id", "id", "case", "案例"), "")
    mode = find_first(data, ("mode", "task_mode"), "")
    target = find_first(data, ("target_term_count", "target_count", "quantity_target", "count_target"), None)
    missing = [m["raw"] for m in materials if not m["exists"]]
    return {
        "tool": "terminology_tool.py plan",
        "tool_version": TOOL_VERSION,
        "schema_version": SCHEMA_VERSION,
        "input": str(path),
        "case_id": case_id,
        "domain": domain,
        "subfield": subfield,
        "mode": mode,
        "scope": data.get("scope") if isinstance(data, dict) else None,
        "target_term_count": target,
        "target_count": target,
        "output_directory": find_first(data, ("output_directory", "outdir"), ""),
        "materials_total": len(materials),
        "materials_missing": missing,
        "materials": materials,
        "note": (
            "This inventory only checks path existence from the input.json text. "
            "The Agent must still open each available file, record what was actually "
            "read, and classify missing / unread / access_failed / concept_mismatch "
            "in the worksheet. Do not invent content for missing materials."
        ),
    }


# ---------------------------------------------------------------------------
# Core library construction / validation / grounding / conflict detection
# ---------------------------------------------------------------------------
def validate_sources(raw_sources, source_root=None):
    issues = []
    sources = []
    by_id = {}
    by_citation_card = {}
    remap = {}
    source_texts = {}
    for i, s in enumerate(as_list(raw_sources)):
        if not isinstance(s, dict):
            issues.append(f"sources[{i}] is not an object; skipped")
            continue
        sid = clean_str(s.get("id") or s.get("source_id"))
        citation = clean_str(s.get("citation") or s.get("reference") or s.get("label"))
        if not sid:
            issues.append(f"sources[{i}] has no id; skipped")
            continue
        if sid in by_id:
            raise ToolError(f"duplicate source id: {sid}")
        entry = {
            "id": sid,
            "work_id": clean_str(s.get("work_id")),
            "citation": citation,
            "type": clean_str(s.get("type")),
            "year": clean_str(s.get("year")),
            "doi": clean_str(s.get("doi")),
            "url": clean_str(s.get("url")),
            "link": clean_str(s.get("link")),
            "language": clean_str(s.get("language")),
            "card": clean_str(s.get("card") or s.get("source_card") or s.get("local_card")),
            "read_scope": clean_str(s.get("read_scope") or s.get("read")),
            "status": clean_str(s.get("status"), "read"),
            "note": clean_str(s.get("note")),
        }
        key = (norm_expr(citation), norm_expr(entry["card"]))
        if citation and entry["card"] and key in by_citation_card:
            first = by_citation_card[key]
            remap[sid] = first
            issues.append(
                f"source {sid} duplicates {first} (same citation and card); "
                "merged to avoid double counting"
            )
            continue
        if citation and entry["card"]:
            by_citation_card[key] = sid
        by_id[sid] = entry
        sources.append(entry)
        resolved = _resolve_local_source_path(entry, source_root)
        txt = _load_source_text(resolved)
        if txt is not None:
            source_texts[sid] = (str(resolved), txt)
    return sources, by_id, remap, issues, source_texts


def validate_evidence(raw_evidence, source_ids, remap, sources=None, source_texts=None):
    issues = []
    evidence = []
    seen = set()
    source_scope = {s["id"]: s.get("read_scope", "") for s in (sources or [])}
    source_status = {s["id"]: s.get("status", "read") for s in (sources or [])}
    source_texts = source_texts or {}
    for i, e in enumerate(as_list(raw_evidence)):
        if not isinstance(e, dict):
            issues.append(f"evidence[{i}] is not an object; skipped")
            continue
        eid = clean_str(e.get("evidence_id") or e.get("id"))
        if not eid:
            issues.append(f"evidence[{i}] has no id; skipped")
            continue
        if eid in seen:
            raise ToolError(f"duplicate evidence id: {eid}")
        seen.add(eid)
        sid = clean_str(e.get("source_id"))
        sid = remap.get(sid, sid)
        quote = clean_str(e.get("quote") or e.get("excerpt") or e.get("text"))
        locator = clean_str(e.get("locator") or e.get("location") or e.get("position"))
        read_scope = clean_str(e.get("read_scope") or e.get("read")) or source_scope.get(sid, "")
        support_type = clean_str(e.get("support_type")) or "term_usage"
        if support_type not in SUPPORT_TYPES:
            issues.append(
                f"evidence {eid}: support_type {support_type!r} not in {list(SUPPORT_TYPES)}; "
                "recorded as term_usage"
            )
            support_type = "term_usage"
        ok = True
        if not sid or sid not in source_ids:
            issues.append(f"evidence {eid}: source_id {sid!r} does not resolve; evidence dropped")
            ok = False
        elif source_status.get(sid) in UNREADABLE_SOURCE_STATUSES:
            issues.append(
                f"evidence {eid}: source {sid!r} has status={source_status.get(sid)!r}; "
                "cannot cite unreadable/missing source; evidence dropped"
            )
            ok = False
        if not quote:
            issues.append(f"evidence {eid}: missing verbatim quote; evidence dropped")
            ok = False
        if not locator:
            issues.append(f"evidence {eid}: missing locator/position; evidence dropped")
            ok = False
        if not read_scope:
            issues.append(f"evidence {eid}: missing read_scope (and its source has none); evidence dropped")
            ok = False
        grounding_status = clean_str(e.get("grounding_status"))
        if ok and sid in source_texts:
            src_path, src_txt = source_texts[sid]
            matched = check_quote_verbatim(quote, src_txt)
            if matched is False:
                issues.append(
                    f"evidence {eid}: quote not found verbatim in local source {src_path}; evidence dropped"
                )
                ok = False
            elif matched is True:
                grounding_status = "verified_verbatim"
        elif ok and not grounding_status:
            grounding_status = "not_checked_no_local_file"
        if not ok:
            continue
        evidence.append({
            "id": eid,
            "excerpt_id": clean_str(e.get("excerpt_id") or eid),
            "source_id": sid,
            "quote": quote,
            "locator": locator,
            "read_scope": read_scope,
            "support_type": support_type,
            "concept_note": clean_str(e.get("concept_note") or e.get("note")),
            "note": clean_str(e.get("concept_note") or e.get("note")),
            "grounding_status": grounding_status,
        })
    return evidence, issues


def _normalise_term(raw, idx, issues):
    if not isinstance(raw, dict):
        issues.append(f"terms[{idx}] is not an object; skipped")
        return None
    sense = clean_str(raw.get("sense") or raw.get("polysemy_sense"))
    disambig = clean_str(raw.get("disambiguation") or raw.get("homonym_note"))
    allow_homonym = bool(raw.get("allow_homonym") or raw.get("distinct_concept") or sense or disambig)
    term = {
        "id": clean_str(raw.get("id") or raw.get("term_id")),
        "en": clean_str(raw.get("en") or raw.get("english")),
        "zh": clean_str(raw.get("zh") or raw.get("chinese")),
        "subfield": clean_str(raw.get("subfield") or raw.get("subdomain")),
        "definition": clean_str(raw.get("definition")),
        "boundary": clean_str(raw.get("usage_boundary") or raw.get("boundary")),
        "aliases": [clean_str(a) for a in as_list(raw.get("aliases")) if clean_str(a)],
        "evidence_ids": [clean_str(a) for a in as_list(raw.get("evidence_ids")) if clean_str(a)],
        "status_hint": clean_str(raw.get("status_hint") or raw.get("status"), "collected").lower(),
        "reason": clean_str(raw.get("status_reason") or raw.get("reason") or raw.get("pending_reason")),
        "source_group": clean_str(raw.get("source_group")),
        "sense": sense,
        "disambiguation": disambig,
        "allow_homonym": allow_homonym,
        "allow_non_cjk_zh": bool(raw.get("allow_non_cjk_zh")),
        "note": clean_str(raw.get("note")),
    }
    missing = [f for f in REQUIRED_TERM_FIELDS if not term[f]]
    if missing:
        term["missing_fields"] = missing
    return term


def _check_bilingual_term(term):
    """Check ZH/EN alignment & placeholder issues. Returns (pending_code_or_none, warning_or_none)."""
    en = term.get("en", "")
    zh = term.get("zh", "")
    for field in ("en", "zh", "subfield", "definition", "boundary"):
        if has_placeholder_token(term.get(field, "")):
            return f"incomplete_fields (placeholder in {field})", None
    if has_cjk(en) and not has_cjk(zh):
        return "bilingual_swapped", None
    if en and zh and norm_expr(en) == norm_expr(zh) and not has_cjk(zh) and not term.get("allow_non_cjk_zh"):
        return "bilingual_unaligned", None
    if zh and not has_cjk(zh) and not term.get("allow_non_cjk_zh"):
        return None, f"term {term.get('id') or en}: zh={zh!r} contains no CJK characters"
    return None, None


def _are_distinct_homonyms(t1, t2):
    """Return True only when two surface-identical terms explicitly declare distinct senses/homonymy."""
    if not (t1.get("allow_homonym") or t2.get("allow_homonym")):
        return False
    s1 = clean_str(t1.get("sense"))
    s2 = clean_str(t2.get("sense"))
    if s1 and s2 and norm_expr(s1) != norm_expr(s2):
        return True
    d1 = clean_str(t1.get("disambiguation"))
    d2 = clean_str(t2.get("disambiguation"))
    if d1 or d2:
        return True
    if clean_str(t1.get("subfield")) and clean_str(t2.get("subfield")) and norm_expr(t1["subfield"]) != norm_expr(t2["subfield"]):
        return True
    return False


_NUM_BOUND_RE = re.compile(r"([<>≤≥]=?\s*\d+(?:\.\d+)?(?:\s*[–\-~]\s*\d+(?:\.\d+)?)?\s*(?:nm|Å|um|μm|mm|K|MPa|kPa|Pa|%|m²/g|cm³/g)?)")
_CONFLICT_CUE_RE = re.compile(r"(冲突|矛盾|不一致|不同于|争议|contradict|conflict|disagree|inconsistent|versus)", re.IGNORECASE)


def detect_cross_document_conflicts(terms, pending, sources, evidence):
    """Detect cross-document consistency conflicts: bilingual mismatches, numeric/definition clashes, source-status clashes."""
    conflicts = []
    ev_by_id = {e["id"]: e for e in evidence}
    src_by_id = {s["id"]: s for s in sources}
    all_items = [(t, "collected") for t in terms] + [(p, "pending") for p in pending]

    # 1. Bilingual mapping conflicts (same EN -> different ZH, or same ZH -> different EN, excluding declared homonyms)
    en_to_entries = {}
    zh_to_entries = {}
    for item, st in all_items:
        if st != "collected":
            continue
        ne = norm_expr(item.get("en"))
        nz = norm_expr(item.get("zh"))
        if ne:
            en_to_entries.setdefault(ne, []).append(item)
        if nz:
            zh_to_entries.setdefault(nz, []).append(item)

    for ne, grp in en_to_entries.items():
        if len(grp) > 1:
            zhs = {norm_expr(x.get("zh")): x.get("zh") for x in grp if norm_expr(x.get("zh"))}
            if len(zhs) > 1:
                conflicts.append({
                    "conflict_id": f"CF{len(conflicts) + 1:04d}",
                    "type": "bilingual_mapping_conflict",
                    "term_ids": [x["id"] for x in grp],
                    "en": grp[0]["en"],
                    "zh_variants": list(zhs.values()),
                    "summary": f"英文表达 {grp[0]['en']!r} 对应多个不同中文译名: {list(zhs.values())}",
                })

    for nz, grp in zh_to_entries.items():
        if len(grp) > 1:
            ens = {norm_expr(x.get("en")): x.get("en") for x in grp if norm_expr(x.get("en"))}
            if len(ens) > 1:
                conflicts.append({
                    "conflict_id": f"CF{len(conflicts) + 1:04d}",
                    "type": "bilingual_mapping_conflict",
                    "term_ids": [x["id"] for x in grp],
                    "zh": grp[0]["zh"],
                    "en_variants": list(ens.values()),
                    "summary": f"中文表达 {grp[0]['zh']!r} 对应多个不同英文表达: {list(ens.values())}",
                })

    # 2. Cross-source numeric threshold or explicit contradiction cues within a term's evidence
    for t in terms:
        eids = t.get("evidence_ids", [])
        src_quotes = []
        for eid in eids:
            ev = ev_by_id.get(eid)
            if not ev:
                continue
            src_quotes.append((ev.get("source_id"), eid, ev.get("quote", ""), ev.get("concept_note", "")))
        distinct_sources = {s for s, _, _, _ in src_quotes if s}
        if len(distinct_sources) > 1:
            bounds_by_src = {}
            for sid, eid, q, cn in src_quotes:
                nums = set(m.strip() for m in _NUM_BOUND_RE.findall(q) if re.search(r"[<>≤≥]|nm|Å|μm|um|K|MPa|kPa|%", m))
                if nums:
                    bounds_by_src.setdefault(sid, set()).update(nums)
            if len(bounds_by_src) > 1:
                vals = list(bounds_by_src.values())
                if any(v != vals[0] for v in vals[1:]):
                    conflicts.append({
                        "conflict_id": f"CF{len(conflicts) + 1:04d}",
                        "type": "cross_source_boundary_conflict",
                        "term_ids": [t["id"]],
                        "source_ids": sorted(distinct_sources),
                        "evidence_ids": eids,
                        "details": {k: sorted(v) for k, v in bounds_by_src.items()},
                        "summary": f"词条 {t['id']} ({t['en']}) 在不同来源中的定量边界存在差异",
                    })
        for sid, eid, q, cn in src_quotes:
            if _CONFLICT_CUE_RE.search(cn or ""):
                conflicts.append({
                    "conflict_id": f"CF{len(conflicts) + 1:04d}",
                    "type": "explicit_evidence_conflict_note",
                    "term_ids": [t["id"]],
                    "source_ids": [sid] if sid else [],
                    "evidence_ids": [eid],
                    "summary": f"词条 {t['id']} 证据 {eid} 的 concept_note 标注存在文献差异/争议",
                })

    # 3. Source status vs collected term conflict
    for t in terms:
        for eid in t.get("evidence_ids", []):
            ev = ev_by_id.get(eid)
            if not ev:
                continue
            src = src_by_id.get(ev.get("source_id"))
            if src and src.get("status") in UNREADABLE_SOURCE_STATUSES:
                conflicts.append({
                    "conflict_id": f"CF{len(conflicts) + 1:04d}",
                    "type": "source_status_conflict",
                    "term_ids": [t["id"]],
                    "source_ids": [src["id"]],
                    "evidence_ids": [eid],
                    "summary": f"已收录词条 {t['id']} 引用了状态为 {src.get('status')!r} 的来源 {src['id']}",
                })
    return conflicts


def build_outputs(worksheet, case_id=None, existing=None, source_root=None, target_term_count=None):
    """Build the 7 output documents from a worksheet (+ optional existing library)."""
    issues = []
    warnings = []
    if not isinstance(worksheet, dict):
        raise ToolError("worksheet must be a JSON object")
    fin_issues = ensure_finite(worksheet, "worksheet")
    if fin_issues:
        raise ToolError("non-finite JSON values in worksheet: " + "; ".join(fin_issues))
    case_id = clean_str(case_id or worksheet.get("case_id"))
    domain = clean_str(worksheet.get("domain"))
    if not case_id:
        raise ToolError("case_id is required (worksheet.case_id or --case-id)")
    if not domain:
        warnings.append("domain is empty; declare the scope explicitly in summary/SUBMISSION")
    if source_root is None:
        source_root = clean_str(worksheet.get("source_root")) or None
    if target_term_count is None and worksheet.get("target_term_count") is not None:
        target_term_count = worksheet.get("target_term_count")

    raw_sources = list(as_list(worksheet.get("sources")))
    if existing:
        have = {clean_str(s.get("id") or s.get("source_id")) for s in raw_sources if isinstance(s, dict)}
        for s in existing.get("sources", []):
            sid = clean_str(s.get("id") or s.get("source_id"))
            if sid and sid not in have:
                raw_sources.append(s)
    sources, source_by_id, remap, src_issues, source_texts = validate_sources(raw_sources, source_root=source_root)
    issues.extend(src_issues)
    evidence, ev_issues = validate_evidence(
        worksheet.get("evidence"), set(source_by_id), remap, sources, source_texts=source_texts
    )
    issues.extend(ev_issues)
    evidence_by_id = {e["id"]: e for e in evidence}

    if existing:
        for e in existing.get("evidence", []):
            eid = clean_str(e.get("id") or e.get("evidence_id"))
            if eid and eid not in evidence_by_id:
                evidence.append(e)
                evidence_by_id[eid] = e

    raw_terms = list(as_list(worksheet.get("terms")))
    if existing and isinstance(existing.get("terms"), list):
        if raw_terms:
            warnings.append("worksheet terms provided in maintain mode; existing terms were replaced as base")
        else:
            raw_terms = list(existing["terms"])
    terms_accepted = []
    pending = []
    by_expr = {}       # norm_expr(en/zh) -> list of accepted term dicts
    by_stem = {}       # norm_stem(en) -> list of accepted term dicts
    by_alias = {}      # norm_expr(alias) -> list of accepted term dicts
    polysemy_pairs = []
    used_ids = set()
    id_counter = 0
    for t in raw_terms:
        if isinstance(t, dict):
            tid = clean_str(t.get("id") or t.get("term_id"))
            if tid:
                used_ids.add(tid)
            mt = re.match(r"^[TP](\d+)$", tid)
            if mt:
                id_counter = max(id_counter, int(mt.group(1)))

    def next_id(prefix):
        nonlocal id_counter
        while True:
            id_counter += 1
            candidate = f"{prefix}{id_counter:04d}"
            if candidate not in used_ids:
                used_ids.add(candidate)
                return candidate

    def add_pending(term, reason, missing_fields=None, extra=None):
        pid = term["id"] or next_id("P")
        used_ids.add(pid)
        pending.append({
            "id": pid,
            "en": term["en"],
            "zh": term["zh"],
            "subfield": term["subfield"],
            "definition": term["definition"],
            "boundary": term["boundary"],
            "aliases": term["aliases"],
            "evidence_ids": term["evidence_ids"],
            "collection_status": "pending",
            "reason": reason,
            "status_reason": _pending_reason_text(reason, missing_fields),
            "missing_fields": missing_fields or [],
            **(extra or {}),
        })

    for idx, raw in enumerate(raw_terms):
        term = _normalise_term(raw, idx, issues)
        if term is None:
            continue
        if term["id"] and term["id"] in {t["id"] for t in terms_accepted + pending}:
            raise ToolError(f"duplicate term id in worksheet: {term['id']}")
        if not term["id"]:
            term["id"] = next_id("T")
        bad_ev = [e for e in term["evidence_ids"] if e not in evidence_by_id]
        if bad_ev:
            term["evidence_ids"] = [e for e in term["evidence_ids"] if e in evidence_by_id]
            issues.append(f"term {term['id']}: evidence ids not found or dropped: {bad_ev}")
        if term["status_hint"] == "pending":
            add_pending(term, term["reason"] or "整理者标记为待补证（原因未细化）",
                        term.get("missing_fields"))
            continue
        if term.get("missing_fields"):
            add_pending(term, "incomplete_fields", term["missing_fields"])
            continue
        bi_err, bi_warn = _check_bilingual_term(term)
        if bi_err:
            add_pending(term, bi_err)
            continue
        if bi_warn:
            warnings.append(bi_warn)
        if not term["evidence_ids"]:
            add_pending(term, "missing_evidence", ["evidence_ids"])
            continue

        # Duplicate / synonym / polysemy-homonym check
        dup_match = None
        dup_via = ""
        homonym_peers = []
        candidates = []
        for field in ("en", "zh"):
            nv = norm_expr(term[field])
            if nv and nv in by_expr:
                candidates.extend((other, f"same {field}") for other in by_expr[nv])
            if nv and nv in by_alias:
                candidates.extend((other, f"matches alias of {other['id']}") for other in by_alias[nv])
        ns = norm_stem(term["en"])
        if ns and ns in by_stem:
            candidates.extend((other, "singular/plural form") for other in by_stem[ns])
        for al in term["aliases"]:
            na = norm_expr(al)
            if na and na in by_expr:
                candidates.extend((other, f"alias {al!r} matches {other['id']}") for other in by_expr[na])

        seen_cand_ids = set()
        for other, via in candidates:
            if other["id"] in seen_cand_ids:
                continue
            seen_cand_ids.add(other["id"])
            if _are_distinct_homonyms(term, other):
                homonym_peers.append((other["id"], via))
            else:
                dup_match = other["id"]
                dup_via = via
                break

        if dup_match:
            add_pending(
                term,
                f"duplicate_expression (see {dup_match}; {dup_via})",
                extra={"duplicate_of": dup_match},
            )
            continue

        if homonym_peers:
            polysemy_pairs.append({
                "term_id": term["id"],
                "en": term["en"],
                "zh": term["zh"],
                "peers": [p[0] for p in homonym_peers],
                "sense": term.get("sense") or term.get("disambiguation") or term.get("subfield"),
            })

        term_out = {
            "id": term["id"],
            "en": term["en"],
            "zh": term["zh"],
            "subfield": term["subfield"],
            "definition": term["definition"],
            "boundary": term["boundary"],
            "aliases": term["aliases"],
            "evidence_ids": term["evidence_ids"],
            "collection_status": "collected",
            "review_status": clean_str(raw.get("review_status"), "unreviewed"),
        }
        for opt in ("source_group", "sense", "disambiguation", "note"):
            if term.get(opt):
                term_out[opt] = term[opt]
        if term.get("allow_homonym"):
            term_out["allow_homonym"] = True
        terms_accepted.append(term_out)
        for field in ("en", "zh"):
            nv = norm_expr(term[field])
            if nv:
                by_expr.setdefault(nv, []).append(term_out)
        if ns:
            by_stem.setdefault(ns, []).append(term_out)
        for al in term["aliases"]:
            na = norm_expr(al)
            if na:
                by_alias.setdefault(na, []).append(term_out)

    # explicit merges & pre-recorded changes
    changes = []
    raw_changes = as_list(worksheet.get("changes"))
    for c in raw_changes:
        if isinstance(c, dict):
            changes.append({
                "change_id": clean_str(c.get("change_id")) or f"CH{len(changes) + 1:04d}",
                "request_id": clean_str(c.get("request_id")),
                "term_id": clean_str(c.get("term_id") or c.get("id")),
                "op": clean_str(c.get("op")),
                "field": clean_str(c.get("field")),
                "before": c.get("before"),
                "after": c.get("after"),
                "reason": clean_str(c.get("reason")),
                "evidence_ids": [clean_str(x) for x in as_list(c.get("evidence_ids")) if clean_str(x)],
            })
        elif isinstance(c, str):
            changes.append({
                "change_id": f"CH{len(changes) + 1:04d}", "request_id": "",
                "term_id": "", "op": "note", "field": "", "before": None,
                "after": None, "reason": c, "evidence_ids": [],
            })

    def find_accepted(ref):
        ref = clean_str(ref)
        for t in terms_accepted:
            if t["id"] == ref:
                return t
        nr = norm_expr(ref)
        for t in terms_accepted:
            if nr and nr in (norm_expr(t["en"]), norm_expr(t["zh"])):
                return t
        return None

    for m in as_list(worksheet.get("merges")):
        if not isinstance(m, dict):
            continue
        src = find_accepted(m.get("from"))
        dst = find_accepted(m.get("into"))
        reason = clean_str(m.get("reason"))
        if not src or not dst or src is dst:
            issues.append(f"merge skipped: from={m.get('from')!r} into={m.get('into')!r} not both accepted terms")
            continue
        if not reason:
            issues.append(f"merge {src['id']}->{dst['id']} skipped: reason required")
            continue
        before = {"en": src["en"], "zh": src["zh"], "aliases": list(src.get("aliases", []))}
        added = []
        for cand in [src["en"], src["zh"]] + list(src.get("aliases", [])):
            if cand and cand not in [dst["en"], dst["zh"]] and cand not in dst["aliases"]:
                dst["aliases"].append(cand)
                added.append(cand)
        for eid in src.get("evidence_ids", []):
            if eid and eid not in dst["evidence_ids"]:
                dst["evidence_ids"].append(eid)
        terms_accepted.remove(src)
        changes.append({
            "change_id": f"CH{len(changes) + 1:04d}",
            "request_id": clean_str(m.get("request_id")),
            "term_id": src["id"],
            "op": "merge",
            "field": "aliases",
            "before": before,
            "after": {"merged_into": dst["id"], "added_aliases": added},
            "reason": reason,
            "evidence_ids": list(src.get("evidence_ids", [])),
        })

    # backfill evidence -> term_ids
    _backfill_evidence_links(terms_accepted, pending, evidence)

    # cross-document consistency conflict detection
    conflicts = detect_cross_document_conflicts(terms_accepted, pending, sources, evidence)

    run_log_in = worksheet.get("run_log") if isinstance(worksheet.get("run_log"), dict) else {}
    steps = as_list(run_log_in.get("steps"))
    incomplete = list(as_list(run_log_in.get("incomplete")))
    limits = list(as_list(run_log_in.get("limitations")))
    if issues:
        limits.extend(f"worksheet issues: {i}" for i in issues)
    target_shortfall_reason = clean_str(run_log_in.get("target_shortfall_reason"))
    if isinstance(target_term_count, int) and len(terms_accepted) < target_term_count and not target_shortfall_reason:
        target_shortfall_reason = (
            f"已收集 {len(terms_accepted)} 条，低于目标 {target_term_count} 条；"
            f"未达标候选（{len(pending)} 条）已如实放入 pending.json，未编造凑数。"
        )

    outputs = ["terms.json", "pending.json", "sources.json", "evidence.json",
               "changes.json", "run-log.json", "summary.md"]
    generated_at = now_utc()
    library_version = clean_str((existing or {}).get("library_version")) or LIBRARY_VERSION
    run_log = {
        "schema_version": SCHEMA_VERSION,
        "library_version": library_version,
        "case_id": case_id,
        "domain": domain,
        "generated_at": generated_at,
        "model": clean_str(run_log_in.get("model")) or "not-recorded",
        "mode": clean_str(run_log_in.get("mode")) or "skill",
        "tool": f"terminology_tool.py {TOOL_VERSION}",
        "python": platform.python_version(),
        "condition": clean_str(run_log_in.get("condition")),
        "actor": clean_str(run_log_in.get("actor")) or "agent",
        "started_at": clean_str(run_log_in.get("started_at")) or generated_at,
        "finished_at": clean_str(run_log_in.get("finished_at")) or generated_at,
        "network_used": bool(run_log_in.get("network_used", False)),
        "target_term_count": target_term_count,
        "collected_count": len(terms_accepted),
        "pending_count": len(pending),
        "target_shortfall_reason": target_shortfall_reason,
        "polysemy_homonym_pairs": polysemy_pairs,
        "conflicts": conflicts,
        "human_changes": as_list(run_log_in.get("human_changes")),
        "inputs": as_list(run_log_in.get("inputs")) or [clean_str(worksheet.get("worksheet_path"))],
        "steps": steps,
        "steps_count": len(steps),
        "tools_used": [clean_str(t) for t in as_list(run_log_in.get("tools"))] or ["terminology_tool.py"],
        "outputs": outputs,
        "limitations": limits,
        "incomplete": incomplete,
        "warnings": warnings,
        "issues": issues,
    }
    docs = {
        "terms.json": {
            "schema_version": SCHEMA_VERSION, "library_version": library_version,
            "case_id": case_id, "domain": domain,
            "updated_at": generated_at, "terms": terms_accepted,
        },
        "pending.json": {
            "schema_version": SCHEMA_VERSION, "case_id": case_id, "domain": domain,
            "updated_at": generated_at, "pending": pending,
        },
        "sources.json": {
            "schema_version": SCHEMA_VERSION, "case_id": case_id,
            "sources": sources,
        },
        "evidence.json": {
            "schema_version": SCHEMA_VERSION, "case_id": case_id,
            "evidence": evidence,
        },
        "changes.json": {
            "schema_version": SCHEMA_VERSION, "case_id": case_id, "changes": changes,
        },
        "run-log.json": run_log,
    }
    docs["summary.md"] = render_summary(
        domain, case_id, terms_accepted, pending, sources, evidence, changes, run_log
    )
    return docs


def _backfill_evidence_links(terms_accepted, pending, evidence):
    links = {}
    for t in terms_accepted:
        tid = clean_str(t.get("id") or t.get("term_id"))
        for ev in t.get("evidence_ids", []):
            links.setdefault(ev, []).append(tid)
    for p in pending:
        pid = clean_str(p.get("id") or p.get("term_id"))
        for ev in p.get("evidence_ids", []):
            links.setdefault(ev, []).append(pid)
    for e in evidence:
        e["term_ids"] = links.get(e["id"], [])


# ---------------------------------------------------------------------------
# Maintain mode: apply operations to an existing library
# ---------------------------------------------------------------------------
ALLOWED_UPDATE_FIELDS = (
    "en", "zh", "subfield", "definition", "boundary", "usage_boundary",
    "aliases", "evidence_ids", "review_status", "note", "sense", "disambiguation",
)


def apply_ops(existing, ops, source_root=None):
    docs = {
        "terms": [dict(t) for t in existing.get("terms", [])],
        "pending": [dict(p) for p in existing.get("pending", [])],
        "sources": [dict(s) for s in existing.get("sources", [])],
        "evidence": [dict(e) for e in existing.get("evidence", [])],
        "changes": [dict(c) for c in existing.get("changes", [])],
    }
    issues = []
    for i, op in enumerate(as_list(ops)):
        if not isinstance(op, dict):
            issues.append(f"operation[{i}] is not an object; skipped")
            continue
        kind = clean_str(op.get("op")).lower()
        term_id = clean_str(op.get("id") or op.get("term_id"))
        reason = clean_str(op.get("reason"))
        request_id = clean_str(op.get("request_id"))
        base_change = {
            "change_id": f"CH{len(docs['changes']) + 1:04d}",
            "request_id": request_id,
            "term_id": term_id,
            "op": kind,
            "field": clean_str(op.get("field")),
            "before": None,
            "after": None,
            "reason": reason,
            "evidence_ids": [clean_str(x) for x in as_list(op.get("evidence_ids")) if clean_str(x)],
        }
        if kind == "merge":
            src = next((t for t in docs["terms"] if t["id"] == term_id), None)
            dst_id = clean_str(op.get("into"))
            dst = next((t for t in docs["terms"] if t["id"] == dst_id), None)
            if not src or not dst or src is dst:
                issues.append(f"merge skipped (op {i}): from={term_id!r} into={dst_id!r} not both in terms")
                continue
            if not reason:
                issues.append(f"merge skipped (op {i}): reason required")
                continue
            base_change["before"] = {
                "en": src.get("en"), "zh": src.get("zh"),
                "aliases": list(src.get("aliases", [])),
            }
            added = []
            for cand in [src.get("en"), src.get("zh")] + list(src.get("aliases", [])):
                if cand and cand not in [dst.get("en"), dst.get("zh")] and cand not in dst.setdefault("aliases", []):
                    dst["aliases"].append(cand)
                    added.append(cand)
            dst_evs = dst.setdefault("evidence_ids", [])
            for eid in src.get("evidence_ids", []):
                if eid and eid not in dst_evs:
                    dst_evs.append(eid)
            docs["terms"].remove(src)
            base_change["after"] = {"merged_into": dst["id"], "added_aliases": added}
            base_change["term_id"] = src["id"]
            if not base_change["evidence_ids"]:
                base_change["evidence_ids"] = list(src.get("evidence_ids", []))
            docs["changes"].append(base_change)
        elif kind == "update":
            term = next((t for t in docs["terms"] if t["id"] == term_id), None)
            in_pending = False
            if term is None:
                term = next((p for p in docs["pending"] if p["id"] == term_id), None)
                in_pending = term is not None
            field = clean_str(op.get("field"))
            if not term:
                issues.append(f"update skipped (op {i}): term {term_id!r} not found")
                continue
            if field not in ALLOWED_UPDATE_FIELDS:
                issues.append(f"update skipped (op {i}): field {field!r} not allowed")
                continue
            if not reason or ("new" not in op and "to" not in op):
                issues.append(f"update skipped (op {i}): needs reason and new/to")
                continue
            internal_field = "boundary" if field == "usage_boundary" else field
            new_val = op.get("new", op.get("to"))
            if internal_field in ("aliases", "evidence_ids"):
                new_val = [clean_str(x) for x in as_list(new_val) if clean_str(x)]
            else:
                new_val = clean_str(new_val) if new_val is not None else ""
            base_change["field"] = field
            base_change["before"] = term.get(internal_field)
            base_change["after"] = new_val
            term[internal_field] = new_val
            if not in_pending:
                missing_now = [f for f in REQUIRED_TERM_FIELDS if not clean_str(term.get(f))]
                if missing_now or not term.get("evidence_ids"):
                    docs["terms"].remove(term)
                    pend_reason = "incomplete_fields" if missing_now else "missing_evidence"
                    term["collection_status"] = "pending"
                    term["reason"] = pend_reason
                    term["status_reason"] = _pending_reason_text(pend_reason, missing_now or ["evidence_ids"])
                    term["missing_fields"] = missing_now
                    docs["pending"].append(term)
            docs["changes"].append(base_change)
        elif kind == "pend":
            term = next((t for t in docs["terms"] if t["id"] == term_id), None)
            if not term:
                issues.append(f"pend skipped (op {i}): term {term_id!r} not in terms")
                continue
            if not reason:
                issues.append(f"pend skipped (op {i}): reason required")
                continue
            docs["terms"].remove(term)
            missing_now = [f for f in REQUIRED_TERM_FIELDS if not clean_str(term.get(f))]
            docs["pending"].append({
                "id": term["id"], "en": term.get("en", ""), "zh": term.get("zh", ""),
                "subfield": term.get("subfield", ""), "definition": term.get("definition", ""),
                "boundary": term.get("boundary", ""), "aliases": term.get("aliases", []),
                "evidence_ids": term.get("evidence_ids", []),
                "collection_status": "pending", "reason": reason,
                "status_reason": _pending_reason_text(reason, missing_now),
                "missing_fields": missing_now,
            })
            base_change["before"] = {
                "collection_status": "collected",
                "evidence_ids": term.get("evidence_ids", []),
            }
            base_change["after"] = {"collection_status": "pending"}
            docs["changes"].append(base_change)
        elif kind == "promote":
            pterm = next((p for p in docs["pending"] if p["id"] == term_id), None)
            if not pterm:
                issues.append(f"promote skipped (op {i}): pending term {term_id!r} not found")
                continue
            if not reason:
                issues.append(f"promote skipped (op {i}): reason required")
                continue
            pterm = dict(pterm)
            if isinstance(op.get("updates"), dict):
                for uk, uv in op["updates"].items():
                    ik = "boundary" if uk == "usage_boundary" else uk
                    if ik in ALLOWED_UPDATE_FIELDS:
                        pterm[ik] = [clean_str(x) for x in as_list(uv) if clean_str(x)] if ik in ("aliases", "evidence_ids") else clean_str(uv)
            missing_now = [f for f in REQUIRED_TERM_FIELDS if not clean_str(pterm.get(f))]
            if missing_now or not pterm.get("evidence_ids"):
                issues.append(f"promote skipped (op {i}): {term_id} still lacks {missing_now or ['evidence_ids']}")
                continue
            docs["pending"] = [p for p in docs["pending"] if p["id"] != term_id]
            pterm["collection_status"] = "collected"
            pterm.pop("reason", None)
            pterm.pop("status_reason", None)
            pterm["missing_fields"] = []
            docs["terms"].append(pterm)
            base_change["before"] = {"collection_status": "pending"}
            base_change["after"] = {"collection_status": "collected", "evidence_ids": pterm["evidence_ids"]}
            docs["changes"].append(base_change)
        elif kind == "add":
            raw_term = op.get("term")
            if not isinstance(raw_term, dict):
                issues.append(f"add skipped (op {i}): missing term object")
                continue
            existing_ids = {t["id"] for t in docs["terms"] + docs["pending"]}
            cand_id = clean_str(raw_term.get("id") or raw_term.get("term_id"))
            if cand_id and cand_id in existing_ids:
                raise ToolError(f"add: term id {cand_id} already exists")
            if not cand_id:
                max_num = 0
                for eid in existing_ids:
                    mt = re.match(r"^[TP](\d+)$", eid)
                    if mt:
                        max_num = max(max_num, int(mt.group(1)))
                cand_id = f"T{max_num + 1:04d}"
                raw_term = {**raw_term, "id": cand_id}
            # Validate against existing terms via build_outputs with existing terms as base context
            ws = {
                "case_id": existing.get("case_id", "maintain"),
                "domain": existing.get("domain", ""),
                "terms": docs["terms"] + [raw_term],
                "sources": [],
                "evidence": [],
                "changes": [],
            }
            built = build_outputs(
                ws, case_id=existing.get("case_id", "maintain"),
                existing={"sources": docs["sources"], "evidence": docs["evidence"],
                          "terms": [], "pending": []},
                source_root=source_root,
            )
            docs["sources"] = built["sources.json"]["sources"]
            docs["evidence"] = built["evidence.json"]["evidence"]
            new_collected = [t for t in built["terms.json"]["terms"] if t["id"] == cand_id]
            new_pending = [p for p in built["pending.json"]["pending"] if p["id"] == cand_id]
            for t in new_collected:
                docs["terms"].append(t)
            for p in new_pending:
                docs["pending"].append(p)
            issues.extend(built["run-log.json"].get("issues", []))
            base_change["before"] = None
            base_change["after"] = {
                "added_id": cand_id,
                "status": "collected" if new_collected else "pending",
            }
            base_change["term_id"] = cand_id
            docs["changes"].append(base_change)
        elif kind in ("verify", "no_change", "note", "review"):
            base_change["before"] = None
            base_change["after"] = op.get("result") or op.get("note")
            docs["changes"].append(base_change)
        else:
            issues.append(f"operation[{i}]: unknown op {kind!r}; skipped")
    return docs, issues


# ---------------------------------------------------------------------------
# Summary rendering
# ---------------------------------------------------------------------------
def _esc(text, limit=None):
    s = clean_str(text)
    if limit and len(s) > limit:
        s = s[:limit - 1] + "…"
    return s.replace("|", "\\|").replace("\n", " ")


def render_summary(domain, case_id, terms, pending, sources, evidence, changes, run_log):
    target_n = run_log.get("target_term_count")
    target_line = f"（目标范围: {target_n} 条）" if target_n is not None else ""
    lines = [
        f"# 术语库摘要：{_esc(domain) or '(未声明领域)'}",
        "",
        f"- case_id: `{case_id}`",
        f"- 术语收录: {len(terms)} 条{target_line}；待补证: {len(pending)} 条；来源: {len(sources)} 个；"
        f"证据: {len(evidence)} 条；变更记录: {len(changes)} 条",
        "- 收录状态 `collected` 仅表示整理者收录，不代表学术核验通过。",
        "",
    ]
    if run_log.get("target_shortfall_reason"):
        lines.append(f"- 目标数量说明: {_esc(run_log['target_shortfall_reason'], 240)}")
        lines.append("")
    if pending:
        reasons = {}
        for p in pending:
            r = p.get("reason", "")
            reasons[r] = reasons.get(r, 0) + 1
        lines.append("## 待补证原因分布")
        lines.append("")
        for r, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
            lines.append(f"- {_esc(r, 80)}: {n}")
        lines.append("")
    lines.append("## 已收录术语")
    lines.append("")
    if terms:
        lines.append("| ID | English | 中文 | 子方向 | 证据 | 简要定义 |")
        lines.append("|---|---|---|---|---|---|")
        for t in terms:
            lines.append(
                f"| {_esc(t.get('id'))} | {_esc(t.get('en'))} | {_esc(t.get('zh'))} | "
                f"{_esc(t.get('subfield'))} | {', '.join(t.get('evidence_ids', []))} | "
                f"{_esc(t.get('definition'), 80)} |"
            )
    else:
        lines.append("（无）")
    lines.append("")
    lines.append("## 待补证条目")
    lines.append("")
    if pending:
        lines.append("| ID | English | 中文 | 原因 | 关联证据 |")
        lines.append("|---|---|---|---|---|")
        for p in pending:
            lines.append(
                f"| {_esc(p.get('id'))} | {_esc(p.get('en'))} | {_esc(p.get('zh'))} | "
                f"{_esc(p.get('reason'), 100)} | {', '.join(p.get('evidence_ids', []))} |"
            )
    else:
        lines.append("（无）")
    lines.append("")
    lines.append("## 来源")
    lines.append("")
    if sources:
        lines.append("| ID | 文献标识 | 阅读范围 | 状态 |")
        lines.append("|---|---|---|---|")
        for s in sources:
            lines.append(
                f"| {_esc(s.get('id'))} | {_esc(s.get('citation'), 120)} | "
                f"{_esc(s.get('read_scope'), 80)} | {_esc(s.get('status'))} |"
            )
    else:
        lines.append("（无）")
    lines.append("")
    conflicts = run_log.get("conflicts") or []
    poly = run_log.get("polysemy_homonym_pairs") or []
    if conflicts or poly:
        lines.append("## 交叉文献冲突与一词多义记录")
        lines.append("")
        for c in conflicts:
            lines.append(f"- 冲突 {_esc(c.get('conflict_id'))} [{_esc(c.get('type'))}]: {_esc(c.get('summary'), 200)}")
        for hp in poly:
            lines.append(f"- 异义/同形词保留 {_esc(hp.get('term_id'))} ({_esc(hp.get('en'))} / {_esc(hp.get('zh'))}) vs {hp.get('peers')}: {_esc(hp.get('sense'), 120)}")
        lines.append("")
    lines.append("## 未完成与限制")
    lines.append("")
    incomplete = run_log.get("incomplete") or []
    limits = run_log.get("limitations") or []
    if incomplete:
        lines.extend([f"- 未完成: {_esc(x, 200)}" for x in incomplete])
    if limits:
        lines.extend([f"- 限制: {_esc(x, 200)}" for x in limits])
    if not incomplete and not limits:
        lines.append("（无记录）")
    lines.append("")
    lines.append("## 变更记录")
    lines.append("")
    if changes:
        for c in changes:
            lines.append(
                f"- {_esc(c.get('change_id'))}: {_esc(c.get('op'))} {_esc(c.get('term_id'))} "
                f"({_esc(c.get('reason'), 160)})"
            )
    else:
        lines.append("（无）")
    lines.append("")
    lines.append("## 运行条件")
    lines.append("")
    lines.append(f"- 条件: {_esc(run_log.get('condition')) or '未记录'}")
    lines.append(f"- 实际工具: {', '.join(run_log.get('tools_used') or [])}")
    lines.append(f"- 生成时间: {run_log.get('generated_at')}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Writer / audit / CSV
# ---------------------------------------------------------------------------
def write_docs(outdir, docs):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    official = _official_docs(docs)
    for name, doc in official.items():
        if not name.endswith(".md"):
            fin = ensure_finite(doc, name)
            if fin:
                raise ToolError(f"cannot write non-finite JSON in {name}: {fin}")
        p = outdir / name
        if name.endswith(".md"):
            p.write_text(doc, encoding="utf-8", newline="\n")
        else:
            p.write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                         encoding="utf-8", newline="\n")


def load_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolError(f"file not found: {path}")
    except json.JSONDecodeError as exc:
        raise ToolError(f"invalid JSON in {path}: {exc}")
    fin = ensure_finite(data, str(path))
    if fin:
        raise ToolError(f"non-finite JSON in {path}: {'; '.join(fin)}")
    return data


def audit_dir(dirpath, source_root=None):
    d = Path(dirpath)
    docs, errors = _read_library(d)
    warnings = []
    if docs is None:
        return {"valid": False, "errors": errors, "warnings": warnings, "counts": {}, "conflicts": []}
    case_ids = set()
    for name in ("terms.json", "pending.json", "sources.json", "evidence.json",
                 "changes.json", "run-log.json"):
        try:
            data = json.loads((d / name).read_text(encoding="utf-8"))
            if isinstance(data, dict) and "case_id" in data:
                case_ids.add(clean_str(data.get("case_id")))
        except Exception:
            pass
    if len(case_ids) != 1:
        errors.append(f"case_id differs across output files: {sorted(str(c) for c in case_ids)}")
    terms = docs["terms"]
    pending = docs["pending"]
    sources = docs["sources"]
    evidence = docs["evidence"]
    changes = docs["changes"]
    src_ids = {}
    excerpt_ids = {}
    source_texts = {}
    for s in sources:
        sid = s.get("id")
        if not sid:
            errors.append("source without source_id")
            continue
        if sid in src_ids:
            errors.append(f"duplicate source_id: {sid}")
        src_ids[sid] = s
        if not clean_str(s.get("citation")):
            errors.append(f"source {sid}: missing citation")
        if not clean_str(s.get("read_scope")):
            warnings.append(f"source {sid}: read_scope not recorded")
        if clean_str(s.get("status")) in UNREADABLE_SOURCE_STATUSES:
            warnings.append(f"source {sid} has status={s.get('status')!r}; its claims must not be used as facts")
        resolved = _resolve_local_source_path(s, source_root)
        txt = _load_source_text(resolved)
        if txt is not None:
            source_texts[sid] = (str(resolved), txt)
        for ex in s.get("excerpts", []):
            xid = clean_str(ex.get("excerpt_id"))
            if not xid:
                errors.append(f"source {sid}: excerpt without excerpt_id")
                continue
            if xid in excerpt_ids:
                errors.append(f"duplicate excerpt_id {xid} (sources {excerpt_ids[xid]} and {sid})")
            excerpt_ids[xid] = sid
            if not clean_str(ex.get("quote")):
                errors.append(f"excerpt {xid}: missing quote")
            if not clean_str(ex.get("locator")):
                errors.append(f"excerpt {xid}: missing locator")

    ev_ids = {}
    for e in evidence:
        eid = e.get("id")
        if not eid:
            errors.append("evidence without evidence_id")
            continue
        if eid in ev_ids:
            errors.append(f"duplicate evidence_id: {eid}")
        ev_ids[eid] = e
        for field in ("source_id", "quote", "locator", "read_scope"):
            if not clean_str(e.get(field)):
                errors.append(f"evidence {eid}: missing {field}")
        if clean_str(e.get("support_type")) not in SUPPORT_TYPES:
            errors.append(f"evidence {eid}: support_type must be one of {list(SUPPORT_TYPES)}")
        sid = e.get("source_id")
        if sid and sid not in src_ids:
            errors.append(f"evidence {eid}: source_id {sid} not in sources.json")
        elif sid in src_ids and src_ids[sid].get("status") in UNREADABLE_SOURCE_STATUSES:
            errors.append(f"evidence {eid}: cites source {sid} with status={src_ids[sid].get('status')!r}")
        if sid in source_texts and clean_str(e.get("quote")):
            src_path, src_txt = source_texts[sid]
            if check_quote_verbatim(e["quote"], src_txt) is False:
                errors.append(f"evidence {eid}: quote not found verbatim in local source {src_path}")
        xid = clean_str(e.get("excerpt_id"))
        if not xid:
            errors.append(f"evidence {eid}: missing excerpt_id")
        elif xid in excerpt_ids:
            if excerpt_ids[xid] != clean_str(sid):
                errors.append(f"evidence {eid}: excerpt_id {xid} belongs to another source")
        elif sources:
            errors.append(f"evidence {eid}: excerpt_id {xid} not listed in its source's excerpts")

    seen_en, seen_zh = {}, {}
    all_ids = {}
    for t in terms:
        tid = t.get("id")
        if not tid:
            errors.append("term without stable term_id")
            continue
        if tid in all_ids:
            errors.append(f"duplicate term_id: {tid}")
        all_ids[tid] = t
        for field in REQUIRED_TERM_FIELDS + ("en", "zh"):
            if not clean_str(t.get(field)):
                errors.append(f"term {tid}: missing {field}")
        bi_err, bi_warn = _check_bilingual_term(t)
        if bi_err:
            errors.append(f"term {tid}: bilingual/placeholder check failed ({bi_err})")
        if bi_warn:
            warnings.append(bi_warn)
        if t.get("collection_status") != "collected":
            errors.append(f"term {tid}: status must be 'collected' in terms.json")
        if not t.get("evidence_ids"):
            errors.append(f"term {tid}: no evidence_ids")
        for ev in t.get("evidence_ids", []):
            if ev not in ev_ids:
                errors.append(f"term {tid}: evidence id {ev} not in evidence.json")
            elif tid not in ev_ids[ev].get("term_ids", []):
                errors.append(f"term {tid}: evidence {ev} does not back-reference {tid} in term_ids")
        for field, seen in (("en", seen_en), ("zh", seen_zh)):
            nv = norm_expr(t.get(field))
            if nv in seen:
                prev_t = seen[nv]
                if _are_distinct_homonyms(t, prev_t):
                    warnings.append(
                        f"polysemy/homonym pair kept separate on {field}: {prev_t['id']} & {tid} ({t.get(field)!r})"
                    )
                else:
                    errors.append(f"term {tid} duplicates {prev_t['id']} on {field}: {t.get(field)!r}")
            elif nv:
                seen[nv] = t

    pending_ids = set()
    for p in pending:
        tid = p.get("id")
        if not tid:
            errors.append("pending entry without term_id")
            continue
        pending_ids.add(tid)
        if tid in all_ids:
            errors.append(f"pending term_id {tid} collides with collected term id")
        if p.get("collection_status") != "pending":
            errors.append(f"pending {tid}: status must be 'pending' in pending.json")
        if not clean_str(p.get("reason")):
            errors.append(f"pending {tid}: missing status_reason")
        for ev in p.get("evidence_ids", []):
            if ev not in ev_ids:
                errors.append(f"pending {tid}: evidence id {ev} not in evidence.json")
            elif tid not in ev_ids[ev].get("term_ids", []):
                errors.append(f"pending {tid}: evidence {ev} does not back-reference {tid} in term_ids")

    for e in evidence:
        for tid in e.get("term_ids", []):
            if tid not in all_ids and tid not in pending_ids:
                errors.append(f"evidence {e.get('id')}: term_ids entry {tid} not found")
        if len(clean_str(e.get("quote"))) > 500:
            warnings.append(
                f"evidence {e.get('id')}: quote is long ({len(clean_str(e.get('quote')))} chars); "
                "keep short verbatim quotes"
            )

    conflicts = detect_cross_document_conflicts(terms, pending, sources, evidence)
    for cf in conflicts:
        if cf["type"] == "source_status_conflict":
            errors.append(cf["summary"])
        else:
            warnings.append(f"conflict {cf['conflict_id']} ({cf['type']}): {cf['summary']}")

    runlog = docs["run_log"]
    if runlog.get("steps_count") != len(runlog.get("steps", [])):
        errors.append("run-log.json: steps_count does not match len(steps)")
    if not runlog.get("condition"):
        warnings.append("run-log.json: condition not recorded")
    if not runlog.get("tools_used"):
        warnings.append("run-log.json: tools_used not recorded")
    for field in ("model", "mode", "network_used", "started_at", "finished_at"):
        if field not in runlog:
            warnings.append(f"run-log.json: {field} not recorded")

    counts = {
        "terms": len(terms),
        "pending": len(pending),
        "sources": len(sources),
        "evidence": len(evidence),
        "changes": len(changes),
        "conflicts": len(conflicts),
        "terms_with_evidence": sum(1 for t in terms if t.get("evidence_ids")),
    }
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "counts": counts,
        "conflicts": conflicts,
        "case_id": next(iter(case_ids)) if case_ids else None,
    }


def cmd_assemble(args):
    ws = load_json(args.worksheet)
    ws["worksheet_path"] = str(Path(args.worksheet))
    target_n = args.target_count if getattr(args, "target_count", None) is not None else ws.get("target_term_count")
    docs = build_outputs(
        ws,
        case_id=args.case_id,
        source_root=getattr(args, "source_root", None) or None,
        target_term_count=target_n,
    )
    write_docs(args.outdir, docs)
    audit = audit_dir(args.outdir, source_root=getattr(args, "source_root", None) or None)
    return {
        "tool": "terminology_tool.py assemble",
        "ok": audit["valid"],
        "outdir": str(Path(args.outdir)),
        "files": sorted(docs.keys()),
        "audit": audit,
    }


def cmd_maintain(args):
    base = Path(args.base_dir)
    existing, load_errors = _read_library(base)
    if existing is None:
        raise ToolError("base library is not readable: " + "; ".join(load_errors))
    existing["pending_key"] = "terms"
    ws = load_json(args.worksheet)
    ws["worksheet_path"] = str(Path(args.worksheet))
    src_root = getattr(args, "source_root", None) or clean_str(ws.get("source_root")) or None

    for s in as_list(ws.get("sources")):
        if isinstance(s, dict):
            sid = clean_str(s.get("id") or s.get("source_id"))
            if sid and all(x.get("id") != sid for x in existing["sources"]):
                existing["sources"].append(s)
    for e in as_list(ws.get("evidence")):
        if isinstance(e, dict):
            eid = clean_str(e.get("id") or e.get("evidence_id"))
            if eid and all(x.get("id") != eid for x in existing["evidence"]):
                existing["evidence"].append(e)

    ops = as_list(ws.get("operations"))
    state, op_issues = apply_ops(existing, ops, source_root=src_root)
    target_n = (
        args.target_count
        if getattr(args, "target_count", None) is not None
        else ws.get("target_term_count", (existing.get("run_log") or {}).get("target_term_count"))
    )
    ws_state = {
        "case_id": args.case_id or clean_str(ws.get("case_id") or existing.get("case_id")),
        "domain": clean_str(ws.get("domain") or existing.get("domain") or (existing.get("run_log") or {}).get("domain")),
        "sources": as_list(ws.get("sources")),
        "evidence": as_list(ws.get("evidence")),
        "terms": state["terms"] + as_list(ws.get("terms")),
        "changes": as_list(ws.get("changes")),
        "merges": as_list(ws.get("merges")),
        "run_log": ws.get("run_log") or {},
        "worksheet_path": ws["worksheet_path"],
    }
    existing_ctx = {
        "sources": state["sources"],
        "evidence": state["evidence"],
        "terms": [],
        "pending": [],
        "library_version": existing.get("library_version"),
    }
    docs = build_outputs(
        ws_state,
        case_id=ws_state["case_id"],
        existing=existing_ctx,
        source_root=src_root,
        target_term_count=target_n,
    )
    # Merge preserved pending items from state without colliding IDs
    existing_pending_ids = {p["id"] for p in docs["pending.json"]["pending"]}
    for sp in state["pending"]:
        if sp["id"] not in existing_pending_ids:
            docs["pending.json"]["pending"].append(sp)
            existing_pending_ids.add(sp["id"])
    # Merge state changes (avoid duplicating CH IDs)
    merged_changes = list(docs["changes.json"]["changes"]) + list(state["changes"])
    for idx, ch in enumerate(merged_changes):
        ch["change_id"] = f"CH{idx + 1:04d}"
    docs["changes.json"]["changes"] = merged_changes

    # Final bidirectional evidence -> term_ids backfill including ALL state pending items
    _backfill_evidence_links(
        docs["terms.json"]["terms"],
        docs["pending.json"]["pending"],
        docs["evidence.json"]["evidence"],
    )
    conflicts = detect_cross_document_conflicts(
        docs["terms.json"]["terms"],
        docs["pending.json"]["pending"],
        docs["sources.json"]["sources"],
        docs["evidence.json"]["evidence"],
    )

    run_log = docs["run-log.json"]
    run_log["issues"] = list(run_log.get("issues", [])) + op_issues
    run_log["pending_count"] = len(docs["pending.json"]["pending"])
    run_log["conflicts"] = conflicts
    docs["summary.md"] = render_summary(
        docs["terms.json"]["domain"], docs["terms.json"]["case_id"],
        docs["terms.json"]["terms"], docs["pending.json"]["pending"],
        docs["sources.json"]["sources"], docs["evidence.json"]["evidence"],
        docs["changes.json"]["changes"], run_log,
    )
    write_docs(args.outdir, docs)
    audit = audit_dir(args.outdir, source_root=src_root)
    if op_issues:
        audit["warnings"] = list(audit.get("warnings", [])) + op_issues
    return {
        "tool": "terminology_tool.py maintain",
        "ok": audit["valid"],
        "outdir": str(Path(args.outdir)),
        "audit": audit,
    }


def cmd_audit(args):
    return {
        "tool": "terminology_tool.py audit",
        **audit_dir(args.dir, source_root=getattr(args, "source_root", None) or None),
    }


def cmd_export_csv(args):
    d = Path(args.dir)
    audit = audit_dir(d)
    docs, errors = _read_library(d)
    if docs is None:
        raise ToolError("library is not readable: " + "; ".join(errors))
    outdir = Path(args.outdir) if args.outdir else d
    outdir.mkdir(parents=True, exist_ok=True)

    def write_csv(name, rows, fields):
        p = outdir / name
        with p.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({
                    k: (json.dumps(v, ensure_ascii=False, allow_nan=False) if isinstance(v, (list, dict)) else v)
                    for k, v in r.items()
                })
        return str(p)

    term_fields = [
        "term_id", "zh", "en", "subfield", "definition", "usage_boundary",
        "aliases", "evidence_ids", "status", "status_reason",
    ]
    written = [
        write_csv("terms.csv", [_official_term(t, "collected") for t in docs["terms"]], term_fields),
        write_csv("pending.csv", [_official_term(p, "pending") for p in docs["pending"]], term_fields),
        write_csv(
            "sources.csv",
            [_official_source(s, docs["evidence"]) for s in docs["sources"]],
            ["source_id", "work_id", "citation", "type", "year", "doi", "url", "link",
             "language", "read_scope", "status", "note"],
        ),
        write_csv(
            "evidence.csv",
            [_official_evidence(e) for e in docs["evidence"]],
            ["evidence_id", "term_id", "term_ids", "source_id", "excerpt_id", "quote",
             "locator", "support_type", "concept_note"],
        ),
        write_csv(
            "changes.csv",
            docs["changes"],
            ["change_id", "request_id", "term_id", "op", "field", "before", "after",
             "reason", "evidence_ids"],
        ),
    ]
    return {
        "tool": "terminology_tool.py export-csv",
        "ok": audit["valid"],
        "written": written,
        "audit": audit,
    }


def build_parser():
    p = argparse.ArgumentParser(description="Bilingual terminology library builder and validator")
    sub = p.add_subparsers(dest="command", required=True)

    q = sub.add_parser("plan", help="inventory material paths from a case input.json")
    q.add_argument("--input", required=True)
    q.add_argument("--out")
    q.set_defaults(func=cmd_plan)

    q = sub.add_parser("assemble", help="build outputs from a worksheet")
    q.add_argument("--worksheet", required=True)
    q.add_argument("--outdir", required=True)
    q.add_argument("--case-id", default="")
    q.add_argument("--source-root", default="")
    q.add_argument("--target-count", type=int, default=None)
    q.set_defaults(func=cmd_assemble)

    q = sub.add_parser("maintain", help="apply change operations to an existing library")
    q.add_argument("--base-dir", required=True)
    q.add_argument("--worksheet", required=True)
    q.add_argument("--outdir", required=True)
    q.add_argument("--case-id", default="")
    q.add_argument("--source-root", default="")
    q.add_argument("--target-count", type=int, default=None)
    q.set_defaults(func=cmd_maintain)

    q = sub.add_parser("audit", help="validate cross-references and schema of outputs")
    q.add_argument("--dir", required=True)
    q.add_argument("--source-root", default="")
    q.set_defaults(func=cmd_audit)

    q = sub.add_parser("export-csv", help="export CSV views of the outputs")
    q.add_argument("--dir", required=True)
    q.add_argument("--outdir", default="")
    q.set_defaults(func=cmd_export_csv)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
    except ToolError as exc:
        print(json.dumps({"tool": "terminology_tool.py", "ok": False, "error": str(exc)},
                         ensure_ascii=False, indent=2, allow_nan=False))
        return 2
    except Exception as exc:
        print(json.dumps({
            "tool": "terminology_tool.py", "ok": False,
            "error": f"{type(exc).__name__}: {exc}", "unexpected": True,
        }, ensure_ascii=False, indent=2, allow_nan=False))
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    out = getattr(args, "out", None)
    if out and args.command == "plan":
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(json.dumps({"ok": True, "written": out}, ensure_ascii=False, allow_nan=False))
    else:
        print(text)
    if result.get("ok") is False or (args.command == "audit" and not result.get("valid")):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
