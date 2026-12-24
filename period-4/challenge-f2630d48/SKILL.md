---
name: g04-text-fix-bilingual-layout
description: >
  Fix and re-typeset the text of a scientific figure without altering its data
  graphics — correct labels, numbers, units and symbols, and lay them out in
  Chinese, English or bilingual form. Use when a case supplies a figure plus the
  correct label text (or a Chinese/English pair for each label) and asks for an
  edited image, a label check, and a contract-valid result.json. Covers label
  accuracy, scientific-qualifier preservation, language-version conformance,
  legibility, and non-target graphics proof.
---

# G04 — Text correction and bilingual typesetting

## What this Skill is for

A published figure has wrong or cramped label text. The case gives you the
figure, the correct text for each label (often as a Chinese + English pair), and
the language the output must be in. You return the edited figure plus evidence
that the text is exactly right and nothing else moved.

The scientific content is fixed input. This Skill's job is to render it
faithfully, not to improve it.

## Non-negotiable rules

These are graded. Read them before touching the figure.

1. **Use the supplied text verbatim.** Never translate a term the case did not
   translate for you. Never decide that "退火温度" should become "annealing temp."
   If the case gives only one language, that is the only language.
2. **Never drop or shorten a scientific qualifier.** Units, temperatures,
   concentrations, sample sizes (`n = 24`), tolerances (`± 0.5 nm`), Greek
   letters, sub/superscripts and oxidation states all survive. `T = 300 K` may
   not become `T`. Shortening to fit is a scored failure, not a trade-off.
3. **Honour the required output language exactly.** Three values exist: `zh`,
   `en`, `bilingual`. A request written in Chinese does not mean the figure
   becomes Chinese. A bilingual label needs both lines, not a merged sentence.
   Do not add a language that was not requested. A label that is only a
   quantity (`n = 24, ± 0.5 nm`) is **language-neutral**: it is correct in every
   language mode and must not be translated to satisfy a check.
4. **Change only the listed labels.** Every arrow, curve, axis tick, panel border
   and logical relation stays as it was. No restyling, no "cleaner" look, no
   recolouring, no re-layout of panels.
5. **Say what you could not verify.** An honest partial result beats a confident
   wrong one. `result.json.uncertainty` is where that goes.

## Where things are when the platform runs this Skill

The runner copies this package to `/app/submission` and exposes it as a Skill at
`/skills/weekly-skill`. Paths to rely on:

| Path | What it is |
| --- | --- |
| `/input/case.json` | The case input: image, labels, language, contract. |
| `/input/task.md` | The task statement, including output requirements. |
| `/app/work` | Scratch directory for plans and verification records. |
| `/app/output` | Deliverable directory. |
| `/app/output/result.json` | Result metadata: `case_id` plus every field the case's `output_contract` names. |

Package limits: at most 50 UTF-8 text files, no file over 500 KB, no more than
2 MB in total, no symlinks. Only text formats may ship (`.md`, `.txt`, `.json`,
`.yml`, `.yaml`, `.toml`, `.csv`, `.tex`, `.py`, `.sh`, `.js`, `.html`, `.css`,
`.svg`, and an extension-less `LICENSE`); generated images belong in
`/app/output`, never in the package.

Budget for one run: 64 model requests, 900 s wall clock, and at most 16384 tokens
per response including reasoning. Plan and verify offline first — those steps cost
no model request — and spend the model calls on the render and at most a repair
pass.

## Procedure

Run from the package root. `CASE` is the path to the case's `case.json` and
`OUT` a working directory such as `/app/work`; `result.json` goes to
`/app/output/result.json`.

### 1. Read the case before planning

Open `CASE` and identify: `case_id`, `source_image`, `image_size`,
`output_language`, each target label's `id` + `box` + supplied text, the
protected non-target elements, and the `output_contract` field list. If a field
is absent, note it — do not fill it with a guess. See
`references/troubleshooting.md` for the missing-input branches.

### 2. Plan the geometry deterministically

```
python scripts/plan_layout.py "$CASE" -o "$OUT/plan.json"
```

This computes line wrapping, font size, per-line pixel coordinates and overflow
for every label. It never translates, never abbreviates and never shrinks below
`font_min`; when the text genuinely does not fit it reports `fits: false` and a
`suggested_box` for you to enlarge. Treat `suggested_box` as the instruction: make
room, do not cut text.

Emit the image-model instruction block with the same script:

```
python scripts/plan_layout.py "$CASE" -o "$OUT/plan.json" --prompt-block
```

`--prompt-block` prints only the instruction block on stdout (the plan is still
written to `$OUT/plan.json`), so it can be pasted straight into the image call.

### 3. Verify the plan before spending a render

```
python scripts/verify_labels.py --request "$CASE" --plan "$OUT/plan.json" \
    -o "$OUT/verification.json"
```

