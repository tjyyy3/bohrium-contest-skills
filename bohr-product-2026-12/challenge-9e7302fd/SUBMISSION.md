# 好任务

本 Skill 面向“研究方法与统计审查”：输入是待审论文或科研材料（支持 PDF、DOCX、TXT/MD、CSV、JSON、TeX）及任务契约 `/input/case.json`，输出是能直接交给作者逐条回复的结构化审查单（`/app/output/result.json` 与 `/app/output/审查单.md`）。每条意见绑定原文位置（材料、页码、章节、段落、表/图号）与逐字引句（`quote`）、缺陷类型、校准后的严重度、原文与方法学依据、可执行修改建议，并明确哪些检查面已核查通过、哪些因扫描件或材料缺失而待复核。它解决传统 AI 审查中常见的“只说统计方法不当却无定位、把未报告等同于做错、把可接受替代做法判成硬伤、引句与数值无法复核”的痛点，并明确拒绝文献检索综述、全文翻译、语言润色与代写投稿决定等越界请求。

# 好作品

本 Skill 采用面向 Harbor / DeepSeek Harness（64 轮 / 900s 预算）的**两步确定性工作流**：

1. **提取、索引与统计预审（`scripts/prepare_audit.py`）**：
   - 自动读取 `case.json`、`task.md` 及全部声明材料；对 PDF 按 `[PAGE k]` 分页提取并在低文本密度时尝试 OCR 回退，对 DOCX/CSV/TXT/JSON/TeX 统一解析，构建 `source_corpus.txt` 与带页码/章节/段落/图表锚点的 `source_index.json`。
   - 调用 `scripts/stats_audit.py` 自动扫描确定性统计与算术线索（95% CI 边界倒置/点估计越界/与 p 值及无效值矛盾、GRIM 百分比整数一致性、跨节样本量与 p 值冲突、多组两两检验未做或否定校正、仅报阈值 p 值、观察性研究因果越界措辞），输出 `audit_signals.json` 供审稿人结合上下文复核（不强行替代人工判断）。
2. **核验、契约组装、终审与出单（`scripts/finalize_review.py`）**：
   - 串联 `check_findings.py`、`assemble_result.py` 与 `validate_output.py`：在支持 PDF 连字符断行、全半角标点与 CJK 空格规范化的前提下，逐条核验 `quote` 真实存在于源材料；检测 `evidence` 中的 p 值来源、严重度-类型校准与同根因重复；动态保留 `case.json` 中全部 `output_contract` 顶层与 `result` 内嵌字段及 `case_id`（缺失字段保留契约类型默认值并记入 `uncertainties`，不伪造 `evidence`）；允许确无缺陷的稿件以 `summary_result="pass"`、`findings=[]` 合规通过（不逼迫凑意见），也支持不可读扫描件以 `unable_to_determine` 诚实退化；终审通过后自动生成 `审查单.md`。

配套 `references/checklist.md` 给出五核心检查面与六类审查面映射、“未报告 ≠ 做错”三类区分硬规则、可接受替代做法清单（如 Welch t 检验、非参数检验、探索性分析）与五级严重度校准标准。

# 好效果

经离线功能与对抗自测套件（`python -B -X utf8 tests/run_self_tests.py`）实测，**41 项测试全部通过（41 passed, 0 failed）**，无任何跳过或放宽断言：

- **外部工作目录两步端到端**：从独立工作目录执行 `prepare_audit.py` + `finalize_review.py`，完整提取 `.txt`/`.csv`/`.docx` 三类材料，自动检出跨节 p 值冲突（摘要 `p=0.03` vs 正文/表1 `p=0.04`）、跨节样本量不一致（`60` vs `58`）、四组两两 t 检验未报告多重比较校正、GRIM 不可能百分比（`n=23`, `34.1%`）、点估计落于 95% CI 之外、95% CI 包含无效值却判 `p<0.05` 及观察性因果越界 7 类预审信号，最终输出通过 `validate_output.py --case --index` 并同步生成 `审查单.md`。
- **排版兼容与动态契约**：PDF 连字符断行（`statis-\ntical`）、连字（`ﬁ`）与 CJK 空格引句通过规范化匹配；动态保留顶层（`review_meta`、`custom_notes`）与 `result` 内嵌契约字段（`overall_verdict`），缺失契约对象保留 `{}` 默认值并记入 `uncertainties`；`payload.result.findings=null` 不崩溃；无缺陷 `pass` 案例与不可读 `unable_to_determine` 案例均合规通过。
- **对抗与包合规性**：伪造引句、缺失 `severity`/`evidence`/`quote`/`coverage`/`evidence[]`、重复 `id`、伪装 `issues` 的空 `findings`、缺失 `output_contract` 字段、`case_id` 不匹配、损坏 JSON 与数组型 `case.json` 均被干净拦截或无 Traceback 拒绝；包内无 `__pycache__`，全部文件扩展名严格符合白名单，`GITHUB_URL.txt` 首行与 `SUBMISSION.md` 结构校验通过。

> 说明：以上实测基于包内合成多材料对抗用例验证工程与确定性审计流程；尚未在官方隐含三案上运行真实大模型评测，真实稿件的深层方法学判断仍依赖加载本 Skill 的推理模型结合原文完成。
