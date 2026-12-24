# evidence-layered-discussion-drafter

A reusable scientific-writing Skill that prevents redundant defensive prose **during Discussion drafting** (Chinese & English). Starting strictly from provided research records (`evidence.json`, `evidence.md`, etc.) and a source-tagged outline (`outline.md`), it separates five epistemic lanes—established facts, genuine design boundaries & negative/power-scoped results, bounded mechanistic interpretations, unverified open questions, and future recommendations—so that legitimate scientific boundaries are preserved once, concretely, and proportionally while pre-emptive apologies, throat-clearing meta-commentary, scattered disclaimers, and unverified-to-defect inflation never enter the draft.

## Installation & Usage

1. Place this directory as the Skill package (mounted at `/skills/weekly-skill` in the Harbor DeepSeek Harness; entrypoint `SKILL.md`).
2. At runtime, read `/input/case.json` or `input.json` (plus `/input/task.md` if present) and load every file listed in `materials[]` (safely resolving descriptive `material_base` strings such as `"相对此input.json"` to the `input.json` directory).
3. Follow `SKILL.md` to build a silent evidence ledger, plan a 3–4 paragraph Discussion arc, draft directly into publication-ready prose, and execute the pre-delivery red-line audit.
4. In `natural_text` mode, deliver **only** the clean, directly editable Discussion prose (no JSON wrapper, source table, self-assessment, inline epistemic tags, or word-count footer).

## Directory Structure

- `SKILL.md` — Primary Skill specification (YAML frontmatter, scope, five-lane epistemic protocol, single-location proportional Limitations discipline, drafting workflow, red-line guards, and failure handling).
- `references/outline-status.md` — Bilingual (ZH/EN) epistemic classification guide and phrasing matrix.
- `references/defensive-patterns.md` — Taxonomy of 7 redundant defensive prose patterns vs. 5 legitimate scientific qualifications that must be preserved.
- `references/drafting-checklist.md` — Pre-delivery audit checklist (R1–R4 & S1–S4) and compact bilingual worked examples.
- `scripts/check_draft.py` — Offline stdlib-only bilingual advisory auditor (resolves descriptive `material_base`, checks outline coverage, unverified-to-defect leaks, categorized defensive prose, scattered limitations across paragraphs, quantitative number & citation grounding, genuine boundary preservation, and meta-tag leakage).
- `validate_output.py` — Offline stdlib-only delivery validator supporting `natural_text` and `json` modes (rejects empty drafts, JSON wrappers, fenced blocks, meta labels, inline epistemic tags, conversational preambles, and Markdown tables; treats word-count range as an editorial warning).
- `tests/run_self_tests.py` — Automated bilingual normal, adversarial, and package-hygiene self-test suite.
- `SUBMISSION.md` — Structured submission overview (`好任务` / `好作品` / `好效果`).
- `GITHUB_URL.txt` — Public GitHub link to this Skill directory.

## Local CLI Verification & Self-Tests

Run the full self-test suite (without writing `__pycache__`):
```bash
python -B -X utf8 tests/run_self_tests.py
```

Run the advisory auditor on any case & draft:
```bash
python -B -X utf8 scripts/check_draft.py --input path/to/input.json --draft path/to/draft.txt --json report.json
```

Validate delivery format before submission:
```bash
python -B -X utf8 validate_output.py --input path/to/input.json --draft path/to/draft.txt
```

## Dependencies, Limits & Reusability

- **Dependencies**: Python 3 standard library only; zero third-party packages; zero network access; zero credentials.
- **Reusability**: Case-agnostic across disciplines, multi-stage/multi-site study designs, and both Chinese and English manuscripts—simply supply a new `input.json` and its `materials/`.
- **Known Limits**: Lexical/regex checks in `scripts/check_draft.py` are advisory and complement—never replace—semantic verification against the primary research records (e.g., subtle paraphrase-based fact reversals or nuanced domain-specific causal leaps still require careful reading against `evidence.json`/`evidence.md`).
