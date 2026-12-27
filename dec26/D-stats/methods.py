"""Two-sided estimates. Direction is always second level minus first."""
from itertools import combinations
import math

import numpy as np
from scipy import stats as st
from scipy.special import gammaln

from tables import Stop


def summarize(x):
    n = len(x)
    if n == 0:
        return {"n":0}
    a = np.asarray(x, dtype=float)
    q1, med, q3 = np.quantile(a, [.25, .5, .75], method="linear")
    iqr = q3-q1
    sd = float(a.std(ddof=1)) if n > 1 else None
    data = {"n":n, "sum":math.fsum(a), "mean":float(a.mean()), "sd":sd,
            "se":sd/math.sqrt(n) if n > 1 else None,
            "min":float(a.min()), "q1":q1, "median":med, "q3":q3, "max":float(a.max()),
            "iqr":iqr, "mad_unscaled":float(np.median(np.abs(a-med)))}
    if n >= 3 and sd > 0:
        data["skew_adjusted"] = float(st.skew(a, bias=False))
    if n >= 4:
        lo, hi = q1-1.5*iqr, q3+1.5*iqr
        data.update(fences=[lo,hi], flagged=int(np.count_nonzero((a < lo) | (a > hi))))
    return data


def normality(y):
    if not 3 <= len(y) <= 5000 or np.ptp(y) == 0:
        return {"skipped":"Shapiro needs 3..5000 nonconstant observations here."}
    w, p = st.shapiro(y)
    return {"W":float(w), "p":float(p)}


def diagnose(series, design):
    if not series or any(not len(r) for r in series.values()):
        return {}
    groups = list(series.values())
    if design == "paired":
        return {"shapiro_differences":normality(np.subtract(groups[1],groups[0])),
                "spread":"Paired analysis concerns differences, not equal marginal variances."}
    d = {"shapiro":{k:normality(v) for k,v in series.items()}}
    if design == "independent":
        d["brown_forsythe"] = {"skipped":"Insufficient within-group absolute-deviation variation."}
        if min(map(len,groups)) >= 2 and any(np.ptp(np.abs(np.subtract(g, np.median(g)))) > 0 for g in groups):
            f, p = st.levene(*groups, center="median")
            d["brown_forsythe"] = {"F":float(f), "df":[len(groups)-1,sum(map(len,groups))-len(groups)],
                                    "p":float(p)}
    return d


def sign_test(d, alpha):
    n = len(d)
    plus, minus = int(np.sum(d>0)), int(np.sum(d<0))
    p = min(1., 2.*st.binom.sf(max(plus,minus)-1,n,.5))
    k = int(st.binom.ppf(alpha/2,n,.5))
    while k < n and 2*st.binom.cdf(k,n,.5) <= alpha:
        k += 1
    while k > 0 and 2*st.binom.cdf(k-1,n,.5) > alpha:
        k -= 1
    if k < 1:
        raise Stop("Too few pairs for a finite distribution-free median interval at this level. Show differences.")
    z = np.sort(d)
    return {"effect":"median of paired differences", "estimate":float(np.median(d)),
            "ci":[z[k-1],z[-k]], "ci_method":"binomial order statistics", "ranks":[k,n-k+1],
            "coverage_lower_bound":1.-2*st.binom.cdf(k-1,n,.5),
            "test":"sign, zeros kept in n", "statistic":max(plus,minus), "p":p,
            "positive":plus, "negative":minus, "zero":n-plus-minus, "n":n, "null":0}


