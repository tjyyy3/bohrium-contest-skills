#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic citation & claim verification.

Input JSON: {case_id, version, text, claims[], references[], sources[]}
- claims: id, paragraph, sentence_index, sentence, cited_refs[], claim_type,
  source_ids[]
- references: id, title, authors, year, doi, pmid, retracted
- sources: id, quote, claim_ids[], relation (supports|partial|contradicts|background)
- dimension_reviews (optional): dimension, note -- a class the Agent reviewed by
  reading; it is listed under dimensions_checked only together with its note

Citation support is classified four ways for every reviewed claim:
full / partial / none / undeterminable.  "partial" means the source supports
only part of the conclusion; it is reported with its own judgement
`partial_support` and is never merged with "none" (no support).  A fully
supporting source keeps the claim "full" even when partial sources are also
cited; supporting and contradicting sources together are "undeterminable".

dimensions_checked is derived from the checks actually run with the material
at hand plus the recorded dimension_reviews; claim_type labels alone never
count as a review.  The classes not examined are listed with a reason.

Outputs result.json fields with findings/coverage/summary and evidence; honest
unverifiable and partial status when material is missing.
"""
import argparse
import json
import os
import sys

JUDGEMENTS = ("factual_error", "partial_support", "insufficient_evidence", "compliance_issue", "suggestion", "unverifiable")
TYPES = ("factual", "citation_support", "method", "statistics", "argument", "ethics")
SUPPORT_LEVELS = ("full", "partial", "none", "undeterminable")
PARTIAL_RELATIONS = ("partial", "partially_supports", "partially supports", "partial_support", "部分支持")
UNCITED_TYPES = ("citation_support", "factual", "statistics")


def _relation(s):
    return str(s.get("relation") or "").strip().lower()


def _ids(items):
    return [str(s.get("id")) for s in items]


def _ref_retracted(ref):
    if not isinstance(ref, dict):
        return False
    v = ref.get("retracted", ref.get("retraction"))
    if isinstance(v, dict):
        v = v.get("status") or v.get("retracted") or ("yes" if (v.get("date") or v.get("reason") or v.get("notice")) else "")
    if v is True or v == 1 or str(v).strip().lower() in ("true", "yes", "y", "retracted", "已撤稿"):
        return True
    return "retract" in str(ref.get("reason") or "").lower()


def build(cfg, material_id="case.json"):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    case_id = cfg.get("case_id") or "unknown"
    claims = cfg.get("claims") if isinstance(cfg.get("claims"), list) else []
    refs = {}
    for r in (cfg.get("references") if isinstance(cfg.get("references"), list) else []):
        if isinstance(r, dict) and r.get("id") is not None:
            refs[str(r.get("id"))] = r
    sources = []
    for s in (cfg.get("sources") if isinstance(cfg.get("sources"), list) else []):
        if isinstance(s, dict) and s.get("id") is not None:
            sources.append(s)
    text = cfg.get("text") if isinstance(cfg.get("text"), str) else ""
    has_refs = bool(refs)
    has_sources = bool(sources)
    retraction_info = any(("retracted" in r or "retraction" in r or "retract" in str(r.get("reason") or "").lower())
                          for r in refs.values())
    findings = []
    uncertainties = []
    assessments = []
    reviewed = 0
    support_counts = {level: 0 for level in SUPPORT_LEVELS}
    # A class the Agent reviewed by reading counts only when the run records a
    # note for it; a claim_type label alone is never treated as a review.
    reviews = []
    for entry in (cfg.get("dimension_reviews") if isinstance(cfg.get("dimension_reviews"), list) else []):
        if not isinstance(entry, dict):
            continue
        dim = str(entry.get("dimension") or "").strip().lower()
        note = str(entry.get("note") or entry.get("evidence") or "").strip()
        if dim not in TYPES:
            uncertainties.append("dimension_reviews: 未知 dimension=%r，已忽略" % (entry.get("dimension"),))
        elif not note:
            uncertainties.append("dimension_reviews: %s 缺少 note，未计入已检查维度" % dim)
        else:
            reviews.append({"dimension": dim, "note": note})
    reviewed_dims = set(r["dimension"] for r in reviews)

    def add(claim, judgement, severity, typ, suggestion, ev, support_level):
        findings.append({
            "id": "F%d" % (len(findings) + 1),
            "claim_id": str(claim.get("id") or ""),
            "location": {"paragraph": claim.get("paragraph", 0), "sentence": claim.get("sentence_index", 0),
                         "char_offset": _offset(text, claim.get("sentence") or "")},
            "quote": claim.get("sentence") or "",
            "judgement": judgement, "severity": severity, "type": typ,
            "revision_suggestion": suggestion, "evidence": ev,
            "support_level": support_level,
        })

    for claim in claims:
        if not isinstance(claim, dict):
            continue
        sent = str(claim.get("sentence") or "").strip()
        cid = str(claim.get("id") or "claim")
        if not sent:
            uncertainties.append("%s: 缺少原文句子（sentence），跳过逐条判定，未计入 n_reviewed" % cid)
            continue
        reviewed += 1
        ctype = str(claim.get("claim_type") or "citation_support")
        if ctype not in TYPES:
            uncertainties.append("%s: 未知 claim_type=%r，按 citation_support 处理" % (cid, ctype))
            ctype = "citation_support"
        cited = [str(x) for x in (claim.get("cited_refs") or [])]
        claim_sources = [s for s in sources if cid in [str(x) for x in (s.get("claim_ids") or [])]]
        contradict = [s for s in claim_sources if _relation(s) == "contradicts"]
        support = [s for s in claim_sources if _relation(s) == "supports"]
        partial = [s for s in claim_sources if _relation(s) in PARTIAL_RELATIONS]
        for r in cited:
            if r not in refs:
                add(claim, "compliance_issue", "high", "citation_support",
                    "补全引用 %s 的完整信息，或删除该引用并调整正文" % r,
                    {"detail": "cited reference %s not found in reference list" % r}, "none")
            elif _ref_retracted(refs[r]):
                add(claim, "compliance_issue", "high", "ethics",
                    "移除已撤稿文献 %s 并核对结论是否仍成立" % r,
                    {"source_id": r, "detail": "reference %s marked retracted" % r}, "none")
        # A contradicting snippet is a factual error only when no source fully
        # supports the claim; supporting and contradicting sources together need review.
        if contradict and not support:
            level = "none"
            for s in contradict:
                add(claim, "factual_error", "high", ctype,
                    "依据来源 %s 修正该句的事实或数值，并核对引用" % s.get("id"),
                    {"source_id": str(s.get("id")), "quote": str(s.get("quote") or ""),
                     "detail": "source contradicts claim"}, "none")
        elif contradict:
            level = "undeterminable"
            add(claim, "unverifiable", "medium", ctype,
                "来源相互矛盾：逐条核对支持片段与矛盾片段，修正表述或引用后再下结论",
                {"detail": "supporting sources %s; contradicting sources %s" % (_ids(support), _ids(contradict)),
                 "source_ids": _ids(support) + _ids(contradict)}, "undeterminable")
        # four-way support classification for the claim and its citations
        elif support:
            # one fully supporting source settles the claim; extra partial sources do not downgrade it
            level = "full"
        elif partial:
            level = "partial"
            first = partial[0]
            add(claim, "partial_support", "medium", ctype,
                "结论超出来源支持的范围：把结论收窄到来源 %s 支持的部分，或为其余部分补充直接来源" % first.get("id"),
                {"source_id": str(first.get("id")), "quote": str(first.get("quote") or ""),
                 "detail": "partially supporting source(s): %s" % ", ".join(str(s.get("id")) for s in partial)},
                "partial")
        elif cited:
            if has_sources:
                level = "none"
                add(claim, "insufficient_evidence", "medium", ctype,
                    "核对引用是否支持该结论；补充支持片段或改为更弱的限定表述",
                    {"detail": "cited refs exist but no supporting, partial or contradicting source snippet was provided",
                     "cited_refs": cited}, "none")
            else:
                level = "undeterminable"
                add(claim, "unverifiable", "low", ctype,
                    "待复核：提供引文或来源原文后判断是否支持该结论",
                    {"detail": "no source material provided; citation support cannot be determined",
                     "cited_refs": cited}, "undeterminable")
        elif ctype in UNCITED_TYPES:
            if ctype == "factual" and not has_sources:
                level = "undeterminable"
                add(claim, "unverifiable", "low", "factual",
                    "待复核：补充可核验来源后再判断事实是否成立",
                    {"detail": "no source material provided"}, "undeterminable")
            else:
                level = "none"
                add(claim, "insufficient_evidence", "medium", ctype,
                    "为该结论补充直接来源或引用；若无法补充，删除或改为限定表述",
                    {"detail": "no cited_refs provided for claim type %s" % ctype}, "none")
        else:
            level = "undeterminable" if not has_sources else "none"
        support_counts[level] += 1
        assessments.append({"claim_id": cid, "support_level": level, "cited_refs": cited,
                            "source_ids": [str(s.get("id")) for s in claim_sources],
                            "supporting_source_ids": _ids(support), "partial_source_ids": _ids(partial),
                            "contradicting_source_ids": _ids(contradict)})

    sev_rank = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (sev_rank.get(f["severity"], 3), f["location"].get("paragraph", 0), f["location"].get("sentence", 0)))
    for i, f in enumerate(findings, 1):
        f["id"] = "F%d" % i

    # Dimensions come from the checks actually run with the material at hand plus
    # the Agent's recorded reviews; claim_type labels alone never count as a review.
    dims = set(reviewed_dims)
    basis = {}
    if has_sources:
        dims.add("factual")
        basis["factual"] = "来源片段与 claim 逐条比对（支持 / 部分支持 / 矛盾）"
    if has_refs or has_sources:
        dims.add("citation_support")
        basis["citation_support"] = "；".join(x for x in (("引用存在性" if has_refs else ""), ("来源支持关系" if has_sources else "")) if x)
    if retraction_info:
        dims.add("ethics")
        basis["ethics"] = "仅撤稿标记"
    for d in sorted(reviewed_dims):
        basis[d] = (basis[d] + "；" if basis.get(d) else "") + "Agent 审读记录（dimension_reviews）"
    dimensions = [d for d in TYPES if d in dims]

    def _why_not(d):
        if d in ("method", "statistics", "argument"):
            return "脚本不审查该类问题，本次运行也没有 Agent 的审读记录（dimension_reviews）"
        if d == "factual":
            return "未提供来源材料，无法对照来源核验事实"
        if d == "citation_support":
            return "未提供参考文献表与来源材料"
        return "参考文献未提供撤稿信息，本次运行也没有 Agent 的审读记录"

    not_checked = [{"dimension": d, "reason": _why_not(d)} for d in TYPES if d not in dims]
    checks = ["claim_structure"]
    if has_refs:
        checks.append("citation_exists")
    if retraction_info:
        checks.append("retraction_status")
    if has_sources:
        checks.append("source_support")
    checks.append("evidence_coverage")
    coverage = {
        "n_claims": len([c for c in claims if isinstance(c, dict)]),
        "n_reviewed": reviewed,
        "n_findings": len(findings),
        "dimensions_checked": dimensions,
        "dimensions_not_checked": not_checked,
        "dimension_basis": {d: basis[d] for d in dimensions},
        "dimension_reviews": reviews,
        "checks_performed": checks,
        "scope_note": "审查范围仅限输入 claims 与提供的 sources；未提供全文/来源的句子未逐条核验",
        "support_summary": dict(support_counts),
        "support_assessments": assessments,
        "n_references": len(refs),
        "n_sources": len(sources),
        "text_characters": len(text),
        "text_version": str(cfg.get("version") or "unspecified"),
    }
    if not claims:
        status = {"code": "unable_to_determine", "reason": "no claims provided to verify"}
        summary = "未提供可核验的 claims，无法给出逐条判定。"
    elif not has_refs and not has_sources:
        status = {"code": "partial", "reason": "no reference list or source material; only checked claim citation structure"}
        summary = "已检查 %d 条 claim 的引用结构，但缺少参考文献表与来源材料，无法判断引用是否存在、是否支持结论。" % reviewed
        uncertainties.append("缺少参考文献表与来源材料，未做引用存在性、引用支持与事实核验")
    elif not has_sources:
        status = {"code": "partial", "reason": "reference list checked but no source material; citation support and fact verification not performed"}
        summary = "已核对 %d 条 claim 的引用是否存在与撤稿标记，但未提供来源材料，无法判断引用是否支持结论、事实是否成立。" % reviewed
        uncertainties.append("缺少来源材料，未做引用支持与事实核验；相关条目标为待复核")
    elif not has_refs:
        status = {"code": "partial", "reason": "sources checked for support but no reference list; citation existence not checked"}
        summary = "已依据来源材料核对 %d 条 claim 的支持关系，但未提供参考文献表，未核对引用是否存在。" % reviewed
        uncertainties.append("缺少参考文献表，未做引用存在性核验")
    else:
        status = {"code": "success", "reason": "checked %d claims" % reviewed}
        summary = "审查 %d 条 claim（%d 条 reference、%d 条 source），给出 %d 条发现；支持关系：完整 %d、部分 %d、不支持 %d、无法判定 %d。" % (
            reviewed, len(refs), len(sources), len(findings), support_counts["full"], support_counts["partial"],
            support_counts["none"], support_counts["undeterminable"])
    if has_sources and not any(f["judgement"] == "factual_error" for f in findings):
        uncertainties.append("未发现可由来源直接证实的 factual_error；这不等于所有事实均已核验")
    evidence = [{"material_id": material_id,
                 "supports": "claims=%d references=%d sources=%d version=%s" % (
                     len(claims), len(refs), len(sources), coverage["text_version"])}]
    return {
        "case_id": case_id,
        "result": {"summary": summary, "findings": findings, "coverage": coverage},
        "evidence": evidence,
        "status": status,
        "uncertainties": uncertainties,
    }


def _offset(text, sent):
    if not text or not sent:
        return -1
    return text.find(sent)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    try:
        with open(args.config, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        result = build(cfg, material_id=os.path.basename(args.config))
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
