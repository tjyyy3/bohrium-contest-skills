# 好任务

本 Skill（`redundant-defense-pruner`）面向科研稿件讨论与正文的“冗余防御性表达清理”任务：输入为研究记录（如 `evidence.md`）、完整原稿（如 `original.txt`）与编辑要求（`case.json`），输出为可直接用于期刊投稿的完整修订稿，并在 DW02 / JSON 契约模式下交付含 `result.text`、`evidence`、`changes`、`status`、`uncertainties` 的机器可读 `result.json`。

它重点解决科研稿件经多轮润色后常见的四类冗余防御问题：无据疑虑（材料未报告却假设未知混杂/偏倚）、句内与跨句“先扩大到所有/普遍再自我否认”、反复空泛退让（“应谨慎解读”“仍需进一步研究验证，尚不能得出确定结论”等）以及堆叠元话语/双重情态弱化。同时，本 Skill 明确不处理：代写新科学结论、补做实验或统计、补造引用或机制、把“材料未报告”捏造成“研究缺陷”、改动编辑锁定片段或忠实译文、整篇翻译及投稿决策；对本身表达准确的原稿允许保持原样（`changes` 为空）。

该任务值得系统化封装，因为真实稿件中多余退让往往与合法科学边界（非随机/观察性/单中心设计、阴性结果与精确 p 值、95% CI 与样本量约束、温度/剂量/检测限等适用域、作者后续工作计划）混写在同一段甚至同一句中；缺乏证据锚定与保真门禁时，人工或模型润色极易“连同真实科学边界一并误删”或反向拔高结论力度。

# 好作品

本 Skill 仅使用 Python 3 标准库，无外部依赖、不联网、不硬编码案例，各文件分工如下：

- **`SKILL.md`（入口与六步流程）**：明确适用边界、四条防事实/边界破坏红线、DW02/DW01 无冲突输出路由规则（即使 `output_mode` 为 `null`，只要 `question_id == "DW02"` 仍写入 `/app/output/result.json` 并在最终回复仅输出同一份 UTF-8 JSON；DW01 则在通过保真审计后仅输出完整修订正文），以及按 `case.json` 动态解析 `materials` / `material_base` 的六步执行闭环与材料缺口降级策略。
- **`references/patterns.md`（判定手册）**：提供“证据依据 × 信息具体性”二维判定矩阵、四类冗余防御中英对照表、六类必须保留的科学边界反例，以及混合句“删套话、留边界”的外科手术式改写示范。
- **`scripts/lint_defensive.py`（双语只读预扫器）**：实现兼顾中英文小数、缩写与括号内统计表达的分句与精确字符偏移定位，检测无据疑虑、空泛退让、元话语、双重弱化以及句内/跨句先扩大再否认；同时引入科学边界保护标签、否定证据子句过滤（如“未提及未知混杂因素”不误判为证据支持）与可重复传入的 `--evidence` 锚定提示，将纯科学限定标为 `protected_scientific_caveat`，将混合句标为 `mixed_review_carefully`，绝不自动改稿。
- **`scripts/audit_revision.py`（改后保真与边界审计器）**：对比原稿、修订稿、研究记录与 `changes`，程序化检查数值/百分比区间/负值区间/科学计数法/p 值/引文与图表面板号守恒与反捏造、受保护科学边界类别是否丢失、是否新增过度概括词、编辑锁定片段是否原样保留、`changes` 中每条 `before`/`after` 是否真实落盘于原稿与修订稿（同时拦截“宣称删除却仍残留原文”的伪改动），以及反摘要化长度门禁。
- **`scripts/assemble_result.py`（契约组装器）**：支持默认 DW02 契约以及任意 `output_contract` 形态（示例字典、JSON Schema `properties`/`required`、字段列表、字符串或对象形态 `status`），保留诚实的 `unable_to_determine` / `refused` 状态，不补造缺失字段而是如实记入 `uncertainties`。
- **`validate_output.py`（交付前联合校验器）**：校验 JSON 结构、`case_id`、`output_contract` 必填/可选字段、`result.text` 正文有效性（拦截改动清单/JSON 块冒充正文）、`evidence` 与 `changes[].material_basis` 对 `case.materials`（兼容 `material_base` 与字典条目）的对齐、`status` 与 `uncertainties`，并支持通过 `--original`、可重复 `--evidence` 与 `--locked-file` 联动运行保真审计。

所有 Python 脚本均设置 `sys.dont_write_bytecode = True` 并以 `python3 -B -X utf8` 调用，不产生 `__pycache__`。复用到新稿件时，只需替换 `/input/case.json` 与材料目录，无需修改任何代码或规则。

# 好效果

已使用自建中英双语合成样例与对抗回归套件（`python -B -X utf8 tests/run_self_tests.py`）对全部模块与端到端 CLI 链路完成实测，**62/62 项检查全部通过（0 失败）**，具体覆盖：

- **误报防护（False-Positive Shield）**：中英文纯合法科学边界（单中心非随机观察性设计、阴性结果 `p=0.08`、小样本宽 `95% CI`、`20–40 °C` 适用域与检测限、事实队列句如“所有纳入病例均按同一标准评分，但 2 例缺失基线影像”和 *All samples were assayed in triplicate, but two failed quality control*）均未误报为冗余防御；否定证据子句（“未提及未知混杂因素”）不会误标为证据支持；普通空泛套话（“本研究基于现有数据，尚不能得出确定结论”）不再误归为受保护适用域边界。
- **高召回与混合句分流**：中英文无据疑虑（含主动语态 *cannot completely rule out*、“无法完全排除”）、句内与跨句先扩大再否认、空泛退让（含“应持保留态度”、*premature*、*grain of salt*）、堆叠元话语（含“诚然”）与双重弱化全部检出；同时含设计边界与空泛退让的混合句被准确标为 `mixed_review_carefully` 并关联 `evidence.md` 正向锚定项。
- **保真与对抗门禁**：合规外科手术式改写（含连字符/短破折号区间如 `20-40` 与 `20–40`、`10%-20%` 与 `10–20%`、负值区间 `−0.2–-0.05`、科学计数法 `1.2e-5`、图表面板 `Fig. 2A`/`Table S1`）、删除有据记录的无据数字套话、以及零改动准确稿均通过审计；丢弃数值（如 `0.08`）、凭空新增无据数字/引用、误删设计边界、伪造 `changes[].before`、宣称删除却仍残留原文的伪删除、虚假 `kept_necessary_limit`、篡改锁定原文（含 `validate_output.py --locked-file` 联动拦截）、新增过度概括词、过度删减成摘要、以及改动清单冒充正文等对抗用例均被准确拦截。
- **动态契约、路径解析与异常处理**：覆盖默认 DW02（`output_mode: null`）、JSON Schema 契约（含必填字段缺失报错、可选字段缺失警告与字符串 `status`）、字段列表契约、`material_base` 与字典形态 `materials` 解析、诚实 `unable_to_determine` 状态保留、`NaN` 数值拒绝、空正文拒绝、可重复 `--evidence`，以及坏 JSON、二进制输入、缺失文件返回非零退出码且无未捕获 Traceback。

**已知限制与边界**：本套件尚未在官方隐藏三案（C01–C03）的实际研究记录与原稿上运行，上述验证均基于公开任务契约与自建合成/对抗夹具，不代表官方评测分数；脚本中的正则与启发式规则仅用于风险提示和保真核验，复杂学科语义与上下文风格取舍仍依赖调用方 Agent 严格对照原始研究记录完成最终判断。
