# G-scale · 从 TIFF 到可复核的显微组图

输入一组已有的灰度图像栈。每行是一个样品，左侧是样品名，每列是一个波长递增的通道。两通道及以上在最右侧加 Merge。图像保留完整视野，文字和标尺与图像分层。

## 先用合成几何图试一次

在包目录打开终端，使用已装 NumPy、Pillow、Matplotlib 的 Python。无需联网或图形界面。完整制作在 Windows 的 Python 3.12.2、NumPy 2.5.1、Pillow 12.1.1 和 Matplotlib 3.10.8 下实测。以下命令在一个**尚不存在**的目录生成两组斜线、圆盘和渐变图，调用正式入口，再从导出文件检查结果。

```sh
python -X utf8 demo.py try-grid
```

看到 `PASS` 后打开 `try-grid/output/figure.svg`。第一列应是灰度斜线，第二列有灰度圆盘，第三列为绿色斜线与品红圆盘。第二个样品刻意交换 TIFF 页次，列次仍应相同。对比 `try-grid/input/grid.b.json` 和输出的 `figure_info.json`，可核对缺省的有效位深和通道顺序。演示只检查 PDF 文件头及 PNG 宽度、分辨率，另逐像素核对六幅 SVG 嵌图并量测两把标尺。

## 换成自己的输入

```sh
python -X utf8 make_figure.py "try-grid/input" "second-run"
```

把两处目录分别换成自己的输入目录、空输出目录。路径含空格时保留引号。输入目录的 `figure.json` 可按下例填写。

```json
{
  "width_cm": 8.3,
  "samples": [
    {"name": "Grid A", "file": "grid.a.ome.tif"},
    {"name": "Grid B", "file": "grid.b.TIFF"}
  ]
}
```

- 图宽选 8.3 或 17.1 cm。列出 1–4 个样品，每个样品 1–4 页，每页宽高各 256–1024 像素。样品之间允许尺寸、标定和页序不同，通道集合与波长排序应一致。同一样品各页尺寸一致，每色段至多一个通道。
- 内嵌 OME 用 TIFF 第一个图像目录的 ImageDescription。支持带命名空间的 Pixels、Channel 与一一对应的 TiffData。未列出 TiffData 时按 Channel 顺序。有明确的冲突映射时停止。
- 普通 TIFF 按页序列出 Channels。去掉 .tif 或 .tiff 和可选的 .ome 后查同名 JSON。文件匹配先精确，后尝试唯一的忽略大小写匹配。键名忽略大小写。下例是第二行的等价写法，第二页是短波通道。

```json
{
  "PhysicalSizeX": 0.2,
  "PhysicalSizeXUnit": "µm",
  "SignificantBits": 16,
  "Channels": [
    {"Name": "Magenta 610", "EmissionWavelength": 610},
    {"Name": "Green 520", "EmissionWavelength": 520}
  ]
}
```

像素边长应为 0.065–0.5 µm，单位可写 nm、µm、μm 或 um，省略时按 µm。波长默认 nm。12–16 位有效信号存放在 16 位无符号灰度容器内。省略 SignificantBits 时记录 16，不用图中最亮像素倒推有效位深。

## 读取成品

| 文件 | 如何复核 |
|---|---|
| figure.svg | 放大可见原尺寸嵌入的显示位图。文字可编辑，标尺在第一列，均有独立元素 ID。 |
| figure.pdf | 单页，保留位图、文字和矢量比例尺。 |
| figure.png | 300 dpi，缩小时双线性重采样，放大时用最近邻。 |
| figure_info.json | 逐行保存名称、微米每像素、有效位深和每列原始计数的显示上下限。 |
| result.json | 成功运行后写入 status 为 success、outputs 为以上四个相对文件名的数组。公开要求未给出更细的统一字段定义，此处为本包采用的清单约定。 |

标尺长度占面板宽度 8%–40%，用白色无描边矩形。脚本在较暗的角落放标尺和单位，亮处用半透明底。底色和文字只在成品上叠加。可按 `标注 µm ÷ 像素边长 µm × 成品面板宽 ÷ 原始像素宽` 计算可见长度。

## 使用边界

源文件只读。SVG 和 PDF 保留原像素网格上的 8 位灰度或每分量 8 位的 RGB 显示数据，显示范围外有截断，Merge 有饱和，不能从成品还原 16 位计数。更换输入样品会重新估计整组显示范围，跨批比较需重新合并制作。标签特别长时可能错层或竖排，非拉丁文字的显示取决于本机字体。单组过长的标题会报错。

仅处理现有、正向、黑为零、方形物理像素、单层单时间点 TIFF。多序列、缺少标定、通道冲突、RGB 和非方形物理像素超出范围。遇到错误请核对原始导出信息，再用新目录重跑。脚本不修改数据来源，不作分割、计数或诊断。
