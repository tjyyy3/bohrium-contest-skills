# 科研资料整理与核对

一批资料可以有多个文件名、多个版本和多种内部标记。这里以**一条路径一条记录**保留原件，用文件内容判断归属。适合做资料接收、库修复、版本核对和有出处的资料问答。脚本独立可跑，具体工单由使用者或 Agent 判读。

## 两分钟试用

在本目录用 Python 3.10+ 运行。所带 `demo/` 是一套**合成**工单和 7 个小文件。标题、人物、期刊、编号和 DOI 都是示意，缺件故意不提供。选择一个新的输出目录。

```sh
python shelf.py build demo ../shelf-demo --apply
python shelf.py find demo ../shelf-demo SKY-13 final ice-release
python shelf.py check demo ../shelf-demo
```

**示例输出节选**（省略其他列和命中）

```text
inbox/a/paper.md   preprint  2024  v2
inbox/b/paper.md   article   2025  Version of Record
inbox/mirror/also.md  copy_of=inbox/b/paper.md
SKY-13    material_lines=2    distinct_bytes=1
final     material_lines=0    distinct_bytes=0
```

打开 `../shelf-demo/index.tsv` 按 `kind` 或 `issues` 筛选。对照 `inbox/b/paper.md` 第 9 行、工单 `#/documents/0/管理标记` 和 `inbox/mixed.md` 第 3、4 行。再看 `catalog.json` 的 `references`，确认哪些声明有对应文件。新建的 `result.json` 留有待答字段，`review_null` 会提示复核。按工单写入判断和定位后再运行 check。

若要试回退，先保存当前结果，再运行以下命令。核对 `recovered/inbox/` 和 `demo/inbox/` 的相对路径及哈希。

```sh
python shelf.py undo ../shelf-demo
python shelf.py check demo ../shelf-demo
```

## 换成自己的资料

保留原 `case.json`、`task.md` 和目录结构，无须重填登记表。将上面命令的 demo 和输出路径换成**互不嵌套**的输入根、专用输出根。无工单也能盘点，缺失的标识不自动编造。以 UTF-8 读写 JSON。build 默认仅建清单，`--apply` 才会在 `shelf/` 写新副本。输出涉及原文、路径、标识和摘录，只在已获授权的位置运行和共享。限定范围时追加 `--scope inbox`，多处可重复。每次 build 用相同范围。

| 要核对的内容 | 从哪里看 |
|---|---|
| 范围和权限 | `catalog.json` 的 `scope`、`directories`、`controls` 和每项 `mode / read / problem`。权限位和实际可读性不代表复制授权。原件不写入。 |
| 原始记录与别名 | `references` 解析常见路径、文件及附件字段，`order` 保存命中文件旁的 ID、别名或版本提示，`#/` 后为 JSON Pointer。`possible_name` 仅同名，`not_in_inventory` 还须排除范围、权限或路径问题。 |
| 元数据 | `records[].meta` 保存可取值，`evidence` 保存定位和值，`sample` 用于回看。`L` 为文本行，`p2:L1` 为 PDF 第 2 页提取文本第 1 行，`para` 为 DOCX 正文 XML 段序。`missing` 列未取得的基础字段，未必适用。 |
| 关系和去向 | `groups` 按字节、文件名、题名、DOI 提示关系。`index.tsv` 是可筛选投影，空栏表示无记录。`source → target` 是输入相对路径到输出相对路径。实际状态看 `action`。 |
| 原问题与答复 | find 按大小写不敏感的连续字符串搜索，每词显示前 8 处，`--limit 20` 可调整。区分 `path / order / material`。material 表示文件内容，也可能只是一份登记表。命中总数按位置计，`distinct_bytes` 只统计命中材料的不同 SHA-256 数，不等于独立研究数。`unsearched_text` 列明未检索正文的原因。 |

### 判断和修订

1. 原件优先。读页首、版本声明、文内标识和相关段落。明确的题名、作者、年份、刊物、DOI、关键词对应 `title / author / year / venue / doi / tags`。标题只作标题，遇到常见参考文献标题会停止提取，仍须核对引文边界。多条 BibTeX 或 RIS 记录按书目集合保留。标签来自明确关键词，保留大小写，按项目词表合并同义词时记录依据。规则在 `FIELDS` 和 `KINDS`。
2. 先查能否读取，再分类型。表格只说明结构，数据集需内容或说明支持。`article` 表示论文类型，是否正式版另看版本声明。`parent_doi` 指向主文。精确副本以排序首路径作存放代表，其他进 `_copies`。同题异字节保留各件。`_review` 收容冲突和未判。`kind/年份/作者-年份-题名--路径短码.后缀` 为默认命名，缺年用 `undated`，缺字段跳过，全部缺失用原文件干名。短码用于分名，完整哈希用于核验。
3. 查看工单要求的目录和标签。需要改动时，在工作目录放一个只列变动项的 JSON，再给 build 加 `--fix 路径`。`cite` 和 `why` 说明来源与原因。`set` 调整元数据或补关联，`resolve` 只列确已解决的 issues，`to` 相对 `shelf/`。原证据保留，`repair` 保存旧值和修改。下例为**合成修订示例**。

```json
{
  "inbox/note.txt": {
    "cite": "inbox/note.txt:L1",
    "why": "无署名的记录，未证实与附件的关系",
    "set": {"kind": "note", "tags": ["蓝色瓶"]},
    "resolve": ["unclassified"],
    "to": "lab/瓶-记录.txt"
  }
}
```

### 失败、续跑和边界

- 复制前先核计划。相同命令可续跑。`planned` 尚未复制，`copied` 已复制，`kept` 复用已核副本，`external_same` 为未接管的已有同内容文件，`blocked:*` 和 `skipped` 需查看原因。目标冲突不覆盖。已执行的映射变化时用新目录。build 重建索引，保留已有 result，内容变动后同步更新答复。
- undo 只把本工具创建且复核一致的副本移回 `recovered/原路径`，不改原件，不覆盖已有恢复件。被改动的副本留在原处，查看 `rollback`。这不能复原从未提供的文件、权限或第三方库。check 核来源、索引、已执行的目标、额外文件和常见合约键。`verification` 非空需处理。`review` 为提示，语义、嵌套字段及其他工件仍逐项核对。
- `shelf.py` 1.0 为原创单文件工具。将此目录完整放到可读位置即可，脚本不需安装。文本、JSON、CSV/TSV 与 DOCX 正文用 Python 标准库。PDF 依次尝试已有 PyMuPDF、pypdf 或 Poppler 的 pdftotext，无需联网或账户。本地验证 Python 3.12.2、PyMuPDF 1.27.2 和 pypdf 6.14.2。pdftotext 路径未实测。没有解析器时保留哈希和失败状态，不要求安装。字段读取前 50 个候选行，PDF 限第 1 页。检索读可提取的全文。图像、复杂排版、无标记元数据、非常规编码、超 16 MB 纯文本及专用格式需另核。工具不自动 OCR，不联网核出版史，不拆压缩档。
- 改规则后用上面的合成样本复跑，再用自己的边界样本核别名、同名冲突与回退。提交或交接前只保留授权且符合工单的成果。
