# 好任务

- **适用对象与场景**：面向需要为特定科学或工程领域构建并持续维护可核验中英双语术语库的整理者、编辑与科研人员。典型任务覆盖官方三类公开场景：C01 旧术语表核查（`mode=audit`）、C02 从原始文献或来源卡片从零建库（`mode=build`）、C03 基于变更请求做合并/修订/转待补证/晋升/复核不改（`mode=maintain`）。包内自带“多孔材料的气体吸附与孔结构表征”离线种子库及示例任务，整体工作流可直接复用到任意声明领域。
- **典型输入与期望产出**：输入位于 `/input/`（支持 Harbor `/input/case.json`、`/input/task.md` 或官方 `cases/C0X/input.json` 及配套来源卡片、旧库与变更请求）；期望产出七个 UTF-8 无 BOM 文件（`terms.json`、`pending.json`、`sources.json`、`evidence.json`、`changes.json`、`run-log.json`、`summary.md`）以及符合动态 `output_contract` 的 `/app/output/result.json`。
- **明确不处理的情况**：绝不凭常识补写定义或编造逐字引文/页码/DOI；不为了满足 `target_term_count` 凑数；不强行合并不同子方向或不同义项的同形异义词；未联网且缺少全文时，仅依据本地材料处理并如实写入 `pending.json` 与 `limitations`。
- **任务价值**：科研双语术语建设常见“译名无出处、改写无留痕、同义词重复、跨文献定义冲突被掩盖、状态误降级”等问题。将“盘点建骨 → 逐字精读 → 双向核验与冲突检测 → 动态契约交付”固化为离线标准库工具链，可保障每一条术语均具备可追溯的文献证据与变更历史。

# 好作品

- **入口与 Harbor 两步核心工作流**：`SKILL.md` 采用绝对挂载路径 `/skills/weekly-skill/scripts/harbor_runner.py`，与运行目录（如 `/app/work`）无关：
  1. **命令 1（`intake`）**：`python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py intake --input-dir /input --work /app/work --out /app/output`。自动发现 `case.json`/`input.json`/`task.md`，校验全部输入文件 SHA-256 与存在性，解析 `target_term_count` 与动态 `output_contract`，生成 `/app/work/intake_manifest.json`、`/app/work/plan.json` 与 `/app/work/worksheet_skeleton.json`，并在缺失时写入初始 `partial`（或 `insufficient_evidence`/`input_error`）脚手架。
  2. **精读与填表**：Agent 通读每份本地可读来源，将逐字短引文、定位、`support_type`、术语五字段（或 `operations`）及异义词 `sense`/`disambiguation` 写入 `/app/work/worksheet.json`。
  3. **命令 2（`finalize`）**：`python3 -B -X utf8 /skills/weekly-skill/scripts/harbor_runner.py finalize --input-dir /input --worksheet /app/work/worksheet.json --out /app/output`（手工改写后可单独运行 `verify`）。自动分发至 `assemble` 或 `maintain`，执行双语对齐检查、同义归并与同形异义消歧、本地来源文件逐字引文核验、交叉文献一致性冲突检测、双向索引回填、七件套输出（并镜像至相对 `output_directory`）、动态 `output_contract`（支持 JSON Schema `properties`/`required` 及嵌套键）填充与有限浮点（零 `NaN`/`Inf`）校验，并给出诚实状态校准。
- **核心模块与精简包结构（共 16 个纯文本 UTF-8 文件）**：
  - `scripts/terminology_tool.py`：纯 Python 标准库核心引擎（`plan`、`assemble`、`maintain`、`audit`、`export-csv`）。
  - `scripts/harbor_runner.py`：Harbor 运行时适配器、动态契约构造与验证器、状态校准器。
  - `references/contract-and-rules.md`：统一后的七文件官方契约、Harbor `result.json` 规范与核验规则。
  - `examples/demo_worksheet.json`、`examples/public_task_input.json`：合成演示工作表与公开种子任务入口。
  - `library/`：离线种子库七件套（6 个待补证候选，`audit` 通过，零编造引文）。
  - `tests/run_selftest.py`、`GITHUB_URL.txt`：离线单元测试与对抗回归套件、公开仓库地址。

# 好效果

- **全面离线自测与对抗验证**：在包根目录运行 `python -B -X utf8 tests/run_selftest.py`，涵盖核心组装与维护、双语错位/未对齐拦截、别名与单复数重复识别、同形异义词（`Hysteresis` 吸附 vs 磁学）分条保留、本地来源卡片逐字引文核验（含拦截未在原文出现的伪造引文 `E-FAKE` 与篡改审计失败）、交叉文献边界与译名冲突检测、Harbor 无关 CWD 两步端到端运行（含 `build` 与 `maintain`）、嵌套 JSON Schema `output_contract` 校验、`NaN` 拒绝、空输入/损坏 JSON 状态分支、合理 `pending` 与数量未达上限时不误降级为 `partial`（正确校准为 `answered`），以及扩展名白名单、零 `__pycache__`/BOM/密钥/符号链接检查。
- **官方公开入口与种子库验证**：
  - `terminology_tool.py audit --dir library` 返回 `valid=true`（`0` collected、`6` pending，均附 `missing_evidence` 原因，未编造任何引文）。
  - `harbor_runner.py intake` 可直接读取官方下载包 `_try_4ca18f1d/resources/cases/C01..C03/input.json`，正确识别 `case_id`、`mode`（`audit`/`build`/`maintain`）、`target_term_count`（`6`/`6`/`7`）及缺失的本地材料清单。
- **已知边界与限制**：本机官方下载包仅含 `C01..C03/input.json` 与公共规范文档，未随包提供真实来源卡片、旧表及变更请求原件，因此真实材料上的学科定义核验尚未在本地运行；逐字核验仅针对本地可读文本来源文件生效，外部文献或离线仅元数据条目以诚实记录范围为准。
