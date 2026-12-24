# Minimal Illustrative Example (`examples/`)

> **Notice:** These files are **illustrative minimal examples** created solely to demonstrate the Skill's CLI interface, version/duplicate handling, and output schema. They are **not** official competition test cases or formal benchmark outputs.

## Included Sample Inputs (`examples/sample_library/`)
1. `download_final_v2.md` — Published journal article (Version of Record) with DOI, authors, journal, and abstract.
2. `download_final_v2_copy.md` — Exact byte-for-byte duplicate of `download_final_v2.md` (tests SHA-256 deduplication).
3. `arxiv_2403_09123v1.md` — Earlier arXiv preprint version of the same paper (tests preprint vs. published VoR distinction).
4. `SI_tables.csv` — Supplementary numerical table belonging to the paper (tests linked companion preservation).
5. `version_notes.txt` — Administrative version note documenting the alias/supersession relationship.
6. `refs.bib` — BibTeX bibliography file.

## Reproducing the Example Locally
```bash
python -B -X utf8 scripts/classify_organize.py \
  --input-dir examples/sample_library \
  --out-dir _demo_out

python -B -X utf8 scripts/apply_plan.py \
  --plan _demo_out/result.json \
  --source-dir examples/sample_library \
  --target-dir _demo_out/organized_library \
  --mode copy

python -B -X utf8 scripts/validate_output.py \
  --result _demo_out/result.json \
  --input-dir examples/sample_library \
  --organized-dir _demo_out/organized_library
```
