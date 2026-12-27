"""Command line for the aggregate-table cleaning skill. Python 3.10+."""
import argparse
import csv
import hashlib
import json
import platform
import shutil
import sys
import tempfile
from pathlib import Path

from cells import require
from report import audit
from tables import load, process, read_csv, records, save, source_path

VERSION = "1.0"
CODE = ("clean.py", "tables.py", "cells.py", "report.py")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contract_names(contract):
    """Only named result fields. Prose requirements still need a human review."""
    names = []
    if isinstance(contract, dict):
        for key, block in contract.items():
            if key == "properties" and "required" in contract:
                continue
            if key in ("result_json_fields", "required_result_fields", "required_fields", "required",
                       "fields", "properties") or (key in ("result.json", "result_json") and isinstance(block, list)):
                if isinstance(block, (list, dict)):
                    for item in block:
                        if isinstance(item, dict) and item.get("required") is False:
                            continue
                        name = item.get("name", item.get("field")) if isinstance(item, dict) else item
                        if isinstance(name, str) and name not in names:
                            names.append(name)
            elif key in ("result.json", "result_json", "result_schema", "schema", "result_json_schema"):
                names.extend(contract_names(block))
    return list(dict.fromkeys(names))


def check_result(args):
    case, result = load(args.case), load(args.result)
    require(isinstance(result, dict), "result must be an object")
    require("case_id" in case and case["case_id"] == result.get("case_id"), "missing or different case_id")
    contract = case.get("output_contract", {})
    names = contract_names(contract)
    missing = [name for name in names if name not in result]
    require(not missing, f"missing required result fields: {missing}")
    checked = 0
    if isinstance(result.get("files"), list):
        for name in result["files"]:
            if isinstance(name, str):
                require(source_path(args.result.parent, name).is_file(), f"missing result file {name}")
                checked += 1
    return {"status": "names_checked" if names else "manual_contract_review",
            "case_id": case["case_id"], "fields": names, "listed_files_checked": checked,
            "scope": "Field names and relative file list only. Check types and requested content separately."}


def inspect(args):
    base = args.base
    if not base.is_dir():
        raise FileNotFoundError("input directory is missing")
    out = {"files": sorted(str(p.relative_to(base).as_posix()) for p in base.rglob("*")
                           if p.is_file() and not p.is_symlink())[:100]}
    case_path = base / "case.json"
    if case_path.is_file():
        case = load(case_path)
        out.update(case_id=case.get("case_id"), keys=list(case),
                   output_contract=case.get("output_contract", {}))
    previews = []
    for file in args.files:
        spec = {"file": file, "encoding": args.encoding, "skip": args.skip}
        if args.delimiter:
            spec["delimiter"] = args.delimiter
        stream = records(base, spec)
        fields, _ = next(stream)
        samples, count = [], 0
        for count, _, _, row in stream:
            if count <= 3:
                samples.append(row)
        previews.append({"file": file, "header": fields, "rows": count, "sample": samples})
    out["previews"] = previews
    return out


def explain(args):
    out = args.out
    groups = load(out / "groups.json")["groups"]
    group = next((g for g in groups if args.source in g["members"]), {})
    records_by_id = {s: {} for s in group.get("members", [args.source])}
    for c in read_csv(out / "ledger.csv"):
        if c["source"] in records_by_id:
            records_by_id[c["source"]][c["field"]] = c
    focus = records_by_id[args.source]
    require(focus, "unknown source, see rows.csv")
    field = args.field
    if field not in focus:
        field = next((k for k, v in focus.items() if v["raw_field"] == field), None)
    require(field in focus, "unknown field, see ledger.csv")
    spec = load(out / "rules.json").get("measures", {}).get(field, {})
    cells = []
    for source, row in records_by_id.items():
        if field not in row:
            cells.append({"source": source, "state": "absent_column"})
            continue
        c = row[field]
        view = {k: v for k, v in c.items() if v or k in ("raw", "clean")}
        for name in ("by", "unit_column"):
            if name in spec:
                ref = row[spec[name]]
                view[name] = {k: ref[k] for k in ("column", "raw_field", "raw", "clean")}
        cells.append(view)
    return {"focus": args.source, "field": field, "group": group, "cells": cells}


