#!/usr/bin/env python3
"""Deterministic TeX (.log) and BibTeX/Biber (.blg) diagnostic parser.

Extracts exact file:line errors, separates root-cause errors from downstream
cascades, captures layout/overflow/reference/citation/font warnings, and maps
each finding to actionable repair recipes.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


FILE_LINE_ERR_RE = re.compile(r"^([^\s:][^:]*\.(?:tex|sty|cls|bbl|aux|def|cfg)):(\d+):\s*(.+)$")
BANG_ERR_RE = re.compile(r"^!\s*(.+)$")
LINE_CTX_RE = re.compile(r"^l\.(\d+)\s*(.*)$")

MISSING_FILE_RE = re.compile(r"File `([^']+)' not found")
OPTION_CLASH_RE = re.compile(r"Option clash for package ([^.\s]+)")
ENV_MISMATCH_RE = re.compile(
    r"\\begin\{([^}]+)\} on input line (\d+) ended by \\end\{([^}]+)\}"
)
ENV_UNDEF_RE = re.compile(r"Environment ([^\s]+) undefined")
OVERFULL_HBOX_RE = re.compile(
    r"Overfull \\hbox \(([0-9.]+)pt too wide\)(?: in paragraph at lines (\d+)--(\d+)|.*?line (\d+))?"
)
OVERFULL_VBOX_RE = re.compile(r"Overfull \\vbox \(([0-9.]+)pt too high\)")
UNDERFULL_BOX_RE = re.compile(
    r"Underfull \\(hbox|vbox) \(badness (\d+)\)(?: in paragraph at lines (\d+)--(\d+))?"
)
UNDEF_REF_RE = re.compile(r"Reference `([^']+)' on page (\S+) undefined on input line (\d+)")
UNDEF_CITE_RE = re.compile(r"Citation `([^']+)' on page (\S+) undefined on input line (\d+)")
MULTI_LABEL_RE = re.compile(r"Label `([^']+)' multiply defined")
MISSING_CHAR_RE = re.compile(r"Missing character: There is no (.+?) in font ([^!]+)")
FLOAT_TOO_LARGE_RE = re.compile(r"Float too large for page by ([0-9.]+)pt on input line (\d+)")
FONT_SHAPE_RE = re.compile(r"Font shape `([^']+)' undefined")
PACKAGE_WARN_RE = re.compile(r"^(?:Package|Class|LaTeX)\s+([^\s]+)?\s*Warning:\s*(.+)$")

RERUN_PATTERNS = [
    (re.compile(r"Label\(s\) may have changed\. Rerun to get cross-references right"), "labels_changed"),
    (re.compile(r"Rerun to get outlines right"), "outlines_changed"),
    (re.compile(r"Rerun to get citations correct"), "citations_changed"),
    (re.compile(r"Please \(re\)run Biber on the file"), "rerun_biber"),
    (re.compile(r"Please rerun LaTeX"), "rerun_latex"),
    (re.compile(r"Table widths have changed\. Rerun LaTeX"), "longtable_widths_changed"),
    (re.compile(r"There were undefined references"), "undefined_references"),
    (re.compile(r"There were undefined citations"), "undefined_citations"),
]


def _classify_error(message: str, detail_lines: list[str]) -> dict[str, Any]:
    joined = " ".join([message] + detail_lines)

    m_file = MISSING_FILE_RE.search(joined)
    if m_file:
        missing = m_file.group(1)
        kind = "missing_class" if missing.endswith(".cls") else "missing_package"
        return {
            "category": kind,
            "dependency": missing,
            "fix_recipe": (
                f"Verify whether `{missing}` is provided in the template directory or installed via "
                f"`kpsewhich {missing}`. Do not fabricate the class/package; if missing in the runtime "
                f"image, either switch to a standard equivalent (only if contract allows) or report an "
                f"environment gap honestly."
            ),
        }

    m_opt = OPTION_CLASH_RE.search(joined)
    if m_opt:
        pkg = m_opt.group(1)
        return {
            "category": "option_clash",
            "dependency": pkg,
            "fix_recipe": (
                f"Package `{pkg}` was loaded twice with incompatible options (often once by the document "
                f"class and once in the preamble). Consolidate options or pass them before `\\documentclass` "
                f"via `\\PassOptionsToPackage{{...}}{{{pkg}}}`."
            ),
        }

    m_env = ENV_MISMATCH_RE.search(joined)
    if m_env:
        return {
            "category": "environment_mismatch",
            "fix_recipe": (
                f"Match `\\begin{{{m_env.group(1)}}}` (line {m_env.group(2)}) with `\\end{{{m_env.group(1)}}}` "
                f"instead of `\\end{{{m_env.group(3)}}}`."
            ),
        }

    m_uenv = ENV_UNDEF_RE.search(joined)
    if m_uenv:
        env = m_uenv.group(1)
        return {
            "category": "undefined_environment",
            "fix_recipe": (
                f"Environment `{env}` is undefined. Load its defining package (e.g. `amsmath` for "
                f"`align`/`gather`, `booktabs`/`tabularx`/`longtable` for tables, `algorithm2e`/`algorithm` "
                f"for algorithms, `amsthm` + `\\newtheorem` for theorems) or fix the typo."
            ),
        }

    if "Undefined control sequence" in message:
        macro_hint = ""
        for dl in detail_lines:
            macros = re.findall(r"\\[A-Za-z@]+", dl)
            if macros:
                macro_hint = macros[-1]
                break
        return {
            "category": "undefined_control_sequence",
            "macro": macro_hint or None,
            "fix_recipe": (
                f"Command `{macro_hint or '(see log context)'}` is undefined. Check spelling, load the "
                f"required package (e.g. `amsmath`/`amssymb`/`graphicx`/`booktabs`/`hyperref`/`siunitx`), "
                f"or define the custom macro in the preamble."
            ),
        }

    if "Missing $ inserted" in message or "Display math should end with" in message:
        return {
            "category": "math_mode_error",
            "fix_recipe": (
                "An unescaped math-only token (`_`, `^`, or a math macro like `\\alpha`/`\\times`) appeared "
                "in text mode, or a math delimiter (`$`, `\\(`, `\\[`) was left unclosed. Escape literal "
                "underscores as `\\_` or wrap math expressions properly."
            ),
        }

    if "Extra alignment tab has been changed to \\cr" in message:
        return {
            "category": "table_column_mismatch",
            "fix_recipe": (
                "A tabular/array row has more `&` column separators than columns declared in the column "
                "specification (or an unescaped `&` appeared in cell text). Escape literal `&` as `\\&` "
                "or adjust the column spec."
            ),
        }

    if "Double superscript" in message or "Double subscript" in message:
        return {
            "category": "double_script",
            "fix_recipe": (
                "Group nested or chained scripts with braces, e.g. `x^{a^b}` or `{x_i}_j` instead of `x^a^b`."
            ),
        }

    if "Missing } inserted" in message or "Too many }'s" in message or "Runaway argument" in message:
        return {
            "category": "brace_imbalance",
            "fix_recipe": (
                "Unbalanced `{` / `}` braces or a runaway macro argument. Run `latex_lint.py` to locate the "
                "exact unmatched opening or closing brace."
            ),
        }

    if "File ended while scanning use of" in message or "Paragraph ended before" in message:
        return {
            "category": "unclosed_argument",
            "fix_recipe": (
                "A command argument was never closed with `}` before a blank line or EOF. Inspect the "
                "macro named in the error and close the missing brace."
            ),
        }

    if "fontspec" in joined.lower() or "Font" in message and "not loadable" in joined:
        return {
            "category": "font_error",
            "fix_recipe": (
                "Requested font is unavailable or requires XeLaTeX/LuaLaTeX. Check `fc-list` via "
                "`env_probe.py`, switch engine to `xelatex`/`lualatex`, or fall back to an installed font."
            ),
        }

    if "Fatal fontspec error" in joined or "cannot be run with pdftex" in joined.lower():
        return {
            "category": "wrong_engine",
            "fix_recipe": (
                "Document uses XeLaTeX/LuaLaTeX-only packages (`fontspec`/`xeCJK`/`unicode-math`). "
                "Recompile with `xelatex` or `lualatex`."
            ),
        }

    if "Missing \\begin{document}" in message:
        return {
            "category": "preamble_text_leak",
            "fix_recipe": (
                "Printable text or malformed macro output appeared before `\\begin{document}`. Check the "
                "preamble near the reported line for stray characters or broken macro definitions."
            ),
        }

    if "Emergency stop" in message or "Fatal error occurred" in message:
        return {
            "category": "fatal_abort",
            "fix_recipe": (
                "TeX aborted after an earlier fatal error (usually a missing file, unclosed brace, or "
                "wrong engine). Fix the first root-cause error above this message."
            ),
        }

    if "Unicode character" in message or "Invalid UTF-8" in message:
        return {
            "category": "encoding_unicode_error",
            "fix_recipe": (
                "A non-ASCII Unicode symbol is unsupported by pdfLaTeX. Replace it with its LaTeX macro "
                "(e.g. `\\alpha`, `\\pm`, `--`, `---`), add `\\DeclareUnicodeCharacter`, or switch to XeLaTeX."
            ),
        }

    return {
        "category": "general_tex_error",
        "fix_recipe": "Inspect the reported file and line context, fix the syntax/macro issue, and rebuild.",
    }


def _track_file_stack(line: str, stack: list[str]) -> None:
    """Heuristically track TeX log parenthesized file opens/closes."""
    idx = 0
    n = len(line)
    while idx < n:
        ch = line[idx]
        if ch == "(":
            # Look ahead for a path-like token ending in whitespace or ')'
            rest = line[idx + 1 :]
            m = re.match(r'^("?[^"\s()]+\.(?:tex|sty|cls|bbl|aux|def|cfg|fd)"?)', rest)
            if m:
                path_token = m.group(1).strip('"')
                stack.append(path_token)
                idx += 1 + len(m.group(1))
                continue
        elif ch == ")" and stack:
            # Close one entry if line doesn't look like a prose parenthetical
            stack.pop()
        idx += 1


def parse_tex_log(log_text: str) -> dict[str, Any]:
    """Parse a TeX .log (or stdout) string into structured diagnostics."""
    lines = log_text.splitlines()
    file_stack: list[str] = []
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    overfull_hboxes: list[dict[str, Any]] = []
    overfull_vboxes: list[dict[str, Any]] = []
    underfull_boxes: list[dict[str, Any]] = []
    undefined_refs: list[dict[str, Any]] = []
    undefined_cites: list[dict[str, Any]] = []
    multiply_defined_labels: list[str] = []
    missing_characters: list[dict[str, Any]] = []
    rerun_reasons: list[str] = []
    missing_dependencies: list[str] = []

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Check rerun patterns anywhere
        for pat, tag in RERUN_PATTERNS:
            if pat.search(line) and tag not in rerun_reasons:
                rerun_reasons.append(tag)

        # File-line-error style: ./foo.tex:12: Error text
        m_fl = FILE_LINE_ERR_RE.match(stripped)
        m_bang = BANG_ERR_RE.match(stripped) if not m_fl else None

        if m_fl or m_bang:
            if m_fl:
                err_file = m_fl.group(1)
                err_line: int | None = int(m_fl.group(2))
                err_msg = m_fl.group(3).strip()
            else:
                err_file = file_stack[-1] if file_stack else None
                err_line = None
                err_msg = m_bang.group(1).strip()

            detail_lines: list[str] = []
            j = i + 1
            while j < min(i + 8, len(lines)):
                nxt = lines[j]
                if not nxt.strip():
                    break
                if FILE_LINE_ERR_RE.match(nxt.strip()) or BANG_ERR_RE.match(nxt.strip()):
                    break
                m_lctx = LINE_CTX_RE.match(nxt.strip())
                if m_lctx and err_line is None:
                    err_line = int(m_lctx.group(1))
                detail_lines.append(nxt.rstrip())
                j += 1

            classified = _classify_error(err_msg, detail_lines)
            if classified.get("dependency") and classified["dependency"] not in missing_dependencies:
                missing_dependencies.append(classified["dependency"])

            errors.append(
                {
                    "index": len(errors),
                    "file": err_file,
                    "line": err_line,
                    "message": err_msg,
                    "context": detail_lines[:5],
                    "category": classified["category"],
                    "macro": classified.get("macro"),
                    "dependency": classified.get("dependency"),
                    "fix_recipe": classified["fix_recipe"],
                    "is_cascade": False,
                    "caused_by_error_index": None,
                }
            )
            i = j
            continue

        # Overfull hbox
        m_oh = OVERFULL_HBOX_RE.search(line)
        if m_oh:
            pt = float(m_oh.group(1))
            l_start = int(m_oh.group(2)) if m_oh.group(2) else (int(m_oh.group(4)) if m_oh.group(4) else None)
            l_end = int(m_oh.group(3)) if m_oh.group(3) else l_start
            overfull_hboxes.append(
                {
                    "pt_overflow": pt,
                    "file": file_stack[-1] if file_stack else None,
                    "line_start": l_start,
                    "line_end": l_end,
                    "raw": stripped,
                }
            )

        m_ov = OVERFULL_VBOX_RE.search(line)
        if m_ov:
            overfull_vboxes.append(
                {
                    "pt_overflow": float(m_ov.group(1)),
                    "file": file_stack[-1] if file_stack else None,
                    "raw": stripped,
                }
            )

        m_ub = UNDERFULL_BOX_RE.search(line)
        if m_ub:
            underfull_boxes.append(
                {
                    "box_type": m_ub.group(1),
                    "badness": int(m_ub.group(2)),
                    "file": file_stack[-1] if file_stack else None,
                    "line_start": int(m_ub.group(3)) if m_ub.group(3) else None,
                    "line_end": int(m_ub.group(4)) if m_ub.group(4) else None,
                }
            )

        m_uref = UNDEF_REF_RE.search(line)
        if m_uref:
            undefined_refs.append(
                {
                    "key": m_uref.group(1),
                    "page": m_uref.group(2),
                    "line": int(m_uref.group(3)),
                    "file": file_stack[-1] if file_stack else None,
                }
            )

        m_ucite = UNDEF_CITE_RE.search(line)
        if m_ucite:
            undefined_cites.append(
                {
                    "key": m_ucite.group(1),
                    "page": m_ucite.group(2),
                    "line": int(m_ucite.group(3)),
                    "file": file_stack[-1] if file_stack else None,
                }
            )

        m_mlab = MULTI_LABEL_RE.search(line)
        if m_mlab and m_mlab.group(1) not in multiply_defined_labels:
            multiply_defined_labels.append(m_mlab.group(1))

        m_mchar = MISSING_CHAR_RE.search(line)
        if m_mchar:
            missing_characters.append(
                {
                    "character": m_mchar.group(1).strip(),
                    "font": m_mchar.group(2).strip(),
                    "file": file_stack[-1] if file_stack else None,
                }
            )

        m_flt = FLOAT_TOO_LARGE_RE.search(line)
        if m_flt:
            warnings.append(
                {
                    "category": "float_too_large",
                    "pt_overflow": float(m_flt.group(1)),
                    "line": int(m_flt.group(2)),
                    "file": file_stack[-1] if file_stack else None,
                    "message": stripped,
                }
            )

        m_fsh = FONT_SHAPE_RE.search(line)
        if m_fsh:
            warnings.append(
                {
                    "category": "font_shape_undefined",
                    "font_shape": m_fsh.group(1),
                    "file": file_stack[-1] if file_stack else None,
                    "message": stripped,
                }
            )

        m_pw = PACKAGE_WARN_RE.match(stripped)
        if m_pw and not (m_uref or m_ucite or m_mlab or m_flt or m_fsh):
            warnings.append(
                {
                    "category": "package_or_latex_warning",
                    "source": m_pw.group(1) or "LaTeX",
                    "file": file_stack[-1] if file_stack else None,
                    "message": m_pw.group(2).strip(),
                }
            )

        _track_file_stack(line, file_stack)
        i += 1

    # Cascade classification: identify errors caused by earlier root errors
    first_missing_dep_idx: int | None = None
    first_structural_idx: int | None = None
    last_math_err_by_line: dict[tuple[str | None, int | None], int] = {}

    for err in errors:
        idx = err["index"]
        cat = err["category"]
        if cat in ("missing_class", "missing_package", "wrong_engine") and first_missing_dep_idx is None:
            first_missing_dep_idx = idx
            continue
        if cat in ("brace_imbalance", "unclosed_argument", "preamble_text_leak") and first_structural_idx is None:
            first_structural_idx = idx
            continue

        if cat == "fatal_abort":
            cause = first_missing_dep_idx if first_missing_dep_idx is not None else (
                first_structural_idx if first_structural_idx is not None else (idx - 1 if idx > 0 else None)
            )
            if cause is not None and cause != idx:
                err["is_cascade"] = True
                err["caused_by_error_index"] = cause
        elif cat in ("undefined_control_sequence", "undefined_environment") and first_missing_dep_idx is not None:
            err["is_cascade"] = True
            err["caused_by_error_index"] = first_missing_dep_idx
        elif cat == "math_mode_error":
            key = (err["file"], err["line"])
            if key in last_math_err_by_line:
                err["is_cascade"] = True
                err["caused_by_error_index"] = last_math_err_by_line[key]
            else:
                last_math_err_by_line[key] = idx
        elif cat == "environment_mismatch" and first_structural_idx is not None:
            err["is_cascade"] = True
            err["caused_by_error_index"] = first_structural_idx

    root_causes = [e for e in errors if not e["is_cascade"]]
    cascades = [e for e in errors if e["is_cascade"]]

    output_written = bool(re.search(r"Output written on .+?\(\d+ pages?", log_text))
    no_pdf_produced = "No pages of output." in log_text or "Fatal error occurred, no output PDF file produced" in log_text

    max_overfull_pt = max((o["pt_overflow"] for o in overfull_hboxes), default=0.0)
    severe_overfull_count = sum(1 for o in overfull_hboxes if o["pt_overflow"] >= 10.0)

    recommended_actions: list[str] = []
    seen_actions: set[str] = set()
    for e in root_causes:
        loc = f"{e['file'] or 'unknown'}:{e['line'] or '?'}"
        action = f"[{e['category']} @ {loc}] {e['fix_recipe']}"
        if action not in seen_actions:
            seen_actions.add(action)
            recommended_actions.append(action)
    if undefined_cites:
        keys = sorted({c["key"] for c in undefined_cites})
        recommended_actions.append(
            f"[undefined_citations] Run bibtex/biber and verify keys exist in .bib: {', '.join(keys[:10])}"
        )
    if undefined_refs:
        keys = sorted({r["key"] for r in undefined_refs})
        recommended_actions.append(
            f"[undefined_references] Verify matching \\label{{...}} and rerun LaTeX: {', '.join(keys[:10])}"
        )
    if severe_overfull_count > 0:
        recommended_actions.append(
            f"[layout_overflow] Fix {severe_overfull_count} severe Overfull \\hbox warning(s) "
            f"(max {max_overfull_pt:.1f}pt) via tabularx/line-break/equation split instead of blind scaling."
        )
    if missing_characters:
        recommended_actions.append(
            f"[missing_glyphs] {len(missing_characters)} missing glyph(s) detected; verify font coverage or engine."
        )

    return {
        "compile_succeeded": (len(errors) == 0) and (output_written or not no_pdf_produced),
        "output_written": output_written,
        "error_count": len(errors),
        "root_cause_count": len(root_causes),
        "cascade_count": len(cascades),
        "root_cause_errors": root_causes,
        "cascade_errors": cascades,
        "all_errors": errors,
        "warnings_count": len(warnings),
        "warnings": warnings[:50],
        "overflow_summary": {
            "overfull_hbox_count": len(overfull_hboxes),
            "severe_overfull_hbox_count_ge_10pt": severe_overfull_count,
            "max_overfull_hbox_pt": round(max_overfull_pt, 2),
            "overfull_vbox_count": len(overfull_vboxes),
            "underfull_box_count": len(underfull_boxes),
        },
        "overfull_hboxes": overfull_hboxes[:30],
        "undefined_references": undefined_refs,
        "undefined_citations": undefined_cites,
        "multiply_defined_labels": multiply_defined_labels,
        "missing_characters": missing_characters[:20],
        "missing_dependencies": missing_dependencies,
        "needs_rerun": bool(rerun_reasons),
        "rerun_reasons": rerun_reasons,
        "recommended_actions": recommended_actions,
    }


def parse_bib_log(blg_text: str) -> dict[str, Any]:
    """Parse BibTeX or Biber .blg log file."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    missing_keys: list[str] = []

    for idx, line in enumerate(blg_text.splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        # BibTeX warnings/errors
        m_miss_bib = re.search(r"Warning--I didn't find a database entry for \"([^\"]+)\"", s)
        if m_miss_bib:
            key = m_miss_bib.group(1)
            if key not in missing_keys:
                missing_keys.append(key)
            warnings.append({"line": idx, "category": "missing_bib_entry", "key": key, "message": s})
            continue
        m_miss_biber = re.search(r"WARN - I didn't find a database entry for '([^']+)'", s)
        if m_miss_biber:
            key = m_miss_biber.group(1)
            if key not in missing_keys:
                missing_keys.append(key)
            warnings.append({"line": idx, "category": "missing_bib_entry", "key": key, "message": s})
            continue

        if s.startswith("Warning--") or "WARN -" in s:
            warnings.append({"line": idx, "category": "bib_warning", "message": s})
        elif (
            "ERROR -" in s
            or "error message" in s.lower()
            or "I found no \\citation commands" in s
            or "I found no \\bibstyle command" in s
            or "I couldn't open database file" in s
            or "Repeated entry" in s
            or "Illegal, another" in s
        ):
            errors.append({"line": idx, "category": "bib_error", "message": s})

    return {
        "bib_ok": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "missing_keys": missing_keys,
        "errors": errors,
        "warnings": warnings[:40],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose TeX .log and BibTeX/Biber .blg files.")
    parser.add_argument("--log", type=Path, required=True, help="Path to TeX .log file.")
    parser.add_argument("--blg", type=Path, default=None, help="Optional path to .blg file.")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON path.")
    args = parser.parse_args(argv)

    log_text = args.log.read_text(encoding="utf-8", errors="replace")
    result = parse_tex_log(log_text)
    if args.blg and args.blg.exists():
        result["bib_log"] = parse_bib_log(args.blg.read_text(encoding="utf-8", errors="replace"))

    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0 if result["compile_succeeded"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
