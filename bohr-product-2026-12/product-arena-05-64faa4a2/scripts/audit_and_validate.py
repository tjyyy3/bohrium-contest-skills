#!/usr/bin/env python3
"""Command 2: Output contract validator, source-anchor verifier, and tri-party numeric alignment auditor."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    SIX_PILLARS,
    canonicalize_param_name,
    dump_json_strict,
    format_num_key,
    load_json_strict,
    parse_numeric_with_unit,
    read_text_safe,
    values_equivalent,
)

VALID_STATUSES: set[str] = {"completed", "partial", "failed"}
OFFICE_DIAGRAM_EXTS: set[str] = {".docx", ".pptx", ".xlsx", ".drawio", ".odp", ".odt"}
TEXT_DELIVERABLE_EXTS: set[str] = {".md", ".tex", ".txt", ".csv", ".tsv", ".rst"}

_SRC_BRACKET_RE = re.compile(r"\[src:\s*([^\]]+)\]", re.IGNORECASE)
_TO_CONFIRM_RE = re.compile(r"\[TO_CONFIRM[^\]]*\]|待作者确认|待确认", re.IGNORECASE)

_IGNORE_SOURCE_TOKENS: set[str] = {
    "",
    "-",
    "n/a",
    "na",
    "none",
    "null",
    "missing",
    "unknown",
    "to_confirm",
    "author",
    "author_confirm",
    "derived",
    "computed",
    "待确认",
    "待作者确认",
    "缺失",
    "无",
}

_PROSE_CHECK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("learning_rate", re.compile(r"(?:learning\s+rate|\blr\b|学习率)\s*(?:of|was|is|=|:|：|为)?\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)", re.IGNORECASE)),
    ("batch_size", re.compile(r"(?:batch\s*size|批(?:次)?大小)\s*(?:of|was|is|=|:|：|为)?\s*([0-9]+)", re.IGNORECASE)),
    ("epochs", re.compile(r"(?:for\s+([0-9]+)\s+epochs?|epochs?\s*(?:of|was|is|=|:)\s*([0-9]+)|(?:训练|迭代)\s*([0-9]+)\s*(?:个)?(?:轮次?|epochs?))", re.IGNORECASE)),
    ("random_seed", re.compile(r"(?:random\s+seed|\bseed\b|随机种子)\s*(?:of|was|is|=|:|：|为)?\s*([0-9]+)", re.IGNORECASE)),
    ("dropout", re.compile(r"(?:dropout(?:\s+rate)?)\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)),
    ("weight_decay", re.compile(r"(?:weight\s+decay)\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)", re.IGNORECASE)),
    ("temperature", re.compile(r"(?:temperature|incubated\s+at|温度)\s*(?:of|at|was|is|=|:|：|为)?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:°C|℃|K)", re.IGNORECASE)),
    ("ph", re.compile(r"\bpH\s*(?:of|was|is|=|:)?\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)),
]

_PILLAR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "method_steps": ("step 1", "step ", "pipeline", "workflow", "procedure", "input", "output", "步骤", "流程", "输入", "输出"),
    "experimental_setup": ("training", "validation", "testing", "hardware", "gpu", "cpu", "cuda", "pytorch", "python", "seed", "实验设置", "训练", "验证", "测试", "硬件", "环境", "随机种子"),
    "parameters_and_provenance": ("parameter", "hyperparameter", "learning_rate", "learning rate", "batch_size", "batch size", "provenance", "参数", "来源", "超参数"),
    "datasets_and_splits": ("dataset", "split", "preprocess", "subset", "train/val/test", "k-fold", "数据集", "划分", "预处理", "样本"),
    "baselines_and_controls": ("baseline", "control", "ablation", "metric", "fairness", "budget", "statistical", "基线", "对照", "指标", "统计", "同预算"),
    "reproducibility_and_limitations": ("reproducib", "limitation", "failure mode", "commit", "command", "boundary", "复现", "限制", "局限", "失效", "适用范围"),
}

_BOILERPLATE_LIMIT_RE = re.compile(
    r"(?:future\s+work\s+will|in\s+future\s+work|more\s+data\s+is\s+needed|未来工作将进一步改进|有待进一步研究)",
    re.IGNORECASE,
)
_CONCRETE_LIMIT_RE = re.compile(
    r"(?:fail|failure|degrad|oom|out\s+of\s+memory|diverg|bias|leakage|imbalance|shift|threshold|regime|boundary|excluded|timeout|small\s+sample|not\s+tested|失效|退化|偏移|边界|适用范围|不适用|过拟合|内存|发散|缺失)",
    re.IGNORECASE,
)


def _split_source_refs(src_text: str) -> list[tuple[str, int | None]]:
    """Parse 'config.yaml:8; train.log:14' or 'data/a.json#key' into [(filename, line_or_None)]."""
    refs: list[tuple[str, int | None]] = []
    for chunk in re.split(r"[;,|]+", src_text):
        item = chunk.strip().strip("`\"'()")
        if not item:
            continue
        low = item.lower()
        if low in _IGNORE_SOURCE_TOKENS or low.startswith("to_confirm") or "待确认" in low or "待作者确认" in low:
            continue
        # Remove trailing parenthetical notes like "(executed log)"
        item = re.sub(r"\s*\([^)]*\)\s*$", "", item).strip()
        # Handle key anchor file#key
        if "#" in item:
            item = item.split("#", 1)[0].strip()
        # Handle file:line or file:L12 or file:12-15
        line_no: int | None = None
        m = re.match(r"^(.+?):[Ll]?(\d+)(?:-[Ll]?\d+)?$", item)
        if m:
            fname = m.group(1).strip()
            line_no = int(m.group(2))
        else:
            fname = item
        if fname and fname.lower() not in _IGNORE_SOURCE_TOKENS:
            refs.append((fname.replace("\\", "/"), line_no))
    return refs


def _resolve_output_path(raw_path: str, output_dir: Path) -> Path:
    p = Path(raw_path)
    if p.is_absolute():
        if p.exists():
            return p
        # Fallback: map /app/output/<name> to actual output_dir/<name> during local tests
        norm = raw_path.replace("\\", "/")
        if "/output/" in norm:
            tail = norm.split("/output/", 1)[1]
            cand = output_dir / tail
            if cand.exists():
                return cand
        return p
    return output_dir / p


def _collect_deliverable_paths(result_obj: dict[str, Any], output_dir: Path) -> list[tuple[str, Path]]:
    refs: list[tuple[str, Path]] = []
    seen: set[str] = set()

    def add_ref(raw: Any) -> None:
        if isinstance(raw, str) and raw.strip():
            s = raw.strip()
            if s not in seen and not s.startswith(("http://", "https://")):
                # Heuristic: looks like a file path
                if Path(s).suffix or "/" in s or "\\" in s:
                    seen.add(s)
                    refs.append((s, _resolve_output_path(s, output_dir)))
        elif isinstance(raw, list):
            for x in raw:
                add_ref(x)
        elif isinstance(raw, dict):
            for v in raw.values():
                add_ref(v)

    for key in ("deliverables", "artifacts", "output_files", "files", "generated_files"):
        if key in result_obj:
            add_ref(result_obj[key])
    return refs


def _is_nonempty_value(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict)):
        return len(val) > 0
    return True


def run_audit(
    work_dir: Path,
    output_dir: Path,
    result_json_path: Path | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def add_err(code: str, message: str, detail: Any = None) -> None:
        item: dict[str, Any] = {"code": code, "message": message}
        if detail is not None:
            item["detail"] = detail
        errors.append(item)

    def add_warn(code: str, message: str, detail: Any = None) -> None:
        item: dict[str, Any] = {"code": code, "message": message}
        if detail is not None:
            item["detail"] = detail
        warnings.append(item)

    # 1. Load intake manifest & contract plan if available
    manifest: dict[str, Any] | None = None
    contract_plan: dict[str, Any] = {"case_id": None, "required_fields": ["case_id"], "expected_artifacts": []}
    manifest_path = work_dir / "intake_manifest.json"
    if manifest_path.exists():
        try:
            manifest = load_json_strict(manifest_path)
            if isinstance(manifest, dict) and isinstance(manifest.get("contract_plan"), dict):
                contract_plan = manifest["contract_plan"]
        except Exception as exc:
            add_warn("manifest_read_error", f"Could not load intake_manifest.json: {exc}")
    else:
        add_warn("missing_intake_manifest", "intake_manifest.json not found in work_dir; run intake_extract.py first.")

    # 2. Validate result.json
    res_path = result_json_path or (output_dir / "result.json")
    result_obj: dict[str, Any] | None = None
    if not res_path.exists():
        add_err("missing_result_json", f"Required result.json does not exist at {res_path}")
    else:
        try:
            loaded = load_json_strict(res_path)
            if not isinstance(loaded, dict):
                add_err("invalid_result_json", "result.json top-level must be a JSON object.")
            else:
                result_obj = loaded
        except Exception as exc:
            add_err("invalid_result_json", f"Failed strict finite JSON validation on result.json: {exc}")

    # 3. Contract & field checks
    if result_obj is not None:
        expected_case_id = contract_plan.get("case_id")
        actual_case_id = result_obj.get("case_id")
        if expected_case_id and str(actual_case_id) != str(expected_case_id):
            add_err(
                "case_id_mismatch",
                f"result.json case_id={actual_case_id!r} does not match input case_id={expected_case_id!r}.",
            )

        for req_field in contract_plan.get("required_fields", []):
            if req_field not in result_obj:
                add_err("missing_contract_field", f"Missing required output_contract field: '{req_field}'.")
            elif not _is_nonempty_value(result_obj[req_field]) and result_obj.get("status") == "completed":
                # Lists like conflicts/missing_items can legitimately be empty!
                if req_field not in ("conflicts", "missing_items", "anomalies", "warnings", "errors", "author_confirmations", "uncertainty"):
                    add_warn(
                        "empty_contract_field",
                        f"Required contract field '{req_field}' is empty while status='completed'.",
                    )

        status = result_obj.get("status")
        if status is None:
            add_warn("missing_status", "result.json should include an explicit 'status' ('completed', 'partial', or 'failed').")
        elif status not in VALID_STATUSES:
            add_err("invalid_status", f"Invalid status={status!r}; expected one of {sorted(VALID_STATUSES)}.")

        # Expected artifacts from contract_plan
        for art in contract_plan.get("expected_artifacts", []):
            art_path = _resolve_output_path(art, output_dir)
            if not art_path.exists() or art_path.stat().st_size == 0:
                add_err("missing_expected_artifact", f"Expected output artifact missing or empty: '{art}'.")

    # 4. Discover and verify deliverable files
    referenced_deliverables: list[tuple[str, Path]] = []
    if result_obj is not None:
        referenced_deliverables = _collect_deliverable_paths(result_obj, output_dir)
        for raw_ref, resolved in referenced_deliverables:
            if not resolved.exists():
                add_err("missing_deliverable_file", f"Deliverable referenced in result.json does not exist: '{raw_ref}'.")
            elif resolved.is_file() and resolved.stat().st_size == 0:
                add_err("empty_deliverable_file", f"Deliverable referenced in result.json is empty (0 bytes): '{raw_ref}'.")

    output_files: list[Path] = []
    if output_dir.exists():
        for p in sorted(output_dir.rglob("*")):
            if p.is_file() and p.name not in ("result.json", "verification_report.json"):
                output_files.append(p)

    # Check Office/diagram preview rule
    office_files = [p for p in output_files if p.suffix.lower() in OFFICE_DIAGRAM_EXTS]
    preview_files = [p for p in output_files if p.suffix.lower() in (".pdf", ".png")]
    if office_files and not preview_files:
        add_warn(
            "missing_rendered_preview",
            f"Editable Office/diagram deliverable(s) {[p.name for p in office_files]} lack rendered PDF/PNG preview.",
        )

    if result_obj is not None and result_obj.get("status") == "completed" and not output_files:
        # Allow pure JSON contract tasks only if result.json carries substantive content
        total_text_len = len(json.dumps(result_obj, ensure_ascii=False))
        if total_text_len < 300:
            add_err("no_deliverables", "status='completed' but no deliverable files exist and result.json has minimal content.")

    # Read prose deliverables
    prose_texts: dict[str, str] = {}
    for p in output_files:
        if p.suffix.lower() in TEXT_DELIVERABLE_EXTS:
            txt, _, err, _ = read_text_safe(p)
            if txt is not None and err is None:
                rel = p.relative_to(output_dir).as_posix()
                prose_texts[rel] = txt

    # 5. Build known input file & numeric lookup from manifest
    known_files_by_rel: dict[str, dict[str, Any]] = {}
    known_files_by_base: dict[str, list[dict[str, Any]]] = {}
    all_input_num_keys: set[str] = {str(i) for i in range(0, 11)} | {"100"}
    file_num_keys: dict[str, set[str]] = {}

    if manifest is not None:
        for f in manifest.get("files", []):
            rel = f["rel_path"]
            base = f["basename"]
            known_files_by_rel[rel] = f
            known_files_by_base.setdefault(base, []).append(f)
        for rel, nkeys in manifest.get("numeric_index", {}).items():
            s = set(nkeys)
            file_num_keys[rel] = s
            all_input_num_keys.update(s)

    def lookup_source_file(fname: str) -> list[dict[str, Any]]:
        norm = fname.strip().lstrip("./")
        if norm in known_files_by_rel:
            return [known_files_by_rel[norm]]
        # Strip /input/ prefix if agent wrote full container path
        if "/input/" in norm:
            tail = norm.split("/input/", 1)[1]
            if tail in known_files_by_rel:
                return [known_files_by_rel[tail]]
        base = Path(norm).name
        if base in known_files_by_base:
            return known_files_by_base[base]
        return []

    anchors_checked = 0
    anchors_verified = 0

    def verify_source_refs(src_text: str, context_label: str) -> list[dict[str, Any]]:
        nonlocal anchors_checked, anchors_verified
        matched_entries: list[dict[str, Any]] = []
        if manifest is None:
            return matched_entries
        for fname, line_no in _split_source_refs(src_text):
            anchors_checked += 1
            matches = lookup_source_file(fname)
            if not matches:
                add_err(
                    "unknown_source_file",
                    f"Cited source '{fname}' in {context_label} was not found in /input materials.",
                    {"cited": fname, "context": context_label},
                )
                continue
            matched_entries.extend(matches)
            if line_no is not None:
                max_lines = max(m.get("line_count", 0) for m in matches)
                if max_lines > 0 and (line_no < 1 or line_no > max_lines):
                    add_err(
                        "invalid_source_line",
                        f"Cited line {fname}:{line_no} in {context_label} exceeds actual file length ({max_lines} lines).",
                        {"cited": f"{fname}:{line_no}", "max_lines": max_lines},
                    )
                    continue
            anchors_verified += 1
        return matched_entries

    # 6. Verify inline [src: ...] anchors in prose deliverables
    to_confirm_count = 0
    for rel, txt in prose_texts.items():
        to_confirm_count += len(_TO_CONFIRM_RE.findall(txt))
        for line_no, line in enumerate(txt.splitlines(), start=1):
            for m in _SRC_BRACKET_RE.finditer(line):
                verify_source_refs(m.group(1), f"{rel}:{line_no}")

    # 7. Verify fact_source_map / sources and parameter_table in result.json
    param_table_map: dict[str, list[dict[str, Any]]] = {}
    if result_obj is not None:
        for map_key in ("fact_source_map", "sources", "evidence_map"):
            entries = result_obj.get(map_key)
            if isinstance(entries, list):
                for idx, item in enumerate(entries):
                    if isinstance(item, dict):
                        src = item.get("source") or item.get("file") or item.get("source_anchor")
                        line = item.get("line")
                        if isinstance(src, str) and src.strip():
                            ref_str = f"{src}:{line}" if isinstance(line, int) and ":" not in src else src
                            verify_source_refs(ref_str, f"result.json.{map_key}[{idx}]")

        ptable = result_obj.get("parameter_table")
        if isinstance(ptable, list):
            for idx, row in enumerate(ptable):
                if not isinstance(row, dict):
                    continue
                pname = str(row.get("name") or row.get("parameter") or "").strip()
                pval = str(row.get("value") or "").strip()
                psrc = str(row.get("source") or row.get("source_anchor") or "").strip()
                pstatus = str(row.get("status") or "").strip().lower()
                if pname:
                    canon = canonicalize_param_name(pname)
                    param_table_map.setdefault(canon, []).append(row)

                if not psrc and "confirm" not in pstatus and "to_confirm" not in pval.lower():
                    add_warn(
                        "parameter_missing_source",
                        f"parameter_table[{idx}] ('{pname}') has no source anchor and is not marked TO_CONFIRM.",
                    )
                elif psrc:
                    matched_files = verify_source_refs(psrc, f"result.json.parameter_table[{idx}]")
                    # Single-source numeric grounding check
                    refs = _split_source_refs(psrc)
                    if (
                        len(refs) == 1
                        and len(matched_files) == 1
                        and "conflict" not in pstatus
                        and "derived" not in pstatus
                        and "confirm" not in pstatus
                        and not _TO_CONFIRM_RE.search(pval)
                    ):
                        num_val, _ = parse_numeric_with_unit(pval)
                        if num_val is not None:
                            nkey = format_num_key(num_val)
                            rel_f = matched_files[0]["rel_path"]
                            src_nums = file_num_keys.get(rel_f, set())
                            if src_nums and nkey not in src_nums:
                                add_err(
                                    "param_table_source_mismatch",
                                    f"parameter_table[{idx}] ('{pname}'={pval}) does not appear in cited source '{rel_f}'.",
                                    {"parameter": pname, "value": pval, "cited_file": rel_f},
                                )

    # 8. Tri-party prose numeric grounding & prose-vs-table alignment
    ungrounded_prose_hits: list[dict[str, Any]] = []
    prose_table_mismatches: list[dict[str, Any]] = []
    if manifest is not None and prose_texts:
        for rel, txt in prose_texts.items():
            for line_no, line in enumerate(txt.splitlines(), start=1):
                if _TO_CONFIRM_RE.search(line):
                    continue
                if any(tok in line.lower() for tok in ("derived", "calculated", "computed", "换算", "推算")):
                    continue
                # Strip [src: ...] before checking numbers so line numbers inside anchors are ignored
                clean_line = _SRC_BRACKET_RE.sub("", line)
                for canon, pat in _PROSE_CHECK_PATTERNS:
                    for m in pat.finditer(clean_line):
                        raw_val = next((g for g in m.groups() if g is not None), None)
                        if not raw_val:
                            continue
                        num_val, _ = parse_numeric_with_unit(raw_val)
                        if num_val is None:
                            continue
                        nkey = format_num_key(num_val)
                        if nkey not in all_input_num_keys:
                            hit = {
                                "file": rel,
                                "line": line_no,
                                "parameter": canon,
                                "value": raw_val,
                                "snippet": line.strip()[:160],
                            }
                            ungrounded_prose_hits.append(hit)
                            add_warn(
                                "ungrounded_prose_number",
                                f"Prose number '{canon}={raw_val}' at {rel}:{line_no} was not found in any input material; verify it is not fabricated.",
                                hit,
                            )
                        # Cross-check against non-conflict parameter_table rows (including phase-scoped siblings like eval_batch_size)
                        matching_rows: list[dict[str, Any]] = []
                        for t_canon, t_rows in param_table_map.items():
                            if t_canon == canon or t_canon.endswith("_" + canon):
                                matching_rows.extend(t_rows)
                        if matching_rows:
                            non_conflict_rows = [
                                r for r in matching_rows
                                if "conflict" not in str(r.get("status", "")).lower()
                                and not _TO_CONFIRM_RE.search(str(r.get("value", "")))
                            ]
                            if non_conflict_rows:
                                if not any(values_equivalent(raw_val, r.get("value", "")) for r in non_conflict_rows):
                                    mm = {
                                        "file": rel,
                                        "line": line_no,
                                        "parameter": canon,
                                        "prose_value": raw_val,
                                        "table_values": [r.get("value") for r in non_conflict_rows],
                                    }
                                    prose_table_mismatches.append(mm)
                                    add_warn(
                                        "prose_table_mismatch",
                                        f"Prose value '{canon}={raw_val}' at {rel}:{line_no} disagrees with parameter_table {[r.get('value') for r in non_conflict_rows]}.",
                                        mm,
                                    )

    # 9. Cross-source conflict coverage check
    combined_prose = "\n".join(prose_texts.values())
    combined_result_str = json.dumps(result_obj or {}, ensure_ascii=False).lower()
    combined_all_low = (combined_prose + "\n" + combined_result_str).lower()

    conflicts_addressed = 0
    conflicts_total = 0
    if manifest is not None:
        for conf in manifest.get("conflicts", []):
            conflicts_total += 1
            canon = conf["parameter"].lower()
            raw_keys = {o["raw_key"].lower() for o in conf.get("observations", [])}
            val_tokens = {str(v).lower() for v in conf.get("distinct_values", [])}

            # Check if mentioned in result.json conflict/confirm/uncertainty structures or prose
            res_conf_blob = json.dumps(
                {
                    "conflicts": (result_obj or {}).get("conflicts"),
                    "author_confirmations": (result_obj or {}).get("author_confirmations"),
                    "uncertainty": (result_obj or {}).get("uncertainty"),
                    "change_records": (result_obj or {}).get("change_records"),
                },
                ensure_ascii=False,
            ).lower()

            mentioned_in_res = canon in res_conf_blob or any(rk in res_conf_blob for rk in raw_keys)
            # In prose, require both parameter mention and at least two conflicting values
            mentioned_in_prose = (
                (canon in combined_prose.lower() or any(rk in combined_prose.lower() for rk in raw_keys))
                and sum(1 for v in val_tokens if v in combined_prose.lower()) >= 2
            )

            if mentioned_in_res or mentioned_in_prose:
                conflicts_addressed += 1
            else:
                msg = (
                    f"Detected {conf['severity']}-severity cross-source conflict on '{conf['parameter']}' "
                    f"({conf['distinct_values']}) is not addressed in result.json or deliverables."
                )
                if strict and conf.get("severity") == "high":
                    add_err("unaddressed_high_conflict", msg, conf)
                else:
                    add_warn("unaddressed_conflict", msg, conf)

        # Missing items check
        if manifest.get("missing_items"):
            has_confirm = bool((result_obj or {}).get("author_confirmations")) or bool(
                (result_obj or {}).get("uncertainty")
            ) or to_confirm_count > 0
            if not has_confirm:
                add_warn(
                    "unreported_missing_items",
                    f"Intake found {len(manifest['missing_items'])} missing reproducibility item(s), but no author_confirmations, uncertainty, or [TO_CONFIRM] markers were reported.",
                )

    # 10. Six-pillar coverage & anti-boilerplate check
    pillar_coverage: dict[str, bool] = {}
    for pillar in SIX_PILLARS:
        kws = _PILLAR_KEYWORDS[pillar]
        hits = sum(1 for kw in kws if kw in combined_all_low)
        covered = hits >= 2
        pillar_coverage[pillar] = covered
        if not covered:
            add_warn(
                "pillar_low_coverage",
                f"Six-pillar check: '{pillar}' has low signal in deliverables/result.json; verify if task.md requires it.",
            )

    if combined_prose and _BOILERPLATE_LIMIT_RE.search(combined_prose) and not _CONCRETE_LIMIT_RE.search(combined_prose):
        add_warn(
            "boilerplate_limitations",
            "Limitations text contains generic boilerplate without concrete failure modes or scope boundaries.",
        )

    report = {
        "schema_version": "1.0",
        "passed": len(errors) == 0,
        "strict_mode": strict,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": {
            "output_files_count": len(output_files),
            "prose_deliverables_count": len(prose_texts),
            "source_anchors_checked": anchors_checked,
            "source_anchors_verified": anchors_verified,
            "to_confirm_markers": to_confirm_count,
            "ungrounded_prose_numbers": len(ungrounded_prose_hits),
            "prose_table_mismatches": len(prose_table_mismatches),
            "conflicts_total": conflicts_total,
            "conflicts_addressed": conflicts_addressed,
            "six_pillar_coverage": pillar_coverage,
        },
        "errors": errors,
        "warnings": warnings,
    }

    dump_json_strict(output_dir / "verification_report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate output_contract, source anchors, tri-party numeric alignment, and conflict handling."
    )
    parser.add_argument("--work-dir", required=True, help="Working directory containing intake_manifest.json.")
    parser.add_argument("--output-dir", required=True, help="Output directory containing result.json and deliverables.")
    parser.add_argument("--result-json", default=None, help="Optional explicit path to result.json.")
    parser.add_argument("--strict", action="store_true", help="Promote high-severity unaddressed conflicts to hard errors.")
    args = parser.parse_args(argv)

    report = run_audit(
        work_dir=Path(args.work_dir),
        output_dir=Path(args.output_dir),
        result_json_path=Path(args.result_json) if args.result_json else None,
        strict=args.strict,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
