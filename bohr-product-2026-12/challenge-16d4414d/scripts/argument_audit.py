#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""论文逻辑与论证审查离线工具（纯标准库，可选 PyMuPDF 读 PDF）。

核心原则：只报告可由输入原文直接核对的问题；每条 finding 带精确句子定位、
原文摘录与字符偏移；无法确认的条目进 uncertainties / needs_review，不补造结论。

子命令：
  inspect  查看案例结构、材料可读性、output_contract 字段
  review   解析材料 -> 抽取主张 -> 规则审查 -> 生成 result.json 与 audit_report.json
  validate 调用包内 validate_output.py 校验结果
所有 JSON 输出 UTF-8 无 BOM、newline=\\n。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TOOL_VERSION = "1.1.0"
STATUS_ENUM = ("answered", "partial", "insufficient_evidence", "input_error")
TYPE_ENUM = ("fact_error", "evidence_insufficient", "norm_issue", "suggestion")
SEVERITY_ENUM = ("critical", "major", "minor", "suggestion")
FACET_ENUM = (
    "fact_verification",
    "citation_support",
    "method_design",
    "statistics_report",
    "argument_chain",
    "academic_norm",
    "cross_section",
    "claim_extraction",
)
CHECKLIST = (
    ("fact_verification", "事实核验", "仅限材料内部可直接核对的事实/数值冲突"),
    ("citation_support", "引用支持", "核对引用存在性与引用-结论关联；不联网，不核对被引文献内容"),
    ("method_design", "方法设计", "设计类型与结论因果强度是否匹配"),
    ("statistics_report", "统计报告", "样本量/统计方法是否报告；不复算统计量"),
    ("argument_chain", "论证链", "主张强度、承诺-交付、相关-因果等推理跳跃"),
    ("academic_norm", "学术规范", "章节完整性、引用-参考文献对应"),
    ("cross_section", "跨章节一致性", "摘要/结果/结论的数值与主张一致性"),
)
KNOWN_FIELD_MAP = {
    "case_id": "case_id",
    "result": "result",
    "findings": "findings",
    "issues": "findings",
    "claims": "claims",
    "coverage": "coverage",
    "sources": "sources",
    "uncertainties": "uncertainties",
    "uncertainty": "uncertainties",
    "change_records": "change_records",
    "changes": "change_records",
    "review_status": "review_status",
    "status": "status",
    "limits": "limits",
    "summary": "summary",
    "verdict": "verdict",
    "checklist": "checklist",
}

CN_STOP = set(
    "本研究 本文 我们 通过 进行 分析 结果 表明 显示 方法 数据 基于 以及 可以 这一 这些 其中 相关 "
    "不同 显著 提高 影响 作用 具有 对于 关于 目的 旨在 探讨 探究 评估 调查 研究 采用 使用 结合 "
    "发现 论文 文章 工作 实验 结果 显示 说明 证明 因此 所以 然而 但是 并且 而且 或者 以及 及其 "
    "存在 一个 一种 对 于 在 中 的 了 和 与 及 或 被 为 是 有 也 都 就 而 从 到 向 由 以 用 将 把 "
    "能 会 可 需要 应 该 其 此 该 本 各 某 这 那 些 等".split()
)
EN_STOP = set(
    "the a an of in on at to for from by with and or but not no is are was were be been being this "
    "that these those we our their they them it its as which who whom whose what when where how why "
    "can may might should would could will shall do does did have has had study paper work results "
    "result show shows shown suggest suggests demonstrate indicates indicate using used use based "
    "through between among into than then also more most such other some any all both each".split()
)

