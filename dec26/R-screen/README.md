# 每个结论都带上最强反证

给定若干篇文献，同一个实验可能出现在多份报告里，同一份报告也可能在不同条件得出相反结果。这个 Skill 让研究者先固定问题和筛查标准，再把每个判断连回具体一行或一页。换掉质量门槛、拿掉一个关键实验时，可以看到哪些结论需要改写。

适合有限材料的系统综述、多源科学问答、筛查方案与约束下的研究提案。只有单篇翻译或文字润色需求时无需启用。技术细节在 [GUIDE.md](GUIDE.md)，Agent 入口为 [SKILL.md](SKILL.md)。

## 本地一分钟起步

使用 Python 3.10 及以上版本，示例只依赖标准库。下载整个目录，保持文件的相对位置，在本目录执行下列命令。Windows 可用 `py -3`，Linux 可用 `python3`。最后一个参数是新目录，重复运行时换名。

```sh
python -B -X utf8 demo.py demo-run
python -B -X utf8 checks.py checks-run
```

第一条实际索引并分析[合成工单](example/input/task.md)和[合成材料](example/input/case.json)，写出 `demo-run/result.json`，再从输入重放核验。打开 `demo-run/work/readout.md` 看方向，在 `demo-run/work/evidence.json` 查逐条证据。第二条比较显式转录与短地址，另测跨主题迁移、来源错配、重复、质量、缺件、计量单位、未运行的前瞻检索和输入变化。失败时看首个报错和对应记录。

### 示例输出节选，仅为合成演示

```text
10 records · 9 source IDs · 6 included · 3 direct units
room   opposed → counter_with_unresolved
cold   counter_only → no_direct_units
status partial
```

**能否认为 Zero 降低室温误差？** 暂不能。X 的两份报告来自同组设备，固定测试顺序下误差小了 1.1 ms。最强反证是 r4，Y 随机平衡顺序且参照校准完整，误差从对照的 2.0 升至 3.4 ms。Z 的区间包含两个方向。移除 X 后只剩反向和待定，移除 Y 则剩支持和待定。r2 是 5°C 条件，r6 是模型，r7 缺报告。仍需在 22°C 做平衡次序的配对验证。[示例工单答案](example/answer.json)把四台设备和 40 分钟分配到可检查的步骤中。

## 换成自己的材料

1. 把真实 `case.json`、`task.md` 与附件保存在同一输入目录，工作目录放在输入之外。读完整工单。用 `brief` 查看字段清单，确认每个来源都能读到。合成例的方案、答案和限制仅用于演示。
2. 按[方案](example/plan.json)保留要检验的命题、问题范围、同义词组、规则顺序、质量域、比较方向和真实判定人。在筛查之前 `freeze`。本地查询有命中定位和未命中列表。外部数据库须另行按授权运行并保留原始导出。
3. 依据原件和 `work/read.txt` 写[判读](example/notes.json)。只用记录键和短地址即可复用引文。先 `build` 检查冲突，按原工单填写有证据的结论，再投影成原字段并 `verify`。也可一次带上 `--answer` 和 `--out`。
4. 不使用中间表时，可用 `check` 单独检查自己写的 JSON。检查器只覆盖常用结构，仍要人工复核语义、原文、附件、条数和所有自然语言要求。

以下以示例文件演示独立命令，替换路径即可接自己的任务。

```sh
python -B review.py brief example/input
python -B review.py freeze example/input example/plan.json work
python -B review.py build work example/notes.json
python -B review.py build work example/notes.json --answer example/answer.json --out result.json
python -B review.py verify work result.json
```

## 适用边界与维护

版本 1.0。本目录所有脚本、规则和虚构数据均为团队作品，沿用同题的材料读取与字段核验模块。本地单进程，不联网，不调用大模型。`sources.py` 读取材料和定位，`screen.py` 处理判读，`compare.py` 做条件对照与投影，`contract.py` 检查结构，`review.py` 管理复跑和版本。`demo.py` 与 `checks.py` 仅供教学和回归测试。

文本与表格无需安装依赖。PDF 按顺序尝试已在 PATH 的 `pdftotext` 或可导入的 `pypdf`，详见接口说明。缺工具或文字层时保留失败状态，另用获准工具查看原页。这些外部程序未打包。每次更改规则或解析器后在全新目录运行自测，保留原输入、方案和软件版本。脱敏后才分享工作产物，工作目录包含原文和本机路径。

本文的运行结果均来自本地合成例。工具只验证可定位和可复算部分。不能自动判断原文是否充分支持结论、系统偏倚是否已排除、所有独立样本是否已识别，亦不代替领域质量量表、同行复核或正式荟萃分析。
