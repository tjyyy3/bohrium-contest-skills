# LaTeX Error & Warning Diagnostic Taxonomy

Use this reference alongside `scripts/log_diagnoser.py` and `scripts/latex_lint.py` to classify compiler errors, separate root causes from cascades, and apply minimal, source-faithful repairs.

## 1. Root-Cause vs. Cascade Priority

Never patch symptoms before fixing the root cause:

1. **Tier 0 — Engine / Missing Class / Missing Package / Font Crash**
   - `Fatal fontspec error: "cannot-use-pdftex"` -> Switch engine to `xelatex` or `lualatex` (or remove `fontspec`/`xeCJK` if strictly bound to `pdflatex`).
   - `! LaTeX Error: File 'foo.cls' not found.` / `'bar.sty' not found.` -> Check template directory and `kpsewhich`. Never fabricate a missing proprietary `.cls`. If genuinely absent from the runtime image, either use an explicitly permitted fallback or report an `environment_gap` honestly.
   - `Option clash for package X` -> Consolidate duplicate `\usepackage[...]{X}` or pass options before `\documentclass` via `\PassOptionsToPackage{...}{X}`.
2. **Tier 1 — Structural Balance (Braces, Environments, Runaway Arguments)**
   - `File ended while scanning use of ...`, `Paragraph ended before ... was complete`, `Too many }'s`, `\begin{A} ended by \end{B}` -> Fix the opening/closing delimiter reported by `latex_lint.py` before investigating any downstream error.
3. **Tier 2 — Mode & Table Alignment Errors**
   - `Missing $ inserted` -> Usually an unescaped `_` or `^` in text mode (e.g., `model_v2` -> `model\_v2`, or wrap `$x_i$`), OR an unclosed `$`.
   - `Extra alignment tab has been changed to \cr` -> Too many `&` in a table/align row, or unescaped `&` in cell text (`R&D` -> `R\&D`).
   - `Double superscript` / `Double subscript` -> Group scripts with braces: `x^{a^b}`, `{x_i}_j`.
4. **Tier 3 — Undefined Control Sequence / Environment**
   - Identify the exact failing token on the `l.<line>` context line.
   - Common missing packages:
     - `\text`, `\eqref`, `align`, `gather`, `cases` -> `amsmath`
     - `\mathbb`, `\lesssim`, `\geqslant` -> `amssymb`
     - `\includegraphics` -> `graphicx`
     - `\toprule`, `\midrule`, `\bottomrule` -> `booktabs`
     - `\multirow` -> `multirow`
     - `\num`, `\qty`, `S` column -> `siunitx`
     - `\href`, `\url`, `\autoref` -> `hyperref`
     - `\cref`, `\Cref` -> `cleveref` (MUST load *after* `hyperref`)
     - `\citep`, `\citet` -> `natbib` (or `biblatex` with `natbib=true`)
5. **Tier 4 — Cross-Reference & Bibliography Convergence**
   - `Reference 'X' undefined` -> Verify `\label{X}` exists and run at least 2 TeX passes.
   - `Citation 'X' undefined` -> Verify key exists in `.bib`, run `bibtex` (classic) or `biber` (`biblatex`), then run 2 more TeX passes.
   - `Label 'X' multiply defined` -> Deduplicate `\label{X}` across all `\input`/`\include` files.
   - `\label` before `\caption` -> Move `\label` *after* `\caption` so float numbering binds to the float rather than the enclosing section.
6. **Tier 5 — Typography, Overflow & Visual Quality Warnings**
   - `Overfull \hbox (> 10pt too wide)` -> Fix wide tables with `tabularx`/`p{...}`/short headers/`\tabcolsep`/`\small` (avoid blind `\resizebox` shrinking); split long equations with `align`/`multline`; allow URL wrapping via `xurl`/`url` + `breaklinks=true`.
   - `Float too large for page` -> Reduce figure height (`height=...`, `keepaspectratio`), split multi-panel figures, or break long tables with `longtable`.
   - `Missing character: There is no ... in font ...` -> Switch to XeLaTeX + CJK/Unicode font or replace Unicode symbol with LaTeX macro.
   - `Token not allowed in a PDF string` -> Wrap math in section titles using `\texorpdfstring{$E=mc^2$}{E=mc^2}`.

## 2. Engine & Package Compatibility Matrix

| Feature / Package | `pdflatex` | `xelatex` | `lualatex` | Notes |
|---|---|---|---|---|
| `inputenc[utf8]` + `fontenc[T1]` | Required / Standard | Avoid | Avoid | Native UTF-8 in Xe/LuaLaTeX |
| `fontspec`, `unicode-math`, `polyglossia` | Incompatible | Supported | Supported | Requires system/OpenType fonts |
| `xeCJK` | Incompatible | Supported | Incompatible | Use `luatexja` for LuaLaTeX |
| `ctex` / `ctexart` | Limited (`CJK`) | Preferred | Supported | Verify CJK fonts via `fc-list` |
| `microtype` | Full | Basic protrusion | Full | Check font expansion compatibility |
| `biblatex` + `biber` | Supported | Supported | Supported | Must run `biber`, not `bibtex` |
| `natbib` + `\bibliographystyle` | Supported | Supported | Supported | Must run `bibtex`, not `biber` |

## 3. Safe Preamble Load Order

1. `\PassOptionsToPackage{...}{...}` (only if class loads a package early, e.g., `xcolor`, `hyperref`).
2. `\documentclass[...]{...}`
3. Encoding/font packages (`inputenc`/`fontenc` for pdfLaTeX; `fontspec`/`xeCJK` for XeLaTeX).
4. Math packages (`amsmath`, `amssymb`, `amsthm`, `mathtools`, `bm`, `siunitx`).
5. Graphics, color, tables, floats (`graphicx`, `xcolor`, `booktabs`, `tabularx`, `longtable`, `multirow`, `caption`, `subcaption`, `float`).
6. Bibliography (`natbib` OR `biblatex`, never both).
7. `hyperref` (near the end of the preamble).
8. Post-`hyperref` packages (`cleveref`, `glossaries`, `hypcap`).
9. Custom macros (`\newcommand`), theorem declarations (`\newtheorem`), and metadata (`\title`, `\author`).
