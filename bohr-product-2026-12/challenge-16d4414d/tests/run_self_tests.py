#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测：16d4414d 论文逻辑与论证审查（纯标准库，python -B 运行）。

用法: python -B -X utf8 tests/run_self_tests.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "scripts" / "argument_audit.py"
VALIDATE = ROOT / "scripts" / "validate_output.py"
EX = ROOT / "examples"
PASSED = []
FAILED = []


def run(args, cwd=None):
    p = subprocess.run([sys.executable, "-B", "-X", "utf8"] + args,
                       cwd=str(cwd or ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout, p.stderr


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check(cond, msg):
    if cond:
        PASSED.append(msg)
    else:
        FAILED.append(msg)


def write(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")


def case_with_material(tmp, case_id, paper, contract, extra_case=None):
    d = Path(tmp) / case_id
    d.mkdir(parents=True, exist_ok=True)
    write(d / "paper.md", paper)
    c = {"case_id": case_id, "materials": [{"path": "paper.md", "type": "paper"}],
         "output_contract": contract}
    if extra_case:
        c.update(extra_case)
    write(d / "case.json", json.dumps(c, ensure_ascii=False, indent=2))
    return d


def main():
    work = Path(tempfile.mkdtemp(prefix="aud16_selftest_"))
    try:
        # T1 公开示例（自造对抗论文）
        out1 = work / "t1"
        rc, so, se = run([str(AUDIT), "review", "--input", str(EX / "example_case.json"),
                          "--input-dir", str(EX), "--outdir", str(out1), "--strict"])
        check(rc == 0, "T1 review rc=0 (%s)" % rc)
        r1 = load(out1 / "result.json")
        kinds = {f["kind"] for f in r1["findings"]}
        check(r1["status"] == "answered", "T1 status=answered")
        check(r1["case_id"] == "example-logic-001", "T1 case_id at top level")
        check(all(k in r1 for k in r1["output_contract_fields"]),
              "T1 all output_contract fields present at top level: %s" % r1["output_contract_fields"])
        check(r1["result"].get("case_id") is None, "T1 result object holds report, not duplicate case_id")
        check(all(k in kinds for k in ("causal_overreach", "novelty_or_strength_unsupported",
                                       "promise_not_delivered", "sample_size_mismatch",
                                       "metric_value_mismatch", "citation_reference_missing")),
              "T1 planted finding kinds all present: %s" % sorted(kinds))
        check(len(r1["findings"]) >= 8, "T1 findings >=8 (%d)" % len(r1["findings"]))
        check(len(r1["claims"]) >= 5, "T1 claims >=5 (%d)" % len(r1["claims"]))
        check(r1["output_contract_unbound"] == [], "T1 no unbound contract fields")
        for f in r1["findings"]:
            if f["needs_review"]:
                check(f["severity"] in ("minor", "suggestion", "major"), "T1 needs_review severity ok")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(EX / "example_case.json"),
                             "--input-dir", str(EX), "--result", str(out1 / "result.json")])
        check(vrc == 0, "T1 validator rc=0 (%s)" % vrc)
        # 每条 finding 的 quote 与偏移一致
        paper_text = (EX / "example_paper.md").read_text(encoding="utf-8")
        ok_quote = all(paper_text[f["location"]["char_start"]:f["location"]["char_end"]]
                       == f["location"]["quote"] for f in r1["findings"])
        check(ok_quote, "T1 all finding offsets match quote")
        check(not any(f["kind"] == "causal_overreach" and f["needs_review"] for f in r1["findings"]),
              "T1 causal_overreach 不标记 needs_review")
        check(all("%s" not in f["suggestion"] for f in r1["findings"]),
              "T1 novelty/strength suggestion has no %s residue")

        # T2 英文论文 + list 形状契约（含未绑定字段）
        contract2 = ["case_id", "status", "findings", "claims", "result", "summary", "custom_note"]
        eng = """# Effects of X on Y: an observational study

## Abstract
We aimed to examine the effect of X on Y. We report that X causes Y improvement (n=80). Accuracy was 91%.

## Methods
This was a cross-sectional survey of 80 patients. We used correlation analysis.

## Results
In total 78 patients were analyzed. Accuracy was 88%. We found that X was associated with Y (p=0.03).

## Conclusion
X causes Y improvement; this is the first study to prove it.
"""
        d2 = case_with_material(work, "t2", eng, contract2, {"case_id": "eng-001"})
        out2 = work / "t2_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d2 / "case.json"),
                          "--input-dir", str(d2), "--outdir", str(out2)])
        check(rc == 0, "T2 review rc=0 (%s)" % rc)
        r2 = load(out2 / "result.json")
        k2 = {f["kind"] for f in r2["findings"]}
        check(r2["status"] == "partial", "T2 status=partial (unbound contract field)")
        check(r2["output_contract_unbound"] == ["custom_note"], "T2 unbound=['custom_note']: %s" % r2["output_contract_unbound"])
        check("custom_note" in r2 and r2["custom_note"] is None, "T2 unbound field present at top level as null")
        check("summary" in r2["result"], "T2 summary results listed")
        check("causal_overreach" in k2, "T2 causal_overreach detected (%s)" % sorted(k2))
        check("novelty_or_strength_unsupported" in k2, "T2 novelty/strength detected")
        check("sample_size_mismatch" in k2, "T2 sample size mismatch (80 vs 78)")
        check("metric_value_mismatch" in k2, "T2 metric mismatch (91 vs 88)")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d2 / "case.json"),
                             "--input-dir", str(d2), "--result", str(out2 / "result.json")])
        check(vrc == 0, "T2 validator rc=0 (%s) %s" % (vrc, vse.strip()[:200]))
        # 不误报：结论中因果句（first/prove）两条 finding
        check(any(f["kind"] == "causal_overreach" and f["location"]["section_id"] == "S5" for f in r2["findings"]),
              "T2 causal_overreach on conclusion section")

        # T3 随机对照：不误报 causal_overreach
        rct = """## Abstract
We aimed to test whether treatment causes improvement. We found that treatment caused significant improvement (p<0.01).

## Methods
We conducted a randomized controlled trial of 60 patients and measured outcomes at baseline.

## Results
We found that treatment improved outcomes in 60 patients (p<0.01).

## Conclusion
Treatment causes improvement.
"""
        contract3 = {"case_id": "", "status": "", "findings": [], "claims": [], "result": {},
                     "sources": [], "uncertainties": []}
        d3 = case_with_material(work, "t3", rct, contract3, {"case_id": "rct-001"})
        out3 = work / "t3_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d3 / "case.json"),
                          "--input-dir", str(d3), "--outdir", str(out3)])
        check(rc == 0, "T3 review rc=0 (%s)" % rc)
        r3 = load(out3 / "result.json")
        check(r3["status"] == "answered", "T3 status=answered")
        check(all(f["kind"] != "causal_overreach" for f in r3["findings"]),
              "T3 no causal_overreach for RCT: %s" % [f["kind"] for f in r3["findings"]])
        check(r3["findings"] == [], "T3 clean RCT yields 0 findings (%d)" % len(r3["findings"]))
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d3 / "case.json"),
                             "--input-dir", str(d3), "--result", str(out3 / "result.json")])
        check(vrc == 0, "T3 validator rc=0 (%s)" % vrc)

        # T4 缺材料
        d4 = work / "t4"
        write(d4 / "case.json", json.dumps({
            "case_id": "missing-001", "materials": [{"path": "missing.pdf", "type": "paper"}],
            "output_contract": {"case_id": "", "status": "", "findings": [], "claims": [],
                                "result": {}, "sources": [], "uncertainties": []},
        }, ensure_ascii=False))
        out4 = work / "t4_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d4 / "case.json"),
                          "--input-dir", str(d4), "--outdir", str(out4)])
        check(rc == 0, "T4 review rc=0 (%s)" % rc)
        r4 = load(out4 / "result.json")
        check(r4["status"] == "insufficient_evidence", "T4 status=insufficient_evidence: %s" % r4["status"])
        check(r4["findings"] == [] and r4["claims"] == [], "T4 no fabricated findings/claims")
        check(any(u.get("kind") == "material_unreadable" for u in r4["uncertainties"]),
              "T4 material_unreadable uncertainty recorded")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d4 / "case.json"),
                             "--input-dir", str(d4), "--result", str(out4 / "result.json")])
        check(vrc == 0, "T4 validator rc=0 (%s)" % vrc)

        # T5 非法 JSON
        d5 = work / "t5"
        d5.mkdir(parents=True)
        write(d5 / "case.json", "{not valid json")
        out5 = work / "t5_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d5 / "case.json"),
                          "--input-dir", str(d5), "--outdir", str(out5)])
        check(rc == 0, "T5 non-strict rc=0 (%s)" % rc)
        check("Traceback" not in se and "Traceback" not in so, "T5 no traceback")
        r5 = load(out5 / "result.json")
        check(r5["status"] == "input_error", "T5 status=input_error")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d5 / "case.json"),
                             "--input-dir", str(d5), "--result", str(out5 / "result.json")])
        check(vrc == 0, "T5 validator rc=0 (%s)" % vrc)
        out5s = work / "t5s_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d5 / "case.json"),
                          "--input-dir", str(d5), "--outdir", str(out5s), "--strict"])
        check(rc == 2, "T5 strict rc=2 (%s)" % rc)
        check((out5s / "result.json").exists(), "T5 strict still writes result.json")

        # T6 顶层列表
        d6 = work / "t6"
        d6.mkdir(parents=True)
        write(d6 / "case.json", "[1, 2, 3]")
        out6 = work / "t6_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d6 / "case.json"),
                          "--input-dir", str(d6), "--outdir", str(out6)])
        check(rc == 0 and "Traceback" not in se, "T6 list case rc=0 no traceback")
        r6 = load(out6 / "result.json")
        check(r6["status"] == "input_error", "T6 status=input_error")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d6 / "case.json"),
                             "--input-dir", str(d6), "--result", str(out6 / "result.json")])
        check(vrc == 0, "T6 validator rc=0 (%s)" % vrc)

        # T7 无 output_contract
        d7 = work / "t7"
        d7.mkdir(parents=True)
        write(d7 / "paper.md", "摘要：结果显示准确率 90%，样本 120 名大学生。\n方法：横断面问卷调查。\n结果：准确率 90%。\n")
        write(d7 / "case.json", json.dumps({"case_id": "nocontract", "materials": [{"path": "paper.md"}]},
                                           ensure_ascii=False))
        out7 = work / "t7_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d7 / "case.json"),
                          "--input-dir", str(d7), "--outdir", str(out7)])
        check(rc == 0, "T7 review rc=0 (%s)" % rc)
        r7 = load(out7 / "result.json")
        check(r7["status"] == "partial", "T7 status=partial (%s)" % r7["status"])
        check(any("output_contract" in (u.get("detail", "") + u.get("kind", "")) for u in r7["uncertainties"]),
              "T7 warning about missing output_contract")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d7 / "case.json"),
                             "--input-dir", str(d7), "--result", str(out7 / "result.json")])
        check(vrc == 0, "T7 validator rc=0 (%s)" % vrc)

        # T8 未知契约字段
        contract8 = {"case_id": "", "status": "", "findings": [], "claims": [], "result": {},
                     "sources": [], "uncertainties": [], "verdict": "", "confidence_score": 0}
        d8 = case_with_material(work, "t8", "摘要：结果显示准确率 90%。\n方法：横断面调查 120 名大学生。\n", contract8,
                                {"case_id": "unk-001"})
        out8 = work / "t8_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d8 / "case.json"),
                          "--input-dir", str(d8), "--outdir", str(out8)])
        check(rc == 0, "T8 review rc=0 (%s)" % rc)
        r8 = load(out8 / "result.json")
        check(r8["status"] == "partial", "T8 status=partial")
        check(r8["output_contract_unbound"] == ["confidence_score", "verdict"],
              "T8 unbound sorted: %s" % r8["output_contract_unbound"])
        check(r8.get("verdict") is None and r8.get("confidence_score") is None,
              "T8 unknown contract fields present as null")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d8 / "case.json"),
                             "--input-dir", str(d8), "--result", str(out8 / "result.json")])
        check(vrc == 0, "T8 validator rc=0 (%s) %s" % (vrc, vse.strip()[:200]))

        # T9 超长文本 400 句不截断
        long_paper = "\n".join("结果显示，指标 %d 提升。" % i for i in range(400))
        d9 = case_with_material(work, "t9", long_paper, contract3, {"case_id": "long-001"})
        out9 = work / "t9_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d9 / "case.json"),
                          "--input-dir", str(d9), "--outdir", str(out9)])
        check(rc == 0, "T9 review rc=0 (%s)" % rc)
        r9 = load(out9 / "result.json")
        check(len(r9["claims"]) == 400, "T9 400 claims retained (%d)" % len(r9["claims"]))
        st9 = load(out9 / "paper_structure.json")
        check(len(st9["sentences"]) == 400, "T9 400 sentences in structure (%d)" % len(st9["sentences"]))
        check(len(r9["coverage"]) >= 7, "T9 coverage checks present")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d9 / "case.json"),
                             "--input-dir", str(d9), "--result", str(out9 / "result.json")])
        check(vrc == 0, "T9 validator rc=0 (%s) %s" % (vrc, vse.strip()[:200]))

        # T10 篡改结果 → validator 必须失败
        tampered = load(out1 / "result.json")
        tampered["findings"][0]["location"]["quote"] = "完全不存在的一句"
        tampered["findings"][0]["location"]["char_start"] = 0
        tampered["findings"][0]["location"]["char_end"] = 8
        write(work / "tampered.json", json.dumps(tampered, ensure_ascii=False))
        vrc, vso, vse = run([str(VALIDATE), "--input", str(EX / "example_case.json"),
                             "--input-dir", str(EX), "--result", str(work / "tampered.json")])
        check(vrc == 1, "T10 validator catches tampered quote rc=1 (%s)" % vrc)
        check("quote" in (vso + vse), "T10 quote error reported")

        # T11 inspect
        rc, so, se = run([str(AUDIT), "inspect", "--input", str(EX / "example_case.json"),
                          "--input-dir", str(EX), "--out", str(work / "inspect.json")])
        check(rc == 0, "T11 inspect rc=0 (%s)" % rc)
        ins = load(work / "inspect.json")
        check(ins["tool_version"] == "1.1.0", "T11 tool version reported")
        check(ins["primary"] == "example_paper.md" and ins["primary_chars"] > 100, "T11 primary detected")
        check(any("example_paper.md" in m["path"] for m in ins["materials"]), "T11 primary material listed")
        rc, so, se = run([str(AUDIT), "--version"])
        check(rc == 0 and "1.1.0" in so, "T11 --version rc=0")

        # T12 case 顶层内联正文
        d12 = work / "t12"
        d12.mkdir(parents=True)
        write(d12 / "case.json", json.dumps({
            "case_id": "inline-001", "paper_text": "摘要：本研究旨在探究 A 与 B 的关系。\n方法：横断面问卷调查，120 名大学生。\n结果：结果显示准确率 90%。\n结论：A 导致 B 改善。\n",
            "output_contract": contract3,
        }, ensure_ascii=False))
        out12 = work / "t12_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d12 / "case.json"),
                          "--input-dir", str(d12), "--outdir", str(out12)])
        check(rc == 0, "T12 inline review rc=0 (%s)" % rc)
        r12 = load(out12 / "result.json")
        check(r12["status"] == "answered", "T12 status=answered")
        check(len(r12["claims"]) >= 2, "T12 inline claims >=2 (%d)" % len(r12["claims"]))
        check(any(m["material_id"] == "paper_inline" for m in r12["sources"]),
              "T12 inline material in sources")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d12 / "case.json"),
                             "--input-dir", str(d12), "--result", str(out12 / "result.json")])
        check(vrc == 0, "T12 validator rc=0 (%s) %s" % (vrc, vse.strip()[:200]))

        # T13 中英文研究目的/疑问句中的因果词不是作者因果断言
        purpose_sentences = [
            "This cross-sectional survey examined whether sleep deprivation causes cognitive impairment.",
            "We investigated whether sleep deprivation causes cognitive impairment.",
            "We assessed whether sleep deprivation leads to cognitive impairment.",
            "Does sleep deprivation cause cognitive impairment?",
            "本研究旨在考察睡眠剥夺是否导致认知功能下降。",
            "本研究评估睡眠不足能否导致认知下降。",
            "本研究探究睡眠剥夺与认知障碍有无因果关系。",
            "睡眠剥夺是否导致认知障碍？",
            # reviewer-alpha 交叉验证发现的 10 种非断言句式（E1–E10）。
            "Whether stress causes insomnia remains unclear.",
            "It remains unclear whether stress causes insomnia.",
            "It is unknown if stress causes insomnia.",
            "It is uncertain whether stress causes insomnia.",
            "The question of whether stress causes insomnia has not been answered.",
            "We asked whether stress causes insomnia.",
            "This work addresses whether stress causes insomnia.",
            "压力是否导致失眠尚不清楚。",
            "尚不清楚压力是否导致失眠。",
            "压力会导致失眠吗？",
            # 句首 Whether 并列主语从句、让步内部 or 分句、直接疑问与局限性否定不误报为因果断言/强断言。
            "Whether stress, anxiety, or fatigue causes insomnia remains unclear.",
            "Whether stress causes insomnia, as noted in prior studies, remains unclear.",
            "Whether sleep is short, or causes fragmentation, sleep duration varies.",
            "Whether sleep is restricted, or stress causes insomnia?",
            "Our cross-sectional design cannot prove that stress causes insomnia.",
            "横断面设计无法证明压力导致失眠。",
        ]
        purpose_paper = """## Abstract
%s
Smith et al. (2020) showed that stress causes insomnia.

## Methods
This was a cross-sectional survey of 80 participants.

## Results
No significant differences were observed.

## Conclusion
Further research is needed.
""" % "\n".join(purpose_sentences)
        d13 = case_with_material(work, "t13", purpose_paper, contract3, {"case_id": "purpose-negative"})
        out13 = work / "t13_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d13 / "case.json"),
                          "--input-dir", str(d13), "--outdir", str(out13)])
        check(rc == 0, "T13 purpose review rc=0 (%s) %s" % (rc, se.strip()[:160]))
        r13 = load(out13 / "result.json")
        purpose_claims = [c for c in r13["claims"] if c["quote"] in purpose_sentences]
        check(len(purpose_claims) == len(purpose_sentences),
              "T13 all purpose/question sentences enumerated (%d/%d)"
              % (len(purpose_claims), len(purpose_sentences)))
        check(all(not c["causal"] for c in purpose_claims),
              "T13 no purpose/question claim marked causal: %s" % [
                  (c["quote"], c["type"]) for c in purpose_claims if c["causal"]])
        causal13 = [f for f in r13["findings"] if f["kind"] == "causal_overreach"]
        check(causal13 == [], "T13 zero causal_overreach false positives: %s" % causal13)
        strength13 = [f for f in r13["findings"] if f["kind"] == "novelty_or_strength_unsupported"]
        check(strength13 == [], "T13 zero novelty/strength false positives on cannot prove: %s" % strength13)
        smith_claims = [c for c in r13["claims"] if "Smith et al." in c["quote"]]
        check(len(smith_claims) == 1 and smith_claims[0]["attribution"] == "cited_source",
              "T13 Smith et al. kept intact as cited_source: %s" % smith_claims)
        check(not any(f["severity"] == "major" and not f["needs_review"]
                      and f["kind"] == "causal_overreach" for f in r13["findings"]),
              "T13 no major non-review causal_overreach")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d13 / "case.json"),
                             "--input-dir", str(d13), "--result", str(out13 / "result.json")])
        check(vrc == 0, "T13 validator rc=0 (%s) %s" % (vrc, vso[:160]))

        # T14 同句另有真实因果结论时仍保留阳性对照
        positive_snippets = [
            "We found that sleep deprivation causes cognitive impairment.",
            "We investigated whether sleep deprivation causes cognitive impairment and found that it causes memory decline.",
            "本研究考察睡眠剥夺是否导致认知障碍，结果显示睡眠剥夺导致记忆下降。",
            "Our results show that sleep deprivation causes cognitive impairment.",
            "This study shows that sleep deprivation causes memory decline.",
            "We found that sleep deprivation causes cognitive impairment, but does sleep deprivation cause memory decline?",
            "我们证实睡眠剥夺导致认知障碍，但睡眠剥夺是否导致记忆下降？",
            "Stress causes insomnia if sleep is restricted.",
            "Whether or not sleep is restricted, stress causes insomnia.",
            "Whether sleep is restricted or not, stress causes insomnia.",
            "Whether sleep is restricted, stress causes insomnia.",
            "Whether sleep is restricted or sufficient, stress causes insomnia.",
            "Whether sleep deprivation causes cognitive impairment, stress causes insomnia.",
            "Whether sleep is short, or causes fragmentation, stress causes insomnia.",
            "Regardless of whether sleep is restricted, stress causes insomnia.",
            "Whether stress causes insomnia remains unclear, but we found that stress causes it.",
            "我们证实压力导致失眠，但压力会导致失眠吗？",
        ]
        positive_paper = """## Abstract
%s

## Methods
This cross-sectional survey included 90 participants.

## Results
We found an association between sleep deprivation and cognitive impairment.

## Conclusion
Sleep deprivation causes cognitive impairment.
""" % "\n".join(positive_snippets)
        d14 = case_with_material(work, "t14", positive_paper, contract3, {"case_id": "purpose-positive"})
        out14 = work / "t14_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d14 / "case.json"),
                          "--input-dir", str(d14), "--outdir", str(out14)])
        check(rc == 0, "T14 positive review rc=0 (%s) %s" % (rc, se.strip()[:160]))
        r14 = load(out14 / "result.json")
        causal14 = [f for f in r14["findings"] if f["kind"] == "causal_overreach"]
        for i, snippet in enumerate(positive_snippets):
            check(any(f["location"]["quote"] == snippet for f in causal14),
                  "T14 positive causal control %d retained" % (i + 1))
        mixed = [c for c in r14["claims"] if "whether" in c["quote"] or "是否" in c["quote"]]
        check(any(c["causal"] and c["type"] == "causal_claim" for c in mixed),
              "T14 mixed purpose+conclusion sentence remains causal_claim")
        check(all("%s" not in f["suggestion"] for f in r14["findings"]),
              "T14 no unformatted %s suggestion residue")
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d14 / "case.json"),
                             "--input-dir", str(d14), "--result", str(out14 / "result.json")])
        check(vrc == 0, "T14 validator rc=0 (%s) %s" % (vrc, vso[:160]))

        # T15 自动扫描跳过生成物，但保留显式声明的合法 JSON 材料
        d15 = work / "t15"
        write(d15 / "case.json", json.dumps({
            "case_id": "scan-clean", "materials": [{"path": "declared.json", "type": "paper"}],
            "output_contract": contract3,
        }, ensure_ascii=False))
        write(d15 / "declared.json", json.dumps({"paper_text": "Declared legitimate JSON material."}))
        write(d15 / "notes.md", "Additional readable notes.")
        for name in ("result.json", "audit.json", "claims.json", "paper_structure.json",
                     "structure.json", "inspect.json", "validation_report.json"):
            write(d15 / name, json.dumps({"paper_text": "POLLUTION", "result": {"paper_text": "POLLUTION"}}))
        rc, so, se = run([str(AUDIT), "inspect", "--input", str(d15 / "case.json"),
                          "--input-dir", str(d15), "--out", str(work / "inspect15.json")])
        check(rc == 0, "T15 inspect scan rc=0 (%s)" % rc)
        ins15 = load(work / "inspect15.json")
        scanned_names = {Path(m["path"]).name for m in ins15["materials"]}
        check(scanned_names == {"declared.json", "notes.md"},
              "T15 generated outputs and case.json skipped: %s" % sorted(scanned_names))
        check(all("POLLUTION" not in str(m) for m in ins15["materials"]),
              "T15 no generated-output text ingested")

        # T16 validator 负向矩阵：结构、镜像、覆盖、来源、记录、claim 均必须拒绝
        def reject_tampered(label, mutate):
            doc = load(out1 / "result.json")
            mutate(doc)
            target = work / (label + ".json")
            write(target, json.dumps(doc, ensure_ascii=False))
            vrc2, vso2, vse2 = run([str(VALIDATE), "--input", str(EX / "example_case.json"),
                                    "--input-dir", str(EX), "--result", str(target)])
            check(vrc2 == 1, "%s rc=1 (%s)" % (label, vrc2))
            check(bool((json.loads(vso2) if vso2.strip() else {}).get("errors")),
                  "%s reports errors" % label)

        reject_tampered("t16_result_body", lambda d: d.update(result={}))

        def break_mirror(d):
            d["result"]["claims"] = []
        reject_tampered("t16_mirror", break_mirror)

        def break_coverage(d):
            d["coverage"] = d["coverage"][:-1]
            d["result"]["coverage"] = d["coverage"]
        reject_tampered("t16_coverage", break_coverage)

        def break_source(d):
            d["sources"][0]["path"] = "fabricated.md"
        reject_tampered("t16_source", break_source)
        reject_tampered("t16_changes", lambda d: d.update(change_records=[]))

        def break_claim_enum(d):
            d["claims"][0]["type"] = "invented_type"
            d["result"]["claims"] = d["claims"]
        reject_tampered("t16_claim_enum", break_claim_enum)

        def break_claim_offset(d):
            d["claims"][0]["char_start"] = 0
            d["claims"][0]["char_end"] = 1
            d["result"]["claims"] = d["claims"]
        reject_tampered("t16_claim_offset", break_claim_offset)

        def break_claim_reference(d):
            d["findings"][0]["claim_id"] = "CLM_NOT_FOUND"
            d["result"]["findings"] = d["findings"]
        reject_tampered("t16_claim_reference", break_claim_reference)

        def break_bool_offset(d):
            d["findings"][0]["location"]["char_start"] = False
            d["findings"][0]["location"]["char_end"] = True
            d["result"]["findings"] = d["findings"]
        reject_tampered("t16_bool_offset", break_bool_offset)

        # T17 单一 JSON 材料、范围引用定位、等价数值精度及参考文献内数字不误报
        d17 = work / "t17"
        paper17 = """# Observational Study Title

## Abstract
We surveyed 50 participants; accuracy was 0.85.

## Methods
This was a cross-sectional survey of 50 participants using correlation analysis.

## Results
We analyzed 50 participants; accuracy was 0.850 (p=0.02) [1-3].

## References
[1] Ref one. J Med 2024; 10[12]: 1-5.
[2] Ref two. J Med 2024.
"""
        write(d17 / "case.json", json.dumps({
            "case_id": "edge-001", "materials": [{"path": "paper.json", "type": "paper"}],
            "output_contract": contract3,
        }, ensure_ascii=False))
        write(d17 / "paper.json", json.dumps({"paper_text": paper17}, ensure_ascii=False))
        out17 = work / "t17_out"
        rc, so, se = run([str(AUDIT), "review", "--input", str(d17 / "case.json"),
                          "--input-dir", str(d17), "--outdir", str(out17)])
        check(rc == 0, "T17 json primary review rc=0 (%s)" % rc)
        r17 = load(out17 / "result.json")
        check(r17["status"] == "answered", "T17 single JSON material status=answered (%s)" % r17["status"])
        check(all(f["kind"] != "metric_value_mismatch" for f in r17["findings"]),
              "T17 0.85 vs 0.850 not flagged as mismatch")
        cit17 = [f for f in r17["findings"] if f["kind"] == "citation_reference_missing"]
        check(len(cit17) == 1 and "[1-3]" in cit17[0]["location"]["quote"]
              and "[3]" in cit17[0]["reason"] and "[12]" not in cit17[0]["reason"],
              "T17 range citation [1-3] locates exact sentence and skips refs [12]: %s" % cit17)
        vrc, vso, vse = run([str(VALIDATE), "--input", str(d17 / "case.json"),
                             "--input-dir", str(d17), "--result", str(out17 / "result.json")])
        check(vrc == 0, "T17 validator rc=0 (%s)" % vrc)

        # 卫生：未产生 __pycache__
        pycache = list(ROOT.rglob("__pycache__")) + list((ROOT / "scripts").glob("*.pyc"))
        check(not pycache, "no __pycache__ created")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print("PASSED=%d FAILED=%d" % (len(PASSED), len(FAILED)))
    for m in FAILED:
        print("FAIL:", m)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
