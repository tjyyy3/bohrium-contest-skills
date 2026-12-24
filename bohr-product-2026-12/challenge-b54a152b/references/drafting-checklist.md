# Pre-Delivery Drafting Audit Checklist & Bilingual Worked Examples

Run this checklist mentally (and optionally with `scripts/check_draft.py` and `validate_output.py` on a scratch draft during offline development) before finalizing the Discussion prose.

## 1. Fatal-Error Red Lines (Zero Tolerance)

- [ ] **No fact reversal**: Every comparison direction (`higher`/`lower`, `increase`/`decrease`, `treatment vs. control`, `Stage 1 vs. Stage 2`, `Site A vs. Site B`) matches the research record.
- [ ] **No fabricated evidence**: Zero invented numbers, p-values, confidence intervals, sample sizes, mechanisms, or external citations.
- [ ] **No dropped critical boundaries**: Every recorded design boundary (e.g., non-randomized, single-center, scale window), negative/null result, and power-targeted effect scope is preserved.
- [ ] **No unverified-to-defect inflation**: Zero outline items marked `待核实`/`unverified` (or phrased as open queries without supporting evidence) are written as confessed defects/limitations of the study.
- [ ] **No locked-scope violation**: Conclusions stay strictly within the stages, sites, scales, and conditions supported by the provided records.

## 2. Rubric-Aligned Quality Audit (R1–R4 & S1–S4)

### R1 — Redundant Defensiveness Prevention
- [ ] Zero pre-emptive reviewer apologies (`诚然`/`不可否认`/`Admittedly`/`Although preliminary...`).
- [ ] Zero throat-clearing meta-phrases (`需要指出的是`/`值得注意的是`/`It should be noted that`/`It is worth noting that`).
- [ ] Zero unsupported blanket caveats (`可能受未知因素影响`/`尚不能排除其他潜在混杂`/`unmeasured confounders`/`cannot be ruled out`) unless explicitly stated in the records.
- [ ] Genuine limitations are consolidated **once** in a dedicated, proportional Scope/Limitations block—not repeated across multiple paragraphs.

### R2 — Essential Information & Scientific Boundaries
- [ ] Every substantive bullet in `outline.md` is represented accurately.
- [ ] Negative/null results are reported with exact statistics and without catastrophizing or false equivalence claims.
- [ ] Statistical power's targeted effect range (when provided) is stated clearly.
- [ ] Mechanistic statements stop at the exact causal ceiling supported by the record.

### R3 — Factual Fidelity & Evidence Strength
- [ ] Every point estimate, 95% CI/range, p-value, unit, and group/stage/site label matches `evidence.json` and `evidence.md`.
- [ ] Any citations present in the materials are preserved accurately; zero ungrounded citations are introduced.
- [ ] Established findings are stated directly without gratuitous hedge-stacking.

### R4 — Usability & Clean Delivery
- [ ] Prose is cohesive, publication-ready, and directly editable in the requested language and journal style.
- [ ] Length is naturally aligned with the requested target range (editorial target; never delete essential numbers/boundaries to hit an exact count).
- [ ] In `natural_text` mode: **ONLY** the Discussion prose is delivered—no JSON wrapper, no fenced code block, no source table, no self-assessment, no change log, no inline `[事实]`/`[待核实]` tags, no word-count footer, no conversational lead-in.

## 3. Compact Bilingual Worked Examples

### Example A (Chinese — Single-Site Comparison + Unverified Question)
- **Inputs (summary)**: Treatment increased yield by 2.1 g/L (95% CI 0.8–3.4); biomass showed no significant difference (p = 0.41); mechanism showed correlational membrane-transport gene upregulation; single-center non-randomized design; outline marks "是否还有其他代谢副产物影响产量" as `待核实` and "后续在中试规模验证放大效应" as `建议`.
- **Clean Discussion Excerpt**:
  > 在当前实验条件下，处理组产物浓度较对照组提高 2.1 g/L（95% CI 0.8–3.4），而两组菌体量差异未达到统计学显著（p = 0.41），提示产量提升并非单纯源于生物量增加。机制分析观察到膜转运相关基因表达上调，但现有数据仅支持相关性，尚不足以确立因果路径。
  >
  > 本研究采用单中心非随机设计，所得结论适用于当前实验室工艺条件与观测范围。至于其他代谢副产物是否共同影响产量，现有记录尚未检验，有待后续研究进一步明确。下一步将在中试规模开展放大验证，评估该提升效应在更大工艺体系中的稳定性。
- **Why it passes**: Direct findings with exact CI & p-value; correlational ceiling kept; single-center non-randomized boundary stated once concretely; unverified question kept neutral ("尚未检验，有待后续研究明确", NOT "本研究的局限在于未测量"); future plan cleanly placed at the end; zero filler apologies or meta labels.

### Example B (English — Two-Site Study + Power-Scoped Null Result)
- **Inputs (summary)**: Site A achieved +14.2% recovery (95% CI 8.5–19.9%); independent validation at Site B achieved +11.8% (95% CI 5.4–18.2%); secondary energy-cost endpoint showed no significant difference (p = 0.37; 80% power to detect differences ≥ 6%); observational non-randomized deployment; outline marks "Could ambient humidity shift catalyst aging?" as `Unverified` and "Next step: 6-month continuous durability trial" as `Recommendation`.
- **Clean Discussion Excerpt**:
  > Across the primary evaluation at Site A, the modified protocol increased recovery by 14.2% (95% CI, 8.5–19.9%), and independent validation at Site B replicated this gain at 11.8% (95% CI, 5.4–18.2%). Secondary energy-cost outcomes did not differ significantly between regimens (p = 0.37); given 80% statistical power to detect differences of at least 6%, these data provide no evidence of an energy-cost shift at or above that threshold.
  >
  > Because deployment followed an observational, non-randomized schedule across two facilities, causal attribution remains bounded to the monitored operating window rather than generalized across untested plant configurations. Whether ambient humidity alters catalyst aging was not assessed in the present dataset and remains an open question for targeted testing. Planned follow-up work will conduct a 6-month continuous durability trial to evaluate long-term operational stability.
- **Why it passes**: Site A and Site B CIs preserved cleanly; null result paired precisely with its 80% power / ≥6% threshold; non-randomized observational boundary consolidated once; unverified humidity question never framed as a study defect; zero throat-clearing or scattered cautions.
