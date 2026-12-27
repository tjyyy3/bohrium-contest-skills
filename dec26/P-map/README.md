# 让论文里的每条关系都能回到原句

**Paper Evidence Map 1.0**　适用于已有段落标识的多篇论文。Agent 读原文、判断关系和可比性，本地脚本把简短标注变成一张可复查的图。最有用的两个入口是按**本篇用词**查证据，以及按**已确认的概念**跨篇查结论。

## 两分钟演示

在含 `kg.py` 的目录运行。Python 3.9+，仅用标准库，免安装、可离线。Windows 可用 `py -3` 替换 `python`。输出目录自选，每次 build 更新其中的两个 JSON 文件。`demo/` 是原创合成的两份计时记录，所有名称、数值与冲突均为演示设计。

~~~sh
python -B kg.py scan demo --pairs
python -B kg.py build demo demo/notes.json run
python -B kg.py check demo run
python -B kg.py ask run term=PG source=R --brief
python -B kg.py ask run term=delay --brief
python -B kg.py ask run subject=gate kind=direct predicate=reduces cross=true --brief
python -B kg.py trace demo run e2
~~~

**示例输出节选**（合成输入，省略较长的说明）

~~~text
e2 gate --reduces--> mean (direct, affirmed) [L:p2] On trace T at 2 Hz, PG reduced delay (mean time per accepted tick) from 9 ms to 6 ms.
e3 gate --reduces--> mean (direct, negated) [L:p3] At 2 Hz on trace T, PG did not reduce delay (mean time per accepted tick) in the same run.
e6 gate --reduces--> p95 (direct, affirmed) [R:p2] In S at 5 Hz, pulse gate reduced delay (95th percentile per batch) from 14 ms to 8 ms.
~~~

| 想核对什么 | 合成示例读法 |
|---|---|
| 缩写 PG | `scan demo --pairs` 找到 L:p1 的 Pulse Gate 和 R:p1 的 Phase Grid。`term=PG source=R` 仅有 e7，属推测。再加 `kind=direct` 无命中。 |
| delay 是同一个指标吗 | `term=delay` 返回 mean、p95 和 unspecified，依次对应按滴答的均值、批次分位数和定义不明。 |
| 同一规则能否跨篇下结论 | 跨篇查询取回 e2、e3、e6。L 同一次试验的两条陈述互斥，R 的条件与口径不同，不能据此排名。 |
| 有无直接优劣比较 | `python -B kg.py ask run subject=grid predicate=outperforms object=gate --brief` 没有命中。另查 R:p3 原文明说未比较。 |
| 这句话从哪来 | `trace demo run e2` 按 L 和 p2 重新读 `material.json`，检查字符区间 `[0,85)` 并打印引文及整段。把 e2 换成 gate 可查看合并双方。 |

去掉 `--brief` 看完整 JSON。直接打开 `run/graph.json` 可改编查询，`run/result.json` 为按案例组织的结构化结果。演示的 5 个查询依序命中 3、5、4、0、0 条边。这里有意安排了空结果。

## 换成自己的论文

1. 为每个案例使用单独目录。读 `case.json`、问题、材料说明和每篇原文件。至少保留 `case_id`、`output_contract` 和有逐段来源的正文。最简段落例见 `demo/material.json`。建议提供 `corpus-manifest.json`，其中 `sources` 按 `source_id` 给出 DOI、作者、许可、哈希、`material_file` 等已有信息。脚本保留清单元数据，不验证出版许可或哈希真伪。
2. 执行 `python -B kg.py scan INPUT --limit 20`，再用 `scan INPUT 术语 --full`、`scan INPUT 来源:段号 --full`。检索词取并集。`--pairs` 仅提示跨来源的括号缩写及附近文字，`!` 提示可能的否定或转述。两者都不代替阅读全文。
3. 参照 [SKILL.md](SKILL.md) 和 [短标注示例](demo/notes.json) 在工作目录写一份 notes。原句和位置由脚本读取。只记录实际实体、关系、必要限定、对齐判断、查询和边界。键值均为 UTF-8 JSON。建议先在每篇取一条主张验证，再补全覆盖。
4. 执行 `python -B kg.py build INPUT NOTES.json OUT`、`python -B kg.py check INPUT OUT`。按问题核对 `OUT/result.json`、`OUT/graph.json`。用 `ask OUT 键=值 --brief`、`trace INPUT OUT ID` 审阅。修订 notes 后重新 build 和 check，保留稳定的局部 ID 与旧概念在合并左侧，将实质变更写入 `changes`。段落只换顺序仍按双 ID 定位，作者、篇目、章节或已引原句变化应重审后重建。

### 输入边界

