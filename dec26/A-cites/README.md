# 引用与事实核验

**两个来源都写了 8%，哪个支持原句？** 稿件说流量增加 8%，来源 A 写的是产量增加 8%，B 才报告流量。换成 B 以后，还要确认改稿没有把 8% 变成 48%。[SKILL.md](SKILL.md) 指导 Agent 做逐句判断，配套脚本让人直接在原文上复查。

## 一分钟演示

在作品根目录运行。文本演示仅需 Python 3.10+，无须安装包、联网或配置服务。

```sh
python -B -X utf8 audit.py examples/river.json --links 2,4,5
python -B -X utf8 audit.py examples/river.json --pair 2 6 7 --edit "[A]" "[B]"
python -B -X utf8 selftest.py
```

第一条命令把引文内候选与其他可能来源分开。第二条比较稿件第 2 行和两个证据行，屏幕上会看到以下**示例节选**。

```text
preview "Flow increased by 8% [B]."
wording [draft, source] [["flow","yield"]]
after edit {"different key":"a"}
wording [edit, source] []
after edit {}
```

第一组词项差异和改后提示针对 A，第二组针对 B。空提示只表示这些字面检查没有发现差异。打开[完整演练](examples/review.md)核读证据、原合约下的示意报告、改坏数字的反例、同号更正和撤稿。第三条命令在本地重算示例定位与输入顺序对照。

## 用自己的材料

将整个目录作为一个 Skill 加载，保留相对路径。也可让有文件读取能力的 Agent 读取 `SKILL.md`，交给它原始任务、稿件及有权使用的来源。可直接这样请求：

> 逐句审查所附材料，按本案字段交付。每个分句指出原话、出处和支持程度。对不充分的部分给出最小改句，再核对改句和原稿。仅限本次提供的来源。

按实际案例执行，无需生成统一中间表。Agent 或审查者负责科学判断。脚本可单独使用。下例假定当前目录有 `case.json`、`paper.pdf` 和 `sources.md`，文件名按实际情况替换。

```sh
python -B -X utf8 audit.py case.json paper.pdf sources.md -o map.json
python -B -X utf8 audit.py -i map.json --find "关键词" --near 1
python -B -X utf8 audit.py -i map.json --show 1-5 --width 0
python -B -X utf8 audit.py -i map.json --links 2 --pool F3
python -B -X utf8 recheck.py result.json case.json paper.pdf sources.md
```

- **定位**　`F1`、`F2` 按文件顺序。`F1#/draft/0/sentence L1@0:25` 表示第一个文件中对应 JSON Pointer 字符串的第 1 行，字符区间左闭右开、从零计数。行号从 1 起。纯文本按解码后的文件计，JSON 按字段值计，JSONL 另标记录行，PDF 按提取的物理页文本计。`p3` 是文件第 3 页，纸面页码另核。输出引号采用 JSON 转义。索引 ID 随文件次序、提取器或内容而变。
- **阅读**　默认展示前 20 行，每行最多 300 字符。`--width 0` 回读全文片段。`--find` 的多词须同时出现，可匹配原句、路径或简短元数据，`--near 1` 补前后文。`--show 2,5-9` 取指定行。表格回看列头、单位和脚注。
- **取证**　`--links` 是方括号线索检索。用 `--cited` 查看方括号或作者年份候选及行内字符位置，再用 `--links 1 --span 0:22` 只取该行的一个分句。候选会漏上标，也可能包含年份或序号。常见来源容器如 `sources`、`references`、`bibliography` 支持对象键和显式编号。`--pool F2,F3` 可改为指定文件全文。默认每个键最多 3 段，`--top` 可调。`other / unbound` 可能是错位旁证，也可能只是相似句。无编号、作者年份、上标及陌生字段请用原文搜索并核对文献表。
- **试改**　`--pair 2 6 7` 逐对显示原稿与证据。`--span 0:15` 选行内区间，`--edit "旧文" "新文"` 只预览一次唯一匹配，保留前后文，不改原材料。若重复，缩小区间或扩大旧文边界。`wording` 是局部字词差异，`questions` 和 `after edit` 是复核提示。术语改写、反向表达、跨语言、量纲换算、统计显著性及因果关系仍需核读。
- **复用**　索引为本地工作文件，含源文字、文件摘要、提取方法及原始坐标。避免重复摘录，可在同目录 Python 中用 `from anchors import build, excerpt`，再调用 `excerpt(build(["examples/river.json"]), 2)` 直接得到位置和原话。已有索引也可用 `json.load` 读取后传给 `excerpt`。原件有变就新建索引，`-o` 拒绝覆盖。不要对外分享带私有材料的索引。

## 交付与异常

按原字段记录稿句、证据、判定与影响、严重度、建议、状态及不确定性。通过项也应可回查。材料不齐可先交部分结果，列出缺口、已查范围和下一个可核动作。复查时从对应文件和段落继续，无需重做已确认项。

`recheck.py` 重新读取原件。核对 `case_id`、字段名列表、简单类型映射及部分 JSON Schema 规则（required、required_fields、properties、items、基本 type、enum）。同一对象内的 `quote/location`、`source_quote/source_location`、`original_quote/original_location`、`excerpt/locator`、`原文/位置` 或 `证据摘录/证据位置` 若使用上述单行定位格式，会逐字回读。有 `quote` 和 `replacement` 时提示改句相对原稿的变化。有 `source_quote` 时还会对照该证据的数字和限定。不强求这些字段。跨行引用、其他格式、未识别规则、语义与证据强度须另查。输出含实际回读数，零条不能当作证据通过。

| 现象 | 处理 |
|---|---|
| `audit.py` 返回 1 | 有可读部分也有提示。逐条看 WARN 或 ERROR，补读缺页、乱码或失败文件 |
| `audit.py` 返回 2 | 无可读行、命令不合要求或写入失败。核路径、编码、格式和输出文件名 |
| `recheck.py` 返回 1 或 2 | 1 表示已发现结构或坐标不符，2 表示读取或解析失败。先查原件，修正后重跑 |
| 返回 0 仍有 REVIEW | 检查改动、未识别的合约和语义，不能按退出码推定支持 |
| PDF 无法解析或缺页 | 回看页面，按权限用现有渲染或 OCR 工具，记录页码与不确定性。脚本不自带 OCR |

## 版本与维护

版本 1.0。原创 Python 源码和合成示例。`audit.py` 是入口，`anchors.py` 读取和定位，`signals.py` 提取中英文表层线索，`recheck.py` 复核，`selftest.py` 与 `examples/` 只用于本地演练。支持 UTF-8 JSON、JSONL、TXT、Markdown 及逐行文本，CSV/TSV 只按文本阅读。PDF 按环境尝试 Poppler 的 `pdftotext`、PyMuPDF 或 pypdf，任选已有可用者。不附第三方库或二进制，不自动安装。实测 Python 3.12.2、PyMuPDF 1.27.2 和 pypdf 6.14.2（进程内停用 PyMuPDF 后测试备选读取），未实测 pdftotext。无内置数据库查询，不能自行证明最新出版状态。

如需适配新来源，可扩充 `anchors.py` 的容器名与字段名或 `signals.py` 的方向和限定词，再用脱敏短例与 `selftest.py` 回归，特别复核未被报错的正确句。请勿把真实稿件、缓存和运行记录加入公开目录。