HEADING_RE = re.compile(
    r"^\s*(?:#{1,4}\s+.+$"
    r"|\d+(?:\.\d+)*[.、)]?\s*[^\n]{1,48}$"
    r"|[一二三四五六七八九十]+[、.]\s*[^\n]{1,32}$"
    r"|(?:摘\s*要|关键词|Abstract|Key\s*words|引\s*言|前\s*言|Introduction|Background|"
    r"材料与方法|研究方法|方\s*法|Methods?|Materials\s+and\s+Methods|结\s*果|Results?|"
    r"讨\s*论|Discussion|结\s*论|Conclusions?|参考文献|References|致\s*谢|"
    r"Acknowledg(?:e)?ments?|局\s*限|Limitations?)\s*(?:[:：].*)?$)",
    re.I,
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

CLAIM_CUES = re.compile(
    r"(表明|显示|说明|证明|证实|发现|认为|提出|指出|揭示|意味着|可见|因此|综上|总结|"
    r"旨在|目的在于|本文|本研究|本工作|我们|导致|引起|造成|使得|促使|"
    r"首次|first\s+(?:study|report|time|to)|\bprove[nsd]?\b|"
    r"suggest|show|demonstrat|indicat|reveal|"
    r"we\s+(?:find|found|show|shown|demonstrate|conclude|argue|propose|report|observe)|"
    r"conclude|argue|propose|hypothesi[sz]|imply|evidence|results?\s+(?:show|suggest|indicate))",
    re.I,
)
STRENGTH_RE = re.compile(
    r"(首次|首创|唯一|填补空白|证明了|证实了|完全证明|必然|总是|从不|一定|必然导致|"
    r"first\s+to|for\s+the\s+first\s+time|the\s+only|only\s+study|\bprove[nsd]?\b|"
    r"definitively|always|never|without\s+exception|unprecedented)",
    re.I,
)
CAUSAL_RE = re.compile(
    r"(导致|引起|造成|使得|促使|决定性|归因于|引发|使.{0,8}(?:增加|降低|升高|下降|改善|恶化)|"
    r"cause[sd]?|causes|caused|lead[s]?\s+to|led\s+to|result[s]?\s+in|resulted\s+in|"
    r"because\s+of|due\s+to|attribut(?:e|ed|es|ing)|drive[s]?|driven\s+by|induce[sd]?)",
    re.I,
)
HEDGE_RE = re.compile(r"(可能|提示|相关|关联|伴随|倾向|也许|或许|假设|假定|may|might|could|correlat|associat|hypothesi)", re.I)
CITATION_RE = re.compile(r"(\[\d+(?:\s*[-,，]\s*\d+)*\]|\(\s*[A-Z][^()]{0,60}\d{4}[^()]{0,20}\)|（\s*[^（）]{0,60}\d{4}[^（）]{0,20}）|[A-Z][a-z]+(?:\s+et\s+al\.?)?[^.]{0,20}\(\d{4}\))")
HYPOTHESIS_RE = re.compile(r"(假设|假定|假设情形|倘若|如果.{0,20}则|hypothes|suppose|assum(?:e|es|ed|ing)|what\s+if|if\s+[^.]{1,60}\bthen\b)", re.I)
CONTROL_RE = re.compile(r"(对照组|空白对照|阴性对照|阳性对照|安慰剂对照|control\s+group|placebo|sham)", re.I)
CITED_RE = re.compile(r"(文献\s*\[\d+\]|已有研究|先前研究|previous\s+stud(?:y|ies)|prior\s+work|reported\s+by|et\s+al)", re.I)
OBSERVATIONAL_RE = re.compile(
    r"(观察性|横断面|问卷调查|问卷|回顾性|队列研究|病例对照|相关性分析|相关分析|抽样调查|"
    r"observational|cross-sectional|cross\s+sectional|survey|retrospective|cohort|case.control|"
    r"questionnaire|correlat(?:ion|ional)\s+analysis)", re.I
)
EXPERIMENTAL_RE = re.compile(
    r"(随机|随机对照|干预试验|动物实验|细胞实验|体内实验|体外实验|双盲|单盲|"
    r"randomi[sz]ed|RCT|intervention\s+(?:trial|study)|experiment(?:al)?\s+(?:design|study|animal)|in\s+vivo|in\s+vitro)", re.I
)
AIM_RE = re.compile(
    r"(旨在|目的在于|目的是|本(?:文|研究|工作)(?:旨在|试图|拟|提出|构建|考察|探讨|分析|评估|调查)|"
    r"we\s+(?:aim\s+to|set\s+out\s+to|propose\s+to|investigate|examine|explore|assess)|"
    r"(?:this|the\s+present)\s+(?:study|paper|work)\s+(?:aims?|sets?\s+out|seeks?|proposes?)\s+to|"
    r"in\s+this\s+(?:paper|study),?\s+we)", re.I
)
PROMISE_RE = re.compile(r"(将|会|拟|旨在|试图|提出|构建|考察|探讨|评估|调查|分析|验证|揭示|aim|propose|investigate|examine|explore|assess|test|validate|reveal|elucidate)", re.I)
REPRO_STAT_RE = re.compile(r"(样本量|样本数|例数|受试者|患者|参与者|n\s*[=＝]\s*\d+|\d+\s*(?:名|例|位|份)\s*(?:患者|参与者|受试者|对象|样本|大学生|病人|人)|检验|方差分析|回归|卡方|t\s*检验|相关分析|ANOVA|Mann|Wilcoxon|置信区间|CI|p\s*[<≤=]|statistical\s+test|regression|chi.?square|t.test|confidence\s+interval)", re.I)
SAMPLE_RE = re.compile(r"(?<![A-Za-z])(?:n\s*[=＝]\s*(\d{1,6})|(\d{1,6})\s*(?:名|例|位|份|人)\s*(?:患者|参与者|受试者|对象|样本|健康|学生|志愿者|病人)?[^。.;]{0,10}?)|(\d{1,6})\s+(?:patients|participants|subjects|samples|volunteers|individuals|cases)\b", re.I)
SAMPLE_LABEL_RE = re.compile(r"总(?:共)?(?:纳入|收集|纳入分析)?(?:样本|病例|受试者)?\s*(?:n\s*[=＝]\s*)?(\d{1,6})\s*(?:名|例|位|份|人)?", re.I)
METRIC_RE = re.compile(r"(准确率|准确度|灵敏度|敏感度|特异度|特异性|召回率|精确率|F1|AUC|accuracy|sensitivity|specificity|recall|precision|F1)", re.I)
NUM_AFTER_METRIC_RE = re.compile(r"[:：=＝]?\s*(\d+(?:\.\d+)?)\s*(%|％|个百分点)?")
P_RE = re.compile(r"\bp\s*([<≤=＝])\s*(0?\.\d+|\d+(?:\.\d+)?)", re.I)
REF_NUM_RE = re.compile(r"^\s*(?:\[\s*(\d+)\s*\]|(\d+)\s*[.、)]\s+)")
SECTION_KEYWORDS = {
    "abstract": re.compile(r"(摘\s*要|abstract|summary)", re.I),
    "introduction": re.compile(r"(引\s*言|前\s*言|introduction|background|绪\s*论)", re.I),
    "methods": re.compile(r"(材料与方法|研究方法|方\s*法|method|material)", re.I),
    "results": re.compile(r"(结\s*果|results?|findings)", re.I),
    "discussion": re.compile(r"(讨\s*论|discussion)", re.I),
    "conclusion": re.compile(r"(结\s*论|conclusion|总结|小结|结语)", re.I),
    "references": re.compile(r"(参考文献|references|bibliography|引用文献)", re.I),
}

# 研究目的/疑问中的“是否导致”不是作者已经断言的因果结论。按疑问从句
# 定位，而不是排除整句，使同句后半段的真实因果结果仍可被检出。
EN_RESEARCH_BEFORE_QUESTION_RE = re.compile(
    r"\b(?:(?:aim(?:ed|s|ing)?|seek|seeks|sought|set\s+out|examin(?:e|ed|es|ing)|"
    r"investigat(?:e|ed|es|ing)|assess(?:ed|es|ing)?|evaluat(?:e|ed|es|ing)|"
    r"explor(?:e|ed|es|ing)|test(?:ed|s|ing)?|stud(?:y|ied|ies|ying)|"
    r"analy[sz](?:e|ed|es|ing)|determin(?:e|ed|es|ing)|establish(?:ed|es|ing)?|"
    r"clarif(?:y|ied|ies|ying)|verif(?:y|ied|ies|ying)|ask(?:ed|s|ing)?|"
    r"address(?:ed|es|ing)?|wonder(?:ed|s|ing)?)\b|"
    r"(?:remain(?:s|ed)?|is|was|be|been)\s+(?:unclear|unknown|uncertain|unanswered|open|"
    r"not\s+(?:known|clear|certain|answered))|"
    r"(?:has|have)\s+not\s+been\s+(?:answered|resolved|determined|established))"
    r"[^.!?;]{0,140}$", re.I)
EN_QUESTION_MARKER_RE = re.compile(r"\b(?:whether|if)\b", re.I)
CN_QUESTION_MARKER_RE = re.compile(r"是否|有无|有没有|能否|会不会|可否")
EN_DIRECT_QUESTION_RE = re.compile(
    r"(?:^|[.!?;。！？；]\s*|\b(?:and|but|however)\s+)"
    r"(?:(?:how|why|what|when|where|which|who|whom|whose)\s+)?"
    r"(?P<question>does|do|did|is|are|was|were|can|could|will|would|may|might|should)\b", re.I)
CN_DIRECT_QUESTION_MARKER_RE = re.compile(r"是否|有无|有没有|能否|会不会|可否|吗")
NEGATED_CAUSAL_LEAD_RE = re.compile(
    r"(?:\b(?:can\s*not|cannot|can't|could\s+not|couldn't|does\s+not|doesn't|"
    r"did\s+not|didn't|do\s+not|don't|unable\s+to|fail(?:s|ed)?\s+to|insufficient\s+to)\s+"
    r"(?:prove|establish|demonstrate|show|confirm|conclude|infer|imply)\b|"
    r"无法证明|不能证明|未能证明|无法证实|不能证实|未能证实|不足以证明|不能说明|无法说明)",
    re.I,
)
NEGATED_STRONG_PREFIX_RE = re.compile(
    r"\b(?:can\s*not|cannot|can't|could\s+not|couldn't|does\s+not|doesn't|"
    r"did\s+not|didn't|do\s+not|don't|unable\s+to|fail(?:s|ed)?\s+to|insufficient\s+to|not\s+to)\s+$",
    re.I,
)
ABBREV_END_RE = re.compile(
    r"(?:\b(?P<etal>et\s+al)|\b(?:e\.g|i\.e|vs|etc|ca|approx|Figs?|Eqs?|Tabs?|Refs?|Nos?|Vols?|Dr|Prof|Mr|Mrs|Ms|St))$",
    re.I,
)
ASSERTION_BOUNDARY_RE = re.compile(
    r"([.!?;。！？；]|\b(?:however|nevertheless|yet)\b|"
    r"\b(?:and|but)\s+(?:(?:we|the\s+(?:results?|study|analysis))\s+)?"
    r"(?:found|find|show(?:s|ed)?|demonstrat(?:e|ed|es)|conclud(?:e|ed|es)|"
    r"report(?:ed|s)?|observ(?:e|ed|es)|indicat(?:e|ed|es))\b|"
    r",\s*(?:finding|showing|demonstrating|indicating)\b|"
    r"但|但是|然而|不过|结果显示|结果表明|研究发现|我们发现|本文发现|本研究发现|证实|证明)", re.I)


def _question_clause_end(text, start):
    match = ASSERTION_BOUNDARY_RE.search(text, start)
    return match.start() if match else len(text)


def _nonassertive_causal_spans(text):
    """返回研究疑问或显式否定证明从句的范围；保留疑问前后由结果动词引出的断言。"""
    spans = []
    if text.strip().endswith(("?", "？")):
        # 直接疑问句按疑问从句屏蔽，而非屏蔽整句：例如
        # “We found X causes Y; does Z cause Q?”中前一个 causes 仍是断言。
        for match in EN_DIRECT_QUESTION_RE.finditer(text):
            spans.append((match.start("question"), _question_clause_end(text, match.end("question"))))
        for marker in CN_DIRECT_QUESTION_MARKER_RE.finditer(text):
            start = marker.start()
            if marker.group(0) == "吗":
                # “吗”在句末，因果词位于它之前；只回退到本分句起点，
                # 以免屏蔽“我们证实……，但……吗？”中的前一个真实结论。
                start = 0
                for boundary in re.finditer(r"[,，;；]|但(?:是)?|然而|不过", text[:marker.start()]):
                    start = boundary.end()
            spans.append((start, _question_clause_end(text, marker.end())))
    for marker in EN_QUESTION_MARKER_RE.finditer(text):
        prefix = text[max(0, marker.start() - 180):marker.start()]
        # whether 疑问从句无需白名单；if 还可能是条件句，需研究或不确定语境。
        if marker.group(0).lower() == "whether" or EN_RESEARCH_BEFORE_QUESTION_RE.search(prefix):
            end = _question_clause_end(text, marker.end())
            if marker.group(0).lower() == "whether":
                chunk = text[marker.start():end]
                # “whether (or not) ..., <主句>”是让步而非疑问，不能屏蔽主句结论。
                concession = re.search(r"\bor\s+not\b[^.!?;?]*,", chunk, re.I)
                if concession:
                    end = marker.start() + concession.end() - 1
                elif (re.search(r"(?:^|[.!?;。！？；])\s*$", text[:marker.start()])
                      or re.search(r"\b(?:regardless|irrespective)\s+of\s+$", prefix, re.I)):
                    # 句首“Whether ..., <主句>”（或“Regardless of whether ..., <主句>”）无“or not”时同样是让步从句，
                    # 需在逗号处结束屏蔽，以免掩盖主句中的因果越界；但并列主语从句（Whether A, B, or C ... remains unclear）除外。
                    is_list_subject = re.search(
                        r",\s*(?:or|and)\b[^,]*\b(?:(?:remains?|is|was|are|were|has\s+not\s+been|have\s+not\s+been)\s+"
                        r"(?:unclear|unknown|uncertain|unanswered|open|debated|controversial|"
                        r"not\s+(?:known|clear|certain|answered)|answered|resolved|determined|established))\s*[.?!。？！]?$",
                        chunk, re.I,
                    )
                    if not is_list_subject:
                        comma_pos = chunk.find(",")
                        while comma_pos != -1:
                            after_comma = chunk[comma_pos + 1:]
                            if re.match(r"\s*or\b", after_comma, re.I):
                                next_comma = chunk.find(",", comma_pos + 1)
                                if next_comma == -1:
                                    comma_pos = -1
                                    break
                                comma_pos = next_comma
                                continue
                            break
                        if comma_pos != -1:
                            end = marker.start() + comma_pos
            spans.append((marker.start(), end))
    for marker in CN_QUESTION_MARKER_RE.finditer(text):
        # 是否/有无/能否等本身就是疑问标记，不要求前置研究动词白名单。
        spans.append((marker.start(), _question_clause_end(text, marker.end())))
    for neg in NEGATED_CAUSAL_LEAD_RE.finditer(text):
        # 显式局限性声明（如“cannot prove that X causes Y”/“不能证明A导致B”）不是因果断言。
        spans.append((neg.start(), _question_clause_end(text, neg.end())))
    return spans


def _assertive_causal_cues(text):
    spans = _nonassertive_causal_spans(text)
    return [match for match in CAUSAL_RE.finditer(text)
            if not any(start <= match.start() < end for start, end in spans)]


def _assertive_strong_match(text):
    for match in STRENGTH_RE.finditer(text):
        prefix = text[max(0, match.start() - 32):match.start()]
        if NEGATED_STRONG_PREFIX_RE.search(prefix):
            continue
        return match
    return None


def now_utc() -> str:
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path: Path):
    raw = path.read_text(encoding="utf-8-sig")
    return json.loads(raw)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")


