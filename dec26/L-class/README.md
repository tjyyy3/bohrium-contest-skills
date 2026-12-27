# shelf.py 离线科研资料整理工具

适合课题组把散落的原文、预印本、附件和管理记录整理为可核查的资料库。你给出逐份判读与复制授权，工具定位引文、检测冲突、建立分类副本并核对哈希。原件始终保留。

## 快速跑通 demo

在工具目录下运行。`demo-run` 必须是尚不存在的目录：

```bash
python3 -B demo.py demo-run
python3 -B compare.py demo-run
python3 -B handover.py demo-run/source demo-run/work demo-run/out demo-run/tables
python3 -B lookup.py build demo-run/source demo-run/work demo-run/out demo-run/index.json
python3 -B lookup.py find demo-run/index.json "散热研究"
```

`demo.py` 会在 `demo-run/` 下自建 9 个虚构 UTF-8 文本，依次执行 scan、catalog、两次 apply、两次 verify 和 restore。其中 5 份授权复制，查询 3 个，恢复请求 1 条授权、1 条未授权。脚本会自查以下几点：副本哈希与原件一致，原件内容未变，授权请求被恢复，未授权请求没有生成文件。全部通过时最后一行输出 `demo completed`。每条子命令限时 30 秒，任何一步失败时脚本以退出码 1 结束。

## 发布前自检

```bash
python3 verify_release.py release-check
```

`verify_release.py` 接受一个全新目录，运行 24 项检查。它覆盖报告缺行、重复 ID、越界、授权、恢复、重名、证据、同批去重比较和交接表。自测数据均为虚构。

## 文件与环境

| 文件 | 作用 |
|---|---|
| `shelf.py` | `scan`/`apply`/`verify`/`restore` 子命令 |
| `scan.py` | 只读扫描。也可单独运行 `python3 scan.py ROOT`，结果输出到 stdout，不写文件 |
| `catalog.py` | 由扫描结果和工单生成 `plan.json` |
| `lookup.py` | 核对归档并建立可携带的元数据索引，按编号、别名或其他字段检索 |
| `handover.py` | 复核后导出资料、证据、关系与查询四张可编辑 TSV 表 |
| `demo.py`、`compare.py`、`verify_release.py` | 自制样本、逐对对照与自检 |

建议使用 Python 3.10 或更高版本。除 PDF 提取需要 `pypdf` 外，只用标准库。Windows 上可用 `py -3` 替代 `python3`。自动化调用和工单处理见 [SKILL.md](SKILL.md)。

## 用自制样本走一遍

以下样本是自制的，只用来说明流程和预期结果。

1. 准备只读素材并扫描。扫描时 `trial/work` 不存在会自动创建。

```bash
mkdir -p trial/root
printf '标题：微通道传热综述\n作者：林岚\n' > trial/root/paper.txt
python3 shelf.py scan trial/root trial/work
```

扫描后，`trial/work/scan.json` 中有 1 条记录，`id` 为 `D0001`，`status` 为 `ok`。

2. 写工单 `trial/work/choices.json`：

```json
{"documents":[
 {"id":"D0001","access":"copy","kind":"article","topic":"传热",
  "title":"微通道传热综述","author":"林岚","year":"2021",
  "tags":["传热"],"aliases":["散热研究"],
  "evidence":[
   {"field":"title","source_id":"D0001","quote":"标题：微通道传热综述"},
   {"field":"author","source_id":"D0001","quote":"作者：林岚"}]}],
 "queries":[{"id":"q1","text":"散热研究"}]}
```

3. 生成计划、复制并核验：

```bash
python3 catalog.py trial/work
python3 shelf.py apply trial/root trial/work trial/out
python3 shelf.py verify trial/root trial/work trial/out
```

`plan.json` 中各字段的预期状态：

- `title` 和 `author` 为 `verified`。
- `year` 写了值但没有证据，状态为 `unverified`，并附带 `unverified_fields` 问题。
- `kind`、`topic`、`tags`、`aliases` 为 `ticket_assigned`。
- `dest` 为 `传热/article/林岚_微通道传热综述.txt`。年份未核实，所以不进入文件名。
- 查询 `q1` 的 `status` 为 `unique`。

