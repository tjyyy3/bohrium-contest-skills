# Nanopub Grounding　把论文里的一个数连回原文

适合做文献综述、结论核验和结构化知识提取。读者可以从答案找到一条断言，再查到支持这条断言的原句、限定、表格单元格和具体版本。Agent 或研究者读原文并起草，离线脚本核对位置、检查常见矛盾并构建机器可读的结果。

## 一分钟试用

在包根目录运行。用 Python 3.10 及以上，文本流程只用标准库，无需安装、账号或联网。Windows 可将 `python` 换成 `py -3`，Linux 可用 `python3`。下例的工作和结果目录都在包外。

```sh
python -B -X utf8 scripts/nano.py build examples/quick examples/one.json ../nano-quick
python -B -X utf8 scripts/nano.py check examples/quick examples/one.json ../nano-quick
```

打开 `../nano-quick/result.json`。下方仅为合成示例的输出节选，保留负号和末尾的零。

```json
{
  "case_id": "example-one",
  "status": "success",
  "reading": {"kind":"读数","value":"−1.20","unit":"mV"}
}
```

沿 `nanopublications[0].provenance.evidence[0]` 查看 `case.json` 的 `/document/body`。单元 `S1.5` 的 `[0,23)` 正好是“在湿态下，薄膜甲的电压漂移为−1.20 mV。”。在包外复制一份 [草稿](examples/one.json)，去掉 `quantities` 中的负号再运行 `build`。查看 `evidence.json` 中的 `review` 和 `uncertainty`。读数失去依据时，下游引用也无法完成，须先修正草稿。

## 处理自己的材料

1. 保持 Skill 目录结构，入口为 [SKILL.md](SKILL.md)。本地新建独立的 `../input`，放入 `case.json`、`task.md` 和允许使用的论文材料。`case.json` 至少有 `case_id`，可含问题、正文或 `output_contract`。参考 [最小输入](examples/quick/case.json)。`task.md` 写清所求、证据边界、输出字段和所需附件。平台装载路径和命令在入口中。
2. 运行下列索引命令。读完整任务和指定原件，核对 `../work/read.txt` 的来源与定位，另存 `../work/start.json` 为 `../work/draft.json`。`find` 是可选的逐字查找，返回最多 12 个位置，可用 `--limit` 指定上限。

```sh
python -B -X utf8 scripts/nano.py index ../input ../work
python -B -X utf8 scripts/nano.py find ../work "原文短语"
```

3. 按 [字段字典](references/profile.md) 填草稿，每个结论独立判断，每个数量与单位分别回查。选择 [18 个关系](references/relations.json) 中最贴切的一项。读不出就记录缺口和复查位置。`fields` 仅用于满足实际输出约定。
4. 构建后读诊断并按原文修订，最后在相同材料和解析环境下重放。`check` 会重新索引、核对指针和片段、重建并比较两个 JSON 文件。它可以发现成品被单独修改、引用失效或快照变化。含义、完整性和推导仍需逐条复核。

```sh
python -B -X utf8 scripts/nano.py build ../input ../work/draft.json ../result
python -B -X utf8 scripts/nano.py check ../input ../work/draft.json ../result
```

默认枚举材料目录的文件和常见内嵌正文字段。若有无关附件、重复选择或复杂嵌套，给 `index` 重复传 `--pick`，列出所有要读的相对文件或 `文件.json#/指针`。`case.json`、`task.md` 不会被整份自动当作证据。多篇合在一份 JSON 时逐篇选根对象，避免元数据混用。改选择或原件后重新索引、核对单元编号和快照。勿把结果写进输入目录。

## 20 条断言和 9 个练习问题

本包的两套输入、草稿、题集均为原创合成材料。练习用同名文献的两个版本和一张表，含并列句、被动句、转述、假说、显著性、图注、条件差异和冲突。可以先只看 [任务](examples/input/task.md) 与 [问题](examples/input/case.json)，自己拆解，再用 [示例草稿](examples/draft.json) 检查证据和边界。

```sh
python -B -X utf8 scripts/nano.py index examples/input ../nano-work --pick study.json --pick revision.md --pick table.csv
python -B -X utf8 scripts/nano.py build examples/input examples/draft.json ../nano-lab
python -B -X utf8 scripts/nano.py check examples/input examples/draft.json ../nano-lab
python -B -X utf8 tests/selftest.py ../nano-check
```

看 `../nano-lab/evidence.json`。同为 25 °C 的 c01 与 c16 方向相反，50 °C 的 c03 单列。Q8 缺少图中纵坐标，Q9 没有 DOI，因此整体为 `partial`。表格题 Q7 的逐格回查见字段字典。`selftest.py` 每次在给定的包外目录创建新的子目录，保留 `summary.json` 和该次合成检查所用文件。检查包含一次故意改动生成副本并确认能检出，随后恢复副本并再次核对。对照方法与实测见 [SUBMISSION.md](SUBMISSION.md)。

## 环境、失败处理与维护

- 版本 1.0.0。`scripts/nano.py` 是入口，`materials.py` 负责索引，`ground.py` 做局部核验，`assemble.py` 处理来源和冲突，`contracts.py` 做字段投影。均为随包源码，资源按脚本相对路径加载。对照与词表可独立阅读复用。运行 `python -B scripts/nano.py --version` 确认版本。
- UTF-8 文本支持 TXT、Markdown、JSON、CSV 和 TSV。PDF 优先调用已安装的 PyMuPDF 的 `fitz` 接口，缺少时尝试系统中已有的 Poppler `pdftotext -layout`。按实际环境和许可选择阅读工具。未随包分发这些工具，本地只实测了 PyMuPDF 分支。没有 PDF 阅读器时可按授权提供带页码的文本层，保留原件并核对来源。
- 空白或纯图页会记入 `no_text`。人工查看原页或在获准环境内 OCR 后逐字核对，记录物理页、图号、面板、轴、单位及转录方式。未经核实的机器转写不能当作原文。缺图或刻度不清时仅报告能确认的内容。锁定材料须取得可读版本。脚本不执行自动 OCR、联网检索、注册或发布。
- 返回码 0 表示执行与已实现的结构检查完成，仍须检查 `status` 和所有未决项。返回码 2 表示输入、投影或重放失败。读终端的 `errors` 或 `detail`，修复字段、材料或定位后重建。输入解析中断时旧文件不可当作新结果。缺少脚本运行环境时仍可按字段字典手工记录，并写明哪些检查未执行。
- 规则覆盖常见中英文线索。复杂否定、跨栏文本、同义词、符号、表格合并格和跨研究可比性容易误判。先读原文，再缩小片段或解释映射。新增关系时同步维护词表的方向、线索和相反关系，补充正反例，修改版本后重跑自测。反馈可通过作品仓库提交脱敏的最小复现材料、版本和具体复核位置。
