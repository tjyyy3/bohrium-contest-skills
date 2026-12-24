#!/usr/bin/env python3
"""Deduplication, deterministic field merging, provenance, arbitration, and coverage analytics."""
import json
import re
import sys
from difflib import SequenceMatcher

sys.dont_write_bytecode = True

from db_profiles import canonical_db
from normalizers import norm_text, strip_markup

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
GENERIC_TITLES = {
    "editorial", "erratum", "corrigendum", "introduction", "preface",
    "comment", "reply", "letter", "abstract", "retraction", "foreword",
}
CORE_FIELDS = ("title", "authors", "year", "journal", "doi", "type", "abstract", "url")


def parse_author_sig(raw_str):
    """Return (family_or_single, given_or_empty) normalized signature preserving initial semantics."""
    s = strip_markup(raw_str)
    if not s:
        return ("", "")
    if "," in s:
        left, right = s.split(",", 1)
        fam = norm_text(left)
        giv_toks = norm_text(right).split()
        return (fam, giv_toks[0] if giv_toks else "")
    toks = [t for t in re.split(r"\s+", s) if t]
    if len(toks) >= 2 and re.fullmatch(r"[A-Z]{1,3}\.?", toks[-1]):
        fam = norm_text(" ".join(toks[:-1]))
        giv = toks[-1].rstrip(".").casefold()
        return (fam, giv)
    if len(toks) >= 2:
        fam = norm_text(toks[-1])
        giv = norm_text(toks[0])
        return (fam, giv)
    return (norm_text(toks[0]), "")


def author_overlap(a_raw, b_raw):
    """Compare two raw author lists; returns (bool | None, reason)."""
    if not a_raw or not b_raw:
        return None, "missing_authors"
    na = {norm_text(x) for x in a_raw if norm_text(x)}
    nb = {norm_text(x) for x in b_raw if norm_text(x)}
    if not na or not nb:
        return None, "missing_authors"
    inter = na & nb
    if inter:
        return True, f"exact_author:{sorted(inter)[0]}"
    sigs_a = [parse_author_sig(x) for x in a_raw]
    sigs_b = [parse_author_sig(x) for x in b_raw]
    for fa, ga in sigs_a:
        if not fa:
            continue
        for fb, gb in sigs_b:
            if not fb:
                continue
            if fa == fb:
                if len(fa) == 1 and (ga or gb):
                    continue
                if not ga or not gb:
                    return True, f"surname_match:{fa}"
                if ga[0] == gb[0]:
                    return True, f"surname_initial:{fa}_{ga[0]}"
            if CJK_RE.search(fa + ga):
                ca = (fa + ga).replace(" ", "")
                cb = (fb + gb).replace(" ", "")
                cb_rev = (gb + fb).replace(" ", "")
                if ca and (ca == cb or ca == cb_rev):
                    return True, f"cjk_author:{ca}"
    return False, "no_author_overlap"


def title_similarity(a, b):
    """Compute normalized title similarity supporting both space-tokenized and CJK/short titles."""
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    cjk_chars = len(CJK_RE.findall(na + nb))
    total_chars = max(1, len((na + nb).replace(" ", "")))
    ta, tb = set(na.split()), set(nb.split())
    if (cjk_chars / total_chars) >= 0.25 or len(ta) <= 2 or len(tb) <= 2:
        ca, cb = na.replace(" ", ""), nb.replace(" ", "")
        seq = SequenceMatcher(None, ca, cb).ratio()
        if len(ca) >= 2 and len(cb) >= 2:
            ba = {ca[i:i + 2] for i in range(len(ca) - 1)}
            bb = {cb[i:i + 2] for i in range(len(cb) - 1)}
            bdice = 2 * len(ba & bb) / (len(ba) + len(bb))
            return round(0.5 * bdice + 0.5 * seq, 4)
        return round(seq, 4)
    dice = 2 * len(ta & tb) / (len(ta) + len(tb))
    return round(dice, 4)


def is_short_or_generic_title(title):
    nt = norm_text(title)
    if not nt:
        return True
    if nt in GENERIC_TITLES:
        return True
    cjk_len = len(CJK_RE.findall(nt))
    if cjk_len == 0 and len(nt.split()) <= 2 and len(nt) < 15:
        return True
    if cjk_len > 0 and len(nt.replace(" ", "")) <= 4:
        return True
    return False


