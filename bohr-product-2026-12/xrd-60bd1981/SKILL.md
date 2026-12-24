---
name: xrd-figure-selfcheck-repair
description: Audit and repair an editable two-panel Matplotlib XRD figure pack using data.json and the journal rules for xrd-60bd1981.
---

# XRD 图稿自查与修复

适用于题目约定的双面板 SVG。输入目录直接包含 `data.json`、`figure.svg`、`figure.png` 和参考工具 `tools/svg2png.py`。保留原包，在干净的独立目录中生成结果。

## 执行

在 Skill 根目录运行以下命令。替换两个带引号的路径。

```sh
python -X utf8 fix_figure.py "图稿包目录" "输出目录"
```

v2 第 6.2 节指定评测器直接执行根目录脚本。随包保留 `xrdskill/`。运行依赖 Python 3、lxml、Pillow 和 PyMuPDF，离线使用。无需生成脚本、安装 CairoSVG 或运行输入目录中的代码。

## 核对顺序

1. 读取栏宽、分图范围、按数组从 1 编号的样品及可选卡片。对照峰位的一位小数、样品名、图例、卡片号和分图编号。只把可识别化学式的计量数字设为下标，保留 PDF/JCPDS 编号。
2. 检查字号和颜色。按模板将字号的 SVG 用户单位视作点。优先采用两条曲线一致的颜色，分歧时参考同一样品的其他元素。保留模板的中性黑色图例文字，核对对应线段。
3. 从曲线和角度数组求横坐标映射，必要时参考裁剪矩形。核对刻度、峰顶、样品名与图例位置，对可定位的水平文字检查画布边界、压线和重叠。保留全部 ID、文字元素、曲线和卡片竖线坐标。
4. 检查输入 PNG 的双轴 dpi 和物理宽度。按公开工具的渲染方式，从修复后 SVG 导出默认 600 dpi 的 PNG。输入 PNG 缺失或损坏时记录一项并重新导出。

## 交付与复核

成功返回 0。检查输出目录中的 `figure.svg`、`figure.png`、`issues.json`。最后一项是 JSON 数组，每项仅有 `element`、`problem`、`fix` 三个字符串字段，按元素合并，位图用 `figure.png`。无问题时为 `[]`。v2 的脚本接口未定义额外问题枚举或第四个文件的模式。不要自行编造平台级 `result.json`。

失败时查看标准错误，检查依赖与原始文件，勿把上次输出作为本次结果。可用 `--report-only` 单独生成问题清单，此模式不用于评测。

## 适用限制与自测

只处理可编辑文字及约定 ID。不会补画缺失元素、改变实验数据、推断未知物相或按未给定的线宽阈值改图。复杂变换、任意 CSS、歧义样品代号、密集排版和多处同时错色需要人工复核。详见 [技术说明](docs/REFERENCE.md)。

```sh
python -B -X utf8 tests/run_verification.py --example "示例图稿包目录"
python -B -X utf8 tests/validate_package.py
```

自测仅使用可信的公开示例，像素对比测试会运行其参考导出工具。
