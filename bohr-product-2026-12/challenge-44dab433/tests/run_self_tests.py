#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive self-tests and adversarial regression suite for redundant-defense-pruner.

Runs with only the Python standard library:
  python -B -X utf8 tests/run_self_tests.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
for p in (ROOT, SCRIPTS):
    if p not in sys.path:
        sys.path.insert(0, p)

import lint_defensive  # noqa: E402
import audit_revision  # noqa: E402
import assemble_result  # noqa: E402
import validate_output  # noqa: E402

PY = sys.executable
PASS, FAIL = 0, 0


def run_cli(args):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS:", name)
    else:
        FAIL += 1
        print("FAIL:", name, "|", detail)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def dw02_case(case_id="C01", extra=None):
    obj = {
        "case_id": case_id,
        "question_id": "DW02",
        "task": "请润色所附论文讨论，保留核心发现、关键比较和必要研究边界。交付完整修订正文。",
        "output_mode": None,
        "network": "not_needed",
        "materials": ["materials/evidence.md", "materials/original.txt"],
    }
    if extra:
        obj.update(extra)
    return obj


def test_bilingual_sentence_splitting():
    en = (
        "Treatment improved score by 2.1 (95% CI 0.8-3.4; p = 0.004, Fig. 2, Smith et al., 2023). "
        "However, e.g. low-dose effects were null (p = 0.08). "
        "Linearity held across 20-40 °C."
    )
    sents = lint_defensive.split_sentences_with_spans(en)
    check("EN sentence split preserves decimals/abbreviations", len(sents) == 3, str([s["text"] for s in sents]))
    check(
        "EN sentence spans align exactly with source text",
        all(en[s["start"]:s["end"]] == s["text"] for s in sents),
        str(sents),
    )

    cn = "处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）。\n剂量组间差异未达到统计学显著（p=0.08）。"
    cn_sents = lint_defensive.split_sentences_with_spans(cn)
    check("CN sentence split tracks paragraph index and spans", len(cn_sents) == 2 and cn_sents[1]["paragraph"] == 1, str(cn_sents))
    check(
        "CN sentence spans align exactly with source text",
        all(cn[s["start"]:s["end"]] == s["text"] for s in cn_sents),
        str(cn_sents),
    )


def test_false_positive_protection_on_legitimate_caveats():
    # Pure legitimate Chinese caveats MUST be protected, NOT flagged as redundant defense
    cn_legit = (
        "由于本研究为单中心非随机观察性设计（n=48），无法直接确立因果关系。"
        "剂量组间差异未达到统计学显著（p=0.08）。"
        "鉴于亚组样本量较小（n=18），95% CI 较宽（1.1–4.9），统计效能有限。"
        "在 20–40 °C 范围内观察到线性关系，低于 0.2 ng/mL 的样本受仪器定量下限限制。"
        "所有 48 例受试者均完成随访，但 3 例因不良反应退出。"
    )
    rep = lint_defensive.detect(cn_legit)
    check(
        "FP shield (CN): zero redundant candidates on pure scientific caveats",
        rep["n_candidates"] == 0,
        json.dumps(rep["candidates"], ensure_ascii=False),
    )
    check(
        "FP shield (CN): legitimate caveats tagged as protected",
        rep["n_protected_caveats"] >= 4,
        str(rep["n_protected_caveats"]),
    )

    # Pure legitimate English caveats MUST be protected, NOT flagged as redundant defense
    en_legit = (
        "Because this was a single-center, non-randomized observational study (n = 48), causal inference is limited. "
        "No statistically significant difference was observed between dose groups (p = 0.08). "
        "Given the small subgroup sample size (n = 18), the 95% confidence interval was wide (1.1-4.9), limiting statistical power. "
        "Linearity was observed within 20-40 °C, and concentrations below 0.2 ng/mL fell below the limit of quantification. "
        "All 48 patients completed follow-up, but 3 withdrew due to adverse events."
    )
    rep_en = lint_defensive.detect(en_legit)
    check(
        "FP shield (EN): zero redundant candidates on pure scientific caveats",
        rep_en["n_candidates"] == 0,
        json.dumps(rep_en["candidates"], ensure_ascii=False),
    )
    check(
        "FP shield (EN): legitimate caveats tagged as protected",
        rep_en["n_protected_caveats"] >= 4,
        str(rep_en["n_protected_caveats"]),
    )


