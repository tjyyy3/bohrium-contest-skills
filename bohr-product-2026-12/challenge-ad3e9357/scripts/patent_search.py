#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patent_search.py — 专利与技术文献检索（离线 Skill 脚本；PDF 解析器可选）。

子命令:
  inspect  --input case.json [--input-dir DIR] [--out FILE]
  search   --input case.json [--input-dir DIR] --outdir DIR
  validate --result result.json [--input case.json] [--input-dir DIR]

设计要点:
  * 只从输入材料/用例内语料检索，不联网、不补造专利或文献；
  * 专利号/申请号/优先权号规范化并互认（US/WO/EP/CN/JP/KR/DE/GB 等）；
  * 族归并只基于记录中给出的 family_id/simple_family/申请号/优先权号，标注依据，
    并提示“observed links 不是完整族/权利要求范围”；
  * 法律状态只取记录所载并标注来源/日期，缺来源、缺日期、冲突都如实记录，不推断；
  * 访问受限/认证失败的来源不进入候选，只记 gaps；
  * 输出 result.json 含 output_contract 全部字段 + case_id + 诚实 status/sources/uncertainties/change_records。
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import io
import json
import re
import sys
import unicodedata
from pathlib import Path

VERSION = "1.2.0"
STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
PATENT_RECORD_TYPES = ("patent", "grant", "publication", "application", "design", "utility",
                       "patent_grant", "patent_application", "utility_model", "pct", "invention")
BLOCKED_ACCESS = {"auth_required", "rate_limited", "restricted", "login_required",
                  "failed", "error", "paywalled", "forbidden", "unauthorized",
                  "not_authorized", "timeout"}
UNKNOWN_LEGAL = {"", "unknown", "n/a", "na", "none", "not_available", "unavailable", "未公开", "未知"}
COUNTRIES = ("US", "WO", "EP", "CN", "JP", "KR", "DE", "GB", "FR", "CA", "AU", "IN",
             "RU", "BR", "TW", "CH", "SE", "NL", "ES", "AT", "DK", "FI", "NO", "PL",
             "CZ", "HU", "BE", "IT", "SG", "MX", "ZA", "IL", "NZ", "IE", "PT", "GR",
             "TR", "EA", "AP", "OA", "AR", "CL", "CO", "TH", "MY", "VN", "PH", "ID",
             "SA", "AE", "EG", "UA", "RO", "BG", "HR", "SI", "SK", "LT", "LV", "EE",
             "IS", "LU", "MC", "MT", "CY", "YU", "SU", "CS", "DD", "HK", "MO")
STOPWORDS = {"a", "an", "the", "of", "and", "or", "for", "to", "in", "on", "with", "by",
             "at", "from", "as", "is", "are", "was", "were", "be", "been", "this",
             "that", "these", "those", "it", "its", "their", "via", "using", "use",
             "about", "into", "than", "then", "also", "such", "can", "may", "we", "our"}
KIND_RANK = {"article": 3, "review": 3, "proceedings": 3, "book": 3, "patent": 2,
             "grant": 2, "publication": 1, "application": 1, "preprint": 0}
FIELD_WEIGHTS = {"title": 4.0, "abstract": 2.0, "claims": 2.5, "text": 1.0,
                 "ipc": 2.0, "cpc": 2.0, "assignee": 1.5, "inventors": 1.0, "keywords": 1.5}
CONTRACT_KEYS = ("output_contract", "output_fields", "required_outputs", "expected_output",
                 "outputs", "required_fields")
RECORD_LIST_KEYS = ("corpus", "records", "patents", "documents", "literature", "works", "items", "articles")
MATERIAL_FILE_KINDS = {".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl", ".csv": "csv",
                       ".tsv": "tsv", ".txt": "text", ".md": "text", ".pdf": "pdf"}


def now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path: Path):
    data = path.read_bytes()
    text = decode_bytes(data)
    return json.loads(text)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    path.write_bytes(text.encode("utf-8"))


def decode_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(enc)
        except Exception:  # noqa: BLE001
            continue
    return data.decode("utf-8", "replace")


def normalize_contract(raw):
    """把 output_contract 三种形状（dict/list/str）统一为字段名列表。"""
    if raw is None:
        return [], "output_contract_not_found_in_case"
    fields = []
    note = ""
    if isinstance(raw, str):
        s = raw.strip()
        if s.startswith("{") or s.startswith("["):
            try:
                raw = json.loads(s)
            except Exception:  # noqa: BLE001
                note = "output_contract_string_not_json; split by punctuation"
                fields = [x.strip() for x in re.split(r"[,，;；\n]", s) if x.strip()]
        else:
            note = "output_contract_given_as_text; split by punctuation"
            fields = [x.strip() for x in re.split(r"[,，;；\n|=]+", s) if x.strip()]
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, dict):
                name = v.get("field") or v.get("name") or v.get("key") or k
            else:
                name = k
            fields.append(str(name))
    elif isinstance(raw, list):
        for i, item in enumerate(raw):
            if isinstance(item, str):
                fields.append(item.strip())
            elif isinstance(item, dict):
                name = item.get("field") or item.get("name") or item.get("key") or item.get("id")
                fields.append(str(name) if name else "field_%d" % (i + 1))
            else:
                note = note or "output_contract_list_item_ignored"
    out = []
    for f in fields:
        f = str(f).strip()
        if f and f not in out:
            out.append(f)
    return out, note


# ---------------------------------------------------------------------------
# 号码规范化
# ---------------------------------------------------------------------------
_NUM_RE = re.compile(r"^([A-Z]{2})([0-9A-Z]+)$")


def _strip_prefix(text: str) -> str:
    up = unicodedata.normalize("NFKC", str(text)).strip().upper()
    up = re.sub(r"^(?:专利号|公开号|公告号|申请号|优先权号|PUBLICATION\s*NUMBER|APPLICATION\s*NUMBER|"
                r"PATENT\s*NUMBER|PATENT\s*NO|PATENT|PUBLICATION|PUB|APPL|APP|专利)\s*[:：#]?\s*", "", up)
    return up


def normalize_patent_number(raw):
    """返回 {raw, normalized, base, country, digits, kind_code, kind, variants}。"""
    original = str(raw if raw is not None else "").strip()
    up = _strip_prefix(original)
    result = {"raw": original, "normalized": "", "base": "", "country": "", "digits": "",
              "kind_code": "", "kind": "unknown", "variants": []}
    if not up:
        return result
    # 优先权/申请号上下文线索
    hint_application = bool(re.search(r"(?:申请|APPLICATION|APPL|APP\b|PCT/|/|\.)", up)) and "WO" not in up
    hint_pct = "PCT/" in up
    # 抽取国家码
    country = ""
    rest = up
    m = re.match(r"^([A-Z]{2})(?=\s*[0-9])\s*(.*)$", up)
    if m and m.group(1) in COUNTRIES:
        country, rest = m.group(1), m.group(2)
    compact = re.sub(r"[\s\.,\-_/()]", "", rest)
    # 末尾 kind code（字母 + 可选数字），如 B2 / A1 / A / U / S
    kind_code = ""
    mk = re.search(r"([A-Z]\d?)$", compact)
    digits = compact
    if mk and any(ch.isdigit() for ch in compact[:-len(mk.group(1))] or ""):
        cand = mk.group(1)
        if cand in ("A", "A1", "A2", "A9", "B", "B1", "B2", "B3", "C", "C1", "C2",
                    "U", "U1", "S", "S1", "Y", "Y1", "P", "P1", "T", "T1", "T5",
                    "E", "E1", "D", "D1", "W", "W1", "G", "G1"):
            kind_code = cand
            digits = compact[:-len(cand)]
    digits = re.sub(r"[^0-9A-Z]", "", digits)
    if not digits or not any(ch.isdigit() for ch in digits):
        # 回退：抽取所有数字
        digits = re.sub(r"\D", "", up)
        country = country or (up[:2] if re.match(r"^[A-Z]{2}", up) else "")
    if country and not country.isalpha():
        country = ""
    # 去除校验位（如 CN201910123456.6 / EP 20123456.7）
    check_digit = ""
    mchk = re.search(r"\.(\d|X)$", up)
    if mchk:
        check_digit = mchk.group(1)
    # 分类
    kind = "publication"
    if not country:
        kind = "unknown"
    elif hint_pct:
        kind = "application"
    elif hint_application and "/" in up:
        left = up.split("/")[0]
        ld = re.sub(r"\D", "", left)
        if 2 <= len(ld) <= 2 or (country in ("WO", "EP") and len(ld) in (4, 8)):
            kind = "application"
    elif country in ("US",) and kind_code.startswith(("B", "C")) and len(digits) >= 7:
        kind = "grant"
    elif country in ("US",) and len(digits) == 11 and not hint_application:
        kind = "publication"
    elif country in ("US",) and len(digits) == 8 and not hint_application:
        kind = "grant"
    elif country in ("CN", "EP", "WO") and len(digits) >= 10 and not kind_code:
        kind = "application"
    elif len(digits) == 0:
        kind = "unknown"
    normalized = "%s%s%s" % (country.lower(), digits, kind_code.lower()) if country else digits
    base = normalized
    variants = []
    def add(v):
        v = str(v).strip().lower()
        if v and v not in variants:
            variants.append(v)
    add(normalized)
    if country:
        add(country.lower() + digits)                  # 去掉 kind code
        add(digits + kind_code.lower())                # 去掉国家码
        add(digits)                                    # 纯数字
        if kind_code:
            add(country.lower() + digits + kind_code[0].lower())
    add(original.lower())
    if "/" in up:
        add(re.sub(r"[\s\.,\-_]", "", up).lower())
    result.update({"normalized": normalized, "base": base, "country": country,
                   "digits": digits, "kind_code": kind_code, "kind": kind,
                   "variants": variants, "check_digit": check_digit})
    return result


