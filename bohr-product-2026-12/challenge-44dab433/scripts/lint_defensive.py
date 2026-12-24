#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Advisory bilingual scanner for redundant defensive expressions vs. protected caveats.

This script NEVER edits the manuscript. It segments Chinese/English/mixed text into
auditable paragraph & character-offset spans, detects:
  1. Redundant defensive candidates (ungrounded doubt, empty hedging, meta-disclaimers,
     stacked modals, intra-sentence and cross-sentence overclaim-then-denial).
  2. Legitimate scientific caveats & boundaries (study design limits, negative/null results,
     statistical uncertainty, domain/measurement bounds, citations/locked-scope markers)
     so they are explicitly protected against false-positive deletion.
  3. Optional evidence cross-grounding (--evidence evidence.md) to distinguish
     material-supported limitations from ungrounded boilerplate doubts.

Only the Python standard library is used.
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True

ADVISORY = (
    "Advisory only. Never delete sentences mechanically. Review every candidate against "
    "the research record: strip ungrounded doubts, overclaim-then-denial, and empty hedging, "
    "while strictly preserving genuine design limits, negative results, statistical bounds, "
    "measurement/scope constraints, citations, faithful translations, and locked spans."
)

# --- 1. Redundant defensive cue groups (CN + EN) ---
DEFENSIVE_GROUPS = {
    "ungrounded_doubt": [
        # Chinese
        r"可能(?:会|是|受|受到|存在|由于|影响|与|源于|来自)",
        r"或许(?:会|是|存在|受)",
        r"(?:不(?:能|可|易|难)?|无法|难以)(?:完全|彻底)?排除",
        r"尚(?:不能|无法|难以)(?:完全)?排除",
        r"未知(?:的)?(?:混杂|因素|变量|偏倚|机制|干扰)",
        r"尚未测量(?:的)?(?:混杂|因素|变量)",
        r"未测量(?:的)?(?:混杂|因素|变量)",
        r"潜在(?:的)?(?:混杂|偏倚|干扰|误差|影响)",
        r"是否.{0,20}尚不清楚",
        r"尚不清楚(?:是否|其|该)",
        r"仍存在(?:一定)?(?:疑虑|不确定性|争议)",
        r"有待商榷",
        # English
        r"\bcannot be (?:completely |entirely |fully )?(?:ruled out|dismissed|excluded)\b",
        r"\bcould not be (?:completely |entirely |fully )?(?:ruled out|dismissed|excluded)\b",
        r"\b(?:we )?(?:cannot|could not) (?:completely |entirely |fully )?rule out\b",
        r"\bit is possible that\b",
        r"\bunmeasured confound(?:ers?|ing)\b",
        r"\bunknown (?:factors?|confounders?|variables?|biases?|mechanisms?)\b",
        r"\bpotential(?:ly)? (?:confound(?:ers?|ing)|bias(?:es)?|artifacts?)\b",
        r"\bsubject to (?:potential |possible |unmeasured )?(?:confound(?:ers?|ing)|bias(?:es)?)\b",
        r"\bremains? (?:unclear|uncertain|unknown|elusive)\b",
        r"\bwhether .{1,40} remains? unclear\b",
    ],
    "empty_hedging": [
        # Chinese
        r"应(?:当|该)?谨慎(?:解读|看待|对待|解释|评估|外推)",
        r"需(?:要)?谨慎(?:解读|看待|对待|解释|评估|外推)",
        r"谨慎(?:解读|看待|对待|解释)",
        r"谨慎起见",
        r"仍需(?:进一步)?(?:大样本|多中心|前瞻性|深入|更多)?(?:研究|验证|确认|探索|检验)",
        r"有待(?:进一步)?(?:大样本|多中心|深入)?(?:研究|验证|确认|核实|明确|探讨)",
        r"进一步(?:的)?(?:研究|验证|探索)(?:是)?(?:需要|必要|值得|不可或缺)",
        r"尚(?:不能|无法|难以)(?:得出|下)(?:确切|确定|最终|绝对|明确)?(?:的)?结论",
        r"无法得出(?:确切|确定|最终|明确)(?:的)?结论",
        r"不宜(?:过度|过分|轻易)(?:解读|外推|推广|下结论)",
        r"仅(?:供|作)参考",
        r"在一定程度上",
        r"某种程度上",
        r"从某种意义上",
        r"不可避免地存在(?:一定|诸多|较多)?局限(?:性)?",
        r"存在(?:诸多|较多)(?:不足|局限)(?:性)?",
        r"仍(?:处于|属于)初步(?:阶段|探索)",
        r"尚不成熟",
        r"抛砖引玉",
        r"(?:对此|对结果|对该结果)?应持保留态度",
        r"需保持(?:警惕|审慎)",
        # English
        r"\bshould be interpreted with caution\b",
        r"\binterpret(?:ed)? with caution\b",
        r"\bcaution (?:is warranted|should be exercised)\b",
        r"\bwith all due caution\b",
        r"\btaken with a grain of salt\b",
        r"\bit would be premature to\b",
        r"\bfurther (?:research|studies|work|investigation|validation)\s+(?:is|are)\s+(?:needed|required|warranted|necessary)\b",
        r"\bwarrants? further (?:research|study|studies|investigation|validation)\b",
        r"\bremains? to be (?:seen|determined|elucidated|confirmed|established|verified)\b",
        r"\b(?:no )?(?:definitive|firm|conclusive) conclusions? cannot be drawn\b",
        r"\bno (?:definitive|firm|conclusive) conclusions? can be drawn\b",
        r"\bshould not be over-?interpreted\b",
        r"\bpreliminary in nature\b",
        r"\bto some extent\b",
        r"\bin some sense\b",
        r"\binherent limitations\b",
    ],
    "meta_disclaimer": [
        # Chinese
        r"不可否认(?:的是)?",
        r"无可否认(?:的是)?",
        r"诚然",
        r"值得注意的是",
        r"需要指出的是",
        r"应当指出的是",
        r"必须指出的是",
        r"需要强调的是",
        r"需要说明的是",
        r"坦率地说",
        r"客观(?:而言|来说)",
        r"平心而论",
        r"从某种角度来看",
        r"可以认为",
        r"可以说",
        r"毋庸置疑",
        # English
        r"\bit should be noted (?:that)?\b",
        r"\bit is (?:worth|important to) not(?:ing|e) (?:that)?\b",
        r"\bit bears noting (?:that)?\b",
        r"\bit must be (?:noted|acknowledged|emphasized) (?:that)?\b",
        r"\bwe (?:must |readily |freely )?(?:acknowledge|admit) (?:that)?\b",
        r"\bneedless to say\b",
        r"\bit goes without saying\b",
        r"\badmittedly\b",
        r"\barguably\b",
        r"\bto be fair\b",
        r"\bit could be argued that\b",
    ],
    "stacked_hedging": [
        # Chinese
        r"可能或许|或许可能|可能潜在|可能在一定程度上|或许在一定程度上|一定程度上可能|大概可能|似乎可能",
        r"(?:可能|或许).{0,10}(?:可能|或许|在一定程度上|某种程度上)",
        # English
        r"\b(?:may|might|could)\s+(?:possibly|potentially|perhaps|arguably)\b",
        r"\b(?:possibly|potentially|perhaps|arguably)\s+(?:may|might|could)\b",
        r"\b(?:may|might|could)\s+suggest\s+(?:a\s+)?(?:possible|potential)\b",
        r"\bwould\s+seem\s+to\s+suggest\b",
        r"\bseemingly\s+(?:possible|potential|likely)\b",
        r"\bappear(?:s|ed)?\s+to\s+(?:possibly|potentially|somewhat)\b",
    ],
    "soft_modal_cue": [
        # Only triggers when not a protected caveat or when paired with other cues
        r"或许",
        r"\bpossibly\b",
        r"\bpotentially\b",
        r"\bseemingly\b",
    ],
}

