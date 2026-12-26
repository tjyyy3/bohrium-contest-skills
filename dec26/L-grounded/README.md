# 科研资料库问答与核验 · 1.0

给一组研究文件、工单和问题，交回可重开的原句、逐项结论、未决原因和资料变更清单。适合复核组会数字、追查版本、更正错链、整理交接。需要人或 Agent 阅读原件并判断科学含义。范围限授权的本地资料，不做外部检索、自动授权或私人文献管理系统登录。

## 一分钟试跑

下载整个目录，在本目录用 Python 3.9+ 执行。Windows 可将 python3 换成 python。使用全新的示例目录，无需网络、账号或安装包。前两条演示问答和异地复核，第三条独立演示修复。

~~~sh
python3 -B demo.py practice
python3 -B ground.py replay practice/source practice/out --show D009.2 D010.3
python3 -B repair_demo.py repair-practice
~~~

**合成示例**　脚本创建 12 份资料及两问。膜片 K-17 在 25 °C、pH 7.0、避光 6 h 的保留率，A 记 82%，B 复验 74%。两者并列，另有一条“未能证实超过 80%”的限定记录。对 60 h 拒绝外推。输出示例节选如下。

~~~json
{"ref":"D009.2","path":"team-a/observation.md","version":"r2","loc":"L2","quote":"膜片 K-17 在 25 °C、pH 7.0 下的保留率为 82%，仅限避光 6 h。"}
~~~

先看 `practice/out/result.json`，再对照 `practice/out/kb/proof.json` 的完整哈希、原句和检查项。第二条命令无需原工作目录，能重开相邻行与 CSV 表头。`practice/comparison.json` 列出每种局部对照的前三个落点。`practice/plan.json`、`practice/draft.json` 是可修改的完整接口示例。demo.py 仅解释自己构造的样本，没有通用的自动读数规则。

**再看两种失败**　`practice/metadata-gap.json` 是独立对照。仅移去复验记录的 group，严格过滤只剩两条，复验落在 near。放宽这一条件可重新找到 D010.3，仍须核实所属项目。`repair-practice/out/kb/inventory.json` 中一份缺件从同哈希供体恢复，另一份因哈希不符被阻断，还有一份受限。恢复出的文件可在 `repair-practice/out/kb/recovered/expected/run.txt` 读回。示例也测试了把镜像当成冲突方会失败。两份演示均须用新目录重跑。

## 用自己的材料

1. 将材料放在独立只读根目录。把工单和案例 JSON 放在相邻位置，默认从根目录的 case.json 和同层 task.md 读取控制文件。输入须有原始 case_id 和 output_contract。先人工核对权限和指令，控制文件不会作为研究证据。若实际工单只有正文材料或另给数据，保留其原始定位和出处，按授权整理为独立输入副本。
2. 在材料目录外写 plan.json，明确准入范围、文件登记和查询。下一节给出例子。工作目录 tmp-kb 和输出目录 deliver 须与输入彼此分开。首次用新路径，重建时另建路径并保留前次结果。
3. 建索引，开原文。需要时按新检索式查漏。按实际契约写 draft.json 后校验，交接完整 deliver 和原始输入的访问方式。

~~~sh
python3 -B ground.py build materials tmp-kb deliver --case case.json --task task.md --plan plan.json
python3 -B ground.py open tmp-kb D001.1 --around 2
python3 -B ground.py find tmp-kb more.json
python3 -B ground.py finish tmp-kb draft.json
python3 -B ground.py verify tmp-kb
python3 -B ground.py replay materials deliver --case case.json --task task.md
~~~

编号取自当次输出。find 可省。finish 后若有新检索，重新 finish 和 verify。可先交代未完成项并保存部分结果，再在同一快照增补。显式传入 --task 时用真实路径。安装给 Agent 时只需让它加载同目录的 SKILL.md 并能执行相邻脚本。

## 计划和检索

