"""Offline statistical power, sample size, and MDE calculator using Python stdlib only."""

from __future__ import annotations

import math
import sys
from typing import Any, Dict, Optional

sys.dont_write_bytecode = True


def _validate_prob(p: float, name: str) -> None:
    if not math.isfinite(p) or not (0.0 < p < 1.0):
        raise ValueError(f"{name} must be finite and strictly in (0, 1), got {p!r}")


def normal_cdf(x: float) -> float:
    """Standard normal cumulative distribution function."""
    if not math.isfinite(x):
        raise ValueError(f"x must be finite, got {x!r}")
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def normal_ppf(p: float) -> float:
    """Inverse standard normal CDF (Acklam approximation + 2 Newton steps)."""
    _validate_prob(p, "p")
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    ]
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
            * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    # Two Newton-Raphson polishing steps
    inv_sqrt_2pi = 1.0 / math.sqrt(2.0 * math.pi)
    for _ in range(2):
        err = normal_cdf(x) - p
        pdf = inv_sqrt_2pi * math.exp(-0.5 * x * x)
        if pdf > 0.0:
            x -= err / pdf
    return x


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for incomplete beta function (Numerical Recipes Lentz)."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if a <= 0.0 or b <= 0.0:
        raise ValueError(f"a and b must be > 0, got a={a}, b={b}")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_cdf(t_val: float, df: float) -> float:
    """Student's t CDF."""
    if df <= 0.0 or not math.isfinite(df):
        raise ValueError(f"df must be positive and finite, got {df!r}")
    if not math.isfinite(t_val):
        raise ValueError(f"t_val must be finite, got {t_val!r}")
    if t_val == 0.0:
        return 0.5
    x = df / (df + t_val * t_val)
    ib = betainc(0.5 * df, 0.5, x)
    if t_val > 0.0:
        return 1.0 - 0.5 * ib
    return 0.5 * ib


def student_t_ppf(p: float, df: float) -> float:
    """Inverse Student's t CDF via bisection."""
    _validate_prob(p, "p")
    if df <= 0.0 or not math.isfinite(df):
        raise ValueError(f"df must be positive and finite, got {df!r}")
    if p == 0.5:
        return 0.0
    sign = 1.0 if p > 0.5 else -1.0
    target = p if p > 0.5 else 1.0 - p
    lo = 0.0
    hi = max(10.0, abs(normal_ppf(target)) * 2.0 + 5.0)
    while student_t_cdf(hi, df) < target:
        hi *= 2.0
        if hi > 1e8:
            break
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if student_t_cdf(mid, df) < target:
            lo = mid
        else:
            hi = mid
    return sign * 0.5 * (lo + hi)


def noncentral_t_cdf_approx(t_val: float, df: float, ncp: float) -> float:
    """Accurate normal-type approximation (Johnson & Welch / Hogben) for noncentral t CDF.

    P(T_{df, ncp} <= t_val) ~= Phi((t*(1 - 1/(4*df)) - ncp) / sqrt(1 + t^2/(2*df)))
    For df >= 2, matches exact noncentral t typically within 1e-3 for power estimation.
    """
    if df < 1.0:
        raise ValueError(f"df must be >= 1, got {df!r}")
    denom = math.sqrt(1.0 + (t_val * t_val) / (2.0 * df))
    z = (t_val * (1.0 - 1.0 / (4.0 * df)) - ncp) / denom
    return normal_cdf(z)


def noncentral_f_power_approx(df1: float, df2: float, lam: float, alpha: float) -> float:
    """Patnaik two-moment central-F approximation for one-way ANOVA power."""
    if df1 <= 0.0 or df2 <= 0.0 or lam < 0.0:
        raise ValueError(f"Invalid ANOVA parameters df1={df1}, df2={df2}, lam={lam}")
    _validate_prob(alpha, "alpha")
    # Critical F from central F(df1, df2): F = ((1 - x)/x) * (df2/df1) where I_x(df2/2, df1/2) = alpha
    lo, hi = 1e-12, 1.0 - 1e-12
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if betainc(0.5 * df2, 0.5 * df1, mid) < alpha:
            lo = mid
        else:
            hi = mid
    x_crit = 0.5 * (lo + hi)
    f_crit = ((1.0 - x_crit) / x_crit) * (df2 / df1)
    # Patnaik approximation: F' ~ c * F(nu1, df2)
    c = 1.0 + lam / df1
    nu1 = ((df1 + lam) ** 2) / (df1 + 2.0 * lam)
    f_scaled = f_crit / c
    x_val = df2 / (df2 + nu1 * f_scaled)
    # Power = P(F' > f_crit) = I_{x_val}(df2/2, nu1/2)
    return max(0.0, min(1.0, betainc(0.5 * df2, 0.5 * nu1, x_val)))


