#!/usr/bin/env python3
"""Rollback CLI: Safely reverse an applied copy or move transaction using rollback_manifest.json
and verify SHA-256 checksums on every restored file.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from text_extractors import sha256_file


def prune_empty_dirs(root: Path) -> None:
    if not root.exists() or not root.is_dir():
        return
    for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rollback an applied organization plan with SHA-256 verification.")
    parser.add_argument("--manifest", required=True, help="Path to rollback_manifest.json.")
    parser.add_argument("--out", default=None, help="Optional path for rollback_report.json.")
    parser.add_argument("--dry-run", action="store_true", help="Preview rollback actions without touching disk.")
    args = parser.parse_args(argv)

    manifest_path = Path(args.manifest).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_dir = Path(manifest["source_dir"])
    target_dir = Path(manifest["target_dir"])

    entries_report: list[dict[str, Any]] = []
    counts = {"reverted": 0, "skipped": 0, "failed": 0}

    for entry in reversed(manifest.get("entries", [])):
        if entry.get("op_status") not in {"completed", "resumed_already_present"}:
            counts["skipped"] += 1
            entries_report.append({**entry, "rollback_status": "skipped_not_applied"})
            continue

        rb_action = entry["rollback_action"]
        src_abs = source_dir / entry["source_relpath"]
        dst_abs = target_dir / entry["target_relpath"]
        expected_sha = entry.get("sha256")

        if args.dry_run:
            entries_report.append({**entry, "rollback_status": f"dry_run:{rb_action}"})
            counts["reverted"] += 1
            continue

        try:
            if rb_action == "remove_copy":
                if not dst_abs.exists():
                    entries_report.append({**entry, "rollback_status": "already_absent"})
                    counts["skipped"] += 1
                    continue
                cur_sha = sha256_file(dst_abs)
                if expected_sha and cur_sha != expected_sha:
                    entries_report.append(
                        {**entry, "rollback_status": "failed_hash_mismatch", "detail": f"Refused to remove modified target ({cur_sha[:12]} != {expected_sha[:12]})."}
                    )
                    counts["failed"] += 1
                    continue
                dst_abs.unlink()
                # Also confirm original copy still intact
                if src_abs.exists() and expected_sha and sha256_file(src_abs) != expected_sha:
                    entries_report.append({**entry, "rollback_status": "warning_source_modified"})
                else:
                    entries_report.append({**entry, "rollback_status": "reverted_copy_removed"})
                counts["reverted"] += 1

            elif rb_action == "move_back":
                if not dst_abs.exists():
                    entries_report.append({**entry, "rollback_status": "failed_missing_target", "detail": f"Target missing: {dst_abs}"})
                    counts["failed"] += 1
                    continue
                if src_abs.exists():
                    entries_report.append({**entry, "rollback_status": "failed_source_occupied", "detail": f"Refused to overwrite existing source: {src_abs}"})
                    counts["failed"] += 1
                    continue
                cur_sha = sha256_file(dst_abs)
                if expected_sha and cur_sha != expected_sha:
                    entries_report.append({**entry, "rollback_status": "failed_hash_mismatch", "detail": f"Target hash drifted ({cur_sha[:12]} != {expected_sha[:12]})."})
                    counts["failed"] += 1
                    continue
                src_abs.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst_abs), str(src_abs))
                restored_sha = sha256_file(src_abs)
                if expected_sha and restored_sha != expected_sha:
                    entries_report.append({**entry, "rollback_status": "failed_post_verify"})
                    counts["failed"] += 1
                    continue
                entries_report.append({**entry, "rollback_status": "reverted_moved_back", "verified_sha256": restored_sha})
                counts["reverted"] += 1
            else:
                counts["skipped"] += 1
                entries_report.append({**entry, "rollback_status": "skipped_no_op"})
        except OSError as exc:
            counts["failed"] += 1
            entries_report.append({**entry, "rollback_status": "failed_os_error", "detail": str(exc)})

    if not args.dry_run:
        prune_empty_dirs(target_dir)

    report = {
        "schema_version": "1.0.0",
        "rolled_back_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "manifest": str(manifest_path),
        "dry_run": args.dry_run,
        "counts": counts,
        "status": "ok" if counts["failed"] == 0 else "partial_failure",
        "entries": entries_report,
    }
    out_path = Path(args.out) if args.out else manifest_path.parent / "rollback_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({"status": report["status"], "counts": counts, "report": str(out_path.resolve())}, ensure_ascii=False))
    return 0 if counts["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
