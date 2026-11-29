"""Output-error minimization: bounded least squares, multi-start, seeded.

Method-agnostic: builds residuals from any "simulate" factory, so future
methods (ARX, state-space…) can reuse the same fitter.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.optimize import least_squares

from sysidwb.identify.base import ParamSpec
from sysidwb.identify.greybox_rc import IdentError
from sysidwb.identify.settings import GreyBoxSettings

Progress = Callable[[float, str], None]
Cancel = Callable[[], bool]

__all__ = ["Cancelled", "fit_output_error"]


class Cancelled(Exception):
    """Raised inside fitting when the user cancels the run."""


class _ProgressCount:
    """Wraps the residual function with per-evaluation progress reporting.

    Gives the UI live feedback during a fit (least_squares has no callback),
    estimating the fraction from the evaluation count vs ``max_nfev``.
    """

    def __init__(self, residuals, progress, start_index, n_starts, max_nfev):
        self._residuals = residuals
        self._progress = progress
        self._start = start_index
        self._n_starts = n_starts
        self._max_nfev = max(1, max_nfev)
        self.n = 0

    def __call__(self, theta: np.ndarray) -> np.ndarray:
        self.n += 1
        if self._progress:
            frac = (self._start + min(self.n, self._max_nfev) / self._max_nfev) / self._n_starts
            self._progress(frac, f"start {self._start + 1}/{self._n_starts} — "
                                  f"evaluation {self.n}")
        return self._residuals(theta)


def _initial_guesses(specs: list[ParamSpec], n: int, seed: int) -> np.ndarray:
    """Seeded multi-start guesses: log-uniform for physical magnitudes."""
    rng = np.random.default_rng(seed)
    rows = []
    for _ in range(n):
        row = []
        for s in specs:
            if s.log:
                row.append(float(np.exp(rng.uniform(np.log(s.lo), np.log(s.hi)))))
            else:
                row.append(float(rng.uniform(s.lo, s.hi)))
        rows.append(row)
    return np.asarray(rows)


def fit_output_error(
    simulate_residuals: Callable[[np.ndarray], np.ndarray],
    specs: list[ParamSpec],
    opts: GreyBoxSettings,
    seed: int,
    progress: Progress | None = None,
    cancel: Cancel | None = None,
) -> tuple[np.ndarray, dict]:
    """Fit ``specs`` by minimizing the simulation (output) error.

    ``simulate_residuals(theta)`` returns the residual vector (simulated
    minus measured, plus prior terms) for parameter vector ``theta``.
    Deterministic for a given ``seed``.
    """
    if not specs:
        raise IdentError("no free parameter to fit (all fixed?)")
    lo = np.array([s.lo for s in specs])
    hi = np.array([s.hi for s in specs])
    n_starts = max(1, int(opts.n_starts))
    guesses = _initial_guesses(specs, n_starts, seed)

    # prior residuals: (theta - mu) / sigma for parameters with a prior
    prior_idx = [
        (i, opts.priors[s.name]) for i, s in enumerate(specs) if s.name in opts.priors
    ]

    def residuals(theta: np.ndarray) -> np.ndarray:
        parts = [simulate_residuals(theta)]
        for i, (mu, sigma) in prior_idx:
            sigma = max(float(sigma), 1e-12)
            parts.append(np.array([(theta[i] - mu) / sigma]))
        return np.concatenate(parts)

    best: tuple[float, np.ndarray, dict] | None = None
    max_nfev = max(1, int(opts.max_nfev))
    for start_index, guess in enumerate(guesses):
        if cancel and cancel():
            raise Cancelled()
        if progress:
            progress(start_index / n_starts, f"multi-start {start_index + 1}/{n_starts}")
        counted = _ProgressCount(residuals, progress, start_index, n_starts, max_nfev)

        res = least_squares(
            counted,
            np.clip(guess, lo, hi),
            bounds=(lo, hi),
            method=opts.solver if opts.solver in ("trf", "dogbox") else "trf",
            x_scale="jac",
            max_nfev=opts.max_nfev,
        )
        info = {"cost": float(res.cost), "nfev": int(res.nfev), "status": int(res.status)}
        if best is None or res.cost < best[0]:
            best = (float(res.cost), np.asarray(res.x), info)
    if progress:
        progress(1.0, "fit converged")
    assert best is not None
    cost, theta, info = best
    info.update({"cost": cost, "n_starts": n_starts})
    return theta, info
