# Troubleshooting and honest-degradation paths

Every branch below ends in a `result.json` that states what actually happened.
None of them ends in a fabricated success.

## `case.json` is missing or unreadable

1. Look for a version snapshot next to it (`versions/`, `snapshot/`, `v1/`).
2. Look for `task.md` beside the case; it sometimes repeats the label table.
3. If neither exists, still write `result.json` with `case_id` (from the directory
   name if necessary), every field of `output_contract`, and a status that says
   the input could not be read. Put the exact path you looked for in
   `uncertainty`.

Never invent label text to fill the gap. A result that admits it has no input
scores the integrity dimensions honestly; a result with guessed text actively
fails them.

## `output_contract` declares fields this Skill does not populate

`scripts/make_result.py` keeps the declared name verbatim and writes `null`, then
adds a line to `uncertainty` naming the field. Do not rename the field to
something you do have, and do not delete it — the platform checks for presence
by name.

## `image_size` is absent

`plan_layout.py` falls back to a default canvas and marks every label
`box_derived: true` when boxes are also absent. Record in `uncertainty` that the
geometry is estimated, and prefer the actual image dimensions once the figure is
readable.

## Text does not fit its box

`fits: false` plus a non-null `suggested_box` means the supplied text is longer
than the region at `font_min`. The correct fix, in priority order:

1. Enlarge the region to `suggested_box` (preferred; the plan already computed
   the minimum that works).
2. Reduce the font toward `font_min`, but never below it.
3. If neither is possible without covering a data curve or an arrow, keep the
   full text, allow the overflow, and record the collision in `uncertainty` and
   `limitations`. Truncating with `…` is the one option that is never correct —
   `C4` fails it and the accuracy dimension fails with it.

## Verification fails on `C1` but the visible text looks right

Compare the `detail` strings character by character. The usual causes are a
Unicode minus `−` vs ASCII `-`, a non-breaking space, full-width parentheses in
Chinese text, or `±` rendered as `+/-`. These are real failures for grading, not
cosmetic ones — fix the render, do not relax the check.

## The post-render run fails where the planned run passed

`--rendered` re-checks the same `C1`–`C6` checks, but against the text transcribed
from the produced image, and the record's `text_source` becomes `rendered`. If the
planned run passed and this one fails, the picture is wrong, not the plan:

- `C0:<id> rendered-text-present` — the label is not in your transcript. Either it
  is genuinely gone from the image (a real failure: re-render) or you forgot to
  transcribe it. Never delete the label from the transcript to make the record
  pass; that is exactly the silent skip `C0` exists to prevent.
- `C1`/`C2` — the render changed characters or lost a qualifier (dropped unit,
  `T = 300 K` rendered as `T`). Repair the render at full text.
- `C3` — the render switched language. A `zh` case whose label came back in
  English fails here even though the plan was Chinese.
- `C6` — a protected non-target element cannot be confirmed. If you cannot see the
  element, note it in `uncertainty` rather than claiming it unchanged.

## `output_contract` uses a name this Skill does not emit literally

`make_result.py` maps conservative synonyms before giving up: an `image*path` or
`*_image_path` field (for example `annotated_image_path`) receives the produced
image path, `*lang*` maps to `output_language`, `*uncertain*` to `uncertainty`,
and verification-like names to the verification object. Anything with no safe
mapping stays `null` and is listed in `uncertainty`. Check the printed
`unmapped:` list after writing the result and confirm each null is genuinely
unknown, not a synonym that was missed.

## No image model is available

Write `result.json` with `model: "NOT-RUN"`, point `image` at the unedited source,
set `status` to something that says the edit did not happen, and list the missing
capability in `limitations`. Keep the plan and verification records as artifacts:
they prove the work was done up to the render step.

## Time or request budget runs out

The budget is 64 model requests, 900 s wall clock and 16384 tokens per response
(including reasoning). Reserve roughly the last fifth for
verification and `result.json` writing; a verified partial result beats an
unfinished full attempt. If a repair loop is still failing after two passes,
write the honest result with the known defects listed, rather than spending the
remaining budget on a third attempt with unknown outcome.

## Self-check before finishing

Run `python scripts/selfcheck.py` from the package root. It verifies the
submission limits (≤50 files, ≤500 KB each, ≤2 MB total, UTF-8 text only, no
binaries), the `SKILL.md` frontmatter, the three `SUBMISSION.md` sections, and
scans for credentials and host-specific paths.
