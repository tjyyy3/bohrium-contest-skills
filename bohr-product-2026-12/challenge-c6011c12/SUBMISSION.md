# 好任务

本 Skill 面向「G01 系列图的素材与风格统一」中反复出现的核心工程痛点：一篇论文或一套汇报包含多张科研插图时，不同图稿里同类语义对象的图标画法、配色、字体字号层级、描边宽度、面板标签（如 `A`/`B` 与 `(a)`/`(b)` 混用）以及图例/坐标尺度经常发生漂移；新增或替换单张图稿时，若缺乏机器可执行的统一设计令牌与素材映射，就需要手工返工核对整套视觉细节，同时还容易误改原有科学标签或节点数量。

- **适用对象与场景**：多图科研示意图/流程图构建、已有 SVG/CSS/matplotlib 系列图稿的风格令牌抽取与漂移修复、已有系列新增或替换图稿的规则沿用，以及结合平台生图模型进行对象素材复用（Track A）或位图风格统一（Track B）。
- **典型输入**：`/input/case.json` 与 `task.md`，包含图稿规格（方向、节点/阶段、科学标签、边关系、可选共享坐标尺度、已有 `source_svg`/`source_image` 或参考风格文件）、对象语义与可用素材、参考样式规则及案例 `output_contract`。
- **期望产出**：风格统一的可编辑 SVG 图稿（运行环境支持光栅化器时同步导出 PNG 预览）、可继续复用的全套配置文件（`style.json`、`design_tokens.json`、`series_style.css`、`series_style.mplstyle`、`mapping.json`、`asset_manifest.json`、`prompt_specs.json`）以及满足动态 `output_contract` 的 `/app/output/result.json`。
- **明确不处理**：缺少图稿规格与科学内容、需要自行发明实验对象或科学数据的任务；在无生图模型条件下对纯位图（`.png`/`.jpg`/`.webp`）伪造像素级风格转换。

# 好作品

本 Skill 采用「规范入口 + 预设参考 + 模块化纯标准库引擎 + 独立双端校验器」四层结构（全部为 UTF-8 文本文件，无第三方强依赖与二进制产物）：

- **入口与协议**：
  - `SKILL.md`：定义 Harbor / DeepSeek Harness 下的 6 步标准流程（审读输入→抽取/锁定设计令牌→生图素材或位图诚实检查→构建/漂移修复→新增/替换复用→双重校验）与真实性边界。
  - `references/palettes.json`：内置 5 套色盲友好配色预设（默认 Okabe-Ito，以及 Paul Tol Bright/Muted、IBM CB、Nature Muted）、字体字号层级、描边层级与 4 种面板标签规范。
  - `references/image_gen_prompt_protocol.md`：规范调用平台生图模型时的对象素材一次生成多图复用协议（Track A）与整图锁定提示词协议（Track B）。
- **核心模块（`scripts/`，纯 Python 标准库）**：
  - `scripts/design_tokens.py`：设计令牌解析与已有样式锁定（`--existing-style` 默认防止后续案例意外覆写已确认核心样式并记录冲突）、从现有 SVG/CSS/matplotlib/JSON 抽取令牌、Viénot/Brettel 矩阵三类色觉缺陷（deuteranopia/protanopia/tritanopia）区分度与 WCAG 文本对比度审计，以及 `design_tokens.json`、`series_style.css`、`series_style.mplstyle`（强制 `svg.fonttype: none`）、`asset_manifest.json` 导出。
  - `scripts/style_drift.py`：跨图 SVG/CSS/matplotlib 风格漂移检测与自动修复（色板最近感知色映射或按角色强制对齐、字体族归一化、字号/描边吸附到层级令牌、面板标签规范统一，修复前后强制校验科学文字 100% 保真）；跨图一致性审计（同角色跨图形状/配色锁、面板标签规范统一、共享坐标尺度/单位/色带对齐）；纯标准库位图魔数与分辨率检查（PNG/JPEG/WebP/BMP/GIF/TIFF）及锁定 `prompt_specs.json` 生成。
  - `scripts/contract_utils.py`：动态解析多种 `output_contract` 形态（JSON Schema `properties`/`required`/`type`/`enum`、`fields`、`required_fields`/`optional_fields`、字典、列表），完成已验证字段的语义绑定与类型适配；无法绑定的未知字段置 `null` 并如实记录 `output_contract_field_unbound` 与 `partial` 状态，绝不伪造。
  - `scripts/series_style.py`：统一 CLI（`build` / `check` / `style` / `extract` / `audit` / `fix` / `inspect-raster` / `prompt-spec`）。SVG 生成支持方向自适应边路由、6 种矢量形状、`<image>` 位图素材嵌入并保留 `data-node-id` 与统一样式框、中英文长标签 `<tspan>` 自动换行保真、统一面板标签与共享图例条；新增或替换图稿时通过 `--existing-style` 与 `--existing-mapping` 沿用已确认规则。
