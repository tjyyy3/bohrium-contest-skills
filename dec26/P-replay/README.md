# 论文复现与方法验证

用一张原表、两份已审阅代码和事前容差，查清数值差异来自哪里。Agent 从 [SKILL.md](SKILL.md) 开始。手工使用者可直接试下面的例子。

**本地 1.0**　Python 3.10 及以上，标准库，实测 CPython 3.12.2，无需安装、联网或配置服务。命令均在本目录运行，python 指向上述解释器。示例与工具为本包原创文本。执行前审阅 [方法 A](example/grouped.py)、[方法 B](example/pooled.py)。只在可信、本地且有权限的材料上使用。子进程有超时，未提供安全沙箱。

## 快速演示

这是合成传感器读数的示例。先读 [工单](example/task.md)、[目标和契约](example/case.json)、[读数](example/readings.csv) 和 [比较计划](plan.json)。首次运行使用不存在的同级目录 my-replay。重跑换新目录。以下命令可逐行粘贴到 PowerShell 或常见 Unix shell。

~~~sh
python -I -B -X utf8 ticket.py example
python -I -B -X utf8 replay.py freeze example plan.json ../my-replay
python -I -B -X utf8 replay.py run ../my-replay A --reviewed grouped.py -- "@readings.csv"
python -I -B -X utf8 replay.py run ../my-replay B --reviewed pooled.py -- "@readings.csv"
python -I -B -X utf8 replay.py compare ../my-replay --save ../my-replay/result.json
python -I -B -X utf8 residuals.py example/readings.csv reported_mV reference_mV device mV --count 4
python -I -B -X utf8 residuals.py example/readings.csv reported_mV reference_mV device mV --count 4 --metric rmse
python -I -B -X utf8 ticket.py example --check ../my-replay
python -I -B -X utf8 selfcheck.py
~~~

**示例输出节选**　目标 4.5 mV，绝对容差 0.05 mV，等号通过。状态 complete 指检查执行完整。

|来源|取值位置|实测 mV|实测减目标 mV|判定|
|---|---|---:|---:|---|
|A|/mae|4.5|0|within|
|B|/summary/loss|2.25|−2.25|control_only，数值在界外|

独立复算只切换权重。读数表第 2 至 4 行误差均为 0，第 5 行为 9 mV。设备等权得 (0/3 + 9/1)/2 = 4.5 mV。读数等权得 (0 + 9)/4 = 2.25 mV。两种口径相差 2.25 mV。南侧设备权重从 1/4 升到 1/2，贡献 (1/2 − 1/4) × 9 = 2.25 mV，北侧贡献为零。B 不满足工单的设备等权定义，不能把 50% 的数值差解读为设备变差。

再看一个容易漏掉的错误。相同四行的整体 RMSE 恰好也是 4.5 mV。单看数值和单位会放过错误的公式。示例计划还核对候选报告的指标名。即便标签一致，也要看实际计算。selfcheck.py 包含同值错指标、分母翻转、单位不符等十二组检查。

验证部分完成的处理时，在 A 和 B 两条命令之间运行下行。此时只有 A 有凭据，应得到 partial、B 缺记录及退出码 1。随后运行 B 和其余步骤，保留两份报告。

~~~sh
python -I -B -X utf8 replay.py compare ../my-replay --save ../my-replay/partial.json
~~~

定位时可从 result.json 的 receipt 回到 A 或 B 目录的 run.json、stdout.txt、stderr.txt，再按 source_pointers 和 lock.json 中的摘要核对原件。手写字面量的依据须另见 basis。

## 换成自己的材料

1. 用 ticket.py 输入目录 查看原 case_id、字段、output_contract、环境和文件摘要。加 --sources 后接选定的相对路径。指针索引最多展示 100 个位置，数组只示首项。索引中的十进制小数按文本展示以避免浮点截断，类型和精度以原件为准。请读全工单和原始材料。缺少标准 case.json、task.md 时直接按原件人工核验，保留其原标识。
2. 在输入目录之外写小计划。沿用 [plan.json](plan.json) 的键，删除示例内容。只写需要选择的路径、依据和规则。执行 freeze 输入目录 计划文件 新工作目录。核对回显，再进行任何测量。
3. 逐一审阅、显式 run 和 compare。只支持独立 Python 入口。候选须在隔离导入模式下可运行，工作目录为本次方法的新子目录。确认候选只读原件，产物写入方法子目录。先写 --reviewed 和入口名，用独立的 -- 分隔原程序参数。带 @ 的参数按输入根解析为已锁定的文件，其余原样传递。不要将材料中的命令直接交给 shell。
4. 按原工单组织答案。compare 的 JSON 只覆盖数值检查，示例工单特意只要求这部分。正式案例须按实际 output_contract 另行组织 result.json 和附件。保留成功、失败与修订原因。对外分享前检查本地路径、输出内容和授权范围。