def dedupe(records, threshold):
    """Run two-pass union-find deduplication and emit near-miss arbitration queue."""
    parent = list(range(len(records)))
    evidence = {}
    arbitration_queue = []

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b, ev):
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        parent[rb] = ra
        evidence.setdefault(ra, []).append(ev)
        evidence[ra].extend(evidence.pop(rb, []))

    # Pass 1: exact canonical identifiers
    seen = {}
    for i, r in enumerate(records):
        for k, v in sorted(r["identifiers"].items()):
            key = (k, v)
            if key in seen:
                j = seen[key]
                union(j, i, {
                    "method": "identifier",
                    "key": f"{k}:{v}",
                    "score": 1.0,
                    "between": [records[j]["id"], r["id"]],
                })
            else:
                seen[key] = i

    # Pass 2: fuzzy title + year + author with short-title & conflicting-DOI guards
    near_floor = max(0.65, round(threshold - 0.14, 4))
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            if find(i) == find(j):
                continue
            a, b = records[i], records[j]
            sim = title_similarity(a["title"], b["title"])
            if sim < near_floor:
                continue
            yr_ok = (not a["year"] or not b["year"] or abs(a["year"] - b["year"]) <= 1)
            ao, ao_detail = author_overlap(a["authors_raw"], b["authors_raw"])

            if is_short_or_generic_title(a["title"]) or is_short_or_generic_title(b["title"]):
                if sim >= threshold and yr_ok and ao is not False:
                    arbitration_queue.append({
                        "pair": [{"db": a["db"], "id": a["id"]}, {"db": b["db"], "id": b["id"]}],
                        "title_a": a["title"],
                        "title_b": b["title"],
                        "title_similarity": sim,
                        "author_match": ao,
                        "reason": "short_or_generic_title_guard",
                        "suggested_action": "human_review",
                    })
                continue

            if a["doi"] and b["doi"] and a["doi"] != b["doi"]:
                if sim >= threshold and yr_ok and ao is not False:
                    arbitration_queue.append({
                        "pair": [{"db": a["db"], "id": a["id"], "doi": a["doi"]}, {"db": b["db"], "id": b["id"], "doi": b["doi"]}],
                        "title_a": a["title"],
                        "title_b": b["title"],
                        "title_similarity": sim,
                        "author_match": ao,
                        "reason": "fuzzy_title_match_with_conflicting_doi",
                        "suggested_action": "human_review",
                    })
                continue

            if sim >= threshold and yr_ok and ao is not False:
                union(i, j, {
                    "method": "fuzzy_title",
                    "title_similarity": sim,
                    "year_equal_or_adjacent": True,
                    "author_match": ao,
                    "author_detail": ao_detail,
                    "between": [a["id"], b["id"]],
                })
            elif (sim >= threshold and (not yr_ok or ao is False)) or (near_floor <= sim < threshold and yr_ok and ao is True):
                reason = "near_threshold_similarity"
                if sim >= threshold and not yr_ok:
                    reason = "year_diff_gt_1"
                elif sim >= threshold and ao is False:
                    reason = "author_mismatch"
                arbitration_queue.append({
                    "pair": [{"db": a["db"], "id": a["id"]}, {"db": b["db"], "id": b["id"]}],
                    "title_a": a["title"],
                    "title_b": b["title"],
                    "title_similarity": sim,
                    "year_a": a["year"],
                    "year_b": b["year"],
                    "author_match": ao,
                    "reason": reason,
                    "suggested_action": "human_review",
                })

    groups = {}
    for i in range(len(records)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values()), evidence, find, arbitration_queue


def _db_rank(db, priority_map):
    if db in priority_map:
        return priority_map[db]
    cdb = canonical_db(db)
    for k, v in priority_map.items():
        if canonical_db(k) == cdb:
            return v
    return 999


def _author_sig_set(authors_raw):
    sigs = set()
    for a in authors_raw or []:
        fam, giv = parse_author_sig(a)
        if fam:
            sigs.add((fam, giv[:1] if giv else ""))
    return frozenset(sigs)


