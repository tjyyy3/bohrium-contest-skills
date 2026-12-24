"""Step 4: Render citation-anchored draft sections into clean editable Markdown/LaTeX and provenance maps."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from common import append_trace, dump_json, load_json, normalize_ws, split_sentences

CITE_TAG_PAT = re.compile(r"\[CITE:([^\]]+)\]")
EVID_TAG_PAT = re.compile(r"\[EVID:([^\]]+)\]")


def _author_year_label(ref: dict[str, Any]) -> str:
    authors = ref.get("authors") or []
    year = ref.get("year")
    y_str = str(year) if year else "n.d."
    if not authors:
        return f"Unknown, {y_str}"
    first = authors[0].split(",")[0].strip()
    if len(authors) == 1:
        return f"{first}, {y_str}"
    if len(authors) == 2:
        second = authors[1].split(",")[0].strip()
        return f"{first} & {second}, {y_str}"
    return f"{first} et al., {y_str}"


def _compress_numeric_runs(nums: list[int]) -> str:
    ordered = sorted(set(nums))
    if not ordered:
        return ""
    ranges: list[str] = []
    start = prev = ordered[0]
    for n in ordered[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append(f"{start}-{prev}" if prev - start >= 2 else (", ".join(str(x) for x in range(start, prev + 1))))
            start = prev = n
    ranges.append(f"{start}-{prev}" if prev - start >= 2 else (", ".join(str(x) for x in range(start, prev + 1))))
    return ", ".join(ranges)


def _format_bib_entry(ref: dict[str, Any], style: str, num_idx: int | None = None) -> str:
    authors = ", ".join(ref.get("authors") or []) or "[MISSING_METADATA: authors]"
    year = str(ref.get("year") or "[MISSING_METADATA: year]")
    title = ref.get("title") or "[MISSING_METADATA: title]"
    venue = ref.get("venue") or "[MISSING_METADATA: venue]"
    doi = f" {ref['doi_or_url']}" if ref.get("doi_or_url") else ""
    if style in ("ieee", "nature", "gb7714", "unknown"):
        prefix = f"[{num_idx}] " if num_idx is not None else f"[{ref['ref_id']}] "
        return f"{prefix}{authors} ({year}). {title}. {venue}.{doi}".strip()
    if style == "author_year":
        return f"- {authors} ({year}). {title}. *{venue}*.{doi}".strip()
    if style == "latex":
        return f"\\bibitem{{{ref['cite_key']}}} {authors}, ``{title},'' \\emph{{{venue}}}, {year}.{doi}".strip()
    return f"[{ref['ref_id']}] {authors} ({year}). {title}. {venue}."


def render_draft_artifacts(
    work_dir: Path,
    draft_path: Path,
    citation_style_override: str = "",
) -> dict[str, Any]:
    """Render anchored sections into clean deliverable text and structured provenance tables."""
    trace_path = work_dir / "trace.jsonl"
    inspection = load_json(work_dir / "case_inspection.json")
    catalog = load_json(work_dir / "literature_catalog.json")
    blueprint = load_json(work_dir / "writing_blueprint.json")
    draft_raw = load_json(draft_path)

    prefs = inspection.get("preferences") or {}
    style = (citation_style_override or prefs.get("citation_style") or "ieee").lower()
    if style not in ("ieee", "author_year", "nature", "latex", "gb7714"):
        style = "ieee"

    lang = prefs.get("target_language") or "zh"
    output_format = prefs.get("output_format") or ("latex" if style == "latex" else "markdown")

    refs: list[dict[str, Any]] = catalog.get("references") or []
    lookup: dict[str, dict[str, Any]] = {}
    for r in refs:
        lookup[r["ref_id"]] = r
        lookup[r["cite_key"]] = r
        for al in r.get("aliases") or []:
            lookup[al] = r

    sections_in: dict[str, str] = draft_raw.get("sections") or {}
    section_order = ["research_background", "related_work", "research_gap", "contributions"]

    appearance_order: dict[str, int] = {}
    unresolved_citations: list[dict[str, Any]] = []
    claim_map: list[dict[str, Any]] = []
    rendered_sections: dict[str, str] = {}

    def _resolve_token(raw_tok: str) -> list[dict[str, Any] | str]:
        keys = [k.strip() for k in re.split(r"[,\s;]+", raw_tok) if k.strip()]
        out: list[dict[str, Any] | str] = []
        for k in keys:
            if k in lookup:
                ref = lookup[k]
                if ref["ref_id"] not in appearance_order:
                    appearance_order[ref["ref_id"]] = len(appearance_order) + 1
                out.append(ref)
            else:
                out.append(k)
        return out

    def _replace_cite(match: re.Match[str], sec_name: str) -> str:
        resolved = _resolve_token(match.group(1))
        good_refs = [x for x in resolved if isinstance(x, dict)]
        bad_keys = [x for x in resolved if isinstance(x, str)]
        for bk in bad_keys:
            unresolved_citations.append({"section": sec_name, "token": bk})

        parts: list[str] = []
        if good_refs:
            if style in ("ieee", "nature", "gb7714"):
                nums = [appearance_order[r["ref_id"]] for r in good_refs]
                parts.append(f"[{_compress_numeric_runs(nums)}]")
            elif style == "author_year":
                labels = [_author_year_label(r) for r in good_refs]
                parts.append(f"({'; '.join(labels)})")
            elif style == "latex":
                keys = [r["cite_key"] for r in good_refs]
                parts.append(f"\\cite{{{','.join(keys)}}}")
        if bad_keys:
            parts.append(" ".join(f"[UNVERIFIED_CITATION:{bk}]" for bk in bad_keys))
        return " ".join(parts)

    for sec_name in section_order:
        raw_text = str(sections_in.get(sec_name) or "").strip()
        if not raw_text:
            rendered_sections[sec_name] = ""
            continue

        for sent_idx, sent in enumerate(split_sentences(raw_text), start=1):
            cite_tokens: list[str] = []
            for cm in CITE_TAG_PAT.finditer(sent):
                cite_tokens.extend([k.strip() for k in re.split(r"[,\s;]+", cm.group(1)) if k.strip()])
            evid_tokens: list[str] = []
            for em in EVID_TAG_PAT.finditer(sent):
                evid_tokens.extend([k.strip() for k in re.split(r"[,\s;]+", em.group(1)) if k.strip()])

            resolved_ref_ids: list[str] = []
            unresolved_toks: list[str] = []
            locators: list[str] = []
            for tk in cite_tokens:
                if tk in lookup:
                    r = lookup[tk]
                    resolved_ref_ids.append(r["ref_id"])
                    locators.append(r["source_locator"])
                else:
                    unresolved_toks.append(tk)

            clean_sent = CITE_TAG_PAT.sub(lambda m: _replace_cite(m, sec_name), sent)
            clean_sent = normalize_ws(EVID_TAG_PAT.sub("", clean_sent))
            if cite_tokens or evid_tokens or sec_name in ("research_gap", "contributions"):
                claim_map.append(
                    {
                        "claim_id": f"{sec_name[:4].upper()}_{sent_idx:03d}",
                        "section": sec_name,
                        "sentence": clean_sent,
                        "ref_ids": list(dict.fromkeys(resolved_ref_ids)),
                        "unresolved_cite_keys": unresolved_toks,
                        "evidence_ids": list(dict.fromkeys(evid_tokens)),
                        "source_locators": list(dict.fromkeys(locators)),
                    }
                )

        # Render full section preserving paragraph breaks
        paras = [p.strip() for p in re.split(r"\n\s*\n", raw_text) if p.strip()]
        rendered_paras: list[str] = []
        for p in paras:
            rp = CITE_TAG_PAT.sub(lambda m: _replace_cite(m, sec_name), p)
            rp = EVID_TAG_PAT.sub("", rp)
            rp = re.sub(r"[ \t]+", " ", rp).strip()
            rp = re.sub(r"\s+([,.;:!?。，；：！？])", r"\1", rp)
            rendered_paras.append(rp)
        rendered_sections[sec_name] = "\n\n".join(rendered_paras)

    # Assemble bibliography block
    ordered_refs: list[tuple[int, dict[str, Any]]] = []
    if style in ("ieee", "nature", "gb7714"):
        by_num = sorted(appearance_order.items(), key=lambda kv: kv[1])
        for rid, num in by_num:
            ordered_refs.append((num, lookup[rid]))
    else:
        for idx, rid in enumerate(appearance_order.keys(), start=1):
            ordered_refs.append((idx, lookup[rid]))

    bib_lines = [_format_bib_entry(r, style, num if style in ("ieee", "nature", "gb7714") else None) for num, r in ordered_refs]

    # Build clean Markdown or LaTeX full text
    if lang == "zh":
        headings = {
            "research_background": "## 1. 引言：研究背景",
            "related_work": "## 2. 相关工作",
            "research_gap": "## 3. 研究空白与本文切入点",
            "contributions": "## 4. 本文主要贡献",
            "references": "## 参考文献",
        }
    else:
        headings = {
            "research_background": "## 1. Introduction: Research Background",
            "related_work": "## 2. Related Work",
            "research_gap": "## 3. Research Gap and Motivation",
            "contributions": "## 4. Main Contributions",
            "references": "## References",
        }

    md_parts: list[str] = []
    for sec_name in section_order:
        if rendered_sections.get(sec_name):
            md_parts.append(headings[sec_name])
            md_parts.append(rendered_sections[sec_name])
    if bib_lines:
        md_parts.append(headings["references"])
        md_parts.extend(bib_lines)
    full_text_md = "\n\n".join(md_parts).strip() + "\n"

    full_text_tex = ""
    if output_format == "latex":
        tex_parts = [
            "\\section{Introduction}",
            rendered_sections.get("research_background", ""),
            rendered_sections.get("research_gap", ""),
            rendered_sections.get("contributions", ""),
            "\\section{Related Work}",
            rendered_sections.get("related_work", ""),
        ]
        if bib_lines:
            tex_parts.append("\\begin{thebibliography}{99}")
            tex_parts.extend(bib_lines)
            tex_parts.append("\\end{thebibliography}")
        full_text_tex = "\n\n".join(p for p in tex_parts if p).strip() + "\n"

    change_records = draft_raw.get("change_records") or []
    rendered_payload = {
        "case_id": catalog.get("case_id", "unknown_case"),
        "language": lang,
        "citation_style": style,
        "output_format": output_format,
        "sections": rendered_sections,
        "raw_draft_sections": sections_in,
        "references_rendered": bib_lines,
        "cited_ref_ids": list(appearance_order.keys()),
        "unresolved_citations": unresolved_citations,
        "full_text_md": full_text_md,
        "full_text_tex": full_text_tex,
        "change_records": change_records,
    }

    dump_json(work_dir / "rendered_draft.json", rendered_payload)
    dump_json(work_dir / "citation_claim_map.json", claim_map)
    dump_json(work_dir / "gap_derivation.json", blueprint.get("gap_derivation_chains") or [])
    dump_json(work_dir / "contribution_alignment.json", blueprint.get("contribution_alignment") or [])
    (work_dir / "intro_and_related_work.md").write_text(full_text_md, encoding="utf-8")
    if full_text_tex:
        (work_dir / "intro_and_related_work.tex").write_text(full_text_tex, encoding="utf-8")

    append_trace(
        trace_path,
        "render",
        "render_draft_artifacts",
        {"draft_path": str(draft_path), "style": style},
        "ok" if not unresolved_citations else "partial",
        f"Rendered {len(claim_map)} mapped claims, {len(appearance_order)} cited ref(s), {len(unresolved_citations)} unresolved citation(s).",
        artifacts=[str(work_dir / "rendered_draft.json"), str(work_dir / "citation_claim_map.json")],
    )
    return rendered_payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Render anchored draft sections into formatted deliverable and provenance map.")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--draft", required=True, help="Path to draft_sections.json")
    parser.add_argument("--style", default="", help="Optional citation style override")
    args = parser.parse_args()

    res = render_draft_artifacts(Path(args.work_dir), Path(args.draft), args.style)
    print(
        json.dumps(
            {
                "cited_refs": len(res["cited_ref_ids"]),
                "unresolved_citations": len(res["unresolved_citations"]),
                "style": res["citation_style"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
