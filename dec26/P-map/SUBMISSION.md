# 按原句复查跨论文关系

## 好任务

查到两篇都写了同一缩写，并不能确定它们研究的是同一个对象。即便方法相同，样本、分母或统计量也会改变结论。科研读者需要从“哪篇支持这句话”走到当时的条件、反例和原句，进而判断哪些结果能放在一起。

## 好作品

[Skill](SKILL.md) 让阅读者依据真实材料声明局部对象、关系和少量原文锚点。[本地工具](kg.py) 从原段截取短引，校验两端所属论文，按显式理由合并概念。它同时保留来源内的名称、肯定或否定、观测或转述、限定条件及冲突。查原词时只沿局部名称取边，查规范概念时可跨篇取边。

运行 `python -B kg.py build demo demo/notes.json run` 后，用 `python -B kg.py ask run term=PG source=R --brief` 查缩写，用 `python -B kg.py trace demo run e2` 回到原句。输入、字段映射、适用限制和自查见 [README](README.md)。真实案例使用自己的材料和新标注，按原合约输出 `result.json`，另存可复查的 `graph.json`。

## 好效果

**本地合成示例实测**。在同一组 7 段文字上，按段号单独做键只有 4 个不同值。双 ID 保留了全部 7 个定位。运行 `python -B kg.py scan demo "reduce delay" "reduced delay"` 做词面检索，得到 L:p2、L:p3、R:p2、R:p3，包含否定和推测。

针对“同一门控规则有哪些直接的延迟报告”，执行 `python -B kg.py ask run subject=gate predicate=reduces kind=direct cross=true --brief`。命中 e2、e3、e6，保留同一次试验的正反说法，另列仿真的分位数。R:p3 描述同名缩写下另一方法的推测，仍可通过 `term=PG source=R` 查到。按 `term=delay` 还能区分均值、分位数和统计口径不明的陈述。

示例共 8 个节点、7 条边、5 个可重放查询，其中两个无匹配。`check` 从源文件核验短引并重放查询。这个对照展示词面检索与经过阅读标注的图查询的区别。语义判断仍需阅读者承担，未测基础 Agent、正式案例、模型耗时或平台分数。
