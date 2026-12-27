"""Reviewed example-specific extension for the two shift questions."""
from statistics import fmean
from tables import require, write_table


def extend(ctx, result, event):
    require(ctx["case"]["case_id"]=="meter-shift", "This example is specific to the fictional shift")
    contrast=result["contrasts"][0]
    field=contrast["field"]
    left,right=contrast["first"],contrast["second"]
    selected=[u for u in ctx["units"] if u[field] is not None and u["group"] in (left,right)]
    require(not ctx["plan"].get("paired") and min(contrast["n_first"],contrast["n_second"])>1,
            "Leave-one-out needs at least two meters per mode")
    rows=[]
    for omitted in selected:
        def group_mean(g):
            return fmean(u[field] for u in selected if u["group"]==g and u["id"]!=omitted["id"])
        rows.append(dict(omitted_unit_row=omitted["index"],mode=omitted["group"],
                         difference_W=group_mean(right)-group_mean(left)))
    write_table(ctx["out"]/"influence.csv",rows)
    delta=[r["difference_W"] for r in rows]
    lo,hi=min(delta),max(delta)
    event("leave_one_out",recalculations=len(rows),low=lo,high=hi)
    return dict(influence={"unit":"W","range":[lo,hi],"data":"influence.csv","calculations":len(rows)},
        answers=[
            dict(id="weight",status="answered",
                 answer=f'{right} − {left} 为 {contrast["difference"]:.6g} W。每次去掉一台有效设备，差值介于 {lo:.6g} 和 {hi:.6g} W。该范围用于检查单台设备的影响，不能作为置信区间。',
                 evidence=["contrasts.csv","influence.csv","units.csv"]),
            dict(id="cause",status="unsupported",
                 answer="本班次未提供随机分配或可比性证据。模式与设备差异无法分离，不能据此归因。若需估计因果效应，可预先规划随机交叉测量并记录负载与测量顺序。",
                 evidence=["repro/input/task.md","repro/input/dictionary.md","lookup.csv"])
        ])