def t_difference(a, b, method, alpha):
    paired = method == "paired_t"
    n, m = len(a), len(b)
    if paired:
        d = b-a
        scale = d.std(ddof=1)
        delta, df, se = d.mean(), n-1, scale/math.sqrt(n)
        standardized = {"dz":delta/scale}
    else:
        va, vb = a.var(ddof=1), b.var(ddof=1)
        pooled = math.sqrt(((n-1)*va+(m-1)*vb)/(n+m-2))
        delta = b.mean()-a.mean()
        total_df = n+m-2
        if method == "welch":
            sa, sb = va/n, vb/m
            se = math.sqrt(sa+sb)
            df = (sa+sb)**2/(sa**2/(n-1)+sb**2/(m-1))
        else:
            df, se = total_df, pooled*math.sqrt(1/n+1/m)
        j = math.exp(gammaln(total_df/2)-.5*math.log(total_df/2)-gammaln((total_df-1)/2))
        standardized = {"d_pooled":delta/pooled, "g_pooled":j*delta/pooled, "J":j}
    t = delta/se
    half = st.t.ppf(1-alpha/2,df)*se
    return {"effect":"mean paired difference" if paired else "difference of means", "estimate":delta,
            "n":n if paired else [n,m], "se":se, "ci":[delta-half,delta+half], "ci_method":"t on raw scale",
            "test":method, "statistic":t, "df":df, "p":2*st.t.sf(abs(t),df), "null":0,
            "standardized_descriptive":standardized}


def influence(d):
    summary = summarize(d)
    out = {"mean":summary["mean"], "median":summary["median"]}
    if len(d) >= 2:
        leave = (summary["sum"]-np.asarray(d))/(len(d)-1)
        out["leave_one_mean_range"] = [float(leave.min()),float(leave.max())]
    if summary.get("flagged"):
        lo,hi = summary["fences"]
        out["flag_indices_1based"] = [i for i,v in enumerate(d,1) if not lo <= v <= hi]
        kept = [v for v in d if lo <= v <= hi]
        if kept:
            out["only_as_sensitivity"] = summarize(kept)
    return out


def rank_difference(a, b, alpha):
    n, m = len(a), len(b)
    pool = np.r_[a,b]
    tied = len(np.unique(pool)) < n+m
    u = float(st.rankdata(pool)[n:].sum() - m*(m+1)/2)
    if min(n,m) <= 8 and not tied and max(n,m) <= 100:
        p = st.mannwhitneyu(b,a,alternative="two-sided",method="exact").pvalue
        calc = "exact, no ties"
    elif min(n,m) < 10 and math.comb(n+m,m) <= 100000:
        ranks = st.rankdata(pool)
        seen = total = 0
        dist = abs(u - n*m/2)
        for ix in combinations(range(n+m),m):
            z = sum(ranks[i] for i in ix)-m*(m+1)/2
            seen += int(abs(z-n*m/2) >= dist)
            total += 1
        p, calc = seen/total, "exact label permutation, absolute deviation"
    elif min(n,m) >= 10:
        p = st.mannwhitneyu(b,a,alternative="two-sided",method="asymptotic",use_continuity=True).pvalue
        calc = "normal approximation, tie and continuity correction"
    else:
        raise Stop("Small unbalanced rank comparison exceeds exact enumeration limit. Use a justified permutation plan.")
    prob = u/(n*m)
    radius = math.sqrt(.5*math.log(2/alpha)*(1/n+1/m))
    return {"effect":"probability of superiority (second over first, half ties)", "estimate":prob,
            "rank_biserial":2*prob-1, "ci":[max(0.,prob-radius),min(1.,prob+radius)],
            "ci_method":"bounded differences, conservative", "test":"Mann-Whitney U", "p_method":calc,
            "statistic":u, "n":[n,m], "p":p, "null":"identical distributions"}