def decode_bytes(data: bytes):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return None


def load_pdf_text(path: Path):
    try:
        import fitz  # type: ignore
    except Exception:
        return None, "pdf_library_unavailable"
    try:
        doc = fitz.open(str(path))
        parts = []
        for i, page in enumerate(doc):
            parts.append(page.get_text() or "")
        doc.close()
        text = "\n".join(parts)
        return text, ("ok" if text.strip() else "pdf_no_text_layer")
    except Exception as exc:  # noqa: BLE001
        return None, "pdf_parse_error: %s" % str(exc)[:120]


def _is_generated_output_path(path):
    """自动扫描时排除 review 生成物，而非把 JSON 主材料一律排除。"""
    if path.suffix.lower() != ".json":
        return False
    stem = path.stem.lower().replace("-", "_")
    prefixes = ("result", "audit", "claims", "paper_structure", "structure", "inspect", "validation_report")
    return any(stem == prefix or stem.startswith(prefix + "_") or stem.endswith("_" + prefix)
               for prefix in prefixes)


def load_case(case_path: Path, input_dir: Path | None):
    warnings = []
    errors = []
    case = None
    try:
        case = read_json(case_path)
    except FileNotFoundError:
        errors.append("case_not_found: %s" % case_path)
        return {
            "case": None, "case_id": "", "output_contract": [], "task_text": "",
            "materials": [], "primary": None, "warnings": warnings, "errors": errors,
        }
    except Exception as exc:  # noqa: BLE001
        errors.append("case_invalid_json: %s" % str(exc)[:160])
        return {
            "case": None, "case_id": "", "output_contract": [], "task_text": "",
            "materials": [], "primary": None, "warnings": warnings, "errors": errors,
        }
    if not isinstance(case, dict):
        errors.append("case_root_not_object: %s" % type(case).__name__)
        return {
            "case": None, "case_id": "", "output_contract": [], "task_text": "",
            "materials": [], "primary": None, "warnings": warnings, "errors": errors,
        }
    if input_dir is None:
        input_dir = case_path.parent
    case_id = str(case.get("case_id") or case.get("caseId") or case.get("id") or "").strip()
    if not case_id:
        warnings.append("case_id_missing_in_input")

    # task text from case.json + task.md
    task_parts = []
    for k in ("task", "task_text", "instruction", "prompt", "question"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            task_parts.append(v)
    task_md = input_dir / "task.md"
    task_md_text = ""
    if task_md.exists():
        try:
            task_md_text = task_md.read_text(encoding="utf-8-sig")
            task_parts.append(task_md_text)
        except Exception as exc:  # noqa: BLE001
            warnings.append("task_md_unreadable: %s" % str(exc)[:80])
    task_text = "\n\n".join(task_parts)

    # output contract
    contract_raw = None
    for k in ("output_contract", "output_fields", "required_outputs", "expected_output", "outputs", "required_fields"):
        if case.get(k) is not None:
            contract_raw = case.get(k)
            break
    contract, contract_note = normalize_contract(contract_raw)
    if contract_note:
        warnings.append(contract_note)

    materials = []
    seen = {str(case_path.resolve())}
    for _k in ("paper_text", "manuscript", "article_text", "paper_full_text", "full_text"):
        _v = case.get(_k)
        if isinstance(_v, str) and _v.strip():
            materials.append({
                "material_id": "paper_inline", "path": "case.json:%s" % _k, "kind": "inline",
                "title": str(case.get("title") or ""), "text": _v, "parse_method": "inline",
                "notes": ["paper_text_from_case_json"], "declared": True,
            })
            break
    specs = []
    for k in ("materials", "files", "inputs", "documents"):
        v = case.get(k)
        if isinstance(v, list):
            specs.extend(v)
        elif isinstance(v, dict):
            specs.append(v)
    for i, spec in enumerate(specs):
        if isinstance(spec, str):
            spec = {"path": spec}
        if not isinstance(spec, dict):
            warnings.append("material_spec_ignored[%d]" % i)
            continue
        inline = None
        for k in ("text", "content", "paper_text", "manuscript", "body"):
            v = spec.get(k)
            if isinstance(v, str) and v.strip():
                inline = v
                break
        rel = str(spec.get("path") or spec.get("file") or spec.get("name") or "").strip()
        mid = str(spec.get("id") or spec.get("material_id") or ("M%d" % (len(materials) + 1)))
        if inline is not None:
            materials.append({
                "material_id": mid, "path": rel or ("inline:%s" % mid), "kind": "inline",
                "title": str(spec.get("title") or ""), "text": inline, "parse_method": "inline",
                "notes": [], "declared": True,
            })
            seen.add(rel)
            continue
        if not rel:
            warnings.append("material_without_path_or_text[%d]" % i)
            continue
        p = (input_dir / rel) if not Path(rel).is_absolute() else Path(rel)
        if not p.exists():
            warnings.append("material_missing: %s" % rel)
            materials.append({
                "material_id": mid, "path": rel, "kind": "missing", "title": "",
                "text": "", "parse_method": "unreadable", "notes": ["file_not_found"], "declared": True,
            })
            seen.add(str(p.resolve()) if p.exists() else rel)
            continue
        add_material(materials, mid, rel, p, spec, warnings, seen)

    # scan input dir for undeclared material files
    if input_dir.is_dir():
        skip = {"case.json", "task.md", "config.json", "challenge.json"}
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file():
                continue
            if p.name.lower() in skip or _is_generated_output_path(p):
                continue
            if str(p.resolve()) in seen:
                continue
            if any(part.startswith(".") for part in p.relative_to(input_dir).parts):
                continue
            rel = str(p.relative_to(input_dir)).replace("\\", "/")
            add_material(materials, "M%d" % (len(materials) + 1), rel, p, {}, warnings, seen)

    # pick primary manuscript
    primary = None
    cands = [m for m in materials if m["text"].strip() and m["kind"] in ("txt", "md", "pdf", "tex", "inline", "csv", "json")]
    if cands:
        def score(m):
            name = (m["path"] + " " + m.get("title", "")).lower()
            bonus = 0
            if re.search(r"(paper|manuscript|article|正文|论文|论文正文|manuscript)", name):
                bonus += 2
            if m["kind"] in ("txt", "md", "pdf", "tex", "inline") or (
                m["kind"] == "json" and "json_text_field_extracted" in m.get("notes", [])
            ):
                bonus += 1
            return (bonus, len(m["text"]))
        primary = max(cands, key=score)
    if primary is None:
        errors.append("no_readable_text_material")
    return {
        "case": case, "case_id": case_id, "output_contract": contract,
        "task_text": task_text, "task_md_text": task_md_text,
        "input_dir": str(input_dir), "materials": materials, "primary": primary,
        "warnings": warnings, "errors": errors,
    }


def add_material(materials, mid, rel, p, spec, warnings, seen):
    try:
        seen.add(str(p.resolve()))
    except OSError:
        seen.add(rel)
    suffix = p.suffix.lower()
    text = ""
    method = "unreadable"
    notes = []
    kind = "other"
    if suffix == ".pdf":
        kind = "pdf"
        text, status = load_pdf_text(p)
        if text is None:
            notes.append(status)
            if status == "pdf_library_unavailable":
                warnings.append("pdf_library_unavailable: %s" % rel)
            else:
                warnings.append("pdf_unreadable: %s (%s)" % (rel, status))
            text = ""
        else:
            if status != "ok":
                notes.append(status)
            method = "pymupdf"
    elif suffix in (".txt", ".md", ".markdown", ".tex", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".rtf"):
        kind = "json" if suffix == ".json" else ("txt" if suffix != ".md" else "md")
        try:
            data = p.read_bytes()
            if len(data) > 4 * 1024 * 1024:
                notes.append("file_truncated_at_4MB")
                data = data[: 4 * 1024 * 1024]
            text = decode_bytes(data) or ""
            method = "text"
            if suffix == ".json":
                try:
                    obj = json.loads(text)
                    if isinstance(obj, dict):
                        t = obj.get("text") or obj.get("paper_text") or obj.get("content")
                        if isinstance(t, str) and t.strip():
                            text = t
                            notes.append("json_text_field_extracted")
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            notes.append("read_error: %s" % str(exc)[:80])
            warnings.append("material_unreadable: %s" % rel)
    else:
        kind = "binary_or_other"
        notes.append("unsupported_type:%s" % suffix)
        warnings.append("material_unsupported_type: %s" % rel)
    mid = str(spec.get("id") or mid) if isinstance(spec, dict) else mid
    materials.append({
        "material_id": mid, "path": rel, "kind": kind, "title": str(spec.get("title") or "") if isinstance(spec, dict) else "",
        "text": text or "", "parse_method": method, "notes": notes, "declared": bool(spec),
        "bytes": p.stat().st_size,
    })


def normalize_contract(raw):
    if raw is None:
        return [], "output_contract_not_found_in_case"
    fields = []
    note = ""
    if isinstance(raw, str):
        s = raw.strip()
        if s.startswith("{") or s.startswith("["):
            try:
                raw = json.loads(s)
            except Exception:  # noqa: BLE001
                note = "output_contract_string_not_json; split by punctuation"
                fields = [x.strip() for x in re.split(r"[,，;；\n]", s) if x.strip()]
        else:
            note = "output_contract_given_as_text; split by punctuation"
            fields = [x.strip() for x in re.split(r"[,，;；\n]", s) if x.strip()]
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, dict):
                name = v.get("field") or v.get("name") or v.get("key") or k
            else:
                name = k
            fields.append(str(name))
    elif isinstance(raw, list):
        for i, item in enumerate(raw):
            if isinstance(item, str):
                fields.append(item.strip())
            elif isinstance(item, dict):
                name = item.get("field") or item.get("name") or item.get("key") or item.get("id")
                fields.append(str(name) if name else "field_%d" % (i + 1))
            else:
                note = note or "output_contract_list_item_ignored"
    elif isinstance(raw, str) and not fields:
        fields = [x.strip() for x in re.split(r"[,，;；\n]", raw) if x.strip()]
    out = []
    for f in fields:
        f = str(f).strip()
        if f and f not in out:
            out.append(f)
    return out, note


