#!/usr/bin/env python3
"""lit_track.py — 离线文献增量追踪（最新文献发现与追踪 challenge-1e85736f）。

子命令：
  inspect  读取 case.json / 材料 / 订阅 / 快照 / 输出契约，写出摘要 JSON。
  track    执行完整闭环：订阅配置 → 时间窗过滤 → 去重/版本链归并 → 与上一次快照比对
           → 新增与更新清单 → 提醒（含合并/抑制规则），写出 result.json。
  validate 调用 validate_output.py 校验 result.json。

约束：
  * 只使用输入提供的语料与本地材料；不联网、不访问远程数据库、不补造文献或状态。
  * 纯 Python 标准库；确定性输出（同一输入 → 同一 result.json）。
  * UTF-8 无 BOM。
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:  # 可选：zoneinfo（Windows 可能缺少 tzdata，失败时回退固定偏移/UTC）
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

STATUSES = ("answered", "partial", "insufficient_evidence", "input_error")
KINDS = ("retraction", "correction", "new_finding", "version_update")
KIND_PRIORITY = {"retraction": 0, "correction": 1, "new_finding": 2, "version_update": 3}
ROLE_RANK = {"published": 0, "preprint": 1, "revision": 2, "other": 3, "erratum": 4, "retraction": 5}
SOURCE_RANK = {"publisher": 0, "crossref": 1, "pubmed": 2, "europepmc": 3, "pmc": 4,
               "openalex": 5, "semantic scholar": 6, "arxiv": 7, "biorxiv": 8, "medrxiv": 9}
SUPPRESS_REASONS = (
    "window_missing", "seen_before", "duplicate_record", "duplicate_in_chain",
    "same_chain_version",
    "not_in_window", "late_indexed_old", "after_window", "missing_date",
    "date_precision_insufficient", "not_relevant", "source_access_limited",
    "alert_limit", "version_update_disabled", "retraction_disabled",
    "correction_disabled", "superseded_by_retraction", "superseded_by_correction",
    "query_missing", "no_records",
)

ID_F = ("record_id", "id", "paper_id", "work_id", "openalex_id", "item_id", "entry_id", "uid")
TITLE_F = ("title", "article_title", "paper_title", "name")
DOI_F = ("doi", "doi_url", "DOI")
ARXIV_F = ("arxiv", "arxiv_id", "eprint", "eprint_id", "arXiv")
PMID_F = ("pmid", "pubmed_id", "pubmedid", "pubmed")
PMCID_F = ("pmcid", "pmc_id", "pmc")
PUB_DATE_F = ("publication_date", "published", "published_at", "pub_date", "publish_date",
              "issued", "date", "publication_year", "year")
INDEX_DATE_F = ("indexed_date", "index_date", "added_date", "first_seen", "ingested_at",
                "indexed_at", "created_date", "created")
TYPE_F = ("type", "publication_type", "work_type", "item_type")
VERSION_F = ("version", "version_type", "record_status", "status")
VENUE_F = ("journal", "journal_title", "venue", "container_title", "source_name",
           "server", "preprint_server", "publisher")
AUTHOR_F = ("authors", "author", "creators", "contributors")
SOURCE_F = ("source", "database", "provider", "index", "source_database", "collection")
ABSTRACT_F = ("abstract", "summary", "description")
KEYWORD_F = ("keywords", "concepts", "topics", "subject", "mesh", "fields")
REL_F = ("relations", "relation", "updates", "corrects", "retracts", "retraction_of",
         "is_version_of", "preprint_of", "related", "links", "comment", "comments",
         "update_of", "correction_of", "corrected_by", "retracted_by")
ACCESS_F = ("access", "access_status", "availability", "fulltext_available",
            "restricted", "auth_required")
RETRACTED_F = ("retracted", "is_retracted")

SUB_KEYS = ("subscription", "subscriptions", "tracking", "profile", "follow", "interest")
QUERY_KEYS = ("query", "queries", "query_expression", "search", "topic", "topics",
              "keywords", "terms", "question", "research_question")
REPORT_CONTAINERS = ("records", "papers", "documents", "articles", "entries",
                     "items", "works", "bibliography", "literature", "candidates", "results")
SNAPSHOT_KEYS = ("previous_snapshot", "snapshot", "last_snapshot", "prev_snapshot",
                 "baseline", "known_records", "seen", "seen_ids", "seen_keys", "state")
ALERT_KEYS = ("alerts", "alert", "alert_rules", "notify", "notification",
              "notification_rules", "rules", "reminders", "limits")
WINDOW_KEYS = ("window", "windows", "time_window", "time_windows", "date_window",
               "tracking_window", "time_range")
MATERIAL_KEYS = ("materials", "corpus_files", "data_files", "files", "resources",
                 "attachments", "inputs", "data")
MATERIAL_ROLES_SNAPSHOT = ("snapshot", "previous", "previous_snapshot", "state", "seen", "baseline")
MATERIAL_ROLES_SUB = ("subscription", "config", "profile", "tracking", "queries")
CONTRACT_KEYS = ("output_contract", "output_fields", "output_schema", "result_contract")


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------

def sstr(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return " ".join(sstr(x) for x in v)
    if isinstance(v, dict):
        return " ".join(sstr(x) for x in v.values())
    return str(v).strip()


def is_blank(v):
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, tuple, dict)):
        return len(v) == 0
    return False


def pick(raw, names):
    """从记录中取第一个非空字段；同时查看 ids/identifiers/external_ids 嵌套字典。"""
    if not isinstance(raw, dict):
        return None
    lower = {}
    for k in raw:
        lower.setdefault(str(k).lower(), k)
    for name in names:
        for cand in (name, name.lower()):
            key = lower.get(cand.lower())
            if key is not None and not is_blank(raw.get(key)):
                return raw.get(key)
    for nest in ("ids", "identifiers", "external_ids", "externalids", "id_map"):
        sub = raw.get(nest)
        if isinstance(sub, dict):
            v = pick(sub, names)
            if v is not None:
                return v
    return None


def first_of(*vals):
    for v in vals:
        if not is_blank(v):
            return v
    return None


def normalize_ws(s):
    return re.sub(r"\s+", " ", sstr(s)).strip()


def norm_title(s):
    t = unicodedata.normalize("NFKC", sstr(s)).casefold()
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", t)
    return normalize_ws(t)


def norm_doi(v):
    s = unicodedata.normalize("NFKC", sstr(v)).strip().lower()
    s = re.sub(r"^(https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s)
    m = re.search(r"(10\.\d{4,9}/[^\s\"<>]+)", s)
    if not m:
        return ""
    return m.group(1).rstrip(".,;)]}")


def norm_arxiv(v):
    s = unicodedata.normalize("NFKC", sstr(v)).strip().lower()
    s = re.sub(r"^(https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", "", s)
    s = re.sub(r"\.pdf$", "", s)
    s = re.sub(r"v\d+$", "", s)
    return s.strip()


def norm_pmid(v):
    m = re.search(r"(\d{4,9})", sstr(v))
    return m.group(1) if m else ""


def norm_pmcid(v):
    m = re.search(r"pmc\s*(\d+)", sstr(v), re.I)
    return "pmc" + m.group(1) if m else ""


ARXIV_RE = re.compile(r"(?:arxiv[:\s/]*)?((?:\d{4}\.\d{4,5})|(?:[a-z\-]+(?:\.[A-Z]{2})?/\d{7}))(?:v\d+)?", re.I)
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>,\]\)]+", re.I)


def target_keys_from(value):
    """从关系/链接字段中抽取被指向的 DOI / arXiv 键。"""
    text = sstr(value)
    keys = []
    for m in DOI_RE.finditer(text):
        d = norm_doi(m.group(0))
        if d:
            keys.append("doi:" + d)
    for m in re.finditer(r"(?:arxiv[:\s/]*)(\d{4}\.\d{4,5})(?:v\d+)?", text, re.I):
        keys.append("arxiv:" + m.group(1).lower())
    return list(dict.fromkeys(keys))


def key_from_single(kind, value):
    s = sstr(value).strip()
    if kind == "doi":
        d = norm_doi(s)
        return ["doi:" + d] if d else []
    if kind == "arxiv":
        a = norm_arxiv(s)
        return ["arxiv:" + a] if a else []
    if kind == "pmid":
        p = norm_pmid(s)
        return ["pmid:" + p] if p else []
    if kind == "pmcid":
        p = norm_pmcid(s)
        return ["pmcid:" + p] if p else []
    if kind == "title":
        t = norm_title(s)
        return ["title:" + t] if t else []
    if kind == "id":
        return ["id:" + s] if s else []
    # auto
    low = s.lower()
    for pre, fn in (("doi:", "doi"), ("doi ", "doi"), ("arxiv:", "arxiv"), ("arxiv ", "arxiv"),
                    ("pmid:", "pmid"), ("pmcid:", "pmcid"), ("title:", "title"),
                    ("id:", "id"), ("chain:", "id"), ("key:", "auto")):
        if low.startswith(pre):
            return key_from_single(fn, s[len(pre):].strip())
    if DOI_RE.search(s):
        return key_from_single("doi", s)
    m = ARXIV_RE.search(low)
    if m and ("arxiv" in low or "/" in m.group(1) or "." in m.group(1)):
        return key_from_single("arxiv", m.group(1))
    if re.fullmatch(r"\d{6,9}", s):
        return key_from_single("pmid", s)
    return key_from_single("title", s)


# ----------------------------------------------------------------------------
# 时间解析
# ----------------------------------------------------------------------------

def parse_tz(value, default="+00:00"):
    """返回 (tzinfo, label, defaulted, note)。支持 UTC/Z/±HH:MM/IANA 名称。"""
    defaulted = False
    raw = sstr(value).strip() if value is not None else ""
    if not raw:
        raw = default
        defaulted = True
    label = raw
    note = ""
    up = raw.upper().replace(" ", "")
    if up in ("UTC", "GMT", "Z", "UT", "UTC+0", "UTC+00:00", "GMT+0"):
        return timezone.utc, "UTC", defaulted, ""
    m = re.match(r"^(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?$", up)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hh = int(m.group(2))
        mm = int(m.group(3) or 0)
        if hh <= 14 and mm < 60:
            return timezone(timedelta(minutes=sign * (hh * 60 + mm))), label, defaulted, ""
    if ZoneInfo is not None:
        try:
            return ZoneInfo(raw), label, defaulted, ""
        except Exception:
            pass
    note = "timezone_unknown_fallback_utc"
    return timezone.utc, label + " (fallback UTC)", defaulted, note


MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def extract_version_num(arxiv_raw="", version_raw=""):
    """从 arXiv 后缀或 version 字段抽取显式整数版本号（如 v2 -> 2）。"""
    ax = sstr(arxiv_raw).strip()
    if ax:
        m = re.search(r"v(\d{1,3})(?:\.pdf)?\s*$", ax, re.I)
        if m:
            return int(m.group(1))
    vs = sstr(version_raw).strip()
    if vs:
        m = re.search(r"(?:^|\b)(?:v|version\s*)(\d{1,3})\s*$", vs, re.I)
        if m:
            return int(m.group(1))
        if re.fullmatch(r"\d{1,2}", vs):
            return int(vs)
    return None


def parse_date(value, tzinfo):
    """返回 (datetime_utc or None, precision, error)。precision ∈ year/month/day/datetime。"""
    if value is None:
        return None, None, "missing"
    if isinstance(value, bool):
        return None, None, "invalid"
    if isinstance(value, (int, float)):
        y = int(value)
        if 1500 <= y <= 2100:
            return datetime(y, 1, 1, tzinfo=tzinfo).astimezone(timezone.utc), "year", ""
        return None, None, "invalid"
    s = unicodedata.normalize("NFKC", str(value)).strip()
    if not s:
        return None, None, "missing"
    m = re.fullmatch(r"(\d{4})", s)
    if m:
        y = int(m.group(1))
        if 1500 <= y <= 2100:
            return datetime(y, 1, 1, tzinfo=tzinfo).astimezone(timezone.utc), "year", ""
        return None, None, "invalid"
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1500 <= y <= 2100 and 1 <= mo <= 12:
            return datetime(y, mo, 1, tzinfo=tzinfo).astimezone(timezone.utc), "month", ""
        return None, None, "invalid"
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s].*)?", s)
    if m and ":" not in s:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            dt = datetime(y, mo, d, tzinfo=tzinfo)
        except ValueError:
            return None, None, "invalid"
        return dt.astimezone(timezone.utc), "day", ""
    if ":" in s:
        m_dt = re.fullmatch(
            r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})[T\s](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?"
            r"(Z|[+-]\d{2}:?\d{2})?",
            s, re.I)
        if m_dt:
            y, mo, d = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
            hh, mm, ss = int(m_dt.group(4)), int(m_dt.group(5)), int(m_dt.group(6) or 0)
            frac = m_dt.group(7) or ""
            us = int((frac + "000000")[:6]) if frac else 0
            tz_s = m_dt.group(8)
            dt_tz = tzinfo
            if tz_s:
                if tz_s.upper() == "Z":
                    dt_tz = timezone.utc
                else:
                    sign = 1 if tz_s[0] == "+" else -1
                    digits = tz_s[1:].replace(":", "")
                    th, tm = int(digits[:2]), int(digits[2:4])
                    if th <= 14 and tm < 60:
                        dt_tz = timezone(timedelta(minutes=sign * (th * 60 + tm)))
                    else:
                        return None, None, "invalid"
            try:
                dt = datetime(y, mo, d, hh, mm, ss, us, tzinfo=dt_tz)
            except ValueError:
                return None, None, "invalid"
            return dt.astimezone(timezone.utc), "datetime", ""
        iso_s = s.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(iso_s)
        except ValueError:
            return None, None, "invalid"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tzinfo)
        return dt.astimezone(timezone.utc), "datetime", ""
    # 常见英文月份日期：15 Jan 2026 / Jan 15, 2026 / 2026 Jan 15 / Jan 2026
    m_dmy = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})", s)
    if m_dmy and m_dmy.group(2).lower() in MONTH_MAP:
        d, mo, y = int(m_dmy.group(1)), MONTH_MAP[m_dmy.group(2).lower()], int(m_dmy.group(3))
        try:
            return datetime(y, mo, d, tzinfo=tzinfo).astimezone(timezone.utc), "day", ""
        except ValueError:
            return None, None, "invalid"
    m_mdy = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", s)
    if m_mdy and m_mdy.group(1).lower() in MONTH_MAP:
        mo, d, y = MONTH_MAP[m_mdy.group(1).lower()], int(m_mdy.group(2)), int(m_mdy.group(3))
        try:
            return datetime(y, mo, d, tzinfo=tzinfo).astimezone(timezone.utc), "day", ""
        except ValueError:
            return None, None, "invalid"
    m_ymd = re.fullmatch(r"(\d{4})\s+([A-Za-z]+)\s+(\d{1,2})", s)
    if m_ymd and m_ymd.group(2).lower() in MONTH_MAP:
        y, mo, d = int(m_ymd.group(1)), MONTH_MAP[m_ymd.group(2).lower()], int(m_ymd.group(3))
        try:
            return datetime(y, mo, d, tzinfo=tzinfo).astimezone(timezone.utc), "day", ""
        except ValueError:
            return None, None, "invalid"
    m_my = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", s)
    if m_my and m_my.group(1).lower() in MONTH_MAP:
        mo, y = MONTH_MAP[m_my.group(1).lower()], int(m_my.group(2))
        if 1500 <= y <= 2100:
            return datetime(y, mo, 1, tzinfo=tzinfo).astimezone(timezone.utc), "month", ""
        return None, None, "invalid"
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return parse_date(s, tzinfo)
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return parse_date(m.group(0), tzinfo)
    m = re.search(r"(\d{4})", s)
    if m:
        return parse_date(m.group(1), tzinfo)
    return None, None, "invalid"


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat() if dt is not None else None


# ----------------------------------------------------------------------------
# 查询与相关性
# ----------------------------------------------------------------------------

STOPWORDS = set(
    "the a an of and or in on for to with by from at as is are be this that these those "
    "using based via toward towards into within between among under over about its their our".split()
)


def tokenize_terms(text):
    t = unicodedata.normalize("NFKC", sstr(text)).casefold()
    terms = []
    for m in re.finditer(r'"([^"]+)"|“([^”]+)”|「([^」]+)」', t):
        ph = normalize_ws(next(g for g in m.groups() if g))
        if ph:
            terms.append(ph)
    cleaned = re.sub(r'"[^"]*"|“[^”]*”|「[^」]*」', " ", t)
    for tok in re.findall(r"[a-z][a-z0-9\-]{1,}", cleaned):
        if tok not in STOPWORDS and tok not in terms:
            terms.append(tok)
    for run in re.findall(r"[\u4e00-\u9fff]+", cleaned):
        if len(run) == 1:
            terms.append(run)
        else:
            for i in range(len(run) - 1):
                bg = run[i:i + 2]
                if bg not in terms:
                    terms.append(bg)
            if len(run) <= 4 and run not in terms:
                terms.append(run)
    return terms


def doc_tokens(text):
    t = unicodedata.normalize("NFKC", sstr(text)).casefold()
    toks = set(re.findall(r"[a-z][a-z0-9\-]{1,}", t))
    for run in re.findall(r"[\u4e00-\u9fff]+", t):
        if len(run) == 1:
            toks.add(run)
        else:
            for i in range(len(run) - 1):
                toks.add(run[i:i + 2])
    return toks, t


def build_queries(subs, case):
    raw_texts = []

    def add(v):
        if isinstance(v, dict):
            for k in QUERY_KEYS:
                if k in v and not is_blank(v[k]):
                    add(v[k])
            if not any(k in v for k in QUERY_KEYS):
                for k in ("text", "value", "expression", "string", "q", "prompt"):
                    if not is_blank(v.get(k)):
                        add(v[k])
        elif isinstance(v, (list, tuple)):
            for x in v:
                add(x)
        else:
            s = normalize_ws(v)
            if s and s not in raw_texts:
                raw_texts.append(s)

    for sub in subs:
        if isinstance(sub, dict):
            for k in QUERY_KEYS:
                if not is_blank(sub.get(k)):
                    add(sub.get(k))
    for k in QUERY_KEYS:
        if not is_blank(case.get(k)):
            add(case.get(k))
    queries = []
    for i, text in enumerate(raw_texts, 1):
        match_mode = "any"
        segs = []
        for seg in re.split(r"\s+OR\s+|\s+or\s+(?=[A-Z0-9\"“(])", text):
            if re.search(r"\bAND\b", seg):
                parts = []
                for p in re.split(r"\bAND\b", seg):
                    ts = tokenize_terms(p)
                    if ts:
                        parts.append(ts)
                if parts:
                    segs.append({"mode": "all", "terms": [t for ts in parts for t in ts]})
            else:
                ts = tokenize_terms(seg)
                if ts:
                    segs.append({"mode": match_mode, "terms": ts})
        if not segs:
            ts = tokenize_terms(text)
            if ts:
                segs = [{"mode": match_mode, "terms": ts}]
        queries.append({"query_id": f"q{i}", "text": text, "terms": [t for s in segs for t in s["terms"]],
                        "groups": segs, "match": match_mode,
                        "has_not": bool(re.search(r"\bNOT\b", text))})
    return queries


def relevance(rec, queries):
    """返回 (relevant: bool|None, matched_terms, matched_queries)。queries 为空 ⇒ None（未过滤）。"""
    if not queries:
        return None, [], []
    text = " ".join([sstr(rec.get("title")), sstr(rec.get("abstract")),
                     sstr(rec.get("keywords")), sstr(rec.get("venue")),
                     sstr(rec.get("type"))])
    toks, low = doc_tokens(text)
    matched_terms = []
    matched_q = []
    for q in queries:
        q_hit = False
        q_terms = []
        for g in q["groups"]:
            if not g["terms"]:
                continue
            hits = []
            for term in g["terms"]:
                if " " in term or re.search(r"[\u4e00-\u9fff]", term):
                    ok = term in low
                else:
                    ok = term in toks
                if ok:
                    hits.append(term)
            for h in hits:
                if h not in q_terms:
                    q_terms.append(h)
            if g["mode"] == "all":
                g_ok = len(hits) == len(g["terms"])
            else:
                g_ok = bool(hits)
            if g_ok:
                q_hit = True
        if q_hit:
            matched_q.append(q["query_id"])
            for t in q_terms:
                if t not in matched_terms:
                    matched_terms.append(t)
        else:
            # 未命中整组时仍记录部分命中词，便于复核为何被排除
            for t in q_terms:
                if t not in matched_terms:
                    matched_terms.append(t)
    return bool(matched_q), matched_terms, matched_q


# ----------------------------------------------------------------------------
# 记录规范化
# ----------------------------------------------------------------------------

def role_of(fields):
    """fields: dict with title/type/version/venue/retracted/relations_text 已字符串化。"""
    title_l = sstr(fields.get("title")).lower()
    meta = " ".join([sstr(fields.get("type")), sstr(fields.get("version")),
                     sstr(fields.get("venue")), sstr(fields.get("status"))]).lower()
    rel = sstr(fields.get("relations_text")).lower()
    retracted = fields.get("retracted")
    if retracted is True or sstr(retracted).lower() in ("true", "yes", "1", "retracted"):
        return "retraction"
    if re.search(r"(retract|withdraw|撤稿|撤回|撤销)", meta) or re.match(
            r"^\s*(retraction|retracted|retraction note|withdrawal|撤稿|撤回)", title_l):
        return "retraction"
    if re.search(r"(retract|withdraw)", rel) and ("retract" in rel or "retracted" in rel):
        if re.search(r"(retracts?|retraction_of|retracted_by)\b", rel) or title_l.startswith(("retraction", "retracted", "撤稿")):
            return "retraction"
    if re.search(r"(erratum|corrigendum|correction|更正|勘误|修正)", meta) or re.match(
            r"^\s*(correction|erratum|corrigendum|author correction|更正|勘误)", title_l):
        return "correction"
    if re.search(r"(preprint|arxiv|biorxiv|medrxiv|chemrxiv|ssrn|research square)", meta):
        return "preprint"
    if re.search(r"(journal-article|journal article|published|article|proceedings|book-chapter|review|letter)", meta):
        return "published"
    if re.search(r"(revision|revised|version\s*\d|v\d+)", meta):
        return "revision"
    if fields.get("venue") and not re.search(r"(preprint|arxiv|biorxiv|medrxiv)", meta):
        return "published"
    return "other"


def normalize_record(raw, idx, tzinfo, seen_ids=None):
    """把原始记录规范化为内部结构。返回 (rec, issues)。"""
    issues = []
    if not isinstance(raw, dict):
        raw = {"record_id": sstr(raw), "title": sstr(raw)} if sstr(raw) else {}
        issues.append("non_dict_record")
    ids = {}
    title = sstr(first_of(pick(raw, TITLE_F), ""))
    if not title:
        issues.append("missing_title")
    doi_raw = pick(raw, DOI_F)
    arxiv_raw = pick(raw, ARXIV_F)
    pmid_raw = pick(raw, PMID_F)
    pmcid_raw = pick(raw, PMCID_F)
    doi = norm_doi(doi_raw)
    arxiv = norm_arxiv(arxiv_raw)
    pmid = norm_pmid(pmid_raw)
    pmcid = norm_pmcid(pmcid_raw)
    for k, v in (("doi", doi), ("arxiv", arxiv), ("pmid", pmid), ("pmcid", pmcid)):
        if v:
            ids[k] = v
    rid = sstr(first_of(pick(raw, ID_F), ""))
    if not rid:
        rid = "rec-%d" % (idx + 1)
        issues.append("generated_record_id")
    if seen_ids is not None and rid in seen_ids:
        base = rid
        n = 2
        while f"{base}#{n}" in seen_ids:
            n += 1
        rid = f"{base}#{n}"
        issues.append("duplicate_record_id_renamed")
    pub_raw = pick(raw, PUB_DATE_F)
    index_raw = pick(raw, INDEX_DATE_F)
    date_basis = "publication"
    dt, precision, derr = parse_date(pub_raw, tzinfo)
    if dt is None and index_raw is not None and not is_blank(index_raw):
        dt, precision, derr2 = parse_date(index_raw, tzinfo)
        if dt is not None:
            date_basis = "indexed"
            issues.append("publication_date_missing_used_indexed")
    date_error = derr if dt is None else ""
    year = None
    if dt is not None:
        year = dt.year
    elif pub_raw is not None:
        m = re.search(r"(\d{4})", sstr(pub_raw))
        if m:
            year = int(m.group(1))
    title_norm = norm_title(title)
    title_key = None
    if title_norm and year:
        title_key = f"title:{title_norm}|{year}"
    strong_keys = []
    for k, v in (("doi", doi), ("arxiv", arxiv), ("pmid", pmid), ("pmcid", pmcid)):
        if v:
            strong_keys.append(f"{k}:{v}")
    all_keys = list(strong_keys)
    if title_key:
        all_keys.append(title_key)
    all_keys.append("id:" + rid)
    rel_text = sstr(pick(raw, REL_F))
    tk = target_keys_from(rel_text)
    type_v = sstr(pick(raw, TYPE_F))
    version_v = sstr(pick(raw, VERSION_F))
    venue = sstr(pick(raw, VENUE_F))
    status_v = sstr(raw.get("status") or raw.get("record_status") or "")
    retracted_v = pick(raw, RETRACTED_F)
    role = role_of({"title": title, "type": type_v, "version": version_v, "venue": venue,
                    "status": status_v, "relations_text": rel_text, "retracted": retracted_v})
    access_v = sstr(pick(raw, ACCESS_F)).lower()
    restricted = False
    if isinstance(pick(raw, ACCESS_F), bool) and pick(raw, ACCESS_F) is True:
        restricted = True
    if re.search(r"(restricted|auth_required|login_required|paywall|paywalled|forbidden|"
                 r"rate_limited|unavailable|failed|error|no_access|closed)", access_v):
        restricted = True
    for flag in ("restricted", "auth_required"):
        fv = raw.get(flag)
        if fv is True or sstr(fv).lower() in ("true", "yes", "1"):
            restricted = True
    authors = pick(raw, AUTHOR_F)
    if isinstance(authors, list):
        author_names = []
        for a in authors:
            if isinstance(a, dict):
                author_names.append(sstr(first_of(a.get("name"), a.get("display_name"),
                                                  a.get("family"), "")))
            else:
                author_names.append(sstr(a))
        authors_str = ", ".join(x for x in author_names if x)
    else:
        authors_str = sstr(authors)
    rec = {
        "idx": idx, "raw": raw, "record_id": rid, "title": title, "title_norm": title_norm,
        "doi": doi, "doi_raw": sstr(doi_raw), "arxiv": arxiv, "arxiv_raw": sstr(arxiv_raw),
        "pmid": pmid, "pmcid": pmcid, "strong_keys": strong_keys, "all_keys": all_keys,
        "title_key": title_key, "date_raw": sstr(pub_raw), "index_raw": sstr(index_raw),
        "dt": dt, "precision": precision, "date_error": date_error, "date_basis": date_basis,
        "year": year, "type": type_v, "version": version_v, "venue": venue, "status": status_v,
        "source": sstr(first_of(pick(raw, SOURCE_F), raw.get("source_name"), raw.get("provider"),
                                "unspecified")),
        "abstract": sstr(pick(raw, ABSTRACT_F)), "keywords": sstr(pick(raw, KEYWORD_F)),
        "authors": authors_str, "role": role,
        "version_num": extract_version_num(arxiv_raw, version_v),
        "restricted": restricted,
        "relations_text": rel_text, "target_keys": tk,
        "is_retracted_flag": retracted_v is True or sstr(retracted_v).lower() in ("true", "yes", "1"),
        "issues": issues,
    }
    return rec


# ----------------------------------------------------------------------------
# 材料 / 快照 / 窗口 / 订阅解析
# ----------------------------------------------------------------------------

def looks_like_record(d):
    return isinstance(d, dict) and any(k in d for k in
                                       ("title", "article_title", "paper_title", "doi", "DOI",
                                        "arxiv", "arxiv_id", "pmid", "record_id"))


def split_container(obj):
    """把容器对象拆成 (records, snapshots, subscriptions, notes)。"""
    records, snaps, subs = [], [], []
    if isinstance(obj, list):
        for x in obj:
            if isinstance(x, dict):
                records.append(x)
            elif isinstance(x, str) and x.strip():
                records.append({"title": x.strip()})
        return records, snaps, subs
    if not isinstance(obj, dict):
        return records, snaps, subs
    if looks_like_record(obj):
        return [obj], snaps, subs
    for k in REPORT_CONTAINERS:
        if k in obj and isinstance(obj[k], (list, tuple)):
            records.extend([x for x in obj[k] if isinstance(x, dict)])
    if not records:
        for k in REPORT_CONTAINERS:
            v = obj.get(k)
            if isinstance(v, dict):
                for key, val in v.items():
                    if isinstance(val, dict):
                        r = dict(val)
                        r.setdefault("record_id", key)
                        records.append(r)
    for k in SNAPSHOT_KEYS:
        if k in obj and obj[k] is not None:
            snaps.extend(snapshot_entries_of(obj[k]))
    for k in ("output_contract",):
        pass
    return records, snaps, subs


def snapshot_entries_of(obj):
    """把任意快照容器转为条目列表（str 或 dict）。"""
    if obj is None:
        return []
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, (list, tuple)):
        out = []
        for x in obj:
            out.extend(snapshot_entries_of(x) if not isinstance(x, dict) else [x])
        return out
    if isinstance(obj, dict):
        for k in ("entries", "records", "items", "keys", "seen_ids", "seen_keys", "chains", "snapshot"):
            if k in obj and obj[k] is not None:
                if isinstance(obj[k], dict) and not looks_like_record(obj[k]):
                    out = []
                    for kk, vv in obj[k].items():
                        if isinstance(vv, dict):
                            e = dict(vv)
                            e.setdefault("key", kk)
                            out.append(e)
                        else:
                            out.append({"key": kk})
                    return out
                return snapshot_entries_of(obj[k])
        if looks_like_record(obj):
            return [obj]
        out = []
        for kk, vv in obj.items():
            if isinstance(vv, dict):
                e = dict(vv)
                e.setdefault("key", kk)
                out.append(e)
            elif isinstance(vv, bool):
                continue
            elif isinstance(vv, str):
                e = {"key": kk, "record_id": vv}
                out.append(e)
            elif isinstance(vv, (int, float)):
                if re.search(r"seen|key|time|date|watermark", kk, re.I):
                    e = {"key": kk, "value": vv}
                    out.append(e)
        return out
    return []


def snapshot_info(entries, tzinfo):
    """解析快照为 keys/ids/roles 集合。"""
    keys, ids, roles, dates = set(), set(), set(), []
    parsed = []
    for e in entries:
        k = set()
        rid = ""
        role = ""
        dt = None
        extra_roles = []
        vers = []
        if isinstance(e, str):
            k.update(key_from_single("auto", e))
            vn = extract_version_num(e, "")
            if vn is not None:
                vers.append(vn)
        elif isinstance(e, dict):
            for kf in ("key", "keys", "dedupe_key", "dedupe_keys", "chain_id", "seen_key",
                       "seen_keys", "chain_keys"):
                v = e.get(kf)
                if isinstance(v, str) and v.strip():
                    k.update(key_from_single("auto", v))
                elif isinstance(v, (list, tuple)):
                    for x in v:
                        if isinstance(x, str) and x.strip():
                            k.update(key_from_single("auto", x))
            rid = sstr(pick(e, ID_F))
            if rid:
                ids.add("id:" + rid)
            for f, fn in ((DOI_F, "doi"), (ARXIV_F, "arxiv"), (PMID_F, "pmid"), (PMCID_F, "pmcid")):
                v = pick(e, f)
                if not is_blank(v):
                    for kk in key_from_single(fn, v):
                        k.add(kk)
            title = sstr(pick(e, TITLE_F))
            pub_raw = pick(e, PUB_DATE_F)
            dt, _p, _err = parse_date(pub_raw, tzinfo) if pub_raw is not None else (None, None, "")
            year = dt.year if dt else None
            if not year and pub_raw is not None:
                m = re.search(r"(\d{4})", sstr(pub_raw))
                year = int(m.group(1)) if m else None
            if title and year:
                k.add(f"title:{norm_title(title)}|{year}")
            role = role_of({"title": title, "type": sstr(pick(e, TYPE_F)),
                            "version": sstr(first_of(pick(e, VERSION_F), e.get("version"),
                                                     e.get("role"), e.get("version_role"), "")),
                            "venue": sstr(pick(e, VENUE_F)), "status": sstr(e.get("status", "")),
                            "relations_text": sstr(pick(e, REL_F)),
                            "retracted": pick(e, RETRACTED_F)})
            if role == "other":
                role = sstr(first_of(e.get("version"), e.get("role"), e.get("version_role"),
                                     e.get("kind"), ""))
            extra_roles = []
            rv = e.get("roles")
            if isinstance(rv, (list, tuple)):
                extra_roles = [role_of({"version": sstr(x)}) for x in rv if not is_blank(x)]
            elif isinstance(rv, str) and rv.strip():
                extra_roles = [role_of({"version": rv})]
            extra_roles = [x for x in extra_roles if x]
            vv = e.get("versions")
            if isinstance(vv, (list, tuple)):
                for x in vv:
                    if isinstance(x, int) and not isinstance(x, bool):
                        vers.append(x)
            vn = extract_version_num(pick(e, ARXIV_F), first_of(pick(e, VERSION_F), e.get("version"), ""))
            if vn is not None and vn not in vers:
                vers.append(vn)
        keys.update(k)
        if role:
            roles.add(role)
        for x in extra_roles:
            roles.add(x)
        if dt:
            dates.append(dt)
        parsed.append({"keys": sorted(k), "record_id": rid, "role": role,
                       "roles": sorted(set(([role] if role else []) + extra_roles)),
                       "versions": sorted(set(vers)),
                       "date": iso(dt)})
    return {"keys": keys, "ids": ids, "roles": roles, "dates": dates, "parsed": parsed,
            "count": len(parsed)}


def parse_window_part(v, tzinfo, label):
    if v is None or is_blank(v):
        return None, None, ""
    dt, prec, err = parse_date(v, tzinfo)
    if dt is None:
        return None, None, err or "invalid"
    return dt, prec, ""


def window_from_dict(w, w_index=0):
    """把 window dict/list 规范化为含 since/until/tz 的原始描述。"""
    tz_raw = None
    since_raw = until_raw = None
    inclusive_end = False
    if isinstance(w, dict):
        tz_raw = first_of(w.get("timezone"), w.get("tz"), w.get("time_zone"), w.get("timeZone"))
        since_raw = first_of(w.get("since"), w.get("start"), w.get("from"), w.get("start_date"),
                             w.get("begin"), w.get("begin_date"), w.get("gte"), w.get("after"))
        until_raw = first_of(w.get("until"), w.get("end"), w.get("to"), w.get("end_date"),
                             w.get("finish"), w.get("lt"), w.get("before"))
        if "inclusive_end" in w:
            inclusive_end = bool(w.get("inclusive_end"))
        elif "end_inclusive" in w:
            inclusive_end = bool(w.get("end_inclusive"))
    elif isinstance(w, (list, tuple)) and len(w) == 2:
        since_raw, until_raw = w[0], w[1]
    elif isinstance(w, str) and ".." in w:
        a, b = w.split("..", 1)
        since_raw, until_raw = a.strip(), b.strip()
    return {"index": w_index, "since_raw": since_raw, "until_raw": until_raw,
            "tz_raw": tz_raw, "inclusive_end": inclusive_end}


def extract_windows(case, subs):
    """返回 (windows 列表原始, source_note)。"""
    cand = []
    for sub in subs:
        if isinstance(sub, dict):
            for k in WINDOW_KEYS:
                if sub.get(k) is not None:
                    cand.append((sub.get(k), "subscription"))
            if any(sub.get(k) is not None for k in ("since", "start_date", "from", "begin")) or \
               any(sub.get(k) is not None for k in ("until", "end_date", "to", "finish")):
                cand.append(({k: sub.get(k) for k in ("since", "start_date", "from", "begin",
                                                      "until", "end_date", "to", "finish",
                                                      "timezone", "tz", "inclusive_end")
                              if k in sub}, "subscription"))
    for k in WINDOW_KEYS:
        if case.get(k) is not None:
            cand.append((case.get(k), "case"))
    if any(case.get(k) is not None for k in ("since", "start_date", "start", "from", "begin")) or \
       any(case.get(k) is not None for k in ("until", "end_date", "end", "to", "finish")):
        cand.append(({k: case.get(k) for k in ("since", "start_date", "start", "from", "begin",
                                               "until", "end_date", "end", "to", "finish",
                                               "timezone", "tz", "inclusive_end")
                      if k in case}, "case"))
    windows_raw = []
    for val, src in cand:
        if isinstance(val, (list, tuple)) and not (len(val) == 2 and all(
                isinstance(x, str) for x in val)):
            for i, x in enumerate(val):
                d = window_from_dict(x, i)
                d["source"] = src
                windows_raw.append(d)
        else:
            if val is None:
                continue
            d = window_from_dict(val, 0)
            d["source"] = src
            windows_raw.append(d)
        break
    return windows_raw


def extract_alert_rules(case, subs):
    rules = {}
    for sub in subs:
        if isinstance(sub, dict):
            for k in ALERT_KEYS:
                v = sub.get(k)
                if isinstance(v, dict):
                    rules.update(v)
                elif isinstance(v, (int, float)) and k in ("limit", "max"):
                    rules["max_per_window"] = v
    for k in ALERT_KEYS:
        v = case.get(k)
        if isinstance(v, dict):
            rules.update(v)
        elif isinstance(v, (int, float)) and k in ("limit", "max"):
            rules["max_per_window"] = v
    out = {
        "max_per_window": None,
        "include_retractions": True,
        "include_corrections": True,
        "include_version_updates": True,
        "dedupe": True,
        "channels": [],
        "raw": {k: rules.get(k) for k in sorted(rules)},
    }
    for k in ("max_per_window", "max_alerts", "limit", "max", "max_items", "max_notifications"):
        v = rules.get(k)
        if isinstance(v, (int, float)) and v >= 0:
            out["max_per_window"] = int(v)
            break
    for k in ("include_retractions", "notify_retractions", "retractions"):
        if isinstance(rules.get(k), bool):
            out["include_retractions"] = rules[k]
            break
    for k in ("include_corrections", "notify_corrections", "corrections"):
        if isinstance(rules.get(k), bool):
            out["include_corrections"] = rules[k]
            break
    for k in ("include_version_updates", "include_updates", "version_updates", "notify_versions"):
        if isinstance(rules.get(k), bool):
            out["include_version_updates"] = rules[k]
            break
    if isinstance(rules.get("dedupe"), bool):
        out["dedupe"] = rules["dedupe"]
    ch = rules.get("channels")
    if isinstance(ch, (list, tuple)):
        out["channels"] = [sstr(x) for x in ch if not is_blank(x)]
    elif isinstance(ch, str) and ch.strip():
        out["channels"] = [ch.strip()]
    return out


def find_input_names(case, keys_candidates):
    return [k for k in keys_candidates if k in case and not is_blank(case.get(k))]


def resolve_material_path(item, input_dir, case):
    raw = item
    if isinstance(item, dict):
        raw = first_of(item.get("path"), item.get("file"), item.get("filename"), item.get("name"),
                       item.get("filepath"))
        if raw is None:
            return None, None
    s = sstr(raw)
    if not s:
        return None, None
    base = input_dir
    mb = case.get("material_base")
    if mb:
        mbp = Path(sstr(mb))
        if not mbp.is_absolute():
            mbp = Path(input_dir) / mbp
        base = str(mbp)
    p = Path(s)
    if not p.is_absolute():
        p = Path(base) / p
    return p, item if isinstance(item, dict) else {}


def parse_material_file(path, role_hint):
    """返回 (records, snapshot_entries, subs, note)。"""
    ext = path.suffix.lower()
    name = path.name.lower()
    role = (role_hint or "").lower()
    if not role:
        if any(w in name for w in ("snapshot", "seen", "previous", "baseline")):
            role = "snapshot"
        elif any(w in name for w in ("subscription", "profile", "config", "tracking")):
            role = "subscription"
    text = None
    if ext in (".json", ".jsonl", ".csv", ".tsv", ".txt", ".md", ".markdown", ""):
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = path.read_text(encoding="latin-1")
            except Exception as e:
                return [], [], [], f"unreadable:{e}"
        except Exception as e:
            return [], [], [], f"unreadable:{e}"
    if ext == ".pdf":
        return [], [], [], "material_unparsed:pdf_not_supported_offline"
    if ext in (".xml", ".html", ".htm", ".docx", ".xlsx", ".pptx", ".zip"):
        return [], [], [], "material_unparsed:unsupported_binary_format"
    if text is None:
        return [], [], [], "material_unparsed:unsupported_format"
    if role == "snapshot":
        try:
            return [], snapshot_entries_of(json.loads(text)), [], ""
        except Exception:
            return [], snapshot_entries_of([ln for ln in text.splitlines() if ln.strip()]), [], ""
    if role == "subscription":
        try:
            obj = json.loads(text)
        except Exception:
            return [], [], [], "material_unparsed:subscription_bad_json"
        if isinstance(obj, dict):
            return [], [], [obj], ""
        if isinstance(obj, list):
            return [], [], [x for x in obj if isinstance(x, dict)], ""
        return [], [], [], "material_unparsed:subscription_bad_shape"
    if ext == ".jsonl":
        recs = []
        for i, ln in enumerate(text.splitlines(), 1):
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except Exception:
                return recs, [], [], f"material_unparsed:jsonl_line_{i}_invalid"
            if isinstance(obj, dict):
                recs.append(obj)
        return recs, [], [], ""
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=delim)
            recs = []
            for row in reader:
                if not row:
                    continue
                r = {k: v for k, v in row.items() if k is not None and not is_blank(v)}
                if r:
                    recs.append(r)
            return recs, [], [], ""
        except Exception as e:
            return [], [], [], f"material_unparsed:csv_error:{e}"
    if ext in (".json",) or (text.strip().startswith(("{", "["))):
        try:
            obj = json.loads(text)
        except Exception:
            return [], [], [], "material_unparsed:json_invalid"
        recs, snaps, subs = split_container(obj)
        return recs, snaps, subs, ""
    if ext in (".txt", ".md", ".markdown"):
        lines = []
        for ln in text.splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or s.startswith("```"):
                continue
            s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", s)
            if re.search(r"(10\.\d{4,9}/|arxiv|doi|pmid|pmcid)", s, re.I) or re.search(r"(19|20)\d{2}", s):
                lines.append(s)
        recs = []
        for i, ln in enumerate(lines):
            rec = {"title": ln, "source": path.name}
            m = DOI_RE.search(ln)
            if m:
                rec["doi"] = norm_doi(m.group(0))
            m = re.search(r"arxiv[:\s/]*(\d{4}\.\d{4,5})", ln, re.I)
            if m:
                rec["arxiv"] = m.group(1)
            m = re.search(r"((?:19|20)\d{2})", ln)
            if m:
                rec["date"] = m.group(1)
            recs.append(rec)
        note = "" if recs else "material_empty"
        return recs, [], [], note
    return [], [], [], "material_unparsed:unsupported_format"


def load_materials(case, input_dir):
    out = {"records": [], "snapshot_entries": [], "subs": [], "parsed": [], "failed": [],
           "gaps": [], "warnings": []}
    items = []
    for k in MATERIAL_KEYS:
        v = case.get(k)
        if isinstance(v, (list, tuple)):
            items.extend(v)
        elif isinstance(v, dict):
            if looks_like_record(v) or any(x in v for x in REPORT_CONTAINERS + SNAPSHOT_KEYS):
                items.append(v)
            else:
                for kk, vv in v.items():
                    if isinstance(vv, str):
                        items.append({"path": vv, "name": kk})
                    elif isinstance(vv, dict):
                        d = dict(vv)
                        d.setdefault("name", kk)
                        items.append(d)
        elif isinstance(v, str) and v.strip():
            items.append(v)
    for it in items:
        if isinstance(it, dict) and not any(x in it for x in ("path", "file", "filename", "filepath")):
            # 内联容器
            recs, snaps, subs = split_container(it)
            if not recs and not snaps and not subs:
                role = sstr(first_of(it.get("role"), it.get("type"), it.get("kind"), "")).lower()
                if role in MATERIAL_ROLES_SNAPSHOT:
                    out["snapshot_entries"].extend(snapshot_entries_of(it.get("entries", it)))
                    continue
                if role in MATERIAL_ROLES_SUB:
                    out["subs"].append(it)
                    continue
                if "content" in it or "data" in it:
                    content = first_of(it.get("content"), it.get("data"))
                    if isinstance(content, str):
                        try:
                            obj = json.loads(content)
                        except Exception:
                            out["gaps"].append({"code": "material_unparsed",
                                                "message": "内联材料不是合法 JSON",
                                                "detail": sstr(it.get("name"))})
                            continue
                        r2, s2, sb2 = split_container(obj)
                        out["records"].extend(r2)
                        out["snapshot_entries"].extend(s2)
                        out["subs"].extend(sb2)
                        out["parsed"].append(sstr(first_of(it.get("name"), "inline")))
                        continue
            out["records"].extend(recs)
            out["snapshot_entries"].extend(snaps)
            out["subs"].extend(subs)
            if recs or snaps or subs:
                out["parsed"].append(sstr(first_of(it.get("name"), it.get("role"), "inline")))
            continue
        p, meta = resolve_material_path(it, input_dir, case)
        if p is None:
            out["gaps"].append({"code": "material_missing", "message": "材料条目缺少路径",
                                "detail": sstr(it)})
            continue
        if not p.exists():
            out["gaps"].append({"code": "material_missing", "message": "材料文件不存在",
                                "detail": str(p)})
            out["failed"].append({"path": str(p), "reason": "missing"})
            continue
        role_hint = ""
        if isinstance(meta, dict):
            role_hint = sstr(first_of(meta.get("role"), meta.get("type"), meta.get("kind"),
                                      meta.get("purpose"), ""))
        try:
            recs, snaps, subs, note = parse_material_file(p, role_hint)
        except Exception as e:  # 防御
            recs, snaps, subs, note = [], [], [], f"material_unparsed:{e}"
        if recs:
            out["records"].extend(recs)
        if snaps:
            out["snapshot_entries"].extend(snaps)
        if subs:
            out["subs"].extend(subs)
        if note:
            code = "material_unparsed" if note.startswith("material_unparsed") else "material_empty"
            if note == "material_unparsed:pdf_not_supported_offline":
                msg = "PDF 材料未解析（离线包不含 PDF 解析器）；该内容计为缺口"
            elif note.startswith("material_unparsed"):
                msg = "材料未能解析：" + note
            else:
                msg = "材料为空或未包含可用记录"
            out["gaps"].append({"code": code, "message": msg, "detail": str(p)})
            out["failed"].append({"path": str(p), "reason": note})
        else:
            out["parsed"].append(str(p))
    # 去重同一个 gap
    seen = set()
    gaps = []
    for g in out["gaps"]:
        k = (g.get("code"), g.get("detail"))
        if k not in seen:
            seen.add(k)
            gaps.append(g)
    out["gaps"] = gaps
    return out


# ----------------------------------------------------------------------------
# 输出契约
# ----------------------------------------------------------------------------

def _contract_names_from_value(v, out):
    if isinstance(v, dict):
        if isinstance(v.get("properties"), dict):
            for k in v["properties"]:
                out.append(sstr(k))
            return
        if isinstance(v.get("fields"), (list, tuple)):
            _contract_names_from_value(v["fields"], out)
            for k in v:
                if k not in ("fields", "properties", "required", "type", "description", "note",
                             "case_id"):
                    if k in v and isinstance(v[k], str) and "_" in k:
                        out.append(sstr(k))
            return
        for k in v:
            if sstr(k) in ("required", "type", "description", "note", "schema"):
                continue
            out.append(sstr(k))
        return
    if isinstance(v, (list, tuple)):
        for item in v:
            if isinstance(item, str) and item.strip():
                out.append(normalize_ws(item))
            elif isinstance(item, dict):
                nm = first_of(item.get("name"), item.get("field"), item.get("key"),
                              item.get("id"), item.get("title"))
                if not is_blank(nm):
                    out.append(sstr(nm))
                elif len(item) == 1:
                    out.append(sstr(next(iter(item))))
        return
    if isinstance(v, str):
        s = v
        names = []
        for m in re.finditer(r"`([A-Za-z_][\w\-]*)`", s):
            names.append(m.group(1))
        for m in re.finditer(r"\*\*([A-Za-z_][\w\-]*)\*\*", s):
            names.append(m.group(1))
        for m in re.finditer(r"\b([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\b", s):
            names.append(m.group(1))
        for m in re.finditer(r"\b([a-z]+[A-Z][A-Za-z0-9]*)\b", s):
            names.append(m.group(1))
        if not names:
            for m in re.finditer(r"[\"'“「]([A-Za-z_][\w\-]*)[\"'”」]", s):
                names.append(m.group(1))
        if not names and ("," in s or "，" in s):
            for tok in re.split(r"[,，;；\n]", s):
                tok = tok.strip().strip("。.")
                if re.fullmatch(r"[A-Za-z_][\w\-]*", tok) and len(tok) > 1:
                    names.append(tok)
        if not names:
            for m in re.finditer(r"\b([A-Za-z][A-Za-z0-9]{2,})\b", s):
                w = m.group(1)
                if w.lower() not in STOPWORDS and w.lower() not in (
                        "field", "fields", "result", "output", "contract", "should", "must",
                        "include", "return", "json", "the", "and", "with", "all", "value",
                        "values", "contains", "following", "case"):
                    names.append(w)
        for n in names:
            out.append(n)
        return


def extract_contract(case):
    raw = None
    for k in CONTRACT_KEYS:
        if k in case and not is_blank(case[k]):
            raw = case[k]
            break
    if raw is None:
        return {"shape": "none", "fields": [], "note": ""}
    if isinstance(raw, dict):
        shape = "dict"
    elif isinstance(raw, (list, tuple)):
        shape = "list"
    else:
        shape = "text"
    names = []
    _contract_names_from_value(raw, names)
    clean = []
    seen = set()
    for n in names:
        n = sstr(n).strip()
        if not n or n.lower() in seen:
            continue
        seen.add(n.lower())
        clean.append(n)
    note = ""
    if shape == "text" and not clean:
        note = "output_contract_text_no_fields_extracted"
    return {"shape": shape, "fields": clean, "note": note, "raw": raw}


CONTRACT_ALIASES = {
    "notifications": "notifications", "reminders": "notifications", "alerts": "notifications",
    "new_findings": "new_findings", "newfindings": "new_findings",
    "new_items": "new_findings", "newitems": "new_findings", "added": "new_findings",
    "new_records": "new_findings", "newrecords": "new_findings",
    "updates": "version_updates", "version_updates": "version_updates",
    "versionupdates": "version_updates", "updated": "version_updates",
    "retractions": "retractions", "corrections": "corrections", "duplicates": "duplicates",
    "suppressed": "suppressed", "late_indexed_old": "late_indexed_old",
    "lateindexedold": "late_indexed_old",
    "next_snapshot": "next_snapshot", "nextsnapshot": "next_snapshot",
    "snapshot": "next_snapshot", "chains": "chains",
    "limitations": "limitations", "coverage": "coverage", "window": "window",
    "subscription": "subscription", "counts": "counts", "queries": "queries",
    "evidence": "evidence", "missing_date": "missing_date", "missingdate": "missing_date",
}


def bind_contract(fields, core, result_data):
    bound = {}
    unbound = []
    low_res = {str(k).lower(): k for k in result_data}
    low_core = {str(k).lower(): k for k in core}
    for name in fields:
        ln = name.lower()
        if name in core:
            continue  # 已在顶层
        if name in result_data:
            core[name] = result_data[name]
            bound[name] = name
            continue
        if ln in low_core:
            core[name] = core[low_core[ln]]
            bound[name] = low_core[ln]
            continue
        if ln in low_res:
            core[name] = result_data[low_res[ln]]
            bound[name] = low_res[ln]
            continue
        target = CONTRACT_ALIASES.get(ln)
        if target and target in result_data:
            core[name] = result_data[target]
            bound[name] = target
            continue
        core[name] = None
        unbound.append(name)
    return bound, unbound


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------

def empty_result(case_id, status, error_messages=None):
    result_data = {
        "subscription": None, "window": None, "queries": [], "coverage": {},
        "new_findings": [], "version_updates": [], "retractions": [], "corrections": [],
        "notifications": [], "suppressed": [], "duplicates": [], "late_indexed_old": [],
        "missing_date": [], "chains": [], "next_snapshot": None, "counts": {},
        "limitations": [], "evidence": [],
    }
    core = {
        "case_id": case_id, "status": status, "result": result_data,
        "claims": [], "uncertainties": [], "sources": [], "change_records": [],
        "summary": "", "gaps": [], "warnings": [], "errors": list(error_messages or []),
        "window": None, "subscription": None, "counts": result_data["counts"],
        "output_contract_fields": [], "output_contract_shape": "none",
        "output_contract_unbound": [],
        "generated_by": "lit_track.py (offline rehearsal; no external delivery)",
    }
    return core


def error_result(case_id, msg):
    core = empty_result(case_id, "input_error", [msg])
    core["summary"] = "输入错误，未能执行追踪：" + msg
    core["gaps"] = [{"code": "input_error", "message": msg, "detail": None}]
    core["counts"] = {
        "records_total": 0, "records_usable": 0, "records_restricted": 0,
        "records_in_window": 0, "chains_total": 0, "new_findings": 0, "version_updates": 0,
        "retractions": 0, "corrections": 0, "notifications": 0, "suppressed": 0,
        "duplicate_records": 0, "late_indexed_old": 0, "missing_date": 0,
        "not_relevant": 0,
    }
    core["result"]["counts"] = core["counts"]
    return core


def case_id_of(case):
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "case", "task_id", "id"):
            v = case.get(k)
            if not is_blank(v) and not isinstance(v, (dict, list)):
                return sstr(v)
    return None


def collect_inputs(case, input_dir):
    """解析 case + 材料，返回 (records_raw, snapshot_entries, subs, contract, gaps, parsed, failed, warnings)。"""
    gaps = []
    warnings = []
    subs = []
    if isinstance(case.get("subscription"), list):
        subs.extend([s for s in case["subscription"] if isinstance(s, dict)])
    elif isinstance(case.get("subscription"), dict):
        subs.append(case["subscription"])
    for k in ("subscriptions", "tracking", "profile", "follow", "interest"):
        v = case.get(k)
        if isinstance(v, list):
            subs.extend([s for s in v if isinstance(s, dict)])
        elif isinstance(v, dict) and k not in ("tracking",):
            subs.append(v)
    if not subs:
        synthetic = {}
        for k in QUERY_KEYS:
            if not is_blank(case.get(k)):
                synthetic[k] = case[k]
        if synthetic:
            subs.append(synthetic)
    records_raw = []
    seen_containers = set()
    for k in REPORT_CONTAINERS:
        v = case.get(k)
        if v is None:
            continue
        if isinstance(v, list):
            records_raw.extend(v)
            seen_containers.add(k)
        elif isinstance(v, dict) and k not in seen_containers:
            for kk, vv in v.items():
                if isinstance(vv, dict):
                    r = dict(vv)
                    r.setdefault("record_id", kk)
                    records_raw.append(r)
    snap_entries = []
    for k in SNAPSHOT_KEYS:
        if k in case and case[k] is not None:
            snap_entries.extend(snapshot_entries_of(case[k]))
    contract = extract_contract(case)
    mat = load_materials(case, input_dir)
    records_raw.extend(mat["records"])
    snap_entries.extend(mat["snapshot_entries"])
    subs.extend(mat["subs"])
    gaps.extend(mat["gaps"])
    warnings.extend(mat["warnings"])
    if not isinstance(case.get("_materials", None), type(None)):
        pass
    return records_raw, snap_entries, subs, contract, gaps, mat["parsed"], mat["failed"], warnings


def analyze(case, input_dir):
    """核心分析；返回 (core, exit_code)。"""
    cid = case_id_of(case)
    if cid is None:
        core = error_result(None, "case.json 缺少可用的 case_id/task_id 字段")
        return core, 2
    records_raw, snap_entries, subs, contract, gaps, parsed_materials, failed_materials, \
        warnings = collect_inputs(case, input_dir)
    uncertainties = []

    # ---- 窗口 ----
    windows_raw = extract_windows(case, subs)
    tz_tz = None
    tz_label = "UTC"
    tz_defaulted = True
    tz_note = ""
    w_since = w_until = None
    w_inclusive_end = False
    w_present = False
    w_complete = False
    window_source = None
    if windows_raw:
        w_present = True
        primary = windows_raw[0]
        window_source = primary.get("source")
        tz_raw = primary.get("tz_raw")
        tz, tz_label, tz_defaulted, tz_note = parse_tz(tz_raw)
        if tz_note:
            uncertainties.append({"code": tz_note, "message": "时区无法解析，回退为 UTC",
                                  "severity": "medium"})
        if tz_defaulted:
            uncertainties.append({"code": "timezone_defaulted_utc",
                                  "message": "未提供窗口时区，按 UTC 处理",
                                  "severity": "low"})
        since_raw = primary.get("since_raw")
        until_raw = primary.get("until_raw")
        w_inclusive_end = bool(primary.get("inclusive_end"))
        if since_raw is None:
            gaps.append({"code": "window_missing_since", "message": "窗口缺少起点（since/start）",
                         "detail": None})
        else:
            w_since, p, err = parse_window_part(since_raw, tz, tz_label)
            if w_since is None:
                gaps.append({"code": "invalid_window_date", "message": "窗口起点无法解析",
                             "detail": sstr(since_raw)})
        if until_raw is None:
            gaps.append({"code": "window_missing_until", "message": "窗口缺少终点（until/end）",
                         "detail": None})
        else:
            w_until, u_prec, err = parse_window_part(until_raw, tz, tz_label)
            if w_until is None:
                gaps.append({"code": "invalid_window_date", "message": "窗口终点无法解析",
                             "detail": sstr(until_raw)})
            elif w_inclusive_end and u_prec == "day":
                w_until = w_until + timedelta(days=1) - timedelta(microseconds=1)
        if w_since is not None and w_until is not None and w_since >= w_until:
            gaps.append({"code": "invalid_window_order", "message": "窗口起点不早于终点",
                         "detail": None})
        w_complete = w_since is not None and w_until is not None and \
            (w_until is None or w_since < w_until)
    else:
        tz, tz_label, tz_defaulted, tz_note = parse_tz(None)
        gaps.append({"code": "window_missing", "message": "未找到时间窗（window/since/until 等）",
                     "detail": None})
        uncertainties.append({"code": "window_missing",
                              "message": "缺少固定时间窗，无法判定窗口内新增；本轮不产生提醒",
                              "severity": "high"})
    # 连续多窗口检查
    continuity = {"windows": [], "continuous": True, "issues": []}
    if len(windows_raw) >= 1:
        prev_until = None
        for i, w in enumerate(windows_raw):
            tz_i, lab_i, _d, _n = parse_tz(w.get("tz_raw"))
            s_dt, _p, _e = parse_window_part(w.get("since_raw"), tz_i, lab_i) if w.get("since_raw") is not None else (None, None, "")
            u_dt, _p2, _e2 = parse_window_part(w.get("until_raw"), tz_i, lab_i) if w.get("until_raw") is not None else (None, None, "")
            continuity["windows"].append({"index": i, "since": iso(s_dt), "until": iso(u_dt),
                                          "timezone": lab_i})
            if i > 0 and prev_until is not None and s_dt is not None:
                if s_dt > prev_until:
                    continuity["continuous"] = False
                    continuity["issues"].append({"code": "window_gap", "between": [i - 1, i],
                                                 "detail": f"{iso(prev_until)} -> {iso(s_dt)}"})
                    gaps.append({"code": "window_gap",
                                 "message": "相邻窗口之间存在未覆盖间隔",
                                 "detail": f"{iso(prev_until)} -> {iso(s_dt)}"})
                elif s_dt < prev_until:
                    continuity["continuous"] = False
                    continuity["issues"].append({"code": "window_overlap", "between": [i - 1, i],
                                                 "detail": f"{iso(prev_until)} -> {iso(s_dt)}"})
                    gaps.append({"code": "window_overlap", "message": "相邻窗口存在重叠",
                                 "detail": f"{iso(prev_until)} -> {iso(s_dt)}"})
            prev_until = u_dt if u_dt is not None else prev_until

    # ---- 快照 ----
    snap = snapshot_info(snap_entries, tz)
    if snap["count"] == 0:
        uncertainties.append({"code": "no_previous_snapshot",
                              "message": "未提供上一次快照；本轮按首次运行处理（所有窗口内相关记录视为新增）",
                              "severity": "info"})
    # ---- 记录 ----
    seen_ids = set()
    usable = []
    restricted_recs = []
    for i, raw in enumerate(records_raw):
        rec = normalize_record(raw, i, tz, seen_ids)
        seen_ids.add(rec["record_id"])
        for iss in rec["issues"]:
            if iss.startswith("duplicate_record_id"):
                warnings.append(f"record_id 重复，已重命名：{rec['record_id']}")
            elif iss == "non_dict_record":
                warnings.append(f"第 {i + 1} 条记录不是对象，已转换为文本记录")
            elif iss == "generated_record_id":
                warnings.append(f"第 {i + 1} 条记录缺少 record_id，已生成 {rec['record_id']}")
        if rec["restricted"]:
            restricted_recs.append(rec)
        else:
            usable.append(rec)
    if restricted_recs:
        gaps.append({"code": "source_access_limited",
                     "message": f"{len(restricted_recs)} 条记录访问受限（登录/付费/限流/接口失败），未进入候选",
                     "detail": [r["record_id"] for r in restricted_recs]})
        uncertainties.append({"code": "source_access_limited",
                              "message": "受限来源未展示原文，覆盖率不完整",
                              "severity": "medium"})
    # 缺失日期 / 精度相关 gap
    missing_date_recs = [r for r in usable if r["dt"] is None]
    year_prec_recs = [r for r in usable if r["dt"] is not None and r["precision"] == "year"]
    if missing_date_recs:
        gaps.append({"code": "missing_date", "message": f"{len(missing_date_recs)} 条记录缺少可用日期",
                     "detail": [r["record_id"] for r in missing_date_recs]})
    if year_prec_recs:
        gaps.append({"code": "date_precision_insufficient",
                     "message": f"{len(year_prec_recs)} 条记录仅有年份精度，无法判定是否落入窗口",
                     "detail": [r["record_id"] for r in year_prec_recs]})
    # ---- 订阅 / 查询 / 规则 ----
    sub_echo = {}
    for i, sub in enumerate(subs):
        if isinstance(sub, dict):
            d = {}
            for k in ("id", "subscription_id", "name", "title", "description", "topic", "topics",
                      "keywords", "query", "queries", "sources", "frequency", "schedule", "cadence",
                      "channel", "channels"):
                if not is_blank(sub.get(k)):
                    d[k] = sub[k]
            if d:
                sub_echo = d
                break
    queries = build_queries(subs, case)
    for q in queries:
        if q.get("has_not"):
            uncertainties.append({"code": "query_not_unsupported",
                                  "message": "查询包含 NOT 运算符，离线匹配按普通词项处理（未实现排除语义）",
                                  "severity": "medium", "detail": q["query_id"]})
    if not queries:
        gaps.append({"code": "query_missing", "message": "未找到订阅查询/主题词，无法做相关性筛选",
                     "detail": None})
        uncertainties.append({"code": "query_missing",
                              "message": "缺少主题/查询条件，所有窗口内记录按未过滤处理",
                              "severity": "medium"})
    empty_terms = [q["query_id"] for q in queries if not q["terms"]]
    if empty_terms:
        gaps.append({"code": "query_terms_empty", "message": "查询未解析出可用词项",
                     "detail": empty_terms})
    rules = extract_alert_rules(case, subs)

    # ---- 相关性 ----
    record_relevance = {}
    for r in usable:
        rel, terms, mq = relevance(r, queries)
        record_relevance[r["idx"]] = {"relevant": rel, "terms": terms, "queries": mq}
    for r in usable:
        rv = record_relevance[r["idx"]]
        r["relevant"] = rv["relevant"]
        r["matched_terms"] = rv["terms"]
        r["matched_queries"] = rv["queries"]

    # ---- 窗口位置 ----
    def window_state(r):
        if not w_present:
            return None, "window_missing"
        if r["dt"] is None:
            return None, ("date_precision_insufficient" if r["date_error"] == "invalid"
                          else "missing_date")
        if r["precision"] == "year":
            return None, "date_precision_insufficient"
        if w_since is not None and r["dt"] < w_since:
            return None, "late_indexed_old"
        if w_until is not None:
            if r["dt"] > w_until or (r["dt"] == w_until and not w_inclusive_end):
                return None, "after_window"
        return True, None

    for r in usable:
        st, reason = window_state(r)
        r["in_window"] = st
        r["window_reason"] = reason
        r["window_note"] = None
        if r["date_basis"] == "indexed":
            uncertainties.append({"code": "date_used_indexed",
                                  "message": "记录缺少出版日期，使用入库/索引日期判定窗口",
                                  "severity": "low", "detail": r["record_id"]})
        if r["precision"] == "month":
            uncertainties.append({"code": "date_precision_month",
                                  "message": "记录仅有年月精度，按当月首日判定窗口",
                                  "severity": "low", "detail": r["record_id"]})

    # ---- 去重/版本链 ----
    if not rules["dedupe"]:
        uncertainties.append({"code": "dedupe_disabled",
                              "message": "配置 dedupe=false：已关闭跨记录去重与版本链合并（每条可用记录独立成链）",
                              "severity": "low"})
    chains_data, potential_dups = build_chains(usable, snap, uncertainties, dedupe=rules["dedupe"])

    # ---- 分类与提醒 ----
    new_findings, version_updates, retractions, corrections = [], [], [], []
    duplicates, late_indexed, missing_date_list, suppressed = [], [], [], []
    alerts = []
    count_not_relevant = 0
    window_idx = 0
    win_obj = {
        "present": w_present, "complete": w_complete,
        "since": iso(w_since), "until": iso(w_until), "timezone": tz_label,
        "start_inclusive": True, "end_inclusive": w_inclusive_end,
        "inclusive_end": w_inclusive_end, "source": window_source,
        "rule": "since <= t < until" if not w_inclusive_end else "since <= t <= until",
    }

    for ch in chains_data:
        recs = ch["records"]
        in_window = [r for r in recs if r.get("in_window") is True]
        known = ch["known"]
        seen_roles = ch["seen_roles"]
        # 收集原因（无窗口记录时）
        if not in_window:
            reasons = [r["window_reason"] for r in recs if r.get("window_reason")]
            if any(r["window_reason"] == "late_indexed_old" for r in recs):
                reason = "late_indexed_old"
                late_indexed.append(chain_brief(ch, recs))
            elif any(r.get("window_reason") == "date_precision_insufficient" for r in recs):
                reason = "date_precision_insufficient"
            elif any(r["dt"] is None for r in recs):
                reason = "missing_date"
                missing_date_list.append(chain_brief(ch, recs))
            elif any(r["window_reason"] == "after_window" for r in recs):
                reason = "after_window"
            elif not w_present:
                reason = "window_missing"
            elif known:
                reason = "seen_before"
            else:
                reason = "not_relevant" if all(r.get("relevant") is False for r in recs) else "missing_date"
            suppressed.append(suppressed_entry(ch, reason, recs, "窗口内无归属记录"))
            if reason == "not_relevant":
                count_not_relevant += 1
            continue
        # 角色分组
        def by_role(role):
            return [r for r in in_window if r["role"] == role]

        retr_recs = by_role("retraction")
        corr_recs = by_role("correction")
        target_keys = set()
        for r in retr_recs + corr_recs:
            target_keys.update(k for k in r["target_keys"] if k.startswith(("doi:", "arxiv:")))
        chain_key_set = set(ch["strong_keys"]) | set(snap["keys"])
        target_known = any(k in chain_key_set for k in target_keys) or (known and not target_keys)
        target_unknown = bool(retr_recs + corr_recs) and not target_known
        target_ids = [r["record_id"] for r in recs if r["role"] in ("published", "preprint", "revision", "other")
                      and (not target_keys or any(k in r.get("strong_keys", []) for k in target_keys))]
        if not target_ids and target_keys:
            target_ids = [r["record_id"] for r in usable if r["role"] in ("published", "preprint", "revision", "other")
                          and any(k in r.get("strong_keys", []) for k in target_keys)]

        seen_keys_set = snap["keys"]
        seen_ids_all = snap["ids"]

        def is_seen(r):
            return bool(set(r["all_keys"]) & seen_keys_set) or ("id:" + r["record_id"]) in seen_ids_all

        retr_new = [r for r in retr_recs if not is_seen(r)]
        corr_new = [r for r in corr_recs if not is_seen(r)]
        if retr_new:
            canon = choose_canonical(retr_new)
            for r in retr_recs:
                if r is not canon and is_seen(r):
                    duplicates.append(record_brief(r, "seen_before"))
            duplicates.extend(same_role_dups(in_window, retr_new, canon))
            if target_unknown:
                uncertainties.append({"code": "retraction_target_unknown",
                                      "message": "撤稿/更正记录的目标文献不在当前语料或快照中",
                                      "severity": "medium", "detail": canon["record_id"]})
            item = update_item(ch, canon, retr_new, kind="retraction",
                               target_ids=target_ids, target_unknown=target_unknown)
            retractions.append(item)
            alerts.append(make_alert(ch, canon, "retraction", retr_new, item,
                                     target_ids=target_ids))
            suppressed.extend(extra_in_window_suppressed(ch, in_window, retr_new, "superseded_by_retraction"))
            continue
        if corr_new:
            canon = choose_canonical(corr_new)
            for r in corr_recs:
                if r is not canon and is_seen(r):
                    duplicates.append(record_brief(r, "seen_before"))
            duplicates.extend(same_role_dups(in_window, corr_new, canon))
            if target_unknown:
                uncertainties.append({"code": "correction_target_unknown",
                                      "message": "更正/勘误记录的目标文献不在当前语料或快照中",
                                      "severity": "medium", "detail": canon["record_id"]})
            item = update_item(ch, canon, corr_new, kind="correction",
                               target_ids=target_ids, target_unknown=target_unknown)
            corrections.append(item)
            alerts.append(make_alert(ch, canon, "correction", corr_new, item,
                                     target_ids=target_ids))
            suppressed.extend(extra_in_window_suppressed(ch, in_window, corr_new, "superseded_by_correction"))
            continue
        if retr_recs or corr_recs:
            suppressed.append(suppressed_entry(ch, "seen_before", retr_recs + corr_recs,
                                               "撤稿/更正记录已在上一快照中"))
            continue
        # 非撤稿/更正
        # 先看同一角色重复
        seen_keys = snap["keys"]
        seen_ids_all = snap["ids"]
        seen_versions = ch.get("seen_versions") or set()
        new_recs = []
        dup_recs = []
        for r in in_window:
            is_seen = bool(set(r["all_keys"]) & seen_keys) or ("id:" + r["record_id"]) in seen_ids_all
            progression = False
            if is_seen and known:
                if seen_roles and r["role"] not in seen_roles:
                    if r["role"] == "published" and "preprint" in seen_roles:
                        progression = True
                    elif r["role"] == "revision" and ({"preprint", "published"} & seen_roles):
                        progression = True
                if not progression and r.get("version_num") is not None and seen_versions:
                    if r["version_num"] > max(seen_versions):
                        progression = True
            if is_seen and not progression:
                dup_recs.append(r)
            else:
                new_recs.append(r)
        if dup_recs:
            reason = "seen_before" if known else "duplicate_record"
            if known:
                # 已知链中，已见过的记录再次出现
                for r in dup_recs:
                    duplicates.append(record_brief(r, reason))
            else:
                for r in dup_recs:
                    duplicates.append(record_brief(r, reason))
        if not new_recs:
            suppressed.append(suppressed_entry(ch, "seen_before", dup_recs or in_window,
                                               "窗口内记录均已在上一快照中"))
            continue
        # 相关性筛选（撤稿/更正之外）
        rel_new = [r for r in new_recs if r.get("relevant") is not False]
        not_rel = [r for r in new_recs if r.get("relevant") is False]
        if not_rel:
            if not rel_new:
                suppressed.append(suppressed_entry(ch, "not_relevant", not_rel,
                                                   "未命中订阅查询/主题词"))
                count_not_relevant += 1
                continue
            for r in not_rel:
                suppressed.append(suppressed_entry(ch, "not_relevant", [r],
                                                   "未命中订阅查询/主题词"))
                count_not_relevant += 1
        if not rel_new:
            suppressed.append(suppressed_entry(ch, "not_relevant", in_window, "未命中订阅查询/主题词"))
            count_not_relevant += 1
            continue
        # 该链是否已知（链中任何已见记录/键都可以）
        if known:
            # 版本更新
            canon = choose_canonical(rel_new)
            # 同角色多来源重复
            same_role = [r for r in rel_new if r["role"] == canon["role"]]
            for r in same_role:
                if r is not canon:
                    duplicates.append(record_brief(r, "duplicate_record"))
            subtype = "new_version_in_chain"
            if canon["role"] == "published" and (("preprint" in seen_roles) or
                                                 any(r["role"] == "preprint" for r in recs)):
                subtype = "preprint_to_published"
            elif canon.get("version_num") is not None and ch.get("seen_versions") and canon["version_num"] > max(ch["seen_versions"]):
                subtype = "preprint_revision" if canon["role"] == "preprint" else "new_version_in_chain"
            item = update_item(ch, canon, rel_new, kind="version_update", subtype=subtype)
            version_updates.append(item)
            alerts.append(make_alert(ch, canon, "version_update", rel_new, item))
            suppressed.extend(extra_in_window_suppressed(ch, in_window, rel_new, "same_chain_version"))
        else:
            canon = choose_canonical(rel_new)
            same_role = [r for r in rel_new if r["role"] == canon["role"]]
            for r in same_role:
                if r is not canon:
                    duplicates.append(record_brief(r, "duplicate_record"))
            item = new_finding_item(ch, canon, rel_new)
            new_findings.append(item)
            alerts.append(make_alert(ch, canon, "new_finding", rel_new, item))
            other_roles = [r for r in rel_new if r["role"] != canon["role"]]
            if other_roles:
                for r in other_roles:
                    duplicates.append(record_brief(r, "duplicate_in_chain"))
            suppressed.extend(extra_in_window_suppressed(ch, in_window, rel_new, "same_chain_version"))

    # 潜在重复（标题相同但标识符冲突）
    if potential_dups:
        for a, b, key in potential_dups:
            uncertainties.append({"code": "possible_duplicate_title_key",
                                  "message": "标题+年份相同但存在不同强标识符（DOI/arXiv），未合并为同一版本链",
                                  "severity": "medium",
                                  "detail": {"title_key": key, "record_ids": a + b}})
        gaps.append({"code": "possible_duplicate_unmerged",
                     "message": f"{len(potential_dups)} 组记录标题+年份相同但标识符冲突，保持分开待人工核对",
                     "detail": [a + b for a, b, _k in potential_dups]})

    # 提醒规则：开关 + 上限
    final_alerts = []
    disabled_reason = {"retraction": "retraction_disabled", "correction": "correction_disabled",
                       "version_update": "version_update_disabled"}
    for al in alerts:
        kind = al["kind"]
        allowed = True
        if kind == "retraction" and not rules["include_retractions"]:
            allowed = False
        elif kind == "correction" and not rules["include_corrections"]:
            allowed = False
        elif kind == "version_update" and not rules["include_version_updates"]:
            allowed = False
        if not allowed:
            se = dict(al["suppressed_entry"])
            se["reason"] = disabled_reason.get(kind, "alert_disabled")
            se["details"] = {"rule": f"{kind}_disabled"}
            suppressed.append(se)
            continue
        final_alerts.append(al)
    final_alerts.sort(key=lambda a: (KIND_PRIORITY[a["kind"]],
                                     -(a["date_ts"] if a["date_ts"] is not None else -10**18),
                                     a["chain"]["chain_id"]))
    notifications = []
    max_n = rules["max_per_window"]
    for i, al in enumerate(final_alerts):
        if max_n is not None and len(notifications) >= max_n:
            se = dict(al["suppressed_entry"])
            se["reason"] = "alert_limit"
            se["details"] = {"rule": "max_per_window", "limit": max_n,
                             "would_be_kind": al["kind"]}
            suppressed.append(se)
            continue
        notifications.append(al["notification"])

    # 未产生提醒的链（无窗口记录等）已进 suppressed；把窗口内但被原因抑制的链补进 suppressed 已有。
    # 去重 suppressed（同一链同一原因合并）
    suppressed_sorted = sort_and_dedupe(suppressed)
    # ---- 汇总 ----
    counts = {
        "records_total": len(records_raw),
        "records_usable": len(usable),
        "records_restricted": len(restricted_recs),
        "records_in_window": sum(1 for r in usable if r.get("in_window") is True),
        "chains_total": len(chains_data),
        "new_findings": len(new_findings),
        "version_updates": len(version_updates),
        "retractions": len(retractions),
        "corrections": len(corrections),
        "notifications": len(notifications),
        "suppressed": len(suppressed_sorted),
        "duplicate_records": len(duplicates),
        "late_indexed_old": len(late_indexed),
        "missing_date": len(missing_date_list),
        "not_relevant": count_not_relevant,
    }
    pending_new = [n["record_ids"][0] for n in new_findings if n.get("record_ids")]
    pending_upd = [n["record_ids"][0] for n in version_updates if n.get("record_ids")]
    pending_retr = [n["record_ids"][0] for n in (retractions + corrections) if n.get("record_ids")]
    # 提醒的链集合
    notified_chains = set(n["chain_id"] for n in notifications)
    # ---- 快照 ----
    next_entries = []
    for ch in chains_data:
        recs = ch["records"]
        dates = [r["dt"] for r in recs if r["dt"] is not None]
        entry_vers = sorted((set(r["version_num"] for r in recs if r.get("version_num") is not None) |
                             set(ch.get("seen_versions") or set())))
        entry = {
            "key": ch["chain_id"], "keys": sorted(ch["strong_keys"]),
            "roles": sorted(set(r["role"] for r in recs) | set(ch["seen_roles"])),
            "record_ids": [r["record_id"] for r in recs],
            "title": ch["title"],
            "date": iso(max(dates)) if dates else None,
            "notified": ch["chain_id"] in notified_chains,
        }
        if entry_vers:
            entry["versions"] = entry_vers
        next_entries.append(entry)
    next_entries.sort(key=lambda e: e["key"])
    next_snapshot = {
        "format": "lit_track_snapshot_v1",
        "case_id": cid,
        "window": {"since": iso(w_since), "until": iso(w_until), "timezone": tz_label,
                   "inclusive_end": w_inclusive_end},
        "chain_count": len(next_entries),
        "entries": next_entries,
        "all_keys": sorted(snap["keys"] | set(k for ch in chains_data for k in ch["strong_keys"])),
        "record_ids": sorted(snap["ids"] | set("id:" + r["record_id"] for r in usable)),
        "note": "将此对象作为下一次运行的 previous_snapshot 即可实现增量与幂等。",
    }
    limitations = [
        "离线追踪：仅基于输入提供的语料、订阅配置与本地快照；未执行任何远程数据库/出版商检索，不声明 live remote coverage、全球新颖性或最新出版状态。",
        "窗口内“新”仅指相对给定上一次快照、且出版日期落入固定时间窗 [since, until) 的记录；入库延迟的旧文献按 late_indexed_old 抑制，不当作新增。",
        "去重与版本链基于 DOI/arXiv/PMID/PMCID 规范化（大小写、URL 前缀、arXiv 版本号）与标题+年份（仅用于无强标识符记录）；标识符冲突时不合并，列为疑似重复待核。",
        "预印本→正式版、修订、撤稿、更正的关系仅由记录字段或显式链接判定；未提供链接时不臆测版本链。",
        "缺失日期、仅年份精度、时区缺失或仅年月精度的记录不做新增判定，并记录为缺口/不确定性。",
        "提醒仅写入 result.json 供复核，未向邮件/IM/推送通道发送；下一次增量请把 next_snapshot 作为 previous_snapshot 传入。",
        "受限来源（登录/付费/限流/接口失败）记录不入候选、不展示原文，仅记录 source_access_limited 缺口。",
    ]
    coverage = {
        "window": win_obj,
        "timezone": tz_label,
        "continuity": continuity,
        "materials_parsed": parsed_materials,
        "materials_failed": failed_materials,
        "queries": [{"query_id": q["query_id"], "text": q["text"], "terms": q["terms"],
                     "match": q["match"], "groups": q["groups"]} for q in queries],
        "snapshot_entries": snap["count"],
        "sources": sorted(set(r["source"] for r in usable)),
        "rules": {k: rules[k] for k in ("max_per_window", "include_retractions",
                                        "include_corrections", "include_version_updates",
                                        "dedupe", "channels")},
        "notes": ["所有判断均可在 result.json 中按 record_id 与字段回放。"],
    }
    result_data = {
        "subscription": sub_echo,
        "window": win_obj,
        "queries": coverage["queries"],
        "coverage": coverage,
        "new_findings": new_findings,
        "version_updates": version_updates,
        "retractions": retractions,
        "corrections": corrections,
        "notifications": notifications,
        "suppressed": suppressed_sorted,
        "duplicates": sort_and_dedupe_records(duplicates),
        "late_indexed_old": late_indexed,
        "missing_date": missing_date_list,
        "chains": [chain_public(ch) for ch in chains_data],
        "next_snapshot": next_snapshot,
        "counts": counts,
        "limitations": limitations,
    }
    # 证据记录（claims）
    claims = []
    cnum = [0]

    def add_claim(text, value, evidence, status="supported", unit=""):
        cnum[0] += 1
        claims.append({"claim_id": f"claim-{cnum[0]}", "claim": text, "value": value,
                       "unit": unit, "evidence": evidence, "status": status})

    win_ev = [{"source": "case.json", "field": "window", "value": win_obj}]
    add_claim(f"时间窗 [{win_obj['since']}, {win_obj['until']})（时区 {tz_label}）内扫描记录",
              counts["records_in_window"], win_ev + [{"source": "records", "field": "in_window",
                                                     "value": sorted(r["record_id"] for r in usable
                                                                     if r.get("in_window") is True)}],
              "supported", "records")
    add_claim("新增发现（不在上一快照且落在窗口内）", counts["new_findings"],
              [{"source": "records", "field": "new_findings", "record_ids": pending_new}],
              "supported" if w_complete else "limited", "chains")
    add_claim("版本更新（预印本→正式版/新版本）", counts["version_updates"],
              [{"source": "records", "field": "version_updates", "record_ids": pending_upd}],
              "supported" if w_complete else "limited", "chains")
    add_claim("撤稿/更正状态更新", counts["retractions"] + counts["corrections"],
              [{"source": "records", "field": "retractions/corrections", "record_ids": pending_retr}],
              "supported", "chains")
    add_claim("被抑制（重复/窗口外/无关/超限等）", counts["suppressed"],
              [{"source": "result", "field": "suppressed",
                "value": sorted(set(s["chain_id"] for s in suppressed_sorted))}], "supported", "chains")
    add_claim("提醒条目（仅本地记录，未发送）", counts["notifications"],
              [{"source": "result", "field": "notifications",
                "value": [n["alert_id"] for n in notifications]}], "supported", "alerts")
    add_claim("上一次快照已记录键数量", snap["count"],
              [{"source": "input", "field": "previous_snapshot", "value": snap["count"]}],
              "supported", "entries")
    evidence_records = {
        "type": "claim_evidence_bundle", "case_id": cid,
        "claims": claims,
        "record_evidence": [
            {"record_id": n["record_ids"][0], "chain_id": n["chain_id"],
             "kind": n["kind"], "evidence": n.get("evidence", [])}
            for n in notifications],
        "note": "每条提醒/新增/更新均给出 record_id 与记录字段引文，可按字段回放。",
    }
    change_records = [
        {"change_id": "change-1", "type": "tracking_run",
         "description": "执行固定时间窗增量追踪并生成 result.json",
         "details": {"window": win_obj, "queries": [q["query_id"] for q in queries],
                     "records_total": counts["records_total"],
                     "records_in_window": counts["records_in_window"]}},
        {"change_id": "change-2", "type": "dedupe_and_version_chain",
         "description": "按 DOI/arXiv/PMID/PMCID 规范化与标题+年份归并版本链，并与上一快照比对",
         "details": {"chains": counts["chains_total"], "duplicates": counts["duplicate_records"],
                     "snapshot_entries": snap["count"], "title_merge_groups": len(potential_dups)}},
        {"change_id": "change-3", "type": "alert_rules",
         "description": "应用提醒合并/抑制规则与上限",
         "details": {"rules": coverage["rules"], "notifications": counts["notifications"],
                     "suppressed": counts["suppressed"]}},
        {"change_id": "change-4", "type": "snapshot_state",
         "description": "生成下一次运行可用的 next_snapshot（键集合 + 链状态）",
         "details": {"next_chain_count": len(next_entries),
                     "next_key_count": len(next_snapshot["all_keys"])}},
        {"change_id": "change-5", "type": "delivery",
         "description": "提醒未外发，仅落盘 result.json 供复核",
         "details": {"channels": rules["channels"], "sent": False}},
        {"change_id": "change-6", "type": "contract_binding",
         "description": "保留并绑定题面 output_contract 字段（未绑定字段置 null 并注明）",
         "details": {"shape": contract["shape"], "fields": contract["fields"]}},
    ]
    # ---- 状态 ----
    unbound = []
    if contract["shape"] != "none" and contract.get("note"):
        uncertainties.append({"code": contract["note"],
                              "message": "output_contract 为文本但未解析出字段名",
                              "severity": "medium"})
    if not usable:
        status = "insufficient_evidence"
        gaps.append({"code": "no_records", "message": "输入未提供可用记录，无法形成候选",
                     "detail": None})
    elif unbound or gaps or not w_complete or any(
            isinstance(u, dict) and u.get("severity") in ("medium", "high")
            for u in uncertainties):
        status = "partial"
    elif contract["shape"] == "none":
        status = "partial"
        uncertainties.append({"code": "output_contract_missing",
                              "message": "输入未提供 output_contract；已输出通用字段集合",
                              "severity": "medium"})
    else:
        status = "answered"
    # 不确定性去重
    uncertainties_final = dedupe_uncertainties(uncertainties)

    result_data["evidence"] = evidence_records
    sources_top = sorted({r["source"] for r in usable})
    sources_list = []
    for s in sources_top:
        n = sum(1 for r in usable if r["source"] == s)
        rr = sum(1 for r in restricted_recs if r["source"] == s)
        sources_list.append({"source": s, "records": n, "restricted": rr,
                             "provided_by": "input corpus"})
    summary = build_summary(counts, status, w_since, w_until, tz_label, gaps, unbound,
                            notifications, rules)
    core = {
        "case_id": cid,
        "status": status,
        "result": result_data,
        "claims": claims,
        "uncertainties": uncertainties_final,
        "sources": sources_list,
        "change_records": change_records,
        "summary": summary,
        "gaps": dedupe_gaps(gaps),
        "warnings": warnings,
        "errors": [],
        "window": win_obj,
        "subscription": sub_echo,
        "counts": counts,
        "output_contract_fields": contract["fields"],
        "output_contract_shape": contract["shape"],
        "output_contract_unbound": [],
        "generated_by": "lit_track.py (offline rehearsal; no external delivery)",
    }
    bound, unbound = bind_contract(contract["fields"], core, result_data)
    core["output_contract_unbound"] = unbound
    if unbound:
        uncertainties_final.append({
            "code": "output_contract_field_unbound",
            "message": "契约字段无法从本次离线结果绑定，已置 null 并降级状态",
            "severity": "medium", "detail": unbound})
        if status == "answered":
            core["status"] = "partial"
            status = "partial"
        core["summary"] = build_summary(counts, status, w_since, w_until, tz_label, gaps, unbound,
                                        notifications, rules)
        core["uncertainties"] = dedupe_uncertainties(uncertainties_final)
    # 确保 status 已反映最终判定（input_error 不走这里）
    core["counts"] = counts
    core["result"]["counts"] = counts
    return core, 0


# ----------------------------------------------------------------------------
# 链构建 / 分类辅助
# ----------------------------------------------------------------------------

class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def build_chains(recs, snap, uncertainties, dedupe=True):
    n = len(recs)
    uf = UnionFind(n)
    strong_map = {}
    for r in recs:
        for k in r["strong_keys"]:
            strong_map.setdefault(k, []).append(r["idx"])
    idx_to_pos = {r["idx"]: i for i, r in enumerate(recs)}
    title_merged = set()
    potential = []
    if dedupe:
        for k, idxs in strong_map.items():
            for j in idxs[1:]:
                uf.union(idx_to_pos[idxs[0]], idx_to_pos[j])
        # 关系目标链接（撤稿/更正/版本链显式链接）
        for r in recs:
            for t in r["target_keys"]:
                if t in strong_map:
                    uf.union(idx_to_pos[r["idx"]], idx_to_pos[strong_map[t][0]])
        # 标题+年份
        title_groups = {}
        for r in recs:
            if r["title_key"]:
                title_groups.setdefault(r["title_key"], []).append(r["idx"])
        for tk, idxs in title_groups.items():
            if len(idxs) < 2:
                continue
            roots = {}
            for i in idxs:
                roots.setdefault(uf.find(idx_to_pos[i]), []).append(i)
            root_list = list(roots)
            strong_roots = [rt for rt in root_list
                            if any(recs[idx_to_pos[i]]["strong_keys"] for i in roots[rt])]
            if len(strong_roots) == 1:
                base_root = strong_roots[0]
                base_idx = roots[base_root][0]
                for rt in root_list:
                    if rt == base_root:
                        continue
                    for i in roots[rt]:
                        uf.union(idx_to_pos[base_idx], idx_to_pos[i])
                        title_merged.add(i)
            elif len(strong_roots) == 0 and len(root_list) > 1:
                base_idx = roots[root_list[0]][0]
                for rt in root_list[1:]:
                    for i in roots[rt]:
                        uf.union(idx_to_pos[base_idx], idx_to_pos[i])
                        title_merged.add(i)
                title_merged.update(roots[root_list[0]])
            elif len(strong_roots) > 1:
                for a in range(len(strong_roots)):
                    for b in range(a + 1, len(strong_roots)):
                        ia = sorted(roots[strong_roots[a]])
                        ib = sorted(roots[strong_roots[b]])
                        potential.append(([recs[idx_to_pos[i]]["record_id"] for i in ia],
                                          [recs[idx_to_pos[i]]["record_id"] for i in ib], tk))
    # 分组
    groups = {}
    for i, r in enumerate(recs):
        groups.setdefault(uf.find(i), []).append(r)
    chains = []
    seen_keys = snap["keys"]
    seen_ids = snap["ids"]
    for root, grecs in groups.items():
        grecs_sorted = sorted(grecs, key=lambda r: (ROLE_RANK.get(r["role"], 9),
                                                     r["dt"] or datetime.max.replace(tzinfo=timezone.utc),
                                                     r["record_id"]))
        chain_strong = set()
        for r in grecs_sorted:
            chain_strong.update(r["strong_keys"])
        chain_keys = set(chain_strong)
        for r in grecs_sorted:
            if r["title_key"]:
                chain_keys.add(r["title_key"])
        primary = ""
        for r in grecs_sorted:
            if r["doi"]:
                primary = "doi:" + r["doi"]
                break
        if not primary:
            for r in grecs_sorted:
                if r["arxiv"]:
                    primary = "arxiv:" + r["arxiv"]
                    break
        if not primary:
            for r in grecs_sorted:
                if r["pmid"]:
                    primary = "pmid:" + r["pmid"]
                    break
        if not primary:
            for r in grecs_sorted:
                if r["pmcid"]:
                    primary = "pmcid:" + r["pmcid"]
                    break
        if not primary:
            for r in grecs_sorted:
                if r["title_key"]:
                    primary = r["title_key"]
                    break
        if not primary:
            primary = "id:" + grecs_sorted[0]["record_id"]
        title = ""
        for r in grecs_sorted:
            if r["role"] == "published" and r["title"]:
                title = r["title"]
                break
        if not title:
            for r in grecs_sorted:
                if r["role"] not in ("retraction", "correction") and r["title"]:
                    title = r["title"]
                    break
        if not title:
            title = grecs_sorted[0]["title"]
        known = bool(chain_keys & seen_keys) or any(("id:" + r["record_id"]) in seen_ids
                                                    for r in grecs_sorted)
        seen_roles = set()
        seen_versions = set()
        chain_id_keys = {"id:" + r["record_id"] for r in grecs_sorted}
        rec_by_id = {r["record_id"]: r for r in grecs_sorted}
        # 仅依据快照条目判定“上次已见”的版本角色；缺失角色时回退到同 record_id 的当前角色
        for sp in snap["parsed"]:
            if any(k in chain_keys for k in sp["keys"]) or any(k in chain_id_keys for k in sp["keys"]):
                cand_roles = sp.get("roles") or ([sp["role"]] if sp.get("role") else [])
                for role in cand_roles:
                    if role and role not in ("other", "preprint", "published", "revision"):
                        role = "published"
                    if role and role != "other":
                        seen_roles.add(role)
                if not cand_roles and sp.get("record_id") and sp["record_id"] in rec_by_id:
                    seen_roles.add(rec_by_id[sp["record_id"]]["role"])
                for vn in sp.get("versions") or []:
                    seen_versions.add(vn)
        merged_title_only = any(r["idx"] in title_merged for r in grecs_sorted)
        ch = {
            "chain_id": primary,
            "key": primary,
            "keys": sorted(chain_keys | ({"id:" + r["record_id"] for r in grecs_sorted})),
            "strong_keys": sorted(chain_strong),
            "title": title,
            "records": grecs_sorted,
            "known": known,
            "seen_roles": seen_roles,
            "seen_versions": seen_versions,
            "merged_by_title_only": merged_title_only,
            "roles": sorted(set(r["role"] for r in grecs_sorted)),
            "doi": next((r["doi"] for r in grecs_sorted if r["doi"]), ""),
            "arxiv": next((r["arxiv"] for r in grecs_sorted if r["arxiv"]), ""),
        }
        if merged_title_only:
            no_strong = [r["record_id"] for r in grecs_sorted if not r["strong_keys"]]
            if no_strong:
                uncertainties.append({
                    "code": "merged_by_title_only",
                    "message": "部分无标识符记录仅按标题+年份合并进版本链（存在误合并可能）",
                    "severity": "medium", "detail": {"chain": primary, "records": no_strong}})
        chains.append(ch)
    # dedupe=False 时，多个未合并链可能共享同一个 primary，需保证 chain_id 唯一
    if not dedupe:
        cid_counts = {}
        for ch in chains:
            cid_counts[ch["chain_id"]] = cid_counts.get(ch["chain_id"], 0) + 1
        for ch in chains:
            if cid_counts[ch["chain_id"]] > 1:
                rid = ch["records"][0]["record_id"]
                new_cid = f"{ch['chain_id']}#rec:{rid}"
                ch["chain_id"] = new_cid
                ch["key"] = new_cid
    chains.sort(key=lambda c: c["chain_id"])
    return chains, potential


def choose_canonical(recs):
    def score(r):
        completeness = sum(1 for v in (r["title"], r["doi"], r["arxiv"], r["pmid"], r["dt"],
                                       r["abstract"], r["authors"], r["venue"]) if not is_blank(v))
        return (ROLE_RANK.get(r["role"], 9),
                -completeness,
                SOURCE_RANK.get(r["source"].lower(), 20),
                r["record_id"])
    return sorted(recs, key=score)[0]


def record_brief(r, reason):
    return {"record_id": r["record_id"], "reason": reason, "title": r["title"],
            "doi": r["doi"], "arxiv": r["arxiv"], "date": iso(r["dt"]),
            "source": r["source"], "role": r["role"]}


def chain_brief(ch, recs):
    return {"chain_id": ch["chain_id"], "key": ch["chain_id"], "title": ch["title"],
            "record_ids": [r["record_id"] for r in recs],
            "doi": ch["doi"], "arxiv": ch["arxiv"]}


def suppressed_entry(ch, reason, recs, detail):
    return {"reason": reason, "chain_id": ch["chain_id"], "key": ch["chain_id"],
            "title": ch["title"], "record_ids": [r["record_id"] for r in recs],
            "details": detail}


def same_role_dups(all_recs, role_recs, canon):
    out = []
    for r in role_recs:
        if r is canon:
            continue
        out.append(record_brief(r, "duplicate_record"))
    return out


def extra_in_window_suppressed(ch, in_window, used, reason):
    used_ids = set(r["record_id"] for r in used)
    rest = [r for r in in_window if r["record_id"] not in used_ids]
    if not rest:
        return []
    return [{"reason": reason, "chain_id": ch["chain_id"], "key": ch["chain_id"],
             "title": ch["title"], "record_ids": [r["record_id"] for r in rest],
             "details": "同链其他窗口内记录已由更高优先级条目覆盖"}]


def base_item(ch, canon, recs, kind, **extra):
    d = {
        "chain_id": ch["chain_id"], "key": ch["chain_id"], "kind": kind,
        "title": ch["title"], "record_ids": [canon["record_id"]],
        "chain_record_ids": [r["record_id"] for r in recs],
        "doi": canon["doi"] or ch["doi"], "arxiv": canon["arxiv"] or ch["arxiv"],
        "date": iso(canon["dt"]), "version_role": canon["role"],
        "source": canon["source"],
        "matched_terms": canon.get("matched_terms", []),
        "matched_queries": canon.get("matched_queries", []),
        "seen_before": ch["known"],
        "merged_by_title_only": ch["merged_by_title_only"],
        "evidence": record_evidence(canon),
    }
    d.update(extra)
    return d


def record_evidence(r, extra_fields=None):
    ev = []
    for field, val in (("title", r["title"]), ("date", r["date_raw"]), ("doi", r["doi_raw"]),
                       ("arxiv", r["arxiv_raw"]), ("source", r["source"]),
                       ("type", r["type"]), ("version", r["version"])):
        if not is_blank(val):
            ev.append({"record_id": r["record_id"], "field": field, "quote": sstr(val)})
    if r.get("matched_terms"):
        ev.append({"record_id": r["record_id"], "field": "matched_terms",
                   "quote": ", ".join(r["matched_terms"]),
                   "queries": r.get("matched_queries", [])})
    if extra_fields:
        for field, val in extra_fields.items():
            if not is_blank(val):
                ev.append({"record_id": r["record_id"], "field": field, "quote": sstr(val)})
    if r["index_raw"]:
        ev.append({"record_id": r["record_id"], "field": "indexed_date",
                   "quote": r["index_raw"]})
    return ev


def new_finding_item(ch, canon, recs):
    return base_item(ch, canon, recs, "new_finding",
                     reason="不在上一次快照中且出版日期落入当前窗口",
                     summary="新增发现：" + ch["title"])


def update_item(ch, canon, recs, kind, subtype=None, target_ids=None, target_unknown=False):
    d = base_item(ch, canon, recs, kind,
                  reason=("撤稿状态更新" if kind == "retraction" else
                          "更正/勘误更新" if kind == "correction" else "已有版本链上的新版本/正式版"),
                  summary=ch["title"])
    if subtype:
        d["subtype"] = subtype
    if target_ids is not None:
        d["target_record_ids"] = target_ids
    if target_unknown:
        d["target_unknown"] = True
    return d


def make_alert(ch, canon, kind, recs, item, target_ids=None):
    ev = list(item.get("evidence", []))
    if target_ids:
        for tid in target_ids:
            ev.append({"record_id": tid, "field": "target_of_update",
                       "quote": item.get("title", "")})
    notification = {
        "alert_id": f"alert-{kind}:{ch['chain_id']}",
        "kind": kind,
        "chain_id": ch["chain_id"],
        "dedupe_key": f"{kind}:{ch['chain_id']}",
        "title": ch["title"],
        "record_ids": item["record_ids"],
        "chain_record_ids": item["chain_record_ids"],
        "target_record_ids": target_ids or [],
        "doi": item.get("doi", ""),
        "arxiv": item.get("arxiv", ""),
        "date": item.get("date"),
        "version_role": item.get("version_role"),
        "reason": item.get("reason"),
        "matched_terms": item.get("matched_terms", []),
        "matched_queries": item.get("matched_queries", []),
        "evidence": ev,
        "delivery": {"channel": "local_result_only", "sent": False,
                     "note": "离线演练：仅写入 result.json，未向任何外部通道推送"},
    }
    date_ts = canon["dt"].timestamp() if canon["dt"] is not None else None
    se = {"reason": "alert_limit", "chain_id": ch["chain_id"], "key": ch["chain_id"],
          "title": ch["title"], "record_ids": item["record_ids"], "details": {}}
    return {"kind": kind, "chain": ch, "date_ts": date_ts, "notification": notification,
            "suppressed_entry": se}


def chain_public(ch):
    recs = ch["records"]
    dates = [r["dt"] for r in recs if r["dt"] is not None]
    return {
        "chain_id": ch["chain_id"], "key": ch["chain_id"], "title": ch["title"],
        "keys": ch["keys"], "strong_keys": ch["strong_keys"],
        "record_ids": [r["record_id"] for r in recs],
        "roles": ch["roles"],
        "records": [{"record_id": r["record_id"], "role": r["role"], "doi": r["doi"],
                     "arxiv": r["arxiv"], "pmid": r["pmid"], "date": iso(r["dt"]),
                     "date_precision": r["precision"], "source": r["source"],
                     "in_window": r.get("in_window"),
                     "title": r["title"]} for r in recs],
        "merged_by_title_only": ch["merged_by_title_only"],
        "known_before": ch["known"],
        "seen_roles": sorted(ch["seen_roles"]),
        "date_range": [iso(min(dates)) if dates else None, iso(max(dates)) if dates else None],
    }


def sort_and_dedupe(items):
    seen = {}
    out = []
    for it in items:
        k = (it.get("chain_id"), it.get("reason"))
        if k in seen:
            continue
        seen[k] = True
        out.append(it)
    out.sort(key=lambda x: (x.get("chain_id", ""), x.get("reason", "")))
    return out


def sort_and_dedupe_records(items):
    seen = set()
    out = []
    for it in items:
        k = (it.get("record_id"), it.get("reason"))
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    out.sort(key=lambda x: (x.get("record_id", ""), x.get("reason", "")))
    return out


def dedupe_uncertainties(items):
    seen = set()
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        k = (it.get("code"), sstr(it.get("detail")))
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    out.sort(key=lambda x: (x.get("code", ""), sstr(x.get("detail"))))
    return out


def dedupe_gaps(items):
    seen = set()
    out = []
    for g in items:
        k = (g.get("code"), sstr(g.get("detail")))
        if k in seen:
            continue
        seen.add(k)
        out.append(g)
    out.sort(key=lambda x: (x.get("code", ""), sstr(x.get("detail"))))
    return out


def build_summary(counts, status, w_since, w_until, tz_label, gaps, unbound, notifications, rules):
    parts = []
    if w_since is not None or w_until is not None:
        parts.append(f"窗口 [{iso(w_since)}, {iso(w_until)})（时区 {tz_label}）")
    else:
        parts.append("未提供完整时间窗")
    parts.append(f"输入记录 {counts.get('records_total', 0)} 条（可用 {counts.get('records_usable', 0)}，"
                 f"受限 {counts.get('records_restricted', 0)}），窗口内 {counts.get('records_in_window', 0)} 条")
    parts.append(f"新增 {counts.get('new_findings', 0)}，版本更新 {counts.get('version_updates', 0)}，"
                 f"撤稿 {counts.get('retractions', 0)}，更正 {counts.get('corrections', 0)}，"
                 f"提醒 {counts.get('notifications', 0)}，抑制 {counts.get('suppressed', 0)}")
    if gaps:
        parts.append("缺口：" + "；".join(sorted(set(g.get("code", "") for g in gaps))[:8]))
    if unbound:
        parts.append("契约未绑定字段：" + ", ".join(unbound))
    parts.append(f"状态：{status}")
    return "。".join(parts) + "。"


# ----------------------------------------------------------------------------
# 命令行
# ----------------------------------------------------------------------------

def load_case(path):
    if not os.path.exists(path):
        raise ValueError(f"输入文件不存在：{path}")
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("case.json 顶层必须是对象（dict）")
    return data


def cmd_inspect(args):
    try:
        case = load_case(args.input)
    except Exception as e:
        print(json.dumps({"error": str(e), "status": "input_error"}, ensure_ascii=False, indent=2))
        return 2
    input_dir = args.input_dir or os.path.dirname(os.path.abspath(args.input))
    cid = case_id_of(case)
    recs, snaps, subs, contract, gaps, parsed, failed, warnings = collect_inputs(case, input_dir)
    windows_raw = extract_windows(case, subs)
    out = {
        "case_id": cid,
        "output_contract_shape": contract["shape"],
        "output_contract_fields": contract["fields"],
        "records": len(recs),
        "snapshot_entries": len(snaps),
        "subscriptions": len(subs),
        "queries": build_queries(subs, case),
        "window_raw": windows_raw,
        "alert_rules_raw": {k: v for k, v in extract_alert_rules(case, subs).items() if k != "raw"},
        "materials_parsed": parsed,
        "materials_failed": failed,
        "gaps": gaps,
        "warnings": warnings,
        "notes": ["inspect 只读，不生成提醒或状态判定。"],
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")
    else:
        print(text)
    return 0


def cmd_track(args):
    try:
        case = load_case(args.input)
    except Exception as e:
        case = None
        err = str(e)
    if case is None:
        core = error_result(None, err)
    else:
        input_dir = args.input_dir or os.path.dirname(os.path.abspath(args.input))
        core, rc = analyze(case, input_dir)
        if rc != 0:
            outdir = Path(args.outdir or input_dir)
            core2 = core
            if outdir:
                outdir.mkdir(parents=True, exist_ok=True)
                (outdir / "result.json").write_text(
                    json.dumps(core2, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
            print(json.dumps(core2, ensure_ascii=False, indent=2))
            return rc
    outdir = Path(args.outdir or ".")
    outdir.mkdir(parents=True, exist_ok=True)
    result_path = outdir / "result.json"
    result_path.write_text(json.dumps(core, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    if args.snapshot_out:
        ns = (core.get("result") or {}).get("next_snapshot")
        if ns is not None:
            Path(args.snapshot_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.snapshot_out).write_text(
                json.dumps(ns, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    if not args.quiet:
        print(json.dumps({"out": str(result_path.resolve()), "status": core.get("status"),
                          "counts": core.get("counts")}, ensure_ascii=False))
    return 2 if core.get("status") == "input_error" else 0


def cmd_validate(args):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from validate_output import validate_result, load_json
    try:
        result = load_json(args.result)
    except Exception as e:
        print(json.dumps({"valid": False, "errors": [f"无法读取 result.json：{e}"],
                          "warnings": []}, ensure_ascii=False, indent=2))
        return 1
    case = None
    input_dir = None
    if args.input:
        try:
            case = load_case(args.input)
            input_dir = args.input_dir or os.path.dirname(os.path.abspath(args.input))
        except Exception as e:
            print(json.dumps({"valid": False, "errors": [f"无法读取输入：{e}"],
                              "warnings": []}, ensure_ascii=False, indent=2))
            return 1
    report = validate_result(result, case=case, input_dir=input_dir, strict=args.strict)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("valid") else 1


def build_parser():
    p = argparse.ArgumentParser(description="离线文献增量追踪（lit_track）")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("inspect", help="读取输入并输出摘要")
    pi.add_argument("--input", required=True)
    pi.add_argument("--input-dir", default=None)
    pi.add_argument("--out", default=None)
    pi.set_defaults(func=cmd_inspect)
    pt = sub.add_parser("track", help="执行追踪并写 result.json")
    pt.add_argument("--input", required=True)
    pt.add_argument("--input-dir", default=None)
    pt.add_argument("--outdir", default=None)
    pt.add_argument("--snapshot-out", default=None)
    pt.add_argument("--quiet", action="store_true")
    pt.set_defaults(func=cmd_track)
    pv = sub.add_parser("validate", help="校验 result.json")
    pv.add_argument("--result", required=True)
    pv.add_argument("--input", default=None)
    pv.add_argument("--input-dir", default=None)
    pv.add_argument("--strict", action="store_true")
    pv.set_defaults(func=cmd_validate)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
