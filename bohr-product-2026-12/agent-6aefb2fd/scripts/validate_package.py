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
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]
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
            data.decode("utf-8")
        except UnicodeDecodeError:
            non_utf8.append(rel)
    ck.add(total < MAX_TOTAL_BYTES, f"total size {total} B < {MAX_TOTAL_BYTES} B (1.8 MiB)")
    ck.add(not big, "each file <= 500 KB" + (f"; oversized: {big}" if big else ""))
    ck.add(not non_utf8, "all files are UTF-8 text" + (f"; non-UTF8: {non_utf8}" if non_utf8 else ""))
    ck.add(not binary, "no binary/document/archive/cache artifacts" + (f"; found: {binary}" if binary else ""))
    ck.add(not cache_hits, "no __pycache__ or .pyc files" + (f"; found: {cache_hits}" if cache_hits else ""))
    ck.add(not symlinks, "no symbolic links" + (f"; found: {symlinks}" if symlinks else ""))

    secret_hits: list[str] = []
    for p in files:
        if p.is_symlink():
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except Exception:
            continue
        rel = p.relative_to(root).as_posix()
        for pat in SECRET_PATTERNS:
            if pat.search(txt):
                secret_hits.append(rel)
                break
    ck.add(not secret_hits, "no hardcoded secrets or private keys" + (f"; matched: {secret_hits}" if secret_hits else ""))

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
        ck.add(all(re.search(rf"^#{{1,3}}\s*{k}\s*$", t, re.M) for k in ("好任务", "好作品", "好效果")),
               "SUBMISSION.md has exact 好任务 / 好作品 / 好效果 section headings")
    gh = root / "GITHUB_URL.txt"
    ck.add(gh.is_file(), "GITHUB_URL.txt exists")
    if gh.is_file():
        first_line = (gh.read_text(encoding="utf-8").splitlines() or [""])[0].strip()
        ck.add(first_line.startswith("https://github.com/"), f"GITHUB_URL.txt has valid GitHub URL ({first_line})")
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
    repro = result_path.parent / "reproduce_manifest.json"
    ck.add(repro.is_file(), f"{tag}: reproduce_manifest.json exists")
    if repro.is_file():
        try:
            man = json.loads(repro.read_text(encoding="utf-8"))
            snaps = (man.get("input_snapshot") or []) + (man.get("code_snapshot") or [])
            ck.add(bool(man.get("code_snapshot")), f"{tag}: reproduce_manifest has code_snapshot ({len(man.get('code_snapshot') or [])} files)")
            ok_snap = all((result_path.parent / s["path"]).is_file() for s in snaps)
            ck.add(ok_snap, f"{tag}: all reproduce_manifest snapshot files exist ({len(snaps)} files)")
        except Exception as exc:
            ck.add(False, f"{tag}: reproduce_manifest.json parses ({exc})")
    tjsonl = result_path.parent / "trace.jsonl"
    ck.add(tjsonl.is_file(), f"{tag}: trace.jsonl exists")
    if tjsonl.is_file() and isinstance(result.get("trace"), dict):
        lines = [ln for ln in tjsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
        ck.add(len(lines) == result["trace"].get("n_events") == len(result.get("pipeline") or []),
               f"{tag}: trace.jsonl lines ({len(lines)}) == trace.n_events ({result['trace'].get('n_events')}) == pipeline ({len(result.get('pipeline') or [])})")


def _run_adversarial_suite(runner: Path, ck: Checker) -> None:
    import sqlite3
    # 1. Corrupt case.json + unreadable file smoke check
    with tempfile.TemporaryDirectory(prefix="skill-corrupt-") as cd:
        cin = Path(cd) / "input"
        cin.mkdir()
        (cin / "case.json").write_text("{bad json", encoding="utf-8")
        (cin / "bad.sqlite").write_bytes(b"not a valid sqlite file")
        cout = Path(cd) / "out"
        cp = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(cin), "--output", str(cout)],
                            capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
        ck.add(cp.returncode == 0, "corrupt-input smoke run exits 0 (no crash)")
        check_result(cout / "result.json", None, ck, "corrupt")
        if (cout / "result.json").is_file():
            cr = json.loads((cout / "result.json").read_text(encoding="utf-8-sig"))
            ck.add(cr.get("status") == "failed" and bool(cr.get("errors")),
                   f"corrupt input fails honestly with errors (status={cr.get('status')!r}, n_errors={len(cr.get('errors') or [])})")

    # 2. Multi-table SQLite + units + duplicates + outliers + dynamic contract + grouped bar + question branches
    with tempfile.TemporaryDirectory(prefix="skill-sqlite-") as sd:
        sin = Path(sd) / "input"
        sin.mkdir()
        db_path = sin / "lab.sqlite"
        con = sqlite3.connect(str(db_path))
        con.execute("CREATE TABLE experiments (sample_id TEXT, group_name TEXT, dose TEXT, temp_k TEXT, response REAL, note TEXT)")
        rows = [
            ("S01", "Ctrl", "10 mg", "298.15 K", 12.1, "ok"),
            ("S02", "Ctrl", "20 mg", "300.15 K", 14.3, "ok"),
            ("S03", "Ctrl", "0.03 g", "302.15 K", 16.0, "ok"),
            ("S04", "Ctrl", "40 mg", "305.15 K", 18.2, "ok"),
            ("S05", "Treat", "10 mg", "298.15 K", 15.5, "ok"),
            ("S06", "Treat", "20 mg", "300.15 K", 18.1, "ok"),
            ("S07", "Treat", "0.03 g", "302.15 K", 20.4, "ok"),
            ("S08", "Treat", "40 mg", "305.15 K", 23.0, "ok"),
            ("S08", "Treat", "40 mg", "305.15 K", 23.0, "dup"),  # duplicate primary key
            ("S09", "Treat", "NA", "306.15 K", 99.0, "outlier_and_missing"),
            ("S10", "Ctrl", "50 mg", "<LOD", 20.5, "bdl"),
            ("S11", "Treat", "50 mg", "308.15 K", 25.1, "ok"),
        ]
        con.executemany("INSERT INTO experiments VALUES (?, ?, ?, ?, ?, ?)", rows)
        con.execute("CREATE TABLE batch_log (batch_id TEXT, metric_a REAL, metric_b REAL)")
        con.executemany("INSERT INTO batch_log VALUES (?, ?, ?)", [("B1", 1.0, 2.0), ("B2", 2.0, 4.1), ("B3", 3.0, 5.9), ("B4", 4.0, 8.2)])
        con.commit()
        con.close()
        case_obj = {
            "case_id": "sqlite-adversarial",
            "primary_table": "lab.sqlite::experiments",
            "target": "response",
            "fields": {
                "sample_id": {"primary_key": True},
                "dose": {"type": "numeric", "unit": "mg", "target_unit": "mg"},
                "temp_k": {"type": "numeric", "unit": "K", "target_unit": "C"},
                "group_name": {"type": "categorical", "allowed": ["Ctrl", "Treat"]},
            },
            "questions": [
                "response 受 dose 的影响如何？",
                "Ctrl 和 Treat 两组在 response 上是否有差异？",
                "数据集的缺失值、重复记录和离群值情况如何？",
                "batch_log 中 metric_a 与 metric_b 的相关性如何？",
                "请做生存分析预测未来三年市场趋势。",
            ],
            "figures": [
                {"type": "category_bar", "column": "group_name", "group_by": "note"},
                {"type": "group_compare", "value": "response", "group_by": "group_name"},
                {"type": "scatter", "x": "dose", "y": "response", "group_by": "group_name"},
            ],
            "output_contract": {
                "result_json": "result.json",
                "result_json_fields": [
                    "summary", "dataset", "field_mapping", "cleaning", "missing_values",
                    "outliers", "duplicates", "unit_conversion", "statistics", "inference",
                    "correlations", "regression", "figures", "questions", "answers",
                    "interpretation", "reproducibility", "trace", "validation",
                ],
            },
        }
        (sin / "case.json").write_text(json.dumps(case_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        sout = Path(sd) / "out"
        sp = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(sin), "--output", str(sout)],
                            capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
        ck.add(sp.returncode == 0, "sqlite multi-table adversarial run exits 0" + (f"; stderr: {sp.stderr[-300:]}" if sp.returncode else ""))
        check_result(sout / "result.json", sin / "case.json", ck, "sqlite-adv")
        if (sout / "result.json").is_file():
            sr = json.loads((sout / "result.json").read_text(encoding="utf-8-sig"))
            ans = {a["question_id"]: a for a in sr.get("answers", [])}
            ck.add(sr.get("status") == "ok", f"sqlite-adv status is 'ok' ({sr.get('status')!r})")
            ck.add(ans.get("Q1", {}).get("status") == "supported" and "response ~ dose" in (ans.get("Q1", {}).get("answer") or ""),
                   "sqlite-adv Q1 regression direction resolved (response ~ dose)")
            ck.add(ans.get("Q2", {}).get("status") == "supported", "sqlite-adv Q2 group comparison supported")
            ck.add(ans.get("Q3", {}).get("status") == "supported", "sqlite-adv Q3 QC/missing/duplicate/outlier question supported")
            ck.add(ans.get("Q4", {}).get("status") == "supported" and ans.get("Q4", {}).get("table") == "lab.sqlite::batch_log",
                   "sqlite-adv Q4 secondary SQLite table question supported")
            ck.add(ans.get("Q5", {}).get("status") == "unsupported", "sqlite-adv Q5 unimplemented survival/market question honestly unsupported")
            bindings = sr.get("output_contract_binding") or {}
            ck.add(all(v != "fallback_summary" for v in bindings.values()),
                   f"sqlite-adv all output_contract fields bound without fallback ({bindings})")
            dups = (sr.get("duplicates") or {}).get("lab.sqlite::experiments") or {}
            ck.add(dups.get("n_duplicate_rows_removed") == 1, f"sqlite-adv removed 1 duplicate row ({dups.get('n_duplicate_rows_removed')})")
            convs = (sr.get("unit_conversion") or {}).get("lab.sqlite::experiments") or {}
            ck.add("dose" in convs and "temp_k" in convs, f"sqlite-adv converted units for dose & temp_k ({list(convs.keys())})")

    # 3. Numeric-only dataset (like Concrete) where inference=[] must still pass validation
    with tempfile.TemporaryDirectory(prefix="skill-numonly-") as nd:
        nin = Path(nd) / "input"
        nin.mkdir()
        (nin / "data.csv").write_text(
            "x1,x2,strength\n10,2,25.1\n12,3,29.4\n14,2,33.0\n16,4,38.2\n18,3,41.5\n20,5,46.8\n22,4,50.1\n24,6,55.0\n",
            encoding="utf-8",
        )
        (nin / "case.json").write_text(json.dumps({
            "case_id": "numeric-only-smoke",
            "target": "strength",
            "output_contract": {"result_json_fields": ["summary", "statistics", "inference", "regression", "figures", "validation"]},
        }), encoding="utf-8")
        nout = Path(nd) / "out"
        np_proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(nin), "--output", str(nout)],
                                 capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
        ck.add(np_proc.returncode == 0, "numeric-only run exits 0")
        check_result(nout / "result.json", nin / "case.json", ck, "numeric-only")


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
        if (out / "result.json").is_file():
            er_ex = json.loads((out / "result.json").read_text(encoding="utf-8-sig"))
            ans_ex = {a["question_id"]: a for a in er_ex.get("answers", [])}
            ck.add(ans_ex.get("Q1", {}).get("status") == "supported" and ans_ex.get("Q2", {}).get("status") == "supported",
                   "example: Q1 & Q2 supported")
            ck.add(ans_ex.get("Q3", {}).get("status") == "unsupported", "example: Q3 market forecast honestly unsupported")
        # A missing/corrupt-input smoke check: the runner must not crash.
        with tempfile.TemporaryDirectory(prefix="skill-empty-") as ed:
            empty_in = Path(ed) / "input"
            empty_in.mkdir()
            (empty_in / "case.json").write_text('{"case_id":"empty-smoke"}', encoding="utf-8")
            eout = Path(ed) / "out"
            try:
                ep = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(empty_in), "--output", str(eout)],
                                    capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
                ck.add(ep.returncode == 0, "empty-input smoke run exits 0 (no crash)")
                check_result(eout / "result.json", empty_in / "case.json", ck, "empty-smoke")
                if (eout / "result.json").is_file():
                    er = json.loads((eout / "result.json").read_text(encoding="utf-8-sig"))
                    ck.add(er.get("status") in {"failed", "partial"} and er.get("errors"),
                           f"empty input is reported honestly without fabricating results (status={er.get('status')!r})")
                else:
                    ck.add(False, "empty input still writes an honest result.json")
            except Exception as exc:
                ck.add(False, f"empty-input smoke run raised {exc}")
        _run_adversarial_suite(runner, ck)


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
