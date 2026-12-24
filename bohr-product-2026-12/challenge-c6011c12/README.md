# series-figure-style-unify（challenge-c6011c12）

G01「科研绘图｜系列图的素材与风格统一」可复用 Skill：面向多图科研插图系列，提供色盲友好设计令牌抽取与锁定、跨图 SVG/CSS/matplotlib 风格漂移检测与自动修复、统一可编辑 SVG 生成与按需 PNG 预览、纯位图诚实检查与生图 Prompt 契约输出、动态 `output_contract` 绑定与校验。

## 目录结构
- `SKILL.md`：平台入口与分步执行规范（Harbor / DeepSeek Harness）。
- `SUBMISSION.md`：包含 `# 好任务`、`# 好作品`、`# 好效果` 的提交说明。
- `GITHUB_URL.txt`：公开 GitHub 作品链接。
- `references/palettes.json`：色盲友好配色预设（Okabe-Ito、Paul Tol Bright/Muted、IBM CB、Nature Muted）、字体字号层级、描边规范与面板标签约定。
- `references/image_gen_prompt_protocol.md`：生图模型素材复用（Track A）与整图重绘（Track B）锁定协议。
- `scripts/design_tokens.py`：设计令牌解析/抽取、CVD 色觉模拟与 WCAG 对比度审计、CSS / `.mplstyle` / `design_tokens.json` / `asset_manifest.json` 导出。
- `scripts/style_drift.py`：SVG/CSS/matplotlib 漂移检测与自动修复、跨图一致性（角色/面板标签/共享坐标尺度）检查、纯标准库位图元数据检查与 Prompt 契约生成。
- `scripts/contract_utils.py`：动态 `output_contract` 解析、语义绑定与类型/枚举校验。
- `scripts/series_style.py`：主 CLI（`build` / `check` / `style` / `extract` / `audit` / `fix` / `inspect-raster` / `prompt-spec`）。
- `validate_output.py`：运行时输出目录（`--dir`）与提交包合规性（`--package`）校验器。
- `tests/run_self_tests.py`：覆盖端到端构建、新增/替换复用、色盲与无障碍、SVG/CSS/matplotlib 漂移修复、位图嵌入与纯位图诚实降级、动态 `output_contract` 及包合规性的自测集。

## 快速命令
```bash
python -B -X utf8 scripts/series_style.py build --case case.json --out out
python -B -X utf8 scripts/series_style.py check --case case.json --out out
python -B -X utf8 scripts/series_style.py extract --sources fig1.svg --out style.json
python -B -X utf8 scripts/series_style.py audit --style out/style.json --files fig1.svg fig2.svg plot.py
python -B -X utf8 scripts/series_style.py fix --style out/style.json --files fig1.svg plot.py --out-dir fixed
python -B -X utf8 validate_output.py --dir out --case case.json
python -B -X utf8 validate_output.py --package .
python -B -X utf8 tests/run_self_tests.py
```

## 运行时输出
`out/result.json`、`out/style.json`、`out/design_tokens.json`、`out/series_style.css`、`out/series_style.mplstyle`、`out/mapping.json`、`out/asset_manifest.json`、`out/prompt_specs.json`、`out/figures/*.svg`（以及运行环境具备光栅化器时的 `*.png`）。

## 限制
- 本地不包含平台私有评测案例（`case-0101`–`case-0104`），全部自测基于可复现合成夹具。
- PNG 导出依赖运行环境光栅化器（`cairosvg`/`svglib`/`rsvg-convert`/`resvg`/`inkscape`）；无光栅化器时诚实标注 `required_png_missing`，绝不伪造 PNG。
- 纯位图输入需要运行环境生图模型配合 `prompt_specs.json`；纯标准库脚本不会假装完成像素级风格迁移。
