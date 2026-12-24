# 文献与资料自动分类 Skill 提交说明 (`challenge-666fefb0`)

## 好任务

科研人员与课题组的本地资料库长期处于“多源混杂、命名失范、版本难辨”状态，同一目录往往混杂期刊正式版 PDF、arXiv/bioRxiv 预印本、审稿修订稿、补充材料（SI）、实验数据表（CSV/TSV/JSON）、BibTeX/RIS 题录、Office/ODF 文档、行政版本说明与别名记录，以及损坏下载页、加密 PDF、无文本层扫描件和编码错乱的中文文本。

基础 Agent 在此场景常坏在三处：（1）停留在聊天建议层面，不真正落盘整理目录并交付可检索清单；（2）只看文件名猜类、缺字段时凭空编造作者/年份/DOI；（3）改名与去重不可逆，遇到同名不同版本、预印本与正式版、正文与 SI 并存时静默覆盖或误删。构建一个**以真实文件字节与原文为事实依据、两步直达、全流程可核验可回滚**的整理 Skill，能直接将散乱文献库转化为可审计、可交接的团队知识资产。

## 好作品

本作品（`research-library-classifier`）为精简高内聚的 13 文件纯 UTF-8 文本包（< 200 KB，Python 3.10+ 标准库零强依赖，自动兼容 `pdfinfo`/`pdftotext`/`pymupdf`/`pypdf`/`tesseract`），覆盖题目全部 5 个方向与 6 要素核验，并针对 Harbor 容器环境（64 轮 / 900s）设计了**强制两命令工作流**：

1. **Command 1 — `scripts/run_pipeline.py`（输入自适应盘点 + 分类/标签/去重/版本谱系 + 安全落盘）**：
   - **Schema 无关输入发现（`scripts/extractors.py`）**：自动兼容任意 `/input/case.json` 布局（目录字段、文件列表、子目录或根目录自动排除控制文件），动态解析多种 `output_contract` 形态及案例检索问题 `questions`。
   - **物理取证与防编造抽取**：计算 `SHA-256`、记录 POSIX 权限/符号链接，执行魔数检测（`%PDF-`、OpenXML/ODF、HTML 伪装 `.pdf`、零字节、二进制 NUL）与多编码回退（UTF-8/UTF-16/GB18030/GBK/CP1252/Latin-1 + 乱码检测）；支持 PDF（纯 Python 流解析 + 外部工具 + 可选 `--enable-ocr`）、DOCX/XLSX/PPTX/ODT、BibTeX/RIS（高精度跨文件出处补全）、CSV/TSV/JSON/MD/TeX 及中英文行政版本说明。所有提取字段带 `metadata_provenance`，缺失核心字段如实置 `null` 并写入 `missing_fields`。
   - **分类、标签、四级去重与可逆落盘（`scripts/engine.py`）**：加权字段分类防文件名误导（`filename_content_conflict`），支持多标签、边界模糊降档、域外隔离与动态类目扩展；6 分面受控词表归一防标签爆炸；四级并查集（`SHA-256` / DOI&arXiv / 标题+作者 / 行政说明&显式覆盖）区分完全重复副本（归档 `Exact_Duplicates/`）、旧版本/预印本（按 `VoR > AM > Rev > Preprint` 归档 `Superseded_Versions/`）、补充材料/数据集（`keep_linked_companion` 并对齐主文献类目）及同名无关文件冲突；支持 `copy`/`move`/`dry-run`/`--resume`，内置 `--rollback`（SHA-256 复验回滚）与 `--query`（行级出处检索）。
2. **Command 2 — `scripts/audit_validate.py`（独立后置审计 + 动态契约校验 + 最终落盘）**：
   - 独立核查 100% 输入守恒、六要素完整性、反幻觉出处门控、零路径碰撞、落盘文件 `SHA-256` 一致性、动态 `output_contract` 字段与类型合规、重复运行幂等性及 `NaN`/占位符零容忍；支持 `--extra-fields` 合并核实结果并原子写出最终 `/app/output/result.json`。

**适用边界**：纯 Python PDF 回退覆盖标准未加密文本流；扫描件依赖外部 OCR 工具，无法提取时诚实隔离至 `Quarantine_OCR_Needed`；不联网访问外部 API，确保离线可复现与零幻觉边界。

## 好效果

本提交严格区分**本地离线自测结果**与**平台正式隐藏案例评测结果**（正式 3 案例与对照得分由平台 Harbor 评测生成，不编造官方分数）。

提交前通过 `python3 -B -X utf8 tests/run_self_tests.py` 完成全部 5 组离线与对抗测试（100% 通过）：
1. **26 文件多形态压力库验证**：覆盖 MD、合成 FlateDecode PDF、DOCX、ODT、BibTeX、RIS、CSV、TSV、JSON、GBK 中文文献、中英文行政版本说明及损坏/加密/扫描/伪装/乱码样本，100% 守恒覆盖；验证跨学科多标签、文件名对抗拦截、跨文件 BibTeX 出处补全、中文别名关联与异常隔离。
2. **健康库状态诚实性与动态 Schema 对抗验证**：验证含无 DOI 预印本与 SI 表的健康库诚实返回 `status="completed"`（不误降级为 `partial`），SI 自动对齐主文献类目；验证 JSON Schema / 扁平字典 `output_contract`、根目录控制文件自动排除、自定义 `categories`、`questions` 证据提取、`--overrides` 迭代重跑无自碰撞与 `--extra-fields` 合并校验。
3. **可逆执行、幂等性与反幻觉防线**：验证 `copy`/`--resume`/`move` 与 `--rollback` 后路径与 `SHA-256` 逐字节复原；验证重复运行严格幂等；负例测试确认 `audit_validate.py` 拦截无出处元数据、类型错误契约字段与 `TBD` 占位符。
4. **发布包卫生校验**：13 个纯 UTF-8 白名单文本文件（无 `.bib`/二进制/符号链接/`__pycache__`/凭据泄露，总大小 < 200 KB），全部 `.py` 内置 `sys.dont_write_bytecode = True`。
