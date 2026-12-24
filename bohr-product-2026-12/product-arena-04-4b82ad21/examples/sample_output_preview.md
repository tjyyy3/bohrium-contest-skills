# Illustrative Sample Output Preview (`demo-intro-rw-001`)

> **示意输出声明 / Illustrative Notice**: This file illustrates the Skill's output structure on the synthetic example in `examples/sample_case/`. It is **not** a platform evaluation transcript or formal test case result.

## 1. Comparative Related Work Matrix (`related_work_matrix.csv` Excerpt)
| route_id | group_name | ref_id | authors_year | applicability_conditions | limitations |
|---|---|---|---|---|---|
| R1 | DFT First-Principles Screening | REF_001 | Hammer & Norskov, 2000 | Clean low-coverage ordered facets in vacuum | Cubic scaling limits multi-site screening |
| R1 | DFT First-Principles Screening | REF_002 | Chen & Patel, 2021 | Continuum dielectric cavity without explicit cations | Underestimates H-bond fluctuations; high DFT cost |
| R2 | Equivariant ML Potential | REF_003 | Zhang & Wang, 2022 | Equilibrium / near-equilibrium vacuum slabs | Force errors grow >3x on high-coverage defect sites |
| R2 | Equivariant ML Potential | REF_004 | Liu et al., 2024 | Assumes ensemble variance tracks force error | Lacks long-range electrostatics under applied potential |

## 2. Rendered Manuscript Excerpt (`intro_and_related_work.md`)
### 1. 引言：研究背景
电催化双金属合金的高通量筛选需要同时刻画显式溶剂界面、表面缺陷重构与外加电极电势效应；然而，传统基于密度泛函理论（DFT）的计算成本随体系原子数呈立方级增长 [1]，难以直接遍历成千上万种表面重构构型，使得“界面精度-筛选通量”矛盾长期制约电催化剂理性设计 [1, 2]。

### 2. 相关工作
现有计算筛选方法主要沿着**第一性原理DFT路线**与**等变机器学习原子间势（MLIP）路线**两条主线推进。在第一性原理路线上，Hammer 与 Norskov [1] 建立了过渡金属表面吸附能的 d 带概念框架，而 Chen 与 Patel [2] 进一步引入隐式溶剂修正评估电化学 CO2 还原能垒；两者在结构规则、低覆盖度表面上物理完备性高，但在复杂界面中均受限于高昂算力或连续介质假设对显式氢键涨落的低估 [1, 2]。相比之下，等变 MLIP 路线显著提升了构型遍历速度：Zhang 与 Wang [3] 利用图神经网络势在双金属吸附能基准上取得高精度，Liu 等 [4] 进一步结合集成方差主动学习采样重构轨迹。然而，上述 MLIP 模型在训练域外的高覆盖度缺陷位点上力误差显著放大 [3]，且在施加外加电势时缺乏显式长程静电响应建模 [4]。

### 3. 研究空白与本文切入点
综合上述两条路线可见（图谱归因：`REF_001`–`REF_004`）：现有方法尚未在**可控计算成本**下同时满足“显式溶剂缺陷重构的分布外泛化”与“外加电极电势依赖的长程静电建模”两项要求 [2, 3, 4]。为此，本文提出电势条件等变图神经网络势 `PE-GNN` 与双准则主动学习策略 `DUC-AL`，在保持第一性原理参考精度的同时实现高通量界面筛选。

### 4. 本文主要贡献
1. 提出融合表面电荷密度条件嵌入的等变图神经网络势 `PE-GNN`（`Fig. 1`），在显式溶剂 Cu-Pd 基准（`Table 1`）上将分布外力 RMSE 由 `148 meV/A` 降至 `54 meV/A`（降幅 `63.5%`）。
2. 设计结合集成方差与局部配位覆盖度的双准则采样策略 `DUC-AL`（`Fig. 2`），在减少 DFT 标注调用的同时维持高覆盖度缺陷位点力场精度。
3. 在 `-0.8 V 至 0.0 V vs. RHE` 电势窗口内的 Cu-Pd 与 Cu-Ag 界面体系上实现相对从头算 DFT `420x` 的筛选加速（`Table 1`, `Fig. 2`；向氧化物衍生催化剂推广仍需补充训练构型）。

## 3. Audit & Provenance Summary (`audit_report.json` Excerpt)
- **Overall Audit Score**: `100.0 / 100` (`CRITICAL=0, MAJOR=0, MINOR=0`)
- **Citation Coverage**: `100.0%` (`4/4` catalog references cited and traced)
- **Contribution Alignment**: `100.0%` (`3/3` contributions mapped to `Fig. 1`, `Fig. 2`, `Table 1`, and explicit voltage/alloy scope boundaries)
