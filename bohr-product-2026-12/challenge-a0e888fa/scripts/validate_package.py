#!/usr/bin/env python3
"""Local package validator for the Skill submission.

Static checks (always): Skill bundle text-only limits, UTF-8, required docs and
one runnable entry script. Behaviour checks (optional): ``--run-example`` runs
the packaged synthetic example end-to-end, and ``--result`` validates a result
directory or result.json against its case's output_contract.

This is a self-check helper, not a replacement for the official evaluator.
Only standard library is used here; analysis libraries are needed by the run_*
scripts. Usage:
    python -B scripts/validate_package.py
    python -B scripts/validate_package.py --run-example
    python -B scripts/validate_package.py --result /app/output --case /input/case.json
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_FILES = 48
MAX_BYTES_PER_FILE = 500 * 1024
MAX_TOTAL_BYTES = int(1.8 * 1024 * 1024)
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
BINARY_SUFFIXES = {
    ".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".png", ".jpg", ".jpeg",
    ".gif", ".webp", ".tif", ".tiff", ".zip", ".gz", ".tar", ".7z", ".rar",
    ".pyc", ".pyo", ".so", ".dll", ".exe", ".bin", ".o", ".a", ".mp4",
    ".mp3", ".wav", ".parquet", ".feather", ".npy", ".npz", ".pkl",
    ".pickle", ".sqlite", ".db", ".doc", ".ppt",
}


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
        if p.is_symlink():
            files.append(p)
        elif p.is_file():
            files.append(p)
    return sorted(files)


def check_static(root: Path, ck: Checker) -> None:
    ck.add(root.is_dir(), f"package directory exists: {root}")
    files = package_files(root)
    ck.add(len(files) <= MAX_FILES, f"file count {len(files)} <= {MAX_FILES}")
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
            decoded = data.decode("utf-8")
            for pat in SECRET_PATTERNS:
                if pat.search(decoded):
                    secret_hits.append(rel)
                    break
        except UnicodeDecodeError:
            non_utf8.append(rel)
    ck.add(total < MAX_TOTAL_BYTES, f"total size {total} B < {MAX_TOTAL_BYTES} B (1.8 MB)")
    ck.add(not big, "each file <= 500 KB" + (f"; oversized: {big}" if big else ""))
    ck.add(not non_utf8, "all files are UTF-8 text" + (f"; non-UTF8: {non_utf8}" if non_utf8 else ""))
    ck.add(not binary, "no binary/document/archive/cache artifacts" + (f"; found: {binary}" if binary else ""))
    ck.add(not cache_hits, "no __pycache__ or .pyc files" + (f"; found: {cache_hits}" if cache_hits else ""))
    ck.add(not symlinks, "no symbolic links" + (f"; found: {symlinks}" if symlinks else ""))
    ck.add(not secret_hits, "no credentials or API keys" + (f"; found: {secret_hits}" if secret_hits else ""))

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
        ck.add(all(re.search(rf"^##\s+{k}\b", t, re.M) for k in ("好任务", "好作品", "好效果")),
               "SUBMISSION.md has exact 好任务 / 好作品 / 好效果 sections")
    gh = root / "GITHUB_URL.txt"
    ck.add(gh.is_file(), "GITHUB_URL.txt exists")
    if gh.is_file():
        first = gh.read_text(encoding="utf-8").splitlines()[0].strip() if gh.read_text(encoding="utf-8").strip() else ""
        ck.add(first == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-a0e888fa",
               f"GITHUB_URL.txt matches expected public URL ({first})")
    ex = root / "examples" / "example_input"
    ck.add(ex.is_dir() and any(ex.iterdir()), "examples/example_input contains files")
    readme = root / "examples" / "README.md"
    ck.add(readme.is_file(), "examples/README.md exists")
    ck.add((root / "requirements.txt").is_file(), "requirements.txt exists")
    runners = sorted((root / "scripts").glob("run_*.py")) if (root / "scripts").is_dir() else []
    ck.add(len(runners) >= 1, "at least one scripts/run_*.py entry exists" + (f"; found {[p.name for p in runners]}" if runners else ""))
    ck.add(len(runners) == 1, "exactly one scripts/run_*.py entry (avoid ambiguous entry points)")


def output_fields(case: dict) -> list[str]:
    oc = case.get("output_contract") or {}
    fields = oc.get("result_json_fields") or case.get("result_json_fields") or []
    return [str(f) for f in fields if str(f).strip()] if isinstance(fields, list) else []


def check_result(result_path: Path, case_path: Path | None, ck: Checker, tag: str) -> None:
    if not result_path.is_file():
        ck.add(False, f"{tag}: result.json exists at {result_path}")
        return
    try:
        result = json.loads(result_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        ck.add(False, f"{tag}: result.json parses as JSON ({exc})")
        return
    ck.add(isinstance(result, dict), f"{tag}: result.json root is an object")
    ck.add(bool(result.get("case_id")), f"{tag}: result.json has case_id")
    ck.add(result.get("status") in {"ok", "partial", "failed"}, f"{tag}: status is honest ({result.get('status')!r})")
    validation = result.get("validation")
    ck.add(isinstance(validation, dict) and validation.get("passed") is True,
           f"{tag}: validation.passed is true")
    if isinstance(validation, dict) and validation.get("passed") is not None:
        ck.add(bool(validation.get("passed") is True),
               f"{tag}: no failed validation checks (n_fail={validation.get('n_fail')})")
    if case_path is not None:
        if case_path.is_file():
            case = json.loads(case_path.read_text(encoding="utf-8-sig"))
            fields = output_fields(case)
            missing = [f for f in fields if f not in result]
            empty = [f for f in fields if f in result and result[f] is None]
            ck.add(not missing, f"{tag}: all output_contract fields present" + (f"; missing={missing}" if missing else f" ({len(fields)} fields)"))
            ck.add(not empty, f"{tag}: no contract field is null" + (f"; null={empty}" if empty else ""))
        else:
            ck.add(False, f"{tag}: case file exists at {case_path}")
    base = result_path.parent
    files = result.get("files")
    if isinstance(files, dict):
        missing_files = [rel for rel in files if not (base / rel).exists()]
        ck.add(not missing_files, f"{tag}: every file listed in result.files exists" + (f"; missing={missing_files[:8]}" if missing_files else f" ({len(files)} files)"))
    else:
        ck.add(False, f"{tag}: result.files is an object")
    figures = result.get("figures")
    if figures is not None:
        ck.add(isinstance(figures, list), f"{tag}: figures field is a list")
        if isinstance(figures, list) and figures:
            ck.add(all(isinstance(f, dict) and f.get("file") for f in figures),
                   f"{tag}: each figure entry has a file reference")
    if isinstance(validation, dict) and validation.get("checks") is not None:
        ck.add(isinstance(validation.get("checks"), list), f"{tag}: validation.checks is a list")
        post = validation.get("post_write")
        ck.add(isinstance(post, dict) and post.get("passed") is True,
               f"{tag}: validation.post_write.passed is true")
        raw_chk = next((c for c in validation.get("checks", []) if c.get("check") == "audit_cell_level_against_raw_snapshot"), None)
        ck.add(raw_chk is not None and raw_chk.get("passed") is True and "0 mismatches" in str(raw_chk.get("detail", "")),
               f"{tag}: real cell-level raw-snapshot audit check passed ({raw_chk.get('detail') if raw_chk else 'missing'})")


def _run_case(runner: Path, in_dir: Path, out_dir: Path) -> tuple[int, dict, str]:
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(in_dir), "--output", str(out_dir)],
                          capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
    res = {}
    if (out_dir / "result.json").is_file():
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    return proc.returncode, res, proc.stderr


def run_example(root: Path, ck: Checker) -> None:
    runners = sorted((root / "scripts").glob("run_*.py"))
    if len(runners) != 1:
        ck.add(False, "example run skipped: exactly one scripts/run_*.py is required")
        return
    runner = runners[0]
    ex_in = root / "examples" / "example_input"
    with tempfile.TemporaryDirectory(prefix="skill-example-") as td:
        out = Path(td) / "out"
        cmd = [sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(ex_in), "--output", str(out)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
        except Exception as exc:
            ck.add(False, f"example run executes ({exc})")
            return
        ck.add(proc.returncode == 0, f"example run exits 0 (cmd={' '.join(cmd)})" + (f"; stderr tail: {proc.stderr[-500:]}" if proc.returncode else ""))
        check_result(out / "result.json", ex_in / "case.json", ck, "example")

        # 1. Empty input smoke check
        with tempfile.TemporaryDirectory(prefix="skill-empty-") as ed:
            empty_in = Path(ed) / "input"
            empty_in.mkdir()
            (empty_in / "case.json").write_text('{"case_id":"empty-smoke"}', encoding="utf-8")
            eout = Path(ed) / "out"
            rc, er, _ = _run_case(runner, empty_in, eout)
            ck.add(rc == 0, "empty-input smoke run exits 0 (no crash)")
            ck.add(er.get("status") == "failed" and bool(er.get("errors")) and er.get("validation", {}).get("post_write", {}).get("passed") is True,
                   f"empty input is reported honestly without contradictory status (status={er.get('status')!r})")

        # 2. 0-row CSV (header only): must NOT return status='ok' + validation.passed=False
        with tempfile.TemporaryDirectory(prefix="skill-zero-row-") as zd:
            zin = Path(zd) / "in"
            zin.mkdir()
            (zin / "case.json").write_text('{"case_id":"zero-row-csv"}', encoding="utf-8")
            (zin / "empty_rows.csv").write_text("sample_id,temp_F\n", encoding="utf-8")
            zout = Path(zd) / "out"
            rc, zr, _ = _run_case(runner, zin, zout)
            ck.add(rc == 0 and zr.get("status") == "failed" and bool(zr.get("errors")) and zr.get("validation", {}).get("passed") is False,
                   f"0-row CSV reports status='failed' with errors (no status=ok contradiction; status={zr.get('status')!r})")

        # 3. Corrupt/binary CSV (alone -> failed; mixed with valid CSV -> partial)
        with tempfile.TemporaryDirectory(prefix="skill-corrupt-") as cd:
            cin = Path(cd) / "in_only"
            cin.mkdir()
            (cin / "case.json").write_text('{"case_id":"corrupt-only"}', encoding="utf-8")
            (cin / "bad.csv").write_bytes(b"%PDF-1.4\x00\xff\xfe\x00corrupt")
            cout = Path(cd) / "out_only"
            rc, cr, _ = _run_case(runner, cin, cout)
            ck.add(rc == 0 and cr.get("status") == "failed" and bool(cr.get("errors")),
                   f"corrupt-only CSV reports status='failed' with errors (status={cr.get('status')!r})")

            minp = Path(cd) / "in_mixed"
            minp.mkdir()
            (minp / "case.json").write_text('{"case_id":"corrupt-mixed"}', encoding="utf-8")
            (minp / "bad.csv").write_bytes(b"\x00\x01\x02corrupt")
            (minp / "good.csv").write_text("sample_id,val\nS1,10\nS2,12\n", encoding="utf-8")
            mout = Path(cd) / "out_mixed"
            rc2, mr, _ = _run_case(runner, minp, mout)
            ck.add(rc2 == 0 and mr.get("status") == "partial" and bool(mr.get("errors")),
                   f"corrupt+valid CSV reports status='partial' with errors (status={mr.get('status')!r})")

        # 4. Interval preservation (no midpoint), K->F offset round-trip, zero vs missing, dict CSV exclusion
        with tempfile.TemporaryDirectory(prefix="skill-intervals-") as idir:
            iin = Path(idir) / "in"
            iin.mkdir()
            (iin / "case.json").write_text(json.dumps({
                "case_id": "interval-unit-test",
                "output_contract": {
                    "output_dir": "/app/output",
                    "result_json": "result.json",
                    "required": ["case_id", "cleaned_data", "intervals", "unit_conversion", "validation"],
                },
            }), encoding="utf-8")
            (iin / "data_dictionary.csv").write_text(
                "name,type,unit,target_unit,min,max,primary_key,allowed\n"
                "sample_id,string,,,,True,\n"
                "temp_F,numeric,°F,°C,-50,100,,\n"
                "kelvin_to_F,numeric,K,°F,-200,500,,\n"
                "conc,numeric,mg/L,mg/L,0,100,,\n"
                "area_d,numeric,g/m2,g/m2,0,500,,\n"
                "flag,categorical,,,,,,ok\n",
                encoding="utf-8",
            )
            (iin / "obs.csv").write_text(
                "sample_id,temp_F,kelvin_to_F,conc,area_d,flag\n"
                "S01,68-77,273.15,0,12.5 g/m2,ok\n"
                "S02,[50; 59],310.15,12.5 ug/mL,20,ok\n"
                "S03,70.7,298.15,<LOD,30,ok\n"
                "S04,86.0,300.15,-999,40,ok\n",
                encoding="utf-8",
            )
            iout = Path(idir) / "out"
            rc, ir, _ = _run_case(runner, iin, iout)
            cleaned_files = list((iout / "tables").glob("cleaned_*.csv"))
            ck.add(rc == 0 and ir.get("status") == "ok" and ir.get("validation", {}).get("passed") is True
                   and len(cleaned_files) == 1,
                   f"interval/K->F/dict-CSV case passes cleanly (status={ir.get('status')!r}, tables={len(cleaned_files)})")
            if cleaned_files:
                ctext = cleaned_files[0].read_text(encoding="utf-8")
                ck.add("20-25" in ctext and "[10, 15]" in ctext and "22.5" not in ctext,
                       "intervals preserved without fabricating midpoints (68-77°F->20-25°C, [50;59]°F->[10,15]°C)")
                ck.add(",0.0," in ctext or ",0," in ctext, "true zero preserved as 0 (not nulled)")
            oc_bind = ir.get("output_contract_binding", {})
            ck.add("output_dir" not in oc_bind and oc_bind.get("intervals") == "intervals",
                   f"dynamic JSON-Schema output_contract parsed cleanly ({oc_bind})")
            rts = ir.get("unit_conversion", {}).get("roundtrip", [])
            ck.add(bool(rts) and all(r.get("passed") and r.get("n_checked", 0) >= 6 for r in rts),
                   f"unit roundtrips pass for scalars, intervals, and K->°F ({[(r.get('n_passed'), r.get('n_failed')) for r in rts]})")

        # 5. Context-safe deduplication & composite PK
        with tempfile.TemporaryDirectory(prefix="skill-dedupe-") as dd:
            din = Path(dd) / "in_auto"
            din.mkdir()
            (din / "case.json").write_text('{"case_id":"context-dedupe"}', encoding="utf-8")
            (din / "batches.csv").write_text(
                "sample_id,batch,val\n"
                "S01,B1,10\n"
                "S01,B2,15\n"
                " s01 ,b1,10\n",
                encoding="utf-8",
            )
            dout = Path(dd) / "out_auto"
            rc, dr, _ = _run_case(runner, din, dout)
            dup_s = dr.get("duplicates", {}).get("summaries", [{}])[0]
            ck.add(rc == 0 and dr.get("status") == "ok" and dup_s.get("n_duplicate_rows_removed") == 1
                   and "batch" in dup_s.get("key_columns", []),
                   f"auto-key includes context column 'batch' and keeps B1+B2 while removing near-dup (keys={dup_s.get('key_columns')})")

            din2 = Path(dd) / "in_conflict"
            din2.mkdir()
            (din2 / "case.json").write_text('{"case_id":"auto-conflict"}', encoding="utf-8")
            (din2 / "no_pk.csv").write_text("sample_id,val\nS01,10\nS01,25\n", encoding="utf-8")
            dout2 = Path(dd) / "out_conflict"
            rc2, dr2, _ = _run_case(runner, din2, dout2)
            dup_s2 = dr2.get("duplicates", {}).get("summaries", [{}])[0]
            ck.add(rc2 == 0 and dup_s2.get("n_duplicate_rows_removed") == 0 and len(dup_s2.get("ambiguous_key_conflicts", [])) == 1,
                   "auto-key without explicit PK retains conflicting rows for review instead of silently deleting")

            din3 = Path(dd) / "in_comp_pk"
            din3.mkdir()
            (din3 / "case.json").write_text('{"case_id":"composite-pk"}', encoding="utf-8")
            (din3 / "workorder.md").write_text("组合主键为 (sample_id, batch)，按组合主键去重保留首次出现。\n", encoding="utf-8")
            (din3 / "comp.csv").write_text("sample_id,batch,val\nS01,B1,10\nS01,B2,15\nS01,B1,12\n", encoding="utf-8")
            dout3 = Path(dd) / "out_comp_pk"
            rc3, dr3, _ = _run_case(runner, din3, dout3)
            dup_s3 = dr3.get("duplicates", {}).get("summaries", [{}])[0]
            ck.add(rc3 == 0 and dup_s3.get("key_columns") == ["sample_id", "batch"]
                   and dup_s3.get("n_duplicate_rows_removed") == 1 and dup_s3.get("n_conflict_groups") == 1,
                   f"composite PK from workorder removes conflicting duplicate while keeping B2 (keys={dup_s3.get('key_columns')})")

        # 6. IQR + MAD outlier accuracy + SQLite integer ID preservation
        with tempfile.TemporaryDirectory(prefix="skill-outliers-sql-") as sd:
            import sqlite3
            sin = Path(sd) / "in"
            sin.mkdir()
            (sin / "case.json").write_text('{"case_id":"outliers-and-sqlite"}', encoding="utf-8")
            con = sqlite3.connect(str(sin / "lab.sqlite"))
            con.execute("CREATE TABLE measures (record_id INTEGER, x REAL)")
            vals = [10, 11, 10, 12, 11, 10, 11, 12, 10, 11, 12, 50]
            for idx, v in enumerate(vals, 1):
                con.execute("INSERT INTO measures VALUES (?, ?)", (idx if idx < 12 else None, v))
            con.commit()
            con.close()
            sout = Path(sd) / "out"
            rc, sr, _ = _run_case(runner, sin, sout)
            ocol = next(iter(sr.get("outliers", {}).values()), {}).get("columns", {}).get("x", {})
            cfiles_sq = list((sout / "tables").glob("cleaned_*.csv"))
            cfile = cfiles_sq[0].read_text(encoding="utf-8") if cfiles_sq else ""
            ck.add(rc == 0 and sr.get("status") == "ok" and ocol.get("n_outliers_iqr") == 1 and ocol.get("n_outliers_mad") == 1
                   and ocol.get("thresholds", {}).get("mad") == 1.0 and len(ocol.get("flagged_records", [])) == 1,
                   f"IQR+MAD outlier flagging accurate (iqr={ocol.get('n_outliers_iqr')}, mad={ocol.get('n_outliers_mad')}, mad_val={ocol.get('thresholds', {}).get('mad')})")
            ck.add("\n1,10" in cfile and "1.0,10" not in cfile and ",50" in cfile,
                   "SQLite integer IDs preserved without float '.0' promotion and outlier row retained")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package", default=None, help="package root (default: parent of scripts/)")
    ap.add_argument("--run-example", action="store_true", help="run examples/example_input end-to-end and smoke-test empty input")
    ap.add_argument("--result", default=None, help="validate a result directory or result.json")
    ap.add_argument("--case", default=None, help="case.json to check output_contract against (with --result)")
    args = ap.parse_args()
    root = Path(args.package).resolve() if args.package else Path(__file__).resolve().parents[1]
    ck = Checker()
    check_static(root, ck)
    if args.run_example:
        run_example(root, ck)
    if args.result:
        rp = Path(args.result)
        if rp.is_dir():
            rp = rp / "result.json"
        check_result(rp, Path(args.case) if args.case else None, ck, "result")
    return ck.report()


if __name__ == "__main__":
    raise SystemExit(main())
