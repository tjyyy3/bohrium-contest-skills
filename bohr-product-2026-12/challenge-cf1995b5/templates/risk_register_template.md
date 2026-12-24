# Risk & Exception Register Template

| Risk ID | Failure Mode | Affected Step(s) | Severity | Observable Trigger / Detection Criterion | Stop-Loss / Abort Threshold | Immediate Mitigation & Fallback Path | Scope Impact if Triggered |
|---|---|---|---|---|---|---|---|
| R01 | No detectable signal above blank | S03 | High | Signal-to-blank ratio < 2.0 or within 3 SD of blank | Positive control fails QC gate twice consecutively | Verify instrument calibration, reagent expiration, and electrode/sensor activation; switch to backup positive standard | Cannot evaluate primary hypothesis until signal gate passes |
| R02 | Drift or poor inter-replicate reproducibility | S03-S04 | Medium | Replicate CV > 15% (or RSD > threshold) | > 20% of runs fail stability check | Inspect temperature/flow drift, randomize remaining run order, increase technical wash steps | Widens confidence interval; downgrade claim to exploratory |
| R03 | Key equipment booking conflict or breakdown | S02 | High | Slot canceled or calibration out of spec | Downtime > 50% of experiment window | Activate `v3` reduced-level design or pre-approved substitute instrument (`replaceable=true`) | Reduces factor levels or precision; record in `change_records` |
| R04 | Safety / thermal / chemical boundary excursion | S02 | Critical | Temperature/pressure exceeds `safety_limit` | Any excursion > 5% above limit or alarm trip | Immediate shutdown per lab SOP; do NOT resume until EHS/PI sign-off | Terminates high-stress condition arm |
