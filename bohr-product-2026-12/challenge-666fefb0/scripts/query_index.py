#!/usr/bin/env python3
"""Search & Audit CLI over organized catalog.json / result.json and inventory.json.

Allows Agents and researchers to query files by category, controlled tag, version stage,
duplicate status, work group, missing fields, uncertainty flag, or full-text keyword,
always returning provenance-anchored citations.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search and audit a classified research library catalog.")
    parser.add_argument("--result", required=True, help="Path to result.json.")
    parser.add_argument("--inventory", default=None, help="Optional path to inventory.json for full-text search.")
    parser.add_argument("--category", default=None, help="Filter by primary or secondary category id.")
    parser.add_argument("--tag", default=None, help="Filter by canonical tag (exact or substring).")
    parser.add_argument("--stage", default=None, help="Filter by version_stage.")
    parser.add_argument("--duplicate-status", default=None, help="Filter by duplicate_status.")
    parser.add_argument("--work-group", default=None, help="Filter by work_group_id (e.g., WORK-001).")
    parser.add_argument("--missing-field", default=None, help="Filter files missing a specific metadata field.")
    parser.add_argument("--only-uncertain", action="store_true", help="Only return files with uncertainty or review flags.")
    parser.add_argument("--text", default=None, help="Case-insensitive keyword search across metadata and extracted text.")
    args = parser.parse_args(argv)

    res = json.loads(Path(args.result).read_text(encoding="utf-8"))
    catalog = res["materials_result"]["catalog"]

    inv_text_by_rel: dict[str, str] = {}
    if args.inventory and Path(args.inventory).exists():
        inv = json.loads(Path(args.inventory).read_text(encoding="utf-8"))
        for r in inv.get("records", []):
            inv_text_by_rel[r["source_relpath"]] = r.get("extracted_text", "")

    hits: list[dict[str, Any]] = []
    q_text = args.text.lower() if args.text else None

    for it in catalog:
        if args.category:
            cats = {it["classification"]["primary_category"]} | {s["id"] for s in it["classification"].get("secondary_categories", [])}
            if args.category not in cats:
                continue
        if args.tag:
            t_low = args.tag.lower()
            if not any(t_low in tg["tag"].lower() for tg in it.get("tags", [])):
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
        if q_text:
            blob_parts = [
                it["source_relpath"],
                it["directory_placement"].get("target_relpath", ""),
                str(it["metadata"].get("title") or ""),
                " ".join(it["metadata"].get("authors") or []),
                str(it["metadata"].get("venue_or_journal") or ""),
                str(it["metadata"].get("doi") or ""),
                str(it["metadata"].get("abstract_excerpt") or ""),
                " ".join(tg["tag"] for tg in it.get("tags", [])),
            ]
            meta_blob = "\n".join(blob_parts)
            full_txt = inv_text_by_rel.get(it["source_relpath"], "")
            if q_text in meta_blob.lower():
                matched_line = "metadata_match"
            elif full_txt and q_text in full_txt.lower():
                for lno, line in enumerate(full_txt.splitlines(), start=1):
                    if q_text in line.lower():
                        matched_line = f"{it['source_relpath']}:L{lno}: {line.strip()[:160]}"
                        break
            else:
                continue

        hits.append(
            {
                "file_id": it["file_id"],
                "source_relpath": it["source_relpath"],
                "target_relpath": it["directory_placement"]["target_relpath"],
                "document_type": it["file_type"]["document_type"],
                "version_stage": it["version_lineage"]["version_stage"],
                "work_group_id": it["version_lineage"]["work_group_id"],
                "retention_decision": it["version_lineage"]["retention_decision"],
                "primary_category": it["classification"]["primary_category"],
                "confidence": it["classification"]["confidence"],
                "title": it["metadata"].get("title"),
                "doi": it["metadata"].get("doi"),
                "sha256": it["deduplication"]["sha256"],
                "matched_evidence": matched_line,
            }
        )

    print(json.dumps({"query_hits": len(hits), "matches": hits}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