def split_sentences(text: str, base: int):
    """Return list of (start, end, sentence_text) offsets in the full text."""
    out = []
    n = len(text)
    i = 0
    start = 0
    while i < n:
        ch = text[i]
        boundary = None
        if ch in "。！？!?":
            boundary = i + 1
        elif ch in "；;":
            boundary = i + 1
        elif ch == "." and (i + 1 == n or text[i + 1] in " \t\r\n\"”’')" or text[i + 1] in "）)】]"):
            if not (i + 1 < n and text[i + 1].isdigit()):
                abbr = ABBREV_END_RE.search(text[start:i])
                is_abbr = False
                if abbr and i + 1 < n and text[i + 1] in " \t":
                    rest = text[i + 1:].lstrip(" \t")
                    if abbr.group("etal"):
                        is_abbr = bool(rest) and (rest[0] in "([,;" or rest[0].islower())
                    else:
                        is_abbr = bool(rest) and not rest.startswith("\n")
                if not is_abbr:
                    boundary = i + 1
        if boundary is not None:
            j = boundary
            while j < n and text[j] in " \t\r\n":
                j += 1
            raw = text[start:boundary]
            piece = raw.strip()
            if piece:
                lead = len(raw) - len(raw.lstrip())
                trail = len(raw) - len(raw.rstrip())
                out.append((base + start + lead, base + boundary - trail, piece))
            start = j
            i = j
            continue
        i += 1
    if start < n:
        raw = text[start:]
        piece = raw.strip()
        if piece:
            lead = len(raw) - len(raw.lstrip())
            trail = len(raw) - len(raw.rstrip())
            out.append((base + start + lead, base + n - trail, piece))
    return out


def split_paragraphs(text: str, base: int):
    """Split on blank lines; also treat heading lines as boundaries. Returns (start,end,text)."""
    paras = []
    lines = text.splitlines(keepends=True)
    pos = 0
    cur_start = None
    cur_end = None
    body = text

    def flush():
        nonlocal cur_start, cur_end
        if cur_start is not None and cur_end is not None and cur_end > cur_start:
            paras.append((cur_start, cur_end, body[cur_start - base:cur_end - base]))
        cur_start = None
        cur_end = None

    for line in lines:
        line_start = pos
        pos += len(line)
        stripped = line.strip()
        is_heading = bool(HEADING_RE.match(stripped)) and len(stripped) <= 80
        if not stripped:
            flush()
            continue
        if is_heading:
            flush()
            lead = len(line) - len(line.lstrip())
            hs = base + line_start + lead
            he = hs + len(stripped)
            paras.append((hs, he, stripped))
            continue
        if cur_start is None:
            cur_start = base + line_start
        cur_end = base + pos - (len(line) - len(line.rstrip("\r\n")))
    flush()
    return paras