`trial/out/operations.json` 中这一条的 `result` 为 `created`。verify 输出 `{"ok": true, "checked": 1, "inventory": 1, "problems": []}`。

4. 恢复到新目录。先取出完整哈希：

```bash
python3 -c "import json;print(json.load(open('trial/out/operations.json',encoding='utf-8'))['operations'][0]['sha256_after'])"
```

再写 `trial/request.json`，把占位文字换成上一步输出的 64 位哈希：

```json
{"requests":[{"id":"D0001","sha256":"换成上一步输出的64位哈希","authorized":true}]}
```

```bash
python3 shelf.py restore trial/out trial/request.json trial/restored
```

恢复结果为 `trial/restored/paper.txt` 和 `trial/restored/restore-operations.json`。

## 命令与参数

```text
shelf.py scan    ROOT WORK      写 WORK/scan.json
catalog.py       WORK           读 scan.json、choices.json，独占创建 plan.json
shelf.py apply   ROOT WORK OUT  写 OUT/library/ 与 OUT/operations.json
shelf.py verify  ROOT WORK OUT  只读核对，输出 JSON
shelf.py restore OUT REQUEST NEW  写 NEW/<原相对路径> 与 NEW/restore-operations.json
```

- ROOT、WORK、OUT 互不重叠，restore 的 NEW 不能与 OUT 重叠。
- ROOT 和其他已有目录本身不能是符号链接。scan 的 WORK、apply 的 OUT、restore 的 NEW 会自动创建，它们的路径和所有上级目录都不能经过链接。
- verify 要求三个目录都已存在。
- verify 在发现单个文件问题时退出码为 1，并仍输出 JSON。如果是结构性错误（覆盖范围不符、summary 不符、授权不符），verify 只输出 `error: ...` 并以退出码 1 结束。
- catalog 输入校验失败时退出码为 2；`plan.json` 已存在且内容不同时退出码为 1。

## 最短授权路径

- ROOT 选已获授权的最窄目录。扫描会读取其中所有文件，包括隐藏文件。
- 只有在 `choices.json` 中显式写了 `"access":"copy"`、状态为 `ok`/`partial`、且有哈希的文件才会被复制。`access` 缺省为 `review`。设为 `deny` 的文件不进入检索和别名索引。
- apply 会再次比对 `choices.json`。如果计划写着 copy 而工单已不是 copy，整次 apply 中止。
- restore 只处理 `authorized` 恰为 `true` 的请求，并且要求请求的完整 sha256 等于 `operations.json` 里 `created` 或 `existing_verified` 条目的 `sha256_after`。其他请求记为 `unauthorized` 或 `failed`。

## choices.json 规则

- 文档接受 `id`、`access`、`title`、`author`、`year`、`journal`、`doi`、`version`、`kind`、`topic`、`tags`、`aliases`、`evidence`。查询只接受 `id` 和 `text`。
- 下列情况会让整个输入校验失败：`id` 在 scan 中不存在，`access` 不是 copy/review/deny，`evidence.source_id` 不存在，或 JSON 有重复键。scan 中有而工单中没有的文件，按 `review` 处理并记 `no_ticket_entry`。
- 标量字段接受字符串或整数，布尔值记为 `invalid_type`。`unknown`、`待定`、`未知`、`无` 等占位值会被丢弃。`year` 不是四位数字时仍保留，但会记 `year_format`。
- `evidence.field` 可为上面列出的 10 个元数据字段，即除 `id`、`access`、`evidence` 外的字段。比较时去掉全部空白，做 NFC 规范化并统一大小写。引句可以跨行，但在来源全文中只能出现一次。字段值必须包含在引句内。比较 DOI 时，会先去掉值里的 `https://doi.org/`、`https://dx.doi.org/` 或 `doi:` 前缀。
- 证据来源状态不是 `ok`/`partial` 时记 `evidence_source_unreadable`。使用 `deny` 项作引证时记 `evidence_source_denied`。禁止来源也不能给自身作证。
- 状态含义：`verified` 表示值在唯一定位的引句里。出版事实字段（title/author/year/journal/doi/version）无有效证据时为 `unverified`。分类字段（kind/topic/tags/aliases）无证据时为 `ticket_assigned`。

