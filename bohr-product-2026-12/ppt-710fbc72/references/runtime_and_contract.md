# Harbor Runtime & Dynamic Output Contract Reference

## 1. Execution Environment Paths
- **Skill root**: `/skills/weekly-skill` (invoke scripts via `python3 -B -X utf8 /skills/weekly-skill/scripts/...`).
- **Inputs**: `/input/case.json`, `/input/task.md`, and case materials inside `/input/`.
- **Workspace**: `/app/work/` (intermediate extraction, media extraction, `intake_report.json`, `deck_plan.json`).
- **Outputs**: `/app/output/` (`result.json`, deliverable `.pptx`, rendered `.pdf`, `previews/*.png`, `evidence_mapping.md`, `audit_report.json`).

## 2. Supported `output_contract` Shapes
`common.extract_output_contract()` handles:
1. **JSON Schema**: `output_contract.properties` + `output_contract.required`.
2. **Field Lists**: `output_contract.required_fields` / `optional_fields` / `fields` (strings or `{name, required}`).
3. **Flat Key Map**: `output_contract: {"case_id": "string", "slide_map": "array", ...}`.
4. **Expected File Paths**: `expected_files` / `expected_artifacts` / `expected_output_files` or explicit `/app/output/<filename>` paths in `case.json` or `task.md`.

## 3. Envelope & Anti-Fabrication Rules
- `result.json` must be strict UTF-8 finite JSON (`allow_nan=False`), matching `case_id` exactly, with zero `TODO`/`TBD`/`FIXME`/`[FILL_ME]` placeholders.
- Required envelope keys: `case_id`, `status` (`"completed" | "partial" | "failed"`), `sources`, `uncertainty`, `change_records`.
- **Honest Status Guard (`validate_output.py`)**:
  - `status: "completed"` is rejected if `render_audit.status != "passed"`, claimed PDF preview does not exist, `.pptx` fails OOXML inspection, or evidence anchors are ungrounded.
  - When `soffice` is unavailable or source materials are encrypted/scanned without readable text, emit `status: "partial"` (or `"failed"` if zero slides can be produced) and list exact reasons in `uncertainty`.