- **校验与自测**：
  - `validate_output.py`：支持 `--dir`（校验 `result.json`、全套可复用配置、跨图 SVG 风格与科学内容、共享尺度、`output_contract` 合规性）与 `--package`（校验 UTF-8 纯文本类型、文件数 ≤ 48、单文件 ≤ 500 KB、总大小 < 1.8 MB、零 `__pycache__`/二进制/符号链接/密钥、`SKILL.md` frontmatter、`SUBMISSION.md` 三段标题与 `GITHUB_URL.txt`）。
  - `tests/run_self_tests.py`：7 组覆盖主流程、漂移修复、位图诚实降级、动态契约与包合规性的自动化自测。

# 好效果

本地仅可获取公开题面（`challenge.json` 与 `task.md`，`datasets` 为空，无平台私有测试案例 `case-0101`–`case-0104`），全部验证均在本地 Python 3.12.2 环境下使用 `python -B -X utf8` 基于合成与对抗夹具实测完成：

- **主流程与新增/替换复用**（`series_build_and_reuse`）：2 张图（横向+纵向、3 个语义素材、共享温度尺度）生成 `status=success`、2 个可编辑 SVG 及全套 8 个配置/元数据文件，Okabe-Ito 通过 CVD 与 WCAG AA 对比度检查；随后替换第 2 张图并新增第 3 张图（网格布局），同时故意在输入中混入冲突字体/色板，`--existing-style` 与 `--existing-mapping` 成功锁定原有样式并记录 `locked_style_conflicts`，全部校验通过。
- **色盲安全与跨图尺度漂移检测**（`cvd_accessibility_and_scales`）：验证 Okabe-Ito 判定 `cvd_safe=true`，红绿配色 `#CC0000`/`#008800` 检出 CVD 混淆告警；两张图共享 `temp` 尺度但单位/范围不一致（`K` `[300,900]` vs `C` `[0,600]`）时准确检出 `scale_unit_mismatch` 与 `scale_range_mismatch` 并降级为 `partial`。
- **令牌抽取与 SVG/CSS/matplotlib 漂移自动修复**（`extract_audit_fix_svg_css_mpl`）：从参考 SVG 抽取设计令牌后，对含错色、错字体、错字号、错描边和面板标签漂移 `(b)` 的 SVG、CSS、matplotlib `.py` 执行 `audit`（全部检出漂移）与 `fix`，修复后 3 类文件漂移数均降至 0，科学文本 `Catalyst Bed & Flow` 与 `Kinetics` 完整保留，且 matplotlib 脚本自动补齐 `svg.fonttype='none'`。
- **混合位图素材嵌入与纯位图诚实处理**（`hybrid_assets_and_honest_raster`）：临时目录构造有效最小 PNG（48×48）与 JPEG（640×480），`inspect-raster` 准确解析格式与宽高；混合案例中 Fig 1 成功拷贝并嵌入 `assets/mixer_icon.png` 且保留 `data-node-id="n1"`，纯位图 Fig 2 不伪造转换，诚实记录 `raster_requires_image_model`、输出 2 条锁定 `prompt_specs.json` 并将状态置为 `partial`。
- **动态 `output_contract` 与对抗边界**（`dynamic_contract_and_adversarial`）：JSON Schema 形态的 `output_contract` 成功绑定已知字段，未知必填字段 `mystery_vendor_score` 置 `null` 并记录 `output_contract_field_unbound`；中文长标签 `<tspan>` 换行与 `& < >` XML 转义、未知方向回退、未映射声明素材 `ghost_asset` 记录 `unmapped_asset`、本机无 PNG 光栅化器时如实记录 `required_png_missing` 均通过校验。
- **既有 SVG 构建整合与跨图角色/面板冲突检出**（`existing_svg_build_and_cross_drift`）：`build` 对 `source_svg` + `existing_css_files` + `existing_matplotlib_files` 自动修复至 0 漂移并保留文字；独立 `audit` 准确检出跨图同角色形状/色板不一致（`cross_figure_role_drift`）与面板标签混用（`mixed_panel_label_conventions`）。
- **提交包合规校验**（`package_hygiene` + `validate_output.py --package .`）：7/7 自测全部通过，提交包共 12 个 UTF-8 文本文件，总计远低于 48 文件 / 1.8 MB 限制，零 `__pycache__`、零二进制、零符号链接、零敏感凭证。

**已知限制与可能失败场景**：
1. 本地无官方私有测试集与实时平台生图模型 API，生图模型调用链路仅通过 `prompt_specs.json` 与混合 `<image>` 嵌入在脚本层验证，尚未在真实平台生图模型下端到端运行。
2. PNG 预览生成依赖运行环境是否安装 `cairosvg`、`svglib`、`rsvg-convert`、`resvg` 或 `inkscape`；若环境均未提供，则仅输出可编辑 SVG 并诚实降级为 `partial`。
3. 对缺乏结构化节点且纯位图化的复杂论文原图，纯标准库脚本无法直接完成像素级重排或风格迁移，必须依赖运行环境生图模型或人工提供矢量/结构化规格。
