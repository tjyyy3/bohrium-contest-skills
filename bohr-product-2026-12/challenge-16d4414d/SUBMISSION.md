# 提交说明（challenge-16d4414d 论文逻辑与论证审查）

## 好任务

论文评审里最难查的不是错别字，而是“主张—证据”断裂：相关设计写成因果结论、引言承诺的机制分析结果章节没有交付、摘要与结果的样本量/指标数值对不上、强断言没有引用、引用编号在参考文献里不存在。基础 Agent 往往给通读感想或只定位到章节名，无法复核。本作品把这类高频、可检查的逻辑审查做成可复跑的 Skill：每条问题都回到原文某一句（稳定 ID + quote + 字符偏移），给出类型、严重度、判断依据和可执行的修改建议，并区分事实错误、证据不足、规范问题与建议性意见；对无法确认项标 `needs_review`，不补造结论。

## 好作品

- **入口与文件**：`SKILL.md`（name/description frontmatter + Harbor `/skills/weekly-skill` 绝对路径执行流程、规则与输出契约）、`scripts/argument_audit.py`（`inspect` / `review` / `sync` / `validate`，版本 1.2.0，纯标准库并置 `sys.dont_write_bytecode = True`）、`scripts/validate_output.py`、`README.md`、`GITHUB_URL.txt`、`tests/run_self_tests.py`、`examples/`（自造夹具与**已标注为示例**的示意输出）。
- **运行流程**：`python3 -B -X utf8 /skills/weekly-skill/scripts/argument_audit.py inspect` 检查 `/input/case.json` 与真实材料可读性（支持 md/txt/json/csv/tex/docx/html/pdf，PDF 依次回退 `PyMuPDF -> pypdf -> pdfplumber -> pdftotext`，自动扫描跳过生成物）→ `review` 全文无截断分章节/段落/句子（兼容 `Results and Discussion` 合并标题，参考文献内编号条目不误拆章节）并产出基线 `result.json` 与 `paper_structure.json` → 结合 `/input/task.md` 全文精修后运行 `sync`（自动对齐原文精确 `char_start/char_end`、顶层/`result` 镜像、`review_status`、`sources`、`change_records` 与契约绑定状态）→ `validate_output.py` 强制终检（退出码 `0` 方可交付）。
- **输出契约**：满足 `output_contract` 全部字段（支持 JSON Schema `properties`/`required`/包装 `schema`、嵌套点分路径如 `result.summary`、dict 键、list 元素、JSON 字符串与 `key=value` 文本）+ `case_id` + 诚实 `status`（`answered/partial/insufficient_evidence/input_error`）+ 有限 JSON（`allow_nan=False`）；未知或材料无法得出的契约字段输出 `null`、记入 `output_contract_unbound` 且 `status=partial`（`summary` 同步反映最终状态），绝不假 `answered`。
- **异常处理**：非法 JSON / 顶层列表 → `status=input_error`（不抛 traceback；`--strict` 退出码 2）；材料缺失或无文本层 → `insufficient_evidence`（7 项 `coverage` 全标 `not_checked`，不伪造 findings/claims）；部分不可读/单文件超 4MB 截断/契约缺失 → `partial` 且必须附 `uncertainties`；长文按全文逐句处理不截断（400 句夹具验证）。
- **适用条件与限制**：离线，不联网核对被引文献、不复算统计、不查重、不做文字润色；扫描版 PDF 无文本层会标不可读；纯中文与英文论文均支持。

## 好效果

- **本地可复现证据**：`python -B -X utf8 tests/run_self_tests.py` 通过 **167 项检查、0 失败**（23 组自造对抗夹具与负向校验矩阵）：
  - 对抗论文（横断面设计 + 因果结论 + 首次证实 + 120 vs 118 + 准确率 85 vs 70 + 引用 [3] 缺失 + 承诺“教师支持的中介作用”未交付）命中 9 条 findings/7 条 claims，所有 quote 与字符偏移逐字一致；自带 `examples/example_result.json` 直接通过 `validate_output.py`；
  - 中英文目的/疑问/让步句与词边界零误报：覆盖研究动词 + whether/if、句首 whether、remains unclear/is unknown/is uncertain/has not been answered、中文“是否/有无/能否”与“吗”问句，`Whether ..., <main clause>` 及 `Regardless of whether ..., <main clause>` 主句因果越界阳性检出；`cannot prove`/`无法证明`/`并非首次`/`一定程度`/`nevertheless`/`failed to`/`results in Table`/`all-cause mortality` 零误报；`随机抽样`/`随机森林`/`non-randomized`/`myocardial infarction` 不误触实验设计从而屏蔽因果检查；作者自身带引用强断言正确归属 `author` 并记录 `citation_support_unverifiable`；
  - 跨章节与格式鲁棒性：支持千分位样本量（`n = 1,200`）、指标多值集与 `%`/小数等价（`85%` vs `0.85`）、`Results and Discussion` 合并标题、参考文献内 `1. Author...` 编号条目不误拆章节、`[1–3]` 范围引用精确定位且排除 `[0]`/数组下标/Markdown 链接，以及 `.docx`/`.html` 纯标准库解析与 `{id: path}` 映射材料；
  - 动态契约与同步终检：JSON Schema（含嵌套 `result.summary`/`result.custom_sub`）、包装 `schema`、`key=value` 文本与 list 形状契约均准确解析；`sync` 子命令验证将 Agent 精修新增 finding 精确回填字符偏移、同步镜像并诚实将 `partial` 升级为 `answered`；12 类损坏结果（含 `NaN` 非有限 JSON、`needs_review+fact_error` 混用、无 `uncertainties` 的 `partial`、空 result、镜像、coverage、source、change_records、claim 枚举/偏移、finding 引用、布尔偏移）均被 validator 以 rc=1 拦截；
  - 随机对照试验不误报 causal_overreach（0 findings，且已检维度诚实入 `review_status.passed`）；缺材料 → `insufficient_evidence`（7 项 coverage 全 `not_checked` 且无编造）；非法 JSON / 顶层列表 → `input_error` 无 traceback；400 句长文 claims=400 不截断；零 `__pycache__`。
- **官方对照**：本机只拿到本题题面（`task.md`），未下载到平台固定 3 个案例与白板结果，因此**没有可核验的官方对比数据**，不宣称相对基础 Agent 的质量/效率增益数值；该对照由平台生成，本提交只声明本地自测通过项与失败边界。
