# 氮气吸附图表用语

无机多孔材料 · 中英术语编辑与证据核对

要给吸附曲线配双语图题，可先查[维护版索引](C03/summary.md)。要判断一个表头能否沿用，可从[词条](C03/terms.json)的 `evidence_ids` 查到[证据](C03/evidence.json)和[文献入口](C03/sources.json)。[待核清单](C03/pending.json)保留尚不能直接采用的写法。

## 两种查阅方式

在本包根目录使用 Python 3.10 及以上版本，运行仅需标准库。命令中的 `../` 表示另一个可写位置，按环境替换。示例只向新位置写文件。

```sh
python -B -X utf8 scripts/termwork.py find C03 "孔体积"
python -B -X utf8 scripts/termwork.py find C03 "PV"
python -B -X utf8 scripts/desk.py C03 ../adsorption-reading.html
```

第一条命令返回有条件的同义写法及关联原文。第二条返回有待原作者确认的散页，不能直接引用为正式译名。第三条生成单文件阅读页，打开后可按词形、编号与状态筛选。查看“审读依据”，点摘录号跳到原文，再点条目编号返回。引文集中显示，来源地址只作文本呈现。页面无需服务器。

查询对上下标、大小写、空格及连接号作宽松匹配。命中不等于等义。例如只写一种方向的标题，不能自动补上另一条支路。不同方向共用的图题、省写及其条件见 `NG-006`。

## 先查哪一个版本

| 任务 | 交稿版本 | 收录 / 待核 | 摘录池 / 关联所用摘录 / 关联数 | 实测步数与用时 |
| --- | --- | ---: | ---: | ---: |
| [C02 全新整理](C02/summary.md) | 1.0.0 | 6 / 2 | 37 / 35 / 41 | 8 步，296.386 秒 |
| [C01 逐项审读](C01/summary.md) | 1.0.1-audit | 6 / 2 | 37 / 30 / 36 | 7 步，156.576 秒 |
| [C03 清样维护](C03/summary.md) | 1.1.0 | 7 / 2 | 53 / 46 / 53 | 10 步，206.015 秒 |

一段原文可能解释两个不同的量。同一段两次引用会得到两条关联。证据行数、原文段数和独立文献数分别统计。C03 的 11 个入口属于 10 部作品，含 9 篇论文与 1 部计量指南。

- [C01 的差异](C01/changes.json)逐一评阅 8 个旧 ID，修订 4 项。五条用途受限的材料只保留在来源及审读说明中，避免把反例混作肯定性支持。
- [C03 的差异](C03/changes.json)保存 6 项请求的回执。U17 的单位和英文发生冲突，保留原值并给出有条件的改写。U18 归入已有双支图题。新收录的 `NG-007` 经不同论文的相同图形语境交叉比对，没有获得作者同一句的双语对译。
- C01 与 C03 各自取 C02 同一份原始正式表、待核表、来源和证据。两支都保留该版 8 个 ID。C03 没有导入 C01 校订稿。各案是同一执行者在不同输入范围内的工作，不能视为盲评。

## 原创任务与冻结

[公开输入说明](public-task/README.md)记录的是自拟编辑情境。公开案例沿用专业术语任务的三个业务环节，限定为氧化物和沸石等无机多孔固体的低温氮气表征。平台六件参考材料中另行引用的旧表、来源卡与变更文件未随该六件提供，本作品没有补写或冒用平台案例。

