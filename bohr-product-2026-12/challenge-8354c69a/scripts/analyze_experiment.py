#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic trend/anomaly analysis for experiment records.

Input: JSON config with case_id, dataset{name, fields, records[]}, thresholds,
candidates[], known_limitations[].  Output: result.json payload (default) or
analysis JSON, preserving evidence and honest limits.

Anomaly rule: a point is judged against the robust median/MAD of its own series
(sample / batch / channel), never against all records pooled together, so that
series resting at different levels neither mask nor fake outliers.  A series
with fewer than MIN_SERIES_POINTS usable points falls back to the pooled
statistics and says so (stat_basis="pooled").

thresholds.anomaly_basis selects the deviation used:
  "value"      (default) y minus the median of its own series
  "replicate"  y minus the median of the other records that share the same
               reference group (thresholds.reference_group_field; default: all
               records) and the same x.  Use it for aligned curves or repeated
               measurements; points without enough companions fall back to
               "value".
"""
import argparse
import json
import math
import os
import sys

MIN_SERIES_POINTS = 3
MIN_REPLICATES = 2
DEVIATION_BASIS = ("value", "replicate")
STAT_BASIS = ("series", "replicate_group", "pooled")


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if not s:
            return None
        try:
            x = float(s)
            return x if math.isfinite(x) else None
        except ValueError:
            return None
    return None


def _median(vals):
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return None
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _robust(vals):
    """Robust centre and scale (median, MAD, scale).

    scale is 1.4826*MAD; when MAD is 0 the sample standard deviation is used.
    """
    med = _median(vals)
    mad = _median([abs(v - med) for v in vals])
    if mad and mad > 0:
        return med, mad, 1.4826 * mad
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / max(1, len(vals) - 1)
    return med, mad, math.sqrt(var)


def _series_of(rec):
    for key in ("series", "sample", "sample_id", "group", "batch"):
        if rec.get(key) not in (None, ""):
            return str(rec.get(key))
    return "all"


def _group_of(rec, field):
    if field and rec.get(field) not in (None, ""):
        return str(rec.get(field))
    return ""


def _summarize_series(name, rows, fields):
    n = len(rows)
    if n < 2:
        return {"series": name, "n": n, "direction": "insufficient_points",
                "slope": None, "x_range": None, "y_range": None,
                "evidence": "series=%s n=%d; 点数不足" % (name, n)}
    rows = sorted(rows, key=lambda r: r["x"]) if all(r["x"] is not None for r in rows) else rows
    ys = [r["y"] for r in rows if r["y"] is not None]
    if len(ys) < 2:
        return {"series": name, "n": n, "direction": "insufficient_points",
                "slope": None, "x_range": None, "y_range": None,
                "evidence": "series=%s 缺少可用 y 值" % name}
    y0, y1 = ys[0], ys[-1]
    x0, x1 = rows[0]["x"], rows[-1]["x"]
    if x0 is not None and x1 is not None and x1 != x0:
        slope = (y1 - y0) / (x1 - x0)
    else:
        slope = None
    y_range = max(ys) - min(ys)
    thr = max(1e-12, abs(y_range) * 0.1)
    if abs(y1 - y0) <= thr:
        direction = "plateau"
    elif y1 > y0:
        direction = "rise"
    else:
        direction = "fall"
    # plateau inside series: last third span small relative to total range
    plateau_x = None
    if len(ys) >= 6 and y_range > 0:
        third = len(ys) // 3
        tail = ys[-third:]
        if max(tail) - min(tail) <= 0.2 * y_range:
            plateau_x = rows[-third]["x"]
    return {"series": name, "n": n, "direction": direction,
            "slope": slope, "x_range": [x0, x1], "y_range": [min(ys), max(ys)],
            "y_change": y1 - y0, "plateau_from_x": plateau_x,
            "evidence": "series=%s n=%d x=[%s,%s] y=[%s,%s] fields=%s" % (name, n, x0, x1, min(ys), max(ys), ",".join(fields))}


def _strings(v):
    v = v if isinstance(v, list) else []
    return [str(x) for x in v if isinstance(x, str) and x.strip()]


def _plan_sections(cfg, anomalies, causes, verification, coverage, repeat, skipped, z_thr, abs_thr, no_data=False):
    """Proposed follow-up experiment, its basis/risks and the confirmations still open.

    Everything here is a proposal derived from the input.  Nothing is executed,
    and inputs the data does not provide are marked 待确认 instead of invented.
    """
    plan_cfg = cfg.get("experiment_plan") if isinstance(cfg.get("experiment_plan"), dict) else {}
    risk_cfg = cfg.get("basis_and_risks") if isinstance(cfg.get("basis_and_risks"), dict) else {}
    tested = [c for c in causes if c.get("evidence_strength") in ("high", "medium", "low")]
    targets = [a["record_id"] for a in anomalies]
    hypotheses = _strings(plan_cfg.get("hypotheses"))
    if not hypotheses:
        if no_data:
            hypotheses = ["待确认：没有可用数值记录，先补齐数据后再提出可检验假设"]
        elif tested:
            hypotheses = ["验证假设：%s（当前证据强度 %s，尚待独立重复）" % (c["cause"], c["evidence_strength"]) for c in tested]
        else:
            hypotheses = ["待确认：现有数据不足以形成可检验的原因假设，先完成原始记录与字段核对"]
    missing = [label for key, label in (("variables", "自变量与因变量"), ("parameters", "实验参数"),
                                        ("resources", "仪器、试剂、样本量与机时")) if not plan_cfg.get(key)]
    parameters = plan_cfg.get("parameters")
    if not isinstance(parameters, (dict, list)):
        parameters = {"anomaly_z": z_thr, "anomaly_abs": abs_thr, "repeat_count": "待确认"}
    plan = {
        "status": "not_proposed_no_data" if no_data else "proposed_not_executed",
        "hypotheses": hypotheses,
        "variables": plan_cfg.get("variables") or ["待确认：输入未给出实验因子与测量指标"],
        "controls": plan_cfg.get("controls") or ["同批次、同通道、同孔位的未处理对照与空白（按实际实验确定）"],
        "steps": _strings(plan_cfg.get("steps")) or [v["step"] for v in verification[:2]] + [
            "对异常对象与对照做独立重复测量并保留全部原始读数"],
        "parameters": parameters,
        "resources": plan_cfg.get("resources") or ["待确认：输入未提供仪器、试剂、样本量与机时信息"],
        "readout_criteria": plan_cfg.get("readout_criteria") or [
            "异常是否在独立重复中复现；|稳健 z| 是否超过 %s" % z_thr],
        "targets": targets,
        "missing_inputs": missing,
    }
    basis = ["数据集 %s（版本 %s，%d 条记录、%d 个序列）" % (
        coverage.get("dataset_name") or "unspecified", coverage.get("version"),
        coverage.get("n_records", 0), coverage.get("n_series", 0))]
    basis.append("异常对象：" + ("、".join(targets) if targets else "未检出超阈值异常点"))
    basis.extend(_strings(risk_cfg.get("basis")))
    risks = _strings(risk_cfg.get("risks"))
    if no_data:
        risks.append("没有可用数值记录，任何方案都缺少数据依据")
    if not repeat.get("available"):
        risks.append("未提供重复测量，无法判断异常是否可复现")
    if skipped:
        risks.append("%d 条记录缺少可用数值，未参与统计" % skipped)
    if not tested and not no_data:
        risks.append("原因假设缺少支持证据，归因尚未成立")
    risks.append("后续实验为建议，未经安全、伦理、设备与专家确认，不得直接执行")
    basis_risks = {
        "basis": basis,
        "risks": risks,
        "anomaly_handling": _strings(risk_cfg.get("anomaly_handling")) or [
            "先核对原始记录、单位与字段版本，排除录入错误",
            "按复核步骤做独立重复与同批次对照",
            "仍异常则单列报告并保留原始读数，不静默剔除"],
        "status": "derived_from_input_not_executed",
    }
    confirmations = []
    kinds = set()
    for c in (cfg.get("confirmations") if isinstance(cfg.get("confirmations"), list) else []):
        if isinstance(c, dict) and (c.get("item") or c.get("text")):
            kind = str(c.get("kind") or "other")
            kinds.add(kind)
            confirmations.append({"item": str(c.get("item") or c.get("text")), "kind": kind,
                                  "status": "confirmed" if c.get("confirmed") is True else "unconfirmed"})
    for kind, text in (("safety", "安全：新增实验涉及的试剂与操作需通过安全审核"),
                       ("ethics", "伦理：涉及人体或动物样本时需伦理审批"),
                       ("equipment", "设备可用性：所需仪器与机时未在输入中说明"),
                       ("expert", "专家确认：原因假设与实验设计需领域专家复核")):
        if kind not in kinds:
            confirmations.append({"item": text, "kind": kind, "status": "unconfirmed"})
    return plan, basis_risks, confirmations


def build(cfg, material_id="case.json"):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    case_id = cfg.get("case_id") or "unknown"
    ds = cfg.get("dataset") if isinstance(cfg.get("dataset"), dict) else {}
    fields_cfg = ds.get("fields") if isinstance(ds.get("fields"), dict) else {}
    xkey = fields_cfg.get("x") or cfg.get("x_field") or "x"
    ykey = fields_cfg.get("y") or cfg.get("y_field") or "y"
    records = ds.get("records") if isinstance(ds.get("records"), list) else cfg.get("records")
    records = records if isinstance(records, list) else []
    thr_cfg = cfg.get("thresholds") if isinstance(cfg.get("thresholds"), dict) else {}
    abs_thr = _num(thr_cfg.get("anomaly_abs"))
    z_thr = _num(thr_cfg.get("anomaly_z"))
    if z_thr is None:
        z_thr = 3.5
    dev_basis = str(thr_cfg.get("anomaly_basis") or "value").strip().lower()
    if dev_basis not in DEVIATION_BASIS:
        dev_basis = "value"
    group_field = str(thr_cfg.get("reference_group_field") or "")
    repeat = cfg.get("repeat_design") if isinstance(cfg.get("repeat_design"), dict) else {}
    limits = []
    clean = []
    skipped = 0
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            skipped += 1
            continue
        x = _num(rec.get(xkey, rec.get("x")))
        y = _num(rec.get(ykey, rec.get("y")))
        rid = rec.get("id") or rec.get("record_id") or "rec-%d" % (i + 1)
        if y is None:
            skipped += 1
            continue
        clean.append({"id": str(rid), "series": _series_of(rec), "x": x, "y": y, "rec": rec,
                      "residual": None, "reference_n": 0,
                      "raw": {k: rec.get(k) for k in (xkey, ykey) if k in rec}})
    if skipped:
        limits.append("%d 条记录缺少可用数值 y，未参与统计（保留原始行数=%d）" % (skipped, len(records)))
    coverage = {"n_records": len(clean), "n_series": 0,
                "fields": [xkey, ykey],
                "checks_performed": ["series_trend", "robust_z_anomaly_within_series", "threshold_value_check"],
                "dataset_name": ds.get("name") or cfg.get("dataset_name") or "",
                "version": str(cfg.get("version") or ds.get("version") or "unspecified")}
    method = {"anomaly": "robust median/MAD z within each series (MAD=0: sample std); series with fewer than %d points use pooled statistics" % MIN_SERIES_POINTS,
              "deviation_basis": dev_basis,
              "reference_group_field": group_field or None,
              "trend": "first-last slope with 10% range plateau rule",
              "thresholds": {"anomaly_z": z_thr, "anomaly_abs": abs_thr}}
    if not clean:
        verification = [{"step": "核对数据文件、字段映射与版本后重新分析", "evidence_ref": "空数据集"}]
        causes = [{"cause": "待核实：没有可用数值记录，无法归因", "evidence_strength": "insufficient",
                   "support": "当前无可用数值", "exclude": "不适用"}]
        plan, basis_risks, confirmations = _plan_sections(
            cfg, [], causes, verification, coverage, repeat, skipped, z_thr, abs_thr, no_data=True)
        return {
            "case_id": case_id,
            "result": {
                "summary": "没有可用的数值记录，无法判断趋势或异常。",
                "trends": [], "anomalies": [], "possible_causes": [],
                "verification_steps": verification,
                "next_steps": [{"step": "补齐原始记录或修正字段映射", "rationale": "当前无可用数值"}],
                "coverage": coverage, "limits": limits, "analysis_method": method,
                "experiment_plan": plan, "basis_and_risks": basis_risks, "confirmations": confirmations,
            },
            "evidence": [{"material_id": material_id, "supports": "配置与记录来自输入文件；无可用数值记录"}],
            "status": {"code": "unable_to_determine", "reason": "no usable numeric records"},
            "uncertainties": ["未分析：缺少可用的 y 值"],
        }
    groups = {}
    for r in clean:
        groups.setdefault(r["series"], []).append(r)
    for rows in groups.values():
        if all(r["x"] is not None for r in rows):
            rows.sort(key=lambda r: r["x"])
    trends = [_summarize_series(k, v, [xkey, ykey]) for k, v in sorted(groups.items())]
    coverage["n_series"] = len(trends)
    # replicate basis: deviation from the other records sharing reference group and x
    if dev_basis == "replicate":
        buckets = {}
        for r in clean:
            if r["x"] is not None:
                buckets.setdefault((_group_of(r["rec"], group_field), r["x"]), []).append(r["y"])
        for r in clean:
            vals = list(buckets.get((_group_of(r["rec"], group_field), r["x"]), [])) if r["x"] is not None else []
            if len(vals) > MIN_REPLICATES:
                vals.remove(r["y"])
                r["residual"] = r["y"] - _median(vals)
                r["reference_n"] = len(vals)
        counts = {}
        for r in clean:
            if r["residual"] is not None:
                key = ("replicate", _group_of(r["rec"], group_field))
                counts[key] = counts.get(key, 0) + 1
        for r in clean:
            key = ("replicate", _group_of(r["rec"], group_field))
            if r["residual"] is not None and counts.get(key, 0) >= MIN_SERIES_POINTS:
                r["stat"], r["stat_value"] = key, r["residual"]
                continue
            r["residual"], r["reference_n"] = None, 0
    for r in clean:
        if "stat" not in r:
            r["stat"], r["stat_value"] = ("value", r["series"]), r["y"]
    members = {}
    for r in clean:
        members.setdefault(r["stat"], []).append(r["stat_value"])
    pooled = {}
    for key, vals in members.items():
        pooled.setdefault(key[0], []).extend(vals)
    stats = {}
    weak = []
    for key, vals in members.items():
        if len(vals) >= MIN_SERIES_POINTS:
            stats[key] = _robust(vals) + ("replicate_group" if key[0] == "replicate" else "series",)
        else:
            stats[key] = _robust(pooled[key[0]]) + ("pooled",)
            if key[0] == "value":
                weak.append(key[1])
    if weak:
        limits.append("序列 %s 的可用点数少于 %d，异常统计量回退为全体记录的合并值" % (",".join(sorted(weak)), MIN_SERIES_POINTS))
    anomalies = []
    for r in clean:
        med, mad, scale, stat_basis = stats[r["stat"]]
        dev = r["stat_value"] - med
        z = (0.6745 * dev / mad) if mad else (dev / scale if scale else 0.0)
        by_abs = abs_thr is not None and abs(dev) > abs_thr
        by_z = abs(z) > z_thr
        if not (by_abs or by_z):
            continue
        used = "replicate" if r["stat"][0] == "replicate" else "value"
        dev_name = "|y - replicate_median|" if used == "replicate" else "|y - series_median|"
        if by_abs and not by_z:
            rule = dev_name + " > anomaly_abs"
        elif by_z and not by_abs:
            rule = "robust |z| > anomaly_z"
        else:
            rule = "robust |z| > anomaly_z or " + dev_name + " > anomaly_abs"
        thr_used = abs_thr if by_abs else z_thr
        n_ref = r["reference_n"] if used == "replicate" else len(members[r["stat"]])
        anomalies.append({
            "record_id": r["id"], "series": r["series"], "x": r["x"], "y": r["y"],
            "deviation": dev, "deviation_basis": used,
            "robust_median": med, "mad": mad, "z": z,
            "stat_basis": stat_basis, "reference_n": n_ref,
            "reference_value": (r["y"] - r["residual"]) if used == "replicate" else med,
            "rule": rule, "threshold": thr_used,
            "evidence": "record=%s series=%s x=%s y=%s deviation=%s basis=%s reference=%s(n=%d) median=%s MAD=%s z=%.3f threshold=%s material=%s" % (
                r["id"], r["series"], r["x"], r["y"], dev, used, stat_basis, n_ref, med, mad, z, thr_used, material_id)})
    candidates = cfg.get("candidates") if isinstance(cfg.get("candidates"), list) else []
    causes = []
    for c in candidates:
        if not isinstance(c, dict):
            continue
        cause = c.get("cause") or c.get("name") or ""
        if not cause:
            continue
        causes.append({"cause": cause,
                       "evidence_strength": c.get("evidence_strength") or c.get("strength") or "low",
                       "support": c.get("support") or c.get("evidence") or "待补充支持证据",
                       "exclude": c.get("exclude") or c.get("excludes") or "未提供排除证据"})
    # strongest evidence first; entries with the same strength keep their input order
    strength_rank = {"high": 0, "medium": 1, "low": 2, "insufficient": 3}
    causes.sort(key=lambda c: strength_rank.get(str(c["evidence_strength"]).strip().lower(), len(strength_rank)))
    if not causes:
        causes = [{"cause": "待核实：缺少仪器日志、批次映射或原始记录，无法归因",
                   "evidence_strength": "insufficient",
                   "support": "当前输入只含数值记录与字段；异常位置=" + (",".join(a["record_id"] for a in anomalies) or "未检出超阈值点"),
                   "exclude": "不能排除样本混样、仪器漂移、操作差异或记录错误"}]
    verification = []
    if anomalies:
        verification.append({"step": "回看异常点原始记录与字段版本，确认不是录入/单位错误", "evidence_ref": ",".join(a["record_id"] for a in anomalies)})
        verification.append({"step": "核对同批次/同通道/同孔位对照与空白，检查仪器日志", "evidence_ref": "阈值=%s" % z_thr})
    else:
        verification.append({"step": "确认阈值设置与字段单位；未见超阈值异常不代表数据无异常", "evidence_ref": "阈值 z=%s" % z_thr})
    verification.append({"step": "核对数据文件、字段含义和版本标识", "evidence_ref": material_id})
    next_steps = []
    if anomalies:
        next_steps.append({"step": "对异常点设置独立重复测量与同批次对照，确认是否可复现", "rationale": "当前为单次观察，不能区分随机波动与系统性原因"})
    if len(groups) < 2 or any(t["n"] < 3 for t in trends):
        next_steps.append({"step": "增加重复与样本量（跨批次/通道）", "rationale": "当前序列点数不足，趋势与离散度不稳定"})
    if not repeat.get("available"):
        next_steps.append({"step": "若需验证原因假设，设计有针对性的对照实验或重复实验", "rationale": "输入未提供重复测量记录，不能声称已验证"})
    if not next_steps:
        next_steps.append({"step": "在独立批次中复核当前趋势并保留原始记录", "rationale": "避免单批次的偶然性"})
    summary = "分析 %d 条记录、%d 个序列：%d 个超阈值异常点。" % (len(clean), len(trends), len(anomalies))
    if anomalies:
        summary += " 异常位置：" + "、".join(a["record_id"] for a in anomalies[:5]) + "。"
    summary += " 异常按各序列自身的稳健中位数/MAD 判定；可能原因均为待核实假设，详见 verification_steps 与 next_steps。"
    uncertainties = []
    if limits:
        uncertainties.extend(limits)
    if not causes or all(c["evidence_strength"] == "insufficient" for c in causes):
        uncertainties.append("可能原因缺少支持证据，未作归因")
    if not repeat.get("available"):
        uncertainties.append("未提供重复测量；不能确认异常是否可复现")
    if any(t["n"] < 3 for t in trends):
        uncertainties.append("部分序列点数少于 3，趋势判断不稳定")
    uncertainties.append("experiment_plan 为依据现有数据提出的建议，未执行，且未经安全、伦理、设备与专家确认")
    plan, basis_risks, confirmations = _plan_sections(
        cfg, anomalies, causes, verification, coverage, repeat, skipped, z_thr, abs_thr)
    if skipped:
        status = {"code": "partial",
                  "reason": "analyzed %d records; %d records skipped for missing numeric y" % (len(clean), skipped)}
    else:
        status = {"code": "success", "reason": "analyzed %d records" % len(clean)}
    return {
        "case_id": case_id,
        "result": {"summary": summary, "trends": trends, "anomalies": anomalies,
                   "possible_causes": causes, "verification_steps": verification,
                   "next_steps": next_steps, "coverage": coverage, "limits": limits,
                   "analysis_method": method,
                   "experiment_plan": plan, "basis_and_risks": basis_risks, "confirmations": confirmations},
        "evidence": [{"material_id": material_id,
                      "supports": "数据集 %s（字段 %s/%s、版本 %s、%d 条记录）及配置中的候选原因/阈值" % (
                          coverage["dataset_name"] or "unspecified", xkey, ykey, coverage["version"], len(records))}],
        "status": status,
        "uncertainties": uncertainties,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--out", default="")
    ap.add_argument("--analysis-only", action="store_true")
    args = ap.parse_args(argv)
    try:
        with open(args.config, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        result = build(cfg, material_id=os.path.basename(args.config))
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
