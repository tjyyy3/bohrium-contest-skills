---
name: curve-digitizer
description: 从带坐标与系列说明的 PNG 或 JPG 科研曲线图、竖棒图估读数据，生成 series,x,y 表和文字、线条可编辑的 SVG。适用于线性、对数和相对高度轴，不用于照片或无标定信息的绝对测量。
---

# 曲线图片的数据恢复与可编辑重绘

## Harbor 必做步骤

1. 先读本例任务说明、输入清单、原图和配套 meta.json。若有 /input/case.json，核对 case_id、output_contract、路径、单位及系列顺序。每张图独立处理。保留原件，在 /app/work 下准备本例的工作副本。只用可见材料，离线运行。需要 Python 3.10+、NumPy、Pillow。
2. 检查图框四边、刻度与图例。按下方字段映射元数据，保留系列名、轴名、颜色、单位和刻度文字。所有像素位置以原图左上像素中心为 (0,0)，向右、向下为正。优先给定明确刻度像素，尤其是留白、断边或倒轴图。不要把图片边缘当作坐标框。
3. 必须执行下列命令。将 IMAGE、META 换为本例实际路径。若本例另定输出路径，以本例为准。首次运行或调整参数时先用 /app/work 下的独立目录试算，确认后写入指定目录。

```sh
mkdir -p /app/work /app/output
python3 -B -X utf8 /skills/weekly-skill/digitize.py "$IMAGE" "$META" /app/output
python3 -B -X utf8 /skills/weekly-skill/verify.py "$IMAGE" /app/output
```

4. 必须检查 data.csv 的表头恰为 `series,x,y`，逐系列比对起止位置、极值、交叉与缺口，逐根核对竖棒。打开 figure.svg 核对坐标范围、刻度、文字、曲线、线型与图例。文字用 text，数据在 id 为 data 的组下，每个系列有独立分组。脚本只生成矢量图元。需要预览且已装 PyMuPDF 时，在试算命令末加 `--preview` 生成矢量 PDF 与同尺寸 PNG，按任务约定决定是否交付。
5. 检查 result.json 的 plot_box、axes、series、checks 和 warnings。默认记录 files、sources、status、uncertainty 及元数据中的 case_id。题面未给完整统一模式，若运行时提供具体模式，必须在验证后按其字段、类型和文件名整理 result.json，保留真实状态及必要的误差说明。只交要求的文件。退出码 2 或 partial 时定位异常，修正可证实的输入再重跑。无法辨认的系列明示缺失，不能填造数据。

## 元数据映射

最小工作副本示例，实际数值必须来自本例。

```json
{
  "x_axis":{"label":"时间 (s)","range":[0,10],"ticks":[0,5,10]},
  "y_axis":{"label":"强度","scale":"log10","ticks":[1,10,100],"tick_pixels":[360,200,40]},
  "series":[{"name":"样本 A","color":"#1f77b4","type":"line"}]
}
```

- `plot_box` 为 [左,上,右,下]。省略时检测深色长直边。轴用 `x_axis`、`y_axis`，scale 取 linear、log10 或 height_fraction。对数刻度给正数原值。比例轴默认框底为 0、框顶为 1，若题目规定百分数则明确 range。range 分别按从左到右、从下到上填写，允许倒序。ticks 配合 tick_labels 保留原字面写法。单独给 ticks 时尝试匹配刻度线，失败则假设最小、最大刻度在框边。看到 outer ticks at frame 必须复核，必要时补 tick_pixels。
- 系列按原顺序列出，color 用十六进制、RGB 数组或 CSS 色名。区分 `type` 为 line、stick 或 bar。竖棒默认以范围内最接近零的高度为基线，对数轴用框底，特殊情况设置数值 baseline。相邻无间隔的等宽棒可给整数 bar_width_px。每棒输出中心 x 与端点 y。线条默认按列保留主轨迹，多值曲线设 `multi: true` 分支跟踪，CSV 按分支连续排列，允许重复 x。
- `legend_box` 是原图图例矩形，自动排除其中像素并在该位置重画图例。另用 `exclude` 矩形数组屏蔽文字与干扰。实际无图例设 `legend: false`。按图补 grid、boxed、font_size、font_family、title、axis_width 及系列的 linewidth、linestyle（dashed 或 dotted）、dash（像素长度数组）。join_px 控制重绘连线的最大列间距，CSV 不为缺失列补点。
- 对于误检，先检查标定和图例区域，再调整系列 hue_tol（默认 24 度）、threshold、min_points 或竖棒 min_height。深色水平数据线与网格混淆时用 `remove_grid: false` 并排除已知干扰。相同颜色无法可靠拆分时，另行按可见区域逐段复核。

## 验证边界

csv_svg_rmse_px 是数据重投影与 SVG 顶点的差，support_3px 是三像素内存在近色原图像素的点占比，ink_rmse_px_capped5 将距离截在五像素。两类指标都不能证明刻度正确或覆盖完整。必须独立核对至少两个已知刻度、线条覆盖和竖棒数量。重度遮挡、堆叠、细小标记、同色交叉、倾斜或多面板图需人工分区判断。字体、线宽和图例位置可近似，估读结果不代表原始实验记录。
