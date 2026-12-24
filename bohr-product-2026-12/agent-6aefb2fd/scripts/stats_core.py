"""Statistical helpers with explicit assumption checks, effect sizes and CIs."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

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


def mean_ci(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    if n < 2:
        return [None, None]
    m = float(a.mean())
    se = float(a.std(ddof=1) / math.sqrt(n))
    t = float(stats.t.ppf(1 - alpha / 2, n - 1))
    return [m - t * se, m + t * se]


def bootstrap_ci(a, func, n_boot=BOOTSTRAP_SAMPLES, seed=BOOTSTRAP_SEED, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    if n < 3:
        return [None, None]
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
        return out
    mean = float(vals.mean())
    sd = float(vals.std(ddof=1)) if n > 1 else None
    out.update({
        "mean": mean, "sd": sd, "sem": float(sd / math.sqrt(n)) if sd is not None else None,
        "ci95_mean": mean_ci(vals, alpha), "ci95_mean_method": f"t interval, df={n-1}, alpha={alpha}",
        "median": float(np.median(vals)), "min": float(vals.min()), "max": float(vals.max()),
        "range": float(vals.max() - vals.min()),
        "q1": float(np.percentile(vals, 25)), "q3": float(np.percentile(vals, 75)),
        "iqr": float(np.percentile(vals, 75) - np.percentile(vals, 25)),
        "skewness": float(stats.skew(vals, bias=False)) if n > 2 else None,
        "kurtosis_excess": float(stats.kurtosis(vals, bias=False)) if n > 3 else None,
        "cv": (sd / abs(mean)) if (sd is not None and abs(mean) > EPS) else None,
        "definition_unit": "same as source column",
    })
    if bootstrap_median_ci and n >= 4:
        out["ci95_median"] = bootstrap_ci(vals, np.median, seed=BOOTSTRAP_SEED)
        out["ci95_median_method"] = f"percentile bootstrap, {BOOTSTRAP_SAMPLES} resamples, seed={BOOTSTRAP_SEED}"
    else:
        out["ci95_median"] = [None, None]
    q1, q3 = out["q1"], out["q3"]
    iqr = q3 - q1
    lo, hi = q1 - outlier_k * iqr, q3 + outlier_k * iqr
    out["outlier_rule"] = f"IQR rule (Q1-{outlier_k}*IQR, Q3+{outlier_k}*IQR); flag only"
    out["outlier_bounds"] = [lo, hi]
    out["n_outliers_iqr"] = int(((vals < lo) | (vals > hi)).sum()) if iqr > 0 else 0
    mad = float(np.median(np.abs(vals - np.median(vals))))
    if mad > 0:
        out["n_outliers_mad"] = int((np.abs(vals - np.median(vals)) / (0.6745 * mad) > 3.5).sum())
        out["mad_outlier_rule"] = "|x-median|/0.6745 > 3.5 (flag only)"
    else:
        out["n_outliers_mad"] = 0
    return out


def normality_test(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    res = {"n": int(n), "alpha": alpha}
    try:
        if 3 <= n <= 5000:
            st, p = stats.shapiro(a)
            res.update({"test": "Shapiro-Wilk", "statistic": float(st), "p_value": float(p), "normal_at_alpha": bool(p >= alpha)})
        elif n > 5000 and n >= 8:
            st, p = stats.normaltest(a)
            res.update({"test": "D'Agostino-Pearson", "statistic": float(st), "p_value": float(p), "normal_at_alpha": bool(p >= alpha),
                        "note": "Shapiro-Wilk limited to n<=5000"})
        else:
            res.update({"test": None, "statistic": None, "p_value": None, "normal_at_alpha": None, "note": "n too small for normality test"})
    except Exception as exc:
        res.update({"test": None, "statistic": None, "p_value": None, "normal_at_alpha": None, "note": str(exc)})
    return res


def variance_test(groups, alpha=0.05):
    gs = [np.asarray(g, dtype=float) for g in groups if len(g) >= 2]
    if len(gs) < 2:
        return {"test": "Levene", "statistic": None, "p_value": None, "equal_variance_at_alpha": None}
    try:
        st, p = stats.levene(*gs, center="median")
        res = {"test": "Levene (median)", "statistic": float(st), "p_value": float(p),
               "equal_variance_at_alpha": bool(p >= alpha), "alpha": alpha}
        if all(len(g) >= 3 for g in gs):
            try:
                sb, pb = stats.bartlett(*gs)
                res["bartlett"] = {"statistic": float(sb), "p_value": float(pb), "equal_variance_at_alpha": bool(pb >= alpha)}
            except Exception:
                pass
        return res
    except Exception as exc:
        return {"test": "Levene (median)", "statistic": None, "p_value": None, "equal_variance_at_alpha": None, "error": str(exc)}


def _group_summary(a, alpha=0.05):
    a = np.asarray(a, dtype=float)
    n = len(a)
    return {
        "n": int(n), "mean": float(a.mean()), "sd": float(a.std(ddof=1)) if n > 1 else None,
        "sem": float(a.std(ddof=1) / math.sqrt(n)) if n > 1 else None,
        "ci95_mean": mean_ci(a, alpha),
        "median": float(np.median(a)), "q1": float(np.percentile(a, 25)), "q3": float(np.percentile(a, 75)),
        "min": float(a.min()), "max": float(a.max()),
    }


def hedges_g(a, b, alpha=0.05):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return {"cohen_d": None, "hedges_g": None, "ci95_cohen_d": [None, None], "ci95_hedges_g": [None, None]}
    s1, s2 = a.std(ddof=1), b.std(ddof=1)
    sp = math.sqrt(((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / (n1 + n2 - 2))
    if sp <= EPS:
        d = 0.0
        se_d = None
    else:
        d = (a.mean() - b.mean()) / sp
        se_d = math.sqrt((n1 + n2) / (n1 * n2) + d * d / (2 * (n1 + n2)))
    j = 1 - 3 / (4 * (n1 + n2) - 9) if (n1 + n2) > 3 else 1.0
    g = d * j
    if se_d is not None:
        # use t critical with normal approximation for d CI
        z = float(stats.norm.ppf(1 - alpha / 2))
        ci_d = [d - z * se_d, d + z * se_d]
        ci_g = [g - z * se_d * j, g + z * se_d * j]
        method = "large-sample normal approximation (SE of d)"
    else:
        ci_d = [None, None]
        ci_g = [None, None]
        method = "unavailable"
    return {"cohen_d": float(d), "hedges_g": float(g), "ci95_cohen_d": ci_d, "ci95_hedges_g": ci_g,
            "ci_method": method, "correction_J": float(j), "pooled_sd": float(sp) if sp > 0 else 0.0}


def _welch_anova(groups):
    k = len(groups)
    ns = np.array([len(g) for g in groups], dtype=float)
    means = np.array([g.mean() for g in groups], dtype=float)
    var = np.array([g.var(ddof=1) for g in groups], dtype=float)
    if np.any(var <= 0):
        return None
    w = ns / var
    W = w.sum()
    mw = (w * means).sum() / W
    A = (w * (means - mw) ** 2).sum() / (k - 1)
    term = (((1 - w / W) ** 2) / (ns - 1)).sum()
    B = 1 + (2 * (k - 2) / (k * k - 1)) * term
    F = A / B
    df1 = k - 1
    df2 = (k * k - 1) / (3 * term) if term > 0 else None
    p = float(stats.f.sf(F, df1, df2)) if df2 else None
    return {"statistic": float(F), "df1": float(df1), "df2": float(df2) if df2 else None, "p_value": p}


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
    else:  # benjamini-hochberg
        running = 1.0
        for rank in range(m - 1, -1, -1):
            pos = order[rank]
            val = min(1.0, ps[pos] * m / (rank + 1))
            running = min(running, val)
            adj[pos] = running
    out[idx] = np.clip(adj, 0, 1)
    return [float(v) if np.isfinite(v) else None for v in out]


def _two_group_test(a, b, alpha, alternative):
    res = {"n1": int(len(a)), "n2": int(len(b)), "mean1": float(a.mean()), "mean2": float(b.mean()),
           "mean_difference": float(a.mean() - b.mean()),
           "median_difference": float(np.median(a) - np.median(b))}
    # difference CI: Welch t-based
    m1, m2 = a.mean(), b.mean()
    s1, s2 = a.std(ddof=1), b.std(ddof=1)
    se = math.sqrt(s1 * s1 / len(a) + s2 * s2 / len(b))
    if se > 0:
        denom = (s1 * s1 / len(a)) ** 2 / (len(a) - 1) + (s2 * s2 / len(b)) ** 2 / (len(b) - 1)
        df = (s1 * s1 / len(a) + s2 * s2 / len(b)) ** 2 / denom if denom > 0 else float(len(a) + len(b) - 2)
        tcrit = stats.t.ppf(1 - alpha / 2, df)
        res["ci95_mean_difference"] = [float(m1 - m2 - tcrit * se), float(m1 - m2 + tcrit * se)]
        res["ci_method"] = "Welch t interval for mean difference"
    else:
        res["ci95_mean_difference"] = [None, None]
    res.update(hedges_g(a, b, alpha))
    return res


def compare_paired_columns(df, col_a, col_b, alpha=0.05):
    d = df[[col_a, col_b]].apply(pd.to_numeric, errors="coerce").dropna()
    n = len(d)
    base = {"value_columns": [col_a, col_b], "n_pairs": int(n), "alpha": alpha, "paired": True}
    if n < 3:
        return {**base, "status": "insufficient_data", "reason": "fewer than 3 complete pairs"}
    a = d[col_a].to_numpy(dtype=float)
    b = d[col_b].to_numpy(dtype=float)
    diff = a - b
    if np.all(np.abs(diff) <= EPS):
        return {
            **base, "status": "ok", "method": "paired_t", "statistic": 0.0,
            "p_value": 1.0, "reject_null": False,
            "mean_difference": 0.0, "median_difference": 0.0,
            "ci95_mean_difference": [0.0, 0.0], "ci_method": "degenerate zero difference",
            "effect_size": {"cohen_dz": 0.0, "ci95_cohen_dz": [0.0, 0.0], "ci_method": "degenerate zero difference"},
            "assumptions": {"normality_of_differences": {"n": int(n), "test": None, "p_value": None, "normal_at_alpha": None, "note": "all paired differences are zero"}, "selected_parametric": True},
            "warnings": ["all paired differences are zero"],
            "interpretation": f"配对数据 {col_a} 与 {col_b} 差值恒为 0（n={n}），p=1，未拒绝原假设。",
        }
    sh = normality_test(diff, alpha)
    use_t = sh.get("normal_at_alpha") is not False or n >= 30
    if use_t:
        st, p = stats.ttest_rel(a, b, alternative="two-sided")
        method, stat = "paired_t", float(st)
    else:
        try:
            st, p = stats.wilcoxon(diff, alternative="two-sided", zero_method="wilcox")
            method, stat = "wilcoxon_signed_rank", float(st)
        except Exception:
            st, p = stats.ttest_rel(a, b)
            method, stat = "paired_t", float(st)
    if not (math.isfinite(stat) and math.isfinite(float(p))):
        stat, p = 0.0, 1.0
    sd_diff = float(diff.std(ddof=1))
    dz = float(diff.mean() / sd_diff) if sd_diff > EPS else 0.0
    ci = mean_ci(diff, alpha)
    n_boot = BOOTSTRAP_SAMPLES
    se_dz = math.sqrt(1 / n + dz * dz / (2 * n)) if n > 2 else None
    z = stats.norm.ppf(1 - alpha / 2)
    return {
        **base, "status": "ok", "method": method, "statistic": stat,
        "p_value": float(p), "reject_null": bool(p < alpha),
        "mean_difference": float(diff.mean()), "median_difference": float(np.median(diff)),
        "ci95_mean_difference": ci, "ci_method": f"paired t interval, df={n-1}",
        "effect_size": {"cohen_dz": dz, "ci95_cohen_dz": [dz - z * se_dz, dz + z * se_dz] if se_dz else [None, None],
                        "ci_method": "large-sample normal approximation"},
        "assumptions": {"normality_of_differences": sh, "selected_parametric": bool(use_t)},
        "interpretation": ("配对 " + method + "：均值差=" + f"{diff.mean():.6g}" + "，95% CI=" + f"[{ci[0]:.6g}, {ci[1]:.6g}]" if ci[0] is not None else
                           "配对 " + method + "：p=" + f"{p:.6g}") +
                          ("；在 α=" + str(alpha) + " 下拒绝原假设。统计显著不等同于实际重要性。" if p < alpha else
                           "；未发现显著差异（不能据此证明无差异）。"),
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
        piv = piv.dropna()
        levels = list(pd.unique(piv[group_col].astype(str)))
        if len(levels) == 2:
            wide = piv.pivot_table(index=subject_col, columns=group_col, values=value_col, aggfunc="mean")
            if levels[0] in wide.columns and levels[1] in wide.columns:
                r = compare_paired_columns(wide.reset_index(), levels[0], levels[1], alpha)
                r.update({"value": value_col, "group": group_col, "subject": subject_col})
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
              "sample_sizes": {labels[i]: len(groups[i]) for i in range(k)},
              "group_summaries": {labels[i]: _group_summary(groups[i], alpha) for i in range(k)},
              "dropped_groups": [str(g) for g in sorted(set(d["group"].unique())) if str(g) not in labels],
              "assumptions": {}, "warnings": []}
    normality = {labels[i]: normality_test(groups[i], alpha) for i in range(k)}
    result["assumptions"]["normality_per_group"] = normality
    all_normal = all(v.get("normal_at_alpha") is not False for v in normality.values())
    all_large = all(len(g) >= 30 for g in groups)
    normal_ok = all_normal or all_large
    result["assumptions"]["all_groups_normal_at_alpha"] = bool(all_normal)
    result["assumptions"]["all_groups_n_ge_30"] = bool(all_large)
    result["assumptions"]["normality_ok_for_parametric"] = bool(normal_ok)
    if k == 2:
        a, b = groups
        vt = variance_test(groups, alpha)
        result["assumptions"]["variance"] = vt
        equal_var = vt.get("equal_variance_at_alpha")
        if paired:
            n_pairs = min(len(a), len(b))
            a, b = a[:n_pairs], b[:n_pairs]
            diff = a - b
            sh = normality_test(diff, alpha)
            use_t = sh.get("normal_at_alpha") is not False or n_pairs >= 30
            if use_t:
                st, p = stats.ttest_rel(a, b, alternative=alternative)
                meth = "paired_t"
            else:
                try:
                    st, p = stats.wilcoxon(diff, alternative=alternative, zero_method="wilcox")
                    meth = "wilcoxon_signed_rank"
                except Exception:
                    st, p = stats.ttest_rel(a, b, alternative=alternative)
                    meth = "paired_t"
            sd_diff = float(diff.std(ddof=1))
            dz = float(diff.mean() / sd_diff) if sd_diff > EPS else 0.0
            se_dz = math.sqrt(1 / n_pairs + dz * dz / (2 * n_pairs)) if n_pairs > 2 else None
            z = stats.norm.ppf(1 - alpha / 2)
            result.update({
                "status": "ok", "method": meth, "statistic": float(st), "df": n_pairs - 1 if meth == "paired_t" else None,
                "p_value": float(p), "reject_null": bool(p < alpha),
                "mean_difference": float(a.mean() - b.mean()), "median_difference": float(np.median(a) - np.median(b)),
                "ci95_mean_difference": mean_ci(diff, alpha), "effect_size": {
                    "cohen_dz": dz, "ci95_cohen_dz": [dz - z * se_dz, dz + z * se_dz] if se_dz else [None, None],
                    "ci_method": "large-sample normal approximation"},
                "assumptions": {**result["assumptions"], "normality_of_differences": sh},
                "n_pairs": int(n_pairs),
            })
            result["interpretation"] = _interpret(result, labels)
            return result
        if method not in ("auto", "welch_t", "student_t", "mann_whitney"):
            result["warnings"].append(f"requested method {method} not applicable to two groups; used auto")
        if method in ("welch_t", "student_t"):
            use_t = True
            equal_var = method == "student_t"
        elif method == "mann_whitney":
            use_t = False
        else:
            use_t = bool(normal_ok)
        if use_t:
            s1, s2 = a.var(ddof=1), b.var(ddof=1)
            if s1 <= EPS and s2 <= EPS:
                # Zero variance in both groups: avoid 0/0 in Welch df or ttest_ind NaN
                if abs(float(a.mean() - b.mean())) <= EPS:
                    st, p = 0.0, 1.0
                    meth = "mann_whitney_u"
                    result["warnings"].append("both groups are constant with equal value; t-test degenerate, used fallback p=1.0")
                    result.update(_two_group_test(a, b, alpha, alternative))
                    result.update({"method": meth, "statistic": float(st), "p_value": float(p),
                                   "reject_null": False,
                                   "effect_size": {"rank_biserial": 0.0, "cohen_d": result.pop("cohen_d"), "hedges_g": result.pop("hedges_g"),
                                                   "ci95_cohen_d": result.pop("ci95_cohen_d"), "ci95_hedges_g": result.pop("ci95_hedges_g"),
                                                   "ci_method": result.pop("ci_method", None), "correction_J": result.pop("correction_J", None),
                                                   "pooled_sd": result.pop("pooled_sd", None)}})
                else:
                    alt = "two-sided" if alternative == "two-sided" else alternative
                    st, p = stats.mannwhitneyu(a, b, alternative=alt)
                    n1, n2 = len(a), len(b)
                    r_rb = 2 * float(st) / (n1 * n2) - 1
                    result["warnings"].append("both groups have zero variance; used Mann-Whitney U instead of t-test")
                    result.update(_two_group_test(a, b, alpha, alternative))
                    result.update({"method": "mann_whitney_u", "statistic": float(st), "p_value": float(p),
                                   "reject_null": bool(p < alpha),
                                   "effect_size": {"rank_biserial": r_rb, "cohen_d": result.pop("cohen_d"), "hedges_g": result.pop("hedges_g"),
                                                   "ci95_cohen_d": result.pop("ci95_cohen_d"), "ci95_hedges_g": result.pop("ci95_hedges_g"),
                                                   "ci_method": result.pop("ci_method", None), "correction_J": result.pop("correction_J", None),
                                                   "pooled_sd": result.pop("pooled_sd", None)}})
                result["interpretation"] = _interpret(result, labels)
                return result
            if equal_var:
                st, p = stats.ttest_ind(a, b, equal_var=True, alternative=alternative)
                meth = "student_t"
                df = len(a) + len(b) - 2
            else:
                st, p = stats.ttest_ind(a, b, equal_var=False, alternative=alternative)
                meth = "welch_t"
                denom = (s1 / len(a)) ** 2 / (len(a) - 1) + (s2 / len(b)) ** 2 / (len(b) - 1)
                df = (s1 / len(a) + s2 / len(b)) ** 2 / denom if denom > 0 else float(len(a) + len(b) - 2)
            if not (math.isfinite(float(st)) and math.isfinite(float(p))):
                st, p = 0.0, 1.0
            result.update(_two_group_test(a, b, alpha, alternative))
            result.update({"method": meth, "statistic": float(st), "df": float(df), "p_value": float(p),
                           "reject_null": bool(p < alpha), "effect_size": {
                               "cohen_d": result.pop("cohen_d"), "hedges_g": result.pop("hedges_g"),
                               "ci95_cohen_d": result.pop("ci95_cohen_d"), "ci95_hedges_g": result.pop("ci95_hedges_g"),
                               "ci_method": result.pop("ci_method", None), "correction_J": result.pop("correction_J", None),
                               "pooled_sd": result.pop("pooled_sd", None)}})
        else:
            alt = "two-sided" if alternative == "two-sided" else alternative
            st, p = stats.mannwhitneyu(a, b, alternative=alt)
            n1, n2 = len(a), len(b)
            r_rb = 2 * float(st) / (n1 * n2) - 1
            result.update(_two_group_test(a, b, alpha, alternative))
            result.update({"method": "mann_whitney_u", "statistic": float(st), "p_value": float(p),
                           "reject_null": bool(p < alpha),
                           "effect_size": {"rank_biserial": r_rb, "cohen_d": result.pop("cohen_d"), "hedges_g": result.pop("hedges_g"),
                                           "ci95_cohen_d": result.pop("ci95_cohen_d"), "ci95_hedges_g": result.pop("ci95_hedges_g"),
                                           "ci_method": result.pop("ci_method", None), "correction_J": result.pop("correction_J", None),
                                           "pooled_sd": result.pop("pooled_sd", None),
                                           "note": "rank_biserial = 2*U/(n1*n2)-1 for group1 vs group2; positive means group 1 tends larger"}})
        result["interpretation"] = _interpret(result, labels)
        return result
    # k > 2
    vt = variance_test(groups, alpha)
    result["assumptions"]["variance"] = vt
    equal_var = vt.get("equal_variance_at_alpha")
    if method in ("welch_anova", "anova", "kruskal"):
        if method == "anova":
            use_anova = True; use_welch = False; use_kw = False
        elif method == "welch_anova":
            use_anova = False; use_welch = True; use_kw = False
        else:
            use_anova = False; use_welch = False; use_kw = True
    else:
        if normal_ok and equal_var:
            use_anova, use_welch, use_kw = True, False, False
        elif normal_ok and not equal_var:
            use_anova, use_welch, use_kw = False, True, False
        else:
            use_anova, use_welch, use_kw = False, False, True
    all_vals = np.concatenate(groups)
    grand = float(all_vals.mean())
    ss_between = float(sum(len(g) * (g.mean() - grand) ** 2 for g in groups))
    ss_within = float(sum(((g - g.mean()) ** 2).sum() for g in groups))
    ss_total = ss_between + ss_within
    n_total = int(len(all_vals))
    if use_anova:
        try:
            st, p = stats.f_oneway(*groups)
            meth = "one_way_anova"
            df1, df2 = k - 1, n_total - k
            stat, df = float(st), (df1, df2)
            if not (math.isfinite(stat) and math.isfinite(float(p))):
                stat, p = 0.0, 1.0
                result["warnings"].append("one-way ANOVA returned non-finite result (degenerate variance)")
        except Exception as exc:
            stat, df, p = 0.0, (k - 1, n_total - k), 1.0
            meth = "one_way_anova"
            result["warnings"].append(f"one-way ANOVA degenerate: {exc}")
    elif use_welch:
        wa = _welch_anova(groups)
        meth = "welch_anova"
        if wa and wa.get("p_value") is not None and math.isfinite(wa["p_value"]):
            stat, df, p = wa["statistic"], (wa["df1"], wa["df2"]), wa["p_value"]
        else:
            try:
                st, p = stats.kruskal(*groups)
                meth, stat, df = "kruskal_wallis", float(st), (k - 1, None)
            except Exception as exc:
                meth, stat, df, p = "kruskal_wallis", 0.0, (k - 1, None), 1.0
                result["warnings"].append(f"Kruskal-Wallis degenerate: {exc}")
            result["warnings"].append("Welch ANOVA unavailable (zero variance group); used Kruskal-Wallis")
    else:
        try:
            st, p = stats.kruskal(*groups)
            meth, stat, df = "kruskal_wallis", float(st), (k - 1, None)
        except Exception as exc:
            meth, stat, df, p = "kruskal_wallis", 0.0, (k - 1, None), 1.0
            result["warnings"].append(f"Kruskal-Wallis degenerate (identical values): {exc}")
    ms_within = ss_within / (n_total - k) if n_total > k else None
    eta2 = ss_between / ss_total if ss_total > 0 else None
    omega2 = (ss_between - (k - 1) * ms_within) / (ss_total + ms_within) if (ms_within and ss_total + ms_within > 0) else None
    eps2 = (float(stat) - k + 1) / (n_total - k) if (meth == "kruskal_wallis" and n_total > k) else None
    result.update({
        "method": meth, "statistic": float(stat), "df": df if isinstance(df, tuple) else [df],
        "df1": df[0] if isinstance(df, tuple) else None, "df2": df[1] if isinstance(df, tuple) else None,
        "p_value": float(p), "reject_null": bool(p < alpha),
        "effect_size": {"eta_squared": eta2, "omega_squared": omega2,
                        "epsilon_squared": eps2 if meth == "kruskal_wallis" else None,
                        "interpretation": "eta2/omega2 are descriptive (variance explained); not causal."},
        "ss_between": ss_between, "ss_within": ss_within, "ss_total": ss_total,
    })
    if eta2 is not None and n_total <= 5000:
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        boots = []
        bns = np.array([len(g) for g in groups])
        for _ in range(200):
            bs = [rng.choice(g, size=len(g), replace=True) for g in groups]
            bmean = np.array([b.mean() for b in bs])
            bg = float((bns * bmean).sum() / bns.sum())
            bssb = float((bns * (bmean - bg) ** 2).sum())
            bssw = float(sum(((b - bmean[i]) ** 2).sum() for i, b in enumerate(bs)))
            if bssb + bssw > 0:
                boots.append(bssb / (bssb + bssw))
        if boots:
            result["effect_size"]["ci95_eta_squared"] = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
            result["effect_size"]["ci_method"] = "percentile bootstrap (independent resampling within groups, 200 reps, seed 20261224)"
    # pairwise post-hoc if significant (or always for k<=5? report if significant else note)
    pairwise = []
    if p < alpha and k <= 8:
        for i in range(k):
            for j in range(i + 1, k):
                pr = compare_groups(pd.DataFrame({"v": np.concatenate([groups[i], groups[j]]),
                                                  "g": [labels[i]] * len(groups[i]) + [labels[j]] * len(groups[j])}),
                                    "v", "g", alpha=alpha, method="auto")
                if pr.get("status") == "ok":
                    pairwise.append({"pair": [labels[i], labels[j]], "method": pr.get("method"),
                                     "statistic": pr.get("statistic"), "p_value": pr.get("p_value"),
                                     "reject_null_unadjusted": pr.get("reject_null"),
                                     "effect_size": pr.get("effect_size"),
                                     "mean_difference": pr.get("mean_difference"),
                                     "ci95_mean_difference": pr.get("ci95_mean_difference")})
        if pairwise:
            adj = multiple_adjust([x["p_value"] for x in pairwise], "holm")
            for x, q in zip(pairwise, adj):
                x["p_adj_holm"] = q
                x["reject_null_holm"] = bool(q is not None and q < alpha)
            result["pairwise"] = pairwise
            result["pairwise_correction"] = "Holm-Bonferroni within the family of pairwise comparisons"
    result["interpretation"] = _interpret(result, labels)
    return result


def _fmt(v, digits=4):
    if v is None:
        return "NA"
    try:
        return f"{float(v):.{digits}g}"
    except (TypeError, ValueError):
        return str(v)


def _interpret(res, labels):
    m = res.get("method", "")
    p = res.get("p_value")
    alpha = res.get("alpha", 0.05)
    es = res.get("effect_size", {}) or {}
    sig = "拒绝原假设（α={}）".format(alpha) if (p is not None and p < alpha) else "未拒绝原假设（α={}）".format(alpha)
    if m in ("welch_t", "student_t"):
        txt = (f"{m} 检验：统计量={_fmt(res.get('statistic'))}，df={_fmt(res.get('df'))}，p={_fmt(p)}；"
               f"{labels[0]} 均值={_fmt(res['group_summaries'][labels[0]]['mean'])}，"
               f"{labels[1]} 均值={_fmt(res['group_summaries'][labels[1]]['mean'])}；"
               f"均值差（{labels[0]}-{labels[1]}）={_fmt(res.get('mean_difference'))}，"
               f"95% CI={_fmt_ci(res.get('ci95_mean_difference'))}；"
               f"Cohen d={_fmt(es.get('cohen_d'))}，Hedges g={_fmt(es.get('hedges_g'))}，"
               f"95% CI(g)={_fmt_ci(es.get('ci95_hedges_g'))}；{sig}。")
    elif m == "mann_whitney_u":
        txt = (f"Mann-Whitney U 检验：U={_fmt(res.get('statistic'))}，p={_fmt(p)}；"
               f"{labels[0]} 中位数={_fmt(res['group_summaries'][labels[0]]['median'])}，"
               f"{labels[1]} 中位数={_fmt(res['group_summaries'][labels[1]]['median'])}；"
               f"秩二列相关(rank-biserial)={_fmt(es.get('rank_biserial'))}；{sig}。")
    elif m in ("paired_t", "wilcoxon_signed_rank"):
        txt = (f"配对 {m}：统计量={_fmt(res.get('statistic'))}，p={_fmt(p)}；均值差={_fmt(res.get('mean_difference'))}，"
               f"95% CI={_fmt_ci(res.get('ci95_mean_difference'))}；Cohen dz={_fmt(es.get('cohen_dz'))}；{sig}。")
    elif m in ("one_way_anova", "welch_anova"):
        txt = (f"{m}：F({_fmt(res.get('df1'))}, {_fmt(res.get('df2'))})={_fmt(res.get('statistic'))}，p={_fmt(p)}；"
               f"eta²={_fmt(es.get('eta_squared'))}，omega²={_fmt(es.get('omega_squared'))}；{sig}。")
    elif m == "kruskal_wallis":
        txt = (f"Kruskal-Wallis：H={_fmt(res.get('statistic'))}，df={_fmt(res.get('df1'))}，p={_fmt(p)}；"
               f"epsilon²={_fmt(es.get('epsilon_squared'))}；{sig}。")
    else:
        txt = f"{m}：p={_fmt(p)}；{sig}。"
    txt += " 统计显著不等同于实际重要性；结论受设计、独立性与样本量约束。"
    if res.get("pairwise"):
        txt += " 已对组间两两比较做 Holm 校正（详见 pairwise）。"
    if not res.get("assumptions", {}).get("normality_ok_for_parametric", True) and m in ("welch_t", "student_t"):
        txt += " 注意：正态性假设检查提示偏离，且样本量未满 30，已用参数检验时需谨慎。"
    return txt


def _fmt_ci(ci):
    if not ci or ci[0] is None:
        return "NA"
    return f"[{_fmt(ci[0])}, {_fmt(ci[1])}]"


def correlations(df, cols, alpha=0.05):
    out = {"method": "pearson and spearman (pairwise complete observations)", "alpha": alpha, "pairs": [],
           "matrix_pearson": {}, "matrix_spearman": {}, "warnings": []}
    numeric = {}
    for c in cols:
        s = pd.to_numeric(df[c], errors="coerce")
        if s.notna().sum() >= 3:
            numeric[c] = s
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
            xv, yv = d["x"].to_numpy(), d["y"].to_numpy()
            if len(np.unique(xv)) < 2 or len(np.unique(yv)) < 2:
                out["warnings"].append(f"{x} vs {y}: constant values in complete pairs (n={n}), skipped")
                continue
            entry = {"x": x, "y": y, "n": int(n), "alpha": alpha}
            for mn, fn in (("pearson", stats.pearsonr), ("spearman", stats.spearmanr)):
                try:
                    r, p = fn(xv, yv)
                    r, p = float(r), float(p)
                    if not (math.isfinite(r) and math.isfinite(p)):
                        raise ValueError("non-finite correlation")
                    if abs(r) >= 1 - 1e-12:
                        ci = [r, r]
                        ci_note = "r at boundary, CI collapses"
                    elif n > 3:
                        z = math.atanh(r)
                        se = 1 / math.sqrt(n - 3)
                        zc = stats.norm.ppf(1 - alpha / 2)
                        ci = [float(math.tanh(z - zc * se)), float(math.tanh(z + zc * se))]
                        ci_note = "Fisher z approximation" + (" (for Spearman rho, approximate)" if mn == "spearman" else "")
                    else:
                        ci = [None, None]
                        ci_note = "n too small"
                    entry[mn] = {"r": r, "p_value": p, "ci95": ci, "ci_method": ci_note}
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
            adj = multiple_adjust(ps, "bh")
            it = iter(adj)
            for e in out["pairs"]:
                if e.get(mn, {}).get("p_value") is not None:
                    e[mn]["q_value_bh"] = next(it)
                    e[mn]["significant_bh_0_05"] = bool(e[mn]["q_value_bh"] is not None and e[mn]["q_value_bh"] < 0.05)
        out["multiple_testing"] = "Benjamini-Hochberg FDR within all pairs of this table, per method"
    out["matrix_pearson"] = mat_p
    out["matrix_spearman"] = mat_s
    return out


def categorical_association(df, col_a, col_b, alpha=0.05):
    d = df[[col_a, col_b]].copy()
    for col in (col_a, col_b):
        d[col] = d[col].map(lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x).strip())
    d = d.dropna()
    if len(d) < 5:
        return {"status": "insufficient_data", "n": int(len(d))}
    tab = pd.crosstab(d[col_a], d[col_b])
    if tab.shape[0] < 2 or tab.shape[1] < 2:
        return {"status": "single_level", "n": int(len(d)), "shape": list(tab.shape)}
    try:
        chi2, p, dof, exp = stats.chi2_contingency(tab)
        n = int(tab.to_numpy().sum())
        min_exp = float(exp.min())
        cramers_v = math.sqrt(chi2 / (n * (min(tab.shape) - 1))) if n > 0 else None
        res = {"status": "ok", "n": n, "table_shape": list(tab.shape),
               "chi2": float(chi2), "dof": int(dof), "p_value": float(p), "min_expected": min_exp,
               "cramers_v": cramers_v, "alpha": alpha, "reject_null": bool(p < alpha),
               "assumptions": {"all_expected_ge_5": bool(min_exp >= 5),
                               "note": "chi-square approximation is questionable when expected counts < 5"},
               "method": "chi-square test of independence"}
        if tab.shape == (2, 2) and min_exp < 5:
            try:
                orr, pf = stats.fisher_exact(tab.to_numpy())
                res["fisher_exact"] = {"odds_ratio": float(orr), "p_value": float(pf), "sides": "two-sided"}
                res["method"] = "chi-square (Fisher exact reported for 2x2 with expected<5)"
            except Exception:
                pass
        res["interpretation"] = (f"{col_a} 与 {col_b} 的列联表检验：chi2={res['chi2']:.4g}, df={res['dof']}, p={res['p_value']:.4g}, "
                                 f"Cramer's V={_fmt(cramers_v)}；" + ("在 α 下拒绝独立假设。" if p < alpha else "未拒绝独立假设（不能证明独立）。")
                                 + " 关联不等于因果；需检查期望频数与分层/混杂。")
        return res
    except Exception as exc:
        return {"status": "error", "error": str(exc), "n": int(len(d))}


def ols_fit(df, y_col, x_cols, alpha=0.05):
    d = df[[y_col] + list(x_cols)].apply(pd.to_numeric, errors="coerce").dropna()
    n = len(d)
    if n < len(x_cols) + 2:
        return {"status": "insufficient_data", "n": int(n), "required": len(x_cols) + 2}
    y = d[y_col].to_numpy(dtype=float)
    X = np.column_stack([np.ones(n)] + [d[c].to_numpy(dtype=float) for c in x_cols])
    names = ["intercept"] + list(x_cols)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    fitted = X @ beta
    resid = y - fitted
    dof = n - X.shape[1]
    sse = float((resid ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - sse / sst if sst > 0 else None
    adj_r2 = 1 - (1 - r2) * (n - 1) / dof if r2 is not None and dof > 0 else None
    try:
        cov = (sse / dof) * np.linalg.inv(X.T @ X)
        se = np.sqrt(np.diag(cov))
        tvals = beta / se
        pvals = 2 * stats.t.sf(np.abs(tvals), dof)
    except Exception:
        se = tvals = pvals = None
    fstat = ((sst - sse) / (X.shape[1] - 1)) / (sse / dof) if dof > 0 and sse > 0 and len(x_cols) > 0 else None
    fp = float(stats.f.sf(fstat, X.shape[1] - 1, dof)) if fstat is not None else None
    coefs = []
    for i, nm in enumerate(names):
        coefs.append({"term": nm, "estimate": float(beta[i]),
                      "se": float(se[i]) if se is not None else None,
                      "t": float(tvals[i]) if tvals is not None else None,
                      "p_value": float(pvals[i]) if pvals is not None else None,
                      "ci95": [float(beta[i] - stats.t.ppf(1 - alpha / 2, dof) * se[i]),
                               float(beta[i] + stats.t.ppf(1 - alpha / 2, dof) * se[i])] if se is not None else [None, None]})
    sh = normality_test(resid, alpha) if n <= 5000 else {"test": None, "note": "n>5000"}
    return {"status": "ok", "model": "ordinary_least_squares", "y": y_col, "x": list(x_cols), "n": int(n), "dof_residual": int(dof),
            "r_squared": r2, "adj_r_squared": adj_r2, "f_statistic": fstat, "f_p_value": fp,
            "residual_sd": math.sqrt(sse / dof), "coefficients": coefs,
            "assumptions": {"residual_normality": sh, "note": "OLS assumes linearity, independent errors, homoscedasticity; check residuals."},
            "interpretation": (f"OLS：n={n}, R²={_fmt(r2)}, adj R²={_fmt(adj_r2)}, F={_fmt(fstat)}, p={_fmt(fp)}。"
                               "系数为在其余变量保持不变时的平均差；相关/回归不等于因果。")}


def ols_predict_delta(df, y_col, x_cols, baseline=None, intervention=None, alpha=0.05):
    """Predicted mean-response change for a hypothetical change in one predictor.

    intervention: {"variable": col, "change_type": "percent"|"delta"|"absolute", "value": number}
    - percent: value=10 means +10% of the baseline value
    - delta: absolute additive change
    - absolute: set the predictor to the given value
    baseline: optional dict of predictor values; defaults to sample means.
    Returns an association-based prediction with CI for the mean response change.
    """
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
    warns = []
    if change_type == "percent":
        if abs(x0[idx]) <= EPS:
            warns.append(f"baseline value of {var} is 0; percent change yields counterfactual=0")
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
    if dof <= 0:
        return {"status": "insufficient_data", "n": int(n), "reason": "zero residual degrees of freedom"}
    sse = float((resid ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - sse / sst if sst > 0 else None
    try:
        xtx_inv = np.linalg.inv(X.T @ X)
    except np.linalg.LinAlgError:
        xtx_inv = np.linalg.pinv(X.T @ X)
        warns.append("collinear design matrix; covariance estimated via Moore-Penrose pseudoinverse")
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
        "warnings": warns,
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


def questions_to_requests(questions, columns):
    """Turn plain-language questions into candidate structured requests (best effort)."""
    cols = [str(c) for c in columns]
    reqs = []
    if not isinstance(questions, (list, tuple)):
        if isinstance(questions, str):
            questions = [questions]
        else:
            questions = []
    for q in questions:
        if isinstance(q, dict):
            reqs.append({"question": q.get("question") or q.get("text") or str(q), "spec": q})
            continue
        text = str(q)
        mentioned = [c for c in cols if c and c in text]
        # longest names first to avoid substring duplicates
        mentioned = sorted(set(mentioned), key=len, reverse=True)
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
