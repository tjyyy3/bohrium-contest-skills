#!/usr/bin/env python3
"""Single-entry offline pipeline & faceted search CLI for challenge-c050aaed."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from annotation_parser import extract_annotations
from contract_validator import extract_output_contract_specs, resolve_nested_path, validate_output
from doc_inventory import scan_inventory
from knowledge_synthesis import (
    build_cross_links,
    build_knowledge_cards,
    build_recovery_actions,
    build_search_index,
    build_thematic_synthesis,
    reconcile_cross_version_annotations,
    search_index,
)

SKILL_VERSION = "2.0.0"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_case_and_task(input_dir: Path) -> tuple[dict[str, Any], str]:
    case_data, task_text = {}, ""
    if (cp := input_dir / "case.json").exists():
        try:
            loaded = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                case_data = loaded
        except (OSError, json.JSONDecodeError):
            pass
    if (tp := input_dir / "task.md").exists():
        try:
            task_text = tp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    return case_data, task_text


def _find_case_id(case_data: dict[str, Any], input_dir: Path) -> str:
    boxes = [case_data] + [b for k in ("case", "metadata", "task", "workorder", "input") if isinstance((b := case_data.get(k)), dict)]
    for box in boxes:
        for k in ("case_id", "id", "task_id"):
            if isinstance(box.get(k), str) and box[k].strip():
                return box[k].strip()
    return input_dir.name or "unknown_case"


def _extract_queries(case_data: dict[str, Any], task_text: str, cli_queries: list[str]) -> list[dict[str, Any]]:
    queries, seen = [], set()
    def _add(item: Any) -> None:
        idx = len(queries) + 1
        if isinstance(item, str) and item.strip():
            qobj = {"question_id": f"Q{idx}", "query": item.strip()}
        elif isinstance(item, dict):
            qstr = str(item.get("query") or item.get("question") or item.get("prompt") or item.get("text") or "").strip()
            if not qstr and not any(item.get(k) for k in ("tag", "entity", "source", "color")):
                return
            qobj = {
                "question_id": str(item.get("question_id") or item.get("id") or f"Q{idx}"), "query": qstr,
                "tag": str(item.get("tag") or ""), "entity": str(item.get("entity") or ""),
                "source": str(item.get("source") or ""), "color": str(item.get("color") or ""),
                "annotation_type": str(item.get("annotation_type") or item.get("type") or ""),
                "time_from": str(item.get("time_from") or ""), "time_to": str(item.get("time_to") or ""),
            }
        else:
            return
        sig = (qobj["question_id"], qobj["query"])
        if sig not in seen:
            seen.add(sig)
            queries.append(qobj)

    boxes = [case_data] + [b for k in ("workorder", "task", "inputs", "input", "evaluation", "retrieval") if isinstance((b := case_data.get(k)), dict)]
    for box in boxes:
        for key in ("questions", "queries", "searches", "retrieval_queries", "search_tasks"):
            if isinstance(box.get(key), list):
                for it in box[key]:
                    _add(it)
    if not queries and task_text:
        in_q = False
        for line in task_text.splitlines():
            s = line.strip()
            if re.match(r"^#{1,4}\s*(?:questions|queries|searches|问题|检索)", s, re.IGNORECASE):
                in_q = True
                continue
            if in_q and s.startswith("#"):
                break
            if in_q and (mq := re.match(r"^(?:\d+[.)]|[-*])\s*(.+)$", s)):
                _add(mq.group(1).strip())
    for cq in cli_queries:
        queries.append({"question_id": f"CLI-Q{len(queries)+1}", "query": cq})
    return queries


def _answer_queries(queries: list[dict[str, Any]], idx_data: dict[str, Any], unread_boundaries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    unread_docs = {b["doc_id"]: b for b in unread_boundaries if b.get("unparsed_or_unread_units")}
    qres, ans = [], []
    for qs in queries:
        res = search_index(
            idx_data, query=qs.get("query", ""), tag=qs.get("tag", ""), entity=qs.get("entity", ""),
            source=qs.get("source", ""), color=qs.get("color", ""), annotation_type=qs.get("annotation_type", ""),
            time_from=qs.get("time_from", ""), time_to=qs.get("time_to", ""), top_k=8,
        )
        hits = res["hits"]
        if not hits:
            st = "unsupported"
            atxt = "No verified annotation or knowledge card in the supplied library supports this query. " + (
                "Some source documents have unread/unparsed boundaries." if unread_docs else "All readable files were searched."
            )
            cits, unc = [], "zero_recall: " + "; ".join(res["diagnostics"]["under_recall_suggestions"])
        else:
            low_c = any(h["verification_status"] != "anchored_verified" for h in hits)
            st = "partial_unread_boundary" if (low_c or unread_docs) else "supported"
            cits, snips = [], []
            for h in hits[:5]:
                a = h["provenance_anchors"][0]
                cits.append({
                    "card_id": h["card_id"], "annotation_id": a["annotation_id"], "doc_id": h["doc_id"],
                    "rel_path": h["rel_path"], "version_label": h["version_label"], "page": a["page"],
                    "line_start": a["line_start"], "line_end": a["line_end"], "verbatim_quote": a["verbatim_quote"],
                    "reader_commentary": a.get("reader_commentary", ""), "anchor_status": a["anchor_status"],
                })
                snips.append(f"[{h['card_id']} @ {h['rel_path']}] {h['structured_summary']}")
            atxt = " | ".join(snips)
            unc = "Includes legacy/unanchored hits or library has unread document boundaries." if st != "supported" else "All top hits carry verified source anchors."
        qres.append({"question_id": qs["question_id"], "query": qs.get("query", ""), "filters": res["filters"], "hits": hits, "diagnostics": res["diagnostics"]})
        ans.append({"question_id": qs["question_id"], "question": qs.get("query", ""), "status": st, "answer": atxt, "provenance_citations": cits, "uncertainty": unc})
    return qres, ans


def _bind_output_contract(res: dict[str, Any], case_data: dict[str, Any], idx_data: dict[str, Any], all_errors: list[dict[str, Any]]) -> dict[str, Any]:
    specs = extract_output_contract_specs(case_data)
    unreadable = [d for d in res["inventory"] if not d.get("readable")]
    aliases: dict[str, Any] = {
        "sources": res["inventory"], "file_inventory": res["inventory"], "files_inventory": res["inventory"],
        "document_inventory": res["inventory"], "documents": res["inventory"], "catalog": res["inventory"],
        "manifest": res["metadata"], "aliases": res["metadata"].get("aliases", {}), "color_legend": res["metadata"].get("color_legend", {}),
        "exact_duplicates": res["duplicates"], "duplicate_files": res["duplicates"], "deduplication": res["duplicates"],
        "versions": res["version_relations"], "version_graph": res["version_relations"], "version_history": res["version_relations"],
        "notes": res["knowledge_cards"], "reading_notes": res["knowledge_cards"], "structured_notes": res["knowledge_cards"], "cards": res["knowledge_cards"],
        "links": res["cross_links"], "relations": res["cross_links"], "knowledge_graph": res["cross_links"],
        "themes": res["thematic_synthesis"], "synthesis": res["thematic_synthesis"],
        "search_index": idx_data, "index": res["search_index_meta"], "search_results": res["query_results"],
        "retrieval_results": res["query_results"], "qa": res["answers"], "boundaries": res["unread_boundaries"],
        "skipped": unreadable, "skipped_files": unreadable, "failures": all_errors,
        "recovery": res["recovery_actions"], "recovery_plan": res["recovery_actions"],
        "limitations": res["uncertainty"], "uncertainties": res["uncertainty"],
        "methods": {"pipeline": "inventory -> parse -> reconcile -> cards -> link_and_conflict -> thematic_synthesis -> index -> validate", "skill_version": SKILL_VERSION},
        "trace": res["operations_log"], "audit_log": res["operations_log"], "change_log": res["operations_log"],
        "changes": res["operations_log"], "operations": res["operations_log"],
        "provenance": [{"card_id": c["card_id"], "anchors": c["provenance_anchors"]} for c in res["knowledge_cards"]],
    }
    defaults = {"array": [], "string": "not_applicable_in_supplied_input", "integer": 0, "number": 0.0, "boolean": False}
    bound = []
    for sp in specs:
        path, etype = sp["path"], sp["expected_type"].lower()
        bound.append(path)
        if resolve_nested_path(res, path)[0]:
            continue
        leaf = path.split(".")[-1]
        cand = res[leaf] if leaf in res else aliases.get(leaf, defaults.get(etype, {"status": "not_applicable_in_supplied_input"}))
        if etype == "array" and not isinstance(cand, list):
            cand = [cand] if cand else []
        elif etype == "object" and not isinstance(cand, dict):
            cand = {"items": cand}
        elif etype == "string" and not isinstance(cand, str):
            cand = json.dumps(cand, ensure_ascii=False, allow_nan=False)
        elif etype == "integer" and not (isinstance(cand, int) and not isinstance(cand, bool)):
            cand = len(cand) if isinstance(cand, (list, dict)) else 0
        elif etype == "number" and not (isinstance(cand, (int, float)) and not isinstance(cand, bool)):
            cand = float(len(cand)) if isinstance(cand, (list, dict)) else 0.0
        elif etype == "boolean" and not isinstance(cand, bool):
            cand = bool(cand)
        cur = res
        parts = path.split(".")
        for p in parts[:-1]:
            if p not in cur or not isinstance(cur[p], dict):
                cur[p] = {}
            cur = cur[p]
        cur[parts[-1]] = cand
    return {"contract_present": bool(specs), "bound_fields": bound}


def _render_cards_md(cards: list[dict[str, Any]]) -> str:
    lines = ["# Knowledge Cards", ""]
    if not cards:
        return "# Knowledge Cards\n\n_No knowledge cards were synthesized from the supplied inputs._\n"
    for c in cards:
        lines.extend([
            f"## {c['card_id']} — {c['title']}",
            f"- **Tag**: `{c['card_type']}` (secondary: `{c['secondary_tags']}`; user_tags: `{c['user_tags']}`; basis: `{c['tagging_basis']}`)",
            f"- **Source**: `{c['rel_path']}` (`{c['doc_id']}`, version `{c['version_label']}`, sha256 `{c['file_sha256'][:12]}...`, role `{c['content_role']}`)",
            f"- **Verification**: `{c['verification_status']}` | **Boundary**: {c['unread_boundary_note']}",
        ])
        if c["verbatim_quotes"]:
            lines.append("- **Verbatim Quotes**:")
            for q in c["verbatim_quotes"]:
                loc = f"p.{q['page']}" if q["page"] > 0 else f"L{q['line_start']}-{q['line_end']}"
                lines.append(f"  - `{q['annotation_id']}` ({q['rel_path']} {loc}, `{q['section_path']}`): \"{q['quote']}\"")
        if c["reader_commentary"]:
            lines.append("- **Reader Commentary**:")
            for rc in c["reader_commentary"]:
                lines.append(f"  - `{rc['annotation_id']}` (author `{rc['author']}`): {rc['commentary']}")
        lines.extend([f"- **Entities**: {', '.join(c['entities']) if c['entities'] else 'none'}", ""])
    return "\n".join(lines)


def _render_report_md(res: dict[str, Any]) -> str:
    s = res["summary"]
    lines = [
        f"# Reading Annotation & Knowledge Synthesis Report (`{res['case_id']}`)", "",
        f"- **Status**: `{res['status']}` | **Skill Version**: `{res['skill_version']}`",
        f"- **Files**: {s['total_files']} (reading: {s['reading_materials']}, readable: {s['readable_reading_materials']}, unreadable: {s['unreadable_reading_materials']})",
        f"- **Duplicates**: {s['exact_duplicate_groups']} | **Version Groups**: {s['version_groups']} | **Annotations**: {s['total_annotations']} | **Cards**: {s['total_knowledge_cards']} | **Themes**: {s['total_themes']}",
        f"- **Cross-Links**: {s['total_cross_links']} (suppressed: {s['suppressed_link_candidates']}) | **Conflicts**: {s['total_conflicts']} | **Recovery Actions**: {s['total_recovery_actions']}",
        "", "## 1. File Inventory & Version Governance", "",
    ]
    lines.extend(f"- `{d['doc_id']}` `{d['rel_path']}` | role=`{d['file_role']}` | status=`{d['format_status']}` | version=`{d.get('version_label', 'n/a')}` | sha256=`{d['sha256'][:12] if d['sha256'] else 'NONE'}`" for d in res["inventory"])
    lines.extend(["", "## 2. Duplicates & Version Relations", ""])
    if not res["duplicates"] and not res["version_relations"]:
        lines.append("- None detected.")
    lines.extend(f"- Exact duplicate (sha256 `{d['sha256'][:12]}`): canonical `{d['canonical_rel_path']}` <- `{d['duplicate_rel_paths']}`" for d in res["duplicates"])
    lines.extend(f"- `{vg['group_id']}` [{vg['relation_basis']}]: " + " -> ".join(f"{v['rel_path']} ({v['version_label']}, {v['role']})" for v in vg["versions"]) for vg in res["version_relations"])
    lines.extend(["", "## 3. Cross-Note Links, Thematic Synthesis & Conflicts", ""])
    lines.extend(f"- `{l['link_id']}` `{l['source_card_id']}` <-> `{l['target_card_id']}` [`{l['link_type']}`, conf={l['confidence']}]: {l['explanation']}" for l in res["cross_links"])
    lines.extend(f"- Theme `{t['theme_id']}` (**{t['theme']}**): cards={t['card_ids']}, conflicts={t['related_conflicts']}" for t in res["thematic_synthesis"])
    lines.extend(f"- **{c['conflict_id']}** (`{c['conflict_type']}`): {c['details']}" for c in res["conflicts"])
    lines.extend(["", "## 4. Unread Boundaries & Recovery Actions", ""])
    lines.extend(f"- Boundary `{b['rel_path']}`: coverage={b['coverage_ratio']}, unread={b['unparsed_or_unread_units']}, reason=`{b['boundary_reason']}`" for b in res["unread_boundaries"] if b["unparsed_or_unread_units"])
    lines.extend(f"- `{r['action_id']}` [{r['severity']}] `{r['target']}` (`{r['issue_type']}`): {r['recommended_recovery']}" for r in res["recovery_actions"])
    if res["answers"]:
        lines.extend(["", "## 5. Query Answers", ""])
        for a in res["answers"]:
            lines.extend([f"- **{a['question_id']}** (`{a['status']}`): {a['question']}", f"  - Answer: {a['answer']}", f"  - Uncertainty: {a['uncertainty']}"])
    v = res["validation"]
    lines.extend(["", "## 6. Validation Summary", "", f"- Passed: `{v['passed']}` ({v['n_pass']}/{v['n_checks']} passed, {v['n_fail']} failed)"])
    lines.extend(f"  - [{'PASS' if c['passed'] else 'FAIL'}] `{c['check']}`: {c['detail']}" for c in v["checks"])
    return "\n".join(lines) + "\n"


def run_pipeline(input_dir: Path, output_dir: Path, *, work_dir: Path | None = None, cli_queries: list[str] | None = None) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
    trace: list[dict[str, Any]] = []
    def log_step(step: str, detail: str, metrics: dict[str, Any] | None = None) -> None:
        trace.append({"seq": len(trace) + 1, "timestamp_utc": _utc_now(), "step": step, "detail": detail, "metrics": metrics or {}})

    case_data, task_text = _load_case_and_task(input_dir)
    case_id = _find_case_id(case_data, input_dir)
    log_step("load_case_and_task", f"Loaded case_id='{case_id}' from {input_dir}")

    inv_res = scan_inventory(input_dir)
    log_step("inventory_and_versions", "Completed inventory, hashing, probes, duplicate & version grouping.", {"total_files": len(inv_res["inventory"]), "duplicates": len(inv_res["exact_duplicates"]), "version_groups": len(inv_res["version_relations"])})

    parse_res = extract_annotations(input_dir, inv_res)
    log_step("extract_annotations", "Parsed multi-carrier materials with quote/commentary separation.", {"annotations": len(parse_res["annotations"]), "parse_errors": len(parse_res["errors"])})

    recons, ver_confs = reconcile_cross_version_annotations(
        parse_res["annotations"], inv_res["version_relations"], parse_res["doc_texts"],
        inventory=inv_res["inventory"], doc_page_texts=parse_res["doc_page_texts"], aliases=inv_res["metadata"].get("aliases", {}),
    )
    log_step("reconcile_versions_and_refs", "Reconciled legacy quotes and cross-checked external source references.", {"reconciliations": len(recons), "conflicts": len(ver_confs)})

    cards = build_knowledge_cards(parse_res["annotations"], parse_res["unread_boundaries"])
    links, suppressed, clm_confs = build_cross_links(cards, inv_res["inventory"])
    all_confs = inv_res["conflicts"] + ver_confs + clm_confs
    themes = build_thematic_synthesis(cards, all_confs)
    log_step("synthesize_and_link", "Built cards, explainable links, conflict records, and themes.", {"cards": len(cards), "links": len(links), "conflicts": len(all_confs), "themes": len(themes)})

    idx_data = build_search_index(cards, parse_res["annotations"], inv_res["inventory"], inv_res["metadata"])
    queries = _extract_queries(case_data, task_text, cli_queries or [])
    qres, ans = _answer_queries(queries, idx_data, parse_res["unread_boundaries"])
    log_step("index_and_retrieve", "Built offline alias-aware IDF index and answered queries.", {"indexed_cards": idx_data["total_entries"], "queries": len(queries)})

    rec_actions = build_recovery_actions(inv_res["inventory"], parse_res["unread_boundaries"], all_confs, parse_res["annotations"])
    all_errors = inv_res["errors"] + parse_res["errors"]
    rdocs = [d for d in inv_res["inventory"] if d["file_role"] == "reading_material" or (d["file_role"] == "admin_metadata" and d.get("has_embedded_annotations"))]
    readable = [d for d in rdocs if d["readable"]]
    unreadable = [d for d in rdocs if not d["readable"]]
    partial_b = [b for b in parse_res["unread_boundaries"] if b["unparsed_or_unread_units"]]
    status = "failed" if (not inv_res["inventory"] or not rdocs or not readable) else ("partial" if (unreadable or partial_b or all_errors) else "ok")

    unc = []
    if unreadable:
        unc.append(f"{len(unreadable)} reading material(s) could not be read: {[d['rel_path'] for d in unreadable]}")
    if partial_b:
        unc.append(f"{len(partial_b)} document(s) have partial unread/unparsed units.")
    if all_confs:
        unc.append(f"{len(all_confs)} conflict(s) detected and preserved without silent overwrite.")
    if not unc:
        unc.append("All readable documents parsed completely with verified provenance anchors.")

    res: dict[str, Any] = {
        "case_id": case_id, "status": status, "skill_version": SKILL_VERSION,
        "summary": {
            "total_files": len(inv_res["inventory"]), "reading_materials": len(rdocs),
            "readable_reading_materials": len(readable), "unreadable_reading_materials": len(unreadable),
            "exact_duplicate_groups": len(inv_res["exact_duplicates"]), "version_groups": len(inv_res["version_relations"]),
            "total_annotations": len(parse_res["annotations"]), "total_knowledge_cards": len(cards),
            "total_themes": len(themes), "total_cross_links": len(links),
            "suppressed_link_candidates": len(suppressed), "total_conflicts": len(all_confs),
            "total_recovery_actions": len(rec_actions),
        },
        "inventory": inv_res["inventory"], "metadata": inv_res["metadata"], "duplicates": inv_res["exact_duplicates"],
        "version_relations": inv_res["version_relations"], "version_reconciliations": recons,
        "annotations": parse_res["annotations"], "knowledge_cards": cards, "cross_links": links,
        "thematic_synthesis": themes, "suppressed_link_candidates": suppressed, "conflicts": all_confs,
        "search_index_meta": {"index_version": idx_data["index_version"], "total_entries": idx_data["total_entries"], "facet_counts": idx_data["facet_counts"], "index_file": "search_index.json"},
        "query_results": qres, "answers": ans, "unread_boundaries": parse_res["unread_boundaries"],
        "recovery_actions": rec_actions, "error_handling": all_errors, "errors": all_errors,
        "uncertainty": unc, "operations_log": trace,
        "reproduce": {"command": f"python3 -B -X utf8 /skills/weekly-skill/scripts/run_pipeline.py --input {input_dir} --output {output_dir}", "python_version": sys.version.split()[0], "deterministic_order": "sorted_lexicographical_rel_path"},
        "files": {"result_json": "result.json", "report_md": "report.md", "knowledge_cards_json": "knowledge_cards.json", "knowledge_cards_md": "knowledge_cards.md", "annotations_jsonl": "annotations.jsonl", "search_index_json": "search_index.json", "trace_jsonl": "trace.jsonl", "trace_md": "trace.md"},
        "validation": {},
    }
    res["output_contract_binding"] = _bind_output_contract(res, case_data, idx_data, all_errors)

    (output_dir / "knowledge_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    (output_dir / "knowledge_cards.md").write_text(_render_cards_md(cards), encoding="utf-8")
    with (output_dir / "annotations.jsonl").open("w", encoding="utf-8") as fh:
        for a in parse_res["annotations"]:
            fh.write(json.dumps(a, ensure_ascii=False, allow_nan=False) + "\n")
    (output_dir / "search_index.json").write_text(json.dumps(idx_data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")

    log_step("write_artifacts", "Wrote knowledge cards, annotations.jsonl, and search_index.json.")
    with (output_dir / "trace.jsonl").open("w", encoding="utf-8") as fh:
        for ev in trace:
            fh.write(json.dumps(ev, ensure_ascii=False, allow_nan=False) + "\n")
    (output_dir / "trace.md").write_text("\n".join(["# Execution Trace", ""] + [f"- `#{e['seq']}` [{e['timestamp_utc']}] **{e['step']}**: {e['detail']} `{json.dumps(e['metrics'], ensure_ascii=False, allow_nan=False)}`" for e in trace]) + "\n", encoding="utf-8")

    (output_dir / "report.md").write_text("# Pending validation\n", encoding="utf-8")
    res["validation"] = validate_output(output_dir, res, case_data=case_data, doc_texts=parse_res["doc_texts"], input_file_count=len(inv_res["inventory"]))
    (output_dir / "report.md").write_text(_render_report_md(res), encoding="utf-8")
    (output_dir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return res


def main() -> int:
    p = argparse.ArgumentParser(description="Run reading-annotation pipeline or query search_index.json.")
    p.add_argument("--input", default="")
    p.add_argument("--output", default="")
    p.add_argument("--work", default="")
    p.add_argument("--query", action="append", default=[])
    p.add_argument("--strict", action="store_true")
    p.add_argument("--search-index", default="")
    p.add_argument("--tag", default="")
    p.add_argument("--entity", default="")
    p.add_argument("--source", default="")
    p.add_argument("--color", default="")
    p.add_argument("--type", dest="annotation_type", default="")
    p.add_argument("--time-from", default="")
    p.add_argument("--time-to", default="")
    p.add_argument("--top-k", type=int, default=10)
    args = p.parse_args()

    if args.search_index:
        idx_data = json.loads(Path(args.search_index).read_text(encoding="utf-8"))
        res = search_index(idx_data, query=" ".join(args.query).strip(), tag=args.tag, entity=args.entity, source=args.source, color=args.color, annotation_type=args.annotation_type, time_from=args.time_from, time_to=args.time_to, top_k=args.top_k)
        print(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    if not args.input or not args.output:
        p.error("--input and --output are required unless --search-index is specified.")
    res = run_pipeline(Path(args.input), Path(args.output), work_dir=Path(args.work) if args.work else None, cli_queries=args.query)
    return 1 if (args.strict and (not res["validation"]["passed"] or res["status"] == "failed")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
