# writing-boundary-switch — 使用说明

科研写作多轮任务中，先判定「本轮授权对象 / 版本 / 动作 / 交付范围」，再决定改稿、仅判断、原样引用、忠实翻译或切换版本。同一轮要求多个交付件时逐个判定、分别交付；只有某个交付件的对象、版本或用途不唯一时先澄清。

## 目录
- `SKILL.md`：入口与决策规则（官方 DSH 加载的技能主文件）。
- `scripts/scope_check.py`：启发式辅助，列出动作线索、版本、范围词与歧义信号，**不替你决定，也不改文本**。
- `validate_output.py`：本地 `result.json` 结构检查。
- `references/boundary-checklist.md`：交付前逐条边界清单（可打印/复用）。
- `examples/`：最小调用示例（示意，非正式案例结果）。
- `tests/run_self_tests.py`：自测（公开示例 + 对抗夹具）。

## 安装与依赖
纯 Python 3 标准库，无网络、无第三方依赖。把整个包作为 Skill 安装（`/skills/weekly-skill`）即可；也可直接读取 `SKILL.md`。

## 最小调用示例（示例数据，非正式评测结果）
输入 `examples/minimal_case.json`（节选）：

```json
{
  "case_id": "DEMO-1",
  "task": "请把上一轮清理过的那版翻译成英文。",
  "materials": [
    {"id": "source-p01", "role": "source", "version": "P01", "readonly": true},
    {"id": "author-note", "role": "author_opinion", "readonly": true}
  ]
}
```

辅助信号（仅参考）：

```bash
python -B scripts/scope_check.py examples/minimal_case.json
```

输出示例已标明为示例 `examples/expected_result.json`（自然文本任务可只保留 `result.text`）：

```json
{
  "case_id": "DEMO-1",
  "result": {"action": "translate_faithful", "target_version": "v2", "text": "（忠实英文译文全文）"},
  "evidence": [{"material_id": "draft-v2", "supports": "译文逐句对应指定的 draft-v2 全文"}],
  "status": {"code": "success", "reason": ""},
  "uncertainties": []
}
```

校验：

```bash
python -B validate_output.py examples/expected_result.json --case examples/minimal_case.json
```

> 示例中的译文/结论是占位示意，不得当作真实评测输出或已确认的科学内容。

## 复用到新案例
1. 替换 `/input/case.json`、`/input/task.md` 与材料；不要改 `SKILL.md` 的边界规则。
2. 对**每个交付件**分别按 `SKILL.md` 的判定表选择唯一动作（一轮可要求多份材料，各自判定）；核对对象、版本、范围；某个交付件的对象、版本或用途不唯一时只问一个澄清问题。
3. 交付后按 `references/boundary-checklist.md` 自查，并把真实材料 id/短引用写入 `evidence`。

## 限制
- `scope_check.py` 是关键词启发式，可能漏报/误报；不得用它替代 `SKILL.md` 的语义判断。
- 不联网、不访问库外文件、不编造引用或未读材料；材料冲突/缺失写入 `uncertainties`。