def merge_group(indices, records, field_priority, source_priority):
    """Merge a deduplicated record group deterministically with full field provenance and conflicts."""
    srcs = [records[i] for i in indices]
    srcs_sorted = sorted(srcs, key=lambda r: (_db_rank(r["db"], source_priority), r["index"]))
    base = srcs_sorted[0]

    per_field_db_pref = {}
    if isinstance(field_priority, dict):
        field_names = list(field_priority.keys())
        for fk, dbs in field_priority.items():
            if isinstance(dbs, list):
                per_field_db_pref[fk] = {d: idx for idx, d in enumerate(dbs)}
    else:
        field_names = list(field_priority or ["doi", "title", "authors", "year", "journal", "type", "abstract"])

    for std in ("doi", "title", "authors", "year", "journal", "type", "abstract", "url"):
        if std not in field_names:
            field_names.append(std)

    fields, provenance, conflicts = {}, {}, []
    for field in field_names:
        pref_map = per_field_db_pref.get(field)
        ordered = (
            sorted(srcs_sorted, key=lambda r: (_db_rank(r["db"], pref_map), _db_rank(r["db"], source_priority), r["index"]))
            if pref_map
            else srcs_sorted
        )
        candidates = []
        for r in ordered:
            v = r.get(field)
            if v not in (None, "", [], {}):
                candidates.append({
                    "db": r["db"],
                    "index": r["index"],
                    "value": v,
                    "source_field": r["source_field_map"].get(field, field),
                    "query": r["query"],
                    "authors_raw": r["authors_raw"] if field == "authors" else None,
                })
        if not candidates:
            fields[field] = None
            provenance[field] = None
            continue
        chosen = candidates[0]
        fields[field] = chosen["value"]
        provenance[field] = {
            "db": chosen["db"],
            "index": chosen["index"],
            "source_field": chosen["source_field"],
            "query": chosen["query"],
        }
        if field == "authors":
            distinct = {_author_sig_set(c["authors_raw"]) for c in candidates}
        elif field in ("title", "journal"):
            distinct = {norm_text(c["value"]) for c in candidates}
        elif field == "year":
            distinct = {c["value"] for c in candidates}
        else:
            distinct = {json.dumps(c["value"], ensure_ascii=False, sort_keys=True) for c in candidates}
        if len(distinct) > 1:
            severity = "high" if field in ("doi", "year", "title") else "medium"
            conflicts.append({
                "field": field,
                "severity": severity,
                "values": [{"db": c["db"], "index": c["index"], "value": c["value"]} for c in candidates[:12]],
            })

    # Merge identifiers respecting source_priority and recording per-key provenance + conflicts
    identifiers = {}
    id_by_key_prov = {}
    id_values_by_key = {}
    for r in srcs_sorted:
        for k, v in r["identifiers"].items():
            id_values_by_key.setdefault(k, []).append({"db": r["db"], "index": r["index"], "value": v})
            if k not in identifiers:
                identifiers[k] = v
                id_by_key_prov[k] = {
                    "db": r["db"],
                    "index": r["index"],
                    "source_field": r["id_source_fields"].get(k, k),
                }
    for k, vals in id_values_by_key.items():
        if len({x["value"] for x in vals}) > 1 and not any(c["field"] == k for c in conflicts):
            conflicts.append({"field": f"identifier:{k}", "severity": "high", "values": vals[:12]})

    fields["identifiers"] = identifiers
    if identifiers:
        first_prov = next(iter(id_by_key_prov.values()))
        provenance["identifiers"] = {
            "db": first_prov["db"],
            "index": first_prov["index"],
            "by_key": id_by_key_prov,
        }
    else:
        provenance["identifiers"] = None

    # Non-mutating disambiguation for merged_from entry IDs
    raw_ids = [r["id"] for r in srcs_sorted]
    counts = {}
    for rid in raw_ids:
        counts[rid] = counts.get(rid, 0) + 1
    seen_dup = set()
    merged_from = []
    for r in srcs_sorted:
        rid = r["id"]
        if counts[rid] > 1:
            if rid in seen_dup:
                rid = f"{rid}#{r['db']}-{r['index']}"
            else:
                seen_dup.add(rid)
        merged_from.append({
            "db": r["db"],
            "index": r["index"],
            "id": rid,
            "query": r["query"],
            "source_field_map": r["source_field_map"],
            "raw_snippet": r["raw_snippet"],
        })

    retraction_signals = []
    is_retracted = False
    for r in srcs_sorted:
        if r["is_retracted"]:
            is_retracted = True
            for sig in r["retraction_signals"]:
                retraction_signals.append({"db": r["db"], "index": r["index"], "signal": sig})

    return {
        "id": base["id"],
        "merged_from": merged_from,
        "fields": {k: fields.get(k) for k in ("title", "authors", "year", "journal", "doi", "type", "abstract", "url", "identifiers")},
        "provenance": provenance,
        "conflicts": conflicts,
        "dedupe_evidence": [],
        "coverage_gaps": [],
        "single_source_only": len({m["db"] for m in merged_from}) == 1,
        "is_retracted": is_retracted,
        "retraction_signals": retraction_signals,
    }