## 输出要点

- `scan.json` 的结构为 `{"files":[...]}`，每项含 `id`、`path`、`sha256`、`size`、`status`、`text`、`note`。`id` 按路径排序编号为 `D0001` 起。增删文件后编号可能整体变化。
- `dest` 的形式为 `<topic>/<kind>/<文件名><扩展名>`。缺 topic 时用 `unclassified`，缺 kind 时用 `unknown-kind`。
- 文件名：标题已核实时，由已核实的年份、作者和标题拼成。标题未核实时，用原文件名主干加 `_` 和 id。目录名、作者名、文件名分别截断到 40、24、60 个字符。名称冲突时追加 `_2`、`_3`。
- 字节完全相同的文件各自仍有副本，只会记 `duplicate_of`。
- `groups` 包括 `same_sha256`、`same_doi`、`same_title`、`tag`、`attachment_candidate`，按声明值分组，排除 deny 文件。`*_conflict` 和 `version_variants` 只是提示。
- 可查标题、作者、年份、期刊、DOI、版本、类型、主题、标签、别名、原路径和单行正文。每份文件每个查询最多列出 5 行正文，超出部分见 `more_lines`。歧义引文最多展示 20 个位置。
- `scan.json` 和 `plan.json` 的 evidence context 与查询命中中都含正文片段，不要外发。只需清点时：

```bash
python3 -c "import json;[print(f['id'],f['path'],f['status'],f['size'],f['sha256']) for f in json.load(open('trial/work/scan.json',encoding='utf-8'))['files']]"
```

## 支持格式、上限与可能失败

