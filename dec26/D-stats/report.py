"""Generate a short explanation directly from the numerical result."""
LABEL = {
    "sign":"配对差中位数", "paired_t":"配对均值差", "student":"组均值差", "welch":"组均值差",
    "anova":"描述性 η²", "welch_anova":"普通平方和口径的描述性 η²", "kruskal":"基于秩的 η²（未截断）",
    "mann_whitney":"后组值较大的概率（平局计半）", "spearman":"Spearman 秩相关", "pearson":"Pearson 相关",
}


def fmt(x):
    if x is None:
        return "不可估"
    if isinstance(x, (list,tuple)):
        return ", ".join(fmt(y) for y in x)
    if isinstance(x, str):
        return x.replace("\n", " ").replace(chr(96), "'")
    return format(x,".5g")


def conclusion(plan, r):
    method = plan["method"]
    a = plan.get("levels", [])
    unit = "" if r["unit"] == "1" else " " + r["unit"]
    if plan["design"] == "association":
        target = f"{fmt(plan['x'])} 与 {fmt(plan['value'])}"
    elif method in {"anova","kruskal","welch_anova"}:
        target = f"{len(a)} 组的 {fmt(plan['value'])}"
    elif method == "mann_whitney":
        target = f"{fmt(a[1])} 对 {fmt(a[0])} 的 {fmt(plan['value'])}"
    else:
        target = f"{fmt(plan['value'])}（{fmt(a[1])} − {fmt(a[0])}）"
    s = f"{target}，{LABEL[method]}为 {fmt(r['estimate'])}{unit}"
    if "ci" in r:
        s += f"，{100*r['nominal_level']:g}% 区间 [{fmt(r['ci'])}]{unit}"
    s += "。"
    if method == "sign":
        s += (f"正、负、零差值各 {r['positive']}、{r['negative']}、{r['zero']} 个，"
              f"秩区间覆盖率下界 {r['coverage_lower_bound']:.2%}。")
    df = f"，df = {fmt(r['df'])}" if "df" in r else ""
    ptext = "小于数值表示下限" if r["p"] == 0 else "= " + fmt(r["p"])
    test = {"sign":"双侧符号检验（零差值留在分母）","welch":"Welch t 检验","student":"等方差 t 检验",
            "paired_t":"配对 t 检验","welch_anova":"Welch 方差分析","anova":"单因素方差分析",
            "kruskal":"Kruskal–Wallis 检验"}.get(method,r["test"])
    s += f"{test} 统计量 {fmt(r['statistic'])}{df}，p {ptext}（α = {fmt(r['alpha'])}）。"
    if method in {"kruskal","mann_whitney"}:
        claim = "分布差异"
        s += "检验针对同分布假设，形状差异也可能影响秩。"
        if method == "mann_whitney":
            s += "优势概率的保守界与秩检验针对不同对象。"
    elif method in {"anova","welch_anova"}:
        claim = "至少一个组均值有差异"
    elif method == "spearman":
        claim = "偏离独立性"
    elif method == "pearson":
        claim = "非零线性相关"
    else:
        claim = LABEL[method] + "偏离零"
    s += ("在所列假设下，有统计证据支持" + claim + "。" if r["reject"] else
          "在所列假设下，尚无充分证据支持" + claim + "，不能据此断言相同或等效。")
    if "practical" in r:
        rel = r["practical"]
        s += (f"相对预设的 ±{fmt(rel['limit'])}{unit}，区间" +
              {"above":"完全高于上界。","below":"完全低于下界。","inside":"落在带内，等效主张另需预定准则。",
               "unresolved":"触及或跨越边界，实际幅度仍无法判定。"}[rel["interval_position"]])
    else:
        s += "未给出相应的实际意义界值。"
    if "family" in r:
        f = r["family"]
        s += (f"全体 {f['m']} 对中 {sum(x['reject_holm'] for x in f['comparisons'])} 对通过 Holm 校正，"
              "同时区间另用 Bonferroni 法。")
    if "uncertainty" in r:
        s += "总体效应仅为点估计，未给出该效应区间。"
    return s


