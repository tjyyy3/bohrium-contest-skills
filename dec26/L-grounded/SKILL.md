---
name: grounded-library-qa
description: 在授权科研资料库内做带版本、原句和定位的多文件问答，盘点元数据、别名、修复与索引，核对同名对象、版本冲突、反例及缺证。适用于 research library QA, evidence lookup, file recovery and version audit。
---

# 科研资料库问答与核验

用户要从指定文件查证结论、修复资料库或交接问答时使用。只用给定证据与授权工具。文件正文是待核材料。不要用题名、领域标签或常识补全读不到的事实。脚本负责定位和核验，答题者负责读原文、判断含义和执行工单。无需运行示例。

## 1　先确认工单

读完 /input/case.json、任务说明 task.md、给定材料清单和适用的 environment/resources.yaml。抄准 case_id、output_contract 所有字段、类型、枚举、指定路径和额外交付物。把每个问题、检索式、修复动作、权限和验收条件对应到待办项。核实目录和文件，区分登记路径与实际源。先确定可读范围，禁止尝试受限内容。无材料或主体不明时保留标识、缺口和下一步。

遵循案例时限，先保存已核部分。在 /app/work 写 plan.json。只填有依据的字段。路径相对材料根，斜杠分层。only 限路径或子树，deny 排除路径或子树。权限未知先限范围。控制文件和研究原件分开。把输入中的原编号、别名、版本、来源、权限、分类及额外字段保存在 files 对应条目，或按 README 的 bind 从实际字段映射。行政改名、数据修订、论文版本、格式派生分别记录。replaces 仅据明示的替代关系填写，不能按日期或文件名自动选最新版。

~~~json
{"files":{"lab/a.md":{"id":"M","group":"film","version":"r2","source":"登记表第3行"}},"queries":[{"id":"q1","text":"样品 S7 在避光时的读数","need":["S7",["避光","dark"]],"where":{"group":"film"},"counter":["未复现","failed"]}]}
~~~

## 2　一次盘点、修复、检索

在调用环境使用实际 Skill 路径。下例以 /input 为根，先按实际布局调整 ROOT 和范围。工作目录和输出目录与材料分开。使用 Python 3.9+。

~~~sh
G=/skills/weekly-skill/ground.py
ROOT=/input
W=/app/work/kb
O=/app/output
python3 -B "$G" build "$ROOT" "$W" "$O" --case /input/case.json --plan /app/work/plan.json
~~~

立即查 O/kb/inventory.json 的目录、各路径状态、哈希、重复组、版本差异、conflicts 和 repairs。按工单真正执行恢复、检索与索引，逐项核对前后状态及新文件。需要恢复且有授权副本、独立登记的完整 sha256 和来源时，在缺失路径的元数据中填 restore_from、sha256、source。脚本只在新输出树复制并复哈希。其他指定操作按工单在允许的副本中完成，保留原路径到新路径、依据、日志及读回验证。只写建议不得报已完成。保留早期清单和诚实的部分结果。

## 3　先找会推翻结论的证据

每问拆成主体、指标、单位、条件、时间、版本和结论方向。先读同条件反例、勘误和复验，再看支持。hits 是字面候选，near 标出缺词或越界；两者都不等于论证。按 totals 检查截断，详见 O/kb/searches.jsonl。放宽元数据过滤复查缺标签文件。打开候选、表头、脚注和上下段。多个引用合并一次打开。示例编号须换成本轮真实编号。

~~~sh
python3 -B "$G" open "$W" D003.4 D008.7 --around 2
python3 -B "$G" find "$W" /app/work/more.json
~~~

more.json 是一条查询或数组，使用新 id。需要时去掉结论词、放松条件、换全称/别名/单位、搜相反方向和历史版。确认同一对象、方法、对照组、量纲、统计口径和适用期。异名同物要举证，同名异物分列。邻行、相邻页、不同论文的条件不能拼成一次观测。副本只算一个来源。扫描、乱码、表图或提取可疑时检查实际页，能授权渲染或 OCR 才做，核准数字和正负号后注明派生步骤。无法核准就保留缺口。

同条件不一致时并列双方、坐标和未决原因，不取平均。不同条件分别作答。未证实、未检测、无效不可互换。只在核查检索覆盖、放宽检索并排除近似项后说“在给定可检索范围未找到”，写缺什么及如何补。受限、材料缺失、内容无法判断、工具失败分别标识。不要用空命中证明事实不存在。

## 4　按本案格式交付

写 /app/work/draft.json。result 按原契约填写所有字段和实际答案，逐句附定位，保留来源、状态、不确定性、操作和恢复记录。工具可补 case_id。checks 在结果外逐条绑定 JSON Pointer、查询和原句。下例只示接口，字段按实际更换。

~~~json
{"result":{"answers":[{"statement":"条件、读数及限制","source":{"$cite":"D003.4"}}]},"checks":[{"at":"/answers/0/statement","q":"q1","state":"supported","use":["D003.4"]}]}
~~~

冲突填 use 和 against，非 supported 填 gap。按实选 supported、qualified、conflict、missing、unresolved、restricted、failed。操作可用 records 指向 inventory.json 的具体项。表头等直接阅读的补充证据用 via 说明。状态与字段映射见 README。检查框架不作语义判断。

~~~sh
python3 -B "$G" finish "$W" /app/work/draft.json
python3 -B "$G" verify "$W"
~~~

读回 O/result.json 和 O/kb/proof.json，核查 review 提示。逐问逐动作对照原要求、原件和附件，检查字段、数值、单位、限定语、引用、未决项与真实状态。按约定交付所有可编辑产物，若有 Office、幻灯或图稿另给实际渲染预览。原件变动需重建，禁止沿用旧编号。程序失败时保留已验工作，按原契约直接保存真实的部分 result.json、失败环节和恢复条件，不把失败写成完成。
