"""Unified CLI entrypoint for the scientific paper translation skill pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure sibling modules import cleanly when invoked via `python -B -X utf8 scripts/pipeline.py`
SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from align_render import align_translations, build_result_json, render_bilingual_markdown
from common import read_json_utf8, write_json_utf8, write_text_utf8
from glossary_engine import build_translation_packets, merge_glossaries
from ingest_segment import extract_document, inspect_case, segment_document
from qa_audit import render_review_checklist, run_qa_audit
from validate_contract import validate_result


def cmd_inspect(args: argparse.Namespace) -> int:
    report = inspect_case(args.input_dir)
    if args.out:
        write_json_utf8(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    """Stage 1+2: Extract, segment, build merged glossary, and generate translation packets."""
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)

    page_range = None
    if args.pages:
        parts = args.pages.split("-")
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            raise SystemExit(f"Invalid --pages format: {args.pages!r}; expected START-END e.g. 1-4")
        page_range = (int(parts[0]), int(parts[1]))

    doc = extract_document(args.input)
    segmented = segment_document(doc, scope_sections=args.sections, page_range=page_range)
    seg_path = work / "segments.json"
    write_json_utf8(seg_path, segmented)

    def _load_gloss(path: str | None) -> list[dict[str, Any]]:
        if not path or not Path(path).exists():
            return []
        raw = read_json_utf8(path)
        if isinstance(raw, dict):
            return raw.get("entries", [])
        return raw if isinstance(raw, list) else []

    case_gloss: list[dict[str, Any]] = []
    if args.case_json and Path(args.case_json).exists():
        insp = inspect_case(Path(args.case_json).parent)
        case_gloss = insp.get("case_glossary", [])

    starter_path = args.starter_glossary or str(SKILL_ROOT / "templates" / "starter_glossary.json")
    glossary = merge_glossaries(
        segments=segmented["segments"],
        case_glossary=case_gloss,
        user_glossary=_load_gloss(args.glossary),
        starter_glossary=_load_gloss(starter_path),
    )
    gloss_path = work / "glossary_draft.json"
    write_json_utf8(gloss_path, glossary)

    packets = build_translation_packets(segmented["segments"], glossary, max_chars=args.max_chars)
    pkt_path = work / "translation_packets.json"
    write_json_utf8(pkt_path, {"schema_version": "1.0", "packet_count": len(packets), "packets": packets})

    summary = {
        "status": "prepared",
        "segments_path": str(seg_path),
        "glossary_draft_path": str(gloss_path),
        "packets_path": str(pkt_path),
        "pages_total": segmented["pages_total"],
        "segments_total": segmented["segments_total"],
        "segments_in_scope": segmented["segments_in_scope"],
        "packet_count": len(packets),
        "glossary_locked": glossary["locked_count"],
        "glossary_candidates": glossary["candidate_count"],
        "warnings": segmented["warnings"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    """Stage 3+4+5: Restore tokens, align, audit QA, render Markdown/checklist/result.json, and validate."""
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    segmented = read_json_utf8(args.segments)
    translations = read_json_utf8(args.translations)
    glossary = read_json_utf8(args.glossary) if args.glossary and Path(args.glossary).exists() else {"entries": [], "locked_count": 0}
    extra_fields = read_json_utf8(args.extra_fields) if args.extra_fields and Path(args.extra_fields).exists() else None
    change_records = read_json_utf8(args.change_records) if args.change_records and Path(args.change_records).exists() else []

    alignment = align_translations(segmented, translations, glossary)
    qa_report = run_qa_audit(alignment, glossary, target_language=args.target_lang)

    bilingual_md = render_bilingual_markdown(alignment, glossary, qa_report)
    checklist_md = render_review_checklist(qa_report, alignment)

    bilingual_path = out_dir / "bilingual.md"
    glossary_out_path = out_dir / "glossary.json"
    qa_path = out_dir / "qa_report.json"
    checklist_path = out_dir / "review_checklist.md"
    alignment_path = out_dir / "alignment.json"
    result_path = out_dir / "result.json"

    write_text_utf8(bilingual_path, bilingual_md)
    write_json_utf8(glossary_out_path, glossary)
    write_json_utf8(qa_path, qa_report)
    write_text_utf8(checklist_path, checklist_md)
    write_json_utf8(alignment_path, alignment)

    source_meta = [
        {
            "path": segmented.get("source_path", ""),
            "format": segmented.get("source_format", ""),
            "extraction_method": segmented.get("extraction_method", ""),
            "pages_total": segmented.get("pages_total", 0),
            "ocr_pages": segmented.get("ocr_pages", []),
            "unreadable_pages": segmented.get("unreadable_pages", []),
            "warnings": segmented.get("warnings", []),
        }
    ]
    artifacts = {
        "bilingual_markdown": str(bilingual_path),
        "alignment_json": str(alignment_path),
        "glossary_json": str(glossary_out_path),
        "qa_report_json": str(qa_path),
        "review_checklist_markdown": str(checklist_path),
    }

    case_id = args.case_id
    if not case_id and args.case_json and Path(args.case_json).exists():
        cdata = read_json_utf8(args.case_json)
        case_id = cdata.get("case_id") or cdata.get("id") or "unknown_case"
    case_id = case_id or "unknown_case"

    result = build_result_json(
        case_id=case_id,
        alignment=alignment,
        glossary_data=glossary,
        qa_report=qa_report,
        source_meta=source_meta,
        artifacts=artifacts,
        change_records=change_records,
        extra_contract_fields=extra_fields,
        source_language=segmented.get("language_profile", {}).get("primary", "en"),
        target_language=args.target_lang,
    )
    write_json_utf8(result_path, result)

    val = validate_result(result_path, case_json_path=args.case_json, output_dir=out_dir)
    out_summary = {
        "status": result["status"],
        "status_reason": result["status_reason"],
        "qa_verdict": qa_report["overall_verdict"],
        "qa_counts": qa_report["counts"],
        "metrics": qa_report["metrics"],
        "contract_valid": val["valid"],
        "contract_errors": val["errors"],
        "result_path": str(result_path),
    }
    print(json.dumps(out_summary, ensure_ascii=False, indent=2))
    return 0 if val["valid"] else 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Unified CLI for verifiable scientific paper translation.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_i = sub.add_parser("inspect", help="Inspect Harbor /input directory and case.json.")
    p_i.add_argument("--input-dir", required=True)
    p_i.add_argument("--out")
    p_i.set_defaults(func=cmd_inspect)

    p_p = sub.add_parser("prepare", help="Extract, segment, build glossary draft, and create translation packets.")
    p_p.add_argument("--input", required=True)
    p_p.add_argument("--work-dir", required=True)
    p_p.add_argument("--case-json")
    p_p.add_argument("--glossary", help="Optional user glossary JSON.")
    p_p.add_argument("--starter-glossary", help="Optional override starter glossary JSON.")
    p_p.add_argument("--sections", nargs="*")
    p_p.add_argument("--pages")
    p_p.add_argument("--max-chars", type=int, default=2200)
    p_p.set_defaults(func=cmd_prepare)

    p_f = sub.add_parser("finalize", help="Restore tokens, align, audit QA, render deliverables, and validate contract.")
    p_f.add_argument("--segments", required=True)
    p_f.add_argument("--translations", required=True)
    p_f.add_argument("--glossary")
    p_f.add_argument("--output-dir", required=True)
    p_f.add_argument("--case-id")
    p_f.add_argument("--case-json")
    p_f.add_argument("--target-lang", default="zh")
    p_f.add_argument("--extra-fields", help="Optional JSON file with additional case output_contract fields.")
    p_f.add_argument("--change-records", help="Optional JSON list of revision/change records.")
    p_f.set_defaults(func=cmd_finalize)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