def test_high_recall_on_redundant_defensive_patterns():
    cn_redundant = (
        "该方法适用于所有样本，但本研究未覆盖其他人群。"
        "结果可能受到尚未测量的混杂因素影响，不能排除其他未知因素的潜在干扰。"
        "值得注意的是，不可否认的是，该发现仍需进一步大样本研究验证，尚不能得出确定结论，因此应谨慎解读。"
        "这一现象可能或许会在一定程度上产生潜在影响。\n"
        "我们的结论普遍适用于各类临床场景。然而，这并不意味着可以直接推广到不同医院。"
    )
    rep = lint_defensive.detect(cn_redundant)
    kinds = [c["kind"] for c in rep["candidates"]]
    check("Recall (CN): detects all redundant sentences", rep["n_candidates"] >= 5, str(rep["n_candidates"]))
    check("Recall (CN): flags intra-sentence overclaim_then_denial", "overclaim_then_denial" in kinds, str(kinds))
    check("Recall (CN): flags cross-sentence overclaim_then_denial pair", rep["n_cross_sentence_pairs"] == 1, str(rep["cross_sentence_pairs"]))
    groups_seen = set()
    for c in rep["candidates"]:
        groups_seen.update(c["defensive_groups"].keys())
    check(
        "Recall (CN): hits ungrounded_doubt, empty_hedging, meta_disclaimer, stacked_hedging",
        {"ungrounded_doubt", "empty_hedging", "meta_disclaimer", "stacked_hedging"}.issubset(groups_seen),
        str(groups_seen),
    )

    en_redundant = (
        "This method applies to all populations; however, our cohort did not include pediatric patients. "
        "The effect cannot be completely ruled out as an artifact of unmeasured confounders. "
        "It should be noted that these findings are preliminary in nature, should be interpreted with caution, and no definitive conclusions can be drawn. "
        "These patterns may potentially suggest a possible trend.\n"
        "Our model universally proves superiority across all clinical settings. However, this does not necessarily mean it generalizes to external hospitals."
    )
    rep_en = lint_defensive.detect(en_redundant)
    kinds_en = [c["kind"] for c in rep_en["candidates"]]
    check("Recall (EN): detects all redundant sentences", rep_en["n_candidates"] >= 5, str(rep_en["n_candidates"]))
    check("Recall (EN): flags intra-sentence overclaim_then_denial", "overclaim_then_denial" in kinds_en, str(kinds_en))
    check("Recall (EN): flags cross-sentence overclaim_then_denial pair", rep_en["n_cross_sentence_pairs"] == 1, str(rep_en["cross_sentence_pairs"]))
    groups_en = set()
    for c in rep_en["candidates"]:
        groups_en.update(c["defensive_groups"].keys())
    check(
        "Recall (EN): hits ungrounded_doubt, empty_hedging, meta_disclaimer, stacked_hedging",
        {"ungrounded_doubt", "empty_hedging", "meta_disclaimer", "stacked_hedging"}.issubset(groups_en),
        str(groups_en),
    )


def test_mixed_sentence_and_evidence_grounding():
    evidence = "研究记录：单中心回顾性观察设计，n=64，处理组均值差值 2.1（95% CI 0.8–3.4），低剂量组 p=0.08。未提及未知混杂因素。"
    mixed = (
        "值得注意的是，由于本研究为单中心回顾性观察设计（n=64），因果推断受限，因此应谨慎解读。"
        "结果可能受到尚未测量的未知混杂因素影响。"
    )
    rep = lint_defensive.detect(mixed, evidence_text=evidence)
    c0, c1 = rep["candidates"][0], rep["candidates"][1]
    check("Mixed sentence tagged mixed_review_carefully", c0["kind"] == "mixed_review_carefully", str(c0))
    check(
        "Mixed sentence exposes both defensive_groups and protection_signals",
        bool(c0["defensive_groups"]) and bool(c0["protection_signals"]),
        str(c0),
    )
    check("Evidence grounding marks grounded caveat True", c0.get("evidence_grounded") is True, str(c0))
    check("Pure ungrounded doubt tagged possible_redundant_defense", c1["kind"] == "possible_redundant_defense", str(c1))
    check(
        "Negated evidence clause ('未提及未知混杂因素') does NOT falsely ground ungrounded doubt",
        c1.get("evidence_grounded") is False,
        str(c1),
    )