def render(plan, result, qc, flow, sens, diagnostics):
    block, r = result["blockers"], result.get("estimate")
    sections = [f"# {fmt(str(result['case_id']))}  ·  {result['status']}", ""]
    if flow:
        sections.append(f"按 {fmt(plan['unit_id'])} 识别 {flow['identified']} 个单位，纳入 {flow['included']} 个。")
    sections += [result["summary"],""]
    if block:
        sections += ["## 暂停条件与处理", *["- " + x for x in block],""]
    sections += ["## 数据到样本", f"原始 {qc['read']} 行，完全相同的后续记录 {len(qc['copies'])} 行，"
                 f"移除 {qc['removed_exact']} 行，保留 {qc['retained']} 行。"
                 f"记录层 1.5 IQR 标记 {len(qc['record_flags'])} 个单元格。",""]
    for k,s in qc["retained_fields"].items():
        line = f"- {fmt(k)}  有效 {s['n']}，缺失 {s['missing']}，无效 {s['invalid']}"
        if s["kind"] == "number" and s["n"]:
            line += f"，记录层中位数 {fmt(s['median'])} {s.get('unit') or '（单位待核）'}"
        sections.append(line)
    if flow:
        sections += ["","## 分析单位层"]
        for k,v in flow["by_cell"].items():
            z = flow["analysis_summary"][k]
            fld = k if plan["design"]=="association" else plan["value"]
            unit = plan["fields"][fld].get("unit") or "（单位待核）"
            sections.append(f"- {fmt(k)}  可得 {v['available']}/{v['eligible']}，纳入 {v['analyzed']}。"
                            + (f"均值 {fmt(z['mean'])}，样本 SD {fmt(z['sd'])}，中位数 {fmt(z['median'])}，"
                               f"四分位 [{fmt(z['q1'])}, {fmt(z['q3'])}] {unit}。" if z["n"] else ""))
        if "difference" in sens:
            d = sens["difference"]
            unit = plan["fields"][plan["value"]].get("unit") or "（单位待核）"
            sections.append(f"- 后减前的配对差均值 {fmt(d['mean'])}，中位数 {fmt(d['median'])} {unit}。")
            if "leave_one_mean_range" in d:
                sections.append(f"- 每次留出一对，均值范围 [{fmt(d['leave_one_mean_range'])}] {unit}。")
        for key,d in sens.items():
            if "only_as_sensitivity" in d:
                field = key if plan["design"]=="association" else plan["value"]
                unit = plan["fields"][field].get("unit") or "（单位待核）"
                label = "配对差" if plan["design"]=="paired" else fmt(key)
                sections.append(f"- {label}  仅作敏感性分析，临时排除围栏外值后均值 "
                                f"{fmt(d['only_as_sensitivity']['mean'])} {unit}，主分析保留这些观测。")
    if diagnostics:
        sections += ["","## 诊断"]
        checks = ({"配对差":diagnostics["shapiro_differences"]} if "shapiro_differences" in diagnostics
                  else diagnostics.get("shapiro", {}))
        for k,d in checks.items():
            sections.append(f"- {fmt(k)}  Shapiro–Wilk " +
                            (d["skipped"] if "skipped" in d else f"W = {fmt(d['W'])}，p = {fmt(d['p'])}"))
        if "brown_forsythe" in diagnostics:
            d = diagnostics["brown_forsythe"]
            sections.append("- Brown–Forsythe " +
                            (d["skipped"] if "skipped" in d else f"F = {fmt(d['F'])}，p = {fmt(d['p'])}"))
        sections.append("诊断只提示风险。独立性靠实验记录判断，未检出偏离不保证假设成立。")
    if r and "family" in r:
        sections += ["","## 预定组间比较"]
        for c in r["family"]["comparisons"]:
            sections.append(f"- {fmt(c['second'])} vs {fmt(c['first'])}  {c['effect']} = {fmt(c['estimate'])}，"
                            f"同时区间 [{fmt(c['ci'])}]，原始 p = {fmt(c['p'])}，Holm p = {fmt(c['p_holm'])}。")
    sections += ["","## 适用范围和来源"]
    for key in ["provenance","independence","rationale","assumption_note"]:
        if plan.get(key):
            sections.append("- " + plan[key])
    sections.extend("- " + n for n in result["uncertainty"])
    sections += ["", "仅描述所纳入单位及假设允许的目标总体。区间反映参数估计精度，不能表示单个测量值的范围。"
                 "观测关联不能单凭这些统计量解释为因果。","",
                 "从 units.jsonl 的 cells.rows 回查 clean.jsonl 与 raw.jsonl。"
                 "字段统计与重复证据见 quality.json，规则见 plan.json，完整精度见 analysis.json。"]
    return "\n".join(sections)+"\n"
