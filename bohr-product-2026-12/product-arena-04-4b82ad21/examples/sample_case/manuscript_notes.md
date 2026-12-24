# Manuscript Notes (Illustrative Author Draft Materials)

## Problem & Motivation
- Target task: High-throughput screening of bimetallic electrocatalysts under explicit interfacial solvation and applied potential.
- Bottleneck: Pure DFT cannot scale to tens of thousands of reconstructed defect/solvent configurations, while standard equivariant ML potentials trained on vacuum slabs degrade on high-coverage reconstructed interfaces and omit potential-dependent electrostatics.

## Method Components
- Module 1: Potential-conditioned equivariant graph potential (`PE-GNN`) incorporating surface charge density embeddings (`Fig. 1`).
- Module 2: Dual-criteria uncertainty & local-environment coverage selector (`DUC-AL`) for explicit-solvent defect sampling (`Fig. 2`).

## Experimental Results
- On the 1,200-structure explicit-solvent Cu-Pd benchmark (`Table 1`), `PE-GNN + DUC-AL` reduces out-of-distribution force RMSE from `148 meV/A` to `54 meV/A` (`-63.5%`) compared with vacuum-trained baseline MLIPs, while achieving `420x` speedup over ab initio DFT reference calculations (`Fig. 2`).
- Scope boundary: Validated on Cu-Pd and Cu-Ag low-index and stepped surfaces at `-0.8 V to 0.0 V vs. RHE`; extension to oxide-derived catalysts requires additional training frames.

## Contributions (Author Draft Notes)
1. Propose `PE-GNN` integrating surface-charge conditioning into equivariant message passing (`Fig. 1`), cutting force RMSE to `54 meV/A` on explicit-solvent interfaces (`Table 1`).
2. Design `DUC-AL` combining ensemble variance with local coordination coverage (`Fig. 2`), reducing DFT labeling calls while retaining accuracy on high-coverage defect sites.
3. Validate `420x` screening acceleration over DFT on Cu-Pd/Cu-Ag electrocatalytic interfaces within `-0.8 V to 0.0 V vs. RHE` (`Table 1`, `Fig. 2`).
