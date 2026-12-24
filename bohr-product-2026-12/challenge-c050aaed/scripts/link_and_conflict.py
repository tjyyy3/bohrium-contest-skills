#!/usr/bin/env python3
"""Explainable cross-note linking (with over-linking suppression),
cross-version annotation reconciliation, conflict tracking, and recovery planning.
"""

from __future__ import annotations

from difflib import SequenceMatcher
import math
from pathlib import Path
import re
from typing import Any


POSITIVE_CUES = (
    "improves",
    "outperforms",
    "increases",
    "higher",
    "supports",
    "validates",
    "consistent",
    "有效",
    "提升",
    "优于",
    "支持",
    "上升",
)
NEGATIVE_CUES = (
    "fails",
    "degrades",
    "decreases",
    "lower",
    "contradicts",
    "cannot",
    "limitation",
    "inconsistent",
    "does not",
    "失效",
    "下降",
    "低于",
    "矛盾",
    "不成立",
    "局限",
)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def reconcile_cross_version_annotations(
    annotations: list[dict[str, Any]],
    version_relations: list[dict[str, Any]],
    doc_texts: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Check whether annotations on older document versions remain valid in the canonical latest version."""
    reconciliations: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    norm_texts = {did: _normalize_ws(txt) for did, txt in doc_texts.items()}
    ann_by_doc: dict[str, list[dict[str, Any]]] = {}
    for ann in annotations:
        ann_by_doc.setdefault(ann["doc_id"], []).append(ann)

    for vgrp in version_relations:
        canon_id = vgrp["canonical_doc_id"]
        canon_text = norm_texts.get(canon_id, "")
        if not canon_text:
            continue
        canon_sentences = [s.strip() for s in re.split(r"[.!?。！？\n]+", canon_text) if len(s.strip()) >= 8]

        for ventry in vgrp["versions"]:
            did = ventry["doc_id"]
            if did == canon_id or ventry.get("is_exact_duplicate"):
                continue
            for ann in ann_by_doc.get(did, []):
                quote = _normalize_ws(ann.get("verbatim_quote", ""))
                if not quote:
                    continue
                if quote in canon_text:
                    reconciliations.append(
                        {
                            "annotation_id": ann["annotation_id"],
                            "source_doc_id": did,
                            "canonical_doc_id": canon_id,
                            "status": "preserved_exact",
                            "similarity": 1.0,
                        }
                    )
                    ann["anchor_status"] = "verified_normalized"
                else:
                    best_sim = 0.0
                    best_match = ""
                    for sent in canon_sentences:
                        sim = SequenceMatcher(None, quote, sent).ratio()
                        if sim > best_sim:
                            best_sim = sim
                            best_match = sent
                    if best_sim >= 0.72:
                        status = "modified_in_newer_version"
                        ann["anchor_status"] = "shifted_or_fuzzy"
                    else:
                        status = "dropped_or_diverged_in_newer_version"
                        ann["anchor_status"] = "legacy_version_needs_reanchor"

                    reconciliations.append(
                        {
                            "annotation_id": ann["annotation_id"],
                            "source_doc_id": did,
                            "canonical_doc_id": canon_id,
                            "status": status,
                            "similarity": round(best_sim, 4),
                            "closest_canonical_excerpt": best_match[:160],
                        }
                    )
                    conflicts.append(
                        {
                            "conflict_id": f"CONF-VER-{len(conflicts)+1:03d}",
                            "conflict_type": "version_drift_conflict",
                            "target": f"{ann['annotation_id']} ({ann['rel_path']} -> {vgrp['canonical_rel_path']})",
                            "details": (
                                f"Legacy annotation quote ({status}, similarity={best_sim:.3f}): "
                                f"'{ann['verbatim_quote'][:100]}'"
                            ),
                            "sources": [ann["rel_path"], vgrp["canonical_rel_path"]],
                        }
                    )

    return reconciliations, conflicts


def _polarity(text: str) -> int:
    low = text.lower()
    pos = sum(1 for c in POSITIVE_CUES if c in low)
    neg = sum(1 for c in NEGATIVE_CUES if c in low)
    if pos > 0 and neg == 0:
        return 1
    if neg > 0 and pos == 0:
        return -1
    return 0


def build_cross_links(
    cards: list[dict[str, Any]],
    inventory: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Create explainable cross-note links with strict over-linking suppression.
    Returns (cross_links, suppressed_candidates, claim_conflicts).
    """
    n_cards = len(cards)
    if n_cards < 2:
        return [], [], []

    doc_lookup = {d["doc_id"]: d for d in inventory}
    # Compute document frequency of entities across cards
    entity_df: dict[str, int] = {}
    card_entities_low: list[dict[str, str]] = []
    for c in cards:
        emap: dict[str, str] = {}
        for ent in c.get("entities", []):
            low = ent.lower()
            emap.setdefault(low, ent)
        card_entities_low.append(emap)
        for low in emap:
            entity_df[low] = entity_df.get(low, 0) + 1

    # Generic terms appearing in > 60% of cards (when >= 4 cards exist) are suppressed as sole evidence
    generic_cut = max(3, math.ceil(0.6 * n_cards)) if n_cards >= 4 else n_cards + 1
    specific_sets: list[set[str]] = []
    for emap in card_entities_low:
        specific_sets.append({low for low in emap if entity_df.get(low, 0) <= generic_cut})

    links: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []
    claim_conflicts: list[dict[str, Any]] = []

    for i in range(n_cards):
        c1 = cards[i]
        d1 = doc_lookup.get(c1["doc_id"], {})
        d1_tokens = {
            c1["doc_id"].lower(),
            Path(c1["rel_path"]).name.lower(),
            str(d1.get("header_metadata", {}).get("doi", "")).lower(),
            str(d1.get("header_metadata", {}).get("arxiv_id", "")).lower(),
        } - {""}

        for j in range(i + 1, n_cards):
            c2 = cards[j]
            if c1["doc_id"] == c2["doc_id"]:
                continue

            d2 = doc_lookup.get(c2["doc_id"], {})
            d2_tokens = {
                c2["doc_id"].lower(),
                Path(c2["rel_path"]).name.lower(),
                str(d2.get("header_metadata", {}).get("doi", "")).lower(),
                str(d2.get("header_metadata", {}).get("arxiv_id", "")).lower(),
            } - {""}

            t1 = c1["structured_summary"].lower()
            t2 = c2["structured_summary"].lower()

            # 1. Cross-version lineage
            if c1["canonical_doc_id"] == c2["canonical_doc_id"]:
                shared_all = sorted(set(card_entities_low[i]) & set(card_entities_low[j]))
                links.append(
                    {
                        "link_id": f"LNK-{len(links)+1:04d}",
                        "source_card_id": c1["card_id"],
                        "target_card_id": c2["card_id"],
                        "link_type": "same_work_cross_version",
                        "link_basis": f"shared_canonical_doc:{c1['canonical_doc_id']}",
                        "shared_evidence_terms": shared_all[:8],
                        "confidence": 0.95,
                        "explanation": (
                            f"Cards originate from versions of the same work ({c1['version_label']} vs {c2['version_label']})."
                        ),
                    }
                )
                continue

            # 2. Explicit reference
            explicit_hits = [tok for tok in d2_tokens if tok in t1] + [tok for tok in d1_tokens if tok in t2]
            if explicit_hits:
                links.append(
                    {
                        "link_id": f"LNK-{len(links)+1:04d}",
                        "source_card_id": c1["card_id"],
                        "target_card_id": c2["card_id"],
                        "link_type": "explicit_reference",
                        "link_basis": "explicit_doc_or_identifier_reference",
                        "shared_evidence_terms": sorted(set(explicit_hits)),
                        "confidence": 0.92,
                        "explanation": f"Explicit cross-reference via identifier(s): {', '.join(sorted(set(explicit_hits)))}.",
                    }
                )
                continue

            # 3. Specific entity overlap with over-linking guard
            shared_spec = sorted(specific_sets[i] & specific_sets[j])
            shared_raw = sorted(set(card_entities_low[i]) & set(card_entities_low[j]))

            if not shared_spec:
                if len(shared_raw) == 1:
                    suppressed.append(
                        {
                            "source_card_id": c1["card_id"],
                            "target_card_id": c2["card_id"],
                            "rejected_terms": shared_raw,
                            "reason": "overlink_guard_single_generic_or_high_df_term",
                        }
                    )
                continue

            # Check polarity tension
            p1 = _polarity(c1["structured_summary"])
            p2 = _polarity(c2["structured_summary"])
            is_tension = (
                (p1 != 0 and p2 != 0 and p1 != p2)
                or (c1["card_type"] == "claim" and c2["card_type"] == "limitation")
                or (c2["card_type"] == "claim" and c1["card_type"] == "limitation")
            )

            # Require >= 2 specific shared terms, OR 1 rare entity (df==2) + tension/method overlap
            rare_hits = [t for t in shared_spec if entity_df.get(t, 99) == 2]
            if len(shared_spec) >= 2 or (len(rare_hits) >= 1 and is_tension):
                ltype = "potential_conflict" if is_tension else "shared_method_or_entity"
                conf = round(min(0.9, 0.55 + 0.1 * len(shared_spec)), 3)
                display_terms = [card_entities_low[i][t] for t in shared_spec[:8]]
                links.append(
                    {
                        "link_id": f"LNK-{len(links)+1:04d}",
                        "source_card_id": c1["card_id"],
                        "target_card_id": c2["card_id"],
                        "link_type": ltype,
                        "link_basis": "multi_entity_evidence_overlap" if len(shared_spec) >= 2 else "rare_entity_polarity_tension",
                        "shared_evidence_terms": display_terms,
                        "confidence": conf,
                        "explanation": (
                            f"Shared specific concepts ({', '.join(display_terms)})"
                            + (" with opposing claim/limitation cues." if is_tension else ".")
                        ),
                    }
                )
                if is_tension:
                    claim_conflicts.append(
                        {
                            "conflict_id": f"CONF-CLM-{len(claim_conflicts)+1:03d}",
                            "conflict_type": "claim_conflict",
                            "target": f"{c1['card_id']} <-> {c2['card_id']}",
                            "details": (
                                f"Opposing evidence/limitation tension on {', '.join(display_terms)}: "
                                f"{c1['rel_path']} vs {c2['rel_path']}"
                            ),
                            "sources": [c1["rel_path"], c2["rel_path"]],
                        }
                    )
            elif len(shared_spec) == 1:
                suppressed.append(
                    {
                        "source_card_id": c1["card_id"],
                        "target_card_id": c2["card_id"],
                        "rejected_terms": [card_entities_low[i][shared_spec[0]]],
                        "reason": "overlink_guard_single_term_insufficient_without_tension",
                    }
                )

    return links, suppressed, claim_conflicts


def build_recovery_actions(
    inventory: list[dict[str, Any]],
    unread_boundaries: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Produce honest, actionable recovery items for unreadable, unanchored, or conflicting records."""
    actions: list[dict[str, Any]] = []

    for doc in inventory:
        fs = doc.get("format_status", "ok")
        if fs != "ok":
            rec_map = {
                "permission_denied": "Request read permissions or owner export and rerun pipeline.",
                "encrypted_pdf": "Provide decryption password or decrypted PDF copy.",
                "corrupt_or_non_pdf": "Re-download or repair source PDF; verify %PDF- header.",
                "corrupt_docx": "Repair or re-save DOCX archive.",
                "empty_file": "Replace 0-byte file with valid source document.",
                "malformed_json": "Fix JSON syntax error and re-ingest.",
                "malformed_jsonl": "Fix malformed JSONL line(s) and re-ingest.",
                "skipped_symlink": "Replace symlink with regular readable file inside workspace.",
            }
            actions.append(
                {
                    "action_id": f"REC-{len(actions)+1:03d}",
                    "target": doc["rel_path"],
                    "issue_type": fs,
                    "severity": "high",
                    "current_disposition": "skipped_unreadable",
                    "recommended_recovery": rec_map.get(fs, "Inspect file integrity and format."),
                    "recoverable_automatically": False,
                }
            )

    for b in unread_boundaries:
        if b.get("unparsed_or_unread_units") and b.get("unparsed_or_unread_units") != ["ALL"]:
            actions.append(
                {
                    "action_id": f"REC-{len(actions)+1:03d}",
                    "target": f"{b['rel_path']} units={b['unparsed_or_unread_units']}",
                    "issue_type": b.get("boundary_reason", "partial_read"),
                    "severity": "medium",
                    "current_disposition": "partial_extraction_boundary_logged",
                    "recommended_recovery": "Run OCR with layout preservation on unread pages and re-anchor annotations.",
                    "recoverable_automatically": False,
                }
            )

    low_ocr = [a for a in annotations if a.get("anchor_status") in ("ocr_low_confidence", "unanchored_no_text_layer")]
    if low_ocr:
        actions.append(
            {
                "action_id": f"REC-{len(actions)+1:03d}",
                "target": f"{len(low_ocr)} annotation(s): {[a['annotation_id'] for a in low_ocr[:10]]}",
                "issue_type": "unanchored_or_low_confidence_annotations",
                "severity": "medium",
                "current_disposition": "retained_with_needs_verification_flag",
                "recommended_recovery": "Inspect source page/coordinates manually or re-run high-DPI OCR.",
                "recoverable_automatically": False,
            }
        )

    for conf in conflicts:
        actions.append(
            {
                "action_id": f"REC-{len(actions)+1:03d}",
                "target": conf["target"],
                "issue_type": conf["conflict_type"],
                "severity": "medium",
                "current_disposition": "conflict_preserved_not_overwritten",
                "recommended_recovery": "Review conflicting sources and update administrative manifest/notes.",
                "recoverable_automatically": False,
            }
        )

    return actions
