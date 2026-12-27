# Research Vault　科研资料库交接与恢复

把一批获准处理的文件交给下一位研究者。文件保留原路径和内容指纹，接手人能按别名或字段取用、核对变更、追溯原文，遇到坏件还能从另一份副本恢复。所有操作都在本地。入口为 [SKILL.md](SKILL.md)，版本 1.0。

## 一条命令试用

进入本地工作副本，选一个**尚不存在**的演示目录。建议把下面的 lab-demo 换成包外新路径。Windows 可将 `python` 换成 `py -3`，Linux 可用 `python3`。

```sh
python -B -X utf8 demo.py lab-demo --damage
```

演示自己生成九份合成资料及登记表、行政变更说明。用相同输入、字段映射、布局和权限，分别完整复制与启用去重。它核对两次落库，按别名找回一份资料，引用原文答复两个问题，从归档还原所有路径，再在单独的演示副本里破坏一个文件并检查回退。省略 `--damage` 可跳过破坏演练。重复运行换新目录。

**示意输出，来自本地合成演示。** 以下是可独立复核的摘要，不代表平台案例。

| 项目 | 保留全部副本 | 同策略按哈希复用 |
|---|---:|---:|
| 原始路径 | 11 | 11 |
| 整理目录中的实体文件 | 11 | 10 |
| 实体内容字节数 | 812 | 762 |
| 与输入逐件核验 | 11 | 11 |

以上字节数不含报告、压缩包或文件系统开销。示例中同名两稿分别保留，改名的旧稿副本共用一份内容。原路径恢复 11/11。损坏试验仅报出 `library/md/plan.md`，随后从归档找回。示例答复引用 `team B/plan.md#L4` 的 18 分钟与 `notes/记录.md#L2` 的岩芯乙。缺失别名、断链和零字节文件仍需核查，故 `result.json` 为 `partial`，字节核验为 `ok`。

可以直接查看 `lab-demo/vault/result.json`、`lab-demo/detected.json` 和 `lab-demo/fallback/recovery.json`。也可以单独试一条查询和一次恢复。

```sh
python -B -X utf8 vault.py find lab-demo/vault --where "aliases=新稿"
python -B -X utf8 vault.py restore lab-demo/vault lab-demo/another C2
python -B -X utf8 vault.py check lab-demo/vault --source lab-demo/input/box
```

## 换成真正的资料

先确认工单允许的范围、证据、目录和交付物。选择**只含可读取资料**的根目录。索引包含正文和元数据，输出目录应具有与原件相符的访问控制。库和输入须分开，每个批次使用新目录。不要将含真实资料的运行目录公开。

```sh
python -B -X utf8 vault.py build incoming batch-01
python -B -X utf8 vault.py check batch-01 --source incoming
python -B -X utf8 vault.py find batch-01 "反应温度" --limit 8 --save temperature
python -B -X utf8 vault.py restore batch-01 batch-01/recovered/full --prefer archive
```

`incoming` 是已有资料目录，`batch-01` 是新库。默认保留相对层级和每个文件，另建 ZIP。`--no-zip` 可减少写入量，此时独立备份由保管人负责。`--id` 可指定批次标识。有工单时一次传入文件即可。

```sh
python -B -X utf8 vault.py build documents batch-02 --case case.json --companion register.csv --companion changes.md --rules project.json
```

`case.json` 提供 `case_id`、`output_contract`、别名、检索和问题等。请同时阅读实际任务正文。根目录内的表自动读取，库外表或说明用 `--companion` 按需重复传入。以相对路径关联，不要把登记表或题面当作同一篇文献。表在库内时也是受管文件。如交付要求仅含文档，可将授权的文档目录作为根、其他表作为伴随材料。

### 规则和登记字段

以下 `project.json` 为**配置示例**。只写与实际资料相符的项目，未提供任何规则也可运行。

```json
{
  "columns": {"资料代号":"doc_id", "存放位置":"path", "简称":"aliases", "课题":"project"},
  "table_columns": {"register.csv":{"来源编号":"doc_id"}},
  "fields": ["实验批次"],
  "required": ["project", "access"],
  "layout": "{project}/{format}/{name}",
  "dedupe": true,
  "archive": true,
  "exclude": ["unapproved"],
  "text_required": ["pdf"]
}
```

