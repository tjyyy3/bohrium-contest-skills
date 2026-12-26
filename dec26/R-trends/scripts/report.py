"""Small human-readable view. analysis.json retains full counts and locators."""
from sources import encode


def clean(x):
    return str(x).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace("|","&#124;").replace("\n"," ")


def brief(items, n=12):
    items = list(items)
    if not items:
        return "—"
    return "、".join(map(str, items[:n])) + (f" … 共 {len(items)}" if len(items)>n else "")


def table(out, headings, rows):
    out.append("| " + " | ".join(headings) + " |")
    out.append("|" + "---|"*len(headings))
    for cells in rows:
        out.append("| " + " | ".join(clean(x) for x in cells) + " |")
    out.append("")


def pct(v):
    return f"{v:.1%}"


def band(x, n):
    if n == 0:
        return "无分母"
    return f"{x['hits']}/{n} · {pct(x['low'])}" + ("–"+pct(x["high"]) if x["unresolved"] else "")


def delta(x):
    if not x:
        return "不可比"
    return f"{100*x['low']:+.1f} 至 {100*x['high']:+.1f}"


def growth(r):
    if not r:
        return "首年"
    return pct(r["relative_change"]) if "relative_change" in r else "基期为零"


WARN = {
    "partial_year":"含残年", "scope_change":"覆盖变化", "unknown_coverage":"覆盖不明",
    "cluster_sensitive_or_undefined":"受单组影响", "date_sensitive_or_unavailable":"日期敏感或缺值",
    "joint_unstable_or_undefined":"联合方向不稳或缺分母", "coding_or_zero":"归属未定或可持平",
    "no_distinct_basis_in_pair":"无不同日期字段可对照", "empty_window":"空窗",
    "topic_ambiguity":"主题未决", "undated":"缺年", "pending_screen":"待筛",
    "representative_gaps":"代表作覆盖不足", "countercheck_incomplete":"反证待核",
    "coverage_limited":"时间覆盖受限", "unresolved_duplicates":"疑似重复未核",
    "no_in_range_dates":"窗内无定年记录", "date_conflict":"日期冲突", "input_issues":"输入不全",
    "qualitative_only":"仅定性", "quote_context_review":"引文邻文待核",
    "no_records":"无候选", "empty_inclusion":"无纳入项", "no_reviewed_topics":"无核定主题"
}


def warnings(keys):
    return brief(WARN.get(k,k) for k in keys)


def opening(a):
    m, alt = a["primary"], a["alternative"]
    dated = sum(p["n"] for p in m["stages"])
    flow = a["flow"]
    pending = flow.get("pending",0)
    time_line = f"主口径可用于分窗计数 {dated} 项。" if m["stages"] else "无时间窗，仅作定性核查。"
    out = ["## 这份材料能说明什么", "",
           f"- 共 {flow['total']} 条候选记录，待筛 {pending} 条，纳入 {flow.get('include',0)} 项。" + time_line]
    focus = a["protocol"].get("focus")
    if focus and m["comparisons"]:
        x,y,g = m["comparisons"][-1],alt["comparisons"][-1],a["sensitivity"][-1]
        first,last = m["stages"][0],m["stages"][-1]
        out += [f"- {clean(focus)} · {clean(first['name'])} → {clean(last['name'])}　"
                f"{band(first['topics'][focus],first['n'])} → {band(last['topics'][focus],last['n'])}。"]
        if focus in x["topics"]:
            impact = g["topics"][focus]
            out += [f"- 差值以百分点计。主口径 {delta(x['topics'][focus])}，"
                    f"对照口径 {delta(y['topics'].get(focus))}，联合范围 {delta(impact['joint'])}。"]
            if impact["cautions"]:
                out += ["- 只报告观察差异，不能认定稳定方向。需考虑" + clean(warnings(impact["cautions"])) + "。"]
            else:
                trend = "提高" if impact["observed"]=="up" else "降低"
                out += [f"- 给定清单中的份额{trend}，方向在所测情形中保持一致。不能由此外推领域增速。"]
        else:
            out += ["- 缺少一侧分母，不能比较份额。"]
    labels = {"conflict":"有方向相反的观察，先复核可比性", "within_cluster_disagreement":"同组观察不一致",
              "incomplete":"仍有材料或条件未核，不能定为空白", "addressed":"已有直接检验，撤回缺失说法",
              "bounded_limit":"仅在此清单的指定条件下有未覆盖证据，仍需补查",
              "candidate_only":"未逐项对齐条件，仅作待查线索", "insufficient":"缺乏足够的排除证据"}
    for c in a["checks"][:4]:
        ids = c["direct_ids"] or c["explicit_limits"] or c["unassessed"]
        witnesses = "涉及 " + clean(brief(ids)) + "。" if ids else ""
        out += [f"- {clean(c['target'])}　{labels[c['status']]}。" + witnesses]
    return out+[""]


