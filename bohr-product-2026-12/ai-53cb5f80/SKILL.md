---
name: scientific-context-judgment
description: Context-grounded editorial judgment for script-flagged AI-like expressions in scientific manuscripts (.docx/text). Separates formal pattern triggers from genuine editing problems, protects definitions, method order, scope conditions, negation, and evidence boundaries, enforces strict binary verdicts (应修改/应保留) without rewriting text or expanding candidate scope, and outputs traceable JSON verified against the source manuscript.
---

# Scientific Context Judgment: Is an AI-Like Feature a Real Editing Problem?

Use this skill whenever an editorial script has flagged candidate expressions (yellow highlights, Word comments, candidate tables, or grouped ordinal markers) in a scientific manuscript and you must decide—strictly in context—whether each candidate is **应修改** (revise) or **应保留** (keep), without rewriting the manuscript or adding commentary outside the candidate list.

## Hard Invariants (Never Violate)

1. **Formal trigger ≠ checklist hit ≠ should revise**: Never mark a candidate `应修改` merely because it matches a surface word, contrast frame, emphasis marker, or ordinal list.
2. **Strict binary verdict**: Every candidate verdict must be strictly `应修改` or `应保留` (unless `/input/case.json` supplies an explicit `output_contract.verdict_values`). No hedged or intermediate verdicts.
3. **Strict candidate scope**: Judge ONLY the frozen candidate IDs extracted from the input (`candidate_groups` fold multiple ordinal highlights in one paragraph into ONE candidate ID). Never add unflagged sentences or omit any candidate ID.
4. **No manuscript rewriting**: Output editorial handling direction (`handling_direction`, `action_boundary`, `must_preserve`), never replacement prose (`改写为：...`, `建议改为：...`, `修改后：...` are forbidden).
5. **Traceable source grounding**: Every judgment must quote verbatim text from the extracted manuscript and cite exact paragraph/table/section anchors (`P###`, `T##`, section title). Never cite rubric wording or script trigger names as contextual evidence.
6. **Prevent severe harm (严重误伤)**:
   - Never recommend deleting or weakening a formal definition, method step/sequence, applicability/clinical/ethical condition, negation boundary, measurement triangulation, or evidence limitation.
   - Never mark empty, non-informative rhetorical packaging or unsupported causal/management overclaims as `应保留` without verifying whether surrounding and distant sections actually substantiate it.
7. **Honest exception reporting**: If the input `.docx` or required anchor is missing, corrupt, or fails SHA-256 verification, report it honestly in `status` (`partial` / `unable_to_judge` / `failed`) and `uncertainties`. Never fabricate text or candidates.

## Mandatory 2-Command Execution Workflow

Always run the exact two-step pipeline below in order (pure Python 3 stdlib, offline, zero external dependencies).

### Step 1 — Deterministic Extraction & Context Packet

Run once at the start of the task:

```bash
python3 -B /skills/weekly-skill/scripts/extract_case.py \
  --input /input/case.json \
  --work-dir /app/work
```

What this automatically executes using `/skills/weekly-skill/config/judgment_config.json` and `scripts/docx_parser.py`:
- Verifies `.docx` SHA-256 against `input.json` and loads `common_task`, `common_output`, and any dynamic `output_contract`.
- Parses OOXML body paragraphs (`P001`..`PNNN`), tables (`T01`..), merged yellow highlights (`w:highlight` and yellow-family `w:shd`), and native Word comments (`word/comments.xml`).
- Folds `candidate_groups` (e.g., same-paragraph `其一…其五` or `第一…第六`) into ONE candidate ID and records `reference_boundary`.
- Extracts author editing scope, locked requirements, section outline, local windows (`prev`/`curr`/`next`), and advisory-only surface observations.
- Writes `/app/work/context_packet.json`, `/app/work/context_brief.md`, and `/app/work/judgment_template.json`.

