---
name: series-figure-style-unify
description: 为系列科研图稿提取并强制执行统一的设计令牌（色盲友好配色、字体字号层级、描边宽度、面板标签规范、图例与坐标尺度一致性）及素材映射；支持从结构化规格生成可编辑 SVG 与按需 PNG 预览，支持对已有 SVG/CSS/matplotlib 图稿执行跨图风格漂移检测与自动修复，并诚实处理纯位图/图片型图稿（输出锁定生图 Prompt 契约而非伪造编辑）。新增或替换图稿时复用同一 style.json、design_tokens.json 与 mapping.json，输出满足动态 output_contract 的 result.json。
---

# G01 系列图的素材与风格统一

## 何时使用与能力边界
- **适用**：
  1. 输入给出多张系列图的结构化规格（节点/阶段、科学标签、可选连线、布局方向、坐标尺度）、对象语义与可用素材、参考样式或参考图文件，需要生成风格统一、可编辑的系列图并固化可复用规则。
  2. 输入包含已有 SVG、CSS 或 matplotlib `.py`/`.mplstyle` 图稿，需要抽取设计令牌、检测跨图风格漂移并自动统一，同时 100% 保留原有科学文字、节点数与方向。
  3. 需要新增或替换系列中的某张图稿，沿用此前已确认的 `style.json`、`mapping.json` 与 `assets/` 对象素材。
  4. 案例要求调用平台**生图模型**生成对象素材或统一位图图稿（配合 `references/image_gen_prompt_protocol.md` 与 `prompt_specs.json`）。
- **明确不处理**：
  - 无任何图稿规格或科学内容、需要自行发明科学对象或实验数据的任务。
  - 纯位图（`.png`/`.jpg`/`.webp`）在无生图模型环境下的伪造像素改写（必须诚实报告 `raster_requires_image_model` 并输出锁定 Prompt 契约）。

## 输入约定
运行时输入位于 `/input/case.json` 与 `task.md`，常见字段：
- `case_id`、`question`/`task`
- `figures[]` / `figure_specs[]`：`figure_id`、`panel_label`、`title`、`nodes[]`（`id`、`label`/`text`、`asset_id`/`role`、可选 `shape`/`color`/`asset_file`）、`edges[]`（`from`/`to`、`label`、`line_style`）、`layout`（`orientation`: `horizontal|vertical|grid`、`cols`）、`scales[]`（`scale_group`/`quantity`、`unit`、`min`、`max`、`colormap`、`shared`）、`required_outputs`（如 `["svg", "png"]`），或已有矢量/位图路径 `source_svg` / `source_image`
- `style` / `style_rules` / `palette_preset`（`okabe-ito` 默认色盲友好、`tol-bright`、`tol-muted`、`ibm-cb`、`nature-muted`）：`palette`、`font_family`、`title_size`、`panel_label_size`、`font_size`、`legend_size`、`annotation_size`、`stroke_width`、`axis_stroke_width`、`connector_stroke_width`、`panel_label_style`（`upper_bold`/`lower_bold`/`lower_paren`/`upper_paren`）
- `reference_style_files[]`、`existing_css_files[]`、`existing_matplotlib_files[]`、`raster_files[]`
- `assets[]` 与 `mapping[]`/`asset_mapping`
- `output_contract`：支持 JSON Schema（`properties`/`required`/`type`/`enum`）、`fields`、`required_fields`/`optional_fields`、字典或列表格式

## 标准执行步骤（推荐在 `/app/work` 中间运行，结果写入 `/app/output`）

### 第 1 步：审读输入并判定任务路径
读取 `/input/case.json`、`task.md` 以及运行环境 `environment/resources.yaml`，逐条确认：
- 图稿数量、每张图的方向/节点数/科学标签/面板标签、共享图例与坐标尺度；
- 案例指定的对象素材及数量要求；
- 是否存在已有确认样式（`/app/work/style.json` 或案例附带）或参考风格文件；
- 是否存在 `source_svg` / CSS / matplotlib 文件，或纯位图输入与生图模型调用需求；
- `output_contract` 的全部字段名称、是否必填及期望类型。

### 第 2 步：抽取或锁定设计令牌（Design Tokens）
- 若仅有参考 SVG/CSS/matplotlib 文件而无显式 `style` 字段，先抽取令牌：
```bash
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py extract \
  --sources /input/ref_fig1.svg --out /app/work/extracted_style.json
```
- 若已有此前确认的样式与映射，**严禁改写已确认的核心颜色、字体、描边与角色映射**；在后续 `build` 中通过 `--existing-style` 和 `--existing-mapping` 传入锁定。
- 默认色板采用 **Okabe-Ito 色盲友好配色**（`references/palettes.json`），所有构建与校验都会自动执行三类色觉缺陷（deuteranopia/protanopia/tritanopia）区分度检查与 WCAG 文本对比度检查。