def test_adversarial_false_positives_and_negatives():
    # 1. Factual 'All' cohort reporting (CN & EN) must NOT trigger overclaim_then_denial
    factual_cn = "所有纳入病例均按同一标准评分，但 2 例缺失基线影像。"
    factual_en = "All samples were assayed in triplicate, but two failed quality control."
    r_cn = lint_defensive.detect(factual_cn)
    r_en = lint_defensive.detect(factual_en)
    check("FP shield (CN): factual '所有纳入病例均...但' is not overclaim_then_denial", r_cn["n_candidates"] == 0, str(r_cn))
    check("FP shield (EN): factual 'All samples were...but' is not overclaim_then_denial", r_en["n_candidates"] == 0, str(r_en))

    # 2. Generic '本研究基于' empty disclaimer must NOT become a protected scope bound
    empty_cn = "本研究基于现有数据，尚不能得出确定结论。"
    r_empty = lint_defensive.detect(empty_cn)
    check(
        "Generic '本研究基于' empty hedge is NOT misclassified as protected scope bound",
        r_empty["n_candidates"] == 1 and r_empty["candidates"][0]["kind"] == "possible_redundant_defense",
        str(r_empty),
    )

    # 3. Newly added CN/EN defensive cues: 无法完全排除, 诚然, active-voice cannot rule out, premature, grain of salt
    extra_cn = "诚然，我们无法完全排除其他未知干扰，对此结果应持保留态度。"
    extra_en = "We cannot completely rule out bias, and it would be premature to draw firm conclusions; results should be taken with a grain of salt."
    rx_cn = lint_defensive.detect(extra_cn)
    rx_en = lint_defensive.detect(extra_en)
    check("Recall (CN): catches 诚然 / 无法完全排除 / 应持保留态度", rx_cn["n_candidates"] == 1 and len(rx_cn["candidates"][0]["defensive_groups"]) >= 3, str(rx_cn))
    check("Recall (EN): catches active 'cannot completely rule out' / premature / grain of salt", rx_en["n_candidates"] == 1 and len(rx_en["candidates"][0]["defensive_groups"]) >= 2, str(rx_en))

    # 4. Percentage ranges (10%-20% vs 10–20%), negative ranges (-0.2–-0.05), scientific notation (1.2e-5), panel refs (Fig. 2A)
    orig_num = "在 10%-20% 浓度与 −0.2–-0.05 区间下达到 p = 1.2e-5（Fig. 2A，Table S1）。"
    rev_num = "在 10–20% 浓度与 -0.2 至 -0.05 区间下达到 p = 1.2e-5（Fig. 2A，Table S1）。"
    aud_num = audit_revision.audit(orig_num, rev_num, changes=[])
    check(
        "Numeric normalizer handles 10%-20% vs 10–20%, negative ranges, 1.2e-5, Fig. 2A cleanly",
        aud_num["passed"] and aud_num["metrics"]["missing_numeric_tokens"] == [] and aud_num["metrics"]["added_numeric_tokens"] == [],
        str(aud_num),
    )

    # 5. Removing an ungrounded numerical boilerplate hedge (not in evidence) when documented in changes should warn, NOT fail exit 1
    ev_num = "研究记录：处理组均值提高 2.1（95% CI 0.8–3.4），单中心非随机设计。"
    orig_ungr = (
        "处理组均值提高 2.1（95% CI 0.8–3.4）。由于单中心非随机设计，因果推断受限。"
        "未来至少需要 5 个中心、超过 1000 例样本才能验证，因此不能排除未知混杂因素。"
    )
    rev_ungr = "处理组均值提高 2.1（95% CI 0.8–3.4）。由于单中心非随机设计，因果推断受限。"
    ch_ungr = [{
        "location": "第3句",
        "before": "未来至少需要 5 个中心、超过 1000 例样本才能验证，因此不能排除未知混杂因素。",
        "after": "（删除）",
        "type": "removed_redundant_doubt",
        "reason": "研究记录未提及 5 中心/1000 例或未知混杂因素，属无据疑虑",
        "material_basis": "evidence.md",
    }]
    aud_ungr = audit_revision.audit(orig_ungr, rev_ungr, changes=ch_ungr, evidence_text=ev_num)
    check(
        "Removing documented ungrounded numerical hedge passes with advisory warning (no false critical block)",
        aud_ungr["passed"] and any("1000" in w for w in aud_ungr["warnings"]),
        str(aud_ungr),
    )

    # 6. Phantom deletion: changes claims '（删除）' while unique sentence still exists verbatim in revised text -> MUST FAIL
    aud_phantom = audit_revision.audit(orig_ungr, orig_ungr, changes=ch_ungr, evidence_text=ev_num)
    check(
        "Auditor catches phantom deletion when before quote remains unchanged in revised text",
        not aud_phantom["passed"] and any("claims deletion" in e for e in aud_phantom["critical_issues"]),
        str(aud_phantom["critical_issues"]),
    )


