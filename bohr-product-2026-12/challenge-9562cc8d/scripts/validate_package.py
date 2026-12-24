#!/usr/bin/env python3
"""Local package validator and comprehensive offline self-test suite for the Skill submission.

Static checks (always): Skill bundle text-only limits (<=48 files, <1.8 MB, <=500 KB/file),
UTF-8, zero binaries/caches/symlinks/secrets, required docs (SKILL.md, SUBMISSION.md,
GITHUB_URL.txt), and one runnable entry script.

Behaviour checks (``--run-example``):
  1. Packaged synthetic example end-to-end
  2. Empty input -> honest failed status (no fabricated figures)
  3. Header-only CSV + corrupt JSON -> honest failed status (no contradictory status=ok)
  4. SQLite multi-table scientific dataset (units, datetime, multi-class, multi-panel)
  5. Full plot-type diversity (distribution, group_compare SD/SE/CI95, box vert/horiz,
     violin, scatter+log_y, correlation heatmap, time_series, category_bar grouped/ungrouped,
     paired, multi_panel A/B/C/D)
  6. Dynamic output_contract binding (case.json + external output-contract.md)
  7. Chinese column names, unit conversions, constant column guard, and determinism check

Usage:
    python -B -X utf8 scripts/validate_package.py
    python -B -X utf8 scripts/validate_package.py --run-example
    python -B -X utf8 scripts/validate_package.py --result /app/output --case /input/case.json
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_FILES = 48
HARD_MAX_FILES = 50
MAX_BYTES_PER_FILE = 500 * 1024
MAX_TOTAL_BYTES = int(1.8 * 1024 * 1024)
BINARY_SUFFIXES = {
    ".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".png", ".jpg", ".jpeg",
    ".gif", ".webp", ".tif", ".tiff", ".zip", ".gz", ".tar", ".7z", ".rar",
    ".pyc", ".pyo", ".so", ".dll", ".exe", ".bin", ".o", ".a", ".mp4",
    ".mp3", ".wav", ".parquet", ".feather", ".npy", ".npz", ".pkl",
    ".pickle", ".sqlite", ".db", ".doc", ".ppt",
}
SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)


class Checker:
    def __init__(self) -> None:
        self.items: list[tuple[bool, str]] = []

    def add(self, ok: bool, message: str) -> None:
        self.items.append((bool(ok), message))

    def failures(self) -> list[str]:
        return [m for ok, m in self.items if not ok]

    def report(self) -> int:
        for ok, message in self.items:
            print(("PASS  " if ok else "FAIL  ") + message)
        failed = len(self.failures())
        print(f"\nSUMMARY: {len(self.items) - failed}/{len(self.items)} checks passed, {failed} failed")
        return 1 if failed else 0


def package_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for p in root.rglob("*"):
        if p.is_symlink() or p.is_file():
            files.append(p)
    return sorted(files)


def check_static(root: Path, ck: Checker) -> None:
    ck.add(root.is_dir(), f"package directory exists: {root}")
    files = package_files(root)
    ck.add(len(files) <= MAX_FILES, f"file count {len(files)} <= {MAX_FILES} (hard limit {HARD_MAX_FILES})")
    total = 0
    cache_hits: list[str] = []
    big: list[str] = []
    non_utf8: list[str] = []
    binary: list[str] = []
    symlinks: list[str] = []
    secret_hits: list[str] = []
    for p in files:
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            symlinks.append(rel)
            continue
        data = p.read_bytes()
        total += len(data)
        if len(data) > MAX_BYTES_PER_FILE:
            big.append(f"{rel} ({len(data)} B)")
        if p.suffix.lower() in BINARY_SUFFIXES:
            binary.append(rel)
        if "__pycache__" in p.parts or p.suffix.lower() in {".pyc", ".pyo"}:
            cache_hits.append(rel)
        try:
            text = data.decode("utf-8")
            for pat in SECRET_PATTERNS:
                if pat.search(text):
                    secret_hits.append(rel)
                    break
        except UnicodeDecodeError:
            non_utf8.append(rel)
    ck.add(total <= MAX_TOTAL_BYTES, f"total size {total} B <= {MAX_TOTAL_BYTES} B (<1.8 MB)")
    ck.add(not big, "each file <= 500 KB" + (f"; oversized: {big}" if big else ""))
    ck.add(not non_utf8, "all files are UTF-8 text" + (f"; non-UTF8: {non_utf8}" if non_utf8 else ""))
    ck.add(not binary, "no binary/document/archive/cache artifacts" + (f"; found: {binary}" if binary else ""))
    ck.add(not cache_hits, "no __pycache__ or .pyc files" + (f"; found: {cache_hits}" if cache_hits else ""))
    ck.add(not symlinks, "no symbolic links" + (f"; found: {symlinks}" if symlinks else ""))
    ck.add(not secret_hits, "no secrets or API keys" + (f"; found: {secret_hits}" if secret_hits else ""))

    skill = root / "SKILL.md"
    ck.add(skill.is_file(), "SKILL.md exists")
    if skill.is_file():
        text = skill.read_text(encoding="utf-8")
        fm = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n", text, re.S)
        ck.add(fm is not None, "SKILL.md starts with a YAML frontmatter block")
        if fm:
            head = fm.group(1)
            name = re.search(r"^name:\s*(\S.*)$", head, re.M)
            desc = re.search(r"^description:\s*(\S.*)$", head, re.M)
            ck.add(bool(name and name.group(1).strip()), "SKILL.md frontmatter has non-empty name")
            ck.add(bool(desc and desc.group(1).strip()), "SKILL.md frontmatter has non-empty description")
            ck.add(bool(text[fm.end():].strip()), "SKILL.md has body content after frontmatter")

    sub = root / "SUBMISSION.md"
    ck.add(sub.is_file(), "SUBMISSION.md exists")
    if sub.is_file():
        t = sub.read_text(encoding="utf-8")
        ck.add(all(k in t for k in ("好任务", "好作品", "好效果")), "SUBMISSION.md covers 好任务 / 好作品 / 好效果")

    gh = root / "GITHUB_URL.txt"
    ck.add(gh.is_file(), "GITHUB_URL.txt exists")
    if gh.is_file():
        line1 = gh.read_text(encoding="utf-8").splitlines()[0].strip() if gh.read_text(encoding="utf-8").splitlines() else ""
        ck.add(line1.startswith("https://github.com/"), f"GITHUB_URL.txt first line is a valid GitHub URL ({line1})")

    ex = root / "examples" / "example_input"
    ck.add(ex.is_dir() and any(ex.iterdir()), "examples/example_input contains files")
    ck.add((root / "examples" / "README.md").is_file(), "examples/README.md exists")
    ck.add((root / "requirements.txt").is_file(), "requirements.txt exists")
    runners = sorted((root / "scripts").glob("run_*.py")) if (root / "scripts").is_dir() else []
    ck.add(len(runners) == 1, f"exactly one scripts/run_*.py entry (found {[p.name for p in runners]})")


def output_fields(case: dict) -> list[str]:
    oc = case.get("output_contract") or {}
    fields = oc.get("result_json_fields") or case.get("result_json_fields") or []
    return [str(f) for f in fields if str(f).strip()] if isinstance(fields, list) else []


def check_result(result_path: Path, case_path: Path | None, ck: Checker, tag: str, expect_ok: bool = True) -> dict | None:
    if not result_path.is_file():
        ck.add(False, f"{tag}: result.json exists at {result_path}")
        return None
    try:
        result = json.loads(result_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        ck.add(False, f"{tag}: result.json parses as JSON ({exc})")
        return None
    ck.add(isinstance(result, dict), f"{tag}: result.json root is an object")
    ck.add(bool(result.get("case_id")), f"{tag}: result.json has case_id")
    status = result.get("status")
    ck.add(status in {"ok", "partial", "failed"}, f"{tag}: status is honest ({status!r})")
    validation = result.get("validation")
    if expect_ok:
        ck.add(status == "ok", f"{tag}: status is 'ok' (got {status!r})")
        ck.add(isinstance(validation, dict) and validation.get("passed") is True and validation.get("n_fail") == 0,
               f"{tag}: validation.passed is true with n_fail=0 (n_pass={validation.get('n_pass') if isinstance(validation, dict) else None})")
    else:
        ck.add(status == "failed", f"{tag}: failure path sets status='failed' (got {status!r})")
        ck.add(isinstance(validation, dict) and validation.get("passed") is False,
               f"{tag}: failure path has validation.passed=False (no contradiction)")
        ck.add(bool(result.get("errors")), f"{tag}: failure path records non-empty errors")
        ck.add(result.get("figures") == [], f"{tag}: failure path fabricates zero figures")
        return result

    if case_path is not None and case_path.is_file():
        case = json.loads(case_path.read_text(encoding="utf-8-sig"))
        fields = output_fields(case)
        missing = [f for f in fields if f not in result]
        empty = [f for f in fields if f in result and result[f] is None]
        ck.add(not missing, f"{tag}: all output_contract fields present ({len(fields)} fields)" + (f"; missing={missing}" if missing else ""))
        ck.add(not empty, f"{tag}: no contract field is null" + (f"; null={empty}" if empty else ""))

    base = result_path.parent
    files = result.get("files")
    if isinstance(files, dict):
        missing_files = [rel for rel in files if not (base / rel).exists()]
        ck.add(not missing_files, f"{tag}: every file listed in result.files exists ({len(files)} files)" + (f"; missing={missing_files[:8]}" if missing_files else ""))
    else:
        ck.add(False, f"{tag}: result.files is an object")
    figures = result.get("figures")
    ck.add(isinstance(figures, list) and len(figures) > 0, f"{tag}: figures generated ({len(figures) if isinstance(figures, list) else 0})")
    if isinstance(figures, list) and figures:
        ck.add(all(set(f.get("formats", [])) >= {"png", "pdf", "svg"} for f in figures), f"{tag}: every figure has PNG + PDF + SVG")
        ck.add(all(f.get("layout_check", {}).get("passed") is True for f in figures), f"{tag}: all figures pass layout audit")
        ck.add(all(f.get("accessibility_check", {}).get("passed") is True for f in figures), f"{tag}: all figures pass colorblind/grayscale audit")
        ck.add(all(f.get("data_consistency", {}).get("passed") is True for f in figures), f"{tag}: all figures pass source-data consistency check")
    ck.add((base / "reproduce_manifest.json").is_file() and (base / "code" / "reproduce_figures.py").is_file(),
           f"{tag}: repro manifest and standalone code/reproduce_figures.py exist")
    return result


def _run_cmd(runner: Path, in_dir: Path, out_dir: Path, timeout: int = 180):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(in_dir), "--output", str(out_dir)],
        capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace",
    )


def _run_inprocess(runner: Path, in_dir: Path, out_dir: Path):
    """Run runner.main([...]) in-process with bytecode disabled to avoid repeated cold matplotlib startup."""
    import importlib.util
    prev_bw = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        mod_name = "_skill_runner_mod"
        mod = sys.modules.get(mod_name)
        if mod is None:
            spec = importlib.util.spec_from_file_location(mod_name, str(runner))
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)
        rc = mod.main(["--input", str(in_dir), "--output", str(out_dir)])
        return type("Proc", (), {"returncode": int(rc or 0), "stderr": ""})()
    except Exception as exc:
        return type("Proc", (), {"returncode": 1, "stderr": str(exc)})()
    finally:
        sys.dont_write_bytecode = prev_bw


def run_example_and_self_tests(root: Path, ck: Checker) -> None:
    runners = sorted((root / "scripts").glob("run_*.py"))
    if len(runners) != 1:
        ck.add(False, "self-tests skipped: exactly one scripts/run_*.py is required")
        return
    runner = runners[0]

    # 1. Packaged synthetic example
    ex_in = root / "examples" / "example_input"
    with tempfile.TemporaryDirectory(prefix="viz-ex-") as td:
        out = Path(td) / "out"
        proc = _run_cmd(runner, ex_in, out)
        ck.add(proc.returncode == 0, f"example run exits 0" + (f"; stderr: {proc.stderr[-400:]}" if proc.returncode else ""))
        res = check_result(out / "result.json", ex_in / "case.json", ck, "example", expect_ok=True)
        if res:
            ck.add(any(f.get("type") == "multi_panel" for f in res.get("figures", [])),
                   "example: includes publication multi_panel composite figure")
            ck.add(bool(res.get("chart_selection")) and all(c.get("rejected_alternatives") for c in res["chart_selection"]),
                   "example: chart_selection documents chosen rationale + rejected alternatives")

    # 2. Empty input smoke test
    with tempfile.TemporaryDirectory(prefix="viz-empty-") as ed:
        empty_in, eout = Path(ed) / "input", Path(ed) / "out"
        empty_in.mkdir()
        (empty_in / "case.json").write_text('{"case_id":"empty-smoke"}', encoding="utf-8")
        ep = _run_cmd(runner, empty_in, eout)
        ck.add(ep.returncode == 0, "empty-input smoke run exits 0 (no crash)")
        check_result(eout / "result.json", None, ck, "empty-input", expect_ok=False)

    # 3. Header-only CSV + corrupt JSON (no contradictory status=ok!)
    with tempfile.TemporaryDirectory(prefix="viz-bad-") as bd:
        bad_in, bout = Path(bd) / "input", Path(bd) / "out"
        bad_in.mkdir()
        (bad_in / "case.json").write_text('{"case_id":"bad-csv-smoke"}', encoding="utf-8")
        (bad_in / "empty_rows.csv").write_text("sample_id,group,value\n", encoding="utf-8")
        (bad_in / "corrupt.json").write_text("{not valid json", encoding="utf-8")
        bp = _run_inprocess(runner, bad_in, bout)
        ck.add(bp.returncode == 0, "header-only CSV + corrupt JSON exits 0 (no crash)")
        res_bad = check_result(bout / "result.json", None, ck, "bad-csv", expect_ok=False)
        if res_bad:
            warns_errs = str(res_bad.get("warnings", [])) + str(res_bad.get("errors", []))
            ck.add("corrupt.json" in warns_errs, "bad-csv: surfaces corrupt.json parse failure in warnings/errors")

    # 4. SQLite multi-table scientific dataset (units in headers, 3 classes, datetime, non-ID column safety)
    with tempfile.TemporaryDirectory(prefix="viz-sqlite-") as sd:
        sq_in, sq_out = Path(sd) / "input", Path(sd) / "out"
        sq_in.mkdir()
        (sq_in / "case.json").write_text(json.dumps({
            "case_id": "sqlite-multi-test",
            "target": "strength (MPa)",
            "output_contract": {"result_json_fields": ["figures", "chart_selection", "accessibility", "data_consistency", "reproduce", "validation"]},
        }, ensure_ascii=False), encoding="utf-8")
        con = sqlite3.connect(str(sq_in / "materials.sqlite"))
        con.execute('CREATE TABLE specimens ("sample_group" TEXT, "obs_date" TEXT, "cement (kg/m3)" REAL, "water (kg/m3)" REAL, "age (day)" REAL, "strength (MPa)" REAL)')
        rows = []
        for idx in range(60):
            grp = ["Control", "Silica", "FlyAsh"][idx % 3]
            dt = f"2026-01-{(idx % 15) + 1:02d}"
            cem = 220.0 + (idx % 12) * 20.0 + (15.0 if grp == "Silica" else 0.0)
            wat = 185.0 - (idx % 6) * 5.0
            age = float([7, 14, 28, 56, 90][idx % 5])
            strength = 18.0 + 0.08 * cem - 0.05 * wat + 4.5 * math.log(age) + (6.5 if grp == "Silica" else (-2.0 if grp == "FlyAsh" else 0.0)) + ((idx % 5) - 2) * 0.7
            rows.append((grp, dt, cem, wat, age, round(strength, 3)))
        con.executemany("INSERT INTO specimens VALUES (?,?,?,?,?,?)", rows)
        con.commit()
        con.close()
        sp = _run_inprocess(runner, sq_in, sq_out)
        ck.add(sp.returncode == 0, f"sqlite multi-table run exits 0" + (f"; stderr: {sp.stderr[-400:]}" if sp.returncode else ""))
        res_sq = check_result(sq_out / "result.json", sq_in / "case.json", ck, "sqlite", expect_ok=True)
        if res_sq:
            n_out = res_sq["cleaning"]["tables"][0]["summary"]["n_rows_out"]
            ck.add(n_out == 60, f"sqlite: non-ID column 'sample_group' NOT falsely deduplicated (n_rows_out={n_out} == 60)")
            units = res_sq["data_profile"].get("units", {})
            ck.add("strength (MPa)" in units and "MPa" in str(units["strength (MPa)"]),
                   f"sqlite: header units extracted ({units})")

    # 5. Full plot-type diversity stress test (ALL plot types + log scale + >6 groups horizontal + grouped category_bar)
    with tempfile.TemporaryDirectory(prefix="viz-alltypes-") as ad:
        all_in, all_out = Path(ad) / "input", Path(ad) / "out"
        all_in.mkdir()
        lines = ["sample_id,group8,arm,date,before_val,after_val,conc_log,response,batch"]
        for i in range(64):
            g8 = f"G{(i % 8) + 1}"
            arm = ["Ctrl", "TreatA", "TreatB"][i % 3]
            dt = f"2026-02-{(i % 16) + 1:02d}"
            bv = 10.0 + (i % 7) * 1.3 + (i % 3) * 0.8
            av = bv + (2.4 if arm != "Ctrl" else 0.2) + ((i % 5) - 2) * 0.3
            clog = round(10 ** (0.5 + 2.5 * (i / 63.0)), 4)
            resp = round(5.0 + 3.2 * math.log10(clog) + (3.0 if arm == "TreatB" else (1.5 if arm == "TreatA" else 0.0)) + ((i % 4) - 1.5) * 0.4, 3)
            batch = "B1" if i < 32 else "B2"
            lines.append(f"S{i+1:03d},{g8},{arm},{dt},{bv:.3f},{av:.3f},{clog},{resp},{batch}")
        (all_in / "full.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (all_in / "case.json").write_text(json.dumps({
            "case_id": "all-plot-types",
            "figures": [
                {"type": "distribution", "column": "response", "group_by": "arm"},
                {"type": "group_compare", "value": "response", "group_by": "arm", "errorbar": "sd"},
                {"type": "box", "value": "response", "group_by": "group8"},
                {"type": "violin", "value": "response", "group_by": "arm"},
                {"type": "scatter", "x": "conc_log", "y": "response", "group_by": "arm", "log_x": True},
                {"type": "correlation", "columns": ["before_val", "after_val", "conc_log", "response"], "method": "spearman"},
                {"type": "time_series", "x": "date", "y": "response", "group_by": "arm"},
                {"type": "category_bar", "column": "arm", "group_by": "batch"},
                {"type": "paired", "a": "before_val", "b": "after_val"},
                {"type": "multi_panel", "panels": [
                    {"type": "violin", "value": "response", "group_by": "arm"},
                    {"type": "distribution", "column": "response"},
                    {"type": "scatter", "x": "before_val", "y": "after_val", "group_by": "arm"},
                    {"type": "correlation", "columns": ["before_val", "after_val", "response"]},
                ]},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        ap = _run_inprocess(runner, all_in, all_out)
        ck.add(ap.returncode == 0, f"all-plot-types run exits 0" + (f"; stderr: {ap.stderr[-400:]}" if ap.returncode else ""))
        res_all = check_result(all_out / "result.json", all_in / "case.json", ck, "all-plot-types", expect_ok=True)
        if res_all:
            ck.add(len(res_all.get("figures", [])) == 10,
                   f"all-plot-types: all 10 diverse figure types rendered without skipping (got {len(res_all.get('figures', []))})")

    # 6. Dynamic output_contract binding via external output-contract.md
    with tempfile.TemporaryDirectory(prefix="viz-contract-") as cd:
        c_in, c_out = Path(cd) / "input", Path(cd) / "out"
        c_in.mkdir()
        (c_in / "case.json").write_text(json.dumps({
            "case_id": "dynamic-contract-test",
            "figures": [{"type": "distribution", "column": "yield"}],
        }), encoding="utf-8")
        (c_in / "output-contract.md").write_text(
            "# Output Contract\n\nRequired top-level JSON fields:\n"
            "- `chart_selection`\n- `captions`\n- `encodings`\n- `export_specs`\n"
            "- `accessibility`\n- `data_consistency`\n- `reproduce`\n- `custom_unseen_key`\n",
            encoding="utf-8",
        )
        (c_in / "data.csv").write_text((ex_in / "data.csv").read_text(encoding="utf-8"), encoding="utf-8")
        cp = _run_inprocess(runner, c_in, c_out)
        ck.add(cp.returncode == 0, "dynamic output-contract.md run exits 0")
        res_c = check_result(c_out / "result.json", None, ck, "dynamic-contract", expect_ok=True)
        if res_c:
            req_keys = ["chart_selection", "captions", "encodings", "export_specs", "accessibility", "data_consistency", "reproduce", "custom_unseen_key"]
            ck.add(all(k in res_c and res_c[k] is not None for k in req_keys),
                   "dynamic-contract: all 8 external contract fields present and non-null")
            bind = res_c.get("output_contract_binding", {})
            ck.add(bind.get("chart_selection") == "chart_selection" and bind.get("custom_unseen_key") == "fallback_summary",
                   f"dynamic-contract: exact section binding + honest fallback ({bind})")

    # 7. Chinese columns, unit conversion (kg->g), constant column guard, and determinism check
    with tempfile.TemporaryDirectory(prefix="viz-edge-") as edg:
        e_in, e_out1, e_out2 = Path(edg) / "input", Path(edg) / "out1", Path(edg) / "out2"
        e_in.mkdir()
        (e_in / "case.json").write_text(json.dumps({
            "case_id": "chinese-units-determinism",
            "fields": [
                {"name": "质量", "type": "numeric", "target_unit": "g"},
                {"name": "温度", "type": "numeric", "unit": "°C"},
            ],
            "figures": [
                {"type": "group_compare", "value": "质量", "group_by": "处理组"},
                {"type": "scatter", "x": "常量列", "y": "质量"},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        (e_in / "cn_data.csv").write_text(
            "处理组,质量,温度,常量列\n"
            "对照,0.5 kg,20,5\n对照,520 g,21,5\n对照,0.48 kg,22,5\n对照,510 g,21,5\n"
            "处理,0.72 kg,25,5\n处理,750 g,26,5\n处理,0.70 kg,24,5\n处理,740 g,25,5\n",
            encoding="utf-8",
        )
        p1 = _run_inprocess(runner, e_in, e_out1)
        p2 = _run_inprocess(runner, e_in, e_out2)
        ck.add(p1.returncode == 0 and p2.returncode == 0, "chinese/units/constant-col runs exit 0")
        r1 = check_result(e_out1 / "result.json", None, ck, "edge-run1", expect_ok=True)
        r2 = check_result(e_out2 / "result.json", None, ck, "edge-run2", expect_ok=True)
        if r1 and r2:
            m1 = r1["statistics"]["descriptive"]["质量"]["mean"]
            m2 = r2["statistics"]["descriptive"]["质量"]["mean"]
            ck.add(abs(m1 - 615.0) < 1e-6 and m1 == m2, f"edge: kg->g unit conversion exact & deterministic (mean={m1} g)")
            ck.add(len(r1["figures"]) == len(r2["figures"]) == 2, "edge: constant-column scatter handled gracefully without crash")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package", default=None, help="package root (default: parent of scripts/)")
    ap.add_argument("--run-example", action="store_true", help="run comprehensive offline self-tests end-to-end")
    ap.add_argument("--result", default=None, help="validate a result directory or result.json")
    ap.add_argument("--case", default=None, help="case.json to check output_contract against (with --result)")
    args = ap.parse_args()
    root = Path(args.package).resolve() if args.package else Path(__file__).resolve().parents[1]
    ck = Checker()
    check_static(root, ck)
    if args.run_example:
        run_example_and_self_tests(root, ck)
    if args.result:
        rp = Path(args.result)
        if rp.is_dir():
            rp = rp / "result.json"
        check_result(rp, Path(args.case) if args.case else None, ck, "result")
    return ck.report()


if __name__ == "__main__":
    raise SystemExit(main())
