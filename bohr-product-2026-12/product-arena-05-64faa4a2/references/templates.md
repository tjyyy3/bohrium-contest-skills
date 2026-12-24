# Reusable Templates for Methods & Experiments Deliverables

Adapt language (Chinese / English / bilingual) and format (Markdown / LaTeX / CSV) to match `/input/task.md` and `/input/case.json`. Keep every factual claim anchored to `[src: filename:line]` or `[TO_CONFIRM: item]`.

## 1. Markdown Methods & Experiments Skeleton

```markdown
# Methods and Experimental Setup

## 1. Method Pipeline (Executable Steps)
- **Step 1 — <Stage Name>** `[src: file:line]`
  - **Input**: ...
  - **Operation**: ...
  - **Output**: ...
  - **Decision / Stop Criterion**: ...

## 2. Datasets, Preprocessing, and Splits
- **Dataset & Version**: <name, version/commit/accession, scale> `[src: ...]`
- **Preprocessing & QC**: <exact rules and thresholds> `[src: ...]`
- **Split Protocol**: <train/val/test ratios, strategy, seed, subset roles> `[src: ...]`

## 3. Experimental Setup (Separated by Phase)
- **Training / Fitting**: ... `[src: ...]`
- **Validation / Selection**: ... `[src: ...]`
- **Testing / Final Evaluation**: ... `[src: ...]`
- **Environment, Hardware & Seeds**: <hardware, OS, software versions, seeds, repeats> `[src: ...]`

## 4. Parameter Provenance Table
| Parameter | Value | Unit | Target / Scope | Source Anchor | Audit Status |
|---|---|---|---|---|---|
| learning_rate | 1e-4 (log) / 3e-4 (cfg) | - | Optimizer | `train.log:14`; `config.yaml:8` | Conflict — TO_CONFIRM |

## 5. Baselines, Controls, and Evaluation Protocol
- **Baselines & Versions**: ... `[src: ...]`
- **Fairness / Budget Parity**: ... `[src: ...]`
- **Metrics & Statistical Analysis**: ... `[src: ...]`

## 6. Reproducibility Checklist & Concrete Limitations
### Reproducibility Checklist
- Code / Commit: `[src: ...]` or `[TO_CONFIRM: ...]`
- Environment Lock: `[src: ...]` or `[TO_CONFIRM: ...]`
- Exact Commands: `[src: ...]` or `[TO_CONFIRM: ...]`
- Data Access: `[src: ...]` or `[TO_CONFIRM: ...]`

### Limitations & Failure Modes
- **<Specific Failure Mode / Scope Boundary>**: <mechanism, affected regime, evidence anchor> `[src: ...]`
```

## 2. LaTeX Parameter Table Fragment (when `.tex` is requested)

```latex
\begin{table}[t]
\centering
\caption{Key experimental parameters and provenance.}
\label{tab:params}
\begin{tabular}{llllll}
\hline
Parameter & Value & Unit & Scope & Source & Status \\
\hline
Learning rate & $1\times 10^{-4}$ & -- & Optimizer & \texttt{train.log:14} & Verified \\
Random seeds & \texttt{[TO\_CONFIRM]} & -- & Reproducibility & Missing & Author confirm \\
\hline
\end{tabular}
\end{table}
```

## 3. Author Confirmation Checklist Template

```markdown
# Author Confirmation & Gap Checklist

| ID | Category | Issue / Conflict | Observed Evidence | Question for Author | Impact on Reproducibility |
|---|---|---|---|---|---|
| Q1 | Source Conflict | `learning_rate` differs between config and log | `config.yaml:8` (`3e-4`) vs `train.log:14` (`1e-4`) | Confirm which learning rate produced the reported test metrics. | High — alters convergence and reported scores |
| Q2 | Missing Material | Dataset version / release date absent | `notes.md:3` names dataset without version | Provide exact release version, DOI, or commit hash. | High — prevents exact data reconstruction |
```

## 4. Change / Revision Record Entry Format (for `result.json`)

```json
{
  "change_id": "CHG-01",
  "location": "Section 4 / Parameter Table",
  "action": "conflict_flagged",
  "before": "Draft prose stated lr=5e-4 without citation (draft.md:19).",
  "after": "Reported executed log lr=1e-4 (train.log:14) alongside config lr=3e-4 (config.yaml:8) and flagged Q1 for author confirmation.",
  "source_anchors": ["draft.md:19", "config.yaml:8", "train.log:14"]
}
```