def build_structure(text: str):
    """Split text into sections / paragraphs / sentences with stable ids and offsets."""
    sections = []
    lines = text.splitlines(keepends=True)
    pos = 0
    heading_positions = []
    for line in lines:
        line_start = pos
        pos += len(line)
        stripped = line.strip()
        if stripped and len(stripped) <= 80 and HEADING_RE.match(stripped):
            heading_positions.append((line_start, pos, stripped.lstrip("#").strip()))
    # build sections
    if not heading_positions:
        sections.append({"title": "full_text", "start": 0, "end": len(text)})
    else:
        if heading_positions[0][0] > 0:
            pre = text[: heading_positions[0][0]]
            if pre.strip():
                sections.append({"title": "(head)", "start": 0, "end": heading_positions[0][0] - (len(pre) - len(pre.rstrip()))})
        for idx, (hs, he, title) in enumerate(heading_positions):
            nxt = heading_positions[idx + 1][0] if idx + 1 < len(heading_positions) else len(text)
            sections.append({"title": title, "start": hs, "end": nxt, "heading_end": he})
    out_sections = []
    flat_sentences = []
    pidx = 0
    sidx = 0
    for s_i, sec in enumerate(sections, 1):
        seg = text[sec["start"]: sec["end"]]
        paras = split_paragraphs(seg, sec["start"])
        sec_kind = section_kind(sec["title"])
        p_out = []
        for (ps, pe, ptxt) in paras:
            pidx += 1
            pid = "P%d" % pidx
            sents = []
            for (ss, se, stxt) in split_sentences(ptxt, ps):
                sidx += 1
                sent = {"sentence_id": "S%d" % sidx, "section_id": "S%d" % s_i, "paragraph_id": pid,
                        "start": ss, "end": se, "text": stxt}
                sents.append(sent)
                flat_sentences.append(sent)
            p_out.append({"paragraph_id": pid, "start": ps, "end": pe, "text": ptxt, "sentences": sents})
        out_sections.append({
            "section_id": "S%d" % s_i, "title": sec["title"], "kind": sec_kind,
            "start": sec["start"], "end": sec["end"],
            "heading_end": sec.get("heading_end", sec["start"]),
            "paragraphs": p_out,
        })
    return {
        "char_length": len(text),
        "section_count": len(out_sections),
        "sentence_count": len(flat_sentences),
        "sections": out_sections,
        "sentences": flat_sentences,
    }


def section_kind(title: str):
    for kind, rx in SECTION_KEYWORDS.items():
        if rx.search(title):
            return kind
    return "other"


def cjk_tokens(text: str):
    toks = []
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        # crude 2-3 char chunks using common words; also keep full run for phrase matching
        toks.append(run)
        if len(run) > 2:
            for k in range(0, len(run) - 1, 2):
                toks.append(run[k:k + 2])
    return toks


def en_tokens(text: str):
    return [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text)]


def content_tokens(text: str):
    toks = []
    for t in cjk_tokens(text):
        if t not in CN_STOP and len(t) >= 2:
            toks.append(t)
    for w in en_tokens(text):
        if w not in EN_STOP and len(w) >= 4:
            toks.append(w)
    return toks


def extract_claims(structure):
    claims = []
    for sent in structure["sentences"]:
        text = sent["text"]
        if len(re.sub(r"\s+", "", text)) < 6:
            continue
        cue = CLAIM_CUES.search(text)
        marker = cue or STRENGTH_RE.search(text) or CAUSAL_RE.search(text)
        if not marker:
            continue
        cue = marker
        assertive_causal_cues = _assertive_causal_cues(text)
        strong_match = _assertive_strong_match(text)
        research_question = bool(_nonassertive_causal_spans(text))
        ctype = "assertion"
        if HYPOTHESIS_RE.search(text):
            ctype = "hypothesis"
        elif CITED_RE.search(text) or CITATION_RE.search(text):
            ctype = "cited_source_summary"
        elif strong_match:
            ctype = "novelty_or_strong_claim"
        elif assertive_causal_cues:
            ctype = "causal_claim"
        elif re.search(r"(结果显示|结果表明|we\s+(?:find|found|show|observe)|results?\s+(?:show|suggest|indicate)|显著|显著地|P\s*[<≤])", text, re.I):
            ctype = "result_claim"
        elif AIM_RE.search(text) or research_question:
            ctype = "aim_claim"
        claims.append({
            "claim_id": "C%d" % (len(claims) + 1),
            "sentence_id": sent["sentence_id"],
            "section_id": sent["section_id"],
            "paragraph_id": sent["paragraph_id"],
            "char_start": sent["start"],
            "char_end": sent["end"],
            "quote": text,
            "type": ctype,
            "attribution": ("cited_source" if ctype == "cited_source_summary" else ("hypothesis" if ctype == "hypothesis" else "author")),
            "causal": bool(assertive_causal_cues),
            "strong": bool(strong_match),
            "hedged": bool(HEDGE_RE.search(text)),
            "citations": CITATION_RE.findall(text),
            "cue": cue.group(0),
        })
    return claims


def finding(seq, facet, ftype, severity, section_id, sent, kind, reason, suggestion, needs_review=False, evidence=None, claim_id=None):
    return {
        "finding_id": "F%d" % seq,
        "facet": facet if facet in FACET_ENUM else "argument_chain",
        "type": ftype if ftype in TYPE_ENUM else "evidence_insufficient",
        "severity": severity if severity in SEVERITY_ENUM else "minor",
        "kind": kind,
        "location": {
            "section_id": section_id,
            "paragraph_id": sent.get("paragraph_id", "") if sent else "",
            "sentence_id": sent.get("sentence_id", "") if sent else "",
            "quote": sent["text"] if sent else "",
            "char_start": sent["start"] if sent else 0,
            "char_end": sent["end"] if sent else 0,
        },
        "reason": reason,
        "suggestion": suggestion,
        "needs_review": bool(needs_review),
        "evidence": evidence or [],
        "claim_id": claim_id or "",
    }


def section_text(structure, kinds):
    out = []
    found = []
    for sec in structure["sections"]:
        if sec["kind"] in kinds:
            found.append(sec["kind"])
            for p in sec["paragraphs"]:
                out.append(p["text"])
    return "\n".join(out), set(found)


