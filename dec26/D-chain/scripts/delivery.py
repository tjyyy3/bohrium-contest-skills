"""Bind computed sections to requested fields. No guess by keyword."""
import json
import re
from tables import require


def contract_fields(spec):
    names, paths, unknown, types = [], [], [], {}
    def fields(obj):
        if isinstance(obj,str) and re.fullmatch(r"[\w.-]+",obj):
            names.append(obj)
        elif isinstance(obj,list):
            for x in obj:
                if isinstance(x,dict) and set(x)&{"name","field","key"}:
                    name=x.get("name",x.get("field",x.get("key")))
                    fields(name)
                    if x.get("type"):
                        types[name]=x["type"]
                else:
                    fields(x)
        elif isinstance(obj,dict):
            if set(obj)&{"properties","required","fields"}:
                fields(obj.get("required",[]))
                fields(obj.get("fields",[]))
                props=obj.get("properties",{})
                if isinstance(props,dict):
                    for key,value in props.items():
                        if isinstance(value,dict) and "type" in value:
                            types[key]=value["type"]
                    if "required" not in obj:
                        fields(list(props))
            else:
                for key,value in obj.items():
                    names.append(key)
                    if isinstance(value,dict) and "type" in value:
                        types[key]=value["type"]
        elif obj:
            unknown.append(str(obj)[:150])
    if isinstance(spec,dict):
        field_keys=("result_json_fields","required_fields","result_fields","result.json",
                    "result_json","result_json_schema","fields","schema","required_keys")
        file_keys=("required_files","files","required_artifacts","artifacts")
        for k in field_keys:
            if k in spec:
                fields(spec[k])
        for k in file_keys:
            if k in spec:
                vals=spec[k] if isinstance(spec[k],list) else [spec[k]]
                for x in vals:
                    path=x.get("path",x.get("file")) if isinstance(x,dict) else x
                    if isinstance(path,str):
                        paths.append(path.removeprefix("/app/output/"))
                    else:
                        unknown.append(str(x)[:150])
        if "properties" in spec or "required" in spec:
            fields(spec)
        elif not set(field_keys+file_keys).intersection(spec):
            fields(spec)
    else:
        fields(spec)
    return list(dict.fromkeys(names)), list(dict.fromkeys(paths)), types, unknown


def resolve(obj,path):
    for key in path.split("."):
        if isinstance(obj,list):
            obj=obj[int(key)]
        else:
            obj=obj[key]
    return obj


def synthesize(r):
    lines=[]
    for a in r.get("contrasts",[]):
        if "difference" not in a:
            continue
        unit=r["field_map"][a["field"]].get("unit","")
        desc=f'{a["field"]}，{a["second"]} − {a["first"]} = {a["difference"]:.6g} {unit}'
        if "pairs" in a:
            desc+=f'（完整配对 n = {a["pairs"]}）'
        else:
            desc+=f'（{a["second"]} 组 n = {a["n_second"]}，{a["first"]} 组 n = {a["n_first"]}）' 
        if "p" in a:
            desc+=f'，95% CI [{a["ci95"][0]:.5g}, {a["ci95"][1]:.5g}]，Holm p = {a["p_holm"]:.5g}'
        if "weight_check" in a:
            sensitivity=a["weight_check"]
            desc+=f'。相同读数按条数加权时，差为 {sensitivity["record_difference"]:.6g} {unit}'
            if sensitivity["opposite_sign"]:
                desc+="，方向反转。采样频次会改变各单位的权重，本次以单位等权为准"
        lines.append(desc)
    for a in r.get("correlations",[]):
        if "pearson" in a:
            lines.append(f'{a["x"]} 与 {a["y"]}，完整对 n = {a["n"]}，Pearson r = {a["pearson"]:.5g}，Spearman ρ = {a["spearman"]:.5g}')
    if r.get("model"):
        model=r["model"]
        if "holdout" in model:
            m=model["holdout"]
            lines.append(f'{model["target"]} 留出验证 n = {m["n"]}，RMSE = {m["rmse"]:.5g}，训练均值基线 RMSE = {m["train_mean_baseline_rmse"]:.5g}')
        else:
            lines.append(f'{model["target"]} 线性拟合 n = {model["complete"]}，未做样本外验证')
    if not lines:
        lines=[f'{x["field"]} / {x["group"]}，n = {x["n"]}，均值 {x["mean"]:.6g} {x["unit"]}'
               for x in r.get("statistics",[]) if x["n"]]
    return "。".join(lines[:6])+("。" if lines else "没有可报告的数值结论。")