### 第 3 步：处理生图模型素材或纯位图输入（按需）
详见 `/skills/weekly-skill/references/image_gen_prompt_protocol.md`：
1. 若存在纯位图图稿，先用纯标准库检查其真实格式与像素尺寸：
```bash
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py inspect-raster \
  --files /input/fig_raw.png
```
2. **优先采用素材复用混合路径（Track A）**：若平台具备生图模型且案例要求对象素材图标，按每个唯一 `asset_id` 仅调用一次生图模型，生成统一白底/透明底对象素材保存到 `assets/<asset_id>.png`，并在 `mapping` 或节点中绑定 `asset_file`；之后由 `series_style.py build` 统一组装成可编辑 SVG（保留 `<image>` + 统一样式边框 + `data-node-id` + 科学标签）。
3. **整图位图重绘路径（Track B）**：先生成锁定 Prompt 契约：
```bash
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py prompt-spec \
  --case /input/case.json --style /app/output/style.json --out /app/output/prompt_specs.json
```
   调用平台生图模型时必须同时传入参考锚定图、资产参考图与 `prompt_specs.json` 中的锁定色板/字体/对象数量/禁止篡改约束。若运行环境无生图模型，**绝不伪造位图结果**，如实记录 `raster_requires_image_model` 并置 `status` 为 `partial`/`unable`。

### 第 4 步：执行系列图统一构建 / 漂移修复
```bash
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py build \
  --case /input/case.json \
  --out /app/output \
  [--existing-style /app/work/style.json] \
  [--existing-mapping /app/work/mapping.json] \
  [--render-png]
```
- 若需要对独立的已有 SVG / CSS / matplotlib `.py` 文件执行跨图漂移检测与自动修复：
```bash
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py audit \
  --style /app/output/style.json --mapping /app/output/mapping.json \
  --files /input/fig1.svg /input/fig2.svg /input/plot.py
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py fix \
  --style /app/output/style.json --mapping /app/output/mapping.json \
  --files /input/fig1.svg /input/fig2.svg /input/plot.py --out-dir /app/output/figures
```
- `build` 会同步产出全套可复用配置：
  - `/app/output/style.json`（核心样式配置）
  - `/app/output/design_tokens.json`（完整设计令牌与无障碍审计清单）
  - `/app/output/series_style.css`（可复用 CSS 自定义属性与角色样式类）
  - `/app/output/series_style.mplstyle`（可复用 Matplotlib 样式表，强制 `svg.fonttype: none` 保持文字可编辑）
  - `/app/output/mapping.json` 与 `/app/output/asset_manifest.json`（素材-角色-形状-色板映射及复用追踪）
  - `/app/output/prompt_specs.json`（生图模型锁定提示词契约）
  - `/app/output/figures/*.svg`（以及满足条件时的 `*.png`）
  - `/app/output/result.json`（含 `case_id`、状态、检查结果与动态 `output_contract` 字段绑定）

### 第 5 步：新增或替换图稿
将新增或替换的图稿规格放入 `figures`，沿用同一 `/app/work/style.json`（`--existing-style`）与 `/app/work/mapping.json`（`--existing-mapping`）重新运行 `build`。已确认对象会自动沿用完全相同的形状、色板索引与素材文件；案例未给出对应关系的新增声明素材会记入 `mapping.json.gaps` 与 `uncertainties`，绝不臆测。

### 第 6 步：双重一致性与交付校验
```bash
python -B -X utf8 /skills/weekly-skill/scripts/series_style.py check \
  --case /input/case.json --out /app/output
python -B -X utf8 /skills/weekly-skill/validate_output.py \
  --dir /app/output --case /input/case.json
```
核查项包括：每张图节点数与科学标签 100% 保真、无色板外颜色/非层级字号/非规范描边、同一语义角色在全系列图中形状与配色一致、面板标签规范统一、共享坐标尺度/单位/色带一致、以及 `output_contract` 全部字段与类型合规。

## 判断与真实性规则
- **科学内容零篡改**：节点数、布局方向、科学标签、边关系与坐标语义不得删改或捏造；XML 特殊字符安全转义，长标签自动换行但不丢字。
- **跨图强一致**：所有 SVG/CSS/matplotlib 产物严格受 `style.json` 与 `mapping.json` 约束；任何无法自动满足的要求（缺少 PNG 光栅化器、缺少生图模型、声明但无映射的素材、无法绑定的 `output_contract` 必填字段）均诚实写入 `limitations` / `uncertainties` 并将 `status` 降级为 `partial` 或 `unable`。

## 限制
- 脚本层为纯 Python 标准库实现；PNG 预览按顺序尝试 `cairosvg`、`svglib`、`rsvg-convert`、`resvg`、`inkscape`，若运行环境均不可用则如实报告 `required_png_missing`，绝不伪造 PNG。
- 脚本本身不联网、不内置 API 凭证，生图模型由平台 AI 按本 Skill 与 `prompt_specs.json` 在运行时调用。
