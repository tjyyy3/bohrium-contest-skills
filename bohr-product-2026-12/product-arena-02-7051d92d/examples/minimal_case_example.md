# Minimal Illustrative Example (Synthetic)

> Note: This file contains a **synthetic illustrative example** solely to document the CLI interface, input/output layout, and expected artifacts. It is not a formal evaluation case or benchmark result.

## 1. Illustrative Input (`/input/`)

`/input/case.json`:
```json
{
  "case_id": "demo-edit-001",
  "register": "journal_article",
  "target_language": "en",
  "glossary": [
    {
      "source_term": "graph neural network",
      "target_term": "graph neural network",
      "forbidden_variants": ["graphic neural network"]
    }
  ],
  "output_contract": {
    "required_fields": ["case_id", "status", "polished_text", "change_records", "uncertainty"]
  }
}
```

`/input/manuscript.md`:
```markdown
## Introduction

With the rapid development of AI, graphic neural network may be associated with improved binding affinity prediction ($R^2 = 0.84$, $p < 0.01$) in Fig. 1a [1-2].
```

## 2. Step-by-Step Invocation

### Step 1: Build Edit Workspace (Command 1, Phase A)
```bash
python3 -B /skills/weekly-skill/scripts/run_edit_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output
```

`/app/work/edit_workspace.json` detects:
- `CLICHE_OPENING`: `"With the rapid development of AI"`
- `GLOSSARY_FORBIDDEN_IN_SOURCE`: `"graphic neural network"` -> `"graph neural network"`
- Protected invariants: `numbers: ["0.84", "0.01", "1"]`, `citations: ["[1-2]"]`, `crossrefs: ["FIG:1A"]`, `hedges: ["may"]`, `correlational: ["associated with"]`

### Step 2: Supply Semantic Edits (`/app/work/edits.json`)
```json
{
  "register_choice": "journal_article",
  "sentence_edits": [
    {
      "sent_id": "S0002",
      "revised": "Recent studies suggest that a graph neural network may be associated with improved binding affinity prediction (⟦MATH_001⟧, ⟦MATH_002⟧) in ⟦REF_001⟧ ⟦CIT_001⟧.",
      "edit_type": "terminology",
      "rationale": "Replaced cliché opening with specific framing, corrected 'graphic neural network' to locked term 'graph neural network', and preserved hedge ('may'), correlation ('associated with'), math, figure ref, and citations.",
      "human_confirm": false
    }
  ]
}
```

### Step 3: Apply Edits & Validate (Command 1 Phase B + Command 2)
```bash
python3 -B /skills/weekly-skill/scripts/run_edit_pipeline.py \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output \
  --edits /app/work/edits.json

python3 -B /skills/weekly-skill/scripts/validate_output.py \
  --input-dir /input \
  --output-dir /app/output
```

## 3. Illustrative Output (`/app/output/result.json` excerpt)

```json
{
  "case_id": "demo-edit-001",
  "status": "completed",
  "audit_summary": {
    "verdict": "PASS",
    "numeric_unit_fidelity_rate": 1.0,
    "citation_crossref_fidelity_rate": 1.0,
    "qualifier_causal_conservation_rate": 1.0,
    "negation_scope_fidelity_rate": 1.0,
    "glossary_adherence_rate": 1.0
  }
}
```
