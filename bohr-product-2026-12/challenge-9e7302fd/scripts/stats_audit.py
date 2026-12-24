#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic statistical, arithmetic, and methodological pre-audit signal generator."""
import sys

sys.dont_write_bytecode = True

import math
import re

# Match: est (95% CI low - high, p=0.03) or est (95% CI: low to high) ... p=0.03
_CI_BLOCK_RE = re.compile(
    r"(?P<est>-?\d+(?:\.\d+)?)\s*"
    r"[(（]\s*(?:95%\s*(?:CI|置信区间)|CI)\s*[:：]?\s*"
    r"(?P<low>-?\d+(?:\.\d+)?)\s*(?:to|至|~|～|,|，|—|–|-)\s*(?P<high>-?\d+(?:\.\d+)?)"
    r"(?:\s*[,，;；]\s*[pP]\s*(?P<pop>[=<>≤≥])\s*(?P<pval>\d*\.?\d+(?:[eE][+-]?\d+)?))?"
    r"\s*[)）]",
    re.I,
)
_PVAL_RE = re.compile(r"\b[pP]\s*([=<>≤≥])\s*(\d*\.?\d+(?:[eE][+-]?\d+)?)")
_RATIO_CTX_RE = re.compile(
    r"\b(?:OR|HR|RR|IRR|aOR|aHR|odds\s+ratio|hazard\s+ratio|risk\s+ratio)\b|优势比|风险比|比值比",
    re.I,
)
_TOTAL_N_RE = re.compile(
    r"(?:共纳入|纳入|入组|enrolled|recruited|included|total\s+of)\s*(\d{2,6})\s*(?:名|例|patients|subjects|participants|cases)",
    re.I,
)
_PCT_1DP_RE = re.compile(r"(?<!\d)(\d{1,2}\.\d)\s*[%％]")
_SINGLE_N_RE = re.compile(r"(?:\bn\s*=\s*|共\s*)(\d{1,2})\s*(?:名|例|patients|subjects|participants)?", re.I)

_MULTI_GROUP_RE = re.compile(r"三组|四组|五组|多组|[3-9]\s*groups?|three\s+groups?|four\s+groups?|multiple\s+groups?", re.I)
_PAIRWISE_TEST_RE = re.compile(r"t\s*检验|t[- ]test|Mann[- ]Whitney|Wilcoxon\s+rank[- ]sum", re.I)
_CORRECTION_RE = re.compile(
    r"Bonferroni|Holm|Tukey|Scheff[eé]|Dunnett|FDR|Benjamini|ANOVA|方差分析|Kruskal[- ]Wallis|多重比较校正|校正后|adjusted\s+p",
    re.I,
)
_NEGATED_CORRECTION_RE = re.compile(
    r"(?:未|没有|未曾)(?:报告|做|进行|采用|使用|说明)?[^。；\n]{0,12}(?:多重比较|校正|调整)"
    r"|(?:without|no)\s+(?:multiple[- ]comparison|multiplicity|Bonferroni|Holm|FDR)?\s*(?:correction|adjustment)"
    r"|uncorrected|unadjusted",
    re.I,
)

_OBS_DESIGN_RE = re.compile(r"横断面|回顾性|病例对照|观察性|相关性分析|cross[- ]sectional|retrospective|case[- ]control|observational", re.I)
_CAUSAL_CLAIM_RE = re.compile(r"证明.*因果|直接导致|引起|causes\b|proves\s+(?:a\s+)?causal|causal\s+effect\s+of", re.I)


def _snippet(text, start, end, pad=40):
    s = max(0, start - pad)
    e = min(len(text), end + pad)
    return text[s:e].strip()


def _loc_dict(chunk):
    loc = {"material_id": chunk["material_id"], "section": chunk["section"], "paragraph": chunk["paragraph"]}
    if chunk.get("page") is not None:
        loc["page"] = f"第{chunk['page']}页"
    if chunk.get("table"):
        loc["table"] = chunk["table"]
    if chunk.get("figure"):
        loc["figure"] = chunk["figure"]
    return loc


