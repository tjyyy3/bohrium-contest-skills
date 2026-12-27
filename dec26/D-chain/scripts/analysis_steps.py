"""Descriptive first. Inference is conditional on design information."""
import math
from itertools import combinations
from statistics import correlation, fmean, stdev
from collections import defaultdict
from prepare import describe
from tables import require, write_table


def rank(xs):
    order = sorted(range(len(xs)), key=xs.__getitem__)
    ranks = [0.0]*len(xs)
    i = 0
    while i < len(xs):
        j = i+1
        while j<len(xs) and xs[order[j]]==xs[order[i]]:
            j+=1
        for k in order[i:j]:
            ranks[k]=(i+j+1)/2
        i=j
    return ranks


def holm(items):
    tested = sorted([r for r in items if "p" in r], key=lambda x:x["p"])
    bound = 0
    for j,r in enumerate(tested):
        bound=max(bound, min(1.,(len(items)-j)*r["p"]))
        r.update(p_holm=bound, family_size=len(items))


def contrast(a, b, c, data, paired, stats):
    va,vb = data[a],data[b]
    item = dict(field=c, first=a, second=b, direction="second - first",
                design="paired" if paired else "independent groups",
                available_first=len(va), available_second=len(vb))
    if paired:
        ids = [k for k in va if k in vb]
        x,y = [va[i] for i in ids],[vb[i] for i in ids]
        item.update(pairs=len(ids), unmatched_valid=len(va)+len(vb)-2*len(ids))
    else:
        x,y = list(va.values()),list(vb.values())
    item.update(n_first=len(x), n_second=len(y))
    if not x or not y:
        return dict(item, unavailable="no complete comparison")
    d = [v-u for u,v in zip(x,y)] if paired else []
    diff = fmean(d) if paired else fmean(y)-fmean(x)
    item.update(mean_first=fmean(x), mean_second=fmean(y), difference=diff)
    if not stats:
        return dict(item, inference="descriptive only")
    if min(len(x),len(y)) < 3:
        return dict(item, unavailable="fewer than three eligible units per arm or pairs")
    if paired:
        se,df = stdev(d)/math.sqrt(len(d)),len(d)-1
        item.update(method="paired t", sd_difference=stdev(d))
    else:
        s,t = stdev(x)**2/len(x),stdev(y)**2/len(y)
        if s==0 or t==0:
            return dict(item, unavailable="constant group; inspect design")
        se=math.sqrt(s+t)
        df=(s+t)**2/(s*s/(len(x)-1)+t*t/(len(y)-1))
        item.update(method="Welch t",sd_first=stdev(x),sd_second=stdev(y))
    if not se:
        return dict(item, unavailable="zero standard error")
    margin=float(stats.t.ppf(.975,df))*se
    item.update(se=se,df=df,t=diff/se,p=float(2*stats.t.sf(abs(diff/se),df)),
                ci95=[diff-margin,diff+margin])
    if min(len(x),len(y))<10:
        item["caution"]="small samples; inspect points and shape, t approximation may be fragile"
    return item


def associate(x, y, units, stats):
    selected = [u for u in units if u[x] is not None and u[y] is not None]
    n = len(selected)
    ans=dict(x=x,y=y,n=n,excluded=len(units)-n)
    if n<3:
        return dict(ans,unavailable="fewer than three complete pairs")
    a,b=[u[x] for u in selected],[u[y] for u in selected]
    if min(len(set(a)),len(set(b)))<2:
        return dict(ans,unavailable="constant series")
    r=correlation(a,b)
    ans.update(pearson=r,spearman=correlation(rank(a),rank(b)),ties=[n-len(set(a)),n-len(set(b))])
    if stats:
        ans.update(method="Pearson, two-sided",p=float(stats.pearsonr(a,b).pvalue))
        if n>3 and abs(r)<1:
            z=math.atanh(r)
            width=1.959963984540054/math.sqrt(n-3)
            ans["ci95"]=[math.tanh(z-width),math.tanh(z+width)]
    return ans


