# 曲线估读与可编辑重绘

有了原图和坐标说明，可以估读一张二维科研折线或竖棒图。结果保留可核查的像素标定，线条、竖棒和文字可以分别编辑。数据精度受原图限制。

## 一分钟上手

在包根目录，用已装 NumPy 和 Pillow 的 Python 3.10 或更高版本运行。无需联网、浏览器服务、模型、GPU 或字体文件。依赖下限见 requirements.txt。本地开发实测环境为 Python 3.12.2、NumPy 2.5.1、Pillow 12.1.1。

```sh
python -B -X utf8 demo.py quick-look
```

选择尚不存在的演示目录。打开 `quick-look/index.html`，并排查看原图和 SVG。`log` 案例含相近的两种蓝色、对数主次刻度和 JPEG 压缩。`mix` 案例含水平参考线和被遮挡的竖棒。两个子目录分别存有输入图、`meta.json` 与 `out`。演示脚本会调用正式入口和复核器，再用独立生成函数计算误差。只想试其中一图可运行下列命令。

```sh
python -B -X utf8 digitize.py "quick-look/log/source.jpg" "quick-look/log/meta.json" "trial"
python -B -X utf8 verify.py "quick-look/log/source.jpg" "trial"
```

## 换成自己的图

按 `digitize.py <图片> <meta.json> <输出目录>` 传三个位置参数。路径含空格时加引号。运行目录不限，脚本文件放在一起。用新目录区分每次试算，避免同名结果被覆盖。有效输入会在该目录生成下表中的文件。

| 文件 | 如何使用 |
|---|---|
| `data.csv` | UTF-8，列固定为 `series,x,y`。按输入系列顺序输出。线条估读各可见列的中心，竖棒每根输出中心 x 和端点 y。名称含逗号时用标准 CSV 读取器。 |
| `figure.svg` | 与原图同尺寸。`axes` 组含轴线与文字，`legend` 组含图例。展开 `data` 后按 `data-series` 找到系列，折线为 polyline，棒为独立 line。在副本中换色、改文字或拖拽节点。 |
| `result.json` | 包含状态、来源文件名、产物文件名、`plot_box`、`axes`、`series`、`checks`、`warnings` 与估读说明。输入有 `case_id` 就保留。 |

正常退出码为 0。输入错误返回 2 并说明原因。存在未检出的系列或近色支持不足时，查看状态 `partial` 的结果与警告，重新核对。错误运行不能沿用旧文件充当新结果。`ok` 只表示脚本完成了内置检查。

## 元数据速查

以下为独立的结构示例。接入新图时替换所有数值与颜色。与演示配套的完整示例可由 `demo.py` 本地生成。

```json
{
  "plot_box": [96, 42, 816, 420],
  "x_axis": {"label": "Time", "unit": "s", "ticks": [0, 5, 10], "range": [0, 10]},
  "y_axis": {"label": "Response", "scale": "height_fraction", "ticks": [0, 0.5, 1],
             "tick_labels": ["0%", "50%", "100%"]},
  "series": [
    {"name": "Reference", "color": "#1b4871", "type": "line", "linestyle": "dashed"},
    {"name": "Peaks", "color": "#af461a", "type": "stick", "baseline": 0}
  ],
  "legend_box": [102, 48, 232, 98],
  "grid": false
}
```

| 手头信息 | 填写方法 |
|---|---|
| 坐标字段不同 | 接受 `x_axis`、`axes.x`、`xAxis` 或 `x_ticks`、`x_label`、`x_range` 等平铺字段，y 对称。`title`、`name` 可作轴名，`unit` 可单列。轴名缺失时留空并记录警告。 |
| 已知刻度像素 | `ticks` 和 `tick_pixels` 等长，例如 `[0.01,0.1,1]` 对应 `[390,215,40]`。也支持 `{"value":0.01,"pixel":390,"label":"10⁻²"}` 元素。给定的像素优先，明显矛盾的范围或残差大于 2.5 像素的拟合会报错。 |
| 仅知坐标范围或刻度 | `range` 是坐标框边界值，x 按左到右，y 按底到顶。无范围时按刻度长短与相对间距匹配，失败时假设两端刻度在框边并警告。刻度顺序不确定、无框或两端留白时，人工补充有依据的锚点。 |
| 对数和比例 | 对数传正的原始刻度，切勿把指数当值。比例轴默认为 0 到 1，例中 50% 导出 0.5。若要求输出 50，给 `range: [0,100]` 和相应数值刻度，或用 `percent`。百分号只控制文字时使用 `tick_labels`。 |
| 系列字段不同 | 支持 `series` 数组、`curves` 名称到颜色的映射，以及 `label`、`kind`、`chart_type`、`color_hex`、`rgb` 等。颜色用十六进制、CSS 色名、0 到 255 或归一化 RGB 数组。对 blue、red 等笼统色名，脚本会在邻近色相内取高色度核心的代表色，变化时写入警告。可设 `sample_color: false` 禁用。优先指定精确色值。 |
| 图形外观 | 可给 `title`、`font_size`、`font_family`、`boxed`、`grid`、`axis_width`。系列支持 `linewidth`、`linestyle` 和 `dash` 像素数组。`legend_box` 和 `exclude` 使用原图像素，矩形顺序同 `plot_box`。 |

## 怎样判断能否使用

`axes` 内的 `method` 说明标定依据，`limits` 给出框边估值，`tick_pixels` 可与原图逐个核对。在线性轴上每像素的数值步长为范围跨度除以轴长。对数轴每像素倍率为两端值之比的绝对对数除以轴长后取指数。相对高度为端点到底边的距离除以框高。线宽、压缩、遮挡和刻度读数还会带来额外误差。

`verify.py` 独立读回 CSV 和 SVG，核对图幅、文字、刻度、图例、系列、基线和点数。`csv_svg_rmse_px` 衡量重投影一致性，`support_3px` 表示三像素内有近色墨迹的点占比，`ink_rmse_px_capped5` 将距离截在五像素。这些指标无法证明选对了轴、系列或所有峰。尤其要看缺失区和同一 x 的纵向误差。

- **缺段或多出线条**　先核对 `plot_box`、颜色、图例和遮挡。`threshold` 为墨迹权重门限，线默认 0.13，棒默认 0.26。调低可能带入杂色。`join_px` 只控制 SVG 跨缺口连接，设为 1 可保留所有缺列。`multi: true` 可输出同一颜色的多个分支，CSV 按分支排列，允许重复 x。
- **灰黑线与网格混合**　确知长直线是数据时可设 `remove_grid: false` 并显式屏蔽干扰。图例或标注与数据同色时优先给出矩形。图框边缘的深色线会被裁去少量像素，必要时核对 `frame_pad`。
- **竖棒**　默认基线取可见范围中最靠近零的位置，对数轴用框底。非标准基线须填原值。`bridge_px` 控制跨越短遮挡的最大空行数。相接棒可给 `bar_width_px`，或在高度有明显阶跃时试 `split_touching: true`。等高无缝相接棒无法从像素确定根数。
- **应当停下的情形**　缺少数值标定、同色同类交叠、严重压缩、折线在数个像素内反复折返、无法分开的文字或堆叠柱。线棒同色时仅尝试利用基线和垂直长度分开，交叉和短棒需人工复核。对缺失的区段不作原始实验值承诺。

脚本不做 OCR，不读取远端数据。对任意附加字段或特定结果模式，先按实际案例说明转换，无法判断的字段保持未决。
