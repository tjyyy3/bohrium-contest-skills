# G-trace

把有配套坐标说明的折线图、竖棒谱图转成可核对的估读表和可编辑图稿。计算在本机 CPU 上完成。适合找回旧图大致形状、比较峰位或改图，不应将估读值当作原始测量。

当前交付版的 `demo.py` 提供 `log`、`thin`、`sticks`、`mixed` 四组。首轮版本仅有前三组。最终版新增线棒混合演示，并改进了密集刻度、相近色、多系列 JPEG、笔画宽度与网格方向的处理。各版同图实测见 [SUBMISSION.md](SUBMISSION.md)。

## 三分钟上手

在包目录使用 Python 3.10 或以上版本。运行只依赖 NumPy 和 Pillow，版本下限见 `requirements.txt`。已有依赖时直接运行。需要安装时可在自己的虚拟环境执行 `python -m pip install -r requirements.txt`。

```sh
python demo.py trial
python digitize.py trial/log/chart.png trial/log/meta.json recovered
python verify.py trial/log/chart.png recovered
```

第一条命令需要空目录或新路径。它现场合成四个案例，分别放在 `trial/log`、`trial/thin`、`trial/sticks`、`trial/mixed`，在子进程调用正式入口，并对照生成几何检查像素误差。依次覆盖对数双线、压缩细线、相对高度谱棒和线棒混合图。每个案例都可查看原图、`meta.json` 和 `result/figure.svg`。比较时可在矢量编辑器中打开 SVG，双击轴名改字，在对象列表展开 `data`，选 `series-1` 改色。在 `sticks` 示例选 `stem-1-3`，或在 `mixed` 示例选 `stem-2-3`，可单独移动一根棒。建议另存编辑稿，以免覆盖原始恢复结果。

## 换成自己的图

```sh
python digitize.py chart.jpg meta.json run1
python verify.py chart.jpg run1
```

启动顺序固定为图片、元数据、输出目录。使用新目录，避免旧文件和失败的运行混在一起。原图应为单个正放、近白底的 PNG 或 JPEG 绘图区，透明图层会合成到白底。下列 JSON 是 `trial/log` 的显式标定写法。可另存为 `anchors.json`，运行 `python digitize.py trial/log/chart.png anchors.json calibrated`。显式框边和刻度来自该演示的绘制坐标。换图时重新量取这些位置，或删掉框和像素数组让脚本检测。

```json
{
  "title": "Crossing profiles",
  "plot_box": [76, 36, 576, 300],
  "x_axis": {
    "label": "Time", "unit": "s", "scale": "linear",
    "ticks": [0, 2, 4, 6, 8, 10],
    "tick_pixels": [76, 176, 276, 376, 476, 576]
  },
  "y_axis": {
    "label": "Signal", "scale": "log10",
    "ticks": [0.01, 0.1, 1, 10, 100],
    "tick_pixels": [300, 234, 168, 102, 36]
  },
  "series": [
    {"name": "Probe", "color": "#1969a8", "type": "line"},
    {"name": "Control", "color": "#bb4527", "type": "line"}
  ]
}
```

### 坐标与字段

- `plot_box`、`legend_box` 和 `exclude` 中的矩形都使用原图绝对像素 `[左, 上, 右, 下]`，第一像素中心为 (0,0)。矩形也可写为 `{"x":76,"y":36,"width":500,"height":264}`。沿轴线中心量，不要计入刻度文字或页边。
- 轴可用 `x_axis`、`xAxis`、`axes.x`、平铺的 `x_ticks`、`x_range`、`x_label` 等写法，y 同理。`range` 是左右或下上框边的实际数值，允许反向。只有刻度值时按从左到右、从下到上提供。若纵轴按从上到下列出，写 `"tick_order": "top_to_bottom"`。用实际像素配对最可靠。显式范围优先于自动检测，不能用内侧首尾刻度冒充边界。
- `ticks` 可为数字、数值字符串，或 `[{"value":0.1,"label":"10⁻¹","pixel":234}, ...]` 形式的对象列表。成对数组需另写 `"tick_pair_order":"value,pixel"` 或 `"pixel,value"`。同长度的 `tick_labels` 单独控制显示。对数轴用正值，如 `[0.01,0.1,1]`。已取对数并作为普通数字绘制的轴应使用线性刻度。
- 对没有绝对纵轴的谱图可写 `"y_axis":{"scale":"height_fraction","label":"Relative height"}`，取 `(底部像素 - 尖端像素) / 框高`。显式 `height_percent` 默认范围为 0 至 100。明确写入 `"ticks":[]` 可隐藏无依据的刻度文字。比例轴若单位写为百分号，默认上界为 100。要保留 0 到 1 的数值并显示百分号时可同时给定 `range`、`ticks` 和 `tick_labels`。
- 系列也可用 `curves`、`lines`、`traces`，或 `"series":{"A":"#256dae","B":[184,53,36]}`。支持 `name/label/id`、`color/colour/rgb/hex`、`type/kind/chart_type`。RGB 三元组全部不大于 1 时按归一化解释。精确 RGB 比颜色词更可靠。常见泛称可能自动取样，设系列 `"sample_color": false` 可关闭。系列名必须唯一。名称、色彩和类型也可以分别用 `series_names`、`series_colors`、`series_types` 传递等长列表。
- 竖棒用 `"type":"stick"` 或 `"type":"bar"`。默认从线性轴的零值起算，零位不在范围内时取靠近零值的框边，对数轴默认从下框边起。可按系列指定 `baseline`。同色线与棒可借助共同基线拆分。同色同类不自动分配身份。

