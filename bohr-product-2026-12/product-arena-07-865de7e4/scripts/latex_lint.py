#!/usr/bin/env python3
"""Static multi-file LaTeX & BibTeX linter (stdlib-only, offline-safe).

Performs pre-compile structural, cross-reference, bibliography, package-order,
math, table/float, special-character, and template-compliance checks across an
entire multi-file LaTeX project.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "Verbatim", "alltt", "comment"}
MATH_ENVS = {
    "equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*",
    "flalign", "flalign*", "alignat", "alignat*", "eqnarray", "eqnarray*", "math", "displaymath",
}
TABLE_ENVS = {"tabular", "tabular*", "tabularx", "longtable", "tabulary"}
ALIGN_AMP_ENVS = TABLE_ENVS | MATH_ENVS | {
    "array", "matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix",
    "smallmatrix", "cases", "dcases", "aligned", "alignedat", "split",
}
FLOAT_ENVS = {"figure", "figure*", "table", "table*", "algorithm", "algorithm*"}

XELATEX_ONLY_PKGS = {"fontspec", "xeCJK", "unicode-math", "polyglossia"}
PRE_HYPERREF_PKGS = {
    "amsmath", "amssymb", "graphicx", "booktabs", "float", "algorithm", "listings",
    "natbib", "biblatex", "caption", "subcaption", "longtable", "tabularx", "xcolor", "setspace",
}
POST_HYPERREF_PKGS = {"cleveref", "glossaries", "algorithmicx", "hypcap"}

BIB_REQUIRED_FIELDS = {
    "article": ("author", "title", "journal", "year"),
    "inproceedings": ("author", "title", "booktitle", "year"),
    "conference": ("author", "title", "booktitle", "year"),
    "book": ("title", "publisher", "year"),
    "incollection": ("author", "title", "booktitle", "publisher", "year"),
    "phdthesis": ("author", "title", "school", "year"),
    "mastersthesis": ("author", "title", "school", "year"),
    "techreport": ("author", "title", "institution", "year"),
    "misc": ("title",),
}

TEMPLATE_CHECKS = {
    "IEEEtran": {
        "required_patterns": [
            (r"\\title\{", "Missing \\title{...}"),
            (r"\\author\{", "Missing \\author{...}"),
            (r"\\begin\{abstract\}", "Missing abstract environment"),
            (r"\\begin\{IEEEkeywords\}", "IEEEtran manuscripts typically require IEEEkeywords"),
        ]
    },
    "elsarticle": {
        "required_patterns": [
            (r"\\title(?:\[[^\]]*\])?\{", "Missing \\title{...}"),
            (r"\\author(?:\[[^\]]*\])?\{", "Missing \\author{...}"),
            (r"\\begin\{abstract\}", "Missing abstract environment"),
            (r"\\begin\{keyword\}", "elsarticle manuscripts typically require keyword environment"),
        ]
    },
    "acmart": {
        "required_patterns": [
            (r"\\title(?:\[[^\]]*\])?\{", "Missing \\title{...}"),
            (r"\\author\{", "Missing \\author{...}"),
            (r"\\begin\{abstract\}", "Missing abstract environment"),
            (r"\\maketitle", "Missing \\maketitle"),
        ]
    },
    "llncs": {
        "required_patterns": [
            (r"\\title\{", "Missing \\title{...}"),
            (r"\\author\{", "Missing \\author{...}"),
            (r"\\institute\{", "llncs manuscripts require \\institute{...}"),
            (r"\\begin\{abstract\}", "Missing abstract environment"),
        ]
    },
}

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def strip_latex_comment(line: str) -> str:
    """Remove unescaped % comment from a single LaTeX line."""
    escaped = False
    for i, ch in enumerate(line):
        if ch == "\\" and not escaped:
            escaped = True
            continue
        if ch == "%" and not escaped:
            return line[:i]
        escaped = False
    return line


def mask_inline_verbatim_and_urls(line: str) -> str:
    """Replace \\verb|...| and \\url{...} payloads with spaces so regexes skip them."""
    # \verb<delim>...<delim>
    def _verb_repl(m: re.Match[str]) -> str:
        return " " * len(m.group(0))

    line = re.sub(r"\\verb\*?([^A-Za-z\s]).*?\1", _verb_repl, line)
    line = re.sub(r"\\(?:url|href|nolinkurl|path)\{[^}]*\}", _verb_repl, line)
    return line


def parse_bib_file(bib_path: Path) -> dict[str, Any]:
    """Brace-balanced BibTeX parser with duplicate/field/syntax diagnostics."""
    text = bib_path.read_text(encoding="utf-8", errors="replace")
    entries: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []

    i = 0
    n = len(text)
    line_num = 1

    while i < n:
        ch = text[i]
        if ch == "\n":
            line_num += 1
            i += 1
            continue
        if ch != "@":
            i += 1
            continue

        start_line = line_num
        m_head = re.match(r"@([A-Za-z]+)\s*([{(])", text[i:])
        if not m_head:
            i += 1
            continue

        entry_type = m_head.group(1).lower()
        open_delim = m_head.group(2)
        close_delim = "}" if open_delim == "{" else ")"
        j = i + len(m_head.group(0))
        depth = 1
        while j < n and depth > 0:
            c = text[j]
            if c == "\n":
                line_num += 1
            elif c == open_delim:
                depth += 1
            elif c == close_delim:
                depth -= 1
            j += 1

        if depth != 0:
            issues.append(
                {
                    "severity": "error",
                    "code": "BIB_UNCLOSED_ENTRY",
                    "file": str(bib_path),
                    "line": start_line,
                    "message": f"Unclosed BibTeX @{entry_type} entry starting at line {start_line}.",
                    "fix_hint": f"Add the missing closing `{close_delim}` for this BibTeX entry.",
                }
            )
            break

        body = text[i + len(m_head.group(0)) : j - 1]
        i = j

        if entry_type in ("comment", "preamble", "string"):
            continue

        comma_idx = body.find(",")
        if comma_idx == -1:
            issues.append(
                {
                    "severity": "error",
                    "code": "BIB_MISSING_KEY_COMMA",
                    "file": str(bib_path),
                    "line": start_line,
                    "message": f"BibTeX @{entry_type} entry is missing a comma after the citation key.",
                    "fix_hint": "Ensure the entry starts as `@type{citekey, ...}`.",
                }
            )
            continue

        key = body[:comma_idx].strip()
        if not key:
            issues.append(
                {
                    "severity": "error",
                    "code": "BIB_EMPTY_KEY",
                    "file": str(bib_path),
                    "line": start_line,
                    "message": f"BibTeX @{entry_type} entry has an empty citation key.",
                    "fix_hint": "Assign a unique alphanumeric citation key.",
                }
            )
            continue

        if key in entries:
            issues.append(
                {
                    "severity": "error",
                    "code": "BIB_DUPLICATE_KEY",
                    "file": str(bib_path),
                    "line": start_line,
                    "message": f"Duplicate BibTeX key `{key}` (first defined at line {entries[key]['line']}).",
                    "fix_hint": "Deduplicate or rename one entry and update corresponding \\cite commands.",
                }
            )

        fields_str = body[comma_idx + 1 :]
        field_names = {
            m.group(1).lower()
            for m in re.finditer(r"(?:^|[,;\n])\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=", fields_str)
        }
        # Check unescaped & inside field values
        for m_amp in re.finditer(r"(?<!\\)&", fields_str):
            issues.append(
                {
                    "severity": "warning",
                    "code": "BIB_UNESCAPED_AMP",
                    "file": str(bib_path),
                    "line": start_line,
                    "message": f"Unescaped `&` in BibTeX entry `{key}` (may cause TeX alignment error).",
                    "fix_hint": "Escape `&` as `\\&` inside BibTeX journal/title/publisher values.",
                }
            )
            break

        required = BIB_REQUIRED_FIELDS.get(entry_type, ())
        missing_fields = [f for f in required if f not in field_names]
        if missing_fields:
            issues.append(
                {
                    "severity": "warning",
                    "code": "BIB_MISSING_REQUIRED_FIELD",
                    "file": str(bib_path),
                    "line": start_line,
                    "message": f"BibTeX @{entry_type}{{{key}}} missing field(s): {', '.join(missing_fields)}.",
                    "fix_hint": "Supply verified bibliographic metadata from source materials or mark gap honestly.",
                }
            )

        entries[key] = {
            "type": entry_type,
            "file": str(bib_path),
            "line": start_line,
            "fields": sorted(field_names),
        }

    return {"entries": entries, "issues": issues}


def _count_tabular_columns(spec: str) -> int | None:
    """Count data columns declared in a LaTeX tabular column specification."""
    # Remove @{...}, !{...}, >{...}, <{...}
    cleaned = spec
    while True:
        nxt = re.sub(r"[@!><]\{[^{}]*\}", "", cleaned)
        if nxt == cleaned:
            break
        cleaned = nxt
    # Expand *{N}{spec}
    for _ in range(5):
        m = re.search(r"\*\{(\d+)\}\{([^{}]*)\}", cleaned)
        if not m:
            break
        cleaned = cleaned[: m.start()] + (m.group(2) * int(m.group(1))) + cleaned[m.end() :]
    # Remove p{...}, m{...}, b{...}, w{...}{...}, S[...] arguments
    cleaned = re.sub(r"\[[^\]]*\]", "", cleaned)
    cleaned = re.sub(r"\{[^{}]*\}", "", cleaned)
    # Count standard column specifiers
    cols = re.findall(r"[lcrpmbXSYd]", cleaned)
    return len(cols) if cols else None


def lint_project(main_tex: Path, template_override: str | None = None) -> dict[str, Any]:
    main_tex = main_tex.resolve()
    root_dir = main_tex.parent

    visited_tex: list[Path] = []
    visited_set: set[Path] = set()
    bib_files: list[Path] = []
    bib_set: set[Path] = set()
    issues: list[dict[str, Any]] = []

    labels: dict[str, list[dict[str, Any]]] = {}
    refs: list[dict[str, Any]] = []
    cites: list[dict[str, Any]] = []
    nocite_star = False

    doc_class: str | None = None
    doc_class_opts: str = ""
    packages: list[dict[str, Any]] = []
    has_bibstyle = False
    has_bibliography_cmd = False
    has_addbibresource = False
    has_printbibliography = False
    has_cjk = False
    magic_engine: str | None = None

    def _add_issue(
        severity: str, code: str, file_path: Path, line: int, message: str, fix_hint: str
    ) -> None:
        try:
            rel = str(file_path.relative_to(root_dir)).replace("\\", "/")
        except ValueError:
            rel = str(file_path)
        issues.append(
            {
                "severity": severity,
                "code": code,
                "file": rel,
                "line": line,
                "message": message,
                "fix_hint": fix_hint,
            }
        )

    def _scan_tex(tex_path: Path, is_main: bool = False) -> None:
        nonlocal doc_class, doc_class_opts, nocite_star
        nonlocal has_bibstyle, has_bibliography_cmd, has_addbibresource, has_printbibliography
        nonlocal has_cjk, magic_engine

        resolved = tex_path.resolve()
        if resolved in visited_set:
            return
        if not resolved.exists():
            _add_issue(
                "error",
                "MISSING_INPUT_FILE",
                main_tex,
                1,
                f"Referenced TeX file not found: {tex_path}",
                "Verify the \\input/\\include path or add the missing source file.",
            )
            return

        visited_set.add(resolved)
        visited_tex.append(resolved)
        raw_text = resolved.read_text(encoding="utf-8", errors="replace")
        raw_lines = raw_text.splitlines()

        if is_main:
            for ml in raw_lines[:10]:
                m_magic = re.match(r"^\s*%\s*!TeX\s+program\s*=\s*(\S+)", ml, re.IGNORECASE)
                if m_magic:
                    magic_engine = m_magic.group(1).lower()

        env_stack: list[tuple[str, int]] = []
        brace_stack: list[int] = []
        in_verbatim: str | None = None
        in_float_caption_seen: list[bool] = []
        tabular_stack: list[dict[str, Any]] = []
        in_document = not is_main
        in_display_math_bracket = False
        prev_nonempty_code_line = ""
        prev_nonempty_line_num = 0

        for line_no, raw_line in enumerate(raw_lines, start=1):
            # Detect likely unescaped percent after a number followed by prose (silent comment truncation!)
            if in_document and not in_verbatim:
                m_pct = re.search(r"(?<![\\A-Za-z0-9])\d+(?:\.\d+)?(?<!\\)%(\s+[A-Za-z\u4e00-\u9fff])", raw_line)
                if m_pct and not raw_line.lstrip().startswith("%"):
                    _add_issue(
                        "warning",
                        "LIKELY_UNESCAPED_PERCENT",
                        resolved,
                        line_no,
                        "Unescaped `%` immediately follows a number and precedes text (silently comments out rest of line).",
                        "Escape literal percent signs as `\\%` (e.g. `95.4\\%`).",
                    )

            code_line = strip_latex_comment(raw_line)
            if CJK_RE.search(code_line):
                has_cjk = True

            # Handle verbatim environments
            if in_verbatim:
                if re.search(rf"\\end\{{{re.escape(in_verbatim)}\}}", code_line):
                    in_verbatim = None
                continue

            # Check opening verbatim
            m_vbegin = re.search(r"\\begin\{([^}]+)\}", code_line)
            if m_vbegin and m_vbegin.group(1) in VERBATIM_ENVS:
                if not re.search(rf"\\end\{{{re.escape(m_vbegin.group(1))}\}}", code_line):
                    in_verbatim = m_vbegin.group(1)
                continue

            masked = mask_inline_verbatim_and_urls(code_line)

            # Document class & packages
            if is_main and not in_document:
                m_dc = re.search(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]+)\}", masked)
                if m_dc:
                    doc_class_opts = (m_dc.group(1) or "").strip()
                    doc_class = m_dc.group(2).strip()

                for m_pkg in re.finditer(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]+)\}", masked):
                    opts = (m_pkg.group(1) or "").strip()
                    for p in m_pkg.group(2).split(","):
                        pname = p.strip()
                        if pname:
                            packages.append(
                                {
                                    "name": pname,
                                    "options": opts,
                                    "line": line_no,
                                    "file": str(resolved),
                                }
                            )

            # Track \begin{...} and \end{...}
            line_saw_math_env = any(e in MATH_ENVS for e, _ in env_stack)
            line_saw_align_amp_env = any(e in ALIGN_AMP_ENVS for e, _ in env_stack)
            for m_tok in re.finditer(r"\\(begin|end)\{([^}]+)\}", masked):
                kind, env = m_tok.group(1), m_tok.group(2).strip()
                if env in MATH_ENVS:
                    line_saw_math_env = True
                if env in ALIGN_AMP_ENVS:
                    line_saw_align_amp_env = True
                if kind == "begin":
                    env_stack.append((env, line_no))
                    if env == "document":
                        in_document = True
                    if env == "eqnarray" or env == "eqnarray*":
                        _add_issue(
                            "warning",
                            "OBSOLETE_EQNARRAY",
                            resolved,
                            line_no,
                            f"Obsolete environment `{env}` used (produces inconsistent spacing around =).",
                            "Replace `eqnarray` with `align` from `amsmath`.",
                        )
                    if env in FLOAT_ENVS:
                        in_float_caption_seen.append(False)
                    if env in TABLE_ENVS:
                        # Extract column spec
                        after = masked[m_tok.end() :]
                        # tabularx{width}{cols}, tabular*{width}{cols}, tabular[pos]{cols}
                        if env in ("tabularx", "tabular*", "tabulary"):
                            m_spec = re.match(r"\s*\{[^{}]*\}\s*(?:\[[^\]]*\])?\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", after)
                        else:
                            m_spec = re.match(r"\s*(?:\[[^\]]*\])?\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", after)
                        col_spec = m_spec.group(1) if m_spec else ""
                        col_count = _count_tabular_columns(col_spec) if col_spec else None
                        tabular_stack.append(
                            {
                                "env": env,
                                "line": line_no,
                                "spec": col_spec,
                                "cols": col_count,
                                "uses_booktabs": False,
                                "has_vertical_rules": "|" in col_spec,
                            }
                        )
                else:
                    if env in MATH_ENVS and env in ("align", "align*", "gather", "gather*"):
                        if prev_nonempty_code_line.rstrip().endswith(r"\\"):
                            _add_issue(
                                "warning",
                                "TRAILING_BACKSLASH_IN_MATH",
                                resolved,
                                prev_nonempty_line_num,
                                f"Trailing `\\\\` before `\\end{{{env}}}` adds an empty (possibly numbered) row.",
                                "Remove the final `\\\\` on the last line of the math environment.",
                            )
                    if not env_stack:
                        _add_issue(
                            "error",
                            "UNMATCHED_END_ENV",
                            resolved,
                            line_no,
                            f"`\\end{{{env}}}` has no matching `\\begin{{{env}}}`.",
                            f"Remove stray `\\end{{{env}}}` or add the missing `\\begin{{{env}}}`.",
                        )
                    else:
                        top_env, top_line = env_stack.pop()
                        if top_env != env:
                            _add_issue(
                                "error",
                                "ENV_MISMATCH",
                                resolved,
                                line_no,
                                f"`\\begin{{{top_env}}}` (line {top_line}) closed by `\\end{{{env}}}`.",
                                f"Match `\\begin{{{top_env}}}` with `\\end{{{top_env}}}`.",
                            )
                        if top_env in FLOAT_ENVS and in_float_caption_seen:
                            in_float_caption_seen.pop()
                        if top_env in TABLE_ENVS and tabular_stack:
                            tinfo = tabular_stack.pop()
                            if tinfo["uses_booktabs"] and tinfo["has_vertical_rules"]:
                                _add_issue(
                                    "warning",
                                    "BOOKTABS_VERTICAL_RULES",
                                    resolved,
                                    tinfo["line"],
                                    "Vertical rules (`|`) combined with `booktabs` (`\\toprule`/`\\midrule`/`\\bottomrule`).",
                                    "Remove vertical rules `|` from the column spec for publication-grade three-line tables.",
                                )

            # Brace balance on line (skipping escaped \{ and \})
            idx = 0
            while idx < len(masked):
                ch = masked[idx]
                if ch == "\\":
                    idx += 2
                    continue
                if ch == "{":
                    brace_stack.append(line_no)
                elif ch == "}":
                    if not brace_stack:
                        _add_issue(
                            "error",
                            "UNMATCHED_CLOSE_BRACE",
                            resolved,
                            line_no,
                            "Unmatched closing brace `}`.",
                            "Remove the extra `}` or add its matching `{`.",
                        )
                    else:
                        brace_stack.pop()
                idx += 1

            # Math delimiter checks
            if "$$" in masked:
                _add_issue(
                    "warning",
                    "PLAIN_TEX_DISPLAY_MATH",
                    resolved,
                    line_no,
                    "Plain TeX `$$...$$` display math detected.",
                    "Use `\\[...\\]` or `\\begin{equation}...\\end{equation}` for proper LaTeX spacing and `fleqn` support.",
                )
            # Check odd number of unescaped single $ on a single line
            no_double_dollar = masked.replace("$$", "")
            single_dollars = re.findall(r"(?<!\\)\$", no_double_dollar)
            if len(single_dollars) % 2 == 1:
                _add_issue(
                    "error",
                    "UNBALANCED_INLINE_MATH",
                    resolved,
                    line_no,
                    "Odd number of unescaped `$` math delimiters on this line.",
                    "Close the inline math expression `$ ... $` or escape literal currency as `\\$`.",
                )

            if re.search(r"(?<!\\)\\\[", masked):
                in_display_math_bracket = True
            if re.search(r"(?<!\\)\\\]", masked):
                in_display_math_bracket = False

            in_math_env = line_saw_math_env or any(e in MATH_ENVS for e, _ in env_stack)
            in_table_env = bool(tabular_stack)
            in_align_amp_env = line_saw_align_amp_env or any(e in ALIGN_AMP_ENVS for e, _ in env_stack)

            # Booktabs & table row checks
            if in_table_env:
                if re.search(r"\\(?:toprule|midrule|bottomrule)", masked):
                    tabular_stack[-1]["uses_booktabs"] = True
                # Check column count on simple single-line rows ending with \\
                declared_cols = tabular_stack[-1]["cols"]
                if (
                    declared_cols
                    and r"\\" in masked
                    and "\\multicolumn" not in masked
                    and "\\begin{" not in masked
                    and "\\end{" not in masked
                ):
                    row_part = masked.split(r"\\")[0]
                    amp_count = len(re.findall(r"(?<!\\)&", row_part))
                    if amp_count >= declared_cols:
                        _add_issue(
                            "error",
                            "TABLE_ROW_TOO_MANY_COLS",
                            resolved,
                            line_no,
                            f"Table row has {amp_count + 1} columns (`&` count = {amp_count}) but tabular declares {declared_cols}.",
                            "Escape literal `&` as `\\&`, remove extra `&`, or update the column spec.",
                        )

            # Anti-pattern: \resizebox or \scalebox wrapping tabular
            if re.search(r"\\(?:resizebox|scalebox)\b", masked) and (
                "tabular" in masked or "table" in " ".join(e for e, _ in env_stack)
            ):
                _add_issue(
                    "warning",
                    "TABLE_SCALING_ANTIPATTERN",
                    resolved,
                    line_no,
                    "`\\resizebox`/`\\scalebox` used inside or around a table.",
                    "Avoid shrinking table fonts; prefer `tabularx`, `p{...}` wrapping, concise headers, `\\tabcolsep`, or `\\small`.",
                )

            # Track captions and labels inside floats
            if re.search(r"\\caption(?:\[[^\]]*\])?\{", masked) and in_float_caption_seen:
                in_float_caption_seen[-1] = True

            for m_lab in re.finditer(r"\\label\{([^}]+)\}", masked):
                key = m_lab.group(1).strip()
                labels.setdefault(key, []).append(
                    {
                        "file": str(resolved),
                        "line": line_no,
                        "env": env_stack[-1][0] if env_stack else "document",
                    }
                )
                if in_float_caption_seen and not in_float_caption_seen[-1]:
                    _add_issue(
                        "warning",
                        "LABEL_BEFORE_CAPTION",
                        resolved,
                        line_no,
                        f"`\\label{{{key}}}` appears before `\\caption{{...}}` inside a float.",
                        "Place `\\label{...}` immediately AFTER `\\caption{...}` so `\\ref` resolves to the float number instead of the section number.",
                    )

            # References
            for m_ref in re.finditer(
                r"\\(?:eq|page|auto|name|v|c|C)?ref\*?\{([^}]+)\}", masked
            ):
                for key in m_ref.group(1).split(","):
                    k = key.strip()
                    if k:
                        refs.append({"key": k, "file": resolved, "line": line_no})

            # Citations
            for m_cite in re.finditer(
                r"\\(?:no|auto|paren|text|foot|super|full)?cite[tp]?\*?(?:\[[^\]]*\]){0,2}\{([^}]+)\}",
                masked,
            ):
                cmd_full = m_cite.group(0)
                for key in m_cite.group(1).split(","):
                    k = key.strip()
                    if not k:
                        continue
                    if k == "*" and cmd_full.startswith("\\nocite"):
                        nocite_star = True
                    else:
                        cites.append({"key": k, "file": resolved, "line": line_no})

            # Bibliography commands
            if re.search(r"\\bibliographystyle\{[^}]+\}", masked):
                has_bibstyle = True
            for m_bib in re.finditer(r"\\bibliography\{([^}]+)\}", masked):
                has_bibliography_cmd = True
                for b in m_bib.group(1).split(","):
                    bname = b.strip()
                    if not bname:
                        continue
                    bp = (root_dir / (bname if bname.endswith(".bib") else f"{bname}.bib")).resolve()
                    if bp not in bib_set:
                        bib_set.add(bp)
                        bib_files.append(bp)
            for m_abib in re.finditer(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}", masked):
                has_addbibresource = True
                bname = m_abib.group(1).strip()
                if bname:
                    bp = (root_dir / bname).resolve()
                    if bp not in bib_set:
                        bib_set.add(bp)
                        bib_files.append(bp)
            if re.search(r"\\printbibliography\b", masked):
                has_printbibliography = True

            # Unescaped special characters in prose (when in document, outside math & table)
            if in_document and not in_math_env and not in_display_math_bracket:
                # Strip inline math segments before checking prose
                prose = re.sub(r"(?<!\\)\$[^$]*(?<!\\)\$", " ", masked)
                prose = re.sub(r"\\\(.*?\\\)", " ", prose)
                # Remove command names & optional/required args of label/ref/cite/input/includegraphics
                prose_no_keys = re.sub(
                    r"\\(?:label|ref|eqref|autoref|cref|Cref|cite[a-z]*|input|include|includegraphics|bibliography|addbibresource|texttt|path|url|href)\*?(?:\[[^\]]*\])*\{[^}]*\}",
                    " ",
                    prose,
                )
                if not in_align_amp_env and re.search(r"(?<!\\)&", prose_no_keys):
                    _add_issue(
                        "error",
                        "UNESCAPED_AMP_PROSE",
                        resolved,
                        line_no,
                        "Unescaped `&` in prose outside tabular/alignment environment.",
                        "Escape literal ampersands as `\\&`.",
                    )
                if re.search(r"(?<!\\)_", prose_no_keys):
                    _add_issue(
                        "error",
                        "UNESCAPED_UNDERSCORE_PROSE",
                        resolved,
                        line_no,
                        "Unescaped `_` in prose outside math mode (will trigger `Missing $ inserted`).",
                        "Escape literal underscores as `\\_` or wrap mathematical variables in `$ ... $`.",
                    )
                if re.search(r"(?<!\\)#", prose_no_keys) and not re.search(r"\\(?:re)?newcommand|\\def", prose_no_keys):
                    _add_issue(
                        "warning",
                        "UNESCAPED_HASH_PROSE",
                        resolved,
                        line_no,
                        "Unescaped `#` in prose.",
                        "Escape literal hash symbols as `\\#`.",
                    )

            # Follow child \input / \include / \subfile
            for m_inc in re.finditer(r"\\(?:input|include|subfile)\{([^}]+)\}", masked):
                inc = m_inc.group(1).strip()
                if not inc:
                    continue
                cand = resolved.parent / (inc if inc.endswith(".tex") else f"{inc}.tex")
                if not cand.exists():
                    cand = root_dir / (inc if inc.endswith(".tex") else f"{inc}.tex")
                _scan_tex(cand, is_main=False)

            if masked.strip():
                prev_nonempty_code_line = masked
                prev_nonempty_line_num = line_no

        # End-of-file unclosed checks
        for env, start_line in env_stack:
            _add_issue(
                "error",
                "UNCLOSED_ENV",
                resolved,
                start_line,
                f"Unclosed environment `\\begin{{{env}}}` opened at line {start_line}.",
                f"Add matching `\\end{{{env}}}`.",
            )
        if brace_stack:
            _add_issue(
                "error",
                "UNCLOSED_BRACE",
                resolved,
                brace_stack[-1],
                f"{len(brace_stack)} unclosed `{{` brace(s); innermost opened at line {brace_stack[-1]}.",
                "Close the missing `}` brace(s).",
            )

    _scan_tex(main_tex, is_main=True)

    # Package ordering & conflict analysis
    pkg_names = [p["name"] for p in packages]
    pkg_first_idx = {}
    pkg_opts_seen: dict[str, list[tuple[str, int]]] = {}
    for idx, p in enumerate(packages):
        name = p["name"]
        pkg_first_idx.setdefault(name, idx)
        pkg_opts_seen.setdefault(name, []).append((p["options"], p["line"]))

    for name, occurrences in pkg_opts_seen.items():
        if len(occurrences) > 1:
            distinct_opts = {o for o, _ in occurrences if o}
            if len(distinct_opts) > 1:
                _add_issue(
                    "error",
                    "PACKAGE_OPTION_CLASH",
                    main_tex,
                    occurrences[-1][1],
                    f"Package `{name}` loaded multiple times with different options: {sorted(distinct_opts)}.",
                    f"Load `{name}` once with merged options or use `\\PassOptionsToPackage`.",
                )

    if "hyperref" in pkg_first_idx:
        h_idx = pkg_first_idx["hyperref"]
        h_line = packages[h_idx]["line"]
        for p in packages[h_idx + 1 :]:
            if p["name"] in PRE_HYPERREF_PKGS:
                _add_issue(
                    "warning",
                    "HYPERREF_LOAD_ORDER",
                    main_tex,
                    p["line"],
                    f"`{p['name']}` is loaded after `hyperref` (line {h_line}).",
                    "Load `hyperref` near the end of the preamble (after most packages, before `cleveref`).",
                )
        for p in packages[:h_idx]:
            if p["name"] in POST_HYPERREF_PKGS:
                _add_issue(
                    "error",
                    "POST_HYPERREF_ORDER",
                    main_tex,
                    p["line"],
                    f"`{p['name']}` is loaded before `hyperref` (line {h_line}); `{p['name']}` must come after `hyperref`.",
                    f"Move `\\usepackage{{{p['name']}}}` after `\\usepackage{{hyperref}}`.",
                )

    pkg_set = set(pkg_names)
    if "subfig" in pkg_set and "subcaption" in pkg_set:
        _add_issue(
            "error",
            "CONFLICTING_PACKAGES",
            main_tex,
            packages[pkg_first_idx["subcaption"]]["line"],
            "Conflicting packages `subfig` and `subcaption` are both loaded.",
            "Keep `subcaption` and remove `subfig`.",
        )
    if "subfigure" in pkg_set and "subcaption" in pkg_set:
        _add_issue(
            "error",
            "CONFLICTING_PACKAGES",
            main_tex,
            packages[pkg_first_idx["subcaption"]]["line"],
            "Obsolete `subfigure` conflicts with `subcaption`.",
            "Remove `subfigure` and use `subcaption`.",
        )
    if "cite" in pkg_set and "natbib" in pkg_set:
        _add_issue(
            "error",
            "CONFLICTING_PACKAGES",
            main_tex,
            packages[pkg_first_idx["natbib"]]["line"],
            "Conflicting packages `cite` and `natbib` are both loaded.",
            "Use either `natbib` or `cite`, not both.",
        )
    if "biblatex" in pkg_set and ("natbib" in pkg_set or "cite" in pkg_set):
        _add_issue(
            "error",
            "CONFLICTING_PACKAGES",
            main_tex,
            packages[pkg_first_idx["biblatex"]]["line"],
            "`biblatex` conflicts with `natbib`/`cite`.",
            "Remove `natbib`/`cite` (use `\\usepackage[natbib=true]{biblatex}` if `\\citep`/`\\citet` aliases are needed).",
        )
    if (pkg_set & XELATEX_ONLY_PKGS) and ("inputenc" in pkg_set):
        _add_issue(
            "warning",
            "INPUTENC_WITH_FONTSPEC",
            main_tex,
            packages[pkg_first_idx["inputenc"]]["line"],
            "`inputenc` is unnecessary and discouraged with XeLaTeX/LuaLaTeX (`fontspec`/`xeCJK`).",
            "Remove `\\usepackage[utf8]{inputenc}` when compiling with XeLaTeX/LuaLaTeX.",
        )

    # Bibliography backend consistency
    uses_biblatex = "biblatex" in pkg_set
    if uses_biblatex and (has_bibstyle or has_bibliography_cmd):
        _add_issue(
            "error",
            "BIBLATEX_MIXED_COMMANDS",
            main_tex,
            packages[pkg_first_idx["biblatex"]]["line"],
            "`biblatex` is loaded alongside classic BibTeX commands (`\\bibliographystyle`/`\\bibliography`).",
            "With `biblatex`, use `\\addbibresource{refs.bib}` in preamble and `\\printbibliography` in body.",
        )
    if uses_biblatex and has_addbibresource and not has_printbibliography:
        _add_issue(
            "warning",
            "MISSING_PRINTBIBLIOGRAPHY",
            main_tex,
            packages[pkg_first_idx["biblatex"]]["line"],
            "`\\addbibresource` is declared with `biblatex`, but `\\printbibliography` was not found.",
            "Add `\\printbibliography` where the references section should appear.",
        )

    # Duplicate & undefined labels
    for key, defs in labels.items():
        if len(defs) > 1:
            lines_str = ", ".join(f"{Path(d['file']).name}:{d['line']}" for d in defs)
            _add_issue(
                "error",
                "DUPLICATE_LABEL",
                Path(defs[1]["file"]),
                defs[1]["line"],
                f"Duplicate `\\label{{{key}}}` defined at: {lines_str}.",
                "Rename one label and update all corresponding `\\ref`/`\\eqref` calls.",
            )

    for r in refs:
        if r["key"] not in labels:
            _add_issue(
                "error",
                "UNDEFINED_REFERENCE",
                r["file"],
                r["line"],
                f"Reference `{r['key']}` has no matching `\\label{{{r['key']}}}` in project.",
                "Fix the reference key typo or add the missing `\\label{...}`.",
            )

    # Parse BibTeX files & validate citations
    all_bib_entries: dict[str, dict[str, Any]] = {}
    for bp in bib_files:
        if not bp.exists():
            _add_issue(
                "error",
                "MISSING_BIB_FILE",
                main_tex,
                1,
                f"Bibliography file not found: {bp.name}",
                "Create or link the referenced `.bib` file in the project directory.",
            )
            continue
        parsed_bib = parse_bib_file(bp)
        for bi in parsed_bib["issues"]:
            try:
                bi["file"] = str(Path(bi["file"]).relative_to(root_dir)).replace("\\", "/")
            except ValueError:
                pass
            issues.append(bi)
        for k, meta in parsed_bib["entries"].items():
            if k in all_bib_entries:
                _add_issue(
                    "error",
                    "BIB_DUPLICATE_KEY_ACROSS_FILES",
                    bp,
                    meta["line"],
                    f"BibTeX key `{k}` duplicated across `.bib` files.",
                    "Keep each BibTeX key unique across all loaded `.bib` files.",
                )
            all_bib_entries[k] = meta

    cited_keys: set[str] = set()
    if cites and not bib_files:
        _add_issue(
            "warning",
            "CITES_WITHOUT_BIB_FILE",
            cites[0]["file"],
            cites[0]["line"],
            f"Found {len(cites)} citation(s) but no `\\bibliography`/`\\addbibresource` file (unless using manual `thebibliography`).",
            "Ensure a `.bib` file is linked or a `thebibliography` environment defines all cited keys.",
        )

    for c in cites:
        cited_keys.add(c["key"])
        if bib_files and c["key"] not in all_bib_entries:
            _add_issue(
                "error",
                "UNDEFINED_CITATION",
                c["file"],
                c["line"],
                f"Citation key `{c['key']}` not found in loaded `.bib` file(s).",
                "Fix the citation key spelling or add a verified BibTeX entry from the source materials.",
            )

    unused_bib_keys = (
        sorted(set(all_bib_entries.keys()) - cited_keys) if (bib_files and not nocite_star) else []
    )

    # Template checks
    active_template = template_override or doc_class
    if active_template and active_template in TEMPLATE_CHECKS:
        main_text = main_tex.read_text(encoding="utf-8", errors="replace")
        for pat, msg in TEMPLATE_CHECKS[active_template]["required_patterns"]:
            if not re.search(pat, main_text):
                _add_issue(
                    "warning",
                    "TEMPLATE_REQUIRED_FIELD",
                    main_tex,
                    1,
                    f"[{active_template}] {msg}.",
                    f"Add the required `{active_template}` metadata element per template guidelines.",
                )

    # Engine & bib backend recommendation
    needs_unicode_engine = bool(
        (pkg_set & XELATEX_ONLY_PKGS)
        or (doc_class and doc_class.startswith("ctex"))
        or "ctex" in pkg_set
        or has_cjk
    )
    if magic_engine in ("pdflatex", "xelatex", "lualatex"):
        recommended_engine = magic_engine
        if magic_engine == "pdflatex" and (pkg_set & XELATEX_ONLY_PKGS):
            _add_issue(
                "error",
                "ENGINE_PACKAGE_CONFLICT",
                main_tex,
                1,
                "Magic comment requests `pdflatex`, but preamble loads XeLaTeX/LuaLaTeX-only packages.",
                "Switch engine to `xelatex` or `lualatex`, or remove `fontspec`/`xeCJK`.",
            )
    else:
        recommended_engine = "xelatex" if needs_unicode_engine else "pdflatex"

    bib_backend = "none"
    if uses_biblatex:
        bl_opts = next((p["options"] for p in packages if p["name"] == "biblatex"), "")
        bib_backend = "bibtex" if "backend=bibtex" in bl_opts else "biber"
    elif has_bibliography_cmd or bib_files:
        bib_backend = "bibtex"

    errors_count = sum(1 for x in issues if x["severity"] == "error")
    warnings_count = sum(1 for x in issues if x["severity"] == "warning")

    return {
        "main_tex": str(main_tex),
        "document_class": doc_class,
        "document_class_options": doc_class_opts,
        "recommended_engine": recommended_engine,
        "bib_backend": bib_backend,
        "has_cjk": has_cjk,
        "project_graph": {
            "tex_files": [str(p.relative_to(root_dir)).replace("\\", "/") for p in visited_tex],
            "bib_files": [
                str(p.relative_to(root_dir)).replace("\\", "/") if p.is_relative_to(root_dir) else str(p)
                for p in bib_files
            ],
            "packages": [p["name"] for p in packages],
        },
        "inventory": {
            "label_count": len(labels),
            "reference_count": len(refs),
            "citation_count": len(cites),
            "bib_entry_count": len(all_bib_entries),
            "unused_bib_keys": unused_bib_keys,
        },
        "summary": {
            "passed": errors_count == 0,
            "error_count": errors_count,
            "warning_count": warnings_count,
        },
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Static multi-file LaTeX & BibTeX linter.")
    parser.add_argument("main_tex", type=Path, help="Path to main .tex file.")
    parser.add_argument("--template", default=None, help="Optional template override (IEEEtran, elsarticle, acmart, llncs).")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON report path.")
    args = parser.parse_args(argv)

    report = lint_project(args.main_tex, template_override=args.template)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0 if report["summary"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
