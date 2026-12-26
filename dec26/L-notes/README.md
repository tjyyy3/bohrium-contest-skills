# 把批注带回原处

从“复现实验前查冷藏条件”回到一段可引用的原文。保留批注当时的位置，另查新版是否还能支持同一句话。适合个人阅读库、课题组交接和带检索问题的资料修复工单。

## 一条命令走完示例

在本目录打开终端，用 Python 3.10+ 运行。无需联网、模型、数据库服务或安装包。目标用一个尚不存在的目录。以下全是原创合成示例。

~~~sh
python -B -X utf8 examples/demo.py water-demo
~~~

示例在 water-demo/input 内生成虚构的过滤实验摘录、两个内部版本、一个副本、同名异文、网页与散记。脚本使用本目录的实际命令建索引、查原文、恢复和重放，在 water-demo 下留下可查看的 index.json、result.json 和 shelf/pilot.txt。再次运行请换新目录。

| 从 marks.tsv 出发 | 回到哪里 | 如何使用 |
|---|---|---|
| N1，黄色高亮，读者写“复现实验前查冷藏条件” | P-A 第 2 页第 3 行，原文 “Filter F7 retained 82% at 4 °C.” | P-B 第 3 页有唯一同文候选。保留 4 °C 条件，复核语境后再引 |
| N2，只指附录 | 原版两处同文，指定第 2 页后只剩第 2 行 | 新版两处都列出，不沿用旧页码 |
| N3，体积 | 旧版第 1 页第 3 行写 5 mL | 新版原句未命中，近似行写 6 mL，停下复核 |
| N4、N5、N6 | 同名不同文件、所写页码不符、只有评论 | 分别查路径与哈希、对照页标、保留疑问 |

这张表是示意。打开 input/admin.md 可核对 P-A、P-B、黄色和恢复操作的依据。蓝色没有定义。查看原始条目与正文可继续运行下列命令。

~~~sh
python -B -X utf8 notes.py find water-demo/index.json 冷藏 --source P-A --tag F7
python -B -X utf8 notes.py cite water-demo/input water-demo/index.json marks.tsv::1
python -B -X utf8 notes.py open water-demo/input water-demo/index.json --source P-A --page 2
python -B -X utf8 notes.py find water-demo/index.json --compare-to P-B
python -B -X utf8 notes.py open water-demo/input water-demo/index.json "Buffer volume was 5 mL." --source P-B
python -B -X utf8 notes.py check water-demo/input water-demo/result.json
python -B -X utf8 notes.py replay water-demo/input water-demo/index.json
~~~

## 换成自己的资料

先读实际工单。把获准处理的只读目录作为资料根，保留原相对路径。目录可以只有文件，也可以带 case.json、task.md 和管理说明。把索引放在资料根之外，文件名必须可新建。不要把待排除的资料交给未限定的扫描。

~~~sh
python -B -X utf8 notes.py build my-library my-index.json
python -B -X utf8 notes.py find my-index.json --files
python -B -X utf8 notes.py find my-index.json --limit 5
~~~

有权限边界、特殊字段或内部版本时，首次运行用下一条命令替代上面的 build。rules.json 由操作者从本次授权和说明中摘取，全部键可选。无需逐行搬运材料。

~~~sh
python -B -X utf8 notes.py build my-library scoped-index.json --rules rules.json
~~~

例如一份已有的 JSON 导出中，每条记录形如 {"号":"r7","书":"A","位置":{"页":"3"},"选中":"原文短句","疑问":"能复用吗"}。可只写以下例外。完整演示的 TSV 版本见 [examples/rules.json](examples/rules.json)。

~~~json
{
  "only": ["papers", "export.json", "memo.md"],
  "skip": {"papers/restricted": "未获授权"},
  "fields": {
    "export.json": {"id": "号", "source": "书", "page": "位置/页", "quote": "选中", "comment": "疑问"}
  },
  "aliases": {"A": "papers/old.txt", "B": "papers/new.txt"},
  "versions": [["A", "B", "memo.md 第 2 行，内部阅读版"]],
  "legend": {"export.json": {"yellow": "需复核"}},
  "basis": "memo.md 第 1 至 3 行及导出字段说明"
}
~~~

