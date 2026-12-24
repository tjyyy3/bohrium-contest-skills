# Pre-return checklist

Verify every item against `/app/output/result.json` and `/app/output/` artifacts:

## 1. Intake and Scope
- [ ] `case_intake.py` ran on `/input/case.json` and `/input/task.md`; `/app/work/intake_manifest.json` reviewed.
- [ ] Every mandatory actual image was opened visually and inspected; SHA-256 mismatches (if any) logged.
- [ ] Every mandatory literal table / ID (`extracted_tables.json`) was read verbatim.
- [ ] Unprovided captions without pixel files are listed as gaps in `uncertainties`, not reconstructed.
- [ ] No prepared answers or fabricated numbers were added.

## 2. Figure Type, Axes, and Units
- [ ] Photo/schematic images without quantitative axes are marked `N/A` for axes (no fake ticks).
- [ ] Quantitative axes record `type` (`linear`/`log10`/etc.), tick values, units, and prefixes (`mV` vs `V`).
- [ ] Multi-panel figures, dual axes, axis breaks, and insets are cropped (`crop --grid`) and calibrated separately.
- [ ] Calibration uses >= 2 (preferably >= 3) real tick pixels; residuals and `warnings` checked.

## 3. Extraction, Measurement, and Cross-Checks
- [ ] `plot_region` excludes axes, labels, and legend swatches.
- [ ] Extracted series include `px`/`py`, `y_err_low`/`y_err_high`, and CSV artifact when applicable.
- [ ] Error-bar meanings (`SD`/`SEM`/`CI`), `n`, and significance definitions are stated only if explicitly reported.
- [ ] Scale-bar conversions and spectrum peaks/FWHM include `+/- 1 px` or resolution limits.
- [ ] Cross-checks with verbatim tables completed; conflicts reported with both values.

## 4. Contract and Verification
- [ ] `case_id` and all `output_contract` fields preserved in `/app/output/result.json`.
- [ ] `claims` carry concrete `location` and `level` (`directly_read` / `reasonable_inference` / `cannot_determine`).
- [ ] `status`, `status_reason` (if non-`answered`), `sources`, `uncertainties`, `changes`, `limitations` complete.
- [ ] `python3 -B /skills/weekly-skill/scripts/chart_tool.py verify --result /app/output/result.json --case /input/case.json` exits 0 with `valid: true` and 0 errors.
