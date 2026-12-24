# Scientific Introduction & Related Work Writer (`product-arena-04-4b82ad21`)

A verifiable, script-backed Skill for drafting, revising, and auditing academic **Introduction and Related Work** sections under strict source provenance (`立得住 · 分得清 · 说得实 · 对得上`).

## Requirements & Dependencies
- **Python**: `3.10+` using **standard library only** (zero third-party runtime dependencies required).
- **Optional external tools** (automatically detected in Harbor if `.pdf` inputs are provided): `pymupdf` (`fitz`), `pypdf`, or `pdftotext`. `.docx` files are parsed natively with Python's `zipfile` + `xml.etree.ElementTree`.
- Always run Python scripts with `python -B -X utf8` to ensure UTF-8 I/O and prevent `__pycache__` generation.

## Supported Scope
- **Disciplines**: Broad STEM and computational/experimental sciences (materials, catalysis, AI/ML, physics, chemistry, biology, engineering).
- **Languages**: Chinese (`zh`), English (`en`), and bilingual (`bilingual`).
- **Citation Styles**: `ieee` (`[1]`), `author_year` (`(Smith et al., 2023)`), `nature` (`[1]`), `latex` (`\cite{key}`), `gb7714` (`[1]`), plus explicit `[UNKNOWN_CITATION_STYLE]` fallback.
- **Input Formats**: `.bib`, `.ris`, `.json`, `.csv`, `.tex`, `.md`, `.txt`, `.docx`, `.pdf`.

## CLI Commands
```bash
python -B -X utf8 scripts/pipeline.py inspect   --input-dir <dir> --work-dir <work>
python -B -X utf8 scripts/pipeline.py ingest    --input-dir <dir> --work-dir <work>
python -B -X utf8 scripts/pipeline.py blueprint --work-dir <work> [--overrides <json>]
python -B -X utf8 scripts/pipeline.py render    --work-dir <work> --draft <draft.json> [--style <style>]
python -B -X utf8 scripts/pipeline.py audit     --work-dir <work>
python -B -X utf8 scripts/pipeline.py finalize  --work-dir <work> --output-dir <out> [--case-json <case.json>] [--draft <draft.json>]
python -B -X utf8 scripts/pipeline.py validate  --output-dir <out> [--case-json <case.json>]
```

## Offline Self-Tests
```bash
python -B -X utf8 tests/run_self_tests.py
```

## Limitations & Maintenance
- Does not fabricate missing bibliography metadata, DOIs, or unreadable scanned PDF text layers; missing/conflicting inputs are surfaced explicitly in `uncertainty` and `review_checklist.md`.
- Cliché, chronological-listing, and overclaiming checks rely on configurable regex rules in `config/writing_rules.json` and should be paired with human review for nuanced rhetorical cases.
- License: Package authored for Bohrium Playground (`product-arena-04-4b82ad21`).
