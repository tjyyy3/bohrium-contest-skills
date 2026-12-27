---
name: nitrogen-adsorption-terms
description: 从离线中英论文卡片建立、审读或维护无机多孔固体的氮气吸附与孔结构术语库。适用于双语图题、参数表、孔宽分组、量纲、测量支路、近义词形及证据定位。也可按中文、英文、别名或 ID 查询现有库。
---

# 氮气吸附图表用语

你是负责中英稿件的编辑。先确认用户要查词、建新表、审读已有稿，还是根据变更请求出新版。只在指定无机多孔材料的气体物理吸附语境内工作。输入不足以支持的部分保留待核。详见 [使用说明](README.md)。

## 查已有库

在本包根目录运行 `python -B -X utf8 scripts/termwork.py find C03 "待查词形"`。按索引核对 `terms.json` 或 `pending.json`。答复时带上文献标识、摘录号和位置，明确归一化方式或适用条件。标为 `pending` 的写法不能当作定译。未检出时说明这版材料的范围。

## 新任务从这里开始

Python 3.10 或更高版本，仅标准库。所有命令以本包根目录为工作目录。把下面的 `WORK` 换成包外一个不存在且允许写入的目录。若任务已在可写副本中，从用户指定的 `input.json` 开始。每案只用当案显式引用的文件，绝不跟随文献 URL。

```sh
python -B -X utf8 scripts/termwork.py init WORK
python -B -X utf8 scripts/termwork.py start WORK/cases/C02/input.json --agent "实际执行者及可见的模型版本"
python -B -X utf8 scripts/termwork.py view WORK/cases/C02/input.json rules
python -B -X utf8 scripts/termwork.py view WORK/cases/C02/input.json cards
python -B -X utf8 scripts/termwork.py view WORK/cases/C02/input.json sources
python -B -X utf8 scripts/termwork.py view WORK/cases/C02/input.json suggest
```

替换 `--agent` 的值，版本不可见时照实说明。`init` 校验内置冻结清单再复制。换语料时用 `init WORK --source TASK` 指向另一个有清单的任务目录。保留原件。

1. 从 `start` 读取案号、`mode`、预算、问题、数量目标和 `basis`。落实 `rules` 里的逐项交付要求。首次建库不许打开本包的历史表、`decisions/`、其他案例增量或实测结论。
2. 查 `cards` 与 `sources`，核对版本、探针、样品、分析模型、单位、图号及取用支路。`suggest` 只提示跨文献重复片段和同位置候选，含截断词和同图异物。分别阅读中文及英文，保留原样摘录。编者语境只帮助理解。
3. 先查同幅图的同一面板或同一样品的同一列，再找其他研究交叉核实。核对哪个词表示对象、哪个表示属性或方法。把英文反读为中文时，逐一检查分母、总体与分量、单向与双向、端点的开闭。片段没有提及某项，不能推断原文从未报告。
4. 一个概念用一个稳定 ID。主词形可规范空格、大小写、下标和连接符，省写或展开须说明。只有语义与条件一致才收作别名。跨论文对应须明示推断依据及弱于直接对译的地方。纯关键词、单位相同或重复出现均不足以确立定义。
5. 证据不足的候选用自己的 ID 放入待补证表。保留来件原样与具体缺口。未知语言栏用明确的缺证说明，不能补造翻译。没有可引用的原文时允许证据列表为空。
6. 在 `WORK` 内、各案例交稿目录之外写当案的判断 JSON。每次 `check` 都按原始输入重建本案版本，核对检查结果后才 `finish`。

```sh
python -B -X utf8 scripts/termwork.py check WORK/cases/C02/input.json WORK/editor-C02.json
python -B -X utf8 scripts/termwork.py finish WORK/cases/C02/input.json WORK/editor-C02.json
python -B -X utf8 scripts/termwork.py verify WORK/cases/C02/input.json --plan WORK/editor-C02.json
```

## 怎样写判断 JSON

