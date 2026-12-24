# Glossary Schema, Priority Rules & Domain Adaptation

## 1. JSON Format (`glossary.json`)

```json
{
  "schema_version": "1.0",
  "entries": [
    {
      "source_term": "density functional theory",
      "acronym": "DFT",
      "target_term": "密度泛函理论",
      "aliases": [],
      "forbidden_variants": ["密度函数理论"],
      "category": "acronym_definition",
      "priority": "extracted",
      "status": "locked",
      "rationale": "Standard computational physics/chemistry terminology; defined in SEG_0002."
    }
  ]
}
```

## 2. Merge & Override Priority

When `scripts/glossary_engine.py` merges glossaries, strict precedence prevents conflicts:

1. `case` — Explicit glossary or term table inside `/input/case.json` or `/input/task.md` (highest authority).
2. `user` — User-supplied `--glossary` JSON file.
3. `extracted` — Terms mined directly from the current paper (acronym definitions, symbol definitions, hyphenated compounds, repeated domain n-grams). Initially `status: "candidate"`; the Agent fills `target_term`, `forbidden_variants`, and `rationale`, and flips `status` to `"locked"` before translation starts.
4. `starter` — Cross-disciplinary defaults from `templates/starter_glossary.json`, automatically filtered to include **only** terms actually present in the current source document.

## 3. Locking Discipline for New Disciplines

To reuse this Skill on any new scientific discipline (materials, biomedicine, astrophysics, economics, NLP, etc.):
- Run `pipeline.py prepare` to generate `work/glossary_draft.json`.
- Review every `candidate` entry with `occurrence_count >= 2` or `category in {"acronym_definition", "symbol_definition"}`.
- Populate `target_term` using domain-standard Chinese academic terminology (e.g., 全国科学技术名词审定委员会 norms), add common mistranslations to `forbidden_variants`, and set `"status": "locked"`.
- Save as `work/glossary_locked.json` and re-run `scripts/glossary_engine.py packetize` so every translation packet receives its exact active locked glossary slice.
- After translation, `scripts/qa_audit.py` automatically audits every occurrence across Title, Abstract, Body, Captions, Tables, and Conclusion.
