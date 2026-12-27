# 论文公式复核 · Paper Equation Audit

一条分式的分母到底到哪里结束？文中写的 `x` 能否直接解释 `xᵢ₋₁`？这套 Skill 把结构、证据和复算连起来，适合复核论文中指定的公式与读数。使用者负责阅读和判断，脚本负责找回节点、换算、检查与回放。

**版本 1.0**　Python 3.10+ 标准库。本地实测 Python 3.12.2。无需安装包、联网、密钥或配置。整目录保留相对路径，Agent 从 [SKILL.md](SKILL.md) 开始。以下命令在目录根运行，`python` 应指向该版本的 Python。输入皆为原创合成示例。

## 一分钟演示

```sh
python -I -B selftest.py
```

对照试验只把同一批合成 MathML 分别交给“依次拼接叶文字”和“比较有序节点树”两种算法。特意构造的 8 对式子各自拥有相同叶文字，覆盖分母、下标、根号、幂、复合上下标、根次、矩阵行列和端点括号。直接拼接会把 `a/(b+c)` 与 `a/b+c` 都压成 `ab+c`。当 `a=6, b=2, c=1`，两值分别为 2 和 4。自测另对照 16 份手写转写，检查异常输入、原件冲突和结果回放。此设计检验已知歧义，不能估计真实文献错误率。

## 看一份完整结果

**示例输入**　[小车采样记录](examples/measurement/artifacts/publisher-source.xml) 含式 (1)、定义和一次读数，另有派生公式目录。原文给前后位置 12 cm 和 9 cm，间隔 15 ms。问题见 [task.md](examples/measurement/task.md)。用下列命令生成可编辑的本地结果，工作文件落在 `demo/`。重复运行会更新同名演示文件。

```sh
python -I -B paper.py scan examples/measurement demo/work
python -I -B paper.py view demo/work E1 --links --near 2
python -I -B paper.py build demo/work examples/measurement-plan.json demo/out
python -I -B paper.py verify examples/measurement demo/out
```

**示例输出节选**　打开 `demo/out/result.json` 可见式子、符号表、推导、反例和不确定性。以下字段来自不同层次，便于对照。

```text
status           success
latex_preview    v_{i} = \frac{x_{i} - x_{i - 1}}{\tau_{i}}
source           artifacts/publisher-source.xml /article[1]/body[1]/sec[1]/disp-formula[1]/math[1]
computed_SI      -2 m s^-1
outcome          exact_match
```

读 [示例计划](examples/measurement-plan.json) 的 `checks`。脚本从树得到 `q1 = xᵢ`、`q2 = xᵢ₋₁`、`q3 = τᵢ`。分子换算后是 −3/100 m，分母是 3/200 s。正时长使速度与位移同号，首区间只能用样本 0 和 1。单个区间不能确定瞬时速度。`success` 仅针对示例所问。

**试一个错误**　将下面的合成数据另存为 `demo/change.json`。时间单位故意写成 s，其他读数不变。

```json
{
  "equation": "E1",
  "values": {"q1": [9, "cm"], "q2": [12, "cm"], "q3": [15, "s"], "i": [2, "1"], "N": [4, "1"]},
  "target": [-2, "m/s"],
  "integers": ["i", "N"],
  "where": ["1 <= i <= N", "q3 > 0"]
}
```

```sh
python -I -B paper.py calc demo/work demo/change.json
```

**示例输出**　`mismatch`，`computed_over_target` 为 `1/1000`。这说明尺度有差异，仍需回原件查因。改回 ms 并将 `i` 设为 0 会得到 `out_of_domain`。

**只有摘要时**　[第二组输入](examples/summary/note.txt) 只给条件和报告值，要求的字段也不同。

```sh
python -I -B paper.py scan examples/summary demo/summary-work
python -I -B paper.py find demo/summary-work 偏差 复测
python -I -B paper.py build demo/summary-work examples/summary-plan.json demo/summary-out
python -I -B paper.py verify examples/summary demo/summary-out
```

**示例输出**　`demo/summary-out/result.json` 中 `status` 为 `partial`。`note.txt` 第 2 行给条件，第 3 行报告 0.4 mm，第 4 行说明缺口。没有生成预测、公式或复算值。

## 换成自己的材料

准备一个只含该案例的目录。放入 `task.md`、含 `case_id` 和 `output_contract` 的 `case.json`，以及被授权阅读的材料。用不同的工作和结果目录替代演示路径。案例输入只读，运行脚本时不要把工作目录设在输入目录内。

