# 好任务

**任务**：把科研图表（折线、散点、光谱、统计柱/箱线与误差棒图、显微比例尺图、多面板图、以及配对字面表格）读成**带位置、单位、精度与不确定性的可复核结构化数据**，而不是一段概括性文字。对不含定量坐标轴的实物照片或结构示意图，明确标注定量对象不适用（`N/A`）并仅提取可见标签与部件描述，不强行编造读数。

**典型输入**：Harbor 运行时 `/input/case.json` + `/input/task.md` + 声明图片（如 `artifacts/*.png`）+ `material.json` / CSV 字面表格；问题覆盖坐标轴判别与单位换算、曲线/标记/峰值数字化、误差棒与显著性标记提取、比例尺实际尺寸换算、多子图关联以及图文交叉核对。

**期望产出**：`/app/output/result.json`（保留 `case_id` 与全部原始 `output_contract` 字段，包含 `status`/`status_reason`、`result`、带 `location` 与 `level` 的 `claims`、`uncertainties`、`sources`、`changes`、`limitations`）及 `/app/output/*.csv` 等可复核工件。

**明确不处理**：不凭图像猜测化合物或峰归属；不补造未绘制的数据点；不给未声明定义的误差棒安上 SD/SEM/CI 语义；不重建缺失像素的论文图注（仅列为缺口）；不篡改原表列序或数字。

**为什么值得做**：科研读图高频且易因忽略对数轴、`mV`/`V` 前缀、双轴归属、像素量化误差、抗锯齿取色漂移或图文不一致而引入错误。把“案例清点与 SHA-256 核验 → 带像素网格裁剪读图 → 轴标定与残差校验 → 曲线/峰值/误差棒/比例尺量化 → 契约与覆盖率核验”固化为离线标准库工具链，可显著降低误读与返工。

# 好作品

**入口与路径约定**：`SKILL.md`（有效 `name`/`description` frontmatter），所有命令严格面向 Harbor 挂载路径 `/skills/weekly-skill/scripts/...`、输入 `/input/...`、工作区 `/app/work` 与输出 `/app/output`。核心为明确的两步主命令工作流与按需测量子命令：

1. **命令 1 — 案例清点、完整性校验与字面表提取**：
   `python3 -B /skills/weekly-skill/scripts/case_intake.py --case /input/case.json --task /input/task.md --work /app/work --out /app/output`
   - 解析 `case.json`、`task.md`、`output_contract` 与 `organizer_supplied_scope`。
   - 对声明图片逐一核验存在性与 SHA-256（不匹配立即写入 `uncertainties`），执行像素检查（输出宽高、候选暗色坐标轴线及抗锯齿聚类色 `color_clusters`），非 PNG 若安装 Pillow 则转存至 `/app/work/converted_*.png`。
   - 从 `material.json` / CSV 原样提取全部 `required_literal_source_table_ids` 与表格结构至 `/app/work/extracted_tables.json`，缺失 ID 显式报错记录。
   - 生成 `/app/work/intake_manifest.json`，并在 `/app/output/result.json` 尚不存在时尽早落盘诚实的 `partial`（或 `insufficient_evidence`）初稿。

2. **读图与靶向数字化（纯标准库 `scripts/chart_tool.py`）**：
   - `crop --image ... --box L,T,R,B --scale 2 --grid 50 --out ...`：局部放大并叠加原图坐标像素网格与 3×5 数字标尺，辅助视觉精读刻度像素与图例。
   - `calibrate`：基于 ≥2（推荐 ≥3）个真实刻度像素点做最小二乘线性 / `log10` 拟合，输出 `resolution_per_px`（或 `factor_per_px`）、轴空间与数据空间残差，并检测非单调/错位刻度告警。
   - `extract --csv ...`：在显式 `plot_region` 内按颜色提取曲线（连续纵向聚簇跟踪、多簇冲突告警、`±half_width` 像素误差映射至不对称 `log10` 上下界、局部峰值摘要）或离散标记质心，同时导出 CSV。
   - `measure`：支持显微 `scale_bar` 像素→物理长度/等效圆直径换算（含 ±1 px 误差传播）、柱/箱线/误差棒 `intervals` 映射与半宽计算、光谱 `peaks` 局部峰位与半高宽（FWHM）估算。
   - `project`：支持 `--x`/`--y`/`--px2`/`--py2` 单点与像素间距映射。

