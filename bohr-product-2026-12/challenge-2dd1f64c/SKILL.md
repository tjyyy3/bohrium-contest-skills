---
name: literature-screen-rank
description: 按研究问题与显式纳排条款对候选文献执行确定性筛选、预印本/正式版归并、观点冲突裁定、边界分流与可解释加权排序，输出逐条原文证据定位、score_breakdown、human_review_queue、动态 output_contract 绑定的 result.json 及审计报告；绝不编造文献、字段或引文。
---

# 文献筛选与智能排序 (`literature-screen-rank`)

## 1. 用途与边界
- **适用场景**：给定研究问题、纳排条件（研究对象、人群、方法、证据类型、时间范围等）和有限候选文献快照（JSON/JSONL/CSV/TSV/BibTeX 或 `case.json` 内嵌列表），完成全记录相关性判定、分层标签、去重/版本归并、分歧/边界升级人工复核与可解释优先级排序。
- **能力边界（严禁越界）**：仅在给定本地快照上离线执行；不做联网数据库检索、不宣称全库召回、不绕过权限限制、不臆测缺失摘要/年份/研究类型、不伪造人工评审结论。

## 2. 标准执行流程（Harbor / 本地通用）

> 实际输入文件（`/input/case.json`、`/input/task.md` 及引用的本地数据文件）是唯一事实依据；务必先读取实际文件，再决定运行模式。脚本路径在 Harbor 中位于 `/skills/weekly-skill/`，本地直接位于本 Skill 根目录。

### Step 1：检查输入结构、字段完整度与 `output_contract`
```bash
python -B -X utf8 /skills/weekly-skill/scripts/screen.py inspect --case /input/case.json
```
核查返回结果中的：`top_level_keys`、`output_contract_fields`、`inclusion_clause_count`、`criteria_conflicts`、`raw_candidate_count`、`duplicate_groups_detected`、`missing_field_counts`、`records_with_opinions`、`access_limitations` 与 `recommended_mode`。同时通读 `/input/task.md`（若存在）。

### Step 2：按输入形态选择模式
- **模式 A（直接确定性规则筛选）**：`case.json` 已提供清晰的结构化 `criteria`（`inclusion_criteria`/`include`、`exclusion_criteria`/`exclude`、`time_range`、`study_types` 等），直接进入 Step 3。
- **模式 B（Agent 语义条款规划 + 机械原文核验，强烈推荐用于自然语言问题/真实论文摘要/复杂研究设计）**：
  1. 逐条阅读所有候选文献与 `task.md`，将研究问题形式化为显式条款 `I1..Ik`（标注 `dimension`、`required`、`weight`、`phrases`）和 `E1..Em`（标注 `hard`），写入 `/app/work/screening_plan.json`（完整 schema 见 `references/criteria_and_scoring_spec.md`）。
  2. 对需要语义判定的记录，在 `record_assessments` 中填写逐条款判定及**直接从原始标题/摘要复制的逐字原文片段（`quote`）**。
  3. 执行 Step 3 时传入 `--plan /app/work/screening_plan.json`：`screen.py` 会对每条 `quote` 做**机械原文字符偏移核验**；未在原始字段中找到的引文会被自动拒绝并标记 `unverified_plan_quote`，防止任何引文幻觉进入交付物。

### Step 3：运行筛选、版本归并、冲突裁定与加权排序
```bash
python -B -X utf8 /skills/weekly-skill/scripts/screen.py run \
  --case /input/case.json \
  --out /app/output \
  [--plan /app/work/screening_plan.json] \
  [--top K]
```

### Step 4：独立严格校验（交付前必跑）
```bash
python -B -X utf8 /skills/weekly-skill/validate_output.py --dir /app/output --case /input/case.json
```
确认 `valid == true`、`errors == []`（覆盖率守恒、分数精确加和、7 级排序单调性、原文字符偏移核验、冲突/待定升级不变量及动态 `output_contract` 全满足）。

## 3. 核心判定规则与方法

