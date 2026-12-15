# Grading checklist → explicit checks

The platform's scoring backend reads the produced image and checks four dimensions.
This Skill turns each dimension into a named, machine-evaluated check so that
"it looks fine" is never the evidence. `scripts/verify_labels.py` emits these ids.

| Graded dimension | Check id | Question the check answers | What fails it |
| --- | --- | --- | --- |
| Text / number / unit / symbol accuracy | `C1:<label>` `verbatim` | Is every character of the supplied text present, in the supplied order? | A dropped digit, a renamed term, a substituted unit, `±` replaced by `+/-`, `K` replaced by `°C`. |
| Text accuracy (scientific qualifiers) | `C2:<label>` `qualifiers-kept` | Are units, conditions, sample sizes, `±` tolerances, Greek letters and sub/superscripts all retained? | `T = 300 K` shortened to `T`. `n = 24` shortened to `n`. `cm²` flattened to `cm2` when the source shows a superscript. |
| Language version | `C3:<label>` `language-version` | Does the rendered text match the required output language exactly? | An English figure made Chinese because the request was written in Chinese. A bilingual request rendered in one language. An unrequested language added. |
| Typography legibility | layout plan `fits` / `overflow_*` | Does each label fit its box without overlapping other labels or key graphics? | Text spilling outside its box, colliding with a data curve, or shrunk below `font_min` to force a fit. |
| Non-target graphics unchanged | `C6` `non-target-preserved` | Are the protected non-text elements unchanged? | A redrawn arrow, a recoloured curve, moved panel borders, altered axis ticks. |
| Change scope | `C5` `targets-only`, plus `C4:<label>` `no-abbreviation` | Was anything changed beyond the requested labels, or shortened with an ellipsis? | An extra label touched. Text truncated to `…` or `etc.` to make it fit. |

## Why `C3` treats some labels as language-neutral

A label whose supplied text contains no CJK and no Latin letters — for example
`n = 24, ± 0.5 nm` — carries no language at all. `C3` then reports
`language-neutral ... no language requirement applies` instead of failing a
bilingual request for "missing a Chinese part". Demanding a translation there
would force the Skill to invent one, which the task forbids.

## Ordering

`C1` and `C2` overlap by design. `C1` catches any textual difference from the
supplied string; `C2` reports specifically which scientific qualifier went
missing, which is the detail a reviewer needs to fix the render. If `C1` fails
and `C2` passes, suspect a whitespace or arrow-character difference rather than
a dropped qualifier — compare `detail` strings before editing the image again.