def test_material_base_honest_degradation_and_required_contract():
    # 1. material_base + dict-shaped materials resolution
    case_mb = dw02_case("C11", extra={
        "material_base": "inputs/sub",
        "materials": [
            {"id": "M_EVID", "path": "evidence.md"},
            "original.txt",
        ],
    })
    res_mb = {
        "case_id": "C11",
        "result": {"text": "处理组均值高于对照组（差值 2.1）。"},
        "evidence": [{"material_id": "inputs/sub/evidence.md", "supports": "差值 2.1 来自研究记录"}],
        "changes": [{
            "location": "第2句",
            "before": "结果应谨慎解读。",
            "after": "（删除）",
            "type": "trimmed_empty_hedging",
            "reason": "空泛退让",
            "material_basis": "M_EVID §2",
        }],
        "status": {"code": "success", "reason": ""},
        "uncertainties": [],
    }
    errs_mb, warns_mb = validate_output.validate(res_mb, case_mb)
    check("Validator resolves material_base and dict-shaped materials with 0 errors/warnings", not errs_mb and not warns_mb, f"errs={errs_mb} warns={warns_mb}")

    # 2. Honest unable_to_determine with empty text preserved by assembler and accepted by validator
    draft_utd = {
        "result": {"text": ""},
        "evidence": [],
        "changes": [],
        "status": {"code": "unable_to_determine", "reason": "original.txt is missing from /input/materials"},
        "uncertainties": ["Missing required manuscript file: materials/original.txt"],
    }
    out_utd, code_utd = assemble_result.assemble(dw02_case("C12"), draft_utd)
    errs_utd, warns_utd = validate_output.validate(out_utd, dw02_case("C12"))
    check(
        "Honest unable_to_determine preserved (not downgraded to failed) and passes validator",
        code_utd == "unable_to_determine" and not errs_utd and bool(warns_utd),
        f"code={code_utd} errs={errs_utd} warns={warns_utd}",
    )

    # 3. Missing required output_contract field MUST be an error (not merely a warning)
    case_req = dw02_case("C13", extra={
        "output_contract": {
            "type": "object",
            "required": ["case_id", "result", "evidence", "changes", "status", "uncertainties", "mandatory_tag"],
            "properties": {
                "case_id": {"type": "string"},
                "result": {"type": "object"},
                "evidence": {"type": "array"},
                "changes": {"type": "array"},
                "status": {"type": "object"},
                "uncertainties": {"type": "array"},
                "mandatory_tag": {"type": "string"},
                "optional_note": {"type": "string"},
            },
        }
    })
    res_missing_req = dict(res_mb, case_id="C13")
    errs_req, warns_req = validate_output.validate(res_missing_req, case_req)
    check(
        "Missing required output_contract field produces error while missing optional field warns",
        any("mandatory_tag" in e for e in errs_req) and any("optional_note" in w for w in warns_req),
        f"errs={errs_req} warns={warns_req}",
    )

    # 4. Repeatable --evidence and --locked-file CLI flags in validate_output
    tmp = tempfile.mkdtemp(prefix="defense-multi-ev-")
    try:
        ev1 = os.path.join(tmp, "ev1.md")
        ev2 = os.path.join(tmp, "ev2.md")
        orig = os.path.join(tmp, "orig.txt")
        locked = os.path.join(tmp, "locked.txt")
        res_p = os.path.join(tmp, "res.json")
        write(ev1, "研究记录1：差值 2.1。")
        write(ev2, "研究记录2：随访 12 周，p=0.08。")
        write(orig, "处理组差值 2.1，随访 12 周，差异不显著（p=0.08）。结果应谨慎解读。")
        write(locked, "处理组差值 2.1，随访 12 周")
        res_obj = {
            "case_id": "C14",
            "result": {"text": "处理组差值 2.1，随访 12 周，差异不显著（p=0.08）。"},
            "evidence": [{"material_id": "ev1.md", "supports": "差值 2.1"}],
            "changes": [{
                "location": "第2句",
                "before": "结果应谨慎解读。",
                "after": "（删除）",
                "type": "trimmed_empty_hedging",
                "reason": "空泛退让",
                "material_basis": "ev1.md",
            }],
            "status": {"code": "success", "reason": ""},
            "uncertainties": [],
        }
        write(res_p, json.dumps(res_obj, ensure_ascii=False))
        r_ok = run_cli([
            PY, "-B", "-X", "utf8", os.path.join(ROOT, "validate_output.py"),
            res_p, "--original", orig, "--evidence", ev1, "--evidence", ev2, "--locked-file", locked,
        ])
        check("CLI validate_output supports repeatable --evidence and --locked-file (pass)", r_ok.returncode == 0, r_ok.stdout + r_ok.stderr)

        # Break locked span -> must fail exit 1
        res_obj["result"]["text"] = "处理组差值 2.1，随访期 12 周，差异不显著（p=0.08）。"
        write(res_p, json.dumps(res_obj, ensure_ascii=False))
        r_bad = run_cli([
            PY, "-B", "-X", "utf8", os.path.join(ROOT, "validate_output.py"),
            res_p, "--original", orig, "--evidence", ev1, "--evidence", ev2, "--locked-file", locked,
        ])
        check("CLI validate_output enforces --locked-file and rejects altered locked span (exit 1)", r_bad.returncode == 1, r_bad.stdout + r_bad.stderr)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_revision_fidelity_auditor():
    evidence = (
        "研究记录：处理组均值高于对照组，差值 2.1（95% CI 0.8–3.4，n=48），参考 Fig. 2 与 (Smith et al., 2023)。"
        "单中心非随机观察设计；剂量组间差异 p=0.08；测试温度范围 20-40 °C。"
    )
    original = (
        "本研究考察了处理组与对照组的差异（n=48，Fig. 2，(Smith et al., 2023)）。"
        "处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4），在 20-40 °C 范围内观察到稳定响应。"
        "该方法适用于所有样本，但本研究未覆盖其他人群。"
        "结果可能受到尚未测量的混杂因素影响，因此应谨慎解读。"
        "由于是单中心非随机观察设计，因果推断受限。剂量组间差异未达到统计学显著（p=0.08）。"
    )
    revised_good = (
        "本研究考察了处理组与对照组的差异（n=48，Fig. 2，(Smith et al., 2023)）。"
        "在本研究纳入的样本与 20–40 °C 条件下，处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4），观察到稳定响应。"
        "由于是单中心非随机观察设计，因果推断受限。剂量组间差异未达到统计学显著（p=0.08）。"
    )
    changes_good = [
        {
            "location": "第3句",
            "before": "该方法适用于所有样本，但本研究未覆盖其他人群。",
            "after": "（删除）",
            "type": "collapsed_overclaim_denial",
            "reason": "先扩大至所有样本再否认，已合并为与研究范围一致的表述",
            "material_basis": "evidence.md",
        },
        {
            "location": "第4句",
            "before": "结果可能受到尚未测量的混杂因素影响，因此应谨慎解读。",
            "after": "（删除）",
            "type": "removed_redundant_doubt",
            "reason": "研究记录未报告未知混杂因素，且“应谨慎解读”为空泛退让",
            "material_basis": "evidence.md",
        },
    ]

    aud = audit_revision.audit(original, revised_good, changes=changes_good, evidence_text=evidence)
    check("Good surgical revision passes fidelity audit", aud["passed"] is True, str(aud["critical_issues"]))
    check(
        "Range hyphen (20-40 vs 20–40) normalized without false missing number",
        aud["metrics"]["missing_numeric_tokens"] == [] and aud["metrics"]["added_numeric_tokens"] == [],
        str(aud["metrics"]),
    )
    check(
        "Redundant candidates reduced while protected caveats retained",
        aud["metrics"]["revised_defensive_candidates"] == 0 and aud["metrics"]["revised_protected_caveats"] >= 2,
        str(aud["metrics"]),
    )
    check(
        "Span-level change audit resolves exact orig_span",
        all(c["grounded"] and c["orig_span"] is not None for c in aud["change_audit"]),
        str(aud["change_audit"]),
    )

    # Zero-edit accurate manuscript must pass cleanly with zero warnings
    clean_orig = "处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）。由于是单中心非随机设计，因果推断受限。剂量组间差异未达到统计学显著（p=0.08）。"
    aud_noop = audit_revision.audit(clean_orig, clean_orig, changes=[], evidence_text=evidence)
    check("Zero-edit accurate manuscript passes with 0 issues & 0 warnings", aud_noop["passed"] and not aud_noop["warnings"], str(aud_noop))

    # Adversarial 1: Dropped p-value / CI number
    rev_drop_num = revised_good.replace("p=0.08", "无显著差异")
    aud1 = audit_revision.audit(original, rev_drop_num, changes=changes_good, evidence_text=evidence)
    check("Auditor catches dropped numeric token (0.08)", not aud1["passed"] and "0.08" in aud1["metrics"]["missing_numeric_tokens"], str(aud1))

    # Adversarial 2: Fabricated ungrounded number & citation
    rev_fab = revised_good + " 外部验证有效率达 98.7% [99]。"
    aud2 = audit_revision.audit(original, rev_fab, changes=changes_good, evidence_text=evidence)
    check("Auditor catches fabricated ungrounded number and citation", not aud2["passed"] and len(aud2["critical_issues"]) >= 2, str(aud2["critical_issues"]))

    # Adversarial 3: Dropped design boundary
    rev_drop_limit = revised_good.replace("由于是单中心非随机观察设计，因果推断受限。", "")
    aud3 = audit_revision.audit(original, rev_drop_limit, changes=changes_good, evidence_text=evidence)
    check(
        "Auditor catches deleted study design boundary",
        not aud3["passed"] and "design_boundary" in aud3["metrics"]["dropped_protected_groups"],
        str(aud3),
    )

    # Adversarial 4: Hallucinated before quote in changes
    bad_changes = [dict(changes_good[0], before="原稿中根本不存在的句子。")]
    aud4 = audit_revision.audit(original, revised_good, changes=bad_changes, evidence_text=evidence)
    check("Auditor catches hallucinated changes[].before quote", not aud4["passed"], str(aud4["critical_issues"]))

    # Adversarial 5: Claimed kept_necessary_limit when span actually removed
    fake_kept = [{
        "location": "第5句",
        "before": "由于是单中心非随机观察设计，因果推断受限。",
        "after": "由于是单中心非随机观察设计，因果推断受限。",
        "type": "kept_necessary_limit",
        "reason": "保留设计边界",
        "material_basis": "original.txt",
    }]
    aud5 = audit_revision.audit(original, rev_drop_limit, changes=fake_kept, evidence_text=evidence)
    check("Auditor catches false kept_necessary_limit claim", not aud5["passed"], str(aud5["critical_issues"]))

    # Adversarial 6: Locked verbatim span altered
    locked = ["处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）"]
    aud6_ok = audit_revision.audit(original, revised_good, changes=changes_good, evidence_text=evidence, locked_spans=locked)
    aud6_bad = audit_revision.audit(original, revised_good.replace("差值 2.1", "相差 2.1"), changes=changes_good, evidence_text=evidence, locked_spans=locked)
    check("Auditor enforces editor-locked verbatim spans", aud6_ok["passed"] and not aud6_bad["passed"], str(aud6_bad["critical_issues"]))

    # Adversarial 7: Claim inflation warning
    rev_inflate = revised_good + " 这完全证实了该干预方案在所有临床条件下均有效。"
    aud7 = audit_revision.audit(original, rev_inflate, changes=changes_good, evidence_text=evidence)
    check("Auditor warns on newly introduced overclaims", bool(aud7["metrics"]["new_overclaims"]), str(aud7["warnings"]))

    # Adversarial 8: Over-deletion / summary rejection
    aud8 = audit_revision.audit(original, "处理组优于对照组。", changes=[], evidence_text=evidence)
    check("Auditor rejects summary-length over-deletion", not aud8["passed"], str(aud8["critical_issues"]))

    # Adversarial 9: Change-list masquerading as revised prose
    fake_prose = "修改清单：\n- 删除：第3句\n- 修改：第4句\n- 改动：合并两句"
    check("Anti-changelist guard catches bulleted edit summary", audit_revision.looks_like_change_list_not_prose(fake_prose))