def analyse(ctx,result,event):
    cfg=ctx["plan"]
    units, levels, rules=ctx["units"],ctx["levels"],ctx["rules"]
    paired=cfg.get("paired",False)
    requests=cfg.get("compare",[])
    require(isinstance(requests,list) and set(requests)<=set(rules)
            and len(requests)==len(set(requests)), "Use unique output metric names for compare")
    require(not requests or (cfg.get("group") and "levels" in cfg),
            "Specify group and ordered levels to fix contrast direction")
    stats=None
    if "independence" in cfg:
        require(isinstance(cfg["independence"],str) and len(cfg["independence"].strip())>=8,
                "Give a design-based reason for independent units/pairs")
        try:
            from scipy import stats
        except ImportError:
            result["issues"].append(dict(kind="runtime",message="SciPy unavailable; descriptive only"))
    result["methods"] = dict(unit=cfg["unit"], aggregation="available readings → arithmetic unit mean → equal unit weights",
        quantile="linear interpolation at (n−1)p", sd="sample, n−1", missing="available per field; complete pairs for associations and paired contrasts",
        independence=cfg.get("independence","not established; no tests"),
        inference="two-sided; 95% marginal intervals; Holm across requested contrasts and Pearson tests" if stats else "descriptive",
        outliers="1.5 IQR on retained valid records for n≥4; flags only")
    if stats:
        result["uncertainty"].append("t intervals assume approximate normality of group means or pair differences. Pearson tests assume independent bivariate normal pairs; rank coefficients are descriptive. Inspect distributions. Intervals are unadjusted.")
    summary,contrasts,relations=[],[],[]
    for c,rule in rules.items():
        by=defaultdict(dict)
        group_stats={}
        for g in levels:
            subset=[u for u in units if u["group"]==g]
            by[g]={u["id"]:u[c] for u in subset if u[c] is not None}
            valid=list(by[g].values())
            obs=[r for r in ctx["records"] if not cfg.get("group") or str(r[cfg["group"]])==g]
            vs=[r[c] for r in obs if r[c] is not None]
            row=dict(field=c,unit=rule.get("unit","unspecified"),group=g,
                     records=len(obs),readings=len(vs),excluded_records=len(obs)-len(vs),
                     units=len(subset),missing_units=len(subset)-len(valid),**describe(valid))
            if vs:
                row["record_mean"]=fmean(vs)
            if not valid:
                result["issues"].append(dict(kind="insufficient",message="No eligible units",group=g,field=c))
            summary.append(row)
            group_stats[g]=row
        if c in requests:
            for a,b in combinations(levels,2):
                item=contrast(a,b,c,by,paired,stats)
                ga,gb=group_stats[a],group_stats[b]
                if not paired and "difference" in item and (ga["readings"]>ga["n"] or gb["readings"]>gb["n"]):
                    pooled=gb["record_mean"]-ga["record_mean"]
                    delta=item["difference"]
                    item["weight_check"]=dict(record_difference=pooled,first_readings=ga["readings"],
                        second_readings=gb["readings"],opposite_sign=(pooled*delta<0),
                        basis="diagnostic only; same eligible readings, different weighting")
                contrasts.append(item)
    if requests and len(levels)<2:
        result["issues"].append(dict(kind="insufficient",message="Need two groups for a contrast"))
    seen=set()
    for pair in cfg.get("correlate",[]):
        require(isinstance(pair,list) and len(pair)==len(set(pair))==2 and set(pair)<=set(rules),
                "Specify two different output metrics per correlation", fields=pair)
        require(frozenset(pair) not in seen,"Repeated correlation",fields=pair)
        seen.add(frozenset(pair))
        if paired:
            relations.append(dict(x=pair[0],y=pair[1],unavailable="repeated conditions require a within-unit model"))
        else:
            relations.append(associate(*pair,units,stats))
    holm(contrasts+relations)
    for row in contrasts+relations:
        if "unavailable" in row:
            result["issues"].append(dict(kind="insufficient",message=row["unavailable"],analysis=row))
    result.update(statistics=summary,contrasts=contrasts,correlations=relations)
    for name,rs in (("statistics",summary),("contrasts",contrasts),("correlations",relations)):
        if rs:
            write_table(ctx["out"]/(name+".csv"),rs)
    event("statistics",group_summaries=len(summary),contrasts=len(contrasts),correlations=len(relations),
          tests=sum("p" in r for r in contrasts+relations))
