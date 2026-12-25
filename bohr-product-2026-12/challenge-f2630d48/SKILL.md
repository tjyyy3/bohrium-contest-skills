---
name: scientific-label-repair
description: Correct scientific figure labels from confirmed text and terminology, arrange Chinese, English or bilingual labels, and deliver verified artwork, a label audit and Harbor result.json.
---

# Scientific figure label repair

Deliver the actual edited figure. The current task, source, scope, font rules and output contract govern every decision. Never infer a translation, charge, number or deletion from a title or example.

## Mandatory Harbor workflow

1. **Inspect all inputs.** Read the complete case and task, every listed text file including capability scope, font rules and terms, and any available environment resource list. Open the original image at native resolution. Use the installed mount and keep scratch work separate.

```sh
mkdir -p /app/work /app/output
cd /app/work
cat /input/case.json /input/task.md
python3 -B -X utf8 /skills/weekly-skill/caseio.py /input/case.json
python3 -B -X utf8 -c "import sys,PIL; assert sys.dont_write_bytecode; print(PIL.__version__)"
```

Stop on missing or mismatched inputs. A public case manifest alone cannot be rendered. Check that local Python, Pillow, fonts and any required model are available. Read [GUIDE.md](GUIDE.md) for the plan format, prompts and limits.

2. **Map the corrections.** Assign one ID per requested occurrence. Record the old crop, object, exact replacement, language, evidence and exceptions. Reconcile both directions against the supplied glossary. Preserve case, signs, decimals, Greek letters, units, qualifiers and sample sizes. Delete only explicitly targeted text. The question language does not determine the figure language.

3. **Use the sanctioned image model when provided or required.** Follow the case's tool interface and capability scope. Supply the original, tight edit mask and exact instructions. Inspect the returned crop for damaged arrows, shifted lines and invented details. Use a registered clean plate where compositing is permitted. For a required model-only edit, check the actual candidate as described in the guide. If a mandatory tool is unavailable, disclose the blocker. Never invent a model call or visual review. Local typesetting operates offline.

4. **Typeset the approved changes.** Write UTF-8 `/app/work/plan.json`. Check the whole erase area and free space. Reserve axes, leaders, symbols and neighboring text. Match nearby labels in size, alignment, color and weight. Break at phrase boundaries, then use free space within the same panel or reduce size within the rules. Preserve every required term. Use a fresh output directory for each attempt.

```sh
python3 -B -X utf8 /skills/weekly-skill/edit.py /input/case.json /app/work/plan.json /app/output
python3 -B -X utf8 /skills/weekly-skill/verify.py /input/case.json /app/work/plan.json /app/output
cat /app/output/result.json
```

5. **Review the exported artifacts.** The verifier reopens the figure, checks text against the plan, replays PNG pixels or compares SVG structure, and writes result.json on success. Independently transcribe every rendered label back against the original instructions. Inspect at 100%, enlarged and at publication size. Check deleted strings, similar occurrences, residual strokes, outlines, arrows, clipping, contrast and bilingual reading order. Review SVG in a viewer that supports embedded fonts. Correct discrepancies in work, rerender, reverify and deliver only the confirmed files.

The public path contracts require `figure.png`, `labels_check.json` and `result.json` containing the original case_id plus relative figure and labels_check paths. Check all fields against the live task, including any inner label-check schema. Adapt serialization or verification in work for a different contract. Report unresolved limitations honestly.

## Local evidence

The four public case descriptors were checked without their unprovided originals. Synthetic tests on Windows and Ubuntu WSL exercised PNG, SVG and rejection paths. See [SUBMISSION.md](SUBMISSION.md) for scope. Rendering depends on the exact fonts and graphics library versions. Pin them for repeatable pixels.
