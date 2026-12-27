"""Optional numeric OLS. Holdout is never used for fitting or tuning."""
import hashlib
import json
import math
from statistics import fmean
from tables import require, write_table


def fit(ctx, result):
    cfg=ctx["plan"]["model"]
    require(not set(cfg)-{"target","features","available","exclude","mode","scenario","design"},
            "Unknown model option")
    target, features = cfg["target"], cfg["features"]
    require(isinstance(features,list) and features and len(features)==len(set(features)),
            "Give unique numeric features")
    require(target not in features and not set(features).intersection(cfg.get("exclude",[])),
            "Target or forbidden field in predictors", features=features)
    require(set(features+[target])<=set(ctx["rules"]), "Model fields must be cleaned numeric outputs")
    require(not ctx["plan"].get("paired"), "Repeated conditions require a matched model")
    mode=cfg["mode"]
    require(mode in ["association","holdout"],"Use association or holdout")
    require(isinstance(cfg.get("design"),str) and cfg["design"].strip(),
            "Document outcome type and why units are independent for this task")
    if mode=="holdout":
        known=cfg.get("available",{})
        require(set(known)==set(features) and all(isinstance(v,str) and v.strip() for v in known.values()),
                "List the pre-outcome source of every predictor in available")
    import numpy as np
    units=ctx["units"]
    cols=features+[target]
    rows=[u for u in units if all(u[c] is not None for c in cols)]
    p=len(features)
    require(len(rows)>=p+3,"Insufficient complete units for linear model",complete=len(rows))
    X=np.array([[r[c] for c in features] for r in rows],dtype=float)
    y=np.array([r[target] for r in rows],dtype=float)
    blocks={}
    for i,v in enumerate(X):
        k=tuple(0.0 if n==0 else float(n) for n in v)
        blocks.setdefault(k,[]).append(i)
    hold=set()
    if mode=="holdout":
        require(len(blocks)>=5,"Too few distinct feature vectors for a holdout")
        def order(k):
            return hashlib.sha256(json.dumps(k,separators=(",",":")).encode()).digest()
        for k in sorted(blocks,key=order)[:max(1,round(len(blocks)/5))]:
            hold.update(blocks[k])
    train=[i for i in range(len(rows)) if i not in hold]
    test=sorted(hold)
    require(len(train)>=p+3,"Too few training units after grouped split",train=len(train))
    xt,yt=X[train],y[train]
    center,spread=xt.mean(axis=0),xt.std(axis=0)
    require(np.all(spread>0) and np.std(yt)>0,"Constant training feature or outcome")
    for j,c in enumerate(features):
        if np.allclose(xt[:,j],yt) or (mode=="holdout" and
                abs(float(np.corrcoef(xt[:,j],yt)[0,1]))>1-1e-12):
            require(False,"Possible outcome copy or deterministic proxy; inspect provenance",feature=c)
    z=np.column_stack([np.ones(len(xt)),(xt-center)/spread])
    coef,_,rank,sv=np.linalg.lstsq(z,yt,rcond=None)
    require(rank==p+1 and sv[0]/sv[-1]<1e9,"Rank deficient or ill-conditioned design")
    slopes=coef[1:]/spread
    intercept=float(coef[0]-center@slopes)
    pred=X@slopes+intercept
    def metrics(ix):
        err=y[ix]-pred[ix]
        base=y[ix]-yt.mean()
        out=dict(n=len(ix),mae=float(np.mean(abs(err))),rmse=float(np.sqrt(np.mean(err**2))),
                 train_mean_baseline_rmse=float(np.sqrt(np.mean(base**2))))
        variation=float(np.sum((y[ix]-y[ix].mean())**2))
        if len(ix)>1 and variation>0:
            out["r2"]=1-float(err@err)/variation
        return out
    lo,hi=xt.min(axis=0),xt.max(axis=0)
    outside=((X<lo)|(X>hi)).any(axis=1)
    ans=dict(method="OLS with intercept",mode=mode,design=cfg["design"],target=target,
             features=features,complete=len(rows),excluded=len(units)-len(rows),
             intercept=intercept,coefficients=dict(zip(features,slopes.tolist())),
             standardized_condition=float(sv[0]/sv[-1]),fit=metrics(train),predictions="predictions.csv",
             limitation="Conditional linear association only. Missing cases excluded. No causal interpretation.")
    if test:
        ans.update(holdout=metrics(test),split="First round(20%) distinct feature vectors by SHA256 of decimal JSON, minimum one; units aggregated before split",
                   held_out_outside_training_range=int(outside[test].sum()),available=cfg["available"])
        if len(test)<5:
            ans["caution"]="Very few holdout units. Do not generalize."
    if "scenario" in cfg:
        values=cfg["scenario"]
        require(isinstance(values,dict) and set(values)==set(features) and
                all(type(x) in (float,int) and math.isfinite(x) for x in values.values()),
                "Supply every feature in output units for a scenario")
        v=np.array([values[c] for c in features])
        ans["scenario"]=dict(features=values,fitted=float(v@slopes+intercept),
            outside=[c for c,x,l,h in zip(features,v,lo,hi) if not l<=x<=h],
            support="Marginal ranges only; joint support not guaranteed.")
    write_table(ctx["out"]/"predictions.csv",[
        dict(unit_row=r["index"],partition="holdout" if i in hold else "fit",
             observed=float(y[i]),estimate=float(pred[i]),residual=float(y[i]-pred[i]),
             outside_training_range=bool(outside[i])) for i,r in enumerate(rows)])
    result["model"]=ans
