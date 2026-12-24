# multi-db-search-merge（challenge-5c918ff0）

多数据库联合检索 Skill：支持分库检索式规划与语法审计、Crossref/EuropePMC/PubMed/arXiv/OpenAlex/Semantic Scholar 原始响应与标准记录解析、标识符+中英文混合标题去重、按库/按字段优先级合并、逐字段完整来源回溯、冲突与撤稿/编码异常检测、保留引用图与增量导入状态比对。

## 文件结构
- `SKILL.md`：Agent 入口规范与 Harbor 运行时 2 步工作流。
- `scripts/search_merge.py`：CLI 入口，提供 `run` 与 `plan` 子命令。
- `scripts/db_profiles.py`：数据库能力表、语法适配规划与检索式/分页审计。
- `scripts/normalizers.py`：多格式（含 Crossref/EuropePMC/OpenAlex/arXiv/PubMed/CSV）加载与字段标准化。
- `scripts/dedupe_merge.py`：并查集去重、人工仲裁队列、字段合并、覆盖率分析、引用图与增量状态比对。
- `validate_output.py`：输出契约（含 `--case` 检查 `output_contract`）、统计一致性与来源回溯链校验。
- `tests/run_self_tests.py`：离线功能与对抗自测集。
- `SUBMISSION.md`：赛事提交说明（好任务 / 好作品 / 好效果）。
- `GITHUB_URL.txt`：公开作品仓库链接。

## 快速开始
```bash
python -B -X utf8 scripts/search_merge.py plan --case case.json --out out
python -B -X utf8 scripts/search_merge.py run --case case.json --out out
python -B -X utf8 validate_output.py --dir out --case case.json
python -B -X utf8 tests/run_self_tests.py
```

## 最小调用示例（仅为接口演示，非正式案例结果）
输入 `case.json`：
```json
{
  "case_id": "demo-merge",
  "question": "cold plasma membrane permeability",
  "target_databases": ["crossref", "europepmc", "pubmed"],
  "source_priority": ["crossref", "europepmc"],
  "sources": [
    {
      "db": "crossref",
      "query": "query.bibliographic=cold plasma membrane permeability",
      "status": "ok",
      "message": {
        "total-results": 1,
        "items": [
          {
            "DOI": "10.1000/abc",
            "title": ["Cold plasma increases membrane permeability"],
            "author": [{"given": "John", "family": "Smith"}],
            "issued": {"date-parts": [[2021]]},
            "container-title": ["PLOS ONE"]
          }
        ]
      }
    },
    {"db": "pubmed", "query": "(\"cold plasma\"[tiab])", "status": "rate_limited", "records": []}
  ]
}
```
运行与输出：执行 `python -B -X utf8 scripts/search_merge.py run --case case.json --out out`，在 `out/result.json` 与 `out/merged.json` 中产出合并后记录、逐字段 `provenance`、`coverage_analysis`、`gaps`（含 `pubmed` `rate_limited` 与 `europepmc` `missing`）及 `status: "partial"`。