| 用途 | 支持的来源及解释 |
|---|---|
| 锚点 | 登记表 `path`、`relative_path`、`file` 等指向库内相对路径。支持表所在目录相对路径。表内路径多带一层固定目录时可设 `"strip_prefix":"materials"`，只对标识做前缀匹配，不读取外部路径。多义时核实。仅有 ID 的后续行要求先建立唯一 `doc_id`。 |
| 身份与别名 | `doc_id`、`aliases`、`alias,target` 或 JSON 的 `aliases` 字典。字符串多值可用竖线、分号或顿号。`别名 → 目标` 的方向要和实际记录一致。多个候选拒绝自动恢复。 |
| 来源与权限 | `source`、`access`、`retention` 分别为声明的来源、可见范围和保留期。`source_status` 为 `local_only` 或 `declared_unverified`。`mode`、`os_read`、`os_write` 与成功读取记录描述当前进程的本地观察。访问声明、POSIX 模式和实际授权是三件事。 |
| 科研元数据 | `title`、`author`、`year`、`doi`、`project`、`instrument`、`version`、`family` 等字段取自表行、文档键值、标题和 PDF 信息字典。文中 DOI 放在 `doi_mention`，单列参考条目字段。任意表列保留原名或按 `columns` 改名，文档内额外键用 `fields` 选择。嵌套的 `metadata` 可展开。 |
| 变更 | `from,to,scope,reason`、`old_id,new_id`、`supersedes`、文本 `version: D1 -> D2 \| 说明` 与 `alias: 旧称 = D1`。`scope` 写实际声明，如 `administrative`。同系列、相同 DOI 或索引文字相同只能作为复核线索。 |
| 登记哈希 | `sha256` 列映射为 `expected_sha256`，与实读哈希分开。登记来源的真实性需要保管人确认。 |

- `required` 对**每个**受管文件检查缺项。`tables` 可限定解析为关系表的库内相对路径列表，`ignore_tables` 可排除纯测量表。`exclude` 按根相对路径精确匹配并在读取前跳过，包括整棵子目录。`table_columns` 按表定位符覆盖表头，如库外第一张表用 `@table1/register.csv`。`records`、`versions` 或 `aliases` 可承载少数有依据的补充关系，请另留原始出处。
- 默认布局 `{parent}/{name}`。也可使用 `{stem}`、`{ext}`、`{format}`、`{key}`、`{sha256}` 和有唯一值的元数据字段。命令参数 `--layout` 优先。缺值或冲突用 `_unknown` 并记问题。清理不可用字符，重名加路径键，过长的 Windows 目标改在 `_long`。原路径始终在清单中。
- `--dedupe` 仅对内容哈希、本地模式、可用属主信息、访问声明与保留期相同的文件共用实体。冲突声明不合并。未知声明不等于公开。复用采用清单指向同一路径，恢复时按各自原路径重新写出副本。若必须保持文内相对链接，请保留默认布局与逐件复制，检查净化后的文件名。程序不改写原文内链接。

## 交接清单

| 文件 | 复核方式 |
|---|---|
| `inventory.json` | 早期盘点，含目录、空目录、权限和受阻项。 |
| `manifest.json`、`catalog.csv` | 权威映射在 JSON 的 `files`。`path` 是原路径，`key` 是路径键，`stored` 是实际落点。`sha256`、`bytes`、`mtime_utc`、`state` 对应内容、大小、源修改时间与复制状态。`metadata` 保留值数组，`evidence` 保留各值和 `at`。CSV 用于筛选，防公式前缀可能增加单引号。 |
| `relations.json` | `identical` 为同哈希，`same_name` 为同名异内容，`same_indexed_text` 只比较归一化的索引文字。`alias_map`、`links`、`missing_records`、`versions` 和 `chains` 保留关系与例外。`delta` 列出增删行数和每侧最多六个样例。`last_in_notes` 只表示声明链尾。 |
| `index.jsonl`、`searches/` | 每个文件一条索引，保留正文定位和字段。检索使用大小写不敏感的字面包含，多个词同一文件内全部命中。`--where 名=值` 要求完整字段值，可重复。`--limit` 默认 12，检查 `total` 与 `omitted`。`--save` 保留独立、可重放的查询。 |
| `operations.jsonl`、`issues.json` | 每次复制、复用或失败分别留存源、哈希、落点及状态。异常区分 `missing`、`uncertain`、`failed`，并给定位、候选与下一步。 |
| `archive.zip`、`seal.json`、`verification.json` | ZIP 封存整理实体和六份核心报告，即清单、CSV、索引、关系、操作和问题。校验表含核心报告与归档摘要。`verification.json` 是入库时的检查，当前状态须重跑 `check`。 |
| `snapshot.json`、`workorder.json`、`review.json`、`result.json` | 分别是入库摘要、合约与待答项、答复复核、最终结果。后续查询和恢复回执独立保留。交付完整输出目录，归档本身不含后续工单答复。 |

<a id="reply"></a>
## 工单答复

先核对 `workorder.json` 和工单原文，逐题查看实际内容。`addressed` 使用其中的问题 ID，`fields` 按实际合约提供原字段与结构。以下为**合成演示格式节选**，完整例子由 `demo.py` 写入 `lab-demo/reply.json`。`$artifact` 可按 JSON Pointer 取数组或对象，不必再次输入所有元数据。

```json
{
  "status": "partial",
  "searches": ["searches/by-alias.json"],
  "receipts": ["recovered/one/recovery.json"],
  "addressed": {
    "q1": {"response":"行政后继稿写明 18 分钟。","sources":["team B/plan.md#L4","relations.json#/versions/0"]},
    "q2": {"response":"基准样为岩芯乙。","sources":["notes/记录.md#L2"]}
  },
  "fields": {
    "catalog":{"$artifact":"manifest.json","pointer":"/files"},
    "versions":{"$artifact":"relations.json","pointer":"/versions"},
    "answers":{"$answers":true},
    "recovery":{"$artifact":"recovered/one/recovery.json"}
  }
}
```

