#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive functional and adversarial tests for methods-statistics-review-sheet.

  python -B -X utf8 tests/run_self_tests.py
"""
import sys

sys.dont_write_bytecode = True

import json
import os
import shutil
import subprocess
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
PASS, FAIL = 0, 0

ALLOWED_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv",
    ".tex", ".py", ".sh", ".js", ".html", ".css", ".svg",
}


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


def write_minimal_docx(path, paragraphs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml_doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml_doc.encode("utf-8"))


def run(args, cwd=None):
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def main():
    tmp = tempfile.mkdtemp(prefix="review-selftest-")
    try:
        _run_tests(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nTOTAL: %d passed, %d failed" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


def _run_tests(tmp):
    mat_dir = os.path.join(tmp, "materials")
    ext_cwd = os.path.join(tmp, "work_cwd")
    os.makedirs(ext_cwd, exist_ok=True)

    # Rich realistic manuscript + supplement.csv + docx appendix
    source_txt = (
        "摘要\n"
        "本研究共纳入 60 名受试者，随机分为四组。A 组较 B 组提高 2.1（95% CI 0.8-3.4，p=0.03）。\n"
        "1 方法\n"
        "2.1 研究设计\n"
        "本研究为单中心横断面相关性分析，未报告样本量估算依据。共纳入 58 名受试者。\n"
        "2.2 统计分析\n"
        "采用独立样本 t 检验比较四组间差异，未报告多重比较校正。对 statis-\ntical ﬁndings 做统 计 分 析。\n"
        "3 结果\n"
        "表1：A 组 12.3±1.2，B 组 10.2±1.1，p=0.04；C 组 11.8±1.0，D 组 9.9±1.3。\n"
        "正文结果写 A 组较 B 组提高 2.1（95% CI 0.8-3.4，p=0.04）。\n"
        "亚组分析（n=23）：阳性率为 34.1%。\n"
        "另见效应量 1.5（95% CI 2.0-3.5，p=0.02），以及 0.9（95% CI -0.2 to 1.8，p=0.01）。\n"
        "因此本研究证明暴露直接导致结局发生。\n"
    )
    source_path = os.path.join(mat_dir, "paper.txt")
    write(source_path, source_txt)

    csv_path = os.path.join(mat_dir, "stats_table.csv")
    write(csv_path, "group,n,mean,sd\nA,15,12.3,1.2\nB,15,10.2,1.1\n")

    docx_path = os.path.join(mat_dir, "appendix.docx")
    write_minimal_docx(docx_path, ["补充材料说明：全部病例均于基线完成测量，但未描述缺失值插补方案。"])

    case = {
        "case_id": "C01",
        "task": "对论文做研究方法与统计审查，逐条给出位置、类型、严重度、证据与建议。",
        "materials": ["materials/paper.txt", "materials/stats_table.csv", "materials/appendix.docx"],
        "output_contract": {
            "case_id": "",
            "result": {
                "findings": [],
                "coverage": [],
                "summary_result": "",
                "overall_verdict": "",
            },
            "evidence": [],
            "changes": [],
            "status": {"code": "success", "reason": ""},
            "uncertainties": [],
            "review_meta": {},
            "custom_notes": {},
        },
    }
    case_path = os.path.join(tmp, "case.json")
    write(case_path, json.dumps(case, ensure_ascii=False, indent=2))
    write(os.path.join(tmp, "task.md"), "请检查研究设计、变量定义、统计方法、样本量与效能、结果报告。")

    # 1. Step 1: prepare_audit.py from an external working directory
    work_dir = os.path.join(tmp, "work")
    out = run(
        [PY, "-B", os.path.join(ROOT, "scripts", "prepare_audit.py"), "--case", case_path, "--out-dir", work_dir],
        cwd=ext_cwd,
    )
    check("prepare_audit exits 0 from external cwd", out.returncode == 0, out.stderr + out.stdout[:400])
    try:
        prep = json.loads(out.stdout)
    except json.JSONDecodeError:
        prep = {}
    check("prepare_audit reads all 3 materials (txt/csv/docx)", len(prep.get("materials", [])) == 3, str(prep.get("materials")))
    check(
        "prepare_audit extracts docx text",
        all(m.get("status") == "ok" for m in prep.get("materials", [])),
        str(prep.get("materials")),
    )
    sig_types = {s["signal_type"] for s in prep.get("candidate_signals", [])}
    check("stats_audit detects abstract_body_pvalue_mismatch", "abstract_body_pvalue_mismatch" in sig_types, str(sig_types))
    check("stats_audit detects cross_section_sample_size_mismatch", "cross_section_sample_size_mismatch" in sig_types, str(sig_types))
    check("stats_audit detects missing_multiplicity_correction", "missing_multiplicity_correction" in sig_types, str(sig_types))
    check("stats_audit detects grim_percentage_inconsistency", "grim_percentage_inconsistency" in sig_types, str(sig_types))
    check("stats_audit detects estimate_outside_ci", "estimate_outside_ci" in sig_types, str(sig_types))
    check("stats_audit detects ci_p_null_contradiction", "ci_p_null_contradiction" in sig_types, str(sig_types))
    check("stats_audit detects causal_overclaiming", "causal_overclaiming" in sig_types, str(sig_types))

    index_path = os.path.join(work_dir, "source_index.json")

    # 2. Step 2: finalize_review.py with PDF-normalized, CJK-normalized, and multi-material quotes
    payload = {
        "findings": [
            {
                "id": "F1",
                "location": {
                    "material_id": "paper.txt",
                    "section": "2.2 统计分析",
                    "paragraph": "第1段",
                    "quote": "采用独立样本 t 检验比较四组间差异，未报告多重比较校正。",
                },
                "type": "statistical",
                "severity": "major",
                "evidence": "四组两两比较存在 6 次检验，采用独立样本 t 检验但未报告多重比较校正，增加 I 类错误风险。",
                "suggestion": "说明校正方法（如 Tukey HSD 或 Holm）并重报校正后的 p 值。",
                "status": "confirmed",
            },
            {
                "id": "F2",
                "location": {
                    "material_id": "paper.txt",
                    "section": "摘要",
                    "paragraph": "第1段",
                    "table": "表1",
                    "quote": "本研究共纳入 60 名受试者，随机分为四组。A 组较 B 组提高 2.1（95% CI 0.8-3.4，p=0.03）。",
                },
                "type": "fact_error",
                "severity": "moderate",
                "evidence": "摘要写 p=0.03，正文与表1写 p=0.04，同一比较的 p 值在稿内不一致。",
                "suggestion": "核对原始统计输出，统一摘要、正文与表1的 p 值。",
                "status": "confirmed",
            },
            {
                "id": "F3",
                "location": {
                    "material_id": "paper.txt",
                    "section": "2.2 统计分析",
                    "paragraph": "第1段",
                    # Tests PDF de-hyphenation + ligature + CJK space collapse
                    "quote": "对 statistical findings 做统计分析。",
                },
                "type": "reporting",
                "severity": "minor",
                "evidence": "该处方法说明仅作占位示例，确认跨排版引句规范化可对齐原文。",
                "suggestion": "明确统计指标名称。",
                "status": "confirmed",
            },
            {
                "id": "F4",
                "location": {
                    "material_id": "appendix.docx",
                    "section": "未分段/开头",
                    "paragraph": "第1段",
                    "quote": "未描述缺失值插补方案。",
                },
                "type": "reporting",
                "severity": "moderate",
                "evidence": "补充材料说明基线测量完成但未报告缺失值处理或插补方式。",
                "suggestion": "补充缺失值比例及处理方式（如多重插补或完整病例分析）。",
                "status": "confirmed",
            },
        ],
        "coverage": [
            {"facet": "研究设计", "checked": True, "finding_ids": []},
            {"facet": "变量定义", "checked": True, "finding_ids": ["F4"]},
            {"facet": "统计方法", "checked": True, "finding_ids": ["F1", "F3"]},
            {"facet": "样本量与效能", "checked": True, "finding_ids": []},
            {"facet": "结果报告", "checked": True, "finding_ids": ["F2"]},
        ],
        "evidence": [
            {"material_id": "paper.txt", "supports": "F1-F3 引自正文各节与表1"},
            {"material_id": "appendix.docx", "supports": "F4 引自补充材料缺失值说明"},
        ],
        "changes": [],
        "status": {"code": "success", "reason": ""},
        "uncertainties": [],
        "review_meta": {"schema": "review-v2", "language": "zh"},
        "overall_verdict": "major_revision",
    }
    payload_path = os.path.join(work_dir, "findings.json")
    write(payload_path, json.dumps(payload, ensure_ascii=False, indent=2))

    result_path = os.path.join(tmp, "out", "result.json")
    md_path = os.path.join(tmp, "out", "审查单.md")
    out = run(
        [
            PY, "-B", os.path.join(ROOT, "scripts", "finalize_review.py"),
            "--case", case_path,
            "--index", index_path,
            "--payload", payload_path,
            "--out", result_path,
            "--md-out", md_path,
        ],
        cwd=ext_cwd,
    )
    check("finalize_review exits 0 on valid multi-material payload", out.returncode == 0, out.stdout + out.stderr)
    check("finalize_review creates result.json and 审查单.md", os.path.isfile(result_path) and os.path.isfile(md_path))
    with open(result_path, "r", encoding="utf-8") as f:
        assembled = json.load(f)
    check("case_id preserved", assembled.get("case_id") == "C01")
    check("top-level contract review_meta preserved", assembled.get("review_meta") == {"schema": "review-v2", "language": "zh"})
    check("missing contract dict custom_notes keeps {} default (not null)", assembled.get("custom_notes") == {}, str(assembled.get("custom_notes")))
    check("nested contract result.overall_verdict preserved", assembled["result"].get("overall_verdict") == "major_revision")
    check("missing contract field logged in uncertainties", any("custom_notes" in u for u in assembled.get("uncertainties", [])))

    # Legacy validate_output.py with --index also passes
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), result_path, "--case", case_path, "--index", index_path])
    check("validate_output --case --index exits 0", out.returncode == 0, out.stdout + out.stderr)

    # 3. Clean manuscript (pass) without forcing fabricated findings
    clean_payload = {
        "findings": [],
        "coverage": [
            {"facet": "研究设计", "checked": True, "finding_ids": [], "note": "已检查、未发现问题"},
            {"facet": "变量定义", "checked": True, "finding_ids": [], "note": "已检查、未发现问题"},
            {"facet": "统计方法", "checked": True, "finding_ids": [], "note": "已检查、未发现问题"},
            {"facet": "样本量与效能", "checked": True, "finding_ids": [], "note": "已检查、未发现问题"},
            {"facet": "结果报告", "checked": True, "finding_ids": [], "note": "已检查、未发现问题"},
        ],
        "evidence": [{"material_id": "paper.txt", "supports": "全稿五个检查面已核查，无缺陷"}],
        "changes": [],
        "status": {"code": "success", "reason": ""},
        "uncertainties": [],
        "summary_result": "pass",
        "review_meta": {"schema": "review-v2"},
        "overall_verdict": "pass",
    }
    clean_p = os.path.join(tmp, "clean_payload.json")
    clean_out = os.path.join(tmp, "clean_result.json")
    write(clean_p, json.dumps(clean_payload, ensure_ascii=False))
    out = run([
        PY, "-B", os.path.join(ROOT, "scripts", "finalize_review.py"),
        "--case", case_path, "--index", index_path, "--payload", clean_p, "--out", clean_out, "--no-md",
    ])
    check("clean pass manuscript with empty findings accepted", out.returncode == 0, out.stdout + out.stderr)

    # 4. Null result.findings in payload does not crash assemble_result.py
    null_findings = json.loads(json.dumps(payload, ensure_ascii=False))
    null_findings["result"] = {"findings": None, "coverage": None}
    null_p = os.path.join(tmp, "null_p.json")
    null_out = os.path.join(tmp, "null_out.json")
    write(null_p, json.dumps(null_findings, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "assemble_result.py"), "--case", case_path, "--payload", null_p, "--out", null_out])
    check("assemble handles payload.result.findings=null without crash", out.returncode == 0, out.stdout + out.stderr)

    # 5. Non-success status (unable_to_determine) works cleanly without forcing fabricated findings
    unreadable_payload = {
        "findings": [],
        "coverage": [{"facet": "研究设计", "checked": False, "finding_ids": [], "note": "扫描件不可读"}],
        "evidence": [],
        "changes": [],
        "status": {"code": "unable_to_determine", "reason": "PDF 为空白扫描件且无可用 OCR 文本"},
        "uncertainties": ["第1-8页文本提取为空，无法核查方法与统计内容"],
        "summary_result": "inconclusive",
        "review_meta": {},
        "overall_verdict": "unable_to_determine",
    }
    unr_p = os.path.join(tmp, "unr_p.json")
    unr_out = os.path.join(tmp, "unr_out.json")
    write(unr_p, json.dumps(unreadable_payload, ensure_ascii=False))
    out = run([
        PY, "-B", os.path.join(ROOT, "scripts", "finalize_review.py"),
        "--case", case_path, "--index", index_path, "--payload", unr_p, "--out", unr_out, "--no-md",
    ])
    check("unable_to_determine status handled cleanly without fabricated findings", out.returncode == 0, out.stdout + out.stderr)

    # 6. Adversarial: fabricated quote rejected by check_findings & validate_output --index & finalize_review
    fab = json.loads(json.dumps(payload, ensure_ascii=False))
    fab["findings"][0]["location"]["quote"] = "本研究采用双盲随机设计，并预先注册主要终点。"
    fab_path = os.path.join(tmp, "fabricated.json")
    write(fab_path, json.dumps(fab, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "check_findings.py"), "--source", source_path, "--findings", fab_path])
    check("fabricated quote rejected by check_findings", out.returncode == 1 and "quote not found" in out.stdout, out.stdout[:400])
    out = run([
        PY, "-B", os.path.join(ROOT, "scripts", "finalize_review.py"),
        "--case", case_path, "--index", index_path, "--payload", fab_path, "--out", os.path.join(tmp, "fab_out.json"), "--no-md",
    ])
    check("fabricated quote blocked by finalize_review", out.returncode == 1 and "quote not found" in out.stdout, out.stdout[:400])

    # 7. Adversarial: missing severity/evidence rejected
    broken = json.loads(json.dumps(payload, ensure_ascii=False))
    broken["findings"][0].pop("severity")
    broken["findings"][0].pop("evidence")
    broken_path = os.path.join(tmp, "broken.json")
    write(broken_path, json.dumps(broken, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "check_findings.py"), "--source", source_path, "--findings", broken_path])
    check("missing severity/evidence rejected by checker", out.returncode == 1 and "severity" in out.stdout and "evidence" in out.stdout)
    broken_result = os.path.join(tmp, "broken_result.json")
    run([PY, "-B", os.path.join(ROOT, "scripts", "assemble_result.py"), "--case", case_path, "--payload", broken_path, "--out", broken_result])
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), broken_result, "--case", case_path])
    check("missing severity/evidence rejected by final validator", out.returncode == 1)

    # 8. Adversarial: duplicate id rejected
    dup = json.loads(json.dumps(payload, ensure_ascii=False))
    dup["findings"][1]["id"] = "F1"
    dup_path = os.path.join(tmp, "dup.json")
    write(dup_path, json.dumps(dup, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "check_findings.py"), "--source", source_path, "--findings", dup_path])
    check("duplicate id rejected", out.returncode == 1 and "duplicate finding id" in out.stdout)

    # 9. Adversarial: corrupt JSON & array case handled cleanly
    bad_path = os.path.join(tmp, "corrupt.json")
    write(bad_path, "{not json")
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "check_findings.py"), "--source", source_path, "--findings", bad_path])
    check("corrupt findings fail cleanly", out.returncode == 2 and "Traceback" not in out.stdout + out.stderr)

    arr_case = os.path.join(tmp, "arr_case.json")
    write(arr_case, json.dumps([{"case_id": "C01"}], ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "assemble_result.py"), "--case", arr_case, "--payload", payload_path, "--out", os.path.join(tmp, "x.json")])
    check("array case handled cleanly by assemble", out.returncode == 2 and "Traceback" not in out.stdout + out.stderr)
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), result_path, "--case", arr_case])
    check("array case handled cleanly by validator", out.returncode == 1 and "Traceback" not in out.stdout + out.stderr)

    # 10. Adversarial: empty source flags quotes; case_id mismatch; missing quote/coverage/evidence/findings(issues); missing contract field
    empty_source = os.path.join(tmp, "empty.txt")
    write(empty_source, "")
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "check_findings.py"), "--source", empty_source, "--findings", payload_path])
    check("empty source flags unverifiable quotes", out.returncode == 1 and "quote not found" in out.stdout)

    mism = json.loads(json.dumps(assembled, ensure_ascii=False))
    mism["case_id"] = "C99"
    p = os.path.join(tmp, "mismatch.json")
    write(p, json.dumps(mism, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), p, "--case", case_path])
    check("case_id mismatch rejected", out.returncode == 1 and "does not match" in out.stdout)

    noquote = json.loads(json.dumps(assembled, ensure_ascii=False))
    for f in noquote["result"]["findings"]:
        f.pop("quote", None)
        if isinstance(f.get("location"), dict):
            f["location"].pop("quote", None)
    p = os.path.join(tmp, "noquote.json")
    write(p, json.dumps(noquote, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), p, "--case", case_path])
    check("missing quote rejected by validator", out.returncode == 1 and "quote" in out.stdout)

    nocov = json.loads(json.dumps(assembled, ensure_ascii=False))
    nocov["result"].pop("coverage", None)
    p = os.path.join(tmp, "nocov.json")
    write(p, json.dumps(nocov, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), p, "--case", case_path])
    check("missing coverage rejected by validator", out.returncode == 1 and "coverage" in out.stdout)

    noev = json.loads(json.dumps(assembled, ensure_ascii=False))
    noev["evidence"] = []
    p = os.path.join(tmp, "noev.json")
    write(p, json.dumps(noev, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), p, "--case", case_path])
    check("empty evidence rejected by validator", out.returncode == 1 and "evidence" in out.stdout)

    nofind = json.loads(json.dumps(assembled, ensure_ascii=False))
    nofind["result"]["findings"] = []
    nofind["result"]["summary_result"] = "issues"
    p = os.path.join(tmp, "nofind.json")
    write(p, json.dumps(nofind, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), p, "--case", case_path])
    check("empty findings with issues rejected by validator", out.returncode == 1 and "findings" in out.stdout)

    missing_contract = json.loads(json.dumps(assembled, ensure_ascii=False))
    missing_contract.pop("review_meta", None)
    p = os.path.join(tmp, "missing_contract.json")
    write(p, json.dumps(missing_contract, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "validate_output.py"), p, "--case", case_path])
    check("missing output_contract field rejected by validator", out.returncode == 1 and "review_meta" in out.stdout)

    # 11. Severity/type calibration & needs_review warnings
    calib = json.loads(json.dumps(payload, ensure_ascii=False))
    calib["findings"][0]["type"] = "suggestion"
    calib["findings"][0]["severity"] = "critical"
    calib["findings"][0]["status"] = "needs_review"
    calib["uncertainties"] = []
    p = os.path.join(tmp, "calib.json")
    write(p, json.dumps(calib, ensure_ascii=False))
    out = run([PY, "-B", os.path.join(ROOT, "scripts", "check_findings.py"), "--index", index_path, "--findings", p])
    check("calibration & needs_review warnings emitted", out.returncode == 0 and "suggestion finding" in out.stdout and "uncertainties list is empty" in out.stdout, out.stdout[:400])

    # 12. Package hygiene & submission invariants
    bad_files = []
    pycache_hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        if "__pycache__" in dirnames:
            pycache_hits.append(os.path.join(dirpath, "__pycache__"))
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in ALLOWED_EXTS:
                bad_files.append(os.path.join(dirpath, fn))
    check("no __pycache__ in skill package", len(pycache_hits) == 0, str(pycache_hits))
    check("all package extensions in strict whitelist", len(bad_files) == 0, str(bad_files))

    gh_path = os.path.join(ROOT, "GITHUB_URL.txt")
    with open(gh_path, "r", encoding="utf-8") as f:
        gh_lines = f.read().splitlines()
    check(
        "GITHUB_URL.txt line 1 exact match",
        len(gh_lines) >= 1 and gh_lines[0] == "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/challenge-9e7302fd",
        str(gh_lines),
    )

    sub_path = os.path.join(ROOT, "SUBMISSION.md")
    with open(sub_path, "r", encoding="utf-8") as f:
        sub_txt = f.read()
    check(
        "SUBMISSION.md contains 3 required sections",
        all(h in sub_txt for h in ("好任务", "好作品", "好效果")),
    )


if __name__ == "__main__":
    sys.exit(main())
