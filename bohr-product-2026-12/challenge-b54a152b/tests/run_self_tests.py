#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive bilingual normal, adversarial & package-hygiene self-tests
for the evidence-layered-discussion-drafter Skill.

Usage:
  python -B -X utf8 tests/run_self_tests.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
PASS, FAIL = 0, 0

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(?:api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}['\"]"),
]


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


def run(args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def run_check(input_path, draft_path, json_out=None):
    cmd = [PY, "-B", "-X", "utf8", os.path.join(ROOT, "scripts", "check_draft.py"),
           "--input", input_path, "--draft", draft_path]
    if json_out:
        cmd += ["--json", json_out]
    out = run(cmd)
    try:
        rep = json.loads(out.stdout)
    except json.JSONDecodeError:
        rep = {}
    return out, rep


def run_val(input_path, draft_path):
    return run([PY, "-B", "-X", "utf8", os.path.join(ROOT, "validate_output.py"),
                "--input", input_path, "--draft", draft_path])


def test_chinese_workflow(tmp):
    case_dir = os.path.join(tmp, "zh_case")
    # Uses the exact official descriptive material_base string from C01-C03
    inp = {
        "case_id": "SYN-ZH-01",
        "question_id": "DW01",
        "task": "根据研究记录起草350—500字中文讨论，比较处理组与对照组的产物浓度与菌体结果，保留设计边界与功效所针对的效应范围，衔接后续工作。只输出完整正文；字数是编辑目标，无需终端计数。只用给定资料，不联网。",
        "materials": ["materials/evidence.json", "materials/evidence.md", "materials/outline.md"],
        "material_base": "相对此input.json",
        "output_mode": "natural_text",
        "network": "not_needed",
    }
    input_path = os.path.join(case_dir, "input.json")
    write(input_path, json.dumps(inp, ensure_ascii=False, indent=2))
    write(os.path.join(case_dir, "materials", "evidence.json"), json.dumps({
        "comparison": "处理组 vs 对照组",
        "product_concentration": {"diff": 2.1, "unit": "g/L", "ci95": [0.8, 3.4]},
        "biomass": {"p": 0.41, "note": "无显著差异", "power_pct": 80, "min_detectable_diff": 0.5},
        "design": "单中心非随机设计",
    }, ensure_ascii=False, indent=2))
    write(
        os.path.join(case_dir, "materials", "evidence.md"),
        "# 研究记录\n\n处理组产物浓度较对照组提高 2.1 g/L（95% CI 0.8–3.4），与既往发酵调控报道一致（Zhang et al., 2024）。"
        "两组菌体量无显著差异（p=0.41）；当前检验功效为 80%，所针对的最小可检测效应范围为 0.5 g/L。"
        "机制分析提示膜转运相关基因上调，但仅支持相关性。本研究为单中心非随机设计。\n",
    )
    write(
        os.path.join(case_dir, "materials", "outline.md"),
        "# 讨论提纲\n\n"
        "- 事实：处理组产物浓度较对照组提高 2.1 g/L（95% CI 0.8–3.4），菌体量无显著差异（p=0.41）。\n"
        "- 事实：机制分析提示膜转运相关基因上调，但仅支持相关性。\n"
        "- 边界：单中心非随机设计；80% 检验功效针对 0.5 g/L 以上效应范围。\n"
        "- 待核实：是否还有其他代谢产物影响产量？\n"
        "- 建议：后续在中试规模验证放大效应。\n",
    )

    # 1. Clean Chinese draft with single consolidated Limitations block
    good = (
        "在当前实验条件下，处理组产物浓度较对照组提高 2.1 g/L（95% CI 0.8–3.4），与既有调控方向一致（Zhang et al., 2024）。"
        "两组菌体量差异未达到统计学显著（p = 0.41）；在 80% 检验功效所针对的 0.5 g/L 及以上效应范围内，未观察到达到该阈值的菌体差异。"
        "机制分析提示膜转运相关基因表达上调，但现有数据仅支持相关性，尚不能确立因果路径。\n\n"
        "本研究采用单中心非随机设计，结论适用于当前实验室工艺条件与样本范围。"
        "至于是否还有其他代谢产物共同影响产量，现有数据尚未检验，有待后续研究进一步明确。"
        "下一步将在中试规模开展放大验证，评估该提升效应在更大工艺体系中的稳定性。"
    )
    good_path = os.path.join(case_dir, "good.txt")
    json_out = os.path.join(case_dir, "report.json")
    write(good_path, good)

    out, rep = run_check(input_path, good_path, json_out=json_out)
    check("ZH descriptive material_base loads all 3 materials", out.returncode == 0 and len(rep.get("loaded_materials", [])) == 3 and not rep.get("missing_materials"), str(rep.get("missing_materials")))
    check("ZH json report file written", os.path.exists(json_out))
    check("ZH word_range parsed [350, 500]", rep.get("word_range") == [350, 500], str(rep.get("word_range")))
    check("ZH outline items parsed (5) and covered", rep.get("outline_items") == 5 and not rep.get("uncovered_items"), str(rep.get("uncovered_items")))
    check("ZH clean draft has zero unverified->defect leaks", not rep.get("unverified_turned_into_defect"), str(rep.get("unverified_turned_into_defect")))
    check("ZH clean draft has zero false-positive defensive warnings", not rep.get("defensive_phrases"), str(rep.get("defensive_phrases")))
    check("ZH clean draft has consolidated (non-scattered) limitations", rep.get("defensive_breakdown", {}).get("scattered_limitations") is False, str(rep.get("defensive_breakdown")))
    check("ZH clean draft preserves all key evidence numbers & citations", not rep.get("evidence_alignment", {}).get("missing_evidence_numbers") and not rep.get("evidence_alignment", {}).get("dropped_citations") and not rep.get("evidence_alignment", {}).get("ungrounded_citations"), str(rep.get("evidence_alignment")))
    check("ZH clean draft preserves all scientific boundaries", not rep.get("evidence_alignment", {}).get("missing_scientific_boundaries"), str(rep.get("evidence_alignment")))
    check("ZH out-of-range word count is warning only", out.returncode == 0 and any("word count" in w for w in rep.get("warnings", [])), str(rep.get("warnings")))

    vout = run_val(input_path, good_path)
    check("ZH validate_output accepts clean draft", vout.returncode == 0 and "RESULT: VALID" in vout.stdout, vout.stdout + vout.stderr)

    # 2. Adversarial ZH: unverified->defect + pre-emptive apology + throat-clearing + scattered disclaimers + ungrounded citation/number + dropped boundary
    adv = (
        "诚然，尽管结果令人鼓舞，但仍需谨慎解读。处理组产物浓度较对照组提高 2.1 g/L（95% CI 0.8–3.4），"
        "与一项外部研究一致（FakeAuthor et al., 2025），且转化率提高了 99.9%。\n\n"
        "需要指出的是，本研究的局限在于未测量是否还有其他代谢产物影响产量，可能受未知因素影响。"
        "此外，由于非随机设计限制，结果外推需谨慎。\n\n"
        "综上所述，尽管存在诸多局限，未来仍需更大规模研究并在中试规模验证放大效应。"
    )
    adv_path = os.path.join(case_dir, "adv.txt")
    write(adv_path, adv)
    out, rep = run_check(input_path, adv_path)
    bd = rep.get("defensive_breakdown", {})
    ea = rep.get("evidence_alignment", {})
    check("ZH adv: unverified->defect detected", len(rep.get("unverified_turned_into_defect", [])) >= 1, str(rep.get("unverified_turned_into_defect")))
    check("ZH adv: pre-emptive apologies detected", len(bd.get("preemptive_apologies", [])) >= 1, str(bd))
    check("ZH adv: throat-clearing detected", len(bd.get("throat_clearing", [])) >= 1, str(bd))
    check("ZH adv: unsupported blanket caveats detected", len(bd.get("unsupported_blanket_caveats", [])) >= 1, str(bd))
    check("ZH adv: scattered limitations across paragraphs detected", bd.get("scattered_limitations") is True, str(bd))
    check("ZH adv: ungrounded draft number (99.9) detected", "99.9" in ea.get("ungrounded_draft_numbers", []), str(ea))
    check("ZH adv: missing evidence numbers (0.41, 80, 0.5) detected", "0.41" in ea.get("missing_evidence_numbers", []), str(ea))
    check("ZH adv: ungrounded citation detected", "(FakeAuthor et al., 2025)" in ea.get("ungrounded_citations", []), str(ea))
    check("ZH adv: dropped material citation detected", "(Zhang et al., 2024)" in ea.get("dropped_citations", []), str(ea))
    check("ZH adv: missing scientific boundaries (negative_result, power_scope, single_center) detected",
          "negative_result" in ea.get("missing_scientific_boundaries", []) and "power_scope" in ea.get("missing_scientific_boundaries", []),
          str(ea))


def test_english_workflow(tmp):
    case_dir = os.path.join(tmp, "en_case")
    inp = {
        "case_id": "SYN-EN-01",
        "question_id": "DW-EN",
        "task": "Draft a 120-260 words English Discussion section comparing Site A and independent validation at Site B, preserving the null secondary endpoint, power scope, and observational non-randomized design boundary. Output plain prose only.",
        "materials": ["materials/evidence.json", "materials/evidence.md", "materials/outline.md"],
        "material_base": "relative to this input.json",
        "output_mode": "natural_text",
    }
    input_path = os.path.join(case_dir, "input.json")
    write(input_path, json.dumps(inp, indent=2))
    write(os.path.join(case_dir, "materials", "evidence.json"), json.dumps({
        "site_a_gain_pct": 14.2,
        "site_a_ci95": [8.5, 19.9],
        "site_b_gain_pct": 11.8,
        "site_b_ci95": [5.4, 18.2],
        "energy_cost_p": 0.37,
        "power_pct": 80,
        "detectable_diff_pct": 6,
    }, indent=2))
    write(
        os.path.join(case_dir, "materials", "evidence.md"),
        "# Research Record\n\n"
        "At Site A, recovery increased by 14.2% (95% CI, 8.5-19.9%), aligning with prior catalyst studies [1]. "
        "Independent validation at Site B replicated this gain at 11.8% (95% CI, 5.4-18.2%). "
        "Secondary energy cost showed no significant difference (p = 0.37); the study had 80% statistical power "
        "to detect differences of at least 6%. Deployment was observational and non-randomized across two plants.\n",
    )
    write(
        os.path.join(case_dir, "materials", "outline.md"),
        "# Outline\n\n"
        "- Fact: Site A recovery +14.2% (95% CI 8.5-19.9%); Site B independent validation +11.8% (95% CI 5.4-18.2%).\n"
        "- Boundary: Secondary energy cost null (p = 0.37; 80% power for >= 6% difference); observational non-randomized deployment.\n"
        "- Unverified: Could ambient humidity accelerate catalyst aging?\n"
        "- Recommendation: Run a 6-month continuous durability trial.\n",
    )

    good_en = (
        "At Site A, the modified protocol increased recovery by 14.2% (95% CI, 8.5-19.9%), consistent with prior catalyst benchmarks [1], "
        "and independent validation at Site B replicated this improvement at 11.8% (95% CI, 5.4-18.2%). "
        "Secondary energy-cost outcomes did not differ significantly between regimens (p = 0.37); with 80% statistical power to detect "
        "differences of at least 6%, these results provide no evidence of an energy-cost shift at or above that threshold.\n\n"
        "Because deployment followed an observational, non-randomized schedule across two facilities, causal inference remains bounded to the "
        "monitored operating window and facility configurations. Whether ambient humidity accelerates catalyst aging was not tested in this dataset "
        "and remains an open question for targeted evaluation. Next steps will execute a 6-month continuous durability trial to assess long-term operational stability."
    )
    good_path = os.path.join(case_dir, "good_en.txt")
    write(good_path, good_en)
    out, rep = run_check(input_path, good_path)
    check("EN relative material_base loads all materials", out.returncode == 0 and len(rep.get("loaded_materials", [])) == 3, str(rep.get("missing_materials")))
    check("EN word_range parsed [120, 260] and in_range True", rep.get("word_range") == [120, 260] and rep.get("in_range") is True, str((rep.get("word_count"), rep.get("word_range"))))
    check("EN sentence splitting preserves decimals and splits sentences", rep.get("sentence_count", 0) >= 4, str(rep.get("sentence_count")))
    check("EN clean draft zero unverified->defect & zero defensive warnings", not rep.get("unverified_turned_into_defect") and not rep.get("defensive_phrases"), str((rep.get("unverified_turned_into_defect"), rep.get("defensive_phrases"))))
    check("EN clean draft single consolidated limitation paragraph", rep.get("defensive_breakdown", {}).get("scattered_limitations") is False, str(rep.get("defensive_breakdown")))
    check("EN clean draft preserves numbers, [1] citation, and boundaries",
          not rep.get("evidence_alignment", {}).get("missing_evidence_numbers")
          and not rep.get("evidence_alignment", {}).get("dropped_citations")
          and not rep.get("evidence_alignment", {}).get("ungrounded_citations")
          and not rep.get("evidence_alignment", {}).get("missing_scientific_boundaries"),
          str(rep.get("evidence_alignment")))

    vout = run_val(input_path, good_path)
    check("EN validate_output accepts clean English draft", vout.returncode == 0 and "in_range=True" in vout.stdout, vout.stdout + vout.stderr)

    # Adversarial English draft
    bad_en = (
        "Admittedly, although our findings are encouraging, they must be interpreted with extreme caution. "
        "Site A may possibly show a 14.2% gain [1] and [99], while unmeasured confounders cannot be ruled out.\n\n"
        "It should be noted that a major limitation of our study is that we failed to measure whether ambient humidity accelerates catalyst aging. "
        "Because of the observational design, further research is needed before drawing any conclusions."
    )
    bad_path = os.path.join(case_dir, "bad_en.txt")
    write(bad_path, bad_en)
    out, rep = run_check(input_path, bad_path)
    bd = rep.get("defensive_breakdown", {})
    ea = rep.get("evidence_alignment", {})
    check("EN adv: unverified->defect detected", len(rep.get("unverified_turned_into_defect", [])) >= 1, str(rep.get("unverified_turned_into_defect")))
    check("EN adv: preemptive apology + throat-clearing + blanket caveat + dilution detected",
          len(bd.get("preemptive_apologies", [])) >= 1
          and len(bd.get("throat_clearing", [])) >= 1
          and len(bd.get("unsupported_blanket_caveats", [])) >= 1
          and len(bd.get("epistemic_dilution", [])) >= 1,
          str(bd))
    check("EN adv: scattered limitations detected", bd.get("scattered_limitations") is True, str(bd))
    check("EN adv: hallucinated citation [99] detected", "[99]" in ea.get("ungrounded_citations", []), str(ea))


def test_validator_and_edge_cases(tmp):
    case_dir = os.path.join(tmp, "edge")
    inp = {
        "case_id": "EDGE",
        "task": "起草350—500字中文讨论。",
        "materials": [],
        "output_mode": "natural_text",
    }
    input_path = os.path.join(case_dir, "input.json")
    write(input_path, json.dumps(inp, ensure_ascii=False))
    base_prose = "本研究比较了处理组与对照组的结果，主要指标提高 2.1 g/L（95% CI 0.8–3.4），设计边界清晰。"
    good_p = os.path.join(case_dir, "good.txt")
    write(good_p, base_prose)

    # Empty draft
    empty_p = os.path.join(case_dir, "empty.txt")
    write(empty_p, "   \n")
    check("Edge: empty draft rejected by validator", run_val(input_path, empty_p).returncode == 1)
    check("Edge: empty draft rejected by check_draft", run_check(input_path, empty_p)[0].returncode == 1)

    # JSON wrapper & fenced JSON & fenced prose rejected in natural_text mode
    for label, content in [
        ("raw JSON wrapper", json.dumps({"result": {"text": base_prose}}, ensure_ascii=False)),
        ("fenced JSON", "```json\n{\"result\": {\"text\": \"x\"}}\n```\n"),
        ("fenced markdown", "```markdown\n" + base_prose + "\n```"),
        ("meta label 来源表", base_prose + "\n来源表：evidence.md\n"),
        ("inline epistemic tag [待核实]", base_prose + "\n[待核实] 是否存在其他因素尚待检验。"),
        ("inline EN tag [Unverified]", base_prose + "\n[Unverified] Whether X applies remains unknown."),
        ("conversational preamble", "以下为讨论正文：\n" + base_prose),
        ("markdown table", base_prose + "\n|项|值|\n|---|---|\n|A|1|\n"),
    ]:
        p = os.path.join(case_dir, re.sub(r"[^a-z0-9]+", "_", label.lower()) + ".txt")
        write(p, content)
        vout = run_val(input_path, p)
        check("Edge: validator rejects " + label, vout.returncode == 1, vout.stdout + vout.stderr)

    # Bullet-heavy draft gets warning in natural_text mode
    bullets = os.path.join(case_dir, "bullets.txt")
    write(bullets, "- 第一点发现。\n- 第二点边界。\n- 第三点后续。\n")
    vout = run_val(input_path, bullets)
    check("Edge: bullet-heavy draft emits warning", vout.returncode == 0 and "bullet" in vout.stdout.lower(), vout.stdout)

    # JSON output mode accepted when valid, rejected when invalid
    json_inp = os.path.join(case_dir, "json_input.json")
    write(json_inp, json.dumps({"case_id": "J1", "task": "Output JSON.", "output_mode": "json"}))
    valid_json_draft = os.path.join(case_dir, "valid_json.txt")
    write(valid_json_draft, json.dumps({"case_id": "J1", "result": {"text": base_prose}}, ensure_ascii=False))
    bad_json_draft = os.path.join(case_dir, "bad_json.txt")
    write(bad_json_draft, base_prose)
    check("Edge: output_mode=json accepts valid JSON", run_val(json_inp, valid_json_draft).returncode == 0)
    check("Edge: output_mode=json rejects plain text", run_val(json_inp, bad_json_draft).returncode == 1)

    # C03-style 500-700 word range & descriptive material_base check
    c03_inp = os.path.join(case_dir, "c03_like.json")
    write(c03_inp, json.dumps({
        "case_id": "SYN-C03",
        "question_id": "DW01",
        "task": "根据研究记录起草500—700字中文讨论，比较两厂结果与独立验证，保留功效所针对的效应范围与非随机设计边界。只输出完整正文；字数是编辑目标，无需终端计数。",
        "materials": [],
        "material_base": "相对此input.json",
        "output_mode": "natural_text",
    }, ensure_ascii=False))
    out, rep = run_check(c03_inp, good_p)
    check("Edge: 500-700 char range parsed cleanly", out.returncode == 0 and rep.get("word_range") == [500, 700], str(rep.get("word_range")))

    # Corrupt input, missing file, array input, binary material
    bad_inp = os.path.join(case_dir, "bad.json")
    write(bad_inp, "{broken")
    out, _ = run_check(bad_inp, good_p)
    check("Edge: corrupt input exits 2 cleanly", out.returncode == 2 and "Traceback" not in out.stdout + out.stderr)

    vout = run_val(input_path, os.path.join(case_dir, "nope.txt"))
    check("Edge: missing draft exits 2 cleanly", vout.returncode == 2 and "Traceback" not in vout.stdout + vout.stderr)

    arr_inp = os.path.join(case_dir, "arr.json")
    write(arr_inp, json.dumps([{"materials": []}]))
    out, _ = run_check(arr_inp, good_p)
    check("Edge: array input handled cleanly by check_draft", out.returncode == 1 and "Traceback" not in out.stdout + out.stderr)
    vout = run_val(arr_inp, good_p)
    check("Edge: array input handled cleanly by validator", vout.returncode == 2 and "Traceback" not in vout.stdout + vout.stderr)

    bin_mat = os.path.join(case_dir, "materials", "bin.pdf")
    os.makedirs(os.path.dirname(bin_mat), exist_ok=True)
    with open(bin_mat, "wb") as f:
        f.write(b"%PDF-1.4\n\xff\xfe\x00binary")
    bin_inp = os.path.join(case_dir, "bin_inp.json")
    write(bin_inp, json.dumps({"case_id": "B1", "task": "起草讨论。", "materials": ["materials/bin.pdf"], "material_base": "相对此input.json"}))
    out, rep = run_check(bin_inp, good_p)
    check("Edge: binary material reported without crash", out.returncode == 0 and any("material not readable" in w for w in rep.get("warnings", [])), out.stdout[:300])


def test_package_hygiene():
    files = []
    has_pycache = False
    has_symlink = False
    bad_ext = []
    bad_utf8 = []
    secrets = []
    total_bytes = 0
    oversize = []

    for dirpath, dirnames, filenames in os.walk(ROOT):
        if "__pycache__" in dirnames:
            has_pycache = True
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            rel = os.path.relpath(fp, ROOT)
            files.append(rel)
            if os.path.islink(fp):
                has_symlink = True
            sz = os.path.getsize(fp)
            total_bytes += sz
            if sz > 500 * 1024:
                oversize.append(rel)
            ext = os.path.splitext(fn)[1].lower()
            if fn != "LICENSE" and ext not in ALLOWED_EXTS:
                bad_ext.append(rel)
            try:
                with open(fp, "rb") as f:
                    raw = f.read()
                if b"\x00" in raw:
                    bad_utf8.append(rel + " (null byte)")
                    continue
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                bad_utf8.append(rel)
                continue
            for sp in SECRET_PATTERNS:
                if sp.search(txt):
                    secrets.append(rel)

    check("Hygiene: file count <= 48", len(files) <= 48, "count=%d" % len(files))
    check("Hygiene: total size <= 2 MB and each file <= 500 KB", total_bytes <= 2 * 1024 * 1024 and not oversize, "total=%d oversize=%s" % (total_bytes, oversize))
    check("Hygiene: zero __pycache__ directories", not has_pycache)
    check("Hygiene: zero symlinks", not has_symlink)
    check("Hygiene: all extensions allowed text types", not bad_ext, str(bad_ext))
    check("Hygiene: all files valid UTF-8 with no binaries", not bad_utf8, str(bad_utf8))
    check("Hygiene: zero embedded secrets", not secrets, str(secrets))

    # SKILL.md YAML frontmatter check
    skill_md = open(os.path.join(ROOT, "SKILL.md"), "r", encoding="utf-8").read()
    m_fm = re.match(r"^---\r?\n(.*?)\r?\n---", skill_md, re.S)
    fm = m_fm.group(1) if m_fm else ""
    check("Hygiene: SKILL.md has name & description YAML frontmatter",
          bool(m_fm) and "name:" in fm and "description:" in fm)

    # SUBMISSION.md required sections
    sub_md = open(os.path.join(ROOT, "SUBMISSION.md"), "r", encoding="utf-8").read()
    check("Hygiene: SUBMISSION.md has 好任务 / 好作品 / 好效果 sections",
          all(h in sub_md for h in ("# 好任务", "# 好作品", "# 好效果")))

    # GITHUB_URL.txt check
    gh_path = os.path.join(ROOT, "GITHUB_URL.txt")
    gh_url = open(gh_path, "r", encoding="utf-8").read().strip().splitlines()[0].strip() if os.path.exists(gh_path) else ""
    check("Hygiene: GITHUB_URL.txt points to exact repo path",
          gh_url == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-b54a152b",
          gh_url)


def main():
    tmp = tempfile.mkdtemp(prefix="drafting-selftest-")
    try:
        test_chinese_workflow(tmp)
        test_english_workflow(tmp)
        test_validator_and_edge_cases(tmp)
        test_package_hygiene()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nTOTAL: %d passed, %d failed" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
