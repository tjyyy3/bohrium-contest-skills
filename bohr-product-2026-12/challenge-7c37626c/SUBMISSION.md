# Paper formula parse and check

## 好任务
论文公式常以 MathML、PDF 片段或零散 LaTeX 出现，符号定义、上下标、单位和推导前提分散在正文中。只贴一行 LaTeX 无法复核。本题要求保留结构、把每个符号指回原文定义，并在有数值时复算；缺失公式或数值时必须诚实地 partial，而不是反推。

## 好作品
`SKILL.md` 规定提取—变量—一致性—数值核验的流程。`scripts/run_formula.py` 实际读取材料：把 MathML 转换成 LaTeX、定位变量定义、列出未定义符号、检查显式数值赋值冲突，输出 `formulas.json`、`variable_table.csv`、`symbol_report.json` 与绑定输出契约的 `result.json`。没有公式/数值的输入会报告缺失，不生成虚构公式或零值。调用：
`python -B scripts/run_formula.py --input /input --output /app/output`。

## 好效果
合成夹具（含 MathML 分式/上下标、显式变量定义、缺定义/缺数值分支）验证：MathML 可转成可读 LaTeX、未定义符号被单列、空/坏输入输出 `input_error`。示例为合成示例，非正式案例；正式质量/增益以平台固定案例对照为准。与只让基础 Agent 贴 LaTeX 相比，增益在结构保留、逐符号证据和缺项显式化。
