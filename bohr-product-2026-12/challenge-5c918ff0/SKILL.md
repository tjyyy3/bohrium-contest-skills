---
name: multi-db-search-merge
description: Plan syntax-adapted multi-database academic queries and normalize, deduplicate, merge, and audit search responses (Crossref, EuropePMC, PubMed, arXiv, OpenAlex, Semantic Scholar, publisher exports) with field-level provenance, conflict resolution, reference graph retention, and failure degradation. Offline-only; never fabricates records.
---

# 多数据库联合检索（Multi-DB Search & Merge）

## 何时使用
- 需要为同一科研问题编排多库检索语法，或将来自 Crossref / EuropePMC / PubMed / arXiv / OpenAlex / Semantic Scholar / 出版商的检索响应（含原始 API 响应或标准列表）做字段映射、去重、合并、冲突标注、来源回溯、引用图保留与覆盖缺口说明。
- 仅基于输入材料执行确定性处理；**不联网请求远程数据库，不补造缺失文献或字段**。

## Harbor / 运行时执行流程（必遵 2 步）
本 Skill 安装于 Skill 目录 `<skill_dir>`（在 Harbor 评测环境中通常为 `/skills/weekly-skill`，即本 `SKILL.md` 所在目录；切勿假设当前工作目录是 `<skill_dir>`）。

1. **检查输入材料并运行合并脚本**：
   先读取 `/input/case.json`、`/input/task.md` 并列出 `/input/` 下的真实文件（`ls /input`）：
   - 若 `/input/case.json` 已包含 `sources` / `databases` / `responses`（支持内嵌记录或指向 `/input/` 下 JSON/CSV 文件的 `file`/`path`/`response_file`），直接执行：
     ```bash
     python -B <skill_dir>/scripts/search_merge.py run --case /input/case.json --out /app/output
     ```
   - 若 `/input/` 存在未在 `case.json` 中显式引用的原始数据库响应文件（如 Crossref/EuropePMC/publisher JSON），在 `/app/work/case_adapted.json` 中保留原 `case.json` 的 `case_id`、`question`、`output_contract`、`incremental_state` 等字段并挂载各库响应路径到 `sources`，再执行：
     ```bash
     python -B <skill_dir>/scripts/search_merge.py run --case /app/work/case_adapted.json --out /app/output
     ```
   - 若任务仅需生成分库检索计划（无返回记录），执行：
     ```bash
     python -B <skill_dir>/scripts/search_merge.py plan --case /input/case.json --out /app/output
     ```
2. **契约与来源回溯自检**：
   ```bash
   python -B <skill_dir>/validate_output.py --dir /app/output --case /input/case.json
   ```
   确认输出 `"valid": true`，且 `/app/output/result.json` 与 `/app/output/merged.json` 一致、所有 `output_contract` 字段均已落盘（无对应生成器字段诚实留 `null` 并记入 `uncertainties`）。

## 核心能力与规则（与脚本 100% 一致）
1. **分库检索规划与语法审计（`scripts/db_profiles.py`）**：
   - `plan` 按 Crossref / EuropePMC / PubMed / arXiv / OpenAlex / Semantic Scholar 各自语法生成查询（`[tiab]`/`[au]`/`[dp]` vs `TITLE:`/`PUB_YEAR:` vs `ti:`/`au:` vs `query.bibliographic`）。
   - `run` 自动审计 `sources[].query` 是否机械复制同一检索式到异构库（`verbatim_cross_db_query`）、跨库语法错配（`syntax_mismatch`）、目标库缺失（`missing_target_database`）及分页截断（`pagination_truncated`：`total > returned` 或存在 `next_cursor`/`nextCursorMark`/`has_more`）。
2. **多源解析与字段标准化（`scripts/normalizers.py`）**：
   - 原生支持 Crossref（`message.items`、`title[]`、`author[{given,family}]`、`issued.date-parts`、`container-title[]`、`update-to` 撤稿信号、`reference`）、EuropePMC（`resultList.result`、`authorString`/`authorList`、`pubYear`、`journalTitle`、`abstractText`）、OpenAlex（`abstract_inverted_index` 还原、`authorships`、`referenced_works`）、PubMed、arXiv、Semantic Scholar 与 CSV/通用格式。
   - DOI/PMID/PMCID/arXiv（新旧编号与去版本号）/OpenAlex/ISBN 分类型规范化，并自动从 `url`/`id`/`externalIds`/`articleids` 提取隐含标识符。
   - 检测编码异常（`\ufffd`、控制字符）与撤稿/撤回信号（`is_retracted`、`update-to`、标题/类型标记）。
3. **两阶段去重与人工仲裁队列（`scripts/dedupe_merge.py`）**：
   - Pass 1：精确标识符（DOI/PMID/arXiv/OpenAlex/PMCID/ISBN）并查集归并。
   - Pass 2：英文 token Dice / 中文与短标题字符二元文法+序列混合相似度 >= `fuzzy_threshold`（默认 `0.85`）、年份差 <= 1（或任一侧缺年份）且姓氏+首字母匹配的作者不冲突。
   - 保护机制：极短/泛化标题（如 `Editorial`、`Erratum`）以及“标题相近但 DOI 相互冲突”的记录不自动合并；与阈值边缘样本一并进入 `arbitration_queue` 供人工仲裁。
4. **合并、完整溯源与分析**：
   - 支持 `source_priority`（库优先级）与 `field_priority`（字段列表或按字段指定库优先级的字典 `{field: [db1, db2]}`）。
   - 每条记录保留 `库—查询—原始字段映射(source_field_map)—原始片段(raw_snippet)—去重证据(dedupe_evidence)—字段来源(provenance[field])—冲突(conflicts)`。
   - 输出单库独有文献（`single_source_records`）、库间重叠矩阵（`pairwise_overlap`）、系统性缺失字段（`systematic_missing_by_db`）、保留引用图（`reference_graph` 含内部边与 `snowball_candidates`）以及增量导入状态比对（`incremental_state`）。
5. **失败降级与输出契约**：
   - 非 `ok` 来源（`rate_limited`/`timeout`/`error`/`permission_denied`）、空结果、分页截断、目标库缺失均记入 `gaps` 与 `uncertainties`。
   - 没有任何可用记录时输出 `status: "insufficient_evidence"`，绝不虚构文献；未知或未绑定 `output_contract` 字段诚实设为 `null` 并降级为 `partial`。

## 限制
- 离线处理已获取的检索响应与本地材料，不直接访问互联网；若输入本身缺原始响应，需在上层先采集或提供本地导出的响应文件。
- 极端短标题或无作者且无标识符的同题异文无法仅凭元数据自动裁决，需复核 `arbitration_queue`。
