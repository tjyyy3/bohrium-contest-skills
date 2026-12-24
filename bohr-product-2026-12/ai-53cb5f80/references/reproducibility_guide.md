# Standalone Reuse & Reproducibility Guide (M02 / S3 / S4)

## 1. Dependencies & Runtime Environment

- **Runtime**: Python 3.9+ standard library only (`zipfile`, `xml.etree.ElementTree`, `json`, `re`, `hashlib`, `pathlib`, `argparse`).
- **Network**: Fully offline; zero external network requests or third-party packages required.
- **Bytecode Hygiene**: Always run with `python3 -B` (scripts also set `sys.dont_write_bytecode = True`).
- **Model & Randomness Settings**: Model version, temperature, and seed are controlled by the calling harness (e.g., Harbor DeepSeek Harness). `validate_output.py` records `MODEL_NAME` / `OPENAI_MODEL` / `RANDOM_SEED` environment metadata (or `"runtime_harness_managed"`) inside `/app/work/run_record.json`.

## 2. Package Layout & Responsibility Split

| Path | Role |
|---|---|
| `SKILL.md` | Entry instruction, mandatory 2-command workflow, 5-gate contextual rubric, and severe-harm guard. |
| `SUBMISSION.md` | Competition overview covering `好任务`, `好作品`, and `好效果`. |
| `GITHUB_URL.txt` | Public GitHub repository link to this Skill package. |
| `config/judgment_config.json` | Configurable genre profiles, protected academic functions, advisory surface-feature patterns, `.docx` highlight/shading thresholds, and validation guards. |
| `scripts/docx_parser.py` | Pure-stdlib OOXML parser for paragraphs, tables, merged highlights/yellow shading, native Word comments, and SHA-256 verification. |
| `scripts/extract_case.py` | Step 1 CLI: resolves input case & common files, folds `candidate_groups`, extracts local and cross-section context, writes `context_packet.json`, `context_brief.md`, and `judgment_template.json`. |
| `scripts/validate_output.py` | Step 2 CLI: validates candidate coverage, binary verdicts, verbatim quote grounding, anti-rewrite & severe-harm guards, dynamic `output_contract`, and emits `result.json` + `run_record.json`. |
| `tests/run_self_tests.py` | Offline self-test suite with dynamically generated `.docx` fixtures covering normal, grouped, cross-section, malformed, adversarial, dynamic-contract, and Harbor preflight hygiene checks. |

## 3. Standalone Invocation (New Cases / Custom Genres)

To run on a new case outside Harbor:

```bash
python3 -B scripts/extract_case.py \
  --input /path/to/case/input.json \
  --work-dir /path/to/work \
  --config config/judgment_config.json
```

Optional overrides:
- `--docx /path/to/manuscript.docx` (or `.txt`/`.md` fallback) if the manuscript path is not relative to `input.json`.
- Custom `genre_profiles`, `protected_academic_functions`, or `surface_feature_patterns` can be added directly in `config/judgment_config.json` without editing code.

After filling `/path/to/work/draft_judgments.json`:

```bash
python3 -B scripts/validate_output.py \
  --context /path/to/work/context_packet.json \
  --judgments /path/to/work/draft_judgments.json \
  --output /path/to/output/result.json \
  --work-dir /path/to/work
```

## 4. M02 Execution Record & Status Definitions

Every successful validation writes `/app/work/run_record.json` linking:
- Frozen input path, expected vs actual `.docx` SHA-256, and `sha256_verified` boolean.
- Skill name, config schema version, Python version, and harness model/seed env tags.
- Paths to `context_packet.json`, `draft_judgments.json`, and `result.json`.
- Validation counts (`candidate_count`, `revise_count`, `keep_count`, `verified_quotes_count`, `warnings`).

Status semantics in `result.json`:
- `success` (`成功`): Material parsed cleanly, all expected candidates judged and validated with verified verbatim evidence.
- `partial` (`部分完成`): Material parsed, but one or more non-fatal gaps occurred (e.g., unresolved `candidate_groups` anchor or missing common instruction file) and are explicitly logged in `uncertainties`.
- `unable_to_judge` (`无法判断`): Material readable, but zero candidates could be located or critical context is absent; no candidates fabricated.
- `failed` (`失败`): Input JSON or `.docx` missing/corrupt; zero fabricated judgments, exact error recorded in `status_reason` and `uncertainties`.