def compute_power(
    design_type: str,
    n_per_group: int,
    effect_size: float,
    alpha: float = 0.05,
    n_groups: int = 2,
    two_sided: bool = True,
    p_baseline: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute achieved statistical power, degrees of freedom, and MDE (at 80% power)."""
    _validate_prob(alpha, "alpha")
    if not isinstance(n_per_group, int) or n_per_group < 2:
        raise ValueError(f"n_per_group must be integer >= 2, got {n_per_group!r}")
    if not math.isfinite(effect_size) or effect_size <= 0.0:
        raise ValueError(f"effect_size must be positive finite number, got {effect_size!r}")

    dt = design_type.strip().lower()
    if dt in ("two_sample_t", "two_sample", "independent_t"):
        df = 2 * n_per_group - 2
        t_crit = student_t_ppf(1.0 - (alpha / 2.0 if two_sided else alpha), df)
        ncp = effect_size * math.sqrt(n_per_group / 2.0)
        if two_sided:
            power = (1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)) + noncentral_t_cdf_approx(-t_crit, df, ncp)
        else:
            power = 1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)
        metric_name = "cohens_d"
    elif dt in ("paired_t", "one_sample_t", "paired"):
        df = n_per_group - 1
        t_crit = student_t_ppf(1.0 - (alpha / 2.0 if two_sided else alpha), df)
        ncp = effect_size * math.sqrt(float(n_per_group))
        if two_sided:
            power = (1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)) + noncentral_t_cdf_approx(-t_crit, df, ncp)
        else:
            power = 1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)
        metric_name = "cohens_dz"
    elif dt in ("one_way_anova", "anova", "multi_group"):
        if n_groups < 2:
            raise ValueError(f"n_groups must be >= 2 for ANOVA, got {n_groups}")
        df1 = float(n_groups - 1)
        df2 = float(n_groups * (n_per_group - 1))
        lam = n_groups * n_per_group * (effect_size ** 2)
        power = noncentral_f_power_approx(df1, df2, lam, alpha)
        df = int(df2)
        metric_name = "cohens_f"
    elif dt in ("two_proportion", "proportion"):
        p0 = 0.5 if p_baseline is None else p_baseline
        _validate_prob(p0, "p_baseline")
        p1 = p0 + effect_size
        if not (0.0 < p1 < 1.0):
            raise ValueError(f"p_baseline + effect_size must stay in (0, 1), got {p1!r}")
        pbar = 0.5 * (p0 + p1)
        z_alpha = normal_ppf(1.0 - (alpha / 2.0 if two_sided else alpha))
        se0 = math.sqrt(2.0 * pbar * (1.0 - pbar) / n_per_group)
        se1 = math.sqrt((p0 * (1.0 - p0) + p1 * (1.0 - p1)) / n_per_group)
        z_upper = (z_alpha * se0 - abs(p1 - p0)) / se1
        z_lower = (-z_alpha * se0 - abs(p1 - p0)) / se1
        power = (1.0 - normal_cdf(z_upper)) + (normal_cdf(z_lower) if two_sided else 0.0)
        df = 2 * n_per_group - 2
        metric_name = "delta_p"
    else:
        raise ValueError(
            f"Unsupported design_type {design_type!r}. Use two_sample_t, paired_t, one_way_anova, or two_proportion."
        )

    power = max(0.0, min(1.0, float(power)))
    mde_80 = compute_mde(
        design_type=dt,
        n_per_group=n_per_group,
        target_power=0.80,
        alpha=alpha,
        n_groups=n_groups,
        two_sided=two_sided,
        p_baseline=p_baseline,
    )
    return {
        "design_type": dt,
        "n_per_group": n_per_group,
        "n_groups": n_groups if dt in ("one_way_anova", "anova", "multi_group") else 2,
        "degrees_of_freedom": int(df),
        "alpha": float(alpha),
        "two_sided": bool(two_sided),
        "effect_size_metric": metric_name,
        "effect_size": float(effect_size),
        "achieved_power": float(power),
        "mde_at_80pct_power": float(mde_80),
        "is_power_adequate": bool(power >= 0.80),
    }


def compute_mde(
    design_type: str,
    n_per_group: int,
    target_power: float = 0.80,
    alpha: float = 0.05,
    n_groups: int = 2,
    two_sided: bool = True,
    p_baseline: Optional[float] = None,
) -> float:
    """Compute minimum detectable effect size for given n_per_group and target_power."""
    _validate_prob(target_power, "target_power")
    dt = design_type.strip().lower()
    if dt in ("two_proportion", "proportion"):
        p0 = 0.5 if p_baseline is None else p_baseline
        lo, hi = 1e-4, max(1e-4, 0.999 - p0)
    else:
        lo, hi = 1e-4, 20.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        pwr = _raw_power(dt, n_per_group, mid, alpha, n_groups, two_sided, p_baseline)
        if pwr < target_power:
            lo = mid
        else:
            hi = mid
    return float(0.5 * (lo + hi))


def _raw_power(
    dt: str,
    n_per_group: int,
    effect_size: float,
    alpha: float,
    n_groups: int,
    two_sided: bool,
    p_baseline: Optional[float],
) -> float:
    if dt in ("two_sample_t", "two_sample", "independent_t"):
        df = 2 * n_per_group - 2
        t_crit = student_t_ppf(1.0 - (alpha / 2.0 if two_sided else alpha), df)
        ncp = effect_size * math.sqrt(n_per_group / 2.0)
        if two_sided:
            return (1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)) + noncentral_t_cdf_approx(-t_crit, df, ncp)
        return 1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)
    if dt in ("paired_t", "one_sample_t", "paired"):
        df = n_per_group - 1
        t_crit = student_t_ppf(1.0 - (alpha / 2.0 if two_sided else alpha), df)
        ncp = effect_size * math.sqrt(float(n_per_group))
        if two_sided:
            return (1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)) + noncentral_t_cdf_approx(-t_crit, df, ncp)
        return 1.0 - noncentral_t_cdf_approx(t_crit, df, ncp)
    if dt in ("one_way_anova", "anova", "multi_group"):
        df1 = float(n_groups - 1)
        df2 = float(n_groups * (n_per_group - 1))
        lam = n_groups * n_per_group * (effect_size ** 2)
        return noncentral_f_power_approx(df1, df2, lam, alpha)
    if dt in ("two_proportion", "proportion"):
        p0 = 0.5 if p_baseline is None else p_baseline
        p1 = p0 + effect_size
        pbar = 0.5 * (p0 + p1)
        z_alpha = normal_ppf(1.0 - (alpha / 2.0 if two_sided else alpha))
        se0 = math.sqrt(2.0 * pbar * (1.0 - pbar) / n_per_group)
        se1 = math.sqrt((p0 * (1.0 - p0) + p1 * (1.0 - p1)) / n_per_group)
        z_upper = (z_alpha * se0 - abs(p1 - p0)) / se1
        z_lower = (-z_alpha * se0 - abs(p1 - p0)) / se1
        return (1.0 - normal_cdf(z_upper)) + (normal_cdf(z_lower) if two_sided else 0.0)
    raise ValueError(f"Unsupported design_type {dt!r}")


def required_n_per_group(
    design_type: str,
    effect_size: float,
    target_power: float = 0.80,
    alpha: float = 0.05,
    n_groups: int = 2,
    two_sided: bool = True,
    p_baseline: Optional[float] = None,
    max_n: int = 10000,
) -> Dict[str, Any]:
    """Find smallest integer n_per_group >= 2 achieving target_power."""
    _validate_prob(target_power, "target_power")
    _validate_prob(alpha, "alpha")
    if not math.isfinite(effect_size) or effect_size <= 0.0:
        raise ValueError(f"effect_size must be > 0, got {effect_size!r}")
    dt = design_type.strip().lower()
    for n in range(2, max_n + 1):
        pwr = _raw_power(dt, n, effect_size, alpha, n_groups, two_sided, p_baseline)
        if pwr >= target_power:
            res = compute_power(dt, n, effect_size, alpha, n_groups, two_sided, p_baseline)
            res["target_power"] = float(target_power)
            return res
    raise ValueError(f"Target power {target_power} not reached up to max_n={max_n}")