def omnibus(groups, method, alpha):
    arrays = list(groups.values())
    k = len(arrays)
    n = np.array([len(a) for a in arrays],dtype=float)
    mu = np.array([a.mean() for a in arrays])
    v = np.array([a.var(ddof=1) for a in arrays])
    total = int(n.sum())
    obj = {"test":method, "n":total, "k":k, "null":"all means equal"}
    if method == "kruskal":
        if min(n) < 5:
            raise Stop("Small strata for chi-square approximation of H. Use an explicit permutation design.")
        h, p = st.kruskal(*arrays)
        return dict(obj, statistic=float(h), df=k-1, p=float(p), null="identical distributions",
                    effect="rank eta squared (H-k+1)/(N-k), untruncated", estimate=(h-k+1)/(total-k),
                    uncertainty="Point effect only. No omnibus interval. Review group spread and planned contrasts.")
    ssb = float(np.sum(n*(mu-np.average(mu,weights=n))**2))
    ssw = float(np.sum((n-1)*v))
    if method == "anova":
        df = total-k
        f = (ssb/(k-1))/(ssw/df)
        obj["sums_of_squares"] = {"between":ssb, "within":ssw}
    else:
        w = n/v
        b = float(np.sum((1-w/w.sum())**2/(n-1)))
        f = np.sum(w*(mu-np.average(mu,weights=w))**2)/(k-1)/(1+2*(k-2)*b/(k*k-1))
        df = (k*k-1)/(3*b)
    obj.update(statistic=f, df=[k-1,df], p=st.f.sf(f,k-1,df), estimate=ssb/(ssb+ssw),
               effect="ordinary descriptive eta squared, SS_between/SS_total",
               uncertainty="No interval for eta squared. Separate marginal t intervals for each mean.")
    obj["means"] = {}
    for label, size, center, var in zip(groups,n,mu,v):
        half = math.sqrt(var/size)*st.t.ppf(1-alpha/2,size-1)
        obj["means"][label] = {"estimate":center, "ci":[center-half,center+half], "level":1-alpha}
    return obj


def holm(pvalues):
    ordered = sorted(range(len(pvalues)), key=pvalues.__getitem__)
    adjusted = [0.]*len(ordered)
    maximum = 0.
    for pos, idx in enumerate(ordered):
        maximum = max(maximum, pvalues[idx]*(len(ordered)-pos))
        adjusted[idx] = min(1., maximum)
    return adjusted


def family(groups, method, alpha):
    pairs = list(combinations(groups,2))
    res = []
    for first, second in pairs:
        a,b = groups[first],groups[second]
        part = alpha/len(pairs)
        r = rank_difference(a,b,part) if method == "kruskal" else t_difference(a,b,"welch",part)
        r.update(first=first, second=second, marginal_level=1-part)
        res.append(r)
    for r,p in zip(res,holm([r["p"] for r in res])):
        r.update(p_holm=p, reject_holm=bool(p <= alpha))
    return {"scope":"all unordered level pairs", "m":len(pairs), "p_adjust":"Holm",
            "intervals":"Bonferroni, family coverage at least nominal under interval assumptions",
            "comparisons":res}


def correlate(a, b, method, alpha):
    n = len(a)
    if method == "pearson":
        if n < 5:
            raise Stop("Too few units for the Fisher interval workflow.")
        r,p = st.pearsonr(a,b)
        if abs(r) >= 1-1e-14:
            raise Stop("Numerically perfect correlation. Audit derived columns and report the scatter.")
        margin = st.norm.ppf(1-alpha/2)/math.sqrt(n-3)
        lo,hi = np.tanh(np.arctanh(r) + np.array([-margin,margin]))
        return {"effect":"Pearson r", "estimate":r, "ci":[lo,hi], "ci_method":"Fisher z approximation",
                "test":"Pearson zero correlation", "statistic":r*math.sqrt((n-2)/(1-r*r)),
                "df":n-2, "n":n, "p":p, "null":0}
    if not 10 <= n <= 5000:
        raise Stop("Spearman resampling here supports 10..5000 independent complete units.")
    seed = 2026
    rng = np.random.default_rng(seed)
    rx, ry = (st.rankdata(t)-(n+1)/2 for t in [a,b])
    den = math.sqrt(float((rx@rx)*(ry@ry)))
    dot = rx@ry
    count, reps, boots = 0, 4999, 1999
    for _ in range(reps):
        count += int(abs(rx @ rng.permutation(ry)) >= abs(dot))
    p = (1+count)/(1+reps)
    sampled = []
    for start in range(0,boots,32):
        idx = rng.integers(0,n,(min(32,boots-start),n))
        ra,rb = (st.rankdata(t[idx],axis=1)-(n+1)/2 for t in [a,b])
        norms = np.sqrt(np.sum(ra*ra,axis=1)*np.sum(rb*rb,axis=1))
        if np.any(norms==0):
            raise Stop("Constant bootstrap resample. Rank interval unreliable with these ties. Show the scatter.")
        sampled.extend(np.sum(ra*rb,axis=1)/norms)
    if np.ptp(sampled) < 1e-12:
        raise Stop("Degenerate rank interval. Audit deterministic associations.")
    return {"effect":"Spearman rho", "estimate":dot/den,
            "ci":list(np.quantile(sampled,[alpha/2,1-alpha/2])),
            "ci_method":"paired percentile bootstrap, approximate", "test":"permutation of ranks",
            "null":"independence", "statistic":dot/den, "n":n, "p":p, "seed":seed,
            "permutations":reps, "bootstrap_draws":boots, "mc_se_approx":math.sqrt(p*(1-p)/(reps+1))}


