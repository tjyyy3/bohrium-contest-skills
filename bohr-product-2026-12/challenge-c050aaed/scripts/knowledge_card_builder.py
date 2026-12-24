#!/usr/bin/env python3
"""Knowledge card synthesis with controlled claim/evidence/limitation tagging,
strict quote-to-card provenance anchors, and honest unread-boundary propagation.
"""

from __future__ import annotations

import re
from typing import Any


CONTROLLED_TAGS = (
    "claim",
    "evidence",
    "method",
    "conclusion",
    "reusable_point",
    "limitation",
    "open_question",
)

TAG_CUE_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "limitation",
        (
            "limitation",
            "drawback",
            "caveat",
            "fails",
            "failure",
            "cannot",
            "underperform",
            "bias",
            "artifact",
            "局限",
            "不足",
            "缺陷",
            "失效",
            "偏差",
            "限制",
        ),
    ),
    (
        "open_question",
        (
            "open question",
            "unclear",
            "to verify",
            "verify",
            "question",
            "todo",
            "why ",
            "whether ",
            "疑点",
            "待验证",
            "未明",
            "疑问",
            "需核实",
            "?",
            "？",
        ),
    ),
    (
        "method",
        (
            "method",
            "algorithm",
            "pipeline",
            "protocol",
            "procedure",
            "workflow",
            "architecture",
            "equation",
            "formula",
            "方法",
            "流程",
            "算法",
            "步骤",
            "公式",
        ),
    ),
    (
        "evidence",
        (
            "evidence",
            "measured",
            "observed",
            "dataset",
            "benchmark",
            "table ",
            "figure ",
            "accuracy",
            "rmse",
            "p <",
            "p=",
            "ci ",
            "%",
            "实验",
            "数据",
            "指标",
            "表",
            "图",
            "实测",
        ),
    ),
    (
        "conclusion",
        (
            "conclusion",
            "conclude",
            "in summary",
            "therefore",
            "demonstrates that",
            "shows that",
            "结论",
            "综上",
            "表明",
            "证明",
        ),
    ),
    (
        "reusable_point",
        (
            "reusable",
            "takeaway",
            "template",
            "rule of thumb",
            "best practice",
            "可复用",
            "经验",
            "要点",
            "借鉴",
        ),
    ),
]

STOP_ENTITIES = {
    "the",
    "this",
    "that",
    "with",
    "from",
    "into",
    "using",
    "based",
    "study",
    "paper",
    "work",
    "result",
    "results",
    "method",
    "methods",
    "model",
    "models",
    "data",
    "analysis",
    "approach",
    "section",
    "page",
    "note",
    "notes",
    "figure",
    "table",
    "et",
    "al",
    "our",
    "their",
    "however",
    "therefore",
    "because",
    "where",
    "which",
    "when",
    "than",
    "also",
    "more",
    "less",
    "very",
    "such",
    "研究",
    "论文",
    "方法",
    "结果",
    "模型",
    "数据",
    "分析",
    "实验",
    "批注",
    "笔记",
    "问题",
    "结论",
}


def extract_entities(text: str) -> list[str]:
    """Deterministically extract specific technical terms, acronyms, IDs, and Chinese keyphrases."""
    entities: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        clean = tok.strip(".,;:()[]{}\"'` ")
        low = clean.lower()
        if len(clean) < 2 or low in STOP_ENTITIES:
            return
        if low.isdigit():
            return
        if low not in seen:
            seen.add(low)
            entities.append(clean)

    # DOIs / arXiv IDs
    for m in re.finditer(r"\b10\.\d{4,9}/[^\s\],;>]+|\b\d{4}\.\d{4,5}(?:v\d+)?\b", text):
        _add(m.group(0))
    # Hyphenated or CamelCase / Acronym tokens
    for m in re.finditer(r"\b[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+\b|\b[A-Z][A-Z0-9_]{1,12}\b", text):
        _add(m.group(0))
    # Technical English words (>= 4 chars)
    for m in re.finditer(r"\b[A-Za-z][A-Za-z0-9_]{3,}\b", text):
        _add(m.group(0))
    # Chinese keyphrases (2-8 chars)
    for m in re.finditer(r"[\u4e00-\u9fff]{2,8}", text):
        _add(m.group(0))

    return entities[:24]


def classify_annotation_tags(ann: dict[str, Any]) -> tuple[str, list[str], str]:
    """Return (primary_tag, secondary_tags, tagging_basis) from controlled vocabulary."""
    explicit = [t for t in ann.get("tags", []) if t in CONTROLLED_TAGS]
    if explicit:
        return explicit[0], explicit[1:], f"explicit_tag:{explicit[0]}"

    color_meaning = str(ann.get("color_meaning", "")).lower()
    if color_meaning and color_meaning != "unspecified_convention":
        for tag in CONTROLLED_TAGS:
            if tag.replace("_", " ") in color_meaning or tag in color_meaning:
                return tag, [], f"declared_color_legend:{ann.get('color')}->{tag}"
        for tag, cues in TAG_CUE_RULES:
            if any(c in color_meaning for c in cues):
                return tag, [], f"declared_color_legend:{ann.get('color')}->{tag}"

    combined = f"{ann.get('note_text', '')} {ann.get('verbatim_quote', '')}".lower()
    matched: list[str] = []
    for tag, cues in TAG_CUE_RULES:
        if any(c in combined for c in cues):
            matched.append(tag)
    if matched:
        return matched[0], matched[1:], f"lexical_cue:{matched[0]}"

    return "claim", [], "default_quote_classification"


