#!/usr/bin/env python
"""Rule-based scientific data cleaning pipeline (no imputation).

Usage:
    python scripts/run_cleaning.py --input <input_dir> --output <output_dir>

Reads the data dictionary / QC rules / work order (via case.json and files in
the input directory), snapshots every raw input file, cleans every readable
table with a rule-driven, auditable procedure, and writes cleaned tables,
row-level audit logs, field-level issue lists, a data-quality report, rules,
a run log, and result.json bound to the case output_contract.

Key guarantees:
  * missing / not-tested / below-detection / true zero are kept distinct;
  * invalid or missing source values are never imputed or replaced by estimates;
  * physical bounds (min/max) invalidate out-of-range values (audited);
  * IQR and MAD outliers are flagged only, never silently dropped;
  * duplicates are removed by rule key (or declared key columns) after
    NFKC/case/space/underscore normalization; the first row is kept and every
    removed row plus conflicts is recorded;
  * unit conversions are linear (factor, offset) and recorded with enough
    information to reverse the arithmetic; original raw files are snapshotted;
  * report numbers are re-checked against the written cleaned CSV files.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import sci_core as sc  # noqa: E402

MAX_SNAPSHOT_BYTES = 20 * 1024 * 1024


class Trace:
    def __init__(self, out_dir: Path):
        self.jsonl = out_dir / "trace.jsonl"
        self.md = out_dir / "trace.md"
        self.steps = []
        self.jsonl.write_text("", encoding="utf-8")
        self._md = open(self.md, "w", encoding="utf-8", newline="\n")
        self._md.write("# 清洗执行轨迹 (trace)\n\n")
        self._md.flush()

    def add(self, phase, action, tool, inputs, observation, output="", status="ok", **extra):
        rec = {"seq": len(self.steps) + 1, "timestamp_utc": sc.utc_now(), "phase": phase, "action": action,
               "tool": tool, "status": status, "inputs": inputs, "observation": observation,
               "output": output, **extra}
        self.steps.append(rec)
        with open(self.jsonl, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(sc._json_safe(rec), ensure_ascii=False, allow_nan=False) + "\n")
        self._md.write(f"## {rec['seq']}. {action}\n\n- 阶段: {phase}\n- 工具: {tool}\n- 状态: {status}\n"
                       f"- 输入: {json.dumps(sc._json_safe(inputs), ensure_ascii=False)}\n"
                       f"- 观察: {observation}\n- 输出: {output}\n\n")
        self._md.flush()
        return rec

    def close(self):
        self._md.close()


def _safe_name(s, index):
    raw = str(s)
    for ext in (".csv", ".tsv", ".xlsx", ".xls", ".json", ".db", ".sqlite", ".sqlite3"):
        if raw.lower().endswith(ext):
            raw = raw[: -len(ext)]
            break
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._-") or "table"
    return f"{index:02d}_{base}"


def snapshot_inputs(input_dir: Path, output_dir: Path, trace: Trace):
    dest_root = output_dir / "source_snapshot"
    dest_root.mkdir(parents=True, exist_ok=True)
    manifest = []
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file() or p.name.startswith(".") or "__pycache__" in p.parts:
            continue
        try:
            p.resolve().relative_to(output_dir.resolve())
            continue  # never copy the output directory into itself
        except ValueError:
            pass
        rel = p.relative_to(input_dir).as_posix()
        entry = {"path": rel, "size": p.stat().st_size, "sha256": sc.sha256_file(p),
                 "snapshot": None, "copied": False}
        if p.stat().st_size <= MAX_SNAPSHOT_BYTES:
            dest = dest_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
            entry["snapshot"] = dest.relative_to(output_dir).as_posix()
            entry["copied"] = True
        else:
            entry["note"] = f"not copied: size {p.stat().st_size} exceeds {MAX_SNAPSHOT_BYTES} bytes"
        manifest.append(entry)
    sc.write_json(output_dir / "snapshot_manifest.json",
                  {"n_files": len(manifest), "n_copied": sum(m["copied"] for m in manifest), "files": manifest})
    trace.add("snapshot", "复制输入原始快照并记录 sha256", "shutil.copy2 + sha256",
              {"input_dir": str(input_dir)},
              f"输入 {len(manifest)} 个文件，已复制 {sum(m['copied'] for m in manifest)} 个到 source_snapshot/。",
              output="source_snapshot/ + snapshot_manifest.json")
    return manifest


def field_rows(label, res):
    sm = res["summary"]
    specs = res["field_rules"]
    actions = sm.get("per_column_actions", {})
    rows, issues = [], []
    for c in sm["columns"]:
        miss = sm["missing"].get(c, {})
        outl = sm["outliers"]["columns"].get(c, {})
        conv = sm["conversions"].get(c, {})
        acts = actions.get(c, {})
        spec = specs.get(c, {})
        row = {
            "table": label, "column": c,
            "declared_type": spec.get("declared_type", spec.get("type")), "resolved_type": spec.get("type"),
            "inferred_type": spec.get("inferred_type", False),
            "unit": spec.get("unit"), "target_unit": spec.get("target_unit"),
            "n_total": sm["n_rows_out"],
            "n_missing": miss.get("n_missing", 0), "missing_rate": miss.get("missing_rate"),
            "n_missing_token": miss.get("n_missing_token", 0),
            "n_not_tested": miss.get("n_not_tested", 0),
            "n_below_detection_limit": miss.get("n_below_detection_limit", 0),
            "n_invalid_to_null": miss.get("n_invalid_to_null", 0),
            "n_outliers_iqr": outl.get("n_outliers_iqr", 0),
            "n_outliers_mad": outl.get("n_outliers_mad", 0),
            "n_unit_converted": conv.get("n_converted", acts.get("unit_converted", 0)),
            "n_format_normalized": acts.get("format_normalized", 0),
            "n_invalid_reasons": miss.get("invalid_reasons", {}),
            "rules_applied": {k: v for k, v in spec.items() if k not in ("description",)},
        }
        rows.append(row)
        impact_bits = []
        miss_true = row["n_missing_token"] + row["n_not_tested"] + row["n_below_detection_limit"]
        inv_reasons = miss.get("invalid_reasons", {})
        n_unknown_unit = sum(v for k, v in inv_reasons.items()
                             if str(k).startswith("unknown unit") or str(k).startswith("incompatible units"))
        n_out_of_range = sum(v for k, v in inv_reasons.items()
                             if str(k).startswith("below hard lower bound") or str(k).startswith("above hard upper bound"))
        n_other_invalid = max(0, row["n_invalid_to_null"] - n_unknown_unit - n_out_of_range)
        if miss_true > 0 or (row["n_missing"] > 0 and row["n_invalid_to_null"] == 0):
            issues.append({
                "table": label, "column": c, "category": "missing",
                "n_affected": miss_true if miss_true > 0 else row["n_missing"],
                "action": "set null; no imputation",
                "detail": (f"missing_rate={row['missing_rate']}; missing_token={row['n_missing_token']}; "
                           f"not_tested={row['n_not_tested']}; below_detection_limit={row['n_below_detection_limit']}; "
                           f"invalid_to_null={row['n_invalid_to_null']}"),
                "impact": "这些单元格为空，但仍保留在清洗表中；下游分析需按缺失处理。",
                "evidence": "row-level audit CSV (action=missing_set_null)",
            })
        if n_unknown_unit > 0:
            issues.append({
                "table": label, "column": c, "category": "unknown_unit",
                "n_affected": n_unknown_unit,
                "action": "set null; unknown/incompatible unit not guessed",
                "detail": f"invalid_reasons={ {k: v for k, v in inv_reasons.items() if 'unit' in str(k)} }",
                "impact": "未知或不兼容单位未猜测换算系数，原值保留在 source_snapshot 与审计日志中待人工确认。",
                "evidence": "row-level audit CSV (rule_id=R-UNIT-UNKNOWN)",
            })
        if n_out_of_range > 0:
            issues.append({
                "table": label, "column": c, "category": "out_of_range",
                "n_affected": n_out_of_range,
                "action": "set null; physical bound violation",
                "detail": f"invalid_reasons={ {k: v for k, v in inv_reasons.items() if 'bound' in str(k)} }",
                "impact": "违反声明物理上下限的值已置空，原值保留在 source_snapshot 与审计日志。",
                "evidence": "row-level audit CSV (rule_id=R-QC-MIN/R-QC-MAX)",
            })
        if n_other_invalid > 0:
            issues.append({
                "table": label, "column": c, "category": "invalid_value",
                "n_affected": n_other_invalid,
                "action": "set null; unparseable or disallowed value",
                "detail": f"invalid_reasons={ {k: v for k, v in inv_reasons.items() if 'unit' not in str(k) and 'bound' not in str(k)} }",
                "impact": "无法解析或不在允许集合内的值已置空并保留原因，未进行插补。",
                "evidence": "row-level audit CSV (action=invalid_to_null)",
            })
        if row["n_outliers_iqr"] > 0 or row["n_outliers_mad"] > 0:
            th = outl.get("thresholds") or {}
            issues.append({
                "table": label, "column": c, "category": "outlier",
                "n_affected": max(row["n_outliers_iqr"], row["n_outliers_mad"]),
                "action": "flag only; retained in cleaned table",
                "detail": (f"IQR outliers={row['n_outliers_iqr']} (thresholds {th}); "
                           f"MAD outliers={row['n_outliers_mad']}; method={sm['outliers']['method']}"),
                "impact": "清洗表未删除这些行；下游分析如需稳健统计请自行复核或加权。",
                "evidence": (f"outlier source rows (first 50): {outl.get('rows', [])[:50]}; "
                             f"iqr_rows={outl.get('iqr_rows', [])[:50]}; mad_rows={outl.get('mad_rows', [])[:50]}"),
            })
        n_iv_conv = acts.get("interval_unit_converted", 0)
        if row["n_unit_converted"] + n_iv_conv > 0:
            issues.append({
                "table": label, "column": c, "category": "unit_conversion",
                "n_affected": row["n_unit_converted"] + n_iv_conv,
                "action": f"convert to {conv.get('to_unit')} with recorded factor/offset",
                "detail": f"from_units={conv.get('from_units')}; interval_converted={n_iv_conv}; examples={conv.get('examples')}",
                "impact": "数值按线性换算写入清洗表（区间值两端点换算并记于审计）；原值与因子保留在审计日志，可反算。",
                "evidence": "audit CSV (action=unit_converted/interval_unit_converted; factor/offset columns)",
            })
        n_iv_pres = acts.get("interval_preserved", 0)
        if row["n_format_normalized"] + n_iv_pres > 0:
            issues.append({
                "table": label, "column": c, "category": "format",
                "n_affected": row["n_format_normalized"] + n_iv_pres,
                "action": "normalize numeric/date/text representation; keep rules in audit",
                "detail": f"numeric parsing, ISO date normalization, whitespace/Unicode normalization; interval_preserved={n_iv_pres}",
                "impact": "清洗表值语义不变；原始字符串保留在 source_snapshot 与审计日志。",
                "evidence": "audit CSV (action=format_normalized/interval_preserved)",
            })
    dup = sm["duplicates"]
    if dup.get("n_duplicate_rows_removed", 0) > 0 or dup.get("n_rejected_merges", 0) > 0:
        issues.append({
            "table": label, "column": ",".join(dup.get("key_columns", [])),
            "category": "duplicate",
            "n_affected": dup.get("n_duplicate_rows_removed", 0) + dup.get("n_rejected_merges", 0),
            "action": "remove duplicate-key rows (rules) or retain conflicting auto-key candidates",
            "detail": (f"key_columns={dup.get('key_columns')}; key_source={dup.get('key_source')}; "
                       f"normalization={dup.get('normalization')}; groups={dup.get('n_duplicate_groups')}; "
                       f"rejected_merges={dup.get('n_rejected_merges', 0)}; conflicts={dup.get('n_conflict_groups')}; "
                       f"incomplete_key_rows={dup.get('incomplete_key_rows')}"),
            "impact": "删除行/保留候选及其源行号记录在 duplicates CSV 与审计日志；冲突字段需人工复核。",
            "evidence": "audit CSV (action=duplicate_removed/merge_rejected_conflict); tables/duplicates_*.csv",
        })
    if dup.get("n_conflict_groups", 0) > 0:
        issues.append({
            "table": label, "column": ",".join(dup.get("key_columns", [])),
            "category": "unresolved_conflict",
            "n_affected": dup.get("n_conflict_groups", 0),
            "action": "flag conflicting duplicate/candidate groups for manual adjudication",
            "detail": f"conflicts={dup.get('conflicts', [])[:10]}; rejected_merges={dup.get('rejected_merges', [])[:10]}",
            "impact": "同键行存在非键字段数值或条件冲突，工具不替代科学裁决，已列出供人工确认。",
            "evidence": "audit CSV / tables/duplicates_*.csv / data_quality_report.json",
        })
    return rows, issues


def roundtrip_checks(res):
    ok = fail = 0
    failures, checked = [], []
    for a in res.get("audit", []):
        act = a.get("action")
        if act not in ("unit_converted", "interval_unit_converted"):
            continue
        if "factor" not in a or "offset" not in a:
            continue
        fac, off = float(a["factor"]), float(a["offset"])
        if fac == 0:
            fail += 1
            failures.append({"source_row": a.get("source_row"), "column": a.get("column"), "reason": "zero factor"})
            continue
        if act == "interval_unit_converted":
            iv = sc.parse_interval(str(a.get("original", "")))
            m = re.match(r"^\[\s*([^,\]]+)\s*,\s*([^\]]+)\s*\]$", str(a.get("cleaned", "")))
            if not iv or not m:
                fail += 1
                failures.append({"source_row": a.get("source_row"), "column": a.get("column"),
                                 "reason": "interval could not be parsed for roundtrip", "original": a.get("original")})
                continue
            orig_lo, orig_hi = (iv[0], iv[1]) if iv[0] <= iv[1] else (iv[1], iv[0])
            c_lo, c_hi = float(m.group(1)), float(m.group(2))
            b_lo, b_hi = (c_lo - off) / fac, (c_hi - off) / fac
            if b_lo > b_hi:
                b_lo, b_hi = b_hi, b_lo
            tol = 1e-6 * max(1.0, abs(orig_lo), abs(orig_hi))
            err = max(abs(b_lo - orig_lo), abs(b_hi - orig_hi))
            passed = err <= tol
            ok += int(passed)
            fail += int(not passed)
            if len(checked) < 100:
                checked.append({"source_row": a.get("source_row"), "column": a.get("column"),
                                "original": a.get("original"), "cleaned": a.get("cleaned"),
                                "factor": fac, "offset": off, "back_converted": [b_lo, b_hi],
                                "abs_error": err, "passed": passed})
            if not passed and len(failures) < 50:
                failures.append({"source_row": a.get("source_row"), "column": a.get("column"),
                                 "original": a.get("original"), "cleaned": a.get("cleaned"),
                                 "back_converted": [b_lo, b_hi], "abs_error": err})
            continue
        q = sc.split_quantity(str(a.get("original", "")))
        orig_num = q[0] if q else sc.parse_number(a.get("original"))
        if orig_num is None or a.get("cleaned") is None:
            fail += 1
            failures.append({"source_row": a.get("source_row"), "column": a.get("column"),
                             "reason": "original or cleaned value could not be parsed", "original": a.get("original")})
            continue
        back = (float(a["cleaned"]) - off) / fac
        tol = 1e-6 * max(1.0, abs(orig_num))
        passed = abs(back - orig_num) <= tol
        ok += int(passed)
        fail += int(not passed)
        if len(checked) < 100:
            checked.append({"source_row": a.get("source_row"), "column": a.get("column"),
                            "original": a.get("original"), "cleaned": a.get("cleaned"),
                            "factor": fac, "offset": off, "back_converted": back,
                            "abs_error": abs(back - orig_num), "passed": passed})
        if not passed and len(failures) < 50:
            failures.append({"source_row": a.get("source_row"), "column": a.get("column"),
                             "original": a.get("original"), "cleaned": a.get("cleaned"),
                             "back_converted": back, "abs_error": abs(back - orig_num)})
    return {"method": "orig = (cleaned - offset) / factor from the audit record",
            "n_checked": ok + fail, "n_passed": ok, "n_failed": fail,
            "passed": fail == 0, "examples": checked, "failures": failures}


def verify_audit_references_raw(cleaned_records, output_dir: Path, manifest: list, row_offset: int = 2):
    """Verify every audit source_row references an in-bounds raw row, cell value, and snapshot."""
    if not cleaned_records:
        return False, "no cleaned tables to verify"
    snap_by_path = {m["path"]: m for m in manifest}
    n_audit_rows = 0
    mismatches = []
    for rec in cleaned_records:
        label = rec["label"]
        source_rel = rec["source_rel"]
        raw_df = rec["raw_df"]
        res = rec["res"]
        audit_path = rec["audit_path"]
        snap_entry = snap_by_path.get(source_rel)
        if not snap_entry:
            mismatches.append({"table": label, "problem": f"missing snapshot manifest entry for {source_rel}"})
        elif snap_entry.get("copied") and not (output_dir / snap_entry["snapshot"]).exists():
            mismatches.append({"table": label, "problem": f"missing snapshot file {snap_entry['snapshot']}"})
        audit_list = res.get("audit", [])
        try:
            adf = sc.read_csv_table(audit_path) if audit_path.exists() else pd.DataFrame()
            if len(adf) != len(audit_list):
                mismatches.append({"table": label, "problem": f"audit CSV rows={len(adf)} != memory={len(audit_list)}"})
        except Exception as exc:
            mismatches.append({"table": label, "problem": f"audit CSV unreadable: {exc}"})
        used = set()
        col_map = {sc._norm_column_name(c, used): idx for idx, c in enumerate(raw_df.columns)}
        n_in = len(raw_df)
        for a in audit_list:
            n_audit_rows += 1
            sr = a.get("source_row")
            if not isinstance(sr, int) or sr < row_offset or sr >= row_offset + n_in:
                mismatches.append({"table": label, "source_row": sr, "problem": f"out-of-bounds source_row (n_in={n_in})"})
                continue
            col = a.get("column")
            if col == "__row__":
                continue
            if col not in col_map:
                mismatches.append({"table": label, "source_row": sr, "column": col, "problem": "column missing from raw table"})
                continue
            raw_val = raw_df.iloc[sr - row_offset, col_map[col]]
            if sc.norm_cell_text(raw_val) != sc.norm_cell_text(a.get("original")):
                mismatches.append({
                    "table": label, "source_row": sr, "column": col,
                    "raw": sc.norm_cell_text(raw_val), "audit_original": sc.norm_cell_text(a.get("original")),
                    "problem": "audit original differs from raw table cell",
                })
    passed = len(mismatches) == 0
    detail = (f"verified {n_audit_rows} audit rows across {len(cleaned_records)} table(s) against raw cells and snapshot"
              if passed else f"{len(mismatches)} mismatch(es): {mismatches[:10]}")
    return passed, detail


def check_written_consistency(res, cleaned_path: Path):
    """Re-read the written cleaned CSV and confirm row/missing counts match summary."""
    out = {"file": cleaned_path.name, "checks": [], "passed": True}
    try:
        df2 = sc.read_csv_table(cleaned_path)
    except Exception as exc:
        out["checks"].append({"check": "cleaned_csv_readable", "passed": False, "detail": str(exc)})
        out["passed"] = False
        return out
    sm = res["summary"]
    out["checks"].append({"check": "n_rows_match", "passed": len(df2) == sm["n_rows_out"],
                          "detail": f"file={len(df2)} summary={sm['n_rows_out']}"})
    out["checks"].append({"check": "columns_match", "passed": list(df2.columns) == sm["columns"],
                          "detail": "" if list(df2.columns) == sm["columns"] else
                          f"file={list(df2.columns)} summary={sm['columns']}"})
    mism = []
    for c in sm["columns"]:
        if c not in df2.columns:
            mism.append({"column": c, "problem": "missing column"})
            continue
        n_miss = sum(1 for v in df2[c].tolist() if sc.norm_cell_text(v) == "")
        expected = int(sm["missing"].get(c, {}).get("n_missing", 0))
        if n_miss != expected:
            mism.append({"column": c, "n_missing_file": n_miss, "n_missing_summary": expected})
    out["checks"].append({"check": "missing_counts_match_cleaned_file", "passed": not mism,
                          "detail": mism[:50]})
    out["passed"] = all(c["passed"] for c in out["checks"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Rule-based scientific data cleaning pipeline (no imputation)")
    ap.add_argument("--input", "-i", required=True)
    ap.add_argument("--output", "-o", required=True)
    args = ap.parse_args(argv)
    input_dir = Path(args.input).resolve()
    output_dir = Path(args.output).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "tables").mkdir(exist_ok=True)
    trace = Trace(output_dir)
    warnings, errors, limitations = [], [], []
    validation = {"checks": [], "passed": None}

    def add_check(name, passed, detail=""):
        validation["checks"].append({"check": name, "passed": bool(passed), "detail": detail})

    try:
        case, task_md = sc.load_case(input_dir)
    except Exception as exc:
        case, task_md = {}, ""
        errors.append(f"could not load case.json/task.md: {exc}")
    if not case.get("case_id") and not case.get("id"):
        case["case_id"] = input_dir.name
    try:
        inv = sc.inventory(input_dir)
    except Exception as exc:
        inv = []
        errors.append(f"inventory failed: {exc}")
    sc.write_csv(output_dir / "tables" / "inventory.csv", pd.DataFrame(inv))
    trace.add("inventory", "清点输入文件（大小、类型、sha256）", "sci_core.inventory",
              {"input_dir": str(input_dir)}, f"发现 {len(inv)} 个输入数据/文档文件（case/task 除外）。",
              output="tables/inventory.csv")
    manifest = snapshot_inputs(input_dir, output_dir, trace)

    rules, globals_, rule_warnings = sc.load_rules(case, input_dir)
    warnings.extend(rule_warnings)
    pk = globals_.get("primary_key")
    pk_cols = [pk] if isinstance(pk, str) else (list(pk) if isinstance(pk, list) else None)
    trace.add("rules", "读取数据字典、QC 规则与工单", "sci_core.load_rules",
              {"case_keys": sorted(case.keys())},
              f"识别 {len(rules)} 个字段规则；主键提示 {pk_cols}；警告 {len(rule_warnings)} 条。",
              output="rules_effective.json")

    tables = [t for t in sc.discover_tables(input_dir) if t.get("df") is not None]
    if not tables:
        limitations.append("输入目录中没有可读数据表。")
        errors.append("no readable table found")
    all_rows, all_issues, tables_meta = [], [], []
    cleaned_summaries, cleaned_records, consistency, roundtrips, duplicate_evidence = [], [], [], [], []
    unmatched_rules = []
    used_columns = set()

    for i, t in enumerate(tables):
        label = sc.label_of(t)
        df = t["df"]
        safe = _safe_name(label.rsplit("/", 1)[-1], i)
        if df.empty or len(df.columns) == 0:
            limitations.append(f"{label}: 空表或无可识别列，未清洗，保留原样快照。")
            trace.add("clean", "检查空表", "pandas", {"table": label}, "空表，跳过清洗。", status="warning")
            continue
        try:
            res = sc.clean_table(df, field_rules=rules, primary_key_cols=pk_cols, source=label)
        except Exception as exc:
            errors.append(f"cleaning failed for {label}: {exc}")
            trace.add("clean", "清洗数据", "sci_core.clean_table", {"table": label}, f"失败：{exc}", status="error")
            continue
        cleaned = res["cleaned"]
        used_columns.update(cleaned.columns)
        cleaned_path = output_dir / "tables" / f"cleaned_{safe}.csv"
        audit_path = output_dir / "tables" / f"audit_{safe}.csv"
        sc.write_csv(cleaned_path, cleaned)
        sc.write_csv(audit_path, pd.DataFrame(res.get("audit", [])))
        rows, issues = field_rows(label, res)
        all_rows.extend(rows)
        all_issues.extend(issues)
        dup_groups = res["summary"]["duplicates"].get("groups", [])
        if dup_groups:
            gdf = pd.DataFrame([{
                "key": g.get("key"), "kept_source_row": g.get("kept_source_row"),
                "removed_source_rows": ",".join(str(x) for x in g.get("removed_source_rows", [])),
                "n_rows": g.get("n_rows"), "conflict": g.get("conflict"),
            } for g in dup_groups])
            sc.write_csv(output_dir / "tables" / f"duplicates_{safe}.csv", gdf)
        duplicate_evidence.append({"table": label, "path": f"tables/duplicates_{safe}.csv" if dup_groups else None,
                                   "n_groups_total": res["summary"]["duplicates"].get("n_duplicate_groups", 0),
                                   "groups_listed": len(dup_groups)})
        cons = check_written_consistency(res, cleaned_path)
        cons["table"] = label
        if not cons["passed"]:
            warnings.append(f"{label}: cleaned CSV consistency check failed")
        consistency.append(cons)
        rt = roundtrip_checks(res)
        rt["table"] = label
        roundtrips.append(rt)
        tables_meta.append({"table": label, "cleaned_path": f"tables/cleaned_{safe}.csv",
                            "audit_path": f"tables/audit_{safe}.csv",
                            "n_rows_in": res["summary"]["n_rows_in"],
                            "n_rows_out": res["summary"]["n_rows_out"],
                            "n_columns": len(cleaned.columns),
                            "sha256_cleaned": sc.sha256_file(cleaned_path),
                            "sha256_audit": sc.sha256_file(audit_path)})
        cleaned_summaries.append({"label": label, "summary": res["summary"],
                                  "field_rules": res["field_rules"]})
        cleaned_records.append({"label": label, "source_rel": t["source"], "raw_df": df,
                                "res": res, "audit_path": audit_path})
        trace.add("clean", "按规则清洗并写出行级审计（不插补）", "sci_core.clean_table",
                  {"table": label, "n_rows_in": len(df), "n_columns": len(df.columns)},
                  (f"{label}: {res['summary']['n_rows_in']} -> {res['summary']['n_rows_out']} 行；"
                   f"重复键删除 {res['summary']['n_rows_removed_duplicates']} 行；"
                   f"不插补；缺失/invalid 置空、离群值仅标记、单位与格式换算留痕。"),
                  output=f"tables/cleaned_{safe}.csv; tables/audit_{safe}.csv")
        trace.add("verify", "复读清洗 CSV 核对行数/缺失数", "check_written_consistency",
                  {"table": label}, "一致" if cons["passed"] else "存在不一致，已警告",
                  output="data_quality_report.json", status="ok" if cons["passed"] else "warning")

    if rules:
        used_norm = {re.sub(r"\s+", "", str(c)).casefold() for c in used_columns}
        matched_rule_keys = {spec.get("rule_key") for s in cleaned_summaries
                             for spec in s["field_rules"].values() if spec.get("rule_key")}
        for k in rules:
            if k not in matched_rule_keys and re.sub(r"\s+", "", str(k)).casefold() not in used_norm:
                unmatched_rules.append(k)
        if unmatched_rules:
            warnings.append("rules for columns not present in any cleaned table: " + ", ".join(map(str, unmatched_rules[:20])))
    rule_catalog = {
        "R-MISS-EMPTY": "Empty cell -> null (no imputation)",
        "R-MISS-TOKEN": "Declared/standard missing token (NA/-999/etc.) -> null (no imputation)",
        "R-MISS-NT": "Not-tested token (未检测/未测) -> null, distinct from 0 and <LOD",
        "R-MISS-LOD": "Below-detection-limit token (<LOD/BDL/未检出) -> null, distinct from 0",
        "R-PARSE-NUM": "Unparseable numeric string -> null + audit",
        "R-PARSE-DATE": "Unparseable date string -> null + audit",
        "R-UNIT-CONV": "Linear unit conversion (y = factor * x + offset) with reversible audit",
        "R-UNIT-INTERVAL": "Interval range endpoints converted via linear unit conversion; scalar cell kept null",
        "R-UNIT-UNKNOWN": "Unknown or incompatible unit -> null without guessing conversion factor",
        "R-FMT-NUM": "Numeric representation normalized / unit suffix stripped",
        "R-FMT-INTERVAL": "Interval range preserved in audit; scalar numeric cell kept null",
        "R-FMT-DATE": "Date normalized to ISO 8601",
        "R-FMT-CAT": "Category canonicalized to declared allowed value",
        "R-FMT-TEXT": "Whitespace/Unicode NFKC normalization",
        "R-QC-MIN": "Value below declared physical hard lower bound -> null",
        "R-QC-MAX": "Value above declared physical hard upper bound -> null",
        "R-QC-ENUM": "Value outside declared allowed value set -> null",
        "R-DUP-KEY": "Duplicate key row removed (first in original order retained)",
        "R-DUP-CONFLICT": "Auto-key duplicate candidate with differing values retained for human confirmation",
    }
    effective_rules = {"globals": sc._json_safe(globals_), "fields": sc._json_safe(rules), "rule_catalog": rule_catalog}
    sc.write_json(output_dir / "rules_effective.json", effective_rules)
    dict_rows = []
    for s in cleaned_summaries:
        for c, spec in s["field_rules"].items():
            dict_rows.append({"table": s["label"], "column": c, "type": spec.get("type"),
                              "unit": spec.get("unit"), "target_unit": spec.get("target_unit"),
                              "min": spec.get("min"), "max": spec.get("max"),
                              "allowed": spec.get("allowed"), "primary_key": spec.get("primary_key"),
                              "missing_codes": spec.get("missing_codes"), "description": spec.get("description")})
    sc.write_csv(output_dir / "tables" / "data_dictionary_effective.csv", pd.DataFrame(dict_rows))
    sc.write_csv(output_dir / "tables" / "dq_field_summary.csv", pd.DataFrame(all_rows))
    sc.write_csv(output_dir / "tables" / "field_issues.csv", pd.DataFrame(all_issues))

    dup_all = [s["summary"]["duplicates"] for s in cleaned_summaries]
    conversions_all = {}
    for s in cleaned_summaries:
        for c, conv in s["summary"]["conversions"].items():
            conversions_all[f"{s['label']}::{c}"] = conv
    import importlib
    lib_versions = {}
    for name in ("numpy", "pandas", "scipy"):
        try:
            mod = importlib.import_module(name)
            lib_versions[name] = getattr(mod, "__version__", "unknown")
        except Exception:
            lib_versions[name] = None
    run_config = {
        "tool": "run_cleaning.py", "core_version": sc.VERSION, "python": sys.version.split()[0],
        "libraries": lib_versions,
        "argv": {"input": str(input_dir), "output": str(output_dir)},
        "rules_sources": {"case_keys": sorted(case.keys()), "fields": len(rules), "globals": sorted(globals_.keys())},
        "options": {"imputation": "none", "dedupe": True, "outlier_action": "flag_only",
                    "row_offset": 2, "random_seed": None, "deterministic": True},
        "input_files": inv, "snapshot_manifest": "snapshot_manifest.json",
        "started_utc": trace.steps[0]["timestamp_utc"] if trace.steps else sc.utc_now(),
        "finished_utc": sc.utc_now(),
    }
    sc.write_json(output_dir / "config.json", run_config)

    passed_consistency = all(c["passed"] for c in consistency) if consistency else False
    passed_roundtrip = all(r["passed"] for r in roundtrips) if roundtrips else True
    report = {
        "schema": "cleaning-quality-report/1.0",
        "case_id": case.get("case_id") or case.get("id") or input_dir.name,
        "generated_utc": sc.utc_now(),
        "scope": {"n_tables_read": len(tables), "n_tables_cleaned": len(tables_meta),
                  "n_fields": len(all_rows), "n_issue_rows": len(all_issues)},
        "summary": {
            "n_rows_in": sum(s["summary"]["n_rows_in"] for s in cleaned_summaries),
            "n_rows_out": sum(s["summary"]["n_rows_out"] for s in cleaned_summaries),
            "n_rows_removed_duplicates": sum(s["summary"]["n_rows_removed_duplicates"] for s in cleaned_summaries),
            "imputation": "none", "not_imputed": True,
            "note": "清洗保持源级粒度；未生成任何人造个体记录或总体推断。",
        },
        "guarantees": {
            "zero_vs_missing": "0 保留为 0；缺失标记/未检测/低于检出限分别置空并记录原因",
            "no_imputation": True,
            "outliers": "IQR 与 MAD 仅标记，不删除；物理上下限越界则置空并审计",
            "duplicates": "按规则主键（缺省自动 id 类列，否则全列精确）规范化后分组，保留首行并记录冲突",
            "units": "线性换算以 factor/offset 记录，可反算；原文件快照保留",
            "report_consistency": "报告缺失计数由复读清洗 CSV 校验",
        },
        "tables": tables_meta,
        "fields": all_rows,
        "issues": all_issues,
        "duplicates": {"tables": duplicate_evidence, "summaries": dup_all},
        "unit_conversions": conversions_all,
        "roundtrip_checks": roundtrips,
        "consistency_checks": consistency,
        "unmatched_rules": unmatched_rules,
        "limitations": [
            "输入为已发表汇总表的转录，并非原始实验记录；不推断总体统计量，也不补造个体数据。",
            "缺失/invalid 源值一律置空、不插补；下游若需插补须另行声明假设并单独评估。",
            "离群值标记采用样本内 IQR/MAD 诊断，不代表总体分布结论。",
            "规则未覆盖的字段按类型推断与缺失标记规范化；推断类型见 data_dictionary_effective.csv，需人工复核。",
        ],
        "reproduce": f"python scripts/run_cleaning.py --input {input_dir} --output {output_dir}",
    }
    sc.write_json(output_dir / "data_quality_report.json", report)

    lines = [f"# 数据质量与清洗报告（case: {report['case_id']}）\n",
             "## 1. 口径与五类处理\n",
             "- 缺失：空格/NA/-999 等缺失标记、未检测(NT)、低于检出限(<LOD)分类置空；真值 0 保留；**从不插补**。",
             "- 异常：规则 min/max 物理硬边界越界置空；IQR 与 MAD 仅标记不删除；全部留痕。",
             "- 重复：按声明的真实主键（未声明时自动 id 类列，否则全列精确）在 NFKC+大小写+空格/下划线规范化后分组；保留原顺序首行，记录删除行与冲突字段。",
             "- 格式与单位：数值科学计数法/单位后缀、ISO 日期、Unicode/空白规范化；单位线性换算记录 factor/offset，可反算；原始文件整体快照。",
             "- 质量报告：字段级问题清单 (`field_issues.csv`)、DQ 汇总 (`dq_field_summary.csv`)、数字与清洗 CSV 一致性复检。\n",
             "## 2. 清洗总览\n",
             f"- 表数：{report['scope']['n_tables_cleaned']}；字段数 {report['scope']['n_fields']}；"
             f"行数 {report['summary']['n_rows_in']} → {report['summary']['n_rows_out']}；"
             f"重复键删除 {report['summary']['n_rows_removed_duplicates']} 行；插补：none。\n",
             "| 表 | 行数(入→出) | 列数 | 清洗表 | 审计 |", "|---|---|---|---|---|"]
    for m in tables_meta:
        lines.append(f"| {m['table']} | {m['n_rows_in']}→{m['n_rows_out']} | {m['n_columns']} | `{m['cleaned_path']}` | `{m['audit_path']}` |")
    lines.append("")
    lines.append("## 3. 字段级摘要\n")
    lines.append("| 表 | 字段 | n | 缺失 | 缺失率 | 缺失标记 | 未检测 | <LOD | invalid→空 | IQR离群 | MAD离群 | 单位换算 | 格式规范化 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in all_rows:
        mr = "" if r["missing_rate"] is None else f"{r['missing_rate']:.4f}"
        lines.append(f"| {r['table']} | {r['column']} | {r['n_total']} | {r['n_missing']} | {mr} | "
                     f"{r['n_missing_token']} | {r['n_not_tested']} | {r['n_below_detection_limit']} | "
                     f"{r['n_invalid_to_null']} | {r['n_outliers_iqr']} | {r['n_outliers_mad']} | "
                     f"{r['n_unit_converted']} | {r['n_format_normalized']} |")
    lines.append("")
    lines.append("## 4. 字段级问题清单与动作\n")
    if all_issues:
        lines.append("| 表 | 字段 | 类别 | 影响数 | 处理动作 | 详情 |")
        lines.append("|---|---|---|---|---|---|")
        for it in all_issues:
            lines.append(f"| {it['table']} | {it['column']} | {it['category']} | {it['n_affected']} | "
                         f"{it['action']} | {str(it['detail'])[:240]} |")
    else:
        lines.append("- 未发现需要记录的缺失/异常/重复/换算问题。")
    lines.append("")
    lines.append("## 5. 重复、单位换算与可逆性\n")
    for s in cleaned_summaries:
        d = s["summary"]["duplicates"]
        lines.append(f"- `{s['label']}`: 键 {d.get('key_columns')} (来源 {d.get('key_source')}); "
                     f"重复组 {d.get('n_duplicate_groups', 0)}，冲突组 {d.get('n_conflict_groups', 0)}，删除 {d.get('n_duplicate_rows_removed', 0)} 行，"
                     f"不完整键行 {d.get('incomplete_key_rows', 0)}；保留策略：{d.get('keep_rule')}。")
    for rt in roundtrips:
        lines.append(f"- 反算校验 `{rt['table']}`: 检查 {rt['n_checked']} 条，通过 {rt['n_passed']}，失败 {rt['n_failed']}。")
    lines.append("")
    lines.append("## 6. 一致性自检（复读清洗 CSV）\n")
    for c in consistency:
        lines.append(f"- `{c['table']}`: {'通过' if c['passed'] else '失败'} — " +
                     "; ".join(f"{k['check']}={k['passed']}" for k in c["checks"]))
    lines.append("\n## 7. 证据与复现\n")
    lines.append("- 原始快照：`source_snapshot/` + `snapshot_manifest.json`（每个输入文件 sha256）。")
    lines.append("- 执行代码与环境：`code/` + `environment.json`；入口 `scripts/run_cleaning.py`。")
    lines.append("- 规则：`rules_effective.json`、`tables/data_dictionary_effective.csv`。")
    lines.append("- 行级审计：`tables/audit_*.csv`；重复组：`tables/duplicates_*.csv`；问题清单：`tables/field_issues.csv`。")
    lines.append("- 配置与依赖：`config.json`；执行轨迹：`trace.jsonl` / `trace.md`。")
    lines.append(f"- 复现：`{report['reproduce']}`")
    if warnings:
        lines.append(f"- 警告：{warnings}")
    if errors:
        lines.append(f"- 错误：{errors}")
    lines.append("")
    lines.append("## 8. 限制\n")
    for l in report["limitations"]:
        lines.append(f"- {l}")
    sc.write_text(output_dir / "report.md", "\n".join(lines) + "\n")
    trace.add("report", "写出字段级 DQ 报告与复现证据", "run_cleaning.py",
              {"n_fields": len(all_rows), "n_issues": len(all_issues)},
              "data_quality_report.json/.md 与 tables/*.csv 已写出。", output="report.md")

    # validation
    add_check("case_loaded", bool(case), "case.json/task.json")
    add_check("snapshot_written", (output_dir / "snapshot_manifest.json").exists())
    add_check("tables_found", len(tables) > 0, f"{len(tables)} readable tables")
    add_check("cleaned_tables_written", len(tables_meta) > 0, f"{len(tables_meta)} cleaned tables")
    add_check("audit_files_written", all((output_dir / m["audit_path"]).exists() for m in tables_meta))
    add_check("field_issues_written", (output_dir / "tables" / "field_issues.csv").exists())
    add_check("rules_recorded", (output_dir / "rules_effective.json").exists())
    add_check("dq_report_written", (output_dir / "data_quality_report.json").exists())
    add_check("report_written", (output_dir / "report.md").exists())
    add_check("no_imputation", not any(s["summary"].get("imputation") != "none" for s in cleaned_summaries))
    add_check("cleaned_csv_consistency", passed_consistency, f"{sum(c['passed'] for c in consistency)}/{len(consistency)}")
    add_check("unit_roundtrip", passed_roundtrip,
              f"{sum(r['n_passed'] for r in roundtrips)} passed / {sum(r['n_failed'] for r in roundtrips)} failed")
    audit_ref_ok, audit_ref_detail = verify_audit_references_raw(cleaned_records, output_dir, manifest)
    add_check("audit_source_rows_reference_raw", audit_ref_ok, audit_ref_detail)
    validation["passed"] = all(c["passed"] for c in validation["checks"])
    validation["n_pass"] = sum(1 for c in validation["checks"] if c["passed"])
    validation["n_fail"] = sum(1 for c in validation["checks"] if not c["passed"]) + len(errors)

    files = {}
    files["result.json"] = {"description": "结构化清洗结果（output_contract 绑定）"}
    files["report.md"] = {"description": "数据质量与清洗报告"}
    for rel in ("data_quality_report.json", "data_quality_report.md", "rules_effective.json", "config.json",
                "snapshot_manifest.json", "trace.jsonl", "trace.md", "tables/inventory.csv",
                "tables/data_dictionary_effective.csv", "tables/field_issues.csv",
                "tables/dq_field_summary.csv"):
        if (output_dir / rel).exists():
            files[rel] = {"description": "清洗证据/规则/报告", "bytes": (output_dir / rel).stat().st_size}
    for d in duplicate_evidence:
        p = d.get("path")
        if p and (output_dir / p).exists():
            files[p] = {"description": "重复组与冲突证据", "bytes": (output_dir / p).stat().st_size}
    for m in tables_meta:
        for k, desc in (("cleaned_path", "清洗后数据"), ("audit_path", "行级审计日志")):
            if (output_dir / m[k]).exists():
                files[m[k]] = {"description": desc, "bytes": (output_dir / m[k]).stat().st_size}
    try:
        code_dir = output_dir / "code"
        code_dir.mkdir(parents=True, exist_ok=True)
        for p in sorted(HERE.glob("*.py")):
            dest = code_dir / p.name
            shutil.copy2(p, dest)
            files[f"code/{p.name}"] = {"description": "执行代码快照（复现用）", "bytes": dest.stat().st_size}
        env = {"python": sys.version.split()[0], "pandas": pd.__version__,
               "entrypoint": "scripts/run_cleaning.py",
               "parameters": {"deterministic": True}}
        sc.write_json(output_dir / "environment.json", env)
        files["environment.json"] = {"description": "运行环境与入口版本信息", "bytes": (output_dir / "environment.json").stat().st_size}
    except Exception as exc:
        warnings.append(f"code/environment snapshot incomplete: {exc}")

    payload = {
        "summary": (f"按规则清洗 {len(tables_meta)} 张表（{len(all_rows)} 个字段）："
                    f"{sum(s['summary']['n_rows_in'] for s in cleaned_summaries)} → "
                    f"{sum(s['summary']['n_rows_out'] for s in cleaned_summaries)} 行，"
                    f"重复键删除 {sum(s['summary']['n_rows_removed_duplicates'] for s in cleaned_summaries)} 行；"
                    f"缺失/invalid 置空且不插补，离群值仅标记；字段级问题 {len(all_issues)} 条；"
                    f"清洗 CSV 一致性与单位反算校验 {'通过' if passed_consistency and passed_roundtrip else '存在失败'}。"),
        "dataset": {"input_dir": str(input_dir), "n_tables": len(tables),
                    "tables": [sc.label_of(t) for t in tables]},
        "data_profile": {"tables": tables_meta, "fields": all_rows,
                         "data_dictionary": "tables/data_dictionary_effective.csv"},
        "cleaned_data": {"tables": tables_meta, "imputation": "none",
                         "note": "逐表清洗结果，保留原始行粒度与键；未插补。"},
        "missing_values": {s["label"]: s["summary"]["missing"] for s in cleaned_summaries},
        "outliers": {s["label"]: s["summary"]["outliers"] for s in cleaned_summaries},
        "duplicates": {"tables": duplicate_evidence, "summaries": dup_all},
        "unit_conversion": {"conversions": conversions_all, "roundtrip": roundtrips},
        "format_conversion": {s["label"]: {k: v for k, v in s["summary"]["format_normalizations"].items()}
                              for s in cleaned_summaries},
        "data_quality_report": {"path": "data_quality_report.json", "markdown": "report.md",
                                "field_issues": "tables/field_issues.csv",
                                "n_fields": len(all_rows), "n_issues": len(all_issues),
                                "consistency_passed": passed_consistency,
                                "scope": report["scope"], "summary": report["summary"],
                                "guarantees": report["guarantees"]},
        "cleaning_log": {"trace_jsonl": "trace.jsonl", "trace_md": "trace.md",
                         "audit_files": [m["audit_path"] for m in tables_meta],
                         "duplicate_files": [d["path"] for d in duplicate_evidence if d.get("path")],
                         "snapshot": "snapshot_manifest.json", "n_events": len(trace.steps) + 1},
        "rules": effective_rules,
        "pipeline": {"steps": ["inventory", "snapshot", "load_rules", "discover_tables", "clean_table",
                               "audit", "field_issues", "consistency_check", "roundtrip_check",
                               "dq_report", "self_validation"],
                     "command": report["reproduce"], "deterministic": True},
        "field_mapping": {
            "columns": {
                r["table"] + "::" + r["column"]: {
                    "mapped": not r["inferred_type"],
                    "declared_type": r["declared_type"],
                    "resolved_type": r["resolved_type"],
                    "unit": r["unit"],
                    "target_unit": r["target_unit"],
                }
                for r in all_rows
            },
            "unmapped_columns": [r["table"] + "::" + r["column"] for r in all_rows if r["inferred_type"]],
            "unmatched_rules": unmatched_rules,
        },
        "validation": validation,
        "limitations": report["limitations"],
        "uncertainty": report["limitations"] + ([f"规则未匹配到列: {unmatched_rules}"] if unmatched_rules else []),
        "error_handling": {"errors": errors, "warnings": warnings, "partial": bool(errors)},
        "sources": inv,
        "snapshot_manifest": "snapshot_manifest.json",
        "files": files,
        "reproduce": report["reproduce"],
    }
    if isinstance(case.get("workorder"), str) or task_md:
        wo = case.get("workorder") if isinstance(case.get("workorder"), str) else ""
        if wo:
            payload["workorder"] = wo[:4000]
    status = "ok" if not errors else ("partial" if tables_meta else "failed")
    result = sc.build_result(case, payload, files=files, sources=inv, status=status,
                             warnings=warnings, errors=errors, limitations=report["limitations"])
    oc, fields = sc.output_contract(case)
    if fields:
        issues = sc.check_contract_fields(result, fields, allow_empty=sc.contract_allow_empty(case))
        validation["checks"].append({"check": "output_contract_fields", "passed": not issues, "detail": issues})
        validation["passed"] = validation["passed"] and not issues
        validation["n_pass"] = sum(1 for c in validation["checks"] if c["passed"])
        validation["n_fail"] = sum(1 for c in validation["checks"] if not c["passed"]) + len(errors)
        result["validation"] = validation
    sc.write_json(output_dir / "result.json", result)
    post = sc.validate_result_basic(output_dir / "result.json",
                                    input_dir / "case.json" if (input_dir / "case.json").exists() else None)
    result.setdefault("validation", {})["post_write"] = post
    sc.write_json(output_dir / "result.json", result)
    trace.add("validate", "本地结果与契约字段自检", "run_cleaning.py validation",
              {"checks": len(validation["checks"])},
              f"预检通过 {sum(1 for c in validation['checks'] if c['passed'])}/{len(validation['checks'])}；"
              f"写后校验 passed={post.get('passed')}；文件已落盘。",
              output="result.json", passed=validation["passed"] and post.get("passed"))
    trace.close()
    # Always exit 0 after writing an honest result.json (status='failed' on input errors).
    return 0


if __name__ == "__main__":
    sys.exit(main())