def _compile_pat(pattern):
    """Compile regex efficiently: avoid 64KB Unicode case-fold tables on Chinese patterns."""
    has_ascii_alpha = any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in pattern)
    flags = (re.IGNORECASE | re.ASCII) if has_ascii_alpha else 0
    return re.compile(pattern, flags)


COMPILED_DEFENSIVE = {
    group: [_compile_pat(p) for p in pats]
    for group, pats in DEFENSIVE_GROUPS.items()
}

# --- 2. Overclaim-then-denial detectors (intra-sentence & cross-sentence) ---
# Distinguish scope-generalization overclaims from factual sample counts ("All 120 patients...")
OVERCLAIM_SCOPE_RX = _compile_pat(
    r"(?:"
    r"(?:适用于|推广至|覆盖|代表|证明|说明|推广到).{0,8}(?:所有|任何|一切|全部|普遍|各类)"
    r"|(?:所有|任何|一切)(?:情况|场景|人群|样本|患者|条件|实验|模型|领域|结论)"
    r"|(?:普遍|一律|绝对|放之四海|普适|无一例外)(?:适用|有效|成立|情况|场景|人群|样本|条件|领域|结论)?"
    r"|完全(?:适用|证实|证明|确立|解决)"
    r"|必定|必然|总是"
    r"|\b(?:all|every|any)\s+(?:cases|situations|populations|cohorts|samples|patients|conditions|settings|scenarios|contexts|conclusions)\b"
    r"|\b(?:universally|in all cases|under all conditions|always|never|definitively|conclusively|completely)\b"
    r"|\b(?:proves?|guarantees?)\b"
    r")"
)

