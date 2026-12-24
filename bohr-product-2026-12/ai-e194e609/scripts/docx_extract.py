"""Pure-stdlib Word (.docx), input.json, and structured JSON/Markdown extractor.

Extracts:
- Paragraphs and table cells in document order
- Yellow (and other) text highlights (w:highlight / w:shd)
- Native Word comments (word/comments.xml) mapped to exact text ranges
- Numbered target passages (E01..E08 / E09) vs. read-only context & locked spans
- Input SHA-256 verification against input.json material metadata
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    TARGET_ID_RE,
    TARGET_MENTION_RE,
    load_json_utf8,
    read_text_utf8,
    sha256_file,
    sha256_text,
    write_json_utf8,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_TAG = f"{{{W_NS}}}"


def _w(name: str) -> str:
    return f"{W_TAG}{name}"


def _parse_comments_xml(zf: zipfile.ZipFile) -> dict[str, dict[str, str]]:
    """Parse word/comments.xml into {comment_id: {id, author, date, text}}."""
    if "word/comments.xml" not in zf.namelist():
        return {}
    raw = zf.read("word/comments.xml")
    root = ET.fromstring(raw)
    comments: dict[str, dict[str, str]] = {}
    for c_el in root.findall(_w("comment")):
        cid = c_el.attrib.get(_w("id")) or c_el.attrib.get("id") or ""
        author = c_el.attrib.get(_w("author")) or c_el.attrib.get("author") or ""
        date = c_el.attrib.get(_w("date")) or c_el.attrib.get("date") or ""
        texts = [t.text or "" for t in c_el.iter(_w("t"))]
        comments[cid] = {
            "comment_id": cid,
            "author": author,
            "date": date,
            "text": "".join(texts).strip(),
        }
    return comments


def _run_highlight_color(r_el: ET.Element) -> str | None:
    """Return highlight color or non-white shading fill for a run, if any."""
    rpr = r_el.find(_w("rPr"))
    if rpr is None:
        return None
    hl = rpr.find(_w("highlight"))
    if hl is not None:
        val = hl.attrib.get(_w("val")) or hl.attrib.get("val")
        if val and val.lower() != "none":
            return val.lower()
    shd = rpr.find(_w("shd"))
    if shd is not None:
        fill = (shd.attrib.get(_w("fill")) or shd.attrib.get("fill") or "").upper()
        if fill and fill not in ("AUTO", "FFFFFF", "000000", "NONE"):
            if fill in ("FFFF00", "FFF2CC", "FFE699", "FFEB9C", "FFFF99"):
                return "yellow"
            return f"shd:{fill}"
    return None


def _extract_paragraph_info(
    p_el: ET.Element,
    comments_map: dict[str, dict[str, str]],
    active_comments: set[str],
    location: str,
) -> dict[str, Any]:
    """Extract text, highlights, and anchored comments from a w:p element."""
    text_parts: list[str] = []
    highlights: list[dict[str, str]] = []
    para_comment_ids: list[str] = list(active_comments)
    comment_anchored_text: dict[str, list[str]] = {cid: [] for cid in active_comments}

    def record_text(txt: str) -> None:
        if not txt:
            return
        text_parts.append(txt)
        for cid in active_comments:
            comment_anchored_text.setdefault(cid, []).append(txt)

    for child in p_el:
        tag = child.tag
        if tag == _w("commentRangeStart"):
            cid = child.attrib.get(_w("id")) or child.attrib.get("id") or ""
            if cid:
                active_comments.add(cid)
                if cid not in para_comment_ids:
                    para_comment_ids.append(cid)
                comment_anchored_text.setdefault(cid, [])
        elif tag == _w("commentRangeEnd"):
            cid = child.attrib.get(_w("id")) or child.attrib.get("id") or ""
            active_comments.discard(cid)
        elif tag == _w("r"):
            hl_color = _run_highlight_color(child)
            run_buf: list[str] = []
            for sub in child:
                if sub.tag == _w("t"):
                    if sub.text:
                        run_buf.append(sub.text)
                elif sub.tag == _w("tab"):
                    run_buf.append("\t")
                elif sub.tag == _w("br"):
                    run_buf.append("\n")
                elif sub.tag == _w("commentReference"):
                    cid = sub.attrib.get(_w("id")) or sub.attrib.get("id") or ""
                    if cid and cid not in para_comment_ids:
                        para_comment_ids.append(cid)
            run_text = "".join(run_buf)
            if run_text:
                record_text(run_text)
                if hl_color:
                    if highlights and highlights[-1]["color"] == hl_color:
                        highlights[-1]["text"] += run_text
                    else:
                        highlights.append({"color": hl_color, "text": run_text})
        elif tag == _w("hyperlink"):
            for r_sub in child.findall(_w("r")):
                t_buf = "".join(t.text or "" for t in r_sub.iter(_w("t")))
                record_text(t_buf)

    full_text = "".join(text_parts).strip()
    resolved_comments: list[dict[str, str]] = []
    for cid in para_comment_ids:
        meta = comments_map.get(cid, {"comment_id": cid, "author": "", "date": "", "text": ""})
        resolved_comments.append(
            {
                "comment_id": cid,
                "author": meta.get("author", ""),
                "date": meta.get("date", ""),
                "comment_text": meta.get("text", ""),
                "anchored_text": "".join(comment_anchored_text.get(cid, [])).strip(),
            }
        )

    return {
        "location": location,
        "text": full_text,
        "highlights": highlights,
        "comments": resolved_comments,
    }


def parse_docx_blocks(docx_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, str]]]:
    """Extract ordered body paragraphs and table rows from a .docx file."""
    if not docx_path.exists():
        raise FileNotFoundError(f"DOCX file not found: {docx_path}")
    try:
        zf = zipfile.ZipFile(docx_path, "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid .docx archive: {docx_path}") from exc

    with zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError(f"Missing word/document.xml inside {docx_path}")
        comments_map = _parse_comments_xml(zf)
        doc_root = ET.fromstring(zf.read("word/document.xml"))
        body = doc_root.find(_w("body"))
        if body is None:
            raise ValueError(f"Missing w:body inside {docx_path}")

        blocks: list[dict[str, Any]] = []
        tables: list[dict[str, Any]] = []
        active_comments: set[str] = set()
        p_idx = 0
        t_idx = 0

        for elem in body:
            if elem.tag == _w("p"):
                p_idx += 1
                info = _extract_paragraph_info(elem, comments_map, active_comments, f"body.p[{p_idx}]")
                info["block_type"] = "paragraph"
                if info["text"] or info["comments"]:
                    blocks.append(info)
            elif elem.tag == _w("tbl"):
                t_idx += 1
                rows_data: list[dict[str, Any]] = []
                for r_i, tr in enumerate(elem.findall(_w("tr")), start=1):
                    cells: list[dict[str, Any]] = []
                    for c_i, tc in enumerate(tr.findall(_w("tc")), start=1):
                        cell_paras: list[dict[str, Any]] = []
                        for cp_i, cp in enumerate(tc.findall(_w("p")), start=1):
                            pinfo = _extract_paragraph_info(
                                cp,
                                comments_map,
                                active_comments,
                                f"table[{t_idx}].row[{r_i}].cell[{c_i}].p[{cp_i}]",
                            )
                            if pinfo["text"] or pinfo["comments"]:
                                cell_paras.append(pinfo)
                        cell_text = "\n".join(p["text"] for p in cell_paras if p["text"]).strip()
                        cell_hl = [h for p in cell_paras for h in p["highlights"]]
                        cell_cm = [c for p in cell_paras for c in p["comments"]]
                        cells.append(
                            {
                                "location": f"table[{t_idx}].row[{r_i}].cell[{c_i}]",
                                "text": cell_text,
                                "highlights": cell_hl,
                                "comments": cell_cm,
                            }
                        )
                    rows_data.append({"row_index": r_i, "cells": cells})
                tables.append({"table_index": t_idx, "rows": rows_data})
        return blocks, tables, comments_map


def _collect_targets_from_docx(
    blocks: list[dict[str, Any]],
    tables: list[dict[str, Any]],
    comments_map: dict[str, dict[str, str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Separate numbered targets (E01..En), read-only context, and global instructions."""
    targets_by_id: dict[str, dict[str, Any]] = {}
    readonly_context: list[dict[str, Any]] = []
    global_instructions: list[str] = []

    def register_target(
        tid: str,
        text: str,
        location: str,
        highlights: list[dict[str, str]],
        comments: list[dict[str, str]],
        edit_instruction: str = "",
        lock_notes: str = "",
    ) -> None:
        existing = targets_by_id.get(tid)
        if existing is None:
            targets_by_id[tid] = {
                "target_id": tid,
                "original_text": text,
                "location": location,
                "highlights": list(highlights),
                "comments": list(comments),
                "edit_instruction": edit_instruction,
                "lock_notes": lock_notes,
            }
        else:
            # Merge supplementary table metadata/instructions if target was already found in body.
            if not existing["original_text"] and text:
                existing["original_text"] = text
            existing["highlights"].extend(highlights)
            existing["comments"].extend(comments)
            if edit_instruction and edit_instruction not in existing["edit_instruction"]:
                existing["edit_instruction"] = (
                    f"{existing['edit_instruction']}; {edit_instruction}".strip("; ")
                )
            if lock_notes and lock_notes not in existing["lock_notes"]:
                existing["lock_notes"] = f"{existing['lock_notes']}; {lock_notes}".strip("; ")

    # 1. Inspect paragraphs.
    for blk in blocks:
        txt = blk["text"]
        m = TARGET_ID_RE.match(txt)
        if m:
            tid = m.group(1).upper()
            body_text = m.group(2).strip() or txt
            comment_instr = "; ".join(c["comment_text"] for c in blk["comments"] if c.get("comment_text"))
            register_target(
                tid=tid,
                text=body_text,
                location=blk["location"],
                highlights=blk["highlights"],
                comments=blk["comments"],
                edit_instruction=comment_instr,
            )
            continue

        # Check if a comment anchored on this paragraph explicitly tags E01..E99.
        comment_tid = None
        for cm in blk["comments"]:
            tm = TARGET_MENTION_RE.search(cm.get("comment_text", ""))
            if tm:
                comment_tid = tm.group(1).upper()
                break
        if comment_tid:
            comment_instr = "; ".join(c["comment_text"] for c in blk["comments"] if c.get("comment_text"))
            register_target(
                tid=comment_tid,
                text=txt,
                location=blk["location"],
                highlights=blk["highlights"],
                comments=blk["comments"],
                edit_instruction=comment_instr,
            )
        else:
            if any(k in txt for k in ("编辑要求", "修改范围", "锁定", "作者要求", "Editorial", "Scope")):
                global_instructions.append(txt)
            readonly_context.append(
                {
                    "location": blk["location"],
                    "text": txt,
                    "sha256": sha256_text(txt),
                }
            )

    # 2. Inspect tables for target rows or editorial specification tables.
    for tbl in tables:
        for row in tbl["rows"]:
            cells = row["cells"]
            cell_texts = [c["text"].strip() for c in cells]
            if not any(cell_texts):
                continue
            first = cell_texts[0]
            m = re.fullmatch(r"[\[\(【]?(E\d{2})[\]\)】]?", first, re.IGNORECASE)
            if m:
                tid = m.group(1).upper()
                # Heuristic: if target not yet captured from body, cell[1] is passage or instruction;
                # if already in body, treat remaining cells as edit instructions / lock notes.
                rest = [t for t in cell_texts[1:] if t]
                row_hl = [h for c in cells for h in c["highlights"]]
                row_cm = [cm for c in cells for cm in c["comments"]]
                if tid not in targets_by_id:
                    passage_txt = rest[0] if rest else ""
                    instr_txt = " | ".join(rest[1:]) if len(rest) > 1 else ""
                    register_target(
                        tid=tid,
                        text=passage_txt,
                        location=cells[0]["location"],
                        highlights=row_hl,
                        comments=row_cm,
                        edit_instruction=instr_txt,
                    )
                else:
                    register_target(
                        tid=tid,
                        text="",
                        location=cells[0]["location"],
                        highlights=row_hl,
                        comments=row_cm,
                        edit_instruction=" | ".join(rest),
                    )
            else:
                joined = " | ".join(t for t in cell_texts if t)
                if any(k in joined for k in ("编辑要求", "锁定", "范围", "注意", "Instruction", "Lock")):
                    global_instructions.append(joined)
                readonly_context.append(
                    {
                        "location": f"table[{tbl['table_index']}].row[{row['row_index']}]",
                        "text": joined,
                        "sha256": sha256_text(joined),
                    }
                )

    # 3. Any orphan comments mentioning E01..E99 not attached to paragraphs.
    for cid, meta in comments_map.items():
        tm = TARGET_MENTION_RE.search(meta.get("text", ""))
        if tm:
            tid = tm.group(1).upper()
            if tid in targets_by_id and not any(
                c.get("comment_id") == cid for c in targets_by_id[tid]["comments"]
            ):
                targets_by_id[tid]["comments"].append(
                    {
                        "comment_id": cid,
                        "author": meta.get("author", ""),
                        "date": meta.get("date", ""),
                        "comment_text": meta.get("text", ""),
                        "anchored_text": "",
                    }
                )
                if meta.get("text"):
                    existing_instr = targets_by_id[tid]["edit_instruction"]
                    if meta["text"] not in existing_instr:
                        targets_by_id[tid]["edit_instruction"] = (
                            f"{existing_instr}; {meta['text']}".strip("; ")
                        )

    ordered_targets = [targets_by_id[k] for k in sorted(targets_by_id.keys())]
    return ordered_targets, readonly_context, global_instructions


