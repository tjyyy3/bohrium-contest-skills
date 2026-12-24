#!/usr/bin/env python3
"""Main CLI orchestrator for the Research PDF Parsing Skill.

Subcommands:
  triage       Fast document triage & runtime capability probe
  parse        Full layout-aware parse -> parsed_document.json, parsed_document.md, audit_report.json
  render-crop  Render a page or bounding-box crop to PNG for visual verification
  query        Evidence-grounded search across parsed elements with exact page/section/bbox provenance
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from fidelity_audit import audit_parsed_document
from layout_order import reconstruct_reading_order
from pdf_backends import extract_document_raw, render_page_crop, triage_document
from structure_extractors import extract_document_structure


def _render_markdown(parsed_doc: Dict[str, Any]) -> str:
    """Render a clean, provenance-anchored Markdown representation of the parsed document."""
    lines: List[str] = []
    meta = parsed_doc.get("metadata", {})
    title = meta.get("title", "not_reported")
    lines.append(f"# {title if title != 'not_reported' else Path(parsed_doc['source_file']).name}")
    lines.append("")
    lines.append(f"- **Source**: `{parsed_doc['source_file']}`")
    lines.append(f"- **Status**: `{parsed_doc['status']}`")
    lines.append(f"- **Backend**: `{parsed_doc['triage'].get('backend', 'unknown')}`")
    lines.append(f"- **Pages**: {parsed_doc['triage'].get('total_pages', 0)}")
    if meta.get("authors") and meta["authors"] != "not_reported":
        lines.append(f"- **Authors**: {meta['authors']}")
    if meta.get("doi") and meta["doi"] != "not_reported":
        lines.append(f"- **DOI**: {meta['doi']}")
    if meta.get("arxiv_id") and meta["arxiv_id"] != "not_reported":
        lines.append(f"- **arXiv**: {meta['arxiv_id']}")
    lines.append("")

    if meta.get("abstract") and meta["abstract"] != "not_reported":
        ap = meta.get("abstract_provenance") or {}
        lines.append(f"## Abstract [p.{ap.get('page', 1)}]")
        lines.append("")
        lines.append(str(meta["abstract"]))
        lines.append("")

    # Body blocks in reconstructed reading order
    lines.append("## Document Content (Reconstructed Reading Order)")
    lines.append("")
    for blk in parsed_doc.get("body_blocks", []):
        role = blk.get("role", "body_paragraph")
        if role in ("title", "reference_block"):
            continue
        p_tag = f"p.{blk['page']}"
        if blk.get("printed_page") and str(blk["printed_page"]) != str(blk["page"]):
            p_tag += f" (printed {blk['printed_page']})"
        col_tag = "span" if blk.get("column_index") == 0 else f"col{blk.get('column_index', 1)}"

        if role == "section_heading":
            sec_lvl = 2
            for s in parsed_doc.get("sections", []):
                if s.get("heading_block_id") == blk["block_id"]:
                    sec_lvl = min(6, int(s.get("level", 1)) + 1)
                    break
            lines.append(f"{'#' * sec_lvl} {blk['text']} `[{p_tag}, {col_tag}]`")
            lines.append("")
        else:
            txt = blk["rich_text"] if blk.get("has_scripts") else blk["text"]
            lines.append(f"{txt} `[{p_tag}, {col_tag}]`")
            lines.append("")

    # Tables
    tables = parsed_doc.get("tables", [])
    if tables:
        lines.append("## Extracted Tables")
        lines.append("")
        for t in tables:
            p_list = ", ".join(f"p.{p}" for p in t.get("pages", [t.get("page")]))
            lines.append(f"### {t['label']} `[{p_list}]`")
            if t.get("caption") and t["caption"] != "not_reported":
                lines.append(f"> {t['caption']}")
            lines.append("")
            if t.get("image_only"):
                lines.append("*[Image-only table — cells not fabricated; inspect rendered crop.]*")
            else:
                lines.append(t.get("markdown", ""))
            lines.append("")

    # Equations
    equations = parsed_doc.get("equations", [])
    if equations:
        lines.append("## Extracted Equations")
        lines.append("")
        for eq in equations:
            lines.append(
                f"- **{eq['equation_id']}** `{eq['equation_number']}` "
                f"`[p.{eq['page']}, {eq['section_path']}, fidelity={eq['fidelity_status']}]`: "
                f"`{eq['normalized_text']}`"
            )
        lines.append("")

    # Figures
    figures = parsed_doc.get("figures", [])
    if figures:
        lines.append("## Figure Captions")
        lines.append("")
        for fig in figures:
            panels = f" (panels: {', '.join(fig['subpanel_labels'])})" if fig.get("subpanel_labels") else ""
            lines.append(f"- **{fig['label']}** `[p.{fig['page']}]`{panels}: {fig['caption']}")
        lines.append("")

    # Footnotes
    footnotes = parsed_doc.get("footnotes", [])
    if footnotes:
        lines.append("## Footnotes")
        lines.append("")
        for fn in footnotes:
            lines.append(f"- `[p.{fn['page']}]` {fn['text']}")
        lines.append("")

    # References
    refs = parsed_doc.get("references", [])
    if refs:
        lines.append("## References")
        lines.append("")
        for r in refs:
            lines.append(f"- **{r['ref_id']}** `[p.{r['page']}]`: {r['raw_text']}")
        lines.append("")

    # Uncertainty & Boundaries
    unc = parsed_doc.get("uncertainty", [])
    if unc:
        lines.append("## Uncertainty & Parsing Boundaries")
        lines.append("")
        for u in unc:
            p_str = f"p.{u['page']}" if u.get("page") else "document"
            lines.append(
                f"- **[{u['severity'].upper()}] `{u['code']}`** (`{p_str}`): {u['message']} "
                f"*(Takeover: {u.get('human_takeover', 'inspect source')})*"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def run_full_parse(
    input_path: str,
    out_dir: str,
    page_spec: str | None = None,
    prefer_backend: str = "auto",
    ocr_mode: str = "auto",
    render_flagged: bool = False,
    dpi: int = 220,
    write_table_files: bool = False,
) -> Dict[str, Any]:
    """Execute end-to-end document parsing pipeline and write structured artifacts to out_dir."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    crops_dir = str(out_path / "crops") if render_flagged else None
    enable_ocr = ocr_mode.lower() != "off"

    raw_doc = extract_document_raw(
        input_path=input_path,
        page_spec=page_spec,
        prefer_backend=prefer_backend,
        enable_ocr=enable_ocr,
        render_flagged_dir=crops_dir,
        dpi=dpi,
    )

    triage_summary = {
        "ok": raw_doc["ok"],
        "backend": raw_doc.get("backend"),
        "error_code": raw_doc.get("error_code"),
        "error_message": raw_doc.get("error_message"),
        "total_pages": raw_doc.get("total_pages", 0),
        "capabilities": raw_doc.get("capabilities", {}),
        "pages": [
            {
                "page": p["page"],
                "pdf_page_label": p.get("pdf_page_label"),
                "page_class": p["page_class"],
                "non_ws_chars": p["non_ws_chars"],
                "image_coverage": p["image_coverage"],
                "garble_ratio": p["garble"]["garble_ratio"],
                "source_method": p["source_method"],
            }
            for p in raw_doc.get("pages", [])
        ],
    }

    if not raw_doc["ok"]:
        parsed_doc: Dict[str, Any] = {
            "schema_version": "1.0.0",
            "source_file": str(input_path),
            "status": "refused" if raw_doc.get("error_code") == "encrypted_pdf" else "failed",
            "triage": triage_summary,
            "layout": {},
            "metadata": {"title": "not_reported", "authors": "not_reported", "abstract": "not_reported"},
            "sections": [],
            "body_blocks": [],
            "tables": [],
            "equations": [],
            "figures": [],
            "footnotes": [],
            "headers_footers": [],
            "references": [],
            "citations": [],
            "uncertainty": raw_doc.get("uncertainty", []),
            "provenance_summary": {},
        }
    else:
        layout_doc = reconstruct_reading_order(raw_doc)
        struct_doc = extract_document_structure(raw_doc, layout_doc)

        # Optional high-DPI crop rendering for degraded equations / image-only tables
        if render_flagged and raw_doc.get("capabilities", {}).get("can_render_crops"):
            for idx, u in enumerate(struct_doc["uncertainty"]):
                if u.get("code") in ("math_glyph_loss", "image_only_table") and u.get("page") and u.get("bbox") and not u.get("crop_path"):
                    crop_file = str(Path(crops_dir) / f"flag_{idx + 1:02d}_p{u['page']}_{u['code']}.png")
                    r_res = render_page_crop(input_path, int(u["page"]), crop_file, bbox=u["bbox"], dpi=dpi)
                    if r_res.get("ok"):
                        u["crop_path"] = r_res["out_path"]

        parsed_doc = {
            "schema_version": "1.0.0",
            "source_file": str(input_path),
            "status": "completed",
            "triage": triage_summary,
            "layout": {
                "body_median_font": layout_doc["body_median_font"],
                "page_layouts": layout_doc["page_layouts"],
                "stats": layout_doc["layout_stats"],
            },
            "metadata": struct_doc["metadata"],
            "sections": struct_doc["sections"],
            "body_blocks": struct_doc["body_blocks"],
            "tables": struct_doc["tables"],
            "equations": struct_doc["equations"],
            "figures": struct_doc["figures"],
            "footnotes": struct_doc["footnotes"],
            "headers_footers": struct_doc["headers_footers"],
            "references": struct_doc["references"],
            "citations": struct_doc["citations"],
            "uncertainty": struct_doc["uncertainty"],
            "provenance_summary": {},
        }

    audit = audit_parsed_document(parsed_doc)
    parsed_doc["status"] = audit["recommended_status"]
    parsed_doc["provenance_summary"] = audit["provenance_coverage"]

    # Write output files
    parsed_json_path = out_path / "parsed_document.json"
    audit_json_path = out_path / "audit_report.json"
    parsed_md_path = out_path / "parsed_document.md"

    parsed_json_path.write_text(json.dumps(parsed_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    audit_json_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    parsed_md_path.write_text(_render_markdown(parsed_doc), encoding="utf-8")

    if write_table_files and parsed_doc["tables"]:
        tdir = out_path / "tables"
        tdir.mkdir(parents=True, exist_ok=True)
        for t in parsed_doc["tables"]:
            tid = t["table_id"]
            if t.get("markdown"):
                (tdir / f"{tid}.md").write_text(t["markdown"] + "\n", encoding="utf-8")
            if t.get("html"):
                (tdir / f"{tid}.html").write_text(t["html"] + "\n", encoding="utf-8")
            (tdir / f"{tid}.json").write_text(json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "status": parsed_doc["status"],
        "parsed_json": str(parsed_json_path),
        "parsed_md": str(parsed_md_path),
        "audit_json": str(audit_json_path),
        "summary": {
            "pages": triage_summary["total_pages"],
            "sections": len(parsed_doc["sections"]),
            "body_blocks": len(parsed_doc["body_blocks"]),
            "tables": len(parsed_doc["tables"]),
            "equations": len(parsed_doc["equations"]),
            "figures": len(parsed_doc["figures"]),
            "references": len(parsed_doc["references"]),
            "uncertainty_count": len(parsed_doc["uncertainty"]),
        },
    }


def query_parsed(parsed_json_path: str, query_text: str, item_type: str = "all", limit: int = 10) -> List[Dict[str, Any]]:
    """Search parsed_document.json and return verbatim provenance-anchored matches."""
    doc = json.loads(Path(parsed_json_path).read_text(encoding="utf-8"))
    terms = [t.lower() for t in query_text.split() if t.strip()]
    if not terms:
        return []

    candidates: List[Dict[str, Any]] = []

    def score_text(txt: str) -> int:
        low = txt.lower()
        return sum(low.count(t) for t in terms)

    if item_type in ("all", "body"):
        for b in doc.get("body_blocks", []):
            sc = score_text(b.get("text", ""))
            if sc > 0:
                candidates.append({
                    "type": "body",
                    "id": b["block_id"],
                    "score": sc,
                    "page": b["page"],
                    "printed_page": b.get("printed_page"),
                    "section_path": b.get("section_path"),
                    "bbox": b.get("bbox"),
                    "verbatim": b["text"],
                })
    if item_type in ("all", "table"):
        for t in doc.get("tables", []):
            hay = f"{t.get('label', '')} {t.get('caption', '')} {t.get('markdown', '')}"
            sc = score_text(hay)
            if sc > 0:
                candidates.append({
                    "type": "table",
                    "id": t["table_id"],
                    "score": sc,
                    "page": t["page"],
                    "pages": t.get("pages"),
                    "section_path": t.get("section_path"),
                    "bbox": t.get("bbox"),
                    "verbatim": t.get("caption", "") + "\n" + t.get("markdown", ""),
                })
    if item_type in ("all", "equation"):
        for e in doc.get("equations", []):
            sc = score_text(e.get("normalized_text", "") + " " + e.get("raw_text", ""))
            if sc > 0:
                candidates.append({
                    "type": "equation",
                    "id": e["equation_id"],
                    "score": sc,
                    "page": e["page"],
                    "section_path": e.get("section_path"),
                    "bbox": e.get("bbox"),
                    "verbatim": e["normalized_text"],
                    "fidelity_status": e.get("fidelity_status"),
                })
    if item_type in ("all", "figure"):
        for f in doc.get("figures", []):
            sc = score_text(f.get("caption", ""))
            if sc > 0:
                candidates.append({
                    "type": "figure",
                    "id": f["figure_id"],
                    "score": sc,
                    "page": f["page"],
                    "section_path": f.get("section_path"),
                    "bbox": f.get("caption_bbox"),
                    "verbatim": f["caption"],
                })
    if item_type in ("all", "reference"):
        for r in doc.get("references", []):
            sc = score_text(r.get("raw_text", ""))
            if sc > 0:
                candidates.append({
                    "type": "reference",
                    "id": r["ref_id"],
                    "score": sc,
                    "page": r["page"],
                    "bbox": r.get("bbox"),
                    "verbatim": r["raw_text"],
                })
    if item_type in ("all", "footnote"):
        for fn in doc.get("footnotes", []):
            sc = score_text(fn.get("text", ""))
            if sc > 0:
                candidates.append({
                    "type": "footnote",
                    "id": fn["footnote_id"],
                    "score": sc,
                    "page": fn["page"],
                    "bbox": fn.get("bbox"),
                    "verbatim": fn["text"],
                })

    candidates.sort(key=lambda x: (-x["score"], x.get("page") or 0))
    return candidates[:limit]


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Research PDF Parsing Skill CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tri = sub.add_parser("triage", help="Fast document triage and capability check")
    p_tri.add_argument("--input", required=True, help="Path to PDF or text document")
    p_tri.add_argument("--pages", default=None, help="Optional 1-indexed page spec, e.g. 1-5")
    p_tri.add_argument("--out", default=None, help="Optional output JSON path")

    p_parse = sub.add_parser("parse", help="Run full layout-aware academic document parsing")
    p_parse.add_argument("--input", required=True, help="Path to PDF or text document")
    p_parse.add_argument("--out-dir", required=True, help="Output directory for parsed artifacts")
    p_parse.add_argument("--pages", default=None, help="Optional 1-indexed page spec")
    p_parse.add_argument("--backend", default="auto", choices=["auto", "pymupdf", "pdftotext", "pypdf", "stdlib"])
    p_parse.add_argument("--ocr", default="auto", choices=["auto", "off", "force"])
    p_parse.add_argument("--render-flagged", action="store_true", help="Render PNG crops for scanned/garbled/image-only regions")
    p_parse.add_argument("--write-tables", action="store_true", help="Write individual table_*.md/html/json files")
    p_parse.add_argument("--dpi", type=int, default=220, help="Rasterization DPI for crops/OCR")

    p_crop = sub.add_parser("render-crop", help="Render a page or bounding-box crop to PNG")
    p_crop.add_argument("--input", required=True, help="Path to PDF")
    p_crop.add_argument("--page", type=int, required=True, help="1-indexed physical page number")
    p_crop.add_argument("--bbox", default=None, help="Optional x0,y0,x1,y1 in PDF points")
    p_crop.add_argument("--out", required=True, help="Destination PNG path")
    p_crop.add_argument("--dpi", type=int, default=220)

    p_q = sub.add_parser("query", help="Search parsed_document.json with provenance")
    p_q.add_argument("--parsed", required=True, help="Path to parsed_document.json")
    p_q.add_argument("--q", required=True, help="Search query string")
    p_q.add_argument("--type", default="all", choices=["all", "body", "table", "equation", "figure", "reference", "footnote"])
    p_q.add_argument("--limit", type=int, default=10)

    args = parser.parse_args(argv)

    if args.cmd == "triage":
        res = triage_document(args.input, page_spec=args.pages)
        txt = json.dumps(res, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(txt, encoding="utf-8")
        print(txt)
        return 0 if res["ok"] else 2

    if args.cmd == "parse":
        res = run_full_parse(
            input_path=args.input,
            out_dir=args.out_dir,
            page_spec=args.pages,
            prefer_backend=args.backend,
            ocr_mode=args.ocr,
            render_flagged=args.render_flagged,
            dpi=args.dpi,
            write_table_files=args.write_tables,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["status"] not in ("failed",) else 2

    if args.cmd == "render-crop":
        bbox = [float(v.strip()) for v in args.bbox.split(",")] if args.bbox else None
        res = render_page_crop(args.input, args.page, args.out, bbox=bbox, dpi=args.dpi)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 2

    if args.cmd == "query":
        matches = query_parsed(args.parsed, args.q, item_type=args.type, limit=args.limit)
        print(json.dumps({"query": args.q, "count": len(matches), "matches": matches}, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
