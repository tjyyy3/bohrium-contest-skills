#!/usr/bin/env python3
"""Step 1 CLI: Extract case metadata, .docx anchors, candidate groups, and context packet.

Usage:
  python3 -B /skills/weekly-skill/scripts/extract_case.py --input /input/case.json --work-dir /app/work
"""

from __future__ import annotations

import argparse
import json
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

from docx_parser import (  # noqa: E402
    extract_docx_document,
    extract_plain_text_document,
    find_enclosing_sentence,
    normalize_for_match,
    normalize_ws,
)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def natural_candidate_sort_key(cid: str) -> tuple[str, int, str]:
    m = re.match(r"^([A-Za-z]+\d*)-(\d+)$", cid.strip())
    if m:
        return (m.group(1), int(m.group(2)), cid)
    nums = re.findall(r"\d+", cid)
    return (re.sub(r"\d+", "", cid), int(nums[-1]) if nums else 10**9, cid)


def resolve_relative_file(
    raw_path: str | None,
    filename: str | None,
    base_dir: Path,
    case_id: str | None = None,
    allow_docx_fallback: bool = False,
) -> Path | None:
    candidates: list[Path] = []
    if raw_path:
        p = Path(raw_path)
        if p.is_absolute():
            candidates.append(p)
        else:
            candidates.append((base_dir / p).resolve())
            candidates.append((base_dir / p.name).resolve())
            candidates.append((Path("/input") / p).resolve())
            candidates.append((Path("/input") / p.name).resolve())
    if filename:
        candidates.append((base_dir / filename).resolve())
        candidates.append((base_dir / "materials" / filename).resolve())
        candidates.append((base_dir / "common" / filename).resolve())
        candidates.append((base_dir.parent / "common" / filename).resolve())
        candidates.append((Path("/input") / filename).resolve())
        candidates.append((Path("/input") / "materials" / filename).resolve())
        candidates.append((Path("/input") / "common" / filename).resolve())

    for cand in candidates:
        if cand.exists() and cand.is_file():
            return cand

    # Fallback: search under base_dir for exact filename, or single matching docx when requested
    if base_dir.exists():
        if filename:
            for found in sorted(base_dir.rglob(filename)):
                if found.is_file():
                    return found.resolve()
        if allow_docx_fallback:
            docx_files = sorted(p for p in base_dir.rglob("*.docx") if p.is_file())
            if case_id:
                for f in docx_files:
                    if case_id.lower() in f.name.lower():
                        return f.resolve()
            if len(docx_files) == 1:
                return docx_files[0].resolve()
    return None


