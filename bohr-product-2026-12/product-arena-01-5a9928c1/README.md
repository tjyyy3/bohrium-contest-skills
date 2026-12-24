# Scientific Paper Translation Skill (`product-arena-01-5a9928c1`)

A self-contained, offline-verifiable Agent Skill for faithful, traceable scientific paper translation covering **terminology locking**, **cross-page structure-aware segmentation**, **protected formula/citation masking**, **paragraph & sentence bilingual alignment**, **multi-axis deterministic QA auditing**, and **Harbor `output_contract` validation**.

## Runtime & Dependencies

- **Python**: Python 3.10+ (tested on Python 3.12).
- **Core dependencies**: **Python standard library only** (`json`, `re`, `pathlib`, `argparse`, `collections`, `math`, `shutil`, `subprocess`, `tempfile`). Works 100% offline with zero external packages required.
- **Optional runtime PDF/OCR tools** (automatically detected and used when present in the Harbor container; gracefully bypassed otherwise):
  - `fitz` (PyMuPDF) for two-column reading-order extraction
  - `pypdf` / `PyPDF2` or `pdftotext` (`pdf-text-tool`)
  - `pdftoppm` (`pdf-render-tool`) + `tesseract` (`ocr-tool`) for scanned PDF pages lacking a usable text layer

## Quickstart CLI

Run all commands with `python -B -X utf8` (UTF-8 encoding, no `.pyc` / `__pycache__`):

```bash
# 1. Inspect Harbor /input directory & case.json output_contract
python -B -X utf8 scripts/pipeline.py inspect --input-dir /input --out /app/work/case_inspection.json

# 2. Extract, segment, build glossary draft, and generate translation packets
python -B -X utf8 scripts/pipeline.py prepare \
  --input examples/sample_input.md \
  --work-dir /app/work \
  --glossary examples/sample_glossary.json

# 3. After locking glossary_locked.json, re-packetize with locked active terms
python -B -X utf8 scripts/glossary_engine.py packetize \
  --segments /app/work/segments.json \
  --glossary /app/work/glossary_locked.json \
  --out /app/work/translation_packets.json

# 4. After translating packets into /app/work/translations.json, assemble, audit, render & validate
python -B -X utf8 scripts/pipeline.py finalize \
  --segments /app/work/segments.json \
  --translations /app/work/translations.json \
  --glossary /app/work/glossary_locked.json \
  --output-dir /app/output \
  --case-json /input/case.json
```

## Offline Self-Test Suite

```bash
python -B -X utf8 tests/run_self_tests.py
```

Covers normal end-to-end CLI execution, formula/citation masking & mutation detection, cross-page hyphenation & paragraph stitching, bilingual mixed-language inputs, baseline-failure vs. Skill-repair ablation, corrupted/unreadable/dishonest-status exception handling, empty/missing inputs, dynamic `case.json` `output_contract` validation, and package hygiene verification.

## Directory Map

- `SKILL.md` — Primary Agent Skill instructions & execution contract
- `SUBMISSION.md` — Competition submission overview (`好任务` / `好作品` / `好效果`)
- `scripts/` — Pure-Python pipeline modules (`common.py`, `ingest_segment.py`, `glossary_engine.py`, `align_render.py`, `qa_audit.py`, `validate_contract.py`, `pipeline.py`)
- `references/` — Standards for Harbor runtime pacing, translation fidelity, uncertainty/exceptions, and glossary schema
- `templates/` — Starter cross-disciplinary glossary and reference `result.json` template
- `examples/` — Synthetic minimal illustrative input/glossary/output (labeled explicitly as illustrative examples)
- `tests/` — Offline self-test & deterministic ablation suite