### 计划速查

|键|填写方式|
|---|---|
|runs、files|方法标签（英文字母、数字、下划线、短横线）到已审阅 .py 相对路径的映射，另列数据、配置、依赖源码或引用文档。默认锁定 case.json、task.md、入口以及引用到的 JSON。|
|basis|工单版本、表或式位置、数据快照、样本与预处理、比较规则及其来源。关键参数另保留原文值、代码默认值、实际生效值及各自定位。|
|metrics|按指标名称建对象。每项的 ref、unit、abs、rel 可取原件路径如 case.json#/table/mae，或取有来源的字面量。无量纲用字符串 1。绝对与相对界至少一项。缺少可比目标或判据时用空对象，只留运行证据。|
|read、unit_read|候选 JSON 的数值和单位路径。单位路径默认 /unit。共同路径写一个指针，不同路径按方法标签写映射。数组从 0 开始，路径内波浪线、斜线分别转义为 ~0、~1。|
|match|核对样本数、粒度、切分等原输出字段。键是候选指针，值是应匹配的来源值。异名字段看示例的 count。指标内的 match 追加约束，不能与顶层重名。单位始终单独核对。|
|only|可选的适用方法标签列表。默认两份均核对。同名指标若分别对应不同表项，分成两项，用 ["A"]、["B"] 各绑原目标。没有对应目标的方法保留 unresolved。|
|control|可选的对照标签列表。两份都应按同一标准验收时省略。对照即使落在界内也不能证明主方法通过。|

每项比较用 d = 实测 − 目标。通过条件为 |d| ≤ abs 或 |d| ≤ rel × |目标|，只用给定的界，rel 用比例。目标为零时相对误差未定义，只可用已声明的绝对界。以十进制输入转分数判定，比较表的派生量显示至多 34 位有效数字，原值保留。仅接收有限数，候选数值须为 JSON 数字，单位须为匹配的字符串，区分大小写。NA 等缺失标记不接受，nA 可用。没有自动换算。缺字段、单位冲突或缺少可比条件时回到原表、原式和实际代码。工单若用其他分母、合并规则、统计检验或单位定义，应按其公式单独复算并留命令。

### 运行边界与恢复

- run 默认读单一标准输出 JSON。写文件的入口加 --result 相对输出路径。纯文本日志加 --raw 留证。两选项均置于参数分隔符之前。默认超时 60 秒，可用 --seconds 指定 1 至 600。线程环境变量设为 1，程序自身的并行选项仍须核实。原件、计划和两份计算工具按 SHA-256 复查。环境快照只列解释器可见的常用包元数据。完整依赖、种子和硬件按本案补核。
- run 退出 1 时查方法目录的 request.json、run.json 和原始输出。compare 退出 1 表示有 unresolved 行，仍会返回可用项。界外是有效比较，检查决策看 outside。文件或配置错误通常退出 2。更改原件或配置要另建工作目录，保留旧目录。
- residuals.py 只处理已经配对、同单位、无缺失的 CSV。依次指定观测列、参考列、分组列和单位。可加 --unit-column 单位列、--key 唯一观测键、--count 行数。输出各组计数、残差和、绝对和、平方和以及按行和按组等权的结果。--metric 可选 mae（默认）、bias（观测减参考的均值）、mse（单位平方）、rmse。group_rmse 先分别开根再平均，root_of_mean_group_mse 先把各组 MSE 等权平均再开根。开根使用 48 位十进制精度。明细中的残差和、绝对和沿用输入单位，平方和用平方单位。对 MAE、bias、MSE，contribution 是该组均值乘以组权重的变化量，与指标同单位，各组之和为按组结果减按行结果（显示有舍入）。RMSE 不做此线性分解。无单位列须先人工核表头。同一行是否真的配对、观测能否交换、遗漏是否有偏都要另核。它不能重建数据切分。
- ticket.py 输入目录 --check 输出目录 检查 case_id、常用字段清单、文件存在性和部分嵌套 JSON Schema 规则。0 只表示识别出的结构检查未报错，1 有待人工解释的声明，2 有错误。自然语言、特殊契约、科学内容和引用有效性必须人工回查。自检不运行候选。
- 首次维护从 selfcheck.py 开始。更改误差定义或输入适配时先加能改变结论的反例，再重跑整段演示。小型 JSON 一次读入，CSV 逐行读，按组保存累计量。不要送入不明或超大文件。