_CLASS_CODE_RE = re.compile(r"\b([A-HY]\d{2}[A-Z])\s*(\d{1,4})\s*/\s*(\d{2,6})\b", re.IGNORECASE)
_CLASS_SUBCLASS_RE = re.compile(r"\b([A-HY]\d{2}[A-Z])\b")


def extract_classification_codes(text: str):
    """抽取并规范化 IPC/CPC 分类号，返回 [{raw, compact, spaced, group, subclass}]。"""
    s = unicodedata.normalize("NFKC", str(text or "")).upper()
    out = []
    seen = set()
    for m in _CLASS_CODE_RE.finditer(s):
        sub, grp, subgrp = m.group(1), m.group(2), m.group(3)
        compact = "%s%s/%s" % (sub, grp, subgrp)
        spaced = "%s %s/%s" % (sub, grp, subgrp)
        group = "%s%s/" % (sub, grp)
        if compact not in seen:
            seen.add(compact)
            out.append({"raw": m.group(0), "compact": compact, "spaced": spaced,
                        "group": group, "subclass": sub})
    for m in _CLASS_SUBCLASS_RE.finditer(s):
        sub = m.group(1)
        if not any(x["subclass"] == sub for x in out) and sub not in seen:
            seen.add(sub)
            out.append({"raw": sub, "compact": sub, "spaced": sub, "group": sub, "subclass": sub})
    return out


def looks_like_classification(text: str) -> bool:
    s = unicodedata.normalize("NFKC", str(text or "")).strip().upper()
    s = re.sub(r"^(?:IPC|CPC|分类号|主分类号)\s*[:：]?\s*", "", s)
    return bool(re.fullmatch(r"[A-HY]\d{2}[A-Z](?:\s*\d{1,4}\s*/\s*\d{2,6})?", s))


def looks_like_number(text: str) -> bool:
    if looks_like_classification(text):
        return False
    s = _strip_prefix(text)
    if not s:
        return False
    if re.match(r"^PCT/[A-Z]{2}\d{2,4}/\d{3,}$", s):
        return True
    if re.match(r"^(?:%s)[\s\-_/]*\d[\d\s,./\-]*(?:[A-Z]\d?)?$" % "|".join(COUNTRIES), s):
        return True
    if re.match(r"^\d{1,3}(?:,\d{3}){2,}(?:\s*[A-Z]\d?)?$", s):
        return True
    if re.match(r"^\d{7,}(?:\s*[A-Z]\d?)?$", s):
        return True
    if re.match(r"^\d{2}/\d{3},\d{3}$", s) or re.match(r"^\d{2}/\d{6}$", s):
        return True
    return False


# ---------------------------------------------------------------------------
# 材料加载 / 记录提取
# ---------------------------------------------------------------------------
def _first(d, keys):
    for k in keys:
        if k in d and d.get(k) not in (None, "", [], {}):
            return d.get(k)
    return None


