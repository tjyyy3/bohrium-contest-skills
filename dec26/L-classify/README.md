# Research Shelf · 研究资料库分类与修复

一批文件，一份可查到原件的清单。原树只读，整理在新树中完成。收件人可以按别名找回材料，点清一个作品有几个实体，再按原相对路径恢复副本。适用于本地科研库盘点、移交和增量修复。版本 1.0。

## 一条命令看效果

把这个目录命名为 `L-classify`，在它的上层目录运行。`try-shelf` 必须是尚不存在的练习目录。

~~~sh
python -B L-classify/demo.py try-shelf
~~~

示例输出节选（原创合成输入）

~~~json
{
  "synthetic_files": 11,
  "first": {"created": 10, "linked": 1},
  "review": 2,
  "alias_hits_before_after": [0, 1],
  "rerun": {"linked": 1, "reused": 10},
  "reextracted": 0,
  "restored_and_verified": 11,
  "trial_rollback": {"withdrawn": 10}
}
~~~

打开 `try-shelf/reviewed/files.csv` 和 `reviewed/library/`。三份同名 final.txt 分属预印、发表与修订，异名同字节副本只留一个存储实体。`ambiguous.txt` 里两个 DOI、两个版本互相矛盾，留空并送审。`demo.json` 有同一输入的文件名规则对照。演示只撤回新建的 trial 中未改动的副本，保留 reviewed 和 restored。

~~~sh
python -B L-classify/shelf.py find try-shelf/reviewed green-7 --field alias
python -B L-classify/shelf.py find try-shelf/reviewed final.txt
python -B L-classify/shelf.py find try-shelf/reviewed satellite --work try-shelf/work
python -B L-classify/shelf.py verify try-shelf/input try-shelf/reviewed
~~~

第一条应命中 `press/final.txt`，证据为 `lab/README.md` 第 2 行。第二条返回全部三处，不能只取第一个。第三条会同时查缓存文本。原文缺失时不把零命中解读为不存在。

## 换成自己的材料

仅用 Python 3.10+ 标准库即可处理文本及常用 OOXML。本地实测 Python 3.12.2。复制整个目录即可使用。在已有的隔离环境中若需 PDF，可使用来自 PyPI 的 `pypdf`（测试版 6.14.2，可用 `python -m pip install pypdf==6.14.2`）。找不到它时尝试环境 PATH 中的 Poppler `pdftotext`，该分支未在本机实测。运行本身不下载、不联网、不调用模型。用 `inspect` 查看本机读法，`build --help` 看选项。所有词表、脚本、合成示例均随包提供。

设 `incoming` 只包含本轮获准材料，`shelf-out` 是专用输出，`shelf-work` 是私有缓存。三者不得相互包含。执行前读工单中的权限和交付要求。

~~~sh
python -B L-classify/shelf.py build incoming shelf-out --work shelf-work --plan
python -B L-classify/shelf.py build incoming shelf-out --work shelf-work
python -B L-classify/shelf.py verify incoming shelf-out
~~~

第一步写清单和拟定路径，不复制。核准后第二步才落盘。可直接执行已授权的第二步。复跑保留同一批次 ID、参数和缓存，变化的内容按哈希重新提取。换工具、补授权或纠正解析后可加 `--refresh`。目录、命名规则大改时先用新输出，旧副本不会被自动清掉。每次 build 都会更新受管报告和 result.json，先保留自写的答案与补丁。

| 需要 | 操作 |
|---|---|
| 禁读一个原件或子树 | 预先加 `--hold 子目录/相对路径`，可重复。仅登记目录项，不读内容。已有禁止列目录的限制时，选择更窄的输入根。 |
| 工单、台账只作控制件 | 逐个加 `--exclude 相对路径`。`--case incoming/case.json` 读取原 case_id 与输出要求并自动排除此文件。若台账本身也要整理则不排除。 |
| 补外部字段或别名 | 加 `--catalog mapping.tsv`，可重复。表在输入根以外时，verify 也要带相同的 --catalog 参数，按文件名和完整哈希验证。支持 UTF-8 CSV、TSV、JSON 数组、JSONL。列名别称见 rules.json 的 fields，例 `相对路径`、`文献编号`、`别名`、`出版年`、`期刊名`。别名可分号分隔。路径相对输入根。优先按明确路径，单文件名须唯一。有哈希就交叉检查。无路径用完整 SHA-256 或唯一原文 ID。多匹配、失配与矛盾保留在 decisions.json 或 review.jsonl。 |
| 按课题组约定改规则 | 将 rules.json 复制到工作区，修改后加 `--rules 本地文件`。fields 的别称用竖线分隔。roles 设目录名，role_aliases 加类型同义词。topics 中设 tag 与 aliases。例 `{"tag":"method/radar","aliases":["雷达","radar"]}`。exclusive_tags 是互斥标签数组的数组，只有业务明确互斥才设置。 |
| 定制路径 | folder 和 name 支持 `{role}`、`{year}`、`{author}`、`{title}`、`{id}`、`{doi}`、`{journal}`、`{tag}`、`{stem}`。默认 `library/类型/年份/作者-年-标题--哈希前12位.原后缀`。缺失用 anon、undated、DOI 或源文件干名。替换非法字符、设备名并按 UTF-8 字节截短。`hash_suffix` 设为 `collision` 时仅批内同路径冲突加后缀。已存在的异内容目标始终保留并报错。 |
| 精确控制某一件 | `--edits shelf-work/edits.json`。先看 `peek shelf-out 2 4 --work shelf-work --count 8`。下例就是演示中实际生成的补丁，普通材料勿照抄其中哈希。 |

