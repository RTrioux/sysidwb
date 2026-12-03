"""Time series dataclass with zero-order-hold (ZOH) helpers.

Internal time representation: float64 UTC epoch seconds everywhere in the
package (plots, windows, chunks).  Raw series keep only their *actual*
sampled points (NaNs dropped at import) so unsynchronized signals stay
unsynchronized — ZOH semantics are applied only when sampling a grid
(resample) or drawing stairs (display).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import numpy as np

__all__ = ["Role", "TimeSeries", "make_grid", "drop_nonfinite"]


class Role(str, Enum):
    """Role of a signal in the identification problem.

    - ``OUTPUT``: y, the signal the model must reproduce.
    - ``INPUT``: u, controlled signal (e.g. heater power).
    - ``DISTURBANCE``: d, measured but uncontrolled (e.g. outdoor temperature).
    - ``UNUSED``: imported but not part of the problem.
    """

    UNUSED = "unused"
    OUTPUT = "output"
    INPUT = "input"
    DISTURBANCE = "disturbance"

    @property
    def badge(self) -> str:
        """Short label used in legends and lists."""
        return {"output": "y", "input": "u", "disturbance": "d", "unused": ""}[self.value]


@dataclass
class TimeSeries:
    """One named, univariate time series sampled at irregular times.

    ``t`` must be strictly increasing (epoch seconds, UTC); ``v`` holds the
    sampled values with no NaN (drop them at import).
    """

    name: str
    t: np.ndarray
    v: np.ndarray
    unit: str | None = None
    role: Role = Role.UNUSED
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.t = np.asarray(self.t, dtype=np.float64).ravel()
        self.v = np.asarray(self.v, dtype=np.float64).ravel()
        if self.t.shape != self.v.shape:
            raise ValueError(f"{self.name}: t/v shape mismatch")
        if self.t.size == 0:
            raise ValueError(f"{self.name}: empty series")
        if self.t.size > 1 and not np.all(np.diff(self.t) > 0):
            raise ValueError(f"{self.name}: t must be strictly increasing")
        if not np.all(np.isfinite(self.v)):
            raise ValueError(f"{self.name}: v must be finite (drop NaN at import)")

    # ------------------------------------------------------------------ span
    @property
    def t_start(self) -> float:
        """First sample time."""
        return float(self.t[0])

    @property
    def t_end(self) -> float:
        """Last sample time."""
        return float(self.t[-1])

    def span(self) -> tuple[float, float]:
        """Return ``(t_start, t_end)``."""
        return self.t_start, self.t_end

    # ------------------------------------------------------------------- ZOH
    def zoh_at(self, grid: np.ndarray) -> np.ndarray:
        """Zero-order-hold sample values at ``grid`` times.

        Value at grid time ``g`` is the last sample with ``t <= g``; NaN
        before the first sample.  No interpolation, by design.
        """
        grid = np.asarray(grid, dtype=np.float64)
        idx = np.searchsorted(self.t, grid, side="right") - 1
        out = np.full(grid.shape, np.nan)
        valid = idx >= 0
        out[valid] = self.v[idx[valid]]
        return out

    def value_at(self, t: float) -> float | None:
        """Zero-order-hold value at one time (``None`` before the first sample)."""
        idx = int(np.searchsorted(self.t, t, side="right")) - 1
        return float(self.v[idx]) if idx >= 0 else None

    def stairs(self, x_end: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Return ``(x, y)`` step arrays for ZOH (staircase) display.

        The last value is held until ``x_end`` (defaults to the last sample
        time), so the line reaches the right edge without inventing values.
        """
        if x_end is None:
            x_end = self.t_end
        x_end = max(x_end, self.t_end)
        n = self.t.size
        x = np.empty(2 * n)
        y = np.empty(2 * n)
        x[0::2] = self.t
        x[1::2][:-1] = self.t[1:]
        x[-1] = x_end
        y[0::2] = self.v
        y[1::2] = self.v
        return x, y


def drop_nonfinite(t: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Filter out NaN/inf samples and keep the last value of equal timestamps."""
    t = np.asarray(t, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    ok = np.isfinite(t) & np.isfinite(v)
    t, v = t[ok], v[ok]
    if t.size == 0:
        return t, v
    # duplicates: keep the last occurrence
    keep = np.empty(t.size, dtype=bool)
    keep[:-1] = t[1:] != t[:-1]
    keep[-1] = True
    return t[keep], v[keep]


def make_grid(start: float, end: float, dt: float) -> np.ndarray:
    """Uniform grid ``[start, start+dt, ...]`` with all points ``<= end``.

    Includes ``end`` itself when the window is an exact multiple of ``dt``.
    """
    if not dt > 0:
        raise ValueError(f"timestep must be > 0, got {dt}")
    if end < start:
        raise ValueError(f"end < start ({end} < {start})")
    n = int(np.floor((end - start) / dt + 1e-9)) + 1
    return start + dt * np.arange(n)
