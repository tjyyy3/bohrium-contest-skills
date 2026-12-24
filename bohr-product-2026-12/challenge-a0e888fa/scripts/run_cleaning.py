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
            "n_intervals_preserved": miss.get("n_intervals_preserved", 0),
            "n_outliers_iqr": outl.get("n_outliers_iqr", 0),
            "n_outliers_mad": outl.get("n_outliers_mad", 0),
            "n_unit_converted": conv.get("n_converted", acts.get("unit_converted", 0)),
            "n_format_normalized": acts.get("format_normalized", 0),
            "n_invalid_reasons": miss.get("invalid_reasons", {}),
            "rules_applied": {k: v for k, v in spec.items() if k not in ("description",)},
        }
        rows.append(row)
        if row["n_missing"] > 0:
            miss_impact = "这些单元格为空，但仍保留在清洗表中；下游分析需按缺失处理。"
            if row["n_invalid_to_null"] > 0:
                miss_impact += " 部分源值违反硬边界/允许集/解析规则，置空并保留原因。"
            issues.append({
                "table": label, "column": c, "category": "missing",
                "n_affected": row["n_missing"],
                "action": "set null; no imputation",
                "detail": (f"missing_rate={row['missing_rate']}; missing_token={row['n_missing_token']}; "
                           f"not_tested={row['n_not_tested']}; below_detection_limit={row['n_below_detection_limit']}; "
                           f"invalid_to_null={row['n_invalid_to_null']}"),
                "impact": miss_impact,
                "evidence": "row-level audit CSV (action=missing_set_null/invalid_to_null)",
            })
        if row["n_intervals_preserved"] > 0:
            issues.append({
                "table": label, "column": c, "category": "interval",
                "n_affected": row["n_intervals_preserved"],
                "action": "preserve interval without midpoint fabrication",
                "detail": f"n_intervals={row['n_intervals_preserved']}; midpoint_fabricated=false",
                "impact": "区间上下界完整保留（未捏造中点）；单位换算时同步换算上下界。",
                "evidence": "row-level audit CSV (midpoint_fabricated=false)",
            })
        if row["n_outliers_iqr"] > 0 or row["n_outliers_mad"] > 0:
            th = outl.get("thresholds") or {}
            n_flagged_union = len(outl.get("flagged_records", [])) or max(row["n_outliers_iqr"], row["n_outliers_mad"])
            issues.append({
                "table": label, "column": c, "category": "outlier",
                "n_affected": n_flagged_union,
                "action": "flag only; retained in cleaned table",
                "detail": (f"IQR outliers={row['n_outliers_iqr']} (iqr_rows={outl.get('iqr_rows', [])[:20]}); "
                           f"MAD outliers={row['n_outliers_mad']} (mad_rows={outl.get('mad_rows', [])[:20]}); "
                           f"thresholds={th}; method={sm['outliers']['method']}"),
                "impact": "清洗表未删除这些行；下游分析如需稳健统计请自行复核或加权。",
                "evidence": f"outlier source rows union (first 50): {outl.get('rows', [])[:50]}; audit action=outlier_flagged",
            })
        if row["n_unit_converted"] > 0:
            issues.append({
                "table": label, "column": c, "category": "unit_conversion",
                "n_affected": row["n_unit_converted"],
                "action": f"convert to {conv.get('to_unit')} with recorded factor/offset",
                "detail": f"from_units={conv.get('from_units')}; examples={conv.get('examples')}",
                "impact": "数值按线性换算写入清洗表；原值与因子保留在审计日志，可反算。",
                "evidence": "audit CSV (action=unit_converted; factor/offset columns)",
            })
        if row["n_format_normalized"] > 0:
            issues.append({
                "table": label, "column": c, "category": "format",
                "n_affected": row["n_format_normalized"],
                "action": "normalize numeric/date/text representation; keep rules in audit",
                "detail": "numeric parsing, ISO date normalization, whitespace/Unicode normalization",
                "impact": "清洗表值语义不变；原始字符串保留在 source_snapshot 与审计日志。",
                "evidence": "audit CSV (action=format_normalized)",
            })
    dup = sm["duplicates"]
    if dup.get("n_duplicate_rows_removed", 0) > 0 or dup.get("n_conflict_groups", 0) > 0 or dup.get("ambiguous_key_conflicts"):
        n_ambig = len(dup.get("ambiguous_key_conflicts", []))
        issues.append({
            "table": label, "column": ",".join(dup.get("key_columns", [])),
            "category": "duplicate",
            "n_affected": dup.get("n_duplicate_rows_removed", 0) + n_ambig,
            "action": "remove duplicate-key rows; keep first in original order" + ("; retain ambiguous auto-key conflicts" if n_ambig else ""),
            "detail": (f"key_columns={dup.get('key_columns')}; key_source={dup.get('key_source')}; "
                       f"normalization={dup.get('normalization')}; groups={dup.get('n_duplicate_groups')}; "
                       f"conflicts={dup.get('n_conflict_groups')}; ambiguous_retained={n_ambig}; "
                       f"incomplete_key_rows={dup.get('incomplete_key_rows')}"),
            "impact": "删除行及其源行号记录在 duplicate_groups CSV 与审计日志；冲突字段需人工复核。",
            "evidence": "audit CSV (action=duplicate_removed); tables/duplicates_*.csv",
        })
    return rows, issues


def _cells_equal(a, b) -> bool:
    sa, sb = sc.norm_cell_text(a), sc.norm_cell_text(b)
    if sa == "" and sb == "":
        return True
    if sa == sb:
        return True
    na, nb = sc.parse_number(sa), sc.parse_number(sb)
    if na is not None and nb is not None:
        return abs(na - nb) <= 1e-9 * max(1.0, abs(na), abs(nb))
    return False