Next, read `/app/work/context_brief.md` completely (and inspect `/app/work/context_packet.json` if any long section/table was truncated in the brief).

### Step 2 — Contextual 5-Gate Judgment (Write `/app/work/draft_judgments.json`)

Start from `/app/work/judgment_template.json` and write `/app/work/draft_judgments.json`. For **each** candidate ID in canonical order, evaluate all five gates before committing to a verdict:

1. **Gate 1 — Anchor & Author Boundary Check**: Inspect the candidate's highlight, enclosing sentence, attached Word comments, table row, `group_info`, and author/locked constraints. Note any explicit `reference_boundary` (same-paragraph inline ordinals are surface triggers, NOT automatic consecutive-paragraph S10a templates).
2. **Gate 2 — Local & Cross-Section Context Check**:
   - *Medical review / local horizon*: Check the same paragraph and adjacent sentences to separate pure connectives/degree ranking from causal qualification and clinical applicability boundaries.
   - *Empirical / ecology papers*: Cross-check **Results**, **Discussion**, and **Limitations** (`P###` / `T##`) to separate measurement triangulation, cautious result explanation, and scope hedges from observational-to-prescriptive leaps (hard management prescriptions unsupported by observational data).
   - *Social science / project proposals*: Cross-check distant sections (**Research Proposition**, **Theoretical Framework**, **Methodology Sequence**, **Ethical Boundaries**, **Evidence Constraints**, **Value Statements**) to separate interlocked research design and ethical/scope guardrails from empty value inflation or template padding.
3. **Gate 3 — Functional Necessity Test (Severe-Harm Shield)**: Ask: *"If this expression is trimmed or removed, does any formal definition, methodological order, inclusion/exclusion condition, negation scope, measurement triangulation, evidence/conclusion boundary, or necessary chapter navigation lose precision?"*
   - **YES (expression carries the function)** → `应保留`; state the exact protected function in `must_preserve`.
   - **NO (empty emphasis, boilerplate transition, false contrast, decorative parallelism, or unsupported overclaim)** → `应修改`.
   - **Mixed (valid factual core wrapped in removable AI fluff or inflated tone)** → `应修改`, explicitly separating `action_boundary` (strip only the fluff/inflation) from `must_preserve` (retain every condition, datum, negation, and boundary intact).
4. **Gate 4 — Plain-Language Feature & Traceable Evidence**:
   - `observed_features`: Plain-language surface description; explicitly separate surface trigger from formal checklist hit and editorial verdict.
   - `contextual_function`: Concrete role in *this* manuscript (never generic labels like "连接词" or "AI套话").
   - `traceable_evidence`: `{ "anchor": "P### | 章节名", "quote": "verbatim excerpt", "context_basis": "concrete adjacent/cross-section P### facts" }`.
5. **Gate 5 — Non-Rewriting Handling Direction**:
   - Fill `handling_direction`, `action_boundary`, and `must_preserve` strictly as editorial guidance. Never include replacement sentences.

#### Context Calibration Quick Matrix

| Surface Pattern | Typically `应保留` When Context Shows | Typically `应修改` When Context Shows |
|---|---|---|
| Inline ordinal group (`其一…其五`, `第一…第六`) | Distinct parallel mechanisms, ordered method steps, or interlocked proposal modules in one paragraph (not S10a). | Mechanical numbering over repetitive, non-distinct filler points with no sequential or structural necessity. |
| Contrast / negation (`不仅…而且…`, `并非…而是…`, `一方面…另一方面…`) | Real concept boundary, negation scope (e.g., correlation vs causation), or multi-indicator triangulation. | Decorative symmetry or rhetorical inflation where both halves add no substantive contrast. |
| Meta-discourse / emphasis (`值得注意的是`, `需要指出的是`, `毋庸置疑`) | Signals a genuine caveat, clinical/ethical restriction, or key result discrepancy. | Empty filler transition or absolute certainty (`毋庸置疑`, `显而易见`) unbacked by evidence. |
| Strong modal / causal (`必须`, `应当`, `直接导致`, `彻底解决`) | Mandatory methodological step, ethical compliance (e.g., informed consent), or verified causal boundary. | Hard management/clinical prescription or causal certainty extrapolated from observational/limited data. |

