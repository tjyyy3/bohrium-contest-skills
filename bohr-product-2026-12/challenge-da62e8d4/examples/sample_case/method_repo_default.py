#!/usr/bin/env python3
"""Candidate B: Repo-default Forward Euler solver with mismatched damping and step size."""

from __future__ import annotations

import argparse
import json
import math
import random


def analytical_x(t: float, gamma: float, omega0: float) -> float:
    wd = math.sqrt(omega0 * omega0 - gamma * gamma)
    return math.exp(-gamma * t) * (math.cos(wd * t) + (gamma / wd) * math.sin(wd * t))


def run_euler_default(dt: float = 0.05, gamma: float = 0.25, omega0: float = 2.0, t_end: float = 10.0, seed: int = 42) -> dict:
    rng = random.Random(seed)
    _ = rng.random()

    steps = int(round(t_end / dt))
    x, v = 1.0, 0.0
    sq_err_sum = 0.0
    paper_gamma = 0.15

    for step in range(steps):
        ax = -2.0 * gamma * v - (omega0 * omega0) * x
        x_next = x + dt * v
        v_next = v + dt * ax
        x, v = x_next, v_next
        t_cur = (step + 1) * dt
        err = x - analytical_x(t_cur, paper_gamma, omega0)
        sq_err_sum += err * err

    rmse = math.sqrt(sq_err_sum / steps)
    final_energy = 0.5 * (v * v + (omega0 * omega0) * (x * x))
    return {
        "trajectory_rmse": round(rmse, 10),
        "final_position": round(x, 10),
        "final_energy": round(final_energy, 10),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    metrics = run_euler_default(seed=args.seed)
    print(json.dumps({"candidate": "repo_default_euler", "seed": args.seed, "metrics": metrics}))


if __name__ == "__main__":
    main()
