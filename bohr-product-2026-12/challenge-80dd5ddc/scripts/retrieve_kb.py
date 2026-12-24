#!/usr/bin/env python3
"""Hybrid BM25 + TF-IDF + metadata/version-aware and multi-hop retriever for SciKB-Trace."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    extract_identifiers,
    load_json,
    load_kb_schema,
    tokenize_text,
    utcnow_iso,
    write_json,
)


def _idf(df: int, n_docs: int) -> float:
    """Smooth BM25/TF-IDF IDF."""
    if n_docs <= 0:
        return 0.0
    return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))


def _score_chunk(
    query_tokens: List[str],
    query_idents: Set[str],
    chunk: Dict[str, Any],
    stats: Dict[str, Any],
    doc_freq: Dict[str, int],
    n_chunks: int,
    avg_len: float,
    weights: Dict[str, float],
    version_policy: str,
) -> Dict[str, float]:
    """Compute hybrid BM25 + TF-IDF + identifier + metadata/version score for one chunk."""
    tf_map: Dict[str, int] = stats.get("tf", {})
    chunk_len = max(1, int(stats.get("length", 1)))
    k1 = 1.5
    b = 0.75

    q_tf = Counter(query_tokens)
    bm25_raw = 0.0
    dot = 0.0
    q_norm_sq = 0.0
    d_norm_sq = 0.0

    # Document norm over chunk terms
    for term, freq in tf_map.items():
        idf_val = _idf(doc_freq.get(term, 1), n_chunks)
        w_d = (1.0 + math.log(freq)) * idf_val
        d_norm_sq += w_d * w_d

    for term, q_freq in q_tf.items():
        idf_val = _idf(doc_freq.get(term, 0), n_chunks)
        w_q = (1.0 + math.log(q_freq)) * idf_val
        q_norm_sq += w_q * w_q

        f = tf_map.get(term, 0)
        if f > 0:
            denom = f + k1 * (1.0 - b + b * (chunk_len / max(1.0, avg_len)))
            bm25_raw += idf_val * (f * (k1 + 1.0)) / denom
            w_d = (1.0 + math.log(f)) * idf_val
            dot += w_q * w_d

    tfidf_cos = dot / (math.sqrt(q_norm_sq) * math.sqrt(d_norm_sq)) if q_norm_sq > 0 and d_norm_sq > 0 else 0.0

    # Identifier / exact file / sample code overlap bonus
    chunk_idents_low = {x.lower() for x in chunk.get("identifiers", [])}
    chunk_idents_low.add(Path(chunk["rel_path"]).name.lower())
    q_idents_low = {x.lower() for x in query_idents}
    ident_hits = len(chunk_idents_low & q_idents_low)
    ident_bonus = weights["identifier_bonus"] * min(2.0, float(ident_hits))

    # Title + section metadata overlap bonus
    meta_tokens = set(tokenize_text(f"{chunk.get('doc_title', '')} {chunk.get('section_path', '')} {chunk['rel_path']}"))
    q_set = set(query_tokens)
    meta_overlap = len(meta_tokens & q_set) / max(1, len(q_set))
    meta_bonus = weights["title_metadata_bonus"] * meta_overlap

    # Version multiplier
    vstat = chunk.get("version_status", "unknown")
    v_mult = 1.0
    if version_policy == "active_first":
        if vstat == "active":
            v_mult = weights["active_version_multiplier"]
        elif vstat == "superseded":
            v_mult = weights["superseded_version_multiplier"]
        elif vstat in {"deprecated", "archived"}:
            v_mult = weights["deprecated_version_multiplier"]
        elif vstat == "draft":
            v_mult = weights["draft_version_multiplier"]

    return {
        "bm25_raw": bm25_raw,
        "tfidf_cos": tfidf_cos,
        "ident_bonus": ident_bonus,
        "meta_bonus": meta_bonus,
        "version_multiplier": v_mult,
    }


def _passes_filters(chunk: Dict[str, Any], doc_map: Dict[str, Dict[str, Any]], filters: Dict[str, Any], version_policy: str) -> bool:
    """Apply metadata and version-policy filters to a chunk."""
    doc = doc_map.get(chunk["doc_id"], {})
    if version_policy == "active_only" and chunk.get("version_status") in {"superseded", "deprecated", "archived"}:
        return False

    doc_type = filters.get("doc_type")
    if doc_type and doc.get("file_type", "").lower() != doc_type.lower():
        return False

    dir_prefix = filters.get("dir_prefix")
    if dir_prefix and not chunk["rel_path"].startswith(dir_prefix.rstrip("/")):
        return False

    v_status = filters.get("version_status")
    if v_status and chunk.get("version_status", "").lower() != v_status.lower():
        return False

    tag = filters.get("tag")
    if tag:
        tags = doc.get("metadata", {}).get("tags", [])
        if isinstance(tags, str):
            tags = [tags]
        if tag.lower() not in [str(t).lower() for t in tags]:
            return False

    return True


def _run_single_pass(
    query: str,
    kb_index: Dict[str, Any],
    top_k: int,
    version_policy: str,
    filters: Dict[str, Any],
    weights: Dict[str, float],
    exclude_chunk_ids: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Run one hybrid retrieval pass over indexed chunks."""
    bm25_meta = kb_index.get("bm25_index", {})
    n_chunks = int(bm25_meta.get("num_chunks", 0))
    if n_chunks == 0:
        return []

    avg_len = float(bm25_meta.get("avg_chunk_len", 1.0))
    doc_freq: Dict[str, int] = bm25_meta.get("doc_freq", {})
    chunk_stats: Dict[str, Dict[str, Any]] = bm25_meta.get("chunk_stats", {})
    doc_map = {d["doc_id"]: d for d in kb_index.get("documents", [])}

    q_tokens = tokenize_text(query)
    if not q_tokens:
        return []
    q_idents = set(extract_identifiers(query))
    excluded = exclude_chunk_ids or set()

    raw_scored: List[Tuple[Dict[str, Any], Dict[str, float]]] = []
    max_bm25 = 1e-9

    for ch in kb_index.get("chunks", []):
        if ch["chunk_id"] in excluded:
            continue
        if not _passes_filters(ch, doc_map, filters, version_policy):
            continue
        st = chunk_stats.get(ch["chunk_id"], {})
        comp = _score_chunk(
            q_tokens,
            q_idents,
            ch,
            st,
            doc_freq,
            n_chunks,
            avg_len,
            weights,
            version_policy,
        )
        if comp["bm25_raw"] <= 0 and comp["tfidf_cos"] <= 0 and comp["ident_bonus"] <= 0:
            continue
        if comp["bm25_raw"] > max_bm25:
            max_bm25 = comp["bm25_raw"]
        raw_scored.append((ch, comp))

    results: List[Dict[str, Any]] = []
    for ch, comp in raw_scored:
        bm25_norm = comp["bm25_raw"] / max_bm25 if max_bm25 > 0 else 0.0
        base = weights["bm25_weight"] * bm25_norm + weights["tfidf_weight"] * comp["tfidf_cos"]
        hybrid = (base + comp["ident_bonus"] + comp["meta_bonus"]) * comp["version_multiplier"]
        if hybrid <= 0:
            continue
        results.append(
            {
                "chunk_id": ch["chunk_id"],
                "doc_id": ch["doc_id"],
                "rel_path": ch["rel_path"],
                "doc_title": ch.get("doc_title", ""),
                "version": ch.get("version", "v1"),
                "version_status": ch.get("version_status", "unknown"),
                "superseded_by": ch.get("superseded_by"),
                "locator_type": ch["locator_type"],
                "locator": ch["locator"],
                "section_path": ch.get("section_path", "root"),
                "pdf_page_available": ch.get("pdf_page_available", False),
                "score": round(hybrid, 6),
                "score_breakdown": {
                    "bm25_norm": round(bm25_norm, 6),
                    "tfidf_cos": round(comp["tfidf_cos"], 6),
                    "ident_bonus": round(comp["ident_bonus"], 6),
                    "meta_bonus": round(comp["meta_bonus"], 6),
                    "version_multiplier": round(comp["version_multiplier"], 4),
                },
                "text": ch["text"],
            }
        )

    results.sort(key=lambda r: (-r["score"], r["doc_id"], r["chunk_id"]))
    return results[:top_k]