[冻结提交 c5f9877](https://github.com/tjyyy3/bohrium-contest-skills/tree/c5f9877ae775af8f83de8e5fe05690d1ad277a41/dec26/public-tasks/porous-adsorption-v1) 的 12 件材料与本包 `public-task/` 按路径、SHA-256 对齐。依据主控的公开核验凭据，发布时间为北京时间 2026-12-27 18:04:10。后续离线执行没有向外请求文献。发布版请保留 UTF-8 和 LF 原字节。

内置 [SHA256SUMS.txt](public-task/SHA256SUMS.txt) 覆盖其余 11 件。该清单的 SHA-256 为 `9488ff4a71ddcfffd2d01be3a5641af222abf40c6dbaea320657951c9600c184`。

**准备和执行的界线**　[基础卡](public-task/materials/sources.json)和[增量卡](public-task/cases/C03/supplement.json)包含准备者的时间与阅读范围。输出来源表把原有说明保存在 `preparation_reading_scope`，把实际离线范围写入 `reading_scope`。只有 `quote` 为摘录，`context_note`、`concept_note` 和词义均为整理说明。文献权利与引用边界见[来源说明](public-task/LICENSES.md)。运行包只重复交付契约所需的原文和原始快照。

## 按目的复跑

### 从材料独立整理

让 Agent 加载根目录 [SKILL.md](SKILL.md)，仅提供当案指定的输入和工具。先以 `init` 复制工作单，再用 `start`、`view`、`check`、`finish`。判断文件由本次执行者依据原文形成。不要让新建表执行者读取已完成的判断和结果。工作副本中的交稿位置为 `cases/<案号>/outputs/<案号>/`，与相应 `input.json` 的相对路径一致。本包把各案该目录原封归档在根目录的 `C02/`、`C01/`、`C03/`，保持冻结目录内只有输入材料。

每案上限 40 步、20 分钟。一次案内命令计一步，计时覆盖命令间的阅读和判断，始于首次进入案内命令，止于交稿内容生成。准备副本、末尾落盘与独立验收另计。终端如有外层超时机制，应同步遵守。机器计时仅反映此次执行。

### 重放本次判断

下面的命令读取已产生的判断文件，复现原文绑定、分表、版本变更和摘要。它们不能检验另一位整理者会独立选出哪些词。工作副本名应未被占用。

```sh
python -B -X utf8 scripts/termwork.py init ../replay
python -B -X utf8 scripts/termwork.py replay ../replay/cases/C02/input.json decisions/C02.json
python -B -X utf8 scripts/termwork.py replay ../replay/cases/C01/input.json decisions/C01.json
python -B -X utf8 scripts/termwork.py replay ../replay/cases/C03/input.json decisions/C03.json
python -B -X utf8 scripts/termwork.py verify ../replay/cases/C03/input.json --folder C03 --plan decisions/C03.json
```

每案判断保存在 `decisions/`，包含词形、解释、出处编号和逐项决定。它们在冻结之后、首次执行期间产生。`basis` 绑定输入的相对路径和字节摘要。重放保留新运行自己的时间、步骤及执行方式。

### 验收和还原

```sh
python -B -X utf8 scripts/accept.py ../review-check
python -B -X utf8 scripts/termwork.py restore C03 ../first-C03
```

第一条命令在全新目录运行三案重放、快照恢复、独立文本和版本检查、查词与阅读页检查以及故障测试，生成新的 `verification.json`。接受条件为每案六件非时变内容逐字节一致，快照恢复含原运行记录在内的全部七件。随包的[验收结果](verification.json)是一次实测。恢复命令只接受未存在的目录，不覆盖旧结果。

故障测试在内存中改变单个字段或使用隔离副本。它们覆盖引文或归属变化、单语配对、过期判断、未答问题、同 DOI 拆分计数和路径等错误。单独测试缺失原稿时能否停下，并检查预算阈值。测试没有故意耗尽 20 分钟。

## 换一批文献

1. 在新目录另建任务，保持 `cases/<案号>/input.json`、公共约定和来源索引结构。使用可核验的本地短引、准确定位、作品及入口标识、作者和版权信息。只有在允许的准备阶段引入新材料。
2. 每一入口有唯一 `source_id`，同篇论文的不同展示共用 `work_id`。每个 `excerpt_id` 在本次任务内唯一。语种按实际原字标记。不要给候选做预译。
3. 更新问题、版本、运行限制和相对路径。生成只列材料的 ASCII 清单，每行是文件原字节的 SHA-256、两个空格和 POSIX 相对文件名。使用 `init 新副本 --source 新任务目录`。没有清单时可在已准备的可写副本直接用 `start`。
4. 新任务重新形成判断文件。`accept.py` 专用于本次冻结版，通用任务使用 `verify`。维护入口直接支持本工具产生的旧表；外部旧库需要先补齐稳定编号、证据方向、词形锚点和版本，保留原表及转换记录。

候选提示不是自动翻译。程序可以检查引用是否真实存在、对应组是否跨语种和旧 ID 是否有去向，无法仅凭字面判断语义正确、实验有效或不同研究的量可直接比较。