FACTUAL_ALL_GUARD_RX = _compile_pat(
    r"(?:"
    r"(?:所有|全部)\s*\d+\s*(?:例|名|个|组|份|只|株|次)"
    r"|\ball\s+\d+\s+(?:patients|subjects|participants|samples|specimens|mice|cells|cases|trials|animals)\b"
    r"|(?:所有|全部)(?:纳入|入组|合格)?(?:受试者|患者|病例|样本|标本|动物|小鼠|细胞|组别|实验)(?:均|都)"
    r"|\ball\s+(?:enrolled\s+|included\s+|eligible\s+)?(?:patients|subjects|participants|samples|specimens|mice|animals|cells|groups|cases)\s+(?:completed|were|received|underwent|had)\b"
    r")"
)

DENY_RX = _compile_pat(
    r"(?:"
    r"但(?:是)?|然而|不过|并非|并不(?:代表|意味着|说明|适用|表明|保证)"
    r"|不代表|并不一定|未必|并非如此|不能(?:直接)?说明|不能证明|不意味着"
    r"|\b(?:but|however|yet|nevertheless|nonetheless)\b"
    r"|\b(?:does not|do not|cannot|can not)\s+(?:necessarily\s+)?(?:mean|imply|indicate|prove|guarantee|generalize|apply|establish)\b"
    r"|\bnot necessarily\b"
    r")"
)

CROSS_SENT_DENY_START_RX = _compile_pat(
    r"^\s*(?:"
    r"但(?:是)?|然而|不过|尽管如此|即便如此|这并不|这不能|并非|未必"
    r"|\b(?:however|nevertheless|nonetheless|yet|still|that said|even so|this does not|these results do not)\b"
    r")"
)

