# SciKB-Trace (`challenge-80dd5ddc`)

Source-linked, version-aware scientific knowledge base QA Skill (`科研知识库问答：整理文件，也保留版本关系`).

## Directory Structure

```text
challenge-80dd5ddc/
├── SKILL.md                          # Agent-facing Skill specification & workflow
├── SUBMISSION.md                     # Challenge submission summary (好任务 / 好作品 / 好效果)
├── GITHUB_URL.txt                    # Public GitHub link
├── README.md                         # Overview & offline verification guide
├── config/
│   ├── kb_schema.json                # Controlled vocabularies & retrieval weights
│   └── result_schema.json            # Output contract schema for result.json
├── references/
│   ├── qa_protocol.md                # Grounding, version, conflict & abstention rules
│   └── query_templates.json          # Reusable qa_draft.json templates
├── scripts/
│   ├── common.py                     # Shared tokenizer, SHA-256, version parser & hygiene scan
│   ├── index_kb.py                   # 6-dim inventory, dedup, version graph & BM25 indexer
│   ├── retrieve_kb.py                # Hybrid BM25+TF-IDF+metadata & 2-hop retriever
│   ├── package_answer.py             # Verbatim citation verifier, guardrails & result packager
│   └── validate_output.py            # Independent 15-invariant output validator
├── examples/
│   ├── sample_library/               # Synthetic multi-format research library (UTF-8 text)
│   ├── sample_qa_draft.json          # Grounded sample draft covering Q1-Q5
│   └── sample_output_summary.md      # Illustrative output summary (non-formal)
└── tests/
    └── run_self_tests.py             # Comprehensive 9-suite offline self-tests
```

## Dependencies & Execution

- **Runtime**: Python 3.10+ standard library only (verified on Python 3.12.2). No external packages or network access required.
- **Run Self-Tests**:
  ```bash
  python -B -X utf8 tests/run_self_tests.py
  ```