~~~json
{
  "only":["lab","registry"],
  "deny":["lab/closed"],
  "files":{
    "lab/a.md":{"id":"A","aliases":["Alpha"],"group":"film","version":"r2","role":"measurement","status":"active","primary":true,"replaces":["lab/old.md"],"source":"registry/map.csv L4"}
  },
  "queries":[
    {"id":"main","text":"膜片 K-17 在避光 6 h 后的保留率","need":["K-17","6 h",["避光","dark"]],"where":{"group":"film"},"counter":["未复现","未证实"],"k":5},
    {"id":"challenge","text":"K-17 复验、失败与不同条件","need":["K-17"],"counter":["失败","failed"]}
  ]
}
~~~

- 默认盘点整个材料根。指定的输入和计划应先在许可范围内核准。only 是路径或子树的白名单，deny 先排除禁区。files 只登记元数据，**不限制扫描范围**。元数据 access 只接受 read 或 deny。受限路径不读正文、不哈希、不恢复。仅对授权披露的路径和元数据生成交接物。用相对路径、正斜线和原始大小写。拒绝越级路径，跳过链接。文件模式和可读性是本机观察，不能代替访问授权。
- files 可保留自定义字段。source 标来源记录及具体坐标，缺版本时不猜。primary 只影响相同内容的展示路径。replaces 为被本条替代的旧路径数组。links 可存有出处的其他关系，按声明保留。相同字节保留所有路径，按哈希和定位合并候选。同号同版异文、同别名异文和循环替代保留警示。版本差异是提取片段多重集的增删计数和样例，不代表出版更正或结论变化。
- 问题用字符串 id 和 text。need 外层全满足，内层择一，**同片段**匹配，区分大小写，规范 Unicode 和空白并保护编号与数值边界。where 按元数据、path 或 format 精确匹配，数组任一值可命中，缺字段进入 near。counter 提示复核，不能据此判真假。粗排用英文词、数字和中文双字，按稀有度加权。首条后优先显式反例词，其次否定或更正，再考虑一般限定语与不同内容来源。rank 不是概率。需复核的版本、同名异物和缺条件项在 near 标原因，完整本页见 searches.jsonl。终端每问至多显示五条命中、三条近似项，批次超过六问只给计数与首批编号。
- k 每组 1 至 100，默认 5。offset 分页，使用新 id。window 为 0 至 5，提供散文相邻编号，跨行凑齐条件仍须逐句复核。open 默认前后各一条，可设 --around 0 至 20。长表格单独打开表头和单位行。find 接受单个问题对象或数组。不预置同义词，数字换算、区间、统计方向、单位和同名材料需自行核实。高召回补查请去掉非必要条件，另搜历史状态、拼写变体及相反结论。
- 恢复时给缺失项填 restore_from（授权的供体相对路径）、sha256（缺失文件独立登记值）与 source。仅验证一致时新建 `deliver/kb/recovered/原路径` 并读回。已存在文件不覆盖，歧义、拒绝、错哈希和失败记录在 repairs。供体本身的哈希不能替代独立登记值。对同名异物或只有旧版时请求对应原件。

**不同输入字段**　可用 bind 取代手抄。下面从 case 的文档数组和问题字典取值。at 及 map 中的值是 JSON Pointer，空串取当前项，@key 取字典键或从零开始的序号。文件以 path 合并补充字段，问题以 id 补充 need 等。先核实字段语义再映射，缺键或重复映射会报错。

~~~json
{"bind":{"files":{"at":"/assets","map":{"path":"/name","id":"/ident","version":"/rep","status":"/state"}},"queries":{"at":"/questions","map":{"id":"@key","text":""}}},"queries":[{"id":"q1","need":["R-8"]}]}
~~~

## 逐项结论与证据

draft.json 的 result 完全采用本案结构。工具补缺省的 case_id，拒绝与原值不符。checks 独立入 proof，避免污染严格字段。以下仅为**合成示例**的局部写法，完整可运行版本见 demo 生成的 draft.json。

~~~json
{
  "result":{"answers":[{"value":"A 82%，B 74%，不合并。","evidence":[{"$cite":"D009.2"},{"$cite":"D010.3"}]}]},
  "checks":[{"at":"/answers/0/value","q":"hold","state":"conflict","use":["D009.2"],"against":["D010.3"],"gap":"缺少复验判定规则，需查批次与重复数。"}]
}
~~~