def detect_genre(doc: dict[str, Any], case_data: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    explicit = case_data.get("genre") or case_data.get("domain")
    full_text = "\n".join(p["text"] for p in doc.get("paragraphs", []))
    profiles = cfg.get("genre_profiles", {})
    if isinstance(explicit, str) and explicit in profiles:
        prof = profiles[explicit]
        return {"genre_id": explicit, "label": prof["label"], "matched_keywords": [], "profile": prof}

    best_id = "general_scientific"
    best_hits: list[str] = []
    for gid, prof in profiles.items():
        if gid == "general_scientific":
            continue
        hits = [kw for kw in prof.get("keywords", []) if kw in full_text]
        if len(hits) > len(best_hits):
            best_id = gid
            best_hits = hits
    prof = profiles.get(best_id, profiles.get("general_scientific", {}))
    return {
        "genre_id": best_id,
        "label": prof.get("label", "通用科研文本"),
        "matched_keywords": best_hits,
        "profile": prof,
    }


def extract_author_constraints(doc: dict[str, Any], case_data: dict[str, Any]) -> list[dict[str, Any]]:
    constraint_keywords = (
        "作者要求",
        "编辑范围",
        "锁定",
        "不可修改",
        "不得修改",
        "保留要求",
        "术语",
        "研究设计",
        "任务说明",
        "注意事项",
        "评分边界",
        "不改写",
        "不得改写",
        "伦理边界",
    )
    items: list[dict[str, Any]] = []
    seen_texts: set[str] = set()

    for key in ("instruction", "author_scope", "locked_sections", "study_design", "terminology", "case_revision"):
        val = case_data.get(key)
        if val:
            text = json.dumps(val, ensure_ascii=False) if not isinstance(val, str) else val.strip()
            if text and text not in seen_texts:
                seen_texts.add(text)
                items.append({"source": f"case_json.{key}", "text": text})

    for para in doc.get("paragraphs", []):
        txt = para["text"].strip()
        if not txt:
            continue
        if any(kw in txt for kw in constraint_keywords) or any(
            kw in para.get("section_heading", "") for kw in ("作者要求", "编辑范围", "锁定", "说明", "术语", "任务")
        ):
            if txt not in seen_texts and len(txt) <= 1200:
                seen_texts.add(txt)
                items.append(
                    {
                        "source": para["paragraph_id"],
                        "section_heading": para.get("section_heading", ""),
                        "table_ref": para.get("table_ref"),
                        "text": txt,
                    }
                )

    for comment in doc.get("comments", []):
        ctext = comment.get("text", "").strip()
        if ctext and any(kw in ctext for kw in constraint_keywords) and ctext not in seen_texts:
            seen_texts.add(ctext)
            items.append({"source": f"comment:{comment['comment_id']}", "text": ctext})

    return items


def build_candidate_id_regex(case_id: str, cfg: dict[str, Any]) -> re.Pattern[str]:
    base_pat = cfg.get("docx_extraction", {}).get("candidate_id_pattern", r"\b([CP]\d{2}-\d+)\b")
    escaped_case = re.escape(case_id) if case_id else ""
    if escaped_case:
        return re.compile(rf"(?:(?<![A-Za-z0-9])({escaped_case}-\d+)(?![0-9])|{base_pat})")
    return re.compile(base_pat)


def find_candidate_ids_in_text(text: str, cid_re: re.Pattern[str]) -> list[str]:
    found: list[str] = []
    for m in cid_re.finditer(text or ""):
        val = next((g for g in m.groups() if g), None)
        if val and val not in found:
            found.append(val)
    return found


def find_nearest_inline_id(
    text: str, span_start: int, span_end: int, cid_re: re.Pattern[str], radius: int = 20
) -> str | None:
    best_id: str | None = None
    best_dist = 10**9
    win_start = max(0, span_start - radius)
    win_end = min(len(text), span_end + radius)
    for m in cid_re.finditer(text, win_start, win_end):
        val = next((g for g in m.groups() if g), None)
        if not val:
            continue
        ms, me = m.span()
        if me <= span_start:
            dist = span_start - me
        elif ms >= span_end:
            dist = (ms - span_end) + 1  # slight preference for immediately preceding tag
        else:
            dist = 0
        if dist < best_dist:
            best_dist = dist
            best_id = val
    return best_id


def observe_surface_features(
    highlight_text: str,
    sentence_text: str,
    group_info: dict[str, Any] | None,
    cfg: dict[str, Any],
) -> list[dict[str, str]]:
    observations: list[dict[str, str]] = []
    if group_info:
        observations.append(
            {
                "pattern_id": "grouped_inline_ordinals",
                "label": "同段多处序数高亮分组（表层触发）",
                "matched_text": " / ".join(group_info.get("members", [])),
                "advisory_note": group_info.get(
                    "reference_boundary",
                    "段内枚举属于表层触发，不自动等同连续正文段首模板，也不自动构成应修改。",
                ),
            }
        )
    target = f"{highlight_text}\n{sentence_text}"
    for pat in cfg.get("surface_feature_patterns", []):
        m = re.search(pat["regex"], target)
        if m:
            if group_info and pat["id"] == "inline_ordinal_group":
                continue
            observations.append(
                {
                    "pattern_id": pat["id"],
                    "label": pat["label"],
                    "matched_text": m.group(0),
                    "advisory_note": pat["advisory_note"],
                }
            )
    if not observations:
        observations.append(
            {
                "pattern_id": "unclassified_highlight",
                "label": "已定位候选表达（无单一固定正则标签）",
                "matched_text": highlight_text[:80],
                "advisory_note": "请直接以普通语言描述句内表达特征，并严格依据语境功能判别。",
            }
        )
    return observations


def extract_table_candidate_rows(doc: dict[str, Any], cid_re: re.Pattern[str]) -> dict[str, dict[str, Any]]:
    table_map: dict[str, dict[str, Any]] = {}
    for tbl in doc.get("tables", []):
        rows = tbl.get("rows", [])
        headers = rows[0] if rows else []
        for r_idx, row in enumerate(rows, start=1):
            row_joined = " | ".join(c for c in row if c)
            cids = find_candidate_ids_in_text(row_joined, cid_re)
            if len(cids) == 1:
                cid = cids[0]
                row_dict = {
                    "table_id": tbl["table_id"],
                    "row_index": r_idx,
                    "headers": headers,
                    "cells": row,
                }
                table_map[cid] = row_dict
    return table_map


def is_primary_highlight(hl: dict[str, Any], cfg: dict[str, Any]) -> bool:
    yellow_names = {n.lower() for n in cfg.get("docx_extraction", {}).get("yellow_highlight_names", ["yellow"])}
    if hl.get("kind") == "highlight":
        return str(hl.get("color", "")).lower() in yellow_names
    return hl.get("kind") == "shading"


def build_candidates(
    doc: dict[str, Any],
    case_data: dict[str, Any],
    case_id: str,
    cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], list[str]]:
    """Reconcile candidate_groups, yellow highlights, comments, tables, and explicit JSON candidates."""
    cid_re = build_candidate_id_regex(case_id, cfg)
    paragraphs = doc.get("paragraphs", [])
    body_paragraphs = [p for p in paragraphs if p.get("table_ref") is None]
    para_by_id = {p["paragraph_id"]: p for p in paragraphs}
    body_index_by_pid = {p["paragraph_id"]: idx for idx, p in enumerate(body_paragraphs)}
    comments_by_id = {str(c["comment_id"]): c for c in doc.get("comments", [])}
    table_rows_by_cid = extract_table_candidate_rows(doc, cid_re)

    extraction_sources: set[str] = set()
    group_resolutions: list[dict[str, Any]] = []
    uncertainties: list[str] = []
    candidates_by_id: dict[str, dict[str, Any]] = {}

    # Track consumed (paragraph_id, highlight_index) so grouped members are never double-counted
    consumed_highlights: set[tuple[str, int]] = set()
    consumed_comments: set[str] = set()

    def get_neighbor_context(pid: str) -> dict[str, Any]:
        idx = body_index_by_pid.get(pid)
        prev_p = body_paragraphs[idx - 1] if idx is not None and idx > 0 else None
        next_p = body_paragraphs[idx + 1] if idx is not None and idx + 1 < len(body_paragraphs) else None
        return {
            "prev_paragraph": (
                {"paragraph_id": prev_p["paragraph_id"], "text": prev_p["text"]} if prev_p else None
            ),
            "next_paragraph": (
                {"paragraph_id": next_p["paragraph_id"], "text": next_p["text"]} if next_p else None
            ),
        }

    # 1. Resolve candidate_groups first (e.g., C01-8, C03-12)
    for grp in case_data.get("candidate_groups", []) or []:
        gid = str(grp.get("id", "")).strip()
        if not gid:
            continue
        extraction_sources.add("input_json.candidate_groups")
        anchor_str = str(grp.get("paragraph_anchor", "")).strip()
        anchor_norm = normalize_for_match(anchor_str)
        members = [str(m) for m in grp.get("members", [])]
        matched_para = None
        for p in body_paragraphs:
            if anchor_norm and anchor_norm in normalize_for_match(p["text"]):
                matched_para = p
                break
        if matched_para is None:
            for p in paragraphs:
                if anchor_norm and anchor_norm in normalize_for_match(p["text"]):
                    matched_para = p
                    break
        if matched_para is None:
            uncertainties.append(
                f"candidate_groups item {gid} paragraph_anchor '{anchor_str}' was not found in manuscript."
            )
            candidates_by_id[gid] = {
                "candidate_id": gid,
                "source_kind": "candidate_group_unresolved",
                "paragraph_id": None,
                "section_heading": None,
                "highlight_text": " / ".join(members),
                "sentence_text": "",
                "paragraph_text": "",
                "neighbor_context": {"prev_paragraph": None, "next_paragraph": None},
                "attached_comments": [],
                "table_metadata": table_rows_by_cid.get(gid),
                "group_info": grp,
                "surface_observations": observe_surface_features(" / ".join(members), "", grp, cfg),
            }
            group_resolutions.append(
                {"candidate_id": gid, "resolved": False, "paragraph_id": None, "matched_members": []}
            )
            continue

        pid = matched_para["paragraph_id"]
        matched_member_spans: list[dict[str, Any]] = []
        attached_comment_ids: set[str] = set()
        for h_idx, hl in enumerate(matched_para["highlights"]):
            hl_norm = normalize_for_match(hl["text"])
            if any(
                normalize_for_match(m) in hl_norm or hl_norm in normalize_for_match(m)
                for m in members
                if normalize_for_match(m)
            ):
                consumed_highlights.add((pid, h_idx))
                matched_member_spans.append(hl)
                for cid in hl.get("comment_ids", []):
                    attached_comment_ids.add(str(cid))
        for pc in matched_para.get("comments", []):
            if gid in find_candidate_ids_in_text(pc["text"], cid_re):
                attached_comment_ids.add(str(pc["comment_id"]))
        for cid in attached_comment_ids:
            consumed_comments.add(cid)

        attached_comments = [
            {
                "comment_id": cid,
                "author": comments_by_id[cid]["author"],
                "text": comments_by_id[cid]["text"],
            }
            for cid in sorted(attached_comment_ids)
            if cid in comments_by_id
        ]
        highlight_summary = " / ".join(
            [s["text"].strip() for s in matched_member_spans] or members
        )
        candidates_by_id[gid] = {
            "candidate_id": gid,
            "source_kind": "candidate_group",
            "paragraph_id": pid,
            "section_heading": matched_para["section_heading"],
            "highlight_text": highlight_summary,
            "sentence_text": matched_para["text"].strip(),
            "paragraph_text": matched_para["text"].strip(),
            "neighbor_context": get_neighbor_context(pid),
            "attached_comments": attached_comments,
            "table_metadata": table_rows_by_cid.get(gid),
            "group_info": grp,
            "surface_observations": observe_surface_features(
                highlight_summary, matched_para["text"].strip(), grp, cfg
            ),
        }
        group_resolutions.append(
            {
                "candidate_id": gid,
                "resolved": True,
                "paragraph_id": pid,
                "expected_members": members,
                "matched_highlight_count": len(matched_member_spans),
                "reference_boundary": grp.get("reference_boundary", ""),
            }
        )

    # 2. Extract highlighted spans in body paragraphs (prefer yellow highlights if any exist)
    body_highlights: list[tuple[dict[str, Any], int, dict[str, Any]]] = []
    for p in body_paragraphs:
        for h_idx, hl in enumerate(p["highlights"]):
            if (p["paragraph_id"], h_idx) in consumed_highlights:
                continue
            body_highlights.append((p, h_idx, hl))

    has_yellow = any(is_primary_highlight(hl, cfg) for _, _, hl in body_highlights)
    filtered_highlights = [
        item for item in body_highlights if (not has_yellow or is_primary_highlight(item[2], cfg))
    ]
    if filtered_highlights:
        extraction_sources.add("docx.highlights")

    unnumbered_highlights: list[tuple[dict[str, Any], int, dict[str, Any]]] = []
    for p, h_idx, hl in filtered_highlights:
        pid = p["paragraph_id"]
        found_ids: list[str] = []
        attached_cids: list[str] = []

        # (a) Check comments overlapping this highlight
        for comm_id in hl.get("comment_ids", []):
            c_obj = comments_by_id.get(str(comm_id))
            if c_obj:
                attached_cids.append(str(comm_id))
                found_ids.extend(find_candidate_ids_in_text(c_obj["text"], cid_re))

        # (b) Check nearest inline text inside or immediately adjacent to highlight (±20 chars)
        nearest_inline = find_nearest_inline_id(p["text"], hl["start"], hl["end"], cid_re, radius=20)
        if nearest_inline and nearest_inline not in found_ids:
            found_ids.append(nearest_inline)

        # (c) Check paragraph comments whose anchor overlaps text or paragraph has single highlight
        if not found_ids and len(p["highlights"]) == 1:
            for pc in p.get("comments", []):
                c_ids = find_candidate_ids_in_text(pc["text"], cid_re)
                if c_ids:
                    found_ids.extend(c_ids)
                    attached_cids.append(str(pc["comment_id"]))

        # Deduplicate found IDs preserving order
        uniq_ids: list[str] = []
        for x in found_ids:
            if x not in uniq_ids:
                uniq_ids.append(x)

        if not uniq_ids:
            unnumbered_highlights.append((p, h_idx, hl))
            continue

        cid = uniq_ids[0]
        if cid in candidates_by_id and candidates_by_id[cid]["source_kind"] == "candidate_group":
            # Additional highlight belonging to an already-grouped candidate
            continue

        for comm_id in attached_cids:
            consumed_comments.add(comm_id)
        if attached_cids:
            extraction_sources.add("docx.comments")

        attached_comments = [
            {
                "comment_id": comm_id,
                "author": comments_by_id[comm_id]["author"],
                "text": comments_by_id[comm_id]["text"],
            }
            for comm_id in dict.fromkeys(attached_cids)
            if comm_id in comments_by_id
        ]

        if cid in candidates_by_id:
            # Merge multiple non-contiguous highlight fragments sharing the same explicit candidate ID
            existing = candidates_by_id[cid]
            if hl["text"].strip() not in existing["highlight_text"]:
                existing["highlight_text"] = f"{existing['highlight_text']} / {hl['text'].strip()}"
            for ac in attached_comments:
                if ac["comment_id"] not in {x["comment_id"] for x in existing["attached_comments"]}:
                    existing["attached_comments"].append(ac)
        else:
            candidates_by_id[cid] = {
                "candidate_id": cid,
                "source_kind": "highlight_with_explicit_id",
                "paragraph_id": pid,
                "section_heading": p["section_heading"],
                "highlight_text": hl["text"].strip(),
                "sentence_text": hl["sentence"],
                "paragraph_text": p["text"].strip(),
                "neighbor_context": get_neighbor_context(pid),
                "attached_comments": attached_comments,
                "table_metadata": table_rows_by_cid.get(cid),
                "group_info": None,
                "surface_observations": observe_surface_features(
                    hl["text"].strip(), hl["sentence"], None, cfg
                ),
            }

    # 3. Check remaining native comments that declare a candidate ID (even if highlight was absent or non-yellow)
    for c_obj in doc.get("comments", []):
        comm_id = str(c_obj["comment_id"])
        if comm_id in consumed_comments:
            continue
        cids = find_candidate_ids_in_text(c_obj.get("text", ""), cid_re)
        if not cids:
            continue
        extraction_sources.add("docx.comments")
        cid = cids[0]
        if cid in candidates_by_id:
            if comm_id not in {x["comment_id"] for x in candidates_by_id[cid]["attached_comments"]}:
                candidates_by_id[cid]["attached_comments"].append(
                    {"comment_id": comm_id, "author": c_obj["author"], "text": c_obj["text"]}
                )
            continue
        anchors = c_obj.get("anchored_spans", [])
        pid = anchors[0]["paragraph_id"] if anchors else None
        para = para_by_id.get(pid) if pid else None
        anchor_text = anchors[0]["anchor_text"] if anchors else ""
        sentence_text = ""
        if para:
            if anchors and anchors[0]["spans"]:
                s0, e0 = anchors[0]["spans"][0]
                sentence_text = find_enclosing_sentence(para["text"], s0, max(e0, s0 + 1))
            else:
                sentence_text = para["text"].strip()
        candidates_by_id[cid] = {
            "candidate_id": cid,
            "source_kind": "comment_anchored",
            "paragraph_id": pid,
            "section_heading": para["section_heading"] if para else None,
            "highlight_text": anchor_text or sentence_text[:80],
            "sentence_text": sentence_text,
            "paragraph_text": para["text"].strip() if para else "",
            "neighbor_context": get_neighbor_context(pid) if pid else {"prev_paragraph": None, "next_paragraph": None},
            "attached_comments": [{"comment_id": comm_id, "author": c_obj["author"], "text": c_obj["text"]}],
            "table_metadata": table_rows_by_cid.get(cid),
            "group_info": None,
            "surface_observations": observe_surface_features(anchor_text, sentence_text, None, cfg),
        }

    # 4. Reconcile unnumbered highlights against missing table IDs or sequential IDs
    if unnumbered_highlights:
        missing_table_ids = sorted(
            [cid for cid in table_rows_by_cid if cid not in candidates_by_id],
            key=natural_candidate_sort_key,
        )
        used_indices: set[int] = set()
        # Try text-match to table rows first
        for cid in list(missing_table_ids):
            row_norm = normalize_for_match(" ".join(table_rows_by_cid[cid]["cells"]))
            for idx, (p, _h_idx, hl) in enumerate(unnumbered_highlights):
                if idx in used_indices:
                    continue
                if normalize_for_match(hl["text"]) and normalize_for_match(hl["text"]) in row_norm:
                    used_indices.add(idx)
                    extraction_sources.add("docx.tables")
                    pid = p["paragraph_id"]
                    candidates_by_id[cid] = {
                        "candidate_id": cid,
                        "source_kind": "highlight_matched_to_table",
                        "paragraph_id": pid,
                        "section_heading": p["section_heading"],
                        "highlight_text": hl["text"].strip(),
                        "sentence_text": hl["sentence"],
                        "paragraph_text": p["text"].strip(),
                        "neighbor_context": get_neighbor_context(pid),
                        "attached_comments": [],
                        "table_metadata": table_rows_by_cid[cid],
                        "group_info": None,
                        "surface_observations": observe_surface_features(
                            hl["text"].strip(), hl["sentence"], None, cfg
                        ),
                    }
                    missing_table_ids.remove(cid)
                    break

        # Assign remaining unnumbered highlights sequentially skipping already-used numbers
        next_num = 1
        for idx, (p, _h_idx, hl) in enumerate(unnumbered_highlights):
            if idx in used_indices:
                continue
            if missing_table_ids:
                cid = missing_table_ids.pop(0)
                source_kind = "highlight_ordered_to_table"
            else:
                while f"{case_id}-{next_num}" in candidates_by_id:
                    next_num += 1
                cid = f"{case_id}-{next_num}"
                next_num += 1
                source_kind = "sequential_highlight_fallback"
                uncertainties.append(
                    f"Candidate {cid} had no explicit comment/inline/table ID; assigned sequentially from highlight in {p['paragraph_id']}."
                )
            pid = p["paragraph_id"]
            candidates_by_id[cid] = {
                "candidate_id": cid,
                "source_kind": source_kind,
                "paragraph_id": pid,
                "section_heading": p["section_heading"],
                "highlight_text": hl["text"].strip(),
                "sentence_text": hl["sentence"],
                "paragraph_text": p["text"].strip(),
                "neighbor_context": get_neighbor_context(pid),
                "attached_comments": [],
                "table_metadata": table_rows_by_cid.get(cid),
                "group_info": None,
                "surface_observations": observe_surface_features(
                    hl["text"].strip(), hl["sentence"], None, cfg
                ),
            }

    # 5. Any remaining candidate IDs present in tables or explicit case_data["candidates"]
    if table_rows_by_cid:
        extraction_sources.add("docx.tables")
    for cid, row_info in sorted(table_rows_by_cid.items(), key=lambda kv: natural_candidate_sort_key(kv[0])):
        if cid in candidates_by_id:
            continue
        snippet = " | ".join(c for c in row_info["cells"] if c)
        matched_para = None
        for cell in row_info["cells"]:
            c_norm = normalize_for_match(cell)
            if len(c_norm) >= 6 and cid not in cell:
                for p in body_paragraphs:
                    if c_norm in normalize_for_match(p["text"]):
                        matched_para = p
                        break
            if matched_para:
                break
        pid = matched_para["paragraph_id"] if matched_para else None
        candidates_by_id[cid] = {
            "candidate_id": cid,
            "source_kind": "table_list_only",
            "paragraph_id": pid,
            "section_heading": matched_para["section_heading"] if matched_para else None,
            "highlight_text": snippet[:160],
            "sentence_text": matched_para["text"].strip() if matched_para else snippet,
            "paragraph_text": matched_para["text"].strip() if matched_para else "",
            "neighbor_context": get_neighbor_context(pid) if pid else {"prev_paragraph": None, "next_paragraph": None},
            "attached_comments": [],
            "table_metadata": row_info,
            "group_info": None,
            "surface_observations": observe_surface_features(snippet, matched_para["text"] if matched_para else snippet, None, cfg),
        }

    # 6. Support explicit candidates array inside case_data (for JSON-only or hybrid cases)
    for item in case_data.get("candidates", []) or []:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("candidate_id") or item.get("id") or "").strip()
        if not cid:
            continue
        extraction_sources.add("input_json.candidates")
        if cid in candidates_by_id:
            continue
        text_val = str(item.get("text") or item.get("highlight_text") or item.get("expression") or "").strip()
        sent_val = str(item.get("sentence") or item.get("context") or text_val).strip()
        matched_para = None
        if text_val:
            t_norm = normalize_for_match(text_val)
            for p in body_paragraphs:
                if t_norm and t_norm in normalize_for_match(p["text"]):
                    matched_para = p
                    break
        pid = matched_para["paragraph_id"] if matched_para else None
        candidates_by_id[cid] = {
            "candidate_id": cid,
            "source_kind": "input_json_candidate",
            "paragraph_id": pid,
            "section_heading": matched_para["section_heading"] if matched_para else item.get("section"),
            "highlight_text": text_val or sent_val[:80],
            "sentence_text": sent_val,
            "paragraph_text": matched_para["text"].strip() if matched_para else sent_val,
            "neighbor_context": get_neighbor_context(pid) if pid else {"prev_paragraph": None, "next_paragraph": None},
            "attached_comments": [],
            "table_metadata": table_rows_by_cid.get(cid),
            "group_info": None,
            "surface_observations": observe_surface_features(text_val, sent_val, None, cfg),
        }

    ordered = [candidates_by_id[k] for k in sorted(candidates_by_id.keys(), key=natural_candidate_sort_key)]
    return ordered, group_resolutions, sorted(extraction_sources), uncertainties


