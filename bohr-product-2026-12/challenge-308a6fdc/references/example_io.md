# Minimal Reproducible Calling Example (Illustrative Only)

> **Notice:** The input and output below are **synthetic illustrative examples** constructed solely to document the CLI interface and output format. They are **not** formal evaluation cases or official test results.

## 1. Example Input (`/input/case.json`)

```json
{
  "case_id": "EXAMPLE-SYNTHETIC-01",
  "task_instruction": "Draft an editable Results subsection and Figure 1 caption from the provided CSV measurements and lab note, citing only supplied references and flagging missing declarations.",
  "materials": [
    {"material_id": "lab_note", "path": "notes.md"},
    {"material_id": "assay_csv", "path": "assay.csv"},
    {"material_id": "refs_bib", "path": "refs.bib"}
  ],
  "output_contract": {
    "case_id": "Preserve verbatim",
    "deliverable": "Editable Markdown Results section and Figure 1 caption",
    "preserved_facts": "All numbers, units, sample sizes, and terms preserved verbatim",
    "evidence_map": "Claim-to-source location mappings",
    "change_log": "Actions, rationale, human review items, and unresolved gaps"
  }
}
```

## 2. Commands Executed from `/app/work`

```bash
python -B -X utf8 /skills/weekly-skill/scripts/paper_workflow.py prepare \
  --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work

# After reading /app/work/material_brief.md and drafting /app/work/draft_payload.json:
python -B -X utf8 /skills/weekly-skill/scripts/paper_workflow.py finalize \
  --case /input/case.json --work-dir /app/work --out-dir /app/output \
  --payload /app/work/draft_payload.json
```

## 3. Illustrative Output (`/app/output/result.json` — Example Only)

```json
{
  "case_id": "EXAMPLE-SYNTHETIC-01",
  "status": "completed",
  "deliverable": "## Results\n\nTreatment with Compound X at 10 uM reduced cell viability to 42.3 ± 3.1% (n = 6 per group, p = 0.002 vs. vehicle control) [1].\n\n**Figure 1.** Dose-response viability at 24 h (mean ± SD, n = 6).\n\n## Data Availability\n\n[MISSING: Repository accession not provided in input materials; confirm before submission.]",
  "preserved_facts": [
    {"fact": "42.3 ± 3.1% viability at 10 uM", "source_id": "M2", "location": "assay.csv:row_3"},
    {"fact": "n = 6 per group, p = 0.002", "source_id": "M1", "location": "notes.md:line_4"}
  ],
  "evidence_map": [
    {
      "claim": "Compound X at 10 uM reduced viability to 42.3 ± 3.1% (p = 0.002).",
      "source_id": "M2",
      "location": "assay.csv:row_3",
      "ref_id": "1"
    }
  ],
  "change_log": [
    {
      "action": "Drafted Results and Figure 1 caption from M1/M2",
      "reason": "Fulfill requested editable section while preserving exact SD and sample size",
      "needs_human_review": true,
      "unresolved": ["Data Availability repository accession missing from input materials"]
    }
  ],
  "sources": [
    {"material_id": "M1", "path": "notes.md", "kind": "markdown", "parse_status": "ok"}
  ],
  "uncertainties": [
    {"kind": "missing_declaration", "detail": "Data Availability accession not provided in materials."}
  ],
  "change_records": [
    {"step": "prepare", "tool": "paper_workflow.py"},
    {"step": "finalize", "tool": "paper_workflow.py", "audit_passed": true}
  ]
}
```
