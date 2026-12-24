"""Step 1: Inspect Harbor /input/case.json, task.md, output_contract, and actual input files."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from common import (
    append_trace,
    dump_json,
    extract_document_text,
    load_json,
    load_rules,
    sha256_file,
)


def parse_output_contract(case_data: dict[str, Any]) -> dict[str, Any]:
    """Dynamically extract required result.json fields and required output files."""
    oc = case_data.get("output_contract")
    required_fields: list[str] = []
    required_files: list[str] = []
    raw_contract: Any = oc

    def _add_field(name: str) -> None:
        s = str(name).strip()
        if s and s not in required_fields:
            required_fields.append(s)

    def _add_file(name: str) -> None:
        s = str(name).strip()
        if s and s not in required_files:
            required_files.append(s)

    if isinstance(oc, dict):
        for key in ("required_fields", "fields", "result_json_fields", "keys"):
            val = oc.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        _add_field(item)
                    elif isinstance(item, dict) and item.get("name"):
                        _add_field(item["name"])
            elif isinstance(val, dict):
                for k in val:
                    _add_field(k)

        for key in ("required_files", "files", "deliverables", "artifacts"):
            val = oc.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        _add_file(item)
                    elif isinstance(item, dict) and (item.get("path") or item.get("name")):
                        _add_file(item.get("path") or item.get("name"))
            elif isinstance(val, dict):
                for k in val:
                    _add_file(k)

        schema_obj = oc.get("schema")
        if isinstance(schema_obj, dict):
            req = schema_obj.get("required")
            if isinstance(req, list):
                for item in req:
                    _add_field(str(item))
            props = schema_obj.get("properties")
            if isinstance(props, dict) and not req:
                for k in props:
                    _add_field(k)

        reserved = {
            "required_fields",
            "fields",
            "result_json_fields",
            "keys",
            "required_files",
            "files",
            "deliverables",
            "artifacts",
            "schema",
            "description",
            "format",
            "notes",
        }
        for k, v in oc.items():
            if k not in reserved:
                if k.endswith((".md", ".tex", ".json", ".csv", ".txt", ".bib")):
                    _add_file(k)
                elif isinstance(v, (str, dict, list, bool)) or v is None:
                    _add_field(k)

    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                if item.endswith((".md", ".tex", ".json", ".csv", ".txt", ".bib")):
                    _add_file(item)
                else:
                    _add_field(item)

    if "case_id" not in required_fields:
        required_fields.insert(0, "case_id")

    return {
        "required_fields": required_fields,
        "required_files": required_files,
        "raw_contract": raw_contract,
    }


def detect_task_preferences(case_data: dict[str, Any], task_text: str) -> dict[str, Any]:
    """Detect language, citation style, task mode, and venue/audience constraints."""
    combined = "\n".join(
        [
            str(case_data.get("task_type") or ""),
            str(case_data.get("language") or ""),
            str(case_data.get("target_language") or ""),
            str(case_data.get("citation_style") or ""),
            str(case_data.get("venue") or ""),
            str(case_data.get("audience") or ""),
            str(case_data.get("prompt") or ""),
            str(case_data.get("instructions") or ""),
            task_text,
        ]
    )
    low = combined.lower()

    # Language detection
    explicit_lang = str(case_data.get("target_language") or case_data.get("language") or "").lower().strip()
    if explicit_lang in ("zh", "zh-cn", "chinese", "中文"):
        target_language = "zh"
    elif explicit_lang in ("en", "en-us", "english", "英文"):
        target_language = "en"
    elif explicit_lang in ("bilingual", "zh-en", "双语"):
        target_language = "bilingual"
    else:
        has_zh_req = bool(re.search(r"(用中文|中文撰写|中文写作|汉语|chinese\s+version)", low))
        has_en_req = bool(re.search(r"(write\s+in\s+english|english\s+manuscript|用英文|英文撰写)", low))
        if has_zh_req and has_en_req or ("bilingual" in low or "双语" in combined):
            target_language = "bilingual"
        elif has_en_req:
            target_language = "en"
        elif has_zh_req:
            target_language = "zh"
        else:
            zh_chars = len(re.findall(r"[\u4e00-\u9fff]", combined))
            en_words = len(re.findall(r"[A-Za-z]{2,}", combined))
            target_language = "zh" if zh_chars > max(20, en_words // 2) else "en"

    # Citation style detection
    explicit_style = str(case_data.get("citation_style") or "").lower().strip()
    rules = load_rules()
    known_styles = set(rules.get("supported_citation_styles", {}).keys())
    style_aliases = {
        "ieee": "ieee",
        "numeric": "ieee",
        "numbered": "ieee",
        "author-year": "author_year",
        "author_year": "author_year",
        "apa": "author_year",
        "harvard": "author_year",
        "nature": "nature",
        "science": "nature",
        "latex": "latex",
        "bibtex": "latex",
        "gb/t 7714": "gb7714",
        "gb7714": "gb7714",
        "gbt7714": "gb7714",
    }
    citation_style = style_aliases.get(explicit_style, "")
    style_known = bool(citation_style)
    if not citation_style:
        if any(k in low for k in ("gb/t 7714", "gb7714", "gbt7714")):
            citation_style, style_known = "gb7714", True
        elif any(k in low for k in ("\\cite", "latex", "bibtex")):
            citation_style, style_known = "latex", True
        elif any(k in low for k in ("author-year", "author_year", "apa", "harvard", "著者-出版年")):
            citation_style, style_known = "author_year", True
        elif "nature" in low:
            citation_style, style_known = "nature", True
        elif "ieee" in low:
            citation_style, style_known = "ieee", True
        elif explicit_style and explicit_style not in known_styles:
            citation_style, style_known = "unknown", False
        elif any(k in low for k in ("unknown style", "未指定格式", "目标期刊格式未知")):
            citation_style, style_known = "unknown", False
        else:
            citation_style, style_known = "ieee", True

    # Task mode detection
    if any(k in low for k in ("revise", "rewrite", "修改", "润色", "改稿")):
        task_mode = "revise_draft"
    elif any(k in low for k in ("audit citation", "verify citation", "补引用", "核对引用", "引用核查")):
        task_mode = "audit_citations"
    elif any(k in low for k in ("align contribution", "核对贡献")):
        task_mode = "align_contributions"
    elif ("related work" in low or "相关工作" in combined) and not ("introduction" in low or "引言" in combined):
        task_mode = "write_related_work"
    elif ("introduction" in low or "引言" in combined) and not ("related work" in low or "相关工作" in combined):
        task_mode = "write_intro"
    else:
        task_mode = "write_intro_and_related_work"

    output_format = "latex" if (citation_style == "latex" or "tex" in str(case_data.get("output_format") or "").lower()) else "markdown"

    return {
        "task_mode": task_mode,
        "target_language": target_language,
        "citation_style": citation_style,
        "citation_style_known": style_known,
        "output_format": output_format,
        "venue": str(case_data.get("venue") or case_data.get("target_journal") or "").strip(),
        "audience": str(case_data.get("audience") or "").strip(),
        "discipline": str(case_data.get("discipline") or case_data.get("domain") or "").strip(),
    }


def classify_input_file(path: Path) -> str:
    """Classify an input file by extension and name without trusting external domain labels."""
    ext = path.suffix.lower()
    name = path.name.lower()
    if ext == ".bib":
        return "bibtex"
    if ext == ".ris":
        return "ris"
    if ext == ".pdf":
        return "paper_pdf"
    if ext == ".docx":
        return "paper_docx"
    if ext == ".csv":
        return "csv_table"
    if ext == ".json":
        if any(k in name for k in ("ref", "bib", "lit", "paper", "corpus")):
            return "json_bib"
        return "json_material"
    if ext in (".md", ".txt", ".tex"):
        if any(k in name for k in ("ref", "bib", "lit", "citation")):
            return "text_bib"
        if any(k in name for k in ("draft", "old_", "existing")):
            return "existing_draft"
        return "manuscript_notes"
    return "other"


def inspect_case_dir(input_dir: Path, work_dir: Path) -> dict[str, Any]:
    """Inspect /input directory and write /app/work/case_inspection.json."""
    work_dir.mkdir(parents=True, exist_ok=True)
    trace_path = work_dir / "trace.jsonl"
    errors: list[str] = []
    warnings: list[str] = []

    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"

    case_data: dict[str, Any] = {}
    if case_path.exists():
        try:
            loaded = load_json(case_path)
            if isinstance(loaded, dict):
                case_data = loaded
            else:
                errors.append("[SOURCE_TRUNCATED] case.json root is not a JSON object")
        except Exception as exc:
            errors.append(f"[SOURCE_TRUNCATED] Failed to parse case.json: {exc}")
    else:
        warnings.append("[INSUFFICIENT_CONTEXT] Missing case.json; operating in fallback mode")

    task_text = ""
    if task_path.exists():
        txt, corr, msg = extract_document_text(task_path)
        task_text = txt
        if corr and msg:
            warnings.append(msg)
    else:
        warnings.append("[INSUFFICIENT_CONTEXT] Missing task.md in input directory")

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name or "unknown_case")
    contract = parse_output_contract(case_data)
    prefs = detect_task_preferences(case_data, task_text)

    if not prefs["citation_style_known"]:
        warnings.append("[UNKNOWN_CITATION_STYLE] Target citation style unknown or unspecified; defaulting to ieee numeric")

    files_inventory: list[dict[str, Any]] = []
    if input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(input_dir)).replace("\\", "/")
            if rel in ("case.json", "task.md"):
                continue
            role = classify_input_file(p)
            size = p.stat().st_size
            file_hash = sha256_file(p)
            txt, corr, msg = extract_document_text(p)
            if msg:
                warnings.append(msg)
            if size == 0:
                warnings.append(f"[INSUFFICIENT_CONTEXT] Empty input file: {rel}")
            files_inventory.append(
                {
                    "relative_path": rel,
                    "absolute_path": str(p),
                    "role": role,
                    "size_bytes": size,
                    "sha256": file_hash,
                    "readable": not corr,
                    "char_count": len(txt),
                    "preview": txt[:300].replace("\n", " ").strip(),
                }
            )
    else:
        errors.append(f"[UNREADABLE_SOURCE] Input directory does not exist: {input_dir}")

    # Check inline references/notes embedded directly inside case.json
    embedded_refs = case_data.get("references") or case_data.get("literature") or case_data.get("papers") or []
    embedded_notes = case_data.get("manuscript_notes") or case_data.get("materials") or case_data.get("draft") or ""

    inspection = {
        "case_id": case_id,
        "input_dir": str(input_dir),
        "has_case_json": case_path.exists(),
        "has_task_md": task_path.exists(),
        "task_md_excerpt": task_text[:1200],
        "output_contract": contract,
        "preferences": prefs,
        "embedded_references_count": len(embedded_refs) if isinstance(embedded_refs, list) else 0,
        "has_embedded_notes": bool(embedded_notes),
        "files": files_inventory,
        "errors": errors,
        "warnings": warnings,
        "status": "failed" if errors and not files_inventory and not embedded_refs and not embedded_notes else "ok",
    }

    out_path = work_dir / "case_inspection.json"
    dump_json(out_path, inspection)
    append_trace(
        trace_path,
        "inspect",
        "inspect_case_dir",
        {"input_dir": str(input_dir)},
        inspection["status"],
        f"Inspected case={case_id}, files={len(files_inventory)}, warnings={len(warnings)}, errors={len(errors)}",
        artifacts=[str(out_path)],
    )
    return inspection


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Harbor input case and dynamic output contract.")
    parser.add_argument("--input-dir", required=True, help="Path to /input directory")
    parser.add_argument("--work-dir", required=True, help="Path to /app/work directory")
    args = parser.parse_args()

    inspection = inspect_case_dir(Path(args.input_dir), Path(args.work_dir))
    print(json.dumps({"case_id": inspection["case_id"], "status": inspection["status"], "files": len(inspection["files"])}, ensure_ascii=False))
    return 0 if inspection["status"] != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
