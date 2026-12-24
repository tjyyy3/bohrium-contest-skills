# 方法说明（检索覆盖率与遗漏分析）

## 分母

- 分母 = 冻结 `reference_set` 中**可用**（eligible）条目数。剔除 `eligible=false`、`retracted`/`is_retracted=true`，或 `reason` / `availability` / `status` 为撤稿（`retracted`/`withdrawn`/`已撤稿`）/无法获取全文/权限不足（`paywalled`/`permission_denied`/`no_access`）的条目，并记录到 `reference_set.excluded`。
- `reason` 为 `not_available_metadata_only` 的条目仍计入分母：它可以用 DOI/PMID/PMCID/arXiv/标题等元数据核对是否被检索到。若题面口径要求把不可用条目也计入分母，设置 `options.include_unavailable_in_denominator=true` 并在输出中写明。
- 同一 DOI / PMID / PMCID / arXiv ID，或同一归一化标题 + 年份（且无冲突 DOI/PMID）的重复条目去重（`reference_set.duplicates`）。
- 禁止用检索结果或"实际找到的文献"动态改变分母。

## 命中规则（按优先级）

对每条 eligible 参考条目与每条检索记录逐一比较，取最强证据：

1. **DOI 精确**：去掉 `doi:` 与 `https://doi.org/` 前缀、解码 `%2F`、转小写、去首尾标点后相等 → `doi`。
2. **PMID 精确**：`pmid` / `PMID` 字段（或 `identifiers.pmid`），去掉 PubMed URL 与 `PMID:` 前缀后相等 → `pmid`。
3. **PMCID 精确**：`pmcid` / `PMCID` / `identifiers.pmcid` 归一化为 `PMC\d+` 后相等 → `pmcid`。
4. **arXiv ID 精确**：`arxiv_id` / `arxiv` / `identifiers.arxiv` 或 `10.48550/arXiv.*` DOI 去掉版本号 `v\d+` 后相等 → `arxiv`。
5. **标题精确**：清除 HTML/JATS 标签并解码实体、NFKD 去变音、小写、非字母数字与中日韩文字替换为空格、压缩空白后完全相同 → `title_exact`（短标题且作者/年份冲突时降级为 `ambiguous`）。
6. **标题近似**：标题词集合（英文词元 + 中文 2-gram）Jaccard ≥ 0.85（`options.title_jaccard`，默认 0.85），年份（取前四位数字）相差 ≤ 1，作者姓氏/机构名有交集（支持 `Smith, J.`、`John Smith`、EuropePMC `authorString`/`authorList`、Crossref `family/given` 与机构作者） → `title_fuzzy(相似度)`。
7. 标题近似但作者或年份冲突 → `ambiguous`，需人工裁决，不计入分子。

一条参考条目被多条记录命中时：`matched_record_id` / `query_id` / `round` 取**轮次最早**的记录（同一轮按 DOI > PMID > PMCID > arXiv > 标题精确 > 标题近似）；`all_matches` 列出全部命中记录及其查询与轮次。

## 未命中归因

对每条未命中的 eligible 条目（含 `ambiguous`）依次检查，给出主分类及可选 `secondary_classifications`：

- 存在高度相似候选记录（标题 Jaccard ≥ 阈值）但作者/年份冲突（`ambiguous`）→ 直接记 `inconclusive` 并指认候选记录 ID 与冲突字段，不静默计入 confirmed `residual_omissions`。
- `source_not_indexed`：参考条目的 `indexed_by` / `sources` 与任何查询的 `source` 都没有交集（大小写、空格/符号及常见缩写归一化，如 `Europe PMC` = `EuropePMC`）。
- `time_window_cut`：全部查询均提供时间窗且条目年份落在所有查询时间窗之外（支持 `YYYY-YYYY`、`>= YYYY`、`<= YYYY`、单年）。
- `field_restriction`：全部查询只检索 `title`（或 `ti`），而条目 `venue_field` 为 `abstract`/`keywords` 或查询词元实际命中条目 `abstract`/`abstractText`/`keywords`/`keywordList` 却未出现在标题中。
- `query_term_gap`：**没有任何一条**查询的表达式或关键词与条目标题有共同内容词元（清除 `[ti]`/`TI:` 等字段语法、忽略布尔运算符 `AND/OR/NOT` 与常见虚词，中文按 2-gram）。只要有内容词元与标题相交，就不归为词项缺口。
- `identifier_anomaly`：参考条目有 `doi` 字段但 DOI 与标题都为空、DOI 不符合 `10.xxxx/...` 格式，或输入标注了 `identifier_conflict`。
- 以上证据不足时 → `inconclusive`，并写入 `uncertainties`；不得强行归因。

每条证据写到该条目相关的查询 id、查询式、字段、时间窗、来源、年份或冲突记录。

## 覆盖率与遗漏率

- `coverage = numerator / denominator`（分母为 0 时为 `null`）；`numerator` 等于 `hit_matrix` 中 `matched` 的条目数。
- `omission_rate = 1 - coverage`。
- `coverage_before_supplementary`（基线）：被**任一首轮（round ≤ 1）查询**的记录命中的 eligible 条目数 / 分母。
- `per_query[].covered_reference_items`：该查询返回并命中的 eligible 条目数（同一文献可出现在多个查询下）；`new_vs_baseline` 是其中不属于基线的条目数。
- `coverage_after_supplementary`：全部轮次之后的覆盖。
- `residual_omissions` 为补检后仍非 `inconclusive` 的未命中条目。

## 补检

- 查询（或其记录）的 `round` > 1 即为补检；记录带 `round` 而查询未标时，以记录中最大的 `round` 为准。
- 对每条补检查询，按轮次顺序依次计算：`newly_covered` = 该查询返回、且此前各轮查询（首轮及更早的补检）都没有返回的 eligible 条目数；`already_covered` = 该查询返回但此前已被覆盖的条目数；`newly_covered_ids` 列出新增条目。
- `marginal_gain = newly_covered / denominator`；`coverage_after` 是计入该查询后的覆盖率。
- 同一文献既被首轮又被补检索回时计入基线，不算补检新增；结果与 `records` 列表的排列顺序无关。
- 补检查询未新增覆盖时如实记 0；`stop_reason` 说明停止或继续依据。
