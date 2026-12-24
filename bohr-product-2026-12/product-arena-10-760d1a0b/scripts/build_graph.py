#!/usr/bin/env python3
"""Step 3: Build and incrementally update an evidence-grounded Literature Knowledge Graph.

Capabilities:
- Exact verbatim quote grounding against corpus_index.json (rejects/quarantines ungrounded claims)
- Enforces actual locator_type from corpus_index (prevents fabricated PDF page numbers)
- Two-tier entity alignment: canonical_concept vs study_instance (strictly prevents collapsing
  independent papers' physical samples, model instances, datasets, or experimental conditions)
- Explicit tracking of BOTH alignment_decisions.merged AND alignment_decisions.not_merged
- True incremental update (--base-graph): preserves existing node_ids deterministically and
  appends detailed change_records
- Automatic conflict & divergence detection
- Exports knowledge_graph.json, graph.graphml, graph.mmd (Mermaid), and graph_report.md
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    dedupe_preserve_order,
    deterministic_id,
    find_quote_in_text,
    is_generic_guard_term,
    load_ontology,
    normalize_term,
    normalize_whitespace,
    read_json,
    utc_now_iso,
    write_json,
    write_text,
)


def _build_paragraph_lookup(corpus: Dict[str, Any]) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    para_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for p in corpus.get("paragraphs", []):
        para_map[(str(p["source_id"]), str(p["paragraph_id"]))] = p
    src_map = {str(s["source_id"]): s for s in corpus.get("sources", [])}
    return para_map, src_map


def _verify_evidence_item(
    ev: Dict[str, Any],
    para_map: Dict[Tuple[str, str], Dict[str, Any]],
    src_map: Dict[str, Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    sid = str(ev.get("source_id") or "").strip()
    pid = str(ev.get("paragraph_id") or "").strip()
    quote = normalize_whitespace(str(ev.get("quote") or ""))
    if not sid or not pid or not quote:
        return None, f"Incomplete evidence fields (source_id={sid!r}, paragraph_id={pid!r}, quote_len={len(quote)})."
    if sid not in src_map:
        return None, f"Unknown source_id {sid!r} not present in ingested corpus."
    para = para_map.get((sid, pid))
    if not para:
        return None, f"Locator ({sid}, {pid}) does not exist in corpus_index."

    matched, start, end, mode = find_quote_in_text(quote, para.get("text", ""))
    if not matched:
        return None, f"Quote not found verbatim in ({sid}, {pid}): {quote[:100]!r}"

    # Enforce true locator_type from ingested source (never allow fabricated pdf_page)
    requested_loc = str(ev.get("locator_type") or para.get("locator_type") or "section_paragraph")
    src_meta = src_map[sid]
    if requested_loc == "pdf_page" and not src_meta.get("pdf_page_available", False):
        return None, f"Fabricated pdf_page locator rejected for non-PDF source {sid!r}."
    actual_loc = para.get("locator_type") or requested_loc

    verified = {
        "source_id": sid,
        "paragraph_id": pid,
        "section": para.get("section", ""),
        "locator_type": actual_loc,
        "quote": quote,
        "surface_form": normalize_whitespace(str(ev.get("surface_form") or "")),
        "attribution": str(ev.get("attribution") or "author_direct_finding"),
        "char_start": start,
        "char_end": end,
        "match_mode": mode,
        "evidence_verified": True,
    }
    return verified, None


def _evidence_dedupe_key(ev: Dict[str, Any]) -> Tuple[str, str, str]:
    return (ev["source_id"], ev["paragraph_id"], normalize_term(ev["quote"]))


def _merge_evidence_lists(existing: List[Dict[str, Any]], incoming: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = {_evidence_dedupe_key(e) for e in existing}
    out = list(existing)
    for e in incoming:
        k = _evidence_dedupe_key(e)
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


def _detect_conflicting_expansions(node_aliases: List[str], cand_aliases: List[str]) -> bool:
    """Detect homonyms where two candidates share a short uppercase abbreviation but have distinct long names."""
    def split_short_long(names: List[str]) -> Tuple[set, set]:
        shorts, longs = set(), set()
        for n in names:
            clean = normalize_whitespace(n)
            if 2 <= len(clean) <= 10 and clean.isupper() and " " not in clean:
                shorts.add(clean)
            elif len(clean.split()) >= 2:
                longs.add(normalize_term(clean))
        return shorts, longs

    s1, l1 = split_short_long(node_aliases)
    s2, l2 = split_short_long(cand_aliases)
    if (s1 & s2) and l1 and l2 and not (l1 & l2):
        return True
    return False


def build_or_update_graph(
    corpus_index_path: Path,
    extraction_paths: List[Path],
    output_dir: Path,
    base_graph_path: Optional[Path] = None,
    strict_grounding: bool = True,
) -> Dict[str, Any]:
    ontology = load_ontology()
    corpus = read_json(corpus_index_path)
    para_map, src_map = _build_paragraph_lookup(corpus)
    output_dir.mkdir(parents=True, exist_ok=True)

    valid_entity_types = set(ontology["entity_types"].keys())
    valid_relation_types = ontology["relation_types"]
    valid_attributions = set(ontology["attribution_types"])
    valid_strengths = set(ontology["evidence_strength_levels"])

    # Initialize from base graph if incremental update
    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    edges_by_id: Dict[str, Dict[str, Any]] = {}
    merged_records: List[Dict[str, Any]] = []
    not_merged_records: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    unreported: List[Dict[str, Any]] = []
    change_records: List[Dict[str, Any]] = []
    rejected_items: List[Dict[str, Any]] = []

    base_node_ids_initial: List[str] = []
    if base_graph_path and base_graph_path.exists():
        base = read_json(base_graph_path)
        for n in base.get("nodes", []):
            nodes_by_id[n["node_id"]] = json.loads(json.dumps(n))
            base_node_ids_initial.append(n["node_id"])
        for e in base.get("edges", []):
            edges_by_id[e["edge_id"]] = json.loads(json.dumps(e))
        merged_records = list(base.get("alignment_decisions", {}).get("merged", []))
        not_merged_records = list(base.get("alignment_decisions", {}).get("not_merged", []))
        conflicts = list(base.get("conflicts", []))
        unreported = list(base.get("unreported_or_unverifiable", []))
        change_records = list(base.get("change_records", []))
        change_records.append(
            {
                "step": "incremental_base_loaded",
                "timestamp_utc": utc_now_iso(),
                "summary": f"Loaded base graph with {len(nodes_by_id)} preserved node(s) and {len(edges_by_id)} edge(s).",
                "preserved_node_ids": list(base_node_ids_initial),
            }
        )

    # Map local extraction temp_ids -> resolved canonical node_id
    local_id_map: Dict[str, str] = {}
    # Also map existing canonical names & aliases for lookup
    for nid, n in nodes_by_id.items():
        local_id_map[nid] = nid

    # Track explicit do-not-merge pairs
    do_not_merge_pairs: set = set()

    def register_not_merged(rec: Dict[str, Any]) -> None:
        key = (
            rec.get("decision"),
            normalize_term(str(rec.get("term_a", ""))),
            normalize_term(str(rec.get("term_b", ""))),
            tuple(sorted(rec.get("node_ids", []))),
        )
        existing_keys = {
            (
                r.get("decision"),
                normalize_term(str(r.get("term_a", ""))),
                normalize_term(str(r.get("term_b", ""))),
                tuple(sorted(r.get("node_ids", []))),
            )
            for r in not_merged_records
        }
        if key not in existing_keys:
            not_merged_records.append(rec)

    def register_merged(rec: Dict[str, Any]) -> None:
        key = (rec.get("target_node_id"), normalize_term(str(rec.get("merged_surface_or_alias", ""))))
        existing_keys = {
            (r.get("target_node_id"), normalize_term(str(r.get("merged_surface_or_alias", ""))))
            for r in merged_records
        }
        if key not in existing_keys:
            merged_records.append(rec)

    added_nodes_count = 0
    merged_nodes_count = 0
    added_edges_count = 0

    for ext_path in extraction_paths:
        ext = read_json(ext_path)
        ext_label = ext_path.name

        # Collect explicit do-not-merge constraints first
        for dnm in ext.get("not_merged", []) or ext.get("alignment_not_merged", []) or []:
            if isinstance(dnm, dict):
                a = normalize_term(str(dnm.get("term_a") or ""))
                b = normalize_term(str(dnm.get("term_b") or ""))
                if a and b:
                    do_not_merge_pairs.add((a, b))
                    do_not_merge_pairs.add((b, a))
                register_not_merged(
                    {
                        "decision": str(dnm.get("decision") or "not_merged_homonym_conflict"),
                        "term_a": str(dnm.get("term_a") or ""),
                        "term_b": str(dnm.get("term_b") or ""),
                        "node_ids": list(dnm.get("node_ids") or []),
                        "sources": list(dnm.get("sources") or []),
                        "rationale": str(dnm.get("rationale") or "Explicitly separated by extraction protocol."),
                    }
                )

        # 1. Process Entities
        for raw_ent in ext.get("entities", []):
            local_id = str(raw_ent.get("temp_id") or raw_ent.get("node_id") or raw_ent.get("id") or "")
            cname = normalize_whitespace(str(raw_ent.get("canonical_name") or raw_ent.get("name") or ""))
            etype = str(raw_ent.get("entity_type") or "Concept")
            escope = str(raw_ent.get("entity_scope") or "canonical_concept")
            if etype not in valid_entity_types:
                rejected_items.append({"kind": "entity", "item": cname or local_id, "reason": f"Invalid entity_type {etype!r}"})
                continue
            if escope not in {"canonical_concept", "study_instance"}:
                escope = "canonical_concept"

            raw_ev_list = raw_ent.get("evidence") or []
            if isinstance(raw_ev_list, dict):
                raw_ev_list = [raw_ev_list]
            verified_evs: List[Dict[str, Any]] = []
            ev_errors: List[str] = []
            for ev in raw_ev_list:
                vev, err = _verify_evidence_item(ev, para_map, src_map)
                if vev:
                    if vev["attribution"] not in valid_attributions:
                        vev["attribution"] = "author_direct_finding"
                    verified_evs.append(vev)
                elif err:
                    ev_errors.append(err)

            if strict_grounding and not verified_evs:
                rejected_items.append(
                    {
                        "kind": "entity",
                        "file": ext_label,
                        "temp_id": local_id,
                        "canonical_name": cname,
                        "reason": "; ".join(ev_errors) or "No verified evidence.",
                    }
                )
                continue

            ev_sids = dedupe_preserve_order(e["source_id"] for e in verified_evs)
            study_sid = raw_ent.get("study_source_id")
            if escope == "study_instance":
                study_sid = str(study_sid or (ev_sids[0] if ev_sids else ""))
                # Ensure a study_instance node only carries evidence from its own paper!
                verified_evs = [e for e in verified_evs if e["source_id"] == study_sid]
                ev_sids = [study_sid] if study_sid else []
                if not verified_evs:
                    rejected_items.append(
                        {
                            "kind": "entity",
                            "file": ext_label,
                            "temp_id": local_id,
                            "canonical_name": cname,
                            "reason": f"study_instance entity has no verified evidence in study_source_id={study_sid!r}.",
                        }
                    )
                    continue
            else:
                study_sid = None

            aliases = dedupe_preserve_order(
                [cname] + [normalize_whitespace(str(a)) for a in (raw_ent.get("aliases") or []) if str(a).strip()]
            )
            norm_aliases = {normalize_term(a) for a in aliases if normalize_term(a)}
            blocked_targets = {normalize_term(str(x)) for x in (raw_ent.get("do_not_merge_with") or [])}

            # Attempt controlled alignment against existing nodes
            matched_nid: Optional[str] = None
            merge_rule = ""
            for existing_nid, existing_node in nodes_by_id.items():
                if existing_node["entity_type"] != etype:
                    continue

                ex_aliases = existing_node.get("aliases", [existing_node["canonical_name"]])
                ex_norm = {normalize_term(a) for a in ex_aliases if normalize_term(a)}
                overlap = norm_aliases & ex_norm
                if not overlap:
                    continue

                # Rule A: NEVER merge across different papers if either side is a study_instance!
                if escope == "study_instance" or existing_node["entity_scope"] == "study_instance":
                    if (
                        escope == "study_instance"
                        and existing_node["entity_scope"] == "study_instance"
                        and existing_node.get("study_source_id") == study_sid
                    ):
                        matched_nid = existing_nid
                        merge_rule = "merged_same_study_instance"
                        break
                    else:
                        if escope == "study_instance" and existing_node["entity_scope"] == "study_instance":
                            register_not_merged(
                                {
                                    "decision": "not_merged_different_study_instance",
                                    "term_a": f"{existing_node['canonical_name']} ({existing_node.get('study_source_id')})",
                                    "term_b": f"{cname} ({study_sid})",
                                    "node_ids": [existing_nid],
                                    "sources": dedupe_preserve_order(existing_node["source_ids"] + ev_sids),
                                    "rationale": (
                                        "Identical/overlapping term represents distinct paper-scoped physical samples, "
                                        "model instances, datasets, or experimental conditions; MUST NOT be merged."
                                    ),
                                }
                            )
                        continue

                # Rule B: Explicit do-not-merge block
                if any((na, ea) in do_not_merge_pairs for na in norm_aliases for ea in ex_norm) or (blocked_targets & ex_norm):
                    register_not_merged(
                        {
                            "decision": "not_merged_homonym_conflict",
                            "term_a": existing_node["canonical_name"],
                            "term_b": cname,
                            "node_ids": [existing_nid],
                            "sources": dedupe_preserve_order(existing_node["source_ids"] + ev_sids),
                            "rationale": "Explicitly blocked from merging by do_not_merge rule.",
                        }
                    )
                    continue

                # Rule C: Homonym conflict detection (same abbreviation, conflicting full forms)
                if _detect_conflicting_expansions(ex_aliases, aliases):
                    register_not_merged(
                        {
                            "decision": "not_merged_homonym_conflict",
                            "term_a": existing_node["canonical_name"],
                            "term_b": cname,
                            "node_ids": [existing_nid],
                            "sources": dedupe_preserve_order(existing_node["source_ids"] + ev_sids),
                            "rationale": (
                                f"Homonym detected: shared abbreviation {sorted(overlap)} expands to incompatible "
                                f"full names ({existing_node['canonical_name']!r} vs {cname!r})."
                            ),
                        }
                    )
                    continue

                # Rule D: Valid canonical_concept merge!
                matched_nid = existing_nid
                if normalize_term(existing_node["canonical_name"]) == normalize_term(cname):
                    merge_rule = "merged_exact_normalized"
                else:
                    merge_rule = "merged_abbreviation_definition" if any(len(a) <= 10 and a.isupper() for a in aliases) else "merged_verified_alias"
                break

            if matched_nid:
                target = nodes_by_id[matched_nid]
                target["aliases"] = dedupe_preserve_order(target["aliases"] + aliases)
                target["source_ids"] = dedupe_preserve_order(target["source_ids"] + ev_sids)
                target["cross_paper_verified"] = len(target["source_ids"]) >= 2
                target["evidence"] = _merge_evidence_lists(target["evidence"], verified_evs)
                if raw_ent.get("notes"):
                    notes = target.setdefault("notes", [])
                    if raw_ent["notes"] not in notes:
                        notes.append(str(raw_ent["notes"]))
                merged_nodes_count += 1
                if local_id:
                    local_id_map[local_id] = matched_nid
                merge_rationale = str(
                    raw_ent.get("merge_rationale")
                    or (
                        "Aligned as shared abstract canonical_concept; study-specific samples/conditions kept separate."
                        if is_generic_guard_term(cname, ontology)
                        else f"Matched existing node {matched_nid} via {merge_rule}."
                    )
                )
                register_merged(
                    {
                        "decision": merge_rule,
                        "target_node_id": matched_nid,
                        "target_canonical_name": target["canonical_name"],
                        "merged_surface_or_alias": cname,
                        "sources": target["source_ids"],
                        "generic_term_guard_noted": is_generic_guard_term(cname, ontology),
                        "rationale": merge_rationale,
                    }
                )
            else:
                if escope == "study_instance":
                    new_nid = deterministic_id("inst", cname, etype, study_sid or "src")
                else:
                    new_nid = deterministic_id("ent", cname, etype)
                # Collision safeguard
                suffix_i = 2
                base_nid = new_nid
                while new_nid in nodes_by_id:
                    new_nid = f"{base_nid}_{suffix_i}"
                    suffix_i += 1
                node_obj = {
                    "node_id": new_nid,
                    "canonical_name": cname,
                    "entity_type": etype,
                    "entity_scope": escope,
                    "study_source_id": study_sid,
                    "aliases": aliases,
                    "source_ids": ev_sids,
                    "cross_paper_verified": len(ev_sids) >= 2,
                    "generic_term_guard": is_generic_guard_term(cname, ontology),
                    "evidence": verified_evs,
                    "notes": [str(raw_ent["notes"])] if raw_ent.get("notes") else [],
                }
                nodes_by_id[new_nid] = node_obj
                added_nodes_count += 1
                if local_id:
                    local_id_map[local_id] = new_nid

        # Resolve any node_ids referenced in not_merged records
        for nm in not_merged_records:
            nm["node_ids"] = dedupe_preserve_order(local_id_map.get(x, x) for x in nm.get("node_ids", []))

        # 2. Process Relations / Edges
        for raw_edge in ext.get("relations", []) or ext.get("edges", []):
            subj_raw = str(raw_edge.get("subject_id") or raw_edge.get("subject") or "")
            obj_raw = str(raw_edge.get("object_id") or raw_edge.get("object") or "")
            rel_type = str(raw_edge.get("relation_type") or "")

            subj_id = local_id_map.get(subj_raw)
            obj_id = local_id_map.get(obj_raw)
            # Fallback lookup by canonical name if unambiguous
            if not subj_id:
                matches = [nid for nid, n in nodes_by_id.items() if normalize_term(n["canonical_name"]) == normalize_term(subj_raw)]
                if len(matches) == 1:
                    subj_id = matches[0]
            if not obj_id:
                matches = [nid for nid, n in nodes_by_id.items() if normalize_term(n["canonical_name"]) == normalize_term(obj_raw)]
                if len(matches) == 1:
                    obj_id = matches[0]

            if not subj_id or not obj_id or subj_id not in nodes_by_id or obj_id not in nodes_by_id:
                rejected_items.append(
                    {
                        "kind": "edge",
                        "file": ext_label,
                        "subject": subj_raw,
                        "relation_type": rel_type,
                        "object": obj_raw,
                        "reason": f"Unresolved endpoint(s): subject_id={subj_id!r}, object_id={obj_id!r}",
                    }
                )
                continue

            if rel_type not in valid_relation_types:
                rejected_items.append(
                    {
                        "kind": "edge",
                        "file": ext_label,
                        "subject": subj_id,
                        "relation_type": rel_type,
                        "object": obj_id,
                        "reason": f"Invalid relation_type {rel_type!r}",
                    }
                )
                continue

            raw_ev_list = raw_edge.get("evidence") or []
            if isinstance(raw_ev_list, dict):
                raw_ev_list = [raw_ev_list]
            verified_evs = []
            ev_errors = []
            for ev in raw_ev_list:
                vev, err = _verify_evidence_item(ev, para_map, src_map)
                if vev:
                    verified_evs.append(vev)
                elif err:
                    ev_errors.append(err)

            if strict_grounding and not verified_evs:
                rejected_items.append(
                    {
                        "kind": "edge",
                        "file": ext_label,
                        "subject": subj_id,
                        "relation_type": rel_type,
                        "object": obj_id,
                        "reason": "; ".join(ev_errors) or "No verified evidence.",
                    }
                )
                continue

            attribution = str(raw_edge.get("attribution") or verified_evs[0].get("attribution") or "author_direct_finding")
            if attribution not in valid_attributions:
                attribution = "author_direct_finding"

            strength = str(raw_edge.get("evidence_strength") or "")
            if strength not in valid_strengths:
                if attribution in {"cited_prior_work", "background_review"}:
                    strength = "cited_indirect"
                elif attribution == "speculation_or_hypothesis":
                    strength = "tentative_hypothesis"
                else:
                    strength = "direct_quantitative" if raw_edge.get("quantitative_value") else "direct_qualitative"

            # Guardrail: cited/background claims MUST NOT be upgraded to direct evidence!
            if attribution in {"cited_prior_work", "background_review"} and strength in {"direct_quantitative", "direct_qualitative"}:
                strength = "cited_indirect"

            directed = bool(valid_relation_types[rel_type]["directed"])
            conditions = dedupe_preserve_order(
                normalize_whitespace(str(c)) for c in (raw_edge.get("conditions") or []) if str(c).strip()
            )
            qval = raw_edge.get("quantitative_value")
            qval_str = normalize_whitespace(str(qval)) if qval is not None and str(qval).strip() else None
            edge_sids = dedupe_preserve_order(e["source_id"] for e in verified_evs)

            # Edge ID includes source_id & conditions hash so different papers' condition-bound claims stay distinct!
            cond_key = "|".join(sorted(normalize_term(c) for c in conditions)) or "unspecified"
            edge_id = deterministic_id("rel", subj_id, rel_type, obj_id, "|".join(sorted(edge_sids)), cond_key)

            if edge_id in edges_by_id:
                ex_e = edges_by_id[edge_id]
                ex_e["evidence"] = _merge_evidence_lists(ex_e["evidence"], verified_evs)
                ex_e["source_ids"] = dedupe_preserve_order(ex_e["source_ids"] + edge_sids)
            else:
                edges_by_id[edge_id] = {
                    "edge_id": edge_id,
                    "subject_id": subj_id,
                    "relation_type": rel_type,
                    "object_id": obj_id,
                    "directed": directed,
                    "conditions": conditions,
                    "quantitative_value": qval_str,
                    "attribution": attribution,
                    "evidence_strength": strength,
                    "source_ids": edge_sids,
                    "evidence": verified_evs,
                }
                added_edges_count += 1

        # 3. Preserve explicit conflicts & unreported items from extraction
        for cf in ext.get("conflicts", []) or []:
            if isinstance(cf, dict):
                cf_copy = dict(cf)
                cf_copy["involved_node_ids"] = dedupe_preserve_order(
                    local_id_map.get(x, x) for x in cf_copy.get("involved_node_ids", [])
                )
                conflicts.append(cf_copy)

        for ur in ext.get("unreported_or_unverifiable", []) or []:
            if isinstance(ur, dict):
                unreported.append(dict(ur))

        change_records.append(
            {
                "step": "extraction_ingested",
                "timestamp_utc": utc_now_iso(),
                "extraction_file": ext_label,
                "summary": (
                    f"Processed {ext_label}: cumulative nodes={len(nodes_by_id)}, "
                    f"edges={len(edges_by_id)}, rejected_ungrounded={len(rejected_items)}."
                ),
            }
        )

    # 4. Automatic Structural Conflict & Quantitative Divergence Detection
    all_edges = list(edges_by_id.values())
    existing_conflict_sigs = {
        (c.get("conflict_type"), tuple(sorted(c.get("involved_edge_ids", []))))
        for c in conflicts
    }

    # Check opposite polarity & explicit contradicts edges
    for i, e1 in enumerate(all_edges):
        if e1["relation_type"] == "contradicts":
            sig = ("explicit_contradiction", tuple(sorted([e1["edge_id"]])))
            if sig not in existing_conflict_sigs:
                existing_conflict_sigs.add(sig)
                conflicts.append(
                    {
                        "conflict_id": deterministic_id("conf", e1["edge_id"]),
                        "conflict_type": "explicit_contradiction",
                        "description": (
                            f"Explicit contradiction between {nodes_by_id[e1['subject_id']]['canonical_name']} "
                            f"and {nodes_by_id[e1['object_id']]['canonical_name']}."
                        ),
                        "involved_node_ids": [e1["subject_id"], e1["object_id"]],
                        "involved_edge_ids": [e1["edge_id"]],
                        "sources": e1["source_ids"],
                        "resolution_policy": "Preserved as unresolved conflict; neither paper's finding is overwritten.",
                    }
                )
        for e2 in all_edges[i + 1 :]:
            pair_ids = tuple(sorted([e1["edge_id"], e2["edge_id"]]))
            # Opposite outperforms direction (A > B vs B > A)
            if (
                e1["relation_type"] == "outperforms"
                and e2["relation_type"] == "outperforms"
                and e1["subject_id"] == e2["object_id"]
                and e1["object_id"] == e2["subject_id"]
            ):
                sig = ("opposite_superiority_claim", pair_ids)
                if sig not in existing_conflict_sigs:
                    existing_conflict_sigs.add(sig)
                    conflicts.append(
                        {
                            "conflict_id": deterministic_id("conf", *pair_ids),
                            "conflict_type": "opposite_superiority_claim",
                            "description": (
                                f"Opposing outperforms claims between "
                                f"{nodes_by_id[e1['subject_id']]['canonical_name']} and "
                                f"{nodes_by_id[e1['object_id']]['canonical_name']} across conditions/sources."
                            ),
                            "involved_node_ids": [e1["subject_id"], e1["object_id"]],
                            "involved_edge_ids": list(pair_ids),
                            "sources": dedupe_preserve_order(e1["source_ids"] + e2["source_ids"]),
                            "conditions_compared": [e1["conditions"], e2["conditions"]],
                            "resolution_policy": "Retained both claims with separate conditions and sources; do not collapse.",
                        }
                    )
            # Causes/improves vs inhibits/reduces on same pair
            if (
                e1["subject_id"] == e2["subject_id"]
                and e1["object_id"] == e2["object_id"]
                and {e1["relation_type"], e2["relation_type"]} == {"causes_or_improves", "inhibits_or_reduces"}
            ):
                sig = ("polarity_contradiction", pair_ids)
                if sig not in existing_conflict_sigs:
                    existing_conflict_sigs.add(sig)
                    conflicts.append(
                        {
                            "conflict_id": deterministic_id("conf", *pair_ids),
                            "conflict_type": "polarity_contradiction",
                            "description": (
                                f"Opposing causal/effect polarity ({e1['relation_type']} vs {e2['relation_type']}) "
                                f"from {nodes_by_id[e1['subject_id']]['canonical_name']} to "
                                f"{nodes_by_id[e1['object_id']]['canonical_name']}."
                            ),
                            "involved_node_ids": [e1["subject_id"], e1["object_id"]],
                            "involved_edge_ids": list(pair_ids),
                            "sources": dedupe_preserve_order(e1["source_ids"] + e2["source_ids"]),
                            "conditions_compared": [e1["conditions"], e2["conditions"]],
                            "resolution_policy": "Retained both conflicting edges with provenance; do not reconcile without new evidence.",
                        }
                    )

    # Incremental ID preservation summary
    preserved_ok = all(nid in nodes_by_id for nid in base_node_ids_initial)
    if base_node_ids_initial:
        change_records.append(
            {
                "step": "incremental_update_complete",
                "timestamp_utc": utc_now_iso(),
                "summary": (
                    f"Incremental update complete: preserved_base_ids={len(base_node_ids_initial)} "
                    f"(all_preserved={preserved_ok}), newly_added_nodes={added_nodes_count}, "
                    f"merged_mentions={merged_nodes_count}, newly_added_edges={added_edges_count}."
                ),
            }
        )

    kg = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "case_id": corpus.get("case_id", "unknown"),
        "distinct_source_ids": [s["source_id"] for s in corpus.get("sources", [])],
        "stats": {
            "node_count": len(nodes_by_id),
            "canonical_concept_nodes": sum(1 for n in nodes_by_id.values() if n["entity_scope"] == "canonical_concept"),
            "study_instance_nodes": sum(1 for n in nodes_by_id.values() if n["entity_scope"] == "study_instance"),
            "cross_paper_verified_nodes": sum(1 for n in nodes_by_id.values() if n["cross_paper_verified"]),
            "edge_count": len(edges_by_id),
            "merged_alignment_count": len(merged_records),
            "not_merged_count": len(not_merged_records),
            "conflict_count": len(conflicts),
            "rejected_ungrounded_count": len(rejected_items),
        },
        "nodes": list(nodes_by_id.values()),
        "edges": list(edges_by_id.values()),
        "alignment_decisions": {
            "merged": merged_records,
            "not_merged": not_merged_records,
        },
        "conflicts": conflicts,
        "unreported_or_unverifiable": unreported,
        "rejected_ungrounded_items": rejected_items,
        "change_records": change_records,
    }

    write_json(output_dir / "knowledge_graph.json", kg)
    _export_graphml(kg, output_dir / "graph.graphml")
    _export_mermaid(kg, output_dir / "graph.mmd")
    _export_markdown_report(kg, corpus, output_dir / "graph_report.md")
    return kg


def _export_graphml(kg: Dict[str, Any], path: Path) -> None:
    ns = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}graphml")

    keys = [
        ("n_label", "node", "canonical_name", "string"),
        ("n_type", "node", "entity_type", "string"),
        ("n_scope", "node", "entity_scope", "string"),
        ("n_sources", "node", "source_ids", "string"),
        ("e_rel", "edge", "relation_type", "string"),
        ("e_attr", "edge", "attribution", "string"),
        ("e_strength", "edge", "evidence_strength", "string"),
        ("e_cond", "edge", "conditions", "string"),
        ("e_sources", "edge", "source_ids", "string"),
    ]
    for kid, kfor, kname, ktype in keys:
        ET.SubElement(root, f"{{{ns}}}key", id=kid, **{"for": kfor, "attr.name": kname, "attr.type": ktype})

    graph = ET.SubElement(root, f"{{{ns}}}graph", id="litkg", edgedefault="directed")
    for n in kg["nodes"]:
        nel = ET.SubElement(graph, f"{{{ns}}}node", id=n["node_id"])
        for kid, val in [
            ("n_label", n["canonical_name"]),
            ("n_type", n["entity_type"]),
            ("n_scope", n["entity_scope"]),
            ("n_sources", ",".join(n["source_ids"])),
        ]:
            d = ET.SubElement(nel, f"{{{ns}}}data", key=kid)
            d.text = str(val)

    for e in kg["edges"]:
        eel = ET.SubElement(graph, f"{{{ns}}}edge", id=e["edge_id"], source=e["subject_id"], target=e["object_id"])
        for kid, val in [
            ("e_rel", e["relation_type"]),
            ("e_attr", e["attribution"]),
            ("e_strength", e["evidence_strength"]),
            ("e_cond", "; ".join(e.get("conditions", []))),
            ("e_sources", ",".join(e["source_ids"])),
        ]:
            d = ET.SubElement(eel, f"{{{ns}}}data", key=kid)
            d.text = str(val)

    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    write_text(path, xml_bytes.decode("utf-8") + "\n")


def _mermaid_safe(text: str) -> str:
    return text.replace('"', "'").replace("\n", " ").strip()


def _export_mermaid(kg: Dict[str, Any], path: Path) -> None:
    lines = ["flowchart LR"]
    for n in kg["nodes"]:
        nid = n["node_id"].replace("-", "_")
        scope_tag = "concept" if n["entity_scope"] == "canonical_concept" else f"instance:{n.get('study_source_id')}"
        label = _mermaid_safe(f"{n['canonical_name']} [{n['entity_type']} | {scope_tag}]")
        if n["entity_scope"] == "canonical_concept":
            lines.append(f'  {nid}["{label}"]')
        else:
            lines.append(f'  {nid}("{label}")')
    for e in kg["edges"]:
        s = e["subject_id"].replace("-", "_")
        o = e["object_id"].replace("-", "_")
        lbl = _mermaid_safe(e["relation_type"] + (f": {e['quantitative_value']}" if e.get("quantitative_value") else ""))
        arrow = "-.->" if e["relation_type"] == "contradicts" or e["attribution"] == "cited_prior_work" else "-->"
        lines.append(f'  {s} {arrow}|"{lbl}"| {o}')
    write_text(path, "\n".join(lines) + "\n")


def _export_markdown_report(kg: Dict[str, Any], corpus: Dict[str, Any], path: Path) -> None:
    s = kg["stats"]
    lines = [
        f"# Literature Knowledge Graph Audit Report (`{kg['case_id']}`)",
        "",
        f"- Generated UTC: `{kg['generated_at']}`",
        f"- Distinct Sources: `{len(corpus.get('sources', []))}` ({', '.join(kg['distinct_source_ids'])})",
        f"- Nodes: `{s['node_count']}` (`canonical_concept`: {s['canonical_concept_nodes']}, `study_instance`: {s['study_instance_nodes']}, cross-paper verified: {s['cross_paper_verified_nodes']})",
        f"- Edges: `{s['edge_count']}`",
        f"- Alignment Decisions: `{s['merged_alignment_count']}` merged, `{s['not_merged_count']}` explicitly not merged",
        f"- Conflicts Recorded: `{s['conflict_count']}`",
        f"- Rejected Ungrounded Items: `{s['rejected_ungrounded_count']}`",
        "",
        "## Sources",
        "",
        "| source_id | role | DOI | locator_system | pdf_page_available | paragraphs |",
        "|---|---|---|---|---|---|",
    ]
    for src in corpus.get("sources", []):
        lines.append(
            f"| `{src['source_id']}` | {src.get('role','')} | {src.get('doi') or 'unreported'} | "
            f"`{src.get('locator_system')}` | `{src.get('pdf_page_available')}` | {src.get('paragraph_count',0)} |"
        )

    lines.extend(["", "## Nodes (with Provenance)", ""])
    for n in kg["nodes"]:
        evs = "; ".join(f"`{e['source_id']}#{e['paragraph_id']}`" for e in n["evidence"][:4])
        lines.append(
            f"- **{n['canonical_name']}** (`{n['node_id']}`, `{n['entity_type']}`, `{n['entity_scope']}`) — "
            f"aliases: {', '.join(n['aliases'])}; evidence: {evs}"
        )

    lines.extend(["", "## Edges (with Direction, Conditions & Attribution)", ""])
    for e in kg["edges"]:
        sn = next((n["canonical_name"] for n in kg["nodes"] if n["node_id"] == e["subject_id"]), e["subject_id"])
        on = next((n["canonical_name"] for n in kg["nodes"] if n["node_id"] == e["object_id"]), e["object_id"])
        cond = "; ".join(e.get("conditions", [])) or "not reported in source"
        evs = "; ".join(f"`{x['source_id']}#{x['paragraph_id']}`" for x in e["evidence"][:3])
        lines.append(
            f"- `{sn}` **--[{e['relation_type']}]-->** `{on}` "
            f"(value={e.get('quantitative_value') or 'N/A'}; conditions={cond}; "
            f"attribution=`{e['attribution']}`; strength=`{e['evidence_strength']}`; evidence={evs})"
        )

    lines.extend(["", "## Alignment Decisions: Merged vs Not Merged", ""])
    for m in kg["alignment_decisions"]["merged"]:
        lines.append(f"- **MERGED** (`{m.get('decision')}`): `{m.get('merged_surface_or_alias')}` -> `{m.get('target_node_id')}` ({m.get('rationale')})")
    for nm in kg["alignment_decisions"]["not_merged"]:
        lines.append(f"- **NOT MERGED** (`{nm.get('decision')}`): `{nm.get('term_a')}` vs `{nm.get('term_b')}` ({nm.get('rationale')})")

    lines.extend(["", "## Conflicts & Boundaries", ""])
    if kg["conflicts"]:
        for c in kg["conflicts"]:
            lines.append(f"- **{c.get('conflict_type')}**: {c.get('description')} (sources: {', '.join(c.get('sources', []))})")
    else:
        lines.append("- No direct conflicts detected.")
    for u in kg["unreported_or_unverifiable"]:
        lines.append(f"- **Unreported/Unverifiable**: {u.get('description', str(u))}")

    write_text(path, "\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or incrementally update an evidence-grounded Literature KG.")
    parser.add_argument("--corpus-index", required=True, help="Path to corpus_index.json.")
    parser.add_argument("--extractions", nargs="+", required=True, help="One or more extraction JSON files.")
    parser.add_argument("--output-dir", required=True, help="Directory to write KG artifacts.")
    parser.add_argument("--base-graph", default=None, help="Optional base knowledge_graph.json for incremental update.")
    parser.add_argument("--allow-ungrounded", action="store_true", help="Disable strict quote rejection (not recommended).")
    args = parser.parse_args()

    kg = build_or_update_graph(
        corpus_index_path=Path(args.corpus_index),
        extraction_paths=[Path(p) for p in args.extractions],
        output_dir=Path(args.output_dir),
        base_graph_path=Path(args.base_graph) if args.base_graph else None,
        strict_grounding=not args.allow_ungrounded,
    )
    print(json.dumps(kg["stats"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