- at 指向一个实际结果值，q 为已执行的检索 id 或其数组。use 与 against 列原句编号。状态 supported 有直接依据，qualified 有限定，conflict 需双方，missing 仅指在完整已索引范围补查后仍缺材料，unresolved 表示覆盖不足或无法判断，restricted 表示受限，failed 表示运行失败。除 supported 外均给 gap 与补查办法。检查项状态独立于案例自身的枚举。
- `{"$cite":"D009.2"}` 展开为含完整哈希的来源对象。仅允许文本时在字符串内写 `{{D009.2}}` 展开为短定位与原句。若案例要求自定义引用结构，按其格式填，仍用 checks 绑定。表头、正文直读或另行纳入的支持项用 via 说明来源。操作检查可用 records 数组指向 inventory.json 的 JSON Pointer，例如 `["/repairs/0"]`。全文逐项核对由答题者完成。
- 默认检查 output_contract 的普通键、字符串列表、required_fields / required_keys / required / fields 字符串数组，或 JSON Schema 的类型、required、enum、minItems、properties、items 和部分额外字段约束。复杂描述可在 draft 顶层以 fields 列出全部真实结果键，contract_note 写明对应依据。保留原要求，不能省去明确必需项。自查其余嵌套语义、文件名、路径、预览和附件。
- deliver/kb 内含 plan.json、inventory.json、index.jsonl（坐标与提取文本摘要）、searches.jsonl（条件、总数和本页候选）、proof.json（结论对应点、原句、校验摘要及 review 复核提示）及实际恢复副本。tmp-kb 内完整提取文本与本机状态仅供工作，不交接。verify 与 replay 复核快照、检索和引用。请逐项处理 review 中的截断、邻段线索、仅一次检索或仍有候选等提示。校验不能证明结论正确或全部关键句都已登记，也不提供防篡改签名。

## 兼容范围与维护

本目录代码、合成语料和示例均为原创。ground.py 是入口，library.py 负责目录和修复，readers.py 读文本，search.py 做字面检索，proof.py 做结构核验，example.py、demo.py 和 repair_demo.py 只用于合成演示。核心及示例只需 Python 标准库。实测 Python 3.12。文本默认 UTF-8，兼容 BOM 和带 BOM 的 UTF-16，可登记 encoding 或 format。单文件默认 64 MiB，用 max_mib 调整；Office 解压上限 96 MiB。大库按授权范围分批。

| 材料 | 定位和限制 |
|---|---|
| TXT、Markdown、TeX、BibTeX、JSONL 等 | 原文行号。散文按句号等标点切分，细分位置含从 1 起算、两端包含的字符区间。每段最多千字符，复核缩写、跨句与跨段。 |
| CSV、TSV、JSON、HTML | 表格记录和行范围、JSON Pointer 或 HTML 起始行列。JSON 为解析后重排，HTML 为解码文本，须对照原结构。 |
| DOCX、PPTX、XLSX | OOXML 正文段落、幻灯部件或工作表部件行与单元格。表格值按缓存，不计算公式，不覆盖图片、批注、版式及全部结构。 |
| PDF | 实际 PDF 逐页取文本，物理页与提取行均从 1 起算。依次尝试已有 PyMuPDF、Poppler 的 pdftotext、pypdf，后端不可用才切换。可在独立环境选装 PyPI 的 pypdf 或 PyMuPDF，或使用已有 Poppler。实测 PyMuPDF 1.27.2 与 pypdf 6.14.2 读取合成文本页并标记无文本页。pdftotext 未在本地测试。用同一后端和版本重放，版本见 reader（外部命令版本另记）。 |

空目录、格式不支持、损坏、加密、无文本页和权限问题见清单的 state、warnings、next。排除区和控制文件不计入可检索范围。提取成功也可能漏掉图形、断词和多栏；不自动 OCR。需要时在授权内渲染对照原页，记录页码、工具与读回结果，派生件另列，不冒充原句。工具缺失则保留未覆盖范围。对变更或补料另建快照，重新检查编号、来源、版本和结论。维护时先用新目录运行两个演示，比较原句坐标、comparison.json 与恢复状态。任何实际资料的输出都可能含原文和元数据，按原权限保管。
