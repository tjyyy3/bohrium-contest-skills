# 科研图改字与中英排版

输入原图、明确的改字清单、字体要求和安全区域，输出修正图、标签核对表与结果索引。保留原始数据与连接关系。程序不做翻译或 OCR。

## 本地演示

在本目录用 Python 3.10+、Pillow 10+（含 FreeType）运行。推荐用环境中已有的 FontTools 核对字形表。需有本机拉丁、简体中文、上下标字体，例如 Arial、微软雅黑、Segoe UI Symbol，或 DejaVu Sans 与 Noto Sans CJK SC。脚本离线运行，不下载字体。选用新的演示目录。

```sh
python -B -X utf8 demo.py sample
```

打开 `sample/input/original.png` 与 `sample/export/figure.png`。示意图含转向轴标、双语标签、单位、离子比和删除项，所有数值仅用于排版。`sample/proof/pair-*.png` 左旧右新，`editable.svg` 在一张无字底图上保留可编辑文字，依赖同名本地字体。示意图下方的英文会按框宽换行，保留完整的 `equilibration time`。只有拉丁字体时可另跑 `python -B -X utf8 demo.py sample-en --english`，该示例使用另一组已指定的英文和纯文本符号。

试改一处合成标签。在 `sample/plan.json` 中找到 `id` 为 `unit` 的行，把 `neutral` 改为 `0.40 μg m⁻² s⁻¹`，另存为 `sample/variant.json`。重新排字时保留原演示结果。

```sh
python -B -X utf8 edit.py sample/input/case.json sample/variant.json sample/revised
python -B -X utf8 verify.py sample/input/case.json sample/variant.json sample/revised
python -B -X utf8 review.py sample/input/case.json sample/variant.json sample/proof2 sample/revised
```

## 将计划换成你的图

[SKILL.md](SKILL.md) 给出运行时路径。`caseio.py` 按 `input_files` 的路径、字节数和 SHA-256 核对清单。`source` 相对案例输入目录，输出文件名来自 `output_contract` 的 `figure` 和 `labels_check` 路径字段。未处理的必填字段会阻止生成。先确认核对表是否有指定的内部结构。

下面是一个合成计划，坐标只适用于相应画布。真实案例逐项重新测量，绝不套用示例数据。

```json
{
  "case_id": "local-axes",
  "source": "original.png",
  "language": "bilingual",
  "protect": [[110,40,3,340]],
  "labels": [
    {
      "id": "axis-y", "object": "纵轴", "old": "Fluxx",
      "zh": "净通量", "en": "Net flux", "rotate": 270,
      "erase": [41,178,30,63], "box": [15,50,80,300],
      "min": 16, "max": 23, "ink": "#153650"
    },
    {
      "id": "amount", "old": "5 mg", "neutral": "5 ± 0.3 mg L⁻¹",
      "unbreakable": ["5 ± 0.3 mg L⁻¹"],
      "erase": [231,115,66,34], "box": [148,86,250,76], "max": 21
    },
    {
      "id": "limit", "old": "n < 2", "delete": true,
      "erase": [400,206,70,32], "box": [400,206,70,32]
    }
  ]
}
```

