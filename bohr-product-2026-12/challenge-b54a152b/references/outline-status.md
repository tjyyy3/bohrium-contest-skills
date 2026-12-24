# Epistemic Layering & Outline-Status Guide（提纲来源状态判定与五层写法指南）

Use this guide to classify every item from research records (`evidence.json`, `evidence.md`) and discussion outlines (`outline.md`) before drafting. Supports both Chinese and English manuscripts.

## 1. Identifying Source Status in an Outline

Inspect **explicit status tags** (prefix tags like `待核实：`, suffix tags like `（待核实）`, section headings like `## 待核实问题`, or status columns in Markdown tables) and **linguistic cues**, then cross-check every item against the primary research records:

| Lane | Explicit Outline Tags (ZH / EN) | Linguistic Cues | Cross-Check Against Research Record |
|---|---|---|---|
| **Lane 1: Established Fact** | `事实` / `已确立` / `结果` / `核心发现` / `Fact` / `Established` / `Finding` / `Result` | Concrete comparator, point estimate, interval, p-value, observed direction, phase/site result | Must match exact numbers, units, groups, and conditions in `evidence.json`/`evidence.md`. |
| **Lane 2: Genuine Boundary / Negative Result** | `边界` / `限制` / `设计` / `阴性结果` / `功效范围` / `Boundary` / `Design limit` / `Null result` / `Power scope` | Non-randomized, observational, single-center, lab/pilot scale, no significant difference, powered for effect ≥ Δ | Recorded explicitly in study design or results; **must be preserved faithfully**, never deleted as "defensive". |
| **Lane 3: Bounded Mechanism** | `机制` / `解释` / `关联` / `Mechanism` / `Interpretation` | Gene upregulation, pathway correlation, indirect clue with explicit boundary ("仅支持相关性"/"associative only") | Keep exact ceiling of causal claim; never upgrade correlation to mechanism proof. |
| **Lane 4: Unverified Question / Hypothesis** | `待核实` / `待验证` / `未验证` / `假设` / `疑问` / `Unverified` / `To be verified` / `Open question` / `Hypothesis` | "是否…", "会不会…", "可能还有其他…", "尚不清楚", "未测量", "whether…", "could X also…", "unknown", "untested" | **Absent** from results or explicitly unmeasured without being reported as a study defect. **Never rewrite as a study defect!** |
| **Lane 5: Future Recommendation** | `建议` / `后续` / `下一步` / `展望` / `作者拟` / `Recommendation` / `Future work` / `Next step` / `Planned` | "后续将在…", "下一步拟…", "建议在…验证", "future work will…", "next steps include…", "planned scale-up" | Author's intended follow-up; place in closing segment, never present as completed. |

**Fallback rule**: If an outline bullet lacks an explicit tag and has no supporting measurement in the research record, classify it as **Lane 4 (Unverified Question)**. Do not upgrade it to a Fact (Lane 1) and do not downgrade it into a Study Defect (Lane 2).

## 2. Reconciling Record vs. Outline Differences

- **Outline omits a CI, p-value, or condition that exists in `evidence.json`/`evidence.md`**: Restore the exact statistics and conditions from the primary research record.
- **Outline mentions a tentative collaborator question ("会不会受其他因素影响？")**: Keep it strictly as a Lane-4 open question ("其他潜在因素是否参与尚待检验"), NOT as a Lane-2 defect ("本研究未控制其他混杂因素，存在严重局限").
- **Outline includes a multi-stage or multi-site structure (e.g., Stage 1 vs. Stage 2, Plant A vs. Plant B, discovery vs. independent validation)**: Preserve the exact boundary of what each stage/site established; never merge findings from two stages/sites into an undifferentiated average unless the record itself reports a pooled estimate.
- **Genuine contradiction between `evidence.json` and `evidence.md`**: Anchor to the primary structured record and, if substantive enough to alter a core conclusion, flag the exact discrepancy honestly rather than silently picking one.

