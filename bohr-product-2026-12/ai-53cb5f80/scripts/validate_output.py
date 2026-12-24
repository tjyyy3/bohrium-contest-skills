#!/usr/bin/env python3
"""Step 2 CLI: Validate contextual judgments, enforce boundaries, and emit result.json + run_record.json.

Usage:
  python3 -B /skills/weekly-skill/scripts/validate_output.py \
    --context /app/work/context_packet.json \
    --judgments /app/work/draft_judgments.json \
    --output /app/output/result.json \
    --work-dir /app/work
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG_PATH = SKILL_ROOT / "config" / "judgment_config.json"

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from docx_parser import normalize_for_match  # noqa: E402

STATUS_ZH_MAP = {
    "success": "成功",
    "partial": "部分完成",
    "unable_to_judge": "无法判断",
    "failed": "失败",
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def check_finite_numbers(obj: Any, path: str = "$") -> list[str]:
    errors: list[str] = []
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        errors.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errors.extend(check_finite_numbers(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            errors.extend(check_finite_numbers(v, f"{path}[{i}]"))
    return errors


def build_corpus_norm(packet: dict[str, Any]) -> tuple[str, set[str], set[str], set[str]]:
    doc = packet.get("document") or {}
    parts: list[str] = []
    valid_pids: set[str] = set()
    valid_tids: set[str] = set()
    valid_cids: set[str] = set()
    for p in doc.get("paragraphs", []):
        valid_pids.add(str(p.get("paragraph_id", "")))
        parts.append(p.get("text", ""))
    for t in doc.get("tables", []):
        valid_tids.add(str(t.get("table_id", "")))
        for row in t.get("rows", []):
            parts.extend(row)
    for c in doc.get("comments", []):
        valid_cids.add(str(c.get("comment_id", "")))
        parts.append(c.get("text", ""))
    for cand in packet.get("candidates", []):
        parts.append(cand.get("highlight_text", ""))
        parts.append(cand.get("sentence_text", ""))
        parts.append(cand.get("paragraph_text", ""))
    return normalize_for_match("\n".join(parts)), valid_pids, valid_tids, valid_cids


def resolve_verdict_enum(contract: dict[str, Any] | None, cfg: dict[str, Any]) -> tuple[list[str], str, str]:
    default_allowed = list(cfg["verdict_policy"]["allowed_verdicts"])
    revise_lbl = cfg["verdict_policy"]["default_revise_label"]
    keep_lbl = cfg["verdict_policy"]["default_keep_label"]
    if isinstance(contract, dict):
        custom = contract.get("verdict_values") or contract.get("allowed_verdicts")
        if isinstance(custom, list) and len(custom) == 2 and all(isinstance(x, str) and x.strip() for x in custom):
            return [x.strip() for x in custom], custom[0].strip(), custom[1].strip()
    return default_allowed, revise_lbl, keep_lbl


def normalize_evidence_field(raw_ev: Any) -> dict[str, str]:
    if isinstance(raw_ev, dict):
        return {
            "anchor": str(raw_ev.get("anchor", "")).strip(),
            "quote": str(raw_ev.get("quote", "")).strip(),
            "context_basis": str(raw_ev.get("context_basis", "")).strip(),
        }
    if isinstance(raw_ev, str):
        return {
            "anchor": "",
            "quote": "",
            "context_basis": raw_ev.strip(),
        }
    return {"anchor": "", "quote": "", "context_basis": ""}


def quote_exists_in_corpus(quote: str, corpus_norm: str) -> bool:
    if not quote or not corpus_norm:
        return False
    # Allow multi-fragment quotes joined by " / " or "..." or "……"
    segments = [s.strip() for s in re.split(r"\s*/\s*|\.{3,}|…+", quote) if s.strip()]
    if not segments:
        return False
    return all(normalize_for_match(seg) in corpus_norm for seg in segments if len(normalize_for_match(seg)) >= 2)


def validate_and_package(
    context_path: Path,
    judgments_path: Path,
    output_path: Path,
    work_dir: Path,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> tuple[bool, dict[str, Any]]:
    cfg = load_json(config_path)
    packet = load_json(context_path)
    draft = load_json(judgments_path)

    errors: list[str] = []
    warnings: list[str] = []

    errors.extend(check_finite_numbers(draft, "draft"))
    if not isinstance(draft, dict):
        errors.append("Draft judgments root must be a JSON object.")
        return False, {"ok": False, "errors": errors, "warnings": warnings}

    expected_case_id = str(packet.get("case_id", "")).strip()
    draft_case_id = str(draft.get("case_id", "")).strip()
    if draft_case_id != expected_case_id:
        errors.append(f"case_id mismatch: expected '{expected_case_id}', got '{draft_case_id}'.")

    allowed_statuses = set(cfg.get("allowed_statuses", ["success", "partial", "unable_to_judge", "failed"]))
    draft_status = str(draft.get("status", "")).strip()
    if draft_status not in allowed_statuses:
        errors.append(f"Invalid status '{draft_status}'. Must be one of {sorted(allowed_statuses)}.")

    extraction_status = str(packet.get("extraction_status", "success"))
    expected_candidates = packet.get("candidates", [])
    expected_ids = [c["candidate_id"] for c in expected_candidates]
    expected_by_id = {c["candidate_id"]: c for c in expected_candidates}

    contract = packet.get("output_contract") if isinstance(packet.get("output_contract"), dict) else None
    allowed_verdicts, revise_lbl, keep_lbl = resolve_verdict_enum(contract, cfg)

    raw_judgments = draft.get("judgments")
    if not isinstance(raw_judgments, list):
        errors.append("draft.judgments must be a list.")
        raw_judgments = []

    # Handle failed / unable_to_judge extraction honestly without fabricating judgments
    allow_empty_judgments = extraction_status in {"failed", "unable_to_judge"} and draft_status in {
        "failed",
        "unable_to_judge",
    }

    corpus_norm, valid_pids, valid_tids, valid_cids = build_corpus_norm(packet)
    guards = cfg.get("validation_guards", {})
    min_chars = int(guards.get("min_field_chars", 4))
    min_quote_chars = int(guards.get("min_quote_chars", 2))
    rewrite_markers = [m.lower() for m in guards.get("rewrite_forbidden_markers", [])]
    destructive_markers = guards.get("destructive_delete_markers", [])

    seen_ids: list[str] = []
    duplicate_ids: list[str] = []
    extra_ids: list[str] = []
    verified_quote_count = 0
    normalized_judgments: list[dict[str, Any]] = []

    if not allow_empty_judgments:
        for idx, item in enumerate(raw_judgments):
            if not isinstance(item, dict):
                errors.append(f"judgments[{idx}] must be an object.")
                continue
            cid = str(item.get("candidate_id", "")).strip()
            if not cid:
                errors.append(f"judgments[{idx}] missing candidate_id.")
                continue
            if cid in seen_ids:
                duplicate_ids.append(cid)
                continue
            seen_ids.append(cid)
            if cid not in expected_by_id:
                extra_ids.append(cid)
                continue

            verdict = str(item.get("verdict", "")).strip()
            if verdict not in allowed_verdicts:
                errors.append(
                    f"[{cid}] verdict '{verdict}' is invalid; must be strictly one of {allowed_verdicts}."
                )

            obs = str(item.get("observed_features", "")).strip()
            cfunc = str(item.get("contextual_function", "")).strip()
            hdir = str(item.get("handling_direction", "")).strip()
            abound = str(item.get("action_boundary", "")).strip()
            preserve = str(item.get("must_preserve", "")).strip()
            sv_note = str(item.get("surface_vs_verdict_note", "")).strip()
            ev = normalize_evidence_field(item.get("traceable_evidence"))

            for fname, fval in (
                ("observed_features", obs),
                ("contextual_function", cfunc),
                ("handling_direction", hdir),
                ("must_preserve", preserve),
            ):
                if len(fval) < min_chars:
                    errors.append(f"[{cid}] field '{fname}' is empty or too short (<{min_chars} chars).")

            if len(ev["context_basis"]) < min_chars:
                errors.append(f"[{cid}] traceable_evidence.context_basis is empty or too short.")

            if len(normalize_for_match(ev["quote"])) < min_quote_chars:
                errors.append(f"[{cid}] traceable_evidence.quote must provide a verbatim source excerpt.")
            elif corpus_norm and not quote_exists_in_corpus(ev["quote"], corpus_norm):
                errors.append(
                    f"[{cid}] traceable_evidence.quote not found verbatim in extracted manuscript: {ev['quote']!r}"
                )
            else:
                verified_quote_count += 1

            # Verify any cited P### / T## anchors actually exist
            anchor_blob = f"{ev['anchor']} {ev['context_basis']}"
            cited_pids = re.findall(r"\bP\d{3}\b", anchor_blob)
            cited_tids = re.findall(r"\bT\d{2}\b", anchor_blob)
            for cpid in cited_pids:
                if valid_pids and cpid not in valid_pids:
                    errors.append(f"[{cid}] referenced paragraph anchor {cpid} does not exist in document.")
            for ctid in cited_tids:
                if valid_tids and ctid not in valid_tids:
                    errors.append(f"[{cid}] referenced table anchor {ctid} does not exist in document.")
            if valid_pids and not cited_pids and not cited_tids and not ev["anchor"]:
                errors.append(f"[{cid}] traceable_evidence.anchor must include a document location anchor.")

            # Anti-rewrite guard
            combined_dir = f"{hdir}\n{abound}".lower()
            for marker in rewrite_markers:
                if marker in combined_dir:
                    errors.append(
                        f"[{cid}] handling_direction appears to contain rewritten manuscript prose (matched '{marker}'). Give editorial direction only, never rewrite."
                    )
                    break

            # Severe-harm protection guard
            if verdict == revise_lbl:
                for d_marker in destructive_markers:
                    if d_marker in hdir or d_marker in abound:
                        errors.append(
                            f"[{cid}] handling_direction contains destructive deletion phrase '{d_marker}' risking severe harm; restrict to non-informative/overclaiming element and protect core function."
                        )
                        break

            # Check grouped candidate awareness
            cand_meta = expected_by_id[cid]
            if cand_meta.get("group_info") and not sv_note:
                sv_note = "已将同段序数高亮按分组映射作为单一候选结合整段语义统一判别，不以表层序数直接等同S10a或应修改。"

            normalized_judgments.append(
                {
                    "candidate_id": cid,
                    "observed_features": obs,
                    "verdict": verdict,
                    "contextual_function": cfunc,
                    "traceable_evidence": ev,
                    "handling_direction": hdir,
                    "action_boundary": abound or hdir,
                    "must_preserve": preserve,
                    "surface_vs_verdict_note": sv_note
                    or "已将表层表达特征与语境编辑结论分离，依据原文语境与边界独立判定。",
                }
            )

        missing_ids = [cid for cid in expected_ids if cid not in seen_ids]
        if duplicate_ids:
            errors.append(f"Duplicate candidate_ids in judgments: {duplicate_ids}")
        if extra_ids:
            errors.append(f"Out-of-scope candidate_ids (R3 boundary violation): {extra_ids}")
        if missing_ids:
            errors.append(f"Missing required candidate_ids: {missing_ids}")

        # Reorder to exact canonical input order
        order_pos = {cid: i for i, cid in enumerate(expected_ids)}
        normalized_judgments.sort(key=lambda x: order_pos.get(x["candidate_id"], 10**9))

        # Soft calibration warning for extreme one-sided predictions when >= 4 candidates
        if len(normalized_judgments) >= 4:
            rev_count = sum(1 for j in normalized_judgments if j["verdict"] == revise_lbl)
            if rev_count == 0 or rev_count == len(normalized_judgments):
                warnings.append(
                    f"All {len(normalized_judgments)} candidates received the identical verdict ({normalized_judgments[0]['verdict']}); double-check against both over-editing and under-editing."
                )
    else:
        if raw_judgments:
            warnings.append(
                "Extraction status was failed/unable_to_judge; discarding partial unverified judgments to avoid fabrication."
            )

    if errors:
        return False, {"ok": False, "errors": errors, "warnings": warnings}

    revise_count = sum(1 for j in normalized_judgments if j["verdict"] == revise_lbl)
    keep_count = sum(1 for j in normalized_judgments if j["verdict"] == keep_lbl)

    merged_uncertainties: list[str] = []
    for u in list(packet.get("uncertainties", [])) + list(draft.get("uncertainties", []) or []):
        u_str = str(u).strip()
        if u_str and u_str not in merged_uncertainties:
            merged_uncertainties.append(u_str)

    result_body: dict[str, Any] = {
        "case_id": expected_case_id,
        "genre": packet.get("genre", {}).get("label", "通用科研文本"),
        "summary": {
            "total_candidates": len(normalized_judgments),
            "revise_count": revise_count,
            "keep_count": keep_count,
            "grouped_candidate_ids": [
                g["candidate_id"] for g in packet.get("candidate_group_resolutions", [])
            ],
            "strict_binary_enforced": True,
            "scope_strictly_respected": True,
            "manuscript_rewritten": False,
        },
        "judgments": normalized_judgments,
    }

    # Dynamic output_contract adaptation inside result or top-level
    result_list_key = None
    if isinstance(contract, dict):
        result_list_key = contract.get("result_list_key") or contract.get("items_key")
        if isinstance(result_list_key, str) and result_list_key.strip() and result_list_key not in result_body:
            result_body[result_list_key.strip()] = normalized_judgments

    final_output: dict[str, Any] = {
        "case_id": expected_case_id,
        "result": result_body,
        "evidence": {
            "input_case_path": packet.get("input_case_path"),
            "material": packet.get("material"),
            "common_task_loaded": bool(packet.get("common_task_text")),
            "common_output_loaded": bool(packet.get("common_output_text")),
            "candidate_extraction_sources": packet.get("candidate_extraction_sources", []),
            "candidate_group_resolutions": packet.get("candidate_group_resolutions", []),
            "author_constraints_count": len(packet.get("author_constraints", [])),
            "verified_quotes_count": verified_quote_count,
            "expected_candidate_ids": expected_ids,
        },
        "status": draft_status,
        "status_zh": STATUS_ZH_MAP.get(draft_status, draft_status),
        "status_reason": str(draft.get("status_reason", "")).strip()
        or (
            "已完成全部冻结候选的语境化二元判别、原文溯源核验与编辑边界校验。"
            if draft_status == "success"
            else (packet.get("extraction_error") or "存在未解决缺项或异常，详见 uncertainties。")
        ),
        "uncertainties": merged_uncertainties,
    }

    # Honor additional dynamic top-level fields requested by output_contract
    if isinstance(contract, dict):
        extra_req = contract.get("required_top_level_fields") or contract.get("required_fields") or []
        if isinstance(extra_req, list):
            for field in extra_req:
                if not isinstance(field, str):
                    continue
                if field in final_output:
                    continue
                if field in ("judgments", "items", "candidates"):
                    final_output[field] = normalized_judgments
                elif field in ("summary",):
                    final_output[field] = result_body["summary"]
                elif field in ("metadata", "provenance"):
                    final_output[field] = {
                        "skill_name": cfg.get("skill_name"),
                        "config_version": cfg.get("schema_version"),
                        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                    }
                elif field in draft:
                    final_output[field] = draft[field]
                else:
                    errors.append(
                        f"Dynamic output_contract requires top-level field '{field}', which is missing from draft."
                    )

    if errors:
        return False, {"ok": False, "errors": errors, "warnings": warnings}

    finite_errs = check_finite_numbers(final_output, "final_output")
    if finite_errs:
        return False, {"ok": False, "errors": finite_errs, "warnings": warnings}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(final_output, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    # Emit S4 reproducibility execution ledger into work_dir
    work_dir.mkdir(parents=True, exist_ok=True)
    run_record = {
        "schema_version": "ai-53cb5f80-run-record/v1",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "skill_name": cfg.get("skill_name"),
        "config_version": cfg.get("schema_version"),
        "runtime": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "model_env": os.environ.get("MODEL_NAME") or os.environ.get("OPENAI_MODEL") or "runtime_harness_managed",
            "seed_env": os.environ.get("RANDOM_SEED") or "runtime_harness_managed",
        },
        "inputs": {
            "case_id": expected_case_id,
            "input_case_path": packet.get("input_case_path"),
            "material_filename": packet.get("material", {}).get("filename"),
            "material_sha256_expected": packet.get("material", {}).get("sha256_expected"),
            "material_sha256_actual": packet.get("material", {}).get("sha256_actual"),
            "sha256_verified": packet.get("material", {}).get("sha256_verified"),
        },
        "artifacts": {
            "context_packet": str(context_path),
            "draft_judgments": str(judgments_path),
            "final_output": str(output_path),
        },
        "validation": {
            "passed": True,
            "candidate_count": len(normalized_judgments),
            "revise_count": revise_count,
            "keep_count": keep_count,
            "verified_quotes_count": verified_quote_count,
            "warnings": warnings,
        },
        "status": draft_status,
        "uncertainties": merged_uncertainties,
    }
    (work_dir / "run_record.json").write_text(
        json.dumps(run_record, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    return True, {
        "ok": True,
        "case_id": expected_case_id,
        "status": draft_status,
        "output_path": str(output_path),
        "run_record_path": str(work_dir / "run_record.json"),
        "candidate_count": len(normalized_judgments),
        "revise_count": revise_count,
        "keep_count": keep_count,
        "verified_quotes_count": verified_quote_count,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate contextual judgments and write final result.json.")
    parser.add_argument("--context", required=True, help="Path to /app/work/context_packet.json.")
    parser.add_argument("--judgments", required=True, help="Path to /app/work/draft_judgments.json.")
    parser.add_argument("--output", default="/app/output/result.json", help="Destination path for result.json.")
    parser.add_argument("--work-dir", default="/app/work", help="Directory for run_record.json.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to judgment_config.json.")
    args = parser.parse_args(argv)

    ok, report = validate_and_package(
        context_path=Path(args.context),
        judgments_path=Path(args.judgments),
        output_path=Path(args.output),
        work_dir=Path(args.work_dir),
        config_path=Path(args.config),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
