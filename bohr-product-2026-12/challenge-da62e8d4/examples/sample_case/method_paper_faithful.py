#!/usr/bin/env python3
"""Candidate A: Paper-faithful 4th-order Runge-Kutta (RK4) damped oscillator solver."""

from __future__ import annotations

import argparse
import json
import math
import random


def analytical_x(t: float, gamma: float, omega0: float) -> float:
    wd = math.sqrt(omega0 * omega0 - gamma * gamma)
    return math.exp(-gamma * t) * (math.cos(wd * t) + (gamma / wd) * math.sin(wd * t))


def run_rk4(dt: float = 0.01, gamma: float = 0.15, omega0: float = 2.0, t_end: float = 10.0, seed: int = 42) -> dict:
    rng = random.Random(seed)
    # Zero perturbation under paper-faithful baseline; seed tracked for repeatability audit
    _ = rng.random()

    steps = int(round(t_end / dt))
    x, v = 1.0, 0.0
    sq_err_sum = 0.0

    def deriv(px: float, pv: float) -> tuple[float, float]:
        return pv, -2.0 * gamma * pv - (omega0 * omega0) * px

    for step in range(steps):
        k1x, k1v = deriv(x, v)
        k2x, k2v = deriv(x + 0.5 * dt * k1x, v + 0.5 * dt * k1v)
        k3x, k3v = deriv(x + 0.5 * dt * k2x, v + 0.5 * dt * k2v)
        k4x, k4v = deriv(x + dt * k3x, v + dt * k3v)
        x += (dt / 6.0) * (k1x + 2.0 * k2x + 2.0 * k3x + k4x)
        v += (dt / 6.0) * (k1v + 2.0 * k2v + 2.0 * k3v + k4v)
        t_cur = (step + 1) * dt
        err = x - analytical_x(t_cur, gamma, omega0)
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
    metrics = run_rk4(seed=args.seed)
    print(json.dumps({"candidate": "paper_faithful_rk4", "seed": args.seed, "metrics": metrics}))


if __name__ == "__main__":
    main()