This checks the planned strings against the supplied ones: exact characters
(`C1`), retained scientific qualifiers (`C2`), required language version (`C3`),
absence of truncation (`C4`), scope limited to target labels (`C5`), and
confirmation of protected non-target elements (`C6`). Exit code 0 means
admissible; anything else names the defect. Fix the plan, not the check.

In this mode the record says `"text_source": "planned"` — it is evidence about the
plan, not yet about the picture.

### 4. Render with the image model

Paste the `--prompt-block` output into your image-edit call using the wrapper in
`references/prompt-recipes.md` that matches the language mode. Keep the model
output at `plan.canvas` dimensions — a size change invalidates every coordinate.

### 5. Verify what was actually rendered, then write `result.json`

Read the label text back out of the produced image (your vision pass over the
render, an OCR pass, or a transcript you type from inspecting it) and store it as
a JSON object mapping each target label `id` to the text you can see there:

```json
{"panel-a-xaxis": "时间 (s)\nTime (s)", "panel-b-legend": "退火温度 T = 300 K\nAnnealing temperature T = 300 K"}
```

Then re-run verification against that transcript:

```
python scripts/verify_labels.py --request "$CASE" --plan "$OUT/plan.json" \
    --rendered "$OUT/rendered_text.json" -o "$OUT/verification.json"
```

The record now says `"text_source": "rendered"` and each check's `detail` quotes
the rendered text. A label missing from the transcript fails `C0` instead of
being skipped, so an unverified label cannot pass silently. If this run fails
while the planned run passed, the render is at fault: re-render, do not edit the
plan.

Write the result metadata:

```
python scripts/make_result.py --case "$CASE" --plan "$OUT/plan.json" \
    --verification "$OUT/verification.json" --image "$OUT/edited.png" \
    --model "<model actually used>" -o /app/output/result.json
```

`-o` and `--out` are interchangeable. `make_result.py` reads the field names from
the case's own `output_contract`, keeps genuinely unknown fields as `null`, and
records them in `uncertainty` rather than inventing values. `status` is
`completed` only when an image path and a verification record with no failures are
both present; otherwise it is `partial`. Then validate:

```
python scripts/check_contract.py --case "$CASE" --result /app/output/result.json
```

`RESULT: VALID` is the gate. Do not report done before it.

### 6. Self-check the package you are submitting

```
python scripts/selfcheck.py
```

Enforces the submission limits (file count, per-file size, total size, allowed
extensions, symlinks) and scans for credentials and host paths.

## Scripts

| Script | Purpose |
| --- | --- |
| `scripts/plan_layout.py` | Deterministic label geometry: wrapping, font size, per-line coordinates, overlap detection, overflow, `--prompt-block`. |
| `scripts/verify_labels.py` | Named checks `C1`–`C6`, against the plan or (`--rendered`) against the text seen in the render. |
| `scripts/make_result.py` | Contract-driven `result.json` writer; preserves unknown fields as null. |
| `scripts/check_contract.py` | Validates `result.json` against the case contract. |
| `scripts/selfcheck.py` | Package-level limits, frontmatter, sections, secret scan. |
| `examples/run_example.py` | Offline end-to-end exercise on the bundled synthetic case. |
| `examples/test_layout.py` | Proves the planner invariants: no truncation, no ellipsis, font floor, language selection, qualifier extraction, byte-stable output. |
| `examples/test_negative.py` | Proves the verifier catches dropped units, language switches, truncation, scope creep. |
| `examples/test_contract.py` | Proves `result.json` field names follow the case's own contract in every layout it uses. |
| `examples/test_rendered.py` | Proves the post-render path discriminates: a faithful transcript passes, a dropped unit in the render fails, an untranscribed label fails rather than being skipped. |

All scripts are Python 3.9+ standard library only — no third-party imports, so
they run in a bare container. Every script takes `-h`.

## Why the checks are explicit

A prose rule ("keep the units") cannot be evaluated and cannot be shown to a
reviewer. Each graded dimension therefore has a check id, a pass/fail, and a
`detail` string quoting the actual text. `examples/test_negative.py` demonstrates
the checks are not vacuous: it mutates a known-good plan into seven failure modes
and asserts each one is caught. `examples/test_layout.py` covers the planner side
(17 assertions), and `examples/test_rendered.py` covers the post-render side, so
the evidence trail runs from "the plan is right" to "the delivered picture is
right". `examples/test_contract.py` does the same for the output contract: it
feeds five different `output_contract` layouts and asserts the declared field
names survive into `result.json` instead of being renamed or dropped.

## References

- `references/checklist.md` — graded dimension to check id mapping, and what
  fails each one.
- `references/prompt-recipes.md` — image-model wrappers, repair pass, response
  handling.
- `references/troubleshooting.md` — missing inputs, fit failures, honest
  degradation, budget management.
- `schemas/` — JSON Schema for the request, plan, verification record and
  `result.json`.