def compute_coverage_analysis(sources_meta, records, merged_results, target_databases=None, query_audit=None):
    covered_dbs = [s["db"] for s in sources_meta if s["status"] == "ok" and s["records_kept"] > 0]
    covered_canonical = {canonical_db(d) for d in covered_dbs}
    missing_dbs = []
    for t in (target_databases or []):
        if canonical_db(t) not in covered_canonical:
            missing_dbs.append(t)

    db_contrib = {}
    for s in sources_meta:
        db = s["db"]
        db_contrib[db] = {
            "status": s["status"],
            "records_returned": s["records_returned"],
            "records_kept": s["records_kept"],
            "unique_papers_contributed": 0,
            "exclusive_single_db_papers": 0,
        }

    single_source_records = []
    pairwise_overlap = {}
    for m in merged_results:
        dbs = sorted({entry["db"] for entry in m["merged_from"]})
        for db in dbs:
            if db in db_contrib:
                db_contrib[db]["unique_papers_contributed"] += 1
        if len(dbs) == 1:
            only_db = dbs[0]
            if only_db in db_contrib:
                db_contrib[only_db]["exclusive_single_db_papers"] += 1
            single_source_records.append({"id": m["id"], "db": only_db, "title": m["fields"].get("title")})
        else:
            for i in range(len(dbs)):
                for j in range(i + 1, len(dbs)):
                    pair_key = f"{dbs[i]}<->{dbs[j]}"
                    pairwise_overlap[pair_key] = pairwise_overlap.get(pair_key, 0) + 1

    # Systematic missing fields per database and in merged set
    sys_missing_by_db = {}
    by_db_recs = {}
    for r in records:
        by_db_recs.setdefault(r["db"], []).append(r)
    for db, recs in by_db_recs.items():
        n = len(recs)
        missing_fields = []
        for f in CORE_FIELDS:
            miss = sum(1 for r in recs if r.get(f) in (None, "", []))
            if miss == n:
                missing_fields.append({"field": f, "missing_count": miss, "total": n, "rate": 1.0})
            elif miss / n >= 0.8:
                missing_fields.append({"field": f, "missing_count": miss, "total": n, "rate": round(miss / n, 3)})
        if missing_fields:
            sys_missing_by_db[db] = missing_fields

    sys_missing_merged = []
    if merged_results:
        n_m = len(merged_results)
        for f in CORE_FIELDS:
            miss = sum(1 for m in merged_results if m["fields"].get(f) in (None, "", []))
            if miss / n_m >= 0.5:
                sys_missing_merged.append({"field": f, "missing_count": miss, "total": n_m, "rate": round(miss / n_m, 3)})

    truncated = [q for q in (query_audit or []) if q.get("kind") == "pagination_truncated"]
    return {
        "target_databases": list(target_databases or []),
        "covered_databases": covered_dbs,
        "missing_databases": missing_dbs,
        "truncated_sources": truncated,
        "single_source_count": len(single_source_records),
        "single_source_records": single_source_records,
        "db_contribution": db_contrib,
        "pairwise_overlap": pairwise_overlap,
        "systematic_missing_by_db": sys_missing_by_db,
        "systematic_missing_merged": sys_missing_merged,
    }