- 路径用相对资料根的正斜杠形式，区分大小写。only 选文件或目录，skip 给出不读取的路径及理由。控制文件 case.json、task.md 默认参与清单，独立于 only，如需排除需明确 skip。遇到链接不跟随。无法列举某目录就记录缺口。
- fields 按文件指定“工具字段到原始键名”的映射，自动识别部分常用中英文键。嵌套键用斜杠，原样键优先。CSV 或 TSV 首行是表头。JSON 数组或对象逐层查看，JSONL 按行处理。对工单内联记录可给 case.json 同样的映射。指明映射后，仅考虑至少具有一个映射键的对象。先抽查少量原行，若父子对象分散，按原 ID 在本地做必要联接，保留两个指针和转换脚本。
- 可映射 id、source、quote、comment、kind、color、tags、page、paragraph、line、box、locator、date、author、version、confidence、topic、entity、unclassified。原始 text 含义不清就不视为引文。两个可能的摘录列冲突时要查字段说明。其他业务字段留在原记录，按位置取回并用原名交付。
- aliases 的值是精确相对路径。歧义可传多个路径的数组。versions 为带依据的直接有向声明，允许分支。环和相同字节间的版本声明会提示冲突。未声明的版本关系留空。legend 可按批注载体指定，如示例，也可用全局颜色到含义的映射。有冲突时将候选含义列成数组。映射依据由使用者核实，脚本不会验证声明真假。
- 保留工单原字段。若已有清单能直接使用，用其原路径、记录 ID 和元数据，不要另录全表。纠正映射时留存原规则、新规则、变更前后值与理由，另建索引对比。原批注位置不变。

## 查找与操作

| 命令，均接在 python -B -X utf8 notes.py 后 | 用途 |
|---|---|
| build ROOT INDEX [--rules FILE] | 生成 UTF-8 JSON 索引。终端只预览前 4 项异常，完整清单在 issues |
| find INDEX [词 …] | 在笔记中按不区分大小写的子串查找，默认所有词都出现，--either 放宽为任一个 |
| find INDEX --files [筛选] | 查文件路径、别名、SHA-256 和解析到的元数据。带检索词时将词放在 INDEX 后、选项前 |
| open ROOT INDEX [原句] [--source 来源] | 重新核对哈希再查原件。给原句就区分大小写逐字匹配，不给原句必须指定来源，可加 --page、--paragraph、--line |
| cite ROOT INDEX 批注键 | 使用 find 返回的 key。先重算索引，一致时分列批注位置、读者的话、原文与其他版本。位置未核或索引变化时返回 withheld，不生成原文引用 |
| copy ROOT INDEX 来源 新目标 | 在资料根外按字节新建副本，回执列出两个哈希。仅在获准恢复时使用，目标已存在即停 |
| check ROOT RESULT | 根据 case.json 检查案例 ID、字段列表、点路径和常见嵌套类型。errors 需修正，manual 需人工核对 |
| replay ROOT INDEX | 用所存规则重新构建并比较。输入摘要、修改时间、权限模式、代码或环境变化也可能产生差异 |

find 可按 --source、--id、--key、--kind、--color、--author、--tag、--topic、--entity、--state、--since、--until 筛选。日期按原值的 YYYY-MM-DD 前缀做含首尾比较。--source 可查载体、来源和同哈希副本，--compare-to 另查指向某新版的旧笔记。文件模式仅支持词、--source 和文件 --state。find 及 open 默认前 8 项，--offset 从 0 起，--limit 可调。查原句时按文件分页，每文件的匹配位置也最多显示 limit 个，核对 matches 和 in_scope。

例如同一问题先查标签，再看两版原文。召回不足时去掉日期、查明确的同义词或在正文查短片段。误召回时限定来源和页段。不要把只因出现同一词而命中的材料互相引用。正文查询可能命中导出表自身，核对 path 后再用。

## 如何审阅 index.json