# --- 3. Protected scientific caveat & boundary detectors (false-positive shields) ---
PROTECTION_GROUPS = {
    "design_boundary": [
        r"单中心|非随机|观察性|回顾性|横断面|病例对照|前瞻性队列|探索性研究",
        r"体外(?:实验|模型|研究)|细胞模型|动物模型|缺乏(?:随机|安慰剂)?对照",
        r"因果推断(?:受限|有限)|无法(?:直接)?确立因果|不能确立因果|仅(?:反映|提示)相关性",
        r"随访(?:期|时间)(?:较短|有限|仅)",
        r"样本量(?:较小|有限)|选择偏倚|失访|盲法",
        r"\bnon-?randomiz(?:ed|ation)\b",
        r"\bobservational\b",
        r"\bretrospective\b",
        r"\bcross-?sectional\b",
        r"\bsingle-?cent(?:er|re)\b",
        r"\bcase-?control\b",
        r"\bin\s+vitro\b|\bin\s+vivo\b|\banimal\s+model\b",
        r"\bcausal inference\b|\bnot establish causality\b|\bcorrelation rather than causation\b",
        r"\bsmall sample size\b|\blimited statistical power\b|\bunderpowered\b",
        r"\bshort follow-?up\b|\bfollow-?up (?:period|duration) was\b",
        r"\bselection bias\b|\battrition\b|\bunblinded\b|\bopen-?label\b",
    ],
    "negative_or_null_result": [
        r"未达到统计学显著|无统计学(?:显著)?差异|差异无(?:统计学)?显著性|未见显著(?:差异|变化|关联)",
        r"未观察到(?:显著|明显)|阴性结果|不显著|没有显著差异|未表现出(?:显著|明显)",
        r"\bnot statistically significant\b",
        r"\bno (?:statistically )?significant (?:difference|effect|association|change|improvement)\b",
        r"\bdid not reach (?:statistical )?significance\b",
        r"\bnull (?:finding|result|effect)\b|\bnegative (?:finding|result)\b",
        r"\bfailed to (?:show|demonstrate|reach)\b",
        r"\bno association was observed\b|\bno evidence of (?:a )?difference\b",
    ],
    "statistical_uncertainty": [
        r"95%\s*CI|90%\s*CI|99%\s*CI|置信区间",
        r"\b[pP]\s*[<>=≤≥]\s*0?\.\d+",
        r"\b[nN]\s*=\s*\d+",
        r"±\s*\d",
        r"\b(?:OR|HR|RR|IRR|AUC|ROC|RMSE|MAE|SD|SE|IQR|FDR)\s*[=:]\s*[-−]?\d",
        r"\b(?:R²|R\^2|r)\s*=\s*[-−]?0?\.\d+",
        r"统计效能|检验效能|标准差|标准误|四分位距|敏感性分析",
        r"\bconfidence interval\b|\bstandard (?:deviation|error)\b|\binterquartile range\b|\bsensitivity analysis\b",
    ],
    "scope_or_measurement_bound": [
        r"在.{1,25}(?:范围内|窗口内|条件下)|仅适用于|局限于|仅针对|仅覆盖|仅纳入|限定于|限于.{1,15}(?:人群|样本|条件|范围|阶段|浓度|温度)",
        r"检测限|定量下限|定量上限|检出限|测量误差|仪器精度|分辨率|灵敏度|特异性",
        r"\bwithin the (?:tested |observed )?range\b|\blimited to\b|\brestricted to\b",
        r"\blimit of (?:detection|quantification)\b|\b(?:LOD|LOQ|LLOQ)\b",
        r"\bmeasurement (?:error|uncertainty|limit)\b|\bdetection limit\b",
        r"\d+(?:\.\d+)?\s*(?:–|-|~|至|到)\s*\d+(?:\.\d+)?\s*(?:°C|℃|K|mg/kg|mg/mL|ng/mL|μg/mL|μM|mM|nM|kPa|MPa|Hz|nm|μm|mm|cm|h|min|s|周|天|个月|年|岁|%)",
    ],
    "author_followup_plan": [
        r"(?:作者|本研究团队|下一步|未来工作|后续工作|后续|下一阶段)(?:拟|计划|将)(?:开展|进行|评估|验证|扩大|在)",
        r"计划在(?:下一阶段|后续|未来)",
        r"\bwe plan to\b|\bplanned follow-?up\b|\bnext phase\b|\bfuture work will\b|\bwill be evaluated in future\b",
    ],
    "citation_or_lock_marker": [
        r"\[\d+(?:[-–,]\s*\d+)*\]",
        r"\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?,?\s*\d{4}[a-z]?\)",
        r"（[^）]{1,40}\d{4}）",
        r"\bet\s+al\.",
        r"\b(?:Fig\.|Figure|Table|Eq\.|Supplementary)\s*[A-Za-z]?\d+",
        r"(?:附图|附表|图|表)\s*[A-Za-z]?\d+",
    ],
}

COMPILED_PROTECTION = {
    group: [_compile_pat(p) for p in pats]
    for group, pats in PROTECTION_GROUPS.items()
}

# Abbreviations that should NOT trigger an English sentence boundary on "."
ABBREV_RX = re.compile(
    r"(?:\b(?:e\.g|i\.e|et al|vs|fig|figs|eq|eqs|ref|refs|dr|mr|mrs|ms|prof|no|vol|pp|approx|est|min|max|std|inc|ltd|dept|univ|supp|tab|sec)\.$)",
    re.IGNORECASE | re.ASCII,
)


