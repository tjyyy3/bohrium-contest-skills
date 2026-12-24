#!/usr/bin/env python3
"""Source diff and scientific fact-preservation auditor for LaTeX edits.

Compares original vs edited LaTeX/BibTeX directories (or single files) to:
1. Produce structured change_records and compact unified diff summaries.
2. Audit preservation of scientific numbers, labels, citations, sections,
   equations, tables, and figures so formatting fixes never silently corrupt data.
"""

from __future__ import annotations

import argparse
import collections
import difflib
import json
import re
from pathlib import Path
from typing import Any


TEXT_EXTS = {".tex", ".bib", ".cls", ".sty", ".bst", ".def", ".cfg", ".txt", ".md"}
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_\\])[-+]?(?:\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?)(?![A-Za-z0-9_])")
LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
CITE_RE = re.compile(r"\\(?:no|auto|paren|text|foot|super|full)?cite[tp]?\*?(?:\[[^\]]*\]){0,2}\{([^}]+)\}")
SECTION_RE = re.compile(r"\\(?:part|chapter|section|subsection|subsubsection)\*?\{([^}]+)\}")
COMMENT_RE = re.compile(r"(?<!\\)%.*")


def _strip_comments(text: str) -> str:
    return "\n".join(COMMENT_RE.sub("", ln) for ln in text.splitlines())


def _extract_document_body(text: str) -> str:
    m = re.search(r"\\begin\{document\}(.*)", text, re.DOTALL)
    return m.group(1) if m else text


def _extract_semantic_inventory(files_map: dict[str, str]) -> dict[str, Any]:
    numbers: collections.Counter[str] = collections.Counter()
    labels: set[str] = set()
    cites: set[str] = set()
    sections: list[str] = []
    env_counts: collections.Counter[str] = collections.Counter()

    for rel, raw in sorted(files_map.items()):
        if not rel.endswith(".tex"):
            continue
        cleaned = _strip_comments(raw)
        body = _extract_document_body(cleaned)
        # Mask label/ref/cite/input/includegraphics args before counting prose/table numbers
        masked = re.sub(
            r"\\(?:label|ref|eqref|autoref|cref|Cref|cite[a-z]*|input|include|includegraphics|vspace|hspace|setlength)\*?(?:\[[^\]]*\])*\{[^}]*\}",
            " ",
            body,
        )
        for num in NUMBER_RE.findall(masked):
            numbers[num] += 1
        for m in LABEL_RE.finditer(cleaned):
            labels.add(m.group(1).strip())
        for m in CITE_RE.finditer(cleaned):
            for k in m.group(1).split(","):
                k = k.strip()
                if k and k != "*":
                    cites.add(k)
        for m in SECTION_RE.finditer(cleaned):
            sections.append(m.group(1).strip())
        for m in re.finditer(r"\\begin\{(equation|equation\*|align|align\*|table|table\*|longtable|figure|figure\*)\}", cleaned):
            env_counts[m.group(1)] += 1

    return {
        "numbers": numbers,
        "labels": labels,
        "cites": cites,
        "sections": sections,
        "env_counts": dict(env_counts),
    }


def _load_tree(path: Path) -> dict[str, str]:
    path = path.resolve()
    if path.is_file():
        return {path.name: path.read_text(encoding="utf-8", errors="replace")}
    out: dict[str, str] = {}
    for p in sorted(path.rglob("*")):
        if not p.is_file():
            continue
        if any(part in ("__pycache__", ".git", ".venv") for part in p.parts):
            continue
        if p.suffix.lower() not in TEXT_EXTS:
            continue
        rel = str(p.relative_to(path)).replace("\\", "/")
        out[rel] = p.read_text(encoding="utf-8", errors="replace")
    return out