### 复核与修正

|现象|先查什么|有依据时怎样重跑|
|---|---|---|
|曲线整体平移、刻度都对不上|检查 `plot_box`、`axes.*.limits`、刻度方向|`range` 给真实边界，或给两个以上分散的 `tick_pixels`。自动识别到刻度吸附可能估计 −0.5 像素，根级 `tick_offset_px` 设为 0 可关闭|
|图例或注释被识为数据|看色块、文字和真实曲线是否相连|根级 `legend_box` 或 `"exclude":[[左,上,右,下]]`。矩形内的数据也会被排除。无图例可写 `"legend":false`|
|细线漏点、近色交换|用笔画内部复核颜色，检查 JPEG 色晕|系列 `threshold` 是 0 到 1 的笔画权重下限，线默认 0.13，棒默认 0.26。降低阈值会增加伪点。优先用清晰原图|
|近邻棒合并或跨过了基线|检查棒间空白、基线与最小高度|系列 `min_height` 默认 3 像素。仅在已知等宽且相接时指定 `bar_width_px`，或对明显高度跳变试 `split_touching`|
|灰色平线误删、图形识别有误|检查报告和原始像素|按系列试 `remove_grid=false`、`remove_legend=false`、`marker=false` 或 `outline=false`，比较改动前后|
|图稿需要改风格|对照原图的图例、边框、线宽|根级 `boxed`、`grid`、`grid_color`、`font_family`、`font_size`。系列 `linewidth`、`linestyle`（如 `"--"`）、`join_px` 控制显示。轴内 `tick_direction` 可设为 `in` 或 `out`。`grid` 也可写成 `{"x":true,"y":false}` 只绘竖网格。设 `join_px` 为 1 可只连相邻列|

## 三个运行时文件

- **data.csv** 使用 UTF-8，首行为 `series,x,y`。折线是一列像素的估计中心或可见空心标记中心，竖棒是一根一个尖端。正常按系列、横向像素排列。断开处不编造观测。显式 `multi` 分支可有重复横坐标，表中不附加分支列。
- **figure.svg** 保持像素画布，轴名、刻度和图例使用 `text`。曲线为 `polyline`，竖棒为 `line`，成对空心棒为 `rect`，识别到的空心标记为 `circle`。对象按 `data-series` 分组。无位图和外置字体文件。字体可用性、长标签或很窄的边距会影响排版。
- **result.json** 报告 `status`、`files`、`sources`、`plot_box`、`axes`、`series`、`legend`、`uncertainty`、`warnings` 和 `checks`，另列框来源 `frame_method` 及网格方向 `grid`，有 `case_id` 时保留。公开说明未列出统一清单的完整字段，本包采用此本地结构。未做平台兼容性认证。

退出码 0 仍需读警告。缺失系列或局部颜色支持不足时标记 `partial`，退出码 2，保留已有观测。参数或标定错误也会退出 2，请先读终端错误。单独执行 `verify.py` 会检查图元、文字、颜色、刻度、边界、数据与图形的双向对应，并在原图附近搜索相似颜色。报告中的 `support_3px` 是附近有相似墨色的点占比，`csv_svg_rmse_px` 是表格与图稿投影误差。两者都无法替代独立真值验证。

### 如何判断一列数据是否可信

先单独检查标定。读取 `axes.x` 和 `axes.y` 中的 `method`。`explicit ticks` 使用显式锚点，`frame range` 使用给定边界，`relative frame` 从框高计算，`detected ticks` 从轴线处的笔画匹配。`label centres` 是由轴外成组标签位置估计的低置信标定，`outer ticks at frame` 假设外侧刻度落在边界。后两者特别需要补充锚点复核。`error` 是拟合的最大像素残差。只有两点时残差可以为零，仍可能认错位置。

线性轴 `units_per_pixel` 给出移动 1 像素的数值变化。对数轴 `decades_per_pixel` 为 d 时，移动 1 像素对应约 10 的 d 次方倍。对尖峰，横向错 1 像素也可能带来很大的纵向差。应在原图抽查峰顶、交点和起止段，查看 `column_coverage`、`max_gap_px` 和自检报告。已指定 `linewidth` 时优先沿用，否则根据局部笔画明暗和斜率估计显示宽度。

## 限制

仅面向二维单面板。没有通用 OCR，不自动解释双纵轴、横轴对数、断轴、透视、复杂底纹或照片。压缩严重、曲线完全重叠、同色注释、短虚线、密集峰、接触棒、封闭标记及误差棒可能产生错配。暗网格和轴线附近可能漏点。对数轴的像素误差对应乘性误差。无法从不可见部分推断实验数据，原图不足以定量时请明确报告。