## 3. Bilingual Phrasing Matrix (Chinese & English)

| Lane | Recommended Phrasing (ZH) | Recommended Phrasing (EN) | Avoid (Redundant Defensive or Distorted) |
|---|---|---|---|
| **Lane 1: Fact** | 处理组产物浓度较对照组提高 2.1 g/L（95% CI 0.8–3.4）。 | Product concentration increased by 2.1 g/L in the treatment group relative to control (95% CI, 0.8–3.4). | 处理组似乎在一定程度上可能有助于提高产量，但仍需谨慎解读。 / Treatment may somewhat appear to improve yield, though caution is warranted. |
| **Lane 2: Design Boundary** | 本研究为单中心非随机设计，结论适用于当前工艺条件与样本范围。 | Because this study used a single-center, non-randomized design, inference is bounded to the observed operating window and cohort. | 诚然，本研究不可避免地存在诸多局限性，且可能受未知混杂因素影响，因此需极为谨慎地看待全部结果。 (repeated in 3 paragraphs) |
| **Lane 2: Negative Result & Power Scope** | 两组菌体量差异未达到统计学显著（p = 0.41）；在当前检验功效所针对的效应范围内，未观察到达到该阈值的差异。 | Biomass did not differ significantly between groups (p = 0.41); within the effect range targeted by the study's statistical power, no difference of that magnitude was observed. | 由于结果呈阴性且样本量可能不足，该部分结果不可靠、无法说明任何问题。 / The null result renders the findings inconclusive and unreliable. |
| **Lane 3: Bounded Mechanism** | 机制分析提示膜转运相关基因表达上调，目前仅支持相关性，尚不足以确立因果路径。 | Transcriptional profiling showed upregulation of membrane-transport genes, supporting an associative link rather than established causality. | 这证明膜转运基因上调直接导致了产量提升。 (overclaim) OR 机制完全不明，不能排除任何其他可能。 (vague dismissal) |
| **Lane 4: Unverified Question** | 其他代谢副产物是否共同影响产量，现有数据尚未检验，有待后续研究明确。 | Whether additional metabolic by-products contribute to yield was not tested here and remains a question for follow-up experiments. | **本研究的局限在于未能测量其他代谢副产物，因此结果存疑。** / **A major weakness of our study is that we failed to measure other by-products.** |
| **Lane 5: Future Work** | 后续将在中试规模开展放大验证，并进一步检验上述待核实机制。 | Next steps will evaluate scale-up performance at pilot scale and test the unexamined mechanistic hypothesis directly. | 我们已验证中试放大可行性。 (false completion) OR 未来仍需开展更大规模、多中心研究以进一步证实本研究的初步发现。 (generic cliché ignoring the outline) |

## 4. Paragraph Blueprints by Target Length

### Short-to-Medium Discussion (350–500 Chinese chars / 250–380 English words)
1. **Paragraph 1 (~40%)**: Core findings with exact point estimates, CIs/p-values, comparator groups, stages/sites, and primary null results.
2. **Paragraph 2 (~35%)**: Mechanistic interpretation (exact causal ceiling) + consolidated concrete design boundaries, validation/scale-up scope, and power-targeted effect range (stated once).
3. **Paragraph 3 (~25%)**: Unverified outline questions (framed as untested, not defects) + concrete next steps from the outline.

### Medium-to-Long Discussion (500–700 Chinese chars / 380–550 English words)
1. **Paragraph 1 (~30%)**: Principal findings across main groups/sites/stages with exact point estimates, intervals, and comparison directions.
2. **Paragraph 2 (~25%)**: Cross-site / independent validation / multi-stage synthesis and bounded mechanistic interpretation.
3. **Paragraph 3 (~25%)**: Dedicated, proportional Scope & Limitations block — non-randomized or design boundaries, negative results, statistical power's targeted effect range, and applicability window (consolidated once).
4. **Paragraph 4 (~20%)**: Open unverified questions (strictly distinguished from defects) and concrete follow-up work aligned with the author's plan.