def run_audit(structure, claims, case_id, task_text, material_id, warnings):
    findings = []
    uncertainties = []
    seq = 0

    def add(**kw):
        nonlocal seq
        seq += 1
        f = finding(seq, **kw)
        findings.append(f)
        return f

    all_text = "\n".join(p["text"] for sec in structure["sections"] for p in sec["paragraphs"])
    sent_by_id = {s["sentence_id"]: s for s in structure["sentences"]}
    sec_by_id = {s["section_id"]: s for s in structure["sections"]}
    section_kinds_present = {sec["kind"] for sec in structure["sections"] if sec["kind"] != "other"}

    methods_text, _ = section_text(structure, {"methods"})
    results_text, _ = section_text(structure, {"results"})
    abstract_text, _ = section_text(structure, {"abstract"})
    conclusion_text, _ = section_text(structure, {"conclusion"})
    intro_text, _ = section_text(structure, {"introduction"})
    refs_text, _ = section_text(structure, {"references"})
    design_scope = methods_text + "\n" + results_text + "\n" + (abstract_text if not methods_text else "")

    # 1) causal overreach: observational design + causal author claim
    obs = OBSERVATIONAL_RE.search(design_scope)
    exp = EXPERIMENTAL_RE.search(design_scope)
    if obs and not exp:
        for c in claims:
            if c["type"] in ("hypothesis", "cited_source_summary") or not c["causal"]:
                continue
            sent = sent_by_id.get(c["sentence_id"])
            if sent is None:
                continue
            sec = sec_by_id.get(sent["section_id"], {})
            sev = "major" if sec.get("kind") in ("abstract", "conclusion", "discussion") else "minor"
            add(
                facet="argument_chain", ftype="evidence_insufficient", severity=sev,
                section_id=sent["section_id"], sent=sent, kind="causal_overreach",
                reason="稿件的方法/数据口径为观察性设计（命中“%s”），未给出随机/干预/实验证据，但该主张使用了因果表述“%s”。相关设计不能支撑因果结论。" % (
                    obs.group(0), _assertive_causal_cues(sent["text"])[0].group(0)),
                suggestion="把该句改为关联性表述（如“与……相关/伴随”），或补充能排除混杂的干预/机制证据并说明设计；若坚持因果结论，需在方法中报告随机化或准实验设计及混杂控制。",
                evidence=[{"material_id": material_id, "quote": design_scope[max(0, obs.start() - 20): obs.end() + 30].strip()}],
                claim_id=c["claim_id"],
            )
    elif obs and exp:
        warnings.append("mixed_design_cues: observational and experimental both detected; causal_overreach check skipped")
        uncertainties.append({"kind": "design_ambiguous", "detail": "方法文本同时出现观察性与实验性设计线索，未做因果越界判定，需人工复核。", "sentence_id": ""})
    elif not obs and not methods_text:
        uncertainties.append({"kind": "design_type_not_reported", "detail": "未解析到方法章节或设计类型线索，无法判断相关/因果匹配性。", "sentence_id": ""})

    # 2) strength overreach / novelty without citation
    for c in claims:
        if not c["strong"] or c["type"] in ("hypothesis", "cited_source_summary"):
            continue
        sent = sent_by_id.get(c["sentence_id"])
        if sent is None:
            continue
        if c["citations"]:
            uncertainties.append({"kind": "citation_support_unverifiable", "detail": "强结论带有引用标记 %s；离线无法核对被引文献是否支持该句，未判为问题。" % c["citations"], "sentence_id": c["sentence_id"], "quote": sent["text"]})
            continue
        sec = sec_by_id.get(sent["section_id"], {})
        sev = "major" if sec.get("kind") in ("abstract", "conclusion") else "minor"
        strong_match = _assertive_strong_match(sent["text"])
        strong_cue = strong_match.group(0) if strong_match else c["cue"]
        add(
            facet="argument_chain", ftype="evidence_insufficient", severity=sev,
            section_id=sent["section_id"], sent=sent, kind="novelty_or_strength_unsupported",
            reason="主张使用绝对/强断言表述“%s”，但同句没有引用标记，方法/结果章节也未见对应的验证性设计描述，属于主张强度超出可直接证据。" % strong_cue,
            suggestion="把“%s”改为与证据强度匹配的限定表述（如“在本研究条件下提示”），或补充支撑材料（对照实验/统计检验/文献引用）并在方法中说明。" % strong_cue,
            evidence=[{"material_id": material_id, "quote": sent["text"]}],
            claim_id=c["claim_id"],
        )

    # 3) intro/abstract promise vs methods/results delivery
    if (intro_text or abstract_text) and (methods_text or results_text):
        delivered = set(content_tokens(methods_text + "\n" + results_text))
        for c in claims:
            if not AIM_RE.search(c["quote"]):
                continue
            sent = sent_by_id.get(c["sentence_id"])
            if sent is None:
                continue
            sec = sec_by_id.get(sent["section_id"], {})
            if sec.get("kind") not in ("introduction", "abstract"):
                continue
            toks = [t for t in content_tokens(c["quote"]) if t not in ("本研究", "本文", "研究", "论文", "工作", "方法", "结果", "分析", "探讨", "考察", "评估")]
            toks = [t for t in toks if len(t) >= 2][:12]
            if not toks:
                continue
            hit = [t for t in toks if t in delivered]
            mech_claimed = re.search(r"(中介|机制|路径|mediat|mechanism|pathway)", c["quote"], re.I)
            mech_delivered = re.search(r"(中介|机制|路径|mediat|mechanism|pathway)", methods_text + "\n" + results_text, re.I)
            mech_missing = bool(mech_claimed and not mech_delivered)
            if not hit or mech_missing:
                reason = "引言/摘要承诺考察的对象词（%s）在方法/结果章节中均未出现；可能未交付，也可能是同义表述，需回原文复核。" % "、".join(toks[:6])
                if mech_missing:
                    reason = "引言/摘要提出“%s”，但方法/结果章节未见对应的机制/中介分析线索；可能未交付，也可能换用其他表述。" % mech_claimed.group(0)
                add(
                    facet="cross_section", ftype="evidence_insufficient", severity="minor",
                    section_id=sent["section_id"], sent=sent, kind="promise_not_delivered",
                    reason=reason,
                    suggestion="在方法/结果中明确交代该承诺对象/机制的分析结果；若已用同义术语报告，请在对应章节统一术语并与摘要/引言呼应，便于评审核对。",
                    needs_review=True,
                    evidence=[{"material_id": material_id, "quote": sent["text"]}],
                    claim_id=c["claim_id"],
                )

    # 4) cross-section numeric inconsistency: sample size and named metrics
    def abstract_scope():
        return abstract_text or (intro_text if not abstract_text else "")

    abs_text = abstract_scope()
    other_text = (results_text + "\n" + conclusion_text).strip()
    if abs_text and other_text:
        def sample_nums(txt):
            out = []
            for m in SAMPLE_RE.finditer(txt):
                v = m.group(1) or m.group(2) or m.group(3)
                if v:
                    out.append((int(v), m.group(0).strip(), m.start(), m.end()))
            for m in SAMPLE_LABEL_RE.finditer(txt):
                if m.group(1):
                    out.append((int(m.group(1)), m.group(0).strip(), m.start(), m.end()))
            return out
        abs_n = sorted({n for n, *_ in sample_nums(abs_text)})
        oth_n = sorted({n for n, *_ in sample_nums(other_text)})
        if abs_n and oth_n and not (set(abs_n) & set(oth_n)):
            # locate sentences containing these numbers for quoting
            a_sent = next((s for s in structure["sentences"] if s["section_id"] in [sec["section_id"] for sec in structure["sections"] if sec["kind"] in ("abstract", "introduction")] and any(str(n) in s["text"] for n in abs_n)), None)
            o_sent = next((s for s in structure["sentences"] if s["section_id"] in [sec["section_id"] for sec in structure["sections"] if sec["kind"] in ("conclusion", "results")] and any(str(n) in s["text"] for n in oth_n)), None)
            sent = a_sent or structure["sentences"][0]
            add(
                facet="cross_section", ftype="fact_error", severity="major",
                section_id=sent["section_id"], sent=sent, kind="sample_size_mismatch",
                reason="摘要/引言中的样本数与结果/结论中的样本数不一致：%s vs %s。" % (abs_n, oth_n),
                suggestion="核对并统一各章节的样本量口径（纳入/排除/失访/分析集），在方法中写明最终分析样本数，并同步修改摘要、结果与结论中的数字。",
                evidence=[{"material_id": material_id, "quote": a_sent["text"] if a_sent else ""}, {"material_id": material_id, "quote": o_sent["text"] if o_sent else ""}],
            )
        for metric in {m.group(1) for m in METRIC_RE.finditer(abs_text)}:
            def metric_val(txt):
                m = re.search(re.escape(metric) + r"[^。.;\n]{0,40}?" + NUM_AFTER_METRIC_RE.pattern, txt, re.I)
                if m:
                    return m.group(1), m.group(0).strip()
                return None, None
            av, aq = metric_val(abs_text)
            ov, oq = metric_val(other_text)
            try:
                metric_diff = (av is not None and ov is not None and float(av) != float(ov))
            except ValueError:
                metric_diff = (av is not None and ov is not None and str(av) != str(ov))
            if metric_diff:
                sent = next((s for s in structure["sentences"] if metric in s["text"] and str(av) in s["text"]), None) or structure["sentences"][0]
                add(
                    facet="cross_section", ftype="fact_error", severity="major",
                    section_id=sent["section_id"], sent=sent, kind="metric_value_mismatch",
                    reason="指标“%s”在摘要/引言中为 %s，在结果/结论中为 %s（“%s” vs “%s”）。" % (metric, av, ov, aq, oq),
                    suggestion="核对两处数值是否为同一指标、同一样本与同一分析集；修正错误一处并在表注写明定义，确保摘要、结果、结论与图表数值一致。",
                    evidence=[{"material_id": material_id, "quote": aq or ""}, {"material_id": material_id, "quote": oq or ""}],
                )

    # 5) cited numbers vs references section
    def extract_bracket_nums(txt):
        nums = set()
        for m in re.finditer(r"\[(\d+(?:\s*[-,，]\s*\d+)*)\]", txt):
            for part in re.split(r"[,，]", m.group(1)):
                part = part.strip()
                if "-" in part:
                    a, b = part.split("-", 1)
                    if a.strip().isdigit() and b.strip().isdigit() and int(a) <= int(b) <= 999:
                        nums.update(range(int(a), int(b) + 1))
                elif part.isdigit() and int(part) <= 999:
                    nums.add(int(part))
        return nums

    ref_sec_ids = {sec["section_id"] for sec in structure["sections"] if sec["kind"] == "references"}
    body_text = "\n".join(
        p["text"] for sec in structure["sections"] if sec["kind"] != "references" for p in sec["paragraphs"]
    )
    cited_nums = extract_bracket_nums(body_text)
    if cited_nums:
        if refs_text:
            ref_nums = set()
            for line in refs_text.splitlines():
                m = REF_NUM_RE.search(line)
                if m:
                    ref_nums.add(int(m.group(1) or m.group(2)))
            if ref_nums:
                missing = sorted(n for n in cited_nums if n not in ref_nums)
                if missing:
                    missing_set = set(missing)
                    sent = next(
                        (s for s in structure["sentences"]
                         if s["section_id"] not in ref_sec_ids and (extract_bracket_nums(s["text"]) & missing_set)),
                        structure["sentences"][0],
                    )
                    add(
                        facet="citation_support", ftype="fact_error", severity="minor",
                        section_id=sent["section_id"], sent=sent, kind="citation_reference_missing",
                        reason="正文引用了 [%s]，但参考文献列表中未找到对应编号条目。" % "], [".join(str(n) for n in missing),
                        suggestion="补上缺失的参考文献条目，或删除/改为实际存在的引用编号，并逐条核对正文引用与文献表双向对应。",
                        evidence=[{"material_id": material_id, "quote": sent["text"]}],
                    )
            else:
                uncertainties.append({"kind": "references_not_numbered", "detail": "参考文献章节存在但未按数字编号，无法自动核对 [n] 引用对应关系。", "sentence_id": ""})
        else:
            add(
                facet="citation_support", ftype="norm_issue", severity="minor",
                section_id=structure["sentences"][0]["section_id"] if structure["sentences"] else "",
                sent=structure["sentences"][0] if structure["sentences"] else None,
                kind="references_section_missing",
                reason="正文含数字引用标记 [n]，但未解析到“参考文献/References”章节，无法核对引用条目。",
                suggestion="补充参考文献章节，按正文引用顺序编号并逐条核对；若引用采用作者-年份制，请在全文统一格式。",
                needs_review=True,
                evidence=[{"material_id": material_id, "quote": ""}],
            )

    # 6) reproducibility / statistics reporting (structural only)
    if methods_text:
        if not REPRO_STAT_RE.search(methods_text + "\n" + results_text):
            msent = next((s for s in structure["sentences"] if s["section_id"] in [sec["section_id"] for sec in structure["sections"] if sec["kind"] == "methods"]), None)
            add(
                facet="statistics_report", ftype="norm_issue", severity="minor",
                section_id=msent["section_id"] if msent else "",
                sent=msent, kind="reproducibility_info_missing",
                reason="方法/结果中未见样本量（n=）、统计检验或效应量/置信区间等报告线索，读者无法判断分析的样本基础与统计口径。",
                suggestion="在方法中补充样本量及其确定依据、统计检验名称与显著性阈值、效应量与置信区间；在结果中逐项报告对应数值。",
                needs_review=True,
                evidence=[{"material_id": material_id, "quote": msent["text"] if msent else ""}],
            )

    # 7) missing core sections (only when headings exist and are parseable)
    if structure["section_count"] > 1:
        required = {"abstract": "摘要", "methods": "方法", "results": "结果"}
        missing = [label for kind, label in required.items() if kind not in section_kinds_present]
        if missing:
            first = structure["sentences"][0] if structure["sentences"] else None
            add(
                facet="academic_norm", ftype="norm_issue", severity="minor",
                section_id=first["section_id"] if first else "", sent=first,
                kind="standard_section_missing",
                reason="按标题未能识别到以下规范章节：%s（可能是缺失，也可能是标题写法特殊未被识别）。" % "、".join(missing),
                suggestion="补齐缺失章节，或使用规范的章节标题（摘要/方法/结果/讨论/结论/参考文献），便于评审与自动核查定位。",
                needs_review=True,
                evidence=[{"material_id": material_id, "quote": first["text"] if first else ""}],
            )

    # 8) controls / hypotheses exclusion records (avoid false positives)
    excluded = [c["claim_id"] for c in claims if c["type"] in ("hypothesis", "cited_source_summary")]
    if excluded:
        warnings.append("excluded_from_contradiction_checks: %s" % ",".join(excluded[:40]))

    # uncertainties for partial checks
    uncertainties.append({
        "kind": "scope_limits",
        "detail": "离线工具不联网：不核对被引文献内容、不复算统计量、不做查重/文字润色/投稿建议；事实核验仅限材料内部可核对的数值与章节一致性。",
        "sentence_id": "",
    })
    if case_id:
        pass
    return findings, uncertainties


