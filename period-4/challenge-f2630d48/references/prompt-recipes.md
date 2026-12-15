# Prompt recipes for the image model

`scripts/plan_layout.py --prompt-block` emits the authoritative instruction block
for a planned case. Paste it into your image-edit call and add only the wrapper
the model's API needs. The recipes below are wrappers, not replacements.

## Why the prompt is this literal

An image model will happily "improve" a scientific figure: translate a legend
into the language of the surrounding request, drop `± 0.5 nm` because it looks
cluttered, shorten `Annealing temperature` to fit, or redraw an arrow slightly
straighter. Each of those is a scored failure. The prompt therefore states the
exact characters, the exact region, and the exact set of things that may not
move — and repeats the prohibition, because a single instruction at the top is
routinely ignored by the render stage.

## Wrapper: single-language rewrite

```
Using the supplied figure, produce an edited version that changes ONLY the
listed label regions and leaves every other pixel-equivalent element intact.

<paste the --prompt-block output here>

Additional constraints:
- Do not add a caption, watermark, border or legend that is not in the source.
- Do not change the canvas size or crop.
- Do not restyle the surrounding panels.
Return only the edited image.
```

## Wrapper: bilingual layout

```
Using the supplied figure, produce an edited version whose listed labels carry
BOTH the Chinese line and the English line exactly as quoted, stacked in the
order shown. The two lines belong to one label and must stay inside that label's
region.

<paste the --prompt-block output here>

Additional constraints:
- Do not merge the two lines into one sentence.
- Do not translate either line into the other language.
- If both lines do not fit at the quoted font size, raise the region height (the
  plan gives the required box) — never delete a line.
Return only the edited image.
```

## Wrapper: repair pass

Use this only after `verify_labels.py` reported specific failures, and quote the
failing `detail` strings so the model repairs rather than re-renders.

```
The previous edit was rejected. Keep everything from the previous image and fix
only these defects:

<for each failed check>
- label <id>: <detail string from the verification record>
<end>

Do not change any other label and do not re-render the figure.
Return only the corrected image.
```

## Model-response handling

- If the model returns an image at a different size than `plan.canvas`, resize it
  back before verification and record that you did so in `result.json.notes`;
  a size change silently invalidates every planned coordinate.
- If the model returns text describing the edit instead of an image, treat the
  step as failed. Do not write a `status: completed` result.
- If the model refuses or the call errors, retry at most once with the same
  block. After that, record the failure honestly and keep the unedited figure.

## What NOT to put in the prompt

- Do not ask for a "cleaner", "more professional" or "modern" look. Restyling is
  a non-target change.
- Do not paste the whole case.json. Coordinates and exact strings are what matter;
  extra context invites the model to reinterpret the task.
- Do not include credentials, tokens or internal paths.
