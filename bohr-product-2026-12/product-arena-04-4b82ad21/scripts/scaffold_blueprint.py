"""Step 3: Build route-grouped comparative matrix, gap derivation chains, and contribution alignment blueprint."""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path
from typing import Any

from common import append_trace, dump_json, load_json


def _format_authors_year(ref: dict[str, Any]) -> str:
    authors = ref.get("authors") or []
    year = ref.get("year")
    y_str = str(year) if year else "n.d."
    if not authors:
        return f"Unknown ({y_str})"
    first = authors[0].split(",")[0].strip()
    if len(authors) == 1:
        return f"{first}, {y_str}"
    if len(authors) == 2:
        second = authors[1].split(",")[0].strip()
        return f"{first} & {second}, {y_str}"
    return f"{first} et al., {y_str}"


def _build_default_groups(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group references by method_route rather than chronology."""
    by_route: dict[str, list[dict[str, Any]]] = {}
    for ref in refs:
        route = (ref.get("method_route") or "").strip() or "Uncategorized Route [INSUFFICIENT_CONTEXT]"
        by_route.setdefault(route, []).append(ref)

    groups: list[dict[str, Any]] = []
    for idx, (route_name, group_refs) in enumerate(by_route.items(), start=1):
        lims = [r["limitations"] for r in group_refs if r.get("limitations")]
        groups.append(
            {
                "route_id": f"R{idx}",
                "group_name": route_name,
                "comparison_dimensions": [
                    "problem_setting",
                    "method_route",
                    "data_and_eval_protocol",
                ],
                "ref_ids": [r["ref_id"] for r in group_refs],
                "tradeoff_synthesis": "",
                "shared_limitations": "; ".join(dict.fromkeys(lims)) if lims else "",
            }
        )
    return groups


def export_related_work_matrix_csv(
    groups: list[dict[str, Any]],
    refs_by_id: dict[str, dict[str, Any]],
    out_csv: Path,
) -> None:
    """Export human-auditable comparative related-work matrix CSV (no quoting issues)."""
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "route_id",
        "group_name",
        "ref_id",
        "authors_year",
        "problem_setting",
        "method_route",
        "data_and_eval_protocol",
        "core_conclusion",
        "applicability_conditions",
        "limitations",
        "source_locator",
    ]
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for grp in groups:
            rid = grp.get("route_id", "")
            gname = grp.get("group_name", "")
            for ref_id in grp.get("ref_ids") or []:
                ref = refs_by_id.get(ref_id)
                if not ref:
                    continue
                writer.writerow(
                    {
                        "route_id": rid,
                        "group_name": gname,
                        "ref_id": ref_id,
                        "authors_year": _format_authors_year(ref),
                        "problem_setting": ref.get("problem_setting") or "",
                        "method_route": ref.get("method_route") or gname,
                        "data_and_eval_protocol": ref.get("data_and_eval_protocol") or "",
                        "core_conclusion": ref.get("abstract_or_notes") or ref.get("title") or "",
                        "applicability_conditions": ref.get("applicability_conditions") or "",
                        "limitations": ref.get("limitations") or "",
                        "source_locator": ref.get("source_locator") or "",
                    }
                )


def build_blueprint(
    work_dir: Path,
    overrides_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble writing_blueprint.json and related_work_matrix.csv from ingested materials."""
    trace_path = work_dir / "trace.jsonl"
    catalog = load_json(work_dir / "literature_catalog.json")
    facts = load_json(work_dir / "manuscript_facts.json")
    refs: list[dict[str, Any]] = catalog.get("references") or []
    refs_by_id = {r["ref_id"]: r for r in refs}
    refs_by_key = {r["cite_key"]: r for r in refs}

    overrides: dict[str, Any] = {}
    if overrides_path and overrides_path.exists():
        loaded = load_json(overrides_path)
        if isinstance(loaded, dict):
            overrides = loaded

    def _resolve_ref_id(tok: str) -> str:
        if tok in refs_by_id:
            return tok
        if tok in refs_by_key:
            return refs_by_key[tok]["ref_id"]
        return tok

    # 1. Background lineage
    background_lineage = overrides.get("background_lineage") or []
    if not background_lineage and refs:
        key_ids = [r["ref_id"] for r in refs[:2]]
        background_lineage = [
            {
                "step": "lineage_context",
                "statement": f"Grounded in {len(refs)} ingested source(s); establish concrete domain evolution.",
                "ref_ids": key_ids,
                "evidence_type": "cited_fact",
            }
        ]

    # 2. Related work comparative groups
    if overrides.get("related_work_groups"):
        groups = overrides["related_work_groups"]
        for grp in groups:
            grp["ref_ids"] = [_resolve_ref_id(r) for r in (grp.get("ref_ids") or [])]
    else:
        groups = _build_default_groups(refs)

    # 3. Gap derivation chains
    if overrides.get("gap_derivation_chains"):
        gaps = overrides["gap_derivation_chains"]
        for g in gaps:
            g["derived_from_ref_ids"] = [_resolve_ref_id(r) for r in (g.get("derived_from_ref_ids") or [])]
    else:
        lim_refs = [r["ref_id"] for r in refs if r.get("limitations")]
        gaps = []
        if lim_refs:
            gaps.append(
                {
                    "gap_id": "GAP_1",
                    "limitation_type": "common_limitation",
                    "derived_from_ref_ids": lim_refs,
                    "evidence_summary": "; ".join(refs_by_id[rid]["limitations"] for rid in lim_refs if rid in refs_by_id),
                    "gap_statement": "Shared limitations documented in ingested literature require explicit reconciliation.",
                    "addressed_by_our_work": "",
                    "evidence_status": "source_grounded",
                }
            )
        elif refs:
            gaps.append(
                {
                    "gap_id": "GAP_1",
                    "limitation_type": "common_limitation",
                    "derived_from_ref_ids": [],
                    "evidence_summary": "",
                    "gap_statement": "[GAP_LACKS_EVIDENCE] No explicit limitations extracted from literature records yet.",
                    "addressed_by_our_work": "",
                    "evidence_status": "insufficient_evidence",
                }
            )

    # 4. Contribution alignment
    if overrides.get("contribution_alignment"):
        contribs = overrides["contribution_alignment"]
    else:
        contribs = []
        ft_ids = [ft["evidence_id"] for ft in (facts.get("figures_tables") or [])]
        meth_ids = [m["evidence_id"] for m in (facts.get("method_components") or [])]
        for idx, cn in enumerate(facts.get("contribution_notes") or [], start=1):
            contribs.append(
                {
                    "contrib_id": f"C{idx}",
                    "contribution_claim": cn.get("statement", ""),
                    "mapped_method_modules": meth_ids[:1],
                    "mapped_figures_tables": ft_ids[:1],
                    "mapped_metrics": [],
                    "scope_boundary": "Bounded to reported experimental conditions in manuscript_notes.",
                    "alignment_status": "aligned" if (meth_ids or ft_ids) else "unaligned",
                }
            )

    # 5. Citation coverage plan
    years = [r["year"] for r in refs if isinstance(r.get("year"), int)]
    max_year = max(years) if years else None
    key_works = [r["ref_id"] for r in refs if "key" in (r.get("role_tag") or "").lower()]
    rep_works = [r["ref_id"] for r in refs if "representative" in (r.get("role_tag") or "").lower()]
    recent_works = [
        r["ref_id"]
        for r in refs
        if "recent" in (r.get("role_tag") or "").lower()
        or (max_year is not None and isinstance(r.get("year"), int) and r["year"] >= max_year - 2)
    ]
    if not key_works and refs:
        key_works = [r["ref_id"] for r in refs[: min(2, len(refs))]]
    if not rep_works and refs:
        rep_works = [r["ref_id"] for r in refs]

    conflicts = overrides.get("conflicts") or []

    blueprint = {
        "case_id": catalog.get("case_id", "unknown_case"),
        "background_lineage": background_lineage,
        "related_work_groups": groups,
        "gap_derivation_chains": gaps,
        "contribution_alignment": contribs,
        "conflicts": conflicts,
        "citation_coverage_plan": {
            "total_catalog_refs": len(refs),
            "key_works": list(dict.fromkeys(key_works)),
            "representative_works": list(dict.fromkeys(rep_works)),
            "recent_works": list(dict.fromkeys(recent_works)),
        },
    }

    bp_path = work_dir / "writing_blueprint.json"
    csv_path = work_dir / "related_work_matrix.csv"
    dump_json(bp_path, blueprint)
    export_related_work_matrix_csv(groups, refs_by_id, csv_path)

    append_trace(
        trace_path,
        "blueprint",
        "scaffold_blueprint",
        {"overrides": str(overrides_path) if overrides_path else ""},
        "ok" if refs else "cannot_determine",
        f"Built blueprint with {len(groups)} route group(s), {len(gaps)} gap chain(s), {len(contribs)} contribution item(s).",
        artifacts=[str(bp_path), str(csv_path)],
    )
    return blueprint


def main() -> int:
    parser = argparse.ArgumentParser(description="Build structured writing blueprint and comparative matrix CSV.")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--overrides", default="", help="Optional JSON file with curated groups/gaps/contributions")
    args = parser.parse_args()

    ov = Path(args.overrides) if args.overrides else None
    bp = build_blueprint(Path(args.work_dir), ov)
    print(
        json.dumps(
            {
                "groups": len(bp["related_work_groups"]),
                "gaps": len(bp["gap_derivation_chains"]),
                "contributions": len(bp["contribution_alignment"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
