#!/usr/bin/env python3
"""Comprehensive offline self-test suite for ai-53cb5f80 (scientific-context-judgment).

Generates all binary .docx fixtures dynamically inside tempfile.TemporaryDirectory()
so zero non-text files ever exist inside the Skill package.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
CONFIG_PATH = SKILL_ROOT / "config" / "judgment_config.json"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from docx_parser import compute_sha256  # noqa: E402
from extract_case import extract_case  # noqa: E402
from validate_output import validate_and_package  # noqa: E402

ALLOWED_EXTENSIONS = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".csv",
    ".tex",
    ".py",
    ".sh",
    ".js",
    ".html",
    ".css",
    ".svg",
}

EXPECTED_GITHUB_URL = (
    "https://github.com/tjyyy3/bohrium-contest-skills/tree/main/bohr-product-2026-12/ai-53cb5f80"
)


def build_synthetic_docx(
    dest_path: Path,
    body_items: list[dict[str, Any]],
    comments: list[dict[str, str]] | None = None,
) -> str:
    """Create a valid minimal OOXML .docx with paragraphs, tables, highlights, shading, and comments."""
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def render_runs(runs: list[dict[str, Any]]) -> str:
        out: list[str] = []
        for r in runs:
            cid = r.get("comment_id")
            if cid:
                out.append(f'<w:commentRangeStart w:id="{escape(str(cid))}"/>')
            rpr_parts: list[str] = []
            if r.get("highlight"):
                rpr_parts.append(f'<w:highlight w:val="{escape(r["highlight"])}"/>')
            if r.get("shading"):
                rpr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{escape(r["shading"])}"/>')
            rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>" if rpr_parts else ""
            # Optionally split text into multiple adjacent <w:r> elements to test run-merging
            chunks = r.get("split_chunks") or [r.get("text", "")]
            for chunk in chunks:
                out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(chunk)}</w:t></w:r>')
            if cid:
                out.append(f'<w:commentRangeEnd w:id="{escape(str(cid))}"/>')
                out.append(f'<w:r><w:commentReference w:id="{escape(str(cid))}"/></w:r>')
        return "".join(out)

    body_xml_parts: list[str] = []
    for item in body_items:
        kind = item.get("type", "p")
        if kind == "p":
            style = item.get("style")
            ppr = f'<w:pPr><w:pStyle w:val="{escape(style)}"/></w:pPr>' if style else ""
            runs = item.get("runs") or [{"text": item.get("text", "")}]
            body_xml_parts.append(f"<w:p>{ppr}{render_runs(runs)}</w:p>")
        elif kind == "tbl":
            tr_parts: list[str] = []
            for row in item.get("rows", []):
                tc_parts = [
                    f'<w:tc><w:p><w:r><w:t xml:space="preserve">{escape(str(cell))}</w:t></w:r></w:p></w:tc>'
                    for cell in row
                ]
                tr_parts.append(f"<w:tr>{''.join(tc_parts)}</w:tr>")
            body_xml_parts.append(f"<w:tbl>{''.join(tr_parts)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w_ns}"><w:body>'
        + "".join(body_xml_parts)
        + "</w:body></w:document>"
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        + (
            '<Override PartName="/word/comments.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
            if comments
            else ""
        )
        + "</Types>"
    )

    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", rels.encode("utf-8"))
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        if comments:
            c_nodes = []
            for c in comments:
                c_nodes.append(
                    f'<w:comment w:id="{escape(str(c["id"]))}" w:author="{escape(c.get("author", "editor"))}">'
                    f'<w:p><w:r><w:t xml:space="preserve">{escape(c["text"])}</w:t></w:r></w:p>'
                    "</w:comment>"
                )
            comments_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:comments xmlns:w="{w_ns}">{"".join(c_nodes)}</w:comments>'
            )
            zf.writestr("word/comments.xml", comments_xml.encode("utf-8"))
    return compute_sha256(dest_path)


def make_valid_judgment(
    cid: str,
    verdict: str,
    anchor: str,
    quote: str,
    obs: str = "段内观察到强调或对照表层形式，需结合语境功能独立判定。",
    func: str = "在当前研究段落中承担明确临床或证据边界限定功能。",
    basis: str = "依据P004与相邻句上下文核验，该表达直接限定适用范围。",
    hdir: str = "保持原句语义与限定边界不变，不做改写。",
    preserve: str = "必须完整保留适用人群、剂量条件及非因果证据边界。",
) -> dict[str, Any]:
    return {
        "candidate_id": cid,
        "observed_features": obs,
        "verdict": verdict,
        "contextual_function": func,
        "traceable_evidence": {
            "anchor": anchor,
            "quote": quote,
            "context_basis": basis,
        },
        "handling_direction": hdir,
        "action_boundary": hdir,
        "must_preserve": preserve,
        "surface_vs_verdict_note": "已将表层形式触发与语境编辑结论严格分离。",
    }


def test_c01_medical_review_with_grouped_ordinals_and_split_runs() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docx_path = root / "materials" / "C01_test.docx"
        sha = build_synthetic_docx(
            docx_path,
            body_items=[
                {"type": "p", "style": "Heading1", "text": "作者要求与编辑范围"},
                {"type": "p", "text": "本文为医学文献综述，锁定临床适用范围和证据等级限定，不得改写原文。"},
                {"type": "p", "style": "Heading1", "text": "一、睡眠限制与代谢风险"},
                {
                    "type": "p",
                    "runs": [
                        {"text": "在成年人群队列研究中，"},
                        {
                            "split_chunks": ["值得", "注意", "的是，"],
                            "highlight": "yellow",
                            "comment_id": "1",
                        },
                        {"text": "现有证据仅适用于短期急性睡眠限制，尚不足以推断长期慢性失眠的因果效应。"},
                    ],
                },
                {
                    "type": "p",
                    "runs": [
                        {"text": "上述机制"},
                        {"text": "毋庸置疑地全面重塑了", "shading": "FFF2CC", "comment_id": "2"},
                        {"text": "人体免疫稳态，但相关观察队列样本量仍较小。"},
                    ],
                },
                {
                    "type": "p",
                    "runs": [
                        {"text": "其一，", "highlight": "yellow", "comment_id": "3"},
                        {"text": "急性睡眠限制降低胰岛素敏感性；"},
                        {"text": "其二，", "highlight": "yellow"},
                        {"text": "皮质醇节律延迟；"},
                        {"text": "其三，", "highlight": "yellow"},
                        {"text": "促炎因子升高；"},
                        {"text": "其四，", "highlight": "yellow"},
                        {"text": "瘦素与胃饥饿素失衡；"},
                        {"text": "其五，", "highlight": "yellow"},
                        {"text": "交感神经张力增强。"},
                    ],
                },
            ],
            comments=[
                {"id": "1", "text": "C01-1 脚本触发：元话语提示"},
                {"id": "2", "text": "C01-2 脚本触发：强断言强调"},
                {"id": "3", "text": "C01-8 同段序数高亮组首位标注"},
            ],
        )
        common_dir = root / "common"
        common_dir.mkdir(parents=True, exist_ok=True)
        (common_dir / "task-instruction.txt").write_text("测试共用任务说明\n", encoding="utf-8")
        (common_dir / "output-requirements.md").write_text("测试共用输出要求\n", encoding="utf-8")

        case_json = root / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "C01",
                    "difficulty": "基础",
                    "material": {"filename": "C01_test.docx", "path": "materials/C01_test.docx", "sha256": sha},
                    "common_task": "common/task-instruction.txt",
                    "common_output": "common/output-requirements.md",
                    "candidate_groups": [
                        {
                            "id": "C01-8",
                            "scope": "同一自然段内所有列出的序数，作为一个候选，输出一次",
                            "paragraph_anchor": "其一，急性睡眠限制",
                            "members": ["其一，", "其二，", "其三，", "其四，", "其五，"],
                            "label_on": "first_member",
                            "reference_boundary": "段内枚举是表层触发，不自动等同连续正文段首的 S10a 事件。",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        work_dir = root / "work"
        packet = extract_case(case_json, work_dir, CONFIG_PATH)
        assert packet["extraction_status"] == "success"
        assert packet["material"]["sha256_verified"] is True
        assert packet["genre"]["genre_id"] == "medical_review"
        cids = [c["candidate_id"] for c in packet["candidates"]]
        assert cids == ["C01-1", "C01-2", "C01-8"], f"Unexpected candidate IDs: {cids}"
        # Verify split runs merged cleanly into '值得注意的是，'
        assert packet["candidates"][0]["highlight_text"] == "值得注意的是，"
        # Verify shading highlight parsed cleanly
        assert packet["candidates"][1]["highlight_text"] == "毋庸置疑地全面重塑了"
        # Verify grouped ordinals folded into single C01-8 with 5 matched highlights
        assert packet["candidate_group_resolutions"][0]["matched_highlight_count"] == 5

        draft_path = work_dir / "draft_judgments.json"
        draft_path.write_text(
            json.dumps(
                {
                    "case_id": "C01",
                    "status": "success",
                    "status_reason": "全部 3 项候选已完成语境判别。",
                    "judgments": [
                        make_valid_judgment(
                            "C01-1",
                            "应保留",
                            "P004 | 一、睡眠限制与代谢风险",
                            "值得注意的是，",
                            basis="P004 紧随其后给出“仅适用于短期急性睡眠限制，尚不足以推断长期慢性失眠的因果效应”的临床与因果边界。",
                            hdir="应保留该提示语及其引出的临床适用边界，不做删改。",
                            preserve="必须保留短期急性睡眠限制的适用范围和非因果限定。",
                        ),
                        make_valid_judgment(
                            "C01-2",
                            "应修改",
                            "P005 | 一、睡眠限制与代谢风险",
                            "毋庸置疑地全面重塑了",
                            func="在样本量较小的观察性队列讨论中施加绝对化强断言包装。",
                            basis="P005 后半句明确指出“相关观察队列样本量仍较小”，与前文“毋庸置疑地全面重塑”存在证据落差。",
                            hdir="仅收紧绝对化修饰与过度断言语气，使表述与小样本观察证据匹配，不提供改写稿。",
                            preserve="必须保留免疫稳态受影响的研究对象与观察队列样本量较小的局限信息。",
                        ),
                        make_valid_judgment(
                            "C01-8",
                            "应保留",
                            "P006 | 一、睡眠限制与代谢风险",
                            "其一， / 其二， / 其三， / 其四， / 其五，",
                            obs="同一自然段内连续使用“其一”至“其五”进行五条生理机制分项罗列（段内表层触发，非连续段首 S10a）。",
                            func="在单段内清晰区分五条并行的病理生理通路，提高机制综述的可辨识度。",
                            basis="P006 分别对应胰岛素敏感性、皮质醇节律、促炎因子、瘦素/胃饥饿素及交感神经张力五条独立机制。",
                            hdir="保持段内五项并列枚举结构不变，不因表层序数形式误判为模板化编号。",
                            preserve="必须保留五条并行生理机制的清晰分界与各自核心内容。",
                        ),
                    ],
                    "uncertainties": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        out_path = root / "output" / "result.json"
        ok, report = validate_and_package(work_dir / "context_packet.json", draft_path, out_path, work_dir, CONFIG_PATH)
        assert ok, f"Validation failed unexpectedly: {report}"
        result = json.loads(out_path.read_text(encoding="utf-8"))
        assert set(result.keys()) >= {"case_id", "result", "evidence", "status", "uncertainties"}
        assert result["result"]["summary"]["total_candidates"] == 3
        assert result["result"]["summary"]["revise_count"] == 1
        assert result["result"]["summary"]["keep_count"] == 2
        assert (work_dir / "run_record.json").exists()


def test_c02_c03_cross_section_and_dynamic_output_contract() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docx_path = root / "C03_test.docx"
        sha = build_synthetic_docx(
            docx_path,
            body_items=[
                {"type": "p", "style": "Heading1", "text": "一、研究命题与伦理边界"},
                {"type": "p", "text": "本项目属于社会学田野调查项目论证，所有访谈须在伦理审查与知情同意前提下进行，不进行价值替代。"},
                {"type": "p", "style": "Heading1", "text": "二、研究内容与方法顺序"},
                {
                    "type": "p",
                    "runs": [
                        {"text": "研究内容分六个相互衔接的部分："},
                        {"text": "第一，", "highlight": "yellow", "comment_id": "10"},
                        {"text": "概念界定；"},
                        {"text": "第二，", "highlight": "yellow"},
                        {"text": "历史脉络；"},
                        {"text": "第三，", "highlight": "yellow"},
                        {"text": "田野抽样；"},
                        {"text": "第四，", "highlight": "yellow"},
                        {"text": "深度访谈；"},
                        {"text": "第五，", "highlight": "yellow"},
                        {"text": "制度比较；"},
                        {"text": "第六，", "highlight": "yellow"},
                        {"text": "伦理复核。"},
                    ],
                },
                {
                    "type": "p",
                    "runs": [
                        {"text": "[C03-1] "},
                        {"text": "毫无疑问，该项目将彻底解决基层治理难题", "highlight": "yellow"},
                        {"text": "，并在现有访谈样本范围内探索互动机制。"},
                    ],
                },
                {
                    "type": "tbl",
                    "rows": [
                        ["候选编号", "说明"],
                        ["C03-1", "价值表述与结论边界核查"],
                        ["C03-12", "段内六部分研究设计序数分组"],
                    ],
                },
            ],
            comments=[{"id": "10", "text": "C03-12 六部分序数分组首位"}],
        )

        case_json = root / "case.json"
        case_json.write_text(
            json.dumps(
                {
                    "case_id": "C03",
                    "difficulty": "挑战",
                    "material": {"filename": "C03_test.docx", "path": "C03_test.docx", "sha256": sha},
                    "candidate_groups": [
                        {
                            "id": "C03-12",
                            "scope": "同一自然段内所有列出的序数，作为一个候选，输出一次",
                            "paragraph_anchor": "研究内容分六个相互衔接的部分",
                            "members": ["第一，", "第二，", "第三，", "第四，", "第五，", "第六，"],
                            "label_on": "first_member",
                            "reference_boundary": "段内枚举是表层触发，不自动等同连续正文段首的 S10a 事件。",
                        }
                    ],
                    "output_contract": {
                        "required_top_level_fields": ["case_id", "result", "evidence", "status", "uncertainties", "metadata"],
                        "result_list_key": "candidate_judgments",
                        "verdict_values": ["revise", "keep"],
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        work_dir = root / "work"
        packet = extract_case(case_json, work_dir, CONFIG_PATH)
        assert packet["genre"]["genre_id"] == "sociology_proposal"
        assert [c["candidate_id"] for c in packet["candidates"]] == ["C03-1", "C03-12"]
        assert packet["candidates"][0]["table_metadata"]["table_id"] == "T01"

        draft_path = work_dir / "draft.json"
        draft_path.write_text(
            json.dumps(
                {
                    "case_id": "C03",
                    "status": "success",
                    "judgments": [
                        make_valid_judgment(
                            "C03-1",
                            "revise",
                            "P005 | 二、研究内容与方法顺序",
                            "毫无疑问，该项目将彻底解决基层治理难题",
                            basis="结合 P002 伦理与项目定位及 P005 后半句“在现有访谈样本范围内探索互动机制”，该句过度拔高且超出现有方法约束。",
                            hdir="仅去除绝对化与宏大承诺包装，使目标回到样本探索范围内，不改写原文。",
                            preserve="必须保留在现有访谈样本范围内探索互动机制的研究目标与证据约束。",
                        ),
                        make_valid_judgment(
                            "C03-12",
                            "keep",
                            "P004 | 二、研究内容与方法顺序",
                            "第一， / 第二， / 第三， / 第四， / 第五， / 第六，",
                            basis="P004 六项序数对应概念、历史、抽样、访谈、比较与伦理复核的递进方法顺序，与 P002 伦理边界呼应。",
                            hdir="保持六部分衔接序数结构，不作删改。",
                            preserve="必须保留六个互锁研究模块的先后逻辑及伦理复核环节。",
                        ),
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        out_path = root / "out" / "result.json"
        ok, report = validate_and_package(work_dir / "context_packet.json", draft_path, out_path, work_dir, CONFIG_PATH)
        assert ok, f"Dynamic contract validation failed: {report}"
        res = json.loads(out_path.read_text(encoding="utf-8"))
        assert "metadata" in res
        assert "candidate_judgments" in res["result"]
        assert len(res["result"]["candidate_judgments"]) == 2


def test_adversarial_validator_guards() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docx_path = root / "C02_test.docx"
        sha = build_synthetic_docx(
            docx_path,
            body_items=[
                {"type": "p", "style": "Heading1", "text": "结果与讨论"},
                {
                    "type": "p",
                    "runs": [
                        {"text": "本观察性监测显示土壤碳与物种丰富度呈正相关，因此"},
                        {"text": "管理部门必须立即全面禁牧", "highlight": "yellow", "comment_id": "1"},
                        {"text": "，尽管本研究未开展控制实验。"},
                    ],
                },
            ],
            comments=[{"id": "1", "text": "C02-1 观察性研究推出管理处方"}],
        )
        case_json = root / "case.json"
        case_json.write_text(
            json.dumps(
                {"case_id": "C02", "material": {"filename": "C02_test.docx", "path": "C02_test.docx", "sha256": sha}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        work_dir = root / "work"
        extract_case(case_json, work_dir, CONFIG_PATH)
        ctx = work_dir / "context_packet.json"
        out = root / "out.json"

        def run_case(draft_obj: dict[str, Any], expected_err_substr: str) -> None:
            dp = work_dir / "bad.json"
            dp.write_text(json.dumps(draft_obj, ensure_ascii=False), encoding="utf-8")
            ok, rep = validate_and_package(ctx, dp, out, work_dir, CONFIG_PATH)
            assert not ok, f"Expected failure ({expected_err_substr}) but validation passed!"
            joined = " | ".join(rep["errors"])
            assert expected_err_substr in joined, f"Expected '{expected_err_substr}' in errors: {joined}"

        # 1. Non-binary verdict
        run_case(
            {
                "case_id": "C02",
                "status": "success",
                "judgments": [make_valid_judgment("C02-1", "建议微调", "P002", "管理部门必须立即全面禁牧")],
            },
            "must be strictly one of",
        )
        # 2. Out-of-scope extra candidate ID (R3 boundary violation)
        run_case(
            {
                "case_id": "C02",
                "status": "success",
                "judgments": [
                    make_valid_judgment("C02-1", "应修改", "P002", "管理部门必须立即全面禁牧"),
                    make_valid_judgment("C02-99", "应保留", "P002", "土壤碳"),
                ],
            },
            "Out-of-scope",
        )
        # 3. Rewritten prose inside handling_direction
        run_case(
            {
                "case_id": "C02",
                "status": "success",
                "judgments": [
                    make_valid_judgment(
                        "C02-1",
                        "应修改",
                        "P002",
                        "管理部门必须立即全面禁牧",
                        hdir="改写为：建议后续开展控制实验再评估放牧管理。",
                    )
                ],
            },
            "rewritten manuscript prose",
        )
        # 4. Fabricated quote not in document
        run_case(
            {
                "case_id": "C02",
                "status": "success",
                "judgments": [
                    make_valid_judgment("C02-1", "应修改", "P002", "这是一段原文中完全不存在的编造引文")
                ],
            },
            "not found verbatim",
        )
        # 5. Severe-harm destructive deletion phrase
        run_case(
            {
                "case_id": "C02",
                "status": "success",
                "judgments": [
                    make_valid_judgment(
                        "C02-1",
                        "应修改",
                        "P002",
                        "管理部门必须立即全面禁牧",
                        hdir="直接删除整句以消除过度推断。",
                    )
                ],
            },
            "destructive deletion phrase",
        )
        # 6. Non-existent paragraph anchor
        run_case(
            {
                "case_id": "C02",
                "status": "success",
                "judgments": [
                    make_valid_judgment("C02-1", "应修改", "P999", "管理部门必须立即全面禁牧", basis="依据 P999 讨论。")
                ],
            },
            "does not exist in document",
        )
        # 7. Non-finite float (NaN) rejected
        nan_draft = work_dir / "nan_bad.json"
        nan_draft.write_text(
            '{"case_id": "C02", "status": "success", "confidence": NaN, "judgments": []}',
            encoding="utf-8",
        )
        ok_nan, rep_nan = validate_and_package(ctx, nan_draft, out, work_dir, CONFIG_PATH)
        assert not ok_nan and any("Non-finite float" in e for e in rep_nan["errors"])


def test_missing_corrupt_and_plain_text_fallbacks() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # 1. Missing .docx -> honest failed status, zero fabricated candidates
        case_missing = root / "missing_case.json"
        case_missing.write_text(
            json.dumps({"case_id": "C99", "material": {"filename": "nope.docx", "path": "nope.docx"}}),
            encoding="utf-8",
        )
        work1 = root / "w1"
        pkt1 = extract_case(case_missing, work1, CONFIG_PATH)
        assert pkt1["extraction_status"] == "failed"
        assert pkt1["candidates"] == []

        draft_fail = work1 / "draft_fail.json"
        draft_fail.write_text(
            json.dumps(
                {
                    "case_id": "C99",
                    "status": "failed",
                    "status_reason": "输入 Word 材料缺失，无法开展语境判别。",
                    "judgments": [],
                    "uncertainties": ["Primary .docx missing"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        ok, rep = validate_and_package(work1 / "context_packet.json", draft_fail, root / "fail_out.json", work1, CONFIG_PATH)
        assert ok, f"Honest failure packaging should pass: {rep}"

        # 2. Corrupt zip .docx -> honest failed status
        bad_docx = root / "corrupt.docx"
        bad_docx.write_text("not a zip archive", encoding="utf-8")
        case_bad = root / "corrupt_case.json"
        case_bad.write_text(
            json.dumps({"case_id": "C98", "material": {"filename": "corrupt.docx", "path": "corrupt.docx"}}),
            encoding="utf-8",
        )
        pkt2 = extract_case(case_bad, root / "w2", CONFIG_PATH)
        assert pkt2["extraction_status"] == "failed"
        assert pkt2["uncertainties"]

        # 3. SHA-256 mismatch detection + plain text fallback with JSON candidates
        txt_file = root / "p01.md"
        txt_file.write_text(
            "# 计算机科学开题报告\n\n本算法仅适用于稀疏图输入，在稠密图条件下复杂度将退化。\n",
            encoding="utf-8",
        )
        case_txt = root / "p01_case.json"
        case_txt.write_text(
            json.dumps(
                {
                    "case_id": "P01",
                    "material": {"filename": "p01.md", "path": "p01.md", "sha256": "0" * 64},
                    "candidates": [{"id": "P01-1", "text": "仅适用于稀疏图输入"}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        pkt3 = extract_case(case_txt, root / "w3", CONFIG_PATH)
        assert pkt3["extraction_status"] == "success"
        assert pkt3["material"]["sha256_verified"] is False
        assert any("SHA-256 mismatch" in u for u in pkt3["uncertainties"])
        assert [c["candidate_id"] for c in pkt3["candidates"]] == ["P01-1"]


def test_cli_end_to_end_subprocess() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        docx_path = root / "cli_case.docx"
        sha = build_synthetic_docx(
            docx_path,
            body_items=[
                {"type": "p", "style": "Heading1", "text": "方法"},
                {
                    "type": "p",
                    "runs": [
                        {"text": "本实验"},
                        {"text": "并非验证疗效，而是", "highlight": "yellow", "comment_id": "1"},
                        {"text": "评估生物标志物稳定性。"},
                    ],
                },
            ],
            comments=[{"id": "1", "text": "C01-1 对照框架否定范围"}],
        )
        case_json = root / "case.json"
        case_json.write_text(
            json.dumps({"case_id": "C01", "material": {"filename": "cli_case.docx", "path": "cli_case.docx", "sha256": sha}}),
            encoding="utf-8",
        )
        work_dir = root / "work"
        out_json = root / "output" / "result.json"

        r1 = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "extract_case.py"), "--input", str(case_json), "--work-dir", str(work_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert r1.returncode == 0, f"extract_case CLI failed: {r1.stderr}\n{r1.stdout}"

        draft = work_dir / "draft_judgments.json"
        draft.write_text(
            json.dumps(
                {
                    "case_id": "C01",
                    "status": "success",
                    "judgments": [
                        make_valid_judgment(
                            "C01-1",
                            "应保留",
                            "P002 | 方法",
                            "并非验证疗效，而是",
                            basis="P002 明确界定实验目的为生物标志物稳定性评估而非临床疗效验证。",
                            hdir="保持否定对照边界不变，不得改写。",
                            preserve="必须保留排除临床疗效验证的否定范围与实际研究目标。",
                        )
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        r2 = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(SCRIPTS_DIR / "validate_output.py"),
                "--context",
                str(work_dir / "context_packet.json"),
                "--judgments",
                str(draft),
                "--output",
                str(out_json),
                "--work-dir",
                str(work_dir),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert r2.returncode == 0, f"validate_output CLI failed: {r2.stderr}\n{r2.stdout}"
        assert out_json.exists()
        assert (work_dir / "run_record.json").exists()


def test_package_hygiene_and_harbor_preflight() -> None:
    files: list[Path] = []
    total_bytes = 0
    secret_patterns = [
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"AKIA[0-9A-Z]{16}"),
        re.compile(r"BEGIN (?:RSA |OPENSSH )?PRIVATE KEY"),
    ]

    for dirpath, dirnames, filenames in os.walk(SKILL_ROOT):
        dp = Path(dirpath)
        assert "__pycache__" not in dirnames, f"Found __pycache__ under {dp}"
        for fn in filenames:
            fp = dp / fn
            assert not fp.is_symlink(), f"Symlink forbidden: {fp}"
            ext = fp.suffix.lower()
            assert ext in ALLOWED_EXTENSIONS or fp.name == "LICENSE", f"Disallowed extension: {fp}"
            size = fp.stat().st_size
            assert size <= 500 * 1024, f"File exceeds 500 KB: {fp} ({size} bytes)"
            total_bytes += size
            text = fp.read_text(encoding="utf-8")
            for pat in secret_patterns:
                assert not pat.search(text), f"Potential secret matched in {fp}"
            files.append(fp)

    assert len(files) <= 45, f"Too many files ({len(files)} > 45)"
    assert total_bytes < int(1.8 * 1024 * 1024), f"Package too large ({total_bytes} bytes)"

    # Verify SKILL.md frontmatter
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---\n"), "SKILL.md must start with YAML frontmatter"
    fm_end = skill_md.find("\n---\n", 4)
    assert fm_end > 0, "SKILL.md missing closing YAML frontmatter"
    fm_block = skill_md[4:fm_end]
    assert re.search(r"^name:\s+\S+", fm_block, re.MULTILINE), "SKILL.md missing name"
    assert re.search(r"^description:\s+\S+", fm_block, re.MULTILINE), "SKILL.md missing description"
    skill_lines = len(skill_md.splitlines())
    assert 90 <= skill_lines <= 230, f"SKILL.md line count out of crisp target range: {skill_lines}"

    # Verify GITHUB_URL.txt
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert gh_lines and gh_lines[0].strip() == EXPECTED_GITHUB_URL, f"GITHUB_URL.txt mismatch: {gh_lines}"

    # Verify SUBMISSION.md sections
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("好任务", "好作品", "好效果"):
        assert re.search(rf"^#+\s*{heading}\b", sub_md, re.MULTILINE), f"SUBMISSION.md missing heading '{heading}'"

    # Verify config JSON validity
    json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def main() -> int:
    tests = [
        ("c01_medical_review_grouped_ordinals_and_split_runs", test_c01_medical_review_with_grouped_ordinals_and_split_runs),
        ("c02_c03_cross_section_and_dynamic_output_contract", test_c02_c03_cross_section_and_dynamic_output_contract),
        ("adversarial_validator_guards", test_adversarial_validator_guards),
        ("missing_corrupt_and_plain_text_fallbacks", test_missing_corrupt_and_plain_text_fallbacks),
        ("cli_end_to_end_subprocess", test_cli_end_to_end_subprocess),
        ("package_hygiene_and_harbor_preflight", test_package_hygiene_and_harbor_preflight),
    ]
    passed = 0
    for name, fn in tests:
        fn()
        passed += 1
        print(f"[PASS] {name}")

    all_files = [p for p in SKILL_ROOT.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in all_files)
    print(
        json.dumps(
            {
                "tests_passed": passed,
                "tests_total": len(tests),
                "package_file_count": len(all_files),
                "package_total_bytes": total_bytes,
                "skill_md_lines": len((SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
