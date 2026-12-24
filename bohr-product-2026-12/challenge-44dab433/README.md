# redundant-defense-pruner

科研写作 Skill：对照研究记录与编辑要求，清理中英文稿件中的无据疑虑、句内/跨句先扩大再否认、反复空泛退让与堆叠元话语，同时严格保留数值、统计不确定性、比较对象、阴性结果、真实设计边界、测量/适用域限制、引文、忠实译文与锁定文本。

## 安装与调用
1. 将本目录作为 Skill 安装（评测环境中安装至 `/skills/weekly-skill`，入口为 `SKILL.md`）。
2. 执行时按 `SKILL.md` 读取 `/input/case.json` 与 `/input/materials/` 下的实际材料，不硬编码案例内容。
3. 典型 CLI 工作流：
   ```bash
   # 1) 候选防御句与受保护科学边界预扫（只读提示，不改稿；路径按 /input/case.json 的 materials 动态解析）
   python3 -B -X utf8 /skills/weekly-skill/scripts/lint_defensive.py /input/materials/original.txt \
     --evidence /input/materials/evidence.md \
     --json /app/work/lint_report.json

   # 2) 修订完成后执行保真与 span 级改动审计
   python3 -B -X utf8 /skills/weekly-skill/scripts/audit_revision.py \
     --original /input/materials/original.txt \
     --draft /app/work/draft.json \
     --evidence /input/materials/evidence.md \
     --out /app/work/audit_report.json

   # 3) 按输出契约组装最终结果
   python3 -B -X utf8 /skills/weekly-skill/scripts/assemble_result.py \
     --case /input/case.json \
     --draft /app/work/draft.json \
     --out /app/output/result.json

   # 4) 交付前结构与保真联合校验
   python3 -B -X utf8 /skills/weekly-skill/validate_output.py /app/output/result.json \
     --case /input/case.json \
     --original /input/materials/original.txt \
     --evidence /input/materials/evidence.md
   ```

## 目录与文件分工
- `SKILL.md`：Skill 入口、适用边界、DW02/DW01 输出路由、六步执行流程与降级策略。
- `SUBMISSION.md`：提交说明（好任务 / 好作品 / 好效果）。
- `GITHUB_URL.txt`：本作品公开 GitHub 链接。
- `references/patterns.md`：中英双语二维判定矩阵、冗余防御分类、必要边界反例与混合句改写示范。
- `scripts/lint_defensive.py`：双语分句、候选防御表达扫描、跨句先扩大再否认识别、合法科学边界保护标注与可选 `evidence.md` 锚定提示。
- `scripts/audit_revision.py`：改后保真审计器（数值/统计量/引文守恒、科学边界保留、过度概括防反弹、锁定原文校验、span 级 `changes` 核验与反摘要门禁）。
- `scripts/assemble_result.py`：兼容默认 DW02 及任意 `output_contract`（示例字典、JSON Schema、字段列表、字符串/对象 `status`）的 JSON 组装器。
- `validate_output.py`：交付前结构校验器（支持可选 `--original`/`--evidence` 保真联动校验与 `--strict`）。
- `tests/run_self_tests.py`：标准库自测与对抗回归测试套件。

## 快速自测
```bash
python -B -X utf8 tests/run_self_tests.py
```

## 依赖、限制与复用
- **零外部依赖**：仅使用 Python 3 标准库；不联网、不读取包外资源、不含任何凭据或密钥。
- **跨稿件复用**：所有脚本与判定规则均参数化输入路径与契约结构，替换 `case.json` 与 `materials/` 即可复用于中英文或双语科研稿件。
- **能力边界**：不替代科学判断；材料不足时诚实输出 `partial` / `unable_to_determine` 并记录 `uncertainties`；不代写新结论、不补造实验或参考文献、不做整篇翻译。