| 区域 | 含义 |
|---|---|
| engine、rules、case_id（若提供） | 代码版本与四个脚本的 SHA-256、Python 版本、实际选项、原案例标识 |
| directories、files | 相对层级，文件的格式、字节数、mtime_ns、模式、哈希、可用元数据、正文单元和标记数。read 仅表示解析流程结束，control 是控制文件。partial、unreadable、skipped 另查原因 |
| duplicates、versions | 字节相同的路径组与附依据的内部版本边。相同载体同一位置的同一标记共用一条笔记，copies 保留其他路径 |
| notes[].key、carrier、mark | 本次索引内的定位键、批注载体、原始 ID、原位置 at、类型、摘录 quote、评论 comment、颜色与标签等。跨次核对请结合哈希、原 ID 和原位置 |
| anchor、comparisons | 原件路径、命中状态、实际位置和短上下文，新版比对另列。find 会带上相关哈希。candidate_diff 的 edits 按旧片段、新片段排列 |
| issues | 解析缺口、冲突或待核的记录与下一步。需同时对照原工单逐项确认，未提供的文件不会凭空出现在清单中 |

embedded 表示载体内选区，unique 表示给定范围内只有一次字面匹配。mark_only、no_quote 只保留标记或读者的话。location_unavailable 表示载体没有可核对的该种位置，例如 Word 段落不能直接证明页码。location_conflict 表示有位置记录但字面命中不在指定处。ambiguous、ambiguous_source、review 等需核实。not_found 表示可读范围未见原句。缺权限、缺文件与无文字层分别处理。复用前再次读原段。cite 只核实字面出处，不能替代核对上下文。新版 candidate 仅为位置建议，不能据此证明结论仍成立。近似行只辅助看差异，阈值及实现见 library.py 的 nearby。

## 位置、依赖和限制

- Python 标准库处理 UTF-8 文本、CSV、TSV、JSON、JSONL、静态 HTML 和 DOCX。TXT 或 Markdown 按行，换页符分物理页。文本支持 ==高亮==、块引文、部分待办与批注行。页码、行段、表数据行、列号均从 1 起。JSON 指针的数组从 0 起。跨行逐字匹配仅支持同页连续纯文本行。HTML 保存起始标签行列，Word 按正文 XML 段落、格式 run 和评论范围定位，不推算打印页。
- PDF 优先用 PyMuPDF。页码为文件内物理序号，label 如有则另存。坐标用未旋转 MuPDF 页空间的点，另存 rotation 和 cropbox。按每个四边形内的字符中心取片段，fragments 保留分段。框线穿字、叠字、倾斜、复杂字形与阅读顺序仍需渲染核对。pypdf 降级只保留可读正文和标记字典位置，坐标为原 PDF 用户空间。仅有系统 pdftotext 时只能读文字层。
- 不做手写识别、OCR、发布版本鉴定、联网回填或语义裁决。无文字层、加密或损坏件记录页和原因，向提供方索取可读副本或在获准环境逐页核对。OCR 需对照原图、旋转与缩放。时间和权限模式不等于出版日期和授权证明。大型文件按目录分批，全文在本轮内存中处理，索引只保留定位、批注、必要上下文和清单。索引和回执可能含原文或身份信息，按资料权限保管。
- 本地验证使用 CPython 3.12.2、PyMuPDF 1.27.2 和 pypdf 6.14.2。可选包来自同名 PyPI 项目。需要 PDF 能力时，在获准的独立环境中可用 python -m pip install PyMuPDF==1.27.2 或 python -m pip install pypdf==6.14.2。无需同时安装。pdftotext 来自 Poppler，需已在命令搜索路径。未安装这些工具仍可处理其他格式。
- 退出码 0 表示命令执行完，仍应读 issues 和 manual。结构错误或重放不一致为 1，命令、路径或文件错误通常为 2。中断后先检查部分副本与目标哈希，不覆盖已有文件。撤销须有授权，且只处理本次新建并核实过的副本。

## 复核与维护

~~~sh
python -B -X utf8 examples/checks.py water-checks
~~~

用新目录跑原位置、版本与否定、异构字段、Word、恢复、工单和 PDF 反例。无 PyMuPDF 时 PDF 组显示 SKIP。修改抽取逻辑见 readers.py，文件与版本对齐见 library.py，命令见 notes.py，结构自查见 contract.py。版本 1.0。变更时更新版本与反例，重建索引后抽查同一原位置。维护反馈请附最小脱敏输入、命令、依赖版本和实际异常，勿附私有资料。这里的示例不会被实际工单自动加载。
