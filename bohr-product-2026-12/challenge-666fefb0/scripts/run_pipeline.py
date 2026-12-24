#!/usr/bin/env python3
"""Command 1 (Mandatory Harbor Pipeline): Schema-agnostic intake, classification,
tagging, 4-tier dedup/version lineage, reversible materialization, rollback, and query.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse, datetime as dt, json, shutil
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from engine import build_catalog_and_plan, collect_question_evidence, load_json, render_catalog_csv, render_conflicts_markdown, render_index_markdown
from extractors import discover_input_dir, extract_case_questions, scan_directory, sha256_file


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def prune_empty_dirs(root: Path) -> None:
    if root.exists() and root.is_dir():
        for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass


def execute_materialization(
    result: dict[str, Any], source_dir: Path, target_dir: Path, evidence_dir: Path,
    mode: str, resume: bool = False, clean_staging: bool = True,
) -> tuple[int, dict[str, Any]]:
    source_dir, target_dir, evidence_dir = source_dir.resolve(), target_dir.resolve(), evidence_dir.resolve()
    evidence_dir.mkdir(parents=True, exist_ok=True)
    catalog = result["materials_result"]["catalog"]

    seen_targets: set[str] = set()
    for it in catalog:
        trel = it["directory_placement"]["target_relpath"].lower()
        if trel in seen_targets:
            raise ValueError(f"Duplicate target_relpath in plan: {it['directory_placement']['target_relpath']}")
        seen_targets.add(trel)

    if mode == "copy" and clean_staging and not resume and target_dir.exists():
        if target_dir == source_dir or _is_relative_to(source_dir, target_dir) or _is_relative_to(target_dir, source_dir):
            raise ValueError(f"Refused to clean target_dir overlapping source_dir: {target_dir}")
        shutil.rmtree(target_dir)

    log_path, rb_path, diff_path = evidence_dir / "operation_log.jsonl", evidence_dir / "rollback_manifest.json", evidence_dir / "before_after_diff.json"
    ops: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    counts = {"executed": 0, "resumed_skipped": 0, "skipped_unreadable": 0, "dry_run_planned": 0, "failed": 0}

    for it in catalog:
        fid, srel, drel, esha = it["file_id"], it["source_relpath"], it["directory_placement"]["target_relpath"], it["deduplication"]["sha256"]
        sabs, dabs = source_dir / srel, target_dir / drel
        op: dict[str, Any] = {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "file_id": fid, "mode": mode,
            "source_relpath": srel, "target_relpath": drel, "source_abs": str(sabs), "target_abs": str(dabs),
            "expected_sha256": esha, "actual_sha256": None, "status": "pending", "detail": "",
        }
        if it["status"] == "failed_permission":
            op.update({"status": "skipped_unreadable", "detail": "Source unreadable during inventory."}); counts["skipped_unreadable"] += 1; ops.append(op); continue
        if mode == "dry-run":
            op.update({"status": "dry_run_planned", "detail": "Dry-run only."}); counts["dry_run_planned"] += 1; ops.append(op)
            diffs.append({"file_id": fid, "before": srel, "after": drel, "sha256": esha, "applied": False}); continue
        if resume and dabs.exists():
            try:
                csha = sha256_file(dabs)
                if esha and csha == esha:
                    op.update({"actual_sha256": csha, "status": "resumed_already_present", "detail": "Matched SHA-256 under --resume."}); counts["resumed_skipped"] += 1; ops.append(op)
                    diffs.append({"file_id": fid, "before": srel, "after": drel, "sha256": csha, "applied": True}); continue
            except OSError as exc:
                op.update({"status": "failed", "detail": f"Resume verify error: {exc}"}); counts["failed"] += 1; ops.append(op); continue
        if not sabs.exists():
            op.update({"status": "failed", "detail": f"Source missing: {sabs}"}); counts["failed"] += 1; ops.append(op); continue
        if dabs.exists():
            op.update({"status": "failed_collision", "detail": f"Refused to overwrite: {dabs}"}); counts["failed"] += 1; ops.append(op); continue
        try:
            pre = sha256_file(sabs)
            if esha and pre != esha:
                op.update({"status": "failed_hash_drift", "detail": f"Hash drift ({esha[:12]}->{pre[:12]})."}); counts["failed"] += 1; ops.append(op); continue
            dabs.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sabs, dabs) if mode == "copy" else shutil.move(str(sabs), str(dabs))
            post = sha256_file(dabs)
            if post != pre:
                op.update({"status": "failed_post_verify", "detail": f"Post SHA mismatch ({pre[:12]}!={post[:12]})."}); counts["failed"] += 1; ops.append(op); continue
            op.update({"actual_sha256": post, "status": "completed", "detail": f"{mode} SHA-256 verified."}); counts["executed"] += 1; ops.append(op)
            diffs.append({"file_id": fid, "before": srel, "after": drel, "sha256": post, "applied": True})
        except OSError as exc:
            op.update({"status": "failed", "detail": f"OS error: {exc}"}); counts["failed"] += 1; ops.append(op)

    with log_path.open("w", encoding="utf-8") as lf:
        for op in ops:
            lf.write(json.dumps(op, ensure_ascii=False) + "\n")
    rb_manifest = {
        "schema_version": "1.0.0", "created_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "case_id": result.get("case_id"), "mode": mode, "source_dir": str(source_dir), "target_dir": str(target_dir), "counts": counts,
        "entries": [{"file_id": o["file_id"], "action_taken": mode, "rollback_action": "remove_copy" if mode == "copy" else ("move_back" if mode == "move" else "none"), "source_relpath": o["source_relpath"], "target_relpath": o["target_relpath"], "sha256": o["actual_sha256"] or o["expected_sha256"], "op_status": o["status"]} for o in ops],
    }
    rb_path.write_text(json.dumps(rb_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    diff_path.write_text(json.dumps({"case_id": result.get("case_id"), "mode": mode, "source_dir": str(source_dir), "target_dir": str(target_dir), "mappings": diffs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result["operation_evidence"].update({"mode": mode, "organized_library_dir": str(target_dir), "execution_counts": counts, "rollback_manifest": rb_path.name, "operation_log": log_path.name, "before_after_diff": diff_path.name})
    if counts["failed"] > 0:
        result["status"] = "partial"
    return (0 if counts["failed"] == 0 else 1), counts


def run_rollback(manifest_path: Path, dry_run: bool = False, out_path: Path | None = None) -> int:
    manifest_path = manifest_path.resolve()
    manifest = load_json(manifest_path)
    sdir, tdir = Path(manifest["source_dir"]), Path(manifest["target_dir"])
    rep_entries: list[dict[str, Any]] = []
    counts = {"reverted": 0, "skipped": 0, "failed": 0}

    for e in reversed(manifest.get("entries", [])):
        if e.get("op_status") not in {"completed", "resumed_already_present"}:
            counts["skipped"] += 1; rep_entries.append({**e, "rollback_status": "skipped_not_applied"}); continue
        act, sabs, dabs, esha = e["rollback_action"], sdir / e["source_relpath"], tdir / e["target_relpath"], e.get("sha256")
        if dry_run:
            counts["reverted"] += 1; rep_entries.append({**e, "rollback_status": f"dry_run:{act}"}); continue
        try:
            if act == "remove_copy":
                if not dabs.exists():
                    counts["skipped"] += 1; rep_entries.append({**e, "rollback_status": "already_absent"}); continue
                if esha and sha256_file(dabs) != esha:
                    counts["failed"] += 1; rep_entries.append({**e, "rollback_status": "failed_hash_mismatch"}); continue
                dabs.unlink()
                st_lbl = "warning_source_modified" if (sabs.exists() and esha and sha256_file(sabs) != esha) else "reverted_copy_removed"
                counts["reverted"] += 1; rep_entries.append({**e, "rollback_status": st_lbl})
            elif act == "move_back":
                if not dabs.exists():
                    counts["failed"] += 1; rep_entries.append({**e, "rollback_status": "failed_missing_target"}); continue
                if sabs.exists():
                    counts["failed"] += 1; rep_entries.append({**e, "rollback_status": "failed_source_occupied"}); continue
                if esha and sha256_file(dabs) != esha:
                    counts["failed"] += 1; rep_entries.append({**e, "rollback_status": "failed_hash_mismatch"}); continue
                sabs.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dabs), str(sabs))
                rsha = sha256_file(sabs)
                if esha and rsha != esha:
                    counts["failed"] += 1; rep_entries.append({**e, "rollback_status": "failed_post_verify"}); continue
                counts["reverted"] += 1; rep_entries.append({**e, "rollback_status": "reverted_moved_back", "verified_sha256": rsha})
            else:
                counts["skipped"] += 1; rep_entries.append({**e, "rollback_status": "skipped_no_op"})
        except OSError as exc:
            counts["failed"] += 1; rep_entries.append({**e, "rollback_status": "failed_os_error", "detail": str(exc)})

    if not dry_run:
        prune_empty_dirs(tdir)
    report = {"schema_version": "1.0.0", "rolled_back_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "manifest": str(manifest_path), "dry_run": dry_run, "counts": counts, "status": "ok" if counts["failed"] == 0 else "partial_failure", "entries": rep_entries}
    rp = out_path if out_path else manifest_path.parent / "rollback_report.json"
    rp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "counts": counts, "report": str(rp.resolve())}, ensure_ascii=False))
    return 0 if counts["failed"] == 0 else 1


def run_query(args: argparse.Namespace) -> int:
    catalog = load_json(Path(args.result))["materials_result"]["catalog"]
    inv_text = {r["source_relpath"]: r.get("extracted_text", "") for r in load_json(Path(args.inventory)).get("records", [])} if args.inventory and Path(args.inventory).exists() else {}
    hits: list[dict[str, Any]] = []
    qt = args.text.lower() if args.text else None
    for it in catalog:
        if args.category and args.category not in ({it["classification"]["primary_category"]} | {s["id"] for s in it["classification"].get("secondary_categories", [])}):
            continue
        if args.tag and not any(args.tag.lower() in tg["tag"].lower() for tg in it.get("tags", [])):
            continue
        if args.stage and it["version_lineage"]["version_stage"] != args.stage:
            continue
        if args.duplicate_status and it["deduplication"]["duplicate_status"] != args.duplicate_status:
            continue
        if args.work_group and it["version_lineage"].get("work_group_id") != args.work_group:
            continue
        if args.missing_field and args.missing_field not in it.get("missing_fields", []):
            continue
        if args.only_uncertain and not it["uncertainty"]["has_uncertainty"]:
            continue
        matched_line: str | None = None
        if qt:
            mblob = "\n".join([it["source_relpath"], it["directory_placement"].get("target_relpath", ""), str(it["metadata"].get("title") or ""), " ".join(it["metadata"].get("authors") or []), str(it["metadata"].get("doi") or ""), str(it["metadata"].get("abstract_excerpt") or ""), " ".join(tg["tag"] for tg in it.get("tags", []))])
            ftxt = inv_text.get(it["source_relpath"], "")
            if qt in mblob.lower():
                matched_line = "metadata_match"
            elif ftxt and qt in ftxt.lower():
                matched_line = next((f"{it['source_relpath']}:L{lno}: {ln.strip()[:160]}" for lno, ln in enumerate(ftxt.splitlines(), 1) if qt in ln.lower()), None)
            else:
                continue
        hits.append({"file_id": it["file_id"], "source_relpath": it["source_relpath"], "target_relpath": it["directory_placement"]["target_relpath"], "document_type": it["file_type"]["document_type"], "version_stage": it["version_lineage"]["version_stage"], "work_group_id": it["version_lineage"]["work_group_id"], "retention_decision": it["version_lineage"]["retention_decision"], "primary_category": it["classification"]["primary_category"], "confidence": it["classification"]["confidence"], "title": it["metadata"].get("title"), "doi": it["metadata"].get("doi"), "sha256": it["deduplication"]["sha256"], "matched_evidence": matched_line})
    print(json.dumps({"query_hits": len(hits), "matches": hits}, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Research Library Classifier CLI.")
    for flg in ("--rollback", "--case-json", "--task-md", "--input-dir", "--work-dir", "--out-dir", "--target-dir", "--template", "--hierarchy", "--overrides", "--result", "--inventory", "--category", "--tag", "--stage", "--duplicate-status", "--work-group", "--missing-field", "--text"):
        p.add_argument(flg, default=None)
    for flg in ("--dry-run", "--query", "--resume", "--no-clean-target", "--enable-ocr", "--only-uncertain"):
        p.add_argument(flg, action="store_true")
    p.add_argument("--mode", choices=["copy", "move", "dry-run"], default="copy")
    p.add_argument("--taxonomy", default=str(SKILL_ROOT / "config" / "taxonomy.json"))
    p.add_argument("--naming-config", default=str(SKILL_ROOT / "config" / "naming_rules.json"))
    args = p.parse_args(argv)

    if args.rollback:
        return run_rollback(Path(args.rollback), dry_run=args.dry_run)
    if args.query:
        if not args.result:
            print("ERROR: --query requires --result", file=sys.stderr); return 2
        return run_query(args)
    if not args.out_dir:
        print("ERROR: --out-dir is required.", file=sys.stderr); return 2

    out_dir = Path(args.out_dir).resolve()
    work_dir = Path(args.work_dir).resolve() if args.work_dir else out_dir
    out_dir.mkdir(parents=True, exist_ok=True); work_dir.mkdir(parents=True, exist_ok=True)

    case_path = Path(args.case_json).resolve() if args.case_json and Path(args.case_json).exists() else None
    case_spec = load_json(case_path) if case_path else None
    try:
        input_dir, exclude_ctrl = discover_input_dir(Path(args.input_dir) if args.input_dir else None, case_spec, case_path)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr); return 2
    if not input_dir.exists() or not input_dir.is_dir():
        print(f"ERROR: input directory not found: {input_dir}", file=sys.stderr); return 2

    target_dir = Path(args.target_dir).resolve() if args.target_dir else (out_dir / "organized_library")
    excluded_sub = [d for d in (out_dir, work_dir, target_dir) if d != input_dir and _is_relative_to(d, input_dir)]
    inventory = scan_directory(input_dir, enable_ocr=args.enable_ocr, exclude_root_control_files=exclude_ctrl, exclude_dirs=excluded_sub)
    inv_path = work_dir / "inventory.json"
    inv_path.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    overrides = load_json(Path(args.overrides)) if args.overrides and Path(args.overrides).exists() else None
    tpl = args.template or (case_spec.get("naming_template") if isinstance(case_spec, dict) else None) or "author_year_title"
    hier = args.hierarchy or (case_spec.get("hierarchy") if isinstance(case_spec, dict) else None) or "by_topic_type"
    result = build_catalog_and_plan(inventory, load_json(Path(args.taxonomy)), load_json(Path(args.naming_config)), str(tpl), str(hier), overrides, case_spec)
    if excluded_sub:
        result["operation_evidence"]["excluded_output_dirs"] = [str(d) for d in excluded_sub]

    mat_rc, exec_counts = execute_materialization(result, input_dir, target_dir, out_dir, args.mode, args.resume, not args.no_clean_target)
    for fname, data in (
        ("result.json", result), ("catalog.json", result["materials_result"]["catalog"]),
        ("tags_summary.json", result["materials_result"]["tags_summary"]),
        ("uncertainty_and_recovery.json", {"case_id": result["case_id"], "status": result["status"], "uncertainty": result["uncertainty"], "failures_and_recovery": result["failures_and_recovery"]}),
    ):
        (out_dir / fname).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "catalog.csv").write_text(render_catalog_csv(result["materials_result"]["catalog"]), encoding="utf-8")
    (out_dir / "INDEX.md").write_text(render_index_markdown(result), encoding="utf-8")
    (out_dir / "conflicts_and_versions.md").write_text(render_conflicts_markdown(result), encoding="utf-8")

    if qs := extract_case_questions(case_spec):
        txt_by_id = {f"DOC-{i:04d}": r.get("extracted_text", "") for i, r in enumerate(inventory.get("records", []), start=1)}
        (work_dir / "question_evidence.json").write_text(json.dumps(collect_question_evidence(qs, result["materials_result"]["catalog"], txt_by_id), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"status": result["status"], "case_id": result["case_id"], "input_dir": str(input_dir), "total_input_files": result["summary"]["total_input_files"], "work_groups": result["summary"]["work_group_count"], "needs_review_or_quarantined": result["summary"]["needs_review_or_quarantined"], "unfilled_contract_fields": result["uncertainty"]["unfilled_contract_fields"], "execution_counts": exec_counts, "mode": args.mode, "out_dir": str(out_dir), "inventory": str(inv_path)}, ensure_ascii=False))
    return mat_rc


if __name__ == "__main__":
    raise SystemExit(main())