def compare_sources(orig_path: Path, edited_path: Path, max_diff_lines: int = 80) -> dict[str, Any]:
    orig_files = _load_tree(orig_path)
    edited_files = _load_tree(edited_path)

    all_keys = sorted(set(orig_files.keys()) | set(edited_files.keys()))
    change_records: list[dict[str, Any]] = []
    total_added = 0
    total_removed = 0

    for rel in all_keys:
        if rel not in orig_files:
            lines = edited_files[rel].splitlines()
            total_added += len(lines)
            change_records.append(
                {
                    "file": rel,
                    "change_type": "added",
                    "lines_added": len(lines),
                    "lines_removed": 0,
                    "diff_preview": [f"+{ln}" for ln in lines[:20]],
                }
            )
            continue
        if rel not in edited_files:
            lines = orig_files[rel].splitlines()
            total_removed += len(lines)
            change_records.append(
                {
                    "file": rel,
                    "change_type": "removed",
                    "lines_added": 0,
                    "lines_removed": len(lines),
                    "diff_preview": [f"-{ln}" for ln in lines[:20]],
                }
            )
            continue

        a_lines = orig_files[rel].splitlines()
        b_lines = edited_files[rel].splitlines()
        if a_lines == b_lines:
            continue

        diff_lines = list(
            difflib.unified_diff(
                a_lines,
                b_lines,
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                lineterm="",
                n=2,
            )
        )
        added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
        removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
        total_added += added
        total_removed += removed
        change_records.append(
            {
                "file": rel,
                "change_type": "modified",
                "lines_added": added,
                "lines_removed": removed,
                "diff_preview": diff_lines[:max_diff_lines],
            }
        )

    orig_sem = _extract_semantic_inventory(orig_files)
    edit_sem = _extract_semantic_inventory(edited_files)

    # Numeric delta check
    removed_nums = orig_sem["numbers"] - edit_sem["numbers"]
    added_nums = edit_sem["numbers"] - orig_sem["numbers"]

    labels_added = sorted(edit_sem["labels"] - orig_sem["labels"])
    labels_removed = sorted(orig_sem["labels"] - edit_sem["labels"])
    cites_added = sorted(edit_sem["cites"] - orig_sem["cites"])
    cites_removed = sorted(orig_sem["cites"] - edit_sem["cites"])

    warnings: list[str] = []
    if removed_nums or added_nums:
        warnings.append(
            f"Numeric token inventory changed (removed={dict(removed_nums)}, added={dict(added_nums)}). "
            "Verify every changed number traces directly to source materials or intentional formatting (e.g. escaping %)."
        )
    if labels_removed:
        warnings.append(f"Labels removed: {labels_removed}. Confirm no dangling \\ref remains.")
    if cites_removed:
        warnings.append(f"Citations removed: {cites_removed}. Confirm removal matches task instructions.")

    return {
        "schema_version": "1.0",
        "original_root": str(orig_path.resolve()),
        "edited_root": str(edited_path.resolve()),
        "summary": {
            "files_changed": len(change_records),
            "total_lines_added": total_added,
            "total_lines_removed": total_removed,
        },
        "change_records": change_records,
        "fact_preservation_audit": {
            "numeric_tokens_unchanged": not (removed_nums or added_nums),
            "numeric_tokens_removed": dict(removed_nums),
            "numeric_tokens_added": dict(added_nums),
            "labels_added": labels_added,
            "labels_removed": labels_removed,
            "citations_added": cites_added,
            "citations_removed": cites_removed,
            "sections_before": orig_sem["sections"],
            "sections_after": edit_sem["sections"],
            "env_counts_before": orig_sem["env_counts"],
            "env_counts_after": edit_sem["env_counts"],
            "audit_warnings": warnings,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diff LaTeX sources and audit scientific fact preservation.")
    parser.add_argument("--orig", type=Path, required=True, help="Original file or directory.")
    parser.add_argument("--edited", type=Path, required=True, help="Edited file or directory.")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON path.")
    args = parser.parse_args(argv)

    report = compare_sources(args.orig, args.edited)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
