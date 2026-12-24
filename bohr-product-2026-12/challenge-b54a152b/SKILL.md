---
name: evidence-layered-discussion-drafter
description: Draft publication-ready scientific Discussion prose directly from research records and source-tagged outlines while preventing redundant defensive writing at drafting time. Separates established facts, genuine evidence-backed boundaries/negative results, bounded mechanistic interpretations, unverified questions, and future recommendations; consolidates legitimate limitations once without scattered apologies or ungrounded caveats. Supports Chinese and English manuscripts using only provided materials (offline, no web access).
---

# Evidence-Layered Discussion Drafter（讨论起草：证据分层与冗余防御预防）

Draft a complete, directly editable scientific Discussion section from provided research records and a discussion outline so that findings are stated clearly, scientific boundaries are preserved accurately, and redundant defensive prose never enters the draft.

## 1. Scope & Applicability（适用与不适用范围）

### Use this Skill when
- The task provides research records (e.g., `evidence.json`, `evidence.md`, tabular/text study notes) plus a discussion outline (`outline.md`) and style/scope/length requirements, and asks to **draft** a complete Discussion section (Chinese or English).
- The goal is **preventive drafting**: preventing unverified outline questions from turning into stated study defects, preventing pre-emptive reviewer apologies and scattered disclaimers, and preserving exact numbers, intervals, negative results, power-targeted effect scopes, and design boundaries.

### Do NOT use this Skill for
- Post-hoc polishing or tightening of an already-written full Discussion manuscript (use a revision/polishing workflow instead).
- Running new statistical analyses, re-computing models, inventing missing numbers/citations, or searching external literature.
- Writing peer-review verdicts, editorial decisions, or submission strategy memos.

## 2. Closed-World Input Reading（只读给定材料，严禁联网）

1. **Locate the task specification**: Read `/input/case.json`, `/input/input.json`, `/input/task.md`, or the caller-specified `input.json` (whichever is present). Extract:
   - `case_id`, `question_id`, `task` (language, target length, required comparisons/elements, style/venue tone),
   - `materials` (list of relative paths), `material_base`, and `output_mode` (default `natural_text`).
2. **Resolve `material_base` safely**:
   - Note that `material_base` may be a descriptive note such as `"相对此input.json"` or `"relative to input.json"` rather than a subdirectory name.
   - Resolve relative material paths against `os.path.join(input_dir, material_base)` **only if** that path is an existing directory; otherwise resolve directly against `input_dir` (the directory containing `input.json`/`case.json`).
3. **Read EVERY listed material before writing a single word**:
   - **Primary research records (`evidence.json`, `evidence.md`, etc.)**: record study design (randomized vs. non-randomized, single- vs. multi-center/multi-plant, stages/phases, discovery vs. independent validation), groups and comparators, sample sizes, point estimates, confidence intervals/ranges, p-values, negative/null results, statistical power and the specific effect range targeted by power calculations, mechanistic evidence ceiling (correlation vs. perturbation vs. causality), scale-up/validation scope, and any citations present in the materials.
   - **Discussion outline (`outline.md`)**: classify every item into its epistemic lane (Section 3 below).
   - **Cross-check consistency**: if `evidence.json` and `evidence.md` differ, or if an outline summary rounds/omits a CI or condition, anchor all quantitative claims to the primary research record (`evidence.json` / `evidence.md`).
4. **Zero-fabrication rule**: Never fill missing details from prior knowledge or external literature. Never invent citations, p-values, intervals, sample sizes, confounders, or mechanisms not present in the provided materials.

## 3. Core Discipline: Five Epistemic Lanes（五层证据分类与写法规则）

Before drafting, silently assign every piece of material and every outline bullet to one of five lanes (see `references/outline-status.md` for full bilingual examples):

