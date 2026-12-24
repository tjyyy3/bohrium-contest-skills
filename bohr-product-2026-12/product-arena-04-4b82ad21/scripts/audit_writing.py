"""Step 5: Deterministic 4-pillar academic auditor (立得住 / 分得清 / 说得实 / 对得上)."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from common import append_trace, dump_json, load_json, load_rules


def _add_issue(
    issues: list[dict[str, Any]],
    severity: str,
    pillar: str,
    code: str,
    locator: str,
    message: str,
) -> None:
    issues.append(
        {
            "severity": severity,
            "pillar": pillar,
            "code": code,
            "locator": locator,
            "message": message,
        }
    )


def _detect_mixed_citation_styles(text: str, declared_style: str) -> list[str]:
    """Detect mixed citation syntax inside prose."""
    has_numeric = bool(re.search(r"(?<!\w)\[\d+(?:\s*[-,]\s*\d+)*\]", text))
    has_author_year = bool(
        re.search(
            r"\([A-Z][A-Za-z\-']+(?:\s+et\s+al\.)?(?:\s*&\s*[A-Z][A-Za-z\-']+)?,\s*(?:19|20)\d{2}[a-z]?\)",
            text,
        )
    )
    has_latex = bool(re.search(r"\\cite[tp]?\{[^}]+\}", text))

    found: list[str] = []
    if has_numeric:
        found.append("numeric")
    if has_author_year:
        found.append("author_year")
    if has_latex:
        found.append("latex")

    if len(found) > 1:
        return found
    if declared_style == "author_year" and has_numeric:
        return ["author_year", "numeric"]
    if declared_style in ("ieee", "nature", "gb7714") and has_author_year:
        return [declared_style, "author_year"]
    if declared_style == "latex" and (has_numeric or has_author_year):
        return ["latex"] + [x for x in found if x != "latex"]
    return []


def run_four_pillar_audit(work_dir: Path) -> dict[str, Any]:
    """Audit rendered draft and blueprint across all four rubric pillars."""
    trace_path = work_dir / "trace.jsonl"
    rules = load_rules()
    inspection = load_json(work_dir / "case_inspection.json")
    catalog = load_json(work_dir / "literature_catalog.json")
    facts = load_json(work_dir / "manuscript_facts.json")
    blueprint = load_json(work_dir / "writing_blueprint.json")
    rendered = load_json(work_dir / "rendered_draft.json")
    claim_map = load_json(work_dir / "citation_claim_map.json")

    refs: list[dict[str, Any]] = catalog.get("references") or []
    refs_by_id = {r["ref_id"]: r for r in refs}
    sections = rendered.get("sections") or {}
    style = rendered.get("citation_style") or "ieee"
    issues: list[dict[str, Any]] = []

    # --- Pillar 1: 立得住 (Background Groundedness) ---
    bg_text = sections.get("research_background") or ""
    if not bg_text.strip():
        _add_issue(issues, "CRITICAL", "background", "MISSING_SECTION", "sections.research_background", "Research background section is empty.")
    else:
        for lang_key in ("zh", "en"):
            for pat_str in rules["cliche_background_patterns"][lang_key]:
                m = re.search(pat_str, bg_text, re.I)
                if m:
                    _add_issue(
                        issues,
                        "MAJOR",
                        "background",
                        "CLICHE_OPENING",
                        "sections.research_background",
                        f"Generic cliché opening detected ({m.group(0)!r}); replace with concrete problem lineage and bottleneck.",
                    )
        bg_cites = [c for c in claim_map if c["section"] == "research_background" and c.get("ref_ids")]
        if refs and not bg_cites:
            _add_issue(
                issues,
                "MAJOR",
                "background",
                "UNGROUNDED_BACKGROUND",
                "sections.research_background",
                "Research background contains no resolved literature citations.",
            )

    # --- Pillar 2: 分得清 (Related Work Grouping & Comparative Fidelity) ---
    rw_text = sections.get("related_work") or ""
    groups = blueprint.get("related_work_groups") or []
    if not rw_text.strip():
        _add_issue(issues, "CRITICAL", "related_work", "MISSING_SECTION", "sections.related_work", "Related work section is empty.")
    else:
        for lang_key in ("zh", "en"):
            for pat_str in rules["chronological_listing_cues"][lang_key]:
                if re.search(pat_str, rw_text, re.I | re.S):
                    _add_issue(
                        issues,
                        "MAJOR",
                        "related_work",
                        "CHRONOLOGICAL_LISTING",
                        "sections.related_work",
                        "Detected chronological/paper-by-paper listing pattern instead of route-based comparative synthesis.",
                    )
        has_comp = any(
            re.search(pat_str, rw_text, re.I)
            for lk in ("zh", "en")
            for pat_str in rules["comparative_discourse_cues"][lk]
        )
        if refs and not has_comp:
            _add_issue(
                issues,
                "MAJOR",
                "related_work",
                "MISSING_COMPARATIVE_ANALYSIS",
                "sections.related_work",
                "Related work lacks explicit trade-off, applicability condition, or limitation comparison cues.",
            )
    if len(refs) >= 3 and len(groups) < 2:
        _add_issue(
            issues,
            "MAJOR",
            "related_work",
            "INSUFFICIENT_ROUTE_GROUPING",
            "blueprint.related_work_groups",
            f"Only {len(groups)} route group(s) defined for {len(refs)} references; organize by competing method/problem routes.",
        )
    for grp in groups:
        if "Uncategorized Route" in (grp.get("group_name") or ""):
            _add_issue(
                issues,
                "MINOR",
                "related_work",
                "UNCATEGORIZED_ROUTE",
                f"blueprint.related_work_groups.{grp.get('route_id')}",
                "Group contains references without explicit method_route annotation.",
            )

    # --- Pillar 3: 说得实 (Gap Derivation & Epistemic Discipline) ---
    gap_text = sections.get("research_gap") or ""
    gaps = blueprint.get("gap_derivation_chains") or []
    if not gap_text.strip():
        _add_issue(issues, "CRITICAL", "research_gap", "MISSING_SECTION", "sections.research_gap", "Research gap section is empty.")
    if not gaps:
        _add_issue(issues, "CRITICAL", "research_gap", "MISSING_GAP_CHAIN", "blueprint.gap_derivation_chains", "No structured gap derivation chain defined.")
    for g in gaps:
        gid = g.get("gap_id", "GAP")
        derived = g.get("derived_from_ref_ids") or []
        estatus = g.get("evidence_status") or ""
        stmt = g.get("gap_statement") or ""
        invalid_refs = [r for r in derived if r not in refs_by_id]
        if invalid_refs:
            _add_issue(
                issues,
                "CRITICAL",
                "research_gap",
                "INVALID_GAP_REF",
                f"gap_derivation.{gid}",
                f"Gap references non-existent ref_id(s): {invalid_refs}",
            )
        if not derived and estatus != "author_judgment" and "[AUTHOR_JUDGMENT]" not in stmt:
            _add_issue(
                issues,
                "CRITICAL" if "[GAP_LACKS_EVIDENCE]" not in stmt else "MAJOR",
                "research_gap",
                "UNGROUNDED_GAP",
                f"gap_derivation.{gid}",
                "Research gap lacks derived_from_ref_ids and is not tagged [AUTHOR_JUDGMENT] or [GAP_LACKS_EVIDENCE].",
            )
        if not (g.get("addressed_by_our_work") or "").strip():
            _add_issue(
                issues,
                "MAJOR",
                "research_gap",
                "UNBRIDGED_GAP",
                f"gap_derivation.{gid}",
                "Gap does not specify how the current work addresses it (addressed_by_our_work is empty).",
            )

    # Check unresolved conflicts
    for cf in blueprint.get("conflicts") or []:
        if not (cf.get("condition_analysis") or "").strip():
            _add_issue(
                issues,
                "MAJOR",
                "research_gap",
                "UNRECONCILED_CONFLICT",
                f"conflicts.{cf.get('conflict_id', 'unknown')}",
                "Conflicting study conclusions lack operating-condition reconciliation.",
            )

    # --- Pillar 4: 对得上 (Contribution Alignment & Citation Verification) ---
    contrib_text = sections.get("contributions") or ""
    contribs = blueprint.get("contribution_alignment") or []
    if not contrib_text.strip():
        _add_issue(issues, "CRITICAL", "contributions", "MISSING_SECTION", "sections.contributions", "Contributions section is empty.")
    if not contribs:
        _add_issue(issues, "MAJOR", "contributions", "MISSING_CONTRIB_MAP", "blueprint.contribution_alignment", "No structured contribution-to-evidence alignment entries defined.")

    known_ft = {ft["evidence_id"] for ft in (facts.get("figures_tables") or [])}
    known_ft_labels = {ft["label"].lower() for ft in (facts.get("figures_tables") or [])}
    known_meth = {m["evidence_id"] for m in (facts.get("method_components") or [])}
    known_metrics = {m["evidence_id"] for m in (facts.get("quantitative_metrics") or [])}

    for c in contribs:
        cid = c.get("contrib_id", "C?")
        c_claim = c.get("contribution_claim") or ""
        m_mods = c.get("mapped_method_modules") or []
        m_ft = c.get("mapped_figures_tables") or []
        m_met = c.get("mapped_metrics") or []
        if not (m_mods or m_ft or m_met):
            _add_issue(
                issues,
                "CRITICAL",
                "contributions",
                "UNALIGNED_CONTRIBUTION",
                f"contribution_alignment.{cid}",
                f"[UNALIGNED_CONTRIBUTION] Contribution {cid} has no mapped method module, figure/table, or metric.",
            )
        # Check referenced figures/tables exist in manuscript facts when facts were extracted
        if known_ft:
            for ft_ref in m_ft:
                if ft_ref not in known_ft and ft_ref.lower() not in known_ft_labels:
                    _add_issue(
                        issues,
                        "MAJOR",
                        "contributions",
                        "MISSING_FIGURE_EVIDENCE",
                        f"contribution_alignment.{cid}",
                        f"Mapped figure/table anchor {ft_ref!r} not found in ingested manuscript_facts.",
                    )
        for lk in ("zh", "en"):
            for pat_str in rules["overclaiming_patterns"][lk]:
                m = re.search(pat_str, c_claim, re.I)
                if m:
                    _add_issue(
                        issues,
                        "MAJOR",
                        "contributions",
                        "OVERCLAIMING_CONTRIBUTION",
                        f"contribution_alignment.{cid}",
                        f"Overclaiming phrase {m.group(0)!r} in {cid}; qualify with concrete scope boundary.",
                    )

    for lk in ("zh", "en"):
        for pat_str in rules["overclaiming_patterns"][lk]:
            m = re.search(pat_str, contrib_text, re.I)
            if m:
                _add_issue(
                    issues,
                    "MAJOR",
                    "contributions",
                    "OVERCLAIMING_PROSE",
                    "sections.contributions",
                    f"Overclaiming phrase {m.group(0)!r} in contributions prose.",
                )

    # Citation verification & metadata audit
    for uc in rendered.get("unresolved_citations") or []:
        _add_issue(
            issues,
            "CRITICAL",
            "citations",
            "UNVERIFIED_CITATION",
            f"sections.{uc.get('section')}",
            f"[UNVERIFIED_CITATION] Inline citation key {uc.get('token')!r} does not exist in literature catalog.",
        )

    full_prose = "\n".join(sections.values())
    mixed = _detect_mixed_citation_styles(full_prose, style)
    if mixed:
        _add_issue(
            issues,
            "MAJOR",
            "citations",
            "MIXED_CITATION_STYLE",
            "sections",
            f"Mixed citation formats detected in prose: {mixed} (declared style: {style}).",
        )

    # Check raw numeric citations [99] or author-year (Ghost, 2099) left directly in prose bypassing [CITE:...]
    if style in ("ieee", "nature", "gb7714"):
        max_num = len(rendered.get("cited_ref_ids") or [])
        for nm in re.finditer(r"\[(\d+)\]", full_prose):
            val = int(nm.group(1))
            if val < 1 or val > max_num:
                _add_issue(
                    issues,
                    "CRITICAL",
                    "citations",
                    "UNVERIFIED_NUMERIC_CITATION",
                    "sections",
                    f"[UNVERIFIED_CITATION] Numeric citation [{val}] exceeds rendered bibliography size ({max_num}).",
                )
    elif style == "author_year":
        known_last_names = {
            a.split(",")[0].split()[-1].lower()
            for r in refs
            for a in (r.get("authors") or [])
            if a.strip()
        }
        known_years = {str(r["year"]) for r in refs if r.get("year")}
        for am in re.finditer(r"\(([A-Z][A-Za-z\-']+)(?:\s+et\s+al\.)?(?:\s*&\s*[A-Z][A-Za-z\-']+)?,\s*((?:19|20)\d{2})[a-z]?\)", full_prose):
            lname, yr = am.group(1).lower(), am.group(2)
            if lname not in known_last_names or yr not in known_years:
                _add_issue(
                    issues,
                    "CRITICAL",
                    "citations",
                    "UNVERIFIED_AUTHOR_YEAR_CITATION",
                    "sections",
                    f"[UNVERIFIED_CITATION] Citation ({am.group(1)}, {yr}) does not match any cataloged author/year.",
                )

    partial_meta_refs = [r["ref_id"] for r in refs if r.get("metadata_completeness") != "complete"]
    for rid in partial_meta_refs:
        r = refs_by_id[rid]
        _add_issue(
            issues,
            "MAJOR",
            "citations",
            "MISSING_METADATA",
            f"catalog.{rid}",
            f"[MISSING_METADATA] Reference {rid} ({r['cite_key']}) missing fields: {r.get('missing_metadata_fields')}",
        )

    cited_set = set(rendered.get("cited_ref_ids") or [])
    orphan_refs = [r["ref_id"] for r in refs if r["ref_id"] not in cited_set]
    if orphan_refs:
        _add_issue(
            issues,
            "MINOR",
            "citations",
            "ORPHAN_REFERENCES",
            "literature_catalog",
            f"{len(orphan_refs)} catalog reference(s) not cited in draft: {orphan_refs}",
        )

    if catalog.get("empty_literature_base"):
        _add_issue(
            issues,
            "CRITICAL",
            "citations",
            "EMPTY_LITERATURE_BASE",
            "literature_catalog",
            "[EMPTY_LITERATURE_BASE] No reference materials available; cannot verify literature claims.",
        )

    if not (inspection.get("preferences") or {}).get("citation_style_known", True):
        _add_issue(
            issues,
            "MINOR",
            "citations",
            "UNKNOWN_CITATION_STYLE",
            "case.preferences",
            "[UNKNOWN_CITATION_STYLE] Target journal style unspecified/unknown; defaulted to IEEE numeric.",
        )

    # Metrics & status recommendation
    crit = sum(1 for i in issues if i["severity"] == "CRITICAL")
    maj = sum(1 for i in issues if i["severity"] == "MAJOR")
    min_c = sum(1 for i in issues if i["severity"] == "MINOR")

    citation_coverage = round(len(cited_set) / len(refs), 4) if refs else 0.0
    total_claims = len(claim_map)
    resolved_claims = sum(1 for c in claim_map if not c.get("unresolved_cite_keys"))
    claim_trace_rate = round(resolved_claims / total_claims, 4) if total_claims else 0.0
    aligned_contribs = sum(1 for c in contribs if (c.get("mapped_method_modules") or c.get("mapped_figures_tables") or c.get("mapped_metrics")))
    contrib_align_rate = round(aligned_contribs / len(contribs), 4) if contribs else 0.0
    grounded_gaps = sum(1 for g in gaps if g.get("derived_from_ref_ids") or "[AUTHOR_JUDGMENT]" in (g.get("gap_statement") or ""))
    gap_ground_rate = round(grounded_gaps / len(gaps), 4) if gaps else 0.0

    # Pillar scores (deterministic 0-25 each -> 100 total)
    def _pillar_score(pillar_names: tuple[str, ...]) -> float:
        p_issues = [i for i in issues if i["pillar"] in pillar_names]
        penalty = sum(15.0 if i["severity"] == "CRITICAL" else (6.0 if i["severity"] == "MAJOR" else 2.0) for i in p_issues)
        return max(0.0, round(25.0 - penalty, 2))

    pillar_scores = {
        "background_groundedness": _pillar_score(("background",)),
        "related_work_comparability": _pillar_score(("related_work",)),
        "gap_epistemic_validity": _pillar_score(("research_gap",)),
        "contribution_and_citation_integrity": _pillar_score(("contributions", "citations")),
    }
    overall_score = round(sum(pillar_scores.values()), 2)

    if catalog.get("empty_literature_base") and not bg_text.strip():
        rec_status = "cannot_determine"
    elif catalog.get("empty_literature_base"):
        rec_status = "cannot_determine"
    elif crit > 0 or maj > 0:
        rec_status = "partial"
    else:
        rec_status = "ok"

    report = {
        "case_id": catalog.get("case_id", "unknown_case"),
        "passed": crit == 0 and maj == 0,
        "recommended_status": rec_status,
        "overall_audit_score": overall_score,
        "pillar_scores": pillar_scores,
        "counts": {"critical": crit, "major": maj, "minor": min_c},
        "metrics": {
            "citation_coverage_rate": citation_coverage,
            "claim_trace_rate": claim_trace_rate,
            "contribution_alignment_rate": contrib_align_rate,
            "gap_grounded_rate": gap_ground_rate,
            "route_groups_count": len(groups),
            "orphan_references": orphan_refs,
            "partial_metadata_refs": partial_meta_refs,
        },
        "issues": issues,
    }

    # Write review_checklist.md
    cl_lines = [
        f"# Human Review & Verification Checklist (`{report['case_id']}`)",
        "",
        f"- **Audit Verdict**: `{'PASS' if report['passed'] else 'NEEDS_ATTENTION'}` (Recommended Status: `{rec_status}`)",
        f"- **Audit Score**: `{overall_score} / 100` (`CRITICAL={crit}`, `MAJOR={maj}`, `MINOR={min_c}`)",
        f"- **Coverage & Alignment**: citation_coverage=`{citation_coverage:.2%}`, claim_trace=`{claim_trace_rate:.2%}`, contrib_align=`{contrib_align_rate:.2%}`, gap_grounded=`{gap_ground_rate:.2%}`",
        "",
        "## Prioritized Action Items",
    ]
    if issues:
        for sev in ("CRITICAL", "MAJOR", "MINOR"):
            sev_items = [i for i in issues if i["severity"] == sev]
            if sev_items:
                cl_lines.append(f"### {sev}")
                for it in sev_items:
                    cl_lines.append(f"- **[{it['code']}]** (`{it['locator']}`): {it['message']}")
                cl_lines.append("")
    else:
        cl_lines.append("- No issues detected across the four rubric pillars.")

    audit_path = work_dir / "audit_report.json"
    checklist_path = work_dir / "review_checklist.md"
    dump_json(audit_path, report)
    checklist_path.write_text("\n".join(cl_lines) + "\n", encoding="utf-8")

    append_trace(
        trace_path,
        "audit",
        "run_four_pillar_audit",
        {},
        rec_status,
        f"Audit score={overall_score}/100, critical={crit}, major={maj}, minor={min_c}",
        artifacts=[str(audit_path), str(checklist_path)],
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 4-pillar academic writing & citation audit.")
    parser.add_argument("--work-dir", required=True)
    args = parser.parse_args()

    rep = run_four_pillar_audit(Path(args.work_dir))
    print(json.dumps({"passed": rep["passed"], "score": rep["overall_audit_score"], "counts": rep["counts"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
