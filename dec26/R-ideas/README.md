# 选题前的反例审查

给研究者和科研 Agent 的立项复核工具 · 1.0

先核对最近工作能否覆盖整条创新主张，再判断新实验还值得测什么。适合有明确证据范围的小型选题、投稿定位、复现或改题评审。读者负责原文判读，程序负责定位、对照、复算与校验。

## 一条命令体验

在本目录运行。使用 Python 3.10+，本地实测 Windows / Python 3.12.2。文本流程只用标准库，无需安装或联网。Linux 可将 python 换成 python3。以下目的目录必须尚不存在，重跑时换名。

```sh
python -B -X utf8 demo.py ../idea-demo
```

**输入示例**　example/input 是完全虚构的低温传感器课题。给定 5 条记录、站点授权上限及算力，研究者想知道分段校准能否在留站验证中降低至少 10% MAE。example/plan.json 是已核读的示例编码，供复制结构。demo.py 顺序运行索引、复算和校验，自动展开短引文编号，比较两种编码的完整结果，再对同一比较表逐条移除纳入记录。

**示意输出，仅限上述合成材料**

```text
主张    移除记录   合并后各项均命中   单篇同时匹配    分类
K2      无          True             True           single
K2      C           True             False          distributed
K3      无          False            False          unknown
```

打开 ../idea-demo/review/audit.md，先核 C 的三个敏感格。C 做过相同设计，但误差升高且未给区间。移除 C 后，A 和 B 合起来仍涉及所有设计要素，各自均未做全。K3 的待核提醒保留区间缺失。三站试验还差一站，即便预计算力够用也应暂缓。详见同目录 result.json 的 sources、claims、feasibility 和 decision。

## 换成自己的材料

将整个技能目录保留在一起，让 Agent 读 [SKILL.md](SKILL.md)。也可直接执行以下步骤。把下方命令中的 example/input 换成自己的输入目录，example/plan.json 换成另存的编码。输入放 case.json、task.md 及获准使用的材料。case.json 保留 case_id 和给定的 output_contract，研究问题、附件和约束可用原字段名。

```sh
python -B -X utf8 evidence.py index example/input ../idea-index
python -B -X utf8 evidence.py find ../idea-index 留一站 升高
python -B -X utf8 review.py example/input ../idea-index example/plan.json ../idea-review
python -B -X utf8 check.py example/input ../idea-review
```

1. 查 inventory.json 的文件摘要、缺页和疑似重复。brief.txt 供导航，read.txt 保留字段全文。可选 find 对全部单元做字面 OR 检索，含任务和元数据，默认展示首 20 个单元，每个只显示首个匹配附近文字。筛选仍需按原始记录逐条查。
2. 对照 [示例编码](example/plan.json) 与 SKILL.md 的列说明，填写 report 和各表。用 axis_order 固定匹配串的列序，避免编辑器重排键名时发生错位。用 [编号] 引用已读的整段短字段，或用 [编号, "连续原句"] 引用长文，大小写与标点须一致。换材料后重新索引并核对所有编号。缺项解释原因，切勿套用示例判断。
3. 对照 audit.md 修正主张、反例与资源判断，在新目录复算。按实际交付契约组织结果，逐项检查字段与附件。check.py 检查常见字段列表、文件声明、嵌套必填、部分类型/枚举/长度和原生引文。退出码 0 仍要读 manual，复核引用归属与语义。非零时读错误，先修材料或编码。

## 怎么读复算

| 字段 | 研究含义 |
|---|---|
| witnesses / possible | 同一记录满足全部所选条件 / 没有明确差异但还缺信息 |
| by_axis / max_matches | 各条件的证据记录 / 匹配条件最多的候选。最近工作还要看可比性 |
| minimal_differences | 每篇至少有一项明确不同的最小条件集，按包含关系取极小集。超过 9 轴跳过枚举 |
| changes_if_removed / changes_if_unknown | 移除一篇 / 把一格改为未知后发生的分类变化。未列出只说明分类未变 |
| dependence / signals | 可选的整组移除敏感性 / 人工标注的效果方向。不能据此推算合并效应 |
| available_minus_need | 同单位可用量减需求量。估算仍须小试，定性阻断单独处理 |

## 适用边界与维护

本目录代码与合成素材均为本作品自带。文本按 UTF-8 读取。JSON 按指针，JSONL 按行加指针，CSV/TSV 按含表头的逻辑行列，普通文本和 BibTeX 按行定位。span 是解析单元内从零起算的左闭右开字符位置。PDF 依次尝试环境已有的 pypdf、PyMuPDF 或 pdftotext，按物理页定位。本地用 pypdf 6.14.2 验证过合成文本页及空页。无可用提取器、扫描件或表格错序时回原页复核，记录不可读范围。

不提供实时数据库检索、真伪鉴定、自动全文判读或样本量保证。不适合直接给出全球首创结论、正式专利判断或大规模系统综述。手工录错方向仍可能通过文本检查。更新字段或解析器后，用新目录重跑示例和原案例，比较敏感格、引用位置、关键数量和结论，记录版本及修改原因。保留原件，勿公开工作索引或未获授权资料。