def compute_reference_graph(records, merged_results, find_fn):
    """Build retained reference graph across records and identify snowball candidates."""
    id_by_doi = {}
    id_by_openalex = {}
    id_by_pmid = {}
    id_by_title = {}
    for m in merged_results:
        ids = m["fields"].get("identifiers") or {}
        if ids.get("doi"):
            id_by_doi[ids["doi"]] = m["id"]
        if ids.get("openalex"):
            id_by_openalex[ids["openalex"]] = m["id"]
        if ids.get("pmid"):
            id_by_pmid[ids["pmid"]] = m["id"]
        nt = norm_text(m["fields"].get("title"))
        if nt and len(nt) >= 12:
            id_by_title.setdefault(nt, m["id"])

    # Map record index -> merged id
    merged_id_by_group = {}
    for m in merged_results:
        for entry in m["merged_from"]:
            merged_id_by_group[(entry["db"], entry["index"])] = m["id"]

    internal_edges = []
    seen_edges = set()
    external_counts = {}
    external_meta = {}
    total_edges = 0
    for r in records:
        src_mid = merged_id_by_group.get((r["db"], r["index"]), r["id"])
        for ref in r.get("references") or []:
            nt_ref = norm_text(ref.get("title") or "")
            target_mid = (
                (ref.get("doi") and id_by_doi.get(ref["doi"]))
                or (ref.get("openalex") and id_by_openalex.get(ref["openalex"]))
                or (ref.get("pmid") and id_by_pmid.get(ref["pmid"]))
                or (nt_ref and id_by_title.get(nt_ref))
            )
            if target_mid and target_mid != src_mid:
                edge = (src_mid, target_mid)
                if edge not in seen_edges:
                    seen_edges.add(edge)
                    via = "doi" if ref.get("doi") and id_by_doi.get(ref["doi"]) else ("id" if (ref.get("openalex") or ref.get("pmid")) else "title")
                    internal_edges.append({"from": src_mid, "to": target_mid, "via": via})
                    total_edges += 1
            else:
                ext_key = ref.get("doi") or ref.get("openalex") or ref.get("pmid") or ref.get("arxiv") or norm_text(ref.get("title") or ref.get("raw") or "")
                if not ext_key:
                    continue
                total_edges += 1
                external_counts[ext_key] = external_counts.get(ext_key, 0) + 1
                external_meta.setdefault(ext_key, {"ref": ext_key, "title": ref.get("title") or None, "doi": ref.get("doi")})

    snowball = [
        {**external_meta[k], "cited_by_in_set": cnt}
        for k, cnt in sorted(external_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
    ]
    return {
        "nodes_in_set": len(merged_results),
        "edges_total": total_edges,
        "internal_edges": internal_edges,
        "snowball_candidates": snowball,
    }


def compute_incremental_state(case, merged_results):
    """Compare merged records against organizer-local incremental import state if provided."""
    inc = case.get("incremental_state") or case.get("import_state") or case.get("previous_state")
    known_ids = set()
    known_dois = set()
    checkpoint = None
    if isinstance(inc, dict):
        checkpoint = inc.get("checkpoint") or inc.get("batch_id") or inc.get("last_updated")
        for x in inc.get("known_ids") or inc.get("imported_ids") or []:
            known_ids.add(str(x))
        for x in inc.get("known_dois") or inc.get("imported_dois") or []:
            known_dois.add(str(x).casefold())
        for item in inc.get("records") or []:
            if isinstance(item, dict):
                if item.get("id"):
                    known_ids.add(str(item["id"]))
                if item.get("doi"):
                    known_dois.add(str(item["doi"]).casefold())
    elif isinstance(inc, list):
        for item in inc:
            if isinstance(item, str):
                known_ids.add(item)
            elif isinstance(item, dict) and item.get("id"):
                known_ids.add(str(item["id"]))

    if not inc and not case.get("existing_ids"):
        return None
    for x in (case.get("existing_ids") or []):
        known_ids.add(str(x))

    new_ids, updated_ids, unchanged_ids = [], [], []
    for m in merged_results:
        mid = str(m["id"])
        doi = str((m["fields"].get("doi") or "")).casefold()
        all_entry_ids = {str(e["id"]) for e in m["merged_from"]}
        matched = (mid in known_ids) or bool(all_entry_ids & known_ids) or (doi and doi in known_dois)
        if not matched:
            new_ids.append(mid)
        elif m["conflicts"] or len(m["merged_from"]) > 1:
            updated_ids.append(mid)
        else:
            unchanged_ids.append(mid)

    return {
        "checkpoint": checkpoint,
        "previously_known_count": len(known_ids) + len(known_dois),
        "new_count": len(new_ids),
        "updated_count": len(updated_ids),
        "unchanged_count": len(unchanged_ids),
        "new_ids": new_ids,
        "updated_ids": updated_ids,
        "unchanged_ids": unchanged_ids,
    }