def roundtrip_checks(res, cleaned_path: Path | None = None, audit_path: Path | None = None):
    ok = fail = 0
    failures, checked = [], []
    cleaned_df = None
    if cleaned_path is not None and cleaned_path.exists():
        try:
            cleaned_df = sc.read_csv_table(cleaned_path)
        except Exception:
            cleaned_df = None
    kept_map = {int(sr): idx for idx, sr in enumerate(res.get("kept_source_rows", []))}
    audit_source = res.get("audit", [])
    if audit_path is not None and audit_path.exists():
        try:
            adf = sc.read_csv_table(audit_path)
            if not adf.empty:
                audit_source = adf.to_dict(orient="records")
        except Exception:
            pass
    for a in audit_source:
        if a.get("action") != "unit_converted":
            continue
        fac_raw = a.get("factor")
        off_raw = a.get("offset")
        if fac_raw in (None, "") or off_raw in (None, ""):
            continue
        try:
            fac, off = float(fac_raw), float(off_raw)
        except (TypeError, ValueError):
            fail += 1
            failures.append({"source_row": a.get("source_row"), "column": a.get("column"),
                             "reason": "non-numeric factor/offset"})
            continue
        if fac == 0:
            fail += 1
            failures.append({"source_row": a.get("source_row"), "column": a.get("column"), "reason": "zero factor"})
            continue
        sr = int(float(a["source_row"])) if a.get("source_row") not in (None, "") else None
        col = a.get("column")
        orig_iv = sc.parse_interval(str(a.get("original", "")))
        clean_iv = sc.parse_interval(str(a.get("cleaned", "")))
        if orig_iv is not None and clean_iv is not None:
            fac_hi = float(a["factor_high"]) if a.get("factor_high") not in (None, "") else fac
            off_hi = float(a["offset_high"]) if a.get("offset_high") not in (None, "") else off
            back_lo = (clean_iv["low"] - off) / fac
            back_hi = (clean_iv["high"] - off_hi) / fac_hi
            err_lo = abs(back_lo - orig_iv["low"])
            err_hi = abs(back_hi - orig_iv["high"])
            tol_lo = 1e-6 * max(1.0, abs(orig_iv["low"]))
            tol_hi = 1e-6 * max(1.0, abs(orig_iv["high"]))
            file_match = True
            if cleaned_df is not None and sr in kept_map and col in cleaned_df.columns:
                file_iv = sc.parse_interval(str(cleaned_df.iloc[kept_map[sr]][col]))
                file_match = (file_iv is not None and abs(file_iv["low"] - clean_iv["low"]) <= 1e-6 * max(1.0, abs(clean_iv["low"]))
                              and abs(file_iv["high"] - clean_iv["high"]) <= 1e-6 * max(1.0, abs(clean_iv["high"])))
            passed = err_lo <= tol_lo and err_hi <= tol_hi and file_match
            ok += int(passed)
            fail += int(not passed)
            rec = {"source_row": sr, "column": col, "kind": "interval",
                   "original": a.get("original"), "cleaned": a.get("cleaned"),
                   "factor": fac, "offset": off, "back_converted": [back_lo, back_hi],
                   "abs_error": max(err_lo, err_hi), "file_match": file_match, "passed": passed}
            if len(checked) < 100:
                checked.append(rec)
            if not passed and len(failures) < 50:
                failures.append(rec)
            continue
        q = sc.split_quantity(str(a.get("original", "")))
        orig_num = q[0] if q else sc.parse_number(a.get("original"))
        clean_num = sc.parse_number(a.get("cleaned"))
        if orig_num is None or clean_num is None:
            fail += 1
            failures.append({"source_row": sr, "column": col,
                             "reason": "original or cleaned value could not be parsed", "original": a.get("original")})
            continue
        back = (clean_num - off) / fac
        tol = 1e-6 * max(1.0, abs(orig_num))
        file_match = True
        if cleaned_df is not None and sr in kept_map and col in cleaned_df.columns:
            file_num = sc.parse_number(cleaned_df.iloc[kept_map[sr]][col])
            # Only require file match if row was not subsequently invalidated by hard bounds
            if file_num is not None:
                file_match = abs(file_num - clean_num) <= 1e-6 * max(1.0, abs(clean_num))
        passed = abs(back - orig_num) <= tol and file_match
        ok += int(passed)
        fail += int(not passed)
        if len(checked) < 100:
            checked.append({"source_row": sr, "column": col, "kind": "scalar",
                            "original": a.get("original"), "cleaned": a.get("cleaned"),
                            "factor": fac, "offset": off, "back_converted": back,
                            "abs_error": abs(back - orig_num), "file_match": file_match, "passed": passed})
        if not passed and len(failures) < 50:
            failures.append({"source_row": sr, "column": col,
                             "original": a.get("original"), "cleaned": a.get("cleaned"),
                             "back_converted": back, "abs_error": abs(back - orig_num), "file_match": file_match})
    return {"method": "orig = (cleaned - offset) / factor verified from written audit and cleaned CSV (scalar + interval endpoints)",
            "n_checked": ok + fail, "n_passed": ok, "n_failed": fail,
            "passed": fail == 0, "examples": checked, "failures": failures}


def _read_snapshot_table(t_meta: dict, output_dir: Path, input_dir: Path) -> tuple[pd.DataFrame | None, str]:
    rel = t_meta["source"]
    snap_path = output_dir / "source_snapshot" / rel
    src_path = snap_path if snap_path.is_file() else (input_dir / rel)
    origin = "source_snapshot" if snap_path.is_file() else "input_fallback"
    kind = t_meta.get("kind")
    tbl = t_meta.get("table")
    if not src_path.is_file():
        return None, "missing"
    if kind == "text":
        return sc.read_csv_table(src_path), origin
    if kind == "xlsx":
        sheets = sc._read_xlsx(src_path)
        return sheets.get(tbl), origin
    if kind == "sqlite":
        import sqlite3
        con = sqlite3.connect(str(src_path))
        try:
            safe = str(tbl).replace('"', '""')
            cur = con.execute(f'SELECT * FROM "{safe}"')
            cols = sc._unique_columns([d[0] for d in (cur.description or [])])
            rows = cur.fetchall()
            return pd.DataFrame([[("" if v is None else str(v)) for v in r] for r in rows], columns=cols, dtype=object), origin
        finally:
            con.close()
    if kind == "json":
        for item in sc.discover_tables(src_path.parent):
            if item.get("source") == src_path.name and item.get("df") is not None:
                return item["df"], origin
    return None, origin


