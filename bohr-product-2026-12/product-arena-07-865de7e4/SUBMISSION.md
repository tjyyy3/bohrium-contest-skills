# SUBMISSION — LaTeX 写作与编译 Skill (`product-arena-07-865de7e4`)

## 好任务

科研论文的 LaTeX 写作与编译在真实学术工作流中存在四个高频痛点：

1. **编译级联排错成本高**：单处括号未闭合、缺宏包或未转义下划线往往在 `.log` 中触发数十条级联报错，基础 Agent 容易停在表面报错上反复试错，浪费推理轮次。
2. **形式改动破坏科研事实**：调整模板、重构宽表或重排公式时，容易无意间改写数值、丢失 `\label`/`\cite`、把 `\label` 错放在 `\caption` 之前，或用 `\resizebox` 缩放遮盖宽表溢出。
3. **交付物难以二次编辑与复现**：仅给出片段或单遍编译产物，未记录 TeX 引擎版本、宏包/字体依赖、多遍编译（`pdflatex`/`xelatex`/`lualatex` + `bibtex`/`biber`）收敛状态与复现命令，他人环境中难以稳定重跑。
4. **模板迁移与边界信息不透明**：不同期刊/会议/中文模板（`IEEEtran`、`elsarticle`、`acmart`、`revtex4-2`、`llncs`、`ctexart`）对必填项、宏包加载顺序和引擎有严格约束；当源材料缺引用元数据或运行环境缺 `.cls`/字体时，缺乏诚实标注容易诱发编造。

围绕“**编译得通、改得对、交得可用、复现得了**”构建可复用的 Agent Skill，能够把高频、机械、易出错的检查与编译验证沉淀为确定性工具链，同时保证事实与来源可逐条回溯。

## 好作品

本 Skill 安装于 `/skills/weekly-skill`（入口 [SKILL.md](SKILL.md)），采用“结构化五阶段 SOP + Python 标准库确定性工具链 + 三份领域参考手册”的轻量自包含架构，不依赖第三方 `pip` 包，兼容 Linux（Harbor 容器）与 Windows 环境：

- **调用与五阶段闭环**：
  1. **契约与源材料读取**：完整解析 `/input/case.json`（含动态 `output_contract` 与 `case_id`）、`/input/task.md` 及真实源文件（不改动 `/input`，复制到 `/app/work/orig` 与 `/app/work/edit`）。
  2. **一站式预检（`scripts/latex_workflow.py preflight`）**：合并调用 `env_probe.py`（探测 TeX 引擎、`kpsewhich` 类/宏包、`fc-list` 字体、PDF/PNG 工具）与 `latex_lint.py`（跨 `\input`/`\include` 与 `.bib` 静态检查括号/环境/数学定界符、`\label`/`\ref`/`\cite`、宏包顺序与冲突、未转义特殊字符、表格列数与 `booktabs` 规范、模板必填项）。
  3. **保真写作与模板适配**：依据 `references/template_adaptation_guide.md` 与 `references/latex_error_taxonomy.md` 完成最小精准修改，严禁编造缺失引用或数据。
  4. **受控多遍编译-诊断-修复闭环（`scripts/latex_workflow.py build`）**：调用 `build_runner.py` 自动选择引擎与文献后端，执行多遍编译直至 `.aux`/`.bbl`/`.toc` 哈希收敛，调用 `log_diagnoser.py` 分离根因报错与级联报错并审计 `Overfull \hbox` 与未解析引用，输出可复现 `build_manifest.json`；在缺少 TeX 引擎或 PNG 渲染器时诚实降级并输出精确复现命令。
  5. **事实保真审计与动态契约校验（`audit` + `validate`）**：调用 `source_diff_tracker.py` 对比原始稿与修改稿，逐项核查数值、标签与引用变化并生成 `change_records`；调用 `validate_result.py` 依据 `/input/case.json` 的动态 `output_contract` 校验 `/app/output/result.json` 与产物路径完整性。
- **输入输出与适用条件**：
  - 输入：Harbor `/input/case.json`、`/input/task.md` 及科研材料（`.tex`/`.bib`/`.cls`/`.sty`/`.pdf`/数据文件），或任意本地多文件 LaTeX 工程。
  - 输出：`/app/output/` 下完整可编辑源码、可复现 `build_manifest.json`、编译产物 `.pdf`（及可用时的 PNG 预览页）以及满足动态 `output_contract` 的 `result.json`（含 `sources`、`change_records`、`uncertainty`）。
  - 适用条件与边界：静态检查不执行任意 TeX 宏元编程展开，完整语义验证依赖已安装的 TeX 引擎；页面视觉渲染依赖 `pdftoppm` 或 PyMuPDF；遇到缺失的私有 `.cls`、字体或源材料缺口时按规则诚实标注 `environment_gaps` / `missing_materials` / `needs_human_review`。

## 好效果

- **正式基准边界说明**：本题 3 个固定科研案例与基础 Agent 白板对照由平台 Harbor 评测环境统一运行并记录。本提交不附带预制答案，也不编造任何平台榜单或对照分数。
- **本地离线与真机自测实证**（执行 `python -B -X utf8 tests/run_self_tests.py`，11/11 项全部通过）：
  1. **静态多文件诊断（`latex_lint.py`）**：在合成缺陷多文件示例（`examples/sample_case_input/main.tex` + `sections/methods.tex` + `refs.bib`）上，单次离线扫描准确检出全部 12 类缺陷代码（6 个 error、8 个 warning），覆盖跨文件未转义下划线、数字后未转义 `%` 静默截断、`hyperref` 顺序错位、`\label` 置于 `\caption` 之前、`booktabs` 与竖线混用、表格多列溢出、未定义 `\ref`/`\cite`、重复 BibTeX 键、BibTeX 未转义 `&` 及 `align` 末尾多余 `\\`；修复后示例（`examples/sample_expected_output/main_fixed.tex`）达到 0 error / 0 warning；并在边缘测试中验证了 `IEEEtran` 必填项、宏包冲突（`subfig`/`subcaption`、`biblatex`/`natbib`、`cleveref` 顺序）、XeLaTeX/`ctexart`/`biber` 自动识别以及 `\url`/verbatim 零误报。
  2. **日志根因-级联分离（`log_diagnoser.py`）**：对含缺宏包引发级联未定义命令与重复数学报错的 `.log` 及 `.blg` 日志，准确区分 2 条根因报错与 3 条级联报错，同时提取 `18.4pt` `Overfull \hbox`、未定义引用/文献与缺字告警。
  3. **真机多遍编译收敛与离线降级（`build_runner.py`）**：
     - 本地 TinyTeX（`pdflatex` + `bibtex`）临时目录真机实测：修复后示例自动执行 4 遍构建（`pdflatex -> bibtex -> pdflatex -> pdflatex`）达到 `compiled_converged`（2 页 PDF，0 报错、0 未定义引用/文献）；缺陷示例诚实捕获 6 条真实 TeX 报错并给出修复指引。
     - 离线/无引擎降级实测：`dry_run` 与模拟缺引擎（`engine_unavailable`）模式均不伪造编译成功，输出完整复现命令与诚实 `environment_gaps`。
  4. **事实保真与动态契约校验（`source_diff_tracker.py`、`validate_result.py`、`latex_workflow.py`）**：验证了数值悄然改动告警、统一 CLI 4 个子命令（`preflight`/`build`/`audit`/`validate`）端到端通过、动态 `output_contract` 正反例校验通过，以及提交包合规门禁通过（23 个纯 UTF-8 文本文件，总计约 189 KB，零二进制文件、零 `__pycache__`、零符号链接、零密钥）。