def build_result(loaded, structure, claims, findings, uncertainties, warnings, extra_notes):
    case = loaded["case"]
    case_id = loaded["case_id"]
    contract = loaded["output_contract"]
    primary = loaded["primary"]

    all_sec_kinds = {sec["kind"] for sec in structure["sections"]} if structure else set()
    readability = not loaded["errors"]
    unreadable = [m["path"] for m in loaded["materials"] if not m["text"].strip() and m["kind"] not in ("missing",)]
    missing = [m["path"] for m in loaded["materials"] if m["kind"] == "missing"]

    unbound = []
    if not readability:
        status = "input_error" if loaded["case"] is None or any(e.startswith("case_") for e in loaded["errors"]) else "insufficient_evidence"
    elif not primary or not primary["text"].strip():
        status = "insufficient_evidence"
    elif any(e.startswith("no_readable_text") for e in loaded["errors"]):
        status = "insufficient_evidence"
    else:
        status = "answered"
        if unreadable or missing:
            status = "partial"
        if any(w.startswith("output_contract_not_found") or w.startswith("output_contract_given_as_text")
               or w.startswith("output_contract_string_not_json") for w in warnings):
            status = "partial"
    if status == "partial" and not primary:
        status = "insufficient_evidence"

    review_status = {
        "passed": [],
        "issues": ["F%d" % (i + 1) for i in range(len(findings))],
        "needs_review": [f["finding_id"] for f in findings if f["needs_review"]],
        "not_checked": [],
    }
    coverage = []
    for key, label, note in CHECKLIST:
        cov = "checked"
        if key == "citation_support":
            cov = "partially_checked"
        elif key == "fact_verification":
            cov = "partially_checked"
        if key in ("method_design", "statistics_report", "argument_chain") and not structure["sentence_count"]:
            cov = "not_checked"
        if cov == "not_checked":
            review_status["not_checked"].append(key)
        coverage.append({"check": key, "label": label, "status": cov, "method": note})
    # mark facts checked as partial when no findings? keep as is with note
    limits = [
        "离线审查只能核对材料内部的一致性与可直接引用的原文证据；不联网核对被引文献、不复算统计、不做查重与语言润色。",
        "PDF 无文本层（扫描版）或未安装 PDF 解析库时无法读取，会以 insufficient_evidence 标明，不补造内容。",
    ]
    summary = "对 %s 完成结构化审查：%d 条主张、%d 条问题（major %d / minor %d / suggestion %d），状态 %s。" % (
        primary["path"] if primary else "(no readable material)",
        len(claims), len(findings),
        sum(1 for f in findings if f["severity"] == "major"),
        sum(1 for f in findings if f["severity"] == "minor"),
        sum(1 for f in findings if f["severity"] == "suggestion"),
        status,
    )

    base = {
        "case_id": case_id,
        "status": status,
        "result": {
            "summary": summary,
            "findings": findings,
            "claims": claims,
            "review_status": review_status,
            "coverage": coverage,
            "limits": limits,
        },
        "claims": claims,
        "findings": findings,
        "coverage": coverage,
        "sources": [{
            "material_id": m["material_id"], "path": m["path"], "kind": m["kind"],
            "char_length": len(m["text"]), "parse_method": m["parse_method"], "notes": m["notes"],
        } for m in loaded["materials"]] + ([{"material_id": "task", "path": "task.md", "kind": "task", "char_length": len(loaded["task_text"]), "parse_method": "text", "notes": []}] if loaded["task_text"] else []),
        "uncertainties": uncertainties,
        "change_records": extra_notes,
        "review_status": review_status,
        "limits": limits,
        "summary": summary,
        "output_contract_fields": contract,
        "output_contract_unbound": unbound,
    }

    # bind contract fields
    result = {}
    for field in contract:
        if field in base:
            result[field] = base[field]
        elif field in KNOWN_FIELD_MAP and KNOWN_FIELD_MAP[field] in base:
            result[field] = base[KNOWN_FIELD_MAP[field]]
        else:
            result[field] = None
            unbound.append(field)
    if unbound:
        uncertainties.append({"kind": "output_contract_field_unbound", "detail": "以下 output_contract 字段无法从离线审查结果直接绑定，已置 null：%s" % "、".join(sorted(set(unbound))), "sentence_id": ""})
        if status == "answered":
            status = "partial"
        result["status"] = status
        if "output_contract_unbound" in result:
            result["output_contract_unbound"] = sorted(set(unbound))
    # ensure base keys always present (contract may be empty or partial)
    for k, v in base.items():
        if k not in result:
            result[k] = v
    result["case_id"] = case_id
    result["status"] = status
    result["output_contract_unbound"] = sorted(set(unbound))
    return result


