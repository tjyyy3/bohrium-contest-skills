# 好任务

在科研检索得到一批候选文献后，研究者真正耗时的不是“拿到清单”，而是**判断哪些文献真正契合研究问题与方法条件、排除噪声与重复版本、并把最核心的证据排到最前面审阅**。现有排序与简单关键词筛选普遍存在四类痛点：

1. **标题词面陷阱**：仅标题出现关键词但研究对象、人群或方法不匹配的文献被排到前列，而真正有摘要实证支撑的核心文献被埋在后面。
2. **综述与原始研究混杂、预印本与正式发表版割裂**：综述/评述与实验研究混在一起；同一项研究的 arXiv/bioRxiv 预印本与不同 DOI、跨年发表的正式版被当成两篇独立记录。
3. **筛选过程不可复核**：只给分数或顺位，缺少逐条纳排条款命中记录、原文逐字证据定位与平局消解依据，换一批文献或他人复查时难以验证。
4. **冲突与缺失处理粗糙**：摘要缺失或仅为占位文本（如 `"No abstract available"`）、时间窗下缺少年份、审稿人/多库导出标注分歧、甚至纳排标准本身矛盾时，要么静默臆测，要么把全部无关文献都堆进待定区导致人工复核成本居高不下。

本任务聚焦**有限候选文献快照上的相关性判定、显式条款筛选、预印本/正式版归并、观点冲突裁定、边界分流与可解释加权排序**；明确不做联网数据库检索、不宣称全库召回，也不编造缺失元数据或未提供的全文证据。

# 好作品

`literature-screen-rank`（纯 Python 3 标准库，零外部依赖、零网络访问）由 5 个协同模块组成：

1. **双模式执行规范（`SKILL.md` + `references/criteria_and_scoring_spec.md`）**：
   - 先执行 `scripts/screen.py inspect --case /input/case.json` 检查输入键、`output_contract` 字段、候选数量、缺失字段、重复线索与观点记录。
   - **模式 A（直接确定性规则）**适用于已给出结构化 `criteria` 的案例；**模式 B（Agent 语义条款规划 + 机械原文核验）**适用于自然语言研究问题与复杂论文摘要：Agent 读取实际材料后生成 `/app/work/screening_plan.json`（显式 `I1..Ik`/`E1..Em` 条款及逐字原文引文），引擎对每条引文做机械字符偏移校验，未在原文中出现的引文一律拒绝并标记 `unverified_plan_quote`。
2. **核心筛选、归并与排序引擎（`scripts/screen.py`）**：
   - **多格式离线输入**：支持 `case.json` 内嵌列表及外部 `.json`/`.jsonl`/`.csv`/`.tsv`/`.bib` 候选清单，自动关联记录内嵌及顶层 `opinions`/`reviewer_opinions`/多导出 `existing_label`。
   - **显式纳排条款台账与原文逐字证据**：逐条输出 `clause_evaluations`（`I1..Ik`、`E1..Em`、`E_TIME`、`E_STUDY_TYPE`）；采用英文词边界匹配与中英文否定/修辞语境豁免（如 `"并非综述"`、`"We briefly review"` 不误触发硬排除）；每条证据附带 `field, matched_phrase, matched_text, quote, char_start, char_end, verbatim_verified=true`，严格满足 `raw[char_start:char_end] == quote`。
   - **智能去重与预印本/正式版归并**：按归一化 DOI → arXiv ID → 去版本后缀规范标题（支持预印本到正式版 1–3 年跨度与不同 DOI）→ 高相似近重复标题+作者重叠聚类；优先提升 `published` 为规范主记录，仅从同簇成员补齐空缺字段，完整保留 `merged_ids`、`merged_versions`、所有观点及版本冲突标记（区分正常 `preprint_to_published_year_lag` 与异常 `version_year_conflict`）。
   - **冲突裁定与边界分流**：将 `retain` vs `exclude` 标注/导出分歧、观点与规则矛盾、缺失/占位摘要、活动 `time_range` 下缺年份、矛盾纳排标准升级至 `pending` 与 `human_review_queue`，输出 `triage_bucket`、`confidence_score`、`suggested_label` 与可执行 `human_review_prompt`；完整标题+实质摘要且 0 命中纳入条款的无关文献直接归入 `exclude`（`no_inclusion_criteria_matched`），避免撑大待定区。
   - **精确 100 分加权评分与 7 级平局消解**：`inclusion_coverage (45) + evidence_depth (20) + study_design_fit (15) + temporal_relevance (10) + metadata_integrity (10)`，对仅标题命中无摘要支撑的记录将 `evidence_depth` 降至 `0.35` 并降级提示复核；输出逐项 `score_breakdown`；按 `label_priority → score ↓ → inclusion_matched_count ↓ → abstract_evidence_count ↓ → confidence_score ↓ → year ↓ → id ↑` 稳定排序并披露 `competition_rank`、`tie_group_id`、`tie_breaker_used` 及 `--top K` 边界平局 `cutoff_boundary_ties`。
   - **动态 `output_contract` 绑定与三件套产物**：自动绑定 `case.output_contract` 声明的顶层字段（无确定性绑定者置 `null` 并如实降级为 `partial`），输出 `result.json`、`screened.json` 与可读审计报告 `screening_report.md`。