- 文本按 utf-8-sig 解码，失败时改用 gb18030，再失败则带替换字符解码并标为 `partial`。前 8192 字节含 NUL 的文件按二进制处理，状态为 `opaque`。HTML 会去掉标签和 script/style。
- 每个文件最多读取前 32 MiB 用于提取，哈希始终按全文件计算。超过 32 MiB 的文本只解码前 32 MiB，状态为 `partial`。超过 32 MiB 的 PDF 和 Office 文件不提取，状态为 `opaque`。正文最多保留 200 万字符，超出部分截断并标为 `partial`。
- PDF 需要 `pypdf`。缺少该模块时状态为 `opaque`，note 为 `pdf module unavailable (pypdf not installed)`。加密 PDF 会先尝试空密码，失败则为 `restricted`。没有文本层时为 `opaque`，所有页都提取失败时为 `error`。页之间用 `\f` 分隔。
- Office 只支持 docx、xlsx、pptx。限制为：最多 4000 个成员，单个成员不超过 16 MiB，总量不超过 48 MiB。含 DTD 或实体声明的 XML 部件会被跳过并标为 `partial`。旧式或加密的 Office 文件为 `opaque`。
- 符号链接和 junction 不跟随，记为 `restricted`。无权限读取记为 `restricted`。扫描期间文件被替换记为 `error`，原因写在 note 里。
- 在 Linux 或 macOS 上，文件名含 `\` 或不是合法 UTF-8 时，整次 scan 会以 `scan.json: invalid entry ...` 中止。遇到这种情况，需要缩小 ROOT 或先处理这些文件名。
- 工具没有 OCR。

## 人工核查

- 逐条检查 `unverified` 字段和 `issues`。`verified` 只表示值出现在唯一的引句里，不等于事实正确。
- 状态为 `partial`、`opaque`、`restricted`、`empty`、`error` 的文件要打开原件确认。
- `ambiguous` 查询和冲突分组需要人工判断。正式版与预印本的关系要依据原文和行政说明判断，工具不做这个判断。

## 复跑、日志版本与非破坏性恢复

- 输出采用独占创建。副本可验证并复用，交接表必须写入全新的目录。已存在且字节不同的文件不会被覆盖。
- 修改了工单或源文件后，应换新的 WORK 和 OUT，从 scan 重跑。原因是 id 可能变化，需要重新核对 `choices.json`。旧目录保留不动，可以对比。
- 在同一个 OUT 中复跑 apply 时，已有副本记为 `existing_verified`。新日志与旧日志内容不同时，新日志会另存为 `operations.<hash12>.json`。verify 和 restore 只读取 `operations.json`。如果首次运行有失败行，修复后应换一个新的 OUT 再跑，否则 verify 仍会报告首次运行的失败。
- restore 的日志同理，冲突时另存为 `restore-operations.<hash12>.json`。
- `plan.json` 内含 `plan_version: 1`。复跑时应记下 verify 实际读取的是哪份日志。
- NEW 最好用一个新的空目录。即使 NEW 指向已有目录，restore 遇到同名但内容不同的文件也只会报失败，不会覆盖。

## 常见报错

| 报错 | 处理 |
|---|---|
| `overlapping input or output roots` / `ROOT, WORK and OUT must not overlap` | 改用互不包含的目录 |
| `output path crosses a link` / `directory must not be a symlink` | 换用路径中不含链接的目录 |
| `destination exists with different content` | WORK 里已有不同的 `scan.json`，或副本库中已有同名不同内容的文件。换新目录 |
| `输入校验失败` | 按提示修正 `choices.json` |
| `plan.json 已存在且内容不同` | 换新的 WORK |
| `plan or choice IDs differ from inventory` / `no explicit copy permission or unreadable` | 计划和工单或扫描不一致。重新 catalog |
| `source changed since scan` | 原件变了，在新的 WORK 和 OUT 中重跑 |
| `operation coverage differs from scan` / `summary disagrees with operation rows` | OUT 与 WORK 不配套，或日志被改动 |
| `no accepted copy with this id and full sha256` | 核对恢复请求中的 id 和完整哈希 |

## 不做的事

离线工具不运行输入中的代码，不做 OCR，不代替人工判断版本、归属或权限。工单指定的结构和语义回答仍需调用方完成。

## 从交接表回到原文

运行 `python3 -B handover.py ROOT WORK OUT TABLES`，TABLES 的上级目录需存在。工具先执行 verify，失败时不生成表。成功后将四张 TSV 逐张读回，比较行列与 ID。

- `inventory.tsv` 逐件列出前后位置、权限、哈希、复制结果、元数据和字段状态。deny 行只保留 ID、权限和操作结果。
- `evidence.tsv` 记录字段、引文、来源 ID 和起止行。交叉来源必须核对资料身份。
- `relations.tsv` 每行对应一个分组成员，按 group_id 汇总。`title_author_conflict` 表示同题作者不同。
- `queries.tsv` 每个问题至少一行。遇到歧义时保留所有命中，回查候选资料。

导入时按文本读取。制表符和换行转成转义序列，疑似公式前加单引号。标签、别名和状态按数组位置对应。目录清单可能敏感，按角色另做交付筛选。

`compare.py` 只用于小型自制演示。它按已核实标题和同内容分组分别预测重复，用原件字节逐对核对。对照设计与局限见 [SUBMISSION.md](SUBMISSION.md)。

## 交接后的离线检索

当既有归档经过核验，且获准建立独立检索索引，可用 `python3 lookup.py build ROOT WORK OUT INDEX.json`。输出父目录必须存在，文件须全新并位于三个目录外。索引保留 copy 项的 ID、相对 OUT/library 的 dest、文件摘要、元数据及其证据状态。核验失败时不生成索引。可查阅但未归档的资料不会收录。

用 `python3 lookup.py find INDEX.json "关键词"` 查询，保留全部匹配，按精确程度排序。示例别名“散热研究”对应两份不同版本，结果为 `ambiguous`。逐项用命中字段、可信级别、文件哈希和工单版本说明复核。没有全文，也不会改写原有文献管理器的数据库。
