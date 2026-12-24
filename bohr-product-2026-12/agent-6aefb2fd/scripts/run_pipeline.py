#!/usr/bin/env python
"""Multi-step data analysis agent pipeline.

Usage:
    python scripts/run_pipeline.py --input <input_dir> --output <output_dir>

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
        n_date = sum(1 for t in nonmiss[:50] if sc._is_date_like(t))
        if nonmiss and n_num / len(nonmiss) >= 0.8:
            typ = "numeric"
        elif nonmiss and n_date / min(len(nonmiss), 50) >= 0.8:
            typ = "date"
        else:
            typ = "categorical"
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


def _categorical_cols(df, col_types, max_levels=12):
    out = []
    for c in df.columns:
        if col_types.get(c) != "numeric":
            s = df[c].map(sc.norm_cell_text)
            s = s[s != ""]
            if 2 <= s.nunique() <= max_levels and len(s) >= 4:
                out.append(c)
    return out


def _outcome_hint(case, numeric, df):
    for key in ("target", "outcome", "dependent", "response", "y", "target_column"):
        v = case.get(key)
        if isinstance(v, str) and v in df.columns:
            return v
    for key in ("analysis", "objective", "goal"):
        txt = case.get(key)
        if isinstance(txt, str):
            for c in sorted(numeric, key=len, reverse=True):
                if c in txt:
                    return c
    for c in numeric:
        if re.search(r"(target|outcome|response|label|score|结果|产出|产量|得分|目标|指标)", str(c).lower()):
            return c
    return numeric[0] if numeric else None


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


def _extract_scenario_from_text(text, case, columns, numeric_cols):
    if not text:
        return None
    cols_sorted = sorted([c for c in columns if str(c)], key=lambda c: len(str(c)), reverse=True)
    inc = r"(?:increase[sd]?|rise[s]?|raise[sd]?|增加|提高|上升|增长|升高)"
    dec = r"(?:decrease[sd]?|drop[s]?|reduce[sd]?|lower(?:ed)?|减少|降低|下降|缩小)"
    direction = rf"(?:{inc}|{dec})"
    for c in cols_sorted:
        c_escaped = re.escape(str(c))
        pat = re.compile(
            rf"(?:如果|若|假如|假设|假定|当|suppose|if|what if)?[^。.\n]{{0,80}}?{c_escaped}[^。.\n]{{0,40}}?(?P<dir>{direction})[^0-9%]{{0,12}}(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>%|％|个单位|单位|个百分点)?",
            re.IGNORECASE,
        )
        m = pat.search(text)
        if not m:
            continue
        if not re.search(r"(如果|若|假如|假设|假定|预测|变化|suppose|if|what if)", text, re.IGNORECASE):
            continue
        num = float(m.group("num"))
        d = m.group("dir").lower()
        signed = -num if re.match(dec, d) else num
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
                outcome = v.get("outcome") or v.get("y") or _outcome_hint(case, [c for c in numeric_cols if c != var], pd.DataFrame(columns=columns))
                baseline = v.get("baseline") if isinstance(v.get("baseline"), dict) else {}
                return {"status": "specified", "variable": var, "change_type": ctype, "value": float(val),
                        "outcome": outcome, "baseline": baseline, "source": key}
    # task text patterns
    return _extract_scenario_from_text(task_text, case, columns, numeric_cols)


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


def _resolve_regression_pair(text, nums_m, outcome_hint):
    if len(nums_m) < 2:
        return None, []
    m_tilde = re.search(r"([A-Za-z0-9_\u4e00-\u9fff]+)\s*~\s*([A-Za-z0-9_\u4e00-\u9fff]+)", text)
    if m_tilde:
        lhs = _column_mentions(m_tilde.group(1), nums_m)
        rhs = _column_mentions(m_tilde.group(2), nums_m)
        if lhs and rhs and lhs[0] != rhs[0]:
            return lhs[0], [c for c in nums_m if c != lhs[0]]
    if re.search(r"(?:effect|impact|influence)\s+of\s+.+?\s+on\s+", text, re.I):
        return nums_m[-1], [c for c in nums_m[:-1] if c != nums_m[-1]]
    if re.search(r"(?:predict|regress|model)\s+.+?\s+(?:from|on|using)\s+", text, re.I):
        return nums_m[0], [c for c in nums_m[1:] if c != nums_m[0]]
    if re.search(r"受.{1,40}?(?:影响|作用|驱动)", text):
        return nums_m[0], [c for c in nums_m[1:] if c != nums_m[0]]
    if re.search(r"对.{1,40}?(?:影响|预测|作用)", text):
        y = outcome_hint if outcome_hint in nums_m else nums_m[-1]
        return y, [c for c in nums_m if c != y]
    if outcome_hint in nums_m:
        return outcome_hint, [c for c in nums_m if c != outcome_hint]
    return nums_m[1], [nums_m[0]]


def _fmt_num(v, spec=".4g"):
    if v is None:
        return "NA"
    try:
        fv = float(v)
        if not math.isfinite(fv):
            return "NA"
        return format(fv, spec)
    except (TypeError, ValueError):
        return str(v)


def _answer_single_question(q, i, case, stats, df, columns, numeric_cols, categorical_cols, alpha,
                            scenario=None, clean_summary=None, outcome_hint=None, table_label=None):
    text = q["question"]
    mentioned = _column_mentions(text, columns)
    answer = {"question_id": f"Q{i+1}", **q, "status": "unsupported", "answer": "", "evidence": [], "limitations": []}
    if table_label:
        answer["table"] = table_label
    try:
        scen = scenario or {}
        scen_res = scen.get("result") or {}
        hypothetical = bool(re.search(r"(如果|若|假如|假设|假定|增加|提高|降低|减少|percent|%|what if|increase|decrease)", text, re.IGNORECASE))
        nums_m = [c for c in mentioned if c in numeric_cols]
        cats_m = [c for c in mentioned if c not in numeric_cols]
        relation = bool(re.search(r"(相关|关联|correlat|associat|relationship|关联性)", text, re.IGNORECASE))
        comparison = bool(re.search(r"(比较|差异|不同|differ|compar|group|组间|两组|均值差|最高|最低|highest|lowest)", text, re.IGNORECASE))
        effect = bool(re.search(r"(影响|效应|effect|predict|预测|回归|regress|作用|因素|factor)", text, re.IGNORECASE))
        paired_cue = bool(re.search(r"(配对|paired|前后|before|after|同一(?:个)?(?:样本|受试者|对象)|配对样本|paired samples)", text, re.IGNORECASE))
        normality_cue = bool(re.search(r"(正态|normality|shapiro|方差齐|homogeneity|levene|偏度|skew)", text, re.IGNORECASE))
        qc_cue = bool(re.search(r"(缺失|missing|空值|未检|检测限|离群|异常值?|outlier|重复|duplicate|去重|单位|unit|清洗|clean|质量|quality|多少行|样本量|sample\s*size)", text, re.IGNORECASE))
        descriptive = bool(re.search(r"(分布|描述|均值|中位|统计|范围|极差|四分位|iqr|标准差|sd|最小|最大|describe|distribution|mean|median|summary|range|min|max|std|频数|频率|比例|count)", text, re.IGNORECASE))
        unsupported_model_cue = bool(re.search(r"(市场行情|明年|来年|future\s+market|stock\s+price|survival|kaplan|cox|mixed[\s-]effect|arima|causal\s+graph|instrumental\s+variable|生存分析|混合效应|因果图|工具变量)", text, re.IGNORECASE))

        if unsupported_model_cue:
            answer["reason"] = "question asks for external/future domain forecast or an unimplemented specialized model"
            answer["answer"] = ("当前数据与自动化分析不足以可靠回答该问题：涉及外部未知信息或当前流水线未实现的专门模型，"
                                "未编造结论。")
            return answer

        # 1. Explicit or ad-hoc hypothetical / scenario question
        if hypothetical:
            sv, so = scen.get("variable"), scen.get("outcome")
            sv_match = bool(sv and (sv in mentioned or sv.lower() in text.lower()))
            so_match = bool(so is None or so in mentioned or so.lower() in text.lower() or len(nums_m) <= 1)
            if scen.get("status") == "specified" and scen_res.get("status") == "ok" and sv_match and so_match:
                pc = scen_res.get("predicted_change")
                ci = scen_res.get("ci95_predicted_change")
                answer.update({
                    "status": "supported",
                    "answer": (f"基于现有数据的 OLS 情景模型（观察性关联，非因果）：在保持其他协变量不变时，{sv} "
                               f"{scen.get('change_type')} {scen.get('value')} 对应的 {so} 预测变化约 {_fmt_num(pc, '.4g')}"
                               f"（95% CI {ci}，模型 R²={_fmt_num(scen_res.get('r_squared'), '.3g')}，n={scen_res.get('n')}）。"
                               + (" 该情景超出观测范围，属外推。" if scen_res.get("extrapolation_warning") else "")),
                    "evidence": ["result.json#scenario", "tables/scenario_counterfactual.csv", "result.json#regression"],
                    "limitations": (scen_res.get("assumptions") or [])[:4] + ["情景设定来自题面/输入，非因果效应；仅均值响应不确定性。"],
                })
                return answer
            adhoc = _extract_scenario_from_text(text, case, columns, numeric_cols)
            if adhoc and adhoc.get("variable") in numeric_cols and adhoc.get("outcome") in numeric_cols and adhoc["variable"] != adhoc["outcome"]:
                av, ay = adhoc["variable"], adhoc["outcome"]
                res = st.ols_predict_delta(df, ay, [av], intervention={
                    "variable": av, "change_type": adhoc["change_type"], "value": adhoc["value"]
                }, alpha=alpha)
                if res.get("status") == "ok":
                    pc = res.get("predicted_change")
                    ci = res.get("ci95_predicted_change")
                    answer.update({
                        "status": "supported",
                        "answer": (f"基于当前数据的单变量 OLS 情景预测（观察性关联，非因果）：{av} {adhoc['change_type']} {adhoc['value']} "
                                   f"对应的 {ay} 预测变化约 {_fmt_num(pc, '.4g')}（95% CI {ci}，R²={_fmt_num(res.get('r_squared'), '.3g')}，n={res.get('n')}）。"
                                   + (" 该情景超出观测范围，属外推。" if res.get("extrapolation_warning") else "")),
                        "evidence": [f"computed ols_predict_delta({ay} ~ {av})"],
                        "limitations": (res.get("assumptions") or [])[:4] + ["单变量情景关联，未控制其他混杂变量，非因果效应。"],
                    })
                    return answer

        # 2. Paired comparison (two numeric columns OR long-format value ~ group with subject ID)
        if paired_cue and len(nums_m) >= 2:
            a, b = nums_m[0], nums_m[1]
            pr = st.compare_paired_columns(df, a, b, alpha=alpha)
            if pr.get("status") == "ok":
                answer.update({
                    "status": "supported", "answer": pr.get("interpretation"),
                    "evidence": ["result.json#inference", f"computed compare_paired_columns({a}, {b})"],
                    "limitations": ["配对分析依赖题目给出的配对关系（同一对象/同一批次）；配对假设不成立时结果不可解释。显著不等于重要或因果。"],
                })
                return answer
        if paired_cue and len(nums_m) >= 1 and len(cats_m) >= 1:
            id_cands = [c for c in columns if ID_LIKE_RE.search(str(c)) and c not in (nums_m[0], cats_m[0])]
            if id_cands:
                pr = st.compare_groups(df, nums_m[0], cats_m[0], alpha=alpha, paired=True, subject_col=id_cands[0])
                if pr.get("status") == "ok":
                    answer.update({
                        "status": "supported", "answer": pr.get("interpretation"),
                        "evidence": ["result.json#inference", f"computed paired compare_groups({nums_m[0]} ~ {cats_m[0]} | {id_cands[0]})"],
                        "limitations": ["配对检验假定主体列标识同一观测对象；显著不等于因果。"],
                    })
                    return answer

        # 3. Categorical association
        if relation and len(cats_m) >= 2:
            a, b = cats_m[0], cats_m[1]
            pr = st.categorical_association(df, a, b, alpha=alpha)
            if pr.get("status") == "ok":
                answer.update({
                    "status": "supported", "answer": pr.get("interpretation"),
                    "evidence": ["result.json#inference", f"computed categorical_association({a}, {b})"],
                    "limitations": ["列联表关联受样本量、期望频数与未测量混杂影响；关联不等于因果。"],
                })
                return answer

        # 4. Group comparison (explicit value+group, or group + outcome_hint)
        if cats_m and (nums_m or (outcome_hint and outcome_hint in numeric_cols)) and (comparison or effect or relation):
            num = nums_m[0] if nums_m else outcome_hint
            grp = cats_m[0]
            pr = st.compare_groups(df, num, grp, alpha=alpha)
            if pr.get("status") == "ok":
                gs = pr.get("group_summaries") or {}
                top_grp = max(gs.items(), key=lambda kv: kv[1].get("mean", float("-inf")))[0] if gs else None
                extra = f" 样本均值最高组为 {top_grp}（mean={gs[top_grp]['mean']:.4g}）。" if top_grp else ""
                answer.update({
                    "status": "supported", "answer": (pr.get("interpretation") or "") + extra,
                    "evidence": ["result.json#inference", f"computed compare_groups({num} ~ {grp})"],
                    "limitations": ["组间比较基于观测数据与检验假设；显著不等于重要，也不表示因果。"],
                })
                return answer

        # 5. Correlation between numeric columns
        if relation and len(nums_m) >= 2:
            x, y = nums_m[0], nums_m[1]
            entry = None
            for p in stats.get("correlations", {}).get("pairs", []):
                if {p.get("x"), p.get("y")} == {x, y}:
                    entry = p
                    break
            if entry is None:
                cc = st.correlations(df, [x, y], alpha)
                entry = (cc.get("pairs") or [None])[0]
            if entry and entry.get("pearson", {}).get("r") is not None:
                pv = entry.get("pearson", {})
                sv = entry.get("spearman", {})
                answer.update({
                    "status": "supported",
                    "answer": (f"{x} 与 {y} 的成对完整观测 n={entry.get('n')}：Pearson r={_fmt_num(pv.get('r'), '.3f')}（95% CI {pv.get('ci95')}, p={_fmt_num(pv.get('p_value'), '.3g')}）；"
                               f"Spearman ρ={_fmt_num(sv.get('r'), '.3f')}（p={_fmt_num(sv.get('p_value'), '.3g')}）。相关不等于因果。"),
                    "evidence": ["result.json#correlations", "tables/data_dictionary.csv"],
                    "limitations": ["成对完整观测；未处理混杂，相关非因果。"],
                })
                return answer

        # 6. Regression / effect / predictors
        if effect and len(nums_m) >= 2:
            y, xs = _resolve_regression_pair(text, nums_m, outcome_hint)
            if y and xs:
                model = st.ols_fit(df, y, xs, alpha)
                if model.get("status") == "ok":
                    coef_parts = []
                    for term in xs[:4]:
                        coef = next((c for c in model["coefficients"] if c["term"] == term), None)
                        if coef:
                            coef_parts.append(f"{term} 系数={_fmt_num(coef.get('estimate'), '.3g')}（95% CI {coef.get('ci95')}, p={_fmt_num(coef.get('p_value'), '.3g')}）")
                    answer.update({
                        "status": "supported",
                        "answer": (f"OLS 回归 {y} ~ {', '.join(xs)}：n={model['n']}, R²={_fmt_num(model.get('r_squared'), '.3g')}；"
                                   + "；".join(coef_parts) + "。这是控制该模型变量后的关联，不构成因果效应。"),
                        "evidence": ["result.json#regression", f"computed ols_fit({y} ~ {', '.join(xs)})"],
                        "limitations": ["OLS 仅反映线性关联；未控制未测量混杂、非线性与异方差。"],
                    })
                    return answer
        if effect and len(nums_m) == 1 and stats.get("models"):
            m0 = next((m for m in stats["models"] if m.get("status") == "ok" and (m.get("y") == nums_m[0] or nums_m[0] in m.get("x", []))), None)
            if m0:
                top_terms = sorted([c for c in m0.get("coefficients", []) if c.get("term") != "intercept" and c.get("p_value") is not None],
                                   key=lambda c: c["p_value"])[:3]
                desc_terms = "；".join(f"{c['term']}={_fmt_num(c.get('estimate'), '.3g')} (p={_fmt_num(c.get('p_value'), '.3g')})" for c in top_terms)
                answer.update({
                    "status": "supported",
                    "answer": f"多变量 OLS 模型 {m0['y']} ~ {', '.join(m0['x'])}（n={m0['n']}, R²={_fmt_num(m0.get('r_squared'), '.3g')}）：主要预测项为 {desc_terms}。均为调整后观察性关联，非因果。",
                    "evidence": ["result.json#regression", "result.json#statistics.models"],
                    "limitations": ["自动选入的候选数值预测变量有限，未排除未测量混杂与共线性影响。"],
                })
                return answer

        # 7. Normality / variance assumption check
        if normality_cue and nums_m:
            col = nums_m[0]
            vals = pd.to_numeric(df[col], errors="coerce").dropna().to_numpy(dtype=float)
            nt = st.normality_test(vals, alpha=alpha)
            msg = f"{col} 正态性检验（{nt.get('test')}，n={nt.get('n')}）：统计量={nt.get('statistic')}, p={nt.get('p_value')}，在 α={alpha} 下{'符合正态假设' if nt.get('normal_at_alpha') else '偏离正态假设'}。"
            if cats_m:
                gs = [pd.to_numeric(df.loc[df[cats_m[0]].astype(str) == g, col], errors="coerce").dropna().to_numpy(dtype=float)
                      for g in df[cats_m[0]].dropna().astype(str).unique()]
                vt = st.variance_test(gs, alpha=alpha)
                msg += f" 方差齐性检验（{vt.get('test')}）：p={vt.get('p_value')}，{'方差齐' if vt.get('equal_variance_at_alpha') else '方差不齐'}。"
            answer.update({
                "status": "supported", "answer": msg,
                "evidence": ["result.json#assumptions", f"computed normality_test({col})"],
                "limitations": ["大样本下 Shapiro-Wilk/D'Agostino-Pearson 对轻微偏离亦可能显著，应结合分布图判断。"],
            })
            return answer

        # 8. Data quality / cleaning / missing / outliers / duplicates
        if qc_cue and isinstance(clean_summary, dict) and clean_summary:
            miss = clean_summary.get("missing") or {}
            outl = (clean_summary.get("outliers") or {}).get("columns") or {}
            dups = clean_summary.get("duplicates") or {}
            convs = clean_summary.get("conversions") or {}
            parts = [f"清洗前后行数 {clean_summary.get('n_rows_in')}→{clean_summary.get('n_rows_out')}（去重 {dups.get('n_duplicate_rows_removed', 0)} 行，未插补）"]
            target_cols = mentioned or list(miss.keys())[:5]
            miss_notes = [f"{c}: 缺失 {miss[c]['n_missing']}/{miss[c]['n_total']}" for c in target_cols if c in miss and miss[c].get("n_missing", 0) > 0]
            if miss_notes:
                parts.append("缺失情况：" + "；".join(miss_notes))
            else:
                parts.append("所涉及列无缺失值")
            out_notes = [f"{c}: IQR 离群 {outl[c]['n_outliers_iqr']} 个 / MAD {outl[c]['n_outliers_mad']} 个" for c in target_cols if c in outl and (outl[c].get("n_outliers_iqr", 0) > 0 or outl[c].get("n_outliers_mad", 0) > 0)]
            if out_notes:
                parts.append("离群值（仅标记不删）：" + "；".join(out_notes))
            if convs:
                parts.append("单位换算列：" + "、".join(f"{c}->{v.get('to_unit')}({v.get('n_converted')}行)" for c, v in convs.items()))
            answer.update({
                "status": "supported",
                "answer": "；".join(parts) + "。",
                "evidence": ["result.json#cleaning", "result.json#data_quality_report", "tables/quality_issues_00.csv"],
                "limitations": ["未做任何缺失值插补；离群值仅按 IQR/MAD 规则标记保留。"],
            })
            return answer

        # 9. Descriptive statistics (numeric or categorical)
        if len(nums_m) >= 1 and (descriptive or len(mentioned) == 1):
            col = nums_m[0]
            dd = st.describe_series(df[col], alpha)
            miss_txt = f"{dd['missing_rate']:.1%}" if dd.get("missing_rate") is not None else "NA"
            if dd.get("n", 0) > 0:
                msg_desc = (
                    f"{col}：n={dd['n']}，缺失 {dd['n_missing']}（{miss_txt}）；均值={_fmt_num(dd.get('mean'))}（95% CI {dd.get('ci95_mean')}），"
                    f"中位数={_fmt_num(dd.get('median'))}，SD={_fmt_num(dd.get('sd'))}，IQR=[{_fmt_num(dd.get('q1'))}, {_fmt_num(dd.get('q3'))}]，范围=[{_fmt_num(dd.get('min'))}, {_fmt_num(dd.get('max'))}]。"
                )
            else:
                msg_desc = f"{col}：有效样本 n=0，全部缺失（{dd.get('n_missing')} 个，{miss_txt}）。"
            answer.update({
                "status": "supported",
                "answer": msg_desc,
                "evidence": ["result.json#statistics.descriptive"],
                "limitations": ["描述性统计仅针对当前清洗后的样本。"],
            })
            return answer
        if len(cats_m) >= 1 and (descriptive or comparison or relation or len(mentioned) == 1):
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
            return answer

        answer["answer"] = ("当前数据与自动化分析不足以可靠回答该问题：需要问题中明确的变量、比较或模型设定，"
                            "或需要外部/领域信息。未编造结论。")
        answer["reason"] = ("question could not be mapped to a supported test using the available columns and analysis results"
                            if not mentioned else "question implies causal/domain reasoning or an unsupported model")
    except Exception as exc:
        answer["status"] = "unsupported"
        answer["answer"] = f"自动回答时出错，未编造结果：{exc}"
        answer["reason"] = str(exc)
    return answer


def _answer_questions(questions, stats, df, columns, numeric_cols, alpha, trace, out_dir,
                      scenario=None, clean_summary=None, outcome_hint=None, secondary_tables=None, case=None):
    categorical_cols = [c for c in columns if c not in numeric_cols]
    answers = []
    for i, q in enumerate(questions):
        ans = _answer_single_question(
            q, i, case or {}, stats, df, columns, numeric_cols, categorical_cols, alpha,
            scenario=scenario, clean_summary=clean_summary, outcome_hint=outcome_hint,
        )
        # If unsupported on primary table and secondary tables exist, check secondary tables for column hits
        if ans.get("status") != "supported" and secondary_tables:
            for tlabel, tinfo in secondary_tables.items():
                tdf = tinfo["df"]
                tcols = list(tdf.columns)
                if _column_mentions(q["question"], tcols):
                    alt = _answer_single_question(
                        q, i, case or {}, tinfo.get("stats", {}), tdf, tcols,
                        tinfo.get("numeric", []), tinfo.get("categorical", []), alpha,
                        scenario=None, clean_summary=tinfo.get("clean_summary"),
                        outcome_hint=tinfo.get("outcome_hint"), table_label=tlabel,
                    )
                    if alt.get("status") == "supported":
                        alt["evidence"] = list(dict.fromkeys([f"secondary table: {tlabel}"] + alt.get("evidence", [])))
                        ans = alt
                        break
        answers.append(ans)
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
        lines.append("**组间比较与检验**（自动选择方法；详见 result.json）：\n")
        for c in comps:
            if c.get("status") == "ok":
                lines.append(f"- {c.get('value')} ~ {c.get('group')}：{c.get('interpretation')}")
        lines.append("")
    models = stats.get("models", [])
    if models:
        lines.append("**回归模型**：\n")
        for m in models:
            if m.get("status") == "ok":
                lines.append(
                    f"- {m.get('y')} ~ {', '.join(map(str, m.get('x', [])))}：n={m.get('n')}, "
                    f"R²={_fmt_num(m.get('r_squared'), '.3g')}, adj R²={_fmt_num(m.get('adj_r_squared'), '.3g')}, "
                    f"F p={_fmt_num(m.get('f_p_value'), '.3g')}。系数为其余变量不变时的平均差，非因果。"
                )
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
    lines.append("```bash\npython scripts/run_pipeline.py --input <input_dir> --output <output_dir>\n```\n")
    lines.append(f"- 结果文件：`result.json`；轨迹：`trace.jsonl` / `trace.md`；共 {len(trace)} 步。")
    lines.append("- 原始输入快照：`inputs/`；执行代码快照：`code/`；版本、哈希与参数：`reproduce_manifest.json`。")
    sc.write_text(path, "\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def _post_write_audit(output_dir: Path, case: dict, expected_trace_n: int, min_trace_n: int = 4) -> dict:
    """Read written artifacts back from disk and verify contract, hashes, trace, and status consistency."""
    checks = []

    def add_check(name, passed, detail=""):
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    fields = sc.output_contract(case)[1]
    problems = []
    rpath = output_dir / "result.json"
    ok, msg = sc.validate_json_file(rpath)
    add_check("result_json_parses", ok, msg)
    disk_result = {}
    if ok:
        try:
            raw_text = rpath.read_text(encoding="utf-8")
            disk_result = json.loads(raw_text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"invalid JSON constant {c}")))
            add_check("no_nan_in_json", True, "strict JSON without NaN/Infinity")
        except Exception as exc:
            add_check("no_nan_in_json", False, str(exc))
    else:
        add_check("no_nan_in_json", False, "result.json unreadable")

    if isinstance(disk_result, dict) and disk_result:
        problems = sc.check_contract_fields(disk_result, fields, allow_empty_containers=True)
        add_check("contract_fields_nonempty", not problems, problems)
        st_val = disk_result.get("status")
        errs = disk_result.get("errors") or []
        status_ok = (st_val in ("ok", "partial", "failed")) and not (st_val == "ok" and errs) and not (st_val == "failed" and not errs)
        add_check("status_consistent", status_ok, f"status={st_val!r}, n_errors={len(errs)}")
        add_check("trace_events", expected_trace_n >= min_trace_n, f"{expected_trace_n} events")
        trace_ok = True
        n_lines = 0
        tpath = output_dir / "trace.jsonl"
        if tpath.exists():
            try:
                with open(tpath, encoding="utf-8") as fh:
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
        pipeline_n = len(disk_result.get("pipeline") or [])
        trace_n_val = (disk_result.get("trace") or {}).get("n_events")
        add_check("trace_jsonl_valid", trace_ok and n_lines == expected_trace_n == pipeline_n == trace_n_val,
                  f"lines={n_lines}, expected={expected_trace_n}, pipeline={pipeline_n}, trace.n_events={trace_n_val}")
        figs = disk_result.get("figures") or []
        fig_ok = all(
            (output_dir / entry["file"]).exists()
            and all((output_dir / f["path"]).exists() for f in (entry.get("files") or []) if f.get("path"))
            for entry in figs if isinstance(entry, dict) and entry.get("file")
        )
        add_check("figure_files_exist", fig_ok, f"{len(figs)} figures")
        listed = disk_result.get("files") or {}
        missing_listed = [rel for rel in listed if not (output_dir / rel).exists()]
        size_mismatch = []
        for rel, meta in listed.items():
            if rel == "result.json" or not isinstance(meta, dict) or meta.get("bytes") is None:
                continue
            p = output_dir / rel
            if p.exists() and p.stat().st_size != meta["bytes"]:
                size_mismatch.append(f"{rel} ({meta['bytes']} != {p.stat().st_size})")
        add_check("listed_files_exist", not missing_listed and not size_mismatch,
                  f"missing={missing_listed}, size_mismatch={size_mismatch}" if (missing_listed or size_mismatch) else f"{len(listed)} listed files")
        mpath = output_dir / "reproduce_manifest.json"
        repro_ok = mpath.exists()
        repro_detail = "ok"
        if repro_ok:
            try:
                man = json.loads(mpath.read_text(encoding="utf-8"))
                for entry in (man.get("input_snapshot") or []) + (man.get("code_snapshot") or []):
                    ep = output_dir / entry["path"]
                    if not ep.exists() or sc.sha256_file(ep) != entry.get("sha256"):
                        repro_ok = False
                        repro_detail = f"snapshot mismatch: {entry.get('path')}"
                        break
            except Exception as exc:
                repro_ok = False
                repro_detail = str(exc)
        else:
            repro_detail = "reproduce_manifest.json missing"
        add_check("reproduce_manifest_valid", repro_ok, repro_detail)
        r_md = output_dir / "report.md"
        add_check("report_written", r_md.exists() and r_md.stat().st_size > 0, "report.md present and non-empty")
        cleaning = disk_result.get("cleaning") or {}
        no_imp_ok = (cleaning.get("imputation") == "none") if cleaning else True
        add_check("no_imputation_claimed", no_imp_ok, "imputation=none; audit records all nulling/conversions")
    else:
        add_check("contract_fields_nonempty", False, "result.json root is not an object")

    passed = all(c["passed"] for c in checks)
    return {
        "contract_fields": fields, "contract_field_issues": problems,
        "checks": checks, "passed": passed,
        "n_pass": sum(1 for c in checks if c["passed"]),
        "n_fail": sum(1 for c in checks if not c["passed"]),
    }


def _refresh_file_sizes(output_dir: Path, files: dict) -> dict:
    out = {}
    for rel, meta in files.items():
        m = dict(meta) if isinstance(meta, dict) else {"description": str(meta)}
        p = output_dir / rel
        if rel != "result.json" and p.exists():
            m["bytes"] = p.stat().st_size
        out[rel] = m
    return out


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
        for ce in case.get("_case_errors", []):
            errors.append(ce)
            warnings.append(ce)
        inv = sc.inventory(input_dir)
        inv_df = pd.DataFrame(inv) if inv else pd.DataFrame(columns=["path", "size", "sha256", "suffix", "kind"])
        sc.write_csv(output_dir / "tables" / "inventory.csv", inv_df)
        trace.add("inventory", "清点输入文件", "sci_core.inventory", {"input": str(input_dir)},
                  f"发现 {len(inv)} 个输入文件（不含 case/task）", output="tables/inventory.csv",
                  status="partial" if case.get("_case_errors") else "ok")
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
        sc.write_text(
            output_dir / "report.md",
            f"# 数据分析报告（case: {case.get('case_id')}）\n\n"
            "## 执行状态：failed\n\n输入目录中没有可读的数据表，未执行统计分析与图形生成，未编造结果。\n\n"
            "### 错误记录\n" + "\n".join(f"- {e}" for e in errors) + "\n",
        )
        files = {
            "result.json": {"description": "结构化分析结果（失败状态与契约字段）"},
            "trace.jsonl": {"description": "逐步执行轨迹（JSON Lines）"},
            "trace.md": {"description": "可读版轨迹"},
            "report.md": {"description": "数据分析报告（中文）"},
            "tables/inventory.csv": {"description": "输入文件清单（路径、大小、sha256）"},
        }
        try:
            files.update(sc.write_repro_bundle(input_dir, output_dir, __file__,
                                               params={"alpha": alpha, "no_figures": no_figures},
                                               case_id=case.get("case_id")))
        except Exception as exc:
            warnings.append(f"reproducibility bundle incomplete: {exc}")
        trace.add("validate", "空输入/无可读表诚实失败校验", "run_pipeline._post_write_audit",
                  {"output_dir": str(output_dir)}, "未发现可读数据表，记录诚实失败状态并执行契约与复现包审计。",
                  output="result.json", status="failed")
        trace.close()
        files = _refresh_file_sizes(output_dir, files)
        fail_payload = {
            "summary": "未发现可解析的数据表；未执行分析，未编造结果。",
            "dataset": {"input_dir": str(input_dir), "tables": [], "readable_tables": 0, "file_inventory": "tables/inventory.csv"},
            "data_profile": {}, "cleaning": {"imputation": "none", "not_imputed": True, "tables": []},
            "cleaned_data": [], "cleaning_log": {"n_events": 0, "examples": []},
            "data_quality_report": {"tables": []}, "missing_values": {}, "outliers": {}, "duplicates": {},
            "unit_conversion": {}, "format_conversion": {}, "field_mapping": {}, "rules": {"rules_used": 0},
            "statistics": {}, "inference": [], "effect_sizes": [], "confidence_intervals": [],
            "assumptions": {}, "correlations": {}, "regression": {},
            "scenario": {"status": "not_requested", "reason": "no readable data"},
            "questions": _extract_questions(case, task_md), "answers": [],
            "interpretation": {"status": "failed", "summary": "无可读数据表，未生成推断结论。"},
            "report": {"path": "report.md", "status": "failed"},
            "evidence": {"trace": "trace.jsonl", "inventory": "tables/inventory.csv", "reproduce_manifest": "reproduce_manifest.json"},
            "methods": {}, "limitations": limitations,
            "plan": {"rationale": "inventory -> discover -> fail honestly when no readable tables exist", "items": trace.steps},
            "pipeline": trace.steps,
            "trace": {"jsonl": "trace.jsonl", "markdown": "trace.md", "n_events": trace.n},
            "figures": [], "figure_manifest": {"n_figures": 0},
            "reproduce": "python scripts/run_pipeline.py --input <input_dir> --output <output_dir>",
            "reproducibility": {"manifest": "reproduce_manifest.json", "status": "ok"},
            "validation": {"contract_fields": sc.output_contract(case)[1], "contract_field_issues": [], "checks": [], "passed": None},
            "files": files,
            "error_handling": {"errors": errors, "warnings": warnings,
                               "unreadable_tables": [{"label": sc.label_of(t), "error": t.get("error")} for t in bad_tables]},
        }
        result = sc.build_result(case, fail_payload, files=files, sources=inv, status="failed",
                                 warnings=warnings, errors=errors, limitations=limitations)
        result["validation"] = {"contract_fields": sc.output_contract(case)[1], "contract_field_issues": [], "checks": [], "passed": None}
        sc.write_json(output_dir / "result.json", result)
        result["validation"] = _post_write_audit(output_dir, case, expected_trace_n=trace.n, min_trace_n=4)
        sc.write_json(output_dir / "result.json", result)
        result["validation"] = _post_write_audit(output_dir, case, expected_trace_n=trace.n, min_trace_n=4)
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
    trace.add("profile", "逐表数据画像", "run_pipeline._profile_frame", {"n_tables": len(readable)},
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
            if hint in (sc.label_of(t), t.get("source"), t.get("table"), Path(str(t.get("source", ""))).name):
                primary_label = sc.label_of(t)
                break
    if primary_label is None:
        primary_label = sc.label_of(max(readable, key=lambda t: len(t.get("df", []))))
    df = cleaned_frames.get(primary_label, pd.DataFrame())
    primary_prof = next((p for p in profiles if p["label"] == primary_label), profiles[0])
    primary_clean = next((s for s in clean_summaries if s["label"] == primary_label), {})
    col_types = (primary_clean.get("summary", {}) or {}).get("column_types", {}) if isinstance(primary_clean.get("summary"), dict) else {}
    numeric = _numeric_cols(df, col_types)
    for c in list(numeric):
        if ID_LIKE_RE.search(str(c)) or (rules.get(c, {}) or {}).get("primary_key"):
            numeric.remove(c)
    categorical = _categorical_cols(df, col_types)
    id_cols = [c for c in df.columns if c not in numeric and c not in categorical]
    trace.add("plan", "确定主表与分析变量", "run_pipeline._numeric_cols",
              {"primary_table": primary_label, "n_rows": len(df)},
              f"主表 {primary_label}：n={len(df)}，数值变量 {len(numeric)}，分类变量 {len(categorical)}，结果/分组变量见后续步骤。")

    secondary_tables = {}
    for s in clean_summaries:
        lbl = s.get("label")
        if lbl == primary_label or lbl not in cleaned_frames:
            continue
        sdf = cleaned_frames[lbl]
        stypes = (s.get("summary", {}) or {}).get("column_types", {}) if isinstance(s.get("summary"), dict) else {}
        snum = _numeric_cols(sdf, stypes)
        for c in list(snum):
            if ID_LIKE_RE.search(str(c)) or (rules.get(c, {}) or {}).get("primary_key"):
                snum.remove(c)
        scat = _categorical_cols(sdf, stypes)
        sdesc = {c: st.describe_series(sdf[c], alpha=alpha) for c in snum[:15]} if len(sdf) > 0 else {}
        scorr = st.correlations(sdf, snum[:6], alpha=alpha) if len(sdf) >= 3 and len(snum) >= 2 else {"pairs": []}
        secondary_tables[lbl] = {
            "df": sdf, "numeric": snum, "categorical": scat,
            "clean_summary": s.get("summary", {}),
            "outcome_hint": _outcome_hint(case, snum, sdf),
            "stats": {"descriptive": sdesc, "correlations": scorr},
        }

    # ---------------- statistics ----------------
    stats = {"descriptive": {}, "categorical": {}, "comparisons": [], "correlations": {},
             "categorical_association": [], "models": [], "assumptions": [], "effect_sizes": [], "confidence_intervals": [],
             "secondary_tables": {k: {"n_rows": len(v["df"]), "numeric": v["numeric"], "categorical": v["categorical"],
                                      "descriptive": v["stats"]["descriptive"]} for k, v in secondary_tables.items()}}
    if len(df) == 0:
        errors.append("primary table is empty after cleaning")
        limitations.append(f"主表 `{primary_label}` 清洗后无有效数据行（n=0），跳过统计推断与图形生成。")
        trace.add("describe", "跳过空表统计", "run_pipeline.run", {"primary_table": primary_label, "n_rows": 0},
                  "主表清洗后行数为 0，跳过描述统计、推断检验、回归与绘图。", status="error")
        scenario = {"status": "not_requested", "reason": "primary table is empty after cleaning"}
        fig_result = {"figures": [], "n_figures": 0, "warnings": [], "requested": 0}
    else:
        trace.add("plan", "制定分析计划", "run_pipeline.run", {"numeric": numeric[:12], "categorical": categorical[:12]},
                  "描述统计 → 相关 → 组间检验（检查正态性/方差齐性并选检验）→ 回归（若有结果变量）；仅对相关/组间问题做推断。")
        try:
            for c in numeric[:40]:
                stats["descriptive"][c] = st.describe_series(df[c], alpha=alpha)
            for c in categorical[:30]:
                vc = df[c].map(sc.norm_cell_text)
                vc = vc[vc != ""].value_counts()
                stats["categorical"][c] = {"n": int(len(vc)), "levels": {str(k): int(v) for k, v in vc.head(20).items()},
                                           "n_levels": int(df[c].map(sc.norm_cell_text).replace("", np.nan).nunique())}
            trace.add("describe", "描述性统计（含缺失、分位数、离群标记、95% CI）", "stats_core.describe_series",
                      {"numeric_columns": len(numeric[:40])},
                      f"完成 {min(len(numeric), 40)} 个数值变量的描述统计；未插补；95% 均值 CI 为 t 区间，中位数 CI 为 bootstrap。",
                      output="result.json#statistics.descriptive")
        except Exception as exc:
            errors.append(f"descriptive statistics failed: {exc}")
            trace.add("describe", "描述性统计", "stats_core.describe_series", {}, f"失败：{exc}", status="error")

        try:
            group_candidates = []
            for c in categorical[:4]:
                if 2 <= df[c].map(sc.norm_cell_text).replace("", np.nan).nunique() <= 10:
                    group_candidates.append(c)
            comparisons = []
            for g in group_candidates[:2]:
                for c in numeric[:5]:
                    r = st.compare_groups(df, c, g, alpha=alpha)
                    if r.get("status") == "ok":
                        r["test_id"] = f"C{len(comparisons) + 1}"
                        comparisons.append(r)
                    if len(comparisons) >= 10:
                        break
                if len(comparisons) >= 10:
                    break
            if comparisons:
                adj = st.multiple_adjust([c.get("p_value") for c in comparisons], "bh")
                for c, q in zip(comparisons, adj):
                    c["p_adj_bh"] = q
                    c["reject_null_bh_0_05"] = bool(q is not None and q < 0.05)
            stats["comparisons"] = comparisons
            for c in comparisons:
                es = c.get("effect_size", {})
                stats["effect_sizes"].append({"test_id": c.get("test_id"), "method": c.get("method"),
                                              "effect_size": es, "p_value": c.get("p_value"), "p_adj_bh": c.get("p_adj_bh")})
                ci = c.get("ci95_mean_difference")
                if ci:
                    stats["confidence_intervals"].append({"test_id": c.get("test_id"), "parameter": f"mean difference ({c.get('value')}, {c.get('group')})",
                                                          "ci95": ci, "method": c.get("ci_method")})
                stats["assumptions"].append({"test_id": c.get("test_id"), "value": c.get("value"), "group": c.get("group"),
                                             "assumptions": {k: v for k, v in c.get("assumptions", {}).items() if k in
                                                             ("normality_per_group", "variance", "normality_ok_for_parametric", "all_groups_n_ge_30")},
                                             "selected_method": c.get("method")})
            trace.add("infer", "组间比较与假设检查", "stats_core.compare_groups",
                      {"comparisons": len(comparisons), "alpha": alpha},
                      f"完成 {len(comparisons)} 项比较；方法自动选择（正态性/方差齐性/样本量）；多项比较另给 BH q 值。",
                      output="result.json#statistics.comparisons")
        except Exception as exc:
            errors.append(f"group comparison failed: {exc}")
            trace.add("infer", "组间比较与假设检查", "stats_core.compare_groups", {}, f"失败：{exc}", status="error")

        try:
            corr_cols = numeric[:10]
            stats["correlations"] = st.correlations(df, corr_cols, alpha=alpha) if len(corr_cols) >= 2 else {"pairs": []}
            n_pairs = len(stats["correlations"].get("pairs", []))
            trace.add("correlate", "相关分析（Pearson/Spearman，Fisher-z CI，BH 校正）", "stats_core.correlations",
                      {"columns": corr_cols},
                      f"完成 {n_pairs} 对相关分析（成对完整观测），Pearson 与 Spearman 分别做 BH-FDR 校正。",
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
            for a, b in cat_pairs[:3]:
                r = st.categorical_association(df, a, b, alpha=alpha)
                r["columns"] = [a, b]
                cat_results.append(r)
            stats["categorical_association"] = cat_results
            trace.add("infer", "分类变量关联（卡方/Fisher）", "stats_core.categorical_association",
                      {"pairs": [list(p) for p in cat_pairs[:3]]}, f"完成 {len(cat_results)} 对分类变量关联检验（含期望频数检查）。",
                      output="result.json#statistics.categorical_association")
        except Exception as exc:
            errors.append(f"categorical association failed: {exc}")

        try:
            y = _outcome_hint(case, numeric, df)
            stats["outcome_hint"] = y
            model = {}
            ranks = []
            k = 0
            if y:
                others = [c for c in numeric if c != y]
                y_num = pd.to_numeric(df[y], errors="coerce")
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
                while k > 0 and n_complete < 10 * (k + 2):
                    k -= 1
                if k >= 1:
                    model = st.ols_fit(df, y, [c for _, c in ranks[:k]], alpha=alpha)
                    if model.get("status") == "ok":
                        if y_num.nunique() == 2:
                            model["outcome_note"] = "binary outcome modeled with OLS (linear probability model); coefficients are differences in proportion; consider logistic regression for formal inference"
                            warnings.append(f"outcome {y} is binary; OLS used as a linear probability model, not logistic regression")
                        model["model_id"] = "M1"
                        stats["models"].append(model)
                        stats["confidence_intervals"].append({"parameter": "model R^2", "estimate": model.get("r_squared"),
                                                              "ci95": [None, None],
                                                              "method": "no closed-form CI reported; use bootstrap for R^2 if needed"})
                trace.add("model", "回归建模（OLS）", "stats_core.ols_fit", {"y": y, "predictors": [c for _, c in ranks[:k]]},
                          (f"拟合 OLS：{y} ~ {[c for _, c in ranks[:k]]}；n={model.get('n')}，"
                           f"R²={model.get('r_squared')}；系数为调整后关联，不作因果解释。"
                           if model.get("status") == "ok" else f"未拟合（{model.get('status', 'insufficient_data')}）：{model.get('reason', '样本量不足')}"),
                          output="result.json#statistics.models")
            else:
                trace.add("model", "回归建模（OLS）", "stats_core.ols_fit", {"y": None}, "未找到可用的数值结果变量，跳过回归。")
        except Exception as exc:
            errors.append(f"regression failed: {exc}")
            trace.add("model", "回归建模（OLS）", "stats_core.ols_fit", {}, f"失败：{exc}", status="error")

        # ---------------- scenario ----------------
        scenario = {"status": "not_requested", "reason": "no intervention or hypothetical scenario specified"}
        try:
            scn = _extract_scenario(case, task_md, list(df.columns), numeric)
            scenario = scn or scenario
            if scn:
                y = scn.get("outcome")
                var = scn["variable"]
                if not y or y not in df.columns or y == var:
                    y = _outcome_hint(case, [c for c in numeric if c != var], df)
                others = [c for c in numeric if c not in (y, var)]
                y_num = pd.to_numeric(df[y], errors="coerce") if y and y in df.columns else None
                ranks = []
                if y_num is not None:
                    for c in others:
                        pair = pd.DataFrame({"y": y_num, "x": pd.to_numeric(df[c], errors="coerce")}).dropna()
                        if len(pair) >= 5 and pair["x"].nunique() > 1:
                            rr = pair["x"].corr(pair["y"])
                            if pd.notna(rr):
                                ranks.append((abs(float(rr)), c))
                ranks.sort(reverse=True)
                xs = [var] + [c for _, c in ranks[:3]]
                while y and len(xs) > 1 and len(df[[y] + xs].apply(pd.to_numeric, errors="coerce").dropna()) < 8 * (len(xs) + 1):
                    xs = xs[:-1]
                scn["outcome"] = y
                scn["model_predictors"] = xs
                res = st.ols_predict_delta(df, y, xs, baseline=scn.get("baseline") or {},
                                           intervention={"variable": var, "change_type": scn.get("change_type", "delta"),
                                                         "value": scn.get("value")}, alpha=alpha) if y else {"status": "insufficient_data", "reason": "no outcome column"}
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
                trace.add("scenario", "检查是否指定假设情景", "run_pipeline._extract_scenario", {},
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
                auto_hint = stats.get("outcome_hint") or _outcome_hint(case, numeric, df)
                if not reqs:
                    reqs = vz.plan_from_task_text(task_md, df, outcome_hint=auto_hint)
                if not reqs:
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
            questions, stats, df, list(df.columns), numeric, alpha, trace, output_dir,
            scenario=scenario, clean_summary=primary_clean.get("summary") if isinstance(primary_clean, dict) else None,
            outcome_hint=stats.get("outcome_hint"), secondary_tables=secondary_tables, case=case,
        )
        trace.add("answer", "回答任务中的问题（仅数据支持的问题）", "run_pipeline._answer_questions",
                  {"n_questions": len(questions)},
                  f"共 {len(questions)} 个问题，其中 supported=" + str(sum(1 for a in answers if a.get("status") == "supported")) +
                  f"，unsupported=" + str(sum(1 for a in answers if a.get("status") != "supported")))
    except Exception as exc:
        errors.append(f"question answering failed: {exc}")

    # ---------------- limitations ----------------
    limitations.extend([
        "观察性数据分析只能支持关联性结论，不能自行建立因果关系；所有 p 值与效应量需结合设计、样本量与前提假设解读。",
        "未做插补：缺失值在相应分析中按成对/完全观测处理，可能引入选择偏差；缺失机制未知。",
        "未校正设计效应、重复测量/分层抽样或多重比较（组间整体 BH 校正仅限已执行比较族）；p 值解释需谨慎。",
        "变量含义、单位和业务规则以 case.json/随附字典为准；字典未提供的语义未做断言。",
    ])

    # ---------------- files / result ----------------
    status = "ok"
    if errors:
        status = "partial" if (stats.get("descriptive") or stats.get("models") or any(v["stats"].get("descriptive") for v in secondary_tables.values())) else "failed"
    if clean_summaries and any(s.get("status") == "error" for s in clean_summaries):
        status = "partial" if status == "ok" else status
    summary_text = (
        f"对 {len(readable)} 个数据表完成任务书驱动的审计与无插补清洗，主表 `{primary_label}` 清洗后 n={len(df)}；"
        f"完成 {len(stats.get('descriptive', {}))} 个数值变量描述统计、{len(stats.get('comparisons', []))} 项组间比较、"
        f"{len(stats.get('correlations', {}).get('pairs', []))} 对相关分析与 {len(stats.get('models', []))} 个回归模型、"
        f"{fig_result.get('n_figures', 0)} 幅图。结果仅支持关联性解释；情景分析与问题回答仅在任务明确要求/可支持时给出。"
    )

    files = {}
    for rel, desc in [
        ("result.json", "结构化分析结果（契约字段见 output_contract）"),
        ("trace.jsonl", "逐步执行轨迹（JSON Lines，真实工具调用与观察）"),
        ("trace.md", "可读版轨迹"),
        ("report.md", "数据分析报告（中文）"),
        ("tables/inventory.csv", "输入文件清单（路径、大小、sha256）"),
        ("tables/data_dictionary.csv", "清洗前字段画像与规则描述"),
        ("figures/manifest.json", "图形清单、图注、编码与布局检查"),
    ]:
        p = output_dir / rel
        if p.exists():
            files[rel] = {"description": desc, "bytes": p.stat().st_size}
    for s in clean_summaries:
        for k in ("cleaned_path", "audit_path"):
            if s.get(k) and (output_dir / s[k]).exists():
                files[s[k]] = {"description": "清洗后数据" if k == "cleaned_path" else "清洗审计（逐值修改记录）",
                               "bytes": (output_dir / s[k]).stat().st_size}
    if scenario.get("table") and (output_dir / scenario["table"]).exists():
        files[scenario["table"]] = {"description": "情景/反事实预测结果", "bytes": (output_dir / scenario["table"]).stat().st_size}
    for entry in fig_result.get("figures", []):
        for f in entry.get("files", []):
            if f.get("path") and (output_dir / f["path"]).exists():
                files[f["path"]] = {"description": f"图：{entry.get('title')} ({f['format']})",
                                    "bytes": (output_dir / f["path"]).stat().st_size}
    trace.add("report", "撰写报告与结果汇总", "run_pipeline._write_markdown_report",
              {"primary_table": primary_label}, summary_text, output="report.md")
    try:
        _write_markdown_report(output_dir / "report.md", case.get("case_id"), primary_label,
                              primary_clean.get("summary", {}) if isinstance(primary_clean, dict) else {},
                              primary_prof, stats, fig_result.get("figures", []), scenario, answers,
                              limitations, trace.steps, alpha)
        if (output_dir / "report.md").exists():
            files["report.md"] = {"description": "数据分析报告（中文）", "bytes": (output_dir / "report.md").stat().st_size}
    except Exception as exc:
        errors.append(f"report writing failed: {exc}")

    files["result.json"] = {"description": "结构化分析结果（契约字段、证据链、验证与不确定性）"}
    try:
        files.update(sc.write_repro_bundle(input_dir, output_dir, __file__, params={"alpha": alpha, "no_figures": no_figures},
                                           case_id=case.get("case_id") if isinstance(case, dict) else None))
    except Exception as exc:
        warnings.append(f"reproducibility bundle incomplete: {exc}")

    trace.add("validate", "落盘前输出契约与复现包审计", "run_pipeline._post_write_audit",
              {"output_dir": str(output_dir)}, "固化轨迹、刷新文件字节并执行写后契约/哈希/轨迹一致性校验。",
              output="result.json")
    trace.close()
    files = _refresh_file_sizes(output_dir, files)

    field_mapping = {
        p["label"]: [
            {
                "column": c["column"], "raw_type": c["raw_value_type"],
                "cleaned_type": (next((s.get("summary", {}).get("column_types", {}).get(c["column"])
                                       for s in clean_summaries if s.get("label") == p["label"]), None) or c["raw_value_type"]),
                "declared_unit": c.get("declared_unit"), "target_unit": c.get("target_unit"),
                "rule_applied": c.get("rule_applied"), "description": c.get("description"),
            }
            for c in p.get("columns", [])
        ]
        for p in profiles
    }
    interpretation_summary = {
        "summary": summary_text,
        "key_comparisons": [{"test_id": c.get("test_id"), "value": c.get("value"), "group": c.get("group"),
                             "method": c.get("method"), "p_value": c.get("p_value"), "p_adj_bh": c.get("p_adj_bh"),
                             "interpretation": c.get("interpretation")} for c in stats.get("comparisons", [])],
        "key_models": [{"model_id": m.get("model_id"), "y": m.get("y"), "x": m.get("x"),
                        "r_squared": m.get("r_squared"), "f_p_value": m.get("f_p_value"),
                        "interpretation": m.get("interpretation")} for m in stats.get("models", [])],
        "questions_answered": [{"question_id": a.get("question_id"), "status": a.get("status"), "answer": a.get("answer")} for a in answers],
        "note": "所有结论基于观察性数据统计关联，非因果推断。",
    }
    payload = {
        "summary": summary_text,
        "dataset": {"input_dir": str(input_dir), "primary_table": primary_label,
                    "n_tables": len(tables), "readable_tables": len(readable),
                    "tables": [{"label": p["label"], "n_rows": p["n_rows"], "n_columns": p["n_columns"]} for p in profiles],
                    "file_inventory": "tables/inventory.csv"},
        "data_profile": {"tables": profiles, "primary_table": primary_prof,
                         "data_dictionary": "tables/data_dictionary.csv"},
        "field_mapping": field_mapping,
        "rules": {"rules_used": len(rules), "field_rules": rules, "global_rules": globals_, "rule_warnings": rule_warnings},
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
        "unit_conversion": {s["label"]: s.get("summary", {}).get("conversions") for s in clean_summaries} if all(isinstance(s.get("summary"), dict) for s in clean_summaries) else {},
        "format_conversion": {s["label"]: s.get("summary", {}).get("format_normalizations") for s in clean_summaries} if all(isinstance(s.get("summary"), dict) for s in clean_summaries) else {},
        "statistics": stats,
        "inference": stats.get("comparisons", []),
        "effect_sizes": stats.get("effect_sizes", []),
        "confidence_intervals": stats.get("confidence_intervals", []),
        "assumptions": {"multiple_testing": "Benjamini-Hochberg q-values reported for group comparisons and correlations; pairwise ANOVAs also report Holm-adjusted p",
                        "tests": stats.get("assumptions", []),
                        "regression": [m.get("assumptions") for m in stats.get("models", []) if isinstance(m, dict)]},
        "correlations": stats.get("correlations", {}),
        "regression": {"models": stats.get("models", []),
                       "note": "OLS is used for association; coefficient = adjusted mean difference; no causal claim."},
        "scenario": scenario,
        "questions": questions,
        "answers": answers,
        "interpretation": interpretation_summary,
        "report": {"path": "report.md", "summary": summary_text},
        "evidence": {"trace": "trace.jsonl", "data_dictionary": "tables/data_dictionary.csv",
                     "quality_issues": [s.get("audit_path") for s in clean_summaries if s.get("audit_path")],
                     "reproduce_manifest": "reproduce_manifest.json", "figures_manifest": "figures/manifest.json"},
        "plan": {"rationale": "profile -> rule-aware cleaning -> descriptive -> inferential checks -> regression -> scenario (if requested) -> figures -> report -> post_write_audit",
                 "items": trace.steps},
        "pipeline": trace.steps,
        "trace": {"jsonl": "trace.jsonl", "markdown": "trace.md", "n_events": trace.n},
        "figures": fig_result.get("figures", []),
        "figure_manifest": {"path": "figures/manifest.json", "n_figures": fig_result.get("n_figures", 0)},
        "methods": {"descriptives": "t CI for mean; percentile bootstrap CI for median (400 resamples, seed 20261224)",
                    "group_comparison": "Shapiro-Wilk/normaltest + Levene; Welch/Student t or Mann-Whitney; ANOVA/Welch ANOVA/Kruskal-Wallis; effect sizes and CIs",
                    "correlation": "Pearson and Spearman with Fisher-z CI; BH-FDR within each method",
                    "regression": "OLS with HC-free classical SE; assumptions diagnostics (residual normality); scenario prediction via coefficient covariance",
                    "cleaning": "no imputation; unit conversion; hard bounds; dedupe; outliers flagged only",
                    "figures": "matplotlib Agg, 300 dpi, PNG/PDF/SVG; Okabe-Ito palette, markers and hatches; renderer text layout audit"},
        "uncertainty": limitations,
        "limitations": limitations,
        "error_handling": {"errors": errors, "warnings": warnings,
                           "unreadable_tables": [{"label": sc.label_of(t), "error": t.get("error")} for t in bad_tables]},
        "reproduce": "python scripts/run_pipeline.py --input <input_dir> --output <output_dir>",
        "reproducibility": {"manifest": "reproduce_manifest.json", "inputs_dir": "inputs/", "code_dir": "code/", "status": "ok"},
        "validation": {"contract_fields": sc.output_contract(case)[1], "contract_field_issues": [], "checks": [], "passed": None},
        "files": files,
    }
    result = sc.build_result(case, payload, files=files, sources=inv, status=status,
                             warnings=warnings, errors=errors, limitations=limitations)
    fields = sc.output_contract(case)[1]
    result["validation"] = {"contract_fields": fields, "contract_field_issues": [], "checks": [], "passed": None}
    sc.write_json(output_dir / "result.json", result)

    # Post-write audit: read back from disk, validate, update validation, and re-verify on disk
    result["validation"] = _post_write_audit(output_dir, case, expected_trace_n=trace.n, min_trace_n=5)
    sc.write_json(output_dir / "result.json", result)
    result["validation"] = _post_write_audit(output_dir, case, expected_trace_n=trace.n, min_trace_n=5)
    sc.write_json(output_dir / "result.json", result)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Multi-step scientific data analysis agent")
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
