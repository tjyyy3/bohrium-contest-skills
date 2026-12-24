# evidence-layered-discussion-drafter

A reusable scientific-writing Skill that prevents redundant defensive prose **during Discussion drafting** (Chinese & English). Starting strictly from provided research records (`evidence.json`, `evidence.md`, etc.) and a source-tagged outline (`outline.md`), it separates five epistemic lanes—established facts, genuine design boundaries & negative/power-scoped results, bounded mechanistic interpretations, unverified open questions, and future recommendations—through a mandatory 2-command offline inventory-and-audit workflow with reproducible provenance hashes.

## Installation & Usage

1. Mount or place this directory as the Skill package (`/skills/weekly-skill` in the Harbor DeepSeek Harness; entrypoint `SKILL.md`).
2. **Command 1 (Inspect & Inventory)** — resolve `material_base` safely (including descriptive strings such as `"相对此input.json"`), hash all loaded materials, classify `outline.md` items into five epistemic lanes, and save the inventory to `/app/work/evidence_inventory.json`:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/check_draft.py \
     --inspect <input.json> \
     --json /app/work/evidence_inventory.json
   ```
3. Read all raw materials in full and draft cohesive publication-ready Discussion prose directly to `/app/work/draft.txt` (without standalone `wc` word-count loops).
4. **Command 2 (Audit & Delivery Validation)** — audit grounding, boundary preservation, unverified-to-defect leaks, redundant defensive phrasing, scattered disclaimers, and delivery format, saving `/app/work/audit_report.json`:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/check_draft.py \
     --input <input.json> \
     --draft /app/work/draft.txt \
     --json /app/work/audit_report.json && \
   python3 -B -X utf8 /skills/weekly-skill/validate_output.py \
     --input <input.json> \
     --draft /app/work/draft.txt
   ```
5. In `natural_text` mode, return **only** the clean, directly editable Discussion prose from `/app/work/draft.txt` as the final response (no JSON wrapper, source table, self-assessment, audit log, inline epistemic tags, or word-count footer).

## Directory Structure

- `SKILL.md` — Primary Skill specification (YAML frontmatter, scope, mandatory 2-command Harbor workflow, five-lane epistemic protocol, single-location proportional Limitations discipline, red-line guards, and failure handling).
- `references/outline-status.md` — Bilingual (ZH/EN) epistemic classification guide (prefix/suffix tags, section headings, tables) and phrasing matrix.
- `references/defensive-patterns.md` — Taxonomy of 7 redundant defensive prose patterns vs. 5 legitimate scientific qualifications that must be preserved.
- `references/drafting-checklist.md` — Pre-delivery audit checklist (R1–R4 & S1–S4) and compact bilingual worked examples.
- `scripts/check_draft.py` — Offline stdlib-only bilingual inspector (`--inspect`) and advisory auditor (`--input` + `--draft`) with SHA-256 provenance hashing, descriptive `material_base` resolution, heading/table/tag outline parsing, proportion-to-percent number equivalence, JSON-safe citation extraction, categorized defensive-prose checks, scattered-limitation detection, and genuine boundary protection.
- `validate_output.py` — Offline stdlib-only delivery validator supporting `natural_text` and `json` modes (rejects empty drafts, JSON wrappers, fenced blocks, meta labels, inline epistemic tags, conversational preambles, and Markdown tables; treats word-count range as an editorial warning).
- `tests/run_self_tests.py` — Automated bilingual normal, adversarial, false-positive-protection, and package-hygiene self-test suite.
- `SUBMISSION.md` — Structured submission overview (`好任务` / `好作品` / `好效果`).
- `GITHUB_URL.txt` — Public GitHub link to this Skill directory.

## Local CLI Verification & Self-Tests

Run the full self-test suite (zero `__pycache__` created; `sys.dont_write_bytecode = True` is also enforced inside every Python script):
```bash
python -B -X utf8 tests/run_self_tests.py
```

Run the two-command workflow locally on any case:
```bash
python -B -X utf8 scripts/check_draft.py --inspect path/to/input.json --json work/evidence_inventory.json
python -B -X utf8 scripts/check_draft.py --input path/to/input.json --draft work/draft.txt --json work/audit_report.json
python -B -X utf8 validate_output.py --input path/to/input.json --draft work/draft.txt
```

## Dependencies, Limits & Reusability

- **Dependencies**: Python 3 standard library only; zero third-party packages; zero network access; zero credentials.
- **Reusability**: Case-agnostic across disciplines, multi-stage/multi-site study designs, and both Chinese and English manuscripts—simply supply a new `input.json` and its `materials/`.
- **Known Limits**: Lexical/regex checks in `scripts/check_draft.py` are advisory and complement—never replace—semantic verification against the primary research records (e.g., subtle paraphrase-based fact reversals or nuanced domain-specific causal leaps still require careful reading against `evidence.json`/`evidence.md`).
