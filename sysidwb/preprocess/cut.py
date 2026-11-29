"""Cut raw series to a window, keeping the last pre-window sample for ZOH."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from sysidwb.core.series import TimeSeries
from sysidwb.core.windows import TimeWindow

__all__ = ["RawSlice", "slice_window"]


@dataclass
class RawSlice:
    """Raw samples of one series inside a window, plus the ZOH anchor.

    ``pre_t``/``pre_v`` is the last sample at or before ``window.start`` (may
    be absent); grid times inside the window then take ZOH values from
    ``pre`` + in-window samples, exactly like sampling the full series.
    """

    name: str
    t: np.ndarray
    v: np.ndarray
    pre_t: np.ndarray
    pre_v: np.ndarray
    window: TimeWindow

    @property
    def has_data(self) -> bool:
        """True if any sample (pre-window or in-window) is available."""
        return self.t.size > 0 or self.pre_t.size > 0

    def zoh_at(self, grid: np.ndarray) -> np.ndarray:
        """ZOH values at ``grid`` (NaN before the first available sample)."""
        t = np.concatenate([self.pre_t, self.t])
        v = np.concatenate([self.pre_v, self.v])
        idx = np.searchsorted(t, grid, side="right") - 1
        out = np.full(grid.shape, np.nan)
        valid = idx >= 0
        out[valid] = v[idx[valid]]
        return out


def slice_window(series: TimeSeries, window: TimeWindow) -> RawSlice | None:
    """Slice raw samples of ``series`` inside ``window`` (both ends inclusive).

    Returns ``None`` when the series has no sample in the window and no ZOH
    anchor before it (i.e. it cannot contribute anything to this window).
    """
    start, end = window.start, window.end
    in_mask = (series.t >= start) & (series.t <= end)
    pre_idx = int(np.searchsorted(series.t, start, side="right")) - 1
    has_pre = pre_idx >= 0
    if not in_mask.any() and not has_pre:
        return None
    return RawSlice(
        name=series.name,
        t=series.t[in_mask],
        v=series.v[in_mask],
        pre_t=series.t[pre_idx : pre_idx + 1] if has_pre else np.empty(0),
        pre_v=series.v[pre_idx : pre_idx + 1] if has_pre else np.empty(0),
        window=window,
    )