按文件名定位 `material.json`、`primary-material.json`、`secondary-material.json` 与清单声明的同目录树 JSON。支持 `paragraphs` 数组、`documents/papers` 下的分段、以来源和段号为键的映射、部分 `case.json` 内嵌材料。常见字段如 `source_id/paper_id/doc_id`、`paragraph_id/jats_paragraph_id/pid`、`text/content/linearized_text`。以汇总索引为先，同篇同段异文会报警。单篇可由清单文件名关联。标识缺失时回查原文件，不能凭顺序补 ID。主、次论文即使段号相同也分开。标识含冒号或不唯一时用双元素数组。

### 图和查询约定

| 记录 | 含义 |
|---|---|
| `nodes` | `id/type/label/aliases/evidence`。类型按原任务，如研究者、材料、方法、任务、指标、发现。局部 ID 每篇独立，原名与别名须能在所引段落找到。同词形只提示复核。 |
| `edges` | `subject → predicate → object`，如方法使用材料、方法优于基线、研究报告结果。主宾须是证据篇内已声明的局部 ID，合并后保留 `local_ids`。`kind/strength/polarity` 分别描述出处、支持方式与极性，`qualifiers` 放条件、统计量、值与单位。 |
| 证据 | `source_id/paragraph_id/file/section/quote/start/end`。从原字符串取半开区间，按 Unicode 字符计数。用唯一短语和邻近实体、限定词取句。`also` 只补充同篇上下文。 |
| `alignment/conflicts` | 每项含两端、判定、理由和双方证据。前者比较局部节点，后者比较边。相同三元组一正一负时要求比较。不同数值、不同谓词和不同基线仍须阅读者检查。 |
| `queries` | 多个过滤条件取交集。`subject/object/node/id/predicate/kind/polarity` 用规范键或精确值，`id` 指边。`term` 在局部声明中忽略大小写和连续空白，`source` 限篇，`contains` 查主引文，`cross=true` 要求至少一端为多篇共用节点。是否确实命中多篇看返回的 `sources`。输出含候选、子图 ID、命中边与证据、相关冲突和不确定性。 |
| `uncertainty/change_records` | 已查范围内的材料边界、待接管问题、实际构建与查询计数、作者修订。`success` 表示结构检查范围内完成，仍可有科研不确定性。`partial` 须复核，`unable_to_determine` 表示无可用节点。 |

证据码示例有 `direct-`（直接否定）、`cited+`（引述肯定）、`review?`（综述未定）。`author` 属解释，`hypothesis` 属推测。强度是证据来源类别，不能解读为概率。限定对象除 `also/note/subject_text/object_text` 外，所有值都必须是原文字符串或其列表。限定值请选完整表达式，保留正负号、小数、区间和单位。程序拦截常见数值截断，仍需逐项核对测量定义、科学计数法与换算。

### 适应实际输出合约

脚本可展开外层 `result.json`，读取 `required_fields/required/fields/properties`、字段列表或直接键名。`entities/relations/query_results/alignment_decisions/knowledge_graph` 分别对应 `nodes/edges/queries/alignment/graph`。若要求回答，先读查询结果，在标注中提供 `answer`。例如需要 `findings` 内含子图和证据，外加本地化状态，可在 notes 顶层增加以下内容并按实际合约调整。

~~~json
{
  "fields": {"findings": {"network": "$graph", "lookups": "$queries", "support": "$evidence"}},
  "status_map": {"success": "成功", "partial": "部分完成", "unable_to_determine": "无法判断"}
}
~~~

`$evidence` 按节点和边 ID 索引。`$graph` 含节点、边、对齐和冲突。可直接用 `$nodes`、`$edges`、`$alignment`、`$conflicts` 等。默认保留 `case_id/status/status_reason/sources/uncertainty/change_records`。若要求不同内层结构、特殊单位或严格的字段集合，在工作目录做案例专用投影并再次核验。`check` 复查顶层必需键、标准投影、端点、清单元数据、章节、逐字引文及查询重放，无法替代完整 JSON Schema 或科研语义审查。

### 出错时

- 缺材料、JSON 解析错误、仅有 PDF 分别看 `missing_material/parse_failure/unsupported_format`。需要可靠的文字和原始定位后才能恢复。无图像或补充数据时明确证据边界。检查 XML 上下标须回原出版文本，脚本不做 OCR。
- `rejected_node/rejected_edge` 会保留其他有效记录。查看具体 ID，缩短或加长锚点以唯一命中，核对大小写、原单位、前后文。跨句、代词或否定误报先核原文，确有依据才写 `note`。不要把提示词检测当作语义证明。
- `unresolved_alias` 要求对齐判断。`check_conditions_for_opposite_claims` 要求核对条件。若仍无法判定，记录原因并保留双方。`missing_contract_fields` 回实际合约补齐，空命中不得变成否定结论。build 会保存阶段结果，check 对未完成状态返回非零。
- 维护时先在独立目录复跑演示，再检查自己的字段映射、原段和查询。导出图含原文短引，分享前另核资料授权。脚本、说明和合成示例随本目录一同维护，无网络服务依赖。