def _find_relevant_inaccessible(query: str, kb_index: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Surface permission-restricted or unreadable documents whose path/title/tags match the query."""
    stopwords = {
        "active", "inactive", "restricted", "readable", "false", "true", "v1", "v2",
        "the", "and", "for", "with", "what", "are", "was", "were", "from", "that",
    }
    q_tokens = {t for t in tokenize_text(query) if t not in stopwords and len(t) >= 2}
    if not q_tokens:
        return []
    hits: List[Dict[str, Any]] = []
    for d in kb_index.get("documents", []):
        if d.get("readable", False):
            continue
        meta = d.get("metadata", {})
        tags_str = " ".join(str(x) for x in meta.get("tags", [])) if isinstance(meta.get("tags"), list) else str(meta.get("tags", ""))
        meta_txt = " ".join(
            [
                Path(d.get("rel_path", "")).stem.replace("_", " "),
                d.get("title", ""),
                str(meta.get("title", "")),
                tags_str,
            ]
        )
        d_tokens = {t for t in tokenize_text(meta_txt) if t not in stopwords and len(t) >= 2}
        overlap = sorted(q_tokens & d_tokens)
        if overlap:
            hits.append(
                {
                    "doc_id": d["doc_id"],
                    "rel_path": d["rel_path"],
                    "access_status": d["access_status"],
                    "matched_terms": overlap[:10],
                }
            )
    # Also inspect admin-note restricted items with no local file
    for pr in kb_index.get("failure_and_recovery", {}).get("permission_restricted", []):
        if pr.get("doc_id") == "UNINDEXED":
            p_tokens = {
                t
                for t in tokenize_text(f"{Path(pr.get('rel_path', '')).stem.replace('_', ' ')} {pr.get('reason', '')}")
                if t not in stopwords and len(t) >= 2
            }
            overlap = sorted(q_tokens & p_tokens)
            if overlap:
                hits.append(
                    {
                        "doc_id": "UNINDEXED",
                        "rel_path": pr.get("rel_path", ""),
                        "access_status": "permission_restricted",
                        "matched_terms": overlap[:10],
                    }
                )
    return hits


def retrieve_for_query(
    query: str,
    kb_index: Dict[str, Any],
    top_k: int = 6,
    hops: int = 2,
    version_policy: str = "active_first",
    filters: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute hybrid retrieval with optional multi-hop bridge expansion."""
    schema = load_kb_schema()
    weights = schema["default_retrieval_weights"]
    flt = filters or {}

    hop1_hits = _run_single_pass(query, kb_index, top_k=top_k, version_policy=version_policy, filters=flt, weights=weights)
    all_hits = []
    for h in hop1_hits:
        item = dict(h)
        item["hop"] = 1
        all_hits.append(item)

    hop_traces: List[Dict[str, Any]] = [
        {"hop": 1, "query": query, "hit_count": len(hop1_hits)}
    ]

    if hops >= 2 and hop1_hits:
        q_idents = {x.lower() for x in extract_identifiers(query)}
        bridge_terms: List[str] = []
        seen_bridge: Set[str] = set()
        for seed in hop1_hits[:6]:
            for ident in extract_identifiers(seed["text"]):
                if ident.lower() not in q_idents and ident.lower() not in seen_bridge:
                    seen_bridge.add(ident.lower())
                    bridge_terms.append(ident)
        if bridge_terms:
            # Put newly discovered bridge references first so Hop-2 targets linked specs/docs strongly
            hop2_query = f"{' '.join(bridge_terms[:8])} {query}"
            seen_chunks = {h["chunk_id"] for h in hop1_hits}
            hop2_hits = _run_single_pass(
                hop2_query,
                kb_index,
                top_k=max(2, top_k // 2),
                version_policy=version_policy,
                filters=flt,
                weights=weights,
                exclude_chunk_ids=seen_chunks,
            )
            for h in hop2_hits:
                item = dict(h)
                item["hop"] = 2
                item["bridge_terms"] = bridge_terms[:8]
                all_hits.append(item)
            hop_traces.append(
                {
                    "hop": 2,
                    "bridge_terms": bridge_terms[:8],
                    "query": hop2_query,
                    "hit_count": len(hop2_hits),
                }
            )

    inaccessible = _find_relevant_inaccessible(query, kb_index)
    active_hits = [h for h in all_hits if h.get("version_status") == "active"]
    deprecated_hits = [h for h in all_hits if h.get("version_status") in {"superseded", "deprecated", "archived"}]

    return {
        "query": query,
        "version_policy": version_policy,
        "filters": flt,
        "hop_traces": hop_traces,
        "hits": all_hits,
        "diagnostics": {
            "total_hits": len(all_hits),
            "active_hits": len(active_hits),
            "deprecated_or_superseded_hits": len(deprecated_hits),
            "relevant_inaccessible_docs": inaccessible,
            "deprecated_only_signal": bool(deprecated_hits and not active_hits),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Retrieve grounded passages from kb_index.json.")
    parser.add_argument("--index", required=True, help="Path to kb_index.json.")
    parser.add_argument("--query", help="Single natural-language scientific query.")
    parser.add_argument("--queries-file", help="JSON file with list of {question_id, question, ...}.")
    parser.add_argument("--from-index-questions", action="store_true", help="Run queries stored in kb_index.json.")
    parser.add_argument("--top-k", type=int, default=6, help="Top-K chunks per query.")
    parser.add_argument("--hops", type=int, default=2, help="Number of retrieval hops (1 or 2).")
    parser.add_argument(
        "--version-policy",
        choices=("active_first", "active_only", "all"),
        default="active_first",
        help="Version ranking/filtering policy.",
    )
    parser.add_argument("--doc-type", help="Filter by file extension, e.g. .md or .json.")
    parser.add_argument("--dir-prefix", help="Filter by relative directory prefix.")
    parser.add_argument("--version-status", help="Filter by version_status.")
    parser.add_argument("--tag", help="Filter by metadata tag.")
    parser.add_argument("--output", required=True, help="Path to write retrieval_results.json.")
    args = parser.parse_args()

    kb_index = load_json(Path(args.index))
    filters = {
        k: v
        for k, v in {
            "doc_type": args.doc_type,
            "dir_prefix": args.dir_prefix,
            "version_status": args.version_status,
            "tag": args.tag,
        }.items()
        if v
    }

    query_items: List[Dict[str, Any]] = []
    if args.query:
        query_items.append({"question_id": "Q1", "question": args.query})
    elif args.queries_file:
        qdata = load_json(Path(args.queries_file))
        raw_list = qdata.get("questions") if isinstance(qdata, dict) else qdata
        for idx, q in enumerate(raw_list or [], start=1):
            if isinstance(q, str):
                query_items.append({"question_id": f"Q{idx}", "question": q})
            elif isinstance(q, dict):
                query_items.append(
                    {
                        "question_id": str(q.get("question_id") or q.get("id") or f"Q{idx}"),
                        "question": str(q.get("question") or q.get("query") or ""),
                        "version_policy": q.get("version_policy") or args.version_policy,
                    }
                )
    elif args.from_index_questions:
        for idx, q in enumerate(kb_index.get("questions", []), start=1):
            if isinstance(q, str):
                query_items.append({"question_id": f"Q{idx}", "question": q})
            elif isinstance(q, dict):
                query_items.append(
                    {
                        "question_id": str(q.get("question_id") or q.get("id") or f"Q{idx}"),
                        "question": str(q.get("question") or q.get("query") or ""),
                        "version_policy": q.get("version_policy") or args.version_policy,
                    }
                )
    else:
        raise SystemExit("Provide --query, --queries-file, or --from-index-questions.")

    results: List[Dict[str, Any]] = []
    for item in query_items:
        vp = str(item.get("version_policy") or args.version_policy)
        res = retrieve_for_query(
            item["question"],
            kb_index,
            top_k=args.top_k,
            hops=args.hops,
            version_policy=vp,
            filters=filters,
        )
        res["question_id"] = item["question_id"]
        results.append(res)

    payload = {
        "retrieved_at_utc": utcnow_iso(),
        "case_id": kb_index.get("case_id", "unknown_case"),
        "kb_status": kb_index.get("status", "unknown"),
        "query_count": len(results),
        "results": results,
    }
    write_json(Path(args.output), payload)
    print(
        json.dumps(
            {
                "case_id": payload["case_id"],
                "query_count": len(results),
                "output_path": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