def _as_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "\n".join(_as_text(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _claims_text(v) -> str:
    if v is None:
        return ""
    parts = []
    if isinstance(v, list):
        for i, c in enumerate(v):
            if isinstance(c, dict):
                num = c.get("claim_number") or c.get("number") or c.get("id") or (i + 1)
                parts.append("%s. %s" % (num, _as_text(c.get("text") or c.get("claim") or c)))
            else:
                parts.append(_as_text(c))
    else:
        parts.append(_as_text(v))
    return "\n".join(parts)


def _list_vals(v, out=None):
    out = out if out is not None else []
    if v is None:
        return out
    if isinstance(v, str):
        # 避免把 US 千分位逗号（如 US 10,123,456 B2 / US 62/100,001）误拆成多条
        for x in re.split(r"(?:,\s+|(?<!\d),|,(?!\d))|[;；、\n]+", v):
            x = x.strip()
            if x:
                out.append(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            _list_vals(x, out)
    elif isinstance(v, dict):
        for k in ("number", "id", "value", "text", "name"):
            if k in v:
                _list_vals(v[k], out)
                break
    return out


def normalize_record(raw, idx, source_meta):
    if not isinstance(raw, dict):
        return None
    rid = _first(raw, ("record_id", "id", "uid", "key", "paper_id", "work_id", "doc_id"))
    if rid is None:
        rid = "rec_%d" % (idx + 1)
    rec = {
        "record_id": str(rid),
        "record_type": str(_first(raw, ("record_type", "type", "kind", "doc_type", "publication_type")) or "patent").lower(),
        "title": _as_text(_first(raw, ("title", "name", "paper_title"))),
        "abstract": _as_text(_first(raw, ("abstract", "summary"))),
        "claims": _claims_text(_first(raw, ("claims", "claim_text"))),
        "text": _as_text(_first(raw, ("text", "full_text", "description", "body", "content", "ocr_text"))),
        "assignee": _as_text(_first(raw, ("assignee", "applicant", "assignees", "applicants", "organization"))),
        "inventors": _as_text(_first(raw, ("inventors", "authors", "author", "inventor"))),
        "ipc": " ".join(_list_vals(_first(raw, ("ipc", "ipc_codes")))),
        "cpc": " ".join(_list_vals(_first(raw, ("cpc", "cpc_codes")))),
        "keywords": _as_text(_first(raw, ("keywords", "index_terms"))),
        "publication_date": _date_str(_first(raw, ("publication_date", "date", "published", "published_date", "pub_date"))),
        "filing_date": _date_str(_first(raw, ("filing_date", "application_date", "filed"))),
        "priority_date": _date_str(_first(raw, ("priority_date", "earliest_priority_date"))),
        "priority_numbers": _list_vals(_first(raw, ("priority_numbers", "priorities", "priority_number"))),
        "application_number": _as_text(_first(raw, ("application_number", "app_number", "application", "application_no"))),
        "publication_number": _as_text(_first(raw, ("publication_number", "pub_number", "publication_no", "number",
                                                    "patent_number", "grant_number", "doc_number", "source_id"))),
        "family_id": _as_text(_first(raw, ("family_id", "simple_family", "docdb_family", "family", "patent_family"))),
        "link": _list_vals(_first(raw, ("links", "related_numbers", "cited", "references"))),
        "legal_status": _as_text(_first(raw, ("legal_status", "status", "legal_status_text"))),
        "status_date": _date_str(_first(raw, ("status_date", "legal_status_date", "as_of", "status_as_of"))),
        "status_source": _as_text(_first(raw, ("status_source", "legal_status_source", "status_authority"))),
        "access_status": str(_first(raw, ("access_status", "access", "access_state")) or "ok").lower(),
        "license": _as_text(_first(raw, ("license", "licence", "rights"))),
        "notes": _as_text(_first(raw, ("notes", "note", "remarks", "ocr_notes"))),
        "source": raw.get("source") if isinstance(raw.get("source"), str) else _as_text(raw.get("source") or source_meta),
    }
    if isinstance(raw.get("source"), dict):
        rec["source"] = json.dumps(raw["source"], ensure_ascii=False)
    rec["raw_fields"] = sorted(k for k in raw.keys())
    return rec


def _date_str(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    m = re.search(r"(\d{4})(?:[-/年.](\d{1,2}))?(?:[-/月.](\d{1,2}))?", s)
    if not m:
        return ""
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if mo is None:
        return y
    if d is None:
        return "%s-%02d" % (y, int(mo))
    return "%s-%02d-%02d" % (y, int(mo), int(d))


def _parse_records_payload(payload, source_meta, warnings):
    out = []
    if isinstance(payload, dict):
        for k in RECORD_LIST_KEYS:
            v = payload.get(k)
            if isinstance(v, (list, dict)):
                inner = _parse_records_payload(v, source_meta, warnings)
                if inner:
                    return inner
        # 单个记录或 dict-of-records
        if any(k in payload for k in ("title", "abstract", "publication_number", "number", "record_id", "id")):
            rec = normalize_record(payload, 0, source_meta)
            if rec:
                out.append(rec)
            return out
        for k, v in payload.items():
            if isinstance(v, dict) and any(x in v for x in ("title", "abstract", "number", "publication_number")):
                rec = normalize_record(v, len(out), source_meta)
                if rec:
                    out.append(rec)
        return out
    if isinstance(payload, list):
        for i, item in enumerate(payload):
            if isinstance(item, dict):
                rec = normalize_record(item, i, source_meta)
                if rec:
                    out.append(rec)
            else:
                warnings.append("%s: list_item_ignored_%d" % (source_meta, i))
    return out


def _parse_csv(text, source_meta, warnings, delim=None):
    out = []
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;") if delim is None and text.strip() else None
        reader = csv.DictReader(io.StringIO(text), dialect=dialect) if dialect else csv.DictReader(io.StringIO(text))
        for i, row in enumerate(reader):
            if not row:
                continue
            clean = {str(k).strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            rec = normalize_record(clean, i, source_meta)
            if rec:
                out.append(rec)
    except Exception as exc:  # noqa: BLE001
        warnings.append("%s: csv_parse_error_%s" % (source_meta, str(exc)[:80]))
    return out


KNOWN_TEXT_RECORD_KEYS = {
    "record_id", "id", "uid", "key", "paper_id", "work_id", "doc_id",
    "record_type", "type", "kind", "doc_type", "publication_type",
    "title", "name", "paper_title", "abstract", "summary", "claims", "claim_text",
    "text", "full_text", "description", "body", "content", "ocr_text",
    "assignee", "applicant", "assignees", "applicants", "organization",
    "inventors", "authors", "author", "inventor",
    "ipc", "ipc_codes", "cpc", "cpc_codes", "keywords", "index_terms",
    "publication_date", "date", "published", "published_date", "pub_date",
    "filing_date", "application_date", "filed",
    "priority_date", "earliest_priority_date",
    "priority_numbers", "priorities", "priority_number",
    "application_number", "app_number", "application", "application_no",
    "publication_number", "pub_number", "publication_no", "number",
    "patent_number", "grant_number", "doc_number", "source_id",
    "family_id", "simple_family", "docdb_family", "family", "patent_family",
    "links", "related_numbers", "cited", "references",
    "legal_status", "status", "legal_status_text",
    "status_date", "legal_status_date", "as_of", "status_as_of",
    "status_source", "legal_status_source", "status_authority",
    "access_status", "access", "access_state", "license", "licence", "rights",
    "notes", "note", "remarks", "ocr_notes", "source",
}
SINGLE_LINE_META_KEYS = {
    "record_id", "id", "uid", "key", "record_type", "type", "kind",
    "title", "name", "paper_title", "assignee", "applicant", "inventors", "authors",
    "ipc", "cpc", "publication_date", "date", "filing_date", "priority_date",
    "application_number", "publication_number", "pub_number", "number", "patent_number",
    "grant_number", "family_id", "legal_status", "status", "status_date", "status_source",
    "access_status", "license", "source",
}
_PDF_PATENT_RE = re.compile(
    r"\b(?:"
    r"US\s*(?:\d{1,2},\d{3},\d{3}\s*[A-Z]\d?|\d{4}/\d{7}\s*[A-Z]\d?|\d{2}/\d{3},\d{3})"
    r"|WO\s*\d{4}/\d{6}\s*[A-Z]\d?"
    r"|EP\s*\d{6,8}\s*[A-Z]\d?"
    r"|CN\s*\d{9,13}(?:\.\d|\.[Xx]|[A-Z]\d?)?"
    r"|JP\s*\d{4}-\d{6}\s*[A-Z]?"
    r"|KR\s*\d{4}-\d{7}\s*[A-Z]?"
    r")\b",
    re.IGNORECASE,
)


def _clean_pdf_text(text: str) -> str:
    if not text:
        return ""
    return "".join(ch for ch in text.replace("\x00", "") if ch in ("\n", "\r", "\t") or ord(ch) >= 32)


def _detect_pdf_metadata(block: str, cur: dict) -> None:
    """从非 Key:value 结构的真实专利/文献 PDF 页文本中保守抽取编号，绝不捏造缺失字段。"""
    if not cur.get("publication_number") and not cur.get("number"):
        m_pub = re.search(
            r"(?:\(10\)\s*Patent\s*No\.?|\(11\)\s*(?:Pub\.?\s*No\.?|Publication\s*(?:Number|No\.?))|"
            r"Patent\s*No\.?|Publication\s*Number)\s*[:：]?\s*([A-Z]{2}\s*[0-9A-Z,./\- ]{5,28})",
            block, re.IGNORECASE,
        )
        if m_pub:
            cand = m_pub.group(1).strip().splitlines()[0].strip()
            if looks_like_number(cand):
                cur["publication_number"] = cand
    if not cur.get("application_number"):
        m_app = re.search(
            r"(?:\(21\)\s*Appl\.?\s*No\.?|Appl\.?\s*No\.?|Application\s*(?:Number|No\.?))\s*[:：]?\s*"
            r"((?:US\s*)?\d{2}/\d{3},\d{3}|PCT/[A-Z]{2}\d{2,4}/\d{4,}|[A-Z]{2}\s*\d{6,}(?:\.\d)?)",
            block, re.IGNORECASE,
        )
        if m_app:
            cand = m_app.group(1).strip().splitlines()[0].strip()
            if looks_like_number(cand):
                cur["application_number"] = cand
    found_nums = []
    for m in _PDF_PATENT_RE.finditer(block):
        val = re.sub(r"\s+", " ", m.group(0)).strip()
        if val not in found_nums:
            found_nums.append(val)
    if found_nums:
        if not cur.get("publication_number") and not cur.get("number"):
            cur["publication_number"] = found_nums[0]
        existing_links = _list_vals(cur.get("links"))
        for num in found_nums:
            if num not in existing_links:
                existing_links.append(num)
        if existing_links:
            cur["links"] = existing_links


def _parse_text_records(text, source_meta, warnings, in_pdf=False):
    """支持 'Key: value' 区块记录，块间用 --- 或 === 分隔；PDF 模式避免未知冒号行吞并正文。"""
    out = []
    blocks = re.split(r"\n\s*(?:---+|===+)\s*\n", text)
    for bi, block in enumerate(blocks):
        if not block.strip():
            continue
        cur = {}
        last = None
        for line in block.splitlines():
            m = re.match(r"^\s*([A-Za-z_ ]+?)\s*[:：]\s*(.*)$", line)
            if m:
                key = m.group(1).strip().lower().replace(" ", "_")
                if key in KNOWN_TEXT_RECORD_KEYS:
                    cur[key] = m.group(2).strip()
                    last = None if key in SINGLE_LINE_META_KEYS else key
                    continue
            if last and line.strip():
                cur[last] = cur.get(last, "") + "\n" + line.strip()
            elif line.strip():
                last = None
                cur["text"] = (cur.get("text", "") + "\n" + line.strip()).strip()
        if in_pdf:
            _detect_pdf_metadata(block, cur)
        if cur and any(k in cur for k in ("title", "number", "publication_number", "record_id", "id", "text")):
            rec = normalize_record(cur, bi, source_meta)
            if rec:
                out.append(rec)
    return out


def _extract_pdf_pages(path: Path, raw_bytes: bytes):
    """按 PyMuPDF → pypdf → pdftotext 顺序提取页面文本。

    返回 (pages, parse_method, error)。pages 只含解析器实际提取的文本，
    绝不回退到 PDF 容器字节。加密/需密码 PDF 返回明确 error；解析成功但页面为空由调用方记为无文本层。
    """
    import shutil
    import subprocess

    errors = []
    attempted = False
    empty_fallback = None
    try:
        import fitz  # type: ignore
        attempted = True
        doc = None
        try:
            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            if getattr(doc, "needs_pass", False):
                if not doc.authenticate(""):
                    return [], "pymupdf", "pdf_encrypted"
            pages = [{"page": i + 1, "text": _clean_pdf_text(doc.load_page(i).get_text("text") or "")}
                     for i in range(len(doc))]
            if any(p["text"].strip() for p in pages):
                return pages, "pymupdf", ""
            empty_fallback = (pages, "pymupdf")
        finally:
            if doc is not None:
                doc.close()
    except Exception as exc:  # noqa: BLE001
        errors.append("pymupdf: %s" % str(exc)[:120])

    try:
        from pypdf import PdfReader  # type: ignore
        attempted = True
        reader = PdfReader(io.BytesIO(raw_bytes))
        if getattr(reader, "is_encrypted", False):
            try:
                ok = reader.decrypt("")
                if not ok:
                    return [], "pypdf", "pdf_encrypted"
            except Exception:  # noqa: BLE001
                return [], "pypdf", "pdf_encrypted"
        pages = [{"page": i + 1, "text": _clean_pdf_text(page.extract_text() or "")}
                 for i, page in enumerate(reader.pages)]
        if any(p["text"].strip() for p in pages) or empty_fallback is None:
            return pages, "pypdf", ""
    except Exception as exc:  # noqa: BLE001
        errors.append("pypdf: %s" % str(exc)[:120])

    exe = shutil.which("pdftotext")
    if exe:
        attempted = True
        try:
            proc = subprocess.run([exe, "-layout", str(path), "-"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
            if proc.returncode == 0:
                text = _clean_pdf_text(decode_bytes(proc.stdout))
                if text.endswith("\f"):
                    text = text[:-1]
                pages = [{"page": i + 1, "text": part}
                         for i, part in enumerate(text.split("\f"))]
                if any(p["text"].strip() for p in pages) or empty_fallback is None:
                    return pages, "pdftotext", ""
            else:
                stderr_txt = decode_bytes(proc.stderr).strip()
                if "password" in stderr_txt.lower() or "encrypted" in stderr_txt.lower():
                    return [], "pdftotext", "pdf_encrypted"
                errors.append("pdftotext: rc=%d %s" % (proc.returncode, stderr_txt[:120]))
        except Exception as exc:  # noqa: BLE001
            errors.append("pdftotext: %s" % str(exc)[:120])
    if empty_fallback is not None:
        return empty_fallback[0], empty_fallback[1], ""
    if not attempted:
        return [], "", "pdf_parser_unavailable"
    return [], "", "pdf_parse_error: " + "; ".join(errors)[:240]


def _pdf_page_records(pages, material_id, warnings):
    """把提取的页文本转为记录，并保留页内原文偏移；不读取 PDF 原始字节。"""
    records = []
    blank_pages = []
    for item in pages:
        page_no = int(item["page"])
        text = str(item.get("text") or "")
        if not text.strip():
            blank_pages.append(page_no)
            continue
        separators = list(re.finditer(r"\n\s*(?:---+|===+)\s*\n", text))
        spans = []
        start = 0
        for sep in separators:
            spans.append((start, sep.start()))
            start = sep.end()
        spans.append((start, len(text)))
        for start, end in spans:
            block = text[start:end]
            if not block.strip():
                continue
            parsed = _parse_text_records(block, "%s#page=%d" % (material_id, page_no), warnings, in_pdf=True)
            for rec_no, rec in enumerate(parsed, 1):
                rec["record_id"] = "%s:p%d:r%d" % (material_id, page_no, rec_no)
                rec["text"] = block
                location = {"material_id": material_id, "page": page_no,
                            "char_start": start, "char_end": end}
                rec["source_location"] = location
                rec["source"] = json.dumps(location, ensure_ascii=False)
                records.append(rec)
    return records, blank_pages


def _resolve_path(p, base: Path):
    p = Path(p)
    if p.is_absolute():
        return p
    cand = base / p
    return cand


def load_corpus(case, input_dir: Path, warnings, gaps, sources):
    records = []
    seen_ids = set()
    # 1) 内联语料
    for k in RECORD_LIST_KEYS:
        if isinstance(case.get(k), (list, dict)):
            recs = _parse_records_payload(case[k], "case.json:%s" % k, warnings)
            for r in recs:
                if r["record_id"] in seen_ids:
                    basis = r["record_id"]
                    n = 2
                    while "%s_%d" % (basis, n) in seen_ids:
                        n += 1
                    r["record_id"] = "%s_%d" % (basis, n)
                    warnings.append("duplicate_record_id_renamed: %s -> %s" % (basis, r["record_id"]))
                seen_ids.add(r["record_id"])
                records.append(r)
            sources.append({"source_id": "case:%s" % k, "kind": "inline", "records": len(recs), "access_status": "ok"})
    # 2) 材料文件
    files = []
    for k in ("corpus_files", "record_files", "data_files", "materials", "files", "sources"):
        v = case.get(k)
        if v is None:
            continue
        if isinstance(v, str):
            files.append(v)
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    files.append(item)
                elif isinstance(item, dict):
                    f = _first(item, ("path", "file", "name", "filename", "material_id", "id"))
                    if isinstance(f, str) and ("." in f or "/" in f or "\\" in f):
                        files.append(f)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                if isinstance(vv, str) and ("." in vv or "/" in vv):
                    files.append(vv)
    base = input_dir
    mb = case.get("material_base") or case.get("corpus_base")
    if isinstance(mb, str) and mb:
        mbp = _resolve_path(mb, input_dir)
        if mbp.is_dir():
            base = mbp
    for rel in files:
        if not isinstance(rel, str) or not rel.strip():
            continue
        p = _resolve_path(rel, base)
        sid = rel
        meta = {"material_id": sid, "path": str(p), "kind": "unknown", "records": 0,
                "access_status": "ok", "error": "", "parse_method": ""}
        if not p.exists():
            gaps.append({"kind": "material_missing", "path": rel, "detail": "材料文件不存在，未加载（未补造内容）"})
            meta.update({"kind": "missing", "access_status": "missing"})
            sources.append(meta)
            continue
        suffix = p.suffix.lower()
        try:
            raw_bytes = p.read_bytes()
            # PDF 只能交给真实 PDF 解析器；其它文本材料才进行字符解码。
            data = "" if suffix == ".pdf" else decode_bytes(raw_bytes)
        except Exception as exc:  # noqa: BLE001
            gaps.append({"kind": "material_unreadable", "path": rel, "detail": "读取失败：%s" % str(exc)[:120]})
            meta.update({"kind": "unreadable", "access_status": "ok", "error": "unreadable"})
            sources.append(meta)
            continue
        recs = []
        if suffix == ".json":
            try:
                payload = json.loads(data)
                recs = _parse_records_payload(payload, rel, warnings)
                meta["parse_method"] = "json"
            except Exception as exc:  # noqa: BLE001
                gaps.append({"kind": "material_parse_error", "path": rel, "detail": "JSON 解析失败：%s" % str(exc)[:120]})
                meta.update({"error": "json_parse_error", "access_status": "ok"})
        elif suffix in (".jsonl", ".ndjson"):
            for ln, line in enumerate(data.splitlines()):
                if not line.strip():
                    continue
                try:
                    recs.extend(_parse_records_payload(json.loads(line), "%s:%d" % (rel, ln + 1), warnings))
                except Exception as exc:  # noqa: BLE001
                    gaps.append({"kind": "material_parse_error", "path": "%s:%d" % (rel, ln + 1),
                                 "detail": "JSONL 行解析失败：%s" % str(exc)[:100]})
            meta["parse_method"] = "jsonl"
        elif suffix in (".csv", ".tsv"):
            recs = _parse_csv(data, rel, warnings, delim=("," if suffix == ".csv" else "\t"))
            meta["parse_method"] = suffix[1:]
        elif suffix in (".txt", ".md"):
            recs = _parse_text_records(data, rel, warnings)
            meta["parse_method"] = "text"
        elif suffix == ".pdf":
            pages, method, error = _extract_pdf_pages(p, raw_bytes)
            meta["parse_method"] = method or "unavailable"
            meta["pages"] = len(pages)
            if error:
                if error == "pdf_parser_unavailable":
                    gap_kind = "pdf_parser_unavailable"
                elif error == "pdf_encrypted":
                    gap_kind = "pdf_encrypted"
                else:
                    gap_kind = "pdf_parse_error"
                gaps.append({"kind": gap_kind, "path": rel, "material_id": sid,
                             "detail": "PDF 未提取到文本：%s；未把容器字节当作记录" % error})
                meta.update({"access_status": "unreadable", "error": gap_kind})
            else:
                recs, blank_pages = _pdf_page_records(pages, sid, warnings)
                meta["text_pages"] = len(pages) - len(blank_pages)
                if not recs:
                    gaps.append({"kind": "pdf_no_text_layer", "path": rel, "material_id": sid,
                                 "detail": "PDF 页面无可提取文本（可能为扫描件）；未生成记录，需 OCR 后重试"})
                    meta.update({"access_status": "unreadable", "error": "pdf_no_text_layer"})
                elif blank_pages:
                    gaps.append({"kind": "pdf_pages_without_text", "path": rel, "material_id": sid,
                                 "pages": blank_pages,
                                 "detail": "部分 PDF 页面无可提取文本；仅检索其余真实文本页，缺失页需 OCR"})
                    meta["error"] = "partial_text_layer"
        else:
            recs = _parse_records_payload(data, rel, warnings) if data.lstrip().startswith(("{", "[")) else _parse_text_records(data, rel, warnings)
            meta["parse_method"] = "generic"
        meta["kind"] = "pdf" if suffix == ".pdf" else "corpus"
        meta["records"] = len(recs)
        meta["sha256"] = _sha256(raw_bytes)
        sources.append(meta)
        for r in recs:
            if r["record_id"] in seen_ids:
                old = r["record_id"]
                n = 2
                while "%s_%d" % (old, n) in seen_ids:
                    n += 1
                r["record_id"] = "%s_%d" % (old, n)
                warnings.append("duplicate_record_id_renamed: %s -> %s" % (old, r["record_id"]))
            seen_ids.add(r["record_id"])
            records.append(r)
    return records


def _sha256(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# 族归并
# ---------------------------------------------------------------------------
def build_families(records):
    """返回 (families, rec_to_family)。依据优先级: 显式 family_id > 共享申请号 > 共享优先权号 > 单条。"""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    keys_by_rec = {}
    for r in records:
        rid = r["record_id"]
        find(rid)
        keys = {}
        fam = r.get("family_id", "").strip()
        if fam:
            keys["family_id"] = "famid:" + fam.lower()
        app = normalize_patent_number(r.get("application_number", ""))
        if app["normalized"]:
            keys["application"] = "app:" + app["normalized"]
        for pi, pn in enumerate(r.get("priority_numbers", [])):
            pn_norm = normalize_patent_number(pn)
            if pn_norm["normalized"]:
                keys["priority_%d" % pi] = "prio:" + pn_norm["normalized"]
        keys_by_rec[rid] = keys
    # 先按显式 family_id 并组
    by_key = {}
    for rid, keys in keys_by_rec.items():
        for basis, key in keys.items():
            if key in by_key:
                union(rid, by_key[key])
            else:
                by_key[key] = rid
    groups = {}
    for r in records:
        root = find(r["record_id"])
        groups.setdefault(root, []).append(r)
    families = []
    rec_to_family = {}
    for fi, (_, members) in enumerate(sorted(groups.items(), key=lambda kv: kv[1][0]["record_id"])):
        bases = set()
        fam_ids = {m["family_id"] for m in members if m.get("family_id")}
        apps = {normalize_patent_number(m.get("application_number", ""))["normalized"] for m in members}
        apps.discard("")
        prios = set()
        for m in members:
            for pn in m.get("priority_numbers", []):
                pn_norm = normalize_patent_number(pn)["normalized"]
                if pn_norm:
                    prios.add(pn_norm)
        if fam_ids and len(members) > 1:
            bases.add("explicit_family_id")
        if apps and len(apps) == 1 and len(members) > 1 and any(len(m.get("application_number", "")) for m in members):
            # 同申请号：仅当确有多条记录共用时计
            cnt = sum(1 for m in members if normalize_patent_number(m.get("application_number", ""))["normalized"] in apps)
            if cnt > 1:
                bases.add("shared_application_number")
        if prios and len(members) > 1 and any(m.get("priority_numbers") for m in members):
            bases.add("shared_priority_number")
        if not bases:
            bases.add("single_record" if len(members) == 1 else "grouped_without_explicit_key")
        nums = []
        for m in members:
            for cand in [m.get("publication_number", ""), m.get("application_number", "")] + m.get("priority_numbers", []) + m.get("link", []):
                nn = normalize_patent_number(cand)
                if nn["normalized"]:
                    nums.append(nn["normalized"])
        primary = _pick_primary(members)
        fam = {
            "family_id": "F%d" % (fi + 1),
            "basis": sorted(bases),
            "members": [m["record_id"] for m in members],
            "numbers": sorted(set(nums)),
            "primary_record_id": primary["record_id"],
            "primary_number": primary.get("publication_number", ""),
            "scope_note": "observed links only; not a complete patent family or claim-scope equivalence",
        }
        if fam_ids:
            fam["declared_family_id"] = sorted(fam_ids)
        families.append(fam)
        for m in members:
            rec_to_family[m["record_id"]] = fam["family_id"]
    return families, rec_to_family


def _pick_primary(members):
    def key(m):
        return (KIND_RANK.get(m.get("record_type", ""), 1), m.get("publication_date", ""), m["record_id"])
    return sorted(members, key=key, reverse=True)[0]


# ---------------------------------------------------------------------------
# 检索
# ---------------------------------------------------------------------------
def tokenize_query(q: str):
    text = unicodedata.normalize("NFKC", q or "")
    tokens = []
    # 先抽取完整 IPC/CPC 分类号，避免被按空格/斜杠拆碎
    class_codes = extract_classification_codes(text)
    masked = text
    for cc in class_codes:
        if "/" in cc["compact"]:
            tok = cc["compact"].lower()
            if tok not in tokens:
                tokens.append(tok)
            masked = re.sub(re.escape(cc["raw"]), " ", masked, flags=re.IGNORECASE)
        sub = cc["subclass"].lower()
        if sub not in tokens:
            tokens.append(sub)
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{1,}", masked):
        wl = w.lower().strip("-_")
        if wl in ("ipc", "cpc") and class_codes:
            continue
        if wl and wl not in STOPWORDS and wl not in tokens:
            tokens.append(wl)
    for run in re.findall(r"[\u4e00-\u9fff]+", masked):
        if len(run) >= 2:
            for i in range(len(run) - 1):
                bg = run[i:i + 2]
                if bg not in tokens:
                    tokens.append(bg)
        elif run and run not in tokens:
            tokens.append(run)
    return tokens


def record_field_texts(rec):
    return {
        "title": rec.get("title", ""),
        "abstract": rec.get("abstract", ""),
        "claims": rec.get("claims", ""),
        "text": rec.get("text", ""),
        "ipc": rec.get("ipc", ""),
        "cpc": rec.get("cpc", ""),
        "assignee": rec.get("assignee", ""),
        "inventors": rec.get("inventors", ""),
        "keywords": rec.get("keywords", ""),
    }


def _quote(text: str, pos: int, term: str, width: int = 150) -> str:
    if not text:
        return ""
    start = max(0, pos - width // 2)
    end = min(len(text), start + width)
    start = max(0, end - width)
    q = text[start:end]
    if term and term not in q:
        q = text[max(0, pos - 20):pos + len(term) + 30]
    return q.strip()


def _find_flexible_match(text: str, needle: str):
    """在原文中定位带可选空白/换行差异的片段，返回 (start, verbatim_slice) 或 (-1, '')。"""
    if not text or not needle:
        return -1, ""
    pos = text.lower().find(needle.lower())
    if pos >= 0:
        return pos, text[pos:pos + len(needle)]
    parts = [re.escape(p) for p in re.split(r"\s+", needle.strip()) if p]
    if not parts:
        return -1, ""
    pat = r"\s*".join(parts) if looks_like_classification(needle) else r"\s+".join(parts)
    m = re.search(pat, text, re.IGNORECASE)
    if m:
        return m.start(), text[m.start():m.end()]
    return -1, ""


def search_records(records, query, filters, top_k, query_id):
    q_norm = normalize_patent_number(query)
    is_num = looks_like_number(query)
    hits = []
    gaps = []
    if is_num:
        qt = set(q_norm["variants"])
        for r in records:
            cand_fields = [r.get("publication_number", ""), r.get("application_number", "")] + r.get("priority_numbers", []) + r.get("link", [])
            matched = []
            for cf in cand_fields:
                if not cf:
                    continue
                nn = normalize_patent_number(cf)
                if set(nn["variants"]) & qt:
                    matched.append(cf)
            if matched:
                evidence = []
                if r.get("source_location"):
                    page_text = r.get("text", "")
                    for number in matched:
                        pos, verbatim = _find_flexible_match(page_text, number)
                        if pos >= 0:
                            evidence.append({"field": "text", "quote": verbatim,
                                             "term": number, "char_start": pos})
                hits.append(_hit(r, 1.0, ["number:" + m for m in matched], "number", 0, evidence))
    else:
        tokens = tokenize_query(query)
        if not tokens:
            gaps.append({"kind": "no_query_terms", "query_id": query_id, "query": query,
                         "detail": "查询未解析出可检索词项"})
        for r in records:
            fields = record_field_texts(r)
            score = 0.0
            matched = []
            ev = []
            for fname, text in fields.items():
                if not text:
                    continue
                low = text.lower()
                compact_low = re.sub(r"\s+", "", low) if fname in ("ipc", "cpc", "text") else ""
                w = FIELD_WEIGHTS.get(fname, 1.0)
                for t in tokens:
                    is_cls = looks_like_classification(t)
                    if is_cls and compact_low:
                        t_compact = re.sub(r"\s+", "", t).lower()
                        cnt = compact_low.count(t_compact)
                    else:
                        cnt = low.count(t)
                    if cnt:
                        boost = 1.5 if (is_cls and fname in ("ipc", "cpc") and "/" in t) else 1.0
                        score += w * boost * (1.0 + min(cnt, 5) * 0.1)
                        if t not in matched:
                            matched.append(t)
                        if len(ev) < 6 and fname in ("title", "abstract", "claims", "text", "assignee", "ipc", "cpc", "keywords"):
                            if is_cls:
                                p, verbatim = _find_flexible_match(text, t)
                                quote = _quote(text, p, verbatim) if p >= 0 else ""
                            else:
                                p = low.find(t)
                                quote = _quote(text, p, t) if p >= 0 else ""
                            if p >= 0 and quote:
                                ev.append({"field": fname, "quote": quote, "term": t, "char_start": p})
            if score > 0:
                hits.append(_hit(r, score, matched, "topic", 0, ev))
    # filters apply to both number and topic searches
    hits = [h for h in hits if _pass_filters(h["_rec"], filters)]
    hits.sort(key=lambda h: (-round(h["score"], 6), _negdate(h["_rec"].get("publication_date", "")), h["record_id"]))
    if not hits:
        detail = ("在给定语料中未找到匹配号码或关联记录，或记录未通过过滤条件（不补造）"
                  if is_num else
                  "在给定语料中未发现与查询词项匹配且通过过滤条件的记录（不补造）")
        gaps.append({"kind": "no_hit", "query_id": query_id, "query": query, "detail": detail})
    out_hits = []
    for h in hits[:top_k] if top_k else hits:
        hh = {k: v for k, v in h.items() if k != "_rec"}
        out_hits.append(hh)
    result = {
        "query_id": query_id,
        "query": query,
        "query_type": "number" if is_num else "topic",
        "terms": [] if is_num else tokenize_query(query),
        "normalized_number": q_norm["normalized"] if is_num else "",
        "filters": filters,
        "hits": out_hits,
        "count": len(out_hits),
        "scope_note": "hits limited to the provided corpus; no live database coverage",
    }
    return result, gaps


def _negdate(d: str):
    # 用于降序：日期字符串取反不可能，改用补串
    return "".join(chr(0x10FFFF - ord(c)) for c in d) if d else ""


def _hit(rec, score, matched, mode, char_start, evidence=None):
    hit = {
        "record_id": rec["record_id"],
        "record_type": rec.get("record_type", ""),
        "publication_number": rec.get("publication_number", ""),
        "normalized_number": normalize_patent_number(rec.get("publication_number", ""))["normalized"],
        "application_number": rec.get("application_number", ""),
        "title": rec.get("title", ""),
        "assignee": rec.get("assignee", ""),
        "publication_date": rec.get("publication_date", ""),
        "source": rec.get("source", ""),
        "legal_status": rec.get("legal_status", ""),
        "match_mode": mode,
        "score": round(float(score), 6),
        "matched_terms": matched,
        "evidence": evidence or [],
        "_rec": rec,
    }
    location = rec.get("source_location")
    if isinstance(location, dict):
        hit["source_location"] = dict(location)
        page_text = rec.get("text", "")
        block_start = int(location.get("char_start", 0) or 0)
        for ev in hit["evidence"]:
            quote = ev.get("quote", "")
            pos = page_text.find(quote) if quote else -1
            if pos < 0 and ev.get("term"):
                tpos, verbatim = _find_flexible_match(page_text, ev["term"])
                if tpos >= 0:
                    ev["quote"] = _quote(page_text, tpos, verbatim)
                    pos = page_text.find(ev["quote"])
            if pos >= 0:
                # rec.text 是当前记录块；对外 source_location 统一使用页内偏移。
                ev["source_location"] = {
                    "material_id": location.get("material_id", ""),
                    "page": location.get("page"),
                    "char_start": block_start + pos,
                    "char_end": block_start + pos + len(ev["quote"]),
                }
    return hit


def _pass_filters(rec, filters):
    if not isinstance(filters, dict) or not filters:
        return True
    kinds = filters.get("kind") or filters.get("types") or filters.get("record_type")
    if kinds:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        kinds = {str(k).lower() for k in kinds}
        rt = rec.get("record_type", "").lower()
        if not any(rt == k or (k == "article" and rt in ("paper", "journal-article", "review")) for k in kinds):
            return False
    assignees = filters.get("assignee") or filters.get("applicant")
    if assignees:
        assignees = [assignees] if isinstance(assignees, str) else assignees
        if not any(str(a).lower() in rec.get("assignee", "").lower() for a in assignees if str(a).strip()):
            return False
    ipc_prefix = filters.get("ipc_prefix") or filters.get("cpc_prefix")
    if ipc_prefix:
        prefixes = [ipc_prefix] if isinstance(ipc_prefix, str) else ipc_prefix
        hay = (rec.get("ipc", "") + " " + rec.get("cpc", "")).upper()
        hay_compact = re.sub(r"\s+", "", hay)
        if not any(str(p).upper() in hay or re.sub(r"\s+", "", str(p).upper()) in hay_compact
                   for p in prefixes if str(p).strip()):
            return False
    dfrom = _date_str(filters.get("date_from") or filters.get("from"))
    dto = _date_str(filters.get("date_to") or filters.get("to"))
    pd = rec.get("publication_date", "")
    if dfrom and (not pd or pd < dfrom):
        return False
    if dto and (not pd or pd[:len(dto)] > dto):
        return False
    must = filters.get("must_include") or filters.get("must_terms")
    if must:
        must = [must] if isinstance(must, str) else must
        hay = " ".join(record_field_texts(rec).values()).lower()
        if not all(str(t).lower() in hay for t in must):
            return False
    excl = filters.get("must_exclude") or filters.get("exclude_terms")
    if excl:
        excl = [excl] if isinstance(excl, str) else excl
        hay = " ".join(record_field_texts(rec).values()).lower()
        if any(str(t).lower() in hay for t in excl):
            return False
    lstatus = filters.get("legal_status")
    if lstatus:
        lstatus = [lstatus] if isinstance(lstatus, str) else lstatus
        if rec.get("legal_status", "").lower() not in {str(s).lower() for s in lstatus}:
            return False
    return True


def legal_status_checks(records, rec_to_family, uncertainties, gaps):
    checks = []
    by_fam = {}
    for r in records:
        if r.get("record_type", "") not in PATENT_RECORD_TYPES:
            continue
        ls = r.get("legal_status", "").strip()
        fam = rec_to_family.get(r["record_id"], "")
        by_fam.setdefault(fam, []).append(r)
        if ls.lower() in UNKNOWN_LEGAL:
            gaps.append({"kind": "legal_status_unknown", "record_id": r["record_id"],
                         "detail": "该记录未提供法律状态（不能从公开事实推断）"})
            continue
        checks.append({
            "record_id": r["record_id"],
            "publication_number": r.get("publication_number", ""),
            "legal_status": ls,
            "status_date": r.get("status_date", ""),
            "status_source": r.get("status_source", ""),
            "basis": "record_reported",
            "verified_now": False,
        })
        if not r.get("status_source", "").strip():
            uncertainties.append({"kind": "legal_status_source_missing", "record_id": r["record_id"],
                                  "detail": "记录给出法律状态但未给出来源；仅按记录值转述，未独立核验"})
        if not r.get("status_date", "").strip():
            uncertainties.append({"kind": "legal_status_date_missing", "record_id": r["record_id"],
                                  "detail": "记录给出法律状态但未给出状态日期"})
    for fam, recs in by_fam.items():
        vals = {(x.get("legal_status", "").strip().lower(), x.get("status_date", "")) for x in recs
                if x.get("legal_status", "").strip().lower() not in UNKNOWN_LEGAL}
        statuses = {v[0] for v in vals}
        if len(statuses) > 1:
            uncertainties.append({"kind": "legal_status_conflict", "family_id": fam,
                                  "detail": "同一族内记录的法律状态不一致：%s；保留并列，不合并为单一结论" %
                                            "；".join("%s@%s" % (v[0], v[1] or "n/a") for v in sorted(vals))})
    return checks


_CLAIM_HEAD_RE = re.compile(r"(?:^|\n)\s*(?:Claim\s+)?(\d{1,3})\s*[.、:：\)]\s*", re.IGNORECASE)
_DEP_EN_RE = re.compile(r"\b(?:of|according\s+to|as\s+claimed\s+in|in)\s+claims?\s+(\d+(?:\s*(?:,|or|and|to|-)\s*\d+)*)", re.IGNORECASE)
_DEP_ZH_RE = re.compile(r"根据权利要求\s*(\d+(?:\s*[、,，或和至\-]\s*\d+)*)")
_CLAIMS_SEC_RE = re.compile(r"(?:^|\n)\s*(?:What\s+is\s+claimed\s+is|We\s+claim|I\s+claim|Claims?|权利要求书?)\s*[:：]?\s*\n", re.IGNORECASE)
_ELEM_SPLIT_RE = re.compile(r"\s*(?:;|；|\bwherein\b|\bcomprising\b|\bcharacterized\s+in\s+that\b|其特征在于|包括)\s*", re.IGNORECASE)


def parse_claims(rec):
    """从记录的 claims 字段或正文显式 Claims 段解析独立/从属权利要求与技术特征要素。"""
    source_field = "claims"
    raw = rec.get("claims", "")
    if not raw and rec.get("text"):
        m_sec = _CLAIMS_SEC_RE.search(rec["text"])
        if m_sec:
            raw = rec["text"][m_sec.end():]
            source_field = "text"
    if not raw or not raw.strip():
        return []
    matches = list(_CLAIM_HEAD_RE.finditer(raw))
    chunks = []
    if matches:
        for i, m in enumerate(matches):
            cnum = m.group(1)
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
            body = raw[start:end].strip()
            if body:
                chunks.append((cnum, body))
    else:
        chunks.append(("1", raw.strip()))
    parsed = []
    for cnum, body in chunks:
        deps = []
        for dm in list(_DEP_EN_RE.finditer(body)) + list(_DEP_ZH_RE.finditer(body)):
            for d in re.findall(r"\d+", dm.group(1)):
                if d not in deps:
                    deps.append(d)
        ctype = "dependent" if deps else ("independent" if matches else "unknown")
        elems = [p.strip(" ,.;，。；") for p in _ELEM_SPLIT_RE.split(body) if p and p.strip(" ,.;，。；")]
        if not elems:
            elems = [body]
        parsed.append({
            "claim_number": str(cnum),
            "claim_type": ctype,
            "depends_on": deps,
            "source_field": source_field,
            "text": body,
            "elements": elems,
        })
    return parsed


def build_claim_mappings(records_by_id, candidates, rec_to_family):
    """生成基于来源文本的权利要求要素对照，不作侵权或自由实施结论。"""
    mappings = []
    for cand in candidates:
        rid = cand["record_id"]
        rec = records_by_id.get(rid)
        if not rec:
            continue
        parsed = parse_claims(rec)
        if not parsed:
            continue
        topic_terms = [t for t in cand.get("matched_terms", []) if not str(t).startswith("number:")]
        for cl in parsed:
            elem_alignments = []
            claim_matched = []
            for idx, elem in enumerate(cl["elements"], 1):
                low_el = elem.lower()
                hits = [t for t in topic_terms if t.lower() in low_el]
                if hits:
                    for t in hits:
                        if t not in claim_matched:
                            claim_matched.append(t)
                    elem_alignments.append({
                        "element_index": idx,
                        "element_text": elem,
                        "matched_terms": hits,
                        "quote": elem[:240],
                    })
            if elem_alignments or (not topic_terms and cl["claim_type"] == "independent"):
                entry = {
                    "record_id": rid,
                    "publication_number": rec.get("publication_number", ""),
                    "family_id": rec_to_family.get(rid, ""),
                    "claim_number": cl["claim_number"],
                    "claim_type": cl["claim_type"],
                    "depends_on": cl["depends_on"],
                    "source_field": cl["source_field"],
                    "matched_terms": claim_matched,
                    "element_alignments": elem_alignments,
                    "scope_note": "textual alignment to source-reported claim version only; not an infringement, validity, or FTO conclusion",
                }
                if isinstance(rec.get("source_location"), dict):
                    entry["source_location"] = dict(rec["source_location"])
                mappings.append(entry)
    return mappings


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def load_case(case_path: Path, input_dir: Path | None):
    warnings, errors, gaps, sources = [], [], [], []
    case = None
    try:
        case = read_json(case_path)
    except FileNotFoundError:
        errors.append("case_not_found: %s" % case_path)
    except Exception as exc:  # noqa: BLE001
        errors.append("case_invalid_json: %s" % str(exc)[:160])
    if case is not None and not isinstance(case, dict):
        errors.append("case_root_not_object: %s" % type(case).__name__)
        case = None
    if input_dir is None:
        input_dir = case_path.parent
    if case is None:
        return {"case": None, "case_id": "", "output_contract": [], "task_text": "",
                "records": [], "warnings": warnings, "errors": errors, "gaps": gaps,
                "sources": sources, "input_dir": input_dir}
    case_id = str(case.get("case_id") or case.get("caseId") or case.get("id") or "").strip()
    if not case_id:
        warnings.append("case_id_missing_in_input")
    task_parts = []
    for k in ("task", "task_text", "instruction", "prompt", "question"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            task_parts.append(v)
    task_md = input_dir / "task.md"
    task_text = "\n\n".join(task_parts)
    if task_md.exists():
        try:
            task_text = (task_text + "\n\n" + task_md.read_text(encoding="utf-8-sig")).strip()
        except Exception as exc:  # noqa: BLE001
            warnings.append("task_md_unreadable: %s" % str(exc)[:80])
    contract_raw = None
    for k in CONTRACT_KEYS:
        if case.get(k) is not None:
            contract_raw = case.get(k)
            break
    contract, contract_note = normalize_contract(contract_raw)
    if contract_note:
        warnings.append(contract_note)
    records = load_corpus(case, input_dir, warnings, gaps, sources)
    if not records:
        gaps.append({"kind": "no_corpus_records", "detail": "输入未提供可解析的专利/文献记录（titles/abstracts 等）"})
    # 来源访问限制：不进入候选
    blocked = [r for r in records if r.get("access_status", "ok") in BLOCKED_ACCESS]
    usable = [r for r in records if r.get("access_status", "ok") not in BLOCKED_ACCESS]
    for r in blocked:
        gaps.append({"kind": "source_access_limited", "record_id": r["record_id"],
                     "access_status": r.get("access_status"), "source": r.get("source", ""),
                     "detail": "来源访问受限/认证失败，未纳入候选，也未补造内容"})
    return {"case": case, "case_id": case_id, "output_contract": contract, "task_text": task_text,
            "records": usable, "blocked_records": blocked, "warnings": warnings, "errors": errors,
            "gaps": gaps, "sources": sources, "input_dir": input_dir, "contract_note": contract_note}


def _collect_queries(case):
    queries = []
    if not isinstance(case, dict):
        return queries
    def add(q):
        if isinstance(q, str) and q.strip() and q.strip() not in queries:
            queries.append(q.strip())
        elif isinstance(q, dict):
            t = q.get("query") or q.get("q") or q.get("text") or q.get("term") or q.get("number")
            if isinstance(t, str) and t.strip() and t.strip() not in queries:
                queries.append(t.strip())
    for k in ("queries", "query", "q", "patent_number", "patent_numbers", "numbers", "number",
              "topic", "topics", "keywords", "search_terms", "targets"):
        v = case.get(k)
        if isinstance(v, str):
            for x in re.split(r"[;；\n]+", v):
                add(x)
        elif isinstance(v, list):
            for x in v:
                add(x)
        elif isinstance(v, dict):
            for x in v.values():
                add(x)
    return queries


def run_search(loaded, top_k=0, filters_override=None):
    case = loaded["case"]
    records = loaded["records"]
    warnings = list(loaded["warnings"])
    gaps = list(loaded["gaps"])
    uncertainties = []
    change_records = []
    rec_notes = []
    if not case:
        return _build_result(loaded, [], [], [], [], list(loaded["gaps"]), loaded["warnings"],
                             [{"step": "load_case", "action": "failed", "detail": "; ".join(loaded["errors"])}],
                             "input_error", [], {})
    families, rec_to_family = build_families(records)
    queries = _collect_queries(case)
    if not queries:
        warnings.append("query_missing_in_case")
    filters = {}
    for k in ("filters", "filter", "constraints", "search_filters"):
        if isinstance(case.get(k), dict):
            filters = dict(case[k])
            break
    if isinstance(filters_override, dict):
        filters = {**filters, **filters_override}
    if top_k <= 0:
        for k in ("top_k", "max_results", "limit", "max_hits"):
            try:
                if case.get(k) and int(case[k]) > 0:
                    top_k = int(case[k])
                    break
            except Exception:  # noqa: BLE001
                pass
    query_results = []
    for qi, q in enumerate(queries, 1):
        qr, qgaps = search_records(records, q, filters, top_k, "Q%d" % qi)
        query_results.append(qr)
        gaps.extend(qgaps)
    checks = legal_status_checks(records, rec_to_family, uncertainties, gaps)
    # 缺失日期记录
    undated = [r["record_id"] for r in records if r.get("record_type") in PATENT_RECORD_TYPES and not r.get("publication_date")]
    if undated:
        uncertainties.append({"kind": "missing_publication_date", "record_ids": sorted(undated)[:50],
                              "detail": "部分专利记录缺少公开日期，排序/日期过滤时按空值处理"})
    # 静态范围限制
    if any(r.get("record_type") in PATENT_RECORD_TYPES for r in records):
        uncertainties.append({"kind": "current_official_legal_status_unknown",
                              "detail": "记录中的法律状态仅为语料所载 observed 值；当前官方法律状态未知，未联网核验"})
    uncertainties.append({"kind": "observed_links_not_exhaustive",
                          "detail": "family/links 仅基于已提供记录；不是完整专利族、权利要求范围或法律效力等价"})
    if any(("WO" in r.get("publication_number", "").upper()) and ("ocr" in (r.get("notes", "") + r.get("text", "")).lower()) for r in records):
        uncertainties.append({"kind": "wo_merged_ocr_boundary",
                              "detail": "WO 记录可能是合并 OCR 文本；字符/段落边界不自洽风险保留"})
    # 状态
    status = "answered"
    if not records:
        status = "insufficient_evidence"
    if len(loaded["records"]) == 0 and loaded.get("blocked_records"):
        status = "insufficient_evidence"
    partial_triggers = []
    if warnings and any(w.startswith("output_contract_not_found") or w.startswith("output_contract_given_as_text")
                        or w.startswith("output_contract_string_not_json") for w in warnings):
        partial_triggers.append("output_contract_unstructured")
    if not queries:
        partial_triggers.append("missing_queries")
    if any(g["kind"] in ("no_hit", "no_query_terms", "material_missing", "material_unreadable",
                         "material_parse_error", "pdf_parser_unavailable", "pdf_parse_error",
                         "pdf_encrypted", "pdf_no_text_layer", "pdf_pages_without_text",
                         "source_access_limited", "legal_status_unknown") for g in gaps):
        partial_triggers.append("gaps_present")
    if any(u["kind"] == "legal_status_conflict" for u in uncertainties):
        partial_triggers.append("legal_status_conflict")
    if undated:
        partial_triggers.append("missing_publication_date")
    if partial_triggers and status == "answered":
        status = "partial"
    change_records.append({"step": "load_case", "action": "loaded", "detail":
                           "records=%d usable=%d blocked=%d queries=%d" % (
                               len(records) + len(loaded.get("blocked_records", []) or []), len(records),
                               len(loaded.get("blocked_records", []) or []), len(queries)), "time": now_utc()})
    change_records.append({"step": "normalize", "action": "done", "detail":
                           "normalized publication/application numbers; families=%d" % len(families), "time": now_utc()})
    change_records.append({"step": "search", "action": "done", "detail":
                           "query_results=%d gaps=%d" % (len(query_results), len(gaps)), "time": now_utc()})
    change_records.append({"step": "legal_status", "action": "checked", "detail":
                           "checks=%d uncertainties=%d (observed only)" % (len(checks), len(uncertainties)), "time": now_utc()})
    return _build_result(loaded, query_results, families, rec_to_family, checks, gaps, warnings,
                         change_records, status, uncertainties, rec_notes)


KNOWN_FIELD_MAP = {
    "answer": "result", "main_result": "result", "results": "candidates", "hits": "candidates",
    "candidate_set": "candidates", "candidate_literature": "candidates", "evidence": "result",
    "source": "sources", "source_list": "sources", "uncertainty": "uncertainties",
    "change_record": "change_records", "family": "families", "patent_families": "families",
    "legal_status": "legal_status_checks", "query_results": "queries", "queries": "queries",
    "claim_mapping": "claim_mappings", "claim_mappings": "claim_mappings", "claim_elements": "claim_mappings",
    "gaps": "gaps", "limitations": "limitations", "summary": "summary", "counts": "counts",
}


def _build_result(loaded, query_results, families, rec_to_family, checks, gaps, warnings,
                  change_records, status, uncertainties, rec_notes):
    case = loaded["case"] or {}
    case_id = loaded["case_id"]
    contract = loaded["output_contract"]
    records = loaded["records"]
    record_ids = sorted({r["record_id"] for r in records})
    # 汇总候选（按 record_id 去重，跨查询合并词项/证据）
    candidates = []
    by_rec = {}
    for qr in query_results:
        for h in qr["hits"]:
            rid = h["record_id"]
            if rid not in by_rec:
                c = dict(h)
                c["query_id"] = qr["query_id"]
                c["query_ids"] = [qr["query_id"]]
                c["match_modes"] = [h["match_mode"]]
                c["family_id"] = rec_to_family.get(rid, "")
                c["matched_terms"] = list(h.get("matched_terms", []))
                c["evidence"] = [dict(e) for e in h.get("evidence", [])]
                by_rec[rid] = c
                candidates.append(c)
            else:
                ex = by_rec[rid]
                if qr["query_id"] not in ex["query_ids"]:
                    ex["query_ids"].append(qr["query_id"])
                if h["match_mode"] not in ex.get("match_modes", []):
                    ex.setdefault("match_modes", []).append(h["match_mode"])
                if h["score"] > ex["score"]:
                    ex["score"] = h["score"]
                    ex["query_id"] = qr["query_id"]
                    ex["match_mode"] = h["match_mode"]
                    if not ex["match_mode"] == "number" and h["match_mode"] == "number":
                        ex["match_mode"] = "number"
                for t in h.get("matched_terms", []):
                    if t not in ex["matched_terms"]:
                        ex["matched_terms"].append(t)
                seen_ev = {(e.get("field"), e.get("quote")) for e in ex["evidence"]}
                for e in h.get("evidence", []):
                    k = (e.get("field"), e.get("quote"))
                    if k not in seen_ev:
                        seen_ev.add(k)
                        ex["evidence"].append(dict(e))
    # 权利要求要素对照与证据定位聚合
    records_by_id = {r["record_id"]: r for r in records}
    claim_mappings = build_claim_mappings(records_by_id, candidates, rec_to_family)
    missing_claim_rids = sorted(
        c["record_id"] for c in candidates
        if c.get("record_type") in PATENT_RECORD_TYPES
        and not parse_claims(records_by_id.get(c["record_id"], {}))
    )
    if missing_claim_rids:
        uncertainties.append({
            "kind": "claims_text_missing",
            "record_ids": missing_claim_rids,
            "detail": "部分专利候选记录缺少可解析的权利要求文本，未生成权利要求要素对照",
        })
    evidence_records = []
    for c in candidates:
        evidence_records.append({"record_id": c["record_id"], "query_id": c["query_id"],
                                 "query_ids": c.get("query_ids", [c["query_id"]]),
                                 "match_mode": c["match_mode"], "matched_terms": c["matched_terms"],
                                 "evidence": c["evidence"]})
    count_new = len(candidates)
    gaps_out = list(gaps)
    limitations = [
        "只检索输入提供的专利/文献记录与材料；不联网、不访问付费数据库，不保证外部最新覆盖。",
        "法律状态按记录所载 observed 值与日期转述；当前官方法律状态未核验，不构成法律意见或 FTO 结论。",
        "family/links 基于已提供记录与显式 family_id/申请号/优先权号；非完整族、非权利要求范围等价。",
        "claim_mappings 仅做基于记录原文的权利要求要素文本对照，不构成侵权、有效性或 FTO 结论。",
        "WO 合并 OCR 记录的字符/段落边界可能不自洽；如存在将保留提示。",
    ]
    # gaps 也作为 result 的一部分
    summary = "在 %d 条可用记录（%d 条受限未纳入）上执行 %d 个查询，候选命中 %d 条，族 %d 个，法律状态转述 %d 条，gaps %d 条；状态 %s。" % (
        len(records), len(loaded.get("blocked_records", []) or []), len(query_results), count_new,
        len(families), len(checks), len(gaps_out), status)
    has_claims = any(parse_claims(r) for r in records)
    result_body = {
        "summary": summary,
        "queries": query_results,
        "candidates": candidates,
        "families": families,
        "claim_mappings": claim_mappings,
        "legal_status_checks": checks,
        "coverage": [
            {"facet": "target_patent_or_family", "status": "checked" if any(q["query_type"] == "number" and q["count"] > 0 for q in query_results) else "not_checked",
             "note": "仅限输入语料内号码/关联记录"},
            {"facet": "topic_technology_literature", "status": "checked" if any(q["query_type"] == "topic" and q["count"] > 0 for q in query_results) else "not_checked",
             "note": "仅限输入语料；未联网"},
            {"facet": "legal_status", "status": "partially_checked",
             "note": "只转述记录所载 observed 法律状态及日期"},
            {"facet": "license_and_access", "status": "partially_checked",
             "note": "受限来源不入候选、不展示原文"},
            {"facet": "claims_and_scope", "status": "checked" if has_claims else "not_checked",
             "note": "按记录所载权利要求进行要素对照（映射 %d 条）；不作范围等价声明" % len(claim_mappings)},
        ],
        "evidence": evidence_records,
        "gaps": gaps_out,
        "limitations": limitations,
    }
    sources_out = list(loaded["sources"])
    # 记录级来源
    for r in records:
        if r.get("source"):
            source_entry = {"source_id": r["record_id"], "kind": "record", "source": r.get("source", ""),
                            "publication_number": r.get("publication_number", ""),
                            "access_status": r.get("access_status", "ok"), "license": r.get("license", "")}
            if isinstance(r.get("source_location"), dict):
                source_entry["source_location"] = dict(r["source_location"])
            sources_out.append(source_entry)
    # 契约绑定
    blocked_count = len(loaded.get("blocked_records", []) or [])
    base = {
        "case_id": case_id,
        "status": status,
        "result": result_body,
        "sources": sources_out,
        "uncertainties": uncertainties,
        "change_records": change_records,
        "queries": query_results,
        "candidates": candidates,
        "families": families,
        "claim_mappings": claim_mappings,
        "legal_status_checks": checks,
        "coverage": result_body["coverage"],
        "limitations": limitations,
        "gaps": gaps_out,
        "summary": summary,
        "counts": {"records_total": len(record_ids) + blocked_count, "records_usable": len(records),
                   "records_blocked": blocked_count,
                   "queries": len(query_results), "candidates": count_new,
                   "families": len(families), "claim_mappings": len(claim_mappings),
                   "legal_status_checks": len(checks),
                   "gaps": len(gaps_out), "uncertainties": len(uncertainties)},
        "warnings": warnings,
        "errors": list(loaded.get("errors", [])),
        "output_contract_fields": contract,
        "output_contract_unbound": [],
        "run_info": {"tool": "patent_search.py", "version": VERSION, "time": now_utc(),
                     "mode": "offline"},
    }
    unbound = []
    result = {}
    for field in contract:
        if field in base:
            result[field] = base[field]
        elif field in KNOWN_FIELD_MAP and KNOWN_FIELD_MAP[field] in base:
            result[field] = base[KNOWN_FIELD_MAP[field]]
        else:
            result[field] = None
            unbound.append(field)
    for k, v in base.items():
        if k not in result:
            result[k] = v
    result["case_id"] = case_id
    result["output_contract_unbound"] = sorted(set(unbound))
    if unbound:
        result["uncertainties"].append({"kind": "output_contract_field_unbound",
                                        "detail": "以下 output_contract 字段无法从本工具离线结果直接绑定，已置 null：%s" %
                                                  "、".join(result["output_contract_unbound"])})
        if result["status"] == "answered":
            result["status"] = "partial"
    result["status"] = result["status"] if result["status"] in STATUSES else "partial"
    # input_error 时清空结果也保留结构
    if result["status"] == "input_error":
        result["result"] = result_body
    return result


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------
def cmd_inspect(args):
    loaded = load_case(Path(args.input), Path(args.input_dir) if args.input_dir else None)
    payload = {
        "case_id": loaded["case_id"],
        "status": "ok" if loaded["case"] is not None else "input_error",
        "errors": loaded["errors"],
        "warnings": loaded["warnings"],
        "output_contract_fields": loaded["output_contract"],
        "tasks": ["专利/文献检索：输出可追溯候选、族归并、法律状态（observed）与 gaps"],
        "records_total": len(loaded["records"]) + len(loaded.get("blocked_records", []) or []),
        "records_usable": len(loaded["records"]),
        "records_blocked": len(loaded.get("blocked_records", []) or []),
        "record_ids": [r["record_id"] for r in loaded["records"]][:200],
        "sources": loaded["sources"],
        "gaps": loaded["gaps"],
    }
    if args.out:
        write_json(Path(args.out), payload)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return 0 if loaded["case"] is not None else 2


def cmd_search(args):
    loaded = load_case(Path(args.input), Path(args.input_dir) if args.input_dir else None)
    result = run_search(loaded, top_k=args.top_k, filters_override=None)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    res_path = outdir / "result.json"
    write_json(res_path, result)
    if args.verbose:
        sys.stdout.write("wrote %s (status=%s)\n" % (res_path, result.get("status")))
    return 2 if result.get("status") == "input_error" else 0


def cmd_validate(args):
    script = Path(__file__).resolve().parent / "validate_output.py"
    import subprocess
    cmd = [sys.executable, "-B", str(script), "--result", args.result]
    if args.input:
        cmd += ["--input", args.input]
    if args.input_dir:
        cmd += ["--input-dir", args.input_dir]
    if args.strict:
        cmd += ["--strict"]
    return subprocess.call(cmd)


def build_parser():
    p = argparse.ArgumentParser(description="专利与技术文献检索离线 Skill 工具（%s）" % VERSION)
    sub = p.add_subparsers(dest="command", required=True)
    pi = sub.add_parser("inspect", help="查看案例结构、材料与 output_contract 字段")
    pi.add_argument("--input", required=True)
    pi.add_argument("--input-dir", default=None)
    pi.add_argument("--out", default=None)
    pi.set_defaults(func=cmd_inspect)
    ps = sub.add_parser("search", help="检索并写出 result.json")
    ps.add_argument("--input", required=True)
    ps.add_argument("--input-dir", default=None)
    ps.add_argument("--outdir", required=True)
    ps.add_argument("--top-k", type=int, default=0)
    ps.add_argument("--verbose", action="store_true")
    ps.set_defaults(func=cmd_search)
    pv = sub.add_parser("validate", help="调用 validate_output.py 校验 result.json")
    pv.add_argument("--result", required=True)
    pv.add_argument("--input", default=None)
    pv.add_argument("--input-dir", default=None)
    pv.add_argument("--strict", action="store_true")
    pv.set_defaults(func=cmd_validate)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except BrokenPipeError:
        return 1
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write("patent_search error: %s: %s\n" % (type(exc).__name__, str(exc)[:300]))
        return 1


if __name__ == "__main__":
    sys.exit(main())
