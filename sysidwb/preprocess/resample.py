"""Uniform-grid ZOH resampling (per window, no interpolation)."""

from __future__ import annotations

import numpy as np

from sysidwb.core.series import TimeSeries, make_grid
from sysidwb.core.windows import TimeWindow
from sysidwb.preprocess.cut import slice_window

__all__ = ["resample_window"]


def resample_window(
    series: TimeSeries, window: TimeWindow, dt: float
) -> tuple[np.ndarray, np.ndarray] | None:
    """Resample ``series`` on the uniform grid covering ``window`` at step ``dt``.

    Returns ``(grid, values)`` with zero-order-hold values (no interpolation);
    ``None`` if the series cannot contribute to this window at all.
    """
    grid = make_grid(window.start, window.end, dt)
    sl = slice_window(series, window)
    if sl is None:
        return None
    return grid, sl.zoh_at(grid)
