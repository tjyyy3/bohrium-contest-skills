# SUBMISSION

## 好任务

科研写作的“保真改写”最容易流于表面：如果只做同义词替换或删几句开头套话，往往没解决句子结构冗余与空洞拔高问题；反过来，若放手大幅润色，又极易踩中科研写作的六类红线——把“拟验证/构造示例/待冻结阈值”写成已完成实验、把相关性写成因果、丢掉例外条件（如特定性状例外）、挪动引文归属、篡改数值边界，或越界修改未编号的只读上下文。

本 Skill 面向“编辑已圈定编号句段（`E01`–`E08` / `E09`）的科研稿件保真改写”任务：
- **适用对象与场景**：中/英文可行性报告（`feasibility_report`）、实证研究论文（`empirical_research`）以及质性/课堂互动话语分析论文（`qualitative_interaction`）中的局部去 AI 味改写。
- **典型输入与期望产出**：输入为含编辑指令的 Word 原稿（`.docx`）或 `input.json` / 结构化案例 JSON；产出为符合统一外层字段（`case_id`、`result`、`evidence`、`status`、`uncertainties`）的机器可读结果，包含每段可直接粘贴替换的 `replacement_text` 与逐项可回溯的 `fidelity_checklist`。
- **明确不处理的情况**：不修改未编号段落或锁定范围；不从零代写整篇论文；当缺少对应 `.docx` 原件、目标段为空或指令冲突时，不编造事实或结果，而是如实输出 `unable_to_determine` 或 `partial` 并在 `uncertainties` 说明缺项与影响。

## 好作品

整个 Skill 包采用纯 Python 3 标准库实现（零外部依赖、离线可用），由说明文档、可配置规则与确定性校验工具链协同完成“提取—诊断—改写—审计—校验”五步闭环：

1. **入口与文档体系**：
   - `SKILL.md`：定义 YAML frontmatter、端到端五步流程、No-Op/轻改保留闸门（如 `C01` `E01` 类已清楚句段允许原样保留并写明理由）、六大保真红线、以及 `success`/`partial`/`unable_to_determine`/`failed` 状态口径。
   - `README.md`：提供独立运行命令、参数配置说明、故障排查与边界限制。
   - `references/fidelity-redlines-and-tactics.md` 与 `references/output-contract.md`：分别沉淀六类重大保真错误对照示例、重复 vs. 必要复现区分策略，以及 `result.json` 输出契约。

2. **规则与脚本分工**：
   - `config/rewrite_rules.json`：集中管理中/英双语 AI 特征规则（套话开头、空洞拔高、机械连接词、泛化动词）、体裁语气配置与保护锚点词表（待验证/拟定标记、已完成标记、弱化模态、强因果/全称词、否定与例外条件、比较方向词）。
   - `scripts/common.py`：提供严格 UTF-8 读写、SHA-256 校验、规则加载、双语句子切分及数值/引文提取。
   - `scripts/docx_extract.py`：基于 `zipfile` + `xml.etree.ElementTree` 解析 `.docx` 正文段落、表格、黄色高亮（`w:highlight`/`w:shd`）及原生批注（`word/comments.xml`），自动对照 `input.json` 校验 SHA-256，并将编号目标段与只读上下文（附 SHA-256 指纹）分离。
   - `scripts/ai_pattern_detector.py`：定位指定 AI 特征、区分有害套话重复与必要技术/数值复现、提取保护锚点并判定 `no_op_candidate`。
   - `scripts/fidelity_auditor.py`：对每段 `(original_text, replacement_text)` 执行确定性差异审计（占位符、数值与比较符、引文数量及跨句/局部子句归属、研究状态升级、因果与全称拔高、否定/例外丢失、方向翻转、AI 特征前后对比及只读上下文哈希校验），汇总 `fidelity_checklist` 与 `uncertainties`；明确把确定性规则作为可定位事实报告，而非替代人工/LLM 语义终审。
   - `scripts/validate_output.py` & `scripts/run_pipeline.py`：提供 `extract`/`diagnose`/`audit`/`validate` 统一 CLI，并在 `validate_output.py` 中独立复核数值、引文、状态一致性与提交包文本卫生规范。

3. **新案例复用方式**：对新 `.docx` 或 `input.json` 仅需通过 `--genre`、`--language`、`--no-op-ids`、`--locked-ids`、`--expected-targets` 或自定义 `--rules` 即可直接复用到新体裁与新编号范围。

## 好效果

所有验证均在本地离线环境通过 `python -B -X utf8` 实际执行（公开下载包仅含 `input.json` 与 `common/`，不含官方隐藏或公开 `.docx` 原件，因此未编造任何官方固定案例或 P01 的运行分数）：

- **自测套件（`tests/run_self_tests.py`）**：共 **12 项单元测试全部通过**（`OK`）：
  1. **中文端到端流程（`DEMO-ZH`）**：`E01` 自动识别为 `no_op_candidate` 并原样保留（`preserved_verbatim`）；`E02`/`E03` 清除套话与重复后检测到的 AI 特征降至 `0`，保留性状方向、种子质量例外、`p < 0.05` 及 `(Zhang et al., 2023)` 引文落点，最终输出 `status = "success"` 且 `validate_output.py` 报告 `VALID (0 errors, 0 warnings)`。
  2. **英文课堂互动场景（`DEMO-EN`）**：清除 `In recent years...`、`pivotal role`、`Needless to say` 等特征，保持学生自述与观察互动序列区分、`constructed example` 状态及 `(Li, 2022)` 归属，`status = "success"`。
  3. **OOXML `.docx` 解析与 SHA-256 核验**：在临时目录生成含正文、表格、`yellow` 高亮与 `word/comments.xml` 批注的合成 `.docx`，成功提取目标段、高亮文本、批注作者与内容及只读上下文哈希；当 `input.json` 的 SHA-256 不一致时正确发出警告；当 `.docx` 文件缺失时诚实返回 `extraction_status = "missing_material"` 与 `status = "unable_to_determine"`。
  4. **六类保真红线与越界拦截**：对因果拔高（`必然导致`）、计划/示例升级为已完成（`拟`→`已验证`）、数值篡改（`2.5%`→`5.0%`）、引文丢失与跨句挪位、例外条件删除（`存在例外`丢失）、比较方向翻转、锁定段/只读上下文篡改、以及占位符（`[TODO]`）与缺段输出，均准确触发 `critical` 告警并拒绝输出 `status = "success"`。
  5. **鲁棒性与包规范检查**：验证了空目标列表（`unable_to_determine`）、畸形 JSON 与非 UTF-8 字节流（返回退出码 `2` 且不崩溃），以及包卫生自检（纯 UTF-8 文本、无二进制与缓存目录、文件数与体积均在上限内、`SKILL.md` frontmatter 与 `SUBMISSION.md` 三节完整）。
- **已知局限性**：
  1. 本地尚未接触官方 `C01`–`C03` 与 `P01` 的 `.docx` 实体文件，实际 Word 排版中的复杂合并单元格或自定义批注样式仍需在真实运行环境进一步确认。
  2. 确定性脚本仅能根据显式词表与模式定位数值、引文及典型状态/因果/方向词变化；对于不触发显式词表的隐晦语义改写，仍需结合代理（LLM）逐句复核才能作为最终判断。