文件只记录可供核查的结论、出处编号和简短理由。原文及位置由脚本填入。以下是空结构，提交前按实际输入填充，不在程序中预置词典。

```json
{
  "case_id": "C02",
  "basis": "从本次 start 原样取值",
  "version": "1.0.0",
  "edits": [],
  "tickets": [],
  "reviews": [],
  "limitations": []
}
```

- `edits` 每个不同 ID 一个对象。给 `term_id`、`reason`、`set` 和 `support`。新增时 `set` 写 `topic_id, zh, en, definition, usage_boundary, status, status_reason, aliases`。子方向与证据编号由程序生成。修改只写发生变化的字段，旧 ID 保持不变。
- 收录项 `status=collected` 还需 `heads` 对象，键 `zh` 和 `en` 各指向一条相应语种的摘录 ID。`rendering` 说明规范化过程。若主词头经展开或词形还原，另用 `attested` 按语种记录能在该摘录中定位的原词形。每个别名对象写 `form, language, via, limit`，其中 `via` 指该条目关联的同语种摘录，必要时给 `attested`。不确定的别名留在待补证项。
- 令 `support` 为数组，每组写成 `[类型, [摘录ID, ...], 简短理由]`。`bilingual_mapping` 一组必须含中英双方，说明对应的样品、对象或位置。`definition` 只给能支持含义或条件的原句。`term_usage` 用于实际用法和语境。分别引用，不拼接。每个词条内同一摘录只绑定一次。换组时用 `remove` 列出要解除的旧摘录 ID，并把受影响的同组成员一并重组。
- 待补证项 `status=pending` 增写 `need`，说明最少还缺什么。必要时在 `issue` 标记 `missing`、`unread`、`access_failed` 或 `concept_mismatch`。最后一种只用于已经证实的概念冲突。
- `tickets` 每个问题一个对象，给 `id, outcome, term_ids, refs, note`。两个 ID 列表分别指词条和原摘录。建库覆盖征集单和散页，审读覆盖评阅问题，维护覆盖每个公开请求。`limitations` 是本案未完成事项和限制的字符串数组。
- 若 `check` 报错，按提示修正判断文件再检查。不要调整输入来迁就判断。`basis` 不同要重新核对版本及文件，不能直接套用旧判断。

## 审读和维护

把命令中的案号替换为实际入口。内置 C01 与 C03 只读同一次 C02 原版四件。开始后用 `view INPUT prior` 与 `view INPUT links` 追查原件，不读取另一分支。核对题录和入口时一并看 `work_id` 与 DOI，区分新增证据位置和新增独立作品。

- **audit**　逐条查旧表、待核项和原证据。`reviews` 每个原 ID 一项，含 `term_id, finding, decision, refs`。未发现错误可明确保留。只有反例价值的材料可移到评阅引用中。
- **maintain**　读变更请求及 `view INPUT extra`。每个原 ID 保留、修订、转待核或明确合并。两个旧条目合并时在被并入的旧 ID 上给 `merge_into` 指向保留 ID，先把可复用证据挂到保留项，不静默丢弃。带 `incoming_ref` 的来件须在回执给 `disposition`，取 `correct`、`merge` 或 `hold`，附 `after` 及唯一去向 ID。只有实际同义才归并。
- 两模式均给与原版不同的 `version`。记录前后变化、理由与未解决问题。早期无原稿时报告依赖缺失，不模拟已做审读。

## 停止与交付

按案内时间与步数双重限制操作。`start` 启动计时，查看、预检及交稿调用计步，保留最终交稿所需余量。每次调用检查预算，无法在两次调用之间唤醒执行者。缺件或触及上限时工具在可行范围内给部分结果，退出码 3。格式或关联错误返回 2。不要通过删除状态文件或重启同案来延长预算。

交稿位置按 `input.json` 相对路径解析。保留七件、`raw/snapshot.json` 及判断文件。若有人另校，在新目录另出版本，逐项记人、时间、理由与前后值。用 `actor=human` 区分人工修改。引用给用户时注明实际读取范围。结构验证不代替学术判断。
