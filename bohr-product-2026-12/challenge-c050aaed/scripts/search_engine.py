#!/usr/bin/env python3
"""Offline multi-facet search index builder and query engine with
under-recall and false-recall diagnostics.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from typing import Any


TOKEN_RE = re.compile(r"[A-Za-z0-9_.\-]+|[\u4e00-\u9fff]{1,}")


def _tokenize(text: str) -> list[str]:
    low = text.lower()
    tokens: list[str] = []
    for m in TOKEN_RE.finditer(low):
        tok = m.group(0)
        if re.fullmatch(r"[\u4e00-\u9fff]+", tok) and len(tok) > 1:
            tokens.append(tok)
            for i in range(len(tok) - 1):
                tokens.append(tok[i : i + 2])
        else:
            tokens.append(tok)
    return tokens


def build_search_index(
    cards: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
    inventory: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Build deterministic inverted/faceted search index over knowledge cards."""
    ann_by_id = {a["annotation_id"]: a for a in annotations}
    doc_by_id = {d["doc_id"]: d for d in inventory}

    entries: list[dict[str, Any]] = []
    facet_counts: dict[str, dict[str, int]] = {
        "card_type": {},
        "color": {},
        "annotation_type": {},
        "doc_id": {},
        "verification_status": {},
    }

    for card in cards:
        doc = doc_by_id.get(card["doc_id"], {})
        hdr = doc.get("header_metadata", {})
        decl = doc.get("declared_metadata", {})
        authors = decl.get("authors") or hdr.get("authors") or []
        year = str(decl.get("year") or decl.get("date") or hdr.get("date") or "")

        all_tags = list(dict.fromkeys([card["card_type"]] + card.get("secondary_tags", [])))
        quotes = [a.get("verbatim_quote", "") for a in card.get("provenance_anchors", [])]
        ann_ids = [a["annotation_id"] for a in card.get("provenance_anchors", [])]
        notes = [ann_by_id[aid].get("note_text", "") for aid in ann_ids if aid in ann_by_id]

        searchable_blob = " ".join(
            [
                card["title"],
                card["structured_summary"],
                " ".join(quotes),
                " ".join(notes),
                " ".join(card.get("entities", [])),
                " ".join(all_tags),
                card["rel_path"],
                " ".join(str(x) for x in authors),
            ]
        )

        entry = {
            "card_id": card["card_id"],
            "doc_id": card["doc_id"],
            "canonical_doc_id": card["canonical_doc_id"],
            "rel_path": card["rel_path"],
            "version_label": card["version_label"],
            "title": card["title"],
            "card_type": card["card_type"],
            "tags": all_tags,
            "entities": card.get("entities", []),
            "color": card.get("color", "unspecified"),
            "annotation_type": card.get("annotation_type", "unclassified_annotation"),
            "verification_status": card["verification_status"],
            "authors": authors,
            "created_at": card.get("created_at", "unspecified"),
            "year": year,
            "provenance_anchors": card["provenance_anchors"],
            "structured_summary": card["structured_summary"],
            "tokens": sorted(set(_tokenize(searchable_blob))),
        }
        entries.append(entry)

        for fkey in ("card_type", "color", "annotation_type", "doc_id", "verification_status"):
            fval = str(entry.get(fkey, "unspecified"))
            facet_counts[fkey][fval] = facet_counts[fkey].get(fval, 0) + 1

    return {
        "index_version": "1.0",
        "total_entries": len(entries),
        "aliases": metadata.get("aliases", {}),
        "facet_counts": facet_counts,
        "entries": entries,
    }