def extract_from_json_case(input_path: Path) -> dict[str, Any]:
    """Extract a case from either a challenge input.json (referencing .docx) or a structured JSON case."""
    data = load_json_utf8(input_path)
    if not isinstance(data, dict):
        raise ValueError("Input JSON must be an object")

    # Case A: Challenge input.json pointing to material.path (.docx)
    if "material" in data and isinstance(data["material"], dict):
        case_id = str(data.get("case_id") or "UNKNOWN")
        mat = data["material"]
        rel_path = mat.get("path") or mat.get("filename") or ""
        expected_sha = str(mat.get("sha256") or "").lower()
        mat_path = (input_path.parent / rel_path).resolve()

        common_notes: list[str] = []
        for key in ("common_task", "common_output"):
            rel = data.get(key)
            if isinstance(rel, str) and rel:
                p = (input_path.parent / rel).resolve()
                if p.exists():
                    common_notes.append(f"[{key}] " + read_text_utf8(p).strip())
        if data.get("case_specific_instruction"):
            common_notes.append(f"[case_specific_instruction] {data['case_specific_instruction']}")

        if not mat_path.exists():
            return {
                "case_id": case_id,
                "extraction_status": "missing_material",
                "extraction_source": "input_json_without_material",
                "document_meta": {
                    "input_json": str(input_path),
                    "expected_material": str(mat_path),
                    "expected_sha256": expected_sha,
                    "actual_sha256": None,
                    "sha256_verified": False,
                    "global_instructions": common_notes,
                },
                "targets": [],
                "readonly_context": [],
                "warnings": [f"Referenced manuscript file missing: {mat_path}"],
            }

        actual_sha = sha256_file(mat_path)
        sha_ok = (actual_sha == expected_sha) if expected_sha else None
        blocks, tables, comments_map = parse_docx_blocks(mat_path)
        targets, readonly_ctx, doc_instr = _collect_targets_from_docx(blocks, tables, comments_map)
        warnings: list[str] = []
        if sha_ok is False:
            warnings.append(
                f"SHA-256 mismatch for {mat_path.name}: expected {expected_sha}, got {actual_sha}"
            )
        if not targets:
            warnings.append("No numbered targets (E01..En) detected inside Word document.")

        return {
            "case_id": case_id,
            "extraction_status": "ok" if targets else "partial",
            "extraction_source": "docx_via_input_json",
            "document_meta": {
                "input_json": str(input_path),
                "material_path": str(mat_path),
                "expected_sha256": expected_sha,
                "actual_sha256": actual_sha,
                "sha256_verified": sha_ok,
                "global_instructions": common_notes + doc_instr,
            },
            "targets": targets,
            "readonly_context": readonly_ctx,
            "warnings": warnings,
        }

    # Case B: Self-contained structured JSON case (e.g., examples/sample_case_*.json)
    case_id = str(data.get("case_id") or input_path.stem)
    raw_targets = data.get("targets")
    if not isinstance(raw_targets, list):
        raise ValueError("Structured case JSON must contain either 'material' or a 'targets' list")
    targets: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_targets, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Target entry #{idx} must be a JSON object")
        tid = str(item.get("target_id") or f"E{idx:02d}")
        text = str(item.get("original_text") or "")
        hl = item.get("highlights") or []
        if isinstance(hl, list) and hl and isinstance(hl[0], str):
            hl = [{"color": "yellow", "text": s} for s in hl]
        cm = item.get("comments") or []
        if isinstance(cm, list) and cm and isinstance(cm[0], str):
            cm = [{"comment_id": f"c{i}", "author": "editor", "date": "", "comment_text": s, "anchored_text": ""} for i, s in enumerate(cm, 1)]
        targets.append(
            {
                "target_id": tid,
                "original_text": text,
                "location": str(item.get("location") or f"json.targets[{idx}]"),
                "highlights": hl,
                "comments": cm,
                "edit_instruction": str(item.get("edit_instruction") or ""),
                "lock_notes": str(item.get("lock_notes") or ""),
            }
        )

    readonly_ctx: list[dict[str, Any]] = []
    for idx, ctx in enumerate(data.get("readonly_context") or [], start=1):
        ctx_text = ctx if isinstance(ctx, str) else str(ctx.get("text") or "")
        loc = f"readonly[{idx}]" if isinstance(ctx, str) else str(ctx.get("location") or f"readonly[{idx}]")
        readonly_ctx.append({"location": loc, "text": ctx_text, "sha256": sha256_text(ctx_text)})

    return {
        "case_id": case_id,
        "extraction_status": "ok" if targets else "empty_targets",
        "extraction_source": "structured_json",
        "document_meta": {
            "input_json": str(input_path),
            "genre": data.get("genre", "general_academic"),
            "language": data.get("language", "auto"),
            "actual_sha256": sha256_file(input_path),
            "sha256_verified": True,
            "global_instructions": list(data.get("global_instructions") or []),
        },
        "targets": targets,
        "readonly_context": readonly_ctx,
        "warnings": [] if targets else ["Structured JSON contains zero targets."],
    }


