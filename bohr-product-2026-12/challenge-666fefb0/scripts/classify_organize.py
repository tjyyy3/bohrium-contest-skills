#!/usr/bin/env python3
"""Step 2 CLI: Classify, tag, name, deduplicate, resolve version lineage, and generate
structured deliverables (result.json, catalog.json, catalog.csv, INDEX.md, etc.).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from classifier_engine import (
    build_catalog_and_plan,
    load_json,
    render_catalog_csv,
    render_conflicts_markdown,
    render_index_markdown,
)
from text_extractors import scan_directory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Classify, tag, name, and deduplicate a research material library.")
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--inventory", help="Path to inventory.json produced by inventory_extract.py.")
    src_group.add_argument("--input-dir", help="Scan this directory directly without a separate inventory step.")
    parser.add_argument("--out-dir", required=True, help="Directory where deliverables (result.json, catalog.json, INDEX.md, ...) are written.")
    parser.add_argument("--taxonomy", default=str(SKILL_ROOT / "config" / "taxonomy.json"), help="Path to taxonomy JSON.")
    parser.add_argument("--naming-config", default=str(SKILL_ROOT / "config" / "naming_rules.json"), help="Path to naming rules JSON.")
    parser.add_argument("--template", default="author_year_title", help="Naming template key from naming_rules.json.")
    parser.add_argument("--hierarchy", default="by_topic_type", help="Directory hierarchy preset from naming_rules.json.")
    parser.add_argument("--overrides", default=None, help="Optional JSON file with evidence-backed human/agent overrides.")
    parser.add_argument("--case-json", default=None, help="Optional Harbor /input/case.json for case_id and output_contract passthrough.")
    parser.add_argument("--enable-ocr", action="store_true", help="Enable OCR fallback when scanning --input-dir directly.")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.inventory:
        inv_path = Path(args.inventory)
        if not inv_path.exists():
            print(f"ERROR: inventory file not found: {inv_path}", file=sys.stderr)
            return 2
        inventory = load_json(inv_path)
    else:
        in_dir = Path(args.input_dir)
        if not in_dir.exists() or not in_dir.is_dir():
            print(f"ERROR: input directory not found: {in_dir}", file=sys.stderr)
            return 2
        inventory = scan_directory(in_dir, enable_ocr=args.enable_ocr)
        (out_dir / "inventory.json").write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    taxonomy = load_json(Path(args.taxonomy))
    naming_cfg = load_json(Path(args.naming_config))
    overrides = load_json(Path(args.overrides)) if args.overrides else None
    case_spec = load_json(Path(args.case_json)) if args.case_json and Path(args.case_json).exists() else None

    result = build_catalog_and_plan(
        inventory=inventory,
        taxonomy=taxonomy,
        naming_cfg=naming_cfg,
        template_name=args.template,
        hierarchy_name=args.hierarchy,
        overrides=overrides,
        case_spec=case_spec,
    )

    # Write full suite of deliverables
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "catalog.json").write_text(
        json.dumps(result["materials_result"]["catalog"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "catalog.csv").write_text(render_catalog_csv(result["materials_result"]["catalog"]), encoding="utf-8")
    (out_dir / "INDEX.md").write_text(render_index_markdown(result), encoding="utf-8")
    (out_dir / "conflicts_and_versions.md").write_text(render_conflicts_markdown(result), encoding="utf-8")
    (out_dir / "tags_summary.json").write_text(
        json.dumps(result["materials_result"]["tags_summary"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "uncertainty_and_recovery.json").write_text(
        json.dumps(
            {
                "case_id": result["case_id"],
                "status": result["status"],
                "uncertainty": result["uncertainty"],
                "failures_and_recovery": result["failures_and_recovery"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "status": result["status"],
                "case_id": result["case_id"],
                "total_input_files": result["summary"]["total_input_files"],
                "work_groups": result["summary"]["work_group_count"],
                "needs_review_or_quarantined": result["summary"]["needs_review_or_quarantined"],
                "out_dir": str(out_dir.resolve()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