def search_index(
    index_data: dict[str, Any],
    *,
    query: str = "",
    tag: str = "",
    entity: str = "",
    source: str = "",
    color: str = "",
    annotation_type: str = "",
    time_from: str = "",
    time_to: str = "",
    top_k: int = 10,
) -> dict[str, Any]:
    """Execute faceted + lexical query with under-recall & false-recall diagnostics."""
    entries = index_data.get("entries", [])
    aliases = index_data.get("aliases", {})
    q_tokens = _tokenize(query) if query.strip() else []
    q_low = query.strip().lower()

    # Check alias expansion hints for query
    expanded_aliases: list[str] = []
    for k, v in aliases.items():
        if k.lower() in q_low or v.lower() in q_low:
            expanded_aliases.extend([k, v])

    filtered = list(entries)
    filter_drop_log: list[str] = []

    if tag:
        before = len(filtered)
        t_low = tag.strip().lower()
        filtered = [e for e in filtered if t_low in [x.lower() for x in e.get("tags", [])]]
        filter_drop_log.append(f"tag={tag}: {before} -> {len(filtered)}")
    if entity:
        before = len(filtered)
        ent_low = entity.strip().lower()
        filtered = [
            e
            for e in filtered
            if any(ent_low in x.lower() for x in e.get("entities", []))
            or ent_low in e.get("structured_summary", "").lower()
        ]
        filter_drop_log.append(f"entity={entity}: {before} -> {len(filtered)}")
    if source:
        before = len(filtered)
        s_low = source.strip().lower()
        filtered = [
            e
            for e in filtered
            if s_low in e.get("doc_id", "").lower()
            or s_low in e.get("canonical_doc_id", "").lower()
            or s_low in e.get("rel_path", "").lower()
        ]
        filter_drop_log.append(f"source={source}: {before} -> {len(filtered)}")
    if color:
        before = len(filtered)
        c_low = color.strip().lower()
        filtered = [e for e in filtered if e.get("color", "").lower() == c_low]
        filter_drop_log.append(f"color={color}: {before} -> {len(filtered)}")
    if annotation_type:
        before = len(filtered)
        a_low = annotation_type.strip().lower()
        filtered = [e for e in filtered if e.get("annotation_type", "").lower() == a_low]
        filter_drop_log.append(f"annotation_type={annotation_type}: {before} -> {len(filtered)}")
    if time_from or time_to:
        before = len(filtered)
        kept = []
        for e in filtered:
            ts = e.get("created_at", "")
            yr = e.get("year", "")
            cand = ts if re.match(r"^\d{4}", ts) else yr
            if not cand:
                continue
            if time_from and cand[: len(time_from)] < time_from:
                continue
            if time_to and cand[: len(time_to)] > time_to:
                continue
            kept.append(e)
        filtered = kept
        filter_drop_log.append(f"time=[{time_from},{time_to}]: {before} -> {len(filtered)}")

    hits: list[dict[str, Any]] = []
    for e in filtered:
        matched_tokens: list[str] = []
        score = 0.0
        if not q_tokens:
            score = 1.0
        else:
            etokens = set(e.get("tokens", []))
            for qt in q_tokens:
                if qt in etokens:
                    matched_tokens.append(qt)
                    score += 1.0
            if q_low and q_low in e.get("structured_summary", "").lower():
                score += 2.0
            if q_low and any(q_low in a.get("verbatim_quote", "").lower() for a in e.get("provenance_anchors", [])):
                score += 2.0
            if score == 0.0:
                continue
            score = round(score / max(1.0, len(set(q_tokens)) * 0.6), 4)

        # Penalize or warn on legacy / unanchored items
        precision_warnings: list[str] = []
        if e["verification_status"] == "anchored_legacy_version":
            precision_warnings.append("legacy_version_hit_verify_against_canonical")
        elif e["verification_status"] in ("needs_ocr_or_human_review", "unanchored"):
            precision_warnings.append(f"low_anchor_confidence:{e['verification_status']}")

        hits.append(
            {
                "card_id": e["card_id"],
                "doc_id": e["doc_id"],
                "canonical_doc_id": e["canonical_doc_id"],
                "rel_path": e["rel_path"],
                "version_label": e["version_label"],
                "card_type": e["card_type"],
                "title": e["title"],
                "structured_summary": e["structured_summary"],
                "provenance_anchors": e["provenance_anchors"],
                "verification_status": e["verification_status"],
                "score": score,
                "matched_tokens": sorted(set(matched_tokens)),
                "precision_warnings": precision_warnings,
            }
        )

    hits.sort(
        key=lambda h: (
            -h["score"],
            0 if h["verification_status"] == "anchored_verified" else 1,
            h["card_id"],
        )
    )
    top_hits = hits[:top_k]

    diagnostics: dict[str, Any] = {
        "total_indexed": len(entries),
        "post_filter_candidates": len(filtered),
        "total_matched": len(hits),
        "filter_drop_log": filter_drop_log,
        "recall_status": "ok" if top_hits else "zero_recall",
        "under_recall_suggestions": [],
        "false_recall_risks": [],
    }
    if not top_hits:
        suggestions = []
        if filter_drop_log:
            suggestions.append("Relax one or more facet filters (see filter_drop_log).")
        if expanded_aliases:
            suggestions.append(f"Try known alias equivalents: {sorted(set(expanded_aliases))}.")
        if q_tokens:
            suggestions.append("Broaden query keywords or check unread_boundaries for unparsed/scanned documents.")
        diagnostics["under_recall_suggestions"] = suggestions
    else:
        for h in top_hits:
            if h["precision_warnings"]:
                diagnostics["false_recall_risks"].append(
                    {"card_id": h["card_id"], "warnings": h["precision_warnings"]}
                )
            elif q_tokens and len(h["matched_tokens"]) == 1 and len(set(q_tokens)) >= 3:
                diagnostics["false_recall_risks"].append(
                    {
                        "card_id": h["card_id"],
                        "warnings": [f"partial_token_match_only:{h['matched_tokens']}"],
                    }
                )

    return {
        "query": query,
        "filters": {
            "tag": tag,
            "entity": entity,
            "source": source,
            "color": color,
            "annotation_type": annotation_type,
            "time_from": time_from,
            "time_to": time_to,
        },
        "hits": top_hits,
        "diagnostics": diagnostics,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Search offline literature annotation knowledge index.")
    parser.add_argument("--index", required=True, help="Path to search_index.json")
    parser.add_argument("--query", default="", help="Free-text query")
    parser.add_argument("--tag", default="", help="Controlled tag filter")
    parser.add_argument("--entity", default="", help="Entity filter")
    parser.add_argument("--source", default="", help="Doc ID or filename filter")
    parser.add_argument("--color", default="", help="Annotation color filter")
    parser.add_argument("--type", dest="annotation_type", default="", help="Annotation type filter")
    parser.add_argument("--time-from", default="", help="Start date/year")
    parser.add_argument("--time-to", default="", help="End date/year")
    parser.add_argument("--top-k", type=int, default=10, help="Max results")
    args = parser.parse_args()

    idx_data = json.loads(Path(args.index).read_text(encoding="utf-8"))
    res = search_index(
        idx_data,
        query=args.query,
        tag=args.tag,
        entity=args.entity,
        source=args.source,
        color=args.color,
        annotation_type=args.annotation_type,
        time_from=args.time_from,
        time_to=args.time_to,
        top_k=args.top_k,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