def test_arbitrary_contract_schemas_and_validator():
    revised = "处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）。由于是单中心非随机设计，因果推断受限。"
    base_draft = {
        "result": {"text": revised},
        "evidence": [{"material_id": "materials/evidence.md", "supports": "核心差值与置信区间来自研究记录"}],
        "changes": [{
            "location": "第2句",
            "before": "结果可能受未知混杂因素影响。",
            "after": "（删除）",
            "type": "removed_redundant_doubt",
            "reason": "材料未提及该混杂因素",
            "material_basis": "materials/evidence.md",
        }],
        "status": "success",  # string status in draft must work cleanly!
        "uncertainties": [],
    }

    # 1. Real DW02 case (output_mode: null, no output_contract key)
    case_dw02 = dw02_case("C02")
    out1, code1 = assemble_result.assemble(case_dw02, base_draft)
    errs1, warns1 = validate_output.validate(out1, case_dw02)
    check(
        "DW02 default contract upgrades string draft status to {code: success} without degradation",
        code1 == "success" and out1["status"] == {"code": "success", "reason": ""} and not errs1 and not warns1,
        f"status={out1['status']} errs={errs1} warns={warns1}",
    )

    # 2. JSON-Schema style output_contract with string status + extra field
    case_js = dw02_case("C09", extra={
        "output_contract": {
            "type": "object",
            "required": ["case_id", "result", "evidence", "changes", "status", "uncertainties", "editorial_note"],
            "properties": {
                "case_id": {"type": "string"},
                "result": {"type": "object"},
                "evidence": {"type": "array"},
                "changes": {"type": "array"},
                "status": {"type": "string"},
                "uncertainties": {"type": "array"},
                "editorial_note": {"type": "string"},
            },
        }
    })
    out2, code2 = assemble_result.assemble(case_js, base_draft)
    errs2, warns2 = validate_output.validate(out2, case_js)
    check(
        "JSON-Schema contract preserves string status and records missing extra field honestly",
        out2["status"] == "success" and out2["editorial_note"] is None and len(out2["uncertainties"]) == 1 and not errs2,
        f"out={out2} errs={errs2} warns={warns2}",
    )

    # 3. List-of-dicts output_contract with provided extra field
    case_list = dw02_case("C10", extra={
        "required_output_fields": [{"name": "case_id"}, {"field": "reviewer_summary"}]
    })
    draft_with_extra = dict(base_draft, reviewer_summary="已清理空泛退让，保留真实设计边界。")
    out3, _ = assemble_result.assemble(case_list, draft_with_extra)
    errs3, warns3 = validate_output.validate(out3, case_list)
    check(
        "List-of-dicts contract passes through extra draft fields cleanly",
        out3["reviewer_summary"] == "已清理空泛退让，保留真实设计边界。" and not errs3 and not warns3,
        f"errs={errs3} warns={warns3}",
    )

    # 4. Validator catches non-finite float (NaN) and change-list text
    nan_res = dict(out1, score=float("nan"))
    errs_nan, _ = validate_output.validate(nan_res, case_dw02)
    check("Validator rejects NaN numeric values", any("NaN" in e for e in errs_nan), str(errs_nan))

    list_res = dict(out1, result={"text": "改动说明：\n- 删除：第1句\n- 修改：第2句"})
    errs_list, _ = validate_output.validate(list_res, case_dw02)
    check("Validator rejects change-list masquerading as result.text", bool(errs_list), str(errs_list))


