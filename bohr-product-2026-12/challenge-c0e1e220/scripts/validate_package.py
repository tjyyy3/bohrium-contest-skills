#!/usr/bin/env python3
"""Local package validator and comprehensive self-test suite for the Skill submission.

Static checks (always): Skill bundle text-only limits (<=48 files, <1.8 MB), UTF-8,
zero binaries/caches/symlinks/secrets, required docs (SKILL.md, SUBMISSION.md,
GITHUB_URL.txt, requirements.txt, examples/) and one runnable entry script.
Behaviour checks (optional):
  --run-example : runs examples/example_input end-to-end + empty-input smoke test
  --run-tests   : runs full statistical rigor & edge-case verification suite
  --result      : validates a result directory or result.json against output_contract

Usage:
    python -B -X utf8 scripts/validate_package.py
    python -B -X utf8 scripts/validate_package.py --run-example
    python -B -X utf8 scripts/validate_package.py --run-example --run-tests
    python -B -X utf8 scripts/validate_package.py --result /app/output --case /input/case.json
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_FILES = 48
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
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{25,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:api_key|secret_key|access_token|password)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}['\"]"),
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
    ck.add(total <= MAX_TOTAL_BYTES, f"total size {total} B <= {MAX_TOTAL_BYTES} B (< 1.8 MB)")
    ck.add(not big, "each file <= 500 KB" + (f"; oversized: {big}" if big else ""))
    ck.add(not non_utf8, "all files are UTF-8 text" + (f"; non-UTF8: {non_utf8}" if non_utf8 else ""))
    ck.add(not binary, "no binary/document/archive/cache artifacts" + (f"; found: {binary}" if binary else ""))
    ck.add(not cache_hits, "no __pycache__ or .pyc files" + (f"; found: {cache_hits}" if cache_hits else ""))
    ck.add(not symlinks, "no symbolic links" + (f"; found: {symlinks}" if symlinks else ""))
    ck.add(not secret_hits, "zero secrets/API keys/private keys" + (f"; found: {secret_hits}" if secret_hits else ""))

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
        ck.add(all(re.search(rf"^##\s+{k}", t, re.M) for k in ("好任务", "好作品", "好效果")),
               "SUBMISSION.md has exact 好任务 / 好作品 / 好效果 sections")

    gh = root / "GITHUB_URL.txt"
    ck.add(gh.is_file(), "GITHUB_URL.txt exists")
    if gh.is_file():
        first_line = (gh.read_text(encoding="utf-8").splitlines() or [""])[0].strip()
        ck.add(first_line.startswith("https://github.com/"), f"GITHUB_URL.txt line 1 is valid GitHub URL ({first_line})")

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
    if isinstance(oc, dict):
        fields = oc.get("result_json_fields") or oc.get("required") or case.get("result_json_fields") or []
    elif isinstance(oc, list):
        fields = oc
    else:
        fields = case.get("result_json_fields") or []
    return [str(f) for f in fields if str(f).strip()] if isinstance(fields, list) else []


def check_result(result_path: Path, case_path: Path | None, ck: Checker, tag: str, expect_ok: bool = True) -> dict | None:
    if not result_path.is_file():
        ck.add(False, f"{tag}: result.json exists at {result_path}")
        return None
    try:
        def _reject_const(v):
            raise ValueError(f"disallowed JSON constant: {v}")
        result = json.loads(result_path.read_text(encoding="utf-8-sig"), parse_constant=_reject_const)
    except Exception as exc:
        ck.add(False, f"{tag}: result.json parses strictly as JSON ({exc})")
        return None
    ck.add(isinstance(result, dict), f"{tag}: result.json root is an object")
    ck.add(bool(result.get("case_id")), f"{tag}: result.json has case_id")
    status = result.get("status")
    ck.add(status in {"ok", "partial", "failed"}, f"{tag}: status is honest ({status!r})")
    validation = result.get("validation")
    ck.add(isinstance(validation, dict), f"{tag}: validation object present")
    if isinstance(validation, dict):
        # Never allow contradictory status="ok" with validation.passed=False
        ck.add(not (status == "ok" and validation.get("passed") is not True),
               f"{tag}: no contradictory status/validation (status={status!r}, passed={validation.get('passed')})")
        if expect_ok:
            ck.add(validation.get("passed") is True and validation.get("n_fail") == 0,
                   f"{tag}: validation.passed is true and n_fail==0 (n_fail={validation.get('n_fail')})")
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
    return result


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
        ck.add(proc.returncode == 0, f"example run exits 0" + (f"; stderr tail: {proc.stderr[-500:]}" if proc.returncode else ""))
        res = check_result(out / "result.json", ex_in / "case.json", ck, "example", expect_ok=True)
        if res:
            ans = res.get("answers") or []
            ck.add(len(ans) == 3 and ans[0].get("status") == "supported" and ans[1].get("status") == "supported" and ans[2].get("status") == "unsupported",
                   "example: Q1/Q2 supported and Q3 unsupported (no fabricated forecast)")
        # Empty-input smoke check
        with tempfile.TemporaryDirectory(prefix="skill-empty-") as ed:
            empty_in = Path(ed) / "input"
            empty_in.mkdir()
            (empty_in / "case.json").write_text('{"case_id":"empty-smoke"}', encoding="utf-8")
            eout = Path(ed) / "out"
            try:
                ep = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(empty_in), "--output", str(eout)],
                                    capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
                ck.add(ep.returncode == 0, "empty-input smoke run exits 0 (no crash)")
                if (eout / "result.json").is_file():
                    er = json.loads((eout / "result.json").read_text(encoding="utf-8-sig"))
                    ck.add(er.get("status") == "failed" and bool(er.get("errors")) and isinstance(er.get("validation"), dict),
                           f"empty input reports status='failed' with errors & validation (status={er.get('status')!r})")
                else:
                    ck.add(False, "empty input still writes an honest result.json")
            except Exception as exc:
                ck.add(False, f"empty-input smoke run raised {exc}")


def run_tests(root: Path, ck: Checker) -> None:
    """Comprehensive statistical rigor, routing, diagnostics & edge-case self-tests."""
    scripts_dir = root / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import numpy as np
    import pandas as pd
    import sci_core as sc
    import stats_core as st

    rng = np.random.default_rng(20261224)

    # 1. MAD modified Z-score formula verification (Iglewicz-Hoaglin: 0.6745*|x-med|/MAD > 3.5)
    normal_vals = np.array([10.0, 10.2, 9.8, 10.1, 9.9, 10.3, 9.7, 10.0, 10.1, 9.9, 25.0])
    d_mad = st.describe_series(normal_vals)
    ck.add(d_mad["n_outliers_mad"] == 1 and d_mad["n_outliers_iqr"] == 1,
           f"unit: MAD modified Z & IQR detect exact 1 outlier (mad={d_mad['n_outliers_mad']}, iqr={d_mad['n_outliers_iqr']})")

    # 2. Automatic two-group routing: Student t, Welch t, Mann-Whitney U
    df_student = pd.DataFrame({
        "g": ["A"] * 20 + ["B"] * 20,
        "y": np.concatenate([rng.normal(10.0, 1.0, 20), rng.normal(12.0, 1.0, 20)]),
    })
    r_stu = st.compare_groups(df_student, "y", "g")
    ck.add(r_stu["method"] == "student_t" and r_stu["p_value"] < 0.01 and r_stu["effect_size"]["hedges_g"] is not None
           and r_stu["ci95_mean_difference"][0] is not None and r_stu["effect_size"]["ci95_hedges_g"][0] is not None,
           f"unit: equal-var normal -> student_t (method={r_stu['method']}, p={r_stu['p_value']:.3g}, g={r_stu['effect_size']['hedges_g']:.3f})")

    df_welch = pd.DataFrame({
        "g": ["A"] * 25 + ["B"] * 25,
        "y": np.concatenate([rng.normal(10.0, 0.4, 25), rng.normal(12.0, 4.5, 25)]),
    })
    r_wel = st.compare_groups(df_welch, "y", "g")
    ck.add(r_wel["method"] == "welch_t" and r_wel["df"] is not None and r_wel["assumptions"]["variance"]["equal_variance_at_alpha"] is False,
           f"unit: unequal-var normal -> welch_t (method={r_wel['method']}, df={r_wel['df']:.2f})")

    df_skew = pd.DataFrame({
        "g": ["A"] * 18 + ["B"] * 18,
        "y": np.concatenate([rng.exponential(1.0, 18), rng.exponential(5.0, 18) + 2.0]),
    })
    r_mw = st.compare_groups(df_skew, "y", "g")
    ck.add(r_mw["method"] == "mann_whitney_u" and r_mw["effect_size"]["rank_biserial"] is not None
           and r_mw["ci95_hodges_lehmann"][0] is not None,
           f"unit: skewed small sample -> mann_whitney_u + Hodges-Lehmann & rank-biserial CI (method={r_mw['method']})")

    # 3. Three-group routing + exact post-hoc: ANOVA+Tukey, Welch-ANOVA+Games-Howell, Kruskal-Wallis+Dunn
    df_anova = pd.DataFrame({
        "g": ["G1"] * 20 + ["G2"] * 20 + ["G3"] * 20,
        "y": np.concatenate([rng.normal(5.0, 1.0, 20), rng.normal(7.5, 1.0, 20), rng.normal(10.0, 1.0, 20)]),
    })
    r_an = st.compare_groups(df_anova, "y", "g")
    ck.add(r_an["method"] == "one_way_anova" and r_an["effect_size"]["eta_squared"] is not None
           and r_an["effect_size"].get("ci95_eta_squared", [None])[0] is not None
           and len(r_an.get("pairwise", [])) == 3 and r_an["pairwise"][0]["method"] == "tukey_hsd",
           f"unit: 3-group normal equal-var -> one_way_anova + tukey_hsd + eta^2 CI (eta2={r_an['effect_size']['eta_squared']:.3f})")

    df_wanova = pd.DataFrame({
        "g": ["G1"] * 25 + ["G2"] * 25 + ["G3"] * 25,
        "y": np.concatenate([rng.normal(5.0, 0.3, 25), rng.normal(8.0, 2.5, 25), rng.normal(13.0, 5.0, 25)]),
    })
    r_wa = st.compare_groups(df_wanova, "y", "g")
    ck.add(r_wa["method"] == "welch_anova" and len(r_wa.get("pairwise", [])) == 3 and r_wa["pairwise"][0]["method"] == "games_howell",
           f"unit: 3-group normal unequal-var -> welch_anova + games_howell (method={r_wa['method']})")

    df_kw = pd.DataFrame({
        "g": ["G1"] * 18 + ["G2"] * 18 + ["G3"] * 18,
        "y": np.concatenate([rng.exponential(0.5, 18), rng.exponential(3.0, 18) + 1.0, rng.exponential(8.0, 18) + 4.0]),
    })
    r_kw = st.compare_groups(df_kw, "y", "g")
    ck.add(r_kw["method"] == "kruskal_wallis" and r_kw["effect_size"]["epsilon_squared"] is not None
           and len(r_kw.get("pairwise", [])) == 3 and r_kw["pairwise"][0]["method"] == "dunn"
           and r_kw["pairwise"][0].get("p_adj_holm") is not None and r_kw["pairwise"][0].get("p_adj_bh") is not None,
           f"unit: 3-group skewed -> kruskal_wallis + dunn (Holm & BH) (method={r_kw['method']})")

    # 4. Paired tests: paired_t and wilcoxon_signed_rank
    base_x = rng.normal(50.0, 5.0, 18)
    df_pt = pd.DataFrame({"pre": base_x, "post": base_x + rng.normal(3.0, 1.0, 18)})
    r_pt = st.compare_paired_columns(df_pt, "pre", "post")
    ck.add(r_pt["method"] == "paired_t" and r_pt["df"] == 17 and r_pt["effect_size"]["hedges_gz"] is not None,
           f"unit: normal paired diff -> paired_t (df={r_pt['df']}, p={r_pt['p_value']:.3g})")

    df_wx = pd.DataFrame({"pre": base_x, "post": base_x + np.concatenate([rng.exponential(2.0, 16), [35.0, 45.0]])})
    r_wx = st.compare_paired_columns(df_wx, "pre", "post")
    ck.add(r_wx["method"] == "wilcoxon_signed_rank" and r_wx["effect_size"]["rank_biserial"] is not None,
           f"unit: skewed paired diff -> wilcoxon_signed_rank (method={r_wx['method']})")

    # 5. Categorical association: Chi-square & sparse 2x2 Fisher exact
    df_chi = pd.DataFrame({
        "treat": ["A"] * 60 + ["B"] * 60,
        "resp": ["yes"] * 45 + ["no"] * 15 + ["yes"] * 20 + ["no"] * 40,
    })
    r_chi = st.categorical_association(df_chi, "treat", "resp")
    ck.add(r_chi["method"] == "chi_square" and r_chi["cramers_v"] is not None and r_chi["ci95_cramers_v"][0] is not None,
           f"unit: adequate 2x2 -> chi_square + Cramer's V 95% CI (V={r_chi['cramers_v']:.3f})")

    df_fish = pd.DataFrame({
        "treat": ["A"] * 7 + ["B"] * 7,
        "resp": ["yes"] * 6 + ["no"] * 1 + ["yes"] * 1 + ["no"] * 6,
    })
    r_fish = st.categorical_association(df_fish, "treat", "resp")
    ck.add(r_fish["method"] == "fisher_exact" and r_fish["fisher_exact"]["ci95_odds_ratio"][0] is not None,
           f"unit: sparse 2x2 (expected<5) -> fisher_exact + OR 95% CI (p={r_fish['p_value']:.4g})")

    # 6. OLS diagnostics & Logistic regression diagnostics
    x1 = rng.normal(0, 1, 80)
    x2 = rng.normal(0, 1, 80)
    y_ols = 2.0 + 1.5 * x1 - 0.8 * x2 + rng.normal(0, 0.5, 80)
    r_ols = st.ols_fit(pd.DataFrame({"y": y_ols, "x1": x1, "x2": x2}), "y", ["x1", "x2"])
    ck.add(r_ols["status"] == "ok" and r_ols["ci95_r_squared"][0] is not None
           and r_ols["diagnostics"]["homoscedasticity_breusch_pagan"]["p_value"] is not None
           and r_ols["diagnostics"]["durbin_watson"] is not None
           and "x1" in r_ols["diagnostics"]["vif"]
           and r_ols["coefficients"][1]["se_hc3"] is not None,
           f"unit: OLS full diagnostics (R2={r_ols['r_squared']:.3f}, DW={r_ols['diagnostics']['durbin_watson']:.2f}, HC3+BP+VIF+Cook)")

    logits = -0.5 + 1.8 * x1 - 1.2 * x2
    probs = 1.0 / (1.0 + np.exp(-logits))
    y_bin = (rng.uniform(0, 1, 80) < probs).astype(int)
    r_log = st.logistic_fit(pd.DataFrame({"event": y_bin, "x1": x1, "x2": x2}), "event", ["x1", "x2"])
    ck.add(r_log["status"] == "ok" and r_log["lr_p_value"] < 0.01 and r_log["auc_roc"] > 0.7
           and r_log["coefficients"][1]["odds_ratio"] > 1.0 and r_log["coefficients"][1]["ci95_odds_ratio"][0] is not None,
           f"unit: Logistic regression + OR 95% CI + AUC + LR (AUC={r_log['auc_roc']:.3f}, LR p={r_log['lr_p_value']:.3g})")

    # 7. Constant / zero-variance & tiny sample edge cases (no ZeroDivisionError or NaN)
    df_const = pd.DataFrame({"g": ["A", "A", "A", "B", "B", "B"], "y": [5.0, 5.0, 5.0, 5.0, 5.0, 5.0]})
    r_const = st.compare_groups(df_const, "y", "g")
    ck.add(r_const["status"] == "ok" and r_const["method"] == "degenerate_zero_variance" and r_const["p_value"] == 1.0,
           "unit: constant/zero-variance groups handled without division-by-zero or NaN")

    df_tiny = pd.DataFrame({"g": ["A", "B"], "y": [1.0, 2.0]})
    r_tiny = st.compare_groups(df_tiny, "y", "g")
    ck.add(r_tiny["status"] == "insufficient_groups", "unit: tiny n=1 per group returns insufficient_groups honestly")

    # 8. Anti-causal-overclaiming guardrail check
    bad_audit = st.audit_interpretation_guardrails(["p=0.03 证明有效，说明温度升高导致产量上升。"])
    good_audit = st.audit_interpretation_guardrails([
        "p=0.03，Hedges g=0.8，统计显著不等同于实际重要性，观测关联不构成因果关系。",
        "在 α=0.05 下未拒绝原假设（不能据此证明无差异，需关注样本量与检验功效）。",
    ])
    ck.add(bad_audit["passed"] is False and good_audit["passed"] is True,
           "unit: interpretation guardrail catches causal overclaiming and passes rigorous phrasing")

    # 9. End-to-end integration tests via run_stats.py subprocess
    runner = root / "scripts" / "run_stats.py"

    # 9a. All-numeric Concrete-like dataset + custom arbitrary output_contract schema + SQLite input
    with tempfile.TemporaryDirectory(prefix="skill-concrete-sql-") as td:
        in_dir, out_dir = Path(td) / "in", Path(td) / "out"
        in_dir.mkdir()
        db_path = in_dir / "concrete_like.sqlite"
        con = sqlite3.connect(str(db_path))
        n_c = 60
        c_df = pd.DataFrame({
            "cement (kg/m3)": rng.normal(280, 60, n_c),
            "water (kg/m3)": rng.normal(180, 20, n_c),
            "age (days)": rng.choice([7, 14, 28, 56, 90, 180, 365], n_c),
            "strength (MPa)": 0.0,
        })
        c_df["strength (MPa)"] = 15.0 + 0.12 * c_df["cement (kg/m3)"] - 0.08 * c_df["water (kg/m3)"] + 0.02 * c_df["age (days)"] + rng.normal(0, 3.0, n_c)
        c_df.to_sql("measurements", con, index=False)
        con.close()
        case_obj = {
            "case_id": "concrete-sql-custom-contract",
            "target": "strength (MPa)",
            "output_contract": {
                "schema": {
                    "required": ["summary", "inference", "effect_sizes", "confidence_intervals",
                                 "assumptions", "regression", "interpretation", "custom_audit_slot"],
                }
            },
        }
        (in_dir / "case.json").write_text(json.dumps(case_obj, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(in_dir), "--output", str(out_dir), "--no-figures"],
                              capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
        ck.add(proc.returncode == 0, "e2e: all-numeric SQLite + custom nested schema runs cleanly")
        res_c = check_result(out_dir / "result.json", None, ck, "e2e-concrete-sql", expect_ok=True)
        if res_c:
            ck.add("custom_audit_slot" in res_c and res_c["custom_audit_slot"] is not None
                   and len(res_c["inference"]) >= 1 and len(res_c["regression"]["models"]) >= 1,
                   "e2e: all-numeric SQLite satisfies arbitrary output_contract & non-empty inference/OLS")

    # 9b. Integer-coded 3-class Wine-like dataset + paired longitudinal preservation check
    with tempfile.TemporaryDirectory(prefix="skill-wine-paired-") as td:
        in_dir, out_dir = Path(td) / "in", Path(td) / "out"
        in_dir.mkdir()
        w_df = pd.DataFrame({
            "class": [1] * 20 + [2] * 20 + [3] * 20,
            "alcohol": np.concatenate([rng.normal(13.7, 0.4, 20), rng.normal(12.2, 0.4, 20), rng.normal(13.1, 0.4, 20)]),
            "malic_acid": np.concatenate([rng.normal(2.0, 0.5, 20), rng.normal(1.9, 0.5, 20), rng.normal(3.4, 0.5, 20)]),
            "flavanoids": np.concatenate([rng.normal(3.0, 0.3, 20), rng.normal(2.1, 0.3, 20), rng.normal(0.8, 0.3, 20)]),
        })
        w_df.to_csv(in_dir / "wine_like.csv", index=False)
        case_w = {
            "case_id": "wine-int-class",
            "questions": ["alcohol 在不同 class 之间是否存在差异？", "数据是否满足正态性和方差齐性假设？"],
            "output_contract": {"result_json_fields": ["summary", "inference", "effect_sizes", "assumptions", "answers", "validation"]},
        }
        (in_dir / "case.json").write_text(json.dumps(case_w, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(in_dir), "--output", str(out_dir), "--no-figures"],
                              capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
        ck.add(proc.returncode == 0, "e2e: integer-coded 3-class Wine-like run exits 0")
        res_w = check_result(out_dir / "result.json", in_dir / "case.json", ck, "e2e-wine", expect_ok=True)
        if res_w:
            comps_w = res_w["statistics"]["comparisons"]
            ck.add(len(comps_w) >= 3 and comps_w[0]["n_groups"] == 3 and len(comps_w[0].get("pairwise", [])) == 3,
                   f"e2e: integer-coded class auto-detected as 3-group factor with post-hoc (n_comps={len(comps_w)}, method={comps_w[0]['method'] if comps_w else None})")
            ck.add(all(a.get("status") == "supported" for a in res_w.get("answers", [])),
                   "e2e: Wine-like comparison & assumption questions both supported")

    # 9c. Repeated-measures long table (paired rows MUST NOT be deleted as duplicates!) + binary logistic outcome
    with tempfile.TemporaryDirectory(prefix="skill-paired-long-") as td:
        in_dir, out_dir = Path(td) / "in", Path(td) / "out"
        in_dir.mkdir()
        subs = [f"P{i:02d}" for i in range(1, 21)]
        pre_v = rng.normal(100, 10, 20)
        post_v = pre_v + rng.normal(6, 2, 20)
        df_long = pd.DataFrame({
            "subject_id": subs + subs,
            "phase": ["pre"] * 20 + ["post"] * 20,
            "biomarker": np.concatenate([pre_v, post_v]),
            "outcome": (np.concatenate([pre_v, post_v]) > 103).astype(int),
        })
        df_long.to_csv(in_dir / "long_paired.csv", index=False)
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "paired-long-logistic",
            "target": "outcome",
            "output_contract": {"result_json_fields": ["summary", "cleaning", "inference", "regression", "validation"]},
        }), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(runner), "--input", str(in_dir), "--output", str(out_dir), "--no-figures"],
                              capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
        ck.add(proc.returncode == 0, "e2e: repeated-measures long table + binary outcome exits 0")
        res_p = check_result(out_dir / "result.json", in_dir / "case.json", ck, "e2e-paired-logistic", expect_ok=True)
        if res_p:
            n_out = res_p["cleaning"]["tables"][0]["summary"]["n_rows_out"]
            p_comps = res_p["statistics"].get("paired_comparisons", [])
            models_p = res_p["regression"].get("models", [])
            ck.add(n_out == 40, f"e2e: repeated-measures rows preserved (not dropped as duplicate subject_id: n_out={n_out})")
            ck.add(len(p_comps) >= 1 and p_comps[0]["paired"] is True,
                   f"e2e: paired longitudinal comparison auto-executed (n_paired={len(p_comps)})")
            ck.add(any(m.get("model") == "logistic_regression" for m in models_p),
                   "e2e: binary outcome automatically modeled with logistic regression")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package", default=None, help="package root (default: parent of scripts/)")
    ap.add_argument("--run-example", action="store_true", help="run examples/example_input end-to-end and smoke-test empty input")
    ap.add_argument("--run-tests", action="store_true", help="run comprehensive statistical rigor & edge-case tests")
    ap.add_argument("--result", default=None, help="validate a result directory or result.json")
    ap.add_argument("--case", default=None, help="case.json to check output_contract against (with --result)")
    args = ap.parse_args()
    root = Path(args.package).resolve() if args.package else Path(__file__).resolve().parents[1]
    ck = Checker()
    check_static(root, ck)
    if args.run_example:
        run_example(root, ck)
    if args.run_tests:
        run_tests(root, ck)
    if args.result:
        rp = Path(args.result)
        if rp.is_dir():
            rp = rp / "result.json"
        check_result(rp, Path(args.case) if args.case else None, ck, "result")
    return ck.report()


if __name__ == "__main__":
    raise SystemExit(main())