def render_context_brief(packet: dict[str, Any], max_chars: int) -> str:
    lines: list[str] = []
    lines.append(f"# Case Context Brief: {packet['case_id']}")
    lines.append("")
    lines.append(f"- **Extraction Status**: `{packet['extraction_status']}`")
    lines.append(f"- **Genre Profile**: {packet['genre']['label']} (`{packet['genre']['genre_id']}`)")
    lines.append(f"- **Material**: `{packet['material'].get('filename')}` (SHA-256 verified: `{packet['material'].get('sha256_verified')}`)")
    lines.append(f"- **Total Candidates**: {len(packet['candidates'])} (IDs: {', '.join(c['candidate_id'] for c in packet['candidates'])})")
    if packet.get("uncertainties"):
        lines.append("- **Uncertainties / Alerts**:")
        for u in packet["uncertainties"]:
            lines.append(f"  - {u}")
    lines.append("")

    if packet.get("author_constraints"):
        lines.append("## Author Scope, Locked Requirements & Study Context")
        for item in packet["author_constraints"]:
            lines.append(f"- [{item['source']}] {normalize_ws(item['text'])}")
        lines.append("")

    if packet.get("common_task_text"):
        lines.append("## Common Task Instruction")
        lines.append(packet["common_task_text"].strip())
        lines.append("")

    if packet.get("common_output_text"):
        lines.append("## Common Output Requirements")
        lines.append(packet["common_output_text"].strip())
        lines.append("")

    if packet.get("output_contract"):
        lines.append("## Dynamic Output Contract (from input case.json)")
        lines.append("```json")
        lines.append(json.dumps(packet["output_contract"], ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")

    lines.append("## Candidate Dossiers (Strict Scope — Judge ONLY These IDs)")
    lines.append("> Reminder: Surface pattern observations are strictly advisory and NEVER imply a formal checklist hit or '应修改'.")
    lines.append("")
    for cand in packet["candidates"]:
        lines.append(f"### {cand['candidate_id']} ({cand.get('paragraph_id') or 'unanchored'} | {cand.get('section_heading') or 'N/A'})")
        lines.append(f"- **Highlighted Expression**: `{cand['highlight_text']}`")
        if cand.get("group_info"):
            gi = cand["group_info"]
            lines.append(f"- **Grouped Candidate Scope**: {gi.get('scope')} | Members: {', '.join(gi.get('members', []))}")
            if gi.get("reference_boundary"):
                lines.append(f"- **Reference Boundary**: {gi['reference_boundary']}")
        lines.append(f"- **Sentence**: {cand['sentence_text']}")
        lines.append(f"- **Paragraph ({cand.get('paragraph_id')})**: {cand['paragraph_text']}")
        prev_p = cand.get("neighbor_context", {}).get("prev_paragraph")
        next_p = cand.get("neighbor_context", {}).get("next_paragraph")
        if prev_p:
            lines.append(f"- **Prev ({prev_p['paragraph_id']})**: {prev_p['text']}")
        if next_p:
            lines.append(f"- **Next ({next_p['paragraph_id']})**: {next_p['text']}")
        if cand.get("attached_comments"):
            for ac in cand["attached_comments"]:
                lines.append(f"- **Word Comment #{ac['comment_id']}**: {ac['text']}")
        if cand.get("table_metadata"):
            tm = cand["table_metadata"]
            lines.append(f"- **Table Entry ({tm['table_id']} Row {tm['row_index']})**: {' | '.join(tm['cells'])}")
        obs_str = "; ".join(f"{o['label']} ({o['matched_text']})" for o in cand.get("surface_observations", []))
        lines.append(f"- **Surface Observation (advisory only)**: {obs_str}")
        lines.append("")

    lines.append("## Document Section Outline & Full Indexed Body (For Cross-Section Evidence)")
    doc = packet.get("document") or {}
    body_paras = [p for p in doc.get("paragraphs", []) if p.get("table_ref") is None and p["text"].strip()]
    if doc.get("sections"):
        for sec in doc["sections"]:
            lines.append(f"- {sec['start_paragraph_id']}: {sec['heading']}")
        lines.append("")
    current_len = sum(len(x) + 1 for x in lines)
    for p in body_paras:
        entry = f"- **{p['paragraph_id']}** [{p['section_heading']}]: {p['text'].strip()}"
        if current_len + len(entry) > max_chars:
            lines.append("- *(Truncated in brief due to size cap; inspect `context_packet.json` for full paragraphs.)*")
            break
        lines.append(entry)
        current_len += len(entry) + 1

    if doc.get("tables"):
        lines.append("")
        lines.append("## Document Tables")
        for tbl in doc["tables"]:
            lines.append(f"### {tbl['table_id']} ({tbl['section_heading']})")
            for r_idx, row in enumerate(tbl["rows"], start=1):
                entry = f"- R{r_idx}: {' | '.join(normalize_ws(c) for c in row)}"
                if current_len + len(entry) > max_chars + 4000:
                    lines.append("- *(Remaining table rows truncated in brief; inspect `context_packet.json`.)*")
                    break
                lines.append(entry)
                current_len += len(entry) + 1

    return "\n".join(lines).strip() + "\n"


def build_judgment_template(packet: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_id": packet["case_id"],
        "status": "success" if packet["extraction_status"] == "success" else packet["extraction_status"],
        "status_reason": "",
        "judgments": [
            {
                "candidate_id": cand["candidate_id"],
                "observed_features": "",
                "verdict": "应保留_OR_应修改",
                "contextual_function": "",
                "traceable_evidence": {
                    "anchor": f"{cand.get('paragraph_id') or 'UNANCHORED'} | {cand.get('section_heading') or ''}".strip(" |"),
                    "quote": cand["highlight_text"],
                    "context_basis": "",
                },
                "handling_direction": "",
                "action_boundary": "",
                "must_preserve": "",
                "surface_vs_verdict_note": "",
            }
            for cand in packet["candidates"]
        ],
        "uncertainties": list(packet.get("uncertainties", [])),
    }


def extract_case(
    input_path: Path,
    work_dir: Path,
    config_path: Path = DEFAULT_CONFIG_PATH,
    docx_override: Path | None = None,
) -> dict[str, Any]:
    cfg = load_json(config_path)
    work_dir.mkdir(parents=True, exist_ok=True)
    uncertainties: list[str] = []

    if not input_path.exists():
        packet = {
            "schema_version": "ai-53cb5f80-context-packet/v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "input_case_path": str(input_path),
            "case_id": "UNKNOWN",
            "extraction_status": "failed",
            "extraction_error": f"Input case JSON not found: {input_path}",
            "material": {"sha256_verified": False},
            "genre": {"genre_id": "general_scientific", "label": "通用科研文本", "matched_keywords": []},
            "author_constraints": [],
            "common_task_text": "",
            "common_output_text": "",
            "output_contract": None,
            "candidates": [],
            "candidate_group_resolutions": [],
            "candidate_extraction_sources": [],
            "uncertainties": [f"Input case file missing: {input_path}"],
            "document": None,
        }
        write_json(work_dir / "context_packet.json", packet)
        (work_dir / "context_brief.md").write_text(
            render_context_brief(packet, int(cfg["docx_extraction"]["max_brief_chars"])),
            encoding="utf-8",
        )
        write_json(work_dir / "judgment_template.json", build_judgment_template(packet))
        return packet

    try:
        case_data = load_json(input_path)
        if not isinstance(case_data, dict):
            raise ValueError("Input case JSON root must be a JSON object.")
    except Exception as exc:
        packet = {
            "schema_version": "ai-53cb5f80-context-packet/v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "input_case_path": str(input_path),
            "case_id": "UNKNOWN",
            "extraction_status": "failed",
            "extraction_error": f"Failed to parse input case JSON: {exc}",
            "material": {"sha256_verified": False},
            "genre": {"genre_id": "general_scientific", "label": "通用科研文本", "matched_keywords": []},
            "author_constraints": [],
            "common_task_text": "",
            "common_output_text": "",
            "output_contract": None,
            "candidates": [],
            "candidate_group_resolutions": [],
            "candidate_extraction_sources": [],
            "uncertainties": [f"Malformed input JSON: {exc}"],
            "document": None,
        }
        write_json(work_dir / "context_packet.json", packet)
        (work_dir / "context_brief.md").write_text(
            render_context_brief(packet, int(cfg["docx_extraction"]["max_brief_chars"])),
            encoding="utf-8",
        )
        write_json(work_dir / "judgment_template.json", build_judgment_template(packet))
        return packet

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_path.parent.name or "UNKNOWN").strip()
    base_dir = input_path.parent

    # Extract optional dynamic output_contract
    output_contract = (
        case_data.get("output_contract")
        or case_data.get("output_schema")
        or case_data.get("contract")
        or None
    )

    # Load common_task and common_output if available
    common_task_text = ""
    common_output_text = ""
    common_task_path = resolve_relative_file(case_data.get("common_task"), "task-instruction.txt", base_dir)
    if common_task_path:
        common_task_text = common_task_path.read_text(encoding="utf-8")
    elif case_data.get("common_task"):
        uncertainties.append(f"common_task file not found: {case_data.get('common_task')}")

    common_output_path = resolve_relative_file(case_data.get("common_output"), "output-requirements.md", base_dir)
    if common_output_path:
        common_output_text = common_output_path.read_text(encoding="utf-8")
    elif case_data.get("common_output"):
        uncertainties.append(f"common_output file not found: {case_data.get('common_output')}")

    # Locate primary manuscript material (.docx or fallback text)
    mat_spec = case_data.get("material") if isinstance(case_data.get("material"), dict) else {}
    raw_mat_path = (
        mat_spec.get("path")
        or case_data.get("docx_path")
        or case_data.get("manuscript_path")
        or None
    )
    mat_filename = mat_spec.get("filename") or (Path(raw_mat_path).name if raw_mat_path else None)
    expected_sha256 = mat_spec.get("sha256")

    resolved_mat = docx_override.resolve() if docx_override else resolve_relative_file(
        raw_mat_path, mat_filename, base_dir, case_id=case_id, allow_docx_fallback=True
    )

    doc: dict[str, Any] | None = None
    extraction_status = "success"
    extraction_error = None
    sha256_verified: bool | None = None
    actual_sha256: str | None = None

    if resolved_mat is None or not resolved_mat.exists():
        extraction_status = "failed"
        extraction_error = (
            f"Primary manuscript material not found (expected path={raw_mat_path!r}, filename={mat_filename!r})."
        )
        uncertainties.append(extraction_error)
    else:
        try:
            if resolved_mat.suffix.lower() == ".docx":
                doc = extract_docx_document(resolved_mat, cfg.get("docx_extraction", {}))
            else:
                doc = extract_plain_text_document(resolved_mat)
            actual_sha256 = doc["sha256"]
            if expected_sha256:
                sha256_verified = actual_sha256.lower() == str(expected_sha256).strip().lower()
                if not sha256_verified:
                    uncertainties.append(
                        f"Material SHA-256 mismatch: expected {expected_sha256}, observed {actual_sha256}."
                    )
            else:
                sha256_verified = None
        except Exception as exc:
            extraction_status = "failed"
            extraction_error = f"Failed to parse manuscript {resolved_mat}: {exc}"
            uncertainties.append(extraction_error)

    candidates: list[dict[str, Any]] = []
    group_resolutions: list[dict[str, Any]] = []
    extraction_sources: list[str] = []
    author_constraints: list[dict[str, Any]] = []
    genre_info = {"genre_id": "general_scientific", "label": "通用科研文本", "matched_keywords": []}

    if doc is not None:
        genre_info = detect_genre(doc, case_data, cfg)
        author_constraints = extract_author_constraints(doc, case_data)
        candidates, group_resolutions, extraction_sources, cand_uncertainties = build_candidates(
            doc, case_data, case_id, cfg
        )
        uncertainties.extend(cand_uncertainties)
        if not candidates:
            extraction_status = "unable_to_judge"
            uncertainties.append(
                "No candidates were located from candidate_groups, Word highlights, comments, tables, or input JSON."
            )
        elif any(not g.get("resolved") for g in group_resolutions):
            extraction_status = "partial"

    packet = {
        "schema_version": "ai-53cb5f80-context-packet/v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "config_path": str(config_path),
        "input_case_path": str(input_path),
        "case_id": case_id,
        "difficulty": case_data.get("difficulty"),
        "extraction_status": extraction_status,
        "extraction_error": extraction_error,
        "material": {
            "filename": mat_filename or (resolved_mat.name if resolved_mat else None),
            "expected_path": raw_mat_path,
            "resolved_path": str(resolved_mat) if resolved_mat else None,
            "sha256_expected": expected_sha256,
            "sha256_actual": actual_sha256,
            "sha256_verified": sha256_verified,
            "format": doc["source_format"] if doc else mat_spec.get("format"),
        },
        "common_task_path": str(common_task_path) if common_task_path else None,
        "common_output_path": str(common_output_path) if common_output_path else None,
        "common_task_text": common_task_text,
        "common_output_text": common_output_text,
        "output_contract": output_contract,
        "genre": {
            "genre_id": genre_info["genre_id"],
            "label": genre_info["label"],
            "matched_keywords": genre_info.get("matched_keywords", []),
            "key_focus": genre_info.get("profile", {}).get("key_focus", []),
        },
        "author_constraints": author_constraints,
        "candidates": candidates,
        "candidate_group_resolutions": group_resolutions,
        "candidate_extraction_sources": extraction_sources,
        "uncertainties": uncertainties,
        "document": doc,
    }

    write_json(work_dir / "context_packet.json", packet)
    (work_dir / "context_brief.md").write_text(
        render_context_brief(packet, int(cfg["docx_extraction"]["max_brief_chars"])),
        encoding="utf-8",
    )
    write_json(work_dir / "judgment_template.json", build_judgment_template(packet))
    return packet


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract case context packet from input JSON and .docx manuscript.")
    parser.add_argument("--input", required=True, help="Path to /input/case.json (or case input.json).")
    parser.add_argument("--work-dir", default="/app/work", help="Directory for context_packet.json & context_brief.md.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to judgment_config.json.")
    parser.add_argument("--docx", default=None, help="Optional explicit override path to manuscript .docx/.txt.")
    args = parser.parse_args(argv)

    packet = extract_case(
        input_path=Path(args.input),
        work_dir=Path(args.work_dir),
        config_path=Path(args.config),
        docx_override=Path(args.docx) if args.docx else None,
    )
    summary = {
        "case_id": packet["case_id"],
        "extraction_status": packet["extraction_status"],
        "candidate_count": len(packet["candidates"]),
        "candidate_ids": [c["candidate_id"] for c in packet["candidates"]],
        "sha256_verified": packet["material"].get("sha256_verified"),
        "work_files": [
            str(Path(args.work_dir) / "context_packet.json"),
            str(Path(args.work_dir) / "context_brief.md"),
            str(Path(args.work_dir) / "judgment_template.json"),
        ],
        "uncertainties": packet["uncertainties"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
