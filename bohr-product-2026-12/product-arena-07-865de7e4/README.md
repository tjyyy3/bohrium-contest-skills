# LaTeX Authoring & Compilation Skill (`product-arena-07-865de7e4`)

A self-contained, offline-verifiable scientific Skill for **LaTeX 写作与编译** (LaTeX Authoring, Template Adaptation, Static Linting, Deterministic Log Diagnosis, Multi-Pass Reproducible Compilation, and Fact-Preservation Auditing).

## Directory Structure

```text
product-arena-07-865de7e4/
├── SKILL.md                             # Agent-facing Skill SOP (YAML frontmatter + 5-phase workflow)
├── SUBMISSION.md                        # Challenge submission overview (好任务 / 好作品 / 好效果)
├── README.md                            # This guide
├── references/
│   ├── latex_error_taxonomy.md          # Root-cause vs cascade taxonomy, engine matrix, safe preamble order
│   ├── template_adaptation_guide.md     # IEEEtran/elsarticle/acmart/revtex/llncs/ctex, math/table/bib checklists
│   └── harbor_output_contract.md        # Harbor /input -> /app/work -> /app/output & budget contract
├── scripts/
│   ├── __init__.py
│   ├── env_probe.py                     # Probes TeX engines, kpsewhich classes/packages, fc-list fonts, PDF tools
│   ├── latex_lint.py                    # Multi-file static LaTeX & BibTeX linter
│   ├── log_diagnoser.py                 # TeX .log & .blg parser with root-cause vs cascade separation
│   ├── build_runner.py                  # Multi-pass build runner with hash convergence & offline fallback
│   ├── source_diff_tracker.py           # Unified diff + numeric/label/citation preservation auditor
│   ├── validate_result.py               # Dynamic Harbor output_contract validator + package hygiene gate
│   └── latex_workflow.py                # Unified single-command pipeline (`preflight`, `build`, `audit`, `validate`)
├── examples/
│   ├── sample_case_input/               # Clearly marked synthetic defective input example
│   └── sample_expected_output/          # Clearly marked synthetic fixed output & manifest examples
└── tests/
    └── run_self_tests.py                # Offline + optional real-TeX verification suite
```

## Dependencies & Runtime Requirements

- **Required**: Python 3.10+ standard library only (zero third-party `pip` packages required).
- **Optional (auto-detected by `env_probe.py`)**:
  - TeX compilation: `pdflatex`, `xelatex`, `lualatex`, `bibtex`, `biber`, `latexmk`, `kpsewhich` (TeX Live / TinyTeX / MiKTeX).
  - Font inspection: `fc-list`.
  - PDF/PNG visual inspection: `pdfinfo`, `pdftoppm`, `pdftotext`, or Python `fitz` (PyMuPDF).
- All scripts degrade gracefully when optional TeX or PDF binaries are absent — reporting exact `environment_gaps` instead of fabricating build states.

## Quickstart CLI Examples

Run with `python -B -X utf8` (disables `.pyc` / `__pycache__` writes and enforces UTF-8):

```bash
# 1. Preflight environment probe + multi-file static lint
python -B -X utf8 scripts/latex_workflow.py preflight \
  --tex examples/sample_case_input/main.tex

# 2. Multi-pass build + log diagnosis (add --dry-run when no TeX engine is installed)
python -B -X utf8 scripts/latex_workflow.py build \
  --tex examples/sample_expected_output/main_fixed.tex \
  --work /tmp/latex_build_demo \
  --manifest /tmp/latex_build_demo/build_manifest.json

# 3. Diff + scientific fact-preservation audit
python -B -X utf8 scripts/latex_workflow.py audit \
  --orig examples/sample_case_input/main.tex \
  --edited examples/sample_expected_output/main_fixed.tex \
  --tex examples/sample_expected_output/main_fixed.tex

# 4. Validate Harbor result.json against dynamic case.json output_contract
python -B -X utf8 scripts/latex_workflow.py validate \
  --case examples/sample_case_input/case.json \
  --result examples/sample_expected_output/result_example.json \
  --output-dir examples/sample_expected_output

# 5. Run full self-test suite + package hygiene check
python -B -X utf8 tests/run_self_tests.py
```

## Scope & Known Limitations

- Static linting uses structural brace/environment/token parsing rather than executing arbitrary TeX macro expansion (`\def`/`\expandafter` metaprogramming); dynamic compiler verification via `build_runner.py` remains the source of truth when a TeX engine is installed.
- Visual inspection of rendered pages requires `pdftoppm` or PyMuPDF (`fitz`); when unavailable, layout auditing relies on TeX `.log` `Overfull \hbox`/`\vbox` and `Float too large` warnings and explicitly flags the preview gap.
- Formal benchmark scores on the 3 hidden competition cases are evaluated solely by the platform harness; bundled `examples/` files are strictly synthetic illustrations.