| 命令 | 作用 |
|---|---|
| `scan INPUT WORK` | 生成 `map.txt`、`index.json` 和 `draft.json`。`map.txt` 按显示式、行内式和文字线索分组。工具未识别的原始字段仍以案例为准。 |
| `view WORK E1 S3 --raw --links --near 2` | 检查式子及其位置、结构、别名、近邻和相关符号。`--raw` 给节点树与重新序列化的 MathML。另查原文件确认版面。 |
| `find WORK term1 term2` | 区分大小写的任一词匹配。`--offset`、`--limit` 和 `--width` 可控制输出。 |
| `calc WORK JOB.json` | 检查单个作业或作业列表，打印逐步结果，不改输入。 |
| `build WORK PLAN.json OUT` | 展开计划中的证据与计算，检查后写 `OUT/result.json`。扫描后改过原件须重扫。 |
| `verify INPUT OUT` | 重读原材料，重建索引并回放结构、规范化摘录、定位和计算，检查常用合约形状。 |

编辑一份 `draft.json` 的副本作为计划，按实际要求填写，移除所有 `__REVIEW__`。不要复用示例答案。列表、字段描述、字段映射、常见 `required_fields` 和 `properties` 均有辅助识别。脚本检查常见类型、必填、枚举和部分数组约束，仅覆盖 JSON Schema 的一部分。复杂、嵌套或有专属文件要求的合约请人工逐项核对，必要时直接按原格式写结果。

- `{"$eq":"E1"}` 给出定位、结构树、候选符号和转写预览。`{"$eq":"E1","only":"latex_preview"}` 仅返回字符串。转写中的反斜杠在 JSON 字符串内写成 `\\`。保留有证据的人工更正和原始差异。
- `{"$cite":"S2"}` 展开所在段。可加 `"quote"` 限定连续子串。`normalized_excerpt` 合并 XML 空白，行内式以带编号的转写显示，并非原版逐字影印。`{"$cite":"#/article/text"}` 从 `case.json` 明确选取正文标量，按 JSON Pointer 转义。不得拿任务说明充当论文证据。
- `{"$calc":{...}}` 将同一份计算作业和结果写入对应字段。`case_id` 默认取自原件，`sources` 默认按所用编号汇集。显式写入来源列表会接管该字段，需把所有引用一起列全。另填真实状态、限制、变更及全部问题字段。手写说明、外部预览、单独提取的字符串和自定义字段不受完整回放保护。
- 命令失败会报告原因。`calc` 的可预期数学异常通过 `outcome` 返回，进程退出码不能代替科学判断。`build` 出错时不会以新结果替换旧文件。换案例用新目录，重扫后重新核对 `E/S`。

### 代入规则

先核对 `model.lhs`、`expr` 和 `aliases` 是否与原式的数学含义一致。`equation` 只在明确标量等式的窄子集上直接取式。可传额外 `expr` 或 `symbols` 与模型作树或别名字面比较。等价变形也可能触发 `different_tree`，须另给推导。没有可用模型时，可提供人工核过的 `expr`、`symbols` 和 `basis`，结果会注明未自动建立来源等价关系。

- `values` 用 ASCII 别名。量写成 `[数值, "单位"]`，非整数用十进制字符串。明确无量纲用 `"1"`，未知单位保持未报告。只提供单位字符串时仅做可行的维度运算。`where` 写比较式，`integers` 列索引。额外前提由阅读者逐一检查。
- 支持加减、显式乘除、绝对值 `abs`、整数幂 `**`（−12 到 12）和可精确处理的 `sqrt`。量值用有理数。仅解释受限算术节点，不调用输入函数。非有理根、隐式乘法、微积分、矩阵和分段推导需人工处理。含变量的表达式不会被当作恒等式证明。
- SI 基本单位、`Hz N Pa J W L g min h`、`% ppm` 和部分前缀见 [quantities.py](quantities.py)。单位乘除从左到右，写 `kg*m/s^2` 或 `kg m s^-2`，复合分母请用负幂。无偏移温标转换。`target` 同样带单位，默认精确比较，`atol` 是目标单位下有依据的绝对容差。残差按复算减参考，零参考不求比值。
- 约分保留原域。例如 `(t²−1)/(t−1)` 在 `t ≠ 1` 时由因式分解等于 `t+1`。在 `t=1` 原式无定义，多个吻合样本都不能消去这个限制。

### 识别边界与维护

[reader.py](reader.py) 索引 UTF-8 XML、常用文本及 JSON，最大单件 32 MB。XML 按局部名和同名兄弟序号定位。结构相同且 ID 对齐才是明确复本，只有树相同须复查。`--links` 按原写法、定义线索和邻近位置选少量候选，不能自动确定首次定义或排除重名。TeX、HTML、CSV 等按原文线索处理。遇内部实体声明、损坏文件、缺失字体、图像或 PDF 时核对警告和原件，人工补页码与图区，未能读取须单列。工作索引含材料正文和本地路径，请只在授权环境保管。

[structure.py](structure.py) 保留节点顺序和数学属性，样式、命名空间前缀与字节排版不保证无损。替代注释另列。转写供复核，不保证可直接编译。[delivery.py](delivery.py) 管理合约和回放。修改规则时，在 [selftest.py](selftest.py) 增加最小正例和近似反例，重跑上面两条演示路径。无需提交运行生成的索引或演示结果。