#### Required Draft Schema (`/app/work/draft_judgments.json`)

Each entry inside `"judgments"` must provide:
- `candidate_id` (exact match), `observed_features`, `verdict` (`"应修改"` or `"应保留"`), `contextual_function`
- `traceable_evidence`: `{ "anchor", "quote", "context_basis" }`
- `handling_direction`, `action_boundary`, `must_preserve`, `surface_vs_verdict_note`

If `extraction_status` in `context_packet.json` is `failed` or `unable_to_judge`, set `status` accordingly, keep `"judgments": []`, state the exact blocker in `status_reason`, and record all gaps in `uncertainties`.

### Step 3 — Deterministic Validation & Packaging

Run to validate `/app/work/draft_judgments.json` and emit `/app/output/result.json` + `/app/work/run_record.json`:

```bash
python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --context /app/work/context_packet.json \
  --judgments /app/work/draft_judgments.json \
  --output /app/output/result.json \
  --work-dir /app/work
```

What this deterministically enforces before writing `/app/output/result.json`:
- Exact 1-to-1 candidate ID bijection (zero missing, duplicate, or out-of-scope IDs).
- Strict binary verdicts (`应修改` / `应保留`, or dynamic `output_contract.verdict_values`).
- Verbatim `quote` verification against the extracted manuscript text and valid `P###`/`T##` anchor checks.
- Anti-rewrite guard (blocks `改写为：` / replacement prose) and destructive-deletion severe-harm guard.
- Unified outer fields (`case_id`, `result`, `evidence`, `status`, `uncertainties`) plus any dynamic `output_contract` fields, finite JSON only, and reproducible execution log `/app/work/run_record.json`.

If `validate_output.py` exits with code `1`, inspect every error in its JSON output, repair `/app/work/draft_judgments.json`, and re-run Step 3 until it exits `0`.

## Exception & Boundary Handling

| Condition | Required Action |
|---|---|
| Missing or corrupt `.docx` (`extraction_status == "failed"`) | Set `status: "failed"`, keep `"judgments": []`, record exact error in `status_reason` and `uncertainties`, then run Step 3. Never fabricate candidates. |
| Zero candidates located (`extraction_status == "unable_to_judge"`) | Set `status: "unable_to_judge"`, keep `"judgments": []`, explain why no anchors/highlights/tables matched in `uncertainties`, then run Step 3. |
| SHA-256 mismatch or missing `common_task`/`common_output` | Continue judging only if the manuscript itself parsed cleanly; preserve the mismatch warning inside `uncertainties` and `evidence`. |
| Unresolved `candidate_groups` anchor (`extraction_status == "partial"`) | Judge all anchored candidates, flag the unresolved group ID in `uncertainties`, and set `status: "partial"` unless fully verified. |
| Dynamic `output_contract` in `/input/case.json` | Follow any `verdict_values`, `result_list_key`, or `required_top_level_fields` shown in `context_brief.md`; `validate_output.py` enforces them automatically. |

## Harbor Runtime & Standalone Reuse

- **Harbor paths**: Skill root `/skills/weekly-skill`, input `/input/case.json`, scratch `/app/work`, final deliverable `/app/output/result.json` (plus execution ledger `/app/work/run_record.json`).
- **Config & scripts actively invoked**: `config/judgment_config.json`, `scripts/docx_parser.py`, `scripts/extract_case.py`, and `scripts/validate_output.py` (Python 3 stdlib only, fully offline).
- **Standalone reuse**: For custom `--input`, `--docx`, `--config`, or M02 run-record archival outside Harbor, see `references/reproducibility_guide.md`.
