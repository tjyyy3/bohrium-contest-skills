# Output Contract Specification

This Skill writes machine-readable deliverables matching the challenge's unified outer envelope while preserving full per-passage replacement texts and fidelity checklists.

## 1. Top-Level Envelope (`/app/output/result.json`)

Every output JSON object MUST contain these five top-level keys:

| Key | Type | Required Semantics |
|---|---|---|
| `case_id` | `string` | Fixed or dev case identifier, e.g. `"C01"`, `"C02"`, `"C03"`, `"P01"`, or custom ID. |
| `result` | `object` | Primary deliverable object containing `case_id`, `passages` (ordered `E01`–`E08`/`E09` items), `summary`, and `scope_compliance`. Outer fields must NOT replace per-passage replacements or fidelity checklists. |
| `evidence` | `object` | Traceability metadata: `input_file`, `input_sha256`, `input_sha256_verified`, `extraction_source`, `readonly_context_sha256`, `audit_summary`, and per-target anchor evidence. |
| `status` | `string` | One of `"success"`, `"partial"`, `"unable_to_determine"`, `"failed"`. Never report `"success"` if any required target is missing or has unresolved critical fidelity errors. |
| `uncertainties` | `array[string]` | Explicit list of missing materials, unverified claims, human-review flags, ambiguous edits, or applicability boundaries. Use `[]` only when zero unresolved issues remain. |

## 2. `result.passages[]` Item Schema

Each target passage (`E01`, `E02`, ..., `E08` / `E09`) MUST include:

- `target_id` (`string`): Exact input identifier (e.g. `"E01"`).
- `original_text` (`string`): Verbatim source passage extracted from the manuscript.
- `replacement_text` (`string`): Direct drop-in replacement text ready to paste into the manuscript (no `[Revised]`, no markdown fences, no commentary). If preserved verbatim (e.g., `C01` `E01` rule), `replacement_text` equals `original_text`.
- `action` (`string`): One of `"rewritten"`, `"preserved_verbatim"`, `"skipped_missing"`.
- `edit_rationale` (`string`): Why this edit (or verbatim preservation) improves or protects the passage against the editor's target.
- `ai_features_addressed` (`array[string]`): Specific AI-style defects diagnosed and addressed (or `["none_clear_as_written"]` when preserved verbatim).
- `fidelity_checklist` (`object`):
  - `research_status_preserved` (`boolean` + note or structured object)
  - `numbers_and_units_preserved` (`boolean`)
  - `citations_and_attribution_preserved` (`boolean`)
  - `conditions_negations_exceptions_preserved` (`boolean`)
  - `claim_strength_and_causality_preserved` (`boolean`)
  - `terminology_and_direction_preserved` (`boolean`)
  - `scope_and_locks_respected` (`boolean`)
  - `protected_anchors` (`object`): Extracted numbers, citations, status markers, conditional/exception markers, and direction markers.
  - `audit_flags` (`array[object]`): Deterministic findings from `fidelity_auditor.py` (`severity`: `"critical"` / `"warning"` / `"info"`, `code`, `message`).
  - `review_status` (`string`): `"verified"`, `"needs_review"`, or `"failed"`.
  - `notes` (`string`): Specific verification notes, unresolved risks, or rationale for keeping verbatim.

## 3. Status Rules

- `"success"`: All expected targets present, zero `"critical"` audit flags, zero placeholder tokens, and all locked/unnumbered contexts unchanged.
- `"partial"`: Some targets missing/skipped, material partially unavailable, or non-blocking warnings/needs-review items remain without fabrication.
- `"unable_to_determine"`: Input lacks sufficient structure/targets or contains contradictory lock/edit instructions that cannot be safely resolved without fabricating facts.
- `"failed"`: Input unreadable/corrupt, empty targets, or unrecoverable contract/fidelity failure.