def verify_audit_against_raw_snapshot(t_meta: dict, res: dict, cleaned_path: Path, audit_path: Path,
                                      output_dir: Path, input_dir: Path, manifest: list[dict]) -> dict:
    """Real cell-level verification of cleaned CSV and audit CSV against raw source_snapshot."""
    label = sc.label_of(t_meta)
    mismatches = []
    manifest_entry = next((m for m in manifest if m["path"] == t_meta["source"]), None)
    snap_ok = True
    if manifest_entry and manifest_entry.get("copied") and manifest_entry.get("snapshot"):
        sp = output_dir / manifest_entry["snapshot"]
        if not sp.is_file() or sc.sha256_file(sp) != manifest_entry["sha256"]:
            snap_ok = False
            mismatches.append({"kind": "snapshot_sha256_mismatch", "path": manifest_entry["snapshot"]})
    raw_df, origin = _read_snapshot_table(t_meta, output_dir, input_dir)
    if raw_df is None:
        return {"table": label, "passed": False, "snapshot_origin": origin, "n_audit_checked": 0,
                "n_cells_checked": 0, "n_mismatches": 1,
                "mismatches": mismatches + [{"kind": "raw_snapshot_unreadable"}]}
    used_cols = set()
    raw_df = raw_df.copy()
    raw_df.columns = [sc._norm_column_name(c, used_cols) for c in raw_df.columns]
    cleaned_df = sc.read_csv_table(cleaned_path)
    audit_df = sc.read_csv_table(audit_path)
    row_offset = 2
    n_raw = len(raw_df)
    kept_rows = [int(x) for x in res.get("kept_source_rows", [])]
    kept_set = set(kept_rows)

    audit_records = audit_df.to_dict(orient="records") if not audit_df.empty else []
    by_cell = {}
    n_audit_checked = 0
    for rec in audit_records:
        n_audit_checked += 1
        try:
            sr = int(float(rec.get("source_row")))
        except (TypeError, ValueError):
            mismatches.append({"kind": "invalid_source_row", "record": rec})
            continue
        raw_idx = sr - row_offset
        if raw_idx < 0 or raw_idx >= n_raw:
            mismatches.append({"kind": "source_row_out_of_bounds", "source_row": sr, "n_raw_rows": n_raw})
            continue
        col = rec.get("column")
        act = rec.get("action")
        if col == "__row__":
            if act == "duplicate_removed" and sr in kept_set:
                mismatches.append({"kind": "removed_row_still_in_kept", "source_row": sr})
            continue
        if col not in raw_df.columns:
            mismatches.append({"kind": "audit_column_not_in_raw", "column": col, "source_row": sr})
            continue
        raw_cell = sc.norm_cell_text(raw_df.iloc[raw_idx][col])
        orig_cell = sc.norm_cell_text(rec.get("original"))
        if raw_cell != orig_cell:
            mismatches.append({"kind": "audit_original_mismatch_raw", "source_row": sr, "column": col,
                               "raw": raw_cell, "audit_original": orig_cell})
        if act != "outlier_flagged":
            by_cell.setdefault((sr, col), []).append(rec)

    n_cells_checked = 0
    if len(cleaned_df) != len(kept_rows):
        mismatches.append({"kind": "kept_rows_length_mismatch", "cleaned_rows": len(cleaned_df), "kept_rows": len(kept_rows)})
    else:
        for out_idx, sr in enumerate(kept_rows):
            raw_idx = sr - row_offset
            if raw_idx < 0 or raw_idx >= n_raw:
                mismatches.append({"kind": "kept_source_row_out_of_bounds", "source_row": sr})
                continue
            for col in cleaned_df.columns:
                n_cells_checked += 1
                clean_val = cleaned_df.iloc[out_idx][col]
                raw_val = raw_df.iloc[raw_idx][col] if col in raw_df.columns else ""
                hist = by_cell.get((sr, col), [])
                if hist:
                    last = hist[-1]
                    if not _cells_equal(clean_val, last.get("cleaned")):
                        mismatches.append({"kind": "cleaned_cell_mismatch_audit", "source_row": sr, "column": col,
                                           "cleaned_csv": clean_val, "audit_cleaned": last.get("cleaned"),
                                           "action": last.get("action")})
                else:
                    if not _cells_equal(clean_val, raw_val):
                        mismatches.append({"kind": "unaudited_cell_change", "source_row": sr, "column": col,
                                           "raw": raw_val, "cleaned_csv": clean_val})

    return {
        "table": label, "snapshot_origin": origin, "snapshot_sha256_ok": snap_ok,
        "n_raw_rows": n_raw, "n_kept_rows": len(kept_rows),
        "n_audit_checked": n_audit_checked, "n_cells_checked": n_cells_checked,
        "n_mismatches": len(mismatches), "mismatches": mismatches[:50],
        "passed": snap_ok and len(mismatches) == 0 and n_cells_checked > 0,
    }


def check_written_consistency(res, cleaned_path: Path, audit_path: Path | None = None):
    """Re-read the written cleaned CSV and audit CSV and confirm counts match summary."""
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
    if audit_path is not None:
        try:
            adf = sc.read_csv_table(audit_path)
            out["checks"].append({"check": "audit_row_count_match", "passed": len(adf) == len(res.get("audit", [])),
                                  "detail": f"file={len(adf)} memory={len(res.get('audit', []))}"})
        except Exception as exc:
            out["checks"].append({"check": "audit_row_count_match", "passed": False, "detail": str(exc)})
    out["passed"] = all(c["passed"] for c in out["checks"])
    return out