def summarize(config, case, report, files):
    case_id = case.get("case_id", config.get("case_id"))
    require(case_id is not None and case_id != "", "supply case_id in case.json or rules")
    require("case_id" not in config or config["case_id"] == case_id, "case_id mismatch")
    rows, cells = report["rows"], report["cells"]
    states = cells["states"]
    groups = report["duplicate_groups"]
    uncertain = {"invalid_cells": states["invalid"], "outlier_cells": states["outlier"],
                 "censored_cells": states["censored"], "unresolved_keys": rows["unresolved_keys"],
                 "conflict_groups": groups["conflict"], "possible_groups": report["near_groups"],
                 "duplicate_groups_flagged": report["groups_with_multiple_kept"],
                 "required_blanks": {f: report["fields"][f]["input"]["missing"]
                                     for f in config.get("required", [])
                                     if report["fields"][f]["input"]["missing"]},
                 "empty_tables": [t["file"] for t in report["tables"] if not t["rows"]],
                 "no_numeric_values": [[r["field"], r["metric"]] for r in report["checksums"]
                                       if not r["kept_numeric"]["count"]]}
    result = {
        "case_id": case_id,
        "status": "ok",
        "cleaned_data": {"path": "cleaned.csv", "excluded": "excluded.csv", **rows},
        "missing_values": {"missing": states["missing"], "censored": states["censored"],
                           "invalid": states["invalid"], "imputed": 0, "by_field": "report.json#fields"},
        "outliers": {"cells": states["outlier"], "criteria": "rules.json#measures", "locations": "ledger.csv"},
        "duplicates": {"key": config.get("key", []), "policy": config.get("duplicates", "flag"),
                       "groups": dict(groups), "details": "groups.json"},
        "unit_conversion": {"cells": cells["conversions"], "formulas": "ledger.csv", "rules": "rules.json#measures"},
        "format_conversion": {"layout": "report.json#tables", "field_rules": "rules.json",
                              "output": "UTF-8 CSV", "changed_cells_all_causes": cells["changed"]},
        "data_quality_report": {"path": "report.json", "rows": rows, "cells": cells},
        "cleaning_log": {"cells": "ledger.csv", "rows": "rows.csv", "groups": "groups.json"},
        "rules": "rules.json",
        "validation": {"status": "passed", "source_cells_checked": cells["input"],
                       "row_partition_checked": rows["input"], "checksums": "report.json#checksums",
                       "scope": "Cell, row, group and arithmetic reconciliation. Rule meaning requires source review."},
        "sources": files, "uncertainty": uncertain,
        "limitations": ["Transcribed records only. No imputation or population estimates.",
                        "Unresolved evidence is retained. Inspect rows.csv and ledger.csv before analysis."],
        "error_handling": {"invalid_numeric": "empty with raw token retained", "invalid_text": "retain and flag",
                           "review": "rows.csv", "details": "ledger.csv"},
        "files": ["cleaned.csv", "excluded.csv", "report.json", "groups.json", "ledger.csv", "rows.csv",
                  "rules.json", "manifest.json", *["code/" + f for f in CODE], *files],
    }
    for name, original in config.get("bind", {}).items():
        require(name not in result and original in result and original != "status", f"invalid binding {name}")
        result[name] = result[original]
    contract = case.get("output_contract", {})
    fields = contract_names(contract)
    pending = [k for k in fields if k not in result]
    limits = []
    if contract and not fields:
        limits.append("Read output_contract manually; no standard field list recognized.")
    if pending:
        limits.append("Unmapped case fields: " + ", ".join(pending))
    if uncertain["empty_tables"] or not rows["kept"]:
        limits.append("Empty input table or no retained records.")
    if limits:
        result["status"] = "partial"
    elif any(uncertain.values()):
        result["status"] = "needs_review"
    result["limitations"].extend(limits)
    result["contract_review"] = {"detected": fields, "unmapped": pending,
                                 "scope": "Checks names only. Verify types, semantics and deliverable names manually."}
    return result