~~~json
[
  {
    "path": "press/final.txt",
    "sha256": "c7c81bf0c5153bd400d2581f12d130de9bda610db202456294f5b4905a2e9b1f",
    "source": "lab/README.md",
    "source_sha256": "ad125dc34c85bf64d541bf5cc50d9126cc958440ebb8217de865a723acb42f0d",
    "at": "L2",
    "quote": "Alias for press/final.txt: green-7",
    "reason": "Explicit alias mapping in the curation note",
    "set": {
      "aliases": [
        "green-7"
      ]
    }
  }
]
~~~

单文件纠正省略 source 与 source_sha256。引用控制文件另加 `--witness 其相对路径`，只允许明确排除的控制件。at 使用提取结果里的原始定位。quote 是该行清理连续空白后的原句或子串，最多 225 字。set 可指定 title、author、year、journal、doi、version、id、role、aliases、tags、folder、name 等。用证据中的值，DOI 小写。role 取 rules.json 中角色键。人工角色与标签仍需人核实，脚本检查证据定位与格式，不能判明语义真伪。过期哈希、错误位置和非法值拒绝整条。`decisions.json` 记录前值与后值。去掉补丁在新输出中重建即可还原规则判断。

## 看清证据和状态

| 入口 | 读法 |
|---|---|
| inventory.json | 目录可列状态、相对路径、文件模式、大小、读取结果和完整哈希。系统模式不能替代许可证和工单授权。 |
| catalog.jsonl / files.csv | 前者为逐路径原始记录，后者为表格视图。row 从 1 起。metadata、role、tags 对应 evidence 中的 at、quote、rule 与可选 source。空串和 missing 表示没有可靠值，candidates 为候选。CSV 对公式前缀加显示保护，程序读 JSONL。 |
| index.json / review.jsonl | 索引保存归一检索词到行号与命中字段的映射。复核队列列出冲突、异常和建议动作。别名碰撞另看 audit.json 的 ambiguous_keys。 |
| actions.jsonl / delta.json | 前者追加原路径、目标、哈希和动作。created 已复制，linked 共用实体，reused 已验存量，skipped 跳过，planned 仅计划。后者记录最近两批增删变化和待核旧副本。 |
| audit.json / result.json | 分别为本次运行摘要和交付结果。partial 要逐条看原因。结构化案例的初稿保留 pending，按 SKILL.md 完成原合约。verification.json 核查覆盖、字节、索引、关联及证据键。 |

## 检索、恢复与撤回

以下命令继续使用一开始的合成目录。`--field` 可取 path、name、id、alias、doi、title、author、tag、role 等。默认 NFKC、忽略大小写的精确匹配。`--contains` 开启字段子串。可加 `--role article` 或 `--tag method/remote-sensing`。按原始路径计命中，按 sha256 计实体。批量查询将 1 至 100 条请求写成 JSON 数组，每个元素含 id、query，可加 field、contains、text、role、tag、limit。text 需要 --work，和 field 分开用。默认每问最多返回 12 条，检查 total 和 truncated。

~~~sh
python -B L-classify/shelf.py reindex try-shelf/reviewed
python -B L-classify/shelf.py recover try-shelf/input try-shelf/reviewed --path press/final.txt
python -B L-classify/shelf.py recover try-shelf/input try-shelf/reviewed --restore-to try-shelf/rebuilt
python -B L-classify/shelf.py undo try-shelf/reviewed
~~~

reindex 只重建本工具的索引。recover 补已登记但缺失的副本，首选原件，必要时查同哈希可用来源。加 --restore-to 按原路径还原到另一棵树，省略 --path 处理所有可复制项。检查 recovery.json 与 actions.jsonl。已有不同字节永不覆盖。恢复范围为文件字节和原相对路径，不还原 ACL、时间戳、空目录及跳过项。undo 默认预演，明确确认才加 --apply。仅撤回日志标为本工具创建且当前哈希一致的整理副本，保留改动、外来文件、报告和原件。操作后再验证，撤回后重新构建。

方法、限制与维护见 [METHODS.md](METHODS.md)。参赛交接说明见 [SUBMISSION.md](SUBMISSION.md)。