def render(a):
    p, m, alt = a["protocol"], a["primary"], a["alternative"]
    rows = a["evidence_matrix"]
    out = ["# " + clean(p["question"]), "",
           f"案例 {clean(a['case_id'])}　计算状态 {a['status']}　{clean(warnings(a['uncertainty']))}", "", *opening(a),
           "## 范围与筛选", ""]
    for label, k in (("范围","scope"),("已执行检索","search"),("纳入","include"),("排除","exclude"),("分窗","partition")):
        out += [f"- {label}　{clean(p[k])}"]
    out += ["- 筛选流　" + clean(encode(a["flow"])), "- 材料问题　" + clean(brief(a["material_issues"])),
            "- 主口径　" + " → ".join(m["order"]) + "。无年份 " + clean(brief(m["undated"])) +
            "。窗外 " + clean(brief(m["outside"])),
            "- 对照口径　" + " → ".join(alt["order"]) + "。年份或入窗资格改变 " + clean(brief(a["reassigned"])),
            "- 实际采用的主日期字段　" + clean(encode(a["date_audit"]["primary"]["used"])) +
            "。两种顺序能切换日期字段的研究 " + clean(brief(a["date_audit"]["paired_basis_ids"])),
            "", "## 年度观察", "",
            "逐年分母是主口径已定位的纳入研究。零仅表示清单中未观察到。同比与区间变化仅描述本清单，覆盖变化时不可作增长解释。", ""]
    if not m["annual"]:
        out += ["定性模式，未划分时间窗。不能从本次运行推断增长或演化。", ""]
    def annual():
        for y,z in zip(m["annual"],alt["annual"]):
            r = y.get("observed_yoy", {})
            yield [y["start"], y["n"], z["n"], brief(y["ids"]), growth(r),
                   warnings(r.get("caveats",y["caveats"]))]
    table(out, ["年","主 N","对照 N","主口径 ID","观察同比","可比性警示"], annual())
    if m["nonpartial"]:
        out += ["剔除指定残年后的主口径。未标残年不等于完整收录。", ""]
        table(out, ["阶段","保留年份","N","年均量"],([v["name"],brief(v["kept_years"]),v["n"],
              f"{v['mean']:.2f}" if "mean" in v else "不可比"] for v in m["nonpartial"]))
    out += ["## 分窗与代表作", "",
            "下界只计已确认归属，上界加上该主题仍可能命中的未决项。各主题可重叠，父类按研究取并集。此处是编码范围，不是置信区间。", ""]
    for x,y in zip(m["stages"],alt["stages"]):
        out += [f"### {clean(x['name'])}　{x['start']}–{x['end']}", "",
                f"主口径 {x['n']} 项，年均 {x['mean']:.2f}。对照 {y['n']} 项，年均 {y['mean']:.2f}。"
                + " 覆盖警示 " + clean(warnings(x["caveats"])), ""]
        table(out, ["主题","主口径","对照","命中 ID（主）","未决 ID（主）"],
              ([t,band(d,x["n"]),band(y["topics"][t],y["n"]),brief(d["ids"]),brief(d["unresolved"])]
               for t,d in x["topics"].items()))
        reps = x["representatives"]
        out += ["候选 " + clean(brief(x["ids"])) + "。按新增细分主题、角色、年份、编号依次选取，阶段代表性限于本池。", ""]
        for r in reps["selected"]:
            i = r["id"]
            out += [f"- {clean(i)}　{clean(rows[i]['title'])} · {clean(r['role'])} · 新增主题 {clean(brief(r['adds_topics']))}。"
                    + clean(rows[i]["finding"])]
        out += ["", "未覆盖主题 " + clean(brief(reps["uncovered_topics"])) +
                "。未覆盖角色 " + clean(brief(reps["uncovered_roles"])) +
                "。无明确编码 " + clean(brief(reps["uncoded_candidates"])), ""]
    out += ["## 跨窗差值与敏感性", "",
            "差值取后窗减前窗，单位为百分点。逐组剔除列对主口径已确认份额重算，每次删除一个研究组。联合范围覆盖两种日期、未决归属与至多删除一组的所有有分母组合。缺年未补入。出现无分母情形或范围跨零时不能断言方向。", ""]
    for x,y,g in zip(m["comparisons"],alt["comparisons"],a["sensitivity"]):
        out += [f"### {clean(x['left'])} → {clean(x['right'])}", "",
                "观察年均量相对变化 " + growth(x["observed_volume"]) + "，对照 " + growth(y["observed_volume"]) +
                "。限制 " + clean(warnings(g["caveats"])), ""]
        def compare():
            for t,d in x["topics"].items():
                loo = d["leave_one_cluster_out"]
                yield [t,delta(d),delta(y["topics"].get(t)),delta(loo) if "low" in loo else "不可比",
                       delta(g["topics"][t]["joint"]), warnings(g["topics"][t]["cautions"])]
        table(out, ["主题","主差值","对照差值","逐组剔除","联合范围","警示"],compare())
    out += ["## 术语与阶段判读", "", "首末出现只指当前日期口径和给定材料，不能据此认定首创、消亡或因果。", ""]
    for t,v in a["evolution"]["topics"].items():
        out += [f"- {clean(t)}　{clean(v['definition'])}　观察年份 {clean(brief(v['observed_years']))}　" +
                clean("；".join(f"{k} ({brief(ids)})" for k,ids in v["aliases"].items()))]
    out += ["", "同词跨类待核 " + clean(encode(a["evolution"]["polysemy_to_review"])), ""]
    for v in a["events"]:
        out += [f"- {v['kind']} · {clean(brief(v['before']))} → {clean(brief(v['after']))} · "
                f"{v['primary_time']} / {v['alternative_time']}。{clean(v['why'])} 另解或限制　{clean(v['rival'])}"]
        for label,which in (("主口径","primary"),("对照口径","alternative")):
            for audit in v.get("term_checks",{}).get(which,[]):
                if audit["status"] == "overlap":
                    evidence = []
                    if audit["old_at_or_after"]:
                        evidence.append("旧词在后例同期或之后仍见 " + clean(brief(audit["old_at_or_after"])))
                    if audit["new_at_or_before"]:
                        evidence.append("新词在前例同期或之前已见 " + clean(brief(audit["new_at_or_before"])))
                    evidence.append("不能认定旧称已被替代")
                    out += [f"  - {label} · {clean(audit['topic'])}　" + "。".join(evidence) + "。"]
    out += ["", "## 反例与证据边界", "",
            "以下判定依赖逐条人工编码。直接证据排除空白说法。相反结果先调查条件差异。有限缺口只指本清单与指定条件。", ""]
    if not a["checks"]:
        out += ["未完成反例核对，不能判断空白。", ""]
    for c in a["checks"]:
        out += [f"### {clean(c['target'])} · {c['status']}", "", "核对口径　" + clean(c["test"]),
                "", "直接证据 " + clean(brief(c["direct_ids"])) + "。明确限制 " + clean(brief(c["explicit_limits"])) +
                "。待核 " + clean(brief(c["unassessed"])) + "。阻碍 " + clean(brief(c["barriers"])), ""]
        if c["criteria"]:
            out += ["条件顺序　" + clean(" / ".join(c["criteria"])) + "。+ 匹配，− 不匹配，? 不明。", ""]
        table(out, ["研究","关系","理由"] + (["条件"] if c["criteria"] else []),
              ([i,*v] for i,v in c["verdicts"].items()))
        out += ["待执行　" + clean(c["next"]), ""]
    out += ["## 证据矩阵", "", "原句按字段内字符区间 [起, 止) 回查。完整日期输入、版本和邻文保留在 analysis.json。", ""]
    def evidence():
        for i,r in rows.items():
            d = m["assigned"].get(i,{})
            year = f"{d['year']} ({d['basis']} via {d['via']})" if d else "—"
            anchors = " / ".join(f"{x['ref']} {x['field']} [{x['start']},{x['end']}) “{x['quote']}”"
                                 for x in r["anchors"])
            yield [i + " " + r["title"], r["decision"] + " " + r.get("of","") + " " + r["why"],
                   year, r.get("context",""), r.get("finding",""), anchors or r["ref"]]
    table(out, ["ID 与题名","筛选","年份","条件","观察摘要","来源与原句"],evidence())
    return "\n".join(out)
