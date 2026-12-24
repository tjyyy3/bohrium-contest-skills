# Template Adaptation, Math, Table & Citation Checklists

Use this guide when migrating manuscripts into journal/conference/thesis templates, formatting mathematics and tables, or auditing citations and facts.

## 1. Common Academic Templates & Mandatory Elements

| Template Class | Typical Layout | Mandatory Metadata / Macros | Common Pitfalls |
|---|---|---|---|
| `IEEEtran` | 2-column (`journal`/`conference`) | `\title`, `\author`, `\maketitle`, `abstract`, `IEEEkeywords`, `\bibliographystyle{IEEEtran}` | Do not load `geometry` or `caption` (breaks IEEE spacing); use `table*`/`figure*` for full-width floats; `\cite` works natively (`cite` pkg optional, avoid `natbib` unless `numbers`). |
| `elsarticle` | 1- or 2-column (`preprint`/`review`/`5p`) | `frontmatter`, `\title`, `\author`, `\affiliation`, `abstract`, `keyword` | Loads `natbib` internally — never reload `natbib` with conflicting options; use `elsarticle-num` or `elsarticle-harv`. |
| `acmart` | 2-column (`sigconf`/`manuscript`) | `\title`, `\author`, `\affiliation`, `abstract`, `\keywords`, `\maketitle` | Loads `xcolor`, `hyperref`, `booktabs`, `graphicx`, `natbib` internally — reloading causes `Option clash`. Requires CCS concepts for camera-ready. |
| `revtex4-2` | 2-column (`aps`, `prl`/`pra`/`pre`) | `\title`, `\author`, `\affiliation`, `abstract`, `\maketitle` | Use `ruledtabular` inside `table`; avoid `caption`/`subcaption` (conflicts with RevTeX captions); `widetext` for full-width equations. |
| `llncs` | 1-column Springer LNCS | `\title`, `\author`, `\institute`, `\maketitle`, `abstract`, `\keywords` | Load `amsmath` cleanly; avoid overriding margins; use `\bibliographystyle{splncs04}`. |
| `ctexart` / `ctexbook` | Chinese / bilingual | `\title`, `\author`, `\maketitle` | Compile with `xelatex`; check installed CJK fonts via `env_probe.py`; avoid `inputenc`/`fontenc`. |

## 2. Mathematics Quality Checklist

- [ ] **Alignment**: Multi-line equations use `align` / `gather` / `multline` / `split` (`amsmath`), never obsolete `eqnarray`.
- [ ] **Numbering**: Every cross-referenced equation has `\label{eq:...}` and is cited consistently via `\eqref{eq:...}` or `Eq.~(\ref{eq:...})`. No trailing `\\` before `\end{align}`.
- [ ] **Typography**:
  - Scalar variables italic (`$x$`, `$T$`); vectors/matrices consistently bold (`\mathbf{x}` or `\bm{x}`).
  - Multi-letter operators upright (`\sin`, `\cos`, `\log`, `\exp`, `\max`, `\min`, `\operatorname{Re}`, `\mathrm{d}x`).
  - Descriptive subscripts upright (`T_{\mathrm{max}}`, `E_{\mathrm{bind}}`), index subscripts italic (`x_i`, `a_{ij}`).
  - Physical units upright with thin space (`\qty{298}{\kelvin}` via `siunitx` or `298\,\mathrm{K}`).
- [ ] **Semantic Consistency**: Every symbol introduced in an equation matches its definition, units, and indices in the surrounding prose and tables.

## 3. Tables & Floats Quality Checklist

- [ ] **Three-line style**: Use `booktabs` (`\toprule`, `\midrule`, `\bottomrule`) with NO vertical rules (`|`).
- [ ] **Width without blind scaling**: Avoid `\resizebox{\textwidth}{!}{...}` or `\scalebox` to hide wide tables. Instead:
  - Use `tabularx{\linewidth}{l X ...}` or `p{...}` for wrapping text columns.
  - Abbreviate verbose column headers and explain abbreviations in table notes (`threeparttable`).
  - Adjust `\setlength{\tabcolsep}{4pt}` or use `\small` / `\footnotesize` if template permits.
  - Span two columns with `table*` in two-column layouts, or use `longtable` for multi-page tables.
- [ ] **Numeric fidelity**: Every numeric value in a table MUST match the source data exactly (no silent rounding, dropped signs, or swapped columns). Verify with `scripts/source_diff_tracker.py`.
- [ ] **Captions & Labels**: Table captions go *above* the table body; figure captions go *below* the figure graphic; `\label{...}` ALWAYS follows `\caption{...}`.

## 4. Bibliography & Cross-Reference Checklist

- [ ] **Single citation system**: Either classic BibTeX (`\bibliographystyle` + `\bibliography` + `bibtex`) OR `biblatex` (`\addbibresource` + `\printbibliography` + `biber`). Never mix.
- [ ] **Zero unresolved keys**: Every `\cite{...}` resolves to a verified `.bib` entry; every `\ref`/`\eqref`/`\autoref`/`\cref` resolves to a unique `\label{...}`.
- [ ] **No fabricated references**: Never invent DOIs, page numbers, authors, or BibTeX entries not present in the case materials. If a citation in the draft lacks bibliographic metadata in `/input`, flag it explicitly under `uncertainty` / `needs_human_review`.
- [ ] **Multi-pass convergence**: After bibliography generation, run at least 2 LaTeX passes until `.aux` stabilizes and logs report zero `undefined` and zero `Rerun` warnings.