```sh
python -B -X utf8 vault.py finish lab-demo/vault lab-demo/reply.json
```

- 正文定位沿用实际检索的 `path#L4`、`path#p2:L6`、`path#field:title` 等。可引用 `manifest.json#路径键` 或已核对 JSON 的指针。登记表的 `record1` 是不含表头的第一条记录，可能跨行。表格事实应同时回看证据字段和表行。
- `finish` 检查字段名、部分 JSON Schema 类型和必填项、引文定位、查询重放及恢复目标哈希。`$answers` 按 ID 展开答复。缺少来源、类型不符、未答问题或核验失败时查 `review.json`。无法确定时写清依据和缺口，题内标 `unconfirmed` 或 `missing`，全局保留 `partial`。脚本无法验证语义蕴含或识别每种自然语言要求。人工逐项核验合约、指定文件、数量与引用。
- 关闭工单前保留上一次答复与摘要。再次 `finish` 会更新本库的 `review.json` 和 `result.json`，不会修改入库清单和原件。更改规则或内容须创建另一批次。

## 损坏、恢复和回滚

1. 将 `build` 打印的 `seal_sha256` 独立保存。交接时运行 `check 库目录 --seal-sha256 已保管的摘要`。可加 `--source 原目录` 重查当时登记的源路径。检查输出的 `side`、`path`、`expected`、`actual`、`originals` 定位受影响的实体与所有引用它的路径。哈希保证和已知摘要一致，不能证明来源真实。
2. `restore 库目录 新目录 引用` 接受唯一 ID、别名、文件名、哈希或显式 `path:原相对路径`。不带引用恢复登记的全部实物和空目录。默认先用整理件，失败改读 ZIP，`--prefer archive` 调换顺序。可用 `--source 原目录` 增加最后一个只读来源。`files/` 下重建路径，`recovery.json` 保留尝试、实际来源及哈希。失败的文件不当作成功件。
3. 入库前已损坏或登记路径缺失时，先确认登记哈希可信，再用 `restore 库目录 新目录 path:缺失路径 --expected`。只能从本批次已观测到的相同哈希、相容声明中找回。冲突或无候选时报告，不能凭名称补件。普通恢复只还原采集到的字节。
4. 整理目录或索引丢失时，在独立文件夹放入同批 `archive.zip` 和 `seal.json`，确认外部摘要。运行 `restore 该文件夹 新目录 --prefer archive --reports`。用 `find 新目录/reports 关键词` 检查恢复索引。需要完全重建时从 `新目录/files` 以原规则和伴随表重新 `build` 到另一目录。回滚直接选之前保留的批次，不覆盖现库。
5. 拒读、空间不足或中断时，核对 `inventory.json`、`issues.json`、`result.json` 和进程错误。取得授权、可读副本或足够空间后在新目录重跑。只有已验证的文件可称完成。磁盘完全写满时可能只能得到标准错误和早期检查点。

## 运行环境与边界

- 原创 Python 脚本，同目录放置即可，无需服务、账号或联网。`vault.py` 管入口，`storage.py` 负责复制与校验，`readers.py` 读取资料，`relations.py` 对表和建链，`jobs.py` 检索与交付。`rules.json` 和 `demo.py` 为合成示例。按 Python 3.10+ 标准库接口编写，本地实测 Python 3.12.2。本地合成 PDF 试验使用 pypdf 6.14.2。可选 PDF 后端按已有环境使用 `pypdf`、Poppler `pdftotext` 或 PyMuPDF `fitz`，缺少时明确标记，核心入库仍可用。
- 适合中小批量本地交接。SHA-256 以 1 MiB 块读取全部字节。单文本最多预读 8 MiB，单件索引最多 100 万字符或 3 万非空行，表记录上限 3 万。文本索引在内存构建。PDF 大于 128 MiB 跳过文字提取。无 OCR；扫描页、加密件、无字页和截断材料需回原件确认。GB18030 回退为推断。
- 支持 UTF 文本、简单 Markdown 表、CSV/TSV、JSON/JSONL、HTML 与局部 Office XML。Office 的段落、表格和图文可能不完整，XLSX 原始索引不能直接当作数值。ZIP 只列成员。未知二进制仅做文件级核验。没有解压来件、外部连接、论文版本认证或科学结论自动判断。
- 不跟随库内符号链接和重解析点。进程在 POSIX 使用限制性创建掩码。Windows 继承目标目录权限。程序不复制 ACL、属主、时间戳或硬链接关系，不执行远端授权、自动删重或原地修复。`ok` 仅指相应操作范围，`partial` 仍有可用成果，`failed` 和 `input_error` 退出码为 2。请同时检查状态字段。
- 维护时保留本版本、实际规则和单独保管的摘要。升级后在新目录重跑合成演示，再用同一批脱敏资料对照路径映射、查询、冲突列表与恢复哈希。
