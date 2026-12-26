# 从一句论文结论查回原始证据

**研究方法与统计审查 · 1.0**　交给作者的是一份带位置、依据、严重度、最小修订和复核条件的审查单。如果数字算对了，比较的对象却变了，结论还能成立吗？

## 一分钟试用

解压后进入本目录，在有 Python 3.10+ 的终端执行以下命令。无需安装包、联网、模型或账号。只有演示读取 examples 下的原创合成材料。

~~~sh
python -B -X utf8 scripts/demo.py
~~~

**示例输出节选**（合成数据）

~~~text
D3:P1:L8   A 使出芽率下降，各站均应改用 B。
任一候选行 TP=8 TN=8 FP=8 FN=0
指定来源行 TP=8 TN=16 FP=0 FN=0
D1:P1:L2-5  A−B 粗差 -38.0%，两站等权差 +10.0%。 逐粒展开复核 -19/50, 1/10。
~~~

[合成工单](examples/brief.json)要求先看[末句](examples/note.md)。[原始表](examples/batches.csv)中 A 有九成种子在低出芽率的坡地，B 只有一成。粗率描述各自的实际构成，等权差回答两组站点构成相同时的描述性比较。两者可以同时成立。详见[示例审查单与独立计算](EXAMPLE.md)。

## 换成自己的论文

1. 在支持 Skill 的 Agent 中加载包含 [SKILL.md](SKILL.md) 的整个目录，给出原工单、稿件和允许使用的补件。可直接说“请审查正文主结论的统计依据，优先核对分配单位和分析单位。遵循附件工单原格式，每条列出位置、影响、最小改文和复核条件”。有原工单就沿用它，无需另录表格。无需 Agent 也可按[判定速查](REVIEW.md)手工完成审查。
2. 打开全文和工单。按样本流与对照定位证据，先处理主张，再逐面核查。下列命令演示原文件索引与复算。把文件名、搜索词、列名和组值替换成自己的。索引包含原文和本地路径，只在私有工作区保存。
3. 交付时按真实 output_contract 原结构写回 case_id、主结果、逐条审查、来源、状态、局限及实际变更，检查所有专门要求。每条能让另一人回到同一段或同一格并复核。只有案例要求的结果进入交付目录。

~~~sh
python -B -X utf8 scripts/evidence.py index examples/batches.csv examples/brief.json examples/note.md -o work/origin.json
python -B -X utf8 scripts/evidence.py find work/origin.json "各站" "分母" --around 1
python -B -X utf8 scripts/evidence.py show work/origin.json D1:P1:L1-5 D3:P1:L3-8
python -B -X utf8 scripts/compare.py examples/batches.csv --arm 种植方案 --a A --b B --events 发芽数 --total 播种数 --stratum 试验站 --reference equal
~~~

**另一个输入示例**使用[嵌套个体记录](examples/records.json)。结局 1 为达标，0 为未达标，NA 为缺测。

~~~sh
python -B -X utf8 scripts/compare.py examples/records.json --path /记录/幼苗 --arm 照明 --a 长 --b 短 --unit 编号 --outcome 达标 --positive 1 --negative 0 --missing NA
~~~

完整观测的比例差为 2/3 − 1/3 = 1/3。两组各有一次缺失，极端补全的全记录比例差范围为 [0, 0.5]，包括零。它没有抽样覆盖概率的含义。工具不会把缺失默认为未达标。

## 哪一步用哪个工具

| 文件 | 作用与限制 |
|---|---|
| [SKILL.md](SKILL.md) | 触发、平台路径、短流程、完成条件和异常处理。由 Agent 读懂原文、判断适用性并写结果。 |
| [REVIEW.md](REVIEW.md) | 审查分岔、严重度判据所需的证据、反例和复核动作。 |
| [命令说明](TOOLS.md) | 选项、原字段映射、依赖、返回状态和可复现算例。 |
| [evidence.py](scripts/evidence.py) | 定位原文，核对证据短引、文件版本及结果的部分结构。匹配文字不能证明含义。 |
| [units.py](scripts/units.py) | 数记录、个体、分配簇和缺失。按读数与单位等权对比，识别需回查的重复结构。 |
| [compare.py](scripts/compare.py) | 原始二元行或汇总表上的描述性比较、缺失界、分层构成复核。不给因果判决、置信区间或显著性。 |
| [stats.py](scripts/stats.py) | 按原表字段或单条核对区间，复算已报统计量、配对检验和多重校正。不会从不足的信息恢复模型。 |
| [demo.py](scripts/demo.py) | 单命令功能对照及另一条独立算术路线。使用合成材料，不写文件。 |

本目录中的脚本、方法卡和例子均为本作品编写。标准功能使用 Python 标准库，PDF 与部分统计命令的可选依赖见 [TOOLS.md](TOOLS.md)。保留 scripts 内相对路径。运行环境应能读写 UTF-8。所有辅助脚本都可独立运行，无法运行时仍可按原文、公式和证据边界人工复核。外文、非医学论文同样以工单定义的对象、变量、单位与语言为准。没有原文、需要外部追索、需要领域鉴定或必须重建不可得数据时，应明确保留判断。