def extract_input(input_path: Path, case_id: str | None = None) -> dict[str, Any]:
    """Dispatch extraction by file extension (.json or .docx)."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")
    suffix = input_path.suffix.lower()
    if suffix == ".json":
        res = extract_from_json_case(input_path)
        if case_id:
            res["case_id"] = case_id
        return res
    if suffix == ".docx":
        blocks, tables, comments_map = parse_docx_blocks(input_path)
        targets, readonly_ctx, doc_instr = _collect_targets_from_docx(blocks, tables, comments_map)
        return {
            "case_id": case_id or input_path.stem,
            "extraction_status": "ok" if targets else "partial",
            "extraction_source": "direct_docx",
            "document_meta": {
                "material_path": str(input_path),
                "actual_sha256": sha256_file(input_path),
                "sha256_verified": True,
                "global_instructions": doc_instr,
            },
            "targets": targets,
            "readonly_context": readonly_ctx,
            "warnings": [] if targets else ["No numbered targets (E01..En) detected inside Word document."],
        }
    raise ValueError(f"Unsupported input format '{suffix}'. Expected .json or .docx")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract target passages, highlights, and comments from .docx or input.json.")
    parser.add_argument("--input", required=True, help="Path to input.json, structured case JSON, or .docx file.")
    parser.add_argument("--case-id", default=None, help="Optional override for case_id.")
    parser.add_argument("--out", default=None, help="Output JSON path (prints to stdout if omitted).")
    args = parser.parse_args(argv)

    try:
        extracted = extract_input(Path(args.input), case_id=args.case_id)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.out:
        write_json_utf8(Path(args.out), extracted)
    else:
        import json
        print(json.dumps(extracted, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