def infer(plan, series, diagnostics, notes):
    method = plan["method"]
    alpha = plan.get("alpha",.05)
    groups = {k:np.asarray(x,dtype=float) for k,x in series.items()}
    arrays = list(groups.values())
    paired = plan["design"] == "paired"
    samples = [arrays[1]-arrays[0]] if paired else arrays
    if min(map(len,samples)) < 3:
        raise Stop("At least three units per analyzed sample required here. Report individual values.")
    if any(np.ptp(g)==0 for g in samples):
        raise Stop("No variation in a group, variable or paired differences. Check resolution and design.")
    if plan.get("practical_limit") and method not in {"paired_t","sign","welch","student"}:
        raise Stop("practical_limit is supported only for raw-scale two-condition effects.")
    if method in {"paired_t","student","welch","anova","welch_anova","pearson"}:
        tests = [normality(g) for g in samples]
        small = any(len(g)<30 and (test.get("p",1.)<.05 or summarize(g).get("flagged"))
                    for g,test in zip(samples,tests))
        if any(test.get("p",1.)<.05 for test in tests):
            notes.append("Shape diagnostic flagged. Review asymmetry, influence and estimand. CLT is not automatic.")
        if small and not plan.get("assumption_note","").strip():
            raise Stop("Small sample with shape or fence warning. Inspect units. Justify assumptions or stay descriptive.")
        if small:
            notes.append("Small-sample inference conditional on the recorded assumption_note. Inspect influential points.")
    if method in {"anova","student"}:
        p = diagnostics["brown_forsythe"].get("p")
        if p is None or p < .05:
            raise Stop("Pooled-variance assumption unresolved or flagged. Review design before selecting Welch.")
        notes.append("Brown-Forsythe cannot establish equal variances. A separate design rationale is necessary.")
    if method == "sign":
        r = sign_test(samples[0],alpha)
    elif method in {"welch","student","paired_t"}:
        r = t_difference(*arrays,method,alpha)
    elif method == "mann_whitney":
        r = rank_difference(*arrays,alpha)
    elif method in {"pearson","spearman"}:
        r = correlate(*arrays,method,alpha)
        notes.append("Inspect the scatter, range restrictions and confounders. Marginal tests cannot validate joint shape.")
    else:
        r = omnibus(groups,method,alpha)
        if plan.get("pairwise"):
            r["family"] = family(groups,method,alpha)
    if method in {"mann_whitney","kruskal"}:
        notes.append("Rank tests compare distributions under exchangeability. Shape differences can matter without a median shift.")
    if method in {"welch","student","paired_t","sign"}:
        r["unit"] = plan["fields"][plan["value"]]["unit"]
    else:
        r["unit"] = "1"
    r.update(alpha=alpha, reject=bool(r["p"] <= alpha), direction="two-sided" if
             method not in {"anova","welch_anova","kruskal"} else "upper tail")
    if "ci" in r:
        r["nominal_level"] = 1-alpha
    if "practical_limit" in plan:
        lim = plan["practical_limit"]
        lo,hi = r["ci"]
        r["practical"] = {"limit":lim, "interval_position":
                          "above" if lo>lim else "below" if hi < -lim else
                          "inside" if lo > -lim and hi < lim else "unresolved"}
    return r