3. **命令 2 — 最终契约与范围覆盖核验**：
   `python3 -B /skills/weekly-skill/scripts/chart_tool.py verify --result /app/output/result.json --case /input/case.json`
   校验必填字段、`case_id` 一致性、状态枚举与 `status_reason`、`claims` 定位与证据等级、`output_contract` 字段（兼容顶层与 `result` 内嵌）以及 `organizer_supplied_scope` 必做图片/表 ID 引用覆盖。

**配套文件**：`scripts/make_demo_png.py`（仅运行期生成合成测试图）、`references/axis-and-units.md`、`references/result_contract.md`、`references/checklist.md`、`examples/`（均标注 `example_only`，`official_case.json` 为官方 `example-input.json` 只读副本）、`tests/run_selftest.py`、`GITHUB_URL.txt`。所有 Python 文件均设置 `sys.dont_write_bytecode = True`，包内无二进制文件与 `__pycache__`。

# 好效果

**实测验证（离线合成图与对抗测试，未运行平台隐藏正式案例）**：
- 执行命令：`python -B -X utf8 tests/run_selftest.py`
- 实测结果：**50/50 全部通过（`SUMMARY pass=50 fail=0`，exit 0）**，所有测试 PNG 均在 `tempfile.TemporaryDirectory()` 内动态生成，未向 Skill 包写入二进制测试产物。关键实测覆盖：
  - **图像检查与抗锯齿聚类**：560×400 合成曲线图 `inspect` 命中暗色轴线行 320/列 80 与红蓝系列色；带 RGB 抖动（`±2`）的曲线仍被 `color_clusters` 正确聚合（`count > 200`）；`crop --scale 2 --grid 50` 产出 402×402 可读网格 PNG。
  - **线性与对数标定修复**：`log10` 大跨度（`1..1e6`）准确拟合不再触发跨量纲误告警，`1e-6..1e-3` 非单调错位刻度准确告警，非正对数刻度返回 exit 2 错误；`project` 同时支持 `(px, py)` 与区间 `dy_value`。
  - **曲线/标记提取与测量**：非对称轴自动绘图区修复（x `[120,480]` 与 y `[300,60]` 不再互混）；红曲线提取 >300 点、最大误差 `< 2.0` 数据单位且同步写入完整 CSV；5 个蓝点定位误差 `x ≤ 0.15`、`y ≤ 0.6`；双水平同色带触发 `multi_cluster_columns` 告警且 `log10` 输出不对称上下误差界；显微 100 px = 50 μm 比例尺测得 40 px 圆盘 `20.0 μm`；双峰光谱（520 nm、615 nm）峰值与 FWHM 估算通过；误差棒半宽与 `SD` 语义保留通过。
  - **Harbor 入口、字面表与契约核验**：`case_intake.py` 在含 SHA-256 校验与 `material.json`（`T01-P001`）的完整案例上生成初始 `result.json` 并通过 `verify`；面对 SHA-256 不匹配、缺图与缺表 ID 的对抗输入，如实记录 ≥3 条不确定性而不造数；`examples/example_result.json` 相对 `examples/example_case.json`（`output_contract` 列表校验进 `result` 内嵌字段）通过 `verify`；`case_id` 不匹配与 `dict` 契约缺字段被拒绝；`examples/official_case.json` 通过契约校验并对未引用的 `C01-P003` 等给出覆盖告警；损坏 JSON、缺图与截断 PNG 均以 exit 2 结构化报错退出；包文件扩展名白名单、零 `__pycache__`/符号链接及 `GITHUB_URL.txt` 首行校验全过。

**已知边界与局限**：
- 本机仅拥有公开 `example-input.json`（即 `examples/official_case.json`）与 `output-contract.md`，缺少正式评测案例的真实图片与 `material.json`（如 `artifacts/C01-fig1.png` 与 `C01-P003` 等），因此尚未在正式案例上运行，也不声称任何平台对比得分。
- 颜色分割无法自动分离完全同色重叠曲线、复杂渐变或强背景图案，需配合 `crop --grid` 缩小 `plot_region` 或人工核对点位并在 `uncertainties` 声明。
- 脚本不执行 OCR、自动断轴分段或 3-D 倾斜轴矫正；刻度读数、图例映射与照片/示意图适用性判断仍由 Agent 读图完成并留痕。
