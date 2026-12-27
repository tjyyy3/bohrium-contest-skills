# 逐格查证 · 多文献比较

同一份工单，两篇论文都写“去除率”，分母可能分别取初始质量和过滤后的质量。这套 Skill 把数值放回所属论文、条件和分母，给出能直接追查的比较表。适合整理 5–10 篇论文、复核方法对比和解释看似矛盾的结果。使用者或 Agent 负责科学判断，脚本负责从原件取文、检查引文和枚举文献对。

## 一分钟演示

在本目录运行。Python 3.10+，演示仅用标准库。选择独立的演示目录。

```bash
python -X utf8 -B scripts/demo.py --dest ../rinse-demo
```

打开 `../rinse-demo/reviewed/out/comparison.md`。从[合成工单](example/comparison-workorder.json)可找到各份输入，六份均为原创合成材料。示例专用的 [原文指针](review.example.json) 留在输入目录之外。正式工作不要套用这些判断。

**示例输出节选**（虚构材料，仅演示）

| 文献 / 段落 | 搅拌方法 | 平均值 | 处理 |
|---|---|---|---|
| A-pre / A.1 | 未定位 | 94% | A / A.09 更正，留档 |
| A / A.09 | X | 81% | 60 min，同口径 |
| B / B:t2 | Y | 85% | 60 min，同口径 |
| C / C.t | Z | 74% | 60 min，同口径 |
| C / C.t | Z | 96% | 120 min，超出问题范围 |
| D / D.1、D.7 | W | 92% | 一罐读 12 次，分母为过滤后质量 |
| E / E.1、E.7 | V | 99% | 染料不同，反应时间未报告 |

从表面最大值 99% 回到共同条件，Y 的点估计最高，比 X 高 4 个百分点。查 `B:t2` 的 85% 和 `A.09` 的 81%，再查看表 1 两行。区间和样本信息不足以证明方法优越。不能把合成水中的结果外推至工业废水。

`demo.py` 使用同一工单、字段和限定值，先只读标签与表格，再加入已复核的原文指针。两次均读实际文档。输出目录中的 `auto` 与 `reviewed` 可直接对照。脚本另行核对引文、成对资格与差值。示例复核包含人的阅读工作，示例运行时间不含此项。

## 用自己的材料

1. 在独立目录准备 `case.json`（`case_id`、`output_contract`）、`task.md`、`comparison-workorder.json` 和文集。将示例工单中的问题、字段及 `documents` 改成实际内容，原文件可直接放入 `corpus/`。一份 JSON 文集也可以。保留原有来源、段落号。优先使用工单的相对路径和确切 ID。
2. 在下面第一条命令后查看 `work/inspect.md` 和 `work/index.md`，回读每份原件。把 `work/review-start.json` 另存为 `work/review.json`，按 [复核指南](GUIDE.md) 只补缺、纠错和写比较判断。再执行后两条。将 `../papers` 改为当前案例路径。
3. 查看 `out/comparison.md` 与 `out/result.json`。先看排除项和未决项，再核验比较结论。若更新材料，重新生成起稿，逐条核对变更处和受影响的比较。已有复核与输入指纹不符时脚本停用旧判断。

```bash
python -X utf8 -B scripts/run.py --input ../papers --work ../work --out ../out
python -X utf8 -B scripts/run.py --input ../papers --work ../work --out ../out --review ../work/review.json
python -X utf8 -B scripts/run.py --input ../papers --work ../work --out ../out --review ../work/review.json --check
```

首轮返回 1 表示草稿。返回 0 代表本工作流检查通过。返回 2 检查原始输入、复核指针和合约字段。只读重验报 `verification_failed` 时，先查变更来源，保留原结果以便核对。无正文为 `unable_to_determine`，案例标识缺失为 `input_error`，其余待核为 `partial`。`success` 也允许有充分说明的未报告和不适用项。每案使用独立工作、输出目录，重复生成会更新同名产物。

## 文件与依赖

- [SKILL.md](SKILL.md) 是 Agent 入口。平台安装后从技能目录调用 `scripts/run.py`。脚本以输入目录为边界，默认递归读取支持的正文文件，请将无关文件移出文集。
- `scripts/sources.py` 读取 UTF-8 TXT、MD、JSON、JSONL、CSV、TSV 及简单 HTML、XML、DOCX 正文。`matrix.py` 定义字段、标签、表格和引文规则。`align.py` 处理同源及逐对判定。`contract.py` 可独立核对最终字段。所有脚本、字典和示例由本项目编写。
- 本地实测 CPython 3.12.2。PDF 文本层依次尝试 PyMuPDF、pypdf 或系统已有的 Poppler `pdftotext`。本地 PDF 检查使用 PyMuPDF 1.27.2。可选 JSON Schema 检查使用 jsonschema 4.26.0。已有工具可用时无需安装。个人环境如需扩展，可在自己的虚拟环境从 PyPI 运行 `python -m pip install pypdf==6.14.2 jsonschema==4.26.0`。运行时不联网。
- 复杂跨页表格、双栏错序、矢量图、扫描页和公式需对照原件。脚本不执行 OCR，不评估因果或研究偏倚，不自动合并效应量。解析失败要标出缺页和接管点。
- 维护时优先在工单加字段和别名。修改通用标签时同步更新 `matrix.py` 与指南，再运行演示并核对一组已知冲突。结果字段的变更应写入 `changes`。
