#!/usr/bin/env python3
"""Command 1: Schema-agnostic case intake, multi-format fact extraction, and conflict/gap pre-audit."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    CANONICAL_PARAM_ALIASES,
    SIX_PILLARS,
    canonicalize_param_name,
    dump_json_strict,
    extract_numeric_tokens,
    extract_output_contract,
    extract_pdf_text,
    format_num_key,
    infer_file_role,
    load_json_strict,
    parse_csv_summary,
    parse_ini_entries,
    parse_json_entries,
    parse_numeric_with_unit,
    parse_simple_yaml,
    parse_toml_entries,
    read_text_safe,
    sha256_file,
    values_equivalent,
)

HIGH_SEVERITY_PARAMS: set[str] = {
    "learning_rate",
    "batch_size",
    "eval_batch_size",
    "test_batch_size",
    "epochs",
    "random_seed",
    "weight_decay",
    "dropout",
    "optimizer",
    "lr_scheduler",
    "repeats",
    "cv_folds",
    "split_ratio",
    "test_size",
    "val_size",
    "temperature",
    "ph",
    "concentration",
    "time_step",
    "grid_resolution",
    "precision",
    "max_seq_len",
    "early_stopping_patience",
}

TEXT_EXTENSIONS: set[str] = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".env",
    ".csv", ".tsv", ".tex", ".py", ".sh", ".bash", ".r", ".m", ".jl", ".cpp",
    ".c", ".h", ".js", ".ts", ".log", ".out", ".err", ".rst", ".bib", ".xml",
    ".html", ".sql",
}

_PROSE_PARAM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("learning_rate", re.compile(r"(?:learning\s+rate|init(?:ial)?\s+lr|base\s+lr|\blr\b|学习率)\s*(?:of|was|is|set\s+to|为|是|=|:|：)?\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)", re.IGNORECASE)),
    ("batch_size", re.compile(r"(?:batch\s*size|批(?:次)?大小)\s*(?:of|was|is|set\s+to|为|是|=|:|：)?\s*([0-9]+)", re.IGNORECASE)),
    ("epochs", re.compile(r"(?:for\s+([0-9]+)\s+epochs?|epochs?\s*(?:of|was|is|=|:)\s*([0-9]+)|early\s+stop(?:ped)?\s+at\s+epoch\s*(?:=|:)?\s*([0-9]+)|(?:训练|迭代)\s*([0-9]+)\s*(?:个)?(?:轮次?|epochs?)|第\s*([0-9]+)\s*轮早停)", re.IGNORECASE)),
    ("random_seed", re.compile(r"(?:random\s+seeds?|rng\s+seeds?|\bseeds?\b|随机种子)\s*(?:of|was|were|is|=|:|：|为)?\s*(\[?[0-9]+(?:\s*[,、]\s*[0-9]+)*\]?)", re.IGNORECASE)),
    ("dropout", re.compile(r"(?:dropout(?:\s+rate)?)\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)),
    ("weight_decay", re.compile(r"(?:weight\s+decay|l2\s+(?:decay|regularization))\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)", re.IGNORECASE)),
    ("optimizer", re.compile(r"(?:optimizer|优化器)\s*(?:was|is|used|为|=|:|：)?\s*\b(AdamW|Adam|SGD|RMSprop|Adagrad|L-BFGS|Lion)\b", re.IGNORECASE)),
    ("cv_folds", re.compile(r"\b([0-9]+)\s*[- ]?fold\b|([0-9]+)\s*折交叉验证", re.IGNORECASE)),
    ("repeats", re.compile(r"(?:across|over|repeated\s+for|重复)\s*([0-9]+)\s*(?:independent\s+)?(?:runs|repeats|replicates|trials|seeds|次)", re.IGNORECASE)),
    ("split_ratio", re.compile(r"(?:split(?:\s+ratio)?|划分(?:比例)?)\s*(?:of|is|was|为|=|:|：)?\s*([0-9]{1,2}\s*[/:\-]\s*[0-9]{1,2}(?:\s*[/:\-]\s*[0-9]{1,2})?)", re.IGNORECASE)),
    ("temperature", re.compile(r"(?:temperature|incubated\s+at|温度)\s*(?:of|at|was|is|为|=|:|：)?\s*([0-9]+(?:\.[0-9]+)?\s*(?:°C|℃|K))", re.IGNORECASE)),
    ("ph", re.compile(r"\bpH\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)),
    ("time_step", re.compile(r"(?:time\s*step|timestep|\bdt\b)\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\s*(?:fs|ps|ns|ms|s)?)", re.IGNORECASE)),
]

_LOG_KV_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_.\-]{1,35})\s*[:=]\s*(\"[^\"]+\"|'[^']+'|\[[^\]]+\]|[^\s,;|\)\]]+)"
)
_CLI_FLAG_RE = re.compile(
    r"--([A-Za-z][A-Za-z0-9_\-]{1,35})(?:=|\s+)(\"[^\"]+\"|'[^']+'|[^\s\\;&|]+)"
)
_PY_CONST_RE = re.compile(
    r"^\s*([A-Z][A-Z0-9_]{1,35})\s*=\s*(\"[^\"]+\"|'[^']+'|\[[^\]]+\]|[0-9.eE+\-]+|True|False)\b"
)
_SEED_CALL_RE = re.compile(
    r"(?:manual_seed|random\.seed|np\.random\.seed|set_seed|seed_everything)\(\s*([0-9]+)\s*\)"
)

_HW_RE = re.compile(
    r"(NVIDIA|A100|H100|V100|RTX\s*\d+|L40|T4|GPU|TPU|CPU|Xeon|EPYC|GB\s*(?:VRAM|RAM|memory)|Apple\s+M\d|spectrometer|microscope|PCR|HPLC|LC-MS|NMR)",
    re.IGNORECASE,
)
_SW_RE = re.compile(
    r"(Python\s*[0-9]+\.[0-9]+(?:\.[0-9]+)?|PyTorch\s*[0-9]+\.[0-9]+(?:\.[0-9]+)?|CUDA\s*[0-9]+\.[0-9]+|TensorFlow\s*[0-9]+\.[0-9]+|scikit-learn\s*[0-9.]+|NumPy\s*[0-9.]+|R\s+version\s+[0-9.]+|Ubuntu\s*[0-9.]+|Linux\s+[0-9.]+|GROMACS\s*[0-9.]+|VASP\s*[0-9.]+|LAMMPS\s*[0-9.]+)",
    re.IGNORECASE,
)
_COMMIT_RE = re.compile(r"\b(?:commit|git\s+rev|sha|revision)\s*[:=#]?\s*([0-9a-f]{7,40})\b", re.IGNORECASE)
_CMD_RE = re.compile(
    r"^\s*(?:[$#]\s*)?((?:python3?|torchrun|accelerate|bash|sh|Rscript|mpirun|srun|gmx|lmp|pytest)\s+.+)$"
)
_DATASET_VERSION_RE = re.compile(
    r"\b(?:v[0-9]+(?:\.[0-9]+)+|version\s+[0-9A-Za-z._\-]+|release\s+[0-9A-Za-z._\-]+|GSE[0-9]+|DOI:\s*\S+|PDB\s*[0-9A-Za-z]{4})\b",
    re.IGNORECASE,
)
_DATASET_SCALE_RE = re.compile(
    r"\b([0-9][0-9,]*(?:\.[0-9]+)?\s*(?:samples|instances|records|patients|subjects|molecules|compounds|images|documents|rows|examples|cells|genes|样本|条记录|例))\b|\b[nN]\s*=\s*([0-9][0-9,]*)\b",
    re.IGNORECASE,
)
_SPLIT_STRAT_RE = re.compile(
    r"\b(stratified|group[- ]?k[- ]?fold|temporal\s+split|time[- ]based\s+split|random\s+split|scaffold\s+split|leave-one-out|train/val/test|train/dev/test|k-fold|分层抽样|随机划分|时间划分|交叉验证)\b",
    re.IGNORECASE,
)
_BASELINE_RE = re.compile(
    r"\b(baseline|baselines|control\s+group|ablation|compared\s+(?:with|against|to)|benchmark|sota|基线|对照组|消融实验)\b",
    re.IGNORECASE,
)
_METRIC_RE = re.compile(
    r"\b(accuracy|acc|macro[- ]?f1|micro[- ]?f1|f1[- ]?score|auroc|auprc|auc|rmse|mae|mse|r2|r\^2|bleu|rouge|iou|map|ndcg|perplexity|p[- ]?value|wilcoxon|mann[- ]?whitney|t[- ]?test|anova|bonferroni|95%\s*ci|confidence\s+interval|mean\s*[±\+/-]+\s*(?:sd|std))\b",
    re.IGNORECASE,
)
_WARNING_LIMIT_RE = re.compile(
    r"\b(warning|error|oom|out\s+of\s+memory|nan\b|diverg|timeout|excluded|dropped|missing\s+value|class\s+imbalance|overfit|limitation|caveat|failure\s+mode|out-of-distribution|domain\s+shift|失效|局限|异常|缺失值)\b",
    re.IGNORECASE,
)
_STEP_MARKER_RE = re.compile(
    r"^\s*(?:(?:step|stage|phase)\s*[0-9]+|第[一二三四五六七八九十0-9]+步|[0-9]+\.\s+\*\*|[0-9]+\)\s+)",
    re.IGNORECASE,
)


def _collect_referenced_paths(obj: Any, found: list[str]) -> None:
    if isinstance(obj, str):
        s = obj.strip()
        if not s or s.startswith(("http://", "https://", "ftp://", "mailto:")):
            return
        if len(s) < 260 and ("/" in s or "\\" in s or Path(s).suffix.lower() in (TEXT_EXTENSIONS | {".pdf", ".docx", ".xlsx", ".pptx"})):
            if not any(ch in s for ch in ("\n", "\r", "\t")):
                if s not in found:
                    found.append(s)
    elif isinstance(obj, list):
        for item in obj:
            _collect_referenced_paths(item, found)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("output_contract", "output_schema", "expected_output", "expected_files", "expected_artifacts"):
                continue
            _collect_referenced_paths(v, found)


def _first_match_group(m: re.Match[str]) -> str | None:
    for g in m.groups():
        if g is not None and g.strip():
            return g.strip()
    return None


def _extract_from_file(
    rel_path: str,
    full_path: Path,
    role: str,
    text: str,
) -> dict[str, Any]:
    lines = text.splitlines()
    ext = full_path.suffix.lower()
    params: list[dict[str, Any]] = []
    seen_param_keys: set[tuple[str, int, str]] = set()

    def add_param(raw_key: str, value: str, line_no: int, via: str) -> None:
        val_clean = str(value).strip().strip("\"'")
        if not val_clean or len(val_clean) > 120:
            return
        canon = canonicalize_param_name(raw_key)
        # Skip noisy prose/log keys unless canonicalized or from structured config
        if via in ("log_kv", "code_const") and canon not in CANONICAL_PARAM_ALIASES.values():
            if raw_key.lower() not in CANONICAL_PARAM_ALIASES:
                return
        sig = (canon, line_no, val_clean.lower())
        if sig in seen_param_keys:
            return
        seen_param_keys.add(sig)
        num_val, unit = parse_numeric_with_unit(val_clean)
        snippet = lines[line_no - 1].strip()[:180] if 1 <= line_no <= len(lines) else ""
        params.append(
            {
                "canonical_name": canon,
                "raw_key": raw_key,
                "value": val_clean,
                "numeric_value": num_val,
                "unit": unit,
                "file": rel_path,
                "line": line_no,
                "role": role,
                "extractor": via,
                "snippet": snippet,
            }
        )

    # 1. Structured config formats
    if ext in (".yaml", ".yml"):
        for k, v, ln in parse_simple_yaml(text):
            add_param(k, v, ln, "yaml")
    elif ext == ".json" and role != "task_spec":
        for k, v, ln in parse_json_entries(text):
            add_param(k, v, ln, "json")
    elif ext == ".toml":
        for k, v, ln in parse_toml_entries(text):
            add_param(k, v, ln, "toml")
    elif ext in (".ini", ".cfg", ".env"):
        for k, v, ln in parse_ini_entries(text):
            add_param(k, v, ln, "ini")

    # 2. CSV / TSV summary
    table_summary = None
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        table_summary = parse_csv_summary(text, delimiter=delim)

    # 3. Code / Log / Prose line scanning
    hw_hits: list[dict[str, Any]] = []
    sw_hits: list[dict[str, Any]] = []
    commit_hits: list[dict[str, Any]] = []
    cmd_hits: list[dict[str, Any]] = []
    dataset_ver_hits: list[dict[str, Any]] = []
    dataset_scale_hits: list[dict[str, Any]] = []
    split_hits: list[dict[str, Any]] = []
    baseline_hits: list[dict[str, Any]] = []
    metric_hits: list[dict[str, Any]] = []
    warning_hits: list[dict[str, Any]] = []
    step_hits: list[dict[str, Any]] = []

    def cap_add(bucket: list[dict[str, Any]], line_no: int, text_line: str, cap: int = 12) -> None:
        if len(bucket) < cap:
            bucket.append({"file": rel_path, "line": line_no, "text": text_line.strip()[:200]})

    for line_no, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue

        if role in ("code", "log", "other"):
            for m in _CLI_FLAG_RE.finditer(line):
                add_param(m.group(1), m.group(2), line_no, "cli_flag")
            for m in _SEED_CALL_RE.finditer(line):
                add_param("random_seed", m.group(1), line_no, "seed_call")
            if role == "code":
                m_const = _PY_CONST_RE.match(line)
                if m_const:
                    add_param(m_const.group(1), m_const.group(2), line_no, "code_const")
            if role in ("log", "other"):
                for m in _LOG_KV_RE.finditer(line):
                    prefix_ctx = line[max(0, m.start() - 16) : m.start()].lower()
                    # Skip hypothetical/failure-condition clauses like "OOM when batch_size=64"
                    if re.search(r"\b(?:when|if|above|exceeding|at\s+higher)\s*$", prefix_ctx):
                        continue
                    add_param(m.group(1), m.group(2), line_no, "log_kv")

        if role in ("manuscript_draft", "dataset_doc", "pdf_paper", "log", "other"):
            for canon_key, pat in _PROSE_PARAM_PATTERNS:
                for m in pat.finditer(line):
                    val = _first_match_group(m)
                    if val:
                        add_param(canon_key, val, line_no, "prose_pattern")

        if _HW_RE.search(stripped):
            cap_add(hw_hits, line_no, stripped)
        if _SW_RE.search(stripped):
            cap_add(sw_hits, line_no, stripped)
        if _COMMIT_RE.search(stripped):
            cap_add(commit_hits, line_no, stripped)
        if _CMD_RE.match(line):
            cap_add(cmd_hits, line_no, stripped)
        if _DATASET_VERSION_RE.search(stripped):
            cap_add(dataset_ver_hits, line_no, stripped)
        if _DATASET_SCALE_RE.search(stripped):
            cap_add(dataset_scale_hits, line_no, stripped)
        if _SPLIT_STRAT_RE.search(stripped):
            cap_add(split_hits, line_no, stripped)
        if _BASELINE_RE.search(stripped):
            cap_add(baseline_hits, line_no, stripped)
        if _METRIC_RE.search(stripped):
            cap_add(metric_hits, line_no, stripped)
        if _WARNING_LIMIT_RE.search(stripped):
            cap_add(warning_hits, line_no, stripped)
        if _STEP_MARKER_RE.match(line):
            cap_add(step_hits, line_no, stripped)

    num_tokens = extract_numeric_tokens(text)
    unique_num_keys = sorted({format_num_key(tok["value"]) for tok in num_tokens})

    return {
        "params": params,
        "table_summary": table_summary,
        "hardware": hw_hits,
        "software": sw_hits,
        "commits": commit_hits,
        "commands": cmd_hits,
        "dataset_versions": dataset_ver_hits,
        "dataset_scales": dataset_scale_hits,
        "splits": split_hits,
        "baselines": baseline_hits,
        "metrics": metric_hits,
        "warnings_and_limitations": warning_hits,
        "step_markers": step_hits,
        "numeric_keys": unique_num_keys[:2000],
    }


def detect_conflicts(all_params: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for p in all_params:
        if p.get("role") == "task_spec":
            continue
        grouped.setdefault(p["canonical_name"], []).append(p)

    conflicts: list[dict[str, Any]] = []
    for canon, obs in sorted(grouped.items()):
        # Collapse duplicates within identical file+value
        distinct_clusters: list[dict[str, Any]] = []
        for item in obs:
            placed = False
            for cluster in distinct_clusters:
                if values_equivalent(cluster["representative"], item["value"]):
                    cluster["observations"].append(item)
                    placed = True
                    break
            if not placed:
                distinct_clusters.append(
                    {"representative": item["value"], "observations": [item]}
                )

        if len(distinct_clusters) <= 1:
            continue

        files_involved = {o["file"] for o in obs}
        roles_involved = {o["role"] for o in obs}
        severity = "high" if canon in HIGH_SEVERITY_PARAMS else "medium"
        # Same-file variation (e.g. a grid search table or multi-stage log) is medium unless high-priority cross-file
        if len(files_involved) == 1 and severity == "high":
            severity = "medium"

        guidance = (
            "Multiple distinct values observed across sources. Report every value with its exact "
            "file:line anchor, distinguish intended config from executed log where possible, "
            "and add an author confirmation item rather than silently picking one."
        )
        if "config" in roles_involved and "log" in roles_involved:
            guidance = (
                "Config file and runtime log disagree. Distinguish declared configuration from "
                "actual executed runtime record with exact file:line citations, and ask the author "
                "to confirm which setting produced the reported results."
            )

        conflicts.append(
            {
                "parameter": canon,
                "severity": severity,
                "distinct_values": [c["representative"] for c in distinct_clusters],
                "files_involved": sorted(files_involved),
                "observations": [
                    {
                        "file": o["file"],
                        "line": o["line"],
                        "role": o["role"],
                        "raw_key": o["raw_key"],
                        "value": o["value"],
                    }
                    for o in obs
                ],
                "guidance": guidance,
            }
        )
    return conflicts


def build_six_pillar_pre_audit(
    files_info: list[dict[str, Any]],
    all_params: list[dict[str, Any]],
    signals: dict[str, list[dict[str, Any]]],
    conflicts: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    param_names = {p["canonical_name"] for p in all_params if p.get("role") != "task_spec"}
    has_code_or_steps = bool(signals["step_markers"]) or any(
        f["role"] in ("code", "manuscript_draft", "pdf_paper") for f in files_info if f["readable"]
    )
    has_seed = "random_seed" in param_names
    has_repeats = "repeats" in param_names or "cv_folds" in param_names
    has_hw = bool(signals["hardware"])
    has_sw = bool(signals["software"])
    has_ds_ver = bool(signals["dataset_versions"])
    has_ds_scale = bool(signals["dataset_scales"])
    has_splits = bool(signals["splits"]) or ("split_ratio" in param_names)
    has_baselines = bool(signals["baselines"])
    has_metrics = bool(signals["metrics"])
    has_cmds = bool(signals["commands"]) or bool(signals["commits"])
    has_limits = bool(signals["warnings_and_limitations"])

    coverage = {
        "method_steps": {
            "evidence_status": "present" if has_code_or_steps else "missing",
            "step_markers_found": len(signals["step_markers"]),
        },
        "experimental_setup": {
            "evidence_status": "present" if (has_hw and has_sw and has_seed) else ("partial" if (has_hw or has_sw or has_seed or has_repeats) else "missing"),
            "hardware_found": has_hw,
            "software_found": has_sw,
            "random_seed_found": has_seed,
            "repeats_or_folds_found": has_repeats,
        },
        "parameters_and_provenance": {
            "evidence_status": "conflict" if conflicts else ("present" if all_params else "missing"),
            "parameters_extracted": len(all_params),
            "conflicts_detected": len(conflicts),
        },
        "datasets_and_splits": {
            "evidence_status": "present" if (has_ds_ver and has_ds_scale and has_splits) else ("partial" if (has_ds_ver or has_ds_scale or has_splits) else "missing"),
            "version_found": has_ds_ver,
            "scale_found": has_ds_scale,
            "split_protocol_found": has_splits,
        },
        "baselines_and_controls": {
            "evidence_status": "present" if (has_baselines and has_metrics) else ("partial" if (has_baselines or has_metrics) else "missing"),
            "baselines_found": has_baselines,
            "metrics_found": has_metrics,
        },
        "reproducibility_and_limitations": {
            "evidence_status": "present" if (has_cmds and has_limits) else ("partial" if (has_cmds or has_limits) else "missing"),
            "commands_or_commit_found": has_cmds,
            "concrete_warning_or_limitation_signals": has_limits,
        },
    }

    missing_items: list[dict[str, Any]] = []
    checks = [
        (not has_seed, "random_seed", "experimental_setup", "No random seed detected in input materials; ask author to confirm seed(s) or determinism settings."),
        (not has_repeats, "repeats_or_replicates", "experimental_setup", "Number of independent repeats/replicates or CV folds not detected; verify whether results come from a single run."),
        (not has_hw, "hardware_or_instrument", "experimental_setup", "Hardware (GPU/CPU/RAM) or instrument model not detected in inputs."),
        (not has_sw, "software_versions", "experimental_setup", "Exact software/library versions (OS, Python, CUDA, framework) not detected in inputs."),
        (not has_ds_ver, "dataset_version", "datasets_and_splits", "Exact dataset version, release date, DOI, or commit hash not detected; confirm to prevent split drift."),
        (not has_splits, "split_protocol", "datasets_and_splits", "Train/validation/test split ratios or splitting strategy not detected."),
        (not has_baselines, "baseline_details", "baselines_and_controls", "Baseline objects, versions, or budget parity details not detected."),
        (not has_cmds, "reproducibility_commands", "reproducibility_and_limitations", "Exact execution commands or repository commit hash not detected."),
    ]
    for cond, key, pillar, msg in checks:
        if cond:
            missing_items.append({"item": key, "pillar": pillar, "reason": msg})

    return coverage, missing_items


def render_evidence_brief(manifest: dict[str, Any]) -> str:
    lines: list[str] = []
    contract = manifest["contract_plan"]
    lines.append(f"# Intake Evidence Brief — `{contract.get('case_id') or 'UNKNOWN_CASE'}`\n")

    lines.append("## 1. Contract & Anti-Label-Trap Notice")
    lines.append(f"- **case_id**: `{contract.get('case_id')}`")
    lines.append(f"- **Required `result.json` fields**: `{contract.get('required_fields')}`")
    if contract.get("expected_artifacts"):
        lines.append(f"- **Expected artifacts**: `{contract.get('expected_artifacts')}`")
    if contract.get("metadata_labels"):
        lines.append(
            f"- **Declared metadata labels (VERIFY AGAINST ACTUAL FILES — DO NOT FABRICATE FROM LABELS)**: `{json.dumps(contract['metadata_labels'], ensure_ascii=False)}`"
        )
    lines.append("")

    lines.append("## 2. Discovered Input Materials")
    lines.append("| File | Role | Readable | Lines | Size (B) | Notes |")
    lines.append("|---|---|---|---:|---:|---|")
    for f in manifest["files"]:
        note = f.get("error") or ("OCR required" if f.get("needs_ocr") else f.get("pdf_method") or "OK")
        lines.append(
            f"| `{f['rel_path']}` | {f['role']} | {f['readable']} | {f['line_count']} | {f['size_bytes']} | {note} |"
        )
    lines.append("")

    if manifest["anomalies"]:
        lines.append("## 3. Anomalies & Exception Flags")
        for a in manifest["anomalies"]:
            lines.append(f"- **[{a['code']}]** `{a.get('file', '')}`: {a['message']}")
        lines.append("")

    lines.append("## 4. Detected Cross-Source Conflicts")
    if not manifest["conflicts"]:
        lines.append("- None automatically detected (still double-check prose vs. tables manually).")
    else:
        for idx, c in enumerate(manifest["conflicts"], start=1):
            obs_str = "; ".join(
                f"`{o['file']}:{o['line']}` ({o['role']}): `{o['value']}`" for o in c["observations"][:8]
            )
            lines.append(
                f"- **C{idx} [{c['severity'].upper()}] `{c['parameter']}`**: {obs_str}\n  - *Policy*: {c['guidance']}"
            )
    lines.append("")

    lines.append("## 5. Extracted Parameter Candidates (Top 60)")
    if not manifest["parameters"]:
        lines.append("- No structured parameters automatically extracted; read raw files directly.")
    else:
        lines.append("| Canonical Name | Raw Key | Value | Unit | Source | Role |")
        lines.append("|---|---|---|---|---|---|")
        for p in manifest["parameters"][:60]:
            lines.append(
                f"| `{p['canonical_name']}` | `{p['raw_key']}` | `{p['value']}` | {p['unit'] or '-'} | `{p['file']}:{p['line']}` | {p['role']} |"
            )
    lines.append("")

    lines.append("## 6. Six-Pillar Pre-Audit & Likely Gaps (`[TO_CONFIRM]` Candidates)")
    for pillar in SIX_PILLARS:
        info = manifest["six_pillar_pre_audit"][pillar]
        lines.append(f"- **{pillar}**: `{info['evidence_status']}` ({json.dumps(info, ensure_ascii=False)})")
    if manifest["missing_items"]:
        lines.append("\n### Missing / Unverified Items to Confirm with Author")
        for idx, m in enumerate(manifest["missing_items"], start=1):
            lines.append(f"- **Q{idx} (`{m['item']}` / {m['pillar']})**: {m['reason']}")
    lines.append("")

    sig = manifest["signals"]
    lines.append("## 7. Key Grounded Evidence Snippets")
    for label, key in (
        ("Hardware / Instruments", "hardware"),
        ("Software / Versions", "software"),
        ("Commits", "commits"),
        ("Commands", "commands"),
        ("Dataset Versions", "dataset_versions"),
        ("Dataset Scales", "dataset_scales"),
        ("Splits", "splits"),
        ("Baselines", "baselines"),
        ("Metrics / Stats", "metrics"),
        ("Warnings / Failure Modes", "warnings_and_limitations"),
    ):
        hits = sig.get(key, [])
        if hits:
            lines.append(f"### {label}")
            for h in hits[:8]:
                lines.append(f"- `{h['file']}:{h['line']}`: {h['text']}")
    lines.append("")
    return "\n".join(lines)


def build_result_skeleton(manifest: dict[str, Any]) -> dict[str, Any]:
    contract = manifest["contract_plan"]
    skel: dict[str, Any] = {
        "case_id": contract.get("case_id") or "unknown",
        "status": "partial",
        "deliverables": {},
        "fact_source_map": [],
        "parameter_table": [],
        "six_pillar_coverage": {p: "pending" for p in SIX_PILLARS},
        "conflicts": manifest["conflicts"],
        "missing_items": manifest["missing_items"],
        "author_confirmations": [
            {
                "id": f"Q{idx}",
                "item": m["item"],
                "pillar": m["pillar"],
                "question": m["reason"],
            }
            for idx, m in enumerate(manifest["missing_items"], start=1)
        ],
        "change_records": [],
        "uncertainty": [
            "Initial intake skeleton only; final prose and provenance alignment pending agent drafting."
        ],
    }
    for req_field in contract.get("required_fields", []):
        if req_field not in skel:
            skel[req_field] = ""
    return skel


def run_intake(
    input_dir: Path,
    work_dir: Path,
    case_json_path: Path | None = None,
    task_md_path: Path | None = None,
) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    anomalies: list[dict[str, Any]] = []

    if case_json_path is None:
        cand = input_dir / "case.json"
        if cand.exists():
            case_json_path = cand
    if task_md_path is None:
        cand = input_dir / "task.md"
        if cand.exists():
            task_md_path = cand

    case_obj: dict[str, Any] | None = None
    if case_json_path and case_json_path.exists():
        try:
            loaded = load_json_strict(case_json_path)
            if isinstance(loaded, dict):
                case_obj = loaded
            else:
                anomalies.append(
                    {
                        "code": "malformed_input",
                        "file": str(case_json_path.name),
                        "message": "case.json top-level value is not a JSON object.",
                    }
                )
        except Exception as exc:
            anomalies.append(
                {
                    "code": "malformed_input",
                    "file": str(case_json_path.name),
                    "message": f"Failed to parse case.json strictly: {exc}",
                }
            )
    else:
        anomalies.append(
            {
                "code": "missing_material",
                "file": "case.json",
                "message": "No case.json found in input directory; falling back to default contract.",
            }
        )

    contract_plan = extract_output_contract(case_obj)

    # Discover files under input_dir
    discovered_paths: dict[str, Path] = {}
    if input_dir.exists() and input_dir.is_dir():
        for root, dirs, files in os.walk(input_dir):
            dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".git"))
            for fname in sorted(files):
                fpath = Path(root) / fname
                rel = fpath.relative_to(input_dir).as_posix()
                discovered_paths[rel] = fpath
    else:
        anomalies.append(
            {
                "code": "missing_material",
                "file": str(input_dir),
                "message": "Input directory does not exist or is not a directory.",
            }
        )

    # Check explicitly referenced paths in case.json
    if case_obj is not None:
        ref_paths: list[str] = []
        _collect_referenced_paths(case_obj, ref_paths)
        for rp in ref_paths:
            cand_rel = (input_dir / rp) if not Path(rp).is_absolute() else Path(rp)
            if cand_rel.exists() and cand_rel.is_file():
                try:
                    rel_key = cand_rel.resolve().relative_to(input_dir.resolve()).as_posix()
                except ValueError:
                    rel_key = rp.replace("\\", "/")
                discovered_paths.setdefault(rel_key, cand_rel)
            else:
                # Only warn if it looks like an input material path (not an /app/output path)
                if not rp.replace("\\", "/").startswith(("/app/output", "output/")):
                    anomalies.append(
                        {
                            "code": "missing_material",
                            "file": rp,
                            "message": f"File referenced in case.json does not exist on disk: {rp}",
                        }
                    )

    files_info: list[dict[str, Any]] = []
    all_params: list[dict[str, Any]] = []
    agg_signals: dict[str, list[dict[str, Any]]] = {
        "hardware": [],
        "software": [],
        "commits": [],
        "commands": [],
        "dataset_versions": [],
        "dataset_scales": [],
        "splits": [],
        "baselines": [],
        "metrics": [],
        "warnings_and_limitations": [],
        "step_markers": [],
    }
    numeric_index: dict[str, list[str]] = {}

    for rel_path, fpath in sorted(discovered_paths.items()):
        entry: dict[str, Any] = {
            "rel_path": rel_path,
            "basename": fpath.name,
            "role": "other",
            "readable": False,
            "size_bytes": 0,
            "line_count": 0,
            "sha256": None,
            "encoding": None,
            "error": None,
            "needs_ocr": False,
            "pdf_method": None,
            "extracted_text_path": None,
            "table_summary": None,
        }

        if fpath.is_symlink():
            anomalies.append(
                {
                    "code": "symlink_warning",
                    "file": rel_path,
                    "message": "Input path is a symlink; verify target authenticity.",
                }
            )

        try:
            st = fpath.stat()
            entry["size_bytes"] = st.st_size
            entry["sha256"] = sha256_file(fpath)
        except OSError:
            entry["error"] = "permission_or_read_error"
            anomalies.append(
                {
                    "code": "permission_or_read_error",
                    "file": rel_path,
                    "message": f"Cannot stat or read file: {rel_path}",
                }
            )
            files_info.append(entry)
            continue

        if entry["size_bytes"] == 0:
            entry["role"] = infer_file_role(rel_path)
            entry["error"] = "empty_file"
            anomalies.append(
                {
                    "code": "empty_file",
                    "file": rel_path,
                    "message": f"Input file is empty (0 bytes): {rel_path}",
                }
            )
            files_info.append(entry)
            continue

        text: str | None = None
        if fpath.suffix.lower() == ".pdf":
            entry["role"] = "pdf_paper"
            pdf_res = extract_pdf_text(fpath)
            entry["pdf_method"] = pdf_res["method"]
            entry["needs_ocr"] = bool(pdf_res["needs_ocr"])
            entry["error"] = pdf_res["error"]
            if pdf_res["text"]:
                text = pdf_res["text"]
                entry["readable"] = True
                pdf_dir = work_dir / "extracted_pdfs"
                pdf_dir.mkdir(parents=True, exist_ok=True)
                safe_name = re.sub(r"[^A-Za-z0-9_.\-]+", "_", rel_path) + ".txt"
                out_txt = pdf_dir / safe_name
                out_txt.write_text(text, encoding="utf-8")
                entry["extracted_text_path"] = str(out_txt)
            if pdf_res["needs_ocr"]:
                anomalies.append(
                    {
                        "code": "ocr_required",
                        "file": rel_path,
                        "message": (
                            f"PDF '{rel_path}' yielded little/no extractable text (method={pdf_res['method']}). "
                            "Use preinstalled pdftoppm + tesseract (ocr-tool) or report OCR limitation honestly."
                        ),
                    }
                )
            elif pdf_res["error"]:
                anomalies.append(
                    {
                        "code": "pdf_read_error",
                        "file": rel_path,
                        "message": f"PDF '{rel_path}' extraction issue: {pdf_res['error']}",
                    }
                )
        else:
            text, enc, err, truncated = read_text_safe(fpath)
            entry["encoding"] = enc
            entry["error"] = err
            if err == "binary_file":
                entry["role"] = "binary_asset"
                anomalies.append(
                    {
                        "code": "binary_material",
                        "file": rel_path,
                        "message": f"Binary non-PDF file detected ({entry['size_bytes']} bytes); inspect with domain tool if needed.",
                    }
                )
                files_info.append(entry)
                continue
            if err is not None or text is None:
                anomalies.append(
                    {
                        "code": err or "read_error",
                        "file": rel_path,
                        "message": f"Could not read text from '{rel_path}' ({err}).",
                    }
                )
                files_info.append(entry)
                continue
            entry["readable"] = True
            entry["role"] = infer_file_role(rel_path, text)
            if truncated:
                anomalies.append(
                    {
                        "code": "truncated_read",
                        "file": rel_path,
                        "message": f"File '{rel_path}' exceeded 2MB cap during intake scan; read remaining sections selectively if needed.",
                    }
                )

        if text is not None:
            entry["line_count"] = len(text.splitlines())
            extracted = _extract_from_file(rel_path, fpath, entry["role"], text)
            entry["table_summary"] = extracted["table_summary"]
            all_params.extend(extracted["params"])
            numeric_index[rel_path] = extracted["numeric_keys"]
            if entry["role"] != "task_spec":
                for sig_k in agg_signals:
                    agg_signals[sig_k].extend(extracted[sig_k])

        files_info.append(entry)

    conflicts = detect_conflicts(all_params)
    six_pillar_pre_audit, missing_items = build_six_pillar_pre_audit(
        files_info, all_params, agg_signals, conflicts
    )

    manifest = {
        "schema_version": "1.0",
        "input_dir": str(input_dir),
        "work_dir": str(work_dir),
        "contract_plan": contract_plan,
        "files": files_info,
        "anomalies": anomalies,
        "parameters": all_params,
        "conflicts": conflicts,
        "six_pillar_pre_audit": six_pillar_pre_audit,
        "missing_items": missing_items,
        "signals": agg_signals,
        "numeric_index": numeric_index,
    }

    dump_json_strict(work_dir / "intake_manifest.json", manifest)
    dump_json_strict(work_dir / "contract_plan.json", contract_plan)
    (work_dir / "evidence_brief.md").write_text(
        render_evidence_brief(manifest), encoding="utf-8"
    )
    dump_json_strict(work_dir / "result_skeleton.json", build_result_skeleton(manifest))
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Schema-agnostic intake, fact extraction, and conflict/gap pre-audit."
    )
    parser.add_argument("--input-dir", required=True, help="Directory containing case.json, task.md, and materials.")
    parser.add_argument("--work-dir", required=True, help="Working directory for manifest, brief, and skeleton.")
    parser.add_argument("--case-json", default=None, help="Optional explicit path to case.json.")
    parser.add_argument("--task-md", default=None, help="Optional explicit path to task.md.")
    args = parser.parse_args(argv)

    manifest = run_intake(
        input_dir=Path(args.input_dir),
        work_dir=Path(args.work_dir),
        case_json_path=Path(args.case_json) if args.case_json else None,
        task_md_path=Path(args.task_md) if args.task_md else None,
    )
    summary = {
        "case_id": manifest["contract_plan"].get("case_id"),
        "files_discovered": len(manifest["files"]),
        "parameters_extracted": len(manifest["parameters"]),
        "conflicts_detected": len(manifest["conflicts"]),
        "missing_items": len(manifest["missing_items"]),
        "anomalies": len(manifest["anomalies"]),
        "evidence_brief": str(Path(args.work_dir) / "evidence_brief.md"),
        "result_skeleton": str(Path(args.work_dir) / "result_skeleton.json"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