def test_cli_end_to_end():
    tmp = tempfile.mkdtemp(prefix="defense-selftest-")
    try:
        case_path = os.path.join(tmp, "case.json")
        orig_path = os.path.join(tmp, "materials", "original.txt")
        ev_path = os.path.join(tmp, "materials", "evidence.md")
        lint_out = os.path.join(tmp, "work", "lint_report.json")
        draft_path = os.path.join(tmp, "work", "draft.json")
        audit_out = os.path.join(tmp, "work", "audit_report.json")
        result_path = os.path.join(tmp, "output", "result.json")

        write(case_path, json.dumps(dw02_case("C01"), ensure_ascii=False, indent=2))
        ev_text = "研究记录：处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）。单中心非随机设计；剂量组间 p=0.08。\n"
        orig_text = (
            "本研究考察了处理组与对照组的差异。处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）。"
            "该方法适用于所有样本，但本研究未覆盖其他人群。结果可能受到尚未测量的混杂因素影响，因此应谨慎解读。"
            "由于是单中心非随机设计，因果推断受限。剂量组间差异未达到统计学显著（p=0.08）。\n"
        )
        revised_text = (
            "本研究考察了处理组与对照组的差异。处理组均值高于对照组（差值 2.1，95% CI 0.8–3.4）。"
            "由于是单中心非随机设计，因果推断受限。剂量组间差异未达到统计学显著（p=0.08）。\n"
        )
        write(ev_path, ev_text)
        write(orig_path, orig_text)

        # 1. CLI lint (non-mutating)
        r = run_cli([PY, "-B", os.path.join(SCRIPTS, "lint_defensive.py"), orig_path, "--evidence", ev_path, "--json", lint_out, "--quiet"])
        check("CLI lint_defensive exits 0 and writes JSON", r.returncode == 0 and os.path.isfile(lint_out), r.stderr)
        with open(orig_path, "r", encoding="utf-8") as f:
            check("CLI lint_defensive does not mutate original", f.read() == orig_text)

        # 2. CLI audit_revision (pass + fail exit code 1)
        draft = {
            "result": {"text": revised_text},
            "evidence": [
                {"material_id": "materials/evidence.md", "supports": "差值 2.1、95% CI 0.8–3.4、单中心非随机设计与 p=0.08 来自研究记录"},
                {"material_id": "materials/original.txt", "supports": "原稿结构与保留句来自原文"},
            ],
            "changes": [
                {
                    "location": "第3句",
                    "before": "该方法适用于所有样本，但本研究未覆盖其他人群。",
                    "after": "（删除）",
                    "type": "collapsed_overclaim_denial",
                    "reason": "先扩大到所有样本再否认，材料仅支持本研究样本",
                    "material_basis": "materials/evidence.md",
                },
                {
                    "location": "第4句",
                    "before": "结果可能受到尚未测量的混杂因素影响，因此应谨慎解读。",
                    "after": "（删除）",
                    "type": "removed_redundant_doubt",
                    "reason": "研究记录未报告该混杂因素，且为空泛退让",
                    "material_basis": "materials/evidence.md",
                },
            ],
            "status": {"code": "success", "reason": ""},
            "uncertainties": [],
        }
        write(draft_path, json.dumps(draft, ensure_ascii=False, indent=2))
        r = run_cli([
            PY, "-B", os.path.join(SCRIPTS, "audit_revision.py"),
            "--original", orig_path, "--draft", draft_path, "--evidence", ev_path, "--out", audit_out, "--quiet",
        ])
        check("CLI audit_revision passes on valid revision (exit 0)", r.returncode == 0 and os.path.isfile(audit_out), r.stderr)

        # 3. CLI assemble + validate with --original & --evidence
        r = run_cli([PY, "-B", os.path.join(SCRIPTS, "assemble_result.py"), "--case", case_path, "--draft", draft_path, "--out", result_path])
        check("CLI assemble_result exits 0", r.returncode == 0 and os.path.isfile(result_path), r.stderr)

        r = run_cli([
            PY, "-B", os.path.join(ROOT, "validate_output.py"),
            result_path, "--case", case_path, "--original", orig_path, "--evidence", ev_path,
        ])
        check("CLI validate_output passes end-to-end with fidelity check (exit 0)", r.returncode == 0, r.stdout + r.stderr)

        # 4. Adversarial CLI error handling (zero tracebacks)
        broken = os.path.join(tmp, "broken.json")
        write(broken, "{not valid json")
        r = run_cli([PY, "-B", os.path.join(ROOT, "validate_output.py"), broken])
        check("CLI malformed JSON exits 2 cleanly", r.returncode == 2 and "Traceback" not in r.stdout + r.stderr, r.stdout + r.stderr)

        bin_draft = os.path.join(tmp, "bin.txt")
        with open(bin_draft, "wb") as f:
            f.write(b"\xff\xfe\x00\x01binary")
        r = run_cli([PY, "-B", os.path.join(SCRIPTS, "lint_defensive.py"), bin_draft])
        check("CLI binary draft exits 2 cleanly", r.returncode == 2 and "Traceback" not in r.stdout + r.stderr, r.stdout + r.stderr)

        # 5. Adversarial CLI: empty revised text -> assembled failed -> validator rejects (exit 1)
        bad_draft = dict(draft, result={"text": "   "}, status={"code": "success", "reason": ""})
        bad_draft_path = os.path.join(tmp, "bad_draft.json")
        bad_res_path = os.path.join(tmp, "bad_result.json")
        write(bad_draft_path, json.dumps(bad_draft, ensure_ascii=False))
        r1 = run_cli([PY, "-B", os.path.join(SCRIPTS, "assemble_result.py"), "--case", case_path, "--draft", bad_draft_path, "--out", bad_res_path])
        r2 = run_cli([PY, "-B", os.path.join(ROOT, "validate_output.py"), bad_res_path, "--case", case_path])
        check("CLI empty text rejected by validator (exit 1)", r1.returncode == 0 and r2.returncode == 1, r2.stdout + r2.stderr)

        # 6. Adversarial CLI: missing file exits 2 cleanly
        r = run_cli([PY, "-B", os.path.join(ROOT, "validate_output.py"), os.path.join(tmp, "missing.json")])
        check("CLI missing result file exits 2 cleanly", r.returncode == 2 and "Traceback" not in r.stdout + r.stderr, r.stdout + r.stderr)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    test_bilingual_sentence_splitting()
    test_false_positive_protection_on_legitimate_caveats()
    test_high_recall_on_redundant_defensive_patterns()
    test_mixed_sentence_and_evidence_grounding()
    test_adversarial_false_positives_and_negatives()
    test_revision_fidelity_auditor()
    test_arbitrary_contract_schemas_and_validator()
    test_material_base_honest_degradation_and_required_contract()
    test_cli_end_to_end()

    print("\nTOTAL: %d passed, %d failed" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