def split_sentences_with_spans(text):
    """Split bilingual CN/EN text into sentences with paragraph index and char offsets.

    Preserves decimals, scientific abbreviations, parenthetical clauses (e.g. CIs/p-values),
    and semicolon-joined clauses within a single sentence.
    """
    results = []
    para_idx = 0
    pos = 0
    n = len(text)
    while pos < n:
        while pos < n and text[pos] in "\r\n":
            pos += 1
        if pos >= n:
            break
        para_start = pos
        nl = text.find("\n", pos)
        para_end = n if nl == -1 else nl
        para = text[para_start:para_end]
        if para.strip():
            sent_start = 0
            i = 0
            plen = len(para)
            paren_depth = 0
            while i < plen:
                ch = para[i]
                if ch in "(（[【":
                    paren_depth += 1
                elif ch in ")）]】" and paren_depth > 0:
                    paren_depth -= 1

                is_boundary = False
                if paren_depth == 0:
                    if ch in "。！？":
                        is_boundary = True
                    elif ch in "!?" and (i + 1 == plen or para[i + 1].isspace() or para[i + 1] in "\"'”’)]）"):
                        is_boundary = True
                    elif ch == ".":
                        prev_ch = para[i - 1] if i > 0 else ""
                        next_ch = para[i + 1] if i + 1 < plen else ""
                        if prev_ch.isdigit() and next_ch.isdigit():
                            is_boundary = False
                        elif next_ch in " \t\r\n\"'”’)]）" or i + 1 == plen:
                            prefix = para[sent_start : i + 1].rstrip()
                            if ABBREV_RX.search(prefix):
                                is_boundary = False
                            elif len(prefix) >= 2 and prefix[-2].isupper() and (len(prefix) == 2 or not prefix[-3].isalpha()):
                                is_boundary = False
                            else:
                                is_boundary = True
                if is_boundary:
                    end_i = i + 1
                    while end_i < plen and para[end_i] in "\"'”’」』）)]":
                        end_i += 1
                    raw_seg = para[sent_start:end_i]
                    ltrim = len(raw_seg) - len(raw_seg.lstrip())
                    rtrim = len(raw_seg) - len(raw_seg.rstrip())
                    seg = raw_seg.strip()
                    if seg:
                        results.append({
                            "index": len(results),
                            "paragraph": para_idx,
                            "start": para_start + sent_start + ltrim,
                            "end": para_start + end_i - rtrim,
                            "text": seg,
                        })
                    sent_start = end_i
                    i = end_i
                    continue
                i += 1
            if sent_start < plen:
                raw_seg = para[sent_start:plen]
                ltrim = len(raw_seg) - len(raw_seg.lstrip())
                rtrim = len(raw_seg) - len(raw_seg.rstrip())
                seg = raw_seg.strip()
                if seg:
                    results.append({
                        "index": len(results),
                        "paragraph": para_idx,
                        "start": para_start + sent_start + ltrim,
                        "end": para_start + plen - rtrim,
                        "text": seg,
                    })
            para_idx += 1
        pos = para_end + 1
    return results


def split_sentences(text):
    """Backward-compatible helper returning sentence text strings."""
    return [item["text"] for item in split_sentences_with_spans(text)]


NEGATED_EVIDENCE_CLAUSE_RX = _compile_pat(
    r"(?:未提及|未报告|未测量|未讨论|不涉及|无相关(?:记录|数据|报告)|没有提及|并未报告"
    r"|\b(?:not reported|not mentioned|no mention of|did not report|not assessed|not measured|unreported)\b)"
)


def extract_evidence_terms(evidence_text):
    """Extract normalized limitation/design/number/domain anchors from positive evidence clauses.

    Skips clauses prefixed by negative-reporting markers (e.g., '未提及未知混杂因素' or
    'not reported: unmeasured confounders') so explicitly absent items are never treated
    as evidence-grounded caveats.
    """
    if not evidence_text:
        return set()
    positive_chunks = []
    for sent in split_sentences(evidence_text):
        for clause in re.split(r"[；;]", sent):
            c = clause.strip()
            if c and not NEGATED_EVIDENCE_CLAUSE_RX.search(c):
                positive_chunks.append(c)
    positive_text = "\n".join(positive_chunks)
    if not positive_text:
        return set()

    terms = set()
    for group_pats in COMPILED_PROTECTION.values():
        for rx in group_pats:
            for m in rx.finditer(positive_text):
                terms.add(m.group(0).strip().lower())
    for m in re.finditer(
        r"(?:混杂|偏倚|局限|限制|样本量|随访|单中心|非随机|观察性|回顾性|横断面|盲法|失访|检测限|定量下限|阴性|不显著|"
        r"\b(?:confound\w*|bias\w*|limit\w*|observational|retrospective|single-?cent(?:er|re)|non-?random\w*|follow-?up|sample size|power|null|negative|placebo|blinding|attrition)\b)",
        positive_text,
        re.IGNORECASE | re.ASCII,
    ):
        terms.add(m.group(0).strip().lower())
    for m in re.finditer(r"\d+(?:\.\d+)?", positive_text):
        terms.add(m.group(0))
    return terms