def run_pre_audit(chunks):
    """Run deterministic pre-audit over indexed chunks; return list of candidate signals and facet cues."""
    signals = []
    full_text = "\n".join(c["text"] for c in chunks)
    is_observational = bool(_OBS_DESIGN_RE.search(full_text))

    abstract_pvals = []
    body_pvals = []
    total_ns = []

    for chunk in chunks:
        if chunk.get("kind") == "heading":
            continue
        txt = chunk["text"]
        loc = _loc_dict(chunk)
        sec_lower = str(chunk.get("section", "")).lower()

        # 1. CI vs estimate vs p-value arithmetic checks
        for m in _CI_BLOCK_RE.finditer(txt):
            try:
                est = float(m.group("est"))
                low = float(m.group("low"))
                high = float(m.group("high"))
            except ValueError:
                continue
            quote = txt.strip() if len(txt.strip()) <= 260 else _snippet(txt, m.start(), m.end())
            pop = m.group("pop")
            pval_str = m.group("pval")
            if pop is None:
                # Look for a p-value in the same sentence after the CI
                tail = txt[m.end():m.end() + 60]
                pm = _PVAL_RE.search(tail)
                if pm:
                    pop, pval_str = pm.group(1), pm.group(2)

            if low > high:
                signals.append({
                    "signal_type": "ci_inverted_bounds",
                    "facet": "结果报告",
                    "suggested_type": "fact_error",
                    "location": loc,
                    "quote": quote,
                    "note": f"95% CI 下限 {low} 大于上限 {high}，区间边界倒置。",
                })
                continue
            if est < low or est > high:
                signals.append({
                    "signal_type": "estimate_outside_ci",
                    "facet": "结果报告",
                    "suggested_type": "fact_error",
                    "location": loc,
                    "quote": quote,
                    "note": f"点估计 {est} 不在自身报告的 95% CI [{low}, {high}] 内。",
                })

            ctx_before = txt[max(0, m.start() - 50):m.start()]
            is_ratio = bool(_RATIO_CTX_RE.search(ctx_before))
            null_val = 1.0 if is_ratio else 0.0

            if pval_str is not None:
                try:
                    pval = float(pval_str)
                except ValueError:
                    pval = None
                if pval is not None:
                    ci_excludes_null = (high < null_val) or (low > null_val)
                    ci_includes_null = (low <= null_val <= high)
                    if ci_excludes_null and ((pop in ("=", ">", "≥") and pval >= 0.05) or (pop in (">", "≥") and pval >= 0.05)):
                        signals.append({
                            "signal_type": "ci_p_null_contradiction",
                            "facet": "统计方法",
                            "suggested_type": "fact_error",
                            "location": loc,
                            "quote": quote,
                            "note": f"95% CI [{low}, {high}] 不包含无效值 {null_val}，但报告 p{pop}{pval} >= 0.05。",
                        })
                    elif ci_includes_null and ((pop in ("=", "<", "≤") and pval < 0.05)):
                        signals.append({
                            "signal_type": "ci_p_null_contradiction",
                            "facet": "统计方法",
                            "suggested_type": "fact_error",
                            "location": loc,
                            "quote": quote,
                            "note": f"95% CI [{low}, {high}] 包含无效值 {null_val}，但报告 p{pop}{pval} < 0.05。",
                        })
                    elif pop == "=" and 0.0 < pval < 1.0:
                        if is_ratio and est > 0 and low > 0 and high > 0:
                            se = (math.log(high) - math.log(low)) / (2.0 * 1.95996398454)
                            z = abs(math.log(est)) / se if se > 0 else 0.0
                        else:
                            se = (high - low) / (2.0 * 1.95996398454)
                            z = abs(est - null_val) / se if se > 0 else 0.0
                        if se > 0:
                            p_imp = math.erfc(z / math.sqrt(2.0))
                            ratio_diff = max(p_imp, pval) / max(min(p_imp, pval), 1e-12)
                            if (p_imp < 0.005 and pval >= 0.02) or (pval < 0.005 and p_imp >= 0.02) or (ratio_diff >= 6.0 and max(p_imp, pval) >= 0.01):
                                signals.append({
                                    "signal_type": "ci_p_precision_mismatch",
                                    "facet": "统计方法",
                                    "suggested_type": "statistical",
                                    "location": loc,
                                    "quote": quote,
                                    "note": f"按正态近似由 95% CI [{low}, {high}] 与点估计 {est} 推算双侧 p≈{p_imp:.4g}，与报告 p={pval} 差异较大（需核对是否为小样本 t 分布、单侧检验或笔误）。",
                                })

        # 2. GRIM / percentage-integer consistency check
        n_matches = _SINGLE_N_RE.findall(txt)
        if len(set(n_matches)) == 1:
            n_val = int(n_matches[0])
            if 2 <= n_val <= 99:
                for pm in _PCT_1DP_RE.finditer(txt):
                    pct = float(pm.group(1))
                    feasible = any(abs(100.0 * k / n_val - pct) <= 0.055 for k in range(n_val + 1))
                    if not feasible:
                        signals.append({
                            "signal_type": "grim_percentage_inconsistency",
                            "facet": "结果报告",
                            "suggested_type": "fact_error",
                            "location": loc,
                            "quote": txt.strip() if len(txt.strip()) <= 260 else _snippet(txt, pm.start(), pm.end()),
                            "note": f"分母 n={n_val} 时，不存在整数分子 k 使 k/{n_val} 四舍五入为 {pct:.1f}%（需核对实际有效分母或缺失值排除）。",
                        })

        # 3. Multiplicity risk
        if _MULTI_GROUP_RE.search(txt) and _PAIRWISE_TEST_RE.search(txt) and (
            _NEGATED_CORRECTION_RE.search(txt) or not _CORRECTION_RE.search(txt)
        ):
            signals.append({
                "signal_type": "missing_multiplicity_correction",
                "facet": "统计方法",
                "suggested_type": "statistical",
                "location": loc,
                "quote": txt.strip()[:260],
                "note": "出现多组（>=3组）与两两检验关键词，但同段未见多重比较校正或整体检验（如 ANOVA/Tukey/Holm/Bonferroni）。",
            })

        # 4. Imprecise p-values (<0.05 without exact p)
        for pm in _PVAL_RE.finditer(txt):
            op, pstr = pm.group(1), pm.group(2)
            if op in ("<", ">") and pstr in ("0.05", "0.01", "0.001"):
                signals.append({
                    "signal_type": "imprecise_p_value",
                    "facet": "结果报告",
                    "suggested_type": "reporting",
                    "location": loc,
                    "quote": txt.strip() if len(txt.strip()) <= 260 else _snippet(txt, pm.start(), pm.end()),
                    "note": f"仅报告阈值形式 p{op}{pstr}，若未在其他位置报告精确 p 值与效应量/置信区间，属于报告不完整。",
                })

        # 5. Observational design causal overclaiming
        if is_observational and _CAUSAL_CLAIM_RE.search(txt):
            signals.append({
                "signal_type": "causal_overclaiming",
                "facet": "研究设计",
                "suggested_type": "methodological",
                "location": loc,
                "quote": txt.strip()[:260],
                "note": "全稿含观察性/横断面/相关性设计表述，但本段出现因果推断措辞，请核对设计能否支持因果结论。",
            })

        # Collect N and p-values for cross-section consistency check
        for nm in _TOTAL_N_RE.finditer(txt):
            total_ns.append((int(nm.group(1)), loc, txt.strip()[:260]))
        for pm in _PVAL_RE.finditer(txt):
            if pm.group(1) == "=":
                entry = (pm.group(2), loc, txt.strip()[:260])
                if "摘要" in sec_lower or "abstract" in sec_lower:
                    abstract_pvals.append(entry)
                elif any(k in sec_lower for k in ("结果", "result", "表", "table")) or chunk.get("table"):
                    body_pvals.append(entry)

    # 6. Cross-section Total-N inconsistency
    distinct_ns = {}
    for nval, loc, q in total_ns:
        distinct_ns.setdefault(nval, (loc, q))
    if len(distinct_ns) > 1:
        items = list(distinct_ns.items())
        n1, (l1, q1) = items[0]
        n2, (l2, q2) = items[1]
        signals.append({
            "signal_type": "cross_section_sample_size_mismatch",
            "facet": "样本量与效能",
            "suggested_type": "fact_error",
            "location": l1,
            "quote": q1,
            "note": f"不同位置报告的纳入总样本量不一致：{n1}（{l1.get('section')}）vs {n2}（{l2.get('section')}，引句：{q2[:80]}）。",
        })

    # 7. Cross-section Abstract vs Results/Table p-value mismatch
    abs_set = {p for p, _, _ in abstract_pvals}
    body_set = {p for p, _, _ in body_pvals}
    if abstract_pvals and body_pvals and not abs_set.issubset(body_set):
        for p_abs, loc_abs, q_abs in abstract_pvals:
            if p_abs not in body_set:
                p_b, loc_b, q_b = body_pvals[0]
                signals.append({
                    "signal_type": "abstract_body_pvalue_mismatch",
                    "facet": "结果报告",
                    "suggested_type": "fact_error",
                    "location": loc_abs,
                    "quote": q_abs,
                    "note": f"摘要报告 p={p_abs}，但正文结果/表格中未见该 p 值（正文见 p={p_b}，位于 {loc_b.get('section')}：{q_b[:80]}），请核对是否同一指标矛盾。",
                })

    # 8. Manuscript-level reporting presence summary (for 5 facets coverage hints)
    reporting_cues = {
        "randomization_or_design": bool(re.search(r"随机|对照|队列|横断面|病例对照|random|cohort|cross[- ]sectional|case[- ]control", full_text, re.I)),
        "blinding": bool(re.search(r"盲法|双盲|单盲|blind", full_text, re.I)),
        "sample_size_calc": bool(re.search(r"样本量估算|样本量计算|把握度|检验效能|power|sample\s+size\s+(?:calculat|estimat)", full_text, re.I)),
        "missing_data": bool(re.search(r"缺失值|失访|剔除|插补|missing\s+data|imput|attrition|drop[- ]?out", full_text, re.I)),
        "effect_size_or_ci": bool(re.search(r"置信区间|95%\s*CI|效应量|effect\s+size|Cohen|OR\b|HR\b|RR\b", full_text, re.I)),
        "ethics_or_registration": bool(re.search(r"伦理|知情同意|临床注册|ethics|IRB|consent|ClinicalTrials|ChiCTR", full_text, re.I)),
    }
    return {"signals": signals, "reporting_cues": reporting_cues}
