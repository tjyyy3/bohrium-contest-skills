# Structured Notes & Export Templates

## 1. Markdown Deliverable Template (`/app/output/structured_notes.md`)

```markdown
# Structured Reading Notes: <Paper Title>

## 0. Source & Reading Integrity Summary
- **Case ID**: `<case_id>`
- **Primary Sources**: `<filename>` (`<pages/lines>`, SHA-256 prefix `<...>`)
- **Reading Status**: `<completed | partial | failed>`
- **Layout / Extraction Warnings**: `<none | two_column_order_risk | ocr_required | missing_visual_elements>`

## 1. Comparable Paper Card
| Field | Content | Provenance | Verification |
|-|-|-|-|
| Research Question | ... | `[src: paper.pdf#p1:L10-L18]` | `machine_verified` |
| Data & Scope | ... | `[src: paper.pdf#p3:L5-L22]` | `machine_verified` |
| Method & Preconditions | ... | `[src: paper.pdf#p4:L1-L30]` | `needs_human_review` |
| Main Findings | ... | `[src: paper.pdf#p6:L12-L25 | Table 2]` | `machine_verified` |
| Limitations & Boundaries | ... | `[src: paper.pdf#p8:L4-L19]` | `machine_verified` |
| Unreported / Ambiguous | ... | `unreported` | `needs_human_review` |

## 2. Section-Aligned Summary (Paper Order)
### [1] <Original Section 1 Title> `[src: paper.pdf#p1:L1-L40]`
- **Argument Role**: ...
- **Key Points & Evidence**: ... `[src: paper.pdf#p1:L15-L22]`
- **Conditions / Caveats**: ... `[src: paper.pdf#p1:L30-L35]`

### [2] <Original Section 2 Title> `[src: paper.pdf#p2:L1-L55]`
- **Transition from Previous Section**: ...
- **Key Points & Evidence**: ...

## 3. Question Answering (When Case Asks Specific Questions)
- **Q1**: ...
  - **Answer**: ... `[src: paper.pdf#p5:L11-L19]`
  - **Applicable Conditions**: ...
  - **Evidence Boundary / Uncertainty**: ...

## 4. Conflicts, Unreported Items & Human Review Queue
- **Conflicts**: None observed (or list Source A vs Source B with both anchors).
- **Needs Human Review**: List items tagged `needs_human_review` with exact locations.
```

## 2. Searchable Knowledge Units CSV (`/app/output/knowledge_units.csv`)

```csv
unit_id,category,canonical_term,aliases,definition_or_claim,preconditions,source_anchor,verification_level
KU-001,method,Spectral Normalization,SN,Constrains Lipschitz constant of discriminator layers,Applied to WGAN discriminator; stride=1 conv,paper.pdf#p3:L14-L19,machine_verified
KU-002,limitation,Out-of-Domain Drift,OOD degradation,Accuracy drops 14.2% on unseen hospital scanners,Evaluated on external cohort B (n=120),paper.pdf#p7:L22-L28 | Table 3,machine_verified
```

## 3. `result.json` Core Structure (Merged with Dynamic `output_contract` Keys)

```json
{
  "case_id": "<exact case_id from /input/case.json>",
  "status": "completed",
  "deliverables": [
    "/app/output/structured_notes.md",
    "/app/output/paper_card.json",
    "/app/output/knowledge_units.csv"
  ],
  "section_summaries": [],
  "paper_card": {},
  "knowledge_units": [],
  "qa_answers": [],
  "unreported_items": [],
  "conflicts": [],
  "uncertainty": {
    "needs_human_review": [],
    "extraction_warnings": [],
    "missing_visual_elements": []
  },
  "change_records": []
}
```
