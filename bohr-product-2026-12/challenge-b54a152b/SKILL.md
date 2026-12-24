---
name: evidence-layered-discussion-drafter
description: Draft publication-ready scientific Discussion prose directly from research records and source-tagged outlines while preventing redundant defensive writing at drafting time. Separates established facts, genuine evidence-backed boundaries/negative results, bounded mechanistic interpretations, unverified questions, and future recommendations; consolidates legitimate limitations once without scattered apologies or ungrounded caveats. Enforces a fast 2-command offline inventory-and-audit loop with reproducible provenance records and delivers pure editable Discussion prose. Supports Chinese and English manuscripts (offline, no web access).
---

# Evidence-Layered Discussion Drafter（讨论起草：证据分层与冗余防御预防）

Draft a complete, directly editable scientific Discussion section from provided research records and a discussion outline so that findings are stated clearly, scientific boundaries are preserved accurately, and redundant defensive prose never enters the draft.

## 1. Scope & Applicability（适用与不适用范围）

### Use this Skill when
- The task provides research records (`evidence.json`, `evidence.md`, tabular/text study notes) plus a discussion outline (`outline.md`) and style/scope/length requirements, and asks to **draft** a complete Discussion section (Chinese or English).
- The goal is **preventive drafting**: preventing unverified outline questions from turning into stated study defects, preventing pre-emptive reviewer apologies and scattered disclaimers, and preserving exact numbers, intervals, negative results, power-targeted effect scopes, scale-up/validation scopes, and design boundaries.

### Do NOT use this Skill for
- Post-hoc polishing or tightening of an already-written full Discussion manuscript.
- Running new statistical analyses, re-computing models, inventing missing numbers/citations, or searching external literature (strictly offline).
- Writing peer-review verdicts, editorial decisions, or submission strategy memos.

## 2. Mandatory 2-Command Harbor Workflow（强制执行流程：盘点→起草→审计→纯净交付）

Execute all five steps in order on every case. Use `/app/work/` for intermediate artifacts in Harbor (or a scratch directory outside the Skill folder when running offline). Never leak working files, JSON logs, or tables into the final `natural_text` Discussion response.

