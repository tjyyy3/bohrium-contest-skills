# result.json contract for this Skill

Every Harbor case must write `/app/output/result.json`. The platform's
`output_contract` fields (from `/input/case.json` / `/input/task.md`; public example:
`examples/official_case.json`) take priority: preserve `case_id` and every required
`output_contract` field name (at top level **or** inside `result`). Do not rename or
drop them.

```json
{
  "case_id": "verbatim input case_id",
  "status": "answered | partial | insufficient_evidence | input_error",
  "status_reason": "required unless status is answered; concrete missing/blocked items",
  "result": {
    "...original output_contract fields (recommended location for custom fields)...": {}
  },
  "claims": [
    {
      "kind": "numeric_value | axis_metadata | trend | table_value | image_observation | limitation",
      "level": "directly_read | reasonable_inference | cannot_determine",
      "claim": "what this statement asserts",
      "evidence": "how it was obtained (tick pixels, median-pixel rule, verbatim table cell, visual label)",
      "source_id": "file name or material block ID (e.g. C01-fig1.png, C01-P003)",
      "location": "concrete location (panel / axis / pixel coords / table row & col / paragraph_id)",
      "value": "optional numeric value with unit or verbatim quote"
    }
  ],
  "uncertainties": [
    {"item": "what is missing, unreadable, or conflicting", "reason": "why", "impact": "effect on answer"}
  ],
  "changes": [
    {"what": "intake / crop / recalibration / manual override", "why": "reason", "before": "...", "after": "..."}
  ],
  "sources": [
    {"id": "material id", "path": "input path", "read_scope": "what was inspected/parsed", "status": "read | missing | sha256_mismatch | unreadable"}
  ],
  "limitations": ["method or resolution limits for this case"],
  "artifacts": ["/app/output/extracted_series.csv"]
}
```

## Field rules

- `case_id`: must match `/input/case.json["case_id"]` verbatim.
- `status`:
  - `answered`: all mandatory images and literal tables in the case scope were parsed
    with clear evidence boundaries (note: unprovided paper captions listed as gaps do
    not force `partial` when v2 scope treats only declared images/tables as mandatory).
  - `partial`: some provided mandatory objects remain unparsed or only partially verified.
  - `insufficient_evidence`: mandatory materials are missing/unreadable or cannot answer the question.
  - `input_error`: malformed or contradictory input files.
  - Non-`answered` statuses require non-empty `status_reason`.
- `result`: primary structured answer. Custom `output_contract` fields (e.g. `answers`,
  `axis_metadata`) may live inside `result` or at top level; `verify` checks both.
- `claims`: every key number, table value, trend, or image observation needs a concrete
  `location` and explicit `level` (`directly_read`, `reasonable_inference`, `cannot_determine`).
- `uncertainties`: list missing files, SHA-256 mismatches, missing table IDs, unprovided
  figure captions, unstated units/error-bar definitions, overlapping curves, or figure-vs-table conflicts.

## Verifier

```bash
python3 -B /skills/weekly-skill/scripts/chart_tool.py verify \
  --result /app/output/result.json --case /input/case.json
```

`verify` checks top-level envelope keys, `case_id` equality, `status`/`status_reason`,
`claims` locations/levels, `output_contract` fields across top-level + `result`, and
`organizer_supplied_scope` image/table coverage warnings. Fix all `errors` and review all `warnings`.
