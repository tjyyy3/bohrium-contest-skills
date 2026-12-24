"""Deterministic 7-axis invariant & academic quality auditor.

Checks every (original, revised) sentence pair for:
1. Unrestored mask / placeholder leaks
2. Numeric & SI unit conservation
3. Citation & cross-reference conservation (with EN/ZH cross-ref normalization)
4. Epistemic hedge / qualifier conservation & anti-inflation
5. Causality vs correlation conservation
6. Negation & conditional/quantifier scope conservation
7. Locked glossary adherence, register compliance, minimal-edit ratio & truncation guard
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import difflib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from lib.ingest_and_contract import detect_language


NUM_TOKEN_RE = re.compile(
    r"(?<![A-Za-z_])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?%?(?![A-Za-z_])"
)
UNIT_RE = re.compile(
    r"(?<![A-Za-z])(mg/mL|mg/L|μg/mL|ug/mL|g/L|mol/L|mmol/L|μmol/L|kg|mg|μg|ug|ng|pg|mm|cm|km|μm|um|nm|pm|ms|μs|ns|Hz|kHz|MHz|GHz|mV|kV|mA|μA|kPa|MPa|GPa|Pa|eV|keV|MeV|GeV|°C|kcal|kJ|mL|μL|uL|rpm)(?![A-Za-z])"
)
CIT_EXTRACT_RE = re.compile(
    r"\\cite[a-zA-Z*]*\s*(?:\[[^\]]*\]\s*)*\{[^}]+\}|\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]|\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?(?:;\s*[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?)*\)"
)
LATEX_REF_RE = re.compile(r"\\(?:eq)?ref\{([^}]+)\}")
CROSSREF_NORM_RE = [
    ("FIG", re.compile(r"(?:\b(?:Figs?|Figures?)\.?|图)\s*\(?(\d+[A-Za-z]?)\)?", re.IGNORECASE)),
    ("TAB", re.compile(r"(?:\b(?:Tabs?|Tables?)\.?|表)\s*\(?(\d+[A-Za-z]?)\)?", re.IGNORECASE)),
    ("EQ", re.compile(r"(?:\b(?:Eqs?|Equations?)\.?|式|公式)\s*\(?(\d+[A-Za-z]?)\)?", re.IGNORECASE)),
    ("SEC", re.compile(r"(?:\b(?:Secs?|Sections?)\.?|第\s*)(\d+(?:\.\d+)*)\s*节?", re.IGNORECASE)),
]
MASK_LEAK_RE = re.compile(r"⟦[A-Z]+_\d{3}⟧")


def load_editing_rules(rules_path: Path) -> Dict[str, Any]:
    if rules_path.exists():
        try:
            return json.loads(rules_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _compile_lexicon_hits(text: str, terms: List[str], is_cjk_list: bool = False) -> List[str]:
    if not text or not terms:
        return []
    hits: List[str] = []
    low = text.lower()
    for t in terms:
        tl = t.lower()
        if is_cjk_list:
            if tl in low:
                hits.append(t)
        else:
            pat = r"(?<![a-zA-Z])" + re.escape(tl) + r"(?![a-zA-Z])"
            if re.search(pat, low):
                hits.append(t)
    return hits


def _extract_numbers(text: str) -> List[str]:
    # Ignore numbers inside LaTeX \cite{} or \ref{} keys if purely alphanumeric IDs; keep numerical values
    cleaned = re.sub(r"\\(?:cite[a-zA-Z*]*|ref|eqref|label)\{[^}]*\}", "", text)
    # Remove cross-ref prefixes when comparing cross-linguistically? No, numbers in Fig. 2 should remain 2!
    nums = []
    for m in NUM_TOKEN_RE.finditer(cleaned):
        tok = m.group(0).replace(",", "")
        nums.append(tok)
    return sorted(nums)


def _extract_units(text: str) -> List[str]:
    # Normalize micro sign variants (μ vs µ)
    norm = text.replace("µ", "μ")
    return sorted(m.group(1) for m in UNIT_RE.finditer(norm))


def _extract_citations(text: str) -> List[str]:
    cits = []
    for m in CIT_EXTRACT_RE.finditer(text):
        cits.append(re.sub(r"\s+", " ", m.group(0).strip()))
    return sorted(cits)


def _extract_crossrefs(text: str) -> List[str]:
    refs: List[str] = []
    for m in LATEX_REF_RE.finditer(text):
        refs.append(f"LREF:{m.group(1).strip()}")
    for kind, pat in CROSSREF_NORM_RE:
        for m in pat.finditer(text):
            refs.append(f"{kind}:{m.group(1).upper()}")
    return sorted(refs)


def extract_sentence_invariants(text: str, rules: Dict[str, Any]) -> Dict[str, Any]:
    qh = rules.get("qualifiers_and_hedges") or {}
    cc = rules.get("causal_vs_correlational") or {}
    ns = rules.get("negation_and_scope") or {}

    hedges = _compile_lexicon_hits(text, qh.get("en_hedges", []), False) + _compile_lexicon_hits(text, qh.get("zh_hedges", []), True)
    absolutes = _compile_lexicon_hits(text, qh.get("en_absolutes", []), False) + _compile_lexicon_hits(text, qh.get("zh_absolutes", []), True)
    correlational = _compile_lexicon_hits(text, cc.get("correlational_en", []), False) + _compile_lexicon_hits(text, cc.get("correlational_zh", []), True)
    causal = _compile_lexicon_hits(text, cc.get("causal_en", []), False) + _compile_lexicon_hits(text, cc.get("causal_zh", []), True)
    negations = _compile_lexicon_hits(text, ns.get("negations_en", []), False) + _compile_lexicon_hits(text, ns.get("negations_zh", []), True)
    conditionals = _compile_lexicon_hits(text, ns.get("conditionals_and_quantifiers_en", []), False) + _compile_lexicon_hits(text, ns.get("conditionals_and_quantifiers_zh", []), True)

    return {
        "numbers": _extract_numbers(text),
        "units": _extract_units(text),
        "citations": _extract_citations(text),
        "crossrefs": _extract_crossrefs(text),
        "hedges": hedges,
        "absolutes": absolutes,
        "correlational": correlational,
        "causal": causal,
        "negations": negations,
        "conditionals": conditionals,
    }


def lint_sentence(text: str, register: str, glossary: List[Dict[str, Any]], rules: Dict[str, Any]) -> List[Dict[str, str]]:
    """Pre-edit deterministic lint hints to surface real academic writing issues for the Agent."""
    hints: List[Dict[str, str]] = []
    for item in rules.get("lint_hints", []):
        pat = item.get("pattern")
        if pat and re.search(pat, text, re.IGNORECASE):
            hints.append({
                "code": item.get("code", "LINT_HINT"),
                "message": item.get("message", ""),
            })

    reg_cfg = (rules.get("registers") or {}).get(register) or {}
    for item in reg_cfg.get("forbidden_patterns", []):
        pat = item.get("pattern")
        if pat and re.search(pat, text, re.IGNORECASE):
            hints.append({
                "code": "REGISTER_HINT",
                "message": f"[{register}] {item.get('reason', 'Style mismatch')}",
            })

    # Check glossary forbidden variants in original text
    low = text.lower()
    for g in glossary:
        for fv in g.get("forbidden_variants", []):
            if fv and fv.lower() in low:
                hints.append({
                    "code": "GLOSSARY_FORBIDDEN_IN_SOURCE",
                    "message": f"Replace variant '{fv}' with locked term '{g.get('target_term')}'",
                })
    return hints


def compute_edit_ratio(original: str, revised: str) -> float:
    if original == revised:
        return 0.0
    if not original:
        return 1.0
    sim = difflib.SequenceMatcher(None, original, revised).ratio()
    return round(1.0 - sim, 4)


def audit_sentence_pair(
    sent_id: str,
    original: str,
    revised: str,
    register: str,
    glossary: List[Dict[str, Any]],
    rules: Dict[str, Any],
    minimal_edit_mode: bool = True,
    human_confirm_flag: bool = False,
) -> Dict[str, Any]:
    """Audit a single (original, revised) sentence pair across all 7 invariant axes."""
    issues: List[Dict[str, Any]] = []
    orig_lang = detect_language(original)
    rev_lang = detect_language(revised)
    is_cross_lang = (orig_lang in ("zh", "en") and rev_lang in ("zh", "en") and orig_lang != rev_lang)

    # 1. Mask leak check
    leaked = MASK_LEAK_RE.findall(revised)
    if leaked:
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "UNRESTORED_MASK",
            "message": f"Unrestored mask token(s) remain in revised text: {leaked}",
        })

    # Empty revised check on non-empty original
    if original.strip() and not revised.strip():
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "EMPTY_REVISION",
            "message": "Non-empty original sentence became empty after revision.",
        })

    inv_o = extract_sentence_invariants(original, rules)
    inv_r = extract_sentence_invariants(revised, rules)

    # 2. Numeric & Unit conservation
    if inv_o["numbers"] != inv_r["numbers"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "NUMERIC_MISMATCH",
            "message": f"Numbers changed from {inv_o['numbers']} to {inv_r['numbers']}.",
        })
    if inv_o["units"] != inv_r["units"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "UNIT_MISMATCH",
            "message": f"Units changed from {inv_o['units']} to {inv_r['units']}.",
        })

    # 3. Citation & Cross-ref conservation
    if inv_o["citations"] != inv_r["citations"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "CITATION_MISMATCH",
            "message": f"Citations changed from {inv_o['citations']} to {inv_r['citations']}.",
        })
    if inv_o["crossrefs"] != inv_r["crossrefs"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "CROSSREF_MISMATCH",
            "message": f"Figure/Table/Equation cross-references changed from {inv_o['crossrefs']} to {inv_r['crossrefs']}.",
        })

    # 4. Qualifier / Hedge conservation
    if inv_o["hedges"] and not inv_r["hedges"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "MAJOR",
            "code": "QUALIFIER_DROPPED",
            "message": f"Epistemic hedge(s) {inv_o['hedges']} were removed in revision; verify claim strength.",
        })
    new_absolutes = [a for a in inv_r["absolutes"] if a.lower() not in {x.lower() for x in inv_o["absolutes"]}]
    if new_absolutes and (inv_o["hedges"] or not inv_o["absolutes"]):
        issues.append({
            "sent_id": sent_id,
            "severity": "MAJOR",
            "code": "QUALIFIER_INFLATED",
            "message": f"Absolute claim marker(s) {new_absolutes} introduced in revision without source basis.",
        })

    # 5. Causality vs Correlation guard
    if inv_o["correlational"] and not inv_o["causal"] and inv_r["causal"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "MAJOR",
            "code": "CAUSAL_INFLATION",
            "message": f"Correlational claim ({inv_o['correlational']}) shifted to causal phrasing ({inv_r['causal']}).",
        })

    # 6. Negation & Condition/Quantifier scope guard
    has_neg_o = len(inv_o["negations"]) > 0
    has_neg_r = len(inv_r["negations"]) > 0
    if has_neg_o != has_neg_r:
        issues.append({
            "sent_id": sent_id,
            "severity": "CRITICAL",
            "code": "NEGATION_DRIFT",
            "message": f"Negation polarity mismatch: original={inv_o['negations']} vs revised={inv_r['negations']}.",
        })
    elif len(inv_o["negations"]) > len(inv_r["negations"]) and not is_cross_lang:
        issues.append({
            "sent_id": sent_id,
            "severity": "MAJOR",
            "code": "NEGATION_COUNT_DROP",
            "message": f"Negation cue count dropped from {inv_o['negations']} to {inv_r['negations']}.",
        })

    if inv_o["conditionals"] and not inv_r["conditionals"]:
        issues.append({
            "sent_id": sent_id,
            "severity": "MAJOR",
            "code": "CONDITION_SCOPE_DRIFT",
            "message": f"Restrictive conditional/quantifier cue(s) {inv_o['conditionals']} missing in revision.",
        })

    # 7. Glossary adherence & Register compliance
    rev_low = revised.lower()
    orig_low = original.lower()
    for g in glossary:
        src = g.get("source_term", "")
        tgt = g.get("target_term", "")
        for fv in g.get("forbidden_variants", []):
            if fv and fv.lower() in rev_low:
                issues.append({
                    "sent_id": sent_id,
                    "severity": "MAJOR",
                    "code": "FORBIDDEN_VARIANT",
                    "message": f"Forbidden term variant '{fv}' appears in revision (use '{tgt}').",
                })
        if src and tgt and src.lower() != tgt.lower():
            src_in_orig = src.lower() in orig_low
            tgt_in_orig = tgt.lower() in orig_low
            if (src_in_orig or tgt_in_orig) and tgt.lower() not in rev_low and not g.get("conflict"):
                # Only warn if source term remained untranslated/unreplaced when target differs in same language or translation
                if src.lower() in rev_low or is_cross_lang:
                    issues.append({
                        "sent_id": sent_id,
                        "severity": "MAJOR",
                        "code": "GLOSSARY_NOT_APPLIED",
                        "message": f"Locked glossary target '{tgt}' for '{src}' not applied in revised sentence.",
                    })

    reg_cfg = (rules.get("registers") or {}).get(register) or {}
    for item in reg_cfg.get("forbidden_patterns", []):
        pat = item.get("pattern")
        if pat and re.search(pat, revised, re.IGNORECASE):
            issues.append({
                "sent_id": sent_id,
                "severity": "MINOR",
                "code": "REGISTER_VIOLATION",
                "message": f"[{register}] {item.get('reason', 'Register mismatch in revised text')}",
            })

    # 8. Truncation & high-rewrite check
    edit_ratio = compute_edit_ratio(original, revised)
    if not is_cross_lang and len(original) >= 40 and len(revised) < 0.45 * len(original):
        issues.append({
            "sent_id": sent_id,
            "severity": "MAJOR",
            "code": "SUSPECTED_TRUNCATION",
            "message": f"Revised sentence shrank from {len(original)} to {len(revised)} chars; verify no content omitted.",
        })
    elif minimal_edit_mode and not is_cross_lang and edit_ratio > 0.58 and original != revised:
        issues.append({
            "sent_id": sent_id,
            "severity": "MINOR",
            "code": "HIGH_REWRITE_NEEDS_CONFIRM",
            "message": f"High edit ratio ({edit_ratio:.2f}) under minimal-edit mode; author confirmation recommended.",
        })

    severities = {i["severity"] for i in issues}
    if "CRITICAL" in severities:
        risk = "high"
    elif "MAJOR" in severities or human_confirm_flag:
        risk = "medium"
    elif "MINOR" in severities:
        risk = "low"
    else:
        risk = "none"

    return {
        "sent_id": sent_id,
        "edit_ratio": edit_ratio,
        "risk_level": risk,
        "issues": issues,
        "invariants_original": inv_o,
        "invariants_revised": inv_r,
    }


def run_full_audit(
    sentences: List[Dict[str, Any]],
    revised_map: Dict[str, str],
    edit_meta_map: Dict[str, Dict[str, Any]],
    register: str,
    glossary: List[Dict[str, Any]],
    rules: Dict[str, Any],
    minimal_edit_mode: bool = True,
) -> Dict[str, Any]:
    """Run sentence-by-sentence and whole-document audits."""
    per_sentence: List[Dict[str, Any]] = []
    all_issues: List[Dict[str, Any]] = []

    total = len(sentences)
    edited_count = 0
    numeric_ok = 0
    citation_ok = 0
    qualifier_ok = 0
    negation_ok = 0
    glossary_ok = 0
    edit_ratios: List[float] = []

    for s in sentences:
        sid = s["sent_id"]
        orig = s["original"]
        rev = revised_map.get(sid, orig)
        if rev != orig:
            edited_count += 1
        meta = edit_meta_map.get(sid) or {}
        res = audit_sentence_pair(
            sent_id=sid,
            original=orig,
            revised=rev,
            register=register,
            glossary=glossary,
            rules=rules,
            minimal_edit_mode=minimal_edit_mode,
            human_confirm_flag=bool(meta.get("human_confirm", False)),
        )
        per_sentence.append(res)
        all_issues.extend(res["issues"])
        edit_ratios.append(res["edit_ratio"])

        codes = {i["code"] for i in res["issues"]}
        if not ({"NUMERIC_MISMATCH", "UNIT_MISMATCH"} & codes):
            numeric_ok += 1
        if not ({"CITATION_MISMATCH", "CROSSREF_MISMATCH"} & codes):
            citation_ok += 1
        if not ({"QUALIFIER_DROPPED", "QUALIFIER_INFLATED", "CAUSAL_INFLATION"} & codes):
            qualifier_ok += 1
        if not ({"NEGATION_DRIFT", "NEGATION_COUNT_DROP", "CONDITION_SCOPE_DRIFT"} & codes):
            negation_ok += 1
        if not ({"FORBIDDEN_VARIANT", "GLOSSARY_NOT_APPLIED"} & codes):
            glossary_ok += 1

    crit_cnt = sum(1 for i in all_issues if i["severity"] == "CRITICAL")
    maj_cnt = sum(1 for i in all_issues if i["severity"] == "MAJOR")
    min_cnt = sum(1 for i in all_issues if i["severity"] == "MINOR")

    denom = max(1, total)
    summary = {
        "total_sentences": total,
        "edited_sentences": edited_count,
        "unchanged_sentences": total - edited_count,
        "mean_edit_ratio": round(sum(edit_ratios) / denom, 4) if total else 0.0,
        "critical_issues": crit_cnt,
        "major_issues": maj_cnt,
        "minor_issues": min_cnt,
        "numeric_unit_fidelity_rate": round(numeric_ok / denom, 4) if total else 0.0,
        "citation_crossref_fidelity_rate": round(citation_ok / denom, 4) if total else 0.0,
        "qualifier_causal_conservation_rate": round(qualifier_ok / denom, 4) if total else 0.0,
        "negation_scope_fidelity_rate": round(negation_ok / denom, 4) if total else 0.0,
        "glossary_adherence_rate": round(glossary_ok / denom, 4) if total else 0.0,
        "verdict": "FAIL_CRITICAL" if crit_cnt > 0 else ("NEEDS_REVIEW" if maj_cnt > 0 else "PASS"),
    }

    return {
        "summary": summary,
        "per_sentence": per_sentence,
        "issues": all_issues,
    }