def strict_post_write_validation(output_dir: Path, case_path: Path | None = None) -> dict:
    """Strictly verify on-disk result.json, files manifest, DQ report, and status consistency."""
    result_path = output_dir / "result.json"
    basic = sc.validate_result_basic(result_path, case_path)
    checks = list(basic.get("checks", []))
    issues = list(basic.get("issues", []))
    if not basic.get("passed") and not result_path.is_file():
        return basic
    try:
        raw_text = result_path.read_text(encoding="utf-8")
        result = json.loads(raw_text)
    except Exception as exc:
        checks.append({"check": "strict_result_json_parse", "passed": False, "detail": str(exc)})
        issues.append(f"result.json parse failed: {exc}")
        return {"passed": False, "n_pass": 0, "n_fail": len(checks), "n_warn": 0, "issues": issues, "checks": checks}

    # Check all listed files exist and match recorded byte sizes
    files = result.get("files")
    missing_files = []
    size_mismatches = []
    if isinstance(files, dict):
        for rel, meta in files.items():
            p = output_dir / rel
            if not p.is_file():
                missing_files.append(rel)
            elif isinstance(meta, dict) and meta.get("bytes") is not None:
                actual_b = p.stat().st_size
                if actual_b != int(meta["bytes"]):
                    size_mismatches.append({"file": rel, "recorded": meta["bytes"], "actual": actual_b})
    else:
        missing_files.append("<files not a dict>")
    checks.append({"check": "all_listed_files_exist", "passed": not missing_files, "detail": missing_files[:20]})
    if missing_files:
        issues.append(f"missing files: {missing_files[:10]}")
    checks.append({"check": "listed_file_sizes_match", "passed": not size_mismatches, "detail": size_mismatches[:20]})
    if size_mismatches:
        issues.append(f"file size mismatches: {size_mismatches[:5]}")

    # Check supporting JSON artifacts parse cleanly
    for rel in ("data_quality_report.json", "rules_effective.json", "snapshot_manifest.json", "environment.json", "config.json"):
        ok_j, msg_j = sc.validate_json_file(output_dir / rel)
        checks.append({"check": f"json_valid_{rel}", "passed": ok_j, "detail": msg_j})
        if not ok_j:
            issues.append(f"{rel}: {msg_j}")

    # Check DQ report matches result.json
    dqr_path = output_dir / "data_quality_report.json"
    dq_match = True
    dq_detail = ""
    if dqr_path.is_file():
        try:
            dqr = json.loads(dqr_path.read_text(encoding="utf-8"))
            rdq = result.get("data_quality_report") or {}
            if (dqr.get("scope", {}).get("n_fields") != rdq.get("n_fields")
                    or dqr.get("scope", {}).get("n_issue_rows") != rdq.get("n_issues")):
                dq_match = False
                dq_detail = f"dqr={dqr.get('scope')} result={rdq}"
        except Exception as exc:
            dq_match = False
            dq_detail = str(exc)
    checks.append({"check": "dq_report_matches_result", "passed": dq_match, "detail": dq_detail})
    if not dq_match:
        issues.append(f"dq_report mismatch: {dq_detail}")

    # Check zero contradictory status
    status = result.get("status")
    val = result.get("validation") or {}
    errs = result.get("errors") or []
    tables_list = (result.get("cleaned_data") or {}).get("tables") or []
    contradiction = ""
    if status == "ok":
        if errs:
            contradiction = f"status=ok with non-empty errors: {errs[:3]}"
        elif val.get("passed") is not True or int(val.get("n_fail") or 0) != 0:
            contradiction = f"status=ok with validation.passed={val.get('passed')} n_fail={val.get('n_fail')}"
        elif not tables_list:
            contradiction = "status=ok with zero cleaned tables"
    checks.append({"check": "status_validation_consistent", "passed": not contradiction, "detail": contradiction})
    if contradiction:
        issues.append(contradiction)

    # Check no imputation when tables cleaned
    if tables_list:
        imp_ok = (result.get("cleaned_data") or {}).get("imputation") == "none"
        checks.append({"check": "no_imputation_contract", "passed": imp_ok,
                       "detail": str((result.get("cleaned_data") or {}).get("imputation"))})
        if not imp_ok:
            issues.append("imputation is not 'none'")

    n_pass = sum(1 for c in checks if c["passed"])
    n_fail = len(checks) - n_pass
    return {"passed": n_fail == 0, "n_pass": n_pass, "n_fail": n_fail, "n_warn": 0, "issues": issues, "checks": checks}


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
    inv_cols = ["path", "size", "sha256", "suffix", "kind"]
    sc.write_csv(output_dir / "tables" / "inventory.csv", pd.DataFrame(inv, columns=inv_cols))
    trace.add("inventory", "清点输入文件（大小、类型、sha256）", "sci_core.inventory",
              {"input_dir": str(input_dir)}, f"发现 {len(inv)} 个输入数据/文档文件（case/task 除外）。",
              output="tables/inventory.csv")
    manifest = snapshot_inputs(input_dir, output_dir, trace)

    rules, globals_, rule_warnings = sc.load_rules(case, input_dir)
    consumed_rule_files = globals_.pop("_consumed_rule_files", [])
    warnings.extend(rule_warnings)
    pk = globals_.get("primary_key")
    pk_cols = [pk] if isinstance(pk, str) else (list(pk) if isinstance(pk, list) else None)
    trace.add("rules", "读取数据字典、QC 规则与工单", "sci_core.load_rules",
              {"case_keys": sorted(case.keys()), "consumed_rule_files": consumed_rule_files},
              f"识别 {len(rules)} 个字段规则；主键提示 {pk_cols}；警告 {len(rule_warnings)} 条。",
              output="rules_effective.json")

    discovered = sc.discover_tables(input_dir, exclude_files=consumed_rule_files)
    read_failures = [t for t in discovered if t.get("df") is None or t.get("error")]
    for rf in read_failures:
        lbl = sc.label_of(rf)
        msg = f"failed to read table {lbl}: {rf.get('error', 'unknown read error')}"
        errors.append(msg)
        limitations.append(f"{lbl}: 文件读取或解析失败（{rf.get('error', 'corrupt')}），保留原样快照。")
        trace.add("discover", "读取数据表失败", "sci_core.discover_tables", {"table": lbl}, msg, status="error")

    tables = [t for t in discovered if t.get("df") is not None]
    if not tables and not read_failures:
        limitations.append("输入目录中没有可读数据表。")
        errors.append("no readable table found")
    all_rows, all_issues, tables_meta, empty_tables = [], [], [], []
    cleaned_summaries, consistency, roundtrips, audit_verifications, duplicate_evidence = [], [], [], [], []
    unmatched_rules = []
    used_columns = set()

    for i, t in enumerate(tables):
        label = sc.label_of(t)
        df = t["df"]
        safe = _safe_name(label.rsplit("/", 1)[-1], i)
        if df.empty or len(df.columns) == 0:
            empty_tables.append(label)
            limitations.append(f"{label}: 空表或 0 行数据（rows={len(df)}, cols={len(df.columns)}），未生成清洗表，保留原样快照。")
            trace.add("clean", "检查空表", "pandas", {"table": label, "n_rows": len(df), "n_cols": len(df.columns)},
                      "空表或 0 行数据，跳过清洗。", status="warning")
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
        audit_cols = ["source", "source_row", "column", "action", "original", "cleaned", "factor", "offset",
                      "factor_high", "offset_high", "orig_low", "orig_high", "interval_low", "interval_high",
                      "midpoint_fabricated", "reason"]
        adf_out = pd.DataFrame(res.get("audit", []))
        for ac in audit_cols:
            if ac not in adf_out.columns:
                adf_out[ac] = ""
        adf_out = adf_out[audit_cols]
        sc.write_csv(audit_path, adf_out)
        rows, issues = field_rows(label, res)
        all_rows.extend(rows)
        all_issues.extend(issues)
        dup_groups = res["summary"]["duplicates"].get("groups", [])
        dup_rel_path = None
        if dup_groups:
            dup_rel_path = f"tables/duplicates_{safe}.csv"
            gdf = pd.DataFrame([{
                "key": g.get("key"), "kept_source_row": g.get("kept_source_row"),
                "removed_source_rows": ",".join(str(x) for x in g.get("removed_source_rows", [])),
                "retained_conflict_rows": ",".join(str(x) for x in g.get("retained_conflict_rows", [])),
                "n_rows": g.get("n_rows"), "conflict": g.get("conflict"),
            } for g in dup_groups])
            sc.write_csv(output_dir / dup_rel_path, gdf)
        duplicate_evidence.append({"table": label, "path": dup_rel_path,
                                   "n_groups_total": res["summary"]["duplicates"].get("n_duplicate_groups", 0),
                                   "groups_listed": len(dup_groups)})
        cons = check_written_consistency(res, cleaned_path, audit_path)
        cons["table"] = label
        if not cons["passed"]:
            warnings.append(f"{label}: cleaned CSV consistency check failed")
        consistency.append(cons)
        rt = roundtrip_checks(res, cleaned_path, audit_path)
        rt["table"] = label
        if not rt["passed"]:
            warnings.append(f"{label}: unit conversion roundtrip check failed")
        roundtrips.append(rt)
        av = verify_audit_against_raw_snapshot(t, res, cleaned_path, audit_path, output_dir, input_dir, manifest)
        if not av["passed"]:
            warnings.append(f"{label}: raw snapshot audit verification failed ({av['n_mismatches']} mismatches)")
        audit_verifications.append(av)
        tables_meta.append({"table": label, "cleaned_path": f"tables/cleaned_{safe}.csv",
                            "audit_path": f"tables/audit_{safe}.csv",
                            "duplicates_path": dup_rel_path,
                            "n_rows_in": res["summary"]["n_rows_in"],
                            "n_rows_out": res["summary"]["n_rows_out"],
                            "n_columns": len(cleaned.columns),
                            "sha256_cleaned": sc.sha256_file(cleaned_path),
                            "sha256_audit": sc.sha256_file(audit_path)})
        cleaned_summaries.append({"label": label, "summary": res["summary"],
                                  "field_rules": res["field_rules"]})
        trace.add("clean", "按规则清洗并写出行级审计（不插补）", "sci_core.clean_table",
                  {"table": label, "n_rows_in": len(df), "n_columns": len(df.columns)},
                  (f"{label}: {res['summary']['n_rows_in']} -> {res['summary']['n_rows_out']} 行；"
                   f"重复键删除 {res['summary']['n_rows_removed_duplicates']} 行；"
                   f"不插补；缺失/invalid 置空、区间保留无中点捏造、离群值仅标记、单位与格式换算留痕。"),
                  output=f"tables/cleaned_{safe}.csv; tables/audit_{safe}.csv")
        trace.add("verify", "复读清洗 CSV 并逐单元格核对原始快照与审计日志", "verify_audit_against_raw_snapshot",
                  {"table": label},
                  f"consistency={cons['passed']}; roundtrip={rt['passed']}; cell_audit={av['passed']} ({av['n_cells_checked']} cells, {av['n_audit_checked']} audits, {av['n_mismatches']} mismatches)",
                  output="data_quality_report.json",
                  status="ok" if (cons["passed"] and rt["passed"] and av["passed"]) else "warning")

    if empty_tables and not tables_meta and not errors:
        errors.append(f"all discovered tables have 0 data rows: {', '.join(empty_tables)}")
    elif empty_tables and tables_meta:
        warnings.append(f"skipped 0-row tables: {', '.join(empty_tables)}")

    if rules:
        for k in rules:
            if re.sub(r"\s+", "", str(k)).casefold() not in {re.sub(r"\s+", "", str(c)).casefold() for c in used_columns}:
                unmatched_rules.append(k)
        if unmatched_rules:
            warnings.append("rules for columns not present in any cleaned table: " + ", ".join(map(str, unmatched_rules[:20])))
    effective_rules = {"globals": sc._json_safe(globals_), "fields": sc._json_safe(rules)}
    sc.write_json(output_dir / "rules_effective.json", effective_rules)
    dict_rows = []
    for s in cleaned_summaries:
        for c, spec in s["field_rules"].items():
            dict_rows.append({"table": s["label"], "column": c, "type": spec.get("type"),
                              "unit": spec.get("unit"), "target_unit": spec.get("target_unit"),
                              "min": spec.get("min"), "max": spec.get("max"),
                              "allowed": spec.get("allowed"), "primary_key": spec.get("primary_key"),
                              "missing_codes": spec.get("missing_codes"), "description": spec.get("description")})
    dict_cols = ["table", "column", "type", "unit", "target_unit", "min", "max", "allowed", "primary_key", "missing_codes", "description"]
    sc.write_csv(output_dir / "tables" / "data_dictionary_effective.csv", pd.DataFrame(dict_rows, columns=dict_cols))
    dq_cols = ["table", "column", "declared_type", "resolved_type", "inferred_type", "unit", "target_unit",
               "n_total", "n_missing", "missing_rate", "n_missing_token", "n_not_tested",
               "n_below_detection_limit", "n_invalid_to_null", "n_intervals_preserved",
               "n_outliers_iqr", "n_outliers_mad", "n_unit_converted", "n_format_normalized",
               "n_invalid_reasons", "rules_applied"]
    sc.write_csv(output_dir / "tables" / "dq_field_summary.csv", pd.DataFrame(all_rows, columns=dq_cols))
    issue_cols = ["table", "column", "category", "n_affected", "action", "detail", "impact", "evidence"]
    sc.write_csv(output_dir / "tables" / "field_issues.csv", pd.DataFrame(all_issues, columns=issue_cols))

    dup_all = [s["summary"]["duplicates"] for s in cleaned_summaries]
    conversions_all = {}
    intervals_all = {}
    for s in cleaned_summaries:
        for c, conv in s["summary"]["conversions"].items():
            conversions_all[f"{s['label']}::{c}"] = conv
        if s["summary"].get("intervals"):
            intervals_all[s["label"]] = s["summary"]["intervals"]
    import importlib
    import platform
    lib_versions = {}
    for name in ("numpy", "pandas", "scipy", "matplotlib", "openpyxl"):
        try:
            mod = importlib.import_module(name)
            lib_versions[name] = getattr(mod, "__version__", "unknown")
        except Exception:
            lib_versions[name] = None
    run_config = {
        "tool": "run_cleaning.py", "core_version": sc.VERSION, "python": sys.version.split()[0],
        "platform": platform.platform(),
        "libraries": lib_versions,
        "argv": {"input": str(input_dir), "output": str(output_dir)},
        "rules_sources": {"case_keys": sorted(case.keys()), "fields": len(rules),
                          "globals": sorted(globals_.keys()), "consumed_rule_files": consumed_rule_files},
        "options": {"imputation": "none", "dedupe": True, "outlier_action": "flag_only",
                    "intervals": "preserve_without_midpoint", "row_offset": 2,
                    "random_seed": None, "deterministic": True},
        "input_files": inv, "snapshot_manifest": "snapshot_manifest.json",
        "started_utc": trace.steps[0]["timestamp_utc"] if trace.steps else sc.utc_now(),
        "finished_utc": sc.utc_now(),
    }
    sc.write_json(output_dir / "config.json", run_config)

    passed_consistency = all(c["passed"] for c in consistency) if consistency else False
    passed_roundtrip = all(r["passed"] for r in roundtrips) if roundtrips else True
    passed_audit_raw = all(a["passed"] for a in audit_verifications) if audit_verifications else False
    reproduce_cmd = f"python3 -B scripts/run_cleaning.py --input {input_dir} --output {output_dir}"
    report = {
        "schema": "cleaning-quality-report/1.0",
        "case_id": case.get("case_id") or case.get("id") or input_dir.name,
        "generated_utc": sc.utc_now(),
        "scope": {"n_tables_read": len(tables), "n_tables_cleaned": len(tables_meta),
                  "n_read_failures": len(read_failures), "n_empty_tables": len(empty_tables),
                  "n_fields": len(all_rows), "n_issue_rows": len(all_issues)},
        "summary": {
            "n_rows_in": sum(s["summary"]["n_rows_in"] for s in cleaned_summaries),
            "n_rows_out": sum(s["summary"]["n_rows_out"] for s in cleaned_summaries),
            "n_rows_removed_duplicates": sum(s["summary"]["n_rows_removed_duplicates"] for s in cleaned_summaries),
            "imputation": "none", "not_imputed": True,
            "note": "清洗保持源级粒度；未生成任何人造个体记录、区间中点或总体推断。",
        },
        "guarantees": {
            "zero_vs_missing": "0 保留为 0；缺失标记/未检测/低于检出限分别置空并记录原因",
            "no_imputation": True,
            "intervals_preserved": "区间值保留上下界，不捏造中点；单位换算同步转换上下界",
            "outliers": "IQR 与 MAD (0.6745*|x-median|/MAD > 3.5) 仅标记，不删除；物理上下限越界则置空并审计",
            "duplicates": "按规则主键（无明确主键时结合批次/时间/站点等上下文字段并保留冲突行复核）规范化后分组，保留首行并记录冲突",
            "units": "线性换算以 factor/offset 记录，可反算；原文件快照保留",
            "report_consistency": "报告缺失计数与逐单元格审计均由复读清洗 CSV 及 source_snapshot/ 校验",
        },
        "tables": tables_meta,
        "fields": all_rows,
        "issues": all_issues,
        "duplicates": {"tables": duplicate_evidence, "summaries": dup_all},
        "unit_conversions": conversions_all,
        "intervals": intervals_all,
        "roundtrip_checks": roundtrips,
        "consistency_checks": consistency,
        "audit_verifications": audit_verifications,
        "unmatched_rules": unmatched_rules,
        "limitations": limitations + [
            "输入为已发表汇总表的转录，并非原始实验记录；不推断总体统计量，也不补造个体数据或区间中点。",
            "缺失/invalid 源值一律置空、不插补；下游若需插补须另行声明假设并单独评估。",
            "离群值标记采用样本内 IQR/MAD 诊断，不代表总体分布结论。",
            "规则未覆盖的字段按类型推断与缺失标记规范化；推断类型见 data_dictionary_effective.csv，需人工复核。",
        ],
        "reproduce": reproduce_cmd,
    }
    sc.write_json(output_dir / "data_quality_report.json", report)

    lines = [f"# 数据质量与清洗报告（case: {report['case_id']}）\n",
             "## 1. 口径与五类处理\n",
             "- 缺失：空格/NA/-999 等缺失标记、未检测(NT)、低于检出限(<LOD)分类置空；真值 0 保留；**从不插补**。",
             "- 区间：区间表达（如 `10-20`、`[10, 20]`、`68-77 °F`）保留区间上下界与原始语义，**不捏造中点**。",
             "- 异常：规则 min/max 物理硬边界越界置空；IQR 与 MAD (`0.6745*|x-median|/MAD > 3.5`) 仅标记不删除；全部留痕。",
             "- 重复：按声明的真实主键（未声明时采用上下文安全复合键并保留冲突行供复核）在 NFKC+大小写+空格/下划线规范化后分组；保留原顺序首行，记录删除行与冲突字段。",
             "- 格式与单位：数值科学计数法/单位后缀、ISO 日期、Unicode/空白规范化；单位线性换算记录 factor/offset，可反算；原始文件整体快照。",
             "- 质量报告：字段级问题清单 (`field_issues.csv`)、DQ 汇总 (`dq_field_summary.csv`)、逐单元格快照校验。\n",
             "## 2. 清洗总览\n",
             f"- 表数：{report['scope']['n_tables_cleaned']}（读失败 {len(read_failures)}，0行空表 {len(empty_tables)}）；字段数 {report['scope']['n_fields']}；"
             f"行数 {report['summary']['n_rows_in']} → {report['summary']['n_rows_out']}；"
             f"重复键删除 {report['summary']['n_rows_removed_duplicates']} 行；插补：none。\n",
             "| 表 | 行数(入→出) | 列数 | 清洗表 | 审计 |", "|---|---|---|---|---|"]
    for m in tables_meta:
        lines.append(f"| {m['table']} | {m['n_rows_in']}→{m['n_rows_out']} | {m['n_columns']} | `{m['cleaned_path']}` | `{m['audit_path']}` |")
    lines.append("")
    lines.append("## 3. 字段级摘要\n")
    lines.append("| 表 | 字段 | n | 缺失 | 缺失率 | 缺失标记 | 未检测 | <LOD | invalid→空 | 区间保留 | IQR离群 | MAD离群 | 单位换算 | 格式规范化 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in all_rows:
        mr = "" if r["missing_rate"] is None else f"{r['missing_rate']:.4f}"
        lines.append(f"| {r['table']} | {r['column']} | {r['n_total']} | {r['n_missing']} | {mr} | "
                     f"{r['n_missing_token']} | {r['n_not_tested']} | {r['n_below_detection_limit']} | "
                     f"{r['n_invalid_to_null']} | {r['n_intervals_preserved']} | {r['n_outliers_iqr']} | {r['n_outliers_mad']} | "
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
    lines.append("## 6. 一致性与逐单元格快照校验\n")
    for c in consistency:
        lines.append(f"- `{c['table']}` CSV一致性: {'通过' if c['passed'] else '失败'} — " +
                     "; ".join(f"{k['check']}={k['passed']}" for k in c["checks"]))
    for av in audit_verifications:
        lines.append(f"- `{av['table']}` 逐单元格快照校验: {'通过' if av['passed'] else '失败'} — "
                     f"核对 {av['n_cells_checked']} 单元格 / {av['n_audit_checked']} 审计记录，不一致 {av['n_mismatches']}。")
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
              "data_quality_report.json、report.md 与 tables/*.csv 已写出。", output="report.md")

    # Code and environment snapshot
    code_files_meta = []
    code_snapshot_ok = True
    try:
        code_dir = output_dir / "code"
        code_dir.mkdir(parents=True, exist_ok=True)
        for p in sorted(HERE.glob("*.py")):
            dest = code_dir / p.name
            shutil.copy2(p, dest)
            code_files_meta.append({"path": f"code/{p.name}", "bytes": dest.stat().st_size, "sha256": sc.sha256_file(dest)})
        env = {
            "python": sys.version.split()[0],
            "python_full": sys.version,
            "platform": platform.platform(),
            "utf8_mode": bool(getattr(sys.flags, "utf8_mode", False)),
            "pandas": pd.__version__,
            "packages": lib_versions,
            "entrypoint": "scripts/run_cleaning.py",
            "reproduce_command": reproduce_cmd,
            "code_files": code_files_meta,
            "parameters": {"deterministic": True, "imputation": "none", "outlier_action": "flag_only"},
        }
        sc.write_json(output_dir / "environment.json", env)
    except Exception as exc:
        code_snapshot_ok = False
        warnings.append(f"code/environment snapshot incomplete: {exc}")

    # Real validation checks (zero placeholders)
    add_check("case_loaded", bool(case), "case.json/task.json")
    add_check("snapshot_written", (output_dir / "snapshot_manifest.json").exists()
              and all((output_dir / m["snapshot"]).is_file() for m in manifest if m.get("copied") and m.get("snapshot")))
    add_check("tables_found", len(tables) > 0 and not read_failures,
              f"{len(tables)} readable tables, {len(read_failures)} read failures")
    add_check("cleaned_tables_written", len(tables_meta) > 0 and all((output_dir / m["cleaned_path"]).is_file() for m in tables_meta),
              f"{len(tables_meta)} cleaned tables")
    add_check("audit_files_written", bool(tables_meta) and all((output_dir / m["audit_path"]).is_file() for m in tables_meta))
    add_check("field_issues_written", (output_dir / "tables" / "field_issues.csv").is_file())
    add_check("rules_recorded", (output_dir / "rules_effective.json").is_file())
    add_check("dq_report_written", (output_dir / "data_quality_report.json").is_file())
    add_check("report_written", (output_dir / "report.md").is_file())
    add_check("repro_snapshot_written", code_snapshot_ok and (output_dir / "environment.json").is_file() and bool(code_files_meta))
    add_check("no_imputation", bool(cleaned_summaries) and not any(s["summary"].get("imputation") != "none" for s in cleaned_summaries))
    add_check("cleaned_csv_consistency", passed_consistency, f"{sum(c['passed'] for c in consistency)}/{len(consistency)}")
    add_check("unit_roundtrip", passed_roundtrip,
              f"{sum(r['n_passed'] for r in roundtrips)} passed / {sum(r['n_failed'] for r in roundtrips)} failed")
    add_check("audit_cell_level_against_raw_snapshot", passed_audit_raw,
              f"{sum(a['passed'] for a in audit_verifications)}/{len(audit_verifications)} tables verified; "
              f"{sum(a['n_cells_checked'] for a in audit_verifications)} cells, "
              f"{sum(a['n_mismatches'] for a in audit_verifications)} mismatches")
    validation["passed"] = all(c["passed"] for c in validation["checks"]) and not errors
    validation["n_pass"] = sum(1 for c in validation["checks"] if c["passed"])
    validation["n_fail"] = sum(1 for c in validation["checks"] if not c["passed"]) + len(errors)

    trace.add("validate", "本地结果与逐单元格原始快照校验", "run_cleaning.py validation",
              {"checks": len(validation["checks"])},
              f"预检通过 {validation['n_pass']}/{len(validation['checks'])}；errors={len(errors)}。",
              output="result.json", status="ok" if validation["passed"] else "warning")
    trace.close()

    files = {"result.json": {"description": "结构化清洗结果（output_contract 绑定）"}}
    desc_map = {
        "report.md": "数据质量与清洗报告",
        "data_quality_report.json": "结构化数据质量报告",
        "rules_effective.json": "实际生效字段规则与全局参数",
        "config.json": "运行参数与输入文件清单",
        "environment.json": "运行环境与代码哈希信息",
        "snapshot_manifest.json": "原始输入文件快照与 sha256 清单",
        "trace.jsonl": "结构化执行轨迹 (NDJSON)",
        "trace.md": "可读执行轨迹报告",
        "tables/inventory.csv": "输入文件清点表",
        "tables/data_dictionary_effective.csv": "生效数据字典",
        "tables/dq_field_summary.csv": "字段级质量摘要表",
        "tables/field_issues.csv": "字段级问题与动作清单",
    }
    for rel, desc in desc_map.items():
        p = output_dir / rel
        if p.is_file():
            files[rel] = {"description": desc, "bytes": p.stat().st_size}
    for m in tables_meta:
        for k, desc in (("cleaned_path", "清洗后数据"), ("audit_path", "行级审计日志"), ("duplicates_path", "重复键分组与冲突明细")):
            rel = m.get(k)
            if rel and (output_dir / rel).is_file():
                files[rel] = {"description": desc, "bytes": (output_dir / rel).stat().st_size}
    for cm in code_files_meta:
        rel = cm["path"]
        if (output_dir / rel).is_file():
            files[rel] = {"description": "执行代码快照（复现用）", "bytes": (output_dir / rel).stat().st_size}

    payload = {
        "summary": (f"按规则清洗 {len(tables_meta)} 张表（{len(all_rows)} 个字段）："
                    f"{sum(s['summary']['n_rows_in'] for s in cleaned_summaries)} → "
                    f"{sum(s['summary']['n_rows_out'] for s in cleaned_summaries)} 行，"
                    f"重复键删除 {sum(s['summary']['n_rows_removed_duplicates'] for s in cleaned_summaries)} 行；"
                    f"缺失/invalid 置空且不插补，区间保留无中点捏造，离群值仅标记；字段级问题 {len(all_issues)} 条；"
                    f"清洗 CSV 一致性、单位反算与逐单元格快照校验 {'通过' if passed_consistency and passed_roundtrip and passed_audit_raw else '存在失败'}。"),
        "dataset": {"input_dir": str(input_dir), "n_tables": len(tables),
                    "n_read_failures": len(read_failures), "n_empty_tables": len(empty_tables),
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
        "intervals": intervals_all,
        "data_quality_report": {"path": "data_quality_report.json", "markdown": "report.md",
                                "field_issues": "tables/field_issues.csv",
                                "n_fields": len(all_rows), "n_issues": len(all_issues),
                                "consistency_passed": passed_consistency,
                                "audit_cell_verified": passed_audit_raw,
                                "scope": report["scope"], "summary": report["summary"],
                                "guarantees": report["guarantees"]},
        "cleaning_log": {"trace_jsonl": "trace.jsonl", "trace_md": "trace.md",
                         "audit_files": [m["audit_path"] for m in tables_meta],
                         "duplicate_files": [d["path"] for d in duplicate_evidence if d.get("path")],
                         "snapshot": "snapshot_manifest.json", "n_events": len(trace.steps)},
        "rules": effective_rules,
        "pipeline": {"steps": ["inventory", "snapshot", "load_rules", "discover_tables", "clean_table",
                               "audit", "field_issues", "consistency_check", "roundtrip_check",
                               "cell_snapshot_audit", "dq_report", "self_validation"],
                     "command": report["reproduce"], "deterministic": True},
        "field_mapping": {r["table"] + "::" + r["column"]: {"type": r["declared_type"], "unit": r["unit"],
                                                            "target_unit": r["target_unit"]}
                          for r in all_rows},
        "environment": {"path": "environment.json", "python": sys.version.split()[0],
                        "packages": lib_versions, "code_files": code_files_meta},
        "validation": validation,
        "limitations": report["limitations"],
        "uncertainty": report["limitations"] + ([f"规则未匹配到列: {unmatched_rules}"] if unmatched_rules else []),
        "error_handling": {"errors": errors, "warnings": warnings, "partial": bool(errors) and bool(tables_meta)},
        "sources": inv,
        "snapshot_manifest": "snapshot_manifest.json",
        "files": files,
        "reproduce": report["reproduce"],
    }
    if isinstance(case.get("workorder"), str) or task_md:
        wo = case.get("workorder") if isinstance(case.get("workorder"), str) else ""
        if wo:
            payload["workorder"] = wo[:4000]
    if not tables_meta:
        status = "failed"
    elif errors or not validation["passed"]:
        status = "partial"
        if not errors:
            failed_names = [c["check"] for c in validation["checks"] if not c["passed"]]
            errors.append(f"validation failed: {', '.join(failed_names)}")
    else:
        status = "ok"
    payload["error_handling"] = {"errors": errors, "warnings": warnings, "partial": status == "partial"}
    result = sc.build_result(case, payload, files=files, sources=inv, status=status,
                             warnings=warnings, errors=errors, limitations=report["limitations"])
    oc, fields = sc.output_contract(case)
    if fields:
        c_issues = sc.check_contract_fields(result, fields)
        validation["checks"].append({"check": "output_contract_fields", "passed": not c_issues, "detail": c_issues})
        validation["passed"] = bool(validation["passed"] and not c_issues and not errors)
        validation["n_pass"] = sum(1 for c in validation["checks"] if c["passed"])
        validation["n_fail"] = sum(1 for c in validation["checks"] if not c["passed"]) + len(errors)
        if c_issues and result.get("status") == "ok":
            result["status"] = "partial" if tables_meta else "failed"
            errors.extend(c_issues)
            result["errors"] = errors
            result["error_handling"] = {"errors": errors, "warnings": warnings, "partial": result["status"] == "partial"}
        result["validation"] = validation
    sc.write_json(output_dir / "result.json", result)
    case_path = input_dir / "case.json" if (input_dir / "case.json").exists() else (input_dir / "task.json" if (input_dir / "task.json").exists() else None)
    post = strict_post_write_validation(output_dir, case_path)
    if not post.get("passed") and result.get("status") == "ok":
        result["status"] = "partial" if tables_meta else "failed"
        errors.extend(post.get("issues", ["post_write validation failed"]))
        result["errors"] = errors
        result["error_handling"] = {"errors": errors, "warnings": warnings, "partial": result["status"] == "partial"}
        validation["passed"] = False
        validation["n_fail"] = validation["n_fail"] + int(post.get("n_fail", 1))
    result.setdefault("validation", {})["post_write"] = post
    sc.write_json(output_dir / "result.json", result)
    # Final re-parse sanity check on written result.json
    json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