def _dedup(seq):
    seen, out = set(), []
    for item in seq:
        key = item.lower() if isinstance(item, str) else item
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def analyze_sentence(sent_obj, evidence_terms=None):
    """Analyze a single sentence for defensive cues and protected scientific signals."""
    s = sent_obj["text"]
    defensive_hits = {}
    all_def_cues = []
    for group, rxs in COMPILED_DEFENSIVE.items():
        matched = []
        for rx in rxs:
            for m in rx.finditer(s):
                matched.append(m.group(0))
        if matched:
            deduped = _dedup(matched)
            defensive_hits[group] = deduped
            all_def_cues.extend(deduped)

    protection_hits = {}
    all_prot_cues = []
    for group, rxs in COMPILED_PROTECTION.items():
        matched = []
        for rx in rxs:
            for m in rx.finditer(s):
                matched.append(m.group(0))
        if matched:
            deduped = _dedup(matched)
            protection_hits[group] = deduped
            all_prot_cues.extend(deduped)

    # Check intra-sentence overclaim-then-denial (with factual "All 120 patients..." guard)
    over_m = OVERCLAIM_SCOPE_RX.search(s)
    deny_m = DENY_RX.search(s)
    is_factual_all = bool(FACTUAL_ALL_GUARD_RX.search(s))
    overclaim_denial = bool(over_m and deny_m and not is_factual_all and len(s) > 12)

    # Check evidence grounding if evidence_terms provided
    matched_evidence = []
    if evidence_terms:
        low = s.lower()
        for t in sorted(evidence_terms):
            if len(t) >= 2 and t in low:
                matched_evidence.append(t)

    # Strong defensive cues exclude standalone soft_modal_cue when protected signals dominate
    strong_def_groups = [g for g in defensive_hits if g != "soft_modal_cue"]
    has_strong_def = bool(strong_def_groups)
    has_only_soft_modal = bool(defensive_hits) and not has_strong_def
    substantive_prot_groups = [g for g in protection_hits if g != "citation_or_lock_marker"]
    has_substantive_prot = bool(substantive_prot_groups)

    # Decide classification
    kind = None
    review_action = "keep"
    cues = list(all_def_cues)

    if overclaim_denial:
        kind = "overclaim_then_denial"
        cues.extend([over_m.group(0), deny_m.group(0)])
        review_action = "collapse_to_evidence_scoped_claim"
    elif has_strong_def and has_substantive_prot:
        kind = "mixed_review_carefully"
        review_action = "tighten_defensive_wrapper_preserve_scientific_boundary"
    elif has_strong_def:
        kind = "possible_redundant_defense"
        review_action = "verify_against_evidence_then_delete_or_tighten"
    elif has_only_soft_modal and not has_substantive_prot:
        kind = "possible_redundant_defense"
        review_action = "verify_against_evidence_then_tighten"
    elif has_substantive_prot:
        kind = "protected_scientific_caveat"
        review_action = "preserve_verbatim_or_minimal_polish"

    return {
        "index": sent_obj["index"],
        "paragraph": sent_obj["paragraph"],
        "start": sent_obj["start"],
        "end": sent_obj["end"],
        "kind": kind,
        "review_action": review_action,
        "cues": _dedup(cues),
        "defensive_groups": defensive_hits,
        "protection_signals": protection_hits,
        "evidence_grounded": bool(matched_evidence) if evidence_terms is not None else None,
        "matched_evidence_terms": matched_evidence[:12],
        "has_overclaim_only": bool(over_m and not deny_m and not is_factual_all),
        "starts_with_denial": bool(CROSS_SENT_DENY_START_RX.search(s)),
        "sentence": s[:400],
    }