### Step 1 — Closed-World Input Discovery & Automated Inventory (Command 1)
1. Locate the active case specification: `/input/input.json`, `/input/case.json`, or the caller-specified `input.json` (plus `/input/task.md` if present).
2. Run **Command 1** to safely resolve `material_base` (handling descriptive notes like `"相对此input.json"` or `"relative to input.json"`), compute input/material SHA-256 hashes, pre-classify every `outline.md` item into its epistemic lane, extract quantitative numbers/citations, and detect genuine scientific boundaries:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/check_draft.py \
     --inspect <input.json> \
     --json /app/work/evidence_inventory.json
   ```
3. Read the **full raw contents** of EVERY material listed in `materials[]` (`evidence.json`, `evidence.md`, `outline.md`, etc.) before writing a single word. Cross-check `evidence_inventory.json` against the raw records:
   - Anchor every quantitative value (point estimate, CI/range, p-value, N, unit, power & detectable effect threshold), group/stage/site comparator, and citation to the primary research records (`evidence.json`/`evidence.md`).
   - **Zero-fabrication rule**: Never fill missing details from prior knowledge or external literature. Never invent citations, statistics, confounders, or mechanisms absent from the provided materials.

### Step 2 — Five-Lane Epistemic Mapping & Arc Planning (Internal)
Assign every finding and every outline item to one of five lanes (full bilingual rules in `references/outline-status.md`):

| Lane | Source & Status | Required Drafting Style | Strictly Forbidden |
|---|---|---|---|
| **1. Established Facts** | Quantitative/qualitative findings supported by research records | State directly with exact groups, direction, point estimates, intervals/p-values, stages/sites, and operating conditions. | Do NOT dilute with hedge-stacking (`似乎可能`/`may somewhat appear`) or append ungrounded `需谨慎解读`. Do NOT extrapolate beyond recorded scope. |
| **2. Genuine Boundaries & Negative Results** | Recorded design limits (non-randomized, observational, single-center, lab/pilot scale), null/negative results, independent-validation scope, and power-targeted effect scopes | Preserve faithfully and concretely **once** in a dedicated, proportional Scope/Limitations block (or alongside the comparison for null results). State what power covers without claiming equivalence or catastrophizing. | Do NOT delete real boundaries or negative results (fatal R-cap-40 error!). Do NOT repeat apologies across 2+ paragraphs. Do NOT invent unrecorded "unknown confounders". |
| **3. Bounded Mechanisms** | Mechanistic clues with an explicit evidence ceiling (e.g., correlational gene expression) | State precisely up to recorded support (`仅支持相关性，尚不足以确立因果` / `supports an associative link rather than causality`). | Do NOT upgrade correlation to causal proof. Do NOT dismiss recorded mechanistic evidence as meaningless. |
| **4. Unverified Questions** | Outline items marked `待核实`/`未验证`/`unverified` (via tag, heading, table status, or open query `"是否…"`) absent from records | Frame strictly as untested open questions for follow-up (`X 是否发挥作用尚待后续验证` / `Whether X contributes was not tested here and remains to be examined`). | **NEVER** rewrite as a confessed study defect (`本研究的局限在于未能测量 X` / `A weakness of this study is that we failed to assess X`). |
| **5. Future Recommendations** | Outline items marked `建议`/`后续`/`下一步`/`future`/`next step` | Place in the closing sentences aligned with the author's specific follow-up plan (e.g., pilot scale-up, independent validation, durability trial). | Do NOT write as completed results, do NOT inflate beyond the outline, and do NOT replace the specific plan with cliché `"larger studies are needed"`. |

When an outline bullet is ambiguous and unsupported by research records, default to **Lane 4 (Unverified Question)** — never promote it to a Fact (Lane 1) and never demote it into a Study Defect (Lane 2).

### Step 3 — Draft Directly to `/app/work/draft.txt`
Plan a cohesive 3-to-4-paragraph Discussion arc scaled to the requested editorial target (e.g., 350–500 or 500–700 Chinese characters, or the requested English word range) and write publication-ready prose directly to `/app/work/draft.txt`:
- **Paragraph 1 — Principal Findings & Key Comparisons**: Direct statement of primary outcomes across groups/stages/sites with exact point estimates, intervals, directions, and conditions; integrate closely coupled null results where natural.
- **Paragraph 2 — Mechanistic / Cross-Stage / Independent Validation Synthesis**: State mechanisms strictly up to the recorded evidence ceiling; compare multi-stage, multi-plant, or discovery-vs-validation outcomes and scale-up scope.
- **Paragraph 3 — Consolidated Scope & Design Boundaries (once, proportional)**: State concrete design boundaries (non-randomized, single-center, operating/scale window), negative results not placed above, and statistical power's targeted effect range—once, factually, with zero filler caveats.
- **Paragraph 4 (or closing sentences of Paragraph 3 in 350–500 char drafts) — Unverified Open Questions & Future Work**: Situate Lane-4 unverified questions neutrally (never as defects) and close cleanly with Lane-5 planned next steps.

Enforce the five anti-defensiveness guardrails (full taxonomy in `references/defensive-patterns.md`):
1. **Zero pre-emptive reviewer apologies** (`诚然`/`不可否认`/`存在诸多局限`/`Admittedly`/`Although preliminary...`).
2. **Zero throat-clearing meta-phrases** (`需要指出的是`/`值得注意的是`/`It should be noted that`/`It is worth noting that`).
3. **Single-location, proportional Limitations**: Consolidate genuine design boundaries **once** (~15–25% of text); never scatter repeated caveats across multiple paragraphs.
4. **Evidence-bound caveats only**: Never add generic unrecorded caveats (`可能受未知因素影响`/`尚不能排除其他潜在混杂`/`unmeasured confounders`).
5. **No mechanical word-count loops**: Treat target length as an editorial guide; never run standalone `wc` / character-counting loops (`无需终端计数`) and never cut essential numbers or design boundaries to chase a count. Use cohesive paragraphs only—no bullet lists, Markdown tables, section labels (`【主要发现】`), or inline epistemic tags (`[事实]`, `[待核实]`).

### Step 4 — Mandatory Offline Audit & Delivery Validation (Command 2)
Run **Command 2** against `/app/work/draft.txt` to audit claim-to-evidence alignment, boundary preservation, unverified-to-defect leaks, redundant defensive prose, scattered disclaimers, and delivery hygiene, saving the reproducible audit record to `/app/work/audit_report.json`:
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/check_draft.py \
  --input <input.json> \
  --draft /app/work/draft.txt \
  --json /app/work/audit_report.json && \
python3 -B -X utf8 /skills/weekly-skill/validate_output.py \
  --input <input.json> \
  --draft /app/work/draft.txt
```
Review every report item alongside `references/drafting-checklist.md`:
- **Fatal-error red lines** (prevent R-cap-40): zero inverted facts/directions, zero fabricated numbers/citations, zero dropped design boundaries/negative results/power scopes, zero unverified-to-defect reframings, zero locked-scope violations.
- **Advisory judgment**: Never delete legitimate scientific boundaries, negative results, power-targeted effect scopes, or correlational ceilings to silence a warning.
- If `validate_output.py` exits non-zero OR `check_draft.py` surfaces any genuine issue, revise `/app/work/draft.txt` and re-run **Command 2** once so `/app/work/audit_report.json` matches the final delivered text (at most one targeted revision pass).

### Step 5 — Clean Final Delivery
- **`output_mode: "natural_text"` (default)**: Return **ONLY** the exact Discussion prose from `/app/work/draft.txt` as your final response. Do **NOT** wrap in JSON or fenced code blocks, and do **NOT** append source tables, self-assessments, audit JSON, change logs, word-count footers, or conversational preambles (`以下为讨论正文：`).
- **`output_mode: "json"`**: Only when explicitly required by the task contract, output valid JSON conforming to the specified schema.

## 3. Failure & Anomaly Handling（缺件与冲突处理）

- **Missing or unreadable materials**: Never fabricate missing files or fake verification records. If `evidence_inventory.json` reports missing/unreadable materials, state the exact missing paths and the scope that can be safely drafted from available files.
- **Substantive data conflict between materials**: Anchor quantitative claims to the primary structured record (`evidence.json`/`evidence.md`). If an unresolved substantive contradiction alters a core conclusion, report the exact conflict and affected scope honestly rather than guessing.

## 4. Bundled Resources（配套资源）

- `references/outline-status.md` — Five-lane epistemic classification guide (tags, headings, tables) and bilingual phrasing matrix.
- `references/defensive-patterns.md` — Seven redundant defensive patterns to prevent vs. five legitimate scientific qualifications to preserve.
- `references/drafting-checklist.md` — Pre-delivery R1–R4 / S1–S4 audit checklist and compact bilingual worked examples.
- `scripts/check_draft.py` — Stdlib-only bilingual inspector (`--inspect`) and auditor (`--input` + `--draft`) with SHA-256 provenance hashing and anti-over-deletion protection.
- `validate_output.py` — Stdlib-only delivery format validator for `natural_text` and `json` modes.
- `tests/run_self_tests.py` — Automated bilingual normal, adversarial, and package-hygiene self-test suite.