3. **独立严格校验器（`validate_output.py`）**：交叉校验覆盖率守恒（`unique + merged + skipped == total`）、权重与分数精确加和、7 级排序单调性、基于原始 `case.json` 的逐字字符偏移复核、待定/冲突必设 `needs_human=true` 不变量及动态 `output_contract` 完整性。
4. **最小示意示例与自动化自测/消融基准**：`examples/minimal_case.json`、`examples/minimal_expected_summary.md`、`tests/run_self_tests.py`、`tests/run_ablation.py`。

# 好效果

以下全部数据均由本机实际运行 `python -B -X utf8` 脚本获得，所用测试与消融套件均为**本地合成对照夹具**（明确不是平台正式测评用例或官方基准分）：

## 1. 端到端自测与严格校验（`python -B -X utf8 tests/run_self_tests.py`）
- **结果：`RESULT 10/10 passed`（退出码 0）**，每组测试均同步通过 `validate_output.py --dir ... --case ...` 严格校验（`valid=true, errors=[]`）。
- 覆盖场景：最小示例全流程、`-inspect` 模式检查、空候选降级（`insufficient_evidence`）、预印本在前时正式版规范提升、中英文否定与修辞豁免 + 多库导出标签冲突 + 畸形条目跳过、矛盾标准检测（倒置 `time_range` / 纳排词重叠 / 研究类型冲突）、大量同分 7 级平局与 `--top K` 边界平局披露、动态 `output_contract` 绑定与未绑定字段如实降级、外部 CSV 与顶层 `reviewer_opinions` 加载、以及 `screening_plan.json` 真实引文核验与伪造引文机械拒绝。

## 2. 本地可控基线与消融对照（`python -B -X utf8 tests/run_ablation.py`）
在 3 个跨领域本地合成基准（`Suite1_Biomedical_Plasma`、`Suite2_Materials_MLIP`、`Suite3_Bilingual_Climate`，共 36 条原始记录 → 32 篇标准去重后文献，含预印本/正式版对、标题词面陷阱、否定/修辞语境、占位摘要、缺年份、多库与审稿人冲突及无关噪声）上，对比 4 个系统：

| 系统 | Label Accuracy | Macro-F1 | NDCG@5 | MRR (Core) | Dedupe F1 | Conflict Recall | Pending 队列 (标准=6) | 原文偏移核验率 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_naive_keyword`（纯关键词频次排序） | 0.5636 | 0.4917 | 0.7287 | 0.7778 | 0.0000 | 0.0000 | 0 | 0.0000 |
| `B1_v1_minimal`（原最小规则版本） | 0.4364 | 0.4337 | 0.5011 | 0.4444 | 0.4000 | 0.0000 | 8 | 0.8081 |
| `A1_no_merge_triage`（去掉预印本归并与冲突升级） | 0.9061 | 0.8667 | 0.9278 | 1.0000 | 0.0000 | 0.0000 | 3 | 1.0000 |
| **`Full_Skill_v2`（本次完整作品）** | **1.0000** | **1.0000** | **0.9911** | **1.0000** | **1.0000** | **1.0000** | **6** | **1.0000** |

对照结论：
- 相比 `B0_naive_keyword` 与 `B1_v1_minimal`，`Full_Skill_v2` 在本地基准上将标签准确率由 `0.5636`/`0.4364` 提升至 `1.0000`，`NDCG@5` 由 `0.7287`/`0.5011` 提升至 `0.9911`，`MRR (Core)` 达 `1.0000`，同时把 `B1` 膨胀到 8 条的待定区精准收敛到与标准一致的 6 条（且 100% 召回全部冲突与信息不足记录）。
- 消融项 `A1_no_merge_triage` 与 `Full_Skill_v2` 对比直接证明：预印本/正式版归并（`Dedupe F1: 0.0000 → 1.0000`）与观点冲突升级（`Conflict Recall: 0.0000 → 1.0000`）对核心文献去噪、排序质量（`NDCG@5: 0.9278 → 0.9911`）和风险控制均有显著独立增益；原文偏移机械核验使引文真实可复查率达到 `1.0000`。

## 3. 交付物边界与已知限制
- 本提交包仅包含纯 UTF-8 文本文件（11 个文件，总计约 0.20 MB，无 `__pycache__`、无二进制、无符号链接、无密钥）。
- 限制：模式 A 规则匹配对高度改写的隐式语义表述仍需同义词表或切换至模式 B（`--plan`）；仅基于输入快照离线筛选，不含在线检索与未提供全文的解析。