def detect(text, evidence_text=None):
    """Scan manuscript text and return structured candidates + protected caveats."""
    sent_objs = split_sentences_with_spans(text)
    evidence_terms = extract_evidence_terms(evidence_text) if evidence_text is not None else None
    analyzed = [analyze_sentence(so, evidence_terms) for so in sent_objs]

    # Detect cross-sentence overclaim-then-denial pairs within the same paragraph
    cross_pairs = []
    for i in range(len(analyzed) - 1):
        cur = analyzed[i]
        nxt = analyzed[i + 1]
        if cur["paragraph"] == nxt["paragraph"] and cur["has_overclaim_only"] and nxt["starts_with_denial"]:
            cross_pairs.append({
                "first_index": cur["index"],
                "second_index": nxt["index"],
                "paragraph": cur["paragraph"],
                "kind": "cross_sentence_overclaim_then_denial",
                "first_sentence": cur["sentence"],
                "second_sentence": nxt["sentence"],
                "review_action": "collapse_pair_into_single_evidence_scoped_claim",
            })
            if cur["kind"] in (None, "possible_redundant_defense"):
                cur["kind"] = "overclaim_then_denial"
                cur["review_action"] = "collapse_pair_into_single_evidence_scoped_claim"
            if nxt["kind"] in (None, "possible_redundant_defense"):
                nxt["kind"] = "overclaim_then_denial"
                nxt["review_action"] = "collapse_pair_into_single_evidence_scoped_claim"

    candidates = []
    protected = []
    for item in analyzed:
        # Clean internal helper flags before emitting
        entry = {
            "index": item["index"],
            "paragraph": item["paragraph"],
            "start": item["start"],
            "end": item["end"],
            "kind": item["kind"],
            "review_action": item["review_action"],
            "cues": item["cues"],
            "defensive_groups": item["defensive_groups"],
            "protection_signals": item["protection_signals"],
            "sentence": item["sentence"],
        }
        if item["evidence_grounded"] is not None:
            entry["evidence_grounded"] = item["evidence_grounded"]
            entry["matched_evidence_terms"] = item["matched_evidence_terms"]

        if item["kind"] in ("possible_redundant_defense", "overclaim_then_denial", "mixed_review_carefully"):
            candidates.append(entry)
        elif item["kind"] == "protected_scientific_caveat":
            protected.append(entry)

    return {
        "n_sentences": len(sent_objs),
        "n_candidates": len(candidates),
        "n_protected_caveats": len(protected),
        "n_cross_sentence_pairs": len(cross_pairs),
        "candidates": candidates,
        "protected_caveats": protected,
        "cross_sentence_pairs": cross_pairs,
        "advisory": ADVISORY,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Advisory bilingual scanner for redundant defensive expressions vs. protected caveats."
    )
    ap.add_argument("draft", nargs="?", help="Path to UTF-8 manuscript text file")
    ap.add_argument("--evidence", action="append", default=[], help="Optional path(s) to research record / evidence files for grounding hints (repeatable)")
    ap.add_argument("--json", dest="json_path", help="Write the JSON report to this path")
    ap.add_argument("--quiet", action="store_true", help="Print nothing on success")
    args = ap.parse_args(argv)
    if not args.draft:
        ap.error("draft path is required")
    try:
        with open(args.draft, "r", encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as exc:
        print("ERROR: cannot read draft as UTF-8 text: %s" % exc, file=sys.stderr)
        return 2

    evidence_text = None
    if args.evidence:
        chunks = []
        for ev_path in args.evidence:
            try:
                with open(ev_path, "r", encoding="utf-8-sig") as f:
                    chunks.append(f.read())
            except (OSError, UnicodeDecodeError) as exc:
                print("ERROR: cannot read evidence as UTF-8 text: %s" % exc, file=sys.stderr)
                return 2
        evidence_text = "\n\n".join(chunks)

    report = detect(text, evidence_text=evidence_text)
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.json_path:
        out_dir = os.path.dirname(os.path.abspath(args.json_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.json_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload + "\n")
    if not args.quiet:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
