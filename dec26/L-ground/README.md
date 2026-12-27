# 逐句回到原件 · Ground 1.0

面向小型科研资料库。代理判断证据含义和工单要求，程序生成可搜索的资料快照，逐句展开引用、检查显式条件和数值，并按需恢复副本。入口见 [SKILL.md](SKILL.md)。

## 离线试用

整目录复制即可。Python 3.10+，UTF-8，基础路径只用标准库，无网络、模型或账户依赖。以下命令在复制后的根目录运行，目标必须是**尚不存在**的名称。

```sh
python -B -X utf8 demo.py trial
python -B -X utf8 ground.py show trial/index.json D2.2 D3.2
python -B -X utf8 ground.py replay trial/materials trial/index.json
python -B -X utf8 verify.py validation
```

**虚构示例**　`demo.py` 写入雾箱资料、问题和操作请求，在 `trial` 内执行检索、核引、恢复、结果绑定。输入节选如下。

```csv
specimen,batch,lighting,equilibration (min),liquid concentration (mg/L)
Amber strip,Kite,dark,120,240
```

示意输出节选如下。实际结构化记录保留整段哈希和逐字段原文。

| 本次问题 | 结论与限制 | 可回读位置 |
|---|---|---|
| 暗室平衡多久 | 现行规程要求 2 h，乙版只在本库替代甲版 | `rules/current.md` 乙版 L3 的“两小时”，`rules/register.txt` L1 |
| 同一测点的浓度 | 台账 240 mg/L，转录表 280 mg/L。相对上限结论相反，校正表缺失 | `run/book.csv` L2/E 与表头 L1/E，`run/transcript.jsonl` L1#/sheet~1α~0/run/0/strength 的“280 μg/mL” |
| 是否有荧光依据 | 本次可读范围没有支持材料，需获准的光谱和采集条件 | `index.json` 中 `queries.spectrum` 的检索式、范围和零命中 |

打开 `trial/example-result.json` 看示例交付，`bound.json` 看审计，`new/copied/ledger.csv` 和 `receipt.json` 看恢复。`verify.py` 另建自制样本，留下对照明细 `comparison.json` 和拒绝原因 `rejections.json`。两个程序都仅供离线演示，不参与实际工单。

## 两步处理真实材料

使用 `python -B -X utf8 ground.py` 加下表参数，按宿主实际路径替换。索引、报告、回执用资料树外的新文件，父目录须存在。所有工作 JSON 由本次工单生成。

| 调用参数 | 作用 |
|---|---|
| `find ROOT plan.json index.json` | 盘点、抽取、建索引并批量执行查询 |
| `check ROOT index.json answers.json checked.json` | 重新读取获准原件、重做检索、比对完整索引、核验答句，写出并重读报告 |
| `show index.json D1.2 D3.4 -C 1` | 按编号看完整片段、相邻单元、列号与上文 |
| `show index.json -q Q --limit 0` | 展开 Q 的全部候选预览。完整正文在 `blocks` |
| `replay ROOT index.json` | 仅重放，可用于交接、索引重建后核对 |

### 输入清单与查询

`plan.json` 至少含 `files` 数组。路径用相对于 ROOT 的 `/` 写法，不跟随链接。每项为允许读和摘引的路径字符串，或如下对象。字段均为工具内部选项，原始字段可以原名放进 `meta`。

```json
{
  "files": [
    {"path":"run.csv","id":"table","aliases":["ledger"],"version":"乙","meta":{"active":true}},
    "rule.md",
    {"path":"old.csv","access":"deny"}
  ],
  "terms":[["暗室","dark"]],
  "queries":{
    "Q":"暗室平衡多久？",
    "S":{"all":["暗室","2 h"],"where":{"meta.active":true}},
    "T":{"q":"原文短语","exact":true}
  }
}
```