| Lane | Source & Status | Required Drafting Style | Strictly Forbidden |
|---|---|---|---|
| **1. Established Facts** | Quantitative/qualitative findings supported by research records | State directly and concretely with exact groups, direction, point estimates, intervals/p-values, stages/sites, and operating conditions. | Do NOT dilute with hedge-stacking ("似乎可能"/"may somewhat appear to") or append ungrounded "需谨慎解读" / "must be interpreted with caution". Do NOT over-extrapolate beyond recorded scope. |
| **2. Genuine Boundaries & Negative Results** | Explicitly recorded design limits (non-randomized, observational, single-center, lab/pilot scale), null/negative results, and power-targeted effect scopes | Preserve faithfully and concretely **once** in a dedicated, proportional Scope/Limitations block (or alongside the relevant comparison for null results). State what power covers without claiming equivalence or catastrophizing. | Do NOT delete real boundaries or negative results (fatal error!). Do NOT scatter repeated apologies across 3–4 paragraphs. Do NOT tack on unrecorded "unknown confounders". |
| **3. Bounded Mechanisms** | Mechanistic clues recorded with an explicit evidence ceiling (e.g., correlational gene expression, indirect association) | State precisely up to the recorded level of support (e.g., "提示相关性，尚不能确立因果" / "supports an association rather than causality"). | Do NOT upgrade correlation to causal proof. Do NOT dismiss recorded mechanistic evidence as meaningless. |
| **4. Unverified Questions / Hypotheses** | Outline items marked `待核实`/`未验证`/`unverified` or phrased as open queries ("是否…"/"会不会…") absent from records | Frame strictly as untested open questions for follow-up verification (e.g., "X 是否发挥作用尚待后续验证" / "Whether X contributes was not tested here and remains to be examined"). | **NEVER** rewrite as a confessed defect of the study ("本研究的局限在于未测量 X" / "A weakness of this study is that we failed to assess X"). |
| **5. Future Recommendations** | Outline items marked `建议`/`后续`/`下一步`/`future`/`next step` | Place in the closing paragraph aligned with the author's stated follow-up direction (e.g., independent validation, pilot scale-up, targeted testing). | Do NOT write as completed results, do NOT inflate into sweeping promises beyond the outline, and do NOT replace the outline's specific plan with generic "larger studies are needed". |

When an outline item's status is ambiguous and not backed by the research record, default to **Lane 4 (Unverified Question)** — never promote it to a Fact (Lane 1) and never demote it into a Study Defect (Lane 2).

## 4. Anti-Defensiveness & Proportional Limitations Rules（反冗余设防与单一集中局限原则）

Consult `references/defensive-patterns.md` for detailed bilingual before/after patterns. Enforce these five guardrails during drafting:

1. **No pre-emptive reviewer apologies**: Delete throat-clearing disclaimers (`诚然`/`不可否认`/`需要指出的是`/`值得注意的是`/`尽管存在诸多不足`, `Admittedly`/`It should be noted that`/`It is worth noting that`/`Although our findings are preliminary and must be interpreted with extreme caution`). Start sentences directly with the scientific claim or concrete boundary.
2. **Single-location, proportional Limitations**: Consolidate genuine design boundaries and inference limits **once** in a dedicated, proportional block (typically 1–3 crisp sentences, proportional to the overall Discussion length). Never repeat the same limitation (e.g., non-randomized design or sample scope) across multiple paragraphs.
3. **Evidence-bound caveats only**: Every limitation or scope qualifier must point to a concrete fact in the research record (design type, site/stage scope, scale-up boundary, power-targeted effect range). Never add generic filler caveats (`可能受未知因素影响`, `尚不能排除其他潜在混杂因素`, `may be influenced by unmeasured confounders`, `cannot be ruled out`) unless the record explicitly reports them.
4. **Calibrated null & power reporting**: Report negative/null results neutrally with exact statistics (`p`, CI, group comparison). When statistical power and its targeted effect range are provided, state clearly that the study was powered to detect effects in that range and found no evidence of an effect of that magnitude—neither claiming "proof of no difference" nor writing an apologetic "the study was underpowered and inconclusive".
5. **Preserve positive clarity**: An established finding with a CI and clear experimental condition needs zero defensive cushion around it.

## 5. Drafting Workflow（起草流程）

Execute Steps 1–4 internally (never print working notes, ledgers, or script logs in the final deliverable):

1. **Build a silent Evidence Ledger**:
   - Map every key number (point estimate, CI, p-value, N, unit, power/effect threshold), group/stage/site comparator, citation, design boundary, and negative result from `evidence.json` + `evidence.md`.
   - Tag every `outline.md` bullet with its exact Lane (1–5) and verify every Lane-4 item is marked **"DO NOT FRAME AS DEFECT"**.