def build(base, rules, out):
    config = load(rules)
    require(isinstance(config, dict), "rules must be a JSON object")
    inputs = out / "snapshot"
    names = [t["file"] for t in config["tables"]] + config.get("evidence", [])
    for name in ("case.json", "task.md"):
        if (base / name).is_file():
            names.append(name)
    files = []
    for name in dict.fromkeys(names):
        source = source_path(base, name)
        dest = source_path(inputs, name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        files.append(dest.relative_to(out).as_posix())
    case = load(inputs / "case.json") if (inputs / "case.json").is_file() else {}
    shutil.copyfile(rules, out / "rules.json")
    (out / "code").mkdir()
    for f in CODE:
        shutil.copyfile(Path(__file__).with_name(f), out / "code" / f)
    layout = process(inputs, config, out)
    report = audit(out, inputs, config, layout)
    result = summarize(config, case, report, files)
    save(out / "result.json", result)
    hashes = {p.relative_to(out).as_posix(): digest(p) for p in sorted(out.rglob("*")) if p.is_file()}
    save(out / "manifest.json", {"version": VERSION, "python": platform.python_version(),
         "dependencies": "stdlib", "random": False, "sha256": hashes,
         "replay": "python -B code/clean.py run snapshot rules.json ../replay"})
    return {"case_id": result["case_id"], "status": result["status"], "rows": report["rows"],
            "unmapped": result["contract_review"]["unmapped"], "uncertainty": result["uncertainty"]}


def run(args):
    base, rules, out = args.base.resolve(), args.rules.resolve(), args.out.resolve()
    if not base.is_dir() or not rules.is_file():
        raise FileNotFoundError("input directory or rules file is missing")
    require(not out.is_relative_to(base), "use a separate output directory outside the input tree")
    require(not out.exists() or (out.is_dir() and not any(out.iterdir())), "output must be new or empty")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".clean-", dir=out.parent) as tmp:
        stage = Path(tmp) / "ready"
        stage.mkdir()
        summary = build(base, rules, stage)
        if sys.platform != "win32" and not out.exists():
            stage.rename(out)
        else:
            # Directory renames can fail on Windows. Publish the entry point last.
            out.mkdir(exist_ok=True)
            for f in sorted(stage.iterdir(), key=lambda p: p.name == "result.json"):
                if f.is_dir():
                    shutil.copytree(f, out / f.name, copy_function=shutil.copyfile)
                else:
                    shutil.copyfile(f, out / f.name)
    return summary


def verify(args):
    out = args.out.resolve()
    manifest = load(out / "manifest.json")
    hashes = manifest["sha256"]
    for name, expected in hashes.items():
        require(digest(source_path(out, name)) == expected, f"changed artifact: {name}")
    with tempfile.TemporaryDirectory(prefix=".replay-", dir=out.parent) as tmp:
        replay = Path(tmp)
        build(out / "snapshot", out / "rules.json", replay)
        other = load(replay / "manifest.json")["sha256"]
        diff = sorted(k for k in set(other) | set(hashes) if hashes.get(k) != other.get(k))
        require(not diff, f"replay mismatch {diff}; use the recorded code and Python version")
    return {"status": "verified", "sha256_files": len(hashes), "replay": "identical", "version": VERSION}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    preview = sub.add_parser("inspect", help="list inputs and preview named delimited tables")
    preview.add_argument("base", type=Path)
    preview.add_argument("files", nargs="*")
    preview.add_argument("--encoding", default="utf-8-sig")
    preview.add_argument("--delimiter")
    preview.add_argument("--skip", type=int, default=0)
    execute = sub.add_parser("run", help="process from explicit rules into a fresh directory")
    execute.add_argument("base", type=Path)
    execute.add_argument("rules", type=Path)
    execute.add_argument("out", type=Path)
    check = sub.add_parser("verify", help="verify hashes and replay without modifying results")
    check.add_argument("out", type=Path)
    final = sub.add_parser("check", help="check case_id, declared result field names and relative file list")
    final.add_argument("case", type=Path)
    final.add_argument("result", type=Path)
    detail = sub.add_parser("explain", help="show one source cell, context and duplicate peers")
    detail.add_argument("out", type=Path)
    detail.add_argument("source", help="row identifier from __source, e.g. s1:2")
    detail.add_argument("field", help="canonical or original field name")
    args = parser.parse_args()
    try:
        commands = {"inspect": inspect, "run": run, "verify": verify, "check": check_result, "explain": explain}
        answer = commands[args.mode](args)
    except (OSError, ValueError, TypeError, AttributeError, LookupError, ArithmeticError, csv.Error) as exc:
        kind = "material_missing" if isinstance(exc, FileNotFoundError) else (
            "permission" if isinstance(exc, PermissionError) else "input_or_rule_error")
        if args.mode in ("verify", "check") and kind == "input_or_rule_error":
            kind = "verification_failed"
        message = str(exc)
        if isinstance(exc, OSError) and exc.filename:
            message = f"{Path(exc.filename).name}: {exc.strerror}"
        print(json.dumps({"status": "failed", "category": kind, "error": type(exc).__name__,
                          "message": message}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
