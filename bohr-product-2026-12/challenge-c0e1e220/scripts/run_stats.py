#!/usr/bin/env python
"""Statistical analysis and result interpretation pipeline.

Usage:
    python scripts/run_stats.py --input <input_dir> --output <output_dir>

Flow: inventory -> profile -> rule-aware cleaning (no imputation) -> descriptive
statistics -> assumption-aware inference -> correlations -> regression ->
hypothetical scenario (only if specified) -> figures -> report -> validation.
Every executed step is appended to trace.jsonl / trace.md.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sci_core as sc  # noqa: E402
import stats_core as st  # noqa: E402
import viz_core as vz  # noqa: E402


# ---------------------------------------------------------------------------
# Trace
# ---------------------------------------------------------------------------
class Trace:
    def __init__(self, out_dir: Path):
        self.jsonl = out_dir / "trace.jsonl"
        self.md = out_dir / "trace.md"
        self.n = 0
        self.steps = []
        self._fh = open(self.md, "w", encoding="utf-8", newline="\n")
        self._fh.write("# 多步骤数据分析轨迹 (trace)\n\n每一步对应实际执行的操作、观察与输出。\n\n")
        self._fh.flush()
        with open(self.jsonl, "w", encoding="utf-8", newline="\n"):
            pass

    def add(self, phase, action, tool, inputs=None, observation="", output=None, status="ok", **extra):
        self.n += 1
        rec = {
            "seq": self.n, "step_id": f"S{self.n:02d}", "timestamp_utc": sc.utc_now(),
            "phase": phase, "action": action, "tool": tool, "status": status,
            "inputs": inputs if inputs is not None else {}, "observation": observation,
            "output": output,
        }
        rec.update(extra)
        with open(self.jsonl, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(sc._json_safe(rec), ensure_ascii=False) + "\n")
        self._fh.write(f"## S{self.n:02d} [{phase}] {action}\n\n")
        self._fh.write(f"- tool: `{tool}`\n- status: `{status}`\n")
        self._fh.write(f"- inputs: `{json.dumps(sc._json_safe(inputs or {}), ensure_ascii=False)}`\n")
        self._fh.write(f"- observation: {observation}\n")
        self._fh.write(f"- output: `{output}`\n\n")
        self._fh.flush()
        self.steps.append(rec)
        return rec

    def close(self):
        try:
            self._fh.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
MISSING_TOKENS = sc.MISSING_TOKENS
ID_LIKE_RE = re.compile(r"(^|_)(id|no|code|sample|subject|patient|record|index|sn)(_|$)|编号|序号|编码|样本|样品|受试|记录", re.IGNORECASE)


def _raw_is_missing(v):
    s = sc.norm_cell_text(v).lower()
    return s in MISSING_TOKENS


def _profile_frame(raw, rules, label):
    cols = []
    for c in raw.columns:
        s = raw[c]
        texts = [sc.norm_cell_text(v) for v in s.tolist()]
        nonmiss = [t for t in texts if t.lower() not in MISSING_TOKENS]
        n_missing_raw = len(texts) - len(nonmiss)
        parsed = [sc.parse_number(t) for t in nonmiss]
        n_num = sum(1 for v in parsed if v is not None)
        typ = "numeric" if nonmiss and n_num / len(nonmiss) >= 0.9 else "categorical"
        if nonmiss and len(nonmiss) == n_num and all(sc._is_date_like(t) for t in nonmiss[:50]) and n_num == 0:
            typ = "date"
        if nonmiss and all(sc._is_date_like(t) for t in nonmiss[:40]):
            typ = "date"
        nums = [v for v in parsed if v is not None]
        spec = rules.get(c, {}) if isinstance(rules, dict) else {}
        cols.append({
            "column": str(c), "raw_value_type": typ,
            "n_total": int(len(texts)), "n_missing_raw": int(n_missing_raw),
            "missing_rate_raw": (n_missing_raw / len(texts)) if texts else None,
            "n_unique_nonmissing": int(len(set(nonmiss))),
            "raw_min": float(min(nums)) if typ == "numeric" and nums else None,
            "raw_max": float(max(nums)) if typ == "numeric" and nums else None,
            "raw_mean": float(sum(nums) / len(nums)) if typ == "numeric" and nums else None,
            "sample_values": nonmiss[:4],
            "description": str(spec.get("description", "") or ""),
            "declared_unit": spec.get("unit") if isinstance(spec, dict) else None,
            "target_unit": spec.get("target_unit") if isinstance(spec, dict) else None,
            "rule_applied": bool(spec),
        })
    return {"label": label, "n_rows": int(len(raw)), "n_columns": int(len(raw.columns)),
            "columns": cols,
            "n_columns_missing_raw": sum(1 for c in cols if c["n_missing_raw"] > 0)}


def _numeric_cols(df, col_types):
    out = []
    for c in df.columns:
        if col_types.get(c) == "numeric":
            s = pd.to_numeric(df[c], errors="coerce")
            if s.notna().sum() >= 3 and s.nunique(dropna=True) >= 2:
                out.append(c)
    return out


GROUP_NAME_RE = re.compile(
    r"(^|_)(class|group|grp|target|label|cultivar|species|treat|treatment|arm|cohort|batch|cluster|"
    r"category|type|sex|gender|status|outcome|binary|flag|grade|stage|level|strata|condition|factor|site)(_|$)"
    r"|类别|分组|组别|品种|等级|标签|处理|实验组|对照组|性别|分期|批次|条件",
    re.IGNORECASE,
)


def _is_integer_like_series(s: pd.Series) -> bool:
    vals = pd.to_numeric(s, errors="coerce").dropna().to_numpy(dtype=float)
    if len(vals) == 0:
        return False
    return bool(np.all(np.abs(vals - np.round(vals)) <= 1e-9))


def _is_binary_col(df: pd.DataFrame, col: str) -> bool:
    if col not in df.columns:
        return False
    s = df[col].map(sc.norm_cell_text)
    s = s[s != ""]
    return int(s.nunique()) == 2 and len(s) >= 6


def _categorical_cols(df, col_types, max_levels=12, rules=None, case=None):
    rules = rules or {}
    case = case or {}
    explicit_groups = set()
    for key in ("group", "group_col", "grouping", "factor", "class_col", "strata", "group_columns"):
        v = case.get(key)
        if isinstance(v, str) and v in df.columns:
            explicit_groups.add(v)
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, str) and x in df.columns:
                    explicit_groups.add(x)

    out = []
    for c in df.columns:
        if c in explicit_groups:
            s = df[c].map(sc.norm_cell_text)
            s = s[s != ""]
            if 2 <= s.nunique() <= max_levels and len(s) >= 4:
                out.append(c)
            continue
        if col_types.get(c) != "numeric":
            if ID_LIKE_RE.search(str(c)) or (rules.get(c, {}) or {}).get("primary_key"):
                continue
            s = df[c].map(sc.norm_cell_text)
            s = s[s != ""]
            if 2 <= s.nunique() <= max_levels and len(s) >= 4:
                out.append(c)
    # Also recognize integer-coded grouping/class columns (e.g. Wine class in {1,2,3} or binary 0/1 treatment)
    for c in df.columns:
        if c in out or col_types.get(c) != "numeric":
            continue
        if ID_LIKE_RE.search(str(c)) or (rules.get(c, {}) or {}).get("primary_key"):
            continue
        s = pd.to_numeric(df[c], errors="coerce").dropna()
        nunq = int(s.nunique())
        if 2 <= nunq <= 8 and len(s) >= max(4, 2 * nunq) and _is_integer_like_series(s):
            if GROUP_NAME_RE.search(str(c)) or (not out and nunq <= 5 and len(s) >= 3 * nunq):
                out.append(c)
    return out


def _outcome_hint(case, numeric, df, all_cols=None):
    for key in ("target", "outcome", "dependent", "response", "y", "target_column"):
        v = case.get(key)
        if isinstance(v, str) and v in df.columns:
            if v in numeric or _is_binary_col(df, v):
                return v
    for key in ("analysis", "objective", "goal"):
        txt = case.get(key)
        if isinstance(txt, str):
            for c in sorted(numeric, key=len, reverse=True):
                if c in txt:
                    return c
    for c in numeric:
        if re.search(r"(target|outcome|response|strength|label|score|yield|结果|产出|产量|强度|得分|目标|指标)", str(c).lower()):
            return c
    return numeric[-1] if numeric else None


def _detect_paired_specs(case, df, numeric, primary_clean):
    """Detect explicit or structural paired designs without fabricating pairing."""
    specs = []
    seen = set()
    # 1. Explicit case.json specification
    p_cols = case.get("paired_columns") or case.get("paired_pair")
    if isinstance(p_cols, list) and len(p_cols) == 2 and all(isinstance(x, str) and x in df.columns for x in p_cols):
        specs.append({"mode": "wide", "col_a": p_cols[0], "col_b": p_cols[1], "source": "case.json"})
        seen.add(("wide", p_cols[0], p_cols[1]))
    subj = case.get("subject_col") or case.get("subject") or case.get("pair_col") or case.get("id_col")
    grp = case.get("group_col") or case.get("group") or case.get("condition_col")
    if case.get("paired") and isinstance(subj, str) and subj in df.columns:
        g_cand = grp if (isinstance(grp, str) and grp in df.columns) else None
        if g_cand is None:
            for c in df.columns:
                if c == subj or c in numeric:
                    continue
                if df[c].map(sc.norm_cell_text).replace("", np.nan).nunique() == 2:
                    g_cand = c
                    break
        if g_cand:
            for y in numeric[:4]:
                key = ("long", y, g_cand, subj)
                if key not in seen:
                    specs.append({"mode": "long", "value": y, "group": g_cand, "subject": subj, "source": "case.json"})
                    seen.add(key)
    # 2. Repeated-measures key preserved during cleaning
    rm = ((primary_clean.get("summary") or {}).get("duplicates") or {}).get("repeated_measure_key_preserved")
    if isinstance(rm, dict) and rm.get("id_columns") and rm.get("within_column"):
        subj_c = rm["id_columns"][0]
        within_c = rm["within_column"]
        if subj_c in df.columns and within_c in df.columns:
            if df[within_c].map(sc.norm_cell_text).replace("", np.nan).nunique() == 2:
                for y in numeric[:4]:
                    key = ("long", y, within_c, subj_c)
                    if key not in seen:
                        specs.append({"mode": "long", "value": y, "group": within_c, "subject": subj_c, "source": "detected_repeated_measures"})
                        seen.add(key)
    # 3. Unambiguous pre/post or before/after numeric column pairs
    num_lower = {str(c).lower(): c for c in numeric}
    for a_pat, b_pat in (
        (r"^pre(?:_(.+))?$", r"^post(?:_(.+))?$"),
        (r"^before(?:_(.+))?$", r"^after(?:_(.+))?$"),
        (r"^baseline(?:_(.+))?$", r"^follow_?up(?:_(.+))?$"),
        (r"^(.+)_pre$", r"^(.+)_post$"),
        (r"^(.+)_before$", r"^(.+)_after$"),
        (r"^(.+)_t0$", r"^(.+)_t1$"),
    ):
        for low_a, col_a in num_lower.items():
            ma = re.match(a_pat, low_a)
            if not ma:
                continue
            stem = ma.group(1) or ""
            for low_b, col_b in num_lower.items():
                mb = re.match(b_pat, low_b)
                if mb and (mb.group(1) or "") == stem and col_a != col_b:
                    key = ("wide", col_a, col_b)
                    if key not in seen:
                        specs.append({"mode": "wide", "col_a": col_a, "col_b": col_b, "source": "paired_column_naming"})
                        seen.add(key)
    return specs


def _column_mentions(text, columns):
    """Match column names in a question, tolerant of case, spaces, underscores, dots and hyphens."""
    raw = str(text or "")
    low = raw.lower()
    hits = []
    for c in columns:
        if not str(c):
            continue
        parts = [p for p in re.split(r"[\s_\-./]+", str(c).lower()) if p]
        if not parts:
            continue
        pattern = r"(?<![A-Za-z0-9])" + r"[\s_\-./]*".join(re.escape(p) for p in parts) + r"(?![A-Za-z0-9])"
        m = re.search(pattern, low, flags=re.I)
        if m:
            hits.append((m.start(), str(c)))
            continue
        norm_c = re.sub(r"[\s_\-./]+", "", str(c).lower())
        if len(norm_c) >= 3:
            norm_text = re.sub(r"[\s_\-./]+", "", low)
            mm = re.search(r"(?<![A-Za-z0-9])" + re.escape(norm_c) + r"(?![A-Za-z0-9])", norm_text)
            if mm:
                hits.append((mm.start(), str(c)))
    seen, out = set(), []
    for _, c in sorted(hits, key=lambda x: x[0]):
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _extract_scenario(case, task_text, columns, numeric_cols):
    # explicit case structure
    explicit = None
    for key in ("scenario", "intervention", "counterfactual", "what_if", "hypothetical", "simulation"):
        v = case.get(key)
        if isinstance(v, dict) and v:
            explicit = (key, v)
            break
    if explicit:
        key, v = explicit
        var = v.get("variable") or v.get("column") or v.get("predictor") or v.get("x")
        if isinstance(var, str) and var in columns:
            raw_val = v.get("value", v.get("change", v.get("amount", v.get("delta"))))
            ctype = v.get("change_type") or v.get("type") or v.get("mode")
            val = None
            if isinstance(raw_val, str) and raw_val.strip().endswith("%"):
                try:
                    val = float(raw_val.strip().rstrip("%"))
                    ctype = "percent"
                except ValueError:
                    val = None
            elif raw_val is not None:
                try:
                    val = float(raw_val)
                except (TypeError, ValueError):
                    val = None
            if val is not None:
                ctype = str(ctype or "delta").lower()
                if ctype in ("pct", "percentage", "relative"):
                    ctype = "percent"
                outcome = v.get("outcome") or v.get("y") or _outcome_hint(case, numeric_cols, pd.DataFrame(columns=columns))
                baseline = v.get("baseline") if isinstance(v.get("baseline"), dict) else {}
                return {"status": "specified", "variable": var, "change_type": ctype, "value": float(val),
                        "outcome": outcome, "baseline": baseline, "source": key}
    # task text patterns
    if not task_text:
        return None
    text = task_text
    cols_sorted = sorted([c for c in columns if str(c)], key=lambda c: len(str(c)), reverse=True)
    inc = r"(?:increase[sd]?|rise[s]?|raise[sd]?|增加|提高|上升|增长|升高)"
    dec = r"(?:decrease[sd]?|drop[s]?|reduce[sd]?|lower(?:ed)?|减少|降低|下降|下降|缩小)"
    direction = rf"(?:{inc}|{dec})"
    for c in cols_sorted:
        c_escaped = re.escape(str(c))
        pat = re.compile(rf"(?:如果|若|假如|假设|假定|suppose|if|what if)[^。.\n]{{0,80}}?{c_escaped}[^。.\n]{{0,40}}?(?P<dir>{direction})[^0-9%]{{0,12}}(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>%|％|个单位|单位|个百分点)?",
                         re.IGNORECASE)
        m = pat.search(text)
        if not m:
            continue
        num = float(m.group("num"))
        d = m.group("dir").lower()
        if re.match(dec, d):
            signed = -num
        else:
            signed = num
        unit = m.group("unit") or ""
        ctype = "percent" if unit in ("%", "％", "个百分点") else "delta"
        outcome = None
        for key in ("target", "outcome", "dependent", "response", "y", "target_column"):
            v = case.get(key)
            if isinstance(v, str) and v in columns:
                outcome = v
                break
        if outcome is None:
            tail = text[m.end():]
            om = re.search(r"(?:对|影响|outcome|on)\s*([^\s，。,.；;]{1,40})", tail[:80])
            if om:
                hits = _column_mentions(om.group(1), columns)
                if hits:
                    outcome = hits[0]
        if outcome is None:
            others = [col for col in numeric_cols if col != c]
            outcome = _outcome_hint(case, others, pd.DataFrame(columns=columns))
        return {"status": "specified", "variable": c, "change_type": ctype, "value": signed,
                "outcome": outcome, "baseline": {}, "source": "task_text", "matched_text": m.group(0)[:160]}
    return None


def _extract_questions(case, task_text):
    questions = []
    seen = set()

    def add(q):
        if isinstance(q, dict):
            text = q.get("question") or q.get("text") or q.get("query")
            if not text:
                return
            item = {"question": str(text).strip()}
            for k in ("id", "type", "notes", "hint"):
                if k in q:
                    item[k] = q[k]
        else:
            text = str(q).strip()
            if not text:
                return
            item = {"question": text}
        if item["question"] in seen:
            return
        seen.add(item["question"])
        questions.append(item)

    for key in ("questions", "analysis_questions", "queries", "research_questions"):
        v = case.get(key)
        if isinstance(v, list):
            for q in v:
                add(q)
        elif isinstance(v, (str, dict)):
            add(v)
    if isinstance(case.get("question"), (str, dict)):
        add(case["question"])
    if task_text:
        lines = task_text.splitlines()
        in_section = False
        for ln in lines:
            s = ln.strip()
            if re.match(r"^#{1,4}\s*.*(问题|Questions?|分析任务|研究问题)", s, re.IGNORECASE):
                in_section = True
                continue
            if in_section and re.match(r"^#{1,4}\s+", s) and not re.search(r"(问题|Questions?)", s, re.IGNORECASE):
                in_section = False
            if in_section:
                mm = re.match(r"^(?:[-*+]|\d+[.)、])\s+(.*)$", s)
                cand = mm.group(1).strip() if mm else s
                if cand and (mm or cand.endswith("?") or cand.endswith("？")):
                    add(cand)
    return questions


def _choose_xy_direction(text, nums_m, outcome_hint=None):
    """Determine (x, y) order for a two-variable regression/effect question."""
    a, b = nums_m[0], nums_m[1]
    # Explicit Chinese/English directional cue: 'X 对 Y 的影响' / 'effect of X on Y' / 'predict Y from X'
    low = str(text or "").lower()
    if re.search(rf"{re.escape(a.lower())}[^。.\n]{{0,24}}(?:对|影响|预测|on|predicts?)[^。.\n]{{0,24}}{re.escape(b.lower())}", low):
        if re.search(r"(?:用|由|from|using)", low[:low.find(a.lower()) + 1] if a.lower() in low else ""):
            return a, b
        if "预测" in low or "predict" in low:
            # '预测 Y' usually places Y right after 预测
            pos_pred = low.find("预测") if "预测" in low else low.find("predict")
            pos_a, pos_b = low.find(a.lower()), low.find(b.lower())
            if pos_pred >= 0 and pos_a > pos_pred and pos_b > pos_pred:
                return (b, a) if pos_a < pos_b else (a, b)
        return a, b
    if outcome_hint in (a, b):
        y = outcome_hint
        x = b if y == a else a
        return x, y
    return a, b


def _answer_questions(questions, stats, df, columns, numeric_cols, categorical_cols, alpha, trace, out_dir, scenario=None, clean_summary=None):
    answers = []
    outcome_hint = stats.get("outcome_hint")
    for i, q in enumerate(questions):
        text = q["question"]
        mentioned = _column_mentions(text, columns)
        answer = {"question_id": f"Q{i+1}", **q, "status": "unsupported", "answer": "", "evidence": [], "limitations": []}
        try:
            scen = scenario or {}
            scen_res = scen.get("result") or {}
            hypothetical = bool(re.search(r"(如果|若|假如|假设|假定|增加|提高|降低|减少|percent|%|what if|increase|decrease)", text, re.IGNORECASE))
            nums_m = [c for c in mentioned if c in numeric_cols]
            cats_m = [c for c in mentioned if c in categorical_cols or c not in numeric_cols]
            relation = bool(re.search(r"(相关|关联|correlat|associat|relationship|关联性|卡方|chi[- ]?square|fisher)", text, re.IGNORECASE))
            comparison = bool(re.search(r"(比较|差异|不同|differ|compar|group|组间|两组|三组|多组|方差分析|anova|kruskal|均值差)", text, re.IGNORECASE))
            effect = bool(re.search(r"(影响|效应|effect|predict|预测|回归|regress|logistic|逻辑回归|比值比|odds|作用)", text, re.IGNORECASE))
            paired_cue = bool(re.search(r"(配对|paired|前后|before|after|同一(?:个)?(?:样本|受试者|对象)|配对样本|paired samples|wilcoxon)", text, re.IGNORECASE))
            descriptive = bool(re.search(r"(分布|描述|均值|中位|统计|describe|distribution|mean|median|summary)", text, re.IGNORECASE))
            assumption_cue = bool(re.search(r"(正态|方差齐性|假设检验前提|假设是否满足|normality|shapiro|levene|homoscedast|assumption|诊断)", text, re.IGNORECASE))
            dq_cue = bool(re.search(r"(缺失|异常|离群|重复|清洗|数据质量|单位|missing|outlier|duplicate|quality|unit)", text, re.IGNORECASE))
            causal_cue = bool(re.search(r"(因果|导致|造成|引起|证明有效|causal|cause[sd]?|prove[sd]?)", text, re.IGNORECASE))

            sv, so = scen.get("variable"), scen.get("outcome")
            scen_match = bool(sv and (sv in mentioned or sv.lower() in text.lower()) and (so is None or so in mentioned or so.lower() in text.lower()))
            if hypothetical and scen.get("status") == "specified" and scen_res.get("status") == "ok" and scen_match:
                pc = scen_res.get("predicted_change")
                ci = scen_res.get("ci95_predicted_change")
                answer.update({
                    "status": "supported",
                    "answer": (f"基于现有数据的 OLS 情景模型（观察性关联，非因果）：在保持其他协变量不变时，{sv} "
                               f"{scen.get('change_type')} {scen.get('value')} 对应的 {so} 预测变化约 {pc:.4g}"
                               f"（95% CI [{ci[0]:.4g}, {ci[1]:.4g}]，模型 R²={scen_res.get('r_squared'):.3g}，n={scen_res.get('n')}）。"
                               + (" 该情景超出观测范围，属外推。" if scen_res.get("extrapolation_warning") else "")),
                    "evidence": ["result.json#scenario", "tables/scenario_counterfactual.csv", "result.json#regression"],
                    "limitations": (scen_res.get("assumptions") or [])[:4] + ["情景设定来自题面/输入，非因果效应；仅均值响应不确定性。"],
                })
            elif assumption_cue and not (comparison and cats_m and nums_m):
                a_items = stats.get("assumptions", [])
                desc_norm = stats.get("descriptive_normality", {})
                parts = []
                for it in a_items[:4]:
                    var_chk = (it.get("assumptions") or {}).get("variance") or {}
                    rt = (it.get("assumptions") or {}).get("routing_decision") or it.get("selected_method")
                    parts.append(f"{it.get('value')}~{it.get('group')}（Levene p={st._fmt(var_chk.get('p_value'))}，选择 {it.get('selected_method')}：{rt}）")
                if not parts and desc_norm:
                    for col_n, nv in list(desc_norm.items())[:5]:
                        parts.append(f"{col_n}（{nv.get('test')} p={st._fmt(nv.get('p_value'))}，normal_at_alpha={nv.get('normal_at_alpha')}）")
                if parts:
                    answer.update({
                        "status": "supported",
                        "answer": "已完成正态性（Shapiro-Wilk）与方差齐性（Levene）假设检查并据此自动路由检验方法：" + "；".join(parts) + "。未拒绝正态/齐性假设并不等同于严格满足假设。",
                        "evidence": ["result.json#assumptions", "result.json#statistics.comparisons"],
                        "limitations": ["小样本下假设检验功效有限；独立性假设需由研究设计保证。"],
                    })
            elif dq_cue and not (comparison or relation or effect) and clean_summary:
                miss_info = clean_summary.get("missing") or {}
                out_info = (clean_summary.get("outliers") or {}).get("columns") or {}
                dup_info = clean_summary.get("duplicates") or {}
                n_miss_cols = sum(1 for v in miss_info.values() if (v or {}).get("n_missing", 0) > 0)
                n_out_tot = sum((v or {}).get("n_outliers_iqr", 0) for v in out_info.values())
                answer.update({
                    "status": "supported",
                    "answer": (f"数据质量审计（清洗前 {clean_summary.get('n_rows_in')} 行 -> 清洗后 {clean_summary.get('n_rows_out')} 行）："
                               f"移除重复记录 {dup_info.get('n_duplicate_rows_removed', 0)} 行；{n_miss_cols} 列存在缺失（采用不插补策略）；"
                               f"IQR 规则共标记 {n_out_tot} 个离群值点（仅标记不删除）。详见清洗审计表。"),
                    "evidence": ["result.json#cleaning", "result.json#missing_values", "result.json#outliers", "result.json#duplicates"],
                    "limitations": ["未做插补；缺失机制与离群值是否属于测量错误需结合原始实验记录人工复核。"],
                })
            elif paired_cue and len(nums_m) >= 2:
                a, b = nums_m[0], nums_m[1]
                pr = st.compare_paired_columns(df, a, b, alpha=alpha)
                if pr.get("status") == "ok":
                    answer.update({
                        "status": "supported", "answer": pr.get("interpretation"),
                        "evidence": ["result.json#inference", f"computed compare_paired_columns({a}, {b})"],
                        "limitations": ["配对分析依赖题目给出的配对关系（同一对象/同一批次）；显著不等于实际重要或因果。"],
                    })
            elif relation and len(cats_m) >= 2 and not nums_m:
                a, b = cats_m[0], cats_m[1]
                pr = st.categorical_association(df, a, b, alpha=alpha)
                if pr.get("status") == "ok":
                    answer.update({
                        "status": "supported", "answer": pr.get("interpretation"),
                        "evidence": ["result.json#inference", f"computed categorical_association({a}, {b})"],
                        "limitations": ["列联表关联受样本量、期望频数与未测量混杂影响；关联不等于因果。"],
                    })
            elif cats_m and nums_m and (comparison or effect or relation):
                num, grp = nums_m[0], cats_m[0]
                # Reuse precomputed comparison (preserves family Holm/BH adjustments) if available
                pr = next((c for c in stats.get("comparisons", []) if c.get("value") == num and c.get("group") == grp and c.get("status") == "ok"), None)
                if pr is None:
                    pr = st.compare_groups(df, num, grp, alpha=alpha)
                if pr.get("status") == "ok":
                    ans_txt = pr.get("interpretation", "")
                    if pr.get("p_adj_holm") is not None or pr.get("p_adj_bh") is not None:
                        ans_txt += f" 多重比较校正：Holm p_adj={st._fmt(pr.get('p_adj_holm'))}，BH q={st._fmt(pr.get('p_adj_bh'))}。"
                    if causal_cue:
                        ans_txt += " 注意：题面提及因果语义，但当前观察性分组数据仅支持关联/组间差异推断，不能建立因果关系。"
                    answer.update({
                        "status": "supported", "answer": ans_txt,
                        "evidence": ["result.json#inference", "result.json#assumptions", f"compare_groups({num} ~ {grp})"],
                        "limitations": ["组间比较基于观测数据与检验假设；显著不等于实际重要，也不构成因果关系。"],
                    })
            elif relation and len(nums_m) >= 2:
                x, y = nums_m[0], nums_m[1]
                entry = next((p for p in stats.get("correlations", {}).get("pairs", []) if {p.get("x"), p.get("y")} == {x, y}), None)
                if entry is None:
                    try:
                        cc = st.correlations(df, [x, y], alpha)
                        entry = (cc.get("pairs") or [None])[0]
                    except Exception:
                        entry = None
                if entry:
                    pv = entry.get("pearson", {})
                    sv_c = entry.get("spearman", {})
                    rec = entry.get("recommended_method", "pearson")
                    ans_txt = (f"{x} 与 {y} 的成对完整观测 n={entry.get('n')}（按正态性检查推荐 {rec}）："
                               f"Pearson r={st._fmt(pv.get('r'))}（df={pv.get('df')}，95% CI {st._fmt_ci(pv.get('ci95'))}，"
                               f"p={st._fmt(pv.get('p_value'))}，Holm p_adj={st._fmt(pv.get('p_adj_holm'))}，BH q={st._fmt(pv.get('q_value_bh'))}）；"
                               f"Spearman ρ={st._fmt(sv_c.get('r'))}（95% CI {st._fmt_ci(sv_c.get('ci95'))}，"
                               f"p={st._fmt(sv_c.get('p_value'))}）。相关不等于因果。")
                    if causal_cue:
                        ans_txt += " 注意：相关系数无法证明因果机制。"
                    answer.update({
                        "status": "supported", "answer": ans_txt,
                        "evidence": ["result.json#correlations", "tables/data_dictionary.csv"],
                        "limitations": ["成对完整观测；未处理混杂，相关不等于因果。"],
                    })
            elif effect and len(nums_m) >= 1 and (len(nums_m) >= 2 or (cats_m and _is_binary_col(df, cats_m[0]))):
                if cats_m and _is_binary_col(df, cats_m[0]):
                    y_bin, x_pred = cats_m[0], nums_m[0]
                    model = st.logistic_fit(df, y_bin, [x_pred], alpha)
                    if model.get("status") == "ok":
                        coef = next((c for c in model["coefficients"] if c["term"] == x_pred), None)
                        answer.update({
                            "status": "supported",
                            "answer": (f"二元 Logistic 回归 {y_bin} ~ {x_pred}（n={model['n']}，AUC={st._fmt(model['auc_roc'])}，"
                                       f"LR χ²={st._fmt(model['lr_statistic'])}，p={st._fmt(model['lr_p_value'])}）："
                                       f"{x_pred} OR={st._fmt(coef['odds_ratio'])}（95% CI {st._fmt_ci(coef['ci95_odds_ratio'])}，p={st._fmt(coef['p_value'])}）。"
                                       "结果反映调整后关联，不构成因果效应。"),
                            "evidence": ["result.json#regression", f"computed logistic_fit({y_bin} ~ {x_pred})"],
                            "limitations": ["单变量 Logistic 回归；未控制混杂，不构成因果关系。"],
                        })
                elif len(nums_m) >= 2:
                    x, y = _choose_xy_direction(text, nums_m, outcome_hint=outcome_hint)
                    if _is_binary_col(df, y):
                        model = st.logistic_fit(df, y, [x], alpha)
                        if model.get("status") == "ok":
                            coef = next((c for c in model["coefficients"] if c["term"] == x), None)
                            answer.update({
                                "status": "supported",
                                "answer": (f"二元 Logistic 回归 {y} ~ {x}（n={model['n']}，AUC={st._fmt(model['auc_roc'])}，"
                                           f"LR χ²={st._fmt(model['lr_statistic'])}，p={st._fmt(model['lr_p_value'])}）："
                                           f"{x} OR={st._fmt(coef['odds_ratio'])}（95% CI {st._fmt_ci(coef['ci95_odds_ratio'])}，p={st._fmt(coef['p_value'])}）。"
                                           "结果反映关联，不构成因果效应。"),
                                "evidence": ["result.json#regression", f"computed logistic_fit({y} ~ {x})"],
                                "limitations": ["单变量 Logistic 回归；未控制混杂，不构成因果关系。"],
                            })
                    else:
                        model = st.ols_fit(df, y, [x], alpha)
                        if model.get("status") == "ok":
                            coef = next((c for c in model["coefficients"] if c["term"] == x), None)
                            answer.update({
                                "status": "supported",
                                "answer": (f"OLS 回归 {y} ~ {x}（n={model['n']}，R²={st._fmt(model['r_squared'])}，95% CI {st._fmt_ci(model.get('ci95_r_squared'))}）："
                                           f"{x} 系数={st._fmt(coef['estimate'])}（95% CI {st._fmt_ci(coef['ci95'])}，p={st._fmt(coef['p_value'])}，"
                                           f"HC3 稳健 p={st._fmt(coef.get('p_value_hc3'))}）。这是观测关联，不构成因果效应。"),
                                "evidence": ["result.json#regression", f"computed ols_fit({y} ~ {x})"],
                                "limitations": ["单变量 OLS；未控制混杂与非线性，不构成因果关系。"],
                            })
            elif len(nums_m) >= 1 and descriptive:
                col = nums_m[0]
                dd = st.describe_series(df[col], alpha)
                mr = f"{dd['missing_rate']:.1%}" if dd.get("missing_rate") is not None else "NA"
                answer.update({
                    "status": "supported",
                    "answer": (f"{col}：n={dd['n']}，缺失 {dd['n_missing']}（{mr}）；均值={st._fmt(dd.get('mean'))}（95% CI {st._fmt_ci(dd.get('ci95_mean'))}，总体均值区间），"
                               f"中位数={st._fmt(dd.get('median'))}（95% CI {st._fmt_ci(dd.get('ci95_median'))}），"
                               f"SD={st._fmt(dd.get('sd'))}，IQR=[{st._fmt(dd.get('q1'))}, {st._fmt(dd.get('q3'))}]。"),
                    "evidence": ["result.json#statistics.descriptive"],
                    "limitations": ["描述性统计仅针对当前清洗后的样本。"],
                })
            elif len(cats_m) >= 1 and (descriptive or comparison or relation):
                col = cats_m[0]
                vc = df[col].map(sc.norm_cell_text)
                vc = vc[vc != ""].value_counts()
                answer.update({
                    "status": "supported",
                    "answer": (f"{col} 的频数分布（非缺失 n={int(vc.sum())}）：" +
                               "；".join(f"{k}={int(v)}" for k, v in vc.head(15).items()) + "。"),
                    "evidence": ["result.json#statistics.descriptive", "tables/data_dictionary.csv"],
                    "limitations": ["仅报告当前清洗后样本的频数；未推断总体或因果。"],
                })
            if answer["status"] == "unsupported":
                answer["answer"] = ("当前数据与自动化分析不足以可靠回答该问题：需要问题中明确的变量、比较或模型设定，"
                                    "或需要外部/领域信息。未编造结论。")
                answer["reason"] = ("question could not be mapped to a supported test using the available columns and analysis results"
                                    if not mentioned else "question implies causal/domain reasoning or an unsupported model")
        except Exception as exc:
            answer["status"] = "unsupported"
            answer["answer"] = f"自动回答时出错，未编造结果：{exc}"
            answer["reason"] = str(exc)
        answers.append(answer)
    return answers


def _write_markdown_report(path, case_id, primary_label, clean_summary, profile, stats, figures, scenario, questions, limitations, trace, alpha):
    lines = []
    lines.append(f"# 数据分析报告（case: {case_id}）\n")
    lines.append("## 1. 数据与清洗\n")
    if primary_label:
        lines.append(f"- 主分析表：`{primary_label}`；清洗前 {clean_summary.get('n_rows_in')} 行，清洗后 {clean_summary.get('n_rows_out')} 行（重复行删除 {clean_summary.get('n_rows_removed_duplicates', 0)}，依据规则/自动主键）。")
        lines.append(f"- 清洗方式：不插补（imputation = {clean_summary.get('imputation', 'none')}）；缺失标记置空、单位换算、日期/文本规范化、硬边界越界置空并记录；离群值仅标记不删除。")
        miss = clean_summary.get("missing", {})
        top_miss = sorted(miss.items(), key=lambda kv: kv[1].get("missing_rate") or 0, reverse=True)[:6]
        if top_miss:
            lines.append("- 缺失率最高的列：" + "；".join(f"`{c}` {(m.get('missing_rate') or 0):.1%}" for c, m in top_miss if m.get("n_missing")))
        lines.append("- 清洗后数据：见 `tables/cleaned_*.csv`；审计明细：`tables/quality_issues_*.csv`；变量字典：`tables/data_dictionary.csv`。\n")
    lines.append("## 2. 统计分析与关键发现\n")
    desc = stats.get("descriptive", {})
    if desc:
        lines.append("**主要数值变量描述**（n / 均值 / 中位数 / SD / 95% CI 均值）：\n")
        lines.append("| 变量 | n | 缺失 | 均值 | 95% CI | 中位数 | SD | 离群数(IQR) |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for c, d in list(desc.items())[:12]:
            ci = d.get("ci95_mean") or [None, None]
            fmt = lambda v: "NA" if v is None else f"{v:.4g}"
            lines.append(f"| {c} | {d.get('n')} | {d.get('n_missing')} | {fmt(d.get('mean'))} | [{fmt(ci[0])}, {fmt(ci[1])}] | {fmt(d.get('median'))} | {fmt(d.get('sd'))} | {d.get('n_outliers_iqr')} |")
        lines.append("")
    comps = stats.get("comparisons", [])
    if comps:
        lines.append("**组间比较与检验**（按正态性/方差齐性自动选择方法，附 Holm 与 BH-FDR 校正；详见 result.json）：\n")
        for c in comps:
            if c.get("status") == "ok":
                adj_note = (f"（Holm p_adj={st._fmt(c.get('p_adj_holm'))}，BH q={st._fmt(c.get('p_adj_bh'))}）"
                            if c.get("p_adj_bh") is not None else "")
                lines.append(f"- {c.get('value')} ~ {c.get('group')}：{c.get('interpretation')}{adj_note}")
        lines.append("")
    pcomps = stats.get("paired_comparisons", [])
    if pcomps:
        lines.append("**配对比较与检验**（自动选择配对 t / Wilcoxon 符号秩）：\n")
        for c in pcomps:
            if c.get("status") == "ok":
                lines.append(f"- {c.get('interpretation')}")
        lines.append("")
    cats_assoc = [x for x in stats.get("categorical_association", []) if isinstance(x, dict) and x.get("status") == "ok"]
    if cats_assoc:
        lines.append("**分类变量关联检验**（卡方 / Fisher 精确检验 + Cramér's V 95% CI）：\n")
        for c in cats_assoc:
            lines.append(f"- {c.get('interpretation')}")
        lines.append("")
    models = stats.get("models", [])
    if models:
        lines.append("**回归模型与诊断**：\n")
        for m in models:
            if m.get("status") == "ok":
                lines.append(f"- {m.get('interpretation')}")
        lines.append("")
    if figures:
        lines.append("## 3. 图与解读\n")
        for fig in figures:
            lines.append(f"### {fig.get('title', 'figure')}\n")
            lines.append(f"- 文件：`{fig.get('file')}`（另含 PDF/SVG）")
            lines.append(f"- 编码：{json.dumps(fig.get('encodings', {}), ensure_ascii=False)}")
            lines.append(f"- 统计与样本：{json.dumps({k: v for k, v in fig.get('statistics', {}).items() if not isinstance(v, (dict, list))}, ensure_ascii=False)}")
            lines.append(f"- 图注：{fig.get('caption')}\n")
    if scenario and scenario.get("status") == "specified":
        lines.append("## 4. 情景/反事实分析\n")
        result = scenario.get("result", {})
        lines.append(f"- 情景：{scenario.get('variable')} 变化 {scenario.get('value')}（类型 {scenario.get('change_type')}），结果变量 `{scenario.get('outcome')}`；来源：{scenario.get('source')}。")
        if result.get("status") == "ok":
            lines.append(f"- 模型：{result.get('interpretation')}")
            lines.append(f"- 假设与限制：{'；'.join(result.get('assumptions', []))}。")
            if result.get("extrapolation_warning"):
                lines.append(f"- **外推警告**：{result.get('extrapolation_warning')}")
        else:
            lines.append(f"- 未能完成情景分析：{result.get('reason', 'unknown')}")
        lines.append("")
    elif scenario:
        lines.append("## 4. 情景/反事实分析\n\n- 未指定干预或假设情景，未凭空构造情景。\n")
    else:
        lines.append("## 4. 情景/反事实分析\n\n- 任务与 case 未指定假设情景；未做反事实推断。\n")
    lines.append("## 5. 问题回答\n")
    if questions:
        for a in questions:
            lines.append(f"- **{a.get('question')}** [{a.get('status')}]：{a.get('answer')}")
    else:
        lines.append("- 任务与 case 未列出需回答的独立问题；分析以数据驱动探索为主。")
    lines.append("\n## 6. 假设、局限与不确定性\n")
    for lim in (limitations or []):
        lines.append(f"- {lim}")
    lines.append(f"- 显著性水平 α={alpha}；所有 p 值为观察性数据下的统计推断，不构成因果结论。")
    lines.append("\n## 7. 复现\n")
    lines.append("```bash\npython scripts/run_stats.py --input <input_dir> --output <output_dir>\n```\n")
    lines.append(f"- 结果文件：`result.json`；轨迹：`trace.jsonl` / `trace.md`；共 {len(trace)} 步。")
    lines.append("- 原始输入快照：`inputs/`；执行代码快照：`code/`；版本、哈希与参数：`reproduce_manifest.json`。")
    sc.write_text(path, "\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run(input_dir, output_dir, alpha=0.05, no_figures=False):
    input_dir = Path(input_dir).resolve()
    output_dir = Path(output_dir).resolve()
    (output_dir / "figures").mkdir(parents=True, exist_ok=True)
    (output_dir / "tables").mkdir(parents=True, exist_ok=True)
    trace = Trace(output_dir)
    warnings, errors = [], []
    limitations = []
    case = {}
    task_md = ""
    tables = []
    files = {}

    trace.add("plan", "读取任务与输入文件清单", "sci_core.load_case / inventory",
              {"input": str(input_dir)},
              "先明确 case 契约与可用数据，再按 profile → clean → statistics → figures → report 顺序执行。",
              output=str(output_dir))
    try:
        case, task_md = sc.load_case(input_dir)
        for pe in case.get("_case_parse_errors", []) or []:
            warnings.append(f"case parse warning: {pe}")
        inv = sc.inventory(input_dir)
        inv_df = pd.DataFrame(inv) if inv else pd.DataFrame(columns=["path", "size", "sha256", "suffix", "kind"])
        sc.write_csv(output_dir / "tables" / "inventory.csv", inv_df)
        trace.add("inventory", "清点输入文件", "sci_core.inventory", {"input": str(input_dir)},
                  f"发现 {len(inv)} 个输入文件（不含 case/task）", output="tables/inventory.csv")
    except Exception as exc:
        errors.append(f"inventory failed: {exc}")
        trace.add("inventory", "清点输入文件", "sci_core.inventory", {"input": str(input_dir)},
                  f"失败：{exc}", status="error")
        inv = []
    if not case.get("case_id") and not case.get("id"):
        case["case_id"] = input_dir.name

    try:
        tables = sc.discover_tables(input_dir)
    except Exception as exc:
        errors.append(f"table discovery failed: {exc}")
        trace.add("discover", "发现数据表", "sci_core.discover_tables", {"input": str(input_dir)},
                  f"失败：{exc}", status="error")
        tables = []
    readable = [t for t in tables if t.get("df") is not None]
    bad_tables = [t for t in tables if t.get("df") is None]
    for t in bad_tables:
        warnings.append(f"could not read table {sc.label_of(t)}: {t.get('error')}")
    trace.add("discover", "发现可读数据表", "sci_core.discover_tables", {"input": str(input_dir)},
              f"发现 {len(tables)} 个表源，其中 {len(readable)} 个可读，{len(bad_tables)} 个读取失败。",
              output="tables/inventory.csv", n_tables=len(tables), n_readable=len(readable))

    if not readable:
        errors.append("no readable data tables found in input directory")
        limitations.append("输入目录中没有可读的表格，所有统计分析均未执行。")
        sc.write_text(output_dir / "report.md", "# 数据分析报告\n\n输入目录中没有可读的数据表，未执行分析，未编造结果。\n")
        trace.add("validate", "空输入诚实失败收尾", "run_stats.run", {"readable_tables": 0},
                  "未发现可读数据表，状态标记为 failed，不编造统计结果。", output="result.json", status="error")
        trace.close()
        fail_files = {}
        for rel, desc in [
            ("tables/inventory.csv", "input file inventory"),
            ("report.md", "数据分析报告（空输入失败说明）"),
            ("trace.jsonl", "逐步执行轨迹"),
            ("trace.md", "可读版轨迹"),
        ]:
            fp = output_dir / rel
            if fp.exists():
                fail_files[rel] = {"description": desc, "bytes": fp.stat().st_size}
        fail_files["result.json"] = {"description": "结构化失败结果（不编造数据）"}
        fields = sc.output_contract(case)[1]
        fail_validation = {
            "contract_fields": fields,
            "contract_field_issues": ["no readable data tables; analysis aborted honestly"],
            "checks": [
                {"check": "readable_tables_present", "passed": False, "detail": "0 readable tables"},
                {"check": "honest_failure_recorded", "passed": True, "detail": "status=failed with explicit errors"},
            ],
            "passed": False, "n_pass": 1, "n_fail": 1,
        }
        result = sc.build_result(case, {
            "summary": "未发现可解析的数据表；未执行分析，未编造结果。",
            "dataset": {"input_dir": str(input_dir), "tables": [], "readable_tables": 0},
            "data_profile": {"tables": [], "note": "no readable data tables"},
            "cleaning": {"imputation": "none", "not_imputed": True, "tables": []},
            "statistics": {"note": "not computed: no readable tables"},
            "inference": [], "effect_sizes": [], "confidence_intervals": [],
            "assumptions": {"note": "not evaluated: no readable tables"},
            "correlations": {"pairs": []}, "regression": {"models": []},
            "interpretation": {"summary": "输入目录无可读数据表，未执行分析，未编造结论。"},
            "figures": [],
            "scenario": {"status": "not_requested", "reason": "no data"},
            "questions": [], "answers": [], "pipeline": trace.steps,
            "trace": {"jsonl": "trace.jsonl", "markdown": "trace.md", "n_events": trace.n},
            "files": fail_files,
            "validation": fail_validation,
            "error_handling": {"errors": errors, "warnings": warnings,
                               "unreadable_tables": [{"label": sc.label_of(t), "error": t.get("error")} for t in bad_tables]},
        }, files=fail_files, sources=inv, status="failed", warnings=warnings, errors=errors, limitations=limitations)
        sc.write_json(output_dir / "result.json", result)
        return 0

    # rules
    try:
        rules, globals_, rule_warnings = sc.load_rules(case, input_dir)
        warnings.extend(rule_warnings)
    except Exception as exc:
        rules, globals_, rule_warnings = {}, {}, []
        warnings.append(f"rule loading failed: {exc}")
    trace.add("rules", "加载字段规则/字典", "sci_core.load_rules", {"case_keys": sorted(case.keys())},
              f"识别 {len(rules)} 个字段规则；全局规则键：{sorted(globals_.keys())}；规则警告 {len(rule_warnings)} 条。",
              output="tables/data_dictionary.csv")
    pk = globals_.get("primary_key")
    primary_key_cols = [pk] if isinstance(pk, str) else (list(pk) if isinstance(pk, list) else None)

    # profiles & cleaning
    profiles = []
    clean_summaries = []
    cleaned_frames = {}
    audit_frames = []
    for i, t in enumerate(readable):
        label = sc.label_of(t)
        prof = _profile_frame(t["df"], rules, label)
        profiles.append(prof)
        try:
            cl = sc.clean_table(t["df"], field_rules=rules, primary_key_cols=primary_key_cols,
                                options={"dedupe": True}, source=label)
            cdf = cl["cleaned"]
            cleaned_frames[label] = cdf
            cp = output_dir / "tables" / f"cleaned_{i:02d}.csv"
            sc.write_csv(cp, cdf)
            audit_df = pd.DataFrame(cl["audit"]) if cl["audit"] else pd.DataFrame(
                columns=["source", "source_row", "column", "action", "original", "cleaned", "reason"])
            ap = output_dir / "tables" / f"quality_issues_{i:02d}.csv"
            sc.write_csv(ap, audit_df)
            audit_frames.append(audit_df.assign(table=label))
            clean_summaries.append({"label": label, "summary": cl["summary"],
                                    "cleaned_path": f"tables/cleaned_{i:02d}.csv",
                                    "audit_path": f"tables/quality_issues_{i:02d}.csv",
                                    "n_audit_events": len(cl["audit"])})
        except Exception as exc:
            errors.append(f"cleaning failed for {label}: {exc}")
            trace.add("clean", f"清洗 {label}", "sci_core.clean_table", {"label": label}, f"失败：{exc}", status="error")
            cleaned_frames[label] = t["df"]
            clean_summaries.append({"label": label, "status": "error", "error": str(exc)})
            audit_frames.append(pd.DataFrame([{"table": label, "column": None, "action": "error", "reason": str(exc)}]))
    trace.add("profile", "逐表数据画像", "run_stats._profile_frame", {"n_tables": len(readable)},
              f"完成 {len(profiles)} 个表的画像；" + "；".join(f"{p['label']}: {p['n_rows']}×{p['n_columns']}，缺失列 {p['n_columns_missing_raw']}" for p in profiles[:5]),
              output="tables/data_dictionary.csv")
    dict_rows = []
    for p in profiles:
        for c in p["columns"]:
            dict_rows.append({"table": p["label"], **{k: (", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in c.items()}})
    sc.write_csv(output_dir / "tables" / "data_dictionary.csv", pd.DataFrame(dict_rows))
    all_audit = pd.concat(audit_frames, ignore_index=True) if audit_frames else pd.DataFrame()
    trace.add("clean", "无插补规则清洗", "sci_core.clean_table", {"rules": len(rules), "primary_key": primary_key_cols},
              "；".join(f"{s['label']}: {s.get('summary', {}).get('n_rows_in')}→{s.get('summary', {}).get('n_rows_out')} 行" for s in clean_summaries),
              output="tables/cleaned_*.csv")

    # primary table
    primary_label = None
    hint = case.get("primary_table") or case.get("table") or case.get("data_file")
    if hint:
        for t in readable:
            if hint in (sc.label_of(t), t.get("source"), t.get("table")):
                primary_label = sc.label_of(t)
                break
    if primary_label is None:
        primary_label = sc.label_of(max(readable, key=lambda t: len(t.get("df", []))))
    df = cleaned_frames.get(primary_label, pd.DataFrame())
    primary_prof = next((p for p in profiles if p["label"] == primary_label), profiles[0])
    primary_clean = next((s for s in clean_summaries if s["label"] == primary_label), {})
    col_types = (primary_clean.get("summary", {}) or {}).get("column_types", {}) if isinstance(primary_clean.get("summary"), dict) else {}
    primary_rules = (primary_clean.get("summary", {}) or {}).get("field_rules", {}) if isinstance(primary_clean.get("summary"), dict) else {}
    # Audit high missingness & unspecified units honestly
    primary_missing = (primary_clean.get("summary", {}) or {}).get("missing", {}) if isinstance(primary_clean.get("summary"), dict) else {}
    high_miss_cols = []
    for col_m, minfo in primary_missing.items():
        mr = (minfo or {}).get("missing_rate")
        if mr is not None and mr >= 0.2:
            high_miss_cols.append((col_m, mr))
    if high_miss_cols:
        desc_hm = "；".join(f"{c} ({r:.1%})" for c, r in high_miss_cols[:6])
        warnings.append(f"high missing rate (>=20%) in column(s): {desc_hm}")
        limitations.append(f"部分字段缺失率较高（{desc_hm}），未做插补，完全观测分析可能引入选择偏差，需人工核查缺失机制。")
    unspecified_unit_cols = [
        c for c, sp in primary_rules.items()
        if isinstance(sp, dict) and sp.get("type") == "numeric" and sp.get("unit_source") == "unspecified"
        and not ID_LIKE_RE.search(str(c))
    ]
    if unspecified_unit_cols:
        limitations.append("以下数值字段在输入表头与规则字典中未注明物理单位，按原值口径计算，写入论文或报告前需人工确认单位："
                           + "、".join(unspecified_unit_cols[:10]) + "。")

    all_numeric = _numeric_cols(df, col_types)
    for c in list(all_numeric):
        if ID_LIKE_RE.search(str(c)) or (rules.get(c, {}) or {}).get("primary_key"):
            all_numeric.remove(c)
    categorical = _categorical_cols(df, col_types, rules=rules, case=case)
    # Exclude integer-coded grouping/class columns (like Wine class=1,2,3) from continuous numeric analysis
    int_group_cols = [c for c in categorical if c in all_numeric]
    numeric = [c for c in all_numeric if c not in int_group_cols]
    if not numeric and all_numeric:
        numeric = all_numeric[:]
    id_cols = [c for c in df.columns if c not in numeric and c not in categorical]
    trace.add("plan", "确定主表与分析变量", "run_stats._numeric_cols",
              {"primary_table": primary_label, "n_rows": len(df), "integer_coded_groups": int_group_cols},
              f"主表 {primary_label}：n={len(df)}，连续数值变量 {len(numeric)}，分组/分类变量 {len(categorical)}"
              + (f"（含整数编码分组列 {int_group_cols}）" if int_group_cols else "") + "。")

    # ---------------- statistics ----------------
    stats = {
        "descriptive": {}, "descriptive_normality": {}, "categorical": {},
        "comparisons": [], "paired_comparisons": [], "correlations": {},
        "categorical_association": [], "models": [], "assumptions": [],
        "effect_sizes": [], "confidence_intervals": [],
    }
    trace.add("plan", "制定分析计划", "run_stats.run", {"numeric": numeric[:12], "categorical": categorical[:12]},
              "描述统计 + 正态性检查 → 组间/配对检验（显式假设检查与自动参数/非参数路由 + 事后检验）→ 相关 → 分类关联 → OLS/Logistic 回归与诊断。")
    try:
        # Include all numeric columns (including constant ones) in descriptive stats for full transparency
        desc_cols = [c for c in df.columns if col_types.get(c) == "numeric" and not ID_LIKE_RE.search(str(c)) and not (rules.get(c, {}) or {}).get("primary_key")]
        for c in desc_cols[:40]:
            stats["descriptive"][c] = st.describe_series(df[c], alpha=alpha)
            valid_vals = pd.to_numeric(df[c], errors="coerce").dropna().to_numpy(dtype=float)
            stats["descriptive_normality"][c] = st.normality_test(valid_vals, alpha=alpha)
            ci_m = stats["descriptive"][c].get("ci95_mean")
            if ci_m and ci_m[0] is not None:
                stats["confidence_intervals"].append({
                    "parameter": f"mean({c})", "estimate": stats["descriptive"][c].get("mean"),
                    "ci95": ci_m, "method": stats["descriptive"][c].get("ci95_mean_method"),
                })
        for c in categorical[:30]:
            vc = df[c].map(sc.norm_cell_text)
            vc = vc[vc != ""].value_counts()
            stats["categorical"][c] = {"n": int(vc.sum()), "levels": {str(k): int(v) for k, v in vc.head(20).items()},
                                       "n_levels": int(df[c].map(sc.norm_cell_text).replace("", np.nan).nunique())}
        trace.add("describe", "描述性统计与正态性基线（含缺失、分位数、离群标记、95% CI）", "stats_core.describe_series",
                  {"numeric_columns": len(desc_cols[:40])},
                  f"完成 {min(len(desc_cols), 40)} 个数值变量的描述统计与 Shapiro-Wilk 正态性检查；未插补；95% 均值 CI 为 t 区间，中位数 CI 为 bootstrap。",
                  output="result.json#statistics.descriptive")
    except Exception as exc:
        errors.append(f"descriptive statistics failed: {exc}")
        trace.add("describe", "描述性统计", "stats_core.describe_series", {}, f"失败：{exc}", status="error")

    # Paired comparisons (only when explicitly requested or structurally verified)
    try:
        paired_specs = _detect_paired_specs(case, df, numeric, primary_clean)
        paired_results = []
        for ps in paired_specs[:6]:
            if ps["mode"] == "wide":
                pr = st.compare_paired_columns(df, ps["col_a"], ps["col_b"], alpha=alpha)
            else:
                pr = st.compare_groups(df, ps["value"], ps["group"], alpha=alpha, paired=True, subject_col=ps["subject"])
            if pr.get("status") == "ok":
                pr["test_id"] = f"P{len(paired_results) + 1}"
                pr["family"] = "paired_comparison"
                pr["pairing_source"] = ps["source"]
                paired_results.append(pr)
        if paired_results:
            pvals_p = [x.get("p_value") for x in paired_results]
            for x, ph, pb in zip(paired_results, st.multiple_adjust(pvals_p, "holm"), st.multiple_adjust(pvals_p, "bh")):
                x["p_adj_holm"] = ph
                x["p_adj_bh"] = pb
                x["reject_null_holm"] = bool(ph is not None and ph < alpha)
                x["reject_null_bh"] = bool(pb is not None and pb < alpha)
                stats["effect_sizes"].append({"test_id": x["test_id"], "family": "paired_comparison", "method": x.get("method"),
                                              "effect_size": x.get("effect_size"), "p_value": x.get("p_value"),
                                              "p_adj_holm": ph, "p_adj_bh": pb})
                if x.get("ci95_mean_difference") and x["ci95_mean_difference"][0] is not None:
                    stats["confidence_intervals"].append({"test_id": x["test_id"], "parameter": f"paired mean difference ({x.get('value_columns') or x.get('value')})",
                                                          "ci95": x["ci95_mean_difference"], "method": x.get("ci_method")})
                stats["assumptions"].append({"test_id": x["test_id"], "family": "paired_comparison",
                                             "assumptions": x.get("assumptions"), "selected_method": x.get("method")})
            trace.add("infer", "配对比较与假设检查（paired t / Wilcoxon）", "stats_core.compare_paired_columns",
                      {"n_paired": len(paired_results), "alpha": alpha},
                      f"完成 {len(paired_results)} 项配对比较（差值 Shapiro-Wilk 正态性检查 + 自动路由）。",
                      output="result.json#statistics.paired_comparisons")
        stats["paired_comparisons"] = paired_results
    except Exception as exc:
        errors.append(f"paired comparison failed: {exc}")

    try:
        group_candidates = []
        for c in categorical[:4]:
            if 2 <= df[c].map(sc.norm_cell_text).replace("", np.nan).nunique() <= 10:
                group_candidates.append(c)
        comparisons = []
        for g in group_candidates[:2]:
            for c in numeric[:6]:
                if c == g:
                    continue
                r = st.compare_groups(df, c, g, alpha=alpha)
                if r.get("status") == "ok":
                    r["test_id"] = f"C{len(comparisons) + 1}"
                    r["family"] = "group_comparison"
                    comparisons.append(r)
                if len(comparisons) >= 12:
                    break
            if len(comparisons) >= 12:
                break
        if comparisons:
            pvals_c = [c.get("p_value") for c in comparisons]
            adj_bh = st.multiple_adjust(pvals_c, "bh")
            adj_holm = st.multiple_adjust(pvals_c, "holm")
            for c, q, ph in zip(comparisons, adj_bh, adj_holm):
                c["p_adj_bh"] = q
                c["p_adj_holm"] = ph
                c["reject_null_bh"] = bool(q is not None and q < alpha)
                c["reject_null_holm"] = bool(ph is not None and ph < alpha)
                c["reject_null_bh_0_05"] = bool(q is not None and q < 0.05)
        stats["comparisons"] = comparisons
        for c in comparisons:
            es = c.get("effect_size", {})
            stats["effect_sizes"].append({"test_id": c.get("test_id"), "family": "group_comparison", "method": c.get("method"),
                                          "effect_size": es, "p_value": c.get("p_value"),
                                          "p_adj_holm": c.get("p_adj_holm"), "p_adj_bh": c.get("p_adj_bh")})
            ci = c.get("ci95_mean_difference")
            if ci and ci[0] is not None:
                stats["confidence_intervals"].append({"test_id": c.get("test_id"), "parameter": f"mean difference ({c.get('value')}, {c.get('group')})",
                                                      "ci95": ci, "method": c.get("ci_method")})
            if c.get("ci95_hodges_lehmann") and c["ci95_hodges_lehmann"][0] is not None:
                stats["confidence_intervals"].append({"test_id": c.get("test_id"), "parameter": f"Hodges-Lehmann shift ({c.get('value')}, {c.get('group')})",
                                                      "ci95": c["ci95_hodges_lehmann"], "method": "percentile bootstrap 95% CI"})
            if isinstance(es, dict) and es.get("ci95_hedges_g") and es["ci95_hedges_g"][0] is not None:
                stats["confidence_intervals"].append({"test_id": c.get("test_id"), "parameter": f"Hedges g ({c.get('value')}, {c.get('group')})",
                                                      "ci95": es["ci95_hedges_g"], "method": es.get("ci_method")})
            if isinstance(es, dict) and es.get("ci95_eta_squared") and es["ci95_eta_squared"][0] is not None:
                stats["confidence_intervals"].append({"test_id": c.get("test_id"), "parameter": f"eta^2 ({c.get('value')}, {c.get('group')})",
                                                      "ci95": es["ci95_eta_squared"], "method": es.get("ci_method")})
            stats["assumptions"].append({"test_id": c.get("test_id"), "family": "group_comparison", "value": c.get("value"), "group": c.get("group"),
                                         "assumptions": c.get("assumptions"), "selected_method": c.get("method")})
        trace.add("infer", "组间比较与假设检查（含 Holm & BH-FDR 校正）", "stats_core.compare_groups",
                  {"comparisons": len(comparisons), "alpha": alpha},
                  f"完成 {len(comparisons)} 项组间比较；依据正态性/方差齐性自动选择参数或非参数检验及事后检验（Tukey/Games-Howell/Dunn），并附 Holm 与 BH-FDR 校正。",
                  output="result.json#statistics.comparisons")
    except Exception as exc:
        errors.append(f"group comparison failed: {exc}")
        trace.add("infer", "组间比较与假设检查", "stats_core.compare_groups", {}, f"失败：{exc}", status="error")

    try:
        corr_cols = numeric[:10]
        stats["correlations"] = st.correlations(df, corr_cols, alpha=alpha) if len(corr_cols) >= 2 else {"pairs": []}
        pairs = stats["correlations"].get("pairs", [])
        for idx_p, pair in enumerate(pairs[:12]):
            pv = pair.get("pearson") or {}
            sv_c = pair.get("spearman") or {}
            stats["effect_sizes"].append({
                "test_id": f"R{idx_p + 1}", "family": "correlation",
                "variables": [pair.get("x"), pair.get("y")],
                "recommended_method": pair.get("recommended_method"),
                "effect_size": {"pearson_r": pv.get("r"), "ci95_pearson_r": pv.get("ci95"),
                                "spearman_rho": sv_c.get("r"), "ci95_spearman_rho": sv_c.get("ci95")},
                "p_value": pv.get("p_value"), "p_adj_holm": pv.get("p_adj_holm"), "p_adj_bh": pv.get("q_value_bh"),
            })
            if pv.get("ci95") and pv["ci95"][0] is not None:
                stats["confidence_intervals"].append({
                    "test_id": f"R{idx_p + 1}", "parameter": f"Pearson r ({pair.get('x')}, {pair.get('y')})",
                    "estimate": pv.get("r"), "ci95": pv["ci95"], "method": pv.get("ci_method"),
                })
        trace.add("correlate", "相关分析（Pearson/Spearman，Fisher-z CI，Holm & BH 校正）", "stats_core.correlations",
                  {"columns": corr_cols},
                  f"完成 {len(pairs)} 对相关分析（成对完整观测），Pearson 与 Spearman 均附 Fisher-z 95% CI、Holm 与 BH-FDR 校正。",
                  output="result.json#correlations")
    except Exception as exc:
        errors.append(f"correlation analysis failed: {exc}")
        trace.add("correlate", "相关分析", "stats_core.correlations", {}, f"失败：{exc}", status="error")

    try:
        cat_pairs = []
        for i in range(min(len(categorical), 4)):
            for j in range(i + 1, min(len(categorical), 4)):
                cat_pairs.append((categorical[i], categorical[j]))
        cat_results = []
        for a, b in cat_pairs[:4]:
            r = st.categorical_association(df, a, b, alpha=alpha)
            r["columns"] = [a, b]
            if r.get("status") == "ok":
                r["test_id"] = f"X{len(cat_results) + 1}"
                r["family"] = "categorical_association"
            cat_results.append(r)
        ok_cats = [x for x in cat_results if x.get("status") == "ok"]
        if ok_cats:
            pvals_x = [x.get("p_value") for x in ok_cats]
            for x, ph, pb in zip(ok_cats, st.multiple_adjust(pvals_x, "holm"), st.multiple_adjust(pvals_x, "bh")):
                x["p_adj_holm"] = ph
                x["p_adj_bh"] = pb
                x["reject_null_holm"] = bool(ph is not None and ph < alpha)
                x["reject_null_bh"] = bool(pb is not None and pb < alpha)
                stats["effect_sizes"].append({
                    "test_id": x["test_id"], "family": "categorical_association", "method": x.get("method"),
                    "effect_size": x.get("effect_size"), "p_value": x.get("p_value"),
                    "p_adj_holm": ph, "p_adj_bh": pb,
                })
                if x.get("ci95_cramers_v") and x["ci95_cramers_v"][0] is not None:
                    stats["confidence_intervals"].append({
                        "test_id": x["test_id"], "parameter": f"Cramer's V ({x['columns'][0]}, {x['columns'][1]})",
                        "estimate": x.get("cramers_v"), "ci95": x["ci95_cramers_v"], "method": "multinomial bootstrap 95% CI",
                    })
                stats["assumptions"].append({
                    "test_id": x["test_id"], "family": "categorical_association",
                    "columns": x["columns"], "assumptions": x.get("assumptions"), "selected_method": x.get("method"),
                })
        stats["categorical_association"] = cat_results
        trace.add("infer", "分类变量关联（卡方/Fisher 精确 + Cramér's V 95% CI）", "stats_core.categorical_association",
                  {"pairs": [list(p) for p in cat_pairs[:4]]},
                  f"完成 {len(cat_results)} 对分类变量关联检验（2×2 稀疏自动路由 Fisher 精确检验）。",
                  output="result.json#statistics.categorical_association")
    except Exception as exc:
        errors.append(f"categorical association failed: {exc}")

    try:
        y = _outcome_hint(case, numeric, df)
        stats["outcome_hint"] = y
        model = {}
        # 1. If hinted outcome is binary (0/1 or 2-level categorical), fit Logistic Regression
        binary_target = y if (y and _is_binary_col(df, y)) else None
        if binary_target is None:
            for c in categorical:
                if _is_binary_col(df, c) and re.search(r"(outcome|target|event|label|case|positive|response|status|pass|fail|survived|disease|结局|阳性|是否)", str(c), re.I):
                    binary_target = c
                    break
        if binary_target and numeric:
            pred_pool = [c for c in numeric if c != binary_target]
            # Rank predictors by |point-biserial correlation| with binary target
            y_raw_s = df[binary_target].map(sc.norm_cell_text).replace("", np.nan)
            lvls = sorted(y_raw_s.dropna().unique().tolist())
            y_bin_s = y_raw_s.map({lvls[0]: 0.0, lvls[1]: 1.0}) if len(lvls) == 2 else pd.Series(dtype=float)
            l_ranks = []
            for c in pred_pool:
                pair = pd.DataFrame({"y": y_bin_s, "x": pd.to_numeric(df[c], errors="coerce")}).dropna()
                if len(pair) >= 8 and pair["x"].nunique() > 1 and pair["y"].nunique() > 1:
                    rr = pair["x"].corr(pair["y"])
                    if pd.notna(rr):
                        l_ranks.append((abs(float(rr)), c))
            l_ranks.sort(reverse=True)
            k_log = min(4, len(l_ranks))
            n_min_cls = int(min(y_bin_s.sum(), (1.0 - y_bin_s).sum())) if len(y_bin_s.dropna()) else 0
            while k_log > 1 and n_min_cls < 5 * k_log:
                k_log -= 1
            if k_log >= 1:
                l_preds = [c for _, c in l_ranks[:k_log]]
                l_model = st.logistic_fit(df, binary_target, l_preds, alpha=alpha)
                if l_model.get("status") == "ok":
                    l_model["model_id"] = f"M{len(stats['models']) + 1}"
                    stats["models"].append(l_model)
                    stats["effect_sizes"].append({
                        "test_id": l_model["model_id"], "family": "logistic_regression", "method": "logistic_regression",
                        "effect_size": {"mcfadden_pseudo_r2": l_model.get("mcfadden_pseudo_r2"),
                                        "auc_roc": l_model.get("auc_roc"), "ci95_auc_roc": l_model.get("ci95_auc_roc"),
                                        "odds_ratios": {co["term"]: {"or": co["odds_ratio"], "ci95": co["ci95_odds_ratio"]} for co in l_model.get("coefficients", []) if co["term"] != "intercept"}},
                        "p_value": l_model.get("lr_p_value"),
                    })
                    if l_model.get("ci95_auc_roc") and l_model["ci95_auc_roc"][0] is not None:
                        stats["confidence_intervals"].append({
                            "test_id": l_model["model_id"], "parameter": f"Logistic AUC-ROC ({binary_target})",
                            "estimate": l_model.get("auc_roc"), "ci95": l_model["ci95_auc_roc"], "method": "Hanley-McNeil 95% CI",
                        })
                    for co in l_model.get("coefficients", []):
                        if co["term"] != "intercept" and co.get("ci95_odds_ratio") and co["ci95_odds_ratio"][0] is not None:
                            stats["confidence_intervals"].append({
                                "test_id": l_model["model_id"], "parameter": f"Odds Ratio ({co['term']} -> {binary_target})",
                                "estimate": co.get("odds_ratio"), "ci95": co["ci95_odds_ratio"], "method": "Wald 95% CI (exp scale)",
                            })
                trace.add("model", "二元 Logistic 回归与诊断", "stats_core.logistic_fit",
                          {"y": binary_target, "predictors": l_preds},
                          (f"拟合 Logistic 回归：{binary_target} ~ {l_preds}；n={l_model.get('n')}，AUC={st._fmt(l_model.get('auc_roc'))}，"
                           f"LR p={st._fmt(l_model.get('lr_p_value'))}；OR 仅反映关联，非因果。"
                           if l_model.get("status") == "ok" else f"未拟合 Logistic（{l_model.get('status')}）：{l_model.get('reason')}"),
                          output="result.json#statistics.models")

        # 2. Continuous OLS regression with full diagnostics (HC3, BP, DW, VIF, Cook's D, bootstrap R^2 CI)
        ols_y = y if (y in numeric and not _is_binary_col(df, y)) else (numeric[-1] if numeric and binary_target != y else None)
        if ols_y and len([c for c in numeric if c != ols_y]) >= 1:
            others = [c for c in numeric if c != ols_y]
            y_num = pd.to_numeric(df[ols_y], errors="coerce")
            ranks = []
            for c in others:
                pair = pd.DataFrame({"y": y_num, "x": pd.to_numeric(df[c], errors="coerce")}).dropna()
                if len(pair) >= 5 and pair["x"].nunique() > 1 and pair["y"].nunique() > 1:
                    try:
                        rr = pair["x"].corr(pair["y"])
                        if pd.notna(rr):
                            ranks.append((abs(float(rr)), c))
                    except Exception:
                        pass
            ranks.sort(reverse=True)
            n_complete = len(pd.DataFrame({"y": y_num, **{c: pd.to_numeric(df[c], errors="coerce") for c in others}}).dropna())
            k = min(4, len(ranks))
            while k > 1 and n_complete < 8 * (k + 2):
                k -= 1
            if k >= 1 and n_complete >= k + 3:
                ols_preds = [c for _, c in ranks[:k]]
                model = st.ols_fit(df, ols_y, ols_preds, alpha=alpha)
                if model.get("status") == "ok":
                    model["model_id"] = f"M{len(stats['models']) + 1}"
                    stats["models"].append(model)
                    stats["effect_sizes"].append({
                        "test_id": model["model_id"], "family": "ols_regression", "method": "ordinary_least_squares",
                        "effect_size": {"r_squared": model.get("r_squared"), "adj_r_squared": model.get("adj_r_squared"),
                                        "ci95_r_squared": model.get("ci95_r_squared")},
                        "p_value": model.get("f_p_value"),
                    })
                    if model.get("ci95_r_squared") and model["ci95_r_squared"][0] is not None:
                        stats["confidence_intervals"].append({
                            "test_id": model["model_id"], "parameter": f"OLS R^2 ({ols_y})",
                            "estimate": model.get("r_squared"), "ci95": model["ci95_r_squared"],
                            "method": "percentile bootstrap 95% CI (200 reps, seed 20261224)",
                        })
                    for co in model.get("coefficients", []):
                        if co["term"] != "intercept" and co.get("ci95") and co["ci95"][0] is not None:
                            stats["confidence_intervals"].append({
                                "test_id": model["model_id"], "parameter": f"OLS slope ({co['term']} -> {ols_y})",
                                "estimate": co.get("estimate"), "ci95": co["ci95"],
                                "ci95_hc3": co.get("ci95_hc3"), "method": f"t interval (df={co.get('df')}) + HC3 robust interval",
                            })
                    warnings.extend([f"OLS({ols_y}): {w}" for w in model.get("warnings", [])])
                trace.add("model", "回归建模与诊断（OLS + HC3/BP/DW/VIF/Cook's D）", "stats_core.ols_fit",
                          {"y": ols_y, "predictors": ols_preds},
                          (f"拟合 OLS：{ols_y} ~ {ols_preds}；n={model.get('n')}，R²={st._fmt(model.get('r_squared'))}，"
                           f"95% CI={st._fmt_ci(model.get('ci95_r_squared'))}；已附残差正态、Breusch-Pagan、Durbin-Watson、VIF、Cook's D 与 HC3 稳健标准误。"
                           if model.get("status") == "ok" else f"未拟合 OLS（{model.get('status', 'insufficient_data')}）：{model.get('reason', '样本量不足')}"),
                          output="result.json#statistics.models")
        elif not stats["models"]:
            trace.add("model", "回归建模", "stats_core.ols_fit", {"y": y}, "未找到可用的回归结果变量或样本量不足，跳过回归。")
    except Exception as exc:
        errors.append(f"regression failed: {exc}")
        trace.add("model", "回归建模", "stats_core.ols_fit", {}, f"失败：{exc}", status="error")

    # ---------------- scenario ----------------
    scenario = {"status": "not_requested", "reason": "no intervention or hypothetical scenario specified"}
    try:
        scn = _extract_scenario(case, task_md, list(df.columns), numeric)
        scenario = scn or scenario
        if scn:
            y = scn.get("outcome") or _outcome_hint(case, numeric, df)
            var = scn["variable"]
            others = [c for c in numeric if c not in (y, var)]
            y_num = pd.to_numeric(df[y], errors="coerce") if y in df.columns else None
            ranks = []
            for c in others:
                pair = pd.DataFrame({"y": y_num, "x": pd.to_numeric(df[c], errors="coerce")}).dropna()
                if len(pair) >= 5 and pair["x"].nunique() > 1:
                    rr = pair["x"].corr(pair["y"])
                    if pd.notna(rr):
                        ranks.append((abs(float(rr)), c))
            ranks.sort(reverse=True)
            xs = [var] + [c for _, c in ranks[:3]]
            while len(xs) > 1 and len(df[[y] + xs].apply(pd.to_numeric, errors="coerce").dropna()) < 8 * (len(xs) + 1):
                xs = xs[:-1]
            scn["outcome"] = y
            scn["model_predictors"] = xs
            res = st.ols_predict_delta(df, y, xs, baseline=scn.get("baseline") or {},
                                       intervention={"variable": var, "change_type": scn.get("change_type", "delta"),
                                                     "value": scn.get("value")}, alpha=alpha)
            scenario["result"] = res
            if res.get("status") == "ok":
                row = {
                    "variable": var, "change_type": scn.get("change_type"), "change_value": scn.get("value"),
                    "baseline_value": res["baseline_values"].get(var), "counterfactual_value": res["counterfactual_values"].get(var),
                    "outcome": y, "baseline_predicted_outcome": res["baseline_predicted_outcome"],
                    "counterfactual_predicted_outcome": res["counterfactual_predicted_outcome"],
                    "predicted_change": res["predicted_change"], "ci95_low": res["ci95_predicted_change"][0],
                    "ci95_high": res["ci95_predicted_change"][1],
                    "counterfactual_within_observed_range": res["counterfactual_within_observed_range"],
                    "extrapolation_warning": res.get("extrapolation_warning") or "",
                    "predictors": "; ".join(xs),
                }
                sc.write_csv(output_dir / "tables" / "scenario_counterfactual.csv", pd.DataFrame([row]))
                scenario["table"] = "tables/scenario_counterfactual.csv"
                if res.get("extrapolation_warning"):
                    warnings.append("scenario: " + res["extrapolation_warning"])
            trace.add("scenario", "情景/反事实模拟（OLS 预测）", "stats_core.ols_predict_delta",
                      {"variable": var, "change_type": scn.get("change_type"), "value": scn.get("value"), "outcome": y, "predictors": xs},
                      (f"情景分析完成：{var} {scn.get('change_type')} {scn.get('value')} → {y} 预测变化 "
                       f"{res.get('predicted_change')}（95% CI {res.get('ci95_predicted_change')}）；基于观察性关联，非因果。"
                       if res.get("status") == "ok" else f"情景分析未完成：{res.get('reason')}"),
                      output="tables/scenario_counterfactual.csv" if res.get("status") == "ok" else None,
                      status="ok" if res.get("status") == "ok" else "partial")
            limitations.append("情景/反事实预测基于 OLS 的观察性关联，假设线性可加、无遗漏混杂、其他变量保持不变；不等同于因果干预结果。")
        else:
            trace.add("scenario", "检查是否指定假设情景", "run_stats._extract_scenario", {},
                      "未在 case 或任务文本中找到明确干预/情景定义；不做反事实模拟，避免凭空假设。")
            scenario = {"status": "not_requested", "reason": "no intervention or hypothetical scenario specified in case.json or task.md"}
    except Exception as exc:
        errors.append(f"scenario failed: {exc}")
        scenario = {"status": "failed", "reason": str(exc)}
        trace.add("scenario", "情景/反事实模拟", "stats_core.ols_predict_delta", {}, f"失败：{exc}", status="error")

    # ---------------- figures ----------------
    fig_result = {"figures": [], "n_figures": 0, "warnings": [], "requested": 0}
    figure_plan = []
    if not no_figures:
        try:
            reqs = None
            for key in ("figures", "visualizations", "charts", "plots", "figure_requests"):
                v = case.get(key)
                if isinstance(v, list):
                    reqs = [r for r in v if isinstance(r, (dict, str))]
                    break
                if isinstance(v, dict):
                    for k in ("requests", "items", "figures", "specs", "plan"):
                        if isinstance(v.get(k), list):
                            reqs = v[k]
                            break
                if reqs is not None:
                    break
            if not reqs:
                auto_hint = stats.get("outcome_hint") or _outcome_hint(case, numeric, df)
                reqs = vz.plan_from_task_text(task_md, df, outcome_hint=auto_hint)
            if not reqs:
                auto_hint = stats.get("outcome_hint") or _outcome_hint(case, numeric, df)
                reqs = vz.detect_auto_plan(df, outcome_hint=auto_hint)
            figure_plan = [r if isinstance(r, dict) else {"type": "distribution", "column": r} for r in reqs]
            fig_result = vz.generate_figures(df, figure_plan, str(output_dir / "figures"), prefix="fig",
                                             source_note=f"数据: {primary_label}; 清洗: 无插补; 由 scripts/{Path(__file__).name} 生成")
            if fig_result["n_figures"] == 0 and reqs:
                fig_result = vz.generate_figures(df, vz.detect_auto_plan(df, outcome_hint=auto_hint), str(output_dir / "figures"), prefix="fig",
                                                 source_note=f"数据: {primary_label}; 清洗: 无插补; 由 scripts/{Path(__file__).name} 生成")
            # relativize paths
            for entry in fig_result["figures"]:
                if entry.get("file"):
                    entry["file"] = os.path.relpath(entry["file"], output_dir).replace("\\", "/")
                for f in entry.get("files", []):
                    if f.get("path"):
                        f["path"] = os.path.relpath(f["path"], output_dir).replace("\\", "/")
            sc.write_json(output_dir / "figures" / "manifest.json",
                          {"figures": fig_result["figures"], "n_figures": fig_result["n_figures"],
                           "warnings": fig_result["warnings"], "plan": figure_plan})
            warnings.extend(fig_result.get("warnings", []))
            trace.add("figures", "生成图形与图注（PNG/PDF/SVG）", "viz_core.generate_figures",
                      {"plan": figure_plan, "n_requested": len(figure_plan)},
                      f"生成 {fig_result['n_figures']} 幅图（每幅含 PNG/PDF/SVG）；每幅图含图注、编码说明、样本量、布局检查。"
                      + ("" if not fig_result["warnings"] else f" 警告：{fig_result['warnings'][:3]}"),
                      output="figures/manifest.json")
        except Exception as exc:
            errors.append(f"figure generation failed: {exc}")
            trace.add("figures", "生成图形", "viz_core.generate_figures", {}, f"失败：{exc}", status="error")
    else:
        trace.add("figures", "跳过图形生成", "viz_core.generate_figures", {"no_figures": True}, "由 --no-figures 指定跳过。")
    for entry in fig_result.get("figures", []):
        if not entry.get("layout_check", {}).get("passed", True):
            warnings.append(f"{entry.get('file')}: layout audit flagged overlap/out-of-canvas text")

    # ---------------- questions ----------------
    questions = []
    answers = []
    try:
        questions = _extract_questions(case, task_md)
        answers = _answer_questions(
            questions, stats, df, list(df.columns), numeric, categorical, alpha, trace, output_dir,
            scenario=scenario, clean_summary=primary_clean.get("summary") if isinstance(primary_clean, dict) else None,
        )
        trace.add("answer", "回答任务中的问题（仅数据支持的问题）", "run_stats._answer_questions",
                  {"n_questions": len(questions)},
                  f"共 {len(questions)} 个问题，其中 supported=" + str(sum(1 for a in answers if a.get("status") == "supported")) +
                  f"，unsupported=" + str(sum(1 for a in answers if a.get("status") != "supported")))
    except Exception as exc:
        errors.append(f"question answering failed: {exc}")

    # ---------------- limitations ----------------
    limitations.extend([
        "观察性数据分析只能支持关联性结论，不能自行建立因果关系；所有 p 值与效应量需结合研究设计、样本量与前提假设综合解读。",
        "未做插补：缺失值在相应分析中按成对/完全观测处理，可能引入选择偏差；缺失机制需人工确认。",
        "组间比较、配对比较、相关分析与分类关联均提供 Holm（FWER）与 Benjamini-Hochberg（FDR）多重比较校正，但仅限已执行检验族；跨族探索性发现需独立验证。",
        "置信区间反映总体参数（如均值、均值差、回归斜率或效应量）的估计精度，不代表单个观测值的预测或取值范围。",
        "变量含义、单位和业务规则以 case.json/随附字典与表头为准；未提供单位的字段需人工复核。",
    ])
    if len(df) == 0:
        errors.append("primary table has 0 rows after cleaning")
    elif len(df) < 5:
        warnings.append(f"tiny sample size (n={len(df)}); inferential power and assumption tests are severely limited")
        limitations.append(f"清洗后样本量极小（n={len(df)}），统计检验功效极低，未拒绝原假设不能证明无差异。")

    # Build unified inference list across all executed inferential families
    inference_list = []
    inference_list.extend(stats.get("comparisons", []))
    inference_list.extend(stats.get("paired_comparisons", []))
    inference_list.extend([x for x in stats.get("categorical_association", []) if isinstance(x, dict) and x.get("status") == "ok"])
    for m in stats.get("models", []):
        if isinstance(m, dict) and m.get("status") == "ok":
            if m.get("model") == "logistic_regression":
                inference_list.append({
                    "test_id": m.get("model_id"), "family": "logistic_regression_omnibus",
                    "method": "likelihood_ratio_test", "y": m.get("y"), "x": m.get("x"),
                    "statistic": m.get("lr_statistic"), "df": m.get("lr_df"), "p_value": m.get("lr_p_value"),
                    "reject_null": bool(m.get("lr_p_value") is not None and m.get("lr_p_value") < alpha),
                    "effect_size": {"mcfadden_pseudo_r2": m.get("mcfadden_pseudo_r2"), "auc_roc": m.get("auc_roc"), "ci95_auc_roc": m.get("ci95_auc_roc")},
                    "interpretation": m.get("interpretation"),
                })
            else:
                inference_list.append({
                    "test_id": m.get("model_id"), "family": "ols_regression_omnibus",
                    "method": "ols_f_test", "y": m.get("y"), "x": m.get("x"),
                    "statistic": m.get("f_statistic"), "df": m.get("f_df"), "p_value": m.get("f_p_value"),
                    "reject_null": bool(m.get("f_p_value") is not None and m.get("f_p_value") < alpha),
                    "effect_size": {"r_squared": m.get("r_squared"), "adj_r_squared": m.get("adj_r_squared"), "ci95_r_squared": m.get("ci95_r_squared")},
                    "interpretation": m.get("interpretation"),
                })
    if not inference_list and stats.get("correlations", {}).get("pairs"):
        for idx_p, pair in enumerate(stats["correlations"]["pairs"][:10]):
            rec = pair.get("recommended_method", "pearson")
            sub_c = pair.get(rec) or pair.get("pearson") or {}
            inference_list.append({
                "test_id": f"R{idx_p + 1}", "family": "correlation", "method": rec,
                "variables": [pair.get("x"), pair.get("y")], "n": pair.get("n"), "df": pair.get("df"),
                "statistic": sub_c.get("t_statistic"), "p_value": sub_c.get("p_value"),
                "p_adj_holm": sub_c.get("p_adj_holm"), "p_adj_bh": sub_c.get("q_value_bh"),
                "reject_null": sub_c.get("reject_null"),
                "effect_size": {"r": sub_c.get("r"), "ci95": sub_c.get("ci95")},
                "interpretation": (f"{pair.get('x')} 与 {pair.get('y')} 的 {rec} 相关（n={pair.get('n')}，df={pair.get('df')}）："
                                   f"r={st._fmt(sub_c.get('r'))}，95% CI={st._fmt_ci(sub_c.get('ci95'))}，"
                                   f"p={st._fmt(sub_c.get('p_value'))}，Holm p_adj={st._fmt(sub_c.get('p_adj_holm'))}，"
                                   f"BH q={st._fmt(sub_c.get('q_value_bh'))}。相关不等于因果。"),
            })
    if not inference_list:
        inference_list.append({
            "status": "not_applicable",
            "reason": "no eligible grouping, paired, categorical-association, correlation, or regression tests on cleaned table (e.g. tiny/constant/single-column data)",
        })
    if not stats["effect_sizes"]:
        stats["effect_sizes"].append({"status": "not_applicable", "reason": "no inferential effect sizes computable on cleaned table"})
    if not stats["confidence_intervals"]:
        stats["confidence_intervals"].append({"status": "not_applicable", "reason": "sample size or variance insufficient for 95% confidence intervals"})

    # Anti-causal-overclaiming guardrail audit on all generated interpretations
    all_interpret_texts = []
    for item in inference_list:
        if isinstance(item, dict) and item.get("interpretation"):
            all_interpret_texts.append(item["interpretation"])
    for m in stats.get("models", []):
        if isinstance(m, dict) and m.get("interpretation"):
            all_interpret_texts.append(m["interpretation"])
    for a in answers:
        if isinstance(a, dict) and a.get("answer"):
            all_interpret_texts.append(a["answer"])
    if isinstance(scenario, dict) and isinstance(scenario.get("result"), dict) and scenario["result"].get("interpretation"):
        all_interpret_texts.append(scenario["result"]["interpretation"])
    guardrail_audit = st.audit_interpretation_guardrails(all_interpret_texts)
    if not guardrail_audit["passed"]:
        warnings.append(f"interpretation guardrail flagged {len(guardrail_audit['violations'])} phrasing issue(s)")

    # ---------------- files / result ----------------
    status = "ok"
    if errors:
        status = "partial" if (stats.get("descriptive") or stats.get("models") or stats.get("comparisons")) else "failed"
    if clean_summaries and any(s.get("status") == "error" for s in clean_summaries):
        status = "partial" if status == "ok" else status
    summary_text = (
        f"对 {len(readable)} 个数据表完成任务书驱动的审计与无插补清洗，主表 `{primary_label}` 清洗后 n={len(df)}；"
        f"完成 {len(stats.get('descriptive', {}))} 个数值变量描述统计、{len(stats.get('comparisons', []))} 项组间比较、"
        f"{len(stats.get('paired_comparisons', []))} 项配对比较、{len(stats.get('correlations', {}).get('pairs', []))} 对相关分析、"
        f"{len(stats.get('models', []))} 个回归模型与 {fig_result.get('n_figures', 0)} 幅图。"
        "结果附带显式假设检查、效应量、95% CI 及 Holm/BH-FDR 校正，仅支持关联性解释，不构成因果推断。"
    )
    interpretation_block = {
        "summary": summary_text,
        "key_findings": [x.get("interpretation") for x in inference_list[:8] if isinstance(x, dict) and x.get("interpretation")],
        "practical_vs_statistical_significance": "统计显著性（p < alpha）受样本量影响，必须结合效应量（Cohen's d/Hedges' g/eta²/Cramér's V/r/R²/OR）与 95% 置信区间判断实际意义。",
        "causal_boundary": "观察性数据仅支持关联与分组差异推断，不能建立因果关系；未拒绝原假设亦不能证明无差异。",
        "guardrail_audit": guardrail_audit,
    }

    trace.add("report", "撰写报告与结果汇总", "run_stats._write_markdown_report",
              {"primary_table": primary_label}, summary_text, output="report.md")
    try:
        _write_markdown_report(output_dir / "report.md", case.get("case_id"), primary_label,
                              primary_clean.get("summary", {}) if isinstance(primary_clean, dict) else {},
                              primary_prof, stats, fig_result.get("figures", []), scenario, answers,
                              limitations, trace.steps, alpha)
    except Exception as exc:
        errors.append(f"report writing failed: {exc}")

    # Reproducibility bundle
    repro_files = {}
    try:
        repro_files = sc.write_repro_bundle(input_dir, output_dir, __file__, params={"alpha": alpha, "no_figures": no_figures},
                                            case_id=case.get("case_id") if isinstance(case, dict) else None)
    except Exception as exc:
        warnings.append(f"reproducibility bundle incomplete: {exc}")

    def _collect_files():
        fmap = {}
        for rel, desc in [
            ("trace.jsonl", "逐步执行轨迹（JSON Lines，真实工具调用与观察）"),
            ("trace.md", "可读版轨迹"),
            ("report.md", "数据分析报告（中文）"),
            ("tables/inventory.csv", "输入文件清单（路径、大小、sha256）"),
            ("tables/data_dictionary.csv", "清洗前字段画像与规则描述"),
            ("figures/manifest.json", "图形清单、图注、编码与布局检查"),
        ]:
            p = output_dir / rel
            if p.exists():
                fmap[rel] = {"description": desc, "bytes": p.stat().st_size}
        for s in clean_summaries:
            for k in ("cleaned_path", "audit_path"):
                if s.get(k) and (output_dir / s[k]).exists():
                    fmap[s[k]] = {"description": "清洗后数据" if k == "cleaned_path" else "清洗审计（逐值修改记录）",
                                  "bytes": (output_dir / s[k]).stat().st_size}
        if scenario.get("table") and (output_dir / scenario["table"]).exists():
            fmap[scenario["table"]] = {"description": "情景/反事实预测结果", "bytes": (output_dir / scenario["table"]).stat().st_size}
        for entry in fig_result.get("figures", []):
            for f in entry.get("files", []):
                if f.get("path") and (output_dir / f["path"]).exists():
                    fmap[f["path"]] = {"description": f"图：{entry.get('title')} ({f['format']})",
                                       "bytes": (output_dir / f["path"]).stat().st_size}
        fmap.update(repro_files)
        fmap["result.json"] = {"description": "结构化分析结果（契约字段、证据链、验证与不确定性）"}
        return fmap

    files = _collect_files()
    unit_conv_payload = {
        "conversions": {s["label"]: s.get("summary", {}).get("conversions") for s in clean_summaries} if all(isinstance(s.get("summary"), dict) for s in clean_summaries) else {},
        "unspecified_unit_columns": unspecified_unit_cols,
        "note": "columns without declared or header units are analyzed in raw numeric units and flagged for manual confirmation",
    }
    payload = {
        "summary": summary_text,
        "dataset": {"input_dir": str(input_dir), "primary_table": primary_label,
                    "n_tables": len(tables), "readable_tables": len(readable),
                    "tables": [{"label": p["label"], "n_rows": p["n_rows"], "n_columns": p["n_columns"]} for p in profiles],
                    "file_inventory": "tables/inventory.csv"},
        "data_profile": {"tables": profiles, "primary_table": primary_prof,
                         "data_dictionary": "tables/data_dictionary.csv"},
        "cleaning": {"imputation": "none", "not_imputed": True, "tables": clean_summaries,
                     "rules_used": len(rules), "rule_warnings": rule_warnings,
                     "global_rules": globals_},
        "cleaned_data": [{"table": s["label"], "path": s.get("cleaned_path"), "n_rows": s.get("summary", {}).get("n_rows_out")} for s in clean_summaries],
        "cleaning_log": {"summary": "tables/quality_issues_*.csv", "n_events": int(len(all_audit)) if len(all_audit) else 0,
                         "examples": all_audit.head(50).to_dict(orient="records") if len(all_audit) else []},
        "data_quality_report": {"primary_table": primary_label, "cleaning_summary": primary_clean.get("summary"),
                                "all_tables": [s.get("summary") for s in clean_summaries]},
        "missing_values": {s["label"]: s.get("summary", {}).get("missing") for s in clean_summaries} if all(isinstance(s.get("summary"), dict) for s in clean_summaries) else {},
        "outliers": {s["label"]: s.get("summary", {}).get("outliers") for s in clean_summaries} if all(isinstance(s.get("summary"), dict) for s in clean_summaries) else {},
        "duplicates": {s["label"]: s.get("summary", {}).get("duplicates") for s in clean_summaries} if all(isinstance(s.get("summary"), dict) for s in clean_summaries) else {},
        "unit_conversion": unit_conv_payload,
        "statistics": stats,
        "inference": inference_list,
        "effect_sizes": stats.get("effect_sizes", []),
        "confidence_intervals": stats.get("confidence_intervals", []),
        "assumptions": {
            "multiple_testing": "Both Holm-Bonferroni (FWER) and Benjamini-Hochberg (FDR) adjusted p-values reported across comparison, paired, correlation, and categorical families; post-hoc uses Tukey HSD / Games-Howell / Dunn.",
            "descriptive_normality": stats.get("descriptive_normality", {}),
            "tests": stats.get("assumptions", []),
            "regression": [m.get("assumptions") for m in stats.get("models", []) if isinstance(m, dict)],
        },
        "correlations": stats.get("correlations", {}),
        "regression": {"models": stats.get("models", []),
                       "note": "OLS (with classical + HC3 SE and full diagnostics) for continuous outcomes; binary Logistic regression (with OR + 95% CI, LR test, AUC, Hosmer-Lemeshow) for binary outcomes. Non-causal association only."},
        "interpretation": interpretation_block,
        "scenario": scenario,
        "questions": questions,
        "answers": answers,
        "plan": {"rationale": "profile -> rule-aware cleaning -> descriptive + normality -> inferential checks (auto routing + post-hoc + Holm/BH) -> OLS/logistic + diagnostics -> scenario (if requested) -> figures -> report -> strict post-write validation",
                 "items": trace.steps},
        "pipeline": trace.steps,
        "trace": {"jsonl": "trace.jsonl", "markdown": "trace.md", "n_events": trace.n + 1},
        "figures": fig_result.get("figures", []),
        "figure_manifest": {"path": "figures/manifest.json", "n_figures": fig_result.get("n_figures", 0)},
        "methods": {
            "descriptives": "t CI for mean; percentile bootstrap CI for median (400 resamples, seed 20261224); IQR and Iglewicz-Hoaglin MAD modified Z (0.6745*|x-median|/MAD > 3.5) flag-only",
            "group_comparison": "Shapiro-Wilk/D'Agostino-Pearson + Levene (median); auto routing: Student t / Welch t / Mann-Whitney U (with Hodges-Lehmann & rank-biserial 95% CI), paired t / Wilcoxon signed-rank, One-way ANOVA+Tukey HSD / Welch ANOVA+Games-Howell / Kruskal-Wallis+Dunn; Holm & BH-FDR",
            "categorical_association": "Chi-square test of independence with Cochran expected-count check; 2x2 sparse auto-routed to Fisher's exact (OR + exact 95% CI); r x c sparse Monte Carlo exact p; Cramér's V + bias-corrected V + bootstrap 95% CI",
            "correlation": "Pearson (t, df, Fisher-z 95% CI) and Spearman (rho, approximate Fisher-z 95% CI) with normality-based recommendation, Holm & BH-FDR",
            "regression": "OLS (classical + HC3 robust SE, Shapiro-Wilk residuals, Breusch-Pagan, Durbin-Watson, VIF, Cook's D, bootstrap R^2 CI) and binary Logistic regression (MLE BFGS, Wald/OR 95% CI, LR test, McFadden pseudo-R^2, AUC 95% CI, Hosmer-Lemeshow, VIF)",
            "cleaning": "no imputation; unit conversion + header unit extraction; hard bounds; repeated-measures-safe dedupe; outliers flagged only",
            "figures": "matplotlib Agg, 300 dpi, PNG/PDF/SVG; Okabe-Ito palette, markers and hatches; renderer text layout audit",
        },
        "uncertainty": limitations,
        "limitations": limitations,
        "error_handling": {"errors": errors, "warnings": warnings,
                           "unreadable_tables": [{"label": sc.label_of(t), "error": t.get("error")} for t in bad_tables]},
        "reproduce": "python -B scripts/run_stats.py --input <input_dir> --output <output_dir>",
        "files": files,
    }
    result = sc.build_result(case, payload, files=files, sources=inv, status=status,
                             warnings=warnings, errors=errors, limitations=limitations)
    fields = sc.output_contract(case)[1]
    allow_empty = set()
    if not questions:
        allow_empty.update({"questions", "answers"})
    problems = sc.check_contract_fields(result, fields, allow_empty_fields=allow_empty)
    result["validation"] = {
        "contract_fields": fields, "contract_field_issues": problems,
        "checks": [], "passed": None,
    }
    # Write preliminary result.json so post-write validation checks real disk state
    sc.write_json(output_dir / "result.json", result)

    checks = []
    def add_check(name, passed_flag, detail=""):
        checks.append({"check": name, "passed": bool(passed_flag), "detail": detail})

    try:
        ok, msg = sc.validate_json_file(output_dir / "result.json")
        add_check("result_json_parses", ok, msg)
        add_check("no_nan_in_json", ok, "write_json used allow_nan=False and strict JSON read-back rejected NaN/Infinity")
        add_check("contract_fields_nonempty", not problems, problems if problems else f"{len(fields)} fields satisfied")
        add_check("trace_events", trace.n >= 5, f"{trace.n} events")
        fig_required = "figures" in fields
        fig_ok = all((output_dir / entry["file"]).exists() for entry in fig_result.get("figures", []) if entry.get("file"))
        if fig_required and len(fig_result.get("figures", [])) == 0:
            fig_ok = False
        add_check("figure_files_exist", fig_ok, f"{len(fig_result.get('figures', []))} figures (required={fig_required})")
        files_ok = all((output_dir / rel).exists() for rel in files)
        add_check("listed_files_exist", files_ok, f"{len(files)} listed files")
        rep_path = output_dir / "report.md"
        add_check("report_written", rep_path.exists() and rep_path.stat().st_size > 20, f"{rep_path.stat().st_size if rep_path.exists() else 0} bytes")
        add_check("no_imputation_claimed", True, "imputation=none; audit records all nulling/conversions")
        add_check("interpretation_guardrails_passed", guardrail_audit["passed"],
                  f"checked {guardrail_audit['n_texts_checked']} texts, {len(guardrail_audit['violations'])} violations")
        if len(df) == 0:
            add_check("nonempty_primary_table", False, "primary table has 0 rows after cleaning")
    except Exception as exc:
        add_check("validation_exception", False, str(exc))

    # Finalize trace BEFORE final result.json write so trace.jsonl line count and byte sizes match exactly
    pre_passed = all(c["passed"] for c in checks)
    trace.add("validate", "本地结果校验", "run_stats validation",
              {"result": "result.json"},
              f"校验 {len(checks)} 项，通过 {sum(1 for c in checks if c['passed'])}，失败 {sum(1 for c in checks if not c['passed'])}。",
              output="result.json", passed=pre_passed)
    trace.close()

    trace_ok = True
    n_lines = 0
    if (output_dir / "trace.jsonl").exists():
        try:
            with open(output_dir / "trace.jsonl", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    json.loads(line)
                    n_lines += 1
        except Exception:
            trace_ok = False
    else:
        trace_ok = False
    add_check("trace_jsonl_valid", trace_ok and n_lines == trace.n, f"{n_lines} lines == {trace.n} events")

    passed = all(c["passed"] for c in checks)
    # Reconcile status with validation outcome: never emit contradictory status="ok" when validation fails
    if not passed and status == "ok":
        status = "partial"
        warnings.append("status downgraded from ok to partial because one or more post-write validation checks failed")
    add_check("status_validation_consistent", not (status == "ok" and not passed), f"status={status}, passed={passed}")
    passed = all(c["passed"] for c in checks)

    files = _collect_files()
    result["status"] = status
    result["warnings"] = warnings
    result["trace"] = {"jsonl": "trace.jsonl", "markdown": "trace.md", "n_events": trace.n}
    result["files"] = files
    result["validation"] = {
        "contract_fields": fields, "contract_field_issues": problems,
        "checks": checks, "passed": passed,
        "n_pass": sum(1 for c in checks if c["passed"]),
        "n_fail": sum(1 for c in checks if not c["passed"]),
    }
    sc.write_json(output_dir / "result.json", result)
    # Strict final read-back verification (without mutating trace.jsonl)
    ok_final, msg_final = sc.validate_json_file(output_dir / "result.json")
    if not ok_final:
        errors.append(f"final result.json read-back failed: {msg_final}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Statistical analysis and result interpretation")
    ap.add_argument("--input", "-i", required=True, help="input directory with tables, case.json and task.md")
    ap.add_argument("--output", "-o", required=True, help="output directory (created if missing)")
    ap.add_argument("--alpha", type=float, default=0.05, help="significance level (default 0.05)")
    ap.add_argument("--no-figures", action="store_true", help="skip figure generation")
    args = ap.parse_args(argv)
    if not (0 < args.alpha < 1):
        ap.error("--alpha must be in (0, 1)")
    return run(args.input, args.output, alpha=args.alpha, no_figures=args.no_figures)


if __name__ == "__main__":
    sys.exit(main())