2. **Plan a cohesive 3-to-4-paragraph Discussion arc** (scaled to the requested word range — e.g., 350–500 or 500–700 Chinese characters, or the requested English word target):
   - **Paragraph 1 — Principal Findings & Key Comparisons**: Direct statement of primary outcomes across groups/stages/sites with exact point estimates, intervals, directions, and conditions; integrate closely coupled secondary/null findings where natural.
   - **Paragraph 2 — Mechanistic / Cross-Stage / Independent Validation Synthesis**: Explain mechanisms strictly up to evidence strength; integrate multi-stage, multi-plant, or discovery-vs-validation comparisons and scale-up/validation scope.
   - **Paragraph 3 — Consolidated Scope & Design Boundaries (once, proportional)**: State concrete design boundaries (e.g., non-randomized, single-center, operating/scale window), negative results not already placed above, and statistical power's targeted effect range—concisely, factually, once, with zero generic filler caveats.
   - **Paragraph 4 (or final sentences of Paragraph 3 in shorter 350–500 char drafts) — Unverified Open Questions & Future Work**: Briefly situate Lane-4 unverified questions as untested possibilities (never defects) and transition cleanly into Lane-5 planned next steps.
3. **Draft directly into publication-ready prose**:
   - Match the exact requested language (Chinese or English) and venue register (e.g., journal-ready academic prose).
   - Treat word count as an editorial target: hit the target range naturally through concise, high-density prose without mechanical truncation of essential numbers/boundaries and **without wasting turns running shell word counters** when the task specifies `无需终端计数`.
   - Do not use bullet lists, Markdown tables, section labels (`【主要发现】`), or inline epistemic tags (`[事实]`, `[待核实]`, `[建议]`) in natural-text Discussion prose.
4. **Pre-Delivery Red-Line & Quality Audit** (checklist in `references/drafting-checklist.md`):
   - **Fatal-Error Red Lines** (prevent R-cap-40 penalties):
     - Zero inverted facts, flipped comparison directions, or swapped group/stage/site labels?
     - Zero fabricated numbers, citations, mechanisms, or unrecorded caveats?
     - Every genuine design boundary, negative result, and power-targeted effect scope preserved?
     - Every substantive outline item covered accurately in its proper epistemic lane?
   - **Anti-Defensiveness Check**:
     - Zero unverified outline items reframed as study defects?
     - Zero pre-emptive apologies, throat-clearing meta-phrases, or scattered repeated caveats across paragraphs?
     - Limitations consolidated once, concretely, and proportionally?
   - **Delivery Hygiene Check**:
     - Pure editable Discussion prose only (in `natural_text` mode): no JSON wrapper, no fenced code block, no source table, no self-assessment, no change log, no word-count footer, no conversational preamble ("以下为讨论正文：").
   - **Optional Local Audit Scripts** (for offline/development verification or when shell verification on a scratch draft is appropriate and within budget):
     - `python -B /skills/weekly-skill/scripts/check_draft.py --input <input.json> --draft <draft.txt> [--json <report.json>]`
     - `python -B /skills/weekly-skill/validate_output.py --input <input.json> --draft <draft.txt>`
     - Never paste script outputs into the final Discussion response.

## 6. Delivery Contract & Failure Handling（交付与异常处理）

- **`output_mode: "natural_text"` (default)**: Return **ONLY** the complete Discussion prose as the main response (and write to the designated output file only if the task explicitly requests a file path). Do not wrap in JSON or attach meta-commentary.
- **`output_mode: "json"`**: Only when explicitly required by the task contract, output valid JSON conforming to the specified schema (e.g., `case_id`, `result.text`, `evidence`, `status`, `uncertainties`).
- **Missing or unreadable materials**: Do not fabricate missing attachments or fake verification proofs. State the exact missing files and the scope that can be safely drafted from available materials.
- **Data conflict between materials**: Anchor quantitative claims to the primary research record (`evidence.json`/`evidence.md`). If a substantive unresolved contradiction prevents faithful drafting, explicitly report the exact conflict and affected scope rather than guessing.

## 7. Bundled Resources（配套资源）

- `references/outline-status.md` — Five-lane epistemic classification criteria and bilingual phrasing guide.
- `references/defensive-patterns.md` — Taxonomy of redundant defensive patterns vs. legitimate scientific qualification (Chinese & English).
- `references/drafting-checklist.md` — Pre-delivery audit checklist and compact bilingual worked examples.
- `scripts/check_draft.py` — Offline Python (stdlib-only) bilingual auditor checking material loading, outline coverage, unverified-to-defect leaks, categorized defensive prose, scattered disclaimers, number/citation grounding, boundary preservation, and meta-tag leakage.
- `validate_output.py` — Offline Python (stdlib-only) delivery validator for `natural_text` and `json` modes.
- `tests/run_self_tests.py` — Automated bilingual normal + adversarial + package-hygiene self-test suite.