def cmd_inspect(args):
    loaded = load_case(Path(args.input), Path(args.input_dir) if args.input_dir else None)
    primary = loaded["primary"]
    report = {
        "tool_version": TOOL_VERSION,
        "generated_at": now_utc(),
        "case_id": loaded["case_id"],
        "input_dir": loaded.get("input_dir", ""),
        "case_fields": sorted(loaded["case"].keys()) if isinstance(loaded["case"], dict) else [],
        "output_contract_fields": loaded["output_contract"],
        "task_text_chars": len(loaded["task_text"]),
        "materials": [{
            "material_id": m["material_id"], "path": m["path"], "kind": m["kind"],
            "char_length": len(m["text"]), "parse_method": m["parse_method"], "notes": m["notes"],
            "preview": (m["text"][:120].replace("\n", " ") if m["text"] else ""),
        } for m in loaded["materials"]],
        "primary": primary["path"] if primary else None,
        "primary_chars": len(primary["text"]) if primary else 0,
        "warnings": loaded["warnings"],
        "errors": loaded["errors"],
        "status_hint": ("input_error" if loaded["case"] is None else ("insufficient_evidence" if primary is None else "ready")),
    }
    if args.out:
        write_json(Path(args.out), report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if loaded["case"] is not None else 1


def cmd_review(args):
    input_path = Path(args.input)
    loaded = load_case(input_path, Path(args.input_dir) if args.input_dir else None)
    out_dir = Path(args.outdir) if args.outdir else Path("output")
    out_dir.mkdir(parents=True, exist_ok=True)
    notes = []
    case = loaded["case"]
    result_path = out_dir / "result.json"

    if loaded["errors"] and loaded["case"] is None:
        # cannot build normal result; still emit honest input_error record
        err = {
            "case_id": loaded["case_id"],
            "status": "input_error",
            "result": {"summary": "输入无法解析或不是对象，未进行审查。", "findings": [], "claims": [],
                       "review_status": {"passed": [], "issues": [], "needs_review": [], "not_checked": []},
                       "coverage": [], "limits": ["输入无效，未生成审查结论。"]},
            "claims": [], "findings": [], "coverage": [],
            "sources": [], "uncertainties": [{"kind": "input_invalid", "detail": "; ".join(loaded["errors"]), "sentence_id": ""}],
            "change_records": [{"step": "load_case", "action": "rejected", "detail": "; ".join(loaded["errors"])}],
            "review_status": {"passed": [], "issues": [], "needs_review": [], "not_checked": []},
            "limits": ["输入无效，未生成审查结论。"],
            "summary": "输入无法解析或不是对象，未进行审查。",
            "output_contract_fields": loaded["output_contract"],
            "output_contract_unbound": [],
            "errors": loaded["errors"],
        }
        write_json(result_path, err)
        write_json(out_dir / "audit_report.json", {"status": "input_error", "errors": loaded["errors"], "warnings": loaded["warnings"]})
        print(json.dumps({"status": "input_error", "result": str(result_path), "errors": loaded["errors"]}, ensure_ascii=False))
        return 2 if args.strict else 0

    primary = loaded["primary"]
    text = primary["text"] if primary else ""
    structure = build_structure(text) if text else {
        "char_length": 0, "section_count": 0, "sentence_count": 0, "sections": [], "sentences": []}
    claims = extract_claims(structure) if structure["sentences"] else []
    findings, uncertainties = run_audit(structure, claims, loaded["case_id"], loaded["task_text"],
                                        primary["material_id"] if primary else "", loaded["warnings"])
    notes.append({"step": "load_case", "action": "loaded", "detail": "materials=%d primary=%s" % (len(loaded["materials"]), primary["path"] if primary else None), "time": now_utc()})
    notes.append({"step": "structure", "action": "parsed", "detail": "sections=%d sentences=%d chars=%d" % (structure["section_count"], structure["sentence_count"], structure["char_length"]), "time": now_utc()})
    notes.append({"step": "claims", "action": "extracted", "detail": "claims=%d" % len(claims), "time": now_utc()})
    notes.append({"step": "audit", "action": "rules_applied", "detail": "findings=%d warnings=%d" % (len(findings), len(loaded["warnings"])), "time": now_utc()})
    if not text:
        uncertainties.append({"kind": "material_unreadable", "detail": "未找到可读的论文正文（无文本层/缺失/不支持的格式）；未生成任何问题条目。", "sentence_id": ""})
    if loaded["warnings"]:
        for w in loaded["warnings"]:
            uncertainties.append({"kind": "input_warning", "detail": w, "sentence_id": ""})
    result = build_result(loaded, structure, claims, findings, uncertainties, loaded["warnings"], notes)
    notes.append({"step": "result", "action": "assembled", "detail": "status=%s contract_fields=%d unbound=%d" % (result["status"], len(loaded["output_contract"]), len(result["output_contract_unbound"])), "time": now_utc()})
    result["change_records"] = notes
    write_json(result_path, result)
    write_json(out_dir / "paper_structure.json", structure)
    write_json(out_dir / "claims.json", claims)
    write_json(out_dir / "audit_report.json", {
        "status": result["status"], "summary": result["summary"], "findings": findings,
        "uncertainties": uncertainties, "warnings": loaded["warnings"],
        "contract_fields": loaded["output_contract"], "unbound_fields": result["output_contract_unbound"],
    })
    print(json.dumps({
        "status": result["status"], "result": str(result_path),
        "findings": len(findings), "claims": len(claims),
        "contract_fields": len(loaded["output_contract"]),
        "unbound_fields": result["output_contract_unbound"],
        "warnings": loaded["warnings"],
    }, ensure_ascii=False))
    return 0


def cmd_validate(args):
    import subprocess

    script = Path(__file__).resolve().parent / "validate_output.py"
    cmd = [sys.executable, "-B", "-X", "utf8", str(script), "--input", str(Path(args.input)),
           "--result", str(Path(args.result))]
    if args.input_dir:
        cmd += ["--input-dir", args.input_dir]
    if args.report:
        cmd += ["--report", args.report]
    return subprocess.call(cmd)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="论文逻辑与论证审查离线工具")
    ap.add_argument("--version", action="version", version=TOOL_VERSION)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("inspect", help="查看案例结构与材料可读性")
    p.add_argument("--input", required=True, help="case.json 路径")
    p.add_argument("--input-dir", default=None, help="材料所在目录（默认为 case.json 所在目录）")
    p.add_argument("--out", default=None, help="把 inspect 报告写到该 JSON 路径")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("review", help="解析、抽取主张、审查并生成 result.json")
    p.add_argument("--input", required=True, help="case.json 路径")
    p.add_argument("--input-dir", default=None)
    p.add_argument("--outdir", default=None, help="输出目录（默认 ./output）")
    p.add_argument("--strict", action="store_true", help="输入无效时返回非零退出码")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("validate", help="校验 result.json（调用 validate_output.py）")
    p.add_argument("--input", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--input-dir", default=None)
    p.add_argument("--report", default=None)
    p.set_defaults(func=cmd_validate)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
