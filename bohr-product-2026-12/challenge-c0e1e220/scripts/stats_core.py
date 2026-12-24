"""Statistical helpers with explicit assumption checks, automatic parametric/non-parametric
routing, post-hoc tests (Tukey HSD, Games-Howell, Dunn), effect sizes, 95% CIs,
multiple-testing corrections (Holm & BH-FDR), OLS/logistic regression diagnostics,
and anti-causal-overclaiming interpretation guardrails.
"""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd
from scipy import optimize, stats

BOOTSTRAP_SAMPLES = 400
BOOTSTRAP_SEED = 20261224
EPS = 1e-12


def _arr(x):
    return pd.to_numeric(pd.Series(x), errors="coerce").dropna().to_numpy(dtype=float)


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _safe_skew(a):
    a = np.asarray(a, dtype=float)
    if len(a) <= 2 or float(np.ptp(a)) <= EPS:
        return None
    v = float(stats.skew(a, bias=False))
    return v if math.isfinite(v) else None


def _safe_kurtosis(a):
    a = np.asarray(a, dtype=float)
    if len(a) <= 3 or float(np.ptp(a)) <= EPS:
        return None
    v = float(stats.kurtosis(a, bias=False))
    return v if math.isfinite(v) else None


def mean_ci(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    if n < 2:
        return [None, None]
    m = float(a.mean())
    sd = float(a.std(ddof=1))
    if not math.isfinite(sd):
        return [None, None]
    if sd <= EPS:
        return [m, m]
    se = sd / math.sqrt(n)
    t = float(stats.t.ppf(1 - alpha / 2, n - 1))
    return [float(m - t * se), float(m + t * se)]


def bootstrap_ci(a, func, n_boot=BOOTSTRAP_SAMPLES, seed=BOOTSTRAP_SEED, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    if n < 3:
        return [None, None]
    if float(np.ptp(a)) <= EPS:
        val = _num(func(a))
        return [val, val] if val is not None else [None, None]
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(int(n_boot)):
        vals.append(func(rng.choice(a, size=n, replace=True)))
    vals = np.asarray(vals, dtype=float)
    vals = vals[np.isfinite(vals)]
    if len(vals) == 0:
        return [None, None]
    return [float(np.percentile(vals, 100 * alpha / 2)), float(np.percentile(vals, 100 * (1 - alpha / 2)))]


def describe_series(s, alpha=0.05, outlier_k=1.5, bootstrap_median_ci=True):
    numeric = pd.to_numeric(pd.Series(s), errors="coerce")
    n_total = int(len(numeric))
    vals = numeric.dropna().to_numpy(dtype=float)
    n = int(len(vals))
    out = {
        "n_total": n_total, "n": n, "n_missing": n_total - n,
        "missing_rate": (n_total - n) / n_total if n_total else None,
    }
    if n == 0:
        out["is_constant"] = None
        return out
    mean = float(vals.mean())
    sd = float(vals.std(ddof=1)) if n > 1 else None
    is_const = bool(n >= 1 and float(np.ptp(vals)) <= EPS)
    q1 = float(np.percentile(vals, 25))
    q3 = float(np.percentile(vals, 75))
    iqr = float(q3 - q1)
    med = float(np.median(vals))
    out.update({
        "mean": mean, "sd": sd, "sem": float(sd / math.sqrt(n)) if sd is not None else None,
        "ci95_mean": mean_ci(vals, alpha),
        "ci95_mean_method": (f"degenerate (zero variance, n={n})" if is_const and n >= 2
                             else (f"t interval, df={n - 1}, alpha={alpha}" if n >= 2 else "unavailable (n < 2)")),
        "median": med, "min": float(vals.min()), "max": float(vals.max()),
        "range": float(vals.max() - vals.min()),
        "q1": q1, "q3": q3, "iqr": iqr,
        "skewness": _safe_skew(vals),
        "kurtosis_excess": _safe_kurtosis(vals),
        "cv": (sd / abs(mean)) if (sd is not None and abs(mean) > EPS) else None,
        "is_constant": is_const,
        "definition_unit": "same as source column",
    })
    if bootstrap_median_ci and n >= 4:
        out["ci95_median"] = bootstrap_ci(vals, np.median, seed=BOOTSTRAP_SEED, alpha=alpha)
        out["ci95_median_method"] = f"percentile bootstrap, {BOOTSTRAP_SAMPLES} resamples, seed={BOOTSTRAP_SEED}"
    else:
        out["ci95_median"] = [None, None]
        out["ci95_median_method"] = "unavailable (n < 4)"
    lo, hi = q1 - outlier_k * iqr, q3 + outlier_k * iqr
    out["outlier_rule"] = f"IQR rule (Q1-{outlier_k}*IQR, Q3+{outlier_k}*IQR); flag only"
    out["outlier_bounds"] = [lo, hi]
    out["n_outliers_iqr"] = int(((vals < lo) | (vals > hi)).sum()) if iqr > 0 else 0
    mad = float(np.median(np.abs(vals - med)))
    if mad > EPS:
        out["n_outliers_mad"] = int((0.6745 * np.abs(vals - med) / mad > 3.5).sum())
        out["mad_outlier_rule"] = "Iglewicz-Hoaglin modified Z = 0.6745*|x-median|/MAD > 3.5 (flag only)"
    else:
        out["n_outliers_mad"] = 0
        out["mad_outlier_rule"] = "MAD = 0; modified Z undefined"
    return out


def normality_test(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    a = a[np.isfinite(a)]
    n = len(a)
    res = {"n": int(n), "alpha": alpha, "skewness": _safe_skew(a), "is_constant": False}
    if n < 3:
        res.update({"test": None, "statistic": None, "p_value": None, "normal_at_alpha": None,
                    "note": "n < 3; Shapiro-Wilk requires n >= 3"})
        return res
    if float(np.ptp(a)) <= EPS or float(a.std(ddof=1)) <= EPS:
        res.update({"test": "Shapiro-Wilk", "statistic": None, "p_value": None, "normal_at_alpha": False,
                    "is_constant": True, "note": "constant input (zero variance); normality test undefined"})
        return res
    try:
        if 3 <= n <= 5000:
            st_val, p = stats.shapiro(a)
            res.update({"test": "Shapiro-Wilk", "statistic": float(st_val), "p_value": float(p),
                        "normal_at_alpha": bool(p >= alpha),
                        "note": "failure to reject normality does not prove exact normality, especially at small n"})
        else:
            st_val, p = stats.normaltest(a)
            res.update({"test": "D'Agostino-Pearson", "statistic": float(st_val), "p_value": float(p),
                        "normal_at_alpha": bool(p >= alpha),
                        "note": "Shapiro-Wilk limited to n<=5000; used D'Agostino-Pearson omnibus test"})
    except Exception as exc:
        res.update({"test": None, "statistic": None, "p_value": None, "normal_at_alpha": None, "note": str(exc)})
    return res


def variance_test(groups, alpha=0.05):
    gs = [np.asarray(g, dtype=float) for g in groups if len(g) >= 2]
    if len(gs) < 2:
        return {"test": "Levene (median)", "statistic": None, "df1": None, "df2": None,
                "p_value": None, "equal_variance_at_alpha": None, "zero_variance_groups": []}
    zero_var_idx = [i for i, g in enumerate(gs) if float(g.var(ddof=1)) <= EPS]
    k = len(gs)
    n_tot = sum(len(g) for g in gs)
    if len(zero_var_idx) == k:
        return {"test": "Levene (median)", "statistic": None, "df1": k - 1, "df2": n_tot - k,
                "p_value": None, "equal_variance_at_alpha": None, "alpha": alpha,
                "zero_variance_groups": zero_var_idx,
                "note": "all groups have zero variance; variance homogeneity test degenerate"}
    try:
        st_val, p = stats.levene(*gs, center="median")
        res = {"test": "Levene (median / Brown-Forsythe)", "statistic": _num(st_val),
               "df1": int(k - 1), "df2": int(n_tot - k),
               "p_value": _num(p),
               "equal_variance_at_alpha": bool(p >= alpha) if math.isfinite(float(p)) else None,
               "alpha": alpha, "zero_variance_groups": zero_var_idx}
        if not zero_var_idx and all(len(g) >= 3 for g in gs):
            try:
                sb, pb = stats.bartlett(*gs)
                res["bartlett"] = {"statistic": _num(sb), "df": int(k - 1), "p_value": _num(pb),
                                   "equal_variance_at_alpha": bool(pb >= alpha) if math.isfinite(float(pb)) else None}
            except Exception:
                pass
        return res
    except Exception as exc:
        return {"test": "Levene (median)", "statistic": None, "p_value": None,
                "equal_variance_at_alpha": None, "zero_variance_groups": zero_var_idx, "error": str(exc)}


def _group_summary(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    q1 = float(np.percentile(a, 25))
    q3 = float(np.percentile(a, 75))
    return {
        "n": int(n), "mean": float(a.mean()), "sd": float(a.std(ddof=1)) if n > 1 else None,
        "sem": float(a.std(ddof=1) / math.sqrt(n)) if n > 1 else None,
        "ci95_mean": mean_ci(a, alpha),
        "median": float(np.median(a)), "q1": q1, "q3": q3, "iqr": float(q3 - q1),
        "min": float(a.min()), "max": float(a.max()),
        "is_constant": bool(float(np.ptp(a)) <= EPS),
    }


def hedges_g(a, b, alpha=0.05):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return {"cohen_d": None, "hedges_g": None, "ci95_cohen_d": [None, None], "ci95_hedges_g": [None, None],
                "ci_method": "unavailable (n < 2)", "correction_J": None, "pooled_sd": None}
    s1, s2 = float(a.std(ddof=1)), float(b.std(ddof=1))
    sp = math.sqrt(((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / (n1 + n2 - 2))
    j = 1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0) if (n1 + n2) > 3 else 1.0
    if sp <= EPS:
        diff = float(a.mean() - b.mean())
        d = 0.0 if abs(diff) <= EPS else None
        g = 0.0 if d == 0.0 else None
        return {"cohen_d": d, "hedges_g": g, "ci95_cohen_d": [None, None], "ci95_hedges_g": [None, None],
                "ci_method": "unavailable (pooled SD = 0)", "correction_J": float(j), "pooled_sd": 0.0}
    d = float((a.mean() - b.mean()) / sp)
    g = float(d * j)
    se_d = math.sqrt((n1 + n2) / (n1 * n2) + d * d / (2.0 * (n1 + n2)))
    se_g = se_d * j
    z = float(stats.norm.ppf(1 - alpha / 2))
    ci_d = [float(d - z * se_d), float(d + z * se_d)]
    ci_g = [float(g - z * se_g), float(g + z * se_g)]
    return {"cohen_d": d, "hedges_g": g, "ci95_cohen_d": ci_d, "ci95_hedges_g": ci_g,
            "ci_method": "Hedges-Olkin asymptotic normal interval", "correction_J": float(j), "pooled_sd": float(sp)}


def _hodges_lehmann_two_sample(a, b, alpha=0.05):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        return None, [None, None]
    if n1 * n2 <= 40000:
        est = float(np.median(a[:, None] - b[None, :]))
    else:
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        ia = rng.integers(0, n1, size=20000)
        ib = rng.integers(0, n2, size=20000)
        est = float(np.median(a[ia] - b[ib]))
    if n1 < 3 or n2 < 3 or (float(np.ptp(a)) <= EPS and float(np.ptp(b)) <= EPS):
        return est, [est, est] if (float(np.ptp(a)) <= EPS and float(np.ptp(b)) <= EPS) else [None, None]
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    n_boot = min(BOOTSTRAP_SAMPLES, 250)
    boots = []
    for _ in range(n_boot):
        ba = rng.choice(a, size=n1, replace=True)
        bb = rng.choice(b, size=n2, replace=True)
        if n1 * n2 <= 10000:
            boots.append(float(np.median(ba[:, None] - bb[None, :])))
        else:
            ia = rng.integers(0, n1, size=2000)
            ib = rng.integers(0, n2, size=2000)
            boots.append(float(np.median(ba[ia] - bb[ib])))
    ci = [float(np.percentile(boots, 100 * alpha / 2)), float(np.percentile(boots, 100 * (1 - alpha / 2)))]
    return est, ci


def _rank_biserial_two_sample(a, b, alpha=0.05):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        return None, [None, None]
    u_stat, _ = stats.mannwhitneyu(a, b, alternative="two-sided")
    r_rb = float(2.0 * float(u_stat) / (n1 * n2) - 1.0)
    if n1 < 3 or n2 < 3:
        return r_rb, [None, None]
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    n_boot = min(BOOTSTRAP_SAMPLES, 250)
    boots = []
    for _ in range(n_boot):
        ba = rng.choice(a, size=n1, replace=True)
        bb = rng.choice(b, size=n2, replace=True)
        u_b, _ = stats.mannwhitneyu(ba, bb, alternative="two-sided")
        boots.append(2.0 * float(u_b) / (n1 * n2) - 1.0)
    ci = [float(np.percentile(boots, 100 * alpha / 2)), float(np.percentile(boots, 100 * (1 - alpha / 2)))]
    return r_rb, ci


def _paired_rank_biserial(diff, alpha=0.05):
    diff = np.asarray(diff, dtype=float)
    nz = diff[np.abs(diff) > EPS]
    if len(nz) == 0:
        return 0.0, [0.0, 0.0]
    ranks = stats.rankdata(np.abs(nz))
    w_plus = float(ranks[nz > 0].sum())
    w_minus = float(ranks[nz < 0].sum())
    total = w_plus + w_minus
    r_rb = float((w_plus - w_minus) / total) if total > 0 else 0.0
    if len(diff) < 4:
        return r_rb, [None, None]
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    boots = []
    for _ in range(min(BOOTSTRAP_SAMPLES, 250)):
        bd = rng.choice(diff, size=len(diff), replace=True)
        bnz = bd[np.abs(bd) > EPS]
        if len(bnz) == 0:
            boots.append(0.0)
            continue
        br = stats.rankdata(np.abs(bnz))
        wp = float(br[bnz > 0].sum())
        wm = float(br[bnz < 0].sum())
        boots.append((wp - wm) / (wp + wm) if (wp + wm) > 0 else 0.0)
    ci = [float(np.percentile(boots, 100 * alpha / 2)), float(np.percentile(boots, 100 * (1 - alpha / 2)))]
    return r_rb, ci


def _welch_anova(groups):
    k = len(groups)
    ns = np.array([len(g) for g in groups], dtype=float)
    means = np.array([g.mean() for g in groups], dtype=float)
    var = np.array([g.var(ddof=1) for g in groups], dtype=float)
    if np.any(var <= EPS) or np.any(ns <= 1):
        return None
    w = ns / var
    W = float(w.sum())
    if W <= 0:
        return None
    mw = float((w * means).sum() / W)
    A = float((w * (means - mw) ** 2).sum() / (k - 1))
    term = float((((1.0 - w / W) ** 2) / (ns - 1.0)).sum())
    B = 1.0 + (2.0 * (k - 2) / (k * k - 1)) * term
    F = A / B
    df1 = float(k - 1)
    df2 = float((k * k - 1) / (3.0 * term)) if term > EPS else None
    p = float(stats.f.sf(F, df1, df2)) if (df2 and df2 > 0) else None
    return {"statistic": float(F), "df1": df1, "df2": df2, "p_value": p}


def multiple_adjust(pvals, method="holm"):
    p = np.asarray([np.nan if v is None else float(v) for v in pvals], dtype=float)
    out = np.full(len(p), np.nan)
    idx = np.where(np.isfinite(p))[0]
    if len(idx) == 0:
        return [None] * len(p)
    ps = p[idx]
    order = np.argsort(ps)
    m = len(ps)
    adj = np.empty(m)
    if method == "holm":
        running = 0.0
        for rank, pos in enumerate(order):
            val = min(1.0, (m - rank) * ps[pos])
            running = max(running, val)
            adj[pos] = running
    elif method == "bonferroni":
        adj = np.minimum(1.0, ps * m)
    else:  # benjamini-hochberg
        running = 1.0
        for rank in range(m - 1, -1, -1):
            pos = order[rank]
            val = min(1.0, ps[pos] * m / (rank + 1))
            running = min(running, val)
            adj[pos] = running
    out[idx] = np.clip(adj, 0, 1)
    return [float(v) if np.isfinite(v) else None for v in out]


def _two_group_diff_ci(a, b, alpha, equal_var=False):
    m1, m2 = float(a.mean()), float(b.mean())
    n1, n2 = len(a), len(b)
    s1, s2 = float(a.std(ddof=1)), float(b.std(ddof=1))
    if equal_var:
        df = n1 + n2 - 2
        sp2 = ((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / df
        se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
        method = f"Student pooled t interval for mean difference (df={df})"
    else:
        v1, v2 = s1 * s1 / n1, s2 * s2 / n2
        se = math.sqrt(v1 + v2)
        denom = (v1 * v1) / (n1 - 1) + (v2 * v2) / (n2 - 1)
        df = ((v1 + v2) ** 2) / denom if denom > EPS else None
        method = f"Welch t interval for mean difference (df={df:.4g})" if df else "Welch t interval unavailable"
    if se <= EPS or df is None or df <= 0:
        if abs(s1) <= EPS and abs(s2) <= EPS:
            return [m1 - m2, m1 - m2], "degenerate (zero variance in both groups)", df
        return [None, None], "unavailable", df
    tcrit = float(stats.t.ppf(1 - alpha / 2, df))
    return [float(m1 - m2 - tcrit * se), float(m1 - m2 + tcrit * se)], method, float(df)


def _two_group_test(a, b, alpha, equal_var=False):
    ci, ci_method, _ = _two_group_diff_ci(a, b, alpha, equal_var=equal_var)
    res = {"n1": int(len(a)), "n2": int(len(b)), "mean1": float(a.mean()), "mean2": float(b.mean()),
           "mean_difference": float(a.mean() - b.mean()),
           "median_difference": float(np.median(a) - np.median(b)),
           "ci95_mean_difference": ci, "ci_method": ci_method}
    res.update(hedges_g(a, b, alpha))
    return res


def _tukey_posthoc(groups, labels, alpha=0.05):
    k = len(groups)
    rows = []
    try:
        tk = stats.tukey_hsd(*groups)
        ci_res = tk.confidence_interval(confidence_level=1.0 - alpha)
        for i in range(k):
            for j in range(i + 1, k):
                diff = float(tk.statistic[i, j])
                p_tukey = float(tk.pvalue[i, j])
                lo = float(ci_res.low[i, j])
                hi = float(ci_res.high[i, j])
                es = hedges_g(groups[i], groups[j], alpha)
                rows.append({
                    "pair": [labels[i], labels[j]],
                    "method": "tukey_hsd",
                    "mean_difference": diff,
                    "ci95_mean_difference": [lo, hi],
                    "p_value_tukey": p_tukey,
                    "p_value": p_tukey,
                    "reject_null_tukey": bool(p_tukey < alpha),
                    "effect_size": es,
                })
    except Exception:
        return []
    if rows:
        pvals = [r["p_value"] for r in rows]
        holm = multiple_adjust(pvals, "holm")
        bh = multiple_adjust(pvals, "bh")
        for r, ph, pb in zip(rows, holm, bh):
            r["p_adj_holm"] = ph
            r["p_adj_bh"] = pb
            r["reject_null_holm"] = bool(ph is not None and ph < alpha)
            r["reject_null_bh"] = bool(pb is not None and pb < alpha)
    return rows


def _games_howell_posthoc(groups, labels, alpha=0.05):
    k = len(groups)
    rows = []
    for i in range(k):
        for j in range(i + 1, k):
            a, b = groups[i], groups[j]
            n1, n2 = len(a), len(b)
            m1, m2 = float(a.mean()), float(b.mean())
            v1, v2 = float(a.var(ddof=1)), float(b.var(ddof=1))
            se_sq = v1 / n1 + v2 / n2
            diff = m1 - m2
            es = hedges_g(a, b, alpha)
            if se_sq <= EPS:
                rows.append({
                    "pair": [labels[i], labels[j]], "method": "games_howell",
                    "mean_difference": diff, "ci95_mean_difference": [diff, diff],
                    "q_statistic": 0.0 if abs(diff) <= EPS else None, "df": None,
                    "p_value": 1.0 if abs(diff) <= EPS else None,
                    "reject_null_games_howell": False, "effect_size": es,
                })
                continue
            se = math.sqrt(se_sq)
            denom = (v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1)
            df = (se_sq ** 2) / denom if denom > EPS else float(n1 + n2 - 2)
            # Studentized range statistic q = |m1 - m2| / sqrt(0.5 * (v1/n1 + v2/n2))
            q_stat = abs(diff) / math.sqrt(0.5 * se_sq)
            p_gh = float(stats.studentized_range.sf(q_stat, k, df))
            q_crit = float(stats.studentized_range.ppf(1.0 - alpha, k, df))
            half = q_crit * math.sqrt(0.5 * se_sq)
            rows.append({
                "pair": [labels[i], labels[j]], "method": "games_howell",
                "mean_difference": diff, "ci95_mean_difference": [float(diff - half), float(diff + half)],
                "q_statistic": float(q_stat), "df": float(df),
                "p_value": p_gh, "p_value_games_howell": p_gh,
                "reject_null_games_howell": bool(p_gh < alpha), "effect_size": es,
            })
    if rows:
        pvals = [r["p_value"] for r in rows]
        holm = multiple_adjust(pvals, "holm")
        bh = multiple_adjust(pvals, "bh")
        for r, ph, pb in zip(rows, holm, bh):
            r["p_adj_holm"] = ph
            r["p_adj_bh"] = pb
            r["reject_null_holm"] = bool(ph is not None and ph < alpha)
            r["reject_null_bh"] = bool(pb is not None and pb < alpha)
    return rows


def _dunn_posthoc(groups, labels, alpha=0.05):
    """Exact tie-corrected Dunn's post-hoc test on pooled ranks after Kruskal-Wallis."""
    k = len(groups)
    all_vals = np.concatenate(groups)
    N = len(all_vals)
    if N < 3:
        return []
    ranks = stats.rankdata(all_vals)
    _, counts = np.unique(all_vals, return_counts=True)
    tie_term = float(((counts ** 3 - counts).sum()) / (12.0 * (N - 1))) if N > 1 else 0.0
    base_var = N * (N + 1.0) / 12.0 - tie_term
    offsets = np.cumsum([0] + [len(g) for g in groups])
    mean_ranks = [float(ranks[offsets[i]:offsets[i + 1]].mean()) for i in range(k)]
    rows = []
    for i in range(k):
        for j in range(i + 1, k):
            n1, n2 = len(groups[i]), len(groups[j])
            se_sq = base_var * (1.0 / n1 + 1.0 / n2)
            diff_r = mean_ranks[i] - mean_ranks[j]
            if se_sq <= EPS:
                z_stat, p_val = 0.0, 1.0
            else:
                z_stat = float(diff_r / math.sqrt(se_sq))
                p_val = float(2.0 * stats.norm.sf(abs(z_stat)))
            r_rb, r_rb_ci = _rank_biserial_two_sample(groups[i], groups[j], alpha)
            hl_est, hl_ci = _hodges_lehmann_two_sample(groups[i], groups[j], alpha)
            rows.append({
                "pair": [labels[i], labels[j]],
                "method": "dunn",
                "mean_rank_difference": float(diff_r),
                "z_statistic": float(z_stat),
                "p_value": p_val,
                "median_difference": float(np.median(groups[i]) - np.median(groups[j])),
                "hodges_lehmann_shift": hl_est,
                "ci95_hodges_lehmann": hl_ci,
                "effect_size": {"rank_biserial": r_rb, "ci95_rank_biserial": r_rb_ci},
            })
    if rows:
        pvals = [r["p_value"] for r in rows]
        holm = multiple_adjust(pvals, "holm")
        bh = multiple_adjust(pvals, "bh")
        for r, ph, pb in zip(rows, holm, bh):
            r["p_adj_holm"] = ph
            r["p_adj_bh"] = pb
            r["reject_null_holm"] = bool(ph is not None and ph < alpha)
            r["reject_null_bh"] = bool(pb is not None and pb < alpha)
    return rows


def compare_paired_columns(df, col_a, col_b, alpha=0.05, alternative="two-sided"):
    d = df[[col_a, col_b]].apply(pd.to_numeric, errors="coerce").dropna()
    n = len(d)
    base = {"value_columns": [col_a, col_b], "n_pairs": int(n), "alpha": alpha, "paired": True}
    if n < 3:
        return {**base, "status": "insufficient_data", "reason": "fewer than 3 complete pairs"}
    a = d[col_a].to_numpy(dtype=float)
    b = d[col_b].to_numpy(dtype=float)
    diff = a - b
    sh = normality_test(diff, alpha)
    if float(np.max(np.abs(diff))) <= EPS:
        return {
            **base, "status": "ok", "method": "degenerate_zero_difference", "statistic": 0.0, "df": n - 1,
            "p_value": 1.0, "reject_null": False, "degenerate_zero_variance": True,
            "mean_difference": 0.0, "median_difference": 0.0, "ci95_mean_difference": [0.0, 0.0],
            "ci_method": "all paired differences are identically zero",
            "effect_size": {"cohen_dz": 0.0, "hedges_gz": 0.0, "ci95_cohen_dz": [0.0, 0.0],
                            "ci95_hedges_gz": [0.0, 0.0], "rank_biserial": 0.0, "ci95_rank_biserial": [0.0, 0.0]},
            "assumptions": {"normality_of_differences": sh, "selected_parametric": False,
                            "independence_of_pairs": "assumed by design (cannot be verified from table alone)",
                            "routing_decision": "all paired differences equal zero; test degenerate"},
            "warnings": ["all paired differences are identically zero"],
            "interpretation": (f"配对比较（{col_a} - {col_b}，n={n} 对）：全部差值均为 0，统计量=0，p=1，"
                               "效应量=0，未发现差异（零方差退化情形；观察性数据不作因果推断）。"),
        }
    skew_d = abs(sh.get("skewness") or 0.0)
    clt_ok = bool(n >= 30 and skew_d < 2.0)
    use_t = bool(sh.get("normal_at_alpha") is True or clt_ok)
    routing_reason = (
        "differences passed Shapiro-Wilk normality at alpha -> paired_t"
        if sh.get("normal_at_alpha") is True
        else ("n>=30 and |skew|<2 (CLT applies) -> paired_t" if clt_ok
              else "differences failed normality check at small/skewed sample -> wilcoxon_signed_rank")
    )
    if use_t:
        st_val, p = stats.ttest_rel(a, b, alternative=alternative)
        method, stat, df_val = "paired_t", float(st_val), int(n - 1)
    else:
        try:
            st_val, p = stats.wilcoxon(diff, alternative=alternative, zero_method="wilcox")
            method, stat, df_val = "wilcoxon_signed_rank", float(st_val), None
        except Exception:
            st_val, p = stats.ttest_rel(a, b, alternative=alternative)
            method, stat, df_val = "paired_t", float(st_val), int(n - 1)
            routing_reason += " (wilcoxon unavailable; fell back to paired_t)"
    sd_diff = float(diff.std(ddof=1))
    dz = float(diff.mean() / sd_diff) if sd_diff > EPS else 0.0
    j_pair = 1.0 - 3.0 / (4.0 * (n - 1) - 1.0) if n > 2 else 1.0
    gz = float(dz * j_pair)
    se_dz = math.sqrt(1.0 / n + dz * dz / (2.0 * n)) if n > 2 else None
    z = float(stats.norm.ppf(1 - alpha / 2))
    ci_mean = mean_ci(diff, alpha)
    ci_med = bootstrap_ci(diff, np.median, seed=BOOTSTRAP_SEED, alpha=alpha)
    r_rb, r_rb_ci = _paired_rank_biserial(diff, alpha)
    ci_dz = [float(dz - z * se_dz), float(dz + z * se_dz)] if se_dz is not None else [None, None]
    ci_gz = [float(gz - z * se_dz * j_pair), float(gz + z * se_dz * j_pair)] if se_dz is not None else [None, None]
    sig_txt = (f"在 α={alpha} 下拒绝原假设，但统计显著不等同于实际重要性。"
               if p < alpha else f"在 α={alpha} 下未拒绝原假设（不能据此证明无差异，需关注样本量与功效）。")
    return {
        **base, "status": "ok", "method": method, "statistic": stat, "df": df_val,
        "p_value": float(p), "reject_null": bool(p < alpha),
        "mean_difference": float(diff.mean()), "median_difference": float(np.median(diff)),
        "ci95_mean_difference": ci_mean, "ci_method": f"paired t interval, df={n - 1}, alpha={alpha}",
        "ci95_median_difference": ci_med,
        "effect_size": {
            "cohen_dz": dz, "hedges_gz": gz, "ci95_cohen_dz": ci_dz, "ci95_hedges_gz": ci_gz,
            "rank_biserial": r_rb, "ci95_rank_biserial": r_rb_ci,
            "ci_method": "normal approximation for dz/gz; percentile bootstrap for rank-biserial",
        },
        "assumptions": {
            "normality_of_differences": sh, "selected_parametric": bool(use_t),
            "independence_of_pairs": "assumed by design (cannot be verified from table alone)",
            "routing_decision": routing_reason,
        },
        "warnings": (["small paired sample (n<10); limited statistical power"] if n < 10 else []),
        "interpretation": (
            f"配对 {method}（n={n} 对）：统计量={_fmt(stat)}"
            + (f"，df={df_val}" if df_val is not None else "")
            + f"，p={_fmt(p)}；均值差={_fmt(diff.mean())}（95% CI {_fmt_ci(ci_mean)}，为总体均值差区间而非个体差值范围），"
            + f"中位差={_fmt(np.median(diff))}（95% CI {_fmt_ci(ci_med)}）；"
            + f"Cohen dz={_fmt(dz)}，Hedges gz={_fmt(gz)}（95% CI {_fmt_ci(ci_gz)}），"
            + f"配对秩二列相关={_fmt(r_rb)}（95% CI {_fmt_ci(r_rb_ci)}）；{sig_txt}"
            + " 该结果描述配对观测差异，非随机干预设计不构成因果结论。"
        ),
    }


def compare_groups(df, value_col, group_col, alpha=0.05, paired=False, subject_col=None, alternative="two-sided", method="auto"):
    base = {"value": value_col, "group": group_col, "alpha": alpha, "paired": bool(paired), "method_requested": method}
    d = pd.DataFrame({
        "value": pd.to_numeric(df[value_col], errors="coerce"),
        "group": df[group_col].map(lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x).strip()),
    }).dropna()
    if paired and subject_col and subject_col in df.columns:
        piv = df[[subject_col, group_col, value_col]].copy()
        piv[value_col] = pd.to_numeric(piv[value_col], errors="coerce")
        piv[group_col] = piv[group_col].map(lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x).strip())
        piv = piv.dropna()
        levels = sorted(pd.unique(piv[group_col].astype(str)).tolist())
        if len(levels) == 2:
            wide = piv.pivot_table(index=subject_col, columns=group_col, values=value_col, aggfunc="mean")
            if levels[0] in wide.columns and levels[1] in wide.columns:
                r = compare_paired_columns(wide.reset_index(), levels[0], levels[1], alpha=alpha, alternative=alternative)
                r.update({"value": value_col, "group": group_col, "subject": subject_col, "groups": levels})
                return r
        base.update({"status": "paired_requires_two_groups", "reason": f"found {len(levels)} group levels"})
        return base
    groups = []
    labels = []
    for g in sorted(d["group"].unique().tolist()):
        vals = d.loc[d["group"] == g, "value"].to_numpy(dtype=float)
        if len(vals) >= 2:
            groups.append(vals)
            labels.append(str(g))
    k = len(groups)
    if k < 2:
        base.update({"status": "insufficient_groups", "reason": "fewer than two groups with n>=2",
                     "dropped_groups": [str(g) for g in sorted(set(d["group"].unique())) if str(g) not in labels]})
        return base
    result = {**base, "status": "ok", "groups": labels, "n_groups": k,
              "sample_sizes": {labels[i]: int(len(groups[i])) for i in range(k)},
              "group_summaries": {labels[i]: _group_summary(groups[i], alpha) for i in range(k)},
              "dropped_groups": [str(g) for g in sorted(set(d["group"].unique())) if str(g) not in labels],
              "assumptions": {"independence": "assumed independent observations across groups (cannot be verified from cross-sectional table alone)"},
              "warnings": []}
    if any(len(g) < 5 for g in groups):
        result["warnings"].append("one or more groups have n < 5; normality check and test power are very limited")
    normality = {labels[i]: normality_test(groups[i], alpha) for i in range(k)}
    result["assumptions"]["normality_per_group"] = normality
    zero_var_groups = [labels[i] for i, g in enumerate(groups) if float(g.var(ddof=1)) <= EPS]
    result["assumptions"]["zero_variance_groups"] = zero_var_groups
    if zero_var_groups:
        result["warnings"].append(f"zero variance within group(s): {zero_var_groups}")
    all_normal = all(v.get("normal_at_alpha") is True for v in normality.values())
    all_large_and_mild_skew = all(
        len(g) >= 30 and abs(normality[labels[i]].get("skewness") or 0.0) < 2.0 and not normality[labels[i]].get("is_constant")
        for i, g in enumerate(groups)
    )
    normal_ok = (all_normal or all_large_and_mild_skew) and not zero_var_groups
    result["assumptions"]["all_groups_normal_at_alpha"] = bool(all_normal)
    result["assumptions"]["all_groups_n_ge_30"] = bool(all(len(g) >= 30 for g in groups))
    result["assumptions"]["normality_ok_for_parametric"] = bool(normal_ok)

    # Global constant across all groups -> degenerate
    all_concat = np.concatenate(groups)
    if float(np.ptp(all_concat)) <= EPS:
        result.update({
            "method": "degenerate_zero_variance", "statistic": 0.0, "df": None, "p_value": 1.0,
            "reject_null": False, "degenerate_zero_variance": True,
            "effect_size": {"note": "all observations across all groups are identical; effect size = 0"},
        })
        result["assumptions"]["routing_decision"] = "all observations across all groups are identical -> degenerate_zero_variance"
        result["interpretation"] = (f"{value_col} 按 {group_col} 比较：所有组观测值完全一致（零方差），统计量=0，p=1，未发现组间差异。"
                                    " 请核查数据是否存在常量填充或量测饱和。")
        return result

    vt = variance_test(groups, alpha)
    result["assumptions"]["variance"] = vt
    equal_var = vt.get("equal_variance_at_alpha")

    if k == 2:
        a, b = groups
        if paired:
            n_pairs = min(len(a), len(b))
            if len(a) != len(b):
                result["warnings"].append(f"unequal group lengths ({len(a)} vs {len(b)}) for paired request without subject_col; truncated to first {n_pairs} rows")
            r = compare_paired_columns(pd.DataFrame({labels[0]: a[:n_pairs], labels[1]: b[:n_pairs]}), labels[0], labels[1], alpha=alpha, alternative=alternative)
            r.update({"value": value_col, "group": group_col, "groups": labels})
            return r
        if method not in ("auto", "welch_t", "student_t", "mann_whitney"):
            result["warnings"].append(f"requested method {method} not applicable to two groups; used auto")
            method = "auto"
        if method in ("welch_t", "student_t"):
            use_t = not bool(zero_var_groups and len(zero_var_groups) == 2)
            eq_v = (method == "student_t")
            routing_reason = f"user-requested {method}"
        elif method == "mann_whitney":
            use_t = False
            eq_v = False
            routing_reason = "user-requested mann_whitney"
        else:
            if normal_ok:
                use_t = True
                eq_v = bool(equal_var is True)
                routing_reason = (
                    "normality satisfied (or CLT n>=30 & |skew|<2) and Levene p>=alpha -> student_t"
                    if eq_v else "normality satisfied (or CLT n>=30 & |skew|<2) but Levene p<alpha (unequal variance) -> welch_t"
                )
            else:
                use_t = False
                eq_v = False
                routing_reason = (
                    "zero-variance group detected -> mann_whitney_u"
                    if zero_var_groups else "normality rejected (or n too small for Shapiro-Wilk) -> mann_whitney_u"
                )
        result["assumptions"]["routing_decision"] = routing_reason
        if use_t:
            if eq_v:
                st_val, p = stats.ttest_ind(a, b, equal_var=True, alternative=alternative)
                meth = "student_t"
                df_val = float(len(a) + len(b) - 2)
            else:
                st_val, p = stats.ttest_ind(a, b, equal_var=False, alternative=alternative)
                meth = "welch_t"
                v1, v2 = float(a.var(ddof=1)) / len(a), float(b.var(ddof=1)) / len(b)
                denom = (v1 * v1) / (len(a) - 1) + (v2 * v2) / (len(b) - 1)
                df_val = float(((v1 + v2) ** 2) / denom) if denom > EPS else float(len(a) + len(b) - 2)
            result.update(_two_group_test(a, b, alpha, equal_var=eq_v))
            result.update({
                "method": meth, "statistic": float(st_val), "df": df_val, "p_value": float(p),
                "reject_null": bool(p < alpha),
                "effect_size": {
                    "cohen_d": result.pop("cohen_d"), "hedges_g": result.pop("hedges_g"),
                    "ci95_cohen_d": result.pop("ci95_cohen_d"), "ci95_hedges_g": result.pop("ci95_hedges_g"),
                    "ci_method": result.pop("ci_method", None), "correction_J": result.pop("correction_J", None),
                    "pooled_sd": result.pop("pooled_sd", None),
                },
            })
        else:
            st_val, p = stats.mannwhitneyu(a, b, alternative=alternative)
            r_rb, r_rb_ci = _rank_biserial_two_sample(a, b, alpha)
            hl_est, hl_ci = _hodges_lehmann_two_sample(a, b, alpha)
            result.update(_two_group_test(a, b, alpha, equal_var=False))
            result.update({
                "method": "mann_whitney_u", "statistic": float(st_val), "df": None,
                "p_value": float(p), "reject_null": bool(p < alpha),
                "hodges_lehmann_shift": hl_est, "ci95_hodges_lehmann": hl_ci,
                "effect_size": {
                    "rank_biserial": r_rb, "ci95_rank_biserial": r_rb_ci,
                    "cohen_d": result.pop("cohen_d"), "hedges_g": result.pop("hedges_g"),
                    "ci95_cohen_d": result.pop("ci95_cohen_d"), "ci95_hedges_g": result.pop("ci95_hedges_g"),
                    "ci_method": "percentile bootstrap for rank-biserial and Hodges-Lehmann shift; Hedges-Olkin for d/g",
                    "correction_J": result.pop("correction_J", None), "pooled_sd": result.pop("pooled_sd", None),
                    "note": "rank_biserial = 2*U/(n1*n2)-1 for group1 vs group2; positive means group 1 tends larger",
                },
            })
        result["interpretation"] = _interpret(result, labels)
        return result

    # k >= 3 independent groups
    if method in ("welch_anova", "anova", "kruskal"):
        use_anova = (method == "anova")
        use_welch = (method == "welch_anova")
        use_kw = (method == "kruskal")
        routing_reason = f"user-requested {method}"
    else:
        if normal_ok and equal_var is True:
            use_anova, use_welch, use_kw = True, False, False
            routing_reason = "normality satisfied and Levene p>=alpha -> one_way_anova + tukey_hsd"
        elif normal_ok and equal_var is False:
            use_anova, use_welch, use_kw = False, True, False
            routing_reason = "normality satisfied but Levene p<alpha (unequal variance) -> welch_anova + games_howell"
        else:
            use_anova, use_welch, use_kw = False, False, True
            routing_reason = (
                "zero-variance group detected -> kruskal_wallis + dunn"
                if zero_var_groups else "normality assumption not met -> kruskal_wallis + dunn"
            )
    result["assumptions"]["routing_decision"] = routing_reason

    grand = float(all_concat.mean())
    ss_between = float(sum(len(g) * (g.mean() - grand) ** 2 for g in groups))
    ss_within = float(sum(((g - g.mean()) ** 2).sum() for g in groups))
    ss_total = ss_between + ss_within
    n_total = int(len(all_concat))

    if use_anova and ss_within > EPS:
        st_val, p = stats.f_oneway(*groups)
        meth = "one_way_anova"
        df1, df2 = float(k - 1), float(n_total - k)
        stat, df_tuple = float(st_val), (df1, df2)
    elif use_welch:
        wa = _welch_anova(groups)
        if wa and wa.get("p_value") is not None:
            meth = "welch_anova"
            stat, df_tuple, p = wa["statistic"], (wa["df1"], wa["df2"]), wa["p_value"]
        else:
            st_val, p = stats.kruskal(*groups)
            meth, stat, df_tuple = "kruskal_wallis", float(st_val), (float(k - 1), None)
            result["warnings"].append("Welch ANOVA unavailable (zero variance group); routed to Kruskal-Wallis")
            result["assumptions"]["routing_decision"] += " (fallback to kruskal_wallis due to zero variance)"
    else:
        st_val, p = stats.kruskal(*groups)
        meth, stat, df_tuple = "kruskal_wallis", float(st_val), (float(k - 1), None)

    ms_within = ss_within / (n_total - k) if n_total > k else None
    eta2 = ss_between / ss_total if ss_total > EPS else None
    omega2 = max(0.0, (ss_between - (k - 1) * ms_within) / (ss_total + ms_within)) if (ms_within is not None and ss_total + ms_within > EPS) else None
    eps2 = max(0.0, (float(stat) - k + 1) / (n_total - k)) if (meth == "kruskal_wallis" and n_total > k) else None
    es_dict = {
        "eta_squared": eta2, "omega_squared": omega2,
        "epsilon_squared": eps2 if meth == "kruskal_wallis" else None,
        "interpretation": "eta^2 / omega^2 / epsilon^2 quantify sample variance/rank-variance explained; descriptive and non-causal.",
    }
    # Corrected single-draw stratified bootstrap CI for eta^2 and epsilon^2
    if n_total <= 5000:
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        b_eta2, b_eps2 = [], []
        bns = np.array([len(g) for g in groups], dtype=float)
        for _ in range(250):
            bg = [rng.choice(g, size=len(g), replace=True) for g in groups]
            bmeans = np.array([x.mean() for x in bg], dtype=float)
            bgrand = float((bns * bmeans).sum() / bns.sum())
            bssb = float((bns * (bmeans - bgrand) ** 2).sum())
            bssw = float(sum(((x - bmeans[idx]) ** 2).sum() for idx, x in enumerate(bg)))
            if bssb + bssw > EPS:
                b_eta2.append(bssb / (bssb + bssw))
            if meth == "kruskal_wallis" and n_total > k:
                try:
                    hb, _ = stats.kruskal(*bg)
                    if math.isfinite(float(hb)):
                        b_eps2.append(max(0.0, (float(hb) - k + 1) / (n_total - k)))
                except Exception:
                    pass
        if b_eta2:
            es_dict["ci95_eta_squared"] = [float(np.percentile(b_eta2, 100 * alpha / 2)),
                                           float(np.percentile(b_eta2, 100 * (1 - alpha / 2)))]
            es_dict["ci_method"] = f"stratified percentile bootstrap (250 reps, seed={BOOTSTRAP_SEED})"
        if b_eps2:
            es_dict["ci95_epsilon_squared"] = [float(np.percentile(b_eps2, 100 * alpha / 2)),
                                               float(np.percentile(b_eps2, 100 * (1 - alpha / 2)))]

    result.update({
        "method": meth, "statistic": float(stat), "df": [df_tuple[0], df_tuple[1]],
        "df1": df_tuple[0], "df2": df_tuple[1],
        "p_value": float(p), "reject_null": bool(p < alpha),
        "effect_size": es_dict,
        "ss_between": ss_between, "ss_within": ss_within, "ss_total": ss_total,
    })

    # Method-matched post-hoc testing when omnibus test is significant (or k <= 6 for completeness when p < alpha)
    pairwise = []
    if p < alpha and k <= 10:
        if meth == "one_way_anova":
            pairwise = _tukey_posthoc(groups, labels, alpha=alpha)
            result["posthoc_method"] = "Tukey HSD (with Holm and BH-FDR adjusted p-values)"
        elif meth == "welch_anova":
            pairwise = _games_howell_posthoc(groups, labels, alpha=alpha)
            result["posthoc_method"] = "Games-Howell (with Holm and BH-FDR adjusted p-values)"
        else:
            pairwise = _dunn_posthoc(groups, labels, alpha=alpha)
            result["posthoc_method"] = "Dunn's test with tie correction (Holm and BH-FDR adjusted p-values)"
        if pairwise:
            result["pairwise"] = pairwise
            result["pairwise_correction"] = result["posthoc_method"]
    result["interpretation"] = _interpret(result, labels)
    return result


def _fmt(v, digits=4):
    if v is None:
        return "NA"
    try:
        fv = float(v)
        if not math.isfinite(fv):
            return "NA"
        return f"{fv:.{digits}g}"
    except (TypeError, ValueError):
        return str(v)


def _fmt_ci(ci):
    if not ci or ci[0] is None or ci[1] is None:
        return "NA"
    return f"[{_fmt(ci[0])}, {_fmt(ci[1])}]"


def _interpret(res, labels):
    m = res.get("method", "")
    p = res.get("p_value")
    alpha = res.get("alpha", 0.05)
    es = res.get("effect_size", {}) or {}
    if p is not None and p < alpha:
        sig = f"在 α={alpha} 下拒绝原假设，但统计显著不等同于实际重要性"
    else:
        sig = f"在 α={alpha} 下未拒绝原假设（不能据此证明无差异，需关注样本量与检验功效）"
    if m in ("welch_t", "student_t"):
        txt = (f"{m} 检验：统计量={_fmt(res.get('statistic'))}，df={_fmt(res.get('df'))}，p={_fmt(p)}；"
               f"{labels[0]} 均值={_fmt(res['group_summaries'][labels[0]]['mean'])}，"
               f"{labels[1]} 均值={_fmt(res['group_summaries'][labels[1]]['mean'])}；"
               f"均值差（{labels[0]}-{labels[1]}）={_fmt(res.get('mean_difference'))}，"
               f"95% CI={_fmt_ci(res.get('ci95_mean_difference'))}（总体均值差区间，非个体取值范围）；"
               f"Cohen d={_fmt(es.get('cohen_d'))}，Hedges g={_fmt(es.get('hedges_g'))}，"
               f"95% CI(g)={_fmt_ci(es.get('ci95_hedges_g'))}；{sig}。")
    elif m == "mann_whitney_u":
        txt = (f"Mann-Whitney U 检验：U={_fmt(res.get('statistic'))}，p={_fmt(p)}；"
               f"{labels[0]} 中位数={_fmt(res['group_summaries'][labels[0]]['median'])}，"
               f"{labels[1]} 中位数={_fmt(res['group_summaries'][labels[1]]['median'])}；"
               f"Hodges-Lehmann 位置偏移={_fmt(res.get('hodges_lehmann_shift'))}，"
               f"95% CI={_fmt_ci(res.get('ci95_hodges_lehmann'))}；"
               f"秩二列相关(rank-biserial)={_fmt(es.get('rank_biserial'))}，"
               f"95% CI={_fmt_ci(es.get('ci95_rank_biserial'))}；{sig}。")
    elif m in ("paired_t", "wilcoxon_signed_rank"):
        txt = (f"配对 {m}：统计量={_fmt(res.get('statistic'))}，df={_fmt(res.get('df'))}，p={_fmt(p)}；"
               f"均值差={_fmt(res.get('mean_difference'))}，95% CI={_fmt_ci(res.get('ci95_mean_difference'))}；"
               f"Cohen dz={_fmt(es.get('cohen_dz'))}，Hedges gz={_fmt(es.get('hedges_gz'))}；{sig}。")
    elif m in ("one_way_anova", "welch_anova"):
        txt = (f"{m}：F({_fmt(res.get('df1'))}, {_fmt(res.get('df2'))})={_fmt(res.get('statistic'))}，p={_fmt(p)}；"
               f"eta²={_fmt(es.get('eta_squared'))}（95% CI={_fmt_ci(es.get('ci95_eta_squared'))}），"
               f"omega²={_fmt(es.get('omega_squared'))}；{sig}。")
    elif m == "kruskal_wallis":
        txt = (f"Kruskal-Wallis：H={_fmt(res.get('statistic'))}，df={_fmt(res.get('df1'))}，p={_fmt(p)}；"
               f"epsilon²={_fmt(es.get('epsilon_squared'))}（95% CI={_fmt_ci(es.get('ci95_epsilon_squared'))}）；{sig}。")
    else:
        txt = f"{m}：p={_fmt(p)}；{sig}。"
    txt += " 结论仅反映样本关联/分组差异，受设计、独立性与样本量约束，不构成因果关系。"
    if res.get("pairwise"):
        txt += f" 事后两两比较采用 {res.get('posthoc_method', 'Holm/BH 校正')}（详见 pairwise）。"
    if not res.get("assumptions", {}).get("normality_ok_for_parametric", True) and m in ("welch_t", "student_t", "one_way_anova"):
        txt += " 注意：正态性假设检查提示偏离，参数检验结果需谨慎解读。"
    return txt


def correlations(df, cols, alpha=0.05):
    out = {"method": "pearson and spearman (pairwise complete observations)", "alpha": alpha, "pairs": [],
           "matrix_pearson": {}, "matrix_spearman": {}, "warnings": []}
    numeric = {}
    norm_cache = {}
    for c in cols:
        s = pd.to_numeric(df[c], errors="coerce")
        valid = s.dropna().to_numpy(dtype=float)
        if len(valid) >= 3 and float(np.ptp(valid)) > EPS:
            numeric[c] = s
            norm_cache[c] = normality_test(valid, alpha=alpha)
        elif len(valid) >= 3:
            out["warnings"].append(f"{c}: constant column (zero variance), skipped from correlations")
    names = list(numeric.keys())
    mat_p = {a: {} for a in names}
    mat_s = {a: {} for a in names}
    for a in names:
        mat_p[a][a] = 1.0
        mat_s[a][a] = 1.0
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            x, y = names[i], names[j]
            d = pd.DataFrame({"x": numeric[x], "y": numeric[y]}).dropna()
            n = len(d)
            if n < 3:
                out["warnings"].append(f"{x} vs {y}: n={n} < 3, skipped")
                continue
            xv, yv = d["x"].to_numpy(dtype=float), d["y"].to_numpy(dtype=float)
            if float(np.ptp(xv)) <= EPS or float(np.ptp(yv)) <= EPS:
                out["warnings"].append(f"{x} vs {y}: constant within pairwise complete rows, skipped")
                continue
            both_normal = bool(norm_cache[x].get("normal_at_alpha") is True and norm_cache[y].get("normal_at_alpha") is True)
            entry = {
                "x": x, "y": y, "n": int(n), "df": int(n - 2), "alpha": alpha,
                "recommended_method": "pearson" if both_normal else "spearman",
                "assumptions": {
                    "x_normal_at_alpha": norm_cache[x].get("normal_at_alpha"),
                    "y_normal_at_alpha": norm_cache[y].get("normal_at_alpha"),
                    "routing_note": "both variables normal -> Pearson recommended; otherwise Spearman monotonic rank correlation recommended",
                },
            }
            for mn, fn in (("pearson", stats.pearsonr), ("spearman", stats.spearmanr)):
                try:
                    r, p = fn(xv, yv)
                    r, p = float(r), float(p)
                    if not math.isfinite(r) or not math.isfinite(p):
                        raise ValueError("non-finite correlation")
                    t_stat = (r * math.sqrt((n - 2) / max(EPS, 1.0 - r * r))) if (abs(r) < 1.0 - 1e-12 and n > 2) else None
                    if abs(r) >= 1 - 1e-12:
                        ci = [r, r]
                        ci_note = "r at boundary, CI collapses"
                    elif n > 3:
                        z = math.atanh(r)
                        se = 1.0 / math.sqrt(n - 3)
                        zc = float(stats.norm.ppf(1 - alpha / 2))
                        ci = [float(math.tanh(z - zc * se)), float(math.tanh(z + zc * se))]
                        ci_note = "Fisher z transformation" + (" (Fieller/Bonett approximate for Spearman)" if mn == "spearman" else "")
                    else:
                        ci = [None, None]
                        ci_note = "n too small (requires n > 3)"
                    entry[mn] = {"r": r, "t_statistic": _num(t_stat), "df": int(n - 2), "p_value": p,
                                 "reject_null": bool(p < alpha), "ci95": ci, "ci_method": ci_note}
                    if mn == "pearson":
                        mat_p[x][y] = mat_p[y][x] = r
                    else:
                        mat_s[x][y] = mat_s[y][x] = r
                except Exception as exc:
                    entry[mn] = {"r": None, "p_value": None, "ci95": [None, None], "error": str(exc)}
            out["pairs"].append(entry)
    for mn in ("pearson", "spearman"):
        ps = [e[mn]["p_value"] for e in out["pairs"] if e.get(mn, {}).get("p_value") is not None]
        if ps:
            adj_bh = multiple_adjust(ps, "bh")
            adj_holm = multiple_adjust(ps, "holm")
            it_bh, it_h = iter(adj_bh), iter(adj_holm)
            for e in out["pairs"]:
                if e.get(mn, {}).get("p_value") is not None:
                    q = next(it_bh)
                    ph = next(it_h)
                    e[mn]["q_value_bh"] = q
                    e[mn]["p_adj_bh"] = q
                    e[mn]["p_adj_holm"] = ph
                    e[mn]["significant_bh"] = bool(q is not None and q < alpha)
                    e[mn]["significant_holm"] = bool(ph is not None and ph < alpha)
                    e[mn]["significant_bh_0_05"] = bool(q is not None and q < 0.05)
    out["multiple_testing"] = "Both Holm-Bonferroni (FWER) and Benjamini-Hochberg (FDR) adjusted p-values reported per method family"
    out["matrix_pearson"] = mat_p
    out["matrix_spearman"] = mat_s
    return out


def _cramers_v_bootstrap_ci(tab_arr, alpha=0.05):
    n = int(tab_arr.sum())
    k_min = min(tab_arr.shape) - 1
    if n < 5 or k_min <= 0:
        return [None, None]
    probs = tab_arr.ravel().astype(float) / n
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    vals = []
    for _ in range(min(BOOTSTRAP_SAMPLES, 250)):
        draw = rng.multinomial(n, probs).reshape(tab_arr.shape)
        if np.any(draw.sum(axis=0) == 0) or np.any(draw.sum(axis=1) == 0):
            continue
        try:
            chi2_b, _, _, _ = stats.chi2_contingency(draw, correction=False)
            vals.append(math.sqrt(max(0.0, float(chi2_b)) / (n * k_min)))
        except Exception:
            continue
    if not vals:
        return [None, None]
    return [float(np.percentile(vals, 100 * alpha / 2)), float(np.percentile(vals, 100 * (1 - alpha / 2)))]


def _mc_chi2_pvalue(tab_arr, obs_chi2, n_perm=1500):
    row_sums = tab_arr.sum(axis=1).astype(int)
    col_sums = tab_arr.sum(axis=0).astype(int)
    n = int(row_sums.sum())
    if n <= 0 or n > 20000:
        return None
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    rows_vec = np.repeat(np.arange(len(row_sums)), row_sums)
    cols_vec = np.repeat(np.arange(len(col_sums)), col_sums)
    r_cnt, c_cnt = len(row_sums), len(col_sums)
    exp = np.outer(row_sums, col_sums) / float(n)
    exceed = 0
    for _ in range(n_perm):
        perm_cols = rng.permutation(cols_vec)
        idx = rows_vec * c_cnt + perm_cols
        sim = np.bincount(idx, minlength=r_cnt * c_cnt).reshape(r_cnt, c_cnt)
        sim_chi2 = float(((sim - exp) ** 2 / np.maximum(exp, EPS)).sum())
        if sim_chi2 >= obs_chi2 - 1e-12:
            exceed += 1
    return float((exceed + 1) / (n_perm + 1))


def categorical_association(df, col_a, col_b, alpha=0.05):
    d = df[[col_a, col_b]].copy()
    for c in (col_a, col_b):
        d[c] = d[c].map(lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x).strip())
    d = d.dropna()
    if len(d) < 4:
        return {"status": "insufficient_data", "n": int(len(d)), "reason": "fewer than 4 complete observations"}
    tab = pd.crosstab(d[col_a], d[col_b])
    if tab.shape[0] < 2 or tab.shape[1] < 2:
        return {"status": "single_level", "n": int(len(d)), "shape": list(tab.shape)}
    try:
        arr = tab.to_numpy(dtype=int)
        chi2, p_chi2, dof, exp = stats.chi2_contingency(arr, correction=False)
        chi2, p_chi2, dof = float(chi2), float(p_chi2), int(dof)
        n = int(arr.sum())
        min_exp = float(exp.min())
        pct_lt5 = float((exp < 5.0).mean())
        k_min = min(tab.shape) - 1
        cramers_v = math.sqrt(max(0.0, chi2) / (n * k_min)) if (n > 0 and k_min > 0) else None
        # Bergsma (2013) bias-corrected Cramer's V
        phi2_corr = max(0.0, chi2 / n - ((tab.shape[0] - 1) * (tab.shape[1] - 1)) / max(1, n - 1))
        r_corr = tab.shape[0] - ((tab.shape[0] - 1) ** 2) / max(1, n - 1)
        c_corr = tab.shape[1] - ((tab.shape[1] - 1) ** 2) / max(1, n - 1)
        denom_corr = min(r_corr - 1, c_corr - 1)
        cramers_v_corr = math.sqrt(phi2_corr / denom_corr) if denom_corr > EPS else 0.0
        ci_v = _cramers_v_bootstrap_ci(arr, alpha=alpha)

        use_fisher = bool(tab.shape == (2, 2) and (min_exp < 5.0 or n < 40))
        fisher_info = None
        or_ci = [None, None]
        if tab.shape == (2, 2):
            try:
                orr, pf = stats.fisher_exact(arr, alternative="two-sided")
                or_obj = stats.contingency.odds_ratio(arr, kind="conditional")
                ci_or = or_obj.confidence_interval(confidence_level=1.0 - alpha)
                or_ci = [_num(ci_or.low), _num(ci_or.high)]
                fisher_info = {
                    "odds_ratio": _num(orr), "ci95_odds_ratio": or_ci,
                    "p_value": float(pf), "sides": "two-sided",
                    "ci_method": "exact conditional MLE odds ratio interval",
                }
            except Exception:
                pass

        mc_p = None
        if tab.shape != (2, 2) and (min_exp < 1.0 or pct_lt5 > 0.2):
            mc_p = _mc_chi2_pvalue(arr, chi2)

        if use_fisher and fisher_info is not None:
            primary_method = "fisher_exact"
            primary_stat = fisher_info["odds_ratio"]
            primary_p = fisher_info["p_value"]
            primary_df = None
            routing = "2x2 table with expected count < 5 or n < 40 -> routed to Fisher's exact test"
        elif mc_p is not None:
            primary_method = "chi_square_monte_carlo_exact"
            primary_stat = chi2
            primary_p = mc_p
            primary_df = dof
            routing = f"sparse r x c table (min_expected={min_exp:.2f}, {pct_lt5:.0%} cells < 5) -> Monte Carlo exact chi-square p-value"
        else:
            primary_method = "chi_square"
            primary_stat = chi2
            primary_p = p_chi2
            primary_df = dof
            routing = "expected counts adequate -> Pearson chi-square test of independence"

        res = {
            "status": "ok", "n": n, "table_shape": list(tab.shape),
            "method": primary_method, "statistic": primary_stat, "df": primary_df,
            "p_value": float(primary_p), "alpha": alpha, "reject_null": bool(primary_p < alpha),
            "chi2": chi2, "dof": dof, "chi2_p_value": p_chi2,
            "min_expected": min_exp, "pct_expected_lt_5": pct_lt5,
            "cramers_v": cramers_v, "cramers_v_bias_corrected": cramers_v_corr,
            "ci95_cramers_v": ci_v,
            "effect_size": {
                "cramers_v": cramers_v, "cramers_v_bias_corrected": cramers_v_corr,
                "ci95_cramers_v": ci_v,
                "odds_ratio": fisher_info["odds_ratio"] if fisher_info else None,
                "ci95_odds_ratio": or_ci if fisher_info else [None, None],
            },
            "assumptions": {
                "all_expected_ge_5": bool(min_exp >= 5.0),
                "pct_expected_lt_5": pct_lt5,
                "routing_decision": routing,
                "note": "Cochran rule: chi-square approximation requires min_expected >= 1 and <=20% cells with expected < 5",
            },
        }
        if fisher_info is not None:
            res["fisher_exact"] = fisher_info
        if mc_p is not None:
            res["monte_carlo_exact_p"] = mc_p
        sig_txt = (f"在 α={alpha} 下拒绝独立假设，但统计显著不等同于实际重要性。"
                   if primary_p < alpha else f"在 α={alpha} 下未拒绝独立假设（不能据此证明变量完全独立）。")
        res["interpretation"] = (
            f"{col_a} 与 {col_b} 的列联表检验（{primary_method}，n={n}）："
            + (f"OR={_fmt(fisher_info['odds_ratio'])}（95% CI {_fmt_ci(or_ci)}），精确 p={_fmt(primary_p)}；"
               if primary_method == "fisher_exact" and fisher_info
               else f"chi2={_fmt(chi2)}，df={dof}，p={_fmt(primary_p)}；")
            + f"Cramér's V={_fmt(cramers_v)}（95% CI {_fmt_ci(ci_v)}，偏倚校正 V={_fmt(cramers_v_corr)}）；{sig_txt}"
            + " 关联不等于因果；需检查期望频数与混杂因素。"
        )
        return res
    except Exception as exc:
        return {"status": "error", "error": str(exc), "n": int(len(d))}


def _compute_vifs(X_no_const, col_names):
    """Compute variance inflation factors for p >= 2 predictors."""
    p = X_no_const.shape[1]
    if p < 2:
        return {col_names[0]: 1.0} if p == 1 else {}
    vifs = {}
    n = X_no_const.shape[0]
    for j in range(p):
        yj = X_no_const[:, j]
        others = np.delete(X_no_const, j, axis=1)
        Xo = np.column_stack([np.ones(n), others])
        sst = float(((yj - yj.mean()) ** 2).sum())
        if sst <= EPS:
            vifs[col_names[j]] = None
            continue
        beta, *_ = np.linalg.lstsq(Xo, yj, rcond=None)
        sse = float(((yj - Xo @ beta) ** 2).sum())
        r2 = 1.0 - sse / sst
        vifs[col_names[j]] = float(1.0 / (1.0 - r2)) if r2 < 1.0 - 1e-10 else None
    return vifs


def ols_fit(df, y_col, x_cols, alpha=0.05):
    x_cols = list(x_cols)
    d = df[[y_col] + x_cols].apply(pd.to_numeric, errors="coerce").dropna()
    n = len(d)
    if n < len(x_cols) + 2:
        return {"status": "insufficient_data", "n": int(n), "required": len(x_cols) + 2,
                "reason": "insufficient complete rows for OLS residual degrees of freedom"}
    y = d[y_col].to_numpy(dtype=float)
    if float(np.ptp(y)) <= EPS:
        return {"status": "degenerate_constant_outcome", "y": y_col, "x": x_cols, "n": int(n),
                "reason": f"outcome {y_col} has zero variance"}
    # Drop zero-variance predictors honestly
    dropped_const = [c for c in x_cols if float(np.ptp(d[c].to_numpy(dtype=float))) <= EPS]
    active_x = [c for c in x_cols if c not in dropped_const]
    if not active_x:
        return {"status": "degenerate_constant_predictors", "y": y_col, "x": x_cols, "n": int(n),
                "reason": "all candidate predictors have zero variance"}
    X_raw = np.column_stack([d[c].to_numpy(dtype=float) for c in active_x])
    X = np.column_stack([np.ones(n), X_raw])
    names = ["intercept"] + active_x
    p_cols = X.shape[1]
    dof = n - p_cols
    beta, _, rank, _ = np.linalg.lstsq(X, y, rcond=None)
    collinear_warn = rank < p_cols
    fitted = X @ beta
    resid = y - fitted
    sse = float((resid ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = float(1.0 - sse / sst) if sst > EPS else None
    adj_r2 = float(1.0 - (1.0 - r2) * (n - 1) / dof) if (r2 is not None and dof > 0) else None
    sigma2 = sse / dof if dof > 0 else 0.0
    rmse = math.sqrt(sse / n)
    aic = float(n * math.log(max(sse / n, 1e-300)) + 2 * p_cols)
    bic = float(n * math.log(max(sse / n, 1e-300)) + p_cols * math.log(n))

    xtx_inv = None
    try:
        xtx_inv = np.linalg.inv(X.T @ X) if not collinear_warn else np.linalg.pinv(X.T @ X)
        cov = sigma2 * xtx_inv
        diag = np.maximum(np.diag(cov), 0.0)
        se = np.sqrt(diag)
        tvals = np.where(se > EPS, beta / se, np.nan)
        pvals = np.where(np.isfinite(tvals), 2.0 * stats.t.sf(np.abs(tvals), dof), np.nan)
    except Exception:
        se = tvals = pvals = None

    # HC3 heteroscedasticity-robust SE and Cook's distance via hat matrix diagonal
    se_hc3 = pvals_hc3 = None
    max_cooks_d = None
    n_influential = 0
    if xtx_inv is not None:
        try:
            H_diag = np.einsum("ij,jk,ik->i", X, xtx_inv, X)
            H_diag = np.clip(H_diag, 0.0, 1.0 - 1e-9)
            w_hc3 = (resid / (1.0 - H_diag)) ** 2
            meat = (X.T * w_hc3) @ X
            cov_hc3 = xtx_inv @ meat @ xtx_inv
            se_hc3 = np.sqrt(np.maximum(np.diag(cov_hc3), 0.0))
            t_hc3 = np.where(se_hc3 > EPS, beta / se_hc3, np.nan)
            pvals_hc3 = np.where(np.isfinite(t_hc3), 2.0 * stats.t.sf(np.abs(t_hc3), dof), np.nan)
            if sigma2 > EPS:
                cooks = (resid ** 2 / (p_cols * sigma2)) * (H_diag / ((1.0 - H_diag) ** 2))
                max_cooks_d = _num(np.nanmax(cooks))
                n_influential = int(np.sum(cooks > (4.0 / n)))
        except Exception:
            pass

    fstat = ((sst - sse) / (p_cols - 1)) / (sse / dof) if (dof > 0 and sse > EPS and len(active_x) > 0) else None
    fp = float(stats.f.sf(fstat, p_cols - 1, dof)) if fstat is not None else None

    # Standardized beta (for predictors)
    sd_y = float(y.std(ddof=1))
    std_betas = [None] + [float(beta[i + 1] * d[c].std(ddof=1) / sd_y) if sd_y > EPS else None for i, c in enumerate(active_x)]
    tcrit = float(stats.t.ppf(1 - alpha / 2, dof)) if dof > 0 else None
    coefs = []
    for i, nm in enumerate(names):
        se_i = _num(se[i]) if se is not None else None
        se_hc3_i = _num(se_hc3[i]) if se_hc3 is not None else None
        coefs.append({
            "term": nm, "estimate": float(beta[i]), "standardized_beta": std_betas[i],
            "se": se_i, "t": _num(tvals[i]) if tvals is not None else None,
            "df": int(dof),
            "p_value": _num(pvals[i]) if pvals is not None else None,
            "ci95": ([float(beta[i] - tcrit * se_i), float(beta[i] + tcrit * se_i)]
                     if (se_i is not None and tcrit is not None) else [None, None]),
            "se_hc3": se_hc3_i,
            "p_value_hc3": _num(pvals_hc3[i]) if pvals_hc3 is not None else None,
            "ci95_hc3": ([float(beta[i] - tcrit * se_hc3_i), float(beta[i] + tcrit * se_hc3_i)]
                         if (se_hc3_i is not None and tcrit is not None) else [None, None]),
        })

    # Diagnostics: residual normality, Breusch-Pagan, Durbin-Watson, VIF, bootstrap R^2 CI
    sh = normality_test(resid, alpha)
    # Breusch-Pagan test: regress e^2 on X
    bp = {"test": "Breusch-Pagan", "lm_statistic": None, "df": len(active_x), "p_value": None, "homoscedastic_at_alpha": None}
    try:
        e2 = resid ** 2
        sst_e2 = float(((e2 - e2.mean()) ** 2).sum())
        if sst_e2 > EPS:
            b_bp, *_ = np.linalg.lstsq(X, e2, rcond=None)
            sse_e2 = float(((e2 - X @ b_bp) ** 2).sum())
            r2_bp = max(0.0, 1.0 - sse_e2 / sst_e2)
            lm = float(n * r2_bp)
            p_bp = float(stats.chi2.sf(lm, len(active_x)))
            bp.update({"lm_statistic": lm, "p_value": p_bp, "homoscedastic_at_alpha": bool(p_bp >= alpha)})
    except Exception:
        pass
    dw = float(np.sum(np.diff(resid) ** 2) / sse) if (n > 2 and sse > EPS) else None
    vifs = _compute_vifs(X_raw, active_x)

    ci_r2 = [None, None]
    if r2 is not None and n >= 8 and n <= 5000:
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        b_r2 = []
        for _ in range(200):
            idx = rng.integers(0, n, size=n)
            Xb, yb = X[idx], y[idx]
            sst_b = float(((yb - yb.mean()) ** 2).sum())
            if sst_b <= EPS:
                continue
            bb, *_ = np.linalg.lstsq(Xb, yb, rcond=None)
            sse_b = float(((yb - Xb @ bb) ** 2).sum())
            b_r2.append(max(0.0, min(1.0, 1.0 - sse_b / sst_b)))
        if b_r2:
            ci_r2 = [float(np.percentile(b_r2, 100 * alpha / 2)), float(np.percentile(b_r2, 100 * (1 - alpha / 2)))]

    warns = []
    if dropped_const:
        warns.append(f"dropped constant predictor(s): {dropped_const}")
    if collinear_warn:
        warns.append("design matrix is rank-deficient (exact/near multicollinearity); SEs computed via Moore-Penrose pseudoinverse")
    if bp.get("homoscedastic_at_alpha") is False:
        warns.append("Breusch-Pagan test rejected homoscedasticity (p<alpha); prefer HC3 robust SEs/CIs")
    if any(v is not None and v > 10.0 for v in vifs.values()):
        warns.append("high multicollinearity detected (VIF > 10)")
    if max_cooks_d is not None and max_cooks_d > 1.0:
        warns.append(f"influential observation detected (max Cook's D = {max_cooks_d:.3g} > 1)")

    return {
        "status": "ok", "model": "ordinary_least_squares", "y": y_col, "x": active_x,
        "dropped_constant_predictors": dropped_const,
        "n": int(n), "dof_model": int(p_cols - 1), "dof_residual": int(dof),
        "r_squared": r2, "adj_r_squared": adj_r2, "ci95_r_squared": ci_r2,
        "f_statistic": _num(fstat), "f_df": [int(p_cols - 1), int(dof)], "f_p_value": fp,
        "residual_sd": math.sqrt(sigma2) if sigma2 >= 0 else None, "rmse": rmse, "aic": aic, "bic": bic,
        "coefficients": coefs,
        "diagnostics": {
            "residual_normality": sh, "homoscedasticity_breusch_pagan": bp,
            "durbin_watson": _num(dw), "vif": vifs,
            "cooks_distance": {"max": max_cooks_d, "n_above_4_over_n": n_influential, "threshold_4_over_n": float(4.0 / n)},
            "rank_deficient": bool(collinear_warn),
        },
        "assumptions": {
            "residual_normality": sh, "homoscedasticity": bp, "durbin_watson": _num(dw), "vif": vifs,
            "note": "OLS assumes linearity, independent errors, homoscedasticity (HC3 robust SE also reported), and no severe multicollinearity.",
        },
        "warnings": warns,
        "interpretation": (
            f"OLS 回归（{y_col} ~ {', '.join(active_x)}，n={n}）：R²={_fmt(r2)}（95% bootstrap CI {_fmt_ci(ci_r2)}），"
            f"adj R²={_fmt(adj_r2)}，F({p_cols - 1}, {dof})={_fmt(fstat)}，p={_fmt(fp)}。"
            "系数表示在其余协变量保持不变时的平均关联差异（附经典与 HC3 稳健标准误），不构成因果效应。"
        ),
    }


def _auc_roc_with_ci(y_bin, prob, alpha=0.05):
    y_bin = np.asarray(y_bin, dtype=int)
    prob = np.asarray(prob, dtype=float)
    pos = prob[y_bin == 1]
    neg = prob[y_bin == 0]
    n1, n0 = len(pos), len(neg)
    if n1 == 0 or n0 == 0:
        return None, [None, None]
    u_stat, _ = stats.mannwhitneyu(pos, neg, alternative="two-sided")
    auc = float(u_stat / (n1 * n0))
    # Hanley & McNeil (1982) SE approximation
    q1 = auc / (2.0 - auc)
    q2 = (2.0 * auc * auc) / (1.0 + auc)
    var_auc = (auc * (1.0 - auc) + (n1 - 1) * (q1 - auc * auc) + (n0 - 1) * (q2 - auc * auc)) / (n1 * n0)
    se = math.sqrt(max(0.0, var_auc))
    z = float(stats.norm.ppf(1 - alpha / 2))
    ci = [float(max(0.0, auc - z * se)), float(min(1.0, auc + z * se))]
    return auc, ci


def logistic_fit(df, y_col, x_cols, alpha=0.05):
    """Binary logistic regression via MLE (BFGS with exact gradient & Fisher Hessian SE) + diagnostics."""
    x_cols = list(x_cols)
    sub = df[[y_col] + x_cols].copy()
    # Map binary outcome to 0/1 cleanly
    y_raw = sub[y_col].map(lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() == "" else str(v).strip())
    levels = sorted(y_raw.dropna().unique().tolist())
    if len(levels) != 2:
        return {"status": "not_binary_outcome", "y": y_col, "n_levels": len(levels),
                "reason": f"logistic regression requires exactly 2 outcome classes; found {len(levels)}"}
    # Deterministic positive class choice
    pos_tokens = {"1", "1.0", "true", "yes", "positive", "case", "event", "pass", "high", "malignant", "是", "阳性"}
    if levels[1].lower() in pos_tokens and levels[0].lower() not in pos_tokens:
        neg_label, pos_label = levels[0], levels[1]
    elif levels[0].lower() in pos_tokens and levels[1].lower() not in pos_tokens:
        neg_label, pos_label = levels[1], levels[0]
    else:
        neg_label, pos_label = levels[0], levels[1]
    sub["_y_bin"] = y_raw.map({neg_label: 0.0, pos_label: 1.0})
    for c in x_cols:
        sub[c] = pd.to_numeric(sub[c], errors="coerce")
    d = sub[["_y_bin"] + x_cols].dropna()
    n = len(d)
    if n < max(10, len(x_cols) + 4):
        return {"status": "insufficient_data", "y": y_col, "n": int(n), "required": max(10, len(x_cols) + 4),
                "reason": "insufficient complete rows for logistic regression"}
    y = d["_y_bin"].to_numpy(dtype=float)
    n_pos, n_neg = int(y.sum()), int((1.0 - y).sum())
    if n_pos < 2 or n_neg < 2:
        return {"status": "insufficient_class_count", "y": y_col, "n": int(n), "n_positive": n_pos, "n_negative": n_neg,
                "reason": "each binary outcome class needs at least 2 observations"}
    dropped_const = [c for c in x_cols if float(np.ptp(d[c].to_numpy(dtype=float))) <= EPS]
    active_x = [c for c in x_cols if c not in dropped_const]
    if not active_x:
        return {"status": "degenerate_constant_predictors", "y": y_col, "n": int(n), "reason": "all predictors are constant"}

    X_raw = np.column_stack([d[c].to_numpy(dtype=float) for c in active_x])
    # Standardize internally for numerical stability, then transform back to original scale
    mu = X_raw.mean(axis=0)
    sd = X_raw.std(axis=0, ddof=0)
    sd = np.where(sd > EPS, sd, 1.0)
    Xs = np.column_stack([np.ones(n), (X_raw - mu) / sd])
    X_orig = np.column_stack([np.ones(n), X_raw])
    p_cols = X_orig.shape[1]

    def _sigmoid(z):
        z = np.clip(z, -35.0, 35.0)
        return 1.0 / (1.0 + np.exp(-z))

    def _nll(theta):
        eta = Xs @ theta
        # Numerically stable log-loss: log(1 + exp(eta)) - y * eta
        ll = np.sum(np.logaddexp(0.0, eta) - y * eta)
        return float(ll)

    def _grad(theta):
        prob = _sigmoid(Xs @ theta)
        return Xs.T @ (prob - y)

    p0 = float(np.clip(y.mean(), 1e-6, 1.0 - 1e-6))
    ll_null = float(n_pos * math.log(p0) + n_neg * math.log(1.0 - p0))
    init = np.zeros(p_cols)
    init[0] = math.log(p0 / (1.0 - p0))
    opt = optimize.minimize(_nll, init, jac=_grad, method="BFGS", options={"maxiter": 300, "gtol": 1e-7})
    theta_s = opt.x
    # Transform back to original predictor scale
    beta = np.zeros(p_cols)
    beta[1:] = theta_s[1:] / sd
    beta[0] = theta_s[0] - float(np.sum(theta_s[1:] * mu / sd))
    prob = _sigmoid(X_orig @ beta)
    ll_model = -float(np.sum(np.logaddexp(0.0, X_orig @ beta) - y * (X_orig @ beta)))
    lr_stat = max(0.0, 2.0 * (ll_model - ll_null))
    lr_df = len(active_x)
    lr_p = float(stats.chi2.sf(lr_stat, lr_df))
    pseudo_r2 = float(1.0 - ll_model / ll_null) if abs(ll_null) > EPS else None
    aic = float(2 * p_cols - 2 * ll_model)
    bic = float(p_cols * math.log(n) - 2 * ll_model)
    brier = float(np.mean((y - prob) ** 2))
    auc, ci_auc = _auc_roc_with_ci(y.astype(int), prob, alpha=alpha)

    # Fisher information Hessian on original scale: X^T diag(p(1-p)) X
    W = np.clip(prob * (1.0 - prob), 1e-12, 0.25)
    H = (X_orig.T * W) @ X_orig
    separation_suspected = bool(np.max(np.abs(theta_s)) > 15.0 or not opt.success)
    try:
        cov = np.linalg.inv(H)
        se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    except Exception:
        cov = np.linalg.pinv(H)
        se = np.sqrt(np.maximum(np.diag(cov), 0.0))
        separation_suspected = True

    zcrit = float(stats.norm.ppf(1 - alpha / 2))
    names = ["intercept"] + active_x
    coefs = []
    for i, nm in enumerate(names):
        b_i = float(beta[i])
        se_i = _num(se[i]) if se is not None else None
        z_i = (b_i / se_i) if (se_i is not None and se_i > EPS) else None
        p_i = float(2.0 * stats.norm.sf(abs(z_i))) if z_i is not None else None
        ci_b = [float(b_i - zcrit * se_i), float(b_i + zcrit * se_i)] if se_i is not None else [None, None]
        or_val = float(math.exp(np.clip(b_i, -50, 50)))
        ci_or = ([float(math.exp(np.clip(ci_b[0], -50, 50))), float(math.exp(np.clip(ci_b[1], -50, 50)))]
                 if ci_b[0] is not None else [None, None])
        coefs.append({
            "term": nm, "estimate": b_i, "se": se_i, "wald_z": _num(z_i), "p_value": p_i,
            "ci95": ci_b, "odds_ratio": or_val, "ci95_odds_ratio": ci_or,
        })

    # Hosmer-Lemeshow goodness-of-fit (quantile bins, up to 10 groups)
    hl = {"test": "Hosmer-Lemeshow", "statistic": None, "df": None, "p_value": None, "calibrated_at_alpha": None}
    try:
        g_bins = min(10, max(3, n // 10))
        bins = pd.qcut(prob, q=g_bins, duplicates="drop")
        df_hl = pd.DataFrame({"y": y, "p": prob, "bin": bins})
        grp = df_hl.groupby("bin", observed=True).agg(n=("y", "size"), obs=("y", "sum"), exp=("p", "sum"))
        if len(grp) >= 3:
            num = (grp["obs"] - grp["exp"]) ** 2
            den = np.maximum(grp["exp"] * (1.0 - grp["exp"] / grp["n"]), EPS)
            hl_stat = float((num / den).sum())
            hl_df = int(len(grp) - 2)
            hl_p = float(stats.chi2.sf(hl_stat, hl_df))
            hl.update({"statistic": hl_stat, "df": hl_df, "p_value": hl_p, "calibrated_at_alpha": bool(hl_p >= alpha)})
    except Exception:
        pass

    vifs = _compute_vifs(X_raw, active_x)
    warns = []
    if dropped_const:
        warns.append(f"dropped constant predictor(s): {dropped_const}")
    if separation_suspected:
        warns.append("complete/quasi-complete separation or slow convergence suspected; Wald SEs and OR CIs may be unstable")
    if min(n_pos, n_neg) < 10 * len(active_x):
        warns.append(f"events per variable (EPV = {min(n_pos, n_neg) / len(active_x):.1f}) < 10; coefficients may be overfit")

    return {
        "status": "ok", "model": "logistic_regression", "y": y_col, "x": active_x,
        "positive_class": pos_label, "negative_class": neg_label,
        "n": int(n), "n_positive": n_pos, "n_negative": n_neg,
        "converged": bool(opt.success),
        "log_likelihood": ll_model, "log_likelihood_null": ll_null,
        "lr_statistic": lr_stat, "lr_df": int(lr_df), "lr_p_value": lr_p,
        "mcfadden_pseudo_r2": pseudo_r2, "aic": aic, "bic": bic,
        "auc_roc": auc, "ci95_auc_roc": ci_auc, "brier_score": brier,
        "coefficients": coefs,
        "diagnostics": {"hosmer_lemeshow": hl, "vif": vifs, "separation_suspected": separation_suspected},
        "assumptions": {
            "hosmer_lemeshow": hl, "vif": vifs, "events_per_variable": float(min(n_pos, n_neg) / len(active_x)),
            "note": "Logistic regression assumes linearity in the log-odds, independent observations, and no severe multicollinearity/separation.",
        },
        "warnings": warns,
        "interpretation": (
            f"二元 Logistic 回归（{y_col}={pos_label} vs {neg_label} ~ {', '.join(active_x)}，n={n}，阳性={n_pos}）："
            f"似然比检验 χ²({lr_df})={_fmt(lr_stat)}，p={_fmt(lr_p)}；McFadden pseudo-R²={_fmt(pseudo_r2)}，"
            f"AUC={_fmt(auc)}（95% CI {_fmt_ci(ci_auc)}），Brier={_fmt(brier)}。"
            "比值比（OR）及 95% CI 仅反映协变量调整后的关联强度，不构成因果效应。"
        ),
    }


def ols_predict_delta(df, y_col, x_cols, baseline=None, intervention=None, alpha=0.05):
    """Predicted mean-response change for a hypothetical change in one predictor."""
    baseline = dict(baseline or {})
    intervention = dict(intervention or {})
    x_cols = list(x_cols)
    d = df[[y_col] + x_cols].apply(pd.to_numeric, errors="coerce").dropna()
    n = len(d)
    if n < len(x_cols) + 4:
        return {"status": "insufficient_data", "n": int(n), "required": len(x_cols) + 4,
                "reason": "not enough complete rows to fit the regression with residual degrees of freedom"}
    var = intervention.get("variable")
    if var not in x_cols:
        return {"status": "insufficient_data", "reason": f"intervention variable {var!r} not in model predictors {x_cols}"}
    change_type = intervention.get("change_type", "delta")
    try:
        change = float(intervention.get("value"))
    except (TypeError, ValueError):
        return {"status": "insufficient_data", "reason": "intervention value is not numeric"}
    means = d[x_cols].mean()
    x0 = np.array([1.0] + [float(baseline.get(c, means[c])) for c in x_cols])
    x1 = x0.copy()
    idx = x_cols.index(var) + 1
    if change_type == "percent":
        x1[idx] = x0[idx] * (1.0 + change / 100.0)
    elif change_type == "delta":
        x1[idx] = x0[idx] + change
    elif change_type == "absolute":
        x1[idx] = change
    else:
        return {"status": "insufficient_data", "reason": f"unsupported change_type {change_type!r}"}
    y = d[y_col].to_numpy(dtype=float)
    X = np.column_stack([np.ones(n)] + [d[c].to_numpy(dtype=float) for c in x_cols])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = n - X.shape[1]
    sse = float((resid ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - sse / sst if sst > EPS else None
    try:
        xtx_inv = np.linalg.inv(X.T @ X)
    except np.linalg.LinAlgError:
        xtx_inv = np.linalg.pinv(X.T @ X)
    cov = (sse / dof) * xtx_inv
    tcrit = float(stats.t.ppf(1 - alpha / 2, dof))
    y0 = float(x0 @ beta)
    y1 = float(x1 @ beta)
    delta_v = x1 - x0
    delta_hat = float(delta_v @ beta)
    se_delta = float(math.sqrt(max(0.0, float(delta_v @ cov @ delta_v))))
    se_pred_mean = float(math.sqrt(max(0.0, float(x1 @ cov @ x1))))
    lo, hi = float(d.loc[:, var].min()), float(d.loc[:, var].max())
    expanded = bool(x1[idx] < lo - 1e-12 or x1[idx] > hi + 1e-12)
    return {
        "status": "ok", "model": "ordinary_least_squares", "y": y_col, "x": x_cols, "n": int(n),
        "dof_residual": int(dof), "r_squared": r2, "residual_sd": math.sqrt(sse / dof),
        "intervention": {"variable": var, "change_type": change_type, "value": change},
        "baseline_values": {c: float(x0[i + 1]) for i, c in enumerate(x_cols)},
        "counterfactual_values": {c: float(x1[i + 1]) for i, c in enumerate(x_cols)},
        "baseline_predicted_outcome": y0, "counterfactual_predicted_outcome": y1,
        "predicted_change": delta_hat,
        "ci95_predicted_change": [delta_hat - tcrit * se_delta, delta_hat + tcrit * se_delta],
        "ci95_counterfactual_mean": [y1 - tcrit * se_pred_mean, y1 + tcrit * se_pred_mean],
        "ci_method": f"t interval, df={dof}, mean-response uncertainty only (excludes residual/prediction noise)",
        "predictor_observed_range": [float(lo), float(hi)],
        "counterfactual_within_observed_range": not expanded,
        "extrapolation_warning": (f"counterfactual value {float(x1[idx]):.6g} is outside observed range [{lo:.6g}, {hi:.6g}]" if expanded else None),
        "assumptions": [
            "OLS linearity and additivity; all other predictors held at baseline values",
            "association-based counterfactual, NOT a causal intervention estimate",
            "mean-response interval only; not an individual prediction interval",
            "observational data; unmeasured confounding may bias the coefficient",
        ],
        "interpretation": (f"若 {var} 从 {float(x0[idx]):.6g} 变为 {float(x1[idx]):.6g}，"
                           f"模型预测 {y_col} 的均值变化为 {delta_hat:.6g}（95% CI [{delta_hat - tcrit * se_delta:.6g}, {delta_hat + tcrit * se_delta:.6g}]），"
                           f"预测值由 {y0:.6g} 变为 {y1:.6g}。这是基于观测关联的线性外推/情景预测，不是因果效应；"
                           "需满足线性、无遗漏变量与其它变量不变等假设。"),
    }


_OVERCLAIM_PATTERNS = (
    (re.compile(r"证明(?:有效|成立|存在因果|无差异|相同|独立|变量完全独立)"),
     re.compile(r"(?:不能|无法|并不|并未|未能|不可|不足以|绝不|不|非|未|无)[^，。；;\n]{0,6}$"),
     "unqualified '证明' overclaim"),
    (re.compile(r"(?:直接)?(?:导致|造成|引起了|引发了)"),
     re.compile(r"(?:不能|无法|并不|并未|不等于|不构成|非|不|未|无)[^，。；;\n]{0,6}$"),
     "causal verb overclaim"),
    (re.compile(r"\b(?:proves|causes|confirms\s+no\s+difference)\b", re.I),
     re.compile(r"\b(?:not|never|cannot|can't|does\s+not|do\s+not|unable\s+to)\s+(?:[a-z]+\s+){0,2}$", re.I),
     "English causal/proof overclaim"),
)


def audit_interpretation_guardrails(texts):
    """Audit interpretation prose for causal overclaiming or p-value misinterpretation."""
    violations = []
    checked = 0
    for idx, raw in enumerate(texts or []):
        s = str(raw or "").strip()
        if not s:
            continue
        checked += 1
        for pat, neg_before, label in _OVERCLAIM_PATTERNS:
            for m in pat.finditer(s):
                prefix = s[max(0, m.start() - 18):m.start()]
                clause_tail = s[m.end():m.end() + 30]
                if neg_before.search(prefix):
                    continue
                if label == "causal verb overclaim" and re.search(r"(非因果|不等于因果|不构成因果)", clause_tail):
                    continue
                violations.append({"index": idx, "rule": label, "snippet": s[max(0, m.start() - 15):m.end() + 25]})
    return {"passed": len(violations) == 0, "n_texts_checked": checked, "violations": violations}


def questions_to_requests(questions, columns):
    """Turn plain-language questions into candidate structured requests (best effort)."""
    cols = [str(c) for c in columns]
    reqs = []
    if not isinstance(questions, (list, tuple)):
        questions = [questions] if isinstance(questions, str) else []
    for q in questions:
        if isinstance(q, dict):
            reqs.append({"question": q.get("question") or q.get("text") or str(q), "spec": q})
            continue
        text = str(q)
        mentioned = sorted({c for c in cols if c and c in text}, key=len, reverse=True)
        if len(mentioned) < 2:
            reqs.append({"question": text, "spec": None})
            continue
        low = text.lower()
        corr_words = ("correlat", "associat", "relationship", "相关", "关联", "关系")
        group_words = ("difference", "differ", "compare", "comparison", "group", "effect of", "impact", "差异", "比较", "不同", "影响", "组间")
        reg_words = ("regress", "predict", "回归", "预测")
        if any(w in low for w in reg_words) and len(mentioned) >= 2:
            reqs.append({"question": text, "spec": {"action": "ols", "y": mentioned[0], "x": mentioned[1:]}})
        elif any(w in low for w in corr_words) and len(mentioned) >= 2:
            reqs.append({"question": text, "spec": {"action": "correlation", "columns": mentioned[:2]}})
        elif any(w in low for w in group_words) and len(mentioned) >= 2:
            reqs.append({"question": text, "spec": {"action": "group_test", "columns": mentioned[:2]}})
        else:
            reqs.append({"question": text, "spec": {"action": "describe", "columns": mentioned[:4]}})
    return reqs