def requested(case):
    q=case.get("questions",[])
    if isinstance(q,dict):
        return {str(k):str(v) for k,v in q.items()}
    if isinstance(q,str):
        q=[q]
    ans={}
    for i,item in enumerate(q,1):
        k=str(item.get("id",item.get("question_id",i))) if isinstance(item,dict) else str(i)
        require(k not in ans,"Duplicate question identifier",id=k)
        ans[k]=str(item.get("question",item.get("text",item))) if isinstance(item,dict) else str(item)
    return ans


def bind(r,case,plan,out):
    def unresolved(message,**kwargs):
        r["issues"].append(dict(kind="unresolved",message=message,**kwargs))
    answers=r.get("answers") or []
    for a in answers:
        if not isinstance(a,dict):
            unresolved("Use an array of answer objects")
            continue
        evidence=a.get("evidence",[])
        if not isinstance(evidence,list) or not evidence:
            unresolved("Use evidence paths relative to delivery directory",question_id=a.get("id"))
            continue
        for ref in evidence:
            path=(out/str(ref).split("#",1)[0]).resolve()
            if not path.is_relative_to(out.resolve()) or not path.is_file() or path.stat().st_size==0:
                unresolved("Answer evidence missing",question_id=a.get("id"),file=ref)
    questions=requested(case)
    if questions:
        rows={str(x["id"]):x for x in answers if isinstance(x,dict) and "id" in x}
        for k,q in questions.items():
            entry=rows.get(k)
            if not entry or not entry.get("answer") or not entry.get("evidence") or entry.get("status") not in ("answered","unsupported","limited"):
                unresolved("Answer, support status or evidence missing",question_id=k,question=q)
            elif entry["status"]=="limited":
                unresolved("Partial question coverage",question_id=k)
        if len(rows)!=len(answers) or set(rows)-set(questions):
            unresolved("Duplicate or unrecognized question IDs")
    names,files,types,unknown=contract_fields(case.get("output_contract",{}))
    bindings=plan.get("bindings",{})
    for name,path in bindings.items():
        require(name not in r and isinstance(path,str),"Binding collides with a computed section",field=name)
        try:
            r[name]=resolve(r,path)
        except (KeyError,IndexError,TypeError,ValueError):
            unresolved("Missing binding target",field=name,path=path)
    valid={"string":lambda x:isinstance(x,str),"boolean":lambda x:type(x)==bool,
           "number":lambda x:type(x) in (float,int),"integer":lambda x:type(x)==int,
           "object":lambda x:isinstance(x,dict),"array":lambda x:isinstance(x,list)}
    for name in dict.fromkeys(names+plan.get("required_fields",[])):
        if name not in r or r[name] is None:
            r[name]=None
            unresolved("Required field not computed",field=name)
        elif name in {"statistics","answers","figures","queries","correlations","contrasts","effects"} and not r[name]:
            unresolved("Requested analysis has no entries",field=name)
        elif name in types and isinstance(types[name],str) and types[name] in valid and not valid[types[name]](r[name]):
            unresolved("Wrong field type",field=name,expected=types[name])
    for rel in dict.fromkeys(files+plan.get("required_files",[])):
        if rel in ("result.json","report.md","manifest.json"):
            continue
        path=(out/rel).resolve()
        if not path.is_relative_to(out.resolve()) or not path.is_file() or not path.stat().st_size:
            unresolved("Required artifact missing",file=rel)
    if unknown:
        unresolved("Read nonstandard contract clauses manually",clauses=unknown)
    spec=case.get("output_contract",{})
    schemas=[spec]
    if isinstance(spec,dict):
        schemas.extend(spec.get(k) for k in ("result.json","result_json","result_json_schema","schema"))
    def check_schema(node,value,path):
        if not isinstance(node,dict):
            return
        kind=node.get("type")
        if path and isinstance(kind,str) and kind in valid and not valid[kind](value):
            if len(path)>1:
                unresolved("Unexpected nested type",path=path,expected=kind)
            return
        if "enum" in node and value not in node["enum"]:
            unresolved("Outside allowed values",path=path,allowed=node["enum"])
        if isinstance(value,dict):
            if path and isinstance(node.get("required"),list):
                for key in node["required"]:
                    if key not in value:
                        unresolved("Required nested key missing",path=path+[key])
            for key,child in node.get("properties",{}).items():
                if key in value and key not in {"issues","status"}:
                    check_schema(child,value[key],path+[key])
        if isinstance(value,list) and "items" in node:
            for i,item in enumerate(value):
                check_schema(node["items"],item,path+[i])
                if len(r["issues"])>=30:
                    break
    for schema in schemas:
        check_schema(schema,r,[])
    r["contract_check"]=dict(fields=names,files=files,bindings=bindings,
                             scope="Names, common JSON types, required keys, enums and files. Review prose and other constraints separately.")

def md(x):
    return str(x).replace("|","&#124;").replace("\n"," ").replace("\r"," ").replace("<","&lt;").replace(">","&gt;")


def compact(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(",",":"))