1. **双层分层标签体系**：
   - `label`: `core_evidence` | `method_reference` | `pending` | `exclude`
   - `decision`: `retain` | `pending` | `exclude`
   - `relevance_tier`: `direct` | `indirect` | `uncertain` | `irrelevant`
   - `triage_bucket`: `auto_retain` | `borderline_review` | `conflict_adjudication` | `insufficient_info` | `auto_exclude`
   - 完整标题+实质摘要且 0 命中纳入条款的无关文献直接归入 `exclude`（`no_inclusion_criteria_matched`），避免撑大待定区；缺标题/缺摘要/无实质占位摘要（如 `"No abstract available"`、`"暂无摘要"`）或活动 `time_range` 下缺年份的匹配文献一律归入 `pending` 且 `needs_human=true`。
2. **显式条款台账与原文证据**：
   - 每条记录输出完整 `clause_evaluations`（逐项列出 `I1..Ik`、`E1..Em`、`E_TIME`、`E_STUDY_TYPE` 状态）。
   - 英文词边界匹配 + 中英文否定/修辞语境豁免（如 `"并非综述"`、`"We briefly review"` 不误触发硬排除，记录 `contextual_exclude_term_ignored`）。
   - 每条证据附带 `field, matched_phrase, matched_text, quote, char_start, char_end, verbatim_verified=true`，保证 `raw[char_start:char_end] == quote`。
3. **标题关键词陷阱防护与精确 100 分加权排序**：
   - 5 项归一化权重（总和严格 100.0，可经 `criteria.weights` 自定义）：`inclusion_coverage (45)` + `evidence_depth (20)` + `study_design_fit (15)` + `temporal_relevance (10)` + `metadata_integrity (10)`。
   - 仅在标题命中、摘要无直接证据的文献在 `evidence_depth` 上降至 `0.35` 并降级为 `method_reference` + `title_only_match_risk` + `needs_human=true`。
   - 每条输出 `score_breakdown`；硬排除文献 `score = 0.0`，同时保留 `pre_exclusion_score` 供复核。
   - 7 级确定性平局消解：`label_priority → score ↓ → inclusion_matched_count ↓ → abstract_evidence_count ↓ → confidence_score ↓ → year ↓ → id ↑`，显式输出 `rank`、`competition_rank`、`tie_group_id`、`tie_breaker_used` 及 `--top K` 截断时的 `cutoff_boundary_ties`。
4. **去重与预印本/正式版智能归并**：
   - 按归一化 DOI → arXiv ID → 去版本后缀规范标题（支持预印本到正式版 `<=3` 年跨度与不同 DOI）→ 高相似度近重复标题+作者重叠聚类。
   - 优先提升正式发表版本（`published > unknown > preprint`）为规范主记录；仅从同簇成员补齐空缺字段，完整保留 `merged_ids`、`merged_versions`、所有来源观点及版本冲突标记（区分正常 `preprint_to_published_year_lag` 与异常 `version_year_conflict`）。
5. **观点分歧与异常降级**：
   - 自动汇总记录内嵌 `opinions`/`annotations`、顶层 `reviewer_opinions` 及重复导出的不同 `existing_label`；存在 `retain` vs `exclude` 冲突或观点与规则矛盾时，升级 `pending` (`triage_bucket="conflict_adjudication"`, `needs_human=true`)，保留 `suggested_label` 与可执行 `human_review_prompt`。
   - 自动检测并降级处理：空候选（`insufficient_evidence`）、缺失纳入条件、矛盾标准（倒置 `time_range`、纳排词重叠、研究类型冲突）、畸形条目、缺失外部文件/离线链接限制（记录至 `access_and_scope_limitations`）、未绑定 `output_contract` 字段（置 `null` 并降级为 `partial`，绝不编造）。

## 4. 交付产物
- `/app/output/result.json`：完整顶层契约（含 `case_id`、`status`、`status_reason`、`result`、`claims`、`uncertainties`、`sources`、`errors`、`change_records` 以及 `case.output_contract` 要求的全部顶层字段）。
- `/app/output/screened.json`：与 `result.result` 一致的核心筛选排序结果。
- `/app/output/screening_report.md`：供人工快速复核的结构化 Markdown 审计报告。

## 5. 资源与参考
- 详细评分公式与 `screening_plan.json` 规范：`references/criteria_and_scoring_spec.md`
- 最小调用示例（仅作接口示意）：`examples/minimal_case.json`、`examples/minimal_expected_summary.md`
- 自动化自测与本地消融对照：`tests/run_self_tests.py`、`tests/run_ablation.py`