- `access` 默认 `read`。`deny` 或 `list` 只记已提供且可披露信息，不打开、不算哈希。若连名称也不可披露则不传入。`folders` 可列获准枚举的目录，`"."` 为根，仅列直接子项以核对漏项。绝不自动递归读库。权限以工单和实际访问为准，`mode` 只是系统模式位。不得借副本绕过限制。
- `id / version / role` 是来源标签字符串。`aliases` 为原 ID 或路径别名。`sha256` 可填预期小写全值，不符即隔离。`format` 可指定真实格式，如 `json`，`encoding` 可明确文本编码。默认点作小数点，非零整数组的逗号三位分组按千位处理。若文件明确采用逗号小数制，加 `"decimal":","`。含糊的数字分隔须先复核。`pointer` 可选取整个获准 JSON 的材料子树，仍会读取并哈希整份文件。
- 可选 `links` 数组记录有方向的版本关系，例 `{"from":"new.md","to":"old.md","kind":"本库替代","basis":{"path":"ledger.txt","quote":"乙版取代甲版"}}`。三路径都须列入 `files`。原话只定位到一个字段时标为 `located`，字符串依据仅作声明。`only_from / only_to` 列出不配对的单元，按键和值的多重集比较，顺序变化、等义改写和效力需另核。库内修订不能推为出版更正。
- `queries` 按原 ID 映射。字符串等于 `{"q":"自然问题"}`。按中英文词、汉字双字片段、同义组和等量值召回，较少出现的命中词权重较大。`terms` 为本次有依据的同义组。内置词典可在 `search.py` 检查。缩写有歧义时先按原句检索。`exact:true` 表示在各原始视图片段及字段名中区分大小写做子串匹配。
- `all / any / none` 是同一单元内必含全部、至少一项和逐项排除的字符串列表。可含单位量。带 `all` 或 `any` 时自然 `q` 用于排序，`exact:true` 时 `q` 也必须命中。`paths` 限定清单内路径，`where` 按点分键精确匹配标量或数组成员。先过滤再按同字节同视图去重。`catalog_leads` 是元数据线索。`ranked` 存全量候选，终端优先每份材料各一条。`variants` 仅提示跨来源的同量纲差异。复杂查询、日期范围、排除、指定排序等仍按工单逐条执行并留记录。

### 一句一证

`answers.json` 用查询 ID 作键。正常答案可直接写主张数组。补查 ID 放进 `also`，每个查询必须有去向。这里沿用上面的内部格式，具体编号和原话由实际输入决定。

```json
{
  "Q":{"state":"supported","also":["S"],"claims":[
    {"say":"暗室平衡 2 h。","refs":["D1.2"],"when":[{"as":"暗室","quote":"dark"}]}
  ]},
  "T":{"state":"insufficient","gap":"可读资料未支持该项。","next":"取得原始测量记录再核。"}
}
```