def report(r,out):
    qc=r["quality"]
    lines=[f'# 数据复核 · {md(r.get("case_id","未识别"))}',"",
           f'运行状态 **{r["status"]}**',"",md(r["summary"]),"",
           "## 范围与来源","",md(r.get("basis","尚未建立分析口径")),""]
    for role,info in r["tables"].items():
        lines.append(f'- {role} · {md(info["source"])} · {info["rows"]} 条'+
                     (f' · {md(info["sql"])}' if "sql" in info else ""))
    if "retained_rows" in qc:
        lines+=["","## 从记录到分析单位","",
                f'输入 {qc["input_rows"]} 条，按 {md("、".join(qc["key"]) or "无唯一键，保留各行")} 使用 {qc["policy"]}，折叠 {qc["collapsed"]} 条，保留 {qc["retained_rows"]} 条。']
    if "mirror" in qc:
        lines+=["","副本按列映射和出现次数核对一致，只计算主表一次。"]
    if "join" in qc:
        j=qc["join"]
        lines+=["",f'按 {md("、".join(k+" → "+v for k,v in j["on"].items()))} 关联，{j["before"]} → {j["after"]} 条。未使用的维表键有 {j["unused_lookup"]} 个。']
    if "cells" in qc:
        lines+=["","| 指标 | 有效读数 | 排除 | 各处理动作与次数 | 仅标记离群 |",
                "|---|---:|---:|---|---:|"]
        for k,v in qc["cells"].items():
            lines.append(f'| {md(k)} | {v["valid"]} | {v["excluded"]} | {md("；".join(k+" × "+str(n) for k,n in v["actions"].items()))} | {v.get("tukey",{}).get("flagged","不足 4")} |')
        lines+=["","原始序号从 1 起算。字段用途、缺失码、换算参数与硬边界见 fields.csv。按 changes.csv 回查 raw.csv，结合 clean.csv 的 __dc_lookup 回查 lookup.csv（有关联时）。换算后应用硬边界。离群标记不触发删除。"]
    if r.get("field_map"):
        for c,spec in r["field_map"].items():
            name=md(spec["source"])+" → "+md(c)
            steps=[]
            if "conversions" in spec:
                steps.append("按 "+md(spec["units_from"])+" 的 [倍数, 偏移] 换算 "+md(compact(spec["conversions"])))
            elif "scale" in spec or "offset" in spec:
                steps.append(f'原值 × {spec.get("scale",1)} + {spec.get("offset",0)}')
            if "min" in spec or "max" in spec:
                steps.append(f'含端点范围 [{spec.get("min","−∞")}, {spec.get("max","+∞")}]')
            if spec.get("missing"):
                steps.append("另计缺失 "+md("、".join(spec["missing"])))
            if steps:
                lines+=["",name+" · "+"，".join(steps)+"。"]
    if r.get("statistics"):
        lines+=["","## 计算表","",
                f'按 {md("、".join(qc["unit"]) if isinstance(qc["unit"],list) else "单行")} 先求每个单位在该组的有效读数均值，再对有值的单位等权平均。共 {qc["distinct_units"]} 个不同单位。读数均值只用于检查重复测量的权重影响。',
                "","| 变量 | 组 | 单位 | 有效读数/记录 | 有效单位/全部 | 等权均值 | 样本 SD | 中位数 | 读数均值 |",
                "|---|---|---|---:|---:|---:|---:|---:|---:|"]
        for z in r["statistics"]:
            f=lambda k:format(z[k],".6g") if k in z else "—"
            lines.append(f'| {md(z["field"])} | {md(z["group"])} | {md(z["unit"])} | {z["readings"]}/{z["records"]} | {z["n"]}/{z["units"]} | {f("mean")} | {f("sd")} | {f("median")} | {f("record_mean")} |')
        lines+=["","lineage.csv 列出每个单位的源记录、入算记录、和与分母。units.csv 可复算 statistics.csv。配对差仅用两侧均有效的单位。详细数值见 result.json。"]
    if r.get("contrasts") or r.get("correlations"):
        lines+=["","## 比较与关联",""]
        for z in r.get("contrasts") or []:
            label=f'{md(z["field"])} · {md(z["second"])} − {md(z["first"])}'
            if "difference" in z:
                method=z.get("method","配对描述" if qc["paired"] else "等权描述")
                lines.append(f'- {label} · {method} · {z["mean_second"]:.6g} − {z["mean_first"]:.6g} = {z["difference"]:.6g}')
                if "pairs" in z:
                    lines.append(f'  - 完整配对 {z["pairs"]}，未配成对的有效单位记录 {z["unmatched_valid"]}。')
                if "p" in z:
                    lines.append(f'  - t = {z["t"]:.5g}，df = {z["df"]:.5g}，p = {z["p"]:.5g}，Holm p = {z["p_holm"]:.5g}，95% CI [{z["ci95"][0]:.5g}, {z["ci95"][1]:.5g}]。')
                if "caution" in z:
                    lines.append("  - 样本量较小，须结合散点和分布复核 t 近似。")
            else:
                lines.append(f'- {label} · {md(z.get("unavailable","缺少数据"))}')
        for z in r.get("correlations") or []:
            name=md(z["x"])+" × "+md(z["y"])
            if "pearson" in z:
                detail=f'，Holm p = {z["p_holm"]:.5g}' if "p_holm" in z else ""
                lines.append(f'- {name} · 完整对 {z["n"]}，排除 {z["excluded"]}，Pearson r = {z["pearson"]:.5g}，Spearman ρ = {z["spearman"]:.5g}{detail}。')
            else:
                lines.append(f'- {name} · {md(z["unavailable"])}')
    if r.get("queries"):
        lines+=["","## 数据库查询",""]
        for i,q in enumerate(r["queries"],1):
            name=md(q["request"].get("purpose",""))
            detail=f'{q["rows"]} 行，见 {q["file"]}' if "file" in q else md(q.get("error",{}))
            lines.append(f'- 查询 {i} · {name} · {q["status"]} · {detail}')
        lines+=["","SQL、参数、空值数与前五条结果见 result.json 的 queries。"]
    if r.get("model"):
        m=r["model"]
        lines+=["","## 线性模型","",
                f'目标 {md(m["target"])}，完整单位 {m["complete"]}，排除 {m["excluded"]}。{md(m["design"])}',
                "","| 项 | 系数 |","|---|---:|",f'| 截距 | {m["intercept"]:.6g} |']
        lines+=[f'| {md(k)} | {v:.6g} |' for k,v in m["coefficients"].items()]
        for k,label in [("fit","拟合"),("holdout","留出")]:
            if k in m:
                t=m[k]
                lines+=["",f'{label} n = {t["n"]}，MAE = {t["mae"]:.6g}，RMSE = {t["rmse"]:.6g}。使用训练均值预测时 RMSE = {t["train_mean_baseline_rmse"]:.6g}。']
        if "scenario" in m:
            sc=m["scenario"]
            lines+=["",f'输入 {md(compact(sc["features"]))} 的线性拟合值为 {sc["fitted"]:.6g}。越出训练范围的特征为 {md("、".join(sc["outside"]) or "无")}，联合取值仍需核查。']
        if "caution" in m:
            lines+=["",md(m["caution"])]
        lines+=["","逐单位拟合与验证分区见 predictions.csv。缺少留出数据时不作样本外推断。"]
    if r["figures"]:
        lines+=["","## 图表"]
        for fig in r["figures"]:
            lines+=["",f'![{md(" / ".join(fig["fields"]))}]({fig["png"]})',"",
                    md(fig["caption"])+" "+(md(compact(fig["aliases"])) if fig["aliases"] else ""),
                    f'图源 {fig["data"]}，共 {fig["n"]} 个点。行号清单见 result.json。']
    if r.get("answers"):
        lines+=["","## 问题与证据",""]
        for a in r["answers"]:
            if isinstance(a,dict):
                lines.append(f'- {md(a.get("id",""))}（{md(a.get("status",""))}） {md(a.get("answer",""))} · {md("、".join(map(str,a.get("evidence",[]))) if isinstance(a.get("evidence"),list) else a.get("evidence",""))}')
    lines+=["","## 方法、限制与待处理项",""]
    if r.get("methods"):
        lines+=["- 每列使用该变量的可用值，缺失不填零。标准差分母为 n−1。四分位数在排序后的 (n−1)p 位置线性插值。",
                "- 有至少 4 个有效读数时，在清洗后的记录层用 1.5 倍四分位距标记极端值。"]
        if r["methods"]["inference"]=="descriptive":
            lines+=["- 本次仅作描述，未计算显著性检验。"]
        else:
            lines+=["- 设计依据为 "+md(r["methods"]["independence"])+"。检验为双侧，组间对比和 Pearson 检验合并做 Holm 校正，95% 区间未作多重校正。"]
    lines+=["- "+md(x) for x in r["uncertainty"]]
    for x in r["issues"]:
        meta={k:v for k,v in x.items() if k not in {"kind","message","stage"}}
        detail=" · "+md(compact(meta)) if meta else ""
        lines.append(f'- {md(x.get("stage",""))} {md(x.get("kind",""))} · {md(x.get("message",""))}{detail}')
    lines+=["","## 复算","","原始快照与执行代码见 repro/，复算步骤见 reproduce.md。events.jsonl 记录实际执行的步骤。各文件的 SHA-256 见 manifest.json。",""]
    (out/"report.md").write_text("\n".join(lines),encoding="utf-8",newline="\n")
