# Illustrative Synthetic Verification Case (`EXAMPLE-REPRO-001`)

This is an illustrative offline synthetic example (not an official hidden evaluation case).

Task:
1. Inventory target claims and pre-declared tolerances for the damped harmonic oscillator test ($\omega_0 = 2.0$, $\gamma = 0.15$, $t \in [0, 10]$).
2. Audit parameter provenance across paper specification and both candidate scripts (`method_paper_faithful.py` and `method_repo_default.py`).
3. Execute both candidates, classify numeric discrepancies (`exact`, `within_tolerance`, `divergent`, `unreproducible`), and attribute divergences.
4. Preserve scope boundaries: this synthetic ODE trial verifies numerical integration behavior, not full physical experiments or upstream author repositories.
