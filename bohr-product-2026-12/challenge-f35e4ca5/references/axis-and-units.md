# Axis, unit, table and statistics reading checklist

Read this before calibrating or extracting. `chart_tool.py` maps pixels to numbers
and computes resolution bounds; deciding *what* the image represents is the Agent's job.

## 1. Image Applicability Check (Chart vs Photo / Schematic)

Before attempting axis calibration:
- Confirm whether the figure actually has quantitative axes, a colorbar, or a scale bar.
- If the image is a **photograph, mechanical/device schematic, cross-section, or flowchart**
  with no numeric axes or scale bar:
  - Mark quantitative axis calibration as **not applicable (`N/A`)**.
  - Extract only directly visible text labels, part callouts, panel letters, and
    structural relationships. Never invent axes, curves, or numeric readings.

## 2. Axis type

For each quantitative axis, record `type`, tick values, tick spacing, unit, label text,
and any prefix/offset:

- **Linear**: equal value steps <-> equal pixel distances. Fit with >= 2 (preferably >= 3) ticks.
- **Log10**: decades printed as `10^n` or `0.01, 0.1, 1, 10, ...`. One decade spans a
  constant pixel width while `1-2, 2-3, ...` are unequal. Use `type: "log10"` with
  strictly positive tick values; never use minor log ticks as linear calibration points.
- **Log with another base** (`ln`, `log2`): convert tick values or calibrate in
  transformed space and state the conversion explicitly.
- **Broken axis**: look for `//`, zig-zag marks, or a jump in tick spacing. Crop and
  calibrate each segment separately; never fit across a break.
- **Dual y-axis**: left/right axes may have different units/scales and colours. Record
  which series belongs to which axis and calibrate each separately.
- **Categorical x** (bars, groups): pixel x identifies category only; never linearly
  interpolate between categories.
- **Reversed axis**: values decrease as pixel x increases (or pixel y decreases); verify
  tick order and check `direction` in `calibrate` output.
- **Inset / multi-panel**: crop each panel/inset with `chart_tool.py crop --grid` and
  calibrate separately. Never mix panel axes.
- **Rotated / 3-D / unlabelled ticks**: numeric calibration is unreliable or impossible;
  report qualitative reading or `cannot_determine` and log in `uncertainties`.

## 3. Units, Prefixes, and Literal Tables

Record the printed unit verbatim, then normalise to the task unit with explicit factor:

| From | To | Factor |
|---|---|---|
| V | mV | x 1000 |
| mV | uV | x 1000 |
| A | mA / uA | x 1000 / x 1e6 |
| m | mm / um / nm | x 1e3 / x 1e6 / x 1e9 |
| cm | mm | x 10 |
| M | mM / uM | x 1e3 / x 1e6 |
| kg | g / mg | x 1e3 / x 1e6 |
| L | mL / uL | x 1e3 / x 1e6 |
| min / h | s | x 60 / x 3600 |
| % | fraction | / 100 |

- **Literal tables (`material.json` / CSV)**: preserve headers, grouping, test
  conditions, and numbers verbatim. Never treat an unstated unit as dimensionless,
  and never swap or "correct" columns based on intuition.

## 4. Numeric Precision and Uncertainty

- Pixel reading accuracy is limited to roughly +/- 1-2 px (line thickness, anti-aliasing,
  marker radius). Report `resolution_per_px` (`factor_per_px` for log10) from `calibrate`.
- On `log10` axes, symmetric pixel error `+/- 1 px` produces asymmetric data bounds;
  use `y_err_low` / `y_err_high` from `extract` or `bounds_pm_1px` from `measure`.
- Never report more significant digits than pixel resolution supports (typically 2-3
  significant digits, or tick precision).

## 5. Statistical Elements, Spectra, and Microscopy

- **Error bars**: identify direction (`y`, `x`, `both`) and cap symmetry. Use
  `chart_tool.py measure` (`intervals`) to compute upper/lower bounds and half-widths.
  Attach `SD` / `SEM` / `CI` / `range` **only** if explicitly stated in figure, caption,
  or table; otherwise set `error_meaning: "unstated"`.
- **n (sample size)**: record only if stated or directly countable; else `"not stated"`.
- **Significance marks** (`*`, `**`, `***`, letters `a, b, ab`): record the exact
  mark, compared pair/groups, and stated threshold; never invent p-values.
- **Box plots**: state median, Q1, Q3, whiskers, and whisker definition (1.5x IQR vs
  min-max vs percentiles) only as stated.
- **Spectra**: use `chart_tool.py measure` (`peaks`) for peak x, intensity, and FWHM
  estimate; state baseline and normalisation. Do not identify compounds/functional
  groups from pixels alone without readable labels or in-package evidence.
- **Microscopy**: use `chart_tool.py measure` (`scale_bar`) with the pixel span and
  printed length of the scale bar; report converted feature sizes with `+/- 1 px`
  uncertainty; do not extrapolate counts outside the visible field of view.
