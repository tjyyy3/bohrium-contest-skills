---
name: bio-replicate-stats-figure
description: >-
  Plot grouped biological measurements from raw.csv and design.json.
  Aggregate technical replicates, match paired individuals, and export
  an SVG, a 600 dpi PNG and an English caption for SD, SEM or 95% CI.
---

# 好任务

从实验长表生成个体散点、组均值、误差线和英文图注。按实验设计区分独立个体与重复测量，适用于动物、供体和独立培养等分组或配对数据。输入必须提供个体级测量。混样总数无法还原个体，不推断额外层级，不做单位换算、中位数、四分位距、显著性检验、多重比较或显著性标注。

# 好作品

在包根目录调用，输入路径和输出目录可使用绝对路径。使用 Python、Matplotlib 和 SciPy，离线运行。为每个案例指定独立的包外输出目录。

```bash
python -B -X utf8 make_plot.py raw.csv design.json ../output
```

按此结构填写设计。列名改成当前表头，组名按展示顺序列出。

```json
{
  "columns": {"group": "treatment", "unit": "mouse", "technical": "well", "value": "IL6_pg_mL"},
  "groups": ["Vehicle", "LPS", "LPS + Dex"],
  "paired": false,
  "error_bar": "SEM",
  "scale": "linear",
  "y_label": "Serum IL-6 (pg/mL)",
  "unit_name": "mice",
  "width_cm": 8.3
}
```

1. 读取 UTF-8 文件，允许 BOM。CSV 首行为表头，支持逗号、制表符、分号及引号字段。按映射找列，忽略无关列，去除表头和组名两端空白。无技术重复时将 `technical` 设为 `null`。个体编号按字符串保留前导零。
2. 忽略非目标组、缺失标识、空值、NA、nan 和非有限测量。支持科学计数法。线性保留零和负值，对数仅用正值。技术列存在时要求能识别孔号。相同组、个体、孔号的相同值只用一次，冲突值报错。无技术列且同一个体出现多行时，按本组该个体的全部有效行取平均，不能凭行数增加 n。
3. `linear` 使用原值，`log` 先对每条测量取 log10。组内按个体平均有效技术重复，不按孔数加权。非配对允许跨组重用编号，配对取所有目标组有效个体的交集。按个体数标出 `n = k`。
4. 在分析尺度上计算均值和误差半宽。SD 为样本标准差，方差分母 n−1。SEM 为 SD/√n。CI95 为 t 分布自由度 n−1 的 0.975 分位数乘 SEM。对数图将点、均值和区间两端分别取 10 的幂，显示原单位和几何均值。n 为 0 时保留组名和计数，n 为 1 时只显示点和均值，均不估计误差。
5. 按 `width_cm` 和 7.95 cm 高度排版，原样使用 `y_label`。优先使用 Arial，缺失时由 Matplotlib 回退到 Liberation Sans 或 DejaVu Sans。保留 SVG 文字，字号 6–8 pt。横向错开蓝点，空心方块表示均值，竖线表示误差。配对路径使用各点的最终坐标。图元前缀依次为 `pts`、`mean`、`err`、`pair`。个体编号经百分号编码后写入标识，涉及隐私时应先使用去标识化编号。

# 好效果

退出码 0 时检查 `figure.svg`、600 dpi 的 `figure.png` 与 `caption.txt`。英文图注写明每组 n、个体单位、中心量和唯一误差类型，按设计补充技术重复、配对剔除和对数处理。标准输出为包含 `groups`、`scale`、`paired` 的 JSON 摘要。按题面 6.2 和公开任务书的脚本要求写三个文件，未提供平台统一 `result.json` 的字段定义。

可用以下命令复测。第一参数指定包外测试目录，第二参数可省略，提供时应指向公开示例的两个输入文件所在目录。测试另用 NumPy 和 Pillow。

```bash
python -B -X utf8 test_plot.py ../checks ../example
```

遇到缺列、歧义标识、非法设计、带单位的测量字符串或排版空间不足时检查标准错误并修正源数据。超长标签、极端数值或过多重叠个体可能超出可画范围。相同轨迹可以重合，误差为零时两端与均值相同。
