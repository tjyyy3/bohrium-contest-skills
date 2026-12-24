# Paper formula parse and check

## 好任务
论文公式的层级结构常嵌套在出版商 XML/MathML 分式、上下标、累加极限和跨公式引用中，符号定义、单位、取值范围与推导前提则分散在正文段落中；若压成单行文本或凭常识补写，极易发生上下标丢失、单位错配或对缺失材料强行捏造公式与零值。本题要求以实际材料为准，做到认得准、讲得清、推得顺、算得回，并在公式或原始数据缺失时诚实报告 `partial` 或 `insufficient_evidence` / `unable_to_determine`。

## 好作品
- `SKILL.md` 规定了完整的取证—解析—变量溯源—量纲与数值核验—推导与缺失分支处理流程，并配套 `scripts/run_formula.py`、`scripts/formula_core.py`、`scripts/sci_core.py` 与独立校验器 `scripts/validate.py`。
- **结构与溯源**：支持 JATS/出版商 XML（`artifacts/publisher-source.xml` 与 `artifacts/source-formulas.xml` 去重与交叉引用）及 MathML（正确处理 `<semantics>` 仅取呈示子节点而不拼接 `<annotation>`、保留 `<munderover>` 上下限、`<mfenced>` 分隔符、重音与希腊字母），输出带精确文件/行号/XML 路径的 `formulas.json`。
- **变量与约束**：区分 `defined_in_text`（附 `first_defined_at` 定位）、`context_inferred` 与 `not_defined_in_material`，精确提取显式单位与数值范围，避免把正文单词误判为单位或被小数点截断。
- **量纲、数值与推导核验**：基于 SI 量纲向量对可解析代数公式执行量纲一致性检查（缺单位时诚实报告 `unable_to_determine`）；基于安全 AST 求值在显式赋值齐全时复算并检测符号/数值/赋值冲突（缺输入时列明缺失变量而不填 0）；提取推导步骤、公式引用、假设与边界条件。
- **缺失分支处理**：当材料无公式或无原始复算数据时，核对材料中明确给出的指标与条件并诚实输出 `partial` 或 `unable_to_determine`，不反推公式。
- 调用方式：`python -B scripts/run_formula.py --input /input --output /app/output`，随后可用 `python -B scripts/validate.py --result /app/output/result.json --case /input/case.json` 校验。

## 好效果
使用合成夹具验证（`scripts/selftest.py`，含 MathML `<semantics>`/`<munderover>`/分式、出版商 XML 与派生公式子集交叉去重、显式单位与小数赋值、量纲一致与量纲/数值错误检测、缺定义、有指标无公式的真实缺失分支、空/损坏输入及 CLI 校验器），全部合成自测通过；相对只让基础 Agent 输出单行 LaTeX，本方案在结构保留、逐符号原文定位、量纲/数值可复核检查与缺失项显式诚实报告上提供可验证改进。示例与自测均为合成夹具，非正式案例结果；正式效果与增益以平台固定案例对照为准。
