# 学术语言润色 Skill 提交说明（`product-arena-02-7051d92d`）

## 好任务

学术语言润色与通用文本改写的核心区别在于：**通顺只是表层要求，科学原意、限定强度与可核验的修改溯源才是底线**。在真实科研场景下，基础通用 Agent 直接润色论文、基金申请书或审稿回复时，高频出现四类典型失败：

1. **改不准（语法与搭配残余或掩盖）**：长难句、冠词/介词、主谓一致、中译英直译腔与冗余连接词未被真正修正，或通过整段改写掩盖局部句法问题。
2. **说不像（文体错位与术语漂移）**：混淆期刊论文、基金标书、学位论文、英文摘要与审稿回复的语域要求（引入口语化或宣传化词汇）；同一术语在引言、方法与图注间写法漂移，或缩写先使用后定义。
3. **改坏了（隐性语义越界与事实损伤）**：润色过程中悄悄删掉限定词（如将 `may suggest`、`approximately`、`在一定程度上` 改写为肯定或绝对断言）、将相关性（`associated with` / `相关`）升级为因果性（`causes` / `导致`）、丢失否定或条件边界（`not`、`without`、`only if`、`respectively`）、甚至顺手改动数值、量纲（`mg/mL` 误作 `mg/L`）、引用编号与图表索引。
4. **讲不清（不可复核）**：只给出笼统写作建议或整段重写结果，缺乏逐句“原文—改文—修改类型—修改理由”对照与人工确认标记，作者无法判断某处修改是纯粹改善表达还是改变了科学主张。

围绕上述四个真实痛点，本 Skill 面向实际学术稿件与约束输入，以“确定性前置保护 + 受控语义编辑 + 7 轴不变量后验审计”的闭环交付可直接使用的改稿与可逐条核验的修改清单。

## 好作品

本作品交付一个轻量、纯 Python 3 标准库优先、完全离线可验证的 Skill 包（共 12 个纯 UTF-8 文本文件，无外部必填依赖），结构如下：

- **指令入口与声明式规则**：
  - `SKILL.md`：定义清晰的强制两步 CLI 工作流（`run_edit_pipeline.py` 与 `validate_output.py`），通过 `/skills/weekly-skill/scripts/...` 路径无关调用，适配 Harbor + DeepSeek Harness 的预算约束与增量落盘机制。
  - `references/editing_rules.json`：声明式配置 5 类学术文体（期刊论文、基金申请书、审稿回复、学位论文、摘要）禁用模式、中英文限定词/绝对词词表、因果与相关线索词表、否定与条件限定词表、中式英语/套话/重复词检测规则及标准不确定性编码。
  - `examples/minimal_case_example.md`：提供最小合成调用示例，清晰标注为示意输入与示意输出。
- **确定性核心模块（`scripts/lib/`）**：
  - `ingest_and_contract.py`：采用 schema 无关与容错设计，自动发现并解析 `/input/case.json`、`/input/task.md`、动态 `output_contract` 及多种格式稿件（`.md`、`.tex`、`.txt`、`.json`、`.csv`、标准库解析 `.docx`，并支持 `fitz`/`pypdf`/`pdftotext` PDF 文本提取降级）；支持从 `case.json`、外部 JSON/CSV/MD 术语表及 `task.md` 表格解析术语并检测**内部术语冲突（`GLOSSARY_CONFLICT`）**；在保留段落/标题/表格/图注/LaTeX 环境结构的基础上执行分句、缩写首次定义顺序核查与**可逆语法保护掩码**（`⟦MATH_xxx⟧`、`⟦CIT_xxx⟧`、`⟦REF_xxx⟧`、`⟦CODE_xxx⟧`、`⟦URL_xxx⟧`）。
  - `invariant_auditor.py`：执行前置句法/套话/文体提示（`lint_sentence`）与后验 **7 轴确定性不变量审计**（未还原掩码、数值与单位守恒、引用与图表交叉引用守恒、限定词/谨慎语气守恒与防夸大、因果与相关防升级、否定与条件/量词边界守恒、锁定术语与禁用变体一致性及最小编辑比/疑似截断检测）。
- **两步强制 CLI 工作流（`scripts/`）**：
  - 命令 1（`run_edit_pipeline.py`）：第一阶段生成不可变快照 `/app/work/case_snapshot.json` 与携带不变量和 lint 提示的工作区 `/app/work/edit_workspace.json`；Agent 仅需输出修改句子的 `/app/work/edits.json`（及可选文体选择 `register_choice`、术语冲突裁决 `glossary_resolutions` 与自定义契约字段 `extra_output_fields`），再次运行命令 1 即可无损还原掩码、重建完整可编辑稿件 `polished_manuscript.<ext>`、执行 7 轴审计并生成 `edit_log.md`、`edit_log.json`、`glossary.json`、`edit_diff.txt`、`audit_report.json` 与兼容动态 `output_contract` 的 `result.json`。
  - 命令 2（`validate_output.py`）：强制校验有限 JSON、动态 `output_contract` 字段与文件覆盖、产物非空、零掩码泄漏、改句必具理由以及诚实状态守卫（空输入不得报 `completed`，存在未解决 `CRITICAL` 问题、术语冲突或截断标记时禁止虚报 `completed`）。

## 好效果

说明：以下仅汇报本地离线自动化自测套件（`tests/run_self_tests.py`）的实际执行验证范围与结果，不包含也不虚构赛事平台 3 个固定隐藏案例的正式评测分数或白板对照得分。

- **离线自动化自测全覆盖（`python -B -X utf8 tests/run_self_tests.py`）**：
  - 覆盖正常学术润色端到端流程（英文期刊稿件、LaTeX 含公式/引用、中文论文与中译英）、术语冲突裁决、未知文体显式提示、中英日混排保留、空输入/二进制损坏/截断文本诚实降级、多种动态 `output_contract`（列表型、JSON Schema `properties`/`required` 型、自定义字段与自定义必需文件型）、以及针对不变量破坏型改写（删减限定词、因果升级、量纲篡改、否定丢失、引用/图号变动、掩码泄漏、缺理由修改、虚报 `completed` 状态）的对抗拦截测试，并执行包体合规检查（文件数、总大小、UTF-8 编码、扩展名白名单、无 `__pycache__`、无符号链接、YAML frontmatter 与三段式 `SUBMISSION.md`）。
- **平台测评边界**：正式 3 个固定科研案例的实际运行增益与对照结果由平台在 Harbor + DeepSeek Harness 环境中统一评测产出。