- `zh`、`en`、`bilingual` 选择相应字段，双语默认中文在上，可逐项写 `"order":["en","zh"]`。`keep` 使用 `text`。独立的 `neutral` 只放明确跨语言不变的符号或标识。删除时只写 `delete` 和原信息。可填 `object` 和 `evidence` 说明对应对象和依据，计划顶层 `limitations` 记录未解限制。
- 词表可直接绑定。对嵌套列表写 `"glossary":{"file":"terms.json","rows":["approved"],"key":"code","fields":{"old":"source","zh":"Chinese","en":"English"},"require_all":true}`，行内用 `"term":"词条编号"`。同一词条可对应多个独立 `id`。对旧字到中文的简单字典用 `"fields":{"old":"@key","zh":"@value"}` 并省略 `rows` 和 `key`。不要求全表使用时，逐项复查报告中的 `unused`。歧义、未批准词条和缺项回到原始依据解决。
- 默认逐字保留。仅在授权转换时设 `"markup":true`，可写 `[[chem:O2^+]]`、`[[chem:Fe^3+]]`、`[[unit:cm-2]]`、`[[greek:Delta]]`、`[[sub:2]]`、`[[sup:14]]`。电荷用 `^` 明示。优先直接给出准确 Unicode。公式不是通用数学解析输入，复杂表达式需专用排版。
- `typefit.py` 按实测字形边界找最大可用字号，尽可能均衡分行，保护常见单位链、运算符及中英标点。把特殊公式、单位、专名列入 `unbreakable`，按转换后的精确短语填写。例如对“动态平衡温度（25 °C）”可指定 `["平衡","温度","25 °C"]`，对干重单位可将包含 `dry weight` 的整段指定为一项。程序不推测词义。用 `\n` 指定已批准硬换行。`rotate` 是整块顺时针 0、90、180、270 度。竖排汉字、双向文字和组合附标需另用具备整形能力的渲染器。
- `fonts` 可填按优先级排列的本地字体路径，集合用 `["字体文件路径",索引]` 作为一个元素。按规则固定区域字形、粗细和字体顺序，核查回退。没有 FontTools 时 PNG 以缺字位图对比代替字符表，需目检。`min` 默认 12，`max` 必填，范围 6 到 512 原图像素，`pad` 默认 2，`align` 可取 `left`、`center` 或 `right`。
- `erase`、`box`、`protect` 均为原图整数 `[左,上,宽,高]`，右下边不含在内。橙色擦除框需包住残边并有干净边缘，青色排版框需留白，紫色保护框应含安全间距。不同目标的区域不能交叠。删除时复制擦除框作为排版框。
- 平底会检查边缘、混色、孤立细线和剩余图形。不透明平底要求墨色亮度对比至少 3:1。这些检查可能拒绝多色字，也可能漏过贴着字的同色线。遇到纹理或穿字线，使用经核准的全图 `patch` 与 `mask` 工作文件路径。前者为对齐的无字底图，后者为 L 型 8 位二值 PNG，255 表示允许修补，0 表示保留。遮罩限于擦除框。必须复核遮罩内的线和新字下的底图。缺少可靠底图时不可猜补科学内容。
- 对标准静态 8 位 PNG 优先使用原尺寸 `scale=1`。`dpi` 默认 300，按实际要求设置。允许放大时 `scale` 2 至 4 会重采样基图，不增加真实细节，不能用于贴片。`verify.py` 检查文本、行序、边界、原图与成图散列，并重建 RGBA 像素。`review.py` 只为 PNG 生成工作校样。字体替换会造成校样偏差，应从计划重新导出。
- 仅当合约要求 SVG 且输入是简单静态 SVG 时，`vector.py` 可编辑与 `id` 匹配的纯文本，保留其他节点。需要零原点整数 viewBox、显式字体、精确旧字，省去 `erase`，设 `embed_allowed` 为 false 引用本地字体。仅确认有权嵌入时才可改为 true 并用 FontTools 子集化。复杂变换、样式、路径文字需另行处理。结构比对无法证明实际显示，务必在支持所用字体的查看器复核。

## 直接核对外部成图

仅用于同尺寸、允许区域外像素一致的 PNG。先实际查看返回图，逐行记录可见内容、清晰度、方向、位置和删除残留。`readback.json` 写入 `case_id`、实际来源 `source`、候选文件的 `figure_sha256` 和按计划顺序排列的 `labels`。每项含 `id`、`values` 和实查说明 `review`。`values` 是按语言块排列的真实回读字符串数组，自动换行还原原空格，保留指定硬换行，删除项用空数组。不可照抄计划冒充回读。与本地排字路径二选一。

```sh
python3 -B -X utf8 "$S/compare.py" "$C" "$P" /app/work/candidate.png /app/work/readback.json "$O"
```

该路径核对记录和变化区域，逐字节复制候选图。记录来源和视觉结论需由实际操作者负责。程序不能发现区域内所有图形损伤，也不能证明回读属实。