def _make_title(ann: dict[str, Any], primary_tag: str) -> str:
    sec = ann.get("section_path") or "Document"
    basis_text = ann.get("note_text") or ann.get("verbatim_quote") or "Unanchored annotation"
    snippet = re.sub(r"\s+", " ", basis_text).strip()
    if len(snippet) > 64:
        snippet = snippet[:61].rstrip() + "..."
    return f"[{primary_tag}] {sec}: {snippet}"


def _build_anchor(ann: dict[str, Any]) -> dict[str, Any]:
    return {
        "annotation_id": ann["annotation_id"],
        "doc_id": ann["doc_id"],
        "file_sha256": ann["file_sha256"],
        "version_label": ann.get("version_label", "unspecified"),
        "page": ann.get("page", 0),
        "line_start": ann.get("line_start", 0),
        "line_end": ann.get("line_end", 0),
        "bbox": ann.get("bbox", []),
        "section_path": ann.get("section_path", ""),
        "verbatim_quote": ann.get("verbatim_quote", ""),
        "anchor_status": ann.get("anchor_status", "unanchored"),
    }


def build_knowledge_cards(
    annotations: list[dict[str, Any]],
    unread_boundaries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build provenance-anchored knowledge cards, deduplicating exact byte-identical copies
    while retaining every source anchor.
    """
    boundary_by_doc = {b["doc_id"]: b for b in unread_boundaries}
    cards: list[dict[str, Any]] = []
    dedup_index: dict[tuple[str, str, str, str], int] = {}

    for ann in annotations:
        primary_tag, secondary_tags, tagging_basis = classify_annotation_tags(ann)
        anchor = _build_anchor(ann)

        # Deduplicate exact byte-identical source annotations by (sha256, quote, note, primary_tag)
        dedup_key = (
            ann.get("file_sha256", ""),
            ann.get("verbatim_quote", "").strip(),
            ann.get("note_text", "").strip(),
            primary_tag,
        )
        if ann.get("is_exact_duplicate_source") and dedup_key in dedup_index:
            existing_card = cards[dedup_index[dedup_key]]
            existing_card["provenance_anchors"].append(anchor)
            continue

        astatus = ann.get("anchor_status", "unanchored")
        if astatus in ("verified_exact", "verified_normalized"):
            vstatus = "anchored_verified"
        elif astatus == "legacy_version_needs_reanchor":
            vstatus = "anchored_legacy_version"
        elif astatus in ("ocr_low_confidence", "shifted_or_fuzzy"):
            vstatus = "needs_ocr_or_human_review"
        else:
            vstatus = "unanchored"

        quote = ann.get("verbatim_quote", "").strip()
        note = ann.get("note_text", "").strip()
        if note and quote and note != quote:
            summary = f"{note} (Source quote: \"{quote}\")"
        elif note:
            summary = note
        elif quote:
            summary = f"Source excerpt: \"{quote}\""
        else:
            summary = "Annotation marker without extractable text."

        if vstatus in ("needs_ocr_or_human_review", "unanchored"):
            summary = f"[NEEDS_VERIFICATION:{astatus}] {summary}"

        doc_boundary = boundary_by_doc.get(ann["doc_id"], {})
        unread_units = doc_boundary.get("unparsed_or_unread_units", [])
        if unread_units:
            bnote = (
                f"Source document has unread/unparsed units {unread_units} "
                f"({doc_boundary.get('boundary_reason', 'partial_read')})."
            )
        else:
            bnote = "Full source text read without unread sections."

        entities = extract_entities(f"{ann.get('section_path', '')} {note} {quote}")

        card = {
            "card_id": f"KC-{len(cards) + 1:04d}",
            "title": _make_title(ann, primary_tag),
            "doc_id": ann["doc_id"],
            "canonical_doc_id": ann.get("canonical_doc_id", ann["doc_id"]),
            "version_label": ann.get("version_label", "unspecified"),
            "rel_path": ann["rel_path"],
            "file_sha256": ann["file_sha256"],
            "card_type": primary_tag,
            "secondary_tags": secondary_tags,
            "tagging_basis": tagging_basis,
            "structured_summary": summary,
            "provenance_anchors": [anchor],
            "entities": entities,
            "verification_status": vstatus,
            "unread_boundary_note": bnote,
            "created_at": ann.get("created_at", "unspecified"),
            "color": ann.get("color", "unspecified"),
            "annotation_type": ann.get("annotation_type", "unclassified_annotation"),
        }
        dedup_index[dedup_key] = len(cards)
        cards.append(card)

    return cards
