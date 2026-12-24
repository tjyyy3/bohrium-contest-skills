# SciKB-Trace QA & Evidence-Anchoring Protocol

This protocol governs how the Agent authors `/app/work/qa_draft.json` after running `scripts/index_kb.py` and `scripts/retrieve_kb.py`.

## 1. Grounding Rules (Zero Fabrication)

1. **Every claim must anchor to an indexed chunk**: Each affirmative claim object in `claims[]` MUST contain at least one citation `{doc_id, version, locator_type, locator, quote}`.
2. **Exact verbatim quotes**: Copy `quote` directly as a substring of `chunk.text` from `kb_index.json` or `retrieval_results.json`. Do not paraphrase inside `quote`.
3. **Honest locators**: Use the exact `locator_type` and `locator` produced by `index_kb.py` (`line_range`, `paragraph_id`, `json_path`, `xml_xpath`, `csv_row`, or `pdf_page`). Never write `pdf_page` unless `pdf_page_available == true` on that document.
4. **No cross-format double counting**: Duplicate copies sharing a SHA-256 cluster represent **one** underlying document; cite the canonical `doc_id` and mention aliases only in provenance notes.

## 2. Version Freshness & Supersession Rules

1. Check `doc.version_status` (`active`, `superseded`, `deprecated`, `draft`, `archived`, `unknown`) and `doc.superseded_by` before drafting a claim.
2. Unless the question explicitly asks about historical/deprecated protocols (`query_scope: "historical"`), **do NOT cite a `superseded` or `deprecated` document as current truth**.
3. If only a `deprecated` or `superseded` document mentions the requested topic and no active document covers it, set `answer_status: "deprecated_only"` and explain the version status in `uncertainty_note` and `what_is_missing`.
4. If an active document supersedes an older version with changed parameters, state the active parameter as current and optionally note the historical change in `version_notes`.

## 3. Multi-Hop Citation Chaining

When answering a question requires connecting evidence across two or more documents (e.g., `SOP v2` specifies target test X -> `Spec 2026` defines threshold Y for test X):
1. Populate `multi_hop_chain` as an ordered list of hops:
   - `hop_index` (1, 2, ...)
   - `bridge_concept` (the shared identifier, material, method, or document reference linking this hop to the next)
   - `doc_id`, `version`, `locator_type`, `locator`, `quote`
   - `inference_step` (concise description of what this hop establishes)
2. Every hop in `multi_hop_chain` undergoes the same verbatim quote verification as `claims[]`.

## 4. Cross-Document Conflict Preservation

When two active, readable documents assert contradictory values or conclusions for the same system/condition:
1. **Never average or silently pick one side** unless an active administrative override / version note explicitly supersedes one document.
2. Record each conflicting position in `conflicts[]` with `conflict_type` (`quantitative_mismatch`, `polarity_contradiction`, `protocol_parameter_conflict`), `description`, `resolution_status` (`unresolved` or `resolved_by_version`), and `sides[]` containing full citations (`doc_id`, `version`, `locator_type`, `locator`, `quote`, `stated_value`).
3. Set `answer_status` to `"answered_with_conflict"` (if partial consensus exists alongside conflict) or `"conflicting_evidence"` (if the core answer itself is unresolved across sources).

## 5. Strict Abstention & Graded Uncertainty Protocol

Do **NOT** guess or fill gaps from parametric memory when the KB lacks proof. Choose the exact abstention status:
- `"insufficient_evidence"`: Relevant active documents exist, or none match, and the specific requested quantity/fact/condition is absent.
- `"permission_restricted"`: Inventory/metadata indicates a relevant document exists (`permission_restricted`) that cannot be read under current permissions.
- `"unreadable_or_missing"`: Relevant file is corrupted, empty, missing on disk, or a scanned PDF without an extracted text layer (`scanned_no_text`).
- `"deprecated_only"`: Only `deprecated`/`superseded`/`archived` documents address the question, with no active confirmation.
- `"conflicting_evidence"`: Active sources directly contradict each other on the core answer without an authoritative resolution.

Whenever `answer_status` is an abstention status:
- `abstention_reason`: Explain clearly why no definitive answer can be issued.
- `what_is_missing`: List exact missing files, fields, permissions, OCR layers, or confirmation needed from the team.
- `claims`: Only include grounded negative/scope claims if needed (never unverified affirmative claims).