- `D1.2` 表示清单第一项的第二个单元，仅在该索引内有效。`refs` 可写 `{"ref":"D1.2","quote":"原文短句"}` 选唯一字面片段，或 `{"ref":"D1.2","take":[1,3]}` 限定 `show` 中从 1 开始的字段号。数值、单位分列时，先确认字段关系再写 `{"ref":"D1.2","pair":[2,3]}`，顺序为数值、单位。`possible_pairs` 只是候选。
- `when` 逐项声明对象和条件。字符串须原样出现在主张和所引原文中。译名要列 `as / quote` 并有同义组。数字须与普通条件同单元。若另有版本依据等独立前提，用 `{"as":"甲版","quote":"甲版","ref":"D4.1"}` 并另核连接依据。同段多组同量纲值用 `quote` 缩窄，同行多值用 `take` 选列或把实际列头写进 `when`。样品编号与 ISO 日期按字面核验。复杂逻辑请拆句。自动核验不能发现所有省略或断章取义。
- `calc` 可写 `{"op":"difference","args":[["D2.2","3 h"],["D1.2","2 h"]],"result":"1 h"}`。两项必须可回读，结果须出现在 `say` 中。支持 `difference / mean / sum / ratio` 的精确结果。仅对同条件可比量使用。其余推导另附计算和输入证据。
- `conflict` 需分句列出至少两处不同来源位置。`partial` 先答有据部分。`insufficient / missing / blocked / ambiguous / failed` 区分未支持、缺材料、拒绝、含混和执行错误。上述状态都需 `gap / next`，写清排除理由、影响和补证路径。纯检索项用 `{"state":"search","selected":["D1.2"],"review":"按原式入选的依据"}`。零命中可用空数组，留真实范围。`review` 和缺口栏避免夹带无引文的科学结论。
- 先核 `checked.json` 每条 `claims` 的 `citations / numbers / conditions / review`，其中 `numbers` 是归一化比较记录，`base` 为精确分数，常用基准含秒、克、升、米、开尔文、摩尔、帕和单位比例。引用用 `citations.parts` 的原文和坐标。再按实际合同组织结果。可在每问填 `pointer` 指向最终结果的相应子树，给 `check` 加 `--case CASE --result RESULT`。会核对 `case_id`、明确的顶级必填名列表、对应位置的原句或完整复制的审计记录。自定义投影仍须人工核验所有引文、字段类型、额外内容和附件。合同中未明确为 `required` 列表或字符串列表的字段不会被自动推断。

## 交接与恢复

`index.json` 保存原计划、清单、哈希、目录、别名、版本、原文片段及实际查询。仅留在获准范围。需要特定格式的索引时从核准内容生成，重新打开并重跑要求的查询，记录新增、改正、保留和未恢复项。如要求**实际复制**，仅在有授权时给来源加 `"copy":true`，在 `requests.json` 数组逐项填 `id / key / sha256 / to`，用原 ID、路径或唯一别名和独立确认的原摘要。

```sh
python -B -X utf8 ground.py restore ROOT index.json requests.json NEW_TREE receipt.json
```

只向新目录独占写入。回执记录原路径、目标、核对结果与问题。摘要不符、别名歧义或无权时跳过。部分失败隔离新副本，保留原件，解决问题后换新目录重做。仍须复核绑定、版本和查询结果。退出 0 表示工具步骤执行完，1 表示部分恢复未成功，2 表示调用或核验错误。务必读 `material_state` 和逐文件 `status / issues`。无文本、缺件、无权和解析失败不得当作否定证据。

## 来源、坐标与边界

- 自制解析器 `readers.py` 支持 UTF-8 文本行段、Markdown 与 CSV/TSV 表、JSON Pointer、JSONL 行与指针、HTML 可提取节点、BibTeX/RIS 条目等。行、页、列和字符从 1 起，字符范围含两端，数组指针从 0 起。单元格和 JSON 引文采用解码后的字段值。表格默认以首个非空行为列头，合并格、脚注、多层表头、隐藏信息必须看原件。
- DOCX 取主体段落与表格，XLSX 取工作表地址和原始或缓存值，PPTX 用幻灯 XML 文件号与段序。样式、公式重算、图像、修订和显示页序需原生核验。PDF 可选使用环境已有的 `pypdf` 或 `PyMuPDF`，按物理页与抽取行定位。本地检验用 Python 3.12 和 pypdf 6.14.2。缺库、加密、扫描或版式复杂时记录限制，改用获准工具提取，保留原件哈希、页码及转换依据。
- `quantities.py` 用有理数核对受支持的时间、浓度、SI 前缀、温度、百分数等和常见限定。区分大小写，不能解释任意公式、模糊数量、误差传播和所有语言。`library.py / operations.py` 管理路径、快照和复制，`search.py / audit.py` 管理检索和声明核验。所有材料与索引须能装入内存。迁移或改词表后重建索引，重跑 `verify.py` 并用本库新标注留出样本复核。
